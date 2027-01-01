"""Help is private to its reader. Assert the recipient on every publication."""
from cases._coc_again import offers
from cases._coc_ways import answer, displayed, send
from cases._coc_effects import messages


PAGES = dict(make=2, sheet=1, campaigns=1, rolling=2, fights=1, sanity=1, wounds=1, improve=1,
             pulp=1, keeper=12, wrong=2)
CAPTIONS = dict(en=("Pick a topic…", "Previous", "Next", "Back to the start"),
                zh=("选择主题…", "上一页", "下一页", "返回开头"))
CAPTIONS["both"] = tuple(a + " / " + b for a, b in zip(*CAPTIONS.values()))
VIEW = "engine.discord.help.View."


# One body landmark per page, independent of title, menu and page number.
MARKERS = {
    "make": [("/character create", "/character create"), ("Experience package", "经历背景")],
    "sheet": [("/character view", "/character view")],
    "campaigns": [("/campaign create name", "/campaign create name")],
    "rolling": [("skill or characteristic", "技能或属性"), ("Under a roll", "检定结果下方")],
    "fights": [("/check target_or_skill:Brawl", "/check target_or_skill:Brawl")],
    "sanity": [("/check target_or_skill:SAN", "/check target_or_skill:SAN")],
    "wounds": [("hurt or dying", "受伤或濒死")],
    "improve": [("Ticks come from", "成长标记来自")],
    "pulp": [("/pulp scratch", "/pulp scratch")],
    "keeper": [("In your play channel", "在你的游戏频道中"), ("1. `/campaign create`", "你想要的规则集"),
               ("approve a request", "批准申请"), ("Open **Rules**", "打开**规则**"),
               ("check who may join", "核对加入条件"), ("Pick Pulp", "选择低俗"),
               ("`/keeper panel` is private", "`/keeper panel` 仅你可见"), ("Concealed roll", "暗中检定"),
               ("/keeper adjust investigator", "/keeper adjust investigator"),
               ("on the damage post", "在伤害消息上"), ("/keeper day", "/keeper day"),
               ("/keeper party what:SAN", "/keeper party what:SAN")],
    "wrong": [("Only you can see this", "只有您可以看到"), ("table post failed", "已保存，但发帖失败")],
}


def topics(std, person):
    return [t for t in PAGES if not (t == "keeper" and person != "keeper" or t == "pulp" and std)]


def cases():
    for std in (False, True):
        for lang in CAPTIONS:
            for role in ("hero", "keeper"):
                for topic in topics(std, role):
                    name = ".".join(("help", role, "std" if std else "pulp", lang, topic))
                    yield name, std, lang, role, topic


def register(add):
    for name, std, lang, person, topic in cases():
        for way in ("used", "fresh"):
            add(name + "." + way, run, lang, person, topic, way, std=std, zh=lang == "zh")


# H1 is a reviewed private-screen boundary. Each publication below must
# be private to its reader, including independent and superseded copies.
def check_gate(witnesses, kinds, missing):
    expected = set()
    for person in ("hero", "keeper"):
        case = "witness_play.help.superseded." + person
        if case not in witnesses:
            missing.append(case)
    for name, std, lang, _, topic in cases():
        for way in ("used", "fresh"):
            case = "witness_play." + name + "." + way
            witness = witnesses.get(case)
            for i, caption in enumerate(CAPTIONS[lang]):
                if i in (1, 2) and PAGES[topic] == 1:
                    continue
                key = VIEW + ("_button.<locals>.press" if i else "_pick"), caption
                expected.add(key)
                needed = kinds[1:-1] if way == "used" else kinds[-1:]
                if (not witness or witness.fixture != (std, "zh" if lang == "zh" else "en")
                        or not set(needed).issubset(witness.ways.get(key, {}))):
                    missing.append(case + " " + caption)
                    continue
                count = PAGES[topic]
                copies = [count + 1, count - 1, count - 1, count][i]
                restarts = [address for _, how, control, address in witness.trail
                            if how == needed[-1] and control == key]
                if len(restarts) != copies or len({a[0] for a in restarts}) != copies:
                    missing.append(case + " missing independent pages for " + caption)
    return expected


def page(g, row, actor, topic, number):
    m, = messages(row)
    assert not row["facts"] and not row["dice"]
    assert m["private"] and m["to"] == actor, (actor, m["kind"], m.get("to"))
    embed, = m["embeds"]
    menu, *buttons = m["controls"]
    (_, address), *_ = offers(row)
    picker = g.views[address[:2]][2][address[2]]
    options = {o.value: o.label for o in picker.options}
    assert list(options) == topics(g.standard, actor), (actor, options)
    if not topic or topic == "keeper" and actor != "keeper":
        assert not buttons
        assert ("/keeper panel" if actor == "keeper" else "/character view") in embed["description"]
        if actor != "keeper":
            assert g.name[actor] in embed["description"]
        return
    assert embed["title"].startswith(options[topic]), (topic, embed["title"], options[topic])
    en, zh = MARKERS[topic][number - 1]
    assert (en if g.lang != "zh" else zh) in embed.get("description", ""), (topic, number, en, zh)
    count = PAGES[topic]
    if count > 1:
        prev, nxt, back = buttons
        assert embed["footer"]["text"] == f"{number}/{count}"
        assert bool(prev.get("disabled")) == (number == 1)
        assert bool(nxt.get("disabled")) == (number == count)
    else:
        back, = buttons
    assert not back.get("disabled")


async def run(g, lang, person, topic, way):
    actor = g.game.actor(g.r, person)
    if lang == "both":
        await g.cmd("language", g.r.play.choice("both"), who=actor)
    pick, prev, nxt, back = CAPTIONS[lang]
    index = topics(g.standard, person).index(topic)
    saved = []

    async def start():
        row = await send(g, dict(command="help", options={}), person, ())
        page(g, row, person, None, 0)
        return row

    def prepare(row, caption):
        target, = [a for (_, label), a in offers(row) if label == caption]
        assert target[-1] == person and displayed(g, target), target
        return target, answer(g, target, option=index)

    async def leave(number, caption, dest, at):
        # Each branch ends on its own post. Walking the next branch must
        # never overwrite one of the enabled editions we intend to recover.
        row = await start()
        for i in range(1, number + 1):
            _, data = prepare(row, pick if i == 1 else nxt)
            row = await send(g, data, person, ())
            page(g, row, person, topic, i)
        saved.append((*prepare(row, caption), dest, at))

    await leave(0, pick, topic, 1)
    for n in range(1, PAGES[topic] + 1):
        await leave(n, pick, topic, 1)
        await leave(n, back, None, 0)
        if n > 1:
            await leave(n, prev, topic, n - 1)
        if n < PAGES[topic]:
            await leave(n, nxt, topic, n + 1)
    assert len({target[0] for target, *_ in saved}) == len(saved)
    if way == "used":
        for target, data, dest, n in saved:
            assert displayed(g, target)
            for _ in range(2):
                page(g, await send(g, data, person, ()), person, dest, n)
    previous = g.bot
    await g.restart()
    assert previous is not g.bot
    for target, data, dest, n in saved:
        if way == "fresh":
            view, message, _ = g.views[target[:2]]
            assert view is message.view and displayed(g, target), target
        page(g, await send(g, data, person, (), old=True), person, dest, n)


async def superseded(g, person):
    """A deliberately old Next after editing page one into the last page."""
    row = await send(g, dict(command="help", options={}), person, ())
    (_, menu), = offers(row)
    row = await send(g, answer(g, menu, option=0), person, ())
    target, = [a for (_, label), a in offers(row) if label == "Next"]
    assert displayed(g, target)
    data = answer(g, target)
    page(g, await send(g, data, person, ()), person, "make", 2)
    await g.restart()
    assert not displayed(g, target)
    page(g, await send(g, data, person, (), old=True), person, "make", 2)
