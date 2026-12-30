"""Discord refuses the whole command upload, and the bot then exits at start-up, when one command breaks a limit: a
description over 100 characters did that on 2026-12-19 (/keeper party, 101 characters). Every command, option and
choice the bot registers is checked here against the limits Discord enforces at the upload."""
import json
import re
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


def _problems(cmd, path, out, tree=None):
    name = (path + " " + cmd.name).strip()
    if tree is not None:
        from engine.discord.command_sets import MAX_CHARACTERS, command_size
        if command_size(cmd.to_dict(tree)) > MAX_CHARACTERS:
            out.append((name, "more than 8,000 characters"))
    if not 1 <= len(getattr(cmd, "description", "") or "") <= 100:
        out.append((name, "description"))
    if not 1 <= len(cmd.name) <= 32:
        out.append((name, "name"))
    params = getattr(cmd, "parameters", None) or []
    if len(params) > 25:
        out.append((name, "more than 25 options"))
    for p in params:
        if not 1 <= len(str(p.description or "")) <= 100:
            out.append((name + " " + p.name, "option description"))
        if not 1 <= len(p.name) <= 32:
            out.append((name + " " + p.name, "option name"))
        choices = getattr(p, "choices", None) or []
        if len(choices) > 25 or any(not 1 <= len(str(c.name)) <= 100 for c in choices):
            out.append((name + " " + p.name, "choices"))
    subs = getattr(cmd, "commands", None) or []
    if len(subs) > 25:
        out.append((name, "more than 25 subcommands"))
    for sub in subs:
        _problems(sub, name, out)


GUIDES = {"coc": ("README.md", "docs/GUIDE.md", "docs/PLAYER_GUIDE.md", "docs/KEEPER_GUIDE.md"),
          "im": ("docs/im-setup.md",), "mosh": ("docs/mothership-setup.md",),
          "eote": ("docs/eote-setup.md",)}
ROUTE = re.compile(r"(?<![a-zA-Z0-9_./}])/(?P<name>[a-zA-Z][a-zA-Z0-9_-]*)")
OPTION = re.compile(r"(?<![\w{<:：])([a-zA-Z][a-zA-Z0-9_-]*)[:：]")


def instructions(game):
    # Help cards and pages are catalogue entries too. Read the installed rows,
    # including composed strings, overrides and each enabled language's fallbacks.
    from engine.text import i18n, neutral
    for i, lang in enumerate(game.texts.languages):
        for key in sorted(i18n.CATALOG.keys() | neutral.ENGLISH.keys()):
            if key == "lang_current" and len(game.texts.languages) == 1:
                continue  # /language is only installed for multilingual games
            if key == "steps_open" and not game.uses("steps"):
                continue  # only the shared guided editor uses this recovery text
            row = i18n.CATALOG.get(key)
            body = row[i] if row and row[i] is not None else neutral.template(key, lang)
            yield f"{key}.{lang}", re.sub(r"\{option\}(?=[:：])", game.commands.roll_number, body)
    for path in GUIDES[game.key]:
        yield path, (ROOT / path).read_text(encoding="utf8")


# One inline route at a time. Separate markup spans, bold subcommands, line breaks, periods and slashes
# can split an instruction. Prose colons, options touching CJK text, omitted subcommands that look like
# options, other templates, runtime-built strings and installation notes are outside this check.
# Standalone routes catch unknown words before lowercase prose and option names are case-sensitive.
# A stray word after a group's leaf still passes.
def check_routes(tree, out):
    from engine.config import GAME
    roots = {cmd.name: cmd for cmd in tree.get_commands()}
    count = 0
    for source, body in instructions(GAME):
        for match in ROUTE.finditer(body):
            where = f"{source}:{body.count(chr(10), 0, match.start()) + 1}"
            root = roots.get(match["name"])
            rest = re.split(r"[/\n\x60。；;!?]|\.(?:\s|$)|\s{3,}|\*\*", body[match.end():], 1)[0]
            # Quick-reference lists also spell /group first | second option:value.
            parts = re.split(r"\|(?= +[a-z])", rest) if hasattr(root, "commands") else [rest]
            for tail in parts:
                count += 1
                route, cmd = "/" + match["name"], root
                while hasattr(cmd, "commands"):
                    part = re.match(r"\s+([a-z0-9_-]+)", tail)
                    if not part:
                        break  # a reference to the group as a whole
                    route += " " + part[1]
                    tail = tail[part.end():]
                    cmd = cmd.get_command(part[1])
                if not cmd:
                    out.append((where, route))
                    continue
                options = {p.display_name for p in getattr(cmd, "parameters", ())}
                # A first word even before lowercase prose can look like a subcommand. Allow shorthand for a real option.
                word = re.match(r"\s+([a-z][a-z0-9_-]*)(?=\s*$|\s+[a-z][\w-]*\b|\s+[A-Z][\w-]*[:：])", tail)
                prose = {"and", "or", "by", "here", "first", "again", "for", "to", "with", "in", "once",
                         "privately", "before", "there", "after", "without"}
                verbs = {("/rolls", "reopens"), ("/treat", "name"), ("/rest", "enter"), ("/sheet", "go"),
                         ("/sheet", "hold"), ("/reload", "refills"), ("/test", "uses"), ("/fumble", "rolls")}
                examples = {("/check", "spot"), ("/check", "embed"), ("/check", "dodge"), ("/roll", "d20")}
                if (cmd is root and word and word[1] not in options | prose
                        and (route, word[1]) not in verbs and not (source == "README.md" and (route, word[1]) in examples)):
                    out.append((where, f"{route} {word[1]}"))
                supplied = set()
                for option in OPTION.finditer(tail):
                    # A colon in running prose ("take it off: the ...") ends a clause.
                    prefix = tail[:option.start()]
                    if (tail[option.end():].startswith(" ") and ":" not in prefix
                            and re.search(r"\b[a-z]+ [a-z]+ $", prefix)):
                        continue
                    if option[1] == "Warden" and tail[option.start()-1:option.start()] == "(":
                        continue  # role label introducing a second route
                    supplied.add(option[1])
                    if option[1] not in options:
                        out.append((where, f"{route} {option[1]}:"))
                # A bare command can name a topic. CoC and IM still omit required options
                # in some printed examples. All games check unknown options.
                partial_routes = {"coc", "im"}
                if supplied and GAME.key not in partial_routes:
                    for parameter in getattr(cmd, "parameters", ()):
                        if parameter.required and parameter.display_name not in supplied:
                            out.append((where, f"{route} missing {parameter.display_name}:"))
    print(f"{GAME.key}: {count} routes")


if __name__ == "__main__":
    # Use the same registration as the reference inventory. Each process
    # chooses one game with its own offline harness and invented content.
    sys.path.insert(0, str(ROOT / "tools" / "proof"))
    import inventory

    tree = inventory.main()
    problems = []
    for command in tree.get_commands():
        _problems(command, "", problems, tree)
    if len(tree.get_commands()) > 100:
        problems.append(("registration", "more than 100 roots"))
    from engine.config import GAME
    if GAME.key in ("im", "eote"):
        gm = tree.get_command("gm")
        pdf = gm.get_command("pdf")
        assert pdf and {p.name: (p.required, p.autocomplete) for p in pdf.parameters} == {
            "sheet": (True, True), "campaign": (False, True)}
        if GAME.key == "im":
            assert len(gm.commands) == 16 and not gm.get_command("award-all")
            assert len(tree.get_command("cast").commands) == 9
            assert not tree.get_command("pdf").get_command("cast")
        else:
            assert not tree.get_command("cast").get_command("pdf")
    check_routes(tree, problems)
    print(json.dumps(problems))
    sys.exit(0)


from tests import early
from tests.fakes import HAVE_DISCORD
from tools.packages import GAMES


def _inventory(key, env):
    result = early.run(
        [sys.executable, "-I", "-B", "-X", "utf8", __file__, ".", str(early.folder() / "inventory"), "--game", key],
        cwd=ROOT, env=env, encoding="utf8", timeout=120)
    if result.returncode:
        raise AssertionError(f"--game {key}: {result.stderr}{result.stdout}")
    return key, json.loads(result.stdout.splitlines()[-1])


def start_inventories():
    """One child per game, started once per run and shared with test_proof."""
    env = early.environ()
    return [early.start(("inventory", key), _inventory, key, env) for key in GAMES]


def inventories():
    return dict(future.result() for future in start_inventories())


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
@early.ahead(start_inventories)
def test_command_limits_and_printed_routes():
    failures = {key: problems for key, problems in inventories().items() if problems}
    assert not failures, failures
