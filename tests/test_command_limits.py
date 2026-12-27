"""Discord refuses the whole command upload, and the bot then exits at start-up, when one command breaks a limit: a
description over 100 characters did that on 2026-12-19 (/keeper party, 101 characters). Every command, option and
choice the bot registers is checked here against the limits Discord enforces at the upload."""
from concurrent.futures import ThreadPoolExecutor
from functools import cache
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def _problems(cmd, path, out):
    name = (path + " " + cmd.name).strip()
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


if __name__ == "__main__":
    # Use the same registration as the reference inventory. Each process
    # chooses one game with its own offline harness and invented content.
    sys.path.insert(0, str(ROOT / "tools" / "proof"))
    import inventory

    tree = inventory.main()
    problems = []
    for command in tree.get_commands():
        _problems(command, "", problems)
    print(json.dumps(problems))
    sys.exit(0)


from tests.fakes import HAVE_DISCORD
from tools.packages import GAMES


@cache
def inventories():
    """Share the expensive registration with test_proof, even when run in reverse order."""
    def run(key):
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(
                [sys.executable, "-I", "-B", "-X", "utf8", __file__, ".", str(Path(tmp) / "inventory"), "--game", key],
                cwd=ROOT, capture_output=True, encoding="utf8", timeout=120)
            if result.returncode:
                raise AssertionError(f"--game {key}: {result.stderr}{result.stdout}")
            return key, json.loads(result.stdout.splitlines()[-1])

    with ThreadPoolExecutor() as pool:
        return dict(pool.map(run, GAMES))


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
def test_every_command_fits_discords_upload_limits():
    for key, problems in inventories().items():
        assert not problems, (key, problems)
