"""Seating, request review, closing a campaign and restoring a returning player."""
from cases._coc_effects import controls, facts, text


async def review(g, denial):
    # Two pending applications and a third player who stays seated.
    for who in ("peer", "hero"):
        await g.press(await g.cmd("campaign leave", who=who), "confirm_button", who)
        await g.cmd("campaign join", g.name[who], who=who)
    roster = await g.keep("panel")
    menu = roster.get("requests")[2]
    index, = [i for i, opt in enumerate(menu.options) if g.name["hero"] in opt.label]
    request = await g.option(roster, "requests", index, g.r.K)
    if denial:
        await g.press(request, 1, g.r.K)


async def named_offer(g, name):
    from cases.rehearsal import invitation

    await invitation(g, name)
    # The invitation is for the just-finished investigator, not the original seat.
    g.invited_sheet = g.r.InvestigatorService(g.db).find(g.uid("hero"), g.r.HERO).id


def register(show):
    offer = "apps.discord_bot.campaigns.join_views.JoinOfferView._joiner.<locals>.join,stored=join.offer"
    live = "engine.discord.decisions._live,custom=jd:campaign."
    old = "apps.discord_bot.posts.panels.ConfirmView._"
    request = "engine.discord.campaign_requests."
    for std in (False, True):
        for zh in (False, True):
            language = "zh" if zh else "en"
            rules = "7e" if std else "pulp"
            label = ("加入 " if zh else "Join ") + ("Lamp" if std else "Masks")
            show("campaign.offer", f"G.{rules}.basic.{language}", 5, offer, label, "request",
                 who="hero", std=std, zh=zh)
            for kind in ("end", "leave", "remove"):
                who = "hero" if kind == "leave" else "keeper"
                story = f"F.{rules}.{kind}.clean.{language}"
                if kind == "leave":
                    story = f"D.{rules}.extra.offer.{language}"
                for key, caption in (("confirm", "确认" if zh else "Confirm"), ("cancel", "取消" if zh else "Cancel")):
                    outcome = kind if key == "confirm" else "cancel"
                    show(f"campaign.{kind}.{key}", story, 1, live + kind, caption, outcome,
                         who=who, std=std, zh=zh)
                    # The historical prompts were drawn only for Masks.
                    if not std:
                        source = f"decision_post.old.{kind}.confirm"
                        show(f"campaign.legacy.{kind}.{key}", source, 1, old + key + ",stored=campaign." + kind,
                             caption, outcome, who=who, zh=zh)
            for key, en, cn in (("approve", "Approve (Keeper)", "批准（守秘人）"), ("deny", "Deny (Keeper)", "拒绝（守秘人）"),
                                ("back", "Back", "返回"), ("confirm", "Confirm (Keeper)", "确认（守秘人）"),
                                ("cancel", "Cancel", "取消")):
                denial = key in ("confirm", "cancel")
                action = request + (f"Denial._{key},stored=console" if denial else f"RequestView._{key},stored=join")
                show("campaign.review." + key, review, denial, action, cn if zh else en, "review." + key,
                     std=std, zh=zh, other="third")

    for key, name in (("maps", "Maps"), ("r2", "R2 Pulp")):
        show("campaign.offer." + key, named_offer, name, offer, "Join " + name, "invited", who="hero")

    action = "apps.discord_bot.campaigns.rejoin.ApplyView._press.<locals>.press,stored=rejoin"
    for std, zh, kind, label, source, step in (
        (True, False, "fatal", "Ask about treatment", "waiting.reissued", 11),
        (True, False, "dying", "Ask for dying roll", "table_posts.personal.std.joined", 6),
        (False, False, "dying", "Ask for dying roll", "pending_answers.rejoin.con.dying", 7),
        (True, False, "hourly", "Ask for hourly CON", "pending_answers.rejoin.con.hourly", 11),
        (True, False, "week", "Ask for weekly recovery", "pending_answers.rejoin.week", 10),
        (True, False, "major", "Ask for wound CON", "pending_answers.rejoin.con.major", 7),
        (False, False, "avoid", "Offer Avoid death", "F.pulp.approve-invite.marks.en", 11),
        (True, False, "conscious", "Offer Stay conscious", "pending_answers.rejoin.typed.zero", 8),
        (False, False, "conscious", "Offer Stay conscious", "pending_answers.rejoin.conscious", 8),
        (True, False, "wake", "Offer wake-up", "pending_answers.rejoin.wake", 11),
        (False, True, "avoid", "重发避免死亡选项", "F.pulp.approve-invite.marks.zh", 11),
        (True, True, "major", "重发重伤体质检定", "F.7e.approve-invite.marks.zh", 11),
    ):
        show("campaign.return." + kind, source, step, action, label, "return." + kind,
             std=std, zh=zh, alternate="assistant")
        if not zh and kind not in ("avoid", "major"):
            cn = {"dying": "重发濒死检定", "hourly": "重发每小时体质检定", "week": "重发每周恢复检定",
                  "conscious": "重发保持清醒选项", "wake": "重发恢复意识选项", "fatal": "重发治疗裁定"}
            show("campaign.return." + kind, source, step, action, cn[kind], "return." + kind,
                 std=std, zh=True, alternate="assistant")


def check(g, row, outcome, data):
    cid = g.reader.ids.get("campaign", g.cid)
    hero = g.reader.ids.get("hero", g.iid["hero"])
    uid = str(g.uid("hero"))
    events = facts(row, "history")
    questions = [q for q in facts(row, "decision") if "kind" in q]
    assert not row["dice"]
    if outcome.startswith("return."):
        kind = outcome.split(".")[1]
        assert any(q["kind"] == "rejoin" and q["status"] == "answered" and q["campaign"] == cid
                   and q["hero"] == hero and q["snapshot"]["data"]["action"] == kind for q in questions), questions
        next_kind = {"fatal": "fatal.rule", "hourly": "con.hourly", "major": "con.major",
                     "dying": "con.standard" if g.standard else "con.dying", "avoid": "con.dying"}.get(kind, kind)
        assert [(q["kind"], q["campaign"], q["hero"]) for q in questions if q["status"] == "open"] == [
            (next_kind, cid, hero)]
        assert controls(row) and g.name["hero"] in text(row), row
        return
    if outcome == "cancel" or outcome == "review.cancel":
        assert not events and any(q["status"] == "withdrawn" for q in questions), questions
        return
    if outcome == "review.back":
        assert not events and g.name["third"] in str(row["messages"]) and controls(row)
        return
    if outcome == "review.deny":
        assert not events and any(q["kind"] == "console" and q["hero"] == hero and q["campaign"] == cid
                                  for q in questions) and controls(row), questions
        return
    if outcome == "end":
        assert events and all(e["campaign"] == cid for e in events)
        assert [(c["campaign"], c["status"]) for c in facts(row, "campaign") if "status" in c] == [(cid, "archived")]
        assert {(p["campaign"], p["hero"], p["status"]) for p in facts(row, "participation") if "status" in p} == {
            (cid, g.reader.ids.get("hero", iid), "left") for iid in g.iid.values()}
        return
    if outcome == "invited":
        hero = g.reader.ids.get("hero", g.invited_sheet)
        assert "Morgan" in str(row["messages"]) and any(not m["private"] for m in row["messages"])
        outcome = "join"
        receipt, = [m for m in row["messages"] if m.get("post") == data["press"]["post"]]
        assert receipt["private"] and "Active here" in receipt["embeds"][0]["description"]
        assert [c["style"] for c in receipt["controls"] if c.get("label") == "Make active"] == [2]
    if outcome == "request":
        hero = g.reader.ids.get("hero", g.db.execute("SELECT character_id FROM characters WHERE name='Rita' "
                                                    "AND owner=?", (uid,)).fetchone()[0])
    kind = {"review.approve": "join", "review.confirm": "deny"}.get(outcome, outcome)
    status = {"join": "active", "request": "requested"}.get(kind, "removed")
    assert [(m["campaign"], m["user"], m["status"]) for m in facts(row, "membership")] == [(cid, uid, status)], row
    assert [(e["campaign"], e["kind"]) for e in events] == [(cid, kind)], events
    if kind == "request":
        assert facts(row, "membership")[0]["pendingHero"] == hero
        # A pending request leaves the sheet editable on the same Finish receipt.
        press = data["press"]
        _, _, items = g.views[press["post"], press["edition"]]
        labels = [item.label for i, item in enumerate(items) if i != press["index"]]
        receipt, = [m for m in row["messages"] if m.get("post") == press["post"]]
        assert receipt["private"] and receipt["embeds"] and labels
        assert [c["label"] for c in receipt["controls"]] == labels
    if kind in ("leave", "remove", "join"):
        assert [(p["campaign"], p["hero"], p["user"], p["status"]) for p in facts(row, "participation")
                if "status" in p] == [(cid, hero, uid, "active" if kind == "join" else "left")], row


async def commands(g):
    """Confirm a new room, then link a different channel to an explicit existing table."""
    from cases._coc_changes import changes
    g.setup.append(["reserves"])
    g.game.prepare(g, g.setup[-1:])
    svc = g.r.CampaignService(g.db)
    original = g.ch
    spare = g.r.rs.LOUNGE
    target = 776655443322110099
    g.at(spare)
    with changes(g, "create", channel=spare):
        await g.cmd("campaign create", "Pier", ruleset=g.r.play.choice("coc7e" if g.standard else "pulp"), who=g.r.K)
    new = svc.campaign_for_channel(spare)
    assert new.name == "Pier" and new.id != g.cid
    g.at(original)
    g.require_player("peer")
    with changes(g, "refused"):
        await g.cmd("keeper channel", True, who="peer", target=g.channel(target))
    assert not svc.campaign_for_channel(target) and all(m["private"] for m in g.line["messages"] if m["kind"] != "defer")
    camp = "Lamp" if g.standard else "Masks"
    choices = await g.autocomplete("keeper panel", "campaign", camp, who=g.r.K)
    with changes(g, "link", channel=target):
        await g.keep("channel", True, campaign=choices[0], target=g.channel(target))
    assert svc.campaign_for_channel(target).id == g.cid
    await g.restart()
    assert svc.campaign_for_channel(original).id == g.cid and svc.campaign_for_channel(spare).id == new.id
    g.at(target)
    await g.cmd("campaign info")
    assert camp in str(g.line["messages"]) and "Pier" not in str(g.line["messages"])
    with changes(g, "unlink", channel=target):
        await g.keep("channel", False)
    assert not svc.campaign_for_channel(target) and svc.campaign_for_channel(original).id == g.cid
    g.at(original)
    with changes(g, "leave"):
        await g.leave()
    with changes(g, "invite"):
        await g.keep("invite", {"user": g.uid("hero")})
    with changes(g, "join"):
        await g.cmd("campaign join", g.name["hero"], campaign=camp)
    assert list(map(tuple, g.db.execute("SELECT campaign_id,character_id FROM campaign_cast WHERE user_id=? AND status='active'",
                        (str(g.uid("hero")),)))) == [(g.cid, g.iid["hero"])]
    g.require_player("hero")


def reopened(show, after):
    """Play controls first exposed in the Chinese rejoin paths."""
    def case(group, key, cause, step, action, caption, owner, effect, alternate=None):
        source = {"week": "pending_answers.rejoin.week", "wake": "pending_answers.rejoin.wake",
                  "hourly": "pending_answers.rejoin.con.hourly", "dying": "table_posts.personal.std.joined"}[cause]
        show(f"{group}.rejoin_{key}.std_zh", source, step, action, caption, owner, effect,
             std=True, zh=True, alternate=alternate)

    views = "apps.discord_bot.play.wounds."
    case("wounds", "bonus", "week", 4, views + "rest_recovery_views.RecoveryDiceView._picked,stored=week",
         "奖励骰或惩罚骰", "keeper", "roll:CON event:wound_recovery hp:2", "assistant")
    case("wounds", "week", "week", 3, views + "rest_recovery_views.RecoveryView._press.<locals>.cb,stored=week",
         "恢复检定：Bob", "hero", "menu", "keeper")
    case("wounds", "wake", "wake", 5, views + "wake_views.WakeView._wake,stored=wake",
         "醒来（守秘人） · #⟨⟩ Bob", "keeper", "event:condition_remove", "assistant")
    case("luck", "heal", "hourly", 2, "engine.discord.action_groups.press,custom=jg:c",
         "消耗幸运 · 30 分钟内且在治疗或下次掷骰前", "peer", "open:luck")
    case("tables", "bob", "dying", 4, "engine.discord.decisions._live,custom=jd:table",
         "应用到 Bob", "hero", "open:table.hit")


    after("luck.rejoin_heal.std_zh", "luck.rejoin_price.std_zh",
          "apps.discord_bot.play.rolls.luck_offers.LuckMenu._press,custom=jg:p,stored=luck",
          "极难：−18 幸运", "price", recovered=True)
    for key, label in (("ignore", "忽略伤害（通常）"), ("kill", "致命一击")):
        after("tables.rejoin_bob.std_zh", f"tables.rejoin_{key}.std_zh",
              "engine.discord.decisions._live,custom=jd:table.hit", label,
              f"answer:{key} zero:2", recovered=True)
    after("tables.rejoin_ignore.std_zh", "wounds.rejoin_undo.std_zh",
          "apps.discord_bot.play.wounds.zero_hit.PersonalUndo.undo,stored=undo", "撤销本次裁定", "answer:undo zero:2")
