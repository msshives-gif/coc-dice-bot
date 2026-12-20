"""Keeper Rulebook p. 120. One ruling for all hits at zero in an application."""
import json

import discord

from apps.discord_bot import announcer

from apps.discord_bot.questions import Question, QuestionView, QuestionModal

from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import CharacterError, InvalidState, InvestigatorService, refuse_if_playing, touch
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, label, localize, render
from cocbot.pulp import states_std
from cocbot.pulp.one_tx import one_tx
from cocbot.rulesets import PULP
from cocbot.ui.keeper_text import parse_adjust


def stamp(conn, cid, iid):
    """Also invalidates a question if HP went up and came back down."""
    return conn.execute(
        "SELECT MAX(event_id) FROM campaign_events WHERE campaign_id=? AND investigator_id=? AND "
        "(field IN ('hp','hit','condition') OR kind='join')", (cid, iid)).fetchone()[0]


class ZeroChoice(QuestionView):
    def __init__(self, db, lang, inv, cid, request, hits, seen, write=None, post=None, *, private=False,
                 validate=None, source="typed", projected=False):
        super().__init__(timeout=900)
        self.db, self.lang, self.inv, self.cid = db, lang, inv, cid
        self.projected = projected
        self.request, self.hits, self.seen = str(request), hits, seen
        self.write, self.post, self.private = write, post, private
        self.validate, self.source = validate, source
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
        hits = self.hits
        try:
            with self.answering(it, "kill" if kill else "ignore") as tx:
                if cid:
                    svc = CampaignService(tx)
                    live = svc.entry(actor, cid, iid).investigator
                    if self.validate:
                        hits = self.validate(tx, live)
                    if (live.owner_user_id != self.inv.owner_user_id
                            or svc.channel_rules(cid)[1].ruleset == PULP):
                        raise InvalidState(Msg("pulp_changed"))
                    if not self.projected and stamp(tx, cid, iid) != self.seen:
                        raise InvalidState(Msg("con1c_zero"))
                # Preserve each hit's receipt for History. Only the first can kill.
                answers = [(amount, kill and i == 0, actor) for i, (_, amount) in enumerate(hits)]
                if not tx.execute("INSERT OR IGNORE INTO zero_hit_answers "
                                  "(request_id,investigator_id,campaign_id,actor_user_id,answers) VALUES (?,?,?,?,?)",
                                  (self.request, iid, cid, str(actor), json.dumps(answers))).rowcount:
                    raise InvalidState(Msg("nb_used"))
                if cid:
                    with states_std.rulings(tx, cid, iid, answers):
                        result = self.write(tx)
                    if getattr(result, "adjusted_answers", None) is not None:
                        answers = result.adjusted_answers
                        tx.execute("UPDATE zero_hit_answers SET answers=? WHERE request_id=?",
                                   (json.dumps(answers), self.request))
                else:
                    from cocbot.campaigns.hits import apply
                    apply(CampaignService(tx), None, self.inv, actor, self.source, answers[0][0],
                          expected={"hp": self.inv.hp}, personal_answer=(self.request, kill))
        except CharacterError as exc:
            await it.response.send_message(localize(exc.args[0], self.lang), ephemeral=True)
            return
        self.used = True
        self.stop()
        note = render("fx18w_kill" if kill else "fx18w_ignore", self.lang,
                      n=answers[0][0] if kill else sum(a[0] for a in answers)) if answers else ""
        if cid:
            await self.post(it, result, note)
        else:
            changes = announcer.Receipt()
            await it.response.send_message(changes.with_text(note) if changes.text else f"**{self.inv.name}** · {note}",
                                           ephemeral=not changes.text, allowed_mentions=discord.AllowedMentions.none(),
                                           view=PersonalUndo(self, getattr(it, "channel_id", None)))
            changes.claim()
            if self.post:
                await self.post(it, None, None)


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
    from cocbot.campaigns.hits import plan
    hit = plan(conn, None, inv, "typed", -target)
    if hit.question == "zero":
        view = ZeroChoice(ctx.db_path, ctx.lang, inv, None, it.id, [(None, hit.damage)], inv.rev, private=True)
        return view.ask(ctx.db_path, "personal", "opener", user=inv.owner_user_id, investigator=inv.id,
                        channel=ctx.channel_id, premises={"hp": 0}, prompt=view.prompt(),
                        data=dict(request=it.id, hits=view.hits, seen=inv.rev))


class PersonalUndo(QuestionView):
    def __init__(self, choice, channel=None):
        super().__init__(timeout=900)
        self.choice = choice
        self.ask(choice.db, "undo", "opener", user=choice.inv.owner_user_id, investigator=choice.inv.id,
                 channel=channel, data=dict(request=choice.request, hits=choice.hits, seen=choice.seen))
        self.undo.label = label("fx18w_undo", choice.lang, 80)

    @discord.ui.button(style=discord.ButtonStyle.secondary)
    async def undo(self, it, button):
        choice = self.choice
        iid = choice.inv.id
        try:
            with self.answering(it, "undo") as tx:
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
        changes = announcer.Receipt()
        await it.response.edit_message(content=changes.with_text(render("fx18w_undone", choice.lang)), view=None,
                                       allowed_mentions=discord.AllowedMentions.none())
        changes.claim()

