"""A cast and two sides using the same public ledger."""
from types import SimpleNamespace
import json

from cases._made import assistant_changes, notified
from cases.eote_table import enter, scalar, messages, private

GM = "third"


def person(g, who="hero"):
    return SimpleNamespace(id=g.uid(who), bot=False)


async def assistants(g):
    await g.cmd("campaign create", name="Lantern", who=GM)
    await assistant_changes(g, "gm", GM, "peer", person(g, "peer"))


async def refused_notices(g):
    for command, options in (("campaign create", {"name": "Lantern"}),
                             ("gm channel", {"link": False}), ("gm channel", {"link": True})):
        await g.perform(GM, dict(command=command, options=options, channel_failure="refused"))
        receipt, notice = [m for m in g.line["messages"] if m.get("content")]
        assert receipt["private"] and not notice["private"] and notice["kind"] == "followup"
        assert notice["mentions"] == {"parse": []} and "Lantern" in notice["content"]
        assert ("no longer" in notice["content"]) == (options.get("link") is False)
    # Discord accepted this post but its reply was lost. A followup would duplicate it.
    await g.perform(GM, dict(command="gm channel", options={"link": False}, channel_failure="lost_reply"))
    public, = [m for m in g.line["messages"] if m.get("content") and not m["private"]]
    assert public["kind"] == "channel" and "no longer" in public["content"]


async def standing(g):
    await enter(g)
    sheet = str(scalar(g, "SELECT character_id FROM characters"))
    await g.cmd("campaign create", name="Quay", who=GM)
    await g.cmd("gm invite", who=GM, player=person(g))
    await confirm(g, "gm remove", player=person(g))
    notified(g, "hero")
    await g.cmd("campaign join", sheet=sheet)
    review = await g.cmd("gm panel", who=GM, player=person(g))
    deny = await g.press(review, "Deny", who=GM)
    resume = await g.restart(deny, "Confirm", who=GM)
    private(g)
    prompt = await g.press(resume, "Resume", who=GM)
    await g.press(prompt, "Confirm", who=GM)
    notified(g, "hero")
    await g.cmd("campaign join", sheet=sheet)
    await confirm(g, "gm remove", player=person(g))
    notified(g, "hero")
    await g.cmd("campaign join", sheet=sheet)
    await g.cmd("gm invite", who=GM, player=person(g))
    notified(g, "hero")


async def cast(g):
    await enter(g)
    n = scalar(g, "SELECT character_id FROM characters")
    await g.cmd("campaign create", name="Harbor", who=GM)
    await g.cmd("gm invite", player=person(g), who=GM)
    notified(g, "hero")
    await g.cmd("campaign join", sheet=str(n))
    assert scalar(g, "SELECT count(*) FROM campaign_cast WHERE status='active'") == 1
    return n


async def confirm(g, name, who=GM, feed=(), **kw):
    post = await g.cmd(name, who=who, **kw)
    assert post.has("Confirm"), messages(g)
    return await g.press(post, "Confirm", who=who, feed=feed)


def state(g):
    return json.loads(scalar(g, "SELECT balances FROM campaign_counts ORDER BY revision DESC LIMIT 1"))


async def balances(g):
    n = await cast(g)
    await g.cmd("campaign info")
    await confirm(g, "gm session", feed=[2])
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])
    assert state(g) == dict(light=0, dark=2) and "Passed" not in messages(g) and "Failed" not in messages(g)
    await confirm(g, "destiny set", light=3, dark=2, reason="New tide")
    assert state(g) == dict(light=3, dark=2)
    await confirm(g, "destiny reserve", sheet=n)
    notified(g, "hero")
    await g.cmd("destiny view")
    assert "against" in messages(g)
    await confirm(g, "test", "hero", subject="kite_mending", difficulty="still", destiny=True, feed=[1]*4)
    assert state(g) == dict(light=3, dark=2)
    notified(g, GM)
    assert scalar(g, "SELECT count(*) FROM tests JOIN campaign_counts USING(request,campaign_id)") == 2
    await confirm(g, "cast adjust", sheet=n, field="wounds", amount=8, reason="Rocks")
    notified(g, "hero")
    assert "Critical Injury" in messages(g)
    await g.cmd("gm sheet", sheet=n, who=GM)
    assert "Lost spool" not in messages(g)
    await g.cmd("rolls")


async def secret(g):
    n = await cast(g)
    await confirm(g, "destiny set", light=3, dark=2, reason="Harbor")
    post = await confirm(g, "gm test", sheet=n, subject="kite_mending", difficulty="still",
                         destiny=True, feed=[1]*4)
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])
    assert post.has("Reveal"), messages(g)
    public = str([m for m in g.line["messages"] if not m["private"]])
    assert not any(word in public for word in ("Kite", "Passed", "Failed", "Mint", "Stone"))
    number = scalar(g, "SELECT test_id FROM tests")
    for actor in ("hero", "peer"):
        await g.cmd("rolls", **g.shown(number), who=actor)
        assert "Kite" not in messages(g)
    await g.cmd("destiny view")
    assert "Kite" not in messages(g)
    await g.press(post, "Reveal", who=GM)
    assert "Kite" in messages(g)
    await g.cmd("rolls", **g.shown(number))
    assert "Kite" in messages(g)
    await confirm(g, "destiny reserve", "hero")
    notified(g, GM)
    post = await confirm(g, "gm test", subject="Dusk", pool="1 Mint", destiny=True, feed=[1, 1])
    assert state(g) == dict(light=5, dark=0)
    await g.restart(post, "Reveal", who=GM)
    assert "Dusk" in messages(g)


async def concurrent(g):
    n = await cast(g)
    await enter(g, "peer", "Bud")
    await g.cmd("gm invite", who=GM, player=person(g, "peer"))
    await g.cmd("campaign join", sheet=str(n + 1), who="peer")
    await confirm(g, "gm session", feed=[1, 2])
    assert state(g) == dict(light=1, dark=2)
    first = await g.cmd("test", subject="Dawn", pool="1 Mint", destiny=True)
    other = await g.cmd("test", subject="Twilight", pool="1 Mint", destiny=True, who="peer")
    await g.perform("hero", dict(press=g.address(*first.get("Confirm")),
                                overlap=dict(actor="peer", press=g.address(*other.get("Confirm"))),
                                overlap_followup=True, overlap_channel=True), feed=[1])
    assert "No free light" in messages(g), messages(g)
    assert state(g) == dict(light=0, dark=3) and scalar(g, "SELECT count(*) FROM tests") == 2
    await confirm(g, "destiny story", reason="Side passage")
    quote = await g.cmd("test", subject="Wind", pool="1 Mint", destiny=True)
    await confirm(g, "destiny set", light=1, dark=2, reason="Recount")
    await g.press(quote, "Confirm")
    assert scalar(g, "SELECT count(*) FROM tests") == 2
    await g.cmd("test", subject="wind_riding", difficulty="eclipse", destiny=True)
    assert "One point" in messages(g)
    ready = await g.cmd("test", subject="wind_riding", difficulty="eclipse")
    await g.restart(ready, "Confirm", feed=[1]*6)
    assert state(g) == dict(light=0, dark=3)
    await g.restart(ready, "Confirm")
    assert scalar(g, "SELECT count(*) FROM tests") == 3


async def response_rules(g, individual=False):
    panel = await g.cmd("gm panel", who=GM)
    page = await g.press(panel, "Rules", who=GM)
    edited = await g.option(page, g.r.MENU, (1,) if individual else (0,), who=GM)
    saved = await g.press(edited, "Save", who=GM)
    assert saved.get("Save")[2].disabled and "Rules saved" in messages(g), messages(g)


async def rule_control(g, step, fresh):
    from cases._campaign_rules import exercise
    await cast(g)
    if step in ("Confirm", "return"):
        await confirm(g, "destiny set", light=2, dark=1, reason="Fog")
        await confirm(g, "destiny reserve", "hero")
    page = await g.cmd("gm panel", who=GM)
    if step != "Rules":
        page = await g.press(page, "Rules", who=GM)
    if step in ("Save", "Confirm", "return", "Back"):
        page = await g.option(page, g.r.MENU, (0, 1), who=GM)
    if step in ("Confirm", "return"):
        page = await g.press(page, "Save", who=GM)
        assert "light hold" in messages(g) and str(g.uid("hero")) in messages(g)
    selected = None
    if step == "ticks":
        selected = (page.get(g.r.MENU)[2].options[1].value,)
        await response_rules(g)  # Other device saves target, this one edits answers.

    def verify(result, text):
        if step == "ticks":
            assert "You changed" in text and "on another copy of this screen. Kept the saved value" in text, text
            assert all(o.default for o in result.get(g.r.MENU)[2].options)
            assert not result.get("Save")[2].disabled and "unsaved until" in text
        if step == "Back":
            assert ("Ticked but not saved — Only the targeted player can answer an NPC, "
                    "Each eligible player can answer once") in text, text
            assert text.count("Rules · You left without pressing Save. Your saved choices are unchanged.") == 1, text
        if step == "return":
            assert not result.get("Save")[2].disabled and "Your saved choices are unchanged." not in text

    key = g.r.MENU if selected else "Back" if step == "return" else step
    await exercise(g, page, key, GM, fresh, value=selected, verify=verify, saved=step in ("Save", "Confirm"),
                   leave=("Rules · Not saved: you left before confirming. Your saved choices are unchanged.",
                          "Ticked but not saved — Only the targeted player can answer an NPC, "
                          "Each eligible player can answer once") if step == "return" else ())
    if step in ("Confirm", "return"):
        held = scalar(g, "SELECT holds FROM campaign_counts ORDER BY revision DESC LIMIT 1")
        assert (held == "[]") == (step == "Confirm" and not fresh)
        assert state(g) == dict(light=2, dark=1)
        await g.cmd("destiny view")
        text = messages(g)
        assert ("Reservation released" in text) == (step == "Confirm" and not fresh) and "departure" not in text


async def rule_release(g):
    await cast(g)
    await confirm(g, "destiny set", light=2, dark=1, reason="Fog")
    await confirm(g, "destiny reserve", "hero")
    panel = await g.cmd("gm panel", who=GM)
    page = await g.press(panel, "Rules", who=GM)
    edit = await g.option(page, g.r.MENU, (0, 1), who=GM)
    warning = await g.press(edit, "Save", who=GM)
    await g.press(warning, "Confirm", who=GM)
    notified(g, "hero")


async def archive(g):
    n = await cast(g)
    cid = scalar(g, "SELECT campaign_id FROM campaign_cast")
    await confirm(g, "destiny set", light=2, dark=1, reason="Rocks")
    await response_rules(g)
    await confirm(g, "destiny reserve", "hero")
    await g.cmd("test", who=GM, subject="Passage", pool="1 Mint")
    assert "target" in messages(g)
    await confirm(g, "test", subject="Passage", pool="1 Mint", target=n, feed=[1, 1])
    await confirm(g, "destiny reserve", sheet=n)
    await confirm(g, "destiny withdraw", sheet=n)
    await confirm(g, "destiny reserve", sheet=n)
    pending = await g.cmd("test", subject="kite_mending", difficulty="still", destiny=True)
    await confirm(g, "gm end")
    await g.restart(pending, "Confirm")
    assert scalar(g, "SELECT count(*) FROM tests") == 1
    assert scalar(g, "SELECT holds FROM campaign_counts ORDER BY revision DESC LIMIT 1") == "[]"
    await g.cmd("destiny view", campaign=cid)
    assert "Archived" in messages(g) and "Dark 2" in messages(g), messages(g)
    await g.cmd("destiny view", campaign=cid, who="peer")
    assert "Dark 2" not in messages(g)


async def requests(g):
    await g.cmd("campaign create", name="Sky", who=GM)
    await g.cmd("gm rename", name="Dusk", who=GM)
    await g.cmd("gm assistant", who=GM, player=person(g, "peer"), enabled=True)
    await g.cmd("sheet", name="Leaf")
    await g.cmd("help")
    await g.cmd("campaign join", sheet=str(scalar(g, "SELECT character_id FROM characters")))
    assert "finished" in messages(g)
    await enter(g)
    n = scalar(g, "SELECT max(character_id) FROM characters")
    await g.cmd("campaign join", sheet=str(n))
    notified(g, GM)
    panel = await g.cmd("gm panel", who=GM)
    review = await g.option(panel, g.r.MENU, who=GM)
    await g.press(review, "Approve", who=GM)
    notified(g, "hero")
    await g.cmd("help", who=GM)
    await g.cmd("help")
    for index in range(2, 5):
        await g.option(await g.cmd("help"), g.r.MENU, index)
    await confirm(g, "cast adjust", "peer", sheet=n, field="strain", amount=7, reason="Heat")
    await confirm(g, "gm remove", player=person(g))
    notified(g, "hero")
    await g.cmd("gm channel", who=GM, link=False)
    await g.cmd("gm channel", who=GM)


async def held_by_assistant(g):
    n = await cast(g)
    await confirm(g, "destiny set", light=2, dark=2, reason="Drift")
    await g.cmd("gm assistant", who=GM, player=person(g, "peer"), enabled=True)
    await confirm(g, "destiny reserve", "peer", sheet=n)
    return n


async def assistant_press(g, choice, fresh):
    """The assistant cannot answer the GM's prompt, and only the first Confirm releases the hold."""
    n = await held_by_assistant(g)
    peer = str(g.uid("peer"))
    hold = f"<@{peer}>’s dark hold against Pip (#{n})"
    ask = await g.cmd("gm assistant", who=GM, player=person(g, "peer"), enabled=False)
    assert hold in messages(g) and "will be released" in messages(g)

    def check(status, reply, *, announce=False):
        removed = status == "answered"
        role, = g.db.execute("SELECT role,status FROM campaign_people WHERE user_id=?", (peer,))
        assert tuple(role) == ("assistant", "removed" if removed else "active")
        holds = json.loads(scalar(g, "SELECT holds FROM campaign_counts ORDER BY revision DESC LIMIT 1"))
        assert holds == ([] if removed else [dict(name="dark", actor=peer, character=n)]), holds
        assert state(g) == dict(light=2, dark=2)
        assert scalar(g, "SELECT count(*) FROM campaign_counts WHERE operation='release'") == int(removed)
        assert scalar(g, "SELECT count(*) FROM events WHERE kind='assistant_remove'") == int(removed)
        decision, = g.db.execute("SELECT status,answer,answered_by FROM question_records WHERE kind='campaign.assistant'")
        assert tuple(decision) == ((status, None, None) if status == "open" else
                                   (status, choice.lower(), str(g.uid(GM))))
        replies = [m["content"] for m in g.line["messages"] if m["private"] and m.get("content")]
        public = [m for m in g.line["messages"] if not m["private"] and m["kind"] != "defer"]
        assert len(replies) == 1 and reply in replies[0], messages(g)
        if announce:
            notified(g, "peer")
            assert len(public) == 1 and public[0]["content"] == replies[0], messages(g)
            assert replies[0].count(hold + " was released.") == 1
        else:
            assert not public and "was released" not in replies[0], messages(g)

    if fresh:
        await g.restart(ask, choice, who=GM)
    else:
        await g.press(ask, choice, who="peer")
        check("open", "Only the person who opened this can use it.")
        await g.press(ask, choice, who=GM)
    if choice == "Confirm":
        check("answered", "is no longer an assistant GM", announce=True)
        status, repeated = "answered", "This was already saved."
    else:
        check("withdrawn", "Cancelled.")
        status, repeated = "withdrawn", "This was already cancelled."
    if not fresh:
        await g.press(ask, choice, who=GM)
        check(status, repeated)
        await g.restart(ask, choice, who=GM)
        check(status, repeated)


async def assistant_review(g):
    n = await held_by_assistant(g)
    ask = await g.cmd("gm assistant", who=GM, player=person(g, "peer"), enabled=False)
    await confirm(g, "destiny withdraw", "peer", sheet=n)
    assert not any(m.get("mentions", {}).get("users") for m in g.line["messages"])
    assert "was released" not in messages(g)
    again = await g.restart(ask, "Confirm", who=GM)
    assert again.has("Confirm") and "will be released" not in messages(g), messages(g)
    await g.press(again, "Cancel", who=GM)
    await confirm(g, "destiny reserve", "peer", sheet=n)
    assert state(g) == dict(light=2, dark=2)


async def release(g, action="leave"):
    n = await held_by_assistant(g)
    holder = f"<@{g.uid('peer')}>’s dark hold against Pip (#{n})"
    if action == "leave":
        ask = await g.cmd("campaign leave", who="peer")
        actor = "peer"
    else:
        ask = await g.cmd("gm assistant", who=GM, player=person(g, "peer"), enabled=False)
        actor = GM
    assert holder in messages(g) and "will be released" in messages(g)
    assert scalar(g, "SELECT holds FROM campaign_counts ORDER BY revision DESC LIMIT 1") != "[]"
    await g.restart(ask, "Confirm", who=actor)
    for hidden in (False, True):
        result = "".join(m.get("content") or "" for m in g.line["messages"] if m["private"] == hidden)
        assert holder + " was released" in result and "will be released" not in result, result
    assert scalar(g, "SELECT holds FROM campaign_counts ORDER BY revision DESC LIMIT 1") == "[]"
    await confirm(g, "destiny reserve", "hero")
    await confirm(g, "destiny reserve", sheet=n)
    who = "hero" if action == "leave" else GM
    options = {"player": person(g)} if action == "remove" else {}
    ask = await g.cmd("campaign leave" if action == "leave" else "gm " + action, who=who, **options)
    light = f"<@{g.uid('hero')}>’s light hold against the GM"
    dark = f"<@{g.uid(GM)}>’s dark hold against Pip (#{n})"
    assert light in messages(g) and dark in messages(g) and "will be released" in messages(g), messages(g)
    await g.restart(ask, "Confirm", who=who)
    post = "".join(m.get("content") or "" for m in g.line["messages"] if not m["private"])
    assert light + " was released" in post and dark + " was released" in post, messages(g)
    assert post.count("dark hold") == 1  # excludes the assistant's earlier release
    assert scalar(g, "SELECT holds FROM campaign_counts ORDER BY revision DESC LIMIT 1") == "[]"
    assert state(g) == dict(light=2, dark=2)


async def refusals(g):
    n = await cast(g)
    await g.cmd("gm session")
    private(g)
    await g.cmd("test", who="peer", subject="Spark", pool="1 Mint", destiny=True)
    assert "cast" in messages(g)
    await confirm(g, "destiny set", light=1, dark=1, reason="Quiet")
    await confirm(g, "destiny story", "hero", reason="Found shelter")
    assert state(g) == dict(light=0, dark=2)
    await confirm(g, "destiny reserve", sheet=n)
    await g.cmd("destiny withdraw")
    assert "Only the person" in messages(g)
    await g.cmd("gm test", sheet=n, subject="kite_mending", difficulty="still", destiny=True, who=GM)
    assert "One point" in messages(g)
    await g.autocomplete("gm test", "sheet", "Pip", who=GM)
    await g.autocomplete("destiny reserve", "sheet", "", who=GM)
    await g.autocomplete("gm test", "subject", "kite", who=GM)
    await g.autocomplete("gm test", "difficulty", "still", who=GM)
    await g.cmd("gm test", subject="Dusk", pool="1 Mint", who="peer")
    private(g)
    assert "Only a GM of this campaign can use this." in messages(g)
    await confirm(g, "test", GM, subject="Dusk", pool="1 Mint", destiny=True, feed=[1])
    assert state(g) == dict(light=1, dark=1)


async def two_offers(g):
    from cases.eote_guidance import ready
    await g.cmd("campaign create", name="Quay", who=GM)
    await g.cmd("gm invite", who=GM, player=person(g))
    await g.cmd("gm channel", link=False, who=GM)
    await g.cmd("campaign create", name="Bay", who="peer")
    page = await g.press(await g.press(await ready(g), "Finish"), "Confirm", feed=[3, 2])
    original = page.get("Join Quay")[2].custom_id
    remaining = await g.restart(page, "Join Bay")
    assert not remaining.has("Join Bay")
    assert remaining.get("Join Quay")[2].custom_id == original
    joined = await g.press(remaining, "Join Quay")
    assert not joined.has("Join Bay") and not joined.has("Join Quay")
    assert scalar(g, "SELECT count(*) FROM campaign_cast WHERE status='active'") == 1


async def offered(g):
    from cases.eote_guidance import ready
    await g.cmd("campaign create", name="Quay", who=GM)
    await g.cmd("gm invite", who=GM, player=person(g))
    review = await ready(g)
    listing = await g.cmd("sheet")
    assert listing.has("~· draft")
    page = await g.press(await g.press(review, "Finish"), "Confirm", feed=[3, 2])
    assert page.get("Join Quay")[2].style.name == "success"
    await g.restart(page, "Join Quay")
    assert scalar(g, "SELECT count(*) FROM campaign_cast WHERE status='active'") == 1
    events = scalar(g, "SELECT count(*) FROM events")
    await g.restart(page, "Join Quay")
    assert scalar(g, "SELECT count(*) FROM events") == events
    assert "Nothing was saved by this press" in messages(g) and "/sheet" in messages(g)
    assert scalar(g, "SELECT count(*) FROM campaign_cast WHERE status='active'") == 1
    assert g.line["messages"] and all(m["private"] for m in g.line["messages"])
    await g.cmd("gm sheet", who=GM, sheet=str(scalar(g, "SELECT character_id FROM characters")))
    assert "Fog 11" in messages(g) and "Foam" not in messages(g)


def register(add):
    add("two_offers", two_offers)
    add("offered", offered)
    add("rule_release", rule_release)
    for step in ("Rules", "ticks", "Save", "Back", "Confirm", "return"):
        for fresh in (False, True):
            add(f"rules.{step}.{fresh}", rule_control, step, fresh)
    for choice in ("Confirm", "Cancel"):
        add("assistant." + choice.lower(), assistant_press, choice, False)
        add("assistant." + choice.lower() + ".fresh", assistant_press, choice, True)
    for action in ("remove", "end"):
        add("release." + action, release, action)
    for case in (balances, secret, concurrent, archive, requests, release, refusals, assistants, assistant_review, standing,
                 refused_notices):
        add(case.__name__, case)
