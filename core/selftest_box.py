"""เทสต์กรอบข้อความในโหมดแก้ไข: ลูกศรปรับขนาด 4 ด้าน และข้อความที่วางทับ/ชิดกันต้องไม่หาย.
ลากด้วยเหตุการณ์เมาส์จริงทั้งหมด. ข้อมูลในเทสต์แต่งขึ้น. ลงทะเบียนกับชุดเดียวกับ core/selftest_gui.py."""
from __future__ import annotations

import random
import re
from pathlib import Path

import pymupdf

from . import boxsize as BS
from .selftest_gui import check
from .textedit import BlockEditor, BlockOptions, lines_on_page, paragraphs_on_page

FONT = Path(__file__).resolve().parent.parent / "fonts" / "Sarabun-Regular.ttf"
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
                    _pull(d, pa, "right", -30, 0)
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
        from PySide6.QtCore import QEvent, Qt
        self.hover(pos); self.to = self.send(QEvent.MouseButtonPress, pos, Qt.LeftButton, Qt.LeftButton); self.at = pos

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
    f = pa.frame; w.viewer.select_para(None); b.click(w, (f.x0 + 5, f.y1 - 4, f.x0 + 9, f.y1 - 2))
    if not v.inline_active() or v.inline.para is not pa:
        bad.append("a click in the empty part does not open the box")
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
        if name in ("Esc", "delete key"):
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
    d = pymupdf.open()
    for t in ("ALPHA", "BRAVO", "CHARLIE"):
        d.insert_pdf(_doc((60, 100, f"{t} {TERMS}"[:70]), (60, 300, "LAST LINE")))
    w = b.win(d, mode="edittext"); v = w.viewer; bad = []; z = v.zoom
    m = _Mouse(b, w, 1); v.goto(1); b.pump(200)
    m.drag(m.spot("BRAVO", "r"), -200 * z, 0); box = m.para("BRAVO").box
    if not box:
        return False, "no box after the drag"
    m.drag(m.spot("BRAVO", "b"), 0, 50 * z); box = m.para("BRAVO").box
    m.drag(m.spot("BRAVO", "t") + QPointF(-50, 0), 30 * z, 40 * z); now = m.para("BRAVO").box
    if not now or not box[3] or max(abs(now[0] - box[0] - 30), abs(now[1] - box[1] - 40), abs(now[3] - box[3] - 40)) > 1.5:
        bad.append(f"moved: {box} -> {now}")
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
