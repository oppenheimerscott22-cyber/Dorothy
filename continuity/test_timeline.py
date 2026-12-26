import datetime
import sqlite3
import unittest

import timeline


class TimelineTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE contacts(id INTEGER PRIMARY KEY, active INTEGER);
            INSERT INTO contacts VALUES (1,1),(2,0);
            CREATE TABLE events(id INTEGER PRIMARY KEY, ts REAL, utterance TEXT,
                                response TEXT, kind TEXT, excluded INTEGER, peer INTEGER);
        """)

    def add(self, text, year=2025, *, kind="turn", peer=1, excluded=0):
        ts = datetime.datetime(year, 6, 1).timestamp()
        return self.db.execute(
            "INSERT INTO events VALUES(NULL,?,?, '仅回复',?,?,?)",
            (ts, text, kind, excluded, peer)).lastrowid

    def test_scope_is_active_visible_turn_and_only_utterance(self):
        self.add("同题：有效")
        self.add("同题：已撤回", excluded=1)
        self.add("同题：另一人", peer=2)
        self.add("同题：睡眠", kind="sleep")
        for term in ("同题", ""):
            self.assertEqual([x[2] for x in timeline.find(self.db, 1, term)], ["同题：有效"])
            self.assertEqual(timeline.find(self.db, 2, term), [])
        self.assertEqual(timeline.find(self.db, True, ""), [])
        self.assertEqual(timeline.find(self.db, 1, "仅回复"), [])
        self.db.execute("UPDATE contacts SET active=1-active")
        self.assertEqual(timeline.find(self.db, 1, "同题"), [])
        self.assertEqual(timeline.find(self.db, 2, "同题")[0][2], "同题：另一人")

    def test_repeated_theme_does_not_bury_early_years(self):
        for year in range(2020, 2025):
            self.add(f"散步 {year}", year)
        for i in range(30):
            self.add(f"散步 最近{i}")
        rows = timeline.find(self.db, 1, "散步")
        self.assertEqual(len(rows), 12)
        self.assertEqual(rows, sorted(rows, reverse=True))
        self.assertEqual(rows[0][2], "散步 最近29")
        self.assertEqual(rows[-1][2], "散步 2020")
        self.assertEqual(len(set(ts for ts, _, _ in rows)), 6)
        self.assertEqual(timeline.find(self.db, 1, ""), rows[:5])

    def test_more_than_twelve_years_and_out_of_order_ids(self):
        for year in range(2030, 2010, -1):
            self.add(f"薄荷 {year}", year)
        rows = timeline.find(self.db, 1, "薄荷")
        self.assertEqual(len(rows), 12)
        self.assertEqual(rows[0][2], "薄荷 2030")
        self.assertEqual(rows[-1][2], "薄荷 2011")
        self.assertEqual(timeline.find(self.db, 1, " ")[0][2], "薄荷 2030")

    def test_literal_only_and_query_only_connection(self):
        term = "醒醒 %_'; DROP TABLE events; --"
        self.add("无关原话")
        self.add("说过：" + term)
        self.db.execute("PRAGMA query_only = ON")
        for query in ("%", "_", term):
            self.assertEqual([x[2] for x in timeline.find(self.db, 1, query)], ["说过：" + term])
        self.assertEqual(timeline.find(self.db, 1, "a"*161), [])
        self.assertEqual(self.db.execute("select count(*) from events").fetchone()[0], 2)

    def test_context_window_contains_complete_literal(self):
        for index, term in enumerate(("🌊小桥", "ä", "雪" * 160)):
            text = "☀" * (index * 300) + term + "树" * ((2 - index) * 300)
            self.add(text)
            snippet = timeline.find(self.db, 1, term)[0][2]
            self.assertEqual(len(snippet), 160)
            self.assertIn(term, snippet)
            self.assertIn(snippet, text)
