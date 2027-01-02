"""Restartable public movement controls and private Warden impact decisions."""
from functools import partial
import json
import re

import discord

from engine.discord import announcer, decisions, decision_types as dt, replies, sheets, tasks
from engine.storage import questions
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table import audience, results, shown_ids, waiting_feed
from engine.table.contracts import Change
from engine.text.i18n import render
from apps.mosh_bot import receipt_posts, ships as ui
from moshbot import enemies, engagements, ship_hits, ships


def button(label, action, key, disabled=False):
    code = f"ship:fight:{action}:{key}"
    item = discord.ui.Button(label=label, custom_id=code, disabled=disabled)
    item.callback = partial(ui.press, custom=code)
    return item


def controls(tx, test, viewer):
    hit = ship_hits.lookup(tx, test.id)
    if not hit or viewer and not enemies.authority(tx, test.campaign, viewer.user):
        return
    disabled = bool(ship_hits.refused(tx, hit, False)) or not enemies.settings()
    yield button(render("battle_note"), "hit", test.id, disabled)
    yield button(render("battle_discard"), "void", test.id, disabled)


def motion_view(move):
    view = announcer.View(timeout=900)
    if move["advantage"] == "choose":
        for key in ("bids", "costs"):
            view.add_item(button(render("battle_basis_" + key), key, move["seal_event"]))
    else:
        for key in ("crew", "enemy"):
            view.add_item(button(render("battle_roll_" + key), key, move["seal_event"], bool(move[key + "_test"])))
    return view


def refresh(tx, it, event, view=None, *, text=None):
    if post := results.receipt_address(tx, event, "ship_combat"):
        tasks.schedule(receipt_posts.refresh_post(it, *post, view=view, text=text))


def refresh_movement(it, result):
    if not result or result.status != "done" or not result.tests:
        return
    with get_conn(it.client.db_path) as tx:
        row = tx.execute("SELECT * FROM mosh_ship_movements WHERE ? IN (crew_test,enemy_test)",
                         (result.tests[0],)).fetchone()
        if row:
            event = row["controls_event"]
            refresh(tx, it, event, motion_view(row) if row["status"] == "revealed" else None,
                    text=ships.receipts(tx, (event,), "channel")[0])


def retired_posts(tx, event, it):
    """Run even if a crew check takes the receipt's single view."""
    ends = set()
    for key, end in tx.execute("SELECT test_id,end_event FROM mosh_ship_hits JOIN mosh_engagements USING(open_event) "
                               "WHERE applied_event=?", (event,)):
        receipt_posts.redraw(tx, it, key)
        if end:
            ends.add(end)
    for end in ends:
        refresh(tx, it, end, outstanding(tx, end), text=ships.receipts(tx, (end,), "channel")[0])
    for key, in tx.execute("SELECT test_id FROM mosh_ship_hits JOIN mosh_engagements USING(open_event) "
                           "WHERE end_event=? AND status='pending' ORDER BY test_id", (event,)):
        receipt_posts.redraw(tx, it, key)
    for previous, in tx.execute("SELECT controls_event FROM mosh_ship_movements WHERE outcome_event=? "
                                "AND status='void' AND controls_event IS NOT NULL", (event,)):
        refresh(tx, it, previous, text=ships.receipts(tx, (previous,), "channel")[0])
    row = tx.execute("SELECT character_id FROM events WHERE event_id=? AND kind IN "
                     "('ship_damage','ship_adjust','ship_repair','ship_import','enemy')", (event,)).fetchone()
    if row and (fight := engagements.current(tx, row[0])):
        move = engagements.movement(tx, fight)
        if move and move["status"] == "revealed" and engagements.blocked_motion(tx, fight, move):
            event = move["controls_event"]
            refresh(tx, it, event, text=ships.receipts(tx, (event,), "channel")[0])


def event_view(tx, event, it):
    move = tx.execute("SELECT * FROM mosh_ship_movements WHERE controls_event=? AND status='revealed'",
                      (event,)).fetchone()
    if move:
        if move["reveal_event"] != event:
            refresh(tx, it, move["reveal_event"], text=ships.receipts(tx, (move["reveal_event"],), "channel")[0])
        view = motion_view(move)
    else:
        view = outstanding(tx, event)
        if not view and tx.execute("SELECT 1 FROM mosh_engagements WHERE ? IN (open_event,range_event)",
                                   (event,)).fetchone():
            # Keep the public receipt for the waiting list even when there are no buttons.
            view = announcer.View(timeout=900)
    if view:
        return receipt_posts.remember(view, it.client.db_path, event, kind="ship_combat")


def outstanding(tx, event, after=0):
    keys = [key for key, in tx.execute(
        "SELECT test_id FROM mosh_ship_hits JOIN mosh_engagements USING(open_event) "
        "WHERE end_event=? AND status='pending' AND test_id>? ORDER BY test_id LIMIT 26", (event, after))]
    if not keys:
        return
    view = announcer.View(timeout=900)
    for key in keys[:24] if len(keys) > 25 else keys:
        view.add_item(button(render("battle_pending", roll=shown_ids.shown(tx, key)), "end", key))
    if len(keys) > 25:
        view.add_item(button(render("battle_pending_long"), "more", keys[23]))
    return view


def waiting(tx, cid):
    """Only called after the campaign Warden check. Never project a sealed bid."""
    if not enemies.settings() or not results.active(tx, cid):
        return
    rows = tx.execute("SELECT g.*,NULL AS test_id,NULL AS character_id,NULL AS kind,NULL AS amount "
                      "FROM mosh_engagements g WHERE campaign_id=? AND end_event IS NULL "
                      "UNION ALL SELECT g.*,h.test_id,h.character_id,h.kind,h.amount "
                      "FROM mosh_engagements g JOIN mosh_ship_hits h USING(open_event) "
                      "WHERE campaign_id=? AND status='pending' ORDER BY test_id,open_event",
                      (cid, cid))
    corrections = {}
    for row in rows:
        actions = []
        n = row["ship_id"]
        label = engagements.summary(tx, row)
        if test := row["test_id"]:
            name = render("battle_pending", roll=shown_ids.shown(tx, test))
            target = row["character_id"]
            card = render("battle_own_enemy" if target == row["enemy_id"] else "battle_own_ship", ship=target)
            menu = render("battle_hit_menu", hit=name, card=card, amount=row["amount"], summary=label)
            if row["kind"] == "own":
                own = render("battle_own_target", card=card, amount=row["amount"])
                menu = f"{name} · {own}"
                label += " · " + own
                scope = row["open_event"], row["character_id"]
                if scope not in corrections:
                    corrections[scope] = None
                    group = ship_hits.own_hits(tx, row)
                    if group:
                        first = group[0]["test_id"]
                        multiple = len(group) > 1
                        title = render("battle_void_own" if multiple else "battle_void_single",
                                       count=len(group), card=card, roll=shown_ids.shown(tx, first))
                        action = "voidown" if multiple else "void"
                        suffix = "end" if row["end_event"] else ""
                        corrections[scope] = (title, f"ship:fight:{action}{suffix}:{first}")
                if corrections[scope]:
                    actions.append(corrections[scope])
            action = "end" if row["end_event"] else "hit"
            actions.append((name, f"ship:fight:{action}:{test}"))
            yield waiting_feed.on_roll(tx, results.recorded_test(tx, test), label + " · " + name,
                                       key=f"hit:{test}", actions=tuple(actions), menu_text=menu)
        else:
            move = engagements.movement(tx, row)
            label += " · " + engagements.next_step(tx, row, move, "wait")
            if move and move["status"] == "revealed" and not engagements.blocked_motion(tx, row, move):
                actions.append((render("battle_resume", ship=n), f"ship:fight:resume:{move['seal_event']}"))
            opening = row["open_event"]
            event = (move["controls_event"] or move["seal_event"]) if move else row["range_event"] or opening
            # A sealed order is private. Only the opening announcement can stand in for it.
            public = event != opening and (not move or move["status"] == "revealed")
            yield waiting_feed.on_event(tx, event, label, "ship_combat" if public else None,
                                        fallback=(opening, "ship_combat", render("battle_open_link")),
                                        key=f"engagement:{opening}", actions=tuple(actions))


async def press(it, custom):
    choice = re.fullmatch(r"ship:fight:(pair|page|work)(end)?:([1-9][0-9]{0,18}):([0-9]{1,19})", custom)
    if choice and max(int(choice[3]), int(choice[4])) < 2**63:
        key, selection = int(choice[3]), int(choice[4])
        if choice[1] == "work":
            # A range button from the old combat-only list opens the combined list.
            from apps.mosh_bot.campaigns import waiting_host
            embed, view = waiting_host(it, key, None, 0)
            return await replies.private(it, "", view, embed=embed)
        return await impact(it, key, "end" if choice[2] else "hit",
                            **({"partner": selection} if choice[1] == "pair" else {"page": selection}))
    match = re.fullmatch(r"ship:fight:(bids|costs|crew|enemy|hit|void(?:own)?(?:end)?|end|more|resume):([1-9][0-9]{0,18})", custom)
    if not match or int(match[2]) >= 2**63:
        return await replies.private(it, render("battle_changed"))
    action, key = match[1], int(match[2])
    if action in ("hit", "end", "more") or action.startswith("void"):
        return await impact(it, key, action)
    with get_conn(it.client.db_path) as tx:
        row = tx.execute("SELECT m.*,g.ship_id,g.enemy_id,g.campaign_id FROM mosh_ship_movements m "
                         "JOIN mosh_engagements g USING(open_event) WHERE seal_event=?", (key,)).fetchone()
        if row and not results.active(tx, row["campaign_id"]):
            return await replies.private(it, render("camp_closed"))
        if not row or row["status"] != "revealed":
            return await replies.private(it, render("battle_changed"))
        if action != "crew" and not enemies.authority(tx, row["campaign_id"], it.user.id):
            return await replies.private(it, render("refuse_gm"))
        if action == "resume":
            fight = engagements.current(tx, row["ship_id"])
            if ships.membership(tx, it.channel_id, it.user.id) != row["campaign_id"]:
                return await replies.private(it, render("ship_place"))
            if why := engagements.blocked_motion(tx, fight, row):
                return await replies.private(it, why)
            notice = ships.receipts(tx, (row["controls_event"],), "private")[0]
            return await replies.private(it, notice, view=motion_view(row))
    if action in ("bids", "costs"):
        return await ui.change(it, row["ship_id"], "move", winner=True, basis=action, seal_event=key)
    return await ui.change(it, row["enemy_id" if action == "enemy" else "ship_id"], "check", subject="thrusters",
                           helper=None, skill=None, advantage=False, disadvantage=False, seal_event=key)


def draw(terms):
    lines = [terms["title"], render("battle_choose" if terms["impacts"] else "battle_confirm_hit")]
    choices = []
    for key, info in terms["impacts"].items():
        lines.append(info["note"])
        choices.append(dt.Choice(key, info["label"][:80]))
    if terms["data"]["partner"]:
        choices.append(dt.Choice("separate", render("battle_alone")))
    choices.extend((dt.Choice("void", render("battle_discard"), style="danger"),
                    dt.Choice("cancel", render("action_cancel"), withdraws=True)))
    return dt.Drawn("\n".join(lines), tuple(choices))


def choose_pair(tx, hit, candidates, end, page):
    view = announcer.View(timeout=900)
    suffix = "end" if end else ""
    key = hit["test_id"]
    def join(label, partner):
        return button(label, "pair" + suffix, f"{key}:{partner}")

    view.add_item(join(render("battle_alone"), 0))
    for partner in list(candidates)[page:page+22]:
        view.add_item(join(render("battle_join", roll=shown_ids.shown(tx, partner)), partner))
    if len(candidates) > page+22:
        view.add_item(button(render("battle_pending_long"), "page" + suffix, f"{key}:{page+22}"))
    view.add_item(button(render("battle_discard"), "voidend" if end else "void", key))
    return view


def quote(tx, it, test, action, partner=None, page=0):
    hit = ship_hits.lookup(tx, test)
    if not hit:
        return "battle_invalid"
    cid = hit["campaign_id"]
    if not enemies.authority(tx, cid, it.user.id):
        return "refuse_gm"
    if action == "more":
        if not results.active(tx, cid):
            return "camp_closed"
        if hit["end_event"] and ships.membership(tx, it.channel_id, it.user.id) == cid:
            return outstanding(tx, hit["end_event"], test) or "battle_invalid"
        return "battle_invalid"
    end = action.endswith("end")
    if why := ship_hits.refused(tx, hit, end):
        return why
    if not enemies.settings():
        return "battle_off"
    if ships.membership(tx, it.channel_id, it.user.id) != cid:
        return "ship_place"
    n = hit["character_id"]
    enemy = hit["enemy_id"] == n
    service = enemies if enemy else ships
    row = service.card(tx, n)
    void = action.startswith("void")
    candidates = {} if void or service.state(row) else ship_hits.partners(tx, hit)
    if partner is None and len(candidates) > 1:
        return choose_pair(tx, hit, candidates, end, page)
    if partner is None and candidates:
        partner = next(iter(candidates))
    if partner and partner not in candidates:
        return "battle_stale"
    group = [hit, candidates[partner]] if partner else [hit]
    data = dict(hit_test=test, end=end, partner=partner or None)
    if action.startswith("voidown"):
        data["void_own"] = True
    names = ship_hits.numbers(tx, group)
    kind = "enemy" if enemy else "ship"
    choices = {} if service.state(row) else ship_hits.options(tx, group, row)
    if void or not end and len(choices) == 1:
        policy = "void" if void else next(iter(choices))
        return cid, Change(kind, n, (), "", dict(data, move="damage", reading=policy, quoted=row["revision"]))
    terms = dict(move="damage", kind=kind, data=data, revision=row["revision"],
                 title=service.title(row) + " · " + names, impacts=choices)
    key = questions.ask(tx, "ship_reading", json.dumps(terms), audience.ACTOR, user=str(it.user.id),
                        campaign=cid, channel=str(it.channel_id), character=n)
    return key


async def impact(it, test, action, **selection):
    path = it.client.db_path
    with get_conn(path) as conn, one_tx(conn) as tx:
        key = quote(tx, it, test, action, **selection)
        if isinstance(key, discord.ui.View):
            prompt = render("battle_post") if action == "more" else render("battle_pairing", roll=shown_ids.shown(tx, test))
    if isinstance(key, str):
        return await replies.private(it, render(key))
    if isinstance(key, tuple):
        cid, change = key
        return await sheets.change(it, change, command=change.kind != "enemy", campaign=cid)
    if isinstance(key, discord.ui.View):
        return await replies.private(it, prompt, view=key)
    return await decisions.send(it, path, [key], "en")
