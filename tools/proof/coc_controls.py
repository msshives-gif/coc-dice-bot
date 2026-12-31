"""Who may use a CoC control, including individual actions on a shared post."""
import inspect
from pathlib import Path
import re


def binding(item, name):
    from driver import _unwrap

    callback = _unwrap(item.callback)
    while inspect.isfunction(callback):
        held = inspect.getclosurevars(callback).nonlocals
        if name in held:
            return held[name]
        callback = _unwrap(held.get("inner"))  # JoinedView


def keeper_followup(game, item):
    which = binding(item, "which")
    if which == "psy_fumble":
        return True
    if which == "fatal":
        # A pushed check also admits the healer.
        view = binding(item, "self")
        parent, = game.db.execute("SELECT parent_test_id FROM tests WHERE test_id=?", (view.roll_id,)).fetchone()
        return parent is None
    return False


class People:
    def require_player(self, who):
        from engine.table import audience

        uid = self.uid(who)
        assert audience.role(self.reader.db, self.cid, uid) == "player"
        assert not audience.is_gm(self.reader.db, self.cid, uid)
        assert self.reader.db.execute(
            "SELECT 1 FROM campaign_cast WHERE campaign_id=? AND user_id=? AND status='active'",
            (self.cid, str(uid))).fetchone(), who

    def stored_question(self, item):
        from engine.discord.controls import bare

        number = getattr(getattr(item, "question", None), "question_id", None)
        code = bare(getattr(item, "custom_id", None) or "")
        if code.startswith("jd:"):
            number = int(code.split(":")[1])
        if number is not None:
            return self.db.execute("SELECT kind, audience, user_id, campaign_id FROM question_records "
                                   "WHERE question_id=?", (number,)).fetchone()

    def control_action(self, view, item):
        # Older screens reuse one ConfirmView for unrelated decisions. Keep the
        # stored kind or the underlying handler, never a particular row number.
        name = super().control_action(view, item)
        name = re.sub(r",custom=(against|opposed_luck):\d+", r",custom=\1", name)
        if ",custom=jd:" not in name and (row := self.stored_question(item)):
            return name + ",stored=" + row[0]
        handler = getattr(view, "_on_confirm", None)
        if hasattr(handler, "__qualname__"):
            return name + ",handler=" + handler.__module__ + "." + handler.__qualname__
        return name

    def actor_name(self, user):
        return next((who for who in (*self.players, "keeper", "assistant")
                     if str(self.uid(self.game.actor(self.r, who))) == str(user)), int(user))

    def person(self, item, msg):
        """A public post can include separate decisions for different players."""
        from engine import launch
        from engine.discord.controls import bare
        from engine.storage.channel_links import linked_channel
        from engine.table.confirmation import OfferButton

        if msg is None or msg.flags.ephemeral:
            return super().person(item, msg)
        code = bare(getattr(item, "custom_id", None) or "")
        if code.startswith("against:"):
            return "!" + msg.poster
        if code.startswith("jd:") and code.endswith((":accept", ":decline", ":withdraw")):
            person = super().person(item, msg)
            return int(person) if str(person).isdecimal() else person
        campaign = None
        if row := self.stored_question(item):
            kind, audience, user, campaign = row
            question = getattr(item, "question", None)
            if kind == "talent" and item in getattr(question, "pick_buttons", {}).values():
                audience = "keeper"
            # The stored "either" is narrowed by belief.price(encounter=...)
            # calling CampaignService.entry, which requires KEEPER_ROLES.
            if kind == "belief.first" or (kind == "self_help" and binding(item, "extra_for") is not None):
                audience = "keeper"
            if user and audience in ("opener_keeper", "opener", "owner", "either"):
                return self.actor_name(user)
            if audience != "keeper":
                campaign = None
        elif code.startswith(("opposed_luck:", "opposed_damage:", "san.reduce:", "jg:c:")):
            test = (OfferButton.decode(code.split(":", 2)[2]).about.id if code.startswith("jg:c:")
                    else int(code.split(":")[1]))
            row = self.db.execute("SELECT roller FROM tests WHERE test_id=?", (test,)).fetchone()
            if row:
                return self.actor_name(row[0])
        elif self.control_action(item.view, item).endswith(".roll_actions.remove_spent"):
            # Ignore the fumble belongs to the fumbler, even on the other roller's post.
            test = binding(item, "roll_id")
            roller, = self.db.execute("SELECT roller FROM tests WHERE test_id=?", (test,)).fetchone()
            return self.actor_name(roller)
        elif keeper_followup(self, item) or self.control_action(item.view, item).endswith((
                ".RollActionsView._sanity", ".SanityButtons._insane_talent",
                ".press_psy_fumble", ".casting_button.<locals>.press")):
            link = linked_channel(self.db, msg.place, (self.place or {}).get("parent"))
            campaign = link and link[0]
        if campaign:
            gm = self.db.execute("SELECT user_id FROM campaign_people WHERE campaign_id=? "
                                 "AND role=? AND status='active'", (campaign, launch.current().campaign_gm_role)).fetchone()
            if gm:
                return self.actor_name(gm[0])
        return super().person(item, msg)


PREFIX = "witness_play."
GROUPS = ("rolls", "luck", "combat", "wounds", "pulp", "tables")


def group(key):
    """The play groups. Include new captions and new handlers in their packages."""
    action, label = key
    a = action.removeprefix("apps.discord_bot.").removeprefix("engine.discord.")
    if label in ("Resume", "继续") and ",stored=" in a:
        return "waiting"  # outside play, but explicitly classified
    if a == "play.draft_pick.DraftPick.choose,stored=draft.pick":
        return "creation"
    if a.startswith(("decisions.", "posts.")):
        if "damage." in a:
            return "combat"
        if "jd:table" in a or "stored=table" in a or "jd:amnesia" in a:
            return "tables"
        if "rest_recovery" in a:
            return "wounds"
        if "party_views.ReadoutView._prompt_picked" in a:
            return "rolls"
        if any(token in a for token in ("luck", "spend", "reduce")):
            return "luck"
    if a.startswith("recovery.question_recovery.Pages."):
        return "rolls"
    if a.startswith("action_groups."):
        return "luck" if label.startswith(("Spend Luck", "消耗幸运")) else "rolls"
    if a.startswith(("post_views.", "contests.side", "play.sanity.")):
        return "luck"
    if a.startswith("contests."):
        return "rolls"
    if a.startswith(("play.combat.", "attacks.")):
        return "pulp" if "talent_run" in a or "pulp_tough" in a else "combat"
    if a.startswith("play.wounds."):
        return "wounds"
    if a.startswith("play.luck."):
        return "pulp" if "Understanding" in a else "luck"
    if a.startswith("play.rolls."):
        if any(s in a for s in ("luck_offers", "_sanity", "_bout")):
            return "luck"
        if any(s in a for s in ("keeper_pick", "psychic", "failed_casting", "._apply")) or (
                "MP" in label or "psychic" in label):
            return "pulp"
        if "comparisons" in a or "fumble" in label:
            return "combat"
        return "wounds" if "._next." in a else "rolls"


def check(all_controls, witnesses, kinds):
    """Require dedicated scenarios as well as the five addresses on the tape.
    A previous story's refusal cannot fill a missing case. Quarantine only exact keys.
    """
    from cases.witness_play import FINDINGS, sets

    # A deleted case cannot erase its own requirement. This inventory is
    # independent of discovery and includes variants sharing a caption.
    required_variants = set()
    path = Path(__file__).with_name("cases") / "play_variants.tsv"
    for line in path.read_text("utf8").splitlines():
        action, caption, variants = line.split("\t")
        for variant in variants.split():
            required_variants.add(((action, caption), variant))
    declared = set()
    expected, defects = set(), set()
    missing = []
    incomplete = set()
    for name, ((_, _, standard, zh), checks) in sets().items():
        keys = {(action, label) for action, label, *_ in checks}
        if any(group(key) != name.partition(".")[0] for key in keys):
            raise ValueError(f"wrong play group for {name}")
        language = "zh" if zh else "en"
        variant = ("7e-" if standard else "pulp-") + language
        declared.update((key, variant) for key in keys)
        if name in FINDINGS:
            defects.update(keys)
            continue
        expected.update(keys)
        for way in ("used", "fresh", "alternate"):
            if way == "alternate" and not checks[0][-1]:
                continue
            case = PREFIX + name + "." + way
            if case not in witnesses or witnesses[case].fixture != (standard, language):
                missing.append(case)
                incomplete.update(keys)
                continue
            # No other story or ruleset may supply an attempt for this set.
            required = {"used": kinds[:-1], "fresh": kinds[-1:], "alternate": kinds[:1]}[way]
            for key in keys:
                attempts = witnesses[case].ways.get(key, {})
                if way == "alternate":
                    # The other respondent to an open invitation is also "its person".
                    if attempts:
                        continue
                if not set(required).issubset(attempts):
                    incomplete.add(key)
                    missing.append(case)
    for direction in ("next", "previous"):
        case = PREFIX + "luck.offers." + direction
        if case not in witnesses:
            missing.append(case)
    if declared != required_variants:
        raise ValueError(f"play variants changed: {sorted(declared ^ required_variants)}")
    unmapped = [k for k in all_controls.shown if k[0].startswith("apps.discord_bot.play.") and group(k) is None]
    if unmapped:
        raise ValueError(f"unclassified play handlers: {unmapped}")
    live = {key for key in all_controls.shown if group(key) in GROUPS}
    complete = expected - incomplete
    defects -= expected
    for name in GROUPS:
        keys = {k for k in live if group(k) == name}
        print(f"{name}: {len(keys)} live, {len(keys & complete)} every way in play cases, "
              f"{len(keys & defects)} quarantined")
    gaps = incomplete | (live ^ (expected | defects))
    if gaps or missing:
        raise ValueError(f"incomplete play controls {sorted(gaps)}, missing cases {missing}")
