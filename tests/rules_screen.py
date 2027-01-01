"""Drive the Keeper's real Console and the campaign controls with fresh interactions."""
from tests.fakes import visible_reply


def press(case, it, call, label, values=None):
    it.client = case.bot
    view = call[2]["view"]
    item = view.children[label] if isinstance(label, int) else next(c for c in view.children if getattr(c, "label", None) == label)
    if values is not None:
        item._values = values
    case.arun(item.callback(it))
    return visible_reply(it)


def options(case, it, *, ruleset=None, save=True, **changes):
    from tests.test_pulp_discord_play import it as new

    def fresh():
        other = new(it.user.id, it.channel_id)
        other.guild_id, other.client = it.guild_id, case.bot
        return other

    cog = getattr(case, "keeper_cog", None) or case.keeper
    it.client = case.bot
    case.arun(cog.panel.callback(cog, it))
    call = press(case, fresh(), visible_reply(it), "Rules")
    if ruleset:
        call = press(case, fresh(), call, 0, [ruleset])
    menu = call[2]["view"].children[1]
    keys = {o.value[2:] for o in menu.options}
    if keys.intersection(changes):
        ticks = [o.value for o in menu.options if changes.get(o.value[2:], o.default)]
        call = press(case, fresh(), call, 1, ticks)
    numbers = [f"{k}: {v}" for k, v in changes.items() if k not in keys]
    if numbers:
        form = press(case, fresh(), call, "Numbers…")[1][0]
        form.raw._value = "\n".join(numbers)
        submit = fresh()
        case.arun(form.on_submit(submit))
        call = visible_reply(submit)
    if save and call[2].get("view") and not call[2]["view"].children[-2].disabled:
        call = press(case, fresh(), call, "Save")
        if getattr(call[2]["view"].children[0], "label", None) == "Confirm":
            call = press(case, fresh(), call, "Confirm")
    return call
