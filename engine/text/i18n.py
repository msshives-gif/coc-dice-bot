"""Rendering a game's text in the languages it declares (and both, for a pair).

The shared wording comes from ``engine.text.neutral``; a game's catalogue row wins, column by column, and a
column left None uses the engine's wording.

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
from engine import launch
from engine.game import resolve
from engine.text import neutral


def _load_texts(game=None):
    game = game or launch.current()
    texts = game.texts
    languages = texts.languages.copy()
    if len(languages) == 2:
        languages["both"] = " + ".join(languages.values())
    entries = game.resolve_target("texts.entries", texts.entries)
    if texts.replaces:
        entries = entries | texts.replaces
    if len(texts.languages) > 1 and not game.uses_journal:
        # /language saves the choice in the shared schema's user_preferences.
        raise RuntimeError(f"{game.title} declares {len(texts.languages)} languages, so it offers /language, which "
                           "saves each person's choice in the shared schema: add engine/schema to Schema.folders.")
    _check_shared(tuple(texts.languages), entries)
    return languages, entries, game.resolve_target("texts.defaults", texts.defaults) if texts.defaults else {}


def _check_shared(columns: tuple[str, ...], entries: Mapping[str, Any]) -> None:
    """Every shared key must read in every declared language: from the engine, or from the game's row. A row has one
    column per language, each a non-blank string, or None for the engine's wording where the engine has one."""
    malformed, gaps = [], {}
    for key in neutral.ENGLISH:
        row = entries.get(key)
        if row is not None and not (isinstance(row, tuple) and len(row) == len(columns)):
            malformed.append(key)
            continue
        for i, lang in enumerate(columns):
            cell = row[i] if row is not None else None
            optional = not neutral.ENGLISH[key]    # a slot the engine leaves empty (lang_note)
            if cell is None and (lang in neutral.CATALOGUES or optional) or optional and cell == "":
                continue    # the engine's wording, or the optional slot left empty
            if not (isinstance(cell, str) and cell.strip()):
                gaps.setdefault(lang, []).append(key)
    problems = []
    if malformed:
        problems.append(f"These shared keys in Texts.entries need one entry per language of Texts.languages "
                        f"({', '.join(columns)}), as a tuple: {', '.join(malformed)}.")
    for lang, keys in gaps.items():
        if lang in neutral.CATALOGUES:
            problems.append(f"The {lang} column of these keys in Texts.entries is blank or not text; write the text, "
                            f"or None for the engine's wording: {', '.join(keys)}.")
        else:
            problems.append(f"Texts.languages declares {lang}, but the engine has no shared wording in {lang}. "
                            f"Add a {lang} column to these keys in Texts.entries: {', '.join(keys)}.")
    if problems:
        raise RuntimeError(" ".join(problems))


LANG_NAMES, CATALOG, _PARAM_DEFAULTS = _load_texts()
LANGS = tuple(LANG_NAMES)
DEFAULT_LANG = LANGS[0]

NamesByLang = Mapping[str, Mapping[str, str]]   # {"en": {key: name}, "zh": {key: name}}

# Parameters whose values are keys in the game’s display names.
_SKILL_PARAMS = launch.current().texts.name_params
_KEY_LIKE = re.compile(r"[a-z0-9_]+")


def fallback_name(key: str) -> str:
    return key.replace("_", " ").title()


def _render_one(code: str, lang: str, params: Mapping[str, Any], names: Optional[NamesByLang]) -> str:
    if params.get("n") == 1:
        code = launch.current().texts.singular.get(code, code)
    params = {**_PARAM_DEFAULTS.get(code, {}), **params}
    row = CATALOG.get(code)
    template = row[LANGS.index(lang)] if row and row[LANGS.index(lang)] is not None else neutral.template(code, lang)
    names_l = (names or {}).get(lang) or {}
    names_en = (names or {}).get(DEFAULT_LANG) or {}
    values = {}
    for k, v in params.items():
        if isinstance(v, Msg):
            values[k] = _render_one(v.code, lang, v.params, names)
        elif isinstance(v, (list, tuple)):
            values[k] = "\n- ".join(_render_one(m.code, lang, m.params, names) if isinstance(m, Msg) else str(m)
                                    for m in v)
        elif isinstance(v, dict) and any(key in v for key in launch.current().texts.languages):
            values[k] = v.get(lang) or next((v[key] for key in launch.current().texts.languages if v.get(key)), "")
        elif k in _SKILL_PARAMS and isinstance(v, str):
            # a key is localized; a name already rendered (Lore (UFO)) is shown as it is, never re-cased
            values[k] = names_l.get(v) or names_en.get(v) or (fallback_name(v) if _KEY_LIKE.fullmatch(v) else v)
        else:
            values[k] = v
    return template.format(**values)


def render(code: str, lang: str = DEFAULT_LANG, names: Optional[NamesByLang] = None, **params: Any) -> str:
    """Render one catalogue column or the pair side by side."""
    if lang not in LANGS:
        lang = DEFAULT_LANG
    if lang != "both":
        return _render_one(code, lang, params, names)
    return both(_render_one(code, LANGS[0], params, names), _render_one(code, LANGS[1], params, names))


def both(en: str, zh: str) -> str:
    """The pair of a two-language game: on one line when short, else one under the other."""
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
        lang = DEFAULT_LANG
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
        if code not in CATALOG and code not in neutral.ENGLISH:
            raise KeyError(code)
        obj = super().__new__(cls, _render_one(code, DEFAULT_LANG, params, {DEFAULT_LANG: names or {}}))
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

def localized_names(conn: sqlite3.Connection) -> Dict[str, Dict[str, str]]:
    """Ask the selected game for the names used by render()."""
    provider = launch.current().texts.names
    return resolve(provider)(conn) if provider else {}
