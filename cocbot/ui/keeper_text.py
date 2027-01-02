"""Text for campaign and Keeper Console screens (no Discord dependency).

Everything here is pure formatting of service results, rendered in the
viewer's `/language` preference, so it can be unit-tested without discord.py.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Mapping, Optional, Sequence, Tuple

from cocbot import event_kinds as ek
from cocbot.campaigns import waiting
from cocbot.campaigns.rules import CampaignRules
from cocbot.campaigns.records import RESOURCES, Event, ResourceChange, resource_max, resource_value
from cocbot.campaigns.roster import RosterEntry
from engine.table import shown_ids
from engine.errors import ValidationError
from engine.table import console_text
from engine.text.post_text import escape_markdown, split_message
from engine.text import limits
from engine.text.i18n import Msg, label, render, decode_msgs, localize, timestamp
from cocbot.rulesets import PULP
from cocbot.ui.pulp_text import keeper_pulp_field, pulp_event_detail, roll_event_detail, rules_pulp_summary


def reason_text(reason: str, lang: str) -> str:
    # History stores the generated English reason, including on older rolls: the footer and the two reasons
    # this game writes with a roll number (insane talent damage, a non-player character's damage).
    head, sep, rest = reason.partition(" · ")
    prefix = render("roll_footer", "en", id="")
    if sep and head.startswith(prefix) and shown_ids.normalise(head[len(prefix):]) is not None:
        return render("roll_footer", lang, id=head[len(prefix):]) + sep + rest
    for key in ("fx17d2_reason", "fx18x_npc_reason"):
        prefix = render(key, "en", id="")
        if reason.startswith(prefix) and shown_ids.normalise(reason[len(prefix):]) is not None:
            return render(key, lang, id=reason[len(prefix):])
    return reason


def resource_name(field: str, lang: str) -> str:
    return render(f"res_{field}", lang)


def rules_summary(rules: CampaignRules, lang: str) -> str:
    pulp = rules_pulp_summary(rules, lang)       # '' for a standard 7e profile
    if not pulp and rules.luck_cap:              # the per-roll cap as a house rule in a 7e campaign (docs/PULP.md 2.20)
        pulp = render("pp_rules_cap_house", lang, cap=rules.luck_cap)
    core = f"{_rules_core(rules, lang)} · {pulp}" if pulp else _rules_core(rules, lang)
    text = f"{core} · {skill_cap_text(rules.skill_cap, lang)}"      # either ruleset
    text += " · " + render("b3_rules_failure" if rules.improvement_on == "failure" else "rules_success", lang)
    text += " · " + render("rules_packages_on" if rules.experience_packages else "xp_rules_off", lang)
    if rules.ruleset != PULP or rules.allow_other_ruleset:
        text += " · " + render("rules_age_on" if rules.age_modifiers else "ag_rules_off", lang)
    if rules.ruleset == PULP:
        text += " · " + render("sw_p_rules_low_hp" if rules.pulp_low_hp else "rules_low_hp_off", lang)
    modern = "b16h_rules_modern_pulp" if rules.ruleset == PULP else "b16h_rules_modern"
    text += " · " + render(modern if rules.modern_game else "rules_modern_off", lang)
    if rules.ruleset != PULP and rules.luck_spending:                # standard 7e Luck recovery comes with it
        text += " · " + render("lk_rules_recovery", lang)
    text += " · " + render("b16n_rules_hardened" if rules.mythos_hardened else "rules_hardened_off", lang)
    return text


def skill_cap_text(cap: int, lang: str) -> str:
    """A campaign's cap on starting skills in words (0: no cap)."""
    msg = skill_cap_msg(cap)
    return render(msg.code, lang, **msg.params)


def skill_cap_msg(cap: int) -> Msg:
    """The same words as a message, for a parameter of another message (rendered in each language with
    it, so a bilingual line never carries both languages' cap text twice)."""
    return Msg("ha_rules_cap_on", cap=cap) if cap else Msg("ha_rules_cap_off")


def _rules_core(rules: CampaignRules, lang: str) -> str:
    return render("rules_summary", lang, critical=f"{rules.critical_max:02d}",
                  fumble=render(f"rules_fumble_{rules.fumble}", lang),
                  visibility=render("rules_vis_public", lang),     # a stored private rule reads as public
                  luck=render("rules_on" if rules.luck_spending else "rules_off", lang))


def role_name(role: str, lang: str) -> str:
    return render(f"kp_role_{role}", lang)


def sheet_conditions(conditions, lang: str) -> str:
    if not conditions:
        return ""
    labels = {c: ", ".join(x.shown(c) for x in conditions) for c in ("en", "zh")}
    return render("sheet_conditions", lang, labels=labels)


def campaign_sheet_note(campaign_name: str, conditions, lang: str) -> Tuple[str, str]:
    title = label("sheet_campaign_title", lang, 256, name=campaign_name)
    text = render("sheet_campaign_text", lang)
    if conditions:
        text += "\n" + sheet_conditions(conditions, lang)
    return title, text


def resource_line(inv, lang: str) -> str:
    parts = []
    for field in RESOURCES:
        value, maximum = resource_value(inv, field), resource_max(inv, field)
        v = "—" if value is None else str(value)
        parts.append(f"{resource_name(field, lang)} {v}" + (f"/{maximum}" if maximum is not None and field != "luck"
                                                            else ""))
    return " · ".join(parts)


def roster_line(entry: RosterEntry, lang: str) -> str:
    inv = entry.investigator
    from cocbot.pulp.condition_text import hp_tag
    from cocbot.pulp.states import keys_of        # the bot's states beside HP
    hp = resource_line(inv, lang)
    tag = hp_tag(keys_of(entry.conditions), lang)
    if tag:
        hp = hp.replace(" · ", tag + " · ", 1)
    line = f"**{inv.name}** ({console_text.mention(entry.participant.user_id)}) — {hp}"
    others = [c for c in entry.conditions if getattr(c, "state_key", None) is None]
    if others:
        line += " · " + ", ".join(f"`{c.shown(lang)}`" for c in others)
    return line


@dataclass(frozen=True)
class Screen:
    """Embed-shaped text: title, description, (name, value) fields, footer."""
    title: str
    description: str
    fields: Tuple[Tuple[str, str], ...] = ()
    footer: str = ""


def waiting_feed(conn, campaign, character, viewer, lang):
    """Present the visible reminders with this game's labels, amounts and recovery command."""
    items = list(waiting.keeper_waiting(conn, campaign, character, keeper=viewer))
    shown = shown_ids.shown_many(conn, (item.roll_id for item in items if item.roll_id))
    for item in items:
        payment = item.kind == "payment"
        instruction = ""
        if item.concealed:
            instruction = "wl_other_roll" if item.other_roller else "wl_own_roll"
        elif item.private:
            instruction = "wl_own_prompt" if item.private_to == str(viewer) else "waiting_private"
        code = "sfa_payment" if payment else "wl_" + item.kind.replace(".", "_")
        if item.kind == "push_failed" and item.can_reopen:
            code = "wl_casting"
        if item.kind == "involuntary" and item.can_reopen:
            from cocbot.campaigns.sanity_loss import continued_bout
            if not continued_bout(conn, item.roll_id):
                code = "wl_involuntary_loss"
        yield console_text.Waiting(
            item.kind, code,
            {"left": item.subject} if payment else {}, decision=item.question_id, asked_at=item.asked_at,
            name=item.name, subject="" if payment else item.subject, player_roll=item.player_roll,
            guild=item.guild_id, channel=item.channel_id, public_post=item.message_id, number=shown.get(item.roll_id),
            reopen=render("wl_roll", lang, n=shown[item.roll_id]) if item.roll_id and item.can_reopen and not item.other_roller else "",
            instruction=instruction, key=item.key,
            joint=f"attack:{item.roll_id}:{item.message_id}"
            if item.roll_id and item.message_id and item.kind in ("swap", "defence") else "")


def roster_screen(campaign_name: str, entries: Sequence[RosterEntry], pending_count: int, rules_version: int,
                  rules: CampaignRules, role: str, lang: str, ended: bool = False,
                  requests: Sequence[str] = (), requests_after: Sequence[str] = ()) -> Screen:
    """``ended``: the campaign has ended: said first, and no invitation is offered. ``requests``: the numbered
    applicant lines over the request menu, under the count; ``requests_after``: lines for those past the menu.
    The requests are fields, which the waiting list keeps whatever it adds (``_request_fields``)."""
    lines = [roster_line(e, lang) for e in entries] or ([] if ended else [render("kp_roster_empty", lang)])
    if ended:
        lines.insert(0, render("cs_k_roster_ended", lang, campaign=campaign_name))
    title = label("kp_roster_title", lang, limits.TITLE, name=campaign_name)
    footer = limits.fit(render("kp_footer", lang,
                               role={c: role_name(role, c) for c in ("en", "zh")}), limits.FOOTER, separators=())
    fields = ()
    if pending_count and not ended:
        fields = _request_fields(render("kp_pending", lang, count=pending_count), requests, requests_after,
                                 limits.EMBED_TOTAL - limits.DESCRIPTION - len(title) - len(footer), lang)
    return Screen(title, limits.fit("\n".join(lines), 4000), fields, footer)


def _request_fields(count, requests, after, room, lang):
    """The count names the first field, then as many applicant lines as fit, in order from 1, and one line for those
    only in the menu. The waiting list (engine/discord/waiting.py::_prepend) caps the description, adds its overflow
    after these fields and shortens from the last field: ``room`` holds these fields with every later field at its
    shortest (a one-character name and value), so nothing it does can reach them."""
    for shown in range(len(requests), -1, -1):
        unlisted = [render("kp_requests_unlisted", lang, count=len(requests) - shown)] if shown < len(requests) else []
        parts = split_message("\n".join((*requests[:shown], *unlisted, *after)), limits.FIELD_VALUE)
        if not parts:
            return ((count, "\u200b"),)
        fields = ((count, parts[0]), *(("\u200b", part) for part in parts[1:]))
        later = limits.FIELDS - len(fields)
        if sum(len(name) + len(value) for name, value in fields) + 2 * later <= room or not shown:
            return fields


def event_line(ev: Event, lang: str, names: Optional[Mapping[int, str]] = None,
               skills: Optional[Mapping[str, Mapping[str, str]]] = None, *, time_style: Optional[str] = "f") -> str:
    """One History line. The revert menu identifies it by number alone. ``skills``: skill names by
    language (engine.text.i18n.localized_names), so a sheet line names its skill in the reader's language."""
    params = {"old": ev.old_value or "", "new": ev.new_value or "", "ref": ev.reverts_event_id or "",
              "kind": ev.kind, "skill": ev.field or "", "field": ev.field or ""}      # a sheet line's field
    if ev.kind in (ek.INVITE, ek.DENY, ek.ASSISTANT_ADD):
        params["new"] = console_text.mention(ev.new_value)
    if ev.kind in (ek.REMOVE, ek.ASSISTANT_REMOVE):
        params["old"] = console_text.mention(ev.old_value)
    if ev.kind in (ek.CHANNEL_LINK,):
        params["new"] = f"<#{ev.new_value}>"
    if ev.kind in (ek.CHANNEL_UNLINK,):
        params["old"] = f"<#{ev.old_value}>"
    if ev.kind == ek.CONCEALED_ROLL and (ev.new_value or "").startswith("["):
        stored = decode_msgs(ev.new_value)                 # the line in the reader's language
        if stored:
            params["new"] = localize(stored[0], lang)
    if ev.kind in (ek.SANITY_BOUT, ek.PULP_BOUT):
        from cocbot.campaigns.sanity_bouts import bout_result
        params["new"] = bout_result(params["new"])
    cond_keys = getattr(ev, "cond_keys", None)
    if ev.kind == ek.MARKS_CARRIED:
        from cocbot.campaigns.sanity_bouts import explained_condition
        params["new"] = ", ".join(explained_condition(s, lang) for s in params["new"].split(", "))
    elif cond_keys is None and ev.field == "condition":
        cond_keys = (None, None)
    if cond_keys is not None or ev.kind == ek.SANITY_INSANITY or ev.kind == ek.SANITY_WITHDRAWN:
        # a condition the bot set, named by its key in the reader's language
        from cocbot.pulp.condition_text import condition_name
        state_key, bot_key = cond_keys if cond_keys is not None else (None, ev.field)
        for k in ("old", "new"):
            if params[k]:
                params[k] = condition_name(state_key, bot_key, params[k], lang)
    if ev.kind == ek.DYING_ROLL and ev.new_value in ("held", "died"):
        params["new"] = {c: render(f"s1_ev_dying_{ev.new_value}", c) for c in ("en", "zh")}
    elif ev.kind == ek.DYING_ROLL and ev.new_value == "stale":     # the Dying mark no longer fitted
        params["new"] = {c: render("fx_x_ev_dying_stale", c, hp=ev.old_value) for c in ("en", "zh")}
    code = f"ev_{ev.kind}"
    if ev.kind == ek.SANITY_INT_AFTER and ev.int_attempt != "pushed":
        code = "ev_sanity_int_success"
    elif ev.kind == ek.PULP_AUGMENT_SAN and ev.old_value is None:
        code = "ev_pulp_augment_no_cost"
    if ev.kind == ek.SHEET_STORY:
        text = render(ev.kind, lang, box=render("b1_box_" + ev.field, lang),
                      old=escape_markdown(ev.old_value), new=escape_markdown(ev.new_value))
    elif ev.kind == ek.SHEET_KEY_CONNECTION:
        def box(key):
            return render("b1_box_" + key, lang) if key != "—" else key
        text = render(ev.kind, lang, old=box(ev.old_value), new=box(ev.new_value))
    elif ev.field == "talent" and ev.kind in (ek.KEEPER_TALENT, ek.REVERT):
        action = "ev_pulp_talent_add" if ev.new_value else "ev_pulp_talent_remove"
        text = (render("ev_revert", lang, **params) + " · " if ev.kind == ek.REVERT else "") + render(action, lang, **params)
    elif ev.kind == ek.HP_HIT and ev.field == "absorbed":
        text = render("con1b_absorbed", lang)
    elif ev.kind == ek.HP_HIT and ev.old_value in ("kill", "ignore"):
        text = render("fx18w_" + ev.old_value, lang, n=ev.new_value)
    elif ev.kind == ek.UNDERSTANDING_USED:
        text = render(ev.kind, lang)
    elif ev.kind == ek.REVERT and ev.field == "insane_understanding":
        text = render(code, lang, **params) + " · " + render("fx18w_restored", lang)
    elif ev.kind == ek.LUCK_POW_GAIN:
        text = render(ev.kind, lang, id=ev.ref_id, old=ev.old_value, new=ev.new_value)
    elif ev.kind == ek.REVERT and ev.field == "pow":
        text = render(code, lang, **params) + " · " + render("ev_pulp_pow", lang, **params)
    elif ev.kind == ek.PSYCHOANALYSIS_LUCK:
        text = render(ev.kind, lang, id=ev.ref_id)
    elif ev.kind in (ek.FIRST_AID_DIED, ek.FIRST_AID_SPARED):
        text = render(ev.kind, lang, name=ev.new_value)
    elif ev.kind == ek.REVERT and ev.field == "hit":
        hit = render("con1b_absorbed" if ev.old_value == "0" else "ev_hp_hit", lang, new=ev.old_value)
        text = f"{render(code, lang, **params)}: {hit}"
    elif ev.kind == ek.REVERT and ev.field in RESOURCES:
        what = render("ev_resource", lang, field=resource_name(ev.field, lang), old=ev.old_value, new=ev.new_value)
        text = f"{render(code, lang, **params)}: {what}"
    elif ev.kind == ek.REVERT and ev.field == "believer":
        text = render(code, lang, **params) + " · " + render("fx17y_restored", lang)
    elif ev.kind == ek.REVERT:
        text = render(code, lang, **params)
    elif ev.kind == ek.BELIEF:
        from cocbot.campaigns.belief import status
        text = status(ev.new_value == "1", lang) + (f" (#{ev.belief_source})" if ev.belief_source else "")
    elif ev.kind in (ek.RESOURCE, ek.LUCK_AWARD):
        text = render("ev_resource", lang, field=resource_name(ev.field or "", lang) if ev.field in RESOURCES else ev.field,
                      old=ev.old_value, new=ev.new_value)
    else:
        try:
            text = render(code, lang, skills, **params)
        except KeyError:
            text = render("ev_other", lang, kind=ev.kind)
    if ev.mp_before is not None:
        old, new = (0, ev.mp_before) if ev.kind == ek.REVERT else (ev.mp_before, 0)
        text += " · " + render("ev_resource", lang, field=resource_name("mp", lang), old=old, new=new)
    if ev.belief_source is not None and ev.kind != ek.BELIEF:
        text += " · " + render("fx17c3_believer", lang) + (f" (#{ev.belief_source})" if ev.belief_source else "")
    if ev.pulp_detail and ev.field == "luck":
        # the Pulp outcome the Keeper acts on (or would have seen in the public post), from the stored event
        extra = pulp_event_detail(ev.kind, ev.pulp_detail, lang)
        if extra:
            text += f" · {extra}"
    if ev.kind == ek.ROLL and getattr(ev, "roll_detail", None):
        # a private roll's talent parts (declared, the Keeper's consequence, a replacement's part)
        extra = roll_event_detail(ev.roll_detail, lang, ev.roll_references)
        if extra:
            text += f" · {extra}"
    if ev.reverted_by_event_id is not None:
        text += render("ev_reverted_mark", lang)
    who = names.get(ev.investigator_id) if names and ev.investigator_id is not None else None
    parts = [f"#{ev.id}"]
    if time_style:
        parts.append(timestamp(ev.created_at, time_style))
    parts.append(console_text.mention(ev.actor_user_id))
    if who:
        parts.append(f"**{who}**")
    line = " · ".join(parts) + f" · {text}"
    if ev.reason:
        line += f" — _{reason_text(ev.reason, lang)}_"
    return line


def history_text(events: Sequence[Event], lang: str, names: Optional[Mapping[int, str]] = None,
                 limit: int = 4000, skills: Optional[Mapping[str, Mapping[str, str]]] = None) -> str:
    if not events:
        return render("history_empty", lang)
    out: List[str] = []
    size = 0
    for ev in events:
        line = event_line(ev, lang, names, skills, time_style="R")
        if size + len(line) + 1 > limit:
            if not out:
                return limits.fit(line, limit, separators=())
            break
        out.append(line)
        size += len(line) + 1
    return "\n".join(out)


def detail_screen(entry: RosterEntry, recent: Sequence[Event], lang: str,
                  notes: Optional[Tuple[str, str]] = None,
                  skills: Optional[Mapping[str, Mapping[str, str]]] = None, day: Optional[str] = None) -> Screen:
    """``notes``: the "Keeper notes (from creation)" field stored when creation was finished from Review
    (apps.discord_bot.sheet.sheet_view.creation_notes_field: within the field limits, in the viewer's language)."""
    inv = entry.investigator
    resources = []
    for field in RESOURCES:
        value, maximum = resource_value(inv, field), resource_max(inv, field)
        v = "—" if value is None else str(value)
        resources.append(f"**{resource_name(field, lang)}** {v}" + (f" / {maximum}" if maximum is not None else ""))
    from cocbot.pulp.condition_text import hp_tag
    from cocbot.pulp.states import keys_of
    resources[0] += hp_tag(keys_of(entry.conditions), lang)
    conditions = ", ".join(f"`{c.shown(lang)}`" for c in entry.conditions) or render("kp_none", lang)
    title = inv.name + (f" — {inv.occupation}" if inv.occupation else "")
    pulp = keeper_pulp_field(inv, lang)          # Pulp heroes: archetype and talents, built to fit
    fields = (
        (render("kp_detail_resources", lang), "\n".join(resources + ([day] if day else []))),   # the day
        *([pulp] if pulp is not None else []),
        (render("kp_detail_conditions", lang), limits.fit(conditions, limits.FIELD_VALUE)),
        *([(limits.fit(notes[0], limits.FIELD_NAME, separators=()), limits.fit(notes[1], limits.FIELD_VALUE))]
          if notes is not None else []),
        (render("kp_recent", lang), history_text(recent, lang, limit=limits.FIELD_VALUE, skills=skills)),
    )
    return Screen(limits.fit(title, limits.TITLE, separators=()), render("kp_detail_player", lang, user=console_text.mention(entry.participant.user_id)), fields)


def change_lines(changes: Sequence[ResourceChange], lang: str) -> List[str]:
    out = []
    for c in changes:
        maximum = f" / {c.maximum}" if c.maximum is not None and c.field != "luck" else ""
        line = render("kp_change_line", lang, field=resource_name(c.field, lang),
                      old="—" if c.old is None else c.old, new=c.new, max=maximum)
        if c.new == 0:
            line += render("kp_reaches_zero", lang)
        out.append(f"• {line}")
    return out


def parse_user_id(text: object) -> str:
    """Accept '<@123>', '<@!123>' or '123'."""
    s = str(text or "").strip()
    if s.startswith("<@") and s.endswith(">"):
        s = s[2:-1].lstrip("!")
    if not s.isdigit():
        raise ValidationError(Msg("user_mention_invalid"))
    return s
