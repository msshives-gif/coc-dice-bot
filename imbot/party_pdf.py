"""Only the campaign's public party facts. A named campaign requires GM access."""
import json

from engine.errors import InvalidState
from engine.forms import Omission
from engine.storage import campaigns
from engine.storage.channel_links import linked_channel
from engine.table import audience
from engine.text.i18n import Msg, render

from imbot import superiority
from imbot.content import content
from imbot.sheet_forms import FORMS, label


def patron(tx, cid):
    if content().patrons:
        row = tx.execute("SELECT choices FROM im_patrons WHERE campaign_id=? AND phase='finished'", (cid,)).fetchone()
        if row:
            return json.loads(row[0])["name"]


def values(tx, actor, channel, campaign):
    if campaign is None:
        link = linked_channel(tx, channel)
        cid = link[0] if link else None
        allowed = cid and campaigns.role(tx, cid, actor)
    else:
        cid = int(campaign) if campaign.isdecimal() else None
        allowed = cid and audience.is_gm(tx, cid, actor)
    record = campaigns.record(tx, cid) if allowed else None
    if not record or campaign is None and record[2] != "active":
        raise InvalidState(Msg("sheetpdf_member"))
    fields = {"patron": patron(tx, cid)}
    if content().superiority:
        pool = superiority.current(tx, cid)
        if pool.revision:
            last, = tx.execute("SELECT action FROM im_superiority WHERE campaign_id=? AND revision=?",
                               (cid, pool.revision)).fetchone()
            if last != "end":
                fields["pool"] = pool.total
    notes = [Omission(render("sheetpdf_party_blanks"), "", "sheetpdf_party_manual")]
    cast = tx.execute("SELECT name FROM campaign_cast c JOIN live_characters USING(character_id) "
                      "WHERE c.campaign_id=? AND c.status='active' ORDER BY c.joined_at, c.rowid", (cid,))
    for i, (name,) in enumerate(cast, 1):
        if i <= 6:
            fields[f"agent:{i}"] = name
        else:
            notes.append(Omission(label(f"agent:{i}"), name, "sheetpdf_extra"))
    return record[1], FORMS.mapping("party").fill(fields), notes
