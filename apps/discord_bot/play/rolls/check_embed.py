from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Optional, Sequence

import discord

from cocbot.mechanics.checks import RAW_RULES, CheckRules, SuccessLevel, success_level


# --- CoC result labeling helpers ---

def _success_band(roll: int, target: int, rules: CheckRules = RAW_RULES) -> str:
    """Display label for a roll. Delegates to the single rules implementation."""
    return BAND_LABELS[success_level(roll, target, rules)]


BAND_LABELS = {
    SuccessLevel.CRITICAL: "CRITICAL SUCCESS",
    SuccessLevel.EXTREME: "EXTREME SUCCESS",
    SuccessLevel.HARD: "HARD SUCCESS",
    SuccessLevel.SUCCESS: "SUCCESS",
    SuccessLevel.FAIL: "FAILURE",
    SuccessLevel.FUMBLE: "FUMBLE",
}


def _emoji_for_band(band: str) -> str:
    return {
        "CRITICAL SUCCESS": "✨",
        "EXTREME SUCCESS": "🔥",
        "HARD SUCCESS": "✅",
        "SUCCESS": "✅",
        "FAILURE": "❌",
        "FUMBLE": "💥",
    }.get(band, "🎲")


def _color_for_band(band: str) -> discord.Color:
    return {
        "CRITICAL SUCCESS": discord.Color.gold(),
        "EXTREME SUCCESS": discord.Color.orange(),
        "HARD SUCCESS": discord.Color.green(),
        "SUCCESS": discord.Color.green(),
        "FAILURE": discord.Color.red(),
        "FUMBLE": discord.Color.dark_red(),
    }.get(band, discord.Color.blurple())


def _fmt_int(x: Optional[int]) -> str:
    return "—" if x is None else str(x)


@dataclass(frozen=True)
class CheckEmbedInput:
    # Identity
    actor_name: str                      # e.g. "Jason"
    skill_name_display: str              # e.g. "Spot Hidden"
    skill_value: int                     # final target number (after mods)

    # Roll core
    rolled: int                          # the final/selected d100 result (after B/P selection)
    raw_units: Optional[int] = None      # d10 ones digit (optional, for debugging)
    raw_tens: Optional[int] = None       # d10 tens digit (optional, for debugging)

    # Bonus/Penalty handling
    bp_dice: int = 0                     # absolute count
    bp_mode: Optional[str] = None        # "bonus" | "penalty" | None
    bp_candidates: Optional[Sequence[int]] = None  # list of candidate d100s, include rolled too

    # Extra context
    pushed: bool = False
    luck_spent: int = 0
    luck_after: Optional[int] = None
    notes: Optional[str] = None          # e.g. "Darkness: -20 applied"

    # Optional: show character sheet values
    base_value: Optional[int] = None     # pre-mod skill
    mod_total: Optional[int] = None      # total modifier applied to base to get skill_value

    # Campaign rules (critical range / fumble mode) and a footer note naming them
    rules: CheckRules = RAW_RULES
    context_note: Optional[str] = None   # e.g. "Masks · rules v2 (critical 01-05)"

    # Persistent roll records
    level_override: Optional[SuccessLevel] = None   # Luck-adjusted level (the rolled number stays shown)
    extra_lines: Sequence[str] = ()                 # required difficulty, Luck spent
    roll_id: Optional[int] = None
    # fork: the words in the viewer's language (keys of CHECK_WORDS); None: English, as upstream
    words: Optional[Mapping[str, str]] = None
    combined_lines: Sequence[str] = ()    # shared dice and both readings replace the single-target display
    effective: Optional[str] = None       # after Luck, keep the original dice in the breakdown


CHECK_WORDS = {"target": "Target", "hard": "Hard", "extreme": "Extreme", "base": "Base", "mod": "Mod", "bonus": "Bonus",
          "penalty": "Penalty", "dice": "Dice", "pushed": "Pushed", "luck_spent": "Luck Spent", "luck_now": "Luck Now",
          "notes": "Notes", "check_by": "Check by {actor}", "roll_no": "Roll #{id}"}


def build_check_embed_old(inp: CheckEmbedInput) -> discord.Embed:
    band = (BAND_LABELS[inp.level_override] if inp.level_override is not None
            else _success_band(inp.rolled, inp.skill_value, inp.rules))
    emoji = _emoji_for_band(band)
    color = _color_for_band(band)
    w = {**CHECK_WORDS, **(inp.words or {})}
    shown_band = w.get(band, band)

    extreme = inp.skill_value // 5
    hard = inp.skill_value // 2

    title = f"{emoji} {inp.skill_name_display} — {shown_band}"
    desc_lines = []

    # Big “roll vs target” line (old-style readability)
    # Big roll number as its own line
    if inp.effective:
        title += f" · {inp.effective}"
    else:
        desc_lines.append(f"## 🎲 `{inp.rolled:02d}`")
    desc_lines.append(f"**{w['target']}:** `{inp.skill_value}`")

    # Tier thresholds in one tight line
    desc_lines.append(f"**{w['hard']}:** `{hard}`   **{w['extreme']}:** `{extreme}`")

    # Optional base/mod display (keeps it readable, not spammy)
    if inp.base_value is not None or inp.mod_total is not None:
        desc_lines.append(
            f"**{w['base']}:** `{_fmt_int(inp.base_value)}`   **{w['mod']}:** `{_fmt_int(inp.mod_total)}`"
        )

    # Bonus/Penalty “candidate rolls” line (this is the part most newer embeds make ugly)
    if inp.bp_mode in ("bonus", "penalty") and inp.bp_dice > 0:
        mode = w["bonus"] if inp.bp_mode == "bonus" else w["penalty"]
        if inp.bp_candidates:
            # Example: [42, 12, 72] -> show and indicate chosen
            parts = []
            for r in inp.bp_candidates:
                if r == inp.rolled:
                    parts.append(f"`{r:02d}`*")
                else:
                    parts.append(f"`{r:02d}`")
            desc_lines.append(f"**{mode} {w['dice']} ({inp.bp_dice}):** " + " ".join(parts))
        else:
            desc_lines.append(f"**{mode} {w['dice']}:** `{inp.bp_dice}`")

    if inp.combined_lines:
        desc_lines = list(inp.combined_lines)

    # Pushed / luck lines (short)
    flags = []
    if inp.pushed:
        flags.append(f"**{w['pushed']}**")
    if inp.luck_spent > 0:
        if inp.luck_after is None:
            flags.append(f"**{w['luck_spent']}:** `{inp.luck_spent}`")
        else:
            flags.append(f"**{w['luck_spent']}:** `{inp.luck_spent}` → **{w['luck_now']}:** `{inp.luck_after}`")
    if flags:
        desc_lines.append(" • ".join(flags))

    if inp.notes:
        desc_lines.append(f"**{w['notes']}:** {inp.notes}")
    desc_lines.extend(inp.extra_lines)

    e = discord.Embed(title=title, description="\n".join(desc_lines), color=color)
    footer = w["check_by"].format(actor=inp.actor_name)
    if inp.context_note:
        footer += f" · {inp.context_note}"
    if inp.roll_id is not None:
        footer += " · " + w["roll_no"].format(id=inp.roll_id)
    e.set_footer(text=footer)
    return e
