"""Check collateral changes against the fixture before the first press.

Use raw keys here. A deleted row can disappear from the non-empty fact
values, and an unrelated sheet could change owner without a history entry.
"""
from contextlib import contextmanager


def snapshot(g):
    def rows(query, n=1):
        return {tuple(r[:n]): tuple(r[n:]) for r in g.db.execute("SELECT " + query)}

    return {
        "hero": rows("c.character_id, c.owner, s.status, c.revision, s.rev FROM characters c "
                     "LEFT JOIN coc_sheets s ON s.investigator_id=c.character_id"),
        "seat": rows("campaign_id, character_id, user_id, status, joined_at, updated_at FROM campaign_cast", 2),
        "member": rows("campaign_id, user_id, role, status, pending_character_id, updated_at FROM campaign_people", 2),
        "campaign": rows("campaign_id, name, status, created_by FROM campaign_records"),
        "channel": rows("channel_id, campaign_id, guild_id, added_by FROM campaign_channels"),
    }


@contextmanager
def changes(g, outcome, *, channel=None, label="", target=None, applies=None):
    before = snapshot(g)
    cid, iid, uid = g.cid, g.iid["hero"], str(g.uid("hero"))
    if outcome == "invited":
        iid, outcome = g.invited_sheet, "join"
    if outcome == "peer.join":
        iid, uid, outcome = g.iid["peer"], str(g.uid("peer")), "join"
    if outcome.startswith("restored.morgan_"):
        from cases._coc_lists import sheet
        iid = g.reader.ids.raw[sheet(g, "Morgan")]
    yield
    if applies and not applies():
        outcome = "old"
    after = snapshot(g)
    expected = {k: set() for k in before}
    if outcome in ("create", "link", "unlink"):
        expected["channel"].add((str(channel),))
        if outcome == "create":
            new = g.r.CampaignService(g.db).campaign_for_channel(channel)
            assert new.name == "Pier" and (new.id,) not in before["campaign"]
            expected["campaign"].add((new.id,))
            expected["member"].add((new.id, str(g.r.K)))
    elif outcome == "end":
        expected["campaign"].add((cid,))
        expected["member"] = {k for k, v in before["member"].items()
                              if k[0] == cid and v[0] == "player" and v[1] == "active"}
        expected["seat"] = {(cid, i) for i in g.iid.values()}
        expected["hero"] = {(i,) for i in g.iid.values()}
        expected["channel"] = {k for k, v in before["channel"].items() if v[0] == cid}
    elif outcome in ("request", "invite", "review.confirm", "leave", "remove", "review.approve", "join", "lists.confirm"):
        expected["member"].add((cid, uid))
        if outcome not in ("request", "invite", "review.confirm"):
            expected["seat"].add((cid, iid))
            expected["hero"].add((iid,))
        if outcome == "lists.confirm":
            from cases._housekeeping import receiver

            recipient = str(receiver(g))
            expected["member"].add((cid, recipient))
            assert before["hero"][iid,][0] == uid and after["hero"][iid,][0] == recipient
    elif outcome in ("lists.delete.yes", "lists.archive.yes", "lists.restore"):
        expected["hero"].add((g.reader.ids.raw[g.hazel],))
    elif outcome in ("sheet", "archive"):
        expected["hero"] = {(i,) for i in target}
    elif outcome in ("keeper.peer.form.change", "restored.handgun", "restored.tick"):
        key = "third" if outcome == "keeper.peer.form.change" and g.standard else "peer"
        expected["hero"].add((g.iid[key],))
    elif outcome in ("keeper.form.change", "keeper.revert.confirm", "keeper.set.confirm", "keeper.player.confirm",
                     "keeper.visibility", "keeper.zero") or outcome.startswith(("restored.ada_", "restored.morgan_")):
        expected["hero"].add((iid,))
    elif outcome == "party.roll.award":
        expected["hero"].add((g.iid[target],))
    elif outcome == "keeper.pay":
        import re
        price = int(re.search(r"\d+", label)[0])
        if price != 7 and not (price == 3 and g.standard):
            expected["hero"].add((iid,))
    elif outcome == "import":
        from cases._coc_lists import sheet

        new = g.reader.ids.raw[sheet(g, "Rita")]
        assert (new,) not in before["hero"]
        # The import story first confirms leaving the original table.
        expected["hero"].update(((new,), (iid,)))
        expected["seat"].add((cid, iid))
        expected["member"].add((cid, uid))

    for table, keys in expected.items():
        old, new = before[table], after[table]
        changed = {k for k in old.keys() | new.keys() if old.get(k) != new.get(k)}
        assert keys == changed, (outcome, table, keys, changed, [(k, old.get(k), new.get(k)) for k in changed])
        if table == "hero" and outcome != "lists.confirm":
            assert all(old[k][0] == new[k][0] for k in changed & old.keys() & new.keys())
            if outcome not in ("lists.archive.yes", "lists.restore", "lists.delete.yes", "archive"):
                assert all(old[k][1] == new[k][1] for k in changed & old.keys() & new.keys())

