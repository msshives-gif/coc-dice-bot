"""Fit text into posts and choose a language for lines containing English-only data."""
from __future__ import annotations

import re
from typing import List, Optional, Sequence

from engine import launch
from engine.text.i18n import render
from engine.text.limits import MESSAGE, timestamp_boundary


def table_notes(*cases):
    """Render the applicable manual steps once, in display order, using the game's catalogue."""
    return tuple(dict.fromkeys(render(key, **(args[0] if args else {}))
                               for applies, key, *args in cases if applies))


def changes(before, after, label):
    """Show every value being confirmed, including the ones a rule leaves in place."""
    return "\n".join(f"{label(key)} · {before[key]} → {value}" for key, value in after.items())


def split_message(text: str, limit: int = MESSAGE) -> List[str]:
    """The parts to send for ``text``, each at most ``limit`` characters, split at line ends (a
    single longer line is split inside it). Keep blank lines within a part, but skip parts
    Discord cannot send because they contain only whitespace."""
    parts: List[str] = []
    current: Optional[str] = None
    for line in text.split("\n"):
        split = False
        while len(line) > limit:
            if current is not None:
                parts.append(current)
                current = None
            end = timestamp_boundary(line, limit) or limit
            parts.append(line[:end])
            line, split = line[end:], True
        if split and not line:
            continue
        if current is None:
            current = line
        elif len(current) + 1 + len(line) <= limit:
            current += "\n" + line
        else:
            parts.append(current)
            current = line
    if current is not None:
        parts.append(current)
    return [part for part in parts if part.strip()]


def data_lang(lang: str) -> str:
    """The language for a line that carries English-only data (a game's list entries): bilingual mode
    shows such a line once, in English, instead of the same data twice."""
    return "en" if lang == "both" else lang


def split_groups(head: Sequence[str], groups: Sequence[Sequence[str]], tail: Sequence[str] = (),
                 limit: int = MESSAGE) -> List[str]:
    """Lines in messages of at most ``limit`` characters that break only between groups (one group per
    talent: its heading line, then its part lines), so no message starts with a part line whose heading is in the
    previous one. A group too long for one message is split at its line ends, its heading repeated at the start of
    each further message. Nothing is dropped (a single line longer than the limit is cut as ``split_message`` cuts)."""
    messages: List[str] = []
    current: List[str] = list(head)

    def size(lines: Sequence[str]) -> int:
        return len("\n".join(lines))

    def flush() -> None:
        nonlocal current
        if current:
            messages.extend(split_message("\n".join(current), limit))
        current = []

    for group in groups:
        group = list(group)
        if current and size(current + group) > limit:
            flush()
        if size(current + group) <= limit:
            current += group
            continue
        heading = group[0]          # too long for one message: split it, the heading starts each message
        for line in group:
            if current and size(current + [line]) > limit:
                flush()
                if line is not heading:
                    current = [heading]
            current.append(line)
    for line in tail:
        if current and size(current + [line]) > limit:
            flush()
        current.append(line)
    flush()
    return messages


_MARKDOWN = re.compile(r"([\\*_~`|])")


def escape_mentions(text: str) -> str:
    """Break Discord tags, including roles, channels and broadcast mentions."""
    text = re.sub(r"<([@#])(?!\u200b)", lambda m: m[0] + "\u200b", text)
    return re.sub(r"@(everyone|here)\b", lambda m: "@\u200b" + m[1], text)


def escape_typed(text: str) -> str:
    """Display typed text without letting it supply formatting or a user tag."""
    text = escape_markdown(escape_mentions(text))
    return re.sub(r"\[(?=[^\]\n]*\]\()", r"\\[", text)


def escape_lines(text: str) -> str:
    """Keep typed headings, quotes and list markers literal, including on continuation lines."""
    text = re.sub(r"(?m)^([ \t]*)(?=#{1,3}\s|>+|-#?\s|\+\s)", r"\1\\", escape_typed(text))
    return re.sub(r"(?m)^([ \t]*\d+)([.)])(?=\s)", r"\1\\\2", text)


def label_name(name: str) -> str:
    """Discord labels are literal. Apply only the game's tag protection."""
    return escape_mentions(name) if launch.current().texts.escape_names else name


def display_name(name: str, *, markdown=False) -> str:
    """Render a raw name once. Preserve each existing screen's formatting until a game opts in."""
    if launch.current().texts.escape_names:
        return escape_typed(name)
    return escape_markdown(name) if markdown else name


def escape_markdown(text: str) -> str:
    """A typed reason shown as it was typed (Discord markdown characters escaped)."""
    return _MARKDOWN.sub(r"\\\1", text)
