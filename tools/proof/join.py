"""Join consecutive recordings made with --skip and --limit, checking shared fixtures."""
import argparse
import gzip
from pathlib import Path
import sys

from compare import encode, records


def join(paths, destination):
    common = {}
    names = set()
    total = 0
    with destination.open("xb") as raw, gzip.GzipFile(
            filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=2) as stream:
        def write(obj):
            stream.write((encode(obj) + "\n").encode("utf8"))

        for path in paths:
            for spec, steps in records(path):
                if steps is None:
                    key = spec.get("seed", "header")
                    if key in common:
                        if common[key] != spec:
                            raise ValueError(f"inconsistent {key} in {path}")
                    else:
                        write(spec)
                        common[key] = spec
                    continue
                name = spec["scenario"]
                if name in names:
                    raise ValueError(f"duplicate scenario {name}")
                names.add(name)
                write(spec)
                for row in steps:
                    write(row)
                    total += 1
                write(dict(end=name, steps=total))
        write(dict(scenarios=len(names), steps=total))
    print(len(names), total, destination.stat().st_size)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("parts", type=Path, nargs="+")
    args = parser.parse_args()
    args.destination.parent.mkdir(parents=True, exist_ok=True)
    join(args.parts, args.destination)
