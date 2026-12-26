"""Local, literal recall over one active contact. No schema or state changes."""
import sqlite3


_SCOPE = """
    FROM events AS e
    WHERE e.peer = :peer AND e.kind = 'turn' AND e.excluded = 0
      AND EXISTS (SELECT 1 FROM contacts WHERE id = :peer AND active = 1)
"""
_RECENT = """
    SELECT e.ts, e.id, substr(e.utterance, 1, 160)
""" + _SCOPE + """
    ORDER BY e.ts DESC, e.id DESC LIMIT 5
"""

# Only sort keys and row IDs, not the message bodies. Keep an example from
# the oldest matching year even when the conversation spans >12 years.
# Rejoin selected IDs in the *same* statement / read snapshot.
_RECALL = """
    WITH hits AS (
        SELECT e.id, e.ts, strftime('%Y',e.ts,'unixepoch','localtime') AS yr
""" + _SCOPE + """
          AND instr(e.utterance, :term) > 0
    ), ranked AS (
        SELECT id, ts, yr,
               row_number() OVER (PARTITION BY yr ORDER BY ts DESC, id DESC) AS pos
        FROM hits
    ), picks AS (
        SELECT id FROM ranked
        ORDER BY pos, (yr = (SELECT min(yr) FROM ranked)) DESC, ts DESC, id DESC
        LIMIT 12
    )
    SELECT e.ts, e.id, e.utterance FROM picks JOIN events e ON e.id = picks.id
    ORDER BY e.ts DESC, e.id DESC
"""


def _excerpt(text: str, term: str) -> str:
    # Use character offsets, never UTF-8 byte slices. No generated summaries.
    if len(text) <= 160:
        return text
    center = text.index(term) - (160 - len(term)) // 2
    start = max(0, min(len(text) - 160, center))
    return text[start:start + 160]


def find(db: sqlite3.Connection, contact: int, query: str) -> list[tuple[float, int, str]]:
    """Up to twelve newest-first quotations, one per local year before repeats.

    A blank query returns the five most recent visible turns. An invalid
    contact or an overlong search string never falls back to a broad search.
    """
    if type(contact) is not int or not 0 < contact < 2**63 or type(query) is not str:
        return []
    term = query.strip()
    if len(term) > 160 or "\0" in term or any(0xD800 <= ord(c) <= 0xDFFF for c in term):
        return []
    sql = _RECALL if term else _RECENT
    rows = db.execute(sql, {"peer": contact, "term": term})
    return [(float(ts), int(i), _excerpt(text, term)) for ts, i, text in rows]
