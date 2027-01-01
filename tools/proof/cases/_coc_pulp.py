"""Pulp controls. Each setup names an existing story and the step that publishes the offer."""


def register(show):
    action = 'apps.discord_bot.play.combat.pulp_tough_guy.ToughGuyButtons.place.<locals>.<lambda>,stored=tough'
    show('pulp.end_covered.pulp', 'A.typed.both.late', 4, action,
         'End of Tough Guy round', 'hero', 'answer:end soak:0', alternate="keeper")
    show('pulp.apply_tough_guy_2_left.pulp', 'R.fight.tough-second.old.pulp', 5, action,
         'Apply Tough Guy (2 left)', 'hero', 'event:revert soak:2 hp:2', alternate="keeper")
    show('pulp.apply_tough_guy_5_left.pulp', 'A.typed.adjust.early', 3, action,
         'Apply Tough Guy (5 left)', 'hero', 'event:revert soak:5 hp:5', alternate="keeper")
    show('pulp.end_of_tough_guy_round.pulp', 'A.typed.adjust.early', 3, action,
         'End of Tough Guy round', 'hero', 'answer:end soak:0', alternate="keeper")
    show('pulp.tough_guy_10_luck_ada.pulp', 'A.post.auto.armour0.late', 3, action,
         'Tough Guy (10 Luck) · Ada', 'hero', 'open:spend', alternate="keeper")
    show('pulp.tough_guy_10_luck_target_with_talent.pulp', 'A.post.auto.armour0.early', 1, action,
         'Tough Guy (10 Luck) · Target with talent', 'hero', 'open:spend')
    action = 'apps.discord_bot.play.combat.talent_run_controls.controls.<locals>.add.<locals>.button.<locals>.callback,stored=run.end'
    show('pulp.end_of_fight.pulp', 'B.shot.answer-1', 1, action, 'End of fight', 'hero', 'fact:runEnd',
          alternate="keeper")
    show('pulp.end_of_fight_ada.pulp', 'contests.miss', 2, action, 'End of fight · #⟨⟩ Ada', 'hero', 'fact:runEnd',
          alternate="keeper")
    action = 'apps.discord_bot.play.combat.talent_run_controls.controls.<locals>.add.<locals>.button.<locals>.callback,stored=run.verdict'
    show('pulp.dodge_fails.pulp', 'C.run.dodge.hit', 3, action,
         'Dodge fails', 'keeper', 'answer:fx17b2_failed fact:verdict', alternate="assistant")
    show('pulp.dodge_fails_ada.pulp', 'contests.miss', 2, action,
         'Dodge fails · #⟨⟩ Ada', 'keeper', 'answer:fx17b2_failed fact:verdict', alternate="assistant")
    show('pulp.dodge_succeeds.pulp', 'C.run.dodge.hit', 3, action,
         'Dodge succeeds', 'keeper', 'answer:fx17b2_dodged fact:verdict', alternate="assistant")
    show('pulp.dodge_succeeds_ada.pulp', 'contests.miss', 2, action,
         'Dodge succeeds · #⟨⟩ Ada', 'keeper', 'answer:fx17b2_dodged fact:verdict', alternate="assistant")
    show('pulp.hit.pulp', 'B.shot.answer-1', 2, action,
         'Hit', 'keeper', 'answer:fx17b2_hit fact:verdict', alternate="assistant")
    show('pulp.miss.pulp', 'B.shot.answer-1', 2, action,
         'Miss', 'keeper', 'answer:fx17b2_miss fact:verdict', alternate="assistant")
    action = 'apps.discord_bot.play.luck.pulp_cog.UnderstandingView.used'
    show('pulp.answer_received_use_insane_understandi.pulp', 'ledger_views.insight', 2, action,
         'Answer received · use Insane understanding', 'hero', 'event:understanding_used', alternate="keeper")
    show('pulp.已获回答_消耗疯狂理解.pulp_zh', 'a_pulp.talents.zh', 8, action,
         '已获回答，消耗疯狂理解', 'hero', 'event:understanding_used', zh=True, alternate="keeper")
    action = 'apps.discord_bot.play.rolls.failed_casting.casting_button.<locals>.press,stored=roll.casting'
    show('pulp.casting.pulp', 'table_controls.casting', 3, action,
         'Keeper · Failed casting', 'keeper', 'dice casting', alternate="assistant")
    show('pulp.casting.pulp_zh', 'rehearsal.casting.zh', 3, action,
         '守秘人 · 施法失败', 'keeper', 'dice casting', zh=True, alternate="assistant")
    action = 'apps.discord_bot.play.rolls.keeper_pick_views.KeeperPickView._cancel,stored=talent'
    show('pulp.cancel_the_request.pulp', 'B.effect.answer-1', 1, action,
         'Cancel the request', 'hero', 'cancel:talent')
    show('pulp.取消请求.pulp_zh', 'B.effect.zh', 1, action, '取消请求', 'hero', 'cancel:talent', zh=True)
    action = 'apps.discord_bot.play.rolls.keeper_pick_views.KeeperPickView._pick.<locals>.cb,stored=talent'
    show('pulp.keeper_a_bonus_die.pulp', 'B.effect.answer-1', 1, action,
         'Keeper: a bonus die', 'keeper', 'choice:bonus_die', alternate="assistant")
    show('pulp.keeper_the_roll_one_difficulty_level_e.pulp', 'B.effect.answer-1', 1, action,
         'Keeper: the roll one difficulty level easier', 'keeper', 'choice:easier', alternate="assistant")
    show('pulp.守秘人_一个奖励骰.pulp_zh', 'B.effect.zh', 1, action, '守秘人：一个奖励骰', 'keeper', 'choice:bonus_die', zh=True,
          alternate="assistant")
    show('pulp.守秘人_难度降低一级.pulp_zh', 'B.effect.zh', 1, action, '守秘人：难度降低一级', 'keeper', 'choice:easier', zh=True,
          alternate="assistant")
    action = 'apps.discord_bot.play.rolls.keeper_pick_views.KeeperPickView._roll.<locals>.cb,stored=talent'
    show('pulp.roll_with_it.pulp', 'B.effect.answer-1', 2, action,
         'Roll with it', 'hero', 'roll:intimidate fact:influence')
    show('pulp.roll_without_the_talent.pulp', 'B.effect.answer-1', 1, action,
         'Roll without the talent', 'hero', 'roll:intimidate answer:without')
    show('pulp.不用该天赋掷骰.pulp_zh', 'B.effect.zh', 1, action,
         '不用该天赋掷骰', 'hero', 'roll:intimidate answer:without', zh=True)
    show('pulp.使用它掷骰.pulp_zh', 'B.effect.zh', 2, action, '使用它掷骰', 'hero', 'roll:intimidate fact:influence', zh=True)
    action = 'apps.discord_bot.play.rolls.psychic_costs.PsychicAmountModal,stored=psychic.amount'
    show('pulp.pay_the_power_s_cost.pulp', 'pending_answers.live.psychic.amount', 4, action,
         "Pay the power's cost", 'hero', 'mp:3', fields={'amount': '3'})
    action = 'apps.discord_bot.play.rolls.psychic_costs.PsychicConView._con,stored=psychic'
    show('pulp.roll_con_psychic_cost.pulp', 'cost.power', 4, action, 'Roll CON (psychic cost)', 'hero', 'roll:CON hp:-4 mp:2')
    action = 'apps.discord_bot.play.rolls.roll_views.RollActionsView._apply.<locals>.cb,stored=roll.effect'
    show('pulp.power_lifter_a_bonus_die.pulp', 'pending_answers.live.roll.effect', 1, action,
         'Power Lifter: a bonus die', 'hero', 'roll:STR fact:influence')
    action = 'apps.discord_bot.play.rolls.roll_views.RollActionsView._next.<locals>.cb'
    show('pulp.roll_con_psychic_cost.pulp.cost.power', 'cost.power', 4, action,
         'Roll CON (psychic cost)', 'hero', 'open:psychic')
    action = 'apps.discord_bot.play.rolls.roll_views.RollActionsView._next.<locals>.cb,stored=psychic.pay'
    show('pulp.pay_the_cost_1d6_mp.pulp', 'roll_offers.power.paid', 1, action,
         'Pay the cost (1D6 MP)', 'hero', 'dice mp:1')
    show('pulp.pay_the_cost_1d6_1_mp.pulp', 'C.psychic.after.15', 1, action,
         'Pay the cost (1D6+1 MP)', 'hero', 'dice mp:2')
    show('pulp.pay_the_cost_5_mp.pulp', 'C.psychic.after.15', 3, action, 'Pay the cost (5 MP)', 'hero', 'mp:5')
    show('pulp.pay_the_cost_enter_mp.pulp', 'pending_answers.live.psychic.amount', 3, action,
         'Pay the cost (enter MP)', 'hero', 'form:Pay open:psychic.amount')
