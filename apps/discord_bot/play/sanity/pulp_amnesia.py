"""The posted Amnesia result and the decision tied to its suspension."""
from __future__ import annotations

from contextlib import nullcontext
from dataclasses import asdict
from typing import List, Optional, Sequence, Tuple

from apps.discord_bot.play.sanity.table_views import post_view
from apps.discord_bot.posts.questions import Decision
from cocbot.pulp import amnesia as A, table_effects as TE
from engine.discord import decisions
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.text.i18n import render


def amnesia_view(db_path, lang, s, name, player_id, tx):
    saved = dict(name=name, mark=asdict(s))
    if lang != "en":
        saved["lang"] = lang
    offer = Decision().ask(db_path, "amnesia", "opener" if s.summary else "either", campaign=s.campaign_id,
                           investigator=s.investigator_id, user=player_id, condition=s.condition_id, data=saved, tx=tx)
    offer.track_delivery = True
    return post_view(db_path, lang, [offer], tx, timeout=None)


def post(db_path: str, actor_id: object, target, table_key: str, entry, rolled: Sequence, lang: str, *, tx=None
         ) -> Tuple[List[str], Optional[decisions.View]]:
    """After a bout's result is posted about ``target`` (table_targets.Target): when it is Amnesia and the hero plays in
    the campaign, the condition set, and (the lines to add to the post, its view). For an investigator who is not a Pulp
    hero in a Pulp campaign, a line saying the bot sets nothing (no view). Otherwise ([], None)."""
    if target is None or target.campaign_id is None or not A.is_amnesia(table_key, entry):
        return [], None
    rounds = None
    if table_key == "bout_real_time":
        d = TE.duration(entry, rolled)
        rounds = d.total if d is not None else None
        if rounds is None:
            return [], None
    with get_conn(db_path) if tx is None else nullcontext(tx) as conn, one_tx(conn):
        if not A.applies(conn, target.campaign_id, target.inv):
            return [render("am_not_pulp", lang, name=target.name)], None
        player = A.player(conn, target.campaign_id, target.inv.id)
        if player is None:
            return [], None
        s = A.set_from_bout(conn, actor_id, target.campaign_id, target.inv.id, rounds)
        view = amnesia_view(db_path, lang, s, target.name, player, conn)
    code = "am_set_crisis" if s.summary else "am_set_rounds"
    lines = [render(code, lang, name=target.name, rounds=rounds or 0)]
    return lines, view
