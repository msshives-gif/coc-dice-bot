"""The one table of refusal wording: why a press or a request goes no further, and the shared text key for each.

A press refused by its audience (engine/table/audience.py) is worded by the audience it failed; the other reasons by
reason alone. A game names its own text for a reason in ``Texts.refusals``, and overrides a shared key in its
catalogue only for its own vocabulary (its word for a GM)."""
from __future__ import annotations

from engine import launch
from engine.text.i18n import Msg, render

# Why a press goes no further. "unseen" is the one note for a press that showed nothing: it claims no outcome.
PRESS = {
    "not_yours": "refuse_not_yours",
    "gm_only": "refuse_gm",
    "campaign_missing": "action_gone",
    "participant_missing": "action_gone",
    "campaign_gm": "refuse_gm",
    "campaign_primary_gm": "refuse_gm",
    "campaign_none": "action_gone",
    "campaign_choose": "action_gone",
    "campaign_already_ended": "refuse_ended",
    "campaign_gm_join": "action_gone",
    "campaign_remove_gm": "action_gone",
    "campaign_unavailable": "action_gone",
    "campaign_elsewhere": "action_gone",
    "campaign_elsewhere_private": "action_gone",
    "campaign_same_name": "action_gone",
    "campaign_name_taken": "action_gone",
    "campaign_name_invalid": "action_gone",
    "channel_taken": "action_gone",
    "channel_not_linked": "action_gone",
    "cannot_invite_self": "action_gone",
    "already_member": "action_gone",
    "join_needs_ready": "action_gone",
    "already_participating": "action_gone",
    "no_request": "action_gone",
    "not_a_member": "action_gone",
    "primary_cannot_leave": "action_gone",
    "cannot_change_own_role": "action_gone",
    "assistant_is_player": "action_gone",
    "not_an_assistant": "action_gone",
    "reason_too_long": "action_gone",
    "post_ended": "refuse_ended",
    "post_left": "refuse_not_playing",
    "wrong_channel": "screen_channel",
    "left": "refuse_left",
    "no_longer_gm": "refuse_no_longer_gm",
    "starter": "refuse_others",
    "ended": "refuse_ended",            # the campaign a GM's page was opened for has ended (takes campaign)
    "not_playing": "refuse_not_playing",  # the character no longer plays in that campaign
    "used": "action_already",
    "gone": "control_failed",
    "expired": "action_expired",
    "changed": "action_changed",
    "search_closed": "browse_retry",
    "unseen": "reply_refused",
}
# "not_yours", worded by the audience the presser is not in: (the plain words, the words naming who can act).
NOT_IN = {
    "owner": ("refuse_owner", "refuse_player_named"),
    "actor": ("refuse_actor", "refuse_player_named"),
    "actor_or_gm": ("refuse_actor_or_gm", "refuse_actor_or_gm_named"),
    "actor_if_gm": ("refuse_actor_if_gm", None),
    "member": ("refuse_member", None),
    "sides": ("refuse_sides", None),
    "others": ("refuse_member", None),      # an outsider; the actor themself is refused as "starter"
    "named": ("refuse_named", "refuse_player_named"),
    "named_or_gm": ("refuse_named_or_gm", None),
    "made": ("refuse_named", "refuse_maker_named"),  # named, for a record its maker answers for (Game.made_variants)
}
# Someone else's private control, or a record the presser may not see: who can use such a control, nothing more.
PRIVATE = "refuse_private"
# Why the shared rules runner refused a request (engine/table/actions.py), and the words a roll post uses instead.
RUNNER = {
    "collection_full": "sheets_full",
    "sheet": "jr_sheet_denied",
    "channel": "jr_channel",
    "number": "jr_integer",
    "not_found": "jr_missing",
    "already_answered": "jr_answered",
    "starter": "jr_starter",
    "closed": "jr_closed",
    "unknown": "jr_unknown",
    "unavailable": "action_gone",
    "unsupported_authority": "action_gone",
    "expired": "action_expired",
    "out_of_date": "action_changed",
    "editor_changed": "screen_stale",
    "remove_changed": "sheets_remove_changed",
    # an audience refusal under the lock (a contest that names its answerer); the press is refused in words first
    "not_yours": "refuse_not_yours",
}
RUNNER_ON_ROLL = {
    "unavailable": "jr_unavailable",
    "unsupported_authority": "jr_unavailable",
    "expired": "jr_expired",
    "out_of_date": "jr_changed",
}


def key(reason: str, audience: str | None = None, *, named: bool = False, private: bool = False) -> str:
    """The text key for a refused press. A game's own key for the reason comes first. ``named``: the words that name
    who can act (they take ``name``); never for a private control."""
    own = launch.current().texts.refusals.get(reason)
    if own:
        return own
    if reason == "not_yours" and private:
        return PRIVATE
    if reason == "not_yours" and audience in launch.current().texts.refusals:
        return launch.current().texts.refusals[audience]
    if reason == "not_yours" and audience in NOT_IN:
        plain, with_name = NOT_IN[audience]
        return with_name if named and with_name else plain
    return PRESS[reason]


def msg(reason: str, audience: str | None = None, *, name: str | None = None, private: bool = False):
    """The refusal as a message a rule can raise: (key, parameters)."""
    code = key(reason, audience, named=bool(name), private=private)
    return code, ({"name": name} if name and not private and code.endswith("_named") else {})


def message(reason: str, audience: str | None = None, *, name: str | None = None, private: bool = False) -> Msg:
    """The refusal as a message a rule raises; replies.reply_error marks it and draws it in the presser's language."""
    code, params = msg(reason, audience, name=name, private=private)
    return Msg(code, **params)


def text(reason: str, lang: str, audience: str | None = None, *, name: str | None = None,
         private: bool = False, **facts) -> str:
    """``facts``: what the reason's own words name (the campaign that ended)."""
    code, params = msg(reason, audience, name=name, private=private)
    return render(code, lang, **params, **facts)


def runner_key(why: str, *, roll: bool = False) -> str:
    """The text key for the runner's reason; an unrecognized reason reads as gone."""
    found = RUNNER.get(why, "action_gone")
    return RUNNER_ON_ROLL.get(why, found) if roll else found
