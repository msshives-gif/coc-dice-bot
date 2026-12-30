"""Read private JSON. Preserve paths to repeated keys and optionally conceal sensitive field names."""
import json
import re


class _Object(list):
    """Keep repeated keys until we know the full path of their object."""


def _unpack(value, hidden, path="root", *, known=None, optional=()):
    if isinstance(value, _Object):
        result = {}
        indexed = any(path == k or path.startswith(k + "[") or
                      "[]" in k and re.sub(r"\[\d+\]", "[]", path) == k for k in hidden)
        for index, (key, child) in enumerate(value):
            field = f"{path}[{index}]" if indexed else f"{path}.{key}"
            if known is not None and not known(path, key):
                raise ValueError(f"{path}[{index}] — unknown field")
            try:
                if key in result:
                    raise ValueError(f"{field} — duplicate JSON field")
                result[key] = _unpack(child, hidden, field, known=known, optional=optional)
            except ValueError:
                if field not in optional:
                    raise
                # Let the caller disable this optional feature while validating the rest strictly.
                result[key] = None
        return result
    if isinstance(value, list):
        return [_unpack(child, hidden, f"{path}[{i}]", known=known) for i, child in enumerate(value)]
    return value


def load_error(path, problem):
    message = f"Cannot load {path} — {problem}"
    return SystemExit("".join(c if c.isprintable() else repr(c)[1:-1] for c in message))


def read_json(path, validate, *, hidden=(), known=None, optional=()):
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_Object)
        return validate(_unpack(raw, hidden, known=known, optional=optional))
    except (OSError, ValueError, RecursionError) as exc:
        raise load_error(path, exc) from None


def require(valid, field, problem):
    if not valid:
        raise ValueError(f"{field} — {problem}")


def fields(row, allowed, path, *, required=(), indexed=False):
    """Check mandatory members first. For sensitive keys report only their position."""
    require(isinstance(row, dict), path, "expected an object")
    for key in required:
        require(key in row, f"{path}.{key}", "missing field")
    if indexed:
        for i, key in enumerate(row):
            require(key in allowed, f"{path}[{i}]", "unknown field")
    else:
        for key in row:
            require(key in allowed, f"{path}.{key}", "unknown field")


def text(value, field, limit=200, *, forbidden="", problem=None):
    require(isinstance(value, str) and 0 < len(value) <= limit and value == value.strip()
            and value.isprintable() and not any(c in value for c in forbidden), field,
            problem or f"expected a single trimmed line (1–{limit} characters)")
    return value


def integer(value, field, minimum=None, maximum=None):
    problem = "expected an integer"
    if minimum is not None and maximum is not None:
        problem += f" from {minimum} to {maximum}"
    elif minimum is not None:
        problem += f" >= {minimum}"
    elif maximum is not None:
        problem += f" <= {maximum}"
    require(type(value) is int and (minimum is None or value >= minimum)
            and (maximum is None or value <= maximum), field, problem)
    return value


def boolean(value, field):
    require(type(value) is bool, field, "expected true or false")
    return value


def entries(value, field, cap=None, empty=False, *, problem="expected a list with entries"):
    require(isinstance(value, list) and (empty or value), field, problem)
    if cap:
        require(len(value) <= cap, field, f"at most {cap} choices")
    return value


def unique(names, name, field, problem=None):
    folded = name.casefold()
    require(folded not in names, field, problem or f"duplicate {name}")
    names.add(folded)


def member(value, choices):
    """Whether a value read from JSON is one of the choices. A list or an object never is (it cannot be hashed)."""
    return not isinstance(value, (list, dict)) and value in choices


def reference(value, choices, field, problem):
    require(isinstance(value, str) and value in choices, field, problem)
    return value


class InstalledContent:
    """One catalogue per installation. Publish it only after all startup checks pass."""
    def __init__(self, setting_name, default, missing, *, default_problem=None):
        self.setting_name, self.default, self.missing = setting_name, default, missing
        self.default_problem = default_problem
        self._data = None

    def path(self, settings):
        # Reading a fixture with read_json must not select an installation or load settings.
        from engine.config import checked_input_path, setting
        override = setting(self.setting_name).strip()
        path = settings.DATA_DIR / (override or self.default)
        try:
            return checked_input_path(path, self.setting_name)
        except SystemExit:
            if override or not self.default_problem:
                raise
            raise load_error(path, self.default_problem) from None

    def get(self):
        if self._data is None:
            raise RuntimeError(self.missing)
        return self._data

    def install(self, data):
        self._data = data
        return data


def check_saved(conn, path, query, choices, problem):
    """The game supplies a one-column query and decides which saved names may appear in errors."""
    for value, in conn.execute(query):
        if value not in choices:
            raise load_error(path, problem.format(value=value))
