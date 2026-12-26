"""End-to-end archive tests: production CPU weights, disposable directories only."""
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'engine'))
import ipc
from core import Desktop, checksum
from local_cpu import open_model, torch
import profile_archive as archive
import providers
import sources


class ProfileArchive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.meta = ipc.model_assets()
        cls.model = open_model()
        torch.set_num_threads(1)
        if cls.meta['purpose'] != 'desktop' or cls.model.bundle.dev.type != 'cpu':
            raise RuntimeError('production desktop CPU model required')

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(
            prefix='dorothy-copy-', dir=os.environ.get('TEMP'))))
        self.directory = self.root / 'snapshots'
        self.now = 1770000000.
        self.enterContext(patch.object(providers, '_post', side_effect=AssertionError('real POST')))
        self.enterContext(patch.object(sources, '_download', side_effect=AssertionError('real download')))
        self.calls = []
        self.app = self.desktop()
        self.addCleanup(lambda: self.app.close())

    def desktop(self, where=None):
        return Desktop(where or self.root, self.model, active=self.meta['personal'],
                       clock=lambda: self.now, transport=self.transport)

    def transport(self, request):
        self.calls.append(request.full_url)
        content = json.loads(json.loads(request.data)['messages'][-1]['content'])
        answer = ('这是保留的合成回复。' if 'form' in content else
                  '{"understanding":"合成问题","material":"合成说明"}')
        return {'choices': [{'message': {'content': answer}, 'finish_reason': 'stop'}]}

    def act(self, op, **fields):
        return self.app.handle(dict(op=op, **fields))

    def talk(self, text):
        self.now += 180
        draft = self.act('begin', text=text)['draft']
        return self.act('confirm', token=draft['token'], digest=checksum(draft['reply']))['state']['history'][0]

    def save(self):
        response = self.act('archive', action='save')
        self.assertIn(response['saved'], response['copies'])
        return response['saved']['id']

    def path(self, sid):
        p = self.directory / (sid + '.dory')
        self.assertEqual(p.resolve().parent, self.directory.resolve())
        return p

    def snapshot(self):
        # Compare the complete native state except the UID-specific binding.
        db = self.app.db
        return (
            db.execute('SELECT created,turns,version,body,learned,brain,digest,active FROM state').fetchone(),
            *(db.execute(f'SELECT * FROM {table} ORDER BY rowid').fetchall()
              for table in ('contacts', 'events', 'notes', 'words'))
        )

    def binding(self):
        return self.app.db.execute('SELECT binding FROM state').fetchone()[0]

    def current(self, root=None):
        with closing(sqlite3.connect((root or self.root) / 'index.db')) as db:
            return db.execute('SELECT uid FROM current').fetchall()

    def registered(self):
        return self.app.store.people(), self.current(), set(self.root.glob('*.db'))

    def test_live_boundary_preserves_all_personal_state_but_no_service_or_references(self):
        a = self.app.store.uid
        first = self.talk('我叫小雨')
        self.act('label', id=first['id'], domain='moment', name='薄雾')
        second = self.talk('记住：图书馆周末八点开门')
        self.act('label', id=second['id'], domain='bond', name='微风')
        hidden = self.talk('这一条已排除')
        self.act('edit', id=hidden['id'], kind='exclude')
        self.act('care', kind='feed')
        self.act('care', kind='sleep')
        self.act('care', kind='wake')
        current = self.act('contact', kind='add', name='合成来客乙')['state']['peer']
        self.talk('我叫小雨')
        item = self.act('inbox', action='add', kind='manual', source='独立资料源',
                        text='此处是额外导入的合成资料，绝不能作为相处经历进入副本。')['inbox']['items'][0]
        self.act('inbox', action='approve', id=item['id'])
        self.act('inbox', action='add', kind='manual', source='未读资料源',
                 text='另外一条待审文字，同样只能保留在原档案的独立资料库。')
        endpoint = 'https://fixture-archive.invalid/v1/chat/completions'
        self.act('config', provider='custom', url=endpoint, model='fixture-pipe-unused',
                 key='synthetic-not-a-real-key', enable=True, share=True)
        cloud = self.talk('请用一句话描述栀子花')
        self.assertEqual(cloud['reply'], '这是保留的合成回复。')
        self.assertEqual(self.calls, [endpoint, endpoint])
        self.act('care', kind='sleep')
        db = self.app.db
        # Make residual-page copying observable, even if the app uses encrypted key storage.
        with db:
            db.execute('INSERT INTO providers VALUES(?,?,?,?)',
                       ('custom2', endpoint, 'other-service-marker', b'fixture-blob-kept-out'))
            db.execute('CREATE TABLE fixture_private (marker TEXT)')
            db.execute('INSERT INTO fixture_private VALUES(?)', ('not-an-archive-field',))
        protected = db.execute("SELECT secret FROM providers WHERE provider='custom'").fetchone()[0]
        self.assertTrue(protected)
        before, old_binding = self.snapshot(), self.binding()
        sid = self.save()
        raw = self.path(sid).read_bytes()
        self.assertFalse(raw.startswith(b'SQLite format'))
        self.assertEqual({json.loads(line)[0] for line in raw.split(b'\n') if line},
                         {'Dorothy/profile/1', 'state', 'contacts', 'events', 'notes', 'words', 'end'})
        blocked = [b'fixture-archive.invalid', b'fixture-pipe-unused', b'other-service-marker',
                   b'fixture-blob-kept-out', b'not-an-archive-field', protected, b'synthetic-not-a-real-key',
                   '独立资料源'.encode(), '额外导入'.encode(), '待审文字'.encode(), '未读资料源'.encode()]
        for marker in blocked:
            self.assertNotIn(marker, raw)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(old_binding, self.binding())
        result = self.act('archive', action='restore', id=sid, name='分支试验')
        added = result['added']
        self.assertEqual(set(added), {'id', 'name', 'turns', 'version'})
        self.assertNotEqual(added['id'], a)
        self.assertEqual((result['state']['id'], self.current()), (a, [(a,)]))
        self.assertTrue(result['state']['cloud'] and result['state']['share'])
        self.assertEqual(before, self.snapshot())
        branch = self.act('select', id=added['id'])['state']
        self.assertEqual(branch['peer'], current)
        self.assertTrue(branch['body']['asleep'])
        self.assertEqual((branch['cloud'], branch['share']), (False, False))
        self.assertEqual(self.snapshot(), before)
        self.assertNotEqual(old_binding, self.binding())
        self.assertEqual(self.app.db.execute('SELECT * FROM providers').fetchall(), [])
        self.assertEqual(self.app.db.execute('SELECT * FROM preferences').fetchall(), [('deepseek', 0, 0)])
        self.assertFalse(self.app.db.execute("""SELECT 1 FROM sqlite_schema
                        WHERE name LIKE 'inbox_%' OR name='fixture_private'""").fetchone())
        new_db = (self.root / (added['id'] + '.db')).read_bytes()
        for marker in blocked:
            self.assertNotIn(marker, new_db)
        self.assertEqual(self.act('inbox', action='list')['inbox']['items'], [])
        self.act('care', kind='wake')
        self.assertIn('小雨', self.talk('我叫什么？')['reply'])
        self.assertEqual(self.app.store.turns, added['turns'] + 1)
        self.assertEqual(self.app.store.person.adapter.count, added['turns'])
        self.act('select', id=a)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(old_binding, self.binding())
        self.assertEqual(len(self.calls), 2)

    def test_portable_blank_and_populated_copies_to_an_independent_directory(self):
        self.assertEqual(archive.listing(self.root), [])
        self.assertFalse(self.directory.exists())
        blank = self.save()
        self.talk('记住：十月才去看银杏')
        self.talk('这是第二次测试。')
        original = self.snapshot()
        full = self.save()
        rows = self.act('archive', action='list')['copies']
        self.assertEqual([r['id'] for r in rows], [full, blank])
        self.assertEqual(rows[0]['bytes'], self.path(full).stat().st_size)
        self.assertEqual(set(rows[0]), {'id', 'name', 'created', 'turns', 'version', 'bytes'})
        self.assertRegex(rows[0]['created'], r'^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$')
        self.assertEqual((rows[0]['turns'], rows[1]['turns']), (2, 0))
        # Copy only .dory files; no database, index, user account or registry is shared.
        other = self.root / 'isolated'
        directory = other / 'snapshots'
        directory.mkdir(parents=True)
        for key in (blank, full):
            (directory / (key + '.dory')).write_bytes(self.path(key).read_bytes())
        self.assertEqual(archive.listing(other), rows)
        self.assertFalse((other / 'index.db').exists())
        fresh = archive.restore(other, self.model, blank, '空白分支')
        loaded = archive.restore(other, self.model, full, '完整分支')
        self.assertEqual(self.current(other), [])
        archive.activate_copy(other, self.model, loaded['id'])
        with closing(self.desktop(other)) as app:
            self.assertEqual(app.store.uid, loaded['id'])
            self.assertEqual(app.db.execute('SELECT created,turns,version,body,learned,brain,digest,active '
                                            'FROM state').fetchone(), original[0])
            self.assertEqual(app.handle(dict(op='select', id=fresh['id']))['state']['turns'], 0)
        self.assertEqual(self.snapshot(), original)
        self.assertEqual(self.calls, [])

    def test_damaged_active_profile_can_be_recovered_without_silently_switching(self):
        self.talk('记住：纸船放在西窗')
        sid = self.save()
        uid, original = self.app.store.uid, self.snapshot()
        self.app.close()
        bad = self.root / (uid + '.db')
        with closing(sqlite3.connect(bad)) as db, db:
            db.execute("UPDATE events SET response='演示损坏'")
        damaged = hashlib.sha256(bad.read_bytes()).hexdigest()
        with self.assertRaises(providers.Invalid):
            self.desktop()
        self.assertEqual(archive.listing(self.root)[0]['id'], sid)
        copy = archive.restore(self.root, self.model, sid, '新档')
        self.assertEqual(self.current(), [(uid,)])
        with self.assertRaises(providers.Invalid):
            archive.activate_copy(self.root, self.model, uid)
        self.assertEqual(self.current(), [(uid,)])
        archive.activate_copy(self.root, self.model, copy['id'])
        self.app = self.desktop()
        self.assertEqual(self.current(), [(copy['id'],)])
        self.assertEqual(self.snapshot(), original)
        self.assertEqual(hashlib.sha256(bad.read_bytes()).hexdigest(), damaged)
        self.assertEqual(len(self.app.store.people()), 2)

    def test_rescue_rechecks_target_and_rejects_any_ordinary_profile(self):
        self.talk('一次模拟的交谈')
        sid = self.save()
        original = self.current()
        uid = archive.restore(self.root, self.model, sid, '备用一')['id']
        with self.assertRaises(providers.Invalid):
            archive.activate_copy(self.root, self.model, self.app.store.uid)
        with closing(sqlite3.connect(self.root / (uid + '.db'))) as db, db:
            db.execute("UPDATE state SET digest='stale'")
        with self.assertRaises(providers.Invalid):
            archive.activate_copy(self.root, self.model, uid)
        self.assertEqual(self.current(), original)

    def test_duplicate_names_and_bad_ids_do_not_publish_or_replace_profiles(self):
        sid = self.save()
        replica = archive.restore(self.root, self.model, sid, '已有副本')
        previous = self.registered()
        for name in ('  已有副本  ', self.app.store.name, '', '超' * 33, '\n\t', True):
            with self.subTest(name=name), self.assertRaises(providers.Invalid):
                archive.restore(self.root, self.model, sid, name)
        with self.assertRaises(providers.Invalid):
            archive.restore(self.root, self.model, sid, None)
        for bad in (False, 1, None, 'x' * 32, '../' + sid, sid + '.dory', sid + '\0', 'D:\\local\\file.db'):
            with self.subTest(bad=bad), self.assertRaises(providers.Invalid):
                archive.restore(self.root, self.model, bad, '不该出现')
            with self.assertRaises(providers.Invalid):
                archive.activate_copy(self.root, self.model, bad)
        self.assertEqual(self.registered(), previous)
        self.assertEqual([p.name for p in self.directory.iterdir()], [sid + '.dory'])
        self.assertEqual(self.act('select', id=replica['id'])['state']['name'], '已有副本')

    def test_pending_and_corrupt_source_never_publish_partial_backup(self):
        self.talk('测试草稿前的记录')
        draft = self.act('begin', text='尚未显示的话')['draft']
        with self.assertRaises(providers.Invalid):
            self.act('archive', action='save')
        with self.assertRaises(providers.Invalid):
            archive.create(self.app.store)
        self.act('cancel', token=draft['token'])
        self.assertFalse(self.directory.exists())
        self.app.db.execute('BEGIN')
        with self.assertRaises(providers.Invalid):
            archive.create(self.app.store)
        self.assertTrue(self.app.db.in_transaction)
        self.app.db.rollback()
        sid = self.save()
        with self.app.db:
            self.app.db.execute("UPDATE events SET response='已损坏的源记录'")
        with self.assertRaises(providers.Invalid):
            archive.create(self.app.store)
        self.assertFalse(self.app.db.in_transaction)
        self.assertEqual(list(self.directory.iterdir()), [self.path(sid)])
        self.assertEqual(len(archive.listing(self.root)), 1)

    def test_incomplete_foreign_and_trailing_files_are_never_opened_as_databases(self):
        sid = self.save()
        before = self.registered()
        path = self.path(sid)
        raw = path.read_bytes()
        (self.directory / (sid + '.tmp')).write_bytes(raw[:64])
        db_image = (self.root / (self.app.store.uid + '.db')).read_bytes()
        self.assertTrue(db_image.startswith(b'SQLite format 3'))
        for data in (b'', b'\xff\n', raw[:128], raw[:-1], raw + b'\n', db_image,
                     raw.replace(b'"state"', b'"STAte"', 1), b'[' * 2500 + b'\n'):
            with self.subTest(size=len(data)):
                path.write_bytes(data)
                self.assertEqual(archive.listing(self.root), [])
                with self.assertRaises(providers.Invalid):
                    archive.restore(self.root, self.model, sid, '外来文件')
                self.assertEqual(self.registered(), before)
        path.write_bytes(raw)
        alias = 'a' * 32 if sid != 'a' * 32 else 'b' * 32
        self.path(alias).write_bytes(raw)
        self.assertEqual([r['id'] for r in archive.listing(self.root)], [sid])
        with self.assertRaises(providers.Invalid):
            archive.restore(self.root, self.model, alias, '改名文件')
        self.assertEqual(self.registered(), before)

    def test_a_valid_outer_checksum_is_not_a_substitute_for_full_validation(self):
        item = self.talk('记住：窗侧摆着青花瓷瓶')
        self.act('label', id=item['id'], domain='moment', name='小窗')
        sid = self.save()
        path = self.path(sid)
        raw = path.read_bytes()
        before = self.registered()

        def replaced(tag, index, new):
            # Synthetic damage with a newly computed file checksum. The model,
            # source binding, row layout and relational indices must still hold.
            lines = [json.loads(s) for s in raw.split(b'\n') if s][:-1]
            row = next(x for x in lines if x[0] == tag)
            if index is None:
                row.append(new)
            else:
                row[index] = new
            body = b''.join((json.dumps(x, ensure_ascii=False, separators=(',', ':')) + '\n').encode()
                            for x in lines)
            return body + ('["end","' + hashlib.sha256(body).hexdigest() + '"]\n').encode()

        for tag, index, value in [
                ('Dorothy/profile/1', 3, 'e' * 32),
                ('Dorothy/profile/1', 6, archive._MAX_EVENTS + 1),
                ('contacts', 1, True), ('contacts', 3, 0), ('contacts', 0, 'providers'),
                ('contacts', None, 'unexpected'), ('state', 6, 'AA=='), ('state', 8, '0' * 64),
                ('events', 6, '另一段应被拒绝的文字'), ('events', 8, '{}'),
                ('events', 12, 8), ('events', 9, 0), ('notes', 2, '错误索引值'),
                ('words', 2, 'bond'), ('words', 1, 700)]:
            with self.subTest(column=(tag, index)):
                path.write_bytes(replaced(tag, index, value))
                with self.assertRaises(providers.Invalid):
                    archive.restore(self.root, self.model, sid, '不应登记')
                self.assertEqual(self.registered(), before)
                self.assertEqual(list(self.directory.iterdir()), [path])
        path.write_bytes(raw)
        restored = archive.restore(self.root, self.model, sid, '重新核验')
        self.assertEqual(restored['turns'], 1)

    def test_nonregular_and_linked_files_are_rejected(self):
        sid = self.save()
        path = self.path(sid)
        other = self.root / 'synthetic-copy'
        try:
            os.link(path, other)
        except OSError:
            self.skipTest('filesystem does not implement hard links')
        self.assertEqual(archive.listing(self.root), [])
        with self.assertRaises(providers.Invalid):
            archive.restore(self.root, self.model, sid, '硬链接')
        other.unlink()
        self.assertEqual(archive.listing(self.root)[0]['id'], sid)
        alternate = self.root / 'folder-test'
        alternate.mkdir()
        (alternate / 'snapshots').write_text('not a folder', encoding='utf8')
        with self.assertRaises(providers.Invalid):
            archive.listing(alternate)

    def test_synthetic_resource_limit_aborts_cleanly_and_leaves_original_open(self):
        self.talk('大文件边界')
        sid = self.save()
        before = self.registered()
        # Lower the fixture ceiling instead of allocating a real 512 MiB file.
        with patch.object(archive, '_MAX_BYTES', self.path(sid).stat().st_size - 1):
            self.assertEqual(archive.listing(self.root), [])
            with self.assertRaises(providers.Invalid):
                archive.create(self.app.store)
            with self.assertRaises(providers.Invalid):
                archive.restore(self.root, self.model, sid, '超过上限')
        self.assertEqual(self.registered(), before)
        self.assertFalse(self.app.db.in_transaction)
        self.assertEqual([p.name for p in self.directory.iterdir()], [sid + '.dory'])
        self.assertEqual(self.act('hello')['state']['turns'], 1)

    def test_directory_quota_low_space_and_reuse_are_non_destructive(self):
        self.talk('请保留已有备份')
        sid = self.save()
        before = self.registered()
        saved = self.path(sid).read_bytes()
        with patch.object(archive, '_MAX_FILES', 1):
            with self.assertRaisesRegex(providers.Invalid, '上限'):
                archive.create(self.app.store)
        with patch.object(archive, '_MAX_TOTAL', len(saved) + 64):
            with self.assertRaisesRegex(providers.Invalid, '上限'):
                archive.create(self.app.store)
            self.assertEqual(archive.listing(self.root)[0]['id'], sid)
        # Reserve more than the actual free space without allocating any files.
        with patch.object(archive, '_RESERVE', 2**70):
            with self.assertRaisesRegex(providers.Invalid, '空间不足'):
                archive.create(self.app.store)
            with self.assertRaisesRegex(providers.Invalid, '空间不足'):
                archive.restore(self.root, self.model, sid, '空间不足')
        self.assertFalse(self.app.db.in_transaction)
        self.assertEqual(self.registered(), before)
        self.assertEqual(list(self.directory.iterdir()), [self.path(sid)])
        self.assertEqual(self.path(sid).read_bytes(), saved)
        self.assertNotEqual(self.save(), sid)


if __name__ == '__main__':
    unittest.main()
