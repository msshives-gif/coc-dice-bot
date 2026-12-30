"""Ship tests and their public or Warden-only readings."""
from dataclasses import replace

from engine.table import pings, results
from engine.table.outcomes import refuse
from engine.table.records import Choice, Display, Footer, Outcome, Section
from engine.text import limits
from engine.text.i18n import render
from engine.text.post_text import escape_mentions, escape_typed as escape
from moshbot import campaigns, cards, crew, enemies, engagements, rules, ship_hits, upkeep
from moshbot.content import content
from moshbot.ships import STATS, aboard, authority, card, hire_list, names, passenger_list, state


def roll(call, subject, options):
    from moshbot import bankruptcy, economy, repairs, resupply, sheet
    enemy = subject.kind == "enemy"
    key = subject.key
    row = enemies.card(call.tx, call.character) if enemy else upkeep.effective(call.tx, card(call.tx, call.character))
    if not enemy and key == "bankruptcy":
        return bankruptcy.roll(call, row, options)
    if enemy and key == "morale":
        return morale(call, row, options)
    if key not in STATS:
        return refuse("ship_only", ship=call.character)
    players, hires = ({}, {}) if enemy else aboard(call.tx, row)
    helper, selected = options["helper"], options["skill"]
    target, decision, reminders = row[key], [], []
    if not enemy and key == "battle" and row["source"] == "custom":
        decision.append(render("ship_typed"))
    personal = options.get("helper_effects")
    if selected or helper or personal is not None:
        invalid = refuse("ship_skill", ship=call.character, subject=key)
        if not selected:
            return invalid
        if authority(call.tx, row, call.actor) != "warden":
            helper = campaigns.seat_for(call.tx, call.campaign, call.actor).character_id
        if helper not in players:
            return invalid
        choice = sheet.roll_skill(call.tx, helper, selected, invalid=invalid)
        if isinstance(choice, Outcome):
            return choice
        skill, muted, effects = choice
        bonus = 0 if muted else skill["bonus"]
        target += bonus
        decision.append(render("ship_helper", sheet=helper, name=escape(players[helper]), skill=escape(skill["name"]),
                               bonus=bonus))
        if muted:
            decision.append(render("ship_suspended"))
        decision.append(render("ship_undecided" if personal is None else "ship_personal" if personal else "ship_whole"))
        reminders.extend(escape(note) for code, note in effects if code != "private")
    purpose = options.get("purpose")
    fight, move = engagements.contest(call.tx, call.character, key)
    if options.get("supply_choice") and (not fight or fight["open_event"] != options["open_event"]
                                         or not resupply.question(call.tx, fight)):
        return refuse("eco_stale")
    side = "enemy" if enemy else "crew"
    automatic = superior = False
    plus, minus = options["advantage"], options["disadvantage"]
    bid = False
    if fight:
        if key == "battle":
            target_ship = card(call.tx, fight["ship_id"]) if enemy else enemies.card(call.tx, fight["enemy_id"])
            automatic = engagements.unarmed(call.tx, target_ship)
            if enemy and resupply.question(call.tx, fight):
                choice = options.get("supply_choice")
                if choice not in ("automatic", "ordinary") or target_ship["revision"] != options["target_revision"]:
                    return refuse("eco_stale")
                automatic = choice == "automatic"
                line = render("eco_" + choice)
                if not call.confirmed:
                    return enemies.preview(call, row, line, fight=fight["open_event"], target=target_ship["revision"])
                if not automatic:
                    decision.append(line)
            superior = row["class"] - target_ship["class"] == enemies.settings()["class_step"]
        else:
            bid = move["advantage"] == side
            decision.append(render("battle_test", pair=engagements.summary(call.tx, fight), side=render("battle_" + side),
                                   bid=engagements.sign(move["advantage"])))
    if (fight or enemy) and (plus or minus):
        decision.append(render("battle_input", signs=ship_hits.marks(plus, minus)))
    if not enemy:
        minus = upkeep.signs(row, key, purpose, decision, plus, minus, label=not fight)
    if key == "battle" and not enemy and resupply.state(call.tx, call.character) == "short":
        if not fight and (plus or minus) and not upkeep.effects(row, "all_rolls_sign"):
            decision.append(render("battle_input", signs=ship_hits.marks(plus, minus)))
        decision.append(render("eco_short"))
        minus = True
    plus = plus or superior or bid
    decision.append(render("roll_cancelled") if plus and minus else "[+]" if plus else "[−]" if minus
                    else render("ship_plain"))
    test = call.journal.reserve(subject.kind, subject.label, visibility="concealed" if options.get("secret") else "public")
    edge = int(plus) - int(minus)
    faces = [] if automatic else [x % 100 for x in call.dice(1+abs(edge), 100)]
    reading = dict(passed=True, critical=False, automatic_hit=True) if automatic else rules.check(faces, target, edge)
    reading.update(kind=subject.kind, name=row["name"], target=target, edge=edge, faces=faces, reminders=reminders,
                   decision=decision, helper_effects=personal,
                   passengers=[[n, name] for n, name in players.items()], hires=names(hires, str),
                   others=0 if enemy else row["others"])
    if key == "battle" and not enemy and resupply.state(call.tx, call.character) == "short":
        reading["short"] = True
    if options.get("supply_choice"):
        reading["supply_choice"] = options["supply_choice"]
        reading["open_event"] = fight["open_event"]
    waiting = ()
    if fight:
        if key == "thrusters":
            engagements.settle(call, test, fight, move, side, reading)
        else:
            if not enemy and economy.installed():
                reading["open_event"] = fight["open_event"]
            waiting = ship_hits.attack(call, test, fight, row, target_ship, reading, superior, options)
    # Earlier records stored formatted labels. Mark raw text only where the distinction matters.
    if any(escape(name) != name for name in (*players.values(), *hires.values())):
        reading["raw_passengers"] = True
    if not enemy and not reading["passed"]:
        stress = content().ships["rules"]["crew_stress"]
        if row["others"]:
            reading["unlisted"] = render("ship_extra_panic" if reading["critical"] else "ship_extra_stress",
                                         n=row["others"], stress=stress)
        amount = stress if call.rules.values["automatic_stress"] else 0
        if players and (amount or reading["critical"]):
            crew.ship_offer(call, test, reading, players, amount)
            # Keep the full order for redraws. The initial tag list is bounded below.
            reading["summon"] = list(dict.fromkeys(campaigns.player(call.tx, call.campaign, n) for n in players))
        if players and not amount:
            decision.append(render("ship_manual_stress"))
    if purpose:
        repairs.inspect(call, row, reading, purpose)
    if call.journal.throws:
        call.journal.reading(test, reading, (), (), source="thrown")
    else:
        # Automatic success with fixed output has no dice.
        call.journal.reading(test, reading, (), (), source="chosen", choice=Choice("output", 0 if reading.get("defensive") else int(row["output"])))
    return Outcome("done", notify=pings.recipients(call.actor, waiting=(*waiting, *reading.get("summon", ()))))


def morale(call, row, options):
    sides = enemies.settings()["morale"]
    edge = int(options["advantage"]) - int(options["disadvantage"])
    test = call.journal.reserve("enemy", render("battle_morale"), visibility="concealed")
    raw = call.dice(1 + abs(edge), sides)
    faces = [v % sides for v in raw]
    face = (max if edge < 0 else min)(faces)
    reading = dict(kind="enemy", morale=True, name=row["name"], target=row["mdmg"], edge=edge,
                   faces=faces, kept=face, passed=face < row["mdmg"], critical=False, sides=sides)
    reading["signs"] = ship_hits.marks(options["advantage"], options["disadvantage"])
    call.journal.reading(test, reading, (), (), source="thrown")
    return Outcome("done")


def display(tx, test, result, size, viewer, place):
    saved = test.history[0].record
    enemy = saved["kind"] == "enemy"
    private = not enemy or enemies.authority(tx, test.campaign, viewer.user, place)
    if saved.get("morale"):
        if not private:
            return Display(render("battle_private"), 0, (), (), "")
        edge, sides = saved["edge"], saved["sides"]
        sign = saved.get("signs", ship_hits.marks(edge > 0, edge < 0)) or render("ship_plain")
        rows = [render("battle_morale_sign", sign=sign)]
        for top in (False, True) if 0 in saved["faces"] else (False,):
            faces = [sides if top and not v else v for v in saved["faces"]]
            kept = (max if edge < 0 else min)(faces)
            line = render("battle_morale_result", sides=sides, faces=rules.dice_text(faces),
                          kept=kept, total=saved["target"])
            label = render("battle_high" if top else "battle_low_face")
            rows.append(label + " · " + line + " " + render(
                "battle_hail" if kept < saved["target"] else "battle_no_hail"))
        if size == "line":
            return Display(test.label, 0, tuple(rows[1:]), (), "")
        return Display(test.label, 0x753E61, (escape(saved["name"]), *rows), (), Footer(number=test.shown))
    if saved.get("automatic_hit"):
        details = [render("eco_automatic") if saved.get("supply_choice") else render("battle_auto")]
        if private and size != "line":
            details.append(render("horror_target", name=escape(saved["name"]), target=saved["target"]))
        post = Display(test.label, 0x753E61, tuple(details), (), Footer(number=test.shown))
    else:
        post = cards.display(test, result.word, private, size=size)
    if size == "line":
        return post
    combat = ship_hits.lines(tx, test, saved)
    if (saved.get("short") or saved.get("supply_choice")) and results.active(tx, test.campaign):
        from moshbot import resupply
        if enemy:
            origin = tx.execute("SELECT ship_id FROM mosh_engagements WHERE open_event=?",
                                (saved["open_event"],)).fetchone() if "open_event" in saved else None
            vessel = card(tx, origin[0]) if origin else None
        else:
            vessel = card(tx, test.character)
        if vessel and not state(vessel) and resupply.state(tx, vessel["character_id"]) != "ready":
            combat.append(resupply.route(tx, vessel))
        if saved.get("mutual") and vessel and not state(vessel):
            combat.append(render("eco_own_damage", ship=vessel["character_id"]))
    if enemy:
        heading = "battle_status" if combat else "ship_signs"
        return replace(post, sections=upkeep.sections(saved["decision"] + combat, heading))
    inspection = saved.get("inspection", [])
    row = card(tx, test.character)
    active = row and results.active(tx, test.campaign) and content().ships and not state(row)
    if saved.get("bankruptcy") and row:
        from moshbot import bankruptcy
        inspection = bankruptcy.hints(tx, test, row)
    modifiers = [escape_mentions(line) for line in saved.get("decision", ())]
    reminders = saved["reminders"]
    if active:
        reminders = [*reminders, *saved.get("hints", ())]
    else:
        inspection = [upkeep.archived(s) for s in inspection]
    if sum(len(s)+1 for s in inspection) > 3600:
        inspection = [inspection[0], render("ship_inspect_long")]
    if sum(len(s)+1 for s in modifiers + reminders) <= limits.FIELD_VALUE:
        modifiers.extend(reminders)
    elif results.active(tx, test.campaign) and content().ships:
        modifiers.append(render("ship_reminders", ship=test.character))
    else:
        modifiers.append(render("ship_off" if results.active(tx, test.campaign) else "ship_end"))
    lines = []
    if saved.get("crew"):
        lines.extend(crew.status_lines(tx, test, saved["crew"][0]))
    elif saved["passengers"]:
        lines.append(passenger_list(saved))
    if saved["hires"]:
        lines.append(render("ship_exempt", cards=hire_list(saved)))
    if saved["others"]:
        lines.append(saved.get("unlisted") or render("ship_other_people", n=saved["others"]))
    if not lines:
        lines.append(render("ship_empty"))
    # One embed field is only 1024 characters. Keep complete lines in successive fields.
    chunks = [line[i:i+950] for line in lines for i in range(0, len(line), 950)]
    if sum(len(s)+1 for s in inspection + modifiers) > 3900:
        modifiers = [render("ship_reminders", ship=test.character) if results.active(tx, test.campaign)
                     else render("ship_end")]
    if sum(len(line)+1 for line in chunks + modifiers + inspection + combat) > 4700:
        row = card(tx, test.character)
        if row and results.active(tx, test.campaign) and content().ships:
            chunks = [render("ship_long", ship=test.character)]
        else:
            chunks = [render("ship_off" if results.active(tx, test.campaign) else "ship_end")]
    pages = limits.pages(chunks, len(chunks), measure=lambda line: len(line)+1, limit=limits.FIELD_VALUE)
    title = "eco_bankruptcy" if saved.get("bankruptcy") else "ship_repairs"
    sections = upkeep.sections(combat, "battle_status") + upkeep.sections(inspection, title)
    sections += upkeep.sections(modifiers, "ship_signs")
    users = saved.get("summon")
    if users:
        open_owners = {owner for _, owner in crew.open_shares(tx, test.campaign, test.id, saved["crew"][0]["slot"])}
        users = [user for user in users if user in open_owners]
    return replace(post, sections=sections + tuple(Section(render("ship_crew"), page) for page in pages),
                   content=summon(users))


SUMMONS = 50  # Keep the card short. Live delivery adds the remaining names and splits long posts.


def summon(users):
    if not users:
        return None
    shown = " ".join(f"<@{user}>" for user in users[:SUMMONS])
    return render("ship_summon", users=shown)

