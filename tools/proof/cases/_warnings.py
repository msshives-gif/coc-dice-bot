"""Try a warning, its exits or its GM acknowledgement on both sides of a restart."""


def attempts(add, name, reach, *labels, owner="hero", feed=(), values=()):
    for label in labels:
        for fresh in (False, True):
            add(f"{name}.{label.split()[0].lower()}.{int(fresh)}", attempt, reach, label, owner, fresh, feed, values)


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
