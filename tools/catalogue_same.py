"""python tools/catalogue_same.py BEFORE AFTER [ALIASES]

Load the texts and engine.text.i18n in separate offline interpreters. Compare the complete
catalogue, language data and other scalar/container/regex constants (including
private rendering defaults). ALIASES has one old_key -> new_key per line,
with # comments. Targets must exist with identical text. An old spelling
may also remain with identical text. Many-to-one requires equal pairs.

For the stored-value constructions in docs/code/text-keys.md require the old
lookup as well, including guarded families. This conservatively protects
whole prefixes. Only exact aliases covered by History migration 195 in AFTER may
retire those lookups: the tool reads that migration's mapping, it does not check
that the migration applies it. Keep the list in step with new builders. Does not infer
reachable rows, inspect arbitrary serialized Msg codes or test rendering.
Exit 0 equal, 1 different, 2 unreadable input. Use trusted trees.
"""
import argparse
import json
from pathlib import Path
import re
import runpy
import sys
import time

if __name__ == "__main__" and sys.argv[1:2] == ["--child"]:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from offline import child, isolate

# Both generations are stored lookups even if AFTER omits a migration or a pair.
OLD_DIRECT = set("""fx18z_story fx18z_key fx18w_understanding fx18v_pow fx18q_treated
fx17c2_died fx17c2_spared""".split())
DIRECT = set("""sheet_story sheet_key_connection understanding_used luck_pow_gain
psychoanalysis_luck first_aid_died first_aid_spared""".split())
STORED = OLD_DIRECT | DIRECT | {"fx18w_kill", "fx18w_ignore"}
PREFIXES = tuple("""ev_ b1_box_ s1_ev_dying_ s1_dying_roll_ s1_state_ s3_state_ s2_cond_
fx18y_ wl_ con1d_ res_ sw_k_kc_f_ lvl_ diff_ fx18v_ sw_w_how_ sw_w_undone_
sw_w_failed_ sw_w_held_ rules_fumble_ tk_rules_pick_ kp_role_ rep_ fx13c_off_
sw_c_db_ sw_c_fam_ sw_c_src_db_ sw_c_src_imp_ cb_share_ pp_heal_ pp_apply_
pp_talent_kind_ b16r_tag_ b16r_luck_""".split())


def freeze(value):
    kind = type(value).__name__
    if isinstance(value, dict):
        return kind, sorted((freeze(k), freeze(v)) for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return kind, list(map(freeze, value))
    if isinstance(value, (set, frozenset)):
        return kind, sorted(map(freeze, value))
    if isinstance(value, re.Pattern):
        return kind, value.pattern, value.flags
    if isinstance(value, (str, bytes, int, float, bool, type(None))):
        return kind, repr(value)
    raise ValueError(f"unsupported data type {kind}")


def snapshot(side):
    isolate()
    from types import ModuleType

    if Path("engine/text/i18n.py").is_file():
        import cocbot  # Offer this checkout's game before loading its texts.
        from engine.text import i18n
    else:
        from cocbot import i18n

    if Path("cocbot/catalogue.py").is_file():
        from cocbot import catalogue
    else:
        catalogue = i18n  # earlier checkouts
    for module in (i18n, catalogue):
        if not Path(module.__file__).resolve().is_relative_to(Path.cwd()):
            raise ValueError("wrong catalogue module")
    data = {}
    for key, value in vars(i18n).items():
        if key.startswith("__") or key in ("CATALOG", "annotations"):
            continue
        if not callable(value) and not isinstance(value, ModuleType):
            data[key] = freeze(value)
    # Older trees expose these through i18n. Keep comparing them under the same key.
    if "_QUICK_DEFAULTS" not in data and Path("cocbot/coc.py").is_file():
        from cocbot.coc import QUICK_DEFAULTS
        data["_QUICK_DEFAULTS"] = freeze(QUICK_DEFAULTS)
    for key, pair in catalogue.CATALOG.items():
        if not isinstance(pair, tuple) or len(pair) != 2 or not all(isinstance(v, str) for v in pair):
            raise ValueError(f"invalid language pair for {key}")
    migrated = dict(migrated_lookups()) if side == "after" else {}
    print(json.dumps([catalogue.CATALOG, data, migrated]))


def load(root, side):
    result = child(__file__, root, side)
    if result.returncode:
        raise ValueError(result.stderr)
    return json.loads(result.stdout)


def read_aliases(path):
    aliases = {}
    if path:
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            entry = line.partition("#")[0].strip()
            if entry:
                old, new = map(str.strip, entry.split("->"))
                if not old or not new or old in aliases:
                    raise ValueError(f"invalid or repeated alias {entry}")
                aliases[old] = new
    return aliases


def migrated_lookups():
    # The isolated AFTER interpreter runs in the checkout under comparison.
    path = Path.cwd() / "data/sql/195_event_kinds.py"
    if not path.is_file():
        return
    for old, new in runpy.run_path(str(path))["KINDS"]:
        if old in OLD_DIRECT and new in DIRECT:
            yield old, new
        elif old not in OLD_DIRECT and new not in DIRECT and new != "keeper_talent":
            yield "ev_" + old, "ev_" + new


def differences(before, after, aliases):
    old, old_data, _ = before
    new, new_data, migrated = after
    for key in sorted(old_data.keys() | new_data.keys()):
        if old_data.get(key) != new_data.get(key):
            yield f"changed data {key}"
    for key in sorted(aliases.keys() - old.keys()):
        yield f"unknown alias source {key}"
    expected = {}
    for key, pair in old.items():
        target = aliases.get(key, key)
        other = expected.setdefault(target, key)
        if old[other] != pair:
            yield f"conflicting text for {other} and {key} -> {target}"
        if target not in new:
            yield f"missing {target} (was {key})"
        else:
            for lang, left, right in zip(("en", "zh"), pair, new[target]):
                if left != right:
                    yield f"changed {target} {lang}"
        stored = key in STORED or key.startswith(PREFIXES)
        if key != target and stored and migrated.get(key) != target and new.get(key) != pair:
            yield f"stored lookup changed or missing {key}"
    for key in sorted(new.keys() - expected.keys()):
        if key not in aliases or new[key] != old.get(key):
            yield f"unexpected key or changed alias {key}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("aliases", type=Path, nargs="?")
    args = parser.parse_args()
    start = time.perf_counter()
    try:
        before, after = load(args.before, "before"), load(args.after, "after")
        problems = list(differences(before, after, read_aliases(args.aliases)))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    for problem in problems:
        print(problem)
    print(f"{len(before[0])} -> {len(after[0])} keys, {len(problems)} differences, {time.perf_counter()-start:.2f}s")
    return int(bool(problems))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        snapshot(sys.argv[2])
    else:
        sys.exit(main())
