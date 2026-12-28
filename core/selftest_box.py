"""เทสต์กรอบข้อความในโหมดแก้ไข: ลูกศรปรับขนาด 4 ด้าน และข้อความที่วางทับ/ชิดกันต้องไม่หาย.
ลากด้วยเหตุการณ์เมาส์จริงทั้งหมด. ข้อมูลในเทสต์แต่งขึ้น. ลงทะเบียนกับชุดเดียวกับ core/selftest_gui.py."""
from __future__ import annotations

import random
import re

import pymupdf

from . import boxsize as BS
from .paths import app_dir
from .selftest_gui import check
from .textedit import BlockEditor, BlockOptions, lines_on_page, paragraphs_on_page

FONT = app_dir() / "fonts" / "Sarabun-Regular.ttf"      # ในโปรแกรมที่แพ็กแล้ว โฟลเดอร์ fonts อยู่ข้าง .exe ไม่ใช่ข้างโค้ด
REMARK = "REMARK: CHANGE FROM OCEAN STAR 98 V.0123N ETD 02/01/2030 DUE TO VESSEL OMIT AT PORT"
TERMS = "PLEASE NOTIFY MORE THAN 7 DAYS BEFORE CLOSING. FOR MORE THAN 10 TEUS, PLEASE NOTIFY 14 DAYS BEFORE ETD DATE."
THAI = "บริษัทฯ ขอแจ้งให้ท่านทราบว่าเรือออกจากท่าล่าช้ากว่ากำหนดเนื่องจากสภาพอากาศไม่เอื้ออำนวย กรุณาตรวจสอบวันที่เรือเข้าอีกครั้งก่อนนัดรถไปรับตู้สินค้า"


def _doc(*texts, w=595, h=700) -> pymupdf.Document:
    """texts = (x, y, ข้อความ[, ขนาด]) • เส้นตารางใต้ y = 230."""
    d = pymupdf.open(); p = d.new_page(width=w, height=h); p.insert_font("sb", fontfile=str(FONT))
    for x, y, t, *s in texts:
        p.insert_text((x, y), t, fontname="sb", fontsize=s[0] if s else 11)
    return d


def _form() -> pymupdf.Document:
    d = _doc((45, 120, "CLOSING TIME / CUT-OFF :"), (205, 120, "01/01/2030 10:00"), (345, 120, "SI CUT OFF :"), (45, 160, "ABOVE MARK"), (45, 200, REMARK),
             (45, 230, "TERMS AND CONDITIONS"), (45, 250, "END OF PAGE MARK"))
    p = d[0]
    for y in (100, 130, 210):
        p.draw_line((40, y), (555, y), width=0.8)
    for x in (200, 340):
        p.draw_line((x, 100), (x, 130), width=0.5)
    return d


def _find(where, key):
    return next((p for p in where if key in p.text), None)


def _words(page) -> list:
    return sorted(page.get_text().split())


def _rules(page) -> list:
    return sorted(round(d["rect"].y0, 1) for d in page.get_drawings() if d["rect"].height < 1 and d["rect"].width > 100)


def _pull(d, pa, side, dx, dy):
    """ปรับกรอบด้วยขั้นตอนเดียวกับ BoxDrag -> (BlockOptions, BlockResult, แผนที่เห็นตอนลาก)."""
    ed, cell, f = BlockEditor(d, pa), any(ln.cell for ln in pa.lines), pa.frame
    tall = pa.box[3] if pa.box else 0
    o = BlockOptions(push=not cell, fit=cell, size_k=pa.kept.full if pa.kept and pa.kept.full > 1.001 else 1.0, box=pa.box or (f.x0, f.y0, f.x1, tall))
    pl = ed.layout(pa.text, o)[1]
    o.box = BS.pull(f, side, dx, dy, tall, (pl.least, pa.bbox.height), d[0].rect)[0]
    live = ed.layout(pa.text, o)[1]
    return o, ed.commit(pa.text, o), live


# ------------------------------------------------------------------ ตัวหนังสือไม่หาย
@check("text box moved over other words and away again: both stay, also when it is deleted or typed in while it lies on top")
def _(b):
    from .textmove import delete_paragraph, move_paragraph
    bad = []
    under, mine = "UNDER TEXT THAT MUST STAY 0123", "MOVE ME PLEASE"
    for name, dx, dy in (("shifted", 10, 99), ("same start", 0, 100), ("between", 14, 96), ("exactly on it", 0, 100.05)):
        for way in ("away", "delete", "type"):
            d = _doc((60, 100, mine), (60, 200, under), (60, 300, "THIRD LINE HERE"))
            move_paragraph(d, _find(paragraphs_on_page(d[0]), "MOVE"), dx, dy)
            pa = _find(paragraphs_on_page(d[0]), "MOVE")
            if pa is None:
                bad.append(f"{name}: box not found on top"); continue
            if way == "away":
                move_paragraph(d, pa, -dx, -dy); want = [*mine.split(), *under.split()]
            elif way == "delete":
                delete_paragraph(d, pa); want = under.split()
            else:
                r = BlockEditor(d, pa).commit("NEW", BlockOptions(push=False)); want = ["NEW", *under.split()]
                if not r.ok:
                    bad.append(f"{name}: {r.message}")
            got = _words(pymupdf.open("pdf", d.tobytes(garbage=4))[0])
            if got != sorted([*want, "THIRD", "LINE", "HERE"]):
                bad.append(f"{name}, {way}: {got}")
            raw = pymupdf.open("pdf", d.tobytes(garbage=4))
            left = [x for x in range(1, raw.xref_length()) if raw.xref_get_key(x, "Subtype")[1] == "/Form" and re.search(rb"T[jJ]", raw.xref_stream(x) or b"")]
            if way == "delete" and left:
                bad.append(f"{name}: the deleted text still lies in the file")
    # กล่องหลายบรรทัด บางบรรทัดมีตัวเดียว (":") ทับข้อความอื่น; กล่องที่หัวเกยท้ายข้อความอื่นในแถวเกือบเดียวกัน
    d = _doc((60, 100, "CUT OFF :"), (45, 126.4, "PAPERLESS CODE"), (300, 300, "THE EDGE"))
    on = _find(paragraphs_on_page(d[0]), "CUT")
    for right in (-3, -20):                              # ลากสองครั้ง: ":" ตกบรรทัดก่อน แล้วเลื่อนลงอีก = อยู่ชั้นของตัวเอง
        x0, y0, x1, _y1 = on.box or tuple(on.frame)
        o = BlockOptions(push=False, box=(x0, y0, x1 + right, 0))
        new = BS.keep(on, on.text, o, BlockEditor(d, on).commit(on.text, o))
        on = next((q for q in BS.apply(paragraphs_on_page(d[0]), [new]) if q.kept is new), None)
        if on is None:
            return False, "the narrow box is not found on top of the other text"
    if len(on.lines) != 3:
        bad.append(f"the narrow box has {len(on.lines)} lines, not 3")
    delete_paragraph(d, on)
    if _words(d[0]) != ["CODE", "EDGE", "PAPERLESS", "THE"]:
        bad.append(f"box with a line of one character, delete: {_words(d[0])}")
    d = _doc((60, 100, "PREPARED BY"), (100, 200, "ON THE EDGE")); end = max(ln.bbox.x1 for ln in lines_on_page(d[0]) if "EDGE" in ln.text)
    move_paragraph(d, _find(paragraphs_on_page(d[0]), "PREP"), end - 7 - 60, 99)
    if sorted(q.text for q in paragraphs_on_page(d[0])) != ["ON THE EDGE", "PREPARED BY"]:
        bad.append(f"box over the end of another line reads as {[q.text for q in paragraphs_on_page(d[0])]}")
    d = _doc((60, 100, "9876543210"), (60, 200, "0123456789"))               # ตัวเลขกว้างเท่ากันทุกตัว: ทับกันพอดีทุกตำแหน่ง ต่างกันแค่ตัวอักษร
    move_paragraph(d, _find(paragraphs_on_page(d[0]), "987"), 0, 100)
    pa = next((q for q in paragraphs_on_page(d[0]) if "987" in q.text), None)
    if pa is None:
        bad.append("digits: box not found on top")
    else:
        delete_paragraph(d, pa)
        if _words(d[0]) != ["0123456789"]:
            bad.append(f"digits exactly on digits, delete: {_words(d[0])}")
    return not bad, "; ".join(bad)[:900]


@check("words filled in on a form's ____ or .... line: delete, move, type or resize them, the form's own text stays; a word written twice to look bold goes as one")
def _(b):
    from .textmove import delete_paragraph, move_paragraph
    bad, forms = [], ("CONSIGNEE NAME: ______________________________", "............................................................", "PAYMENT TERMS THIRTY DAYS AFTER THE INVOICE DATE")
    for t in forms:
        for name in ("SAMPLE NAME", "ท่าเรือตัวอย่าง"):
            blank = _doc((60, 200, t), (60, 300, "LAST LINE HERE"))
            see = blank[0].get_pixmap(clip=(0, 180, 595, 215)).samples
            for way in ("delete", "move", "type", "narrow"):
                d = _doc((60, 200, t), (110, 198.6, name), (60, 300, "LAST LINE HERE"))
                pa = next((q for q in paragraphs_on_page(d[0]) if q.text.strip() == name), None)
                if pa is None:
                    bad.append(f"{name} on {t[:9]}: not a box of its own"); continue
                if way == "delete":
                    delete_paragraph(d, pa)
                elif way == "move":
                    move_paragraph(d, pa, 20, 60)
                elif way == "type":
                    BlockEditor(d, pa).commit("OTHER", BlockOptions())
                else:
                    _pull(d, pa, "r", -30, 0)
                got = d[0].get_text()
                if way in ("delete", "move") and d[0].get_pixmap(clip=(0, 180, 595, 215)).samples != see:
                    bad.append(f"{name} on {t[:9]}, {way}: the form does not look like the empty form")
                if t not in got.replace("\n", " ") or "LAST LINE HERE" not in got or (way != "narrow" and (name in got) != (way == "move")) or way == "type" and "OTHER" not in got:
                    bad.append(f"{name} on {t[:9]}, {way}: {got.split(chr(10))}")
    d = _doc((60, 200, "TOTAL AMOUNT"), (60.3, 200, "TOTAL AMOUNT"), (60, 300, "LAST LINE HERE"))
    delete_paragraph(d, _find(paragraphs_on_page(d[0]), "TOTAL"))
    if "TOTAL" in d[0].get_text():
        bad.append("a word written twice to look bold: one of the two stays after deleting")
    return not bad, bad[:4] or "ok"


@check("lines set tightly under each other: typing more lines pushes the ones below down, none is lost or cut")
def _(b):
    def ink(page, y):
        pm = page.get_pixmap(matrix=pymupdf.Matrix(3, 3), clip=(50, y - 16, 400, y + 5.5), colorspace=pymupdf.csGRAY)
        return sum(255 - v for v in pm.samples) / 255
    bad, words = [], ("ที่นี่ปี้ชั้นฝั่งนั้นปั๊มน้ำ", "THIRD gyj LINE", "ผู้ที่อยู่ชั้นที่ 3 ญฐฎฏ")
    alone = [ink(_doc((60, 200, t, 12))[0], 200) for t in words]
    for lead in (0.9, 1.0, 1.15, 1.35):
        d = _doc(*[(60, 100 + 12 * lead * i, t, 12) for i, t in enumerate(("ABOVE LINE", *words))])
        first = min(lines_on_page(d[0]), key=lambda ln: ln.origin.y)
        from .textedit import Paragraph, _erase
        r = BlockEditor(d, Paragraph(0, [first], [])).commit("ABOVE LINE\nX\nX\nX", BlockOptions())
        rows = sorted(lines_on_page(d[0]), key=lambda ln: ln.origin.y)
        if [ln.text for ln in rows] != ["ABOVE LINE", "X", "X", "X", *words] or not r.ok:
            bad.append(f"{lead}: {[ln.text for ln in rows]}"); continue
        for ln, want in zip(rows[-3:], alone):               # วัดหมึกทีละบรรทัด: วรรณยุกต์บนไม่ถูกตัดหัว
            one = pymupdf.open("pdf", d.tobytes())
            _erase(one[0], [m for m in lines_on_page(one[0]) if abs(m.origin.y - ln.origin.y) > 1])
            got = ink(one[0], ln.origin.y)
            if abs(got - want) > want * 0.02:
                bad.append(f"{lead}: {ln.text} ink {got:.0f} of {want:.0f}")
    return not bad, "; ".join(bad)[:900]


@check("text grows down to a ruled line: the line moves down with what is below it, once; the text never lies on it")
def _(b):
    bad = []
    for gap, wide, drawn in ((10, 0.8, "one by one"), (4, 0.8, "one by one"), (6, 2, "one by one"), (4, 0.8, "with the line above"), (7, 1.5, "with the line above")):
        d = _doc((45, 160, "ABOVE MARK"), (45, 200, REMARK), (45, 230, "TERMS AND CONDITIONS"), (45, 250, "END OF PAGE MARK"))
        sh = d[0].new_shape()
        for y in (170, 200 + gap):
            sh.draw_line((40, y), (555, y))
            if drawn == "one by one":
                sh.finish(width=wide)
        if drawn != "one by one":
            sh.finish(width=wide)
        sh.commit()
        see = lambda: sorted({round(q.y, 1) for c in d[0].get_cdrawings() for it in c["items"] if it[0] == "l" for q in (pymupdf.Point(it[1]),)})
        pa, was = _find(paragraphs_on_page(d[0]), "REMARK"), see()
        r = BlockEditor(d, pa).commit(pa.text + "\nSECOND\nTHIRD", BlockOptions())
        now, low = see(), max(ln.origin.y for ln in lines_on_page(d[0]) if ln.text == "THIRD")
        if not (r.ok and r.pushed > 5 and len(now) == len(was) == 2 and now[0] == was[0] and abs(now[1] - was[1] - r.pushed) < 0.2 and now[1] > low):
            bad.append(f"line {gap} pt below, {wide} pt wide, {drawn}: {was} -> {now}, pushed {r.pushed:.1f}, text ends {low:.1f}")
    # แถบที่ดันกว้างทั้งหน้า: ของคอลัมน์ขวาที่อยู่ต่ำกว่าต้องลงไปด้วย ไม่งั้นถูกทับ
    d = _doc((45, 200, "SHORT NOTE HERE THAT WRAPS"), (45, 230, "LEFT END"), (400, 245, "SIGN HERE"), (400, 262, "DATE"))
    y = lambda: {ln.text: round(ln.origin.y, 1) for ln in lines_on_page(d[0])}
    was, pa = y(), _find(paragraphs_on_page(d[0]), "SHORT")
    r = _pull(d, pa, "r", -110, 0)[1]
    if {round(y()[k] - was[k] - r.pushed, 1) for k in ("LEFT END", "SIGN HERE", "DATE")} != {0} or r.pushed < 5:
        bad.append(f"side column: {was} -> {y()}, pushed {r.pushed:.1f}")
    return not bad, "; ".join(bad)[:900]


def _framed(kind: str) -> pymupdf.Document:
    """ข้อความในกรอบ 2 ช่อง แบบที่โปรแกรมต่างๆ วาดเส้น."""
    d = _doc((50, 60, "ABOVE"), (50, 100, "REMARK: goods are received in good order"), (50, 150, "BELOW"), (300, 150, "SIDE"), (50, 260, "FOOT"), w=420, h=330)
    p, x0, y0, y1, yb, x1 = d[0], 40, 80, 112, 170, 380
    segs = [((x0, y), (x1, y)) for y in (y0, y1, yb)] + [((x, y0), (x, yb)) for x in (x0, x1)]
    rects = [(x0, y0, x1, y1), (x0, y1, x1, yb)]
    sh = p.new_shape()
    if kind == "each line":
        for q in segs:
            sh.draw_line(*q); sh.finish(width=0.8)
    elif kind == "all lines at once":
        for q in segs:
            sh.draw_line(*q)
        sh.finish(width=0.8)
    elif kind == "each box":
        for q in rects:
            sh.draw_rect(q); sh.finish(width=0.8)
    elif kind == "one box":
        sh.draw_rect(rects[0]); sh.finish(width=0.8)
    elif kind == "all boxes at once":
        for q in rects:
            sh.draw_rect(q)
        sh.finish(width=0.8)
    elif kind == "thin fills":
        for (a, b), (c, e) in segs:
            sh.draw_rect((a, b, max(c, a + 0.8), max(e, b + 0.8)))
        sh.finish(color=None, fill=(0, 0, 0))
    else:                                                # พื้นสี ไม่มีเส้น
        sh.draw_rect(rects[0]); sh.finish(color=None, fill=(0.8, 0.9, 1)); sh.draw_rect(rects[1]); sh.finish(color=None, fill=(1, 0.9, 0.7))
    sh.commit(overlay=False)
    return pymupdf.open("pdf", d.tobytes())


@check("text inside a frame or a shaded box grows: the frame grows with it like a table row, no line is crossed, broken or doubled, and shrinks back exactly")
def _(b):
    bad = []
    for kind in ("each line", "all lines at once", "each box", "one box", "all boxes at once", "thin fills", "shaded"):
        d = _framed(kind); see = lambda: d[0].get_pixmap(dpi=72)
        was, pa = see(), _find(paragraphs_on_page(d[0]), "REMARK")
        o, r, _live = _pull(d, pa, "r", -140, 0)
        now, n = see(), round(r.pushed)
        row = lambda pic, y: bytes(pic.samples[y * pic.stride:(y + 1) * pic.stride])
        far = lambda a, z: sum(abs(p - q) > 90 for p, q in zip(a, z))
        if not r.ok or r.pushed < 10 or r.overlap:
            bad.append(f"{kind}: {r.message}"); continue
        grown, last = _find(paragraphs_on_page(d[0]), "REMARK"), 0
        last = max(ln.origin.y for ln in lines_on_page(d[0]) if ln.origin.x < 60 and 95 < ln.origin.y < 112 + n)
        edge = [y for y in range(int(last) + 1, 112 + n + 3) if sum(p != q for p, q in zip(row(now, y), row(was, 84))) > 300]
        if not edge or abs(edge[0] - 112 - r.pushed) > 1.6 or edge[0] < last:
            bad.append(f"{kind}: bottom of the frame at {edge[:2]}, text ends {last:.0f}, pushed {r.pushed:.1f}")
        sides = [y for y in range(82, (110 if kind == "one box" else 168) + n) if kind != "shaded" and not all(min(now.pixel(x + k, y)[0] for k in (-1, 0, 1)) < 200 for x in (40, 380))]
        if sides:
            bad.append(f"{kind}: side lines broken at {sides[:4]}")
        new = BS.keep(pa, pa.text, o, r)
        back = next((q for q in BS.apply(paragraphs_on_page(d[0]), [new]) if q.kept is new), None)
        if grown is None or back is None:
            bad.append(f"{kind}: box lost"); continue
        _pull(d, back, "r", 140, 0)
        if (n := far(see().samples, was.samples)) > 40:
            bad.append(f"{kind}: made wide again, {n} dots differ from the first page")
    return not bad, "; ".join(bad)[:900]


@check("what is below moves inside the file itself: words, pictures, clipped table cells (Word) and forms move as one, moved back = the same page")
def _(b):
    from .shove import shove
    bad = []
    cell = lambda x, y, w, h, t: f"q {x} {700 - y - h} {w} {h} re W* n BT /helv 11 Tf 1 0 0 1 {x + 5} {700 - y - 14} Tm ({t}) Tj ET Q"
    raw = "\n".join([cell(50, 80, 200, 20, "TOP CELL"), cell(50, 105, 200, 20, "MOVE CELL"), cell(260, 105, 200, 120, "TALL CELL"), "q 260 475 200 120 re W* n BT /helv 11 Tf 1 0 0 1 265 480 Tm (TALL CELL END) Tj ET Q",
                     "BT /helv 11 Tf 14 TL 55 560 Td (LINE A) Tj T* (LINE B) Tj (LINE C) ' 90 Tz 0 -14 Td [(LI) -200 (NE D)] TJ ET",
                     "q 1 0 0 -1 0 700 cm BT /helv 1 Tf 11 0 0 -11 55 215 Tm (UPSIDE) Tj ET Q", "q 0 0 1 rg 300 520 40 30 re W n 280 510 90 60 re f Q", "0.8 w 50 470 m 460 470 l S"])
    for deep in range(3):
        d = pymupdf.open(); p = d.new_page(width=500, height=700); p.insert_font("helv")
        pic = pymupdf.Pixmap(pymupdf.csGRAY, (0, 0, 8, 8), False); pic.clear_with(90); p.insert_image((100, 180, 130, 210), pixmap=pic)
        x = d.get_new_xref(); d.update_object(x, "<<>>"); d.update_stream(x, p.read_contents() + b"\n" + raw.encode()); p.set_contents(x)
        for _k in range(deep):                           # ซ้อนอยู่ในฟอร์ม (ไฟล์ที่รวม/พิมพ์มา)
            o = pymupdf.open(); o.new_page(width=500, height=700).show_pdf_page(pymupdf.Rect(0, 0, 500, 700), d, 0); d = pymupdf.open("pdf", o.tobytes())
        see = lambda: d[0].get_pixmap(dpi=72).samples
        was, n = see(), 500 * 3
        if not shove(d[0], 102, 260, 26):
            bad.append(f"level {deep}: refused"); continue
        now = see(); far = lambda a, z: sum(abs(p - q) > 90 for p, q in zip(a, z))
        if far(was[:101 * n], now[:101 * n]) or far(was[104 * n:258 * n], now[130 * n:284 * n]) > 30:
            bad.append(f"level {deep}: above differs {far(was[:101 * n], now[:101 * n])}, moved part differs {far(was[104 * n:258 * n], now[130 * n:284 * n])}")
        if not shove(d[0], 128, 286, -26) or far(was, see()):
            bad.append(f"level {deep}: moved back is not the same page")
        # แถบจบกลางช่องตาราง: ข้อความท้ายช่องที่ไม่ได้เลื่อนต้องไม่โดนกรอบตัดขอบบัง
        tail = lambda a: b"".join(a[y * n + 260 * 3:(y + 1) * n] for y in range(211, 224))
        if not shove(d[0], 102, 190, -26) or tail(was) != tail(see()):
            bad.append(f"level {deep}: text below the moved part is hidden")
    return not bad, "; ".join(bad)[:900]


@check("the same box dragged ten times: the file does not grow with every drag and typing still uses the font in the file")
def _(b):
    from .textmove import move_paragraph
    d, size, bad = _doc((60, 100, REMARK), (60, 300, THAI)), [], []          # บรรทัดไทยยาวเลยขอบกระดาษ: ส่วนที่มองไม่เห็นต้องไม่ติดไปกับกล่องที่ย้าย
    words = _words(d[0])
    get = lambda: _find(paragraphs_on_page(d[0]), "REMARK")
    for k in range(10):
        move_paragraph(d, get(), 0, 4 if k % 2 else -4)
        size.append(len(d.tobytes(garbage=4, deflate=True)))
    kind = BlockEditor(d, get()).font_for(get().text)[3]
    if size[-1] > size[1] * 1.03:
        bad.append(f"sizes {size}")
    if kind != "embedded":
        bad.append(f"font: {kind}")
    if _words(d[0]) != words:
        bad.append("words changed")
    # ไฟล์ Print to PDF: ฟอนต์ชั้นนอกกับชั้นในชื่อไม่เหมือนกัน และชื่อที่อ่านได้คือชั้นใน
    d = _doc((60, 100, "PLAIN WORDS")); BlockEditor(d, paragraphs_on_page(d[0])[0]).commit("PLAIN WORD", BlockOptions())
    x = next(f[0] for f in d.get_page_fonts(0) if f[2] == "Type0" and "arabun" in f[3] and f[0] > 6)
    sub = int(d.xref_get_key(x, "DescendantFonts")[1].strip("[]").split()[0])
    d.xref_set_key(x, "BaseFont", "/ABC#20Regular"); d.xref_set_key(sub, "BaseFont", "/ABC-Roman")
    d = pymupdf.open("pdf", d.tobytes()); pa = paragraphs_on_page(d[0])[0]
    if pa.first.font != "ABC-Roman" or (kind := BlockEditor(d, pa).font_for(pa.text)[3]) != "embedded":
        bad.append(f"font inside named differently: {pa.first.font}, {kind}")
    return not bad, "; ".join(bad)


def _uneven(pa) -> str:
    """ย่อหน้าชิดสองขอบ: ช่องว่างในแถวเดียวกันต้องกว้างเท่ากัน (ไม่นับแถวท้าย)."""
    for ln in pa.lines[:-1]:
        g = [ln.at[i + 1] - ln.at[i] for i in range(len(ln.at) - 1) if (ln.lead + ln.text)[i] == " "]
        if g and max(g) - min(g) > 0.6:
            return f"{min(g):.1f} to {max(g):.1f} in {ln.text[:20]!r}"
    return ""


@check("box size, any side, at random: every word stays, the letters keep their size, what you see while dragging is what is saved")
def _(b):
    bad = []
    for seed, body in ((1, REMARK), (2, TERMS), (3, THAI)):
        rnd = random.Random(seed)
        d = pymupdf.open(); p = d.new_page()
        p.insert_htmlbox(pymupdf.Rect(60, 200, 460, 400), f"<p style='font-family:sb;font-size:12px;{'text-align:justify' if seed == 2 else ''}'>{body}</p>",
                         css="@font-face{font-family:sb;src:url(Sarabun-Regular.ttf);}", archive=pymupdf.Archive(str(FONT.parent)))
        p.insert_text((60, 150), "ABOVE", fontsize=11); p.insert_text((60, 430), "BELOW", fontsize=11); p.insert_text((500, 230), "SIDE", fontsize=11)
        p.draw_line((50, 415), (560, 415), width=0.7)
        from .thaitext import fix_new_fonts
        fix_new_fonts(d, 1, [FONT.read_bytes()])
        kept, pa = [], _find(paragraphs_on_page(d[0]), body.split()[0])
        text, z = pa.text, pa.first.size
        for k in range(12):
            side, dx, dy = rnd.choice("lrrltb"), rnd.uniform(-200, 200), rnd.uniform(-50, 50)
            o, r, live = _pull(d, pa, side, dx, dy)
            at = f"{body[:6]} step {k} {side}"
            if not r.ok or [(x.a, x.z, round(x.x, 2), round(x.y, 2)) for x in live.rows] != [(x.a, x.z, round(x.x, 2), round(x.y, 2)) for x in r.plan.rows]:
                bad.append(f"{at}: saved is not what was shown"); break
            new = BS.keep(pa, pa.text, o, r)
            kept = BS.pushed([q for q in kept if q is not pa.kept], r.push) + [new]
            paras = BS.apply(paragraphs_on_page(d[0]), kept)
            pa = next((q for q in paras if q.kept is new), None)
            if pa is None:
                bad.append(f"{at}: box lost"); break
            rest = sorted(" ".join(q.text for q in paras if q is not pa).split())
            wide = max(ln.bbox.x1 for ln in pa.lines) - o.box[2]
            if seed == 2 and (void := _uneven(pa)):
                bad.append(f"{at}: gaps between words in one line {void}"); break
            if pa.text != text or rest != ["ABOVE", "BELOW", "SIDE"] or any(abs(ln.size - z) > 0.2 for ln in pa.lines) or wide > max(2, (o.box[2] - o.box[0]) * 0.04):
                bad.append(f"{at}: text same {pa.text == text}, others {rest}, sizes {[round(ln.size, 1) for ln in pa.lines]}, sticks out {wide:.1f}"); break
        if len(_rules(d[0])) != 1:
            bad.append(f"{body[:6]}: ruled lines {_rules(d[0])}")
    return not bad, "; ".join(bad)[:900]


# ------------------------------------------------------------------ ลากด้วยเมาส์จริงในหน้าต่าง
class _Mouse:
    """เมาส์บนหน้า page ของหน้าต่าง w: ส่งไปที่วิดเจ็ตที่อยู่ใต้จุดนั้นจริง (กล่องพิมพ์ลอยอยู่บนหน้าได้)."""

    def __init__(self, b, w, page=0):
        self.b, self.w, self.page, self.to = b, w, page, None

    @property
    def pw(self):
        return self.w.viewer.pages[self.page]

    def send(self, kind, pos, btn, btns):
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtWidgets import QApplication
        t = self.to or self.pw.childAt(pos.toPoint()) or self.pw
        q = QPointF(t.mapFrom(self.pw, pos)) if t is not self.pw else pos
        QApplication.sendEvent(t, QMouseEvent(kind, q, QPointF(t.mapToGlobal(q)), btn, btns, Qt.NoModifier))
        return t

    def hover(self, pos):
        from PySide6.QtCore import QEvent, Qt
        return self.send(QEvent.MouseMove, pos, Qt.NoButton, Qt.NoButton)

    def press(self, pos):
        from PySide6.QtCore import QEvent, QPointF, Qt
        self.hover(pos); self.to = self.send(QEvent.MouseButtonPress, pos, Qt.LeftButton, Qt.LeftButton); self.at = QPointF(pos)

    def pull(self, dx, dy, steps=5):
        from PySide6.QtCore import QEvent, QPointF, Qt
        for i in range(1, steps + 1):
            self.send(QEvent.MouseMove, self.at + QPointF(dx * i / steps, dy * i / steps), Qt.NoButton, Qt.LeftButton); self.b.pump(4)
        self.at += QPointF(dx, dy)

    def release(self):
        from PySide6.QtCore import QEvent, Qt
        self.send(QEvent.MouseButtonRelease, self.at, Qt.LeftButton, Qt.NoButton); self.to = None; self.b.pump(120)

    def drag(self, pos, dx, dy):
        self.press(pos); self.pull(dx, dy); self.release()

    def para(self, key):
        return _find(self.w.viewer.paras_on(self.page), key)

    def spot(self, key, side):
        from PySide6.QtCore import QPointF
        return QPointF(*BS.middle(self.pw.para_frame(self.para(key)))[side])

    def type_spot(self, side):
        from PySide6.QtCore import QPointF
        return QPointF(*BS.middle(self.pw.live_frame(self.w.viewer.inline))[side])


@check("box arrows: the mouse at the middle of each side shows a left-right or up-down cursor and one label that says what it does")
def _(b):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QPixmap
    w = b.win(_form(), mode="edittext"); m = _Mouse(b, w); bad, tags = [], []
    real = type(m.pw)._tag
    type(m.pw)._tag = staticmethod(lambda p, r, text, up=0: (tags.append(text), real(p, r, text, up))[1])
    try:
        def labels():
            tags.clear(); pm = QPixmap(m.pw.size()); m.pw.render(pm); return list(tags)
        for sel in (False, True):
            if sel:
                m.w.viewer.select_para(0, m.para("REMARK"))
            for side, shape in (("l", Qt.SizeHorCursor), ("r", Qt.SizeHorCursor), ("t", Qt.SizeVerCursor), ("b", Qt.SizeVerCursor)):
                m.hover(m.spot("REMARK", side)); got = labels()
                if m.pw.cursor().shape() != shape or len(got) != 1 or b.main.SIDE_TIP[side] != got[0]:
                    bad.append(f"selected {sel}, {side}: cursor {m.pw.cursor().shape()}, labels {got}")
            m.hover(m.spot("REMARK", "t") + QPointF(60, 0)); got = labels()
            if m.pw.cursor().shape() != Qt.SizeAllCursor or len(got) != 1:
                bad.append(f"selected {sel}, edge beside the arrow: {m.pw.cursor().shape()} {got}")
            f = m.pw.para_frame(m.para("REMARK")); m.hover(QPointF(f.center().x() + 40, f.center().y())); got = labels()
            if m.pw.cursor().shape() != Qt.IBeamCursor or len(got) != 1:
                bad.append(f"selected {sel}, inside: {m.pw.cursor().shape()} {got}")
        m.hover(QPointF(5, 5))
        if m.pw._grip or m.pw.cursor().shape() != Qt.CrossCursor:
            bad.append("the arrow cursor stays after leaving")
    finally:
        type(m.pw)._tag = staticmethod(real)
    return not bad, "; ".join(bad)[:900]


@check("box dragged narrower and wider: words wrap in the box, what is below moves down and comes back; undo and redo restore page and box")
def _(b):
    w = b.win(_form(), mode="edittext"); m = _Mouse(b, w); v = w.viewer; bad = []
    words, rules, pic = _words(v.doc[0]), _rules(v.doc[0]), v.doc[0].get_pixmap().samples
    y = m.para("TERMS").first.origin.y; size = m.para("REMARK").first.size; z = v.zoom
    m.drag(m.spot("REMARK", "r"), -230 * z, 0); pa = m.para("REMARK")
    if not (pa.kept and len(pa.lines) > 1 and pa.text == REMARK and all(abs(ln.size - size) < 0.05 for ln in pa.lines) and pa.frame.width < 320):
        bad.append(f"narrow: {[ln.text for ln in pa.lines]} {pa.frame}")
    if "[" not in w.state_label.text() and "บันทึก" not in w.state_label.text() or v.selected_para(0) is not pa:
        bad.append(f"state {w.state_label.text()!r}, still selected {v.selected_para(0) is pa}")
    if m.para("TERMS").first.origin.y < y + 8 or _words(v.doc[0]) != words or len(_rules(v.doc[0])) != len(rules):
        bad.append(f"below: {m.para('TERMS').first.origin.y - y:.1f}, rules {_rules(v.doc[0])}")
    narrow = pa.box
    m.drag(m.spot("REMARK", "r"), 240 * z, 0); pa = m.para("REMARK")
    if len(pa.lines) != 1 or abs(m.para("TERMS").first.origin.y - y) > 0.1 or [abs(a - c) < 0.1 for a, c in zip(_rules(v.doc[0]), rules)] != [True] * 3:
        bad.append(f"wide again: {len(pa.lines)} lines, below off by {m.para('TERMS').first.origin.y - y:.2f}, rules {_rules(v.doc[0])}")
    w.undo(); b.pump(150); pa = m.para("REMARK")
    if pa.box != narrow or len(pa.lines) < 2:
        bad.append(f"undo: box {pa.box}")
    w.undo(); b.pump(150); pa = m.para("REMARK")
    if pa.box or v.doc[0].get_pixmap().samples != pic:
        bad.append(f"undo twice: box {pa.box}, same picture {v.doc[0].get_pixmap().samples == pic}")
    w.redo(); b.pump(150)
    if m.para("REMARK").box != narrow:
        bad.append(f"redo: {m.para('REMARK').box}")
    return not bad, "; ".join(bad)[:900]


@check("box bottom and top: the bottom keeps room for typing and leaves the file alone, a click there types; the top takes the text along")
def _(b):
    w = b.win(_form(), mode="edittext"); m = _Mouse(b, w); v = w.viewer; bad = []; z = v.zoom
    was = m.para("ABOVE").frame; data = v.doc[0].read_contents()
    m.drag(m.spot("ABOVE", "b"), 0, 12 * z); pa = m.para("ABOVE")
    if not (pa.box and abs(pa.frame.y1 - was.y1 - 12) < 1.5 and v.doc[0].read_contents() == data and not w.cur.dirty and "[กรอบใหม่]" in w.state_label.text()):
        bad.append(f"bottom: {pa.frame} was {was}, file same {v.doc[0].read_contents() == data}, dirty {w.cur.dirty}, {w.state_label.text()!r}")
    f = pa.frame; w.viewer.select_para(None); b.click(w, (f.x0 + 5, f.y1 - 9, f.x0 + 9, f.y1 - 7))      # กลางที่ว่าง: ห่างขอบแค่ 3 pt บนจอเล็ก (ซูมต่ำ) = โดนขอบกรอบ
    if not v.inline_active() or v.inline.para is not pa:
        bad.append(f"a click in the empty part does not open the box, zoom {v.zoom:.2f}")
    v.inline.cancel() if v.inline_active() else None
    b.pump(80); m.drag(m.spot("ABOVE", "b"), 0, -200 * z)
    if abs(m.para("ABOVE").frame.y1 - was.y1) > 1.5:
        bad.append(f"bottom pulled into the text: {m.para('ABOVE').frame}")
    y = m.para("ABOVE").first.origin.y; m.drag(m.spot("ABOVE", "t"), 0, -9 * z); pa = m.para("ABOVE")
    if abs(pa.first.origin.y - y + 9) > 1 or not w.cur.dirty:
        bad.append(f"top: moved {pa.first.origin.y - y:.1f}, dirty {w.cur.dirty}")
    n = len(w.cur.history); w.undo(); b.pump(100)
    if abs(m.para("ABOVE").first.origin.y - y) > 0.05 or len(w.cur.history) != n - 1:
        bad.append("undo of the top")
    return not bad, "; ".join(bad)[:900]


@check("box drag stopped halfway: Esc, a plain click, another command, a new tab or saving leaves page, history and box as they were")
def _(b):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    w = b.win(_form(), mode="edittext"); m = _Mouse(b, w); v = w.viewer; bad = []; z = v.zoom
    st, pic = w.cur, v.doc[0].get_pixmap().samples
    same = lambda: (v.doc[0].get_pixmap().samples == pic, len(st.history), m.para("REMARK").box, m.pw.para_size, st.dirty) == (True, 0, None, None, False)
    m.drag(m.spot("REMARK", "r"), 0, 0)
    if not same() or v.selected_para(0) is not m.para("REMARK"):
        bad.append("a click on the arrow does not just select the box")

    def esc():
        QTest.keyClick(m.pw, Qt.Key_Escape)

    def tab():
        w.load(b.file(_doc((50, 100, "OTHER FILE")))); b.pump(150); w.tabs.setCurrentIndex(0) if hasattr(w, "tabs") else None

    ways = {"Esc": esc, "zoom": lambda: v.set_zoom(v.zoom * 1.25), "undo": w.undo, "save": w.save, "mode": lambda: w.set_mode("select"), "delete key": lambda: QTest.keyClick(m.pw, Qt.Key_Delete),
            "tab": tab}
    for name, act in ways.items():
        if w.cur is not st:
            w._activate(st) if hasattr(w, "_activate") else None
        if v.mode != "edittext" if hasattr(v, "mode") else False:
            w.set_mode("edittext")
        b.pump(60)
        at = m.spot("REMARK", "r"); m.hover(at); b.pump(30); seen = m.pw.grab().toImage(); m.press(at); m.pull(-200 * z, 0)
        if not (m.pw.para_size and m.pw.para_size["live"]):
            bad.append(f"{name}: drag did not start"); m.to = None; continue
        act(); b.pump(120)
        if name == "delete key" and m.para("REMARK") is None:
            bad.append("Delete during a drag deletes the box")
        if name == "delete key":
            QTest.keyClick(m.pw, Qt.Key_Escape)
        m.release()
        m.hover(at); b.pump(60)
        if name == "Esc" and m.pw.grab().toImage() != seen:
            bad.append("Esc: the page on the screen does not look as before the drag")
        if name == "Esc" and "[ยกเลิกแล้ว]" not in w.state_label.text():
            bad.append(f"Esc says {w.state_label.text()!r}")
        if m.para("REMARK") is None or not same():
            bad.append(f"{name}: history {len(st.history)}, box {m.para('REMARK') and m.para('REMARK').box}, dirty {st.dirty}, held {m.pw.para_size is not None}, same {v.doc[0].get_pixmap().samples == pic}")
            break
    return not bad, "; ".join(bad)[:900]


@check("box arrows while typing: the box changes size, typed words stay, Esc gives the size back and keeps the words, Ctrl+Enter saves both")
def _(b):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    w = b.win(_form(), mode="edittext"); m = _Mouse(b, w); v = w.viewer; bad = []; z = v.zoom
    f = m.para("REMARK").frame; b.click(w, (f.x0 + 30, f.y0 + 4, f.x0 + 34, f.y1 - 4)); ie = v.inline
    if not v.inline_active():
        return False, "the box did not open"
    ie.edit.moveCursor(ie.edit.textCursor().MoveOperation.End); QTest.keyClicks(ie.edit, " TYPED"); b.pump(60)
    m.hover(m.type_spot("r"))
    if m.pw.cursor().shape() != Qt.SizeHorCursor and ie.edit.viewport().cursor().shape() != Qt.SizeHorCursor:
        bad.append(f"cursor {m.pw.cursor().shape()} {ie.edit.viewport().cursor().shape()}")
    m.press(m.type_spot("r")); m.pull(-240 * z, 0)
    if not v.inline_active() or not ie.held or len(ie.plan.rows) < 2:
        return False, f"drag while typing: open {v.inline_active()}, held {ie.held}, rows {len(ie.plan.rows)}"
    QTest.keyClick(ie.edit, Qt.Key_Escape); b.pump(40)
    if not v.inline_active() or ie.held or len(ie.plan.rows) != 1 or not ie.text().endswith(" TYPED"):
        bad.append(f"Esc: open {v.inline_active()}, rows {len(ie.plan.rows)}, text {ie.text()[-8:]!r}")
    m.release()
    if not v.inline_active():
        return False, "; ".join([*bad, "releasing after Esc closes the box"])
    m.drag(m.type_spot("r"), -240 * z, 0); n = len(ie.plan.rows)
    QTest.keyClicks(ie.edit, " MORE"); b.pump(60)
    if not ie.text().endswith(" TYPED MORE") or n < 2:
        bad.append(f"typing after the drag: {ie.text()[-14:]!r}, {n} rows")
    shown = [(ie.text()[r.a:r.z], round(r.x, 1), round(r.y, 1)) for r in ie.plan.rows]
    QTest.keyClick(ie.edit, Qt.Key_Return, Qt.ControlModifier); b.pump(200)
    pa = m.para("REMARK")
    if v.inline_active() or pa.text != REMARK + " TYPED MORE" or not pa.box or [(ln.text, round(ln.origin.x, 1), round(ln.origin.y, 1)) for ln in pa.lines] != shown:
        bad.append(f"saved {[(ln.text, round(ln.origin.x, 1), round(ln.origin.y, 1)) for ln in pa.lines]} shown {shown}")
    f = pa.frame; b.click(w, (f.x0 + 30, f.y0 + 4, f.x0 + 34, f.y0 + 8)); ie = v.inline       # ลากกรอบอย่างเดียวระหว่างพิมพ์ แล้วคลิกที่อื่น
    m.drag(m.type_spot("r"), 200 * z, 0); b.click(w, (400, 600, 410, 610)); pa = m.para("REMARK")
    if v.inline_active() or not pa.box or pa.box[2] < f.x1 + 150 or pa.text != REMARK + " TYPED MORE":
        bad.append(f"box only, click elsewhere: {pa.box} was {f}")
    f = pa.frame; b.click(w, (f.x0 + 30, f.y0 + 4, f.x0 + 34, f.y0 + 8)); ie = v.inline; m.drag(m.type_spot("r"), 0, 0)
    if not v.inline_active():
        bad.append("a plain click on the arrow closes the box")
    QTest.keyClick(ie.edit, Qt.Key_Escape); b.pump(60)
    if v.inline_active() or m.para("REMARK").box != pa.box:
        bad.append("Esc after typing nothing")
    return not bad, "; ".join(bad)[:900]


@check("box size follows its text: when the box is moved, pages change places, a page is deleted or the text is deleted")
def _(b):
    from PySide6.QtCore import QPointF
    from .pagetree import insert_pages
    d = pymupdf.open()
    for t in ("ALPHA", "BRAVO", "CHARLIE"):
        insert_pages(d, _doc((60, 100, f"{t} {TERMS}"[:70]), (60, 125, "NEXT LINE"), (60, 300, "LAST LINE")))
    w = b.win(d, mode="edittext"); v = w.viewer; bad = []; z = v.zoom
    m = _Mouse(b, w, 1); v.goto(1); b.pump(200)
    m.drag(m.spot("BRAVO", "r"), -200 * z, 0); box = m.para("BRAVO").box
    if not box or m.para("BRAVO").kept.pushed < 5:
        return False, f"box {box} after the drag, nothing pushed down"
    m.drag(m.spot("BRAVO", "b"), 0, 50 * z); box = m.para("BRAVO").box
    m.drag(m.spot("BRAVO", "t") + QPointF(-50, 0), 30 * z, 40 * z); now = m.para("BRAVO").box
    if not now or not box[3] or max(abs(now[0] - box[0] - 30), abs(now[1] - box[1] - 40), abs(now[3] - box[3] - 40)) > 1.5:
        bad.append(f"moved: {box} -> {now}")
    k = _find(v.paras_on(1), "BRAVO").kept
    if k.pushed or k.reach:                              # ใต้ที่ใหม่ไม่มีอะไรที่กรอบนี้เคยดันลง: ลากกว้างแล้วต้องไม่ดึงใครขึ้น
        bad.append(f"moved box still remembers what it pushed at the old place: {k.pushed:.0f} pt")
    w.reorder_pages([1, 0, 2]); b.pump(200)
    at = next(i for i in range(3) if "BRAVO" in v.doc[i].get_text())
    pa = _find(v.paras_on(at), "BRAVO")
    if at != 0 or pa.box != now:
        bad.append(f"reordered: page {at}, box {pa.box}")
    others = [q.box for i in range(3) if i != at for q in v.paras_on(i) if q.box]
    if others:
        bad.append(f"another page got the box: {others}")
    m.page = at; v.select_para(at, pa); v.request_action.emit("pardelete", at, (pa,)); b.pump(150)
    if _find(v.paras_on(at), "BRAVO") or v.boxes.get(at):
        bad.append(f"deleted: boxes {v.boxes.get(at)}")
    w.undo(); b.pump(150)
    if _find(v.paras_on(at), "BRAVO") is None or _find(v.paras_on(at), "BRAVO").box != now:
        bad.append("undo of delete does not bring the box back")
    return not bad, "; ".join(bad)[:900]


@check("box in a table cell, on a rotated page, on a scan, a one-character box: the drag works or says why not, nothing else moves")
def _(b):
    from .selftest_text import _scan
    bad = []
    w = b.win(_form(), mode="edittext"); m = _Mouse(b, w); v = w.viewer; z = v.zoom          # ช่องตาราง: ย่อให้พอดี ลากกลับได้ขนาดเดิม
    y = m.para("ABOVE").first.origin.y; size = m.para("01/01").first.size
    m.drag(m.spot("01/01", "r"), -60 * z, 0); pa = m.para("01/01")
    if not pa.box or pa.text != "01/01/2030 10:00" or abs(m.para("ABOVE").first.origin.y - y) > 0.05 or _rules(v.doc[0]) != [100, 130, 210]:
        bad.append(f"cell narrow: {pa.text!r} {pa.box}")
    m.drag(m.spot("01/01", "r"), 80 * z, 0); pa = m.para("01/01")
    if len(pa.lines) != 1 or abs(pa.first.size - size) > 0.05:
        bad.append(f"cell wide again: {len(pa.lines)} lines, size {pa.first.size:.2f} was {size}")
    for key in ("r", "l", "t", "b"):                      # กล่องตัวเดียว: ลูกศรทุกด้านจับได้
        w = b.win(_doc((200, 200, "-"), (60, 300, "OTHER")), mode="edittext"); m = _Mouse(b, w); z = w.viewer.zoom
        dx, dy = {"r": (60, 0), "l": (-60, 0), "t": (0, -40), "b": (0, 40)}[key]
        m.drag(m.spot("-", key), dx * z, dy * z); pa = m.para("-")
        f = pa and pa.frame
        if not (pa and pa.box and abs({"r": f.x1 - 263, "l": f.x0 - 140, "t": f.y0 - 148, "b": f.y1 - 243}[key]) < 6 and len(w.viewer.paras_on(0)) == 2):
            bad.append(f"one character, {key}: {f}")
    d = pymupdf.open(); d.new_page(width=700, height=595).show_pdf_page(pymupdf.Rect(0, 0, 700, 595), _form(), 0, rotate=90); d[0].set_rotation(90)
    w = b.win(d, mode="edittext"); m = _Mouse(b, w); v = w.viewer; words = _words(v.doc[0])       # หน้าที่หมุนไว้ แต่ตาเห็นตั้งตรง
    if m.para("REMARK") is None:
        return False, "; ".join([*bad, "rotated page: no box"])
    for _try in range(2):                                 # คลิก/ลากครั้งแรกปรับหน้าให้ตรงก่อนได้ แต่ต้องบอก
        m.drag(m.spot("REMARK", "r"), -230 * v.zoom, 0); b.pump(150)
        pa = m.para("REMARK")
        if pa.box:
            break
        if not w.state_label.text().startswith("["):
            bad.append(f"rotated page: says {w.state_label.text()!r}")
    if not pa.box or len(pa.lines) < 2 or pa.text != REMARK or _words(v.doc[0]) != words:
        bad.append(f"rotated page: {pa.box} {[ln.text for ln in pa.lines]}")
    w = b.win(_scan([(30, 60, "SCANNED WORDS THAT ARE LONG ENOUGH"), (30, 200, "OTHER ROW")]), mode="edittext"); m = _Mouse(b, w); v = w.viewer; z = v.zoom
    pa = m.para("SCANNED")
    if pa is None:
        return False, "; ".join([*bad, "scan: no box"])
    m.drag(m.spot("SCANNED", "r"), -120 * z, 0); b.pump(150); pa = m.para("SCANNED")
    if pa is None or " ".join(pa.text.split()) != "SCANNED WORDS THAT ARE LONG ENOUGH" or len(pa.lines) < 2 or m.para("OTHER") is None:
        bad.append(f"scan: {pa and [ln.text for ln in pa.lines]}")
    return not bad, "; ".join(bad)[:900]


@check("selected text when its page changes (turned, words replaced, a line added before it): never paints or copies other words, a change elsewhere on the page keeps it")
def _(b):
    d = _doc((60, 120, "FIRST LINE"), (60, 160, "SECOND LINE"), (60, 200, "THIRD LINE")); w = b.win(d, mode="select"); v, bad = w.viewer, []

    def hold(what, change, keep):
        v.select_all(0); chars = v.ptext(0).chars; v.set_sel(0, [i for i, c in enumerate(chars) if c[2] == 1]); was = v.sel_payload()["text"]
        change(); b.pump(40); now = v.sel_payload()["text"] if v.sel else None; v.pages[0].grab()
        if was != "SECOND LINE" or now != (was if keep else None):
            bad.append((what, was, now))
    hold("line drawn", lambda: (w._snapshot(), w.doc[0].draw_line((60, 400), (90, 400)), v.rerender([0])), True)
    hold("line added before", lambda: (w._snapshot(), w.doc[0].set_contents(_first(w.doc, "ADDED")), v.rerender([0])), False); w.undo(); b.pump(40)
    hold("turned", lambda: w.rotate(90), False); w.undo(); b.pump(40)
    hold("words gone", lambda: (w._snapshot(), w.doc[0].set_contents(_first(w.doc, "", keep=False)), v.rerender([0])), False)
    v.set_sel(0, [], pymupdf.Rect(50, 50, 200, 200)); v.rerender([0]); bad += ["an area without text is dropped"] * (v.sel is None)
    return not bad, f"{bad}"


def _first(doc, text, keep=True) -> int:
    """เนื้อหาใหม่ของหน้า 1 ที่มีบรรทัด text มาก่อนของเดิม (keep=False = ไม่เอาของเดิม)."""
    raw, x = doc[0].read_contents() if keep else b"", doc.get_new_xref()
    doc.update_object(x, "<<>>"); doc.update_stream(x, b"q BT /sb 11 Tf 1 0 0 1 60 640 Tm (" + text.encode() + b") Tj ET Q\n" + raw)
    return x
