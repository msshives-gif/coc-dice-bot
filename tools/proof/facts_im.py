"""The second game's facts: its own tables on top of the shared journal's (journal_facts.py)."""
import re

if __package__:
    from . import journal_facts
else:
    import journal_facts

readonly = journal_facts.readonly

SCHEMA = journal_facts.SCHEMA | {
    "im_armour": ("armour", "armour_id character_id entry name type areas armour worn_encumbrance carried_encumbrance "
                            "traits qualities rend protection overload worn outer powered note"),
    "im_characteristics": ("score", "character_id short_name score"),
    "im_conditions": ("condition", "condition_id character_id name grade source until load"),
    "im_critical_wounds": ("critical", "critical_id character_id location severity entry treated event_id note"),
    "im_gear": ("gear", "gear_id character_id entry name quantity encumbrance adds worn note"),
    "im_sheets": ("sheet", "character_id finished dominant_hand talents notes fate_total fate_now fate_extra wounds "
                           "solars sundries"),
    "im_skills": ("skill", "character_id name advances"),
    "im_specialisations": ("specialisation", "specialisation_id character_id skill name subject advances"),
    "im_weapons": ("weapon", "weapon_id character_id entry name type skill specialisation damage bonus range magazine "
                             "loaded spares quantity ammunition traits qualities modifications encumbrance powered rolled note"),
}
LINKS = journal_facts.LINKS | {"critical_id": "critical", "condition_id": "condition", "specialisation_id": "spec",
                               "weapon_id": "weapon", "armour_id": "armour", "gear_id": "gear"}
SCHEMA_FOLDERS = ("imbot/schema", "engine/schema")
journal_facts.RENAMES.update({("im_armour", "armour"): "rating"})   # beside armour_id, the row's own handle


def schema(db):
    return journal_facts.schema(db, SCHEMA)


SHOWN = ("sheet", "roll", "contest", "critical", "condition", "spec", "weapon", "armour", "gear")   # rows a person sees numbered
SECTION = ("critical", "condition", "spec", "weapon", "armour", "gear")                         # rows a sheet section lists
NUMBER = re.compile(r"(#|number:|contest:|critical:|sheet:|row:|@)(\d{4,})")
CODE = re.compile(r"c:[A-Za-z0-9_-]+:[A-Za-z0-9_-]*:\S+|(?:test|contest):\d+:\d+:[A-Za-z0-9_-]{1,20}:[A-Za-z0-9_-]{16}")
# The tables whose rows get handles before each read, in row order, so a line written in the same step can name them.
KNOWN = (("characters", "character_id", "sheet"), ("tests", "test_id", "roll"), ("contests", "contest_id", "contest"),
         ("im_critical_wounds", "critical_id", "critical"), ("im_conditions", "condition_id", "condition"),
         ("im_specialisations", "specialisation_id", "spec"), ("im_weapons", "weapon_id", "weapon"),
         ("im_armour", "armour_id", "armour"), ("im_gear", "gear_id", "gear"))


class Handles(journal_facts.Handles):
    """Each table numbers its rows in its own range (offline_im.number_ranges), so a number shown anywhere names one
    row and is found by lookup, whatever words surround it. A number in two groups stops the reader."""
    PREFIX = journal_facts.Handles.PREFIX | {"critical": "w", "condition": "k", "spec": "p", "weapon": "g",
                                                "armour": "a", "gear": "t"}
    ROW_GROUPS = {"im_specialisations": "spec", "im_critical_wounds": "critical", "im_conditions": "condition",
                  "im_weapons": "weapon", "im_armour": "armour", "im_gear": "gear"}

    def find(self, number, groups=SHOWN):
        found = [self.numbers[g][number] for g in groups if number in self.numbers.get(g, {})]
        if len(found) > 1:
            raise ValueError(f"number {number} names rows in two groups: {found}")
        return found[0] if found else None

    def text(self, value):
        if isinstance(value, dict):
            return {k: self.text(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.text(x) for x in value]
        if isinstance(value, str):
            def named(m):
                handle = self.find(int(m[2]))
                return m[1] + "⟨" + handle + "⟩" if handle else m[0]
            return NUMBER.sub(named, value)
        return value

    def tag(self, value):
        kind, _, number = value.partition(":")
        if kind == "row" and number.isdecimal():
            return "row:" + (self.find(int(number), SECTION) or number)
        return super().tag(value)

    def nested(self, obj, key="", table=""):
        if key == "row" and type(obj) is int:      # a History line's row, or a stored question's: a section's row
            return self.find(obj, SECTION) or obj
        if key in ("confirm_question", "copy") and type(obj) is int:
            # A receipt's stored question, and the roll a question's private copy shows (engine/table/prompts.py)
            return self.get("question" if key == "confirm_question" else "roll", obj)
        if key == "button" and isinstance(obj, str) and CODE.fullmatch(obj):
            # A stored question's button code (engine/table/prompts.py) is an ID: it stays out of the comparison.
            return "⟨offer⟩" if obj.startswith(("test:", "contest:")) else "⟨confirmation⟩"
        return super().nested(obj, key, table)


class Reader(journal_facts.Reader):
    SHEET_GROUPS = {"sheet", "score", "critical", "condition", "character", "weapon", "armour", "gear"}

    def __init__(self, db, r, game, layout):
        super().__init__(db, r, game, layout, Handles(), LINKS, SCHEMA)

    def read(self):
        for table, key, group in KNOWN:
            for n, in self.db.execute(f"SELECT {key} FROM {table} ORDER BY {key}").fetchall():
                self.ids.get(group, n)
        return super().read()

    def compute(self, dirty, changes):
        """What the game derives from a sheet, through its own queries: the wound values and standing facts."""
        if not dirty.intersection(self.SHEET_GROUPS):
            return
        sheet = self.r.im_sheet
        seen = set()
        for n, in self.db.execute("SELECT character_id FROM im_sheets ORDER BY character_id").fetchall():
            wounds, values, count, facts = sheet.wound_facts(self.db, n)
            key = self.ids.get("sheet", n)
            seen.add("sheet/" + key + "/computed")
            self.calculated("sheet", key, dict(values, untreated=count, standing=[f.key for f in facts]), changes)
        for path in [p for p in self.computed if p not in seen]:
            del self.computed[path]
            changes[path] = None


def check_reference(row, counts):
    """No retired tables or fields yet."""


def describe(inv, root, layout):
    journal_facts.describe(inv, root, layout, SCHEMA_FOLDERS)
