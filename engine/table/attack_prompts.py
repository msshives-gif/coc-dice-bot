"""The two parties named by a stored attack choice."""
import json

from engine.storage import questions


def open_prompt(tx, kind, terms, actor, character, campaign, channel):
    if kind not in ("action", "option"):
        raise ValueError("Unknown attack prompt")
    if type(terms.get("until")) is not int:
        raise ValueError("An attack prompt needs a deadline")
    terms["characters"] = [character, terms.get("data", {}).get("target")]
    key = questions.ask(tx, "attack.action" if kind == "action" else "attack.option",
                        json.dumps(terms, ensure_ascii=False), "opener", user=str(actor),
                        character=character, campaign=campaign, channel=channel)
    if kind == "action":
        questions.handoff(tx, key)
    return key


def disposition(snapshot, attacker, character):
    if character in (attacker, snapshot.get("data", {}).get("target")) or character in snapshot.get("characters", ()):
        return "block"
