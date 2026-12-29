"""Options, first readings and subsequent decisions inside the engine's lock."""
from dataclasses import asdict, replace

from engine.storage.channel_links import linked_to_campaign
from engine.table import audience, pings, results
from engine.table.records import NUMBER, Need, Offer, Option, Outcome, Version, number_choice, option_values
from engine.table.results import position, reveal_address, secret_visible

from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown

from imbot import attack_apply, attack_changes, attack_records, combatants, creation, talent_changes, talents
from imbot import care, cast, corruption, corruption_changes, effects, influence, standing, superiority
from imbot.content import content
from imbot import extended
from imbot.gear_sheet import weapons
from imbot.history import reconstruct
from imbot.payments import confirm, pay, plan, price
from imbot.rules import PROFILE, Inputs, allowed, can_buy, can_replace
from imbot.sheet import balance
from imbot.subjects import find_name, resolve_subject


KINDS = ("ordinary", "attack", "manifesting")
MODIFIER_LIMIT = 1000
COUNT_LIMIT = 100
SL_LIMIT = 100


def check_options(tx=None, character=None, profile=PROFILE):
    data = content()
    costs = ("buy", "buy_extra")
    selection = () if profile["R18"] else costs
    # With a character, its own weapons too: an attack names one (imbot/attack_changes.py).
    own = (Option("weapon", render("opt_weapon"), "choice", None,
                  tuple(row["weapon_id"] for row in weapons(tx, character) if row["quantity"])),) if character else ()
    return (
        Option("difficulty", render("opt_difficulty"), "choice", data.default, tuple(data.difficulties)),
        Option("kind", render("opt_kind"), "choice", None, KINDS),
        Option("modifier", render("opt_modifier"), "number", 0, range=(-MODIFIER_LIMIT, MODIFIER_LIMIT)),
        Option("advantage", render("opt_advantage"), "number", 0, range=(0, COUNT_LIMIT)),
        Option("disadvantage", render("opt_disadvantage"), "number", 0, range=(0, COUNT_LIMIT)),
        Option("added", render("opt_added"), "number", 0, range=(-SL_LIMIT, SL_LIMIT)),
        *(Option(k, render("opt_"+k), "number", 0, range=(0, COUNT_LIMIT),
                 conflicts=("no_spend", "choose") if selection else ("no_spend",)) for k in costs),
        Option("choose", render("opt_choose"), "number", None, range=(1, 100), conflicts=selection),
        Option("no_spend", render("opt_no_spend"), "toggle", False, conflicts=costs),
        *own,
    )


def _options(options, profile):
    # pp. 147, 188–189, 220. Opening or answering is the separate contest argument.
    specs = {item.key: item for item in check_options(profile=profile)}
    values = option_values(specs, options)
    if values is None or not isinstance(values["difficulty"], str):
        return None
    values["difficulty"] = find_name(specs["difficulty"].choices, values["difficulty"])
    if not values["difficulty"]:
        return None
    for key in ("modifier", "added", "advantage", "disadvantage", "buy", "buy_extra"):
        low, high = specs[key].range
        if not specs[key].accepts(values[key]):
            return Outcome("refused", Msg("option_range", name=key, low=low, high=high))
    if not specs["choose"].accepts(values["choose"]):
        return Outcome("refused", Msg("roll_range"))
    count = values["buy"] + values["buy_extra"]
    for key in ("buy", "buy_extra"):
        if conflict := specs[key].conflict(values):
            return Outcome("refused", Msg("option_conflict", first=key, second=conflict))
    if count and not allowed(count, "R11", profile):
        return None
    return values


def _record(call, test, data, payments, ids, choice):
    if data and call.campaign and content().superiority:
        data["encounter"] = superiority.snapshot(call)
    if choice is None:
        call.dice(2, 10)
    call.journal.reading(test, data, price(payments), ids,
                         source="thrown" if choice is None else "chosen", choice=number_choice(choice))


def _session_event(tx, character):
    return tx.execute("SELECT coalesce(max(event_id),0) FROM events WHERE character_id=? AND kind='session'",
                      (character,)).fetchone()[0]


def start_test(call, subject, options, contest, replaces):
    if why := creation.busy(call.tx, call.character):
        return Outcome("refused", why)
    if call.character and attack_records.defeated(call.tx, call.character):
        name, = call.tx.execute("SELECT name FROM characters WHERE character_id=?", (call.character,)).fetchone()
        return Outcome("refused", Msg("attack_defeated", name=escape_markdown(name)))
    profile = call.rules.values
    task = None
    if "task" in options:
        options = dict(options)
        task = extended.attempt(call, options, contest)
        if isinstance(task, Outcome):
            return task
    concealed = options.get("concealed", False)
    if concealed:
        options = {k: v for k, v in options.items() if k != "concealed"}
    personal = None
    if "influence" in options:
        options = dict(options)
        token = options.pop("influence")
        if (not call.character or subject.parts.get("kind", "ordinary") != "ordinary"
                or options.keys() & {"corruption", "care", "due", "target", "weapon"} or combatants.card(call.tx, call.character)):
            return Outcome("refused", Msg("standing_character"))
        personal = standing.selected(call.tx, call.character, token, proxy=bool(call.campaign and not concealed))
        if isinstance(personal, Outcome):
            return personal
    track = None
    if "corruption" in options:
        if concealed:
            return Outcome("refused", Msg("corr_denied"))
        prepared = corruption_changes.prepare(call, options)
        if isinstance(prepared, Outcome):
            return prepared
        track, options = prepared
    plan_data = None
    if "care" in options or "due" in options:
        prepared = care.prepare(call, subject, options)
        if isinstance(prepared, Outcome):
            return prepared
        plan_data, options = prepared
    attack = extra = None
    if "target" in options or "weapon" in options:
        prepared = attack_changes.prepare(call, options)
        if isinstance(prepared, Outcome):
            return prepared
        options, extra, attack, subject = prepared  # the weapon's subject, read again under the lock
    elif contest == "named" or (isinstance(contest, int) and attack_records.attack_of(call.tx, contest)[1]):
        return Outcome("refused", Msg("attack_answer_buttons"))
    if "difficulty" in options and not find_name(content().difficulties, str(options["difficulty"])):
        return Outcome("refused", Msg("roll_difficulty"))
    values = _options(options, profile)
    if isinstance(values, Outcome):
        return values
    if values is None or replaces is not None:
        return Outcome("refused", Msg("roll_options"))
    if (call.character is None) != (call.action.typed_name is not None) or type(subject.value) is not int:
        return Outcome("refused", Msg("roll_subject"))
    if isinstance(call.action.data.get("subject"), dict):
        # A prepared selection can predate a sheet edit. Resolve it under the write lock.
        key = subject.key if call.character else call.action.typed_name
        subject = resolve_subject(call, key, call.character, call.action.number, "check")
        if isinstance(subject, Outcome):
            return subject
    kind = values["kind"]
    if kind is not None and (call.character or kind not in KINDS):
        return Outcome("refused", Msg("roll_kind"))
    choice, regular, extra_fate = values["choose"], values["buy"], values["buy_extra"]
    card = combatants.card(call.tx, call.character)
    if card and (regular or extra_fate or choice is not None):
        return Outcome("refused", Msg("npc_no_fate"))
    fate = balance(call.tx, call.character)
    if regular or extra_fate or choice is not None:
        if not fate:
            return Outcome("refused", Msg("fate_sheet"))
        if regular and not fate.now and fate.extra:
            return Outcome("refused", Msg("fate_extra_only"))
        if regular > fate.now or extra_fate > fate.extra:
            return Outcome("refused", Msg("fate_short"))
    sources = (("burn",) if choice else ()) + ("now",)*regular + ("extra",)*extra_fate
    try:
        payments = plan(fate, sources, profile)
    except ValueError:
        if choice and not fate.now and fate.extra:
            return Outcome("refused", Msg("burn_extra"))
        return Outcome("refused", Msg("fate_short"))
    notes = effects.snapshot(call, subject, attack)
    if payments and any(n["op"] == "fail" and not effects.optional(n) for n in notes):
        return Outcome("refused", Msg("state_no_fate"))
    pending = confirm(call, payments, subject=subject, choice=choice)
    if pending := effects.question(call, notes, pending, subject, price(payments)):
        if concealed:
            heading = render("secret_question", campaign=call.campaign, sheet=call.character)
            return replace(pending, need=replace(pending.need, text=heading + "\n" + pending.need.text))
        return pending
    difficulty = values["difficulty"]
    more = extra or dict(advantage=0, disadvantage=0, sl=0)
    inputs = Inputs(subject.value, content().difficulties[difficulty], values["modifier"],
                    values["advantage"]+regular+extra_fate+more["advantage"], values["disadvantage"]+more["disadvantage"],
                    kind or subject.parts.get("kind", "ordinary"), values["no_spend"], difficulty)
    # Deleted copies have no creation event. Keep their test keys distinct from a sheet's forever.
    key = "card:" + subject.key if card and subject.kind != "card" else subject.key
    test = call.journal.reserve(key, subject.label, visibility="concealed" if concealed else "public")
    ids = pay(call, payments, "choose" if choice else "advantage", test, 1)
    data = {"inputs": asdict(inputs), "typed": values["added"] + more["sl"], "profile": profile}
    if personal:
        data["standing"] = personal
        data["typed"] += personal["delta"]
    if notes:
        data["effects"] = notes
    if plan_data:
        data.update(plan_data)
    if attack:
        if attack.get("undefended") and attack["weapon"]["group"] == "melee" and not attack["situation"]["unaware"]:
            data["inputs"]["advantage"] += 1
        data["attack"] = attack
    if call.character:
        talents.snapshot(talents.Sheet.read(call.tx, call.character), subject, data,
                         answering=isinstance(contest, int))
        if track:
            corruption_changes.bonus_notes(track, data)
        if not concealed:
            corruption.snapshot(call.tx, call.character, test, data.get("talents") if track else ())
        data["session_event"] = _session_event(call.tx, call.character)
        data["character"], = call.tx.execute("SELECT name FROM characters WHERE character_id=?",
                                              (call.character,)).fetchone()
    _record(call, test, data, payments, ids, choice)
    if task:
        extended.attach(call, task, test)
    if track:
        # The new roll gives the owner a fresh Apply or Discard decision.
        started = corruption_changes.started(call, track, test)
        return replace(started, notify=pings.recipients(call.actor, tx=call.tx, invited=(call.character,)))
    if "due" in data:
        return care.settle(call, test, data["due"])
    if concealed:
        call.journal.event("secret_test", call.character)
        return Outcome("done")
    if "care" in data:
        passed = reconstruct(results.recorded_test(call.tx, test)).reading().final.passed
        notify = pings.recipients(call.actor, tx=call.tx, invited=(data["care"]["patient"],), visible=passed)
        return Outcome("done", notify=notify)
    if attack:
        return attack_changes.after_reading(call, test, attack, contest, call.now + profile["R25"]) or Outcome("done")
    if contest == "open":
        call.journal.open_contest(test, call.now + profile["R25"])
    elif contest is not None:
        call.journal.answer_contest(contest, test)
    return Outcome("done")


def _can_restore(tx, test):
    data = standing.current(test)
    if not data or not data["proxy"] or "omitted" not in data:
        return False
    ask = influence.latest(tx, test.id)
    return not ask or ask.version < test.version or ask.status in ("declined", "withdrawn", "released")

def write_side(call, subject, favour, lacking, sl, more, incoming):
    """An answering test written as the attack's target makes it (Challenging, p. 186): its record also says how it
    answered. Returns the test's number."""
    profile = call.rules.values
    difficulty = content().default
    inputs = Inputs(subject.value, content().difficulties[difficulty], 0, favour, lacking,
                    subject.parts.get("kind", "ordinary"), False, difficulty)
    notes = effects.snapshot(call, subject, answer=more["answer"])
    if pending := effects.question(call, notes, None, subject, ()):
        return pending
    if notes:
        more["effects"] = notes
    key = "card:" + subject.key if subject.kind != "typed" and combatants.card(call.tx, call.character) else subject.key
    test = call.journal.reserve(key, subject.label)
    data = {"inputs": asdict(inputs), "typed": sl, "profile": profile, **more}
    if call.character:
        talents.snapshot(talents.Sheet.read(call.tx, call.character), subject, data, incoming)
        corruption.snapshot(call.tx, call.character, test)
        data["session_event"] = _session_event(call.tx, call.character)
        data["character"], = call.tx.execute("SELECT name FROM characters WHERE character_id=?",
                                              (call.character,)).fetchone()
    _record(call, test, data, (), (), None)
    return test


def answer_with(call, contest, kind):
    if why := creation.busy(call.tx, call.character):
        return Outcome("refused", why)
    return attack_changes.answer_with(call, contest, kind, write_side)


def offers_for(tx, position, viewer, place, now):
    if position.test and position.test.visibility == "concealed":
        # Only the rolling GM can resolve situational instructions, only before publication.
        test = position.test
        if (place == "private" and viewer.user == test.roller and not reveal_address(tx, test.id)
                and secret_visible(tx, test.id, test.campaign, viewer.user, place)
                and linked_to_campaign(tx, test.channel, test.campaign)
                and cast.secret_target(tx, test.campaign, test.character)):
            return tuple(replace(o, may=audience.NAMED_OR_GM, sheet=test.character)
                         for o in effects.offers(test, position.reads, position.last_roll_or_choice_at + PROFILE["R24"]))
        return ()
    if not position.test:
        if attack_records.of_contest(tx, position.contest.id):
            return attack_changes.offers(tx, position, position.contest.until)
        return (Offer((), position.contest.until, position.reads, "answer", render("jr_answer"), "anyone"),)
    visible = combatants.may_see_numbers(tx, position.test.character, viewer, place)
    if attack_records.of_test(tx, position.test.id):
        return attack_changes.test_offers(tx, position, viewer, place, visible,
                                          lambda used=None: _fate_offers(tx, position, used))
    test = position.test
    if not visible:
        return ()
    if corruption.is_test(tx, test.id):
        track = corruption.read(tx, test.character)
        if track.test == test.id and not track.can_apply:
            return ()
        if not effects.readable(tx, test.character, test.campaign, viewer, place):
            return tuple(o for o in _fate_offers(tx, position) if not o.key.startswith("talent_"))
    return _fate_offers(tx, position)


def _talent_offers(tx, test, reads, until, new_session):
    notes = test.history[0].record.get("talents", ())
    if not notes:
        return
    if corruption.is_test(tx, test.id):
        notes = corruption.named(notes, corruption.reminders(tx, test.id))
    held = {r["talent_id"]: r for r in talents.rows(tx, test.character)}
    used = {e.record.get("talent") for e in test.history[1:]}
    for i, note in enumerate(notes):
        row = held.get(note["row"])
        if not row or not note["sl"] or note["auto"] or (new_session and talents.reset(row) == "session"):
            continue
        label = render("talent_offer", value=note["sl"], name=note["name"])
        why = Msg("talent_already") if i in used else Msg("talent_unavailable") if row["used"] else None
        yield Offer((), until, reads, f"talent_{i}", label, unavailable=why)


def _fate_offers(tx, position, used=None):
    test = position.test
    fate = balance(tx, test.character)
    if test.character is not None and fate is None:
        return tuple(effects.offers(test, position.reads, position.last_roll_or_choice_at + PROFILE["R24"]))
    profile = position.result.detail.profile
    until = position.last_roll_or_choice_at + profile["R24"]
    reads = position.reads
    result = position.result
    detail = result.detail
    offers = [Offer((), until, reads, "correct", render("offer_correct"), "roller", choice=NUMBER)]
    if _can_restore(tx, test):
        offers.append(Offer((), until, reads, "restore", render("standing_restore"), "roller"))
    if detail.read == "kept":
        offers.append(Offer((), until, reads, "reverse", render("offer_reverse"), "roller"))
    elif detail.read == "reversed" and detail.thrown is not None and detail.number < detail.thrown:
        offers.append(Offer((), until, reads, "keep", render("offer_keep"), "roller"))
    offers.extend(effects.offers(test, reads, until))
    if test.subject.startswith("card:") or combatants.card(tx, test.character):
        return tuple(replace(o, may=audience.NAMED_OR_GM, sheet=test.character) for o in offers)
    if test.character and content().superiority:
        offers.append(superiority.offer(tx, position, until, used or detail))
    if not fate or (detail.limits and detail.limits.get("fail")):
        return tuple(offers)
    new_session = _session_event(tx, test.character) > test.history[0].record.get("session_event", 0)
    revision, = tx.execute("SELECT revision FROM characters WHERE character_id=?", (test.character,)).fetchone()
    reads += (Version("sheet", test.character, revision),)
    offers.extend(_talent_offers(tx, test, reads, until, new_session))
    if not profile["R27"] and new_session:
        return tuple(offers)
    replaceable = can_replace(result, profile)
    if not detail.inputs.no_spend:
        rerolls = sum(entry.source == "thrown" for entry in test.history[1:])
        sources = fate.sources(profile)
        for source in ("now", "extra"):
            if source not in sources and getattr(fate, source):
                continue  # A different pool has priority under the stored ruling.
            unavailable = None if source in sources else Msg("fate_short")
            cost = ({"fate_"+source: -1},)
            if replaceable and allowed(rerolls+1, "R13", profile):
                passed = used is not None and used is not detail and used.final.passed
                offers.append(Offer(cost, until, reads, "reroll_"+source, render("offer_reroll_"+source),
                                    unavailable=Msg("npc_reread") if passed else unavailable,
                                    show_unavailable=passed and not unavailable))
            if can_buy(used or detail, profile):
                offers.append(Offer(cost, until, reads, "add_"+source, render("offer_add_"+source),
                                    unavailable=unavailable))
    if replaceable:
        try:
            burn = plan(fate, ("burn",), profile)
        except ValueError:
            pass
        else:
            offers.append(Offer(price(burn), until, reads, "burn", render("offer_burn"), confirm=True, choice=NUMBER))
    return tuple(offers)


def answer(call, about, key, typed):
    # The runner requotes before dispatch. An invitation uses start_test directly.
    current = position(call.tx, about, call.now)
    test = current.test
    number = typed.choice.value if typed.choice else None
    attack = attack_records.of_test(call.tx, test.id)
    if why := creation.busy(call.tx, test.character, attack.target if attack else None):
        return Outcome("refused", why)
    if key == "fumble":
        return attack_changes.roll_fumble(call, test)
    if key.startswith(("apply", "decline", "manual")):
        if attack is None:
            return Outcome("refused", "unavailable")
        first = next(t for t in current.histories if t.id == attack.first)
        reading, answer = attack_records.readings(current)
        outcome = attack_apply.apply(call, attack, first, reading, answer, key)
        return cast.announced(call, outcome)
    if attack and (attack_records.closed(call.tx, attack) or attack_records.fumbles(call.tx, test.id, test.character)):
        return Outcome("refused", Msg("attack_fate_closed"))  # as applied: no Fate on either test now
    if key == "superiority":
        detail = current.result.detail
        if attack and attack.decided and test.id == attack.first:
            detail, _ = attack_apply.verdict(attack, *attack_records.readings(current))
        return superiority.apply(call, current, detail)
    if attack and key.startswith("location_"):
        location = tuple(content().hit_locations)[int(key.split("_")[1])]
        call.journal.adjust(test.id, {"location": location}, (), ())
        return Outcome("done")
    if key == "restore":
        if test.roller != call.actor or not _can_restore(call.tx, test):
            return Outcome("refused", Msg("standing_restore_late"))
        call.journal.adjust(test.id, {"restore": True}, (), ())
    elif key.startswith("effect_"):
        index = int(key[7:])
        if index in effects.selected(test):
            return Outcome("refused", Msg("state_already"))
        note = test.history[0].record["effects"][index]
        if note["op"] in ("fail", "limit") and current.result.detail.bought and not call.confirmed:
            message = "state_limit_spent" if note["op"] == "limit" else "state_fail_spent"
            return Outcome("needs", need=Need(("effects",), render(message), {}))
        call.journal.adjust(test.id, {"effect": index}, (), ())
    elif key.startswith("talent_"):
        index = int(key[7:])
        note = test.history[0].record["talents"][index]
        row = next((r for r in talents.rows(call.tx, call.character) if r["talent_id"] == note["row"]), None)
        if not row or row["used"]:
            return talent_changes.refuse("talent_unavailable")
        if line := talent_changes.use(call, row):
            talent_changes.done(call, [line])
        call.journal.adjust(test.id, {"talent": index}, (), ())
    elif key == "correct":
        if type(number) is not int or abs(number) > SL_LIMIT:
            return Outcome("refused", Msg("option_range", name="added", low=-SL_LIMIT, high=SL_LIMIT))
        call.journal.adjust(test.id, {"typed": number + reconstruct(test).automatic}, (), ())  # the automatic SL stays
    elif key in ("keep", "reverse"):
        version = reconstruct(test).latest_throw
        call.journal.reading(test.id, {"keep": key == "keep"}, (), (), source="same", rereads=version)
    else:
        effect, _, source = key.partition("_")
        if effect not in ("add", "reroll", "burn"):
            return Outcome("refused", "unavailable")
        payments = plan(balance(call.tx, call.character), (source or "burn",), current.result.detail.profile)
        if effect == "burn":
            if type(number) is not int or not 1 <= number <= 100:
                return Outcome("refused", Msg("roll_range"))
            if pending := confirm(call, payments, choice=number):
                return pending
            effect = "choose"
        ids = pay(call, payments, effect, test.id, test.version+1)
        if effect == "add":
            call.journal.adjust(test.id, {"buy": 1}, price(payments), ids)
        else:
            _record(call, test.id, {}, payments, ids, number if effect == "choose" else None)
    return Outcome("done")
