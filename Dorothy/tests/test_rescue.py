"""Exercise the same isolated pipe as the Windows window through a broken active profile."""
import contextlib,hashlib,json,os,sqlite3,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

class RecoveryUIContract(unittest.TestCase):
    @contextlib.contextmanager
    def open_pipe(self,folder):
        env={k:v for k,v in os.environ.items() if k.upper() in {
             'SYSTEMROOT','WINDIR','USERPROFILE','APPDATA','LOCALAPPDATA','TEMP','TMP',
             'PATH','PATHEXT','SYSTEMDRIVE','NUMBER_OF_PROCESSORS','COMSPEC','HOMEDRIVE','HOMEPATH'}}
        env.update(OMP_NUM_THREADS='2',OPENBLAS_NUM_THREADS='1',TORCH_HOME=str(folder/'scratch'))
        proc=subprocess.Popen([sys.executable,'-I','-B','-X','utf8','-W','error::ResourceWarning',
                 str(ROOT/'engine'/'ipc.py'),'--data',str(folder)],
                 env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                 text=True,encoding='utf8',cwd=ROOT)
        def request(op,expected=True,**params):
            proc.stdin.write(json.dumps(dict(op=op,**params),ensure_ascii=False)+'\n')
            proc.stdin.flush()
            line=proc.stdout.readline()
            self.assertTrue(line)
            result=json.loads(line)
            self.assertIs(result['ok'],expected,result.get('error'))
            return result
        try:
            yield request
        finally:
            try:
                if proc.poll() is None:
                    try:request('shutdown')
                    except BrokenPipeError:pass
                    proc.wait(timeout=30)
            finally:
                if proc.poll() is None:proc.kill();proc.wait()
                log=proc.stderr.read()
                proc.stdin.close();proc.stdout.close();proc.stderr.close()
            self.assertNotIn('ResourceWarning',log)
            self.assertNotIn('本轮虚构记录',log)
            self.assertEqual(proc.returncode,0)

    def test_recover_only_by_explicit_open_as_new_profile(self):
        with tempfile.TemporaryDirectory(prefix='dorothy-rescue-',dir=os.environ.get('TEMP')) as tmp:
            folder=Path(tmp)
            with self.open_pipe(folder) as q:
                uid=q('hello')['state']['id']
                d=q('begin',text='本轮虚构记录：窗台的风铃响了。')['draft']
                q('archive',action='save',expected=False)
                self.assertFalse((folder/'snapshots').exists())
                q('confirm',token=d['token'],digest=hashlib.sha256(d['reply'].encode()).hexdigest())
                q('care',kind='sleep')
                sid=q('archive',action='save')['saved']['id']
                self.assertEqual(q('archive',action='list')['copies'][0]['id'],sid)
                q('archive',action='open_copy',id=uid,expected=False)
                q('care',kind='wake')
            path=folder/(uid+'.db')
            self.assertTrue(path.is_file())
            with contextlib.closing(sqlite3.connect(path)) as db,db:
                db.execute("update state set binding=? where id=1",('0'*64,))
            before=hashlib.sha256(path.read_bytes()).digest()
            with self.open_pipe(folder) as q:
                result=q('hello')
                self.assertTrue(result['rescue'])
                self.assertNotIn('state',result)
                self.assertEqual(result['copies'][0]['id'],sid)
                q('begin',text='不可写',expected=False)
                q('archive',action='save',expected=False)
                q('archive',action='open_copy',id=uid,expected=False)
                q('archive',action='restore',id='../index.db',name='不通过',expected=False)
                result=q('archive',action='restore',id=sid,name='从副本回来')
                copy_id=result['added']['id']
                self.assertNotEqual(copy_id,uid)
                self.assertTrue(q('hello')['rescue'])
                with contextlib.closing(sqlite3.connect(folder/'index.db')) as db:
                    self.assertEqual(db.execute('select uid from current').fetchone()[0],uid)
                state=q('archive',action='open_copy',id=copy_id)['state']
                self.assertEqual(state['id'],copy_id)
                self.assertFalse(state['cloud'] or state['share'])
                self.assertEqual(state['turns'],1)
                self.assertTrue(state['body']['asleep'])
                self.assertEqual(q('begin',text='吃饭')['state']['turns'],1)
                self.assertTrue(q('status')['state']['body']['asleep'])
                self.assertFalse(q('care',kind='wake')['state']['body']['asleep'])
            self.assertEqual(before,hashlib.sha256(path.read_bytes()).digest())
            with contextlib.closing(sqlite3.connect(folder/'index.db')) as db:
                self.assertEqual(db.execute('select uid from current').fetchone()[0],copy_id)
                self.assertEqual(db.execute('select count(*) from people').fetchone()[0],2)

if __name__=='__main__':unittest.main()
