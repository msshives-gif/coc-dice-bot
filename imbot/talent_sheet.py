"""Talent page and cards. The picker and the sheet own navigation, forms and delivery."""
from engine.table import contracts as c
from engine.text.i18n import render
from engine.text.post_text import escape_markdown
from imbot import gear_sheet, talents
from imbot.content import content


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
        yield render("talent_influence", name=escape_markdown(row["option"]), n=sheet.influence(row["option"]))
    if row["rolled"]:
        yield escape_markdown(row["rolled"])


def _row(sheet, row):
    label = talents.label(row)
    actions, greyed = [], []
    if not talents.removable(sheet.held, row):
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
    if "remove" in greyed:
        status.append(render("talent_linked" if row["parent_id"] else "talent_later"))
    return c.Row(row["talent_id"], escape_markdown(label), " · ".join(status), tuple(actions),
                 tuple(_details(sheet, row)), greyed=tuple(greyed))


def page(tx, character, title, footer, pages, legacy):
    sheet = talents.Sheet.read(tx, character)
    rows = tuple(_row(sheet, row) for row in sheet.held)
    fields = [(render("talent_" + key), "—" if value is None else str(value))
              for key, value in sheet.derived().items()]
    lines = []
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


def pick_list(tx, key, character, viewer):
    if key != "talents":
        return gear_sheet.pick_list(tx, key, character, viewer)
    data = content().talents
    sheet = talents.Sheet.read(tx, character)
    entries = []
    for name, item in data.entries.items():
        held = sum(r["entry"] == name for r in sheet.held)
        blocked = ""
        if item["maximum"] and held >= item["maximum"]:
            blocked = render("talent_limit")
        if any(r["entry"] == item["excludes"] or data.entries[r["entry"]]["excludes"] == name for r in sheet.held):
            blocked = render("talent_excluded")
        entries.append(c.Entry(name, item["name"], reference(item), words=" ".join(item["aliases"]), disabled=blocked))
    return c.Picks(tuple(entries), title=render("talent_title"))


def pick_card(tx, key, entry, character, viewer):
    if key != "talents":
        return gear_sheet.pick_card(tx, key, entry, character, viewer)
    data = content().talents
    if not (item := data.entries.get(entry)):
        return None
    sheet = talents.Sheet.read(tx, character)
    n = 1 + sum(r["entry"] == entry for r in sheet.held)
    lines = [f"**{item['name']}** · {reference(item)}", sheet.work(item["summary"]), render("talent_taking", n=n)]
    if item["source"]:
        lines.append(render("talent_" + item["source"]))
    if (item["repeat"] == "ask" and n > 1) or (item["repeat"] == "upgrade" and n > 2):
        lines.append(render("talent_repeat_gm"))
    if rule := item["requirements"]:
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
    lines.extend(sheet.warnings(row))
    if note := talents.cap_note(row, sheet):
        lines.append(note)
    return c.Card(tuple(lines), form=("take_talent", item["name"]))


def describe_rule(rule):
    return talents.describe(rule).replace(":$", render("talent_chosen"))
