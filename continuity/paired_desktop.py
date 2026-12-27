"""Supplemental experiment 2002: real neural readouts in paired artificial histories.

These are three diagnostics, not a new tuning split, real-user evaluation or the
numerical holdout. No profile directories are accepted. Read only an unpacked
application for code/weights; all experience is created below a temporary root.
"""
from contextlib import ExitStack
from copy import deepcopy
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import random
import sys
import tempfile
from unittest.mock import patch

import numpy as np


def digest(model):
    h = hashlib.sha256()
    for net in (model.model, model.bundle.head, model.mixer):
        for a in net.state_dict().values():
            h.update(a.detach().cpu().numpy().tobytes())
    return h.digest()


def measure(folder):
    here = Path(__file__).resolve().parent
    sys.path[:0] = [str(folder / "engine"), str(here)]
    import ipc, core, atlas, episodes
    from local_cpu import open_model
    from run_growth import sentence

    assert Path(core.__file__).parent == folder / "engine"
    assert ipc.model_assets()["personal"]

    class Calendar(datetime):
        @classmethod
        def fromtimestamp(cls, t, tz=None):
            return datetime.fromtimestamp(t, tz or timezone(timedelta(hours=8)))

    def refuse(*a, **kw):
        raise AssertionError("unexpected network")

    def run_one(case, root, model, signature):
        heads, evidence = {}, []
        now = [1720000000.]
        times = (96, 144, 240)

        def snapshot(d, arm, point):
            state = d.handle(dict(op="growth", action="show", uid=d.store.uid, peer=1))
            stats = state["state"]["adaptation"]
            heads[arm, point] = deepcopy(d.growth.view.heads)
            evidence.append(dict(arm=arm, turns=point, pairs=stats["pairs"],
                                 days=stats["days"], changes=stats["breaks"],
                                 gain=round(stats["strength"], 5)))

        for arm in (0, 1):
            now[0] = 1720000000.
            d = core.Desktop(root / str(arm), model, clock=lambda:now[0], active=True, transport=refuse)
            rng = random.Random(519)
            try:
                for i in range(240):
                    if i in times:
                        snapshot(d, arm, i)
                    cue = rng.randrange(2)
                    draft = d.begin(sentence(i, cue), uniform=rng.random())["draft"]
                    actual = d.wait["meta"]["chosen"]
                    d.confirm(draft["token"], core.checksum(draft["reply"]))
                    change = int(i >= 144 and case != "stable")
                    if case == "timing":
                        # Only the cue predicts return time; the action has no effect.
                        gap = (90, 18000)[cue ^ arm ^ change]
                    else:
                        # Same action set and sampling inputs. In this environment
                        # elapsed time also depends on the choice actually displayed.
                        gap = (75, 2500, 27000)[cue + (actual ^ arm ^ change)]
                    now[0] += gap
                snapshot(d, arm, 240)
                assert d.store.turns == 240
            finally:
                d.close()
            assert digest(model) == signature

        # Test-only transplant to a separate, uncommitted neutral controller.
        # Never copy a transcript, contact, body, previous action, or a real archive.
        now[0] = 1720000000.
        neutral = core.Desktop(root / "common", model, clock=lambda:now[0], active=True, transport=refuse)
        try:
            initial = neutral.handle(dict(op="growth", action="show", uid=neutral.store.uid, peer=1))
            assert initial["state"]["adaptation"]["pairs"] == 0
            body = asdict(neutral.store.body)

            def preview(h, i):
                with patch.object(neutral.growth.view, "heads", h):
                    draft = neutral.begin(sentence(260+i, i % 2), uniform=.45)["draft"]
                    meta = neutral.wait["meta"]
                    neutral.cancel(draft["token"])
                assert neutral.store.turns == 0 and asdict(neutral.store.body) == body
                assert not hasattr(model.mixer, "personal_v2")
                return meta

            diffs = []
            for t in times:
                delta = []
                for i in range(24):
                    a, b = (preview(heads[arm, t], i) for arm in (0, 1))
                    assert a["sensors"] == b["sensors"] and a["v2"]["base"] == b["v2"]["base"]
                    assert a["v2"]["h"] == b["v2"]["h"] and a["v2"]["without"] == b["v2"]["without"]
                    delta.append((a["prob"][0] - b["prob"][0],
                                  a["expected"][0] - b["expected"][0],
                                  a["expected"][1] - b["expected"][1],
                                  (a["prob"][0]-a["v2"]["beforeLag"]) -
                                  (b["prob"][0]-b["v2"]["beforeLag"])))
                diffs.append(np.array(delta))
            assert neutral.store.version == 0 and digest(model) == signature
        finally:
            neutral.close()

        def compare(column, threshold):
            a, b, c = (v[:, column] for v in diffs)
            supported = np.abs(b) >= threshold
            keep = supported & (np.abs(a) >= threshold) & (a*b > 0.)
            changed = supported & (np.abs(c) >= threshold) & (b*c < 0.)
            return dict(mean_absolute_gaps=[round(float(np.abs(v).mean()), 7) for v in (a,b,c)],
                        threshold=threshold, eligible=int(supported.sum()),
                        same_before=int(keep.sum()), opposite_after=int(changed.sum()))

        return dict(environment=case, snapshots=evidence, probes=24,
                    p0=compare(0,.005), energy=compare(1,.005), load=compare(2,.005),
                    lag_only=compare(3,.005))

    with tempfile.TemporaryDirectory(prefix="Dorothy-2002-") as tmp, ExitStack() as stack:
        stack.enter_context(patch("socket.socket.connect", side_effect=refuse))
        stack.enter_context(patch.object(atlas, "datetime", Calendar))
        stack.enter_context(patch.object(episodes, "datetime", Calendar))
        model = open_model()
        signature = digest(model)
        for case in ("timing", "stable", "switch"):
            result = run_one(case, Path(tmp) / case, model, signature)
            print(json.dumps(result, ensure_ascii=True, allow_nan=False), flush=True)


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2:
        raise SystemExit("Usage: <portable python> -I -B -X utf8 continuity/paired_desktop.py <portable directory>")
    measure(Path(sys.argv[1]).resolve(strict=True))
