"""เทสต์คำสั่งพื้นฐาน: เห็นทั้งหน้า, หน้าแรก/สุดท้าย, ไปหน้าที่, ปิดหลายแท็บ, เปิดแท็บคืน, บันทึกทุกแท็บ (v0.6.85).

ลงทะเบียนกับชุดเดียวกับ core/selftest_gui.py (เรียกจากท้ายไฟล์นั้น). ข้อมูลสมมติเท่านั้น.
"""
from __future__ import annotations

from pathlib import Path

import pymupdf

from .selftest_gui import check, pages_doc
from .selftest_lessons import _answers, _edit, _page_with, _signed


def _sizes(*sizes) -> pymupdf.Document:
    d = pymupdf.open()
    for i, (w, h) in enumerate(sizes):
        d.new_page(width=w, height=h).insert_text((40, 60), f"Page{i + 1}")
    return d


def _whole(v, i) -> bool:
    """หน้า i อยู่ในจอครบทั้งหน้า และไม่เล็กเกินจำเป็น (เต็มสูงหรือเต็มกว้าง)."""
    p, r = v.pages[i], v.viewport(); x, y = p.x() - v.horizontalScrollBar().value(), p.y() - v.verticalScrollBar().value()
    return x >= 0 and y >= 0 and x + p.width() <= r.width() and y + p.height() <= r.height() and (p.height() > r.height() - 60 or p.width() > r.width() - 100)


@check("fit page: every page is seen whole (mixed sizes, turned, window resized, last page); Ctrl+1 = 100%; the zoom list shows what is in use; a tab moved to another window keeps it")
def _(b):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from .i18n import tr
    C, bad = Qt.ControlModifier, []
    w = b.win(_sizes((595, 842), (842, 595), (1700, 2200), (595, 842)), size=(1000, 700)); v = w.viewer      # จอเล็ก: เห็นหลายหน้าพร้อมกัน
    for i in (0, 1):
        w._zoom_to("width"); v.goto(i); b.pump(60); on = v.current; w._zoom_to("page"); b.pump(120)
        if v.current != on or not _whole(v, on):
            bad.append(f"small window: was on page {on + 1}, now {v.current + 1}, whole {_whole(v, on)}")
    b.close(); w = b.win(_sizes((595, 842), (842, 595), (1700, 2200), (595, 842)), size=(1280, 720)); v = w.viewer

    def key(k, m=Qt.NoModifier):
        QTest.keyClick(v.pages[0], k, m); b.pump(120)

    def shown(what, i):
        if v.current != i or not _whole(v, i):
            p, r = v.pages[i], v.viewport(); bad.append(f"{what}: page {v.current + 1}, {p.width()}x{p.height()} at {p.x() - v.horizontalScrollBar().value()},{p.y() - v.verticalScrollBar().value()} in {r.width()}x{r.height()}")
    key(Qt.Key_2, C); shown("Ctrl+2", 0)
    if w.zoom_box.currentText() != tr("เห็นทั้งหน้า") or w.zoom_box.currentIndex() != 1:
        bad.append(f"zoom list: {w.zoom_box.currentText()} / {w.zoom_box.currentIndex()}")
    for i in (1, 2, 3):
        key(Qt.Key_PageDown); shown(f"PgDn to {i + 1}", i)
    w.resize(1100, 600); b.pump(250); shown("smaller window, last page", 3); w.resize(1280, 760); b.pump(250); shown("bigger window, last page", 3)
    w.a_first.trigger(); b.pump(80); w.rotate(90); b.pump(200); shown("turned", 0)
    at = v.verticalScrollBar(); at.setValue(at.value() + 150); b.pump(100); y = at.value(); v.render_visible(); b.pump(100)
    if at.value() != y:
        bad.append("the wheel cannot stop between two pages")
    key(Qt.Key_1, C)
    if v.fit or abs(v.zoom - 96 / 72) > 1e-6 or w.zoom_box.currentText() != "100%" or w.zoom_box.itemText(w.zoom_box.currentIndex()) != "100%":
        bad.append(f"Ctrl+1: {v.fit} {v.zoom:.3f} {w.zoom_box.currentText()}")
    for text, want in (("เห็นทั้งหน้า", "page"), ("abc", "page"), ("nan", "page"), ("กว้างพอดี", "width"), ("80", None)):
        w.zoom_box.setEditText(tr(text)); w._zoom_from_box(); b.pump(60)
        if v.fit != want or want is None and abs(v.zoom - 0.8 * 96 / 72) > 1e-6:
            bad.append(f"typed {text}: {v.fit} {v.zoom:.3f}")
    w.load(b.file(pages_doc(2))); w.viewer.set_zoom("page"); b.pump(80); nw = w.detach_tab(1); b.pump(300)
    if nw is None or nw.viewer.fit != "page":
        bad.append("moved to another window: fit page is lost")
    return not bad, "; ".join(bad) or "all whole"


@check("Home / End go to the first / last page and say so, but text being typed, lists and boxes keep their own Home / End")
def _(b):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    C, N, bad = Qt.ControlModifier, Qt.NoModifier, []
    d = pages_doc(9)
    for i in range(3):
        d[4].add_text_annot((100, 200 + 60 * i), f"note {i}")
    w = b.win(d); v = w.viewer

    def at(what, i, words=None):
        b.pump(100)
        if v.current != i or words is not None and words not in w.state_label.text():
            bad.append(f"{what}: page {v.current + 1}, {w.state_label.text()}")
    for mods in (N, C, Qt.KeypadModifier):
        QTest.keyClick(v.pages[0], Qt.Key_End, mods); at(f"End {mods.value:#x}", 8, "9 / 9"); QTest.keyClick(v.pages[0], Qt.Key_Home, mods); at(f"Home {mods.value:#x}", 0, "1 / 9")
    w.state_label.setText(""); QTest.keyClick(v, Qt.Key_Home); at("Home on the first page is not silent", 0, "1 / 9")
    v.goto(4); w.search.setFocus(); w.search.setText("abc"); QTest.keyClick(w.search, Qt.Key_Home); at("search box", 4)
    if w.search.cursorPosition() != 0:
        bad.append("Home in the search box does not move the caret")
    w.dock_comments.show(); b.pump(100); lists = [x for x in w.dock_comments.findChildren(type(w.thumbs).__mro__[1]) if x.count() >= 3]
    if not lists:
        bad.append("no comment list to test")
    for x in lists:
        x.setFocus(); x.setCurrentRow(0); v.goto(4); b.pump(60); QTest.keyClick(x, Qt.Key_End); b.pump(100)
        if x.currentRow() != x.count() - 1 or v.current != 4:
            bad.append(f"comment list: row {x.currentRow()}, page {v.current + 1}")
    v.goto(2); w.set_mode("edittext"); b.pump(100); w._start_inline(2, v.paras_on(2)[0]); b.pump(100); ed = v.inline.edit; ed.setFocus()
    for k in (Qt.Key_End, Qt.Key_Home, Qt.Key_Home):
        QTest.keyClick(ed, k); at("while typing", 2)
    if not v.inline_active():
        bad.append("Home / End ended the typing")
    v.finish_inline(); w.a_close.trigger(); b.pump(60); QTest.keyClick(w, Qt.Key_End)      # ไม่มีไฟล์เปิด: ต้องไม่พัง
    return not bad, "; ".join(bad) or "ok"


@check("Ctrl+G: type a page number, Enter goes there; a page that does not exist is said in words; Esc and clicking away do not move the page")
def _(b):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtTest import QTest
    C, bad = Qt.ControlModifier, []
    w = b.win(pages_doc(12)); v = w.viewer; box = w.page_spin; sb = v.verticalScrollBar(); w.activateWindow(); b.pump(60); goes = []
    v.current_changed.connect(goes.append)

    def ask(digits, end=None):
        QTest.keyClick(v.pages[0], Qt.Key_G, C); b.pump(60)
        if not box.hasFocus() or box.lineEdit().selectedText() != str(v.current + 1):
            bad.append(f"Ctrl+G: box has focus {box.hasFocus()}, selected {box.lineEdit().selectedText()!r}")
        for ch in digits:                    # แป้นไทยส่ง ๐-๙ มาได้ (QTest.keyClicks รับแต่ตัวอังกฤษ)
            b.qa.sendEvent(box, QKeyEvent(QEvent.KeyPress, ord(ch), Qt.NoModifier, ch))
        QTest.keyClick(box, end) if end else v.setFocus(); b.pump(120)
    ask("7", Qt.Key_Return)
    if v.current != 6 or not v.hasFocus() or "7 / 12" not in w.state_label.text():
        bad.append(f"7: page {v.current + 1}, {w.state_label.text()}")
    ask("๓", Qt.Key_Return)
    if v.current != 2:
        bad.append(f"Thai digit: page {v.current + 1}")
    sb.setValue(sb.value() + 137); b.pump(100); y, page = sb.value(), v.current
    for digits, end, told in (("15", Qt.Key_Return, "12"), ("5", Qt.Key_Escape, None), ("", None, None)):
        w.state_label.setText(""); ask(digits, end)
        if sb.value() != y or v.current != page or box.value() != page + 1 or told and told not in w.state_label.text():
            bad.append(f"{digits!r}: moved {sb.value() - y}, box {box.value()}, {w.state_label.text()}")
    ask("9")                                 # พิมพ์แล้วคลิกที่หน้าเลย = ไปหน้านั้น
    if v.current != 8:
        bad.append(f"typed 9 and clicked away: page {v.current + 1}")
    if box.width() > 130 or box.fontMetrics().horizontalAdvance("12") > box.lineEdit().width():
        bad.append(f"box width {box.width()}")
    return not bad, "; ".join(bad) or "ok"


@check("close all / other tabs: asks about each unsaved file by name, Cancel closes nothing; Ctrl+Shift+T brings a tab back at its page and zoom, and says when it cannot")
def _(b):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QMessageBox
    C, S, bad, said = Qt.ControlModifier, Qt.ShiftModifier, [], []; keep = QMessageBox.question; b.main._CLOSED.clear()
    w = b.win(); w.activateWindow(); files = [Path(b.file(pages_doc(6), f"tab {n}.pdf")) for n in "ABCD"]

    def reply(*answers):
        said.clear(); left = list(answers); QMessageBox.question = staticmethod(lambda *a, **k: (said.append(a[2]), left.pop(0))[1])

    def press(k, m=C | S):
        QTest.keyClick(w, k, m); b.pump(200)
    names = lambda: [st.path.name for st in w._states()]
    try:
        for f in files:
            w.load(str(f))
        w.tabs.setCurrentIndex(1); w.viewer.set_zoom("page"); w.viewer.goto(3)
        for i in (0, 2):
            w.tabs.setCurrentIndex(i); _edit(w, f"EDIT{i}")
        w.tabs.setCurrentIndex(3); before = files[2].read_bytes(); reply(QMessageBox.Save, QMessageBox.Cancel); press(Qt.Key_W)
        if names() != [f.name for f in files] or w.tabs.currentIndex() != 3 or len(said) != 2 or files[0].name not in said[0] or files[2].name not in said[1] or "[" not in w.state_label.text():
            bad.append(f"cancel: {names()}, asked {said}, {w.state_label.text()}")
        if "EDIT0" not in pymupdf.open(files[0])[0].get_text() or files[2].read_bytes() != before or not w.tabs.widget(2).state.dirty:
            bad.append("cancel: answers given before it are not kept")
        reply(QMessageBox.Discard); w.close_tabs(keep=3); b.pump(100)
        if names() != ["tab D.pdf"] or len(said) != 1 or "3" not in w.state_label.text():
            bad.append(f"other tabs: {names()}, asked {len(said)}, {w.state_label.text()}")
        w.close_tabs(keep=0)
        if names() != ["tab D.pdf"] or "[" not in w.state_label.text():
            bad.append("no other tab: not said")
        reply(); press(Qt.Key_W)
        if w.tabs.count() or said:
            bad.append(f"all tabs: {names()}, asked {said}")
        back = []
        for _n in range(3):
            press(Qt.Key_T); back.append((w.path.name if w.path else None, w.viewer.current, w.viewer.fit, "—" in w.state_label.text()))
        if back != [("tab D.pdf", 0, "width", False), ("tab C.pdf", 0, "width", True), ("tab B.pdf", 3, "page", False)] or "EDIT2" in w.tabs.widget(1).state.doc[0].get_text():
            bad.append(f"back: {back}")
        files[0].unlink(); press(Qt.Key_T); gone = w.state_label.text(); press(Qt.Key_T); none = w.state_label.text()
        if len(names()) != 3 or "tab A.pdf" not in gone or gone == none or "[" not in none:
            bad.append(f"file is gone: {gone!r}, nothing left: {none!r}")
        w.close_tab(0); w.load(str(files[3])); w.viewer.goto(4); press(Qt.Key_T)      # เปิดเองไปแล้ว: ไม่เปิดซ้ำ ไม่พาไปหน้าอื่น
        if sorted(names()) != ["tab B.pdf", "tab C.pdf", "tab D.pdf"] or w.viewer.current != 4:
            bad.append(f"already open again: {names()}, page {w.viewer.current + 1}")
        for _n in range(2):
            w.close_tab(0)
        for st in w._states():
            st.dirty = False
    finally:
        QMessageBox.question = keep; b.main._CLOSED.clear()
    return not bad, "; ".join(bad) or "ok"


@check("Save all tabs: text still being typed is saved too; a file changed by someone else, a signed one and one without a name are asked about on their own tab; a file that cannot be saved is named")
def _(b):
    import errno
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    from . import safefile as SF
    bad, said, warned = [], [], []; keep = QMessageBox.warning, QFileDialog.getSaveFileName, SF.os.replace; words = lambda f: " ".join(pymupdf.open(f)[0].get_text().split())
    one, two, theirs, locked = (Path(_page_with(b, f"{n}.pdf", n.upper())) for n in ("one", "two", "theirs", "locked"))
    signed = b.dir / "signed all.pdf"; signed.write_bytes(_signed(Path(_page_with(b, "plain all.pdf", "SIGNED")).read_bytes())); new = b.dir / "named.pdf"; w = b.win()
    try:
        QMessageBox.warning = staticmethod(lambda *a, **k: warned.append(a[2])); QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(new), ""))
        for f in (one, two, theirs, locked, signed):
            w.load(str(f))
        w.save_all()
        if "[" not in w.state_label.text() or said or warned:
            bad.append(f"nothing changed: {w.state_label.text()}")
        for i in (0, 2, 3, 4):
            w.tabs.setCurrentIndex(i); _edit(w, "MINE")
        w.load(str(_page_with(b, "x.pdf", "NONAME"))); w.path = None; _edit(w, "MINE")
        theirs.write_bytes(Path(_page_with(b, "other.pdf", "COLLEAGUE")).read_bytes()); was = signed.read_bytes()
        w.tabs.setCurrentIndex(1); w.set_mode("edittext"); b.pump(60); w._start_inline(0, w.viewer.paras_on(0)[0]); w.viewer.inline.edit.insertPlainText("TYPED "); b.pump(60)

        def put(a, z, *r, **k):
            if Path(z) == locked:
                raise PermissionError(errno.EACCES, "x")
            return keep[2](a, z, *r, **k)
        SF.os.replace = put; _answers(w, said, "ยกเลิก"); w.save_all(); b.pump(100); SF.os.replace = keep[2]
        got = {st.path.name: st.dirty for st in w._states()}; told = w.state_label.text()
        if got != {"one.pdf": False, "two.pdf": False, "theirs.pdf": True, "locked.pdf": True, "signed all.pdf": True, "named.pdf": False}:
            bad.append(f"unsaved after: {got}")
        if "MINE" not in words(one) or "TYPED" not in words(two) or words(theirs) != "COLLEAGUE" or "MINE" in words(locked) or signed.read_bytes() != was or "MINE" not in words(new):
            bad.append("files: " + " | ".join(words(f) for f in (one, two, theirs, locked, new)))
        if len(said) != 2 or len(warned) != 1 or "locked.pdf" not in warned[0] or w.tabs.currentIndex() != 1 or any(n not in told for n in ("[", "theirs.pdf", "locked.pdf", "signed all.pdf")):
            bad.append(f"asked {len(said)}, warned {warned}, tab {w.tabs.currentIndex()}, {told}")
        w.save_all(); left = [st.path.name for st in w._states() if st.dirty]      # เปิดใช้ได้แล้ว: รอบสองบันทึกได้
        if left != ["theirs.pdf", "signed all.pdf"] or "MINE" not in words(locked):
            bad.append(f"second time: {left}")
        for st in w._states():
            st.dirty = False
    finally:
        QMessageBox.warning, QFileDialog.getSaveFileName, SF.os.replace = keep
    return not bad, "; ".join(bad) or "ok"


@check("All tools: a command that has its button somewhere else is found by typing its name (zoom, go to page, save all, reopen tab), runs with Enter, and is not in the way when nothing is typed")
def _(b):
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QAction
    from PySide6.QtTest import QTest
    from . import i18n
    old, bad, n = i18n.LANG, [], 0
    try:
        for lang, typed in (("th", (("ไปหน้า", "a_goto"), ("เห็นทั้งหน้า", "a_fit_page"), ("บันทึกทุก", "a_saveall"), ("เพิ่งปิด", "a_reopen"), ("พอดี", "a_fit"), ("ctrl+1", "a_actual"), ("ซูม", "a_zin"))),
                            ("en", (("go to", "a_goto"), ("fit page", "a_fit_page"), ("save all", "a_saveall"), ("reopen", "a_reopen"), ("zoom in", "a_zin"), ("first", "a_first")))):
            i18n.LANG = lang; w = b.win(pages_doc(3), size=(1280, 720)); t = w.all_tools; t.area = QRect(0, 0, 1280, 720); t.popup(w.all_btn); b.pump(80); size = t.size(); (card, _lab, rows), = t.more
            if card.isVisible() or any(r.isVisible() for r in rows):
                bad.append(f"{lang}: shown before anything is typed")
            for text, want in typed:
                t.find.setText(text); b.pump(30); f = t._first
                if f is None or f.action_ is not getattr(w, want) or not f.isVisible() or t.size() != size or f.fontMetrics().horizontalAdvance(f.label) > f.width() - f._side():
                    bad.append(f"{lang} {text!r}: {f and f.label}, visible {f and f.isVisible()}")
                n += 1
            t.find.setText(i18n.tr("แท็บ") if lang == "th" else "tab"); b.pump(30); names = [r.label for r in rows if r.isVisible()]
            if not 4 <= len(names) <= 6 or any("แท็บ" not in x and "tab" not in x.lower() for x in names):
                bad.append(f"{lang}: 'tab' also finds {names}")
            for z in ("width", "page", 6.0):                  # ชื่อในช่องซูมต้องเห็นครบทุกตัว
                w._zoom_to(z); e = w.zoom_box.lineEdit(); m = e.textMargins()
                if e.fontMetrics().horizontalAdvance(e.text()) > e.width() - m.left() - m.right() - 4:
                    bad.append(f"{lang}: zoom box cuts {e.text()!r}: {e.fontMetrics().horizontalAdvance(e.text())} in {e.width()}")
            t.find.setText("goto-nothing"); b.pump(30)
            if not t.none.isVisible() or card.isVisible():
                bad.append(f"{lang}: no hit is not said")
            t.find.setText(i18n.tr("เห็นทั้งหน้า")); QTest.keyClick(t.find, Qt.Key_Return); b.pump(120)
            if t.isVisible() or w.viewer.fit != "page":
                bad.append(f"{lang}: Enter did not run it: {w.viewer.fit}")
            found = {id(x.action_) for x in t._items()} | {id(w.a_all)}
            miss = [a.text() for a in w.findChildren(QAction) if a.shortcuts() and id(a) not in found]
            if miss:
                bad.append(f"{lang}: has a shortcut but cannot be found: {miss}")
            b.close()
    finally:
        i18n.LANG = old
    return not bad, "; ".join(bad) or f"{n} searches"


def _photo(cs, word="SAMPLE") -> bytes:
    """รูปไล่เฉด + ตัวหนังสือ (330 dpi เมื่อวางใน _pictures) เป็น JPEG สีแบบ cs."""
    d = pymupdf.open(); p = d.new_page(width=300, height=200)
    for i in range(30):
        p.draw_rect((i * 10, 0, i * 10 + 10, 120), color=None, fill=(i / 30, .5 if cs.n > 1 else i / 30, 1 - i / 30 if cs.n > 1 else i / 30))
    p.insert_text((20, 170), f"{word} 12,345.00", fontsize=30)
    return p.get_pixmap(dpi=330, colorspace=cs, alpha=False).tobytes("jpeg", jpg_quality=95)


def _pictures(pages=8) -> pymupdf.Document:
    """หน้าละชนิดสี: เทา, CMYK, RGB, เทาแบบ CalGray, ขาวดำล้วน แล้วต่อด้วยหน้าที่ใช้โลโก้รูปเดียวกันทุกหน้า."""
    d = pymupdf.open(); box = (20, 30, 320, 230)
    d.update_object(d.get_new_xref(), "<</Junk true>>")               # ทิ้งแล้วเลขวัตถุทั้งไฟล์เลื่อน (กฎข้อ 10)
    for cs, word in ((pymupdf.csGRAY, "GRAY"), (pymupdf.csCMYK, "CMYK"), (pymupdf.csRGB, "RGB"), (pymupdf.csGRAY, "CAL")):
        p = d.new_page(width=340, height=240); p.insert_text((20, 20), "Caption text"); x = p.insert_image(box, stream=_photo(cs, word))
    d.xref_set_key(x, "ColorSpace", "[/CalGray <</WhitePoint[0.95 1 1.09]/Gamma 1.8>>]")
    p = d.new_page(width=340, height=240); x = p.insert_image(box, pixmap=pymupdf.Pixmap(pymupdf.csGRAY, (0, 0, 8, 8), False), keep_proportion=False)
    for k, v in (("Width", "1275"), ("Height", "850"), ("BitsPerComponent", "1"), ("ColorSpace", "/DeviceGray")):
        d.xref_set_key(x, k, v)
    q = pymupdf.open().new_page(width=300, height=200)
    for i in range(16):
        q.insert_text((10, 14 + 12 * i), f"Item {i * 7919 % 9973} small print {i ** 7 * 31 % 10 ** 9} of a scan {i ** 5 % 99991}", fontsize=9, morph=(pymupdf.Point(0, 0), pymupdf.Matrix(1.3)))        # เอียงนิดหน่อยแบบสแกนจริง
    m = q.get_pixmap(matrix=pymupdf.Matrix(4.25, 4.25), colorspace=pymupdf.csGRAY).samples
    d.update_stream(x, bytes(sum((m[y * 1275 + k + j] > 128) << (7 - j) for j in range(8) if k + j < 1275) for y in range(850) for k in range(0, 1275, 8)))
    logo = _photo(pymupdf.csRGB, "LOGO")
    for i in range(pages - 5):
        d.new_page(width=340, height=240).insert_image(box, stream=logo)
    return pymupdf.open("pdf", d.tobytes(deflate=True))


@check("reduce file size: gray, CMYK, colour, 1-bit and shared pictures (logo on every page) look the same and are never below the chosen dpi, in the saved file; a picture that went wrong stays as it was; a page that changed anyway = cancelled, and said")
def _(b):
    from PySide6.QtWidgets import QInputDialog
    from . import shrink as K
    from .selftest_gui import Fakes
    bad, orig, seen = [], _pictures(), []; N = range(orig.page_count); before = len(orig.tobytes())
    off = lambda doc: [K.worst(orig[i], doc[i]) for i in N]
    with Fakes(b) as fk:
        for level, (dpi, most) in enumerate(((150, .35), (96, .2), (220, .7))):
            QInputDialog.getItem = staticmethod(lambda p, t, l, items, *a, **k: (items[level], True))
            w = b.win(_pictures()); was = [q.get_text() for q in w.doc]; mark = {1: [pymupdf.Rect(1, 2, 3, 4)]}; w.viewer.ocr_review = dict(mark); w.compress()
            if w.viewer.ocr_review != mark:
                bad.append(f"level {level}: [Check] marks lost")
            if not w.dirty or len(w.history) != 1:
                bad.append(f"level {level}: nothing done: {w.state_label.text()!r}"); continue
            f = fk.out(); w._write(f)
            with pymupdf.open(f) as new:
                d, size = off(new), len(new.tobytes()); seen.append(max(d))
                if max(d) > K.LIMIT or max(off(w.doc)) > K.LIMIT or [q.get_text() for q in new] != was:
                    bad.append(f"level {level}: pages look different {d}")
                at = [new[i].get_images()[0][2] / 300 * 72 for i in N]                     # วัดเอง: รูปกว้าง 300 pt ทุกหน้า
                if any(abs(at[i] - (306 if i == 4 else dpi)) > 1 for i in N) or len({new[i].get_images()[0][0] for i in N}) != 6:
                    bad.append(f"level {level}: resolution {[round(v) for v in at]}, wanted {dpi}")
                kinds = [new[i].get_images()[0][5] for i in N]
                if kinds != [orig[i].get_images()[0][5] for i in N]:
                    bad.append(f"level {level}: colour kinds changed {kinds}")
                x = new[4].get_images()[0][0]
                if pymupdf.Pixmap(new, x).samples != pymupdf.Pixmap(orig, orig[4].get_images()[0][0]).samples or "CCITT" not in new.xref_get_key(x, "Filter")[1]:
                    bad.append(f"level {level}: the 1-bit picture lost detail or was not packed")
            if size > before * most or "คงรูปเดิม" in w.logbox.toPlainText():
                bad.append(f"level {level}: {before} -> {size}, log {w.logbox.toPlainText()[-120:]!r}")
            w.undo()
            if any(off(w.doc)):
                bad.append(f"level {level}: undo did not give the file back")
            b.close()
        QInputDialog.getItem = staticmethod(lambda p, t, l, items, *a, **k: (items[0], True))
        write, subset = K._write, pymupdf.Document.subset_fonts

        def wrong(doc, x, data, keys):          # ทำเสียแบบไลบรารี 2.2: เนื้อรูป 3 ช่องสี ป้ายเดิม
            if "Width" in keys and pymupdf.Pixmap(data).n == 1:
                data = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.Pixmap(data)).tobytes("jpeg")
            write(doc, x, data, keys)

        def also_text(doc, *a, **k):            # เสียที่ไม่ใช่รูป: คืนรูปแล้วก็ยังไม่เหมือน
            doc[2].draw_rect((20, 5, 200, 25), fill=(0, 0, 0))
        try:
            K._write = wrong; w = b.win(_pictures()); w.compress(); f = fk.out(); w._write(f)
            with pymupdf.open(f) as new:
                d, same = off(new), [new.xref_stream_raw(new[i].get_images()[0][0]) == orig.xref_stream_raw(orig[i].get_images()[0][0]) for i in N]
            if max(d) > K.LIMIT or not same[0] or not same[3] or any(same[k] for k in (1, 2, 5)) or "คงรูปเดิมไว้ 2 หน้า" not in w.logbox.toPlainText():
                bad.append(f"damaged pictures got through: {d} {same}")
            b.close(); K._write = write; pymupdf.Document.subset_fonts = also_text; w = b.win(_pictures()); fk.seen.clear(); w.compress()
            if w.history or w.dirty or any(off(w.doc)) or not fk.seen or "หน้า 3 หน้าตาเปลี่ยนไป" not in fk.seen[-1]:
                bad.append(f"a changed page is not cancelled: {len(w.history)} steps, said {fk.seen[-1:]}")
        finally:
            K._write, pymupdf.Document.subset_fonts = write, subset
    return not bad, "; ".join(bad) or f"6 kinds of pictures x 3 levels, difference {seen}"


@check("reduce file size: what it cannot redo exactly is left alone (masks, spot colours, colour key), palettes and pictures with transparency still look the same, a picture used in two sizes is made for the bigger one")
def _(b):
    from . import shrink as K
    bad = []; flat = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.Pixmap(_photo(pymupdf.csGRAY)))
    gray = pymupdf.Pixmap(pymupdf.csGRAY, flat); rgb = pymupdf.Pixmap(_photo(pymupdf.csRGB)); n = gray.width * gray.height
    clear = pymupdf.Pixmap(rgb); clear = pymupdf.Pixmap(clear, 1); clear.set_alpha(gray.samples)
    pal = "[/Indexed /DeviceRGB 255 <" + "".join(f"{i:02x}{255 - i:02x}80" for i in range(256)) + ">]"

    def one(pix, **keys):
        d = pymupdf.open(); p = d.new_page(width=340, height=240); p.draw_rect((0, 0, 340, 120), fill=(1, .9, .3)); x = p.insert_image((20, 30, 320, 230), pixmap=pix)
        for k, v in keys.items():
            d.xref_set_key(x, k, v.replace("SPOT", "<</FunctionType 2/Domain[0 1]/C0[0 0 0 0]/C1[0 1 1 0]/N 1>>"))
        return pymupdf.open("pdf", d.tobytes(deflate=True))
    cases = {"transparent": (one(clear), True), "palette": (one(gray, ColorSpace=pal), True), "turned black/white": (one(gray, Decode="[1 0]"), True),
             "spot colour": (one(gray, ColorSpace="[/Separation /Spot /DeviceCMYK SPOT]"), False), "colour key": (one(rgb, Mask="[0 60 0 255 0 255]"), False),
             "palette with a colour key": (one(gray, ColorSpace=pal, Mask="[0 60]"), False)}
    d = one(gray); x = d[0].get_images()[0][0]; d.update_stream(x, bytes(k * 29 & 255 for k in range(n // 8 + gray.height)))
    for k, v in (("ImageMask", "true"), ("BitsPerComponent", "1"), ("ColorSpace", "null")):
        d.xref_set_key(x, k, v)
    cases["stencil"] = (pymupdf.open("pdf", d.tobytes(deflate=True)), False)
    d = pymupdf.open()
    for box in ((20, 30, 95, 80), (20, 30, 320, 230), (20, 30, 95, 80)):
        d.new_page(width=340, height=240).insert_image(box, stream=_photo(pymupdf.csRGB))
    cases["two sizes"] = (d, True)
    d = pymupdf.open(); q = d.new_page(width=340, height=480)                  # สองรูปขนาดจุดเท่ากันในหน้าเดียว วางใหญ่-เล็กต่างกัน
    q.insert_image((20, 30, 320, 230), stream=_photo(pymupdf.csRGB)); q.insert_image((20, 250, 95, 300), stream=_photo(pymupdf.csRGB, "OTHER"))
    e = pymupdf.open("pdf", d.tobytes()); K.shrink(e, 150, 75); at = sorted(im[2] for im in e[0].get_images())
    if at != [156, 625]:
        bad.append(f"two pictures of the same size on one page: {at} wide")
    for name, (d, smaller) in cases.items():
        e = pymupdf.open("pdf", d.tobytes()); raw = lambda t: [t.xref_stream_raw(q.get_images()[0][0]) for q in t]; was = raw(d); _size, kept = K.shrink(e, 150, 75)
        e = pymupdf.open("pdf", e.tobytes()); off = max(K.worst(d[i], e[i]) for i in range(d.page_count)); at = {round(im[2] / 300 * 72) for q in e for im in q.get_images()}      # จุดที่ใหญ่ที่สุดกว้าง 300 pt
        if off > K.LIMIT or kept or (raw(e) != was) != smaller or smaller and at != {150}:
            bad.append(f"{name}: difference {off}, kept {kept}, changed {raw(e) != was}, dpi {at}")
    return not bad, "; ".join(bad) or ", ".join(cases)


@check("a file whose gray / CMYK pictures an older version damaged: readable again when opened (also with a password), said in words, kept by Save; good and signed files are left alone")
def _(b):
    from . import shrink as K
    from .repair import open_pdf
    from .selftest_gui import Fakes
    bad, orig = [], _pictures()

    def damaged() -> pymupdf.Document:
        d = _pictures()
        for i in (0, 1):                        # หน้าเทา: ป้าย ICC 1 ช่อง, หน้า CMYK: ป้าย 4 ช่อง — เนื้อรูปเป็น 3 ช่อง
            x = d[i].get_images(full=True)[0][0]
            d.update_stream(x, pymupdf.Pixmap(pymupdf.csRGB, pymupdf.Pixmap(d, x)).tobytes("jpeg"), compress=0); d.xref_set_key(x, "Filter", "/DCTDecode")
            if i == 0:
                n = d.get_new_xref(); d.update_object(n, "<</N 1>>"); d.update_stream(n, b"not a profile"); d.xref_set_key(x, "ColorSpace", f"[/ICCBased {n} 0 R]")
        return d
    off = lambda doc: [K.worst(orig[i], doc[i]) for i in range(orig.page_count)]
    data = damaged().tobytes(); start = off(pymupdf.open("pdf", data))
    if min(start[:2]) < 25 or max(start[2:]):
        bad.append(f"the made-up damage is not like the real one: {start}")
    with Fakes(b) as fk:
        p = b.dir / "damaged.pdf"; p.write_bytes(data); w = b.win(pages_doc(1)); w.load(str(p)); said = w.state_label.text()
        if max(off(w.doc)) > 10 or not w.dirty or "กู้รูปแล้ว" not in said or "2" not in said:
            bad.append(f"open: {off(w.doc)} dirty {w.dirty} {said!r}")
        f = fk.out(); w._write(f)
        r = open_pdf(f)
        if max(off(r.doc)) > 10 or r.healed:
            bad.append(f"saved: {off(r.doc)}, healed again {r.healed}")
        p = b.dir / "locked.pdf"; damaged().save(str(p), encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="abc", owner_pw="xyz")
        fk.pw = ["abc"]; w.load(str(p))
        if w.doc.page_count != 8 or max(off(w.doc)) > 10 or not w.dirty:
            bad.append(f"password: {w.doc.page_count} pages, {off(w.doc) if w.doc.page_count == 8 else ''}")
        for name, blob, keep in (("good", orig.tobytes(), True), ("signed", _signed(data), False)):
            p = b.dir / f"{name}.pdf"; p.write_bytes(blob); r = open_pdf(str(p))
            if r.healed or (any(off(r.doc)) if keep else r.doc.is_dirty):
                bad.append(f"{name} file touched: {r.healed}")
            w.load(str(p))
            if w.dirty or "กู้รูปแล้ว" in w.state_label.text():
                bad.append(f"{name}: {w.state_label.text()!r}")
    return not bad, "; ".join(bad) or f"damage {start[:2]} gone"


@check("comments: the frame of every kind is what is drawn on the page, border included, also on a turned and cropped page; no warnings from the library")
def _(b):
    import warnings
    bad, n = [], 0
    for turn in (0, 90):
        d = pymupdf.open(); p = d.new_page(); R = pymupdf.Rect
        if turn:
            p.set_cropbox(R(20, 30, 560, 800)); p.set_rotation(turn)
        p.add_highlight_annot(R(72, 88, 200, 104)); s = p.add_rect_annot(R(100, 400, 200, 450)); s.set_border(width=6); s.update()
        o = p.add_circle_annot(R(220, 400, 300, 450)); o.set_border(width=6); o.update(); p.add_line_annot((100, 500), (200, 520)); p.add_ink_annot([[(300, 500), (330, 540), (360, 500)]])
        d = pymupdf.open("pdf", d.tobytes()); p = d[0]
        with warnings.catch_warnings(record=True) as got:
            warnings.simplefilter("always"); boxes = [(a.type[1], R(a.rect), a.xref) for a in p.annots()]
        if got:
            bad.append(f"warned: {str(got[0].message)[:80]}")
        for kind, box, x in boxes:
            n += 1; seen = box * p.rotation_matrix; pix = p.get_pixmap(dpi=72, clip=None); one = pymupdf.open("pdf", d.tobytes())
            for a in [a.xref for a in one[0].annots()]:
                if a != x:
                    one[0].delete_annot(next(k for k in one[0].annots() if k.xref == a))
            pix = one[0].get_pixmap(dpi=72, colorspace=pymupdf.csGRAY); w, h, m = pix.width, pix.height, pix.samples
            ink = [(i % w, i // w) for i, v in enumerate(m) if v < 250]; xs, ys = [i for i, _ in ink], [j for _, j in ink]
            real = R(min(xs), min(ys), max(xs) + 1, max(ys) + 1)
            if any(not -1.5 <= out <= 7 for out in (real.x0 - seen.x0, real.y0 - seen.y0, seen.x1 - real.x1, seen.y1 - real.y1)):
                bad.append(f"{turn} {kind}: frame {[round(v) for v in seen]}, drawn {[round(v) for v in real]}")
    return not bad, "; ".join(bad) or f"{n} comments"
