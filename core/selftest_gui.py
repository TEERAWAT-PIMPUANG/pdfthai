"""ทดสอบบั๊กที่เคยเกิด (docs/LESSONS.md) ผ่านหน้าต่างจริง ด้วยข้อมูลสมมติเท่านั้น.

เรียกจาก core/selftest.py. แต่ละข้อ = ฟังก์ชันที่มี @check("ชื่อ") คืน (ผ่าน, รายละเอียด) — ข้อหนึ่งล้มไม่ทำให้ข้ออื่นหยุด.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

import pymupdf

from .paths import app_dir

CHECKS: list = []


def check(name: str):
    def deco(fn):
        CHECKS.append((name, fn)); return fn
    return deco


class Box:
    """หน้าต่างโปรแกรม + ตัวช่วยคลิก/รอ/ถ่ายภาพ."""

    def __init__(self, main, qa, folder: Path):
        self.main, self.qa, self.dir, self.wins, self.n = main, qa, folder, [], 0

    def pump(self, ms=60):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            self.qa.processEvents(); time.sleep(0.004)

    def until(self, f, sec=20.0) -> bool:
        end = time.monotonic() + sec
        while time.monotonic() < end and not f():
            self.pump(20)
        return bool(f())

    def steady(self, f, ms=400, sec=10.0):
        """รอจนค่านิ่งครบ ms (หลังเปิดไฟล์ แถบเลื่อนโผล่แล้วซูมปรับอีกครั้ง; เครื่องช้าอาจเกิน 250 ms)."""
        end = time.monotonic() + sec; last, t = f(), time.monotonic()
        while time.monotonic() < end and time.monotonic() - t < ms / 1000:
            self.pump(20); now = f()
            if now != last:
                last, t = now, time.monotonic()

    def file(self, doc, name="") -> str:
        self.n += 1
        f = self.dir / (name or f"t{self.n}.pdf"); f.write_bytes(doc.tobytes())
        return str(f)

    def win(self, doc=None, size=(1300, 800), mode=None):
        w = self.main.MainWindow(); self.wins.append(w)
        w.check_update = lambda *a, **k: None
        w.resize(*size); w.show()
        if doc is not None:
            w.load(self.file(doc))
        if mode:
            w.set_mode(mode)
        self.pump(250)
        return w

    def close(self):
        for w in self.main._live_windows() if hasattr(self.main, "_live_windows") else self.wins:
            for st in w._states():
                st.dirty = False
            w.close()
        self.wins.clear(); self.pump(20)

    def click(self, w, rect, page=0, mod=None):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        pw = w.viewer.pages[page]
        QTest.mouseClick(pw, Qt.LeftButton, mod or Qt.NoModifier, pw.disp_rect(pymupdf.Rect(rect)).center().toPoint())
        self.pump(150)


def pages_doc(n=3, prefix="Page") -> pymupdf.Document:
    d = pymupdf.open()
    for i in range(n):
        d.new_page().insert_text((72, 100), f"{prefix}{i + 1}", fontsize=30)
    return d


def form_doc() -> pymupdf.Document:
    d = pymupdf.open(); p = d.new_page()
    for k, v in enumerate(("Alpha", "Beta", "")):
        f = pymupdf.Widget(); f.field_name, f.field_type = f"f{k}", pymupdf.PDF_WIDGET_TYPE_TEXT
        f.rect, f.field_value, f.text_fontsize = pymupdf.Rect(100, 100 + 40 * k, 320, 122 + 40 * k), v, 11
        if not k:                              # วัตถุที่ไม่มีใครใช้: บันทึกแล้วเลขวัตถุที่เหลือเลื่อน (แบบไฟล์จริงที่ผ่านการแก้มา)
            for _n in range(5):
                d.update_object(d.get_new_xref(), "<< /Junk true >>")
        p.add_widget(f)
    d = pymupdf.open("pdf", d.tobytes(garbage=0)); cat = d.pdf_catalog(); t, v = d.xref_get_key(cat, "AcroForm")
    if t == "dict":                            # AcroForm เป็นวัตถุแยก (แบบไฟล์จริง): แบบที่ insert_pdf ล้างรายชื่อช่องของต้นทาง
        x = d.get_new_xref(); d.update_object(x, v); d.xref_set_key(cat, "AcroForm", f"{x} 0 R")
    return d


def field(doc, name):
    return next((x.field_value, x.text_fontsize, x.xref) for p in doc for x in p.widgets() if x.field_name == name)


def texts(doc) -> list[str]:
    return [p.get_text().strip() for p in doc]


def ink(img, limit=120):
    """กรอบของหมึกเข้มในภาพ (ซ้าย บน ขวา ล่าง) หรือ None."""
    xs, ys = [], []
    for y in range(img.height()):
        for x in range(img.width()):
            if img.pixelColor(x, y).lightness() < limit:
                xs.append(x); ys.append(y)
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


def sarabun() -> str:
    return str(app_dir() / "fonts" / "Sarabun-Regular.ttf")


def latin_font() -> str:
    """ฟอนต์อังกฤษในเครื่อง: Arial บน Windows, Liberation/DejaVu บน Linux; ไม่มีเลย = Sarabun."""
    from . import fontdb
    idx = fontdb.by_name()
    return next((idx[n] for n in ("arial", "liberationsans", "liberationsansregular", "dejavusans") if n in idx), sarabun())


# ---------------------------------------------------------------- แถบหน้า
@check("page list: arrow keys change the page")
def _(b):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    w = b.win(pages_doc()); th = w.thumbs; th.setFocus(); th.setCurrentRow(0); b.pump()
    QTest.keyClick(th, Qt.Key_Down); b.pump(150); a = w.viewer.current
    QTest.keyClick(th, Qt.Key_End); b.pump(150); z = w.viewer.current
    return (a, z) == (1, 2), f"Down -> {a}, End -> {z}"


def _drop(b, target, mime, pos, move=False):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
    acts = Qt.CopyAction | Qt.MoveAction
    b.hold = mime
    for ev in (QDragEnterEvent(pos, acts, mime, Qt.LeftButton, Qt.NoModifier), QDragMoveEvent(pos, acts, mime, Qt.LeftButton, Qt.NoModifier),
               QDropEvent(QPointF(pos), acts, mime, Qt.LeftButton, Qt.NoModifier)):
        b.qa.sendEvent(target, ev)
    b.pump(300)


@check("drop files: on the page list = insert there, on the page = new tab, never asks")
def _(b):
    from PySide6.QtCore import QMimeData, QPoint, QUrl
    from PySide6.QtWidgets import QMessageBox
    other = b.file(pages_doc(2, "New"), "other.pdf"); asked, old = [], QMessageBox.exec
    QMessageBox.exec = lambda self: asked.append(self.text()) or 0
    try:
        w = b.win(pages_doc(3, "P")); th = w.thumbs
        md = QMimeData(); md.setUrls([QUrl.fromLocalFile(other)])
        r = th.visualItemRect(th.item(0))
        accepts = th.viewport().acceptDrops()
        _drop(b, th.viewport(), md, QPoint(r.center().x(), r.bottom() - 4))
        got = texts(w.doc)
        md2 = QMimeData(); md2.setUrls([QUrl.fromLocalFile(other)])
        n = w.tabs.count(); _drop(b, w.viewer.viewport(), md2, QPoint(200, 200))
        tab = w.tabs.count() - n, w.path.name if w.path else None
    finally:
        QMessageBox.exec = old
    ok = accepts and got == ["P1", "New1", "New2", "P2", "P3"] and tab == (1, "other.pdf") and not asked
    return ok, f"accepts={accepts} {got} new tab={tab} asked={asked}"


@check("page list: drag several pages, no overlapping thumbnails")
def _(b):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    w = b.win(pages_doc(5, "P")); th = w.thumbs
    for row, mod in ((1, Qt.NoModifier), (2, Qt.ShiftModifier)):
        QTest.mouseClick(th.viewport(), Qt.LeftButton, mod, th.visualItemRect(th.item(row)).center()); b.pump(80)
    th.scrollToItem(th.item(4)); b.pump(60)
    md = th.model().mimeData([th.indexFromItem(i) for i in th.selectedItems()])
    r = th.visualItemRect(th.item(4)); _drop(b, th.viewport(), md, QPoint(r.center().x(), r.bottom() - 4))
    rs = [th.visualItemRect(th.item(i)) for i in range(th.count())]
    lap = any(rs[i].intersects(rs[j]) for i in range(5) for j in range(i))
    got = texts(w.doc)
    return got == ["P1", "P4", "P5", "P2", "P3"] and not lap, f"{got} overlap={lap}"


@check("page list: thumbnails follow the panel width and never flip-flop")
def _(b):
    from PySide6.QtCore import Qt
    w = b.win(pages_doc(3)); th = w.thumbs; sizes, wide = [], []
    for width in (180, 340):
        w.resizeDocks([w.dock_thumbs], [width], Qt.Horizontal); b.pump(350); sizes.append(th.iconSize().width())
    for h in range(620, 900, 40):          # ความสูงที่แถบเลื่อนโผล่/หายพอดี
        w.resize(1300, h); b.pump(60)
        a = th.iconSize().width(); b.pump(200)
        wide.append((a, th.iconSize().width(), th.horizontalScrollBar().maximum()))
    ok = sizes[1] > sizes[0] + 80 and len({x for a, c, _h in wide for x in (a, c)}) == 1 and not any(h for *_x, h in wide)
    return ok, f"icon widths {sizes}, while changing height {sorted(set(wide))}"


@check("delete / undo: view stays, panel keeps its width, result is told in words")
def _(b):
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtTest import QTest
    w = b.win(pages_doc(8)); th = w.thumbs; w0 = w.dock_thumbs.width()
    w.viewer.goto(5); b.pump(100); th.clearSelection(); th.setFocus()
    QTimer.singleShot(250, lambda: b.qa.activeModalWidget() and QTest.keyClick(b.qa.activeModalWidget(), Qt.Key_Delete))
    QTest.keyClick(th, Qt.Key_Delete); b.pump(250)
    a = (w.doc.page_count, w.viewer.current, w.viewer.verticalScrollBar().value() > 100, w.dock_thumbs.width() - w0, "[" in w.thumb_count.text())
    w.undo(); b.pump(250)
    z = (w.doc.page_count, w.viewer.current, w.viewer.verticalScrollBar().value() > 100)
    w.viewer.pages[w.viewer.current].setFocus(); QTest.keyClick(w.viewer.pages[w.viewer.current], Qt.Key_Delete)
    hint = w.state_label.text()
    return a == (7, 5, True, 0, True) and z == (8, 5, True) and hint.startswith("["), f"delete {a}, undo {z}, Delete on the page: {hint[:40]!r}"


def coded(ids, bad_tree=False) -> pymupdf.Document:
    """แต่ละหน้ามีลายแถบดำไม่ซ้ำกัน (เห็นชัดแม้ย่อเล็ก) -> รู้ว่าภาพย่อเป็นของหน้าไหน."""
    d = pymupdf.open()
    for n in ids:
        p = d.new_page(); p.insert_text((40, 40), f"id{n}", fontsize=20)
        for k in range(8):
            if n >> k & 1:
                p.draw_rect(pymupdf.Rect(60, 80 + k * 90, 540, 140 + k * 90), fill=(0, 0, 0))
    if bad_tree:                    # ผังหน้าซ้อนชั้นที่ /Parent ผิด (ไฟล์จากโปรแกรมรวม PDF บางตัว)
        from .selftest import _bad_tree
        return pymupdf.open("pdf", _bad_tree(len(ids), "id"))
    return d


def _bars(col, k) -> list[int]:
    """ตำแหน่งกึ่งกลางของแถบดำในหนึ่งคอลัมน์ (หน่วยพิกเซลบนจอ)."""
    out, start = [], None
    for y, v in enumerate([*col, 255]):
        if v < 110 and start is None:
            start = y
        elif v >= 110 and start is not None:
            if (y - start) * k >= 4:
                out.append(round((start + y) / 2 * k))
            start = None
    return out


def panel_wrong(b, w) -> str:
    """แถบหน้าต้องตรงกับไฟล์ทุกช่อง: จำนวน ป้าย 'หน้า N' ภาพย่อ และสิ่งที่วาดบนจอจริง. คืน '' ถ้าถูก."""
    b.pump(120); th = w.thumbs; fresh = pymupdf.open("pdf", w.doc.tobytes()); n = fresh.page_count
    if not th.count() == len(w.viewer.pages) == w.doc.page_count == n:
        return f"counts: thumbnails {th.count()}, pages on screen {len(w.viewer.pages)}, file {n}"
    for i in range(n):
        it = th.item(i)
        if str(i + 1) not in it.text().split() or it.data(b.role) != i:
            return f"label {it.text()!r} at row {i + 1}"
        th.scrollToItem(it); b.qa.processEvents(); icon = it.icon().pixmap(it.icon().availableSizes()[0]).toImage()
        h = th._icon_rect(it).height(); shot = th.viewport().grab(th.visualItemRect(it)).toImage()
        pix = fresh[i].get_pixmap(matrix=pymupdf.Matrix(0.4, 0.4)); H = pix.height
        want = _bars([pix.pixel(int(pix.width * 0.3), y)[0] for y in range(H)], h / H)
        for what, img, tall in (("icon", icon, icon.height()), ("drawn", shot, int((h + 8) * shot.devicePixelRatio()))):
            got = _bars([img.pixelColor(int(img.width() * 0.3), y).lightness() for y in range(min(tall, img.height()))], h / icon.height() if what == "icon" else 1 / shot.devicePixelRatio())
            shift = got[0] - want[0] if got and want else 0             # ขอบว่างเหนือภาพ
            if len(got) != len(want) or abs(shift) > 12 or any(abs(a - z - shift) > 3 for a, z in zip(got, want)):
                return f"{what} of row {i + 1} shows another page: bars at {got}, expected {want}"
    th.scrollToBottom(); b.qa.processEvents(); last = th.visualItemRect(th.item(n - 1)).bottom() + 8       # ใต้หน้าสุดท้ายต้องว่าง
    if last < th.viewport().height() - 4:
        img = th.viewport().grab().toImage()
        if any(img.pixelColor(img.width() // 4, y).lightness() < 128 for y in range(last, th.viewport().height() - 2, 2)):
            return "something is still drawn below the last page"
    return ""


@check("delete pages: thumbnails disappear at once, whatever the page came from")
def _(b):
    from PySide6.QtCore import QMimeData, QPoint, Qt, QTimer, QUrl
    from PySide6.QtGui import QImage
    from PySide6.QtTest import QTest
    b.role = Qt.UserRole; bad, done = [], []
    ids = lambda w: [int(p.get_text().split()[0][2:]) if p.get_text().startswith("id") else 0 for p in w.doc]

    def delete(w, rows):
        th = w.thumbs; th.setFocus()
        for k, r in enumerate(rows):
            th.scrollToItem(th.item(r)); b.pump(20)
            QTest.mouseClick(th.viewport(), Qt.LeftButton, Qt.ControlModifier if k else Qt.NoModifier, th.visualItemRect(th.item(r)).center())
        n, t = [0], QTimer()

        def answer():                    # หน้าต่างยืนยัน: กด Delete อีกครั้ง (รอให้หน้าต่างพร้อมก่อน)
            box = b.qa.activeModalWidget(); n[0] += 1
            if box is not None and b.qa.activeWindow() is box:
                QTest.keyClick(box, Qt.Key_Delete)
            elif box is not None and n[0] > 40:
                bad.append(f"confirm window never became active ({type(b.qa.activeWindow()).__name__})"); box.reject()
        t.timeout.connect(answer); t.start(60); QTest.keyClick(th, Qt.Key_Delete); t.stop(); b.pump(60)

    def case(name, make, rows, want):
        w = make(); e = panel_wrong(b, w); delete(w, rows); e = e and "before: " + e or panel_wrong(b, w)
        if ids(w) != want:
            e = f"pages {ids(w)}, expected {want}. {e}"
        if not e:
            w.undo(); e = panel_wrong(b, w); e = e and "undo: " + e
        if not e:
            w.redo(); e = panel_wrong(b, w) or ("" if ids(w) == want else "redo: wrong pages"); w._write(str(b.dir / "saved.pdf")); e = e or panel_wrong(b, w)
        if not e and [p.get_text().split()[:1] for p in pymupdf.open(str(b.dir / "saved.pdf"))] != [p.get_text().split()[:1] for p in w.doc]:
            e = "saved file differs"
        done.append(name); e and bad.append(f"{name}: {e}"); b.close()
    size = (1100, 900)
    orig = lambda n=4: b.win(coded(range(1, n + 1)), size)

    def dropped(files, row):
        w = orig(3); th = w.thumbs; md = QMimeData(); md.setUrls([QUrl.fromLocalFile(f) for f in files])
        r = th.visualItemRect(th.item(row)); _drop(b, th.viewport(), md, QPoint(r.center().x(), r.bottom() - 4)); return w

    def pasted(rows, at, same=False):
        w = orig(3)
        if not same:
            w.load(b.file(coded([5, 6, 7])))
        b.pump(120); w.thumbs.clearSelection()
        for r in rows:
            w.thumbs.item(r).setSelected(True)
        QTest.keyClick(w.thumbs, Qt.Key_C, Qt.ControlModifier); w.tabs.setCurrentIndex(0); b.pump(120); w.paste_pages(at); return w

    def dragged(rows, row):          # ลากภาพย่อจากอีกหน้าต่างมาวาง
        w, src = orig(3), b.win(coded([5, 6, 7]), size); b.main._WINDOWS and None
        for r in rows:
            src.thumbs.item(r).setSelected(True)
        T = type(w.thumbs); old = T._drag_source; T._drag_source = lambda self, e: src.thumbs
        try:
            md = src.thumbs.model().mimeData([src.thumbs.indexFromItem(i) for i in src.thumbs.selectedItems()])
            r = w.thumbs.visualItemRect(w.thumbs.item(row)); _drop(b, w.thumbs.viewport(), md, QPoint(r.center().x(), r.bottom() - 4))
        finally:
            T._drag_source = old
        if src.doc.page_count != 3 or src.thumbs.count() != 3:
            bad.append("drag from another window changed the source file")
        return w

    def step(w, f):
        f(w); b.pump(120); return w
    five = b.file(coded([5, 6])); broken = b.file(coded([1, 2], bad_tree=True)); im = QImage(300, 400, QImage.Format_RGB32); im.fill(0xFFFFFF); png = str(b.dir / "p.png"); im.save(png)
    case("original, first", orig, [0], [2, 3, 4]); case("original, last", orig, [3], [1, 2, 3]); case("original, several", orig, [0, 2], [2, 4])
    case("dropped file, delete the new page", lambda: dropped([five], 0), [1], [1, 6, 2, 3])
    case("dropped file, delete an old page", lambda: dropped([five], 2), [0], [2, 3, 5, 6])
    case("dropped file with a broken page tree", lambda: dropped([broken], 0), [1], [1, 2, 2, 3])
    case("dropped picture", lambda: dropped([png], 1), [2], [1, 2, 3])
    case("pasted from another tab", lambda: pasted([0, 2], 1), [1], [1, 7, 2, 3])
    case("pasted copy of the same file", lambda: pasted([0], 1, True), [1], [1, 2, 3])
    case("dragged from another window", lambda: dragged([1, 2], 0), [2], [1, 6, 2, 3])
    case("after moving pages", lambda: step(orig(), lambda w: w.reorder_pages([3, 0, 1, 2])), [0], [1, 2, 3])
    case("after saving", lambda: step(dropped([five], 0), lambda w: w._write(str(w.path))), [1, 2], [1, 2, 3])
    return not bad, f"{len(done)} cases (each also undo, redo, save): {'; '.join(bad) or 'all correct'}"


@check("rotate one page: the others stay, pages never overlap")
def _(b):
    w = b.win(pages_doc(4)); th = w.thumbs
    th.item(2).setSelected(True); w._rotate_from_thumb(2, 90); b.pump(300)
    w.viewer.set_doc(w.doc); b.pump(250)
    rot = [p.rotation for p in w.doc]
    g = [x.geometry() for x in w.viewer.pages]
    lap = any(g[i].intersects(g[i + 1]) for i in range(3))
    kids = sum(isinstance(c, b.main.PageWidget) and c.isVisible() for c in w.viewer.container.children() if hasattr(c, "isVisible"))
    return rot == [0, 0, 90, 0] and not lap and kids == 4, f"rotation {rot} overlap={lap} page widgets={kids}"


@check("page numbers change: [Check] marks and running OCR follow their page")
def _(b):
    w = b.win(pages_doc(5)); v, st = w.viewer, w.cur

    class Job:
        index = 3
    v.ocr_review, st.auto_ocr_tried, st.ocr_worker = {3: ["m"]}, {0, 3}, Job()
    seen = []

    def note():
        seen.append((dict(v.ocr_review), set(st.auto_ocr_tried), st.ocr_worker.index))
    from .pagetree import remove_pages
    w._snapshot(); st.doc, _why = remove_pages(st.doc, [1], w.history[-1]["data"]); w._changed("x"); note()
    w.undo(); note()
    w.reorder_pages([3, 0, 1, 2, 4]); note()
    w._write(str(b.dir / "follow.pdf"))
    w._snapshot(); st.doc, _why = remove_pages(st.doc, [0], w.history[-1]["data"]); w._changed("x"); note()
    st.ocr_worker = None
    want = [({2: ["m"]}, {0, 2}, 2), ({3: ["m"]}, {0, 3}, 3), ({0: ["m"]}, {1, 0}, 0), ({}, {0}, -1)]
    return seen == want, str(seen)


# ---------------------------------------------------------------- ฟอร์ม
@check("form: fill on the page without a pop-up, save while typing, click again after saving")
def _(b):
    from PySide6.QtWidgets import QInputDialog
    names = ("getText", "getItem", "getMultiLineText"); old, pop = [getattr(QInputDialog, n) for n in names], []
    for n in names:
        setattr(QInputDialog, n, staticmethod(lambda *a, **k: (pop.append(1), ("", False))[1]))
    try:
        w = b.win(form_doc()); b.click(w, (100, 180, 320, 202)); ed = w._ff()
        if ed is None:
            return False, "field did not open"
        ed.insertPlainText("Gamma 42"); w.tb_panel.size_box.setValue(9); b.pump()
        right = w.inspector() is w.tb_panel
        w.save(); b.pump(150)
        saved = field(pymupdf.open("pdf", Path(w.path).read_bytes()), "f2")[:2]
        b.click(w, (100, 100, 320, 122)); again = w._ff() is not None and w._ff().text()
    finally:
        for n, f in zip(names, old):
            setattr(QInputDialog, n, f)
    return saved == ("Gamma 42", 9) and again == "Alpha" and right and not pop, f"saved {saved}, reopened {again!r}, panel on the right={right}, pop-ups={len(pop)}"


@check("form: Clear form really empties text fields")
def _(b):
    from PySide6.QtWidgets import QMessageBox
    old = QMessageBox.question; QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
    try:
        w = b.win(form_doc()); w.clear_form(); b.pump(100)
    finally:
        QMessageBox.question = old
    d = pymupdf.open("pdf", w.doc.tobytes()); vals = [field(d, f"f{k}")[0] for k in range(3)]
    left = [t for t in ("Alpha", "Beta") if t in d[0].get_text()]
    return not any(vals) and not left, f"values {vals}, still drawn {left}"


@check("form: other fields stay visible while page text is edited")
def _(b):
    d = form_doc(); d[0].insert_text((100, 300), "Editable line", fontsize=14)
    w = b.win(d, mode="edittext"); pw = w.viewer.pages[0]
    r = pw.disp_rect(pymupdf.Rect(103, 103, 200, 119)).toRect(); before = ink(pw.grab(r).toImage())
    for _k in range(2):                    # ครั้งที่สองคือครั้งที่เคยหาย
        w._start_inline(0, next(p for p in w.viewer.paras_on(0) if "Editable" in p.text)); w.viewer.inline.edit.insertPlainText("X "); b.pump(500)
        now = ink(pw.grab(r).toImage()); w.viewer.inline.cancel(); b.pump(100)
    return bool(before and now) and all(abs(x - y) <= 2 for x, y in zip(before, now)), f"ink before {before}, while editing {now}"


# ---------------------------------------------------------------- แก้ข้อความ
def _edit(doc, find: str, new: str, **opts):
    from .textedit import BlockEditor, BlockOptions, paragraphs_on_page
    pa = next(p for p in paragraphs_on_page(doc[0]) if find in p.text)
    ed = BlockEditor(doc, pa); r = ed.commit(pa.text.replace(find, new), BlockOptions(**opts))
    return r


@check("edit text: click does not move or change the text")
def _(b):
    d = pymupdf.open(); p = d.new_page(); p.insert_font("ar", latin_font())
    p.insert_text((80, 120), "Shipment details for container", fontname="ar", fontsize=14)
    w = b.win(d, mode="edittext"); pw = w.viewer.pages[0]; r = pw.disp_rect(pymupdf.Rect(82, 108, 270, 118)).toRect()
    a = ink(pw.grab(r).toImage(), 110)
    b.click(w, (80, 108, 270, 122)); b.pump(300); ed = w.viewer.inline
    if ed is None:
        return False, "editor did not open"
    ed.edit.clearFocus(); b.pump(60); z = ink(pw.grab(r).toImage(), 110)
    label = bool(ed.pw is pw)
    w.viewer.finish_inline(); b.pump(200)
    touched = [w.cur.dirty]
    from .thaitext import _CMAP_HEAD, _CMAP_TAIL, _parse_cmap       # ฟอนต์ Windows: ช่องว่างในไฟล์อ่านได้เป็น NBSP
    import re
    e = pymupdf.open("pdf", d.tobytes()); cx = int(re.search(r"/ToUnicode (\d+) 0 R", e.xref_object(e[0].get_fonts()[0][0], compressed=True))[1])
    m = {g: "\u00a0" if u == " " else u for g, u in _parse_cmap(e.xref_stream(cx)).items() if len(u) == 1 and ord(u) < 0x250}
    e.update_stream(cx, _CMAP_HEAD + b"".join(b"1 beginbfchar\n<%04X> <%04X>\nendbfchar\n" % (g, ord(u)) for g, u in m.items()) + _CMAP_TAIL)
    w2 = b.win(e, mode="edittext"); nb = "\xa0" in w2.doc[0].get_text(); b.click(w2, (80, 108, 270, 122)); opened = w2.viewer.inline is not None
    w2.viewer.finish_inline(); b.pump(100); touched.append(w2.cur.dirty)
    ok = a and z and all(abs(x - y) <= 2 for x, y in zip(a, z)) and not any(touched) and nb and opened
    return ok and label, f"ink before {a}, in the editor {z}, file changed={touched}, NBSP file={nb}"


@check("edit text: a Thai word keeps the original font for the rest")
def _(b):
    d = pymupdf.open(); p = d.new_page(); p.insert_font("ar", latin_font())
    p.insert_text((80, 120), "Total amount due", fontname="ar", fontsize=14)
    d = pymupdf.open("pdf", d.tobytes()); was = {s["font"] for x in d[0].get_text("dict")["blocks"] for l in x["lines"] for s in l["spans"]}
    r = _edit(d, "amount", "ยอดเงิน")
    fonts = {s["text"].strip(): s["font"] for x in d[0].get_text("dict")["blocks"] for l in x["lines"] for s in l["spans"] if s["text"].strip()}
    latin = {f for t, f in fonts.items() if "Total" in t or "due" in t}; thai = {f for t, f in fonts.items() if "ยอด" in t}
    same = {f.split("+")[-1].split("-")[0].lower() for f in latin} == {f.split("+")[-1].split("-")[0].lower() for f in was}
    return r.ok and same and bool(thai), f"was {was}, now {fonts}"


@check("edit text: pushing content down leaves no hidden duplicates, words are not split")
def _(b):
    d = pymupdf.open(); p = d.new_page(width=320, height=500); p.insert_font("ar", latin_font())
    for i, t in enumerate(("The declared value(s) of goods", "are listed in the table below.")):
        p.insert_text((40, 80 + i * 16), t, fontname="ar", fontsize=12)
    p.insert_text((40, 114), "UNIQUEWORD stays once", fontname="ar", fontsize=12)
    d = pymupdf.open("pdf", d.tobytes()); y0 = d[0].search_for("UNIQUEWORD")[0].y0
    r = _edit(d, "below.", "below, with every item value(s) and the full description of each item value(s) added here.", push=True)
    d = pymupdf.open("pdf", d.tobytes()); t = d[0].get_text().replace("\xa0", " ")
    hits = d[0].search_for("UNIQUEWORD"); split = t.count("value(s)")
    return r.ok and len(hits) == 1 and hits[0].y0 > y0 + 5 and split == 3, f"copies={len(hits)}, moved {hits[0].y0 - y0 if hits else 0:.0f} pt, value(s) intact {split}/3"


@check("edit text: missing font is told in words and keeps the width")
def _(b):
    from .textedit import BlockEditor, paragraphs_on_page
    d = pymupdf.open(); p = d.new_page(); p.insert_text((80, 120), "Reference number 12345", fontname="helv", fontsize=14)
    for x in range(1, d.xref_length()):            # ฟอนต์ที่ไม่มีทั้งในไฟล์และในเครื่อง
        if d.xref_get_key(x, "Subtype")[1] == "/Type1":
            d.xref_set_key(x, "BaseFont", "/NoSuchFontXyz")
    d = pymupdf.open("pdf", d.tobytes()); pa = paragraphs_on_page(d[0])[0]; wd = pa.bbox.width
    ed = BlockEditor(d, pa); kinds = {f[3] for f in ed.fonts_for("Reference number 12346").fonts.values()}
    r = ed.commit("Reference number 12346", __import__("core.textedit", fromlist=["x"]).BlockOptions())
    now = paragraphs_on_page(d[0])[0].bbox.width
    return r.ok and r.font_kind in ("fallback", "substitute") and abs(now - wd) < wd * 0.06, f"font {r.font_label!r} ({r.font_kind}, {kinds}), width {wd:.0f} -> {now:.0f}"


@check("edit text: embedded font is found although its name is written differently")
def _(b):
    from .textedit import _embedded_font
    d = pymupdf.open(); p = d.new_page(); p.insert_font("s", sarabun()); p.insert_text((80, 120), "ทดสอบ", fontname="s", fontsize=14)
    d = pymupdf.open("pdf", d.tobytes()); base = d[0].get_fonts()[0][3].split("+")[-1]
    names = ["Sarabun-Regular", "Sarabun Regular", "Sarabun", "SarabunRegular"]
    assert "sarabun" in base.lower(), base; got = [bool(_embedded_font(d, d[0], n)) for n in names]; other = _embedded_font(d, d[0], "Tahoma")
    return all(got) and other is None, f"{dict(zip(names, got))}, other font: {other is not None}"


@check("repair: Thai text that copies as garbage")
def _(b):
    import re
    from .textfix import repair_text_layer
    from .thaitext import _CMAP_HEAD, _CMAP_TAIL, _parse_cmap
    want = "ชื่อ ที่อยู่ นี้ ก่อน ป้าย"; ar = pymupdf.Archive(str(Path(sarabun()).parent)); d = pymupdf.open()
    css = "@font-face {font-family: S; src: url(Sarabun-Regular.ttf);} * {font-family: S; font-size: 20pt;}"
    d.new_page().insert_htmlbox(pymupdf.Rect(80, 80, 500, 200), f"<div>abc</div><div>{want}</div>", css=css, archive=ar)
    for x in range(1, d.xref_length()):     # วรรณยุกต์ที่ถูกจัดตำแหน่งไม่มีค่าตัวอักษร = ไฟล์แบบที่คัดลอกแล้วเพี้ยน
        m = re.search(r"/ToUnicode (\d+) 0 R", d.xref_object(x, compressed=True))
        if m:
            t = {g: u for g, u in _parse_cmap(d.xref_stream(int(m[1]))).items() if u != chr(g)}
            d.update_stream(int(m[1]), _CMAP_HEAD + b"%d beginbfchar\n" % len(t) + b"".join(b"<%04X> <%s>\n" % (g, u.encode("utf-16-be").hex().encode()) for g, u in t.items())
                            + b"endbfchar\n" + _CMAP_TAIL)
    line = lambda: d[0].get_text().strip().split("\n")[-1].strip()
    d = pymupdf.open("pdf", d.tobytes()); broken = line(); n = repair_text_layer(d); d = pymupdf.open("pdf", d.tobytes()); fixed = line()
    return broken != want and n > 0 and fixed == want and repair_text_layer(d) == 0, f"{broken!r} -> {fixed!r}, {n} glyphs"


# ---------------------------------------------------------------- ภาษาไทย
@check("search: Thai tone mark stored before the vowel; wrapped text has no hidden spaces")
def _(b):
    from .thaitext import normalize_thai, search_page
    from . import textbox as T
    d = pymupdf.open(); p = d.new_page(); p.insert_font("s", sarabun())
    p.insert_text((80, 100), "ท\u0e48\u0e35น\u0e49\u0e35", fontname="s", fontsize=16)       # วรรณยุกต์มาก่อนสระ (แบบ Loma)
    st = T.with_changes(T.load_default("addtext"), size=14)
    T.add_page_text(p, pymupdf.Rect(80, 200, 220, 230), "บริษัทขนส่งสินค้าระหว่างประเทศจำกัดมหาชน", st, wrap=True)
    d = pymupdf.open("pdf", d.tobytes()); p = d[0]
    hit = len(search_page(p, "ที่")), len(search_page(p, "ขนส่ง")); zw = "\u200b" in p.get_text()
    return hit[0] >= 1 and hit[1] >= 1 and not zw and normalize_thai("ท\u0e48\u0e35") == "ท\u0e35\u0e48", f"hits {hit}, zero-width spaces={zw}"


# ---------------------------------------------------------------- กล่องข้อความ / คอมเมนต์
@check("text box: typing looks the same as the finished box")
def _(b):
    from . import textbox as T
    w = b.win(pymupdf.open("pdf", pages_doc(1).tobytes())); w.set_mode("comment"); b.pump(100); bad, seen = [], []
    for k, path in enumerate((sarabun(), latin_font())):
        st = T.with_changes(T.load_default(), font_path=path, font_name=Path(path).stem, size=16, border=None, bw=0, fill=None)
        y = 200 + 120 * k
        w._tb_new(0, pymupdf.Rect(100, y, 330, y + 20)); ed = w.viewer.inline; ed.apply_style(st)
        ed.insertPlainText("Hello Box\nline two"); b.pump(80); pw = w.viewer.pages[0]
        g = pw.disp_rect(pymupdf.Rect(98, y - 6, 335, y + 60)).toRect()
        c = ed.textCursor(); c.movePosition(c.MoveOperation.Start); ed.setTextCursor(c); ed.clearFocus(); ed.setCursorWidth(0); b.pump(40)
        a = _text_ink(pw.grab(g).toImage()); w.viewer.finish_inline(); w.viewer.select_ann(None); b.pump(300)
        z = _text_ink(pw.grab(g).toImage()); seen.append((Path(path).stem, a, z))
        if not a or not z or any(abs(x - y_) > 2 for x, y_ in zip(a, z)):
            bad.append(Path(path).stem)
    return not bad, str(seen)


def _text_ink(img):
    """กรอบหมึกดำของตัวหนังสือ โดยไม่นับเส้นตรงยาวของกรอบ/จุดจับ (แถวหรือคอลัมน์ที่มืดเกิน 60%)."""
    W, H = img.width(), img.height()
    dark = [[max(img.pixelColor(x, y).red(), img.pixelColor(x, y).green(), img.pixelColor(x, y).blue()) < 110 for x in range(W)] for y in range(H)]
    ys = [y for y in range(H) if 0 < sum(dark[y]) < 0.6 * W]; xs = [x for x in range(W) if 0 < sum(dark[y][x] for y in range(H)) < 0.6 * H]
    return (xs[0], ys[0], xs[-1], ys[-1]) if xs and ys else None


@check("text never disappears: long Thai without spaces in a narrow box, searchable after saving")
def _(b):
    from . import formfield as F, textbox as T
    from .thaitext import search_page
    long = "ที่อยู่บริษัทขนส่งสินค้าระหว่างประเทศจำกัดมหาชน"; bad = []
    same = lambda a, z: "".join(a.split()).replace("\u0e4d\u0e32", "\u0e33") == "".join(z.split())
    for path in (sarabun(), latin_font()):
        st = T.with_changes(T.load_default(), font_path=path, font_name=Path(path).stem, size=14)
        for t in (long, "A\t" + long, "Internationalizationofcontainers and " + long):
            for width in (140, 60):
                r = pymupdf.Rect(80, 200, 80 + width, 230)
                d = pymupdf.open(); T.add_textbox(d.new_page(), r, t, st); e = pymupdf.open(); T.add_page_text(e.new_page(), r, t, st, wrap=True)
                for kind, x in (("box", d), ("page text", e)):
                    x = pymupdf.open("pdf", x.tobytes())
                    if not same(x[0].get_text(), t) or not search_page(x[0], "ที่อยู่"):
                        bad.append((kind, Path(path).stem, width, x[0].get_text()[:20]))
    d = pymupdf.open(); p = d.new_page(); f = pymupdf.Widget(); f.field_name, f.field_type = "a", pymupdf.PDF_WIDGET_TYPE_TEXT
    f.field_flags, f.rect, f.text_fontsize = pymupdf.PDF_TX_FIELD_IS_MULTILINE, pymupdf.Rect(80, 100, 220, 220), 12
    p.add_widget(f); d = pymupdf.open("pdf", d.tobytes()); w = next(d[0].widgets()); x = w.xref; st = T.with_changes(F.style_of(d[0], w), size=12)
    F.set_field(d, 0, x, long, st); got = pymupdf.open("pdf", d.tobytes())[0].get_text()
    if not same(got, long):
        bad.append(("form field", got[:20]))
    return not bad, f"wrong: {bad[:4]}"


@check("text box: border keeps its colour")
def _(b):
    from . import textbox as T
    d = pymupdf.open(); p = d.new_page(); st = T.with_changes(T.load_default(), border=(0, 0, 1), bw=3, fill=None)
    r = pymupdf.Rect(T.add_textbox(p, pymupdf.Rect(100, 100, 260, 130), "x", st).rect)
    px = pymupdf.open("pdf", d.tobytes())[0].get_pixmap(dpi=144)
    near = [px.pixel(int(r.x0 * 2) + k, int((r.y0 + r.y1))) for k in range(0, 9)]
    return any(c[2] > 200 and c[0] < 80 for c in near), f"pixels at the left edge {sorted(set(near))[:3]}"


@check("text box: can be clicked and deleted right after saving")
def _(b):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from . import textbox as T
    d = pages_doc(1)
    for _n in range(6):                        # วัตถุที่ไม่มีใครใช้ -> บันทึกแล้วเลขวัตถุเลื่อน
        d.update_object(d.get_new_xref(), "<< /Junk true >>")
    for y, t in ((300, "Box one"), (400, "Box two")):
        T.add_textbox(d[0], pymupdf.Rect(100, y, 260, y + 20), t, T.load_default())
    w = b.win(mode="pointer"); w.load(b.file(d)); w.set_mode("pointer"); w.viewer.set_doc(w.doc); b.pump(150)
    for _n in range(6):
        w.doc.update_object(w.doc.get_new_xref(), "<< /Junk true >>")
    T.add_textbox(w.doc[0], pymupdf.Rect(100, 500, 260, 520), "Box three", T.load_default()); w._changed("t"); b.pump(150)
    before = max(x.xref for x in w.doc[0].annots()); b.click(w, (110, 503, 250, 518)); a = w.viewer.sel_ann is not None
    b.click(w, (300, 600, 320, 620)); w._write(w.cur.path and str(w.cur.path)); b.pump(100); after = max(x.xref for x in w.doc[0].annots())
    b.click(w, (110, 503, 250, 518)); z = w.viewer.sel_ann is not None
    QTest.keyClick(w.viewer.pages[0], Qt.Key_Delete); b.pump(200); left = [x.info["content"] for x in w.doc[0].annots()]
    return a and z and before != after and left == ["Box one", "Box two"], f"object number {before} -> {after}, selected {a}/{z}, left {left}"


@check("comments: select all + Delete removes every one, one undo restores")
def _(b):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    d = pages_doc(2)
    for p in d:
        for i in range(3):
            p.add_text_annot((300, 200 + i * 40), f"note {i}")
    w = b.win(d); w._show_comments(); b.pump(120); n = w.cm_list.count(); w.cm_list.setFocus()
    w.cm_list.setCurrentRow(0); w.cm_list.selectAll(); QTest.keyClick(w.cm_list, Qt.Key_Delete); b.pump(200); left = w.cm_list.count()
    w.undo(); b.pump(150)
    return (n, left, w.cm_list.count()) == (6, 0, 6), f"{n} -> {left}, after undo {w.cm_list.count()}"


@check("pointer: click a highlight, Delete removes it")
def _(b):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    d = pages_doc(1); r = d[0].search_for("Page1")[0]; d[0].add_highlight_annot(r)
    w = b.win(d, mode="pointer"); b.click(w, r); sel = w.viewer.sel_ann is not None
    QTest.keyClick(w.viewer.pages[0], Qt.Key_Delete); b.pump(200)
    return sel and not list(w.doc[0].annots()) and "Page1" in w.doc[0].get_text(), f"selected={sel}, left={len(list(w.doc[0].annots()))}"


@check("right-click menu: the item under the mouse stays readable")
def _(b):
    from PySide6.QtWidgets import QMenu
    w = b.win(); m = QMenu(w); acts = [m.addAction("Delete highlight"), m.addAction("Copy text")]
    m.popup(w.mapToGlobal(w.rect().center())); m.setActiveAction(acts[0]); b.pump(120)
    img = m.grab(m.actionGeometry(acts[0])).toImage(); m.close()
    L = [img.pixelColor(x, y).lightness() for y in range(4, img.height() - 4) for x in range(8, img.width() - 8)]
    bg = sorted(L)[len(L) // 2]; far = sum(abs(v - bg) > 110 for v in L)
    return far > 30, f"background {bg}, contrasting pixels {far}"


# ---------------------------------------------------------------- OCR
def scan_doc() -> pymupdf.Document:
    d = pages_doc(1, "Invoice 2569/00"); px = d[0].get_pixmap(dpi=200)
    s = pymupdf.open(); s.new_page().insert_image(s[0].rect, pixmap=px)
    return s


@check("auto OCR: progress card with %, does not block, text usable once")
def _(b):
    from .ocr import add_ocr_layer, is_scanned_page, remove_ocr_text
    w = b.win(scan_doc()); seen = []
    if not (w.tessdata and w.tess_exe):
        return False, "no tesseract"
    w.set_mode("edittext")
    end = time.monotonic() + 40
    while time.monotonic() < end:
        b.pump(15)
        if w.busy_active():
            seen.append((w.busy.pct.text(), w.busy.modal, w.busy.title.text()))
        if getattr(w, "_auto_ocr_worker", None) is None and "2569" in w.doc[0].get_text():
            break
    n = w.doc[0].get_text().count("2569"); gone = not w.busy_active(); p = w.doc[0]
    pct = [int(s[0].strip("~%") or 0) for s in seen]
    remove_ocr_text(p, [p.rect]); left = p.get_text().strip()
    ok = seen and n == 1 and gone and not left and not any(m for _a, m, _t in seen) and pct == sorted(pct) and any("%" in s[0] for s in seen)
    return bool(ok), f"card seen {len(seen)}x, {pct[:1]}..{pct[-1:]}%, copies of the text {n}, card closed={gone}, left after removal {left!r}"


@check("closing the program while OCR is reading")
def _(b):
    w = b.win(scan_doc()); w.set_mode("edittext"); b.until(lambda: getattr(w, "_auto_ocr_worker", None) is not None, 5); wk = getattr(w, "_auto_ocr_worker", None)
    if wk is None:
        return False, "OCR did not start"
    for st in w._states():
        st.dirty = False
    t = time.monotonic(); w.close(); took = time.monotonic() - t
    return not w.isVisible() and wk.isFinished() and took < 8, f"closed in {took:.1f}s, thread finished={wk.isFinished()}"


# ---------------------------------------------------------------- หน้าต่าง
@check("several right panels at once on a small screen: nothing squashed")
def _(b):
    w = b.win(pages_doc(1), size=(1280, 640), mode="comment"); w._show_comments(); w.dock_history.show(); w.set_mode("comment"); b.pump(250)
    P = w.tb_panel; hs = [(type(x).__name__, x.height(), x.minimumSizeHint().height()) for x in (P.font_box, P.size_box, P.color_box, P.width_box, P.fill_box, P.style_row.under)]
    return all(h >= m - 1 for _n, h, m in hs), str(hs)


@check("All tools: 5 equal columns, no scrolling, every tool has an icon, names never run into shortcuts")
def _(b):
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QFontMetrics
    from PySide6.QtTest import QTest
    from . import i18n
    old, out, bad = i18n.LANG, [], []
    try:
        for lang in ("th", "en"):
            i18n.LANG = lang; w = b.win(pages_doc(1), size=(1280, 720)); t = w.all_tools
            n0 = sum(x.isVisible() for x in b.qa.topLevelWidgets()); w.all_btn.click(); b.pump(250)      # ครั้งแรกที่เปิด: ต้องค้างอยู่ และไม่มีหน้าต่างอื่นโผล่
            if not t.isVisible() or sum(x.isVisible() for x in b.qa.topLevelWidgets()) != n0 + 1:
                bad.append((lang, "does not stay open", t.isVisible(), [type(x).__name__ for x in b.qa.topLevelWidgets() if x.isVisible()]))
            t.close()
            tools = [c for c, _a in t.chips if not c.chip]
            for width, height in ((1920, 1040), (1280, 720), (900, 700)):
                t.area = QRect(0, 0, width, height); t.popup(w.all_btn); b.pump(120)
                if not t.isVisible():
                    bad.append((lang, width, "closed by itself"))
                cards = [c for c, _bs in t.cards]; bar = t.scroll.verticalScrollBar().maximum()
                if t.width() > width or t.height() > height or len({c.width() for c in cards}) != 1 \
                        or max(c.geometry().right() for c in cards) > t.scroll.viewport().width():
                    bad.append((lang, width, "size", t.width(), t.height()))
                if width >= 1280 and (t._ncols != 5 or bar or len({c.height() for c in cards}) != 1 or t.height() > 560):
                    bad.append((lang, width, "columns", t._ncols, bar, t.height()))
                for c, _a in t.chips:
                    need = QFontMetrics(c._text_font()).horizontalAdvance(c.text()) + c._side()
                    if need > c.width() + 1 or len(c.text()) < min(4, len(c.label)) or width >= 1280 and "…" in c.text():
                        bad.append((lang, width, c.text()))
                t.close()
            sizes = [len(bs) for _c, bs in t.cards]
            if max(sizes) - min(sizes) > 2:             # คอลัมน์ไม่สมดุล
                bad.append((lang, sizes))
            blank = [c.label for c in tools if c.action_.icon().isNull()] + [c.label for c, _a in t.chips if c.chip and c.right_text()]     # แถบล่าง: คีย์ลัดเคยทับชื่อ
            r = w.mode_actions["rect"].icon(); on = r.pixmap(18, 18, r.Mode.Normal, r.State.On).toImage()      # เครื่องมือที่เลือกอยู่: ไอคอนในเมนู (พื้นขาว) ต้องไม่เป็นสีขาว
            if on != r.pixmap(18, 18, r.Mode.Normal, r.State.Off).toImage():
                blank.append("white icon in menus")
            seen = [id(a) for _c, a in t.chips]
            if blank or len(seen) != len(set(seen)):
                bad.append((lang, "no icon", blank))
            t.area = QRect(0, 0, 1920, 1040); t.popup(w.all_btn); b.pump(60); size = t.size(); q, want = {"th": ("ลายน้ำ", w.a_watermark), "en": ("page", w.a_insert)}[lang]
            t.find.setText(q); b.pump(60); shown = [c.label for c in tools if c.isVisible()]
            if t._first is None or t._first.action_ is not want or t.size() != size or "Comment" in shown or "↵" not in t._first.right_text():
                bad.append((lang, "search", t._first and t._first.label, shown))
            t.find.setText("zzzz"); b.pump(40)
            if not t.none.isVisible():
                bad.append((lang, "no message when nothing is found"))
            t.find.setText(w.mode_actions["rect"].text() if lang == "th" else "Rectangle"); b.pump(40); QTest.keyClick(t.find, Qt.Key_Return); b.pump(60)
            if w.mode != "rect" or t.isVisible():
                bad.append((lang, "Enter", w.mode))
            out.append((lang, len(t.chips), sizes)); b.close()
    finally:
        i18n.LANG = old
    return not bad and all(n > 50 for _l, n, _s in out), f"{out} wrong: {bad[:5]}"


@check("arrows are visible in number boxes and drop-downs")
def _(b):
    from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QVBoxLayout, QWidget
    from . import chrome
    h = QWidget(); h.setStyleSheet(chrome.qss()); lay = QVBoxLayout(h); sp, cb = QDoubleSpinBox(), QComboBox(); cb.addItems(["Font"])
    lay.addWidget(sp); lay.addWidget(cb); h.resize(260, 90); h.show(); b.pump(150)
    n = []
    for x, side in ((sp, 22), (cb, 24)):
        im = x.grab().toImage(); k = im.devicePixelRatio()
        L = [im.pixelColor(i, j).lightness() for i in range(int(im.width() - side * k), int(im.width() - 3 * k)) for j in range(int(3 * k), int(im.height() - 3 * k))]
        bg = sorted(L)[len(L) // 2]; n.append(sum(abs(v - bg) > 90 for v in L))
    h.close()
    return n[0] > 8 and n[1] > 4, f"arrow pixels: number box {n[0]}, drop-down {n[1]}"


@check("properties panel: stays put when things are selected; fold is remembered")
def _(b):
    from . import textbox as T
    w = b.win(pages_doc(1)); b.steady(lambda: (w.viewer.zoom, w.viewer.viewport().width())); base = (w.edit_bar.isVisible(), w.edit_bar.width(), w.viewer.width(), round(w.viewer.zoom, 3)); seen = {base}
    w._snapshot(); a = T.add_textbox(w.doc[0], pymupdf.Rect(80, 300, 300, 320), "box", T.load_default()); x = a.xref; del a
    w._changed("t", rebuild=False, pages=[0])
    for step in (lambda: w.viewer.select_ann(0, x), lambda: w.viewer.select_ann(None), lambda: w.set_mode("edittext"),
                 lambda: w._start_inline(0, w.viewer.paras_on(0)[0]), lambda: w.viewer.inline.cancel(), lambda: w.set_mode("comment"), lambda: w.set_mode("pointer")):
        step(); b.pump(120); seen.add((w.edit_bar.isVisible(), w.edit_bar.width(), w.viewer.width(), round(w.viewer.zoom, 3)))
    w.props_fold.click(); b.pump(150); fold = w.edit_bar.width(); w2 = b.win(); kept = w2.props_collapsed
    w.props_edge.click(); b.pump(150); back = w.edit_bar.width()
    return len(seen) == 1 and base[0] and fold < 60 and kept and back == base[1], f"sizes {seen}, folded {fold}, remembered={kept}, open again {back}"


@check("top bars: tabs above the tools, equal widths, low, nothing hidden behind »")
def _(b):
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QToolBar, QToolButton
    from . import i18n
    old, out, ok = i18n.LANG, [], True
    try:
        for lang in ("th", "en"):
            i18n.LANG = lang; w = b.win(size=(1280, 720))
            for k in range(3):
                w.load(b.file(pages_doc(1), f"{lang} a rather long file name {k}.pdf"))
            b.pump(250); tb = w.seg_tabs; ws = {tb.tabRect(i).width() for i in range(tb.count())}
            above = w.tabs_tb.mapTo(w, QPoint(0, 0)).y() < w.tool_tb.mapTo(w, QPoint(0, 0)).y(); high = w.tabs_tb.height() + w.tool_tb.height()
            hid = [t.objectName() for t in w.findChildren(QToolBar) if t.isVisible() for x in t.findChildren(QToolButton, "qt_toolbar_ext_button") if x.isVisible()]
            out.append((lang, above, len(ws), high, hid, w.files_btn.text())); ok &= above and len(ws) == 1 and high <= 125 and not hid and "(3)" in w.files_btn.text(); b.close()
    finally:
        i18n.LANG = old
    return bool(ok), str(out)


@check("window opens inside the screen")
def _(b):
    w = b.main.MainWindow(); b.wins.append(w); b.main._show_on_screen(w); b.pump(150)
    av, g = w.screen().availableGeometry(), w.frameGeometry()
    return (w.isMaximized() or g.top() >= av.top() - 1 and av.adjusted(-10, -10, 10, 10).contains(g)), f"screen {av.width()}x{av.height()}, window top {g.top()}, maximized={w.isMaximized()}"


@check("pages and thumbnails are drawn at the real screen scale")
def _(b):
    old = b.main._dpr; b.main._dpr = lambda w: 1.5
    try:
        P, sent = b.main.PageWidget, []; P.setPixmap = lambda self, x: (sent.append((self.width(), x)), super(P, self).setPixmap(x))[1]
        try:
            w = b.win(pages_doc(1)); pw = w.viewer.pages[0]
            b.until(lambda: sent and sent[-1][1].devicePixelRatio() == 1.5, 5); pm = sent[-1][1]      # ภาพชั่วคราวตอนเปลี่ยนขนาดมาก่อนภาพจริง
        finally:
            del P.setPixmap
        got = (round(pm.width() / pw.width(), 2), pm.devicePixelRatio()); ic = w.thumbs.item(0).icon().availableSizes()[0]
    finally:
        b.main._dpr = old
    box = w.thumbs.iconSize(); k = max(ic.width() / box.width(), ic.height() / box.height())
    return abs(got[0] - 1.5) < 0.02 and got[1] == 1.5 and k > 0.95, f"page {got}, thumbnail fills {k:.2f} of its box"


# ---------------------------------------------------------------- อัปเดต / Windows
@check("update: no bar when up to date, script is safe for Thai folders")
def _(b):
    from types import SimpleNamespace as R
    from .updater import make_script
    w = b.win(); rel = lambda v: R(version=v, notes="", page=""); shown = []
    w.upd_bar.show(); w.upd_rel = rel(b.main.VERSION)
    for v in (b.main.VERSION, "0.0.1", "999.0.0"):
        w._on_update_found(rel(v), False); shown.append(not w.upd_bar.isHidden())
    s = make_script("PDFThai.exe", True)
    return shown == [False, False, True] and s.isascii() and "/IS /IT" in s and "%~dp0" in s and "\r\n" in s, f"bar shown for same/older/newer: {shown}"


@check("open file is not locked: it can be replaced while open")
def _(b):
    w = b.win(pages_doc(2)); f = Path(w.path); g = f.with_name("moved.pdf")
    os.replace(f, g); os.replace(g, f); w._write(str(f))
    return pymupdf.open("pdf", f.read_bytes()).page_count == 2, "renamed and saved over"


@check("compare files: engine finds exactly the changed words, numbers, rows, pages")
def _(b):
    from . import compare as C
    from .textbox import bundled_font             # ตัวที่แพ็กแล้วเก็บฟอนต์คนละที่กับซอร์ส
    rows = [("MSKU1234567", "120 CTNS", "12,500.00"), ("TCLU7654321", "98 CTNS", "9,870.50"), ("EITU5550001", "98 CTNS", "9,870.50")]

    def bill(rows, thai="ส่งสินค้าไปยังคลังลาดกระบังวันที่ 15 มกราคม", stamp=False, back=False, down=0, name="SIAM EXPORT CO., LTD."):
        d = pymupdf.open(); p = d.new_page(); p.insert_font("h", latin_font()); p.insert_font("s", bundled_font())
        T = [(50, 60, name, "h"), (50, 260 + down, thai, "s")] + [(50 + 150 * k, 120 + down + 20 * n, t, "h") for n, r in enumerate(rows) for k, t in enumerate(r)]
        for x, y, t, f in T[::-1] if back else T:
            p.insert_text((x, y), t, fontname=f, fontsize=10)
        if stamp:
            p.draw_circle((460, 700), 40, width=2)
        return pymupdf.open("pdf", d.tobytes())

    def book(pages):
        d = pymupdf.open()
        for t in pages:
            p = d.new_page(); p.insert_font("h", latin_font()); p.insert_textbox((50, 50, 540, 800), t, fontname="h", fontsize=11)
        return pymupdf.open("pdf", d.tobytes())
    base, pg = bill(rows), [" ".join(f"w{(i * 7919 + k * 104729) % 9973}" for k in range(200)) for i in range(4)]
    r2 = [("MSKU1234567", "120 CTNS", "12,560.00"), ("TCLU7654312", "98 CTNS", "9,870.50"), rows[2]]
    cases = {
        "same": (base, bill(rows), []),
        "drawn in another order": (base, bill(rows, back=True), []),
        "spacing and position": (base, bill(rows, down=25, name="SIAM EXPORT CO.,LTD."), []),
        "numbers": (base, bill(r2), [("edit", "12,500.00", "12,560.00"), ("edit", "TCLU7654321", "TCLU7654312")]),
        "row removed": (base, bill(rows[:1] + rows[2:]), [("del", "TCLU7654321 98 CTNS 9,870.50", "")]),
        "row added": (base, bill([*rows, ("CAIU9998887", "10 CTNS", "500.00")]), [("add", "", "CAIU9998887 10 CTNS 500.00")]),
        "thai": (base, bill(rows, thai="ส่งสินค้าไปยังคลังบางนาวันที่ 16 มกราคม"), [("edit", "ลาดกระบัง", "บางนา"), ("edit", "15", "16")]),
        "stamp": (base, bill(rows, stamp=True), [("gfx", None, None)]),
        "page removed": (book(pg), book(pg[:1] + pg[2:]), [("pagedel", None, None)]),
        "page moved": (book(pg), book([pg[3], *pg[:3]]), [("pagemove", None, None)]),
    }
    bad = []
    for n, (x, y, want) in cases.items():
        got = [(c.kind, c.old if w[1] is not None else None, c.new if w[1] is not None else None) for c, w in zip(C.compare(x, y).changes, want + [("", "", "")] * 50)]
        if got != want:
            bad.append(f"{n}: {got}")
    # หน้าใหม่เป็นภาพสแกน: ทุกจุดต้องติดธง OCR และคำที่หาไม่เจอต้องไม่บอกว่าถูกลบเฉยๆ
    r = C.compare(base, bill(rows[:2]), ocr_b={0}); c = r.changes[0]
    if not (len(r.changes) == 1 and c.kind == "del" and c.ocr and C.doubt(r, c) and any("[OCR]" in t for t in C.notes(r))):
        bad.append(f"scan: {[(c.kind, c.old, c.ocr) for c in r.changes]}")
    r = C.compare(base, bill(r2), ocr_b={0})
    if any(C.doubt(r, c) for c in r.changes) or not all(c.ocr for c in r.changes):   # ตัวเลขที่ต่างกันจริงต้องซ่อนไม่ได้
        bad.append("scan: a changed number can be hidden")
    rep = C.report(base, bill(r2), "old.pdf", "new.pdf", C.compare(base, bill(r2)))
    t = [p.get_text() for p in rep]
    if not (rep.page_count == 2 and "[แก้]" in t[0] and "12,560.00" in t[0] and "1 แก้" in t[1] and "2 แก้" in t[1]):
        bad.append(f"report: {rep.page_count} pages")
    return not bad, f"{len(cases)} cases + scan + report {bad}"


@check("compare window: result, labels, next/previous, zoom, errors, closing")
def _(b):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from . import compare_ui as U

    def doc(*lines):
        d = pymupdf.open()
        for n in range(3):
            p = d.new_page()
            for k, t in enumerate(lines):
                p.insert_text((72, 100 + 160 * k), f"{t} page{n}", fontsize=12)
        return d
    w = b.win(doc("GROSS 12500", "SEAL 1234", "PORT BKK")); w.load(b.file(doc("GROSS 12560", "SEAL 1234", "PORT BKK EXTRA"), "final.pdf")); b.pump(80)
    before = [st.dirty for st in w._states()]
    c = w.compare_files(); done = b.until(lambda: c.result is not None); b.pump(120)
    rows = [c.list.item(i).text() for i in range(c.list.count())]
    ok = done and len(rows) == 6 and rows[0].startswith("1. [") and "12500  →  12560" in rows[0] and all("[" in r for r in rows) and c.summary.text().count("6")
    fits = all(c.list.item(i).sizeHint().height() >= c.list.fontMetrics().boundingRect(0, 0, c.list.viewport().width() - 18, 9999, Qt.TextWordWrap, rows[i]).height() for i in range(len(rows)))
    for _n in range(4):
        QTest.keyClick(c, Qt.Key_F8); b.pump(20)
    seen = lambda: [any(x is p.sel and p.viewport().rect().contains(r.center().toPoint()) for r, x in p.hot) for p in c.panes]
    b.pump(60); at4 = c.list.currentRow() == 4 and all(seen())
    c.set_zoom(2.2); b.pump(80); zoomed = all(seen()); c.fit(); b.pump(80)
    r, ch = next((r, x) for r, x in c.panes[1].hot if x is not c.panes[1].sel)
    QTest.mouseClick(c.panes[1].viewport(), Qt.LeftButton, Qt.NoModifier, r.center().toPoint()); clicked = c.panes[0].sel is ch
    y = c.panes[0].verticalScrollBar(); y.setValue(y.maximum() // 2); b.pump(20); sync = c.panes[1].verticalScrollBar().value() == y.value() > 0
    bad = b.dir / "broken.pdf"; bad.write_bytes(b"hello"); keep, msgs = U.QMessageBox.warning, []
    U.QMessageBox.warning = staticmethod(lambda *a: msgs.append(a[2]))
    try:
        c.set_file(1, str(bad)); b.pump(50)
    finally:
        U.QMessageBox.warning = keep
    cleared = len(msgs) == 1 and c.list.count() == 0 and c.result is None and not c.busy_now
    c.set_file(1, b.file(doc("GROSS 12500", "SEAL 1234", "PORT BKK"), "same.pdf")); b.until(lambda: c.result is not None); same = c.list.count() == 0 and c.summary.text().startswith("[")
    untouched = [st.dirty for st in w._states()] == before
    c.swap()                                        # ปิดโปรแกรมระหว่างกำลังเทียบ: หน้าต่างเทียบต้องปิดตาม ไม่ค้าง
    w.close(); b.pump(30); gone = not c.isVisible() and c not in b.main._COMPARE
    d = dict(ok=bool(ok), fits=fits, at4=at4, zoomed=zoomed, clicked=clicked, sync=sync, cleared=cleared, same=same, untouched=untouched, gone=gone)
    return all(d.values()), str(d if not all(d.values()) else "all parts")


@check("unsaved work: backed up while editing, offered after a crash, removed after save or close")
def _(b):
    from . import recovery as R
    from . import start_ui as U
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QMessageBox

    def files():
        return sorted(p.suffix for p in R.root().rglob("*.pdf")) if R.root().exists() else []

    def edit(w, t):
        w._snapshot(); w.doc[0].insert_text((72, 300), t); w._changed("t", rebuild=False, pages=[0])

    def settle(st, n):
        # เรียกซ้ำเหมือนตัวจับเวลาจริง (โปรแกรมเว้นระยะหลังสำรองครั้งก่อน) แล้วรอเธรดเขียนจนจบ (.pdf มาก่อน .json)
        ok = b.until(lambda: (w._backup_tick(), len(files()) == n)[1], 10); R.STORE.pool.submit(int).result(10); return ok
    bad, T = [], [time.monotonic()]

    def lap(name):
        T.append(time.monotonic()); laps.append(f"{name} {T[-1] - T[-2]:.1f}")
    laps = []
    f = b.file(pages_doc(2), "work.pdf"); w = b.win(); w.load(f); st = w.cur
    w._backup_tick(); b.pump(100)
    if files():
        bad.append("backup without any change")
    lap("open")
    edit(w, "UNSAVED1")
    if not settle(st, 1) or R.orphans():                  # โปรแกรมยังเปิดอยู่ = ไม่ใช่งานค้าง
        bad.append(f"backup {files()} orphans {len(R.orphans())}")
    lap("first backup")
    mine, R.STORE = R.STORE, R.Store()                    # มองจากโปรแกรมอีกตัว: งานของตัวที่ยังเปิดอยู่ห้ามเสนอให้กู้/ลบ
    n = len(R.orphans()); R.STORE = mine
    if n:
        bad.append("another running program would take over this backup")
    w.save()
    if not b.until(lambda: not files(), 5):
        bad.append("backup stays after saving")
    lap("save")
    edit(w, "UNSAVED2"); settle(st, 1)
    lap("second backup")
    # จำลองโปรแกรมล้ม: คัดลอกโฟลเดอร์สำรองออกมาเป็นของโปรเซสที่ตายแล้ว
    src = R.STORE.dir; dead = src.with_name("dead"); shutil.copytree(src, dead, ignore=shutil.ignore_patterns("lock"))
    keep, QMessageBox.question = QMessageBox.question, staticmethod(lambda *a, **k: QMessageBox.Discard)
    try:
        w.close_tab(0)
    finally:
        QMessageBox.question = keep
    if not b.until(lambda: len(files()) == 1, 5):
        bad.append(f"backup stays after closing the tab {files()}")
    lap("close tab")
    asked = []

    def answer(button):
        d = b.qa.activeModalWidget()
        if isinstance(d, U.RecoveryDialog):
            asked.append(d.list.item(0).text()); getattr(d, button).click()
        elif len(asked) < 9:
            QTimer.singleShot(50, lambda: answer(button))
    QTimer.singleShot(50, lambda: answer("later_btn"))
    if w.offer_recovery() != 0 or len(files()) != 1:
        bad.append("'later' lost the file")
    lap("later")
    QTimer.singleShot(50, lambda: answer("ok_btn"))
    n = w.offer_recovery(); st = w.cur
    if n != 1 or "UNSAVED2" not in w.doc[0].get_text() or not w.dirty or Path(w.path) != Path(f) or dead.exists() or "work.pdf" not in asked[-1]:
        bad.append(f"restore {n} dirty {w.dirty} {w.path}")
    lap("restore")
    if len(files()) != 1:                                  # กู้แล้วแต่ยังไม่บันทึก: ถ้าล้มซ้ำต้องยังกู้ได้
        bad.append("restored file has no backup of its own")
    w.save(); b.until(lambda: not files(), 5)
    if files() or "UNSAVED2" not in pymupdf.open("pdf", Path(f).read_bytes())[0].get_text():
        bad.append("save after restore")
    lap("save restored")
    # ไฟล์เดิมถูกโปรแกรมอื่นแก้หลังจากนั้น: ห้ามทับ
    o = R.Orphan(Path("x.pdf"), {"path": f, "disk": [1, 1], "time": 1})
    if o.target().name != "work_recovered.pdf":
        bad.append(f"would overwrite a newer file: {o.target()}")
    # ไฟล์มีรหัสผ่าน: สำเนาต้องมีรหัสด้วย
    w.security = {"user_pw": "pw", "owner_pw": "pw", "permissions": -1}; edit(w, "UNSAVED3"); settle(st, 1)
    p = next(iter(R.root().rglob("*.pdf")), None)
    if p is None or not pymupdf.open("pdf", p.read_bytes()).needs_pass:
        bad.append("backup of a protected file is not protected")
    lap("protected")
    st.dirty = False; b.until(lambda: not files(), 5)
    return not bad, f"{bad or 'all parts'} {', '.join(laps)}"


@check("recent files: start page, order, no duplicates, missing file, clear")
def _(b):
    from . import recent
    from PySide6.QtWidgets import QMessageBox
    recent.clear(); w = b.win(); P = w.recent_panel; bad = []
    if not P.isVisible() or not P.none.isVisible() or P.clear_btn.isVisible() or P.rows:
        bad.append("start page without recent files")
    fs = [b.file(pages_doc(1), f"recent {k}.pdf") for k in range(3)]
    for f in (*fs, fs[0]):
        w.load(f)
        while w.tabs.count():
            w.close_tab(0)
    b.pump(100); names = [Path(r.path).name for r in P.rows]
    if names != ["recent 0.pdf", "recent 2.pdf", "recent 1.pdf"] or not P.isVisible() or not all(r.name.text() for r in P.rows):
        bad.append(f"order {names} visible {P.isVisible()}")
    P.rows[1].click(); b.pump(100)
    if not w.path or w.path.name != "recent 2.pdf" or P.isVisible():
        bad.append(f"click opened {w.path}")
    w._fill_recent(); t = [a.text() for a in w.recent_menu.actions()]
    if "recent 2.pdf" not in t[0] or len(t) != 5:
        bad.append(f"menu {t}")
    w._fill_files_menu(); acts = w.files_menu.actions(); t = [a.text() for a in acts]            # ปุ่ม 'ไฟล์ทั้งหมด' ตอนมีไฟล์เปิดอยู่
    k = next((i for i, x in enumerate(t) if "recent 0.pdf" in x), None)
    if sum("recent 2.pdf" in x for x in t) != 1 or "✓" not in t[1] or k is None or "Ctrl+O" not in t[-1] or not w.files_btn.isVisible():
        bad.append(f"all-files menu {t}")
    else:
        acts[k].trigger(); b.pump(80)
        if w.tabs.count() != 2 or w.path.name != "recent 0.pdf":
            bad.append(f"all-files menu opened {w.path}")
        w.close_tab(w.tabs.currentIndex())
    w.resize(1000, 700); b.pump(80); w.a_recent.trigger(); b.pump(80)
    if not w.files_menu.isVisible():
        bad.append("Ctrl+Shift+O in a narrow window")
    w.files_menu.close()
    amp = b.file(pages_doc(1), "A & B.pdf"); w.load(amp); b.pump(80); w._fill_files_menu()
    if "A && B" not in w.seg_tabs.tabText(w.tabs.currentIndex()) or not any("A && B" in x.text() for x in w.files_menu.actions()):
        bad.append("& in a file name is swallowed")
    w.close_tab(w.tabs.currentIndex())
    os.remove(fs[1]); keep, seen = QMessageBox.exec, []
    QMessageBox.exec = lambda self: seen.append(self.text())
    try:
        w.open_recent(fs[1])
    finally:
        QMessageBox.exec = keep
    if len(seen) != 1 or w.tabs.count() != 1:
        bad.append("missing file: no message")
    recent.clear(); P.refresh()
    if recent.items() or P.rows or not Path(fs[0]).exists():
        bad.append("clear")
    return not bad, str(bad or "all parts")


@check("start page: logo, 8 recent files without scrolling at 1280x720, combine files without an open file, status bar empties")
def _(b):
    from . import recent
    from PySide6.QtWidgets import QInputDialog, QMessageBox
    bad = []
    for k in range(10):
        recent.add(b.file(pages_doc(1), f"start {k}.pdf"))
    w = b.win(size=(1280, 720)); P = w.recent_panel
    sb = w.home.verticalScrollBar().maximum(), w.home.horizontalScrollBar().maximum()
    if len(P.rows) != 8 or sb != (0, 0) or P.logo.src.isNull() or not P.logo.isVisible() or len(P.buttons) != 3:
        bad.append(f"rows {len(P.rows)} scroll {sb} logo {P.logo.size()}")
    x = P.logo.mapTo(P, P.logo.rect().center()).x(); r = P.rows[0].mapTo(P, P.rows[0].rect().center()).x()
    if x > r or P.rows[-1].mapTo(P, P.rows[-1].rect().bottomLeft()).y() > P.height() or w.home.placeholder.isVisible():
        bad.append(f"layout logo x {x} rows x {r}")
    status = [c.isVisible() for c in w._doc_status]
    if any(status):
        bad.append(f"status bar without a file {status}")
    # ลำดับตามชื่อ (2 ก่อน 10), ไฟล์มีรหัส, ไฟล์เสีย, รูป
    fs = [b.file(pages_doc(n), f"part {k}.pdf") for k, n in ((10, 1), (2, 2), (1, 1))]
    for f in fs:
        d = pymupdf.open("pdf", Path(f).read_bytes()); d[0].insert_text((72, 400), Path(f).stem.replace(" ", "_")); Path(f).write_bytes(d.tobytes())
    d = pymupdf.open("pdf", Path(fs[2]).read_bytes()); lock = b.file(pages_doc(1), "part 3.pdf"); d[0].insert_text((72, 430), "LOCKED")
    Path(lock).write_bytes(d.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="pw", owner_pw="pw"))
    broken = b.file(pages_doc(1), "part 4.pdf"); Path(broken).write_bytes(b"not a pdf")
    before = [Path(f).read_bytes() for f in (*fs, lock)]
    main_open, ask, warn = b.main.QFileDialog.getOpenFileNames, QInputDialog.getText, QMessageBox.warning; seen = []
    b.main.QFileDialog.getOpenFileNames = staticmethod(lambda *a, **k: ([*fs, lock, broken], ""))
    QInputDialog.getText = staticmethod(lambda *a, **k: ("pw", True)); QMessageBox.warning = staticmethod(lambda *a, **k: seen.append(a[2]))
    try:
        P.buttons[1].click(); b.pump(150)
        t = [p.get_text() for p in w.doc] if w.doc is not None else []
        if len(t) != 5 or "part_1" not in t[0] or "part_2" not in t[1] or "LOCKED" not in t[3] or "part_10" not in t[4] or not w.dirty or w.path is not None:
            bad.append(f"combined {[x.split()[-2:] for x in t]}")
        if len(seen) != 1 or "part 4.pdf" not in seen[0]:
            bad.append(f"skipped file not reported {seen}")
        if [Path(f).read_bytes() for f in (*fs, lock)] != before or not all(c.isVisible() for c in w._doc_status[:3]):
            bad.append("sources changed or status bar missing")
        w.a_merge.trigger(); b.pump(80)                       # มีไฟล์เปิดอยู่: ต่อท้ายไฟล์นี้ ไม่เปิดแท็บใหม่
        if w.tabs.count() != 1 or w.doc.page_count != 10:
            bad.append(f"append: {w.tabs.count()} tabs {w.doc.page_count} pages")
        QInputDialog.getText = staticmethod(lambda *a, **k: ("", False)); seen.clear()
        w.a_merge.trigger(); b.pump(80)
        if w.doc.page_count != 14 or "part 3.pdf" not in seen[0]:
            bad.append("cancelled password")
    finally:
        b.main.QFileDialog.getOpenFileNames, QInputDialog.getText, QMessageBox.warning = main_open, ask, warn
    w.cur.dirty = False; w.close_tab(0); b.pump(80)
    if any(c.isVisible() for c in w._doc_status) or not P.isVisible():
        bad.append("status bar keeps the closed file")
    recent.clear()
    return not bad, str(bad or "all parts")


@check("remove hidden information: everything gone from the saved bytes, page looks the same, original untouched")
def _(b):
    from . import clean as C
    d = pymupdf.open(); p = d.new_page(); p.insert_font("h", latin_font())
    p.insert_text((50, 60), "INVOICE 12345", fontname="h", fontsize=14); p.insert_text((50, 90), "hiddenocr", render_mode=3)
    p.insert_text((50, 120), "COVERED 999", fontname="h"); p.draw_rect((45, 108, 200, 125), color=(0, 0, 0), fill=(0, 0, 0))
    p.draw_rect((45, 140, 200, 160), fill=(.9, .9, .9)); p.insert_text((50, 155), "on grey", fontname="h")
    pm = pymupdf.Pixmap(pymupdf.csRGB, (0, 0, 60, 40)); pm.set_rect(pm.irect, (200, 90, 10)); j = pm.tobytes("jpg")
    note = b"Exif\0\0CAMERANAME gps"; p.insert_image((300, 60, 400, 126), stream=j[:2] + b"\xff\xe1" + (len(note) + 2).to_bytes(2, "big") + note + j[2:])
    a = p.add_freetext_annot((50, 200, 250, 230), "box stays", fontsize=12); a.set_info(title="AUTHORNAME"); a.update()
    a = p.add_highlight_annot((50, 48, 150, 64)); a.set_info(title="AUTHORNAME", content="REMARK"); a.update()
    p.add_text_annot((500, 500), "REMARK two"); p.add_file_annot((520, 600), b"x", "COSTFILE.xlsx"); d.embfile_add("COSTFILE2.xlsx", b"y")
    for uri in ("https://example.com/ok", "file://SERVERNAME/share/x.pdf"):
        p.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(50, 400, 100, 420), "uri": uri})
    d.set_metadata({"author": "AUTHORNAME", "title": "TITLENAME"}); d.set_xml_metadata("<x>AUTHORNAME</x>")
    d.xref_set_key(d.pdf_catalog(), "OpenAction", "<</S/JavaScript/JS(SCRIPTCODE)>>"); d.xref_set_key(p.xref, "PieceInfo", "<</P<</Private(PRIVATEDATA)>>>>")
    d = pymupdf.open("pdf", d.tobytes()); before = d.tobytes(no_new_id=True); f = C.scan(d); keys = {k for k, v in C.ITEMS.items() if v[1]}; bad = []
    if set(f.count) != keys | {"ocr"} or not f.covered or "COVERED" not in f.covered[0][1] or "grey" in f.covered[0][1]:
        bad.append(f"found {f.count} covered {f.covered}")
    o = C.clean(d, keys); raw = o.tobytes(expand=255)
    left = [w for w in (b"AUTHORNAME", b"TITLENAME", b"REMARK", b"COSTFILE", b"SERVERNAME", b"SCRIPTCODE", b"PRIVATEDATA", b"CAMERANAME") if w in raw]
    if left or set(C.scan(o).count) & keys or b"example.com" not in raw:
        bad.append(f"left {left} {C.scan(o).count}")
    clip = pymupdf.Rect(0, 0, 480, 480); x, y = (q[0].get_pixmap(clip=clip) for q in (d, o))      # โน้ตกับหมุดไฟล์แนบอยู่นอกกรอบนี้
    n = sum(abs(s - t) > 40 for s, t in zip(x.samples, y.samples))
    if n > 60 or "box stays" not in o[0].get_text() or "hiddenocr" not in o[0].get_text():
        bad.append(f"page changed: {n} px, {o[0].get_text()!r}")
    o2 = C.clean(d, {"ocr"})
    if "hiddenocr" in o2[0].get_text() or "INVOICE" not in o2[0].get_text():
        bad.append("OCR layer")
    if d.tobytes(no_new_id=True).split(b"/ID")[0] != before.split(b"/ID")[0]:
        bad.append("original changed")
    big = pymupdf.open(); q = big.new_page(); sh = q.new_shape()       # ตารางจริงมีเป็นพันกรอบ: เคยใช้เวลาเกิน 100 วินาที
    for k in range(1500):
        sh.draw_rect((20 + k % 50 * 11, 20 + k // 50 * 25, 30 + k % 50 * 11, 42 + k // 50 * 25)); sh.finish(fill=(.9, .9, .9), color=None)
    sh.commit()
    for k in range(60):
        q.insert_text((20, 30 + 12 * k), "0123456789 " * 5, fontsize=9)
    t = time.monotonic(); C.scan(big); t = time.monotonic() - t
    if t > 4:
        bad.append(f"slow: {t:.1f}s")
    return not bad, str(bad or "all parts")


# ---------------------------------------------------------------- ค้นหาทุกไฟล์ / แทนที่
def ship_doc(n=1, name="OCEAN STAR LTD", qty="1,250.00") -> pymupdf.Document:
    d = pymupdf.open()
    for i in range(n):
        p = d.new_page()
        for y, t in ((80, f"INVOICE No. INV-{700 + i}"), (110, f"Shipper: {name}, Bangkok"), (130, "Consignee: SAMPLE IMPORT CO"), (170, "Gross 1250 KG"), (190, f"Amount {qty} USD"),
                     (210, "Ref 9912504"), (640, f"Signed for {name}")):
            p.insert_text((60, y), t, fontname="arial", fontfile=latin_font(), fontsize=11)
    return d


def plain(page) -> str:
    """ข้อความของหน้า แบบเดียวกันทุกเครื่อง (Arial บน Windows: ช่องว่าง = NBSP, ขีด = U+00AD)."""
    return page.get_text().replace("\xa0", " ").replace("\xad", "-")


def rows(w) -> list[str]:
    return [w.finder.list.item(i).text() for i in range(w.finder.list.count())]


def look(b, w, q):
    """พิมพ์คำแล้วกด Enter ในช่องค้นหา รอจนค้นครบทุกไฟล์."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    w.search.setText(q); QTest.keyClick(w.search, Qt.Key_Return)
    b.until(lambda: w.finder.gen is None and not w.finder.late.isActive()); b.pump(40)


def swap(b, w, q, new, ticks=None):
    """Ctrl+Shift+F > ใส่คำใหม่ > กดแทนที่ (ticks = เปลี่ยนติ๊กของแถวที่มีข้อความนี้)."""
    from PySide6.QtCore import Qt
    w.search.setText(q); w.a_replace.trigger(); w.finder.new.setText(new)
    ok = b.until(lambda: w.finder.gen is None and (w.finder.do_btn.isEnabled() or not w.finder.file(w.cur).hits or w.finder.file(w.cur).located)); b.pump(40)
    for i in range(w.finder.list.count()):
        it = w.finder.list.item(i)
        for text, on in (ticks or {}).items():
            if text in it.text():
                it.setCheckState(Qt.Checked if on else Qt.Unchecked)
    shown = rows(w), w.finder.do_btn.text(), w.finder.do_btn.isEnabled()
    w.finder.do_btn.click(); b.until(lambda: not w.finder.busy and w.finder.gen is None, 40); b.pump(60)
    return shown if ok else ("timeout",)


@check("search: every open file and window, numbers written differently, a scan is never 'not found', click goes there")
def _(b):
    w = b.win(); w.load(b.file(ship_doc(2), "S A.pdf")); w.load(b.file(ship_doc(1, "OTHER", "1250.000"), "S B.pdf")); w.load(b.file(scan_doc(), "S SCAN.pdf")); w.load(b.file(pages_doc(1), "S NONE.pdf"))
    o = b.win(ship_doc(1, "SECOND WINDOW", "77")); w.tabs.setCurrentIndex(0); b.pump(100); bad = []
    look(b, w, "1250"); r = rows(w)
    for want in ("[พบ 4 แห่ง + บางส่วน 2] S A.pdf", "[พบ 2 แห่ง + บางส่วน 1] S B.pdf", "[ค้นไม่ได้ ต้องทำ OCR ก่อน] S SCAN.pdf", "[ไม่พบ] S NONE.pdf", "[พบ 1 แห่ง + บางส่วน 1] " + o.path.name, "[เขียนต่างกัน]", "«1,250.00»", "«1250.000»", "[เป็นส่วนของคำอื่น]"):
        if not any(want in x for x in r):
            bad.append(want)
    if w.search_info.text() != "พบ 6 แห่ง" or not w.finder.info.text().startswith("[เสร็จ] พบใน 3 จาก 5"):
        bad.append(w.search_info.text() + w.finder.info.text())
    i = next(i for i, x in enumerate(r) if "«1250.000»" in x); w.finder.list.itemClicked.emit(w.finder.list.item(i)); b.pump(150)
    if w.path.name != "S B.pdf" or not w.viewer.hit_now:
        bad.append("click did not open the other tab")
    i = next(i for i, x in enumerate(rows(w)) if o.path.name in x); w.finder.list.itemClicked.emit(w.finder.list.item(i + 1)); b.pump(100)
    if not o.viewer.hit_now:
        bad.append("click did not reach the other window")
    return not bad, str(bad or r)


@check("search: Enter = next place (also on the same page), page only moves when needed, panel never shifts the page, stays closed when closed")
def _(b):
    w = b.win(ship_doc(3), size=(1280, 720)); v = w.viewer; bad = []
    b.steady(lambda: v.pages[0].width()); x0, wid = v.pages[0].x(), v.width()
    look(b, w, "OCEAN STAR LTD"); tags = [v.hit_tag]; y0 = v.verticalScrollBar().value()
    if not w.dock_find.isVisible() or (v.pages[0].x(), v.width()) != (x0, wid) or y0:
        bad.append(f"moved {x0, wid} -> {v.pages[0].x(), v.width()} y {y0}")
    for _k in range(6):
        look(b, w, "OCEAN STAR LTD"); tags.append(v.hit_tag)
        q = v.pages[v.hit_now[0]].disp_rect(v.hit_now[1]).translated(0, v.pages[v.hit_now[0]].y() - v.verticalScrollBar().value())
        if not (0 <= q.top() and q.bottom() <= v.viewport().height()):
            bad.append(f"{v.hit_tag} not on screen {q}")
    if tags != [f"{k}/6" for k in (1, 2, 3, 4, 5, 6, 1)]:
        bad.append(str(tags))
    w.do_search(-1)
    if v.hit_tag != "6/6":
        bad.append("previous " + v.hit_tag)
    w.dock_find.close(); b.pump(60); look(b, w, "Gross")
    if w.dock_find.isVisible():
        bad.append("closed panel came back by itself")
    w.search.setText(""); w.do_search()
    return not bad and not v.hits, str(bad or tags)


@check("search: Thai stored in any order is found, results follow edits, undo and closed tabs")
def _(b):
    d = pymupdf.open(); p = d.new_page()
    p.insert_text((60, 100), "น\u0e4d\u0e49าหนักรวม ที\u0e48อยู่", fontname="sb", fontfile=sarabun(), fontsize=14)
    w = b.win(d); w.load(b.file(ship_doc(), "S C.pdf")); w.tabs.setCurrentIndex(0); b.pump(60); bad = []
    look(b, w, "น้ำหนัก"); a = rows(w)[0]
    look(b, w, "OCEAN"); w.tabs.setCurrentIndex(1); b.pump(60)
    swap(b, w, "OCEAN", "RIVER"); w.undo(); b.until(lambda: any("[พบ 2 แห่ง] S C.pdf" in x for x in rows(w))); r1 = rows(w)
    if not a.startswith("[พบ 1 แห่ง]") or not any("[พบ 2 แห่ง] S C.pdf" in x for x in r1):
        bad.append(f"{a} | {r1}")
    w.cur.dirty = False; w.close_tab(1); b.until(lambda: not any("S C.pdf" in x for x in rows(w)))
    if any("S C.pdf" in x for x in rows(w)):
        bad.append("closed file is still listed")
    from . import find as F
    if any(F.match(t, "INV-700") != [(0, 7, "")] for t in ("INV-700", "INV\xad700", "INV\u2013700")):
        bad.append("hyphen stored as another code is not found")
    from . import compare as C
    if "".join(c for c, _r in C._chars([(c, pymupdf.Rect()) for c in "INV\xad7\xa0A"])) != "INV-7 A":
        bad.append("compare: hyphen stored as another code counts as a difference")
    w._sel_action("copy", 0, {"rects": [], "text": "INV\xad7\xa0A", "area": None}); got = b.qa.clipboard().text()
    if got != "INV-7 A":
        bad.append(f"copied text {got!r}")
    w.load(b.file(ship_doc(), "S D.pdf")); look(b, w, "INV-700"); r2 = rows(w)[0]; swap(b, w, "INV-700", "INV-2026-01")
    if not r2.startswith("[พบ 1 แห่ง]") or "INV-2026-01" not in plain(w.doc[0]):
        bad.append(f"number with hyphens: {r2} {w.finder.info.text()} {rows(w)}")
    return not bad, str(bad or a)


@check("replace: page text, table cell, text box, form field in one undo step; everything else stays")
def _(b):
    from . import textbox as TB
    d = ship_doc(2); p = d[0]; f = latin_font()
    for x0, x1, t in ((60, 200, "OCEAN STAR LTD"), (200, 330, "1,250.00")):
        p.draw_rect((x0, 300, x1, 320)); p.insert_text((x0 + 4, 314), t, fontname="arial", fontfile=f, fontsize=10)
    TB.add_textbox(p, pymupdf.Rect(60, 400, 300, 430), "Box OCEAN STAR LTD", TB.load_default())
    g = pymupdf.Widget(); g.field_name, g.field_type, g.rect, g.field_value, g.text_fontsize = "f", pymupdf.PDF_WIDGET_TYPE_TEXT, pymupdf.Rect(60, 460, 300, 482), "OCEAN STAR LTD", 11; p.add_widget(g)
    w = b.win(d); was = {t: w.doc[0].search_for(t)[0] for t in ("INVOICE", "Consignee", "Bangkok", "9912504", "USD")}; h0 = len(w.cur.history)
    s = swap(b, w, "OCEAN STAR LTD", "BLUE MOON CO"); t = [plain(p) for p in w.doc]; bad = []
    if s[1:] != ("แทนที่ 7 แห่ง", True) or not w.finder.info.text().startswith("[แทนที่แล้ว 7 แห่ง]"):
        bad.append(f"{s} {w.finder.info.text()}")
    if any("OCEAN" in x for x in t) or [x.count("BLUE MOON CO") for x in t] != [5, 2] or field(w.doc, "f")[0] != "BLUE MOON CO":
        bad.append(str(t))
    for k, r in was.items():
        q = w.doc[0].search_for(k)
        if not q or max(abs(q[0].y0 - r.y0), abs(q[0].height - r.height)) > 0.6 or k != "Bangkok" and abs(q[0].x0 - r.x0) > 0.6:
            bad.append(f"{k} moved {r} -> {q}")
    if len(w.cur.history) != h0 + 1:
        bad.append(f"{len(w.cur.history) - h0} undo steps")
    w.undo(); b.pump(60)
    if [plain(p).count("OCEAN STAR LTD") for p in w.doc] != [5, 2] or field(w.doc, "f")[0] != "OCEAN STAR LTD":
        bad.append("undo did not bring everything back")
    return not bad, str(bad or "ok")


@check("replace: parts of numbers and other spellings are not ticked, too long / slanted / rotated are skipped with a reason, never doubled")
def _(b):
    d = ship_doc(1); p = d[0]
    p.draw_rect((60, 300, 110, 316)); p.insert_text((62, 312), "OCEAN", fontname="arial", fontfile=latin_font(), fontsize=10); p.insert_text((400, 300), "OCEAN side", rotate=90)
    w = b.win(d); s = swap(b, w, "1250", "3400"); t = plain(w.doc[0]); bad = []
    if s[1] != "แทนที่ 1 แห่ง" or "Gross 3400 KG" not in t or "1,250.00" not in t or "9912504" not in t:
        bad.append(f"{s} {t!r}")
    s = swap(b, w, "OCEAN", "OCEAN AND RIVER WITH A VERY LONG NAME"); t = plain(w.doc[0]); r = rows(w)
    if not any("[แทนที่ไม่ได้: ข้อความเอียง" in x for x in s[0]) or not any("[แทนที่ไม่ได้: คำใหม่ยาวเกินที่ว่าง]" in x for x in r) or "[ข้าม 1 แห่ง]" not in w.finder.info.text():
        bad.append(f"{r} {w.finder.info.text()}")
    if w.finder.do_btn.isEnabled() or not any("[เป็นคำใหม่อยู่แล้ว]" in x for x in r) or "LONG NAME AND" in t.replace("\n", " "):
        bad.append(f"doubled or ticked again {r}")
    s = swap(b, w, "Consignee", "Buyer", {"Consignee": False}); n = len(w.cur.history)
    if s[2] or "Consignee" not in plain(w.doc[0]):
        bad.append(f"unticked place was replaced {s}")
    w.doc[0].set_rotation(90); w.cur.dirty = True; w._update_ui(); s = swap(b, w, "Bangkok", "Phuket")
    if s[2] or not any("หน้านี้ถูกหมุน" in x for x in s[0]) or len(w.cur.history) != n:
        bad.append(f"rotated {s}")
    return not bad, str(bad or "ok")


@check("replace: a scan read by OCR shows the new word in the picture's place, once, and can be searched")
def _(b):
    d = pymupdf.open(); p = d.new_page()
    for y, t in ((100, "OCEAN STAR 2569"), (160, "Second line")):
        p.insert_text((72, y), t, fontname="arial", fontfile=latin_font(), fontsize=26)
    px = d[0].get_pixmap(dpi=200); s = pymupdf.open(); s.new_page().insert_image(s[0].rect, pixmap=px); w = b.win(s)
    if not (w.tessdata and w.tess_exe):
        return False, "no tesseract"
    look(b, w, "OCEAN"); before = rows(w)[0]
    w.set_mode("edittext"); b.until(lambda: "OCEAN" in plain(w.doc[0]), 40); b.until(lambda: any(x.startswith("[พบ 1 แห่ง]") for x in rows(w))); mid = rows(w)[0]
    line = w.doc[0].search_for("Second")[0]; pic = lambda c: w.doc[0].get_pixmap(clip=c, dpi=72).samples
    keep = pic(line); old = pic(w.doc[0].search_for("OCEAN")[0]); at = w.doc[0].search_for("OCEAN")[0]
    sh = swap(b, w, "OCEAN", "RIVER"); t = plain(w.doc[0])
    seen = [sp["text"] for x in w.doc[0].get_text("dict")["blocks"] for ln in x.get("lines", []) for sp in ln["spans"] if "RIVER" in sp["text"] and sp.get("alpha", 255)]
    ok = before.startswith("[ค้นไม่ได้") and mid.startswith("[พบ 1 แห่ง]") and t.count("RIVER") == 1 and "OCEAN" not in t and pic(line) == keep and pic(at) != old and seen
    return ok, f"{before} | {mid} | {sh} {w.finder.info.text()} | {t!r} keep={pic(line) == keep}"


@check("replace: works after typing and saving, cancel and errors leave the file as it was")
def _(b):
    from . import find as F
    from .pagetree import insert_pages
    d = ship_doc(3); insert_pages(d, form_doc()); w = b.win(d, mode="edittext"); bad = []
    b.click(w, w.doc[0].search_for("Consignee")[0]); ed = w.viewer.inline
    if w.viewer.inline_active():
        ed.edit.insertPlainText("X9 ")
    else:
        bad.append("no inline editor")
    s = swap(b, w, "Alpha", "Omega"); t = plain(w.doc[0])
    if "X9" not in t or field(w.doc, "f0")[0] != "Omega":
        bad.append(f"typing lost or field not replaced {s} {t!r}")
    w.save(); b.pump(150); s = swap(b, w, "Beta", "Zeta"); swap(b, w, "OCEAN", "RIVER")
    if field(w.doc, "f1")[0] != "Zeta" or any("OCEAN" in plain(p) for p in w.doc):
        bad.append(f"after saving {s} {w.finder.info.text()}")
    was, n = texts(w.doc), len(w.cur.history)
    w.search.setText("RIVER"); w.a_replace.trigger(); w.finder.new.setText("LAKE"); b.until(lambda: w.finder.do_btn.isEnabled()); w.finder.do_btn.click(); w.busy.cancel_btn.click()
    b.until(lambda: not w.finder.busy)
    if texts(w.doc) != was or len(w.cur.history) != n or not w.finder.info.text().startswith("[ยกเลิกแล้ว]"):
        bad.append("cancel " + w.finder.info.text())
    old = F.replace_steps

    def broken(doc, hits, q, new, begin, *a):
        yield 0.5
        begin(); doc[0].insert_text((60, 700), "HALF DONE"); yield 0.7
        raise RuntimeError("test")
    F.replace_steps = broken
    try:
        b.until(lambda: w.finder.gen is None and w.finder.do_btn.isEnabled()); w.finder.do_btn.click(); b.until(lambda: not w.finder.busy)
    finally:
        F.replace_steps = old
    if texts(w.doc) != was or len(w.cur.history) != n or not w.finder.info.text().startswith("[แทนที่ไม่สำเร็จ]") or w.busy_active():
        bad.append("error " + w.finder.info.text())
    return not bad, str(bad or "ok")


def run_all() -> list[tuple[str, bool, str]]:
    main = sys.modules["__main__"]
    if not hasattr(main, "MainWindow"):
        return [("window checks", True, "skipped (not run from app.py)")]
    import traceback
    from PySide6.QtWidgets import QApplication
    from . import chrome
    qa = QApplication.instance() or QApplication([])
    qa.setStyle("Fusion"); chrome.apply_palette(qa)
    out, keep, keep_local = [], os.environ.get("APPDATA"), os.environ.pop("LOCALAPPDATA", None)      # งานค้างของผู้ใช้จริงต้องไม่ถูกแตะ
    main.MainWindow.startup_checked = True
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        os.environ["APPDATA"] = str(Path(td) / "settings")        # ไม่แตะค่าที่ผู้ใช้ตั้งไว้ในเครื่อง
        try:
            for name, fn in CHECKS:
                b = Box(main, qa, Path(td)); t = time.monotonic()
                try:
                    ok, diag = fn(b)
                except Exception:
                    ok, diag = False, traceback.format_exc()
                try:
                    b.close()
                except Exception:
                    ok, diag = False, f"{diag} | close: {traceback.format_exc()}"
                out.append((name, bool(ok), f"{diag} ({time.monotonic() - t:.1f}s)"))
            app_mime = main.QMimeData(); app_mime.setData(main.PAGES_MIME, b"{}\n"); app_mime.setText("kept")
            cb = qa.clipboard(); cb.setMimeData(app_mime); main.release_clipboard()      # ปล่อยไว้ = โปรแกรมล้มตอนปิด
            left = cb.mimeData(); ok = not left.hasFormat(main.PAGES_MIME) and left.text() == "kept"
            out.append(("closing after copying pages: clipboard is released, plain text stays", ok, f"text {left.text()!r}"))
        finally:
            if keep_local is not None:
                os.environ["LOCALAPPDATA"] = keep_local
            if keep is None:
                os.environ.pop("APPDATA", None)
            else:
                os.environ["APPDATA"] = keep
    return out
