"""One rendering of committed sheet changes for stand-alone and richer posts."""
from __future__ import annotations

import json
from collections import Counter, defaultdict

from cocbot.campaigns.quick_adjust import QuickChange
from cocbot.characters.check_target import STAT_LABELS
from engine.storage.requests import current
from engine.table.console_text import mention
from engine.text.i18n import Msg, decode_msgs, localize, render
from cocbot.pulp.condition_text import condition_text
from cocbot.ui.talent_text import talent_display
from cocbot.ui.quick_adjust_text import change_line
from engine.text.post_text import escape_markdown

RESOURCES = ("hp", "mp", "san", "luck")
DERIVED = ("hp_max", "mp_max", "san_max", "db", "build", "mov", "dodge", "language_own")
VALUE_LIMIT = 58


def _text(value):
    return escape_markdown(" ".join(str(value).split())) if value is not None else "—"


def _short(text):
    if len(text) <= VALUE_LIMIT:
        return text
    return text[:VALUE_LIMIT].rpartition(" ")[0].rstrip("…;") + "…"


def _pair(a, b):
    """Keep the differing words if trimming both ends would hide the edit."""
    left, right = _short(a), _short(b)
    if left != right:
        return left, right
    while a and b:
        first, _, rest = a.partition(" ")
        other, _, tail = b.partition(" ")
        if first != other:
            break
        a, b = rest, tail
    return _short("…" + a), _short("…" + b)


def _items(value):
    text = str(value or "").replace(";", "\n").replace("；", "\n")
    return [_text(item) for item in text.splitlines() if item.strip()]


def _extra(items, other):
    """Cancel matching copies without regrouping the remaining items."""
    common = Counter(other)
    for item in items:
        if common[item]:
            common[item] -= 1
        else:
            yield item


def _summary(items, lang, limit):
    count = render("sheet_single_item", lang) if len(items) == 1 else render("sheet_item_count", lang, n=len(items))
    full = count + ": " + "; ".join(items)
    if len(full) <= limit:
        return full
    # Pick the most whole names that fit, then show them in sheet order.
    chosen = []
    used = len(count) + 2
    for index in sorted(range(len(items)), key=lambda i: len(items[i])):
        left = len(items) - len(chosen) - 1
        used += len(items[index]) + 2
        if used + len(render("sheet_more_items", lang, n=left)) > limit:
            break
        chosen.append(index)
    if not chosen:
        return count + "…"
    names = [items[i] for i in sorted(chosen)]
    names.append(render("sheet_more_items", lang, n=len(items) - len(chosen)))
    return count + ": " + "; ".join(names)


def _item_changes(label, a, b, lang):
    before, after = _items(a), _items(b)
    groups = [("sheet_added", list(_extra(after, before))), ("sheet_removed", list(_extra(before, after)))]
    groups = [(key, items) for key, items in groups if items]
    changes = "; ".join(render(key, lang, items="; ".join(items)) for key, items in groups)
    if not changes:
        changes = render("sheet_reformatted", lang)
    elif len(changes) > 2 * VALUE_LIMIT:
        # Split the allowance, then give either side what the other could not use.
        space = 2 * VALUE_LIMIT - 2 * (len(groups) - 1)
        parts = {}
        for key, items in groups + groups[:-1]:
            room = space - sum(len(text) for other, text in parts.items() if other != key)
            if not parts:
                room //= len(groups)
            limit = room - len(render(key, lang, items=""))
            parts[key] = render(key, lang, items=_summary(items, lang, limit))
        changes = "; ".join(parts[key] for key, _ in groups)
    return render("sheet_items", lang, label=_text(label), changes=changes)


def _part(conn, row, lang, asked):
    field, key = row["field"], row["detail"]
    a, b = row["old_value"], row["new_value"]
    if field == "creation":
        parts = decode_msgs(b)
        # Keep creation_log_points as the stored key for combining writes from one press.
        if (row["detail"] == "creation_log_points" and len(parts) > 1
                and getattr(parts[1], "code", None) == "creation_log_arch_points"):
            parts = [Msg("creation_log_points_pulp", arch=parts[1].params["n"], **parts[0].params), *parts[2:]]
        return " · ".join(_text(localize(part, lang)) for part in parts)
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
    if field in ("gear", "my_story", "story") or any(
            isinstance(v, str) and any(c in v for c in "\r\n;；") for v in (a, b)):
        return _item_changes(label, a, b, lang)
    a, b = _pair(_text(a), _text(b))
    if a == b:
        return _text(label) + " · " + render("con1d_changed", lang)
    return f"{_text(label)} {a} → {b}"


def net_changes(changes):
    """What one investigator's announcement actually shows, without intermediate writes."""
    net = {}
    for row in changes:
        key = row["field"], row["detail"]
        if row["field"] == "creation" and row["detail"] not in ("creation_log_points", "creation_log_choices"):
            key += (row["id"],)  # Only the final pool totals and choice list matter within a single press.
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
            text = ", ".join(_part(conn, row, code, amounts or {}) for row in visible)
            for row in visible:
                if row["field"].startswith("char_") and row["detail"]:
                    text += " · " + " ".join(localize(m, code) for m in decode_msgs(row["detail"]))
            parts.append(text)
        line = f"**{_text(last['name'])}** · " + " / ".join(dict.fromkeys(parts))
        for why in dict.fromkeys(r["reason"] for r in changes if r["reason"]):
            line += " — _" + _short("; ".join(_text(s) for s in why.splitlines() if s.strip())) + "_"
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
