"""Rolls controls. Each setup names an existing story and the step that publishes the offer."""


def register(show):
    # Ticks exposed only by following the numbered link from another action.
    for story, number, owner, skill, label in (
        ("combat.掷伤害_徒手.pulp_zh", 3, "hero", "brawl", "标记斗殴成长（本人）"),
        ("combat.掷伤害_手榴弹_爆炸半径3码.pulp_zh", 1, "peer", "throw", "标记投掷成长（本人）"),
        ("combat.more.revolver.pulp_zh", 1, "hero", "handgun", "Tick Handgun · 手枪 (yours) / 标记Handgun · 手枪成长（本人）"),
        ("wounds.more.heal.std_zh", 2, "peer", "first_aid", "标记急救成长（本人）"),
    ):
        show("rolls.return." + skill, "return." + story, number, "engine.discord.action_groups.press,custom=jg:p",
             label, owner, "tick:" + skill, std=story.endswith("std_zh"), zh=True)

    action = 'engine.discord.action_groups.ReopenForm.__init__.<locals>.reopen'
    for form, title in (('adjust', 'Adjust_Ada'), ('change', 'Change_Ada'), ('condition', 'Add_condition')):
        show('rolls.extra.' + form, 'console_reopen.' + form, 4, action, 'Reopen form', 'keeper', 'form:' + title)
    pages = 'apps.discord_bot.recovery.question_recovery.Pages.__init__.<locals>.'
    for arrow, position in (('▶', 2), ('◀', 12)):
        show('rolls.extra.pages', 'crowded_pages', 29, pages + 'change', arrow, 'keeper',
             f'page buttons:[(]{position}/12[)]', std=True)
    show('rolls.extra.resume', 'crowded_pages', 29, pages + 'show',
         'Resume (1/12)', 'keeper', 'buttons:Full buttons:Half buttons:Quarter', std=True)
    show('rolls.extra.resume_second', 'crowded_pages', 30, pages + 'show',
         'Resume (2/12)', 'keeper', 'menu', std=True)
    previous = (pages + 'change', '◀', 'keeper', None, None, ())
    show('rolls.extra.resume_last', ('crowded_pages', 29, previous, False), None,
         pages + 'show', 'Resume (12/12)', 'keeper', 'buttons:Armour buttons:Apply', std=True)
    for key, label, effect in (("confirm", "Confirm", "buttons:Roll result:asks_for"),
                               ("cancel", "Cancel", "result:Nothing_was_posted")):
        action = ('apps.discord_bot.posts.panels.ConfirmView._' + key +
                  ',handler=apps.discord_bot.keeper.party_views.ReadoutView._prompt_picked.<locals>.confirm')
        show('rolls.party_warning.' + key, 'party_warning', 4, action, label, 'keeper', effect)
    action = 'apps.discord_bot.play.rolls.improvement_views.DevelopmentView._press.<locals>.cb,stored=develop'
    show('rolls.development.pulp', 'B.development.answer-1', 2, action,
         'Roll my improvements: Ada', 'hero', 'answer:develop open:self_help', alternate="keeper")
    show('rolls.development.std', 'R.sanity.help.old.7e', 2, action,
         'Roll my improvements: Bob', 'hero', 'answer:develop open:self_help', std=True, alternate="keeper")
    show('rolls.development.pulp', 'B.development.answer-1', 2, action,
         'Roll my improvements: Cy', 'third', 'answer:develop open:self_help', alternate="keeper")
    show('rolls.development.std', 'R.sanity.help.old.7e', 2, action,
         'Roll my improvements: Dora', 'third', 'answer:develop open:self_help', std=True, alternate="keeper")
    show('rolls.development.pulp', 'B.development.answer-1', 2, action,
         'Roll my improvements: Erin', 'peer', 'answer:develop open:self_help', alternate="keeper")
    show('rolls.development.std', 'R.sanity.help.old.7e', 2, action,
         'Roll my improvements: Fin', 'peer', 'answer:develop open:self_help', std=True, alternate="keeper")
    show('rolls.development.pulp_zh', 'a_campaign.explicit.zh', 7, action,
         '进行成长掷骰：Ada', 'hero', 'answer:develop open:self_help', zh=True, alternate="keeper")
    show('rolls.development.pulp_zh', 'a_campaign.explicit.zh', 7, action,
         '进行成长掷骰：Cy', 'third', 'answer:develop open:self_help', zh=True, alternate="keeper")
    show('rolls.development.pulp_zh', 'a_campaign.explicit.zh', 7, action,
         '进行成长掷骰：Erin', 'peer', 'answer:develop open:self_help', zh=True, alternate="keeper")
    action = 'apps.discord_bot.play.rolls.improvement_views.OpposedTickView._press.<locals>.cb,stored=tick'
    show('rolls.tick_brawl_yours.pulp', 'contests.marks', 3, action, 'Tick Brawl (yours)', 'hero', 'tick:brawl')
    show('rolls.tick_brawl_yours.std', 'C.extreme.7e.Club.defend', 4, action,
         'Tick Brawl (yours)', 'hero', 'tick:brawl', std=True)
    show('rolls.tick_dodge_yours.pulp', 'attack_start.npc', 3, action, 'Tick Dodge (yours)', 'hero', 'tick:dodge')
    show('rolls.tick_spot_hidden_yours.std', 'C.opposed.7e.critical.CON', 3, action,
         'Tick Spot Hidden (yours)', 'hero', 'tick:spot_hidden', std=True)
    show('rolls.tick_spot_hidden_yours.pulp', 'C.opposed.pulp.critical.CON', 3, action,
         'Tick Spot Hidden (yours)', 'hero', 'tick:spot_hidden')
    show('rolls.标记闪避成长_本人.pulp_zh', 'attack_start.dodge', 5, action, '标记闪避成长（本人）', 'peer', 'tick:dodge', zh=True)
    action = 'apps.discord_bot.play.rolls.improvement_views.SelfHelpView._press.<locals>.cb,stored=self_help'
    show('rolls.roll_with_agreed_key_connection_1_die.std', 'R.sanity.help.old.7e', 3, action,
         'Roll with agreed key connection (+1 die)', 'hero', 'dice event:self_help_succeeded san:1', std=True,
         alternate="keeper")
    show('rolls.roll_with_agreed_key_connection_1_die.pulp', 'R.sanity.help.old.pulp', 3, action,
         'Roll with agreed key connection (+1 die)', 'hero', 'dice event:self_help_succeeded san:1', alternate="keeper")
    show('rolls.self_help.std', 'R.sanity.help.old.7e', 3, action,
         'Self-help', 'hero', 'dice event:self_help_succeeded san:1', std=True, alternate="keeper")
    show('rolls.self_help.pulp', 'R.sanity.help.old.pulp', 3, action,
         'Self-help', 'hero', 'dice event:self_help_succeeded san:1', alternate="keeper")
    show('rolls.skip_self_help.std', 'R.sanity.help.old.7e', 3, action,
         'Skip self-help', 'hero', 'event:self_help_skipped', std=True, alternate="keeper")
    show('rolls.skip_self_help.pulp', 'R.sanity.help.old.pulp', 3, action,
         'Skip self-help', 'hero', 'event:self_help_skipped', alternate="keeper")
    show('rolls.key_keeper.pulp', 'ledger_views.key', 3, action,
         'Well-played key connection · indefinite insanity +2 dice (Keeper)', 'keeper', 'dice event:self_help_succeeded san:1',
         alternate="assistant")
    action = 'apps.discord_bot.play.rolls.improvement_views.pow_button.<locals>.press'
    show('rolls.roll_pow_improvement.pulp', 'ledger_views.pow', 1, action,
         'Roll POW improvement', 'hero', 'dice event:luck_pow_gain pow:5', feed=(97, 5), alternate="keeper")
    action = 'apps.discord_bot.play.rolls.offer_posts.update_tick,stored=tick'
    show('rolls.tick_brawl_yours.pulp.attack_start.devices', 'attack_start.devices', 5, action,
         'Tick Brawl (yours)', 'peer', 'tick:brawl')
    show('rolls.tick_brawl_yours.std.C.extreme.7e.Club.defend', 'C.extreme.7e.Club.defend', 6, action,
         'Tick Brawl (yours)', 'hero', 'tick:brawl', std=True)
    show('rolls.tick_dodge_yours.pulp.attack_start.npc', 'attack_start.npc', 4, action,
         'Tick Dodge (yours)', 'hero', 'tick:dodge')
    show('rolls.tick_spot_hidden_yours.std.C.opposed.7e.critical.CON', 'C.opposed.7e.critical.CON', 4, action,
         'Tick Spot Hidden (yours)', 'hero', 'tick:spot_hidden', std=True)
    show('rolls.tick_spot_hidden_yours.pulp.C.opposed.pulp.critical.CON', 'C.opposed.pulp.critical.CON', 4, action,
         'Tick Spot Hidden (yours)', 'hero', 'tick:spot_hidden')
    show('rolls.标记闪避成长_本人.pulp_zh.attack_start.dodge', 'attack_start.dodge', 6, action,
         '标记闪避成长（本人）', 'peer', 'tick:dodge', zh=True)
    action = 'engine.discord.action_groups.Line'
    show('rolls.push_form.pulp', 'C.augment.10.80.push', 2, action,
         'Push #⟨⟩ · Agree risks with Keeper first', 'hero', 'push', fields={'line': 'Check the floor'})
    show('rolls.push_form.std', 'C.push.7e.100', 2, action,
         'Push #⟨⟩ · Agree risks with Keeper first', 'hero', 'push', fields={'line': 'Check the floor'}, std=True)
    show('rolls.孤注一掷_先与守秘人商定后果.pulp_zh', 'C.push.zh', 2, action,
         '孤注一掷 #⟨⟩ · 先与守秘人商定后果', 'hero', 'push', fields={'line': 'Look back'}, zh=True)
    show('rolls.孤注一掷_先与守秘人商定后果.std_zh', 'B.aid.zh', 3, action,
         '孤注一掷 #⟨⟩ · 先与守秘人商定后果', 'peer', 'push', fields={'line': 'Look back'}, std=True, zh=True)
    action = 'engine.discord.action_groups.ReopenForm.__init__.<locals>.reopen'
    show('rolls.reopen.std', 'R.rolls.form-push.old.7e', 3, action, 'Reopen form', 'hero', 'form:Push|孤注一掷', std=True)
    show('rolls.reopen.pulp', 'R.rolls.form-push.old.pulp', 3, action, 'Reopen form', 'hero', 'form:Push|孤注一掷')
    action = 'engine.discord.action_groups.press,custom=jg:c'
    show('rolls.push.pulp', 'roll_offers.refuse.push_button', 1, action, 'Push', 'hero', 'form:Push|孤注一掷')
    show('rolls.push.std', 'C.luck.7e.61.extreme', 1, action, 'Push', 'hero', 'form:Push|孤注一掷', std=True)
    show('rolls.push.pulp.luck_offers.price.both', 'luck_offers.price.both', 2, action,
         'Push / 孤注一掷', 'hero', 'form:Push|孤注一掷')
    show('rolls.pushed_both.pulp', 'pushed', 4, action,
         'Tick Spot Hidden · 侦查 (yours) / 标记Spot Hidden · 侦查成长（本人）', 'hero', 'tick:spot_hidden')
    show('rolls.tick_brawl_yours.std.C.extreme.7e.Club.attack', 'C.extreme.7e.Club.attack', 1, action,
         'Tick Brawl (yours)', 'hero', 'tick:brawl', std=True)
    show('rolls.tick_brawl_yours.pulp.C.extreme.pulp.Club.attack', 'C.extreme.pulp.Club.attack', 1, action,
         'Tick Brawl (yours)', 'hero', 'tick:brawl')
    show('rolls.tick_clairvoyance_yours.pulp', 'C.psychic.after.15', 5, action,
         'Tick Clairvoyance (yours)', 'hero', 'tick:clairvoyance')
    show('rolls.tick_clairvoyance_after_payment.pulp', 'C.psychic.after.15', 3, action,
         'Tick Clairvoyance after payment', 'hero', 'tick:clairvoyance')
    show('rolls.tick_divination_yours.pulp', 'roll_offers.power.paid', 3, action,
         'Tick Divination (yours)', 'hero', 'tick:divination')
    show('rolls.tick_divination_after_payment.pulp', 'roll_offers.power.paid', 1, action,
         'Tick Divination after payment', 'hero', 'tick:divination')
    show('rolls.tick_first_aid_yours.std', 'A.hourly.100', 2, action,
         'Tick First Aid (yours)', 'peer', 'tick:first_aid', std=True)
    show('rolls.tick_first_aid_yours.pulp', 'C.heal.pulp.First-Aid.same.30', 2, action,
         'Tick First Aid (yours)', 'peer', 'tick:first_aid')
    show('rolls.tick_handgun_yours.std', 'A.post.single.7e.above', 1, action,
         'Tick Handgun (yours)', 'peer', 'tick:handgun', std=True)
    show('rolls.tick_handgun_yours.pulp', 'A.post.single.armour0.early', 1, action,
         'Tick Handgun (yours)', 'peer', 'tick:handgun')
    show('rolls.tick_intimidate_yours.pulp', 'B.effect.answer-2', 3, action,
         'Tick Intimidate (yours)', 'hero', 'tick:intimidate')
    show('rolls.tick_medicine_yours.std', 'C.heal.7e.Medicine.same.30', 2, action,
         'Tick Medicine (yours)', 'peer', 'tick:medicine', std=True)
    show('rolls.tick_medicine_yours.pulp', 'C.heal.pulp.Medicine.same.30', 2, action,
         'Tick Medicine (yours)', 'peer', 'tick:medicine')
    show('rolls.tick_psychoanalysis_yours.std', 'C.therapy.7e.treat', 3, action,
         'Tick Psychoanalysis (yours)', 'hero', 'tick:psychoanalysis', std=True)
    show('rolls.tick_psychoanalysis_yours.pulp', 'C.therapy.pulp.treat', 3, action,
         'Tick Psychoanalysis (yours)', 'hero', 'tick:psychoanalysis')
    show('rolls.tick_psychology_yours.pulp', 'C.combined.0.both.tick', 1, action,
         'Tick Psychology (yours)', 'hero', 'tick:psychology')
    show('rolls.spot.pulp', 'C.augment.10.11.read', 1, action, 'Tick Spot Hidden (yours)', 'hero', 'tick:spot_hidden')
    show('rolls.spot.std', 'C.luck.7e.20.extreme', 1, action,
         'Tick Spot Hidden (yours)', 'hero', 'tick:spot_hidden', std=True)
    show('rolls.tick_spot_hidden_electronics_yours.pulp', 'roll_offers.combined', 1, action,
         'Tick Spot Hidden + Electronics (yours)', 'hero', 'tick:spot_hidden+electronics')
    show('rolls.tick_spot_hidden_psychology_yours.std', 'R.rolls.combined-tick.old.7e', 1, action,
         'Tick Spot Hidden + Psychology (yours)', 'hero', 'tick:spot_hidden+psychology', std=True)
    show('rolls.tick_spot_hidden_psychology_yours.pulp', 'R.rolls.combined-tick.old.pulp', 1, action,
         'Tick Spot Hidden + Psychology (yours)', 'hero', 'tick:spot_hidden+psychology')
    show('rolls.tick_survival_reefs_spot_hidden_yours.pulp', 'roll_offers.specialization', 1, action,
         'Tick Survival (Reefs) + Spot Hidden (yours)', 'hero', 'tick:survival__reefs+spot_hidden')
    show('rolls.tick_telekinesis_yours.pulp', 'pending_answers.live.psychic.amount', 7, action,
         'Tick Telekinesis (yours)', 'hero', 'tick:telekinesis')
    show('rolls.tick_telekinesis_after_payment.pulp', 'pending_answers.live.psychic.amount', 3, action,
         'Tick Telekinesis after payment', 'hero', 'tick:telekinesis')
    show('rolls.tick_throw_yours.std', 'A.post.blast.7e.above', 1, action,
         'Tick Throw (yours)', 'peer', 'tick:throw', std=True)
    show('rolls.tick_throw_yours.pulp', 'A.post.blast.armour0.early', 1, action,
         'Tick Throw (yours)', 'peer', 'tick:throw')
    show('rolls.孤注一掷.pulp_zh', 'B.luck.zh', 1, action, '孤注一掷', 'hero', 'form:Push|孤注一掷', zh=True)
    show('rolls.孤注一掷.std_zh', 'B.aid.zh', 2, action, '孤注一掷', 'peer', 'form:Push|孤注一掷', std=True, zh=True)
    show('rolls.标记侦查成长_本人.pulp_zh', 'C.skill.zh.1', 1, action, '标记侦查成长（本人）', 'hero', 'tick:spot_hidden', zh=True)
    show('rolls.标记手枪成长_本人.pulp_zh', 'A.post.single.zh', 1, action, '标记手枪成长（本人）', 'peer', 'tick:handgun', zh=True)
    show('rolls.标记投掷成长_本人.pulp_zh', 'A.post.blast.zh', 1, action, '标记投掷成长（本人）', 'peer', 'tick:throw', zh=True)
    show('rolls.标记斗殴成长_本人.pulp_zh', 'a_rolls.checks.zh', 5, action, '标记斗殴成长（本人）', 'hero', 'tick:brawl', zh=True)
    action = 'engine.discord.action_groups.press,custom=jg:p'
    show('rolls.push.pulp.C.augment.10.24.read', 'C.augment.10.24.read', 2, action, 'Push', 'hero', 'form:Push|孤注一掷')
    show('rolls.push.std.C.skill.7e.fail', 'C.skill.7e.fail', 2, action, 'Push', 'hero', 'form:Push|孤注一掷', std=True)
    show('rolls.tick_brawl_yours.std.C.extreme.7e.Club.attack.hero', 'C.extreme.7e.Club.attack', 3, action,
         'Tick Brawl (yours)', 'hero', 'tick:brawl', std=True)
    show('rolls.tick_brawl_yours.pulp.C.extreme.pulp.Club.attack.hero', 'C.extreme.pulp.Club.attack', 3, action,
         'Tick Brawl (yours)', 'hero', 'tick:brawl')
    show('rolls.tick_clairvoyance_yours.pulp.C.psychic.after.15', 'C.psychic.after.15', 7, action,
         'Tick Clairvoyance (yours)', 'hero', 'tick:clairvoyance')
    show('rolls.tick_divination_yours.pulp.roll_offers.power.paid', 'roll_offers.power.paid', 2, action,
         'Tick Divination (yours)', 'hero', 'tick:divination')
    show('rolls.tick_first_aid_yours.std.C.heal.7e.First-Aid.same.30', 'C.heal.7e.First-Aid.same.30', 5, action,
         'Tick First Aid (yours)', 'peer', 'tick:first_aid', std=True)
    show('rolls.tick_first_aid_yours.pulp.C.heal.pulp.First-Aid.same.30', 'C.heal.pulp.First-Aid.same.30', 5, action,
         'Tick First Aid (yours)', 'peer', 'tick:first_aid')
    show('rolls.tick_handgun_yours.std.R.fight.attack.old.7e', 'R.fight.attack.old.7e', 3, action,
         'Tick Handgun (yours)', 'peer', 'tick:handgun', std=True)
    show('rolls.tick_handgun_yours.pulp.R.fight.attack.old.pulp', 'R.fight.attack.old.pulp', 3, action,
         'Tick Handgun (yours)', 'peer', 'tick:handgun')
    show('rolls.tick_medicine_yours.std.C.heal.7e.Medicine.same.30', 'C.heal.7e.Medicine.same.30', 5, action,
         'Tick Medicine (yours)', 'peer', 'tick:medicine', std=True)
    show('rolls.tick_medicine_yours.pulp.C.heal.pulp.Medicine.same.30', 'C.heal.pulp.Medicine.same.30', 5, action,
         'Tick Medicine (yours)', 'peer', 'tick:medicine')
    show('rolls.tick_psychoanalysis_yours.std.C.therapy.7e.treat', 'C.therapy.7e.treat', 6, action,
         'Tick Psychoanalysis (yours)', 'hero', 'tick:psychoanalysis', std=True)
    show('rolls.tick_psychoanalysis_yours.pulp.C.therapy.pulp.treat', 'C.therapy.pulp.treat', 6, action,
         'Tick Psychoanalysis (yours)', 'hero', 'tick:psychoanalysis')
    show('rolls.tick_psychology_yours.pulp.C.combined.0.both.push', 'C.combined.0.both.push', 4, action,
         'Tick Psychology (yours)', 'hero', 'tick:psychology')
    show('rolls.tick_spot_hidden_yours.pulp.C.augment.10.11.read', 'C.augment.10.11.read', 2, action,
         'Tick Spot Hidden (yours)', 'hero', 'tick:spot_hidden')
    show('rolls.tick_spot_hidden_yours.std.R.rolls.tick.rolls.7e', 'R.rolls.tick.rolls.7e', 3, action,
         'Tick Spot Hidden (yours)', 'hero', 'tick:spot_hidden', std=True)
    show('rolls.tick_spot_hidden_psychology_yours.std.R.rolls.combined-tick.rolls.7e', 'R.rolls.combined-tick.rolls.7e', 3, action,
         'Tick Spot Hidden + Psychology (yours)', 'hero', 'tick:spot_hidden+psychology', std=True)
    show('rolls.tick_spot_hidden_psychology_yours.pulp.R.rolls.combined-tick.rolls.pulp', 'R.rolls.combined-tick.rolls.pulp', 3, action,
         'Tick Spot Hidden + Psychology (yours)', 'hero', 'tick:spot_hidden+psychology')
    show('rolls.tick_submachine_gun_yours.std', 'R.fight.auto.old.7e', 4, action,
         'Tick Submachine Gun (yours)', 'peer', 'tick:submachine_gun', std=True)
    show('rolls.tick_submachine_gun_yours.pulp', 'R.fight.auto.old.pulp', 4, action,
         'Tick Submachine Gun (yours)', 'peer', 'tick:submachine_gun')
    show('rolls.tick_throw_yours.std.R.fight.blast.old.7e', 'R.fight.blast.old.7e', 13, action,
         'Tick Throw (yours)', 'peer', 'tick:throw', std=True)
    show('rolls.tick_throw_yours.pulp.R.fight.blast.old.pulp', 'R.fight.blast.old.pulp', 13, action,
         'Tick Throw (yours)', 'peer', 'tick:throw')
    show('rolls.孤注一掷.pulp_zh.C.skill.zh.61', 'C.skill.zh.61', 2, action, '孤注一掷', 'hero', 'form:Push|孤注一掷', zh=True)
    show('rolls.标记手枪成长_本人.pulp_zh.damage_offers.restart.zh', 'damage_offers.restart.zh', 6, action,
         '标记手枪成长（本人）', 'peer', 'tick:handgun', zh=True)
    action = 'engine.discord.contests.AnswerForm'
    show('rolls.roll_against.pulp', 'contests.marks', 2, action,
         'Roll against #⟨⟩', 'peer', 'opposed', fields={'subject': 'Dodge', 'dice': '0'})
    show('rolls.roll_against.std', 'C.opposed.7e.critical.CON', 2, action,
         'Roll against #⟨⟩', 'peer', 'opposed', fields={'subject': 'Dodge', 'dice': '0'}, std=True)
    show('rolls.对抗第_号检定.pulp_zh', 'attack_start.dodge', 3, action,
         '对抗第 #⟨⟩ 号检定', 'peer', 'opposed', fields={'subject': 'Dodge', 'dice': '0'}, zh=True)
    action = 'engine.discord.contests.Invitation.open,custom=against'
    show('rolls.roll_against.std.A.post.npc-attack.7e.above', 'A.post.npc-attack.7e.above', 1, action,
         'Roll against', 'peer', 'form:Roll_against|对抗', std=True, alternate="third")
    show('rolls.roll_against.pulp.A.post.npc-attack.armour0.early', 'A.post.npc-attack.armour0.early', 1, action,
         'Roll against', 'peer', 'form:Roll_against|对抗', alternate="third")
    show('rolls.对抗.pulp_zh', 'attack_start.dodge', 1, action,
         '对抗', 'peer', 'form:Roll_against|对抗', zh=True, alternate="third")
