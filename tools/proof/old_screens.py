"""Check observable recovery promises across games. Run with one or more recorded tape paths."""
from collections import Counter
import gzip
import json
import re
import sys


LEADS = ("This screen timed out or the bot restarted. Nothing was saved by this press.",
         "界面已超时或机器人已重启。本次操作未保存任何内容。")
ROUTE = re.compile(r"Open \*\*(.+?)\*\* and enter the values again\.|请打开「(.+?)」重新输入。")


def directions(answer, fields):
    """Read the submitted values and the actual enabled controls, independently of the builder's tag."""
    text = answer["content"]
    assert answer.get("private") and text.startswith(LEADS), text[:160]
    for field in fields:
        values = [o["label"] for o in field["choices"]] if "choices" in field else [field["value"]]
        plain = re.sub(r"\\(.)", r"\1", text)
        if any(values) and field.get("label"):
            assert "> " + field["label"] + " · " in plain, (field["label"], text[:200])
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
              "engine.discord.sections.compare",
              "engine.discord.steps.turn", "engine.discord.steps.EditorLink.back",
              "apps.discord_bot.sheet.editor.CreateModal", "apps.discord_bot.sheet.weapon_list_views.",
              "apps.discord_bot.creation.points_views.PointsBoxModal",
              "apps.discord_bot.creation.occupation_views.OccupationCardView.take",
              "apps.discord_bot.creation.review_views.ReviewStepView._fix")
    return (name.endswith("_colours") or "_step_colours." in name
            or any(key == "attempted" and code.removeprefix("action:").startswith(routes)
                   for key, code in row.get("coverage", ())))


def follow_on(row, cards, forms):
    """Follow a private recovery answer through the next live press, including an intervening form."""
    data = row["input"]
    source = data.get("press") or forms.get(data.get("submit", {}).get("post"), {})
    post = source.get("post")
    old = cards.get(post)
    messages = row["messages"]
    comparing = (old and old["to"] == row["actor"] and any(
        key == "attempted" and code.startswith("action:engine.discord.sections.compare")
        for key, code in row.get("coverage", ())))
    if comparing:
        # A comparison replaces the row without applying a change. Track its next selection, too.
        edits = [m for m in messages if m.get("post") == post]
        last = edits[-1] if edits else {}
        live = [c.get("label") for c in last.get("controls", ()) if not c.get("disabled")]
        text = last.get("content") or ""
        fresh = (not wrote(row) and last.get("private") and last.get("to") == row["actor"]
                 and text and not text.startswith(LEADS) and len(live) >= 3 and source["label"] not in live)
        yield "A1-compare", bool(fresh), row, (source["label"], live)
    if old and old["to"] == row["actor"] and not wrote(row, gameplay=True):
        for answer in messages:
            if answer.get("post") == post:
                body = answer.get("content") or ""
                yield "A1-prompt", not body.startswith(("Completed · ", "已完成 · ")), row, body[:90]
    if old and old["to"] == row["actor"] and wrote(row, gameplay=True):
        edits = [m for m in messages if m.get("post") == post]
        last = edits[-1] if edits else {}
        text = last.get("content") or ""
        stale = (old["content"].partition("\n")[2] or "").strip()
        fresh = (last.get("private") and last.get("to") == row["actor"]
                 and bool(text or last.get("embeds")) and not contradicts(row, last) and not (stale and stale in text))
        yield "A1", fresh, row, (source["label"], text[:140])
        # Editing the sheet again is valid. A spent choice or posted roll cannot be offered again.
        # A fresh edit of the revised sheet or a new generation roll is a different action.
        reusable = ("action:engine.discord.sheet_editor.EditorForm", "action:engine.discord.sheets.SheetForm",
                    "action:apps.discord_bot.creation.characteristic_views.RollingStep._roll",
                    "action:apps.discord_bot.creation.age_views.AgeModal",
                    "action:apps.discord_bot.creation.choices_form.ChoicesModal")
        if source.get("type") == "button" and not any(
                key == "attempted" and code.startswith(reusable) for key, code in row.get("coverage", ())):
            live = [c.get("label") for c in last.get("controls", ()) if not c.get("disabled")]
            yield "A1-button", bool(last) and source["label"] not in live, row, source["label"]
            if any(k == "attempted" and action.startswith("action:apps.discord_bot.keeper.party_prompts.")
                   for k, action in row.get("coverage", ())):
                prompts = ("**Roll**", "**Roll my award**", "**掷骰**", "**掷我的奖励**")
                yield "A1-party", bool(text) and not any(p in text for p in prompts), row, text[:120]
    for message in messages:
        mid = message.get("post")
        if message["kind"] == "send_modal":
            forms[mid] = source
        elif mid:
            cards.pop(mid, None)
            if message.get("private") and (comparing and mid == post or
                                           (message.get("content") or "").removeprefix("⚠️ ").startswith(LEADS)):
                cards[mid] = message


def recovered_control(row, hosts):
    """A stored decision or waiting action may act on the *first* press after restart."""
    data = row["input"]
    source = data.get("dead") or data.get("press", {})
    post = source.get("post")
    old = hosts.get(post)
    if not old:
        return
    actions = [code.removeprefix("action:") for kind, code in row.get("coverage", ()) if kind == "attempted"]
    waiting = any(a.startswith("engine.discord.waiting.press") for a in actions)
    join = any(a.startswith("engine.discord.join_offer.join") for a in actions)
    roll = bool(row["dice"]) and any(",question=roll/start_test/" in a for a in actions)
    decision = roll or any(",question=sheet/" in a or ",question=editor/" in a for a in actions)
    label = source.get("label", "")
    sharing = any(a.startswith("engine.discord.open_build.") for a in actions)
    if old.get("to") != row["actor"] or not old.get("private"):
        # An expired control cannot be cleared on somebody else's post. A private
        # Stop may retire a different post, the one stored with the shared draft.
        if "dead" in data and (waiting or join or decision or sharing or
                               any(a.startswith(("engine.discord.steps.", "engine.discord.sections.compare",
                                                 "engine.discord.sheets.change")) for a in actions)):
            yield "B4", not any(m.get("post") == post for m in row["messages"]), row, label
        return
    build = (sharing and label in ("Post it again", "Stop sharing")
             and any(key.startswith("build/") for key in row["facts"]))
    if "dead" not in data and not build:
        return
    browse = waiting and label.startswith(("Show dismissed (", "查看已移除项（"))
    if not (browse or build or (waiting or join or decision) and wrote(row)):
        return
    edits = [m for m in row["messages"] if m.get("post") == post]
    last = edits[-1] if edits else {}
    text = last.get("content") or ""
    fresh = (last.get("private") and last.get("to") == row["actor"] and (text or last.get("embeds"))
             and not text.startswith(LEADS) and not contradicts(row, last))
    family = "waiting" if waiting else "join" if join else "sharing" if build else "decision"
    yield "A1-" + ("roll" if roll else family), bool(fresh), row, (label, text[:100])
    enabled = [c for c in last.get("controls", ()) if not c.get("disabled")]
    if browse:
        yield "A1-browse", (not wrote(row) and any(c.get("placeholder") in ("Restore an item…", "恢复一项…")
                                                    for c in enabled)), row, label
    elif source.get("type") == "button":
        still_live = any(c.get("label") == label for c in enabled)
        if decision and still_live:
            # Changed terms retire the old decision and issue a different Confirm.
            questions = [v for k, v in row["facts"].items() if k.startswith(("question/", "decision/"))
                         and not k.endswith("/computed") and isinstance(v, dict)]
            replaced = (any(q.get("answer") == "replaced" for q in questions)
                        and any(q.get("status") == "open" for q in questions) and text != old.get("content"))
            yield "A1-replaced", replaced, row, label
        else:
            yield "A1-button", bool(last) and not still_live, row, label
    elif waiting:
        # A menu may still apply to other entries. The selected entry must leave this menu.
        chosen = {o["label"] for o in data.get("choose", ())}
        remaining = {o["label"] for c in enabled if c.get("placeholder") == label for o in c.get("options", ())}
        yield "A1-choice", bool(last and chosen) and not chosen & remaining, row, label


def shared_fields(row):
    """Compare the actual submitted captions and values with the reader's one returned copy."""
    data = row["input"]
    if not data.get("fields") or data.get("legacy"):
        return
    forms = ("action:engine.discord.steps.Inputs", "action:engine.discord.sheet_fields.Name",
             "action:engine.discord.picker.SearchForm,section=", "action:engine.discord.campaign_rules.Numbers",
             "action:engine.discord.sheets.SheetForm")
    if not any(k == "attempted" and v.startswith(forms) for k, v in row.get("coverage", ())):
        return
    # A successful advancement may also have a button captioned Edit again.
    retry = any(k == "offered" and "engine.discord.form_drafts.Draft.retry" in code
                for k, code in row.get("coverage", ()))
    previous = ("This form was already saved.", "此表单已保存。")
    expired = "dead" in data and not any((m.get("content") or "").startswith(previous) for m in row["messages"])
    refused = any((m.get("content") or "").startswith(("Nothing was saved.", "Nothing saved. Correct",
                                                       "未保存任何内容。", "未保存。请")) for m in row["messages"])
    if not (retry or expired or refused):
        return
    copies = [m for m in row["messages"] if "\n> " in (m.get("content") or "") or m.get("files")]
    expected = [f"{f['label']} · {f['value']}" for f in data["fields"] if f.get("value") and f.get("label")]
    if not expected:
        return
    copy = copies[0] if copies else {}
    plain = re.sub(r"\\(.)", r"\1", (copy.get("content") or "").replace("\n> ", "\n"))
    labelled = all(entry in plain.split("\n", 1)[-1] for entry in expected)
    attached = copy.get("files") and "\n> " not in (copy.get("content") or "")
    okay = (len(copies) == 1 and copy.get("private") and copy.get("to") == row["actor"]
            and not (retry and expired) and (not expired or plain.startswith(LEADS)) and (labelled or attached))
    family = "retry" if retry else "expired" if expired else "refused"
    yield "F5-" + family, bool(okay), row, (len(copies), plain[:130])


def inspect(rows):
    scenario = None
    for row in rows:
        if "input" not in row:
            continue
        if row["scenario"] != scenario:
            scenario, cards, forms, hosts = row["scenario"], {}, {}, {}
        yield from recovered_control(row, hosts)
        yield from shared_fields(row)
        for message in row["messages"]:
            if message.get("post") and message["kind"] != "send_modal":
                hosts[message["post"]] = message
        yield from follow_on(row, cards, forms)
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
        if name.startswith("eote_equipment.recovered.") and row["actor"] == "peer":
            # This reader was never entitled to reopen the owner's sheet.
            refusal = body.removeprefix("⚠️ ") == "Only the person who opened this can use it."
            yield "B4-reader", (not acted and refusal and last.get("to") == row["actor"]
                                and not last.get("controls") and not last.get("embeds")), row, body[:100]
        elif not acted and reopens(row, press):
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
