"""The game's words, sheet details and return destination for the shared campaign screens."""
from __future__ import annotations

import re
from dataclasses import dataclass
from uuid import uuid4

from engine import launch
from engine.discord import replies
from engine.errors import InvalidState, NotFound
from engine.game import resolve
from engine.storage import builds
from engine.table import audience, campaign_actions
from engine.table.campaigns import is_campaign_number
from engine.table.console_text import mention
from engine.text import limits, refusals
from engine.text.i18n import Msg, render
from engine.text.post_text import display_name, escape_typed


def campaign_words(catalogue) -> dict[str, str]:
    """Map screen words to camp_ keys plus channel_unresolved, action_cancel and action_cancelled."""
    words = {key.removeprefix("camp_"): key for key in catalogue}
    words.update(channel_unresolved="channel_unresolved", cancel="action_cancel", cancelled="action_cancelled")
    return words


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
    display_name = staticmethod(display_name)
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
            member = svc.seat(campaign, user)
            if member:
                return svc._character(member.character_id).name

    def find(self, svc, user, ref):
        """Resolve the game's own character option to an owned character."""
        raise NotImplementedError

    def choices(self, svc, user):
        """Characters offered by join autocomplete."""
        raise NotImplementedError

    def join_number(self, svc, user, number):
        """Give the role refusal before a game's sheet lookup can reject a draft."""
        if svc.role_of(number, user) in audience.gm_roles() and svc.campaign(number).status == "active":
            raise NotFound(refusals.message("campaign_gm_join"))
        return number

    def _join_choices_error(self, campaigns):
        choices = ", ".join(f"{self.display_name(c.name, markdown=True)} (#{c.id})" for c, _ in campaigns)
        return NotFound(Msg("campaign_join_choices", campaigns=choices))

    def join_id(self, svc, user, value, parse_campaign):
        """Only the game's parser can turn a spelling such as #7 into a number."""
        ref = parse_campaign(value).strip()
        if is_campaign_number(ref):
            return self.join_number(svc, user, int(ref))
        player = launch.current().campaign_player_role
        mine = svc.list_for(user, (player,), statuses=("invited", "requested"))
        # A displayed number may also be a literal part of another campaign's name.
        # The name without its "(#N)" counts only for campaign N itself.
        name = value.strip().casefold()
        shown = re.fullmatch(r"(.*?)\s*\(#(\d+)\)", name)
        number = int(shown[2]) if shown and is_campaign_number(shown[2]) else None
        seats = svc.list_for(user, (player,))
        if shown:
            literal = {c.id for c, _ in mine + seats if c.name.strip().casefold() == name}
            base = shown[1].strip()
            camp = svc.campaign(number) if number is not None and base else None
            # Same membership gate as the numeric request. Sheet checks follow
            # selection. Never disclose an inactive campaign via this fallback.
            if (camp and camp.status == "active" and camp.name.strip().casefold() == base
                    and svc.role_of(number, user) not in audience.gm_roles()):
                if literal - {number}:
                    raise NotFound(Msg("campaign_join_ambiguous"))
                return number
            if len(literal) > 1:
                raise self._join_choices_error((c, role) for c, role in mine + seats if c.id in literal)
            if len(literal) == 1 and not any(c.name.strip().casefold() == base for c, _ in mine + seats):
                return literal.pop()
        else:
            for group in (mine, seats):
                matches = {c.id for c, _ in group if c.name.strip().casefold() == name}
                if len(matches) == 1:
                    return matches.pop()
                if matches:
                    raise self._join_choices_error((c, role) for c, role in group if c.id in matches)
        # A GM won't be offered a player invitation. Only match their own active
        # campaigns, after giving an actual player choice precedence.
        for camp, _ in svc.list_for(user, audience.gm_roles()):
            title = camp.name.strip().casefold()
            if name in (title, f"#{camp.id}") or (shown and number == camp.id and shown[1].strip() == title):
                raise NotFound(refusals.message("campaign_gm_join"))
        if not mine:
            raise NotFound(Msg("campaign_join_none"))
        raise self._join_choices_error(mine)

    def join_choices(self, svc, interaction, parse_campaign):
        value = getattr(getattr(interaction, "namespace", None), "campaign", None)
        if value is not None:
            try:
                self.join_id(svc, interaction.user.id, value, parse_campaign)
            except NotFound:
                return []
        return self.choices(svc, interaction.user.id)

    def notes(self, svc, campaign, character, lang) -> Notes:
        return Notes()

    async def announce_join(self, interaction, ctx, campaign, post, offers, *, notify=()):
        from engine.discord import post_views  # the publisher reads this game's screen options
        await post_views.announce(interaction, ctx.db_path, campaign, post, ctx.lang, notify=notify)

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

    informational_warning = False

    def confirmation_warning(self, tx, campaign, kind, target):
        """Optional consequences to show and recheck on leave, removal or end."""
        return ""

    unlink_terms = None  # Optional decisions that would lose their audience on unlink.

    def end_terms(self, tx, campaign):
        """Campaign-wide consequences to show and recheck even when the cast is empty."""
        return {}

    def end_warning(self, terms, lang):
        return ""

    def changes(self, old, now, renamed, lang):
        return []

    def leave_receipt(self, tx, campaign, actor, lang):
        """Private consequences that must be read before releasing the seat."""
        return None

    def leave_line(self, tx, character, campaign, lang):
        return ""

    def leave_lines(self, tx, character, campaign, lang):
        """Public departure notice and the departing player's private copy."""
        line = self.leave_line(tx, character, campaign, lang)
        return line, line

    def leave_cleanup(self, call, character):
        """Capture public controls to retire after this character leaves or is removed."""
        return None

    def unlink_cleanup(self, tx, campaign, place):
        """Capture public controls affected by removing this link."""
        return None

    def end_cleanup(self, tx, campaign):
        """Capture any public controls to retire after the archive commits."""
        return None

    def closed_receipt(self, tx, campaign, character, lang):
        """Private follow-up to removal, or to campaign end for all characters."""
        return ()

    def end_summary(self, tx, campaign, lang, terms):
        return self.end_lines(tx, campaign, lang)

    def end_lines(self, tx, campaign, lang):
        return ()


class NumberedSheetScreen(Screen):
    """Join by sheet number with a roster providing find(user, ref) and choices(user, campaign).

    The game's catalogue must supply camp_replaced, camp_missing_sheet, camp_review
    and camp_quiet for the review, denial and creation messages.
    """

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if "words" in vars(cls):
            cls._check_words()

    def __init__(self):
        # An intermediate class can leave words to a subclass, but an instance needs them.
        if not hasattr(self, "words"):
            self._check_words()

    @classmethod
    def _check_words(cls):
        words = getattr(cls, "words", None) or {}
        required = ("replaced", "missing_sheet", "review", "quiet")
        missing = [name for name in required if not words.get(name)]
        if missing:
            raise TypeError(f"{cls.__name__} needs campaign words for {', '.join(missing)}")

    def check_denial(self, tx, original, actor, channel):
        """Reject a denial if the reviewed application changed or closed."""
        row, data = campaign_actions.review(tx, original.question_id, actor, channel)
        if (row["kind"] != "join" or row["campaign_id"] != original.campaign_id
                or row["character_id"] != original.character_id or data != original.question_data):
            raise InvalidState(Msg(self.words["replaced"]))

    def request_context(self, svc, campaign, character, lang):
        """Identify the campaign and requested sheet on a review or its confirmation."""
        sheet = self.display_name(character.name, markdown=True) if character else render(self.words["missing_sheet"], lang)
        return render(self.words["review"], lang, name=self.display_name(svc.campaign(campaign).name, markdown=True),
                      id=campaign, sheet=sheet)

    def find(self, svc, user, ref):
        """Ask the game's roster for the player's numbered sheet."""
        return svc.find(user, ref)

    def join_choices(self, svc, interaction, parse_campaign):
        """Offer sheets for the selected campaign, using the channel link only when omitted."""
        value = interaction.namespace.campaign
        if value is None:
            here = svc.campaign_for_channel(interaction.channel_id)
            cid = here.id if here else None
        else:
            try:
                cid = self.join_id(svc, interaction.user.id, value, parse_campaign)
            except NotFound:
                return []
        return svc.choices(interaction.user.id, cid)

    def created(self, svc, campaign, lang):
        """Explain where announcements go when a new campaign has no linked channel."""
        if not svc.linked_channels(campaign):
            return render(self.words["quiet"], lang, id=campaign)
        return ""


def screen() -> Screen:
    factory = launch.current().commands.campaign_screen
    if factory is None:
        raise RuntimeError("Campaign screens need Commands.campaign_screen")
    return resolve(factory)()


def key(name):
    return screen().words[name]


def text(name_key, lang, *, markdown=False, **params):
    current = screen()
    if "gm" in params:
        params[current.gm_param] = params.pop("gm")
    for field in ("name", "old", "new", "campaign"):
        if isinstance(params.get(field), str):
            params[field] = current.display_name(params[field], markdown=markdown)
    return render(current.words[name_key], lang, **params)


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


class TableScreen(NumberedSheetScreen):
    warn_secrets = True
    report_ended_channels = True
    standalone_posts = True
    require_request_sheet = True

    def end_warning(self, terms, lang):
        if count := terms.get("unrevealed"):
            return render(self.words["end_secrets"], lang, n=count)
        return ""

    def info(self, svc, campaign, gm, role, lang):
        players = [f"{mention(p.user_id)} · #{p.character_id} {escape_typed(svc.sheet_name(p.character_id))}"
                   for p in svc.active_participants(campaign, roster=True)]
        body = render(self.words["info_body"], lang, gm=gm, id=campaign,
                      players=limits.fit("\n".join(players) or "—", 3000))
        return body if role else body + "\n" + render(self.words["info_join"], lang)

    def roster(self, ctx, campaign):
        return _panel(ctx, campaign)


def _panel(ctx, cid):
    from engine.discord import campaign_requests
    from engine.storage.connection import get_conn
    from engine.table.roster import roster

    with get_conn(ctx.db_path) as tx:
        svc = roster(tx)
        camp = svc.require_gm(ctx.owner_id, cid)
        pending = svc.pending(ctx.owner_id, cid)
    return campaign_requests.request_panel(ctx, cid, camp.name, pending)


def reopen_request(bot, it):
    from engine.discord import campaign_requests, recovery

    return recovery.recover(it, campaign_requests.reopen, it.data.get("custom_id", ""))
