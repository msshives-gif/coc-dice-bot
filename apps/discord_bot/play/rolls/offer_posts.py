"""The check card hosts the roller's offers and presents the changes their writers committed."""
from functools import partial
import logging

from engine.discord import action_groups, sheet_receipts, delivery, replies
from engine.discord.post_views import hold
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.table import audience, results
from engine.table.journal import JournalError
from engine.table.records import Viewer
from engine.text import limits, refusals
from engine.text.i18n import Msg, label, render

from cocbot.campaigns import standing
from cocbot.rolls import improvement, offers, push
from cocbot.rolls.service import RollService
from apps.discord_bot.play.rolls.improvement_views import _unheld_lines
from apps.discord_bot.play.rolls.roll_actions import current_card

log = logging.getLogger(__name__)


def choices(tx, roll, *, detail=False):
    return action_groups.choices(tx, roll.id, Viewer(str(roll.user_id), roll.investigator_id),
                                 "private" if detail or roll.private else "channel", roll.channel_id)


def attach(parent, roll, offer):
    item = action_groups.button(parent, offer, group=parent.offers,
                                private=roll.private or getattr(parent, "recovery", False))
    if offer.key == "tick":
        with get_conn(parent.db_path) as tx:
            item.label = label(offer.label.code, parent.lang, limits.BUTTON_LABEL,
                               skill=offers.names(tx, roll, parent.lang, offer.subjects), fit_field="skill")
    return item


def host(tx, path, it, shown, parent, lang):
    from apps.discord_bot.play.rolls.roll_views import RollActionsView
    roll = RollService(tx)._get(shown.about.id)
    if not roll or shown.key not in ("push", "tick", "luck", *offers.PRICES):
        raise ValueError("Unknown check offer")
    if parent is None:
        parent = RollActionsView(path, roll, it.user.display_name, lang, luck=False)
        parent.recovery = True
    if shown.key in offers.PRICES and not hasattr(parent, "question_id"):
        raise ValueError("A price belongs to its private question")
    return CheckPost(parent, shown, roll, lang)


class CheckPost:
    def __init__(self, parent, shown, roll, lang):
        self.parent, self.shown, self.roll = parent, shown, roll
        self.path, self.lang = parent.db_path, lang

    async def admit(self, it, subject, form):
        with get_conn(self.path) as tx:
            if results.previous_holder(tx, self.roll.id, it.user.id):
                await replies.private(it, render("give_no_longer", self.lang))
                return False
        public = not (subject.private or form or replies.on_private_control(it))
        about = audience.About(subject.channel, actor=subject.actor, private=not public,
                               name=self.roll.investigator_name if public and self.shown.key != "push" else None)
        return await replies.admit(it, audience.ACTOR, about, self.path, channel=True,
                                   words="push_actor" if self.shown.key == "push" else None)

    async def reopen(self, it, form):
        self.parent.display_name = self.roll.investigator_name or "?"
        reopen = action_groups.ReopenForm(form, render("con1c_form", self.lang), form.opener)
        await replies.private(it, render("b16b_dead_form", self.lang), view=reopen)

    async def open_menu(self, it, children):
        from apps.discord_bot.play.rolls.luck_offers import open_menu
        await open_menu(self, it, children)

    async def refused(self, it, result):
        if self.shown.key == "luck" or self.shown.key in offers.PRICES:
            from apps.discord_bot.play.rolls.luck_offers import refused
            return await refused(self, it, result)
        if self.roll.pushed_by:
            from apps.discord_bot.play.rolls import push_delivery
            await push_delivery.resume(self.path, it, self.roll.id, original=self.shown.key == "push")
        with get_conn(self.path) as tx:
            svc = RollService(tx)
            roll = svc.get(it.user.id, self.roll.id)
            why = standing.refusal(tx, standing.roll_campaign(roll), roll.investigator_id)
            if not why and self.shown.key == "push":
                why = push.refusal(svc, roll)
            if not why and self.shown.key == "tick":
                if roll.luck_spent:
                    why = Msg("b16p1_tick_luck")
                elif improvement.expired(roll):
                    why = improvement.expired_message(tx, roll)
                elif improvement.before_phase(tx, roll):
                    why = Msg("b16p1_tick_before_phase")
                else:
                    keys = improvement.tick_keys(tx, roll, dict(improvement.missing_names(tx, roll)))
                    if not keys:
                        why = Msg("b3_tick_not_earned")
                    elif all(improvement.is_ticked(tx, roll.investigator_id, k) for k in keys):
                        text = render("b3_tick_already", self.lang, skill=offers.names(tx, roll, self.lang, keys))
                        lines = _unheld_lines(self.path, roll.id, self.lang)
                        return await replies.private(it, "\n".join([text, *(f"⚠️ {x}" for x in lines)]))
        if why:
            return await self.error(it, InvalidState(why))
        if result.status == "replayed":
            return await replies.refuse(it, "used", self.path)
        await replies.private(it, render(refusals.runner_key(result.why, roll=True), self.lang))

    async def error(self, it, error):
        if self.shown.key == "tick":
            lines = _unheld_lines(self.path, self.roll.id, self.lang)
            if lines:
                reasons = [f"⚠️ {x}" for x in lines]
                if getattr(error.args[0], "code", None) != "b3_tick_not_earned":
                    reasons.insert(0, replies.error_text(error, self.lang, self.path))
                return await replies.private(it, "\n".join(reasons))
        return await replies.reply_error(it, error, self.path)

    async def answer(self, it, submit, line, source):
        from apps.discord_bot.play.rolls.psychic_costs import with_cost
        if self.shown.key in offers.PRICES:
            from apps.discord_bot.play.rolls.luck_offers import answer
            return await answer(self, it, submit)
        self.line = line
        self.origin = it
        self.source = getattr(it, "message", None) or source
        if line is not None and self.source is not None and getattr(self.source, "embeds", None) == []:
            # A private Reopen button belongs to the expired prompt, not the original post.
            self.source = None
            if getattr(self.parent, "recovery", False):
                self.parent.display_name = self.roll.investigator_name or "?"

        try:
            prior = getattr(self.parent, "prior", None)
            if self.shown.key == "tick":
                if prior:
                    with prior.answering(it, "tick") as tx:
                        outcome = submit(inside=tx)
                        if outcome.status != "done":
                            raise InvalidState(Msg("nb_used"))
                else:
                    outcome = submit()
                if outcome.status != "done":
                    return await self.refused(it, outcome)
                await self.post(it, outcome, "")
                await self.unheld()
                if self.roll.pushed_by or self.roll.parent_roll_id:
                    from apps.discord_bot.play.rolls import push_delivery
                    await push_delivery.resume(self.path, it, self.roll.id)
                return

            def write(tx, reduce):
                typed = offers.RollAnswer(options={"resist": getattr(reduce, "resistance", None)}, line=line,
                                          lang=self.parent.lang, caller=self.lang, guild=it.guild_id, reduce=reduce)
                from apps.discord_bot.play.rolls import push_delivery
                try:
                    result = submit(typed, inside=tx)
                except JournalError as error:
                    log.exception("Rolled back invalid check answer")
                    raise InvalidState(Msg("roll_rolled_back")) from error
                if result.status != "done":
                    roll = RollService(tx)._get(self.roll.id)
                    why = (standing.refusal(tx, standing.roll_campaign(roll), roll.investigator_id)
                           or push.refusal(RollService(tx), roll))
                    raise InvalidState(why or Msg(refusals.runner_key(result.why, roll=True)))
                push_delivery.save(tx, self, result, reduce)
                return result

            await with_cost(self.path, it, self.lang, self.roll.id, write, self.post, retry=True,
                            line=line, offer=self.shown.encode(), question=prior, answer="push",
                            private_origin=getattr(getattr(self.source, "flags", None), "ephemeral", False))
        except CharacterError as error:
            await self.error(it, error)

    async def post(self, it, result, note):
        self.it = it
        stage = "send" if self.shown.key == "push" else "private" if self.roll.private else "update"
        return await action_groups.deliver(it, result, self.path, self.shown.about, self.followups, stage=stage)

    def followups(self, outcome):
        if self.shown.key == "tick":
            return (partial(self.tick, outcome.detail),)
        from apps.discord_bot.play.rolls import push_delivery
        self.parent.stop()
        return (partial(push_delivery.complete, self.path, outcome.tests[0], it=self.it, live=self),)

    async def tick(self, roll):
        p, it, message = self.parent, self.it, self.source
        await update_tick(p, it, message, roll)

    async def unheld(self):
        lines = _unheld_lines(self.path, self.roll.id, self.lang)
        if lines:
            await replies.private(self.it, "\n".join(f"⚠️ {x}" for x in lines))


async def update_tick(p, it, message, roll):
    async with delivery.card_edit(it, p.db_path, roll.channel_id) as edit:
        embed, view = current_card(p.db_path, roll.id, p.display_name, p.lang, p.extra_lines)
        changes = sheet_receipts.Receipt(message=message)
        if not roll.private:
            changes.attach(embed)
        await edit(content=getattr(message, "content", None) or None, embed=embed, view=view)
        if not roll.private:
            changes.claim()
        hold(view, message)
        p.stop()
