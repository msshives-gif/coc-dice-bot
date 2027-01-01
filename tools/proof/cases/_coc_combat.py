"""Combat controls. Each setup names an existing story and the step that publishes the offer."""


def register(show):
    action = 'apps.discord_bot.play.combat.ammo_views.ReloadView._back'
    show('combat.back.std', 'E.7e.table.reload.en', 7, action, 'Back', 'hero', 'buttons:Weapons|武器', std=True)
    show('combat.back.pulp', 'E.pulp.table.reload.en', 7, action, 'Back', 'hero', 'buttons:Weapons|武器')
    show('combat.返回.std_zh', 'E.7e.table.reload.zh', 7, action, '返回', 'hero', 'buttons:Weapons|武器', std=True, zh=True)
    show('combat.返回.pulp_zh', 'E.pulp.table.reload.zh', 7, action, '返回', 'hero', 'buttons:Weapons|武器', zh=True)
    action = 'apps.discord_bot.play.combat.ammo_views.ReloadView.ask'
    show('combat.load_one.pulp', 'attack_start.one', 3, action, '+1', 'hero', 'ammo:1')
    show('combat.load_one.pulp_zh', 'E.pulp.table.reload.zh', 7, action, '+1', 'hero', 'ammo:13', zh=True)
    show('combat.load_one.std', 'E.7e.table.reload.en', 7, action, '+1', 'hero', 'ammo:13', std=True)
    show('combat.load_one.std_zh', 'E.7e.table.reload.zh', 7, action, '+1', 'hero', 'ammo:13', std=True, zh=True)
    show('combat.load_two.pulp', 'attack_start.one', 3, action, '+2', 'hero', 'ammo:2')
    show('combat.load_two.pulp_zh', 'E.pulp.table.reload.zh', 7, action, '+2', 'hero', 'ammo:14', zh=True)
    show('combat.load_two.std', 'E.7e.table.reload.en', 7, action, '+2', 'hero', 'ammo:14', std=True)
    show('combat.load_two.std_zh', 'E.7e.table.reload.zh', 7, action, '+2', 'hero', 'ammo:14', std=True, zh=True)
    show('combat.full_out_of_the_fight_or_a_magazine_ch.pulp', 'attack_start.one', 3, action,
         'Full (out of the fight, or a magazine change)', 'hero', 'ammo:6')
    show('combat.full_out_of_the_fight_or_a_magazine_ch.std', 'E.7e.table.reload.en', 7, action,
         'Full (out of the fight, or a magazine change)', 'hero', 'ammo:18', std=True)
    show('combat.reload_38_revolver.pulp', 'table_controls.ammo', 5, action,
         'Reload .38 revolver', 'hero', 'form:Magazine')
    show('combat.reload_empty.pulp', 'attack_start.old_reload', 1, action, 'Reload Empty', 'hero', 'form:Magazine')
    show('combat.装满_战斗外或更换弹匣.std_zh', 'E.7e.table.reload.zh', 7, action,
         '装满（战斗外或更换弹匣）', 'hero', 'ammo:18', std=True, zh=True)
    show('combat.装满_战斗外或更换弹匣.pulp_zh', 'E.pulp.table.reload.zh', 7, action,
         '装满（战斗外或更换弹匣）', 'hero', 'ammo:18', zh=True)
    action = 'apps.discord_bot.play.combat.ammo_views.SizeModal'
    show('combat.magazine_38_revolver.std', 'E.7e.table.reload.en', 6, action,
         'Magazine: .38 revolver', 'hero', 'reload:18', fields={'#0': '18'}, std=True)
    show('combat.magazine_38_revolver.pulp', 'E.pulp.table.reload.en', 6, action,
         'Magazine: .38 revolver', 'hero', 'reload:18', fields={'#0': '18'})
    show('combat.magazine_empty.pulp', 'attack_start.old_reload', 2, action,
         'Magazine: Empty', 'hero', 'reload:6', fields={'#0': '6'})
    show('combat.refill_darts.pulp', 'weapon_lists.sections.reload.size', 11, action,
         'Refill Darts', 'hero', 'ammo:6', fields={'#0': '6'})
    show('combat.38_revolver.std_zh', 'E.7e.table.reload.zh', 6, action,
         '弹匣：.38 revolver', 'hero', 'reload:18', fields={'#0': '18'}, std=True, zh=True)
    show('combat.38_revolver.pulp_zh', 'E.pulp.table.reload.zh', 6, action,
         '弹匣：.38 revolver', 'hero', 'reload:18', fields={'#0': '18'}, zh=True)
    action = 'apps.discord_bot.play.combat.ammo_views.TargetView._same'
    show('combat.one_target.pulp', 'table_controls.same', 1, action,
         'One target', 'hero', 'dice damage:24+24 fact:roll')
    action = 'apps.discord_bot.play.combat.ammo_views.TargetView._two'
    show('combat.two_targets.pulp', 'table_controls.same', 1, action,
         'Two targets', 'hero', 'dice damage:24+24 fact:roll')
    action = 'apps.discord_bot.play.combat.apply_views.ApplyPickView.__init__.<locals>.more,stored=damage.target'
    show('combat.more_targets.std', 'crowded', 3, action, 'More targets', 'keeper', 'more', std=True,
          alternate="assistant")
    action = 'apps.discord_bot.play.combat.apply_views.ApplyPickView._picked,stored=damage.target'
    show('combat.apply_the_damage_to_whom.std', 'A.post.auto.7e.below', 2, action,
         'Apply the damage to whom?', 'keeper', 'applied hp:hit8', std=True, alternate="assistant")
    show('combat.apply_the_damage_to_whom.pulp', 'A.post.auto.armour0.fail', 2, action,
         'Apply the damage to whom?', 'keeper', 'open:damage.resist pending:8+6+5', alternate="assistant")
    show('combat.将伤害结算给谁.pulp_zh', 'B.ring.zh', 3, action, '将伤害结算给谁？', 'keeper', 'open:damage.ring', zh=True,
          alternate="assistant")
    action = 'apps.discord_bot.play.combat.apply_views.AutoTargetPickView._picked,stored=damage.auto'
    show('combat.auto_target.std', 'A.post.sweep.7e.below', 3, action, '', 'keeper', 'applied hp:hit', std=True,
          alternate="assistant")
    show('combat.auto_target.pulp', 'A.post.sweep.armour0.fail', 3, action, '', 'keeper', 'open:damage.resist pending:7+7',
          alternate="assistant")
    show('combat.auto_target.pulp_zh', 'A.post.sweep.zh', 5, action, '', 'keeper', 'open:damage.resist pending:5+5', zh=True,
          alternate="assistant")
    action = 'apps.discord_bot.play.combat.apply_views.BlastPickView.__init__.<locals>.pick,stored=damage.ring'
    show('combat.full_23.std', 'A.post.blast.7e.below', 4, action, 'Full (23)', 'keeper', 'ring:1 hp:ring', std=True,
          alternate="assistant")
    show('combat.full_23.pulp', 'A.post.blast.armour0.fail', 4, action,
         'Full (23)', 'keeper', 'ring:1 open:damage.resist', alternate="assistant")
    show('combat.half_11.std', 'A.post.blast.7e.below', 4, action, 'Half (11)', 'keeper', 'ring:2 hp:ring', std=True,
          alternate="assistant")
    show('combat.half_11.pulp', 'A.post.blast.armour0.fail', 4, action,
         'Half (11)', 'keeper', 'ring:2 open:damage.resist', alternate="assistant")
    show('combat.quarter_5.std', 'A.post.blast.7e.below', 4, action, 'Quarter (5)', 'keeper', 'ring:4 hp:ring', std=True,
          alternate="assistant")
    show('combat.quarter_5.pulp', 'A.post.blast.armour0.fail', 4, action,
         'Quarter (5)', 'keeper', 'ring:4 open:damage.resist', alternate="assistant")
    show('combat.一半_11.pulp_zh', 'B.ring.zh', 4, action, '一半（11）', 'keeper', 'ring:2 hp:ring', zh=True,
          alternate="assistant")
    show('combat.全额_23.pulp_zh', 'B.ring.zh', 4, action, '全额（23）', 'keeper', 'ring:1 hp:ring', zh=True,
          alternate="assistant")
    show('combat.四分之一_5.pulp_zh', 'B.ring.zh', 4, action, '四分之一（5）', 'keeper', 'ring:4 hp:ring', zh=True,
          alternate="assistant")
    action = 'apps.discord_bot.play.combat.apply_views.HitPickView._picked,stored=damage.hits'
    show('combat.pick_the_hits_for_this_participant.std', 'A.post.shots.7e.below', 3, action,
         'Pick the hits for this participant', 'keeper', 'applied hp:hit', std=True, alternate="assistant")
    show('combat.pick_the_hits_for_this_participant.pulp', 'A.post.shots.armour0.fail', 3, action,
         'Pick the hits for this participant', 'keeper', 'open:damage.resist pending:5', alternate="assistant")
    action = 'apps.discord_bot.play.combat.combat_luck_views._SetPick._pick'
    show('combat.choose_shot.pulp', 'B.set-luck.answer-1', 2, action, '', 'peer', 'open:luck')
    action = 'apps.discord_bot.play.combat.combat_luck_views._press_set_luck'
    show('combat.spend_luck_on_a_roll.std', 'A.post.auto.7e.above', 1, action,
         'Spend Luck on a roll…', 'peer', 'open:luck', std=True)
    show('combat.spend_luck_on_a_roll.pulp', 'A.post.auto.armour0.early', 1, action,
         'Spend Luck on a roll…', 'peer', 'open:luck')
    show('combat.对某次掷骰花费幸运.pulp_zh', 'A.post.sweep.zh', 1, action, '对某次掷骰花费幸运…', 'peer', 'menu', zh=True)
    action = 'apps.discord_bot.play.combat.combat_luck_views.set_buttons.<locals>.add.<locals>.<lambda>'
    show('combat.ignore_the_fumble_of_shot_1_10_luck.pulp', 'table_controls.fumble', 1, action,
         'Ignore the fumble of shot 1 (10 Luck)', 'hero', 'open:spend')
    action = 'apps.discord_bot.play.combat.combat_views.DamageView._tick,stored=tick'
    show('combat.tick_handgun.std', 'A.post.shots.7e.above', 1, action,
         'Tick Handgun (yours)', 'peer', 'tick:handgun', std=True)
    show('combat.tick_handgun.pulp', 'A.post.shots.armour0.early', 1, action,
         'Tick Handgun (yours)', 'peer', 'tick:handgun')
    show('combat.tick_rifle_shotgun_yours.pulp', 'table_controls.same', 2, action,
         'Tick Rifle/Shotgun (yours)', 'hero', 'tick:rifle_shotgun')
    show('combat.tick_submachine_gun_yours.std', 'A.post.auto.7e.above', 1, action,
         'Tick Submachine Gun (yours)', 'peer', 'tick:submachine_gun', std=True)
    show('combat.tick_submachine_gun_yours.pulp', 'A.post.auto.armour0.early', 1, action,
         'Tick Submachine Gun (yours)', 'peer', 'tick:submachine_gun')
    show('combat.标记冲锋枪成长_本人.pulp_zh', 'A.post.sweep.zh', 1, action,
         '标记冲锋枪成长（本人）', 'peer', 'tick:submachine_gun', zh=True)
    action = 'apps.discord_bot.play.combat.damage_views.BonusModal,key=pick,stored=bonus'
    show('combat.attacker_s_damage_bonus.pulp', 'pending_answers.live.bonus', 2, action,
         "Attacker's damage bonus", 'keeper', 'dice damage:2', fields={'bonus': '1D4'})
    action = 'apps.discord_bot.play.combat.damage_views.NpcDamageModal,stored=npc'
    show('combat.roll_npc_damage.std', 'A.post.npc-attack.7e.above', 5, action,
         'Roll NPC damage', 'keeper', 'dice damage:7',
         fields={'formula': '1d6', 'impales': True, 'last_bonus': False}, std=True, alternate="assistant")
    show('combat.roll_npc_damage.pulp', 'A.post.npc-attack.armour0.early', 5, action,
         'Roll NPC damage', 'keeper', 'dice damage:7',
         fields={'formula': '1d6', 'impales': True, 'last_bonus': False}, alternate="assistant")
    action = 'apps.discord_bot.play.combat.damage_views._press.<locals>.cb'
    show('combat.roll_npc_damage.pulp.attack_start.personal', 'attack_start.personal', 6, action,
         'Roll NPC damage', 'peer', 'form:Roll_NPC open:npc')
    show('combat.roll_npc_damage_keeper.std', 'A.post.npc-attack.7e.above', 4, action,
         'Roll NPC damage (Keeper)', 'keeper', 'form:Roll_NPC open:npc', std=True, alternate="assistant")
    show('combat.roll_npc_damage_keeper.pulp', 'A.post.npc-attack.armour0.early', 4, action,
         'Roll NPC damage (Keeper)', 'keeper', 'form:Roll_NPC open:npc', alternate="assistant")
    show('combat.roll_damage_22_short_automatic.pulp', 'weapon_lists.question.late-form', 4, action,
         'Roll damage: .22 short automatic', 'hero', 'dice damage:7', alternate="keeper")
    show('combat.revolver.std', 'A.post.single.7e.above', 1, action,
         'Roll damage: .38 revolver', 'peer', 'dice damage:1', std=True, alternate="keeper")
    show('combat.revolver.pulp', 'A.post.single.armour0.early', 1, action,
         'Roll damage: .38 revolver', 'peer', 'dice damage:1', alternate="keeper")
    show('combat.roll_damage_blackjack_cosh.pulp', 'pending_answers.live.bonus', 1, action,
         'Roll damage: Blackjack (cosh)', 'keeper', 'form:Attacker open:bonus')
    show('combat.roll_damage_club.std', 'C.extreme.7e.Club.attack', 1, action,
         'Roll damage: Club', 'hero', 'damage:10', std=True, alternate="keeper")
    show('combat.roll_damage_club.pulp', 'C.extreme.pulp.Club.attack', 1, action,
         'Roll damage: Club', 'hero', 'damage:10', alternate="keeper")
    show('combat.roll_damage_empty.pulp', 'attack_start.one', 8, action,
         'Roll damage: Empty', 'hero', 'dice damage:1', alternate="keeper")
    show('combat.roll_damage_flintlock_pistol.pulp', 'weapon_lists.question.other-skill', 6, action,
         'Roll damage: Flintlock pistol', 'hero', 'dice damage:9', alternate="keeper")
    show('combat.roll_damage_hand_grenade_blast_3_yd.std', 'A.post.blast.7e.above', 1, action,
         'Roll damage: Hand grenade (blast 3 yd)', 'peer', 'dice damage:4', std=True, alternate="keeper")
    show('combat.roll_damage_hand_grenade_blast_3_yd.pulp', 'A.post.blast.armour0.early', 1, action,
         'Roll damage: Hand grenade (blast 3 yd)', 'peer', 'dice damage:4', alternate="keeper")
    show('combat.roll_damage_heavy_pistol.std', 'A.threshold.7e.12.0', 1, action,
         'Roll damage: Heavy pistol', 'peer', 'dice damage:3', std=True, alternate="keeper")
    show('combat.roll_damage_heavy_pistol.pulp', 'A.threshold.pulp.11.0', 1, action,
         'Roll damage: Heavy pistol', 'peer', 'dice damage:3', alternate="keeper")
    show('combat.roll_damage_kitchen_knife.std', 'C.extreme.7e.Kitchen.attack', 1, action,
         'Roll damage: Kitchen knife', 'hero', 'dice damage:9', std=True, alternate="keeper")
    show('combat.roll_damage_kitchen_knife.pulp', 'C.extreme.pulp.Kitchen.attack', 1, action,
         'Roll damage: Kitchen knife', 'hero', 'dice damage:9', alternate="keeper")
    show('combat.roll_damage_unarmed.pulp', 'contests.no_tick', 1, action,
         'Roll damage: Unarmed', 'hero', 'dice damage:2', alternate="keeper")
    show('combat.stray_shot_damage_38_revolver.pulp', 'B.shot.answer-2', 3, action,
         'Stray shot damage: .38 revolver', 'hero', 'dice damage:11', alternate="keeper")
    show('combat.38_revolver.pulp_zh.A.post.single.zh', 'A.post.single.zh', 1, action,
         '掷伤害：.38 revolver', 'peer', 'dice damage:1', zh=True, alternate="keeper")
    show('combat.掷伤害_徒手.pulp_zh', 'a_rolls.checks.zh', 5, action, '掷伤害：徒手', 'hero', 'dice damage:2', zh=True,
          alternate="keeper")
    show('combat.掷伤害_手榴弹_爆炸半径3码.pulp_zh', 'A.post.blast.zh', 1, action,
         '掷伤害：手榴弹（爆炸半径3码）', 'peer', 'dice damage:4', zh=True, alternate="keeper")
    action = 'apps.discord_bot.play.combat.damage_views.add_stray_button.<locals>.cb'
    show('combat.stray_shot_damage_38_revolver.pulp.table_controls.stray', 'table_controls.stray', 2, action,
         'Stray shot damage: .38 revolver', 'hero', 'dice damage:11', alternate="keeper")
    action = 'apps.discord_bot.play.combat.soak_views.SoakModal'
    show('combat.soak.pulp', 'A.soak.17', 3, action,
         'Damage this round', 'hero', 'soak:5 hp:-3', fields={'damage': '8', 'off': '5'})
    action = 'apps.discord_bot.play.combat.soak_views.SoakView._open,stored=receipt'
    show('combat.enter_the_damage.pulp', 'A.effect.battered.early', 2, action,
         'Enter the damage', 'hero', 'form:Damage_this')
    action = 'apps.discord_bot.play.combat.weapon_pick_views.AddView._no'
    show('combat.not_now.std', 'A.post.blast.7e.above', 1, action, 'Not now', 'peer', 'declined', std=True)
    show('combat.not_now.pulp', 'A.post.blast.armour0.early', 1, action, 'Not now', 'peer', 'declined')
    show('combat.暂不.pulp_zh', 'A.post.blast.zh', 1, action, '暂不', 'peer', 'declined', zh=True)
    action = 'apps.discord_bot.play.combat.weapon_pick_views.AddView._yes'
    show('combat.add_to_the_sheet.std', 'A.post.blast.7e.above', 1, action,
         'Add to the sheet', 'peer', 'weapon:grenade|手榴弹', std=True)
    show('combat.add_to_the_sheet.pulp', 'A.post.blast.armour0.early', 1, action,
         'Add to the sheet', 'peer', 'weapon:grenade|手榴弹')
    show('combat.添加到角色卡.pulp_zh', 'A.post.blast.zh', 1, action, '添加到角色卡', 'peer', 'weapon:grenade|手榴弹', zh=True)
    action = 'apps.discord_bot.play.rolls.comparisons.ruling.<locals>.judge,key=dodge,stored=defence'
    show('combat.dodged.pulp', 'attack_start.personal', 3, action,
         'Dodged', 'peer', 'answer:dodge fact:defence', other="third", alternate="hero")
    show('combat.dodged_keeper.std', 'A.post.npc-attack.7e.above', 3, action,
         'Dodged (Keeper)', 'keeper', 'answer:dodge fact:defence', std=True, alternate="assistant")
    show('combat.dodged_keeper.pulp', 'A.post.npc-attack.armour0.early', 3, action,
         'Dodged (Keeper)', 'keeper', 'answer:dodge fact:defence', alternate="assistant")
    action = 'apps.discord_bot.play.rolls.comparisons.ruling.<locals>.judge,key=fight_back,stored=defence'
    show('combat.fought_back.pulp', 'attack_start.personal', 3, action,
         'Fought back', 'peer', 'answer:fight_back fact:defence', other="third", alternate="hero")
    show('combat.fought_back_keeper.std', 'A.post.npc-attack.7e.above', 3, action,
         'Fought back (Keeper)', 'keeper', 'answer:fight_back fact:defence', std=True, alternate="assistant")
    show('combat.fought_back_keeper.pulp', 'A.post.npc-attack.armour0.early', 3, action,
         'Fought back (Keeper)', 'keeper', 'answer:fight_back fact:defence', alternate="assistant")
    action = 'apps.discord_bot.play.rolls.comparisons.ruling.<locals>.judge,key=swap,stored=swap'
    show('combat.the_other_side_attacked.pulp', 'attack_start.personal', 3, action,
         'The other side attacked', 'peer', 'answer:swap fact:damage', other="third", alternate="hero")
    show('combat.the_other_side_attacked_keeper.std', 'A.post.npc-attack.7e.above', 3, action,
         'The other side attacked (Keeper)', 'keeper', 'answer:swap fact:damage', std=True, alternate="assistant")
    show('combat.the_other_side_attacked_keeper.pulp', 'A.post.npc-attack.armour0.early', 3, action,
         'The other side attacked (Keeper)', 'keeper', 'answer:swap fact:damage', alternate="assistant")
    action = 'apps.discord_bot.play.rolls.comparisons.ruling.<locals>.judge,key=tie,stored=tie'
    show('combat.spend_3_luck_win_the_tie.pulp', 'ledger_views.refund', 7, action,
         'Spend 3 Luck: win the tie', 'hero', 'price')
    show('combat.spend_4_luck_win_the_tie.pulp', 'C.winner.tie', 4, action,
         'Spend 4 Luck: win the tie', 'peer', 'price')
    action = 'apps.discord_bot.play.rolls.roll_actions.remove_spent'
    show('combat.ignore_the_fumble_10_luck.pulp', 'contests.fumble', 3, action,
         'Ignore the fumble (10 Luck)', 'hero', 'open:spend')
    action = 'apps.discord_bot.play.rolls.roll_views.RollActionsView._next.<locals>.cb'
    show('combat.apply_the_fumble.pulp', 'refused_actions.play.patient', 2, action,
         'Apply the fumble', 'keeper', 'open:therapy', alternate="assistant")
    show('combat.apply_the_fumble.std', 'C.therapy.7e.fumble', 3, action,
         'Apply the fumble', 'keeper', 'open:therapy', std=True, alternate="assistant")
    show('combat.ignore_the_fumble_10_luck.pulp.C.fumble.ignore', 'C.fumble.ignore', 1, action,
         'Ignore the fumble (10 Luck)', 'hero', 'open:spend')
    action = 'engine.discord.attacks.OptionView._back'
    show('combat.back.pulp.attack_start.none', 'attack_start.none', 2, action, 'Back', 'hero', 'stage:main')
    show('combat.back.pulp_zh', 'weapon_lists.bilingual.pages', 7, action, 'Back / 返回', 'hero', 'stage:main', zh=True)
    show('combat.返回.pulp_zh.weapon_lists.modern-miss.zh', 'weapon_lists.modern-miss.zh', 2, action,
         '返回', 'hero', 'stage:main', zh=True)
    action = 'engine.discord.attacks.OptionView._main'
    show('combat.pick_the_weapon.pulp', 'attack_start.changed', 1, action,
         'Pick the weapon', 'hero', 'dice fact:roll answer:selected')
    show('combat.pick_the_weapon.pulp_zh', 'weapon_lists.bilingual.pages', 6, action,
         'Pick the weapon / 选择武器', 'hero', 'dice fact:roll answer:selected', zh=True)
    show('combat.选择武器.pulp_zh', 'weapon_lists.modern-miss.zh', 1, action,
         '选择武器', 'hero', 'dice fact:roll answer:selected', zh=True)
    action = 'engine.discord.attacks.OptionView._move'
    show('combat.clear_search.pulp', 'table_controls.list', 4, action, 'Clear search', 'hero', 'stage:clear')
    show('combat.clear_search.pulp_zh', 'weapon_lists.bilingual.pages', 9, action,
         'Clear search / 清除搜索', 'hero', 'stage:clear', zh=True)
    show('combat.next.pulp', 'table_controls.list', 4, action, 'Next', 'hero', 'stage:next')
    show('combat.next.pulp_zh', 'weapon_lists.bilingual.pages', 9, action,
         'Next / 下一页', 'hero', 'stage:next', zh=True)
    show('combat.pick_a_weapon_from_the_list.pulp', 'attack_start.search', 2, action,
         'Pick a weapon from the list', 'hero', 'dice fact:roll answer:selected')
    show('combat.pick_a_weapon_from_the_list.pulp_zh', 'weapon_lists.bilingual.pages', 7, action,
         'Pick a weapon from the list / 从列表中选择武器', 'hero', 'dice fact:roll answer:selected', zh=True)
    show('combat.previous.pulp', 'table_controls.list', 5, action, 'Previous', 'hero', 'stage:previous')
    show('combat.previous.pulp_zh', 'weapon_lists.bilingual.pages', 10, action,
         'Previous / 上一页', 'hero', 'stage:previous', zh=True)
    show('combat.从列表中选择武器.pulp_zh', 'weapon_lists.modern-miss.zh', 2, action,
         '从列表中选择武器', 'hero', 'dice fact:roll answer:selected', zh=True)
    show('combat.清除搜索.pulp_zh', 'weapon_lists.modern-miss.zh', 4, action, '清除搜索', 'hero', 'stage:clear', zh=True)
    action = 'engine.discord.attacks.OptionView._none'
    show('combat.roll_without_a_weapon.pulp', 'attack_start.none', 2, action,
         'Roll without a weapon', 'hero', 'dice fact:roll answer:selected')
    action = 'engine.discord.attacks.OptionView._search'
    show('combat.search.pulp', 'attack_start.search', 2, action, 'Search', 'hero', 'form:Search|搜索')
    show('combat.search.pulp_zh', 'weapon_lists.bilingual.pages', 7, action,
         'Search / 搜索', 'hero', 'form:Search|搜索', zh=True)
    show('combat.搜索.pulp_zh', 'weapon_lists.modern-miss.zh', 2, action, '搜索', 'hero', 'form:Search|搜索', zh=True)
    action = 'engine.discord.decisions._Form,stored=damage.armour'
    show('combat.armour_between_the_attack_and_the_targ.std', 'A.post.auto.7e.above', 2, action,
         'Armour between the attack and the target', 'keeper', 'armour:2', fields={'points': '2'}, std=True,
          alternate="assistant")
    show('combat.armour_between_the_attack_and_the_targ.pulp', 'A.post.auto.armour2.none', 2, action,
         'Armour between the attack and the target', 'keeper', 'armour:2', fields={'points': '2'},
          alternate="assistant")
    show('combat.攻击与目标之间的护甲.pulp_zh', 'A.post.sweep.zh', 2, action,
         '攻击与目标之间的护甲', 'keeper', 'armour:2', fields={'points': '2'}, zh=True, alternate="assistant")
    action = 'engine.discord.decisions._live,custom=jd:damage.armour'
    show('combat.reopen_form.std', 'R.fight.armour-form.old.7e', 4, action,
         'Reopen form', 'keeper', 'form:Armour|攻击', std=True, alternate="assistant")
    show('combat.reopen_form.pulp', 'R.fight.armour-form.old.pulp', 4, action,
         'Reopen form', 'keeper', 'form:Armour|攻击', alternate="assistant")
    action = 'engine.discord.decisions._live,custom=jd:damage.post'
    show('combat.apply_to_keeper.std', 'A.post.auto.7e.above', 1, action,
         'Apply to… (Keeper)', 'keeper', 'open:damage.target', std=True, alternate="assistant")
    show('combat.apply_to_keeper.pulp', 'A.post.auto.armour0.none', 1, action,
         'Apply to… (Keeper)', 'keeper', 'open:damage.target', alternate="assistant")
    show('combat.armour_keeper.std', 'A.post.auto.7e.above', 1, action,
         'Armour (Keeper)', 'keeper', 'form:Armour|攻击', std=True, alternate="assistant")
    show('combat.armour_keeper.pulp', 'A.post.auto.armour0.none', 1, action,
         'Armour (Keeper)', 'keeper', 'form:Armour|攻击', alternate="assistant")
    show('combat.护甲_守秘人.pulp_zh', 'A.post.sweep.zh', 1, action, '护甲（守秘人）', 'keeper', 'form:Armour|攻击', zh=True,
          alternate="assistant")
    show('combat.结算给_守秘人.pulp_zh', 'A.post.sweep.zh', 1, action,
         '结算给……（守秘人）', 'keeper', 'open:damage.target', zh=True, alternate="assistant")
