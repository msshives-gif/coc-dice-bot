"""Measure form boxes and fonts, fit and flow text, place baselines and draw ticks."""
from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Set, Tuple

# --- filling (pypdf, fontTools; docs/PULP.md section 7 for what viewers then do) ---------------------------------

FIELD_FONT = "/LiberationSansNarrow"   # the font the sheets' text fields name

# The smallest size the filler draws text at, in the sheet's points. The sheets are 622.8 x 810 points, so a print on
# A4 or Letter scales them by about 0.96: 7 points here print at about 6.7, the smallest that stays comfortable to read
# (6 and below looked cramped at print size on the rendered sheets). Text that does not fit at this size is cut and
# reported, never drawn smaller.
LINE_FLOOR = 7.0
ELLIPSIS = "…"

# a printed rule is a writing line of a box when it runs across RULE_SPAN of the box's width and leaves RULE_ROOM points
# for letters above it inside the box (the rule under a box's printed heading does not); text sits RULE_GAP points above
# the rule's top edge
RULE_SPAN = 0.6
RULE_ROOM = 8.0
RULE_GAP = 1.2

# the room a single-line value leaves before the box's right edge, where some sheets print a label ("(01%)")
LINE_END = 4.0


class _Box(NamedTuple):
    w: float
    h: float
    size: float                     # from /DA; 0: the sheet leaves the size to the viewer
    multiline: bool
    rules: Tuple[float, ...] = ()   # baselines on the box's printed rules, top first, in box coordinates


class _Metrics:
    """Advance widths and drawable characters of the sheet's embedded field font."""

    def __init__(self, writer=None, tt=None):
        """The sheet's field font (``writer``), or a font already open (``tt``: the CJK font)."""
        from fontTools import ttLib
        if tt is None:
            font = writer._root_object["/AcroForm"]["/DR"]["/Font"][FIELD_FONT].get_object()
            fd = font["/FontDescriptor"].get_object()
            tt = ttLib.TTFont(io.BytesIO(fd["/FontFile2"].get_object().get_data()))
        self.upm = tt["head"].unitsPerEm
        self.hmtx = tt["hmtx"].metrics
        self.cmap = tt.getBestCmap() or {}
        self.mac: Dict[str, str] = {}
        self.glyphs: Set[str] = set()
        for st in tt["cmap"].tables:
            if (st.platformID, st.platEncID) == (1, 0):
                for c, g in st.cmap.items():
                    if g != ".notdef":
                        ch = bytes([c]).decode("mac_roman")
                        self.mac[ch] = g
                        self.glyphs.add(ch)
            elif st.platformID == 3 and st.platEncID == 1:
                self.glyphs |= {chr(c) for c, g in st.cmap.items() if g != ".notdef"}
        head = tt["head"]
        self.leading = (head.yMax - head.yMin) / self.upm     # pypdf's line distance (font bounding box)
        self.ascent = head.yMax / self.upm                    # the highest a letter reaches above its baseline

    def width(self, text: str, size: float) -> float:
        total = 0
        for ch in text:
            g = self.cmap.get(ord(ch)) or self.mac.get(ch)
            total += self.hmtx[g][0] if g in self.hmtx else self.upm
        return total * size / self.upm

    def drawable(self, text: str) -> bool:
        """Every character has a glyph in the font (outside its MacRoman encoding pypdf re-encodes the font itself,
        with fontTools: Polish and the like draw)."""
        return all(ch in self.glyphs or ch in "\r\n" for ch in text)


def _page_rules(writer, page) -> List[Tuple[float, float, float]]:
    """The near-horizontal strokes and slivers the page draws, as (x from, x to, y) in page coordinates: its content
    read operator by operator with the transformation matrix followed, into the forms it draws (the sheets draw their
    rules as thin filled shapes, partly as curves, under many transformations)."""
    from pypdf.generic import ContentStream

    def mul(a, b):
        return (a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3], a[2] * b[0] + a[3] * b[2],
                a[2] * b[1] + a[3] * b[3], a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5])

    def at(mx, x, y):
        return mx[0] * x + mx[2] * y + mx[4], mx[1] * x + mx[3] * y + mx[5]

    out: List[Tuple[float, float, float]] = []

    def paint(path):
        """The path's horizontal edges, less those of a shape that lie below its own top edge by less than RULE_ROOM:
        a rule drawn as an outline (a thin shape of any thickness) is one rule, at its top."""
        flat = [(min(a[0], b[0]), max(a[0], b[0]), max(a[1], b[1]), shape) for a, b, shape in path
                if abs(a[1] - b[1]) < 1.2 and abs(a[0] - b[0]) > 15]
        out.extend((x0, x1, y) for x0, x1, y, shape in flat
                   if not any(s == shape and 1.2 <= y2 - y < RULE_ROOM and min(x1, u1) - max(x0, u0) > 0.5 * (x1 - x0)
                              for u0, u1, y2, s in flat))

    def walk(contents, resources, ctm, depth):
        saved, mx, path, cur, first, shape = [], ctm, [], None, None, 0
        for ops, op in ContentStream(contents, writer).operations:
            op = op.decode("latin-1") if isinstance(op, bytes) else str(op)
            try:
                if op == "q":
                    saved.append(mx)
                elif op == "Q":
                    mx = saved.pop() if saved else ctm
                elif op == "cm":
                    mx = mul(tuple(float(x) for x in ops), mx)
                elif op == "m":
                    cur = first = at(mx, float(ops[0]), float(ops[1]))
                    shape += 1
                elif op in ("l", "c", "v", "y") and cur is not None:
                    nxt = at(mx, float(ops[-2]), float(ops[-1]))
                    path.append((cur, nxt, shape))
                    cur = nxt
                elif op == "h" and cur is not None and first is not None:
                    path.append((cur, first, shape))
                    cur = first
                elif op == "re":
                    x, y, w, h = (float(v) for v in ops)
                    a, b = at(mx, x, y), at(mx, x + w, y + h)
                    shape += 1
                    if abs(a[1] - b[1]) < RULE_ROOM:     # a rule however thick (taller: a box, not a writing line)
                        path.append(((a[0], max(a[1], b[1])), (b[0], max(a[1], b[1])), shape))
                elif op in ("S", "s", "f", "F", "f*", "B", "B*", "b", "b*", "n"):
                    if op in ("s", "b", "b*") and cur is not None and first is not None:
                        path.append((cur, first, shape))      # these close the shape before painting it
                    if op != "n":
                        paint(path)
                    path, cur, first = [], None, None
                elif op == "Do" and resources is not None and depth < 6:
                    xo = (resources.get("/XObject") or {}).get(ops[0])
                    xo = xo.get_object() if xo is not None else None
                    if xo is not None and xo.get("/Subtype") == "/Form":
                        own = tuple(float(v) for v in xo.get("/Matrix", (1, 0, 0, 1, 0, 0)))
                        walk(xo, xo.get("/Resources", resources), mul(own, mx), depth + 1)
            except (ValueError, TypeError, IndexError, KeyError):
                path, cur = [], None             # an operator this reading does not follow: skip its path
    contents = page.get_contents()
    if contents is not None:
        walk(contents, page.get("/Resources"), (1.0, 0.0, 0.0, 1.0, 0.0, 0.0), 0)
    return out


def _box_rules(segments, rect) -> Tuple[float, ...]:
    """The baselines (box coordinates, top first) on the printed rules that are writing lines of the box at ``rect``
    (RULE_SPAN, RULE_ROOM); the two edges of one drawn rule count once."""
    x0, y0, x1, y1 = rect
    ys = sorted((y for a, b, y in segments
                 if min(b, x1) - max(a, x0) >= RULE_SPAN * (x1 - x0) and y0 - 1 <= y <= y1 - RULE_ROOM), reverse=True)
    tops: List[float] = []
    for y in ys:
        if not tops or tops[-1] - y > 2:
            tops.append(y)
    return tuple(round(y - y0 + RULE_GAP, 2) for y in tops)


def _layout(writer) -> Dict[str, _Box]:
    """field -> its first widget's box: size, height, font size from /DA, multiline, and (multiline) the printed rules
    it is written on."""
    out: Dict[str, _Box] = {}
    da_default = writer._root_object["/AcroForm"].get("/DA", "")
    for page in writer.pages:
        segments = None
        for a in page.get("/Annots", []) or []:
            a = a.get_object()
            parent = a["/Parent"].get_object() if "/Parent" in a else a
            nm = a.get("/T") or parent.get("/T")
            if nm in out or (a.get("/FT") or parent.get("/FT")) != "/Tx":
                continue
            r = [float(x) for x in a["/Rect"]]
            rect = (min(r[0], r[2]), min(r[1], r[3]), max(r[0], r[2]), max(r[1], r[3]))
            da = str(a.get("/DA") or parent.get("/DA") or da_default).split()
            size = float(da[da.index("Tf") - 1]) if "Tf" in da else 0.0
            ff = int(a.get("/Ff", parent.get("/Ff", 0)) or 0)
            rules: Tuple[float, ...] = ()
            if ff & 4096:
                if segments is None:
                    try:
                        segments = _page_rules(writer, page)
                    except Exception:     # noqa: BLE001 - a drawing pypdf cannot read: the page as if it had no rules
                        segments = []
                rules = _box_rules(segments, rect)
            out[str(nm)] = _Box(rect[2] - rect[0], rect[3] - rect[1], size, bool(ff & 4096), rules)
    return out


def _wrap(m: _Metrics, text: str, width: float, size: float) -> List[str]:
    """Word-wrap to ``width`` less the margins; a word longer than a line is broken between characters."""
    room = width - 4
    lines = []
    for para in text.splitlines() or [""]:
        cur = ""
        for word in para.split(" "):
            trial = (cur + " " + word) if cur else word
            if m.width(trial, size) <= room:
                cur = trial
                continue
            if cur:
                lines.append(cur)
            cur = word
            while len(cur) > 1 and m.width(cur, size) > room:
                n = max(1, max(i for i in range(1, len(cur) + 1) if m.width(cur[:i], size) <= room or i == 1))
                lines.append(cur[:n])
                cur = cur[n:]
        lines.append(cur)
    return lines


def _capacity(m: _Metrics, box: _Box, size: float) -> int:
    """How many lines the box holds: one on each printed rule; a box without rules, as many as its height takes
    at the font's own line distance."""
    if box.rules:
        return len(box.rules)
    return max(1, int((box.h - 2) // (size * m.leading)))


def _largest(m: _Metrics, box: _Box, size: float) -> float:
    """``size``, or less where the letters would reach the rule above (or the box's top) on a ruled box."""
    if not box.rules:
        return size
    tops = [box.h] + list(box.rules[:-1])
    room = min(t - b for t, b in zip(tops, box.rules)) - RULE_GAP - 0.5
    return max(LINE_FLOOR, min(size, int(room / m.ascent * 2) / 2))


def _fold_map(text: str) -> Tuple[str, List[int]]:
    """The text's lines run together (a list becomes "a; b; c"), for a box with fewer lines than the text has; with,
    for each character of the result and one past its end, where it stands in ``text``."""
    out, where, pos = "", [], 0
    for line in text.splitlines(keepends=True):
        para = line.strip()
        if para:
            start = pos + len(line) - len(line.lstrip())
            if out:
                sep = " " if out[-1] in ".,;:!?。，；：！？" else "; "
                out += sep
                where += [start] * len(sep)
            out += para
            where += list(range(start, start + len(para)))
        pos += len(line)
    return out, where + [len(text)]


def _fold(text: str) -> str:
    return _fold_map(text)[0]


def _ellipsize(m: _Metrics, text: str, width: float, size: float) -> str:
    """``text`` cut to fit ``width`` (less the margins) with an ellipsis, at a word's end where that keeps most of it."""
    mark = ELLIPSIS if m.drawable(ELLIPSIS) else "..."
    room = width - 4
    if m.width(text, size) <= room:
        return text
    n = len(text)
    while n > 0 and m.width(text[:n].rstrip() + mark, size) > room:
        n -= 1
    head = text[:n]
    space = head.rstrip().rfind(" ")
    if space >= 0.6 * n:
        head = head[:space]
    return head.rstrip(" ,;:-") + mark


def _fits(m: _Metrics, text: str, box: _Box, size: float, tail: Optional[str] = None) -> bool:
    """The text fits the box at ``size`` (a multiline box: with ``tail``'s lines after it)."""
    if not box.multiline:
        return m.width(text, size) <= box.w - 4
    lines = _wrap(m, text, box.w, size) + (_wrap(m, tail, box.w, size) if tail else [])
    return len(lines) <= _capacity(m, box, size) and all(m.width(ln, size) <= box.w - 4 for ln in lines)


def _fit(m: _Metrics, text: str, box: _Box, size: float, tail: Optional[str] = None) -> Tuple[str, float, bool]:
    """Word-wrap and shrink in 0.5 pt steps, down to LINE_FLOOR, until the text fits the box: as written, then (a box
    with fewer lines than the text has) its lines run together; else cut at the last whole line, ending in an
    ellipsis: (text drawn, size, fitted). ``tail``: text kept last whatever is cut (its lines count in the box's)."""
    size = _largest(m, box, size)
    tries = [text] + ([_fold(text)] if text.count("\n") and _fold(text) != text else [])
    for t in tries:
        s = size
        while True:
            lines = _wrap(m, t, box.w, s) if t else []
            ends = _wrap(m, tail, box.w, s) if tail else []
            if len(lines) + len(ends) <= _capacity(m, box, s):
                return "\n".join(lines + ends), s, True
            if s <= LINE_FLOOR:
                break
            s = max(LINE_FLOOR, round(s - 0.5, 1))
    ends = _wrap(m, tail, box.w, LINE_FLOOR) if tail else []
    keep = max(0, _capacity(m, box, LINE_FLOOR) - len(ends))
    lines = _wrap(m, tries[-1], box.w, LINE_FLOOR)[:keep]
    if lines:
        mark = ELLIPSIS if m.drawable(ELLIPSIS) else "..."
        lines[-1] = _ellipsize(m, lines[-1] + " " + mark, box.w, LINE_FLOOR)
    return "\n".join(lines + ends), LINE_FLOOR, False


def _fit_line(m: _Metrics, text: str, box: _Box) -> Tuple[str, float, bool]:
    """A single-line value: its own size, or (a size the sheet leaves to the viewer) as large as the box's height takes;
    smaller while it is too wide, down to LINE_FLOOR; at that size cut with an ellipsis. (text drawn, size, fitted);
    size 0: left to pypdf as it is (it fits at the size pypdf gives it). A value too wide is drawn in the font
    whose widths ``m`` measures."""
    room = box.w - 2 - LINE_END           # pypdf starts the text 2 points in
    start = box.size or round(box.h / m.leading, 1)
    if m.width(text, start) <= room:
        return text, 0.0, True            # drawn as the sheet asks, in its own font
    unit = m.width(text, 1.0) or 1.0
    size = max(LINE_FLOOR, int(room / unit * 10) / 10)
    if m.width(text, size) <= room:
        return text, size, True
    return _ellipsize(m, text, room + 4, LINE_FLOOR), LINE_FLOOR, False


def _cjk_lines(text: str, box: _Box, size: float) -> Tuple[List[str], bool]:
    w, h = box[0], box[1]
    per_line = max(1, int((w - 4) // size))
    lines: List[str] = []
    for para in text.splitlines() or [""]:
        lines += [para[i:i + per_line] for i in range(0, len(para), per_line)] or [""]
    fits = len(lines) <= len(box.rules) if box.rules else len(lines) * size * 1.17 <= h - 2
    return lines, fits


def _cjk_size(box: _Box) -> float:
    """The size CJK text starts from: the box's own (at most 12), less on a ruled box where a glyph about 1 em high
    would reach the rule above."""
    size = min(12.0, box.size or 12.0)
    if box.rules:
        tops = [box.h] + list(box.rules[:-1])
        size = max(LINE_FLOOR, min(size, int((min(t - b for t, b in zip(tops, box.rules)) - RULE_GAP - 2) * 2) / 2))
    return size


def _cjk_fit(text: str, box: _Box, mark: str = ELLIPSIS) -> Tuple[str, float, bool]:
    """Break text by character (CJK glyphs are about 1 em wide; pypdf breaks only at spaces) and shrink to fit, down
    to LINE_FLOOR; at that size the lines the box holds (one per rule), the last ending in an ellipsis."""
    size = _cjk_size(box)
    while True:
        lines, ok = _cjk_lines(text, box, size)
        if ok or size <= LINE_FLOOR:
            if not ok:
                keep = len(box.rules) if box.rules else max(1, int((box.h - 2) // (size * 1.17)))
                lines = lines[:keep]
                per_line = max(1, int((box.w - 4) // size))
                lines[-1] = lines[-1][:max(0, per_line - len(mark))] + mark
            return "\n".join(lines), size, ok
        size = max(LINE_FLOOR, size - 0.5)


def _split_flow(text: str, first_fits) -> Tuple[str, str]:
    """The longest head of ``text`` (whole words; single characters for text without spaces) for which
    ``first_fits(head)`` holds, and the rest."""
    if first_fits(text):
        return text, ""
    tokens = re.findall(r"\S+|\s+", text) if (" " in text or "\n" in text) else list(text)
    lo, hi = 0, len(tokens)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if first_fits("".join(tokens[:mid]).rstrip()):
            lo = mid
        else:
            hi = mid - 1
    return "".join(tokens[:lo]).rstrip(), "".join(tokens[lo:]).strip()


def _add_cjk_font(writer, font_path: Path, chars: str) -> str:
    """Subset the TrueType font to ``chars`` and add it to the form's resources as /CJK (pypdf's Font helper)."""
    from fontTools import subset, ttLib
    from pypdf.generic import DictionaryObject, NameObject
    from pypdf.generic._font import Font          # private module of pypdf
    opts = subset.Options()
    opts.name_IDs = ["*"]
    opts.notdef_outline = True
    opts.layout_features = []
    tt = ttLib.TTFont(str(font_path), fontNumber=0)
    sub = subset.Subsetter(opts)
    sub.populate(text="".join(sorted(set(chars) | {" "})))
    sub.subset(tt)
    buf = io.BytesIO()
    tt.save(buf)
    buf.seek(0)
    font = Font.from_truetype_font_file(buf)
    dr = writer._root_object["/AcroForm"].setdefault(NameObject("/DR"), DictionaryObject())
    fonts = dr.setdefault(NameObject("/Font"), DictionaryObject()).get_object()
    font._add_to_writer(writer, fonts, NameObject("/CJK"))
    return "/CJK"


def _vector_ticks(writer, names: Set[str]) -> None:
    """Replace the "on" look of the named check boxes with a drawn tick: the sheet's own is a ZapfDingbats glyph,
    which viewers without that font leave blank."""
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
    for page in writer.pages:
        for a in page.get("/Annots", []) or []:
            a = a.get_object()
            if a.get("/T") not in names or "/AP" not in a:
                continue
            normal = a["/AP"]["/N"]
            old = normal["/Yes"].get_object()
            x0, y0, x1, y1 = [float(x) for x in old["/BBox"]]
            w, h = x1 - x0, y1 - y0
            s = DecodedStreamObject()
            s.set_data((f"q 0 g 0 G {w*0.09:.2f} w 1 J 1 j {w*0.2:.2f} {h*0.52:.2f} m {w*0.42:.2f} {h*0.22:.2f} l "
                        f"{w*0.82:.2f} {h*0.82:.2f} l S Q").encode())
            s.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"),
                      NameObject("/BBox"): old["/BBox"], NameObject("/Resources"): DictionaryObject()})
            normal.get_object()[NameObject("/Yes")] = writer._add_object(s)


_LINE_TD = re.compile(rb"^(-?[\d.]+) (-?[\d.]+) Td$", re.M)     # pypdf writes each line's move on its own line


def _place_on_rules(writer, boxes: Dict[str, _Box]) -> None:
    """Move the lines pypdf drew in each named multiline box onto the box's printed rules, one line on each (the
    drawn look only): pypdf spaces lines by the font's own height, which drifts across the rules."""
    for page in writer.pages:
        for a in page.get("/Annots", []) or []:
            a = a.get_object()
            parent = a["/Parent"].get_object() if "/Parent" in a else a
            nm = a.get("/T") or parent.get("/T")
            box = boxes.get(str(nm)) if nm is not None else None
            if box is None or not box.rules or "/AP" not in a:
                continue
            ref = a["/AP"].get("/N")
            stream = ref.get_object() if ref is not None else None
            if stream is None or not hasattr(stream, "get_data"):
                continue
            data = stream.get_data()
            pieces, last, prev_y = [], 0, None
            for i, found in enumerate(_LINE_TD.finditer(data)):
                y = box.rules[min(i, len(box.rules) - 1)]
                if i >= len(box.rules):             # never expected (the text was fitted to the rules): keep spacing
                    y = prev_y - (box.rules[-1] - box.rules[-2] if len(box.rules) > 1 else 14)
                move = (found.group(1) + b" " + f"{y:.3f}".encode()) if i == 0 else \
                    (found.group(1) + b" " + f"{y - prev_y:.3f}".encode())
                pieces += [data[last:found.start()], move, b" Td"]
                last, prev_y = found.end(), y
            if pieces:
                stream.set_data(b"".join(pieces) + data[last:])
