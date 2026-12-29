"""An invented one-page form. Check boxes use a deliberately unusual on-state."""
from io import BytesIO


def form(kinds, values=None):
    from pypdf import PdfWriter
    from pypdf.generic import (ArrayObject, DecodedStreamObject, DictionaryObject, NameObject as Name,
                               NumberObject, RectangleObject, TextStringObject as Text)

    writer = PdfWriter()
    page = writer.add_blank_page(620, 2000)
    font = DictionaryObject({Name("/Type"): Name("/Font"), Name("/Subtype"): Name("/Type1"),
                             Name("/BaseFont"): Name("/Helvetica")})
    fonts = DictionaryObject({Name("/Demo"): writer._add_object(font)})
    fields, widgets = ArrayObject(), ArrayObject()
    for i, (name, kind) in enumerate(kinds.items()):
        x, y = 10 + 300 * (i % 2), 1950 - 37 * (i // 2)
        rect = RectangleObject((x, y, x + 285, y + 33))
        box = DictionaryObject({Name("/T"): Text(name), Name("/Rect"): rect,
                                Name("/Subtype"): Name("/Widget")})
        ref = writer._add_object(box)
        fields.append(ref)
        value = (values or {}).get(name, "")
        if kind in ("text", "omit_text"):
            box.update({Name("/FT"): Name("/Tx"), Name("/V"): Text(value),
                        Name("/Ff"): NumberObject(4096), Name("/DA"): Text("/Demo 0 Tf 0 g")})
        elif kind == "group":
            del box["/Subtype"]
            kids = ArrayObject()
            box.update({Name("/FT"): Name("/Btn"), Name("/Kids"): kids, Name("/Ff"): NumberObject(32768)})
            for index in range(2):
                child = DictionaryObject({Name("/Parent"): ref, Name("/Subtype"): Name("/Widget"),
                                          Name("/Rect"): rect, Name("/AS"): Name("/Off")})
                state = DictionaryObject({Name(f"/Pick{index}"): writer._add_object(DecodedStreamObject())})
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
    page[Name("/Annots")] = widgets
    writer.root_object[Name("/AcroForm")] = DictionaryObject({
        Name("/Fields"): fields, Name("/DR"): DictionaryObject({Name("/Font"): fonts})})
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()
