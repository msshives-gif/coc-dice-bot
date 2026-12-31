"""Pulp table decisions. Only the posted result and its stored choices survive a restart."""
from __future__ import annotations

from dataclasses import asdict
from functools import partial
from types import SimpleNamespace

import discord

from apps.discord_bot.play.sanity.table_targets import Target, amnesia_applies, is_playing_in_campaign
from apps.discord_bot.posts.questions import Decision, fresh_recipients, restoring_question
from cocbot.campaigns import questions
from cocbot.campaigns.service import CampaignService
from cocbot.campaigns.records import resource_value
from cocbot.characters.check_target import CheckTargetError
from cocbot.characters.models import STATUS_DRAFT
from cocbot.db import repo_investigators as repo
from cocbot.pulp import amnesia, data, rules, table_effects as effects, table_results as results
from cocbot.pulp.table_changes import PendingBout
from cocbot.ui.table_text import table_text
from engine.table import shown_ids
from engine.discord import (
    announcer, sheet_receipts, decision_posts, decisions, decision_types, delivery, post_views, replies,
)
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table import audience
from engine.text import limits
from engine.text.post_text import escape_markdown
from engine.text.i18n import Msg, encode_msgs, label, render


def reopened_battered(conn, db_path, event_id, lang):
    row = conn.execute("SELECT e.investigator_id, e.campaign_id, b.condition_id, b.fallback_hp "
                       "FROM battered_applications b JOIN campaign_events e ON e.event_id=b.hp_event_id "
                       "WHERE e.event_id=? AND e.reverted_by_event_id IS NOT NULL "
                       "AND NOT EXISTS (SELECT 1 FROM battered_applications WHERE previous_event=e.event_id)",
                       (event_id,)).fetchone()
    if not row:
        return None
    target = Target(repo.get(conn, row[0]), row[1])
    table = "bout_summary" if target.inv.is_pulp else "bout_summary_7e"
    entry = next(e for e in data.tables()[table].entries if e.low == 3)
    return table_view(db_path, lang, target, entry, previous=(event_id, row[2], row[3]))


def post_view(path, lang, offers, tx, *, timeout=decision_types.TIMEOUT):
    """Bind delivery tracking to the shared buttons, including on a joined post."""
    asks = {offer.question_id: decision_types.read_in(tx, offer.question_id) for offer in offers}
    view = decisions.View(path, asks.values(), lang, grouped=True, timeout=timeout)
    view.talent_buttons = []
    for button in view.children:
        _, key, action = button.custom_id.split(":")
        button.question = next(o for o in offers if o.question_id == int(key))
        if action == "talent":
            view.talent_buttons.append(button)
        if action in ("take", "resist", "kill", "ignore"):
            setattr(view, action, button)
    return view


def table_view(db_path, lang, target, entry, rolled=(), talents=(), *, previous=None, casting_roll=None):
    if target is None or entry is None:
        return None
    cid, inv = target.campaign_id, target.inv
    if not cid and is_playing_in_campaign(db_path, inv.id):
        return None
    changes = effects.changes(entry, rolled)
    auto = any(amnesia.is_amnesia(k, entry) for k in amnesia.BOUT_TABLES) and amnesia_applies(db_path, target)
    offers = []
    with get_conn(db_path) as db, one_tx(db) as tx:
        hp = mark = None
        if any(c.halve and c.field == "hp" for c in changes):
            hp = resource_value(inv, "hp")
            if cid:
                mark = effects.bout_condition(tx, cid, inv.id, target.insanity_event, target.repeat_loss)
        values = {c.field: resource_value(inv, c.field) for c in changes if c.field in ("hp", "mp", "san", "luck")}
        saved = dict(table=entry.name, low=entry.low, rolled=[asdict(r) for r in rolled],
                     insanity=target.insanity_event, repeat=target.repeat_loss, hp=hp, mark=mark, values=values)
        if lang != "en":
            saved["lang"] = lang
        if previous:
            saved["previous_event"], saved["mark"], saved["hp"] = previous
        ids = dict(campaign=cid, investigator=inv.id, tx=tx)
        owner = dict(ids, user=inv.owner_user_id)
        if changes:
            offers.append(Decision().ask(db_path, "table", "keeper" if cid else "opener", **owner,
                                         data=saved, amounts=values, roll=casting_roll))
            offers[-1].track_delivery = True
        if entry.condition and cid and not auto:
            condition = Decision().ask(db_path, "table.mark", "keeper", **owner, data=saved, roll=casting_roll)
            offers.append(condition)
            if entry.condition.pick:
                offers.append(Decision().ask(db_path, "table", "keeper", **ids,
                                             data=dict(saved, action="pick", condition=condition.question_id)))
        if entry.luck_roll:
            offers.append(Decision().ask(db_path, "table", "opener", **owner, data=dict(saved, action="robbed")))
        draft = []
        if inv.is_pulp:
            for key, kind in talents:
                if key not in inv.talents:
                    if inv.status == STATUS_DRAFT:
                        draft.append(talent_label(key, kind, inv.name, lang))
                        continue
                    offers.append(Decision().ask(db_path, "table", "opener", **owner,
                                                 data=dict(saved, action="talent", key=key, kind=kind)))
        view = post_view(db_path, lang, offers, tx) if offers else None
        if draft:
            view = view or announcer.View(timeout=decision_types.TIMEOUT)
            for caption in draft:
                view.add_item(discord.ui.Button(label=caption, emoji="✨", disabled=True))
            view.draft_award = True
        return view


def talent_label(key, kind, name, lang):
    talent = data.talent(key) if kind == "pulp" else rules.insane_talents().get(key)
    return label("nt_btn_talent", lang, limits.BUTTON_LABEL, talent=talent.name if talent else key, name=name)


def pick_form(pick, room, lang):
    title = label(f"nt_pick_{pick}", lang, limits.FORM_TITLE)
    return decision_types.Form(title, (decision_types.Field("line", title, max_length=room),), timeout=None)


def _draw(ask, viewer, lang):
    saved = ask.snapshot["data"]
    choice = decision_types.Choice
    if ask.kind in ("table", "table.mark") and saved.get("action") != "talent":
        entry = results.entry_of(saved)
        if not entry or ((ask.kind == "table.mark" or saved.get("action") == "pick") and not entry.condition):
            return decision_types.Drawn("", ())
    if ask.kind == "amnesia":
        buttons = (choice("crisis", render("am_btn_crisis", lang), "primary", "🍀") if saved["mark"]["rounds"] is None
                   else choice("return", render("am_btn_return", lang), "success", "✨"),)
    elif ask.kind == "table.hit":
        if saved["stamp"] is None:
            buttons = (choice("resist", render("fx17d2_con", lang), "primary"), choice("take", render("fx18p_take", lang)))
        else:
            buttons = (choice("ignore", render("fx18w_ignore_btn", lang), "primary"),
                       choice("kill", render("fx18w_kill_btn", lang), "danger"))
    elif ask.kind == "table.mark":
        cond = entry.condition
        form = pick_form(cond.pick, effects.pick_room(cond.label, None), lang) if cond.pick else None
        text = render("nt_btn_condition", lang)
        buttons = (choice("condition", text, emoji="📌", form=form),)
        if saved.get("picked"):
            buttons += (choice("picked", text, emoji="📌"),)
    elif saved.get("action") == "robbed":
        buttons = (choice("robbed", render("b16s_btn_robbed", lang), "primary", "🍀"),)
    elif saved.get("action") == "pick":
        pick = entry.condition.pick
        buttons = (choice("pick", render(f"sw_s_btn_roll_{pick}", lang), emoji="🎲"),)
    elif saved.get("action") == "talent":
        buttons = (choice("talent", talent_label(saved["key"], saved["kind"], ask.name, lang), "success", "✨"),)
    else:
        code = "tr2_keeper_apply" if ask.campaign else "nt_btn_apply"
        text = label(code, lang, limits.BUTTON_LABEL, name=ask.name, fit_field="name")
        buttons = (choice("apply", text, "danger", "📝"),)
    return decision_types.Drawn(ask.snapshot.get("prompt") or "", buttons)


def _action(ask):
    # Checks use the roll runner inside the decision's transaction. A hit can ask a
    # second decision without answering this one. It has no settled receipt yet.
    saved = ask.snapshot["data"]
    if (not ask.campaign or saved.get("action") == "robbed"
            or ask.kind == "amnesia" and saved["mark"]["rounds"] is None
            or ask.kind == "table.hit" and saved["stamp"] is None
            or ask.kind == "table" and not saved.get("action") and (
                results.damage(saved) or any(c.field == "san" and c.delta < 0 for c in results.changes(saved)))):
        return None
    return dict(hero=ask.character)


def _hit(call, target, saved, hit, lang, retired):
    cid = target.campaign_id
    zero = hit["stamp"] is not None
    if zero:
        who = render("fx18w_keeper" if cid else "fx18w_owner", lang)
        text = render("fx18w_zero", lang, name=target.name, n=hit["damage"], who=who)
    else:
        text = render("fx18p_offer", lang, hero=target.name, damage=hit["damage"])
    if lang != "en":
        hit["lang"] = lang
    offer = Decision().ask(call.path, "table.hit", ("keeper" if cid else "opener") if zero else "either",
                           user=target.inv.owner_user_id, campaign=cid, investigator=target.inv.id,
                           channel=call.channel, premises={"hp": 0} if zero else None,
                           amounts=saved["values"], data=hit, prompt=text, tx=call.tx)
    return decision_types.Outcome(text, language=lang, result=post_view(call.path, lang, [offer], call.tx),
                             pending=True, related=retired)


def _answer(call):
    from apps.discord_bot.play.wounds.hit_resistance import result_line
    from apps.discord_bot.play.sanity.pulp_amnesia import amnesia_view
    tx, ask, actor = call.tx, call.ask, int(call.presser)
    q = questions.get(tx, ask.key)
    saved = q["snapshot"]["data"]
    lang = saved.get("lang", call.lang if call.legacy else "en")
    target = results.target_of(tx, q, call.channel)
    held = results.suspension(tx, q) if ask.kind == "amnesia" else None
    questions.check(tx, q, answer=call.choice)
    done = partial(decision_types.Outcome, language=lang)
    if call.choice == "return":
        if not amnesia.end(tx, actor, held.condition_id):
            raise InvalidState(Msg("am_gone", name=target.name))
        return done(render("am_returned", lang, name=target.name))
    try:
        if call.choice in ("crisis", "robbed"):
            roll, reading = results.luck(tx, call.path, target, actor, call.guild, call.channel, lang, held)
            view = None
            if reading["rounds"] is not None:
                view = amnesia_view(call.path, lang, held, target.name, actor, tx)
                reading["question"] = view.crisis_button.question.question_id
            questions.revise(tx, ask.key, reading=reading, lang=lang)
            return done(results.reading(reading, lang, roll.shown), result=(roll, view))
        if ask.kind == "table.hit":
            hit = results.answer_hit(tx, target, actor, q, call.choice, call.guild, call.channel,
                                     call.request, lang, result_line)
            return done(hit.note, result=(target, hit),
                        related=results.settle(tx, saved["parent"], ask.key, actor))
    except CheckTargetError as exc:
        raise InvalidState(exc.args[0]) from exc
    if call.choice == "talent":
        results.award(tx, target, actor, call.channel, saved["key"], saved["kind"])
        return done("", stored=saved["key"])
    if call.choice == "pick":
        roll, mark = results.draw_pick(tx, target, saved, lang)
        text = table_text(roll, lang, about=target.name)
        questions.revise(tx, ask.key, reading=dict(text=text, question=mark), lang=lang)
        if mark:
            text += "\n" + render("fx13s_pick_rolled", lang, name=target.name)
        return done(text, result=mark, stored="roll")
    if ask.kind == "table.mark":
        picked = saved["picked"] if call.choice == "picked" else call.typed.get("line")
        line = results.mark(tx, target, actor, saved, picked, lang)
        return done(line, stored="condition", related=(ask.key,) if picked else ())
    pending, retired = results.pending(tx, ask.key, actor)
    if pending:
        return done(pending["snapshot"]["prompt"], result=pending, pending=True, related=retired)
    if hit := results.ask_hit(tx, target, actor, ask.key, saved, call.request):
        return _hit(call, target, saved, hit, lang, retired)
    applied = results.apply(tx, target, actor, saved, call.channel, lang)
    if isinstance(applied, PendingBout):
        child = dict(saved, parent=ask.key, actor=actor)
        if lang != "en":
            child["lang"] = lang
        view = _bout(call.path, lang, child, ask.campaign, applied.event, target.name)
        return done(render("fx18f4_table", lang, name=target.name, bout=applied.label, loss=applied.loss),
                    result=view, pending=True, related=retired)
    return done("", result=(target, applied), related=retired)


def _validate(tx, ask, channel):
    sheet_receipts.guard_link(tx, channel)
    results.target_of(tx, questions.get(tx, ask.key), channel)


def destination(path, subject, channel):
    """Re-read the subject and link at the send boundary, including after a previous await."""
    def check():
        try:
            with get_conn(path) as tx:
                if subject is None or isinstance(subject, Target):
                    sheet_receipts.guard_link(tx, channel)
                    if subject is None:
                        return
                    results.require_target(tx, subject.campaign_id, subject.inv.id, subject.inv.owner_user_id, channel)
                else:
                    _validate(tx, subject, channel)
        except CharacterError as exc:
            # A channel refusal takes the same private path as a refused HTTP send.
            raise sheet_receipts.DestinationChanged from exc
    return check


def _manual(q, lang):
    saved = q["snapshot"]["data"]
    if q["kind"] == "amnesia":
        rounds = saved["mark"]["rounds"]
        return (render("nt_manual_crisis", lang) if rounds is None
                else render("nt_manual_return", lang, rounds=rounds))
    if saved.get("action") == "robbed":
        return render("nt_manual_robbed", lang)
    if q["kind"] == "san.add" or saved.get("action") == "talent":
        return render("nt_manual_talent", lang)
    if q["kind"] == "table.mark" or saved.get("action") == "pick":
        return render("nt_manual_mark", lang)
    return render("nt_manual_change" if q["campaign_id"] else "nt_manual_personal", lang)


async def post_draw(it, path, lang, target, text, view, *, parts=None, original=None, signed=False):
    """A failed first post can leave a usable private copy only with its drawer."""
    if getattr(view, "draft_award", False):
        text += "\n" + render("nt_draft_award", lang)
        parts = None
    check = destination(path, target, it.channel_id)
    receipt = sheet_receipts.Receipt(it if signed else None)

    def close_unposted(tx, rows):
        for q in rows:
            # A saved casting draw can reissue its original effect even if both deliveries failed.
            if q and q["kind"] in ("table", "table.mark") and q["roll_id"]:
                continue
            if q and q["status"] == "open" and not q["message_id"]:
                questions.finish(tx, q["question_id"], "withdrawn", it.user.id, "not posted")

    async def fallback(body, controls, error):
        items = getattr(controls, "all_controls", controls.children) if controls else ()
        offers = {item.question.question_id for item in items if getattr(item, "question", None)}
        try:
            check()
        except sheet_receipts.DestinationChanged:
            controls = None
        with get_conn(path) as conn, one_tx(conn) as tx:
            rows = [q for key in sorted(offers) if (q := questions.get(tx, key))
                    and q["kind"] in ("table", "table.mark", "amnesia", "san.add")]
            if len(rows) != len(offers) or any(
                    q["status"] != "open" or not questions.allowed(tx, q, it.user.id, it.channel_id) for q in rows):
                controls = None
            if not controls:
                close_unposted(tx, rows)
        # The normal Amnesia text promises a button. Give the stored effect and manual route instead.
        if rows:
            body = receipt.with_text(original or text) + "\n" + _manual(rows[0], lang)
        if original:
            body += "\n" + render("nt_bout_logged", lang)
        sent = await replies.private(it, render("post_private", lang) + "\n" + body, controls,
                                     allowed_mentions=discord.AllowedMentions.none())
        if sent is None:
            if controls:
                with get_conn(path) as conn, one_tx(conn) as tx:
                    close_unposted(tx, [questions.get(tx, q["question_id"]) for q in rows])
            raise error
        return delivery.Status.SAVED

    await announcer.post(it, text, view, parts=parts, check=check, receipt=receipt, fallback=fallback)
    return check


def _read_label(ask):
    saved = ask.snapshot["data"]
    if ask.status == "answered" and saved.get("reading"):
        return render("nt_read", saved.get("lang", "en"))


def _picked_view(path, key, lang):
    mark = decisions.read(path, key) if key else None
    if mark and mark.status == "open" and results.entry_of(mark.snapshot["data"]):
        view = decisions.View(path, [mark], lang)
        view.remove_item(view.condition_button)
        return view


async def _replay(it, path, ask, view):
    saved = ask.snapshot["data"]
    result, lang = saved["reading"], saved["lang"]
    key = result.get("question")
    follow = retired = None
    if "text" in result:
        line = result["text"]
        follow = _picked_view(path, key, lang)
        if follow:
            line += "\n" + render("fx13s_pick_rolled", lang, name=decisions.read(path, key).name)
    else:
        # A previous failure is still readable after a later try. Only the current
        # failure promises a button. Never roll again just to read an old result.
        past = []
        while key:
            with get_conn(path) as conn, one_tx(conn) as tx:
                retry = decision_types.read_in(tx, key)
                if retry and retry.status == "open":
                    try:
                        results.suspension(tx, questions.get(tx, key))
                    except InvalidState as exc:
                        questions.finish(tx, key, "stale", it.user.id, "reason:" + encode_msgs([exc.args[0]]))
                        retired = key
                    else:
                        follow = decisions.View(path, [retry], lang, timeout=None)
                        break
            past.append(result)
            if not retry or not _read_label(retry):
                result = None
                break
            result = retry.snapshot["data"]["reading"]
            key = result.get("question")
        with get_conn(path) as conn:
            refs = shown_ids.shown_many(conn, [x["roll"] for x in past] + ([result["roll"]] if result else []))
        lines = [render("nt_past_crisis", lang, roll=refs[x["roll"]], rounds=x["rounds"]) for x in past]
        if result:
            lines.append(results.reading(result, lang, refs[result["roll"]]))
        line = "\n".join(lines)
    await replies.private(it, line, follow, allowed_mentions=discord.AllowedMentions.none())
    if retired:
        await replies.committed(it, decision_posts.grey_original(it, path, retired), path=path)
    if view and not replies.on_private_control(it):
        await replies.committed(it, decision_posts.grey(it, path, view, refresh=True, expected=ask.key), path=path)


async def _changed(it, path, actor, target, applied, lang, note="", *, check):
    from apps.discord_bot.play.sanity.sanity_day_views import follow
    from apps.discord_bot.play.wounds.wound_followups import con_view, dying_view
    lines, res, views = applied.lines, applied.result, []
    if res is not None:
        cid, iid = target.campaign_id, target.inv.id
        news, view, _ = follow(path, actor, cid, iid, None, lang, assessed=applied.news)
        lines[applied.insert_news:applied.insert_news] = news
        if res.reason and not any(c.applied for c in res.changes) and not sheet_receipts.Receipt().text:
            lines.append(f"_{escape_markdown(res.reason)}_")
        if not applied.halving:
            key = f"nt:{res.hp_event_id}"
            views.extend((dying_view(path, res.states, lang, key), con_view(path, cid, iid, res.hp_event_id, lang, key)))
        views.append(view)
    await announcer.post(it, "\n".join(filter(None, (note, *lines))), post_views.join_views(*views),
                         check=check, fallback_view=True)


async def _post_reading(it, path, ask, done, lang, view, check):
    """Keep a saved reading even if its next button no longer belongs here."""
    async def fallback(body, controls, error):
        try:
            check()
        except sheet_receipts.DestinationChanged:
            if controls:
                saved = decisions.read(path, ask.key).snapshot["data"]["reading"]
                body = saved.get("text")
                if not body:
                    with get_conn(path) as conn:
                        shown = shown_ids.shown(conn, saved["roll"])
                    body = render("nt_past_crisis", lang, roll=shown, rounds=saved["rounds"])
            controls = None
        if await replies.private(it, render("post_private", lang) + "\n" + body, controls,
                                 allowed_mentions=discord.AllowedMentions.none()) is None:
            raise error
        return delivery.Status.SAVED

    await announcer.post(it, done.lines, view, check=check, fallback=fallback)


async def _present(it, path, ask, done, lang):
    from apps.discord_bot.play.wounds.hit_resistance import private_result
    from apps.discord_bot.play.rolls.followup_checks import post_stored_check
    from apps.discord_bot.play.wounds.zero_hit import PersonalUndo
    from apps.discord_bot.creation.pulp_talent_choice import ask_choice
    saved = ask.snapshot["data"]
    lang = done.language or saved.get("lang", "en")
    check = destination(path, ask, it.channel_id)
    if done.pending:
        if isinstance(done.result, dict):
            q = done.result
            if q["kind"] == "bout":
                view = table_bout(path, lang, q)
            else:
                view = decisions.View(path, [decisions.read(path, q["question_id"])], lang)
                for button in view.children:
                    setattr(view, button.custom_id.split(":")[-1], button)
            text = done.lines
            if q["message_id"] and (q["snapshot"].get("delivery") or {}).get("visibility") == "public":
                link = f"https://discord.com/channels/{it.guild_id}/{q['channel_id']}/{q['message_id']}"
                text += "\n" + render("nt_at", lang, link=link)
            await replies.private(it, text, view)
        elif not isinstance(done.result, decisions.View):
            await done.result.present(it, done.lines, ephemeral=True)
        elif ask.campaign is None or done.related:
            await replies.private(it, done.lines, done.result, track=True)
        else:
            check()
            await replies.send_parts(None, None, done.lines, done.result, check=check, ping_it=it,
                                     notify=fresh_recipients(done.result), ephemeral=False)
            child = done.result.children[0].question.question_id
            if decisions.read(path, child).status != "open":
                await decision_posts.grey_original(it, path, child)
    elif ask.kind == "table.hit":
        target, hit = done.result
        if hit.applied is not None:
            await _changed(it, path, saved["actor"], target, hit.applied, lang, hit.note, check=check)
            if hit.private and str(it.user.id) == ask.user:
                await private_result(it, path, hit.private, hit.private_roll)
        else:
            choice = SimpleNamespace(db=path, inv=target.inv, hits=[(None, saved["damage"])],
                                     request=str(saved["request"]), lang=lang)
            receipt = sheet_receipts.Receipt()
            undo = PersonalUndo(choice, it.channel_id, hit.ruling)
            if receipt.text:
                await announcer.post(it, hit.note, undo, receipt=receipt, check=check, fallback_view=True)
            else:
                await replies.private(it, f"**{target.name}** · {hit.note}", undo,
                                      allowed_mentions=discord.AllowedMentions.none())
    elif ask.kind == "amnesia" or saved.get("action") == "robbed":
        roll, retry = done.result or (None, None)
        if roll:
            try:
                check()
            except sheet_receipts.DestinationChanged:
                # A private component update may have yielded after the write.
                # Keep both the reading and its sheet receipt out of the new channel.
                return await _post_reading(it, path, ask, done, lang, retry, check)
            if it.response.is_done():
                # Updating a private retry already acknowledged this interaction.
                from apps.discord_bot.play.rolls.roll_actions import current_card, sent_roll

                async def post_card():
                    card, view = current_card(path, roll.id, it.user.display_name, lang)
                    sent = await it.followup.send(embed=card, view=view, ephemeral=roll.private, wait=True)
                    await sent_roll(it, path, roll, view, sent)
                await replies.committed(it, post_card(), number=roll.id, path=path)
            else:
                await post_stored_check(it, path, roll, lang)
        if roll and roll.private:
            if str(it.user.id) == ask.user:
                await replies.private(it, done.lines, retry, allowed_mentions=discord.AllowedMentions.none())
            await announcer.post(it, check=check)
        else:
            await _post_reading(it, path, ask, done, lang, retry, check)
    elif saved.get("action") == "talent":
        await announcer.post(it, check=check)
        await ask_choice(it, path, lang, ask.character, saved["key"], public=ask.campaign is not None)
    elif saved.get("action") == "pick":
        view = _picked_view(path, done.result, lang)
        await _post_reading(it, path, ask, done, lang, view, check)
        # Only hold() on a public send gives the view a message. A form already
        # open on the first post may have won during that send.
        message = getattr(view, "message", None)
        if message:
            with get_conn(path) as conn, one_tx(conn) as tx:
                open_mark = decision_types.read_in(tx, done.result).status == "open"
                if open_mark:
                    questions.revise(tx, done.result, picked_post=str(message.id))
            if not open_mark:
                await decision_posts.grey(it, path, view, message=message, expected=done.result)
    elif ask.kind == "table.mark":
        await announcer.post(it, done.lines, check=check)
        if saved.get("picked_post"):
            await decision_posts.grey_public(it, path, ask.key, ask.channel, saved["picked_post"])
    else:
        await _changed(it, path, it.user.id, *done.result, lang, check=check)


def _bout(path, lang, saved, cid, event, name):
    from apps.discord_bot.play.sanity.bout_gate import BoutQuestionView
    host = SimpleNamespace(db_path=path, lang=lang, bout_data=saved)

    async def answer(it, question, over):
        try:
            with get_conn(path) as conn:
                here = CampaignService(conn).campaign_for_channel(it.channel_id)
                if not here or here.id != cid:
                    raise InvalidState(Msg("nt_unlinked"))
                q = questions.get(conn, question.question_id)
                if q["status"] == "stale" and q["answer"] == "replaced":
                    raise InvalidState(Msg("pulp_changed"))
            parent = saved.get("parent")
            with question.answering(it, "over" if over else "still",
                                    validate=results.check_child if parent else None) as tx:
                sheet_receipts.guard_link(tx, it.channel_id)
                target = results.target_of(tx, questions.get(tx, question.question_id), it.channel_id)
                applied = results.apply(tx, target, it.user.id, saved, it.channel_id, lang, bout=event, over=over)
                if parent:
                    results.settle(tx, parent, question.question_id, it.user.id)
        except CharacterError as exc:
            row = decisions.read(path, question.question_id)
            if row and row.status == "stale" and row.answer != "campaign.end":
                return await replies.in_place(it, replies.error_text(exc, replies.language(path, it), path))
            return await replies.reply_error(it, exc, path)

        async def show():
            async with delivery.card_edit(it, path, it.channel_id) as edit:
                code = "fx14l_bout_over_closed" if over else "fx14l_bout_still_closed_rest"
                await question._close(it, code, edit=edit)
            note = render("fx13z_bout_over_said" if over else "fx18f4_still", lang, name=name)
            ask = decisions.read(path, parent or question.question_id)
            await _changed(it, path, it.user.id, target, applied, lang, note,
                           check=destination(path, ask, it.channel_id))
            if parent:
                await decision_posts.grey_original(it, path, parent)
        await replies.committed(it, show(), path=path)
    return BoutQuestionView(host, cid, event, name, answer=answer)


def stale_bout(tx, key, user, channel):
    """Apply the live ruling's terminal checks before reopening a private copy."""
    q = questions.get(tx, key)
    if not q or not questions.allowed(tx, q, user, channel) or q["status"] != "open":
        return
    here = CampaignService(tx).campaign_for_channel(channel)
    if not here or here.id != q["campaign_id"]:
        return
    try:
        if q["snapshot"]["data"].get("parent"):
            results.check_child(tx, q)
        else:
            questions.check(tx, q)
    except InvalidState as exc:
        questions.finish(tx, key, "stale", user, "reason:" + encode_msgs([exc.args[0]]))
        return exc


def table_bout(path, lang, q):
    with get_conn(path) as tx:
        inv = repo.get(tx, q["investigator_id"])
    saved = q["snapshot"]["data"]
    token = restoring_question.set(q)
    try:
        return _bout(path, saved.get("lang", lang), saved, q["campaign_id"], q["bout_id"], inv.name)
    finally:
        restoring_question.reset(token)


def _about(ask):
    return audience.About(channel=ask.channel, actor=ask.user, name=ask.name, campaign=ask.campaign,
                          in_play=ask.campaign is not None)


def _still(tx, ask, presser):
    # A temporarily unlinked channel or absent hero can come back. Leave
    # the decision open and give the caller the game writer's private refusal.
    saved = ask.snapshot["data"]
    if ask.kind == "amnesia":
        results.suspension(tx, questions.get(tx, ask.key))
    elif ask.kind == "table.hit":
        results.check_child(tx, questions.get(tx, ask.key))
    elif (ask.kind == "table" and ask.campaign and not saved.get("action")
          and not saved["rolled"] and not saved.get("previous_event")
          and any(c.halve and c.field == "hp" for c in results.changes(saved))):
        raise InvalidState(Msg("nt_old_battered"))


def _ended(ask, lang):
    if ask.answer == "campaign.end":
        return render("fxcc_ended", lang)
    if ask.answer == "rejoin":
        return render("rejoin_closed", lang)


def decision_kinds():
    from apps.discord_bot.play.sanity.table_legacy import LEGACY
    roles = {name: questions.AUDIENCES[name] for name in ("keeper", "opener", "either")}
    return tuple(decision_types.Kind(kind, audience.GM, _draw, _still, _answer,
                                lambda ask, viewer, lang: render("wl_" + ask.kind.replace(".", "_"), lang),
                                action=_action, about=_about, old=LEGACY, audiences=roles,
                                present=_present, ended=_ended, validate=_validate,
                                read_label=_read_label, replay=_replay,
                                address=lambda ask, choice, post: choice == "picked" and
                                ask.snapshot["data"].get("picked_post") == str(post))
                 for kind in ("table", "table.mark", "table.hit", "amnesia"))
