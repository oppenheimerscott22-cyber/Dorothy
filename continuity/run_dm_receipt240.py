"""Isolated queue → real reply parser → desktop settlement. No live accounts."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch


def blocked(*a, **kw):
    raise AssertionError("unexpected network or language request")


def run(app):
    engine = app / "engine"
    sys.path[:0] = [str(engine), str(app / "model" / "V4F")]
    import core, hub, bridge, desk_sync, operations
    from local_cpu import open_model
    for module in (core, hub, bridge, desk_sync, operations):
        assert Path(module.__file__).resolve().parent == engine
    with tempfile.TemporaryDirectory(prefix="Dorothy-receipts-") as tmp, ExitStack() as stack:
        base = Path(tmp).resolve()
        local, pilot = base / "local", base / "pilot"
        network = stack.enter_context(patch("socket.socket.connect", side_effect=blocked))
        cloud = stack.enter_context(patch.object(core, "assist", side_effect=blocked))
        qq = stack.enter_context(patch("qq_actions.send", return_value="314"))
        conn = stack.enter_context(patch.object(operations, "HTTPSConnection"))
        response = conn.return_value.getresponse.return_value.__enter__.return_value
        response.status = 200
        now = [1712361600.]
        clock = SimpleNamespace(time=lambda: now[0], monotonic=time.monotonic)
        for module in (hub, desk_sync, operations):
            stack.enter_context(patch.object(module, "time", clock))
        ledger = hub.Ledger
        stack.enter_context(patch.object(hub, "Ledger", lambda p, k: ledger(p, k, now=clock.time)))
        model = open_model()
        d = core.Desktop(local, model, clock=clock.time, active=True, transport=blocked)
        stack.callback(d.close)
        key = os.urandom(32)
        config = dict(root=str(local), uid=d.store.uid, contact=1, key=key.hex(), consent="V5F",
                      qq="10001", peer="10002", qq_api=18478, qq_token="synthetic_only", qq_reply=True,
                      douyin="sample", dy_owner="sample_owner", dy_peer="sample_peer", dy_client="mockapp",
                      dy_token="synthetic_only", dy_expiry=4102444800, dy_reply=True, dy_context="V2.4")

        def start():
            config["lease"] = os.urandom(16).hex()
            gate = hub.Hub(local, hub.Ledger(pilot, key), config)
            (pilot / "preferences.dpapi").write_bytes(hub.vault(json.dumps(config).encode()))
            return gate

        def context():
            return d.handle(dict(op="growth", action="show", uid=d.store.uid, peer=1))["state"]["adaptation"]

        def poll(expected):
            gate._last_beat = 0
            gate.pulse()
            os.utime(gate.alive, (now[0], now[0]))
            result = desk_sync.poll(d, pilot)["sync"]
            assert result == expected and not d.wait, (result, expected)

        def send(mid, line, receipt, expected):
            now[0] += 15
            response.read.return_value = receipt
            assert gate.verified_dm(config["dy_peer"], "thread", mid, line, int(now[0])) == "暂存"
            count, report = d.store.turns, context()
            poll(expected)
            assert d.store.turns == count + (expected == "settled")
            if expected != "settled":
                assert context() == report and len(gate.review_items()) == 1

        gate = start()
        # A malformed or expired grant cannot disable the independent channel,
        # survive as an authorization, or cause a model call.
        bad = [dict(dy_expiry=v) for v in (None,False,"",0,float("inf"),float("nan"),now[0]+59)]
        bad += [dict(dy_token=""),dict(dy_owner="")]
        gate.pulse()
        os.utime(gate.alive,(now[0],now[0]))
        prefs = pilot/"preferences.dpapi"
        with patch.object(d,"begin",side_effect=blocked) as draft:
            for part in bad + [dict(qq_api="bad"),dict(qq_token=""),dict(qq_api=True)]:
                prefs.write_bytes(hub.vault(json.dumps(dict(config,**part)).encode()))
                session=desk_sync.connect(d,pilot)
                assert session.enabled == ({"qq.reply"} if part in bad else {"dy.reply"})
            prefs.write_bytes(hub.vault(json.dumps(dict(config,dy_expiry=None)).encode()))
            assert gate.verified_dm(config["dy_peer"],"thread","x","我在沿江路看到一座红砖房。",int(now[0]))=="暂存"
            poll("blocked")
            draft.assert_not_called()
            prefs.write_bytes(hub.vault(json.dumps(config).encode()))
            gate.alive.write_text(gate.lease,"ascii")  # 2.2 heartbeat
            os.utime(gate.alive,(now[0],now[0]))
            assert desk_sync.poll(d,pilot)=={"sync":"off"}
            assert conn.call_count==qq.call_count==d.store.turns==0
        send("m1", "我今天特别发愁。", b'{"data":{"error_code":0},"msg_id":"ack1"}', "settled")
        mark = "你的建议帮我解决了问题。"
        send("m2", mark, b'{"data":{"error_code":0},"msg_id":"ack2","all_send_success":true,'
             b'"error_code":1,"open_id":"other","send_msg_status_list":[{"error_code":0,"to_user_id":"wrong"}]}',
             "uncertain")
        # The review is durable across a new lease and does not block QQ.
        at = int(now[0])
        gate.disarm()
        config["douyin"]="new_handle"
        gate = start()
        assert gate.verified_dm(config["dy_peer"], "thread", "m1", "我今天特别发愁。", at-15) == "重复"
        assert gate.verified_dm(config["dy_peer"], "thread", "m2", mark, at) == "重复"
        poll("review")
        now[0] += 15
        assert gate.incoming(config["peer"], "3", "河边有一只白猫。", int(now[0])) == "暂存"
        poll("settled")
        assert qq.call_count == 1 and conn.call_count == 2 and context()["context"]["private"] == 0
        gate.dismiss(gate.review_items())
        send("m4", "今天我想去看一场画展。", b'{"data":{"error_code":1,"error_code":0},"msg_id":"ack4"}',
             "uncertain")
        gate.dismiss(gate.review_items())
        send("m5", "我正在给蓝色的小船添上帆。", b'{"data":{"error_code":"0"},"msg_id":"ack5"}', "settled")
        send("m6", "你把我的意思听反了。", b'{"data":{"error_code":0},"msg_id":"ack6","all_send_success":true,'
             b'"send_msg_status_list":[{"error_code":0,"to_user_id":"sample_peer","conversation_id":"thread"}]}',
             "settled")
        assert d.store.turns == 4 and context()["context"]["private"] == 1
        assert not gate.review_items() and conn.call_count == 5 and conn.return_value.request.call_count == 5
        gate.disarm()
        network.assert_not_called()
        cloud.assert_not_called()
        return dict(synthetic=True, settled=d.store.turns, uncertain=2, mockDM=conn.call_count,
                    mockQQ=qq.call_count, privateFeedback=1, externalCalls=0, renamed=True,
                    invalidGrants=len(bad)+3, legacyHeartbeatRejected=True)


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2:
        raise SystemExit("Pass the v2.4 application directory, not a profile.")
    print(json.dumps(run(Path(sys.argv[1]).resolve(strict=True))))
