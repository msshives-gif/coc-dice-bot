"""Combat posts before and after Apply, including Armour, redraws and wound buttons."""
from __future__ import annotations

import logging
from weakref import WeakValueDictionary
from typing import List, Optional, Sequence

import discord

from engine.discord.post_views import drop_buttons, hold, join_views
from engine.discord import announcer, delivery, replies
from apps.discord_bot.posts.questions import QuestionView, QuestionModal
from apps.discord_bot.play.combat.damage_text import blast_lines, damage_weapon, damage_text, per_lang
from cocbot import combat as C
from cocbot.combat_apply import Applied, free_reverted
from cocbot.combat_damage import _investigator
from engine.errors import CharacterError, InvalidState
from cocbot.combat_sets import _with_run
from cocbot.ui.sheet_changes import earlier_ammo
from engine.storage.connection import get_conn
from engine.text.i18n import Msg, label, localize, render
from cocbot.rulesets import PULP
from engine.text.post_text import split_message
from cocbot.ui.quick_adjust_text import result_text, format_hit
from cocbot.rolls.service import RollService
from cocbot.campaigns.service import CampaignService
from cocbot.skill_names import skill_name
from cocbot.pulp.states import DEAD, DYING, UNCONSCIOUS_CON, UNCONSCIOUS_ZERO, held, MAJOR_WOUND, STABILISED
from engine.storage.one_tx import one_tx
from engine.table import audience

log = logging.getLogger(__name__)

DAMAGE_WINDOW = 30 * 60         # the Armour and Apply buttons, as long as a roll's own buttons


def luck_on(view) -> bool:
    """The damage post's view carries the Spend Luck button of a set of shots or volleys."""
    b = getattr(view, "set_luck_button", None)
    return view is not None and b is not None and b in view.children


def ended_refusal(db_path: str, interaction, campaign_id: Optional[int]) -> Optional[str]:
    """What stops the damage post's Keeper buttons (Armour, Apply) before the Keeper check: only the
    campaign having ended. The attacker having left the campaign does not: applying is the
    Keeper's act on a target still in it (apply_damage checks the target)."""
    if campaign_id is None:
        return None
    with get_conn(db_path) as conn:
        camp = conn.execute("SELECT name, status FROM campaigns WHERE campaign_id=?", (int(campaign_id),)).fetchone()
        if camp is None or camp[1] == "active":
            return None
        lang = replies.language(conn, interaction)
    return f"⚠️ {render('fx13x_ended', lang, campaign=camp[0])}"


def damage_question(view, parent, d, kind, *, iid=None, data=None, prompt=None):
    if d and d.campaign_id:
        view.ask(parent.db_path, "damage." + kind, "keeper", amounts=("hp",), campaign=d.campaign_id, damage=d.id,
                 roll=d.roll_id, investigator=iid, message=getattr(parent.message, "id", None),
                 data=data, prompt=prompt)
    return view


def armour_snapshot(d):
    return dict(armour=d.armour, applied=d.applied_to, claims=d.detail.get("applied_hits"),
                version=d.detail.get("luck_version"), hits=d.hits)


def damage_message_id(conn, damage_id, channel):
    row = conn.execute("SELECT message_id FROM questions WHERE kind='damage.post' AND damage_id=? "
                       "AND channel_id=? AND message_id IS NOT NULL ORDER BY question_id DESC LIMIT 1",
                       (damage_id, str(channel))).fetchone()
    return row[0] if row else None


# History can edit a live post without changing the damage or freeing its hit.
# Only Apply frees reverted hits. Keep their names on the view across that step.
damage_posts = WeakValueDictionary()


async def show_revert(db_path, event_id, interaction, *, check=None):
    view = damage_posts.get((db_path, event_id))
    if view and view.message and not view.is_finished():
        await view.redraw(view.message, interaction=interaction, history=True, check=check)


class DamageView(QuestionView):
    """The damage post's buttons: anyone sees them; each press decides who may act."""

    def __init__(self, db_path: str, damage_id: int, lang: str, keeper: bool = True, tick_roll: Optional[int] = None,
                 *, recovery=False):
        super().__init__(timeout=DAMAGE_WINDOW)
        self.db_path, self.damage_id, self.lang = db_path, damage_id, lang
        self.tick_roll = tick_roll
        self.message = None
        self.earlier_messages: list = []
        self.reverted = {}
        self.armour_button = self.apply_button = self.tick_button = None
        if keeper:
            self.armour_button = discord.ui.Button(label=label("cb_btn_armour", lang, 80), emoji="🛡️",
                                                   style=discord.ButtonStyle.secondary, row=0)
            self.armour_button.callback = self._armour  # type: ignore[assignment]
            self.add_item(self.armour_button)
            self.apply_button = discord.ui.Button(label=label("cb_btn_apply", lang, 80), emoji="🩸",
                                                  style=discord.ButtonStyle.danger, row=0)
            self.apply_button.callback = self._apply  # type: ignore[assignment]
            self.add_item(self.apply_button)
        self.tough = None                   # Tough Guy on the hit's own post (row 1)
        if keeper:
            from apps.discord_bot.play.combat.pulp_tough_guy import About, ToughGuyButtons
            d = self._damage()
            if d:
                damage_question(self, self, d, "post", prompt=blast_lines(d, lang)[0]
                                if d.detail.get("blast_yards") else None)
            if recovery:
                return
            if d is not None and d.campaign_id is not None:
                self.tough = ToughGuyButtons(db_path, lang, About(d.campaign_id, damage_id=damage_id), self.redraw,
                                             row=1)
                self.tough.place(self)
                self.tough.show_target(d)
        if tick_roll is not None:
            from apps.discord_bot.play.rolls.improvement_views import tick_button
            with get_conn(db_path) as conn:
                roll = RollService(conn)._get(tick_roll)
            self.tick_button = tick_button(db_path, roll, lang)
            self.tick_button.row = 0
            self.tick_button.callback = self._tick  # type: ignore[assignment]
            self.add_item(self.tick_button)

    async def on_timeout(self) -> None:
        await drop_buttons(self)

    def _damage(self) -> Optional[C.Damage]:
        with get_conn(self.db_path) as conn:
            d = C.damage_by_id(conn, self.damage_id)
            if d and d.detail.get("run") and not d.detail["run"].get("left"):
                _with_run(conn, d.detail)  # another post's Keeper ruling may have settled this set
            return d

    async def _keeper_only(self, interaction) -> Optional[C.Damage]:
        d = self._damage()
        closed = None if d is None else ended_refusal(self.db_path, interaction, d.campaign_id)
        if closed is not None:
            await replies.private(interaction, closed)
            return None
        if d is None or not audience.is_gm(self.db_path, d.campaign_id, interaction.user.id):
            await replies.refuse(interaction, "gm_only", self.db_path)
            return None
        return d

    async def _armour(self, interaction: discord.Interaction) -> None:
        d = await self._keeper_only(interaction)
        if d is None:
            return
        await interaction.response.send_modal(ArmourModal(self, replies.language(self.db_path, interaction), d.armour,
                                                          getattr(interaction, "message", None)))

    async def _apply(self, interaction: discord.Interaction, offset: int = 0) -> None:
        from apps.discord_bot.play.combat.apply_views import ApplyPickView
        d = await self._keeper_only(interaction)
        if d is None:
            return
        plang = replies.language(self.db_path, interaction)
        with get_conn(self.db_path) as conn:
            with one_tx(conn) as tx:
                # A hit whose History entry was reverted can be applied again.
                d = free_reverted(tx, d.id) or d
        if d.applied_to is not None:
            await replies.private(interaction, f"⚠️ {render('cb_applied_already', plang, name=_name_of(self.db_path, d.applied_to))}")
            return
        try:
            with get_conn(self.db_path) as conn:
                roster = CampaignService(conn).roster(interaction.user.id, d.campaign_id)
                from cocbot.characters.sheet_values import load
                people = [(e.investigator.id, e.investigator.name, load(conn, e.investigator.id).armour) for e in roster]
                if d.detail.get("blast_yards"):
                    people = [p for p in people if str(p[0]) not in d.detail.get("applied_hits", {})]
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.db_path)
            return
        if not people:
            code = "fx18f1_complete" if d.detail.get("blast_yards") else "cb_apply_nobody"
            await replies.private(interaction, f"⚠️ {render(code, plang)}")
            return
        view = ApplyPickView(self, people, plang, offset)
        if offset:
            await interaction.response.edit_message(content=render("cb_apply_pick", plang), view=view)
        else:
            await replies.private(interaction, render("cb_apply_pick", plang), view=view)

    async def _tick(self, interaction: discord.Interaction) -> None:
        from apps.discord_bot.play.rolls.improvement_views import apply_tick
        roll = await apply_tick(self.db_path, interaction, self.tick_roll, self.tick_button.question)
        if roll is None:
            return
        plang = replies.language(self.db_path, interaction)
        with get_conn(self.db_path) as conn:
            name = skill_name(conn, roll.subject_key or "", plang)
        await replies.private(interaction, render("b3_ticked_line", plang, skill=name))
        self.remove_item(self.tick_button)
        await self.redraw(getattr(interaction, "message", None), interaction.followup.send, interaction=interaction)

    def _display_damage(self, d, conn):
        d, reverted = C.standing_damage(conn, d)
        self.reverted.update(reverted)
        for event, *_ in (d.detail.get("tough") or {}).values():
            if event is not None:
                damage_posts[self.db_path, event] = self
        return d

    def public_message(self, interaction):
        if not hasattr(self, "original_id"):
            return self.message
        original = getattr(self, "original_post", None)
        partial = getattr(getattr(interaction, "channel", None), "get_partial_message", None)
        if original is None and partial and self.original_id:
            return partial(int(self.original_id))
        return original

    async def refresh_distribution(self, interaction, message=None):
        """A recovered Keeper view is private. Preserve the public Tick and shooter controls."""
        original = self.public_message(interaction)
        if not hasattr(self, "original_id"):
            await self.redraw(message or original, interaction.followup.send, interaction=interaction)
            return
        if original is None:
            return
        async with delivery.edit_lock(self.db_path, interaction.channel_id, original.id):
            with get_conn(self.db_path) as conn:
                ammo = earlier_ammo(conn, f"damage:{self.damage_id}")
                damage = self._display_damage(C.damage_by_id(conn, self.damage_id), conn)
            body = damage_text(damage, self.lang, luck=False, db_path=self.db_path, reverted=self.reverted.values())
            try:
                parts = split_message("\n".join(filter(None, (ammo, body))))
                if parts:
                    await original.edit(content=parts[-1])
                    delivery.shown(interaction)
            except Exception:
                log.exception("Could not update recovered damage post %s", self.damage_id)
                await replies.delivery_problem(interaction, damage.roll_id, path=self.db_path,
                                               partial=delivery.seen(interaction))

    async def redraw(self, message, send=None, interaction=None, *, history=False, check=None) -> bool:
        if message is None:
            return False
        async with delivery.edit_lock(self.db_path, self.post_channel_id, getattr(message, "id", None)):
            if self.is_finished():
                if history:
                    return False
                from apps.discord_bot.play.combat.combat_luck_views import redraw_locked
                await redraw_locked(self, message, send, interaction)
                return True
            return await self._redraw(message, send, history=history, interaction=interaction, check=check)

    async def _redraw(self, message, send=None, *, history=False, interaction=None, check=None) -> bool:
        """The post drawn again (armour typed, damage applied, a button gone) through redraw_post: every line kept,
        the parts past the messages it has sent as further messages with ``send`` (the buttons on the last)."""
        if message is None:
            return False
        d = self._damage()
        if d is None:
            return False
        if self.tough is not None and not history:  # a History edit only updates the text
            self.tough.place(self)
        try:
            changes = None if history else announcer.Receipt(fields={"luck", "tick"}, message=message)
            with get_conn(self.db_path) as conn:
                ammo = earlier_ammo(conn, f"damage:{d.id}")
                d = self._display_damage(d, conn)
            if self.tough is not None:
                self.tough.show_target(d)
            body = damage_text(d, self.lang, db_path=self.db_path, luck=luck_on(self),
                               reverted=self.reverted.values())
            if history:
                # A private Console interaction must never move the post to a different channel.
                send = getattr(getattr(message, "channel", None), "send", None)
            text = "\n".join(filter(None, (ammo, body)))
            self.message, self.earlier_messages = await redraw_post(
                message, self.earlier_messages, changes.with_text(text) if changes else text,
                self if self.children else None, send,
                self.lang, interaction, check=check)
            if changes:
                changes.claim()
        except announcer.DestinationChanged:
            return False
        except Exception:
            log.exception("Could not redraw damage post %s", self.damage_id)
            if interaction is not None:
                await replies.delivery_problem(interaction, d.roll_id, path=self.db_path,
                                               partial=delivery.seen(interaction))
            return False
        return True


async def redraw_post(message, earlier: Sequence, text: str, view, send, lang: str, interaction=None, *, check=None):
    """The one redraw of a post that may be in several messages (``earlier``: the ones before ``message``, which holds
    the buttons; None: one that cannot be edited). The text is split at line ends (split_message: nothing cut) and
    laid over the messages in order; parts past them go out with ``send`` (text, **kw) as further messages, the
    buttons moving to the last; a shorter text leaves its spare first messages saying the post goes on below.
    Returns (the message holding the buttons now, the messages before it)."""
    held = [*earlier, message]
    parts = split_message(text)
    if not parts:
        return message, list(earlier)
    if len(parts) < len(held):
        parts = [render("cb_part_moved", lang)] * (len(held) - len(parts)) + parts
    for m, part in zip(held[:-1], parts):
        if m is not None:
            async with delivery.edit_lock(None, None, getattr(m, "id", None)):
                if check:
                    check(m)
                await m.edit(content=part)
                if interaction is not None:
                    delivery.shown(interaction)
    rest = parts[len(held):]
    if check:
        check(message)
    await message.edit(content=parts[len(held) - 1], view=None if rest else view)
    if interaction is not None:
        delivery.shown(interaction)
    if not rest:
        return message, list(earlier)
    out_earlier = [*earlier, message]
    last = message
    none = discord.AllowedMentions.none()
    for n, part in enumerate(rest):
        if check:
            check(message)
        if n < len(rest) - 1:
            out_earlier.append(replies.editable(await send(part, allowed_mentions=none)))
            continue
        sent = await send(part, allowed_mentions=none, **({"view": view} if view is not None else {}))
        hold(view, sent)
        last = replies.editable(sent)
    return last, out_earlier


def _name_of(db_path: str, investigator_id: int) -> str:
    inv = None
    with get_conn(db_path) as conn:
        inv = _investigator(conn, investigator_id)
    return inv.name if inv is not None else f"#{investigator_id}"


class ArmourModal(QuestionModal):
    """The armour points a Keeper types for the damage post (0-99; blank: none)."""

    def __init__(self, parent: DamageView, lang: str, current: Optional[int], message=None):
        super().__init__(title=label("cb_armour_title", lang, 45))
        self.parent, self.lang, self.message = parent, lang, message
        self.points = self.add_text(label("cb_armour_field", lang, 45), max_length=2,
                                    placeholder=label("cb_armour_ph", lang, 100),
                                    description=label("hint_damage_armour", lang, 100),
                                    default=None if current is None else str(current))
        d = parent._damage()
        if d:
            damage_question(self, parent, d, "armour", data=armour_snapshot(d))

    def validate(self, conn, q):
        d = C.damage_by_id(conn, q["damage_id"])
        if not d or armour_snapshot(d) != q["snapshot"]["data"]:
            raise InvalidState(Msg("con1c_armour"))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        d = self.parent._damage()
        closed = None if d is None else ended_refusal(self.parent.db_path, interaction, d.campaign_id)
        if closed is not None:
            await replies.private(interaction, closed)
            return
        if d is None or not audience.is_gm(self.parent.db_path, d.campaign_id, interaction.user.id):
            await replies.refuse(interaction, "gm_only", self.parent.db_path)
            return
        if d.applied_to is not None:
            await replies.reply_error(interaction, InvalidState(Msg("cb_armour_after_apply")), self.parent.db_path)
            return
        try:
            n = C.clean_armour(self.points.value)
        except ValueError:
            await replies.reply_error(interaction, InvalidState(Msg("cb_armour_bad", text=str(self.points.value)[:20])), self.parent.db_path)
            return
        try:
            with self.answering(interaction, n, validate=self.validate) as conn:
                C.set_armour(conn, d.id, n, interaction.user.id)
        except CharacterError as exc:
            await replies.reply_error(interaction, exc, self.parent.db_path)
            return
        await replies.private(interaction, render("cb_armour_set", self.lang, armour="—" if n is None else n))
        await self.parent.refresh_distribution(interaction, self.message)


def applied_post(db_path: str, a: Applied, lang: str, key: str):
    """(text, view) of the applied damage: one block per hit with the writer's own result lines and the states it
    set, and the buttons of the states held after the last hit only (a Dying a later Dead replaced brings none; a
    big hit's Roll CON only while nobody has fallen and no later hit has come since). With several hits, a hit's own
    line pointing to a button below is left out and the buttons on the post are said once, at the end."""
    from apps.discord_bot.play.wounds.wound_followups import con_view, dying_view
    written = [r for r in a.rows if r[4] is not None]
    states = [c for r in written for c in r[4].states]
    with get_conn(db_path) as conn:
        final = held(conn, a.campaign_id, a.investigator_id)
    kept = tuple(c for c in states if c.added and c.key in final and (DEAD not in final or c.key == DEAD))
    dying = dying_view(db_path, kept, lang, key) if kept else None
    if dying is not None and type(dying).__name__ == "MajorConView":
        from apps.discord_bot.play.wounds.wound_views import hit_gone
        if hit_gone(db_path, a.campaign_id, a.investigator_id, dying.hit_event, final) is not None:
            dying = None                                                 # a later hit came after the Major Wound
    con = None
    if not ({DYING, DEAD, UNCONSCIOUS_ZERO, UNCONSCIOUS_CON} & set(final)) and type(dying).__name__ != "MajorConView":
        for n, total, after, amount, res in reversed(written):
            if res.hp_event_id is not None:
                con = con_view(db_path, a.campaign_id, a.investigator_id, res.hp_event_id, lang, f"{key}:{n}")
                if con is not None:
                    break
    try:
        view = join_views(dying, con)
    except ValueError:
        view = dying or con
    tail = _button_kind(dying)
    return "\n".join(per_lang(lang, lambda l: _applied_lines(a, l, kept, tail, final))), view


def _button_kind(dying) -> Optional[str]:
    """Which wound button the applied post carries, for its closing line (None: none that a hit's line names)."""
    name = type(dying).__name__ if dying is not None else ""
    if name == "MajorConView":
        return "major"
    if name == "StabilisedView":
        return "stabilised"
    if name == "StdDyingView" or (name == "DyingView" and getattr(dying, "con_button", None) is not None):
        return "dying"
    return None


def _below_hints(changes, lang: str) -> dict:
    """The lines a hit's result says that point to a button below (a line: its stand-in, or None to leave it out)."""
    out: dict = {}
    for c in changes or ():
        if not (c.added or c.restored):
            continue
        std = getattr(c, "std", False)
        if c.key == DYING:
            out[render("s3_dying_hint" if std else "s1_dying_hint", lang, name=c.name)] = None
        elif c.key == STABILISED:
            out[render("s3_stabilised_hint", lang, name=c.name)] = None
        elif c.key == MAJOR_WOUND and std:
            half = getattr(c, "half", None)
            line = render("s3_major", lang, name=c.name, half=half)
            out[line] = render("cb_major_line", lang, name=c.name, half=half)
    return out


def _applied_lines(a: "Applied", lang: str, kept=(), tail: Optional[str] = None, final=None) -> List[str]:
    d = a.damage
    many = len(a.rows) > 1
    head = render("cb_applied_head" if many else "cb_applied_head_one", lang,
                  weapon=damage_weapon(d, lang), name=a.name, hits=len(a.rows))
    lines = [head]
    protection = format_hit(lang, source="attack", name=a.name, armour=d.armour, own=a.own)
    if protection.armour:
        lines.append(protection.armour)
    if a.soak is not None and a.soak.get("left_out") is not None:
        lines.append(render("cs_c_soak_left_out", lang, name=a.name, cost=a.soak["cost"],
                            why=localize(a.soak["left_out"], lang)))
    elif a.soak is not None:                              # Tough Guy, paid and taken off here
        lines.append(render("sw_c_soak_taken", lang, name=a.name, cost=a.soak["cost"], taken=a.soak.get("taken", 0),
                            most=a.soak["allowance"]))
    for n, total, after, amount, res in a.rows:
        if res and res.zero_hit and (res.receipt.ignored or res.ruleset != PULP and not res.states):
            lines.append(render("fx18w_ignore", lang, n=amount))
            continue
        prefix = render("cb_applied_hit", lang, n=n, total=total, amount=amount) if many else \
            render("cb_applied_one", lang, total=total, amount=amount)
        if res is None:
            lines.append(prefix + " " + render("cb_applied_nothing", lang))
            continue
        lines.append(prefix)
        text = result_text(res, lang, insanity_line=False, final=final)
        if many:                                                  # the buttons are said once, below
            hints = _below_hints(res.states, lang)
            text = "\n".join(hints[x] if x in hints else x for x in text.split("\n") if hints.get(x, x) is not None)
        if text:
            lines.append(text)
    if many:
        lines.append(_tail_line(tail, kept, a.name, lang))
    return lines


def _tail_line(tail: Optional[str], kept, name: str, lang: str) -> str:
    """The applied post's closing line with several hits: the buttons it carries, for the states held after the last
    hit."""
    std = any(getattr(c, "std", False) for c in kept)
    if tail == "dying":
        return render("s3_dying_hint" if std else "s1_dying_hint", lang, name=name)
    if tail == "stabilised":
        return render("s3_stabilised_hint", lang, name=name)
    if tail == "major":
        return render("cb_major_con_below", lang, name=name)
    return render("cb_applied_end", lang)


__all__ = ["DamageView", "applied_post", "redraw_post", "ArmourModal", "DAMAGE_WINDOW",
           "damage_message_id", "damage_posts", "damage_question", "luck_on", "show_revert"]
