"""Run the four invented installations once in an isolated, offline interpreter."""
import asyncio
from dataclasses import replace
from itertools import combinations, permutations
import json
from pathlib import Path
import sys
from unittest import TestCase
from unittest.mock import patch


def _start(script=__file__, timeout=30):
    from tests import early
    return early.start(("universal merge", script), _child, early.environ(), script, timeout)


def _child(env, script, timeout):
    from tests import early
    result = early.run([sys.executable, "-I", "-B", script, str(early.folder())],
                       cwd=Path(__file__).resolve().parents[1], env=env, timeout=timeout)
    assert result.returncode == 0, result.stdout + result.stderr


def installation(folder, *, bad_maps=False):
    from apps.universal.main import descriptions
    from engine import config
    from engine.discord.universal import UniversalBot
    from tools.packages import GAMES, validate_content

    values = dict(GAMES="coc,im,mosh,eote", DISCORD_TOKEN="offline", BOT_APPLICATION_ID="432")
    for key in GAMES:
        data = folder / key
        data.mkdir()
        if key != "coc":
            source = Path(f"tests/{key}_fixture.json").read_bytes()
            if bad_maps:
                book = json.loads(source)
                if key == "im":
                    from imbot.content import validate
                    from tests.im_sheet_form import bindings
                    book["sheet_forms"] = bindings(validate(book))
                if key == "eote":
                    from tests.eote_sheet_form import bindings
                    book["sheet_forms"] = bindings()
                book["sheet_forms"]["character"][0]["kind"] = "invalid"
                source = json.dumps(book).encode()
            (data / f"{key}-content.json").write_bytes(source)
        values[key.upper() + "_DB_PATH"] = str(data / "test.db")
        values[key.upper() + "_SHEETS_DIR"] = str(data / "sheets")
    config.configure_universal(values)
    path = folder / "installation"
    client = UniversalBot(store=folder / "choices.db")
    loads = descriptions(values, path, GAMES)
    enabled = {k: lambda k=k: replace(loads[k](), data_dir=str(folder / k)) for k in loads}
    client.prepare(enabled, bot_settings=path, inventory=GAMES)
    assert client.check_inputs(validate_content) and not client.failed, client.failed
    client.open_games()
    assert set(client.started) == set(GAMES), client.failed
    return client


def real(client):
    from engine.discord import merged

    games = {k: merged.snapshot(client, k) for k in client.started}
    saved = json.loads(json.dumps(games))
    native = {"coc": "investigator", "im": "sheet", "mosh": "sheet", "eote": "sheet"}
    for key, own in native.items():
        assert client.projection([key]).payload == games[key]["roots"]
        root = next(r for r in games[key]["roots"] if r["name"] == "campaign")
        join = next(s for s in root["options"] if s["name"] == "join")
        assert [o["name"] for o in join["options"]] == [own, "campaign"]
        assert saved[key]["facts"]["campaign join"]["published_as"] == {own: "character"}
        del saved[key]["facts"]["campaign join"]  # Last confirmed before the rename.
    for n in range(2, 5):
        for keys in combinations(games, n):
            groups = merged.sources({k: games[k] for k in keys})
            stored = merged.sources({k: saved[k] for k in keys})
            for name, sources in groups.items():
                if len(sources) < 2 and name != "campaign":
                    continue
                layout = merged.merge(name, sources)
                assert not layout.missing, layout.missing
                assert layout == merged.merge(name, stored[name])
                for order in permutations(sources):
                    other = merged.merge(name, {k: sources[k] for k in order})
                    assert json.dumps(other.root) == json.dumps(layout.root)
                if name == "campaign":
                    published = next(r for r in client.projection(keys).payload if r["name"] == name)
                    assert published == layout.root
                    join = next(s for s in layout.root["options"] if s["name"] == "join")
                    character, campaign = join["options"]
                    assert character["name"] == "character" and character["type"] == 3
                    assert character["required"] and character["autocomplete"]
                    assert character["description"] == "Choose your character for this campaign."
                    assert campaign["name"] == "campaign" and not campaign["required"]
                    leaf = layout.leaves["campaign join"]
                    assert leaf.accepted["character"] == {k: native[k] for k in sources}
                    assert set(leaf.accepted) == {"character", "campaign"}
                    counts = {s["name"]: len(s["options"]) for s in layout.root["options"]}
                    expected = dict(create=(3 if "coc" in sources else 2) + (len(sources) > 1),
                                    info=0, join=2, leave=1)
                    if "mosh" in sources:
                        expected["required"] = 0
                        required = next(o for o in layout.root["options"] if o["name"] == "required")
                        if len(sources) > 1:
                            assert required["description"].startswith(client.titles["mosh"] + ": ")
                        assert len(required["description"]) <= 100
                    assert counts == expected
                elif name == "pdf":
                    shared = {"pdf export", "pdf import"}
                    extra = {"pdf party"} if "im" in sources else set()
                    assert set(layout.leaves) == shared | extra
                    for command in shared:
                        assert set(layout.leaves[command].own) == set(sources)
                    for command in extra:
                        assert set(layout.leaves[command].own) == {"im"}
                elif name == "cast":
                    assert len(layout.root["options"]) == 13
                    assert set(layout.leaves["cast damage"].own) == {"im"}
                    assert set(layout.leaves["cast encounter"].own) == {"eote"}
                elif name == "gm":
                    assert len(layout.root["options"]) == 16
                    assert len(layout.leaves["gm test"].declared) == 15
                    assert set(layout.leaves["gm session"].own) == {"im", "eote"}
                    award = next(s for s in layout.root["options"] if s["name"] == "award")
                    assert award["description"].endswith(layout.leaves["gm award"].own["im"]["description"])
                    pdf = layout.leaves["gm pdf"]
                    assert set(pdf.own) == {"im", "eote"}
                    assert pdf.declared == {key: dict.fromkeys(sources, key) for key in ("sheet", "campaign")}
                    command = next(s for s in layout.root["options"] if s["name"] == "pdf")
                    sheet, campaign = command["options"]
                    assert sheet["name"] == "sheet" and sheet["type"] == 4 and sheet["required"]
                    assert campaign["name"] == "campaign" and campaign["type"] == 3 and not campaign["required"]
                    assert sheet["autocomplete"] and campaign["autocomplete"]
                else:
                    test_options = {frozenset(("im", "mosh")): 19, frozenset(("im", "eote")): 23,
                                    frozenset(("mosh", "eote")): 14, frozenset(("im", "mosh", "eote")): 25}
                    attacks = {frozenset(("im", "mosh")): 22, frozenset(("im", "eote")): 22,
                               frozenset(("mosh", "eote")): 13, frozenset(("im", "mosh", "eote")): 25}
                    expected = dict(help=0, report=3, roll=2 if "coc" in sources else 1,
                                    rolls=2 + ("coc" in sources) + ("eote" in sources), sheet=3 + ("eote" in sources),
                                    answer=19, attack=attacks.get(frozenset(sources)), test=test_options.get(frozenset(sources)))
                    assert len(layout.root["options"]) == expected[name], name
                if name == "sheet" and "eote" in sources:
                    assert layout.leaves[name].accepted["open_build"] == {"eote": "open_build"}
                if name == "test" and "eote" in sources:
                    options = {item["name"]: item for item in layout.root["options"]}
                    assert options["adjustments"]["type"] == 3
                    description = options["target"]["description"]
                    assert description.startswith(client.titles["eote"] + ": ") and len(description) <= 100
                    assert options["target"]["autocomplete"]
                    if "mosh" in sources:
                        assert options["skill"]["description"] == client.titles["mosh"] + ": Choose a skill for this test."
                if name == "rolls":
                    code, = [o for o in layout.root["options"] if o["name"] == "code"]
                    assert code["type"] == 3 and not code["required"]
                    assert layout.leaves[name].accepted["code"] == dict.fromkeys(sources, "code")
                if name == "rolls" and "coc" in sources:
                    assert layout.leaves[name].accepted["number"]["coc"] == "roll"


def synthetic():
    from engine.discord import merged

    def option(name, kind=3, **kw):
        return dict(name=name, type=kind, description="Several words " * 7, **kw)

    def combine(a, b, *, facts=None, **kw):
        root = dict(name="test", type=1, description="Test")
        return merged.merge("test", {"b": ("Second title", dict(root, options=b), {}),
                                     "a": ("First title", dict(root, options=a, **kw), facts or {})})

    a = [option("only", required=True), option("switch", 5),
         option("own", required=True, min_length=1, max_length=40),
         option("pick", choices=[dict(name="One", value="a")])]
    b = [option("switch", 4, min_value=1, max_value=7),
         option("same", required=True, min_length=2, max_length=80),
         option("pick", choices=[dict(name="Two", value="b")])]
    result = combine(a, b, facts={"test": {"published_as": {"own": "same"}}})
    same, only, switch, pick = result.root["options"]
    assert same["required"] and same["min_length"] == 1 and same["max_length"] == 80
    assert result.leaves["test"].declared["same"] == {"a": "own", "b": "same"}
    assert not only["required"] and only["description"].startswith("First title: ")
    assert only["description"].endswith(("words…", "Several…")) and len(only["description"]) <= 100
    assert (switch["type"], switch["min_value"], switch["max_value"]) == (4, 0, 7)
    assert pick["autocomplete"] and "choices" not in pick
    many = [dict(name="Long" * 25, value=str(i)) for i in range(25)]
    for reason, left, right, kw in (
        ("default_member", [], [], dict(default_member_permissions="1")),
        ("localised", [option("x", name_localizations={})], [], {}),
        ("types", [option("x")], [option("x", 4)], {}),
        ("channel types", [option("x", 7)], [option("x", 7, channel_types=[1])], {}),
        ("26 options", [option(str(i)) for i in range(25)], [option("extra")], {}),
        ("26 choices", [option("x", choices=many + [dict(name="More", value="z")])], [], {}),
        ("8000", [option(str(i), choices=many) for i in range(4)], [], {}),
        ("hide", [option("x"), option("y")], [], dict(facts={"test": {"published_as": {"x": "y"}}})),
    ):
        with TestCase().assertRaisesRegex(merged.MergeRefused, reason):
            combine(left, right, **kw)


async def run(folder, check):
    import sqlite3
    from tests import conftest, test_launch_universal as base
    sys.addaudithook(base._audit)
    connect = sqlite3.connect

    def fast(path, *args, **kwargs):
        opener = connect if kwargs.get("uri") else conftest._connect_without_disk_waits
        return opener(path, *args, **kwargs)

    with patch.object(sqlite3, "connect", fast):
        client = installation(folder, bad_maps=check is declarations)
        try:
            await check(client)
        finally:
            await client.close()


async def declarations(client):
    from contextlib import closing
    import sqlite3
    from engine import config, launch
    from imbot import content as second
    from eotebot import content as fourth
    from moshbot import content as third

    for key, module in (("im", second), ("mosh", third), ("eote", fourth)):
        with launch.using(client.started[key]), closing(sqlite3.connect(client.database_paths[key])) as db:
            # Universal bootstrap passed None. Separate launches and offline migrations pass callbacks.
            for progress in (None, print):
                if progress:
                    module.load_content(db, config.settings, progress)
                installed = module.content()
                assert installed.skills and installed.invalid_forms == ("character",)
                assert set(installed.sheet_forms or {}) == {"im": {"party"}, "mosh": {"ship"}, "eote": set()}[key]
    real(client)
    synthetic()


if __name__ == "__main__":
    sys.stderr.reconfigure(encoding="utf8")
    sys.path.insert(0, str(Path.cwd()))
    from engine import launch
    launch.universal()
    asyncio.run(run(Path(sys.argv[1]), declarations))
else:
    from tests import early

    @early.ahead(_start)
    def test_merge():
        _start().result()
