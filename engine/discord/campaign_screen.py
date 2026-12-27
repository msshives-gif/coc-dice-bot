"""The game's words, sheet details and return destination for the shared campaign screens."""
from __future__ import annotations

from dataclasses import dataclass
from uuid import uuid4

from engine import launch
from engine.discord import replies
from engine.game import resolve
from engine.storage import builds
from engine.table import campaign_actions
from engine.table.console_text import mention
from engine.text.i18n import render


@dataclass(frozen=True)
class Context:
    db_path: str
    owner_id: int
    guild_id: int | None
    lang: str
    channel_id: int | None


@dataclass(frozen=True)
class Notes:
    private: str = ""
    public: str = ""
    offers: tuple = ()


class Screen:
    """Supply keys for the shared messages. Override only the details the game adds."""

    words: dict[str, str]
    gm_param = "gm"
    gm_audience = "actor_if_gm"
    report_ended_channels = False  # by default only explain a lost thread override
    standalone_posts = False  # a channel message after a private acknowledgement
    require_request_sheet = False  # disable approval if the requested sheet has since been deleted
    check_denial = None  # optional locked check of the review that opens a confirmation
    character_key = "character"       # in saved terms
    action_character = "character"    # in the game's event scope
    legacy = None

    def context(self, path, interaction):
        return Context(path, builds.owner(interaction.user.id), interaction.guild_id,
                       replies.language(path, interaction), getattr(interaction, "channel_id", None))

    def created(self, svc, campaign, lang):
        """Optional extra line after applying any explicit settings."""
        return ""

    def info(self, svc, campaign, gm, role, lang):
        """The role and profile of the campaign, in the game's words."""
        raise NotImplementedError

    def playing(self, svc, campaign, user, role):
        if role == launch.current().campaign_player_role:
            member = svc._active_participant_of_user(campaign, user)
            if member:
                return svc._character(member.character_id).name

    def find(self, svc, user, ref):
        """Resolve the game's own character option to an owned character."""
        raise NotImplementedError

    def choices(self, svc, user):
        """Characters offered by join autocomplete."""
        raise NotImplementedError

    def join_choices(self, svc, interaction):
        return self.choices(svc, interaction.user.id)

    def notes(self, svc, campaign, character, lang) -> Notes:
        return Notes()

    async def announce_join(self, interaction, ctx, campaign, post, offers):
        from engine.discord import post_views  # the publisher reads this game's screen options
        await post_views.announce(interaction, ctx.db_path, campaign, post, ctx.lang)

    def request_detail(self, character, lang):
        return ""

    def request_context(self, svc, campaign, character, lang):
        """Optional identifying line on the review and any confirmation or recovery."""
        return ""

    def roster(self, ctx, campaign):
        """The GM's private panel to refresh after answering a request."""
        raise NotImplementedError

    warn_secrets = False

    def terms(self, tx, target, participants):
        return {}

    def confirmation_warning(self, tx, campaign, kind, target):
        """Optional consequences to show and recheck on leave, removal or end."""
        return ""

    def end_terms(self, tx, campaign):
        """Campaign-wide consequences to show and recheck even when the cast is empty."""
        return {}

    def end_warning(self, terms, lang):
        return ""

    def changes(self, old, now, renamed, lang):
        return []

    def leave_line(self, tx, character, campaign, lang):
        return ""

    def end_lines(self, tx, campaign, lang):
        return ()


def screen() -> Screen:
    factory = launch.current().commands.campaign_screen
    if factory is None:
        raise RuntimeError("Campaign screens need Commands.campaign_screen")
    return resolve(factory)()


def key(name):
    return screen().words[name]


def text(name_key, lang, **params):
    if "gm" in params:
        params[screen().gm_param] = params.pop("gm")
    return render(key(name_key), lang, **params)


def press(ctx, interaction, cid, kind, writer, *, character=None, question=None, **kwargs):
    return campaign_actions.perform(
        ctx.db_path, getattr(interaction, "id", None) or uuid4(), interaction.user.id,
        getattr(interaction, "channel_id", ctx.channel_id), cid, kind, writer,
        question=question.question_id if question else None, **{screen().action_character: character}, **kwargs)


def approved_post(user, character, campaign, notes, lang):
    post = text("post_approved", lang, user=mention(user), name=character.name if character else "?",
                campaign=campaign.name)
    if notes.public:
        post += "\n" + notes.public
    return post
