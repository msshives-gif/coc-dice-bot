"""Leave, remove and end. Re-read the same terms under the answering transaction."""
from __future__ import annotations

import json

from engine import launch
from engine.table import pings
from engine.discord import decisions, decision_types, replies
from engine.discord.campaign_screen import key, screen, text
from engine.discord.channels import gm_mention, post_channels
from engine.errors import CharacterError, InvalidState
from engine.storage import campaigns, questions
from engine.storage.channel_links import thread_parent
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.storage.requests import current
from engine.table import audience, results
from engine.table.campaign_terms import campaign_terms
from engine.table.console_text import mention
from engine.table.lifecycle import check_end, closing, end as end_campaign
from engine.table.records import LinkNotice, Post
from engine.table.roster import roster
from engine.text import limits
from engine.text.i18n import Msg, label


def _read(tx, cid, kind, actor, target):
    svc = roster(tx)
    if kind == "unlink":
        camp, _ = check_end(tx, actor, cid)
        if str(target) not in map(str, campaigns.channels(tx, cid)):
            raise InvalidState(Msg(key("review_terms")))
        return dict(terms=dict(name=camp.name, cid=cid, place=str(target),
                               **screen().unlink_terms(tx, cid, target)))
    if kind == "end":
        camp, _ = check_end(tx, actor, cid)
    else:
        if kind == "leave":
            svc.check_leave(actor, cid)
            target = actor
        else:
            if not str(target).isdecimal():
                raise InvalidState(Msg(key("missing_target")))
            svc.check_remove(actor, cid, target)
        camp = svc.campaign(cid)
    reading = campaign_terms(tx, camp, target, screen().character_key, screen().terms)
    if kind == "end":
        reading["terms"].update(screen().end_terms(tx, cid))
        if screen().warn_secrets and (count := results.unrevealed(tx, cid)):
            reading["terms"]["unrevealed"] = count
    if warning := screen().confirmation_warning(tx, cid, kind, target):
        reading["terms"]["warning"] = warning
    return reading


def format_names(names):
    return ", ".join(f"**{n}**" for n in names) or "—"


def _prompt(kind, terms, lang):
    camp = terms["name"]
    if kind == "unlink":
        return screen().unlink_warning(terms, lang)
    if kind == "leave":
        name = terms["members"][0]["name"]
        if name and "leave_character" in screen().words:
            return text("leave_character", lang, campaign=camp, name=name)
        return text("leave_confirm", lang, campaign=camp)
    if kind == "remove":
        member, = terms["members"]
        user = mention(member["user"])
        if member["state"] == "invited":
            return text("revoke_invite", lang, user=user, campaign=camp)
        if member["state"] == "requested":
            pending = member["pending"] or {}
            if not pending.get("name"):
                return text("close_request_plain", lang, user=user, campaign=camp)
            return text("close_request", lang, user=user, campaign=camp, who=format_names([screen().display_name(pending["name"])]))
        return text("remove_player", lang, user=user, campaign=camp)
    names = [screen().display_name(m["name"]) for m in terms["members"]]
    prompt = text("end_confirm", lang, campaign=camp, n=len(names), who=format_names(names), id=terms["cid"])
    for state, code in (("requested", "end_requests"), ("invited", "end_invites")):
        users = [mention(m["user"]) for m in terms["pending"] if m["state"] == state]
        if users:
            prompt += "\n" + text(code, lang, n=len(users), who=", ".join(users))
    if extra := screen().end_warning(terms, lang):
        prompt += "\n" + extra
    return prompt


def _rename(before, after):
    """Only the name changed, on the same participant or pending request."""
    if not before or not after:
        return None
    was, now = before.get("pending") or before, after.get("pending") or after
    if not was.get(screen().character_key) or not was.get("name") or not now.get("name"):
        return None
    renamed = dict(was, name=now["name"])
    if (dict(before, pending=renamed) if before.get("pending") else renamed) == after:
        return was["name"], now["name"]


def _changes(old, now, lang):
    review = text("review_terms", lang)
    if not isinstance(old, dict) or old.keys() != now.keys() or old["cid"] != now["cid"]:
        return review
    lines = []
    if old["name"] != now["name"]:
        lines.append(text("name_changed", lang, campaign=now["name"]))
    try:
        before = {m["user"]: m for m in old["members"]}
        after = {m["user"]: m for m in now["members"]}
        names, renamed = [], {}
        for user in sorted(before.keys() | after.keys()):
            if before.get(user) == after.get(user):
                continue
            member = after.get(user)
            if rename := _rename(before.get(user), member):
                former, current_name = rename
                renamed[former] = current_name
                lines.append(text("character_renamed", lang, old=former, new=current_name))
            elif member and member["state"] in ("invited", "requested"):
                code = "invite_changed" if member["state"] == "invited" else "request_changed"
                lines.append(text(code, lang, user=mention(user)))
            else:
                affected = [screen().display_name(m["name"]) for m in (before.get(user), member) if m and m.get("name")]
                names.extend(dict.fromkeys(affected or [mention(user)]))
        if names:
            lines.append(text("members_changed", lang, who=format_names(names)))
        for state, added, gone in (("requested", "request_changed", "request_gone"),
                                   ("invited", "invite_changed", "invite_gone")):
            prior = {m["user"]: m for m in old.get("pending", ()) if m["state"] == state}
            latest = {m["user"]: m for m in now.get("pending", ()) if m["state"] == state}
            for user in sorted(prior.keys() | latest.keys()):
                if prior.get(user) != latest.get(user):
                    lines.append(text(added if user in latest else gone, lang, user=mention(user)))
        lines.extend(screen().changes(old, now, renamed, lang))
    except (KeyError, TypeError, AttributeError):
        return review
    return "\n".join(lines) or review


def _snapshot(kind, data, reading, lang, channel, *, previous=None):
    prompt = _prompt(kind, reading["terms"], lang)
    if warning := reading["terms"].get("warning"):
        prompt += "\n" + (warning[lang] if isinstance(warning, dict) else warning)
    if previous:
        old = (previous.snapshot or {}).get("terms")
        prompt = _changes(old, reading["terms"], lang) + "\n" + prompt
    snapshot = dict(data=data, prompt=prompt, premises=None, sets=None, amounts=None, **reading)
    if parent := thread_parent(channel):
        snapshot["thread"] = {str(channel): parent}
    return snapshot


async def _confirm_command(interaction, ctx, camp, data, kind) -> None:
    channel = ctx.channel_id
    if channel is None and (request := current.get()) is not None:
        channel = request.channel
    try:
        with get_conn(ctx.db_path) as conn, one_tx(conn) as tx:
            reading = _read(tx, camp.id, kind, ctx.owner_id, data.get("target"))
            snapshot = _snapshot(kind, data, reading, ctx.lang, channel)
            owner = "opener" if kind == "leave" else screen().gm_audience
            question = questions.ask(tx, "campaign." + kind, json.dumps(snapshot, ensure_ascii=False), owner,
                                     campaign=camp.id, user=ctx.owner_id, channel=channel)
    except CharacterError as exc:
        return await replies.reply_error(interaction, exc, ctx.db_path)
    await decisions.send(interaction, ctx.db_path, [question], ctx.lang)


async def confirm_leave(interaction, ctx, camp):
    await _confirm_command(interaction, ctx, camp, dict(guild=ctx.guild_id, target=interaction.user.id, reason=None),
                           "leave")


async def confirm_remove(interaction, ctx, camp, user, reason):
    await _confirm_command(interaction, ctx, camp, dict(guild=ctx.guild_id, target=user.id, reason=reason), "remove")


async def confirm_unlink(interaction, ctx, camp, place, parent, *, forum=False):
    data = dict(target=str(place), parent=parent)
    if forum:
        data["forum"] = True
    await _confirm_command(interaction, ctx, camp, data, "unlink")


async def confirm_end(interaction, ctx, camp, names=None):
    await _confirm_command(interaction, ctx, camp, dict(guild=ctx.guild_id), "end")


def _data(ask):
    data = (ask.snapshot or {}).get("data")
    return data if isinstance(data, dict) else {}


def _target(ask):
    if ask.kind == "campaign.unlink":
        return _data(ask)["target"]
    if ask.kind == "campaign.leave":
        return ask.user
    if ask.kind == "campaign.remove":
        target = _data(ask).get("target")
        if str(target).isdecimal():
            return target
        terms = (ask.snapshot or {}).get("terms")
        members = terms.get("members") if isinstance(terms, dict) else None
        if isinstance(members, list) and len(members) == 1 and isinstance(members[0], dict):
            return members[0].get("user")
    return None


def _draw(ask, viewer, lang):
    return decision_types.Drawn((ask.snapshot or {}).get("prompt") or "", decision_types.confirmation(
        label(key("confirm"), lang, 80), label(key("cancel"), lang, 80), danger=True, emoji="✔️"))


def _still(tx, ask, presser):
    camp = campaigns.record(tx, ask.campaign)
    if not camp or camp[2] != "active":
        raise InvalidState(Msg(key("inactive")))
    kind = ask.kind.split(".", 1)[1]
    reading = _read(tx, ask.campaign, kind, presser, _target(ask))
    def comparable(field, value):
        if (field == "terms" and isinstance(value, dict) and kind in ("leave", "remove")
                and screen().informational_warning):
            return {k: v for k, v in value.items() if k != "warning"}
        return value

    if (not ask.snapshot or not ask.snapshot.get("prompt")
            or kind == "remove" and _data(ask).get("target") != _target(ask)
            or any(comparable(field, ask.snapshot.get(field)) != comparable(field, value)
                   for field, value in reading.items())):
        return decision_types.Changed(reading)
    return None


def _again(ask, reading, lang):
    data = _data(ask)
    if ask.kind == "campaign.remove":
        data = dict(data, target=_target(ask))
    return _snapshot(ask.kind.split(".", 1)[1], data, reading, lang, ask.channel, previous=ask)


def _leave(call):
    tx, cid, presser, lang = call.tx, call.ask.campaign, call.presser, call.lang
    svc = roster(tx)
    camp = svc.campaign(cid)
    p = svc.seat(cid, presser)
    name = svc._owned(presser, p.character_id, None).name if p else None
    cleanup = screen().leave_cleanup(call, p.character_id) if p else None
    private = screen().leave_receipt(tx, cid, presser, lang)
    svc.leave(presser, cid)
    gm = gm_mention(tx, cid)
    carries = screen().leave_line(tx, p.character_id, cid, lang) if p else None
    if not p and (line := getattr(screen(), "seatless_line", None)):
        carries = line(tx, cid, lang)
    user = mention(presser)
    post = (text("post_left", lang, name=name, user=user, campaign=camp.name, gm=gm) if name
            else text("post_left_none", lang, user=user, campaign=camp.name, gm=gm))
    reply = text("left", lang, campaign=camp.name)
    if private:
        reply += "\n" + private
    if carries:
        post, reply = f"{post}\n{carries}", f"{reply}\n{carries}"
    # Keep short departures on one message. The sender splits longer lists of work.
    if (carries and getattr(screen(), "multipart_departures", False)
            or (carries or private) and max(len(post), len(reply)) > limits.MESSAGE):
        return decision_types.Outcome(reply, (Post(post, cid),), stored="leave", after_commit=cleanup)
    public = Post(limits.fit(post, limits.MESSAGE), campaign=cid)
    return decision_types.Outcome(limits.fit(reply, limits.MESSAGE), (public,), stored="leave", after_commit=cleanup)


def _remove(call):
    tx, cid, lang = call.tx, call.ask.campaign, call.lang
    data = call.ask.snapshot.get("data") or {}
    target = data["target"]
    svc = roster(tx)
    camp = svc.campaign(cid)
    p = svc.seat(cid, target)
    character = svc._character(p.character_id) if p else None
    cleanup = screen().leave_cleanup(call, p.character_id) if p else None
    svc.remove_player(call.presser, cid, target, reason=data.get("reason"))
    state = call.ask.snapshot["terms"]["members"][0]["state"]
    if state in ("invited", "requested"):
        code = "invite_revoked" if state == "invited" else "request_closed"
        reply = text(code, lang, user=mention(target), campaign=camp.name)
        return decision_types.Outcome(reply, (Post(reply, cid, notify=pings.recipients(call.presser, waiting=(target,))),), stored="remove")
    carries = screen().leave_line(tx, character.id, cid, lang) if character else None
    named = {c: text("post_removed_name", c, name=character.name) if character else "" for c in ("en", "zh")}
    post = text("post_removed", lang, user=mention(target), campaign=camp.name, name=named)
    if carries and getattr(screen(), "multipart_departures", False):
        reply = text("removed", lang, user=mention(target), campaign=camp.name)
        notice = Post(f"{post}\n{carries}", cid, notify=pings.recipients(call.presser, waiting=(target,)))
        return decision_types.Outcome(f"{reply}\n{carries}", (notice,), stored="remove", after_commit=cleanup)
    if carries:
        post = f"{post}\n{carries}"
    reply = text("removed", lang, user=mention(target), campaign=camp.name)
    if character and (lines := screen().closed_receipt(tx, cid, character.id, lang)):
        reply = "\n".join([reply, *lines])
    return decision_types.Outcome(reply, (Post(post, campaign=cid, notify=pings.recipients(call.presser, waiting=(target,))),),
                                  stored="remove", after_commit=cleanup)


def channel_messages(camp, place, lang, *, link, changed, forum, parent, inherited):
    """The GM's receipt and, only for a change, one notice addressed to this place."""
    channel = f"<#{place}>"
    lines = []
    if link or changed:
        code = "channel_linked" if link else "channel_unlinked"
        lines.append(text(code, lang, channel=channel, campaign=camp.name))
    if inherited:
        via = text("channel_inherited", lang, channel=channel, parent=f"<#{parent}>", campaign=inherited.name)
        lines.append(via)
    if not changed:
        return "\n".join(lines), None
    if forum:
        lines.append(text("channel_forum", lang, channel=channel))
        return "\n".join(lines), None
    code = "channel_notice" if link else "channel_unlinked_notice"
    if inherited and inherited.id == camp.id:
        code = "channel_still_linked"
    notice = text(code, lang, campaign=camp.name, id=camp.id)
    effective = (camp.id, str(place), camp.name) if link else None
    if inherited:
        notice += " " + via
        effective = (inherited.id, str(parent), inherited.name)
    expected = LinkNotice(launch.current().key, camp.name, effective)
    return "\n".join(lines), Post(notice, camp.id, (str(place),), notice=expected)


def _unlink(call):
    svc, ask, lang = roster(call.tx), call.ask, call.lang
    place = _target(ask)
    cleanup = screen().unlink_cleanup(call.tx, ask.campaign, place)
    svc.unlink_channel(call.presser, ask.campaign, place)
    parent = _data(ask).get("parent")
    inherited = svc.campaign_for_channel(place, parent_id=parent) if parent else None
    reply, post = channel_messages(svc.campaign(ask.campaign), place, lang, link=False, changed=True,
                                   forum=_data(ask).get("forum"), parent=parent, inherited=inherited)
    return decision_types.Outcome(reply, (post,) if post else (), stored="unlink", after_commit=cleanup)


def _end(call):
    tx, cid, presser, lang = call.tx, call.ask.campaign, call.presser, call.lang
    targets = post_channels(call.path, cid, call.channel)     # before it is unlinked
    targets.extend(ch for ch in campaigns.channels(tx, cid) if ch not in targets)
    prior_links = campaigns.other_links(tx, cid)
    closed = closing(tx, cid)                                 # said in the end post
    cleanup = screen().end_cleanup(tx, cid)
    done, freed, _ = end_campaign(tx, presser, cid)
    carries = screen().end_summary(tx, cid, lang, call.ask.snapshot["terms"])
    post = text("post_ended", lang, gm=mention(presser), campaign=done.name, n=len(freed))
    post += "\n" + text("post_closed", lang, closed=closed)
    if carries:
        post = "\n".join([post, *carries])
    reply = text("ended", lang, campaign=done.name, n=len(freed), id=done.id)
    if lines := screen().closed_receipt(tx, cid, None, lang):
        reply = "\n".join([reply, *lines])
    if not targets and "end_quiet" in screen().words:
        return decision_types.Outcome(reply + "\n" + text("end_quiet", lang), stored="end", after_commit=cleanup)
    return decision_types.Outcome(reply, (Post(post, cid, tuple(targets), prior_links),),
                                  stored="end", after_commit=cleanup)


def ended(ask, lang):
    """Why a closed one can no longer be answered, when the game knows better than "no longer available"."""
    return text("closed", lang) if ask.status == "stale" and ask.answer == "campaign.end" else None



def _action(ask):
    target = _target(ask)
    return {"target": None if target is None else str(target), screen().action_character: None}


def decision_kinds():
    """Register with Commands.decisions. The stored audience spellings belong to the game."""
    for word in ("channel_notice", "channel_unlinked_notice", "channel_still_linked", "channel_forum",
                 "channel_unposted", "channel_unverified"):
        key(word)  # Require every notice when the game registers its decisions.
    answers = {"leave": _leave, "remove": _remove, "end": _end}
    if screen().unlink_terms:
        answers["unlink"] = _unlink
    return tuple(decision_types.Kind(
        name="campaign." + kind, audience=audience.ACTOR if kind == "leave" else audience.ACTOR_IF_GM,
        draw=_draw, still=_still, answer=answer, waiting_label=lambda ask, viewer, lang: None, again=_again,
        old=screen().legacy, action=None if kind == "unlink" else _action,
        ended=ended) for kind, answer in answers.items())
