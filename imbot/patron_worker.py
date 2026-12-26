"""One-shot PDF helper. No game imports, bot settings, filesystem data or logging in the protocol."""
from io import BytesIO
import json
import re
import sys

MEMORY = 192 * 1024 * 1024
OBJECTS = 1024


def _limit():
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
        info.process_memory = MEMORY
        if not (job and kernel.SetInformationJobObject(job, 9, c.byref(info), c.sizeof(info))
                and kernel.AssignProcessToJobObject(job, win.HANDLE(kernel.GetCurrentProcess()))):
            raise c.WinError(c.get_last_error())
    elif sys.platform.startswith("linux"):
        import resource
        _, hard = resource.getrlimit(resource.RLIMIT_AS)
        cap = MEMORY if hard == resource.RLIM_INFINITY else min(MEMORY, hard)
        resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    else:
        raise OSError("No PDF process limit on this platform")


class Refused(Exception):
    """Only fixed reasons and names from the expected map can leave the worker."""


def _preflight(data):
    # Conservative early rejection. Raw tokens alone are not the resource boundary.
    if (data.count(b"endobj") > OBJECTS or len(re.findall(rb"\bobj\b", data)) > OBJECTS
            or len(re.findall(rb"\bstream\b", data)) > 256 or data.count(b"endstream") > 256
            or data.count(b"/ObjStm") > 4):
        raise Refused("complex")


def _widgets(document):
    for page in document.pages:
        for ref in page.get("/Annots", ()):
            widget = ref.get_object()
            if widget.get("/Subtype") == "/Widget":
                parent = widget["/Parent"] if "/Parent" in widget else widget
                yield widget.get("/T") or parent.get("/T"), widget


def _fields(data, names, *, blank=False):
    from pypdf import PdfReader  # optional
    reader = PdfReader(BytesIO(data), xref_stream_maximum_entries=OBJECTS,
                       xref_rebuild_maximum_entries=OBJECTS)
    if reader.is_encrypted:
        raise Refused("encrypted")
    if (sum(map(len, reader.xref.values())) + len(reader.xref_objStm) > OBJECTS
            or len({stream for stream, _ in reader.xref_objStm.values()}) > 4):
        raise Refused("complex")
    fields = reader.get_fields() or {}
    widgets = list(_widgets(reader))
    if not fields or not widgets:
        raise Refused("flat")
    if any(re.fullmatch(r"(?:FACTION|INFL|CONTACTS|INTEL) [0-9]+", name) and name not in names
           for name in fields):
        raise Refused("rows")
    boxes = dict(widgets)
    for name in names:
        field = fields.get(name)
        if (not field or name not in boxes or field.get("/FT") != "/Tx"
                or field.get("/Ff", 0) & 1 or boxes[name].get("/Ff", 0) & 1):
            raise Refused("wrong", name)
    if blank:
        # The original has one direct, editable widget per field. Check raw objects too:
        # get_fields can hide duplicate names, child overrides and rich text values.
        form = reader.root_object["/AcroForm"]
        roots = [ref.get_object() for ref in form["/Fields"]]
        if ("/XFA" in form or set(fields) != set(names) or len(widgets) != len(names)
                or len(roots) != len(names) or {id(w) for w in roots} != {id(w) for _, w in widgets}):
            raise Refused("unexpected fields or widgets")
        for widget in roots:
            if ("/Kids" in widget or "/Parent" in widget or widget.get("/FT") != "/Tx"
                    or widget.get("/T") not in names):
                raise Refused("unexpected field structure")
            for key in ("/V", "/DV", "/RV"):
                if key in widget and widget[key] != "":
                    raise Refused("nonblank " + key)
    out = {}
    for name in names:
        value = fields[name].get("/V", "")
        if not isinstance(value, str) or len(value) > 2048 or "\x00" in value:
            raise Refused("value", name)
        out[name] = value.replace("\r\n", "\n").replace("\r", "\n")
    return out


def _check_fit(widget, text):
    """Conservative print check at the first game's seven-point floor. Keep the entire editable value."""
    x, y, right, top = map(float, widget["/Rect"])
    width, height = abs(right - x) - 4, abs(top - y) - 2
    if not text.isascii() or len(text) > widget.get("/MaxLen", 2048):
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


def _fill(blank, fields):
    from pypdf import PdfWriter  # optional
    from pypdf.generic import NameObject, TextStringObject
    writer = PdfWriter(clone_from=BytesIO(blank))
    widgets = [(name, widget) for name, widget in _widgets(writer) if fields.get(name)]
    for name, widget in widgets:
        # Make fixed-size boxes shrink too. Leave their own fonts and colours in place.
        if "/DA" in widget:
            widget[NameObject("/DA")] = TextStringObject(re.sub(r"[\d.]+\s+Tf\b", "0 Tf", widget["/DA"]))
    writer.update_page_form_field_values(None, fields, auto_regenerate=False)
    check, small = [], {}
    for name, widget in widgets:
        stream = widget["/AP"]["/N"].get_data()
        size = re.search(rb"([\d.]+)\s+Tf\b", stream)
        if size and float(size[1]) < 7:
            small[name] = (fields[name], "", 7)
        if name in small or not size or not _check_fit(widget, fields[name]):
            check.append(name)
    if small:
        writer.update_page_form_field_values(None, small, auto_regenerate=False)
    buf = BytesIO()
    writer.write(buf)
    data = buf.getvalue()
    if _fields(data, fields) != fields:
        raise Refused("write")
    return check, data


def main():
    try:
        _limit()
    except MemoryError:
        raise
    except Exception:
        raise Refused("limit") from None
    action, names, fields = json.loads(sys.stdin.buffer.readline())
    data = sys.stdin.buffer.read()
    if action == "read":
        _preflight(data)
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
                             form_fields_maximum_entries=256, page_tree_maximum_entries=16):
        if action == "fill":
            result, binary = _fill(data, fields)
        else:
            result, binary = _fields(data, names, blank=action == "blank"), b""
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
