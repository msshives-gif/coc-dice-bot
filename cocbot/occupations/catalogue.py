"""Occupation catalogue: built-in entries synced from JSON, plus per-user homebrew.

Built-in occupations live in ``data/occupations/occupations.json`` (generated
by ``scripts/import_occupations.py`` and committed). ``sync_builtin`` upserts
them by key at start-up, so catalogue corrections need no migration. Entries
that disappear from the JSON are marked retired, never deleted.
"""
from __future__ import annotations

from contextlib import nullcontext

import json
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from engine.storage.one_tx import one_tx
from engine.config import PREFIX, private_path, setting, settings
from engine.text.i18n import Msg
from cocbot.occupations.zh_parser import CATEGORY_OPTIONS
from cocbot.rulesets import PULP, normalize
from engine.errors import NotFound

CATALOGUE_PATH = private_path(settings.DATA_DIR / "occupations" / "occupations.json")
PULP_CATALOGUE_PATH = private_path(settings.DATA_DIR / "pulp" / "occupations.json")
DISABLED_VALUES = ("none", "off", "disabled")
ENV_PATH = PREFIX + "OCCUPATIONS_PATH"
ENV_PULP_PATH = PREFIX + "PULP_OCCUPATIONS_PATH"
PULP_BUNDLED = "bundled"

# Which built-in rows a catalogue file owns, so one file never retires the other's entries:
# the Pulp file owns the "pulp_" keys (docs/PULP.md 1.11), the standard file everything else.
SCOPE_STANDARD = "standard"
SCOPE_PULP = "pulp"
PULP_KEY_PREFIX = "pulp_"
PULP_ERA = "pulp"


def load_content(conn: sqlite3.Connection, settings, log) -> None:
    """Sync both catalogues. Re-read their environment overrides on each bootstrap."""
    sources = []
    for scope, env, path, what in ((SCOPE_STANDARD, ENV_PATH, configured_catalogue_path(), "built-in"),
                                   (SCOPE_PULP, ENV_PULP_PATH, configured_pulp_catalogue_path(), "Pulp")):
        if path is None:
            if log and scope == SCOPE_PULP and not setting(ENV_PULP_PATH).strip():
                log(f"[catalogue] Pulp occupation catalogue not loaded: {ENV_PATH} is set "
                    f"(set {ENV_PULP_PATH}=bundled to load the shipped Pulp file)")
            elif log:
                log(f"[catalogue] {what} occupation catalogue disabled ({env}=none)")
        elif not path.exists():
            # Never retire existing entries because a file is missing; just report it.
            if log:
                log(f"[catalogue] WARNING: {path} not found; {what} occupations not updated")
        else:
            sources.append((scope, path))
    if sources:
        for (scope, n, retired), (_, path) in zip(sync_all(conn, sources), sources):
            if log:
                what = "built-in" if scope == SCOPE_STANDARD else "Pulp"
                log(f"[catalogue] {n} {what} occupations from {path.name}, {retired} retired")


def configured_catalogue_path() -> Optional[Path]:
    """Built-in catalogue to load: COC_OCCUPATIONS_PATH, or the bundled file.

    The dataset is deliberately replaceable (see docs/OCCUPATIONS.md, licensing):
    point the variable at another JSON in the same schema, or set it to "none" to
    run with homebrew occupations only.
    """
    return _configured(ENV_PATH, CATALOGUE_PATH)


def configured_pulp_catalogue_path() -> Optional[Path]:
    """Pulp occupation catalogue to load (dispatcher rule):

    * COC_PULP_OCCUPATIONS_PATH "none" (or "off"/"disabled"): no Pulp file, always;
    * COC_PULP_OCCUPATIONS_PATH "bundled": the shipped data/pulp/occupations.json;
    * COC_PULP_OCCUPATIONS_PATH any other value: that file;
    * COC_PULP_OCCUPATIONS_PATH unset or empty: the shipped Pulp file when COC_OCCUPATIONS_PATH is
      also unset or empty; otherwise none, because an operator who set COC_OCCUPATIONS_PATH
      ("none", a custom file, even a missing one) has taken over the catalogue.
    """
    raw = setting(ENV_PULP_PATH).strip()
    if raw:
        if raw.lower() in DISABLED_VALUES:
            return None
        if raw.lower() == PULP_BUNDLED:
            return PULP_CATALOGUE_PATH
        return private_path(Path(raw).expanduser())
    return PULP_CATALOGUE_PATH if not setting(ENV_PATH).strip() else None


def _configured(env: str, default: Path) -> Optional[Path]:
    raw = setting(env)
    if not raw.strip():          # unset or empty (as in .env.example): bundled file
        return default
    if raw.strip().lower() in DISABLED_VALUES:
        return None
    return private_path(Path(raw).expanduser())
STATS = ("STR", "CON", "SIZ", "DEX", "APP", "INT", "POW", "EDU")
NOT_SELECTABLE = ("credit_rating", "cthulhu_mythos")   # never fill an occupation slot
HOMEBREW_SKILL_COUNT = 8


class CatalogueError(ValueError):
    """User-facing problem with an occupation definition."""


@dataclass(frozen=True)
class SlotDef:
    kind: str                       # fixed | choose | any
    count: int
    options: Tuple[str, ...]        # empty for "any"
    source_zh: str = ""
    note: Optional[str] = None
    spec: Tuple[str, ...] = ()          # the specialization(s) the occupation names for this slot
    mythos_max: Optional[int] = None    # Cthulhu Mythos may be this pick, up to this (Keeper's agreement)
    alt: Optional[str] = None           # an alternative the books allow ("wagon"), said on the card


@dataclass(frozen=True)
class Occupation:
    id: int
    key: str
    source: str
    owner_user_id: Optional[str]
    name_en: str
    name_zh: Optional[str]
    era: Optional[str]
    rulebook_variant: bool
    credit_min: int
    credit_max: int
    skill_points: Tuple[dict, ...]
    slots: Tuple[SlotDef, ...]
    keeper_note_zh: Optional[str]
    verified: bool
    issues: Tuple[str, ...]
    retired: bool
    aliases: Tuple[str, ...] = ()   # the books' other names for it (migration 124)

    @property
    def display_name(self) -> str:
        if self.name_zh and self.name_zh != self.name_en:
            return f"{self.name_en} / {self.name_zh}"
        return self.name_en

    @property
    def is_homebrew(self) -> bool:
        return self.source == "homebrew"

    @property
    def fixed_skills(self) -> List[str]:
        return [s.options[0] for s in self.slots if s.kind == "fixed"]

    def formula_text(self) -> str:
        parts = []
        for t in self.skill_points:
            stats = " or ".join(t["stats"])
            parts.append(f"({stats})×{t['mult']}" if len(t["stats"]) > 1 else f"{stats}×{t['mult']}")
        return " + ".join(parts)


def _row_to_occupation(r: sqlite3.Row) -> Occupation:
    slots = tuple(
        SlotDef(s["kind"], int(s["count"]), tuple(s.get("options", [])), s.get("source_zh", ""), s.get("note"),
                tuple(s.get("spec", ())), s.get("mythos_max"), s.get("alt"))
        for s in json.loads(r["slots_json"])
    )
    return Occupation(
        id=int(r["occupation_id"]), key=r["key"], source=r["source"], owner_user_id=r["owner_user_id"],
        name_en=r["name_en"], name_zh=r["name_zh"], era=r["era"], rulebook_variant=bool(r["rulebook_variant"]),
        credit_min=int(r["credit_min"]), credit_max=int(r["credit_max"]),
        skill_points=tuple(json.loads(r["skill_points_json"])), slots=slots,
        keeper_note_zh=r["keeper_note_zh"], verified=bool(r["verified"]),
        issues=tuple(json.loads(r["issues_json"])), retired=bool(r["retired"]),
        aliases=tuple(json.loads(r["aliases_json"])) if "aliases_json" in r.keys() else (),
    )


# --- built-in sync ---------------------------------------------------------------

def _validate_entry(conn: sqlite3.Connection, o: dict) -> None:
    known = {r[0] for r in conn.execute("SELECT key FROM skill_defs")}
    for slot in o["slots"]:
        if slot["kind"] not in ("fixed", "choose", "any"):
            raise CatalogueError(f"{o['key']}: bad slot kind {slot['kind']}")
        for k in slot.get("options", []):
            if k not in known:
                raise CatalogueError(f"{o['key']}: unknown skill {k}")
    for term in o["skill_points"]:
        if not set(term["stats"]) <= set(STATS):
            raise CatalogueError(f"{o['key']}: bad formula {term}")


def _scope_sql(scope: str) -> Tuple[str, Tuple[str, ...]]:
    like = PULP_KEY_PREFIX.replace("_", "\\_") + "%"
    if scope == SCOPE_PULP:
        return "key LIKE ? ESCAPE '\\'", (like,)
    if scope == SCOPE_STANDARD:
        return "key NOT LIKE ? ESCAPE '\\'", (like,)
    raise ValueError(f"unknown catalogue scope {scope!r}")


def _infer_scope(path: Path) -> str:
    data = json.loads(path.read_text(encoding="utf-8"))
    keys = [o.get("key", "") for o in data.get("occupations", [])]
    return SCOPE_PULP if keys and all(k.startswith(PULP_KEY_PREFIX) for k in keys) else SCOPE_STANDARD


def sync_builtin(conn: sqlite3.Connection, path: Path = CATALOGUE_PATH, scope: Optional[str] = None) -> Dict[str, int]:
    """Upsert built-in occupations from one JSON file; retire the entries of its scope no longer
    listed. ``scope`` None: the Pulp scope when every key in the file starts with "pulp_", else standard."""
    counts = sync_all(conn, [(scope or _infer_scope(path), path)])
    return {"builtin": counts[0][1], "retired": counts[0][2]}


def sync_all(conn: sqlite3.Connection, sources: Sequence[Tuple[str, Path]]) -> List[Tuple[str, int, int]]:
    """Sync several built-in catalogue files in one pass and one commit.

    Each source is (scope, path). Retiring is limited to each listed file's own scope, so the
    standard and Pulp files never retire each other's entries, and a file left out (missing or
    disabled) retires nothing. Returns (scope, entries, retired) per source.
    """
    out: List[Tuple[str, int, int]] = []
    files = [(scope, _read_file(path)) for scope, path in sources]
    with one_tx(conn):
        for scope, data in files:
            keys = _upsert_file(conn, data)
            where, args = _scope_sql(scope)
            marks = ",".join("?" for _ in keys) or "''"
            retired = conn.execute(
                f"UPDATE occupations SET retired=1 WHERE source='builtin' AND retired=0 AND {where} "
                f"AND key NOT IN ({marks})", (*args, *keys)
            ).rowcount
            out.append((scope, len(keys), retired))
    return out


def _read_file(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != 1:
        raise CatalogueError(f"unsupported catalogue schema {data.get('schema')}")
    return data


def _upsert_file(conn: sqlite3.Connection, data: dict) -> List[str]:
    keys = []
    for o in data["occupations"]:
        _validate_entry(conn, o)
        keys.append(o["key"])
        conn.execute(
            """
            INSERT INTO occupations (key, source, name_en, name_zh, era, rulebook_variant, credit_min, credit_max,
                                     skill_points_json, slots_json, keeper_note_zh, verified, issues_json, retired,
                                     aliases_json)
            VALUES (?, 'builtin', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
            ON CONFLICT(key) DO UPDATE SET
              name_en=excluded.name_en, name_zh=excluded.name_zh, era=excluded.era,
              rulebook_variant=excluded.rulebook_variant, credit_min=excluded.credit_min,
              credit_max=excluded.credit_max, skill_points_json=excluded.skill_points_json,
              slots_json=excluded.slots_json, keeper_note_zh=excluded.keeper_note_zh,
              verified=excluded.verified, issues_json=excluded.issues_json, retired=0,
              aliases_json=excluded.aliases_json,
              updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
            WHERE occupations.source = 'builtin'
            """,
            (o["key"], o["name_en"], o.get("name_zh"), o.get("era"), int(bool(o.get("rulebook_variant"))),
             o["credit_rating"][0], o["credit_rating"][1], json.dumps(o["skill_points"]),
             json.dumps(o["slots"], ensure_ascii=False), o.get("keeper_note_zh"), int(bool(o.get("verified"))),
             json.dumps(o.get("issues", []), ensure_ascii=False),
             json.dumps([str(a) for a in o.get("aliases", [])], ensure_ascii=False)),
        )
    return keys


# --- queries ---------------------------------------------------------------------

def get(conn: sqlite3.Connection, occupation_id: int) -> Optional[Occupation]:
    r = conn.execute("SELECT * FROM occupations WHERE occupation_id=?", (int(occupation_id),)).fetchone()
    return _row_to_occupation(r) if r else None


def visible_to(occ: Occupation, user_id: object) -> bool:
    return occ.source == "builtin" or occ.owner_user_id == str(user_id)


def _is_pulp_ruleset(ruleset: Optional[str]) -> bool:
    return normalize(ruleset) == PULP


def offered(occ: Occupation, ruleset: Optional[str] = None) -> bool:
    """Pulp-era entries are offered to Pulp heroes only; a Pulp hero may take any occupation
    (docs/PULP.md 1.11). None means standard 7e."""
    return occ.era != PULP_ERA or _is_pulp_ruleset(ruleset)


def _alias_like(q: str) -> str:
    """The search text as it reads inside aliases_json: JSON escapes a quote and a backslash; LIKE's own
    wildcards are left as they are, as for the names."""
    return json.dumps(q, ensure_ascii=False)[1:-1]


_ONE = ("(lower(name_en) LIKE '%' || ? || '%' OR name_zh LIKE '%' || ? || '%' OR key LIKE '%' || ? || '%' "
        "OR lower(aliases_json) LIKE '%' || ? || '%')")


def _match(query: str) -> Tuple[str, tuple]:
    """The WHERE clause for a search text and its parameters: the text as typed, or (two words or more) every word
    somewhere in the names, in any order ("investigator private", "police detective")."""
    q = (query or "").strip().lower()
    sql, params = f"(? = '' OR {_ONE})", [q, q, (query or "").strip(), q.replace(" ", "_"), _alias_like(q)]
    group = group_keys(q)
    if group:   # Include members whose names do not contain the heading, even in autocomplete.
        sql = f"({sql} OR key IN ({','.join('?' for _ in group)}))"
        params.extend(group)
    words = [w for w in re.findall(r"[^\W_]+", q) if len(w) > 1]
    if len(words) > 1:
        sql = f"({sql} OR ({' AND '.join(_ONE for _ in words)}))"
        for w in words:
            params += [w, w, w, _alias_like(w)]
    return sql, tuple(params)


def search(conn: sqlite3.Connection, user_id: object, query: str = "", limit: int = 25,
           offset: int = 0, ruleset: Optional[str] = None) -> List[Occupation]:
    """Built-in + the user's own homebrew, matching English/Chinese name or key.

    ``ruleset`` "pulp": Pulp-era entries first, then everything else; otherwise (None or
    "coc7e") Pulp-era entries are left out and the order is unchanged."""
    q = (query or "").strip().lower()
    pulp = _is_pulp_ruleset(ruleset)
    era_filter = "" if pulp else "AND era IS NOT ?"
    # an entry whose name is the text typed comes first ("Private Investigator" before the Agency Detective,
    # whose key is private_investigator)
    order = ("era IS ? DESC, lower(name_en) = ? DESC, source = 'builtin', lower(name_en)" if pulp
             else "lower(name_en) = ? DESC, source = 'builtin', lower(name_en)")
    match_sql, match_params = _match(query)
    rows = conn.execute(
        f"""
        SELECT * FROM occupations
        WHERE retired = 0 AND (source = 'builtin' OR owner_user_id = ?) {era_filter}
          AND {match_sql}
        ORDER BY {order}
        LIMIT ? OFFSET ?
        """,
        (str(user_id), *(() if pulp else (PULP_ERA,)), *match_params,
         *((PULP_ERA,) if pulp else ()), q, int(limit), int(offset)),
    ).fetchall()
    return [_row_to_occupation(r) for r in rows]


def for_investigator(conn, inv, channel_id, query, *, limit=None):
    """Resolve one card or search up to limit entries, preferring the draft's own catalogue."""
    from cocbot.campaigns.creation import pulp_occupation_fallback

    def lookup(ruleset):
        if limit is None:
            return find(conn, inv.owner_user_id, query, ruleset=ruleset)
        return search(conn, inv.owner_user_id, query, limit, ruleset=ruleset)

    found = lookup(inv.ruleset)
    if not found and pulp_occupation_fallback(conn, inv, channel_id):
        return lookup(PULP)
    return found


def count_visible(conn: sqlite3.Connection, user_id: object, query: str = "", ruleset: Optional[str] = None) -> int:
    pulp = _is_pulp_ruleset(ruleset)
    era_filter = "" if pulp else "AND era IS NOT ?"
    match_sql, match_params = _match(query)
    return int(conn.execute(
        f"""
        SELECT COUNT(*) FROM occupations
        WHERE retired = 0 AND (source = 'builtin' OR owner_user_id = ?) {era_filter}
          AND {match_sql}
        """,
        (str(user_id), *(() if pulp else (PULP_ERA,)), *match_params),
    ).fetchone()[0])


def find(conn: sqlite3.Connection, user_id: object, ref: str, ruleset: Optional[str] = None) -> Optional[Occupation]:
    """An id selects one card. A typed heading asks which card, even if one has that exact name.
    Other keys and exact names follow the ruleset's usual order (Pulp entries first for Pulp heroes)."""
    s = (ref or "").strip()
    if s.isdigit():
        occ = get(conn, int(s))
        return occ if occ and visible_to(occ, user_id) and not occ.retired and offered(occ, ruleset) else None
    every = search(conn, user_id, "", limit=1000, ruleset=ruleset)
    group = group_keys(s)
    if group and any(o.name_en.lower() == s.lower() for o in every):
        members = [o for o in every if o.key in group or o.name_en.lower() == s.lower()]
        if len(members) > 1:
            from cocbot.ui.creation_text import occupation_label
            options = {lang: ", ".join(f"**{occupation_label(o, lang)}**" for o in members[:15])
                       for lang in ("en", "zh")}
            raise NotFound(Msg("fx17a3_heading", ref=s[:60], options=options))
    for occ in every:
        if s.lower() in (occ.key, occ.name_en.lower()) or s == (occ.name_zh or ""):
            return occ
    # then a group's name (GROUPS) gives every entry of the group; then the books' other names;
    # then a part of an entry's name ("Explorer" for "Explorer (Classic)"). Two entries or more
    # at a step: the player is asked which (by full name), unless a Pulp hero's Pulp-era entries are fewer (they come
    # first, as in search)
    for matches in ([o for o in every if o.key in group],
                    [o for o in every if s.lower() in (a.lower() for a in o.aliases)],
                    [o for o in every if s.lower() in _name_parts(o.name_en)]):
        if _is_pulp_ruleset(ruleset) and any(o.era == PULP_ERA for o in matches):
            matches = [o for o in matches if o.era == PULP_ERA]
        if len(matches) == 1:
            return matches[0]
        if matches:
            raise NotFound(Msg("cs_k_occ_which", ref=s[:60], options=", ".join(f"**{o.name_en}**" for o in matches[:15])))   # the 11 criminals
    return None


# the books' occupation groups, one heading over several entries (Investigator Handbook pp. 70-93; Pulp
# Cthulhu pp. 24, 29: Actor and Gangster). A heading that is also an entry name asks which, including the exact
# entry. A menu selection by id always opens just that card.
GROUPS: Dict[str, Tuple[str, ...]] = {
    "actor": ("actor_film_actor", "actor_theater_actor", "pulp_actor_film", "pulp_actor_stage_and_radio"),
    "computer programmer/technician/hacker": ("programmer_electronic_engineer", "hacker"),
    "criminal": ("criminals_lone_criminals", "criminal_assassin", "criminals_bank_robbers", "criminals_thugs",
                 "criminal_thief", "criminal_fraudster", "criminal_stolen_goods_dealer", "criminal_forger",
                 "criminal_female_burglar_classic", "criminal_smuggler", "criminal_gangster"),
    "driver": ("driver_private_driver", "driver_driver", "driver_taxi_driver", "pulp_chauffeur", "pulp_get_away_driver"),
    "gangster": ("gangster_gangster_boss", "gangster_henchman", "pulp_gangster_boss", "pulp_gangster_underling"),
    "journalist": ("reporter_investigative_reporter", "reporter_correspondent", "pulp_investigative_journalist",
                   "pulp_reporter"),
    "laborer": ("worker_unskilled_laborer", "worker_lumberjack", "worker_miner"),
    "photographer": ("photographer", "photojournalist", "pulp_photographer"),
    "pilot": ("pilot", "aerobatic_pilot_classic", "pulp_aviator"),
    "police": ("police_detective", "police_patrol", "pulp_police_detective", "pulp_beat_cop"),
    "police detective/officer": ("police_detective", "police_patrol", "pulp_police_detective", "pulp_beat_cop"),
    "sailor": ("seafarers_civilian_ship_seafarers", "seafarers_warship_seafarers"),
    "white collar worker": ("white_collar_workers_clerks_supervisors",
                            "white_collar_workers_middle_and_senior_management_personnel"),
}


def group_keys(ref: str) -> Tuple[str, ...]:
    return GROUPS.get(" ".join(ref.lower().replace("-", " ").split()), ())


def _name_parts(name: str) -> Tuple[str, ...]:
    """The parts of an entry's English name, lower case ("Gangster-Gangster Boss" ->
    "gangster", "gangster boss"; "Explorer (Classic)" -> "explorer", "classic")."""
    return tuple(p.strip().lower() for p in re.split(r"[-/(),]", name or "") if p.strip())


# --- homebrew --------------------------------------------------------------------

def parse_formula_choice(text: str) -> Tuple[dict, ...]:
    """'EDU*4' or 'EDU*2+DEX*2' / 'EDU×2 + STR or DEX ×2' (player-entered)."""
    t = (text or "").upper().replace(" ", "").replace("×", "*").replace("OR", "/")
    if t in ("", "EDU*4", "EDU"):
        return ({"stats": ["EDU"], "mult": 4},)
    m = re.fullmatch(r"EDU\*2\+([A-Z/]+)\*2", t) or re.fullmatch(r"([A-Z/]+)", t)
    if not m:
        raise CatalogueError(Msg("hb_formula"))
    stats = sorted(set(m.group(1).split("/")))
    if not stats or not set(stats) <= set(STATS) or "EDU" in stats:
        raise CatalogueError(Msg("hb_formula_stat", stats=", ".join(s for s in STATS if s != "EDU")))
    return ({"stats": ["EDU"], "mult": 2}, {"stats": stats, "mult": 2})


def create_homebrew(conn: sqlite3.Connection, owner_user_id: object, name: str,
                    credit_min: int, credit_max: int, formula: Sequence[dict], commit: bool = True) -> Occupation:
    """A Keeper-agreed custom occupation: any 8 skills, chosen in the next step. ``commit`` False: the
    caller's transaction (CreationService.create_homebrew, which writes the investigator in it too)."""
    name = " ".join((name or "").split())
    if not name or len(name) > 64:
        raise CatalogueError(Msg("hb_name"))
    if not (0 <= credit_min <= credit_max <= 99):
        raise CatalogueError(Msg("hb_credit"))
    key = f"homebrew_{owner_user_id}_{re.sub(r'[^a-z0-9]+', '_', name.lower()).strip('_') or 'occupation'}"
    n = 1
    base = key
    while conn.execute("SELECT 1 FROM occupations WHERE key=?", (key,)).fetchone():
        n += 1
        key = f"{base}_{n}"
    slots = [{"kind": "any", "count": HOMEBREW_SKILL_COUNT, "options": [],
              "source_zh": "", "note": "custom occupation: any 8 skills agreed with your Keeper"}]
    with one_tx(conn) if commit else nullcontext():
        cur = conn.execute(
            """
            INSERT INTO occupations (key, source, owner_user_id, name_en, name_zh, credit_min, credit_max,
                                     skill_points_json, slots_json, issues_json)
            VALUES (?, 'homebrew', ?, ?, NULL, ?, ?, ?, ?, ?)
            """,
            (key, str(owner_user_id), name, credit_min, credit_max, json.dumps(list(formula)),
             json.dumps(slots), json.dumps(["homebrew: confirm with your Keeper"])),
        )
    return get(conn, cur.lastrowid)  # type: ignore[return-value]


__all__ = [
    "CATEGORY_OPTIONS", "CatalogueError", "NOT_SELECTABLE", "Occupation", "SlotDef",
    "count_visible", "create_homebrew", "find", "get", "group_keys", "offered", "parse_formula_choice", "search",
    "sync_all", "sync_builtin", "visible_to", "configured_pulp_catalogue_path",
]


def occupation_name(occ: Any, lang: str) -> str:
    en, zh = occ.name_en, (occ.name_zh or occ.name_en)
    if lang == "zh":
        return zh
    if lang == "both" and zh != en:
        return f"{en} / {zh}"
    return en
