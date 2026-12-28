"""Public checks. Preview and confirmation both read the current sheet under lock."""
from engine.rolling import pool
from engine.table import contracts as c, results
from engine.table.outcomes import refuse
from engine.table.records import Display, Footer, Need, Option, Outcome, Result, Rules, Subject, option_values
from engine.text.i18n import render
from engine.text.post_text import escape_markdown

from eotebot import dice, sheet
from eotebot.content import content


VERSION = 1


def rules_in_force(tx, campaign, character):
    return Rules({}, VERSION)


def check_options(tx=None, character=None):
    return (
        Option("difficulty", render("opt_difficulty"), "choice", None, tuple(content().difficulties)),
        *(Option(key, render("opt_" + key), "number", 0, range=(0, dice.LIMIT)) for key in dice.COUNTS),
        Option("pool", render("opt_pool"), "text", None, conflicts=("difficulty", *dice.COUNTS)),
        Option("reason", render("opt_reason"), "text", None),
    )


def suggest_subjects(tx, text, viewer, place, character, rules, purpose):
    if not character:
        return ()
    trained = sheet.skills(tx, character)
    return tuple(c.Suggestion(key, row["label"], trained[key]["rank"] if key in trained else 0)
                 for key, row in content().skills.items()
                 if text.casefold() in f'{row["label"]} {key}'.casefold())


def plain(text):
    return (isinstance(text, str) and text.strip() and text.isprintable()
            and len(text) <= 60 and "@" not in text)


def resolve_subject(call, text, character, number, purpose):
    if number is not None or not plain(text):
        return refuse("roll_label")
    if not character:
        return Subject("pool", "pool", escape_markdown(text.strip()), None, {})
    if call.authority != "owner":
        return refuse("sheet_owner")
    row = sheet.sheet(call.tx, character)
    if not row["finished"]:
        return refuse("roll_draft")
    data = content()
    for key, skill in data.skills.items():
        if text.strip().casefold() in (key, skill["label"].casefold()):
            stat = skill["characteristic"]
            scores = sheet.scores(call.tx, character)
            if stat not in scores:
                return refuse("sheet_missing", fields=data.characteristics[stat])
            rank = sheet.skills(call.tx, character).get(key, {}).get("rank", 0)
            label = f'{escape_markdown(row["name"])} · {skill["label"]}'
            return Subject("skill", key, label, rank, dict(stat=data.characteristics[stat], score=scores[stat]))
    return refuse("roll_skill")


def start_test(call, subject, options, contest, replaces):
    if contest is not None or replaces is not None:
        return refuse("roll_unsupported")
    subject = resolve_subject(call, subject.key if call.character else call.action.typed_name,
                              call.character, call.action.number, "check")
    if isinstance(subject, Outcome):
        return subject
    specs = {spec.key: spec for spec in check_options()}
    values = option_values(specs, options)
    if values is None:
        return refuse("roll_option")
    for key, spec in specs.items():
        if not spec.accepts(values[key]):
            if key in dice.COUNTS:
                return refuse("roll_count", field=spec.label, limit=dice.LIMIT)
            return refuse("roll_level" if key == "difficulty" else "roll_option")
        if spec.conflict(values):
            return refuse("roll_conflict")
    if values["pool"] is not None and call.character:
        return refuse("roll_conflict")
    if values["pool"] is None and not call.character:
        return refuse("roll_missing")
    data = content()
    difficulty = data.difficulties.get(values["difficulty"])
    if call.character and not difficulty:
        return refuse("roll_level")
    reason = values["reason"]
    if reason is not None and not plain(reason):
        return refuse("roll_label")
    try:
        plan = dice.build(data, subject, values)
    except pool.PoolError as error:
        part = escape_markdown(error.part[:60].replace("@", "＠"))
        if error.limit:
            return refuse("roll_over", limit=error.limit, part=part)
        return refuse("roll_parse", part=part, choices=", ".join(data.labels.values()))
    if len(plan.slots) > dice.LIMIT:
        return refuse("roll_size", limit=dice.LIMIT, n=len(plan.slots))
    labels = dice.labels_for(data, plan, subject, difficulty, escape_markdown(reason) if reason else "")
    if not call.confirmed:
        review = "\n".join([*labels["intro"], *dice.explain(plan.trace, data.labels),
                            render("pool_confirm", n=len(plan.slots))])
        return Outcome("needs", need=Need(("pool",), review, {"content": data.digest}))
    test = call.journal.reserve(subject.key, subject.label)
    record = dice.roll(call, data, plan, labels)
    call.journal.reading(test, record, (), (), source="thrown")
    return Outcome("done")


def read_result(tx, record, now, sides):
    if record.rules_version != VERSION or record.version != 1:
        raise results.UnknownVersion(record)
    entry = record.history[0]
    reading = pool.from_record(entry.record)
    pool.check_draws(reading, entry.throws)
    check = record.character is not None or dice.has_verdict(reading.dice, reading.kinds)
    passed = reading.net["result"] > 0
    if (reading.rules_version != VERSION or reading.rules != dice.RULES or reading.fixed
            or (check and reading.outcome["passed"] is not passed)
            or (not check and reading.outcome["passed"] not in (False, None))):
        raise ValueError("Inconsistent saved check")
    # The journal uses separate boolean flags. Neither applies to a resource roll.
    word = reading.outcome["word"] if check else ""
    return Result(record.id, record.version, check and passed, word, check and not passed, (), reading)


def show_result(tx, position, viewer, place, size):
    test = position.test
    if not test or not position.reads:
        return Display(render("jr_unknown"), 0, (), (), "")
    result = position.result
    reading = result.detail
    labels = reading.labels
    title = f"{test.label} · {result.word}" if result.word else test.label
    intro, totals, spending = labels["intro"][1:], labels["totals"], labels["spending"]
    if not result.word and "result" in totals:
        # Earlier resource posts saved both a verdict warning and a spending reminder.
        totals = {k: totals[k] for k in ("light", "dark") if k in totals}
        intro, spending = intro[1:-1], ""
    net = pool.net_line(reading.net, totals)
    lines = (title + " · " + net,)
    if size != "line":
        lines = (*intro, *dice.explain(reading.trace, labels["kinds"]),
                 *pool.pool_lines(reading.dice, labels["kinds"], labels["symbols"], labels["blank"]),
                 f"**{net}**", spending, f"<@{test.roller}>")
    colour = 0x254963 if not result.word else (0x23704D if result.passed else 0xA9433C)
    return Display(title, colour, lines, (), Footer(number=test.shown))


def offers_for(tx, position, viewer, place, now):
    return ()


def answer(call, about, key, typed):
    return Outcome("refused", "out_of_date")
