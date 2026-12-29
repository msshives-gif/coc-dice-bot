"""The second game's inventory: its files, and the calls that name its History kinds."""
import ast

if __package__:
    from . import facts_im, inventory, journal_adapter
    from .inventory import literals
else:
    import facts_im
    import inventory
    import journal_adapter
    from inventory import literals

# The engine files that write rows naming a kind: the shared journal's, and no table of this game names one.
SQL_WRITERS = inventory.JOURNAL_WRITERS
# A History event's kind is the first argument of the journal's event(), or the second of the wound
# recorder that calls it (imbot/wound_changes.py::_record); that one passes its own parameter on.
# Roster changes and provenance go through engine/storage/history.py::append_change.
KIND_ARGUMENT = {"event": 0, "_record": 1, "append_change": 4}


class Inventory(inventory.Inventory):
    TEXT_STEMS = (*inventory.Inventory.TEXT_STEMS, "catalogue_talents", "catalogue_creation", "catalogue_experience",
                  "catalogue_campaigns", "catalogue_patrons", "catalogue_corruption", "catalogue_effects",
                  "catalogue_influence", "catalogue_standing", "catalogue_extended", "catalogue_pdf")
    FOLDERS = ("apps/im_bot", "imbot", "engine")
    UI_PATHS = ("apps/im_bot/", "engine/discord/")
    FORM_MODULES = ("apps.im_bot.", "engine.discord.")
    SQL_WRITERS = SQL_WRITERS
    CALLS = (*KIND_ARGUMENT, "append")

    def binding(self, path, module, n, top_level):
        if module == "engine.table.campaign_events" and isinstance(n, ast.Assign):
            for kind in literals(n.value):
                self.add("event", "history." + kind, f"{path}:{n.lineno}")
        if module == "engine.text.neutral" and isinstance(n, ast.Assign) and any(
                getattr(target, "id", "") == "CAMPAIGN_REFUSALS" for target in n.targets):
            for key in n.value.keys:
                self.add("text", key.value, f"{path}:{key.lineno}")

    def template(self, path, sql):
        # a sheet's own rows: the fixed table lists of copy_sheet and the score and advance edits; and a gear row's
        # update and insertion in its section's table (imbot/gear_sheet.py::TABLES); none of them names a kind
        return (path == "imbot/changes.py" and sql.startswith(("INSERT INTO {}(character_id,", "INSERT INTO {} VALUES"))
                or path == "imbot/outfitting.py" and sql.startswith(("UPDATE {} SET note=", "UPDATE {} SET qualities="))
                or path == "imbot/gear_changes.py"
                and sql.startswith(("UPDATE {} SET ", "INSERT INTO {}(character_id,")))

    def game_call(self, n, fn, target, aliases, path, stem, owner, loc, scopes, ancestry):
        if target == "engine.storage.history.append" and path == "engine/table/housekeeping.py":
            for kind in literals(n.args[5]):
                self.add("event", "history." + kind, loc)
            return
        shared = path in ("engine/table/housekeeping.py", "engine/table/transfer.py")
        if fn not in KIND_ARGUMENT or not (shared or path.startswith(("imbot/", "apps/im_bot/"))):
            return
        if fn == "event" and not target.endswith(".journal.event"):
            return
        if fn == "_record" and stem != "wound_changes":
            return  # imbot/rolls.py has its own _record, which saves a reading
        index = KIND_ARGUMENT[fn]
        expr = n.args[index] if len(n.args) > index else next((k.value for k in n.keywords if k.arg == "kind"), None)
        if (fn, stem, owner, getattr(expr, "id", None)) == ("event", "wound_changes", "_record", "kind"):
            return  # the kinds are the literals its callers pass
        if expr is None:
            raise ValueError("missing event kind")
        for kind in literals(expr):
            self.add("event", "history." + kind, loc)


def refusal_keys(root):
    """The text keys this game answers a refusal with: Outcome("refused", Msg(key)), a shared or local refusal helper, a
    Msg(key) raised, and a command's private reply of render(key) before it acts. Coverage credits one when its
    text is shown. A key built at run time is not listed."""
    found = {}
    for folder in Inventory.FOLDERS:
        for p in sorted((root / folder).rglob("*.py")):
            path = p.relative_to(root).as_posix()
            tree = ast.parse(p.read_text("utf-8-sig"), path)
            parents = {c: n for n in ast.walk(tree) for c in ast.iter_child_nodes(n)}
            for n in ast.walk(tree):
                if not isinstance(n, ast.Call) or not isinstance(n.func, (ast.Name, ast.Attribute)):
                    continue
                fn = getattr(n.func, "id", getattr(n.func, "attr", ""))
                key = None
                if fn == "Outcome" and n.args and getattr(n.args[0], "value", None) == "refused":
                    why = n.args[1] if len(n.args) > 1 else next((k.value for k in n.keywords if k.arg == "why"), None)
                    if isinstance(why, ast.Call) and getattr(why.func, "id", "") == "Msg" and why.args:
                        key = getattr(why.args[0], "value", None)
                # Keep the recorded inventory's local helper names. Following aliases
                # would also count the separate "refused" sites in older recordings.
                elif fn in ("_refuse", "refuse") and n.args:
                    key = getattr(n.args[0], "value", None)
                elif fn == "finish_refusal" and len(n.args) > 1:
                    key = getattr(n.args[1], "value", None)
                elif fn == "Msg" and n.args and isinstance(parents.get(parents.get(n)), ast.Raise):
                    key = getattr(n.args[0], "value", None)
                elif fn == "owned_sheet" and path.startswith("apps/im_bot/"):
                    if not any(arg.arg == "denied" for arg in n.keywords):
                        key = "jr_sheet_denied"
                    for arg in n.keywords:
                        if arg.arg in ("missing", "denied") and isinstance(arg.value, ast.Constant):
                            found.setdefault(arg.value.value, f"{path}:{n.lineno}")
                elif fn == "private" and path.startswith("apps/im_bot/") and len(n.args) > 1 and isinstance(
                        n.args[1], ast.Call) and getattr(n.args[1].func, "id", "") == "render" and n.args[1].args:
                    key = getattr(n.args[1].args[0], "value", None)
                if isinstance(key, str):
                    found.setdefault(key, f"{path}:{n.lineno}")
            if path == "imbot/talents.py":
                # prepare and repeat_problem can return a refusal key for the writer.
                for fn in tree.body:
                    if isinstance(fn, ast.FunctionDef) and fn.name in ("prepare", "repeat_problem"):
                        for n in ast.walk(fn):
                            if isinstance(n, ast.Return) and isinstance(n.value, ast.Constant):
                                found.setdefault(n.value.value, f"{path}:{n.lineno}")
    return found


def build(root, tree, r):
    inv = journal_adapter.build_inventory(root, tree, r, Inventory, facts_im)
    texts = inv.items["text"]
    for key in ("maximum", "allowance", "toughness", "initiative", "untreated", "standing"):
        inv.add("fact", "sheet." + key, "imbot/sheet.py:87")
    inv.finish()
    for key, where in refusal_keys(root).items():
        if key not in texts:      # a journal reason ("expired"): the engine shows it as a text listed already
            continue
        inv.add("refusal", "text." + key, where)
        inv.items["refusal"]["text." + key]["uses"] = 1
    return inv
