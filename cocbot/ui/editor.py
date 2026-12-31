"""Notices shared by the creation steps and the editor."""
from cocbot.campaigns.service import CampaignService
from cocbot.characters.models import Investigator
from cocbot.mechanics import generation
from engine.storage import builds
from engine.text import limits
from engine.text.i18n import render


def creation_finished_text(name: str, lang: str = "en", pulp: bool = False) -> str:
    """The message after Finish. Pulp heroes take no age adjustments (docs/PULP.md 1.4), so theirs does
    not send them to the Keeper for any."""
    return render("pc_creation_finished" if pulp else "ag_creation_finished", lang, name=name)


# --- after Finish -------------------------------------------------------------------------

def finish_copy_line(inv: Investigator, saved: object, lang: str) -> str:
    """The Finish message's line about the as-created copy (``InvestigatorService.finish_copy``): saved, how to
    get it back, or that it could not be saved; empty when Finish made none."""
    if saved is False:
        return "\n" + render("un_copy_failed", lang, name=inv.name)
    if isinstance(saved, Investigator):
        if press := builds.current.get():
            return "\n" + render("un_copy_shared", lang, name=inv.name, copy=saved.name, owner=press.build.owner)
        return "\n" + render("un_copy_saved", lang, name=inv.name, copy=saved.name)
    return ""


def characteristic_lines(inv: Investigator, lang: str) -> str:
    """What was rolled, with each characteristic's dice (docs/PULP.md 1.3, 1.5)."""
    core = inv.core_characteristic if inv.is_pulp else None
    f = generation.formulas(inv.ruleset, core)
    parts = []
    for key, formula in f.items():
        value = inv.luck if key == "LUCK" else inv.characteristics.get(key)
        name = render("res_luck", lang) if key == "LUCK" else key
        tag = f" ({render('pc_core_tag', lang)})" if key == core else ""
        parts.append(f"**{name}** {value if value is not None else '—'} · {formula}{tag}")
    return "\n".join(parts)


def rolled_text(inv: Investigator, lang: str) -> str:
    code = "pc_rolled" if inv.is_pulp else "b16p1_rolled_standard"
    return render(code, lang)


def follow_lines(conn, fol, name: str, lang: str) -> list[str]:
    """The lines a player's own sheet edit adds to its reply (nothing when nothing followed)."""
    if fol is None or fol.empty:
        return []
    out = [render("cs_p_follow_head", lang, name=name)]
    for skill, a, b in fol.raised:
        out.append("• " + render("sw_k_kc_follow", lang, what=render(f"fx13k_f_{skill}", lang), old=a, new=b))
    for f, a, b, ev in fol.lowered:
        out.append("• " + render("cs_p_follow_lowered", lang, what=render(f"res_{f}", lang), old=a, new=b, ev=ev))
    if fol.permanent:
        out.append(render("fx13k_kc_permanent", lang, name=name))
        if CampaignService(conn).channel_rules(fol.campaign_id)[1].ruleset == "pulp":
            out.append(render("fx18z_blaze", lang))
    if fol.con_zero:
        out.append(render("cs_p_dead_said" if fol.dead_set else "cs_p_dead_held_said", lang, name=name))
    if fol.hardened:
        out.append(render("b16n_hardened_set", lang, name=name))
    if fol.lowered:
        out.append(render("cs_p_follow_hint", lang))
    return out
