"""In-process dispatcher for the desktop *owner thread* only. Not a second brain.
Supply only peer mappings explicitly authorized for this shared private history.
The panel and receiver threads only queue candidates; they cannot settle them.
"""
import hub
import operations


def dispatch(person, session, event):
    from core import checksum
    from dialogue import reference_route
    import encounter
    import episodes

    gate = session.hub
    qq = event.channel == "qq"
    scope = "qq" if qq else "dy_dm"
    def ready():
        return (event.channel in ("qq","dy") and event.channel+".reply" in session.enabled
                and session.reply_permitted(event) and not person.wait
                and person.store.root.resolve() == gate.root.resolve()
                and gate.binding == (person.store.uid, encounter.active_id(person.db))
                and 0 <= gate.ledger.now()-event.at <= 300
                and not gate.silenced(scope)
                and (getattr(person,"v5f_local",False)
                     or person.db.execute("select enabled,share from preferences").fetchall()==[(0,0)]))
    if not ready():
        return "paused"
    receipt = gate.mail_receipt(scope, event.peer, event.conversation, event.mid, event.at)
    if not receipt:
        return "blocked"
    source,received = receipt
    if (not source or hub.screen("qq","",source) != source or hub.quiet(source)
            or reference_route(source) is not None or episodes.category(source) is not None):
        return "blocked"
    # Only the owner thread may invoke begin/confirm. No externally chosen IPC command,
    # memory path, provider, display label or active contact ever enters this method.
    linked = (getattr(person,"v5f_local",False)
              and event.channel in getattr(gate, "context_routes", ()))
    if linked:
        draft = person.begin(source,channel_local=True,linked_feedback=True).get("draft")
    elif getattr(person,"v5f_local",False):
        draft = person.begin(source,channel_local=True).get("draft")
    else:
        draft = person.begin(source).get("draft")
    if not draft:
        return "blocked"
    person.wait["meta"].update(channel=event.channel, via=("QQ" if qq else "抖音")+" · 本地",
                               receivedAt=received,
                               channelProof=hub.digest(gate.ledger.key,event.channel,gate.reply_account(event.channel),
                                                       event.peer,event.conversation,event.mid))
    meta = person.wait["meta"]
    if linked and ("h" in meta.get("v2",{}) or meta.get("feedback24") is True):
        # Only within one continuous grant, peer, thread and account. The
        # journal keeps no external ID or credential. An unsent draft vanishes.
        meta["link24"] = hub.digest(gate.ledger.key, "private-feedback-24",
                                   gate.lease, gate.scopes[scope], event.conversation)
    try:
        session.reply(event,draft["reply"])
    except operations.Uncertain:
        person.cancel(draft["token"])
        return "uncertain"
    except Exception:
        person.cancel(draft["token"])
        return "withheld"
    # Preserve a delivered reply even if the host stopped during the send,
    # but acquire no new feedback evidence after the grant was withdrawn.
    if linked and (meta.get("feedback24") or "link24" in meta and "scene24" not in meta):
        try:
            still_allowed = gate.allowed() and not gate.silenced(scope)
        except Exception:
            still_allowed = False
        if not still_allowed:
            # A delivered scene has already consumed its context. Keep that
            # audit link for deterministic replay; a new lease cannot use it.
            meta.pop("feedback24",None)
            if "scene24" not in meta:
                meta.pop("link24",None)
    try:
        person.confirm(draft["token"],checksum(draft["reply"]))
    except Exception:
        session.armed=False
        return "reconcile"
    return "settled"
