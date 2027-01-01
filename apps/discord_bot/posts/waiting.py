"""Match a new public result to decisions on the primary Keeper's Console."""
from dataclasses import dataclass
import re

from apps.discord_bot.posts.questions import offers
from cocbot.catalogue import CATALOG
from cocbot.campaigns import questions, waiting
from cocbot.pulp import tough_guy
from cocbot.pulp.conscious import wake_refusal
from cocbot.rolls.service import Roll
from engine.discord import decisions, notifications, replies
from engine.errors import CharacterError
from engine.storage.channel_links import linked_channel
from engine.storage.connection import get_conn
from engine.storage.requests import current
from engine.table import audience, pings, results
from engine.text.i18n import render


@dataclass(frozen=True)
class Payment:
    campaign_id: int
    investigator_id: int
    event: int


@dataclass(frozen=True)
class RevertedLoss:
    campaign_id: int
    roll: int


@dataclass(frozen=True)
class Shares:
    campaign_id: int
    damage: int


def first_share(damage):
    if damage and not damage.detail.get("applied_hits"):
        return Shares(damage.campaign_id, damage.id)


def actionable_wake(conn, question):
    data = question["snapshot"]["data"]
    if wake_refusal(conn, question["campaign_id"], question["investigator_id"], data["since"], data["name"]):
        return False
    try:
        questions.check_subject(conn, question)
    except CharacterError:
        return False
    return True


def _earlier(tx, item):
    """A new button can represent the same work, even with a new question ID."""
    if item.kind in ("defence", "swap", "roll.bout", "run.verdict", "apply.injury"):
        return tx.execute("SELECT 1 FROM questions WHERE kind=? AND roll_id=? AND question_id<? LIMIT 1",
                          (item.kind, item.roll_id, item.question_id)).fetchone()
    if item.kind == "wake":
        current_wake = questions.get(tx, item.question_id)
        rows = tx.execute("SELECT question_id FROM questions WHERE kind='wake' AND condition_id=? "
                          "AND status='open' AND question_id<? ORDER BY question_id DESC",
                          (current_wake["condition_id"], item.question_id))
        return any(actionable_wake(tx, questions.get(tx, key)) for key, in rows)
    if item.kind == "self_help":
        return tx.execute(
            "SELECT 1 FROM questions old JOIN questions new ON new.question_id=? "
            "WHERE old.kind=new.kind AND old.investigator_id=new.investigator_id AND old.status='open' "
            "AND old.campaign_id=new.campaign_id AND old.question_id<new.question_id "
            "AND json_extract(old.snapshot,'$.data.phase') IS json_extract(new.snapshot,'$.data.phase') LIMIT 1",
            (item.question_id,)).fetchone()


def _created(tx, item, keys, subject):
    if item.player_roll or item.concealed or item.private or item.kind == "psychic":
        return False
    if item.kind == "payment":
        if isinstance(subject, Payment):
            payment = tough_guy.open_payment(tx, subject.campaign_id, subject.investigator_id)
            return payment and payment.event == subject.event
        return False
    if isinstance(subject, Shares) and item.kind in ("blast_shares", "hits_left"):
        return questions.get(tx, item.question_id)["damage_id"] == subject.damage
    if item.question_id is None:
        if isinstance(subject, RevertedLoss):
            return item.kind in ("loss.reverted", "loss") and item.roll_id == subject.roll
        return isinstance(subject, Roll) and item.roll_id == subject.id
    return item.question_id in keys and not item.message_id and not _earlier(tx, item)


def _languages(lang):
    return ("en", "zh") if lang == "both" else (lang,)


_BOUT_LINES = ("in_again_buttons", "sw_s_bout_buttons_7e", "s2_bout_offer", "sw_s_bout_offer_7e")


def _instruction(embed, kind, lang):
    """An embed cannot notify. Lift just the existing instruction on the first public send."""
    body = embed.description or ""
    moved = []
    for column in _languages(lang):
        if kind == "roll.bout":
            title = render("kp_role_keeper", column)
            sample = render("sw_s_recall_button", column, tag="", talent="{talent}", san="")
            prefix = sample.partition("{talent}")[2].partition(title)[0]
            start = body.find(prefix + title)
            if start < 0:
                continue
            line = body[start + len(prefix):].splitlines()[0]
        else:
            line = render("push_failed_keeper" if kind == "push_failed" else "rs3_involuntary", column)
        if line in body:
            before, after = body.split(line, 1)
            body = before.rstrip() + ("\n" if before.strip() and after.strip() else "") + after.lstrip()
            moved.append(line)
    if moved:
        embed.description = body
        return "\n".join(moved)


def _inline(tasks, lang, text):
    """Recognize whole catalogue instructions. Never address a name or a book title."""
    if "wake" in tasks:
        # Keep the explanation of the condition on the receipt. Move the
        # direct question, with the patient's name, onto the GM's part.
        for column in _languages(lang):
            sentence = render("b16s_heal_unconscious", column, name="")
            title = render("kp_role_keeper", column)
            separator = "：" if column == "zh" else ": "
            tail = sentence[sentence.rindex(separator + title):]
            # Leave the interpretation note and its punctuation on the receipt.
            tail = tail[:tail.rindex("（" if column == "zh" else " (")]
            if tail in text:
                yield tail, "\n" + tasks["wake"]
    codes = ()
    if "san.bout" in tasks:
        codes = _BOUT_LINES
    elif "recovery" in tasks:
        codes = ("fx18z_sleep", "fx18z_phase", "tr2_phase_pulp")
    for code in codes:
        line = render(code, lang)
        yield line, line

    for column in _languages(lang):
        title = render("kp_role_keeper", column)
        prefixes = []
        if "defence" in tasks:
            prefixes.append(render("sw_c_opp_ask", column, judge=title, defender="{}").partition("{}")[0])
        if "swap" in tasks:
            prefixes.append(render("fx12b_assumed_started", column, judge=title, attacker="{}").partition("{}")[0])
        if "fatal.rule" in tasks:
            for code in ("fx17c2_medical_choice", "fx17c2_pulp_choice"):
                prefixes.append(render(code, column, id="{}", name="{}").partition("{}")[0])
        lines = text.splitlines()
        for i, line in enumerate(lines):
            if not line.startswith(tuple(prefixes)):
                continue
            if "defence" in tasks and "swap" in tasks and i + 1 < len(lines):
                following = lines[i+1]
                if following.startswith(prefixes[1]):
                    address = title + ("，" if column == "zh" else ", ")
                    rest = following[1 + len(address):]
                    yield line + "\n" + following, line + "\n_" + rest[:1].upper() + rest[1:]
            yield line, line


# The fixed questions that can share a heading. Named and inline instructions have their own matchers.
_TASK_CODES = {kind: "wl_" + kind.replace(".", "_") for kind in waiting.PUBLIC_SOURCES |
               {"loss", "loss.reverted", "involuntary", "involuntary_loss", "push_failed", "talent"}}
_TASK_CODES.update({kind: "notice_" + kind.replace(".", "_")
                    for kind in ("tough", "injury", "apply.injury", "self_help")})
_TASK_CODES["opposed"] = "notice_opposed_action"
_OPPOSED = ("notice_opposed", "notice_opposed_long", _TASK_CODES["opposed"])


def _task(tx, item, keeper, campaign, lang, embed):
    if item.question_id and item.kind in decisions.kinds():
        if not decisions.waiting(tx, item.question_id, keeper, lang, campaign=campaign):
            return
    if item.kind == "payment":
        return render("sfa_payment", lang, left=item.subject)
    if embed and item.kind in ("push_failed", "roll.bout", "involuntary"):
        instruction = _instruction(embed, item.kind, lang)
        if instruction:
            if item.kind == "involuntary" and item.can_reopen:
                instruction += "\n" + render("notice_loss", lang)
            return instruction
    if item.kind == "wake":
        data = questions.get(tx, item.question_id)["snapshot"]["data"]
        return render("notice_wake", lang, name=data["name"])
    kind = "involuntary_loss" if item.kind == "involuntary" and item.can_reopen else item.kind
    return render(_TASK_CODES.get(kind, "wl_" + kind.replace(".", "_")), lang)


def notice(it, view, subject, embed, text):
    req = current.get()
    if not req or req.quiet or not req.path:
        return
    fresh = [q for q in offers(view) if getattr(q, "waiting_request", None) == req.key] if view else []
    if isinstance(subject, Roll) and (subject.private or subject.visibility != "public"):
        return
    campaign = subject.campaign_id if subject else fresh[0].waiting_campaign if fresh else None
    if not campaign:
        return
    keys = {q.question_id for q in fresh if q.waiting_campaign == campaign}
    if isinstance(subject, Roll) and not keys and not (
            subject.opposed_of or subject.attempt == "pushed" or subject.subject_key == "SAN"):
        return
    with get_conn(req.path) as tx:
        keeper = pings.primary_gm(tx, campaign)
        if not keeper or audience.is_gm(tx, campaign, it.user.id):
            return
        link = linked_channel(tx, it.channel_id, getattr(getattr(it, "channel", None), "parent_id", None))
        if not link or link[0] != campaign:
            return
        if isinstance(subject, Roll) and results.post_id(tx, subject.id, subject.channel_id):
            return
        character = subject.investigator_id if isinstance(subject, Payment) else None
        lang = getattr(view, "lang", None) or replies.language(tx, it)
        tasks = {}
        for item in waiting.keeper_waiting(tx, campaign, character, keeper=keeper):
            if _created(tx, item, keys, subject):
                task = _task(tx, item, keeper, campaign, lang, embed)
                if task:
                    tasks[item.kind] = task
        if tasks:
            titles = tuple(render("kp_role_keeper", code) for code in _languages(lang))
            return notifications.GMNotice(keeper, tuple(tasks.values()), titles, tuple(_inline(tasks, lang, text or "")))


def _without_heading(content, heading):
    if content == heading:
        return {"content": None}
    if content.startswith(heading + "\n"):
        return {"content": content[len(heading) + 1:]}


def _answered(content, tag, kinds, lang):
    heading, newline, body = content[tag.end():].partition("\n")
    done = {render(code, lang) for code in kinds}
    if heading in done:
        return {"content": body or None}
    if " · " not in heading:
        return
    # Match the sender's whole line in either order. A task can itself contain a middle dot.
    join = notifications.GMNotice.task_line
    possible = {render(code, lang) for code in (*_TASK_CODES.values(), *_OPPOSED) if code in CATALOG}
    for answered in done:
        for other in possible:
            if heading in (join((answered, other)), join((other, answered))):
                return {"content": (body or None) if other in done else other + newline + body}


def finished_roll(message, *kinds):
    """Only clear content supplied by the notification. Preserve receipts and delegated rolls."""
    content = getattr(message, "content", None)
    if not isinstance(content, str):
        return {}
    # Old opposed posts can still be answered after the heading changed.
    if any(code in kinds for code in _OPPOSED):
        kinds = (*kinds, *_OPPOSED)
    tag = re.match(r"<@\d+> · ", content)
    for lang in ("both", "en", "zh"):
        if tag and (changes := _answered(content, tag, kinds, lang)):
            return changes
        if "wl_loss" in kinds or "rs3_involuntary" in kinds:
            action = "\n".join(render("rs3_involuntary", code) for code in _languages(lang))
            loss = render("notice_loss", lang)
            plain = re.sub(r"<@\d+>", render("kp_role_keeper", _languages(lang)[0]), content, count=1)
            if plain == action + "\n" + loss:
                remaining = [text for kind, text in (("rs3_involuntary", action), ("wl_loss", loss))
                             if kind not in kinds]
                return {"content": "\n".join(remaining) or None}
            if ("wl_loss" in kinds and plain == loss) or ("rs3_involuntary" in kinds and plain == action):
                return {"content": None}
    return {}


def settled_sanity(message, lang, *, bout, mythos):
    """Retire just the answered prompts, preserving the result and other decisions."""
    content = getattr(message, "content", None)
    if not isinstance(content, str):
        return {}
    lines = []
    prompts = {}
    for column in _languages(lang):
        prompts.update((render(code, column), bout) for code in _BOUT_LINES)
        prompts[render("s2_mythos_offer", column)] = mythos
    for line in content.split("\n"):
        for column in _languages(lang):
            plain = re.sub(r"^<@\d+>", render("kp_role_keeper", column), line)
            if plain in prompts:
                if not prompts[plain]:
                    lines.append(plain)
                break
        else:
            lines.append(line)
    body = "\n".join(lines)
    return {"content": body or None} if body != content else {}


def treatment_ruling(message, embed, parent, roll):
    """The fresh embed already has the untagged reminder. Keep it only while it is on the Console."""
    content = getattr(message, "content", None)
    if isinstance(content, str) and (tag := re.match(r"⚠️ (<@\d+>)", content)):
        for language in ("both", "en", "zh"):
            columns = _languages(language)
            text = "\n".join(render("push_failed_keeper", code) for code in columns)
            heading = text.replace(render("kp_role_keeper", columns[0]), tag[1], 1)
            if changes := _without_heading(content, heading):
                with get_conn(parent.db_path) as tx:
                    keeper = pings.primary_gm(tx, roll.campaign_id)
                    reminders = waiting.roll_reminders(tx, roll.campaign_id, roll.investigator_id, keeper)
                    if not keeper or not any(item.kind == "push_failed" and item.roll_id == roll.id
                                             for _, item in reminders):
                        _instruction(embed, "push_failed", parent.lang)
                return changes
    return {}


def redrawn_roll(message, old, new):
    """A settled injury and a completed bout also redraw their source rolls."""
    content = getattr(message, "content", None)
    if not isinstance(content, str) or not content.startswith("<@"):
        return {}
    if getattr(old, "bout_buttons", ()) and not getattr(new, "bout_buttons", ()):
        # The long version was moved out of the roll embed at publication.
        if re.match(r"<@\d+>[:：]", content):
            return {"content": None}
        return finished_roll(message, "wl_roll_bout")
    if not new or not any(q.waiting_kind == "apply.injury" for q in offers(new)):
        return finished_roll(message, "notice_apply_injury")
    return {}


def retired_comparison(message):
    """Remove the addressed question on the superseded verdict, keeping all unrelated lines."""
    content = getattr(message, "content", None)
    if not isinstance(content, str):
        return {}
    lines = content.splitlines()
    addressed = set()
    for line in lines:
        for lang in ("en", "zh"):
            title = render("kp_role_keeper", lang)
            if match := re.match(rf"(?:⚔️ |_)(<@\d+>|{re.escape(title)})", line):
                for code in ("sw_c_opp_ask", "fx12b_assumed_started"):
                    expected = render(code, lang, judge=match[1], defender="{}", attacker="{}")
                    before, _, after = expected.partition("{}")
                    if line.startswith(before) and line.endswith(after):
                        addressed.add(line)
                        if code == "sw_c_opp_ask":
                            # The two prompts can share one address.
                            swap = render("fx12b_assumed_started", lang, judge="", attacker="{}")
                            start, _, end = swap.partition("{}")
                            start = "_" + start[1:].lstrip(", ，").capitalize()
                            addressed.update(part for part in lines if part.startswith(start) and part.endswith(end))
    if addressed:
        remaining = "\n".join(line for line in lines if line not in addressed).strip()
        if remaining:
            return {"content": remaining}
    return {}
