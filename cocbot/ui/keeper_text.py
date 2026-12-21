"""Text for campaign and Keeper Console screens (no Discord dependency).

Everything here is pure formatting of service results, rendered in the
viewer's `/language` preference, so it can be unit-tested without discord.py.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from cocbot.campaigns.questions import WaitingQuestion
from cocbot.campaigns.rules import CampaignRules
from cocbot.campaigns.service import RESOURCES, Event, ResourceChange, RosterEntry, resource_max, resource_value
from cocbot.characters.service import ValidationError
from cocbot.i18n import Msg, label, render
from cocbot.rulesets import PULP
from cocbot.ui.pulp_text import keeper_pulp_field, pulp_event_detail, rules_pulp_summary


def mention(user_id: object) -> str:
    return f"<@{user_id}>"


def resource_name(field: str, lang: str) -> str:
    return render(f"res_{field}", lang)


def rules_summary(rules: CampaignRules, lang: str) -> str:
    pulp = rules_pulp_summary(rules, lang)       # '' for a standard 7e profile
    if not pulp and rules.luck_cap:              # the per-roll cap as a house rule in a 7e campaign (docs/PULP.md 2.20)
        pulp = render("pp_rules_cap_house", lang, cap=rules.luck_cap)
    core = f"{_rules_core(rules, lang)} · {pulp}" if pulp else _rules_core(rules, lang)
    text = f"{core} · {skill_cap_text(rules.skill_cap, lang)}"      # either ruleset
    if rules.improvement_on == "failure":                            # the house rule, when it is on
        text += " · " + render("b3_rules_failure", lang)
    if not rules.experience_packages:                               # said only when switched off
        text += " · " + render("xp_rules_off", lang)
    if not rules.age_modifiers:                                     # said only when switched off
        text += " · " + render("ag_rules_off", lang)
    if rules.pulp_low_hp and rules.ruleset == PULP:                 # said only when on (Pulp only)
        text += " · " + render("sw_p_rules_low_hp", lang)
    if rules.modern_game:                                            # said only when on
        text += " · " + render("b16h_rules_modern_pulp" if rules.ruleset == PULP else "b16h_rules_modern", lang)
    if rules.ruleset != PULP and rules.luck_spending:                # standard 7e Luck recovery comes with it
        text += " · " + render("lk_rules_recovery", lang)
    if getattr(rules, "mythos_hardened", False):                     # said only when on
        text += " · " + render("b16n_rules_hardened", lang)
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


def campaign_sheet_note(campaign_name: str, condition_labels: Sequence[str], lang: str) -> Tuple[str, str]:
    title = label("sheet_campaign_title", lang, 256, name=campaign_name)
    text = render("sheet_campaign_text", lang)
    if condition_labels:            # a dict: each language's own names (both languages)
        labels = condition_labels if isinstance(condition_labels, dict) else ", ".join(condition_labels)
        text += "\n" + render("sheet_conditions", lang, labels=labels)
    return title, text[:1024]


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
    from cocbot.pulp.states import hp_tag, keys_of        # the bot's states beside HP
    hp = resource_line(inv, lang)
    tag = hp_tag(keys_of(entry.conditions), lang)
    if tag:
        hp = hp.replace(" · ", tag + " · ", 1)
    line = f"**{inv.name}** ({mention(entry.participant.user_id)}) — {hp}"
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


WAITING_PAGE = 6


def _age(asked: datetime, now: datetime, lang: str) -> str:
    minutes = int((now - asked).total_seconds() // 60)
    days = minutes // (24 * 60)
    if minutes < 1:
        return render("wl_now", lang)
    if minutes < 60:
        return render("wl_minutes", lang, n=minutes)
    if days == 0:
        return render("wl_hours", lang, n=minutes // 60)
    return render("wl_yesterday", lang) if days == 1 else render("wl_days", lang, n=days)


def waiting_text(items: Sequence[WaitingQuestion], lang: str, start: int = 0) -> str:
    """One group on this page, with its own total and overflow."""
    if start >= len(items):
        return ""
    now = datetime.now(timezone.utc)
    title = "wl_players" if items[0].player_roll else "wl_title"
    lines = ["**" + render(title, lang, n=len(items)) + "**"]
    for item in items[start:start + WAITING_PAGE]:
        code = "wl_" + item.kind.replace(".", "_")
        phrase = render("sfa_payment", lang, left=item.subject) if item.kind == "payment" else render(code, lang)
        if item.kind == "opposed":
            phrase += f" <#{item.channel_id}>"
        if item.subject and item.kind != "payment":
            subject = " ".join(item.subject.split()).replace("`", "ʼ")
            phrase += " · `" + (subject if len(subject) <= 28 else subject[:27] + "…") + "`"
        age = _age(item.asked_at, now, lang)
        roll = " · " + render("wl_roll", lang, n=item.roll_id) if item.roll_id else ""
        if item.kind == "concealed" and item.channel_id:
            roll += f" · <#{item.channel_id}>"
        if lang == "both" and len(phrase + age + roll) > 65:
            age = _age(item.asked_at, now, "en")
        name = ""
        if item.name:
            clean = " ".join(item.name.split()).replace("`", "ʼ")
            room = max(4, min(32, 82 - len(phrase + age + roll)))
            name = "`" + (clean if len(clean) <= room else clean[:room - 1] + "…") + "` · "
        if item.guild_id and item.channel_id and item.message_id:
            phrase = f"[{phrase}](https://discord.com/channels/{item.guild_id}/{item.channel_id}/{item.message_id})"
        lines.append(f"{name}{phrase} · {age}{roll}")
    more = len(items) - start - WAITING_PAGE
    if more > 0:
        lines.append(render("wl_more", lang, n=more))
    return "\n".join(lines)


def roster_screen(campaign_name: str, entries: Sequence[RosterEntry], pending_count: int, rules_version: int,
                  rules: CampaignRules, role: str, lang: str, ended: bool = False) -> Screen:
    """``ended``: the campaign has ended: said first, and no invitation is offered."""
    lines = [roster_line(e, lang) for e in entries] or ([] if ended else [render("kp_roster_empty", lang)])
    if ended:
        lines.insert(0, render("cs_k_roster_ended", lang, campaign=campaign_name))
    if pending_count and not ended:
        lines.append("")
        lines.append(render("kp_pending", lang, count=pending_count))
    footer = render("kp_footer", lang, cap=skill_cap_msg(rules.skill_cap),
                    role={c: role_name(role, c) for c in ("en", "zh")})
    return Screen(label("kp_roster_title", lang, 256, name=campaign_name), "\n".join(lines)[:4000], (), footer[:2048])


def event_line(ev: Event, lang: str, names: Optional[Mapping[int, str]] = None,
               skills: Optional[Mapping[str, Mapping[str, str]]] = None) -> str:
    """One history line: '#12 · 2026-10-21 18:04 · @actor · Ada · HP 12 → 7 — reason'. ``skills``: skill names by
    language (cocbot.i18n.localized_names), so a sheet line names its skill in the reader's language."""
    params = {"old": ev.old_value or "", "new": ev.new_value or "", "ref": ev.reverts_event_id or "",
              "kind": ev.kind, "skill": ev.field or "", "field": ev.field or ""}      # a sheet line's field
    if ev.kind in ("invite", "deny", "assistant_add"):
        params["new"] = mention(ev.new_value)
    if ev.kind in ("remove", "assistant_remove"):
        params["old"] = mention(ev.old_value)
    if ev.kind in ("channel_link",):
        params["new"] = f"<#{ev.new_value}>"
    if ev.kind in ("channel_unlink",):
        params["old"] = f"<#{ev.old_value}>"
    if ev.kind == "concealed_roll" and (ev.new_value or "").startswith("["):
        from cocbot.i18n import decode_msgs, localize
        stored = decode_msgs(ev.new_value)                 # the line in the reader's language
        if stored:
            params["new"] = localize(stored[0], lang)
    if ev.kind in ("sanity_bout", "pulp_bout"):
        from cocbot.campaigns.sanity_bouts import bout_result
        params["new"] = bout_result(params["new"])
    cond_keys = getattr(ev, "cond_keys", None)
    if ev.kind == "b14m_carried":
        from cocbot.campaigns.sanity_bouts import explained_condition
        params["new"] = ", ".join(explained_condition(s, lang) for s in params["new"].split(", "))
    elif cond_keys is None and ev.field == "condition":
        cond_keys = (None, None)
    if cond_keys is not None or ev.kind == "sanity_insanity" or ev.kind == "sanity_withdrawn":
        # a condition the bot set, named by its key in the reader's language
        from cocbot.pulp.states import condition_name
        state_key, bot_key = cond_keys if cond_keys is not None else (None, ev.field)
        for k in ("old", "new"):
            if params[k]:
                params[k] = condition_name(state_key, bot_key, params[k], lang)
    if ev.kind == "dying_roll" and ev.new_value in ("held", "died"):
        params["new"] = {c: render(f"s1_ev_dying_{ev.new_value}", c) for c in ("en", "zh")}
    elif ev.kind == "dying_roll" and ev.new_value == "stale":     # the Dying mark no longer fitted
        params["new"] = {c: render("fx_x_ev_dying_stale", c, hp=ev.old_value) for c in ("en", "zh")}
    code = f"ev_{ev.kind}"
    if ev.kind == "fx18z_story":
        from cocbot.ui.quick_adjust_text import escape_markdown
        text = render(ev.kind, lang, box=render("b1_box_" + ev.field, lang),
                      old=escape_markdown(ev.old_value), new=escape_markdown(ev.new_value))
    elif ev.kind == "fx18z_key":
        def box(key):
            return render("b1_box_" + key, lang) if key != "—" else key
        text = render(ev.kind, lang, old=box(ev.old_value), new=box(ev.new_value))
    elif ev.field == "talent" and ev.kind in ("fx18z_talent", "revert"):
        action = "ev_pulp_talent_add" if ev.new_value else "ev_pulp_talent_remove"
        text = (render("ev_revert", lang, **params) + " · " if ev.kind == "revert" else "") + render(action, lang, **params)
    elif ev.kind == "hp_hit" and ev.field == "absorbed":
        text = render("con1b_absorbed", lang)
    elif ev.kind == "hp_hit" and ev.old_value in ("kill", "ignore"):
        text = render("fx18w_" + ev.old_value, lang, n=ev.new_value)
    elif ev.kind == "fx18w_understanding":
        text = render(ev.kind, lang)
    elif ev.kind == "revert" and ev.field == "insane_understanding":
        text = render(code, lang, **params) + " · " + render("fx18w_restored", lang)
    elif ev.kind == "fx18v_pow":
        text = render(ev.kind, lang, id=ev.ref_id, old=ev.old_value, new=ev.new_value)
    elif ev.kind == "revert" and ev.field == "pow":
        text = render(code, lang, **params) + " · " + render("ev_pulp_pow", lang, **params)
    elif ev.kind == "fx18q_treated":
        text = render(ev.kind, lang, id=ev.ref_id)
    elif ev.kind in ("fx17c2_died", "fx17c2_spared"):
        text = render(ev.kind, lang, name=ev.new_value)
    elif ev.kind == "revert" and ev.field == "hit":
        hit = render("con1b_absorbed" if ev.old_value == "0" else "ev_hp_hit", lang, new=ev.old_value)
        text = f"{render(code, lang, **params)}: {hit}"
    elif ev.kind == "revert" and ev.field in RESOURCES:
        what = render("ev_resource", lang, field=resource_name(ev.field, lang), old=ev.old_value, new=ev.new_value)
        text = f"{render(code, lang, **params)}: {what}"
    elif ev.kind == "revert" and ev.field == "believer":
        text = render(code, lang, **params) + " · " + render("fx17y_restored", lang)
    elif ev.kind == "revert":
        text = render(code, lang, **params)
    elif ev.kind == "belief":
        from cocbot.campaigns.belief import status
        text = status(ev.new_value == "1", lang) + (f" (#{ev.belief_source})" if ev.belief_source else "")
    elif ev.kind in ("resource", "luck_award"):
        text = render("ev_resource", lang, field=resource_name(ev.field or "", lang) if ev.field in RESOURCES else ev.field,
                      old=ev.old_value, new=ev.new_value)
    else:
        try:
            text = render(code, lang, skills, **params)
        except KeyError:
            text = render("ev_other", lang, kind=ev.kind)
    if ev.mp_before is not None:
        old, new = (0, ev.mp_before) if ev.kind == "revert" else (ev.mp_before, 0)
        text += " · " + render("ev_resource", lang, field=resource_name("mp", lang), old=old, new=new)
    if ev.belief_source is not None and ev.kind != "belief":
        text += " · " + render("fx17c3_believer", lang) + (f" (#{ev.belief_source})" if ev.belief_source else "")
    if ev.pulp_detail and ev.field == "luck":
        # the Pulp outcome the Keeper acts on (or would have seen in the public post), from the stored event
        extra = pulp_event_detail(ev.kind, ev.pulp_detail, lang)
        if extra:
            text += f" · {extra}"
    if ev.kind == "roll" and getattr(ev, "roll_detail", None):
        # a private roll's talent parts (declared, the Keeper's consequence, a replacement's part)
        from cocbot.ui.pulp_text import roll_event_detail
        extra = roll_event_detail(ev.roll_detail, lang)
        if extra:
            text += f" · {extra}"
    if ev.reverted_by_event_id is not None:
        text += render("ev_reverted_mark", lang)
    who = names.get(ev.investigator_id) if names and ev.investigator_id is not None else None
    stamp = ev.created_at[:16].replace("T", " ")
    parts = [f"#{ev.id}", stamp, mention(ev.actor_user_id)]
    if who:
        parts.append(f"**{who}**")
    line = " · ".join(parts) + f" · {text}"
    if ev.reason:
        from cocbot.ui.quick_adjust_text import reason_text
        line += f" — _{reason_text(ev.reason, lang)}_"
    return line


def history_text(events: Sequence[Event], lang: str, names: Optional[Mapping[int, str]] = None,
                 limit: int = 4000, skills: Optional[Mapping[str, Mapping[str, str]]] = None) -> str:
    if not events:
        return render("kp_no_history", lang)
    out: List[str] = []
    size = 0
    for ev in events:
        line = event_line(ev, lang, names, skills)
        if size + len(line) + 1 > limit:
            break
        out.append(line)
        size += len(line) + 1
    return "\n".join(out)


def detail_screen(entry: RosterEntry, recent: Sequence[Event], lang: str,
                  notes: Optional[Tuple[str, str]] = None,
                  skills: Optional[Mapping[str, Mapping[str, str]]] = None, day: Optional[str] = None) -> Screen:
    """``notes``: the "Keeper notes (from creation)" field stored when creation was finished from Review
    (apps.discord_bot.views.creation_notes_field: within the field limits, in the viewer's language)."""
    inv = entry.investigator
    resources = []
    for field in RESOURCES:
        value, maximum = resource_value(inv, field), resource_max(inv, field)
        v = "—" if value is None else str(value)
        resources.append(f"**{resource_name(field, lang)}** {v}" + (f" / {maximum}" if maximum is not None else ""))
    from cocbot.pulp.states import hp_tag, keys_of
    resources[0] += hp_tag(keys_of(entry.conditions), lang)
    conditions = ", ".join(f"`{c.shown(lang)}`" for c in entry.conditions) or render("kp_none", lang)
    title = inv.name + (f" — {inv.occupation}" if inv.occupation else "")
    pulp = keeper_pulp_field(inv, lang)          # Pulp heroes: archetype and talents, built to fit
    fields = (
        (render("kp_detail_resources", lang), "\n".join(resources + ([day] if day else []))),   # the day
        *([pulp] if pulp is not None else []),
        (render("kp_detail_conditions", lang), conditions[:1024]),
        *([(notes[0][:256], notes[1][:1024])] if notes is not None else []),
        (render("kp_recent", lang), history_text(recent, lang, limit=1024, skills=skills)),
    )
    return Screen(title[:256], render("kp_detail_player", lang, user=mention(entry.participant.user_id)), fields)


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


def parse_adjust(raw: Mapping[str, str], current: Mapping[str, Optional[int]]) -> Dict[str, int]:
    """Turn Keeper input into absolute values: '7' sets, '+2' / '-3' change, blank keeps.

    Range checks against maxima happen in the service.
    """
    out: Dict[str, int] = {}
    for field, text in raw.items():
        text = (text or "").strip().replace(" ", "")
        if not text:
            continue
        sign = text[0] if text[0] in "+-" else ""
        digits = text[1:] if sign else text
        if not (digits.isascii() and digits.isdigit()) or len(digits) > 3:     # ASCII digits only
            raise ValidationError(Msg("adjust_invalid", field=field.upper()))
        n = int(digits)
        if sign:
            base = current.get(field)
            if base is None:
                raise ValidationError(Msg("resource_unknown_max", field=field.upper()))
            n = base + n if sign == "+" else base - n
        out[field] = n
    return out


def parse_user_id(text: object) -> str:
    """Accept '<@123>', '<@!123>' or '123'."""
    s = str(text or "").strip()
    if s.startswith("<@") and s.endswith(">"):
        s = s[2:-1].lstrip("!")
    if not s.isdigit():
        raise ValidationError(Msg("user_mention_invalid"))
    return s
