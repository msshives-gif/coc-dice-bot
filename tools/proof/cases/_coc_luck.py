"""Luck controls. Each setup names an existing story and the step that publishes the offer."""


def register(show):
    action = 'apps.discord_bot.play.luck.pulp_views.NextRoundView._fall,stored=round'
    show('luck.falls_unconscious.pulp', 'a_pulp.conscious.en', 4, action,
         'Falls unconscious', 'hero', 'event:conscious_fall', alternate="keeper")
    show('luck.陷入昏迷.pulp_zh', 'a_pulp.conscious.zh', 4, action, '陷入昏迷', 'hero', 'event:conscious_fall', zh=True,
          alternate="keeper")
    action = 'apps.discord_bot.play.luck.pulp_views.NextRoundView._next,stored=round'
    show('luck.next_round_2_2_luck.pulp', 'a_pulp.conscious.en', 4, action,
         'Next round (2): 2 Luck', 'hero', 'open:spend')
    show('luck.next_round_3_4_luck.pulp', 'ledger_views.round', 6, action,
         'Next round (3): 4 Luck', 'hero', 'open:spend')
    show('luck.2_2.pulp_zh', 'a_pulp.conscious.zh', 4, action, '下一轮（第 2 轮）：2 点幸运', 'hero', 'open:spend', zh=True)
    show('luck.3_4.pulp_zh', 'a_pulp.conscious.zh', 8, action, '下一轮（第 3 轮）：4 点幸运', 'hero', 'open:spend', zh=True)
    action = 'apps.discord_bot.play.rolls.luck_offers.LuckMenu._press,custom=jg:p,stored=luck'
    show('luck.extreme_14_luck.std', 'roll_posts.tick.luck', 3, action,
         'Extreme: −14 Luck', 'hero', 'price', std=True)
    show('luck.extreme_20_luck.pulp', 'cost.price', 5, action, 'Extreme: −20 Luck', 'hero', 'price')
    show('luck.extreme_22_luck.pulp', 'contests.held_swap', 5, action, 'Extreme: −22 Luck', 'hero', 'price')
    show('luck.extreme_25_luck.pulp', 'contests.direct', 7, action, 'Extreme: −25 Luck', 'peer', 'price')
    show('luck.extreme_27_luck.pulp', 'contests.held_swap', 6, action, 'Extreme: −27 Luck', 'peer', 'price')
    show('luck.extreme_29_luck.std', 'C.luck.7e.41.extreme', 2, action,
         'Extreme: −29 Luck', 'hero', 'price', std=True)
    show('luck.extreme_29_luck.pulp', 'C.luck.pulp.41.extreme', 2, action, 'Extreme: −29 Luck', 'hero', 'price')
    show('luck.extreme_3_luck.pulp', 'C.combined.0.either.luck', 2, action, 'Extreme: −3 Luck', 'hero', 'price')
    show('luck.extreme_49_luck.pulp', 'B.luck.answer-1', 2, action, 'Extreme: −49 Luck', 'hero', 'price')
    show('luck.extreme_49_luck.std', 'C.luck.7e.61.extreme', 2, action,
         'Extreme: −49 Luck', 'hero', 'price', std=True)
    show('luck.extreme_8_luck.std', 'C.luck.7e.20.extreme', 2, action, 'Extreme: −8 Luck', 'hero', 'price', std=True)
    show('luck.extreme_8_luck.pulp', 'C.luck.pulp.20.extreme', 2, action, 'Extreme: −8 Luck', 'hero', 'price')
    show('luck.hard_11_luck.std', 'C.luck.7e.41.extreme', 2, action, 'Hard: −11 Luck', 'hero', 'price', std=True)
    show('luck.hard_11_luck.pulp', 'C.luck.pulp.41.extreme', 2, action, 'Hard: −11 Luck', 'hero', 'price')
    show('luck.hard_31_luck.pulp', 'B.luck.answer-1', 2, action, 'Hard: −31 Luck', 'hero', 'price')
    show('luck.hard_31_luck.std', 'C.luck.7e.61.extreme', 2, action, 'Hard: −31 Luck', 'hero', 'price', std=True)
    show('luck.hard_33_luck.pulp', 'cost.con_price', 6, action, 'Hard: −33 Luck', 'hero', 'price')
    show('luck.hard_33_luck.std', 'R.hurt.week-luck.old.7e', 6, action, 'Hard: −33 Luck', 'hero', 'price', std=True)
    show('luck.hard_34_luck.pulp', 'table_controls.opposed', 2, action, 'Hard: −34 Luck', 'hero', 'price')
    show('luck.hard_35_luck.std', 'R.hurt.aid-luck.old.7e', 4, action, 'Hard: −35 Luck', 'peer', 'price', std=True)
    show('luck.hard_35_luck.pulp', 'R.hurt.aid-luck.old.pulp', 4, action, 'Hard: −35 Luck', 'peer', 'price')
    show('luck.hard_4_luck.pulp', 'contests.held_swap', 5, action, 'Hard: −4 Luck', 'hero', 'price')
    show('luck.hard_42_luck.pulp', 'roll_offers.blank', 4, action, 'Hard: −42 Luck', 'hero', 'price')
    show('luck.hard_45_luck.std', 'R.rolls.luck.old.7e', 2, action, 'Hard: −45 Luck', 'hero', 'price', std=True)
    show('luck.hard_45_luck.pulp', 'R.rolls.luck.old.pulp', 2, action, 'Hard: −45 Luck', 'hero', 'price')
    show('luck.hard_45_luck_45.pulp', 'luck_offers.price.both', 3, action,
         'Hard: −45 Luck / 困难：−45 幸运', 'hero', 'price')
    show('luck.hard_49_luck.pulp', 'roll_posts.replacement', 4, action, 'Hard: −49 Luck', 'hero', 'price')
    show('luck.hard_5_luck.std', 'roll_posts.tick.luck', 3, action, 'Hard: −5 Luck', 'hero', 'price', std=True)
    show('luck.hard_5_luck.pulp', 'cost.price', 5, action, 'Hard: −5 Luck', 'hero', 'price')
    show('luck.hard_9_luck.pulp', 'contests.held_swap', 6, action, 'Hard: −9 Luck', 'peer', 'price')
    show('luck.regular_1_luck.pulp', 'B.luck.answer-1', 2, action, 'Regular: −1 Luck', 'hero', 'price')
    show('luck.regular_1_luck.std', 'C.luck.7e.61.extreme', 2, action, 'Regular: −1 Luck', 'hero', 'price', std=True)
    show('luck.regular_10_luck.pulp', 'luck_offers.int', 3, action, 'Regular: −10 Luck', 'hero', 'price')
    show('luck.regular_12_luck.pulp', 'roll_offers.blank', 4, action, 'Regular: −12 Luck', 'hero', 'price')
    show('luck.regular15.std', 'R.rolls.luck.old.7e', 2, action, 'Regular: −15 Luck', 'hero', 'price', std=True)
    show('luck.regular15.pulp', 'R.rolls.luck.old.pulp', 2, action, 'Regular: −15 Luck', 'hero', 'price')
    show('luck.regular_15_luck_15.pulp', 'luck_offers.price.both', 3, action,
         'Regular: −15 Luck / 常规：−15 幸运', 'hero', 'price')
    show('luck.regular_19_luck.pulp', 'roll_posts.replacement', 4, action, 'Regular: −19 Luck', 'hero', 'price')
    show('luck.regular_35_luck.pulp', 'B.injury.spent', 2, action, 'Regular: −35 Luck', 'hero', 'price')
    show('luck.regular_4_luck.pulp', 'table_controls.opposed', 2, action, 'Regular: −4 Luck', 'hero', 'price')
    show('luck.regular_45_luck.pulp', 'C.combined.0.both.luck', 2, action, 'Regular: −45 Luck', 'hero', 'price')
    show('luck.regular_45_luck.std', 'R.rolls.combined-luck.old.7e', 2, action,
         'Regular: −45 Luck', 'hero', 'price', std=True)
    show('luck.regular_5_luck.pulp', 'luck_offers.judged', 3, action, 'Regular: −5 Luck', 'hero', 'price')
    show('luck.regular_5_luck.std', 'R.hurt.aid-luck.old.7e', 4, action,
         'Regular: −5 Luck', 'peer', 'price', std=True)
    show('luck.to_cthulhu_mythos_8_luck.pulp', 'C.augment.40.48.luck', 2, action,
         'to Cthulhu Mythos: −8 Luck', 'hero', 'price')
    show('luck.to_a_fifth_of_the_skill_36_luck.pulp', 'C.augment.10.48.luck', 2, action,
         'to a fifth of the skill: −36 Luck', 'hero', 'price')
    show('luck.to_both_numbers_30_luck.pulp', 'B.shot.spent', 3, action, 'to both numbers: −30 Luck', 'hero', 'price')
    show('luck.to_both_numbers_36_luck.pulp', 'C.augment.40.48.luck', 2, action,
         'to both numbers: −36 Luck', 'hero', 'price')
    show('luck.to_both_numbers_38_luck.pulp', 'C.augment.10.48.luck', 2, action,
         'to both numbers: −38 Luck', 'hero', 'price')
    show('luck.困难_31_幸运.pulp_zh', 'B.luck.zh', 2, action, '困难：−31 幸运', 'hero', 'price', zh=True)
    show('luck.困难_45_幸运.pulp_zh', 'roll_posts.menu.zh', 2, action, '困难：−45 幸运', 'hero', 'price', zh=True)
    show('luck.常规_1_幸运.pulp_zh', 'B.luck.zh', 2, action, '常规：−1 幸运', 'hero', 'price', zh=True)
    show('luck.常规_15_幸运.pulp_zh', 'roll_posts.menu.zh', 2, action, '常规：−15 幸运', 'hero', 'price', zh=True)
    show('luck.极难_49_幸运.pulp_zh', 'B.luck.zh', 2, action, '极难：−49 幸运', 'hero', 'price', zh=True)
    action = 'apps.discord_bot.play.rolls.luck_offers.cancel,stored=luck'
    show('luck.cancel.pulp', 'B.injury.spent', 2, action, 'Cancel', 'hero', 'cancel:luck')
    show('luck.cancel.std', 'C.luck.7e.20.extreme', 2, action, 'Cancel', 'hero', 'cancel:luck', std=True)
    show('luck.cancel.pulp.luck_offers.price.both', 'luck_offers.price.both', 3, action,
         'Cancel / 取消', 'hero', 'cancel:luck')
    show('luck.取消.pulp_zh', 'B.luck.zh', 2, action, '取消', 'hero', 'cancel:luck', zh=True)
    action = 'apps.discord_bot.play.rolls.roll_views.RollActionsView._bout.<locals>.cb,stored=roll.bout'
    show('luck.roll_the_bout_in_real_time_keeper.pulp', 'ledger_views.recall', 1, action,
         'Roll the bout in real time (Keeper)', 'keeper', 'dice answer:bout_real_time', alternate="assistant")
    show('luck.roll_the_bout_in_summary_keeper.pulp', 'ledger_views.recall', 1, action,
         'Roll the bout in summary (Keeper)', 'keeper', 'dice answer:bout_summary', alternate="assistant")
    action = 'apps.discord_bot.play.rolls.roll_views.RollActionsView._sanity'
    show('luck.more.revert.pulp_zh', 'reverted', 3, action,
         '撤销后重新录入理智损失（守秘人）', 'keeper', 'form:理智损失 open:loss', zh=True, alternate="assistant")
    show('luck.re_enter_san_loss_after_revert_keeper.pulp', 'reverted', 3, action,
         'Re-enter SAN loss after revert (Keeper)', 'keeper', 'form:Sanity_loss|理智损失 open:loss',
          alternate="assistant")
    show('luck.re_enter_san_loss_after_revert_keeper.std', 'reverted', 3, action,
         'Re-enter SAN loss after revert (Keeper)', 'keeper', 'form:Sanity_loss|理智损失 open:loss', std=True,
          alternate="assistant")
    show('luck.sanity_loss_keeper.pulp', 'pending_answers.live.loss', 1, action,
         'Sanity loss (Keeper)', 'keeper', 'form:Sanity_loss|理智损失 open:loss', alternate="assistant")
    show('luck.sanity_loss_keeper.std', 'rejoin_day.reverted_loss.7e', 1, action,
         'Sanity loss (Keeper)', 'keeper', 'form:Sanity_loss|理智损失 open:loss', std=True, alternate="assistant")
    show('luck.理智损失_守秘人.pulp_zh', 'a_pulp.sanity.zh', 3, action,
         '理智损失（守秘人）', 'keeper', 'form:Sanity_loss|理智损失 open:loss', zh=True, alternate="assistant")
    action = 'apps.discord_bot.play.sanity.belief_views.ConfirmBelief.confirm_button,stored=belief'
    show('luck.become_a_believer.std', 'E.7e.belief.en', 4, action,
         'Become a believer', 'hero', 'event:resource loss:3', std=True)
    show('luck.become_a_believer.pulp', 'E.pulp.belief.en', 4, action, 'Become a believer', 'hero', 'event:resource loss:3')
    show('luck.成为信徒.std_zh', 'E.7e.belief.zh', 4, action, '成为信徒', 'hero', 'event:resource loss:3', std=True, zh=True)
    show('luck.成为信徒.pulp_zh', 'E.pulp.belief.zh', 4, action, '成为信徒', 'hero', 'event:resource loss:3', zh=True)
    action = 'apps.discord_bot.play.sanity.belief_views.convert,stored=belief.luck'
    show('luck.convert_now_keeper.pulp', 'B.belief.restart', 7, action,
         'Convert now (Keeper)', 'keeper', 'event:resource loss:4')
    action = 'apps.discord_bot.play.sanity.belief_views.convert.<locals>.confirm,stored=belief.luck'
    show('luck.convert_now_keeper.pulp.B.belief.answer-1', 'B.belief.answer-1', 6, action,
         'Convert now (Keeper)', 'keeper', 'event:resource loss:4')
    action = 'apps.discord_bot.play.sanity.bout_gate.BoutQuestionView._over,stored=bout'
    show('luck.the_bout_is_over.pulp', 'B.bout.answer-1', 2, action,
         'The bout is over', 'keeper', 'answer:over event:sanity_bout_over hp:-3 loss:5', alternate="assistant")
    show('luck.the_bout_is_over.std', 'R.sanity.over.old.7e', 2, action,
         'The bout is over', 'keeper', 'answer:over event:sanity_bout_over hp:-3 loss:5', std=True, alternate="assistant")
    show('luck.发作已结束.pulp_zh', 'B.bout.zh', 2, action,
         '发作已结束', 'keeper', 'answer:over event:sanity_bout_over hp:-3 loss:5', zh=True, alternate="assistant")
    action = 'apps.discord_bot.play.sanity.bout_gate.BoutQuestionView._still,stored=bout'
    show('luck.still_in_the_bout_no_loss.pulp', 'B.bout.answer-1', 2, action,
         'Still in the bout: no loss', 'keeper', 'answer:still no_san hp:-3', alternate="assistant")
    show('luck.still_in_the_bout_no_loss.std', 'R.sanity.over.old.7e', 2, action,
         'Still in the bout: no loss', 'keeper', 'answer:still no_san hp:-3', std=True, alternate="assistant")
    show('luck.仍在发作中_不损失.pulp_zh', 'B.bout.zh', 2, action, '仍在发作中：不损失', 'keeper', 'answer:still no_san hp:-3', zh=True,
          alternate="assistant")
    action = 'apps.discord_bot.play.sanity.game_day_views.RecoveryOffers._end.<locals>.press,stored=recovery'
    show('luck.end_insanity_keeper_ada.pulp', 'B.development.answer-1', 2, action,
         'End insanity #⟨⟩ (Keeper) · Ada', 'keeper', 'event:condition_remove', alternate="assistant")
    show('luck.end_insanity_keeper_fin.std', 'C.therapy.7e.luck', 6, action,
         'End insanity #⟨⟩ (Keeper) · Fin', 'keeper', 'event:condition_remove', std=True, alternate="assistant")
    show('luck.ada.pulp_zh', 'B.day.zh', 3, action, '解除疯狂 #⟨⟩（守秘人）· Ada', 'keeper', 'event:condition_remove', zh=True,
          alternate="assistant")
    action = 'apps.discord_bot.play.sanity.insane_talent_draw.insane_talent_view.<locals>.add,stored=san.add'
    show('luck.add_insane_constitution_to_ada.pulp', 'R.sanity.add.old.pulp', 3, action,
         'Add Insane constitution to Ada', 'hero', 'talent:insane_constitution')
    action = 'apps.discord_bot.play.sanity.psychoanalysis_views.PatientPickView._picked,stored=therapy'
    show('luck.pick_the_patient.std', 'B.month.answer-1', 3, action,
         'Pick the patient', 'keeper', 'event:psy_treat unchanged:san', std=True)
    show('luck.pick_the_patient.pulp', 'refused_actions.play.patient', 3, action,
         'Pick the patient', 'keeper', 'open:bout')
    action = 'apps.discord_bot.play.sanity.psychoanalysis_views.TreatAgainView._cancel,stored=therapy.month'
    show('luck.cancel.std.B.month.answer-1', 'B.month.answer-1', 7, action,
         'Cancel', 'keeper', 'cancel:therapy.month', std=True)
    action = 'apps.discord_bot.play.sanity.psychoanalysis_views.TreatAgainView._go,stored=therapy.month'
    show('luck.treat_anyway.std', 'B.month.answer-1', 7, action,
         'Treat anyway', 'keeper', 'event:psy_fumble loss:1', std=True)
    action = 'apps.discord_bot.play.sanity.psychoanalysis_views.press_psy_fumble'
    show('luck.record_this_month_s_treatment.std', 'B.month.answer-1', 2, action,
         'Record this month’s treatment…', 'keeper', 'open:therapy', std=True, alternate="assistant")
    action = 'apps.discord_bot.play.sanity.sanity_day_views.SanityButtons._belief,stored=belief.first'
    show('luck.first_hand_mythos_convert_keeper.pulp', 'B.belief.answer-1', 5, action,
         'First-hand Mythos · convert (Keeper)', 'keeper', 'answer:believe open:belief.luck',
          alternate="assistant")
    show('luck.first_hand_mythos_convert_keeper.std', 'R.sanity.belief.old.7e', 5, action,
         'First-hand Mythos · convert (Keeper)', 'keeper', 'answer:believe event:resource loss:4', std=True,
          alternate="assistant")
    action = 'apps.discord_bot.play.sanity.sanity_day_views.SanityButtons._bout.<locals>.cb,stored=san.bout'
    show('luck.roll_the_bout_in_real_time_keeper.pulp.A.effect.onset', 'A.effect.onset', 1, action,
         'Roll the bout in real time (Keeper)', 'keeper', 'dice answer:bout_real_time', alternate="assistant")
    show('luck.roll_the_bout_in_real_time_keeper.std', 'C.owed.7e.int.extreme.42', 2, action,
         'Roll the bout in real time (Keeper)', 'keeper', 'dice answer:bout_real_time_7e', std=True,
         alternate="assistant")
    show('luck.roll_the_bout_in_summary_keeper.pulp.A.effect.onset', 'A.effect.onset', 1, action,
         'Roll the bout in summary (Keeper)', 'keeper', 'dice answer:bout_summary', alternate="assistant")
    show('luck.roll_the_bout_in_summary_keeper.std', 'C.owed.7e.int.extreme.42', 2, action,
         'Roll the bout in summary (Keeper)', 'keeper', 'dice answer:bout_summary_7e', std=True,
         alternate="assistant")
    show('luck.掷即时疯狂发作_守秘人.pulp_zh', 'B.day.zh', 2, action,
         '掷即时疯狂发作（守秘人）', 'keeper', 'dice answer:bout_real_time', zh=True, alternate="assistant")
    show('luck.掷总结疯狂发作_守秘人.pulp_zh', 'B.day.zh', 2, action,
         '掷总结疯狂发作（守秘人）', 'keeper', 'dice answer:bout_summary', zh=True, alternate="assistant")
    action = 'apps.discord_bot.play.sanity.sanity_day_views.SanityButtons._insane_talent'
    show('luck.roll_an_insane_talent_keeper.pulp', 'A.effect.onset', 1, action,
         'Roll an insane talent (Keeper)', 'keeper', 'dice open:san.add', alternate="assistant")
    show('luck.掷疯狂天赋_守秘人.pulp_zh', 'B.day.zh', 2, action, '掷疯狂天赋（守秘人）', 'keeper', 'dice open:san.add', zh=True,
          alternate="assistant")
    action = 'apps.discord_bot.play.sanity.sanity_day_views.SanityButtons._int,stored=int'
    show('luck.roll_int_ada.pulp', 'A.effect.onset', 1, action, 'Roll INT: Ada', 'hero', 'roll:INT event:sanity_int',
          alternate="keeper")
    show('luck.roll_int_bob.std', 'A.typed.mixed.7e.above', 1, action,
         'Roll INT: Bob', 'hero', 'roll:INT event:sanity_int', std=True, alternate="keeper")
    show('luck.roll_int_erin.pulp', 'C.therapy.pulp.treat', 1, action,
         'Roll INT: Erin', 'peer', 'roll:INT event:sanity_int', alternate="keeper")
    show('luck.roll_int_fin.std', 'C.therapy.7e.fumble', 1, action,
         'Roll INT: Fin', 'peer', 'roll:INT event:sanity_int', std=True, alternate="keeper")
    show('luck.ada.pulp_zh.A.typed.mixed.zh', 'A.typed.mixed.zh', 1, action,
         '进行智力检定：Ada', 'hero', 'roll:INT event:sanity_int', zh=True, alternate="keeper")
    action = 'apps.discord_bot.play.sanity.sanity_day_views.SanityButtons._mythos,stored=mythos'
    show('luck.the_mythos_caused_it_keeper.pulp', 'A.effect.onset', 1, action,
         'The Mythos caused it (Keeper)', 'keeper', 'event:sanity_mythos cthulhu_mythos:5', alternate="assistant")
    show('luck.the_mythos_caused_it_keeper.std', 'C.owed.7e.int.extreme.42', 2, action,
         'The Mythos caused it (Keeper)', 'keeper', 'event:sanity_mythos cthulhu_mythos:5', std=True, alternate="assistant")
    show('luck.由神话导致_守秘人.pulp_zh', 'B.day.zh', 2, action, '由神话导致（守秘人）', 'keeper', 'event:sanity_mythos cthulhu_mythos:5', zh=True,
          alternate="assistant")
    action = 'apps.discord_bot.play.sanity.sanity_loss_views.SanityLossModal,stored=loss'
    show('luck.loss.pulp', 'pending_answers.live.loss', 2, action,
         'Sanity loss: Ada', 'keeper', 'loss:5', fields={'loss': '0/5', 'creature': ''}, alternate="assistant")
    show('luck.sanity_loss_bob.std', 'rejoin_day.reverted_loss.7e', 2, action,
         'Sanity loss: Bob', 'keeper', 'loss:5', fields={'loss': '0/5', 'creature': ''}, std=True,
          alternate="assistant")
    show('luck.sanity_loss_bob.std_zh', 'rejoin_day.reverted_loss.7e', 2, action,
         '理智损失：Bob', 'keeper', 'loss:5', fields={'loss': '0/5', 'creature': ''}, std=True, zh=True,
         alternate="assistant")
    action = 'apps.discord_bot.play.sanity.sanity_reduce_views.ReduceView._press'
    show('luck.reduce_with_luck.pulp_zh', 'rejoin_day.reverted_loss', 3, action,
         '用幸运减少', 'hero', 'open:reduce', zh=True)
    show('luck.reduce_with_luck.pulp', 'pending_answers.live.san.talent', 3, action,
         'Reduce with Luck', 'hero', 'open:reduce')
    action = 'apps.discord_bot.play.sanity.sanity_reduce_views.ResilientModal'
    show('luck.resilient.pulp', 'table_controls.resilient', 6, action,
         'Resilient', 'hero', 'open:reduce', fields={'points': '1', 'halve': 'yes'})
    action = 'apps.discord_bot.posts.panels.ConfirmView._cancel,stored=campaign.luck'
    show('luck.cancel.std.R.panels.luck-recovery.old.7e', 'R.panels.luck-recovery.old.7e', 1, action,
         'Cancel', 'keeper', 'cancel:campaign.luck', std=True)
    show('luck.cancel.pulp.R.panels.luck-recovery.old.pulp', 'R.panels.luck-recovery.old.pulp', 1, action,
         'Cancel', 'keeper', 'cancel:campaign.luck')
    show('luck.取消.pulp_zh.a_campaign.explicit.zh', 'a_campaign.explicit.zh', 8, action,
         '取消', 'keeper', 'cancel:campaign.luck', zh=True)
    action = 'apps.discord_bot.posts.panels.ConfirmView._cancel,stored=personal.luck'
    show('luck.cancel.pulp.confirmations.luck.cancel-restart-confirm', 'confirmations.luck.cancel-restart-confirm', 4, action,
         'Cancel', 'hero', 'cancel:personal.luck')
    show('luck.cancel.std.a_pulp.standard.recovery.en', 'a_pulp.standard.recovery.en', 7, action,
         'Cancel', 'hero', 'cancel:personal.luck', std=True)
    show('luck.取消.pulp_zh.a_pulp.recovery.zh', 'a_pulp.recovery.zh', 7, action,
         '取消', 'hero', 'cancel:personal.luck', zh=True)
    show('luck.取消.std_zh', 'a_pulp.standard.recovery.zh', 7, action,
         '取消', 'hero', 'cancel:personal.luck', std=True, zh=True)
    action = 'apps.discord_bot.posts.panels.ConfirmView._cancel,stored=reduce'
    show('luck.cancel.pulp.B.reduce.answer-1', 'B.reduce.answer-1', 6, action, 'Cancel', 'hero', 'cancel:reduce')
    action = 'apps.discord_bot.posts.panels.ConfirmView._cancel,stored=spend'
    show('luck.cancel.pulp.A.effect.battered.early', 'A.effect.battered.early', 1, action,
         'Cancel', 'hero', 'cancel:spend')
    show('luck.cancel.std.a_pulp.standard.scope.en', 'a_pulp.standard.scope.en', 19, action,
         'Cancel', 'hero', 'cancel:spend', std=True)
    show('luck.取消.pulp_zh.a_pulp.conscious.zh', 'a_pulp.conscious.zh', 1, action,
         '取消', 'hero', 'cancel:spend', zh=True)
    show('luck.取消.std_zh.a_pulp.standard.scope.zh', 'a_pulp.standard.scope.zh', 19, action,
         '取消', 'hero', 'cancel:spend', std=True, zh=True)
    action = 'apps.discord_bot.posts.panels.ConfirmView._confirm,stored=campaign.luck'
    show('luck.confirm.std', 'R.panels.luck-recovery.old.7e', 1, action,
         'Confirm', 'keeper', 'dice payment:0 party', std=True)
    show('luck.confirm.pulp', 'R.panels.luck-recovery.old.pulp', 1, action, 'Confirm', 'keeper', 'dice payment:6 party')
    show('luck.run_it_again.pulp', 'refused_actions.play.recovery', 4, action,
         'Run it again', 'keeper', 'dice payment:6 party')
    show('luck.确认.pulp_zh', 'a_campaign.explicit.zh', 8, action, '确认', 'keeper', 'dice payment:6 party', zh=True)
    action = 'apps.discord_bot.posts.panels.ConfirmView._confirm,stored=personal.luck'
    show('luck.run_it_again.pulp.confirmations.luck.cancel-restart-confirm', 'confirmations.luck.cancel-restart-confirm', 4, action,
         'Run it again', 'hero', 'dice payment:6')
    show('luck.run_it_again.std', 'a_pulp.standard.recovery.en', 7, action,
         'Run it again', 'hero', 'dice payment:0', std=True)
    show('luck.再掷一次.pulp_zh', 'a_pulp.recovery.zh', 7, action, '再掷一次', 'hero', 'dice payment:6', zh=True)
    show('luck.再掷一次.std_zh', 'a_pulp.standard.recovery.zh', 7, action,
         '再掷一次', 'hero', 'dice payment:0', std=True, zh=True)
    action = 'apps.discord_bot.posts.panels.ConfirmView._confirm,stored=reduce'
    show('luck.confirm.pulp.B.reduce.answer-1', 'B.reduce.answer-1', 6, action,
         'Confirm', 'hero', 'event:pulp_halve_sanity payment:-8 san:2')
    action = 'apps.discord_bot.posts.panels.ConfirmView._confirm,stored=spend'
    show('luck.confirm.pulp.A.effect.battered.early', 'A.effect.battered.early', 1, action,
         'Confirm', 'hero', 'event:pulp_talent_spend payment:-10')
    show('luck.confirm.std.a_pulp.standard.scope.en', 'a_pulp.standard.scope.en', 19, action,
         'Confirm', 'hero', 'event:pulp_stay_conscious payment:-1', std=True)
    show('luck.确认.pulp_zh.a_pulp.conscious.zh', 'a_pulp.conscious.zh', 1, action,
         '确认', 'hero', 'event:pulp_stay_conscious payment:-1', zh=True)
    show('luck.确认.std_zh', 'a_pulp.standard.scope.zh', 19, action,
         '确认', 'hero', 'event:pulp_stay_conscious payment:-1', std=True, zh=True)
    action = 'engine.discord.action_groups.press,custom=jg:c'
    show('luck.spend_luck_30_min_or_until_your_next_r.pulp', 'A.effect.injury.above', 1, action,
         'Spend Luck · 30 min or until your next roll', 'hero', 'open:luck')
    show('luck.spend_luck_30_min_or_until_your_next_r.std', 'C.luck.7e.61.extreme', 1, action,
         'Spend Luck · 30 min or until your next roll', 'hero', 'open:luck', std=True)
    show('luck.spend_luck_30_min_or_until_your_next_r.pulp.luck_offers.price.both', 'luck_offers.price.both', 2, action,
         'Spend Luck · 30 min or until your next roll / 消耗幸运 · 30 分钟内且在下次掷骰前', 'hero', 'open:luck')
    show('luck.spend_luck_before_damage_next_roll_or.std', 'A.post.blast.7e.above', 1, action,
         'Spend Luck · before damage, next roll or 30 min', 'peer', 'open:luck', std=True)
    show('luck.spend_luck_before_damage_next_roll_or.pulp', 'A.post.blast.armour0.early', 1, action,
         'Spend Luck · before damage, next roll or 30 min', 'peer', 'open:luck')
    show('luck.spend_luck_before_healing_next_roll_or.std', 'A.hourly.100', 2, action,
         'Spend Luck · before healing, next roll or 30 min', 'peer', 'open:luck', std=True)
    show('luck.spend_luck_before_healing_next_roll_or.pulp', 'C.heal.pulp.First-Aid.same.30', 2, action,
         'Spend Luck · before healing, next roll or 30 min', 'peer', 'open:luck')
    show('luck.spend_luck.pulp', 'C.augment.10.11.read', 1, action, 'Spend Luck…', 'hero', 'open:luck')
    show('luck.spend_luck.std', 'C.luck.7e.20.extreme', 1, action, 'Spend Luck…', 'hero', 'open:luck', std=True)
    show('luck.消耗幸运_30_分钟内且在下次掷骰前.pulp_zh', 'B.luck.zh', 1, action,
         '消耗幸运 · 30 分钟内且在下次掷骰前', 'hero', 'open:luck', zh=True)
    show('luck.消耗幸运_30_分钟内且在下次掷骰前.std_zh', 'B.aid.zh', 2, action,
         '消耗幸运 · 30 分钟内且在下次掷骰前', 'peer', 'open:luck', std=True, zh=True)
    show('luck.消耗幸运_30_分钟内且在掷伤害或下次掷骰前.pulp_zh', 'A.post.blast.zh', 1, action,
         '消耗幸运 · 30 分钟内且在掷伤害或下次掷骰前', 'peer', 'open:luck', zh=True)
    show('luck.消耗幸运.pulp_zh', 'C.skill.zh.25', 1, action, '消耗幸运…', 'hero', 'open:luck', zh=True)
    action = 'engine.discord.action_groups.press,custom=jg:p'
    show('luck.spend_luck_30_min_or_until_your_next_r.pulp.C.augment.10.24.read', 'C.augment.10.24.read', 2, action,
         'Spend Luck · 30 min or until your next roll', 'hero', 'open:luck')
    show('luck.spend_luck_30_min_or_until_your_next_r.std.C.skill.7e.fail', 'C.skill.7e.fail', 2, action,
         'Spend Luck · 30 min or until your next roll', 'hero', 'open:luck', std=True)
    show('luck.spend_luck_before_damage_next_roll_or.pulp.damage_offers.hidden', 'damage_offers.hidden', 4, action,
         'Spend Luck · before damage, next roll or 30 min', 'hero', 'open:luck')
    show('luck.spend_luck_before_healing_next_roll_or.std.R.hurt.aid.old.7e', 'R.hurt.aid.old.7e', 5, action,
         'Spend Luck · before healing, next roll or 30 min', 'peer', 'open:luck', std=True)
    show('luck.spend_luck_before_healing_next_roll_or.pulp.R.hurt.aid.old.pulp', 'R.hurt.aid.old.pulp', 5, action,
         'Spend Luck · before healing, next roll or 30 min', 'peer', 'open:luck')
    show('luck.spend_luck.pulp.C.augment.10.11.read', 'C.augment.10.11.read', 2, action,
         'Spend Luck…', 'hero', 'open:luck')
    show('luck.spend_luck.std.C.skill.7e.hard', 'C.skill.7e.hard', 3, action,
         'Spend Luck…', 'hero', 'open:luck', std=True)
    show('luck.消耗幸运_30_分钟内且在下次掷骰前.pulp_zh.C.skill.zh.61', 'C.skill.zh.61', 2, action,
         '消耗幸运 · 30 分钟内且在下次掷骰前', 'hero', 'open:luck', zh=True)
    show('luck.消耗幸运.pulp_zh.C.skill.zh.25', 'C.skill.zh.25', 3, action, '消耗幸运…', 'hero', 'open:luck', zh=True)
    action = 'engine.discord.contests.side.<locals>.press,custom=opposed_luck'
    show('luck.spend_luck_ada.pulp', 'A.post.npc-attack.armour0.early', 3, action,
         'Spend Luck: Ada', 'hero', 'open:luck')
    show('luck.spend_luck_bob.std', 'A.post.npc-attack.7e.above', 3, action,
         'Spend Luck: Bob', 'hero', 'open:luck', std=True)
    show('luck.spend_luck_erin.pulp', 'C.opposed.pulp.fail.CON', 3, action, 'Spend Luck: Erin', 'peer', 'open:luck')
    show('luck.spend_luck_fin.std', 'C.opposed.7e.fail.CON', 3, action,
         'Spend Luck: Fin', 'peer', 'open:luck', std=True)
    show('luck.spend_luck.std.A.post.npc-attack.7e.above', 'A.post.npc-attack.7e.above', 1, action,
         'Spend Luck…', 'hero', 'open:luck', std=True)
    show('luck.spend_luck.pulp.A.post.npc-attack.armour0.early', 'A.post.npc-attack.armour0.early', 1, action,
         'Spend Luck…', 'hero', 'open:luck')
    show('luck.消耗幸运.pulp_zh.attack_start.dodge', 'attack_start.dodge', 1, action,
         '消耗幸运…', 'hero', 'open:luck', zh=True)
    show('luck.ada.pulp_zh.attack_start.dodge', 'attack_start.dodge', 5, action,
         '花费幸运：Ada', 'hero', 'open:luck', zh=True)
    show('luck.erin.pulp_zh', 'attack_start.dodge', 5, action, '花费幸运：Erin', 'peer', 'open:luck', zh=True)
    action = 'engine.discord.post_views.JoinedView._draw.<locals>.change'
    show('luck.next.pulp', 'luck_offers.many', 14, action, '▶', 'hero', 'page')
    show('luck.previous.pulp', 'luck_offers.many', 14, action, '◀', 'hero', 'page')
