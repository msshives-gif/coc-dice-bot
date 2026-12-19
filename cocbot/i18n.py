"""Display-language support for the creation wizard (English, 简体中文, bilingual).

Canonical identifiers (skill keys, occupation keys) never change with the
language; only rendering does.

``Msg`` is a ``str`` holding the English text, so existing code, logs and tests
keep working unchanged, while also carrying a message ``code`` and its
``params`` so the Discord layer can re-render it in the player's language.
Skill names are passed as skill *keys* in the ``skill`` param and resolved per
language at render time.

Bilingual mode renders "English / 中文" when both fit on one short line, and
otherwise English, then Chinese on the next line. Where Discord imposes a
short limit (button labels, modal titles), bilingual falls back to English
if the combined text would not fit.
"""
from __future__ import annotations

import re
import sqlite3
from typing import Any, Dict, List, Mapping, Optional, Sequence

LANGS = ("en", "zh", "both")
LANG_NAMES = {"en": "English", "zh": "简体中文", "both": "English + 简体中文"}
DEFAULT_LANG = "en"

NamesByLang = Mapping[str, Mapping[str, str]]   # {"en": {key: name}, "zh": {key: name}}

# code -> (English, Chinese)
CATALOG: Dict[str, tuple] = {
    # --- rules: review errors & notes ----------------------------------------------
    "enter_characteristics": ("Enter all characteristics first (missing: {stats}).",
                              "请先填写所有属性（缺少：{stats}）。"),
    "picks_missing": ("{n} occupation skill choice(s) still to make.", "还有 {n} 项本职技能尚未选择。"),
    "occ_overspent": ("Occupation points overspent by {n}.", "职业点数超支 {n} 点。"),
    "int_overspent": ("Personal interest points overspent by {n}.", "兴趣点数超支 {n} 点。"),
    "not_occ_skill_has_points": ("{skill} is not an occupation skill but has occupation points.",
                                 "{skill} 不是本职技能，却分配了职业点数。"),
    "mythos_no_raise": ("Cthulhu Mythos cannot be raised during creation.", "创建调查员时不能提升克苏鲁神话。"),
    "over_max": ("{skill} would be {total}; the maximum is {max}.", "{skill} 将达到 {total}，上限为 {max}。"),
    "credit_range": ("Credit Rating is {value}; this occupation requires {min}-{max}.",
                     "信誉为 {value}；该职业要求 {min}–{max}。"),
    "warn_occ_unspent": ("{n} occupation points unspent (they are not carried over).",
                         "还有 {n} 点职业点数未分配（不会保留）。"),
    "warn_int_unspent": ("{n} personal interest points unspent.", "还有 {n} 点兴趣点数未分配。"),
    "manual_mythos": ("Cthulhu Mythos is {value} (entered by hand); it must be 0 at creation. Discard it.",
                      "克苏鲁神话为 {value}（手动输入）；创建时必须为 0，请舍弃。"),
    "manual_value": ("{skill} is {value}, entered by hand rather than paid for with points (base {base}). "
                     "Reconcile it: convert to points or discard.",
                     "{skill} 为 {value}，是手动输入而非用点数购买（基础值 {base}）。请处理：转换为点数或舍弃。"),
    "warn_occ_issues": ("Occupation data needs Keeper review: {issues}", "职业数据需守密人核对：{issues}"),
    "warn_age": ("Age adjustments (rulebook ch. 3) are not applied automatically; check them with your Keeper.",
                 "年龄调整（规则书第 3 章）不会自动应用，请与守密人确认。"),
    # --- rules: single allocation / picks -------------------------------------------------
    "points_negative": ("Points cannot be negative.", "点数不能为负数。"),
    "occ_points_not_allowed": ("Occupation points can only go to this occupation's skills and Credit Rating.",
                               "职业点数只能分配给本职技能和信誉。"),
    "over_max_creation": ("That would make the skill {total}; the maximum at creation is {max}.",
                          "这会使该技能达到 {total}；创建时上限为 {max}。"),
    "budgets_unknown": ("Enter all characteristics first so the point budgets can be calculated.",
                        "请先填写所有属性，才能计算点数预算。"),
    "occ_left": ("Only {n} occupation points are left.", "仅剩 {n} 点职业点数。"),
    "int_left": ("Only {n} personal interest points are left.", "仅剩 {n} 点兴趣点数。"),
    "credit_max": ("Credit Rating for this occupation is at most {max}.", "该职业的信誉最高为 {max}。"),
    "pick_no_such": ("That occupation has no such skill choice.", "该职业没有这一项技能选择。"),
    "pick_not_option": ("That skill is not one of the options for this choice.", "该技能不在此项的可选范围内。"),
    "pick_taken": ("That skill is already one of your occupation skills.", "该技能已是你的本职技能。"),
    # --- batch allocation -----------------------------------------------------------------
    "batch_occ_over": ("Occupation points would exceed the budget by {over} ({after} of {total}; "
                       "{left} occupation points were left).",
                       "职业点数将超出预算 {over} 点（{after}/{total}；修改前剩余 {left} 点）。"),
    "batch_int_over": ("Personal interest points would exceed the budget by {over} ({after} of {total}; "
                       "{left} personal interest points were left).",
                       "兴趣点数将超出预算 {over} 点（{after}/{total}；修改前剩余 {left} 点）。"),
    "batch_remove_too_many": ("{skill}: cannot remove {n} points; only {have} are allocated.",
                              "{skill}：无法减少 {n} 点，目前只分配了 {have} 点。"),
    "batch_bad_number": ("{skill}: “{text}” is not a whole number.", "{skill}：“{text}”不是整数。"),
    "batch_signed_in_set": ("{skill}: “{text}” has a + or - sign, but the forms are set to **set points**. Type "
                            "the number of points the skill should have, or switch the forms to add/remove.",
                            "{skill}：“{text}”带有 + 或 - 号，但表单当前为**设定点数**。请填写该技能应有的点数，"
                            "或把表单切换为增减。"),
    "batch_occ_not_allowed": ("{skill}: occupation points can only go to this occupation's skills and Credit Rating.",
                              "{skill}：职业点数只能分配给本职技能和信誉。"),
    "batch_over_max": ("{skill} would be {total}; the maximum at creation is {max}.",
                       "{skill} 将达到 {total}；创建时上限为 {max}。"),
    "batch_credit_max": ("Credit Rating would be {total}; this occupation allows at most {max}.",
                         "信誉将达到 {total}；该职业最高为 {max}。"),
    "batch_mythos": ("Cthulhu Mythos cannot be raised during creation.", "创建调查员时不能提升克苏鲁神话。"),
    # --- service --------------------------------------------------------------------------
    "not_draft": ("Creation steps are only available while the investigator is a draft.",
                  "仅在调查员为草稿时才能进行创建步骤。"),
    "choose_occupation_first": ("Choose an occupation first.", "请先选择职业。"),
    "no_occupation_match": ("No occupation matching {ref}.", "找不到与 {ref} 匹配的职业。"),
    "confirm_occupation_change": ("Changing occupation clears your occupation skill choices and occupation points "
                                  "(personal interest points are kept). Confirm to continue.",
                                  "更换职业会清除本职技能选择和职业点数（兴趣点数保留）。请确认后继续。"),
    "credit_range_format": ("Credit Rating range must look like 10-40.", "信誉范围格式应为 10-40。"),
    "unknown_skill": ("Unknown skill {text}.", "未知技能：{text}。"),
    "formula_choice_invalid": ("{occupation} lets you choose from {stats}.", "{occupation} 可选择的属性为：{stats}。"),
    "base_unknown": ("{skill}'s base needs characteristics that are not entered yet.",
                     "{skill} 的基础值需要尚未填写的属性。"),
    "reconcile_first": ("{skill} has a hand-entered value ({value}). Reconcile it first "
                        "(convert to points or discard) on the Review step.",
                        "{skill} 有手动输入的值（{value}）。请先在“检查”步骤中处理（转换为点数或舍弃）。"),
    "no_manual_value": ("{skill} has no hand-entered value.", "{skill} 没有手动输入的值。"),
    "reconcile_action": ("Action must be 'convert' or 'discard'.", "操作只能是“转换”或“舍弃”。"),
    "mythos_cannot_convert": ("Cthulhu Mythos cannot be bought with points at creation; discard it.",
                              "创建时不能用点数购买克苏鲁神话，请舍弃。"),
    "below_base": ("{skill} ({value}) is below its base ({base}); discard it instead.",
                   "{skill}（{value}）低于基础值（{base}），请改为舍弃。"),
    "convert_failed": ("Cannot convert {skill} {value} into points: {reason}", "无法将 {skill} {value} 转换为点数：{reason}"),
    "set_skill_during_creation": ("During occupation-based creation, skills are set with skill points "
                                  "(Occupation & skills, or /character allocate). {skill} was not changed.",
                                  "职业创建过程中，技能值只能通过技能点数设定（“职业与技能”或 /character allocate）。"
                                  "{skill} 未被修改。"),
    "unspent_points": ("{occ} occupation and {int} personal interest points are unspent and will be lost. "
                       "Confirm to finish anyway.",
                       "还有 {occ} 点职业点数和 {int} 点兴趣点数未分配，完成后将作废。请确认后再完成。"),
    "not_finished": ("Not finished yet:\n- {errors}", "尚未完成：\n- {errors}"),
    "hb_name": ("Occupation name must be 1-64 characters.", "职业名称须为 1–64 个字符。"),
    "hb_credit": ("Credit Rating range must satisfy 0 ≤ min ≤ max ≤ 99.", "信誉范围须满足 0 ≤ 最小值 ≤ 最大值 ≤ 99。"),
    "hb_formula": ("Formula must be EDU*4 or EDU*2 + one characteristic ×2 (e.g. EDU*2+DEX*2).",
                   "公式须为 EDU*4 或 EDU*2 + 一项属性 ×2（例如 EDU*2+DEX*2）。"),
    "hb_formula_stat": ("Second formula characteristic must be one of {stats}.", "公式中的第二项属性须为以下之一：{stats}。"),
    # --- wizard UI ------------------------------------------------------------------------
    "step_characteristics": ("1 · Characteristics", "1 · 属性"),
    "step_occupation": ("2 · Occupation", "2 · 职业"),
    "step_choices": ("3 · Occupation skill choices", "3 · 本职技能选择"),
    "step_allocation": ("4 · Skill points", "4 · 技能点数"),
    "step_review": ("5 · Review", "5 · 检查"),
    "nav_occupation": ("Occupation", "职业"),
    "nav_choices": ("Choices", "技能选择"),
    "nav_allocation": ("Points", "点数"),
    "nav_review": ("Review", "检查"),
    "nav_sheet": ("Sheet", "角色卡"),
    "footer_saves": ("Changes save immediately · resume any time from the sheet editor",
                     "更改会立即保存 · 可随时从角色卡编辑器继续"),
    "footer_choices": ("A complete group is saved at once · a partly filled group, or a change that returns "
                       "occupation points, waits for Save choices · resume any time from the sheet editor",
                       "整组选满即自动保存 · 未选满的组或会退回职业点数的更改需按“保存选择” · 可随时从角色卡编辑器继续"),
    "enter_chars_first": ("Enter or roll all characteristics and Luck first (sheet editor buttons).",
                          "请先填写或掷出所有属性和幸运（角色卡编辑器按钮）。"),
    "occ_current": ("Current occupation: **{name}**", "当前职业：**{name}**"),
    "occ_intro": ("Pick an occupation from the menu, search by English or Chinese name, or define a custom one.",
                  "从菜单中选择职业，可用中文或英文名称搜索，也可以自定义职业。"),
    "occ_search_result": ("🔎 Search: `{query}` — {n} match(es)", "🔎 搜索：`{query}` — {n} 个结果"),
    "occ_confirm_title": ("Confirm change", "确认更换"),
    "occ_confirm_body": ("Switch to **{name}**? This clears your occupation skill choices and occupation points. "
                         "Personal interest points are kept.",
                         "更换为 **{name}**？这会清除本职技能选择和职业点数，兴趣点数保留。"),
    "occ_placeholder": ("Choose an occupation… (page {page}/{pages})", "选择职业…（第 {page}/{pages} 页）"),
    "occ_option_desc": ("Credit {min}-{max} · {formula}", "信誉 {min}-{max} · {formula}"),
    "btn_search": ("Search", "搜索"),
    "btn_custom": ("Custom occupation", "自定义职业"),
    "btn_confirm_change": ("Confirm change", "确认更换"),
    "btn_cancel": ("Cancel", "取消"),
    "occ_set": ("Occupation set to **{name}**.", "职业已设为 **{name}**。"),
    "occ_search_title": ("Search occupations", "搜索职业"),
    "occ_search_label": ("English or Chinese name (blank = all)", "中文或英文名称（留空显示全部）"),
    "occ_search_example": ("doctor", "医生"),
    "hb_title": ("Custom occupation (agree with Keeper)", "自定义职业（需守密人同意）"),
    "hb_label_name": ("Occupation name", "职业名称"),
    "hb_label_credit": ("Credit Rating range", "信誉范围"),
    "hb_label_formula": ("Skill points formula", "职业点数公式"),
    "hb_created": ("Custom occupation **{name}** created. Now choose its 8 skills.",
                   "已创建自定义职业 **{name}**。现在选择它的 8 项技能。"),
    "f_credit": ("Credit Rating", "信誉"),
    "f_points": ("Occupation skill points", "职业技能点数"),
    "f_skills": ("Occupation skills", "本职技能"),
    "f_notes": ("Notes", "备注"),
    "note_unverified": ("Imported from a community sheet; not yet verified against the rulebook.",
                        "导入自社区角色卡，尚未与规则书核对。"),
    "note_homebrew": ("Homebrew occupation: agree its skills and Credit Rating with your Keeper.",
                      "自定义职业：请与守密人商定技能和信誉。"),
    "note_keeper": ("Keeper option: {text}", "守密人选项：{text}"),
    "tag_classic": ("classic", "古典"),
    "tag_modern": ("modern", "现代"),
    "tag_homebrew": ("homebrew", "自定义"),
    "slot_any_1": ("any 1 other skill", "任意 1 项其他技能"),
    "slot_any_n": ("any {n} other skills", "任意 {n} 项其他技能"),
    "slot_choose": ("{n} of: {options}", "从 {options} 中选 {n} 项"),
    "credit_rating_always": ("Credit Rating (always an occupation skill)", "信誉（始终为本职技能）"),
    "choices_header": ("**{occ}** — {done}/{total} choices made · {left} remaining",
                       "**{occ}** — 已选 {done}/{total} 项 · 剩余 {left} 项"),
    "choices_none": ("**{occ}** has no skills to choose. Continue to **Points**.",
                     "**{occ}** 没有需要选择的技能。请继续到**点数**。"),
    "choices_done": ("All occupation skills chosen. Now spend your points.", "本职技能已全部选好。现在分配点数。"),
    "picker_category_ph": ("Choose a category… ({n} skills available)", "选择类别…（共 {n} 项可选）"),
    "picker_skill_ph": ("Choice {i}/{n} — pick a skill", "第 {i}/{n} 项 — 选择技能"),
    "picker_skill_ph_any": ("Pick a skill", "选择技能"),
    "picker_page_suffix": (" (page {p}/{pages})", "（第 {p}/{pages} 页）"),
    "picker_hint_categories": ("Choose a category below, or **Search** in English or Chinese.",
                               "在下方选择类别，或用中文/英文**搜索**。"),
    "picker_results": ("🔎 `{query}`: {n} match(es)", "🔎 `{query}`：{n} 个结果"),
    "picker_category_shown": ("Category: **{name}** ({n})", "类别：**{name}**（{n}）"),
    "picker_no_results": ("No available skill matches `{query}`.", "没有可选技能匹配 `{query}`。"),
    "picker_option_desc": ("Base {base}", "基础值 {base}"),
    "picker_search_title": ("Search skills", "搜索技能"),
    "picker_search_label": ("Skill name", "技能名称（中文或英文）"),
    "picker_search_example": ("Spot Hidden", "侦查"),
    "group_too_many": ("This group allows {n} skills. Untick one before adding another.",
                       "此组最多 {n} 项技能。请先取消一项再添加。"),
    "group_title": ("👉 Group {i}/{n}: {slot}", "👉 第 {i}/{n} 组：{slot}"),
    "group_selected": ("Selected ({k}/{n}): {skills}", "已选（{k}/{n}）：{skills}"),
    "group_selected_none": ("Nothing selected yet.", "尚未选择。"),
    "group_unsaved": ("⚠️ Not saved yet — press **Save choices**.", "⚠️ 尚未保存 — 请按 **保存选择**。"),
    "group_saved_state": ("✔ Saved.", "✔ 已保存。"),
    "group_refund": ("Saving returns {points} occupation points from {skill}, which is no longer an occupation skill.",
                     "保存后 {skill} 不再是本职技能，其 {points} 职业点数将退回。"),
    "group_ph": ("Group {i}/{n} — tick up to {k}", "第 {i}/{n} 组 — 最多勾选 {k} 项"),
    "group_saved_msg": ("✅ Saved: {skills}.", "✅ 已保存：{skills}。"),
    "group_unchanged": ("Nothing changed in this group.", "此组没有变化。"),
    "group_overview": ("Groups", "选择组"),
    "btn_save_group": ("Save choices", "保存选择"),
    "btn_clear_group": ("Clear", "清空"),
    "btn_prev_group": ("◀ Group", "◀ 上一组"),
    "btn_next_group": ("Group ▶", "下一组 ▶"),
    "btn_interest_skills": ("Interest skills", "兴趣技能"),
    "interest_screen_field": ("Your personal interest skills", "你的兴趣技能"),
    "interest_none": ("No personal interest points yet. Use **Add skill** to choose one.",
                      "还没有分配兴趣点数。用 **添加技能** 选择一项。"),
    "interest_row": ("{skill}: {interest} interest → {total}", "{skill}：兴趣 {interest} → {total}"),
    "interest_pick_ph": ("Choose a skill to edit or remove…", "选择要编辑或移除的技能…"),
    "interest_selected": ("Selected: **{skill}** — {interest} interest points (skill {total})",
                          "当前：**{skill}** — 兴趣 {interest} 点（技能值 {total}）"),
    "interest_remove_confirm": ("Remove all {points} interest points from **{skill}**? They go back to your budget. "
                                "Press **Confirm remove**.",
                                "移除 **{skill}** 的全部 {points} 兴趣点数？点数将退回预算。请按 **确认移除**。"),
    "btn_edit_skill": ("Edit", "编辑"),
    "btn_remove_skill": ("Remove", "移除"),
    "btn_confirm_remove": ("Confirm remove", "确认移除"),
    "btn_add_skill": ("Add skill", "添加技能"),
    "btn_edit_previous": ("Edit {skill} again", "再次编辑 {skill}"),
    "btn_overview": ("Overview", "总览"),
    "edit_one_ph": ("Edit one skill…", "编辑单项技能…"),
    "edit_one_desc": ("occupation {occ} · interest {interest} · total {total}",
                      "职业 {occ} · 兴趣 {interest} · 合计 {total}"),
    "skill_modal_occ": ("Occupation points (now {current})", "职业点数（当前 {current}）"),
    "skill_modal_int": ("Personal interest (now {current})", "兴趣点数（当前 {current}）"),
    "btn_prev_choice": ("◀ Choice", "◀ 上一项"),
    "btn_next_choice": ("Choice ▶", "下一项 ▶"),
    "btn_all_categories": ("All categories", "全部类别"),
    "btn_prev_page": ("◀ Page", "◀ 上一页"),
    "btn_next_page": ("Page ▶", "下一页 ▶"),
    "btn_back": ("Back", "返回"),
    "budget_occ": ("Occupation", "职业"),
    "budget_int": ("Personal interest", "兴趣"),
    "budget_used": ("{spent}/{total} used · **{left} left**", "已用 {spent}/{total} · **剩余 {left}**"),
    "alloc_page_field": ("Occupation skills (page {p}/{pages})", "本职技能（第 {p}/{pages} 页）"),
    "alloc_other_field": ("Other skills (personal interest)", "其他技能（兴趣点数）"),
    "alloc_how_field": ("How", "说明"),
    "alloc_how_set": ("**The forms set points.** Each field holds the points that skill has from one budget, "
                      "not the skill's value: type the number of points it should have (blank = 0).",
                      "**表单为设定点数。** 每一栏是该技能从某一预算获得的点数，而不是技能数值：填写它应有的点数"
                      "（留空 = 0）。"),
    "alloc_how_add": ("**The forms add or remove points.** Type 10 or +10 to add, -5 to remove "
                      "(blank = no change).",
                      "**表单为增减点数。** 输入 10 或 +10 增加，-5 减少（留空 = 不变）。"),
    "alloc_how_together": ("A form with several skills is checked as a whole, so points can move from one skill "
                           "to another in one go.",
                           "含多项技能的表单会整体检查，因此可以一次把点数从一个技能挪到另一个技能。"),
    "alloc_how_common": ("**Other skill** picks any other skill (not Cthulhu Mythos) for personal interest "
                         "points. Max 99 per skill; Credit Rating must end in the occupation's range.",
                         "**其他技能**可为其他任意技能（克苏鲁神话除外）分配兴趣点数。每项技能最高 99；"
                         "信誉须在职业范围内。"),
    "btn_occ_points": ("Occupation points", "职业点数"),
    "btn_int_points": ("Interest points", "兴趣点数"),
    "btn_other_skill": ("Other skill", "其他技能"),
    "btn_mode_set": ("Forms set points · switch to add/remove", "表单：设定点数 · 切换为增减"),
    "btn_mode_add": ("Forms add/remove points · switch to set", "表单：增减点数 · 切换为设定"),
    "formula_field": ("Skill-point formula", "职业点数公式"),
    "formula_choose": ("{formula}: you choose which characteristic counts. ", "{formula}：由你选择计入哪一项属性。"),
    "formula_chosen": ("Chosen: **{stat}**.", "已选择：**{stat}**。"),
    "formula_suggested": ("Using the suggestion **{stat}** until you choose.", "在你选择前使用建议值 **{stat}**。"),
    "stat_option": ("{stat}×{mult} = {value}", "{stat}×{mult} = {value}"),
    "stat_suggested": (" (suggested)", "（建议）"),
    "stat_placeholder": ("Characteristic for skill points", "用于职业点数的属性"),
    "stat_set": ("Skill points now use **{stat}**.", "职业点数现使用 **{stat}**。"),
    "modal_set_occ": ("Set occupation points · {left} left", "设定职业点数 · 剩余 {left}"),
    "modal_add_occ": ("Add occupation points · {left} left", "增减职业点数 · 剩余 {left}"),
    "modal_set_int": ("Set interest points · {left} left", "设定兴趣点数 · 剩余 {left}"),
    "modal_add_int": ("Add interest points · {left} left", "增减兴趣点数 · 剩余 {left}"),
    "field_label": ("{skill} · now {current} (base {base})", "{skill} · 当前 {current}（基础 {base}）"),
    "field_ph_set": ("Points from this budget (blank = 0)", "来自此预算的点数（留空 = 0）"),
    "field_ph_add": ("10 or +10 to add, -5 to remove", "输入 10 或 +10 增加，-5 减少"),
    "result_saved": ("Saved.", "已保存。"),
    "result_nothing_changed": ("No changes.", "没有更改。"),
    "result_nothing_saved": ("Nothing was saved:", "未保存任何更改："),
    "change_line": ("{skill}: {budget} {old} → {new} ({delta})", "{skill}：{budget} {old} → {new}（{delta}）"),
    "remaining_line": ("Left: occupation {occ} · personal interest {int}", "剩余：职业 {occ} · 兴趣 {int}"),
    "interest_pick_header": ("Pick a skill to give personal interest points to.", "选择要分配兴趣点数的技能。"),
    "interest_modal_title": ("Interest points · {skill}", "兴趣点数 · {skill}"),
    "interest_modal_label_set": ("Interest points (now {current}, {left} left)",
                                 "兴趣点数（当前 {current}，剩余 {left}）"),
    "interest_modal_label_add": ("Interest: add or remove (now {current}, {left} left)",
                                 "兴趣点数增减（当前 {current}，剩余 {left}）"),
    "review_must_fix": ("**Must fix before finishing:**", "**完成前必须修正：**"),
    "review_ok": ("✅ Meets the occupation and skill-point rules checked by the bot.",
                  "✅ 符合机器人检查的职业与技能点规则。"),
    "review_notes": ("**Notes:**", "**备注：**"),
    "review_ok_notes": ("🟠 Passes the occupation and skill-point rules checked by the bot. Notes for the Keeper: "
                        "**{n}** (below).",
                        "🟠 符合机器人检查的职业与技能点规则。给守秘人的备注：**{n}** 条（见下）。"),
    "creation_notes_title": ("Keeper notes (from creation)", "守秘人备注（来自创建）"),
    "creation_notes_more": ("… and {n} more notes not shown", "……另有 {n} 条备注未显示"),
    "btn_finish_unchecked": ("Finish unchecked", "不检查直接完成"),
    "review_skills": ("Skills", "技能"),
    "review_manual_title": ("Hand-entered values to reconcile", "需处理的手动输入值"),
    "review_manual_body": ("These were typed in before the occupation was chosen, so they are not paid for with points. "
                           "Choose for each: **convert** (spend points to reach the same value, if the budgets and "
                           "rules allow) or **discard** (back to the base value). Nothing changes until you choose.",
                           "这些值是在选择职业前手动输入的，没有用点数购买。请逐项选择：**转换**（在预算和规则允许时"
                           "花费点数保留该值）或**舍弃**（恢复为基础值）。在你选择前不会有任何更改。"),
    "manual_line": ("• {skill}: {value} (base {base})", "• {skill}：{value}（基础 {base}）"),
    "btn_finish": ("Finish creation", "完成创建"),
    "btn_finish_unspent": ("Finish ({n} points unspent)…", "完成（{n} 点未分配）…"),
    "btn_finish_confirm": ("Confirm: finish and lose {n} points", "确认：完成并放弃 {n} 点"),
    "unspent_confirm": ("Unspent points are not carried over. Click again to finish anyway.",
                        "未分配的点数不会保留。再次点击以确认完成。"),
    "reconcile_ph": ("Reconcile a hand-entered value…", "处理手动输入的值…"),
    "reconcile_convert": ("Convert {skill} ({value})", "转换 {skill}（{value}）"),
    "reconcile_discard": ("Discard {skill} ({value})", "舍弃 {skill}（{value}）"),
    "reconcile_convert_desc": ("Spend points to keep this value", "花费点数保留该值"),
    "reconcile_discard_desc": ("Remove it; the skill returns to its base", "删除；技能恢复为基础值"),
    "reconciled_convert": ("{skill} converted into points.", "{skill} 已转换为点数。"),
    "reconciled_discard": ("{skill} discarded (back to base).", "{skill} 已舍弃（恢复为基础值）。"),
    "creation_finished": ("✅ **{name}** is created: occupation, skill choices and skill points meet the rules the bot "
                          "checks. Age adjustments are not automated yet; confirm them with your Keeper.",
                          "✅ **{name}** 创建完成：职业、技能选择和技能点数符合机器人检查的规则。"
                          "年龄调整尚未自动化，请与守密人确认。"),
    "pc_creation_finished": ("✅ **{name}** is created: archetype, talents, occupation, skill choices and skill "
                             "points meet the rules the bot checks. Pulp heroes take no age adjustments.",
                             "✅ **{name}** 创建完成：原型、天赋、职业、技能选择和技能点数符合机器人检查的规则。"
                             "低俗英雄不作年龄调整。"),
    "table_skill": ("Skill", "技能"),
    "alloc_reply": ("**{inv}**: {skill} = **{value}**", "**{inv}**：{skill} = **{value}**"),
    "value_base": ("base", "基础值"),
    # --- campaigns: errors -----------------------------------------------------------------
    "campaign_not_found": ("Campaign not found, or you are not a member of it.", "找不到该团，或你不是该团成员。"),
    "keeper_only": ("Only this campaign's Keepers can do that.", "只有本团的守密人可以执行此操作。"),
    "primary_keeper_only": ("Only this campaign's primary Keeper can do that.", "只有本团的主守密人可以执行此操作。"),
    "reason_too_long": ("Reason must be at most {max} characters.", "原因最多 {max} 个字符。"),
    "campaign_name_invalid": ("Campaign name must be 1-{max} characters.", "团名须为 1–{max} 个字符。"),
    "channel_taken": ("This channel already belongs to another campaign.", "该频道已属于其他团。"),
    "channel_not_linked": ("This channel is not linked to the campaign.", "该频道未关联到本团。"),
    "cannot_invite_self": ("You cannot invite yourself.", "不能邀请自己。"),
    "already_member": ("That user is already a member of this campaign.", "该用户已是本团成员。"),
    "join_needs_ready": ("Only finished investigators can join a campaign (finish the sheet first).",
                         "只有已完成的调查员才能加入团（请先完成角色卡）。"),
    "keepers_do_not_join": ("Keepers of this campaign do not join it with an investigator.",
                            "本团守密人不能以调查员身份加入。"),
    "already_participating": ("You already play an investigator in this campaign. Leave first to switch.",
                              "你已在本团中使用一名调查员。如需更换，请先退出。"),
    "no_request": ("That user has no pending request to join.", "该用户没有待处理的加入申请。"),
    "request_investigator_unavailable": ("The investigator in that request is no longer available.",
                                         "该申请中的调查员已不可用。"),
    "not_a_member": ("That user is not a member of this campaign.", "该用户不是本团成员。"),
    "remove_keeper_via_assistant": ("Keepers are managed with /keeper assistant.", "守密人请通过 /keeper assistant 管理。"),
    "primary_cannot_leave": ("The primary Keeper cannot leave the campaign.", "主守密人不能退出本团。"),
    "cannot_change_own_role": ("You cannot change your own role.", "不能更改自己的角色。"),
    "assistant_is_player": ("That user plays an investigator here; remove them as a player first.",
                            "该用户正在本团中使用调查员；请先将其作为玩家移除。"),
    "not_an_assistant": ("That user is not an assistant Keeper.", "该用户不是助理守密人。"),
    "not_in_campaign": ("That investigator is not participating in this campaign.", "该调查员没有参与本团。"),
    "unknown_resource": ("Unknown value {field}.", "未知数值：{field}。"),
    "resource_unknown_max": ("{field} has no maximum yet (characteristics missing).", "{field} 尚无上限（缺少属性）。"),
    "resource_out_of_range": ("{field} must be between 0 and {max} (got {value}).",
                              "{field} 须在 0 到 {max} 之间（输入为 {value}）。"),
    "confirm_needed": ("This change lowers a value or reaches 0. Confirm to apply it.",
                       "此更改会降低数值或降至 0，请确认后应用。"),
    "condition_invalid": ("Condition label must be 1-{max} characters.", "状态标签须为 1–{max} 个字符。"),
    "condition_duplicate": ("That condition is already active.", "该状态已存在。"),
    "condition_limit": ("At most {max} active conditions per investigator.", "每名调查员最多 {max} 个状态。"),
    "condition_not_found": ("Condition not found (it may already be removed).", "找不到该状态（可能已被移除）。"),
    "event_not_found": ("History entry not found.", "找不到该历史记录。"),
    "already_reverted": ("That change was already reverted.", "该更改已被撤销。"),
    "not_revertible": ("Only resource and condition changes can be reverted (not reverts themselves).",
                       "只能撤销数值和状态的更改（撤销操作本身不能再撤销）。"),
    "changed_since": ("{field} changed again since (now {current}, that change set {expected}); "
                      "adjust it directly instead.",
                      "{field} 之后已再次更改（当前 {current}，该记录设为 {expected}）；请直接调整。"),
    "changed_since_condition": ("That condition changed again since; adjust it directly instead.",
                                "该状态之后已再次更改；请直接调整。"),
    "rules_unknown": ("Unsupported rule setting(s): {keys}.", "不支持的规则设置：{keys}。"),
    "rules_critical_range": ("Critical range must be between {lo} and {hi}.", "大成功范围须在 {lo} 到 {hi} 之间。"),
    "rules_fumble_mode": ("Fumble rule must be one of: {modes}.", "大失败规则须为以下之一：{modes}。"),
    "rules_visibility_mode": ("Roll visibility must be one of: {modes}.", "检定可见性须为以下之一：{modes}。"),
    # --- rolls and Luck spending ---------------------------------------------------------
    "difficulty_invalid": ("Difficulty must be one of: {modes}.", "难度须为以下之一：{modes}。"),
    "roll_not_found": ("No such roll of yours.", "找不到你的这次检定。"),
    "roll_changed": ("This roll changed since this prompt was shown. Nothing was spent; open it again.",
                     "此提示显示后检定已有变化，未消耗幸运；请重新打开。"),
    "luck_changed": ("Your Luck changed while confirming. Nothing was spent; try again.",
                     "确认期间你的幸运值已变化，未消耗幸运；请重试。"),
    "luck_not_on_pushed": ("Luck cannot be spent on a pushed roll.", "孤注一掷的检定不能消耗幸运。"),
    "luck_needs_investigator": ("Luck can only be spent on your investigator's own skill or characteristic rolls.",
                                "只能在你的调查员自己的技能或属性检定上消耗幸运。"),
    "luck_not_on_luck": ("Luck cannot be spent on Luck rolls.", "幸运检定不能消耗幸运。"),
    "luck_not_on_san": ("Luck cannot be spent on Sanity rolls.", "理智检定不能消耗幸运。"),
    "luck_rule_off": ("Luck spending is not enabled for this roll (campaign rule).",
                      "此检定未启用幸运消耗（团规则）。"),
    "luck_already_spent": ("Luck was already spent on this roll.", "此检定已消耗过幸运。"),
    "luck_not_on_fumble": ("A fumble cannot be changed with Luck.", "大失败不能用幸运改变。"),
    "luck_already_met": ("This roll already meets the required difficulty.", "此检定已达到所需难度。"),
    "luck_no_upgrade": ("This roll is already an Extreme success or better; Luck cannot improve it.",
                        "此检定已是极难成功或更好，幸运无法再提升。"),
    "luck_not_latest": ("You have rolled again with this investigator since; Luck can only be spent on the latest roll.",
                        "此后你已用该调查员再次检定；只能在最近一次检定上消耗幸运。"),
    "luck_expired": ("Luck must be spent right after the roll; this one is too old.",
                     "幸运须在检定后立即消耗；此检定已过时。"),
    "luck_unavailable": ("This investigator's Luck is not available here (left the campaign, or archived).",
                         "此处无法使用该调查员的幸运（已退出团或已归档）。"),
    "luck_unreachable": ("The required difficulty cannot be reached at this target, even with Luck.",
                         "以此目标值即使消耗幸运也无法达到所需难度。"),
    "luck_not_enough": ("Not enough Luck to reach the required difficulty.", "幸运不足以达到所需难度。"),
    "luck_over_cap": ("Every Luck option on this roll costs more than the campaign's per-roll Luck limit.",
                      "此检定的每个幸运选项都超过了本团每次检定的幸运上限。"),
    "diff_regular": ("Regular", "常规"),
    "diff_hard": ("Hard", "困难"),
    "diff_extreme": ("Extreme", "极难"),
    "lvl_CRITICAL": ("Critical success", "大成功"),
    "lvl_EXTREME": ("Extreme success", "极难成功"),
    "lvl_HARD": ("Hard success", "困难成功"),
    "lvl_SUCCESS": ("Regular success", "常规成功"),
    "lvl_FAIL": ("Failure", "失败"),
    "lvl_FUMBLE": ("Fumble", "大失败"),
    "roll_required": ("Required: **{difficulty}** — {verdict}", "所需难度：**{difficulty}** — {verdict}"),
    "roll_met": ("✅ met", "✅ 达成"),
    "roll_not_met": ("❌ not met", "❌ 未达成"),
    "roll_rolled_level": ("Rolled: **{level}**", "掷出：**{level}**"),
    "roll_no_bp_dice": ("ℹ️ Rolled as asked, but the rules give Sanity and Luck rolls no bonus or penalty dice "
                        "(Keeper Rulebook p. 154; Investigator Handbook p. 220).",
                        "ℹ️ 已按要求掷骰，但规则中理智检定与幸运检定不使用奖励骰或惩罚骰"
                        "（守秘人规则书第 154 页；调查员手册第 220 页）。"),
    "roll_luck_line": ("🍀 Luck spent: {cost} — {natural} → **{effective}** ({level})",
                       "🍀 消耗幸运：{cost} — {natural} → **{effective}**（{level}）"),
    "roll_luck_note": ("Rolled {natural} ({level}); the original roll is kept.", "原始掷骰 {natural}（{level}），已保留。"),
    "roll_footer": ("Roll #{id}", "检定 #{id}"),
    "luck_button": ("Spend Luck…", "消耗幸运…"),
    "luck_prompt": ("Spend Luck on roll #{id} ({subject}, rolled {natural} vs {target})? Your Luck: {luck}.",
                    "在检定 #{id}（{subject}，掷出 {natural}，目标 {target}）上消耗幸运？当前幸运：{luck}。"),
    "luck_option": ("{level}: spend {cost} → {effective} (Luck {after})", "{level}：消耗 {cost} → {effective}（幸运剩 {after}）"),
    "luck_option_short": ("{difficulty}: −{cost} Luck", "{difficulty}：−{cost} 幸运"),
    "luck_campaign_note": ("This spends your investigator's Luck in **{campaign}**; the Keeper sees it in the history.",
                           "这会在 **{campaign}** 中消耗你的调查员的幸运；守秘人可在记录中看到。"),
    "luck_personal_note": ("This spends your investigator's Luck.", "这会消耗你的调查员的幸运。"),
    "un_luck_in_campaign": ("This investigator plays in a campaign: spend its Luck on rolls in that campaign's channel.",
                            "该调查员正在参与团：请在该团的频道中掷骰并消耗幸运。"),
    "luck_spent_done": ("🍀 Spent {cost} Luck: {natural} → {effective} ({level}). Luck {before} → {after}.",
                        "🍀 已消耗 {cost} 幸运：{natural} → {effective}（{level}）。幸运 {before} → {after}。"),
    "luck_not_yours": ("Only the player who rolled can spend Luck on this roll.", "只有掷骰的玩家才能在此检定上消耗幸运。"),
    "rolls_title": ("🎲 Your recent rolls", "🎲 你最近的检定"),
    "rolls_empty": ("You have no recorded rolls yet.", "你还没有检定记录。"),
    "rolls_detail_title": ("🎲 Roll #{id} — {subject}", "🎲 检定 #{id} — {subject}"),
    "rolls_private": ("private", "暗骰"),
    "rolls_public": ("public", "公开"),
    "rolls_dice": ("Dice", "骰子"),
    "rolls_context": ("Context", "场合"),
    "rolls_changes": ("Changes", "变更"),
    "rolls_none": ("none", "无"),
    "rolls_personal": ("personal", "个人"),
    "rolls_bp": ("{mode} dice {count}: {candidates} (units {ones})", "{mode}骰 {count}：{candidates}（个位 {ones}）"),
    "rolls_bonus": ("bonus", "奖励"),
    "rolls_penalty": ("penalty", "惩罚"),
    "rolls_luck_status": ("Luck: {status}", "幸运：{status}"),
    "rolls_luck_available": ("can be spent (see the roll's button)", "可消耗（使用检定上的按钮）"),
    "rolls_improvement": ("Improvement check: {status}", "成长检定：{status}"),
    "rolls_improvement_yes": ("earned", "获得"),
    "rolls_improvement_no_luck": ("not earned — the required level was reached with Luck",
                                  "未获得 — 所需难度是靠幸运达成的"),
    "rolls_improvement_no": ("not earned", "未获得"),
    "rolls_improvement_bonus": ("not earned — the roll used a bonus die", "未获得 — 本次检定使用了奖励骰"),
    "rolls_improvement_never": ("not earned — this skill never earns one", "未获得 — 此技能不获得成长检定"),
    "ev_luck_spend": ("spent Luck {old} → {new}", "消耗幸运 {old} → {new}"),
    "rules_luck_spending": ("Luck spending must be on or off.", "幸运消耗须为开启或关闭。"),
    "rules_ruleset": ("Ruleset must be one of: {modes}.", "规则集须为以下之一：{modes}。"),
    "rules_luck_cap": ("Luck limit per roll must be one of: {modes} (0 = no limit).",
                       "每次检定的幸运上限须为以下之一：{modes}（0 = 无上限）。"),
    "rules_pulp_talents": ("Number of pulp talents must be between {lo} and {hi}.",
                           "低俗天赋数量须在 {lo} 到 {hi} 之间。"),
    "rules_flag": ("{name} must be on or off.", "{name} 须为开启或关闭。"),
    "rules_fumble_cost": ("Luck cost to ignore a fumble must be one of: {modes} (0 = not allowed).",
                          "以幸运忽略大失败的花费须为以下之一：{modes}（0 = 不允许）。"),
    "ruleset_invalid": ("Unknown ruleset {value}; use coc7e or pulp.", "未知规则集 {value}；请使用 coc7e 或 pulp。"),
    "ruleset_draft_only": ("The ruleset can only be changed while the investigator is a draft.",
                           "只能在调查员仍为草稿时更改规则集。"),
    "in_campaign": ("{name} is playing in a campaign ({campaigns}). Leave the campaign first.",
                    "{name} 正在参与团（{campaigns}）。请先退出该团。"),
    "un_join_other_campaign": ("{name} already plays in **{campaign}**. Leave that campaign first.",
                               "{name} 已在 **{campaign}** 中游玩。请先退出该团。"),
    # lane Un-b: copies of an investigator, and joining offered at Finish
    "un_copy_saved": ("📎 A copy of **{name}** as created was saved as **{copy}** with your archived investigators. "
                      "Bring it back with `/character restore`.",
                      "📎 已将 **{name}** 创建完成时的副本保存为 **{copy}**，放在你已归档的调查员中。"
                      "可用 `/character restore` 恢复。"),
    "un_copy_failed": ("A copy of **{name}** as created could not be saved. The investigator is finished all the same.",
                       "未能保存 **{name}** 创建完成时的副本。调查员仍已完成创建。"),
    "un_copy_made": ("📎 **{copy}** is a copy of **{name}**. It is in no campaign and is not your active "
                     "investigator: pick it with `/character select`.",
                     "📎 **{copy}** 是 **{name}** 的副本。它不在任何团中，也不是你当前使用的调查员："
                     "可用 `/character select` 选择它。"),
    "un_copy_limit": ("You already have {max} live investigators. Archive one before making a copy.",
                      "你已有 {max} 名未归档的调查员。请先归档一名再复制。"),
    "un_copy_name_taken": ("You already have an investigator named {name}. Give the copy another name.",
                           "你已有名为 {name} 的调查员。请为副本另取一个名字。"),
    "un_join_offer": ("**{name}** is in no campaign yet.", "**{name}** 尚未加入任何团。"),
    "un_btn_join": ("Join {campaign}", "加入 {campaign}"),
    "un_use_campaign": ("{name} plays in **{campaign}**: its HP, MP, SAN and Luck change only there. Use `/adjust` "
                        "in that campaign's channel.",
                        "{name} 正在 **{campaign}** 中游玩：其 HP、MP、理智和幸运只能在该团中更改。请在该团的频道使用 "
                        "`/adjust`。"),
    "un_btn_resources": ("Campaign: /adjust", "团内用 /adjust"),
    "adjust_invalid": ("Enter a number like `7`, `+2` or `-3` for {field}.",
                       "{field} 请输入数字，例如 `7`、`+2` 或 `-3`。"),
    "changed_while_confirming": ("{field} changed to {current} while you were confirming (you saw {expected}). "
                                 "Nothing was saved; refresh and try again.",
                                 "确认期间 {field} 已变为 {current}（你看到的是 {expected}）。未保存，请刷新后重试。"),
    "adjust_nothing": ("Nothing to change.", "没有需要更改的内容。"),
    "user_mention_invalid": ("Give a user mention or ID.", "请提供用户提及或用户 ID。"),
    # --- campaigns & Keeper Console UI ----------------------------------------------------
    "res_hp": ("HP", "HP"),
    "res_mp": ("MP", "MP"),
    "res_san": ("SAN", "理智"),
    "res_luck": ("Luck", "幸运"),
    "sheet_campaign_title": ("🎭 Campaign: {name}", "🎭 团：{name}"),
    "sheet_campaign_text": ("While this investigator plays here, change its HP, MP, SAN and Luck with `/adjust` in "
                            "this channel; the change is posted here and the Keeper can undo it.",
                            "该调查员在本团游玩期间，请在本频道用 `/adjust` 更改其 HP、MP、理智和幸运；更改会公布在此处，"
                            "守秘人可以撤销。"),
    "sheet_conditions": ("Conditions: {labels}", "状态：{labels}"),
    "kp_roster_title": ("🕯️ Keeper Console — {name}", "🕯️ 守秘人控制台 — {name}"),
    "kp_roster_empty": ("No investigators yet. Invite players with `/keeper invite`; they join with `/campaign join`.",
                        "暂无调查员。用 `/keeper invite` 邀请玩家，玩家用 `/campaign join` 加入。"),
    "kp_pending": ("⏳ Join requests: {count}", "⏳ 待审批加入请求：{count}"),
    "kp_footer": ("Rules v{version} · {rules} · your role: {role}",
                  "规则 v{version} · {rules} · 你的身份：{role}"),
    "kp_role_keeper": ("Keeper", "守秘人"),
    "kp_role_assistant": ("Assistant Keeper", "助理守秘人"),
    "kp_role_player": ("Player", "玩家"),
    "kp_pick_investigator": ("Inspect an investigator…", "查看调查员…"),
    "kp_pick_request": ("Review a join request…", "审核加入请求…"),
    "kp_btn_refresh": ("Refresh", "刷新"),
    "kp_btn_back": ("Back", "返回"),
    "kp_btn_adjust": ("Adjust HP·MP·SAN·Luck", "调整 HP·MP·理智·幸运"),
    "kp_btn_add_condition": ("Add condition", "添加状态"),
    "kp_btn_remove_condition": ("Remove condition…", "移除状态…"),
    "kp_btn_history": ("History", "记录"),
    "kp_btn_campaign_history": ("Campaign history", "团记录"),
    "kp_btn_confirm": ("Confirm", "确认"),
    "kp_btn_cancel": ("Cancel", "取消"),
    "kp_btn_approve": ("Approve", "批准"),
    "kp_btn_deny": ("Deny", "拒绝"),
    "kp_pick_revert": ("Revert a change…", "撤销某项更改…"),
    "kp_detail_player": ("Player: {user}", "玩家：{user}"),
    "kp_detail_resources": ("Session resources", "本团资源"),
    "kp_detail_conditions": ("Conditions", "状态"),
    "kp_none": ("none", "无"),
    "kp_recent": ("Recent changes", "最近更改"),
    "kp_no_history": ("No recorded changes yet.", "暂无记录。"),
    "kp_history_title": ("📜 History — {name}", "📜 记录 — {name}"),
    "kp_adjust_title": ("Adjust {name}", "调整 {name}"),
    "kp_adjust_hint": ("blank = keep · 7 = set · +2 / -3 = change", "留空=不变 · 7=设为 · +2/-3=增减"),
    "kp_reason": ("Reason (optional, logged)", "原因（可选，会记录）"),
    "kp_condition_label": ("Condition label", "状态名称"),
    "kp_confirm_changes": ("Confirm these changes to **{name}**:", "确认对 **{name}** 的以下更改："),
    "kp_confirm_revert": ("Revert this change? {line}", "撤销这项更改？{line}"),
    "kp_confirm_remove_condition": ("Remove condition **{label}** from **{name}**?",
                                    "从 **{name}** 移除状态 **{label}**？"),
    "kp_change_line": ("{field}: {old} → {new}{max}", "{field}：{old} → {new}{max}"),
    "kp_reaches_zero": (" ⚠️ reaches 0", " ⚠️ 降至 0"),
    "kp_applied": ("✅ Saved.", "✅ 已保存。"),
    "kp_cancelled": ("Cancelled — nothing changed.", "已取消，未作任何更改。"),
    "kp_reverted": ("↩️ Change reverted.", "↩️ 已撤销更改。"),
    "kp_approved": ("✅ Request approved.", "✅ 已批准请求。"),
    "kp_denied": ("Request denied.", "已拒绝请求。"),
    "kp_request_line": ("{user} wants to join with **{name}**.", "{user} 申请以 **{name}** 加入。"),
    "kp_request_gone": ("{user} (investigator no longer available)", "{user}（该调查员已不可用）"),
    "kp_no_campaigns": ("You are not a Keeper of any campaign. Create one with `/campaign create`.",
                        "你不是任何团的守秘人。可用 `/campaign create` 创建。"),
    "kp_choose_campaign": ("You keep several campaigns; name one with the `campaign` option.",
                           "你管理多个团，请在 `campaign` 选项中指定一个。"),
    "ev_created": ("created the campaign", "创建了团"),
    "ev_channel_link": ("linked channel {new}", "关联了频道 {new}"),
    "ev_channel_unlink": ("unlinked channel {old}", "取消关联频道 {old}"),
    "ev_invite": ("invited {new}", "邀请了 {new}"),
    "ev_request": ("asked to join", "申请加入"),
    "ev_join": ("joined", "加入"),
    "ev_deny": ("denied {new}", "拒绝了 {new}"),
    "ev_remove": ("removed {old}", "移除了 {old}"),
    "ev_leave": ("left", "退出"),
    "ev_assistant_add": ("made {new} assistant Keeper", "任命 {new} 为助理守秘人"),
    "ev_assistant_remove": ("removed assistant Keeper {old}", "撤销 {old} 的助理守秘人身份"),
    "ev_resource": ("{field} {old} → {new}", "{field} {old} → {new}"),
    "ev_condition_add": ("added condition {new}", "添加状态 {new}"),
    "ev_condition_remove": ("removed condition {old}", "移除状态 {old}"),
    "ev_revert": ("reverted #{ref}", "撤销了 #{ref}"),
    "ev_rules": ("changed rules", "修改了规则"),
    "ev_roll": ("private roll: {new}", "暗骰：{new}"),
    "ev_other": ("{kind}", "{kind}"),
    "ev_reverted_mark": (" (reverted)", "（已撤销）"),
    "rules_summary": ("critical 01-{critical} · fumble {fumble} · rolls {visibility} · Luck spending {luck}",
                      "大成功 01-{critical} · 大失败 {fumble} · 检定{visibility} · 幸运消耗{luck}"),
    "rules_on": ("on", "开启"),
    "rules_off": ("off", "关闭"),
    "rules_fumble_raw": ("RAW (96-100 below 50)", "规则书（所需值<50 时 96-100）"),
    "rules_fumble_only_100": ("100 only", "仅 100"),
    "rules_vis_public": ("public", "公开"),
    "camp_created": ("🎭 Campaign **{name}** created (#{id}). {channel}Invite players with `/keeper invite`.",
                     "🎭 已创建团 **{name}**（#{id}）。{channel}用 `/keeper invite` 邀请玩家。"),
    "camp_created_channel": ("This channel is linked to it. ", "本频道已与之关联。"),
    "camp_info_title": ("🎭 {name}", "🎭 {name}"),
    "camp_info_none": ("This channel is not linked to a campaign.", "本频道未关联任何团。"),
    "camp_info_body": ("Keeper: {keeper}\nYour role: {role}\nRules v{version}: {rules}",
                       "守秘人：{keeper}\n你的身份：{role}\n规则 v{version}：{rules}"),
    "camp_info_playing": ("Your investigator here: **{name}**", "你在本团的调查员：**{name}**"),
    "camp_joined": ("✅ **{name}** joined **{campaign}**. It plays with its own HP, MP, SAN and Luck, as they are now.",
                    "✅ **{name}** 已加入 **{campaign}**。它在团中使用自己当前的 HP、MP、理智和幸运。"),
    "camp_requested": ("⏳ Request sent. A Keeper of **{campaign}** must approve it.",
                       "⏳ 已发送申请，需由 **{campaign}** 的守秘人批准。"),
    "camp_left": ("You left **{campaign}**. Your investigator keeps its HP, MP, SAN and Luck.",
                  "你已退出 **{campaign}**。你的调查员保留其 HP、MP、理智和幸运。"),
    "camp_leave_confirm": ("Leave **{campaign}**? Your investigator keeps its HP, MP, SAN and Luck.",
                           "退出 **{campaign}**？你的调查员会保留其 HP、MP、理智和幸运。"),
    "kp_invited": ("✉️ {user} is invited to **{campaign}**. They join with `/campaign join`.",
                   "✉️ 已邀请 {user} 加入 **{campaign}**，对方可用 `/campaign join` 加入。"),
    "kp_invite_approved": ("✅ {user}'s pending request to **{campaign}** is approved.",
                           "✅ 已批准 {user} 加入 **{campaign}** 的申请。"),
    "kp_removed": ("{user} was removed from **{campaign}**.", "已将 {user} 移出 **{campaign}**。"),
    "kp_confirm_remove_player": ("Remove {user} from **{campaign}**? Their investigator leaves the roster and keeps "
                                 "its HP, MP, SAN and Luck.",
                                 "将 {user} 移出 **{campaign}**？其调查员会离开名单，并保留其 HP、MP、理智和幸运。"),
    "kp_assistant_added": ("{user} is now an assistant Keeper of **{campaign}**.",
                           "{user} 现为 **{campaign}** 的助理守秘人。"),
    "kp_assistant_removed": ("{user} is no longer an assistant Keeper of **{campaign}**.",
                             "{user} 不再是 **{campaign}** 的助理守秘人。"),
    "kp_channel_linked": ("This channel is now linked to **{campaign}**.", "本频道已关联 **{campaign}**。"),
    "kp_channel_unlinked": ("This channel is no longer linked to **{campaign}**.", "本频道已取消关联 **{campaign}**。"),
    "kp_rules_now": ("Rules for **{campaign}** — v{version}: {rules}", "**{campaign}** 的规则 — v{version}：{rules}"),
    # --- Pulp creation and actions (lane B2; docs/PULP.md) -----------------------------------
    "pulp_over_limit": ("{skill} would be {total}; the bot stores skills up to {max} (a technical limit, "
                        "not a Pulp rule).",
                        "{skill} 将达到 {total}；本机器人最多记录到 {max}（技术限制，不是低俗规则）。"),
    "pulp_only": ("Only Pulp heroes have archetypes and talents.", "只有低俗英雄才有原型和天赋。"),
    "archetype_unknown": ("Unknown archetype {key}.", "未知原型 {key}。"),
    "archetype_core_required": ("Choose the core characteristic: {options}.", "请选择核心属性：{options}。"),
    "archetype_core_invalid": ("{core} is not a core characteristic of this archetype (choose {options}).",
                               "{core} 不是该原型的核心属性（请选择 {options}）。"),
    "archetype_required": ("Choose an archetype and its core characteristic.", "请选择原型及其核心属性。"),
    "arch_not_allowed": ("{skill}: archetype points can only go to the archetype's skills.",
                         "{skill}：原型点数只能分配给该原型的技能。"),
    "arch_over": ("Archetype points would exceed the budget by {over} ({after} of {total}; "
                  "{left} archetype points were left).",
                  "原型点数将超出预算 {over} 点（{after}/{total}；修改前剩余 {left} 点）。"),
    "arch_overspent": ("Archetype points overspent by {n}.", "原型点数超支 {n} 点。"),
    "arch_points_off_list": ("{skill} has archetype points but is not one of the archetype's skills.",
                             "{skill} 不是原型技能，却分配了原型点数。"),
    "warn_arch_unspent": ("{n} archetype points unspent (they are lost).", "还有 {n} 点原型点数未分配（将作废）。"),
    "warn_needs_talent": ("{skill} has points but needs the {talent} talent; check with your Keeper.",
                          "{skill} 分配了点数，但需要 {talent} 天赋；请与守秘人确认。"),
    "unspent_points_pulp": ("{occ} occupation, {int} personal interest and {arch} archetype points are unspent "
                            "and will be lost. Confirm to finish anyway.",
                            "还有 {occ} 点职业点数、{int} 点兴趣点数和 {arch} 点原型点数未分配，完成后将作废。"
                            "请确认后再完成。"),
    "talent_unknown": ("Unknown talent {key}.", "未知天赋 {key}。"),
    "talent_duplicate": ("{key} is listed twice.", "{key} 重复列出。"),
    "talent_too_many": ("At most {n} talents may be chosen.", "最多只能选择 {n} 项天赋。"),
    "talent_already_held": ("The hero already has {key}.", "该英雄已拥有 {key}。"),
    "talent_not_held": ("The hero does not have {key}.", "该英雄没有 {key}。"),
    "talent_source_invalid": ("A {kind} talent cannot come from {source}.", "{kind} 类天赋不能来自 {source}。"),
    "talents_too_few": ("{have} of {n} pulp talents chosen.", "已选择 {have}/{n} 项低俗天赋。"),
    "warn_talents_over": ("{have} pulp talents chosen; the usual number is {n}. Check with your Keeper.",
                          "已选择 {have} 项低俗天赋；通常为 {n} 项。请与守秘人确认。"),
    "talent_required_missing": ("This archetype requires the {key} talent.", "该原型必须选择 {key} 天赋。"),
    "pulp_no_hero": ("No investigator here. Select one with `/character select`.",
                     "此处没有调查员。请用 `/character select` 选择。"),
    "pulp_rules_off": ("Pulp Luck spends need the Pulp ruleset here.", "此处需使用低俗规则集才能进行低俗幸运消耗。"),
    "pulp_campaign_channel": ("You are not playing in this channel's campaign, so this would change your personal "
                              "sheet. Use a channel outside the campaign.",
                              "你没有在本频道的团中游玩，此操作会改动你的个人角色卡。请在团以外的频道使用。"),
    "pulp_luck_unknown": ("This hero has no Luck value yet.", "该英雄尚无幸运值。"),
    "pulp_hp_unknown": ("This hero's hit points are not known yet.", "该英雄的生命值尚未确定。"),
    "pulp_san_unknown": ("This hero's Sanity is not known yet.", "该英雄的理智值尚未确定。"),
    "pulp_luck_short": ("Not enough Luck: this costs {need} and the hero has {have}. Nothing changed.",
                        "幸运不足：需要 {need}，当前 {have}。未作任何更改。"),
    "pulp_avoid_death_off": ("Avoiding Certain Death is off in this campaign.", "本团已关闭“避免必死”。"),
    "pulp_avoid_death_min": ("Avoiding Certain Death needs at least {min} Luck (the hero has {have}).",
                             "避免必死至少需要 {min} 点幸运（当前 {have}）。"),
    "pulp_fumble_off": ("Luck cannot cancel a fumble in this campaign.", "本团不允许用幸运抵消大失败。"),
    "pulp_halve_off": ("Halving Sanity loss with Luck is off in this campaign.", "本团已关闭用幸运减半理智损失。"),
    "pulp_no_resilient": ("Only a hero with the Resilient talent can do that.", "只有拥有“坚韧”天赋的英雄才能这样做。"),
    "pulp_resilient_range": ("Resilient can remove between 0 and {max} points here.", "此处“坚韧”可抵消 0 到 {max} 点。"),
    "pulp_sanity_nothing": ("Nothing to do: either halve the loss, or give the Resilient points to spend.",
        "没有可执行的操作：请选择减半，或填写要使用的“坚韧”点数。"),
    "pulp_number_invalid": ("{field} must be a whole number of at least 1.", "{field} 须为不小于 1 的整数。"),
    "pulp_talent_no_cost": ("{key} has no fixed Luck cost.", "{key} 没有固定的幸运花费。"),
    "pulp_request_reused": ("That request was already used for a different action.", "该请求已用于其他操作。"),
    "pulp_recover_keeper": ("In a campaign the Keeper rolls Luck recovery for everyone.",
                            "在团中由守秘人为所有人进行幸运恢复检定。"),
    "ev_pulp_scratch": ("It's Only a Scratch: Luck {old} → {new}", "只是擦伤：幸运 {old} → {new}"),
    "ev_pulp_avoid_death": ("Avoided Certain Death: Luck {old} → {new}", "避免必死：幸运 {old} → {new}"),
    "ev_pulp_ignore_fumble": ("ignored a fumble: Luck {old} → {new}", "抵消大失败：幸运 {old} → {new}"),
    "ev_pulp_halve_sanity": ("reduced a Sanity loss: Luck {old} → {new}", "减少理智损失：幸运 {old} → {new}"),
    "ev_pulp_stay_conscious": ("stayed conscious: Luck {old} → {new}", "保持清醒：幸运 {old} → {new}"),
    "ev_pulp_talent_spend": ("used a talent: Luck {old} → {new}", "使用天赋：幸运 {old} → {new}"),
    "ev_pulp_recover_luck": ("Luck recovery: Luck {old} → {new}", "幸运恢复：幸运 {old} → {new}"),
    "ev_pulp_hp": ("Pulp healing: HP {old} → {new}", "低俗治疗：HP {old} → {new}"),
    # --- Pulp creation UI (lane C1; docs/PULP.md section 1) ---------------------------------
    "pc_rules_pulp": ("Pulp Cthulhu", "低俗克苏鲁"),
    "pc_rules_coc7e": ("Call of Cthulhu 7e", "克苏鲁的呼唤第七版"),
    "pc_created_rules": ("Rules: **{rules}**.", "规则：**{rules}**。"),
    "pc_created_pulp": ("✅ Created **{name}** as a draft Pulp hero. Pulp heroes are made in the book's order: "
                        "1) **Archetype**, the kind of hero you play (it picks your *core characteristic*, the one "
                        "rolled with better dice); 2) characteristics; 3) **Talents**, {knacks}; "
                        "4) occupation and skill points. Start here: choose an archetype from the list below. "
                        "Everything saves as you go, so you can stop and continue later.",
                        "✅ 已创建低俗英雄草稿 **{name}**。低俗英雄按规则书的顺序创建：1) **原型**，即你扮演的英雄类型"
                        "（它决定你的*核心属性*，该属性用更好的骰子掷出）；2) 属性；3) **天赋**，{knacks}；"
                        "4) 职业与技能点数。请从下方列表中选择原型开始。所有操作即时保存，可随时中断后继续。"),
    "pc_btn_rules": ("Rules: {rules}", "规则：{rules}"),
    "pc_btn_archetype": ("Archetype", "原型"),
    "pc_btn_talents": ("Talents", "天赋"),
    "pc_btn_options": ("Pulp options", "低俗选项"),
    "pc_btn_rules_short": ("Rules", "规则"),
    "pc_ruleset_to_pulp": ("Switch **{name}** from Call of Cthulhu 7e to **Pulp Cthulhu**? What changes:\n"
                           "• Hit points are doubled: (CON + SIZ) ÷ 5 instead of ÷ 10.\n"
                           "• Characteristics are rolled again on the Pulp dice; Luck is rolled {luck_new} instead of "
                           "{luck_old}.\n"
                           "• You choose an **archetype** (the kind of hero, with bonus skill points for its skills) "
                           "and **talents** (special knacks, normally two).\n"
                           "• Computer Use starts at 00; the psychic skills become available.",
                           "将 **{name}** 从克苏鲁的呼唤第七版切换为 **低俗克苏鲁**？变化如下：\n"
                           "• 生命值翻倍：(体质 + 体型) ÷ 5，而不是 ÷ 10。\n"
                           "• 属性需用低俗骰子重新掷出；幸运改用 {luck_new} 掷出，而不是 {luck_old}。\n"
                           "• 需选择一个**原型**（英雄类型，为其技能提供额外技能点）和**天赋**（特殊本领，通常两项）。\n"
                           "• 计算机使用的基础值为 00；超能力技能变为可用。"),
    "pc_ruleset_to_coc7e": ("Switch **{name}** back to standard **Call of Cthulhu 7e**? What changes:\n"
                            "• Hit points: (CON + SIZ) ÷ 10.\n"
                            "• Characteristics are rolled again on the standard dice; Luck is rolled {luck_new} "
                            "instead of {luck_old}.\n"
                            "• Archetypes, talents and the psychic skills are not used; Lore needs the Keeper's agreement.",
                            "将 **{name}** 切换回标准 **克苏鲁的呼唤第七版**？变化如下：\n"
                            "• 生命值：(体质 + 体型) ÷ 10。\n"
                            "• 属性需用标准骰子重新掷出；幸运改用 {luck_new} 掷出，而不是 {luck_old}。\n"
                            "• 不使用原型、天赋和超能力技能；学识需经守密人同意。"),
    "pc_btn_switch_pulp": ("Switch to Pulp Cthulhu", "切换为低俗克苏鲁"),
    "pc_btn_switch_coc7e": ("Switch to Call of Cthulhu 7e", "切换为第七版"),
    "pc_ruleset_done": ("Rules are now **{rules}**.", "规则已改为 **{rules}**。"),
    "pc_cancelled": ("Nothing changed.", "未作任何更改。"),
    "pc_hp_double": ("double hit points (Pulp): (CON {con} + SIZ {siz}) ÷ 5 = **{hp}**",
                     "双倍生命值（低俗）：(体质 {con} + 体型 {siz}) ÷ 5 = **{hp}**"),
    "pc_hp_low": ("low-pulp hit points (optional rule): (CON {con} + SIZ {siz}) ÷ 10 = **{hp}**",
                  "低强度生命值（可选规则）：(体质 {con} + 体型 {siz}) ÷ 10 = **{hp}**"),
    "pc_hp_unknown_double": ("double hit points (Pulp): (CON + SIZ) ÷ 5, once CON and SIZ are set",
                             "双倍生命值（低俗）：(体质 + 体型) ÷ 5，填写体质和体型后计算"),
    "pc_hp_unknown_low": ("low-pulp hit points (optional rule): (CON + SIZ) ÷ 10, once CON and SIZ are set",
                          "低强度生命值（可选规则）：(体质 + 体型) ÷ 10，填写体质和体型后计算"),
    "pc_options_body": ("**Hit points:** {hp}\n\nThe *low-pulp* option (book, optional rules) gives heroes ordinary "
                        "hit points, (CON + SIZ) ÷ 10, for a grittier game. Use it only if your Keeper runs low pulp.",
                        "**生命值：** {hp}\n\n*低强度*选项（规则书可选规则）让英雄使用普通生命值 (体质 + 体型) ÷ 10，"
                        "游戏更残酷。仅在守秘人采用低强度玩法时使用。"),
    "pc_options_switch_note": ("**Rules:** Pulp Cthulhu. While this hero is a draft you can switch back to standard "
                               "Call of Cthulhu 7e.",
                               "**规则：** 低俗克苏鲁。在草稿阶段可切换回标准第七版。"),
    "pc_options_campaign": ("This hero plays in this channel's campaign; hit points here are the Keeper's. "
                            "Change the hit point rule from a channel outside the campaign, with your Keeper's agreement.",
                            "该英雄正在本频道的团中游玩，此处生命值由守秘人管理。请在团外频道并经守秘人同意后更改生命值规则。"),
    "pc_btn_low_on": ("Use low-pulp hit points", "使用低强度生命值"),
    "pc_btn_low_off": ("Use double hit points", "使用双倍生命值"),
    "pc_low_done": ("Hit point rule changed: HP max {old} → {new}.", "生命值规则已更改：生命上限 {old} → {new}。"),
    "pc_step_archetype": ("Pulp · Archetype", "低俗 · 原型"),
    "pc_step_talents": ("Pulp · Talents", "低俗 · 天赋"),
    "pc_nav_archetype": ("Archetype", "原型"),
    "pc_nav_talents": ("Talents", "天赋"),
    "pc_nav_ph": ("Go to another step…", "前往其他步骤…"),
    "pc_chars_next": ("Next: fill in the characteristics on the sheet. **Roll** rolls your core "
                      "characteristic with the Pulp dice. Then come back with **Occupation & skills**.",
                      "下一步：在角色卡上填写属性。**掷属性** 会用低俗骰子掷出你的核心属性。然后点 **职业与技能** 继续。"),
    "pc_arch_intro": ("An **archetype** is the kind of hero you play. It decides your **core characteristic**, which "
                      "is rolled {formula} instead of the usual dice, and gives bonus skill points for its own "
                      "skills. Pick one from the list to see what it offers; nothing is saved until you confirm.",
                      "**原型**是你扮演的英雄类型。它决定你的**核心属性**（用 {formula} 掷出，而不是普通骰子），"
                      "并为其自身技能提供额外技能点。从列表中选择一个查看详情；确认前不会保存。"),
    "pc_arch_current": ("Current archetype: **{name}**, core characteristic **{core}**.",
                        "当前原型：**{name}**，核心属性 **{core}**。"),
    "pc_arch_none": ("No archetype chosen yet.", "尚未选择原型。"),
    "pc_arch_ph": ("Choose an archetype…", "选择原型…"),
    "pc_arch_option_desc": ("Core characteristic: {core}", "核心属性：{core}"),
    "pc_or": (" or ", " 或 "),
    "pc_f_core": ("Core characteristic", "核心属性"),
    "pc_core_one": ("**{core}**, rolled {formula} instead of the usual dice.", "**{core}**，用 {formula} 掷出，而不是普通骰子。"),
    "pc_core_two": ("Choose one: **{options}**. It is rolled {formula} instead of the usual dice.",
                    "二选一：**{options}**。该属性用 {formula} 掷出，而不是普通骰子。"),
    "pc_f_arch_skills": ("Archetype skills ({points} bonus points)", "原型技能（{points} 点额外技能点）"),
    "pc_f_talent_rule": ("Talents", "天赋"),
    "pc_talent_rule": ("Choose {n} talents.", "选择 {n} 项天赋。"),
    "pc_talent_required": ("Must include: {list}.", "必须包含：{list}。"),
    "pc_talent_recommended": ("Recommended: {list}.", "推荐：{list}。"),
    "pc_f_suggested": ("Suggested occupations", "建议职业"),
    "pc_f_special": ("Special note", "特别说明"),
    "pc_arch_confirm_hint": ("Take this archetype with the button below{core_hint}.", "点击下方按钮选择此原型{core_hint}。"),
    "pc_arch_core_hint": (", choosing the core characteristic", "，并选择核心属性"),
    "pc_btn_take_arch": ("Take {name} (core {core})", "选择{name}（核心 {core}）"),
    "pc_btn_core": ("{name} with core {core}", "{name}，核心 {core}"),
    "pc_arch_saved": ("Archetype set: **{name}**, core characteristic **{core}**.",
                      "已设置原型：**{name}**，核心属性 **{core}**。"),
    "pc_arch_dropped": ("Archetype points removed from skills this archetype does not list: {list}.",
                        "已移除该原型不包含的技能上的原型点数：{list}。"),
    "pc_arch_reroll_prompt": ("Your characteristics were filled in before this choice, so **{core}** ({value}) was not "
                              "rolled as the core characteristic. Under Pulp rules it is rolled {formula}. You can "
                              "re-roll just {core}, or keep the value you have.",
                              "你的属性是在此选择之前填写的，因此 **{core}**（{value}）并未作为核心属性掷出。按低俗规则，"
                              "核心属性用 {formula} 掷出。你可以只重掷 {core}，或保留当前数值。"),
    "pc_btn_reroll_core": ("Re-roll {core} only", "只重掷 {core}"),
    "pc_btn_keep_core": ("Keep {core} {value}", "保留 {core} {value}"),
    "pc_rerolled_core": ("🎲 {core} re-rolled with {formula}: {old} → **{new}**.",
                         "🎲 已用 {formula} 重掷 {core}：{old} → **{new}**。"),
    "pc_next_choose_arch": ("**Next:** choose an archetype from the list.", "**下一步：** 从列表中选择原型。"),
    "pc_next_chars": ("**Next:** roll the characteristics (button below; your core characteristic gets the Pulp "
                      "dice) or enter them on the sheet.",
                      "**下一步：** 掷属性（下方按钮；核心属性使用低俗骰子），或在角色卡上手动填写。"),
    "pc_next_talents": ("**Next:** choose talents.", "**下一步：** 选择天赋。"),
    "pc_btn_roll_now": ("Roll characteristics", "掷属性"),
    "pc_btn_next_talents": ("Next: talents", "下一步：天赋"),
    "pc_btn_next_occupation": ("Next: occupation", "下一步：职业"),
    "pc_rolled": ("🎲 Rolled with the Pulp dice: {list}.", "🎲 已用低俗骰子掷出：{list}。"),
    "pc_core_tag": ("core", "核心"),
    "pc_roll_no_arch": ("Pulp heroes roll their **core characteristic** with better dice ({formula}), and the "
                        "**archetype** decides which characteristic that is. This hero has no archetype yet. Choose one "
                        "first with **Archetype**, or click **Roll anyway** to roll every characteristic with the "
                        "usual dice now.",
                        "低俗英雄的**核心属性**用更好的骰子（{formula}）掷出，而**原型**决定哪项属性是核心属性。该英雄尚未"
                        "选择原型。请先点 **原型** 选择，或点 **仍然掷骰** 现在用普通骰子掷出所有属性。"),
    "pc_roll_overwrite": ("This replaces every characteristic and Luck the hero already has.",
                          "这会替换该英雄现有的所有属性和幸运。"),
    "pc_btn_roll_anyway": ("Roll anyway", "仍然掷骰"),
    "pc_char_label": ("{key} (Pulp roll: {formula})", "{key}（低俗掷骰：{formula}）"),
    "pc_char_core_label": ("{key} core (roll: {formula})", "{key} 核心（掷骰：{formula}）"),
    "pc_quickfire_core": ("0-99 · quick-fire value: {value}", "0-99 · 快速创建数值：{value}"),
    "pc_quickfire_other": ("0-99 · quick-fire values: {values}", "0-99 · 快速创建数值：{values}"),
    "pc_tal_intro": ("**Talents** are special knacks a pulp hero has. Choose **{n}**: pick from the four lists below "
                     "(Physical, Mental, Combat, Miscellaneous), or roll randomly (1D4 for the list, 1D10 for the "
                     "talent).",
                     "**天赋**是低俗英雄拥有的特殊本领。选择 **{n}** 项：从下方四个列表（身体、心智、战斗、杂项）中选择，"
                     "或随机掷骰（1D4 决定列表，1D10 决定天赋）。"),
    "pc_tal_count": ("Chosen: **{have} of {n}**.", "已选择：**{have}/{n}**。"),
    "pc_tal_none": ("No talents chosen yet.", "尚未选择天赋。"),
    "pc_tal_line": ("**{name}**: {summary}", "**{name}**：{summary}"),
    "pc_tal_problems": ("**Still to do:**", "**尚需处理：**"),
    "pc_table_physical": ("Physical", "身体"),
    "pc_table_mental": ("Mental", "心智"),
    "pc_table_combat": ("Combat", "战斗"),
    "pc_table_miscellaneous": ("Miscellaneous", "杂项"),
    "pc_tal_ph": ("{table} talents…", "{table}天赋…"),
    "pc_random_roll": ("D4 {table_roll} ({table}), D10 {entry_roll} → **{name}**",
                       "D4 {table_roll}（{table}），D10 {entry_roll} → **{name}**"),
    "pc_random_done": ("🎲 Rolled: {rolls}.", "🎲 掷骰结果：{rolls}。"),
    "pc_tal_saved": ("Talents saved: {list}.", "已保存天赋：{list}。"),
    "pc_tal_cleared": ("Talents saved: none chosen.", "已保存天赋：未选择任何天赋。"),
    "pc_group_combat": ("Fighting (any)", "任意格斗"),
    "pc_group_shooting": ("Firearms (any)", "任意射击"),
    "pc_group_craft": ("Art/Craft (any)", "任意技艺"),
    "pc_group_science": ("Science (any)", "任意科学"),
    "pc_group_psychic": ("Psychic skills (any)", "任意超能力技能"),
    "pc_budget_arch": ("Archetype", "原型"),
    "pc_budget_arch_expl": ("archetype: {points} bonus points for {name}'s skills only; unspent points are lost",
                            "原型：{points} 点额外技能点，只能用于{name}的技能；未分配的点数将作废"),
    "pc_budget_arch_none": ("archetype: choose an archetype first", "原型：请先选择原型"),
    "pc_btn_arch_points": ("Archetype points", "原型点数"),
    "pc_ap_intro": ("**Archetype points** go only to the skills of **{name}** listed here. Points left over when "
                    "you finish are lost.",
                    "**原型点数**只能分配给此处列出的 **{name}** 技能。完成时剩余的点数将作废。"),
    "pc_ap_row": ("**{skill}** {base} + occupation {occ} + interest {int} + archetype **{arch}** = **{total}**",
                  "**{skill}** {base} + 职业 {occ} + 兴趣 {int} + 原型 **{arch}** = **{total}**"),
    "pc_ap_page_field": ("Archetype skills, page {p}/{pages}", "原型技能，第 {p}/{pages} 页"),
    "pc_btn_ap_edit": ("Spend on this page", "分配本页点数"),
    "pc_ap_modal": ("Set archetype points ({left} left)", "设定原型点数（剩余 {left}）"),
    "pc_ap_modal_add": ("Add archetype points ({left} left)", "增减原型点数（剩余 {left}）"),
    "pc_ap_ph": ("Archetype points on this skill (blank = 0)", "该技能的原型点数（留空 = 0）"),
    "pc_ap_change": ("{skill}: archetype {old} → {new} (skill now {total})", "{skill}：原型 {old} → {new}（技能现为 {total}）"),
    "pc_ap_left": ("Archetype points left: {left}.", "剩余原型点数：{left}。"),
    "pc_review_hero": ("Pulp hero", "低俗英雄"),
    "pc_review_hero_value": ("Archetype: {arch}\nTalents: {talents}", "原型：{arch}\n天赋：{talents}"),
    "pc_sheet_hero": ("🦸 **Pulp hero** · archetype **{arch}** (core characteristic {core})",
                      "🦸 **低俗英雄** · 原型 **{arch}**（核心属性 {core}）"),
    "pc_sheet_hero_no_arch": ("🦸 **Pulp hero** · no archetype yet", "🦸 **低俗英雄** · 尚未选择原型"),
    "pc_sheet_hp_rule": ("HP rule: {rule}", "生命值规则：{rule}"),
    "pc_sheet_talents": ("Talents ({n})", "天赋（{n}）"),
    "pc_sheet_talents_none": ("None yet.", "暂无。"),
    "pc_sheet_insane": ("🌀 **{name}**{marks} (insane talent): {summary}", "🌀 **{name}**{marks}（疯狂天赋）：{summary}"),
    "pc_sheet_footer": ("Hero #{id} · Pulp Cthulhu", "英雄 #{id} · 低俗克苏鲁"),
    "pc_tag_pulp": ("Pulp", "低俗"),
    # --- end of lane C1 block ----------------------------------------------------------------
    # --- BEGIN lane C2: Pulp at the table (pp_ keys; docs/PULP.md) ---------------------------
    "pp_luck_no_check": ("Pulp rule: spending any Luck on this roll forfeits its improvement (experience) check, even if the dice alone succeeded.",
        "低俗规则：在本次检定上花费任何幸运，都会失去本次的成长（经验）检定，即使骰子本身已成功。"),
    "pp_luck_cap": ("Luck limit per roll here: at most {cap} Luck on one roll.",
        "此处每次检定的幸运上限：单次最多 {cap} 点。"),
    "pp_improvement_no_luck": ("not earned — Luck was spent on this roll (Pulp rule)",
        "未获得——本次检定花费了幸运（低俗规则）"),
    "pp_needs_pulp_hero": ("**{name}** is a standard Call of Cthulhu 7e investigator and this is a Pulp Cthulhu rule, so nothing was done.",
        "**{name}** 是标准克苏鲁的呼唤第七版调查员，而这是低俗克苏鲁的规则，因此未作任何操作。"),
    "pp_needs_pulp_campaign": ("**{campaign}** plays by standard Call of Cthulhu 7e rules and this is a Pulp Cthulhu rule, so nothing was done. The Keeper can switch the ruleset with `/keeper rules`.",
        "**{campaign}** 使用标准克苏鲁的呼唤第七版规则，而这是低俗克苏鲁的规则，因此未作任何操作。守秘人可用 `/keeper rules` 切换规则集。"),
    "pp_confirm_footer": ("Press **Confirm** to spend the Luck, or **Cancel** to keep it. The result is posted in this channel.",
        "按 **确认** 花费幸运，或按 **取消** 保留。结果会发布在本频道。"),
    "pp_scope_campaign": ("This changes your investigator in **{campaign}**; the Keeper sees it in the history.",
        "此操作会在 **{campaign}** 中更改你的调查员；守秘人可在记录中看到。"),
    "pp_scope_personal": ("This changes your investigator's sheet.",
        "此操作会更改你的调查员的角色卡。"),
    "pp_campaign_tag": ("(in **{campaign}**)",
        "（在 **{campaign}** 中）"),
    "pp_posted": ("✅ Done — the result is posted in the channel.",
        "✅ 已完成——结果已发布在频道中。"),
    "pp_replayed": ("This was already done; nothing changed a second time.",
        "此操作已完成，未再次更改。"),
    "pp_confirm_scratch": ("**It's Only a Scratch** (pay Luck to shrug off part of a wound) for **{name}**: {cost} Luck buys 1D6 hit points at once, never above the maximum.\nLuck {luck} − {cost} = {after}\nHP {hp} + 1D6 (at most {max})",
        "**只是擦伤**（花费幸运抵消部分伤势），角色 **{name}**：{cost} 点幸运立即恢复 1D6 生命值，不超过上限。\n幸运 {luck} − {cost} = {after}\nHP {hp} + 1D6（最多 {max}）"),
    "pp_done_scratch": ("🩹 **{name}** used **It's Only a Scratch**: Luck {before} − {cost} = {after}; 1D6 rolled {die}, HP {hp_before} + {heal} = {hp_after} (maximum {max}).",
        "🩹 **{name}** 使用了 **只是擦伤**：幸运 {before} − {cost} = {after}；1D6 掷出 {die}，HP {hp_before} + {heal} = {hp_after}（上限 {max}）。"),
    "pp_confirm_avoid_death": ("**Avoiding Certain Death** (spend all Luck to survive what would have killed the hero) for **{name}**: this spends **every** Luck point, and the hero regains 1D6+1 hit points.\nLuck {luck} − {luck} = 0\nHP {hp} + 1D6+1 (at most {max})\nIt needs at least {min} Luck.",
        "**避免必死**（花光全部幸运，从本应致命的局面中生还），角色 **{name}**：这会花费 **全部** 幸运，英雄恢复 1D6+1 生命值。\n幸运 {luck} − {luck} = 0\nHP {hp} + 1D6+1（最多 {max}）\n至少需要 {min} 点幸运。"),
    "pp_done_avoid_death": ("💀 **{name}** **Avoided Certain Death**: Luck {before} − {cost} = {after}; 1D6+1 rolled {die} + {bonus}, HP {hp_before} + {heal} = {hp_after} (maximum {max}).",
        "💀 **{name}** **避免了必死**：幸运 {before} − {cost} = {after}；1D6+1 掷出 {die} + {bonus}，HP {hp_before} + {heal} = {hp_after}（上限 {max}）。"),
    "pp_confirm_ignore_fumble": ("**Ignore a fumble** (a melee fumble or a firearm malfunction) for **{name}**: {cost} Luck stops the fumble's extra trouble. The roll itself is not changed and still fails.\nLuck {luck} − {cost} = {after}",
        "**抵消大失败**（近战大失败或枪械故障），角色 **{name}**：{cost} 点幸运可免去大失败带来的额外麻烦。检定本身不变，仍然失败。\n幸运 {luck} − {cost} = {after}"),
    "pp_done_ignore_fumble": ("🛡️ **{name}** paid {cost} Luck to ignore a fumble: Luck {before} − {cost} = {after}. The roll still fails, but nothing worse happens.",
        "🛡️ **{name}** 花费 {cost} 点幸运抵消大失败：幸运 {before} − {cost} = {after}。检定仍然失败，但不会更糟。"),
    "pp_confirm_halve": ("**Halve a Sanity loss** (after a failed Sanity roll) for **{name}**: a loss of {loss} costs {cost} Luck (twice the loss) and becomes {half} (half, rounded down).",
        "**理智损失减半**（理智检定失败后），角色 **{name}**：损失 {loss} 点需花费 {cost} 点幸运（损失的两倍），损失变为 {half}（减半，向下取整）。"),
    "pp_confirm_halve_off": ("{tag} · Halving a Sanity loss is off in this campaign, so for **{name}** only the **Resilient** talent applies to the loss of {loss}: the bot takes its Luck and works out the smaller loss.",
        "{tag} · 本团已关闭理智损失减半，因此对 **{name}** 的 {loss} 点损失只能使用 **坚韧** 天赋：由机器人扣除幸运并算出减少后的损失。"),
    "pp_confirm_resilient_only": ("{tag} · **Resilient talent alone** (no halving) for **{name}**: the Sanity loss of {loss} is not halved.",
        "{tag} · **仅使用“坚韧”天赋**（不减半），角色 **{name}**：{loss} 点理智损失不减半。"),
    "pp_confirm_resilient": ("{tag} · **Resilient** talent: {points} more Luck removes {points} more points: {before} − {points} = {after}.",
        "{tag} · **坚韧** 天赋：再花 {points} 点幸运，再减少 {points} 点：{before} − {points} = {after}。"),
    "pp_confirm_sanity_total": ("Luck {luck} − {cost} = {after}\nSanity loss {loss} → {final}. {who}",
        "幸运 {luck} − {cost} = {after}\n理智损失 {loss} → {final}。{who}"),
    "pp_san_bot": ("{tag} · The bot subtracts the remaining loss from SAN: {old} → {new}.",
        "{tag} · 机器人从理智值中扣除剩余损失：{old} → {new}。"),
    "pp_done_sanity": ("🧠 **{name}** reduced a Sanity loss: {loss} → **{final}** SAN. Luck {before} − {cost} = {after}.",
        "🧠 **{name}** 减少了理智损失：{loss} → **{final}** 点。幸运 {before} − {cost} = {after}。"),
    "pp_done_sanity_halved": ("Halved with Luck: {loss} → {half} for {cost} Luck.",
        "用幸运减半：{loss} → {half}，花费 {cost} 点幸运。"),
    "pp_done_sanity_resilient": ("{tag} · **Resilient**: {points} more points removed for {points} Luck.",
        "{tag} · **坚韧**：再减少 {points} 点，花费 {points} 点幸运。"),
    "pp_confirm_conscious": ("**Stay conscious** (pay Luck to stay awake for one more round) for **{name}**, round {round}: it costs {cost} Luck (1 for the first round, doubling every round after: {seq}).\nLuck {luck} − {cost} = {after}",
        "**保持清醒**（花费幸运多清醒一轮），角色 **{name}**，第 {round} 轮：花费 {cost} 点幸运（第一轮 1 点，之后每轮翻倍：{seq}）。\n幸运 {luck} − {cost} = {after}"),
    "pp_done_conscious": ("💪 **{name}** stays conscious for round {round}: Luck {before} − {cost} = {after}.",
        "💪 **{name}** 在第 {round} 轮保持清醒：幸运 {before} − {cost} = {after}。"),
    "pp_confirm_talent": ("{tag} · **{talent}** for **{name}**: the bot takes the Luck: {luck} − {cost} = {after}.",
        "{tag} · **{talent}**，角色 **{name}**：由机器人扣除幸运：{luck} − {cost} = {after}。"),
    "pp_done_talent": ("{tag} · **{talent}**: ✨ **{name}** paid its Luck: {before} − {cost} = {after}.",
        "{tag} · **{talent}**：✨ **{name}** 支付了幸运：{before} − {cost} = {after}。"),
    "pp_recover_campaign": ("In a campaign the Keeper rolls Luck recovery (the Luck a hero gets back at the start of a session) for the whole table with `/keeper luck_recovery`, so nothing was rolled here.",
        "在团中，幸运恢复（每次游戏开始时英雄恢复的幸运）由守秘人用 `/keeper luck_recovery` 为全桌统一掷骰，因此此处未掷骰。"),
    "pp_recover_line": ("🍀 Luck recovery for **{name}**: 1D100 rolled {roll} against Luck {luck} — {verdict}, so the gain is {formula}: {dice} + {flat}.",
        "🍀 **{name}** 的幸运恢复：1D100 掷出 {roll}，对比幸运 {luck}——{verdict}，因此恢复 {formula}：{dice} + {flat}。"),
    "pp_recover_higher": ("higher",
        "更高"),
    "pp_recover_not_higher": ("not higher",
        "不高于"),
    "pp_recover_lucky": ("{tag} · **Lucky**: +1D{sides} ({die}).",
        "{tag} · **幸运儿**：+1D{sides}（{die}）。"),
    "pp_recover_total": ("Luck {before} + {gain} = {after}.",
        "幸运 {before} + {gain} = {after}。"),
    "pp_recover_capped": ("Luck {before} + {gain} would be {sum}, but Luck never goes above {max}: Luck is now {after}.",
        "幸运 {before} + {gain} 本应为 {sum}，但幸运不会超过 {max}：现在为 {after}。"),
    "pp_recover_table_title": ("🍀 Luck recovery for **{campaign}** (start of session)",
        "🍀 **{campaign}** 的幸运恢复（游戏开始时）"),
    "pp_recover_row": ("**{name}**: 1D100 {roll} vs Luck {luck} → {formula} ({dice}) = +{gain}: Luck {before} → {after}",
        "**{name}**：1D100 {roll} 对比幸运 {luck} → {formula}（{dice}）= +{gain}：幸运 {before} → {after}"),
    "pp_recover_none": ("No active heroes to roll for.",
        "没有需要掷骰的英雄。"),
    "pp_recover_skipped": ("{n} hero(es) have no Luck value yet and were skipped.",
        "{n} 名英雄尚无幸运值，已跳过。"),
    "pp_kp_recover_confirm": ("Roll Luck recovery for every active hero in **{campaign}**? Each rolls 1D100: higher than current Luck gains 2D10+10, otherwise 1D10+5 (Luck never goes above 99). The results are posted as one table in this channel (each hero's change is kept in the campaign history).",
        "为 **{campaign}** 中所有在团英雄进行幸运恢复？每人掷 1D100：高于当前幸运则恢复 2D10+10，否则恢复 1D10+5（幸运不超过 99）。结果以一张表发布在本频道（每位英雄的变化都记录在团的历史中）。"),
    "pp_wound_head": ("🩸 **{name}** (HP {hp} of {max}) taking {damage} damage in one hit: HP {hp} − {damage} → {after}.",
        "🩸 **{name}**（HP {hp}/{max}）单次受到 {damage} 点伤害：HP {hp} − {damage} → {after}。"),
    "pp_wound_dead": ("**Dead.** One hit of at least the hero's full maximum ({max}) kills outright. Only Avoiding Certain Death (all Luck, at least 30) can change that, where it is allowed.",
        "**死亡。** 单次伤害不低于英雄生命值上限（{max}）即当场死亡。只有在允许时，“避免必死”（花光幸运，至少 30 点）才能改变结果。"),
    "pp_wound_dying": ("**Dying.** One hit of at least half the maximum ({max} ÷ 2) that takes the hero to 0. At the end of each round the hero makes a CON roll or dies; First Aid stabilises them.",
        "**濒死。** 单次伤害不低于上限的一半（{max} ÷ 2）且使英雄降到 0。每轮结束时英雄须进行体质检定，失败即死亡；急救可使其稳定。"),
    "pp_wound_unconscious": ("**Unconscious.** The hero is at 0 hit points, but from a hit smaller than half the maximum ({max} ÷ 2), so they are not dying.",
        "**昏迷。** 英雄降到 0 生命值，但单次伤害低于上限的一半（{max} ÷ 2），因此不会濒死。"),
    "pp_wound_con_roll": ("**CON roll to stay conscious.** One hit of at least half the maximum ({max} ÷ 2) while still above 0. On a failure the hero passes out; Luck can keep them awake (`/pulp conscious`).",
        "**体质检定以保持清醒。** 单次伤害不低于上限的一半（{max} ÷ 2），但仍高于 0。失败则昏迷；可花费幸运保持清醒（`/pulp conscious`）。"),
    "pp_wound_hurt": ("**Just hurt.** Below half the maximum ({max} ÷ 2) and still above 0: no other effect.",
        "**仅受伤。** 低于上限的一半（{max} ÷ 2）且仍高于 0：没有其他效果。"),
    "pp_wound_rule": ("Pulp heroes have no major wounds; these thresholds replace that rule.",
        "低俗英雄没有重伤规则，以上判定取而代之。"),
    "pp_wound_note_lookup": ("This only explains the damage: nothing was changed.",
        "此处仅解释伤害：未作任何更改。"),
    "pp_wound_note_applied": ("Saved: the hit points were lowered.",
        "已保存：生命值已扣除。"),
    "pp_heal_first_aid": ("🩹 **First Aid** for **{name}**: {how}.",
        "🩹 **{name}** 的 **急救**：{how}。"),
    "pp_heal_medicine": ("🩹 **Medicine** for **{name}**: {how}.",
        "🩹 **{name}** 的 **医学** 治疗：{how}。"),
    "pp_heal_dice": ("1D4 rolled {die} = {amount} hit points",
        "1D4 掷出 {die} = {amount} 点生命值"),
    "pp_heal_extreme": ("an Extreme success heals the full {amount} hit points",
        "极难成功直接恢复 {amount} 点生命值"),
    "pp_heal_natural": ("🩹 **Natural healing** (one day of rest) for **{name}**: {base} a day{parts} = {amount} hit points.",
        "🩹 **{name}** 的 **自然恢复**（休息一天）：每天 {base} 点{parts} = {amount} 点生命值。"),
    "pp_heal_quick": ("{tag} · **Quick Healer**: {per_day} a day instead of {normal}, counted above.",
        "{tag} · **快速愈合**：每天 {per_day} 点而非 {normal} 点，已计入上式。"),
    "pp_heal_med": (" + 1 for a successful Medicine roll today",
        " + 1（今日医学检定成功）"),
    "pp_heal_hp": ("HP {hp} + {amount} = {new} (maximum {max}).",
        "HP {hp} + {amount} = {new}（上限 {max}）。"),
    "pp_heal_hp_capped": ("HP {hp} + {amount} would be {sum}, but HP never goes above the maximum: HP {new} of {max}.",
        "HP {hp} + {amount} 本应为 {sum}，但生命值不超过上限：HP {new}/{max}。"),
    "pp_heal_applied": ("Saved on your sheet.",
        "已保存到你的角色卡。"),
    "pp_heal_applied_campaign": ("Saved: added to the hero's HP, in the campaign history.",
        "已保存：已加到英雄的生命值上，并记入团的历史。"),
    "pp_heal_at_max": ("The hero is already at the maximum: nothing changed.",
        "英雄已处于生命值上限：未作任何更改。"),
    "pp_table_line": ("🎲 **{table}** ({die}): rolled {roll} → **{entry}**\n{summary}",
        "🎲 **{table}**（{die}）：掷出 {roll} → **{entry}**\n{summary}"),
    "pp_table_insane_hint": ("To keep it on the sheet, add it with `/pulp talent_add kind:insane`.",
        "如要记入角色卡，请用 `/pulp talent_add kind:insane` 添加。"),
    "pp_table_random_title": ("🎲 **Random pulp talents** (1D4 picks the table, then 1D10 the talent; a repeat is rolled again):",
        "🎲 **随机低俗天赋**（先掷 1D4 选表，再掷 1D10 选天赋；重复则重掷）："),
    "pp_table_random_line": ("1D4 {t} ({table}), 1D10 {e} → **{talent}**",
        "1D4 {t}（{table}），1D10 {e} → **{talent}**"),
    "pp_talents_title": ("**{name}** — talents (a Pulp hero's special abilities)",
        "**{name}** —— 天赋（低俗英雄的特殊能力）"),
    "pp_talents_none": ("No talents yet. Add one with `/pulp talent_add`.",
        "暂无天赋。可用 `/pulp talent_add` 添加。"),
    "pp_talent_kind_pulp": ("pulp talent",
        "低俗天赋"),
    "pp_talent_kind_insane": ("insane talent",
        "疯狂天赋"),
    "pp_talent_added": ("Added **{talent}** ({kind}) to **{name}**.",
        "已为 **{name}** 添加 **{talent}**（{kind}）。"),
    "pp_talent_removed": ("Removed **{talent}** ({kind}) from **{name}**.",
        "已从 **{name}** 移除 **{talent}**（{kind}）。"),
    "pp_talent_skill_change": ("{skill}: {before} → {after}",
        "{skill}：{before} → {after}"),
    "pp_ruleset_coc7e": ("standard Call of Cthulhu 7e",
        "标准克苏鲁的呼唤第七版"),
    "pp_ruleset_pulp": ("Pulp Cthulhu",
        "低俗克苏鲁"),
    "pp_camp_ruleset": ("Ruleset: {ruleset}",
        "规则集：{ruleset}"),
    "pp_rules_pulp": ("Pulp Cthulhu · Luck limit per roll {cap} · talents per hero {talents} · Avoiding Certain Death {avoid} · halving Sanity loss {halve} · ignoring a fumble {fumble}",
        "低俗克苏鲁 · 每次检定幸运上限 {cap} · 每名英雄天赋数 {talents} · 避免必死 {avoid} · 理智损失减半 {halve} · 抵消大失败 {fumble}"),
    "pp_rules_no_cap": ("none",
        "无"),
    "pp_rules_luck_cost": ("{n} Luck",
        "{n} 点幸运"),
    "pp_rules_not_allowed": ("not allowed",
        "不允许"),
    "pp_kp_detail_pulp": ("Pulp hero",
        "低俗英雄"),
    "pp_kp_archetype": ("Archetype: {archetype} (core characteristic {core})",
        "原型：{archetype}（核心属性 {core}）"),
    "pp_kp_no_archetype": ("Archetype: not chosen",
        "原型：未选择"),
    "pp_kp_talents": ("Talents: {talents}",
        "天赋：{talents}"),
    "pp_ref_title": ("📖 Pulp reference: {topic}",
        "📖 低俗规则速查：{topic}"),
    "pp_reftopic_luck": ("Luck spends and limits",
        "幸运的花费与限制"),
    "pp_reftopic_healing": ("Healing",
        "治疗"),
    "pp_reftopic_dying": ("Wounds, dying and Blaze of Glory",
        "伤势、濒死与荣耀之焰"),
    "pp_reftopic_combat": ("Combat tweaks",
        "战斗调整"),
    "pp_reftopic_psychic": ("Psychic powers",
        "超能力"),
    "pp_reftopic_casting": ("Reading and casting spells",
        "阅读与施法"),
    "pp_reftopic_dual_wielding": ("Dual wielding",
        "双持武器"),
    "pp_reftopic_mooks": ("Mooks",
        "杂兵"),
    "pp_reftopic_cash": ("Cash and assets",
        "现金与资产"),
    "pp_reftopic_sanity": ("Insanity and augmented skills",
        "疯狂与增强技能"),
    "pp_ref_luck": ("• After a skill or characteristic roll you may lower the result by spending Luck, 1 point per point (`/check` offers it). Not on Luck, damage, pushed or Sanity rolls, nor on improvement checks.\n• Any Luck spent on a roll means no improvement check from it.\n• Only a natural 01 is a critical; a roll lowered to 01 counts as an Extreme success. A natural 100 on a non-combat skill cannot be bought off.\n• Other spends (`/pulp`): It's Only a Scratch 20 Luck for 1D6 HP; Avoiding Certain Death all Luck (at least 30) for 1D6+1 HP; ignore a fumble or malfunction 10 Luck; halve a Sanity loss for twice the loss; stay conscious 1 Luck, doubling each round.\n• Luck comes back at the start of each session: 1D100 higher than current Luck gains 2D10+10, otherwise 1D10+5; never above 99.\n• Optional campaign limits: at most 10 or 25 Luck per roll; fumble avoidance off or 25 Luck; Sanity halving off; Avoiding Certain Death off.",
        "• 技能或属性检定后，可花费幸运降低结果，每点幸运降低 1 点（`/check` 会提供）。不能用于幸运、伤害、孤注一掷或理智检定，也不能用于成长检定。\n• 只要在检定上花费了幸运，该检定就不会带来成长检定。\n• 只有自然掷出的 01 才是大成功；用幸运降到 01 算作极难成功。非战斗技能自然掷出的 100 不能用幸运抵消。\n• 其他花费（`/pulp`）：只是擦伤 20 点幸运恢复 1D6 HP；避免必死 花光幸运（至少 30）恢复 1D6+1 HP；抵消大失败或故障 10 点幸运；理智损失减半 花费损失的两倍；保持清醒 1 点幸运，每轮翻倍。\n• 每次游戏开始时恢复幸运：1D100 高于当前幸运恢复 2D10+10，否则 1D10+5；不超过 99。\n• 团可选限制：每次检定最多 10 或 25 点幸运；抵消大失败关闭或需 25 点；理智减半关闭；避免必死关闭。"),
    "pp_ref_healing": ("• Natural healing: 2 hit points a day (3 with Quick Healer); a successful daily Medicine roll adds 1.\n• First Aid and Medicine each restore 1D4 hit points; an Extreme success on Medicine gives the full 4 (for ordinary First Aid this is a Keeper's option).\n• Hit points never go above the maximum. Roll it with `/pulp heal`.",
        "• 自然恢复：每天 2 点生命值（快速愈合为 3 点）；当天医学检定成功再加 1 点。\n• 急救和医学各恢复 1D4 生命值；医学极难成功直接恢复 4 点（普通急救是否如此由守秘人决定）。\n• 生命值不超过上限。可用 `/pulp heal` 掷骰。"),
    "pp_ref_dying": ("• Pulp heroes have no major wounds. One hit of at least the full maximum kills. One hit of half the maximum or more that takes the hero to 0 means dying; any other drop to 0 is unconsciousness. Half or more in one hit while still above 0 calls for a CON roll to stay conscious. Look up any hit with `/pulp wound apply:False` (without it, the hit lowers your HP).\n• Dying: a CON roll at the end of every round or the hero dies; First Aid stabilises. Coming that close to death costs 0/1 SAN.\n• Blaze of Glory: a dying hero may take one last action with a bonus die, and then dies.",
        "• 低俗英雄没有重伤规则。单次伤害不低于上限即死亡。单次伤害不低于上限一半且降到 0 则濒死；其他情况降到 0 为昏迷。单次伤害不低于上限一半但仍高于 0，须进行体质检定以保持清醒。可用 `/pulp wound apply:False` 查询（不加此项会扣除生命值）。\n• 濒死：每轮结束时进行体质检定，失败即死亡；急救可使其稳定。濒临死亡会损失 0/1 理智。\n• 荣耀之焰：濒死英雄可带一个奖励骰进行最后一个行动，随后死亡。"),
    "pp_ref_combat": ("• Escaping melee: the hero's Dodge is opposed by the attacker's Fighting.\n• Knockout: a maneuver that does 1 damage and can knock the target out.\n• Shooting through cover, firing at prone targets and suppressing fire have their own modifiers; the Keeper has the details (book pp. 63-65).\n• Mooks drop out of a fight at half their hit points (see the Mooks topic).",
        "• 脱离近战：英雄的闪避对抗攻击者的格斗。\n• 击晕：造成 1 点伤害并可能击晕目标的战技。\n• 隔着掩体射击、射击卧倒目标和压制射击各有修正，详情请询问守秘人（规则书第 63-65 页）。\n• 杂兵在生命值降到一半时退出战斗（见“杂兵”）。"),
    "pp_ref_psychic": ("• Psychic skills need the Psychic Power talent and start at 00. Each use costs magic points: Clairvoyance 1D6+1 (5 more to push), Divination 1D6, Medium 1D10, Psychometry 1D6+4, Telekinesis 1 per object or per point of armour. Roll them with `/check`; the result's **Pay the cost** button takes the magic points (Telekinesis asks for the amount).\n• Psychic attack: POW against POW; the loser loses 1D10 magic points. Possession is also possible; ask the Keeper.",
        "• 超能力技能需要“超能力”天赋，初始值 00。每次使用消耗魔法值：千里眼 1D6+1（孤注一掷再加 5），占卜 1D6，灵媒 1D10，触物感知 1D6+4，念动力 每个物体或每点护甲 1 点。用 `/check` 掷骰；结果上的**支付消耗**按钮会扣除魔法值（念动力需输入数值）。\n• 超能力攻击：意志对抗意志，失败者损失 1D10 魔法值。也可能发生附身，请询问守秘人。"),
    "pp_ref_casting": ("• Reading is faster in Pulp: learning a spell takes 1D6 hours from a book or 1D4 from a teacher.\n• The casting roll is a Hard POW roll, needed only until the hero has cast that spell once.\n• A pushed casting that fails multiplies the cost by 1D6. Roll the result with `/pulp table table:failed casting`.",
        "• 低俗规则下阅读更快：从书中学会一个法术需 1D6 小时，从老师处学需 1D4 小时。\n• 施法检定为困难意志检定，只在英雄第一次成功施放该法术之前需要。\n• 孤注一掷施法失败时，消耗乘以 1D6。可用 `/pulp table table:failed casting` 掷出后果。"),
    "pp_ref_dual_wielding": ("• Optional rule: a weapon in each hand gives a penalty die on every attack.\n• It also widens the fumble range: 96-100 when the skill is 50 or more, 90-100 when it is below 50.",
        "• 可选规则：双手各持一把武器时，每次攻击都有一个惩罚骰。\n• 大失败范围也会扩大：技能 50 及以上为 96-100，低于 50 为 90-100。"),
    "pp_ref_mooks": ("• Mooks are the nameless henchmen of a pulp story. They are out of the fight once they reach half their hit points.\n• The Keeper uses average statistics for them; they are not run like heroes.",
        "• 杂兵是低俗故事中无名的爪牙。生命值降到一半时即退出战斗。\n• 守秘人使用平均数值，不像英雄那样详细处理。"),
    "pp_ref_cash": ("• Starting cash, spending money and assets come from Credit Rating. The bot uses the Keeper Rulebook's 1920s figures (p. 47) for every game; the Pulp book has a 1930s table (pp. 35 and 42).\n• Credit Rating also sets the hero's living standard. The sheet shows the amounts; cash and assets can be typed over as they change.",
        "• 初始现金、可支配金钱和资产取决于信用评级。机器人在所有游戏中使用守秘人规则书的 1920 年代数额（第 47 页）；Pulp 规则书另有 1930 年代的表格（第 35、42 页）。\n• 信用评级也决定英雄的生活水平。角色卡会显示这些数额；现金和资产可随游戏变化手动改写。"),
    "pp_ref_sanity": ("• A bout of madness can be played in real time or summarised: roll it with `/pulp table`.\n• A hero who goes insane may gain an insane talent (1D20 table) at the Keeper's discretion and keeps it afterwards; add it with `/pulp talent_add kind:insane`.\n• Augmented skills: one roll is compared with a fifth of the skill and with Cthulhu Mythos; a sane user loses 1 SAN each use.\n• At 0 SAN the hero is permanently insane.",
        "• 疯狂发作可以即时进行或以总结方式处理：用 `/pulp table` 掷骰。\n• 陷入疯狂的英雄可能由守秘人决定获得一项疯狂天赋（1D20 表），之后一直保留；用 `/pulp talent_add kind:insane` 添加。\n• 增强技能：一次掷骰同时对比技能的五分之一和克苏鲁神话；神智清醒的使用者每次使用损失 1 点理智。\n• 理智降到 0 时，英雄永久疯狂。"),
    # --- END lane C2 ------------------------------------------------------------------------
    # --- BEGIN lane FIX2 (closing fix round) --------------------------------------------------
    "core_pending": ("{stat} ({value}) was filled in before {stat} became the core characteristic, so it was not "
                     "rolled as the core. On the Archetype step, re-roll it on the core dice or keep it, or enter "
                     "a new value for it.",
                     "{stat}（{value}）是在它成为核心属性之前填写的，因此并未作为核心属性掷出。请在“原型”步骤中"
                     "用核心骰子重掷或保留它，或为它输入新数值。"),
    "warn_core_value": ("{stat} is {value}. The core dice, (1D6+13)×5, give only {values}, and quick-fire creation "
                        "uses {quick}. Check this value with your Keeper.",
                        "{stat} 为 {value}。核心骰子 (1D6+13)×5 只会得出 {values}，快速创建使用 {quick}。"
                        "请与守秘人确认该数值。"),
    "core_keep_empty": ("{stat} has no value to keep yet.", "{stat} 还没有可保留的数值。"),
    "pc_core_kept": ("Kept **{core}** {value} as the core characteristic.", "已保留核心属性 **{core}** {value}。"),
    "pulp_talent_draft": ("This hero is still being created: choose creation talents on the Talents step. "
                          "/pulp talent_add and /pulp talent_remove are for a finished hero.",
                          "该英雄仍在创建中：请在“天赋”步骤中选择创建天赋。/pulp talent_add 和 /pulp talent_remove "
                          "用于已完成的英雄。"),
    "ev_pulp_talent_add": ("talent added: {new}", "添加天赋：{new}"),
    "ev_pulp_talent_remove": ("talent removed: {old}", "移除天赋：{old}"),
    "pp_post_failed": ("⚠️ The change was made, but Discord did not let the bot post the result in the channel. "
                       "Here it is:",
                       "⚠️ 更改已完成，但 Discord 不允许机器人在频道中发布结果。结果如下："),
    "pp_table_random_fewer": ("Only {n} of the {wanted} talents could be rolled: the hero already holds the others.",
                              "只掷出了 {wanted} 项天赋中的 {n} 项：其余天赋该英雄已拥有。"),
    # --- END lane FIX2 --------------------------------------------------------------------------
    # --- BEGIN lane FIX3 (fix round 3) ----------------------------------------------------------
    "pulp_changed": ("This changed since the prompt (the hero, the campaign, its Luck or the cost), so nothing "
                     "was done. Run the command again.",
                     "自提示以来情况已有变化（英雄、团、幸运或花费），因此未作任何操作。请重新运行该命令。"),
    "pulp_hp_max_zero": ("**{name}** has a hit point maximum of 0 (CON and SIZ are too low), so no wound or healing "
                         "can be worked out. Check CON and SIZ with `/character edit`.",
                         "**{name}** 的生命值上限为 0（体质和体型过低），因此无法计算伤势或治疗。"
                         "请用 `/character edit` 检查体质和体型。"),
    "core_keep_changed": ("The core characteristic is now {now}, not {stat}, so this button is out of date and "
                          "nothing was kept. Open the Archetype step again.",
                          "核心属性现在是 {now}，而不是 {stat}，因此此按钮已过期，未保留任何数值。请重新打开“原型”步骤。"),
    "pp_kp_talents_more": ("(+{n} more)", "（另有 {n} 个）"),
    "ev_pulp_detail_scratch": ("1D6 {die}: +{heal} HP", "1D6 {die}：+{heal} HP"),
    "ev_pulp_detail_avoid_death": ("1D6+1 {die} + {bonus}: +{heal} HP", "1D6+1 {die} + {bonus}：+{heal} HP"),
    "ev_pulp_detail_halve_sanity": ("Sanity loss {loss} → {final}", "理智损失 {loss} → {final}"),
    "ev_pulp_detail_halved": ("halved", "减半"),
    "ev_pulp_detail_resilient": ("{tag} · Resilient {points}", "{tag} · 坚韧 {points}"),
    "ev_pulp_detail_stay_conscious": ("round {round}", "第 {round} 轮"),
    "ev_pulp_detail_recover_luck": ("1D100 {roll}: +{gain}", "1D100 {roll}：+{gain}"),
    # --- END lane FIX3 --------------------------------------------------------------------------
    # --- BEGIN lane FIX1 (service fix round 1) ---------------------------------------------
    "core_previous_invalid": ("{stat} is not a characteristic that can be re-rolled.",
                              "{stat} 不是可以重掷的属性。"),
    "skill_not_in_ruleset": ("{skill} is a Pulp Cthulhu skill; standard Call of Cthulhu 7e investigators do not "
                             "have it. Choose another skill, or switch a draft to Pulp Cthulhu with the Rules button "
                             "on its sheet.",
                             "{skill} 是低俗克苏鲁技能，标准克苏鲁的呼唤第七版调查员没有该技能。请选择其他技能，"
                             "或用草稿角色卡上的“规则”按钮切换为低俗克苏鲁。"),
    "below_base_arch": ("{skill} is {value}, below its base {base} plus {arch} archetype points. Discard it instead.",
                        "{skill} 为 {value}，低于基础值 {base} 加 {arch} 点原型点数。请改为丢弃。"),
    "join_ruleset_mismatch": ("**{name}** plays {hero} and this campaign plays {campaign}. Join with a {campaign} "
                              "investigator, or ask the Keeper to allow other rulesets "
                              "(`/keeper rules other_rulesets:True`).",
                              "**{name}** 使用{hero}规则，而本团使用{campaign}规则。请用{campaign}调查员加入，"
                              "或请守秘人允许其他规则集（`/keeper rules other_rulesets:True`）。"),
    "join_ruleset_mixed": ("**{name}** plays {hero} in a {campaign} campaign: the sheet's numbers follow the hero, "
                           "roll and Luck rules follow the campaign.",
                           "**{name}** 以{hero}规则参加{campaign}团：角色卡数值按英雄的规则，检定与幸运规则按本团。"),
    "join_talents_differ": ("**{name}** took {have} pulp talents at creation; this campaign expects {n}. "
                            "Check with your Keeper.",
                            "**{name}** 创建时选择了 {have} 项低俗天赋；本团预期为 {n} 项。请与守秘人确认。"),
    "rules_ruleset_mixed": ("Active participants play another ruleset than {ruleset}: {who}. Nothing changed. Allow "
                            "other rulesets in the same change (`other_rulesets:True`), or have them leave first.",
                            "有正在参加的调查员使用{ruleset}以外的规则集：{who}。未做任何更改。请在同一次修改中允许其他规则集"
                            "（`other_rulesets:True`），或先让他们离团。"),
    "pulp_scratch_full": ("The hero is at maximum hit points ({hp}), so It's Only a Scratch would heal nothing. "
                          "Nothing changed.",
                          "英雄的生命值已是上限（{hp}），“只是擦伤”不会恢复任何生命值。未做任何更改。"),
    "low_pulp_pulp_only": ("Low-pulp hit points are a Pulp Cthulhu option; this investigator plays standard 7e.",
                           "低强度生命值是低俗克苏鲁的选项；该调查员使用标准第七版规则。"),
    "talents_allowed_range": ("Talents at creation must be between {lo} and {hi}.",
                              "创建时的天赋数量须在 {lo} 到 {hi} 之间。"),
    "warn_psychic_many": ("Points are on {n} psychic skills, but each Psychic Power talent gives one psychic skill "
                          "({allowed} here). Move the points off the extra psychic skills.",
                          "点数分配在 {n} 项超能力技能上，但每个“超能力”天赋只提供一项超能力技能（此处为 {allowed} 项）。"
                          "请把多余超能力技能上的点数移走。"),
    "warn_psychic_unused": ("Psychic Power gives a psychic skill to put points into (Clairvoyance, Divination, "
                            "Medium, Psychometry or Telekinesis), and {n} of {allowed} has points. A power with no "
                            "points starts at 0.",
                            "“超能力”天赋提供一项可分配点数的超能力技能（千里眼、占卜、通灵、接触感应或念动力），"
                            "目前 {allowed} 项中有 {n} 项分配了点数。未分配点数的能力从 0 开始。"),
    "warn_psychic_route": ("Psychic skills are for the Mystic archetype or the Occultist and Yogi occupations, at "
                           "the Keeper's discretion. Check with your Keeper.",
                           "超能力技能适用于神秘主义者原型或神秘学家、瑜伽士职业，由守秘人决定。请与守秘人确认。"),
    "pulp_age_range": ("A Pulp hero's age is between {lo} and {hi} (got {age}). Enter an age in that range "
                       "(Bio).",
                       "低俗英雄的年龄须在 {lo} 到 {hi} 之间（当前为 {age}）。请在“简介”中输入该范围内的年龄。"),
    "pulp_campaign_inactive": ("This campaign is not active, so Luck recovery cannot run.",
                               "本团未处于进行状态，无法进行幸运恢复。"),
    # --- END lane FIX1 -----------------------------------------------------------------------
    # --- BEGIN lane INT (integration pass: fix round 1 on screen) ----------------------------
    "pp_readonly_campaign_channel": ("You are not playing in this channel's campaign. {command} shows your own hero and "
                                     "changes nothing; use it in a channel outside the campaign, or join the campaign "
                                     "with /campaign join.",
                                     "你没有在本频道的团中游玩。{command} 显示你自己的英雄，不会改动任何内容；请在团以外的频道使用，"
                                     "或用 /campaign join 加入本团。"),
    "pp_readonly_wound": ("You are not playing in this channel's campaign, so `/pulp wound` does nothing here. In a "
                          "channel outside the campaign it lowers your own hero's HP; add `apply:False` there to only "
                          "look up what a hit means. Or join the campaign with /campaign join.",
                          "你没有在本频道的团中游玩，因此 `/pulp wound` 在此处不起作用。在团以外的频道，它会扣除你自己英雄的生命值；"
                          "加上 `apply:False` 则只查询一次伤害的后果。也可用 /campaign join 加入本团。"),
    "pp_btn_next_round": ("Next round ({round}): {cost} Luck", "下一轮（第 {round} 轮）：{cost} 点幸运"),
    # lane Nb: the next step offered on a result (apps/discord_bot/pulp_next.py)
    "nb_btn_fumble": ("Ignore the fumble ({cost} Luck)", "无视大失败（{cost} 点幸运）"),
    "nb_btn_heal": ("Heal", "治疗"),
    "nb_btn_con": ("Roll CON", "进行体质检定"),
    "nb_btn_conscious": ("Stay conscious (Luck)", "保持清醒（幸运）"),
    "nb_btn_san": ("Roll Sanity", "进行理智检定"),
    "nb_not_yours": ("Only the player who rolled can use this button.", "只有掷骰的玩家才能使用此按钮。"),
    "nb_other_hero": ("This roll was made with another investigator than the one you play here now; nothing was done.",
                      "此检定所用的调查员与你现在在此扮演的不同；未做任何操作。"),
    "nb_fumble_ignored": ("🍀 The fumble was ignored with Luck: it causes no extra trouble (the roll still fails).",
                          "🍀 已用幸运无视大失败：不会引发额外麻烦（检定仍然失败）。"),
    "nb_cheat_death_san": ("🧠 A Sanity roll follows for the brush with death (Roll Sanity below).",
                           "🧠 濒死经历之后需进行一次理智检定（见下方“进行理智检定”）。"),
    "nb_used": ("This button has been used already.", "此按钮已被使用过。"),
    "nb_switched": ("This result is about {name}, not the investigator you play here now: switch back to {name} to use it. Nothing was done.",
                    "此结果针对的是 {name}，而不是你现在在此扮演的调查员：请切换回 {name} 后再使用。未做任何操作。"),
    "nb_heal_pick": ("🩹 Whom does this roll heal?", "🩹 这次检定要治疗谁？"),
    "nb_heal_pick_short": ("Pick the investigator to heal", "选择要治疗的调查员"),
    "nb_heal_option": ("{name} (HP {hp}/{max})", "{name}（生命值 {hp}/{max}）"),
    "nb_heal_done": ("This roll's healing was given already.", "此检定的治疗已经给出过了。"),
    "nb_heal_nobody": ("Nobody in this campaign is below their maximum HP: there is no one to heal.",
                       "本团没有人的生命值低于上限：没有可治疗的人。"),
    "nb_healed": ("🩹 **{healer}** heals **{name}** with {skill} ({how}).", "🩹 **{healer}** 用{skill}治疗了 **{name}**（{how}）。"),
    "nb_luck_correction": ("🍀 Correction: **{who}** spent Luck on roll #{id} ({subject}): {natural} → {effective}, now a **{level}**.",
                           "🍀 更正：**{who}** 在检定 #{id}（{subject}）上消耗了幸运：{natural} → {effective}，现为**{level}**。"),
    "nb_luck_correction_failed": ("⚠️ The Luck was spent, but the table did not get it: the roll's message could not be updated and no correction could be posted. Tell the table the new result.",
                                  "⚠️ 幸运已消耗，但其他人看不到：检定消息无法更新，也无法发布更正。请告诉大家新的结果。"),
    # lane Np: a psychic power's magic-point cost, paid from the check (cocbot/pulp/psychic.py)
    "np_btn_pay": ("Pay the cost ({cost} MP)", "支付消耗（{cost} 魔法值）"),
    "np_btn_pay_varies": ("Pay the cost (enter MP)", "支付消耗（输入魔法值）"),
    "np_paid": ("🔮 **{name}** uses {skill} ({how}): it costs **{cost}** magic points. MP {old} → {new}.",
                "🔮 **{name}** 使用{skill}（{how}）：消耗 **{cost}** 点魔法值。魔法值 {old} → {new}。"),
    "np_how_entered": ("amount entered", "输入的数值"),
    "np_how_push": ("the extra cost of pushing", "孤注一掷的额外消耗"),
    "np_owed": ("⚠️ Not enough magic points: {spent} paid, **{owed}** still owed. What an unpaid cost does is the Keeper's call.",
                "⚠️ 魔法值不足：已支付 {spent} 点，仍欠 **{owed}** 点。未付清的消耗会带来什么由守秘人决定。"),
    "np_line_paid": ("🔮 Cost paid: {cost} magic points (MP {old} → {new}).",
                     "🔮 已支付消耗：{cost} 点魔法值（魔法值 {old} → {new}）。"),
    "np_line_paid_owed": ("🔮 Cost {cost} magic points: {spent} paid (MP {old} → {new}), **{owed}** still owed.",
                          "🔮 消耗 {cost} 点魔法值：已支付 {spent} 点（魔法值 {old} → {new}），仍欠 **{owed}** 点。"),
    # Tough Guy: the round's damage, reduced, after the Luck is paid (apps/discord_bot/pulp_next.py)
    "tg_btn_damage": ("Enter the damage", "输入伤害"),
    "tg_modal_title": ("Damage this round", "本轮伤害"),
    "tg_field_damage": ("Damage taken this round", "本轮受到的伤害"),
    "tg_field_off": ("How much to take off (0-{max})", "减免多少（0-{max}）"),
    "tg_invalid": ("Enter the damage as a whole number (0-999) and the amount taken off from 0 to {max}.",
                   "请以整数（0-999）输入伤害，并输入 0 到 {max} 之间的减免值。"),
    "tg_note": ("🛡️ **{name}** shrugs off {off} of {damage} damage (Tough Guy): {taken} taken.",
                "🛡️ **{name}** 抵消了 {damage} 点伤害中的 {off} 点（硬汉）：承受 {taken} 点。"),
    "np_already": ("The cost of this roll was paid already.", "此检定的消耗已经支付过。"),
    "np_replaced": ("A talent replaced this roll with roll #{id}; pay the cost there.",
                    "此检定已被天赋替换为检定 #{id}；请在那里支付消耗。"),
    "np_expired": ("The 30 minutes to pay this roll's cost from its button have passed; use `/adjust` (in a campaign) or the sheet.",
                   "通过按钮支付此检定消耗的 30 分钟已过；请使用 `/adjust`（团中）或角色卡。"),
    "np_modal_title": ("Pay the power's cost", "支付超能力消耗"),
    "np_modal_field": ("Magic points this use costs (1-{max})", "本次使用消耗的魔法值（1-{max}）"),
    "np_amount_invalid": ("Enter a whole number of magic points from 1 to {max}.", "请输入 1 到 {max} 之间的整数魔法值。"),
    "np_reason": ("{skill}: psychic power's cost (roll #{id})", "{skill}：超能力消耗（检定 #{id}）"),
    # lane Nt: a /pulp table result carried through (apps/discord_bot/pulp_table_next.py)
    "nt_about": ("🎯 About **{name}**.", "🎯 对象：**{name}**。"),
    "nt_dice": ("🎲 {dice}: **{what}**", "🎲 {dice}：**{what}**"),
    "nt_unit_rounds": ("{n} rounds", "{n} 轮"),
    "nt_unit_minutes": ("{n} minutes", "{n} 分钟"),
    "nt_unit_hours": ("{n} hours", "{n} 小时"),
    "nt_unit_days": ("{n} days", "{n} 天"),
    "nt_unit_years": ("{n} years", "{n} 年"),
    "nt_unit_hp": ("{n} HP", "{n} 点生命值"),
    "nt_unit_san": ("{n} SAN", "{n} 点理智"),
    "nt_unit_pow": ("{n} POW", "{n} 点意志"),
    "nt_changes": ("Changes: {list}", "变化：{list}"),
    "nt_halved": ("{field} halved", "{field} 减半"),
    "nt_btn_apply": ("Apply to {name}", "应用到 {name}"),
    "nt_btn_condition": ("Add as condition", "添加为状态"),
    "nt_btn_talent": ("Add {talent} to {name}", "将 {talent} 添加给 {name}"),
    "nt_btn_bout_real_time": ("Roll the bout (real time)", "掷疯狂发作（即时）"),
    "nt_btn_bout_summary": ("Roll the bout (summary)", "掷疯狂发作（总结）"),
    "nt_keeper_only": ("Only this campaign's Keepers can use this button.", "只有本团的守密人可以使用此按钮。"),
    "nt_owner_only": ("Only {name}'s player can use this button.", "只有 {name} 的玩家可以使用此按钮。"),
    "nt_only_own": ("You can name only your own investigator here. A Keeper names a participant from the campaign's "
                    "channel.", "你在此只能指定自己的调查员。守密人可在团的频道中指定参与者。"),
    "nt_applied_head": ("📝 **{name}**:", "📝 **{name}**："),
    "nt_pow": ("POW", "意志"),
    "nt_pow_line": ("POW {old} → {new} ({diff})", "意志 {old} → {new}（{diff}）"),
    "nt_pick_phobia": ("Which phobia?", "哪种恐惧症？"),
    "nt_pick_mania": ("Which mania?", "哪种躁狂症？"),
    "nt_condition_added": ("📌 Condition added to **{name}**: {label}", "📌 已为 **{name}** 添加状态：{label}"),
    "nt_bout_done": ("The bout for this roll has been rolled already.", "此检定的疯狂发作已经掷过了。"),
    "ev_pulp_pow": ("POW {old} → {new}", "意志 {old} → {new}"),
    "ev_pulp_bout": ("bout rolled: {new}", "掷出疯狂发作：{new}"),
    "ev_pulp_heal": ("healed with {new}", "以{new}治疗"),
    "nt_rt_bout_applied": ("{tag} · **{talent}**: this roll did not meet its required difficulty; the Keeper rolled the bout and applied the Sanity loss.",
                           "{tag} · **{talent}**：本次掷骰未达到所需难度；守秘人已掷疯狂发作并扣除理智。"),
    "nt_in_campaign": ("{name} plays in a campaign now: this works only in the campaign's channels.",
                       "{name} 正在参与一个团：此操作只能在该团的频道中进行。"),
    "nt_unlinked": ("This channel is no longer one of the campaign's: nothing was changed. Use `/keeper adjust`.",
                    "此频道已不再属于该团：未做任何更改。请使用 `/keeper adjust`。"),
    "panel_not_yours": ("This panel belongs to someone else.", "此面板属于其他人。"),
    "pp_camp_other_allowed": ("Other rulesets allowed: investigators of another ruleset may join. Their sheet numbers "
                              "follow their own rules; rolls and Luck follow this campaign ({ruleset}).",
                              "允许其他规则集：其他规则集的调查员可以加入。角色卡数值按其自身规则，检定与幸运按本团（{ruleset}）。"),
    "pp_kp_rules_other_on": ("Other rulesets: **allowed** (sheets follow each hero; rolls and Luck follow {ruleset}). "
                             "Turn off with `/keeper rules other_rulesets:False`.",
                             "其他规则集：**允许**（角色卡按各英雄的规则；检定与幸运按{ruleset}）。"
                             "用 `/keeper rules other_rulesets:False` 关闭。"),
    "pp_kp_rules_other_off": ("Other rulesets: **not allowed** (only {ruleset} investigators can join). "
                              "Allow them with `/keeper rules other_rulesets:True`.",
                              "其他规则集：**不允许**（只有{ruleset}调查员可以加入）。"
                              "用 `/keeper rules other_rulesets:True` 允许。"),
    "pp_kp_rules_luck_on": ("Luck spending on rolls is now **on**: Pulp Cthulhu lets heroes spend Luck to adjust a "
                            "roll, so moving to Pulp turned it on. Turn it off with `/keeper rules luck_spending:False`.",
                            "检定上的幸运消耗现已**开启**：低俗克苏鲁允许英雄花费幸运调整检定，因此切换到低俗时已自动开启。"
                            "可用 `/keeper rules luck_spending:False` 关闭。"),
    "pc_arch_reroll_old": ("**{old}** ({value}) was your core before and was rolled on the core dice; the re-roll "
                           "also rolls it again on its standard dice, {formula}.",
                           "**{old}**（{value}）原为核心属性，是以核心骰掷出的；重掷时也会用其标准骰 {formula} 重新掷出。"),
    "pc_btn_reroll_core_old": ("Re-roll {core} and {old}", "重掷 {core} 和 {old}"),
    "pc_rerolled_old": ("🎲 {core} re-rolled with {formula}: {old} → **{new}**.",
                        "🎲 已用 {formula} 重掷 {core}：{old} → **{new}**。"),
    "pc_tal_setting": ("This hero takes **{n}** talents at creation (change it under Pulp options on the sheet).",
                       "该英雄创建时选择 **{n}** 项天赋（可在角色卡的“低俗选项”中更改）。"),
    "pc_btn_random_open": ("Roll randomly ({n} left)", "随机掷骰（剩余 {n} 项）"),
    "pc_random_none": ("All {n} talents are chosen, so there is nothing to roll. Clear one first to roll again.",
                       "已选满 {n} 项天赋，没有可掷的天赋。请先取消一项再掷骰。"),
    "pc_options_talents": ("**Talents at creation:** {n}. The book gives two; a Keeper may set 0, 1, 3 or 4 "
                           "(4 for high pulp).",
                           "**创建时天赋数量：** {n}。规则书为两项；守秘人可设为 0、1、3 或 4（高强度低俗为 4）。"),
    "pc_options_finished": ("Low-pulp hit points and the number of talents are chosen during creation; on a finished "
                            "hero they are the Keeper's call.",
                            "低强度生命值和天赋数量在创建时选择；角色完成后由守秘人决定。"),
    "pc_talents_allowed_ph": ("Talents at creation: {n}", "创建时天赋数量：{n}"),
    "pc_talents_allowed_opt": ("{n} talents at creation", "创建时 {n} 项天赋"),
    "pc_talents_allowed_done": ("Talents at creation: {old} → **{new}**.", "创建时天赋数量：{old} → **{new}**。"),
    "pc_ruleset_will_clear": ("**The switch clears:** {list}.", "**切换会清除：**{list}。"),
    "pc_ruleset_clears_nothing": ("**The switch clears nothing** this hero has yet.", "**切换不会清除**该英雄目前的任何内容。"),
    "pc_ruleset_cleared": ("Cleared: {list}.", "已清除：{list}。"),
    "pc_list_sep": (", ", "、"),
    "pc_cleared_characteristics": ("characteristics", "属性"),
    "pc_cleared_luck": ("Luck", "幸运"),
    "pc_cleared_current_values": ("current HP, MP and Sanity", "当前生命值、魔法值和理智值"),
    "pc_cleared_archetype": ("archetype and core characteristic", "原型和核心属性"),
    "pc_cleared_low_pulp_hp": ("the low-pulp hit point switch", "低强度生命值开关"),
    "pc_cleared_talents_allowed": ("the number of talents at creation (back to 2)", "创建时天赋数量（恢复为 2）"),
    "pc_cleared_talents": ("talents", "天赋"),
    "pc_cleared_archetype_points": ("archetype points", "原型点数"),
    "pc_cleared_occupation": ("occupation, its choices and skill points", "职业及其选择和技能点"),
    "pc_cleared_ruleset_skills": ("points and values on skills the new rules do not have",
                                  "新规则中没有的技能上的点数和数值"),
    "pp_rules_cap_house": ("Luck limit per roll {cap} (house rule)", "每次检定幸运上限 {cap}（房规）"),
    "pc_btn_finish_basic_confirm": ("Confirm unchecked", "确认：不检查完成"),
    "pc_basic_finish_warning": ("Finishing as a basic sheet skips the Pulp creation checks: the **archetype**, the "
                                "**talents** and the **skill points** (occupation, personal interest and archetype "
                                "points) are not checked. To have them checked, use **Occupation & skills** and follow "
                                "the steps to Review. Click again to finish as a basic sheet anyway.",
                                "以基础角色卡完成会跳过低俗创建检查：不会检查**原型**、**天赋**和**技能点**（职业、个人兴趣和原型点数）。"
                                "如需检查，请使用“职业与技能”并按步骤进行到“检查”。再次点击仍以基础角色卡完成。"),
    "pc_basic_finished_unchecked": ("Pulp checks not made on this basic sheet: archetype, talents, skill points.",
                                    "该基础角色卡未进行低俗检查：原型、天赋、技能点。"),
    # --- END lane INT ------------------------------------------------------------------------
    # --- the skills panel of the creation screens (cocbot.ui.skills_panel) ------------------------
    "sp_show_all": ("Show all skills", "显示全部技能"),
    "sp_show_fewer": ("Show fewer skills", "显示较少技能"),
    "sp_legend_marks": ("`{occ}` occupation skill · `{form}` occupation skill on the current form "
                        "(page {p}/{pages})",
                        "`{occ}` 本职技能 · `{form}` 当前表单中的本职技能（第 {p}/{pages} 页）"),
    "sp_legend_points": ("A skill holding points shows, after its value, its base and the points added "
                         "(`o` occupation, `i` interest, `p` experience package).",
                         "有点数的技能在数值之后列出基础值和所加点数（`o` 职业，`i` 兴趣，`p` 经历背景）。"),
    "sp_legend_points_pulp": ("A skill holding points shows, after its value, its base and the points added "
                              "(`o` occupation, `i` interest, `a` archetype, `p` experience package).",
                              "有点数的技能在数值之后列出基础值和所加点数（`o` 职业，`i` 兴趣，`a` 原型，`p` 经历背景）。"),
    "sp_legend_credit": ("`Credit ({lo}-{hi})` is Credit Rating with the range this occupation allows.",
                         "`Credit ({lo}-{hi})` 即信誉及该职业允许的范围。"),
    "tag_occ": ("occupation", "职业"),
    "tag_int": ("interest", "兴趣"),
    "tag_arch": ("archetype", "原型"),
    "alloc_how_common_pulp": ("**Other skill** picks any other skill (not Cthulhu Mythos) for personal interest "
                              "points. Credit Rating must end in the occupation's range.",
                              "**其他技能**可为其他任意技能（克苏鲁神话除外）分配兴趣点数。信誉须在职业范围内。"),
    "sp_more": ("… and {n} more skills not shown", "……另有 {n} 项技能未显示"),
    "sp_continued": ("Skills (continued)", "技能（续）"),
    "sp_key_field": ("Key", "图例"),
    "edit_one_desc_pulp": ("occupation {occ} · interest {interest} · archetype {arch} · total {total}",
                           "职业 {occ} · 兴趣 {interest} · 原型 {arch} · 合计 {total}"),
    "edit_one_desc_xp": ("occupation {occ} · interest {interest} · package {pkg} · total {total}",
                         "职业 {occ} · 兴趣 {interest} · 经历 {pkg} · 合计 {total}"),
    "edit_one_desc_pulp_xp": ("occ {occ} · int {interest} · arch {arch} · package {pkg} · total {total}",
                              "职业 {occ} · 兴趣 {interest} · 原型 {arch} · 经历 {pkg} · 合计 {total}"),
    # --- rearranging rolled characteristics (cocbot.mechanics.arrangement) ----------------------
    "arr_btn": ("Rearrange", "调整掷骰分配"),
    "arr_title": ("{name} — Rearrange rolls", "{name} — 调整掷骰分配"),
    "arr_intro": ("Trade the rolled numbers between characteristics: pick two in the menu and they change "
                  "places. Nothing is saved until you press **Save**.\n\n"
                  "**The limit:** characteristics on the same dice trade freely. Across dice, the characteristic "
                  "on the weaker dice has to give up a number at least as high as the one it gets. Any "
                  "arrangement such trades can reach is allowed, whatever order you make yours in. "
                  "Dice, weakest first: {dice}. Luck stays where it is.",
                  "在属性之间交换掷出的数值：在菜单中选两项，它们就会互换位置。按下**保存**之前不会保存任何内容。\n\n"
                  "**限制：** 使用相同骰子的属性可以自由互换。不同骰子之间互换时，使用较弱骰子的属性换出的数值"
                  "不能低于它换入的数值。凡是通过这样的互换能够得到的分配都允许，与你实际操作的顺序无关。"
                  "骰子由弱到强：{dice}。幸运不参与调整。"),
    "arr_moved": (" (rolled {rolled})", "（掷出 {rolled}）"),
    "arr_state_rolled": ("These are the numbers as they were rolled.", "这是掷出时的原始分配。"),
    "arr_state_sheet": ("This is the arrangement on the sheet now.", "这是角色卡上当前的分配。"),
    "arr_state_ok": ("✅ Allowed. Press **Save** to put this arrangement on the sheet.",
                     "✅ 允许。按**保存**将此分配写入角色卡。"),
    "arr_bad_low": ("❌ Not allowed: {keys} are rolled on {formula} and rolled {rolled}; here they would hold "
                    "{now}. Lined up highest first, one of these is above the roll beside it. A number can come "
                    "to them from stronger dice only in exchange for one at least as high.",
                    "❌ 不允许：{keys} 用 {formula} 掷出，结果为 {rolled}；按此分配它们将是 {now}。"
                    "按从高到低排列，其中有一项高于对应的掷出结果。"
                    "较强骰子的数值只能换入这些属性以交换一个不低于它的数值。"),
    "arr_bad_core": ("❌ Not allowed: {core}, the core characteristic, rolled {rolled} and would hold {now}. "
                     "The core can give its roll to another characteristic only in exchange for a number at "
                     "least as high.",
                     "❌ 不允许：核心属性 {core} 掷出 {rolled}，按此分配将是 {now}。"
                     "核心属性只能用自己掷出的数值换取一个不低于它的数值。"),
    "arr_pick_ph": ("Pick two characteristics to trade places", "选择两个属性互换数值"),
    "arr_opt_moved": ("{formula} · rolled {rolled}", "{formula} · 掷出 {rolled}"),
    "arr_btn_save": ("Save", "保存"),
    "arr_btn_reset": ("As rolled", "恢复掷出时的分配"),
    "arr_btn_back": ("Back to sheet", "返回角色卡"),
    "arr_done": ("🔀 Characteristics rearranged: {list}.", "🔀 已调整属性分配：{list}。"),
    "arr_hint": ("To move these rolls between characteristics, press **Rearrange** on the sheet.",
                 "如需在属性之间调整这些数值，请在角色卡上按**调整掷骰分配**。"),
    "arr_draft_only": ("Rolls can be rearranged only while the investigator is a draft.",
                       "仅在调查员为草稿时才能调整掷骰分配。"),
    "arr_no_rolls": ("There is nothing to rearrange: the sheet does not hold the numbers the bot rolled for its "
                     "present rules and core characteristic. Roll the characteristics with the bot first. Typing "
                     "in a number that was not rolled, or moving the core characteristic, ends rearranging until "
                     "the rolled numbers and the core are back as they were; re-rolling the core or changing the "
                     "rules ends it until the next full roll.",
                     "没有可调整的内容：角色卡上不是机器人按当前规则和核心属性掷出的那组数值。请先用机器人掷属性。"
                     "手动填入未掷出的数值或更换核心属性会结束调整，直到掷出的数值和核心属性恢复原样；"
                     "重掷核心属性或更换规则则会结束调整，直到下次完整掷骰。"),
    "arr_not_the_rolls": ("That is not an arrangement of the rolled numbers. Open **Rearrange** again.",
                          "这不是掷出数值的一种分配。请重新打开**调整掷骰分配**。"),
    "arr_refused": ("That arrangement is not allowed: a number would come to characteristics rolled on weaker "
                    "dice without one at least as high going back in exchange.",
                    "不允许这样分配：较弱骰子的属性换入了较强骰子的数值，却没有换出一个不低于它的数值。"),
    # --- BEGIN lane S: skill specializations (cocbot.specializations; docs/PULP.md "Specializations") ----
    "spec_label_newline": ("A specialization name is one line.", "专精名称只能是一行。"),
    "spec_label_empty": ("Type a name for the specialization.", "请输入专精名称。"),
    "spec_label_chars": ("A specialization name cannot contain these characters: {chars}",
                         "专精名称不能包含这些字符：{chars}"),
    "spec_label_long": ("That name is {n} characters; a specialization name is at most {max}.",
                        "该名称有 {n} 个字符；专精名称最多 {max} 个字符。"),
    "spec_not_family": ("That skill has no specializations to name.", "该技能没有可命名的专精。"),
    "spec_too_many": ("{skill} already has {n} specializations, the most the bot keeps. Pick one of them.",
                      "{skill} 已有 {n} 个专精，已达上限。请从中选择一个。"),
    "spec_pick_name": ("{skill} has to be named: choose which one, and that specialization is the pick.",
                       "{skill} 需要指定具体专精，所选专精即为本项选择。"),
    "spec_points_name": ("{skill} takes no points itself: name the specialization first (the rules suggest "
                         "{examples}; any other name works too).",
                         "{skill} 本身不能分配点数：请先指定专精（规则书建议：{examples}；也可填写其他名称）。"),
    "spec_points_name_free": ("{skill} takes no points itself: name the specialization first (for example "
                              "which language).",
                              "{skill} 本身不能分配点数：请先指定专精（例如哪一门语言）。"),
    "warn_lore_uncommon": ("{skill}: Lore is an uncommon skill in standard Call of Cthulhu; it needs the "
                           "Keeper's agreement.",
                           "{skill}：学识在标准克苏鲁的呼唤中是少见技能，需经守密人同意。"),
    "spec_slot": ("{skill} (name one)", "{skill}（需指定）"),
    "spec_title": ("Name the {skill}", "指定{skill}"),
    "spec_intro": ("Choose a specialization in the menu, or press **Type another…** to name a new one. "
                   "A name another player gave is shared.",
                   "在菜单中选择一个专精，或按 **填写其他……** 命名新的专精。其他玩家命名的专精可共用。"),
    "spec_intro_choice": ("This occupation skill is a specialization: the one you name is the occupation "
                          "skill and takes the occupation points.",
                          "该本职技能是一项专精：你指定的专精即为本职技能，可分配职业点数。"),
    "spec_intro_interest": ("Personal interest points go to the specialization you name.",
                            "兴趣点数将分配给你指定的专精。"),
    "spec_intro_arch": ("Archetype points go to the specialization you name. It is listed on the archetype "
                        "points screen until you save points on it.",
                        "原型点数将分配给你指定的专精。在你为其保存点数之前，它会列在原型点数页面上。"),
    "spec_select_ph": ("Choose a specialization", "选择专精"),
    "spec_opt_yours": ("Yours", "你已拥有"),
    "spec_opt_named": ("Named already", "已有人命名"),
    "spec_opt_suggested": ("Suggested in the rules", "规则书建议"),
    "spec_none_yet": ("None named yet: type one.", "尚无已命名的专精：请填写一个。"),
    "spec_btn_type": ("Type another…", "填写其他……"),
    "spec_modal_title": ("Name a specialization", "命名专精"),
    "spec_modal_label": ("Name of the specialization", "专精名称"),
    "spec_modal_points": ("Interest points", "兴趣点数"),
    "spec_example_language": ("e.g. French, Arabic, Mandarin", "例如：法语、阿拉伯语、普通话"),
    "spec_named_msg": ("{skill} chosen.", "已选择 {skill}。"),
    "spec_btn_add": ("Add a specialization…", "添加专精……"),
    "spec_btn_add_family": ("Add {skill}…", "添加{skill}……"),
    "spec_ap_entry": ("{skill}: name a specialization with the button below to give it points.",
                      "{skill}：用下方按钮指定专精后才能分配点数。"),
    # --- END lane S ----------------------------------------------------------------------------
    # --- BEGIN lane F: fix round for specializations and the creation screens ------------------
    "spec_label_invisible": ("A specialization name cannot contain invisible or control characters "
                             "(zero-width spaces, direction marks).",
                             "专精名称不能包含不可见字符或控制字符（零宽空格、文字方向标记）。"),
    "spec_label_no_letter": ("A specialization name needs at least one letter or digit.",
                             "专精名称至少要有一个字母或数字。"),
    "spec_label_taken": ("\"{name}\" is already the name of {skill}. Choose another name.",
                         "“{name}”已是{skill}的名称，请换一个名称。"),
    "spec_twin_taken": ("\"{name}\" is already a skill: **{skill}**. Use that one, or choose another name.",
                        "“{name}”已是一项技能：**{skill}**。请使用该技能，或换一个名称。"),
    "group_stale": ("These choices changed after this screen was shown (another panel?). Nothing was saved: "
                    "check the points that would be returned below and save again.",
                    "此页面显示之后这些选择已有变动（另一个面板？）。未保存任何内容：请查看下方将退回的点数后再保存。"),
    "warn_family_points": ("{skill} holds points or a value on the skill itself, which has to be named: move "
                           "them to the specialization (for example Language (French)).",
                           "{skill} 本身持有点数或数值，但该技能需要指定专精：请改到具体专精上（例如 外语 (French)）。"),
    "basic_finish_warning": ("Finish unchecked skips the occupation and skill-point checks: the sheet is "
                             "finished as it is. Press **Confirm unchecked** to finish anyway, or use "
                             "**Occupation & skills** for the checked route.",
                             "不检查直接完成会跳过职业和技能点检查，角色卡按现状完成。仍要完成请按**确认：不检查完成**，"
                             "或使用**职业与技能**走检查流程。"),
    # --- END lane F ----------------------------------------------------------------------------
    # --- BEGIN lane G: second fix round for specializations and the creation screens -----------
    "points_stale": ("These points changed after this screen was shown (another panel?). Nothing was saved: "
                     "check the numbers below and confirm again.",
                     "此页面显示之后这些点数已有变动（另一个面板？）。未保存任何内容：请查看下方的数字后再确认。"),
    "finish_stale": ("The unspent points changed after this screen was shown (another panel?). Nothing was "
                     "saved: check the number on the button and confirm again.",
                     "此页面显示之后未分配点数已有变动（另一个面板？）。未保存任何内容：请查看按钮上的数字后再确认。"),
    # --- END lane G ----------------------------------------------------------------------------
    # --- BEGIN lane T1: talent parts and the two tags (docs/PULP.md "Talents in play") ------------
    "pp_tag_auto": ("🤖 Auto", "🤖 自动"),
    "pp_tag_manual": ("✋ Manual", "✋ 手动"),
    "pp_tag_creation": ("Creation", "创建时"),
    "pp_part_line": ("{tag} · **{talent}**: {text}", "{tag} · **{talent}**：{text}"),
    "pp_part_not_applied": ("Not applied by the bot.", "机器人未应用。"),
    "pp_part_gives_one": ("Its effect: {a}.", "效果：{a}。"),
    "pp_part_gives_choice": ("Its effect: {a} or {b} (picked before the roll).", "效果：{a}或{b}（于掷骰前选定）。"),
    "pp_apply_bonus_die": ("a bonus die", "一个奖励骰"),
    "pp_apply_easier": ("the roll one difficulty level easier", "难度降低一级"),
    "pp_apply_drop_penalty": ("one penalty die fewer", "少一个惩罚骰"),
    "pp_part_if_fails": ("If the roll fails: {text}", "若掷骰失败：{text}"),
    "pp_part_declare": ("Say so before rolling.", "须在掷骰前声明。"),
    "pp_part_luck": ("Costs {luck} Luck: `/pulp talent_luck`.", "花费 {luck} 点幸运：`/pulp talent_luck`。"),
    "pp_part_no_improvement": ("A success this way earns no improvement check.", "以此获得的成功不获得成长检定。"),
    "pp_part_on_fail": ("{tag} · **{talent}**: if a roll made with it fails: {text}",
        "{tag} · **{talent}**：若借助它的掷骰失败：{text}"),
    "pp_part_failed": ("{tag} · **{talent}**: ⚠️ **This roll failed. If you invoked {talent} and the failure stands: {text}**",
        "{tag} · **{talent}**：⚠️ **本次掷骰失败。若你使用了 {talent} 且失败成立：{text}**"),
    "pp_check_die_auto": ("{tag} · **{talents}**: +1 bonus die, added by the bot.",
        "{tag} · **{talents}**：+1 奖励骰，已由机器人加上。"),
    "pp_check_die_off": ("{tag} · **{talent}**: {text} Not added: talent dice are off for this roll (`talents:false`).",
        "{tag} · **{talent}**：{text} 未加上：本次检定关闭了天赋骰（`talents:false`）。"),
    "pp_check_die_capped": ("{tag} · **{talents}**: no bonus die added: the roll already has the most bonus dice allowed ({max}).",
        "{tag} · **{talents}**：未加奖励骰：本次检定的奖励骰已达上限（{max} 个）。"),
    "pp_confirm_talent_yours": ("Then yours to apply:", "之后由你自行应用："),
    "pulp_talent_no_cost_use": ("{key} has no fixed Luck cost; it is used through {commands}.",
        "{key} 没有固定的幸运花费；请通过 {commands} 使用。"),
    "pp_recover_row_lucky": ("{tag} · **Lucky** ({name}): +1D{sides} ({die}), counted in the row above.",
        "{tag} · **幸运儿**（{name}）：+1D{sides}（{die}），已计入上一行。"),
    "pp_talent_add_skill": ("{tag} · **{talent}**: {skill} {before} → {after}.",
        "{tag} · **{talent}**：{skill} {before} → {after}。"),
    "pp_talent_add_skill_same": ("{tag} · **{talent}**: {skill} is already {value}: no change.",
        "{tag} · **{talent}**：{skill} 已为 {value}：无变化。"),
    "pp_talent_add_san": ("{tag} · **{talent}**: current SAN {before} → {after} (the new maximum, 99 − Cthulhu Mythos).",
        "{tag} · **{talent}**：当前理智 {before} → {after}（新上限为 99 − 克苏鲁神话）。"),
    "pp_talent_add_san_same": ("{tag} · **{talent}**: current SAN {san} is within the new maximum ({max}): no change.",
        "{tag} · **{talent}**：当前理智 {san} 未超过新上限（{max}）：无变化。"),
    "pp_talent_head": ("**{talent}** ({kind})", "**{talent}**（{kind}）"),
    "pp_talent_part": ("{tag}: {text}{cmd}", "{tag}：{text}{cmd}"),
    "pp_talent_part_cmd": (" · uses {cmd}", " · 使用 {cmd}"),
    "pc_sheet_tal_line": ("**{name}**{marks}: {summary}", "**{name}**{marks}：{summary}"),
    # --- END lane T1 ----------------------------------------------------------------------------
    # --- lane R: out-of-date screens (docs/PULP.md "Out-of-date screens") -------------------------
    "screen_stale": ("⚠️ This screen was out of date: the investigator was changed from another panel or "
                     "command after it was drawn. Nothing was saved. This is the screen as it is now; "
                     "check it and try again.",
                     "⚠️ 此界面已过期：绘制后，调查员已在其他面板或指令中被修改。未保存任何内容。"
                     "以下为当前的界面；请核对后重试。"),
    # lane R2: skill refusals in the viewer's language, a cleared skill, the deletion confirmation
    "skill_value_whole": ("{skill} must be a whole number (got '{text}').", "{skill} 必须为整数（输入为 '{text}'）。"),
    "skill_value_range": ("{skill} must be between {lo} and {hi} (got {n}).",
                          "{skill} 必须在 {lo} 到 {hi} 之间（输入为 {n}）。"),
    "skill_mythos_max": ("{skill} cannot exceed 99 (Maximum SAN would be negative).",
                         "{skill} 不能超过 99（否则理智上限将为负数）。"),
    "skill_cleared": ("📚 **{name}**: {skill} cleared (back to its base value).",
                      "📚 **{name}**：{skill} 已清除（恢复为基础值）。"),
    "delete_confirm": ("Permanently delete **{name}** and all their skills? This cannot be undone.",
                       "永久删除 **{name}** 及其全部技能？此操作无法撤销。"),
    # --- END lane R -----------------------------------------------------------------------------
    # --- BEGIN lane T2: talents declared before a roll, applied after it (docs/PULP.md "Talents in play") ------
    "pp_part_press": ("Not applied by the bot: press its button below if it applies.",
        "机器人未应用：如适用，请按下方它的按钮。"),
    "pp_part_no_room": ("No room for its button on this message: declare it with `/check declare:` next time.",
        "本消息放不下它的按钮：下次请用 `/check declare:` 声明。"),
    "pp_part_declare_check": ("Declare it before the roll with `/check declare:`.", "须在掷骰前用 `/check declare:` 声明。"),
    "pp_part_luck_declared": ("Costs {luck} Luck; the bot takes it when you declare it.",
        "花费 {luck} 点幸运；声明时由机器人扣除。"),
    "pp_rt_declared": ("{tag} · **{talent}**: declared before the roll: {effect}, applied by the bot.",
        "{tag} · **{talent}**：掷骰前已声明：{effect}，已由机器人应用。"),
    "pp_rt_declared_luck": ("{tag} · **{talent}**: declared before the roll: {effect}, applied by the bot; {luck} Luck paid.",
        "{tag} · **{talent}**：掷骰前已声明：{effect}，已由机器人应用；已支付 {luck} 点幸运。"),
    "pp_rt_failed_keeper": ("{tag} · **{talent}**: ⚠️ **This roll did not meet its required difficulty. For the Keeper to apply: {text}**",
        "{tag} · **{talent}**：⚠️ **本次掷骰未达到所需难度。由守秘人执行：{text}**"),
    "pp_rt_applied": ("{tag} · **{talent}**: {effect}, applied after the roll by <@{actor}>. This roll replaces roll #{old}.",
        "{tag} · **{talent}**：{effect}，由 <@{actor}> 在掷骰后应用。本次掷骰取代第 {old} 号掷骰。"),
    "pp_rt_applied_earlier": ("{tag} · **{talent}**: {effect}, applied after the roll by <@{actor}>: roll #{new} replaced roll #{old}.",
        "{tag} · **{talent}**：{effect}，由 <@{actor}> 在掷骰后应用：第 {new} 号掷骰取代了第 {old} 号掷骰。"),
    "rt_button": ("{talent}: {effect}", "{talent}：{effect}"),
    "rt_choice": ("{talent}: {effect}{extra}", "{talent}：{effect}{extra}"),
    "rt_choice_luck": (" ({luck} Luck, before the roll)", "（{luck} 点幸运，掷骰前）"),
    "rt_choice_declare": (" (before the roll)", "（掷骰前）"),
    "rt_not_pulp": ("Talents are declared or applied only where the Pulp ruleset is in force. Nothing was rolled or spent.",
        "只有在低俗规则集生效时才能声明或应用天赋。未掷骰，也未花费任何东西。"),
    "rt_part_not_here": ("{talent} has no part that can be used this way on {subject}. Nothing was rolled or spent.",
        "{talent} 没有可以这样用于 {subject} 的部分。未掷骰，也未花费任何东西。"),
    "rt_impossible": ("{talent} cannot give {effect} on this roll (no penalty die to drop, the bonus-dice limit reached, or the roll is already Regular). Nothing was rolled or spent.",
        "{talent} 无法在本次掷骰上给予{effect}（没有可去掉的惩罚骰、奖励骰已达上限，或难度已是常规）。未掷骰，也未花费任何东西。"),
    "rt_choose": ("Say which use of {talent} you mean: pick one of {options} from the list. Nothing was rolled or spent.",
        "请说明要使用 {talent} 的哪一种效果：从列表中选择 {options} 之一。未掷骰，也未花费任何东西。"),
    "rt_apply_not_yours": ("Only the player who rolled can apply a talent to this roll.",
        "只有掷骰的玩家才能对此掷骰应用天赋。"),
    "rt_apply_replaced": ("This roll was already replaced by roll #{id}. Nothing changed.",
        "本次掷骰已被第 {id} 号掷骰取代。未作任何更改。"),
    "rt_apply_not_latest": ("A talent can be applied only to the hero's latest roll. Nothing changed.",
        "天赋只能应用于该英雄最近一次的掷骰。未作任何更改。"),
    "rt_apply_expired": ("A talent can be applied only within 30 minutes of the roll. Nothing changed.",
        "天赋只能在掷骰后 30 分钟内应用。未作任何更改。"),
    "rt_apply_luck_spent": ("Luck was already spent on this roll, so no talent can be applied to it now. Nothing changed.",
        "本次掷骰已花费幸运，因此不能再对它应用天赋。未作任何更改。"),
    "rt_apply_used": ("{talent} was already used on this roll. Nothing changed.", "本次掷骰已使用过 {talent}。未作任何更改。"),
    "rt_field": ("Talents", "天赋"),
    "rt_how_auto": ("automatic", "自动"),
    "rt_how_declared": ("declared before the roll", "掷骰前声明"),
    "rt_how_applied": ("applied after the roll", "掷骰后应用"),
    "rt_effect_none": ("not added", "未加上"),
    "rt_row": ("{tag} · #{roll} · {how}: **{talent}**: {effect}{luck}", "{tag} · #{roll} · {how}：**{talent}**：{effect}{luck}"),
    "rt_row_luck": (" · {luck} Luck paid", " · 已支付 {luck} 点幸运"),
    "rt_replaces": ("Replaces roll #{id}.", "取代第 {id} 号掷骰。"),
    "rt_replaced_by": ("Replaced by roll #{id}.", "已被第 {id} 号掷骰取代。"),
    "rt_improvement_replaced": ("no: this roll was replaced by roll #{id}", "否：本次掷骰已被第 {id} 号掷骰取代"),
    "rt_improvement_talent": ("no: {tag} · {talent} was used on this roll", "否：{tag} · 本次掷骰使用了 {talent}"),
    "rolls_replaced_tag": ("replaced by #{id}", "已被 #{id} 取代"),
    "rolls_replaces_tag": ("replaces #{id}", "取代 #{id}"),
    # --- END lane T2 ----------------------------------------------------------------------------
    # --- BEGIN lane T3: talent fix round (docs/PULP.md "Talents in play") ----------------------------------------
    "pp_part_who_keeper": ("In a campaign, change {res} with `/adjust` (posted for the Keeper).",
                           "在团中请用 `/adjust` 修改{res}（会公布给守秘人）。"),
    "pp_part_who_resilient_keeper": ("In a campaign the Keeper enters the loss with the roll's **Sanity loss** button; "
                                     "then press **Reduce with Luck** under it to spend the points.",
                                     "在团中由守秘人用检定消息上的“理智损失”按钮录入损失；之后按其下方的“用幸运减少”花费点数。"),
    "pp_part_who_resilient_self": ("Use `/pulp sanity` with `resilient:` points: it takes what is left of the loss "
                                   "off your Sanity itself.",
                                   "使用 `/pulp sanity` 并填写 `resilient:` 点数：它会自行从理智中扣除剩余的损失。"),
    "pp_part_who_self": ("Change {res} on your sheet yourself.", "请在角色卡上自行修改{res}。"),
    "pp_rt_declared_none": ("{tag} · **{talent}**: declared before the roll and recorded; the bot changes nothing on the dice.",
        "{tag} · **{talent}**：掷骰前已声明并记录；机器人不改变骰子。"),
    "rt_effect_declared_none": ("no change to the dice", "不改变骰子"),
    "pp_table_head": ("🎲 **{table}** ({die}): rolled {roll} → **{entry}**", "🎲 **{table}**（{die}）：掷出 {roll} → **{entry}**"),
    "ev_pulp_detail_talent": ("{tag} · {talent}: the bot took the Luck", "{tag} · {talent}：由机器人扣除幸运"),
    # --- END lane T3 ----------------------------------------------------------------------------
    # --- BEGIN lane T4: talent fix round 2 (docs/PULP.md "Talents in play") -------------------------------------
    "pp_rt_failed_versus": ("{tag} · **{talent}**: ⚠️ **Judged against {versus}, not the skill: {number} does not meet {difficulty}. For the Keeper to apply: {text}**",
        "{tag} · **{talent}**：⚠️ **以 {versus} 而非技能判定：{number} 未达到{difficulty}。由守秘人执行：{text}**"),
    "pp_rt_met_versus": ("{tag} · **{talent}**: judged against {versus}, not the skill: {number} meets {difficulty}, so no consequence.",
        "{tag} · **{talent}**：以 {versus} 而非技能判定：{number} 达到{difficulty}，因此没有后果。"),
    "ev_rt_declared": ("{tag} · {talent}: declared before the roll: {effect}", "{tag} · {talent}：掷骰前声明：{effect}"),
    "ev_rt_against": (" (judged against {versus})", "（以 {versus} 判定）"),
    "ev_rt_keeper": ("{tag} · {talent}: the roll did not meet its required difficulty{against}; for the Keeper to apply: {text}",
        "{tag} · {talent}：本次掷骰未达到所需难度{against}；由守秘人执行：{text}"),
    "ev_rt_applied": ("{tag} · {talent}: {effect}, applied after the roll; this roll replaces roll #{old}",
        "{tag} · {talent}：{effect}，掷骰后应用；本次掷骰取代第 {old} 号掷骰"),
    # --- END lane T4 ----------------------------------------------------------------------------
    # --- BEGIN lane T5: last talent fixes (docs/PULP.md "Talents in play") ------------------------------------
    "ev_rt_replaced_by": ("{tag} · replaced by roll #{new}, which stands in its place; nothing on this roll is for the Keeper to apply",
        "{tag} · 已被第 {new} 号掷骰取代，以该掷骰为准；本次掷骰没有需要守秘人执行的事项"),
    "pp_part_failed_versus": ("{tag} · **{talent}**: ⚠️ **Judged against {versus}, not the skill: {number} does not meet {difficulty}. If you invoked {talent} and that stands: {text}**",
        "{tag} · **{talent}**：⚠️ **以 {versus} 而非技能判定：{number} 未达到{difficulty}。若你使用了 {talent} 且此结果成立：{text}**"),
    # --- END lane T5 ----------------------------------------------------------------------------
    # --- BEGIN lane Ha: a campaign chosen at creation; the cap on starting skills (docs/PULP.md "Making a character for a campaign") ---
    "ha_rules_skill_cap": ("The cap on starting skills is 0 (no cap) or a whole number from {lo} to {hi}.",
        "起始技能上限为 0（无上限）或 {lo} 到 {hi} 之间的整数。"),
    "ha_rules_cap_on": ("starting skills capped at {cap}", "起始技能上限 {cap}"),
    "ha_rules_cap_off": ("no cap on starting skills", "起始技能无上限"),
    "ha_over_cap": ("{skill} would be {total}: over {cap}, the cap on starting skills of campaign **{campaign}**. "
                    "Nothing was saved. (Lowering its points is always allowed.)",
        "{skill} 将为 {total}：超过 **{campaign}** 团的起始技能上限 {cap}。未保存任何内容。（降低其点数总是可以的。）"),
    "ha_over_cap_review": ("Over {cap}, the cap on starting skills of campaign **{campaign}**: {skills}. Lower their "
                           "points.",
        "超过 **{campaign}** 团的起始技能上限 {cap}：{skills}。请降低其点数。"),
    # lane Ha2: a list of skills over a cap (cocbot.occupations.rules.over_cap_list): at most 8 named, then a count
    "ha_list_item": ("{skill} {total}", "{skill} {total}"),
    "ha_list_join": ("{first}, {next}", "{first}、{next}"),
    "ha_list_more": ("{items} and {n} more", "{items}，另有 {n} 项"),
    "ha_list_count": ("{n} skills", "{n} 项技能"),
    "ha_join_over_cap_history": ("**{name}** has skills over the cap on starting skills ({cap}): {skills}",
        "**{name}** 有技能超过起始技能上限（{cap}）：{skills}"),
    "ha_note_ruleset": ("Made for campaign **{campaign}**, which plays {rules} and takes no investigator of another "
                        "ruleset; this investigator plays another one.",
        "为 **{campaign}** 团创建，该团使用{rules}，不接受其他规则的调查员；此调查员使用其他规则。"),
    "ha_knacks_0": ("no special knacks (this hero takes none)", "不选特殊本领（该英雄不选天赋）"),
    "ha_knacks_1": ("one special knack", "一项特殊本领"),
    "ha_knacks_2": ("two special knacks", "两项特殊本领"),
    "ha_knacks_3": ("three special knacks", "三项特殊本领"),
    "ha_knacks_4": ("four special knacks", "四项特殊本领"),
    "ha_talent_rule_0": ("This hero takes no talents.", "该英雄不选天赋。"),
    "ha_talent_rule_1": ("Choose 1 talent.", "选择 1 项天赋。"),
    # lane Ha3: a number of one in the singular (English; the Chinese is the same as the plural entry's), the Talents
    # step at number 0, and the refusal to add a talent while holding more than the number
    "ha_talent_too_many_1": ("At most {n} talent may be chosen.", "最多只能选择 {n} 项天赋。"),
    "ha_warn_talents_over_1": ("{have} pulp talent chosen; the usual number is {n}. Check with your Keeper.",
        "已选择 {have} 项低俗天赋；通常为 {n} 项。请与守秘人确认。"),
    "ha_tal_setting_campaign_1": ("This hero takes **{n}** talent at creation, as campaign **{campaign}** sets it.",
        "该英雄创建时选择 **{n}** 项天赋，由 **{campaign}** 团设定。"),
    "ha_tal_intro_0": ("**Talents** are special knacks a pulp hero has. This hero takes none at creation, so there is "
                       "nothing to choose here. A list below that still holds one of its talents stays open so that "
                       "talent can be removed.",
        "**天赋**是低俗英雄拥有的特殊本领。此英雄创建时不选天赋，因此此处无需选择。下方仍持有其天赋的列表保持可用，"
        "以便移除该天赋。"),
    "ha_talent_take_away_first": ("Nothing was saved: this hero holds more talents than its number now ({n}), so none "
                                  "can be added. Take talents away first.",
        "未保存任何内容：此英雄持有的天赋多于当前数量（{n}），因此不能添加。请先移除天赋。"),
    "ha_campaign_more_hidden": ("{n} more campaigns you may choose are not shown here (the list holds 24).",
        "另有 {n} 个可选的团未在此显示（列表最多 24 个）。"),
    "ha_created_gone": ("Campaign **{campaign}** is no longer open, so this investigator is made for no campaign.",
        "**{campaign}** 团已不再开放，因此此调查员不为任何团创建。"),
    "ha_table_random_zero": ("This hero takes no talents at creation (its number is 0), so nothing was rolled.",
        "该英雄创建时不选天赋（数量为 0），因此未掷骰。"),
    "ha_warn_ruleset": ("Campaign **{campaign}** plays {rules} and takes no investigator of another ruleset: switch "
                        "this one's ruleset (**Rules** on the sheet, or **Switch** in Pulp options) or choose another "
                        "campaign (**Campaign**) before joining.",
        "**{campaign}** 团使用{rules}，不接受其他规则的调查员：加入前请切换本调查员的规则（角色卡上的“规则”，"
        "或低俗选项中的“切换”），或选择其他团（“团”）。"),
    "ha_join_over_cap": ("**{name}** has skills over this campaign's cap on starting skills ({cap}): {skills}. "
                         "A note, not a block: check with your Keeper.",
        "**{name}** 有技能超过本团的起始技能上限（{cap}）：{skills}。仅为提示，不阻止加入：请与守秘人确认。"),
    "ha_campaign_not_choosable": ("That campaign cannot be chosen here. Pick one from the list: a campaign with a "
                                  "channel in this server, or one you are invited to or play in.",
        "此处不能选择该团。请从列表中选择：在本服务器有频道的团，或你受邀或参加的团。"),
    "ha_no_campaign": ("No campaign", "不为任何团"),
    "ha_header": ("Made for campaign {campaign} · {cap}", "为 {campaign} 团创建 · {cap}"),
    "ha_alloc_how_common_cap": ("**Other skill** picks any other skill (not Cthulhu Mythos) for personal interest "
                                "points. Max {cap} per skill with points (campaign **{campaign}**); Credit Rating "
                                "must end in the occupation's range.",
        "**其他技能**可为其他任意技能（克苏鲁神话除外）分配兴趣点数。有点数的技能最高 {cap}（**{campaign}** 团）；"
        "信誉须在职业范围内。"),
    "ha_created_for": ("Made for campaign **{campaign}**: {cap}. To change it, use **Campaign** on the sheet "
                       "editor (or in Pulp options).",
        "为 **{campaign}** 团创建：{cap}。如需更改，请使用角色卡编辑器（或低俗选项）中的“团”。"),
    "ha_created_none": ("Made for no campaign: no cap on starting skills. To make it for one, use **Campaign** on "
                        "the sheet editor (or in Pulp options).",
        "不为任何团创建：起始技能无上限。如需为某个团创建，请使用角色卡编辑器（或低俗选项）中的“团”。"),
    "ha_created_several": ("No campaign was chosen, and there are {n} campaigns you could make it for here: choose "
                           "one with **Campaign** on the sheet editor (or in Pulp options).",
        "未选择团，而此处有 {n} 个团可选：请用角色卡编辑器（或低俗选项）中的“团”选择一个。"),
    # lane Hr: /character create was given a ruleset the campaign does not take; the campaign's ruleset replaced it
    "hr_created_override": ("Campaign **{campaign}** plays {rules} and takes no investigator of another ruleset, so "
                            "this investigator uses {rules}, not {asked} as asked. For a {asked} investigator, use "
                            "`/character create` with `campaign:` No campaign, or a campaign that takes {asked}.",
        "**{campaign}** 团使用{rules}，不接受其他规则的调查员，因此此调查员使用{rules}，而非所选的{asked}。"
        "如需{asked}调查员，请使用 `/character create` 并将 `campaign:` 设为“不为任何团”，或设为接受{asked}的团。"),
    "hr_created_override_gone": ("When you used the command, campaign **{campaign}** played {rules} and took no "
                                 "investigator of another ruleset, so this investigator uses {rules}, not {asked} as "
                                 "asked. To change its ruleset, use {control}.",
        "使用命令时，**{campaign}** 团使用{rules}，不接受其他规则的调查员，因此此调查员使用{rules}，而非所选的{asked}。"
        "如需更改其规则，请使用{control}。"),
    "hr_control_rules": ("**Rules** on the sheet editor", "角色卡编辑器上的“规则”"),
    "hr_control_switch": ("**Switch to Call of Cthulhu 7e** in **Pulp options**", "低俗选项中的“切换为第七版”"),
    "ha_btn_campaign": ("Campaign", "团"),
    "ha_campaign_title": ("{name} — Campaign", "{name} — 团"),
    "ha_campaign_intro": ("The campaign this investigator is made for. Creation follows its cap on starting skills "
                          "(and, for Pulp, its number of talents) as its Keeper sets them now. Choosing a campaign "
                          "changes no ruleset.",
        "此调查员所属的团。创建时按该团守秘人当前设定的起始技能上限（低俗规则下还有天赋数量）进行。"
        "选择团不会改变规则。"),
    "ha_campaign_current": ("**Now:** {campaign} · {cap}", "**当前：**{campaign} · {cap}"),
    "ha_campaign_current_none": ("**Now:** no campaign · no cap on starting skills",
        "**当前：**不为任何团 · 起始技能无上限"),
    "ha_campaign_unlisted": ("**{campaign}** is not among the campaigns you may choose here; choosing another "
                             "replaces it.",
        "**{campaign}** 不在此处可选的团中；选择其他团将替换它。"),
    "ha_campaign_none_here": ("There is no campaign you can choose here.", "此处没有可选择的团。"),
    "ha_campaign_ph": ("Make this investigator for…", "此调查员为哪个团创建…"),
    "ha_campaign_option_desc": ("{rules} · {cap}", "{rules} · {cap}"),
    "ha_campaign_saved": ("Saved: made for campaign **{campaign}** ({cap}).", "已保存：为 **{campaign}** 团创建（{cap}）。"),
    "ha_campaign_saved_none": ("Saved: made for no campaign (no cap on starting skills).",
        "已保存：不为任何团创建（起始技能无上限）。"),
    "ha_campaign_ruleset_differs": ("Campaign **{campaign}** plays {rules}; this investigator uses {hero}. Choosing "
                                    "the campaign changed no ruleset: switch it with **Rules** on the sheet editor "
                                    "(Pulp: **Switch** in Pulp options), which clears a lot, or choose another "
                                    "campaign.",
        "**{campaign}** 团使用{rules}；此调查员使用{hero}。选择团不会改变规则：可在角色卡编辑器中用“规则”切换"
        "（低俗：低俗选项中的“切换”），这会清除许多内容；或选择其他团。"),
    "ha_options_talents_campaign": ("**Talents at creation:** {n}, set by campaign **{campaign}** (its Keeper "
                                    "decides it while this hero is made for that campaign).",
        "**创建时天赋数量：** {n}，由 **{campaign}** 团设定（此英雄为该团创建期间由其守秘人决定）。"),
    "ha_talents_ph_campaign": ("Talents at creation: {n} (set by the campaign)", "创建时天赋数量：{n}（由团设定）"),
    "ha_tal_setting_campaign": ("This hero takes **{n}** talents at creation, as campaign **{campaign}** sets it.",
        "该英雄创建时选择 **{n}** 项天赋，由 **{campaign}** 团设定。"),
    "ha_sheet_title": ("Made for", "创建所属"),
    "ha_sheet_value": ("Campaign **{campaign}**", "**{campaign}** 团"),
    "ha_sheet_value_draft": ("Campaign **{campaign}** · {cap}", "**{campaign}** 团 · {cap}"),
    # --- END lane Ha ----------------------------------------------------------------------------
    # --- BEGIN lane Tk: the Keeper picks the effect of Scary, Shadow and Handy before the roll (docs/PULP.md "Talents in play") ---
    "tk_rules_talent_pick": ("Who picks the effect of a talent with two effects must be one of: {modes}.",
        "双效果天赋的效果由谁选择，须为以下之一：{modes}。"),
    "tk_rules_pulp": ("{pulp} · {pick}", "{pulp} · {pick}"),
    "tk_rules_pick_keeper": ("two-effect talents (Scary, Shadow, Handy): the Keeper picks the effect",
        "双效果天赋（Scary、Shadow、Handy）：由守秘人选择效果"),
    "tk_rules_pick_player": ("two-effect talents (Scary, Shadow, Handy): the player picks the effect",
        "双效果天赋（Scary、Shadow、Handy）：由玩家选择效果"),
    "tk_apply_before_roll": ("{talent} is used before the roll: name it in `/check declare:` next time. Nothing changed.",
        "{talent} 须在掷骰前使用：下次请在 `/check declare:` 中写明。未作任何更改。"),
    "tk_part_declare_first": ("Not applied by the bot: it works only when named before the roll, in `/check declare:` (next time).",
        "机器人未应用：只有在掷骰前于 `/check declare:` 中写明才会生效（下次）。"),
    "tk_choice_keeper": ("{talent}: the Keeper picks the effect (before the roll)", "{talent}：由守秘人选择效果（掷骰前）"),
    "tk_request": ("🎭 {who} asks to use **{talent}** on **{skill}** ({difficulty}). A Keeper of this campaign picks its effect.",
        "🎭 {who} 请求在 **{skill}**（{difficulty}）上使用 **{talent}**。由本团的守秘人选择其效果。"),
    "tk_request_typed": ("The effect named in `declare:` is not used: in this campaign a Keeper picks it.",
        "`declare:` 中写明的效果不会采用：本团由守秘人选择。"),
    "tk_request_waiting": ("Waiting for a Keeper. Meanwhile {who} can roll without the talent or cancel.",
        "等待守秘人。在此期间 {who} 可以不用该天赋掷骰，或取消。"),
    "tk_request_picked": ("Picked by {keeper}: **{effect}**. {who} can now roll with it, roll without the talent, or cancel.",
        "{keeper} 选择了：**{effect}**。{who} 现在可以使用它掷骰、不用该天赋掷骰，或取消。"),
    "tk_btn_pick": ("Keeper: {effect}", "守秘人：{effect}"),
    "tk_btn_roll_with": ("Roll with it", "使用它掷骰"),
    "tk_btn_roll_without": ("Roll without the talent", "不用该天赋掷骰"),
    "tk_btn_cancel": ("Cancel the request", "取消请求"),
    "tk_not_keeper": ("Only a Keeper of this campaign can pick the effect.", "只有本团的守秘人可以选择效果。"),
    "tk_not_roller": ("Only the player who asked can roll or cancel this.", "只有发出请求的玩家可以掷骰或取消。"),
    "tk_closed": ("This request is closed.", "此请求已结束。"),
    "tk_cancelled": ("{who} withdrew the request to use **{talent}** on **{skill}**. Nothing was rolled.",
        "{who} 撤回了在 **{skill}** 上使用 **{talent}** 的请求。未进行掷骰。"),
    # lane Tk2: a request pinned to its campaign and investigator (Z1), one press at a time (Z2), its window (Z3), the
    # dice asked (Z5)
    "tk_request_bonus": ("Bonus dice asked for: {n}.", "要求的奖励骰：{n} 个。"),
    "tk_request_penalty": ("Penalty dice asked for: {n}.", "要求的惩罚骰：{n} 个。"),
    "tk_gone": ("{who}'s request to use **{talent}** on **{skill}** no longer applies. Nothing was rolled; a new `/check` starts afresh.",
        "{who} 在 **{skill}** 上使用 **{talent}** 的请求已不再适用。未进行掷骰；请重新使用 `/check`。"),
    "tk_gone_campaign": ("This channel is no longer the table of the campaign this request was made in, so nothing was rolled.",
        "此频道已不再是发出该请求的战役所在频道，因此未进行掷骰。"),
    "tk_gone_hero": ("The investigator this request was made for is no longer the one you play in this campaign, so nothing was rolled.",
        "该请求所针对的调查员已不再是你在本团扮演的角色，因此未进行掷骰。"),
    "tk_pick_withdrawn": ("Whoever picked the effect is no longer a Keeper of this campaign: the pick was cleared and nothing was rolled. Wait for a Keeper to pick again.",
        "选择效果的人已不再是本团的守秘人：该选择已清除，未进行掷骰。请等待守秘人重新选择。"),
    "tk_pick_changed": ("The Keeper's pick changed before your roll: nothing was rolled. The request shows the current pick.",
        "在你掷骰之前守秘人的选择已更改：未进行掷骰。请求中显示的是当前的选择。"),
    "tk_expired": ("This request has ended: it lasts {minutes} minutes from when it was posted. Nothing was rolled; a new `/check` starts afresh.",
        "此请求已结束：它自发布起持续 {minutes} 分钟。未进行掷骰；请重新使用 `/check`。"),
    "tk_failed": ("Something failed during the roll, and the roll may have been recorded: look at `/rolls`, and start a new `/check` if needed. This request is closed.",
        "掷骰时出现故障，这次检定可能已被记录：请查看 `/rolls`，如有需要请重新使用 `/check`。此请求已结束。"),
    # lane Tk5, R3: a redraw of the request failed
    "tk_redraw_failed": ("The request could not be updated, so it is closed: nothing was rolled. Start a new `/check` if needed.",
        "请求无法更新，因此已结束：未进行掷骰。如有需要请重新使用 `/check`。"),
    # --- END lane Tk ----------------------------------------------------------------------------
    # --- BEGIN lane Kv: the Keeper sees every roll in a campaign's channels (docs/CAMPAIGNS.md, "Rolls are open to the Keeper; private channels") ---
    "kv_hidden_refused": ("Rolls in **{campaign}**'s channels are open to the Keeper, so nothing was rolled. Roll again "
                          "without `hidden`; for a roll the table should not see, use your private channel with the Keeper.",
        "**{campaign}** 的频道中的掷骰对守秘人公开，因此未进行掷骰。请不带 `hidden` 重新掷骰；若不想让其他玩家看到，"
        "请在你与守秘人的私人频道中掷骰。"),
    "kv_rules_private_retired": ("Private rolls are no longer a campaign setting: the Keeper sees every roll in the "
                                 "campaign's channels. For rolls the table should not see, give each player a private "
                                 "channel with you and link it with `/keeper channel link:True`.",
        "“暗骰”已不再是团的设置：守秘人能看到团内各频道中的所有检定。若有不想让其他玩家看到的检定，请为每位玩家建立一个与你"
        "共享的私人频道，并用 `/keeper channel link:True` 将其关联到本团。"),
    # lane Kv2, Z2: a /check or an after-roll talent whose roll was stored, then reading it back failed
    "kv_roll_stored": ("The roll was made and stored, but showing it failed: look at `/rolls` to see it.",
        "这次检定已掷出并记录，但显示时出现故障：请用 `/rolls` 查看。"),
    # --- END lane Kv ----------------------------------------------------------------------------
    # --- BEGIN lane Rs1: /adjust and /keeper adjust (cocbot.campaigns.quick_adjust; docs/CAMPAIGNS.md) -------------
    "qa_head": ("📝 **{name}** ({campaign}):", "📝 **{name}**（{campaign}）："),
    "qa_line": ("{field} {old} → {new} of {max} ({diff})", "{field} {old} → {new}，上限 {max}（{diff}）"),
    "qa_stopped": (" · {asked} asked, stopped at {limit}", " · 要求 {asked}，止于 {limit}"),
    "qa_san_insanity": ("🧠 {loss} Sanity lost at once (5 or more): the investigator makes an INT roll. On a success they "
                        "are temporarily insane, for 1D10 hours; on a failure they are not. Keeper Rulebook p. 155.",
                        "🧠 一次失去 {loss} 点理智（5 点或以上）：调查员进行一次智力（INT）检定。成功则陷入临时性疯狂，"
                        "持续 1D10 小时；失败则不会。守秘人规则书第 155 页。"),
    "qa_nothing": ("Nothing was changed: give hp, mp, san or luck as `7`, `+2` or `-3`, with a value that differs "
                   "from the current one.",
                   "未作任何更改：请为 hp、mp、san 或 luck 填写 `7`、`+2` 或 `-3` 这样的值，且须与当前数值不同。"),
    "qa_no_campaign": ("`/adjust` changes your investigator in a campaign, from one of that campaign's channels. No "
                       "campaign plays here: an investigator in no campaign changes its values in the sheet editor "
                       "(`/character edit`, then HP·MP·SAN).",
                       "`/adjust` 用于在团的频道中更改你在该团中的调查员。此处没有团：不在团中的调查员请在角色卡编辑器中"
                       "更改数值（`/character edit`，然后点 HP·MP·SAN）。"),
    "qa_use_keeper": ("You are a Keeper of this campaign: change an investigator's values with `/keeper adjust`.",
                      "你是本团的守秘人：请用 `/keeper adjust` 更改调查员的数值。"),
    "qa_not_participant": ("You have no investigator playing in this channel's campaign, so there is nothing to change. "
                           "To play, ask the Keeper for an invite, then use `/campaign join`.",
                           "你在本频道的团中没有正在参与的调查员，因此没有可更改的数值。想参与的话，请向守秘人索取邀请，"
                           "然后使用 `/campaign join`。"),
    "qa_no_such_investigator": ("No investigator called \"{name}\" is playing in this campaign. Pick one from the list.",
                                "本团中没有名为“{name}”的正在参与的调查员。请从列表中选择。"),
    # --- END lane Rs1 ---------------------------------------------------------------------------
    # --- BEGIN lane Un-c: campaign membership told to both sides; small fixes -------------------------------
    "un_check_outsider": ("ℹ️ **{name}** is not in **{campaign}**, so this is not a campaign roll. To play in it, use "
                          "`/campaign join`.",
                          "ℹ️ **{name}** 不在 **{campaign}** 中，因此这不是团内检定。想参与的话，请使用 `/campaign join`。"),
    "un_check_pending": ("ℹ️ **{name}** is not in **{campaign}** yet: the request to join is waiting for the Keeper.",
                         "ℹ️ **{name}** 尚未加入 **{campaign}**：加入申请正在等待守秘人处理。"),
    "un_check_outsider_was": ("ℹ️ **{name}** was not in **{campaign}** when this was rolled, so it is not a campaign roll.",
                              "ℹ️ 掷骰时 **{name}** 不在 **{campaign}** 中，因此这不是团内检定。"),
    "un_request_changed": ("The request changed since you opened it. Open it again.",
                           "你打开后该申请已更改。请重新打开。"),
    "un_join_other_campaign_unnamed": ("{name} already plays in another campaign. They must leave it first.",
                                       "{name} 已在另一个团中游玩，需先离开该团。"),
    "un_post_invited": ("✉️ {keeper} invited {user} to **{campaign}**. Join with `/campaign join`.",
                        "✉️ {keeper} 邀请 {user} 加入 **{campaign}**。请用 `/campaign join` 加入。"),
    "un_post_requested": ("⏳ {user} asks to join **{campaign}** with **{name}**. {keeper}: review it in `/keeper panel`.",
                          "⏳ {user} 申请以 **{name}** 加入 **{campaign}**。{keeper}：请在 `/keeper panel` 中审核。"),
    "un_post_joined": ("✅ **{name}** ({user}) joined **{campaign}**. {keeper}",
                       "✅ **{name}**（{user}）已加入 **{campaign}**。{keeper}"),
    "un_post_approved": ("✅ {user}: **{name}** joined **{campaign}**; the request was approved.",
                         "✅ {user}：**{name}** 已加入 **{campaign}**，申请已获批准。"),
    "un_post_denied": ("{user}: the request to join **{campaign}** with **{name}** was denied.",
                       "{user}：以 **{name}** 加入 **{campaign}** 的申请被拒绝。"),
    "un_post_removed": ("{user} was removed from **{campaign}**{name}.", "{user} 已被移出 **{campaign}**{name}。"),
    "un_post_removed_name": (" (**{name}** no longer plays in it)", "（**{name}** 不再参与该团）"),
    "un_post_left": ("**{name}** ({user}) left **{campaign}**. {keeper}", "**{name}**（{user}）已退出 **{campaign}**。{keeper}"),
    "un_post_left_none": ("{user} left **{campaign}**. {keeper}", "{user} 已退出 **{campaign}**。{keeper}"),
    "un_not_notified": ("⚠️ Done, but the bot could not post it in the campaign's channel, so the other side was not "
                        "told.",
                        "⚠️ 已完成，但机器人无法在该团的频道中发布消息，因此对方未收到通知。"),
    "un_post_adjust": ("📝 {keeper} changed **{name}** ({campaign}): {changes}{reason}",
                       "📝 {keeper} 更改了 **{name}**（{campaign}）：{changes}{reason}"),
    "un_post_condition_add": ("🏷️ {keeper}: **{name}** ({campaign}) now has the condition `{label}`{reason}",
                              "🏷️ {keeper}：**{name}**（{campaign}）获得状态 `{label}`{reason}"),
    "un_post_condition_remove": ("🏷️ {keeper}: **{name}** ({campaign}) no longer has the condition `{label}`.",
                                 "🏷️ {keeper}：**{name}**（{campaign}）不再有状态 `{label}`。"),
    "un_post_revert": ("↩️ {keeper} reverted a change to **{name}** ({campaign}): {what}",
                       "↩️ {keeper} 撤销了对 **{name}**（{campaign}）的一项更改：{what}"),
    "un_at_max": ("{field} {value} of {max}: already at the maximum ({asked} asked)",
                  "{field} {value}，上限 {max}：已在上限（要求 {asked}）"),
    "un_at_zero": ("{field} already at 0 ({asked} asked)", "{field} 已为 0（要求 {asked}）"),
    "un_btn_adjust_here": ("Use /adjust here", "在此用 /adjust"),
    "un_name_shared": ("Several investigators called \"{name}\" play in this campaign: {list}. Pick one from the list.",
                       "本团中有多名名为“{name}”的调查员：{list}。请从列表中选择。"),
    "un_no_investigator_named": ("You have no investigator named \"{name}\".", "你没有名为“{name}”的调查员。"),
    # --- END lane Un-c ---------------------------------------------------------------------------
    # --- BEGIN lane Rs3: a Sanity roll's loss from the Keeper (cocbot.campaigns.sanity_loss; docs/ROLLS.md) ---------
    "rs3_btn_loss": ("Sanity loss", "理智损失"),
    "rs3_btn_reduce": ("Reduce with Luck", "用幸运减少"),
    "rs3_keeper_only": ("Only this campaign's Keepers can enter a Sanity loss.",
                        "只有本团的守秘人可以填写理智损失。"),
    "rs3_modal_title": ("Sanity loss: {name}", "理智损失：{name}"),
    "rs3_field": ("Loss: 3, 1D6, 1D4+1, or 0/1D6", "损失：3、1D6、1D4+1 或 0/1D6"),
    "rs3_invalid": ("Enter the loss as a number or dice, like `3`, `1D6` or `1D4+1`, or as the scenario writes it, "
                    "success/failure, like `0/1D6`. At most 10 dice of up to 100 sides on each side.",
                    "请以数字或骰子填写损失，例如 `3`、`1D6` 或 `1D4+1`；也可按剧本写法“成功/失败”填写，例如 `0/1D6`。"
                    "每一边最多 10 颗骰子，每颗最多 100 面。"),
    "rs3_head": ("🧠 **{name}** ({campaign}): Sanity loss for roll #{roll}, {result}.",
                 "🧠 **{name}**（{campaign}）：第 #{roll} 次检定的理智损失，{result}。"),
    "rs3_result_success": ("a success", "成功"),
    "rs3_result_failure": ("a failure", "失败"),
    "rs3_result_fumble": ("a fumble", "大失败"),
    "rs3_rolled": ("🎲 {side} → {dice} = **{loss}**", "🎲 {side} → {dice} = **{loss}**"),
    "rs3_fumble_max": ("🎲 A fumble takes the most the dice can give: {side} = **{loss}**",
                       "🎲 大失败取骰子的最大值：{side} = **{loss}**"),
    "rs3_fixed": ("Loss: **{loss}**", "损失：**{loss}**"),
    "rs3_nothing": ("No Sanity lost: nothing was changed.", "没有失去理智：未作任何更改。"),
    "rs3_involuntary": ("😱 A failed Sanity roll: the investigator loses self-control for a moment. Keeper, choose an "
                        "involuntary action. Keeper Rulebook p. 154.",
                        "😱 理智检定失败：调查员一时失去自制。守秘人，请为其选择一个不由自主的行动。守秘人规则书第 154 页。"),
    "rs3_already": ("This roll's Sanity loss has already been entered; nothing was changed:",
                    "此次检定的理智损失已经填写过，未作任何更改："),
    "rs3_expired": ("This button works for 30 minutes after the roll. Use `/keeper adjust` instead.",
                    "此按钮仅在检定后 30 分钟内有效。请改用 `/keeper adjust`。"),
    "rs3_left": ("{name} no longer plays in this campaign: nothing was changed.",
                 "{name} 已不在本团中：未作任何更改。"),
    "rs3_replaced": ("A talent replaced this roll with roll #{id}: use the button on that one.",
                     "天赋已用第 #{id} 次检定取代了这次检定：请使用那次检定上的按钮。"),
    "rs3_reduced": ("🍀 **{name}** spent {cost} Luck (Luck {before} → {after}): the loss is **{final}** instead of {loss}.",
                    "🍀 **{name}** 花费 {cost} 点幸运（幸运 {before} → {after}）：损失由 {loss} 减为 **{final}**。"),
    "rs3_reduce_not_yours": ("Only {name}'s player can reduce this loss.", "只有 {name} 的玩家可以减少这次损失。"),
    "rs3_reduce_expired": ("The 30 minutes to reduce this loss with Luck have passed.",
                           "用幸运减少这次损失的 30 分钟时限已过。"),
    "rs3_reduce_done_already": ("This loss has already been reduced; nothing was changed:",
                                "这次损失已经减少过，未作任何更改："),
    "rs3_reduce_done": ("✅ Done: the result message is updated.", "✅ 已完成：结果消息已更新。"),
    "rs3_resilient_title": ("Resilient", "坚韧"),
    "rs3_resilient_field": ("Resilient: extra Luck, 1 per point (0-{max})", "坚韧：额外幸运，每点 1 点（0-{max}）"),
    "rs3_resilient_invalid": ("Enter a whole number from 0 to {max}, and yes or no for halving.",
                              "请填写 0 到 {max} 之间的整数，减半一栏填写 是 或 否。"),
    "rs3_san_back": ("{tag} · The loss was taken already; the bot gives back what this removes: SAN {old} → {new}.",
                     "{tag} · 损失已扣除；机器人归还此次减少的部分：理智 {old} → {new}。"),
    "rs3_unlinked": ("This roll's channel is no longer one of the campaign's: nothing was changed. Use `/keeper adjust`.",
                     "此检定所在频道已不属于本团：未作任何更改。请使用 `/keeper adjust`。"),
    "rs3_reduce_reverted": ("The Keeper has reverted this loss, so there is nothing to reduce: no Luck was spent.",
                            "守秘人已撤销这次损失，没有可减少的部分：未花费幸运。"),
    "rs3_resilient_field_halve": ("Resilient points (0-{half} halved, 0-{max} not)", "坚韧点数（减半时 0-{half}，不减半 0-{max}）"),
    "rs3_halve_field": ("Halve the loss first? yes or no", "先将损失减半？是 或 否"),
    "rs3_halve_yes": ("yes", "是"),
    # --- END lane Rs3 ----------------------------------------------------------------------------
    # --- lane Rd: /roll's sums of terms --------------------------------------------------------
    "rd_invalid": ("Invalid dice expression. Join dice, whole numbers and `db` with + or -, like `d20`, `2d6+1`, "
                   "`1d3+1d4` or `1d8+db`.",
                   "无效的骰子表达式。请用 + 或 - 连接骰子、整数和 `db`，例如 `d20`、`2d6+1`、`1d3+1d4` 或 `1d8+db`。"),
    "rd_limits": ("At most {terms} terms and {dice} dice in one roll, dice of up to {sides} sides, numbers up to {number}.",
                  "一次掷骰最多 {terms} 项、共 {dice} 颗骰子，骰子最多 {sides} 面，数字最大 {number}。"),
    "rd_no_investigator": ("`db` is your investigator's damage bonus, and you have no active investigator here, so "
                           "nothing was rolled. Pick one with `/character select`.",
                           "`db` 是你的调查员的伤害加值，而你在此处没有使用中的调查员，因此未进行掷骰。"
                           "请用 `/character select` 选择一位。"),
    "rd_no_str_siz": ("**{name}** has no STR or SIZ yet, so there is no damage bonus to roll: nothing was rolled.",
                      "**{name}** 尚未填写力量或体型，没有可掷的伤害加值，因此未进行掷骰。"),
    "rd_db": ("DB", "伤害加值"),
    "rd_result": ("🎲 `{expr}` → {terms} = **{total}**", "🎲 `{expr}` → {terms} = **{total}**"),
    # --- END lane Rd -----------------------------------------------------------------------------
    # --- BEGIN lane Pp: pushing a failed roll (cocbot/rolls/push.py; docs/ROLLS.md "Pushed rolls") -------------------
    "push_button": ("Push", "孤注一掷"),
    "push_modal_title": ("Push roll #{id}", "孤注一掷：第 #{id} 号检定"),
    "push_field": ("What does the investigator do to push it?", "调查员做了什么来孤注一掷？"),
    "push_not_yours": ("Only the player who rolled it can push this roll.", "只有掷出这次检定的玩家可以孤注一掷。"),
    "push_not_kind": ("Only a skill or characteristic check can be pushed (not Luck or Sanity).",
                      "只有技能或属性检定可以孤注一掷（幸运和理智检定不行）。"),
    "push_not_pushed": ("A pushed roll cannot be pushed again.", "孤注一掷的检定不能再次孤注一掷。"),
    "push_already": ("This roll has already been pushed: the result is roll #{id} (`/rolls roll:{id}`).",
                     "这次检定已经孤注一掷过了：结果见第 #{id} 号检定（`/rolls roll:{id}`）。"),
    "push_replaced": ("This roll was replaced by roll #{id}; push that one instead.",
                      "这次检定已被第 #{id} 号检定取代；请对那次检定孤注一掷。"),
    "push_not_failed": ("Only a failed roll can be pushed.", "只有失败的检定才能孤注一掷。"),
    "push_not_fumble": ("A fumble takes effect at once and cannot be pushed.", "大失败立即生效，不能孤注一掷。"),
    "push_not_luck": ("A roll that took Luck cannot be pushed.", "消耗过幸运的检定不能孤注一掷。"),
    "push_expired": ("A roll can be pushed only within 30 minutes of rolling it.", "检定只能在掷出后 30 分钟内孤注一掷。"),
    "push_line_needed": ("Say what the investigator does to push the roll.", "请写明调查员做了什么来孤注一掷。"),
    "push_post": ("💪 **{who}** pushes roll #{id}:", "💪 **{who}** 对第 #{id} 号检定孤注一掷："),
    "push_not_latest": ("Only the latest roll with this investigator can be pushed.", "只有该调查员最近的一次检定可以孤注一掷。"),
    "push_not_combat": ("A combat roll (Fighting, Firearms, Dodge) cannot be pushed.", "战斗检定（格斗、射击、闪避）不能孤注一掷。"),
    "push_pushed_line": ("💪 Pushed roll: the second and last attempt after roll #{id}. No Luck can be spent on it.",
                         "💪 孤注一掷：第 #{id} 号检定之后的第二次、也是最后一次尝试。不能对它消耗幸运。"),
    "push_failed_keeper": ("⚠️ Keeper: a pushed roll has failed. The consequence is yours to make worse.",
                           "⚠️ 守秘人：孤注一掷失败了。由你决定更严重的后果。"),
    "push_first_line": ("💪 Pushed: the second attempt is roll #{id}.", "💪 已孤注一掷：第二次尝试是第 #{id} 号检定。"),
    "rolls_pushed_tag": ("pushed from #{id}", "由 #{id} 孤注一掷"),
    "rolls_pushed_by_tag": ("pushed as #{id}", "已孤注一掷为 #{id}"),
    # --- END lane Pp ---------------------------------------------------------------------------------------------
    # --- lane Po: opposed rolls (docs/ROLLS.md, "Opposed rolls") ---------------------------------------------------
    "po_button": ("Roll against", "对抗"),
    "po_started": ("⚔️ Opposed roll: anyone else can press **Roll against** within 30 minutes to roll the other side.",
                   "⚔️ 对抗检定：其他任何人可在 30 分钟内按 **对抗** 掷另一方。"),
    "po_no_luck_line": ("No Luck spending and no talent buttons on either side of an opposed roll (this bot's first version).",
                        "对抗检定的双方都不能消耗幸运，也没有天赋按钮（本机器人的第一版）。"),
    "po_answered_line": ("⚔️ Answered by roll #{id}.", "⚔️ 已由第 #{id} 号检定对抗。"),
    "po_options": ("An opposed roll sets no difficulty and cannot be hidden or carry a declared talent: leave those options out.",
                   "对抗检定不设难度，不能隐藏，也不能宣告天赋：请不要使用这些选项。"),
    "po_no_luck": ("An opposed roll takes no Luck in this bot.", "本机器人中对抗检定不能消耗幸运。"),
    "po_no_push": ("An opposed roll cannot be pushed.", "对抗检定不能孤注一掷。"),
    "po_own": ("You started this opposed roll: someone else rolls the other side.",
               "这次对抗检定是你发起的：由其他人掷另一方。"),
    "po_expired": ("An opposed roll can be answered only within 30 minutes of starting it.",
                   "对抗检定只能在发起后 30 分钟内应对。"),
    "po_not_found": ("No such opposed roll.", "找不到这次对抗检定。"),
    "po_number_keeper": ("In a campaign's channel only a Keeper answers with a number (a non-player character's value); "
                         "a player answers with their investigator's skill or characteristic.",
                         "在团的频道中，只有守秘人可以用数值（非玩家角色的数值）应对；玩家须用自己调查员的技能或属性。"),
    "po_bp_invalid": ("Bonus or penalty dice: a whole number from -{n} to {n}.", "奖励骰或惩罚骰：-{n} 到 {n} 之间的整数。"),
    "po_modal_title": ("Roll against #{id}", "对抗第 #{id} 号检定"),
    "po_field_subject": ("Skill, characteristic, or a number (NPC)", "技能、属性，或数值（非玩家角色）"),
    "po_field_dice": ("Bonus (+) or penalty (-) dice", "奖励骰（+）或惩罚骰（-）"),
    "po_header": ("⚔️ Opposed roll #{a} against roll #{b}", "⚔️ 对抗检定：第 #{a} 号对第 #{b} 号"),
    "po_side": ("**{who}**: {subject} {value}, rolled {dice} → **{level}** (roll #{id})",
                "**{who}**：{subject} {value}，掷出 {dice} → **{level}**（第 #{id} 号检定）"),
    "po_npc": ("{name} (non-player character)", "{name}（非玩家角色）"),
    "po_value": ("Value", "数值"),
    "po_dice_bonus": ("{chosen} (bonus {n}: {all})", "{chosen}（奖励骰 {n}：{all}）"),
    "po_dice_penalty": ("{chosen} (penalty {n}: {all})", "{chosen}（惩罚骰 {n}：{all}）"),
    "po_win_level": ("🏆 **{who}** wins: {won} beats {lost}.", "🏆 **{who}** 胜出：{won} 胜过 {lost}。"),
    "po_win_value": ("🏆 **{who}** wins: both {level}, and the higher value wins ({won} against {lost}).",
                     "🏆 **{who}** 胜出：双方都是{level}，数值较高者胜（{won} 对 {lost}）。"),
    "po_win_value_mixed": ("🏆 **{who}** wins: {wlevel} and {llevel} count alike, and the higher value wins ({won} against {lost}).",
                           "🏆 **{who}** 胜出：{wlevel}与{llevel}同级，数值较高者胜（{won} 对 {lost}）。"),
    "po_impasse_mixed": ("⚖️ Impasse: {level} and {other} count alike, with the same value ({value}). Call it a stalemate, or both roll again.",
                         "⚖️ 僵持：{level}与{other}同级，且数值相同（{value}）。可判定僵持，或双方重掷。"),
    "po_needs_investigator": ("To answer with a skill or characteristic you need an investigator here; a Keeper can answer with a number.",
                              "要用技能或属性应对，你需要在此处有调查员；守秘人可以用数值应对。"),
    "po_not_kind": ("An opposed roll cannot be a Sanity or Luck check.", "对抗检定不能是理智或幸运检定。"),
    "po_impasse": ("⚖️ Impasse: both {level} with the same value ({value}). Call it a stalemate, or both roll again.",
                   "⚖️ 僵持：双方都是{level}且数值相同（{value}）。可判定僵持，或双方重掷。"),
    "po_already": ("This opposed roll has already been answered:", "这次对抗检定已经有人应对了："),
    "rolls_opposed_tag": ("opposed, not answered", "对抗，未应对"),
    "rolls_opposed_by_tag": ("opposed, answered by #{id}", "对抗，由 #{id} 应对"),
    "rolls_opposes_tag": ("opposes #{id}", "对抗 #{id}"),
    # --- END lane Po -----------------------------------------------------------------------------------------------
    # --- lane B1: the rest of the sheet (story, gear, weapons, money; cocbot.characters.sheet_rest) ---------------
    "b1_too_long": ("{what} must be at most {max} characters.", "{what}最多 {max} 个字符。"),
    "b1_bad_url": ("The portrait must be a link to an image starting with https:// (at most {max} characters, no spaces). "
                   "The bot keeps only the link, never the image.",
                   "肖像须为以 https:// 开头的图片链接（最多 {max} 个字符，不含空格）。机器人只保存链接，不保存图片。"),
    "b1_weapon_tail": ("Write these as `attacks / ammo / malfunction`, e.g. `1 / 6 / 100`; parts may be left out from the end.",
                       "请写成 `次数 / 弹药 / 故障值`，例如 `1 / 6 / 100`；可从末尾省略。"),
    "b1_weapon_name_needed": ("Give the weapon a name.", "请填写武器名称。"),
    "b1_weapon_skill": ("`{text}` is not a skill this investigator has. Name the skill the weapon uses, e.g. Handgun or Brawl.",
                        "`{text}` 不是该调查员可用的技能。请填写武器所用的技能，例如 手枪 或 斗殴。"),
    "b1_weapons_full": ("A sheet holds at most {max} weapons: remove one first.", "一张角色卡最多记录 {max} 件武器：请先移除一件。"),
    "b1_malf_range": ("Malfunction must be a number from 1 to 100 (`{text}` given).", "故障值须为 1 到 100 的数字（填写的是 `{text}`）。"),
    "b1_weapon_gone": ("That weapon is no longer on the sheet.", "该武器已不在角色卡上。"),
    "b1_box_description": ("Personal description", "个人描述"),
    "b1_box_ideology": ("Ideology and beliefs", "思想与信念"),
    "b1_box_people": ("Significant people", "重要之人"),
    "b1_box_locations": ("Meaningful locations", "意义非凡之地"),
    "b1_box_possessions": ("Treasured possessions", "珍视之物"),
    "b1_box_traits": ("Traits", "特质"),
    "b1_box_injuries": ("Injuries and scars", "伤口与疤痕"),
    "b1_box_phobias": ("Phobias and manias", "恐惧症与躁狂症"),
    "b1_box_tomes": ("Tomes, spells and artifacts", "典籍、法术与神器"),
    "b1_box_encounters": ("Strange entities met", "遭遇的奇异存在"),
    "b1_story": ("My story", "我的故事"),
    "b1_gear": ("Gear and possessions", "装备与随身物品"),
    "b1_pronouns": ("Pronouns", "代词"),
    "b1_cash": ("Cash", "现金"),
    "b1_assets": ("Assets", "资产"),
    "b1_w_name": ("Weapon name", "武器名称"),
    "b1_w_damage_what": ("Damage", "伤害"),
    "b1_w_attacks_what": ("Attacks", "攻击次数"),
    "b1_w_range_what": ("Range", "射程"),
    "b1_w_ammo_what": ("Ammo", "弹药"),
    "b1_w_damage": ("Damage {v}", "伤害 {v}"),
    "b1_w_range": ("Range {v}", "射程 {v}"),
    "b1_w_attacks": ("Attacks {v}", "次数 {v}"),
    "b1_w_ammo": ("Ammo {v}", "弹药 {v}"),
    "b1_w_malf": ("Malf. {v}", "故障 {v}"),
    "b1_from_cr": ("{amount} (from Credit Rating)", "{amount}（按信誉计算）"),
    "b1_money_none": ("none", "无"),
    "b1_money_value": ("Spending level: {spending}\nCash: {cash}\nAssets: {assets}",
                       "消费水平：{spending}\n现金：{cash}\n资产：{assets}"),
    "b1_money_title": ("Money (Credit Rating {cr})", "资金（信誉 {cr}）"),
    "b1_weapons_title": ("Weapons ({n})", "武器（{n}）"),
    "b1_weapons_more": ("… and {n} more on the Story & gear page", "……另有 {n} 件，见“故事与装备”页"),
    "b1_weapons_more_title": ("Weapons (continued)", "武器（续）"),
    "b1_weapons_none": ("None yet.", "暂无。"),
    "b1_fellows_title": ("Fellow investigators", "同伴调查员"),
    "b1_fellows_line": ("**{campaign}**: {who}", "**{campaign}**：{who}"),
    "b1_fellows_none": ("no one else yet", "暂无他人"),
    "b1_backstory_desc": ("{n} of 10 boxes filled.", "已填写 {n}/10 项。"),
    "b1_page_title_backstory": ("{name} — Backstory", "{name} — 背景故事"),
    "b1_page_title_story": ("{name} — Story & gear", "{name} — 故事与装备"),
    "b1_weapons_page_title": ("{name} — Weapons", "{name} — 武器"),
    "b1_pages_footer": ("Investigator #{id}", "调查员 #{id}"),
    "b1_story_none": ("No story written yet.", "尚未撰写故事。"),
    "b1_pronouns_line": ("Pronouns: {v}", "代词：{v}"),
    "b1_portrait_line": ("Portrait: shown as the sheet's picture", "肖像：显示为角色卡的图片"),
    "b1_look_title": ("Pronouns and portrait", "代词与肖像"),
    "b1_gear_none": ("Nothing listed yet.", "尚未列出。"),
    "b1_more_title": ("More", "更多"),
    "b1_more_pages": ("No room left on this page: see the Backstory and Story & gear pages.",
                      "本页已满：请查看“背景故事”和“故事与装备”页。"),
    "b1_cut": ("… (more than fits here)", "……（超出本页容量）"),
    "b1_btn_sheet": ("Sheet", "角色卡"),
    "b1_btn_backstory": ("Backstory", "背景故事"),
    "b1_btn_story": ("Story & gear", "故事与装备"),
    "b1_btn_form_0": ("Who they are", "人物"),
    "b1_btn_form_1": ("Places & things", "地点与物品"),
    "b1_btn_form_2": ("Scars & fears", "伤疤与恐惧"),
    "b1_btn_form_3": ("The Mythos", "神话接触"),
    "b1_btn_my_story": ("My story", "我的故事"),
    "b1_btn_gear": ("Gear", "装备"),
    "b1_btn_weapons": ("Weapons", "武器"),
    "b1_btn_look": ("Portrait & pronouns", "肖像与代词"),
    "b1_btn_money": ("Money", "资金"),
    "b1_btn_add_weapon": ("Add weapon", "添加武器"),
    "b1_btn_edit": ("Edit", "编辑"),
    "b1_btn_remove": ("Remove", "移除"),
    "b1_btn_back": ("Back", "返回"),
    "b1_pick_weapon": ("Pick a weapon to edit or remove", "选择要编辑或移除的武器"),
    "b1_weapons_hint": ("Add a weapon, or pick one to edit or remove. Each shows its skill's value with half and fifth.",
                        "添加武器，或选择一件进行编辑或移除。每件武器显示其技能值及其一半和五分之一。"),
    "b1_form_backstory": ("Backstory — {name}", "背景故事 — {name}"),
    "b1_form_story": ("My story — {name}", "我的故事 — {name}"),
    "b1_form_gear": ("Gear — {name}", "装备 — {name}"),
    "b1_form_look": ("Portrait & pronouns — {name}", "肖像与代词 — {name}"),
    "b1_form_money": ("Money — {name}", "资金 — {name}"),
    "b1_form_weapon": ("Weapon — {name}", "武器 — {name}"),
    "b1_portrait_label": ("Portrait image link (https://…)", "肖像图片链接（https://…）"),
    "b1_cash_label": ("Cash (blank = from Credit Rating)", "现金（留空＝按信誉计算）"),
    "b1_assets_label": ("Assets (blank = from Credit Rating)", "资产（留空＝按信誉计算）"),
    "b1_w_skill_label": ("Skill it uses", "所用技能"),
    "b1_w_skill_ph": ("e.g. Handgun or Brawl", "例如 手枪 或 斗殴"),
    "b1_w_damage_ph": ("e.g. 1D10 or 1D3+DB", "例如 1D10 或 1D3+DB"),
    "b1_w_tail_label": ("Attacks / ammo / malfunction", "次数 / 弹药 / 故障值"),
    "b1_w_tail_ph": ("e.g. 1 / 6 / 100", "例如 1 / 6 / 100"),
    # --- END lane B1 -----------------------------------------------------------------------------------------------
    # --- lane Ks: the Keeper sees a participant's sheet and rolls a concealed check ----------------------------------
    "kp_btn_sheet": ("Sheet", "角色卡"),
    "ks_sheet_private": ("Only you see this sheet; it cannot be changed from here.",
                         "只有你能看到这张角色卡；此处不能修改。"),
    "ks_subject_needed": ("A concealed check uses **{name}**'s values: name a skill or a characteristic, not a number.",
                          "暗中检定使用 **{name}** 的数值：请填写技能或属性，而非数字。"),
    "ks_concealed_line": ("🕶️ Concealed check for **{name}**: only you see it, and the player is not told. "
                          "**Post it** shows it in the campaign's channel.",
                          "🕶️ 为 **{name}** 进行的暗中检定：只有你能看到，玩家不会收到通知。"
                          "按 **公开结果** 会在该团的频道中显示。"),
    "ks_posted_line": ("🕶️ Rolled by the Keeper {keeper} for **{name}**, out of the player's sight until now.",
                       "🕶️ 守秘人 {keeper} 为 **{name}** 暗中掷出，现在公开。"),
    "ks_btn_post": ("Post it", "公开结果"),
    "ks_posted_done": ("Posted in the campaign's channel.", "已在该团的频道中公开。"),
    "ks_already_posted": ("This concealed check has already been posted.", "这次暗中检定已经公开过了。"),
    "ks_history": ("#{id} {what} {target} ({difficulty}): {natural} {level}", "#{id} {what} {target}（{difficulty}）：{natural} {level}"),
    "ks_not_posted": ("Could not post it in the campaign's channel (no linked channel, or the bot cannot post there). Nothing was recorded; press Post it again once that is fixed.",
                      "无法在该团的频道中公开（没有关联频道，或机器人无法在那里发言）。未作记录；解决后可再次点击“公开结果”。"),
    "ct_target_range": ("Target must be between {lo} and {hi}.", "目标值必须在 {lo} 到 {hi} 之间。"),
    "ct_unknown": ("Unknown skill or characteristic: `{text}`.", "未知的技能或属性：`{text}`。"),
    "sheet_skills_more": ("Trained skills (continued)", "已训练技能（续）"),
    "ev_concealed_roll": ("concealed check: {new}", "暗中检定：{new}"),
    "ev_concealed_post": ("concealed check posted: {new}", "暗中检定已公开：{new}"),
    # --- END lane Ks -----------------------------------------------------------------------------------------------
    # --- lane Hc: a talent asks for what it needs when it is taken (docs/PULP.md "Talent choices") ------------------
    "hc_no_choice": ("**{talent}** takes no choice.", "**{talent}** 无需选择。"),
    "hc_choice_not_offered": ("That is not one of the choices **{talent}** offers.", "这不是 **{talent}** 可选的选项。"),
    "hc_choice_text_bad": ("Write the choice on one line, at most {n} characters, without backticks.",
                           "请在一行内写下选择，最多 {n} 个字符，不要使用反引号。"),
    "ev_pulp_talent_choice": ("talent choice: {old} → {new}", "天赋选择：{old} → {new}"),
    "hc_prompt": ("**{talent}** needs a choice: {what}", "**{talent}** 需要选择：{what}"),
    "hc_what_skill": ("pick the skill it is for.", "选择它对应的技能。"),
    "hc_what_lore": ("name the Lore it knows (pick one, or type another).", "命名其掌握的学识（选择一项，或输入其他）。"),
    "hc_what_text": ("say what it is, in a few words.", "用几个字说明它是什么。"),
    "hc_ph_pick": ("Choose…", "选择…"),
    "hc_btn_type": ("Type it…", "输入…"),
    "hc_modal_label": ("Your choice", "你的选择"),
    "hc_text_ph": ("e.g. a pocket ray gun; a dog called Rex", "例如：口袋射线枪；一只叫雷克斯的狗"),
    "hc_set": ("**{name}**: {talent}.", "**{name}**：{talent}。"),
    "hc_changed": ("**{name}**: {talent} (was {old}).", "**{name}**：{talent}（原为 {old}）。"),
    "hc_choose_ph": ("Choose or change a talent's choice…", "选择或更改天赋的选项…"),
    "hc_opt_missing": ("Not chosen yet", "尚未选择"),
    "hc_opt_current": ("Now: {value}", "当前：{value}"),
    "hc_missing_mark": ("choice not made yet", "尚未选择"),
    "hc_btn_choices": ("Talent choices…", "天赋选项…"),
    # --- END lane Hc -----------------------------------------------------------------------------------------------
    # --- lane B3: improvement ticks, the development phase, sheet edits in the history --------------------------------
    "b3_rules_improvement": ("Which rolls offer an improvement tick must be one of: {modes}.",
                             "提供成长标记的检定必须是以下之一：{modes}。"),
    "b3_rules_failure": ("improvement ticks on failed skill rolls (house rule)", "技能检定失败时获得成长标记（房规）"),
    "b3_improvement_house": ("not earned — this campaign ticks failed skill rolls (house rule)",
                             "未获得 — 本团在技能检定失败时标记（房规）"),
    "b3_btn_tick": ("Tick {skill}", "标记 {skill}"),
    "b3_ticked_line": ("📈 **{skill}** is ticked for improvement (rolled in the development phase).",
                       "📈 **{skill}** 已标记成长（在成长阶段掷骰）。"),
    "b3_tick_already": ("{skill} is already ticked.", "{skill} 已经标记过了。"),
    "b3_tick_not_yours": ("Only the player who rolled can tick this skill.", "只有掷骰的玩家可以标记此技能。"),
    "b3_tick_not_earned": ("This roll does not earn an improvement tick.", "这次掷骰不获得成长标记。"),
    "b3_tick_expired": ("The tick is no longer offered on this roll (30 minutes have passed). Tick it by hand with `/character tick`.",
                        "这次掷骰已不再提供标记（已过 30 分钟）。可用 `/character tick` 手动标记。"),
    "b3_tick_unknown": ("Unknown skill: {skill}.", "未知技能：{skill}。"),
    "b3_tick_never": ("{skill} never earns an improvement tick.", "{skill} 永远不会获得成长标记。"),
    "b3_not_finished": ("**{name}** is not finished yet: ticks and the development phase are for finished investigators.",
                        "**{name}** 尚未完成：成长标记和成长阶段只适用于已完成的调查员。"),
    "b3_tick_set": ("📈 **{name}**: {skill} ticked for improvement.", "📈 **{name}**：{skill} 已标记成长。"),
    "b3_tick_cleared": ("**{name}**: the tick on {skill} is cleared.", "**{name}**：{skill} 的成长标记已清除。"),
    "b3_tick_unchanged_on": ("**{name}**: {skill} was already ticked.", "**{name}**：{skill} 已经标记过了。"),
    "b3_tick_unchanged_off": ("**{name}**: {skill} was not ticked.", "**{name}**：{skill} 没有标记。"),
    "b3_dev_not_found": ("Investigator not found.", "未找到调查员。"),
    "b3_dev_in_campaign": ("**{name}** plays in **{campaign}**: its Keeper opens the development phase there with `/keeper development`.",
                           "**{name}** 正在 **{campaign}** 中游玩：由守秘人在那里用 `/keeper development` 开启成长阶段。"),
    "b3_dev_not_yours": ("Only **{name}**'s player or one of the campaign's Keepers can roll these improvements.",
                         "只有 **{name}** 的玩家或本团的守秘人可以为其进行成长掷骰。"),
    "b3_dev_none": ("**{name}** has no ticked skills: nothing to roll.", "**{name}** 没有标记的技能：无需掷骰。"),
    "b3_dev_title": ("📈 Development phase — **{name}**", "📈 成长阶段 — **{name}**"),
    "b3_dev_line_up": ("{skill}: 1D100 {roll} → +{die} ({old} → **{new}**)", "{skill}：1D100 {roll} → +{die}（{old} → **{new}**）"),
    "b3_dev_line_no": ("{skill}: 1D100 {roll} → no improvement ({old})", "{skill}：1D100 {roll} → 未成长（{old}）"),
    "b3_dev_line_san": (" · reached 90: Sanity 2D6 rolled {san}", " · 达到 90：理智 2D6 掷出 {san}"),
    "b3_dev_san": ("Sanity {old} → **{new}**", "理智 {old} → **{new}**"),
    "b3_dev_cleared": ("All ticks are cleared.", "所有成长标记已清除。"),
    "b3_dev_open": ("📈 **Development phase** for **{campaign}**: each player presses their investigator's button to roll its ticked skills (a Keeper may press it for them).\nIf the buttons stop answering, run `/keeper development` again: ticks stay until they are rolled.",
                    "📈 **{campaign}** 的**成长阶段**：每位玩家点击自己调查员的按钮，为已标记的技能掷骰（守秘人也可代为点击）。\n如果按钮不再响应，请再次使用 `/keeper development`：成长标记在掷骰前一直保留。"),
    "b3_dev_more": ("📈 **Development phase** for **{campaign}**, more investigators:", "📈 **{campaign}** 的**成长阶段**，更多调查员："),
    "b3_dev_wrong_channel": ("`/keeper development` posts in one of **{campaign}**'s channels: run it there. Nothing was posted.",
                             "`/keeper development` 只能在 **{campaign}** 的频道中发布：请在那里使用。未发布任何内容。"),
    "b3_dev_unlinked": ("This channel is no longer one of the campaign's: nothing was rolled. Run `/keeper development` in one of its channels.",
                        "此频道已不再属于该战役：未进行掷骰。请在战役的频道中使用 `/keeper development`。"),
    "b3_dev_line_skipped": ("{skill}: not rolled — this investigator cannot hold this skill (tick cleared)",
                            "{skill}：未掷骰 — 该调查员不能持有此技能（标记已清除）"),
    "b3_dev_san_max": ("Sanity {old} → **{new}**: +{gained} of the {rolled} rolled, the maximum ({max}) is reached.",
                       "理智 {old} → **{new}**：掷出 {rolled}，实际 +{gained}，已达上限（{max}）。"),
    "b3_tick_withdrawn": ("📈 The tick on **{skill}** this roll had set is taken back: the roll no longer earns it.",
                          "📈 此次掷骰为 **{skill}** 设置的成长标记已撤回：该掷骰不再获得成长标记。"),
    "b3_improvement_opposed": ("not earned — in an opposed roll only the winner earns it, once the roll is answered",
                               "未获得 — 对抗检定中只有胜者获得，且须在对方应答之后"),
    "b3_improvement_opposed_failure": ("not yet — the opposed roll has not been answered",
                                       "尚未 — 对抗检定尚未应答"),
    "b3_dev_btn": ("Roll my improvements: {name}", "进行成长掷骰：{name}"),
    "b3_dev_no_participants": ("**{campaign}** has no active participants.", "**{campaign}** 没有活跃的参与者。"),
    "b3_sheet_ticks_title": ("📈 Improvement ticks", "📈 成长标记"),
    "b3_sheet_ticks": ("{n} ticked, rolled in the development phase: {list}.",
                       "已标记 {n} 项，在成长阶段掷骰：{list}。"),
    "ev_b3_sheet_skill": ("sheet edit: {skill} {old} → {new}", "角色卡修改：{skill} {old} → {new}"),
    "ev_b3_sheet_char": ("sheet edit: {field} {old} → {new}", "角色卡修改：{field} {old} → {new}"),
    "ev_b3_develop": ("development: {skill} {old} → {new}", "成长：{skill} {old} → {new}"),
    # --- END lane B3 -----------------------------------------------------------------------------------------------
    # --- lane B2: skills the player names (docs/PULP.md "Specializations") ------------------------------------------
    "own_lang_name": ("{own}: {name}", "{own}：{name}"),
    "b2_own_named": ("📚 **{name}**: {skill}.", "📚 **{name}**：{skill}。"),
    "b2_unknown_skill": ("Unknown skill {text}. To add a skill of your own, write it as Custom skill ({text}).",
                         "未知技能 {text}。要添加自己的技能，请写成 自定义技能({text})。"),
    "spec_base_range": ("A base is a whole number from 0 to {max}.", "基础值须为 0 到 {max} 之间的整数。"),
    "spec_base_needed": ("A new {skill} skill needs its base (0-99): give it with the name.",
                         "新的{skill}技能需要基础值（0-99）：请与名称一起填写。"),
    "b2_base_label": ("Base (a new skill only)", "基础值（仅限新技能）"),
    "b2_base_ph": ("0-99: needed when the name is new", "0-99：名称为新时必填"),
    "b2_base_ph_default": ("0-99; blank: {n}", "0-99；留空：{n}"),
    "b2_base_form_ph": ("A new Fighting, Firearms or custom skill: 0-99", "新的格斗、射击或自定义技能：0-99"),
    "b2_example_art_craft": ("e.g. Pottery, Sculpture", "例如：陶艺、雕塑"),
    "b2_example_science": ("e.g. Linguistics, Psychology", "例如：语言学、心理学"),
    "b2_example_fighting": ("e.g. Bayonet, Club", "例如：刺刀、棍棒"),
    "b2_example_firearms": ("e.g. Crossbow, Blowgun", "例如：弩、吹箭"),
    "b2_example_custom_skill": ("e.g. Etiquette, Radio Operator", "例如：礼仪、无线电操作"),
    # --- END lane B2 -----------------------------------------------------------------------------------------------
    # --- lane X: experienced-investigator packages (cocbot.characters.experience; Investigator Handbook pp. 61-62) ---
    "xp_join_refused": ("**{name}** has an experience package ({package}), and this campaign does not allow them. "
                        "The Keeper can allow them with `/keeper rules packages:True`.",
                        "**{name}** 带有经历背景（{package}），而本团不允许经历背景。守秘人可用 `/keeper rules packages:True` 允许。"),
    "xp_join_note": ("**{name}** has an experience package: {package}.", "**{name}** 带有经历背景：{package}。"),
    "xp_group_full": ("Package points can go on only {n} of these skills: {skills}.",
                      "经历点数只能分配给其中 {n} 项技能：{skills}。"),
    "xp_points_without": ("Experience package points are left on skills but there is no package: take the package "
                          "again or set those points to 0.",
                          "技能上留有经历点数，但没有经历背景：请重新选择该经历背景，或把这些点数设为 0。"),
    "xp_campaign_refuses": ("The campaign **{campaign}** does not allow experience packages: drop {package}, or ask "
                            "the Keeper.", "团 **{campaign}** 不允许经历背景：请放弃{package}，或询问守秘人。"),
    "xp_campaign_off": ("The campaign **{campaign}** does not allow experience packages.",
                        "团 **{campaign}** 不允许经历背景。"),
    "xp_age_unset": ("{package} needs an age of {min} or over: enter the age first (Edit basics on the sheet editor).",
                     "{package}要求年龄不低于 {min}：请先填写年龄（角色卡编辑器中的“编辑基本信息”）。"),
    "xp_age_low": ("{package} needs an age of {min} or over; this investigator is {age}. Change the age in Edit basics "
                   "on the sheet editor first.",
                   "{package}要求年龄不低于 {min}；该调查员为 {age} 岁。请先在角色卡编辑器的“编辑基本信息”中修改年龄。"),
    "xp_off_list": ("{skill} has experience package points but is not one of the package's skills.",
                    "{skill} 分配了经历点数，但不是该经历背景的技能。"),
    "xp_overspent": ("Experience package points overspent by {n}.", "经历点数超支 {n} 点。"),
    "xp_warn_unspent": ("{n} experience package points unspent.", "还有 {n} 点经历点数未分配。"),
    "xp_finished": ("An experience package is chosen while the investigator is being made, not after it is finished.",
                    "经历背景只能在创建调查员时选择，完成后不能再选。"),
    "xp_unknown": ("There is no experience package `{text}`.", "没有名为 `{text}` 的经历背景。"),
    "xp_variant_needed": ("{package}: choose rank and file or officer.", "{package}：请选择士兵或军官。"),
    "xp_mythos_range": ("Cthulhu Mythos must be a number from 1 to 99 (`{text}` given), or blank to roll it.",
                        "克苏鲁神话须为 1 到 99 的数字（填写的是 `{text}`），或留空以掷骰。"),
    "xp_no_points": ("This investigator's experience package gives no skill points.", "该调查员的经历背景不提供技能点数。"),
    "xp_not_allowed": ("{skill}: package points can only go to the package's skills.",
                       "{skill}：经历点数只能分配给该经历背景的技能。"),
    "xp_over": ("Package points would exceed the budget by {over} ({after} of {total}; {left} were left).",
                "经历点数将超出 {over} 点（{after}/{total}；原剩余 {left}）。"),
    "xp_intro": ("**Experience package** (optional rule, Investigator Handbook pp. 61-62): an investigator with a past "
                 "may take one package, with the Keeper's agreement. It costs starting Sanity and gives points for its "
                 "own skills.",
                 "**经历背景**（可选规则，《调查员手册》第 61-62 页）：有过往经历的调查员经守秘人同意可选择一项经历背景。"
                 "它会减少初始理智，并为其所列技能提供点数。"),
    "xp_line": ("**{package}** — {age} · Sanity −{sanity} · {points} points", "**{package}** — {age} · 理智 −{sanity} · {points} 点"),
    "xp_line_mythos": ("**{package}** — Cthulhu Mythos at a value agreed with the Keeper (the book suggests {roll}); "
                       "a believer loses that much Sanity",
                       "**{package}** — 克苏鲁神话设为与守秘人商定的数值（书中建议 {roll}）；信徒同时失去等量理智"),
    "xp_age_war": ("age fits the war and the year of play", "年龄需符合战争与游戏年份"),
    "xp_age_min": ("age {min}+", "年龄 {min}+"),
    "xp_age_any": ("any age", "年龄不限"),
    "xp_name": ("{package}", "{package}"),
    "xp_san_roll": ("Starting Sanity −{total} ({expr}: {dice}; rolled once, kept)",
                    "初始理智 −{total}（{expr}：{dice}；只掷一次，保留结果）"),
    "xp_mythos_rolled": ("rolled {expr}: {dice} = {total}", "掷 {expr}：{dice} = {total}"),
    "xp_mythos_agreed": ("agreed with the Keeper", "与守秘人商定"),
    "xp_mythos_set": ("Cthulhu Mythos {n} ({how}); not a believer, so Sanity is not lowered. Maximum Sanity falls with it.",
                      "克苏鲁神话 {n}（{how}）；非信徒，理智不降低。理智上限随之下降。"),
    "xp_mythos_set_believer": ("Cthulhu Mythos {n} ({how}); a believer, so current Sanity −{n}. Maximum Sanity falls with it.",
                               "克苏鲁神话 {n}（{how}）；信徒，当前理智 −{n}。理智上限随之下降。"),
    "xp_spells": ("Spells known, if any, are the Keeper's call.", "是否掌握法术由守秘人决定。"),
    "xp_note_line": ("Note for the Keeper: {note}", "守秘人备注：{note}"),
    "xp_story_one": ("Add one of these to the backstory: {boxes}.", "请在背景故事中加入其中一项：{boxes}。"),
    "xp_story_two": ("Add two of these to the backstory: {boxes}.", "请在背景故事中加入其中两项：{boxes}。"),
    "xp_story_how_known": ("Also say how the investigator knows of the Mythos.", "并写明调查员如何得知神话。"),
    "xp_keeper_agrees": ("A package needs the Keeper's agreement.", "选择经历背景需经守秘人同意。"),
    "xp_campaign_on": ("The campaign **{campaign}** allows experience packages.", "团 **{campaign}** 允许经历背景。"),
    "xp_review_title": ("Experience package", "经历背景"),
    "xp_review_none": ("None taken (optional; the button below offers them).", "未选择（可选；可用下方按钮选择）。"),
    "xp_budget": ("Package points: {spent} of {total} spent, {left} left. They go only on the skills below and are "
                  "spent after the others.",
                  "经历点数：已用 {spent}/{total}，剩余 {left}。只能分配给下列技能，在其他点数之后分配。"),
    "xp_budget_label": ("Package", "经历"),
    "xp_skills": ("Skills: {skills}", "技能：{skills}"),
    "xp_group_line": ("Only {n} of: {skills}", "其中只能选 {n} 项：{skills}"),
    "xp_row": ("**{skill}** {base} + other {other} + package **{pkg}** = **{total}**",
               "**{skill}** {base} + 其他 {other} + 经历 **{pkg}** = **{total}**"),
    "xp_page_field": ("Package skills, page {p}/{pages}", "经历技能，第 {p}/{pages} 页"),
    "xp_opt_none": ("No package", "不选经历背景"),
    "xp_pick_ph": ("Take an experience package…", "选择经历背景……"),
    "xp_change_ph": ("Change or drop the package…", "更换或放弃经历背景……"),
    "xp_taken": ("Taken: {package}.", "已选择：{package}。"),
    "xp_dropped": ("Package dropped: its points and its Sanity are back.", "已放弃经历背景：其点数与理智已退回。"),
    "xp_change": ("{skill}: package {old} → {new} (skill now {total})", "{skill}：经历 {old} → {new}（技能现为 {total}）"),
    "xp_left": ("Package points left: {left}.", "剩余经历点数：{left}。"),
    "xp_modal": ("Set package points ({left} left)", "设定经历点数（剩余 {left}）"),
    "xp_ph": ("Package points this skill holds (blank = 0)", "该技能的经历点数（留空 = 0）"),
    "xp_tag": ("package", "经历"),
    "xp_btn": ("Experience package", "经历背景"),
    "xp_spec_intro": ("Package points go to the specialization you name. It is listed on the package screen until you "
                      "save points on it.", "经历点数分配给你指定的专精。在为其保存点数之前，它会列在经历背景界面上。"),
    "xp_mythos_title": ("Mythos experience", "神话经历"),
    "xp_mythos_value": ("Cthulhu Mythos (1-99, agreed with Keeper)", "克苏鲁神话（1-99，与守秘人商定）"),
    "xp_mythos_ph": ("blank: roll {roll}", "留空：掷 {roll}"),
    "xp_believer": ("Believer? (yes / no)", "是否信徒？（是 / 否）"),
    "xp_believer_ph": ("yes: lose that much Sanity; blank or no: keep it", "是：失去等量理智；留空或否：保留"),
    "xp_believer_bad": ("Answer yes or no for believer (`{text}` given).", "是否信徒请回答 是 或 否（填写的是 `{text}`）。"),
    "xp_sheet_title": ("Experience package", "经历背景"),
    "xp_sheet_san": ("Starting Sanity −{total} ({expr})", "初始理智 −{total}（{expr}）"),
    "xp_sheet_mythos": ("Cthulhu Mythos {n} at creation", "创建时克苏鲁神话 {n}"),
    "xp_sheet_mythos_believer": ("Cthulhu Mythos {n} at creation; a believer (Sanity −{n})",
                                 "创建时克苏鲁神话 {n}；信徒（理智 −{n}）"),
    "xp_rules_off": ("experience packages: not allowed", "经历背景：不允许"),
    # --- END lane X -------------------------------------------------------------------------------------------------
    # --- lane P: the sheet as a filled PDF (/character pdf, /keeper pdf; cocbot.export.sheet_pdf) -------------------
    "sp_ready": ("📄 **{name}**: the official sheet, filled in. Open it in a PDF viewer that shows form fields (a quick preview may show it empty).",
                 "📄 **{name}**：已填好的官方角色卡。请用能显示表单栏位的 PDF 阅读器打开（快速预览可能显示为空白）。"),
    "sp_note_skills": ("No line left on the sheet for: {skills}", "角色卡上没有空行留给：{skills}"),
    "sp_note_weapons": ("The sheet has rows for {n} weapons; not on it: {weapons}", "角色卡只有 {n} 行武器栏；未填入：{weapons}"),
    "sp_note_portrait": ("The portrait is not placed: the bot keeps only its link. Add the picture in your PDF viewer.",
                         "肖像未放入：机器人只保存其链接。可在 PDF 阅读器中自行添加图片。"),
    "sp_note_cut": ("Too long to show in full even at the smallest size: {fields}", "即使用最小字号也无法完整显示：{fields}"),
    "sp_note_font": ("The sheet's font cannot draw some of this text; it is filled in but may show as blanks or boxes: {fields}. "
                     "The person running the bot can add a TrueType font as {file} beside the blank sheets.",
                     "角色卡的字体无法显示其中部分文字；内容已填入，但可能显示为空白或方框：{fields}。"
                     "运行机器人的人可将 TrueType 字体以 {file} 为名放在空白角色卡旁边。"),
    "sp_and_more": ("and {n} more", "等另外 {n} 项"),
    "sp_no_blank_standard": ("The blank standard sheet is not installed. The person running the bot puts Chaosium's free "
                             "form-fillable Call of Cthulhu 7th edition investigator sheet in `{folder}`, named `{file}`.",
                             "尚未安装空白的标准角色卡。运行机器人的人需将 Chaosium 免费提供的可填写《克苏鲁的呼唤》第七版"
                             "调查员角色卡放在 `{folder}` 中，并命名为 `{file}`。"),
    "sp_no_blank_pulp": ("The blank Pulp sheet is not installed. The person running the bot puts Chaosium's free "
                         "form-fillable Pulp Cthulhu investigator sheet in `{folder}`, named `{file}`.",
                         "尚未安装空白的 Pulp 角色卡。运行机器人的人需将 Chaosium 免费提供的可填写 Pulp Cthulhu "
                         "调查员角色卡放在 `{folder}` 中，并命名为 `{file}`。"),
    "sp_no_library": ("Making the PDF needs the Python packages {packages}, which are not installed. The person running "
                      "the bot installs them (`pip install -r requirements.txt`).",
                      "生成 PDF 需要 Python 包 {packages}，但尚未安装。运行机器人的人需安装它们"
                      "（`pip install -r requirements.txt`）。"),
    "sp_failed": ("Could not fill the sheet: `{file}` may be damaged or a different sheet. The person running the bot can "
                  "check the file (the bot's log has the details).",
                  "无法填写角色卡：`{file}` 可能已损坏或不是这张角色卡。运行机器人的人可检查该文件（详情见机器人的日志）。"),
    # --- END lane P ------------------------------------------------------------------------------------------------
    # --- lane U2: the Occupation step: find, look at the card, take (apps/discord_bot/occupation_views.py) ---------
    "ou_intro": ("Find an occupation: browse by letter, search by name, or make a custom one. Choosing one shows its "
                 "card first; nothing changes until you take it.",
                 "查找职业：按字母浏览、按名称搜索，或自定义一个。选中后先显示职业卡，确认选取前不会更改任何内容。"),
    "ou_intro_pulp": ("Find an occupation: the suggestions for your archetype, a letter range, a search, or a custom "
                      "one. Choosing one shows its card first; nothing changes until you take it.",
                      "查找职业：原型推荐、按字母浏览、搜索或自定义。选中后先显示职业卡，确认选取前不会更改任何内容。"),
    "ou_keep_hint": ("Keep it, or look at another: choosing one shows its card and changes nothing yet.",
                     "可保留当前职业，或查看其他职业：选中只显示职业卡，暂不更改。"),
    "ou_status_suggested": ("⭐ {n} suggested for {arch}", "⭐ {arch} 推荐 {n} 个职业"),
    "ou_status_search": ("🔎 `{query}`: {n} match(es)", "🔎 `{query}`：{n} 个结果"),
    "ou_status_no_match": ("🔎 No occupation matches `{query}`.", "🔎 没有与 `{query}` 匹配的职业。"),
    "ou_status_browse": ("🔤 {range}: {n} occupations", "🔤 {range}：{n} 个职业"),
    "ou_ph_suggested": ("Suggested for {arch}…", "{arch} 推荐职业…"),
    "ou_ph_search": ("Matches for “{query}”…", "“{query}”的结果…"),
    "ou_ph_browse": ("Occupations {range}…", "职业 {range}…"),
    "ou_ph_page": ("(page {page}/{pages})", "（第 {page}/{pages} 页）"),
    "ou_ph_letters": ("Browse by letter…", "按字母浏览…"),
    "ou_range_option": ("Occupations {range}", "职业 {range}"),
    "ou_option_desc": ("Credit {min}-{max} · {formula}", "信誉 {min}-{max} · {formula}"),
    "ou_btn_suggested": ("Suggested for {arch}", "{arch} 推荐"),
    "ou_btn_keep": ("Keep {name}", "保留{name}"),
    "ou_kept": ("Keeping **{name}**.", "保留 **{name}**。"),
    "ou_card_intro": ("What this occupation gives {inv}. Nothing changes until you take it.",
                      "此职业给 {inv} 带来的内容。确认选取前不会更改任何内容。"),
    "ou_card_current": ("This is your current occupation.", "这是你当前的职业。"),
    "ou_f_points": ("Occupation points for {inv}", "{inv} 的职业点数"),
    "ou_points": ("**{total}** ({formula})", "**{total}**（{formula}）"),
    "ou_points_missing": ("{formula}: needs {stats} first", "{formula}：需先填写 {stats}"),
    "ou_points_choice": ("{formula}, whichever you choose:", "{formula}，任选其一："),
    "ou_points_one": ("• with {stat}: **{total}**", "• 用 {stat}：**{total}**"),
    "ou_points_missing_one": ("• with {stat}: needs {stats} first", "• 用 {stat}：需先填写 {stats}"),
    "ou_f_credit": ("Credit Rating {min}–{max}", "信誉 {min}–{max}"),
    "ou_money": ("At {cr}: spending level {spending}, cash {cash}, assets {assets}",
                 "信誉 {cr}：消费水平 {spending}，现金 {cash}，资产 {assets}"),
    "ou_no_assets": ("none", "无"),
    "ou_f_fixed": ("Its skills (your value now)", "本职技能（当前数值）"),
    "ou_skill_now": ("• {skill}: {value}", "• {skill}：{value}"),
    "ou_f_choices": ("Its choices", "可选技能"),
    "ou_choice_of": ("{n} of: {options}", "从 {options} 中选{n}项"),
    "ou_choice_any_1": ("any one other skill", "任意一项其他技能"),
    "ou_choice_any": ("any {n} other skills", "任意{n}项其他技能"),
    "ou_choice_named": ("{skill}: you name which", "{skill}：由你指定具体项目"),
    "ou_f_returned": ("Taking it returns", "选取后将退回"),
    "ou_return_picks": ("{n} choice(s) made: {skills}", "已做的 {n} 项选择：{skills}"),
    "ou_return_points": ("{n} occupation points spent: {each}", "已分配的 {n} 点职业点数：{each}"),
    "ou_return_stat": ("Your choice of {stat} in the formula", "公式中选择的 {stat}"),
    "ou_btn_take": ("Take {name}", "选取{name}"),
    "ou_btn_take_return": ("Take {name} and return {n} points", "选取{name}并退回 {n} 点"),
    "ou_btn_take_clear": ("Take {name} and clear {n} choice(s)", "选取{name}并清除 {n} 项选择"),
    "ou_btn_keep_named": ("Keep {name}", "保留{name}"),
    "ou_btn_back": ("Back to the list", "返回列表"),
    "ou_next_choices": ("Next: pick its skills.", "下一步：选择本职技能。"),
    "ou_next_points": ("Next: spend your skill points.", "下一步：分配技能点数。"),
    "ou_next_review": ("Next: check and finish.", "下一步：检查并完成。"),
    # --- END lane U2 ------------------------------------------------------------------------------
    # --- BEGIN lane Ut: TEMPORARY test form for the newer Discord form parts (/uitest); remove with the command ---
    "ut_title": ("Form test", "表单测试"),
    "ut_radio_label": ("Occupation skill: choose one", "本职技能：选一项"),
    "ut_radio_desc": ("A radio group: one choice.", "单选组：只能选一项。"),
    "ut_radio_opts": ("Listen|Spot Hidden|Library Use", "聆听|侦查|图书馆使用"),
    "ut_boxes_label": ("Pick exactly two", "恰好选两项"),
    "ut_boxes_desc": ("A checkbox group: two and only two.", "复选组：必须正好两项。"),
    "ut_boxes_opts": ("Climb|Swim|Jump|Stealth|Track", "攀爬|游泳|跳跃|潜行|追踪"),
    "ut_select_label": ("Pick one to three", "选一到三项"),
    "ut_select_desc": ("A select menu inside the form.", "表单中的下拉菜单。"),
    "ut_select_opts": ("Art|Charm|Dodge|First Aid|History|Law|Occult|Persuade",
                       "艺术|魅惑|闪避|急救|历史|法律|神秘学|说服"),
    "ut_text_label": ("Name a language", "说出一种语言"),
    "ut_text_desc": ("A one-line text box; you may leave it empty.", "单行文本框；可以留空。"),
    "ut_note": ("This is only a test of how your Discord app shows these parts. Nothing is saved.",
                "这只是测试你的 Discord 应用如何显示这些部件。不会保存任何内容。"),
    "ut_got_head": ("**What the bot received:**", "**机器人收到的内容：**"),
    "ut_got_radio": ("Radio: {value}", "单选：{value}"),
    "ut_got_boxes": ("Boxes: {value}", "复选：{value}"),
    "ut_got_select": ("Select: {value}", "下拉：{value}"),
    "ut_got_text": ("Text: {value}", "文本：{value}"),
    "ut_nothing": ("(nothing)", "（无）"),
    "ut_show_layout": ("Show a layout message", "显示布局消息"),
    "ut_layout_head": ("## Layout test", "## 布局测试"),
    "ut_layout_budget": ("Occupation 120 / 320\nInterest 0 / 140\nArchetype 100 / 100 ✓",
                         "职业 120 / 320\n兴趣 0 / 140\n原型 100 / 100 ✓"),
    "ut_layout_section": ("A line of text with a button beside it.", "一行文字，旁边有一个按钮。"),
    "ut_layout_edit": ("Edit", "编辑"),
    "ut_layout_pick": ("Pick one", "选一项"),
    "ut_layout_opts": ("Archaeology|Anthropology|Navigate|Mechanical Repair|Psychology",
                       "考古学|人类学|导航|机械维修|心理学"),
    "ut_pressed_edit": ("You pressed **Edit**.", "你按下了 **编辑**。"),
    "ut_picked": ("You picked: {value}", "你选择了：{value}"),
    "ut_error": ("❌ Discord refused this: {error}", "❌ Discord 拒绝了：{error}"),
    # --- END lane Ut ------------------------------------------------------------------------------
    # --- language preference ------------------------------------------------------------
    "lang_set": ("Display language set to **{name}**. Searches still accept English and Chinese.",
                 "显示语言已设为 **{name}**。搜索仍可使用中文或英文。"),
    "lang_current": ("Your display language is **{name}**. Change it with `/language`.",
                     "你的显示语言为 **{name}**。可用 `/language` 更改。"),
}

# Params holding canonical skill keys, localized at render time.
_SKILL_PARAMS = {"skill"}
_KEY_LIKE = re.compile(r"[a-z0-9_]+")


def fallback_name(key: str) -> str:
    return key.replace("_", " ").title()


def _render_one(code: str, lang: str, params: Mapping[str, Any], names: Optional[NamesByLang]) -> str:
    en, zh = CATALOG[code]
    template = zh if lang == "zh" else en
    names_l = (names or {}).get(lang) or {}
    names_en = (names or {}).get("en") or {}
    values = {}
    for k, v in params.items():
        if isinstance(v, Msg):
            values[k] = _render_one(v.code, lang, v.params, names)
        elif isinstance(v, (list, tuple)):
            values[k] = "\n- ".join(_render_one(m.code, lang, m.params, names) if isinstance(m, Msg) else str(m)
                                    for m in v)
        elif isinstance(v, dict) and ("en" in v or "zh" in v):
            values[k] = v.get(lang) or v.get("en") or v.get("zh") or ""
        elif k in _SKILL_PARAMS and isinstance(v, str):
            # a key is localized; a name already rendered (Lore (UFO)) is shown as it is, never re-cased
            values[k] = names_l.get(v) or names_en.get(v) or (fallback_name(v) if _KEY_LIKE.fullmatch(v) else v)
        else:
            values[k] = v
    return template.format(**values)


def render(code: str, lang: str = DEFAULT_LANG, names: Optional[NamesByLang] = None, **params: Any) -> str:
    """Render a catalog entry in ``lang`` ('en', 'zh' or 'both')."""
    if lang != "both":
        return _render_one(code, lang if lang in LANGS else DEFAULT_LANG, params, names)
    en = _render_one(code, "en", params, names)
    zh = _render_one(code, "zh", params, names)
    if en == zh:
        return en
    if "\n" not in en and "\n" not in zh and len(en) + len(zh) + 3 <= 80:
        return f"{en} / {zh}"
    return f"{en}\n{zh}"


def label(code: str, lang: str, limit: int, names: Optional[NamesByLang] = None, **params: Any) -> str:
    """Render for a length-limited Discord field; bilingual falls back to English if too long."""
    text = render(code, lang, names, **params)
    if len(text) > limit and lang == "both":
        text = render(code, "en", names, **params)
    return text if len(text) <= limit else text[: limit - 1] + "…"


class Msg(str):
    """English message text that remembers how to render itself in other languages."""

    code: str
    params: Dict[str, Any]

    def __new__(cls, code: str, names: Optional[Mapping[str, str]] = None, **params: Any) -> "Msg":
        if code not in CATALOG:
            raise KeyError(code)
        obj = super().__new__(cls, _render_one(code, "en", params, {"en": names or {}}))
        obj.code = code
        obj.params = params
        return obj

    def __reduce__(self):  # keep pickling simple: degrade to plain text
        return (str, (str(self),))


def localize(text: object, lang: str, names: Optional[NamesByLang] = None) -> str:
    """Render a Msg (or anything containing one) in ``lang``; plain strings pass through."""
    if isinstance(text, Msg):
        return render(text.code, lang, names, **text.params)
    return str(text)


# --- stored messages: a Msg kept in the database renders later in any language -------------------

def _msg_data(value: Any) -> Any:
    if isinstance(value, Msg):
        return {"msg": value.code, "params": {k: _msg_data(v) for k, v in value.params.items()},
                "text": str(value)}
    if isinstance(value, (list, tuple)):
        return [_msg_data(v) for v in value]
    if isinstance(value, dict):
        return {"dict": {str(k): _msg_data(v) for k, v in value.items()}}
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return str(value)


def _msg_value(data: Any) -> Any:
    if isinstance(data, list):
        return [_msg_value(v) for v in data]
    if isinstance(data, dict) and "dict" in data:
        return {k: _msg_value(v) for k, v in data["dict"].items()}
    if isinstance(data, dict) and "msg" in data:
        try:
            return Msg(data["msg"], **{k: _msg_value(v) for k, v in data.get("params", {}).items()})
        except (KeyError, IndexError, ValueError):     # a code no longer in the catalogue: its English text
            return str(data.get("text", ""))
    return data


def encode_msgs(messages: Sequence[object]) -> Optional[str]:
    """JSON for a list of messages (code and parameters, nested messages too); None for an empty list."""
    import json
    if not messages:
        return None
    return json.dumps([_msg_data(m) for m in messages], ensure_ascii=False)


def decode_msgs(raw: Optional[str]) -> List[object]:
    """The messages ``encode_msgs`` stored: Msg objects (plain text where a message had no code)."""
    import json
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except ValueError:
        return []
    return [_msg_value(d) for d in data] if isinstance(data, list) else []


# --- names --------------------------------------------------------------------------------

def skill_names_by_lang(conn: sqlite3.Connection) -> Dict[str, Dict[str, str]]:
    out: Dict[str, Dict[str, str]] = {"en": {}, "zh": {}}
    for key, lang, name in conn.execute(
        "SELECT sd.key, i.lang, i.name FROM skill_defs sd JOIN skill_def_i18n i ON i.skill_id = sd.skill_id "
        "WHERE i.lang IN ('en', 'zh')"
    ):
        out[lang][key] = name
    return out


def skill_names(conn: sqlite3.Connection, lang: str) -> Dict[str, str]:
    """Display name per skill key in ``lang``; bilingual is 'English · 中文'."""
    by = skill_names_by_lang(conn)
    keys = [r[0] for r in conn.execute("SELECT key FROM skill_defs")]
    out = {}
    for k in keys:
        en = by["en"].get(k) or fallback_name(k)
        zh = by["zh"].get(k) or en
        out[k] = zh if lang == "zh" else (f"{en} · {zh}" if lang == "both" and zh != en else en)
    return out


def localized_names(conn: sqlite3.Connection) -> Dict[str, Dict[str, str]]:
    """Names usable as ``names`` for render(): both languages."""
    return skill_names_by_lang(conn)


def occupation_name(occ: Any, lang: str) -> str:
    en, zh = occ.name_en, (occ.name_zh or occ.name_en)
    if lang == "zh":
        return zh
    if lang == "both" and zh != en:
        return f"{en} / {zh}"
    return en
