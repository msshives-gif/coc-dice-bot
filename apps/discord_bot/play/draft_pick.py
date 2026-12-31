"""One private question for sheet commands, rolls and personal actions. Never change selection."""
from functools import wraps
from inspect import signature

from discord import app_commands

from apps.discord_bot.posts.panels import OwnedView, service, ctx_for
from cocbot.campaigns.checks import roller_investigator
from cocbot.campaigns.service import CampaignService
from cocbot.characters.acting import SeveralDrafts, chosen, drafts
from cocbot.characters.models import STATUS_DRAFT
from apps.discord_bot.posts.questions import Question
from cocbot.characters.service import InvestigatorService
from engine.discord import replies, sheets
from engine.errors import CharacterError
from engine.text import limits
from engine.text.i18n import Msg, label, render


# Old stored character commands use the unqualified name. Only explicitly registered commands
# may be resumed. No import or arbitrary method lookup is taken from the saved options.
COMMANDS = {"roll", "check", "against"}


def _values(fn, *args, **kwargs):
    values = signature(fn).bind(*args, **kwargs).arguments
    return {k: {"choice": v.value} if hasattr(v, "value") else v
            for k, v in values.items() if k not in ("self", "interaction") and v is not None}


def with_draft(command):
    COMMANDS.add(command.__name__)

    @wraps(command)
    async def call(self, interaction, *args, **kwargs):
        try:
            return await command(self, interaction, *args, **kwargs)
        except SeveralDrafts as exc:
            options = _values(command, self, interaction, *args, **kwargs)
            options.pop("investigator", None)
            await _ask(self.ctx(interaction), interaction, command.__name__, options, exc.args[0])
    return call


def pulp_command(command):
    name = "pulp " + command.__name__
    COMMANDS.add(name)

    @wraps(command)
    async def call(self, interaction, *args, **kwargs):
        options = _values(command, self, interaction, *args, **kwargs)
        if not await before(self.db_path, interaction, name, options):
            return await command(self, interaction, *args, **kwargs)
    return call


def check_command(bot):
    def wrap(command):
        @wraps(command)
        async def call(interaction, *args, **kwargs):
            options = _values(command, interaction, *args, **kwargs)
            if not await before(bot.db_path, interaction, "check", options):
                return await command(interaction, *args, **kwargs)
        return call
    return wrap


async def before(path, it, command, options):
    if command in ("check", "against") and str(options.get("target_or_skill", "")).strip().isdigit():
        return False
    ctx = ctx_for(path, it, replies.language(path, it))
    try:
        with service(ctx) as svc:
            # A Pulp table in a campaign has its own Keeper / participant targeting rules.
            if command.startswith("pulp ") and CampaignService(svc.conn).campaign_for_channel(ctx.channel_id):
                return False
            roller_investigator(svc.conn, ctx.owner_id, ctx.guild_id, ctx.channel_id, ambiguity="ask")
    except SeveralDrafts as exc:
        await _ask(ctx, it, command, options, exc.args[0])
        return True
    return False


async def _ask(ctx, it, name, options, choices):
    data = dict(command=name, options=options, guild=ctx.guild_id)
    try:
        view = DraftPick(ctx, data, choices)
    except CharacterError as exc:
        return await replies.reply_error(it, exc, ctx.db_path)
    await view.present(it, view.prompt(), ephemeral=True)


def _audience(name, opts):
    if name in ("pulp scratch", "pulp cheat_death", "pulp shrug_fumble", "pulp sanity",
                "pulp conscious", "pulp talent_luck"):
        return "draft_confirm_public"
    if name == "pulp wound" and opts.get("apply", True) and opts["damage"]:
        return "draft_wound_visibility"
    if name == "view":
        public = opts.get("public", False)
    elif name in ("check", "roll"):
        public = not opts.get("hidden", False)
    else:
        public = name in ("development", "against", "pulp table")
    return "draft_public" if public else "draft_private"


def _terms(data, lang):
    """Render the saved arguments each time, including old pickers created before audience labels."""
    name = data["command"]
    opts = {k: v for k, v in data["options"].items() if v is not None}
    action = name if name.startswith("pulp ") or name in ("check", "roll", "against") else "character " + name
    audience = _audience(name, opts)
    heading = render("po_button", lang) if name == "against" else f"`/{action}`"
    lines = [heading + " · " + render("draft_pick", lang), render(audience, lang)]
    if name == "skill":
        lines.append(render("draft_set" if "value" in opts else "draft_clear", lang,
                            skill=opts["skill"], value=opts.get("value")))
    elif name == "tick":
        lines.append(render("draft_tick" if opts.get("ticked", True) else "draft_untick", lang, skill=opts["skill"]))
    elif name == "copy":
        lines.append(render("draft_copy", lang, name=opts.get("name") or render("draft_copy_default", lang)))
    elif name == "development":
        lines.append(render("draft_develop", lang))
    elif name in ("pulp heal", "pulp recover"):
        lines.append(render("draft_resource", lang, field=render("res_hp" if name == "pulp heal" else "res_luck", lang)))
    elif name in ("pulp talent_add", "pulp talent_remove"):
        lines.append(render("draft_add_talent" if name == "pulp talent_add" else "draft_remove_talent",
                            lang, talent=opts["talent"]))
    elif name == "pulp wound" and opts.get("apply", True):
        lines.append(render("draft_damage", lang, amount=opts["damage"]))
    for key, value in opts.items():
        if key in ("public", "hidden", "roll_id") or name in ("tick", "copy") or name == "skill" and key != "base":
            continue
        if key == "talent" and name in ("pulp talent_add", "pulp talent_remove"):
            continue
        if isinstance(value, dict):
            value = value["choice"]
        if isinstance(value, bool):
            value = render("draft_yes" if value else "draft_no", lang)
        lines.append(render("draft_arg_" + key, lang, value=value))
    text = "\n".join(lines)
    if len(text) > 2000:
        raise CharacterError(Msg("draft_expired"))
    return text


def restore(conn, ctx, data):
    options = drafts(conn, ctx.owner_id)
    if not options or data["command"] not in COMMANDS:
        raise CharacterError(Msg("draft_expired"))
    return DraftPick(ctx, data, options)


async def _continue(it, ctx, data, iid):
    name = data["command"]
    options = {k: app_commands.Choice(name=str(v["choice"]), value=v["choice"]) if isinstance(v, dict) else v
               for k, v in data["options"].items()}
    if name == "against":
        from apps.discord_bot.play.rolls.contest import resume_against
        return await resume_against(ctx, it, **options)
    if name in ("check", "roll"):
        command = it.client.tree.get_command(name)
    elif name.startswith("pulp "):
        command = it.client.tree.get_command("pulp").get_command(name.split()[1])
    else:
        command = it.client.tree.get_command("character").get_command(name)
        options["investigator"] = str(iid)
    args = (command.binding, it) if command.binding else (it,)
    await command.callback(*args, **options)


class DraftPick(Question, OwnedView):
    def __init__(self, ctx, data, drafts, page=0, existing=None):
        super().__init__(ctx)
        self.text = _terms(data, ctx.lang)
        windows = limits.pages(drafts, limits.OPTIONS - 2)
        page = min(page, len(windows) - 1)
        self.revisions = {str(inv.id): inv.rev for inv in windows[page]}
        rows = [(str(inv.id), inv.name, render("list_number", ctx.lang, id=inv.id)) for inv in windows[page]]
        self.turns = {}
        if page:
            rows.insert(0, ("previous", render("sheets_previous", ctx.lang), ""))
            self.turns["previous"] = page - 1
        if page + 1 < len(windows):
            rows.append(("more", render("sheets_next", ctx.lang), ""))
            self.turns["more"] = page + 1
        self.pick = sheets.Controls.choose_keys(self, rows, None, label("draft_choose", ctx.lang, 150), self.choose)
        self.ask(ctx.db_path, "draft.pick", "opener", user=ctx.owner_id, channel=ctx.channel_id,
                 data=data, existing=existing)

    def prompt(self):
        return self.text

    async def choose(self, it, key):
        from cocbot.campaigns import questions
        data = self.question_data
        if key in self.turns:
            with service(self.ctx) as svc:
                q = questions.get(svc.conn, self.question_id)
                if not q or q["status"] != "open" or not questions.allowed(svc.conn, q, it.user.id, it.channel_id):
                    return await replies.refuse(it, "used", self.ctx.db_path)
                available = drafts(svc.conn, self.ctx.owner_id)
            if not available:
                return await replies.private(it, render("draft_expired", self.ctx.lang))
            view = DraftPick(self.ctx, data, available, self.turns[key], q)
            return await view.present(it, view.prompt(), edit=True)
        if key not in self.revisions:
            return await replies.refuse(it, "gone", self.ctx.db_path)
        try:
            with self.answering(it, "choose") as tx:
                inv = InvestigatorService(tx).get(it.user.id, int(key))
                if (inv.status != STATUS_DRAFT or inv.is_archived or inv.rev != self.revisions[key]
                        or data["command"] not in COMMANDS or str(data.get("guild")) != str(it.guild_id)
                        or CampaignService(tx).context(it.user.id, it.channel_id) is not None
                        or data["command"].startswith("pulp ") and CampaignService(tx).campaign_for_channel(it.channel_id)):
                    raise CharacterError(Msg("draft_expired"))
        except CharacterError as exc:
            return await replies.reply_error(it, exc, self.ctx.db_path)
        with chosen(it.user.id, inv.id):
            await _continue(it, self.ctx, data, inv.id)
