from __future__ import annotations

from typing import Dict, Mapping, Optional

from engine import launch
from engine.errors import ValidationError
from engine.text.i18n import Msg


def parse_adjust(raw: Mapping[str, str], current: Mapping[str, Optional[int]]) -> Dict[str, int]:
    """Turn Keeper input into absolute values: '7' sets, '+2' / '-3' change, blank keeps.

    Range checks against maxima happen in the service.
    """
    out: Dict[str, int] = {}
    for field, text in raw.items():
        text = (text or "").strip().replace(" ", "")
        if not text:
            continue
        sign = text[0] if text[0] in "+-" else ""
        digits = text[1:] if sign else text
        if not (digits.isascii() and digits.isdigit()) or len(digits) > launch.current().adjust_digits:
            raise ValidationError(Msg("adjust_invalid", field=field.upper()))
        n = int(digits)
        if sign:
            base = current.get(field)
            if base is None:
                raise ValidationError(Msg("resource_unknown_max", field=field.upper()))
            n = base + n if sign == "+" else base - n
        out[field] = n
    return out
