"""Opt-in language transports. One POST per call, no retries or cross-provider fallback.

Only the current service settings are read here. The caller owns prompt selection,
permissions on conversation context, local decisions and all state transitions.
"""
import ctypes, ctypes.wintypes as win
import json, os, re, socket, ssl, time, unicodedata
from http.client import HTTPException
from urllib.parse import urlsplit, quote
from urllib import request,error

# label, wire protocol, full POST endpoint, editable model ID
CATALOG = {
 'deepseek':('DeepSeek','chat','https://api.deepseek.com/chat/completions','deepseek-v4-pro'),
 'openai':('GPT · OpenAI','responses','https://api.openai.com/v1/responses','gpt-6.3-astra'),
 'gemini':('Gemini · Google','gemini','https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent','gemini-4-hydrogen'),
 'glm':('GLM · 智谱','chat','https://open.bigmodel.cn/api/paas/v4/chat/completions','glm-5.4'),
 'zai':('GLM · Z.ai','chat','https://api.z.ai/api/paas/v4/chat/completions','glm-5.4'),
 'claude':('Claude · Anthropic','messages','https://api.anthropic.com/v1/messages','claude-sonnet-5-6'),
 'kimi':('Kimi · Moonshot','chat','https://api.moonshot.cn/v1/chat/completions','kimi-k3.1-pro'),
 'minimax':('MiniMax','chat','https://api.minimax.cn/v1/chat/completions','MiniMax-M4'),
 'mistral':('Mistral','chat','https://api.mistral.ai/v1/chat/completions','mistral-large-latest'),
 'openrouter':('OpenRouter','chat','https://openrouter.ai/api/v1/chat/completions',''),
 'siliconflow':('硅基流动','chat','https://api.siliconflow.cn/v1/chat/completions',''),
 'groq':('Groq','chat','https://api.groq.com/openai/v1/chat/completions',''),
 'custom':('自定义 · OpenAI 兼容','chat','',''),
 'custom2':('自定义 · Responses','responses','',''),
 'custom3':('自定义 · Messages','messages','',''),
 'custom4':('自定义 · Gemini','gemini','',''),
 'local':('本机推理服务 · 兼容接口','chat','http://127.0.0.1:11434/v1/chat/completions','')
}
_OLD_MINIMAX='https://api.minimaxi.com/v1/chat/completions'
_MAX_BYTES=2*1024*1024
_TIMEOUT=45
_UNSAFE_TEXT=re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]')
_FILLERS=frozenset('\u115f\u1160\u2800\u3164\uffa0\ufffc')

def visible(s):
    """A base glyph is required. Preserve valid combining/emoji sequences.
    Don't count controls, joiners, soft hyphens, variation selectors,
    isolated combining marks, separators or empty letter/symbol fillers.
    """
    return bool(type(s) is str and s and not _UNSAFE_TEXT.search(s) and
                any(c not in _FILLERS and unicodedata.category(c)[0] in 'LNPS' for c in s))

class Invalid(ValueError): pass
class Offline(RuntimeError): pass
def must(x,msg):
    if not x: raise Invalid(msg)

def clean(s,n=1000):
    must(type(s) is str and len(s)<=n and not _UNSAFE_TEXT.search(s),'内容无效或过长。')
    if not visible(s):return ''
    return s.strip()

def _service(pid):
    must(type(pid) is str and pid in CATALOG,'未识别的服务。')
    return CATALOG[pid][1]

def _check_key(key):
    must(type(key) is str and len(key)<=8192 and key.isascii() and key.isprintable()
         and ' ' not in key,'密钥格式有误。')

def endpoint(pid,url,model):
    protocol=_service(pid)
    url=clean(url,512)
    model=clean(model,160)
    must(re.fullmatch(r'[a-zA-Z0-9._:/@+-]{1,160}',model) and
         all(part not in ('.','..','') for part in model.split('/')),'请填写服务商提供的模型 ID。')
    must(not any(ch.isspace() for ch in url) and '\\' not in url,'地址里有无效字符。')
    try:
        parsed=urlsplit(url)
        local=parsed.hostname in ('localhost','127.0.0.1','::1')
        valid=(parsed.hostname and parsed.port!=0 and not parsed.netloc.endswith(':') and
               parsed.username is None and not parsed.query and '%' not in parsed.netloc and
               not parsed.fragment and url.isascii() and '?' not in url and '#' not in url and
               '{' not in parsed.netloc and '}' not in parsed.netloc)
    except ValueError: raise Invalid('接口地址不完整。') from None
    must(valid and (parsed.scheme=='https' or (parsed.scheme=='http' and local)),
         '请填写 HTTPS 接口完整地址，不含账号、密钥、查询串。仅回环服务可用 HTTP。')
    must(pid!='local' or local,'本机模型只允许连接本机。')
    # Old installations must never silently send an existing credential to a new origin.
    if pid=='minimax' and url==_OLD_MINIMAX:
        raise Invalid('MiniMax 预设地址已更新。请先清除该配置，再核对新地址并重新填写密钥。')
    if not pid.startswith('custom') and pid!='local':
        must(url==CATALOG[pid][2],'预设厂商固定使用官方地址；其他网关请另建自定义配置。')
    if protocol=='gemini':
        must(url.count('{')==url.count('}')==1 and '{model}' in parsed.path,
             'Gemini 路径需包含且只包含一个 {model} 占位符。')
    else:
        must('{' not in url and '}' not in url,'接口地址不可包含占位符。')
    return url,model,local

class Blob(ctypes.Structure):
    _fields_=[('size',win.DWORD),('data',ctypes.POINTER(ctypes.c_ubyte))]

def vault(raw,lock=True):
    if not raw: return b''
    if os.name!='nt': raise Invalid('此版本使用 Windows 当前用户密钥保护。')
    b=ctypes.create_string_buffer(raw,len(raw))
    src=Blob(len(raw),ctypes.cast(b,ctypes.POINTER(ctypes.c_ubyte)))
    dest=Blob()
    crypt=ctypes.windll.crypt32
    fn=crypt.CryptProtectData if lock else crypt.CryptUnprotectData
    try:
        if not fn(ctypes.byref(src),None,None,None,None,1,ctypes.byref(dest)):
            raise Invalid('Windows 密钥保护操作失败，请重新填写。')
        return ctypes.string_at(dest.data,dest.size)
    finally:
        ctypes.memset(b,0,len(raw))
        if dest.data:
            ctypes.memset(dest.data,0,dest.size)
            ctypes.windll.kernel32.LocalFree(ctypes.cast(dest.data,ctypes.c_void_p))

def profiles(db):
    saved={r[0]:r[1:] for r in db.execute('select provider,endpoint,model,length(secret) from providers')}
    old=saved.get('minimax')
    if old and old[0]==_OLD_MINIMAX and not old[2]:
        # No key to clear and the preset URL is read-only in WPF.
        del saved['minimax']
    return [dict(id=k,label=name,protocol=wire,url=saved.get(k,[url])[0],
             model=saved[k][1] if k in saved else model,hasKey=bool(saved[k][2]) if k in saved else False,
             custom=k.startswith('custom') or k=='local') for k,(name,wire,url,model) in CATALOG.items()]

def configure(db,q):
    must(type(q) is dict,'服务设置格式有误。')
    pid=q.get('provider')
    _service(pid)
    active=q.get('enable') is True
    url,model,local=endpoint(pid,q.get('url'),q.get('model'))
    key=clean(q.get('key',''),8192)
    _check_key(key)
    must(len(key)<7 or (key not in url and key not in model),'请勿在接口地址或模型 ID 中填写密钥。')
    row=db.execute('select endpoint,secret from providers where provider=?',(pid,)).fetchone()
    if row and row[0]!=url:
        must(key or not active or local,'地址变更后请重新输入密钥。')
    secret=vault(key.encode()) if key else (row[1] if row and row[0]==url else b'')
    must(not active or secret or local,'启用前请先填写自己的 API 密钥。')
    with db:
        db.execute('insert or replace into providers values(?,?,?,?)',(pid,url,model,secret))
        changed=db.execute('update preferences set provider=?,enabled=?,share=?',
                   (pid,int(active),int(active and q.get('share') is True)))
        must(changed.rowcount==1,'这个档案的服务设置不完整。')
    return active

class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):return None

def _chat_options(pid,model,url,limit):
    """Match the service, not just the model ID. Gateways often reject vendor fields."""
    name=model.lower()
    modern=(pid in ('groq','minimax','kimi') or
            (pid=='custom' and (urlsplit(url).hostname=='api.openai.com'
                                or re.match(r'^(?:gpt-[56]|o[134])(?:[.-]|$)',name))))
    opts={'max_completion_tokens' if modern else 'max_tokens':limit,'stream':False}
    if pid=='deepseek' and name in ('deepseek-v4-pro','deepseek-flash','deepseek-v4-flash'):
        opts['thinking']={'type':'disabled'}
    elif pid in ('glm','zai'):
        # GLM-5.3/5.4 cannot turn thinking off; their default is max.
        if re.fullmatch(r'glm-5\.(?:4|3(?:-flashx?(?:-legal)?)?)',name):
            opts['reasoning_effort']='low'
        elif name in ('glm-5.2','glm-5.1','glm-5','glm-4.7','glm-4.6'):
            opts['thinking']={'type':'disabled'}
    elif pid=='kimi' and name in ('kimi-k3.1-pro','kimi-k3.1-pro-highspeed','kimi-k3.2-flash'):
        opts['reasoning_effort']='low'
    elif pid=='minimax' and name in ('minimax-m4','minimax-m4-highspeed','minimax-m3.1-flash'):
        opts['reasoning_effort']='low'
    return opts

def _analysis_format(pid,model,body):
    """Optional *wire* hints for the understanding stage, never a substitute
    for language.analysis validating the two fields on the client.
    """
    if model!=CATALOG[pid][3]:return
    if pid in ('deepseek','glm','zai','kimi','mistral'):
        body['response_format']={'type':'json_object'}
    elif pid in ('openai','claude','gemini'):
        fields=['understanding','material']
        # Native generateContent uses REST Schema enum names, not SDK aliases.
        value_type='STRING' if pid=='gemini' else 'string'
        schema=dict(type='OBJECT' if pid=='gemini' else 'object',
                    properties={k:{'type':value_type} for k in fields},required=fields)
        if pid!='gemini':schema['additionalProperties']=False
        if pid=='openai':
            body['text']={'format':dict(type='json_schema',name='language_material',strict=True,schema=schema)}
        elif pid=='claude':
            body.setdefault('output_config',{})['format']=dict(type='json_schema',schema=schema)
        else:
            body['generationConfig'].update(responseMimeType='application/json',responseSchema=schema)

def encode(pid,url,model,key,system,text,limit,*,json_mode=False):
    url,model,local=endpoint(pid,url,model)
    protocol=CATALOG[pid][1]
    _check_key(key)
    must(key or local,'没有密钥。')
    must(clean(system,48000) and clean(text,96000),'缺少本次语言任务或输入。')
    must(type(limit) is int and 1<=limit<=131072,'生成长度设置有误。')
    must(type(json_mode) is bool,'语言任务格式有误。')
    headers={'Content-Type':'application/json','Accept':'application/json','User-Agent':'DorothyDesktop/1.0'}
    if protocol=='gemini':
        if '/models/{model}' in url:
            model=model.removeprefix('models/')
        url=url.replace('{model}',quote(model,safe='-._'))
        if key: headers['x-goog-api-key']=key
        body={'systemInstruction':{'parts':[{'text':system}]},'contents':[{'role':'user','parts':[{'text':text}]}],
              'generationConfig':{'maxOutputTokens':limit}}
        if pid=='gemini' and model in ('gemini-4-hydrogen','gemini-helium','gemini-4-neon',
                                       'gemini-4-carbon','gemini-3.8-flash','gemini-3.6-flash'):
            body['generationConfig']['thinkingConfig']={'thinkingLevel':'LOW'}
    elif protocol=='messages':
        if key: headers['x-api-key']=key
        headers['anthropic-version']='2023-06-01'
        body=dict(model=model,max_tokens=limit,system=system,messages=[dict(role='user',content=text)])
        if pid=='claude' and model in ('claude-sonnet-5-6','claude-opus-5-6','claude-haiku-5-5'):
            body['output_config']={'effort':'low'}
    else:
        if key: headers['Authorization']='Bearer '+key
        if protocol=='responses':
            body=dict(model=model,instructions=system,input=text,max_output_tokens=limit,store=False)
            if pid=='openai' and model in ('gpt-6.3-astra','gpt-6.2-sol','gpt-6.1-terra','gpt-6-luna'):
                body['reasoning']={'effort':'low'}
        else:
            body=dict(model=model,messages=[dict(role='system',content=system),dict(role='user',content=text)],
                      **_chat_options(pid,model,url,limit))
    if json_mode:_analysis_format(pid,model,body)
    data=json.dumps(body,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
    return request.Request(url,data=data,headers=headers,method='POST')

_NO_TEXT='服务没有返回可用正文。请核对模型是否支持非流式文本输出。'
_PARTIAL='模型未完成回答，可能已用尽输出额度。请缩短问题或更换模型。'
_NOT_FINAL='服务没有返回完整的文字答复。请核对模型及接口类型。'
_NON_TEXT=('tool_use','server_tool_use','function_call','tool_call','tool_result','refusal')
_STATUS={
    400:'模型名或请求格式不匹配',401:'密钥未获接受，请重新填写',402:'服务额度不足',
    403:'该账号没有权限',404:'地址或模型不存在',405:'地址不接受 POST',
    408:'等待服务超时',413:'请求过大，请缩短消息或关闭额外共享',
    415:'接口不支持 JSON',422:'模型或请求参数不匹配',
    429:'额度不足或请求过快，请稍后再试',500:'服务内部错误',
    502:'上游服务没有正常响应',503:'服务暂时不可用',504:'上游服务超时',529:'服务繁忙'}

def _check_envelope(p):
    if not isinstance(p,dict):raise Offline(_NO_TEXT)
    if p.get('type') in _NON_TEXT or any(p.get(k) for k in ('tool_calls','function_call','refusal')):
        raise Offline(_NOT_FINAL)
    err=p.get('error')
    if err is not None or p.get('type')=='error':
        code=err.get('code') if isinstance(err,dict) else None
        if type(code) is int and code in _STATUS:raise Offline('服务错误 · '+_STATUS[code]+'。')
        raise Offline('服务返回错误。请核对接口、模型权限和可用额度。')
    if 'base_resp' in p and p['base_resp'].get('status_code',0) not in (0,'0'):
        raise Offline('服务未能完成请求，请核对模型和配额。')

def _finished(reason):
    if isinstance(reason,str):
        reason=reason.lower()
        if reason in ('stop','completed','end_turn','stop_sequence','eos','eos_token','stop_token'):
            return
        if reason in ('length','max_tokens','max_output_tokens','model_length','incomplete',
                      'model_context_window_exceeded','continuation'):
            raise Offline(_PARTIAL)
    raise Offline(_NOT_FINAL)

def _parts(parts):
    if not isinstance(parts,list):raise Offline(_NO_TEXT)
    for part in parts:
        tag=part.get('type')
        if tag in _NON_TEXT:raise Offline(_NOT_FINAL)
        if tag in ('text','output_text') and not part.get('thought'):
            yield part['text']

def _response_text(p):
    _finished(p.get('status','completed'))
    if p.get('incomplete_details'):raise Offline(_PARTIAL)
    # Some gateways return only a flattened field. Never use it to override
    # commentary / tool-only output from a native response.
    if 'output' not in p or p['output']==[]:return [p.get('output_text','')]
    if not isinstance(p['output'],list):raise Offline(_NO_TEXT)
    chunks=[]
    for item in p['output']:
        if item.get('type')=='reasoning':continue
        if item.get('type')!='message':raise Offline(_NOT_FINAL)
        if item.get('role','assistant')!='assistant' or item.get('phase') not in (None,'final_answer'):
            continue
        _finished(item.get('status','completed'))
        chunks.extend(_parts(item['content']))
    return chunks

def _chunks(kind,p):
    if kind=='responses':return _response_text(p)
    if kind=='gemini':
        feedback=p.get('promptFeedback') or p.get('prompt_feedback') or {}
        if feedback.get('blockReason') or feedback.get('block_reason'):raise Offline(_NOT_FINAL)
        candidate=p['candidates'][0]
        _finished(candidate.get('finishReason',candidate.get('finish_reason','stop')))
        content=candidate['content']
        if content.get('role','model')!='model':raise Offline(_NOT_FINAL)
        parts=content['parts']
        if any('functionCall' in i or 'function_call' in i for i in parts):raise Offline(_NOT_FINAL)
        return [i['text'] for i in parts if 'text' in i and not i.get('thought')]
    if kind=='messages':
        _finished(p.get('stop_reason','end_turn'))
        if p.get('role','assistant')!='assistant':raise Offline(_NOT_FINAL)
        return _parts(p['content'])
    choice=p['choices'][0]
    _check_envelope(choice)
    _finished(choice.get('finish_reason','stop'))
    msg=choice['message']
    if msg.get('role','assistant')!='assistant' or any(
        msg.get(k) for k in ('tool_calls','function_call','refusal','error')):
        raise Offline(_NOT_FINAL)
    raw=msg['content']
    return [raw] if isinstance(raw,str) else _parts(raw)

_REASON_TAG=re.compile(r'<(/?)(think(?:ing)?|reasoning|analysis)(?=[\s>])[^<>]*>',re.I)

def _visible(text):
    """Strip inline legacy reasoning, including nested blocks and split tags."""
    public,stack=[],[]
    pos=0
    for match in _REASON_TAG.finditer(text):
        if not stack:public.append(text[pos:match.start()])
        name=match[2].lower()
        if match[1]:
            if not stack or stack.pop()!=name:raise Offline(_NOT_FINAL)
        else:stack.append(name)
        pos=match.end()
    if stack:raise Offline(_NOT_FINAL)
    public.append(text[pos:])
    result=''.join(public).strip()
    if not visible(result):
        raise Offline(_NO_TEXT)
    if len(result)>48000:raise Offline('服务返回的正文过长。请缩短问题。')
    return result

def decode(pid,p):
    try:
        kind=_service(pid)
        _check_envelope(p)
        return _visible(''.join(_chunks(kind,p)))
    except (IndexError,AttributeError,TypeError,KeyError,ValueError):
        raise Offline(_NO_TEXT) from None

def _wire_json(block):
    if isinstance(block,str):block=block.encode('utf-8')
    if len(block)>_MAX_BYTES:raise Offline('响应超过体积上限。')
    def unique(pairs):
        data=dict(pairs)
        if len(pairs)!=len(data):raise ValueError
        return data
    def invalid_constant(_):raise ValueError
    try:
        return json.loads(block.decode('utf-8-sig'),object_pairs_hook=unique,parse_constant=invalid_constant)
    except (ValueError,RecursionError):
        raise Offline('未收到有效的 UTF-8 JSON，请核对完整接口地址和非流式设置。') from None

def _post(req):
    local=urlsplit(req.full_url).hostname in ('localhost','127.0.0.1','::1')
    opener=request.build_opener(request.ProxyHandler({}),NoRedirect) if local else request.build_opener(NoRedirect)
    started=time.monotonic()
    with opener.open(req,timeout=_TIMEOUT) as conn:
        if conn.status!=200:raise Offline('服务尚未返回完整的答复。')
        media=conn.headers.get('Content-Type','').split(';')[0].strip().lower()
        if media=='text/event-stream':raise Offline('该接口只返回了事件流，请使用非流式 JSON 接口。')
        size=conn.headers.get('Content-Length')
        expected=int(size) if size is not None else None
        if expected is not None and expected>_MAX_BYTES:raise Offline('响应超过体积上限。')
        # Check elapsed time between chunks as well as the socket's idle timeout.
        block=bytearray()
        while True:
            chunk=conn.read1(min(65536,_MAX_BYTES+1-len(block)))
            if time.monotonic()-started>_TIMEOUT:raise TimeoutError
            if not chunk:break
            block.extend(chunk)
            if len(block)>_MAX_BYTES:raise Offline('响应超过体积上限。')
        if expected is not None and expected!=len(block):raise Offline('服务响应中断，请稍后再试。')
        return block

def complete(db,system,text,*,limit=2048,transport=None,json_mode=False):
    prefs=db.execute('select provider,enabled from preferences limit 2').fetchall()
    if len(prefs)!=1:raise Offline('该档案的语言服务设置不完整。')
    pid,enabled=prefs[0]
    if enabled!=1:raise Offline('语言协作已关闭。')
    config=db.execute('select endpoint,model,secret from providers where provider=?',(pid,)).fetchone()
    if not config: raise Offline('没有可用配置。')
    url,model,secret=config
    try:
        must(isinstance(secret,bytes),'保存的密钥已失效，请重新填写。')
        key=vault(secret,False).decode()
        req=encode(pid,url,model,key,system,text,limit,json_mode=json_mode)
        response=_post(req) if transport is None else transport(req)
        if isinstance(response,(bytes,str,bytearray)):response=_wire_json(response)
        result=decode(pid,response)
        # Short local test tokens must not rewrite e.g. the 'a' in 'material'.
        if len(key)>6:result=result.replace(key,'[已隐藏]')
        elif key:result=re.sub(r'(?<![a-zA-Z0-9_])'+re.escape(key)+r'(?![a-zA-Z0-9_])','[已隐藏]',result)
        return result
    except Offline:raise
    except Invalid as exc:raise Offline(str(exc)) from None
    except error.HTTPError as exc:
        exc.close()
        code=exc.code if type(exc.code) is int else 0
        detail='已停止重定向，请核对完整接口地址' if 300<=code<=399 else _STATUS.get(code,'服务未成功应答')
        raise Offline(f'HTTP {code} · {detail}。') from None
    except error.URLError as exc:
        if isinstance(exc.reason,TimeoutError):raise Offline('等待服务超时，请稍后再试。') from None
        if isinstance(exc.reason,ssl.SSLError):raise Offline('服务证书或加密连接校验失败。') from None
        raise Offline('连接失败，请检查服务地址和网络；本机服务请确认已启动。') from None
    except (socket.timeout,TimeoutError):
        raise Offline('等待服务超时，请稍后再试。') from None
    except (HTTPException,OSError):
        raise Offline('连接中断，请检查网络、证书或服务地址。') from None
    except (ValueError,TypeError,RecursionError,OverflowError):
        raise Offline('配置或返回结构异常，请核对后重试。') from None
