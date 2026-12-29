"""One-shot PDF helper. No game imports, bot settings, filesystem data or logging in the protocol."""
from io import BytesIO
import json
import re
import sys


def _limit(memory):
    if sys.platform == "win32":
        # Assign this process before receiving any input. The handle lives until exit.
        import ctypes as c
        from ctypes import wintypes as win

        class Basic(c.Structure):
            _fields_ = [("times", c.c_int64 * 2), ("flags", win.DWORD),
                        ("working_set", c.c_size_t * 2), ("active", win.DWORD),
                        ("affinity", c.c_size_t), ("priority", win.DWORD), ("scheduling", win.DWORD)]

        class Extended(c.Structure):
            _fields_ = [("basic", Basic), ("io", c.c_uint64 * 6), ("process_memory", c.c_size_t),
                        ("other_limits", c.c_size_t * 3)]

        kernel = c.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.restype = win.HANDLE
        kernel.GetCurrentProcess.restype = win.HANDLE
        job = win.HANDLE(kernel.CreateJobObjectW(None, None))
        info = Extended()
        info.basic.flags = 0x100  # JOB_OBJECT_LIMIT_PROCESS_MEMORY
        info.process_memory = memory
        if not (job and kernel.SetInformationJobObject(job, 9, c.byref(info), c.sizeof(info))
                and kernel.AssignProcessToJobObject(job, win.HANDLE(kernel.GetCurrentProcess()))):
            raise c.WinError(c.get_last_error())
    elif sys.platform.startswith("linux"):
        import resource
        _, hard = resource.getrlimit(resource.RLIMIT_AS)
        cap = memory if hard == resource.RLIM_INFINITY else min(memory, hard)
        resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    else:
        raise OSError("No PDF process limit on this platform")


class Refused(Exception):
    """Only fixed reasons and names from the expected map can leave the worker."""


def _preflight(data, limits):
    objects = limits["objects"]
    # Conservative early rejection. Raw tokens alone are not the resource boundary.
    if (data.count(b"endobj") > objects or len(re.findall(rb"\bobj\b", data)) > objects
            or len(re.findall(rb"\bstream\b", data)) > limits["streams"] or data.count(b"endstream") > limits["streams"]
            or data.count(b"/ObjStm") > limits["object_streams"]):
        raise Refused("complex")


def _qualify(document):
    """Expose named children as ordinary fields for validation and appearance generation.

    A name-only container cannot supply inherited values or flags. Temporarily using full
    names also prevents an unqualified key from writing to a child with the same suffix.
    """
    from pypdf.generic import ArrayObject, NameObject, TextStringObject

    form = document.root_object["/AcroForm"]
    original = form["/Fields"]
    flat, saved, seen = ArrayObject(), [], set()
    for ref in original:
        root = ref.get_object()
        name = root.get("/T")
        if not name or "." in name or name in seen or "/Parent" in root:
            raise Refused("unexpected field structure")
        seen.add(name)
        if "/Kids" not in root or "/FT" in root:
            flat.append(ref)
            continue
        if set(root) != {"/Kids", "/T"} or not root["/Kids"]:
            raise Refused("unexpected field structure")
        for item in root["/Kids"]:
            child = item.get_object()
            leaf = child.get("/T")
            if (not leaf or "." in leaf or "/Kids" in child or child.get("/Subtype") != "/Widget"
                    or "/Parent" not in child or child["/Parent"] is not root):
                raise Refused("unexpected field structure")
            saved.append((child, leaf, child.pop("/Parent")))
            child[NameObject("/T")] = TextStringObject(f"{name}.{leaf}")
            flat.append(item)
    form[NameObject("/Fields")] = flat

    def restore():
        form[NameObject("/Fields")] = original
        for child, leaf, parent in saved:
            child[NameObject("/T")] = leaf
            child[NameObject("/Parent")] = parent

    return restore


def _widgets(document):
    for page in document.pages:
        for ref in page.get("/Annots", ()):
            widget = ref.get_object()
            if widget.get("/Subtype") == "/Widget":
                parent = widget["/Parent"] if "/Parent" in widget else widget
                yield widget.get("/T") or parent.get("/T"), widget


TYPES = {"text": "/Tx", "check": "/Btn", "omit_text": "/Tx", "omit_check": "/Btn",
         "radio": "/Btn", "group": "/Btn", "list": "/Ch", "text_group": "/Tx"}
GROUPS = ("group", "text_group", "radio")


def _on(widget):
    states = set(widget["/AP"]["/N"]) - {"/Off"}
    if len(states) != 1:
        raise Refused("wrong")
    return states.pop()


def _radio(root, allowed, name):
    """One named state per child, consistently selected by the parent and appearances."""
    value = root.get("/V", "/Off")
    flags = root.get("/Ff", 0)
    invalid = 1 | 65536 | (1 << 25)  # Read-only, push button, radios in unison.
    if flags & invalid or len(allowed) < 2:
        raise Refused("wrong", name)
    if value != "/Off" and value not in allowed:
        raise Refused("value", name)
    seen = set()
    for ref in root["/Kids"]:
        child = ref.get_object()
        bits = child.get("/Ff", flags)
        if (bits & invalid or not bits & 32768 or child.get("/FT", "/Btn") != "/Btn"
                or any(k in child for k in ("/V", "/DV", "/RV", "/Kids"))):
            raise Refused("wrong", name)
        on = _on(child)
        if on in seen or "/Off" not in child["/AP"]["/N"]:
            raise Refused("wrong", name)
        seen.add(on)
        if child.get("/AS", "/Off") != (on if value == on else "/Off"):
            raise Refused("value", name)
    if value != "/Off" and value not in seen:
        raise Refused("value", name)
    if seen != set(allowed):
        raise Refused("wrong", name)
    return "" if value == "/Off" else value


def _check_structure(reader, kinds, fields, widgets, blank, presets):
    # get_fields can hide duplicate names, child overrides and rich text.
    form = reader.root_object["/AcroForm"]
    roots = [ref.get_object() for ref in form["/Fields"]]
    if "/XFA" in form or set(fields) != set(kinds) or len(roots) != len(kinds):
        raise Refused("unexpected fields or widgets")
    expected = []
    for root in roots:
        if kinds.get(root.get("/T")) in GROUPS:
            children = [ref.get_object() for ref in root["/Kids"]]
            if not children or any("/T" in w or w["/Parent"] is not root for w in children):
                raise Refused("unexpected field structure")
            expected.extend(children)
        else:
            expected.append(root)
    if len(expected) != len(widgets) or {id(w) for w in expected} != {id(w) for _, w in widgets}:
        raise Refused("unexpected fields or widgets")
    for widget in roots:
        kind = kinds.get(widget.get("/T"))
        if ("/Kids" in widget and kind not in GROUPS or "/Parent" in widget or not kind
                or widget.get("/FT") != TYPES[kind]):
            raise Refused("unexpected field structure")
        if blank and kind in ("text", "check", "radio"):
            empty = "" if kind == "text" else "/Off"
            if widget["/T"] in presets:
                preset = _on(widget) if kind == "check" else presets[widget["/T"]]
                if "/V" not in widget or widget["/V"] != preset:
                    raise Refused("nonblank /V")
                if "/DV" in widget and widget["/DV"] not in (preset, empty):
                    raise Refused("nonblank /DV")
                if "/RV" in widget and widget["/RV"] != "":
                    raise Refused("nonblank /RV")
            else:
                for key in ("/V", "/DV", "/RV"):
                    if key in widget and widget[key] != ("" if key == "/RV" else empty):
                        raise Refused("nonblank " + key)


def _positions(reader):
    """Page and centre in points from the top left of an unrotated crop box."""
    positions = {}
    for number, page in enumerate(reader.pages, 1):
        if page.rotation:
            raise Refused("rotated page")
        crop = page.cropbox
        for ref in page.get("/Annots", ()):
            widget = ref.get_object()
            if widget.get("/Subtype") == "/Widget" and "/T" in widget:
                left, bottom, right, top = map(float, widget["/Rect"])
                positions[widget["/T"]] = [number, (left + right) / 2 - float(crop.left),
                                            float(crop.top) - (top + bottom) / 2]
    return positions


def _occupied(root, kind):
    # Report presence only. Grouped controls cannot safely supply record values.
    for widget in (root, *(ref.get_object() for ref in root.get("/Kids", ()))):
        if kind in ("group", "omit_check"):
            if any(widget.get(key) not in (None, "", "/Off") for key in ("/V", "/AS")):
                return True
        elif any(widget.get(key) not in (None, "") for key in ("/V", "/RV")):
            return True
    return False


def _fields(data, kinds, limits, *, blank=False, positions=False):
    objects = limits["objects"]
    from pypdf import PdfReader  # optional
    reader = PdfReader(BytesIO(data), xref_stream_maximum_entries=objects,
                       xref_rebuild_maximum_entries=objects)
    if reader.is_encrypted:
        raise Refused("encrypted")
    if (sum(map(len, reader.xref.values())) + len(reader.xref_objStm) > objects
            or len({stream for stream, _ in reader.xref_objStm.values()}) > limits["object_streams"]):
        raise Refused("complex")
    if limits.get("nested", False):
        _qualify(reader)
    fields = reader.get_fields() or {}
    widgets = list(_widgets(reader))
    if not fields or not widgets:
        raise Refused("flat")
    pattern = limits["extra"]
    if pattern and any(re.fullmatch(pattern, name) and name not in kinds for name in fields):
        raise Refused("rows")
    if limits["exact"] and set(fields) != set(kinds):
        if limits["other"] and set(fields) == set(limits["other"]):
            raise Refused("other")
        raise Refused("wrong")
    boxes = dict(widgets)
    out = {}
    for name, kind in kinds.items():
        field = fields.get(name)
        if not field or name not in boxes or field.get("/FT") != TYPES[kind]:
            raise Refused("wrong", name)
        if kind not in ("text", "check"):
            continue
        widget = boxes[name]
        mask = 1 if kind == "text" else 1 | 32768 | 65536
        if field.get("/Ff", 0) & mask or widget.get("/Ff", 0) & mask:
            raise Refused("wrong", name)
    # An incompatible edition takes priority over a bad value anywhere on the form.
    presets = dict(limits["presets"])
    radios = dict(limits["radios"])
    if blank or limits["exact"] or radios:
        _check_structure(reader, kinds, fields, widgets, blank, presets)
    for name, kind in kinds.items():
        if kind == "radio":
            out[name] = _radio(boxes[name]["/Parent"], radios.get(name, ()), name)
            continue
        if kind not in ("text", "check"):
            continue
        field, widget = fields[name], boxes[name]
        if kind == "check":
            on = _on(widget)
            value = field.get("/V", widget.get("/AS", "/Off"))
            if (value not in (on, "/Off") or widget.get("/AS", value) != value
                    or blank and (value == on) != presets.get(name, False)):
                raise Refused("value", name)
            out[name] = value == on
        else:
            value = field.get("/V", "")
            if not isinstance(value, str) or len(value) > limits["length"] or "\x00" in value:
                raise Refused("value", name)
            out[name] = value.replace("\r\n", "\n").replace("\r", "\n")
    if positions:
        return _positions(reader)
    if not blank and limits["report_groups"]:
        for name, kind in kinds.items():
            if kind in ("group", "text_group", "omit_text", "omit_check"):
                root = boxes[name]["/Parent"] if kind in GROUPS else boxes[name]
                if _occupied(root, kind):
                    out[name] = True
    return out


def _check_fit(widget, text, length):
    """Conservative print check at a seven-point floor. Keep the entire editable value."""
    x, y, right, top = map(float, widget["/Rect"])
    width, height = abs(right - x) - 4, abs(top - y) - 2
    if not text.isascii() or len(text) > widget.get("/MaxLen", length):
        return False
    # A whole em per character, allowing for wide capitals. Flag long words too.
    lines = text.split("\n")
    if not widget.get("/Ff", 0) & 4096:
        return len(lines) == 1 and 7 * len(text) <= width and height >= 7
    count = len(lines)
    for line in lines:
        used = 0
        for word in line.split(" "):
            if 7 * len(word) > width:
                return False
            if used + 7 * len(word) > width:
                count += 1
                used = 0
            used += 7 * (len(word) + 1)
    return 10 * count <= height


def _fill(blank, kinds, fields, limits):
    from pypdf import PdfWriter  # optional
    from pypdf.generic import NameObject, RectangleObject, TextStringObject
    writer = PdfWriter(clone_from=BytesIO(blank))
    restore = _qualify(writer) if limits.get("nested", False) else None
    # Flexible text forms verify the supplied names, including a partial fill.
    flexible = not limits["exact"] and all(k == "text" for k in kinds.values())
    if flexible:
        kinds = dict.fromkeys(fields, "text")
    texts, widgets = (fields if flexible else {}), []
    presets = dict(limits["presets"])
    for name, widget in _widgets(writer):
        if flexible and name not in fields:
            continue
        kind = kinds[name]
        if restore and kind == "text":
            # The appearance generator indexes /Rect directly, even for an indirect array.
            widget[NameObject("/Rect")] = RectangleObject(widget["/Rect"])
        if name in presets:
            target = widget["/Parent"] if kind == "radio" else widget
            target.pop("/DV", None)
        if kind == "radio":
            selected = fields[name] or "/Off"
            widget["/Parent"][NameObject("/V")] = NameObject(selected)
            widget[NameObject("/AS")] = NameObject(selected if selected == _on(widget) else "/Off")
        elif kind == "text":
            texts[name] = fields[name]
            if fields[name]:
                widgets.append((name, widget))
        elif kind == "check":
            state = NameObject(_on(widget) if fields[name] else "/Off")
            widget[NameObject("/V")] = widget[NameObject("/AS")] = state
        else:
            # Never publish a sample value in a box deliberately excluded from the map.
            parent = widget["/Parent"] if "/Parent" in widget else widget
            for target in (widget, parent):
                for key in ("/V", "/DV", "/RV", "/I"):
                    target.pop(key, None)
            if kind in ("omit_check", "group"):
                widget[NameObject("/AS")] = NameObject("/Off")
            else:
                widget.pop("/AP", None)
    for name, widget in widgets:
        # Make fixed-size boxes shrink too. Leave their own fonts and colours in place.
        if "/DA" in widget:
            widget[NameObject("/DA")] = TextStringObject(re.sub(r"[\d.]+\s+Tf\b", "0 Tf", widget["/DA"]))
    if texts or flexible:
        writer.update_page_form_field_values(None, texts, auto_regenerate=False)
    check, small = [], {}
    for name, widget in widgets:
        stream = widget["/AP"]["/N"].get_data()
        size = re.search(rb"([\d.]+)\s+Tf\b", stream)
        if size and float(size[1]) < 7:
            small[name] = (fields[name], "", 7)
        if name in small or not size or not _check_fit(widget, fields[name], limits["length"]):
            check.append(name)
    if small:
        writer.update_page_form_field_values(None, small, auto_regenerate=False)
    if restore:
        restore()
    buf = BytesIO()
    writer.write(buf)
    data = buf.getvalue()
    # Presence markers are import diagnostics, never values supplied for filling.
    if _fields(data, kinds, dict(limits, report_groups=False)) != fields:
        raise Refused("write")
    return check, data


def main():
    try:
        _limit(int(sys.argv[1]))
    except MemoryError:
        raise
    except Exception:
        raise Refused("limit") from None
    action, kinds, fields, limits = json.loads(sys.stdin.buffer.readline())
    data = sys.stdin.buffer.read()
    if action == "read":
        _preflight(data, limits)
    try:
        from pypdf import apply_configuration  # optional
        from pypdf import __version__
        if not (7, 4) <= tuple(map(int, __version__.split(".")[:2])) < (8, 0):
            raise Refused("pypdf")
    except (ImportError, ValueError, OSError):
        raise Refused("pypdf") from None
    with apply_configuration(zlib_maximum_output_length=4 * 1024 * 1024,
                             stream_decoding_work_maximum_length=12 * 1024 * 1024,
                             stream_parsing_work_maximum_count=4096,
                             form_fields_maximum_entries=limits["entries"], page_tree_maximum_entries=16):
        if action == "fill":
            result, binary = _fill(data, kinds, fields, limits)
        else:
            result = _fields(data, kinds, limits, blank=action in ("blank", "positions"),
                             positions=action == "positions")
            binary = b""
    sys.stdout.buffer.write(json.dumps([None, result]).encode() + b"\n" + binary)


if __name__ == "__main__":
    try:
        main()
    except Refused as exc:
        print(json.dumps([exc.args, None]))
    except MemoryError:
        print(json.dumps([["memory"], None]))
    except ImportError:
        print(json.dumps([["pypdf"], None]))
    except Exception:
        print(json.dumps([["damage"], None]))
