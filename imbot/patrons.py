"""One campaign document. Always bind a press to its original campaign and revision."""
import json
from dataclasses import dataclass, field

from engine.errors import InvalidState
from engine.storage import campaigns
from engine.storage.channel_links import linked_channel
from engine.storage.one_tx import one_tx
from engine.table import audience
from engine.table.console_text import mention
from engine.table.steps import Step
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown
from imbot import patron_reveals as reveals
from imbot.content import content
from imbot.patron_form import ROWS

LIST_LIMIT = 12  # one correction menu and one compact card field per list in play
TEXT = {"name": 80, "background": 300, "notes": 400, "notes2": 400, "motivation": 64, "demeanour": 64}
GM = {"take", "liabilities", "influence", "finish", "notes", "notes2"}
ORDER = ("faction", "duty", "motivation", "demeanour", "boons", "liabilities",
         "background", "influence", "payment", "name")


def require(ok, key="invalid", **params):
    if not ok:
        raise InvalidState(Msg("patron_" + key, **params))


def catalogue():
    p = content().patrons
    require(p, "unavailable")
    return p


def label(key):
    return render("patron_" + key)


def sheet_link(tx, character, channel, *, public=False):
    if not content().patrons:
        return None
    row = tx.execute("""
        SELECT campaign_id, choices FROM campaign_cast c
        JOIN campaign_records r USING(campaign_id) JOIN im_patrons p USING(campaign_id)
        WHERE c.character_id=? AND c.status='active' AND r.status='active' AND p.phase='finished'
    """, (character,)).fetchone()
    if row:
        link = linked_channel(tx, channel)
        here = bool(link and link[0] == row[0])
        if here or not public:
            p = json.loads(row[1])
            return row[0], here, escape_markdown(p["name"] + " · " + p["faction"])


def access(tx, channel, actor, campaign=None, *, gm=False):
    catalogue()
    if campaign is not None:
        record = campaigns.record(tx, campaign)
        require(record and record[2] == "active", "ended")
    link = linked_channel(tx, channel)
    require(link and (campaign is None or link[0] == campaign), "place")
    cid = link[0]
    if not audience.is_gm(tx, cid, actor):
        require(not gm, "gm")
        require(campaigns.role(tx, cid, actor) and tx.execute(
            "SELECT 1 FROM campaign_cast WHERE campaign_id=? AND user_id=? AND status='active'",
            (cid, str(actor))).fetchone(), "member")
    return cid


@dataclass
class Patron:
    campaign: int
    revision: int
    phase: str
    public: dict
    secret: dict | None = None
    known: reveals.Knowledge | None = None
    earlier_grids: set = field(default_factory=set)
    notices: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    def pay(self, grade, *, day_first=None, compact=False):
        data = catalogue()
        day = data["grades"][grade]
        daily = render("patron_pdf_day" if compact else "patron_daily", amount=day)
        joiner = " " if compact else " · "
        if "mission_days" not in data:
            return joiner.join((grade, daily))
        mission = render("patron_pdf_mission" if compact else "patron_mission", amount=day * data["mission_days"])
        if day_first is None:
            day_first = self.known and self.known.daily
        parts = [daily, mission] if day_first else [mission, daily]
        return joiner.join([grade, *parts])

    @property
    def finished(self):
        return self.phase == "finished"

    @property
    def route(self):
        return catalogue().get("guide", {}).get(self.public.get("faction"))

    def title(self, key):
        return label("path" if key == "motivation" and self.route else key)

    def needs_first(self):
        return self.route and not self.finished and not any(
            item in self.route["paths"][self.public["motivation"]] for item in self.public["boons"])

    def steps(self):
        """Use the same step summaries for the next choice and the correction menu."""
        out = []
        for key in ORDER:
            if key in ("liabilities", "influence"):
                done = self.public.get(key + "_done")
                summary = label("done") if done else label("wait")
            else:
                done = self.public.get("locked") if key == "boons" else self.public.get(key)
                summary = self.summary(key)
            title = self.title(key)
            out.append(Step(key, title, summary, () if done else (title,)))
        return out

    def next_key(self):
        return next((s.key for s in self.steps() if s.missing), "finish")

    def summary(self, key):
        p = self.public
        if key == "boons":
            return ", ".join(p.get(key, [])) or (label("none") if p.get("locked") else "")
        if key == "duty" and key in p:
            return render("patron_grant", duty=p[key], boon=p["grant"])
        return p.get(key, "")

    def editable(self):
        if self.finished and self.secret is None:
            return []
        keys = []
        for step in self.steps():
            if step.key not in GM or self.secret is not None:
                keys.append(step.key)
            if step.missing and not self.finished:
                break
        if self.secret is not None:
            keys.extend(("notes", "notes2"))
        return keys

    def options(self, key):
        p, data = self.public, catalogue()
        if key == "faction":
            return list(data["factions"])
        if key == "duty":
            return list(data["factions"][p["faction"]])
        if key == "motivation" and self.route:
            return list(self.route["paths"])
        if key in ("motivation", "demeanour"):
            return data[key + "s"]
        if key == "payment":
            return list(data["grades"])
        if key in ("boons", "liabilities"):
            boons = key == "boons"
            if not boons and self.secret is None:
                return []
            used = [p["grant"], *p["boons"]] if boons else self.secret[key]
            return sorted(x for x in self.available(key, p["boons"]) if x not in used)
        return []

    def available(self, key, extras):
        data = catalogue()[key]
        if key == "boons" and self.route and not self.finished:
            path = self.route["paths"].get(self.public.get("motivation"), [])
            if not any(x in path for x in extras):
                return path
        return [x for x, entry in data.items() if self.route or not entry.get("guide")]

    def effects(self):
        """Private only. Static entries, never a table mark or a temporary modifier (P5)."""
        if self.secret is None:
            return []
        data = catalogue()
        return [(v, data[k][v]) for k, names in (
            ("boons", [self.public.get("grant"), *self.public["boons"]]),
            ("liabilities", self.secret["liabilities"])) for v in names if v]

    def suggestion(self):
        data = catalogue()
        grades = list(data["grades"])
        raw = grades.index(data["default"]) + sum(e.get("pay", 0) for _, e in self.effects())
        index = max(0, min(raw, len(grades)-1))
        return grades[index], index != raw


def read(tx, channel, actor, campaign=None, *, gm=False, revision=None):
    """Check the viewer before loading a private record or the party projection."""
    cid = access(tx, channel, actor, campaign, gm=gm)
    return _record(tx, cid, gm, revision)


def _record(tx, cid, gm, revision):
    row = tx.execute("SELECT revision,phase,choices," + ("gm_data" if gm else "NULL") +
                     " FROM im_patrons WHERE campaign_id=?", (cid,)).fetchone()
    require(row, "absent")
    rev, phase, choices, secret = row
    require(gm or phase != "private", "held")
    require(revision is None or revision == rev, "stale")
    doc = Patron(cid, rev, phase, json.loads(choices), json.loads(secret) if gm else None)
    if doc.finished:
        doc.known = reveals.load(tx, doc)
        require(doc.known, "stale")
    return doc


def history(tx, channel, actor, campaign, *, gm=False):
    doc = read(tx, channel, actor, campaign, gm=gm)
    if gm:
        return [f"{mention(user)} · {line}" + ("\n" + pause if pause else "")
                for user, line, pause in tx.execute("""
                    SELECT actor,gm_line,json_extract(positions,'$.pause') FROM im_patron_history
                    LEFT JOIN im_patron_reveals USING(campaign_id,revision)
                    WHERE campaign_id=? ORDER BY revision DESC""", (doc.campaign,))]
    lines = [f"{mention(user)} · {line}" for user, line in tx.execute(
        "SELECT actor,public_line FROM im_patron_history WHERE campaign_id=? ORDER BY revision DESC",
        (doc.campaign,))]
    if doc.finished:
        # The preceding writer's Finish line omitted the creation pairs. Keep
        # them accessible even after their rows leave the card.
        first, = tx.execute("SELECT party FROM im_patron_reveals WHERE campaign_id=? "
                            "ORDER BY revision LIMIT 1", (doc.campaign,)).fetchone()
        creation = [s.line() for s in reveals.unpack(first).scores if s.date == label("creation")]
        if creation:
            lines.append(label("starting") + " · " + ", ".join(creation))
    return lines


def board_address(tx, campaign, revision):
    return _record(tx, campaign, False, revision).public.get("post")


def committed(tx, channel, campaign, revision, address):
    """Delivery of a finished save needs only its public projection and destination."""
    link = linked_channel(tx, channel)
    require(link and link[0] == campaign and campaigns.record(tx, campaign)[2] == "active", "place")
    doc = _record(tx, campaign, False, revision)
    require(doc.finished and doc.public.get("post") == address, "moved")
    require(not address or address[0] == channel, "moved")
    return doc


def bind_post(conn, channel, actor, campaign, revision, message, *, saved=False, address=None):
    """A repost moves the controls without invalidating choices on a GM’s open form."""
    with one_tx(conn) as tx:
        doc = (committed(tx, channel, campaign, revision, address) if saved else
               read(tx, channel, actor, campaign, revision=revision))
        doc.public["post"] = [str(channel), str(message)]
        tx.execute("UPDATE im_patrons SET choices=? WHERE campaign_id=?", (json.dumps(doc.public), campaign))


def notice(tx, doc):
    actor, line = tx.execute("SELECT actor,public_line FROM im_patron_history WHERE campaign_id=? AND revision=?",
                             (doc.campaign, doc.revision)).fetchone()
    return render("patron_notice", campaign=doc.campaign, actor=mention(actor), change=line)


def starting_rows(doc):
    data = catalogue()
    home = doc.route["home"] if doc.route else doc.public["faction"]
    totals = {name: data["home"] if name == home else 0 for name in data["factions"]
              if name not in data.get("guide", {})}
    contacts = []
    for name, effect in doc.effects():
        for faction, delta in effect.get("changes", {}).items():
            totals[faction] += delta
        if "contact" in effect:
            contacts.append(["", effect["contact"], name, ""])
    return [[k, min(data["high"], max(data["low"], n)), "", ""] for k, n in totals.items()] + contacts


def influence(value):
    data = catalogue()
    field, number, contact, intel = value
    if not any(value):
        return None
    try:
        score = int(number)
    except ValueError:
        score = None
    require(score is not None and data["low"] <= score <= data["high"], "bounds",
            low=data["low"], high=data["high"])
    require(field and len(field) <= 64 and len(contact) <= 120 and len(intel) <= 180)
    return [field, score, contact, intel]


class ConfirmReset(InvalidState):
    """A preview rolled back before either the document or its history was written."""


def _discard(bucket, key, index):
    bucket["authors"].pop(index)
    return bucket[key].pop(index)


def _dependencies(doc, key, old_route, removed):
    """Retain independent choices. Any loss is previewed from public facts alone."""
    p, s, data = doc.public, doc.secret, catalogue()
    cleared = []
    private = removed
    if key == "faction":
        duties = data["factions"][p["faction"]]
        if "duty" in p and p["duty"] not in duties:
            cleared.append(label("duty") + " · " + doc.summary("duty"))
            del p["duty"], p["grant"], p["by"]["duty"]
        elif "duty" in p:
            grant = duties[p["duty"]]
            if p["grant"] != grant:
                cleared.append(p["grant"])
                p["grant"] = grant
        if "motivation" in p and (bool(old_route) != bool(doc.route)
                                  or doc.route and p["motivation"] not in doc.route["paths"]):
            cleared.append(label("path" if old_route else "motivation"))
            del p["motivation"], p["by"]["motivation"]
        if old_route and not doc.route:
            private = True
            for i in reversed(range(len(s["liabilities"]))):
                if data["liabilities"].get(s["liabilities"][i], {}).get("guide"):
                    _discard(s, "liabilities", i)
    for i in reversed(range(len(p["boons"]))):
        item = p["boons"][i]
        if item == p.get("grant") or not doc.route and data["boons"][item].get("guide"):
            cleared.append(label("boons") + " · " + _discard(p, "boons", i))
            private = True
    if private:
        # No one-to-one link to a particular choice. Keep as many filled slots as still fit.
        limit = 1 + len(p["boons"])
        while len(s["liabilities"]) > limit:
            choices = s["liabilities"]
            _discard(s, "liabilities", choices.index(None) if None in choices else -1)
        if p.get("handed"):
            cleared.append(label("redo"))
    if key == "boons" or private or doc.route and ("motivation" not in p or doc.needs_first()):
        p["locked"] = False
    return cleared


def reconcile(doc):
    """Compare with the previous proposal, never with a GM's edited score."""
    p, s = doc.public, doc.secret
    p["liabilities_done"] = len(s["liabilities"]) == 1 + len(p["boons"])
    p["influence_done"] = False
    if not p.get("grant"):
        return
    proposal = starting_rows(doc)
    adjustments = [name for name, effect in doc.effects() if "adjust" in effect]
    if not s.get("manual"):
        s["rows"] = proposal
        s.pop("contacts", None)
    else:
        old = s.get("proposal", [])
        pending = set(s.get("pending", []))
        for i in range(max(len(old), len(proposal))):
            if old[i:i+1] != proposal[i:i+1]:
                pending.add(i)
        if adjustments != s.get("adjustments", []):
            pending.update(i for i, row in enumerate(s["rows"]) if row)
        s["pending"] = sorted(pending)
    s.update(proposal=proposal, adjustments=adjustments)


def _list_change(doc, key, op, value, actor):
    p, s = doc.public, doc.secret
    boons = key == "boons"
    bucket = p if boons else s
    items = bucket[key]
    limit = catalogue()["extra"] if boons else 1 + len(p["boons"])
    if op == "done":
        require(boons and not doc.finished and not doc.needs_first())
        # Reopening Boons clears locked, but the first handover remains a public fact.
        p["locked"] = p["handed"] = True
        return []
    if op == "remove":
        require(type(value) is int and 0 <= value < len(items))
        _discard(bucket, key, value)
    else:
        require(len(items) < (LIST_LIMIT if doc.finished else limit))
        require((not boons and value is None) or value in doc.options(key))
        items.append(value)
        bucket["authors"].append(str(actor))
    if doc.finished:
        return []
    cleared = _dependencies(doc, key, doc.route, op == "remove") if boons else []
    reconcile(doc)
    return cleared


def _row_change(doc, op, value, contact):
    p, s = doc.public, doc.secret
    pending = s.setdefault("pending", [])
    if op == "move":
        source, target = value
        require(doc.finished and source in doc.known.live and 0 <= target < ROWS and source != target)
        rows = s["rows"]
        rows.extend([None] * (ROWS-len(rows)))
        rows[source], rows[target] = rows[target], rows[source]
        doc.known.move(source, target)
        return
    if op == "review":
        require(not pending, "resolve")
        require(all(not row or row[0] for row in s["rows"]), "contact")
        p["influence_done"] = True
    else:
        rows = s["rows"]
        contacts = reveals.draft_contacts(s)
        rows.extend([None] * (ROWS-len(rows)))
        if op in ("keep", "use"):
            require(value in pending)
            if op == "use":
                suggested = (s["proposal"][value:value+1] or [None])[0]
                old = rows[value]
                if old and suggested and suggested[0] and old[0] == suggested[0]:
                    suggested = [*suggested[:2], *old[2:]]
                rows[value] = suggested
                contacts.discard(value)
                if suggested and not suggested[0]:
                    contacts.add(value)
            pending.remove(value)
        else:
            require(type(op) is int and 0 <= op < ROWS)
            old = rows[op]
            require(old or any(value), "empty_row")
            rows[op] = influence(value)
            if doc.finished:
                doc.known.edit(op, rows[op], contact)
            elif not rows[op] or not old:
                contacts.discard(op)
                if rows[op] and contact:
                    contacts.add(op)
            if op in pending:
                pending.remove(op)
        if not doc.finished:
            s["contacts"] = sorted(contacts)
        p["influence_done"] = doc.finished
    s["manual"] = True


def starting_disclosures(secret):
    """Core pp. 42, 193. Show positive starting standings, never contact notes."""
    contacts = reveals.draft_contacts(secret)
    for i, row in enumerate(secret["rows"]):
        if row and row[1] > 0:
            yield row[:2], i in contacts


def _apply(doc, key, op, value, actor, *, contact=False):
    p, s, data = doc.public, doc.secret, catalogue()
    cleared = []
    if key == "take":
        require(doc.phase == "party", "stale")
        doc.phase = "private"
    elif key == "finish":
        require(not s.get("pending"), "resolve")
        require(not doc.finished and doc.next_key() == "finish", "incomplete")
        p["starting"], p["contact_scores"] = [], []
        for pair, contact in starting_disclosures(s):
            if contact:
                p["contact_scores"].append(len(p["starting"]))
            p["starting"].append(pair)
        doc.phase = "finished"
    else:
        require(key in doc.editable(), "stale")
        if key in ("boons", "liabilities"):
            cleared = _list_change(doc, key, op, value, actor)
        elif key == "influence":
            _row_change(doc, op, value, contact)
        elif key in ("notes", "notes2"):
            require(len(value) <= TEXT[key])
            s[key] = value
        else:
            original = doc.route
            if key in TEXT and not (key == "motivation" and doc.route):
                require(0 < len(value) <= TEXT[key])
            elif key == "faction" and doc.finished:
                faction, duty = value
                require(duty in data["factions"].get(faction, {}))
                p["faction"] = faction
                if "motivation" in p and (bool(original) != bool(doc.route)
                                          or doc.route and p["motivation"] not in doc.route["paths"]):
                    cleared.append(label("path" if original else "motivation"))
                    del p["motivation"], p["by"]["motivation"]
                p["alternative"] = bool(doc.route)
                p["by"]["faction"] = str(actor)
                key, value = "duty", duty
            else:
                require(value in doc.options(key))
            if key == "duty":
                grant = data["factions"][p["faction"]][value]
                require(not doc.finished or grant not in p["boons"], "duplicate")
                p["grant"] = grant
            changed = value != p.get(key)
            p[key] = value
            if key == "faction":
                p["alternative"] = bool(doc.route)
            if not doc.finished and changed and (key in ("faction", "duty") or key == "motivation" and doc.route):
                cleared = _dependencies(doc, key, original, False)
                reconcile(doc)
        if key not in GM:
            p["by"][key] = str(actor)
    return ", ".join(escape_markdown(name) for name in cleared)


DISCLOSE = {"reveal", "follow", "freeze", "publish", "pay_order"}


def _disclose(doc, key, index):
    state = doc.known
    require(doc.finished and state)
    if key == "pay_order":
        require("mission_days" in catalogue())
        state.daily = not state.daily
        return escape_markdown(doc.pay(doc.public["payment"]))
    require(type(index) is int and index >= 0)
    if key == "publish":
        choices = doc.secret["liabilities"]
        require(index < len(choices) and choices[index])
        name = choices[index]
        require(name not in state.liabilities, "already")
        state.liabilities.append(name)
        return render("patron_discovery", name=escape_markdown(name))
    rows = doc.secret["rows"]
    require(index < len(rows) and rows[index])
    row = rows[index]
    live = state.live[index]
    score = state.at(index) or state.assign(index)
    if key == "reveal":
        require(score.share(live, reveals.today()), "already")
        return render("patron_disclosed", score=score.line())
    require(score.following != (key == "follow"), "stale")
    if key == "follow":
        score.share(live, reveals.today())
    score.follow(key == "follow", row[1], reveals.today())
    if score.following:
        return render("patron_following", score=score.line())
    return render("patron_frozen", name=escape_markdown(score.title()))


def change(conn, channel, actor, campaign, revision, key, value=None, *, op="", gm=False, confirmed=False,
           contact=False):
    """No await between authorization, revision check, mutation and the two history projections."""
    with one_tx(conn) as tx:
        reset = removed = ""
        creating = key in ("create", "private")
        cid = access(tx, channel, actor, campaign, gm=gm or key in GM or key == "private")
        if creating:
            require(not tx.execute("SELECT 1 FROM im_patrons WHERE campaign_id=?", (cid,)).fetchone(), "exists")
            doc = Patron(cid, 1, "private" if key == "private" else "party",
                         dict(boons=[], authors=[], by={}), dict(liabilities=[], authors=[], rows=[]))
        else:
            # Only this writer needs the old secret to carry it forward for a party edit.
            doc = read(tx, channel, actor, cid, gm=gm, revision=revision)
            require(revision is not None and (gm or not doc.finished), "gm")
            if doc.secret is None:
                doc.secret = json.loads(tx.execute("SELECT gm_data FROM im_patrons WHERE campaign_id=?",
                                                   (cid,)).fetchone()[0])
            if key == "boons" and op == "remove" and type(value) is int and 0 <= value < len(doc.public[key]):
                removed = doc.public[key][value]
            if key in DISCLOSE:
                require(gm, "gm")
                line = _disclose(doc, key, value)
                doc.revision += 1
                store(tx, doc, actor, False, line, line)
                return render("patron_notice", campaign=cid, actor=mention(actor), change=line), doc.phase
            reset = _apply(doc, key, op, value, actor, contact=contact)
            if reset and not confirmed:
                raise ConfirmReset(Msg("patron_reset", fields=reset))
            doc.revision += 1
        public, detail = _lines(doc, key, op, removed, value)
        if reset:
            detail += " · " + render("patron_cleared", fields=reset)
            if doc.phase != "private":
                public = detail
        if key == "finish":
            doc.known = reveals.initial(doc, reveals.today())
            doc.secret.pop("contacts", None)
            if doc.known.scores:
                public += " " + ", ".join(score.line() for score in doc.known.scores)
        elif doc.finished and key in ("influence", "liabilities"):
            notices, warnings, _ = doc.known.sync(doc.secret["liabilities"])
            removal = key == "liabilities" or type(op) is int and not doc.secret["rows"][op]
            if not confirmed and removal:
                if warnings:
                    raise ConfirmReset(Msg("patron_confirm_removal", warning=" ".join(warnings)))
                if key == "influence":
                    raise ConfirmReset(Msg("patron_drop_unseen"))
            if notices:
                public = " · ".join(notices)
        store(tx, doc, actor, creating, public, detail)
        return render("patron_notice", campaign=cid, actor=mention(actor), change=public), doc.phase


def store(tx, doc, actor, creating, public, detail):
    """One revision, both history projections. Caller has checked access inside one_tx."""
    cid = doc.campaign
    args = (doc.revision, doc.phase, json.dumps(doc.public), json.dumps(doc.secret), cid)
    if creating:
        tx.execute("INSERT INTO im_patrons(revision,phase,choices,gm_data,campaign_id) VALUES (?,?,?,?,?)", args)
    else:
        tx.execute("UPDATE im_patrons SET revision=?,phase=?,choices=?,gm_data=? WHERE campaign_id=?", args)
    if doc.finished:
        detail += "\n" + label("table") + " · " + (", ".join(
            score.line() + (" · " + label("live") if score.following else "")
            for score in doc.known.scores) or "—")
        if doc.known.liabilities:
            detail += " · " + ", ".join(map(escape_markdown, doc.known.liabilities))
    tx.execute("INSERT INTO im_patron_history VALUES (?,?,?,?,?)",
               (cid, doc.revision, str(actor), public, detail))
    if doc.finished:
        doc.known.save(tx, doc)


def _lines(doc, key, op, removed, value):
    if key in ("private", "create", "take", "finish"):
        return label(key + "_notice"), label(key + "_notice")
    if key in GM:
        values = doc.secret.get(key)
        if key == "influence":
            values = label("done")
            if op == "move":
                values = render("patron_moved_row", source=value[0]+1, target=value[1]+1)
            if op in ("keep", "use"):
                values = render("patron_row", n=value+1) + " · " + label(op)
            if type(op) is int:
                row = doc.secret["rows"][op]
                values = render("patron_row", n=op+1) + " · " + (" · ".join(map(str, row)) if row else "—")
        if key == "liabilities":
            values = ", ".join(v or label("skip") for v in values)
        detail = f"{label(key)} · {escape_markdown(str(values or '—'))}"
        public = label("changed" if doc.finished else "progress")
        if doc.phase == "party" and key == "influence" and op == "review":
            public = label("reviewed")
        if doc.phase == "party" and key == "liabilities" and doc.public["liabilities_done"]:
            public = label("prepared")
        return public, detail
    summary = doc.summary(key)
    if key == "boons":
        summary = (render("patron_removed", choice=removed) if removed
                   else label("lock") if op == "done" else value)
    if key == "faction" and doc.finished:
        summary += " · " + doc.summary("duty")
    detail = f"{doc.title(key)} · {escape_markdown(summary or '—')}"
    public = label("progress") if doc.phase == "private" else detail
    return public, detail
