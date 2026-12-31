"""An invented form. Check boxes use a deliberately unusual on-state."""
from io import BytesIO


def form(kinds, values=None, *, pages=1, layout=None, radios=None, nested=False):
    from pypdf import PdfWriter
    from pypdf.generic import (ArrayObject, DecodedStreamObject, DictionaryObject, NameObject as Name,
                               NumberObject, RectangleObject, TextStringObject as Text)

    writer = PdfWriter()
    per_page = (len(kinds) + pages - 1) // pages
    font = DictionaryObject({Name("/Type"): Name("/Font"), Name("/Subtype"): Name("/Type1"),
                             Name("/BaseFont"): Name("/Helvetica")})
    fonts = DictionaryObject({Name("/Demo"): writer._add_object(font)})
    fields = ArrayObject()
    parents = {}
    for i, (name, kind) in enumerate(kinds.items()):
        offset = i % per_page
        if offset == 0:
            height = max(2000, per_page * 19 + 80)
            page = writer.add_blank_page(620, height)
            widgets = ArrayObject()
            page[Name("/Annots")] = widgets
        x, y = 10 + 300 * (offset % 2), height - 50 - 37 * (offset // 2)
        rect = RectangleObject((x, y, x + 285, y + 33))
        if layout and name in layout:
            rect = RectangleObject(layout[name])
        box = DictionaryObject({Name("/T"): Text(name), Name("/Rect"): rect,
                                Name("/Subtype"): Name("/Widget")})
        ref = writer._add_object(box)
        if nested and "." in name:
            box[Name("/Rect")] = writer._add_object(rect)
            stem, tail = name.split(".")
            if stem not in parents:
                parent = DictionaryObject({Name("/T"): Text(stem), Name("/Kids"): ArrayObject()})
                parents[stem] = writer._add_object(parent)
                fields.append(parents[stem])
            parents[stem].get_object()["/Kids"].append(ref)
            box[Name("/T")] = Text(tail)
            box[Name("/Parent")] = parents[stem]
        else:
            fields.append(ref)
        value = (values or {}).get(name, "")
        if kind in ("text", "omit_text"):
            box.update({Name("/FT"): Name("/Tx"), Name("/V"): Text(value),
                        Name("/Ff"): NumberObject(4096), Name("/DA"): Text("/Demo 0 Tf 0 g")})
        elif kind == "text_group":
            del box["/Subtype"]
            kids = ArrayObject()
            box.update({Name("/FT"): Name("/Tx"), Name("/Kids"): kids})
            if value:
                box[Name("/V")] = Text(value)
            for j in range(2):
                child = DictionaryObject({Name("/Parent"): ref, Name("/Subtype"): Name("/Widget"),
                                          Name("/Rect"): RectangleObject([x, y + j, x + 280, y + 30])})
                kids.append(writer._add_object(child))
            widgets.extend(kids)
            continue
        elif kind in ("group", "radio"):
            del box["/Subtype"]
            kids = ArrayObject()
            box.update({Name("/FT"): Name("/Btn"), Name("/Kids"): kids, Name("/Ff"): NumberObject(32768)})
            if kind == "radio" and value:
                box[Name("/V")] = box[Name("/DV")] = Name(value)
            for index in range((radios or {}).get(name, 2)):
                child = DictionaryObject({Name("/Parent"): ref, Name("/Subtype"): Name("/Widget"),
                                          Name("/Rect"): rect, Name("/AS"): Name("/Off")})
                if kind == "radio":
                    left = x + index * 24
                    child[Name("/Rect")] = RectangleObject([left, y, left + 20, y + 20])
                if kind == "radio" and value == f"/Pick{index}":
                    child[Name("/AS")] = Name(value)
                elif kind == "group" and value and index == 1:
                    child[Name("/AS")] = Name("/Pick1")
                state = DictionaryObject({Name(f"/Pick{index}"): writer._add_object(DecodedStreamObject())})
                if kind == "radio":
                    state[Name("/Off")] = writer._add_object(DecodedStreamObject())
                child[Name("/AP")] = DictionaryObject({Name("/N"): state})
                kids.append(writer._add_object(child))
            widgets.extend(kids)
            continue
        else:
            stream = DecodedStreamObject()
            stream.set_data(b"0 0 m 10 10 l S")
            appearances = DictionaryObject({Name("/Marked"): writer._add_object(stream)})
            state = Name("/Marked" if value else "/Off")
            box.update({Name("/FT"): Name("/Btn"), Name("/V"): state, Name("/AS"): state,
                        Name("/AP"): DictionaryObject({Name("/N"): appearances})})
        widgets.append(ref)
    writer.root_object[Name("/AcroForm")] = DictionaryObject({
        Name("/Fields"): fields, Name("/DR"): DictionaryObject({Name("/Font"): fonts})})
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()


def check_optional_start(launcher, folder):
    """Run the separate launcher's preflight in its isolated invented installation."""
    import json
    from unittest.mock import patch

    path = launcher.content_path(launcher.settings)
    assert path.parent.resolve() == folder.resolve()
    original = path.read_bytes()
    try:
        book = json.loads(original)
        book["sheet_forms"] = {"character": [{"kind": "broken"}]}
        path.write_text(json.dumps(book), encoding="utf8")
        with patch.object(launcher, "run_bot") as login:
            launcher.main()
            login.assert_called_once_with()
    finally:
        path.write_bytes(original)


def isolated_check(script, *, timeout):
    """Share the suite's child pool while keeping each game in its own interpreter."""
    from importlib.util import find_spec
    from pathlib import Path
    import sys
    import pytest
    from tests import early

    def run(env):
        return early.run([sys.executable, "-I", "-B", script], cwd=Path(script).resolve().parents[1],
                         env=env, encoding="utf8", errors="replace", timeout=timeout)

    def start():
        if find_spec("pypdf") is not None:
            return early.start(("forms", script), run, early.environ())

    @early.ahead(start)
    def check():
        pytest.importorskip("pypdf")
        result = start().result()
        assert result.returncode == 0, result.stdout + result.stderr

    return check


def prepared_forms(make):
    """Prepare one fixture's PDFs with the real one-shot workers, before the test needs them.

    Run the producer separately so another test's patches of subprocess, the clock or
    the environment cannot affect it. Only the selected examples request a fixture.
    """
    from importlib.util import find_spec
    import json
    from pathlib import Path
    import sys
    from tests import early

    root = Path(__file__).resolve().parents[1]

    def produce(env):
        code = ("import json, sys; sys.path.insert(0, sys.argv[1]); "
                "from tests import test_forms; print(json.dumps(getattr(test_forms, sys.argv[2])()))")
        result = early.run([sys.executable, "-I", "-B", "-X", "utf8", "-c", code, str(root), make.__name__],
                           env=env, cwd=root, timeout=60)
        assert result.returncode == 0, result.stdout + result.stderr
        return json.loads(result.stdout)

    def start():
        if find_spec("pypdf") is not None:
            return early.start(("pdf samples", make.__name__), produce, early.environ())

    return start


def filled_form(blank, kinds, values, **options):
    """Send the actual filled bytes and the independent import back to pytest."""
    from engine import forms
    data, fit = forms.run("fill", blank, kinds, values, **options)
    return data.hex(), fit, forms.run("read", data, kinds, **options)
