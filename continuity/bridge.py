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
                and session.armed and gate.allowed() and not person.wait
                and person.store.root.resolve() == gate.root.resolve()
                and gate.binding == (person.store.uid, encounter.active_id(person.db))
                and 0 <= gate.ledger.now()-event.at <= 300
                and not gate.ledger.silenced(gate.scopes[scope])
                and (getattr(person,"v5f_local",False)
                     or person.db.execute("select enabled,share from preferences").fetchall()==[(0,0)]))
    if not ready():
        return "paused"
    source = gate.mail(scope, event.peer, event.conversation, event.mid, event.at)
    if (not source or hub.screen("qq","",source) != source or hub.quiet(source)
            or reference_route(source) is not None or episodes.category(source) is not None):
        return "blocked"
    # Only the owner thread may invoke begin/confirm. No externally chosen IPC command,
    # memory path, provider, display label or active contact ever enters this method.
    if getattr(person,"v5f_local",False):
        draft = person.begin(source,channel_local=True).get("draft")
    else:
        draft = person.begin(source).get("draft")
    if not draft:
        return "blocked"
    person.wait["meta"].update(channel=event.channel, via=("QQ" if qq else "抖音")+" · 本地",
                               receivedAt=event.at,
                               channelProof=hub.digest(gate.ledger.key,event.channel,event.account,
                                                       event.peer,event.conversation,event.mid))
    try:
        session.reply(event,draft["reply"])
    except operations.Uncertain:
        person.cancel(draft["token"])
        return "uncertain"
    except Exception:
        person.cancel(draft["token"])
        return "withheld"
    try:
        person.confirm(draft["token"],checksum(draft["reply"]))
    except Exception:
        session.armed=False
        return "reconcile"
    return "settled"
