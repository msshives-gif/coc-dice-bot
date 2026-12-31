"""Tables controls. Each setup names an existing story and the step that publishes the offer."""


def register(show):
    action = 'engine.discord.decisions._Form,stored=table.mark'
    show('tables.which_phobia.pulp', 'table_controls.name', 2, action,
         'Which phobia?', 'keeper', 'event:condition_add', fields={'line': 'Station clocks'},
          alternate="assistant")
    action = 'engine.discord.decisions._live,custom=jd:amnesia'
    show('tables.crisis.pulp', 'pending_answers.live.amnesia', 1, action,
         'Crisis: Luck roll', 'hero', 'dice event:amnesia_luck')
    show('tables.talents_return.pulp', 'ledger_views.crisis', 1, action,
         'Talents return', 'hero', 'event:condition_remove', alternate="keeper")
    show('tables.view_result.pulp', 'table_posts.lost.crisis', 2, action, 'View result', 'hero', 'result:Luck_roll')
    show('tables.天赋恢复.pulp_zh', 'a_pulp.restrictions.zh', 7, action,
         '天赋恢复', 'hero', 'event:condition_remove', zh=True, alternate="keeper")
    action = 'engine.discord.decisions._live,custom=jd:table'
    show('tables.draft_eye.pulp', 'phone_steps.regression.resources', 34, action,
         'Add Beady Eye to Morgan', 'hero', 'talent:beady_eye')
    show('tables.draft_will.pulp', 'phone_steps.regression.resources', 34, action,
         'Add Strong Willed to Morgan', 'hero', 'talent:strong_willed')
    show('tables.add_alert_to_ada.pulp', 'table_posts.awards', 1, action, 'Add Alert to Ada', 'hero', 'talent:alert')
    show('tables.add_beady_eye_to_morgan.pulp', 'morgan', 4, action,
         'Add Beady Eye to Morgan', 'hero', 'talent:beady_eye')
    show('tables.add_insane_constitution_to_ada.pulp', 'table_posts.expired.insane', 1, action,
         'Add Insane constitution to Ada', 'hero', 'talent:insane_constitution')
    show('tables.add_lore_to_ada.pulp', 'table_posts.awards', 1, action, 'Add Lore to Ada', 'hero', 'talent:lore')
    show('tables.add_quick_healer_to_ada.pulp', 'table_posts.expired.talent', 1, action,
         'Add Quick Healer to Ada', 'hero', 'talent:quick_healer')
    show('tables.add_strong_willed_to_ada.pulp', 'table_posts.expired.talent', 1, action,
         'Add Strong Willed to Ada', 'hero', 'talent:strong_willed')
    show('tables.add_strong_willed_to_morgan.pulp', 'morgan', 4, action,
         'Add Strong Willed to Morgan', 'hero', 'talent:strong_willed')
    show('tables.apply_to_ada.pulp', 'table_posts.personal.joined', 3, action,
         'Apply to Ada', 'hero', 'fact:hero answer:apply sheet_hp:22')
    show('tables.apply_to_ada_keeper.pulp', 'A.effect.battered.above', 1, action,
         'Apply to Ada (Keeper)', 'keeper', 'hp:-7 fact:battered', alternate="assistant")
    show('tables.apply_to_bob.std', 'table_posts.personal.std.joined', 4, action,
         'Apply to Bob', 'hero', 'open:table.hit', std=True)
    show('tables.apply_to_bob_keeper.std', 'A.effect.7e', 1, action,
         'Apply to Bob (Keeper)', 'keeper', 'hp:-4 fact:battered', std=True, alternate="assistant")
    show('tables.luck_roll_treasured_possession.pulp', 'table_posts.expired.robbed', 1, action,
         'Luck roll: Treasured Possession', 'hero', 'dice fact:roll answer:robbed')
    show('tables.luck_roll_treasured_possession.std', 'table_posts.expired.robbed.std', 1, action,
         'Luck roll: Treasured Possession', 'hero', 'dice fact:roll answer:robbed', std=True)
    show('tables.roll_a_mania_keeper.pulp', 'table_posts.expired.mania', 1, action,
         'Roll a mania (Keeper)', 'keeper', 'dice result:Manias|躁狂症', alternate="assistant")
    show('tables.roll_a_mania_keeper.std', 'table_posts.expired.mania.std', 1, action,
         'Roll a mania (Keeper)', 'keeper', 'dice result:Manias|躁狂症', std=True, alternate="assistant")
    show('tables.roll_a_phobia_keeper.pulp', 'table_controls.name', 1, action,
         'Roll a phobia (Keeper)', 'keeper', 'dice result:Phobias', alternate="assistant")
    show('tables.roll_a_phobia_keeper.std', 'table_posts.expired.phobia.std', 1, action,
         'Roll a phobia (Keeper)', 'keeper', 'dice result:Phobias', std=True, alternate="assistant")
    show('tables.view_result.pulp.table_controls.pick', 'table_controls.pick', 2, action,
         'View result', 'keeper', 'result:Phobias', alternate="assistant")
    show('tables.view_result.std', 'table_posts.expired.mania.std', 2, action,
         'View result', 'keeper', 'result:Manias', std=True, alternate="assistant")
    show('tables.掷躁狂症_守秘人.pulp_zh', 'table_posts.restart.mania.zh', 1, action,
         '掷躁狂症（守秘人）', 'keeper', 'dice result:Manias|躁狂症', zh=True, alternate="assistant")
    show('tables.查看结果.pulp_zh', 'table_posts.restart.mania.zh', 2, action, '查看结果', 'keeper', 'result:躁狂症', zh=True,
          alternate="assistant")
    action = 'engine.discord.decisions._live,custom=jd:table.hit'
    show('tables.ignore_damage_usual.std', 'table_posts.expired.ignore.std', 3, action,
         'Ignore damage (usual)', 'keeper', 'answer:ignore event:hp_hit zero:2', std=True, alternate="assistant")
    show('tables.killing_blow.std', 'table_posts.expired.ignore.std', 3, action,
         'Killing blow', 'keeper', 'answer:kill event:hp_hit zero:2', std=True, alternate="assistant")
    show('tables.roll_con_insane_constitution.pulp', 'A.effect.casting.fail', 2, action,
         'Roll CON · Insane constitution', 'hero', 'roll:CON hp:-1 answer:resist', alternate="keeper")
    show('tables.take_it_as_it_is.pulp', 'A.effect.casting.fail', 2, action,
         'Take it as it is', 'hero', 'hp:-2 answer:take', alternate="keeper")
    action = 'engine.discord.decisions._live,custom=jd:table.mark'
    show('tables.add_as_condition_keeper.pulp', 'B.bout.answer-1', 1, action,
         'Add as condition (Keeper)', 'keeper', 'event:condition_add', alternate="assistant")
    show('tables.add_as_condition_keeper.std', 'R.sanity.over.old.7e', 1, action,
         'Add as condition (Keeper)', 'keeper', 'event:condition_add', std=True, alternate="assistant")
    show('tables.添加为状态_守秘人.pulp_zh', 'B.bout.zh', 1, action, '添加为状态（守秘人）', 'keeper', 'event:condition_add', zh=True,
          alternate="assistant")
