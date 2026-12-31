"""Additional captions first reached by a successful play case."""


def register(after):
    action = 'apps.discord_bot.play.combat.damage_views._press.<locals>.cb'
    after('combat.pick_the_weapon.pulp_zh', 'combat.more.revolver.pulp_zh',
          action, 'Roll damage: .38 revolver / 掷伤害：.38 revolver', 'dice damage:11', who='hero',
          alternate="keeper")
    after('combat.pick_a_weapon_from_the_list.pulp_zh', 'combat.more.flintlock_both.pulp_zh',
          action, 'Roll damage: Flintlock pistol / 掷伤害：Flintlock pistol', 'dice damage:9', who='hero',
          alternate="keeper")
    after('combat.从列表中选择武器.pulp_zh', 'combat.more.flintlock.pulp_zh',
          action, '掷伤害：燧发手枪', 'dice damage:9', who='hero', alternate="keeper")
    action = 'apps.discord_bot.play.combat.weapon_pick_views.AddView._no'
    after('combat.pick_a_weapon_from_the_list.pulp_zh', 'combat.more.decline.pulp_zh',
          action, 'Not now / 暂不', 'declined', who='hero')
    action = 'apps.discord_bot.play.combat.weapon_pick_views.AddView._yes'
    after('combat.pick_a_weapon_from_the_list.pulp_zh', 'combat.more.add.pulp_zh',
          action, 'Add to the sheet / 添加到角色卡', 'weapon:Flintlock', who='hero')
    action = 'apps.discord_bot.play.rolls.improvement_views.SelfHelpView._press.<locals>.cb,stored=self_help'
    after('rolls.development.pulp_zh', 'rolls.more.key.pulp_zh',
          action, '用商定的关键联系掷骰（+1 奖励骰）', 'dice event:self_help_succeeded san:1', who='hero', alternate="keeper")
    after('rolls.development.pulp_zh', 'rolls.more.self_help.pulp_zh',
          action, '自我疗愈', 'dice event:self_help_succeeded san:1', who='hero', alternate="keeper")
    after('rolls.development.pulp_zh', 'rolls.more.skip.pulp_zh',
          action, '跳过自我疗愈', 'event:self_help_skipped', who='hero', alternate="keeper")
    action = 'apps.discord_bot.play.rolls.luck_offers.LuckMenu._press,custom=jg:p,stored=luck'
    after('luck.spend_luck_before_healing_next_roll_or.pulp.R.hurt.aid.old.pulp', 'luck.more.extreme_13_luck.pulp',
          action, 'Extreme: −13 Luck', 'price', who='peer')
    after('luck.spend_luck_before_healing_next_roll_or.std.R.hurt.aid.old.7e', 'luck.more.extreme_13_luck.std',
          action, 'Extreme: −13 Luck', 'price', who='peer')
    after('luck.spend_luck_before_healing_next_roll_or.pulp', 'luck.more.extreme_18_luck.pulp',
          action, 'Extreme: −18 Luck', 'price', who='peer')
    after('luck.spend_luck_before_healing_next_roll_or.std', 'luck.more.extreme_18_luck.std',
          action, 'Extreme: −18 Luck', 'price', who='peer')
    after('combat.spend_luck_on_a_roll.pulp', 'luck.more.extreme_19_luck.pulp',
          action, 'Extreme: −19 Luck', 'price', who='peer')
    after('combat.spend_luck_on_a_roll.std', 'luck.more.extreme_19_luck.std',
          action, 'Extreme: −19 Luck', 'price', who='peer')
    after('luck.spend_luck_before_damage_next_roll_or.pulp', 'luck.more.extreme_7_luck.pulp',
          action, 'Extreme: −7 Luck', 'price', who='peer')
    after('luck.spend_luck_before_damage_next_roll_or.std', 'luck.more.extreme_7_luck.std',
          action, 'Extreme: −7 Luck', 'price', who='peer')
    after('luck.spend_luck_before_damage_next_roll_or.pulp', 'luck.more.hard_1_luck.pulp',
          action, 'Hard: −1 Luck', 'price', who='peer')
    after('luck.spend_luck_before_damage_next_roll_or.std', 'luck.more.hard_1_luck.std',
          action, 'Hard: −1 Luck', 'price', who='peer')
    after('luck.spend_luck_30_min_or_until_your_next_r.std.C.skill.7e.fail', 'luck.more.hard_50_luck.std',
          action, 'Hard: −50 Luck', 'price', who='hero')
    after('luck.spend_luck_30_min_or_until_your_next_r.std.C.skill.7e.fail', 'luck.more.regular_20_luck.std',
          action, 'Regular: −20 Luck', 'price', who='hero')
    after('luck.spend_luck_erin.pulp', 'luck.more.regular_25_luck.pulp',
          action, 'Regular: −25 Luck', 'price', who='peer')
    after('luck.spend_luck_fin.std', 'luck.more.regular_25_luck.std',
          action, 'Regular: −25 Luck', 'price', who='peer')
    after('luck.spend_luck_30_min_or_until_your_next_r.pulp.C.augment.10.24.read', 'luck.more.to_a_fifth_of_the_skill_12_luck.pulp',
          action, 'to a fifth of the skill: −12 Luck', 'price', who='hero')
    after('luck.spend_luck.pulp', 'luck.more.to_both_numbers_1_luck.pulp',
          action, 'to both numbers: −1 Luck', 'price', who='hero')
    after('luck.spend_luck_30_min_or_until_your_next_r.pulp.C.augment.10.24.read', 'luck.more.to_both_numbers_14_luck.pulp',
          action, 'to both numbers: −14 Luck', 'price', who='hero')
    after('luck.消耗幸运_30_分钟内且在掷伤害或下次掷骰前.pulp_zh', 'luck.more.困难_1_幸运.pulp_zh',
          action, '困难：−1 幸运', 'price', who='peer')
    after('luck.消耗幸运.pulp_zh.attack_start.dodge', 'luck.more.困难_4_幸运.pulp_zh',
          action, '困难：−4 幸运', 'price', who='hero')
    after('luck.消耗幸运_30_分钟内且在下次掷骰前.std_zh', 'luck.more.困难_50_幸运.std_zh',
          action, '困难：−50 幸运', 'price', who='peer')
    after('luck.消耗幸运_30_分钟内且在下次掷骰前.std_zh', 'luck.more.常规_20_幸运.std_zh',
          action, '常规：−20 幸运', 'price', who='peer')
    after('luck.erin.pulp_zh', 'luck.more.极难_11_幸运.pulp_zh',
          action, '极难：−11 幸运', 'price', who='peer')
    after('luck.消耗幸运.pulp_zh', 'luck.more.极难_13_幸运.pulp_zh',
          action, '极难：−13 幸运', 'price', who='hero')
    after('luck.消耗幸运.pulp_zh.attack_start.dodge', 'luck.more.极难_22_幸运.pulp_zh',
          action, '极难：−22 幸运', 'price', who='hero')
    after('luck.消耗幸运_30_分钟内且在掷伤害或下次掷骰前.pulp_zh', 'luck.more.极难_7_幸运.pulp_zh',
          action, '极难：−7 幸运', 'price', who='peer')
    action = 'apps.discord_bot.play.rolls.roll_views.RollActionsView._next.<locals>.cb'
    after('rolls.孤注一掷_先与守秘人商定后果.std_zh', 'wounds.more.heal.std_zh',
          action, '治疗', 'open:heal', who='peer')
    action = 'apps.discord_bot.play.sanity.insane_talent_draw.insane_talent_view.<locals>.add,stored=san.add'
    after('luck.roll_an_insane_talent_keeper.pulp', 'luck.more.strength.pulp',
          action, 'Add Insane strength to Ada', 'talent:insane_strength', who='hero')
    after('luck.掷疯狂天赋_守秘人.pulp_zh', 'luck.more.strength.pulp_zh',
          action, '将 Insane strength 添加给 Ada', 'talent:insane_strength', who='hero')
    action = 'apps.discord_bot.play.sanity.sanity_loss_views.SanityLossModal,stored=loss'
    after('luck.理智损失_守秘人.pulp_zh', 'luck.more.loss.pulp_zh',
          action, '理智损失：Ada', 'loss:5', who='keeper', fields={"loss": "5/5", "creature": ""},
          alternate="assistant")
    action = 'engine.discord.action_groups.press,custom=jg:c'
    after('combat.pick_the_weapon.pulp_zh', 'rolls.more.handgun.pulp_zh',
          action, 'Tick Handgun · 手枪 (yours) / 标记Handgun · 手枪成长（本人）', 'tick:handgun', who='hero')
    after('rolls.孤注一掷_先与守秘人商定后果.std_zh', 'rolls.more.first_aid.std_zh',
          action, '标记急救成长（本人）', 'tick:first_aid', who='peer')
    after('pulp.不用该天赋掷骰.pulp_zh', 'rolls.more.intimidate.pulp_zh',
          action, '标记恐吓成长（本人）', 'tick:intimidate', who='hero')
    action = 'engine.discord.decisions._live,custom=jd:amnesia'
    after('luck.掷总结疯狂发作_守秘人.pulp_zh', 'tables.more.crisis.pulp_zh',
          action, '危机：幸运检定', 'dice event:amnesia_luck', who='hero')

    action = 'engine.discord.action_groups.ReopenForm.__init__.<locals>.reopen'
    after('luck.more.loss.pulp_zh', 'rolls.more.reopen.pulp_zh', action, '重新打开表单', 'form:理智损失', recovered=True)
    after('luck.loss.pulp', 'rolls.more.loss.pulp', action, 'Reopen form', 'form:Sanity_loss', recovered=True)
    after('luck.sanity_loss_bob.std', 'rolls.more.loss.std', action, 'Reopen form', 'form:Sanity_loss', recovered=True)
    after('luck.sanity_loss_bob.std_zh', 'rolls.extra.loss.std_zh', action, '重新打开表单', 'form:理智损失', recovered=True)
    after('luck.sanity_loss_bob.std_zh', 'luck.roll_int_bob.std_zh',
          'apps.discord_bot.play.sanity.sanity_day_views.SanityButtons._int,stored=int',
          '进行智力检定：Bob', 'roll:INT event:sanity_int', who='hero', alternate="keeper", feed=(9, 9))
    after('combat.attacker_s_damage_bonus.pulp', 'rolls.more.bonus.pulp', action, 'Reopen form',
          'form:damage_bonus', recovered=True)
    after('pulp.pay_the_power_s_cost.pulp', 'rolls.more.amount.pulp', action, 'Reopen form',
          'form:Pay_the_power', recovered=True)
    for rules in ('std', 'pulp'):
        after('combat.roll_npc_damage.' + rules, 'rolls.more.npc.' + rules, action, 'Reopen form',
              'form:Roll_NPC_damage', recovered=True)
    action = 'engine.discord.decisions._live,custom=jd:damage.post'
    after('combat.more.revolver.pulp_zh', 'combat.more.armour.pulp_zh',
          action, 'Armour (Keeper) / 护甲（守秘人）', 'form:Armour|攻击', who='keeper', alternate="assistant")
    after('combat.more.revolver.pulp_zh', 'combat.more.apply.pulp_zh',
          action, 'Apply to… (Keeper) / 结算给……（守秘人）', 'open:damage.target', who='keeper', alternate="assistant")
    after('wounds.more.heal.std_zh', 'wounds.more.patient.std_zh',
          'apps.discord_bot.play.wounds.heal_views.HealPickView._picked,stored=heal',
          '选择要治疗的调查员', 'event:pulp_heal hp:1')
    after('tables.more.crisis.pulp_zh', 'tables.more.receipt.pulp_zh',
          'engine.discord.decisions._live,custom=jd:amnesia', '查看结果', 'result:幸运检定')

    after('wounds.more.patient.std_zh', 'wounds.more.hourly.std_zh',
          'apps.discord_bot.play.wounds.wound_views.StabilisedView._con,stored=con.hourly',
          '体质检定（每小时）', 'roll:CON event:judged_roll', who='hero', alternate='keeper')

    after('luck.reduce_with_luck.pulp_zh', 'luck.more.confirm.pulp_zh',
          'apps.discord_bot.posts.panels.ConfirmView._confirm,stored=reduce',
          '确认', 'event:pulp_halve_sanity payment:-6 san:2')
    after('luck.reduce_with_luck.pulp_zh', 'luck.more.cancel.pulp_zh',
          'apps.discord_bot.posts.panels.ConfirmView._cancel,stored=reduce',
          '取消', 'cancel:reduce')
