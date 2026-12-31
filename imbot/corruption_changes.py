"""A person's choice advances one part of the track, under the sheet write lock."""
from dataclasses import dataclass

from engine.table import shown_ids
from engine.table import audience, contracts, results
from engine.table.journal import Line, closed
from engine.table.outcomes import refuse as refused
from engine.table.records import Need, Outcome, Version
from engine.text.i18n import render
from engine.text.post_text import escape_markdown
from imbot import combatants, corruption, payments, talents
from imbot.content import content
from imbot.wound_changes import AMOUNT_LIMIT
from imbot.wound_text import sheet_name


APPLY_REASON = "corruption_apply"


def _write(call, track, text, row=None, *, public=None, causes=(), reason="", closing_campaign=None, follows=None):
    if call.action.kind not in ("archive", "delete"):
        payments.revise(call.tx, call.character)
    body = "\n".join(text)
    public = public or render("corr_updated")
    if call.authority == "owner":
        name = sheet_name(call.tx, call.character)
        body = render("corr_owner", name=name, change=body)
        public = render("corr_owner", name=name, change=public)
    event = call.journal.event("corruption", call.character, causes=causes, reason=reason, follows=follows,
                               closing_campaign=closing_campaign, lines=(Line("corruption", None, body, public, row),))
    if track.pending.get("stage") == "exposure":
        # A resistance test and its discard change the latest event, but keep the same offer.
        track.pending.setdefault("event", event)
    track.save(call.tx, call.character)
    return Outcome("done", redraw=(f"sheet:{call.character}",) + ((f"row:{row}",) if row else ()))


def _gain(track, amount, text, *, loss=False):
    old = track.total
    track.gain(amount)
    actual = track.total - old
    text.append(render("corr_loss" if loss or amount < 0 else "corr_gain",
                       old=old, new=track.total, amount=abs(actual)))
    if amount > 0 and actual > amount:
        text.append(render("corr_extra", extra=actual-amount))


def adjust_grants(track, before, after, text, conversion=False):
    """Record each grant once, including its original extra. Undo only the part still available."""
    previous, current = corruption.awards(before), corruption.awards(after)
    protected = track.has("protected")
    track.held, track.grants = after, corruption.grant(after)
    if track.owed and not protected and track.has("protected"):
        # Keep the unpaid check with the reversible grants, across restarts.
        if track.due:
            text.append(render("corr_paused"))
        track.takings["suspended"] = True
        track.owed = False
    elif protected and not track.has("protected") and track.takings.pop("suspended", False):
        track.owed = True
    for key, amount in previous.items():
        if key not in current:
            paid = track.takings.get(key, amount)
            old = track.total
            if not conversion:
                _gain(track, -paid, text, loss=True)
            track.takings[key] = old - track.total
    for key, amount in current.items():
        if key in previous:
            continue
        old = track.total
        if conversion:
            track.takings[key] = 0
        elif key in track.takings:
            track.total += track.takings[key]
            text.append(render("corr_corrected", old=old, new=track.total))
        else:
            _gain(track, amount, text)
            track.takings[key] = track.total - old


def _pair(call, track, row, text, *, remove):
    """Only the ID we wrote, still matching its original fields, belongs to us."""
    key = "pair:"+corruption.taking(row)
    pair = track.takings.setdefault(key, {"rolled": row["rolled"]})
    if "rows" not in pair:
        if not content().corruption or remove:
            return
        entries = list(track.originals([row]))
        pair["rows"] = [dict(row=_insert(call, entry), entry=entry) for entry in entries]
    else:
        held = {r[0]: r for r in track.entries}
        known = {corruption.canonical(r[2]) for r in track.entries}
        for saved in pair["rows"]:
            current = held.get(saved["row"])
            entry = saved["entry"]
            name = corruption.canonical(entry[1])
            if remove and current:
                label = escape_markdown(current[2])
                if list(current[1:]) != entry:
                    text.append(render("corr_pair_kept", name=label))
                    continue
                call.tx.execute("DELETE FROM im_afflictions WHERE character_id=? AND affliction_id=?",
                                (call.character, saved["row"]))
                saved["row"] = None
                text.append(render("corr_removed", name=label))
            elif not remove and not current:
                if name in known:
                    text.append(render("corr_already", name=escape_markdown(entry[1])))
                    continue
                saved["row"] = _insert(call, entry)
                known.add(name)
                text.append(render("corr_pair_back", name=escape_markdown(entry[1])))
    track.entries = corruption.rows(call.tx, call.character)


def save_pairs(call, track):
    for row in track.held:
        if talents.effects(row).get("mutate"):
            _pair(call, track, row, [], remove=False)


def grants(call, before, after, lines, *, conversion):
    # Guide pp. 64–66. Drafts derive their grants and pairs until handover, so Redo can discard them.
    if call.tx.execute("SELECT 1 FROM im_creation WHERE character_id=? AND handed=0",
                       (call.character,)).fetchone():
        return
    track = corruption.read(call.tx, call.character, held=before)
    text = []
    removed = [r for r in before if r not in after and talents.effects(r).get("mutate")]
    added = [r for r in after if r not in before and talents.effects(r).get("mutate")]
    for row in removed:
        _pair(call, track, row, text, remove=True)
    owed = track.owed
    adjust_grants(track, before, after, text, conversion)
    for row in added:
        _pair(call, track, row, text, remove=False)
    if removed or added:
        text.extend(track.counts())
    if text or owed != track.owed or conversion and corruption.awards(before) != corruption.awards(after):
        track.save(call.tx, call.character)
        for line in (*text, *track.status()):
            lines.append(Line("talent_warning", None, line))


def _entry(kind, row):
    return [kind, row["name"], row["summary"], row.get("extra", 0)]


def _describe(entry):
    kind, name, summary, _ = entry
    return render("corr_written", kind=render("corr_"+kind), name=escape_markdown(name),
                  summary=escape_markdown(summary))


def _insert(call, entry):
    return call.tx.execute("INSERT INTO im_afflictions(character_id,kind,name,summary,extra) VALUES (?,?,?,?,?)",
                           (call.character, *entry)).lastrowid


def _tables():
    cfg = content().corruption or {}
    for kind, key in zip(corruption.KINDS, ("mutations", "malignancies")):
        for row in cfg.get(key, ()):
            yield kind, row


def manual(call, change):
    if combatants.card(call.tx, call.character):
        return refused("corr_denied")
    if why := corruption.busy(call.tx, call.character):
        return Outcome("refused", why)
    track = corruption.read(call.tx, call.character)
    if change.kind == "remove":
        number = change.data["row"]
    elif change.kind == "edit" and change.fields and len({e.row for e in change.fields}) == 1:
        number = change.fields[0].row
    else:
        return refused("sheet_invalid")
    old = next((r for r in track.entries if r[0] == number), None)
    if number is not None and not old:
        return refused("corr_late")
    if change.kind == "remove" and old:
        if call.authority == "owner" and not call.confirmed:
            return Outcome("needs", need=Need(("remove",), render("corr_remove", name=escape_markdown(old[2])),
                                              {"row": number}))
        call.tx.execute("DELETE FROM im_afflictions WHERE affliction_id=? AND character_id=?", (number, call.character))
        text = render("corr_removed", name=escape_markdown(old[2]))
        number = None
    else:
        values = dict(zip(corruption.FIELDS, old[1:4] if old else ("", "", "")))
        for edit in change.fields:
            if edit.key not in values or edit.op not in ("set", "clear"):
                return refused("sheet_invalid")
            values[edit.key] = str(edit.value or "").strip() if edit.op == "set" else ""
        kind, name, summary = values.values()
        kind = kind.casefold()
        if kind not in corruption.KINDS or not name or len(name) > 60 or not (name+summary).isprintable():
            return refused("corr_invalid")
        key = corruption.canonical(name)
        if any(corruption.canonical(r[2]) == key and (number is None or r[0] != number)
               for r in track.all_entries()):
            return refused("corr_dup")
        extra = old[4] if old and corruption.canonical(old[2]) == key else 0
        if match := corruption.chart().get(key):
            table, name, default, extra = match
            if table != kind:
                return refused("corr_invalid")
            summary = summary or default
        if not summary or len(summary) > 300:
            return refused("corr_invalid")
        entry = (kind, name, summary, extra)
        text = _describe(entry)
        if old:
            call.tx.execute("UPDATE im_afflictions SET kind=?,name=?,summary=?,extra=? "
                            "WHERE affliction_id=? AND character_id=?", (*entry, number, call.character))
            text = render("corr_edited", old=escape_markdown(old[2]), entry=text)
        else:
            number = _insert(call, entry)
    track.entries = corruption.rows(call.tx, call.character)
    return _write(call, track, [text, *track.counts(), render("corr_manual")], number, public=render("corr_row_change"))


def gm_row(call, data):
    number = data.get("row")
    values = dict(zip(corruption.FIELDS, (data.get("kind"), data.get("name"), data.get("summary"))))
    edits = tuple(contracts.Edit(k, "set", v, number) for k, v in values.items() if v is not None)
    if not edits and not number:
        return refused("corr_invalid")
    return manual(call, contracts.Change("edit" if edits else "remove", call.character, edits, "", {"row": number}))


def options(track):
    cfg = content().corruption
    stage = track.pending.get("stage")
    if track.test:
        if track.can_apply:
            yield "apply", render("corr_apply")
        yield "discard", render("corr_discard")
    elif stage == "keep":
        yield "accept", render("corr_accept")
        if track.pending["burn"]:
            yield "burn", render("corr_burn")
    elif stage == "loss_choice":
        yield "stands", render("corr_stands")
        yield "waive", render("corr_waive")
    elif stage == "draw":
        if cfg and "held" not in track.pending:
            if not track.pending.get("roll_table"):
                yield "roll_table", render("corr_roll_table")
            if track.paired and not track.pending.get("pair"):
                yield "pair", render("corr_pair")
        yield "manual_done", render("corr_manual_done")
    elif stage == "exposure" or track.due:
        if cfg and not track.immune and (stage or track.threshold is not None):
            for i, skill in enumerate(cfg["skills"]):
                yield str(i), render("corr_resist" if stage else "corr_test", skill=skill)
            if stage and cfg.get("special"):
                yield "spec", render("corr_resist", skill=cfg["skills"][1]+" ("+cfg["special"]+")")
        if stage:
            yield "take", render("corr_take")
            yield "cancel", render("corr_cancel")
        else:
            yield "hand_pass", render("corr_hand_pass")
            if track.threshold is not None:
                yield "hand_fail", render("corr_hand_fail")
            yield "dismiss", render("corr_dismiss")


TEST_KEYS = ("0", "1", "spec")


def subject_key(key):
    cfg = content().corruption
    if key == "spec":
        return cfg["skills"][1]+" ("+cfg["special"]+")"
    return "skill:"+cfg["skills"][int(key)]


def prepare(call, params):
    """Validate the choice inside the same lock as the ordinary throw."""
    key = params["corruption"]
    if (not call.character or call.action.contest is not None or key not in TEST_KEYS
            or combatants.card(call.tx, call.character)):
        return refused("corr_denied")
    track = corruption.read(call.tx, call.character)
    if key not in dict(options(track)) or call.action.data["subject"] != subject_key(key):
        return refused("corr_late")
    values = {k: v for k, v in params.items() if k != "corruption"}
    if values.keys() - {"buy", "buy_extra", "choose", "advantage", "disadvantage", "added"}:
        return refused("corr_invalid")
    values["modifier"] = track.pending.get("modifier", 0)
    return track, values


def bonus_notes(track, data):
    cfg = content().corruption
    # Core pp. 112, 221, 224 and guide p. 65. Replace generic hooks before
    # applying resistance once per talent, only on exposure.
    keys = [key for key in ("advantage", "bonus") if track.has(key)]
    if not keys:
        return
    rows = [r for r in track.held if r["entry"] in {cfg[k] for k in keys}]
    ids = {r["talent_id"] for r in rows}
    notes = data.get("talents", ())
    data["typed"] -= talents.automatic(n for n in notes if n["row"] in ids)
    data["talents"] = [n for n in notes if n["row"] not in ids]
    if track.pending.get("stage") != "exposure":
        # Keep a single private, non-actionable note on the original roll.
        data["talents"].append(dict(row=rows[0]["talent_id"], name=render("corr_threshold"),
                                    sl=0, text=render("corr_exposure_only"), auto=False))
        return
    for key in keys:
        row = next(r for r in rows if r["entry"] == cfg[key])
        sl = cfg["sl"] if key == "bonus" else 0
        if key == "advantage":
            data["inputs"]["advantage"] += 1
        data["typed"] += sl
        data["talents"].append(dict(row=row["talent_id"], name=talents.label(row), sl=sl,
                                    text=render("corr_sl", sl=sl) if sl else render("corr_advantage"),
                                    auto=True))


def started(call, track, test):
    opening = offer_event(call.tx, call.character, track)
    if track.pending and "event" not in track.pending:
        # Keep a reopened legacy offer attached to the event its posted copies used.
        track.pending["event"] = opening
    track.test = test
    track.shown = shown_ids.shown(call.tx, test)
    return _write(call, track, [render("corr_wait_roll", id=track.shown)],
                  follows=None if track.pending else opening)


def _draw(call, track, paired, text):
    # Core pp. 222–224 and guide p. 66. Never let the duplicate rule spin inside a write lock.
    cfg = content().corruption
    known = {corruption.canonical(row[2]) for row in track.all_entries()}
    lookup = corruption.chart()
    if paired:
        tables = []
        for side in ("positive", "negative"):
            table = []
            for item in content().talents.mutations:
                name = corruption.canonical(item[side])
                if name not in lookup:
                    return False
                table.append((item["max"], lookup[name]))
            tables.append(table)
    else:
        die, = call.dice(1, 10)
        kind = corruption.KINDS[die % 2]
        text.append(render("corr_branch", roll=die, kind=render("corr_"+kind)))
        tables = [[(row["max"], _entry(k, row)) for k, row in _tables() if k == kind]]
    selected = []
    for table in tables:
        if not any(corruption.canonical(entry[1]) not in known for _, entry in table):
            return False
        for _ in range(50):
            roll, = call.dice(1, 100)
            entry = next(e for end, e in table if roll <= end)
            name = corruption.canonical(entry[1])
            duplicate = name in known
            text.append(render("corr_reroll" if duplicate else "corr_result",
                               roll=roll, name=escape_markdown(entry[1])))
            if not duplicate:
                selected.append(entry)
                known.add(name)
                break
        else:
            return False
    track.pending.update(stage="keep", entries=selected,
                         burn=cfg["burn"] if not paired and selected[0][0] == "mutation" else "")
    return True


def _accept(call, track, text):
    for entry in track.pending["entries"]:
        if any(corruption.canonical(row[2]) == corruption.canonical(entry[1]) for row in track.all_entries()):
            text.append(render("corr_already", name=escape_markdown(entry[1])))
            continue
        _insert(call, entry)
        text.append(_describe(entry))
    track.entries = corruption.rows(call.tx, call.character)
    track.pending = {}
    text.extend((*track.counts(), render("corr_manual")))


def burn(call, data):
    # This choice spends the owner's Fate, with the usual confirmation (core p. 220).
    track = corruption.read(call.tx, call.character)
    if call.authority != "owner" or "burn" not in dict(options(track)) or data.get("pending") != track.pending:
        return refused("corr_late")
    use = content().uses.get(track.pending["burn"])
    if not use or use["cost"] != "burn":
        return refused("corr_absent")
    result = payments.other_use(call, use, "burn")
    if result.status != "done":
        return result
    amount = track.pending["loss"]
    track.total += amount
    track.pending = {}
    return _write(call, track, [render("corr_restored", amount=amount), track.line(), *track.status()])


def _resolve(call, track, key, text, level):
    pending = track.pending
    if key == "cancel":
        track.pending = {}
        text.append(render("corr_cancelled"))
    elif key == "dismiss":
        track.owed = False
        text.append(render("corr_dismissed"))
    elif key == "discard":
        text.append(render("corr_discarded"))
    elif key == "accept":
        _accept(call, track, text)
    elif key == "manual_done":
        if "held" in pending:
            pending["stage"] = "loss_choice"
            text.append(render("corr_settled"))
        else:
            track.pending = {}
            text.append(render("corr_settled"))
    elif key in ("stands", "waive"):
        if key == "stands":
            _gain(track, -pending["held"], text, loss=True)
        else:
            text.append(render("corr_waive"))
        track.pending = {}
    elif key in ("roll_table", "pair"):
        if not _draw(call, track, key == "pair", text):
            pending[key] = True
            text.append(render("corr_exhausted"))
    elif pending:
        # Core p. 221. Success can cancel the whole gain. Failure never increases it.
        reduction = max(0, level.score) if level and level.passed else 0
        _gain(track, max(0, pending["amount"] - reduction), text)
        track.pending = {}
    else:
        track.owed = False
        if key == "hand_pass" or level and level.passed:
            text.append(render("corr_safe"))
        else:
            if key == "hand_fail":
                text.append(render("corr_hand_fail"))
            loss = track.limits["malignancy"]
            if track.has("protected"):
                track.pending = dict(stage="draw", held=loss)
            else:
                old = track.total
                _gain(track, -loss, text, loss=True)
                track.pending = dict(stage="draw", loss=old - track.total)


def details(track):
    if track.pending.get("stage") == "exposure":
        yield render("corr_pending_amount", **track.pending)
    if "pair" in dict(options(track)):
        yield render("corr_alt")
    if track.pending.get("burn"):
        yield render("corr_owner_burn")
    if "held" in track.pending:
        yield render("corr_held", amount=track.pending["held"])
    if not track.pending and track.due:
        yield render("corr_hand_ask")
    yield track.line()
    yield from track.status()


def settled(tx, sheet, choice, test):
    if choice == "accept":
        track = corruption.read(tx, sheet)
        if not (track.pending or track.due or track.test):
            return "corr_done"
    elif choice == "apply" and test:
        shown = shown_ids.shown(tx, test)
        for cause in closed(tx, test):
            if cause.reason == APPLY_REASON:
                if tx.execute("SELECT 1 FROM events WHERE event_id=? AND character_id=? AND kind='corruption'",
                              (cause.event, sheet)).fetchone():
                    return "corr_applied"
                continue
            # For an old Apply with no reason, closed() returns the event kind.
            # Discard and correction also close tests but never wrote the final reading.
            if cause.reason != "corruption":
                continue
            row = tx.execute("SELECT json_extract(lines, '$[0].new') FROM events "
                             "WHERE event_id=? AND character_id=? AND kind='corruption' AND reason=''",
                             (cause.event, sheet)).fetchone()
            if not row or not row[0]:
                continue
            prefix, _, suffix = render("corr_final", id=shown, sl="{sl}").partition("{sl}")
            # The owner's sheet name can contain the prefix. Require the ending too.
            first = row[0].partition("\n")[0]
            if prefix in first and first.endswith(suffix):
                return "corr_applied"


@dataclass(frozen=True)
class Retired:
    event: int | None
    test: int | None


def offer_event(tx, character, track):
    if event := track.pending.get("event"):
        return event
    if track.test or track.pending.get("stage") == "exposure" or (track.due and not track.pending):
        # A threshold is a debt, not a pending exposure. Its start and discard
        # point back to the offer. Restoring after retirement opens a new offer.
        # A copy can inherit a due track, and a talent can create one.
        # Neither supplies a Corruption event. Leave the offer unlinked
        # until its first Corruption write, even if other events exist.
        row = tx.execute("""
            SELECT coalesce(opening.event_id, e.event_id)
            FROM events e LEFT JOIN events opening ON e.reason='' AND opening.event_id=e.follows
                AND opening.character_id=e.character_id AND opening.kind='corruption'
            WHERE e.character_id=? AND e.kind='corruption' ORDER BY e.event_id DESC LIMIT 1
        """, (character,)).fetchone()
        return row and row[0]


def retirement(tx, character):
    from functools import partial
    from engine.table.housekeeping import Closure
    from engine.text.i18n import Msg

    if not corruption.busy(tx, character):
        return
    track = corruption.read(tx, character)
    stage = track.pending.get("stage")
    test = results.recorded_test(tx, track.test) if track.test else None
    if stage not in (None, "exposure") or (test and closed(tx, test.id)):
        yield Msg("retire_corr_first", decision=corruption.decision(track.pending, track.shown))
        return
    row = tx.execute("SELECT event_id,campaign_id FROM events WHERE kind='corruption' AND character_id=? "
                     "ORDER BY event_id DESC LIMIT 1", (character,)).fetchone()
    campaign = (test and test.campaign) or (row and row[1])
    key = (row and row[0], stage, track.test, test and test.version)
    event = offer_event(tx, character, track)
    yield Closure(f"corruption:{key}", Msg("retire_corruption"), campaign,
                  finish=partial(_cancel_retired, track, test, campaign, event), refresh=Retired(event, track.test))


def _cancel_retired(track, test, campaign, event, tx, actor, why, call):
    text, causes = [], ()
    if test:
        causes = (Version("test", test.id, test.version),)
        track.test = None
        _resolve(call, track, "discard", text, None)
    if track.pending:
        _resolve(call, track, "cancel", text, None)
    _write(call, track, text, causes=causes, reason=why, closing_campaign=campaign, follows=event)


def make(call, data):
    if combatants.card(call.tx, call.character):
        return refused("corr_denied")
    track = corruption.read(call.tx, call.character)
    amount, key = data.get("amount"), data.get("choice")
    text, causes, public, follows = [], (), None, None
    if data.get("manual"):
        return gm_row(call, data)
    if key:
        if key in (*TEST_KEYS, "burn") or key not in dict(options(track)):
            return refused("corr_late")
        level = None
        if track.test:
            test = results.recorded_test(call.tx, track.test)
            if (not test or test.character != call.character or closed(call.tx, test.id)
                    or (test.id, test.version) != (data.get("test"), data.get("version"))):
                return refused("corr_late")
            if key == "apply":
                level = results.position(call.tx, results.About("test", test.id), call.now).result.detail.final
                text.append(render("corr_final", id=test.shown, sl=str(level)))
            if key == "discard" and not track.pending:
                follows = offer_event(call.tx, call.character, track)
            causes = (Version("test", test.id, test.version),)
            track.test = None
        old = track.total
        exposure = bool(track.pending)
        _resolve(call, track, key, text, level)
        if key in ("dismiss", "cancel", "discard", "manual_done", "waive", "hand_pass"):
            public = render({"dismiss": "corr_dismissed", "cancel": "corr_cancelled", "discard": "corr_discarded",
                             "manual_done": "corr_manual_post", "waive": "corr_waive", "hand_pass": "corr_safe"}[key])
        elif key == "accept":
            public = render("corr_kept")
        elif key in ("roll_table", "pair"):
            public = render("corr_proposed" if track.pending["stage"] == "keep" else "corr_exhausted")
        else:
            if key == "take" or key == "apply" and exposure:
                public = render("corr_gain", amount=track.total - old, old=old, new=track.total)
            elif key == "apply" and level.passed:
                public = render("corr_safe")
            elif "held" not in track.pending:
                public = render("corr_loss", amount=old - track.total, old=old, new=track.total)
    elif amount is not None:
        if type(amount) is not int or not 0 < abs(amount) <= AMOUNT_LIMIT:
            return refused("corr_zero")
        if why := corruption.busy(call.tx, call.character):
            if not data.get("correction") or call.authority not in audience.gm_roles():
                return Outcome("refused", why)
            if track.test:
                test = results.recorded_test(call.tx, track.test)
                causes = (Version("test", test.id, test.version),)
            if not call.confirmed:
                ask = render("corr_cancel_ask", decision=corruption.decision(track.pending, track.shown),
                             sheet=sheet_name(call.tx, call.character), old=track.total, new=max(0, track.total + amount))
                return Outcome("needs", need=Need(("cast",), ask, {}))
            track.test, track.pending = None, {}
            text.append(render("corr_cancel_change"))
        if data.get("correction"):
            old = track.total
            track.total = max(0, old + amount)
            text.append(render("corr_corrected", old=old, new=track.total))
        elif amount < 0 or track.immune:
            _gain(track, amount, text)
        else:
            track.pending = dict(stage="exposure", amount=amount, modifier=data["modifier"])
            text.append(render("corr_offer", amount=amount, modifier=data["modifier"]))
            if content().corruption:
                text.append(content().corruption["exposures"])
            text.append(render("corr_options"))
        if track.pending:
            public = render("corr_public_offer", amount=amount)
        else:
            public = "\n".join(text) if data.get("correction") else text[0]
    else:
        return refused("corr_late")
    text.extend(details(track))
    return _write(call, track, text, public=public, causes=causes, follows=follows,
                  reason=APPLY_REASON if key == "apply" else "")
