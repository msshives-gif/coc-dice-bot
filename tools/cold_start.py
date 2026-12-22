"""python tools/cold_start.py DIR [--json FILE]

Use the bot's virtual environment. Import each apps, cocbot and engine module first
in a fresh interpreter (four at once). Offer the game before testing engine
modules that can read settings or texts. Separately run the real setup_hook on
a disposable database with synthetic settings, no login, gateway or sync.
Resolve direct imports and module attributes in question_recovery.rebuild,
roll_question_recovery and dead_buttons, including local aliases. This does not exercise view factories,
computed attribute names or the contents of saved rows.

The JSON is the global Discord command payload plus extras and per-command
settings, suitable for an ordinary diff. Without --json it goes to stdout.
Diagnostics and timing go to stderr. Any failure exits 1, except a module listed
in OPTIONAL whose one optional dependency is not installed. Use trusted trees.
"""
import argparse
import ast
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import importlib
import inspect
import json
import os
from pathlib import Path
import sys
import time
from types import ModuleType
from unittest.mock import AsyncMock

if __name__ == "__main__" and sys.argv[1:2] == ["--child"]:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from imports import DISCORD_MODULES, files, edges
from offline import child, isolate

# Modules the bot itself never imports, each with the one dependency it may lack.
OPTIONAL = {"apps.dashboard.main": "fastapi"}


def restart_module(paths, *stems):
    """The one Discord module with the first of these file names, in whichever package it now sits."""
    for stem in stems:
        found = [m for m in paths if m.startswith(DISCORD_MODULES) and m.rpartition(".")[2] == stem]
        if len(found) == 1:
            return found[0]
        if found:
            raise SystemExit(f"restart check: more than one module named {stem}: {sorted(found)}")
    raise SystemExit(f"restart check: no module named {' or '.join(stems)} under apps/discord_bot or engine/discord")


def resolve_views():
    root = Path.cwd()
    paths = files(root)
    checked, failures = set(), []
    dispatcher = restart_module(paths, "question_recovery", "questions")
    sources = [dispatcher, restart_module(paths, "dead_buttons")]
    # Older checkouts keep the roll branches in rebuild itself.
    if any(m.endswith(".roll_question_recovery") for m in paths):
        sources.append(restart_module(paths, "roll_question_recovery"))
    for source in sources:
        tree = ast.parse((root / paths[source]).read_bytes())
        statements = tree.body
        if source == dispatcher:
            rebuild = next(n for n in statements if getattr(n, "name", None) == "rebuild")
            statements = [n for n in statements if isinstance(n, (ast.Import, ast.ImportFrom))] + [rebuild]
        nodes = list(ast.walk(ast.Module(body=statements, type_ignores=[])))
        modules = {}
        for node in nodes:
            if not isinstance(node, (ast.ImportFrom, ast.Import)):
                continue
            for edge in edges(node, source, paths):
                if edge.target == "__future__":
                    continue
                for alias, origin in edge.names.items():
                    mod, _, attr = origin.partition("::")
                    try:
                        obj = importlib.import_module(mod)
                        if attr:
                            obj = getattr(obj, attr)
                        if isinstance(obj, ModuleType):
                            modules[alias] = obj
                        checked.add(origin)
                    except (ImportError, AttributeError) as exc:
                        failures.append(f"{source}:{node.lineno} {origin} {exc}")
        for node in nodes:
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                alias, attr = node.value.id, node.attr
            elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                  and node.func.id == "getattr" and len(node.args) >= 2
                  and isinstance(node.args[0], ast.Name) and isinstance(node.args[1], ast.Constant)):
                alias, attr = node.args[0].id, node.args[1].value
            else:
                continue
            if alias in modules:
                module = modules[alias]
                try:
                    getattr(module, attr)
                    checked.add(f"{module.__name__}::{attr}")
                except AttributeError as exc:
                    failures.append(f"{source}:{node.lineno} {exc}")
    return len(checked), failures


def command_data(cmd, tree):
    payload = cmd.to_dict(tree)
    payload["extras"] = cmd.extras
    if cmd.name == "check" and "plain_check" in cmd.extras:
        # Party prompts must call the very function captured by /check.
        plain = cmd.extras["plain_check"]
        captured = inspect.getclosurevars(inspect.unwrap(cmd.callback)).nonlocals
        if "plain_check" not in captured:
            raise ValueError("/check no longer captures the party prompt's plain_check callback")
        if captured["plain_check"] is not plain:
            raise ValueError("The party prompt and /check use different callbacks")
    perms = cmd.default_permissions
    payload["default_member_permissions"] = perms.value if perms is not None else None
    payload["dm_permission"] = not cmd.guild_only
    if hasattr(cmd, "commands"):
        payload["options"] = [command_data(sub, tree) for sub in cmd.commands]
    return payload


def encode(value):
    if callable(value):
        return {"callable": f"{value.__module__}.{value.__qualname__}"}
    raise TypeError(f"unsupported command metadata {type(value)}")


async def setup():
    # Windows asyncio makes a private socket pair when creating the loop.
    # Install the network guard here, before importing any application code.
    isolate()
    if Path("engine/discord/bot.py").is_file():
        importlib.import_module("cocbot")  # offer the game before settings
        bot_class = importlib.import_module("engine.discord.bot").GameBot
    else:
        bot_class = importlib.import_module("apps.discord_bot.main").CocBot
    bot = bot_class(db_path=os.environ["COC_DB_PATH"])
    bot.login = bot.connect = bot.http.request = AsyncMock(side_effect=RuntimeError("offline"))
    bot.tree.sync = AsyncMock(return_value=[])
    try:
        await bot.setup_hook()
        bot.tree.sync.assert_awaited_once_with()
        commands = sorted(bot.tree.get_commands(), key=lambda cmd: cmd.name)
        return [command_data(cmd, bot.tree) for cmd in commands]
    finally:
        await bot.close()


def worker(target):
    if target != "setup":
        second = target.startswith(("apps.im_bot.", "imbot.")) and target != "imbot.game"
        isolate(read_settings=second)
        if second:
            root = Path(os.environ["COC_DB_PATH"]).parent
            settings = root / "settings"
            settings.write_text("DISCORD_TOKEN=offline\nIM_APPLICATION_ID=432\n", encoding="utf8")
            description = importlib.import_module("imbot.game")
            description.GAME = replace(description.GAME, env_file=str(settings), data_dir=str(root),
                                       db_default=str(root / "im.db"))
            if target != "apps.im_bot.main":
                importlib.import_module("engine.launch").choose(description.GAME)
        if (target.startswith("engine.") and target not in {"engine.launch", "engine.game"}
                and Path("engine/config.py").is_file()):
            # The offer itself imports game and launch. Test those two independently.
            importlib.import_module("cocbot")
        module = importlib.import_module(target)
        if not Path(module.__file__).resolve().is_relative_to(Path.cwd()):
            raise ImportError(f"{target} came from outside the requested tree")
        return
    import asyncio
    commands = asyncio.run(setup())
    checked, failures = resolve_views()
    print(json.dumps(dict(commands=commands, checked=checked, failures=failures), default=encode))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    start = time.perf_counter()
    paths = files(args.root)
    failed = []

    def run(target):
        try:
            result = child(__file__, args.root, target)
        except Exception as exc:
            return None, str(exc)
        if result.returncode:
            return None, result.stderr.strip() or f"exit {result.returncode}"
        return result.stdout, None

    with ThreadPoolExecutor(max_workers=4) as pool:
        for name, (_, error) in zip(paths, pool.map(run, paths)):
            if error and f"No module named '{OPTIONAL.get(name)}'" in error:
                print(f"{name}: skipped, optional dependency {OPTIONAL[name]} is not installed", file=sys.stderr)
            elif error:
                failed.append(f"{name}: {error}")
    print(f"{len(paths)} first imports in {time.perf_counter() - start:.2f}s, {len(failed)} failed", file=sys.stderr)
    output, error = run("setup")
    if error:
        failed.append(f"setup: {error}")
    else:
        result = json.loads(output)
        failed.extend(result["failures"])
        print(result["checked"], "restart references resolved", file=sys.stderr)
        data = json.dumps(result["commands"], sort_keys=True, ensure_ascii=False, indent=2) + "\n"
        if args.json:
            args.json.write_text(data, encoding="utf-8", newline="\n")
        else:
            sys.stdout.write(data)
    for problem in failed:
        print(problem, file=sys.stderr)
    print(f"total {time.perf_counter() - start:.2f}s", file=sys.stderr)
    return int(bool(failed))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        worker(sys.argv[2])
    else:
        sys.exit(main())
