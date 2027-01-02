"""Try a warning, its exits or its GM acknowledgement on both sides of a restart."""


def attempts(add, name, reach, *labels, owner="hero", feed=(), values=()):
    for label in labels:
        for fresh in (False, True):
            add(f"{name}.{label.lstrip('~').split()[0].lower()}.{int(fresh)}", attempt, reach, label, owner, fresh, feed, values)


async def three_presses(g, press, owner, other=None):
    if g.game.NAME == "mosh":
        from cases._mosh_ways import used
        return await used(g, press, owner, other)
    for who in (other or ("peer" if owner != "peer" else "hero"), owner, owner):
        await press(who)


def check_used(g, saved):
    if g.game.NAME == "mosh":
        from cases._mosh_ways import unchanged
        unchanged(g, saved)


async def attempt(g, reach, label, owner, fresh, feed, values):
    page = await reach(g)
    if values:
        page = await g.press(page, label, who=owner)

    async def press(who):
        if values:
            await g.fill(page, *values, who=who)
        else:
            await g.press(page, label, who=who, feed=feed)

    if not fresh:
        saved = await three_presses(g, press, owner)
    if values:
        await g.restart(page, "form", who=owner, fields={f"#{i}": v for i, v in enumerate(values)})
    else:
        restored = await g.restart(page, label, who=owner, feed=feed)
        if fresh and label == "Mark exception reviewed":
            assert "Review was not saved" in str(g.line["messages"]) and restored.has(label)
            assert not g.db.execute("SELECT 1 FROM events WHERE kind='outside_seen'").fetchone()
            await g.press(restored, label, who=owner)
            assert g.db.execute("SELECT 1 FROM events WHERE kind='outside_seen'").fetchone()
        if fresh and reach.__name__ == "removal_prompt" and label == "Confirm":
            assert [r[0] for r in g.db.execute("SELECT code FROM mosh_skills")] == ["tea_dowsing"]
            assert g.db.execute("SELECT count(*) FROM events WHERE kind='outside'").fetchone()[0] == 2
        if fresh and reach.__name__ == "high_pdf" and label == "Confirm":
            query, expected = {
                "im": ("SELECT score FROM im_characteristics WHERE short_name='Sp' AND character_id="
                       "(SELECT character_id FROM characters WHERE name='Elm')", 65),
                "eote": ("SELECT score FROM eote_scores WHERE code='root'", 6),
            }[g.r.key]
            assert g.db.execute(query).fetchone()[0] == expected
            assert g.db.execute("SELECT 1 FROM events WHERE kind='outside'").fetchone()
    if not fresh:
        check_used(g, saved)


async def copied(g, source):
    await g.cmd("sheet", sheet=source, name="Echo Copy")
    target, = g.db.execute("SELECT character_id FROM characters WHERE name='Echo Copy'").fetchone()
    from engine.table import exceptions_log
    original = exceptions_log.latest(g.db, source)
    copy = exceptions_log.latest(g.db, target)
    assert original and copy and copy[0] != original[0] and copy[1] == original[1]
    return target


async def rename(g, page, count):
    form = await g.press(await g.press(page, "Edit"), "Details")
    controls = form.form()[0].inputs
    assert all(not control.required for _, _, control in controls[1:count+1])
    await g.fill(form, "Renamed", *["" for _ in controls[1:]])
    assert g.db.execute("SELECT 1 FROM characters WHERE name='Renamed'").fetchone()


async def box_retry(g, editor, caption, text, *, allowed=None):
    form = await g.press(await editor(g), caption)
    preview = await g.fill(form, text)
    assert preview.has("Edit again") and "Line 2" in str(g.line["messages"])
    if allowed:
        quote = f"> {caption} · " + text.replace("\n", "\n> ")
        assert any(m.get("private") and quote in (m.get("content") or "") and allowed in m["content"]
                   for m in g.line["messages"]), g.line["messages"]
    return preview


async def old_boxes(g, editor, cases):
    page = await editor(g)
    await g.restart()
    for key, title in cases:
        old = await g.dead(page, title, "hero", True, legacy=key, components=True)
        assert old.form()[0].title == title
    typed = "Typed value 74021963"
    for legacy in (key, None):
        expired = await g.restart(old, "form", legacy=legacy, fields={"#0": typed})
        reply = "\n".join(m.get("content") or "" for m in g.line["messages"])
        assert "Nothing was saved" in reply and expired.has(title)
        assert (typed in reply) == (legacy is None)
        assert not any(m.get("files") for m in g.line["messages"])


async def box_copies(g, editor, caption, saved, other, outside):
    """A blocked retry and an open form both predate another save."""
    page = await editor(g)
    a, b, bad, unused = [await g.press(page, caption) for _ in range(4)]
    typed = other + "\n?"
    blocked = await g.fill(bad, typed)
    assert blocked.has("Edit again") and other in str(g.line["messages"])
    await g.fill(b, saved)
    for retry in (True, False):
        fresh = await g.press(blocked, "Edit again") if retry else await g.fill(a, other)
        reply = str(g.line["messages"])
        assert "Nothing was saved" in reply and other in reply and fresh.has(caption), reply
        current = await g.press(fresh, caption)
        assert saved in current.form()[0].box.input.default
    warning = await g.fill(current, outside)
    assert warning.get("Confirm")[2].style.value == 3
    await g.fill(b, "?")
    assert "already saved" in str(g.line["messages"])
    await g.restart(b, "form", fields={"#0": saved})
    reply = str(g.line["messages"])
    assert "already saved" in reply and "Nothing was saved" not in reply, reply
    await g.restart(unused, "form", fields={"#0": other})
    reply = str(g.line["messages"])
    assert "Nothing was saved" in reply and other in reply
