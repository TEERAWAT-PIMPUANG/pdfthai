"""เทสต์ช่อง □ ○ ของแบบฟอร์ม (core/cells.py, core/cell_ui.py): หาช่อง พิมพ์ลงทีละช่อง แก้ ล้าง วาง ใส่เครื่องหมาย.
หน้าทดสอบแต่งขึ้นทั้งหมด. ลงทะเบียนกับชุดใน selftest_gui.all_checks()."""
from __future__ import annotations

import pymupdf

from . import cells, fillin
from . import textbox as TB
from .selftest_box import _Mouse
from .selftest_gui import check
from .textedit import _page_rules, paragraphs_on_page
from .upright import seen

GROUPS = (1, 4, 5, 2, 1)                                  # เลข 13 หลักแบบบัตรประชาชน
POST = pymupdf.Rect(130, 196, 146, 214)                   # ช่องแรกของรหัสไปรษณีย์ (วาดเป็นเส้น)
TICK = pymupdf.Rect(60, 240, 71, 251)                     # ช่องติ๊กที่วาดเป็นกรอบ
TABLE = pymupdf.Rect(60, 300, 330, 372); COLS = (0, 30, 230, 270)        # ช่อง No. และ Qty แคบเท่าช่องกรอก แต่เป็นตาราง


def _form(rot: int = 0, crop: bool = False, pages: int = 1) -> pymupdf.Document:
    """แบบฟอร์มแต่งขึ้น. rot = เนื้อนอนอยู่ในไฟล์ แล้วไฟล์สั่งหมุนให้ตาเห็นตรง (แบบไฟล์แนวนอนจาก Excel)."""
    d = pymupdf.open(); cjk, sans = pymupdf.Font("cjk"), pymupdf.Font("helv")
    for _k in range(pages):
        p = d.new_page(width=595, height=842)
        tw = pymupdf.TextWriter(p.rect)
        tw.append((60, 60), "Sample application form", font=sans, fontsize=16)
        x = tw.append((60, 110), "Citizen No. ", font=sans, fontsize=12)[1].x
        for n in GROUPS:
            x = tw.append((x, 110), "\u25a1" * n + " ", font=cjk, fontsize=28)[1].x
        x = 60
        for t in ("Male", "Female", "Other"):
            x = tw.append((x, 150), "\u25cb", font=cjk, fontsize=28)[1].x
            x = tw.append((x + 2, 150), t + "    ", font=sans, fontsize=12)[1].x
        tw.append((60, 209), "Postcode", font=sans, fontsize=12); tw.append((78, 249), "I agree to the terms of this sample", font=sans, fontsize=11)
        for r, row in enumerate((("No.", "Name", "Qty"), ("1", "Bolt", ""), ("2", "", "7"))):
            for c, t in enumerate(row):
                if t:
                    tw.append((TABLE.x0 + 6 + COLS[c], TABLE.y0 + 16 + r * 24), t, font=sans, fontsize=11)
        tw.append((60, 430), "This paragraph has nothing to fill in and must stay exactly as it is.", font=sans, fontsize=11)
        tw.append((60, 470), "Signed ........................................ Date ....................", font=sans, fontsize=12)
        tw.write_text(p)
        s = p.new_shape()
        for k in range(5):
            s.draw_rect(POST + (k * 20, 0, k * 20, 0))
        s.draw_rect(TICK)
        for r in range(4):
            s.draw_line((TABLE.x0, TABLE.y0 + r * 24), (TABLE.x1, TABLE.y0 + r * 24))
        for c in COLS:
            s.draw_line((TABLE.x0 + c, TABLE.y0), (TABLE.x0 + c, TABLE.y1))
        s.finish(color=(0, 0, 0), width=1); s.commit()
        if crop:
            p.set_cropbox(pymupdf.Rect(30, 30, 560, 800))
    if rot:
        q = pymupdf.open(); w, h = (595, 842) if rot == 180 else (842, 595)
        for k in range(pages):
            t = q.new_page(width=w, height=h); t.show_pdf_page(t.rect, d, k, rotate=rot); t.set_rotation(rot)
        d = q
    return pymupdf.open("pdf", d.tobytes())


def _find(p) -> list:
    """ช่องของหน้า (หน้าที่หมุนไว้: ปรับตรงก่อน แบบเดียวกับที่หน้าต่างทำ)."""
    flat = seen(p); rules = _page_rules(flat); paras = paragraphs_on_page(flat, rules)
    return fillin.order(cells.cells(flat, paras, rules))


def _shape(d) -> list:
    return [(c.shape, len(c.mates), c.table, c.name.strip()) for c in _find(d[0]) if not c.nth]


@check("boxes and circles of a form: rows, single boxes and names are found on straight, turned and cropped pages; table cells with words, headings and running text are never taken")
def _(b):
    want = [("box", 13, False, "Citizen No"), ("ring", 1, False, "Male"), ("ring", 1, False, "Female"), ("ring", 1, False, "Other"),
            ("box", 5, False, "Postcode"), ("box", 1, False, "I agree to the terms of"), ("box", 1, True, "")]
    for rot, crop in ((0, False), (90, False), (180, False), (270, False), (0, True)):
        got = _shape(_form(rot, crop))
        if got != want:
            return False, f"turned {rot}, cropped {crop}: {got}"
    c = _find(_form()[0])[0]
    if not 11 < c.rect.width < 13 or not c.rect.contains(c.inside) or c.inside.width > c.rect.width - 2:      # ขนาดตัว □ จริง ไม่ใช่ช่องไฟของฟอนต์
        return False, f"size of a letter box {c.rect} {c.inside}"
    d = pymupdf.open(); p = d.new_page()                       # ไม่ใช่ช่องกรอก: หัวข้อย่อย ■ •, กล่องใหญ่, กล่องที่มีข้อความพาด, เส้นใต้
    tw = pymupdf.TextWriter(p.rect); f = pymupdf.Font("cjk")
    for k, t in enumerate(("■ first item", "• second item", "0 zero and O letter", "[ ] brackets")):
        tw.append((60, 80 + k * 20), t, font=f, fontsize=12)
    tw.append((62, 215), "Total amount due", font=f, fontsize=12); tw.write_text(p)
    p.draw_rect((60, 300, 260, 400)); p.draw_rect((60, 200, 96, 222)); p.draw_line((60, 500), (90, 500)); p.draw_rect((300, 300, 303, 303)); p.draw_rect((320, 300, 340, 320), fill=(0, 0, 0))
    got = _find(pymupdf.open("pdf", d.tobytes())[0])
    return not got, f"taken for a box: {[(c.shape, c.rect) for c in got]}" if got else "7 kinds of boxes on 5 kinds of pages"


def _spots(p, r, clean, dpi=216) -> list:
    """จุดเข้มที่เพิ่มขึ้นจากแบบฟอร์มเปล่า (clean) ในพื้นที่ r ของหน้าที่ไม่หมุน: ไม่นับเส้นของช่องเอง และเห็นหมึกที่ล้นออกนอกช่อง."""
    pm, was = (q.get_pixmap(dpi=dpi, clip=r, colorspace=pymupdf.csGRAY, annots=False) for q in (p, clean)); k, now, old = 72 / dpi, pm.samples, was.samples
    return [((x + pm.x + 0.5) * k, (y + pm.y + 0.5) * k) for y in range(pm.height) for x in range(pm.width) if now[y * pm.stride + x] < 128 <= old[y * pm.stride + x]]


def _joined(d, r) -> None:
    """เลข 5 ตัวที่โปรแกรมอื่นกรอกไว้ด้วยคำสั่งเดียว ถ่างช่องไฟให้ตกช่องละตัว."""
    p = d[0]; p.insert_text((60, 700), " ", fontname="helv", fontsize=12); x = p.get_contents()[-1]
    q = pymupdf.Point(r.x0 + (r.width - 8.896) / 2, r.y1 - 4) * ~p.transformation_matrix
    d.update_stream(x, d.xref_stream(x) + f"\nq BT /helv 16 Tf 11.104 Tc 1 0 0 1 {q.x:.3f} {q.y:.3f} Tm (12345) Tj ET Q\n".encode())


@check("typing into boxes: every character sits inside its own box, is read back per box, one can be changed or cleared, and a cleared form looks exactly like the blank one")
def _(b):
    st = TB.load_default("addtext")
    for crop in (False, True):
        d = _form(0, crop); p = d[0]; new = _form(0, crop); clean = new[0]; blank = p.get_pixmap(dpi=100).samples
        row = lambda n: next(c for c in _find(d[0]) if len(c.mates) == n and not c.nth).mates
        for n, said in ((13, list("0123456789012")), (5, ["ก", "ขี่", "W", "", "9"])):
            cells.write(p, row(n), said, st, None)
            got = [c.said for c in row(n)]
            if got != said:
                return False, f"{n} boxes, cropped {crop}: {got}"
            for c in row(n):
                pts = _spots(p, c.rect + (0, -9, 0, 9), clean); ink = [f(v) for f in (min, max) for v in zip(*pts)]
                if bool(ink) != bool(c.said) or ink and (abs((ink[0] + ink[2]) / 2 - (c.rect.x0 + c.rect.x1) / 2) > 1.2 or ink[0] < c.inside.x0 + 0.3 or ink[2] > c.inside.x1 - 0.3 or ink[1] < c.inside.y0 + 0.2 or ink[3] > c.inside.y1 - 0.2):
                    return False, f"'{c.said}' in {c.inside} at {ink}"
        for name, t in (("Male", "8"), ("Female", "W"), ("Other", "ญี่")):          # วงกลม: หมึกทุกจุดอยู่ในวง
            c = next(c for c in _find(d[0]) if c.name == name); cells.write(p, [c], [t], st, None); mid, r = (c.rect.tl + c.rect.br) / 2, c.rect.width / 2
            far = max((abs(pymupdf.Point(q) - mid) for q in _spots(p, c.rect + (-6, -9, 6, 9), clean)), default=99)
            if far > r * 0.67:                                              # เส้นของวงเองหนาเกือบ 1 pt
                return False, f"'{t}' in a circle of {r:.1f} reaches {far:.1f} from the middle"
            cells.write(p, [next(c for c in _find(d[0]) if c.name == name)], [""], st, None)
        said = list("0123456789012"); said[3] = "8"; said[12] = ""
        cells.write(p, row(13), said, st, None)
        if [c.said for c in row(13)] != said or "Citizen No." not in p.get_text() or "This paragraph has nothing" not in p.get_text():
            return False, f"changed: {[c.said for c in row(13)]}"
        for n in (13, 5):
            cells.write(p, row(n), [""] * n, st, None)
        if any(c.said for c in _find(d[0])) or p.get_pixmap(dpi=100).samples != blank:
            return False, f"cleared form differs, cropped {crop}"
    d2 = _form(); _joined(d2, POST); d2 = pymupdf.open("pdf", d2.tobytes()); r5 = next(c for c in _find(d2[0]) if c.name == "Postcode").mates; at = lambda cs: [(c.said, round(c.on[0].at[0], 1)) for c in cs]; was = at(r5)
    if [c.said for c in r5] != list("12345"):
        return False, f"five digits written by another program: {was}"
    cells.write(d2[0], r5, list("12945"), st, None); got = at(next(c for c in _find(d2[0]) if c.name == "Postcode").mates)
    if [t for t, _x in got] != list("12945") or [g for g in got if g[0] != "9"] != [g for g in was if g[0] != "3"]:      # ตัวอื่นต้องไม่เลื่อนมาทับ
        return False, f"one of five digits changed: {was} -> {got}"
    one = next(c for c in _find(d[0]) if c.name.startswith("I agree")); cells.write(p, [one], ["X"], st, None); again = next((c for c in _find(d[0]) if c.name.startswith("I agree")), None)
    return again is not None and again.said == "X", "13 digits, Thai with vowels and tone marks, change, clear" if again and again.said == "X" else "single box is not read back"


def _row(v, n, i=0) -> list:
    return next(c for c in v.holes_on(i) if c.shape and len(c.mates) == n and not c.nth).mates


def _named(v, name, i=0):
    return next(c for c in v.holes_on(i) if c.shape and not c.nth and c.name.startswith(name))


def _click(m, pos):
    m.press(pos); m.release()


def _mid(m, c):
    return m.pw.disp_rect(c.rect).center()


@check("boxes on the screen with a real keyboard: typing goes from box to box, dashes are skipped, too many characters are told, Backspace, arrows, Esc, Tab, paste and undo work, also on a page turned in the file")
def _(b):
    from PySide6.QtCore import QMimeData, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    for rot in (0, 90):
        w = b.win(_form(rot, pages=2), size=(1300, 900), mode="edittext"); v = w.viewer; m = _Mouse(b, w); word = w.state_label.text
        kind = lambda: type(v.inline).__name__ if v.inline_active() else ""
        first = w.doc[0].get_pixmap(dpi=80).samples
        c = _row(v, 13)[0]; m.hover(_mid(m, c)); b.pump(40)
        if v.hole is None or not v.hole[1].shape or "13" not in m.pw._hole_tip(v.hole[1]):
            return False, f"{rot}: pointing at a box shows nothing"
        _click(m, _mid(m, c)); b.pump(80)
        if kind() != "CellEditor" or len(w.history) != bool(rot):                # หน้าที่หมุนไว้: ปรับหน้าให้ตรงก่อนพิมพ์ เป็น 1 ขั้น
            return False, f"{rot}: click opened '{kind()}', {len(w.history)} steps"
        steps = len(w.history); ed = v.inline
        QTest.keyClicks(ed, "0-1234-56789-01-2"); b.pump(30)
        if "".join(ed.slots) != "0123456789012" or ed.at != 13:
            return False, f"{rot}: typed {ed.slots} at {ed.at}"
        before = word(); QTest.keyClick(ed, "9"); b.pump(20)
        if "".join(ed.slots) != "0123456789012" or word() == before or "13" not in word():
            return False, f"{rot}: the 14th digit: {ed.slots} '{word()}'"
        for key in (Qt.Key_Backspace, Qt.Key_Backspace):
            QTest.keyClick(ed, key)
        QTest.keyClicks(ed, "89"); QTest.keyClick(ed, Qt.Key_Home); QTest.keyClick(ed, Qt.Key_Right); QTest.keyClick(ed, "3"); b.pump(20)
        if "".join(ed.slots) != "0323456789089" or ed.at != 2:
            return False, f"{rot}: corrected {ed.slots} at {ed.at}"
        QTest.keyClick(ed, Qt.Key_Return); b.pump(120)
        if v.inline_active() or "".join(c.said for c in _row(v, 13)) != "0323456789089" or len(w.history) != steps + 1:
            return False, f"{rot}: Enter: {[c.said for c in _row(v, 13)]}, {len(w.history) - steps} steps"
        c = _row(v, 13)[4]; _click(m, _mid(m, c)); b.pump(60)                 # คลิกช่องที่มีเลขแล้ว = แก้เฉพาะช่องนั้น
        if kind() != "CellEditor" or v.inline.at != 4 or v.inline.text() != "0323456789089":
            return False, f"{rot}: filled row opened '{kind()}'"
        QTest.keyClick(v.inline, "5"); QTest.keyClick(v.inline, Qt.Key_Escape); b.pump(60)
        if "".join(c.said for c in _row(v, 13)) != "0323456789089" or len(w.history) != steps + 1:
            return False, f"{rot}: Esc still changed the page"
        _click(m, _mid(m, _row(v, 13)[4])); b.pump(60); QTest.keyClick(v.inline, "5"); QTest.keyClick(v.inline, Qt.Key_Tab); b.pump(120)      # Tab = ช่องกรอกถัดไป
        if "".join(c.said for c in _row(v, 13)) != "0323556789089" or kind() != "CellEditor" or v.inline.row[0].name != "Male":
            return False, f"{rot}: Tab went to '{kind() and v.inline.blank.name}', {[c.said for c in _row(v, 13)]}"
        for want in ("Female", "Other", "Postcode", "I agree", ""):
            QTest.keyClick(v.inline, Qt.Key_Tab); b.pump(60)
            if kind() != "CellEditor" or not v.inline.row[0].name.startswith(want):
                return False, f"{rot}: Tab should be at '{want}' not '{kind() and v.inline.blank.name}'"
        QTest.keyClick(v.inline, Qt.Key_Tab); b.pump(60)
        if kind() != "FillEditor" or not v.inline.blank.name.startswith("Signed"):
            return False, f"{rot}: Tab from a box to a dotted blank: '{kind()}'"
        QTest.keyClick(v.inline, Qt.Key_Backtab); b.pump(60)
        if kind() != "CellEditor" or not v.inline.blank.table:
            return False, f"{rot}: Shift+Tab: '{kind()}'"
        QTest.keyClick(v.inline, Qt.Key_Escape); b.pump(60)
        clip = QApplication.clipboard(); md = QMimeData(); md.setText("10 110\n9"); clip.setMimeData(md)      # วางโดยไม่ต้องคลิกก่อน: ชี้ที่ช่องแล้ว Ctrl+V
        m.hover(_mid(m, _row(v, 5)[0])); b.pump(30); n = len(w.history); w.paste_image_clipboard(0, pymupdf.Point(m.pw.to_pdf(_mid(m, _row(v, 5)[0]).toPoint()))); b.pump(120)
        if [c.said for c in _row(v, 5)] != list("10110") or len(w.history) != n + 1 or not word().startswith("[") or " 1 " not in word():
            return False, f"{rot}: pasted {[c.said for c in _row(v, 5)]} '{word()}'"
        _click(m, _mid(m, _row(v, 5)[0])); b.pump(60); QTest.keyClick(v.inline, Qt.Key_A, Qt.ControlModifier); QTest.keyClick(v.inline, Qt.Key_Delete); QTest.keyClick(v.inline, Qt.Key_Return); b.pump(120)
        if any(c.said for c in _row(v, 5)) or len(w.history) != n + 2:
            return False, f"{rot}: cleared {[c.said for c in _row(v, 5)]}"
        c = _row(v, 13)[7]; _click(m, _mid(m, c)); b.pump(60); QTest.keyClick(v.inline, Qt.Key_Delete); _click(m, m.pw.disp_rect(pymupdf.Rect(300, 600, 301, 601)).center()); b.pump(120)      # คลิกที่อื่น = เสร็จ
        if v.inline_active() or "".join(c.said or "_" for c in _row(v, 13)) != "0323556_89089":
            return False, f"{rot}: one box emptied: {[c.said for c in _row(v, 13)]}"
        while w.history:
            w.undo(); b.pump(20)
        if w.doc[0].get_pixmap(dpi=80).samples != first:
            return False, f"{rot}: undo to the start does not give the first page"
    return True, "typing, correcting, Tab, paste, clear, undo on straight and turned pages"


@check("boxes: Space or the right-click puts a check mark that fits, a click takes that mark, a drag that starts in a box is still an area, its frame can still be picked, a failed write loses no typed text")
def _(b):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    w = b.win(_form(), size=(1300, 900), mode="edittext"); v = w.viewer; m = _Mouse(b, w)
    marks = lambda: [(it.look.what, it.look.frame) for it in v.annots_on(0) if it.look]
    c = _named(v, "Female"); _click(m, _mid(m, c)); b.pump(60); QTest.keyClick(v.inline, Qt.Key_Space); b.pump(120)
    got = marks()
    if v.inline_active() or len(got) != 1 or got[0][0] != "check" or not c.rect.contains(got[0][1]) or v.sel_ann is None or len(w.history) != 1:
        return False, f"Space: {got} selected {v.sel_ann}"
    v.select_ann(None); _click(m, _mid(m, c)); b.pump(60)
    if v.inline_active() or v.sel_ann is None or len(w.history) != 1:
        return False, "a click on a marked circle must take the mark"
    box = _named(v, "I agree"); mid = (box.rect.tl + box.rect.br) / 2
    w._on_page_action("drawclick", 0, ("cross", mid)); b.pump(60); w._on_page_action("drawclick", 0, ("check", mid)); b.pump(60)      # เมนูคลิกขวา: เปลี่ยนกากบาทเป็นถูก = แทน ไม่ซ้อน
    got = [k for k, f in marks() if box.rect.contains(f)]
    if got != ["check"]:
        return False, f"cross then check in one box: {got}"
    QTest.keyClick(m.pw, Qt.Key_Delete); b.pump(60)
    if len(marks()) != 1:
        return False, f"Delete left {marks()}"
    row = _row(v, 5); a = _mid(m, _named(v, "Male")); far = m.pw.disp_rect(pymupdf.Rect(420, 254, 421, 255)).center()
    m.drag(a, far.x() - a.x(), far.y() - a.y()); b.pump(60)
    got = v.selected_obj(0)
    if v.inline_active() or getattr(got, "what", "") != "area" or got.count.get("box") != 5:
        return False, f"a drag that starts in a box: {got} '{w.state_label.text()}'"
    QTest.keyClick(m.pw, Qt.Key_Escape); b.pump(40)
    fit = v.zoom
    for zoom in (0.45, 0.6, 0.8, 1.25, 2.0, fit):          # ซูมต่ำ: ลูกศรปรับขนาดของข้อความข้างช่องกว้างจนถึงเส้นของช่อง
        v.set_zoom(zoom); b.pump(40); edge = m.pw.disp_rect(TICK)
        for name, q in (("left", (edge.left(), edge.center().y())), ("right", (edge.right(), edge.center().y())), ("top", (edge.center().x(), edge.top())), ("bottom", (edge.center().x(), edge.bottom()))):
            v.select_obj(None); v.select_para(None); _click(m, QPointF(*q)); b.pump(30); got = v.selected_obj(0)
            if v.inline_active() or getattr(got, "what", "") != "box" or abs(got.rect.width - TICK.width) > 2:
                return False, f"a click on the {name} line of the frame at zoom {v.zoom:.2f}: {got}, text {getattr(v.selected_para(0), 'text', None)!r}"
    v.set_zoom(0.45); v.select_obj(None); b.pump(40); label = m.para("I agree"); f = m.pw.para_frame(label); arrow = QPointF(f.left(), f.center().y())
    line = QPointF(m.pw.disp_rect(TICK).right(), f.center().y()); m.hover(line); b.pump(20); free = (m.pw._grip, m.pw.cursor().shape())
    v.select_para(0, label); m.hover(arrow); b.pump(20); kept = m.pw._grip; v.select_para(None); v.set_zoom(fit); b.pump(40)
    if free != (None, Qt.PointingHandCursor) or kept != "l":        # ข้อความที่เลือกไว้แล้ว: ลูกศรของมันยังจับได้
        return False, f"pointing at the line of the box {free}, at the arrow of the selected text {kept}"
    v.select_obj(None)
    _click(m, _mid(m, row[0])); b.pump(60); QTest.keyClicks(v.inline, "10"); keep = cells.write; n = len(w.history); box, said = b.main.QMessageBox, []; warn = box.warning
    try:
        box.warning = staticmethod(lambda _w, _t, text, *_a: said.append(text))
        cells.write = lambda *a: (_ for _ in ()).throw(RuntimeError("made-up failure"))
        v.finish_inline(); b.pump(80)
    finally:
        cells.write = keep; box.warning = warn
    if len(w.history) != n or any(c.said for c in _row(v, 5)):
        return False, "a failed write must change nothing"
    if QApplication.clipboard().text() != "10" or not said or "10" not in said[0]:
        return False, f"the typed text is gone after a failed write: {said}"
    return True, "check mark, replace, area, frame, failure"
