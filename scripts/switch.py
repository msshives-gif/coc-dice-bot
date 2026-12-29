"""Switch two running games to one installation. See the operator run sheet for hold points."""
import argparse
import logging
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT))

from engine import launch
from scripts import switch_commands as registration
from scripts.switch_files import (
    KEYS, Stop, checking, first_login, identity, operator_file, read, release, require, second_options, workspace,
)
from scripts.switch_inventory import inventory
from scripts.switch_prepare import completion, install, installed, prepare
from scripts.switch_rehearse import rehearse
from scripts.switch_services import Services, previous


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, self.format_usage())


def arguments(argv):
    parser = Parser(description=__doc__, allow_abbrev=False)
    sub = parser.add_subparsers(dest="action", required=True)
    for name in ("inventory", "servers", "prepare", "install", "rehearse", "commands", "back", "stopped",
                 "active", "deployment", "stop", "installed", "restore-separate"):
        cmd = sub.add_parser(name, allow_abbrev=False)
        cmd.add_argument("--work", required=True, type=Path)
        if name == "deployment":
            cmd.add_argument("operation", choices=["baseline", "first", "second"])
        if name == "install":
            cmd.add_argument("--resume", action="store_true")
        if name in ("inventory", "deployment"):
            cmd.add_argument("--db", action="append", required=True)
        if name in ("servers", "commands"):
            cmd.add_argument("--application", choices=["first"], default="first")
        if name == "servers":
            cmd.add_argument("--from", dest="source", type=Path)
            cmd.add_argument("--second-count", type=int, required=True)
        if name == "commands":
            cmd.add_argument("operation", choices=["count", "clear-globals", "clear-guilds"])
            cmd.add_argument("--global-uploads-seen", action="store_true")
        if name in ("prepare", "back", "deployment"):
            cmd.add_argument("--units", nargs=3, metavar=("FIRST", "SECOND", "UNIVERSAL"),
                             required=name != "back")
        if name == "prepare":
            cmd.add_argument("--previous", type=Path, help="Running inventory to use after a verified stop")
            source = cmd.add_mutually_exclusive_group(required=True)
            source.add_argument("--options", type=Path, help="Private JSON of second game options only")
            source.add_argument("--approved-second-options", action="store_true",
                                help="Only after owner approval, extract known noncredential options")
            cmd.add_argument("--channels", type=Path, help="Private JSON mapping channel IDs to guild IDs")
    return parser.parse_args(argv)


def dispatch(args, root, revision, services, transport):
    try:
        return operate(args, root, revision, services, transport)
    except Stop:
        raise
    except (Exception, SystemExit) as exc:
        raise Stop(f"{args.action}: check private inputs, completion marks and service state.") from exc


def operate(args, root, revision, services, transport):
    work = workspace(args.work, root)
    if args.action == "deployment":
        files = dict(pair.split("=", 1) for pair in args.db)
        require(len(args.db) == len(KEYS) and files.keys() == set(KEYS))
        rows = {k: dict(path=p, identity=identity(Path(p))) for k, p in files.items()}
        return services.deployment(work, args.units, rows, first_login(root)[0], args.operation)
    if args.action == "inventory":
        return inventory(work, args.db, revision)
    if args.action == "servers":
        return registration.servers(work, root, args.source, args.second_count, transport)
    if args.action == "prepare":
        with checking("Preparation inputs"):
            prior = workspace(args.previous, root) if args.previous else None
            options = second_options(root) if args.approved_second_options else read(operator_file(args.options))
            locations = read(operator_file(args.channels)) if args.channels else {}
        return prepare(root, work, args.units, revision, services, prior, options, locations)
    with checking("Prepared record"):
        names = getattr(args, "units", None) or read(work / "prepared/switch.json")["units"]
        record = previous(work, root, revision, names)
    if args.action in ("stop", "restore-separate", "back"):
        require(first_login(root)[0] == record["application"], "First service identity changed.")
    if args.action == "install":
        return install(root, work, record, services, resume=args.resume)
    if args.action == "installed":
        return installed(root, work, record, unsigned=True)
    if args.action == "stop":
        with checking("Running rehearsal"):
            require(not record["stopped"] and read(work / "rehearsed.json") == completion(work))
        return services.stop(record)
    if args.action == "restore-separate":
        return services.restore(record)
    if args.action == "rehearse":
        return rehearse(work, root, record)
    if args.action in ("active", "commands", "back"):
        installed(root, work, record)
    if args.action == "commands":
        return registration.commands(work, root, args.operation, record, args.global_uploads_seen, services, transport)
    if args.action == "stopped":
        return services.stopped(record)
    if args.action == "active":
        registration.checked_invocation(work, services, record, register=True)
        print("active 1 locks 3")
        return
    services.back(record)


def main(argv=None):
    logging.disable(logging.CRITICAL)
    os.umask(0o077)
    args = arguments(argv)
    try:
        launch.universal()
        require(Path.cwd().resolve() == ROOT, "Run from the service checkout.")
        dispatch(args, ROOT, release(ROOT), Services(ROOT), registration.request)
    except Stop as exc:
        print(exc, file=sys.stderr)
        return 1
    except (Exception, SystemExit):
        print("Check installation, private inputs and service state.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
