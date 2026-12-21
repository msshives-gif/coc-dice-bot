"""Let a Keeper wake a patient after healing and check that the same injury still applies."""
from __future__ import annotations

from typing import Optional
import logging

import discord

from apps.discord_bot.posts import announcer, replies
from apps.discord_bot.posts.once_views import ctx_for
from apps.discord_bot.posts.panels import PANEL_TIMEOUT
from apps.discord_bot.posts.post_views import drop_buttons, shown_view
from apps.discord_bot.posts.questions import QuestionView

from cocbot.campaigns import event_kinds as ek
from cocbot.campaigns.service import CampaignService, KEEPER_ROLES
from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, label, localize, render
from cocbot.pulp.states import DEAD, DYING, held, UNCONSCIOUS_CON, UNCONSCIOUS_ZERO

log = logging.getLogger(__name__)


def wake_view(db_path: str, campaign_id: Optional[int], investigator_id: int, name: str, lang: str):
    """A WakeView when the healed participant still holds the Unconscious a failed CON roll set (a heal
    changes no mark by itself: the bot's reading of K pp. 65, 69, where a success can rouse them); None otherwise."""
    if campaign_id is None:
        return None
    with get_conn(db_path) as conn:
        h = held(conn, campaign_id, investigator_id).get(UNCONSCIOUS_CON)
        since = _hp_line(conn, campaign_id, investigator_id)      # the heal that draws the press
    return None if h is None else WakeView(db_path, lang, campaign_id, investigator_id, name, h.condition_id, since)


def _hp_line(conn, campaign_id: int, investigator_id: int) -> int:
    """The newest hit point line of the participant (0: none)."""
    r = conn.execute("SELECT MAX(event_id) FROM campaign_events WHERE campaign_id=? AND investigator_id=? AND "
                     "field='hp'", (int(campaign_id), int(investigator_id))).fetchone()
    return int(r[0] or 0)


def wake_refusal(conn, campaign_id: int, investigator_id: int, since: int, name: str) -> Optional[Msg]:
    """Why an old Wakes up no longer applies, read at the press: the patient at 0 hit points, Dying,
    Dead or Unconscious from 0 now, or hit since the heal its post was for (a later loss of hit points that stands)."""
    p = CampaignService(conn)._participant(campaign_id, investigator_id)
    if (p is None or p.hp is None or int(p.hp) <= 0
            or {DEAD, DYING, UNCONSCIOUS_ZERO} & set(held(conn, campaign_id, investigator_id))):
        return Msg("fx16c_wake_down", name=name)
    hit = conn.execute("SELECT 1 FROM campaign_events WHERE campaign_id=? AND investigator_id=? AND event_id>? AND "
                       f"field='hp' AND reverted_by_event_id IS NULL AND ((kind='{ek.HP_HIT}' AND old_value!='ignore') OR (kind='{ek.RESOURCE}' AND "
                       "CAST(new_value AS INTEGER) < CAST(old_value AS INTEGER))) LIMIT 1",
                       (int(campaign_id), int(investigator_id), int(since))).fetchone()
    return None if hit is None else Msg("fx16c_wake_hurt", name=name)


class WakeView(QuestionView):
    """On a heal's post, "Wakes up" for the campaign's Keepers: removes the Unconscious mark the post
    named (by its id, through the Keeper panel's own writer), once; refused in words when it is no longer held."""

    def __init__(self, db_path: str, lang: str, campaign_id: int, investigator_id: int, name: str, condition_id: int,
                 since: int = 0):
        super().__init__(timeout=PANEL_TIMEOUT)
        self.db_path, self.lang, self.campaign_id, self.investigator_id = db_path, lang, campaign_id, investigator_id
        self.name, self.condition_id, self.message = name, int(condition_id), None
        self.since = int(since)         # the heal's hit point line; a hit after it ends the press
        self.wake_button = discord.ui.Button(label=label("b16s_btn_wake", lang, 80), emoji="☀️",
                                             style=discord.ButtonStyle.primary)
        self.wake_button.callback = self._wake  # type: ignore[assignment]
        self.add_item(self.wake_button)
        self.ask(db_path, "wake", "keeper", campaign=campaign_id, investigator=investigator_id,
                 condition=condition_id, event=since or None, data=dict(name=name, since=since))

    async def on_timeout(self) -> None:
        await drop_buttons(self)

    async def _wake(self, interaction: discord.Interaction) -> None:
        ctx = ctx_for(self.db_path, interaction, self.lang)
        with get_conn(self.db_path) as conn:
            keeper = CampaignService(conn).role_of(self.campaign_id, interaction.user.id) in KEEPER_ROLES
            here = conn.execute("SELECT 1 FROM campaign_conditions WHERE condition_id=? AND investigator_id=? AND "
                                "removed_at IS NULL", (self.condition_id, int(self.investigator_id))).fetchone()
            why = wake_refusal(conn, self.campaign_id, self.investigator_id, self.since, self.name)
        if not keeper:
            await replies.private(interaction, f"⚠️ {render('nt_keeper_only', self.lang)}")
            return
        if here is None:
            await replies.private(interaction, f"⚠️ {render('b16s_wake_gone', self.lang, name=self.name)}")
            return
        if why is not None:
            await replies.private(interaction, f"⚠️ {localize(why, self.lang)}")
            return
        try:
            with self.answering(interaction, "wake") as conn:
                why = wake_refusal(conn, self.campaign_id, self.investigator_id, self.since, self.name)
                if why:
                    from cocbot.characters.service import InvalidState
                    raise InvalidState(why)
                CampaignService(conn).remove_condition(interaction.user.id, self.campaign_id, self.condition_id,
                                                       render("b16s_wake_reason", "en")[:200])
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        self.wake_button.disabled = True
        self.stop()
        await announcer.post(interaction, render("b16s_woke", self.lang, name=self.name))
        message = getattr(interaction, "message", None) or self.message
        if message is not None:
            try:
                await message.edit(view=shown_view(self))
            except discord.HTTPException:
                log.warning("Could not disable Wakes up")
