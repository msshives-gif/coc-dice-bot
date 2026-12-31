"""The second game's facts: its own tables on top of the shared journal's (journal_facts.py)."""
import json
import re

if __package__:
    from . import journal_facts
else:
    import journal_facts

readonly = journal_facts.readonly

SCHEMA = journal_facts.SCHEMA | {
    "im_tasks": ("task", "task_id character_id campaign_id channel opener name subject difficulty modifier "
                          "needed total attempts maximum pace state post"),
    "im_attempts": ("attempt", "test_id task_id event_id contribution running goal outcome"),
    "im_superiority": ("superiority", "campaign_id revision actor created_at action phase total"),
    "im_standing_seed": ("standing_seed", "character_id unresolved"),
    "im_standing": ("standing", "standing_id character_id faction contact rating temporary"),
    "im_test_afflictions": ("test_afflictions", "test_id names"),
    "im_corruption": ("corruption", "character_id total due pending takings test_id"),
    "im_afflictions": ("affliction", "affliction_id character_id kind name summary extra"),
    "im_influence_requests": ("influence_request", "test_id attempt version campaign_id character_id asker status actor reason answer"),
    "im_patron_reveals": ("patron_reveal", "campaign_id revision party positions"),
    "im_patrons": ("patron", "campaign_id revision phase choices gm_data"),
    "im_patron_history": ("patron_change", "campaign_id revision actor public_line gm_line"),
    "im_details": ("detail", "character_id section field value"),
    "im_purchases": ("purchase", "character_id ordinal name cost limited"),
    "im_creation": ("creation", "character_id guided_revision reminders handed"),
    "im_steps": ("step", "character_id step method xp choice duty complete influence level reminders contact"),
    "im_parts": ("part", "character_id step short_name amount"),
    "im_picks": ("pick", "character_id step slot kind value option subject"),
    "im_creation_rolls": ("creation_roll", "character_id ordinal step label dice result chart"),
    "im_armour": ("armour", "armour_id character_id entry name type areas armour worn_encumbrance carried_encumbrance "
                            "traits qualities rend protection overload worn outer powered note collapsed"),
    "im_characteristics": ("score", "character_id short_name score"),
    "im_card_scores": ("card_score", "character_id subject score"),
    "im_card_weapons": ("card_weapon", "weapon_id character_id score"),
    "im_card_magazines": ("card_magazine", "weapon_id character_id capacity loaded manual"),
    "im_combatants": ("combatant", "character_id maximum armour toughness role allowance melee dodge weapon damage "
                                   "channel"),
    "im_conditions": ("condition", "condition_id character_id name grade source until load"),
    "im_critical_wounds": ("critical", "critical_id character_id location severity entry treated event_id note"),
    "im_talents": ("talent", "talent_id character_id entry taking option subject source waived used rolled parent_id"),
    "im_gear": ("gear", "gear_id character_id entry name quantity encumbrance adds worn note"),
    "im_sheets": ("sheet", "character_id finished dominant_hand talents notes fate_total fate_now fate_extra wounds "
                           "solars sundries xp_earned xp_spent"),
    "im_xp_log": ("experience", "character_id entry event_id target label amount previous current note refund_of"),
    "im_skills": ("skill", "character_id name advances"),
    "im_specialisations": ("specialisation", "specialisation_id character_id skill name subject advances"),
    "im_weapons": ("weapon", "weapon_id character_id entry name type skill specialisation damage bonus range magazine "
                             "loaded spares quantity ammunition traits qualities modifications encumbrance powered rolled note"),
}
LINKS = journal_facts.LINKS | {"standing_id": "standing", "critical_id": "critical", "condition_id": "condition", "specialisation_id": "spec",
                               "weapon_id": "weapon", "armour_id": "armour", "gear_id": "gear", "talent_id": "talent",
                               "parent_id": "talent", "affliction_id": "affliction", "task_id": "task"}
SCHEMA_FOLDERS = ("imbot/schema", "engine/schema")
journal_facts.RENAMES.update({("im_armour", "armour"): "rating"})   # beside armour_id, the row's own handle


def schema(db):
    return journal_facts.schema(db, SCHEMA)


SHOWN = ("report", "sheet", "roll", "contest", "critical", "condition", "spec", "weapon", "armour", "gear", "talent", "standing",
         "campaign", "question", "affliction", "task")
SECTION = ("critical", "condition", "spec", "weapon", "armour", "gear", "talent", "standing", "affliction")
NUMBER = re.compile(r"(#|report-|code:|number:|contest:|critical:|sheet:|campaign:|request:|card:|row:|task:|@)([0-9a-f]{6}\b|\d{4,})")
CODE = re.compile(r"c:[A-Za-z0-9_-]+:[A-Za-z0-9_-]*:\S+|(?:test|contest):\d+:\d+:[A-Za-z0-9_-]{1,20}:[A-Za-z0-9_-]{16}")
# Keys inside an attack's records and lines whose numbers name rows (imbot/attack_changes.py): the target, the tests
# its settling line names, the record a line is about, and the kind of answer, "m" with the weapon's row.
NAMED_KEYS = ("target", "new", "old", "character", "kind", "asked")
ANSWER = re.compile(r"(m|us|b|db)(\d{4,})(?:s(\d{4,}))?")  # an answer's kind: its weapon or shield rows
# The tables whose rows get handles before each read, in row order, so a line written in the same step can name them.
KNOWN = (("bug_reports", "report_id", "report"),
         ("characters", "character_id", "sheet"), ("tests", "test_id", "roll"), ("contests", "contest_id", "contest"),
         ("campaign_records", "campaign_id", "campaign"), ("question_records", "question_id", "question"),
         ("im_critical_wounds", "critical_id", "critical"), ("im_conditions", "condition_id", "condition"),
         ("im_specialisations", "specialisation_id", "spec"), ("im_weapons", "weapon_id", "weapon"),
         ("im_armour", "armour_id", "armour"), ("im_gear", "gear_id", "gear"),
         ("im_talents", "talent_id", "talent"), ("im_standing", "standing_id", "standing"),
         ("im_afflictions", "affliction_id", "affliction"), ("im_tasks", "task_id", "task"))


class Handles(journal_facts.Handles):
    """Each table numbers its rows in its own range (offline_im.number_ranges), so a number shown anywhere names one
    row and is found by lookup, whatever words surround it. A number in two groups stops the reader."""
    PREFIX = journal_facts.Handles.PREFIX | {"critical": "w", "condition": "k", "spec": "p", "weapon": "g",
                                                "armour": "a", "gear": "t", "talent": "l", "standing": "iS", "affliction": "af"}
    ROW_GROUPS = {"im_specialisations": "spec", "im_critical_wounds": "critical", "im_conditions": "condition",
                  "im_weapons": "weapon", "im_armour": "armour", "im_gear": "gear", "im_talents": "talent",
                  "im_standing": "standing", "im_afflictions": "affliction"}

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
        if isinstance(value, str) and ANSWER.fullmatch(value):  # an answer's test is named for its kind and rows
            return self.answer(value)
        if isinstance(value, str):
            def named(m):
                handle = self.numbers.get("shown", {}).get(m[2])
                if not handle and m[2].isdecimal():
                    handle = self.find(int(m[2]))
                return m[1] + "⟨" + handle + "⟩" if handle else m[0]
            return self.work_ids(NUMBER.sub(named, value))
        return value

    def tag(self, value):
        kind, _, number = value.partition(":")
        if kind == "row" and number.isdecimal():
            return "row:" + (self.find(int(number), SECTION) or number)
        return super().tag(value)

    def field(self, table, column, value, raw, messages, links, interactions=None):
        if table == "im_corruption" and column == "pending":
            pending = json.loads(value)
            if "event" in pending:
                return self.nested(pending, table=table)
        if table == "im_corruption" and column == "takings":
            return self.nested(json.loads(value), table=table)
        return super().field(table, column, value, raw, messages, links, interactions)

    def answer(self, value):
        kind = ANSWER.fullmatch(value)
        first = self.find(int(kind[2]), ("weapon",) if kind[1] == "m" else ("armour",))
        shield = self.find(int(kind[3]), ("armour",)) if kind[3] else None
        if not first or (kind[3] and not shield):
            return value
        return f"{kind[1]}⟨{first}⟩" + (f"s⟨{shield}⟩" if shield else "")

    JSON_LINKS = journal_facts.Handles.JSON_LINKS | {
        "patient": "sheet", "wound": "critical", "task": "task",
        "campaign": "campaign", "cid": "campaign", "question": "question", "characters": "sheet",
        "request_event": "event", "close_question": "question", "target_campaign": "campaign", "seat": "event"}

    def nested(self, obj, key="", table=""):
        if key == "task" and isinstance(obj, list):
            return [self.get("task", obj[0]), obj[1]]
        if key == "weapon" and type(obj) is int:
            return self.find(obj, ("weapon",)) or obj
        if key == "ref" and isinstance(obj, list) and len(obj) == 3 and obj[0] in ("condition", "critical"):
            return [obj[0], self.get(obj[0], obj[1]), obj[2]]
        if key == "row" and type(obj) is int:
            # A History line's row, or a stored question's: a section's row (an attack's line: a roll, a sheet)
            return self.find(obj, SECTION) or self.find(obj) or obj
        if key in ("confirm_question", "copy") and type(obj) is int:
            # A receipt's stored question, and the roll a question's private copy shows (engine/table/prompts.py)
            return self.get("question" if key == "confirm_question" else "roll", obj)
        if key == "button" and isinstance(obj, str) and CODE.fullmatch(obj):
            # A stored question's button code (engine/table/prompts.py) is an ID: it stays out of the comparison.
            return "⟨offer⟩" if obj.startswith(("test:", "contest:")) else "⟨confirmation⟩"
        if key in NAMED_KEYS and type(obj) is int and obj > 1000:   # an attack names its rolls and sheets by number
            return self.find(obj) or obj
        if key in NAMED_KEYS and isinstance(obj, str) and ANSWER.fullmatch(obj):
            return self.answer(obj)
        return super().nested(obj, key, table)


class Reader(journal_facts.Reader):
    SHEET_GROUPS = {"sheet", "score", "critical", "condition", "character", "weapon", "armour", "gear"}

    def __init__(self, db, r, game, layout):
        super().__init__(db, r, game, layout, Handles(), LINKS, SCHEMA)

    KNOWN = KNOWN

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
        for path in [p for p in self.computed if p.startswith("sheet/") and p not in seen]:
            del self.computed[path]
            changes[path] = None


def check_reference(row, counts):
    """No retired tables or fields yet."""


def describe(inv, root, layout):
    journal_facts.describe(inv, root, layout, SCHEMA_FOLDERS)
