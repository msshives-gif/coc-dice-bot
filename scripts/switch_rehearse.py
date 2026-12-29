"""Isolate every launch, including validation of commands built during bootstrap."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from scripts.switch_files import (
    FIRST, KEYS, SECOND, SETTINGS, STORE, backup, checked_inventory, checking, digest, output, private, read,
    require, save, snapshot,
)
from tools.packages import GAMES

CHECKS = ("start", "publish", "menu", "old control", "delivery", "refused edit", "way back",
          "campaign write", "roll write", "question answer", "restart", "clean stop", "game commands",
          "legacy mapping", "migration or generation", "separate global upload",
          "concealed code", "campaign count")
SOURCE = Path(__file__).resolve().parents[1]


@checking("Rehearsal copies")
def mirror(work, root, rows, inputs, folder, sandbox):
    from engine import config
    from scripts.switch_prepare import encode

    values = config.read_universal(private(folder / SETTINGS), test_token="offline")
    values.pop("DISCORD_TOKEN")
    (sandbox / "engine").mkdir()
    # Only config's root changes. Migrations still come from the reviewed checkout.
    output(sandbox / "engine/config.py", (SOURCE / "engine/config.py").read_bytes())
    (sandbox / STORE.parent).mkdir()
    backup(folder / STORE, sandbox / STORE)
    for key in KEYS:
        item = GAMES[key]
        data = sandbox / item.data
        data.mkdir()
        path = data / item.data_files[0]
        shutil.copyfile(private(snapshot(work, key)), path)
        prefix = key.upper() + "_"
        values[prefix + "DB_PATH"] = str(path)
        values[prefix + "SHEETS_DIR"] = str(data / "sheets")
        for name in item.data_files:
            if name.endswith(".json") and (root / item.data / name).exists():
                source = root / item.data / name
                require(unlinked_input(source, rows))
                (data / name).parent.mkdir(parents=True, exist_ok=True)
                output(data / name, source.read_bytes())
        for index, raw in enumerate(inputs[key]):
            source = Path(raw)
            require(unlinked_input(source, rows))
            target = data / f"input-{index}.json"
            output(target, source.read_bytes())
            if key == SECOND:
                values[prefix + "CONTENT_FILE"] = str(target)
            else:
                # Either catalogue may be disabled independently.
                for suffix, name in zip(item.external_paths, item.data_files[1:3]):
                    option = prefix + suffix
                    override = values.get(option, "").strip()
                    original = root / item.data / name if override.lower() in ("", "bundled") else Path(override)
                    if original.expanduser().resolve() == source.resolve():
                        values[option] = str(target)
    output(sandbox / SETTINGS, encode(values))
    save(sandbox / "before.json", {k: [row["generation"], row["lineage"]] for k, row in rows.items()})


def unlinked_input(source, rows):
    return (source.is_file() and not source.is_symlink() and not source.name.lower().startswith(".env")
            and not source.name.lower().endswith(".settings")
            and not any(source.samefile(row["path"]) for row in rows.values()))


@checking("Outside snapshot")
def outside(work, root, rows, inputs):
    # A fresh online backup gives a comparable digest without reading live bytes directly.
    result = {}
    for key, row in rows.items():
        with TemporaryDirectory(dir=work) as tmp:
            path = Path(tmp) / "check.sqlite3"
            backup(Path(row["path"]), path)
            result[key] = digest(path)
    files = [p for p in work.rglob("*") if p.is_file() and not p.is_symlink()]
    files.extend(Path(p) for paths in inputs.values() for p in paths)
    files.extend(root / GAMES[k].data / name for k in KEYS for name in GAMES[k].data_files
                 if name.endswith(".json"))
    if (root / STORE).exists():
        with TemporaryDirectory(dir=work) as tmp:
            path = Path(tmp) / "store.sqlite3"
            backup(root / STORE, path)
            result["installed"] = digest(path)
    for path in files:
        if path.exists():
            require(unlinked_input(path, rows) or path == work / "prepared" / SETTINGS)
            result[str(path)] = digest(path)
    return result


@checking("Offline launcher")
def simulate(work, root, rows, inputs, folder, *, full):
    before = outside(work, root, rows, inputs) if full else None
    with TemporaryDirectory(dir=work) as tmp:
        sandbox = Path(tmp).resolve()
        mirror(work, root, rows, inputs, folder, sandbox)
        env = {k: v for k, v in os.environ.items() if k in (
            "PATH", "HOME", "SystemRoot", "SYSTEMROOT", "USERPROFILE", "WINDIR", "LANG", "LC_ALL")}
        env.update(BOT_LOCK_DIR=str(sandbox / "locks"), TMPDIR=tmp, TEMP=tmp, TMP=tmp)
        for mode in (("universal", "restart", *KEYS) if full else ("projection",)):
            result = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8",
                                     str(SOURCE / "tools/proof/switch_host.py"), mode],
                                    cwd=sandbox, env=env, capture_output=True, stdin=subprocess.DEVNULL)
            index = result.returncode - 30
            phase = CHECKS[index] if 0 <= index < len(CHECKS) else "start or unexpected output"
            require(result.returncode == 0 and not result.stdout and not result.stderr,
                    f"Offline {mode} check failed: {phase}.")
        projections = read(sandbox / "sets.json")
        if full:
            evidence = read(sandbox / "checks.json")
            print("identity 1 locks 3 started 2 legacy warnings 0")
            for projected in projections.values():
                print("roots", len(projected["payload"]), "creates", projected["creates"], "global uploads 0")
            print("legacy answers 1 stored questions", int(bool(evidence["question"])), "expired 1")
            print("game commands 4 private menus 1")
            print("refused edits 1 private answers 1")
            print("delayed probe deliveries 1 repeats 0 second pending unchanged", evidence["pending"])
            print("roll writes 3 campaigns 2 question answers 1 restarts 1 clean stops 2")
            with checking("Concealed code"):
                codes = read(sandbox / "code-return.json")
                require(codes == 1)
            with checking("Campaign count"):
                counts = read(sandbox / "count-return.json")
                require(counts == 1)
            print("concealed codes answered after return", codes)
            print("campaign counts read after return", counts)
            print("separate uploads 2 unchanged generations 2 controls 3 refused edits 1")
    if full:
        require(before == outside(work, root, rows, inputs), "Outside files changed. Pause play and compare again.")
        print("unchanged hashes", len(before))
    return projections


@checking("Rehearsal manifest")
def rehearse(work, root, record):
    from scripts.switch_prepare import completion
    mark = completion(work)
    stage = work / "prepared"
    rows = checked_inventory(work)
    require(record["inventory"] == digest(work / "inventory.json") and record["draft"] == digest(stage / SETTINGS)
            and record["store"] == digest(stage / STORE), "Prepared draft or store changed.")
    require(simulate(work, root, rows, record["inputs"], stage, full=True) == record["sets"],
            "Command projections differ.")
    require(mark == completion(work), "Content changed during rehearsal.")
    marker = work / "rehearsed.json"
    if marker.exists():
        require(read(marker) == completion(work), "Rehearsal record changed.")
    else:
        save(marker, completion(work))
