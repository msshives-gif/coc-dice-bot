"""Discord's limits (engine/discord/limits.py): fitting text, paging items, checking a payload."""
import discord
import pytest

from engine.discord import limits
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
    with pytest.raises(limits.TooLarge, match="menu options 26 is not between 1 and 25"):
        check_controls(view)
    with pytest.raises(limits.TooLarge, match="content 2001 exceeds 2000"):
        check_controls(None, ("x" * 2001,))
    embed = discord.Embed(description="d").add_field(name="n", value="v" * 1025)
    with pytest.raises(limits.TooLarge, match="field value 1025 exceeds 1024"):
        check_controls(None, sent={"embed": embed})
    check_controls(None, sent={"embed": discord.Embed(title=" " + "A" * 256)})     # Discord trims the ends
    twice = discord.ui.View()
    for _ in range(2):
        twice.add_item(discord.ui.Button(label="Go", custom_id="repeat"))
    with pytest.raises(limits.TooLarge, match="repeated custom id"):
        check_controls(twice)
    with pytest.raises(limits.TooLarge, match="max_values 26 above its 1 options"):
        limits.preflight({"components": [{"type": 1, "components": [
            {"type": 3, "custom_id": "m", "options": [{"label": "a", "value": "a"}], "max_values": 26}]}]})
    with pytest.raises(limits.TooLarge, match="radio group options 1 is not between 2 and 10"):
        limits.preflight({"title": "t", "custom_id": "f", "components": [{"type": 18, "label": "Pick", "component": {
            "type": 21, "custom_id": "r", "options": [{"label": "a", "value": "a"}]}}]})
    with pytest.raises(limits.TooLarge, match="text min_length 4001"):
        limits.preflight({"title": "t", "custom_id": "f", "components": [{"type": 1, "components": [
            {"type": 4, "custom_id": "i", "label": "x", "min_length": 4001}]}]})
    with pytest.raises(limits.TooLarge, match="form fields 0"):
        limits.preflight({"title": "t", "custom_id": "f", "components": []})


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
    assert limits.distinct(["aXa", "aYa"], 1, separators=()) == ["a", "a"]       # no room even for a digit: a clash
    assert limits.distinct(["aXa", "aYa", "aZa"], 2, separators=()) == ["…a", "a1", "a…"]   # numbered: "1" fits
    assert limits.fit("Wound #12345", 8, separators=()) == "Wound …"               # never "#" without its digits
    assert limits.fit("Critical Wound #123456 end", 11, keep="end", separators=()) == "… end"


def test_preflight_reads_discords_defaults_and_the_forms_own_id():
    three = [{"label": x, "value": x} for x in "abc"]
    limits.preflight({"title": "T", "custom_id": "f", "components": [{"type": 18, "label": "Pick", "component": {
        "type": 22, "custom_id": "cb", "min_values": 2, "options": three}}]})     # max_values left out: 3
    with pytest.raises(limits.TooLarge, match="form's custom id is empty"):
        limits.preflight({"title": "T", "custom_id": "", "components": [{"type": 1, "components": [
            {"type": 4, "custom_id": "i", "label": "x"}]}]})
