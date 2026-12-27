"""Offline updater tests. No installed user directory or online accounts."""
import hashlib, io, json, os, shutil, sys, tempfile, unittest, zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import updater as u

def sample(tag='v1.4.2',extra=None):
    b=io.BytesIO()
    with zipfile.ZipFile(b,'w') as z:
        for k in ('Dorothy.exe','updater.py','engine/ipc.py','runtime/python.exe','model/V4F/full.npz'):
            z.writestr('Dorothy/'+k,'fake')
        z.writestr('Dorothy/version.txt',tag)
        if extra:z.writestr(extra,'must not extract')
    raw=b.getvalue()
    # Windows ZipFile.writestr normalizes separators. Restore the literal
    # nonstandard name in both ZIP headers for the rejection fixture.
    if extra and '\\' in extra:
        raw=raw.replace(extra.replace('\\','/').encode(),extra.encode())
    return raw

def publication(blob,tag='v1.4.2'):
    name='Dorothy-'+tag[1:]+'-windows-x64.zip'
    url=u.WEB+tag+'/'+name
    checksum=hashlib.sha256(blob).hexdigest()
    item=dict(name=name,browser_download_url=url,state='uploaded',size=len(blob),digest='sha256:'+checksum)
    side=dict(name=name+'.sha256',browser_download_url=url+'.sha256',state='uploaded',size=97)
    return dict(draft=False,prerelease=False,tag_name=tag,assets=[item,side])

class UpdaterTests(unittest.TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.local=self.home/'local'
        self.local.mkdir()
        self.cache=self.home/'.dorothy-updates'
        self.enterContext(patch.object(u,'CACHE',self.cache))
        # Fixtures use kilobytes. Exercise both disk paths independently of the host.
        self.capacity=self.enterContext(patch.object(u.shutil,'disk_usage'))
        self.capacity.return_value.free=8*1024**3
        self.enterContext(redirect_stdout(io.StringIO()))
        for k in ('index.db','history.db','history.db-wal','snapshots/one.dory','.preferences'):
            p=self.local/k
            p.parent.mkdir(exist_ok=True)
            p.write_bytes(os.urandom(83))
        self.original=self.data(self.local)
    def data(self,root):
        return {k:u.sha(root/k) for k in u.files(root)}
    def tearDown(self):
        self.assertEqual(self.original,self.data(self.local))

    def stage(self,blob,damaged=False):
        data=publication(blob)
        item=data['assets'][0]
        def fetch(url):
            if url==u.API:return io.BytesIO(json.dumps(data).encode())
            if url==item['browser_download_url']:return io.BytesIO(blob[:-1]+b'X' if damaged else blob)
            self.assertEqual(url,item['browser_download_url']+'.sha256')
            return io.BytesIO((item['digest'][7:]+'  '+item['name']).encode())
        with patch.object(u,'open_url',fetch):
            u.check('v1.4.1',True)

    def test_low_space_blocks_update_without_touching_profiles(self):
        self.capacity.return_value.free=512*1024**2
        with self.assertRaisesRegex(ValueError,'space'):
            self.stage(sample())
        self.assertFalse((self.cache/'pending.json').exists())
        self.assertFalse((self.cache/'package.zip').exists())

    def test_no_downgrade_and_exact_release(self):
        d=publication(sample())
        for tag in ['v1.4.2','v1.4.10','v2.0.0']:
            self.assertIsNone(u.release(d,tag))
        for flag in ('draft','prerelease'):
            with self.assertRaises(ValueError):u.release({**d,flag:True},'v1.4.1')
        for tag in ('v1.4.3-beta','v1.4.2/../local','1.4.3'):
            with self.assertRaises(ValueError):u.version(tag)
        d['assets'][0]['browser_download_url']='https://example.org/other'
        with self.assertRaises(ValueError):u.release(d,'v1.4.1')
        for url in ('http://github.com/', 'https://github.com.bad.example/', 'https://other.example/'):
            with self.assertRaises(ValueError):u.trusted(url)

    def test_disabled_and_daily_cooldown(self):
        self.cache.mkdir()
        off=self.cache/'disabled'
        off.touch()
        with patch.object(u,'open_url',side_effect=AssertionError):
            u.check('v1.4.1',True)
            off.unlink()
            u.save(self.cache/'checked','v1.4.1')
            u.check('v1.4.1',True)

    def test_bad_download_and_disconnection(self):
        with self.assertRaises(ValueError):self.stage(sample(),True)
        with patch.object(u,'open_url',side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):u.check('v1.4.1',False)
        self.assertFalse((self.cache/'pending.json').exists())
        self.assertFalse((self.cache/'download.part').exists())

    def test_tamper_after_download(self):
        self.stage(sample())
        (self.cache/'package.zip').write_bytes(b'corrupt')
        with self.assertRaises(ValueError):u.activate(self.home,'v1.4.1')
        self.assertFalse((self.cache/'active').exists())

    def test_zip_cannot_supply_local_or_escape(self):
        for path in ('Dorothy/local/index.db','Dorothy/LOCAL/index.db','Dorothy/engine/../local/index.db',
                     'Dorothy/model/bad:stream','Dorothy/engine/CON.txt','Dorothy/runtime/../wrong',
                     'Dorothy/engine/a\\b','Dorothy/.dorothy-updates/active'):
            with tempfile.TemporaryDirectory() as directory:
                with self.assertRaises(ValueError):u.unpack(io.BytesIO(sample(extra=path)),Path(directory).resolve())

    def test_bad_compatibility_preserves_active(self):
        self.stage(sample())
        u.save(self.cache/'active','v1.4.1')
        def fail(_,copy):
            (copy/'history.db').write_bytes(b'bad migration')
            raise ValueError('incompatible')
        with self.assertRaisesRegex(ValueError,'incompatible'):u.activate(self.home,'v1.4.1',fail)
        self.assertEqual((self.cache/'active').read_text(),'v1.4.1')
        self.assertFalse((self.cache/'v1.4.2').exists())

    def test_live_change_blocks_switch(self):
        self.stage(sample())
        def edit(*args):
            (self.local/'history.db').write_bytes(b'new turn')
            self.original=self.data(self.local)
        with self.assertRaisesRegex(ValueError,'changed'):u.activate(self.home,'v1.4.1',edit)
        self.assertFalse((self.cache/'active').exists())

    def test_backup_and_switch(self):
        self.stage(sample())
        def probe(folder,trial):
            self.assertEqual(self.original,self.data(trial))
            (trial/'index.db').write_text('test change')
        u.activate(self.home,'v1.4.1',probe)
        self.assertEqual((self.cache/'active').read_text(),'v1.4.2')
        backup,=(self.cache/'backups').iterdir()
        self.assertEqual(self.original,self.data(backup))
        self.assertFalse((self.cache/'pending.json').exists())
        self.assertFalse((self.cache/'v1.4.2/local').exists())

if __name__=='__main__':unittest.main()
