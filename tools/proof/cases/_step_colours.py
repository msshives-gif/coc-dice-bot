"""Check every button on the current edition, including disabled controls."""


def focus(page, expected=None, key="Next"):
    view, _, forward = page.get("~Next" if key == "Next" else key)
    blue = [b for b in view.children if getattr(getattr(b, "style", None), "value", None) == 1]
    assert forward.style.name == ("primary" if expected == key else "secondary")
    assert blue == ([forward if expected == key else page.get(expected)[2]] if expected else []), (expected, blue)
    assert not any(b.disabled for b in blue)


MENU = "Go to another step…"


def buttons(page, blue=None, *, menu=MENU, key=None, terminal=False):
    """Every live button, including the commit and discard alternatives."""
    view = page.get(menu)[0]
    if key:
        assert view.place.step == key, (view.place.step, key)
    if menu == MENU and not terminal:
        onward = [b for b in view.children if view.kinds.get(b) == "next"]
        assert len(onward) == 1 and onward[0].label.startswith("Next"), (key, view.place)
        if blue == "Next":
            assert not onward[0].disabled
            blue = onward[0].label
    for button in view.children:
        if button.disabled or not hasattr(button, "style"):
            continue
        role = view.kinds.get(button)
        expected = {"commit": 3, "discard": 4}.get(role, 2)
        if terminal and button.label in ("Finish", "Finish creation"):
            expected = 3
        if blue and button.label == blue:
            expected = 1
        assert button.style.value == expected, (key, button.label, role, expected, button.style)
    if blue:
        assert page.get(blue)[2].style.value == 1, (key, blue)
    return page


async def onward(g, page, source, destination):
    """A live press advances. An expired Next reopens its source without advancing."""
    before = page.get(MENU)[0].place
    await g.press(page, "~Next", who="peer")
    replies = [m for m in g.line["messages"] if m["kind"] != "defer"]
    assert replies and all(m["private"] and not m.get("controls") for m in replies), replies

    for repeat in (False, True):
        reached = await g.press(page, "~Next")
        if repeat and page.has("Take"):
            # Leaving a tick selection retires that copy, even when no ticks changed.
            assert "Use the latest screen" in str(g.line["messages"]) and not reached.has(MENU)
            continue
        at = reached.get(MENU)[0].place
        assert (at.character, at.revision, at.step) == (before.character, before.revision, destination), at

    # The recovered edition is a fresh copy, with no prior press on its Next.
    for _ in range(2):
        page = await g.restart(page, "~Next")
        buttons(page, "Next", key=source)
        at = page.get(MENU)[0].place
        assert (at.character, at.revision) == (before.character, before.revision)
    return page


async def revisit(g, page, order, *, pending=()):
    """Assert the entire declared order, so a new step needs an expectation."""
    menu = page.get(MENU)[2]
    assert tuple(o.value for o in menu.options) == (*order, "review"), [o.value for o in menu.options]
    route = (*order, "review")
    for index, key in enumerate(route):
        terminal = key == "review"
        blue = None if terminal or key in pending else "Next"
        page = await g.press(page, MENU, value=key)
        buttons(page, blue, key=key, terminal=terminal)
        page = await g.restart(page, MENU)
        buttons(page, blue, key=key, terminal=terminal)
        if blue:
            page = await onward(g, page, key, route[index+1])
    return page
