"""Context, timeouts, database access and error replies for private panels."""
from __future__ import annotations

import logging
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from typing import Iterator, Optional

import discord

from cocbot.characters.service import CharacterError, InvestigatorService
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, localized_names, localize
from cocbot.pulp.one_tx import one_tx
from cocbot.ui.pulp_text import readable_rulesets

log = logging.getLogger(__name__)

PANEL_TIMEOUT = 15 * 60  # ephemeral interaction tokens live 15 minutes


@dataclass(frozen=True)
class Ctx:
    db_path: str
    owner_id: int
    guild_id: Optional[int]
    lang: str = "en"          # display language: 'en' | 'zh' | 'both'
    channel_id: Optional[int] = None   # a campaign channel: the editor points to /adjust there


@contextmanager
def service(ctx: Ctx, *, atomic: bool = False) -> Iterator[InvestigatorService]:
    with get_conn(ctx.db_path) as conn, (one_tx(conn) if atomic else nullcontext(conn)) as tx:
        yield InvestigatorService(tx)


def error_text(err: Exception, ctx: Optional[Ctx] = None) -> str:
    """User-facing text for an error, localized when it carries a Msg and the language is known."""
    if not isinstance(err, CharacterError):
        return "⚠️ Something went wrong. Please try again."
    payload = err.args[0] if err.args else str(err)
    if isinstance(payload, Msg):
        readable = readable_rulesets(payload)          # ruleset codes shown as names
        if ctx is not None and ctx.lang != "en":
            with get_conn(ctx.db_path) as conn:
                return f"⚠️ {localize(readable, ctx.lang, localized_names(conn))}"
        if readable is not payload:
            return f"⚠️ {readable}"
    return f"⚠️ {err}"


async def reply_error(interaction: discord.Interaction, err: Exception, ctx: Optional[Ctx] = None) -> None:
    msg = error_text(err, ctx)
    if not isinstance(err, CharacterError):
        log.exception("Unhandled error in character UI", exc_info=err)
    if interaction.response.is_done():
        await interaction.followup.send(msg, ephemeral=True)
    else:
        await interaction.response.send_message(msg, ephemeral=True)
