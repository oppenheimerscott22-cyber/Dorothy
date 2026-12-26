"""V5E: confirm real caption-bearing reviews, then inspect both mock requests.

py -3.14 -I -B -X utf8 context_check.py --app <unpacked Dorothy folder>
Only the released engine and model folders are required. All actors are fresh.
"""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch


# All scripts receive the same inputs, times and draws. No database edits are
# used to manufacture similar states, prior responses or policy measurements.
SCENES = (
    '早市边停着一辆旧自行车。', '走过桥时看见两只白鹭。',
    '阳台上的薄荷又长出几片新叶。', '雨停以后我沿着山脚走了一圈。',
    '图书馆最里面那扇窗正对着梧桐。', '剧场门口贴了一张手绘海报。',
    '回程里我拍下了桥上的倒影。', '今天在院子里种了两株石竹。',
    '傍晚路过的那条巷子亮了灯。', '石阶边的苔藓过了一夜更绿了。',
    '木桥另一头的茶馆已经开门。', '屋顶上落了一层浅浅的雪。',
)
DOMAINS = {
    'moment': ('/感受', '松塔灰蓝时刻', '云杉记号甲'),
    'bond': ('/关系', '白桦晨雾联结', '云杉记号乙'),
}
TOPIC = '池塘边的芦苇为什么会随风摆动'
NORMAL = '请解释' + TOPIC + '。'
ANSWER = '风会对芦苇施加力，使柔韧的茎发生弯曲。'
MATERIAL = {'understanding': '解释植物随风摇摆的现象', 'material': '气流会对植物施力。'}


def require(ok, reason):
    if not ok:
        raise AssertionError(reason)


def locate(arg):
    here = Path(__file__).resolve().parent
    roots = [arg] if arg else [here.parents[1] / 'Dorothy', here.parent / 'Dorothy', here.parent]
    for root in roots:
        if (root / 'engine' / 'ipc.py').is_file() and (root / 'model' / 'SHA256SUMS').is_file():
            return root.resolve()
    raise AssertionError('supply --app with the unpacked desktop package')


def forbid(*args, **kwargs):
    raise AssertionError('unexpected network operation')


def install_guard(root):
    private = os.path.normcase(str(root / 'local'))

    def audit(event, args):
        if event in {'socket.connect', 'socket.sendto', 'socket.getaddrinfo', 'urllib.Request'}:
            forbid()
        if event in {'open', 'os.listdir', 'os.scandir', 'sqlite3.connect'} and args:
            p = args[0]
            if isinstance(p, (str, bytes, os.PathLike)):
                name = os.path.normcase(os.path.abspath(os.fsdecode(p)))
                require(name != private and not name.startswith(private + os.sep), 'real profile access')

    sys.addaudithook(audit)


class MockLanguage:
    """Use the ordinary local-compatible encoder, but never open its endpoint."""
    def __init__(self, endpoint):
        self.endpoint = endpoint
        self.calls = []

    def __call__(self, request):
        require(request.full_url == self.endpoint and request.get_method() == 'POST', 'endpoint')
        require(not request.has_header('Authorization') and not request.has_header('Cookie'), 'auth')
        outer = json.loads(request.data)
        messages = outer['messages']
        require([m['role'] for m in messages] == ['system', 'user'], 'message roles')
        inner = json.loads(messages[1]['content'])
        self.calls.append((outer, inner))
        text = ANSWER if 'form' in inner else json.dumps(MATERIAL, ensure_ascii=False)
        return {'choices': [{'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}}]}

    def verify(self, share, caption, marker, question, reply, bookmark, prior):
        require(len(self.calls) == 2, 'two mock requests')
        counts = dict(marker_requests=0, related_review_requests=0,
                      tagged_user_bookmark_requests=0, caption_or_reply_leaks=0)
        for stage, (outer, inner) in enumerate(self.calls):
            # Inspect both the complete payload and its decoded nested JSON.
            wire = json.dumps([outer, inner], ensure_ascii=False)
            counts['caption_or_reply_leaks'] += int(any(x in wire for x in (caption, reply, reply[:12])))
            counts['marker_requests'] += int(marker in wire)
            counts['related_review_requests'] += int(question in inner.get('related', []))
            counts['tagged_user_bookmark_requests'] += int(bookmark in inner.get('kept', []))
            require(not counts['caption_or_reply_leaks'], 'caption or reply leaked')
            require((marker in wire) == share and inner['current'] == NORMAL, 'user marker or current')
            fields = {'current'}
            if share:
                fields.update(('recent', 'related', 'kept'))
                require(inner['recent'] == [{'user': q} for q in prior[-4:]], 'original recent inputs')
                require(inner['recent'][-1]['user'] == question, 'missing review input')
                require(inner['kept'] == [bookmark], 'tagged bookmark should contain only user text')
                require(question in inner['related'] and all(q in prior for q in inner['related']),
                        'related context should include the user question, not its answer')
            if stage:
                fields.update(('form', 'length', 'draft'))
                require(inner['draft'] == MATERIAL, 'second-stage material')
            require(set(inner) == fields, 'unexpected context fields')
        return counts


def case(root, model, active, domain, share):
    from core import Desktop, checksum
    import action_evidence
    import providers

    command, caption, marker = DOMAINS[domain]
    question = f'{command} {marker}：我说起“{TOPIC}”时，你有什么感受？'
    language = MockLanguage(providers.CATALOG['local'][2])
    now = 1740000000.

    def fresh():
        return Desktop(root, model, active=active, clock=lambda: now, transport=language)

    with closing(fresh()) as app:
        def act(op, **args):
            return app.handle(dict(op=op, **args))

        def send(text, u):
            nonlocal now
            now += 135.
            before = app.store.turns
            draft = app.begin(text, uniform=u)['draft']
            meta = app.wait['meta']
            state = act('confirm', token=draft['token'], digest=checksum(draft['reply']))['state']
            row = state['history'][0]
            require(state['turns'] == before + 1 and row['text'] == text and row['reply'] == draft['reply'],
                    'unconfirmed input or answer')
            return row, meta

        require(app.store.turns == 0 and not app.status()['cloud'], 'cold start')
        originals = {}
        for i, line in enumerate(SCENES):
            row, _ = send(line, (.17, .83)[i % 2])
            originals[row['id']] = line
        initial = act('trace')['trace']
        ids = initial['similar'][domain][:2]
        require(len(set(ids)) == 2 and initial['current'] not in ids and not initial['matches'][domain],
                'two older similar events required')
        cfg = act('config', provider='local', url=language.endpoint, model='context-check',
                  key='', enable=True, share=share)['state']
        require(cfg['cloud'] and cfg['share'] == share, 'sharing switch')
        # Positive control: the first labeled event's *user* text really
        # enters kept when sharing is on. Its caption must never follow it.
        act('edit', kind='pin', id=ids[0])
        for j, idx in enumerate(ids):
            act('label', id=idx, domain=domain, name=caption)
            trace = act('trace')['trace']
            require(trace['recent'] == initial['recent'] and trace['similar'] == initial['similar'],
                    'label changed recorded state')
            hits = trace['matches'][domain]
            if j == 0:
                require(not hits, 'singleton hit')
        require(len(hits) == 1 and hits[0]['name'] == caption and hits[0]['support'] == 2
                and hits[0]['ids'] == ids and hits[0]['others'] > 0 and hits[0]['background'] == 0,
                'no genuine two-event match')
        require(not act('history', query=caption)['items'] and app.store.turns == len(SCENES),
                'caption was already dialogue')
        review, meta = send(question, .31)
        reply = review['reply']
        require(caption in reply and marker not in reply and all(f'#{idx}' in reply for idx in ids), 'missing citation')
        local = (not language.calls and meta['via'] == '本地技能' and meta['obligation']
                 and meta['creditKind'] == 'fixed' and not action_evidence.eligible(meta))
        require(local, 'not a local review')
        normal, _ = send(NORMAL, .67)
        require(normal['reply'] == ANSWER and normal['via'] == providers.CATALOG['local'][0], 'mock reply unused')
        counts = language.verify(share, caption, marker, question, reply, originals[ids[0]], [*SCENES, question])
        for idx in ids:
            act('label', id=idx, domain=domain, name=caption, remove=True)
        require(not act('trace')['trace']['rows'] and len(language.calls) == 2, 'removal')

    with closing(fresh()) as app:
        history = app.handle(dict(op='history', filter='chat', query=caption))['items']
        require(not app.handle(dict(op='trace'))['trace']['rows'], 'captions restored')
        retained = (len(history) == 1 and history[0]['id'] == review['id']
                    and history[0]['reply'] == reply and not history[0]['labels'])
        require(retained and len(language.calls) == 2, 'old answer after removal')
    return dict(domain=domain, share=share, matching_events=hits[0]['support'], mock_requests=len(language.calls),
                review_fixed_local=local, old_reply_after_removal=retained, **counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--app', type=Path)
    app = locate(parser.parse_args().app)
    install_guard(app)
    for key in ('OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'OPENBLAS_NUM_THREADS'):
        os.environ[key] = '1'
    sys.path.insert(0, str(app / 'engine'))
    import ipc
    import providers
    import sources
    from local_cpu import open_model, torch

    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    with patch.object(providers, '_post', forbid), patch.object(sources, '_download', forbid):
        meta = ipc.model_assets()
        # The public V4F loader requests three threads internally. Cap this
        # call in-process as well as the subsequent single-threaded cases.
        set_threads = torch.set_num_threads
        with patch.object(torch, 'set_num_threads', lambda n: set_threads(1)):
            model = open_model()
        require(model.bundle.dev.type == 'cpu' and torch.get_num_threads() == 1, 'single CPU thread')
        cases = []
        for domain in DOMAINS:
            for share in (False, True):
                with tempfile.TemporaryDirectory(prefix='v5e-context-', dir=os.environ.get('TEMP')) as tmp:
                    cases.append(case(Path(tmp), model, meta['personal'], domain, share))
    print(json.dumps(dict(ok=True, check='V5E.context', cpu_threads=torch.get_num_threads(), cases=cases,
                          mock_requests=sum(x['mock_requests'] for x in cases),
                          caption_or_reply_leaks=sum(x['caption_or_reply_leaks'] for x in cases)),
                     ensure_ascii=False, separators=(',', ':')))


if __name__ == '__main__':
    main()
