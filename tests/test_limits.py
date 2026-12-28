"""Discord's limits: fitting text and paging items (engine/text/limits.py), checking a payload
(engine/discord/limits.py)."""
import discord
import pytest

from engine.discord.limits import TooLarge, preflight
from engine.text import limits
from tests.fakes import check_controls


def test_fit_keeps_whole_lines_entries_and_words_and_never_cuts_a_number():
    wounds = ("You leave whole handprints. · from Critical Wound #2; Critical Wound #3; Critical Wound #4; "
              "Critical Wound #5 · until the next bell")
    assert limits.fit(wounds, 100, separators=(*limits.SEPARATORS, "; ")) == (
        "You leave whole handprints. · from Critical Wound #2; Critical Wound #3; Critical Wound #4…")
    assert limits.fit("A, " + "x" * 96 + ", Y", 100) == "A, " + "x" * 96 + "…"      # an entry ending at the limit
    assert limits.fit("Header\n" + "word " * 180, 60) == "Header\n" + " ".join(["word"] * 10) + "…"
    assert limits.fit("Characteristics 1 · " + "A" * 34, 45, separators=()) == "Characteristics 1 · " + "A" * 24 + "…"
    assert limits.fit("A" * 95 + "12345678", 100) == "A" * 95 + "…"                 # out of the number
    assert limits.fit("甲、乙、丙丙丙", 5, mark="") == "甲、乙"
    entries = "Arm · Critical Wound #123456 · Leg · Critical Wound #654321"
    assert limits.fit(entries, 40, keep="end") == "…Leg · Critical Wound #654321"
    assert limits.fit("short", 10) == "short"
    red, blue = "Spend, Red " + "X" * 80, "Spend, Blue " + "X" * 80
    assert len(set(limits.distinct([red, blue], 80))) == 2                           # two choices, two labels
    assert len(set(limits.distinct(["X" * 90 + "a", "X" * 90 + "b"], 80, separators=()))) == 2


def test_pages_keep_every_item_by_count_and_length():
    assert limits.pages([], 25) == [()]
    assert limits.pages(range(27), 25) == [tuple(range(25)), (25, 26)]
    words = ["aa", "bbbbbbbbbb", "c", "dd"]
    assert limits.pages(words, 25, measure=len, limit=4) == [("aa",), ("bbbbbbbbbb",), ("c", "dd")]
    assert limits.page_of(limits.pages(range(30), 25), 27) == 1


def test_check_controls_refuses_what_discord_would():
    view = discord.ui.View()
    view.add_item(discord.ui.Select(custom_id="x", options=[discord.SelectOption(label=str(n)) for n in range(25)]))
    view.children[0].options.append(discord.SelectOption(label="26"))
    with pytest.raises(TooLarge, match="menu options 26 is not between 1 and 25"):
        check_controls(view)
    with pytest.raises(TooLarge, match="content 2001 exceeds 2000"):
        check_controls(None, ("x" * 2001,))
    embed = discord.Embed(description="d").add_field(name="n", value="v" * 1025)
    with pytest.raises(TooLarge, match="field value 1025 exceeds 1024"):
        check_controls(None, sent={"embed": embed})
    check_controls(None, sent={"embed": discord.Embed(title=" " + "A" * 256)})     # Discord trims the ends
    twice = discord.ui.View()
    for _ in range(2):
        twice.add_item(discord.ui.Button(label="Go", custom_id="repeat"))
    with pytest.raises(TooLarge, match="repeated custom id"):
        check_controls(twice)
    with pytest.raises(TooLarge, match="max_values 26 above its 1 options"):
        preflight({"components": [{"type": 1, "components": [
            {"type": 3, "custom_id": "m", "options": [{"label": "a", "value": "a"}], "max_values": 26}]}]})
    with pytest.raises(TooLarge, match="radio group options 1 is not between 2 and 10"):
        preflight({"title": "t", "custom_id": "f", "components": [{"type": 18, "label": "Pick", "component": {
            "type": 21, "custom_id": "r", "options": [{"label": "a", "value": "a"}]}}]})
    with pytest.raises(TooLarge, match="text min_length 4001"):
        preflight({"title": "t", "custom_id": "f", "components": [{"type": 1, "components": [
            {"type": 4, "custom_id": "i", "label": "x", "min_length": 4001}]}]})
    with pytest.raises(TooLarge, match="form fields 0"):
        preflight({"title": "t", "custom_id": "f", "components": []})


def test_a_sections_menu_keeps_whole_wounds_and_tells_two_choices_apart():
    from types import SimpleNamespace
    from engine.discord import sheets
    from engine.table.contracts import Row
    view = sheets.Controls(SimpleNamespace(user=SimpleNamespace(id=1), channel_id=2))
    line = ("You leave whole handprints. · from Critical Wound #2; Critical Wound #3; Critical Wound #4; "
            "Critical Wound #5 · until the next bell")
    view.choose([Row(7, "Inky (Blotted)", line), Row(8, "Inky (Blotted)", line)], 0, "Conditions", None)
    menu = view.children[0]
    assert menu.options[0].description.endswith("Critical Wound #3; Critical Wound #4…")
    view.add("Spend, Red " + "X" * 80, None)
    view.add("Spend, Blue " + "X" * 80, None)
    view.add("Burn " + "Y" * 90 + " 1", None)
    view.add("Burn " + "Y" * 90 + " 2", None)
    labels = [item.label for item in view.children[1:]]
    assert len(set(labels)) == 4 and all(len(text) <= 80 for text in labels), labels


def test_distinct_is_distinct_across_the_whole_result_and_within_the_limit():
    for texts, limit in ((["A" * 20 + "X" * 20, "A" * 20 + "Y" * 20, "B" * 20 + "X" * 20, "B" * 20 + "Z" * 20], 20),
                         (["A" * 20 + "tail", "A" * 20 + "other", "…AAAAAtail"], 10),
                         (["A" * 10 + "1" + "A" * 10, "A" * 10 + "2" + "A" * 10, "AAAAA… (1)"], 10),
                         (["aaabaaa", "aaacaaa"], 3)):
        out = limits.distinct(texts, limit, separators=())
        assert len(set(out)) == len(set(texts)) and all(len(text) <= limit for text in out), (texts, out)
        assert limits.distinct(texts, limit, separators=()) == out               # the same every time
    assert limits.distinct(["aXa", "aYa"], 1, separators=()) == ["…", "…"]       # no room even for a digit: a clash
    assert limits.distinct(["aXa", "aYa", "aZa"], 2, separators=()) == ["…a", "…1", "a…"]   # numbered: "1" fits
    assert limits.fit("Wound #12345", 8, separators=()) == "Wound…"                # never "#" without its digits
    assert limits.fit("Critical Wound #123456 end", 11, keep="end", separators=()) == "… end"
    assert limits.fit("Asked <t:1700000000:R> by Ada", 18, separators=()) == "Asked …"         # never inside <t:…>
    assert limits.fit("Ada asked <t:1700000000:R>", 12, keep="end", separators=()) == "…"
    # No room for any text: as much of the mark as fits, never a piece of a token; an empty mark keeps nothing.
    for limit, how, out in ((1, {}, "…"), (1, {"keep": "end"}, "…"), (2, {"mark": "..."}, ".."),
                            (2, {"mark": "...", "keep": "end"}, ".."), (3, {"mark": ""}, ""),
                            (5, {"separators": ("1",)}, "…")):
        assert limits.fit("<@1234> <t:123456789:R>", limit, **how) == out, (limit, how)
    assert limits.fit("The quick brown fox", 13, separators=()) == "The quick…"    # a word, though no list or line
    assert limits.fit("123456789", 5) == "…" and limits.fit("ab 123456789", 8, separators=()) == "ab …"
    dated = "<t:1716307200:f> — _fell_\n<t:1716308200:f> — **rose** later"
    assert limits.fit(dated, 40, lines_only=True) == "<t:1716307200:f> — _fell_…"   # whole lines only
    assert limits.fit(dated, 20, lines_only=True) == "…"


def test_a_card_draws_sections_a_numbered_footer_and_its_receipt_within_discords_limits():
    from engine.discord import cards
    from engine.table.records import Display, Footer, Section
    card = Display("T" * 300, 0xF1C40F, ("Target 60",), (("Note", "kept"),),
                   Footer("Check by Ada", "Masks", "12"), (Section("Sanity", ("lost 3",), (("Now", "57"), ("Max", "99"))),
                                                         Section(lines=("a reminder",))),
                   content="beside the card", receipt="Ammo: 5 left")
    embed = cards.draw(card, "en")
    assert len(embed.title) == limits.TITLE and embed.title.endswith(limits.MARK)
    assert embed.description == "Ammo: 5 left\nTarget 60" and embed.colour.value == 0xF1C40F
    assert [(f.name, f.value, f.inline) for f in embed.fields] == [
        ("Note", "kept", False), ("Sanity", "lost 3", False), ("Now", "57", True), ("Max", "99", True),
        (cards.UNNAMED, "a reminder", False)]
    assert embed.footer.text == "Check by Ada · Masks · Roll #12"
    assert cards.footer_text(Footer("检定者 Ada", "", "12"), "zh") == "检定者 Ada · 检定 #12"
    full = cards.draw(Display("t", 0, ("x" * 4090,), (), "Roll #1"), "en")
    assert not cards.with_receipt(full, "Ammo: 5 left") and full.description == "x" * 4090   # no room: sent alone
    under = cards.draw(Display("t", 0, ("  ", "l2"), (), "", receipt="R", receipt_at=1), "en")
    assert under.description == "  \nR\nl2"                       # under the first line, a blank one included
    for wrong in (Display("t", -1, (), (), ""), Display("t", 0, ["x"], (), ""), Display("", 0, (), (), ""),
                  Display("t", 0, (), (), Footer(number=12)),
                  Display("t", 0, (), (), "", tuple(Section("H", ("v",)) for _ in range(26)))):   # 26 fields
        with pytest.raises((TypeError, ValueError)):
            cards.draw(wrong, "en")
    # The whole card stays inside Discord's limits: the description gives way to the total, a blank field shows a
    # blank, and the roll's number is never the part of the footer that is cut.
    for card in (Display("T", 0, ("x" * 4096,), (("key", ""),), Footer("y" * 1904)),
                 Display("T", 0, ("x" * 4000,), (), Footer("Roll #8", "x" * 3000, "42"))):
        drawn = cards.draw(card, "en")
        preflight({"embeds": [drawn.to_dict()]})
    assert drawn.footer.text.endswith(" · Roll #42") and len(drawn.footer.text) == limits.FOOTER
    assert cards.footer_text(Footer("Roll #8", "x" * 3000, "42"), "zh").endswith(" · 检定 #42")
    with pytest.raises(TooLarge):
        cards.draw(Display("T", 0, (), tuple((str(n), "v" * 1024) for n in range(6)), ""), "en")


def test_preflight_reads_discords_defaults_and_the_forms_own_id():
    three = [{"label": x, "value": x} for x in "abc"]
    preflight({"title": "T", "custom_id": "f", "components": [{"type": 18, "label": "Pick", "component": {
        "type": 22, "custom_id": "cb", "min_values": 2, "options": three}}]})     # max_values left out: 3
    with pytest.raises(TooLarge, match="form's custom id is empty"):
        preflight({"title": "T", "custom_id": "", "components": [{"type": 1, "components": [
            {"type": 4, "custom_id": "i", "label": "x"}]}]})
