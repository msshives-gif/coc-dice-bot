"""Combine detached slash declarations. No game context, callbacks or storage reads."""
from dataclasses import dataclass
from itertools import combinations
import logging
import re

from engine.discord.command_sets import MAX_CHARACTERS, command_size


log = logging.getLogger(__name__)
JOIN_OPTION = "character"
DESCRIPTIONS = {
    "help": "Show the guide for this channel's game.",
    "roll": "Roll numbered dice without saving a test.",
    "expr": "Dice and whole numbers joined by + or - (2d6+1). Use db for the damage bonus where available.",
    "rolls": "Look up your rolls in this channel's game.",
    "campaign": "Create, join or manage a campaign.",
    "cast": "Manage the campaign’s cast and encounters.",
    "gm": "Manage a campaign and its players.",
    "gm session": "Start a new session for this campaign.",
    "pdf import": "Attach a filled character PDF to make a new draft.",
    "gm pdf": "Get a private PDF of a cast member’s sheet.",
    "gm sheet": "Read a cast member’s sheet privately.",
    "gm test": "Make a concealed test.",
    "campaign create": "Create a campaign and become its GM.",
    "campaign info": "Show the campaign linked to this channel.",
    "campaign join": "Join a campaign with your character.",
    "campaign leave": "Leave a campaign.",
    "sheet": "Open or create a character sheet.",
    "answer": "Answer a contest in this channel's game.",
    "test": "Make a test in this channel's game.",
    "attack": "Make an attack in this channel's game.",
    "option campaign": "Choose a campaign.",
    "text": "What looked wrong? Up to 1,000 characters. One report per person every 20 s per game.",
    "option roll": "A roll number you can see in this channel.",
    "option sheet": "Choose a character sheet.",
    "test skill": "Choose a skill for this test.",
    "target": "Choose a target in this campaign.",
    "test target": "Enter the target's sheet number.",
    JOIN_OPTION: "Choose your character for this campaign.",
    "name": "Enter a name.",
    "link_channel": "Link this channel to the new campaign.",
    "guided": "Use guided creation.",
    "subject": "What are you testing?",
    "difficulty": "Choose a difficulty.",
    "advantage": "Enter the amount of advantage. For an on/off switch, use 1 or 0.",
    "disadvantage": "Enter the amount of disadvantage. For an on/off switch, use 1 or 0.",
    "weapon": "Choose a weapon.",
    "distance": "Choose the distance to your target.",
    "cover": "Choose the target's cover.",
    "reason": "What is the roll for?",
    "number": "Look up a roll by number.",
}


class MergeRefused(ValueError):
    def __init__(self, name, keys, reason):
        self.name, self.keys, self.reason = name, tuple(sorted(keys)), reason
        super().__init__(f"/{name} ({', '.join(self.keys)}): {reason}")


@dataclass
class Leaf:
    # Both tables are indexed by published spelling and then by game.
    # Only the latter includes games that accept the spelling as an alias.
    declared: dict[str, dict[str, str]]
    accepted: dict[str, dict[str, str]]
    own: dict[str, dict]
    switches: set[str]


@dataclass
class Layout:
    root: dict
    leaves: dict[str, Leaf]
    missing: set[str]


def _join_facts(node):
    # The character is the sole required argument. Each game owns its spelling.
    own, = (option["name"] for option in node["options"] if option.get("required"))
    return {"published_as": {own: JOIN_OPTION}}


def register_join(commands, tree):
    campaign = commands.roots.get("campaign")
    if campaign and (join := campaign.get_command("join")):
        join.extras["merge"] = _join_facts(join.to_dict(tree))


def shared_join(client, enabled):
    # A second enabled game need not offer campaigns itself.
    return sum(key in client.started or key in client.failed for key in enabled) > 1


def join_text(interaction, text):
    """Use the published character option without renaming the campaign option."""
    client = getattr(interaction, "client", None)
    enabled = getattr(client, "server_games", {}).get(str(getattr(interaction, "guild_id", None)), ())
    if enabled and shared_join(client, enabled):
        return re.sub(r"/campaign join (?!campaign:)[a-z_]+:", f"/campaign join {JOIN_OPTION}:", text)
    return text


def snapshot(client, key, only=None):
    """Persist only the public declarations and the facts needed to merge them."""
    commands = client.game_commands[key].roots
    if only is not None:
        commands = {only: commands[only]} if only in commands else {}
    facts = {}
    roots = []
    for name, command in sorted(commands.items()):
        roots.append(command.to_dict(client.tree))
        for leaf in command.walk_commands() if hasattr(command, "walk_commands") else (command,):
            if merge := leaf.extras.get("merge"):
                facts[leaf.qualified_name] = merge
    return dict(roots=roots, title=client.titles[key], facts=facts)


def _retained(roots, retired):
    """Project failed games without editing the last confirmed declarations."""
    for root in roots:
        children = root.get("options", ())
        kept = [o for o in children if o["type"] not in (1, 2) or (root["name"], o["name"]) not in retired]
        if len(kept) == len(children):
            yield root
        elif kept:
            yield dict(root, options=kept)


def declarations(client, keys, only=None):
    """Failed games retain their last confirmed roots, including older list-only snapshots."""
    result = {}
    for key in sorted(keys):
        if key in client.started:
            result[key] = snapshot(client, key, only)
        elif key in client.failed and (saved := client.known_roots.get(key)):
            if isinstance(saved, list):
                saved = dict(title=client.titles.get(key, key), roots=saved)
            if retired := client.retired_children.get(key):
                saved = dict(saved, roots=list(_retained(saved["roots"], retired)))
            result[key] = saved
    return sources(result)


def sources(games):
    """Group the games' own declarations by root name, in stable game order."""
    grouped = {}
    for key, game in sorted(games.items()):
        for root in game["roots"]:
            grouped.setdefault(root["name"], {})[key] = (game["title"], root, game.get("facts", {}))
    return grouped


def _localised(node):
    return any(k.endswith("_localizations") for k in node) or any(
        _localised(c) for field in ("options", "choices") for c in node.get(field, ()))


def _cut(line):
    if len(line) <= 100:
        return line
    return (line[:100].rpartition(" ")[0] or line[:99]).rstrip() + "…"


class _Merge:
    def __init__(self, name, games):
        self.name = name
        self.games = dict(sorted(games.items()))
        self.leaves = {}
        self.missing = set()

    def refuse(self, reason):
        raise MergeRefused(self.name, self.games, reason)

    def check(self, count, label, limit, minimum=0):
        if count > limit:
            self.refuse(f"it would need {count} {label} and Discord allows {limit}")
        if count < minimum:
            self.refuse(f"it has {count} {label} and Discord requires at least {minimum}")

    def validate(self, node, choice=False):
        self.check(len(node["name"]), "choice name characters" if choice else "name characters",
                   100 if choice else 32, 1)
        if choice:
            if isinstance(node["value"], str):
                self.check(len(node["value"]), "choice value characters", 100)
            return
        self.check(len(node["description"]), "description characters", 100, 1)
        children = node.get("options", [])
        group = children and children[0]["type"] in (1, 2)
        self.check(len(children), "subcommands" if group else "options", 25)
        self.check(len(node.get("choices", ())), "choices", 25)
        for child in children:
            self.validate(child)
        for item in node.get("choices", ()):
            self.validate(item, True)

    def description(self, name, nodes, *, leaf=None, path=None):
        descriptions = {n["description"] for n in nodes.values()}
        if len(descriptions) == 1:
            line = next(iter(descriptions))
        else:
            field = "option " + name if leaf and name in ("sheet", "campaign", "roll") else name
            if field not in DESCRIPTIONS:
                self.missing.add(field)
            line = DESCRIPTIONS.get(field, "Depends on this channel's game." if leaf
                                    else "Works in this channel's game.")
        if leaf and len(nodes) < len(leaf):
            prefix = ", ".join(self.games[k][0] for k in nodes) + ": "
            if len(nodes) == 1:
                if line == "…" and path:
                    line = DESCRIPTIONS.get(f"{path} {name}", f"Enter {name.replace('_', ' ')}.")
                return _cut(prefix + line)
            if len(prefix + line) <= 100:
                return prefix + line
        return line

    def option(self, path, name, nodes, leaf):
        items = list(nodes.values())
        out = dict(items[0], name=name, description=self.description(name, nodes, leaf=leaf, path=path),
                   required=len(nodes) == len(leaf) and all(n.get("required") for n in items))
        types = {n["type"] for n in items}
        if len(types) > 1 and types != {4, 5}:
            self.refuse(f"{name} has incompatible types")
        if any(n.get("channel_types") != out.get("channel_types") for n in items):
            self.refuse(f"{name} has different channel types")
        if any(n.get("autocomplete") or n.get("choices") != out.get("choices") for n in items):
            out.pop("choices", None)
            out["autocomplete"] = True
        for bound in ("min_value", "max_value", "min_length", "max_length"):
            values = [n.get(bound) for n in items if types != {4, 5} or n["type"] == 4]
            if None in values:
                out.pop(bound, None)
            else:
                out[bound] = (min if bound.startswith("min") else max)(values)
        if types == {4, 5}:
            out.update(type=4, min_value=0)
        return out

    def options(self, path, nodes):
        declared, grouped, aliases = {}, {}, []
        for key, node in nodes.items():
            facts = self.games[key][2].get(path, {}) if len(nodes) > 1 or path == "campaign join" else {}
            if path == "campaign join" and "published_as" not in facts:
                # A failed game's last confirmed declaration can predate the rename.
                facts = _join_facts(node)
            for item in node.get("options", []):
                own = item["name"]
                name = facts.get("published_as", {}).get(own, own)
                if key in declared.setdefault(name, {}):
                    self.refuse(f"{name} would hide a separate option")
                declared[name][key] = own
                grouped.setdefault(name, {})[key] = item
                for alias in facts.get("accepts", {}).get(own, ()):
                    aliases.append((alias, key, own))
        accepted = {n: dict(by_game) for n, by_game in declared.items()}
        for name, key, own in aliases:
            if name in accepted and accepted[name].setdefault(key, own) != own:
                self.refuse(f"{name} would hide a separate option")
        options = [self.option(path, n, group, nodes) for n, group in grouped.items()]
        if path == "campaign join":
            # Even identical native descriptions may refer to the old spelling.
            for option in options:
                if option["name"] == JOIN_OPTION:
                    option["description"] = DESCRIPTIONS[JOIN_OPTION]
        switches = {n for n, group in grouped.items() if {p["type"] for p in group.values()} == {4, 5}}
        self.leaves[path] = Leaf(declared, accepted, nodes, switches)
        if path == "campaign create" and len(nodes) > 1:
            if "game" in grouped:
                self.refuse("game is reserved for selecting a campaign's game")
            options.append(dict(name="game", type=3, required=False,
                                description="Choose the campaign's game. Leave blank to use this channel's game.",
                                choices=[dict(name=self.games[k][0], value=k) for k in nodes]))
        return sorted(options, key=lambda o: not o["required"])

    def command(self, path, nodes):
        first = next(iter(nodes.values()))
        if any(n["type"] != first["type"] for n in nodes.values()):
            self.refuse("the subcommand layouts differ")
        groups = {any(o["type"] in (1, 2) for o in n.get("options", ())) for n in nodes.values()}
        if len(groups) > 1:
            self.refuse("a command and a group have the same name")
        if True in groups:
            children = {}
            for key, node in nodes.items():
                for sub in node["options"]:
                    if sub["type"] not in (1, 2):
                        self.refuse("options and subcommands cannot be mixed")
                    children.setdefault(sub["name"], {})[key] = sub
            options = [self.command(path + " " + n, group) for n, group in children.items()]
        else:
            options = self.options(path, nodes)
        if len(nodes) == 1:
            return dict(first, description=self.description(path, nodes, leaf=self.games), options=options)
        return dict(first, description=self.description(path, nodes), options=options)

    def build(self):
        roots = {k: root for k, (_, root, _) in self.games.items()}
        first = next(iter(roots.values()))
        for root in roots.values():
            if root["name"] != self.name or root["type"] != 1:
                self.refuse("only matching slash commands can be shared")
            if _localised(root):
                self.refuse("localised commands cannot be shared")
            for field in ("default_member_permissions", "nsfw", "dm_permission", "contexts", "integration_types"):
                if root.get(field) != first.get(field):
                    self.refuse(f"the games have different {field} settings")
        root = self.command(self.name, roots)
        self.validate(root)
        self.check(command_size(root), "characters", MAX_CHARACTERS)
        return Layout(root, self.leaves, self.missing)


def merge(name, games):
    """Each game supplies (title, own root payload, merge facts by qualified path)."""
    return _Merge(name, games).build()


def preflight(client):
    # Every server subset projects onto a subset of each name's owners. Try
    # those subsets once, even when several server combinations give the same one.
    missing = set()
    for name, games in sources({k: snapshot(client, k) for k in client.started}).items():
        for count in range(2, len(games) + 1):
            for keys in combinations(games, count):
                try:
                    missing.update(merge(name, {k: games[k] for k in keys}).missing)
                except MergeRefused as exc:
                    log.debug("Cannot share %s", exc)
    for field in sorted(missing):
        log.warning("Missing shared description for %s", field)
