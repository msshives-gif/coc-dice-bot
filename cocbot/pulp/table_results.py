"""Resolve a table's saved draw against the current hero, in the answering transaction."""
from dataclasses import dataclass

from cocbot.campaigns import hits, questions, standing
from cocbot.campaigns.sanity_bouts import PICK_TABLES, pick_name
from cocbot.campaigns.service import CampaignService
from cocbot.characters.collection import playing_campaign
from cocbot.characters.acting import chosen, personal
from cocbot.db import repo_investigators as repo
from cocbot.pulp import amnesia, data, rules, table_effects as effects
from cocbot.pulp.hit_choices import at_zero, resistance
from cocbot.pulp.service import PulpService
from cocbot.pulp.table_changes import Target, apply_changes, require_insane_offer
from cocbot.rolls.check_run import CheckArgs, run_check
from cocbot.rolls.outcome import outcome
from cocbot.ui.table_text import dice_unit
from engine.errors import CharacterError, InvalidState
from engine.rolling import dice
from engine.text.i18n import Msg, render


def entry_of(saved):
    # Older posts identify the entry by name and lower bound. Entries common to
    # several tables have the same action. Their individual dice are on the post.
    return next((e for table in data.tables().values() for e in table.entries
                 if e.name == saved["table"] and e.low == saved["low"]), None)


def target_of(tx, q, channel):
    saved = q["snapshot"]["data"]
    cid, iid = q["campaign_id"], q["investigator_id"]
    inv = require_target(tx, cid, iid, q["user_id"], channel)
    return Target(inv, cid, saved.get("insanity"), saved.get("repeat"))


def require_target(tx, cid, iid, owner, channel):
    inv = repo.get(tx, iid)
    if not inv or inv.is_archived or (owner and str(inv.owner_user_id) != str(owner)):
        raise InvalidState(Msg("pulp_changed"))
    if cid:
        here = CampaignService(tx).campaign_for_channel(channel)
        if not here or here.id != cid:
            raise InvalidState(Msg("nt_unlinked"))
        standing.require(tx, cid, iid)
    elif playing_campaign(tx, iid) is not None:
        raise InvalidState(Msg("nt_in_campaign", name=inv.name))
    return inv


def award(tx, target, actor, channel, key, kind):
    if kind == "insane" and target.campaign_id:
        require_insane_offer(tx, target.campaign_id, target.inv.id, channel, target.insanity_event)
    source = {"pulp": "award", "insane": "insanity"}[kind]
    return PulpService(tx).add_talent(actor, target.inv.id, key, kind, source, channel_id=channel)


def draw_pick(tx, target, saved, lang):
    pick = entry_of(saved).condition.pick
    result = rules.roll_table(PICK_TABLES[pick], dice.current_rng())
    mark = questions.get(tx, saved["condition"])
    if not mark or mark["kind"] != "table.mark" or mark["campaign_id"] != target.campaign_id or (
            mark["investigator_id"] != target.inv.id or entry_of(mark["snapshot"]["data"]) != entry_of(saved)):
        raise InvalidState(Msg("pulp_changed"))
    if mark["status"] != "open":
        return result, None
    name = pick_name(pick, result.entry, "en" if lang == "both" else lang)
    fields = {"lang": lang} if lang != "en" else {}
    questions.revise(tx, saved["condition"], picked=name, **fields)
    return result, saved["condition"]


def mark(tx, target, actor, saved, picked, lang):
    entry = entry_of(saved)
    cond = entry.condition
    base = cond.label
    if any(amnesia.is_amnesia(k, entry) for k in amnesia.BOUT_TABLES) and not amnesia.applies(
            tx, target.campaign_id, target.inv):
        base = entry.name
    duration = effects.duration(entry, [effects.RolledDice(**r) for r in saved["rolled"]])
    length = dice_unit(duration.unit, duration.total, "en" if lang == "both" else lang) if duration else None
    text = effects.condition_label(base, picked, None if cond.pick else length)
    CampaignService(tx).add_condition(actor, target.campaign_id, target.inv.id, text)
    return "\n" + render(f"cs_s_{cond.pick}_note", lang, name=target.name) if cond.pick else ""


def suspension(tx, q):
    mark = amnesia.Suspension(**q["snapshot"]["data"]["mark"])
    live = amnesia.held_in(tx, q["campaign_id"], q["investigator_id"])
    if not live or live.condition_id != mark.condition_id:
        name = q["snapshot"]["data"]["name"]
        raise InvalidState(Msg("am_replaced", name=name, ends=amnesia.ends(live)) if live
                           else Msg("am_gone", name=name))
    return mark


def luck(tx, path, target, actor, guild, channel, lang, held=None):
    if held:
        now = PulpService(tx).acting_hero(actor, guild, channel, bound=target.inv.id).inv
    elif target.campaign_id:
        ctx = CampaignService(tx).context(actor, channel)
        now = ctx.investigator if ctx and ctx.campaign.id == target.campaign_id else None
    else:
        now = personal(tx, actor, guild, bound=target.inv.id)
    if not now or now.id != target.inv.id:
        raise InvalidState(Msg("nb_switched", name=target.name))
    with chosen(actor, now.id, resume=True):
        _, out = run_check(path, actor, guild, channel, CheckArgs("LUCK"), lang, None, judge_dying=False, tx=tx)
    roll = out.roll
    if roll.investigator_id != target.inv.id or roll.campaign_id != target.campaign_id:
        raise InvalidState(Msg("nb_switched", name=target.name))
    passed = outcome(roll).passed
    if held:
        removed = amnesia.crisis_roll(tx, actor, held.condition_id, roll.id, passed)
        if removed is None:
            raise InvalidState(Msg("am_gone", name=target.name))
        code = "am_crisis_success" if removed else "am_crisis_fail"
        rounds = None if removed else dice.current_rng().randint(1, 10)
    else:
        code = "b16s_robbed_kept" if passed else "b16s_robbed_taken"
        rounds = None
    return roll, dict(code=code, name=target.name, roll=roll.id, rounds=rounds)


def reading(result, lang, shown):
    return render(result["code"], lang, name=result["name"], roll=shown, rounds=result["rounds"])


def changes(saved):
    return effects.changes(entry_of(saved), [effects.RolledDice(**r) for r in saved["rolled"]])


def apply(tx, target, actor, saved, channel, lang, **options):
    return apply_changes(actor, target, changes(saved), saved["table"], lang, saved["hp"], saved["mark"],
                         saved.get("previous_event"), channel=channel, tx=tx, **options)


def damage(saved):
    return next((-c.delta for c in changes(saved) if c.field == "hp" and not c.halve and c.delta < 0), 0)


def ask_hit(tx, target, actor, parent, saved, request):
    amount = damage(saved)
    if not amount:
        return None
    cid, inv = target.campaign_id, target.inv
    receipt = hits.plan(tx, cid, inv, "table", amount)
    if receipt.question in ("resist", "zero"):
        stamp = hits.zero_stamp(tx, cid, inv.id) if receipt.question == "zero" else None
        return dict(damage=amount, actor=actor, request=request, parent=parent, stamp=stamp)


@dataclass(frozen=True)
class Hit:
    applied: object
    note: str
    ruling: object = None
    private: str = ""
    private_roll: int | None = None


def parent_of(tx, q):
    child = q["snapshot"]["data"]
    parent = questions.get(tx, child["parent"])
    if (not parent or parent["status"] != "open" or parent["kind"] != "table"
            or any(parent[k] != q[k] for k in ("campaign_id", "investigator_id", "channel_id"))
            or not questions.allowed(tx, parent, child["actor"], q["channel_id"])):
        raise InvalidState(Msg("pulp_changed"))
    questions.check(tx, parent, answer="apply")
    return parent


def check_child(tx, q):
    questions.check(tx, q)
    parent = parent_of(tx, q)
    saved = parent["snapshot"]["data"]
    child = q["snapshot"]["data"]
    if q["kind"] == "table.hit":
        if (parent["user_id"] != q["user_id"] or not entry_of(saved)
                or damage(saved) != child["damage"]):
            raise InvalidState(Msg("pulp_changed"))
        inv = repo.get(tx, q["investigator_id"])
        plan = hits.plan(tx, q["campaign_id"], inv, "table", child["damage"])
        if plan.question != ("zero" if child["stamp"] is not None else "resist"):
            raise InvalidState(Msg("pulp_changed"))
    elif any(saved[k] != child.get(k) for k in ("table", "low", "rolled", "values")):
        raise InvalidState(Msg("pulp_changed"))
    return parent


def children(tx, parent):
    return [questions.get(tx, row[0]) for row in tx.execute(
        "SELECT question_id FROM questions WHERE kind IN ('table.hit','bout') AND status='open' "
        "AND json_extract(snapshot,'$.data.parent')=? ORDER BY question_id", (parent,))]


def pending(tx, parent, actor):
    """Reuse one delivered ruling. Retire lost, invalid and duplicate offers under the parent lock."""
    keep, retired = None, []
    for child in children(tx, parent):
        private = (child["snapshot"].get("delivery") or {}).get("visibility") == "private"
        if keep is None and (child["message_id"] or private):
            try:
                check_child(tx, child)
            except CharacterError:
                pass
            else:
                keep = child
                continue
        key = child["question_id"]
        questions.finish(tx, key, "stale", actor, "replaced")
        retired.append(key)
    return keep, tuple(retired)


def settle(tx, parent, key, actor):
    questions.finish(tx, parent, "answered", actor, "apply")
    others = []
    for child in children(tx, parent):
        sibling = child["question_id"]
        if sibling != key:
            questions.finish(tx, sibling, "stale", actor, "replaced")
            others.append(sibling)
    return (parent, *others)


def answer_hit(tx, target, actor, q, choice, guild, channel, request, lang, result_line):
    hit = q["snapshot"]["data"]
    saved = parent_of(tx, q)["snapshot"]["data"]
    inv, cid = target.inv, target.campaign_id

    def write(conn, reduce=None):
        return apply(conn, target, hit["actor"], saved, channel, lang, reduce=reduce)

    offer = str(hit["request"])
    if choice in ("resist", "take"):
        _, reduce = resistance(tx, actor, inv.owner_user_id, inv.id, cid, guild, channel, cid is None,
                               offer, request, choice == "resist", lang, result_line)
        return Hit(write(tx, reduce), "\n".join(reduce.notes), private="\n".join(reduce.private),
                   private_roll=reduce.private_roll)
    kill = choice == "kill"
    result, ruling, answers = at_zero(tx, actor, inv.owner_user_id, inv.id, cid, offer,
                                      [(None, hit["damage"])], kill, "table", write)
    return Hit(result, render("fx18w_kill" if kill else "fx18w_ignore", lang, n=answers[0][0]), ruling)
