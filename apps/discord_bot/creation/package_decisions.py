"""The package menu, its naming detour and its prompts share one claim."""
from contextlib import nullcontext

from apps.discord_bot.creation.creation_views import answers, creation, render_step, same_channel
from apps.discord_bot.posts.panels import Ctx
from apps.discord_bot.posts.questions import Question, Receipt, restoring_question
from cocbot.campaigns import questions as store
from cocbot.db import repo_investigators as repo
from cocbot.occupations.creation_steps import decision_available
from engine.discord import replies, step_layout
from engine.errors import CharacterError, InvalidState, StaleScreen
from engine.storage import builds
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown


def entries(state):
    return "\n".join(escape_markdown(" ".join(map(str, item[2:]))) for item in state.get("named_specs", ()))


def resume(conn, path, q, lang, hint):
    """Live and expired copies follow only admitted successors on this same sheet."""
    if q["status"] != "open":
        hint = "\n".join(filter(None, (render(store.package_receipt(q), lang), hint)))
        while (q["answer"] or "").startswith("next:"):
            child = store.get(conn, int(q["answer"][5:]))
            if not (child and child["kind"] == PackageDecision.waiting_kind and child["question_id"] > q["question_id"]
                    and child["investigator_id"] == q["investigator_id"]
                    and store.allowed(conn, child, q["user_id"], q["channel_id"])):
                break
            q = child
        if q["status"] != "open":
            return None, Receipt(hint)
    data = q["snapshot"]["data"]
    iid, state = q["investigator_id"], data["state"]
    inv = repo.get(conn, iid)
    if not inv or inv.is_archived or inv.rev != data["rev"]:
        return None, "\n".join(filter(None, (render("xp_stale", lang), entries(state), hint)))
    ctx = Ctx(path, int(q["user_id"]), data.get("guild"), lang, int(q["channel_id"]) if q["channel_id"] else None)
    embed, view = reopen(ctx, q, state)
    if not answers(view):
        return None, hint
    view.card, view.question_kind = embed, q["kind"]
    if not decision_available(conn, inv, "allocation"):
        return view, "\n".join(filter(None, (render("action_gone", lang), hint, entries(state))))
    return step_layout.pending(view, render("xp_btn", lang), lang, prompt=getattr(view, "pending_prompt", ""),
                               hint=hint, terms=entries(state))


def reopen(ctx, q, state):
    token = restoring_question.set(q)
    try:
        return render_step(ctx, q["investigator_id"], "allocation", **state, rev=q["snapshot"]["data"]["rev"])
    finally:
        restoring_question.reset(token)


class PackageDecision(Question):
    waiting_kind = "sheet.package"     # the stored kind (never renamed), written as a literal

    async def refuse(self, it, error, typed=""):
        lang = replies.presser_language(self.ctx.db_path, it)
        if isinstance(error, StaleScreen):
            if not answers(self):
                await self.on_error(it, error, None)
                if typed:
                    await replies.private(it, typed.lstrip())
                return
            terms = entries(self.question_data["state"])
            line = "\n".join(filter(None, (render("xp_stale", lang), terms)))
        else:
            line = replies.error_text(error, lang, self.ctx.db_path)
        await replies.private(it, line + typed)

    async def ready(self, it, typed="", *, navigation=False):
        """Only navigation may leave a settled copy. The writer still claims under the lock."""
        try:
            same_channel(self, it)
            if not builds.current.get() and str(it.user.id) != str(self.ctx.owner_id):
                return await self.interaction_check(it)
            with creation(self.ctx) as (svc, _):
                if answers(self):
                    q = store.get(svc.conn, self.question_id)
                    if not store.allowed(svc.conn, q, self.ctx.owner_id, getattr(it, "channel_id", self.ctx.channel_id)):
                        raise InvalidState(Msg("screen_channel"))
                    if (press := builds.current.get()) and q["message_id"] not in (None, press.build.message):
                        raise builds.Expired
                    if q["status"] != "open":
                        if navigation:
                            return "settled"
                        view, text = resume(svc.conn, self.ctx.db_path, q, self.ctx.lang, "")
                        if typed and q["answer"] == "unchanged":
                            text = "\n".join(filter(None, (text, entries(q["snapshot"]["data"]["state"]))))
                        await replies.private(it, text + typed, view)
                        return False
                if not navigation:
                    svc.check_current(self.ctx.owner_id, self.investigator_id, self.rev)
            return True
        except (CharacterError, StaleScreen) as exc:
            await self.refuse(it, exc, typed)
            return False

    def claim(self, it, answer):
        return self.answering(it, answer, withdrawn=answer in ("left", "cancel")) if answers(self) else nullcontext()

    def replace(self, it, state, *, keep=False, reuse=False):
        """Attach a successor inside the old claim. A temporary naming screen only borrows its address."""
        if reuse and answers(self):
            with creation(self.ctx) as (_, svc):
                return reopen(self.ctx, store.get(svc.conn, self.question_id), state)
        end = "cancel" if keep else "forward" if state.get("target") or state.get("named_specs") else "left"
        with self.claim(it, end) as tx:
            # Keep abandons the proposed change and checks the remaining names against the current sheet.
            embed, view = render_step(self.ctx, self.investigator_id, "allocation", **state,
                                      rev=self.rev if answers(self) and not keep else None)
            if tx and end == "forward":
                tx.receipt = f"next:{view.question_id}" if answers(view) else "unchanged"
        return embed, view

    async def move(self, it, state, content=None, *, reuse=False, navigation=True, keep=False):
        if not (route := await self.ready(it, navigation=navigation)):
            return
        if route == "settled":
            # Navigate from the sheet. Never resurrect the closed copy's names or prompt.
            for key in ("named", "named_specs", "target", "focus"):
                state.pop(key, None)
            embed, view = render_step(self.ctx, self.investigator_id, "allocation", **state)
        else:
            embed, view = self.replace(it, state, reuse=reuse, keep=keep)
            if keep and view.rev != self.rev:
                content = entries(view.drawn[1]) or None
        await replies.edit_private(it, content, view, embed=embed, fallback=True)

    def abandoned(self):
        names = entries({"named_specs": self.named_specs})
        return self.t("xp_left_names") + "\n" + names if names else ""

    async def leave(self, it, step=None, **state):
        if not (route := await self.ready(it, navigation=True)):
            return
        content = None
        if route != "settled":
            with self.claim(it, "left"):
                content = self.abandoned() or None
        if step:
            await super().show(it, step, content=content, **state)
        else:
            await super()._to_sheet(it, content=content)

    def _goto(self, step):
        async def jump(it):
            await self.leave(it, step)
        return jump

    async def _to_sheet(self, it, **kw):
        await self.leave(it)
