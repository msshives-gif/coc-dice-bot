"""Print the index of text-key families as a Markdown table.

Run ``python tools/text_key_index.py [checkout]``. The output
is pasted into ``docs/code/text-keys.md``; it is sorted, so two runs on the
same code print the same table.

Rules:

* A key's family is the part before its first underscore (``fx18y_phobias_48``
  is in ``fx18y``).
* A family keeps its own row if it has at least ``MIN_KEYS`` keys, or if its
  name is a work label rather than a word (it contains a digit or starts
  with ``fx``), because those are the names a reader cannot guess. Every
  other family is merged into one ``other`` row that lists them.
* "Used in" lists the modules under ``apps/``, ``cocbot/`` and ``engine/`` (not the
  catalogue itself) that hold a string literal which is a key of the family,
  or the start of one up to an underscore (``"lvl_"`` in ``f"lvl_{name}"``).
  Keys built entirely from run-time values are not found this way.
* "What it is" comes from ``WHAT`` below; a family missing there prints
  ``(not described)``, which is the cue to add a line.
"""

from __future__ import annotations

import ast
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = (Path(sys.argv[1]).resolve() if __name__ == "__main__" and len(sys.argv) == 2
        else Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(ROOT))

if (ROOT / "engine/text/i18n.py").is_file():
    import cocbot  # Offer this checkout's game before loading its texts.
    from engine.text.i18n import CATALOG
else:
    from cocbot.i18n import CATALOG  # earlier checkouts

MIN_KEYS = 5
SHOWN_MODULES = 3
LABEL = re.compile(r"\d|^fx")

# Read from a few keys of each family and the modules that use them. Work labels
# (b16i, fx18y, tr3, ...) name the piece of work that added the keys, not a topic.
WHAT: dict[str, str] = {
    "ag": "age table at creation: rolls, adjustments, its form",
    "alloc": "creation: the skill-point allocation screen",
    "am": "Pulp Amnesia: talents suspended, their return",
    "editor": "investigator editor buttons, archiving and restoring",
    "arr": "creation: rearranging rolled characteristics",
    "section": "investigator sections, gear list and talent choices",
    "b1": "sheet editor: backstory boxes (`b1_box_*`), gear, buttons",
    "b14d": "weapons list: price lines by era and book",
    "b14l": "Luck on CON and recovery rolls; undoing a psychic cost's failed CON",
    "b14m": "marks carried between campaigns (Dying, insanity...) on join and sheet",
    "b14s": "permanent insanity holding Sanity gains; bout questions left unanswered",
    "b15a": "ammunition: empty weapons, reloading, magazine size",
    "b15c": "Pulp quick-fire skill values at creation",
    "b15j": "pushed and augmented rolls; halving by a bout",
    "b15l": "Luck in combat: on volleys, jams, fumbles of a set of shots",
    "b15r": "Keeper's party prompts: group rolls and losses for several investigators",
    "b15t": "Tough Guy talent: paying Luck to take damage off a hit",
    "b15w": "picking the weapon at a combat roll",
    "b16b": "the reply to a button that died with a restart or timed out",
    "b16c1": "weapon and shots questions that went stale",
    "b16c2": "weapon range bands, chainsaw and automatic-fire notes",
    "b16d": "dual wielding and thrown attacks",
    "b16h": "psychic skills and the modern-game switch at creation",
    "b16i": "importing a filled-in sheet PDF: notes and warnings",
    "b16n": "Sanity awards and losses set by the Keeper; Mythos Hardened",
    "b16p1": "roll posts: verdict words, footers (`Roll #<id>`), creature losses",
    "b16p2": "sheet import notes about cut text and quick-fire values",
    "b16r": "combined rolls (one roll against two skills)",
    "b16s": "insane talents offered after Sanity loss; treating anyway",
    "b16t": "insane accuracy and insanely-hard-to-hit runs over several rolls",
    "b2": "creation: own skills, bases, specialization examples",
    "b3": "improvement ticks and development phase",
    "batch": "creation: errors when typing many skill points at once",
    "btn": "creation: generic buttons (search, next page, group)",
    "build": "sharing a draft in one channel, access warnings, last presser and expiry",
    "camp": "`/campaign` replies: created, info, joined",
    "cb": "combat: damage posts, hits, armour, ammo lines",
    "cf": "creation: the occupation choices form",
    "con1b": "absorbed hits and psychic-cost damage lines",
    "con1c": "stored questions refused because something changed since",
    "con1d": "sheet-change posts: field names (`con1d_<field>`), Pulp spends",
    "creation": "resuming a draft, finishing and Keeper notes",
    "cs": "lanes `cs_c` combat, `cs_k` Keeper, `cs_p` player, `cs_s` Sanity notes",
    "edit": "creation: the edit-one-skill menu",
    "ev": "Keeper History lines (`ev_<kind>`) and details",
    "formula": "creation: the occupation's skill-point formula",
    "fx": "lanes `fx_x` revert refusals, `fx_y` bout and day notes, `fx_z` age and talent",
    "fx12a": "rolls judged at once (no Luck or push after)",
    "fx12b": "opposed rolls with an assumed attacker; Mythos from packages",
    "fx12c": "opposed winner changes; falling unconscious mid-prompt",
    "fx13c": "Heavy Hitter talent and why it cannot act (`fx13c_off_*`)",
    "fx13k": "ended campaigns; Keeper sheet changes; self-help lines",
    "fx13p": "Keeper notes; own-language duplicates; low-pulp hit points",
    "fx13s": "a bout of madness already rolled for one horror",
    "fx13x": "buttons of ended or left campaigns; permanent insanity at 0",
    "fx13y": "shotgun barrels and Heavy Hitter refunds on a hit",
    "fx13z": "asking whether an earlier bout is over",
    "fx14l": "settled Luck; Telekinesis as armour; bout questions at rest",
    "fx14m": "carried marks that do not fit the campaign or the sheet",
    "fx15c": "quick-fire switch; Luck on augmented rolls",
    "fx15i": "sheet import: new skills, cut notes, current values",
    "fx15l": "Luck on opposed rolls and sets of shots",
    "fx15p": "group Luck rolls; weapon questions on a party prompt",
    "fx15t": "Tough Guy payments that changed or were reverted",
    "fx15w": "weapons that changed after the roll; old rolls",
    "fx15x": "sheet import: ticked skills, quick-fire heroes",
    "fx15y": "a post behind what happened to its set of shots",
    "fx16a": "Keeper acting on a roll; weapon already on the sheet",
    "fx16b": "combined rolls with psychic powers; ticks after Luck",
    "fx16c": "CON and INT rolls a Keeper rolled for a player",
    "fx16d": "quick-fire values held or given back",
    "fx16l": "INT roll for a large loss; healing not combined",
    "fx16n": "sheet import: MP above the maximum",
    "fx16t": "insane runs going on; dual wielding cancelled; throwing bands",
    "fx17a2": "psychic skill refusals (talent, power, modern game)",
    "fx17a3": "psychic points and occupation entries at creation",
    "fx17b": "weapon uses left; escape and empty-gun endings",
    "fx17b2": "modern weapons, weapon list buttons, hit and dodge words",
    "fx17b3": "reloading by steps",
    "fx17c": "rules or channel changed under an offer",
    "fx17c2": "medical push and fatal first aid",
    "fx17c3": "Mythos belief and magic-point shortfalls",
    "fx17d": "bonus and penalty dice lines; Luck offer text",
    "fx17d2": "insane talent failures: phobias, languages, damage",
    "fx17w": "Psychoanalysis by months",
    "fx17x": "failed talent injuries that block Luck",
    "fx17y": "belief at encounters and on import",
    "fx17z": "augmented runs: grades, malfunctions",
    "fx18a": "automatic fire: volleys, bullets, gaps",
    "fx18f1": "applying damage: dead targets, changed hits",
    "fx18f2": "Keeper halving insanity time; late Medicine",
    "fx18f3": "MP shortfall paid in HP; bouts at a change",
    "fx18f4": "MP costs still unpaid; bouts at a table roll",
    "fx18f5": "no ammunition count on the sheet",
    "fx18g": "unpaid MP cost; killing blow at 0 HP",
    "fx18k": "carried marks on the PDF and on import; point-blank",
    "fx18p": "Battered offers, refills, opposed CON costs",
    "fx18q": "belief conversion and Psychoanalysis after Luck",
    "fx18r": "Mythos Hardened halving a loss",
    "fx18s": "`/check` subject help; Psychic Power choice",
    "fx18t": "attacker and target words; burst-only weapons",
    "fx18u": "special weapons in the weapons list; one-skill group text",
    "fx18v": "psychic power notes (`fx18v_<skill>`); POW gain from Luck",
    "fx18w": "killing blow or ignore at 0 HP; looks bonus die; insane understanding",
    "fx18x": "NPC damage form",
    "fx18y": "phobia, mania and bout table entries, English and Chinese (`fx18y_<table>_<roll>`)",
    "fx18z": "temporary insanity end and Keeper talent changes",
    "fx2": "revert messages; newer or older pages",
    "fx3": "Mythos gains that no revert undoes; Sanity day lines",
    "fxc": "a form replaced by a newer one",
    "fxca": "MP costs and hits on someone already Dead",
    "fxcb": "Keeper rulings on an injury that changed",
    "fxcc": "Keeper Console forms that changed or expired",
    "fxcd": "the 'by' name on a delivered sheet change",
    "fxclp": "CON 0 death; Pulp-only rule switches",
    "fxcls": "Medicine once per game day",
    "group": "creation: occupation skill groups",
    "ha": "campaign rules for heroes at creation; creation warnings",
    "hb": "homebrew occupations",
    "hc": "choices a talent needs (which skill, which power)",
    "in": "creatures an investigator is used to; joining while in a campaign",
    "interest": "creation: personal interest points",
    "kit": "start-up checks for the test bot's settings",
    "kp": "Keeper Console: roster, buttons, roles (`kp_role_*`)",
    "ks": "Keeper's concealed checks (`ks_history` is stored)",
    "lk": "standard 7e Luck recovery",
    "list": "investigator list filters, numbers and creation status",
    "lp2": "sheet PDF: blank fields, starting Luck",
    "luck": "spending Luck on a roll",
    "lvl": "success level names (`lvl_<SuccessLevel name>`)",
    "nav": "creation: navigation tabs",
    "nb": "Pulp next steps after a roll: fumbles, Sanity, healing",
    "not": "'not ...' refusals in creation and campaigns",
    "np": "paying a magic-point cost",
    "nt": "next-step buttons and units after a table roll",
    "occ": "creation: occupation points and search",
    "ou": "creation: the occupation browser",
    "pc": "Pulp hero creation: archetypes, talents, sheet",
    "pdfx": "sheet PDF: what did not fit",
    "picker": "creation: the skill picker",
    "po": "opposed rolls",
    "pp": "Pulp play: Luck spends, talents, healing, rules, reference",
    "ps": "psychic powers' CON cost",
    "pts": "creation: the points screen (`pts_<kind>_<pool>`)",
    "pulp": "Pulp service refusals",
    "push": "pushing a roll",
    "qa": "`/adjust` quick changes",
    "rd": "`/roll` dice expressions",
    "reconcile": "creation: hand-entered values to convert or discard",
    "rejoin": "a return to the same campaign: what was left out, and a wound prompt asked again",
    "rep": "`/report` bug reports and the reports script",
    "help": "`/help`: starting cards (`help_start_`), lines pointing at another situation (`help_also_`), topic headings and pages",
    "hint": "one-line hints under form fields (shown when the field is wrapped in a Label)",
    "opposed": "opposed rolls after a restart: recovered controls and their refusals",
    "screen": "dead creation, editor and Console controls: how to reopen the screen",
    "roll": "roll posts: required difficulty, Luck line",
    "rolls": "`/rolls`: the roll list and one roll's detail",
    "rs3": "Sanity loss rolls and their Keeper buttons",
    "rt": "talents applied to a roll",
    "rules": "campaign rule settings and their summary",
    "s1": "Pulp states: dying, dead, unconscious (`s1_state_*`)",
    "s2": "Sanity by game day; insanity conditions (`s2_cond_*`)",
    "s3": "standard 7e wounds: Major Wound, stabilised, rest, recovery",
    "sanity": "Sanity posts: corrections, a reopened Resilient choice, a drawn talent, a revert from before a return",
    "refuse": "shared refusal words: who may press (the GM's word overridden by the game)",
    "sfb": "short button and footer text: quiet changes, Tough Guy targets",
    "sheet": "character sheet embed, backstory and key connection in History",
    "skill": "skill value refusals",
    "sp": "skill picker and sheet PDF notes",
    "spec": "specializations (Language, Art/Craft...)",
    "step": "creation: step names",
    "sw": "lanes `sw_c` combat, `sw_d` damage, `sw_k` Keeper, `sw_o` occupation, `sw_p` player sheet, `sw_s` Sanity, `sw_w` wounds and judged rolls",
    "tag": "occupation tags (classic, modern, homebrew)",
    "talent": "talent refusals",
    "tg": "Tough Guy damage form",
    "tk": "talent requests to the Keeper; who picks an effect",
    "tr1": "after-roll hints: ticks, Luck window, NPC attacks, insane talents",
    "tr2": "Sanity loss after a revert; temporary insanity; day rows",
    "tr3": "short help text: footers, `/adjust` confirm (`tr3_adjust_*`), restart hint",
    "u1": "creation: step counter, money, skill rows",
    "u5": "creation review: what stops Finish and how to fix it",
    "un": "joining and leaving campaigns: posts and refusals",
    "warn": "creation warnings kept as Keeper notes",
    "wl": "Keeper Console waiting list (`wl_<question kind>`)",
    "wn": "Pulp spend warnings: no matching roll found",
    "xp": "experience packages",
}


def family(key: str) -> str:
    return key.split("_", 1)[0]


def literal_uses() -> dict[str, Counter]:
    """For each family, how many matching string literals each module holds."""
    starts = {key[: i + 1] for key in CATALOG for i, ch in enumerate(key) if ch == "_"}
    uses: dict[str, Counter] = defaultdict(Counter)
    # Keep rendering defaults out of the usage counts in both layouts.
    excluded = {ROOT / "cocbot/catalogue.py", ROOT / "cocbot/i18n.py", ROOT / "engine/text/i18n.py"}
    for top in ("apps", "cocbot", "engine"):
        for path in sorted((ROOT / top).rglob("*.py")):
            if path in excluded or "__pycache__" in path.parts:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            module = path.relative_to(ROOT).as_posix()
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    value = node.value
                    if value in CATALOG or value in starts:
                        uses[family(value)][module] += 1
    return uses


def modules_cell(counter: Counter) -> str:
    if not counter:
        return "none found"
    ranked = sorted(counter.items(), key=lambda item: (-item[1], item[0]))
    shown = ", ".join(f"`{m}`" for m, _ in ranked[:SHOWN_MODULES])
    rest = len(ranked) - SHOWN_MODULES
    return shown + (f" and {rest} more" if rest > 0 else "")


def main() -> None:
    sys.stdout.reconfigure(newline="\n")     # the same bytes on every system
    sizes = Counter(family(key) for key in CATALOG)
    uses = literal_uses()
    own = sorted(f for f, n in sizes.items() if n >= MIN_KEYS or LABEL.search(f))
    merged = sorted(f for f in sizes if f not in own)
    print("| Prefix | Keys | Used in (most uses first) | What it is |")
    print("|---|---:|---|---|")
    for fam in own:
        what = WHAT.get(fam, "(not described)")
        print(f"| `{fam}_` | {sizes[fam]} | {modules_cell(uses.get(fam, Counter()))} | {what} |")
    if merged:
        other_uses: Counter = Counter()
        for fam in merged:
            other_uses.update(uses.get(fam, Counter()))
        names = ", ".join(f"`{f}`" for f in merged)
        print(f"| other | {sum(sizes[f] for f in merged)} | {modules_cell(other_uses)} | "
              f"plain-word families of fewer than {MIN_KEYS} keys: {names} |")
    print()
    print(f"{len(CATALOG)} keys in {len(sizes)} families; {len(own)} rows of their own, "
          f"{len(merged)} merged into other.")


if __name__ == "__main__":
    main()
