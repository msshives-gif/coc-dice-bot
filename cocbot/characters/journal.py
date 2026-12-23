"""Explicit hero selection locks the chosen and displaced sheets together."""
from cocbot.characters.collection import GLOBAL_SCOPE, guild_scope
from cocbot.characters.service import InvestigatorService
from cocbot.db import repo_investigators as repo
from engine.storage import requests
from engine.table import actions
from engine.table.contracts import EventScope
from engine.table.records import Action, Outcome, Request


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
        InvestigatorService(call.tx).select(call.actor, iid, guild, everywhere, expect_rev)
        return Outcome("done", redraw=(f"sheet:{iid}",))

    return actions.run(path, Request(req.key, req.actor, req.channel or "", action), write)
