"""How the filler draws text on the sheet, checked on a stand-in form (the blank sheets are not in the repository): a
wrapped box's lines sit on its printed rules, not on the font's own line spacing (which drifted across the rules so
lines looked struck out), and a long single-line value is never drawn below the floor size, but cut short and reported
with its full text."""
import io
import os
import re
import tempfile
import unittest

from cocbot.export import pdf_layout
from cocbot.export import sheet_pdf as sp

try:
    import fontTools  # noqa: F401
    import pypdf  # noqa: F401
    HAVE_LIBS = True
except ImportError:
    HAVE_LIBS = False

RECT = (50.0, 600.0, 300.0, 700.0)               # the story box
RULES = (685.0, 671.0, 657.0, 643.0, 629.0, 615.0)   # its printed rules (the tops of thin filled bars)
HEADING_RULE = 697.0                              # a short rule beside a heading: not a writing line
RESIDENCE = (50.0, 750.0, 130.0, 772.0)


HAN = "广东省州市越秀区北京路步行街一百二十三号大院后楼"


def _font(han: bool = False) -> bytes:
    """A TrueType font, every letter half an em wide, as the sheet's embedded field font; ``han``: with a few Chinese
    characters, each an em wide, as the CJK font installed beside the blanks."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    chars = [chr(c) for c in range(0x21, 0x7f)] + ["…"] + (sorted(set(HAN)) if han else [])
    names = [".notdef", "space"] + [f"g{ord(c)}" for c in chars]
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(names)
    fb.setupCharacterMap({32: "space", **{ord(c): f"g{ord(c)}" for c in chars}})
    wide = {f"g{ord(c)}" for c in HAN}

    def glyph(name):
        pen = TTGlyphPen(None)
        if han and name in wide:        # an outline, so the font has a height once subset (as a real one has)
            for x, y in ((50, -100), (950, -100), (950, 800), (50, 800)):
                (pen.lineTo if x != 50 or y != -100 else pen.moveTo)((x, y))
            pen.closePath()
        return pen.glyph()
    fb.setupGlyf({n: glyph(n) for n in names})
    fb.setupHorizontalMetrics({n: (250 if n == "space" else 1000 if n in wide else 500, 0) for n in names})
    fb.setupHorizontalHeader(ascent=905, descent=-212)
    fb.setupNameTable({"familyName": "Stand", "styleName": "Regular"})
    fb.setupOS2(sTypoAscender=905, sTypoDescender=-212, usWinAscent=905, usWinDescent=212)
    fb.setupPost()
    fb.font["head"].yMax, fb.font["head"].yMin = 905, -212
    fb.font.recalcBBoxes = False
    buf = io.BytesIO()
    fb.font.save(buf)
    return buf.getvalue()


def _standin(path: str) -> None:
    """A one-page form with the story box (and its rules, drawn moved by a transformation as the sheets draw theirs)
    and the residence line, both in the sheet's field font."""
    from pypdf import PdfWriter
    from pypdf.generic import (ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject,
                               NumberObject, StreamObject, TextStringObject)
    w = PdfWriter()
    page = w.add_blank_page(622.8, 810)
    bars = " ".join(f"0 {y - 0.6:.1f} 248 0.6 re f" for y in RULES)
    content = DecodedStreamObject()
    content.set_data(f"q 1 0 0 1 50 0 cm {bars} Q 130 {HEADING_RULE - 0.6} 120 0.6 re f".encode())
    page[NameObject("/Contents")] = w._add_object(content)
    data = _font()
    ff = StreamObject()
    ff._data = data
    ff[NameObject("/Length1")] = NumberObject(len(data))
    desc = DictionaryObject({NameObject("/Type"): NameObject("/FontDescriptor"),
                             NameObject("/FontName"): NameObject("/Stand"), NameObject("/Flags"): NumberObject(32),
                             NameObject("/FontBBox"): ArrayObject([NumberObject(v) for v in (0, -212, 500, 905)]),
                             NameObject("/Ascent"): NumberObject(905), NameObject("/Descent"): NumberObject(-212),
                             NameObject("/CapHeight"): NumberObject(700), NameObject("/ItalicAngle"): NumberObject(0),
                             NameObject("/StemV"): NumberObject(80), NameObject("/FontFile2"): w._add_object(ff)})
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/TrueType"),
                             NameObject("/BaseFont"): NameObject("/Stand"), NameObject("/FirstChar"): NumberObject(32),
                             NameObject("/LastChar"): NumberObject(126),
                             NameObject("/Widths"): ArrayObject([NumberObject(250)] + [NumberObject(500)] * 94),
                             NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
                             NameObject("/FontDescriptor"): w._add_object(desc)})
    fields = ArrayObject()
    for name, rect, size, flags in (("background_my_story_1", RECT, 11.6, 4096), ("investigator_residence", RESIDENCE, 0, 0)):
        f = DictionaryObject({NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Widget"),
                              NameObject("/FT"): NameObject("/Tx"), NameObject("/T"): TextStringObject(name),
                              NameObject("/Ff"): NumberObject(flags), NameObject("/P"): page.indirect_reference,
                              NameObject("/Rect"): ArrayObject([FloatObject(v) for v in rect]),
                              NameObject("/DA"): TextStringObject(f"{pdf_layout.FIELD_FONT} {size} Tf 0 g")})
        fields.append(w._add_object(f))
    page[NameObject("/Annots")] = ArrayObject(fields)
    w._root_object[NameObject("/AcroForm")] = DictionaryObject({
        NameObject("/Fields"): fields,
        NameObject("/DR"): DictionaryObject({NameObject("/Font"): DictionaryObject(
            {NameObject(pdf_layout.FIELD_FONT): w._add_object(font)})})})
    with open(path, "wb") as out:
        w.write(out)


def _drawn(data: bytes, name: str):
    """(font sizes, baselines, value) of the named field in a filled PDF."""
    from pypdf import PdfReader
    for a in PdfReader(io.BytesIO(data)).pages[0]["/Annots"]:
        a = a.get_object()
        if a["/T"] == name:
            ap = a["/AP"]["/N"].get_object().get_data()
            ys, y = [], None
            for dx, dy in re.findall(rb"^(-?[\d.]+) (-?[\d.]+) Td$", ap, re.M):
                y = float(dy) if y is None else y + float(dy)
                ys.append(round(y, 2))
            return [float(s) for s in re.findall(rb"([\d.]+) Tf", ap)], ys, a.get("/V")


@unittest.skipUnless(HAVE_LIBS, "pypdf or fontTools not installed")
class SheetLayoutTests(unittest.TestCase):
    def fill(self, values, cjk=False):
        with tempfile.TemporaryDirectory() as tmp:
            blank = os.path.join(tmp, "standard.pdf")
            _standin(blank)
            font = os.path.join(tmp, "cjk.ttf") if cjk else None
            if font:
                with open(font, "wb") as out:
                    out.write(_font(han=True))
            return sp.fill(blank, values, font)

    def test_a_wrapped_box_puts_one_line_on_each_printed_rule_below_its_heading(self):
        story = " ".join(["word"] * 40)          # five lines at the box's size: wrapped, not shrunk
        result = self.fill(sp.SheetValues("standard", flows=[(story, sp.STORY_FIELDS)]))
        sizes, baselines, value = _drawn(result.data, "background_my_story_1")
        on_rules = [round(r - RECT[1] + pdf_layout.RULE_GAP, 2) for r in RULES]
        self.assertEqual(sizes, [11.6])
        self.assertGreater(len(baselines), 2)
        self.assertEqual(baselines, on_rules[:len(baselines)])      # the heading's rule is not one of them
        self.assertEqual((value, result.cut), (story, []))

    def test_a_long_single_line_value_is_cut_at_the_floor_and_reported_in_full(self):
        # in the sheet's font, and in the CJK font beside the blanks (once left to pypdf, which went down to 4 pt)
        for home, cjk in (("Kingsport Harbour Road, Essex County, Massachusetts", False), (HAN, True)):
            with self.subTest(cjk=cjk):
                result = self.fill(sp.SheetValues("standard", text={"investigator_residence": home}), cjk)
                sizes, _, value = _drawn(result.data, "investigator_residence")
                self.assertEqual(sizes, [pdf_layout.LINE_FLOOR])
                self.assertEqual(result.cut, ["investigator_residence"])
                self.assertEqual((result.shortened, value), ({"investigator_residence": home}, home))


if __name__ == "__main__":
    unittest.main()
