"""Bind a mixed replay's inputs, schedule and worker evidence before reviewing the ledger."""
import hashlib
import json
from pathlib import Path

import games


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def sources(tree, roots, files=()):
    """Fingerprint public source directories and individually selected inputs."""
    total = hashlib.sha256()

    def include(path):
        total.update(path.relative_to(tree).as_posix().encode() + b"\0")
        total.update(digest(path).encode())

    for name in files:
        include(tree / name)
    for folder in roots:
        for directory, dirs, names in (tree / folder).walk():
            dirs[:] = sorted(d for d in dirs if d.lower() not in ("private", "__pycache__"))
            for name in sorted(names):
                if name.lower().startswith(".env"):
                    continue
                if name.endswith((".py", ".sql", ".json", ".xls", ".xlsx")) or (
                        directory.name == "cases" and name.endswith((".txt", ".tsv"))):
                    include(directory / name)
    return total.hexdigest()


def inputs(args):
    values = {key: digest(getattr(args, key)) for key in games.GAMES}
    # CoC keeps its schema outside its package. Other games build temporary
    # installations from tests, never from the local <game>-data folders.
    first = games.GAMES[games.LEGACY]
    roots = ["engine", "apps", "tests", first.data, *(p.rules for p in games.GAMES.values())]
    # The CoC harness and two balance readers resolve files relative to the
    # tools checkout, which can be different from the tree under replay.
    checkout = Path(__file__).resolve().parents[2]
    helpers = ("tools/packages.py", "tools/offline.py", "tools/replay/replay.py",
               "tests/mosh_fixture.json", "tests/eote_fixture.json")
    values.update(tree=sources(args.tree, roots, ("tools/packages.py",)), shards=args.shards,
                  proof=sources(checkout, ["tools/proof"], helpers))
    if args.sample:
        values.update(sample=digest(args.sample), extra=args.extra)
    return values


def manifest(path, value, joining):
    if joining:
        if json.loads(path.read_bytes()) != value:
            raise ValueError(f"run plan differs at {path.name}")
    else:
        path.write_text(json.dumps(value), encoding="utf8")


def evidence(out, tasks):
    """Derive required files from the complete plan, never from surviving parts."""
    names = {"positions.json", "draws-clocks.jsonl.gz", "wire-coc-clocks.jsonl.gz", "wire-eote-clocks.jsonl.gz"}
    for label in tasks:
        names.update((label + ".json", label + ".log", f"requests-{label}.jsonl.gz", f"results-{label}.jsonl.gz"))
        if label in ("cases", "lineage"):
            continue
        path = out / f"rounds-{label}.json"
        names.update((path.name, f"draws-{label}.jsonl.gz"))
        for key in {k for row in json.loads(path.read_bytes()) for k in row}:
            names.add(f"wire-{key}-{label}.jsonl.gz")
    parts = {p.name for p in out.iterdir() if p.name.endswith((".json", ".jsonl.gz")) and p.name != "run.json"}
    if extra := parts - names:
        raise ValueError(f"unexpected part {min(extra)}")
    return {name: digest(out / name) for name in sorted(names)}


def save(out, inputs, results):
    # Even a failed ledger comparison must leave all the evidence for a rejoin.
    record = dict(inputs=inputs, workers=results, files=evidence(out, results))
    with (out / "run.json").open("x", encoding="utf8") as stream:
        json.dump(record, stream)


def load(out, inputs):
    record = json.loads((out / "run.json").read_bytes())
    saved = record["inputs"]
    for name in inputs.keys() | saved.keys():
        if inputs.get(name) != saved.get(name):
            raise ValueError(f"run input differs: {name}")
    return record


def checked_results(out, record, tasks):
    results = record["workers"]
    if results.keys() != tasks.keys():
        raise ValueError("worker list differs from plan")
    files = evidence(out, tasks)
    expected = record["files"]
    for name in files.keys() | expected.keys():
        if files.get(name) != expected.get(name):
            raise ValueError(f"changed worker evidence: {name}")
    return results
