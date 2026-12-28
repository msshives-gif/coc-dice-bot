"""A screen of the made-up game's own that keeps a layout of its own (a pattern book by letter) on the shared
listing: rows it chose, its captions, the page in the menu caption, its own search and filter, more letters
than one menu holds, its own buttons among the listing's, and a text space."""
import __main__ as kit
import re

import discord

from engine.discord import announcer, picker, pick_layout, pick_listing, pick_controls, replies
from engine.table import contracts
from engine.table.ticks import Many

LETTERS = [f"{chr(65 + n // 2)}{n % 2 + 1}" for n in range(30)]       # 30 letter groups: more than one menu
PATTERNS = [(f"p{n}", f"Pattern {n:02d} {'herringbone' if n % 3 else 'twill'}", LETTERS[n % 30]) for n in range(60)]
ROWS = {"entry": 0, "category": 1, "search": 2, "previous": 3, "next": 3}


class Book(announcer.View):
    """Not a sheets.Controls: the listing draws on any view."""

    def __init__(self, user, letter="", words="", page=0, space=None):
        super().__init__(timeout=900)
        self.user, self.letter, self.words, self.drawn = user, letter, words, {}
        shown = [p for p in PATTERNS if (not letter or p[2] == letter) and all(w in p[1] for w in words.split())]
        picks = contracts.Picks(tuple(contracts.Entry(key, name, "woven") for key, name, _ in shown),
                                tuple((key, f"Letter {key}") for key in LETTERS))
        self.add_item(discord.ui.Button(label="Favourites", row=2))         # the game's own, before Find
        layout = pick_layout.Layout(ROWS, "By letter…", False, ("◀ Letters", "Letters ▶"), ("◀", "▶"),
                               lambda at, count: "Patterns" + (f" (page {at}/{count})" if count > 1 else ""),
                               ("Find", "🔎"), filtered=True, clear=False)
        self.lines, self.spot = pick_listing.listing(
            self, picks, picker.Spot(category=letter, words=words, page=page), "en", title="Patterns",
            move=self.moved, search=self.find, pick=self.picked, layout=layout, space=space, drawn=self.drawn)
        self.add_item(discord.ui.Button(label="Done", row=2))               # the game's own, after Find
        pick_controls.in_rows(self)

    async def interaction_check(self, it):
        return it.user.id == self.user

    async def moved(self, it, there):
        book = Book(self.user, there.category, "" if there.category != self.letter else self.words, there.page)
        await replies.screen(it, "\n".join(filter(None, book.lines)), book)

    async def find(self, it, there):
        await replies.screen(it, "Searched", Book(self.user, words="twill"))

    async def picked(self, it, key):
        await replies.screen(it, f"Picked {key}")


async def check(bot):
    book = Book(kit.USER)
    kinds = [(type(item).__name__, item.row, getattr(item, "label", None) or item.placeholder) for item in book.children]
    assert kinds == [("Select", 0, "Patterns (page 1/3)"), ("Select", 1, "By letter…"), ("Button", 2, "Favourites"),
                     ("Button", 2, "Find"), ("Button", 2, "Done"), ("Button", 3, "◀"), ("Button", 3, "▶")], kinds
    assert set(book.drawn) == {"entry", "category", "every", "search", "previous", "next"} and book.drawn["every"] is None
    text = "\n".join(filter(None, book.lines))
    assert text.startswith("**Patterns (page 1/3)**\nPattern 00 twill · woven") and "1/3\n" not in text, text
    assert text.endswith("Choose an entry to see its card.") and book.children[5].disabled and book.drawn["search"].emoji.name == "🔎"
    letters = book.drawn["category"]
    assert [o.label for o in letters.options][:2] == ["Letter A1", "Letter A2"] and len(letters.options) == 24
    assert letters.options[-1].label == "Letters ▶" and not any(o.default for o in letters.options)
    _, second = await kit.press(bot, book, "▶")
    assert second.spot.page == 1 and second.children[0].placeholder == "Patterns (page 2/3)"
    # A turn of the letters opens the first letter of the next page; the menu then shows that page, chosen.
    text, later = await kit.chosen(bot, book, ">")
    assert later.letter == LETTERS[23] and text.startswith("**Patterns**\nPattern 23 herringbone") and "Letter" not in text
    options = later.drawn["category"].options
    assert options[-1].label == "◀ Letters"
    assert [o.label for o in options if o.default] == [f"Letter {LETTERS[23]}"] and len(options) == 8
    _, back = await kit.chosen(bot, later, "<")
    assert back.letter == LETTERS[0]
    # The host's own search and filter: nothing found is said by the listing, and no Clear search is drawn.
    text, found = await kit.press(bot, book, "Find")
    assert text == "Searched" and found.words == "twill"
    searched = "\n".join(filter(None, found.lines))
    assert "found" not in searched and "Category" not in searched and "Clear search" not in [
        getattr(item, "label", "") for item in found.children], searched
    assert (await kit.chosen(bot, found, "e:p3"))[0] == "Picked p3"
    # A text space: None is one message, 0 keeps the heading and the closing line whole and marks what it left.
    tight = "\n".join(filter(None, Book(kit.USER, space=0).lines))
    assert re.fullmatch(r"\*\*Patterns \(page 1/\d+\)\*\*\n…\nChoose an entry to see its card.", tight), tight
    assert len(Book(kit.USER, space=None).drawn["entry"].options) == 25
    try:
        Book(kit.USER, space=-1)
    except ValueError:
        pass
    else:
        raise AssertionError("A negative space was drawn")
    await edges()


async def nothing(it, there=None):
    pass


def drawn_text(picks, space, **kwargs):
    view = announcer.View(timeout=900)
    controls = {}
    lines, _ = pick_listing.listing(view, picks, kwargs.pop("spot", picker.Spot()), "en", title="List", move=nothing,
                              search=None, space=space, drawn=controls, **kwargs)
    return "\n".join(filter(None, lines)), controls


async def edges():
    """The exact edge of a text space, a ticked list in a space, bool, a reused dict and automatic rows."""
    long = contracts.Picks(tuple(contracts.Entry(f"k{n}", f"{n:02d} " + "w" * 95, "d" * (81 if n == 0 else 59))
                                 for n in range(25)))
    text, controls = drawn_text(long, 4096, spot=picker.Spot(room=5100), notes=("Info",), after=("End",),
                                layout=pick_layout.Layout(position=lambda at, count: "List"))
    assert len(text) <= 4096 and "\n…\n" in text and len(controls["entry"].options) == 25, len(text)
    one = contracts.Picks((contracts.Entry("k0", "x" * 60),), note="A note that fits when it can")
    full = len(drawn_text(one, None)[0])
    for space in range(full + 40):      # each width holds at most that many characters, above the minimum
        text = drawn_text(one, space)[0]
        assert len(text) <= max(space, len("**List**\n…\nChoose an entry to see its card.")), (space, text)
        assert ("x" * 60 in text) == (space >= full - len("\nA note that fits when it can")), (space, text)
    ticked = contracts.Picks((contracts.Entry("k0", "x" * 60),), many=Many(2, 0, ("k0",)))
    text, controls = drawn_text(ticked, 0, ticked=("k0",), tick=nothing)
    assert "x" * 60 not in text and "\n…" in text and [o.default for o in controls["entry"].options] == [True], text
    # Notes handed over as an iterator: the reason for a hidden entry is still said once.
    hidden = contracts.Picks((), hidden=(contracts.Entry("g", "Glock"),), hidden_note="Reason")
    text = drawn_text(hidden, None, spot=picker.Spot(words="glock"), notes=iter(["Reason"]))[0]
    assert text.count("Reason") == 1, text
    for wrong in (True, False, 1.0, "9"):
        try:
            drawn_text(one, wrong)
        except ValueError:
            continue
        raise AssertionError(f"space {wrong!r} was drawn")
    many = contracts.Picks(tuple(contracts.Entry(f"k{n}", f"Entry {n}") for n in range(28)))
    controls = drawn_text(many, None)[1]
    assert {"entry", "previous", "next"} <= set(controls)
    controls = {"stale": None}
    view = announcer.View(timeout=900)
    pick_listing.listing(view, contracts.Picks(()), picker.Spot(), "en", title="List", move=nothing, search=None,
                   drawn=controls)
    assert controls == {}, controls
    view = announcer.View(timeout=900)
    view.add_item(discord.ui.Button(label="auto"))
    view.add_item(discord.ui.Button(label="placed", row=0))
    try:
        pick_controls.in_rows(view)
    except ValueError:
        pass
    else:
        raise AssertionError("in_rows reordered a control Discord places by itself")
