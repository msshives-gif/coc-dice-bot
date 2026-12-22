"""Apply a table result to the investigator's sheet and collect the follow-up posts."""
from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass
from typing import List, Optional, Sequence

from apps.discord_bot.play.sanity.table_targets import Target
from apps.discord_bot.posts import announcer

from cocbot import event_kinds as ek
from cocbot.campaigns import hits
from cocbot.campaigns.keeper_sheet import follow_change
from cocbot.campaigns.quick_adjust import QuickChange, keeper_adjust
from cocbot.campaigns.sanity_bouts import end_bout, open_bout
from cocbot.campaigns.sanity_day import assess
from cocbot.campaigns.records import resource_max, resource_value
from cocbot.campaigns.service import CampaignService
from cocbot.characters.sheet_log import followed
from cocbot.characters.service import InvestigatorService
from cocbot.characters.collection import refuse_if_playing
from engine.errors import InvalidState
from engine.storage.connection import get_conn
from engine.storage.requests import typed
from engine.text.i18n import Msg, render
from cocbot.mechanics import generation
from cocbot.pulp import table_effects as TE
from engine.storage.one_tx import one_tx
from cocbot.rulesets import PULP
from cocbot.ui.quick_adjust_text import change_line, result_text, format_hit
from engine.text.post_text import escape_markdown


def _pow_line(old: int, new: int, lang: str) -> str:
    return "• " + render("nt_pow_line", lang, old=old, new=new, diff=f"{new - old:+d}")


def battered_to(halve_from: Optional[int], now: int) -> int:
    """(Pulp Cthulhu p. 76, Keeper Rulebook p. 159): the hit points Battered brings the investigator down
    to: half (rounded down) at onset or, without history, at the bout roll, never below 1
    (ours: the books are silent on a halving that would reach 0, and it is not a hit)."""
    return max(1, TE.halved(int(now if halve_from is None else halve_from)))


def _insanity_gone(conn, target: Target, insanity: Optional[int]) -> bool:
    """The insanity mark held when the bout was rolled is no longer held (reverted in the history, or
    lifted)."""
    if insanity is None or target.campaign_id is None:
        return False
    return conn.execute("SELECT 1 FROM campaign_conditions WHERE condition_id=? AND removed_at IS NULL",
                        (int(insanity),)).fetchone() is None


@dataclass(frozen=True)
class PendingBout:
    event: int
    label: str
    loss: int


def apply_changes(db_path: str, actor_id: object, target: Target, changes: Sequence[TE.Change], reason: str,
                  lang: str, views: Optional[list] = None, halve_from: Optional[int] = None,
                  insanity: Optional[int] = None, previous_event=None, *, channel=None, bout=None, over=None,
                  tx=None, reduce=None
                  ) -> str | PendingBout:
    """Write the changes and return the text to post. In a campaign: current values through `keeper_adjust` (the
    actor must be one of its Keepers; logged in its history), POW through the sheet's writer and a history line.
    Outside one: the actor must own the investigator; the sheet's writers. Raises the writers' refusals.
    ``views`` gets the views the post carries: a dying hero's buttons (wound_followups.dying_view) and a Sanity loss's
    (sanity_day_views.follow), when there are any."""
    lines: List[str] = []
    typed(reason)  # the public table entry, including when a later choice settles it
    pow_change = next((c for c in changes if c.field == "pow"), None)
    current = [c for c in changes if c.field in ("hp", "mp", "san")]
    halving = any(c.halve and c.field == "hp" for c in current)
    res = news = None
    with (get_conn(db_path) if tx is None else nullcontext(tx)) as db, (one_tx(db) if tx is None else nullcontext(tx)) as conn:
        if target.campaign_id is not None:
            svc = CampaignService(conn)
            svc.require_keeper(actor_id, target.campaign_id)
            entry = svc.entry(actor_id, target.campaign_id, target.inv.id)
            inv = entry.investigator
            if tx is not None:
                here = svc.campaign_for_channel(channel)
                if not here or here.id != target.campaign_id:
                    raise InvalidState(Msg("nt_unlinked"))
            if previous_event is not None and not conn.execute(
                    "SELECT 1 FROM campaign_events e JOIN battered_applications b ON b.hp_event_id=e.event_id "
                    "WHERE e.event_id=? AND e.campaign_id=? AND e.investigator_id=? AND e.reverted_by_event_id "
                    "IS NOT NULL AND NOT EXISTS (SELECT 1 FROM battered_applications WHERE previous_event=e.event_id)",
                    (previous_event, target.campaign_id, inv.id)).fetchone():
                raise InvalidState(Msg("nb_used"))
            if _insanity_gone(conn, target, insanity):      # the bout's insanity is no longer held
                raise InvalidState(Msg("b16s_battered_gone", name=inv.name))
            raw = {}
            for c in current:
                if c.halve and c.field == "hp":
                    old = resource_value(inv, c.field) or 0
                    onset = TE.insanity_hp(conn, target.campaign_id, inv.id, insanity, old)
                    base = onset if onset is not None else halve_from
                    lines.append(render("fx17c2_hp_onset" if onset is not None else "fx17c2_hp_roll", lang,
                                        hp=old if base is None else base))
                    to = battered_to(base, old)
                    if old <= to:
                        lines.append(render("b16s_battered_nothing", lang, name=inv.name, hp=old, to=to))
                        continue
                    raw[c.field] = f"-{old - to}"
                elif c.halve:
                    old = resource_value(inv, c.field) or 0
                    raw[c.field] = f"-{old - TE.halved(old)}"
                else:
                    raw[c.field] = f"{c.delta:+d}"
            if raw.get("san", "").startswith("-"):
                here = svc.campaign_for_channel(channel)
                if not here or here.id != target.campaign_id:
                    raise InvalidState(Msg("nt_unlinked"))
                if str(entry.participant.user_id) != str(target.inv.owner_user_id):
                    raise InvalidState(Msg("fx14l_bout_moved", name=target.name))
                found = open_bout(conn, target.campaign_id, inv.id)
                if bout is not None:
                    if not found or found[0] != bout:
                        raise InvalidState(Msg("fx18f4_stale"))
                    if over:
                        end_bout(conn, actor_id, target.campaign_id, inv.id, bout)
                    else:
                        del raw["san"]
                elif found:
                    return PendingBout(*found, -int(raw["san"]))
            if raw:
                receipt = None
                if not halving and raw.get("hp", "").startswith("-"):
                    receipt = hits.plan(conn, target.campaign_id, inv, "table", -int(raw["hp"]), reduce=reduce)
                    raw["hp"] = f"-{receipt.damage}"
                res = keeper_adjust(conn, actor_id, target.campaign_id, inv.id, raw, reason[:200],
                                    planned=receipt,
                                    rolled=True, source="battered" if halving else "table")
                if halving and res.hp_event_id is not None:
                    conn.execute("INSERT INTO battered_applications(hp_event_id,previous_event,condition_id,fallback_hp) "
                                 "VALUES (?,?,?,?)", (res.hp_event_id, previous_event, insanity, halve_from))
                news = assess(conn, actor_id, target.campaign_id, inv.id, res.san_event, lang)
                text = result_text(res, lang, insanity_line=news is None)
                if text:
                    lines.append(text)
                if halving:             # a standard 7e campaign's Battered (Keeper Rulebook p. 159)
                    std = svc.channel_rules(target.campaign_id)[1].ruleset != PULP
                    lines.append(render("b15j_battered_7e" if std else "sw_w_battered", lang, name=inv.name))
                insert_news = len(lines)
            elif not lines:
                lines.append(render("nt_applied_head", lang, name=inv.name))
        else:
            isvc = InvestigatorService(conn)
            inv = isvc.get(actor_id, target.inv.id)             # the player's own only (not found otherwise)
            lines.append(render("nt_applied_head", lang, name=inv.name))
            values, shown = {}, []
            for c in current:
                old, top = resource_value(inv, c.field), resource_max(inv, c.field)
                if old is None or top is None:
                    raise InvalidState(Msg("resource_unknown_max", field=c.field.upper()))
                if c.halve and c.field == "hp":            # down to half of the HP at the roll
                    lines.append(render("fx17c2_hp_roll", lang, hp=old if halve_from is None else halve_from))
                    new = battered_to(halve_from, old)
                    if old <= new:
                        lines.append(render("b16s_battered_nothing", lang, name=inv.name, hp=old, to=new))
                        continue
                else:
                    new = TE.halved(old) if c.halve else max(0, min(top, old + c.delta))
                values[c.field] = str(new)
                shown.append(QuickChange(c.field, old, new, top, None if c.halve else c.delta))
            if "hp" in values:
                refuse_if_playing(conn, inv)
                q = next(q for q in shown if q.field == "hp")
                if q.loss:
                    kind = "battered" if halving else "table"
                    receipt = hits.apply(CampaignService(conn), None, inv, actor_id, kind, q.loss,
                                         target=q.new, expected={"hp": q.old}, reduce=reduce, touch=True)
                    if receipt.question:
                        raise InvalidState(Msg("pulp_changed"))
                    values.pop("hp")
                    shown[shown.index(q)] = QuickChange("hp", q.old, receipt.new, q.maximum,
                                                       None if halving else -receipt.damage)
            if values:
                isvc.set_resources(actor_id, inv.id, **values)
            lines += [format_hit(lang, change=q, source="table").change if q.field == "hp"
                      else change_line(q, lang) for q in shown if not q.applied]
        if pow_change is not None:
            isvc = InvestigatorService(conn)
            old = int(inv.characteristics.get("POW") or 0)
            top = generation.investigator_max(inv, "POW")     # a finished hero's POW may pass 99
            new = max(generation.CHARACTERISTIC_MIN, min(max(top, old), old + pow_change.delta))
            if new != old:
                before = isvc.get(inv.owner_user_id, inv.id)
                with followed():                # what follows is the table result's, written below
                    isvc.set_characteristics(inv.owner_user_id, inv.id, {"POW": new})
                if target.campaign_id is not None:
                    svc = CampaignService(conn)
                    svc._log(target.campaign_id, actor_id, ek.PULP_POW, inv.id, "pow", old, new, reason[:200])
                    follow_change(conn, actor_id, target.campaign_id, isvc, before,
                                        render("fxclp_table_reason", "en", old=old, new=new, reason=reason)[:200])
                    conn.commit()
            if new == old:
                lines.append(_pow_line(old, new, lang))
    def finish():
        # These views read the committed sheet and conditions on separate connections.
        if res is not None:
            from apps.discord_bot.play.sanity.sanity_day_views import follow
            news_lines, view, _ = follow(db_path, actor_id, target.campaign_id, inv.id, None, lang, assessed=news)
            lines[insert_news:insert_news] = news_lines
            # At a bound (e.g. already at zero HP) there may be no change line to carry the cause.
            if res.reason and not any(c.applied for c in res.changes) and not announcer.Receipt().text:
                lines.append(f"_{escape_markdown(res.reason)}_")
            if views is not None:
                from apps.discord_bot.play.wounds.wound_followups import con_view, dying_view
                key = f"nt:{res.hp_event_id}"
                views.extend(v for v in (None if halving else dying_view(db_path, res.states, lang, key),
                                      None if halving else con_view(db_path, target.campaign_id, inv.id,
                                                                    res.hp_event_id, lang, key), view) if v is not None)
        return "\n".join(lines)


    return finish if tx is not None else finish()
