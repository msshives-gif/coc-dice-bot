"""Bouts of madness for both rulesets, eligibility for a bout, the phobia and mania lists,
and the bout an investigator may still be in (docs/PULP.md "Sanity over a day", "Bouts of madness").

* Tables (data/pulp/tables.json): a Pulp campaign rolls Pulp Cthulhu's bout tables (pp. 75-76); a standard 7e campaign
  the Keeper Rulebook's (pp. 157, 159), kept as our own one-line summaries. The phobia and mania lists (Keeper Rulebook
  pp. 160-161) carry names in both languages and have short meanings in the message catalog.
* The bout record: a bout rolled for a participant (a loss post's bout buttons, Insane recall's Roll the bout, a
  Keeper's /pulp table bout naming them) is a "sanity_bout" campaign event (Insane recall's is its own "pulp_bout").
  The bot keeps no round clock: a bout is taken as possibly still running until the game day ends or the Keeper says
  it is over ("sanity_bout_over", ref_id: the bout event). While one may be running, a Sanity loss the Keeper enters
  asks whether the bout is over (no Sanity is lost during a bout, Keeper Rulebook p. 156): the Sanity loss form, and
  a loss typed with `/adjust`, `/keeper adjust` or the Keeper Console's Adjust form.
"""
from __future__ import annotations

import sqlite3
from functools import lru_cache
from typing import Optional, Tuple
from dataclasses import replace

from cocbot import event_kinds as ek
from cocbot.i18n import Msg, render
from cocbot.pulp import data
from cocbot.rulesets import PULP
from cocbot.errors import CharacterError
from cocbot.campaigns.adjust_parse import parse_adjust
from cocbot.campaigns.sanity_day import News, SHOCK_IDS, _int, _source, _start_point, shock_loss
from cocbot.campaigns.standing import refusal
from cocbot.campaigns.carried import CONDITION_HEADS, PHOBIA_HEADS
from cocbot.campaigns.records import resource_value
from cocbot.campaigns.service import CampaignService
from cocbot.combat_attacks import attack_case
from cocbot.event_kinds import SANITY_BOUT as BOUT_EVENT, SANITY_BOUT_OVER as BOUT_OVER, SANITY_INSANITY as INSANITY
from cocbot.rolls.push import _attack, _combat
from cocbot.rolls.rules import NO_DICE_SUBJECTS

BOUT_TABLES_PULP = ("bout_real_time", "bout_summary")
BOUT_TABLES_7E = ("bout_real_time_7e", "bout_summary_7e")
PICK_TABLES = {"phobia": "phobias", "mania": "manias"}      # a bout's new phobia or mania, rolled on its list
_BOUT_KINDS = (BOUT_EVENT, ek.PULP_BOUT)


def bout_tables(ruleset: Optional[str]) -> Tuple[str, str]:
    """The bout tables a campaign of this ruleset rolls on (real time, summary)."""
    return BOUT_TABLES_PULP if ruleset == PULP else BOUT_TABLES_7E


def is_bout_table(key: str) -> bool:
    return key in BOUT_TABLES_PULP or key in BOUT_TABLES_7E


def button_code(key: str) -> str:
    """The i18n code of a bout table's button (the 7e tables share Pulp's labels)."""
    return "nt_btn_" + key.replace("_7e", "")


def _raw_entry(table_key: str, entry) -> Optional[dict]:
    t = data._raw("tables.json")["tables"].get(table_key)
    if t is None:
        return None
    return next((e for e in t["entries"] if int(e["roll"][0]) == int(entry.low)), None)


def localized(table_key: str, entry, lang: str) -> Optional[Tuple[str, str, str]]:
    """(table name, entry name, summary) in the reader's language for a table that carries its Chinese; None for one
    that does not (English data only)."""
    t = data._raw("tables.json")["tables"].get(table_key)
    raw = _raw_entry(table_key, entry)
    if t is None or raw is None or "zh" not in raw:
        return None
    en = (t["name"], raw["name"], raw["summary"])
    zh = (t.get("name_zh") or t["name"], raw["zh"].get("name") or raw["name"], raw["zh"].get("summary", ""))
    if lang == "zh":
        return zh
    if lang == "both":
        return (f"{en[0]} / {zh[0]}", f"{en[1]} / {zh[1]}", "\n".join(s for s in (en[2], zh[2]) if s))
    return en


def pick_name(pick: str, entry, lang: str) -> str:
    """Store just the name. Conditions have a 40-character limit and can outlive a language change."""
    loc = localized(PICK_TABLES[pick], entry, lang)
    return loc[1] if loc is not None else entry.name


@lru_cache(maxsize=1)
def _pick_codes():
    codes = {}
    for kind, key in PICK_TABLES.items():
        for row in data._raw("tables.json")["tables"][key]["entries"]:
            for name in (row["name"], row["zh"]["name"]):
                codes[kind, name.casefold()] = f"fx18y_{key}_{row['roll'][0]}"
    codes["mania", "acromania"] = codes["mania", "acromania (heights)"]  # old conditions and History
    return codes


def explained_condition(label: str, lang: str) -> str:
    """Only expand a complete table name under its own heading. Leave a Keeper's notes intact."""
    for kind, heads in CONDITION_HEADS.items():
        for head in heads:
            if label.casefold().startswith(head):
                name = label[len(head):].lstrip(" :：-")
                code = _pick_codes().get((kind, name.casefold()))
                if code:
                    return render("fx18y_named", "zh" if lang == "zh" else "en", name=label,
                                  meaning=render(code, lang))
    return label


def triggers(conn, campaign_id, investigator_id, *, fighting=False) -> Tuple[str, ...]:
    """While insane only. Fighting or fleeing exempts phobias, not manias (K pp. 159, 162)."""
    if campaign_id is None or investigator_id is None:
        return ()
    conditions = CampaignService(conn).conditions(campaign_id, investigator_id)
    if not any(c.bot_key in ("temporary", "indefinite", "permanent") for c in conditions):
        return ()
    heads = CONDITION_HEADS["mania"] if fighting else PHOBIA_HEADS
    return tuple(" ".join(c.label.split()) for c in conditions
                 if c.state_key is None and c.bot_key is None and c.label.strip().lower().startswith(heads))


def trigger_names(labels, lang: str, room: int = 400) -> str:
    if not labels:
        return ""
    counts, names = [], []
    for kind in PICK_TABLES:
        group = [explained_condition(s, lang)[len(head):].lstrip(" :：-")
                 for s in labels for head in CONDITION_HEADS[kind] if s.lower().startswith(head)]
        if group:
            code = kind if len(group) == 1 else PICK_TABLES[kind]
            counts.append(render("fx17d2_" + code, lang, n=len(group)))
            names.extend(s for s in group if s)
    text = ", ".join(counts) + (" · " + ", ".join(names) if names else "")
    return text if len(text) <= room else text[:room - 1] + "…"


def trigger_line(conn, lang: str, *rolls, room: int = 1024) -> str:
    """One Keeper ruling per post, even on a combined check or a two-sided comparison."""
    lang = "en" if lang == "both" else lang
    groups = []
    combat_pair = len(rolls) == 2 and attack_case(conn, *rolls)[0] is not None
    for roll in rolls:
        if roll.campaign_id is None or roll.investigator_id is None:
            continue
        if roll.subject_kind not in ("skill", "characteristic") or str(roll.subject_key).upper() in NO_DICE_SUBJECTS:
            continue
        second = roll.combined
        if second and second.key.upper() in NO_DICE_SUBJECTS:
            continue
        fighting = combat_pair or _combat(conn, roll) or _attack(conn, roll)
        if second and not fighting:
            fighting = _combat(conn, replace(roll, subject_kind=second.kind, subject_key=second.key))
        held = triggers(conn, roll.campaign_id, roll.investigator_id, fighting=fighting)
        if held:
            who = f"{roll.investigator_name} · " if len(rolls) > 1 else ""
            groups.append((who, held))
    if not groups:
        return ""
    space = room - len(render("fx17d2_trigger", lang, held="")) - len(" / ".join(who for who, _ in groups))
    if space < 24 * len(groups):
        return ""
    names = [who + trigger_names(held, lang, space // len(groups)) for who, held in groups]
    return render("fx17d2_trigger", lang, held=" / ".join(names))


# --- the bout an investigator may still be in ------------------------------------------------------------------

def log_bout(svc, actor_id: object, campaign_id: int, investigator_id: int, table_key: str, entry_name: str,
             ref_id: Optional[int] = None) -> int:
    """Record a bout rolled for a participant (inside the caller's transaction, or committed by the caller). ref_id:
    the loss (or reverted change) whose insanity the bout is for, so one horror gets one bout whichever
    post's buttons are pressed."""
    return svc._log(campaign_id, actor_id, BOUT_EVENT, investigator_id, "bout", None, f"{table_key}: {entry_name}",
                    ref_id=None if ref_id is None else int(ref_id))


def bout_rolled(conn: sqlite3.Connection, loss_event: Optional[int]) -> bool:
    """A bout was rolled already for this loss (log_bout's ref_id)."""
    if loss_event is None:
        return False
    return conn.execute(f"SELECT 1 FROM campaign_events WHERE kind=:kind AND ref_id IN ({SHOCK_IDS})",
                        dict(kind=BOUT_EVENT, first=_source(conn, loss_event))).fetchone() is not None


def bout_refusal(conn: sqlite3.Connection, news: "News", insanity_event: Optional[int] = None) -> Optional[Msg]:
    """Why a loss post's bout buttons no longer act (loss_bout_refusal for the post's loss). None: they act."""
    return loss_bout_refusal(conn, news.campaign_id, news.investigator_id, news.event_id, news.name, insanity_event)


def loss_bout_refusal(conn: sqlite3.Connection, campaign_id: int, investigator_id: int, loss_event: int, name: str,
                      insanity_event: Optional[int] = None) -> Optional[Msg]:
    """Why a bout button kept for one loss (or for the reverted change that set an insanity again) no longer acts, read
    from the present state: the loss was reverted or nothing is left of it; a bout was rolled for it already
    (one horror, one bout, whichever post carried the buttons); or the hero holds no insanity from that loss at the
    press, nor one held before it (the "already insane" bout). None: they act."""
    # an ended campaign, a hero gone
    closed = refusal(conn, campaign_id, investigator_id)
    if closed is not None:
        return closed
    r = conn.execute("SELECT old_value, new_value FROM campaign_events WHERE event_id=?", (int(loss_event),)).fetchone()
    is_loss = r is not None and r[0] is not None and r[1] is not None and (_int(r[1]) or 0) < (_int(r[0]) or 0)
    if is_loss and shock_loss(conn, loss_event) <= 0:
        return Msg("fx_y_bout_reverted", name=name)
    if bout_rolled(conn, loss_event):
        return Msg("fx13s_bout_rolled", name=name)
    if conn.execute(                                    # an insanity from this loss, or one held before it, still held
            "SELECT 1 FROM campaign_conditions c JOIN campaign_events e ON e.kind=? AND e.old_value = "
            "CAST(c.condition_id AS TEXT) WHERE c.campaign_id=? AND c.investigator_id=? AND c.removed_at IS NULL AND "
            "c.bot_key IN ('indefinite', 'temporary', 'permanent') AND (IFNULL(e.ref_id, 0)=? OR e.event_id<?)",
            (INSANITY, int(campaign_id), int(investigator_id), int(loss_event), int(loss_event))).fetchone() is None:
        return Msg("fx_y_bout_gone" if insanity_event is not None else "fx2_bout_not_insane", name=name)
    return None


def claim_bout(conn: sqlite3.Connection, actor_id: object, campaign_id: int, investigator_id: int, table_key: str,
               entry_name: str, ref_id: Optional[int] = None) -> bool:
    """The bout of a loss's buttons recorded before its post goes out, under the write lock, so that two
    presses on the loss's posts (its own, its INT roll's) cannot both roll one: False, a bout was recorded for this
    loss already (nothing written)."""
    svc = CampaignService(conn)
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        if bout_rolled(conn, ref_id):
            conn.rollback()
            return False
        log_bout(svc, actor_id, int(campaign_id), int(investigator_id), table_key, entry_name, ref_id)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return True


def record_bout(conn: sqlite3.Connection, actor_id: object, campaign_id: Optional[int], investigator_id: Optional[int],
                table_key: str, entry_name: str, ref_id: Optional[int] = None) -> None:
    """log_bout in a transaction of its own (a bout's post is out already: a failure here loses only the reminder)."""
    if campaign_id is None or investigator_id is None:
        return
    svc = CampaignService(conn)
    if conn.in_transaction:
        conn.commit()
    log_bout(svc, actor_id, int(campaign_id), int(investigator_id), table_key, entry_name, ref_id)
    conn.commit()


def bout_result(stored: str) -> str:
    """Explain a bout in History and when asking if it ended. Insane Recall logs the title instead of the key."""
    title, _, name = stored.rpartition(": ")
    tables = data.tables()
    for key in BOUT_TABLES_PULP + BOUT_TABLES_7E:
        table = tables[key]
        if title not in (key, table.name):
            continue
        entry = next((e for e in table.entries if e.name == name), None)
        if entry is None:
            break
        zh = localized(key, entry, "zh")
        if zh:
            return Msg("fx18y_bout", table={"en": table.name, "zh": zh[0]}, entry={"en": name, "zh": zh[1]},
                       summary={"en": entry.summary, "zh": zh[2]})
        summary = entry.summary
        if name == "Amnesia":  # The event doesn't say whether the hero had talents to lose.
            summary = Msg("fx18y_amnesia")
        elif key == "bout_summary" and name == "Battered":
            summary = Msg("fx17c2_battered_summary")
        return Msg("fx18y_bout", table=table.name, entry=name, summary=summary)
    return stored


def open_bout(conn: sqlite3.Connection, campaign_id: int, investigator_id: int,
              before: Optional[int] = None) -> Optional[Tuple[int, str]]:
    """(event id, what was rolled) of the latest bout rolled for the participant in their game day now (before the
    event 'before', when given) that the Keeper has not said is over; None: none may be running."""
    start = _start_point(conn, campaign_id, investigator_id)
    marks = ",".join("?" for _ in _BOUT_KINDS)
    sql = ("SELECT event_id, new_value FROM campaign_events WHERE campaign_id=? AND investigator_id=? "
           f"AND kind IN ({marks}) AND event_id>?")
    args: list = [int(campaign_id), int(investigator_id), *_BOUT_KINDS, start]
    if before is not None:
        sql += " AND event_id<?"
        args.append(int(before))
    r = conn.execute(sql + " ORDER BY event_id DESC LIMIT 1", args).fetchone()
    if r is None:
        return None
    over = conn.execute("SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=?", (BOUT_OVER, int(r[0]))).fetchone()
    if over is not None:
        return None
    return int(r[0]), bout_result(str(r[1] or ""))


def typed_loss_bout(conn: sqlite3.Connection, campaign_id: int, investigator_id: int,
                    typed: object) -> Optional[Tuple[int, str]]:
    """A Sanity loss typed with `/adjust` or `/keeper adjust` (`san:-3`, or a total below the current
    value) asks the Sanity loss form's bout question before anything is written: open_bout of the participant, read
    now. None: the text is no loss (or one the writer refuses anyway), or no bout may be running."""
    text = str(typed or "").strip()
    if not text:
        return None
    svc = CampaignService(conn)
    p = svc._participant(int(campaign_id), int(investigator_id))
    if p is None or p.status != "active":
        return None
    current = resource_value(svc._view(p), "san")
    if current is None:
        return None
    try:
        target = parse_adjust({"san": text}, {"san": current}).get("san")
    except CharacterError:
        return None
    if target is None or max(0, int(target)) >= int(current):
        return None
    return open_bout(conn, campaign_id, investigator_id)


def end_bout(conn: sqlite3.Connection, actor_id: object, campaign_id: int, investigator_id: int, bout_event: int) -> bool:
    """The Keeper says the bout is over: recorded once (False: it was already)."""
    svc = CampaignService(conn)
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        svc.require_keeper(actor_id, campaign_id)
        if conn.execute("SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=?",
                        (BOUT_OVER, int(bout_event))).fetchone() is not None:
            conn.rollback()
            return False
        svc._log(campaign_id, actor_id, BOUT_OVER, investigator_id, "bout", None, None, ref_id=int(bout_event))
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return True


__all__ = ["BOUT_TABLES_7E", "BOUT_TABLES_PULP", "PICK_TABLES", "bout_rolled", "bout_tables",
           "bout_refusal", "loss_bout_refusal",
           "bout_result", "button_code", "claim_bout", "end_bout", "explained_condition", "is_bout_table", "localized",
           "log_bout", "open_bout", "pick_name",
           "record_bout", "trigger_line", "trigger_names", "triggers", "typed_loss_bout"]
