"""Check the examples in both games against their own registered Discord commands."""
import re

import discord

from engine.text.i18n import LANGS, render


def help_check_guide(case, tree, keys, captions=None):
    for key in keys:
        for lang in LANGS:
            if lang == "both":
                continue
            group, last = None, None   # a list under a command names its options and subcommands on later lines
            text = render(key, lang, name="Ada", campaign="Masks", number=7, hero="Mica", investigator=13,
                          control="Roll", give=render("help_give", lang))
            for line in text.splitlines():
                for token in re.findall(r"`([^`]+)`", line):
                    if token.startswith("/"):
                        head, colon, options = token[1:].partition(":")
                        words = head.split()
                        if colon:
                            words, options = words[:-1], words[-1] + ":" + options
                        last = tree.get_command(words[0])
                        case.assertIsNotNone(last, token)
                        group = last if hasattr(last, "commands") else None
                        for word in words[1:]:
                            last = getattr(last, "get_command", lambda _: None)(word)
                            case.assertIsNotNone(last, token)
                        pairs = re.findall(r"([a-z_]+):(.*?)(?= [a-z_]+:|$)", options)
                    elif re.fullmatch(r"[a-z_]+:.*", token):
                        pairs = [token.split(":", 1)]
                    elif re.fullmatch(r"[a-z_]+", token):
                        case.assertIsNotNone(group and group.get_command(token), (token, line))
                        last = group.get_command(token)
                        continue
                    else:
                        continue
                    for option, value in pairs:
                        parameter = next((p for p in getattr(last, "parameters", ()) if p.display_name == option), None)
                        case.assertIsNotNone(parameter, (token, "is not an option of the command it follows", line))
                        if value and parameter.choices:
                            case.assertIn(value, [choice.name for choice in parameter.choices], (token, line))
                        elif value and parameter.type is discord.AppCommandOptionType.boolean:
                            case.assertIn(value, ("True", "False"), (token, line))
                        elif value and parameter.type is discord.AppCommandOptionType.integer:
                            case.assertRegex(value, r"^(-?\d+|[A-Z])$", (token, line))
                if captions is None:
                    continue
                for caption in re.findall(r"\*\*([^*]+)\*\*", line):
                    case.assertIn(caption.strip(), captions[lang], (lang, "is no control's caption", line))
