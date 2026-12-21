"""A /pulp table result carried through (docs/PULP.md "Table results carried through").

The result names the investigator it is about (`investigator:`: a Keeper names a participant of this channel's campaign;
anyone else gets their own investigator here) and carries the next steps its entry's data names, each a button that
works once:

* **Apply to <name>**: the change to current HP, MP or Sanity through the writer `/adjust` and `/keeper adjust` use (in a
  campaign: the Keepers press it, posted and logged in the history; outside one: the investigator's player, through
  the sheet's writer), and a change to POW through the sheet's own writer and its limits (logged in a campaign).
* **Add as condition**: a Keeper-panel condition made from the entry and the rolled duration; a phobia or mania is
  named by the Keeper in a one-line form.
* **Add <talent> to <name>**: the `/pulp talent_add` of a talent the table selected, pressed by its player.
* on a participant's roll whose declared insane talent failed with a bout due (Insane recall), **Roll the bout**
  for the Keeper: the bout table, about that investigator, and the fixed Sanity loss through the campaign's writer;
  once per roll (a campaign event keyed to the roll).

Presentation only: the numbers come from cocbot.pulp.table_effects and the writers.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from apps.discord_bot import announcer
import discord

from apps.discord_bot.questions import Decision, Question, QuestionView, QuestionModal, recover

from apps.discord_bot.views import PANEL_TIMEOUT, Ctx, reply_error
from cocbot.rolls.outcome import outcome
from cocbot.campaigns import questions, sanity_day
from cocbot.campaigns.concealed import concealed_campaign
from cocbot.campaigns.quick_adjust import QuickChange, find_investigator, keeper_adjust, quick_adjust
from cocbot.campaigns.service import KEEPER_ROLES, CampaignService, resource_max, resource_value
from cocbot.characters.models import Investigator
from cocbot.characters.service import CharacterError, InvalidState
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, label, localized_names, render
from cocbot.mechanics import generation
from cocbot.pulp import data
from cocbot.pulp import rules as R
from cocbot.pulp import table_effects as TE
from cocbot.pulp.one_tx import one_tx
from cocbot.ui.pulp_text import table_text

log = logging.getLogger(__name__)

TALENT_SOURCE = {"pulp": "award", "insane": "insanity"}      # as /pulp talent_add (docs/PULP.md 2.19, 3.3)


@dataclass(frozen=True)
class Target:
    """The investigator a table result is about, and the campaign it plays in here (None: none)."""
    inv: Investigator
    campaign_id: Optional[int]
    insanity_event: Optional[int] = None
    repeat_loss: Optional[int] = None

    @property
    def name(self) -> str:
        return self.inv.name


def require_insane_offer(conn, campaign_id, iid, channel_id, event_id) -> None:
    """Both the Keeper's roll and the player's Add must still belong to this hero and campaign."""
    from cocbot.campaigns import standing
    from cocbot.rulesets import PULP
    standing.require(conn, campaign_id, iid)
    svc = CampaignService(conn)
    here = svc.campaign_for_channel(channel_id)
    if (here is None or here.id != campaign_id or svc.channel_rules(campaign_id)[1].ruleset != PULP
            or not svc._view(svc._participant(campaign_id, iid)).is_pulp):
        raise InvalidState(Msg("fx17c_talent_rules"))
    if event_id is not None and not conn.execute(
            "SELECT 1 FROM campaign_conditions c JOIN campaign_events e ON e.old_value=CAST(c.condition_id AS TEXT) "
            "WHERE e.event_id=? AND e.kind='sanity_insanity' AND c.campaign_id=? AND c.investigator_id=? "
            "AND c.removed_at IS NULL", (event_id, campaign_id, iid)).fetchone():
        raise InvalidState(Msg("fx17c_talent_gone"))


def _suspends(db_path: str, target: Target) -> bool:
    """A bout's Amnesia sets the bot's own condition (its own buttons) for this target."""
    from cocbot.pulp.amnesia import applies
    with get_conn(db_path) as conn:
        return applies(conn, target.campaign_id, target.inv)


def no_pulp_talents(db_path: str, target: Optional[Target]) -> bool:
    """Whether a bout's Amnesia is worded for an investigator with no pulp talents to lose (a standard 7e
    investigator anywhere, or anyone in a standard 7e campaign); False with no target (nobody named)."""
    if target is None:
        return False
    if target.campaign_id is None:
        return not getattr(target.inv, "is_pulp", False)
    return not _suspends(db_path, target)


def _is_named(inv: Investigator, text: str) -> bool:
    value = " ".join(str(text or "").split())
    return value == str(inv.id) or value.casefold() == inv.name.casefold()


def resolve_target(db_path: str, interaction: discord.Interaction, text: Optional[str]) -> Optional[Target]:
    """Who a /pulp table roll is about. A Keeper or assistant of this channel's active campaign: the participant
    `text` names (as `/keeper adjust` finds it), else nobody. Anyone else: their own investigator here, as the Pulp
    actions resolve it; naming another is refused. Raises the refusals."""
    from cocbot.pulp.service import PulpService
    user, channel = interaction.user.id, getattr(interaction, "channel_id", None)
    with get_conn(db_path) as conn:
        svc = CampaignService(conn)
        here = svc.campaign_for_channel(channel)
        if here is not None and here.status == "active" and svc.role_of(here.id, user) in KEEPER_ROLES:
            if not (text or "").strip():
                return None
            iid = find_investigator(svc, user, here.id, text)
            return Target(svc.entry(user, here.id, iid).investigator, here.id)
        try:
            hero = PulpService(conn).acting_hero(user, interaction.guild_id, channel)
        except CharacterError:
            if (text or "").strip():
                raise
            return None
    if (text or "").strip() and not _is_named(hero.inv, text):
        raise InvalidState(Msg("nt_only_own"))
    return Target(hero.inv, hero.ctx.campaign.id if hero.ctx is not None else None)


def target_choices(db_path: str, interaction: discord.Interaction, current: str) -> List[Tuple[str, str]]:
    """(name, value) for the `investigator:` autocomplete: this channel's participants for its Keepers (the list
    `/keeper adjust` gives), the caller's own investigator here for anyone else."""
    from cocbot.pulp.service import PulpService
    user, channel = interaction.user.id, getattr(interaction, "channel_id", None)
    cur = (current or "").strip().casefold()
    try:
        with get_conn(db_path) as conn:
            svc = CampaignService(conn)
            here = svc.campaign_for_channel(channel)
            if here is not None and svc.role_of(here.id, user) in KEEPER_ROLES:
                invs = [e.investigator for e in svc.roster(user, here.id)]
            else:
                invs = [PulpService(conn).acting_hero(user, interaction.guild_id, channel).inv]
    except CharacterError:
        return []
    return [(i.name[:100], str(i.id)) for i in invs if not cur or cur in i.name.casefold()][:25]


async def _say(interaction: discord.Interaction, text: str) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(text, ephemeral=True)
    else:
        await interaction.response.send_message(text, ephemeral=True)


def _plays(db_path: str, investigator_id: int) -> bool:
    from cocbot.characters.service import playing_campaign
    with get_conn(db_path) as conn:
        return playing_campaign(conn, investigator_id) is not None


def _linked(db_path: str, campaign_id: int, channel_id: object) -> bool:
    """The channel is still one of the campaign's (as the Sanity-loss button decides it)."""
    with get_conn(db_path) as conn:
        here = CampaignService(conn).campaign_for_channel(channel_id)
    return here is not None and here.id == campaign_id


def _is_keeper(db_path: str, campaign_id: int, user_id: object) -> bool:
    with get_conn(db_path) as conn:
        return CampaignService(conn).role_of(campaign_id, user_id) in KEEPER_ROLES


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


def reopened_battered(conn, db_path, event_id, lang):
    from cocbot.db import repo_investigators
    from cocbot.pulp import data
    row = conn.execute("SELECT e.investigator_id, e.campaign_id, b.condition_id, b.fallback_hp "
                       "FROM battered_applications b JOIN campaign_events e ON e.event_id=b.hp_event_id "
                       "WHERE e.event_id=? AND e.reverted_by_event_id IS NOT NULL "
                       "AND NOT EXISTS (SELECT 1 FROM battered_applications WHERE previous_event=e.event_id)",
                       (event_id,)).fetchone()
    if not row:
        return None
    target = Target(repo_investigators.get(conn, row[0]), row[1])
    table = "bout_summary" if target.inv.is_pulp else "bout_summary_7e"
    entry = next(e for e in data.tables()[table].entries if e.low == 3)
    view = TableNextView(db_path, lang, target, entry)
    view.previous_event, view.insanity_at_roll, view.halve_from = event_id, row[2], row[3]
    return view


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
    ``views`` gets the views the post carries: a dying hero's buttons (pulp_next.dying_view) and a Sanity loss's
    (sanity_day_views.follow), when there are any."""
    from cocbot.characters.service import InvestigatorService
    from cocbot.db.sheet_outbox import typed
    from cocbot.ui.quick_adjust_text import change_line, escape_markdown, result_text
    lines: List[str] = []
    typed(reason)  # the public table entry, including when a later choice settles it
    pow_change = next((c for c in changes if c.field == "pow"), None)
    current = [c for c in changes if c.field in ("hp", "mp", "san")]
    from cocbot.pulp.one_tx import one_tx
    halving = any(c.halve and c.field == "hp" for c in current)
    res = news = None
    from contextlib import nullcontext
    from cocbot.campaigns import hits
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
                from cocbot.campaigns.sanity_bouts import end_bout, open_bout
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
                from cocbot.campaigns.sanity_day import assess
                news = assess(conn, actor_id, target.campaign_id, inv.id, res.san_event, lang)
                text = result_text(res, lang, insanity_line=news is None)
                if text:
                    lines.append(text)
                if halving:             # a standard 7e campaign's Battered (Keeper Rulebook p. 159)
                    from cocbot.rulesets import PULP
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
                from cocbot.characters.service import refuse_if_playing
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
            from cocbot.ui.quick_adjust_text import format_hit
            lines += [format_hit(lang, change=q, source="table").change if q.field == "hp"
                      else change_line(q, lang) for q in shown if not q.applied]
        if pow_change is not None:
            isvc = InvestigatorService(conn)
            old = int(inv.characteristics.get("POW") or 0)
            top = generation.investigator_max(inv, "POW")     # a finished hero's POW may pass 99
            new = max(generation.CHARACTERISTIC_MIN, min(max(top, old), old + pow_change.delta))
            if new != old:
                from cocbot.campaigns.sheet_log import followed
                before = isvc.get(inv.owner_user_id, inv.id)
                with followed():                # what follows is the table result's, written below
                    isvc.set_characteristics(inv.owner_user_id, inv.id, {"POW": new})
                if target.campaign_id is not None:
                    svc = CampaignService(conn)
                    svc._log(target.campaign_id, actor_id, "pulp_pow", inv.id, "pow", old, new, reason[:200])
                    from cocbot.campaigns.keeper_sheet import follow_change
                    follow_change(conn, actor_id, target.campaign_id, isvc, before,
                                        render("fxclp_table_reason", "en", old=old, new=new, reason=reason)[:200])
                    conn.commit()
            if new == old:
                lines.append(_pow_line(old, new, lang))
    def finish():
        # These views read the committed sheet and conditions on separate connections.
        if res is not None:
            from apps.discord_bot.sanity_day_views import follow
            news_lines, view, _ = follow(db_path, actor_id, target.campaign_id, inv.id, None, lang, assessed=news)
            lines[insert_news:insert_news] = news_lines
            # At a bound (e.g. already at zero HP) there may be no change line to carry the cause.
            if res.reason and not any(c.applied for c in res.changes) and not announcer.Receipt().text:
                lines.append(f"_{escape_markdown(res.reason)}_")
            if views is not None:
                from apps.discord_bot.pulp_next import con_view, dying_view
                key = f"nt:{res.hp_event_id}"
                views.extend(v for v in (None if halving else dying_view(db_path, res.states, lang, key),
                                      None if halving else con_view(db_path, target.campaign_id, inv.id,
                                                                    res.hp_event_id, lang, key), view) if v is not None)
        return "\n".join(lines)


    return finish if tx is not None else finish()


class PickModal(QuestionModal):
    """The Keeper names the phobia or mania (one line); the condition is added on submit."""

    def __init__(self, parent: "TableNextView", button: discord.ui.Button, pick: str, room: int):
        super().__init__(title=label(f"nt_pick_{pick}", parent.lang, 45))
        self.parent, self.button = parent, button
        self.line = self.add_text(label(f"nt_pick_{pick}", parent.lang, 45), required=True, max_length=room)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.parent.add_condition(interaction, self.button, str(self.line.value))


class TableNextView(QuestionView):
    """The next steps on one table result; each button works once (held in memory, as the other next-step buttons)."""

    def __init__(self, db_path: str, lang: str, target: Target, entry: "data.TableEntry",
                 rolled: Sequence[TE.RolledDice] = (), talents: Sequence[Tuple[str, str]] = ()):
        super().__init__(timeout=PANEL_TIMEOUT)
        self.db_path, self.lang, self.target, self.entry, self.rolled = db_path, lang, target, entry, tuple(rolled)
        self.used: set = set()
        self.apply_button = self.condition_button = None
        self.talent_buttons: List[discord.ui.Button] = []
        self.message = None
        self.changes = TE.changes(entry, rolled)
        # The bout's HP are the fallback if History cannot reconstruct the onset.
        self.halve_from: Optional[int] = None
        self.insanity_at_roll: Optional[int] = None
        self.previous_event = None
        if any(c.halve and c.field == "hp" for c in self.changes):
            self.halve_from = resource_value(target.inv, "hp")
            if target.campaign_id is not None:
                with get_conn(db_path) as conn:
                    self.insanity_at_roll = TE.bout_condition(conn, target.campaign_id, target.inv.id,
                                                              target.insanity_event, target.repeat_loss)
        # a participant's numbers change only in the campaign's channels: elsewhere nothing is offered for it
        elsewhere = target.campaign_id is None and _plays(db_path, target.inv.id)
        if self.changes and not elsewhere:
            code = "tr2_keeper_apply" if target.campaign_id else "nt_btn_apply"
            self.apply_button = self._button(label(code, lang, 80, name=target.name, fit_field="name"), "📝",
                                             self._apply, discord.ButtonStyle.danger)
        from cocbot.pulp.amnesia import BOUT_TABLES as _BOUTS, is_amnesia     # the bot sets its own
        amnesia = any(is_amnesia(k, entry) for k in _BOUTS) and _suspends(db_path, target)
        if entry.condition is not None and target.campaign_id is not None and not amnesia:
            self.condition_button = self._button(label("nt_btn_condition", lang, 80), "📌", self._condition,
                                                 discord.ButtonStyle.secondary)
        self.robbed_button = None               # (P p. 76, K p. 160): Robbed's Luck roll, for the player
        if entry.luck_roll and not elsewhere:
            self.robbed_button = self._button(label("b16s_btn_robbed", lang, 80), "🍀", self._robbed,
                                              discord.ButtonStyle.primary)
        self.pick_button = None                 # roll the new phobia or mania on its list
        if self.condition_button is not None and entry.condition.pick:
            self.pick_button = self._button(label(f"sw_s_btn_roll_{entry.condition.pick}", lang, 80), "🎲",
                                            self._roll_pick, discord.ButtonStyle.secondary)
        if target.inv.is_pulp and not elsewhere:
            for key, kind in talents:
                if key in target.inv.talents:
                    continue
                name = (data.talent(key).name if kind == "pulp" and data.talent(key)
                        else R.insane_talents()[key].name if key in R.insane_talents() else key)
                b = self._button(label("nt_btn_talent", lang, 80, talent=name, name=target.name), "✨",
                                 self._talent(key, kind), discord.ButtonStyle.success)
                self.talent_buttons.append(b)

        from apps.discord_bot.questions import Decision
        from dataclasses import asdict
        self.bout_data = dict(table=entry.name, low=entry.low, rolled=[asdict(r) for r in rolled],
                              insanity=target.insanity_event, repeat=target.repeat_loss,
                              hp=self.halve_from, mark=self.insanity_at_roll, values=self._hit_values())
        for item, kind in ((self.apply_button, "table"), (self.condition_button, "table.mark")):
            if item:
                Decision(item).ask(db_path, kind, "keeper" if target.campaign_id else "opener",
                                   campaign=target.campaign_id, investigator=target.inv.id,
                                   user=target.inv.owner_user_id, data=self.bout_data,
                                   amounts=self._hit_values() if kind == "table" else None)

    @property
    def offers(self) -> bool:
        return bool(self.children)

    async def on_timeout(self) -> None:
        from apps.discord_bot.post_views import drop_buttons
        await drop_buttons(self)

    def _button(self, text: str, emoji: str, cb, style) -> discord.ui.Button:
        b = discord.ui.Button(label=text, emoji=emoji, style=style)

        async def run(interaction: discord.Interaction) -> None:
            if id(b) in self.used:
                await _say(interaction, f"⚠️ {render('nb_used', self.lang)}")
                return
            if self.message is None:
                self.message = getattr(interaction, "message", None)
            await cb(interaction, b)
        b.callback = run  # type: ignore[assignment]
        self.add_item(b)
        return b

    async def _done(self, interaction: discord.Interaction, b: discord.ui.Button) -> None:
        """The button is spent: shown disabled on the result."""
        self.used.add(id(b))
        b.disabled = True
        message = getattr(interaction, "message", None)
        if message is not None:
            try:
                await message.edit(view=self)
            except discord.HTTPException:
                log.warning("Could not disable a table next-step button")

    # --- who may press --------------------------------------------------------------------------------------------
    async def _keeper_only(self, interaction: discord.Interaction) -> bool:
        if not (self.target.campaign_id is not None and _is_keeper(self.db_path, self.target.campaign_id,
                                                                   interaction.user.id)):
            await _say(interaction, f"⚠️ {render('nt_keeper_only', self.lang)}")
            return False
        if not _linked(self.db_path, self.target.campaign_id, getattr(interaction, "channel_id", None)):
            await _say(interaction, f"⚠️ {render('nt_unlinked', self.lang)}")
            return False
        return True

    async def _owner_only(self, interaction: discord.Interaction) -> bool:
        if str(interaction.user.id) != str(self.target.inv.owner_user_id):
            await _say(interaction, f"⚠️ {render('nt_owner_only', self.lang, name=self.target.name)}")
            return False
        if self.target.campaign_id is None and _plays(self.db_path, self.target.inv.id):
            await _say(interaction, f"⚠️ {render('nt_in_campaign', self.lang, name=self.target.name)}")
            return False
        return True

    def _ctx(self, interaction: discord.Interaction) -> Ctx:
        return Ctx(db_path=self.db_path, owner_id=interaction.user.id, guild_id=interaction.guild_id, lang=self.lang,
                   channel_id=getattr(interaction, "channel_id", None))


    async def _answer_bout(self, interaction, question, over):
        await self._apply(interaction, self.apply_button, question, over)

    def _hit_values(self):
        return {c.field: resource_value(self.target.inv, c.field) for c in self.changes
                if c.field in ("hp", "mp", "san", "luck")}

    def hit_offer(self, interaction, button, damage):
        """Ask before writing the table result. Keep the original Keeper as actor."""
        from apps.discord_bot.pulp_failures import HitChoice
        from apps.discord_bot.zero_hit import ZeroChoice, stamp
        from apps.discord_bot.post_views import join_views
        from apps.discord_bot.sanity_day_views import send_parts
        from cocbot.campaigns.hits import plan
        from cocbot.db import repo_investigators as repo
        cid, iid, actor = self.target.campaign_id, self.target.inv.id, interaction.user.id
        views = []

        def write(tx, live=None, reduce=None):
            if id(button) in self.used:
                raise InvalidState(Msg("nb_used"))
            from cocbot.campaigns.questions import finish
            finish(tx, button.question.question_id, "answered", tx.presser, "apply")
            return apply_changes(self.db_path, actor, self.target, self.changes, self.entry.name, self.lang,
                                 views, channel=interaction.channel_id, tx=tx, reduce=reduce)

        async def post(it, finish, note):
            self.used.add(id(button))
            if finish is None:
                await self._done(interaction, button)
                return
            text = "\n".join(filter(None, (note, finish())))
            await announcer.post(it, text, join_views(*views))
            await self._done(interaction, button)

        with get_conn(self.db_path) as conn:
            inv = (CampaignService(conn).entry(actor, cid, iid).investigator if cid else repo.get(conn, iid))
            if not inv or inv.owner_user_id != self.target.inv.owner_user_id:
                raise InvalidState(Msg("pulp_changed"))
            seen = self.bout_data["values"]
            receipt = plan(conn, cid, inv, "table", damage)
            if receipt.question == "resist":
                view = HitChoice(self.db_path, self.lang, inv, cid, interaction.id, write, post)
                text = view.prompt(damage)
            elif receipt.question == "zero":
                view = ZeroChoice(self.db_path, self.lang, inv, cid, interaction.id, [(None, damage)],
                                  stamp(conn, cid, iid), write, post, source="table")
                text = view.prompt()
            else:
                return False
        view.ask(self.db_path, "table.hit", "either" if receipt.question == "resist" else "keeper" if cid else "opener",
                 user=inv.owner_user_id, campaign=cid, investigator=iid, channel=interaction.channel_id,
                 premises={"hp": 0} if receipt.question == "zero" else None, amounts=seen,
                 data=dict(damage=damage, actor=actor, request=interaction.id,
                 parent=button.question.question_id, stamp=getattr(view, "seen", None)), prompt=text)
        return view, text

    async def _apply(self, interaction: discord.Interaction, b: discord.ui.Button, question=None, over=None) -> None:
        from apps.discord_bot.sanity_loss_views import BoutQuestionView
        if not await (self._keeper_only(interaction) if self.target.campaign_id is not None
                      else self._owner_only(interaction)):
            return
        cid = self.target.campaign_id
        views: list = []
        try:
            if id(b) in self.used:
                raise InvalidState(Msg("nb_used"))
            damage = next((-c.delta for c in self.changes if c.field == "hp" and not c.halve and c.delta < 0), 0)
            offer = self.hit_offer(interaction, b, damage) if damage else None
            if offer:
                view, prompt = offer
                await interaction.response.send_message(prompt, view=view, ephemeral=cid is None)
                return
            decision = question or b.question
            with decision.answering(interaction, "apply" if not question else "over" if over else "still") as tx:
                text = apply_changes(self.db_path, interaction.user.id, self.target, self.changes, self.entry.name,
                                     self.lang, views, halve_from=self.halve_from, insanity=self.insanity_at_roll,
                                     previous_event=self.previous_event, channel=interaction.channel_id,
                                     bout=question.bout_event if question else None, over=over, tx=tx)
            if callable(text):
                text = text()
        except CharacterError as e:
            await reply_error(interaction, e, self._ctx(interaction))
            return
        if isinstance(text, PendingBout):
            view = BoutQuestionView(self, cid, text.event, self.target.name, answer=self._answer_bout)
            view.source_press = interaction
            await view.present(interaction,
                render("fx18f4_table", self.lang, name=self.target.name, bout=text.label, loss=text.loss),
                ephemeral=True)
            return
        self.used.add(id(b))  # all questions on this result share its one Apply
        from apps.discord_bot.post_views import join_views
        from apps.discord_bot.sanity_day_views import send_parts
        first = interaction.response.send_message
        if question:
            await question._close(interaction, "fx14l_bout_over_closed" if over else "fx14l_bout_still_closed_rest")
            said = render("fx13z_bout_over_said" if over else "fx18f4_still", self.lang, name=self.target.name)
            text = said + "\n" + text
            first = interaction.followup.send
        await announcer.post(interaction, text, join_views(*views))
        await self._done(getattr(question, "source_press", None) if question else interaction, b)

    # --- Robbed's Luck roll ------------------------------------------------------------------------
    async def _robbed(self, interaction: discord.Interaction, b: discord.ui.Button) -> None:
        """The hero's player makes the Luck roll Robbed names (an ordinary Luck check, as Amnesia's crisis roll): a
        success, the Treasured Possession was not taken; a failure, it was (the bot's reading of the roll's sense)."""
        from apps.discord_bot.pulp_next import post_check_roll
        if str(interaction.user.id) != str(self.target.inv.owner_user_id):
            await _say(interaction, f"⚠️ {render('b16s_robbed_who', self.lang, name=self.target.name)}")
            return
        channel = getattr(interaction, "channel_id", None)
        with get_conn(self.db_path) as conn:
            if self.target.campaign_id is not None:
                ctx = CampaignService(conn).context(interaction.user.id, channel)
                now = ctx.investigator.id if ctx is not None and ctx.campaign.id == self.target.campaign_id else None
            else:
                from cocbot.characters.service import InvestigatorService
                act = InvestigatorService(conn).active(interaction.user.id, interaction.guild_id)
                now = act.id if act is not None else None
        if now != self.target.inv.id:
            await _say(interaction, f"⚠️ {render('nb_switched', self.lang, name=self.target.name)}")
            return
        self.used.add(id(b))                     # taken now: a second press while this one rolls is refused
        roll = await post_check_roll(interaction, self.db_path, "LUCK", self.lang, dying_roll=False)
        if roll is None:
            self.used.discard(id(b))
            return
        text = render("b16s_robbed_kept" if outcome(roll).passed else "b16s_robbed_taken", self.lang, name=self.target.name,
                      roll=roll.id)
        try:
            await interaction.followup.send(text[:2000], allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            log.warning("Could not post the Robbed Luck roll's reading")
        await self._done(interaction, b)

    def _length(self) -> Optional[str]:
        d = TE.duration(self.entry, self.rolled)
        lang = "en" if self.lang == "both" else self.lang
        from cocbot.ui.pulp_text import dice_unit
        return dice_unit(d.unit, d.total, lang) if d is not None else None

    async def _condition(self, interaction: discord.Interaction, b: discord.ui.Button) -> None:
        if not await self._keeper_only(interaction):
            return
        cond = self.entry.condition
        if cond.pick:
            # a phobia or mania outlasts the bout: named without the bout's length
            await interaction.response.send_modal(PickModal(self, b, cond.pick, TE.pick_room(cond.label, None)))
            return
        await self.add_condition(interaction, b, None)

    async def _roll_pick(self, interaction: discord.Interaction, b: discord.ui.Button) -> None:
        """1D100 on the phobia or mania list (Keeper Rulebook pp. 160-161), posted with its own "Add as
        condition", which adds this result's condition named with it (the free-text way stays on this post)."""
        if not await self._keeper_only(interaction):
            return
        from apps.discord_bot.pulp_views import rng
        from cocbot.campaigns.sanity_bouts import PICK_TABLES, pick_name
        from cocbot.ui.pulp_text import table_text
        pick = self.entry.condition.pick
        self.used.add(id(b))
        tr = R.roll_table(PICK_TABLES[pick], rng())
        name = pick_name(pick, tr.entry, "en" if self.lang == "both" else self.lang)
        text = "\n".join([table_text(tr, self.lang, about=self.target.name),
                          render("fx13s_pick_rolled", self.lang, name=self.target.name)])
        view = None
        if self.condition_button is not None and id(self.condition_button) not in self.used:
            view = announcer.View(timeout=PANEL_TIMEOUT)
            add = discord.ui.Button(label=label("nt_btn_condition", self.lang, 80), emoji="📌",
                                    style=discord.ButtonStyle.secondary)

            async def press(it: discord.Interaction) -> None:
                if not await self._keeper_only(it):
                    return
                await self.add_condition(it, self.condition_button, name)
                add.disabled = True
                try:
                    await it.message.edit(view=view) if getattr(it, "message", None) is not None else None
                except discord.HTTPException:
                    log.warning("Could not disable a rolled phobia's button")
            add.callback = press  # type: ignore[assignment]
            view.add_item(add)
        from apps.discord_bot.post_views import hold
        await announcer.post(interaction, text, view)
        await self._done(interaction, b)

    async def add_condition(self, interaction: discord.Interaction, b: discord.ui.Button, picked: Optional[str]) -> None:
        if id(b) in self.used:
            await _say(interaction, f"⚠️ {render('nb_used', self.lang)}")
            return
        base = self.entry.condition.label
        from cocbot.pulp.amnesia import BOUT_TABLES as _BOUTS, is_amnesia
        if any(is_amnesia(k, self.entry) for k in _BOUTS) and no_pulp_talents(self.db_path, self.target):
            base = self.entry.name              # no pulp talents to lose, none named
        # a phobia or mania (an entry with a pick) outlasts the bout, so its condition carries no bout length
        text = TE.condition_label(base, picked, None if self.entry.condition.pick else self._length())
        self.used.add(id(b))
        try:
            with b.question.answering(interaction, "condition") as conn:
                condition = CampaignService(conn).add_condition(interaction.user.id, self.target.campaign_id,
                                                                self.target.inv.id, text)
        except CharacterError as e:
            self.used.discard(id(b))
            await reply_error(interaction, e, self._ctx(interaction))
            return
        added = ""
        if self.entry.condition.pick in ("phobia", "mania"):     # its effect while insane
            added += "\n" + render(f"cs_s_{self.entry.condition.pick}_note", self.lang, name=self.target.name)
        await announcer.post(interaction, added)
        await self._done(interaction, b)

    def _talent(self, key: str, kind: str):
        async def cb(interaction: discord.Interaction, b: discord.ui.Button) -> None:
            from cocbot.pulp.service import PulpService
            from cocbot.ui.pulp_text import talent_change_text
            if not await self._owner_only(interaction):
                return
            self.used.add(id(b))
            try:
                from cocbot.pulp.one_tx import one_tx
                decision = getattr(b, "question", None)
                with get_conn(self.db_path) as raw, (decision.answering(interaction, key) if decision
                                                     else one_tx(raw)) as conn:
                    if kind == "insane" and self.target.campaign_id is not None:
                        require_insane_offer(conn, self.target.campaign_id, self.target.inv.id,
                                             interaction.channel_id, self.target.insanity_event)
                    change = PulpService(conn).add_talent(interaction.user.id, self.target.inv.id, key, kind,
                                                          TALENT_SOURCE[kind],
                                                          channel_id=getattr(interaction, "channel_id", None))
                    names = localized_names(conn)
            except CharacterError as e:
                self.used.discard(id(b))
                await reply_error(interaction, e, self._ctx(interaction))
                return
            await announcer.post(interaction)
            await self._done(interaction, b)
            if hasattr(self, "sanity_post_id"):
                from apps.discord_bot.sanity_day_views import original_post
                message = original_post(self, interaction)
                if message:
                    try:
                        await message.edit(view=self)
                    except discord.HTTPException:
                        log.warning("Could not disable the original Add button")
            from apps.discord_bot.pulp_talent_choice import ask_choice          # its choice, asked now
            await ask_choice(interaction, self.db_path, self.lang, self.target.inv.id, change.talent_key,
                             public=self.target.campaign_id is not None)
        return cb


def current_insanity(conn, target, channel):
    """A named table roll goes with the latest active onset that offered a talent here."""
    row = conn.execute(
        "SELECT e.event_id FROM campaign_events e JOIN campaign_conditions c "
        "ON e.old_value=CAST(c.condition_id AS TEXT) JOIN questions q ON q.event_id=e.event_id "
        "WHERE e.kind=? AND e.field IN (?,?) AND e.campaign_id=? AND e.investigator_id=? "
        "AND c.removed_at IS NULL AND q.kind='mythos' AND q.channel_id=? ORDER BY e.event_id DESC LIMIT 1",
        (sanity_day.INSANITY, sanity_day.TEMPORARY, sanity_day.INDEFINITE, target.campaign_id,
         target.inv.id, str(channel))).fetchone()
    return row[0] if row else None


def onset_roll(conn, event):
    """Find the same INT roll the button would carry, including a successful push."""
    row = conn.execute(
        "SELECT coalesce(a.new_value,r.new_value) FROM campaign_events e JOIN campaign_events r "
        "ON r.ref_id=e.ref_id AND r.kind=? LEFT JOIN campaign_events a ON a.ref_id=r.event_id AND a.kind=? "
        "WHERE e.event_id=? AND e.field=?", (sanity_day.INT_ROLL, sanity_day.INT_LUCK,
                                             event, sanity_day.TEMPORARY)).fetchone()
    return int(row[0].split()[0][1:]) if row else None


def talent_receipt(conn, event):
    row = conn.execute("SELECT question_id FROM questions WHERE kind='san.add' AND event_id=?", (event,)).fetchone()
    return questions.get(conn, row[0]) if row else None


def legacy_award(conn, event):
    """Before san.add, the only receipt for a completed Add was the hero's campaign history."""
    rows = conn.execute(
        "SELECT a.new_value, a.investigator_id FROM campaign_events e JOIN campaign_events a ON a.campaign_id=e.campaign_id "
        "AND a.investigator_id=e.investigator_id WHERE e.event_id=? AND a.event_id>e.event_id "
        "AND a.kind='pulp_talent_add' AND a.reverted_by_event_id IS NULL "
        "AND NOT EXISTS (SELECT 1 FROM questions q WHERE q.kind='san.add' AND q.investigator_id=e.investigator_id "
        "AND q.event_id>e.event_id AND q.event_id<a.event_id AND q.status='answered') ORDER BY a.event_id", (event,))
    keys = {entry.name: key for key, entry in R.insane_talents().items()}
    for name, iid in rows:
        if name in keys and conn.execute("SELECT 1 FROM investigator_talents WHERE investigator_id=? AND talent_key=?",
                                         (iid, keys[name])).fetchone():
            return name
    return None


def legacy_add(conn, db_path, interaction, lang):
    """Import a result only from its own Add post and only for its named participant."""
    msg, channel, user = interaction.message, interaction.channel_id, interaction.user.id
    table = data.tables()["insane_talents"]
    head = (msg.content or "").partition("\n")[0]
    result = next(((entry, n) for entry in table.entries for n in range(entry.low, entry.high + 1)
                   if any(head == render("pp_table_head", loc, table=table.name, die=table.die, roll=n,
                                         entry=entry.name) for loc in ("en", "zh"))), None)
    if not result:
        return None, None
    entry, n = result
    with one_tx(conn) as tx:
        svc = CampaignService(tx)
        camp = svc.campaign_for_channel(channel)
        if not camp:
            return None, None
        row = tx.execute("SELECT investigator_id FROM campaign_investigators WHERE campaign_id=? AND user_id=? "
                         "AND status='active'", (camp.id, str(user))).fetchone()
        if not row:
            return None, None
        inv = svc._view(svc._participant(camp.id, row[0]))
        if not any(render("nt_about", loc, name=inv.name) in msg.content.splitlines() for loc in ("en", "zh")):
            return None, None
        prior = tx.execute("SELECT event_id FROM questions WHERE kind='mythos' AND channel_id=? "
                           "AND investigator_id=? AND campaign_id=? AND CAST(message_id AS INTEGER)<? "
                           "ORDER BY event_id DESC LIMIT 1", (str(channel), inv.id, camp.id, int(msg.id))).fetchone()
        if not prior:
            return None, None
        event = prior[0]
        require_insane_offer(tx, camp.id, inv.id, channel, event)
        receipt = talent_receipt(tx, event)
        if not receipt:
            if held := legacy_award(tx, event):
                return None, render("talent_already_held", lang, key=held)
            view = insane_talent_view(tx, db_path, lang, Target(inv, camp.id, event), entry, n,
                                      onset_roll(tx, event), channel, user, message=msg.id)
            if not view:
                return None, render("talent_already_held", lang, key=entry.name)
            view.sanity_post_id = msg.id
            return view, None
    if str(msg.id) != receipt["message_id"] or receipt["status"] != "open":
        return None, render("nb_used", lang)
    return recover(db_path, user, channel, lang, custom=f"question:{receipt['question_id']}:add")


def draw_insane_talent(db_path, lang, target, actor, channel, rng, roll=None):
    """Claim the draw and its Add together. A free table roll has no onset to claim."""
    cid, iid = target.campaign_id, target.inv.id
    with get_conn(db_path) as db, one_tx(db) as conn:
        event = target.insanity_event or current_insanity(conn, target, channel)
        if event is None:
            return None
        require_insane_offer(conn, cid, iid, channel, event)
        svc = CampaignService(conn)
        inv = svc._view(svc._participant(cid, iid))
        receipt = talent_receipt(conn, event)
        if not receipt:
            if target.insanity_event is None and (held := legacy_award(conn, event)):
                raise InvalidState(Msg("talent_already_held", key=held))
            tr = R.roll_table("insane_talents", rng)
            view = insane_talent_view(conn, db_path, lang, Target(inv, cid, event), tr.entry, tr.roll,
                                      roll or onset_roll(conn, event), channel, actor)
            text = table_text(tr, lang, campaign=True, about=inv.name)
            if not view:
                text += "\n" + render("talent_already_held", lang, key=tr.entry.name)
            return text, view
    key = receipt["snapshot"]["data"]["key"]
    if key in inv.talents:
        raise InvalidState(Msg("talent_already_held", key=R.insane_talents()[key].name))
    if target.insanity_event is None and receipt["status"] == "open" and str(actor) == receipt["user_id"]:
        view, _ = recover(db_path, actor, channel, lang, custom=f"question:{receipt['question_id']}:add")
        if view:
            return render("sanity_talent_drawn", lang, talent=R.insane_talents()[key].name), view
    raise InvalidState(Msg("nb_used"))


def insane_talent_view(conn, db_path, lang, target, entry, result, roll, channel, actor=None, *, message=None):
    """The saved Add decision doubles as the receipt for the Keeper's one draw per insanity."""
    if roll and concealed_campaign(conn, roll) is not None:
        roll = None
    key = R.insane_talent_key(entry.name)
    view = TableNextView(db_path, lang, target, entry, talents=[(key, "insane")])
    offer = Decision(*view.talent_buttons).ask(
        db_path, "san.add", "opener", user=target.inv.owner_user_id, campaign=target.campaign_id,
        investigator=target.inv.id, event=target.insanity_event, roll=roll, channel=channel,
        data=dict(key=key, result=result), tx=conn, message=message)
    if not view.talent_buttons:
        if actor is not None:
            questions.finish(conn, offer.question_id, "withdrawn", actor, "held")
        return None
    return view


def restore_insane_talent(conn, db_path, lang, q):
    from cocbot.db import repo_investigators as repo
    saved = q["snapshot"]["data"]
    entry = R.insane_talents().get(saved["key"])
    inv = repo.get(conn, q["investigator_id"])
    if not entry or not inv or str(inv.owner_user_id) != q["user_id"]:
        return None
    if saved["key"] in inv.talents:
        raise InvalidState(Msg("talent_already_held", key=entry.name))
    require_insane_offer(conn, q["campaign_id"], inv.id, q["channel_id"], q["event_id"])
    target = Target(inv, q["campaign_id"], q["event_id"])
    view = insane_talent_view(conn, db_path, lang, target, entry, saved["result"], q["roll_id"], q["channel_id"])
    if view:
        view.sanity_post_id = q["message_id"]
    return view


def restore_table(conn, db_path, lang, q):
    from cocbot.db import repo_investigators as repo
    from cocbot.pulp import data
    saved = q["snapshot"]["data"]
    entry = next((e for table in data.tables().values() for e in table.entries
                  if e.name == saved["table"] and e.low == saved["low"]), None)
    inv = repo.get(conn, q["investigator_id"])
    if not entry or not inv:
        return None
    target = Target(inv, q["campaign_id"], saved["insanity"], saved["repeat"])
    view = TableNextView(db_path, lang, target, entry, [TE.RolledDice(**r) for r in saved["rolled"]])
    view.halve_from, view.insanity_at_roll, view.bout_data = saved["hp"], saved["mark"], saved
    if q["kind"] == "bout":
        from apps.discord_bot.sanity_loss_views import BoutQuestionView
        return BoutQuestionView(view, q["campaign_id"], q["bout_id"], inv.name, answer=view._answer_bout)
    for item in list(view.children):
        if item is not (view.apply_button if q["kind"] == "table" else view.condition_button):
            view.remove_item(item)
    return view


def table_view(db_path: str, lang: str, target: Optional[Target], entry: Optional["data.TableEntry"],
               rolled: Sequence[TE.RolledDice] = (), talents: Sequence[Tuple[str, str]] = ()) -> Optional[TableNextView]:
    if target is None or entry is None:
        return None
    view = TableNextView(db_path, lang, target, entry, rolled, talents)
    return view if view.offers else None


# --- Roll the bout ------------------------------------------------------------------------------------------------

BOUT_TABLES = ("bout_real_time", "bout_summary")


def casting_button(db_path, roll, lang):
    """An optional Keeper table roll. Applying an effect stays a separate, targeted action."""
    from cocbot.ui.roll_text import casting_failure
    button = discord.ui.Button(label=label("fx18z_cast_btn", lang, 80))

    async def press(interaction):
        from apps.discord_bot.pulp_views import rng
        from apps.discord_bot.sanity_day_views import send_post
        from cocbot.rolls.service import RollService
        from cocbot.ui.pulp_text import table_text
        try:
            with get_conn(db_path) as conn:
                svc = CampaignService(conn)
                now = RollService(conn)._get(roll.id)
                here = svc.campaign_for_channel(interaction.channel_id)
                if (not now or not casting_failure(now) or now.replaced_by or not here
                        or here.id != roll.campaign_id or svc.channel_rules(here.id)[1].ruleset != "pulp"
                        or now.investigator_id != roll.investigator_id or now.campaign_id != here.id):
                    raise InvalidState(Msg("fx17c_talent_rules"))
                target = Target(svc.entry(interaction.user.id, here.id, now.investigator_id).investigator, here.id)
        except CharacterError as e:
            await reply_error(interaction, e, Ctx(db_path, interaction.user.id, interaction.guild_id, lang))
            return
        result = R.roll_table("failed_casting", rng())
        extras = TE.roll_extras(result, rng())
        text = table_text(result, lang, campaign=True, rolled=extras, about=target.name)
        view = table_view(db_path, lang, target, result.entry, extras)
        await send_post(interaction, text, view, allowed_mentions=discord.AllowedMentions.none())

    button.callback = press
    return button


def offer_bout(conn, roll) -> bool:
    return TE.bout_due(conn, roll) is not None and not TE.bout_done(conn, roll.id)


async def press_bout(parent, interaction: discord.Interaction, lang: str, table_key: str) -> None:
    """A Keeper of the roll's campaign rolls the bout on `table_key` about the roll's investigator and applies the
    talent's fixed Sanity loss through the campaign's writer, with a history line keyed to the roll; once per roll."""
    from apps.discord_bot.pulp_next import _redraw_roll
    from apps.discord_bot.pulp_views import rng
    from cocbot.rolls.service import RollService
    from cocbot.ui.pulp_text import table_text
    from cocbot.ui.quick_adjust_text import result_text
    with get_conn(parent.db_path) as conn:
        roll = RollService(conn)._get(parent.roll_id)
        due = TE.bout_due(conn, roll) if roll is not None else None
        from cocbot.campaigns.standing import pulp_changed
        changed = roll and pulp_changed(conn, roll.campaign_id)
        keeper = roll is not None and CampaignService(conn).role_of(roll.campaign_id, interaction.user.id) in KEEPER_ROLES
        done = roll is not None and TE.bout_done(conn, roll.id)
    if not keeper:
        await _say(interaction, f"⚠️ {render('nt_keeper_only', lang)}")
        return
    if not _linked(parent.db_path, roll.campaign_id, roll.channel_id):
        await _say(interaction, f"⚠️ {render('rs3_unlinked', lang)}")
        return
    if changed:
        await _say(interaction, render("fx17c_bout_rules", lang))
        return
    if due is None or done:
        await _say(interaction, f"⚠️ {render('nb_used', lang)}")
        return
    talent_key, part = due
    tr = R.roll_table(table_key, rng())
    rolled = TE.roll_extras(tr, rng())
    cid, iid = roll.campaign_id, roll.investigator_id
    table_name = data.tables()[table_key].name

    def resolve(svc: CampaignService):
        from cocbot.campaigns.standing import require_pulp, require_roll
        require_pulp(svc.conn, cid, "fx17c_bout_rules")
        current = RollService(svc.conn)._get(roll.id)
        require_roll(svc.conn, current)
        if current is None or not offer_bout(svc.conn, current):
            raise InvalidState(Msg("nt_bout_done"))
        return svc.require_keeper(interaction.user.id, cid), svc.entry(interaction.user.id, cid, iid).investigator

    temporary: list = []
    from cocbot.mechanics import dice as _dice
    recall_hours = _dice.roll_dice(1, 10)[0]       # rolled now, used only for a hero not insane

    def after(svc: CampaignService, camp, inv, changes) -> None:
        # a hero who was not insane becomes temporarily insane (Pulp Cthulhu p. 77), set here once
        insane = svc.conn.execute("SELECT 1 FROM campaign_conditions WHERE campaign_id=? AND investigator_id=? AND "
                                  "bot_key IN ('indefinite', 'temporary', 'permanent') AND removed_at IS NULL",
                                  (cid, iid)).fetchone() is not None
        bout_event = svc._log(cid, interaction.user.id, TE.BOUT_EVENT, iid, "bout", None, f"{table_name}: {tr.entry.name}",
                              ref_id=TE.bout_key(svc.conn, roll.id))
        if not insane:
            from cocbot.campaigns import sanity_day as SD
            loss_event = SD.latest_san_event(svc.conn, cid, iid) if changes else None
            hours = recall_hours
            lang_l = "zh" if lang == "zh" else "en"
            ins = SD._set(svc, interaction.user.id, cid, iid, SD.TEMPORARY, render("s2_cond_temporary", lang_l, hours=hours),
                          int(loss_event) if loss_event else int(bout_event), False)
            temporary.append((hours, ins))

    name = R.insane_talents()[talent_key].name if talent_key in R.insane_talents() else talent_key
    raw = {"san": f"-{int(part.fail_san)}"} if part.fail_san else {}
    from apps.discord_bot.pulp_amnesia import post as amnesia_post
    from cocbot.campaigns.sanity_day import assess
    from cocbot.pulp.one_tx import one_tx
    try:
        with parent.bout_decision.answering(interaction, table_key) as conn:
            res = quick_adjust(conn, interaction.user.id, resolve, raw, name, after=after,
                               rolled=True)        # the talent's own loss: Mythos Hardened halves it
            # Recall's own point can also cross the daily threshold. That later mark did not cause this bout.
            target = Target(res.investigator, cid, temporary[0][1].event_id if temporary else None,
                            repeat_loss=None if temporary else res.san_event)
            assessed = assess(conn, interaction.user.id, cid, iid, res.san_event, lang, part_of_bout=True)
            am_lines, am_view = amnesia_post(parent.db_path, interaction.user.id, target, table_key, tr.entry,
                                             rolled, lang, tx=conn)
    except CharacterError as e:
        await reply_error(interaction, e, Ctx(db_path=parent.db_path, owner_id=interaction.user.id,
                                              guild_id=interaction.guild_id, lang=lang,
                                              channel_id=getattr(interaction, "channel_id", None)))
        return
    lines = [table_text(tr, lang, campaign=True, rolled=rolled, about=target.name,
                        standard=no_pulp_talents(parent.db_path, target))]
    if temporary:
        from cocbot.pulp.states import condition_name
        hours, ins = temporary[0]
        lines.append(render("sw_s_recall_temporary", lang, name=target.name, hours=hours,
                            label=condition_name(None, ins.key, ins.label, lang)))
    view = table_view(parent.db_path, lang, target, tr.entry, rolled)
    if res.changes:       # the fixed loss's day total, insanity and Roll INT (sanity_day_views)
        from apps.discord_bot.sanity_day_views import follow, with_lines
        # Insane recall's point is part of the bout just rolled (Pulp Cthulhu p. 77): no second bout
        extra, view, news = follow(parent.db_path, interaction.user.id, cid, iid, res.san_event, lang, host=view,
                                   part_of_bout=True, assessed=assessed)
        lines.append(with_lines(result_text(res, lang, insanity_line=news is None), extra, res.reason))
    elif res.halved:      # Mythos Hardened halved the point to nothing: said
        lines.append(result_text(res, lang))
    lines[1:1] = am_lines
    if am_view is not None:
        from apps.discord_bot.post_views import join_views
        view = join_views(view, am_view)
    from apps.discord_bot.sanity_day_views import send_post       # a long post goes on in more messages
    await announcer.post(interaction, "\n".join(lines), view)
    await _redraw_roll(parent, getattr(interaction, "message", None))


__all__ = ["BOUT_TABLES", "PickModal", "TableNextView", "Target", "apply_changes", "offer_bout", "press_bout",
           "resolve_target", "table_view", "target_choices"]
