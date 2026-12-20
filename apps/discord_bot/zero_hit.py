"""Keeper Rulebook p. 120. One ruling for all hits at zero in an application."""
import json

import discord

from cocbot.campaigns.quick_adjust import check_resources
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import CharacterError, InvalidState, InvestigatorService, refuse_if_playing, touch
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, label, localize, render
from cocbot.pulp import states, states_std
from cocbot.pulp.one_tx import one_tx
from cocbot.rulesets import PULP
from cocbot.ui.keeper_text import parse_adjust


def stamp(conn, cid, iid):
    """Also invalidates a question if HP went up and came back down."""
    return conn.execute(
        "SELECT MAX(event_id) FROM campaign_events WHERE campaign_id=? AND investigator_id=? AND "
        "(field IN ('hp','hit','condition') OR kind='join')", (cid, iid)).fetchone()[0]


def typed_hits(conn, cid, inv, raw, short=0):
    if inv.hp is None or CampaignService(conn).channel_rules(cid)[1].ruleset == PULP:
        return []
    hp = inv.hp
    hits = []
    dead = states.DEAD in states.held(conn, cid, inv.id)
    if (raw.get("hp") or "").strip():
        target = parse_adjust({"hp": raw["hp"]}, {"hp": hp})["hp"]
        if dead and target < hp:
            raise InvalidState(Msg("fx18f1_dead", name=inv.name))
        from cocbot.campaigns.service import resource_max
        maximum = resource_max(inv, "hp")
        if hp > 0 and maximum is not None and hp - target > maximum:
            return []  # outright death, including before a magic-point shortfall
        if hp == 0 and target < 0:
            hits.append((None, -target))
        hp = max(0, target)
    if short and hp == 0:
        if dead:
            raise InvalidState(Msg("fx18f1_dead", name=inv.name))
        hits.append((None, short))
    return hits


class ZeroChoice(discord.ui.View):
    def __init__(self, db, lang, inv, cid, request, hits, seen, write=None, post=None, *, private=False,
                 validate=None):
        super().__init__(timeout=900)
        self.db, self.lang, self.inv, self.cid = db, lang, inv, cid
        self.request, self.hits, self.seen = str(request), hits, seen
        self.write, self.post, self.private = write, post, private
        self.validate = validate
        self.used = False
        self.ignore.label = label("fx18w_ignore_btn", lang, 80)
        self.kill.label = label("fx18w_kill_btn", lang, 80)

    def prompt(self):
        source = self.hits[0][0]
        n = sum(amount for _, amount in self.hits)
        who = render("fx18w_keeper" if self.cid else "fx18w_owner", self.lang)
        question = render("fx18f1_group" if len(self.hits) > 1 else "fx18w_zero", self.lang,
                          name=self.inv.name, n=n, who=who, count=len(self.hits))
        return "\n".join(filter(None, (source, question)))

    @discord.ui.button(style=discord.ButtonStyle.primary)
    async def ignore(self, interaction, button):
        await self.choose(interaction, False)

    @discord.ui.button(style=discord.ButtonStyle.danger)
    async def kill(self, interaction, button):
        await self.choose(interaction, True)

    async def choose(self, it, kill):
        actor, iid, cid = it.user.id, self.inv.id, self.cid
        # Preserve each hit's receipt for History. Only the first can kill.
        answers = [(amount, kill and i == 0, actor) for i, (_, amount) in enumerate(self.hits)]
        try:
            with get_conn(self.db) as db, one_tx(db) as tx:
                if self.used:
                    raise InvalidState(Msg("nb_used"))
                if cid:
                    svc = CampaignService(tx)
                    live = svc.entry(actor, cid, iid).investigator
                    if self.validate:
                        self.validate(tx, live)
                    else:
                        check_resources(live, {"hp": self.inv.hp})
                    if (live.owner_user_id != self.inv.owner_user_id
                            or svc.channel_rules(cid)[1].ruleset == PULP or stamp(tx, cid, iid) != self.seen):
                        raise InvalidState(Msg("pulp_changed"))
                if not tx.execute("INSERT OR IGNORE INTO zero_hit_answers "
                                  "(request_id,investigator_id,campaign_id,actor_user_id,answers) VALUES (?,?,?,?,?)",
                                  (self.request, iid, cid, str(actor), json.dumps(answers))).rowcount:
                    raise InvalidState(Msg("nb_used"))
                if cid:
                    with states_std.rulings(tx, cid, iid, answers):
                        result = self.write(tx)
                else:
                    personal_answer(tx, actor, self.inv, self.request, kill)
        except CharacterError as exc:
            await it.response.send_message(localize(exc.args[0], self.lang), ephemeral=True)
            return
        self.used = True
        self.stop()
        note = render("fx18w_kill" if kill else "fx18w_ignore", self.lang,
                      n=answers[0][0] if kill else sum(a[0] for a in answers))
        if cid:
            await self.post(it, result, note)
        else:
            await it.response.send_message(f"**{self.inv.name}** · {note}", ephemeral=True,
                                           view=PersonalUndo(self))


def personal_offer(conn, ctx, it, raw):
    """Outside campaigns the sheet editor takes totals only. Accept a relative hit here."""
    if not raw.get("hp") or any(raw.get(k) for k in ("mp", "luck", "san")):
        return None
    inv = InvestigatorService(conn).active(it.user.id, it.guild_id)
    if not inv or inv.is_pulp or inv.hp != 0 or inv.is_archived or inv.status == "draft":
        return None
    target = parse_adjust({"hp": raw["hp"]}, {"hp": 0}).get("hp", 0)
    if target >= 0:
        return None
    refuse_if_playing(conn, inv)
    if conn.execute("SELECT 1 FROM carried_marks WHERE investigator_id=? AND state_key='dead'", (inv.id,)).fetchone():
        raise InvalidState(Msg("fx18f1_dead", name=inv.name))
    return ZeroChoice(ctx.db_path, ctx.lang, inv, None, it.id, [(None, -target)], inv.rev, private=True)


def personal_answer(tx, actor, inv, request, kill):
    live = InvestigatorService(tx).get(actor, inv.id, include_archived=False)
    refuse_if_playing(tx, live)
    check_resources(live, {"hp": inv.hp})
    if live.is_pulp:
        raise InvalidState(Msg("pulp_changed"))
    touch(tx, live.id, inv.rev)
    if kill:
        rows = tx.execute("SELECT from_campaign_id,label,state_key,bot_key,detail FROM carried_marks "
                          "WHERE investigator_id=? AND state_key IN ('dying','stabilised','dead')", (inv.id,)).fetchall()
        if any(row[2] == states.DEAD for row in rows):
            return
        tx.execute("DELETE FROM carried_marks WHERE investigator_id=? AND state_key IN ('dying','stabilised')",
                   (inv.id,))
        mark = tx.execute("INSERT INTO carried_marks(investigator_id,label,state_key) VALUES (?,?,'dead')",
                          (inv.id, states.LABELS[states.DEAD])).lastrowid
        tx.execute("UPDATE zero_hit_answers SET previous_marks=?,death_mark=? WHERE request_id=?",
                   (json.dumps([tuple(row) for row in rows]), mark, request))


class PersonalUndo(discord.ui.View):
    def __init__(self, choice):
        super().__init__(timeout=900)
        self.choice = choice
        self.undo.label = label("fx18w_undo", choice.lang, 80)

    @discord.ui.button(style=discord.ButtonStyle.secondary)
    async def undo(self, it, button):
        choice = self.choice
        iid = choice.inv.id
        try:
            with get_conn(choice.db) as db, one_tx(db) as tx:
                live = InvestigatorService(tx).get(it.user.id, iid, include_archived=False)
                refuse_if_playing(tx, live)
                touch(tx, iid, choice.seen + 1)
                row = tx.execute("SELECT death_mark,previous_marks FROM zero_hit_answers WHERE request_id=? "
                                 "AND investigator_id=? AND undone=0", (choice.request, iid)).fetchone()
                if not row:
                    raise InvalidState(Msg("nb_used"))
                if row[0]:
                    if not tx.execute("DELETE FROM carried_marks WHERE investigator_id=? AND mark_id=?",
                                      (iid, row[0])).rowcount:
                        raise InvalidState(Msg("pulp_changed"))
                    for mark in json.loads(row[1]):
                        tx.execute("INSERT INTO carried_marks(investigator_id,from_campaign_id,label,state_key,"
                                   "bot_key,detail) VALUES (?,?,?,?,?,?)", (iid, *mark))
                tx.execute("UPDATE zero_hit_answers SET undone=1 WHERE request_id=?", (choice.request,))
        except CharacterError as exc:
            await it.response.send_message(localize(exc.args[0], choice.lang), ephemeral=True)
            return
        await it.response.edit_message(content=render("fx18w_undone", choice.lang), view=None)

