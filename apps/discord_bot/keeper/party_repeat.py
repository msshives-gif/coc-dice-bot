"""Keep a receipt for each publishing button on a Keeper's party readout."""
from __future__ import annotations

from contextlib import contextmanager

from apps.discord_bot.keeper.party_prompts import _how
from apps.discord_bot.posts.panels import ConfirmView
from cocbot.campaigns import questions
from engine.discord import replies
from engine.errors import CharacterError, InvalidState
from engine.storage import questions as records
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.text import refusals
from engine.text.i18n import Msg, render


# Only the gap while awaiting Discord. A receipt can also represent an
# uncertain send for which Discord did not supply a message address.
_sending = set()


def previous(ctx, prompt, control):
    with get_conn(ctx.db_path) as tx:
        row = tx.execute(
            "SELECT question_id FROM questions WHERE kind='party.sent' AND status='answered' "
            "AND json_extract(snapshot,'$.data.prompt')=? AND json_extract(snapshot,'$.data.control')=? "
            "ORDER BY question_id DESC LIMIT 1", (str(prompt), control)).fetchone()
        if row:
            q = questions.get(tx, row[0])
            if not questions.allowed(tx, q, ctx.owner_id, ctx.channel_id):
                raise InvalidState(Msg("screen_party"))
            return q


def _terms(panel, control, rows, group):
    # Keep both the proposed recipients and the pool for a picked group roll.
    selected = panel._chosen(panel.ro) if control == "picked" or group == "picked" else rows
    if group is True:
        selected = panel.ro.rows
    people = sorted([r.investigator_id, r.user_id, r.name, r in rows, list(r.down)] for r in selected)
    return dict(prompt=str(panel.prompt_id), control=control, guild=panel.ctx.guild_id,
                what=panel.ro.what, label=panel.ro.label, people=people, subset=group == "picked",
                difficulty=panel.difficulty, bp=panel.bp, loss=panel.loss, creature=panel.creature,
                award=None if group else panel.award)


def _describe(data, lang):
    button = {"picked": "b15r_btn_picked", "all": "b15r_btn_all",
              "group": "fx15p_btn_group_picked" if data["subset"] else "b15r_btn_group"}
    subject = data["label"] + _how(lang, data["difficulty"], data["bp"])
    if data["award"]:
        subject += " 🎁 " + data["award"]
    if data["loss"]:
        subject += " · " + render("b15r_prompt_loss", lang, loss=data["loss"])
        if data["creature"]:
            subject += " · " + data["creature"]
    names = ", ".join(name for _, _, name, target, _ in data["people"] if target)
    if data["control"] == "group":
        group = ", ".join(p[2] for p in data["people"])
        names = render("party_group_members", lang, group=group, roller=names)
    return f"{render(button[data['control']], lang)} · {subject} · {names}"


def describe_sent(ctx, prior):
    sent = prior["snapshot"]["data"]
    if not sent["post"]:
        return render("party_unverified", ctx.lang, sent=_describe(sent, ctx.lang))
    link = f"https://discord.com/channels/{ctx.guild_id}/{ctx.channel_id}/{sent['post']}"
    return render("party_repeat", ctx.lang, link=link, sent=_describe(sent, ctx.lang))


def ask_again(panel, prior, data):
    from apps.discord_bot.keeper.party_status import unanswered

    ctx = panel.ctx
    sent = prior["snapshot"]["data"]
    text = describe_sent(ctx, prior)
    text += "\n" + render("party_repeat_next", ctx.lang, proposed=_describe(data, ctx.lang))
    targets = {p[1] for p in data["people"] if p[3]}
    if sent["post"] and targets & unanswered(ctx, sent["post"]):
        text += "\n" + render("party_overlap", ctx.lang)
    down = [name for _, _, name, target, marks in data["people"] if target and marks]
    if down:
        text += "\n" + render("b15r_confirm_down", ctx.lang, people=", ".join(down))
    return text, confirmation(panel, prior, data, text)


def settled(q, lang):
    if q["answer"] == "cancel":
        return render("party_repeat_cancel", lang)
    if q["answer"] == "sent":
        return render("party_repeat_sent", lang)
    if q["answer"] == "not_sent":
        return render("party_not_sent", lang)
    return render("screen_party", lang)


def expired(conn, q, user, channel, lang):
    if why := questions.refusal(conn, q, user, channel):
        return refusals.text(why, lang, questions.rule_of(q), private=True)
    if q["status"] == "open":
        with one_tx(conn) as tx:
            questions.finish(tx, q["question_id"], "withdrawn", user, "expired")
    return settled(q, lang)


class RepeatView(ConfirmView):
    async def interaction_check(self, it):
        if not await super().interaction_check(it):
            return False
        with get_conn(self.ctx.db_path) as tx:
            q = questions.get(tx, self.question_id)
            if not q:
                notice = render("screen_party", self.ctx.lang)
            elif why := questions.refusal(tx, q, it.user.id, it.channel_id):
                notice = refusals.text(why, self.ctx.lang, questions.rule_of(q), private=True)
            elif q["status"] != "open":
                notice = settled(q, self.ctx.lang)
            elif self.sending:
                notice = render("party_sending", self.ctx.lang)
            else:
                return True
        await replies.private(it, notice)
        return False


def confirmation(source, prior, data, text):
    ctx, ro = source.ctx, source.ro

    async def send(it):
        from apps.discord_bot.keeper.party_views import ReadoutView

        # Only a live question can send. Freeze its selection, then use the
        # normal readout handlers to reread the role, subject and current seats.
        # A forwarded callback can also run without Discord dispatching its view.
        if not await view.interaction_check(it):
            return
        view.sending = True
        try:
            if source.is_finished():
                await it.response.edit_message(content=render("screen_party", ctx.lang), view=None)
                return
            panel = ReadoutView(it.client, ctx, ro, int(data["prompt"]))
            if data["control"] == "picked" or data["subset"]:
                panel.picked = [p[0] for p in data["people"]]
            panel.difficulty, panel.bp = data["difficulty"], data["bp"]
            panel.loss, panel.creature, panel.award = data["loss"], data["creature"], data["award"]
            action = {"picked": panel._prompt_picked, "all": panel._prompt_all, "group": panel._group}
            await action[data["control"]](it, approval=(view.question_id, prior["question_id"], data))
        except CharacterError as exc:
            await replies.reply_error(it, exc, ctx.db_path)
        finally:
            # record() already settled an accepted or uncertain send. Only
            # an open choice (a refusal or definite failure) can be withdrawn.
            with get_conn(ctx.db_path) as db, one_tx(db) as tx:
                records.finish(tx, view.question_id, "withdrawn", str(it.user.id), "not_sent")
            view.sending = False

    async def cancel(it):
        await it.response.edit_message(content=render("party_repeat_cancel", ctx.lang), view=None)

    view = RepeatView(ctx, send, cancel, confirm_key="party_send_again", commit=True)
    view.sending = False
    return view.ask(ctx.db_path, "party.repeat", "opener_keeper", user=ctx.owner_id,
                    campaign=ro.campaign_id, channel=ctx.channel_id, data=data, prompt=text)


def _key(panel, control):
    return str(panel.ctx.db_path), panel.prompt_id, control


async def prepare(panel, it, control, rows, group, approval):
    ctx = panel.ctx
    if _key(panel, control) in _sending:
        await replies.private(it, render("party_sending", ctx.lang))
        return None
    prior = previous(ctx, panel.prompt_id, control)
    data = _terms(panel, control, rows, group)
    if approval is not None:
        if not prior or (prior["question_id"], data) != approval[1:]:
            await it.response.edit_message(content=render("fx17w_prompt_changed", ctx.lang), view=None)
            return None
    elif prior:
        text, view = ask_again(panel, prior, data)
        await replies.private(it, text, view)
        return None
    return data


@contextmanager
def sending(panel, control):
    key = _key(panel, control)
    _sending.add(key)
    try:
        yield
    finally:
        _sending.discard(key)


def record(panel, data, post, approval, *, uncertain=False):
    ctx = panel.ctx
    data["post"] = str(post) if post else None
    outcome = "uncertain" if uncertain else "sent"
    with get_conn(ctx.db_path) as db, one_tx(db) as tx:
        receipt = questions.ask(tx, "party.sent", dict(data=data), "opener_keeper",
                                user=ctx.owner_id, campaign=panel.ro.campaign_id, channel=ctx.channel_id)
        questions.finish(tx, receipt, "answered", ctx.owner_id, outcome)
        if approval:
            records.finish(tx, approval[0], "withdrawn" if uncertain else "answered", str(ctx.owner_id), outcome)
