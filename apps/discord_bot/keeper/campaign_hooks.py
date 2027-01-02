"""Keeper Console host, catalogue keys and investigator details for shared campaigns."""
import re
import time

import discord

from apps.discord_bot.campaigns.campaign_context import campaign_command_context
from apps.discord_bot.campaigns.rejoin import announce_join
from apps.discord_bot.keeper import party_status
from apps.discord_bot.keeper.roster_views import render_roster
from apps.discord_bot.posts.questions import old_key as _old_key, owns_decision as _owns
from cocbot.handover import consequences, consequence_lines, departure_work, seat_choices
from cocbot.campaigns.carried import end_lines, leave_line
from cocbot.campaigns.roster import public_join_notes
from cocbot.rolls.improvement import ticks as held_ticks
from cocbot.ui.keeper_text import role_name
from engine.discord import controls, decisions, decision_types
from engine.discord.campaign_confirmations import format_names
from engine.discord.campaign_screen import Notes, Screen
from engine.text.i18n import label, localize, render
from engine.text.variant_text import notes_text, variant_name


def _old_choice(custom, message, ask=None):
    """Old campaign and History confirmations used random suffixes. Require an unambiguous pair or Resume."""
    key = _old_key(custom)
    items, ids = [], []
    for row in getattr(message, "components", None) or ():
        previous_row = bool(items)
        for button in getattr(row, "children", ()):
            code = controls.bare(getattr(button, "custom_id", "") or "")
            if _old_key(code) == key:
                if previous_row:   # a pair split across rows is ambiguous
                    return None
                items.append(button)
                ids.append(code)
    if (custom not in ids or len(set(ids)) != len(items)
            or any(not isinstance(b, discord.Button) or b.disabled for b in items)
            or any(not re.fullmatch("[0-9a-f]{32}", code.split(":")[-1]) for code in ids)):
        return None
    styles = [b.style for b in items]
    if styles == [discord.ButtonStyle.secondary]:
        if items[0].label in {label("con1c_resume", lang, 80) for lang in ("en", "zh", "both")}:
            return decisions.SHOW
    elif styles == [discord.ButtonStyle.danger, discord.ButtonStyle.secondary]:
        return "confirm" if custom == ids[0] else "cancel"
    return None


LEGACY = decision_types.Legacy("question:", _owns, _old_key, _old_choice)


class CampaignScreen(Screen):
    standalone_posts = True
    gm_param = "keeper"
    gm_audience = "opener_keeper"
    character_key = "investigator"
    action_character = "hero"
    legacy = LEGACY
    context = staticmethod(campaign_command_context)
    roster = staticmethod(render_roster)
    announce_join = staticmethod(announce_join)
    informational_warning = True
    multipart_departures = True

    def _warning(self, tx, campaign, kind, target, *, include_held=True):
        from engine.table.roster import roster
        if kind == "end" or not (seat := roster(tx).seat(campaign, target)):
            return {}
        choices = list(seat_choices(tx, campaign, seat.character_id, target, int(time.time()),
                                    public_only=kind == "remove"))
        held = consequences(tx, campaign, seat.character_id) if include_held else []
        work = departure_work(tx, campaign, seat.character_id, player=kind == "leave") if include_held else None
        if not choices and not held and not work:
            return {}
        names = {lang: sep.join(localize(m, lang) for m in choices)
                 for lang, sep in (("en", ", "), ("zh", "、"))}
        return {lang: "\n".join(filter(None, [render("seat_controls", lang, choices=names) if choices else "",
                                             *consequence_lines(held, lang), localize(work, lang) if work else ""]))
                for lang in ("en", "zh", "both")}

    def confirmation_warning(self, tx, campaign, kind, target):
        return self._warning(tx, campaign, kind, target)

    def leave_receipt(self, tx, campaign, actor, lang):
        # The post's held line is also appended to the private receipt.
        return self._warning(tx, campaign, "leave", actor, include_held=False).get(lang)

    def leave_cleanup(self, call, character):
        call.tx._coc_departure = departure_work(call.tx, call.ask.campaign, character)
        return party_status.leave_cleanup(call, character)

    def leave_line(self, tx, character, campaign, lang):
        work = getattr(tx, "_coc_departure", None)
        return "\n".join(filter(None, (leave_line(tx, character, campaign, lang), localize(work, lang) if work else "")))

    def leave_lines(self, tx, character, campaign, lang):
        held = leave_line(tx, character, campaign, lang)
        work = getattr(tx, "_coc_departure", None)
        if not work:
            return held, held
        public = localize(work, lang)
        player = render("seat_open_player", lang, **work.params)
        return "\n".join(filter(None, (held, public))), "\n".join(filter(None, (held, player)))

    end_lines = staticmethod(end_lines)

    def end_summary(self, tx, campaign, lang, terms):
        return [*end_lines(tx, campaign, lang),
                *consequence_lines(terms.get("consequences", ()), lang, end=True)]
    words = {
        "created_channel": "camp_created_channel",
        "created": "camp_created",
        "info_none": "camp_info_none",
        "info_ended": "camp_info_ended",
        "info_channels": "camp_info_channels",
        "info_playing": "camp_info_playing",
        "info_title": "camp_info_title",
        "joined": "camp_joined",
        "requested": "camp_requested",
        "replaces": "cs_k_request_replaces",
        "post_joined": "un_post_joined",
        "post_requested": "un_post_requested",
        "post_replaces": "cs_k_post_request_replaces",
        "leave_not_member": "cs_k_leave_not_member",
        "leave_none": "cs_k_leave_none",
        "leave_choose": "cs_k_leave_choose",
        "invited": "kp_invited",
        "invite_approved": "cs_k_invite_approved",
        "post_invited": "un_post_invited",
        "post_approved": "un_post_approved",
        "assistant_added": "kp_assistant_added",
        "assistant_removed": "kp_assistant_removed",
        "channel_unresolved": "channel_unresolved",
        "channel_linked": "kp_channel_linked",
        "channel_notice": "kp_channel_notice",
        "channel_unlinked_notice": "kp_channel_unlinked_notice",
        "channel_still_linked": "kp_channel_still_linked",
        "channel_forum": "kp_channel_forum",
        "channel_unposted": "kp_channel_unposted",
        "channel_unverified": "kp_channel_unverified",
        "channel_unlinked": "kp_channel_unlinked",
        "channel_inherited": "kp_channel_inherited",
        "renamed": "sw_k_renamed",
        "post_renamed": "sw_k_renamed_post",
        "missing_target": "camp_missing_target",
        "leave_confirm": "camp_leave_confirm",
        "revoke_invite": "camp_revoke_invite",
        "close_request_plain": "camp_close_request_plain",
        "close_request": "camp_close_request",
        "remove_player": "kp_confirm_remove_player",
        "end_confirm": "sw_k_end_confirm",
        "end_requests": "camp_end_requests",
        "end_invites": "camp_end_invites",
        "review_terms": "camp_review_terms",
        "name_changed": "camp_name_changed",
        "character_renamed": "camp_investigator_renamed",
        "invite_changed": "camp_invite_changed",
        "request_changed": "camp_request_changed",
        "members_changed": "camp_members_changed",
        "request_gone": "camp_request_gone",
        "invite_gone": "camp_invite_gone",
        "confirm": "kp_btn_confirm",
        "cancel": "kp_btn_cancel",
        "post_left": "un_post_left",
        "post_left_none": "un_post_left_none",
        "left": "camp_left",
        "invite_revoked": "camp_invite_revoked",
        "request_closed": "camp_request_closed",
        "post_removed_name": "un_post_removed_name",
        "post_removed": "un_post_removed",
        "removed": "kp_removed",
        "post_ended": "sw_k_ended_post",
        "post_closed": "fx13k_ended_post_more",
        "ended": "sw_k_ended",
        "end_quiet": "kp_end_quiet",
        "closed": "fxcc_ended",
        "inactive": "not_in_campaign",
        "request_line": "kp_request_line",
        "request_missing": "kp_request_gone",
        "applicant": "kp_applicant",
        "applicant_missing": "kp_applicant_gone",
        "application": "kp_application",
        "panel_more": "kp_requests_more",
        "approve": "kp_btn_approve",
        "deny": "kp_btn_deny",
        "back": "kp_btn_back",
        "replaced": "un_request_changed",
        "approved_name": "cs_k_approved",
        "approved": "kp_approved",
        "post_denied": "un_post_denied",
        "denied": "kp_denied",
        "deny_confirm": "tr3_keeper_confirm",
        "cancelled": "kp_cancelled",
    }

    def created(self, svc, campaign, lang):
        rules = svc.channel_rules(campaign)[1]
        return render("sw_k_created_ruleset", lang,
                      ruleset={c: variant_name(rules.ruleset, c) for c in ("en", "zh")})

    def info(self, svc, campaign, gm, role, lang):
        body = render("camp_info_body", lang, keeper=gm,
                      role={c: role_name(role, c) for c in ("en", "zh")} if role else "—")
        rules = svc.channel_rules(campaign)[1]
        if rules.allow_other_ruleset:
            body += "\n" + render("pp_camp_other_allowed", lang,
                                  ruleset={c: variant_name(rules.ruleset, c) for c in ("en", "zh")})
        return body

    def playing(self, svc, campaign, user, role):
        context = svc.participant_context(user, svc.campaign(campaign))
        return context.investigator.name if context else None

    def find(self, svc, user, ref):
        if " (#" in ref:
            from apps.discord_bot.posts.option_labels import labels, numbered
            ref = labels([(str(i.id), i.name, numbered(i.name, i.id) if i.status == "ready" else i.name)
                          for i in svc.investigators.list(user)], read=ref)
        return svc.investigators.find(user, ref)

    def choices(self, svc, user):
        return [inv for inv in svc.investigators.list(user) if inv.status == "ready"]

    def notes(self, svc, campaign, character, lang):
        warnings = svc.join_warnings(campaign, character)
        return Notes(notes_text(warnings, lang), notes_text(public_join_notes(warnings), lang), svc.last_rejoin)

    def request_detail(self, character, lang):
        if character.imported_sheet:
            return ""
        return render("tr3_checked" if character.creation_validated else "tr3_unchecked", lang)

    def terms(self, tx, target, participants):
        return {"ticks": [name for _, iid, name in participants if target is None and held_ticks(tx, iid)]}

    def end_terms(self, tx, campaign):
        held = consequences(tx, campaign)
        return {"consequences": held} if held else {}

    def end_warning(self, terms, lang):
        lines = consequence_lines(terms.get("consequences", ()), lang, end=True)
        if terms["ticks"]:
            lines.insert(0, render("cs_k_end_ticks", lang, who=format_names(terms["ticks"])))
        return "\n".join(lines)

    def changes(self, old, now, renamed, lang):
        prior = {renamed.get(name, name) for name in old["ticks"]}
        changed = sorted(prior ^ set(now["ticks"]))
        return [render("camp_ticks_changed", lang, who=format_names(changed))] if changed else []
