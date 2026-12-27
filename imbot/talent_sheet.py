"""Talent page and cards. The picker and the sheet own navigation, forms and delivery."""
from dataclasses import replace

from engine.table import contracts as c
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown
from imbot import gear_sheet, talent_requests, talents, xp_sheet
from imbot import corruption
from imbot.content import content
from imbot.wounds import bonus


FORM = ("talent_name", "talent_option", "talent_subject", "talent_count", "talent_source")


def reference(item):
    return render("talent_ref_" + item["book"], page=item["page"])


def _details(sheet, row):
    data = content().talents
    key = row["entry"]
    yield reference(data.entries[key]) + " · " + row["source"]
    for part in data.parts(row, describe=True):
        yield sheet.work(part["summary"])
        if permission := part["effects"].get("permission"):
            yield render("talent_permission_line", value=permission)
    if row["waived"]:
        yield render("talent_waived")
    yield from sheet.warnings(row)
    if note := talents.cap_note(row, sheet):
        yield note
    effect = talents.effects(row)
    yield from talents.taking_notes(sheet, row, effect)
    if effect.get("influence") and not effect.get("conditional"):
        total = sheet.influence(row["option"])
        line = render("talent_influence", name=escape_markdown(row["option"]), n=total)
        if total != sheet.raw_influence(row["option"]):
            line += " · " + render("standing_mark")
        yield line
    if row["rolled"]:
        yield escape_markdown(row["rolled"])


def _row(sheet, row, paid=False):
    label = talents.label(row)
    actions, greyed = [], []
    if paid or not talents.removable(sheet.held, row):
        greyed.append("remove")
    status = [render("talent_taking", n=row["taking"])]
    if period := talents.reset(row):
        status.append(render("talent_spent" if row["used"] else "talent_ready", period=period))
        actions.append(("talent_use", render("talent_use")))
        if row["used"]:
            greyed.append("talent_use")
        if period != "session":
            actions.append(("talent_reset", render("talent_reset", period=period)))
            if not row["used"]:
                greyed.append("talent_reset")
    if sheet.warnings(row):
        status.append(render("talent_attention"))
    if paid:
        status.append(render("xp_talent_paid_row"))
    elif "remove" in greyed:
        status.append(render("talent_linked" if row["parent_id"] else "talent_later"))
    return c.Row(row["talent_id"], escape_markdown(label), " · ".join(status), tuple(actions),
                 tuple(_details(sheet, row)), greyed=tuple(greyed))


def page(tx, character, title, footer, pages, legacy):
    sheet = talents.Sheet.read(tx, character)
    rows = tuple(_row(sheet, row, xp_sheet.returnable(tx, character, row)) for row in sheet.held)
    fields = [(render("talent_" + key), "—" if value is None else str(value))
              for key, value in sheet.derived().items()]
    track = corruption.read(tx, character, held=sheet.held)
    lines = [track.line(), *track.status()]
    factions = dict.fromkeys(r["option"] for r in sheet.held if talents.effects(r).get("influence"))
    for faction in factions:
        total = sheet.influence(faction)
        if total != sheet.raw_influence(faction):
            lines.append(render("standing_mark") + " · " +
                         render("talent_influence", name=escape_markdown(faction), n=total))
    if names := talents.legacy_parts(legacy):
        lines.append(render("talent_convert"))
        lines += [f"#{i} {escape_markdown(name)}" for i, name in enumerate(names, 1)]
    if access := talents.grants(sheet.held):
        lines.append(render("talent_access", choices=escape_markdown(", ".join(sorted(access)))))
    full = render("talent_full") if len(rows) >= talents.LIMIT else ""
    section = c.Section("talents", render("talent_title"), rows, empty=render("talent_empty"),
                        pick="talents", pick_label=render("talent_pick"), remove=render("row_remove"),
                        buttons=(("form:take_talent", render("talent_type")),), full=full,
                        greyed=("form:take_talent",) if full else ())
    return c.Page(title, tuple(fields), tuple(lines), footer, pages, (section,))


def _blocked(data, sheet, name, item):
    held = sum(r["entry"] == name for r in sheet.held)
    blocked = ""
    if item["maximum"] and held >= item["maximum"]:
        blocked = render("talent_limit")
    if any(r["entry"] == item["excludes"] or data.entries[r["entry"]]["excludes"] == name for r in sheet.held):
        blocked = render("talent_excluded")
    return blocked


def pick_list(tx, key, character, viewer):
    if key == xp_sheet.TALENTS:
        return _xp_list(tx, character)
    if key != "talents":
        return gear_sheet.pick_list(tx, key, character, viewer)
    data = content().talents
    sheet = talents.Sheet.read(tx, character)
    entries = []
    for name, item in data.entries.items():
        entries.append(c.Entry(name, item["name"], reference(item), words=" ".join(item["aliases"]),
                               disabled=_blocked(data, sheet, name, item)))
    return c.Picks(tuple(entries), title=render("talent_title"))


def _lines(data, sheet, entry, item, n, *, panel=True):
    """The card's lines. The XP list's card leaves out the panel's own instructions and its warnings."""
    lines = [f"**{item['name']}** · {reference(item)}", sheet.work(item["summary"]), render("talent_taking", n=n)]
    if panel and item["source"]:
        lines.append(render("talent_" + item["source"]))
    if panel and ((item["repeat"] == "ask" and n > 1) or (item["repeat"] == "upgrade" and n > 2)):
        lines.append(render("talent_repeat_gm"))
    if panel and (rule := item["requirements"]):
        lines.append(render("talent_requirement", rule=describe_rule(rule)))
    if item["repeat"] not in ("base", "upgrade", "base_choose") or n > 1:
        if choices := data.options[entry]:
            lines.append(render("talent_options", choices=", ".join(choices)))
            for name, choice in choices.items():
                if choice["effects"].get("topic"):
                    lines.append(render("talent_topic", name=name, detail=sheet.work(choice["summary"])))
        if item["option"]:
            lines.append(render("talent_kind_" + item["option"]))
    if step := data.levels[entry].get(n):
        lines.append(sheet.work(step["summary"]))
    row = dict(entry=entry, option="", taking=n, waived=False, source="play")
    if panel:
        lines.extend(sheet.warnings(row))
        if note := talents.cap_note(row, sheet):
            lines.append(note)
    elif stat := item["effects"].get("cap"):  # a purchase counts every taking (T6, p. 114)
        value = bonus(sheet.scores.get(stat))
        lines.append(talents.cap_note(row, sheet) if value is None else render("xp_talent_cap", value=value))
    return lines


def pick_card(tx, key, entry, character, viewer):
    if key == xp_sheet.TALENTS:
        return _xp_card(tx, entry, character)
    if key != "talents":
        return gear_sheet.pick_card(tx, key, entry, character, viewer)
    data = content().talents
    if not (item := data.entries.get(entry)):
        return None
    sheet = talents.Sheet.read(tx, character)
    n = 1 + sum(r["entry"] == entry for r in sheet.held)
    return c.Card(tuple(_lines(data, sheet, entry, item, n)), form=("take_talent", item["name"]))


def refusal(why, rule, item, sheet):
    """The words for a talent XP cannot buy now (imbot/talents.py::purchase)."""
    if why == "xp_blank" and (stat := item["effects"].get("cap")) and sheet.scores.get(stat) is None:
        return Msg("xp_talent_enter_score", stat=content().characteristics[stat])
    if why in ("xp_requirement", "xp_talent_unchecked"):
        return Msg("xp_talent_requirement" if why == "xp_requirement" else why, rule=escape_markdown(rule))
    return Msg({"talent_creation": "xp_talent_creation", "talent_limit": "xp_repeat",
                "talent_purchase_limit": "xp_talent_cap_reached", "talent_unknown": "xp_talent_unknown"}.get(why, why))


PERMITS = ("talent_permission", "talent_repeat_gm", "talent_purchase_check")  # the GM's to allow (pp. 102, 110)


def review_lines(needs):
    reasons = [render("xp_gm_" + why.removeprefix("talent_")) if why in PERMITS else escape_markdown(rule)
               for why, rule in needs]
    return render("request_check", reasons=" · ".join(reasons))


def gm_lines(needs):
    """What needs the GM, as the lines before Confirm and the words the log keeps afterwards: what the text leaves
    to the GM's permission ("allows"), and facts the bot has no record of, which the player declares the GM checked."""
    permits = [render("xp_gm_" + why.removeprefix("talent_")) for why, _ in needs if why in PERMITS]
    checks = [escape_markdown(rule) for why, rule in needs if why == "talent_check"]
    lines, said = [], []
    if permits:
        lines.append(render("xp_talent_gm", reasons=" · ".join(permits)))
        said.append(render("xp_talent_agreed"))
    if checks:
        lines.append(render("xp_talent_declare", rules=" · ".join(checks)))
        said.append(render("xp_talent_declared"))
    return lines, said


def _offer(tx, character, sheet, entry):
    """(price, available, the purchase check) for an entry with no option chosen yet."""
    earned, spent = xp_sheet.totals(tx, character)
    return content().talent_cost, earned - spent, talents.purchase(sheet, entry)


def _xp_list(tx, character):
    """Core pp. 90, 102. Creation-only talents are not for sale in play; the rest are greyed with the reason."""
    data = content().talents
    sheet = talents.Sheet.read(tx, character)
    waiting = talent_requests.waiting(tx, character)
    entries, hidden = [], []
    for name, item in data.entries.items():
        entry = c.Entry(name, item["name"], reference(item), words=" ".join(item["aliases"]))
        if item["source"] == "creation":  # by its source, before anything about this sheet
            hidden.append(entry)
            continue
        price, left, (row, rule) = _offer(tx, character, sheet, name)
        blocked = _blocked(data, sheet, name, item)
        if not blocked and row == "xp_requirement":
            blocked = render("xp_talent_unmet", rule=escape_markdown(rule))
        elif not blocked and isinstance(row, str) and row != "talent_option":
            blocked = str(refusal(row, rule, item, sheet))
        if isinstance(rule, tuple) and any(why == "talent_check" for why, _ in rule):
            entry = replace(entry, line=render("xp_talent_check") + " · " + entry.line)
        if not blocked and left < price:
            blocked = render("xp_talent_short", price=price, left=left)
        if number := waiting.get(name):
            blocked = render("request_duplicate", number=number)
        entries.append(replace(entry, disabled=blocked))
    return c.Picks(tuple(entries), title=render("xp_talent_title"), hidden=tuple(hidden),
                   hidden_note=render("xp_talent_creation"))


def check_status(sheet, met, text, rule):
    key = {True: "xp_talent_met", False: "xp_talent_unmet"}.get(
        met, "xp_talent_blank" if sheet.blank(rule) else "talent_check")
    return render(key, rule=escape_markdown(text))


def _xp_card(tx, entry, character):
    data = content().talents
    item = data.entries.get(entry)
    if not item or item["source"] == "creation":
        return None
    sheet = talents.Sheet.read(tx, character)
    n = 1 + sum(r["entry"] == entry for r in sheet.held)
    lines = _lines(data, sheet, entry, item, n, panel=False)
    checked = dict(entry=entry, option="", taking=n)
    rules = [rule for rule in (item["requirements"], data.levels[entry].get(n, {}).get("requirements")) if rule]
    for met, text, rule in sheet.checks(checked):
        lines.append(check_status(sheet, met, text, rule))
    for rule in rules:
        if ":$" in str(rule):  # checked once the option is chosen
            lines.append(render("talent_requirement", rule=describe_rule(rule)))
    price, left, (row, needs) = _offer(tx, character, sheet, entry)
    asks = list(needs) if isinstance(needs, tuple) else []
    if item["source"] == "permission" and ("talent_permission", "") not in asks:
        asks.insert(0, ("talent_permission", ""))  # greyed for another reason: still the GM's to allow
    permits, _ = gm_lines([(why, rule) for why, rule in asks if why in PERMITS])
    if not rules and not permits:
        lines.append(render("xp_talent_free"))
    if asks and talent_requests.campaign(tx, character):
        check = review_lines(asks)
        if check not in lines:
            lines.append(check)
        lines.append(render("request_hint"))
    else:
        lines.extend(permits)
    if left >= price:
        lines.append(render("xp_talent_price", price=price, left=left, after=left - price))
    # A talent with a choice at this taking asks it first, with the Talents panel's own fields.
    form = None if data.valid_choice(entry, n, "", "") else (xp_sheet.TALENT_FORM, item["name"])
    return c.Card(tuple(lines), form=form)


def describe_rule(rule):
    return talents.describe(rule).replace(":$", render("talent_chosen"))
