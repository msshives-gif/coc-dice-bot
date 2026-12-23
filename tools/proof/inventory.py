"""python tools/proof/inventory.py TREE inventory.json"""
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
    from . import facts_coc, offline_game
else:
    import facts_coc
    import offline_game

UI = {"Button": "button", "button": "button", "Select": "menu", "select": "menu",
      "RadioGroup": "menu", "CheckboxGroup": "menu"}
HELPERS = {"damage_question": (3, "damage."), "damage_form": (2, ""),
           "_confirm_command": (5, "campaign."), "participant_question": (2, "")}
FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)
EXCEPTIONS = {n for n, t in vars(builtins).items() if isinstance(t, type) and issubclass(t, Exception)}
EVENT_WRITERS = {"_log": 2, "log_sheet_change": 4, "_leave": 3}
WRITE = re.compile(r'\b(INSERT(?:\s+OR\s+\w+)?\s+INTO|REPLACE\s+INTO|UPDATE)\s+["\x60\[]?(?:\w+\.)?(\w+|\{\})', re.I)
# Every file that writes rows naming an event or question kind. The old names are read-only
# views now, so a write to one is unclassified. build() checks each name against the schema
# and each allowance against the scan, so a moved table or writer fails instead of hiding.
SQL_WRITERS = {"question_records": {"engine/storage/questions.py"},
               "questions": set(),
               "pulp_events": {"cocbot/pulp/service.py", "cocbot/combat_attacks.py"},
               "payments": {"engine/table/test_sets.py"},
               "roll_events": set(),
               "events": {"engine/storage/history.py", "engine/table/journal.py", "engine/table/test_sets.py"},
               "campaign_events": set()}
# History lines reach engine/storage/history.py only through these, so EVENT_WRITERS sees every kind.
HISTORY_ROUTES = {("cocbot/campaigns/roster.py", "_log"), ("cocbot/characters/sheet_log.py", "log_sheet_change"),
                  ("cocbot/db/history.py", "append")}


def check_sql(path, node, parents, used=None):
    if isinstance(node, ast.JoinedStr):
        sql = "".join(s.value if isinstance(s, ast.Constant) else "{}" for s in node.values)
    elif isinstance(node, ast.Constant) and isinstance(node.value, str) and not isinstance(parents.get(node), ast.JoinedStr):
        sql = node.value
    else:
        return
    for match in WRITE.finditer(sql):
        op, table = match[1].lower(), match[2].lower()
        if table == "{}":
            if (path == "cocbot/db/repo_investigators.py" and sql.startswith("INSERT INTO {} (investigator_id, ")
                    and "FROM {} WHERE investigator_id=?" in sql):
                continue  # copy rows from the fixed SHEET_TABLES list
        elif table not in SQL_WRITERS:
            continue
        elif not SQL_WRITERS[table]:
            pass  # a read-only view: any write to it is unclassified
        else:
            if used is not None and path in SQL_WRITERS[table] and op != "update":
                used.add((table, path))  # only a write that creates rows satisfies an allowance
            if op == "update":
                assignments = re.split(r"\bwhere\b|;", sql[match.end():], maxsplit=1, flags=re.I)[0]
                if not re.search(r'\bkind\b["\x60\]]?\s*=|\{\}', assignments, re.I):
                    continue
            elif op.startswith("insert") and path in SQL_WRITERS[table]:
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
    def __init__(self):
        self.items = defaultdict(dict)
        self.sites = {}
        self.uses = Counter()
        self.classes = {}
        self.count = Counter()
        self.constants = {}
        self.events = []
        self.guards = defaultdict(list)
        self.written = set()

    def add(self, kind, label, where):
        row = self.items[kind].setdefault(label, {"at": []})
        if where not in row["at"]:
            row["at"].append(where)

    def commands(self, tree, root):
        def source(func):
            func = inspect.unwrap(func)
            return f"{Path(inspect.getfile(func)).relative_to(root).as_posix()}:{func.__code__.co_firstlineno}"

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

    def scan(self, path, text):
        module = path[:-3].replace("/", ".")
        stem = module.split(".")[-1]
        ui = path.startswith(("apps/discord_bot/", "engine/discord/"))
        tree = ast.parse(text, path)
        parents = {c: n for n in ast.walk(tree) for c in ast.iter_child_nodes(n)}
        aliases = imports(tree, module)
        for n in ast.walk(tree):
            check_sql(path, n, parents, self.written)
            if ui and isinstance(n, FUNCTION):
                for d in n.decorator_list:
                    decorator = name(d.func if isinstance(d, ast.Call) else d)
                    if decorator in ("event", "listener", "loop"):
                        self.add("loop" if decorator == "loop" else "listener", module + "." + n.name,
                                 f"{path}:{d.lineno}")
                if n.name.startswith("on_") and isinstance(parents.get(n), ast.ClassDef) and any(
                        name(b) in ("Bot", "Client") for b in parents[n].bases):
                    self.add("listener", module + "." + n.name, f"{path}:{n.lineno}")
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                self.uses[n.value] += 1
                # Direct guard replies can bypass the exception hierarchy.
                # Index the entire vocabulary, including dynamically built keys.
                if stem in ("catalogue", "neutral") and isinstance(parents.get(n), ast.Dict):
                    if n in parents[n].keys:
                        self.add("text", n.value, f"{path}:{n.lineno}")
                if stem not in ("catalogue", "neutral") and n.value.isidentifier():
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
                    if isinstance(parent, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) or (
                            isinstance(parent, ast.Call) and name(parent.func) == "partial"):
                        raise ValueError(f"{path}:{n.lineno} unclassified component alias")
            if isinstance(n, ast.ClassDef):
                bases = [qualified(b.value if isinstance(b, ast.Subscript) else b, aliases).split(".")[-1]
                         for b in n.bases]
                if ui and set(bases).intersection((*UI, "UserSelect", "RoleSelect", "ChannelSelect",
                                                   "MentionableSelect", "DynamicItem")):
                    raise ValueError(f"{path}:{n.lineno} unclassified control subclass {n.name}")
                self.classes[module, n.name] = (bases, f"{path}:{n.lineno}")
            if path == "cocbot/event_kinds.py" and isinstance(n, ast.Assign):
                if name(n.targets[0]) in ("PULP_PREFIX", "PULP_LUCK"):
                    continue
                for value in literals(n.value):
                    self.add("event", "history." + value, f"{path}:{n.lineno}")
                    self.constants[name(n.targets[0])] = value
            if not isinstance(n, ast.Call):
                continue
            target = qualified(n.func, aliases)
            fn = target.split(".")[-1] or name(n.func)
            if not ui and fn not in ("ask", "append", *EVENT_WRITERS):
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
                if fn == "append" and target in ("cocbot.db.history.append", "engine.storage.history.append") \
                        and (path, owner) not in HISTORY_ROUTES:
                    raise ValueError("unclassified History writer")
                if fn in EVENT_WRITERS and (fn, stem) != ("_leave", "keeper_pick_views"):
                    index = EVENT_WRITERS[fn]
                    expr = n.args[index] if len(n.args) > index else next(
                        (k.value for k in n.keywords if k.arg == "kind"), None)
                    self.event(expr, aliases, stem, owner, loc, scopes)
                if fn in HELPERS or fn == "ask":
                    self.question(stem, owner, n, ancestry, loc)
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
                    if (stem, owner) in (("panels", "btn"), ("sheet_pages", "_button")):
                        continue  # count the calls to these factories
                elif fn == "btn" or (stem == "sheet_pages" and fn == "_button"):
                    kind = "button"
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

    def event(self, expr, aliases, stem, owner, loc, scopes):
        if isinstance(expr, ast.IfExp):
            for arm in (expr.body, expr.orelse):
                self.event(arm, aliases, stem, owner, loc, scopes)
        elif isinstance(expr, ast.Constant):
            for value in literals(expr):
                self.add("event", "history." + value, loc)
        elif isinstance(expr, (ast.Attribute, ast.Name)) and qualified(expr, aliases).startswith(
                ("cocbot.event_kinds.", "event_kinds.", "ek.")):
            self.events.append((qualified(expr, aliases).split(".")[-1], loc))
        elif isinstance(expr, ast.Subscript) and ast.unparse(expr) == "ek.PULP_LUCK[kind]":
            return  # values reference the same constants
        elif (stem, name(expr)) in {("hits", "kind"), ("fatal_first_aid", "event")}:
            assignments = [v for v in ast.walk(scopes[0]) if isinstance(v, ast.Assign)
                           and name(v.targets[0]) == name(expr)]
            if not assignments:
                raise ValueError("unresolved local event")
            for assignment in assignments:
                self.event(assignment.value, aliases, stem, owner, loc, scopes)
        elif (stem, owner, name(expr)) != ("roster", "_leave", "kind"):
            raise ValueError("unclassified event " + (ast.unparse(expr) if expr else "?"))

    def question(self, stem, owner, call, parents, loc):
        fn = name(call.func)
        index, prefix = HELPERS.get(fn, (1, ""))
        if fn == "ask" and len(call.args) == 1 and stem in ("ammo_views", "sheet_pages"):
            return  # ammunition prompt, in memory
        if fn == "ask" and isinstance(call.func, ast.Name) and any(
                isinstance(d, FUNCTION) and d.name == "ask" for scope in parents if isinstance(scope, FUNCTION)
                for d in ast.walk(scope) if d is not scope):
            return  # a local helper named ask; the questions it asks are scanned where it calls them
        value = call.args[index] if len(call.args) > index else next(
            (k.value for k in call.keywords if k.arg == "kind"), None)
        if value is None:
            raise ValueError("missing question kind")
        if fn == "ask" and not isinstance(value, (ast.Constant, ast.IfExp)):
            if owner in HELPERS and ast.unparse(value) in ("kind", "'damage.' + kind", "'campaign.' + kind"):
                return
            if stem in ("questions", "question_records") and owner == "ask" and name(value) == "kind":
                return
            if stem == "question_recovery" and ast.unparse(value) in ("kind", "q['kind']"):
                return  # a saved kind read back
            if stem in ("table_views", "talent_run_controls") and ast.unparse(value) in ("kind", "'run.' + kind"):
                loop = next(x for x in parents if isinstance(x, ast.For))
                for pair in loop.iter.elts:
                    for key in literals(pair.elts[1]):
                        self.add("question", ("run." if stem == "talent_run_controls" else "") + key,
                                 loc.split(":")[0] + ":" + str(pair.lineno))
                return
        for key in literals(value):
            self.add("question", prefix + key, loc)

    def finish(self):
        for key, loc in self.events:
            if key not in self.constants:
                raise ValueError(f"{loc} unknown event constant {key}")
            self.add("event", "history." + self.constants[key], loc)
        errors, forms = EXCEPTIONS.copy(), {"Modal"}
        for bases_set in (errors, forms):
            while True:
                extra = {k for (_, k), (bases, _) in self.classes.items() if bases_set.intersection(bases)}
                if extra <= bases_set:
                    break
                bases_set.update(extra)
        for (mod, cls), (bases, loc) in self.classes.items():
            # The game's questions, rolls and joins run on engine storage and the journal runner,
            # so every engine exception can reach a player. Private control-flow classes are not refusals.
            if errors.intersection(bases) and not cls.startswith("_"):
                self.add("refusal", mod.split(".")[-1] + "." + cls, loc)
            if forms.intersection(bases) and mod.startswith(("apps.discord_bot.", "engine.discord.")):
                label = mod.split(".")[-1] + "." + cls
                self.add("form", label, loc)
                self.sites[mod, cls] = "form:" + label
        for kind, entries in self.items.items():
            for label, row in entries.items():
                # Source references are a priority hint only. A generic local
                # name like "b" says nothing about a particular button.
                suffix = label.split(".")[-1]
                if kind == "text" and label in self.guards:
                    row["guards"] = sorted(set(self.guards[label]))
                uses = self.uses[label] if kind in ("text", "question") else self.uses[suffix]
                row["uses"] = len(row["at"]) + (0 if kind in ("button", "menu") else uses)


def scan(root):
    inv = Inventory()
    for folder in ("apps/discord_bot", "cocbot", "engine"):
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


def kind_source(db, table):
    """The statement that limits a table's kinds, followed through a view of an old name."""
    row = db.execute("SELECT type, sql FROM sqlite_master WHERE name=?", (table,)).fetchone()
    if row is None:
        raise ValueError(f"missing table {table}")
    if row[0] == "table":
        return table, table, row[1]
    if (table, row[0]) != ("roll_events", "view") or not re.search(r"\bFROM\s+payments\b", row[1], re.I):
        raise ValueError(f"unclassified {row[0]} {table}")
    triggers = [(n, sql) for n, sql in db.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='trigger' AND tbl_name='payments' ORDER BY name")
        if re.search(r"\bNEW\.kind\b", sql, re.I)]
    if len(triggers) != 1:
        raise ValueError(f"expected one trigger limiting payments.kind, found {[n for n, _ in triggers]}")
    return "payments", triggers[0][0], triggers[0][1]


def statement_origin(root, name):
    """Where the schema files last create a trigger, at its first line."""
    found = None
    for p in sorted([*(root / "data/sql").glob("[0-9]*.sql"), *(root / "engine/schema").glob("[0-9]*.sql")],
                    key=lambda p: p.name):
        text = p.read_text("utf-8-sig")
        match = re.search(rf"CREATE TRIGGER (?:IF NOT EXISTS )?{name}\b", text, re.I)
        if match:
            found = f"{p.relative_to(root).as_posix()}:{text.count(chr(10), 0, match.start()) + 1}"
    if found is None:
        raise ValueError(f"no schema file creates trigger {name}")
    return found


def check_writers(db, inv):
    for table, paths in SQL_WRITERS.items():
        row = db.execute("SELECT type FROM sqlite_master WHERE name=?", (table,)).fetchone()
        if row is None or row[0] != ("table" if paths else "view"):
            raise ValueError(f"SQL_WRITERS expects {table} to be a {'table' if paths else 'view'}, found {row}")
        for path in sorted(paths):
            if (table, path) not in inv.written:
                raise ValueError(f"SQL_WRITERS lists {path} for {table}, which it no longer writes")


def build(root, tree, r):
    inv = scan(root)
    inv.commands(tree, root)
    texts = inv.items["text"]
    for key in list(texts):
        if not has_text(r, key):
            del texts[key]
    for key in r.i18n.CATALOG.keys() - texts.keys():
        if "history." + key not in inv.items["event"]:
            raise ValueError(f"missing text definition {key}")
        inv.add("text", key, inv.items["event"]["history." + key]["at"][0])
    with r.prepared_db(r.seed, in_memory=True) as (uri, _):
        with facts_coc.readonly(uri, r) as db:
            facts_coc.describe(db, inv, root, r)
            check_writers(db, inv)
            for table, group in (("pulp_events", "pulp"), ("roll_events", "roll")):
                physical, statement, sql = kind_source(db, table)
                where = (facts_coc.origin(root, physical, "kind") if statement == physical
                         else statement_origin(root, statement))
                for key in allowed_kinds(sql, statement):
                    inv.add("event", group + "." + key, where)
    inv.finish()
    return inv


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    root, output = args.tree.resolve(), args.output.resolve()
    r = offline_game.open_tree(root)
    inv = build(root, asyncio.run(offline_game.registration()), r)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(inv.items, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf8")
    print({k: len(v) for k, v in inv.items.items()})


if __name__ == "__main__":
    main()
