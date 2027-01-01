"""Private draft locations. Published codes and positions are append-only, independent of display order."""

from cocbot.pulp import data as pulp_data
from engine.discord import screen_tags, step_place
from engine.table.steps import Subpage

LEGACY_STEPS = ("review", "age", "occupation", "choices", "allocation", "archetype", "talents")
STEPS = (*LEGACY_STEPS, "characteristics")
PANELS = ("", "interest", "archetype", "package")
# Append-only indices in the archetype step's otherwise unused window.
CORES = ("", "STR", "CON", "SIZ", "DEX", "APP", "INT", "POW", "EDU")
GROUPS = ("", "social", "perception", "knowledge", "physical", "technical", "craft", "science", "psychic",
          "fighting", "firearms", "other")


def location(iid, revision, step, state):
    at = step_place.Place(iid, revision, step, code=STEPS.index(step))
    if step != "review" and state.get("fix") is not None:
        # Opened by a Fix on Review: its way back, to that Review page (creation_views.Fixing).
        at = at._replace(fixing=True, review_page=state["fix"])
    if step == "occupation" and (card := state.get("card")):
        # The card is a database key. All four words are available here (no paging).
        if type(card) is not int or not 0 < card < 2**63:
            raise ValueError("Invalid occupation card")
        a, b, c, d = ((card >> shift) & 65535 for shift in (0, 16, 32, 48))
        return at._replace(detail=Subpage(1, a, b), page=c, window=d)
    if step == "choices" and state.get("group") is not None:
        return at._replace(detail=Subpage(1, state["group"], GROUPS.index(state.get("category") or "")))
    if step == "archetype" and state.get("preview"):
        return at._replace(detail=Subpage(pulp_data.archetypes()[state["preview"]].code))
    if step == "archetype" and (old := state.get("previous_core")) and old in state.get("reroll", ()):
        return at._replace(window=CORES.index(old))
    if step == "allocation" and state.get("screen"):
        return at._replace(detail=Subpage(PANELS.index(state["screen"])))
    if step == "talents":
        return at._replace(window=state.get("window", 0))
    if step == "review":
        # Its page of fixes and of hand-entered values (none: the first ones, as issued before pages).
        return at._replace(page=state.get("page", 0), window=state.get("mpage", 0))
    return at


def tag_step(view, iid, step, state, *, source=None, preview=False):
    source = source or view
    if step == "occupation":
        # Use the resolved card even when the caller searched by name. A typed proposal has no key.
        state = {"card": getattr(view, "occupation_id", None)}
    if (fixing := getattr(source.ctx, "fixing", None)) is not None and step != "review":
        state = {**state, "fix": fixing.page}
    at = location(iid, source.rev, step, state)
    if preview or getattr(getattr(view, "selection", None), "dirty", False):
        # Earlier readers reject the live bit. Keep their saved destination and mark only the suffix.
        return screen_tags.tag(view, "jstep", iid, step_place.address(at), ctx=source.ctx, marker="d")
    return step_place.tag(view, source.ctx, at)


def lost_preview(custom):
    return screen_tags.marked(custom, "d")


def legacy(iid, step, detail):
    state = {}
    if detail:
        if step == "choices":
            group, _, category = detail.partition(".")
            if not group.isdecimal():
                raise ValueError("Invalid group")
            state.update(group=int(group), category=category)
        elif step == "occupation" and detail.isdecimal() and int(detail):
            state["card"] = int(detail)
        elif step == "archetype":
            state["preview"] = detail
        elif step == "allocation":
            state["screen"] = detail
        else:
            raise ValueError("Invalid step detail")
    return location(iid, -1, step, state)


def destination(at):
    step = STEPS[at.code]
    state = {}
    if part := at.detail:
        if not isinstance(part, Subpage):
            raise ValueError("Not a navigation address")
        if step == "occupation":
            state["card"] = part.first | part.second << 16 | at.page << 32 | at.window << 48
        elif step == "choices":
            state.update(group=part.first, category=GROUPS[part.second] or None)
        elif step == "archetype":
            state["preview"] = pulp_data.archetype_key(part.key)
        elif step == "allocation":
            state["screen"] = PANELS[part.key]
    if step == "archetype" and at.window:
        old = CORES[at.window]
        state.update(previous_core=old, reroll=(old,))
    if step == "talents" and at.window:
        state["window"] = at.window
    if step == "review":
        state.update({k: v for k, v in (("page", at.page), ("mpage", at.window)) if v})
    elif at.fixing:
        state["fix"] = at.review_page or 0
    if location(at.character, at.revision, step, state) != at._replace(step=step):
        raise ValueError("Unsupported step address")
    return step, state
