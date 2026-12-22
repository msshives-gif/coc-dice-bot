"""Plan a price before confirmation, then journal each point against its version."""
from dataclasses import dataclass

from engine.table.journal import Line, Pays
from engine.table.records import Need, Outcome, Version
from engine.text.i18n import Msg, render

from imbot.rules import Fate
from imbot.sheet import POINTS, balance


def revise(tx, character):
    tx.execute("UPDATE characters SET revision=revision+1 WHERE character_id=?", (character,))


def save(tx, character, fate):
    tx.execute("UPDATE im_sheets SET fate_total=?,fate_now=?,fate_extra=? WHERE character_id=?",
               (*fate, character))


def lines(before, after):
    return tuple(Line(k, old, new, new-old) for k, old, new in zip(POINTS, before, after) if old != new)


def balances(before, after):
    return {prefix+k: v for prefix, points in (("", before), ("after_", after))
            for k, v in zip(POINTS, points)}


@dataclass(frozen=True)
class Payment:
    source: str
    before: Fate
    after: Fate

    @property
    def cost(self):
        return {line.key: line.new-line.old for line in lines(self.before, self.after)}


def plan(fate, sources, profile):
    payments = []
    for source in sources:
        if source != "burn" and source not in fate.sources(profile):
            raise ValueError("unavailable source")
        after = fate.pay(source, profile)
        payments.append(Payment(source, fate, after))
        fate = after
    return tuple(payments)


def price(payments):
    return tuple(p.cost for p in payments)


def confirm(call, payments, *, subject=None, choice=None, use=None):
    reasons, texts, shown = [], [], {}
    if subject and subject.rollable == "ask":
        reasons.append("restricted")
        texts.append(render("roll_restricted", name=subject.label, requirement=subject.restriction))
    if choice is not None or use:
        reasons.append("burn")
        texts.append(render("roll_choose", number=choice) if choice is not None else render("fate_burn", use=use))
        shown["choice"] = choice
    if not reasons or call.confirmed:
        return None
    if payments:
        shown.update(balances(payments[0].before, payments[-1].after))
        texts.append(render("fate_price", **shown))
    return Outcome("needs", need=Need(tuple(reasons), "\n".join(texts), shown, price(payments), subject))


def pay(call, payments, effect, test=None, version=None, reminder=None):
    payer = call.character
    ids = []
    causes = (Version("test", test, version-1),) if test and version > 1 else ()
    for p in payments:
        use = "advantage" if effect == "choose" and p.source != "burn" else effect
        pays = Pays(use, payer, payer, p.source, p.source == "burn", reminder, test, version)
        ids.append(call.journal.event("payment", payer, lines=lines(p.before, p.after), pays=pays, causes=causes))
    if payments:
        save(call.tx, payer, payments[-1].after)
        revise(call.tx, payer)
    return tuple(ids)


def other_use(call, use, source):
    # pp. 109, 220, 223 and PG pp. 63–67. The caller supplies the listed use.
    fate = balance(call.tx, call.character)
    burn = use["cost"] == "burn"
    if burn:
        if source == "extra":
            return Outcome("refused", Msg("burn_extra"))
        if source not in (None, "burn", "now"):
            return Outcome("refused", Msg("fate_source"))
        source = "burn"
    elif source is None and len(fate.sources(call.rules.values)) == 1:
        source, = fate.sources(call.rules.values)
    elif source is None and len(fate.sources(call.rules.values)) > 1:
        return Outcome("refused", Msg("fate_source"))
    elif source == "burn":
        return Outcome("refused", Msg("fate_source"))
    try:
        payments = plan(fate, (source,), call.rules.values)
    except ValueError:
        if not fate.now and fate.extra:
            return Outcome("refused", Msg("burn_extra" if burn else "other_extra"))
        return Outcome("refused", Msg("fate_short"))
    if burn and (pending := confirm(call, payments, use=use["name"])):
        return pending
    pay(call, payments, use["name"], reminder=use["reminder"])
    return Outcome("done", redraw=(f"sheet:{call.character}",))
