"""Related actions on the existing journal and sheet screens."""
from functools import partial

import discord

from engine.discord import announcer, replies, roll_posts, rolls, sheets
from engine.storage.channel_links import linked_channel
from engine.storage.connection import get_conn
from engine.table import audience
from engine.table.contracts import Change
from engine.table.journal import closed
from engine.text.i18n import render
from engine.text.limits import fit

from apps.im_bot import corruption, patron_link
from imbot import attack_records, card_profiles, care, cast, combatants, effects, sheet
from imbot.content import content


def _button(label, callback, *, disabled=False):
    item = discord.ui.Button(label=fit(label, 80), disabled=disabled)
    item.callback = callback
    return item


def _authority(tx, it, character):
    user = str(it.user.id)
    if audience.sheet_access(tx, user, character):
        return None
    link = linked_channel(tx, it.channel_id)
    if link and (audience.sheet_access(tx, user, character, link[0])
                 or combatants.manager(tx, character, user) == link[0]):
        return link[0]
    return False


class CardValue(announcer.Modal):
    def __init__(self, character, task, cid):
        super().__init__(title=render("care_target"), timeout=900)
        self.value = self.add_text(fit(effects.subject_label(task["test"]), 45), required=True, max_length=3)
        self.character, self.task, self.cid = character, task, cid

    async def on_submit(self, interaction):
        value = self.value.value
        if not value.isdecimal() or not int(value):
            return await replies.private(interaction, render("care_invalid"))
        await rolls.start(interaction, self.task["test"], {"due": self.task, "card_value": int(value)},
                          character=self.character, campaign=self.cid)


async def act(it, character, kind, data, revision=None):
    with get_conn(it.client.db_path) as tx:
        cid = _authority(tx, it, character)
        card = combatants.card(tx, character)
        if card and kind == "check":
            values = card_profiles.scores(tx, character)
            supplied = any(item.key == data["test"] for item, _ in card_profiles.subjects(values))
        stale = kind == "check" and "event" in data and care.maximum(tx, character, data["event"]) != data
    if cid is False:
        return await replies.private(it, render("state_denied"))
    if stale:
        return await replies.private(it, render("state_changed"))
    if kind == "check":
        if card and not supplied:
            return await it.response.send_modal(CardValue(character, data, cid))
        return await rolls.start(it, data["test"], {"due": data}, character=character, campaign=cid)
    result = await sheets.change(it, Change(kind, character, (), "", data), command=True, campaign=cid,
                                 revision=revision)
    if kind == "recover" and "test" in data and result and result.status == "done":
        await roll_posts.Posts(it, rolls.press).redraw(data["test"], saved=True)
    return result


def _maximum(tx, character, event):
    if task := care.maximum(tx, character, event):
        return _button(render("care_prompt"), partial(act, character=character, kind="check", data=task))


def event_controls(it, outcome):
    if not content().care:
        return
    view = announcer.View(timeout=900)
    with get_conn(it.client.db_path) as tx:
        for event in outcome.events:
            row = tx.execute("SELECT character_id FROM events WHERE event_id=? AND kind IN ('damage','correct')",
                             (event,)).fetchone()
            if row and (item := _maximum(tx, row[0], event)):
                view.add_item(item)
    return view if view.children else None


def _tasks(tx, character):
    revision = tx.execute("SELECT revision FROM characters WHERE character_id=?", (character,)).fetchone()
    if not revision:
        return
    for source, row, label, _, rules in effects.sources(tx, character):
        for index, rule in enumerate(rules):
            if rule["op"] not in effects.DUE:
                continue
            task = care.current(tx, character, (source, row, index))
            if task:
                yield task, revision[0]


def _action(character, task, revision, public):
    op = task["op"]
    if op == "check":
        text = render("care_roll", test=effects.subject_label(task["test"]))
    elif op == "damage":
        text = render("state_tick")
    else:
        text = render("state_gain", name=task["name"]) if not public else render("state_add")
    if not public:
        text = render("state_task", action=text, name=task["label"])
    return _button(text, partial(act, character=character, kind="check" if op == "check" else "ongoing",
                                 data=task, revision=revision))


async def _more(it, *, character, start):
    view = sheets.Controls(it)
    with get_conn(it.client.db_path) as tx:
        if _authority(tx, it, character) is False:
            return await replies.private(it, render("state_denied"))
        _page(tx, character, view, start)
    await replies.private(it, render("state_return"), view=view)


def _page(tx, character, view, start):
    for index, (task, revision) in enumerate(_tasks(tx, character)):
        if index < start:
            continue
        if len(view.children) >= 24:
            view.add(render("state_more"), partial(_more, character=character, start=index))
            break
        view.add_item(_action(character, task, revision, False))


def sheet_links(tx, it, viewer, key, view):
    if viewer.access == audience.VIEW and combatants.card(tx, viewer.character):
        return  # A card's GM copy never offers the maker's care actions.
    patron_link.sheet_links(tx, it, viewer, key, view)
    if key != sheet.WOUNDS_PAGE or viewer.place != "private":
        return
    character = viewer.character
    if content().care:
        wounds, values, _, _ = sheet.wound_facts(tx, character)
        for full in (False, True):
            view.add(render("care_full" if full else "care_rest"),
                     partial(act, character=character, kind="recover", data=dict(full=full)),
                     disabled=not wounds or not values["toughness"])
        for event, in tx.execute("SELECT event_id FROM events WHERE character_id=? AND "
                                 "kind IN ('damage','correct','attack','attack_back') AND lines LIKE ? "
                                 "ORDER BY event_id", (character, '%"maximum_check"%')):
            if item := _maximum(tx, character, event):
                view.add_item(item)
                break
    if content().effects:
        _page(tx, character, view, 0)
    # Keep the recovery and condition actions in their existing positions on the Wounds page.
    for item in view.children:
        if getattr(item, "label", None) == render("corr_rows"):
            view.remove_item(item)
            view.add_item(item)
            break


def roll_controls(tx, state, viewer, place, buttons):
    if state.test:
        corruption.roll_controls(tx, state.test, buttons)
    if not content().care and not content().effects:
        return
    public = place == "channel"
    for test in state.histories:
        if test.visibility == "concealed":
            if not public and any(getattr(b, "link", None) for b in buttons):
                return render("state_secret")
            continue
        first = test.history[0].record
        info = first.get("care")
        if info and not closed(tx, test.id):
            side = state.result
            if side and side.passed:
                buttons.append(_button(render("care_apply"), partial(
                    act, character=info["patient"], kind="recover", data=dict(test=test.id, version=test.version))))
        if test.character and (not public or test.id == state.post) and first.get("effects"):
            allowed = effects.readable(tx, test.character, test.campaign, viewer, place)
            if not allowed and not public:
                continue
            for task, revision in _tasks(tx, test.character):
                index = next((i for i, n in enumerate(first["effects"]) if n.get("ref") == task["ref"]
                              and n["op"] == task["op"] and n["label"] == task["label"]), None)
                if index is not None:
                    item = _action(test.character, task, revision, public)
                    item.link = (test.id, f"effect_{index}")
                    buttons.append(item)
    if content().care and (attack := attack_records.of_test(tx, state.histories[0].id)):
        checks = []
        for which, end in attack_records.closings(tx, attack).items():
            if end and end[1] in ("attack", "attack_back"):
                character = attack.target if which == "target" else attack.attacker
                if character and (item := _maximum(tx, character, end[0])):
                    name = attack.record["target_name"] if which == "target" else attack.attacker_name
                    checks.append((item, name, character))
        for item, name, character in checks:
            if len(checks) > 1:
                item.label = fit(render("state_task", action=item.label, name=f"#{character} {name}"), 80)
            buttons.append(item)
