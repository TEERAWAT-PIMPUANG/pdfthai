"""ทดสอบหน้าที่เนื้อหาหนัก: ตัวหนังสือทุกตัวเป็นลายเส้น (Microsoft Print to PDF) เนื้อหน้าเดียวเป็นเมกะไบต์.

นับจำนวนครั้งที่เนื้อทั้งหน้าถูกอ่าน/กรอง/บีบใหม่ ไม่จับเวลา: เครื่องช้าหรือเร็วได้ผลเดียวกัน. ข้อมูลสมมติทั้งหมด."""
from __future__ import annotations

import functools
import random
from contextlib import contextmanager

import pymupdf

from . import heavy, keepall, ocr
from . import textedit as T
from .selftest_gui import check, sarabun

K = 300 / 72                       # OCR อ่านภาพที่ 300 dpi


# ---------------------------------------------------------------- หน้าสมมติ
@functools.lru_cache(maxsize=1)
def _glyphs() -> tuple:
    from fontTools.ttLib import TTFont
    f = TTFont(sarabun())
    return f, f.getGlyphSet(), f.getBestCmap(), {}


def _drawn_letter(c: str) -> tuple[str, float]:
    """(คำสั่งวาดรูปทรงของตัวอักษรในหน่วย 1000 ต่อ em, ความกว้าง)."""
    from fontTools.pens.basePen import BasePen
    font, shapes, cmap, done = _glyphs()
    if c not in done:
        out, k = [], 1000 / font["head"].unitsPerEm

        class Pen(BasePen):
            def _moveTo(self, p): out.append(f"{p[0] * k:.6f} {p[1] * k:.6f} m")
            def _lineTo(self, p): out.append(f"{p[0] * k:.6f} {p[1] * k:.6f} l")
            def _curveToOne(self, *q): out.append(" ".join(f"{v * k:.6f}" for p in q for v in p) + "  c")
            def _closePath(self): out.append("h")
        g = shapes[cmap[ord(c)]]; g.draw(Pen(shapes)); done[c] = "\n".join(out), g.width * k / 1000
    return done[c]


def outlined(rows: list, size: float = 9, w: float = 612, h: float = 792) -> tuple[pymupdf.Document, list]:
    """หน้าที่ตัวหนังสือเป็นลายเส้นล้วน + รูปหนึ่งรูป และบรรทัดที่ OCR จะอ่านได้. rows = [(x, เส้นฐาน y, ข้อความ)]."""
    out, lines = ["0.750000 0.000000 0.000000 0.750000 0.000000 0.000000 cm", "q"], []
    for x, y, text in rows:
        at = x
        for c in text:
            if c != " ":
                out.append(f"q\n{size / 750:.6f} 0.000000 0.000000 {size / 750:.6f} {at / .75:.6f} {(h - y) / .75:.6f} cm\n0.100000 0.100000 0.100000 rg\n{_drawn_letter(c)[0]}\nf\nQ")
            at += (_drawn_letter(c)[1] if c != " " else 0.25) * size
        lines.append({"text": text, "bbox": (x * K, (y - size * 0.75) * K, at * K, (y + size * 0.22) * K)})
    d = pymupdf.open(); p = d.new_page(width=w, height=h)
    data, step = "\n".join(out + ["Q"]).encode(), 200_000
    cuts = [0, *(data.index(b"\n", i) + 1 for i in range(step, len(data) - step // 2, step)), len(data)]      # เนื้อเป็นชิ้นละ 200 KB เหมือนไฟล์จริง
    d.xref_set_key(p.xref, "Contents", "[" + " ".join(f"{heavy.new(d, data[a:b])} 0 R" for a, b in zip(cuts, cuts[1:])) + "]")
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 40)); pix.set_rect(pix.irect, (0, 130, 90))
    p.insert_image(pymupdf.Rect(w - 60, 20, w - 20, 60), pixmap=pix)
    return pymupdf.open("pdf", d.tobytes()), lines


def _statement(n: int = 62) -> tuple[pymupdf.Document, list]:
    """รายการสมมติเต็มหน้า ~4,000 ตัวอักษร."""
    r = random.Random(4)
    word = lambda k: "".join(r.choice("ABCDEFGHKMNPRSTUWabcdefghkmnoprstuw") for _ in range(k))
    rows = [(60, 40, "SAMPLE STATEMENT OF GOODS (WITH DETAILS)")]
    rows += [(60, 70 + 11.2 * i, " ".join([f"{r.randint(1, 28):02d}-{r.randint(1, 12):02d}-26", *(word(r.randint(4, 9)) for _ in range(8)), f"{r.randint(100, 9999):,}.00"])) for i in range(n)]
    return outlined(rows)


def _named(d: pymupdf.Document, name: str) -> pymupdf.Document:
    """หน้าเดียวกัน แต่รูปชื่อ name (MuPDF ตั้งชื่อสุ่มตามเวลา: ต้องบังคับจึงเจอทุกครั้ง)."""
    old = d[0].get_images()[0][7]
    for x in d[0].get_contents():
        if (data := d.xref_stream(x)) and old.encode() in data:
            heavy.put(d, x, data.replace(old.encode(), name.encode()))
    for x in range(1, d.xref_length()):
        if f"/{old} " in (t := d.xref_object(x)):
            d.update_object(x, t.replace(f"/{old} ", f"/{name} "))
    d = pymupdf.open("pdf", d.tobytes()); assert d[0].get_images()[0][7] == name
    return d


# ---------------------------------------------------------------- นับงาน
@contextmanager
def _meter():
    """{งานกับเนื้อทั้งหน้าที่หนัก: กี่ครั้ง} ระหว่าง with."""
    import pikepdf
    got: dict = {}
    big = lambda data: len(data or b"") >= heavy.LEAST
    hit = lambda what: got.__setitem__(what, got.get(what, 0) + 1)
    keep = pikepdf.parse_content_stream, pymupdf.Page.apply_redactions, pymupdf.Document.update_stream, pymupdf.Page.wrap_contents, pymupdf.Page.get_cdrawings, pymupdf.Page.get_displaylist

    def parse(s, *a, **k):
        hit("parse") if big(s.read_raw_bytes() if isinstance(s, pikepdf.Stream) else b"") else None
        return keep[0](s, *a, **k)

    def wrapped(old, what, look):
        def do(self, *a, **k):
            hit(what) if look(self, *a, **k) else None
            return old(self, *a, **k)
        return do
    pikepdf.parse_content_stream = parse
    pymupdf.Page.apply_redactions = wrapped(keep[1], "filter", lambda p, *a, **k: big(p.read_contents()))
    pymupdf.Document.update_stream = wrapped(keep[2], "squeeze", lambda d, x=0, data=b"", new=1, compress=1: compress and big(data))
    pymupdf.Page.wrap_contents = wrapped(keep[3], "count", lambda p: big(p.read_contents()))
    pymupdf.Page.get_cdrawings = wrapped(keep[4], "lines", lambda p, *a, **k: big(p.read_contents()))
    pymupdf.Page.get_displaylist = wrapped(keep[5], "look", lambda p, *a, **k: big(p.read_contents()))
    try:
        yield got
    finally:
        pikepdf.parse_content_stream, pymupdf.Page.apply_redactions, pymupdf.Document.update_stream, pymupdf.Page.wrap_contents, pymupdf.Page.get_cdrawings, pymupdf.Page.get_displaylist = keep


def _again(got: dict, shown: int) -> dict:
    """งานที่เกินจากที่ต้องทำต่อการวางหนึ่งครั้ง: วาดภาพให้ดู 1 ครั้งต่อพรีวิว (shown) และนับ q/Q ก่อนวาดเพิ่ม."""
    return {k: v for k, v in got.items() if k != "count" and not (k == "look" and v <= shown)}


def _calls(work) -> tuple[int, object]:
    """จำนวนครั้งที่เรียกฟังก์ชันทั้งหมด (ไม่ขึ้นกับความเร็วเครื่อง)."""
    import cProfile
    import pstats
    pr = cProfile.Profile(); pr.enable()
    try:
        got = work()
    finally:
        pr.disable()
    return pstats.Stats(pr).total_calls, got


def _top(page) -> T.Paragraph:
    return min(T.paragraphs_on_page(page), key=lambda q: q.bbox.y0)


# ---------------------------------------------------------------- เทสต์
@check("a page whose letters are all drawn as lines (Print to PDF, megabytes of them): the OCR text is written in one go, and opening a text to edit does not go through every line again and again")
def _(b):
    d, lines = _statement(); p = d[0]; bad = []
    size = len(p.read_contents()); n = sum(len(g["items"]) for g in p.get_cdrawings())
    with _meter() as got:
        ocr.add_ocr_layer(p, lines)
    x = heavy.new(d, b"0 0 m 1 1 l S\n" * 20_000)
    if d.xref_stream_raw(x)[:2] != b"\x78\x9c" or d.xref_stream(x) != b"0 0 m 1 1 l S\n" * 20_000:      # 78 9c = บีบระดับ 6 (ระดับ 9 ของ MuPDF = 78 da ช้ากว่า 10 เท่า)
        bad.append("new content is squeezed the slow way")
    if size < 2_500_000 or n < 40_000:
        bad.append(f"the made-up page is too light: {size} bytes, {n} lines")
    if got.get("count", 0) > 1:
        bad.append(f"writing {len(lines)} lines read the whole page {got['count']} times")
    if [ln["text"] for ln in lines] != [t for t in p.get_text().split("\n") if t.strip()]:
        bad.append("the text on the page is not what was read")
    k0, paras = _calls(lambda: T.paragraphs_on_page(p)); pa = min(paras, key=lambda q: q.bbox.y0); ed = T.BlockEditor(d, pa)
    with _meter() as open_:
        k1, _x = _calls(lambda: ed.layout(pa.text, T.BlockOptions()))
    if open_.get("lines", 0) > 1 or k1 > n * 12 or k0 > n * 6:
        bad.append(f"{n} lines on the page: reading the text takes {k0} calls, opening it {k1} calls and {open_}")
    return not bad, "; ".join(bad) or f"{size / 1e6:.1f} MB, {n} lines: {k0} / {k1} calls"


@check("typing on such a page: only the first key works on the page, the next keys use what is already known; finishing the edit leaves the lines alone, and the picture on the page stays")
def _(b):
    d, lines = _statement(20); d = _named(d, "fzImg-FPBTbga-BT"); ocr.add_ocr_layer(d[0], lines); pa = _top(d[0]); ed = T.BlockEditor(d, pa); o, bad = T.BlockOptions(), []
    ed.layout(pa.text, o); ed.preview(pa.text + "1", o, 1.0)
    with _meter() as keys:
        for t in ("12", "123", "12", "1"):
            ed.layout(pa.text + t, o); ed.preview(pa.text + t, o, 1.0)
    if _again(keys, 4):
        bad.append(f"4 more keys went through the whole page again: {keys}")
    head = [d.xref_stream(x) for x in d[0].get_contents()[:-1]]
    with _meter() as end:
        r = ed.commit(pa.text + " 77", o)
    if any(end.get(k) for k in ("parse", "filter", "squeeze", "lines")):
        bad.append(f"finishing the edit went through the whole page: {end}")
    now = [d.xref_stream(x) for x in d[0].get_contents()]
    if now[:len(head)] != head:
        size = lambda q: [len(x or b"") for x in q]; at = next((i for i, (x, y) in enumerate(zip(head, now)) if x != y), len(now))
        bad.append(f"the drawn letters were written again: pieces {size(head)} -> {size(now)}, piece {at} {(head[at] or b'')[:40]} -> {(now[at] or b'')[:40] if at < len(now) else None}, "
                   f"{end}, MuPDF: {pymupdf.TOOLS.mupdf_warnings()[-300:]!r}")
    e = pymupdf.open("pdf", keepall.packed(d)); pix = e[0].get_pixmap()
    if len(e[0].get_images()) != 1 or pix.pixel(570, 40) != (0, 130, 90):
        bad.append(f"the picture is gone: {len(e[0].get_images())} images, colour {pix.pixel(570, 40)}")
    if "DETAILS) 77" not in e[0].get_text() or not r.ok:
        bad.append(f"text after the edit: {e[0].get_text()[:60]!r} {r.message}")
    pa = _top(e[0]); ed = T.BlockEditor(e, pa); ed.layout(pa.text, o); ed.preview(pa.text + "8", o, 1.0)      # บันทึกแล้วเปิดใหม่: เนื้อถูกต่อเป็นชิ้นเดียว
    with _meter() as again:
        ed.preview(pa.text + "88", o, 1.0); ed.commit(pa.text + "88", o)
    if _again(again, 1) or "77" not in e[0].get_text():
        bad.append(f"after saving and opening again: {again}, {e[0].get_text()[:60]!r}")
    d, lines = _statement(20); ocr.add_ocr_layer(d[0], lines)                       # ข้อความอื่นทับอยู่คนละชั้น: ต้องแยกชั้นของท่อนข้อความ ไม่ใช่ของทั้งหน้า
    d[0].insert_text((150, 43), "STAMP", fontsize=16); pa = next(q for q in T.paragraphs_on_page(d[0]) if "SAMPLE" in q.text); ed = T.BlockEditor(d, pa)
    with _meter() as over:
        ed.commit(pa.text + " 5", o)
    if any(over.get(k) for k in ("parse", "filter", "squeeze")) or "STAMP" not in d[0].get_text() or "DETAILS) 5" not in d[0].get_text():
        bad.append(f"another text lies over it: {over}, {d[0].get_text()[-80:]!r}")
    d, lines = _statement(20); first = d[0].get_contents()                          # ท่อนลายเส้นยกออกไม่ได้ (ตั้งสีค้างไว้ให้ส่วนที่เหลือ): ตัวแรกช้า ตัวต่อไปต้องไม่ช้า
    d.xref_set_key(d[0].xref, "Contents", "[" + " ".join(f"{x} 0 R" for x in [*first, heavy.new(d, b"0.1 g")]) + "]"); ocr.add_ocr_layer(d[0], lines)
    d[0].set_contents(heavy.new(d, b"0 0.2 0 rg\n" + d[0].read_contents())); pa = _top(d[0]); ed = T.BlockEditor(d, pa); ed.layout(pa.text, o)
    with _meter() as one:
        ed.preview(pa.text + "1", o, 1.0)
    with _meter() as more:
        ed.preview(pa.text + "12", o, 1.0); ed.preview(pa.text + "123", o, 1.0)
    if heavy._split(d[0]) or not one.get("filter") or _again(more, 2):
        bad.append(f"lines that cannot be set aside: first key {one}, 2 more keys {more}")
    return not bad, "; ".join(bad) or f"first save {len(keepall.packed(e)) // 1000} kB"


@check("pushing the content down, covering a part and moving a picture on such a page: a line that does not change is passed on as it is, not taken apart and built again")
def _(b):
    from . import blackout, objects, shove
    d, lines = _statement(24); ocr.add_ocr_layer(d[0], lines); data = d.tobytes(); n = sum(len(g["items"]) for g in d[0].get_cdrawings()); bad, out = [], []

    def move(d):
        pic = objects.image_objects(d[0])[0]; objects.move_object(d[0], pic, pic.rect + (-9, 9, -9, 9))
    for name, most, act in (("push down", 30, lambda d: shove.shove(d[0], 200, 700, 12)), ("cover", 40, lambda d: blackout.black_out(d[0], pymupdf.Rect(60, 200, 300, 212))), ("move a picture", 15, move)):
        d = pymupdf.open("pdf", data); k, _r = _calls(lambda: act(d)); out.append(f"{name} {k / n:.0f}")
        if k > most * n or len(d[0].get_text()) < len(lines) * 60:
            bad.append(f"{name}: {k / n:.0f} calls for each line of the page (up to {most}), {len(d[0].get_text())} letters")
    d = pymupdf.open("pdf", data); ink = lambda p, y: p.get_pixmap(dpi=144, clip=pymupdf.Rect(0, y, 612, y + 90)).samples
    was = ink(d[0], 230); shove.shove(d[0], 200, 700, 12); now = ink(d[0], 242); off = sum(abs(p - q) > 40 for p, q in zip(was, now))
    if off > 0:
        bad.append(f"pushed letters look different at {off} spots")
    return not bad, "; ".join(bad) or "calls for each line: " + ", ".join(out)


@check("a long paragraph on such a page: opening it, the lines that move along when it grows, and replacing words in it read the page a few times, not once for every line")
def _(b):
    from . import find
    d, lines = _statement(24); ocr.add_ocr_layer(d[0], lines); data = d.tobytes(); bad, o = [], T.BlockOptions(); pa = max(T.paragraphs_on_page(d[0]), key=lambda q: len(q.lines))
    with _meter() as open_:
        ed = T.BlockEditor(d, pa)
    at = pa.text.index("-26") + 3; long = pa.text[:at] + " MORE" * 14 + pa.text[at:]
    with _meter() as grow:
        r = ed.commit(long, o)
    moved = [x.line for x in r.plan.rows if x.line >= 0 and x.dy]; left = [t for t in d[0].get_text().split() if t != "MORE"]
    if len(pa.lines) < 20 or len(moved) < 12 or sorted(left) != sorted(w for ln in lines for w in ln["text"].split()):
        bad.append(f"{len(pa.lines)} lines, {len(moved)} moved, {len(left)} words")
    if open_.get("look", 0) > 1 or grow.get("look", 0) > 8 or grow.get("count", 0) > 8:
        bad.append(f"opening {len(pa.lines)} lines: {open_}; moving {len(moved)} lines: {grow}")
    d = pymupdf.open("pdf", data); hits = find.find(find.read_page(d[0]), 0, "A", True); hits = [hits[0], *hits[-3:]]; find.locate(d[0], hits, "A", True)      # หัวเรื่อง + ในย่อหน้ายาว
    with _meter() as swap:
        got = find.replace(d, hits, "A", "$", lambda *a: True, True)
    if len(got.done) != 4 or d[0].get_text().count("$") != 4 or swap.get("lines", 0) > 3 or swap.get("look", 0) > 12:
        bad.append(f"replacing {len(got.done)} words: {swap}")
    return not bad, "; ".join(bad) or f"{len(pa.lines)} lines, {len(moved)} moved: {open_} {grow}; replace {swap}"


_LOGO = b"q 0.9 0.2 0.1 rg 30 230 40 25 re f Q\n"


def _shapes() -> list:
    """หน้าแบบต่างๆ: (ชื่อ, เนื้อหน้าเป็นชิ้นๆ, ยกท่อนแรกออกได้ไหม). ข้อความคือ EDIT ME กับ NEXT LINE."""
    ink = b"q 0 0.4 0.8 rg " + b" ".join(b"%d %d 3 3 re f" % (20 + 7 * (i % 40), 60 + 5 * (i // 40)) for i in range(400)) + b" Q\n"
    say = b"q BT /F1 14 Tf 30 200 Td (EDIT ME) Tj ET Q\nq BT /F1 14 Tf 30 180 Td (NEXT LINE) Tj ET Q\n"
    return [("apart", [_LOGO + ink, say], True), ("one piece", [_LOGO + ink + say], True), ("many pieces", [_LOGO, ink, b"q\n", b"Q\n", say], True),
            ("picture first", [b"q 40 0 0 40 240 220 cm /Im1 Do Q\n" + ink, say], True), ("half clear", [b"q /G1 gs " + ink + b"Q\n", say], True),
            ("pictures that swap names", [b"q 40 0 0 40 240 220 cm /Im1 Do Q\n" + ink, b"q 30 0 0 30 240 20 cm /Im2 Do Q q /Fm1 Do Q\n" + say], True), ("words first", [say + ink], False), ("words inside", [b"q 1 0 0 1 5 5 cm\n" + ink + say + b"Q\n"], False),
            ("moved for good", [b"1 0 0 1 4 4 cm\n" + ink, say], False), ("colour for good", [b"0 0.5 0 rg\n" + ink, say], False),
            ("clipped after", [ink + b"25 60 200 160 re W n\n", say], True), ("open group", [b"q 1 0 0 1 3 3 cm " + ink, say + b"Q\n"], False),
            ("layer", [b"/OC /L1 BDC " + ink + b"EMC\n", say], True), ("layer left open", [b"/OC /L2 BDC " + ink, say + b"EMC\n"], False),
            ("layer across", [b"q /OC /L2 BDC " + ink + b"Q\n", say + b"EMC\n"], False), ("words in a form", [ink, b"q /Fm1 Do Q\n" + ink, say], True), ("picture written in", [ink + b"BI /W 8 /H 1 /BPC 8 /CS /G ID ab q Q c EI\n" + say], True), ("name with q Q in it", [ink + b"/A << /T (ab q Q c) >> BDC EMC\n" + say], True),
            ("odd string", [b"/A << /T (q Q) >> BDC " + ink + b"EMC\n", say], False)]


def _shaped(parts: list) -> pymupdf.Document:
    d = pymupdf.open(); d.new_page(width=300, height=280); tmp = d.new_page(width=300, height=280)
    new = lambda head, data: (x := d.get_new_xref(), d.update_object(x, head), d.update_stream(x, data))[0]
    im = []
    for rgb in ((200, 0, 200), (0, 120, 60)):
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8)); pix.set_rect(pix.irect, rgb); im.append(tmp.insert_image(pymupdf.Rect(0, 0, 9, 9), pixmap=pix))
    font = d.get_new_xref()
    d.update_object(font, "<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>")
    form = new(f"<</Type/XObject/Subtype/Form/BBox[0 0 300 280]/Resources<</Font<</F1 {font} 0 R>>>>>>", b"BT /F1 9 Tf 200 100 Td (IN A FORM) Tj ET")
    res = d.get_new_xref(); d.update_object(res, f"<</Font<</F1 {font} 0 R>>/XObject<</Im1 {im[0]} 0 R/Im2 {im[1]} 0 R/Fm1 {form} 0 R>>/ExtGState<</G1<</ca 0.5/CA 0.5>>>>/Properties<</L1 {d.add_ocg('off', on=False)} 0 R/L2 {d.add_ocg('on')} 0 R>>>>")      # L1 ปิดอยู่: ทะเบียนหาย = เส้นโผล่
    for i in range(2):                                  # ทะเบียนของหน้าใช้ร่วมกันสองหน้า
        d.xref_set_key(d.page_xref(i), "Resources", f"{res} 0 R")
        d.xref_set_key(d.page_xref(i), "Contents", "[" + " ".join(f"{new('<<>>', c)} 0 R" for c in parts) + "]")
    return pymupdf.open("pdf", d.tobytes())


@check("setting the drawn part of a page aside while a text is edited, moved or deleted gives the same page as working on all of it, however the page is written; a part that changes how the rest looks is never set aside")
def _(b):
    from .textmove import delete_paragraph, move_paragraph
    bad, keep, n = [], heavy.LEAST, 0

    def edit(d):
        pa = _top(d[0]); T.BlockEditor(d, pa).commit(pa.text + "\nMORE", T.BlockOptions())
    acts = {"edit": edit, "delete": lambda d: delete_paragraph(d, _top(d[0])), "move": lambda d: move_paragraph(d, _top(d[0]), 60, 9),
            "twice": lambda d: (edit(d), edit(d))}
    try:
        for name, parts, able in _shapes():
            heavy.LEAST = 100; d = _shaped(parts)
            if (heavy._split(d[0]) is not None) != able:
                bad.append(f"{name}: {'not ' if able else ''}set aside"); continue
            for what, act in acts.items():
                seen = []
                for least in (10 ** 9, 100):
                    heavy.LEAST = least; d = _shaped(parts); other = d[1].get_pixmap(dpi=110).samples; act(d); d = pymupdf.open("pdf", keepall.packed(d)); n += 1
                    if d[1].get_pixmap(dpi=110).samples != other:
                        bad.append(f"{name}, {what}: the other page changed")
                    seen.append((d[0].get_pixmap(dpi=110).samples, d[0].get_text(), sorted({x[0] for x in d[0].get_images()}).__len__(), len(d[0].get_fonts())))
                was, now = seen
                if was[1:3] != now[1:3]:
                    bad.append(f"{name}, {what}: {was[1:]} -> {now[1:]}")
                far = max((abs(x - y) for x, y in zip(was[0], now[0])), default=255) if was[0] != now[0] else 0
                if far > 2:
                    bad.append(f"{name}, {what}: looks different ({far})")
    finally:
        heavy.LEAST = keep
    return not bad, "; ".join(bad[:6]) or f"{n} pages"
