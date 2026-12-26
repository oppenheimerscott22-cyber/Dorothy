"""UTF-8, single request / single reply over parent-owned pipes. No TCP listener."""
from pathlib import Path
import sys,os,tempfile,json,hashlib,argparse,traceback
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path[:0]=[str(HERE),str(ROOT/'model'/'V4F')]

def reply(value):
    message=json.dumps(value,ensure_ascii=False,separators=(',',':'),allow_nan=False)
    sys.stdout.write(message+'\n')
    sys.stdout.flush()

def diagnostics(exc):
    # No request data, error message, chat, headers, credentials or absolute paths.
    loc=';'.join(f'{Path(f.filename).name}:{f.lineno}' for f in traceback.extract_tb(exc.__traceback__)[-5:])
    msg=f'{type(exc).__name__} {loc}'
    print(msg,file=sys.stderr,flush=True)
    return msg

def model_assets():
    root=ROOT/'model'
    lines=(root/'SHA256SUMS').read_text('utf8').splitlines()
    found=set()
    for row in lines:
        check,f=row.split('  ',1)
        if f in found:raise ValueError('duplicate inventory')
        found.add(f)
        p=(root/f).resolve(strict=True)
        if not p.is_relative_to(root) or not p.is_file():raise ValueError('path')
        with p.open('rb') as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()!=check:raise ValueError('model checksum')
    contents={f.relative_to(root).as_posix() for f in root.rglob('*') if f.is_file()
              and f.suffix in ('.npz','.py','.json')}
    if contents!=found:raise ValueError('incomplete model inventory')
    meta=json.loads((root/'V4F'/'inference.json').read_text('utf8'))
    if meta['purpose']!='desktop' or type(meta['personal'])!=bool:raise ValueError('model purpose')
    return meta

def main():
    sys.stdin.reconfigure(encoding='utf-8',errors='strict')
    sys.stdout.reconfigure(encoding='utf-8',errors='strict',newline='\n')
    cli=argparse.ArgumentParser()
    cli.add_argument('--data',type=Path,default=ROOT/'local')
    args=cli.parse_args()
    folder=args.data.resolve()
    scratch=folder/'scratch'
    scratch.mkdir(exist_ok=True,parents=True)
    tempfile.tempdir=str(scratch)
    app=None
    try:
        meta=model_assets()
        from local_cpu import open_model
        from core import Desktop
        from providers import Invalid,Offline
        import sqlite3
        shared=open_model()
        rescued=set()
        try:
            app=Desktop(folder,shared,active=meta['personal'])
        except Exception as cause:
            # A corrupt current file must never be quietly replaced by a new
            # individual. A good owned backup can be opened as a distinct copy.
            import profile_archive as archive
            which=diagnostics(cause)
            try:backups=archive.listing(folder)
            except Invalid as e:
                reply(dict(ok=False,fatal=True,error='原档保留。'+str(e)+' 诊断：'+which))
                return 2
            if not backups:
                reply(dict(ok=False,fatal=True,error='当前档案未能打开，原档保留。请检查存储空间和档案占用。'
                     '未找到完整备份，可将自己保存的同版 .dory 文件放入 local\\snapshots 后重新载入。诊断：'+which))
                return 2
        for line in sys.stdin:
            try:
                if len(line)>96000:raise Invalid('请求过长。')
                q=json.loads(line)
                if isinstance(q,dict) and q.get('op')=='shutdown':
                    reply(dict(ok=True))
                    break
                if app is not None:
                    result=app.handle(q)
                elif not isinstance(q,dict):raise Invalid('请求格式不符。')
                elif q.get('op')=='hello':
                    result=dict(rescue=True,copies=archive.listing(folder))
                elif q.get('op')=='archive' and q.get('action')=='restore':
                    added=archive.restore(folder,shared,q.get('id'),q.get('name'))
                    rescued.add(added['id'])
                    result=dict(rescue=True,added=added)
                elif (q.get('op')=='archive' and q.get('action')=='open_copy' and
                      isinstance(q.get('id'),str) and q['id'] in rescued):
                    archive.activate_copy(folder,shared,q['id'])
                    app=Desktop(folder,shared,active=meta['personal'])
                    result=app.view('已打开恢复副本。原档保留，语言服务和共享已关闭。')
                else:raise Invalid('当前只能从本机备份恢复独立副本。')
                reply(dict(ok=True,**result))
            except (Invalid,Offline) as e:reply(dict(ok=False,error=str(e)))
            except (OSError,sqlite3.Error) as e:
                diagnostics(e)
                # The transaction may already be durable (e.g. an error
                # while reading back its view). Reopen before another write.
                reply(dict(ok=False,fatal=True,error='本地存储操作中断，请检查磁盘空间或占用，再重新载入核对。'))
                return 2
            except Exception as e:
                code=diagnostics(e)
                reply(dict(ok=False,fatal=True,error='本轮状态待核对，请重新载入档案。诊断：'+code))
                return 2
    except Exception as e:
        code=diagnostics(e)
        reply(dict(ok=False,fatal=True,error='模型或档案载入失败。已停止启动，原始数据仍保留。诊断：'+code))
        return 2
    finally:
        if app is not None:app.close()
    return 0

if __name__=='__main__':raise SystemExit(main())
