"""Read private JSON. Preserve paths to repeated keys and optionally conceal sensitive field names."""
import json


class _Object(list):
    """Keep repeated keys until we know the full path of their object."""


def _unpack(value, hidden, path="root", *, known=None):
    if isinstance(value, _Object):
        result = {}
        for index, (key, child) in enumerate(value):
            field = f"{path}[{index}]" if any(path == k or path.startswith(k + "[") for k in hidden) else f"{path}.{key}"
            if known is not None and not known(path, key):
                raise ValueError(f"{path}[{index}] — unknown field")
            if key in result:
                raise ValueError(f"{field} — duplicate JSON field")
            result[key] = _unpack(child, hidden, field, known=known)
        return result
    if isinstance(value, list):
        return [_unpack(child, hidden, f"{path}[{i}]", known=known) for i, child in enumerate(value)]
    return value


def load_error(path, problem):
    message = f"Cannot load {path} — {problem}"
    return SystemExit("".join(c if c.isprintable() else repr(c)[1:-1] for c in message))


def read_json(path, validate, *, hidden=(), known=None):
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_Object)
        return validate(_unpack(raw, hidden, known=known))
    except (OSError, ValueError, RecursionError) as exc:
        raise load_error(path, exc) from None
