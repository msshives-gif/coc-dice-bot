"""One request per reading. Only a confirmed disclosure crosses into the patron journal."""
from dataclasses import dataclass, replace
import json

from engine.table import shown_ids
from engine.errors import InvalidState
from engine.storage import campaigns, history
from engine.storage.channel_links import linked_channel
from engine.storage.one_tx import history_request, one_tx
from engine.table import audience, results
from engine.table.records import About
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown
from imbot import patrons, rules, standing
from imbot.content import content


def require(ok, key):
    if not ok:
        raise InvalidState(Msg("infl_" + key))


def rate():
    return (content().patrons or {}).get("test_sl_per_point")


def departing(tx, campaign, character=None):
    """Use only a public roll's displayed number, even for a GM's preview."""
    for number, attempt, name, visibility, shown in tx.execute("""
        SELECT i.test_id,i.attempt,c.name,t.visibility,coalesce(t.shown_id,t.test_id)
        FROM im_influence_requests i JOIN tests t USING(test_id)
        JOIN characters c ON c.character_id=i.character_id
        WHERE i.campaign_id=? AND i.status='waiting' AND (? IS NULL OR i.character_id=?)
        ORDER BY i.test_id
    """, (campaign, character, character)):
        if results.closed(tx, number):
            continue
        label = render("infl_depart_roll", number=shown) if visibility == "public" else render("infl_depart_hidden")
        yield number, attempt, escape_markdown(name), label


def warnings(tx, campaign, character=None):
    return [render("infl_depart_warning", name=name, request=label)
            for _, _, name, label in departing(tx, campaign, character)]


def cancel(tx, campaign, character, actor):
    for number, attempt, name, label in list(departing(tx, campaign, character)):
        tx.execute("UPDATE im_influence_requests SET status='released' "
                   "WHERE test_id=? AND attempt=? AND status='waiting'", (number, attempt))
        text = render("infl_depart_closed", name=name, request=label)
        history.append_change(tx, campaign, character, actor, "influence_cancel", "cancel", None, text, None)


def cancellations(tx, campaign, character=None):
    return [text for text, in tx.execute("""
        SELECT json_extract(lines,'$[0].new') FROM events WHERE kind='influence_cancel'
        AND campaign_id=? AND request=? AND (? IS NULL OR character_id=?) ORDER BY event_id
    """, (campaign, history_request(tx), character, character))]


def eligible(tx, test):
    # Core pp. 42, 192–194. The GM judges the interaction and recognition, not a skill list.
    if not test or not test.campaign or not test.character or test.visibility != "public":
        return False
    original = test.history[0].record
    if ("attack" in original or "answer" in original or original.get("inputs", {}).get("kind") != "ordinary"
            or results.closed(tx, test.id)):
        return False
    link = linked_channel(tx, test.channel)
    return link and link[0] == test.campaign and tx.execute("""
        SELECT 1 FROM campaign_cast c JOIN characters s USING(character_id)
        JOIN campaign_records r USING(campaign_id) JOIN im_patrons p USING(campaign_id)
        WHERE c.campaign_id=? AND c.character_id=? AND c.user_id=? AND c.status='active'
          AND s.owner=c.user_id AND s.variant='im' AND r.status='active' AND p.phase='finished'
          AND EXISTS (SELECT 1 FROM json_each(p.gm_data,'$.rows') WHERE type='array')
    """, (test.campaign, test.character, test.roller)).fetchone()


@dataclass(frozen=True)
class Request:
    number: int
    attempt: int
    version: int
    campaign: int
    character: int
    asker: str
    status: str
    reason: str | None

    def earlier(self, version):
        return self.version < version and self.status not in ("released", "withdrawn")

    def line(self):
        return render("infl_" + self.status) + (" " + escape_markdown(self.reason) if self.reason else "")


COLUMNS = "test_id,attempt,version,campaign_id,character_id,asker,status,reason"


def request(tx, row):
    ask = Request(*row)
    # A discarded attempt releases storage even while the roller is still seated.
    if ask.status in ("waiting", "released") and results.closed(tx, ask.number):
        return replace(ask, status="closed")
    return ask


def latest(tx, number):
    row = tx.execute(f"SELECT {COLUMNS} FROM im_influence_requests WHERE test_id=? ORDER BY attempt DESC LIMIT 1",
                     (number,)).fetchone()
    return request(tx, row) if row else None


def shared(tx, number, version):
    """Only a public answer for this exact reading can enter another public calculation."""
    row = tx.execute("SELECT answer FROM im_influence_requests WHERE test_id=? AND version=? "
                     "AND status='revealed'", (number, version)).fetchone()
    return json.loads(row[0]) if row else None


def owner_lines(tx, character):
    entries = []
    rows = tx.execute(f"SELECT {COLUMNS},(SELECT max(version) FROM test_versions WHERE test_id=i.test_id) "
                          "FROM im_influence_requests i WHERE character_id=? ORDER BY rowid", (character,)).fetchall()
    shown = shown_ids.shown_many(tx, (row[0] for row in rows))
    for row in rows:
        ask = request(tx, row[:-1])
        line = ask.line()
        if ask.earlier(row[-1]):
            if ask.status in ("private", "declined", "revealed"):
                line += " · " + render("infl_earlier_short")
            else:
                line = render("infl_closed" if results.closed(tx, ask.number) else "infl_earlier")
        title = render("infl_item", number=shown[ask.number], version=ask.version, attempt=ask.attempt)
        entries.append((title, render("infl_record", number=shown[ask.number], version=ask.version, line=line)))
    return entries


def queue(tx, campaign):
    rows = tx.execute(f"SELECT {COLUMNS} FROM im_influence_requests WHERE campaign_id=? ORDER BY rowid DESC",
                      (campaign,))
    return sorted((request(tx, row) for row in rows), key=lambda ask: ask.status != "waiting")


def _character(test):
    return escape_markdown(test.history[0].record.get("character") or f"#{test.character}")


def post(tx, test):
    """No query for an answer on this route unless a GM has made that answer public."""
    if not test.campaign or test.visibility != "public":
        return ""
    if standing.restored(test):
        return render("standing_restored")
    ask = latest(tx, test.id)
    if ask and ask.earlier(test.version):
        return render("infl_old" if results.closed(tx, test.id) else "infl_earlier")
    if ask and ask.version == test.version:
        if ask.status == "waiting":
            return render("infl_asking", name=_character(test))
        clause = "\n" + render("infl_contest") if test.contest else ""
        if ask.status == "revealed":
            return render("infl_shared", result=description(shared(tx, test.id, test.version))) + clause
        if ask.status == "private":
            return render("infl_weighed") + clause
        if ask.status in ("declined", "released", "changed"):
            return ask.line()
    if not rate() and eligible(tx, test):
        return render("infl_off")
    return ""


def player(conn, actor, channel, number, version, attempt, *, withdraw=False):
    with one_tx(conn) as tx:
        try:
            test = results.recorded_test(tx, number)
        except results.Unreadable:
            raise InvalidState(Msg("infl_expired")) from None
        require(test.channel == channel and test.roller == actor and test.visibility == "public", "owner")
        require(not results.closed(tx, number), "closed")
        ask = latest(tx, number)
        require(test.version == version, "changed")
        if ask and ask.version == version:
            if withdraw and ask.attempt == attempt and ask.status == "waiting":
                tx.execute("UPDATE im_influence_requests SET status='withdrawn' WHERE test_id=? AND attempt=?",
                           (number, attempt))
                return True, render("infl_withdrawn")
            if withdraw or ask.attempt != attempt or ask.status != "withdrawn":
                return False, ask.line()
        require(not withdraw and (ask.attempt if ask else 0) == attempt, "expired")
        if (personal := standing.current(test)) and not personal["proxy"]:
            raise InvalidState(Msg("standing_exclusive"))
        require(rate(), "off")
        require(eligible(tx, test), "unavailable")
        tx.execute("INSERT INTO im_influence_requests(test_id,attempt,version,campaign_id,character_id,asker,status) "
                   "VALUES (?,?,?,?,?,?,'waiting')",
                   (number, attempt+1, version, test.campaign, test.character, actor))
        return True, render("infl_waiting")


def reading(test, version):
    from imbot.history import reconstruct
    history = []
    reconstruct(test, history)
    return history[version-1]


def result_line(d, level):
    return render("infl_result", roll=d.number, target=d.target, level=str(level),
                  outcome=content().band_name(level))


def adjusted(d, row):
    # Core pp. 187–188, 192–193. Apply to the reading as it stands, including Fate.
    delta = row.cells[1] * rate()
    # A cap or automatic failure constrains the outcome, including the patron (pp. 356–357).
    combined = rules.adjust(d.final, delta, d.number, d.profile)
    level = rules.restricted(combined, d.number, d.limits)
    return dict(id=row.id, name=row.cells[0], contact=row.contact, score=row.cells[1],
                delta=delta, target=d.target, number=d.number, sl=level.score, passed=level.passed,
                line=result_line(d, level))


def description(data):
    return render("infl_adjusted", name=escape_markdown(data["name"]), score=data["score"],
                  kind=patrons.label("new_contact" if data["contact"] else "faction"),
                  delta=data["delta"], result=data["line"])


@dataclass(frozen=True)
class Selection:
    revision: int
    slot: int
    row: int
    preview: str

    @classmethod
    def bind(cls, doc, slot, d):
        row = doc.known.live[slot]
        return cls(doc.revision, slot, row.id, json.dumps(adjusted(d, row)))

    def current(self, doc, d):
        return (doc.revision == self.revision and self.slot in doc.known.live and rate()
                and self == self.bind(doc, self.slot, d))


def check_gm(tx, actor, campaign):
    record = campaigns.record(tx, campaign)
    require(record and record[2] == "active" and audience.is_gm(tx, campaign, actor), "gm")


def contest_lines(tx, test, adjustment=None):
    """Core p. 190. Compare only this adjustment against the other side as rolled."""
    position = results.position(tx, About("test", test.id), test.last_roll_or_choice_at)
    match = position.comparison
    if not match or not match.sides[1]:
        return render("infl_no_opponent")
    own = int(match.sides[1].test == test.id)
    other = match.sides[1-own]
    shown = {t.id: t.shown for t in position.histories}

    def verdict(winner, by, margin):
        if winner == "gm":
            return render("contest_draw")
        return render("contest_winner", id=shown[match.sides[int(winner == "second")].test],
                      why=render("contest_" + by), margin=margin)

    line = render("infl_opponent", number=shown[other.test], level=str(other.detail.final),
                  result=verdict(match.winner, match.by, match.margin))
    if adjustment:
        sides = [side.detail for side in match.sides]
        level = rules.Level(adjustment["sl"], adjustment["passed"])
        sides[own] = replace(sides[own], final=level)
        result = rules.compare(*sides, match.promised, sides[0].profile)
        line += "\n" + render("infl_comparison", result=verdict(*result))
    return line


def review(tx, actor, channel, number, attempt, *, selected=None):
    row = tx.execute(f"SELECT {COLUMNS} FROM im_influence_requests WHERE test_id=? AND attempt=?",
                     (number, attempt)).fetchone()
    require(row, "expired")
    ask = request(tx, row)
    check_gm(tx, actor, ask.campaign)
    test = results.recorded_test(tx, number)
    require(test.channel == channel, "place")
    link = linked_channel(tx, channel)
    require(link and link[0] == ask.campaign, "relink")
    doc = patrons.read(tx, channel, actor, ask.campaign, gm=True)
    d = reading(test, ask.version)
    saved, who = tx.execute("SELECT answer,actor FROM im_influence_requests WHERE test_id=? AND attempt=?",
                            (number, attempt)).fetchone()
    line = render("infl_heading", number=test.shown, version=ask.version, name=_character(test),
                  subject=escape_markdown(test.label), result=result_line(d, d.final))
    if who:
        line += "\n" + render("infl_by", actor=who, status=ask.line())
    elif ask.status != "waiting":
        line += "\n" + ask.line()
    adjustment = json.loads(saved) if saved else None
    if adjustment:
        line += "\n" + description(adjustment)
    elif ask.status == "waiting" and selected and selected.current(doc, d):
        adjustment = json.loads(selected.preview)
        line += "\n" + render("infl_preview", result=description(adjustment))
    if test.version != ask.version:
        line += "\n" + render("infl_old")
    elif test.contest:
        line += "\n" + contest_lines(tx, test, adjustment)
    return ask, doc, test, d, line


def decide(conn, actor, channel, number, attempt, choice, selection=None, reason=""):
    """Return the committed board address if this decision also shared a new value."""
    with one_tx(conn) as tx:
        ask, doc, test, d, _ = review(tx, actor, channel, number, attempt)
        if ask.status != "waiting":
            return False, "", None
        require(ask.version == test.version, "changed")
        require(choice in ("private", "revealed", "declined"), "expired")
        board = answer = None
        if choice != "declined":
            require(rate(), "gm_off")
            if selection and not selection.current(doc, d):
                return False, render("patron_row_changed"), None
            require(selection and eligible(tx, test), "unavailable")
            answer = selection.preview
            if choice == "revealed":
                slot = selection.slot
                known = doc.known.at(slot)
                if not known or not known.current(doc.known.live[slot]):
                    patrons.change(tx, channel, actor, ask.campaign, doc.revision, "reveal", slot, gm=True)
                    board = (ask.campaign, doc.revision, doc.public.get("post"))
        reason = reason.strip() if choice == "declined" else None
        tx.execute("UPDATE im_influence_requests SET status=?,actor=?,reason=?,answer=? WHERE test_id=? AND attempt=?",
                   (choice, actor, reason or None, answer, number, attempt))
        return True, render("infl_saved"), board
