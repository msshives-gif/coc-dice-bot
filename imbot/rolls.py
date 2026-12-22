"""Options, first readings and subsequent decisions inside the engine's lock."""
from dataclasses import asdict

from engine.table.records import Offer, Option, Outcome, Version
from engine.table.results import position

from engine.text.i18n import Msg, render

from imbot.content import content
from imbot.history import reconstruct
from imbot.payments import confirm, pay, plan, price
from imbot.rules import PROFILE, Inputs, allowed, can_buy, can_replace
from imbot.sheet import balance
from imbot.subjects import find_name, resolve_subject


KINDS = ("ordinary", "attack", "manifesting")
MODIFIER_LIMIT = 1000
COUNT_LIMIT = 100
SL_LIMIT = 100


def check_options(profile=PROFILE):
    data = content()
    costs = ("buy", "buy_extra")
    selection = () if profile["R18"] else costs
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
    )


def _options(options, profile):
    # pp. 147, 188–189, 220. Opening or answering is the separate contest argument.
    specs = {item.key: item for item in check_options(profile)}
    values = {key: item.default for key, item in specs.items()}
    if options.keys() - values.keys():
        return None
    values.update(options)
    name = values["difficulty"]
    if not isinstance(name, str) or type(values["no_spend"]) is not bool:
        return None
    values["difficulty"] = find_name(content().difficulties, name)
    if not values["difficulty"]:
        return None
    for key in ("modifier", "added", "advantage", "disadvantage", "buy", "buy_extra"):
        low, high = specs[key].range
        if type(values[key]) is not int or not low <= values[key] <= high:
            return Outcome("refused", Msg("option_range", name=key, low=low, high=high))
    choice = values["choose"]
    if choice is not None and (type(choice) is not int or not 1 <= choice <= 100):
        return Outcome("refused", Msg("roll_range"))
    count = values["buy"] + values["buy_extra"]
    for key in ("buy", "buy_extra"):
        for conflict in specs[key].conflicts:
            if values[key] and values[conflict]:
                return Outcome("refused", Msg("option_conflict", first=key, second=conflict))
    if count and not allowed(count, "R11", profile):
        return None
    return values


def _record(call, test, data, payments, ids, choice):
    if choice is None:
        call.dice(2, 10)
    call.journal.reading(test, data, price(payments), ids,
                         source="thrown" if choice is None else "chosen", chosen=choice)


def _session_event(tx, character):
    return tx.execute("SELECT coalesce(max(event_id),0) FROM events WHERE character_id=? AND kind='session'",
                      (character,)).fetchone()[0]


def start_test(call, subject, options, contest, replaces):
    profile = call.rules.values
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
    choice, regular, extra = values["choose"], values["buy"], values["buy_extra"]
    fate = balance(call.tx, call.character)
    if regular or extra or choice is not None:
        if not fate:
            return Outcome("refused", Msg("fate_sheet"))
        if regular and not fate.now and fate.extra:
            return Outcome("refused", Msg("fate_extra_only"))
        if regular > fate.now or extra > fate.extra:
            return Outcome("refused", Msg("fate_short"))
    sources = (("burn",) if choice else ()) + ("now",)*regular + ("extra",)*extra
    try:
        payments = plan(fate, sources, profile)
    except ValueError:
        if choice and not fate.now and fate.extra:
            return Outcome("refused", Msg("burn_extra"))
        return Outcome("refused", Msg("fate_short"))
    if pending := confirm(call, payments, subject=subject, choice=choice):
        return pending
    difficulty = values["difficulty"]
    inputs = Inputs(subject.value, content().difficulties[difficulty], values["modifier"],
                    values["advantage"]+regular+extra, values["disadvantage"],
                    kind or subject.parts.get("kind", "ordinary"), values["no_spend"], difficulty)
    test = call.journal.reserve(subject.key, subject.label)
    ids = pay(call, payments, "choose" if choice else "advantage", test, 1)
    data = {"inputs": asdict(inputs), "typed": values["added"], "profile": profile}
    if call.character:
        data["session_event"] = _session_event(call.tx, call.character)
        data["character"], = call.tx.execute("SELECT name FROM characters WHERE character_id=?",
                                              (call.character,)).fetchone()
    _record(call, test, data, payments, ids, choice)
    if contest == "open":
        call.journal.open_contest(test, call.now + profile["R25"])
    elif contest is not None:
        call.journal.answer_contest(contest, test)
    return Outcome("done")


def offers_for(tx, position, viewer, place, now):
    if not position.test:
        return (Offer((), position.contest.until, position.reads, "answer", render("jr_answer"), "anyone"),)
    test = position.test
    fate = balance(tx, test.character)
    if test.character is not None and fate is None:
        return ()
    profile = position.result.detail.profile
    until = position.last_roll_or_choice_at + profile["R24"]
    reads = position.reads
    result = position.result
    detail = result.detail
    offers = [Offer((), until, reads, "correct", render("offer_correct"), "roller", number=True)]
    if detail.read == "kept":
        offers.append(Offer((), until, reads, "reverse", render("offer_reverse"), "roller"))
    elif detail.read == "reversed" and detail.thrown is not None and detail.number < detail.thrown:
        offers.append(Offer((), until, reads, "keep", render("offer_keep"), "roller"))
    if not fate:
        return tuple(offers)
    if not profile["R27"] and _session_event(tx, test.character) > test.history[0].record.get("session_event", 0):
        return tuple(offers)

    revision, = tx.execute("SELECT revision FROM characters WHERE character_id=?", (test.character,)).fetchone()
    reads += (Version("sheet", test.character, revision),)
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
                offers.append(Offer(cost, until, reads, "reroll_"+source, render("offer_reroll_"+source),
                                    unavailable=unavailable))
            if can_buy(detail, profile):
                offers.append(Offer(cost, until, reads, "add_"+source, render("offer_add_"+source),
                                    unavailable=unavailable))
    if replaceable:
        try:
            burn = plan(fate, ("burn",), profile)
        except ValueError:
            pass
        else:
            offers.append(Offer(price(burn), until, reads, "burn", render("offer_burn"), confirm=True, number=True))
    return tuple(offers)


def answer(call, about, key, typed):
    # The runner requotes before dispatch. An invitation uses start_test directly.
    current = position(call.tx, about, call.now)
    test = current.test
    number = typed.number
    if key == "correct":
        if type(number) is not int or abs(number) > SL_LIMIT:
            return Outcome("refused", Msg("option_range", name="added", low=-SL_LIMIT, high=SL_LIMIT))
        call.journal.adjust(test.id, {"typed": number}, (), ())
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
