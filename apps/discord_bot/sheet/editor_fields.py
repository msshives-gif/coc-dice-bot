"""An investigator's fields, in the order they appear in the sheet editor."""
from apps.discord_bot.creation.pulp_options import characteristic_input
from cocbot.characters import sheet_edit, sheet_values
from cocbot.characters.models import STATUS_DRAFT
from cocbot.mechanics import generation
from cocbot.sheet import editor
from cocbot.sheet.sections import TOKEN
from engine.table import contracts as C
from engine.text import limits
from engine.text.i18n import Msg, label, render


def fields(tx, inv, key, lang, *, keys=None):
    boxes = []

    def add(name, caption, value=None, maximum=limits.FORM_HINT, hint="", *, style="short", required=False, note=""):
        boxes.append(C.FormField(name, note, required=required, maximum=maximum, placeholder=hint or "",
                                 style=style, initial=value, caption=caption))

    def title(code, **kwargs):
        return label(code, lang, limits.FORM_LABEL, **kwargs)

    def hint(code, **kwargs):
        return label(code, lang, limits.FORM_HINT, **kwargs)

    name = inv.name if inv else ""
    if key == "bio":
        heading = title("b16p1_bio_title", name=name) if inv else title("b16p1_new_inv_title")
        add("name", title("con1d_name"), name if inv else None, 64, required=True)
        example = hint("bio_occupation_example") if not inv or inv.status == STATUS_DRAFT else ""
        add("occupation", title("con1d_occupation"), inv.occupation if inv else None, hint=example)
        add("age", title("con1d_age"), inv.age if inv else None, 3, hint("bio_age_example"), style="number")
        add("residence", title("con1d_residence"), inv.residence if inv else None)
        add("birthplace", title("con1d_birthplace"), inv.birthplace if inv else None)
    elif key in ("chars1", "chars2"):
        heading = title("sheet_chars_title", name=name)
        formulas = generation.formulas(inv.ruleset, inv.core_characteristic if inv.is_pulp else None)
        for stat in keys or editor.stats(tx, inv, key):
            current = inv.luck if stat == "LUCK" else inv.characteristics.get(stat)
            if inv.is_pulp:
                field, placeholder = characteristic_input(inv, stat, lang)
            else:
                field = title("sheet_char_roll", stat=Msg("res_luck") if stat == "LUCK" else stat,
                              formula=formulas[stat])
                placeholder = generation.characteristic_range(inv, stat)
            add(stat, field, current, 3, placeholder, style="number")
    elif key == "skill":
        heading = title("sheet_skill_title", name=name)
        add("skill", title("picker_search_label"), maximum=60, required=True, hint=label("picker_search_example", "zh" if lang == "zh" else "en", limits.FORM_HINT))
        example = "0-200" if inv.status == STATUS_DRAFT else hint("tr3_skill_public")
        add("value", title("sheet_skill_value"), maximum=3, hint=example, style="number")
        add("base", title("b2_base_label"), maximum=2, hint=hint("b2_base_form_ph"), note=hint("hint_skill_base"),
            style="number")
    elif key == "resources":
        heading = title("sheet_resources_title", name=name)
        d = inv.derived()
        for stat, cap, current in (("hp", d.hp_max, inv.hp_current), ("mp", d.mp_max, inv.mp_current)):
            add(stat, title("sheet_full" if cap is not None else "sheet_need_" + stat, stat=stat.upper(), max=cap),
                current, 3, style="number")
        if inv.status == STATUS_DRAFT or d.san_start is None:
            san = title("cs_p_san_blank_draft", max=d.san_max)
        else:
            san = title("cs_p_san_blank_ready", max=d.san_max, value=max(0, min(d.san_start-inv.experience_san, d.san_max)))
        add("san", san, inv.san_current, 3, style="number")
        add("luck", title("res_luck"), inv.luck, 3, required=True, style="number")
    else:
        rest = sheet_values.load(tx, inv.id)
        heading = render("b1_form_" + key.rstrip("0123456789"), lang, name=name)
        if key.startswith("backstory"):
            for box in sheet_edit.BACKSTORY_FORMS[int(key.removeprefix("backstory"))]:
                add(box, title("b1_box_" + box), rest.backstory.get(box), sheet_edit.BOX_MAX, style="paragraph")
        elif key in ("story", "gear"):
            text, cap = (rest.my_story, sheet_edit.STORY_MAX) if key == "story" else (rest.gear, sheet_edit.GEAR_MAX)
            add("text", title("b1_" + key), text, cap, style="paragraph")
        elif key == "look":
            add("portrait", title("b1_portrait_label"), rest.portrait_url, sheet_edit.URL_MAX)
            add("pronouns", title("b1_pronouns"), inv.pronouns, sheet_edit.PRONOUNS_MAX)
            if inv.status != STATUS_DRAFT:
                add("luck", title("lp2_luck_label"), inv.luck_starting, 2, hint("lp2_luck_ph", luck=inv.luck),
                    style="number")
        elif key == "money":
            m = sheet_values.money_for(sheet_values.credit_rating(tx, inv))
            add("cash", title("b1_cash_label"), rest.cash, sheet_edit.MONEY_MAX, m.cash)
            add("assets", title("b1_assets_label"), rest.assets, sheet_edit.MONEY_MAX,
                m.assets or render("b1_money_none", lang))
        else:
            raise ValueError(key)
    draft_numbers = key in ("chars1", "chars2") and inv.status == STATUS_DRAFT
    return C.Form(key, "editor", tuple(boxes), TOKEN, heading, inv.rev if inv else None,
                  editor.snapshot(inv, key, [f.key for f in boxes]), "age" if inv and key == "bio" else "",
                  unsaved_label=render("creation_unsaved_values", lang) if draft_numbers else "")
