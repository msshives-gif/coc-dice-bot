"""One rendering of committed sheet changes for stand-alone and richer posts."""
from __future__ import annotations

import json
from collections import defaultdict

from cocbot.campaigns.quick_adjust import QuickChange
from cocbot.characters.check_target import STAT_LABELS
from cocbot.characters.sheet_edit import _story_excerpts
from engine.storage.requests import current
from engine.table.console_text import mention
from engine.text.i18n import render
from cocbot.pulp.condition_text import condition_text
from cocbot.ui.talent_text import talent_display
from cocbot.ui.quick_adjust_text import change_line
from engine.text.post_text import escape_markdown

RESOURCES = ("hp", "mp", "san", "luck")
DERIVED = ("hp_max", "mp_max", "san_max", "db", "build", "mov", "dodge", "language_own")


def _text(value):
    return escape_markdown(" ".join(str(value).split())) if value is not None else "—"


def _part(conn, row, lang, asked):
    field, key = row["field"], row["detail"]
    a, b = row["old_value"], row["new_value"]
    if field in RESOURCES and None not in (a, b, row["maximum"]):
        change = QuickChange(field, int(a), int(b), row["maximum"], asked.get(field))
        return change_line(change, lang).removeprefix("• ")
    if field in ("notes", "portrait_url"):
        return render("con1d_" + field, lang) + " · " + render("con1d_changed", lang)
    if field.startswith("char_"):
        label = STAT_LABELS[field[5:].upper()][int(lang == "zh")]
    elif field in RESOURCES:
        label = render("res_" + field, lang)
    elif field in DERIVED:
        label = render("sw_k_kc_f_" + field, lang)
    elif field in ("skill", "tick"):
        label = json.loads(row["skill_names"])[lang]
        if field == "tick":
            label = render("con1d_tick", lang, skill=label)
    elif field == "story":
        label = render("b1_box_" + key, lang)
    else:
        label = render("con1d_" + field, lang)
        if field.startswith("weapon_"):
            label = f"{key} {label}"
    if field in ("tick", "believer", "weapon_loaded_one", "weapon_impales"):
        a, b = (render("con1d_on" if v else "con1d_off", lang) if v is not None else None for v in (a, b))
    elif field == "condition":
        a, b = (condition_text(*json.loads(key), v, lang) if v else None for v in (a, b))
    elif field == "talent":
        label = talent_display(key)
        a, b = (render("con1d_on", lang) if v == "" else v for v in (a, b))
    elif field == "key_connection":
        a, b = (render("b1_box_" + v, lang) if v else None for v in (a, b))
    if any(isinstance(v, str) and len(v) > 58 for v in (a, b)):
        a, b = _story_excerpts(a, b)
    return f"{_text(label)} {_text(a)} → {_text(b)}"


def net_changes(changes):
    """What one investigator's announcement actually shows, without intermediate writes."""
    net = {}
    for row in changes:
        key = row["field"], row["detail"]
        if row["field"] == "condition":
            key += (row["new_value"] or row["old_value"],)
        first = net.get(key, row)
        net[key] = {**row, "old_value": first["old_value"]}
    # A later write in the same action can change the cap after the resource was recorded.
    for field in RESOURCES:
        current_row = net.get((field, None))
        maximum = net.get((field + "_max", None))
        if current_row and maximum:
            current_row["maximum"] = maximum["new_value"]
    return [r for r in net.values() if r["old_value"] != r["new_value"]], len(net) == len(changes)


def lines(conn, rows, *, late=False, asked=None, standalone=False):
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["interaction_id"], row["investigator_id"]].append(row)
    for changes in grouped.values():
        # Some rulings set a temporary condition, then remove it in the same action.
        # Show the final state and acknowledge all intermediate writes together.
        visible, distinct = net_changes(changes)
        amounts = asked if distinct else {}
        if not visible:
            # Moving a mark between the campaign and the carried list leaves
            # exactly the same mark on the investigator.
            yield "", [r["id"] for r in changes]
            continue
        last = changes[-1]
        lang = last["language"] or "en"
        parts = []
        for code in (("en", "zh") if lang == "both" else (lang,)):
            parts.append(", ".join(_part(conn, row, code, amounts or {}) for row in visible))
        line = f"**{_text(last['name'])}** · " + " / ".join(dict.fromkeys(parts))
        for why in dict.fromkeys(r["reason"] for r in changes if r["reason"]):
            line += " — _" + _text(_story_excerpts(None, why)[1]) + "_"
        if late:
            line = render("con1d_late", lang) + " · " + line
        if line and standalone:
            row = last
            owner = conn.execute("SELECT owner_user_id FROM investigators WHERE investigator_id=?",
                                 (row["investigator_id"],)).fetchone()
            if owner and row["actor_id"] != owner[0]:
                line += " · " + render("fxcd_by", row["language"], actor=mention(row["actor_id"]))
        yield line, [r["id"] for r in changes]


def earlier_ammo(conn, attack):
    """Keep the original ammunition line when the same attack is edited in place."""
    req = current.get()
    if req and req.channel:
        rows = conn.execute("SELECT * FROM sheet_outbox WHERE attack=? AND channel_id=? "
                            "AND field IN ('weapon_ammo','weapon_loaded_one') ORDER BY id",
                            (attack, req.channel)).fetchall()
        return "\n".join(line for line, _ in lines(conn, rows))
    return ""
