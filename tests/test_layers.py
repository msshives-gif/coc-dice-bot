"""The only dependencies on the Discord layer that may remain. Remove entries as they move."""
from collections import Counter
from pathlib import Path

from tools.imports import Index, boundary

ALLOWED = Counter([
    ("cocbot.ui.check_embed_old", "", "discord", "discord", "discord"),
    ("cocbot.ui.sheet_embed", "", "discord", "discord", "discord"),
    ("cocbot.combat_skill", "switched", "apps.discord_bot.main", "specialization_title", "specialization_title"),
    ("cocbot.combat_skill", "_name", "apps.discord_bot.improvement_views", "skill_name", "skill_name"),
])


def test_cocbot_dependencies():
    root = Path(__file__).resolve().parents[1]
    index = Index(root, ("cocbot",), include=lambda text: b"apps" in text or b"discord" in text)
    found = Counter((e.source, e.scope, e.target, bound, origin.split("::")[-1])
                    for e in index.edges if boundary(e) for bound, origin in e.names.items())
    assert found == ALLOWED, f"new imports {found - ALLOWED}, remove exemptions {ALLOWED - found}"
