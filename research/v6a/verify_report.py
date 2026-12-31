"""Audit a published scorecard using only NumPy, without opening weights or user data."""
from pathlib import Path
from hashlib import sha256
import json
import math
import sys
import numpy as np

HERE=Path(__file__).resolve().parent
CONTROLS=("mean","frozen_social","personal_social","static_ridge","trace_ridge","state_only")


def verify(file):
    report=json.loads(file.read_text("utf8"))
    assert report["experiment"]==2401 and report["synthetic"] is True
    assert report["steps"]==96 and report["seeds"]==[17,43,89]
    assert report["worlds"]=={"fit":72,"validation":24,"blind":24}
    selection=report["selection"]
    assert selection["shared"]==report["shared"]==40202627
    assert selection["networks"]["full"]["parameters"]==8621
    raw=json.dumps(selection,ensure_ascii=False,indent=2,allow_nan=False)+"\n"
    assert report["headLock"]==sha256(raw.encode()).hexdigest()
    assert set(selection["code"])=={"capture.py","network.py","run.py","PROTOCOL.md"}
    for name,digest in selection["code"].items():
        assert sha256((HERE/name).read_text("utf8").encode()).hexdigest()==digest,name
    comparator=min(CONTROLS,key=selection["criteria"].get)
    assert selection["comparator"]==comparator
    scores=report["scores"]
    assert set(scores)==set(CONTROLS)|{"full","without_shared","without_hidden","wrong_key"}
    ids=np.random.default_rng(2401).integers(24,size=(10000,24))
    full=np.asarray(scores["full"]["familyLoss"])
    for key,item in scores.items():
        values=np.asarray(item["familyLoss"])
        assert values.shape==(24,) and np.isfinite(values).all() and (values>0).all()
        assert math.isclose(float(values.mean()),item["balanced"])
        assert len(item["byAxis"])==5 and math.isclose(float(np.mean(item["byAxis"])),item["balanced"])
        v=item["byWindow"]
        avg=(v["stable"]+v["mirror"]+v["change24"]+v["later24"]+2.*v["noise"])/6.
        assert math.isclose(avg,item["balanced"])
        if key in report["seedLosses"]:
            assert math.isclose(np.mean(report["seedLosses"][key]),avg,rel_tol=2.e-6)
        if key=="full":
            continue
        paired=report["paired"][key]
        ratio=100.*(1.-full.mean()/values.mean())
        draws=100.*(1.-full[ids].sum(1)/values[ids].sum(1))
        assert math.isclose(ratio,paired["improvementPct"],abs_tol=1.e-8)
        assert np.allclose(np.percentile(draws,[2.5,97.5]),paired["familyCI95Pct"],atol=1.e-8,rtol=0.)
    delta={s:100.*(1.-v/scores[comparator]["byWindow"][s])
           for s,v in scores["full"]["byWindow"].items()}
    assert delta==report["byWindowVsControlPct"]
    pairs=report["paired"]
    gates={"beatsControl":pairs[comparator]["improvementPct"]>=5.
                         and pairs[comparator]["familyCI95Pct"][0]>0.,
           "worstWindow":min(delta.values())>=-2.,
           "historyHelps":pairs["state_only"]["familyCI95Pct"][0]>0.,
           "sharedAddsEvidence":pairs["without_shared"]["familyCI95Pct"][0]>0.,
           "hiddenAddsEvidence":pairs["without_hidden"]["familyCI95Pct"][0]>0.,
           "identicalColdStarts":max(report["coldSpread"])<1.e-5}
    assert gates==report["gates"] and all(gates.values())==report["allGates"]
    return comparator,pairs[comparator],gates


if __name__=="__main__":
    if not __debug__ or len(sys.argv)>2:
        raise SystemExit("Run without -O, with an optional report path.")
    result=verify(Path(sys.argv[1]) if len(sys.argv)==2 else HERE/"result-2401.json")
    print("Verified protocol, family means, bootstrap and conditions:",result)
