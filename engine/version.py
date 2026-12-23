"""The bot's version: the checkout's Git revision, read from its files. Pure; no Discord, no settings."""
from __future__ import annotations

import re
from pathlib import Path


def bot_version(root: Path) -> str:
    """Resolve HEAD in a checkout, including a linked worktree, without invoking git."""
    git = root / ".git"
    try:
        if git.is_file():
            git = root / git.read_text().strip().removeprefix("gitdir: ")
        head = (git / "HEAD").read_text().strip()
        if head.startswith("ref: refs/"):
            ref = head[5:]
            if (git / "commondir").is_file():
                git = git / (git / "commondir").read_text().strip()
            if (git / ref).is_file():
                head = (git / ref).read_text().strip()
            else:
                with (git / "packed-refs").open(encoding="utf-8") as refs:
                    head = next((line.split()[0] for line in refs if line.rstrip().endswith(" " + ref)), "")
        if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", head):
            return head
    except (OSError, ValueError):
        pass
    return "unknown"
