"""python tools/proof/inventory.py TREE inventory.json [--game NAME]

The shared scanner. A game's adapter subclasses Inventory with its folders, writers and the calls that name
its event and question kinds (inventory_coc.py, inventory_im.py)."""
import argparse
import ast
import asyncio
import builtins
from collections import Counter, defaultdict
import inspect
import json
from pathlib import Path
import re
import sys


if __package__:
    from . import games, offline_game
else:
    import games
    import offline_game

UI = {"Button": "button", "button": "button", "Select": "menu", "UserSelect": "menu", "select": "menu",
      "RadioGroup": "menu", "CheckboxGroup": "menu"}
FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)
EXCEPTIONS = {n for n, t in vars(builtins).items() if isinstance(t, type) and issubclass(t, Exception)}
# The shared journal's tables that name a kind, and the engine files that alone write their rows; every game on the
# journal starts from these (a game adds its own tables, or views of old names, in its inventory subclass).
JOURNAL_WRITERS = {"question_records": {"engine/storage/questions.py"},
                   "payments": {"engine/table/test_sets.py"},
                   "events": {"engine/storage/history.py", "engine/table/journal.py", "engine/table/test_sets.py"}}
# The journal's own event writer and the position of its kind. An engine function that passes one of its own
# parameters there (or to another such function) is found by the scan as a writer of that position, and the kinds
# its callers pass are read where they call it. The journal's own calls stay with each game's inventory.
EVENT_ROOTS = {"engine.table.journal.Journal.event": (0, "kind")}
WRITE = re.compile(r'\b(INSERT(?:\s+OR\s+\w+)?\s+INTO|REPLACE\s+INTO|UPDATE)\s+["\x60\[]?(?:\w+\.)?(\w+|\{\})', re.I)


def check_sql(path, node, parents, used=None, writers=None, template=lambda path, sql: False):
    """Every write to a table naming an event or question kind comes from a listed file (writers: table -> files;
    an empty set marks a read-only view, so any write to it is unclassified)."""
    writers = writers or {}
    if isinstance(node, ast.JoinedStr):
        sql = "".join(s.value if isinstance(s, ast.Constant) else "{}" for s in node.values)
    elif isinstance(node, ast.Constant) and isinstance(node.value, str) and not isinstance(parents.get(node), ast.JoinedStr):
        sql = node.value
    else:
        return
    for match in WRITE.finditer(sql):
        op, table = match[1].lower(), match[2].lower()
        if table == "{}":
            if template(path, sql):
                continue
        elif table not in writers:
            continue
        elif not writers[table]:
            pass  # a read-only view: any write to it is unclassified
        else:
            if used is not None and path in writers[table] and op != "update":
                used.add((table, path))  # only a write that creates rows satisfies an allowance
            if op == "update":
                assignments = re.split(r"\bwhere\b|;", sql[match.end():], maxsplit=1, flags=re.I)[0]
                if not re.search(r'\bkind\b["\x60\]]?\s*=|\{\}', assignments, re.I):
                    continue
            elif op.startswith("insert") and path in writers[table]:
                continue
        raise ValueError(f"{path}:{node.lineno} unclassified writer for {table}")


def imports(tree, module=""):
    names = {}
    package = module.rsplit(".", 1)[0]
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            base = n.module or ""
            if n.level:  # from . import history: resolved against this module's package
                parts = package.split(".")
                base = ".".join(parts[:len(parts) - n.level + 1] + ([n.module] if n.module else []))
            for item in n.names:
                names[item.asname or item.name] = base + "." + item.name
        elif isinstance(n, ast.Import):
            for item in n.names:
                if item.asname:
                    names[item.asname] = item.name
    return names


def qualified(node, aliases):
    if isinstance(node, ast.Name):
        return aliases.get(node.id, node.id)
    if isinstance(node, ast.Attribute):
        return qualified(node.value, aliases) + "." + node.attr
    return ""


def literals(expr):
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return [expr.value]
    if isinstance(expr, ast.IfExp):
        return literals(expr.body) + literals(expr.orelse)
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        return [a + b for a in literals(expr.left) for b in literals(expr.right)]
    raise ValueError("unclassified expression " + ast.unparse(expr))


def name(node):
    return getattr(node, "id", getattr(node, "attr", ""))


class Inventory:
    """What the scanner reads is set by the game's subclass."""
    FOLDERS = ()            # source folders, scanned in this order
    UI_PATHS = ()           # files whose components, listeners and forms count
    FORM_MODULES = ()       # module prefixes of the files whose forms count
    TEXT_STEMS = ("catalogue", "catalogue_attacks", "neutral")   # files whose dictionary keys are the text vocabulary
    SQL_WRITERS = {}        # table -> the only files that write rows naming a kind
    CALLS = ()              # outside the UI, the only calls a game hook reads

    def __init__(self):
        self.items = defaultdict(dict)
        self.sites = {}
        self.uses = Counter()
        self.classes = {}
        self.raised_exports = defaultdict(list)
        self.game_raises = set()
        self.count = Counter()
        self.guards = defaultdict(list)
        self.refusal_keys = {}
        self.written = set()
        self.kind_calls = []    # (target, call, location, the engine module function it sits in and its parameters)

    def add(self, kind, label, where):
        row = self.items[kind].setdefault(label, {"at": []})
        if where not in row["at"]:
            row["at"].append(where)

    def commands(self, tree, root):
        def source(func):
            func = inspect.unwrap(func)
            return f"{Path(inspect.getfile(func)).relative_to(root).as_posix()}:{func.__code__.co_firstlineno}"

        # Follow the registered client's MRO, including handlers inherited through
        # intermediate bot classes. Other clients in the same file do not run here.
        for event, handler in inspect.getmembers(type(tree.client), inspect.iscoroutinefunction):
            if event.startswith("on_") and (handler.__module__.replace(".", "/") + "/").startswith(self.UI_PATHS):
                self.add("listener", handler.__module__ + "." + event, source(handler))
        for cmd in tree.get_commands():
            if getattr(getattr(cmd, "type", None), "name", "") in ("user", "message"):
                self.add("command", f"context.{cmd.type.name}.{cmd.name}", source(cmd.callback))
        for cmd in tree.walk_commands():
            if hasattr(cmd, "commands"):
                continue
            loc = source(cmd.callback)
            self.add("command", cmd.qualified_name, loc)
            for option in cmd.parameters:
                key = cmd.qualified_name + "." + option.display_name
                self.add("option", key, loc)
                if option.autocomplete:
                    self.add("autocomplete", key, source(cmd._params[option.name].autocomplete))

    # The game's hooks. Each default reads nothing.
    def template(self, path, sql):
        """A formatted write whose table is filled in later is allowed here."""
        return False

    def binding(self, path, module, node, top_level):
        """Read an assignment or a from-import. Module statements arrive in source order."""

    def game_call(self, call, fn, target, aliases, path, stem, owner, loc, scopes, ancestry):
        """A call that writes an event or asks a question."""

    def factory(self, stem, owner, fn):
        """(skip, kind): skip a component built inside a factory, or count a call of one as a control."""
        return False, None

    def game_finish(self):
        """Resolve what the scan collected, before refusals and forms."""

    def scan(self, path, text):
        module = path[:-3].replace("/", ".")
        stem = module.split(".")[-1]
        vocabulary = stem in self.TEXT_STEMS or module in ("engine.text.housekeeping", "engine.text.box_text", "engine.text.utility_words")
        ui = path.startswith(self.UI_PATHS)
        tree = ast.parse(text, path)
        parents = {c: n for n in ast.walk(tree) for c in ast.iter_child_nodes(n)}
        aliases = imports(tree, module)
        for n in ast.walk(tree):
            check_sql(path, n, parents, self.written, self.SQL_WRITERS, self.template)
            # A module can still expose and raise an exception moved to a sibling.
            # Older tapes name the original module. Require both the binding and a raise.
            if isinstance(n, ast.Raise):
                raised = n.exc.func if isinstance(n.exc, ast.Call) else n.exc
                if isinstance(raised, ast.Name):
                    origin, _, cls = aliases.get(raised.id, "").rpartition(".")
                    if cls == raised.id and origin.rpartition(".")[0] == module.rpartition(".")[0]:
                        self.raised_exports[origin, cls].append((stem, f"{path}:{n.lineno}"))
            if ui and isinstance(n, FUNCTION):
                for d in n.decorator_list:
                    decorator = name(d.func if isinstance(d, ast.Call) else d)
                    if decorator in ("event", "listener", "loop"):
                        self.add("loop" if decorator == "loop" else "listener", module + "." + n.name,
                                 f"{path}:{d.lineno}")
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                self.uses[n.value] += 1
                # Direct guard replies can bypass the exception hierarchy.
                # Index the entire vocabulary, including dynamically built keys.
                if vocabulary and isinstance(parents.get(n), ast.Dict):
                    if n in parents[n].keys:
                        self.add("text", n.value, f"{path}:{n.lineno}")
                if not vocabulary and n.value.isidentifier():
                    ancestor = parents.get(n)
                    while ancestor:
                        if (isinstance(ancestor, ast.Raise) or
                                isinstance(ancestor, FUNCTION) and "refus" in ancestor.name or
                                isinstance(ancestor, ast.Call) and "refus" in name(ancestor.func)):
                            self.guards[n.value].append(f"{path}:{n.lineno}")
                            break
                        if isinstance(ancestor, FUNCTION):
                            break
                        ancestor = parents.get(ancestor)
            if isinstance(n, (ast.Name, ast.Attribute)):
                self.uses[name(n)] += 1
                if ui and qualified(n, aliases).rpartition(".")[0] in ("discord.ui", "ui"):
                    parent = parents.get(n)
                    # A field's type (accept: discord.ui.Button) binds no component; its assigned value would.
                    typed = isinstance(parent, ast.AnnAssign) and n is parent.annotation
                    if isinstance(parent, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and not typed or (
                            isinstance(parent, ast.Call) and name(parent.func) == "partial"):
                        raise ValueError(f"{path}:{n.lineno} unclassified component alias")
            if isinstance(n, ast.ClassDef):
                bases = [qualified(b.value if isinstance(b, ast.Subscript) else b, aliases).split(".")[-1]
                         for b in n.bases]
                if ui and set(bases).intersection((*UI, "UserSelect", "RoleSelect", "ChannelSelect",
                                                   "MentionableSelect", "DynamicItem")):
                    raise ValueError(f"{path}:{n.lineno} unclassified control subclass {n.name}")
                self.classes[module, n.name] = (bases, f"{path}:{n.lineno}")
            if isinstance(n, (ast.Assign, ast.ImportFrom)) or isinstance(n, ast.AnnAssign) and n.value is not None:
                self.binding(path, module, n, parents[n] is tree)
            if not isinstance(n, ast.Call):
                continue
            target = qualified(n.func, aliases)
            self.kind_call(n, target, aliases, module, parents, f"{path}:{n.lineno}")
            if isinstance(parents.get(n), ast.Raise) and not module.startswith("engine."):
                self.game_raises.add(target)
            if target == "engine.game.Texts":
                for kw in n.keywords:
                    if kw.arg == "refusals":
                        self.refusal_keys.update(ast.literal_eval(kw.value))
            fn = target.split(".")[-1] or name(n.func)
            if path == "engine/table/housekeeping.py" and target == "engine.storage.history.append":
                for kind in literals(n.args[5]):
                    self.add("event", "history." + kind, f"{path}:{n.lineno}")
                continue
            if not ui and fn not in self.CALLS:
                continue
            ancestry = []
            parent = parents.get(n)
            while parent:
                ancestry.append(parent)
                parent = parents.get(parent)
            scopes = [x for x in ancestry if isinstance(x, (*FUNCTION, ast.ClassDef))]
            owner = next((x.name for x in scopes if isinstance(x, FUNCTION)), "")
            loc = f"{path}:{n.lineno}"
            try:
                self.game_call(n, fn, target, aliases, path, stem, owner, loc, scopes, ancestry)
                if not ui:
                    continue
                if fn == "add_listener":
                    self.add("listener", module + "." + ast.unparse(n.args[0]) + "." +
                             (literals(n.args[1])[0] if len(n.args) > 1 else "default"), loc)
                kind = None
                if target.rpartition(".")[0] in ("discord.ui", "ui"):
                    kind = UI.get(fn)
                    if not kind and fn not in ("TextInput", "Label", "Checkbox", "TextDisplay", "View"):
                        raise ValueError("unrecognised Discord component " + fn)
                    if self.factory(stem, owner, fn)[0]:
                        continue  # count the calls to these factories
                else:
                    kind = self.factory(stem, owner, fn)[1]
                if kind:
                    title = ".".join([stem] + [x.name for x in reversed(scopes) if x.name != "__init__"])
                    parent = parents[n]
                    if isinstance(parent, (ast.Assign, ast.AnnAssign)):
                        target = parent.targets[0] if isinstance(parent, ast.Assign) else parent.target
                        if name(target):
                            title += "." + name(target)
                    self.count[kind, title] += 1
                    if self.count[kind, title] > 1:
                        title += "." + str(self.count[kind, title])
                    self.add(kind, title, loc)
                    if (module, n.lineno) in self.sites:
                        raise ValueError("two control sites on one line")
                    self.sites[module, n.lineno] = kind + ":" + title
            except (ValueError, IndexError) as exc:
                raise ValueError(f"{loc}: {exc}") from exc

    def kind_call(self, call, target, aliases, module, parents, loc):
        """Note a call that may name an event kind for an engine writer: a module function, or a method of the class
        its receiver parameter is annotated with."""
        outer = parents.get(call)
        while outer is not None and not isinstance(outer, FUNCTION):
            outer = parents.get(outer)
        arguments = (*outer.args.posonlyargs, *outer.args.args, *outer.args.kwonlyargs) if outer else ()
        annotations = {a.arg: a.annotation for a in arguments if a.annotation is not None}
        func = call.func
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id in annotations:
            kind = annotations[func.value.id]
            kind = aliases.get(kind.value, kind.value) if isinstance(kind, ast.Constant) else qualified(kind, aliases)
            target = kind + "." + func.attr
        elif isinstance(func, ast.Name) and func.id not in aliases:
            target = module + "." + func.id   # a function of the same module
        if not target.startswith("engine."):
            return
        enclosing = None
        if outer and module.startswith("engine.") and isinstance(parents.get(outer), ast.Module):
            enclosing = (module + "." + outer.name, [a.arg for a in (*outer.args.posonlyargs, *outer.args.args)],
                         {a.arg for a in arguments})
        self.kind_calls.append((target, call, loc, enclosing))

    def forwarded_kinds(self):
        """The event kinds passed to engine writers found from EVENT_ROOTS (see there)."""
        def argument(call, index, keyword):
            if index is not None and index < len(call.args) and not any(
                    isinstance(a, ast.Starred) for a in call.args[:index + 1]):
                return call.args[index]
            return next((k.value for k in call.keywords if k.arg == keyword), None)

        writers, forwards = dict(EVENT_ROOTS), set()
        while True:
            found = {}
            for i, (target, call, loc, enclosing) in enumerate(self.kind_calls):
                if target not in writers or i in forwards:
                    continue
                expr = argument(call, *writers[target])
                if enclosing and isinstance(expr, ast.Name) and expr.id in enclosing[2]:
                    forwards.add(i)
                    name_, positional, _ = enclosing
                    found[name_] = (positional.index(expr.id) if expr.id in positional else None, expr.id)
            if not found.keys() - writers.keys():
                break
            writers.update(found)
        for i, (target, call, loc, enclosing) in enumerate(self.kind_calls):
            if target not in writers or target in EVENT_ROOTS or i in forwards:
                continue
            expr = argument(call, *writers[target])
            try:
                if expr is None:
                    raise ValueError("missing event kind")
                for kind in literals(expr):
                    self.add("event", "history." + kind, loc)
            except ValueError as exc:
                raise ValueError(f"{loc}: {exc}") from exc

    def finish(self):
        self.forwarded_kinds()
        self.game_finish()
        # A guard can raise a reason whose text key is supplied by the game.
        # Follow the mapping once, even when a key is itself another reason.
        guards = defaultdict(set)
        for reason, sites in self.guards.items():
            guards[reason].update(sites)
            if reason in self.refusal_keys:
                guards[self.refusal_keys[reason]].update(sites)
        errors, forms = EXCEPTIONS.copy(), {"Modal"}
        for bases_set in (errors, forms):
            while True:
                extra = {k for (_, k), (bases, _) in self.classes.items() if bases_set.intersection(bases)}
                if extra <= bases_set:
                    break
                bases_set.update(extra)
        for (mod, cls), (bases, loc) in self.classes.items():
            # The edit parser uses an exception internally. Count it as a game refusal
            # only where a game writer also raises it directly.
            error = f"{mod}.{cls}"
            if error == "engine.table.changes.InvalidEdit" and error not in self.game_raises:
                continue
            if errors.intersection(bases) and not cls.startswith("_"):
                self.add("refusal", mod.split(".")[-1] + "." + cls, loc)
                for alias, site in self.raised_exports[mod, cls]:
                    self.add("refusal", alias + "." + cls, site)
            if forms.intersection(bases) and mod.startswith(self.FORM_MODULES):
                label = mod.split(".")[-1] + "." + cls
                self.add("form", label, loc)
                self.sites[mod, cls] = "form:" + label
        for kind, entries in self.items.items():
            for label, row in entries.items():
                # Source references are a priority hint only. A generic local
                # name like "b" says nothing about a particular button.
                suffix = label.split(".")[-1]
                if kind == "text" and label in guards:
                    row["guards"] = sorted(guards[label])
                uses = self.uses[label] if kind in ("text", "question") else self.uses[suffix]
                row["uses"] = len(row["at"]) + (0 if kind in ("button", "menu") else uses)

    @classmethod
    def scan_tree(cls, root):
        inv = cls()
        for folder in cls.FOLDERS:
            for p in sorted((root / folder).rglob("*.py")):
                inv.scan(p.relative_to(root).as_posix(), p.read_text("utf-8-sig"))
        return inv


def has_text(r, key):
    return key in r.i18n.CATALOG or key in r.neutral.ENGLISH


LITERALS = r"'[^']*'(?:\s*,\s*'[^']*')*"


def checks(sql):
    """The body of every CHECK (...) in a statement, parentheses balanced."""
    out = []
    for match in re.finditer(r"\bCHECK\s*\(", sql, re.I):
        depth, start = 1, match.end()
        for i in range(start, len(sql)):
            depth += {"(": 1, ")": -1}.get(sql[i], 0)
            if not depth:
                out.append(sql[start:i])
                break
    return out


def allowed_kinds(sql, where):
    """The kinds one statement admits, parsed whole or refused: a table's one CHECK on kind that is exactly
    `kind IN ('a', ...)`, or a BEFORE INSERT trigger whose RAISE(ABORT) fires first on any other kind
    (`WHERE NEW.kind IS NOT 'a' OR ...` or `WHERE NEW.kind NOT IN ('a', ...) OR ...`)."""
    if re.match(r"\s*CREATE\s+TABLE\b", sql, re.I):
        # CHECKs all hold at once, so other CHECKs that mention kind can only narrow the one plain list.
        lists = [m for body in checks(sql)
                 if (m := re.fullmatch(rf"\s*kind\s+IN\s*\(\s*({LITERALS})\s*\)\s*", body, re.I))]
        if len(lists) != 1:
            raise ValueError(f"{where}: expected one CHECK that is exactly kind IN ('...', ...), found {len(lists)}")
        return re.findall(r"'([^']*)'", lists[0][1])
    shape = re.fullmatch(r"\s*CREATE\s+TRIGGER\s+(?:IF\s+NOT\s+EXISTS\s+)?\w+\s+BEFORE\s+INSERT\s+ON\s+\w+\s+"
                         r"BEGIN\s+SELECT\s+RAISE\s*\(\s*ABORT\s*,\s*'[^']*'\s*\)\s+WHERE\s+([^;]*);\s*END\s*", sql, re.I)
    if not shape:
        raise ValueError(f"{where}: not a BEFORE INSERT trigger that only raises")
    first = re.match(rf"\s*NEW\.kind\s+(?:IS\s+NOT\s+('[^']*')|NOT\s+IN\s*\(\s*({LITERALS})\s*\))\s*(?:OR\b|$)",
                     shape[1], re.I)
    if not first:
        raise ValueError(f"{where}: the trigger does not refuse every other kind in its first condition")
    return re.findall(r"'([^']*)'", first[1] or first[2])


def statement_origin(root, name, folders):
    """Where the schema files last create a trigger, at its first line."""
    found = None
    for p in sorted([p for folder in folders for p in (root / folder).glob("[0-9]*.sql")], key=lambda p: p.name):
        text = p.read_text("utf-8-sig")
        match = re.search(rf"CREATE TRIGGER (?:IF NOT EXISTS )?{name}\b", text, re.I)
        if match:
            found = f"{p.relative_to(root).as_posix()}:{text.count(chr(10), 0, match.start()) + 1}"
    if found is None:
        raise ValueError(f"no schema file creates trigger {name}")
    return found


def check_writers(db, inv):
    for table, paths in inv.SQL_WRITERS.items():
        row = db.execute("SELECT type FROM sqlite_master WHERE name=?", (table,)).fetchone()
        if row is None or row[0] != ("table" if paths else "view"):
            raise ValueError(f"SQL_WRITERS expects {table} to be a {'table' if paths else 'view'}, found {row}")
        for path in sorted(paths):
            if (table, path) not in inv.written:
                raise ValueError(f"SQL_WRITERS lists {path} for {table}, which it no longer writes")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path)
    parser.add_argument("output", type=Path)
    games.option(parser)
    args = parser.parse_args()
    root, output = args.tree.resolve(), args.output.resolve()
    game = games.load(args.game)
    r = offline_game.open_tree(root, game)
    tree = asyncio.run(game.registration())
    inv = game.inventory(root, tree, r)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(inv.items, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf8")
    print({k: len(v) for k, v in inv.items.items()})
    return tree


if __name__ == "__main__":
    main()
