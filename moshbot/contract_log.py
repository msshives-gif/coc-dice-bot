"""Contractor receipts and history. Action prompts belong to current screens."""
import json

from engine.table import shown_ids
from engine.table import audience
from engine.text.i18n import render, utc_epoch

from moshbot import wages


def notice(event, body=None):
    lines = json.loads(event["lines"])
    key = "contract_signed" if event["authority"] in audience.gm_roles() else "contract_notice"
    return render(key, card=event["character_id"], actor=event["actor"],
                  when=event["created_at"], body=body or lines[0]["new"])


def legacy_use(tx, event):
    # In 107 a concealed use also produced an event. Its reading owns visibility now.
    return event["kind"] == "contract_save" and tx.execute(
        "SELECT 1 FROM tests WHERE request=? AND visibility='concealed'", (event["request"],)).fetchone()


def players(tx, cid, *, exclude=""):
    return tx.execute("SELECT 1 FROM campaign_people WHERE campaign_id=? AND status='active' "
                      "AND role='player' AND user_id!=? LIMIT 1", (cid, exclude)).fetchone() is not None


def receipts(tx, events, place):
    for key in events:
        event = tx.execute("SELECT * FROM events WHERE event_id=? AND kind GLOB 'contract_*'", (key,)).fetchone()
        if event:
            kind = event["kind"]
            if kind in ("contract_motivation", "contract_override") or legacy_use(tx, event):
                return ()
            if place == "channel" and kind in ("contract_weapon", "contract_gear"):
                return ()
            lines = [notice(event)]
            n = event["character_id"]
            if kind == "contract_hire":
                lines.append(render("contract_equip", card=n))
                if tx.execute("SELECT 1 FROM mosh_contract_terms WHERE character_id=? AND supplied", (n,)).fetchone():
                    lines.append(render("contract_coverage", card=n))
            elif kind == "contract_control" and tx.execute(
                    "SELECT 1 FROM mosh_contractors k JOIN campaign_people p ON p.campaign_id=k.campaign_id "
                    "AND p.user_id=k.controller WHERE k.character_id=? AND p.role IN ('warden','assistant')", (n,)).fetchone():
                lines.append(render("contract_assign" if players(tx, event["campaign_id"]) else "contract_no_players", card=n))
            elif kind == "contract_pay":
                wage = tx.execute("SELECT * FROM mosh_wages WHERE event_id=?", (key,)).fetchone()
                if wage["stage"] == "quote":
                    lines.append(render("contract_quote", card=n))
                elif wage["stage"] == "unpaid" or wage["amount"] < wage["due"]:
                    payer = tx.execute("SELECT k.campaign_id,k.hirer,c.owner FROM mosh_contractors k "
                                       "JOIN characters c USING(character_id) WHERE character_id=?", (n,)).fetchone()
                    if payer and wages.can_charge(tx, payer):
                        lines.append(render("contract_creditor"))
            return tuple(lines)


def seconds(at):
    # Campaign lifecycle events use ISO timestamps. Sheet events use Unix seconds.
    return int(utc_epoch(at) or 0) if isinstance(at, str) and not at.isdigit() else int(at)


def history(tx, n):
    # The reveal address is committed atomically with publication, including on recovery.
    # The test is the durable source for concealed uses. Never project an unreleased one.
    entries = []
    reveals = tx.execute(
            "SELECT t.test_id,t.roller,t.created_at FROM mosh_loyalty l JOIN tests t USING(test_id) "
            "JOIN posts p ON p.about_kind='reveal' AND p.about_id=t.test_id AND p.side=0 AND p.part=0 "
            "AND p.private=0 WHERE l.character_id=? AND l.used=1 ORDER BY t.test_id DESC", (n,)).fetchall()
    shown = shown_ids.shown_many(tx, (row[0] for row in reveals))
    for test, actor, when in reveals:
        body = render("contract_revealed", roll=shown[test])
        entries.append((seconds(when), render("contract_signed", card=n, actor=actor, when=seconds(when), body=body)))
    for event in tx.execute("SELECT * FROM events WHERE character_id=? AND kind GLOB 'contract_*' "
                            "AND kind NOT IN ('contract_motivation','contract_override') ORDER BY event_id DESC", (n,)):
        if legacy_use(tx, event):
            continue
        body = json.loads(event["lines"])[0]["new"]
        # Older receipts stored next steps alongside the facts. Don't offer them as current actions.
        if event["kind"] == "contract_hire":
            head, separator, tail = body.rpartition("\nHired.")
            if separator:
                body = head + separator + tail.partition(" Set kit and beneficiary with /contractor gear.")[0]
        elif event["kind"] in ("contract_kit", "contract_weapon"):
            body = "\n".join(line for line in body.splitlines() if line != render("contract_manual"))
        elif event["kind"] == "contract_pay":
            body = body.removesuffix(" For a qualifying dangerous creditor use /credits debtors.")
            quote = tx.execute("SELECT q.*,e.kind AS closing,e.created_at AS ended FROM mosh_wages q "
                               "LEFT JOIN events e ON e.event_id=q.closed_by WHERE q.event_id=? AND q.stage='quote'",
                               (event["event_id"],)).fetchone()
            if quote:
                prefix = body.rpartition("\n")[0]
                record = (render("contract_closed_terms", terms=wages.terms(quote)) if quote["closed_by"]
                          else wages.summary(quote))
                body = "\n".join(filter(None, (prefix, record)))
                if quote["closing"] == "campaign_ended":
                    entries.append((seconds(quote["ended"]), render("contract_end_quote", amount=quote["due"])))
        entries.append((seconds(event["created_at"]), notice(event, body)))
    for _, text in sorted(entries, key=lambda pair: pair[0], reverse=True):
        yield text
