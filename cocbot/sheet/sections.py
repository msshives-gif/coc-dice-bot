"""The investigator's equipment, treasured possessions and talents on the shared sheet.

The two text boxes remain paragraphs. A row is one nonempty line. Its position is meaningful only with
the revision read before the paragraph. The journal and the existing writers check that same revision.
"""
from dataclasses import replace

from cocbot import specializations
from cocbot.campaigns import creation
from cocbot.characters import sheet_edit, sheet_values
from cocbot.characters.models import STATUS_DRAFT
from cocbot.characters.sheet_log import playing_campaign_id
from cocbot.db import repo_investigators as repo
from cocbot.db.repo_skill_defs import resolve_skill, skill_names
from cocbot.pulp import data
from cocbot.pulp.service import PulpService
from cocbot.pulp.talents import CHOICE_TEXT_MAX
from cocbot.ui.talent_text import choice_missing, talent_display
from engine.errors import CharacterError, InvalidState
from engine.table import contracts as C
from engine.table.records import Need, Outcome
from engine.text import limits
from engine.text.i18n import Msg, localize, render
from engine.text.post_text import escape_markdown

TOKEN = "editor_revision"
WEAPON = ("weapon_name", "weapon_skill", "weapon_damage", "weapon_range", "weapon_tail")
LABELS = dict(zip(WEAPON, ("b1_w_name", "b1_w_skill_label", "b1_w_damage_what", "b1_w_range_what",
                           "b15a_w_tail_label")))
LABELS.update(armour="cb_armour_sheet_label", gear="b1_btn_gear", possessions="b1_box_possessions",
              talent="section_award", choice="section_choice")
TITLES = dict(weapons="b1_form_weapon", armour="cb_form_armour", gear="b1_form_gear",
              possessions="b1_box_possessions", talent="section_award", choice="section_choice")


def sheet_forms():
    def form(key, *fields):
        return C.Form(key, "section", fields, token=TOKEN)

    def box(key, length, hint="", *, required=False, paragraph=False):
        return C.FormField(key, "", required=required, maximum=length, placeholder=Msg(hint) if hint else "",
                           paragraph=paragraph)

    return (form("weapons", box("weapon_name", sheet_edit.WEAPON_NAME_MAX, required=True),
                 box("weapon_skill", 60, required=True),
                 box("weapon_damage", sheet_edit.WEAPON_TEXT_MAX, "b1_w_damage_ph"),
                 box("weapon_range", sheet_edit.WEAPON_TEXT_MAX),
                 C.FormField("weapon_tail", Msg("hint_weapon_slots"), maximum=70,
                             placeholder=Msg("b15a_w_tail_ph"), original=True)),
            form("armour", box("armour", 2, "cb_armour_sheet_ph")),
            form("gear", box("gear", sheet_edit.GEAR_MAX, required=True, paragraph=True)),
            form("possessions", box("possessions", sheet_edit.BOX_MAX, required=True, paragraph=True)),
            form("talent", box("talent", 100, required=True)),
            form("choice", box("choice", CHOICE_TEXT_MAX, required=True)))


def value_list():
    return tuple(C.Definition(k, "text", many=k not in ("armour", "talent")) for k in LABELS)


def name_of(tx, kind, key, owner, viewer, place):
    if kind == "form" and key in TITLES:
        return Msg(TITLES[key], name=repo.get(tx, owner).name)
    return Msg(LABELS[key]) if kind == "value" and key in LABELS else None


def _lines(rest, key):
    text = rest.gear if key == "gear" else rest.backstory.get("possessions")
    return (text or "").splitlines()


def _visible(lines):
    return ((i, line) for i, line in enumerate(lines, 1) if line.strip())


def _held(inv):
    return {i: key for i, key in enumerate(inv.talents, 1) if data.talent(key)}


def _choices(inv):
    return {i: key for i, key in _held(inv).items() if data.talent(key).choice}


def _weapon(tx, w):
    names = skill_names(tx, "en")
    names.update(specializations.names_for(tx, [w.skill_key], "en"))
    imp = None if w.impales is None else render("cb_yes" if w.impales else "cb_no", "en")
    tail = sheet_edit.tail_text(w.attacks, w.ammo, w.malfunction, imp, w.ammo_capacity)
    return dict(zip(WEAPON, (w.name, names.get(w.skill_key, w.skill_key), w.damage, w.range, tail or None)))


def edit_notice(inv):
    """Finished sheet edits are announced in the interaction's channel, even outside campaigns."""
    return Msg("tr3_editor_public") if inv.status != STATUS_DRAFT else ""


def read_values(tx, character, keys, viewer, place, purpose):
    values = creation.read_values(tx, character, keys, viewer, place, purpose)
    inv = repo.get(tx, character)
    items = list(values.items)
    if keys is None or TOKEN in keys:
        items.append(C.Value(TOKEN, inv.rev, inv.rev, inv.rev))
    if purpose == "edit" and viewer.user == str(inv.owner_user_id) and not inv.is_archived:
        values = replace(values, edit_notice=edit_notice(inv))
        rest = sheet_values.load(tx, character)
        weapons = {w.id: _weapon(tx, w) for w in rest.weapons} if keys is None or set(WEAPON).intersection(keys) else {}
        for key in LABELS if keys is None else keys:
            if key not in LABELS:
                continue
            rows = {None: rest.armour if key == "armour" else None}
            if key in ("gear", "possessions"):
                rows.update(_visible(_lines(rest, key)))
            elif key in WEAPON:
                rows.update((number, fields[key]) for number, fields in weapons.items())
            elif key == "choice":
                service = PulpService(tx)
                for i, t in _choices(inv).items():
                    items.append(C.Value(key, t.shown, t.shown, inv.rev, row=i,
                                         placeholder=service.choice_example(t, inv.id, viewer.lang)))
            hint = render("b1_w_skill_ph", "zh" if viewer.lang == "zh" else "en") if key == "weapon_skill" else ""
            items.extend(C.Value(key, value, value, inv.rev, row=i, placeholder=hint) for i, value in rows.items())
    return replace(values, items=tuple(items))


def sections(tx, inv, viewer, lang, weapons):
    """The private Story page. Its existing summary and the section share the same weapon lines."""
    rest = sheet_values.load(tx, inv.id)
    add, remove = render("section_add", lang), render("b1_btn_remove", lang)
    back = ("back", render("b1_btn_back", lang), False)
    owner = getattr(viewer, "access", C.EDIT) == C.EDIT
    notice = localize(edit_notice(inv), lang) if owner else ""
    armour = render("cb_sheet_armour_line", lang, armour="—" if rest.armour is None else rest.armour)
    common = dict(token=TOKEN, revision=inv.rev, empty=render("b1_weapons_none", lang))
    full = (render("b1_weapons_full", lang, max=sheet_edit.WEAPONS_MAX)
            if len(rest.weapons) >= sheet_edit.WEAPONS_MAX else "")
    result = [C.Section("weapons", render("b1_btn_weapons", lang), weapons, "weapons", add=add, remove=remove,
                        hosts=(("editor", "weapons_editor"), ("ce15", "weapons_review")),
                        host="weapons", pick_label=render("sw_d_btn_list", lang), full=full,
                        heading=render("b1_weapons_page_title", lang, name=inv.name),
                        intro="\n".join(filter(None, (notice, armour))),
                        footer=render("b1_weapons_hint", lang),
                        buttons=(("form:armour", render("cb_btn_sheet_armour", lang)),),
                        links=(("reload", render("b15a_btn_sheet_reload", lang), True), back), **common)]
    for key in ("gear", "possessions"):
        title = render(LABELS[key], lang)
        rows = tuple(C.Row(i, line) for i, line in _visible(_lines(rest, key)))
        result.append(C.Section(key, title, rows, key, positional=True, add=add, remove=remove, links=(back,),
                                heading=f"{inv.name} — {title}", intro=notice, **common))
    if inv.is_pulp:
        title = render("pc_btn_talents", lang)
        rows = tuple(C.Row(i, talent_display(t) + choice_missing(t, lang)) for i, t in _held(inv).items())
        blocked = ""
        if owner:
            try:
                _acting(tx, inv, viewer.user, getattr(viewer, "guild", None), getattr(viewer, "channel", None))
            except CharacterError as error:
                blocked = localize(error.args[0], lang)
        result.append(C.Section("talents", title, rows, "choice", positional=True, heading=f"{inv.name} — {title}",
                                remove=remove, editable=tuple(_choices(inv)), links=(back,),
                                buttons=(("form:talent", add),), blocked=blocked, intro=notice, **common))
    return tuple(result)


def _acting(tx, inv, actor, guild, channel):
    if inv.status == STATUS_DRAFT:
        raise InvalidState(Msg("pulp_talent_draft"))
    service = PulpService(tx)
    if service.acting_hero(actor, guild, channel).inv.id != inv.id:
        raise InvalidState(Msg("section_active"))
    return service


def _save_weapon(call, svc, row, fields, change, rev):
    tail_changed = "weapon_tail" in fields
    if row:
        weapon = next(w for w in sheet_values.load_weapons(call.tx, call.character) if w.id == row)
        current = _weapon(call.tx, weapon)
        fields = {**current, **fields}
    attacks, ammo, malf, imp, size = sheet_edit.split_weapon_tail5(fields.get("weapon_tail"))
    if row:
        # A shot or reload can change these without changing the editor revision. Never restore the old count.
        old = sheet_edit.split_weapon_tail5(change.data["weapon_tail"])
        if tail_changed and (ammo, size) != (old[1], old[4]):
            live = sheet_edit.split_weapon_tail5(current["weapon_tail"])
            if (live[1], live[4]) != (old[1], old[4]):
                return None
        if not tail_changed or ammo == old[1]:
            ammo = sheet_edit.KEEP
        if not tail_changed or size == old[4]:
            size = sheet_edit.KEEP
    args = dict(name=fields.get("weapon_name"), skill=fields.get("weapon_skill"), damage=fields.get("weapon_damage"),
                weapon_range=fields.get("weapon_range"), attacks=attacks, ammo=ammo, malfunction=malf, impales=imp,
                ammo_capacity=size, expect_rev=rev)
    if row:
        return svc.update_weapon(call.actor, call.character, row, **args).id
    return svc.add_weapon(call.actor, call.character, **args).id


def key_loss_reminded(conn, investigator_id):
    return (repo.get(conn, investigator_id).status == "ready"
            and playing_campaign_id(conn, investigator_id) is not None)


def _remove_question(inv, key, row, items):
    """Count in card order for the reader. Keep the original row and revision for the writer."""
    title = {"weapons": "b1_btn_weapons", "talents": "pc_btn_talents"}.get(key, LABELS.get(key))
    for number, (identity, label) in enumerate(items, 1):
        if identity == row:
            prompt = Msg("section_remove", section=Msg(title), number=number,
                         item=limits.fit(escape_markdown(label), 300), name=escape_markdown(inv.name))
            return Outcome("needs", need=Need(("remove",), prompt, {"section": key, "row": row, "rev": inv.rev}))
    return Outcome("refused", why="unavailable")


def make_change(call, change):
    if change.kind == "editor":
        from cocbot.sheet.editor import decide
        return decide(call, change)
    actor, iid, tx = call.actor, call.character, call.tx
    rev = call.expect.values[TOKEN]
    svc = sheet_edit.SheetRestService(tx)
    inv = svc.investigators.get(actor, iid)
    if inv.is_archived:
        return Outcome("refused", why="unavailable")
    remove = change.kind == "remove"
    key = change.data["section" if remove else "form"]
    row = change.data["row"] if remove else change.fields[0].row
    fields = {f.key: f.value for f in change.fields}
    target = 0
    tags = []
    if key == "weapons":
        if remove:
            if call.confirmed is None:
                return _remove_question(inv, key, row, ((w.id, w.name) for w in sheet_values.load_weapons(tx, iid)))
            svc.remove_weapon(actor, iid, row, expect_rev=rev)
        else:
            target = _save_weapon(call, svc, row, fields, change, rev)
            if target is None:
                return Outcome("refused", why="out_of_date")
    elif key == "armour":
        svc.set_armour(actor, iid, fields["armour"], expect_rev=rev)
    elif key in ("gear", "possessions"):
        if not remove and not fields[key].strip():
            return Outcome("refused", why="section_blank")
        lines = _lines(sheet_values.load(tx, iid), key)
        if remove:
            if call.confirmed is None:
                return _remove_question(inv, key, row, _visible(lines))
            del lines[row - 1]
        elif row:
            lines[row - 1] = fields[key]
        else:
            lines.append(fields[key])
        text = "\n".join(lines)
        if key == "gear":
            svc.set_gear(actor, iid, text, expect_rev=rev)
        else:
            svc.set_backstory(actor, iid, {key: text}, expect_rev=rev)
            if svc.key_emptied:
                tags.append("lost" if key_loss_reminded(tx, iid) else "cleared")
        if not remove and not row:
            target = len(_lines(sheet_values.load(tx, iid), key))
    elif key in ("talent", "choice", "talents"):
        service = _acting(tx, inv, actor, change.data["guild"], call.channel)
        if remove:
            held = _held(inv)
            if call.confirmed is None:
                return _remove_question(inv, key, row, ((i, talent_display(t)) for i, t in held.items()))
            service.remove_talent(actor, iid, held[row], expect_rev=rev)
        elif key == "choice":
            held = _choices(inv)[row]
            choice = fields[key]
            if data.talent(held).choice["kind"] == "skill":
                skill = resolve_skill(choice, conn=tx)
                choice = skill.key if skill else choice
                if choice not in service.choice_options(held, iid):
                    return Outcome("refused", why=Msg("section_skill", example=service.choice_example(held, iid)))
            service.set_talent_choice(actor, iid, held, choice, expect_rev=rev)
            target = row
        else:
            award = service.add_talent(actor, iid, fields[key], "pulp", "award", call.channel, expect_rev=rev)
            target = next(i for i, k in _held(award.investigator).items() if k == award.talent_key)
    else:
        raise ValueError("Unknown section")
    if target and key != "weapons":
        tags.append(f"revision:{repo.get(tx, iid).rev}")
    return Outcome("done", redraw=(f"section:{key}", f"row:{target}", *tags))
