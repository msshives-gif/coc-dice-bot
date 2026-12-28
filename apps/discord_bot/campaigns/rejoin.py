"""One public warning on a return, with a Keeper's control for each wound prompt that can be asked again."""
import logging
from dataclasses import replace

import discord

from apps.discord_bot.posts.panels import Ctx, PANEL_TIMEOUT
from apps.discord_bot.posts.questions import Decision, QuestionView
from cocbot.campaigns import questions, rejoin, wounds
from cocbot.campaigns.service import CampaignService
from cocbot.rulesets import PULP
from engine.table import shown_ids
from engine.discord import announcer, replies
from engine.discord.post_views import announce, drop_buttons
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.text.i18n import Msg, label, localize, render

log = logging.getLogger(__name__)


async def announce_join(it, ctx, cid, post, offers, *, notify=()):
    if not offers:
        return await announce(it, ctx.db_path, cid, post, ctx.lang, notify=notify)
    heading, offers = offers[0], offers[1:]
    asks = [o for o in offers if not isinstance(o, str)]
    notes = [o for o in offers if isinstance(o, str)]
    # Discord allows 25 buttons per message: each further post repeats the heading.
    groups = [asks[i:i + 25] for i in range(0, len(asks), 25)] or [[]]
    groups[-1] = groups[-1] + notes
    for index, group in enumerate(groups):
        view = ApplyView(ctx.db_path, ctx.lang, group)
        lines = [post] if not index else []
        lines.append(localize(heading, ctx.lang))
        for row in group:
            if isinstance(row, str):
                lines.append("• " + localize(row, ctx.lang))
            else:
                data = row["snapshot"]["data"]
                lines.append("• " + render("rejoin_" + data["action"], ctx.lang) + _number(data, ctx.lang, view.shown))
        if view.children:
            lines.append(render("rejoin_buttons" if len(view.children) > 1 else "rejoin_button", ctx.lang))
        await announce(it, ctx.db_path, cid, "\n".join(lines), ctx.lang, view if view.children else None,
                       notify=notify if not index else ())


def _number(data, lang, shown):
    if not data.get("number"):
        return ""
    if data["action"] == "fatal":
        return render("rejoin_roll", lang, number=shown[data["number"]])
    return render("rejoin_post", lang, number=data["number"])


class ApplyView(QuestionView):
    def __init__(self, path, lang, offers):
        super().__init__(timeout=PANEL_TIMEOUT)
        fatal = [q["snapshot"]["data"].get("number") for q in offers
                 if not isinstance(q, str) and q["snapshot"]["data"]["action"] == "fatal"]
        with get_conn(path) as tx:
            self.shown = shown_ids.shown_many(tx, fatal)
        for q in offers:
            if isinstance(q, str):
                continue
            data = q["snapshot"]["data"]
            title = label("rejoin_apply_" + data["action"], lang, 70)
            number = self.shown.get(data.get("number")) if data["action"] == "fatal" else data.get("number")
            button = discord.ui.Button(label=title + (f" #{number}" if number else ""),
                                       style=discord.ButtonStyle.primary)
            button.disabled = q["status"] != "open"
            decision = Decision(button).ask(path, "rejoin", "keeper", existing=q)
            button.callback = self._press(path, lang, q, decision)
            self.add_item(button)

    async def on_timeout(self):
        await drop_buttons(self)

    def _press(self, path, lang, q, decision):
        async def press(it):
            try:
                with decision.answering(it, "apply") as tx:
                    svc = CampaignService(tx)
                    cid, iid = q["campaign_id"], q["investigator_id"]
                    entry = svc.entry(it.user.id, cid, iid)
                    ctx = Ctx(path, int(entry.investigator.owner_user_id), it.guild_id, lang, it.channel_id)
                    text, view = reoffer(svc, ctx, it.user.id, entry, q)
            except CharacterError as exc:
                await replies.reply_error(it, exc, path)
                return
            await announcer.post(it, text, view)
            await self._spent(it, path, lang, q, decision)
        return press

    async def _spent(self, it, path, lang, q, decision):
        """Show the control as used on the join post. After a restart the press came through a private copy:
        redraw the public post's controls from their questions (original_post, set by the dead-button reply)."""
        try:
            if hasattr(self, "original_id"):
                post = getattr(self, "original_post", None)
                if post is None:
                    return
                with get_conn(path) as conn:
                    rows = [questions.get(conn, key) for key, in conn.execute(
                        "SELECT question_id FROM questions WHERE kind='rejoin' AND message_id=? ORDER BY question_id",
                        (str(self.original_id),))]
                await post.edit(view=ApplyView(path, lang, rows))
            elif getattr(it, "message", None) is not None:
                for item in self.children:
                    if getattr(item, "question", None) is decision:
                        item.disabled = True
                await it.message.edit(view=self)
        except discord.HTTPException:
            log.warning("Could not show a used rejoin control as used")


def reoffer(svc, ctx, actor, entry, q):
    """The prompt as play asks it, with the line that says what to roll and whose press it is."""
    # Play owns these prompts and the writers their buttons call.
    from apps.discord_bot.play.wounds import fatal_first_aid, rest_recovery_views, wake_views, wound_followups, wound_views
    db, path, lang = svc.conn, ctx.db_path, ctx.lang
    cid, iid = q["campaign_id"], q["investigator_id"]
    inv = entry.investigator
    name, condition = inv.name, q["condition_id"]
    data = q["snapshot"]["data"]
    action, source = data["action"], data["source"]
    prior = questions.get(db, data["question"])
    if why := rejoin.refusal(svc, cid, inv, action, prior, condition, source):
        raise InvalidState(why)
    pulp = svc.channel_rules(cid)[1].ruleset == PULP
    key = f"rejoin:{q['question_id']}"
    if action == "hourly":
        view, hint = wound_views.StabilisedView(ctx, cid, iid, name, key), render("s3_stabilised_hint", lang, name=name)
    elif action in ("dying", "avoid"):
        view = (wound_followups.DyingView(ctx, cid, iid, name, key, dead=action == "avoid") if pulp
                else wound_views.StdDyingView(ctx, cid, iid, name, key))
        code = "s1_dead_hint" if action == "avoid" else "s1_dying_hint" if pulp else "s3_dying_hint"
        hint = render(code, lang, name=name)
    elif action == "major":
        view, hint = wound_views.MajorConView(ctx, cid, iid, name, None), render("rejoin_hint_major", lang, name=name)
    elif action == "conscious":
        saved = prior["snapshot"]["data"] or {}
        view = wound_followups.ConsciousView(ctx, saved["key"], cid, iid, name)
        hint = render("rejoin_hint_conscious", lang, name=name)
    elif action == "week":
        patient = wounds.Wounded(iid, name, inv.owner_user_id, inv.hp, inv.derived().hp_max)
        view = rest_recovery_views.RecoveryView(path, lang, cid, source, [patient])
        hint = render("rejoin_hint_week", lang, name=name)
    elif action == "wake":
        view, hint = wake_views.wake_view(path, cid, iid, name, lang), render("b16s_heal_unconscious", lang, name=name)
    elif action == "fatal":
        view = fatal_first_aid.reopened_choice(replace(ctx, owner_id=actor), prior["roll_id"], iid)
        hint = render("fx17w_reopened", lang, id=shown_ids.shown(svc.conn, prior["roll_id"]), name=name)
    else:
        raise InvalidState(Msg("rejoin_changed"))
    if not view or not view.children:
        raise InvalidState(Msg("rejoin_changed"))
    return "\n".join([render("rejoin_asked", lang, name=name), hint]), view
