"""Wounds controls. Each setup names an existing story and the step that publishes the offer."""


def register(show):
    action = 'apps.discord_bot.play.rolls.roll_views.RollActionsView._next.<locals>.cb'
    show('wounds.choose_dying_patient.pulp', 'ledger_views.fatal', 2, action,
         'Choose dying patient…', 'keeper', 'open:fatal.pick', alternate="assistant")
    show('wounds.heal.std', 'A.hourly.100', 2, action, 'Heal', 'peer', 'open:heal', std=True)
    show('wounds.heal.pulp', 'C.heal.pulp.First-Aid.same.30', 2, action, 'Heal', 'peer', 'open:heal')
    show('wounds.name_dying_patient.std', 'B.aid.answer-1', 4, action,
         'Name dying patient', 'peer', 'open:fatal.pick', std=True, alternate="keeper")
    show('wounds.treat.std', 'C.therapy.7e.treat', 3, action, 'Treat', 'hero', 'open:therapy', std=True)
    show('wounds.treat.pulp', 'C.therapy.pulp.treat', 3, action, 'Treat', 'hero', 'open:therapy')
    show('wounds.指定濒死患者.std_zh', 'B.aid.zh', 4, action, '指定濒死患者', 'peer', 'open:fatal.pick', std=True, zh=True,
          alternate="keeper")
    action = 'apps.discord_bot.play.rolls.roll_views.RollActionsView._next.<locals>.cb,stored=personal.heal'
    show('wounds.heal.pulp.pending_answers.live.personal.heal', 'pending_answers.live.personal.heal', 4, action,
         'Heal', 'hero', 'dice payment:0 heal:1 fact:hero sheet_hp:24')
    action = 'apps.discord_bot.play.rolls.roll_views.RollActionsView._next.<locals>.cb,stored=therapy.recorded'
    show('wounds.treat_fin.std', 'C.therapy.7e.luck', 8, action,
         'Treat Fin', 'hero', 'event:psychoanalysis_luck san:1', std=True)
    action = 'apps.discord_bot.play.wounds.fatal_first_aid.FatalChoiceView._answer.<locals>.press,stored=fatal.rule'
    show('wounds.ada.pulp', 'fatal', 11, action, 'Ada · 另作裁定', 'keeper', 'event:first_aid_spared',
          alternate="assistant")
    show('wounds.ada.pulp.ledger_views.fatal', 'fatal', 11, action,
         'Ada 死亡（守秘人）', 'keeper', 'event:first_aid_fatal', alternate="assistant")
    show('wounds.bob_dies_keeper.std', 'B.aid.answer-1', 6, action,
         'Bob dies (Keeper)', 'keeper', 'event:first_aid_died', std=True, alternate="assistant")
    show('wounds.bob_other_ruling.std', 'B.aid.answer-1', 6, action,
         'Bob · Other ruling', 'keeper', 'event:first_aid_spared', std=True, alternate="assistant")
    show('wounds.bob.std_zh', 'B.aid.zh', 6, action,
         'Bob · 另作裁定', 'keeper', 'event:first_aid_spared', std=True, zh=True, alternate="assistant")
    show('wounds.bob.std_zh.B.aid.zh', 'B.aid.zh', 6, action,
         'Bob 死亡（守秘人）', 'keeper', 'event:first_aid_died', std=True, zh=True, alternate="assistant")
    action = 'apps.discord_bot.play.wounds.fatal_first_aid.FatalPickView._picked,stored=fatal.pick'
    show('wounds.the_dying_patient.pulp', 'ledger_views.fatal', 3, action,
         'The dying patient', 'keeper', 'event:first_aid_fatal')
    show('wounds.the_dying_patient.std', 'B.aid.answer-1', 5, action,
         'The dying patient', 'peer', 'open:fatal.rule', std=True)
    show('wounds.濒死的患者.std_zh', 'B.aid.zh', 5, action, '濒死的患者', 'peer', 'open:fatal.rule', std=True, zh=True)
    action = 'apps.discord_bot.play.wounds.heal_views.HealAgainView._cancel,stored=heal.again'
    show('wounds.cancel.std', 'C.pair.7e.First.First', 7, action, 'Cancel', 'peer', 'cancel:heal.again', std=True)
    show('wounds.cancel.pulp', 'C.pair.pulp.First.First', 7, action, 'Cancel', 'peer', 'cancel:heal.again')
    action = 'apps.discord_bot.play.wounds.heal_views.HealAgainView._go,stored=heal.again'
    show('wounds.heal_anyway.std', 'C.pair.7e.First.First', 7, action,
         'Heal anyway', 'peer', 'event:pulp_heal hp:1', std=True)
    show('wounds.heal_anyway.pulp', 'C.pair.pulp.First.First', 7, action, 'Heal anyway', 'peer', 'event:pulp_heal hp:1')
    action = 'apps.discord_bot.play.wounds.heal_views.HealPickView._picked,stored=heal'
    show('wounds.pick_the_investigator_to_heal.std', 'A.hourly.100', 3, action,
         'Pick the investigator to heal', 'peer', 'event:pulp_heal hp:1', std=True)
    show('wounds.pick_the_investigator_to_heal.pulp', 'C.heal.pulp.First-Aid.same.30', 3, action,
         'Pick the investigator to heal', 'peer', 'event:pulp_heal hp:1')
    action = 'apps.discord_bot.play.wounds.hit_resistance.HitChoice.resist,stored=damage.resist'
    show('wounds.roll_con_insane_constitution.pulp', 'A.post.auto.armour0.fail', 3, action,
         'Roll CON · Insane constitution', 'hero', 'roll:CON answer:resist hp:-4,-3,-2', alternate="keeper")
    show('wounds.掷体质_疯狂体质.pulp_zh', 'A.post.single.zh', 6, action,
         '掷体质 · 疯狂体质', 'hero', 'roll:CON answer:resist hp:-3', zh=True, alternate="keeper")
    action = 'apps.discord_bot.play.wounds.hit_resistance.HitChoice.resist,stored=injury'
    show('wounds.roll_con_insane_constitution.pulp.A.effect.injury.fail', 'A.effect.injury.fail', 2, action,
         'Roll CON · Insane constitution', 'hero', 'roll:CON answer:resist hp:-3', alternate="keeper")
    action = 'apps.discord_bot.play.wounds.hit_resistance.HitChoice.resist,stored=psychic.hit'
    show('wounds.roll_con_insane_constitution.pulp.luck_offers.resistance', 'luck_offers.resistance', 5, action,
         'Roll CON · Insane constitution', 'hero', 'roll:CON answer:resist hp:-2 mp:2')
    action = 'apps.discord_bot.play.wounds.hit_resistance.HitChoice.resist,stored=typed.resist'
    show('wounds.resist.pulp', 'A.typed.adjust.fail', 1, action,
         'Roll CON · Insane constitution', 'hero', 'roll:CON answer:resist hp:-3', alternate="keeper")
    action = 'apps.discord_bot.play.wounds.hit_resistance.HitChoice.resist,stored=wound'
    show('wounds.roll_con_insane_constitution.pulp.A.typed.wound.fail', 'A.typed.wound.fail', 1, action,
         'Roll CON · Insane constitution', 'hero', 'roll:CON answer:resist hp:-3', alternate="keeper")
    action = 'apps.discord_bot.play.wounds.hit_resistance.HitChoice.take,stored=damage.resist'
    show('wounds.take_it_as_it_is.pulp', 'A.post.auto.armour0.fail', 3, action,
         'Take it as it is', 'hero', 'answer:take hp:-8,-6,-5', alternate="keeper")
    show('wounds.承受原伤害.pulp_zh', 'A.post.single.zh', 6, action, '承受原伤害', 'hero', 'answer:take hp:-6', zh=True,
          alternate="keeper")
    action = 'apps.discord_bot.play.wounds.hit_resistance.HitChoice.take,stored=injury'
    show('wounds.take_it_as_it_is.pulp.A.effect.injury.fail', 'A.effect.injury.fail', 2, action,
         'Take it as it is', 'hero', 'answer:take hp:-7', alternate="keeper")
    action = 'apps.discord_bot.play.wounds.hit_resistance.HitChoice.take,stored=psychic.hit'
    show('wounds.take_it_as_it_is.pulp.luck_offers.resistance', 'luck_offers.resistance', 5, action,
         'Take it as it is', 'hero', 'answer:take hp:-4 mp:2')
    action = 'apps.discord_bot.play.wounds.hit_resistance.HitChoice.take,stored=typed.resist'
    show('wounds.take_it_as_it_is.pulp.A.typed.adjust.fail', 'A.typed.adjust.fail', 1, action,
         'Take it as it is', 'hero', 'answer:take hp:-7', alternate="keeper")
    action = 'apps.discord_bot.play.wounds.hit_resistance.HitChoice.take,stored=wound'
    show('wounds.take_it_as_it_is.pulp.A.typed.wound.fail', 'A.typed.wound.fail', 1, action,
         'Take it as it is', 'hero', 'answer:take hp:-7', alternate="keeper")
    action = 'apps.discord_bot.play.wounds.hit_resistance.con_view.<locals>.press,stored=preview'
    show('wounds.roll_con_insane_constitution.pulp.pending_answers.live.preview', 'pending_answers.live.preview', 1, action,
         'Roll CON · Insane constitution', 'hero', 'roll:CON open:apply.injury', alternate="keeper")
    action = 'apps.discord_bot.play.wounds.hit_resistance.injury_button.<locals>.press,stored=apply.injury'
    show('wounds.apply_3_damage_to_ada.pulp', 'pending_answers.live.preview', 4, action,
         'Apply 3 damage to Ada', 'hero', 'fact:injury hp:-3', alternate="keeper")
    show('wounds.apply_7_damage_to_ada_keeper.pulp', 'A.effect.injury.above', 1, action,
         'Apply 7 damage to Ada (Keeper)', 'keeper', 'fact:injury hp:-7', alternate="assistant")
    action = 'apps.discord_bot.play.wounds.rest_recovery_views.RecoveryDiceView._picked,stored=week'
    show('wounds.bonus_or_penalty_dice.std', 'R.hurt.week-luck.old.7e', 4, action,
         'Bonus or penalty dice', 'keeper', 'roll:CON event:wound_recovery hp:2', std=True, alternate="assistant")
    action = 'apps.discord_bot.play.wounds.rest_recovery_views.RecoveryView._press.<locals>.cb,stored=week'
    show('wounds.roll_recovery_bob.std', 'R.hurt.week-luck.old.7e', 3, action,
         'Roll recovery: Bob', 'hero', 'menu', std=True, alternate="keeper")
    action = 'apps.discord_bot.play.wounds.rest_recovery_views.RestDayView._rest,stored=rest'
    show('wounds.a_day_s_rest_keeper.std', 'C.heal.7e.First-Aid.later.30', 2, action,
         "A day's rest (Keeper)", 'keeper', 'event:rest_day hp:1', std=True, alternate="assistant")
    show('wounds.a_day_s_rest_keeper.pulp', 'C.heal.pulp.First-Aid.later.30', 2, action,
         "A day's rest (Keeper)", 'keeper', 'event:rest_day hp:2', alternate="assistant")
    show('wounds.休息一天_守秘人.pulp_zh', 'B.day.zh', 3, action, '休息一天（守秘人）', 'keeper', 'event:rest_day unchanged:hp', zh=True,
          alternate="assistant")
    action = 'apps.discord_bot.play.wounds.wake_views.WakeView._wake,stored=wake'
    show('wounds.wakes_up_keeper_bob.std', 'pending_answers.live.wake', 5, action,
         'Wakes up (Keeper) · #⟨⟩ Bob', 'keeper', 'event:condition_remove', std=True, alternate="assistant")
    action = 'apps.discord_bot.play.wounds.wound_followups.ConsciousView._conscious,stored=conscious'
    show('wounds.stay_conscious_luck.pulp', 'A.effect.battered.zero', 1, action,
         'Stay conscious (Luck)', 'hero', 'open:spend')
    show('wounds.stay_conscious_luck.std', 'A.post.auto.7e.zero', 1, action,
         'Stay conscious (Luck)', 'hero', 'open:spend', std=True)
    show('wounds.保持清醒_幸运.std_zh', 'B.zero.zh', 1, action, '保持清醒（幸运）', 'hero', 'open:spend', std=True, zh=True)
    show('wounds.保持清醒_幸运.pulp_zh', 'a_pulp.conscious.zh', 2, action, '保持清醒（幸运）', 'hero', 'open:spend', zh=True)
    action = 'apps.discord_bot.play.wounds.wound_followups.DyingView._avoid,stored=con.dying'
    show('wounds.avoid_death_all_luck.pulp', 'A.dying.pulp.100', 1, action,
         'Avoid death (all Luck)', 'hero', 'open:spend')
    show('wounds.避免死亡_全部幸运.pulp_zh', 'a_pulp.dead.zh', 1, action, '避免死亡（全部幸运）', 'hero', 'open:spend', zh=True)
    show('wounds.避免死亡_全部幸运.pulp', 'fatal', 11, action, '避免死亡（全部幸运）', 'hero', 'open:spend')
    action = 'apps.discord_bot.play.wounds.wound_followups.DyingView._con,stored=con.dying'
    show('wounds.roll_con_dying.pulp', 'A.dying.pulp.100', 1, action,
         'Roll CON (dying)', 'hero', 'roll:CON event:dying_roll', alternate="keeper")
    show('wounds.体质检定_濒死.pulp_zh', 'a_pulp.dying.zh', 1, action,
         '体质检定（濒死）', 'hero', 'roll:CON event:dying_roll', zh=True, alternate="keeper")
    show('wounds.体质检定_濒死.pulp', 'fatal', 11, action, '体质检定（濒死）', 'hero', 'roll:CON event:dying_roll',
          alternate="keeper")
    action = 'apps.discord_bot.play.wounds.wound_followups.SanityRollView._san,stored=san.roll'
    show('wounds.roll_sanity.pulp', 'pending_answers.live.san.roll', 3, action, 'Roll Sanity', 'hero', 'roll:SAN')
    action = 'apps.discord_bot.play.wounds.wound_followups.WoundNextView._con,stored=con.wound'
    show('wounds.roll_con.pulp', 'A.typed.adjust.pulp.above', 1, action,
         'Roll CON', 'hero', 'roll:CON event:judged_roll', alternate="keeper")
    show('wounds.进行体质检定.pulp_zh', 'A.typed.adjust.zh', 1, action,
         '进行体质检定', 'hero', 'roll:CON event:judged_roll', zh=True, alternate="keeper")
    action = 'apps.discord_bot.play.wounds.wound_views.MajorConView._con,stored=con.major'
    show('wounds.roll_con.std', 'A.typed.adjust.7e.above', 1, action,
         'Roll CON', 'hero', 'roll:CON event:judged_roll', std=True, alternate="keeper")
    show('wounds.体质检定.std_zh', 'F.7e.approve-invite.marks.zh', 6, action,
         '体质检定', 'hero', 'roll:CON event:judged_roll', std=True, zh=True, alternate="keeper")
    action = 'apps.discord_bot.play.wounds.wound_views.StabilisedView._con,stored=con.hourly'
    show('wounds.roll_con_hourly.std', 'A.hourly.100', 4, action,
         'Roll CON (hourly)', 'hero', 'roll:CON event:judged_roll', std=True, alternate="keeper")
    action = 'apps.discord_bot.play.wounds.wound_views.StdDyingView._con,stored=con.standard'
    show('wounds.roll_con_dying.std', 'A.dying.7e.100', 1, action,
         'Roll CON (dying)', 'hero', 'roll:CON event:judged_roll', std=True, alternate="keeper")
    show('wounds.体质检定_濒死.std_zh', 'B.aid.zh', 1, action,
         '体质检定（濒死）', 'hero', 'roll:CON event:judged_roll', std=True, zh=True, alternate="keeper")
    action = 'apps.discord_bot.play.wounds.zero_hit.PersonalUndo.undo,stored=undo'
    show('wounds.revert_this_ruling.std', 'pending_answers.live.undo', 5, action,
         'Revert this ruling', 'hero', 'answer:undo zero:4', std=True)
    action = 'apps.discord_bot.play.wounds.zero_hit.ZeroChoice.ignore,stored=damage.zero'
    show('wounds.ignore_damage_usual.std', 'A.post.auto.7e.below', 3, action,
         'Ignore damage (usual)', 'keeper', 'answer:ignore zero:6+5', std=True, alternate="assistant")
    action = 'apps.discord_bot.play.wounds.zero_hit.ZeroChoice.ignore,stored=personal'
    show('wounds.ignore_damage_usual.std.A.personal.ignore', 'A.personal.ignore', 4, action,
         'Ignore damage (usual)', 'hero', 'answer:ignore zero:4', std=True)
    action = 'apps.discord_bot.play.wounds.zero_hit.ZeroChoice.ignore,stored=typed.zero'
    show('wounds.ignore_damage_usual.std.A.typed.adjust.7e.dying', 'A.typed.adjust.7e.dying', 2, action,
         'Ignore damage (usual)', 'keeper', 'answer:ignore zero:6', std=True, alternate="assistant")
    show('wounds.忽略伤害_通常.std_zh', 'B.zero.zh', 2, action,
         '忽略伤害（通常）', 'keeper', 'answer:ignore zero:7', std=True, zh=True, alternate="assistant")
    action = 'apps.discord_bot.play.wounds.zero_hit.ZeroChoice.kill,stored=damage.zero'
    show('wounds.killing_blow.std', 'A.post.auto.7e.below', 3, action,
         'Killing blow', 'keeper', 'answer:kill zero:6+5', std=True, alternate="assistant")
    action = 'apps.discord_bot.play.wounds.zero_hit.ZeroChoice.kill,stored=personal'
    show('wounds.killing_blow.std.A.personal.ignore', 'A.personal.ignore', 4, action,
         'Killing blow', 'hero', 'answer:kill zero:4', std=True)
    action = 'apps.discord_bot.play.wounds.zero_hit.ZeroChoice.kill,stored=typed.zero'
    show('wounds.killing_blow.std.A.typed.adjust.7e.dying', 'A.typed.adjust.7e.dying', 2, action,
         'Killing blow', 'keeper', 'answer:kill zero:6', std=True, alternate="assistant")
    show('wounds.致命一击.std_zh', 'B.zero.zh', 2, action, '致命一击', 'keeper', 'answer:kill zero:7', std=True, zh=True,
          alternate="assistant")
    action = 'apps.discord_bot.posts.panels.ConfirmView._cancel,handler=apps.discord_bot.play.wounds.rest_recovery_views.recovery_command.<locals>.again'
    show('wounds.cancel.std.R.hurt.week.old.7e', 'R.hurt.week.old.7e', 6, action,
         'Cancel', 'keeper', 'cancelled', std=True)
    action = 'apps.discord_bot.posts.panels.ConfirmView._confirm,handler=apps.discord_bot.play.wounds.rest_recovery_views.recovery_command.<locals>.again'
    show('wounds.repost.std', 'R.hurt.week.old.7e', 6, action,
         'Post it again', 'keeper', 'event:wound_recovery_post', std=True)
