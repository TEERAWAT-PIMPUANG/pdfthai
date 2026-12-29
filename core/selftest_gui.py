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
        while time.monotonic() < end:
            if f():                    # ถามครั้งเดียว: ถามซ้ำแล้วเรื่องถัดไปอาจเริ่มพอดี (OCR หน้าต่อไป)
                return True
            self.pump(20)
        return bool(f())

    def when(self, up, act, sec=30.0):
        """ทำ act() เมื่อ up() เป็นจริง (หน้าต่างถาม/เมนูโผล่แล้ว). เรียกก่อนคำสั่งที่เปิดหน้าต่างค้างไว้.
        ห้ามตั้งเวลาตายตัว: เครื่องที่ช้าหน้าต่างโผล่ทีหลัง ไม่มีใครกด แล้วเทสต์ค้างตลอดไป."""
        from PySide6.QtCore import QTimer
        end = time.monotonic() + sec

        def look():
            if up():
                QTimer.singleShot(60, act)          # ให้วาดเสร็จก่อนกด
            elif time.monotonic() < end:
                QTimer.singleShot(30, look)
        QTimer.singleShot(30, look)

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
        if small := os.environ.get("PDFTHAI_TEST_SCREEN"):          # "1024x800" = ความกว้างจอของเครื่อง Windows ที่ใช้ตรวจก่อนปล่อย
            size = tuple(map(min, size, map(int, small.split("x"))))
        w.resize(*size); w.show()
        if doc is not None:
            w.load(self.file(doc))
        if mode:
            w.set_mode(mode)
        self.pump(250)
        return w

    def close(self):
        from PySide6.QtCore import QCoreApplication, QEvent
        for w in self.main._live_windows():
            for st in w._states():
                st.viewer.finish_inline(); st.dirty = False      # พิมพ์ค้างอยู่ = ตอนปิดจะถามให้บันทึก
            w.close()
        for w in list(self.main._WINDOWS):       # หน้าต่างสุดท้ายปกติจบไปพร้อมโปรแกรม: ทิ้งเอง ไม่งั้นเทสต์ท้ายๆ ช้าลงเรื่อยๆ
            w._release(); w.deleteLater()
        self.main._WINDOWS.clear(); self.wins.clear(); self.pump(20)
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)       # เทสต์ไม่มี exec() Qt จึงไม่ลบให้เอง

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


def _drop(b, target, mime, pos, move=False, wait=300):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
    acts = Qt.CopyAction | Qt.MoveAction
    b.hold = mime
    for ev in (QDragEnterEvent(pos, acts, mime, Qt.LeftButton, Qt.NoModifier), QDragMoveEvent(pos, acts, mime, Qt.LeftButton, Qt.NoModifier),
               QDropEvent(QPointF(pos), acts, mime, Qt.LeftButton, Qt.NoModifier)):
        b.qa.sendEvent(target, ev)
    b.pump(wait)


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
        w.resizeDocks([w.dock_thumbs], [width], Qt.Horizontal); b.until(lambda: sizes and th.iconSize().width() > sizes[0] + 80, 3 if sizes else 0.35); sizes.append(th.iconSize().width())      # เครื่องช้า: รอจนเปลี่ยน ไม่ใช่รอเวลาตายตัว
    for h in range(620, 900, 40):          # ความสูงที่แถบเลื่อนโผล่/หายพอดี
        w.resize(1300, h); b.pump(60)
        a = th.iconSize().width(); b.pump(200)
        wide.append((a, th.iconSize().width(), th.horizontalScrollBar().maximum()))
    ok = sizes[1] > sizes[0] + 80 and len({x for a, c, _h in wide for x in (a, c)}) == 1 and not any(h for *_x, h in wide)
    return ok, f"icon widths {sizes}, while changing height {sorted(set(wide))}"


@check("delete / undo: view stays, panel keeps its width, result is told in words")
def _(b):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    w = b.win(pages_doc(8)); th = w.thumbs; w0 = w.dock_thumbs.width()
    w.viewer.goto(5); b.pump(100); th.clearSelection(); th.setFocus()
    b.when(b.qa.activeModalWidget, lambda: QTest.keyClick(b.qa.activeModalWidget(), Qt.Key_Delete))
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
        if any(img.pixelColor(img.width() // 4, y).lightness() < 128 for y in range(int(last * img.devicePixelRatio()) + 1, img.height() - 2, 2)):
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
    w = b.win(pymupdf.open("pdf", pages_doc(1).tobytes())); w.set_mode("comment"); v = w.viewer; v.set_zoom(3.0); bad, seen = [], []      # ซูมมาก: ต่างกัน 1 pt = 3 จุด
    b.until(lambda: v.pages[0].rendered_zoom == v.zoom, 5); b.pump(60)
    for k, path in enumerate((sarabun(), latin_font())):
        st = T.with_changes(T.load_default(), font_path=path, font_name=Path(path).stem, size=16, border=None, bw=0, fill=None)
        y = 200 + 120 * k
        w._tb_new(0, pymupdf.Rect(100, y, 330, y + 20)); ed = w.viewer.inline; ed.apply_style(st)
        ed.insertPlainText("Hello Box\nline two"); b.pump(80); pw = w.viewer.pages[0]
        g = pw.disp_rect(pymupdf.Rect(98, y - 6, 335, y + 60)).toRect()
        c = ed.textCursor(); c.movePosition(c.MoveOperation.Start); ed.setTextCursor(c); ed.clearFocus(); ed.setCursorWidth(0); b.pump(40)
        a = _text_ink(pw.grab(g).toImage()); w.viewer.finish_inline(); w.viewer.select_ann(None); b.pump(300)
        z = _text_ink(pw.grab(g).toImage()); seen.append((Path(path).stem, a, z))
        if not a or not z or any(abs(x - y_) > 2 * pw.devicePixelRatioF() for x, y_ in zip(a, z)):
            bad.append(Path(path).stem)
    for kind, x0, zoom in (("comment", 100.4, 1.0), ("comment", 100.7, 1.37), ("framed", 60.25, 1.37), ("framed", 61.0, 2.0), ("add text", 100.4, 1.0), ("add text", 120.6, 1.37)):      # ตำแหน่งจริงของตัวแรก: ละเอียดกว่าดูจากภาพ
        w = b.win(pymupdf.open("pdf", pages_doc(1).tobytes())); v = w.viewer; v.set_zoom(zoom); b.pump(60); r = pymupdf.Rect(x0, 300.3, x0 + 200, 330)
        if kind == "add text":
            w._at_new(0, pymupdf.Rect(x0, 300.3, x0, 300.3))
        else:
            w.set_mode("comment"); w._tb_new(0, r); v.inline.apply_style(T.with_changes(T.load_default(), border=(0.8, 0.1, 0.1) if kind == "framed" else None, bw=1.5 if kind == "framed" else 0, fill=None))
        ed, pw = v.inline, v.pages[0]; ed.insertPlainText("HHH"); b.pump(60); bl = ed.document().firstBlock()
        typed = ed.viewport().mapTo(pw, ed.viewport().rect().topLeft()).x() + ed.document().documentLayout().blockBoundingRect(bl).x() + bl.layout().lineAt(0).x() - pw.disp_rect(pymupdf.Rect(0, 0, 9, 9)).x()
        v.finish_inline(); b.pump(60); p = w.doc[0]
        words = [x for x in (next(p.annots()).get_text("words") if kind != "add text" else p.get_text("words")) if x[4] == "HHH"]
        seen.append((kind, x0, zoom, round(typed, 2), round(words[0][0] * zoom, 2) if words else None))
        bad += [kind] * (not words or abs(words[0][0] * zoom - typed) > 0.5); w.cur.dirty = False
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
    for _n in range(6):                        # วัตถุที่ไม่มีใครใช้: ไฟล์ที่บันทึกจัดเลขใหม่ แต่เอกสารที่เปิดอยู่ต้องเลขเดิม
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
    return a and z and before == after and left == ["Box one", "Box two"], f"object number {before} -> {after}, selected {a}/{z}, left {left}"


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
    from .ocr import remove_ocr_text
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
    room = w._insp_scroll.height()                          # แผงต้องพอใช้งาน และหน้าต่างต้องไม่ถูกดันให้สูงเกินจอ
    return all(h >= m - 1 for _n, h, m in hs) and w.height() == 640 and room >= 150, f"window {w.height()} px high, room for the settings {room} px, {hs}"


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


@check("Save as is on the top bar: arrow joined to the Save button, its menu saves a new file and leaves the original alone, Save itself still takes one click")
def _(b):
    from pathlib import Path
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QFileDialog
    from . import i18n
    old, out, bad, dlg = i18n.LANG, [], [], QFileDialog.getSaveFileName
    text = lambda f: pymupdf.open("pdf", Path(f).read_bytes())[0].get_text()
    try:
        for lang, name in (("th", "บันทึกเป็น"), ("en", "Save as")):
            i18n.LANG = lang; w = b.win(size=(1280, 720)); more, save = w.save_more, w.save_btn
            if more.isEnabled() or save.isEnabled():
                bad.append(f"{lang}: enabled without a file")
            f = Path(b.file(pages_doc(1), f"{lang} original.pdf")); was = f.read_bytes(); w.load(str(f)); b.pump(250)
            box = lambda x: pymupdf.Rect(*(p := x.mapTo(w, QPoint(0, 0))).toTuple(), p.x() + x.width(), p.y() + x.height())
            s, m = box(save), box(more); out.append(f"{lang}: Save {s.width:.0f}x{s.height:.0f}, arrow {m.width:.0f}x{m.height:.0f}")
            if not (more.isVisible() and more.isEnabled()) or (s.y0, s.y1) != (m.y0, m.y1) or not 0 <= m.x0 - s.x1 <= 2 or m.width < 24 or m.x1 > w.width():
                bad.append(f"{lang}: arrow is not joined to the button: {s} {m}")
            new, seen = f.with_name(f"{lang} new.pdf"), []
            QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(new), ""))

            def pick():                       # เมนูเปิดค้างอยู่ในคำสั่งคลิก: กดรายการจากในเมนู
                n = w.save_menu; seen.append((n.isVisible(), [i18n.tr(x.text()) for x in n.actions()]))
                QTest.mouseClick(n, Qt.LeftButton, Qt.NoModifier, n.actionGeometry(w.a_saveas).center()) if n.isVisible() else None
                n.close()
            w.set_mode("edittext"); b.pump(60); w._start_inline(0, w.viewer.paras_on(0)[0]); w.viewer.inline.edit.insertPlainText("NEWWORDS "); b.pump(60)      # ยังไม่กดตกลง
            b.when(w.save_menu.isVisible, pick); QTest.mouseClick(more, Qt.LeftButton); b.pump(400)
            if not seen or not seen[0][0] or len(seen[0][1]) != 4 or name not in seen[0][1][1]:
                bad.append(f"{lang}: menu {seen}")
            if not new.exists() or "NEWWORDS" not in text(new) or f.read_bytes() != was or Path(w.path) != new or w.dirty:
                bad.append(f"{lang}: save as: new file {new.exists()}, original same {f.read_bytes() == was}, tab {w.path}, unsaved {w.dirty}")
                continue
            w._snapshot(); w.doc[0].insert_text((72, 350), "SECOND"); w._changed("t", rebuild=False, pages=[0])
            QTest.mouseClick(save, Qt.LeftButton); b.pump(300)
            if "SECOND" not in text(new) or w.dirty or f.read_bytes() != was:
                bad.append(f"{lang}: one click on Save: saved {'SECOND' in text(new)}, original same {f.read_bytes() == was}")
            b.close()
    finally:
        i18n.LANG, QFileDialog.getSaveFileName = old, dlg
    return not bad, "; ".join(bad or out)


@check("F1 page lists every command that has a shortcut, fits 1280x720 without scrolling, opens and closes with the same key")
def _(b):
    import re
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QAction, QFontMetrics
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLabel
    from . import i18n
    from .keysheet import keys_of
    old, out, bad = i18n.LANG, [], []
    try:
        for lang in ("th", "en"):
            i18n.LANG = lang; w = b.win(pages_doc(1), size=(1280, 720)); QTest.keyClick(w, Qt.Key_F1); b.pump(150); s = w.key_sheet
            shown = {k for _n, ks in s.rows for k in ks} | {ks[0].rpartition("+")[0] + "+" + k for _n, ks in s.rows for k in ks[1:] if "+" not in k}      # "Ctrl = / -" ปุ่มนำหน้าเขียนครั้งเดียว
            miss = [a.text() for a in w.findChildren(QAction) if a.shortcuts() and "+".join(keys_of(a)) not in shown]
            thai = [n for n, ks in s.rows if lang == "en" and re.search("[\u0e00-\u0e7f]", n + "".join(ks))] + [x.text() for x in s.findChildren(QLabel) if lang == "en" and re.search("[\u0e00-\u0e7f]", x.text())]
            if miss or thai or len(s.rows) < 50 or not s.isVisible():
                bad.append((lang, "missing", miss, "not translated", thai, len(s.rows), s.isVisible()))
            shut = []
            for key in (Qt.Key_F1, Qt.Key_Escape):
                s.isVisible() or w.show_keys(); QTest.keyClick(s, key); shut.append(not s.isVisible())
            for width, height in ((1280, 720), (1092, 614), (800, 500)):
                s.area = QRect(0, 0, width, height); s.popup(w.all_btn); b.pump(80); bars = s.scroll.verticalScrollBar().maximum(), s.scroll.horizontalScrollBar().maximum()
                cut = [x.text() for x in s.findChildren(QLabel) if QFontMetrics(x.font()).horizontalAdvance(x.text()) > x.width() + 1]
                if s.width() > width or s.height() > height or cut or width > 1000 and any(bars):
                    bad.append((lang, width, s.width(), s.height(), bars, cut))
                out.append(f"{lang} {width}: {s.width()}x{s.height()}"); s.close()
            chip = next((c for c, a in w.all_tools.chips if a is w.a_keys), None); w.all_tools.popup(w.all_btn); chip and chip.click(); b.pump(100)
            if shut != [True, True] or not chip or not s.isVisible() or w.all_tools.isVisible():
                bad.append((lang, "closes with F1, Esc", shut, "from All tools", bool(chip), s.isVisible()))
            s.close(); b.close()
    finally:
        i18n.LANG = old
    return not bad, str(bad or out)


@check("Thai keyboard: Ctrl with = - ] [ works (zoom, rotate, text size, picture layer, compare), Thai letters on those keys are still typed, other keyboards keep their own signs")
def _(b):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from . import keys
    C, S = Qt.ControlModifier, Qt.ShiftModifier; SIGN = {"=": (0x0E0A, 0xBB), "-": (0x0E02, 0xBD), "]": (0x0E25, 0xDD), "[": (0x0E1A, 0xDB)}      # ช ข ล บ + รหัสปุ่มของ Windows
    ODD = {("-", C | S): 0x5F, ("[", C): 0x25}; board, ask = {vk: ch for ch, vk in SIGN.values()}, keys._prints      # ที่ Windows ส่งมาจริงแทนตัวไทย (จาก ci_keys_check)

    def press(to, sign, mods=C):
        k, vk = SIGN[sign]; k = ODD.get((sign, mods), k)
        for t in (QEvent.KeyPress, QEvent.KeyRelease):
            b.qa.sendEvent(to, QKeyEvent(t, k, mods, 0, vk, 0, "" if mods & C else chr(k)))
        b.pump(40)
    d = pages_doc(1); d[0].insert_image((60, 500, 160, 560), pixmap=pymupdf.Pixmap(pymupdf.csRGB, (0, 0, 40, 24), False)); bad = []; keys._prints = lambda vk: board.get(vk, 0)
    try:
        n, turn = _thai_keys(b, d, press, SIGN, bad)
        board = {0xDB: 0xDF, 0xBB: 0x2B, 0xDD: 0x800000B4}      # แป้นเยอรมัน: ß + และปุ่มเน้นเสียง
        same = [k for k, vk in ((0xDF, 0xDB), (int(Qt.Key_Plus), 0xBB), (int(Qt.Key_A), 0x41), (int(Qt.Key_Dead_Acute), 0xDD)) if int(keys.real_key(QKeyEvent(QEvent.KeyPress, k, C, 0, vk, 0, ""))) != k]
        if same:
            bad.append(f"German keyboard changed {same}")
    finally:
        keys._prints = ask
    return not bad, "; ".join(bad) or f"text size {n}, turned {turn}"


def _thai_keys(b, d, press, SIGN, bad):
    from PySide6.QtCore import Qt
    C, S = Qt.ControlModifier, Qt.ShiftModifier
    w = b.win(d); v = w.viewer; w.activateWindow(); b.pump(80); z = [v.zoom]
    for s in "=-":
        press(v, s); z.append(v.zoom)
    if not z[1] > z[0] or not z[2] < z[1]:
        bad.append(f"zoom {z}")
    turn = [w.doc[0].rotation]
    for s in "=--":
        press(v, s, C | S); turn.append(w.doc[0].rotation)
    if turn != [0, 90, 0, 270]:
        bad.append(f"rotate {turn}")
    while w.doc[0].rotation:                                # กลับหน้าตรงโดยไม่พึ่งคีย์ลัด
        w.rotate(90)
    w.set_mode("edittext"); b.pump(60); w._start_inline(0, v.paras_on(0)[0]); ed = v.inline.edit; size = v.inline.size_box; n = [size.value()]
    for s in "][[":
        press(ed, s); n.append(size.value())
    if n != [n[0], n[0] + 1, n[0], n[0] - 1]:
        bad.append(f"text size {n}")
    before = ed.toPlainText(); [press(ed, s, Qt.NoModifier) for s in "=-]["]
    if len(ed.toPlainText()) != len(before) + 4 or not all(chr(SIGN[s][0]) in ed.toPlainText() for s in SIGN):
        bad.append(f"typed letters {ed.toPlainText()!r}")
    v.inline.cancel(); b.pump(60); v.select_obj(0, v.objs_on(0)[0].rect); b.pump(60); layer = []
    for s in "][":
        press(v.pages[0], s); b.pump(120); o = v.selected_obj(0); layer.append(o and v.layer_of(0, o))
    if layer != ["front", "back"]:
        bad.append(f"picture layer {layer}")
    c = w.compare_files(); c.activateWindow(); b.pump(80); z = [c.panes[0].zoom]
    for s in "=-":
        press(c, s); z.append(c.panes[0].zoom)
    if not z[1] > z[0] or not z[2] < z[1]:
        bad.append(f"compare zoom {z}")
    c.close()
    return n, turn


@check("the title bar (move, minimize, maximize, close) is always inside the screen: opened, restored from full screen, minimized then a file opened, tab moved out, compare")
def _(b):
    from PySide6.QtCore import QRect
    from . import onscreen as N
    bad, out = [], []; N.WATCH = True
    try:
        _title_bar(b, N, QRect, bad, out)
    finally:
        N.WATCH = False
    return not bad, "; ".join(bad or out)


def _title_bar(b, N, QRect, bad, out):
    top = lambda w: w.windowState() & N.BIG or w.frameGeometry().top() >= w.screen().availableGeometry().top()
    small = lambda w: w.frameGeometry().height() <= w.screen().availableGeometry().height()
    def see(what, w, big=None):
        b.pump(300); g = w.frameGeometry(); out.append(f"{what} {g.width()}x{g.height()}@{g.top()}{' full screen' if w.isMaximized() else ''}")
        if not top(w) or not w.isMaximized() and not small(w) or big is not None and w.isMaximized() != big:
            bad.append(out[-1])
    w = b.main.MainWindow(); b.wins.append(w); N.open_window(w); see("opened", w)
    w.showMaximized(); b.pump(60); w.showNormal(); see("restored", w, False)
    if w.frameGeometry().height() > w.screen().availableGeometry().height() * 0.95:
        bad.append("restored window is as big as the screen")
    f = b.file(pages_doc(2), "TITLE.pdf"); w.load(f); w.load(b.file(pages_doc(1), "TITLE 2.pdf"))
    class Ipc:                                       # เปิดไฟล์จาก Explorer ตอนพับอยู่
        hasPendingConnections = close = lambda self: False
    for big in (True, False):
        w.showMaximized() if big else w.showNormal(); b.pump(60); w.showMinimized(); b.pump(60); old, w.ipc = getattr(w, "ipc", None), Ipc(); w._ipc_receive(); w.ipc = old
        see(f"minimized then opened a file, was {'full' if big else 'normal'}", w, big)
        if w.isMinimized():
            bad.append("still minimized")
    w.showMaximized(); b.pump(60); c = w.compare_files(); see("compare", c, True); c.showNormal(); see("compare restored", c, False); c.close()
    nw = w.detach_tab(1); b.wins.append(nw); see("tab moved out of a full-screen window", nw, False)
    nw.move(60, -500); see("moved above the screen", nw, False)
    av = nw.screen().availableGeometry(); nw.setGeometry(av.adjusted(0, -20, 0, -20)); see("inside as big as the screen, title above it", nw, True)
    # ทุกขนาดจอ: ขนาดปกติต้องเหลือที่ให้แถบชื่อ, แถบชื่อที่หลุดถูกดึงกลับ, หน้าต่างที่ใช้ได้อยู่แล้วไม่ถูกขยับ
    for aw, ah in ((1920, 1040), (1536, 816), (1280, 680), (1097, 575), (1024, 728), (3840, 2080)):
        av = QRect(0, 0, aw, ah); frame = lambda r: r.adjusted(-8, -39, 8, 8)
        r = N.roomy(av)
        if not av.contains(frame(r)) or N.placed(frame(r), r, [av], av) is not None:
            bad.append(f"normal size on {aw}x{ah}: {r.getRect()}")
        for r in (av, QRect(200, -5, 500, 400), QRect(200, 15, 500, 400), QRect(aw - 40, 100, 500, 400), QRect(aw + 50, 100, 500, 400), QRect(100, ah + 60, 500, 400)):
            n = N.placed(frame(r), r, [av], av)
            if n is None or not av.contains(frame(n)):
                bad.append(f"not brought back on {aw}x{ah}: {r.getRect()} -> {n and n.getRect()}")
        half = QRect(1, 39, aw // 2 - 2, ah - 39)       # หน้าต่างที่ชิดครึ่งจอ (Win+ลูกศร)
        two = [av, QRect(-aw, -300, aw, ah)]            # จอที่สองอยู่ซ้ายและสูงกว่า
        both = QRect(-aw + 200, 80, aw + 300, 400)      # กางข้าม 2 จอเอง
        if N.placed(frame(half), half, [av], av) is not None or N.placed(frame(both), both, two, av) is not None or N.placed(frame(QRect(-900, -200, 600, 400)), QRect(-900, -200, 600, 400), two, av) is not None:
            bad.append(f"a window that was fine is moved on {aw}x{ah}")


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
    from shiboken6 import isValid
    w.close(); b.pump(30); gone = not (isValid(c) and c.isVisible()) and not b.main._COMPARE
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
    if sum("recent 2.pdf" in x for x in t) != 1 or "✓" not in t[1] or k is None or "Ctrl+O" not in t[-2] or "Ctrl+Shift+W" not in t[-1] or not w.files_btn.isVisible():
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
    from PySide6.QtWidgets import QFileDialog
    main_open, ask, warn = QFileDialog.getOpenFileNames, QInputDialog.getText, QMessageBox.warning; seen = []
    QFileDialog.getOpenFileNames = staticmethod(lambda *a, **k: ([*fs, lock, broken], ""))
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
        QFileDialog.getOpenFileNames, QInputDialog.getText, QMessageBox.warning = main_open, ask, warn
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
    old, ink = d.get_new_xref(), d.get_new_xref(); d.update_object(ink, "<<>>"); d.update_stream(ink, b"BT (HIDDENPAGE) Tj ET"); d.update_object(old, f"<</Type/Page/MediaBox[0 0 9 9]/Contents {ink} 0 R>>")
    d.xref_set_key(d.pdf_catalog(), "Names/Templates", f"<</Names[(t) {old} 0 R]>>")      # หน้าที่ไม่อยู่ในผังหน้า
    pic = d.get_new_xref(); d.update_object(pic, "<</Type/XObject/Subtype/Image/Width 4/Height 1/BitsPerComponent 8/ColorSpace/DeviceRGB>>"); d.update_stream(pic, b"OLDPICTURE!!", compress=False); d.xref_set_key(p.xref, "Resources/XObject/Gone", f"{pic} 0 R")      # รูปที่ไม่มีหน้าไหนวาด
    d = pymupdf.open("pdf", d.tobytes()); before = d.tobytes(no_new_id=True); f = C.scan(d); keys = {k for k, v in C.ITEMS.items() if v[1]}; bad = []
    if set(f.count) != keys | {"ocr"} or not f.covered or "COVERED" not in f.covered[0][1] or "grey" in f.covered[0][1]:
        bad.append(f"found {f.count} covered {f.covered}")
    o = C.clean(d, keys); raw = o.tobytes(expand=255)
    left = [w for w in (b"AUTHORNAME", b"TITLENAME", b"REMARK", b"COSTFILE", b"SERVERNAME", b"SCRIPTCODE", b"PRIVATEDATA", b"CAMERANAME", b"HIDDENPAGE", b"OLDPICTURE") if w in raw]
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


# ---------------------------------------------------------------- ตรวจทั้งระบบ v0.6.76 (docs/LESSONS.md)
class Fakes:
    """กล่องข้อความ/กล่องเลือกไฟล์จำลอง: จำทุกกล่องที่ขึ้น (seen) และคืนของเดิมให้เมื่อจบ."""

    def __init__(self, b):
        from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox
        self.seen, self.dir, self.pw, self.keep, self.save_to, self.n = [], b.dir, [], [], "", 0
        for cls, name, fn in ((QMessageBox, "warning", self._box), (QMessageBox, "critical", self._box), (QMessageBox, "information", self._box),
                              (QInputDialog, "getItem", lambda p, t, l, items, *a, **k: (items[0], True)), (QInputDialog, "getText", self._text),
                              (QFileDialog, "getSaveFileName", lambda *a, **k: (self.save_to, ""))):
            self.keep.append((cls, name, cls.__dict__.get(name, getattr(cls, name)))); setattr(cls, name, staticmethod(fn))

    def _box(self, parent, title, text, *a, **k):
        from PySide6.QtWidgets import QMessageBox
        self.seen.append(text); return QMessageBox.Ok

    def _text(self, parent, title, label, *a, **k):
        self.seen.append(label); return (self.pw.pop(0), True) if self.pw else ("", False)

    def out(self, ext=".pdf") -> str:
        self.n += 1; self.save_to = str(self.dir / f"fake_out{self.n}{ext}"); return self.save_to

    def __enter__(self):
        return self

    def __exit__(self, *e):
        for cls, name, fn in self.keep:
            setattr(cls, name, fn)


def typed_doc(n=3, junk=0) -> pymupdf.Document:
    """หน้าละ 1 ย่อหน้า + 1 ช่องฟอร์ม; alpha1, alpha2 … บอกว่าเดิมเป็นหน้าไหน. junk = วัตถุที่ไม่มีใครใช้: บันทึกแล้วเลขวัตถุเลื่อน."""
    d = pymupdf.open()
    for _n in range(junk):
        d.update_object(d.get_new_xref(), "<< /Junk true >>")
    for i in range(n):
        p = d.new_page()
        for y, t in ((80, f"Title alpha{i + 1}"), (140, f"Line beta{i + 1} here")):
            p.insert_text((60, y), t, fontname="ar", fontfile=latin_font(), fontsize=12)
        f = pymupdf.Widget(); f.field_name, f.field_type, f.field_value = f"f{i + 1}", pymupdf.PDF_WIDGET_TYPE_TEXT, f"val{i + 1}"
        f.rect = pymupdf.Rect(300, 200, 450, 225); p.add_widget(f)
    return d


def everything(page) -> str:
    """ข้อความในหน้า + คอมเมนต์ + ช่องฟอร์ม."""
    return " ".join([plain(page)] + [a.info.get("content") or "" for a in page.annots() or []] + [str(f.field_value) for f in page.widgets() or []])


def start_typing(b, w, kind, i):
    """เปิดกล่องพิมพ์แบบต่างๆ ในหน้า i แล้วพิมพ์ TYPED ค้างไว้."""
    v = w.viewer; v.goto(i); b.pump(40)
    if kind == "text":
        w.set_mode("edittext"); w._start_inline(i, next(p for p in v.paras_on(i) if "beta" in p.text))
    elif kind == "field":
        w._ff_open(i, next(iter(w.doc[i].widgets())).xref)
    elif kind == "note":
        w._comment_box(i, pymupdf.Rect(100, 300, 300, 340), [], "", note=True)
    else:
        w.set_mode("comment" if kind == "box" else "textbox"); (w._tb_new if kind == "box" else w._at_new)(i, pymupdf.Rect(100, 300, 300, 340))
    ed = v.inline; ed = ed.edit if hasattr(getattr(ed, "edit", None), "insertPlainText") else ed
    ed.insertPlainText("TYPED"); b.pump(40)
    return v.inline_active()


@check("typing left open, then a page command: the text stays on its own page, in every kind of box")
def _(b):
    bad = []
    with Fakes(b) as fk:
        acts = {"blank": lambda w: (w.viewer.goto(0), w.insert_blank()), "reorder": lambda w: w.reorder_pages([2, 0, 1]),
                "extract": lambda w: (fk.out(), w.extract_pages()), "compress": lambda w: w.compress(), "rotate": lambda w: w._rotate_pages([0], 90),
                "delete": lambda w: (w._snapshot(), setattr(w.cur, "doc", b.main.remove_pages(w.doc, [0], w.history[-1]["data"])[0]), w._changed("x"))}
        for kind, names in (("text", list(acts)), ("box", ["blank", "extract"]), ("add", ["reorder"]), ("field", ["reorder", "compress"]), ("note", ["blank", "extract"])):
            for name in names:
                w = b.win(typed_doc()); w.viewer._auto = None
                if not start_typing(b, w, kind, 1):
                    bad.append(f"{kind}: did not open"); continue
                acts[name](w); b.pump(60); w.viewer.finish_inline(); b.pump(30)
                t = [everything(p) for p in w.doc]; at = [i for i, x in enumerate(t) if "TYPED" in x]; home = [i for i, x in enumerate(t) if "alpha2" in x]
                if at != home or len(at) != 1 or sum("alpha" in x for x in t) != (2 if name == "delete" else 3):
                    bad.append(f"{kind}/{name}: typed text on {at}, its page is {home}")
                if name == "extract" and "TYPED" not in everything(pymupdf.open(fk.save_to)[0]):
                    bad.append(f"{kind}/extract: not in the new file")
                if any(h["msg"] is None for h in w.history):
                    bad.append(f"{kind}/{name}: unnamed undo step")
                b.close()
    return not bad, str(bad or "12 cases")


@check("a command that fails half way: the file is back as it was, told on the screen, no empty undo step, typed text is kept")
def _(b):
    from . import textbox as TB
    bad = []
    with Fakes(b) as fk:
        w = b.win(typed_doc(), mode="edittext"); was = [everything(p) for p in w.doc]

        def half():
            w.doc[0].insert_text((60, 500), "HALF DONE"); raise RuntimeError("boom")

        def state(what):
            if [everything(p) for p in w.doc] != was or w.history or w.busy_active():
                bad.append(f"{what}: file changed or undo step left ({len(w.history)})")
            if "boom" not in w.state_label.text() and "3" not in w.state_label.text():
                bad.append(f"{what}: status says {w.state_label.text()!r}")
        if w._attempt("ลดขนาด", half)[0] or not fk.seen or "boom" not in fk.seen[-1]:
            bad.append("failure not reported")
        state("exception")
        if w._attempt("เรียงหน้า", lambda: w.doc.new_page(), 3)[0]:                 # ไม่มี error แต่จำนวนหน้าไม่ตรง
            bad.append("wrong page count accepted")
        state("page count")
        keep, sys.__stderr__ = sys.__stderr__, None                               # ไม่พิมพ์ Traceback ปนในผลเทสต์
        try:
            w._snapshot(); half()
        except RuntimeError:
            w._crash_note(*sys.exc_info())
        finally:
            sys.__stderr__ = keep
        state("unexpected")
        old, TB.add_textbox = TB.add_textbox, lambda *a, **k: 1 / 0
        try:
            start_typing(b, w, "box", 1); n = len(fk.seen); w.viewer.finish_inline(); b.pump(40)
        finally:
            TB.add_textbox = old
        if [everything(p) for p in w.doc] != was or w.history or len(fk.seen) == n or "TYPED" not in b.qa.clipboard().text():
            bad.append(f"typed text lost: clipboard {b.qa.clipboard().text()!r}")
    return not bad, str(bad or "4 ways to fail")


@check("results, errors and dead ends are always told on the screen, in words")
def _(b):
    bad = []

    def says(what, *want):
        t = w.state_label.text()
        if not all(x in t for x in want):
            bad.append(f"{what}: {t!r}")
    with Fakes(b) as fk:
        w = b.win(); w.search.setText("x"); w.do_search(); says("no file open", "[ยังไม่ได้เปิดไฟล์]"); b.close()
        d = typed_doc(); f = pymupdf.Widget(); f.field_name, f.field_type, f.rect = "Go", pymupdf.PDF_WIDGET_TYPE_BUTTON, pymupdf.Rect(300, 300, 380, 325)
        f.button_caption = "Go"; d[0].add_widget(f)
        w = b.win(d); st = w.state_label
        fk.out(); w.extract_pages(); says("extract", "[สำเร็จ]", "แยกหน้า 1")
        fk.out(".txt"); w.export_text(); says("export text", "ส่งออกข้อความแล้ว")
        fk.save_to = str(b.dir / "no such folder" / "x.txt"); w.export_text(); says("cannot write", "[ผิดพลาด]")
        w._step_page(-1); says("first page", "[หน้าแรก]")
        w.search.setText(""); w.do_search(); says("empty search", "[ยังไม่มีคำค้น]")
        w._handle_drop([str(b.dir / "a.docx")]); says("other file type", "[เปิดไม่ได้]")
        b.click(w, (300, 300, 380, 325)); says("push button", "[ใช้ไม่ได้]", "Go")
        # รหัสผ่านผิด: บอกว่าผิดแล้วถามใหม่ / ยกเลิก = บอกว่ายังไม่ได้เปิด
        lock = str(b.dir / "lock.pdf"); pages_doc(1).save(lock, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="pw", owner_pw="pw")
        fk.pw, n = ["no", "pw"], w.tabs.count(); fk.seen.clear(); w.load(lock)
        if w.tabs.count() != n + 1 or len(fk.seen) != 2 or "[รหัสผ่านไม่ถูกต้อง]" not in fk.seen[1]:
            bad.append(f"wrong password: {fk.seen}")
        fk.pw = []; lock2 = str(b.dir / "lock2.pdf"); shutil.copy(lock, lock2); w.load(lock2); says("password cancelled", "[เตือน]", "ยังไม่ได้เปิด")
        # รูปเสียปนมา: รูปดียังเข้า และบอกชื่อรูปที่ไม่ได้ใส่
        ok, no = b.dir / "good.png", b.dir / "broken.png"; pages_doc(1)[0].get_pixmap(dpi=30).save(str(ok)); no.write_bytes(b"not a picture")
        from . import pagetools
        skip: list = []; doc, _log = pagetools.images_to_pdf([str(no), str(ok)], "A4", 14, skip)
        if doc.page_count != 1 or skip != ["broken.png"]:
            bad.append(f"pictures: {doc.page_count} pages, skipped {skip}")
        fk.seen.clear(); w._merge([str(no), str(ok)])
        if not any("broken.png" in x for x in fk.seen):
            bad.append(f"merge: broken picture not named {fk.seen}")
        # ข้อความยาว: บรรทัดเดียว จบด้วย … ชี้อ่านเต็มได้ และไม่ดันหน้าต่าง
        g = w.width(), w.viewer.width(), w.statusBar().height(); long = "[ผิดพลาด] " + "folder/" * 60 + "\nend"; st.setText(long); b.pump(80)
        shown = b.main.QLabel.text(st)
        if (w.width(), w.viewer.width(), w.statusBar().height()) != g or "\n" in shown or not shown.endswith("…") or not st.toolTip().endswith("end") or not st.text().endswith("end"):
            bad.append(f"long message: {shown[-20:]!r} tip {st.toolTip()[-10:]!r}")
    return not bad, str(bad or "14 places")


def without(raw: bytes, *xrefs) -> bytes:
    """ไฟล์ที่วัตถุบางก้อนหายไป (แบบไฟล์ที่ดาวน์โหลดไม่ครบ)."""
    import re
    for x in xrefs:
        raw = re.sub(rb"(?<=\n)%d 0 obj\b.*?endobj\n" % x, b"", raw, flags=re.S)
    return raw


@check("damaged file: lost pages are told, page commands still work; files that are not PDF are explained")
def _(b):
    from .repair import open_pdf
    bad = []; src = pymupdf.open("pdf", typed_doc(6).tobytes()); raw = src.tobytes()

    def put(name, data) -> str:
        f = b.dir / name; f.write_bytes(data); return str(f)
    gone = put("gone.pdf", without(raw, src[3].xref, src[4].xref)); r = open_pdf(gone)
    if (r.pages, r.lost, r.repaired) != (4, 2, True):
        bad.append(f"two page objects gone: {r.pages} pages, lost {r.lost}")
    r = open_pdf(put("body.pdf", without(raw, src[2].get_contents()[0])))
    if (r.pages, r.lost, r.holes) != (6, 0, True):
        bad.append(f"page content gone: lost {r.lost} holes {r.holes}")
    odd = pymupdf.open("pdf", raw); x = odd.get_new_xref(); t, v = odd.xref_get_key(odd[1].xref, "Resources")
    odd.update_object(x, "<</Abcd 1" + (odd.xref_object(int(v.split()[0]), compressed=True) if t == "xref" else v)[2:]); odd.xref_set_key(odd[1].xref, "Resources", f"{x} 0 R")
    odd = put("odd.pdf", odd.tobytes().replace(b"/Abcd", b"12345")); r = open_pdf(odd)        # วัตถุเดียวอ่านไม่ออก แต่ที่เหลือดี
    if (r.pages, r.lost, r.holes, r.repaired) != (6, 0, True, True):
        bad.append(f"one unreadable object: {r.pages} pages, lost {r.lost} holes {r.holes} repaired {r.repaired}")
    kinds = set(); cut = pymupdf.open("pdf", pages_doc(6).tobytes()).tobytes()
    for k in range(25, 75, 5):                              # ตัดท้าย (โหลดไม่ครบ): ห้ามเปิดเงียบๆ เหมือนไฟล์ครบ
        r = open_pdf(put("cut.pdf", cut[:len(cut) * k // 100])); kinds.add("lost" if r.lost else "unsure" if r.unsure else "")
        if r.ok and r.pages < 6 and not (r.lost or r.unsure):
            bad.append(f"cut at {k}%: {r.pages} pages, nothing told")
    if not {"lost", "unsure"} <= kinds:
        bad.append(f"the cut files are not the cases meant: {kinds}")
    r = open_pdf(put("whole.pdf", raw))
    if r.repaired or r.lost or r.holes or r.unsure:
        bad.append("a good file is called damaged")
    with Fakes(b) as fk:
        w = b.win(); w.load(gone); b.pump(60)
        if not any("[ไฟล์เสีย] กู้ได้ 4 จาก 6 หน้า" in x for x in fk.seen) or "4 จาก 6" not in w.state_label.text() or not w.dirty:
            bad.append(f"not told: {fk.seen} {w.state_label.text()!r}")
        fk.seen.clear(); fk.out(); w.extract_pages(); w.reorder_pages([3, 0, 1, 2]); w._rotate_pages([1], 90); w.insert_blank(); w.compress(); b.pump(40)
        t = [everything(p) for p in w.doc]
        if fk.seen or w.doc.page_count != 5 or "alpha6" not in t[0] or pymupdf.open(fk.save_to).page_count != 1:
            bad.append(f"page commands: {fk.seen} {w.doc.page_count}")
        w._write(str(b.dir / "fixed.pdf")); r = open_pdf(str(b.dir / "fixed.pdf"))
        if r.repaired or r.pages != 5:
            bad.append("the saved file is still damaged")
        w.load(odd); fk.seen.clear(); n = w.doc.page_count; told = w.state_label.text(); w.insert_blank(); w._rotate_pages([1], 90)
        w.undo(); w.undo(); b.pump(30)
        if "[เตือน]" not in told or fk.seen or w.doc.page_count != n or len(w.cur.redo) != 2:       # เก็บขั้นเลิกทำไม่ได้ = ทุกคำสั่งล้ม
            bad.append(f"one unreadable object: told {told!r}, {fk.seen}, {n} -> {w.doc.page_count} pages, {len(w.cur.redo)} steps undone")
        px = b.dir / "pic.png"; pages_doc(1)[0].get_pixmap(dpi=40).save(str(px))
        for name, data, want in (("page.pdf", b"<html><body><h1>Sign in</h1></body></html>", "หน้าเว็บ"), ("empty.pdf", b"", "ไฟล์ว่าง"), ("other.pdf", b"PK\x03\x04 nothing here", "ไม่ใช่ PDF")):
            n = w.tabs.count(); fk.seen.clear(); w.load(put(name, data))
            if w.tabs.count() != n or not fk.seen or want not in fk.seen[0]:
                bad.append(f"{name}: {fk.seen}")
        w.load(put("photo.pdf", px.read_bytes()))
        if not w.doc.is_pdf or "แปลงเป็น PDF ให้แล้ว" not in w.state_label.text():
            bad.append(f"picture named .pdf: {w.state_label.text()!r}")
    return not bad, str(bad or "all parts")


@check("after saving, compressing or moving to another window: comments panel and [Check] marks still match the file")
def _(b):
    bad = []; d = typed_doc(junk=6)
    for i in range(3):
        p = d[i]; a = p.add_highlight_annot(p.search_for(f"alpha{i + 1}")); a.set_info(content=f"C{i + 1}"); a.update()
    with Fakes(b):
        w = b.win(d); v = w.viewer; mark = {1: [pymupdf.Rect(1, 2, 3, 4)]}; v.ocr_review = dict(mark)
        w._snapshot(); w.doc[0].insert_text((60, 400), "X"); w._changed("x", rebuild=False, pages=[0]); ids = list(v.page_ids); w._write(str(b.dir / "sv.pdf"))
        if ids != v.page_ids or ids != [w.doc.page_xref(i) for i in range(3)]:
            bad.append("saving renumbered the open document")
        w.undo()
        if v.ocr_review != mark:
            bad.append("marks lost after saving + undo")
        w.dock_comments.show(); w._refresh_comments(); L = w.cm_list; w._write(str(b.dir / "sv.pdf")); b.pump(30)
        L.setCurrentRow(1); w._comment_delete()
        left = [a.info["content"] for p in w.doc for a in p.annots() or []]
        if left != ["C1", "C3"]:
            bad.append(f"delete from the panel after saving left {left}")
        L.clearSelection(); it = L.item(0); pno, x, k = it.data(256); it.setData(256, (pno, 99999, k)); it.setSelected(True); n = len(w.history); w._comment_delete()   # รายการเก่าค้าง
        if len(w.history) != n or "[ทำไม่ได้]" not in w.state_label.text():
            bad.append(f"stale row: {w.state_label.text()!r}")
        w.compress()
        if v.ocr_review != mark:
            bad.append("marks lost after compressing")
        w.load(b.file(pages_doc(1), "second.pdf")); nw = w.detach_tab(0); b.pump(80)
        if nw is None or nw.viewer.ocr_review != mark or len(nw.history) < 2:
            bad.append("marks lost in the new window")
    return not bad, str(bad or "all parts")


@check("auto OCR finished while typing: the box stays open, the result is placed afterwards, once")
def _(b):
    from .ocr import is_scanned_page
    d = pymupdf.open(); p = d.new_page(); p.insert_image(p.rect, pixmap=pages_doc(1)[0].get_pixmap(dpi=40))
    w = b.win(d); st, v = w.cur, w.viewer; main = b.main

    class Job:
        index, cancelled, mp, t0, held = 0, False, 8.7, time.monotonic(), False

        def wait(self, *a):
            return True

        def deleteLater(self):
            pass
    keep, main.OcrEta.learn = main.OcrEta.learn, staticmethod(lambda *a: None)
    lines = [{"text": "READ BY OCR", "bbox": (250, 330, 900, 400)}]
    try:
        w._auto_ocr_worker = st.ocr_worker = job = Job(); w._busy_start("READING", "", owner=job); start_typing(b, w, "add", 0); up = w.busy_active()
        w._auto_ocr_done(st, 0, lines, ""); b.pump(100); up = up and not w.busy_active()
        held = v.inline_active() and "TYPED" in v.inline.text() and "OCR" not in w.doc[0].get_text() and is_scanned_page(w.doc[0])
        v.finish_inline(); b.until(lambda: w._auto_ocr_worker is None, 5); b.pump(60); t = w.doc[0].get_text()
    finally:
        main.OcrEta.learn = keep; w._auto_ocr_worker = st.ocr_worker = None
    names = [h["msg"] for h in w.history]
    return held and t.count("TYPED") == 1 and t.count("READ BY OCR") == 1 and up and not w.busy_active() and len(names) == 2 and all(names), f"held={held} {t!r} card closed={up} steps {names}"


@check("Ctrl+Z undoes what the user did, not the automatic OCR that finished after it; Ctrl+Y brings the edit back; the page is read again")
def _(b):
    d = pymupdf.open("pdf", scan_doc().tobytes()); d.new_page(width=300, height=200).insert_text((40, 60), "NOTE ONE", fontsize=14); d = pymupdf.open("pdf", d.tobytes())
    w = b.win(d); st, v, bad = w.cur, w.viewer, []; w._auto_ocr = lambda: asked.append(set(st.auto_ocr_tried)); asked = []; st.auto_ocr_tried = {0}
    lines = [{"text": "SCANNED 77", "bbox": (250, 330, 900, 400), "block": 0}]
    class Job:                                       # แทนเครื่องอ่าน OCR ที่เพิ่งอ่านหน้า 1 เสร็จ
        index, cancelled, held, mp, t0 = 0, False, False, 1.0, time.monotonic()
        wait = deleteLater = lambda self, *a: None
    def ocr():
        keep, b.main.OcrEta.learn = b.main.OcrEta.learn, staticmethod(lambda *a: None); w._auto_ocr_worker = st.ocr_worker = Job()
        try:
            w._auto_ocr_done(st, 0, lines, ""); b.pump(30)
        finally:
            b.main.OcrEta.learn = keep
    def stamp(word):
        w._snapshot(); w.doc[1].insert_text((40, 90), word); w._changed(f"เพิ่ม {word}", pages=[1])
    now = lambda: tuple(x in w.doc[k].get_text() for k, x in ((1, "FIRST"), (1, "SECOND"), (0, "SCANNED")))
    def step(what, fn, want):
        fn(); b.pump(30)
        if now() != want:
            bad.append(f"{what}: {now()} not {want}, {w.state_label.text()!r}")
    step("two edits, then OCR", lambda: (stamp("FIRST"), stamp("SECOND"), ocr()), (True, True, True))
    asked.clear(); step("undo", w.undo, (True, False, False))
    if "SECOND" not in w.state_label.text() or not asked or 0 in asked[-1]:
        bad.append(f"told {w.state_label.text()!r}, read again {asked}")
    step("OCR again", ocr, (True, False, True)); step("redo", w.redo, (True, True, True)); step("undo", w.undo, (True, False, True))
    step("undo", w.undo, (False, False, False)); st.auto_ocr_tried = {0}
    while st.history:
        w.undo()
    st.redo.clear(); step("OCR alone", ocr, (False, False, True)); asked.clear(); step("undo OCR alone", w.undo, (False, False, False))
    if asked and 0 not in asked[-1]:
        bad.append("OCR the user undid is read again")
    return not bad, "; ".join(bad) or "undo, redo, OCR in between"


@check("the view stays where it is: undo, rotate, resize, zoom buttons; a page that just fits the window never flickers")
def _(b):
    bad = []; w = b.win(pages_doc(12, "V")); v, sb = w.viewer, w.viewer.verticalScrollBar(); v.goto(7); b.pump(60); sb.setValue(sb.value() + 150); b.pump(60)

    def at(y=0.0):
        y += sb.value(); i = next(i for i, p in enumerate(v.pages) if p.y() + p.height() > y); return i, (y - v.pages[i].y()) / v.zoom

    def same(what, was, now, tol=4):
        if was[0] != now[0] or abs(was[1] - now[1]) > tol:
            bad.append(f"{what}: {was[0] + 1}:{was[1]:.0f} -> {now[0] + 1}:{now[1]:.0f}")
    p0 = at(); th = w.thumbs.verticalScrollBar()
    w._snapshot(); w.doc[7].insert_text((60, 300), "X"); w._changed("x", rebuild=False, pages=[7]); b.pump(60); near = th.value()
    for y in (near + 60, near // 3):                        # แถบหน้า: หน้าปัจจุบันยังเห็นอยู่ / เลื่อนไปดูหน้าอื่น
        th.setValue(y); b.pump(30); t0 = th.value(), w.thumbs.currentRow()
        w.undo(); b.pump(80); same("undo", p0, at()); w.redo(); b.pump(80); same("redo", p0, at())
        if (th.value(), w.thumbs.currentRow()) != t0:
            bad.append(f"page list jumped {t0} -> {th.value(), w.thumbs.currentRow()}")
    w._rotate_pages([2], 90); b.pump(200); same("rotate another page", p0, at()); w.undo(); b.pump(200); same("undo rotate", p0, at())
    n = w.width(); w.resize(n - 240, w.height()); b.pump(250); same("narrow window", p0, at()); w.resize(n, w.height()); b.pump(250); same("wide window", p0, at())
    v.set_zoom(1.0); b.pump(150); h = v.viewport().height() / 2; m = at(h); w.a_zin.trigger(); b.pump(150); w.a_zin.trigger(); b.pump(150); same("zoom buttons", m, at(v.viewport().height() / 2), 12)
    w.resize(n, 420); b.pump(200); v.set_zoom(0.3); v.goto(0); b.pump(300); few = len(v._visible_range()); w.resize(n, 900); b.pump(300)
    if len(v._visible_range()) <= few:
        bad.append("the taller window shows no more pages: the next check proves nothing")
    if not b.until(lambda: not any(p.pixmap().isNull() for p in v._visible_range()), 3):
        bad.append("pages that came into view stay blank")
    b.close(); DV, old, count = b.main.DocViewer, b.main.DocViewer.resizeEvent, [0]

    def counted(self, e):
        count[0] += 1; return old(self, e)
    DV.resizeEvent = counted
    try:
        w = b.win(pages_doc(1)); b.pump(150); full = w.viewer.maximumViewportSize(); b.close(); worst = 0
        for extra in range(-2, 18, 4):                      # สูงกว่าจอนิดเดียว: เคยวนไม่จบ (มีแถบเลื่อน/ไม่มีแถบเลื่อน)
            d = pymupdf.open(); d.new_page(width=1000, height=(full.height() - 40 + extra) * 1000 / (full.width() - 60))
            w = b.win(d); b.pump(150); count[0] = 0; b.pump(120); worst = max(worst, count[0]); b.close()
    finally:
        DV.resizeEvent = old
    if worst > 2:
        bad.append(f"laid out {worst} times in 0.1 s while nothing happens")
    return not bad, str(bad or "all parts")


@check("closing gives the memory back (tabs, windows, dialogs, menus); the window that stays takes over: files from Explorer, errors on screen")
def _(b):
    import gc
    from PySide6.QtCore import QCoreApplication, QEvent, QObject, QTimer, Signal
    from PySide6.QtWidgets import QApplication, QMenu
    bad = []; w = b.win(typed_doc(2)); main = b.main

    def flush():
        b.pump(40); QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete); gc.collect()

    def count():
        flush(); return len(b.qa.allWidgets()), sum(type(o) is main.DocTab and o.doc is not None for o in gc.get_objects())

    def edits(w):
        w._snapshot(); w.doc[0].insert_text((60, 400), "X"); w._changed("x", rebuild=False, pages=[0]); w.cur.dirty = False

    def grown(what, act, slack=5):
        act(); n0 = count()
        for _n in range(3):
            act()
        n1 = count()
        if n1[0] - n0[0] > 3 * slack or n1[1] > n0[1]:
            bad.append(f"{what}: widgets {n0[0]} -> {n1[0]}, open files {n0[1]} -> {n1[1]}")
    f = b.file(typed_doc(3), "again.pdf")

    def tab():
        w.load(f); edits(w); w.close_tab(w.tabs.currentIndex())

    def window():
        w.load(f); edits(w); nw = w.detach_tab(w.tabs.currentIndex()); nw.cur.dirty = False; nw.close()
        if nw._states():
            bad.append("the closed window keeps its files")
        nw.deleteLater()

    def shut():
        x = QApplication.activeModalWidget() or QApplication.activePopupWidget()
        if x is not None:
            x.close() if isinstance(x, QMenu) else x.reject()
    t = QTimer(); t.setInterval(20); t.timeout.connect(shut); t.start()
    try:
        grown("tab", tab); grown("window", window); grown("watermark dialog", w.add_watermark); grown("page menu", lambda: w._thumb_menu(w.thumbs.rect().center()), 0)
        grown("compare window", lambda: (w.compare_files(), [c.close() for c in list(main._COMPARE)]))
    finally:
        t.stop()

    class Ipc(QObject):
        newConnection = Signal()
        n = 0

        def hasPendingConnections(self):
            Ipc.n += 1; return False

        def close(self):
            pass
    w.load(f); w.ipc = Ipc(w); w.ipc.newConnection.connect(w._ipc_receive); nw = w.detach_tab(1); b.pump(60)
    w._snapshot(); w.cur.dirty = False; w.history.clear(); w.close(); w.deleteLater(); flush(); nw.ipc.newConnection.emit()
    if Ipc.n != 1:
        bad.append("files sent from Explorer no longer arrive")
    nw._snapshot(); nw.doc[0].insert_text((60, 500), "HALF"); keep, sys.__stderr__ = sys.__stderr__, None
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        main._on_crash(*sys.exc_info())
    finally:
        sys.__stderr__ = keep
    if "boom" not in nw.state_label.text() or "HALF" in nw.doc[0].get_text() or nw.history:
        bad.append(f"an error after the first window closed: {nw.state_label.text()!r}, undo steps {len(nw.history)}")
    # ประวัติเลิกทำ: ไฟล์ใหญ่ต้องไม่กินแรมไม่จำกัด แต่ย้อนได้อย่างน้อย 5 ขั้น
    old, main.HISTORY_MB = main.HISTORY_MB, 0
    try:
        for _n in range(8):
            edits(nw)
    finally:
        main.HISTORY_MB = old
    if len(nw.history) != 5:
        bad.append(f"undo steps kept for a huge file: {len(nw.history)}")
    return not bad, str(bad or "all parts")


@check("export text reads the file as it is now (after OCR, edits and deleted pages)")
def _(b):
    from .ocr import PageRead
    d = pymupdf.open(); d.new_page(); d.new_page()
    w = b.win(d); st = w.cur
    with Fakes(b) as fk:
        reads = [PageRead(i, "scan", [{"text": f"SCANNED{i + 1}", "bbox": (250, 330, 900, 400), "block": 0}]) for i in (0, 1)]
        done = w._apply_ocr(st, {"done": True, "reads": reads, "text": "SCANNED1\nSCANNED2"}, False)
        w._snapshot(); w.doc[0].insert_text((60, 300), "ADDED LATER"); w._changed("x", rebuild=False, pages=[0])
        w._snapshot(); st.doc = b.main.remove_pages(st.doc, [1], w.history[-1]["data"])[0]; w._changed("del")
        fk.out(".txt"); w.export_text(); t = Path(fk.save_to).read_text(encoding="utf-8-sig")
        from . import fontdb        # ฟอนต์ TH: วรรณยุกต์เหนือตัวสูงเป็นรหัสเฉพาะของฟอนต์ (U+F70B) เปิดใน Notepad แล้วเป็นกล่องเปล่า
        e = pymupdf.open(); a = pymupdf.Archive(); a.add((fontdb.bundled_dir() / "THKrub-Regular.ttf").read_bytes(), "q.ttf")
        e.new_page().insert_htmlbox((40, 40, 500, 90), "นำเข้า ปีนี้", css="@font-face{font-family:q;src:url(q.ttf)} *{font-family:q}", archive=a)
        fk.out(".txt"); b.win(e).export_text(); th = Path(fk.save_to).read_text(encoding="utf-8-sig").strip()
    return done == ("ok", 2) and "SCANNED1" in t and "ADDED LATER" in t and "SCANNED2" not in t and th == "นำเข้า ปีนี้", f"{t!r}, Thai: {th!r}"


@check("recovery copy keeps the text being typed in any kind of box, and shows the box that is being edited")
def _(b):
    from . import recovery as R
    from . import textbox as TB
    bad, got = [], []; old = R.STORE.save; R.STORE.save = lambda key, data, meta: got.append((data, meta))
    try:
        for kind in ("text", "box", "add", "field", "note"):
            w = b.win(typed_doc(1)); start_typing(b, w, kind, 0); w.cur.backup(force=True)
            if not got or "TYPED" not in got[-1][1]["typing"]:
                bad.append(f"{kind}: {got and got[-1][1]['typing']!r}")
            got.clear(); b.close()
        w = b.win(typed_doc(1)); w._snapshot(); x = TB.add_textbox(w.doc[0], pymupdf.Rect(100, 400, 300, 430), "MY BOX", TB.load_default()).xref; w._changed("t", rebuild=False, pages=[0])
        w._tb_edit(0, next(a for a in w.viewer.annots_on(0) if a.xref == x)); b.pump(60); w.cur.rec_saved = None; w.cur.backup(force=True)
        flag = [a.flags & 2 for a in pymupdf.open("pdf", got[-1][0])[0].annots()] if got else None
        if flag != [0]:
            bad.append(f"edited box hidden in the copy: {flag}")
    finally:
        R.STORE.save = old
    return not bad, str(bad or "5 kinds of box")


@check("update check at start: offline or slow = opens the old version in time, up to date = opens, newer = installs first")
def _(b):
    import threading
    from . import updater as U
    main, old, out, gate = b.main, U.latest_release, [], threading.Event()

    class Rel:
        version = "999.0.0"

    def fail(*a):
        raise OSError("no network")
    keep, main.StartupUpdate.CHECK_SECS = main.StartupUpdate.CHECK_SECS, 0.2
    dl = main.UpdateDownload.run; main.UpdateDownload.run = lambda self: self.done.emit(1, 1)
    try:
        for name, fn in (("offline", fail), ("hangs", lambda *a: gate.wait(20) and None), ("same", lambda *a: None), ("newer", lambda *a: Rel)):
            gate.clear(); U.latest_release = fn; t = time.monotonic(); d = main.StartupUpdate(); r = d.run(); out.append((name, r, bool(d.warn), time.monotonic() - t < 9)); gate.set(); d._chk.wait(4000)
    finally:
        U.latest_release, main.StartupUpdate.CHECK_SECS, main.UpdateDownload.run = old, keep, dl
    return keep <= 6 and out == [("offline", "open", True, True), ("hangs", "open", True, True), ("same", "open", False, True), ("newer", "restart", False, True)], str(out)


@check("search list: the words around a hit are never cut inside a number, … = there is more")
def _(b):
    from . import find as F
    bad = []
    for n in range(1, 24):                                  # เลื่อนเลขทีละตัว ให้จุดตัดตกทุกตำแหน่งของเลข ทั้งหน้าและหลังคำ
        ix = F.Index(f"first line 98,765.43 {'x' * n} TOTAL {'y' * n} 1,250.00 end of line\n", *[F.array("f", [1] * 400), F.array("i", [0] * 100)])
        h = F.find(ix, 0, "total")[0]; t = h.before + h.text + h.after
        if any(w[:1].isdigit() and w not in ("98,765.43", "1,250.00") for w in t.replace("…", " ").split()):
            bad.append(f"{n}: {t!r}")
        if not h.before.startswith("…") or not h.after.endswith("…"):
            bad.append(f"{n}: no … in {t!r}")
    h = F.find(F.Index("a TOTAL 1,250.00\n", F.array("f", [1] * 80), F.array("i", [0] * 20)), 0, "total")[0]
    if (h.before.strip(), h.after.strip()) != ("a", "1,250.00"):
        bad.append(f"whole line: {h.before!r} {h.after!r}")
    two = ["ท\u0e33", "ท\u0e4d\u0e32", "ท\u0e4d \u0e32"]
    if len({F._squash(x) for x in two}) != 1:
        bad.append("the two ways of storing a Thai letter count as different text")
    return not bad, str(bad[:4] or "23 positions")


@check("Thai 'am' stored as two letters: underline, replace and edit hit the right letters, line after line")
def _(b):
    bad = []; N, AA = "\u0e4d", "\u0e32"
    for t in (f"จ{N}{AA}นวน ท{N}{AA}งาน Total 100 kg", f"น{N}\u0e49{AA}หนัก ท{N}{AA}งาน Total 100 kg", "จ\u0e33นวน ท\u0e33งาน Total 100 kg"):
        d = pymupdf.open(); p = d.new_page(); p.insert_text((72, 300), t, fontname="sb", fontfile=sarabun(), fontsize=14)
        r = p.search_for("100")[0]; p.draw_line((r.x0, 302.5), (r.x1, 302.5), width=0.7); w = b.win(d, mode="edittext"); v = w.viewer
        under = lambda: "".join(c for pa in v.paras_on(0) for c, u in zip(pa.text, pa.underlines()) if u)
        two = lambda: any("100" in x.text and N in x.text for x in v.paras_on(0))
        if under() != "100" or two():
            bad.append(f"underline is under {under()!r}, shown in two parts: {two()}")
        swap(b, w, "Total", "Sum"); swap(b, w, "Sum", "All"); now = w.doc[0].get_text()      # รอบสอง: ย่อหน้าที่โปรแกรมเราเขียนเอง
        if "All" not in now or "ข้าม" in w.finder.result:
            bad.append(f"replace: {now!r} {w.finder.result!r}")
        if under() != "100" or two():
            bad.append(f"after two edits the underline is under {under()!r}, shown in two parts: {two()}")
        b.close()
    return not bad, str(bad or "3 ways of storing it")


@check("edit frame = hover frame, every edge of a form field reacts, closing while panels work")
def _(b):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    bad, errs = [], []; d = form_doc(); p = d[0]
    for k in range(3):                                      # ข้อความชิดช่องทั้งสองข้าง (0.6.62: คลิกขอบแล้วไปจับย่อหน้าข้างๆ)
        for x, t in ((99.5 - pymupdf.Font(fontfile=latin_font()).text_length("Label:", 11), "Label:"), (320.5, "unit")):
            p.insert_text((x, 115 + 40 * k), t, fontname="ar", fontfile=latin_font(), fontsize=11)
    p.insert_text((72, 300), "น้ำหนักรวม OCEAN", fontname="sb", fontfile=sarabun(), fontsize=14)
    w = b.win(d, mode="edittext"); v = w.viewer; pw = v.pages[0]
    for k in range(3):
        r = pymupdf.Rect(100, 100 + 40 * k, 320, 122 + 40 * k)
        for x, y in ((r.x0 + 1.2, r.y0 + 11), (r.x1 - 1.2, r.y0 + 11), (210, r.y0 + 1.2), (210, r.y1 - 1.2), (r.x0 + 1.5, r.y0 + 1.5)):
            q = pw.disp_rect(pymupdf.Rect(x, y, x, y)).topLeft().toPoint(); w.state_label.setText(""); QTest.mouseMove(pw, q); b.pump(10)
            QTest.mouseClick(pw, Qt.LeftButton, Qt.NoModifier, q); b.pump(30)
            if not v.inline_active() or getattr(v.inline, "kind", "") != "field":
                bad.append(f"field {k}: not opened at {x:.0f},{y:.0f}")
            v.finish_inline(); v.select_para(None)
    pa = next(x for x in v.paras_on(0) if "OCEAN" in x.text); q = pw.disp_rect(pymupdf.Rect(pa.bbox)).center().toPoint()
    for k in range(40):                                     # เครื่องที่งานล้น: ขยับซ้ำจนกรอบชี้ขึ้น
        QTest.mouseMove(pw, q + QPoint(k % 5, 0)); b.pump(30)
        if v.hover:
            break
    h = pw.disp_rect(pymupdf.Rect(v.hover[1])) if v.hover else None; b.click(w, pa.bbox); g = v.inline.edit.geometry().translated(v.inline.pos()) if v.inline.edit.parent() is v.inline else v.inline.edit.geometry()
    if h is None or abs(h.x() - g.x()) > 6 or abs(h.y() - g.y()) > 6:
        bad.append(f"frames differ: {h} {g}")
    v.finish_inline()
    keep, sys.excepthook = sys.excepthook, lambda *e: errs.append(repr(e[1]))
    try:
        for how in (lambda w: look(b, w, "Page"), lambda w: (w.dock_find.show(), w.finder.edit.setText("Page"), w.finder._enter()), lambda w: w.set_mode("edittext")):
            w = b.win(pages_doc(6)); w.load(b.file(pages_doc(6), "more.pdf")); how(w); w.close(); w.deleteLater(); b.pump(150)
    finally:
        sys.excepthook = keep
    return not bad and not errs, str(bad + errs or "all parts")

def ink_rows(im) -> list:
    """แถวพิกเซลที่มีหมึก ตัดช่องว่างบน-ล่างออก (ไว้เทียบว่าภาพสองภาพมีข้อความเท่ากันไหม)."""
    from PySide6.QtGui import QImage
    im = im.toImage().convertToFormat(QImage.Format_Grayscale8); n = im.bytesPerLine(); raw = bytes(im.constBits())
    rows = [raw[y * n:y * n + im.width()] for y in range(im.height())]; k = [y for y, r in enumerate(rows) if min(r) < 140]
    return rows[k[0]:k[-1] + 1] if k else []


@check("lists that wrap (search, comments, history, recovery): every line of every row is shown, Thai and English mixed, long file names too, at every panel width")
def _(b):
    from types import SimpleNamespace
    from PySide6.QtCore import QSize, Qt
    from .start_ui import RecoveryDialog
    bad, n = [], 0
    def whole(name, L, widths=range(230, 420, 16)):
        nonlocal n
        L.setCurrentItem(None); L.blockSignals(True); hold = [L.item(i).data(Qt.SizeHintRole) for i in range(L.count())]
        for width in widths:
            L.setFixedSize(width, 9000); b.pump(5); L.doItemsLayout(); seen = []
            for tall in (False, True):                               # ความสูงจริงของแถว เทียบกับช่องที่สูงเหลือเฟือ
                for i in range(L.count()):
                    L.item(i).setData(Qt.SizeHintRole, QSize(50, 120) if tall else hold[i])
                L.doItemsLayout(); b.pump(5); pics = [ink_rows(L.viewport().grab(L.visualItemRect(L.item(i)))) for i in range(L.count())]; seen.append([len(x) for x in pics])
                bad.extend((name, width, "over the edge", L.item(i).text()[:40]) for i, x in enumerate(pics) if any(min(r[-2:]) < 140 for r in x))
            n += L.count(); bad.extend((name, width, L.item(i).text()[:40]) for i in range(L.count()) if seen[1][i] - seen[0][i] > 3)
    d = pymupdf.open(); p = d.new_page()
    for k, t in enumerate(("กรุณาตรวจสอบน้ำหนักรวม OCEAN GROSS WEIGHT AND MEASUREMENT", "ผู้ส่งออก OCEAN SHIPPER", "CONSIGNEE LIMITED OCEAN ที่อยู่ผู้รับ")):
        p.insert_text((40, 80 + 60 * k), t, fontname="sb", fontfile=sarabun(), fontsize=11)
    for k in range(45):                                              # ยาวขึ้นทีละตัว i: ทุกความกว้างมีแถวที่ยาวพอดีจุดตัดบรรทัด
        a = p.add_freetext_annot(pymupdf.Rect(40, 300 + 10 * k, 400, 308 + 10 * k), "x", fontsize=6); a.set_info(content="แก้คำว่า OCEAN STAR" + "i" * k); a.update()
    im = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 300, 200)); im.clear_with(200)
    d.new_page().insert_image(pymupdf.Rect(40, 40, 540, 400), pixmap=im)       # หน้าภาพล้วน = แถว "ยังไม่ได้อ่าน" ที่ยาวสุด
    w = b.win(size=(1912, 983)); w.load(b.file(d, "BL_SCAN_OOLU1234567_INVOICE_PACKING_LIST_FINAL_REVISED_COPY_2026.pdf")); b.pump(60)
    look(b, w, "OCEAN"); whole("search", w.finder.list)
    w.dock_comments.show(); w._refresh_comments(); b.pump(40); whole("comments", w.cm_list, range(270, 300, 4))
    for t in ("แก้ข้อความ หน้า 1: 'GROSS WEIGHT 1,250.00 KGS' เป็น 'GROSS WEIGHT 1,300.00 KGS'", "หมุนหน้า 1 แล้วบันทึกเป็น PACKING LIST.pdf"):
        w._snapshot(); w._changed(t, rebuild=False, pages=[0])
    w.dock_history.show(); b.pump(40); whole("history", w.hist_list)
    dlg = RecoveryDialog(w, [SimpleNamespace(name="ใบขน PACKING LIST.pdf", when=time.time(), meta={"pages": 3, "path": "C:/Shipping/2026/IMPORT DOCUMENTS/CUSTOMER A/x.pdf"})])
    dlg.show(); b.pump(40); whole("recovery", dlg.list); dlg.deleteLater()
    return not bad and n > 150, f"{n} rows, cut {len(bad)}: {bad[:5]}"


@check("numbers are 0-9 in Thai and English, whatever the Windows region: every number box and progress text; Thai digits typed or pasted become 0-9")
def _(b):
    import re
    from PySide6.QtCore import QEvent, QLocale, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QAbstractSpinBox, QProgressBar, QProgressDialog, QSpinBox
    from . import chrome, dialogs, i18n
    from .image_ui import ImagePanel
    from .printdialog import PrintDialog
    old, lang, bad, n = QLocale(), i18n.LANG, [], 0
    def numbers(name, root):
        nonlocal n
        for x in root.findChildren(QAbstractSpinBox) + root.findChildren(QProgressBar):
            n += 1
            if re.search(r"[^\D0-9]", x.text()):
                bad.append(f"{name}: {x.text()}")
            if isinstance(x, QAbstractSpinBox) and not isinstance(x, (chrome.IntBox, chrome.NumBox)):
                bad.append(f"{name}: {x.text()} does not take Thai digits")
    def put(box, text, paste=False):
        box.selectAll()
        if paste:
            b.qa.clipboard().setText(text); box.lineEdit().paste()
        else:
            for c in text:
                b.qa.sendEvent(box, QKeyEvent(QEvent.KeyPress, 0, Qt.NoModifier, c))
        box.interpretText(); return box.cleanText()
    try:
        QLocale.setDefault(QLocale(QLocale.Persian))                 # เหมือน Windows ที่ Region มีเลขของตัวเอง (ไทย = เลขไทย)
        s = QSpinBox(); s.setValue(12)
        if s.text() == "12":
            bad.append("this test does not simulate the region")
        i18n.LANG = "th"; i18n.install(b.qa)                         # สิ่งที่ main() เรียกก่อนเปิดหน้าต่างแรก
        w = b.win(pages_doc(3)); w.set_mode("comment"); numbers("comment", w); w.set_mode("edittext"); w._edit_bar_idle(); numbers("edit, nothing picked", w)
        w._start_inline(0, w.viewer.paras_on(0)[0]); numbers("edit", w); w.viewer.finish_inline()
        pr = QProgressDialog("x", "y", 0, 100, w); pr.setValue(37)
        for name, x in (("image", ImagePanel()), ("watermark", dialogs.WatermarkDialog(w, 3)), ("header", dialogs.HeaderFooterDialog(w, 3, "x.pdf")), ("images", dialogs.ImagesDialog(w, [])),
                        ("print", PrintDialog(w, w.doc, 0, [])), ("progress", pr)):
            numbers(name, x)
            if name == "header" and (put(x.sp_mx, "๑๐.๕"), x.sp_mx.value()) != ("10.50", 10.5):
                bad.append(f"decimal box: {x.sp_mx.text()}")
            x.deleteLater()
        if (put(w.page_spin, "๓"), put(w.page_spin, "๒", paste=True), put(w.page_spin, "3")) != ("3", "2", "3"):
            bad.append(f"page box: {w.page_spin.text()}")
    finally:
        QLocale.setDefault(old); i18n.LANG = lang
    return not bad and n > 20, f"{n} boxes, wrong: {bad[:6]}"


@check("slow network: closing the window or the program while an update check or download is still waiting never fails, and says nothing")
def _(b):
    import gc
    import threading
    from types import SimpleNamespace
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtNetwork import QLocalServer
    from PySide6.QtWidgets import QMessageBox
    from . import updater
    gate, errs, bad, main, rel = threading.Event(), [], [], b.main, SimpleNamespace(version="99.0.0", page="x")
    def answer(*a, **k):
        gate.wait(20); return rel
    def load(_rel, cb):
        cb("x", 1, 10); gate.wait(20); cb("x", 2, 10); raise RuntimeError("ยกเลิก")
    names = ("latest_release", "download_update", "can_self_update"); keep = [getattr(updater, n) for n in names]
    ask, hook, sys.excepthook = QMessageBox.question, sys.excepthook, lambda *e: errs.append(repr(e[1]))
    updater.latest_release, updater.download_update, updater.can_self_update = answer, load, lambda: True
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
    try:
        with Fakes(b) as fk:
            b.win(pages_doc(1))                                      # หน้าต่างที่ยังเปิดอยู่
            for how in ("check", "download"):
                gate.clear(); w = b.win(pages_doc(2)); del w.check_update
                if how == "check":
                    w.check_update(manual=True)
                else:
                    w.upd_rel = rel; w.start_update(); b.pump(60); w.upd_prog.cancel()
                b.pump(60); w.close(); w.deleteLater(); b.wins.remove(w); main._live_windows(); w = None
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete); gc.collect(); b.pump(60)
                if not main._threads_left(20):
                    bad.append(f"{how}: a running thread was not kept")
                gate.set(); b.until(lambda: not main._threads_left(0) and not main._BG_THREADS); b.pump(60)
                if main._BG_THREADS or fk.seen:
                    bad.append(f"{how}: left {main._BG_THREADS}, said {fk.seen}")
            w = b.win(); [x.close() for x in main._live_windows() if x is not w]
            w.ipc = q = QLocalServer(); q.listen(f"PDFThai-selftest-{os.getpid()}"); w.close()
            if q.isListening():
                bad.append("a closing program still takes files from Explorer")
    finally:
        gate.set(); sys.excepthook, QMessageBox.question = hook, ask
        for n, f in zip(names, keep):
            setattr(updater, n, f)
    return not bad and not errs, str(bad + errs or "check, download, last window")


@check("file tabs: a long name is shortened to fit in bold, so the first and last letters are never cut in half")
def _(b):
    from PySide6.QtGui import QFont, QFontMetricsF
    from PySide6.QtWidgets import QStyle, QStyleOptionTab
    w, bad = b.win(size=(1280, 720)), []
    for name in ("till_ill_1l1l_litti_flit_till_ill_1l1l_litti_flit_1.pdf", "ใบกำกับสินค้าและใบขนสินค้าขาเข้า ธันวาคม 2569 ฉบับแก้ไข.pdf", "A&B.pdf"):
        w.load(b.file(pages_doc(1), name)); b.pump(30)
    t = w.seg_tabs; bold = QFont(t.font()); bold.setBold(True)
    for i in range(t.count()):
        t.setCurrentIndex(i); b.pump(20); o = QStyleOptionTab(); t.initStyleOption(o, i)
        room, need = t.style().subElementRect(QStyle.SE_TabBarTabText, o, t).width(), QFontMetricsF(bold).horizontalAdvance(o.text.replace("&&", "&"))
        if need > room or (i < 2) != ("…" in o.text):
            bad.append(f"{o.text}: {need:.0f} of {room}")
    return not bad, str(bad or "3 names")


def contrast(im, r):
    """ความต่างของตัวหนังสือกับพื้นในภาพที่วาดจริง (1 = มองไม่เห็น, 21 = ดำบนขาว, อ่านสบาย = 4.5 ขึ้นไป)."""
    from collections import Counter
    from PySide6.QtCore import QRect
    k = im.devicePixelRatio(); r = QRect(int(r.x() * k), int(r.y() * k), round(r.width() * k), round(r.height() * k))      # จอ 125 %: จุดในภาพ = จุดบนจอ x 1.25
    def lum(c):
        return sum(k * (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4)
                   for k, v in zip((0.2126, 0.7152, 0.0722), ((c >> 16 & 255) / 255, (c >> 8 & 255) / 255, (c & 255) / 255)))
    n = Counter(im.pixel(x, y) & 0xffffff for y in range(max(r.top(), 0), min(r.bottom() + 1, im.height()))
                for x in range(max(r.left(), 0), min(r.right() + 1, im.width())))
    back = lum(n.most_common(1)[0][0])
    return max((max(lum(c), back) + 0.05) / (min(lum(c), back) + 0.05) for c, k in n.items() if k >= 3)


@check("light and dark theme: every text can be read and every box to tick can be seen (new-version bar, header/footer preview, undone steps, text panel)")
def _(b):
    from types import SimpleNamespace
    from PySide6.QtWidgets import QCheckBox, QLabel, QStyle, QStyleOptionButton
    from .dialogs import HeaderFooterDialog
    C, low, n = b.main.chrome, [], 0
    was = C.THEME
    try:
        for theme in ("light", "dark"):
            C.use(theme, b.qa)
            w = b.win(pages_doc(2), size=(1280, 900))
            w._on_update_found(SimpleNamespace(version="99.0", notes="", page=""), False)
            for k in range(3):
                w._snapshot(); w._changed(f"step {k}", rebuild=False, pages=[0])
            w.undo(); w.undo(); w.dock_history.show(); w.dock_history.raise_(); b.pump(80)
            dlg = HeaderFooterDialog(w, 2, "a.pdf"); dlg.show(); b.pump(60)
            for top in (w, dlg):
                im = top.grab().toImage()
                for x in top.findChildren(QLabel):
                    if x.isVisible() and x.isEnabled() and x.text() and x.window() is top and x.pixmap().isNull():
                        r, n = x.visibleRegion().boundingRect(), n + 1
                        if not r.isEmpty() and (c := contrast(im, r.translated(x.mapTo(top, r.topLeft()) - r.topLeft()))) < 4.5:
                            low.append(f"{theme}: {x.text()[:30]} {c:.1f}")
            w.set_mode("edittext"); b.pump(60); w._start_inline(0, w.viewer.paras_on(0)[0]); b.pump(60); im, ticks = w.grab().toImage(), 0
            for x in w.findChildren(QCheckBox):
                if x.isVisible() and x.isEnabled() and not x.isChecked():
                    o = QStyleOptionButton(); x.initStyleOption(o); r = x.style().subElementRect(QStyle.SE_CheckBoxIndicator, o, x); ticks += 1
                    if (c := contrast(im, r.translated(x.mapTo(w, r.topLeft()) - r.topLeft()))) < 3:
                        low.append(f"{theme}: box to tick at {x.text()[:20]} {c:.1f}")
            if not ticks:
                low.append(f"{theme}: no box to tick was looked at")
            w.viewer.finish_inline(); n += ticks
            L, rows = w.hist_list, []
            for i in range(L.count()):           # จอเตี้ยเห็นไม่ครบทุกขั้นพร้อมกัน: เลื่อนไปดูทีละแถว
                L.scrollToItem(L.item(i)); b.pump(20); rows.append((L.item(i).text(), contrast(L.viewport().grab().toImage(), L.visualItemRect(L.item(i)))))
            low += [f"{theme}: {t[:30]} {c:.1f}" for t, c in rows if c < 4.5]; n += len(rows)
            if sum(t.startswith("↶") for t, _c in rows) != 2:
                low.append(f"{theme}: undone steps not shown {rows}")
            dlg.close(); b.close()
    finally:
        C.use(was, b.qa)
    return not low, str(low or f"{n} texts")


@check("header/footer window keeps its size however long the text; right-click on a bar never offers an empty or a hidden bar")
def _(b):
    from PySide6.QtWidgets import QToolBar
    from .dialogs import HeaderFooterDialog
    w, bad = b.win(pages_doc(2), size=(1280, 720)), []
    dlg = HeaderFooterDialog(w, 2, "a.pdf"); dlg.show(); b.pump(40); size = dlg.size()
    for ed in dlg.eds.values():
        ed.setText("ใบกำกับสินค้าขาเข้า ACME LOGISTICS CO., LTD. " * 3)
    b.pump(60)
    if dlg.size() != size or dlg.minimumSizeHint().width() > size.width():
        bad.append(f"window {size.toTuple()} -> {dlg.size().toTuple()}, minimum {dlg.minimumSizeHint().width()}")
    if dlg.preview.toolTip().count("ACME") != 18 or "ACME" not in dlg.preview.text():
        bad.append(f"full preview not in the tooltip: {dlg.preview.toolTip()[:60]!r}")
    dlg.close()
    offered = [a.text() for a in w.createPopupMenu().actions() if a.isVisible() and a.text()]
    bars = {t.windowTitle() for t in w.findChildren(QToolBar)}
    if bars & set(offered) or "คอมเมนต์" not in offered and "Comment" not in offered and "Comments" not in offered:
        bad.append(f"right-click on a bar offers {offered}")
    return not bad, str(bad or offered)


@check("right panel, note and history: every button, number box, choice and heading shows its whole text, in Thai and in English")
def _(b):
    from PySide6.QtGui import QFontMetricsF
    from PySide6.QtWidgets import QAbstractSpinBox, QCheckBox, QComboBox, QLabel, QLineEdit, QPushButton, QSizePolicy, QStyle, QStyleOptionButton, QStyleOptionComboBox
    from . import i18n
    lang, bad, n = i18n.LANG, [], 0

    def both(t):
        """ข้อความที่แสดงอยู่ และคำแปลอังกฤษ (ป้ายคงที่แปลตอนโปรแกรมเปิดเป็นอังกฤษเท่านั้น)."""
        keep, i18n.LANG = i18n.LANG, "en"
        try:
            return [t, "✓ " + i18n.tr(t[2:]) if t.startswith("✓ ") else i18n.tr(t)]
        finally:
            i18n.LANG = keep

    def whole(name, root):
        nonlocal n
        for x in root.findChildren(QLabel) + root.findChildren(QPushButton) + root.findChildren(QCheckBox) + root.findChildren(QComboBox) + root.findChildren(QAbstractSpinBox):
            if not x.isVisible():
                continue
            st, f = x.style(), x.font()
            if isinstance(x, QLabel):
                if x.wordWrap() or not x.text() or x.text() != x.text().strip() or "StatusLabel" in type(x).__name__:
                    if x.wordWrap() and x.text() and x.heightForWidth(x.width()) > x.height() + 1:
                        bad.append(f"{name}: {x.text()[:40]!r} needs {x.heightForWidth(x.width())} px of height, has {x.height()}")
                    continue
                texts, room = [x.text()], x.contentsRect().width()             # ป้ายกว้างตามข้อความของภาษานั้นเอง
            elif isinstance(x, QComboBox):
                if x.isEditable() or x.count() > 40:
                    continue                                                   # รายชื่อฟอนต์: ชื่อยาวแค่ไหนก็ได้
                o = QStyleOptionComboBox(); x.initStyleOption(o)
                texts, room = [t for i in range(x.count()) for t in both(x.itemText(i))], st.subControlRect(QStyle.CC_ComboBox, o, QStyle.SC_ComboBoxEditField, x).width()
                room -= 18 if not x.itemIcon(0).isNull() else 0
            elif isinstance(x, QAbstractSpinBox):
                le = x.findChild(QLineEdit); f = le.font()
                texts, room = [le.text()] + ([x.prefix() + "999.9" + x.suffix()] if x.maximum() >= 1000 else []), le.width() - 4
            else:
                o = QStyleOptionButton(); x.initStyleOption(o)
                texts = both(x.text()) if x.sizePolicy().horizontalPolicy() == QSizePolicy.Ignored else [x.text()]      # กว้างตายตัว: ต้องพอทั้งสองภาษา
                room = st.subElementRect(QStyle.SE_CheckBoxContents if isinstance(x, QCheckBox) else QStyle.SE_PushButtonContents, o, x).width()
            for t in texts:
                n += 1; need = QFontMetricsF(f).horizontalAdvance(t.replace("&&", "&"))
                if need > room + 1:
                    bad.append(f"{name}: {t!r} needs {need:.0f} px, has {room}")
    try:
        for i18n.LANG in ("th", "en"):
            d = form_doc(); px = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 120), False); px.set_rect(px.irect, (200, 220, 240))
            d[0].insert_image((60, 500, 260, 620), pixmap=px)
            d[0].insert_text((60, 660), "Line alpha here", fontname="arial", fontfile=latin_font(), fontsize=12)
            w = b.win(d, size=(1280, 720)); w._auto_ocr = lambda: None       # ไม่ให้การ์ด OCR/ป้าย "แก้ไขแล้ว" เปลี่ยนข้อความระหว่างวัด
            w.set_mode("edittext"); b.pump(60); w.viewer.select_obj(0, w.viewer.objs_on(0)[0].rect); b.pump(80); whole("image", w)
            w.set_mode("comment"); b.pump(60); whole("text box", w)
            w.set_mode("pointer"); w._ff_open(0, next(x.xref for x in w.doc[0].widgets())); b.pump(60); whole("form", w); w.viewer.finish_inline()
            w._comment_box(0, pymupdf.Rect(100, 300, 300, 340), [], "", note=True); b.pump(60); whole("note", w); w.viewer.finish_inline()
            for title in both("โน้ต — พิมพ์แล้วกด ตกลง (Ctrl+Enter)"):
                ed = b.main.NoteEditor(w.viewer.pages[0], w.viewer.pages[0].disp_rect(pymupdf.Rect(100, 300, 150, 320)), title); b.pump(30); whole("note", ed); ed.close()
            w.set_mode("edittext"); w._start_inline(0, w.viewer.paras_on(0)[0]); b.pump(60); whole("edit", w); w.viewer.finish_inline()
            w.dock_history.show(); w.dock_history.raise_(); b.pump(80); whole("history", w); b.close()
    finally:
        i18n.LANG = lang
    return not bad and n > 100, str(sorted(set(bad))[:8] or f"{n} texts")


def all_checks() -> list:
    """ลงทะเบียนเทสต์จากทุกไฟล์ แล้วคืนรายการ (ที่เดียว: ลืมไฟล์ไหน = ชุดที่แบ่งงานรันไฟล์นั้นซ้ำทุกส่วน หรือไม่รันเลย)."""
    from . import selftest_area, selftest_basic, selftest_box, selftest_cells, selftest_crystal, selftest_draw, selftest_drawn, selftest_fill, selftest_font, selftest_heavy, selftest_keep, selftest_lang, selftest_lessons, selftest_note, selftest_ocr, selftest_odd, selftest_page, selftest_print, selftest_save, selftest_shared, selftest_text, selftest_theme, selftest_thumbs  # noqa: F401
    return CHECKS


def run_all() -> list[tuple[str, bool, str]]:
    all_checks()
    main = sys.modules["__main__"]
    if not hasattr(main, "MainWindow"):
        return [("window checks", True, "skipped (not run from app.py)")]
    import traceback
    from PySide6.QtWidgets import QApplication
    from . import chrome, onscreen
    onscreen.WATCH = False
    qa = QApplication.instance() or QApplication([])
    qa.setStyle("Fusion"); chrome.apply(qa)
    out, keep, keep_local = [], os.environ.get("APPDATA"), os.environ.pop("LOCALAPPDATA", None)      # งานค้างของผู้ใช้จริงต้องไม่ถูกแตะ
    main.MainWindow.startup_checked = True
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        os.environ["APPDATA"] = str(Path(td) / "settings")        # ไม่แตะค่าที่ผู้ใช้ตั้งไว้ในเครื่อง
        try:
            for name, fn in CHECKS:
                b = Box(main, qa, Path(td)); t = time.monotonic()
                kept_file = Path(td) / "settings" / "PDFThai" / "settings.json"; was = kept_file.read_bytes() if kept_file.exists() else None
                try:
                    ok, diag = fn(b)
                except Exception:
                    ok, diag = False, traceback.format_exc()
                try:
                    b.close()
                except Exception:
                    ok, diag = False, f"{diag} | close: {traceback.format_exc()}"
                if was is not None:                  # ค่าที่เทสต์นี้ตั้งไว้ (พับแผงขวา ธีม ฯลฯ) ต้องไม่ไปโผล่ในเทสต์ถัดไป: ผลจะขึ้นกับลำดับ
                    kept_file.write_bytes(was)
                else:
                    kept_file.unlink(missing_ok=True)
                main._CLOSED.clear()             # แท็บที่เทสต์นี้ปิดไว้ ต้องไม่ถูก "เปิดแท็บคืน" ในเทสต์ถัดไป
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
