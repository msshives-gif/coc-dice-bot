"""Rebuild stored Discord questions and offer their controls again after a restart."""
from __future__ import annotations

from types import SimpleNamespace
from functools import partial

from apps.discord_bot.play.rolls.comparisons import RULINGS, stored_ruling
from apps.discord_bot.play.sanity.bout_gate import BoutQuestionView
from apps.discord_bot.play.sanity.sanity_loss_views import loss_notice
from apps.discord_bot.play.sanity.sanity_day_views import SanityButtons, SanityView, restore_sanity_news
from apps.discord_bot.play.sanity.table_views import table_bout
from apps.discord_bot.recovery.play_control_recovery import recover_reduction
from apps.discord_bot.recovery.roll_question_recovery import rebuild_roll
from apps.discord_bot.recovery.talent_recovery import recover_talent, spent_controls
from engine.discord.campaign_requests import restore_request
from engine.discord import announcer, confirm, delivery, replies, step_layout
from engine.table import audience
from apps.discord_bot.play.combat.soak_views import SoakView
from apps.discord_bot.play.wounds import wound_followups
from apps.discord_bot.play.wounds.wake_views import WakeView
from apps.discord_bot.posts.questions import QuestionView, Receipt, restoring_question
import discord
from engine.discord.post_views import JoinedView

from apps.discord_bot.creation.characteristic_methods import MethodPreview, closed_code
from apps.discord_bot.creation import package_decisions
from cocbot.campaigns import questions as store
from cocbot.rolls.check_run import CheckArgs
from engine.storage.connection import get_conn, using_connection
from engine.text import limits
from engine.text.i18n import age_seconds, localize, render
from cocbot.campaigns.concealed import concealed_campaign
from cocbot.combat_luck import on_a_post
from cocbot.rolls.service import RollService
from cocbot.combat_damage import damage_choices
from cocbot.rolls.opposed import answered
from cocbot.campaigns.standing import may_roll_damage
from cocbot import combat
from engine.errors import CharacterError
from engine.text import refusals
from cocbot.campaigns.roster import Condition
from cocbot.campaigns.service import CampaignService
from cocbot.db import repo_investigators as repo
from cocbot.campaigns.sanity_int import check_int
from cocbot.campaigns.belief import PendingBout, PendingLuck, Price
from cocbot.pulp.roll_actions import personal_heal_closed
from cocbot.pulp.service import PulpService
from cocbot.pulp.states import DYING, DEAD
from cocbot.combat_pick import Pick
from cocbot.campaigns.sanity_loss import can_enter, stored
from apps.discord_bot.posts.panels import Ctx
from cocbot.characters.models import STATUS_DRAFT
from cocbot.occupations.creation_steps import draft_direction


def recover(db_path, user, channel, lang, *, custom=None, roll=None):
    """Only the original channel and the question's current audience can see the offer."""
    sheet_hint = None
    with get_conn(db_path) as conn:
        if custom:
            parts = custom.split(":")
            if (len(parts) == 3 and parts[0] in ("san.reduce", "san.talent")
                    and all(p.isdecimal() and len(p) <= 18 for p in parts[1:])):
                if parts[0] == "san.reduce":
                    return recover_reduction(conn, db_path, user, channel, lang, int(parts[1]), int(parts[2]))
                return recover_talent(conn, db_path, user, channel, lang, int(parts[1]), int(parts[2]))
            if len(parts) != 3 or parts[0] != "question" or not parts[1].isdecimal() or len(parts[1]) > 18:
                return None, None
            keys = [int(parts[1])]
            linked = store.get(conn, keys[0])
            if linked and linked["kind"] == "party.repeat":
                from apps.discord_bot.keeper.party_repeat import expired
                return None, Receipt(expired(conn, linked, user, channel, lang))
            if linked and linked["kind"] == "rejoin" and linked["channel_id"] == str(channel):
                if why := store.refusal(conn, linked, user, channel):
                    return None, refusals.text(why, lang, store.rule_of(linked))
                if linked["status"] != "open":
                    code = {"rejoin": "rejoin_closed", "expired": "rejoin_expired"}.get(linked["answer"], "nb_used")
                    if linked["status"] == "stale" and code == "nb_used":
                        try:                    # refused before the restart: the same reason, read again
                            store.check_subject(conn, linked)
                        except CharacterError as exc:
                            return None, localize(exc.args[0], lang)
                    return None, render(code, lang)
            if (linked and linked["kind"] != "rejoin" and linked["status"] == "stale" and linked["answer"] == "rejoin"
                    and linked["channel_id"] == str(channel)):
                # A prompt the return closed: the same answer as a live press on it.
                if why := store.refusal(conn, linked, user, channel):
                    return None, refusals.text(why, lang, store.rule_of(linked))
                return None, render(store.closed_on_return(conn, linked), lang)
            if linked and linked["kind"] == "psychic.pay" and linked["status"] == "open":
                # Entering an amount answers the form. A failed redraw can leave the original Pay button.
                pending = conn.execute(
                    "SELECT question_id FROM questions WHERE roll_id=? AND kind='psychic' AND status='open' "
                    "AND user_id=? AND channel_id IS ? ORDER BY question_id DESC LIMIT 1",
                    (linked["roll_id"], linked["user_id"], linked["channel_id"])).fetchone()
                if pending:
                    keys = [pending[0]]
            if linked and linked["kind"].startswith("sheet."):
                if not store.allowed(conn, linked, user, channel):
                    return None, render("screen_gone", lang)
                iid = linked["investigator_id"]
                inv = repo.get(conn, iid) if iid else None
                if iid and inv is None:
                    return None, render("screen_sheet_deleted", lang)
                if inv and inv.is_archived:
                    return None, render("screen_restore", lang, id=iid)
                creation = ((linked["kind"] in ("sheet.step", "sheet.age", "sheet.package") or store.review_finish(linked))
                            and inv is not None
                            and inv.status == STATUS_DRAFT)
                sheet_hint = Receipt(render("screen_resume_creation", lang, id=iid, control=draft_direction(conn, inv))
                                     if creation else render("screen_resume_edit", lang, id=iid))
                if creation and linked["kind"] in ("sheet.step", "sheet.age"):
                    from cocbot.occupations.creation_steps import switch_notice
                    if switch_notice(inv, linked["snapshot"]["data"]["step"]):
                        from apps.discord_bot.recovery import step_questions
                        return step_questions.present(conn, db_path, linked, lang, sheet_hint)
                if linked["status"] != "open":
                    if store.package_question(linked):
                        return package_decisions.resume(conn, db_path, linked, lang, sheet_hint)
                    if store.cancelled_switch(linked) or store.cancelled_review(linked):
                        ended = confirm.settled(linked["status"], linked["answer"], lang)
                        return None, Receipt(ended + "\n" + sheet_hint)
                    if linked["kind"] == "sheet.method":
                        code = closed_code(linked)
                        notice = render(code, lang)
                        if code != "creation_proposal_changed":
                            notice = render("creation_press_no_save", lang) + "\n" + notice
                        return None, Receipt(notice + "\n" + sheet_hint)
                    if linked["kind"] in ("sheet.age", "sheet.undo_age") or store.cancelled_for_good(linked):
                        # How it was settled: saved, cancelled on another copy, or no longer available.
                        ended = confirm.settled(linked["status"], linked["answer"], lang)
                        return None, Receipt(ended + "\n" + sheet_hint)
                    return None, sheet_hint
                if linked["kind"] == "sheet.method" and inv and inv.rev != linked["snapshot"]["data"]["rev"]:
                    return None, render("screen_picks_expired", lang) + "\n" + sheet_hint
            if linked and linked["kind"] == "keeper.adjust" and linked["status"] == "answered":
                if not store.allowed(conn, linked, user, channel):
                    return None, None
                answer = linked["answer"] or ""
                if answer.startswith("next:"):
                    keys = [int(answer[5:])]
            if (linked and linked["kind"] == "keeper.change" and not linked["snapshot"]["data"].get("seen")
                    and store.allowed(conn, linked, user, channel)):
                return None, render("fxcc_new_form", lang)
            if linked and linked["kind"] == "party":
                group = store.party_group(conn, linked)
                from engine.table import results
                if not results.active(conn, linked["campaign_id"]) or any(r["answer"] == "campaign.end" for r in group):
                    return None, render("fxcc_ended", lang)
                if any(r["channel_id"] is None for r in group):
                    return None, render("fxcc_party", lang)
                if any(r["channel_id"] != str(channel) or (r["status"] not in ("open", "answered")
                                                          and r["answer"] != "party.left") for r in group):
                    return None, render("screen_party_closed", lang)
                keys = [r["question_id"] for r in group if r["status"] == "open" and
                        store.allowed(conn, r, user, channel)][:1]
                if not keys:
                    from apps.discord_bot.keeper.party_status import saved_receipt
                    if line := saved_receipt(conn, group, user, channel, lang):
                        return None, Receipt(line)
                    return None, render("screen_party_closed", lang)
        else:
            keys = [r[0] for r in conn.execute("SELECT question_id FROM questions q WHERE roll_id=? AND "
                                               f"channel_id=? AND {store.OPEN_OR_APPLIED} ORDER BY question_id DESC",
                                               (roll, str(channel)))]
        found = []
        shown = set()
        for key in keys:
            q = store.get(conn, key)
            if not q or not store.allowed(conn, q, user, channel):
                continue
            if custom and q["kind"] == "talent":
                from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
                if q["answer"] == "expired" or (q["status"] == "open"
                        and age_seconds(q["asked_at"], RollService(conn).clock()) >= LUCK_WINDOW_SECONDS):
                    return None, render("tk_expired", lang, minutes=LUCK_WINDOW_SECONDS // 60)
            if custom and q["kind"] == "personal.heal":
                if closed := personal_heal_closed(conn, q["roll_id"], archived=q["answer"] == "archived"):
                    return None, render(closed, lang)
            if custom and q["kind"] in ("join", "console") and q["answer"] in ("archived", "deleted"):
                return None, render("join_" + q["answer"], lang)
            if custom and q["status"] in ("open", "stale") and store.request_already_approved(conn, q):
                return None, Receipt(render("un_request_approved", lang))
            if q["kind"] == "loss" or (q["kind"] == "bout" and "loss" in (q["snapshot"]["data"] or {})):
                if not can_enter(conn, user, q["roll_id"], decision=key):
                    if custom:
                        notice = loss_notice(conn, db_path, user, q["roll_id"], lang)
                        if notice:
                            return None, notice
                    continue
            # History can undo an application after the original post closed.
            # The offer checks the standing claims before showing Apply.
            if q["status"] != "open" and not (q["kind"] == "damage.post" and
                                               q["status"] == "answered" and q["answer"] == "applied"):
                continue
            # /rolls rebuilds the roller's choices from current eligibility. An old
            # button still reopens its own form or menu, without a second set here.
            if q["kind"] == "luck":
                if concealed_campaign(conn, q["roll_id"]) is not None:
                    continue
            if roll and q["kind"] == "luck":
                source = RollService(conn)._get(roll)
                if source and str(source.user_id) == str(user) and not on_a_post(conn, source):
                    continue
            if custom and (problem := store.changed_injury(conn, q)):
                return None, localize(problem, lang)
            if roll:
                import json
                # Copies of one offer may have reached different messages.
                terms = {k: v for k, v in q["snapshot"].items() if k != "delivery"}
                unique = (q["kind"], q["investigator_id"], q["damage_id"], q["event_id"], q["condition_id"],
                          q["bout_id"], json.dumps(terms, sort_keys=True))
                if unique in shown:
                    continue
                shown.add(unique)
            try:
                store.check_subject(conn, q)
                if q["kind"] in ("sheet.step", "sheet.age", "sheet.package", "sheet.undo_age") or store.review_finish(q):
                    from apps.discord_bot.recovery import step_questions
                    if q["kind"] == "sheet.undo_age":
                        return step_questions.age_change(conn, db_path, q, lang, sheet_hint)
                    return step_questions.present(conn, db_path, q, lang, sheet_hint)
                if q["kind"] in ("tick", "run.end", "run.verdict"):
                    from apps.discord_bot.play.rolls.comparisons import validate_question
                    validate_question(conn, q, writing=False)
                if q["kind"] in ("damage.post", "damage.armour"):
                    from apps.discord_bot.play.combat.damage_offers import recovered
                    view = recovered(conn, db_path, q, lang)
                elif q["kind"] in RULINGS:
                    view = stored_ruling(conn, db_path, q, lang)
                else:
                    token = restoring_question.set(q)
                    try:
                        view = rebuild(conn, db_path, dict(q, recipient=user), lang)
                        if view and q["kind"] in ("con.major", "con.wound"):
                            view.validate_press(conn, q)
                    finally:
                        restoring_question.reset(token)
            except CharacterError as exc:
                if custom and exc.args:
                    if q["kind"] in ("con.major", "con.wound") and getattr(exc.args[0], "code", None) == "con1c_event":
                        return None, render("tr3_con_gone", lang)
                    return None, localize(exc.args[0], lang)
                continue
            if custom and view is None and q["kind"].startswith("damage."):
                from apps.discord_bot.play.combat.apply_views import finished_damage
                return None, finished_damage(db_path, user, channel, lang, question=q)
            if sheet_hint and not view:
                return None, sheet_hint
            if view and view.children:
                if roll and q["kind"] == "damage.target":
                    # Several split hits can leave copies of the same participant picker.
                    if q["damage_id"] in shown:
                        continue
                    shown.add(q["damage_id"])
                if isinstance(view, discord.ui.Modal):
                    from engine.discord.action_groups import ReopenForm
                    view = ReopenForm(view, render("con1c_form", lang), user)
                    # The question may admit several Keepers. This private copy has just one recipient.
                    view.children[0].custom_id = f"question:{key}:reopen-{user}"
                    if q["kind"] in ("npc", "bonus"):
                        view.damage_buttons = view.children
                view.question_kind = q["kind"]
                prompt = view.prompt() if q["kind"] == "draft.pick" else q["snapshot"]["prompt"]
                if sheet_hint:
                    if q["kind"] == "sheet.ruleset":
                        return step_layout.pending(view, view.title, lang, hint=sheet_hint)
                    if q["kind"] == "sheet.method":
                        return view.recovered(sheet_hint)
                    prompt = (prompt or render("con1c_recovered", lang)) + "\n" + sheet_hint
                found.append((view, prompt))
        if roll:
            # An ordinary roll owns the decision now. Retain the position of the old
            # control among the other follow-ups, including unrolled damage.
            from apps.discord_bot.play.rolls.roll_views import RollActionsView
            source = RollService(conn)._get(roll)
            if (source and not source.opposed_of and source.user_id == str(user)
                    and str(source.channel_id) == str(channel) and concealed_campaign(conn, roll) is None):
                from apps.discord_bot.play.rolls.offer_posts import choices as quoted
                if offer := quoted(conn, source, detail=True).get("tick"):
                    tick = RollActionsView(db_path, source, source.investigator_name or "?", lang,
                                           luck=False, tick=offer, recovery=True)
                    if tick.tick_button:
                        tick.question_kind = "tick"
                        # Keep a later menu (patient selection, prices) ahead of the card.
                        # The power's cost button was on the card before the mark.
                        slot = next((i for i, (v, _) in enumerate(found)
                                     if getattr(v, "question_kind", None) in ("psychic", "psychic.pay")), len(found))
                        found.insert(slot, (tick, None))
        if roll and found and any(getattr(v, "question_kind", None) in ("fatal.pick", "fatal.rule", "therapy.month", "run.end", "tick")
                                  for v, _ in found):
            from apps.discord_bot.play.rolls.roll_views import roll_view
            r = RollService(conn)._get(roll)
            if r and not r.private and str(r.channel_id) == str(channel):
                root = roll_view(db_path, r, r.investigator_name, lang, recovery=True)
                if root:
                    found.append((root, None))
                elif not roll_is_damaged(conn, r, user):
                    from apps.discord_bot.play.rolls.roll_views import RollActionsView
                    choices = damage_choices(conn, r, False)
                    if choices:
                        found.append((RollActionsView(db_path, r, r.investigator_name, lang, luck=False,
                                                     damage=choices), None))
        if roll and found:
            from apps.discord_bot.play.combat.damage_views import opposed_damage
            from cocbot.combat import damage_rolled
            service = RollService(conn)
            current = service._get(roll)
            if (current and current.opposed_of and str(current.channel_id) == str(channel)
                    and may_roll_damage(conn, current, user) and not damage_rolled(conn, roll)):
                result = answered(service, current.opposed_of)
                if result and result.winner and result.winner.id == roll:
                    line, controls = opposed_damage(conn, db_path, result, lang)
                    if controls:
                        found.append((controls, line))
        if roll and not any(getattr(v, "question_kind", None) == "luck" for v, _ in found):
            from apps.discord_bot.play.combat.combat_luck_views import recover_set_luck
            picker = recover_set_luck(conn, db_path, user, channel, lang, roll)
            if picker:
                found.append((picker, None))
        if roll and not found:
            return recover_reduction(conn, db_path, user, channel, lang, roll)
        if len(found) == 1:
            return found[0]
        if found:
            # Separate instructions (such as one blast decision per target) must
            # travel with the decisions they describe, even when the controls overflow.
            controls = Offers(found)
            controls.bind_pages(user, f"rollpage:{roll or 0}:{user}")
            if controls.paged and any(text for _, text in found):
                return Pages(found, lang, user, roll or 0), found[0][1]
            return controls, limits.fit("\n".join(prompt for _, prompt in found if prompt), 1600, separators=())
    return None, None


def roll_is_damaged(conn, roll, user):
    return (roll.opposed_of or not may_roll_damage(conn, roll, user)
            or combat.damage_rolled(conn, roll.id) or combat.before_picks(conn, roll))


class Pages(announcer.View):
    """If the controls exceed Discord's five rows, open one decision at a time."""

    def __init__(self, offers, lang, user, roll, index=0):
        super().__init__(timeout=900)
        view, prompt = offers[index]
        button = discord.ui.Button(label=render("con1c_resume", lang) + f" ({index+1}/{len(offers)})",
                                   custom_id=f"rollpage:{roll}:{user}:{index}:0")
        async def show(it):
            if not await replies.admit(it, *audience.private_copy(user)):
                return
            await replies.private(it, prompt or render("con1c_resume", lang), view=view)
        button.callback = show
        self.add_item(button)
        for direction, icon in ((-1, "◀"), (1, "▶")):
            target = (index + direction) % len(offers)
            arrow = discord.ui.Button(emoji=icon, custom_id=f"rollpage:{roll}:{user}:{target}:{direction}")
            async def change(it, delta=direction):
                if not await replies.admit(it, *audience.private_copy(user)):
                    return
                target = (index + delta) % len(offers)
                async with delivery.card_edit(it, None, getattr(it, "channel_id", None)) as edit:
                    await edit(content=offers[target][1] or render("con1c_resume", lang),
                               view=Pages(offers, lang, user, roll, target))
            arrow.callback = change
            self.add_item(arrow)


class Offers(JoinedView):
    """Present several open questions without losing each one's own interaction check."""

    def __init__(self, offers):
        super().__init__([view for view, _ in offers], compact=True)
        self.timeout = 900
        for view, _ in offers:
            if getattr(view, "damage_buttons", None):
                self.damage_buttons = view.damage_buttons
            for name, candidate in vars(view).items():
                if not name.startswith("_") and any(candidate is i for i in self.all_controls):
                    setattr(self, name, candidate)


def resume(db, q, lang, callback):
    """Ask again through the original presenter with its original question id."""
    view = QuestionView(timeout=900)
    button = discord.ui.Button(label=render("con1c_resume", lang))
    recipient = q.get("recipient", q["user_id"])

    async def press(it):
        if not await replies.admit(it, *audience.private_copy(recipient), db):
            return
        token = restoring_question.set(q)
        try:
            with get_conn(db) as conn:
                current = store.get(conn, q["question_id"])
                if current is None:             # the row is gone since Resume was drawn
                    return await replies.refuse(it, "gone", db)
                if current["status"] != "open":
                    return await replies.refuse(it, "used", db)
                if why := store.refusal(conn, current, it.user.id, it.channel_id):
                    return await replies.private(it, refusals.text(why, lang, store.rule_of(current), private=True))
                store.check(conn, current)
            await callback(it)
        except CharacterError as exc:
            await replies.reply_error(it, exc, db)
        finally:
            restoring_question.reset(token)

    button.callback = press
    view.add_item(button)
    view.ask(db, q["kind"], q["audience"])
    if "recipient" in q:
        button.custom_id = f"question:{q['question_id']}:reopen-{recipient}"
    return view


def rebuild(conn, db_path, q, lang):
    kind = q["kind"]
    if kind == "rejoin":
        from apps.discord_bot.campaigns.rejoin import ApplyView
        view = ApplyView(db_path, lang, [q])
        view.original_id = q["message_id"]      # the public join post, to show the control as used there
        return view
    data = q["snapshot"]["data"]
    cid, iid = q["campaign_id"], q["investigator_id"]
    ctx = Ctx(db_path, int(q["user_id"] or 0), data.get("guild") if isinstance(data, dict) else None,
              lang, int(q["channel_id"]) if q["channel_id"] else None)
    if kind == "draft.pick":
        from apps.discord_bot.play.draft_pick import restore
        return restore(conn, ctx, data)
    if kind == "psychic.hit":
        prior = store.get(conn, data["parent"])
        if data.get("offer") or (prior and prior["kind"] == "push" and prior["status"] == "answered"):
            from apps.discord_bot.recovery.roll_controls import resume_push
            return resume(db_path, q, lang, resume_push(db_path, q, data))
        if not prior or prior["status"] != "answered":
            return None
        token = restoring_question.set(prior)
        try:
            parent = rebuild(conn, db_path, prior, lang)
        finally:
            restoring_question.reset(token)
        if not parent:
            return None
        if prior["kind"] == "luck":
            if hasattr(parent, "options"):
                button = parent.options.get(prior["answer"])
                if not button:
                    return None
                callback = button.callback
            else:
                callback = parent._spend(prior["answer"])
        elif prior["kind"] == "roll.effect":
            callback = parent.apply_buttons[0].callback
        else:
            callback = parent._con
        return resume(db_path, q, lang, callback)
    if kind == "party":
        from apps.discord_bot.keeper.party_status import restore
        return restore(conn, db_path, q, lang)
    if kind == "join.offer":
        from apps.discord_bot.campaigns.join_views import JoinOfferView
        camp = CampaignService(conn).campaign(data["campaign"])
        return JoinOfferView(ctx, iid, [camp]) if camp else None
    if kind in ("typed.zero", "typed.resist") or kind == "bout" and data and "typed" in data:
        from apps.discord_bot.keeper.adjust_commands import restore_adjustment
        return restore_adjustment(conn, db_path, q, lang)
    if kind == "console" or kind == "bout" and data and "console" in data:
        from apps.discord_bot.recovery.console_recovery import restore_console
        if kind == "bout":
            ctx = Ctx(db_path, data["actor"], data["guild"], lang, data["channel"])
        return restore_console(conn, ctx, q)
    if kind.startswith("sheet."):
        inv = repo.get(conn, iid)
        if not inv or inv.rev != data["rev"]:
            return None
        if kind == "sheet.ruleset":
            from apps.discord_bot.creation.pulp_options import render_ruleset
            with using_connection(db_path, conn):
                _, view = render_ruleset(ctx, iid)
            return view if (view.target, view.rev) == (data["target"], data["rev"]) else None
        if kind == "sheet.method":
            return MethodPreview(ctx, inv, data["method"], data["text"], data["rev"], existing=q).attach()
        return None
    if kind == "join":
        return restore_request(ctx, cid, iid, q["question_id"], data)
    if kind.startswith("keeper."):
        from apps.discord_bot.keeper import keeper_views as keeper
        if kind == "keeper.adjust":
            return keeper.AdjustModal(ctx, cid, CampaignService(conn).entry(ctx.owner_id, cid, iid))
        if kind == "keeper.condition":
            return keeper.ConditionModal(ctx, cid, iid, data["name"])
        if not data.get("seen"):
            return None
        form = keeper.ChangeModal(ctx, cid, iid, data["name"])
        form.seen = data["seen"]
        return form
    if kind in ("develop", "self_help"):
        from apps.discord_bot.play.rolls.improvement_views import DevelopmentView, SelfHelpView
        if kind == "develop":
            return DevelopmentView(db_path, cid, [(iid, data["name"])], lang)
        return SelfHelpView(db_path, cid, iid, lang, **data)
    if kind == "san.add":
        from apps.discord_bot.play.sanity.insane_talent_draw import restore_insane_talent
        return restore_insane_talent(conn, db_path, lang, q)
    if kind == "mythos":
        return SanityView(SanityButtons(db_path, lang, cid, iid, data["name"], mythos_event=q["event_id"]))
    if kind in ("int", "san.bout", "belief.first"):
        if kind == "san.bout":
            news = SimpleNamespace(again=True) if data["repeat"] else None
            return SanityView(SanityButtons(db_path, lang, cid, iid, data["name"], bouts=True, news=news,
                              loss_event=q["event_id"], insanity_event=data["insanity"], ruleset=data["ruleset"]))
        news = restore_sanity_news(data if kind == "int" else data["news"])
        if kind == "int":
            check_int(conn, q["user_id"], news)
        return SanityView(SanityButtons(db_path, lang, cid, iid, news.name, news=news, int_button=kind == "int",
                                        belief=kind == "belief.first", private_loss=data.get("private", False)))
    if kind == "belief.luck" or (kind == "bout" and data and "belief" in data):
        from apps.discord_bot.play.sanity.belief_views import convert
        news = restore_sanity_news(data["news"]) if data["news"] else None
        if kind == "belief.luck":
            result = PendingLuck(Price(**data["price"]), data["source"])
            button = discord.ui.Button(label=render("fx18q_convert", lang))
            view = QuestionView(timeout=900)
            async def confirm(it):
                await convert(it, ctx, iid, encounter=news, private_loss=data["private"], luck=result, decision=view)
            button.callback = confirm
            view.add_item(button)
            return view.ask(db_path, kind, "opener")
        saved = data["belief"]
        price = Price(**saved["price"])
        result = PendingBout(price, saved["event"], saved["what"])
        ctx = Ctx(db_path, data["owner"], ctx.guild_id, lang, ctx.channel_id)
        async def answer(it, question, ended):
            await convert(it, ctx, iid, encounter=news, private_loss=data["private"], pending=result,
                          confirmed=price if data["confirmed"] else None, question=question, over=ended,
                          luck=PendingLuck(price, data["luck"]) if data["luck"] else None)
        return BoutQuestionView(ctx, cid, q["bout_id"], price.name, answer=answer, details=data)
    if kind in ("conscious", "san.roll", "receipt", "round"):
        if kind == "conscious":
            return wound_followups.ConsciousView(ctx, data["key"], cid, iid, data["name"])
        if kind == "san.roll":
            return wound_followups.SanityRollView(ctx, data["about"])
        if kind == "receipt":
            return SoakView(ctx, data["allowance"], data["key"], data["event_id"], bound=iid)
        from apps.discord_bot.play.luck.pulp_views import NextRoundView
        result = SimpleNamespace(campaign_id=cid, investigator_id=iid, investigator_name=data["name"],
                                 round_number=data["number"]-1, next_round_cost=data["cost"])
        return NextRoundView(ctx, result, data["key"])
    if kind == "tough":
        from apps.discord_bot.play.combat.pulp_tough_guy import About, ToughGuyView, offer
        about = About(**data["about"])
        current = offer(conn, about, iid)
        if current != (data["action"], data["payment"], data["left"]):
            return None
        view = ToughGuyView(db_path, lang, about)
        return view if view.children else None
    if kind == "personal.luck":
        from apps.discord_bot.play.luck.pulp_cog import confirm_recovery
        last = PulpService(conn).last_recovery(investigator_id=iid)
        inv = repo.get(conn, iid)
        if inv and last:
            return resume(db_path, q, lang, lambda it: confirm_recovery(it, ctx, inv, last, data["request"]))
        return None
    if kind == "campaign.luck":
        from apps.discord_bot.play.luck.pulp_views import keeper_luck_recovery
        camp = CampaignService(conn).campaign(cid)
        return resume(db_path, q, lang, lambda it: keeper_luck_recovery(it, ctx, camp, data["request"]))
    if kind == "bout" and data and "spend" in data:
        from apps.discord_bot.play.luck.pulp_views import restore_sanity_bout
        return restore_sanity_bout(conn, db_path, q, lang)
    if kind == "spend":
        from apps.discord_bot.play.luck.pulp_views import start_spend
        args = {k: v for k, v in data.items() if k not in ("expect", "request", "guild", "at_zero")}
        source = data["source"] or {}
        if "parent" in source:
            parent = store.get(conn, source["parent"])
            if not parent or parent["status"] != "open":
                return None
            token = restoring_question.set(parent)
            try:
                original = rebuild(conn, db_path, parent, lang)
            finally:
                restoring_question.reset(token)
            if not original:
                return None
            if "about" in source:
                async def pay(it):
                    await original.tough._pay(it, iid, source["player"], source["by_player"], data["talent_key"],
                                              source["last"], lang, SimpleNamespace(question_id=parent["question_id"]),
                                              restore=data["expect"])
                return resume(db_path, q, lang, pay)
            if data["kind"] == "avoid_death":
                args["still"] = lambda tx: original._still(tx, (DYING, DEAD))
            else:
                args["still"] = original._still
        return resume(db_path, q, lang, lambda it: start_spend(it, ctx, **args, request_key=data["request"],
                                                              restore=data["expect"]))
    if kind in ("wake", "rest", "week", "recovery") or kind.startswith("con."):
        from apps.discord_bot.play.wounds import rest_recovery_views, wound_views
        if kind == "wake":
            return WakeView(db_path, lang, cid, iid, data["name"], q["condition_id"], data["since"])
        if kind == "rest":
            return rest_recovery_views.RestDayView(db_path, lang, cid, q["event_id"])
        if kind == "week":
            parent = rest_recovery_views.RecoveryView(db_path, lang, cid, q["event_id"], [])
            return rest_recovery_views.RecoveryDiceView(parent, iid, int(q["user_id"]))
        ctx = Ctx(db_path, int(q["user_id"] or 0), None, lang, q["channel_id"])
        if kind == "recovery":
            from apps.discord_bot.play.sanity.game_day_views import RecoveryOffers
            return RecoveryOffers(ctx, data["period"], [(data["name"], Condition(**data["mark"]), data["removed"])])
        if kind == "con.wound":
            return wound_followups.WoundNextView(ctx, data["key"], data["about"], data["hit"])
        if kind == "con.dying":
            return wound_followups.DyingView(ctx, cid, iid, data["name"], data["key"], data["hit"], data["dead"])
        cls = {"con.major": wound_views.MajorConView, "con.standard": wound_views.StdDyingView,
               "con.hourly": wound_views.StabilisedView}[kind]
        return cls(ctx, cid, iid, data["name"], data["key"])
    if kind in ("personal", "undo", "wound", "preview"):
        from apps.discord_bot.play.wounds.zero_hit import ZeroChoice, PersonalUndo
        inv = repo.get(conn, iid)
        if not inv:
            return None
        if kind in ("wound", "preview"):
            from apps.discord_bot.play.wounds.hit_resistance import wound_choice
            here = SimpleNamespace(id=data["request"], guild_id=data.get("guild"), channel_id=q["channel_id"])
            hero = PulpService(conn).acting_hero(q["user_id"], here.guild_id, here.channel_id, bound=iid)
            if hero.inv.id != iid:
                return None
            if kind == "preview":
                from apps.discord_bot.play.wounds.hit_resistance import con_view
                return con_view(db_path, hero, data["damage"], lang, data["request"])
            from apps.discord_bot.play.combat.soak_views import reserve_payment
            def reserve(tx, hit):
                reserve_payment(tx, cid, iid, q["user_id"], data["payment"], data["absorbed"], hit)
            return wound_choice(db_path, lang, hero, data["damage"], here,
                                reserve=reserve if data["receipt"] else None, lead=data["lead"], off=data["off"],
                                payment=data["payment"], absorbed=data["absorbed"])
        view = ZeroChoice(db_path, lang, inv, None, data["request"], data["hits"], data["seen"], private=True)
        if kind == "undo":
            return PersonalUndo(view, q["channel_id"], data["seen"])
        return view.ask(db_path, kind, "opener")
    if kind == "talent":
        from apps.discord_bot.play.rolls.keeper_pick_views import KeeperPickView
        args = data.pop("args")
        if args.get("pick"):
            args["pick"] = Pick(**args["pick"])
        pick = data.pop("selection", None)
        appearance = data.pop("appearance", False)
        view = KeeperPickView(db_path, args=CheckArgs(**args), **data)
        elapsed = age_seconds(q["asked_at"], RollService(conn).clock())
        view.posted_at -= max(0, elapsed)
        if appearance is not False:
            from apps.discord_bot.play.combat.appearance import resume_appearance
            from apps.discord_bot.play.rolls.contest import Contest, Response
            modal = None
            if appearance:
                first = RollService(conn)._get(appearance)
                if not first:
                    return None
                modal = Response(Contest(db_path, first, first.investigator_name, lang, recovery=True), lang)
            view.resume = partial(resume_appearance, modal)
        if pick:
            view.pick, view.picked_by, view.picked_by_id = pick
            view._draw(view.pick)
            view.tag()
            q["snapshot"]["prompt"] = view.content()
        return view
    if kind == "magic":
        from apps.discord_bot.keeper.magic_point_shortfall import MagicChoice
        svc = CampaignService(conn)
        p = svc.participant(q["campaign_id"], q["investigator_id"])
        if p and p.status == "active":
            ctx = Ctx(db_path, int(q["user_id"]), data["guild"], data["lang"], data["channel"])
            return MagicChoice(ctx, q["campaign_id"], svc._view(p), **data["args"])
    if kind == "bout" and data and "table" in data:
        return table_bout(db_path, lang, q)
    if kind == "belief":
        from apps.discord_bot.play.sanity.belief_views import ConfirmBelief
        ctx = Ctx(db_path, int(q["user_id"]), data["guild"], lang, q["channel_id"])
        return ConfirmBelief(ctx, iid, Price(**data["price"]))
    if kind == "reduce":
        from apps.discord_bot.play.sanity.sanity_reduce_views import ReduceView, loss_message_id
        rec = stored(conn, q["roll_id"])
        if rec and rec.event_id == q["event_id"]:
            view = ReduceView(db_path, rec, lang)
            view.sanity_post_id = q["message_id"] or loss_message_id(conn, rec, q["channel_id"])
            view.spent_controls = spent_controls
            return resume(db_path, q, lang, lambda it: view.prompt(it, rec, lang, data["resilient"], None, data["halve"]))
    if kind == "loss" or (kind == "bout" and data and "loss" in data):
        from apps.discord_bot.play.sanity.sanity_loss_views import SanityLossModal
        form = SanityLossModal(db_path, q["roll_id"], data["name"], lang, known=data.get("known", ()),
                               spared=data.get("spared"))
        if kind == "loss":
            return form
        form.submitted = data["loss"], data["creature"]
        return BoutQuestionView(form, cid, q["bout_id"], data["name"])
    return rebuild_roll(conn, db_path, q, lang, kind, data, cid, iid)
