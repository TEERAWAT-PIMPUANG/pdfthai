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
