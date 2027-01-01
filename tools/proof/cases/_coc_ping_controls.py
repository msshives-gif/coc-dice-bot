"""Controls newly reached by the bilingual Keeper scenarios and the named join offers."""


async def invited(g, name, fresh):
    from cases import rehearsal

    if name == "Maps":
        await g.keep("rename", name)
    await rehearsal.invite(g, fresh, name)


def declare(add):
    play = "apps.discord_bot.play."
    add("campaign.invite_maps", invited, None,
        'apps.discord_bot.campaigns.join_views.JoinOfferView._joiner.<locals>.join,stored=join.offer',
        "Join Maps", "hero", "join")
    add("campaign.invite_renamed", invited, None,
        'apps.discord_bot.campaigns.join_views.JoinOfferView._joiner.<locals>.join,stored=join.offer',
        "Join R2 Pulp", "hero", "join")
    add("keeper.notice_pay", 'zz_keeper_pings.shortfall.zh', 1,
        'apps.discord_bot.keeper.magic_point_shortfall.MagicChoice.pay,stored=magic',
        "支付 7 点生命值", "hero", "open:typed.resist", zh=True)
    add("combat.notice_npc_form", 'zz_keeper_pings.defence.zh', 6,
        play + 'combat.damage_views.NpcDamageModal,stored=npc',
        "掷非玩家角色伤害", "assistant", "dice damage:1", zh=True,
        fields=dict(formula="1d6", impales=True, last_bonus=False))
    add("combat.notice_knife", 'zz_keeper_pings.redraw.zh', 4,
        play + 'combat.damage_views._press.<locals>.cb',
        "掷伤害：Kitchen knife", "hero", "dice damage:9", zh=True)
    add("combat.notice_npc", 'zz_keeper_pings.defence.zh', 5,
        play + 'combat.damage_views._press.<locals>.cb',
        "掷非玩家角色伤害（守秘人）", "assistant", "form:掷非玩家角色伤害 open:npc", zh=True)
    add("pulp.notice_tough", 'zz_keeper_pings.tough.zh', 1,
        play + 'combat.pulp_tough_guy.ToughGuyButtons.place.<locals>.<lambda>,stored=tough',
        "硬汉（10 幸运）· 仅限有此天赋的受击者", "hero", "open:spend", zh=True)
    add("combat.notice_damage", 'zz_keeper_pings.payment.zh', 2,
        play + 'combat.soak_views.SoakView._open,stored=receipt',
        "输入伤害", "hero", "form:伤害", zh=True)
    add("pulp.notice_end", 'zz_keeper_pings.run.verdict.zh', 1,
        play + 'combat.talent_run_controls.controls.<locals>.add.<locals>.button.<locals>.callback,stored=run.end',
        "战斗结束", "hero", "fact:runEnd", zh=True)
    add("pulp.notice_hit", 'zz_keeper_pings.run.verdict.zh', 2,
        play + 'combat.talent_run_controls.controls.<locals>.add.<locals>.button.<locals>.callback,stored=run.verdict',
        "命中", "keeper", "answer:fx17b2_hit fact:verdict", zh=True)
    add("pulp.notice_miss", 'zz_keeper_pings.run.verdict.zh', 2,
        play + 'combat.talent_run_controls.controls.<locals>.add.<locals>.button.<locals>.callback,stored=run.verdict',
        "未命中", "keeper", "answer:fx17b2_miss fact:verdict", zh=True)
    add("combat.notice_dodge", 'zz_keeper_pings.defence.zh', 3,
        play + 'rolls.comparisons.ruling.<locals>.judge,key=dodge,stored=defence',
        "闪避（守秘人）", "keeper", "answer:dodge fact:defence", zh=True)
    add("combat.notice_fight", 'zz_keeper_pings.defence.zh', 3,
        play + 'rolls.comparisons.ruling.<locals>.judge,key=fight_back,stored=defence',
        "反击（守秘人）", "keeper", "answer:fight_back fact:defence", zh=True)
    add("combat.notice_swap", 'zz_keeper_pings.redraw.zh', 4,
        play + 'rolls.comparisons.ruling.<locals>.judge,key=swap,stored=swap',
        "另一方是攻击方（守秘人）", "keeper", "answer:swap fact:damage", zh=True)
    add("combat.notice_tie", 'zz_keeper_pings.redraw.zh', 4,
        play + 'rolls.comparisons.ruling.<locals>.judge,key=tie,stored=tie',
        "花费 4 幸运：赢下平局", "peer", "price", zh=True)
    add("rolls.notice_brawl", 'zz_keeper_pings.redraw.zh', 4,
        play + 'rolls.improvement_views.OpposedTickView._press.<locals>.cb,stored=tick',
        "标记斗殴成长（本人）", "hero", "tick:brawl", zh=True)
    add("luck.notice_realtime", 'zz_keeper_pings.roll.bout.zh', 1,
        play + 'rolls.roll_views.RollActionsView._bout.<locals>.cb,stored=roll.bout',
        "掷即时疯狂发作（守秘人）", "keeper", "dice answer:bout_real_time", zh=True)
    add("luck.notice_summary", 'zz_keeper_pings.roll.bout.zh', 1,
        play + 'rolls.roll_views.RollActionsView._bout.<locals>.cb,stored=roll.bout',
        "掷总结疯狂发作（守秘人）", "keeper", "dice answer:bout_summary", zh=True)
    add("pulp.notice_psychic", 'zz_keeper_pings.psychic.zh', 2,
        play + 'rolls.roll_views.RollActionsView._next.<locals>.cb,stored=psychic.pay',
        "支付消耗（1D6 魔法值）", "hero", "dice mp:1", zh=True)
    add("luck.notice_belief", 'zz_keeper_pings.belief.first.zh', 3,
        play + 'sanity.sanity_day_views.SanityButtons._belief,stored=belief.first',
        "亲历神话 · 转信（守秘人）", "keeper", "answer:believe event:resource loss:4", zh=True)
    add("wounds.notice_injury_resist", 'zz_keeper_pings.injury.zh', 3,
        play + 'wounds.hit_resistance.HitChoice.resist,stored=injury',
        "掷体质 · 疯狂体质", "hero", "roll:CON answer:resist hp:-3", zh=True)
    add("wounds.notice_typed_resist", 'zz_keeper_pings.typed.resist.zh', 1,
        play + 'wounds.hit_resistance.HitChoice.resist,stored=typed.resist',
        "掷体质 · 疯狂体质", "hero", "roll:CON answer:resist hp:-3", zh=True)
    add("wounds.notice_wound_resist", 'zz_keeper_pings.wound.zh', 1,
        play + 'wounds.hit_resistance.HitChoice.resist,stored=wound',
        "掷体质 · 疯狂体质", "hero", "roll:CON answer:resist hp:-3", zh=True)
    add("wounds.notice_injury_take", 'zz_keeper_pings.injury.zh', 3,
        play + 'wounds.hit_resistance.HitChoice.take,stored=injury',
        "承受原伤害", "hero", "answer:take hp:-7", zh=True)
    add("wounds.notice_typed_take", 'zz_keeper_pings.typed.resist.zh', 1,
        play + 'wounds.hit_resistance.HitChoice.take,stored=typed.resist',
        "承受原伤害", "hero", "answer:take hp:-7", zh=True)
    add("wounds.notice_wound_take", 'zz_keeper_pings.wound.zh', 1,
        play + 'wounds.hit_resistance.HitChoice.take,stored=wound',
        "承受原伤害", "hero", "answer:take hp:-7", zh=True)
    add("wounds.notice_apply", 'zz_keeper_pings.injury.zh', 1,
        play + 'wounds.hit_resistance.injury_button.<locals>.press,stored=apply.injury',
        "对 Ada 施加 7 点伤害（守秘人）", "keeper", "open:injury", zh=True)
    add("wounds.notice_ignore", 'zz_keeper_pings.damage.zero.zh', 6,
        play + 'wounds.zero_hit.ZeroChoice.ignore,stored=damage.zero',
        "忽略伤害（通常）", "keeper", "answer:ignore zero:11", std=True, zh=True)
    add("wounds.notice_kill", 'zz_keeper_pings.damage.zero.zh', 6,
        play + 'wounds.zero_hit.ZeroChoice.kill,stored=damage.zero',
        "致命一击", "keeper", "answer:kill zero:11", std=True, zh=True)
    add("rolls.notice_tick", 'zz_keeper_pings.psychic.zh', 2,
        'engine.discord.action_groups.press,custom=jg:c',
        "支付后标记占卜", "hero", "tick:divination", zh=True)
    add("tables.notice_result", 'zz_keeper_pings.table.zh', 1,
        'engine.discord.decisions._live,custom=jd:table',
        "应用到 Ada（守秘人）", "keeper", "open:table.hit", zh=True)
    add("tables.notice_table_take", 'zz_keeper_pings.table.zh', 3,
        'engine.discord.decisions._live,custom=jd:table.hit',
        "承受原伤害", "hero", "hp:-2 answer:take", zh=True)
    add("tables.notice_table_resist", 'zz_keeper_pings.table.zh', 3,
        'engine.discord.decisions._live,custom=jd:table.hit',
        "掷体质 · 疯狂体质", "hero", "roll:CON hp:-1 answer:resist", zh=True)
    add("combat.notice_soak", "witness_play.combat.follow.notice_damage.pulp_zh.used", 4,
        "apps.discord_bot.play.combat.soak_views.SoakModal",
        "本轮伤害", "hero", "soak:5 hp:-3", zh=True, fields=dict(damage="8", off="5"))
    add("combat.notice_stray", "witness_play.pulp.follow.notice_miss.pulp_zh.used", 4,
        "apps.discord_bot.play.combat.damage_views._press.<locals>.cb",
        "流弹伤害：.38 revolver", "hero", "dice damage:11", zh=True)
    add("combat.notice_attack_tie", "witness_play.combat.follow.notice_swap.pulp_zh.used", 6,
        "apps.discord_bot.play.rolls.comparisons.ruling.<locals>.judge,key=tie,stored=tie",
        "花费 3 幸运：赢下平局", "hero", "price", zh=True)
    add("rolls.notice_recover_brawl", "witness_play.rolls.follow.notice_brawl.pulp_zh.fresh", 6,
        "apps.discord_bot.play.rolls.offer_posts.update_tick,stored=tick",
        "标记斗殴成长（本人）", "hero", "tick:brawl", zh=True)
    add("rolls.notice_divination", "witness_play.pulp.follow.notice_psychic.pulp_zh.used", 4,
        "engine.discord.action_groups.press,custom=jg:c",
        "标记占卜成长（本人）", "hero", "tick:divination", zh=True)
    add("rolls.notice_medicine", "zz_keeper_pings.heals.zh", 7,
        "engine.discord.action_groups.press,custom=jg:c",
        "标记医学成长（本人）", "peer", "tick:medicine", std=True, zh=True)
