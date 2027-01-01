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

    def locate(self, entry, normalize):
        if "title" in entry:
            # A Reopen button can publish the very same modal object twice.
            # Its newest binding does not identify the previous publication.
            key = entry["post"], entry["edition"]
            form, msg, _ = self.views[key]
            if normalize(self.form_addresses[key]) != entry:
                raise LookupError(f"missing form {entry}")
            return form, msg, form
        return super().locate(entry, normalize)

    def offered(self, view, msg, post, edition, modal):
        # An old table result can be edited twice. The second edit copies
        # only legacy question IDs, with no jd: sibling left to identify it.
        from engine.discord.controls import bare

        if modal:
            if not hasattr(self, "form_addresses"):
                self.form_addresses = {}
            self.form_addresses[post, edition] = dict(post=post, edition=edition, title=view.title)
        elif edition > 1 and view.is_finished():
            old, _, items = self.views[post, edition - 1]
            if old.is_finished():
                previous = {button.custom_id: button for button in items if getattr(button, "custom_id", None)}
                for item in view.children:
                    code = getattr(item, "custom_id", None) or ""
                    original = previous.get(code)
                    if (bare(code).startswith("question:") and type(original) is type(item)
                            and hasattr(original, "proof_site") and not hasattr(item, "proof_site")
                            and original.label == item.label and original.style == item.style):
                        item.proof_site = original.proof_site
        super().offered(view, msg, post, edition, modal)

    def control_action(self, view, item):
        # Older screens reuse one ConfirmView for unrelated decisions. Keep the
        # stored kind or the underlying handler, never a particular row number.
        name = super().control_action(view, item)
        # The retired campaign and history presenters have no callable
        # continuation. Only the component router can answer these addresses.
        if name.endswith("question_recovery.resume.<locals>.press") and binding(item, "callback") is None:
            name = "apps.discord_bot.recovery.dead_buttons.legacy_resume"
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
        if type(item.view).__name__ in ("PromptView", "AwardPromptView") and hasattr(item.view, "prompted"):
            return self.actor_name(next(iter(item.view.prompted)))
        if code.startswith("question:"):
            # The legacy table result can be posted by the Keeper on the
            # investigator's behalf. Its stamp still identifies the opener.
            row = self.db.execute("SELECT user_id FROM question_records WHERE question_id=? AND kind='amnesia'",
                                  (code.split(":")[1],)).fetchone()
            if row and row[0]:
                return self.actor_name(row[0])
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
GROUPS = ("rolls", "luck", "combat", "wounds", "pulp", "tables", "campaign", "keeper", "waiting",
          "lists", "restored")


# These shared modules mix play with editor, creation and help. Classify
# known callbacks individually so a new neighbour cannot escape discovery.
OTHER = dict(line.split("\t") for line in Path(__file__).with_name("cases").joinpath(
    "coc_other.tsv").read_text("utf8").splitlines())


def group(key):
    """The play groups. Include new captions and new handlers in their packages."""
    action, label = key
    a = action.removeprefix("apps.discord_bot.").removeprefix("engine.discord.")
    if label in ("Resume", "继续") and ",stored=" in a:
        return "waiting"
    if a.startswith("discord.ui.item."):
        return "combat" if label in ("Tick Handgun (yours)", "Tick Submachine Gun (yours)") else "restored"
    if a.startswith(("campaigns.", "campaign_requests.")) or "jd:campaign." in a or a.endswith((
            "stored=campaign.end", "stored=campaign.leave", "stored=campaign.remove")):
        return "campaign"
    if a.startswith(("keeper.", "history.", "campaign_rules.")) or "jd:console" in a or a.endswith(("stored=console", "stored=party.repeat")) or (
            "handler=apps.discord_bot.keeper.adjust_commands." in a):
        return "keeper"
    if a.startswith("waiting."):
        return "waiting"
    if (a.startswith(("sheet_list.", "transfer.", "open_build.escape.", "sheets.delete")) or "jd:sheet.give" in a
            or a in ("sheet_editor.write,key=archive", "sheet_editor.write,key=restore", "sheets.show")
            or (a == "sheets.show,key=edit" and label in ("Edit", "编辑"))
            or (a == "sheet_editor.EditorView.press" and label in ("Archive", "归档"))
            or ",question=editor/editor//archive/" in a or ",question=sheet/delete/" in a):
        return "lists"
    if "jd:creation." in a or (a.startswith("posts.") and ",stored=sheet." in a):
        return "creation"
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
        if "comparisons" in a or "fumble" in label or "大失败" in label:
            return "combat"
        return "wounds" if "._next." in a else "rolls"
    return OTHER.get(action)


def check(all_controls, witnesses, kinds):
    """Require dedicated scenarios as well as the five addresses on the tape.
    A previous story's refusal cannot fill a missing case. Quarantine only exact keys.
    """
    import asyncio
    from cases import witness_play, _coc_table, _coc_findings
    from cases._coc_again import COPIES
    from cases._coc_ways import PRIOR_DIRECTIONS
    from cases import _coc_children
    groups = {**witness_play.sets(), **_coc_table.sets(), **_coc_children.sets()}
    findings = {**witness_play.FINDINGS, **_coc_table.FINDINGS}

    # A deleted case cannot erase its own requirement. This inventory is
    # independent of discovery and includes variants sharing a caption.
    required_variants = set()
    directory = Path(__file__).with_name("cases")
    for line in (directory / "play_variants.tsv").read_text("utf8").splitlines() + (
            directory / "table_variants.tsv").read_text("utf8").splitlines():
        action, caption, variants = line.split("\t")
        for variant in variants.split():
            required_variants.add(((action, caption), variant))
    declared = set()
    expected, defects, directions = set(), set(), set()
    by_way = {}
    earlier = {tuple(check[:2]) for name in PRIOR_DIRECTIONS for check in groups[name][1]}
    if COPIES - groups.keys():
        raise ValueError(f"unknown copy checks: {COPIES - groups.keys()}")
    missing = []
    incomplete = set()
    for name, ((_, _, standard, zh), checks) in groups.items():
        keys = {(action, label) for action, label, *_ in checks}
        if any(group(key) != name.partition(".")[0] for key in keys):
            raise ValueError(f"wrong play group for {name}")
        language = "zh" if zh else "en"
        variant = ("7e-" if standard else "pulp-") + language
        declared.update((key, variant) for key in keys)
        omit = _coc_table.quarantine(name)
        if name in findings:
            if not omit or len(keys) != 1:
                raise ValueError(f"quarantine must name exactly one way of one control: {name}")
            defects.update(keys)
            by_way[name] = (next(iter(keys)), omit)
        expected.update(keys)
        for way in ("used", "fresh", "alternate", "copies"):
            if way == "copies" and name not in COPIES or way == "fresh" and omit == kinds[-1]:
                continue
            if way == "alternate" and not checks[0][-1]:
                continue
            case = PREFIX + name + "." + way
            if case not in witnesses or witnesses[case].fixture != (standard, language):
                missing.append(case)
                incomplete.update(keys)
                continue
            # No other story or ruleset may supply an attempt for this set.
            required = set({"used": kinds[:-1], "fresh": kinds[-1:], "alternate": kinds[:1],
                            "copies": kinds[1:3]}[way]) - {omit}
            for key in keys:
                attempts = witnesses[case].ways.get(key, {})
                if way == "alternate":
                    # The other respondent to an open invitation is also "its person".
                    if attempts:
                        continue
                if way == "fresh" and name.startswith("combat.follow.jam."):
                    directions.add(key)
                    if not any(k[1] == "确认" for k in witnesses[case].shown):
                        missing.append(case + " missing replacement confirmation")
                        incomplete.add(key)
                if way == "fresh" and (_coc_table.by_command(name) or name.startswith("keeper.rules.")):
                    # A dead press alone never earns the way back.
                    if _coc_table.by_command(name):
                        directions.add(key)
                    required.add("its person")
                    if attempts.get("its person", ("", -1))[1] <= attempts.get(kinds[-1], ("", 0))[1]:
                        missing.append(case + " missing later owner press")
                        incomplete.add(key)
                if ".dead_buttons.legacy_resume" in key[0] and way in ("used", "fresh"):
                    from cases._coc_waiting import live_action
                    companion = live_action(checks[0][2]), key[1]
                    live = witnesses[case].ways.get(companion, {})
                    restart = kinds[3] if way == "used" else kinds[4]
                    if not {"its person", restart}.issubset(live) or (
                            way == "fresh" and live["its person"][1] <= live[restart][1]):
                        incomplete.add(key)
                        missing.append(case + " missing live Resume or restart")
                if not required.issubset(attempts):
                    incomplete.add(key)
                    missing.append(case)
    for direction in ("next", "previous"):
        case = PREFIX + "luck.offers." + direction
        if case not in witnesses:
            missing.append(case)
    if declared != required_variants:
        raise ValueError(f"play variants changed: {sorted(declared ^ required_variants)}")
    for variant in ("std", "pulp"):
        for command in ("campaign.commands", "lists.exchange", "waiting.rolls", "keeper.rules.switches",
                        "keeper.rules.visibility", "keeper.party.proxy"):
            for language in (("", "_zh") if command.startswith("keeper.") else ("",)):
                case = PREFIX + command + "." + variant + language
                if case not in witnesses or witnesses[case].fixture != (variant == "std", "zh" if language else "en"):
                    missing.append(case)
    packages = ("apps.discord_bot.play.", "apps.discord_bot.keeper.", "apps.discord_bot.campaigns.",
                "apps.discord_bot.posts.", "apps.discord_bot.recovery.", "engine.discord.campaign_requests.",
                "engine.discord.history.", "engine.discord.waiting.", "engine.discord.sheet_list.",
                "engine.discord.transfer.", "engine.discord.decisions.", "engine.discord.open_build.",
                "discord.ui.item.")
    packages += tuple("engine.discord." + m + "." for m in (
        "sheets", "interactions", "confirm", "campaign_screen", "campaign_commands", "campaign_rules", "sheet_editor",
        "keeper_panel", "sheet_open", "picker", "step_layout", "replies"))
    packages += ("apps.discord_bot.sheet.", "apps.discord_bot.creation.", "apps.discord_bot.help.")
    unmapped = [k for k in all_controls.shown.keys() | all_controls.greyed.keys()
                if (k in all_controls.shown or k[0].startswith(packages)) and group(k) is None]
    if unmapped:
        raise ValueError(f"unclassified play handlers: {unmapped}")
    live = {key for key in all_controls.shown if group(key) in GROUPS}
    complete = expected - incomplete - defects - earlier
    for name in GROUPS:
        keys = {k for k in live if group(k) == name}
        count = sum(key in keys for key, _ in by_way.values())
        print(f"{name}: {len(keys)} live, {len(keys & complete - directions)} all five at restored address, "
              f"{len(keys & complete & directions)} by the way back, {len(keys & defects)} controls "
              f"with {count} quarantined ways, {len(keys & earlier)} prior directions only")
    gaps = incomplete | (live ^ (expected | defects))
    if gaps or missing:
        raise ValueError(f"incomplete play controls {sorted(gaps)}, missing cases {missing}")
    asyncio.run(_coc_findings.verify())
