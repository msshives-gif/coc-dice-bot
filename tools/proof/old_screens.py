"""Check observable recovery promises across games. Run with one or more recorded tape paths."""
from collections import Counter
import gzip
import json
import re
import sys


LEADS = ("This screen timed out or the bot restarted. Nothing was saved by this press.",
         "界面已超时或机器人已重启。本次操作未保存任何内容。")
ROUTE = re.compile(r"Open \*\*(.+?)\*\* and enter your text again\.|请打开「(.+?)」重新输入。")


def directions(answer, fields):
    """Read the submitted values and the actual enabled controls, independently of the builder's tag."""
    text = answer["content"]
    assert answer.get("private") and text.startswith(LEADS), text[:160]
    for field in fields:
        values = [o["label"] for o in field["choices"]] if "choices" in field else [field["value"]]
        for value in values:
            if value:
                assert value in re.sub(r"\\(.)", r"\1", text.replace("\n> ", "\n")), (value, text[:200])
    route = ROUTE.search(text)
    assert route, text[:200]
    path = (route[1] or route[2]).split(" → ")
    enabled = [c for c in answer["controls"] if not c.get("disabled")]
    openers = [c for c in enabled if (c.get("label") or c.get("placeholder")) == path[0]]
    assert openers, (path, [c.get("label") or c.get("placeholder") for c in enabled])
    if "Biography" in str(answer.get("embeds", ())) or path[0] in ("Bio", "基本信息"):
        assert "open **Edit** → **Characteristics**" not in text
    if len(path) > 1:
        assert any(o["label"] == path[1] for c in openers for o in c.get("options", ())), path
    return path


def wrote(row, *, gameplay=False):
    """A reopened prompt may get a fresh ID. Distinguish that from answering or closing a decision."""
    if row["dice"] or any(m.get("private") is False and m["kind"] in ("send_message", "followup", "channel")
                          for m in row["messages"]):
        return True
    for key, value in row["facts"].items():
        if key.endswith("/computed"):
            continue
        if key.startswith("decision/") and value and value.get("answer") in (None, "replaced"):
            continue
        if gameplay:
            # Shared-card revisions also advance on navigation and discard. A rejected
            # confirmation can close a question without applying the requested change.
            if key.startswith(("build/", "buildPress/")):
                continue
            if key.startswith("decision/") and value and value.get("status") in ("withdrawn", "stale"):
                continue
        # A fixture sets the score before this press. The resulting delta is recorded with the action.
        if key.startswith("score/") and any("score" in op for op in row["input"].get("setup", ())):
            continue
        return True
    return False


def contradicts(row, message):
    """No recovery denial after closing a question. No denial of any kind after a gameplay write."""
    text = message.get("content") or ""
    if "Nothing was saved by this press" in text or "本次操作未保存" in text:
        return wrote(row)
    return ("Nothing was saved" in text or "未保存任何内容" in text) and wrote(row, gameplay=True)


def reopens(row, press):
    """Recovery contracts, by attempted callback and input. Navigation, refusals and receipts differ."""
    name = row["scenario"]
    if name.startswith(("witness_play.waiting.hide.", "witness_play.waiting.show.",
                        "witness_play.waiting.restore.")) and name.endswith(".used"):
        # The owner has already applied this exact choice. The redraw explains why it did nothing.
        return row["actor"] == "keeper"
    if press.get("label") in ("Create privately", "私下创建"):
        return True
    if name.startswith("witness_play.editor.publish.") and name.endswith(".fresh"):
        return row["actor"] == "hero"
    if name.startswith(("witness_play.editor.", "witness_play.creation.")) and name.endswith(".fresh"):
        if row["actor"] == "hero" and row["input"].get("fields") and ".bilingual." not in name:
            return True
    routes = ("engine.discord.sheet_editor.EditorView.", "engine.discord.sheets.change",
              "engine.discord.picker.show", "engine.discord.picker._back", "engine.discord.picker._take",
              "engine.discord.steps.turn", "engine.discord.steps.EditorLink.back",
              "apps.discord_bot.sheet.editor.CreateModal", "apps.discord_bot.sheet.weapon_list_views.",
              "apps.discord_bot.creation.points_views.PointsBoxModal",
              "apps.discord_bot.creation.occupation_views.OccupationCardView.take",
              "apps.discord_bot.creation.review_views.ReviewStepView._fix")
    return (name.endswith("_colours") or "_step_colours." in name
            or any(key == "attempted" and code.removeprefix("action:").startswith(routes)
                   for key, code in row.get("coverage", ())))


def inspect(rows):
    for row in rows:
        if "input" not in row:
            continue
        acted = wrote(row)
        if acted:
            # A live follow-on press can leave the original recovery text in a view-only edit.
            for message in row["messages"]:
                yield "S6", not contradicts(row, message), row, (message.get("content") or "")[:120]
        if "dead" not in row["input"]:
            continue
        name, data = row["scenario"], row["input"]
        press = data["dead"]
        private = [m for m in row["messages"] if m.get("private") and m["kind"] != "defer"]
        last = private[-1] if private else {}
        body = last.get("content") or ""
        if not acted and reopens(row, press):
            yield "S6", body.removeprefix("⚠️ ").startswith(LEADS), row, body[:100]
        if press.get("title") and body.removeprefix("⚠️ ").startswith(LEADS):
            # A submission need not contain fields. Neither an echo nor "Enter it again."
            # on its own tells the player where to do that.
            lines = [line for line in body.removeprefix("⚠️ ").splitlines()
                     if line.strip() and not line.startswith(">") and line not in
                     (*LEADS, "Enter it again.", "请重新填写。")]
            yield "F4", bool(lines) and last.get("to") == row["actor"], row, body[:150]
        if (name.startswith(("witness_play.editor.", "witness_play.creation.")) and name.endswith(".fresh")
                and data.get("fields") and row["actor"] == "hero" and ".bilingual." not in name):
            try:
                directions(last, data["fields"])
            except AssertionError as error:
                yield "S2", False, row, str(error)[:180]
            else:
                yield "S2", True, row, press["title"]
        if name == "rehearsal.invite.fresh" and press.get("label") == "Join Masks":
            yield "S1", "joined **Masks**" in str(row["messages"]), row, body[:90]
        if name == "witness_play.combat.roll_damage_club.std.used":
            unchanged = not row["facts"] and not row["dice"]
            if row["actor"] == "peer":
                refused = last.get("to") == "peer" and body == "⚠️ This belongs to someone else."
                yield "B3", unchanged and refused, row, body[:90]
            else:
                receipt = "already rolled" in body and "Club" in body and "= **10**" in body
                yield "S3", unchanged and receipt, row, body[:90]
        if name == "contests.marks" and press.get("label") == "Roll damage: Club":
            yield "S3", not row["facts"] and not row["dice"] and "already rolled" in body and "Club" in body and "= **5**" in body, row, body[:90]
        if name.startswith("witness_play.editor.shareCancel.") and row["actor"] == "hero":
            yield "S4", "Nothing was shared." in body or "未共享任何内容。" in body, row, body[:90]
        if name.startswith("witness_play.editor.publish.") and name.endswith(".fresh") and row["actor"] == "hero":
            first = row["messages"][0]
            controls = first["controls"]
            retired = (first["private"] and len(controls) == 1 and controls[0]["disabled"]
                       and controls[0]["label"] in ("Out of date. Continue below.", "界面已过期。请在下方继续。"))
            yield "S5", retired, row, str(controls)[:100]


def main(paths):
    checked, failed = Counter(), Counter()
    for path in paths:
        with gzip.open(path) as tape:
            for item, okay, row, reason in inspect(json.loads(line) for line in tape if b'"input":' in line):
                checked[item] += 1
                if not okay:
                    failed[item] += 1
                    print(item, row["scenario"], row["step"], repr(reason))
    print("Checked", dict(checked), "failed", dict(failed))
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
