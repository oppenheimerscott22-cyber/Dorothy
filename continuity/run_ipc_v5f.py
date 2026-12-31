"""Use the installed portable IPC protocol, a fresh profile and loopback fakes only."""
import hmac, json, os, sys, time, tempfile, subprocess, threading
from http.server import HTTPServer, BaseHTTPRequestHandler
from http.client import HTTPConnection
from contextlib import ExitStack, closing
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
import hub, qq_source, panel


def check(app):
    got=[]
    class Echo(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def do_POST(self):
            assert self.headers["Authorization"]=="Bearer synthetic_only"
            msg=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path=="/get_login_info":
                result={"user_id":10001}
            else:
                assert self.path=="/send_private_msg" and msg["user_id"]==10002
                assert msg["auto_escape"] and msg["message"]
                got.append(True)
                result={"message_id":12345}
            raw=json.dumps(dict(status="ok",retcode=0,data=result)).encode()
            self.send_response(200)
            self.send_header("Content-Length",str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    with tempfile.TemporaryDirectory(prefix="V5F-IPC-") as d, ExitStack() as stack:
        base=Path(d).resolve()
        if (app/"engine"/"isolated.preview").is_file():
            base=base/".dorothy-preview"
            base.mkdir()
        local=base/"local"
        cache=base/"DorothyChannelsPilot"/"v1"
        env={**os.environ, "LOCALAPPDATA":str(base)}
        cmd=[app/"runtime/python.exe","-I","-B","-X","utf8",app/"engine/ipc.py","--data",local]
        proc=stack.enter_context(subprocess.Popen(cmd,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                  text=True,encoding="utf8",cwd=app,creationflags=subprocess.CREATE_NO_WINDOW))
        def ask(op,**fields):
            print(json.dumps({"op":op,**fields}),file=proc.stdin,flush=True)
            packet=json.loads(proc.stdout.readline())
            assert packet["ok"],op
            return packet
        assert ask("hello")["state"]["turns"]==0
        assert ask("channel_tick")["sync"]=="off"
        uid,contact=hub.state(local).binding
        key=os.urandom(32)
        bot=stack.enter_context(HTTPServer(("127.0.0.1",0),Echo))
        threading.Thread(target=bot.serve_forever,daemon=True).start()
        stack.callback(bot.shutdown)
        cfg=dict(uid=uid,contact=contact,key=key.hex(),lease=os.urandom(16).hex(),root=str(local),
                 consent="V5F",qq="10001",peer="10002",qq_reply=True,qq_api=bot.server_port,
                 qq_token="synthetic_only")
        host=hub.Hub(local,hub.Ledger(cache,key),cfg)
        panel.save(cache/"preferences.dpapi",cfg)
        stack.callback(host.disarm)
        secret=os.urandom(24)
        incoming=stack.enter_context(qq_source.serve(0,"10001",["10002"],secret,host.incoming))
        stack.callback(incoming.shutdown)
        raw=json.dumps(dict(post_type="message",message_type="private",sub_type="friend",message_id=-76,
                        time=int(time.time()),self_id=10001,user_id=10002,message="今天在小桥边看到了两只白鹭。")).encode()
        headers={"Content-Type":"application/json","X-Self-ID":"10001",
                 "X-Signature":"sha1="+hmac.digest(secret,raw,"sha1").hex()}
        for _ in range(2):
            with closing(HTTPConnection("127.0.0.1",incoming.server_port,timeout=5)) as sender:
                sender.request("POST","/",raw,headers)
                with sender.getresponse() as r:
                    assert r.status==204
        host.pulse()
        assert (cache/"v5f.ready").exists()
        done=ask("channel_tick")
        assert done["sync"]=="settled",done["sync"]
        assert done["state"]["turns"]==1 and got==[True]
        assert ask("channel_tick")["sync"]=="idle"
        assert len(hub.desktop_rows(local,host.check(),"白鹭"))==1
        graph=ask("atlas",uid=uid,peer=contact,query="白鹭")
        assert graph["total"]==1 and graph["center"]["channel"]=="QQ"
        assert ask("status")["state"]["turns"]==1 and got==[True]
        progress=ask("growth",uid=uid,peer=contact,action="show")["state"]["adaptation"]
        assert progress["clean"]==1 and progress["pairs"]==0 and progress["norm"]==0.
        host.disarm()
        assert ask("channel_tick")["sync"]=="off"
        ask("shutdown")
        assert proc.wait(15)==0 and len(got)==1
    print("PASS V5F IPC: signed loopback x2 -> live portable engine -> one fake OneBot ack -> 1 turn -> panel lookup + atlas -> stop")


if __name__=="__main__":
    check(Path(sys.argv[1]).resolve())
