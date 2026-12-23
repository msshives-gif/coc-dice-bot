"""Load script modules only on the recording side."""
import inspect
from pathlib import Path
import re
import runpy


def selected(cases, exclusions=()):
    """A game's whole casebook (its adapter's cases()), less exact exclusions."""
    cases = list(cases)
    names = {case[0] for case in cases}
    if len(names) != len(cases):
        raise ValueError("duplicate scenario name")
    unknown = set(exclusions) - names
    if unknown:
        raise ValueError(f"unknown exclusions: {sorted(unknown)}")
    return [case for case in cases if case[0] not in exclusions]


def discover(folder=Path(__file__).resolve().with_name("cases"), belongs=lambda stem: True):
    """The case modules under cases/ that belong to one game (its adapter's CASE_PREFIX), in filename order."""
    cases = {}
    for path in sorted(folder.glob("[a-z]*.py")):
        if not re.fullmatch("[a-z][a-z0-9_]*", path.stem):
            raise ValueError(f"invalid case module {path.name}")
        if not belongs(path.stem):
            continue

        def add(suffix, script, *args, std=False, zh=False):
            name = f"{path.stem}.{suffix}"
            if not re.fullmatch(r"[\w-]+(?:\.[\w-]+)*", suffix) or not inspect.iscoroutinefunction(script):
                raise ValueError(f"invalid case {name}")
            if name in cases:
                raise ValueError(f"duplicate case {name}")
            cases[name] = (name, script.__doc__, script, args, std, zh)

        runpy.run_path(str(path))["register"](add)
    return cases.values()
