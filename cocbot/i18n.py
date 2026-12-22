"""Display-language support for the creation wizard (English, 简体中文, bilingual).

Canonical identifiers (skill keys, occupation keys) never change with the
language; only rendering does.

``Msg`` is a ``str`` holding the English text, so existing code, logs and tests
keep working unchanged, while also carrying a message ``code`` and its
``params`` so the Discord layer can re-render it in the player's language.
Skill names are passed as skill *keys* in the ``skill`` param and resolved per
language at render time.

Bilingual mode renders "English / 中文" when both fit on one short line, and
otherwise English, then Chinese on the next line. Where Discord imposes a
short limit (button labels, modal titles), bilingual falls back to English
if the combined text would not fit.
"""
from __future__ import annotations

import re
import sqlite3
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence
from cocbot.catalogue import CATALOG

LANGS = ("en", "zh", "both")
LANG_NAMES = {"en": "English", "zh": "简体中文", "both": "English + 简体中文"}
DEFAULT_LANG = "en"

NamesByLang = Mapping[str, Mapping[str, str]]   # {"en": {key: name}, "zh": {key: name}}

# Params holding canonical skill keys, localized at render time.
_SKILL_PARAMS = {"skill"}
_KEY_LIKE = re.compile(r"[a-z0-9_]+")


def fallback_name(key: str) -> str:
    return key.replace("_", " ").title()


# the quick-fire strings that now name their book; a Msg stored before (a finished Pulp hero's notes)
# renders with the Pulp book's numbers it was made with
_QUICK_DEFAULTS = {"book": {"en": "Pulp Cthulhu p. 41", "zh": "《Pulp Cthulhu》第 41 页"}, "others": 5, "boost": 20}
_PARAM_DEFAULTS = {c: _QUICK_DEFAULTS for c in ("b15c_err_unfit", "b15c_err_unassigned", "b15c_err_other_occ",
                                                "b15c_err_other_boost", "b15c_occ_by_form", "b15c_warn_others",
                                                "b15c_how", "b15c_how_text", "b15c_ou_points", "fx15c_switch_text",
                                                "b16p2_quick_kept")}


def _render_one(code: str, lang: str, params: Mapping[str, Any], names: Optional[NamesByLang]) -> str:
    if params.get("n") == 1:
        code = {"group_too_many": "fx18u_group_one", "ha_list_count": "fx18u_skill_one"}.get(code, code)
    params = {**_PARAM_DEFAULTS.get(code, {}), **params}
    en, zh = CATALOG[code]
    template = zh if lang == "zh" else en
    names_l = (names or {}).get(lang) or {}
    names_en = (names or {}).get("en") or {}
    values = {}
    for k, v in params.items():
        if isinstance(v, Msg):
            values[k] = _render_one(v.code, lang, v.params, names)
        elif isinstance(v, (list, tuple)):
            values[k] = "\n- ".join(_render_one(m.code, lang, m.params, names) if isinstance(m, Msg) else str(m)
                                    for m in v)
        elif isinstance(v, dict) and ("en" in v or "zh" in v):
            values[k] = v.get(lang) or v.get("en") or v.get("zh") or ""
        elif k in _SKILL_PARAMS and isinstance(v, str):
            # a key is localized; a name already rendered (Lore (UFO)) is shown as it is, never re-cased
            values[k] = names_l.get(v) or names_en.get(v) or (fallback_name(v) if _KEY_LIKE.fullmatch(v) else v)
        else:
            values[k] = v
    return template.format(**values)


def render(code: str, lang: str = DEFAULT_LANG, names: Optional[NamesByLang] = None, **params: Any) -> str:
    """Render a catalog entry in ``lang`` ('en', 'zh' or 'both')."""
    if lang != "both":
        return _render_one(code, lang if lang in LANGS else DEFAULT_LANG, params, names)
    en = _render_one(code, "en", params, names)
    zh = _render_one(code, "zh", params, names)
    if en == zh:
        return en
    if "\n" not in en and "\n" not in zh and len(en) + len(zh) + 3 <= 80:
        return f"{en} / {zh}"
    return f"{en}\n{zh}"


def stored_time(at: str | datetime | None) -> datetime | None:
    """Read a database time as UTC. Legacy rows without a zone were written in UTC."""
    try:
        if isinstance(at, str):
            if len(at) < 16 or at[10] not in "T ":
                return None
            at = datetime.fromisoformat(at)
        if not isinstance(at, datetime):
            return None
        return at.astimezone(timezone.utc) if at.tzinfo else at.replace(tzinfo=timezone.utc)
    except (ValueError, OverflowError):
        return None


def age_seconds(at: str, now: datetime) -> float:
    """An unknown start never opens a timed action."""
    start = stored_time(at)
    return (now - start).total_seconds() if start is not None else float("inf")


def utc_epoch(at: str | datetime | None) -> float | None:
    """A sortable instant for SQLite and Discord. Unknown times compare as SQL NULL."""
    when = stored_time(at)
    return when.timestamp() if when is not None else None


def timestamp(at: str | datetime | None, style: str = "f") -> str:
    """Discord renders timestamps in message text and embed bodies in each reader's zone."""
    seconds = utc_epoch(at)
    return f"<t:{int(seconds)}:{style}>" if seconds is not None else "—"


def timestamp_boundary(text: str, limit: int) -> int:
    """Move a split inside a timestamp, mention or custom emoji back to its opening bracket."""
    start = text.rfind("<", 0, limit)
    if start >= 0:
        token = re.match(r"<(?:t:-?\d+(?::[a-zA-Z])?|[@#][!&]?\d+|a?:\w+:\d+)>", text[start:])
        if token and start + token.end() > limit:
            return start
    return limit


def trim_lines(text: str, limit: int, *, whole: bool = False) -> str:
    """Prefer a whole line unless that would discard more than half the space."""
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    end = text.rfind("\n", 0, limit)
    if whole:
        end = max(0, end)
    elif end * 2 < limit:
        end = timestamp_boundary(text, limit - 1)
    return text[:end] + "…"


def label(code: str, lang: str, limit: int, names: Optional[NamesByLang] = None, *,
          fit_field: Optional[str] = None, **params: Any) -> str:
    """Fall back to English for long bilingual labels. Shorten a variable field before cutting a suffix."""
    text = render(code, lang, names, **params)
    if len(text) > limit and lang == "both":
        lang = "en"
        text = render(code, lang, names, **params)
    if len(text) > limit and fit_field:
        value = params[fit_field]
        room = limit - (len(text) - len(value))
        if room > 0:
            params[fit_field] = value[:room - 1] + "…"
            text = render(code, lang, names, **params)
    return text if len(text) <= limit else text[: limit - 1] + "…"


class Msg(str):
    """English message text that remembers how to render itself in other languages."""

    code: str
    params: Dict[str, Any]

    def __new__(cls, code: str, names: Optional[Mapping[str, str]] = None, **params: Any) -> "Msg":
        if code not in CATALOG:
            raise KeyError(code)
        obj = super().__new__(cls, _render_one(code, "en", params, {"en": names or {}}))
        obj.code = code
        obj.params = params
        return obj

    def __reduce__(self):  # keep pickling simple: degrade to plain text
        return (str, (str(self),))


def localize(text: object, lang: str, names: Optional[NamesByLang] = None) -> str:
    """Render a Msg (or anything containing one) in ``lang``; plain strings pass through."""
    if isinstance(text, Msg):
        return render(text.code, lang, names, **text.params)
    return str(text)


# --- stored messages: a Msg kept in the database renders later in any language -------------------

def _msg_data(value: Any) -> Any:
    if isinstance(value, Msg):
        return {"msg": value.code, "params": {k: _msg_data(v) for k, v in value.params.items()},
                "text": str(value)}
    if isinstance(value, (list, tuple)):
        return [_msg_data(v) for v in value]
    if isinstance(value, dict):
        return {"dict": {str(k): _msg_data(v) for k, v in value.items()}}
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return str(value)


def _msg_value(data: Any) -> Any:
    if isinstance(data, list):
        return [_msg_value(v) for v in data]
    if isinstance(data, dict) and "dict" in data:
        return {k: _msg_value(v) for k, v in data["dict"].items()}
    if isinstance(data, dict) and "msg" in data:
        try:
            return Msg(data["msg"], **{k: _msg_value(v) for k, v in data.get("params", {}).items()})
        except (KeyError, IndexError, ValueError):     # a code no longer in the catalogue: its English text
            return str(data.get("text", ""))
    return data


def encode_msgs(messages: Sequence[object]) -> Optional[str]:
    """JSON for a list of messages (code and parameters, nested messages too); None for an empty list."""
    if not messages:
        return None
    return json.dumps([_msg_data(m) for m in messages], ensure_ascii=False)


def decode_msgs(raw: Optional[str]) -> List[object]:
    """The messages ``encode_msgs`` stored: Msg objects (plain text where a message had no code)."""
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except ValueError:
        return []
    return [_msg_value(d) for d in data] if isinstance(data, list) else []


# --- names --------------------------------------------------------------------------------

def skill_names_by_lang(conn: sqlite3.Connection) -> Dict[str, Dict[str, str]]:
    out: Dict[str, Dict[str, str]] = {"en": {}, "zh": {}}
    for key, lang, name in conn.execute(
        "SELECT sd.key, i.lang, i.name FROM skill_defs sd JOIN skill_def_i18n i ON i.skill_id = sd.skill_id "
        "WHERE i.lang IN ('en', 'zh')"
    ):
        out[lang][key] = name
    return out


def skill_names(conn: sqlite3.Connection, lang: str) -> Dict[str, str]:
    """Display name per skill key in ``lang``; bilingual is 'English · 中文'."""
    by = skill_names_by_lang(conn)
    keys = [r[0] for r in conn.execute("SELECT key FROM skill_defs")]
    out = {}
    for k in keys:
        en = by["en"].get(k) or fallback_name(k)
        zh = by["zh"].get(k) or en
        out[k] = zh if lang == "zh" else (f"{en} · {zh}" if lang == "both" and zh != en else en)
    return out


def localized_names(conn: sqlite3.Connection) -> Dict[str, Dict[str, str]]:
    """Names usable as ``names`` for render(): both languages."""
    return skill_names_by_lang(conn)


def occupation_name(occ: Any, lang: str) -> str:
    en, zh = occ.name_en, (occ.name_zh or occ.name_en)
    if lang == "zh":
        return zh
    if lang == "both" and zh != en:
        return f"{en} / {zh}"
    return en
