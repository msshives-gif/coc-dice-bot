"""An exception belongs to one arrangement, including its roll record and core."""
from cocbot.characters.models import CHAR_COLUMNS
from engine.text.i18n import Msg, decode_msgs, encode_msgs

CODES = {"arr_player_note", "arr_keeper_note"}
BASIS = {*CHAR_COLUMNS.values(), "core_characteristic", "char_rolls", "creation_campaign_id"}


def granted(inv, values, code):
    note = Msg(code, values=values, record=inv.char_rolls, core=inv.core_characteristic,
               campaign=inv.creation_campaign_id)
    return encode_msgs([note, *(m for m in decode_msgs(inv.creation_notes) if getattr(m, "code", None) not in CODES)])


def retained(raw, changes):
    """Retire a grant on the first change, even if a later save restores its numbers."""
    if not raw or not any(code in raw for code in CODES):
        return raw

    def keep(note):
        if getattr(note, "code", None) not in CODES:
            return True
        data = note.params
        if not data.get("record") or not data.get("values"):
            return False
        fields = {column: data["values"].get(k) for k, column in CHAR_COLUMNS.items()}
        fields.update(char_rolls=data["record"], core_characteristic=data.get("core"))
        if note.code == "arr_keeper_note":
            fields["creation_campaign_id"] = data.get("campaign")
        return all(changes.get(k, v) == v for k, v in fields.items())

    return encode_msgs([m for m in decode_msgs(raw) if keep(m)])


def player_note(inv):
    if any(getattr(m, "code", None) == "arr_player_note" for m in decode_msgs(inv.creation_notes)):
        values = ", ".join(f"{k} {inv.characteristics[k]}" for k in CHAR_COLUMNS)
        return Msg("arr_player_values", values=values)
