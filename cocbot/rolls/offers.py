"""The roller's decisions on one check, including everything the answer settles before commit."""
from dataclasses import dataclass

from engine.errors import InvalidState
from engine.storage.channel_links import linked_channel
from engine.table.contracts import EventPermit, EventScope, TestPermit
from engine.table.journal import version_of
from engine.table import audience
from engine.table.records import Answer, LineForm, Menu, Offer, Outcome
from engine.table.test_sets import run_set
from engine.text.i18n import Msg, render, utc_epoch

from cocbot import skill_names, specializations
from cocbot.campaigns import standing, wounds
from cocbot.campaigns.fatal_treatment import first_aid_roll
from cocbot.campaigns.sanity_int import int_record, int_resettle
from cocbot.campaigns.service import CampaignService
from cocbot.combat_luck import after_spend, on_a_post
from cocbot import event_kinds as ek
from cocbot.pulp.augment import LUCK_KEYS
from cocbot.pulp import judged, psychic
from cocbot.rolls import improvement as imp, push
from cocbot.rolls.rules import DIFFICULTIES, LUCK_WINDOW_SECONDS
from cocbot.rolls.service import RollService


@dataclass(frozen=True)
class RollAnswer(Answer):
    line: str = ""
    lang: str = "en"
    caller: str = "en"
    guild: int | None = None
    reduce: object = None


def names(tx, roll, lang, keys=None):
    pending = dict(imp.missing_names(tx, roll))
    keys = keys or imp.tick_keys(tx, roll, pending) or [roll.subject_key or ""]
    return " + ".join(specializations.spec_name(tx, *pending[key], lang) if key in pending
                      else skill_names.skill_name(tx, key, lang) for key in keys)


def form(roll):
    field = "tr1_push_aid" if first_aid_roll(roll) is not None else "push_field"
    return LineForm(Msg("push_modal_title", id=roll.shown), Msg(field), Msg("tr1_push_action"), push.PUSH_LINE_MAX)


PRICES = {"luck_" + d: d for d in (*DIFFICULTIES, *LUCK_KEYS)}


def luck_price(difficulty, cost, until, reads):
    name = Msg(("fx15c_luck_" if difficulty.startswith("aug_") else "diff_") + difficulty)
    return Offer(({"luck": -cost},), until, reads, "luck_" + difficulty,
                 Msg("luck_option_short", difficulty=name, cost=cost),
                 subjects=(), emoji="🍀", style="success")


def luck_choices(status, until, reads):
    for option in status.options:
        yield luck_price(option.difficulty, option.cost, until, reads)


def offers_for(tx, position, viewer, place, now):
    test = position.test
    if not test:
        match = position.contest
        if match and match.state == "open" and match.may == audience.OTHERS:
            return (Offer((), match.until, position.reads, "answer", Msg("po_button"), audience.ANYONE,
                          style="primary", emoji="\u2694\ufe0f"),)
        return ()
    if not test.character or test.visibility == "concealed":
        return ()
    svc = RollService(tx)
    roll = svc._get(test.id)
    start = utc_epoch(roll.created_at)
    if start is None or standing.refusal(tx, standing.roll_campaign(roll), roll.investigator_id):
        return ()
    offers = []
    detail = place == "private" and not roll.private
    embedded = on_a_post(tx, roll)
    if not embedded and push.can_push(svc, roll):
        shock = not detail and roll.subject_key == "INT" and int_record(tx, roll) is not None
        offers.append(Offer((), int(start) + LUCK_WINDOW_SECONDS, position.reads,
                            "push", Msg("push_button"), audience.ACTOR, opens=form(roll),
                            subjects=(), emoji="💪", style="secondary" if shock else "primary"))
    verdict = position.comparison.detail if test.contest else None
    if not embedded or ((test.contest or detail) and (not verdict or verdict.by != "firearm")):
        status = svc.luck_status(roll.user_id, roll.id)
        if status.eligible:
            until = int(start) + LUCK_WINDOW_SECONDS
            caption = (Msg("b15l_btn_side_luck", name=roll.investigator_name or "?")
                       if verdict and not detail else Msg("luck_button"))
            offers.append(Offer((), until, position.reads, "luck", caption, audience.ACTOR,
                                opens=Menu(tuple(PRICES)), subjects=(), emoji="🍀"))
            offers.extend(luck_choices(status, until, position.reads))
    if not test.contest and imp.offer(tx, roll, pending=dict(imp.missing_names(tx, roll))):
        keys = tuple(imp.tick_keys(tx, roll, dict(imp.missing_names(tx, roll))))
        pair = (roll.subject_key, roll.combined.key) if roll.combined else ()
        pending = not detail and psychic.offer(tx, roll)
        code = "tr2_tick_after" if pending else "b3_btn_tick"
        offers.append(Offer((), int(start) + imp.TICK_WINDOW_SECONDS, position.reads,
                            "tick", Msg(code, skill=names(tx, roll, "en", keys)), audience.ACTOR,
                            subjects=keys, wider=(pair,) if pair and len(keys) == 1 else (),
                            emoji="📈", style="secondary" if pending else "success"))
    return tuple(offers)


def settle(tx, user, guild, channel, roll, how, lang, caller, reduce):
    """Settle before the writer returns. Only the later messages belong to Discord."""
    undone = judged.undo(CampaignService(tx), roll, user, how)
    intelligence = int_resettle(tx, roll, user, lang)
    recovery = wounds.luck_resettle(tx, roll, user, caller)
    code = {judged.PUSH: "b15j_ps_reason_push", judged.LUCK: "b14l_ps_reason",
            judged.TALENT: "con1b_talent_cost"}[how]
    payment = psychic.luck_resettle(tx, user, guild, channel, roll, reason=render(code, lang, id=roll.shown), reduce=reduce)
    combat = after_spend(tx, roll, user) if how != judged.PUSH else {}
    return undone, intelligence, recovery, payment, combat


def answer(call, about, key, typed):
    tags = (f"test:{about.id}", f"offer:{key}")
    if key == "tick":
        from engine.storage import requests
        if RollService(call.tx)._get(about.id).private:
            requests.typed(None, quiet=True)
        roll, new = imp.tick_from_roll(call.tx, call.actor, about.id)
        if not new:
            return Outcome("refused", why="used")
        return Outcome("done", redraw=tags, detail=roll)
    if key in PRICES and isinstance(typed, RollAnswer):
        with run_set(call.tx, journal=call.journal, parent=about.id):
            version, = (v.version for v in call.expect.versions if v.kind == "test" and v.id == about.id)
            paid = RollService(call.tx).spend_luck(call.actor, about.id, PRICES[key], request_id=call.request,
                                                   expected_version=version - 1)
            changed = settle(call.tx, call.actor, typed.guild, call.channel, paid.roll, judged.LUCK,
                             typed.lang, typed.caller, typed.reduce)
        return Outcome("done", redraw=tags, detail=(paid, changed))
    if key != "push" or not isinstance(typed, RollAnswer):
        return Outcome("refused", why="out_of_date")
    if len(typed.line) > push.PUSH_LINE_MAX:
        raise InvalidState(Msg("push_line_needed"))
    with run_set(call.tx, journal=call.journal, parent=about.id):
        out = push.push(RollService(call.tx), call.actor, about.id, typed.line)
        changed = settle(call.tx, call.actor, typed.guild, call.channel, out.roll, judged.PUSH,
                         typed.lang, typed.caller, typed.reduce)
    return Outcome("done", redraw=tags, detail=(out, changed))


def _change_grant(tx, action, request):
    """Check the permanent readings, including any second subject, against the locked original."""
    from cocbot.pulp.insane_failures import CON

    def terms(r):
        other = r.combined
        return (r.user_id, r.campaign_id, r.guild_id, r.channel_id, r.thread_parent, r.investigator_id,
                r.subject_kind, r.subject_key, r.subject_label, r.target, r.base_value, r.difficulty,
                r.rules, r.rules_version, r.visibility, r.luck_scope,
                other and (other.kind, other.key, other.label, other.target, other.mode))

    parent = RollService(tx)._get(action.test)
    if not parent:
        return (lambda reader, tests: False), False
    expected = terms(parent)
    key = action.data.get("options", {}).get("resist")
    cost = None
    if key == request and tx.execute(
            "SELECT 1 FROM hit_choices h JOIN questions q ON h.offer_id=CAST(json_extract(q.snapshot,"
            "'$.data.request') AS TEXT) WHERE h.offer_id=? AND q.kind='psychic.hit' AND q.roll_id=? "
            "AND q.user_id=? AND q.channel_id=?", (request, action.test, parent.user_id, parent.channel_id)).fetchone():
        cost = psychic.retry_payment(tx, action.test)

    def allowed(reader, tests):
        if not tests:
            return False
        rolls = RollService(reader)
        child = rolls._get(tests[0])
        if action.offer == "push":
            if child.parent_roll_id != action.test or terms(child) != expected:
                return False
        elif child.id != action.test or terms(child) != expected:
            return False
        paid = psychic.stored(reader, cost.roll_id) if cost and cost.hp_part else None
        if not (paid and paid.con_roll == child.id and paid.con == psychic.PASSED):
            return len(tests) == 1
        if len(tests) != 2:
            return False
        hit = rolls._get(tests[1])
        return (hit.subject_key == "CON" and not hit.combined and reader.execute(
                    "SELECT 1 FROM roll_talents t JOIN insane_failures f USING(roll_id) "
                    "WHERE t.roll_id=? AND t.talent_key=? AND t.request_id=? AND f.incoming=?",
                    (hit.id, CON, f"hit:{request}:0", cost.hp_part)).fetchone() is not None)

    return allowed, bool(cost and cost.hp_part)


def _test_scope(tx, request):
    """Grant the exact writes for each offer. History records its own consequences separately."""
    action, campaign = request.action, request.campaign
    may = None
    if campaign is not None:
        link = linked_channel(tx, request.channel)
        if not link or link[0] != campaign:
            return None
        # Keeper authority needs an investigator in the active cast. Typed names and departed
        # or deleted investigators do not qualify.
        if action.character is not None and audience.is_gm(tx, campaign, request.actor) and tx.execute(
                "SELECT 1 FROM campaign_cast WHERE campaign_id=? AND character_id=? AND status='active'",
                (campaign, action.character)).fetchone():
            may = audience.GM
    check_set = None
    versions = ()
    if action.kind == "start_test":
        versions = (TestPermit(replaces=action.test),)
    elif action.test is not None and action.offer == "push":
        # One permanent child. A contingent settlement may also roll once on this very sheet.
        versions = (TestPermit(parent=action.test),)
        check_set, resist = _change_grant(tx, action, request.request)
        if resist:
            versions += (TestPermit(),)
    elif action.test is not None and action.offer in PRICES:
        roll = RollService(tx)._get(action.test)
        if not roll:
            return None
        option = next((o for o in RollService(tx).luck_status(roll.user_id, roll.id).options
                       if o.difficulty == PRICES[action.offer]), None)
        if option:
            versions = (TestPermit(action.test, version_of(tx, action.test) + 1),)
            check_set, resist = _change_grant(tx, action, request.request)
            if resist:
                versions += (TestPermit(),)
            kind = ek.LUCK_SPEND if roll.luck_scope == "campaign" else "luck_spent"
            price = {"luck": -option.cost}
            return EventScope(request.authority, (EventPermit(kind, action.character, price),),
                              versions=versions, price=(price,), check_set=check_set)
    elif action.test is not None and action.offer == "tick":
        versions = ()  # no adjustment, payment or new roll
    elif action.test is not None and action.offer:
        version = version_of(tx, action.test)
        if version:
            versions = (TestPermit(action.test, version + 1),)
    if action.offer in ("push", "tick"):
        # Both game writers are free. Neither may emit a journal event, including an unpriced one.
        return EventScope(request.authority, required=(), optional=(), versions=versions, may=may, price=(),
                          check_set=check_set)
    return EventScope(request.authority, (), versions=versions, may=may)


def event_scope(tx, request):
    from cocbot.campaigns import journal
    if request.action.kind == "start_test" or request.action.test is not None or request.action.contest is not None:
        return _test_scope(tx, request)
    return journal.event_scope(tx, request)
