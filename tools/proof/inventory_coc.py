"""The CoC inventory: where its event and question kinds are named, and which files may write them."""
import ast
import re

if __package__:
    from . import facts_coc, inventory
    from .inventory import FUNCTION, literals, name, qualified
else:
    import facts_coc
    import inventory
    from inventory import FUNCTION, literals, name, qualified

HELPERS = {"damage_question": (3, "damage."), "damage_form": (2, ""),
           "_confirm_command": (4, "campaign."), "participant_question": (2, "")}
EVENT_WRITERS = {"log_event": 2, "log_sheet_change": 4, "_leave": 3}
# _leave is the campaign roster's event writer (engine/table/roster.py::CampaignRoster._leave) wherever it is
# called, except in these screens, whose own _leave (a held move, a waiter leaving a queue) names no kind.
SCREEN_LEAVES = ("apps/discord_bot/creation/choices_views.py", "apps/discord_bot/creation/choices_form.py",
                 "apps/discord_bot/play/rolls/keeper_pick_views.py")
# Every file that writes rows naming an event or question kind. The old names are read-only
# views now, so a write to one is unclassified. build() checks each name against the schema
# and each allowance against the scan, so a moved table or writer fails instead of hiding.
SQL_WRITERS = inventory.JOURNAL_WRITERS | {"questions": set(),
                                          "pulp_events": {"cocbot/pulp/service.py", "cocbot/combat_attacks.py"},
                                          "roll_events": set(),
                                          "campaign_events": set()}
# History lines reach engine/storage/history.py only through these, so EVENT_WRITERS sees every kind.
HISTORY_ROUTES = {("engine/table/roster.py", "log_event"), ("cocbot/characters/sheet_log.py", "log_sheet_change"),
                  ("engine/storage/history.py", "append_change")}
SCHEMA_FOLDERS = ("data/sql", "engine/schema")
# A creation screen names the stored kind it waits on as its waiting_kind; creation_views.py::declare asks it, or
# its getattr default when the screen sets none. A restored screen reads back the kind it was saved with.
WAITING_PATHS = ("apps/discord_bot/creation/",)
RESTORED_KIND = "q['kind']"
RESTORED_BY = "apps/discord_bot/recovery/step_questions.py"   # the one caller of declare that passes a saved kind
CREATION_VIEWS = "apps/discord_bot/creation/creation_views.py"
CREATION_DECLARE = "apps.discord_bot.creation.creation_views.declare"
GAME_KINDS = "cocbot.event_kinds"
SHARED_KINDS = "engine.table.campaign_events"


class Inventory(inventory.Inventory):
    FOLDERS = ("apps/discord_bot", "cocbot", "engine")
    UI_PATHS = ("apps/discord_bot/", "engine/discord/")
    FORM_MODULES = ("apps.discord_bot.", "engine.discord.")
    SQL_WRITERS = SQL_WRITERS
    CALLS = ("ask", "record_refusal", "append", "append_change", *EVENT_WRITERS)

    def __init__(self):
        super().__init__()
        self.constants = {}
        self.reexports = {}
        self.events = []

    def template(self, path, sql):
        # copy rows from the fixed SHEET_TABLES list
        return (path == "cocbot/db/repo_investigators.py" and sql.startswith("INSERT INTO {} (investigator_id, ")
                and "FROM {} WHERE investigator_id=?" in sql)

    def binding(self, path, module, n, top_level):
        if path.startswith(WAITING_PATHS) and not isinstance(n, ast.ImportFrom):
            self.waiting(path, n)
        if module not in (GAME_KINDS, SHARED_KINDS):
            return
        if not top_level:
            raise ValueError(f"{path}:{n.lineno}: unclassified nested event binding")
        if isinstance(n, ast.ImportFrom):
            # The game can re-export shared names before that module has been scanned.
            if module == GAME_KINDS and not n.level and n.module == SHARED_KINDS:
                for item in n.names:
                    self.reexports[module + "." + (item.asname or item.name)] = SHARED_KINDS + "." + item.name
            return
        for target in n.targets if isinstance(n, ast.Assign) else [n.target]:
            if not isinstance(target, ast.Name):
                raise ValueError(f"{path}:{n.lineno}: unclassified event binding")
            if target.id in ("PULP_PREFIX", "PULP_LUCK"):
                continue
            key = module + "." + target.id
            self.reexports.pop(key, None)  # a later assignment replaces the import
            self.constants[key] = literals(n.value)
            for value in self.constants[key]:
                self.add("event", "history." + value, f"{path}:{n.lineno}")

    def waiting(self, path, n):
        """The kinds a creation screen waits on: every literal assigned to waiting_kind (alone, annotated, or in a
        tuple or list)."""
        for target in n.targets if isinstance(n, ast.Assign) else [n.target]:
            if isinstance(target, (ast.Tuple, ast.List)):
                if not (isinstance(n.value, (ast.Tuple, ast.List)) and len(n.value.elts) == len(target.elts)):
                    if any(name(t) == "waiting_kind" for t in target.elts):
                        raise ValueError(f"{path}:{n.lineno}: unclassified waiting_kind")
                    continue
                bound = zip(target.elts, n.value.elts)
            else:
                bound = [(target, n.value)]
            for t, value in bound:
                if name(t) != "waiting_kind" or ast.unparse(value) == RESTORED_KIND:
                    continue
                try:
                    keys = literals(value)
                except ValueError as exc:
                    raise ValueError(f"{path}:{n.lineno}: {exc}") from exc
                for key in keys:
                    self.add("question", key, f"{path}:{n.lineno}")

    def factory(self, stem, owner, fn):
        return ((stem, owner) == ("panels", "btn"),
                "button" if fn == "btn" else None)

    def game_call(self, n, fn, target, aliases, path, stem, owner, loc, scopes, ancestry):
        history_call = target in ("cocbot.db.history.append", "engine.storage.history.append",
                                  "engine.storage.history.append_change")
        if path == "engine/storage/history.py" and target in ("append", "append_change"):
            history_call = True
        if history_call and (path, owner) == ("engine/table/housekeeping.py", "forfeit"):
            self.event(n.args[5], aliases, stem, owner, loc, scopes)
        elif history_call and (path, owner) not in HISTORY_ROUTES:
            raise ValueError("unclassified History writer")
        if fn in EVENT_WRITERS and (fn != "_leave" or path not in SCREEN_LEAVES):
            index = EVENT_WRITERS[fn]
            expr = n.args[index] if len(n.args) > index else next(
                (k.value for k in n.keywords if k.arg == "kind"), None)
            self.event(expr, aliases, stem, owner, loc, scopes)
        if fn == "declare" and (target == CREATION_DECLARE or path == CREATION_VIEWS and isinstance(n.func, ast.Name)):
            self.screen_declare(n, path, loc)
        # declare names the kind attach later asks. A refusal writes its kind already closed.
        elif fn in HELPERS or fn in ("ask", "declare") or target == "engine.storage.questions.record_refusal":
            self.question(stem, owner, n, ancestry, loc)

    def screen_declare(self, call, path, loc):
        """declare(view, iid, step, state, kind): getattr(view, "waiting_kind", default), whose other kinds are
        read where waiting_kind is set, or, in recovery alone, a restored screen's saved kind read back."""
        kind = call.args[4] if len(call.args) > 4 else next((k.value for k in call.keywords if k.arg == "kind"), None)
        if kind is not None and ast.unparse(kind) == RESTORED_KIND and path == RESTORED_BY:
            return
        if not (isinstance(kind, ast.Call) and name(kind.func) == "getattr" and len(kind.args) == 3
                and getattr(kind.args[1], "value", None) == "waiting_kind"):
            raise ValueError("unclassified waiting kind " + (ast.unparse(kind) if kind else "?"))
        for key in literals(kind.args[2]):
            self.add("question", key, loc)

    def event(self, expr, aliases, stem, owner, loc, scopes):
        if isinstance(expr, ast.IfExp):
            for arm in (expr.body, expr.orelse):
                self.event(arm, aliases, stem, owner, loc, scopes)
        elif isinstance(expr, ast.Constant):
            for value in literals(expr):
                self.add("event", "history." + value, loc)
        elif (key := qualified(expr, aliases)).rpartition(".")[0] in (GAME_KINDS, SHARED_KINDS):
            self.events.append((key, loc))
        elif (isinstance(expr, ast.Subscript) and qualified(expr.value, aliases) == GAME_KINDS + ".PULP_LUCK"
              and ast.unparse(expr.slice) == "kind"):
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
        if fn == "ask" and len(call.args) == 1 and stem in ("ammo_views", "weapon_list_views"):
            return  # ammunition prompt, in memory
        if fn == "ask" and isinstance(call.func, ast.Name) and any(
                isinstance(d, FUNCTION) and d.name == "ask" for scope in parents if isinstance(scope, FUNCTION)
                for d in ast.walk(scope) if d is not scope):
            return  # a local helper named ask; the questions it asks are scanned where it calls them
        if stem == "creation_views" and owner == "declare" and fn == "declare" and name(
                call.args[1] if len(call.args) > 1 else None) == "kind":
            return  # forwards the kind its caller read from the screen
        value = call.args[index] if len(call.args) > index else next(
            (k.value for k in call.keywords if k.arg == "kind"), None)
        if value is None:
            raise ValueError("missing question kind")
        if fn in ("ask", "declare") and not isinstance(value, (ast.Constant, ast.IfExp)):
            if owner in HELPERS and ast.unparse(value) in ("kind", "'damage.' + kind", "'campaign.' + kind"):
                return
            if stem in ("questions", "question_records") and owner in ("ask", "attach") and name(value) == "kind":
                return  # forwards its caller's kind (attach: the kind its view declared)
            if stem == "questions" and owner == "successor" and ast.unparse(value) == "row[0]":
                return  # the runner reuses the original question's kind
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

    def game_finish(self):
        for key, loc in self.events:
            key = self.reexports.get(key, key)
            if key not in self.constants:
                raise ValueError(f"{loc} unknown event constant {key}")
            for value in self.constants[key]:
                self.add("event", "history." + value, loc)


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


def build(root, tree, r):
    inv = Inventory.scan_tree(root)
    inv.commands(tree, root)
    texts = inv.items["text"]
    for key in list(texts):
        if not inventory.has_text(r, key):
            del texts[key]
    for key in r.i18n.CATALOG.keys() - texts.keys():
        if "history." + key not in inv.items["event"]:
            raise ValueError(f"missing text definition {key}")
        inv.add("text", key, inv.items["event"]["history." + key]["at"][0])
    with r.prepared_db(r.seed, in_memory=True) as (uri, _):
        with facts_coc.readonly(uri, r) as db:
            facts_coc.describe(db, inv, root, r)
            inventory.check_writers(db, inv)
            for table, group in (("pulp_events", "pulp"), ("roll_events", "roll")):
                physical, statement, sql = kind_source(db, table)
                where = (facts_coc.origin(root, physical, "kind") if statement == physical
                         else inventory.statement_origin(root, statement, SCHEMA_FOLDERS))
                for key in inventory.allowed_kinds(sql, statement):
                    inv.add("event", group + "." + key, where)
    inv.finish()
    return inv
