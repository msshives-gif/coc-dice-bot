"""Record the running services and verify the handoff on Linux by file identity."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import time

from engine import instance
from scripts.switch_files import FIRST, KEYS, STORE, Stop, digest, identity, read, require, save
from scripts.unit import render
from tools.packages import GAMES

PROC = Path("/proc")


def systemctl(*args):
    return subprocess.check_output(["systemctl", "--user", *args], stderr=subprocess.DEVNULL, text=True).strip()


def owners(info, lines):
    dev = (os.major(info.st_dev), os.minor(info.st_dev))
    for line in lines:
        parts = line.split()
        if len(parts) < 6 or parts[1] != "FLOCK":
            continue
        major, minor, inode = parts[5].split(":")
        if dev == (int(major, 16), int(minor, 16)) and info.st_ino == int(inode):
            require(parts[3] == "WRITE", "Unexpected shared lock.")
            yield int(parts[4])


def lock_owner(path, table=Path("/proc/locks")):
    require(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1, "Check lock files.")
    info = path.stat()
    with table.open() as stream:
        pids = list(owners(info, stream))
    require(len(pids) <= 1 and os.path.samestat(info, path.stat()), "Ambiguous lock owner.")
    return next(iter(pids), None)


def command_line(pid):
    raw = (PROC / str(pid) / "cmdline").read_bytes()
    return [os.fsdecode(x) for x in raw.rstrip(b"\0").split(b"\0")]


def synced(invocation):
    log = subprocess.check_output(
        ["journalctl", "--user", "-q", "--no-pager", "-o", "cat", "_SYSTEMD_INVOCATION_ID=" + invocation],
        stderr=subprocess.DEVNULL)
    return (log.count(b"Synced commands globally") == 1 and b"Logged in and ready." in log
            and b"REFUSED" not in log and b"configured application differs" not in log)


def descriptors(pid):
    for fd in (PROC / str(pid) / "fd").iterdir():
        try:
            yield fd, fd.stat()
        except FileNotFoundError:
            continue


def unused(paths, root=Path(__file__).resolve().parents[1]):
    """Count inaccessible peers only when their command line rules out a launcher."""
    wanted = [p.stat() for p in paths if p.exists()]
    others = 0
    for proc in PROC.iterdir():
        try:
            if not proc.name.isdecimal():
                continue
            for _, info in descriptors(proc.name):
                require(not any(os.path.samestat(info, item) for item in wanted), "A file is still open.")
        except (FileNotFoundError, ProcessLookupError):
            continue
        except PermissionError:
            try:
                if proc.stat().st_uid != os.getuid():
                    continue
            except (FileNotFoundError, ProcessLookupError):
                continue
            unreadable = "Cannot inspect same-user descriptors or read the command line."
            try:
                argv = command_line(proc.name)
            except OSError:
                raise Stop(unreadable) from None
            require(argv and Path(argv[0]).name, unreadable)
            # Keep the checkout spelling even when its Python executable is a symlink.
            require(not Path(argv[0]).name.lower().startswith("python")
                    and not any(Path(os.path.normpath(arg)).is_relative_to(root) for arg in argv),
                    "Cannot inspect descriptors of a Python or checkout process.")
            others += 1
    return others


def discovered(pid, folder):
    files = []
    for fd, info in descriptors(pid):
        path = fd.resolve()
        if path.parent == folder and path.suffix == ".lock" and os.path.samestat(info, path.stat()):
            files.append(path)
    return files


def validate_units(names):
    require(len(names) == 3 and len(set(names)) == 3 and all(
        re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.@-]*\.service", name) for name in names),
        "Use three distinct service units.")


class Services:
    def __init__(self, root, run=systemctl):
        self.root = root
        self.run = run

    def prop(self, name, field):
        return self.run("show", name, "--property=" + field, "--value")

    def verify(self, name):
        require(self.prop(name, "Id") == name and self.prop(name, "LoadState") == "loaded"
                and self.prop(name, "WorkingDirectory") == str(self.root)
                and self.prop(name, "NeedDaemonReload") == "no", "Unit identity differs.")
        return [self.prop(name, key) for key in ("FragmentPath", "DropInPaths")]

    def definition(self, name, key):
        fragment, dropins = self.verify(name)
        files = [Path(fragment), *map(Path, shlex.split(dropins))]
        expected = [(self.root / ".venv/bin/python").as_posix(), "-m", GAMES[key].launcher]
        hashes = {}
        starts = []
        for path in files:
            require(path.is_absolute() and path.is_file() and not path.is_symlink()
                    and path.suffix in (".service", ".conf"), "Unexpected separate unit file.")
            hashes[str(path)] = digest(path)
            section = ""
            for raw in path.read_text(encoding="utf8").splitlines():
                line = raw.strip()
                if line.startswith("["):
                    section = line
                if section != "[Service]" or line.startswith(("#", ";")):
                    continue
                field, _, value = line.partition("=")
                if field.strip() == "ExecStart":
                    if not value.strip():
                        starts.clear()
                    else:
                        starts.append(shlex.split(value))
                elif field.strip().startswith("Exec"):
                    raise Stop("Review extra separate service commands before switching.")
            require(digest(path) == hashes[str(path)], "Separate definition changed during inspection.")
        effective = self.prop(name, "ExecStart")
        argv = re.findall(r"argv\[\]=(.*?)\s*;", effective)
        require(starts == [expected] and len(argv) == 1 and shlex.split(argv[0]) == expected,
                "Unexpected separate launcher or override.")
        return dict(files=hashes, order=list(hashes), launcher=expected)

    def capture(self, names, paths, application):
        validate_units(names)
        rows = {}
        for key, name in zip(KEYS, names):
            definition = self.definition(name, key)
            enabled = self.prop(name, "UnitFileState")
            require(enabled in ("enabled", "disabled"), "Check separate enablement.")
            pid = int(self.prop(name, "MainPID"))
            require(pid > 0 and self.prop(name, "ActiveState") == "active", "Capture both running services.")
            require(command_line(pid) == definition["launcher"], "Separate process launcher differs.")
            db = instance.database_lock(paths[key])
            held = discovered(pid, db.parent)
            require(db in held and len(held) == 2 and all(lock_owner(p) == pid for p in held),
                    "Check separate process and database locks.")
            app, = set(held) - {db}
            require((app == instance.application_lock(application)) == (key == FIRST), "Check identity locks.")
            require(self.prop(name, "MainPID") == str(pid), "Separate process changed.")
            rows[key] = dict(name=name, identity=identity(Path(paths[key])), definition=definition, enabled=enabled == "enabled", application_lock=str(app))
        return rows

    def verify_names(self, record):
        names = record["units"]
        validate_units(names)
        for key, name in zip(KEYS, names):
            row = record["services"][key]
            require(row["name"] == name and self.definition(name, key) == row["definition"], "Recorded unit differs.")

    def deployment(self, work, names, rows, application, action):
        """Bind both already-running services before the first maintenance action."""
        paths = {k: r["path"] for k, r in rows.items()}
        state = self.capture(names, paths, application)
        path = work / "deployment.json"
        if action == "baseline":
            save(path, state)
            print("verified separate units 2 locks 4")
            return
        require(state == read(path), "Running separate definition or enablement changed.")
        self.run("restart", names[0 if action == "first" else 1])
        print("restart requested 1")

    def stop(self, record):
        self.verify_names(record)
        for key in KEYS:
            require(self.active(record, key), "Verify both running separate units and locks.")
        for key in KEYS:
            self.verify_names(record)
            require(self.active(record, key), "Separate process or locks changed.")
            self.run("disable", "--now", record["services"][key]["name"])
        self.stopped(record)

    def inactive(self, record):
        for service in record["services"].values():
            name = service["name"]
            require(self.prop(name, "MainPID") == "0" and self.prop(name, "UnitFileState") == "disabled",
                    "Separate process present or unit enabled.")
            state = self.prop(name, "ActiveState")
            require(state in ("inactive", "failed"), "Separate service transition incomplete.")
            if state == "failed":
                print("failed separate unit without process 1")

    def stopped(self, record, *, clean=True):
        self.verify_names(record)
        self.inactive(record)
        paths = []
        for key in KEYS:
            row = record["services"][key]
            db = Path(record["files"][key]["path"])
            require(identity(db) == record["files"][key]["identity"])
            paths.append(db)
            for lock in (Path(row["application_lock"]), instance.database_lock(db)):
                paths.append(lock)
                require(lock_owner(lock) is None, "A lock is held.")
                if clean:
                    with lock.open(encoding="utf8") as stream:
                        require(instance._record(stream) and stream.readline() == "clean\n", "Check a stale lock.")
        others = unused([*paths, self.root / STORE], self.root)
        print("stopped 2 free locks 4")
        print("uninspectable other processes", others)

    def active(self, record, key=None):
        name = record["services"][key]["name"] if key else record["units"][2]
        pid = int(self.prop(name, "MainPID"))
        if not pid or self.prop(name, "ActiveState") != "active":
            return False
        expected = (record["services"][key]["definition"]["launcher"] if key else
                    [(self.root / ".venv/bin/python").as_posix(), "-m", "apps.universal.main"])
        if command_line(pid) != expected:
            return False
        for k in ((key,) if key else KEYS):
            require(identity(Path(record["files"][k]["path"])) == record["files"][k]["identity"],
                    "Serving database changed.")
        locks = [instance.database_lock(record["files"][k]["path"]) for k in ((key,) if key else KEYS)]
        locks.append(Path(record["services"][key or FIRST]["application_lock"]))
        return (set(discovered(pid, locks[0].parent)) == set(locks)
                and all(lock_owner(p) == pid for p in locks) and self.prop(name, "MainPID") == str(pid))

    def universal(self, record):
        name = record["units"][2]
        fragment = Path.home() / ".config/systemd/user" / name
        require(self.verify(name) == [str(fragment), ""] and not fragment.is_symlink()
                and fragment.read_text(encoding="utf8") == render(self.root, False),
                "Unexpected universal unit or drop-in.")
        return name

    def serving(self, record, *, separate=False):
        if separate:
            self.verify_names(record)
        else:
            self.universal(record)
        result = []
        for key in KEYS if separate else (None,):
            name = record["services"][key]["name"] if key else record["units"][2]
            invocation = self.prop(name, "InvocationID")
            pid = self.prop(name, "MainPID")
            require(re.fullmatch("[0-9a-f]{32}", invocation) and self.active(record, key),
                    "Verify serving process and locks.")
            if separate:
                require(synced(invocation), "Both separate global uploads must be verified.")
            require(invocation == self.prop(name, "InvocationID") and pid == self.prop(name, "MainPID"),
                    "Serving process changed.")
            result.append((pid, invocation))
        return result

    def back(self, record):
        self.verify_names(record)
        self.inactive(record)
        name = self.universal(record)
        if self.prop(name, "MainPID") != "0":
            require(self.active(record), "Unexpected universal process or locks.")
        self.run("disable", "--now", name)
        require(self.prop(name, "MainPID") == "0" and self.prop(name, "UnitFileState") == "disabled"
                and self.prop(name, "ActiveState") in ("inactive", "failed"), "Universal service still running.")
        self.restore(record, returning=True)

    def restore(self, record, *, returning=False):
        if not returning:
            require(self.prop(record["units"][2], "LoadState") == "not-found",
                    "Universal unit exists. Use the way back.")
        self.stopped(record, clean=not returning)
        for key in KEYS:
            self.verify_names(record)
            service = record["services"][key]
            if service["enabled"]:
                self.run("enable", service["name"])
            self.run("start", service["name"])
        for _ in range(60):
            if all(self.active(record, k) for k in KEYS):
                self.verify_names(record)
                for service in record["services"].values():
                    expected = "enabled" if service["enabled"] else "disabled"
                    require(self.prop(service["name"], "UnitFileState") == expected,
                            "Separate enablement was not restored.")
                print("active 2 locks 4. Verify global uploads, then run commands clear-guilds.")
                return
            time.sleep(1)
        raise Stop("Check separate starts and locks. Preserve registrations.")


def previous(work, root, revision, names):
    record = read(work / "prepared/switch.json")
    validate_units(names)
    require(record["units"] == names and record["root"] == str(root)
            and record["release"] == revision, "Check recorded units and release.")
    for item in record["files"].values():
        require(identity(Path(item["path"])) == item["identity"], "Recorded database differs.")
    return record
