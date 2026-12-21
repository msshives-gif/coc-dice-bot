"""Rebuild stored Discord questions and offer their controls again after a restart."""
from __future__ import annotations

from types import SimpleNamespace
from functools import partial

from apps.discord_bot.play.sanity.sanity_day_views import restore_sanity_news
from apps.discord_bot.keeper.roster_views import RequestView
from apps.discord_bot.posts import announcer, replies
from apps.discord_bot.play.rolls.luck_views import LuckConfirmView
from apps.discord_bot.play.combat.soak_views import SoakView
from apps.discord_bot.play.wounds import wound_followups as follow
from apps.discord_bot.play.wounds.fatal_first_aid import FatalChoiceView, FatalPickView
from apps.discord_bot.play.wounds.heal_views import HealPickView, HealAgainView, offer_heal
from apps.discord_bot.play.wounds.wake_views import WakeView
from apps.discord_bot.posts.questions import QuestionView, restoring_question
import discord

from cocbot.campaigns import questions as store
from cocbot.rolls.check_run import CheckArgs
from cocbot.db.connection import get_conn
from cocbot.i18n import age_seconds, localize, render, trim_lines
from cocbot.campaigns.concealed import concealed_campaign
from cocbot.combat_luck import on_a_post
from cocbot.rolls.service import RollService
from cocbot.combat_damage import damage_choices
from cocbot.rolls.opposed import answered, tie_luck
from cocbot.campaigns.standing import may_roll_damage
from cocbot import combat
from cocbot.characters.service import CharacterError
from cocbot.campaigns.party import Row, Readout
from cocbot.campaigns.service import CampaignService, Condition
from cocbot.db import repo_investigators as repo
from cocbot.campaigns.sanity_day import check_int
from cocbot.campaigns.belief import PendingBout, PendingLuck, Price
from cocbot.pulp.service import PulpService
from cocbot.campaigns.lifecycle import check_end
from cocbot.pulp.states import DYING, DEAD, Held
from cocbot.pulp.amnesia import Suspension
from cocbot.combat_pick import Pick
from cocbot.campaigns.sanity_loss import stored
from cocbot.pulp.roll_talents import Choice
from cocbot.pulp.psychic import AlreadyPaid, pending_gate
from apps.discord_bot.posts.panels import Ctx
from apps.discord_bot.creation.creation_views import resume_in_editor
from cocbot.characters.models import STATUS_DRAFT


class ReopenForm(announcer.View):
    """Discord requires another interaction to show a form from a follow-up."""

    def __init__(self, form, lang):
        super().__init__(timeout=900)
        button = discord.ui.Button(label=render("con1c_form", lang), custom_id=form.custom_id)

        async def reopen(it):
            await it.response.send_modal(form)

        button.callback = reopen
        self.add_item(button)


def recover(db_path, user, channel, lang, *, custom=None, roll=None):
    """Only the original channel and the question's current audience can see the offer."""
    sheet_hint = None
    with get_conn(db_path) as conn:
        if custom:
            parts = custom.split(":")
            if (len(parts) == 3 and parts[0] in ("san.reduce", "san.talent")
                    and all(p.isdecimal() and len(p) <= 18 for p in parts[1:])):
                if parts[0] == "san.reduce":
                    from apps.discord_bot.play.sanity.sanity_reduce_views import recover_reduction
                    return recover_reduction(conn, db_path, user, channel, lang, int(parts[1]), int(parts[2]))
                from apps.discord_bot.play.sanity.sanity_day_views import recover_talent
                return recover_talent(conn, db_path, user, channel, lang, int(parts[1]), int(parts[2]))
            if len(parts) != 3 or parts[0] != "question" or not parts[1].isdecimal() or len(parts[1]) > 18:
                return None, None
            keys = [int(parts[1])]
            linked = store.get(conn, keys[0])
            if linked and linked["kind"].startswith("sheet."):
                if not store.allowed(conn, linked, user, channel):
                    return None, render("screen_gone", lang)
                iid = linked["investigator_id"]
                inv = repo.get(conn, iid) if iid else None
                if iid and inv is None:
                    return None, render("screen_sheet_deleted", lang)
                if inv and inv.is_archived:
                    return None, render("screen_restore", lang, id=iid)
                creation = (linked["kind"] == "sheet.step" and inv is not None
                            and inv.status == STATUS_DRAFT and not resume_in_editor(inv))
                code = "screen_resume_creation" if creation else "screen_resume_edit"
                sheet_hint = render(code, lang, id=iid)
                if linked["status"] != "open":
                    return None, sheet_hint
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
                if any(r["channel_id"] is None for r in group):
                    return None, render("fxcc_party", lang)
                if any(r["channel_id"] != str(channel) or r["status"] not in ("open", "answered") for r in group):
                    return None, render("screen_party_closed", lang)
                keys = [r["question_id"] for r in group if r["status"] == "open" and
                        store.allowed(conn, r, user, channel)][:1]
                if not keys:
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
            # History can undo an application after the original post closed.
            # restore_damage checks the standing claims before offering Apply.
            if q["status"] != "open" and not (q["kind"] == "damage.post" and
                                               q["status"] == "answered" and q["answer"] == "applied"):
                continue
            # /rolls rebuilds the roller's choices from current eligibility. An old
            # button still reopens its own form or menu, without a second set here.
            if q["kind"] in ("luck", "push"):
                if concealed_campaign(conn, q["roll_id"]) is not None:
                    continue
            if roll and q["kind"] in ("luck", "push"):
                source = RollService(conn)._get(roll)
                if source and str(source.user_id) == str(user) and not on_a_post(conn, source):
                    continue
            if custom and (problem := store.changed_injury(conn, q)):
                return None, localize(problem, lang)
            if roll:
                import json
                unique = (q["kind"], q["investigator_id"], q["damage_id"], q["event_id"], q["condition_id"],
                          q["bout_id"], json.dumps(q["snapshot"], sort_keys=True))
                if unique in shown:
                    continue
                shown.add(unique)
            token = restoring_question.set(q)
            try:
                from cocbot.characters.service import CharacterError
                try:
                    store.check_subject(conn, q)
                    view = rebuild(conn, db_path, q, lang)
                    if view and q["kind"] in ("con.major", "con.wound"):
                        view.validate_press(conn, q)
                except CharacterError as exc:
                    if custom and exc.args:
                        if q["kind"] in ("con.major", "con.wound") and getattr(exc.args[0], "code", None) == "con1c_event":
                            return None, render("tr3_con_gone", lang)
                        return None, localize(exc.args[0], lang)
                    continue
            finally:
                restoring_question.reset(token)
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
                    view = ReopenForm(view, lang)
                    if q["kind"] in ("npc", "bonus"):
                        view.damage_buttons = view.children
                view.question_kind = q["kind"]
                prompt = q["snapshot"]["prompt"]
                if sheet_hint:
                    prompt = (prompt or render("con1c_recovered", lang)) + "\n" + sheet_hint
                found.append((view, prompt))
        if roll and found and any(getattr(v, "question_kind", None) in ("fatal.pick", "fatal.rule", "therapy.month", "run.end", "tick")
                                  for v, _ in found):
            from apps.discord_bot.play.rolls.roll_views import roll_view
            r = RollService(conn)._get(roll)
            if r and not r.private and str(r.channel_id) == str(channel):
                root = roll_view(db_path, r, r.investigator_name, lang, recovery=True)
                if root and not getattr(root, "run_buttons", None):
                    found.append((root, None))
                elif not roll_is_damaged(conn, r, user):
                    from apps.discord_bot.play.rolls.roll_views import LuckButtonView
                    choices = damage_choices(conn, r, False)
                    if choices:
                        found.append((LuckButtonView(db_path, r, r.investigator_name, lang, luck=False,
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
            from apps.discord_bot.play.sanity.sanity_reduce_views import recover_reduction
            return recover_reduction(conn, db_path, user, channel, lang, roll)
        if len(found) == 1:
            return found[0]
        if found:
            try:
                return Offers(found), trim_lines("\n".join(prompt for _, prompt in found if prompt), 1600)
            except ValueError:  # Discord limits a post to five component rows.
                return Pages(found, lang), found[0][1]
    return None, None


def roll_is_damaged(conn, roll, user):
    return (roll.opposed_of or not may_roll_damage(conn, roll, user)
            or combat.damage_rolled(conn, roll.id) or combat.before_picks(conn, roll))


class Pages(announcer.View):
    """If the controls exceed Discord's five rows, open one decision at a time."""

    def __init__(self, offers, lang, index=0):
        super().__init__(timeout=900)
        view, prompt = offers[index]
        button = discord.ui.Button(label=render("con1c_resume", lang) + f" ({index+1}/{len(offers)})")
        async def show(it):
            await replies.private(it, prompt or render("con1c_resume", lang), view=view)
        button.callback = show
        self.add_item(button)
        for direction, icon in ((-1, "◀"), (1, "▶")):
            arrow = discord.ui.Button(emoji=icon)
            async def change(it, delta=direction):
                target = (index + delta) % len(offers)
                await it.response.edit_message(content=offers[target][1] or render("con1c_resume", lang),
                                               view=Pages(offers, lang, target))
            arrow.callback = change
            self.add_item(arrow)


class Offers(announcer.View):
    """Present several open questions without losing each one's own interaction check."""

    def __init__(self, offers):
        super().__init__(timeout=900)
        for view, _ in offers:
            if getattr(view, "damage_buttons", None):
                self.damage_buttons = view.damage_buttons
            for item in view.children:
                async def press(it, owner=view, callback=item.callback):
                    if await owner.interaction_check(it):
                        await callback(it)
                item.callback = press
                item.row = None
                self.add_item(item)
                for name, candidate in vars(view).items():
                    if candidate is item and not name.startswith("_"):
                        setattr(self, name, item)


def resume(db, q, lang, callback):
    """Ask again through the original presenter with its original question id."""
    from cocbot.characters.service import InvalidState
    from cocbot.i18n import Msg
    view = QuestionView(timeout=900)
    button = discord.ui.Button(label=render("con1c_resume", lang))

    async def press(it):
        token = restoring_question.set(q)
        try:
            with get_conn(db) as conn:
                current = store.get(conn, q["question_id"])
                if current["status"] != "open" or not store.allowed(conn, current, it.user.id, it.channel_id):
                    raise InvalidState(Msg("nb_used"))
                store.check(conn, current)
            await callback(it)
        except CharacterError as exc:
            await replies.reply_error(it, exc, db)
        finally:
            restoring_question.reset(token)

    button.callback = press
    view.add_item(button)
    return view.ask(db, q["kind"], q["audience"])


def rebuild(conn, db_path, q, lang):
    kind = q["kind"]
    data = q["snapshot"]["data"]
    cid, iid = q["campaign_id"], q["investigator_id"]
    ctx = Ctx(db_path, int(q["user_id"] or 0), data.get("guild") if isinstance(data, dict) else None,
              lang, int(q["channel_id"]) if q["channel_id"] else None)
    if kind == "psychic.hit":
        prior = store.get(conn, data["parent"])
        if not prior or prior["status"] != "answered":
            return None
        token = restoring_question.set(prior)
        try:
            parent = rebuild(conn, db_path, prior, lang)
        finally:
            restoring_question.reset(token)
        if not parent:
            return None
        if prior["kind"] == "push":
            parent.submitted = data["line"]
            callback = parent.on_submit
        elif prior["kind"] == "luck":
            callback = parent._spend(prior["answer"])
        elif prior["kind"] == "roll.effect":
            callback = parent.apply_buttons[0].callback
        else:
            callback = parent._con
        return resume(db_path, q, lang, callback)
    if kind == "party":
        from apps.discord_bot.keeper.party_prompts import PromptView, AwardPromptView
        ro = Readout(**dict(data["readout"], rows=tuple(Row(**r) for r in data["readout"]["rows"])))
        saved = {r["user_id"]: r for r in store.party_group(conn, q)}
        rows = [r for r in ro.rows if r.user_id in saved and
                r.investigator_id == saved[r.user_id]["investigator_id"]]
        if len(rows) != len(saved):
            return None
        if data["award"]:
            return AwardPromptView(None, db_path, ro, data["keeper"], rows, data["award"], [], [], lang, saved=saved)
        return PromptView(None, db_path, ro, data["keeper"], rows, data["difficulty"], data["bp"], data["loss"],
                          False, [], [], lang, data["creature"], saved=saved)
    if kind == "join.offer":
        from apps.discord_bot.campaigns.join_views import JoinOfferView
        camp = CampaignService(conn)._campaign(data["campaign"])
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
        from apps.discord_bot.sheet import editor_views as views
        inv = repo.get(conn, iid)
        if not inv or inv.rev != data["rev"]:
            return None
        if kind == "sheet.step":
            from apps.discord_bot.creation.creation_views import render_step
            return render_step(ctx, iid, data["step"], rev=data["rev"], **data["state"])[1]
        if kind == "sheet.ruleset":
            from apps.discord_bot.creation.pulp_creation_views import RulesetView
            return RulesetView(ctx, inv, data["target"])
        if kind == "sheet.method":
            from apps.discord_bot.creation.characteristic_methods import MethodPreview
            return MethodPreview(ctx, inv, **{k: v for k, v in data.items() if k != "guild"})
        if kind == "sheet.undo_age":
            from apps.discord_bot.creation.age_views import AgeChangeView
            return AgeChangeView(ctx, iid, inv.rev, data["bio"], lambda: views.render_panel(ctx, iid))
        if kind == "sheet.skill":
            return views.SkillModal(ctx, inv)
        if kind == "sheet.resources":
            return views.ResourcesModal(ctx, inv)
        if kind == "sheet.characteristics":
            return views.CharacteristicsModal(ctx, inv, tuple(data["keys"]))
        return views.EditorView(ctx, inv, data["confirm"], data["in_campaign"])
    if kind.startswith("keeper.") or kind == "join":
        from apps.discord_bot.keeper import keeper_views as keeper
        if kind == "join":
            return RequestView(ctx, cid, data["user"], iid)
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
        from apps.discord_bot.play.sanity.sanity_day_views import SanityView, SanityButtons
        return SanityView(SanityButtons(db_path, lang, cid, iid, data["name"], mythos_event=q["event_id"]))
    if kind in ("int", "san.bout", "belief.first"):
        from apps.discord_bot.play.sanity.sanity_day_views import SanityButtons, SanityView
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
        from apps.discord_bot.play.sanity.bout_gate import BoutQuestionView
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
            return follow.ConsciousView(ctx, data["key"], cid, iid, data["name"])
        if kind == "san.roll":
            return follow.SanityRollView(ctx, data["about"])
        if kind == "receipt":
            return SoakView(ctx, data["allowance"], data["key"], data["event_id"])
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
    if kind in ("campaign.leave", "campaign.remove", "campaign.end"):
        from apps.discord_bot.campaigns import campaign_confirmations as camps
        camp = CampaignService(conn)._campaign(cid)
        if kind == "campaign.leave":
            callback = lambda it: camps.confirm_leave(it, ctx, camp)
        elif kind == "campaign.remove":
            player = SimpleNamespace(id=data["target"])
            callback = lambda it: camps.confirm_remove(it, ctx, camp, player, data["reason"])
        else:
            camp, names = check_end(conn, ctx.owner_id, cid)
            callback = lambda it: camps.confirm_end(it, ctx, camp, names)
        return resume(db_path, q, lang, callback)
    if kind == "campaign.luck":
        from apps.discord_bot.play.luck.pulp_views import keeper_luck_recovery
        camp = CampaignService(conn)._campaign(cid)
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
    if kind in ("wake", "rest", "week", "recovery", "amnesia") or kind.startswith("con."):
        from apps.discord_bot.play.wounds import wound_followups as next_views, wound_views as wounds
        if kind == "wake":
            return WakeView(db_path, lang, cid, iid, data["name"], q["condition_id"], data["since"])
        if kind == "rest":
            return wounds.RestDayView(db_path, lang, cid, q["event_id"])
        if kind == "week":
            parent = wounds.RecoveryView(db_path, lang, cid, q["event_id"], [])
            return wounds.RecoveryDiceView(parent, iid, int(q["user_id"]))
        if kind == "amnesia":
            from apps.discord_bot.play.sanity.pulp_amnesia import AmnesiaView
            return AmnesiaView(db_path, lang, Suspension(**data["mark"]), data["name"], q["user_id"])
        ctx = Ctx(db_path, int(q["user_id"] or 0), None, lang, q["channel_id"])
        if kind == "recovery":
            from apps.discord_bot.play.sanity.game_day_views import RecoveryOffers
            return RecoveryOffers(ctx, data["period"], [(data["name"], Condition(**data["mark"]), data["removed"])])
        if kind == "con.wound":
            return next_views.WoundNextView(ctx, data["key"], data["about"], data["hit"])
        if kind == "con.dying":
            return next_views.DyingView(ctx, cid, iid, data["name"], data["key"], data["hit"], data["dead"])
        cls = {"con.major": wounds.MajorConView, "con.standard": wounds.StdDyingView,
               "con.hourly": wounds.StabilisedView}[kind]
        return cls(ctx, cid, iid, data["name"], data["key"])
    if kind in ("personal", "undo", "wound", "preview"):
        from apps.discord_bot.play.wounds.zero_hit import ZeroChoice, PersonalUndo
        inv = repo.get(conn, iid)
        if not inv:
            return None
        if kind in ("wound", "preview"):
            from apps.discord_bot.play.sanity.insane_talent_effects import wound_choice
            here = SimpleNamespace(id=data["request"], guild_id=data.get("guild"), channel_id=q["channel_id"])
            hero = PulpService(conn).acting_hero(q["user_id"], here.guild_id, here.channel_id)
            if hero.inv.id != iid:
                return None
            if kind == "preview":
                from apps.discord_bot.play.sanity.insane_talent_effects import con_view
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
            from apps.discord_bot.play.rolls.opposed_views import OpposedView, OpposedModal
            modal = None
            if appearance:
                first = RollService(conn)._get(appearance)
                if not first:
                    return None
                modal = OpposedModal(OpposedView(db_path, first, first.investigator_name, lang), lang)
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
        p = svc._participant(q["campaign_id"], q["investigator_id"])
        if p and p.status == "active":
            ctx = Ctx(db_path, int(q["user_id"]), data["guild"], data["lang"], data["channel"])
            return MagicChoice(ctx, q["campaign_id"], svc._view(p), **data["args"])
    if kind == "table.hit":
        from apps.discord_bot.play.sanity.table_views import restore_table
        prior = store.get(conn, data["parent"])
        if not prior or prior["status"] != "open":
            return None
        token = restoring_question.set(prior)
        try:
            table = restore_table(conn, db_path, lang, prior)
        finally:
            restoring_question.reset(token)
        if not table:
            return None
        press = SimpleNamespace(id=data["request"], channel_id=ctx.channel_id, user=SimpleNamespace(id=data["actor"]))
        offer = table.hit_offer(press, table.apply_button, data["damage"])
        if not offer:
            return None
        view = offer[0]
        if data["stamp"] is not None:
            view.seen = data["stamp"]
        return view
    if kind in ("table", "table.mark") or (kind == "bout" and data and "table" in data):
        from apps.discord_bot.play.sanity.table_views import restore_table
        return restore_table(conn, db_path, lang, q)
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
            return resume(db_path, q, lang, lambda it: view.prompt(it, rec, lang, data["resilient"], None, data["halve"]))
    if kind == "loss" or (kind == "bout" and data and "loss" in data):
        from apps.discord_bot.play.sanity.sanity_loss_views import SanityLossModal
        from apps.discord_bot.play.sanity.bout_gate import BoutQuestionView
        form = SanityLossModal(db_path, q["roll_id"], data["name"], lang, known=data.get("known", ()),
                               spared=data.get("spared"))
        if kind == "loss":
            return form
        form.submitted = data["loss"], data["creature"]
        return BoutQuestionView(form, cid, q["bout_id"], data["name"])
    if kind in ("therapy", "therapy.month", "fatal.pick", "fatal.rule", "heal", "heal.again") or (
            kind == "bout" and data and "therapy" in data):
        from apps.discord_bot.play.rolls.roll_views import LuckButtonView
        roll = RollService(conn)._get(q["roll_id"])
        if not roll:
            return None
        parent = LuckButtonView(db_path, roll, roll.investigator_name or "?", lang, luck=False)
        if kind.startswith("fatal"):
            people = {int(i): (n, Held(**mark)) for i, (n, mark) in data["people"].items()}
            pick = FatalPickView(parent, roll, people, lang, data["user"], None, data["kind"],
                                        data["direct"], data["reopened"])
            return pick if kind == "fatal.pick" else FatalChoiceView(pick, iid)
        if kind.startswith("heal"):
            if not offer_heal(conn, roll):
                return None
            people = [repo.get(conn, int(i)) for i in data]
            if not all(people):
                return None
            pick = HealPickView(parent, roll, people, lang)
            pick.people = {int(i): hp for i, hp in data.items()}
            return pick if kind == "heal" else HealAgainView(pick, iid)
        from apps.discord_bot.play.sanity.psychoanalysis_views import PatientPickView, TreatAgainView, offer_treat
        details = data.get("therapy", data)
        if details["what"] == "treat" and not offer_treat(conn, roll):
            return None
        options = [discord.SelectOption(label=n, value=v) for n, v in details["options"]]
        pick = PatientPickView(parent, roll, options, lang, details["what"], owner=details["owner"])
        if kind == "bout":
            from apps.discord_bot.play.sanity.bout_gate import BoutQuestionView
            async def settle(it, prompt, ended):
                await pick._do(it, iid, anyway=data["anyway"], question=prompt, over=ended)
            inv = repo.get(conn, iid)
            return BoutQuestionView(pick, cid, q["bout_id"], inv.name, answer=settle) if inv else None
        return pick if kind == "therapy" else TreatAgainView(pick, iid, data["event"])
    if kind in ("personal.heal", "roll.effect", "injury", "therapy.recorded", "psychic.pay", "tick", "apply.injury", "roll.bout", "psychic.amount", "luck", "psychic", "push", "tie", "defence", "swap", "npc", "bonus", "run.end", "run.verdict"):
        from apps.discord_bot.play.rolls import roll_views as rolls
        svc = RollService(conn)
        roll = svc._get(q["roll_id"])
        if not roll:
            return None
        name = roll.investigator_name or "?"
        if kind == "luck":
            status = svc.luck_status(q["user_id"], roll.id)
            if status.eligible and roll.state_version == data["version"]:
                if roll.opposed_of and not roll.private:
                    from apps.discord_bot.play.combat.combat_luck_views import recovered_after
                    return LuckConfirmView(db_path, status, data["display"], lang,
                                                 after=recovered_after(svc, db_path, roll, lang))
                from apps.discord_bot.play.combat.combat_luck_views import recover_set_luck, set_after
                picker = recover_set_luck(conn, db_path, q["user_id"], q["channel_id"], lang, roll.id)
                if picker:
                    return LuckConfirmView(db_path, status, data["display"], lang, after=set_after(picker))
                return LuckConfirmView(db_path, status, data["display"], lang, extra_lines=data["extra"],
                                             public_message=rolls.public_post(db_path, roll))
            return None
        if kind in ("tie", "defence", "swap"):
            from apps.discord_bot.play.rolls import opposed_views as opposed
            out = answered(svc, roll.id)
            if not out:
                return None
            parent = opposed.OpposedView(db_path, roll, name, lang)
            if kind == "tie":
                offer = tie_luck(svc, out)
                return opposed.TieLuckView(parent, roll.id, offer, lang) if offer else None
            if kind == "swap":
                view = opposed.ComparisonView()
                opposed.add_swap_button(view, parent, out)
                return view
            return opposed.DefenceView(parent, out)
        parent = rolls.LuckButtonView(db_path, roll, name, lang, luck=False)
        if kind == "personal.heal":
            return rolls.LuckButtonView(db_path, roll, name, lang, luck=False, heal=True)
        if kind == "roll.effect":
            return rolls.LuckButtonView(db_path, roll, name, lang, luck=False, applies=[Choice(**data["choice"])])
        if kind == "injury":
            from apps.discord_bot.play.sanity.insane_talent_effects import injury_choice
            svc = CampaignService(conn)
            p = svc._participant(cid, iid)
            if p and p.status == "active":
                return injury_choice(parent, roll, data["actor"], data["request"], data["damage"], svc._view(p), conn, None)
            return None
        if kind == "therapy.recorded":
            return rolls.roll_view(db_path, roll, name, lang)
        if kind == "psychic.pay":
            return rolls.LuckButtonView(db_path, roll, name, lang, luck=False, psychic=data["charge"])
        if kind == "psychic.amount":
            from apps.discord_bot.play.wounds.pulp_psychic import PsychicAmountModal
            return PsychicAmountModal(parent, lang)
        if kind in ("tick", "apply.injury", "roll.bout"):
            if kind == "tick":
                from cocbot.rolls.improvement import offer
                if roll.state_version != data["version"] or not offer(conn, roll):
                    return None
            return rolls.LuckButtonView(db_path, roll, name, lang, luck=False, tick=kind == "tick",
                                        injury=data["damage"] if kind == "apply.injury" else None, bout=kind == "roll.bout")
        if kind == "psychic":
            from apps.discord_bot.play.wounds.pulp_psychic import PsychicConView
            try:
                return PsychicConView(parent, pending_gate(conn, q["user_id"], roll.id), lang)
            except AlreadyPaid:
                return None
        if kind == "push":
            return rolls.PushModal(parent, lang, rolls.public_post(db_path, roll))
        if kind in ("npc", "bonus"):
            from apps.discord_bot.play.combat.damage_views import NpcDamageModal, BonusModal
            parent.opposed = data["opposed"]
            return NpcDamageModal(parent, lang) if kind == "npc" else BonusModal(parent, data["key"], lang)
        from apps.discord_bot.play.combat.talent_run_controls import controls
        draw = controls(conn, roll, db_path, lang)
        if draw:
            parent.recovery = True
            draw(parent)
            for item in list(parent.children):
                if getattr(getattr(item, "question", None), "question_id", None) != q["question_id"]:
                    parent.remove_item(item)
            return parent if parent.children else None
        return None
    if kind.startswith("damage."):
        from apps.discord_bot.play.combat.apply_views import restore_damage
        return restore_damage(conn, db_path, q, lang)
    return None
