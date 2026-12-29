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
from typing import Any, Dict, List, Mapping, NamedTuple, Optional, Sequence
from engine import launch
from engine.game import Game, Texts, resolve
from engine.text import limits, neutral


class _Texts(NamedTuple):
    names: dict[str, str]
    catalogue: dict[str, tuple]
    defaults: Mapping[str, Any]
    languages: tuple[str, ...]
    name_params: set[str]
    source: Texts
    default: str


def _load_texts(game: Game) -> _Texts:
    # Build once on the loop inside each game's startup checks. Concurrent first loads can race.
    # Keep one description per key. A replacement evicts the previous tables.
    cached = _Table.by_game.get(game.key)
    if cached and cached[0] is game:
        return cached[1]
    result = _build_texts(game)
    _Table.by_game[game.key] = game, result
    return result


def _build_texts(game: Game) -> _Texts:
    texts = game.texts
    languages = texts.languages.copy()
    if len(languages) == 2:
        languages["both"] = " + ".join(languages.values())
    entries = game.resolve_target("texts.entries", texts.entries)
    if texts.replaces:
        entries = entries | texts.replaces
    # Register only fallback wording this game can show. Its own catalogue always wins.
    entries = {
        key: tuple(zh if lang == "zh" else en for lang in texts.languages)
        for key, (en, zh) in neutral.CAMPAIGN_REFUSALS.items() if key.removeprefix("refuse_") not in texts.refusals
    } | entries
    if len(texts.languages) > 1 and not game.uses_journal:
        # /language saves the choice in the shared schema's user_preferences.
        raise RuntimeError(f"{game.title} declares {len(texts.languages)} languages, so it offers /language, which "
                           "saves each person's choice in the shared schema: add engine/schema to Schema.folders.")
    _check_shared(tuple(texts.languages), entries)
    defaults = game.resolve_target("texts.defaults", texts.defaults) if texts.defaults else {}
    columns = tuple(languages)
    return _Texts(languages, entries, defaults, columns, texts.name_params, texts, columns[0])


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


class _Table:
    """An imported table follows the request. Iterators and views belong to the table that returned them."""

    by_game: dict[str, tuple[Game, _Texts]] = {}
    fixed: _Texts | None = None

    def __init__(self, field: str):
        self.field = field

    def _value(self):
        return getattr(_load_texts(launch.current()), self.field)

    def __getattr__(self, name):
        return getattr(self._value(), name)

    def __getitem__(self, key):
        return self._value()[key]

    # In universal tests patch the concrete table, or undo inside the same using().
    # A proxy writes to the game active at teardown.
    def __setitem__(self, key, value):
        self._value()[key] = value

    def __delitem__(self, key):
        del self._value()[key]

    def __contains__(self, key):
        return key in self._value()

    def __iter__(self):
        return iter(self._value())

    def __len__(self):
        return len(self._value())

    def __eq__(self, other):
        return self._value() == other

    def __or__(self, other):
        return self._value() | other

    def __ror__(self, other):
        return other | self._value()


def _tables():
    # A separate launch validates at import and keeps the actual containers
    # (also inspected by catalogue_same). A request alone fixes no process game.
    if not launch._universal:
        tables = _load_texts(launch.current())
        if launch._game is not None:
            _Table.fixed = tables
            return tables.names, tables.catalogue, tables.defaults, tables.languages, tables.name_params
    return _Table("names"), _Table("catalogue"), _Table("defaults"), _Table("languages"), _Table("name_params")


LANG_NAMES, CATALOG, _PARAM_DEFAULTS, LANGS, _SKILL_PARAMS = _tables()
if _Table.fixed is not None:
    DEFAULT_LANG = _Table.fixed.default


def default_lang() -> str:
    return LANGS[0]


def __getattr__(name: str):
    if name == "DEFAULT_LANG":
        return default_lang()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


NamesByLang = Mapping[str, Mapping[str, str]]   # {"en": {key: name}, "zh": {key: name}}

_KEY_LIKE = re.compile(r"[a-z0-9_]+")


def fallback_name(key: str) -> str:
    return key.replace("_", " ").title()


def _render_one(code: str, lang: str, params: Mapping[str, Any], context: tuple[_Texts, NamesByLang | None]) -> str:
    tables, names = context
    if params.get("n") == 1:
        code = tables.source.singular.get(code, code)
    params = {**tables.defaults.get(code, {}), **params}
    row = tables.catalogue.get(code)
    template = row[tables.languages.index(lang)] if row else None
    if template is None:
        template = neutral.template(code, lang)
    values = {}
    for k, v in params.items():
        if isinstance(v, Msg):
            values[k] = _render_one(v.code, lang, v.params, context)
        elif isinstance(v, (list, tuple)):
            values[k] = "\n- ".join(_render_one(m.code, lang, m.params, context) if isinstance(m, Msg) else str(m)
                                    for m in v)
        elif isinstance(v, dict) and any(key in v for key in tables.source.languages):
            values[k] = v.get(lang) or next((v[key] for key in tables.source.languages if v.get(key)), "")
        elif k in tables.name_params and isinstance(v, str):
            # a key is localized; a name already rendered (Lore (UFO)) is shown as it is, never re-cased
            name = None
            if names:
                name = (names.get(lang) or {}).get(v) or (names.get(tables.default) or {}).get(v)
            values[k] = name or (fallback_name(v) if _KEY_LIKE.fullmatch(v) else v)
        else:
            values[k] = v
    # Select the text option on command hints before interpolating any player-supplied text.
    if "/rolls " in template:
        def option(match):
            value = str(values.get(match[1], ""))
            if re.fullmatch("[0-9a-f]{6}", value) and not value.isdecimal():
                return "/rolls code:{" + match[1] + "}"
            return match[0]
        template = re.sub(r"/rolls (?:roll|number|\{option\}):\{(\w+)\}", option, template)
    return template.format(**values)


def render(code: str, lang: str | None = None, names: Optional[NamesByLang] = None, **params: Any) -> str:
    """Render one catalogue column or the pair side by side."""
    # Both columns and nested messages use the same tables and display names.
    tables = _Table.fixed or _load_texts(launch.current())
    context = tables, names
    if lang is None or lang not in tables.languages:
        lang = tables.default
    if lang != "both":
        return _render_one(code, lang, params, context)
    return both(_render_one(code, tables.languages[0], params, context),
                _render_one(code, tables.languages[1], params, context))


def both(en: str, zh: str) -> str:
    """The pair of a two-language game: on one line when short, else one under the other."""
    if en == zh:
        return en
    if "\n" not in en and "\n" not in zh and len(en) + len(zh) + 3 <= 80:
        return f"{en} / {zh}"
    return f"{en}\n{zh}"


def stored_time(at: str | int | datetime | None) -> datetime | None:
    """Read a database time as UTC. Legacy rows without a zone were written in UTC."""
    try:
        if type(at) is int or (isinstance(at, str) and at.isascii() and at.isdecimal()):
            return datetime.fromtimestamp(int(at), timezone.utc)
        if isinstance(at, str):
            if len(at) < 16 or at[10] not in "T ":
                return None
            at = datetime.fromisoformat(at)
        if not isinstance(at, datetime):
            return None
        return at.astimezone(timezone.utc) if at.tzinfo else at.replace(tzinfo=timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def age_seconds(at: str, now: datetime) -> float:
    """An unknown start never opens a timed action."""
    start = stored_time(at)
    return (now - start).total_seconds() if start is not None else float("inf")


def utc_epoch(at: str | int | datetime | None) -> float | None:
    """A sortable instant for SQLite and Discord. Unknown times compare as SQL NULL."""
    when = stored_time(at)
    return when.timestamp() if when is not None else None


def timestamp(at: str | int | datetime | None, style: str = "f") -> str:
    """Discord renders timestamps in message text and embed bodies in each reader's zone."""
    seconds = utc_epoch(at)
    return f"<t:{int(seconds)}:{style}>" if seconds is not None else "—"


def label(code: str, lang: str, limit: int, names: Optional[NamesByLang] = None, *,
          fit_field: Optional[str] = None, **params: Any) -> str:
    """Fall back to English for long bilingual labels. Shorten a variable field before cutting a suffix."""
    text = render(code, lang, names, **params)
    if len(text) > limit and lang == "both":
        lang = default_lang()
        text = render(code, lang, names, **params)
    if len(text) > limit and fit_field:
        value = params[fit_field]
        room = limit - (len(text) - len(value))
        if room > 0:
            params[fit_field] = limits.fit(value, room, separators=())
            text = render(code, lang, names, **params)
    return limits.fit(text, limit, separators=())


class Msg(str):
    """English message text that remembers how to render itself in other languages."""

    code: str
    params: Dict[str, Any]

    def __new__(cls, code: str, names: Optional[Mapping[str, str]] = None, **params: Any) -> "Msg":
        tables = _Table.fixed or _load_texts(launch.current())
        if code not in tables.catalogue and code not in neutral.ENGLISH and code not in neutral.CAMPAIGN_REFUSALS:
            raise KeyError(code)
        lang = tables.default
        obj = super().__new__(cls, _render_one(code, lang, params, (tables, {lang: names or {}})))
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
