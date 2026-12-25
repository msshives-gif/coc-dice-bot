"""Offline checks for the shared controls and their installation requirements."""
import ast
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
from string import Formatter
import subprocess
import sys
import tempfile

from engine.text import i18n, neutral

ROOT = Path(__file__).resolve().parents[1]


def test_screens():
    env = {k: v for k, v in os.environ.items() if not k.startswith(("COC_", "DISCORD_", "PLEAT_"))}

    def exercise(*args):
        with tempfile.TemporaryDirectory() as folder:
            run = subprocess.run([sys.executable, "-I", "-B", "tests/screen_game.py", folder, *args],
                                 cwd=ROOT, env=env, capture_output=True, encoding="utf8", timeout=30)
            assert run.returncode == 0, run.stdout + run.stderr

    with ThreadPoolExecutor(max_workers=3) as worker:
        explicit = worker.submit(exercise, "frame")
        private, viewing = worker.submit(exercise), worker.submit(exercise, "view")   # view: a game that only reads
        exercise("rolls")
        private.result()
        viewing.result()
        explicit.result()


def _params(template):
    return {name for _, name, _, _ in Formatter().parse(template) if name is not None}


def test_engine_wording():
    keys = set()
    for path in (ROOT / "engine").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_bytes())):
            if isinstance(node, ast.Call) and node.args:
                name = ast.unparse(node.func).split(".")[-1]
                if name in ("render", "label", "Msg") and isinstance(node.args[0], ast.Constant):
                    keys.add(node.args[0].value)
            if isinstance(node, ast.For) and isinstance(node.iter, ast.Tuple):
                if any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "render"
                       and n.args and ast.unparse(n.args[0]) == ast.unparse(node.target) for n in ast.walk(node)):
                    keys.update(n.value for n in node.iter.elts if isinstance(n, ast.Constant))
    assert not keys - neutral.ENGLISH.keys()
    # Every shared key in every language the engine speaks, with the same parameters; a game's override keeps them.
    assert set(neutral.CATALOGUES) == {"en", "zh"}
    for lang, catalogue in neutral.CATALOGUES.items():
        assert catalogue.keys() == neutral.ENGLISH.keys(), lang
    for code, default in neutral.ENGLISH.items():
        for text in (*i18n.CATALOG.get(code, ()), *(c[code] for c in neutral.CATALOGUES.values())):
            assert text is None or _params(text) == _params(default), code


def test_a_two_language_note_is_fitted_as_shown_in_a_text_space():
    """In the combined display a note renders longer than its English. With a space at exactly the English length
    only the note gives way: the row and the menu stay whole and the text is within the space, ticked or not."""
    import asyncio

    from engine.discord import announcer, picker
    from engine.table.contracts import Entry, Picks
    from engine.table.ticks import Many
    from engine.text.i18n import Msg, render

    async def nothing(it, there=None):
        pass

    async def draw(picks, space, extra):
        view, drawn = announcer.View(timeout=900), {}
        lines, _ = picker.listing(view, picks, picker.Spot(), "both", title="List", move=nothing, search=None,
                                  choose_line=False, space=space, drawn=drawn, **extra)
        return "\n".join(filter(None, lines)), drawn

    english, both = render("browse_search", "en"), render("browse_search", "both")
    assert len(both) > len(english)
    for many, extra in ((None, {}), (Many(2, 0, ()), dict(ticked=(), tick=nothing))):
        row = (Entry("k0", "X"),)
        bare = len(asyncio.run(draw(Picks(row, many=many), None, extra))[0])
        space = bare + 1 + len(english)
        text, drawn = asyncio.run(draw(Picks(row, note=Msg("browse_search"), many=many), space, extra))
        assert len(text) <= space and "X" in text.split("\n") and "…" not in text.split("\n") and both not in text, text
        assert [o.label for o in drawn["entry"].options] == ["X"]


# A third language: the game writes only its own column; None is the engine's wording.
FRENCH = {key: (None, None, "x") for key in neutral.ENGLISH}


def test_start_up_needs_shared_wording_that_reads_in_every_language(monkeypatch):
    from dataclasses import replace
    from engine import launch
    game = launch.current()
    texts = replace(game.texts, languages={"en": "English", "zh": "简体中文", "fr": "Français"},
                    entries=f"{__name__}:FRENCH", replaces={})

    def refused(**replaces):
        try:
            i18n._load_texts(replace(game, texts=replace(texts, replaces=replaces)))
        except RuntimeError as exc:
            return str(exc)
        return None

    assert refused() is None and i18n._load_texts(replace(game, texts=texts))[0]["fr"] == "Français"
    for row in (("x", "y", ""), ("x", "y", "  "), (None, None, None)):
        assert refused(jr_denied=row) == ("Texts.languages declares fr, but the engine has no shared wording in fr. "
                                          "Add a fr column to these keys in Texts.entries: jr_denied.")
    assert refused(jr_denied=("", None, "x")).startswith("The en column of these keys in Texts.entries is blank")
    assert refused(lang_note=(123, "", None)).startswith("The en column of these keys in Texts.entries is blank")
    assert refused(lang_note=("", None, "x")) is None
    for row in (("x", "y"), "xyz"):
        assert refused(jr_denied=row).startswith("These shared keys in Texts.entries need one entry per language")
    # A game with two languages offers /language, which saves into the shared schema.
    pair = replace(game.texts, languages={"en": "English", "zh": "简体中文"})
    standalone = replace(game, texts=pair, schema=replace(game.schema, folders=("data/sql",)))
    try:
        i18n._load_texts(standalone)
    except RuntimeError as exc:
        assert "add engine/schema to Schema.folders" in str(exc)
    else:
        raise AssertionError("A two-language game without the shared schema started")
    # A column left None reads the engine's wording; the game's own column wins where it has one.
    monkeypatch.setitem(i18n.CATALOG, "jr_denied", (None, "仅此"))
    assert i18n.render("jr_denied", "en") == neutral.ENGLISH["jr_denied"] and i18n.render("jr_denied", "zh") == "仅此"


def test_ticks_in_both_languages():
    """A list ticked several at a time, in the first game's two languages: its lines and Clear, and the bound a
    press would pass, refused privately in the presser's language."""
    import asyncio
    from types import SimpleNamespace

    import discord
    from engine.discord import picker, sheets
    from engine.table.contracts import Entry, Picks
    from engine.table.ticks import Many
    from tests.fakes import fake_interaction

    picks = Picks(tuple(Entry(f"k{n}", f"Entry {n}") for n in range(30)), many=Many(2, 1, ("k0", "k29")))
    pressed = []

    async def tick(interaction, ticked):
        pressed.append(ticked)

    for lang, words in (("en", ("Ticked: 2 (choose 1 to 2).", "Also ticked, not shown here: Entry 29", "Clear ticks")),
                        ("zh", ("已勾选：2 项（可选 1 至 2 项）。", "已勾选但未在此显示：Entry 29", "清除勾选"))):
        it = fake_interaction(7)
        it.client, it.channel_id, it.locale = SimpleNamespace(db_path=None), 1, discord.Locale.chinese
        view = sheets.Controls(it)
        lines, _ = picker.listing(view, picks, picker.Spot(), lang, title="T", move=tick, search=None,
                                  ticked=picks.many.ticked, tick=tick)
        text = "\n".join(lines)
        assert words[0] in text and words[1] in text and words[2] in [getattr(b, "label", "") for b in view.children]
        menu, = [item for item in view.children if isinstance(item, discord.ui.Select)]
        menu._values = ["e:k0", "e:k1"]         # a third tick, as an old copy could send
        asyncio.run(menu.callback(it))
        assert pressed == [] and it.response.calls[0][1][0] == "⚠️ 最多只能勾选 2 项。请先取消勾选一项。"
