"""Select a proposal; never authorize or perform an action.

The caller isolates the individual/account, filters public input, supplies *only*
permitted candidates and deduplicates feedback by its originating event. A click,
delivery success, views, and missing feedback are not experience ratings.
"""
from collections.abc import Iterable
import hmac
import math
import random
import unicodedata


_RANDOM = random.SystemRandom()
_EXPLORE = 0.10
_WEEK = 7 * 86400
_LIMIT = 64


def features(text: str, key: bytes) -> list[str]:
    """A bounded, keyed sketch of public character shingles, not a text archive.

    Equal inputs under the same secret are linkable. Use a different random
    secret for each (individual, account); never mix public and private data.
    """
    if type(key) is not bytes or len(key) < 16:
        raise ValueError("a scoped secret of at least 16 bytes is required")
    if type(text) is not str or len(text) > 4096:
        return []
    normalized = unicodedata.normalize("NFKC", text).casefold()
    line = "".join(c for c in normalized if unicodedata.category(c)[0] in "LNS")
    if not line:
        return []
    # No lexical priorities. Repeat occurrences get a single vote and the
    # lowest keyed hashes sample long text without preferring its opening.
    widths = (1,) if len(line) == 1 else (2, 3)
    tokens = {line[i:i + n] for n in widths for i in range(len(line) - n + 1)}
    return sorted(hmac.digest(key, b"public-choice/v1\0" + token.encode(), "sha256").hex()
                  for token in tokens)[:_LIMIT]


def _set(values):
    if (not isinstance(values, (list, tuple)) or len(values) > _LIMIT
            or not all(type(v) is str and v for v in values)):
        return frozenset()
    return frozenset(values)


def _score(samples, now):
    """One zero-valued unit of prior evidence for every candidate, including skip."""
    mass = signed = newer = 0.0
    # Equal timestamps form one batch: SQL row order must not change the outcome.
    for stamp in sorted(samples, reverse=True):
        weight = 2.0 ** (-((now - stamp) / _WEEK + newer / 4.0))
        if not weight:
            break
        batch = samples[stamp]
        strength = math.fsum(w for w, _ in batch)
        signed += weight * math.fsum(w * f for w, f in batch)
        mass += weight * strength
        # A week of time OR four newer exact-context ratings halves influence.
        # Unrelated topics and other actions cannot erase this action's evidence.
        newer += strength
    return signed / (1.0 + mass)


def scores(context, history, now):
    target = _set(context)
    if not target or type(now) is not int or not 0 <= now < 2**63:
        return {}
    samples = {}
    for row in history:
        if not isinstance(row, (list, tuple)) or len(row) != 4:
            continue
        action, sketch, feedback, stamp = row
        if (type(action) is not str or not action.strip()
                or type(feedback) not in (int, float) or not -1 <= feedback <= 1
                or type(stamp) is not int or not 0 <= stamp <= now):
            continue
        seen = _set(sketch)
        shared = len(target & seen)
        if shared:
            similarity = (2 * shared / (len(target) + len(seen))) ** 2
            samples.setdefault(action, {}).setdefault(stamp, []).append((similarity, feedback))
    return {a: _score(rows, now) for a, rows in samples.items()}


def support(context: list[str], history: list[tuple[str, list[str], float, int]], now: int) -> bool:
    """Has a recent, non-cancelled signal survived shrinkage? Not permission.

    Filter history to eligible candidates before calling. Negative evidence is
    evidence against an action, not endorsement of some untried alternative.
    """
    return any(abs(s) >= 0.10 for s in scores(context, history, now).values())


def choose(actions: Iterable[str], context: list[str],
           history: list[tuple[str, list[str], float, int]], now: int, *, rng=None) -> str:
    """Return a proposal; host must keep unsupported draws in local rehearsal.

    Omit missing outcomes rather than imputing a zero. Candidate order maps random
    slots to names but does not change their probabilities. No action-specific
    priors or rewards. The random source can be seeded for simulation.
    """
    if isinstance(actions, str):
        return "skip"
    unique = dict.fromkeys(a for a in actions if type(a) is str and a.strip())
    unique.setdefault("skip", None)
    options = tuple(unique)
    estimates = scores(context, history, now)
    rng = _RANDOM if rng is None else rng
    # Softmax is uniform at equal scores. Even after differentiation, reserve
    # a small equal share for every candidate (including doing nothing).
    weights = [math.exp(4.0 * estimates.get(a, 0.0)) for a in options]
    total = math.fsum(weights)
    mixed = [(1 - _EXPLORE) * w / total + _EXPLORE / len(options) for w in weights]
    return rng.choices(options, weights=mixed, k=1)[0]
