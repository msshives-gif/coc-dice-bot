"""Find button, menu and form callbacks with a path that ends without the answer the code knows.

python tools/unanswered.py [ROOT]

This scan is a lower bound. What guarantees an answer at run time is the delivery record in
`engine/discord/delivery.py` and `engine/discord/replies.py::settle`, reached through
`engine/discord/announcer.py`: a press that showed nothing gets one private note that claims no
outcome. The scan finds the paths where that generic note would stand in for words the code could
have given, so they can be fixed where they are:

- a path that returns, or falls off the end, before anything answered the press;
- an exception handler, catching more than Discord's refusals, that swallows the error which
  stopped the answer, when nothing later on that path answers (reported at the handler, also
  inside a helper); a handler catching only Discord's refusals is left to the net, since the
  refusal is in the record;
- a path that answers with a defer alone, unless `tools/unanswered_allowed.txt` names the method
  with a reason (a menu that only remembers a choice and marks itself `selection_only`);
- an `interaction_check` that can refuse without answering, unless both shared bases wrap checks;
- a view, form, layout view or dynamic item class that does not use the shared bases, under any
  import spelling, including classes written inside functions.

A command with defer_private=True starts with only an acknowledgement. The scan also follows callbacks: `@ui.button`/`@ui.select` methods (also under an alias), `on_submit`,
`on_error`, `interaction_check`, a `callback` method on an item subclass, and every
`x.callback = ...` (methods, local and imported functions, `partial`, a forwarding `lambda`, the
function a local factory returns, and arguments a factory assigns to `.callback`, by position or
keyword). It follows awaited calls that receive the interaction into the scanned folders. A response
counts only when it is awaited and not on one side of `and`/`or`/`if-else`. A helper keeps every
ending it has; `if not await guard(it): return` and `x = await guard(it)` then `if x is None:
return` are read as a guard that answered when it refused. What it cannot see is counted and
printed: awaited calls with the interaction it cannot resolve (a stored callable, a method of
another object), and callback assignments it cannot resolve. Each such call counts as a possible
answer. A fetch inside a helper that receives no interaction is invisible here.
For example, slash commands and modal openers can resolve a channel that way.
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

if __package__:
    from .packages import APPS
else:
    from packages import APPS

FOLDERS = (*APPS, "engine/discord")
ALLOWED = Path(__file__).with_name("unanswered_allowed.txt")
NO, MAYBE, DEFERRED, NET, SHOWN = 0, 1, 2, 3, 4
# A first answer to an interaction. defer() answers without showing anything.
RESPONSES = {"send_message", "edit_message", "send_modal", "pong", "launch_activity"}
# Visible output through an interaction that has already answered.
LATER = {"send", "edit_original_response", "edit_message"}
# Helpers that answer on every path, or else leave Discord's refusal in the delivery record.
SHARED = {"replies.private", "replies.reply_error", "replies.edit_private", "announcer.post", "replies.refuse",
          "replies.settle", "replies.committed", "replies.delivery_problem", "delivery.shown", "replies.screen", "replies.in_place"}
DISCORD_ERRORS = {"HTTPException", "NotFound", "Forbidden", "DiscordServerError", "InteractionResponded"}
UI = "discord.ui."
BASES = {UI + n for n in ("View", "Modal", "LayoutView", "DynamicItem", "view.View", "view.LayoutView",
                          "modal.Modal", "dynamic.DynamicItem")}
ITEMS = {UI + n for n in ("Button", "Select", "UserSelect", "RoleSelect", "ChannelSelect", "MentionableSelect",
                          "Item", "DynamicItem", "button.Button", "select.Select", "item.Item")}


class State(tuple):
    """(level, swallowed): how far the press is answered, and the handler that left it unanswered."""

    def __new__(cls, level, swallowed=None):
        return super().__new__(cls, (level, swallowed))

    level = property(lambda self: self[0])
    swallowed = property(lambda self: self[1])

    def to(self, level):
        return self if level <= self.level else State(level)

    def maybe(self):
        """A call that may have answered: after a defer it may have shown the result."""
        return State(NET) if self.level == DEFERRED else self.to(MAYBE)


class Module:
    def __init__(self, root, path):
        self.path = path.relative_to(root).as_posix()
        self.name = self.path[:-3].replace("/", ".")
        self.tree = ast.parse(path.read_text("utf-8-sig"), self.path)
        self.functions, self.classes, self.aliases = {}, {}, {}
        for node in self.tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.functions[node.name] = node
        # Every class, also one written inside a function or another class (by name, the last one wins).
        self.all_classes = []
        # Callback discovery, alias resolution and the plain-view check inspect
        # the same functions. Keep their nodes in ast.walk order, including
        # nested functions, for just this scan.
        self.bodies = {}
        package = self.name.rsplit(".", 1)[0]
        for node in ast.walk(self.tree):
            if isinstance(node, ast.ClassDef):
                self.all_classes.append(node)
                self.classes.setdefault(node.name, node)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.bodies[node] = tuple(ast.walk(node))
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    parts = package.split(".")
                    parts = parts[:len(parts) - node.level + 1]
                    base = ".".join(parts + ([node.module] if node.module else []))
                for item in node.names:
                    self.aliases[item.asname or item.name] = (base, item.name)
            elif isinstance(node, ast.Import):
                for item in node.names:
                    if item.asname:
                        self.aliases[item.asname] = (item.name, None)
                    else:
                        self.aliases[item.name.split(".")[0]] = (item.name.split(".")[0], None)

    def qualified(self, node):
        """The dotted name an expression refers to, through this module's imports."""
        parts = []
        while isinstance(node, ast.Attribute):
            parts.append(node.attr)
            node = node.value
        if isinstance(node, ast.Subscript):
            return self.qualified(node.value)
        if not isinstance(node, ast.Name):
            return ""
        source = self.aliases.get(node.id)
        head = (source[0] if source[1] is None else source[0] + "." + source[1]) if source else node.id
        return ".".join([head, *reversed(parts)])


def short(node):
    """The dotted text of a call target: replies.private, self.answering, interaction.response.defer."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


def awaited_calls(node):
    """Calls a statement or expression evaluates, innermost first: (call, awaited, conditional). A call on one
    side of and/or/if-else may not run."""
    found = []

    def visit(n, awaited, conditional):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            return
        for child in ast.iter_child_nodes(n):
            branch = conditional or (isinstance(n, ast.BoolOp) and child is not n.values[0]) or (
                isinstance(n, ast.IfExp) and child is not n.test)
            visit(child, isinstance(n, ast.Await) and child is n.value, branch)
        if isinstance(n, ast.Call):
            found.append((n, awaited, conditional))

    visit(node, False, False)
    return found


class Scan:
    def __init__(self, root):
        self.root = Path(root)
        self.modules = {}
        for folder in FOLDERS:
            for path in sorted((self.root / folder).rglob("*.py")):
                m = Module(self.root, path)
                self.modules[m.name] = m
        self.findings = set()
        self.summaries = {}
        self.callbacks = {}
        self.checks = []        # interaction_check returns that may refuse without answering
        self.unseen_calls = 0   # awaited calls with the interaction that could not be resolved
        self.unseen_callbacks = 0
        self.allowed = allowances()
        self.used = set()

    # --- resolution -------------------------------------------------------------------------------
    def find_class(self, module, name):
        if name in module.classes:
            return module, module.classes[name]
        source = module.aliases.get(name)
        if source and source[1]:
            other = self.modules.get(source[0])
            if other and source[1] in other.classes:
                return other, other.classes[source[1]]
        return None

    def method(self, module, cls, name, seen=()):
        for item in cls.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == name:
                return module, item, cls
        for base in cls.bases:
            base_name = base.id if isinstance(base, ast.Name) else getattr(base, "attr", None)
            found = self.find_class(module, base_name) if base_name else None
            if found and found[1] not in seen:
                hit = self.method(*found, name, (*seen, cls))
                if hit:
                    return hit
        return None

    def function(self, module, cls, expr, scope=None):
        """Resolve a called or assigned expression to (module, def, class), or None."""
        if isinstance(expr, ast.Call) and short(expr.func).split(".")[-1] == "partial" and expr.args:
            return self.function(module, cls, expr.args[0], scope)
        if isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name):
            if expr.value.id == "self" and cls is not None:
                return self.method(module, cls, expr.attr)
            source = module.aliases.get(expr.value.id)
            if source:
                dotted = source[0] if source[1] is None else source[0] + "." + source[1]
                other = self.modules.get(dotted)
                if other and expr.attr in other.functions:
                    return other, other.functions[expr.attr], None
            found = self.find_class(module, expr.value.id)
            if found:
                return self.method(*found, expr.attr)
        if isinstance(expr, ast.Name):
            if scope is not None:
                for node in module.bodies[scope]:
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == expr.id \
                            and node is not scope:
                        return module, node, cls
            if expr.id in module.functions:
                return module, module.functions[expr.id], None
            source = module.aliases.get(expr.id)
            if source and source[1]:
                other = self.modules.get(source[0])
                if other and source[1] in other.functions:
                    return other, other.functions[source[1]], None
        return None

    # --- paths ------------------------------------------------------------------------------------
    def summary(self, module, func, cls, param, entry):
        """Every ending level of a helper entered at `entry`. Swallowed errors inside it are reported where they are."""
        key = (module.name, func.lineno, param, entry)
        if key in self.summaries:
            return self.summaries[key]
        if not isinstance(func, ast.AsyncFunctionDef):
            self.summaries[key] = frozenset({entry})
            return self.summaries[key]
        self.summaries[key] = frozenset({max(entry, MAYBE)})  # a recursive call answers as itself
        walker = Paths(self, module, func, cls, param, callback=False)
        ends = frozenset(NET if s.swallowed else s.level for s in walker.result(entry)) or frozenset({MAYBE})
        allowance = f"{module.path}::{walker.owner}::ends"
        if NO in ends and allowance in self.allowed:
            # Its silent ending is reached only on data the code never produces (reason in the allowlist).
            self.used.add(allowance)
            ends = frozenset(NET if level == NO else level for level in ends)
        self.summaries[key] = ends
        return ends

    def callback(self, module, func, cls, param, how):
        key = (module.name, func.lineno)
        if key in self.callbacks or not isinstance(func, ast.AsyncFunctionDef):
            return
        self.callbacks[key] = how
        start = DEFERRED if how == "reserved" else NO
        Paths(self, module, func, cls, param, callback=True).result(start)

    def report(self, module, func, line, what, owner=None):
        self.findings.add((module.path, line, owner or func.name, what))


def is_guard(levels, before):
    """A helper that answers on some endings and not on others: a guard, read from its caller's test."""
    return len(levels) > 1 and min(levels) <= before < max(levels)


class Paths:
    """Follow every path of one function. A set of States stands for the paths reaching a point."""

    def __init__(self, scan, module, func, cls, param, callback):
        self.scan, self.module, self.func, self.cls, self.callback = scan, module, func, cls, callback
        names = [a.arg for a in func.args.posonlyargs + func.args.args]
        if names and names[0] == "self":
            names = names[1:]
        self.it = names[param] if param < len(names) else None
        self.ends = []
        self.guards = {}   # a name bound to a guard's result -> the states before the guard
        # send = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
        body = module.bodies[func]
        self.senders = {t.id for n in body if isinstance(n, ast.Assign)
                        for t in n.targets if isinstance(t, ast.Name) and self.sender(n.value)}
        self.aliases = {t.id for n in body if isinstance(n, ast.Assign)
                        for t in n.targets if isinstance(t, ast.Name)
                        and any(self.response(v) in RESPONSES for v in ast.walk(n.value))}
        # async def publish(part, **kw): ... interaction.response.send_message(...): a local sender
        self.aliases |= {n.name for n in body if isinstance(n, ast.AsyncFunctionDef) and n is not func
                         and any(self.response(v) in RESPONSES for v in ast.walk(n))}
        self.owner = f"{cls.name}.{func.name}" if cls is not None and func in cls.body else func.name
        # posts = Posts(interaction, ...), send = partial(send_public, interaction): objects that carry the press.
        self.carriers = {t.id for n in body if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call)
                         and any(isinstance(a, ast.Name) and a.id == self.it
                                 for a in [*n.value.args, *(k.value for k in n.value.keywords)])
                         for t in n.targets if isinstance(t, ast.Name)} - self.aliases - self.senders

    def result(self, entry):
        if self.it is None:
            return [State(MAYBE)]
        ends = self.block(self.func.body, {State(entry)})
        self.finish(ends, self.func.body[-1].end_lineno, "falls off the end")
        return self.ends

    def finish(self, states, line, how):
        for state in states:
            self.ends.append(state)
            if state.level == NO and state.swallowed:
                module, func, at, owner = state.swallowed
                self.scan.report(module, func, at, "swallows the error without answering", owner)
            elif self.callback and state.level == NO:
                self.scan.report(self.module, self.func, line, f"{how} without answering", self.owner)
            elif self.callback and state.level == DEFERRED:
                self.scan.report(self.module, self.func, line, f"{how} after only a defer", self.owner)

    def mentions(self, call):
        args = [*call.args, *(k.value for k in call.keywords)]
        return any(isinstance(a, ast.Name) and a.id == self.it for a in args)

    def carried(self, call):
        """A method of an object built with the interaction, or a call handed such an object."""
        args = [*call.args, *(k.value for k in call.keywords)]
        base = call.func.value if isinstance(call.func, ast.Attribute) else None
        return any(isinstance(a, ast.Name) and a.id in self.carriers for a in args) or (
            isinstance(base, ast.Name) and base.id in self.carriers) or (
            isinstance(base, ast.Call) and self.mentions(base))

    def sender(self, node):
        return isinstance(node, ast.Call) and short(node.func) == "replies.sender" and self.mentions(node)

    def uses_sender(self, call):
        """Selecting a sender does nothing until it or a known send helper is awaited."""
        target = call.func
        if short(target) == "replies.send_parts" and call.args:
            target = call.args[0]
        return self.sender(target) or isinstance(target, ast.Name) and target.id in self.senders

    def response(self, node):
        """interaction.response.<name>, as a value or a call: the name, else None."""
        if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Attribute)
                and node.value.attr == "response" and isinstance(node.value.value, ast.Name)
                and node.value.value.id == self.it):
            return node.attr
        return None

    def done_test(self, test):
        """True for `interaction.response.is_done()`, False for its negation, else None."""
        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            inner = self.done_test(test.operand)
            return None if inner is None else not inner
        if isinstance(test, ast.Call) and self.response(test.func) == "is_done":
            return True
        return None

    def step(self, node, states):
        out = set()
        for state in states:
            out |= self.advance(node, state)
        return out

    def awaits_carrier(self, node):
        return any(isinstance(n, ast.Await) and isinstance(n.value, ast.Name) and n.value.id in self.carriers
                   for n in ast.walk(node))

    def callee(self, call):
        """(module, def, class, index) of an awaited helper that receives the interaction, else None."""
        index = next((i for i, a in enumerate(call.args) if isinstance(a, ast.Name) and a.id == self.it), None)
        target = self.scan.function(self.module, self.cls, call.func, self.func)
        if target is None or index is None:
            return None
        if isinstance(call.func, ast.Call):  # partial(f, a)(interaction)
            index += len(call.func.args) - 1
        return (*target, index)

    def advance(self, node, state, guard=None):
        """The states after evaluating `node`. `guard` collects the levels of a guard helper found in it."""
        if self.awaits_carrier(node):
            self.scan.unseen_calls += 1
            state = state.maybe()
        states = {state}
        for call, awaited, conditional in awaited_calls(node):
            if conditional:
                if guard is not None and awaited and self.mentions(call):
                    found = self.callee(call)
                    if found is not None and is_guard(self.scan.summary(*found, state.level), state.level):
                        guard.append(found)
                continue
            func = call.func
            name = short(func)
            answer = self.response(func)
            nxt = set()
            for s in states:
                if (awaited and s.level == NO and
                        (name.endswith((".fetch_channel", ".fetch_message", ".original_response",
                                        ".edit_original_response", ".followup.send", ".message.edit",
                                        ".message.delete", ".channel.send"))
                         or name in ("message.edit", "message.delete", "channel.send"))):
                    self.scan.report(self.module, self.func, call.lineno, f"awaits {name} before answering", self.owner)
                if awaited and (answer == "defer" or name == "replies.defer_private" and self.mentions(call)):
                    nxt.add(s.to(DEFERRED))
                elif awaited and (answer in RESPONSES or self.uses_sender(call)
                                  or any(self.response(a) in RESPONSES for a in call.args)
                                  or any(isinstance(a, ast.Name) and a.id in self.aliases for a in call.args)
                                  or (isinstance(func, ast.Name) and func.id in self.aliases)):
                    nxt.add(s.to(SHOWN))
                elif answer is not None or not awaited:
                    nxt.add(s)
                elif isinstance(func, ast.Attribute) and func.attr in LATER and s.level >= MAYBE \
                        and name.startswith(self.it + "."):
                    nxt.add(s.to(SHOWN))
                elif not self.mentions(call):
                    if self.carried(call):
                        self.scan.unseen_calls += 1
                        nxt.add(s.maybe())
                    else:
                        nxt.add(s)
                elif ".".join(name.split(".")[-2:]) in SHARED:
                    nxt.add(s.to(SHOWN))
                else:
                    found = self.callee(call)
                    if found is None:
                        self.scan.unseen_calls += 1
                        nxt.add(s.maybe())
                        continue
                    levels = self.scan.summary(*found, s.level)
                    if guard is not None and is_guard(levels, s.level):
                        guard.append(levels)
                    nxt |= {s.to(level) for level in levels}
            states = nxt
        return states

    def block(self, body, states):
        for stmt in body:
            if not states:
                return states
            states = self.statement(stmt, states)
        return states

    def bare_return(self, stmt):
        return len(stmt.body) == 1 and isinstance(stmt.body[0], ast.Return) and not stmt.orelse

    def statement(self, stmt, states):
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return states
        if isinstance(stmt, ast.Return):
            states = self.step(stmt, states)
            if self.func.name == "interaction_check" and self.callback:
                # True lets the press through to the callback, which answers it.
                allows = isinstance(stmt.value, ast.Constant) and stmt.value.value is True
                if not allows and any(s.level == NO for s in states):
                    self.scan.checks.append((self.module, self.func, stmt.lineno))
                self.ends.extend({State(SHOWN)} if allows else states)
                return set()
            self.finish(states, stmt.lineno, "returns")
            return set()
        if isinstance(stmt, ast.Raise):
            return set()  # on_error answers; the shared bases default it to replies.reply_error
        if isinstance(stmt, (ast.Assign, ast.AnnAssign)) and isinstance(stmt.value, ast.Await):
            out, guarded = set(), False
            for before in states:
                guard = []
                out |= self.advance(stmt, before, guard)
                guarded = guarded or bool(guard)
            targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    if guarded:
                        self.guards[target.id] = states
                    else:
                        self.guards.pop(target.id, None)
            return out
        if isinstance(stmt, ast.If):
            out = set()
            names = {n.id for n in ast.walk(stmt.test) if isinstance(n, ast.Name)}
            for before in states:
                guard = []
                after = self.advance(stmt.test, before, guard)
                done = self.done_test(stmt.test)
                yes = {a.to(MAYBE) for a in after} if done is True else after
                no = {a.to(MAYBE) for a in after} if done is False else after
                held = next((self.guards[n] for n in names if n in self.guards), None)
                if self.bare_return(stmt) and (guard or held is not None):
                    # The guard answered when it refused; when it let the press through, it said nothing.
                    yes, no = {State(SHOWN)}, ({before} if guard else set(held))
                out |= self.block(stmt.body, yes)
                out |= self.block(stmt.orelse, no) if stmt.orelse else no
            return out
        if isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
            states = self.step(stmt.test if isinstance(stmt, ast.While) else stmt.iter, states)
            looped = self.block(stmt.body, states)  # once through; a loop that answers once answers
            return states | looped | (self.block(stmt.orelse, states) if stmt.orelse else set())
        if isinstance(stmt, (ast.With, ast.AsyncWith)):
            previous = self.aliases
            for item in stmt.items:
                call, target = item.context_expr, item.optional_vars
                states = self.step(call, states)
                # Entering card_edit may only defer. Awaiting its editor answers this press.
                if (isinstance(stmt, ast.AsyncWith) and isinstance(target, ast.Name)
                        and isinstance(call, ast.Call) and self.module.qualified(call.func) == "engine.discord.delivery.card_edit"
                        and call.args and isinstance(call.args[0], ast.Name) and call.args[0].id == self.it):
                    self.aliases = self.aliases | {target.id}
            out = self.block(stmt.body, states)
            self.aliases = previous
            return out
        if isinstance(stmt, ast.Try) or type(stmt).__name__ == "TryStar":
            out = set()
            for state in states:
                out |= self.attempt(stmt, state)
            return out
        if isinstance(stmt, ast.Match):
            states = self.step(stmt.subject, states)
            out = set(states)
            for case in stmt.cases:
                out |= self.block(case.body, states)
            return out
        return self.step(stmt, states)

    def attempt(self, stmt, state):
        body = self.block(stmt.body, {state})
        if stmt.orelse:
            body = self.block(stmt.orelse, body)
        outs = set(body)
        risky = self.attempts(stmt.body)
        # Only shared senders and Discord's own sends inside: a failure is a refused delivery (in the record, or
        # logged by the helper), and settle answers a press that showed nothing.
        delivery_only = risky and self.only_sends(stmt.body)
        for handler in stmt.handlers:
            caught = handler.type
            names = {short(n).split(".")[-1] for n in (caught.elts if isinstance(caught, ast.Tuple) else [caught])} \
                if caught is not None else {"BaseException"}
            # The attempt may have failed before it showed anything: the handler starts from before it.
            ends = self.block(handler.body, {state})
            if not risky or self.reraises(handler.body):
                outs |= ends
                continue
            for end in ends:
                if end.level in (NO, DEFERRED) and (names <= DISCORD_ERRORS or delivery_only):
                    outs.add(State(NET))   # Discord's refusal is in the delivery record; settle answers it
                elif end.level == NO:
                    # Unanswered only if nothing later on this path answers: see finish().
                    outs.add(State(NO, (self.module, self.func, handler.lineno, self.owner)))
                else:
                    outs.add(end)
        if stmt.finalbody:
            self.block(stmt.finalbody, outs or {state})
        return outs

    def attempts(self, body):
        """Whether a block awaits something that answers, edits or passes the interaction on: an error there can
        stop the answer."""
        for s in body:
            for call, awaited, _ in awaited_calls(s):
                name = short(call.func)
                if self.response(call.func) in (*RESPONSES, "defer") and awaited:
                    return True
                if not awaited:
                    continue
                if (isinstance(call.func, ast.Name) and call.func.id in self.aliases) or self.mentions(call) or (
                        name.startswith(self.it + ".") and name.split(".")[-1] in LATER):
                    return True
        return False

    def only_sends(self, body):
        for s in body:
            for call, awaited, _ in awaited_calls(s):
                if not awaited:
                    continue
                name = short(call.func)
                if self.response(call.func) in RESPONSES or ".".join(name.split(".")[-2:]) in SHARED or (
                        isinstance(call.func, ast.Name) and call.func.id in self.aliases) or (
                        name.startswith(self.it + ".") and name.split(".")[-1] in LATER):
                    continue
                if self.mentions(call) or self.response(call.func) == "defer":
                    return False
        return True

    def reraises(self, body):
        return any(isinstance(n, ast.Raise) for s in body for n in ast.walk(s))


def resolves_to(module, node, names):
    return module.qualified(node) in names or (
        module.qualified(node).startswith("ui.") and UI + module.qualified(node)[3:] in names)


def decorated_kind(module, decorator):
    target = decorator.func if isinstance(decorator, ast.Call) else decorator
    full = module.qualified(target)
    last = full.rsplit(".", 1)[-1]
    if last in ("button", "select") and (full.startswith((UI, "ui.")) or full == last):
        return last
    return None


def enclosing_class(module, func):
    for cls in module.all_classes:
        if func in cls.body:
            return cls
    return None


def walk_callbacks(scan):
    slots = {}  # function name -> (parameter index, parameter name) forwarded to .callback
    for module in scan.modules.values():
        for node, body in module.bodies.items():
            params = [a.arg for a in node.args.posonlyargs + node.args.args]
            offset = 1 if params and params[0] == "self" else 0
            params += [a.arg for a in node.args.kwonlyargs]
            for sub in body:
                if isinstance(sub, ast.Assign) and any(isinstance(t, ast.Attribute) and t.attr == "callback"
                                                      for t in sub.targets):
                    if isinstance(sub.value, ast.Name) and sub.value.id in params:
                        slots[node.name] = (params.index(sub.value.id) - offset, sub.value.id)
    for module in scan.modules.values():
        for cls in module.all_classes:
            item = any(resolves_to(module, b, ITEMS) for b in cls.bases)
            for top in cls.body:
                if not isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                if any(decorated_kind(module, d) for d in top.decorator_list):
                    scan.callback(module, top, cls, 0, "decorated")
                if top.name in ("on_submit", "on_error", "interaction_check") or (item and top.name == "callback"):
                    scan.callback(module, top, cls, 0, top.name)
        for top, body in module.bodies.items():
            cls = enclosing_class(module, top)
            if any(isinstance(d, ast.Call) and short(d.func).endswith(".command")
                   and any(k.arg == "defer_private" and isinstance(k.value, ast.Constant) and k.value.value is True
                           for k in d.keywords) for d in top.decorator_list):
                scan.callback(module, top, cls, 0, "reserved")
            for sub in body:
                if isinstance(sub, ast.Assign) and any(isinstance(t, ast.Attribute) and t.attr == "callback"
                                                      for t in sub.targets):
                    assign(scan, module, cls, top, sub.value)
                if isinstance(sub, ast.Call):
                    name = short(sub.func).split(".")[-1]
                    if name in slots:
                        index, keyword = slots[name]
                        given = [k.value for k in sub.keywords if k.arg == keyword]
                        if given:
                            assign(scan, module, cls, top, given[0])
                        elif 0 <= index < len(sub.args):
                            assign(scan, module, cls, top, sub.args[index])


def returned_callback(scan, module, cls, factory):
    """The nested function a factory returns (`def _pick(self, e): async def cb(it): ...; return cb`)."""
    nested = {n.name: n for n in ast.walk(factory) if isinstance(n, ast.AsyncFunctionDef) and n is not factory}
    for node in ast.walk(factory):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Name) and node.value.id in nested:
            return nested[node.value.id]
    return None


def assign(scan, module, cls, scope, value):
    if isinstance(value, ast.Name):
        bindings = [n.value for n in module.bodies[scope] if isinstance(n, ast.Assign)
                    and any(isinstance(t, ast.Name) and t.id == value.id for t in n.targets)]
        if len(bindings) == 1 and isinstance(bindings[0], ast.Call) and short(bindings[0].func) == "partial":
            value = bindings[0]
    if isinstance(value, ast.Lambda):
        body = value.body
        if isinstance(body, ast.Call) and value.args.args:
            target = scan.function(module, cls, body.func, scope)
            param = value.args.args[0].arg
            index = next((i for i, a in enumerate(body.args) if isinstance(a, ast.Name) and a.id == param), None)
            if target and index is not None:
                callee_module, callee, callee_cls = target
                scan.callback(callee_module, callee, callee_cls, index, "lambda")
                return
        scan.unseen_callbacks += 1
        return
    partial = isinstance(value, ast.Call) and short(value.func).split(".")[-1] == "partial"
    if isinstance(value, ast.Call) and not partial:
        target = scan.function(module, cls, value.func, scope)
        made = returned_callback(scan, *target[:1], target[2], target[1]) if target else None
        if made is None:
            scan.unseen_callbacks += 1
            return
        scan.callback(target[0], made, target[2], 0, "factory")
        return
    target = scan.function(module, cls, value, scope)
    if target is None:
        scan.unseen_callbacks += 1
        return
    callee_module, callee, callee_cls = target
    bound = len(value.args) - 1 if partial else 0   # partial(f, a, b): the interaction follows them
    scan.callback(callee_module, callee, callee_cls, bound, "assigned")


def wraps_checks(scan):
    """Both shared bases hand every subclass's check to announcer._wrap_check."""
    module = scan.modules.get("engine.discord.announcer")
    if module is None or "_answers_refusal" not in module.functions or "_wrap_check" not in module.functions:
        return False
    for name in ("View", "Modal"):
        cls = module.classes.get(name)
        hook = next((f for f in cls.body if isinstance(f, ast.FunctionDef) and f.name == "__init_subclass__"), None) \
            if cls else None
        if hook is None or not any(isinstance(n, ast.Call) and short(n.func) == "_wrap_check" for n in ast.walk(hook)):
            return False
    return True


def allowances():
    out = {}
    for line in ALLOWED.read_text("utf8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            where, _, reason = line.partition(" ")
            if not reason.strip():
                raise ValueError(f"{ALLOWED.name}: {where} needs a reason")
            out[where] = reason.strip()
    return out


def check(root):
    scan = Scan(root)
    walk_callbacks(scan)
    problems = []
    for module in scan.modules.values():
        if module.name == "engine.discord.announcer":
            continue
        for cls in module.all_classes:
            if any(resolves_to(module, b, BASES) for b in cls.bases):
                problems.append(f"{module.path}:{cls.lineno} {cls.name} bypasses announcer.View/Modal")
    for module in scan.modules.values():
        if module.name == "engine.discord.announcer":
            continue
        for func, body in module.bodies.items():
            for call in (n for n in body if isinstance(n, ast.Call)):
                target = module.qualified(call.func)
                if target.endswith(".from_message"):
                    target = target[:-len(".from_message")]
                if not (resolves_to(module, call.func, BASES) or target in BASES):
                    continue
                # A library view built directly: its presses skip announcer.run and the net.
                key = f"{module.path}::{func.name}::plain"
                if key in scan.allowed:
                    scan.used.add(key)
                else:
                    problems.append(f"{module.path}:{call.lineno} {func.name} builds a plain library view")
    if scan.checks and not wraps_checks(scan):
        for module, func, line in scan.checks:
            problems.append(f"{module.path}:{line} {func.name} may refuse without answering")
    allowed, used = scan.allowed, scan.used
    for path, line, owner, what in sorted(scan.findings):
        key = f"{path}::{owner}::defer"
        if what.endswith("after only a defer") and key in allowed:
            used.add(key)
            continue
        problems.append(f"{path}:{line} {owner} {what}")
    for key in sorted(allowed.keys() - used):
        problems.append(f"{ALLOWED.name}: unused allowance {key}")
    return problems, scan


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    problems, scan = check(root)
    for line in problems:
        print(line)
    print(f"{len(scan.callbacks)} callbacks followed; not resolved, so counted as a possible answer: "
          f"{scan.unseen_calls} awaited calls with the interaction, {scan.unseen_callbacks} callback assignments; "
          f"{len(problems)} problems")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
