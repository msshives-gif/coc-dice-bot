"""Invented AcroForm, drawn from scratch as two columns of identical boxes on a blank page."""
from io import BytesIO

NAMES = ("PATRON NAME", "FACTION", "DUTY", "MOTIVATION", "DEMEANOUR", "PAY GRADE",
         "BOONS", "LIABILITIES", "NOTES 1", "NOTES 2",
         *(f"{column} {n}" for n in range(1, 12) for column in ("FACTION", "INFL", "CONTACTS", "INTEL")))


def form(values=None, *, names=NAMES, encrypted=False, defaults=None):
    from pypdf import PdfWriter
    from pypdf.generic import (ArrayObject, DictionaryObject, NameObject as Name, NumberObject,
                               RectangleObject, TextStringObject as Text)

    writer = PdfWriter()
    page = writer.add_blank_page(620, 1100)
    font = DictionaryObject({Name("/Type"): Name("/Font"), Name("/Subtype"): Name("/Type1"),
                             Name("/BaseFont"): Name("/Helvetica")})
    fonts = DictionaryObject({Name("/Demo"): writer._add_object(font)})
    fields = ArrayObject()
    for i, name in enumerate(names):
        x, y = 10 + 300 * (i % 2), 1050 - 37 * (i // 2)
        box = DictionaryObject({
            Name("/Type"): Name("/Annot"), Name("/Subtype"): Name("/Widget"), Name("/FT"): Name("/Tx"),
            Name("/T"): Text(name), Name("/V"): Text((values or {}).get(name, "")),
            Name("/Rect"): RectangleObject((x, y, x + 285, y + 33)),
            Name("/Ff"): NumberObject(4096), Name("/DA"): Text("/Demo 0 Tf 0 g"),
        })
        if defaults and name in defaults:
            box[Name("/DV")] = Text(defaults[name])
        fields.append(writer._add_object(box))
    if fields:
        page[Name("/Annots")] = ArrayObject(fields)
        writer.root_object[Name("/AcroForm")] = DictionaryObject({
            Name("/Fields"): fields, Name("/DR"): DictionaryObject({Name("/Font"): fonts})})
    if encrypted:
        writer.encrypt("offline", algorithm="RC4-40")
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()
