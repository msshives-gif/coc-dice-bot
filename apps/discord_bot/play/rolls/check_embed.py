"""The ordinary check's card: the engine's Display (engine/table/records.py), drawn by engine/discord/cards.py."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Optional, Sequence

from cocbot.mechanics.checks import RAW_RULES, CheckRules, SuccessLevel, success_level
from cocbot.rolls.rules import EXTREME, HARD, threshold
from engine.table.records import Display, Footer


BAND_LABELS = {
    SuccessLevel.CRITICAL: "CRITICAL SUCCESS",
    SuccessLevel.EXTREME: "EXTREME SUCCESS",
    SuccessLevel.HARD: "HARD SUCCESS",
    SuccessLevel.SUCCESS: "SUCCESS",
    SuccessLevel.FAIL: "FAILURE",
    SuccessLevel.FUMBLE: "FUMBLE",
}

# The tone of each result (Discord's gold, orange, green, red and dark red), and of an answered opposed roll.
GOLD, ORANGE, GREEN, RED, DARK_RED, LIGHT_GREY = 0xF1C40F, 0xE67E22, 0x2ECC71, 0xE74C3C, 0x992D22, 0x979C9F
_LOOK = {
    "CRITICAL SUCCESS": ("✨", GOLD),
    "EXTREME SUCCESS": ("🔥", ORANGE),
    "HARD SUCCESS": ("✅", GREEN),
    "SUCCESS": ("✅", GREEN),
    "FAILURE": ("❌", RED),
    "FUMBLE": ("💥", DARK_RED),
}


@dataclass(frozen=True)
class CheckEmbedInput:
    # Identity
    actor_name: str                      # e.g. "Jason"
    skill_name_display: str              # e.g. "Spot Hidden"
    skill_value: int                     # final target number (after mods)

    # Roll core
    rolled: int                          # the final/selected d100 result (after B/P selection)

    # Bonus/Penalty handling
    bp_dice: int = 0                     # absolute count
    bp_mode: Optional[str] = None        # "bonus" | "penalty" | None
    bp_candidates: Optional[Sequence[int]] = None  # list of candidate d100s, include rolled too

    # Optional: show character sheet values
    base_value: Optional[int] = None     # pre-mod skill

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
               "penalty": "Penalty", "dice": "Dice", "check_by": "Check by {actor}"}


def check_card(inp: CheckEmbedInput) -> Display:
    """The result heading with its band, the roll against its target, Hard and Extreme, the base, the bonus or
    penalty dice, then ``extra_lines``; the footer names the roller and the context, and the engine adds the number."""
    level = inp.level_override if inp.level_override is not None else success_level(inp.rolled, inp.skill_value,
                                                                                  inp.rules)
    band = BAND_LABELS[level]
    emoji, colour = _LOOK[band]
    w = {**CHECK_WORDS, **(inp.words or {})}

    title = f"{emoji} {inp.skill_name_display} — {w.get(band, band)}"
    lines = []
    if inp.effective:                   # after Luck the title carries both numbers
        title += f" · {inp.effective}"
    else:
        lines.append(f"## 🎲 `{inp.rolled:02d}`")
    lines.append(f"**{w['target']}:** `{inp.skill_value}`")
    lines.append(f"**{w['hard']}:** `{threshold(inp.skill_value, HARD)}`   "
                 f"**{w['extreme']}:** `{threshold(inp.skill_value, EXTREME)}`")
    if inp.base_value is not None:      # the modifier always shows a dash
        lines.append(f"**{w['base']}:** `{inp.base_value}`   **{w['mod']}:** `—`")
    if inp.bp_mode in ("bonus", "penalty") and inp.bp_dice > 0:
        mode = w["bonus"] if inp.bp_mode == "bonus" else w["penalty"]
        if inp.bp_candidates:           # every die, the one kept starred
            shown = " ".join(f"`{r:02d}`*" if r == inp.rolled else f"`{r:02d}`" for r in inp.bp_candidates)
            lines.append(f"**{mode} {w['dice']} ({inp.bp_dice}):** " + shown)
        else:
            lines.append(f"**{mode} {w['dice']}:** `{inp.bp_dice}`")
    if inp.combined_lines:
        lines = list(inp.combined_lines)
    lines.extend(inp.extra_lines)
    footer = Footer(actor=w["check_by"].format(actor=inp.actor_name), context=inp.context_note or "",
                    number=inp.roll_id)
    return Display(title, colour, tuple(lines), (), footer)
