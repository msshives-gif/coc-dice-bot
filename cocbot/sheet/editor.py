"""Eligibility, original values and atomic saves for the investigator editor."""
import json
from dataclasses import replace

from cocbot import specializations
from cocbot.campaigns import questions
from cocbot.campaigns.creation import (choosable_campaigns, creation_rules, draft_notice, hp_in_force, join_warning,
                                       low_hp_in_force, talents_in_force)
from cocbot.campaigns.service import CampaignService
from cocbot.characters import experience, sheet_edit, sheet_values
from cocbot.db.repo_skill_defs import skill_names
from cocbot.export.sheet_import import finish_warnings, kept_at_finish, kind_label, marks_at_finish, warning_lines
from cocbot.pulp import data
from cocbot.characters.collection import archive_reason, playing_campaign, refuse_if_playing, restore_reason
from cocbot.characters.models import STATUS_DRAFT
from cocbot.characters.service import InvestigatorService
from cocbot.characters.draft_rules import starting_sanity
from cocbot.mechanics import arrangement, generation
from cocbot.characters.sheet_log import playing_campaign_id
from cocbot.sheet.characteristic_warning import notices
from cocbot.sheet.sections import key_loss_reminded, TOKEN
from cocbot.ui.editor import creation_finished_text, finish_copy_line, follow_lines, rolled_text
from engine.storage import builds
from engine.errors import CharacterError, StaleScreen
from engine.table import housekeeping, authority
from engine.table.contracts import EditorSave
from engine.table.records import Need, Outcome, Say
from engine.text import limits
from engine.text.post_text import escape_markdown
from engine.text.i18n import Msg, localize, render


def unavailable(tx, inv):
    return restore_reason(tx, inv) if inv.is_archived else archive_reason(tx, inv)


def campaign_control_shown(conn, inv, user_id, guild_id):
    return inv.status == STATUS_DRAFT and (creation_rules(conn, inv).campaign is not None
                                          or bool(choosable_campaigns(conn, user_id, guild_id)))


def build_text(key, lang, *, tx=None, build=None, **values):
    """Only the game knows the commands available for an archived or completed sheet. With a sheet,
    ``build_stopped`` asks what became of a draft whose sharing ended away from its card."""
    if tx is not None and build is not None:
        elsewhere = key == "build_stopped"
        try:
            inv = InvestigatorService(tx).get(build.owner, build.character)
        except CharacterError:
            return render("delete_done" if elsewhere else "build_expired", lang)
        if inv.is_archived:
            restore = render("screen_restore", lang, id=inv.id)
            if elsewhere:
                return render("editor_archived", lang, name=escape_markdown(inv.name)) + "\n" + restore
            return restore
        if inv.status != STATUS_DRAFT:
            return render("build_closed", lang, id=inv.id)
        if key == "build_changed":
            return render(key, lang, name=escape_markdown(inv.name), id=inv.id)
        if key == "build_expired" and not builds.read(tx, inv.id):
            return render("build_stopped", lang, id=inv.id)
    return render(key, lang, **values)


def open_draft(tx, character, user, revision=None):
    inv = InvestigatorService(tx).get(user, character)
    return inv.status == STATUS_DRAFT and (revision is None or inv.rev == revision)


def controls(tx, inv, viewer):
    """Button key to whether it is available now. Unlisted steps do not belong to this sheet."""
    if inv.is_archived:
        return {}
    draft = inv.status == STATUS_DRAFT
    playing = unavailable(tx, inv)
    context = CampaignService(tx).context(inv.owner_user_id, viewer.channel)
    here = context is not None and context.investigator.id == inv.id
    result = dict(bio=True, characteristics=True, chars1=True, chars2=True, skill=not (draft and inv.occupation_id),
                  resources=not playing, select=not draft, archive=not playing, story=True)
    if draft:
        result.update(roll=True, creation=inv.is_pulp or inv.is_complete, finish=bool(inv.is_complete), quick_fire=True)
        result["arrange"] = arrangement.live_rolls(inv) is not None
        if campaign_control_shown(tx, inv, viewer.user, viewer.guild):
            result["campaign"] = True
        if inv.is_pulp:
            result.update(archetype=True, talents=True)
        else:
            result.update(point_buy=True, rules=True)
    elif not inv.believer:
        result["belief"] = True
    if inv.is_pulp:
        result["pulp_options"] = draft or not here
    return result


def stats(tx, inv, key):
    if key == "chars1":
        return ("STR", "CON", "SIZ", "DEX", "APP")
    return ("INT", "POW", "EDU") + (() if playing_campaign(tx, inv.id) else ("LUCK",))


def roll_warning(inv):
    return (any(v is not None for v in inv.characteristics.values()) or inv.luck is not None,
            inv.is_pulp and not inv.core_characteristic)


def switch_terms(svc, inv, target):
    """Quote the losses and campaign settings for the destination. Recheck under the switch lock."""
    cleared = svc.preview_switch_ruleset(inv.owner_user_id, inv.id, target)
    # Losing the occupation removes every pool. Otherwise only the archetype pool is
    # cleared wholesale. Individual unavailable skills have their own warning.
    spent = svc.conn.execute(
        "SELECT SUM(archetype_points), SUM(occupation_points), SUM(interest_points), SUM(package_points) "
        "FROM investigator_skill_points WHERE investigator_id=?", (inv.id,)).fetchone()
    pools = tuple((key, n) for key, n in zip(("archetype", "occupation", "interest", "package"), spent)
                  if n and (key == "archetype" or "occupation" in cleared))
    destination = replace(inv, ruleset=target)
    rules = creation_rules(svc.conn, destination)
    override = None
    if rules.talents is not None:
        override = (rules.campaign.name, low_hp_in_force(svc.conn, destination), rules.talents)
    return cleared, pools, override


def snapshot(inv, key, fields=()):
    """Play can change balances without touching the revision used by ordinary sheet edits."""
    if key == "resources":
        return dict(hp=inv.hp, mp=inv.mp, san=inv.san, luck=inv.luck)
    if key == "chars2" and "LUCK" in fields:
        return dict(luck=inv.luck)
    return {}


def opened(tx, viewer, form):
    """Retain the replaceable form decisions made by the original editor."""
    if form.key not in ("chars1", "chars2", "resources", "skill"):
        return form
    data = dict(rev=form.revision, guild=viewer.guild)
    if form.key in ("chars1", "chars2"):
        data["keys"] = [field.key for field in form.fields]
    snapshot = dict(data=data, prompt=None, premises=None, sets=form.shown or None, amounts=None)
    q = questions.ask(tx, "sheet.skill" if form.key == "skill" else
                      "sheet.resources" if form.key == "resources" else "sheet.characteristics",
                      snapshot, "opener", user=viewer.user, investigator=viewer.character, channel=viewer.channel)
    return replace(form, question=q)


def save(tx, viewer, form, edits):
    owner, iid, rev, key = viewer.user, viewer.character, form.revision, form.key
    svc = InvestigatorService(tx)
    inv = svc.get(owner, iid, include_archived=False)
    if key == "resources":
        refuse_if_playing(tx, inv)
    svc.check_current(owner, iid, rev)
    values = {e.key: e.value for e in edits}
    if (form.shown != snapshot(inv, key, values)
            or key == "chars2" and ("LUCK" in values) != ("LUCK" in stats(tx, inv, key))):
        raise StaleScreen(iid, rev, inv.rev)
    if form.question:
        with questions.answering(tx, form.question, builds.presser(viewer.user), viewer.channel, "save") as locked:
            return _apply(locked, viewer, inv, values, key, rev)
    return _apply(tx, viewer, inv, values, key, rev)


def _apply(tx, viewer, inv, values, key, rev):
    svc = InvestigatorService(tx)
    owner, iid = viewer.user, viewer.character
    warnings = ()
    if key == "bio":
        inv = svc.update_bio(owner, iid, expect_rev=rev, **values)
    elif key in ("chars1", "chars2"):
        before = inv
        inv = svc.set_characteristics(owner, iid, values, expect_rev=rev)
        if inv.status == "ready":
            warnings = notices(tx, before, inv, public=playing_campaign_id(tx, iid) is not None)
    elif key == "resources":
        inv = svc.set_resources(owner, iid, expect_rev=rev, **values)
    elif key == "skill":
        inv = svc.set_skill(owner, iid, values["skill"], values["value"], base=values["base"] or None, expect_rev=rev)
    else:
        return EditorSave(_story(tx, viewer, inv, key, values, rev))
    if not svc.sheet_changed:
        if key in ("chars1", "chars2", "resources", "skill"):
            tx.receipt = "unchanged"
        return EditorSave((Msg("sheet_unchanged"),), changed=False)
    if inv.status == "ready":
        return EditorSave((Msg("kp_applied"), *follow_lines(tx, svc.sheet_follow, inv.name, viewer.lang), *warnings))
    return EditorSave()


def _story(tx, viewer, inv, key, values, rev):
    svc = sheet_edit.SheetRestService(tx)
    owner, iid = viewer.user, inv.id
    if key == "key":
        box = None if values["key"] == "none" else values["key"]
        had = sheet_values.load(tx, iid).key_connection
        svc.set_key_connection(owner, iid, box, expect_rev=rev)
        notices = [Msg("kp_applied")]
        if key_loss_reminded(tx, iid):
            if box is None and had is not None:
                notices.append(Msg("cs_p_key_lost_play"))
            elif box is not None and had is None and not inv.is_pulp:
                notices.append(Msg("b14d_key_new_7e"))
        return tuple(notices)
    if key.startswith("backstory"):
        svc.set_backstory(owner, iid, values, expect_rev=rev)
        if svc.key_emptied:
            notices = [Msg("cs_p_key_emptied", box=Msg("b1_box_" + svc.key_emptied))]
            if key_loss_reminded(tx, iid):
                notices.append(Msg("cs_p_key_lost_play"))
            return tuple(notices)
    elif key in ("story", "gear"):
        writer = svc.set_story if key == "story" else svc.set_gear
        writer(owner, iid, values["text"], expect_rev=rev)
    elif key == "look":
        extra = {"luck_starting": values["luck"]} if "luck" in values else {}
        svc.set_look(owner, iid, values["portrait"], values["pronouns"], expect_rev=rev, **extra)
    elif key == "money":
        svc.set_money(owner, iid, values["cash"], values["assets"], expect_rev=rev)
    else:
        raise ValueError(key)
    return ()


def totals(tx, inv, check=None, *, roll=False):
    """Both Finish routes project the saved resources. Roll previews the draft as it stands."""
    effective = hp_in_force(tx, inv)
    kept = kept_at_finish(effective) if not roll and inv.imported_sheet else {}
    if kept:
        effective = replace(effective, **kept)
    d = effective.derived()
    rules = creation_rules(tx, inv)
    camp = rules.campaign
    values = dict(hp=effective.hp, hp_max=d.hp_max, mp=effective.mp, mp_max=d.mp_max,
                  san=effective.san, san_max=d.san_max, luck=inv.luck, ruleset=inv.ruleset,
                  campaign=camp.name if camp else "", profile=camp.ruleset if camp else "",
                  cap=rules.cap, low=int(effective.low_pulp_hp), core=inv.core_characteristic,
                  talents=talents_in_force(tx, inv) if inv.is_pulp else None,
                  start=starting_sanity(effective), belief=int(experience.belief_at_finish(tx, effective)))
    if camp:
        values.update(packages=int(camp.packages), age=int(camp.age_modifiers), mixed=int(camp.allow_other_ruleset))
    if check:
        values.update(points="/".join(map(str, (*check.unspent, check.archetype_unspent, check.package_unspent))))
    if not roll:
        values.update(db=d.damage_bonus, build=d.build, mov=d.mov, dodge=d.dodge_base, language_own=d.language_own_base)
        if inv.imported_sheet or not check:
            values["initial"] = kept.get("luck_starting", inv.luck)
    if inv.imported_sheet:
        values["warnings"] = len(finish_warnings(tx, inv))
    return values


def mark_line(tx, inv, lang, shown):
    """Bind the resolved keys as well as the displayed names, even if two names look alike."""
    marks = marks_at_finish(tx, inv)
    shown["marks"] = json.dumps(marks)
    if not any(marks):
        return None
    names = skill_names(tx, lang)
    names.update(specializations.own_language_names(tx, inv, lang))
    applied, dropped, unknown = marks

    def show(keys, extra=()):
        labels = [names.get(k, k) for k in keys] + list(extra)
        return ", ".join(map(escape_markdown, labels)) or "—"

    return render("finish_marks", lang, apply=show(applied), drop=show(dropped, unknown))


def summary(values, lang, *, review=False):
    def item(key):
        now = values.get(key)
        shown = str(now) if now is not None and now != "" else "—"
        return escape_markdown(shown)

    if review:
        from cocbot.campaigns.rules import RAW_PROFILE
        from cocbot.ui.keeper_text import skill_cap_text
        options = []
        if values["campaign"]:
            options.append(item("campaign"))
            if values["profile"] != values["ruleset"]:
                options.append(render("pp_ruleset_" + values["ruleset"], lang))
            if values["cap"] != RAW_PROFILE.skill_cap:
                options.append(skill_cap_text(values["cap"], lang))
        if not values["belief"]:
            options.append(render("fx17c3_nonbeliever", lang))
        lines = [" · ".join(options)] if options else []
        lines.append(render("review_resources", lang, **{key: item(key) for key in values}))
        if values["start"] != values["san"]:
            lines.append(render("review_start", lang, start=item("start")))
    else:
        lines = [render("editor_totals", lang, **{key: item(key) for key in values})]
        if values["campaign"]:
            lines.append(render("editor_profile", lang, **{key: item(key) for key in
                                ("campaign", "profile", "cap", "packages", "age", "mixed")}))
        if values["talents"] is not None:
            lines.append(render("editor_pulp", lang, **{key: item(key) for key in ("core", "low", "talents")}))
        if "points" in values:
            if values["talents"] is not None:
                occupation, interest, archetype, package = item("points").split("/")
                points = "/".join((archetype, occupation, interest, package))
                lines.append(render("editor_points_pulp", lang, points=points))
            else:
                lines.append(render("editor_points", lang, points=item("points")))
    if "db" in values:
        derived = [f"{render('sw_k_kc_f_' + key, lang)} {item(key)}"
                   for key in ("db", "build", "mov", "dodge", "language_own")]
        if "initial" in values:
            derived.append(f"{render('con1d_luck_starting', lang)} {item('initial')}")
        lines.append(" · ".join(derived))
    return "\n".join(lines)


def _finish_warning(tx, inv, lang):
    if inv.is_pulp:
        requirements = ", ".join(f"{arch.name} → {data.talent(key).name}"
                                 for arch in data.archetypes().values() for key in arch.required_talents)
        content = render("pc_basic_finish_warning", lang, requirements=requirements)
    else:
        content = render("basic_finish_warning", lang)
    if inv.imported_sheet:
        lines = warning_lines(tx, inv, lang, own=True)
        kind = {c: localize(kind_label(inv), c) for c in ("en", "zh")}
        content = "\n".join([render("b16i_editor_finish", lang, n=len(lines), kind=kind), *lines, content])
    if inv.experience_package:
        package = experience.package(inv.experience_package)
        age = experience.age_problem(inv, package) if package is not None else None
        if age is not None:
            content += "\n❌ " + localize(age, lang)
    return content


def _finished(inv, saved, lang):
    if inv.creation_validated:
        message = creation_finished_text(inv.name, lang, inv.is_pulp)
    else:
        message = render("b16p1_finished_basic", lang, name=inv.name,
                         age_note=Msg("basic_age_pulp" if inv.is_pulp else "basic_age_7e"))
        if inv.is_pulp:
            message += "\n" + render("pc_basic_finished_unchecked", lang)
    return message + finish_copy_line(inv, saved, lang)


def decide(call, change):
    """Every answer checks the revision and the displayed balances again inside the runner."""
    key, lang = change.data["key"], change.data["lang"]
    svc = InvestigatorService(call.tx)
    inv = svc.get(call.actor, call.character)
    rev = call.expect.values[TOKEN]
    if inv.rev != rev:
        return Outcome("refused", why="editor_changed")
    if (inv.is_archived != (key == "restore") or key in ("archive", "restore") and unavailable(call.tx, inv)
            or key in ("roll", "finish") and inv.status != STATUS_DRAFT
            or key == "finish" and (inv.occupation_id or not inv.is_complete)):
        return Outcome("refused", why="editor_changed")
    prompt = None
    if key == "finish" and call.confirmed is None:
        svc.check_finish(inv)
        prompt = _finish_warning(call.tx, inv, lang)
    elif key == "archive":
        prompt = Msg("editor_archive_ask")
    elif key == "roll":
        values, no_core = roll_warning(inv)
        if no_core:
            prompt = render("pc_roll_no_arch", lang, formula=generation.CORE_FORMULA)
            if values:
                prompt += "\n" + render("pc_roll_overwrite", lang)
        elif values or rev != change.data["revision"]:
            prompt = Msg("b16p1_roll_replaces")
    if prompt and call.confirmed is None:
        shown = dict(revision=rev, name=inv.name)
        lines = [render("list_number", lang, id=inv.id) + " · **" + escape_markdown(inv.name) + "**"]
        if key in ("roll", "finish"):
            current = totals(call.tx, inv, roll=key == "roll")
            shown.update(current)
            lines.append(summary(current, lang, review=key == "finish"))
            if key == "finish" and current["talents"] is not None:
                lines.append(render("pc_talents_allowed_ph", lang, n=current["talents"]))
            if key == "finish" and inv.imported_sheet and (line := mark_line(call.tx, inv, lang, shown)):
                lines.append(line)
        if key == "roll":
            if notice := draft_notice(call.tx, inv, lang):
                lines.insert(0, notice)
            shown.update(inv.characteristics)
            lines.append(" · ".join(f"{stat} {v if v is not None else '—'}" for stat, v in inv.characteristics.items()))
        if key == "archive":
            work = housekeeping.retirement(call.tx, inv.id, call.actor, call.now)
            if work.blocks:
                raise authority.Cancel(Outcome("refused", work.blocks[0]))
            prompt = work.terms(prompt, shown)
        lines.append(localize(prompt, lang))
        if key == "finish":
            warning = join_warning(inv, creation_rules(call.tx, inv).campaign, finishing=True)
            if warning:
                shown["final_block"] = localize(warning, lang)
                lines.append(shown["final_block"])
        # The runner recomputes this Need inside Confirm before it allows the writer to run.
        body = "\n".join(lines)
        if key not in ("finish", "archive"):
            body = limits.fit(body, limits.MESSAGE - 160)
        notice = draft_notice(call.tx, inv) if key == "archive" else None
        return Outcome("needs", need=Need((key,), body, shown), detail=notice)
    posts = []
    tags = ("editor", f"edit:{inv.id}")
    if key == "roll":
        inv = svc.roll_characteristics(call.actor, inv.id, expect_rev=rev)
        message = rolled_text(inv, lang)
        tags += ("editor_step:characteristics",)
    elif key == "finish":
        from engine.storage import requests
        inv = svc.finalize(call.actor, inv.id, confirm_unspent=bool(inv.imported_sheet), expect_rev=rev,
                           activate=True, guild_id=getattr(requests.current.get(), "guild", None))
        message = _finished(inv, svc.finish_copy, lang)
        tags += ("link:join",)
    elif key in ("archive", "restore"):
        notices = []
        if key == "archive":
            svc.archive(call.actor, inv.id, expect_rev=rev, notices=notices, posts=posts, lang=lang)
        else:
            svc.restore(call.actor, inv.id, expect_rev=rev)
        message = Msg("editor_archived" if key == "archive" else "editor_restored", name=inv.name)
        for notice in notices:
            message = Msg("archive_result", message=message, notice=notice)
    else:
        raise ValueError(key)
    return Outcome("done", redraw=tags, announcements=tuple(posts), say=(Say(message, "private"),))
