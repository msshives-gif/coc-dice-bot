"""Additional controls reached when operating both copies of a repeated menu."""
from cases._coc_table import Choice


def sets():
    groups = {}

    def add(name, source, at, action, label, owner, outcome, *, std=False, zh=False, fields=None):
        group, tail = name.split(".", 1)
        key = group + ".follow." + tail + (".std" if std else ".pulp") + ("_zh" if zh else "")
        check = (action, label, owner, outcome, fields, (), "hero" if owner == "peer" else "peer", None)
        groups[key] = ((source, at, std, zh), [check])

    play = "apps.discord_bot.play."
    for std, member in ((False, "Erin"), (True, "Dora")):
        for zh in (False, True):
            for kind, en, cn, at, fields in (
                ("adjust", "Adjust " + member, "调整 " + member, 5, {"#0": "-2"}),
                ("condition", "Add condition (Keeper) — " + member, "添加状态（守秘人） — " + member,
                 7, {"label_input": "Bruised"}),
                ("change", f"Change {member}'s sheet", f"修改 {member} 的角色卡", 11, {"what": "CON", "value": "61"}),
            ):
                suffix = ("std" if std else "pulp") + ("_zh" if zh else "")
                action = "apps.discord_bot.keeper.keeper_views." + kind.title() + "Modal,stored=keeper." + kind
                add("keeper." + kind, "witness_play.keeper.roster.pick." + suffix + ".copies", at,
                    action, cn if zh else en, "keeper", Choice("keeper.peer.form." + kind),
                    fields=fields, std=std, zh=zh)
    for price, level in ((14, "困难"), (32, "极难")):
        add("luck.price" + str(price), "witness_play.combat.对某次掷骰花费幸运.pulp_zh.copies", 5,
            play + "rolls.luck_offers.LuckMenu._press,custom=jg:p,stored=luck", f"{level}：−{price} 幸运",
            "peer", "price", zh=True)
    for zh in (False, True):
        source = "luck.3_4.pulp_zh" if zh else "luck.next_round_3_4_luck.pulp"
        add("luck.four", "witness_play." + source + ".copies", 12 if zh else 10,
            play + "luck.pulp_views.NextRoundView._next,stored=round",
            "下一轮（第 4 轮）：8 点幸运" if zh else "Next round (4): 8 Luck", "hero", "round:43", zh=zh)
        for level, price, previous, key, at in ((5, 16, "four", "five", 14), (6, 32, "five", "six", 18)):
            suffix = "pulp_zh" if zh else "pulp"
            add("luck." + key, f"witness_play.luck.follow.{previous}.{suffix}.copies", at + 2 * zh,
                play + "luck.pulp_views.NextRoundView._next,stored=round",
                f"下一轮（第 {level} 轮）：{price} 点幸运" if zh else f"Next round ({level}): {price} Luck",
                "hero", "round:35" if level == 5 else "fall:19", zh=zh)
    for n, at in ((3, 37), (11, 44)):
        add("rolls.page" + str(n), "witness_play.rolls.extra.pages.copies", at,
            "apps.discord_bot.recovery.question_recovery.Pages.__init__.<locals>.show",
            f"Resume ({n}/12)", "keeper", "buttons:Full buttons:Half buttons:Quarter", std=True)
    for kind, label, outcome in (("go", "仍要治疗", "event:pulp_heal hp:1"), ("cancel", "取消", "cancel:heal.again")):
        add("wounds." + kind, "C.pair.7e.First.First", 7,
            play + "wounds.heal_views.HealAgainView._" + kind + ",stored=heal.again",
            label, "peer", outcome, std=True, zh=True)
    add("wounds.sanity", "witness_play.wounds.避免死亡_全部幸运.pulp.copies", 15,
        play + "wounds.wound_followups.SanityRollView._san,stored=san.roll", "进行理智检定", "hero", "roll:SAN")
    add("combat.jam", "R.fight.jam-confirm.old.pulp", 1,
        play + "rolls.roll_views.RollActionsView._next.<locals>.cb", "无视大失败（10 点幸运）",
        "hero", "open:spend", zh=True)
    from cases import _coc_ping_controls
    _coc_ping_controls.declare(add)
    return groups


def register(add):
    from cases import _coc_ways, _coc_table
    from cases._coc_again import COPIES

    for name, ((source, step, std, zh), checks) in sets().items():
        script = _coc_table.run if name.startswith("keeper.") and not name.startswith("keeper.follow.notice_") else _coc_ways.run
        for way in ("used", "fresh", "copies"):
            if way != "copies" or name in COPIES:
                if name.startswith("campaign.follow.invite_"):
                    add(name + "." + way, source, checks[0][1].removeprefix("Join "), way == "fresh")
                else:
                    add(name + "." + way, script, source, step, checks, way, std=std, zh=zh)

