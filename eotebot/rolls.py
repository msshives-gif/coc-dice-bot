"""Checks and the session roll. Preview and confirmation both read the current sheet under lock."""
from collections import Counter

from engine.table import campaign_events, pings
from engine.rolling import pool
from engine.table import audience, authority, contracts as c, results, signed, counts
from engine.table.console_text import mention
from engine.table.outcomes import refuse
from engine.table.records import Display, Offer, Footer, Need, Option, Outcome, ReportReading, Result, Rules, Subject, option_values
from engine.text import limits
from engine.text.i18n import render
from engine.text.post_text import escape_typed, split_message

from eotebot import attacks, cards, checks, destiny, dice, encounters, fear, gear, healing, hits, sheet, spending as spends
from eotebot.campaigns import Roster
from eotebot.content import content


VERSION = 1


def rules_in_force(tx, campaign, character):
    return Rules({}, VERSION)


def check_options(tx=None, character=None):
    return (
        Option("difficulty", render("opt_difficulty"), "choice", None, tuple(content().difficulties)),
        Option("adjustments", render("opt_adjustments"), "text", None),
        Option("pool", render("opt_pool"), "text", None, conflicts=("difficulty", "adjustments")),
        Option("destiny", render("opt_destiny"), "toggle", False),
        Option("reason", render("opt_reason"), "text", None),
    )


def suggest_subjects(tx, text, viewer, place, character, rules, purpose):
    if not character:
        return ()
    trained = sheet.skills(tx, character)
    row = sheet.sheet(tx, character)
    if row["variant"] == "minion":
        from eotebot import minions
        for skill in trained.values():
            skill["rank"] = max(0, minions.standing(row) - 1)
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
        return Subject("pool", "pool", escape_typed(text.strip()), None, {})
    if call.authority != "owner" and not (call.authority in audience.gm_roles()
                                          and (call.action.data["options"].get("concealed") or cards.campaign(call.tx, character))):
        return refuse("sheet_owner")
    row = sheet.sheet(call.tx, character)
    if not row["finished"]:
        return refuse("roll_draft")
    data = content()
    level = checks.level_key(call.action.data.get("options", {}).get("difficulty"))
    key = checks.skill_key(text)
    if "fear" in data.difficulties.get(level, {}) and key not in fear.skills():
        return refuse("fear_skill", **fear.words())
    if not key:
        return refuse("roll_skill")
    skill = data.skills[key]
    stat = skill["characteristic"]
    scores = sheet.scores(call.tx, character)
    if stat not in scores:
        return refuse("sheet_missing", fields=data.characteristics[stat])
    rank = sheet.rank(call.tx, character, key)
    if row["variant"] == "minion":
        from eotebot import minions
        if not content().recovery:
            return refuse("recovery_missing")
        if not minions.standing(row):
            return refuse("group_out")
    label = f'{escape_typed(row["name"])} · {skill["label"]}'
    return Subject("skill", key, label, rank, dict(stat=data.characteristics[stat], score=scores[stat]))


def start_test(call, subject, options, contest, replaces):
    if replaces is not None:
        return refuse("roll_unsupported")
    subject = resolve_subject(call, subject.key if call.character else call.action.typed_name,
                              call.character, call.action.number, "check")
    if isinstance(subject, Outcome):
        return subject
    options = dict(options)
    if options == {"session": True}:
        return destiny.session(call, content(), subject)
    for key in ("cid", "linked", "role", "sheet", "seat"):
        options.pop(key, None)  # verified under lock by event_scope
    secret = options.pop("concealed", False)
    victim = options.pop("target", None)
    purpose = options.pop("purpose", None)
    keys = ("encounter", "encounter_post", "treat", "bonus_injury", "bare", "care", "care_page")
    recovery = {k: options.pop(k) for k in keys if k in options}
    if victim and not secret and not options.get("weapon") and call.character and (
            recovery.get("care") or healing.medical(subject.key)):
        if not healing.medical(subject.key):
            return refuse("recovery_missing")
        if options.get("difficulty") is not None:
            return refuse("care_level")
        if contest or any(k in options for k in ("opposition", "opponent")):
            return refuse("care_against")
        purpose = "care"
    if (purpose or recovery) and not content().recovery:
        return refuse("recovery_missing")
    shot = {k: options.pop(k) for k in ("weapon", "distance") if k in options}
    if shot and (secret or contest or not call.character or "weapon" not in shot or
                 options.keys() - {"adjustments", "reason", "destiny"}):
        return refuse("fight_choose")
    terms = {k: options.pop(k) for k in ("opponent", "opposing_skill", "opposition", "training", "helper", "rival")
             if k in options}
    if error := checks.conflict(contest, terms, options.get("difficulty"), options.get("pool"),
                                victim, terms.get("helper"), secret):
        return refuse(error)
    # Older confirmations saved the individual counts. Rebuild them through the same parser.
    if "adjustments" not in options:
        saved = {k: options.pop(k) for k in dice.ADJUSTMENTS if k in options}
        options["adjustments"] = " ".join(f"{count} {k}" for k, count in saved.items() if count)
    if isinstance(options.get("adjustments"), str):
        options["adjustments"] = options["adjustments"].strip() or None
    specs = {spec.key: spec for spec in check_options()}
    values = option_values(specs, options)
    if values is None:
        return refuse("roll_option")
    if values["difficulty"] is not None:
        values["difficulty"] = checks.level_key(values["difficulty"])
        if values["difficulty"] is None:
            return refuse("roll_level")
    for key, spec in specs.items():
        if not spec.accepts(values[key]):
            return refuse("roll_level" if key == "difficulty" else "roll_option")
        if spec.conflict(values):
            return refuse("roll_conflict")
    if values["pool"] is not None and call.character:
        return refuse("roll_conflict")
    if values["pool"] is None and not call.character:
        return refuse("roll_missing")
    data = content()
    level = data.difficulties.get(values["difficulty"], {})
    afraid = "fear" in level
    if afraid and contest:
        return refuse("fear_contest")
    changes = values["adjustments"]
    if afraid:
        values["fear_upgrades"] = level["upgrades"]
        if changes and changes.split()[0].casefold() in ("stagger", "sta"):
            values["stagger"] = True
            rest = changes.split(maxsplit=1)
            changes = rest[1] if len(rest) > 1 else None
    if terms.get("helper") and changes:
        word, *rest = changes.split(maxsplit=1)
        if word.casefold() in ("rank", "ran", "characteristic", "cha"):
            values["contribution"] = word.casefold()[:3]
            changes = rest[0] if rest else None
    try:
        values.update(dice.adjustments(changes))
    except ValueError:
        return refuse("roll_adjustments", limit=dice.LIMIT, choices=dice.adjustment_list())
    group = checks.prepare(call, subject, terms, values, contest, victim)
    attack = attacks.prepare(call, group, shot, values) if shot else None
    plan_data = None
    if purpose in ("initiative", "recover"):
        plan_data = encounters.prepare(call, group, values, purpose, recovery["encounter"], recovery.get("encounter_post"))
    elif purpose in ("care", "week"):
        plan_data = healing.prepare(call, group, values, purpose, recovery)
    owner = None
    made = call.character and cards.campaign(call.tx, call.character)
    if made and sheet.sheet(call.tx, call.character)["variant"] == "minion":
        group.notes.append(render("group_roll", rank=subject.value))
    if secret and call.character and not made:
        roster = Roster(call.tx)
        owner = roster.player(call.campaign, call.character)
        # A first membership has no revision, including on older prompts.
        if (revision := roster.membership_revision(call.campaign, owner)) is not None:
            group.revisions["owner_seat"] = revision
    subject = group.subject
    difficulty = data.difficulties.get(values["difficulty"])
    if call.character and not difficulty and "negative" not in values:
        return refuse("roll_level")
    if data.gear and call.character and not made and subject.kind == "skill":
        values["load"] = gear.penalty(call.tx, call.character, subject.key)
        if values["load"] > 2 * dice.LIMIT:
            return refuse("gear_heavy")
        group.revisions["carrying"] = data.gear["digest"]
    reason = values["reason"]
    if reason is not None and not plain(reason):
        return refuse("roll_label")
    try:
        plan = dice.build(data, subject, values)
    except pool.PoolError as error:
        part = escape_typed(error.part[:60].replace("@", "＠"))
        if error.limit:
            return refuse("roll_over", limit=error.limit, part=part)
        return refuse("roll_parse", part=part, choices=dice.die_list(data.labels))
    check = bool(call.character) or dice.has_verdict(plan.slots, data.kinds)
    quote = destiny.quote(call, values["destiny"], difficulty and difficulty["impossible"],
                          group.target, check, concealed=secret, untargeted=plan_data is not None)
    if isinstance(quote, Outcome):
        # A refused re-quote still needs its actionable reason on the old Confirm.
        raise authority.Cancel(quote)
    before = plan
    if quote and quote.upgrades:
        plan = dice.build(data, subject, values, quote.upgrades)
    if len(plan.slots) > dice.LIMIT:
        return refuse("roll_size", limit=dice.LIMIT, n=len(plan.slots))
    labels = dice.labels_for(data, plan, subject, difficulty, escape_typed(reason) if reason else "")
    labels["intro"].extend(group.notes)
    if not secret and not afraid and not plan_data and call.character and subject.kind == "skill":
        combat = spends.mark(call, group, attack)
        if combat:
            labels["combat_check"] = combat
            if data.spending and not attack:
                labels["spending"] = render("spend_help")
    if contest:
        labels["level"] = difficulty
    participants = tuple(dict.fromkeys((*group.users, *(quote.holders if quote else ()))))
    if secret:
        # The seat follows its sheet. A spent reservation still belongs to its signer.
        labels["reveal"] = list(dict.fromkeys((*participants, *([owner] if owner else []))))
        others = [terms[k] for k in ("opponent", "helper") if terms.get(k)]
        if others or quote and quote.holders:
            labels["reveal_roles"] = dict(characters=others, holders=list(quote.holders) if quote else [])
    if contest in ("open", "named") and participants:
        labels["recipients"] = list(participants)
    if quote and quote.lines:
        labels["intro"].extend((*quote.lines, destiny.summary(quote.before, quote.after)))
    if participants:
        labels["users"] = " ".join(map(mention, participants))
    if made and afraid:
        labels["intro"].append(render("fight_card_fear"))
    if not call.confirmed:
        lines = list(labels["intro"])
        if (call.character and not made and not data.gear and subject.kind == "skill"
                and gear.has_load(call.tx, call.character)):
            lines.append(render("gear_recorded"))
        if afraid:
            details = fear.preview(sheet.sheet(call.tx, call.character), plan, group, values.get("stagger"), secret or bool(made))
            if details is None:
                return refuse("fear_limit")
            lines.extend(details)
        if quote and quote.pending:
            lines.append(render("dest_pending"))
        if quote and quote.lines:
            lines.append(render("dest_pools", old=describe(before, data), new=describe(plan, data)))
        lines.extend(dice.explain(plan.trace, data.labels))
        lines.append(render("secret_confirm" if secret else "pool_confirm", n=len(plan.slots)))
        review = "\n".join(lines)
        need = (counts.preview(review, quote.before, content=data.digest, **group.revisions) if quote
                else Need(("pool",), review, {"content": data.digest, **group.revisions}))
        return Outcome("needs", need=need)
    test = call.journal.reserve("secret" if secret else subject.key, render("secret_title") if secret else subject.label,
                                visibility="concealed" if secret else "public")
    record = dice.roll(call, data, plan, labels, attacks.automatic(attack))
    cost = 0
    if attack:
        attacks.resolve(record, attack)
    if afraid:
        row = sheet.sheet(call.tx, call.character)
        cost = fear.resolve(record, values.get("stagger"), secret or bool(made), row)
    if plan_data:
        healing.resolve(call, record, plan_data, test)
        if plan_data.get("pending") and plan_data["variant"] == "eote":
            patient = sheet.sheet(call.tx, plan_data["target"])["owner"]
            participants = tuple(dict.fromkeys((*participants, patient)))
            record["labels"]["users"] = " ".join(map(mention, participants))
    version = call.journal.reading(test, record, (), (), source="thrown")
    if plan_data:
        healing.finish(call, test, version, plan_data)
    if cost:
        fear.apply(call, test, version, row["strain"], cost)
    if contest in ("open", "named"):
        call.journal.open_contest(test, call.now + checks.WINDOW, sheet=terms.get("rival"))
    elif isinstance(contest, int):
        call.journal.answer_contest(contest, test)
    if quote:
        quote.apply(call)
    if secret:
        text = render("secret_notice", name=f"{mention(owner)} · #{call.character}" if owner else render("dest_gm"))
        if quote and quote.lines:
            text += "\n" + "\n".join((*quote.lines, destiny.summary(quote.before, quote.after)))
        call.journal.event("secret_test", call.character, lines=(signed.notice(text),))
        return signed.delivered(call)
    request = None
    if plan_data and plan_data.get("pending") and plan_data["variant"] in cards.KINDS:
        if not audience.is_gm(call.tx, call.campaign, call.actor):
            request = call.campaign
    if attack and attack.get("loss") and attack["variant"] in cards.KINDS:
        if not audience.is_gm(call.tx, call.campaign, call.actor):
            request = call.campaign
    return Outcome("done", notify=pings.recipients(call.actor, tx=call.tx, waiting=participants, request=request))


def reveal_notify(tx, position):
    if not position.reads:
        return ()
    labels = position.result.detail.labels
    if "reveal" not in labels:
        return ()
    test = position.test
    if roles := labels.get("reveal_roles"):
        others = pings.recipients(None, tx=tx, invited=roles["characters"])
        people = (*others, *roles["holders"])
    else:
        # Earlier readings recorded the acting owner last and other players by account only.
        accounts = labels["reveal"][:-1] if test.character else labels["reveal"]
        # Recover the seat at the roll, never a different character the user joined with later.
        people = []
        for user in accounts:
            seat = tx.execute("""
                SELECT seat.character_id FROM tests t JOIN events roll USING(request)
                JOIN events seat ON seat.campaign_id=t.campaign_id AND seat.event_id<roll.event_id
                WHERE t.test_id=? AND roll.kind='secret_test' AND seat.kind IN (?, 'sheet.transfer')
                  AND json_extract(seat.lines,'$[0].new')=?
                ORDER BY seat.event_id DESC LIMIT 1
            """, (test.id, campaign_events.JOIN, user)).fetchone()
            if seat:
                people.extend(pings.recipients(None, tx=tx, invited=(seat[0],)))
            else:
                people.append(user)
    return pings.recipients(None, tx=tx, waiting=people, invited=(test.character,))


def describe(plan, data):
    return ", ".join(f"{n} {label}" for label, n in Counter(data.labels[s.kind] for s in plan.slots).items()) or "—"


def read_result(tx, record, now, sides):
    if sides[0] is not None:
        return checks.compare(record, sides)
    treatment = healing.reading(record)
    if record.rules_version != VERSION or (record.version != 1 and not (hits.attack(record) or treatment)):
        raise results.UnknownVersion(record)
    entry = record.history[0]
    reading = pool.from_record(entry.record)
    pool.check_draws(reading, entry.throws)
    if record.version > 1:
        if treatment:
            if (record.version != 2 or not treatment.get("pending") or record.history[1].kind != "adjust"
                    or record.history[1].record.get("key") not in healing.KEYS or record.history[1].throws):
                raise ValueError("Invalid treatment decision")
        else:
            hits.validate(record)
    check = record.character is not None or dice.has_verdict(reading.dice, reading.kinds)
    passed = reading.net["result"] > 0
    if (reading.rules_version != VERSION or reading.rules != dice.RULES
            or reading.fixed != attacks.automatic(reading.labels.get("attack"))
            or (check and reading.outcome["passed"] is not passed)
            or (not check and reading.outcome["passed"] not in (False, None))):
        raise ValueError("Inconsistent saved check")
    # The journal uses separate boolean flags. Neither applies to a resource roll.
    word = reading.outcome["word"] if check else ""
    return Result(record.id, record.version, check and passed, word, check and not passed, (), reading)


def report_reading(tx, test, result, viewer):
    # The card shows symbols, never face indices, die names supplied by a user or raw draw records.
    faces = []
    for die in result.detail.dice:
        if any(key not in dice.SYMBOLS or type(n) is not int for key, n in die.symbols):
            return None
        faces.append(" + ".join(f"{n} {key}" for key, n in die.symbols) or "blank")
    throws = tuple(d for e in test.history[1:] for d in e.throws)
    return ReportReading(dice=throws, verdict=result.passed if result.word else None, symbols=tuple(faces))


def show_result(tx, position, viewer, place, size):
    if not position.test and position.reads and position.comparison:
        pair = position.comparison
        title = render("match_title", n=pair.contest)
        lines = [checks.verdict(pair)]
        users, details = [], []
        for test, result in zip(position.histories, pair.sides):
            card = single(test, result, size, joined=True, tx=tx, now=position.now)
            lines.append(f"**#{test.shown} · {card.title}**")
            lines.extend(card.lines)
            details.extend(card.fields)
            if card.content:
                users.extend(card.content.split())
        # The engine pages notes beside the card if even the full embed would overflow.
        room = limits.EMBED_TOTAL - len(title) - len("\n".join(lines))
        fields, notes = [], []
        for heading, part in details:
            room -= len(heading) + len(part)
            if room >= 0:
                fields.append((heading, part))
            else:
                notes.append(f"**{heading}**\n{part}")
        return Display(title, 0x254963, tuple(lines), tuple(fields), "",
                       content=" ".join(dict.fromkeys(users)) or None, notes=tuple(notes))
    test = position.test
    if not test or not position.reads:
        return Display(render("jr_unknown"), 0, (), (), "")
    private = place == "private" and test.campaign and audience.is_gm(tx, test.campaign, viewer.user)
    return single(test, position.result, size, private=private, tx=tx, now=position.now)


def single(test, result, size, *, joined=False, private=False, tx=None, now=None):
    reading = result.detail
    labels = reading.labels
    name = labels["intro"][0] if test.visibility == "concealed" else test.label
    title = f"{name} · {result.word}" if result.word else name
    intro, totals, spending = labels["intro"][1:], labels["totals"], labels["spending"]
    if not result.word and "result" in totals:
        # Earlier resource posts saved both a verdict warning and a spending reminder.
        totals = {k: totals[k] for k in ("light", "dark") if k in totals}
        intro, spending = intro[1:-1], ""
    net = pool.net_line(reading.net, totals)
    summary = f"**{net}**"
    fields = ()
    lines = (summary if joined else title + " · " + net,)
    if size != "line":
        body = (*intro, *dice.explain(reading.trace, labels["kinds"]),
                *pool.pool_lines(reading.dice, labels["kinds"], labels["symbols"], labels["blank"]))
        if attack := labels.get("attack"):
            old = render("fight_pending", count=attack.get("triggers", 0))
            spending = "\n".join(line for line in spending.splitlines() if line != old)
        tail = (spending, *hits.describe(tx, test, private, now), *healing.describe(tx, test, private),
                *spends.describe(tx, test, now), mention(test.roller))
        if test.visibility == "concealed":
            tail = (*tail, render("secret_final"))
        lines = (*body, summary, *tail)
        if joined or len("\n".join(lines)) > limits.DESCRIPTION:
            lines = (summary,)
            parts = split_message("\n".join((*body, *tail)), limits.FIELD_VALUE)
            fields = tuple((f"#{test.shown}", part) for part in parts)
    colour = 0x254963 if not result.word else (0x23704D if result.passed else 0xA9433C)
    return Display(title, colour, lines, fields, Footer(number=test.shown), content=labels.get("users"))


def offers_for(tx, position, viewer, place, now):
    if not position.test and position.contest and position.contest.state == "open":
        return (Offer((), position.contest.until, position.reads, "answer", render("match_button"), "anyone"),)
    if position.test and healing.reading(position.test):
        return tuple(healing.offers(tx, position))
    return tuple(hits.offers(tx, position)) if position.test else ()


def answer(call, about, key, typed):
    if key in healing.KEYS:
        return healing.answer(call, about, key)
    return hits.answer(call, about, key)
