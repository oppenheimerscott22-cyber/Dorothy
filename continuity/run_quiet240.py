"""Private opt-outs through the real local desktop, encrypted queue and receipts.

Only synthetic ledgers live under the temporary root. No listeners, accounts,
remote models or real platform deliveries are used.
"""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch


def blocked(*args, **kwargs):
    raise AssertionError("offline opt-out fixture")


def run(app):
    engine = app / "engine"
    sys.path.insert(0, str(engine))
    import ipc, core, hub, quality, desk_sync, operations, bridge
    from local_cpu import open_model
    assert __debug__ and core.Desktop.v5f_local and callable(hub.quiet_candidate)
    for module in (ipc, core, hub, quality, desk_sync, operations, bridge):
        assert Path(module.__file__).resolve().parent == engine
    with tempfile.TemporaryDirectory(prefix="Dorothy-quiet-") as temp, ExitStack() as stack:
        offline = stack.enter_context(patch("socket.socket.connect", side_effect=blocked))
        cloud = stack.enter_context(patch("language.complete", side_effect=blocked))
        qq = stack.enter_context(patch("qq_actions.send", return_value="901"))
        dy = stack.enter_context(patch("operations.post", return_value={"msg_id":"synthetic"}))
        base = Path(temp).resolve()
        root, folder = base/"local", base/"pilot"
        now = [1712361600.]
        def clock():
            return now[0]
        clock_module = SimpleNamespace(time=clock, monotonic=time.monotonic)
        for module in (hub, desk_sync, operations):
            stack.enter_context(patch.object(module, "time", clock_module))
        ledger_type = hub.Ledger
        stack.enter_context(patch.object(hub, "Ledger", lambda p,k: ledger_type(p,k,now=clock)))
        d = core.Desktop(root, open_model(), clock=clock, active=True, transport=blocked)
        stack.callback(d.close)
        key = os.urandom(32)
        config = dict(root=str(root), consent="V5F", uid=d.store.uid, contact=1, key=key.hex(),
                      qq="10001", peer="10002", qq_api=18478, qq_token="synthetic_only",
                      douyin="sample", dy_client="sample_app", dy_owner="sample_owner", dy_peer="sample_peer",
                      dy_token="synthetic_only", dy_expiry=4102444800, qq_reply=True, dy_reply=True,
                      qq_context="V2.4", dy_context="V2.4")
        def start():
            config["lease"] = os.urandom(16).hex()
            gate = hub.Hub(root, hub.Ledger(folder, key), config)
            (folder/"preferences.dpapi").write_bytes(hub.vault(json.dumps(config).encode()))
            return gate
        gate = start()
        def flags():
            return tuple(gate.silenced(k) for k in ("qq", "dy_dm"))
        def context():
            return d.handle(dict(op="growth", action="show", uid=d.store.uid, peer=1))["state"]["adaptation"]
        def poll(expect):
            gate._last_beat = 0
            gate.pulse()
            os.utime(gate.alive, (clock(),clock()))
            status = desk_sync.poll(d,folder)["sync"]
            assert status == expect and not d.wait, (status, expect)
        mid = 0
        def receive(channel, text, *, held=False):
            nonlocal mid
            mid += 1
            now[0] += 12.
            if channel == "qq":
                status = gate.incoming(config["peer"], str(mid), text, int(clock()))
            else:
                status = gate.verified_dm(config["dy_peer"], "thread", str(mid), text, int(clock()))
            assert status in (("隔离", "拦截") if held else ("暂存",)), (mid,status)

        # No reply, no durable opt-out, and no admission as evidence.
        for channel, text in (("qq", "“别再给我发消息。”"), ("dy", "朋友说，别回复我。"),
                              ("qq", "请不要再给我发图片了。")):
            receive(channel, text, held=True)
            poll("idle")
            assert flags() == (False,False) and d.store.turns == 0
        # Ordinary dialogue still works, including explicitly confirmed feedback.
        for channel, text in (("qq", "这次考试的结果特别理想。"), ("qq", "你把我的意思听反了。"),
                              ("dy", "我今天特别发愁。"), ("dy", "你的建议帮我解决了问题。")):
            receive(channel,text)
            poll("settled")
        before = context()
        assert before["context"]["private"] == 2 and flags() == (False,False)
        # A newly received opt-out blocks even a previously queued reply.
        receive("qq","明天我准备去看一场画展。")
        receive("qq","请别再给我发消息。", held=True)
        poll("paused")
        assert flags() == (True,False) and context() == before
        gate.disarm()
        gate.ledger.forget(gate.scopes.values())
        gate = start()
        assert flags() == (True,False)
        receive("qq","小池塘里的睡莲开花了。")
        poll("idle")
        receive("dy","花圃外的木栏杆刚刷了油漆。")
        poll("settled")
        before = context()
        # Refusal arriving after draft generation but before the final send.
        original = d.begin
        def interrupted(*args, **kwargs):
            result = original(*args, **kwargs)
            receive("dy","停止发消息。", held=True)
            return result
        receive("dy","今天路过了新开的面包店。")
        with patch.object(d, "begin", side_effect=interrupted):
            poll("withheld")
        assert context() == before and flags() == (True,True)
        assert (qq.call_count, dy.call_count, d.store.turns) == (2,3,5)
        turns = d.store.turns
        gate.disarm()
        # A renamed account and a fresh lease are not a new recipient.
        config["douyin"] = "renamed"
        gate = start()
        assert flags() == (True,True)
        assert "QQ、抖音" in gate.summary()
        gate.disarm()
        gate.ledger.forget(gate.scopes.values())
        now[0] += 40*hub.DAY
        gate = start()
        assert flags() == (True,True)
        gate.disarm()
        for new_person in (False,True):
            if new_person:
                d.handle(dict(op="create",name="空档案"))
                config.update(uid=d.store.uid,contact=1)
            else:
                d.handle(dict(op="contact",kind="add",name="空联系人"))
                config.update(contact=2)
            gate = start()
            assert flags()==(True,True) and not gate.recent()[0]
            prev = d.store.turns
            with patch.object(d,"begin",side_effect=blocked) as draft:
                receive("qq","湖边的垂柳发芽了。")
                receive("dy","窗台上的薄荷又长高了一点。")
                poll("idle")
                assert not d.wait and d.store.turns==prev and (qq.call_count,dy.call_count)==(2,3)
                draft.assert_not_called()
            gate.disarm()
        offline.assert_not_called()
        cloud.assert_not_called()
        return dict(synthetic=True, messages=mid, turns=turns, qqMock=qq.call_count,
                    dyMock=dy.call_count, private=before["context"]["private"],
                    queuedBlocked=True, draftCancelled=True, persistedRoutes=2, externalCalls=0,
                    renamed=True, rebindings=2, draftsAfterRebinding=0)


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2:
        raise SystemExit("Pass the v2.4.0 application directory, not a profile.")
    print(json.dumps(run(Path(sys.argv[1]).resolve(strict=True)), allow_nan=False))
