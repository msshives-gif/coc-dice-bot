"""Rebuild questions about treatment, roll actions, opposed checks and damage."""
from __future__ import annotations

import discord

from apps.discord_bot.play.sanity.bout_gate import BoutQuestionView
from apps.discord_bot.play.rolls.luck_views import LuckConfirmView
from apps.discord_bot.play.wounds.fatal_first_aid import FatalChoiceView, FatalPickView
from apps.discord_bot.play.wounds.heal_views import HealPickView, HealAgainView
from cocbot.rolls.service import RollService
from cocbot.rolls.opposed import answered, tie_luck
from cocbot.campaigns.hits import dead
from cocbot.campaigns.service import CampaignService
from cocbot.db import repo_investigators as repo
from cocbot.pulp.roll_actions import offer_heal
from cocbot.pulp.states import Held
from cocbot.pulp.roll_talents import Choice
from cocbot.pulp.psychic import AlreadyPaid, needs_amount, pending_gate


def rebuild_roll(conn, db_path, q, lang, kind, data, cid, iid):
    if kind in ("therapy", "therapy.month", "fatal.pick", "fatal.rule", "heal", "heal.again") or (
            kind == "bout" and data and "therapy" in data):
        from apps.discord_bot.play.rolls.roll_views import RollActionsView
        roll = RollService(conn)._get(q["roll_id"])
        if not roll:
            return None
        parent = RollActionsView(db_path, roll, roll.investigator_name or "?", lang, luck=False)
        if kind.startswith("fatal"):
            people = {int(i): (n, Held(**mark)) for i, (n, mark) in data["people"].items()}
            pick = FatalPickView(parent, roll, people, lang, data["user"], None, data["kind"],
                                        data["direct"], data["reopened"])
            return pick if kind == "fatal.pick" else FatalChoiceView(pick, iid)
        if kind.startswith("heal"):
            if not offer_heal(conn, roll):
                return None
            people = [repo.get(conn, int(i)) for i in data]
            if not all(people):
                return None
            pick = HealPickView(parent, roll, people, lang)
            pick.people = {int(i): hp for i, hp in data.items()}
            return pick if kind == "heal" else HealAgainView(pick, iid)
        from apps.discord_bot.play.sanity.psychoanalysis_views import PatientPickView, TreatAgainView, offer_treat
        details = data.get("therapy", data)
        if details["what"] == "treat" and not offer_treat(conn, roll):
            return None
        options = [discord.SelectOption(label=n, value=v) for n, v in details["options"]]
        pick = PatientPickView(parent, roll, options, lang, details["what"], owner=details["owner"])
        if kind == "bout":
            async def settle(it, prompt, ended):
                await pick._do(it, iid, anyway=data["anyway"], question=prompt, over=ended)
            inv = repo.get(conn, iid)
            return BoutQuestionView(pick, cid, q["bout_id"], inv.name, answer=settle) if inv else None
        return pick if kind == "therapy" else TreatAgainView(pick, iid, data["event"])
    if kind in ("personal.heal", "roll.effect", "injury", "therapy.recorded", "psychic.pay", "tick", "apply.injury", "roll.bout", "psychic.amount", "luck", "psychic", "tie", "defence", "swap", "npc", "bonus", "run.end", "run.verdict"):
        from apps.discord_bot.play.rolls import roll_views as rolls
        svc = RollService(conn)
        roll = svc._get(q["roll_id"])
        if not roll:
            return None
        name = roll.investigator_name or "?"
        if kind == "luck":
            status = svc.luck_status(q["user_id"], roll.id)
            if status.eligible and roll.state_version == data["version"]:
                if roll.opposed_of and roll.private:
                    return LuckConfirmView(db_path, status, data["display"], lang, after=None)
                if roll.opposed_of:
                    from apps.discord_bot.play.combat.combat_luck_views import recovered_after
                    return LuckConfirmView(db_path, status, data["display"], lang,
                                                 after=recovered_after(svc, db_path, roll, lang))
                from apps.discord_bot.play.combat.combat_luck_views import recover_set_luck, set_after
                picker = recover_set_luck(conn, db_path, q["user_id"], q["channel_id"], lang, roll.id)
                if picker:
                    return LuckConfirmView(db_path, status, data["display"], lang, after=set_after(picker))
                from apps.discord_bot.play.rolls.luck_offers import restore
                return restore(conn, db_path, q, lang, roll)
            return None
        if kind in ("tie", "defence", "swap"):
            from apps.discord_bot.play.rolls import opposed_views as opposed
            out = answered(svc, roll.id)
            if not out:
                return None
            parent = opposed.OpposedView(db_path, roll, name, lang)
            if kind == "tie":
                offer = tie_luck(svc, out)
                return opposed.TieLuckView(parent, roll.id, offer, lang) if offer else None
            if kind == "swap":
                view = opposed.ComparisonView()
                opposed.add_swap_button(view, parent, out)
                return view
            return opposed.DefenceView(parent, out)
        parent = rolls.RollActionsView(db_path, roll, name, lang, luck=False)
        if kind == "personal.heal":
            return rolls.RollActionsView(db_path, roll, name, lang, luck=False, heal=True)
        if kind == "roll.effect":
            return rolls.RollActionsView(db_path, roll, name, lang, luck=False, applies=[Choice(**data["choice"])])
        if kind == "injury":
            from apps.discord_bot.play.wounds.hit_resistance import injury_choice
            svc = CampaignService(conn)
            p = svc._participant(cid, iid)
            if p and p.status == "active":
                return injury_choice(parent, roll, data["actor"], data["request"], data["damage"], svc._view(p), conn, None)
            return None
        if kind == "therapy.recorded":
            return rolls.roll_view(db_path, roll, name, lang)
        if kind in ("psychic.pay", "psychic.amount"):
            if dead(conn, roll.campaign_id, roll.investigator_id):
                return None
            try:
                needs_amount(conn, q["user_id"], roll.id)  # The original deadline still applies.
            except AlreadyPaid:
                return None
        if kind == "psychic.pay":
            return rolls.RollActionsView(db_path, roll, name, lang, luck=False, psychic=data["charge"])
        if kind == "psychic.amount":
            from apps.discord_bot.play.rolls.psychic_costs import PsychicAmountModal
            return PsychicAmountModal(parent, lang)
        if kind in ("tick", "apply.injury", "roll.bout"):
            if kind == "tick":
                from cocbot.rolls.improvement import offer
                if not roll.opposed_of or roll.state_version != data["version"] or not offer(conn, roll):
                    return None
                from apps.discord_bot.play.rolls.improvement_views import recovered_opposed_tick
                return recovered_opposed_tick(parent, roll)
            return rolls.RollActionsView(db_path, roll, name, lang, luck=False,
                                        injury=data["damage"] if kind == "apply.injury" else None, bout=kind == "roll.bout")
        if kind == "psychic":
            from apps.discord_bot.play.rolls.psychic_costs import PsychicConView
            try:
                return PsychicConView(parent, pending_gate(conn, q["user_id"], roll.id), lang)
            except AlreadyPaid:
                return None
        if kind in ("npc", "bonus"):
            from apps.discord_bot.play.combat.damage_views import NpcDamageModal, BonusModal
            parent.opposed = data["opposed"]
            return NpcDamageModal(parent, lang) if kind == "npc" else BonusModal(parent, data["key"], lang)
        from apps.discord_bot.play.combat.talent_run_controls import controls
        draw = controls(conn, roll, db_path, lang)
        if draw:
            from engine.discord import announcer
            parent = announcer.View()
            parent.recovery = True
            parent.display_name = name
            draw(parent)
            for item in list(parent.children):
                if getattr(getattr(item, "question", None), "question_id", None) != q["question_id"]:
                    parent.remove_item(item)
            return parent if parent.children else None
        return None
    if kind.startswith("damage."):
        from apps.discord_bot.play.combat.apply_views import restore_damage
        return restore_damage(conn, db_path, q, lang)
    return None
