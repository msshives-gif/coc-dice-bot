"""The game adapters. Every tool that loads a game takes --game NAME; tools/packages.py names the modules.

An adapter module supplies

* ID_START: the first synthetic Discord interaction or message ID in a block of 30,000
  five- or six-digit values. Each scenario gets a fresh bounded iterator for its adapter.
* NAME, LABEL, CASE_PREFIX: its name, a title, and the prefix of its case modules under cases/ ("" takes every
  module no other game claims).
* open_tree(root, install): load the game's offline harness, hand it to install(harness) before running it (the
  fixed clock reads it from its first line), and return it. The driver reads from the harness: its Game class
  (constructed as Game(bot, db, fixtures, standard, zh, write), with act, record, press, restart, uid, ids, lang, ch,
  n, live, posts, line, messages), Message, Response, Followup, prepared_db(seed, in_memory=True), seed,
  offline_bot(uri), connect, epoch, instant, encode, roots, sqlite3, i18n, neutral, preferences, announcer,
  game_dice, SeqRandom, Missing, Attachment, play (GUILD, choice, it), dead_buttons (with _TASKS), timed_db and
  formatter, restart_case.
  For mixed playback the install callback injects host and key before module execution.
  Share its clock and client, seed the configured file, expose strftime and formatter for the
  connection watch, and route room and partial-message lookups through the current scenario.
  Expose any client_registries to clear when the shared client is replaced. Journal harnesses
  also expose check_tables and number_ranges. Registration is the client's
  detached command set. A restart requests a new installation client at the round barrier.
* registration(): the command tree, built offline. header(r): the game's own header fields (a field that differs
  stops playback before the first case).
* cases(r, exclusions): (name, description, script, args, standard, zh) tuples. spec(name, standard, zh): a
  scenario's start (scenario, fixture, language, standard, sheets, recovery, added).
* classes(r): the two harness classes the driver builds on, (plain, with sheets); one class may serve both.
* facts: a module with readonly(uri, r), schema(db) and Reader(db, r, g, layout). The schema classifies every
  table and column. The reader keeps rows, output, computed, history and ids (with numbers and raw), which the
  driver copies to start each scenario from its fixture's seed. The shared journal's tables are journal_facts.py's.
* check_reference(row, counts): retired data in a reference row, or nothing.
* inventory(root, tree, r): an inventory.Inventory subclass's build, with the game's folders, writers and kinds.
* Mixin (case helpers; it may override the driver's hooks typed(i, mode), furnish(channel), compound(…) and
  person(item, msg), who a shown control is for), Setup(g, db), prepare(g, setup), randomness(r) (a context
  manager), HANDLES (command options that carry stored numbers, by handle group), absent(g, group, number),
  suggestion(ids, option, choice), links(raw) (with resolve(facts)).
* Balances(seed, report=None): check(row), count, state, receipts. shift(seed, uniform_width, cross_digits=False)
  for renumber.py.
* UI and PACKAGES: whose controls are sites and whose exceptions refusals. ACTIONS (each control shown and attempted is
  named by driver.action_of) and FOUR_WAYS (coverage enforces the attempt accounting). QUESTIONS: every kind of
  question the game asks (driver.question's identity); with FOUR_WAYS, coverage fails on a kind declared and not
  attempted every way, or shown and not declared.
* actor(r, label), restart(g) (async) and tolerate(r, name, g, exc, emit) for playback.
* LEGACY (optional): ID shapes an older version drew, by name: each takes the candidate's control ID and returns it
  in that shape, so a case can press a control as a post made before an update carries it (driver.Actions.dead).
"""
import argparse
import importlib
from pathlib import Path

if __package__ == "tools.proof":
    from ..packages import DEFAULT, GAMES
else:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from packages import DEFAULT, GAMES

NAMES = tuple(sorted(GAMES))
LEGACY = "coc"       # a tape with no game field predates the field: it is the first game's


def _adapter(name):
    if name not in NAMES:
        raise ValueError(f"unknown game {name}")
    module = GAMES[name].adapter
    if not Path(__file__).with_name(f"{module}.py").is_file():
        raise ValueError(f"Write tools/proof/{module}.py for {name}. "
                         "The adapter contract is in the tools/proof/games.py module docstring.")
    return importlib.import_module(f".{module}", __package__) if __package__ else importlib.import_module(module)


WIDTH = 30000


def load(name):
    adapter = _adapter(name)
    starts = [_adapter(k).ID_START for k in NAMES]
    # The driver uses 999999 as an unrelated message in a bulk deletion.
    if any(type(n) is not int or n < 10**4 or n + WIDTH > 999999 for n in starts):
        raise ValueError("Proof adapters need Discord IDs between 10000 and 999998")
    starts.sort()
    if any(b - a < WIDTH for a, b in zip(starts, starts[1:])):
        raise ValueError("Proof adapters need disjoint Discord ID ranges")
    return adapter


def ids(adapter):
    start = adapter.ID_START
    return iter(range(start, start + WIDTH))


def option(parser):
    parser.add_argument("--game", choices=NAMES, default=DEFAULT, help=f"which game's adapter to use (default {DEFAULT})")


def chosen(argv):
    """The --game value from a command line, before the tool's own parser runs."""
    parser = argparse.ArgumentParser(add_help=False)
    option(parser)
    return parser.parse_known_args(argv)[0].game


def claimed(prefix):
    """Case module stems that belong to a game with this prefix, and to no game with a longer one."""
    others = [load(n).CASE_PREFIX for n in NAMES]
    return lambda stem: stem.startswith(prefix) and not any(
        p != prefix and len(p) > len(prefix) and stem.startswith(p) for p in others)
