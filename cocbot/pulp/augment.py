"""Batch 15 J-3: Insane skill augmentation on a roll (Pulp Cthulhu pp. 78-79; docs/PULP.md "Talents in play").

A hero holding the insane talent declares an augmented use with `/check declare:` (the talent's "roll" part, on the
skill the player and the Keeper agreed). The one roll is compared with a fifth of the skill and with the hero's Cthulhu
Mythos: neither, one of them (a partial or flawed result) or both (the goal); what the goal becomes is the Keeper's.
A hero who is not insane at that moment loses 1 Sanity for the use, written once through `/adjust`'s writer in a
campaign (insane: a campaign insanity mark held, temporary, indefinite or permanent); one who is insane loses none.
Ours: outside a campaign the bot holds no insanity marks, so it writes nothing and the post says what a sane hero
loses; a push is the same use (no second point); a failed pushed augmented roll reminds the Keeper of the further loss
the book gives, which the Keeper enters.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from cocbot.i18n import render

TALENT, PART = "insane_skill_augmentation", "roll"
SAN_EVENT = "pulp_augment_san"      # ref_id: the augmented roll; field "san"; old/new: SAN; new_value "insane": none lost
LOST, INSANE = "lost", "insane"
_INSANITY_KEYS = ("indefinite", "temporary", "permanent")


def first_id(roll) -> int:
    """The roll an augmented use was declared on: a pushed roll's first roll, else the roll itself."""
    from cocbot.pulp.judged import first_of
    return first_of(roll)


def declared(conn, roll) -> bool:
    """Whether an augmented use was declared on the roll (or on the roll it pushes, or one it replaces)."""
    if roll is None or getattr(roll, "subject_kind", None) != "skill":
        return False
    from cocbot.pulp.roll_talents import chain_rows
    return any(t.talent_key == TALENT and t.part_id == PART and t.how == "declared"
               for t in chain_rows(conn, first_id(roll)))


@dataclass(frozen=True)
class Reading:
    number: int
    fifth: int
    mythos: int
    met_fifth: bool
    met_mythos: bool

    @property
    def outcome(self) -> str:
        """none, partial (one of the two) or full (both)."""
        n = int(self.met_fifth) + int(self.met_mythos)
        return "full" if n == 2 else "partial" if n == 1 else "none"


def snapshot(conn, roll_id: int) -> None:
    """Inside the declaration transaction, before any consequence of this roll."""
    conn.execute("INSERT INTO augmented_rolls(roll_id, mythos) "
                 "SELECT r.roll_id, COALESCE(s.value, 0) FROM rolls r LEFT JOIN investigator_skills s "
                 "ON s.investigator_id=r.investigator_id AND s.skill_key='cthulhu_mythos' "
                 "AND s.specialization='' WHERE r.roll_id=?", (roll_id,))


def reading(conn, roll) -> Optional[Reading]:
    """Judge the current dice against the two values at declaration."""
    if roll is None or getattr(roll, "subject_kind", None) != "skill":
        return None
    from cocbot.pulp.roll_talents import chain
    root = chain(conn, roll.id)[0]
    row = conn.execute("SELECT mythos FROM augmented_rolls WHERE roll_id=?", (root,)).fetchone()
    if row is None:
        return None
    number, fifth, mythos = int(roll.effective), int(roll.target) // 5, int(row[0])
    return Reading(number, fifth, mythos, number <= fifth, mythos > 0 and number <= mythos)


def failed(conn, roll) -> Optional[bool]:
    """Fix FX15C, C-5 (Pulp Cthulhu pp. 78-79): on a declared augmented use the roll fails when neither number is met
    (whatever the skill's own result), and succeeds when one or both are; None: no augmented use declared. Push and
    the pushed failure's reminder follow this; the improvement tick follows the skill's own result (the book is silent
    on it: the bot's reading)."""
    r = reading(conn, roll)
    return None if r is None else r.outcome == "none"


def succeeded(conn, roll) -> bool:
    """Batch 16 S-1: whether the roll succeeded for everything that follows it (Push, Heal, the fatal choice of a
    failed pushed First Aid on the dying, Treat, Roll damage): on a declared augmented use its own result (one or both
    numbers met), otherwise the skill's own. The one place these offers ask; the improvement tick does not (failed)."""
    aug = failed(conn, roll)
    return bool(roll.met) if aug is None else not aug


# fix FX15C, C-5: Luck on an augmented use buys the roll down to the fifth of the skill, the Cthulhu Mythos, or the lower
# of the two (both met); the option's key in place of a difficulty
LUCK_FIFTH, LUCK_MYTHOS, LUCK_BOTH = "aug_fifth", "aug_mythos", "aug_both"
LUCK_KEYS = (LUCK_FIFTH, LUCK_MYTHOS, LUCK_BOTH)


def luck_numbers(conn, roll):
    """(a fifth of the skill, Cthulhu Mythos) Luck on a declared augmented use is priced against; None: not one."""
    r = reading(conn, roll)
    return None if r is None else (r.fifth, r.mythos)


def _insane(conn, campaign_id: int, investigator_id: int) -> bool:
    marks = ",".join("?" * len(_INSANITY_KEYS))
    return conn.execute(f"SELECT 1 FROM campaign_conditions WHERE campaign_id=? AND investigator_id=? AND bot_key IN "
                        f"({marks}) AND removed_at IS NULL", (int(campaign_id), int(investigator_id),
                                                              *_INSANITY_KEYS)).fetchone() is not None


def settled(conn, roll_id: int):
    """(old SAN, new SAN, how) recorded for the augmented roll, or None."""
    r = conn.execute("SELECT old_value, new_value FROM campaign_events WHERE kind=? AND ref_id=? ORDER BY event_id "
                     "LIMIT 1", (SAN_EVENT, int(roll_id))).fetchone()
    if r is None:
        return None
    return (r[0], r[1], INSANE if r[1] == INSANE else LOST)


def settle(conn, roll, actor_id: object):
    """After an augmented roll is stored (apps/discord_bot/roll_views.run_check): in a campaign, a hero not insane now
    loses 1 Sanity through `/adjust`'s writer (logged, revertible, the day's Sanity read as for any loss); an insane one
    loses none, recorded. Once per roll; a pushed roll is not settled again. Returns the writer's QuickResult when SAN
    was written (its san_event: for the day's Sanity lines), else None."""
    if roll is None or roll.campaign_id is None or roll.investigator_id is None or roll.attempt != "original":
        return None
    if not declared(conn, roll) or settled(conn, roll.id) is not None:
        return None
    from cocbot.campaigns.quick_adjust import quick_adjust
    from cocbot.characters.service import InvalidState
    from cocbot.i18n import Msg
    cid, iid = int(roll.campaign_id), int(roll.investigator_id)
    if _insane(conn, cid, iid):
        from cocbot.campaigns.service import CampaignService
        svc = CampaignService(conn)
        if conn.in_transaction:
            conn.commit()
        conn.execute("BEGIN IMMEDIATE")
        try:
            if settled(conn, roll.id) is None:
                svc._log(cid, actor_id, SAN_EVENT, iid, "san", None, INSANE, ref_id=int(roll.id))
        except Exception:
            conn.rollback()
            raise
        conn.commit()
        return None

    def resolve(svc):
        if settled(svc.conn, roll.id) is not None:
            raise InvalidState(Msg("nb_used"))
        camp, p = svc._campaign(cid), svc._participant(cid, iid)
        if camp is None or p is None or p.status != "active":
            raise InvalidState(Msg("not_in_campaign"))
        return camp, svc._view(p)

    def after(svc, camp, inv, changes) -> None:
        c = next((c for c in changes if c.field == "san"), None)
        now = inv.san if c is None else None    # fix FX16N, N-2: Mythos Hardened halved the point to nothing
        svc._log(cid, actor_id, SAN_EVENT, iid, "san", now if c is None else c.old, now if c is None else c.new,
                 ref_id=int(roll.id))

    return quick_adjust(conn, actor_id, resolve, {"san": "-1"},      # fix FX16N, N-2: the bot's own loss (halvable)
                        reason=render("b15j_aug_reason", "en", id=int(roll.id))[:200], after=after, rolled=True)


def san_line(conn, roll) -> Optional[int]:
    """The Sanity line (campaign event) the augmented use wrote, for the day's Sanity reading; None: none written."""
    if roll is None or roll.campaign_id is None:
        return None
    ev = conn.execute("SELECT event_id, old_value, new_value FROM campaign_events WHERE kind=? AND ref_id=? AND "
                      "new_value IS NOT ? ORDER BY event_id LIMIT 1", (SAN_EVENT, int(roll.id), INSANE)).fetchone()
    if ev is None or ev[1] is None or ev[1] == ev[2]:    # fix FX16N, N-2: nothing written (halved to nothing)
        return None
    r = conn.execute("SELECT MAX(event_id) FROM campaign_events WHERE kind='resource' AND field='san' AND "
                     "investigator_id=? AND event_id < ?", (int(roll.investigator_id), int(ev[0]))).fetchone()
    return None if r is None or r[0] is None else int(r[0])


def lines(conn, roll, lang: str) -> List[str]:
    """What the roll's message says about an augmented use: the two comparisons and what they mean, the Sanity the use
    cost, and on a failed pushed augmented roll the Keeper's reminder."""
    r = reading(conn, roll)
    if r is None:
        return []
    met = {True: render("b15j_aug_met", lang), False: render("b15j_aug_not_met", lang)}
    out = [render("b15j_aug_line", lang, number=f"{r.number:02d}", fifth=r.fifth, mythos=r.mythos,
                  fifth_met=met[r.met_fifth], mythos_met=met[r.met_mythos]),
           render(f"b15j_aug_{r.outcome}", lang)]
    name = getattr(roll, "investigator_name", None) or "?"
    s = settled(conn, first_id(roll))
    if s is not None and s[2] == INSANE:
        out.append(render("b15j_aug_san_insane", lang, name=name))
    elif s is not None and s[0] is not None and str(s[0]) == str(s[1]):     # fix FX16N, N-2: halved to nothing
        out.append(render("b16n_hardened_halved", lang, name=name, rolled=1, loss=0))
    elif s is not None:
        out.append(render("b15j_aug_san_lost", lang, name=name, old=s[0], new=s[1]))
    elif roll.campaign_id is None:
        out.append(render("b15j_aug_san_outside", lang, name=name))
    if roll.attempt == "pushed":
        out.append(render("b15j_aug_pushed", lang))
        if r.outcome == "none" and not roll.replaced_by:
            from cocbot.pulp.insane_failures import current
            from cocbot.ui.pulp_text import data_lang
            failure = current(conn, roll)
            if failure:
                out.append(render("fx17d2_aug", data_lang(lang), name=name, n=failure.result["total"]))
            else:  # pre-146 roll without stored dice
                out.append(render("b15j_aug_pushed_failed", lang, name=name))
    return out


__all__ = ["INSANE", "LOST", "LUCK_BOTH", "LUCK_FIFTH", "LUCK_KEYS", "LUCK_MYTHOS", "PART", "Reading", "SAN_EVENT",
           "TALENT", "declared", "failed", "succeeded", "first_id", "lines", "luck_numbers", "reading", "settle", "settled"]
