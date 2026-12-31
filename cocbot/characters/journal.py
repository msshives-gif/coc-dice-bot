"""Selection, deletion and the private replies to journal changes on an investigator."""
from cocbot.characters.collection import GLOBAL_SCOPE, guild_scope
from cocbot.characters.service import InvestigatorService
from cocbot.db import repo_investigators as repo
from engine.storage import builds
from engine.storage import requests
from engine.table import actions, authority, housekeeping
from engine.text.preferences import get_language
from engine.table.contracts import EventScope
from engine.table.records import Action, Need, Outcome, Request, Say
from engine.text.i18n import Msg
from engine.text.post_text import escape_markdown


def delete_sheet(call):
    """Recheck the investigator at confirmation, then use the same service and cleanup as the editor."""
    svc = InvestigatorService(call.tx)
    inv = svc.get(call.actor, call.character)
    if not inv.is_archived:
        return Outcome("refused", why=Msg("delete_live"))
    if call.confirmed is None:
        prompt = Msg("delete_confirm", name=escape_markdown(inv.name), id=inv.id)
        work = housekeeping.retirement(call.tx, inv.id, call.actor, call.now, deleting=True)
        if work.blocks:
            raise authority.Cancel(Outcome("refused", work.blocks[0]))
        shown = {"name": inv.name, "rev": inv.rev}
        prompt = work.terms(prompt, shown, deleting=True)
        return Outcome("needs", need=Need(("delete",), prompt, shown))
    posts = []
    svc.delete(call.actor, inv.id, expect_rev=inv.rev, posts=posts, lang=get_language(call.tx, call.actor))
    return Outcome("done", announcements=tuple(posts), say=(Say(Msg("delete_done"), "private"),))


def tell(tx, result, viewer, place):
    """Private results from the list and the sheet's sections."""
    if not isinstance(result, Outcome):
        return ()
    if place == "refusal" and result.why == "section_blank":
        return (Msg(result.why),)
    if place != "private" or result.status not in ("done", "replayed"):
        return ()  # the game's existing sheet outbox announces changes
    if "editor" in result.redraw:
        if "unchanged" in result.redraw:
            return (Msg("sheet_unchanged"),)
        return tuple(line.text for line in result.say if line.audience == "private") or (Msg("action_saved"),)
    if not any(tag.startswith("section:") for tag in result.redraw):
        return tuple(line.text for line in result.say if line.audience == place
                     and isinstance(line.text, Msg) and line.text.code == "delete_done")
    lines = [Msg("action_saved")]
    if "cleared" in result.redraw or "lost" in result.redraw:
        lines.append(Msg("cs_p_key_emptied", box=Msg("b1_box_possessions")))
    if "lost" in result.redraw:
        lines.append(Msg("cs_p_key_lost_play"))
    return tuple(lines)


def event_scope(tx, request):
    if request.action.kind != "select":
        return None
    # Ownership precedes the stale-screen check, which precedes the archive check.
    InvestigatorService(tx).get(request.actor, request.action.character)
    scope = request.action.data["scope"]
    previous = repo.active_ids(tx, request.actor, [scope]).get(scope)
    return EventScope("owner", (), characters=() if previous is None else (previous,))


def select(path, iid, guild, *, everywhere=False, expect_rev=None):
    """One explicit choice, including the displaced character. Preserve the service's checks."""
    req = requests.current.get()
    scope = GLOBAL_SCOPE if everywhere else guild_scope(guild)
    action = Action("select", iid, data={"scope": scope})

    def write(call):
        from engine.errors import InvalidState
        from engine.text.i18n import Msg
        service = InvestigatorService(call.tx)
        if service.get(call.actor, iid).status == "draft":
            raise InvalidState(Msg("draft_inactive"))
        service.select(call.actor, iid, guild, everywhere, expect_rev)
        return Outcome("done", redraw=(f"sheet:{iid}",))

    return actions.run(path, Request(req.key, str(builds.owner(req.actor, iid)), req.channel or "", action), write)
