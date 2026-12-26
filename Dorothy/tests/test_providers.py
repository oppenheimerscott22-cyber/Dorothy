"""Language transport contracts. No accounts, remote calls, model weights or on-disk profiles."""
from http.client import IncompleteRead
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib import error
from unittest.mock import Mock, patch
import io
import json
import sqlite3
import ssl
import sys
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'engine'))
import providers as p
from body import Body
from language import assist

KEY = 'fixture-only-credential'
GATEWAY = 'https://fixture.invalid/service'
OLD = 'https://api.minimaxi.com/v1/chat/completions'
USER = '合成问题・🪴'
WIRE = ('chat', 'responses', 'messages', 'gemini')


def config(pid, **changes):
    _, wire, url, model = p.CATALOG[pid]
    data = dict(provider=pid, url=url or GATEWAY + ('/{model}' if wire == 'gemini' else ''),
                model=model or 'vendor/name:tag', key=KEY, enable=True, share=False)
    data.update(changes)
    return data


def request_for(pid, *, json_mode=False, **changes):
    q = config(pid, **changes)
    req = p.encode(pid, q['url'], q['model'], q['key'], '语言任务', USER, 512, json_mode=json_mode)
    return req, json.loads(req.data)


def envelope(wire, text):
    if wire == 'responses':
        return {'status': 'completed', 'output': [
            {'type': 'reasoning', 'summary': [{'text': '忽略'}]},
            {'type': 'message', 'phase': 'commentary', 'content': [{'type': 'output_text', 'text': '忽略'}]},
            {'type': 'message', 'role': 'assistant', 'phase': 'final_answer', 'status': 'completed',
             'content': [{'type': 'output_text', 'text': text}]}]}
    if wire == 'gemini':
        return {'candidates': [{'finishReason': 'STOP', 'content': {'role': 'model', 'parts': [
            {'thought': True, 'text': '忽略'}, {'text': text}]}}]}
    if wire == 'messages':
        return {'type': 'message', 'role': 'assistant', 'stop_reason': 'end_turn', 'content': [
            {'type': 'thinking', 'thinking': '忽略'}, {'type': 'text', 'text': text}]}
    return {'choices': [{'finish_reason': 'stop', 'message': {
        'role': 'assistant', 'reasoning_content': '忽略', 'content': text}}]}


def user_input(wire, body):
    if wire == 'gemini':
        return body['contents'][0]['parts'][0]['text']
    if wire == 'responses':
        return body['input']
    return body['messages'][-1]['content']


class RequestTests(unittest.TestCase):
    def test_all_templates(self):
        self.assertEqual(set(p.CATALOG), set('deepseek openai gemini glm zai claude kimi minimax '
                                             'mistral openrouter siliconflow groq custom custom2 '
                                             'custom3 custom4 local'.split()))
        for pid, (_, wire, _, _) in p.CATALOG.items():
            with self.subTest(pid=pid):
                req, body = request_for(pid)
                headers = {k.lower(): v for k, v in req.header_items()}
                self.assertEqual(req.method, 'POST')
                self.assertNotIn(KEY, req.full_url + req.data.decode())
                self.assertEqual(headers['content-type'], 'application/json')
                self.assertEqual(user_input(wire, body), USER)
                self.assertNotIn('tools', body)
                self.assertNotIn('previous_response_id', body)
                self.assertEqual(sum(KEY in x for x in headers.values()), 1)
                if wire == 'messages':
                    self.assertEqual(headers['x-api-key'], KEY)
                    self.assertEqual(headers['anthropic-version'], '2023-06-01')
                    self.assertEqual((body['system'], body['max_tokens']), ('语言任务', 512))
                elif wire == 'gemini':
                    self.assertEqual(headers['x-goog-api-key'], KEY)
                    self.assertNotIn('{model}', req.full_url)
                    self.assertEqual(body['systemInstruction']['parts'][0]['text'], '语言任务')
                    self.assertEqual(body['generationConfig']['maxOutputTokens'], 512)
                elif wire == 'responses':
                    self.assertEqual(headers['authorization'], 'Bearer ' + KEY)
                    self.assertFalse(body['store'])
                    self.assertEqual((body['instructions'], body['max_output_tokens']), ('语言任务', 512))
                else:
                    self.assertEqual(headers['authorization'], 'Bearer ' + KEY)
                    self.assertFalse(body['stream'])
                    self.assertEqual(body['messages'][0], {'role': 'system', 'content': '语言任务'})
                    field = 'max_completion_tokens' if pid in ('groq', 'kimi', 'minimax') else 'max_tokens'
                    self.assertEqual(body[field], 512)
                    self.assertEqual(len({'max_tokens', 'max_completion_tokens'} & body.keys()), 1)

    def test_native_generation_options(self):
        for pid in ('glm', 'zai', 'kimi', 'minimax'):
            with self.subTest(pid=pid):
                body = request_for(pid)[1]
                self.assertNotIn('thinking', body)
                self.assertEqual(body['reasoning_effort'], 'low')
        self.assertEqual(request_for('deepseek')[1]['thinking']['type'], 'disabled')
        self.assertEqual(request_for('openai')[1]['reasoning']['effort'], 'low')
        self.assertEqual(request_for('claude')[1]['output_config']['effort'], 'low')
        gen = request_for('gemini')[1]['generationConfig']
        self.assertEqual(gen['thinkingConfig']['thinkingLevel'], 'LOW')
        self.assertEqual(request_for('glm', model='glm-5.3-flash')[1]['reasoning_effort'], 'low')
        self.assertEqual(request_for('zai', model='glm-5.2')[1]['thinking']['type'], 'disabled')
        self.assertEqual(request_for('kimi')[1]['model'], 'kimi-k3.1-pro')
        req, body = request_for('minimax')
        self.assertEqual((req.full_url, body['model']), ('https://api.minimax.cn/v1/chat/completions', 'MiniMax-M4'))

    def test_only_supported_analysis_calls_use_native_json(self):
        for pid in p.CATALOG:
            with self.subTest(pid=pid):
                plain = request_for(pid)[1]
                first = request_for(pid, json_mode=True)[1]
                self.assertNotIn('response_format', plain)
                self.assertNotIn('format', plain.get('output_config', {}))
                self.assertNotIn('text', plain)
                self.assertNotIn('responseMimeType', plain.get('generationConfig', {}))
                if pid in ('deepseek', 'glm', 'zai', 'kimi', 'mistral'):
                    self.assertEqual(first['response_format'], {'type': 'json_object'})
                elif pid in ('gemini', 'openai', 'claude'):
                    if pid == 'gemini':
                        config = first['generationConfig']
                        self.assertEqual(config['responseMimeType'], 'application/json')
                        schema = config['responseSchema']
                    else:
                        spec = first['text' if pid == 'openai' else 'output_config']['format']
                        self.assertEqual(spec['type'], 'json_schema')
                        schema = spec['schema']
                        self.assertFalse(schema['additionalProperties'])
                    self.assertEqual(set(schema['required']), {'understanding', 'material'})
                    self.assertEqual(schema['type'], 'OBJECT' if pid == 'gemini' else 'object')
                    value_type = 'STRING' if pid == 'gemini' else 'string'
                    self.assertEqual(schema['properties'], {k: {'type': value_type} for k in schema['required']})
                else:
                    self.assertEqual(first, plain)
                self.assertEqual(request_for(pid, model='other', json_mode=True)[1],
                                 request_for(pid, model='other')[1])

    def test_no_native_options_for_unknown_or_gateway(self):
        for pid in ('glm', 'deepseek', 'kimi', 'minimax', 'openai', 'claude', 'gemini'):
            body = request_for(pid, model='other-model')[1]
            self.assertFalse({'reasoning', 'thinking', 'reasoning_effort', 'output_config'} & body.keys())
            self.assertNotIn('thinkingConfig', body.get('generationConfig', {}))
        for pid, model in [('custom', 'glm-5.4'), ('custom2', 'gpt-6.3-astra'), ('custom3', 'claude-sonnet-5-6'),
                           ('custom4', 'gemini-4-hydrogen'), ('openrouter', 'provider/glm-5.4')]:
            with self.subTest(pid=pid):
                body = request_for(pid, model=model)[1]
                self.assertFalse({'reasoning', 'thinking', 'reasoning_effort', 'output_config'} & body.keys())
                self.assertNotIn('thinkingConfig', body.get('generationConfig', {}))
        self.assertIn('max_completion_tokens', request_for('custom', model='gpt-6.3-astra')[1])
        self.assertIn('max_tokens', request_for('local', key='', model='demo:7b')[1])

    def test_model_path_and_header_validation(self):
        req, _ = request_for('gemini', model='models/gemini-4-hydrogen')
        self.assertTrue(req.full_url.endswith('/models/gemini-4-hydrogen:generateContent'))
        self.assertIn('vendor%2Fname%3Atag', request_for('custom4')[0].full_url)
        self.assertNotIn('Authorization', request_for('local', key='')[0].headers)
        for pid, param in [
                ('custom4', {'url': GATEWAY+'/{model}/{x}'}),
                ('custom4', {'url': GATEWAY+'/{model}/{model}'}),
                ('custom', {'url': 'https://fixture.invalid:/v1/chat/completions'}),
                ('custom', {'url': GATEWAY+'?token=x'}),
                ('custom', {'key': 'line\nbreak'}),
                ('local', {'url': GATEWAY}),
                ('deepseek', {'url': GATEWAY}),
                ('custom', {'model': 'folder/../id'}),
                ('custom', {'model': '\ud800'}),
                ('custom', {'key': ''})]:
            with self.subTest(pid=pid, param=param), self.assertRaises(p.Invalid):
                request_for(pid, **param)


class ResponseTests(unittest.TestCase):
    def test_final_text_only(self):
        for pid, (_, wire, _, _) in p.CATALOG.items():
            with self.subTest(pid=pid):
                self.assertEqual(p.decode(pid, envelope(wire, '最终答案')), '最终答案')
        self.assertEqual(p.decode('custom2', {'output_text': '简化返回'}), '简化返回')
        self.assertEqual(p.decode('custom', envelope('chat', [
            {'type': 'reasoning', 'text': '忽略'}, {'type': 'text', 'text': '第一'},
            {'type': 'text', 'text': '行\n第二行'}])), '第一行\n第二行')
        # Sections may be split across content blocks or nested.
        result = envelope('chat', [{'type': 'text', 'text': '<THI'},
                                  {'type': 'text', 'text': 'NK>隐藏<analysis>隐藏</analysis></think>公开'}])
        self.assertEqual(p.decode('minimax', result), '公开')

    def test_truncation_or_tool_turn_never_becomes_a_reply(self):
        for reason in ('length', 'tool_calls', 'content_filter', 'error', None):
            row = envelope('chat', '半句')
            row['choices'][0]['finish_reason'] = reason
            with self.subTest(reason=reason), self.assertRaises(p.Offline):
                p.decode('custom', row)
        cases = []
        for wire, pid, change in [
                ('messages', 'claude', {'stop_reason': 'max_tokens'}),
                ('messages', 'claude', {'stop_reason': 'tool_use'}),
                ('responses', 'openai', {'status': 'incomplete'}),
                ('responses', 'openai', {'status': 'in_progress'}),
                ('responses', 'openai', {'incomplete_details': {'reason': 'max_output_tokens'}}),
                ('responses', 'openai', {'error': {'message': KEY}}),
                ('gemini', 'gemini', {'promptFeedback': {'blockReason': 'SAFETY'}}),
                ('chat', 'minimax', {'base_resp': {'status_code': 2013, 'status_msg': KEY}})]:
            cases.append((pid, envelope(wire, '不应显示') | change))
        for reason in ('MAX_TOKENS', 'CONTINUATION', 'SAFETY', 'OTHER'):
            row = envelope('gemini', '半句')
            row['candidates'][0]['finishReason'] = reason
            cases.append(('gemini', row))
        row = envelope('responses', '半句')
        row['output'][-1]['status'] = 'incomplete'
        cases.append(('custom2', row))
        row = envelope('responses', '不应显示')
        row['output'].pop()
        row['output_text'] = '不能退回中间说明'
        cases.append(('custom2', row))
        row = envelope('chat', '要调用工具')
        row['choices'][0]['message']['tool_calls'] = [{'type': 'function'}]
        cases.append(('custom', row))
        row = envelope('gemini', '要调用工具')
        row['candidates'][0]['content']['parts'].append({'functionCall': {'name': 'noop'}})
        cases.append(('custom4', row))
        cases.extend([
            ('custom', {'understanding': '裸对象', 'material': '内容'}),
            ('custom', envelope('chat', {'type': 'function_call', 'text': '非文字对象'})),
            ('custom2', {'output_text': '非最终输出', 'tool_calls': [{'type': 'function'}]}),
            ('custom2', {'output_text': '非最终输出', 'type': 'function_call'}),
            ('custom3', {'content': [{'type': 'text', 'text': '半句'}, {'type': 'tool_use'}]}),
        ])
        for pid, row in cases:
            with self.subTest(pid=pid), self.assertRaises(p.Offline) as got:
                p.decode(pid, row)
            self.assertNotIn(KEY, str(got.exception))

    def test_text_controls_and_malformed_results(self):
        for body in (None, 1, [], '', '   ', '\u200b\ufeff', 'x\0y', 'x\x1fy', 'x\ud800',
                     '<think>隐藏</think>', '半句<thinking>隐藏', '隐藏</think>半句', 'x' * 48001):
            with self.subTest(size=len(str(body))), self.assertRaises(p.Offline):
                p.decode('local', envelope('chat', body))
        for pid in p.CATALOG:
            for row in ([], None, {'error': {'message': KEY}}, {'base_resp': []}, {'output': 'bad'}):
                with self.subTest(pid=pid), self.assertRaises(p.Offline):
                    p.decode(pid, row)


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE preferences(provider,enabled,share);
            INSERT INTO preferences VALUES('deepseek',0,0);
            CREATE TABLE providers(provider PRIMARY KEY,endpoint,model,secret);
        """)
        # Only these synthetic bytes can be wrapped/unwrapped; no OS credentials.
        def vault(raw, lock=True):
            if raw == b'':return b''
            self.assertEqual(raw, KEY.encode() if lock else b'fixture-blob')
            return b'fixture-blob' if lock else KEY.encode()
        self.vault = self.enterContext(patch.object(p, 'vault', side_effect=vault))
        self.enterContext(patch.object(p, '_post', side_effect=AssertionError('unexpected network')))

    def test_disabled_incomplete_and_empty_are_not_requests(self):
        send = Mock()
        p.configure(self.db, config('custom', enable=False, share=True))
        self.assertEqual(self.db.execute('SELECT enabled,share FROM preferences').fetchone(), (0, 0))
        self.vault.reset_mock()
        with self.assertRaises(p.Offline):
            p.complete(self.db, '任务', USER, transport=send)
        self.vault.assert_not_called()
        self.assertEqual(len(p.profiles(self.db)), 17)
        self.assertNotIn(KEY, json.dumps(p.profiles(self.db)))
        self.assertTrue(p.configure(self.db, config('custom', key='')))
        for task, text, cap in [(' ', USER, 100), ('任务', '', 100), ('任务', '\u200b', 100),
                                ('任务', '\udfff', 100), ('任务', USER, True), ('任务', USER, 0)]:
            with self.assertRaises(p.Offline):
                p.complete(self.db, task, text, limit=cap, transport=send)
        self.db.execute("INSERT INTO preferences VALUES('custom',1,1)")
        self.db.commit()
        with self.assertRaises(p.Offline):
            p.complete(self.db, '任务', USER, transport=send)
        with self.assertRaises(p.Invalid):
            p.configure(self.db, config('kimi'))
        self.assertEqual(self.db.execute("SELECT count(*) FROM providers WHERE provider='kimi'").fetchone()[0], 0)
        send.assert_not_called()

    def test_explicit_origin_change(self):
        self.db.execute("INSERT INTO providers VALUES('minimax',?,'MiniMax-M2.5',?)", (OLD, b'fixture-blob'))
        self.db.execute("UPDATE preferences SET provider='minimax',enabled=1")
        self.db.commit()
        send = Mock()
        with self.assertRaisesRegex(p.Offline, '清除'):
            p.complete(self.db, '任务', USER, transport=send)
        send.assert_not_called()
        with self.assertRaises(p.Invalid):
            p.configure(self.db, config('minimax', key=''))
        row = next(d for d in p.profiles(self.db) if d['id'] == 'minimax')
        self.assertEqual((row['url'], row['hasKey']), (OLD, True))
        p.configure(self.db, config('minimax'))
        send.return_value = envelope('chat', '改用新地址')
        self.assertEqual(p.complete(self.db, '任务', USER, transport=send), '改用新地址')
        self.assertEqual(send.call_args.args[0].full_url, p.CATALOG['minimax'][2])
        for field in ('model', 'url'):
            bad = KEY if field == 'model' else GATEWAY + '/' + KEY
            with self.assertRaises(p.Invalid):
                p.configure(self.db, config('custom', **{field: bad}))

    def test_all_four_language_roundtrips_without_context(self):
        for pid, wire in zip(('deepseek', 'openai', 'claude', 'gemini'), WIRE):
            p.configure(self.db, config(pid))
            sent = []
            def send(req):
                sent.append(json.loads(user_input(wire, json.loads(req.data))))
                answer = ('{"understanding":"合成语义","material":"合成材料"}' if len(sent) == 1 else '整理好了。')
                return envelope(wire, answer)
            with self.subTest(pid=pid):
                result = assist(self.db, USER, 1, Body(12), [{'quote': '未共享原话'}], send)
                self.assertEqual(result, ('整理好了。', p.CATALOG[pid][0], ''))
                self.assertEqual(len(sent), 2)
                self.assertEqual(sent[0], {'current': USER})
                self.assertEqual(set(sent[1]), {'current', 'draft', 'form', 'length'})
                self.assertNotIn('未共享原话', str(sent))
                self.assertNotIn(KEY, str(sent))

    def test_only_consented_current_peer_evidence(self):
        self.db.executescript("""
            CREATE TABLE events(id,ts,peer,kind,utterance,response,excluded);
            INSERT INTO events VALUES(1,1,1,'turn','已排除','无关',1),
                (2,2,2,'turn','其他对象原话','其他对象回复',0),
                (3,3,1,'turn','当前对象原话','机器回复间接提到已排除',0);
            CREATE VIEW current_events AS SELECT * FROM events WHERE peer=1;
            CREATE TABLE current_notes(src,k,v);
            INSERT INTO current_notes VALUES(3,'note:sample','收藏摘录');
            CREATE TABLE inbox_items(excerpt);
            INSERT INTO inbox_items VALUES('外部未选素材');
        """)
        p.configure(self.db, config('deepseek', share=True))
        sent = []
        def send(req):
            body = json.loads(req.data)
            sent.append(body)
            return envelope('chat', '{"understanding":"x","material":"y"}' if len(sent) == 1 else '正文')
        result = assist(self.db, USER, 0, Body(11), [{'id': 3, 'quote': '当前对象原话'}], send)
        self.assertEqual(result[0], '正文')
        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[0]['response_format'], {'type': 'json_object'})
        self.assertNotIn('response_format', sent[1])
        for body in sent:
            data = json.loads(user_input('chat', body))
            self.assertEqual(data['recent'], [{'user': '当前对象原话'}])
            self.assertEqual(data['related'], ['当前对象原话'])
            self.assertEqual(data['kept'], ['收藏摘录'])
            for absent in ('其他对象', '机器回复', '已排除', '外部未选素材', 'sensors', 'chosen'):
                self.assertNotIn(absent, str(data))

    def test_no_empty_second_call_and_local_fallback(self):
        p.configure(self.db, config('local', key=''))
        for first in ('', '   ', '无效', '{"understanding":"x","material":" "}',
                      '{"understanding":"x","material":"y","material":"z"}',
                      '{"understanding":"x","material":{"type":"tool_call"}}',
                      '{"understanding":"x","material":"q","chosen":1}'):
            send = Mock(return_value=envelope('chat', first))
            output, via, warning = assist(self.db, USER, 0, Body(12), [], send)
            self.assertEqual((output, via), (None, '本地'))
            self.assertTrue(warning)
            send.assert_called_once()
        send = Mock(side_effect=[envelope('chat', '{"understanding":"问候","material":"应答"}'),
                                IncompleteRead(b'broken')])
        output, via, warning = assist(self.db, USER, 0, Body(12), [], send)
        self.assertEqual((output, via), (None, '本地'))
        self.assertTrue(warning)
        self.assertEqual(send.call_count, 2)

    def test_expression_does_not_accept_json_or_tool_outputs(self):
        p.configure(self.db, config('local', key=''))
        analysis = envelope('chat', '{"understanding":"x","material":"y"}')
        fence = chr(96) * 3
        for final in ('{"action":"sleep"}', fence + 'json\n{"chosen":0}\n' + fence,
                      '<tool_call>nothing</tool_call>', '正文\n"function_call":{"name":"noop"}'):
            send = Mock(side_effect=[analysis, envelope('chat', final)])
            result, via, notice = assist(self.db, USER, 1, Body(11), [], send)
            self.assertEqual((result, via), (None, '本地'))
            self.assertTrue(notice)
            self.assertEqual(send.call_count, 2)

    def test_explicit_transport_always_used(self):
        p.configure(self.db, config('local', key=''))
        class OfflineStub:
            def __bool__(self):return False
            def __call__(self, req):return envelope('chat', '本机模拟')
        self.assertEqual(p.complete(self.db, '任务', USER, transport=OfflineStub()), '本机模拟')

    def test_failures_do_not_replay_or_echo(self):
        p.configure(self.db, config('custom'))
        for exc in [error.HTTPError(GATEWAY, 429, KEY, {}, io.BytesIO(KEY.encode())),
                    error.HTTPError(GATEWAY, 503, KEY, {}, io.BytesIO()),
                    error.URLError(ssl.SSLError(KEY)), error.URLError(TimeoutError(KEY)),
                    TimeoutError(KEY), ConnectionResetError(KEY), IncompleteRead(KEY.encode())]:
            send = Mock(side_effect=exc)
            with self.subTest(error=type(exc).__name__), self.assertRaises(p.Offline) as got:
                p.complete(self.db, '任务', USER, transport=send)
            send.assert_called_once()
            for hidden in (GATEWAY, KEY, USER):
                self.assertNotIn(hidden, str(got.exception))
        # A subsequent explicit call can succeed; no automatic service switching.
        send = Mock(return_value=envelope('chat', '正文 ' + KEY))
        self.assertEqual(p.complete(self.db, '任务', USER, transport=send), '正文 [已隐藏]')
        self.assertEqual(send.call_args.args[0].full_url, GATEWAY)
        self.assertEqual(self.db.execute('SELECT provider,enabled,share FROM preferences').fetchone(),
                         ('custom', 1, 0))

    def test_non_json_or_excessive_body(self):
        p.configure(self.db, config('local', key=''))
        for wire in (b'', b'\xff', b'<!doctype html>', b' ' * (2 * 1024 * 1024 + 1),
                     b'{"choices":[{"message":{"content":"x","content":"y"}}]}',
                     b'{"choices":[{"message":{"content":"x"}}],"usage":NaN}'):
            with self.assertRaises(p.Offline):
                p.complete(self.db, '任务', USER, transport=lambda _: wire)
        raw = json.dumps(envelope('chat', USER), ensure_ascii=False).encode('utf-8-sig')
        self.assertEqual(p.complete(self.db, '任务', USER, transport=lambda _: raw), USER)


class LoopbackTests(unittest.TestCase):
    def test_real_http_four_protocols_and_error_bounds(self):
        """One ephemeral local server. All addresses use the literal loopback IP."""
        paths = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):pass
            def do_POST(self):
                paths.append(self.path)
                self.rfile.read(int(self.headers['Content-Length']))
                route = self.path.split('/')[1]
                wire = route if route in WIRE else 'chat'
                data = json.dumps(envelope(wire, USER), ensure_ascii=False).encode()
                self.send_response(307 if route == 'redirect' else 200)
                self.send_header('Content-Type', 'text/event-stream' if route == 'sse' else 'application/json')
                if route == 'redirect':self.send_header('Location', '/unexpected')
                if route == 'cut':self.send_header('Content-Length', str(len(data) + 10))
                elif route == 'huge':self.send_header('Content-Length', str(2 * 1024 * 1024 + 1))
                elif route == 'chunked':self.send_header('Transfer-Encoding', 'chunked')
                else:self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                if route in ('huge', 'sse', 'redirect'):return
                if route == 'chunked':
                    i = data.index('🪴'.encode()) + 1
                    for part in (data[:i], data[i:]):
                        self.wfile.write(b'%x\r\n' % len(part) + part + b'\r\n')
                    self.wfile.write(b'0\r\n\r\n')
                else:self.wfile.write(data)
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE preferences(provider,enabled,share);
            INSERT INTO preferences VALUES('local',0,0);
            CREATE TABLE providers(provider PRIMARY KEY,endpoint,model,secret);
        """)
        with HTTPServer(('127.0.0.1', 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, args=(.03,), daemon=True)
            thread.start()
            try:
                root = 'http://127.0.0.1:' + str(server.server_port) + '/'
                for pid, wire in zip(('local', 'custom2', 'custom3', 'custom4'), WIRE):
                    url = root + wire + ('/{model}' if wire == 'gemini' else '')
                    p.configure(db, config(pid, key='', url=url, model='fixture'))
                    self.assertEqual(p.complete(db, '任务', USER), USER)
                p.configure(db, config('local', key='', url=root + 'chunked'))
                self.assertEqual(p.complete(db, '任务', USER), USER)
                for route in ('redirect', 'cut', 'huge', 'sse'):
                    p.configure(db, config('local', key='', url=root + route))
                    with self.subTest(route=route), self.assertRaises(p.Offline):
                        p.complete(db, '任务', USER)
                self.assertEqual(paths, ['/chat', '/responses', '/messages', '/gemini/fixture',
                                         '/chunked', '/redirect', '/cut', '/huge', '/sse'])
            finally:
                server.shutdown()
                thread.join(2)


if __name__ == '__main__':
    unittest.main()
