"""เทสต์ 'บันทึกเป็นอีกไฟล์' (F12): งานที่แก้อยู่ในไฟล์ใหม่ ต้นฉบับกลับมาเปิดคู่กันโดยไม่ถูกแก้ และชื่อไฟล์ที่ถามผู้ใช้.
ลงทะเบียนกับชุดเดียวกับ core/selftest_gui.py. ข้อมูลสมมติเท่านั้น."""
from __future__ import annotations

import errno
from pathlib import Path

import pymupdf

from . import single
from .selftest_gui import check, field, form_doc, pages_doc, start_typing, texts, typed_doc, without
from .selftest_lessons import _answers, _edit, _page_with, _signed


class _Desk:
    """แทนหน้าต่างของ Windows: ชื่อไฟล์ที่ผู้ใช้จะตั้ง (None = ยกเลิก), กล่องเตือนที่ขึ้น, รหัสผ่านที่จะพิมพ์."""

    def __init__(self, b):
        self.b, self.name, self.said, self.offered, self.yes, self.pw, self.asked = b, None, [], [], True, None, 0

    def __enter__(self):
        from PySide6.QtWidgets import QFileDialog, QMessageBox
        Q = QMessageBox; self.keep = [(QFileDialog, "getSaveFileName", QFileDialog.getSaveFileName), (self.b.main, "ask_password", self.b.main.ask_password)] \
            + [(Q, n, getattr(Q, n)) for n in ("critical", "warning", "question", "about")]

        def pick(_w, _title, default, *_a, **_k):
            self.offered.append(default); return str(self.name or ""), ""

        def password(_w, doc, _name):
            self.asked += 1; return self.pw if self.pw is not None and doc.authenticate(self.pw) else None
        QFileDialog.getSaveFileName = staticmethod(pick); self.b.main.ask_password = password
        for n in ("critical", "warning", "about"):
            setattr(Q, n, staticmethod(lambda *a, **k: self.said.append(a[2])))
        Q.question = staticmethod(lambda *a, **k: (self.said.append(a[2]), Q.Yes if self.yes else Q.No)[1])
        return self

    def __exit__(self, *_e):
        for o, n, f in self.keep:
            setattr(o, n, f)


def _words(f, pw="") -> str:
    d = pymupdf.open("pdf", Path(f).read_bytes())
    if pw:
        d.authenticate(pw)
    return " ".join(" ".join(p.get_text().split()) for p in d)


def _names(w) -> list:
    return [st.path.name if st.path else None for st in w._states()]


def _f12(b, w):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    w.activateWindow(); QTest.keyClick(w, Qt.Key_F12); b.pump(200)


@check("save as another file (F12): the edits go to the new file, the original comes back unedited in its place at the same page, zoom and spot; both stay apart, undo works in the new one")
def _(b):
    from .i18n import tr
    bad = []; w = b.win(); d = form_doc()
    for n in range(4):
        d.new_page().insert_text((72, 100), f"LINE {n}")
    left, src, right = (Path(b.file(x, f"{n}.pdf")) for x, n in ((pages_doc(1), "left"), (d, "blank form"), (pages_doc(1), "right"))); was = src.read_bytes()
    out = b.dir / "done"; out.mkdir()
    with _Desk(b) as k:
        for f in (left, src, right):
            w.load(str(f))
        w.tabs.setCurrentIndex(1); w.viewer.set_zoom(1.7); v = w.viewer; b.pump(80)
        for page, x in ((0, "FILLED"), (3, "TYPED")):
            w._snapshot(); w.doc[page].insert_text((72, 400), x); w._changed("t", rebuild=False, pages=[page])
        w._snapshot(); p0 = w.doc[0]; f = next(x for x in p0.widgets() if x.field_name == "f2"); f.field_value = "CARGO"; f.update(); w._changed("t", rebuild=False, pages=[0])
        v.goto(3); bar = v.verticalScrollBar(); bar.setValue(bar.value() + 137); b.pump(80); spot, page = bar.value(), v.current
        k.name = out / "first.pdf"; _f12(b, w)
        mine, new = w.tabs.widget(1).state, w.tabs.widget(2).state
        if _names(w) != ["left.pdf", "blank form.pdf", "first.pdf", "right.pdf"] or w.tabs.currentIndex() != 1 or [w.seg_tabs.tabText(i) for i in range(4)] != _names(w) or w.seg_tabs.currentIndex() != 1:
            bad.append(f"tabs {_names(w)}, on top {[w.seg_tabs.tabText(i) for i in range(4)]}, here {w.tabs.currentIndex()}")
        if src.read_bytes() != was or k.said:
            bad.append(f"the original file was written, or a box came up: {k.said}")
        if "FILLED" in "".join(texts(mine.doc)) or "TYPED" in "".join(texts(mine.doc)) or field(mine.doc, "f2")[0] or mine.dirty or mine.history or mine.redo:
            bad.append(f"the original is not clean: {texts(mine.doc)}, {field(mine.doc, 'f2')[0]!r}, dirty {mine.dirty}, {len(mine.history)} steps")
        saved = pymupdf.open("pdf", (out / "first.pdf").read_bytes())
        if "FILLED" not in saved[0].get_text() or "TYPED" not in saved[3].get_text() or field(saved, "f2")[0] != "CARGO" or new.dirty or len(new.history) != 3 or field(new.doc, "f2")[0] != "CARGO":
            bad.append(f"new file: {texts(saved)}, {field(saved, 'f2')[0]!r}, dirty {new.dirty}, {len(new.history)} steps")
        v = w.viewer; b.pump(80)
        if (v.current, v.zoom, w.page_spin.value()) != (page, 1.7, page + 1) or abs(v.verticalScrollBar().value() - spot) > 2:
            bad.append(f"looks at page {v.current + 1} ({page + 1}), zoom {v.zoom}, {v.verticalScrollBar().value()} ({spot})")
        told = w.state_label.text()
        if not told.startswith(tr("[บันทึกแล้ว]")) or "first.pdf" not in told or "blank form.pdf" not in told or tr("แท็บนี้คือ blank form.pdf ที่ยังไม่ถูกแก้") not in told:
            bad.append(f"told {told!r}")
        # ใบต่อไป: แก้ต้นฉบับอีกครั้ง ไฟล์แรกต้องไม่เปลี่ยน, เสนอโฟลเดอร์เดิมและชื่อที่ยังว่าง
        (out / "blank form_2.pdf").write_bytes(b"x"); _edit(w, "SECOND"); first = (out / "first.pdf").read_bytes(); k.name = out / "second.pdf"; _f12(b, w)
        if [Path(p).parts[-2:] for p in k.offered] != [(src.parent.name, "blank form_2.pdf"), ("done", "blank form_3.pdf")]:
            bad.append(f"offered {k.offered}")
        if _names(w) != ["left.pdf", "blank form.pdf", "second.pdf", "first.pdf", "right.pdf"] or (out / "first.pdf").read_bytes() != first or "SECOND" not in _words(out / "second.pdf") \
                or "FILLED" in _words(out / "second.pdf") or "SECOND" in "".join(texts(w.doc)) or w.dirty or src.read_bytes() != was:
            bad.append(f"second time: {_names(w)}, {_words(out / 'second.pdf')[:60]}")
        w.tabs.setCurrentWidget(new.viewer); b.pump(60)
        for _n in range(3):
            w.undo(); b.pump(60)
        if "FILLED" in "".join(texts(w.doc)) or field(w.doc, "f2")[0] or not w.dirty or w.path.name != "first.pdf":
            bad.append("undo in the new file")
        w.redo(); w.redo(); w.redo(); w.save()
        if _words(out / "first.pdf") != " ".join(" ".join(t.split()) for t in texts(saved)) or src.read_bytes() != was:
            bad.append("redo and save in the new file")
        w.tabs.setCurrentWidget(mine.viewer) if w.tabs.indexOf(mine.viewer) >= 0 else None
        for st in w._states():
            st.dirty = False
    return not bad, "; ".join(bad)[:900] or "ok"


@check("save as another file: cancel, the original's own name (also by its second address), a file open elsewhere or a failed save change nothing; text still being typed goes along")
def _(b):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from . import safefile as SF
    bad = []; src = Path(_page_with(b, "org.pdf", "ORIG")); was = src.read_bytes(); other = Path(_page_with(b, "other.pdf", "OTHER")); keep = SF.os.replace, SF.os.path.samefile
    with _Desk(b) as k:
        w = b.win(); w.load(str(src)); w2 = b.win(); w2.load(str(other)); _edit(w, "MINE"); new = b.dir / "new.pdf"

        def same(what, boxes):
            if src.read_bytes() != was or not w.dirty or _names(w) != ["org.pdf"] or "MINE" not in texts(w.doc)[0] or len(w.history) != 1 or len(k.said) != boxes or new.exists():
                bad.append(f"{what}: {_names(w)}, dirty {w.dirty}, {len(w.history)} steps, boxes {k.said}")
            k.said.clear()
        _f12(b, w); same("cancel", 0)
        k.name = src; _f12(b, w); same("own name", 1)
        k.name = b.dir / "drive" / "org.pdf"; k.name.parent.mkdir()
        try:
            SF.os.path.samefile = lambda x, y: {Path(x), Path(y)} == {k.name, src}
            _f12(b, w); same("own name, mapped drive", 1); w.save_as()
            if w.path != src or w.dirty or k.name.exists() or "MINE" not in _words(src):
                bad.append(f"save as, mapped drive: {w.path}, dirty {w.dirty}")
        finally:
            SF.os.path.samefile = keep[1]
        src.write_bytes(was); w.close_tab(0); w.load(str(src)); _edit(w, "MINE"); k.said.clear()
        k.name = other; _f12(b, w); same("open in another window", 1)
        if _words(other) != "OTHER":
            bad.append("the other file was written")
        k.name = new

        def full(*_a, **_k):
            raise OSError(errno.ENOSPC, "x")
        SF.os.replace = full
        try:
            _f12(b, w)
        finally:
            SF.os.replace = keep[0]
        if "[" not in w.state_label.text() or "ไม่สำเร็จ" not in w.state_label.text():
            bad.append(f"drive full: {w.state_label.text()}")
        same("drive full", 1)
        w.set_mode("edittext"); b.pump(80); w._start_inline(0, w.viewer.paras_on(0)[0]); w.viewer.inline.edit.insertPlainText("TYPING "); b.pump(60)
        QTest.keyClick(w.viewer.inline.edit, Qt.Key_F12); b.pump(200)
        if "TYPING" not in _words(new) or "MINE" not in _words(new) or texts(w.doc) != ["ORIG"] or w.dirty or w.viewer.inline_active() or src.read_bytes() != was or k.said:
            bad.append(f"typing: {_words(new)!r}, here {texts(w.doc)}")
        e = b.win()
        if e.a_saveother.isEnabled():
            bad.append("on without a file")
        e.save_another()
    return not bad, "; ".join(bad)[:900] or "ok"


class _Cases:
    """กด 'บันทึกเป็นอีกไฟล์' แล้วเทียบ: แท็บที่ต้องเหลือ, ข้อความในไฟล์ใหม่, ข้อความในแท็บที่อยู่, คำที่บอกผู้ใช้."""

    def __init__(self, b, k):
        self.b, self.k, self.bad, self.n = b, k, [], 0

    def go(self, w, what, tabs, here, new="MINE", told=(), boxes=0, pw="", dirty=False):
        from .i18n import tr
        b, k = self.b, self.k; self.n += 1; k.name = b.dir / f"copy {self.n}.pdf"; k.said.clear(); k.asked = 0; w.save_another(); b.pump(60); text = w.state_label.text()
        want = [k.name.name if x == "new" else x for x in tabs]
        if _names(w) != want or new not in _words(k.name, pw) or " ".join(" ".join(texts(w.doc)).split()) != here or w.dirty != dirty or len(k.said) != boxes:
            self.bad.append(f"{what}: {_names(w)}, file {_words(k.name, pw)!r}, here {texts(w.doc)}, dirty {w.dirty}, boxes {k.said}")
        if not text.startswith(tr("[บันทึกแล้ว]")) or text.count(tr("[บันทึกแล้ว]")) != 1 or k.name.name not in text or any(tr(t) not in text for t in told):
            self.bad.append(f"{what} told: {text!r}")
        return k.name

    def fresh(self, name="a.pdf", data=None, edit=True):
        b = self.b; b.close(); f = b.dir / name; f.write_bytes(data or Path(_page_with(b, "x.pdf", "ORIG")).read_bytes()); w = b.win(); w.load(str(f)); _edit(w, "MINE") if edit else None
        return f, w

    def done(self):
        for x in self.b.wins:
            for st in x._states():
                st.dirty = False
        return not self.bad, "; ".join(self.bad)[:1200] or "ok"


@check("save as another file, unusual originals: no file yet, gone, unreadable, changed by someone else, already saved over, damaged, a picture named .pdf: the work is always in the new file and the state is told in words")
def _(b):
    with _Desk(b) as k:
        c = _Cases(b, k); w = b.win(pages_doc(1)); w.path = None; _edit(w, "MINE"); c.go(w, "no file", ["new"], "Page1 MINE", told=["งานนี้ยังไม่เคยเป็นไฟล์ จึงไม่มีต้นฉบับให้เปิดคู่"])
        if k.offered[-1]:
            c.bad.append(f"no file: offered {k.offered[-1]}")
        f, w = c.fresh(); f.unlink(); c.go(w, "gone", ["new"], "ORIG MINE", told=["เปิดต้นฉบับ a.pdf คู่กันไม่ได้: ไฟล์ถูกย้าย ลบ หรือไดรฟ์ไม่ได้เชื่อมต่อ"])
        f, w = c.fresh(); theirs = Path(_page_with(b, "y.pdf", "COLLEAGUE")).read_bytes(); f.write_bytes(theirs)
        c.go(w, "changed", ["a.pdf", "new"], "COLLEAGUE", told=["แท็บนี้คือ a.pdf ฉบับล่าสุดที่คนอื่นบันทึกไว้"])
        if f.read_bytes() != theirs:
            c.bad.append("changed: their file was written")
        f, w = c.fresh(); f.write_bytes(b"not a pdf at all"); c.go(w, "unreadable", ["new"], "ORIG MINE", told=["เปิดต้นฉบับ a.pdf คู่กันไม่ได้"], boxes=1)
        f, w = c.fresh(); w.save(); c.go(w, "saved over first", ["a.pdf", "new"], "ORIG MINE", told=["แท็บนี้คือ a.pdf ตามที่บันทึกไว้ล่าสุด"])
        # ไฟล์เสียที่ซ่อมตอนเปิด: เปิดคู่กันได้ ไม่ขึ้นกล่องเตือนเรื่องเดิมซ้ำ แต่ยังเห็นคำเตือน
        t = pymupdf.open("pdf", typed_doc(6).tobytes()); f = b.dir / "hurt.pdf"; f.write_bytes(without(t.tobytes(), t[3].xref, t[4].xref)); k.said.clear(); w = b.win(); w.load(str(f)); first = len(k.said)
        four = " ".join(" ".join(texts(w.doc)).split()); _edit(w, "MINE"); c.go(w, "damaged", ["hurt.pdf", "new"], four, dirty=True, told=["[ไฟล์เสีย] กู้ได้ 4 จาก 6 หน้า — ยังไม่ได้บันทึก"])
        if first != 1:
            c.bad.append(f"damaged: told {first} times when opened")
        pic = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 600, 800)); pic.clear_with(200); f = b.dir / "photo.pdf"; f.write_bytes(pic.tobytes("png")); w = b.win(); w.load(str(f)); _edit(w, "MINE")
        c.go(w, "a picture named .pdf", ["photo.pdf", "new"], "", dirty=True, told=["แท็บนี้คือ photo.pdf ที่ยังไม่ถูกแก้"])
        return c.done()


@check("save as another file, locked and signed originals: a password already typed is not asked again (also after a new one was set), a refused one leaves the work in the new file; the original keeps its signature")
def _(b):
    AES = pymupdf.PDF_ENCRYPT_AES_256
    with _Desk(b) as k:
        c = _Cases(b, k); plain = pymupdf.open("pdf", Path(_page_with(b, "x.pdf", "ORIG")).read_bytes()); lock = lambda pw: plain.tobytes(encryption=AES, user_pw=pw, owner_pw="own")
        k.pw = "one"; f, w = c.fresh("lock.pdf", lock("one")); data = f.read_bytes(); c.go(w, "password", ["lock.pdf", "new"], "ORIG", pw="one")
        if k.asked or f.read_bytes() != data or not w.security or w.security["user_pw"] != "one" or not pymupdf.open(str(k.name)).needs_pass:
            c.bad.append(f"password: asked {k.asked}, {w.security}")
        new = lambda pw: {"user_pw": pw, "owner_pw": pw, "permissions": -1}
        w.security = new("two"); _edit(w, "AGAIN"); c.go(w, "new password", ["lock.pdf", "new", "copy 1.pdf"], "ORIG", new="AGAIN", pw="two")
        if k.asked or w.security["user_pw"] != "one":
            c.bad.append(f"new password: asked {k.asked}, {w.security}")
        w.security = None; _edit(w, "OPEN"); c.go(w, "password taken off", ["lock.pdf", "new", "copy 2.pdf", "copy 1.pdf"], "ORIG", new="OPEN")
        w.security = new("three"); _edit(w, "OVER"); w.save(); _edit(w, "LAST"); c.go(w, "saved over with a new password", ["lock.pdf", "new", "copy 3.pdf", "copy 2.pdf", "copy 1.pdf"], "ORIG OVER", new="LAST", pw="three")
        if k.asked:
            c.bad.append(f"saved over with a new password: asked {k.asked}")
        f.write_bytes(lock("four")); k.pw = None; _edit(w, "MORE")
        c.go(w, "someone set another password, not given", ["new", "copy 4.pdf", "copy 3.pdf", "copy 2.pdf", "copy 1.pdf"], "ORIG OVER MORE", new="MORE", pw="three", told=["เปิดต้นฉบับ lock.pdf คู่กันไม่ได้"])
        if k.asked != 1:
            c.bad.append(f"someone set another password: asked {k.asked}")
        # แท็บที่แยกหน้าต่างไป ยังจำรหัสและโฟลเดอร์ได้
        k.pw = "one"; f, w = c.fresh("far.pdf", lock("one")); (b.dir / "sub").mkdir(); w.cur.copies_to = b.dir / "sub"; w.load(str(_page_with(b, "z.pdf", "Z"))); nw = w.detach_tab(0); b.wins.append(nw)
        c.go(nw, "in its own window", ["far.pdf", "new"], "ORIG", pw="one")
        if k.asked or Path(k.offered[-1]).parent.name != "sub":
            c.bad.append(f"in its own window: asked {k.asked}, offered {k.offered[-1]}")
        # ลายเซ็นดิจิทัล: ไม่ได้แก้ = สำเนาตรงทุกไบต์; แก้แล้ว (รวมที่ยังพิมพ์ค้าง) = ต้นฉบับยังมีลายเซ็น และบอกว่าไฟล์ใหม่ใช้ไม่ได้
        data = _signed(plain.tobytes()); f, w = c.fresh("signed.pdf", data, edit=False); copy = c.go(w, "signed", ["signed.pdf", "new"], "ORIG", new="ORIG")
        if copy.read_bytes() != data or not w.cur.signed or not w.tabs.widget(1).state.signed:
            c.bad.append("signed, not edited: not the same bytes")
        w.set_mode("edittext"); b.pump(60); w._start_inline(0, w.viewer.paras_on(0)[0]); w.viewer.inline.edit.insertPlainText("TYPING "); b.pump(40)
        c.go(w, "signed, edited", ["signed.pdf", "new", copy.name], "ORIG", new="TYPING", told=["ลายเซ็นดิจิทัลในไฟล์ใหม่ใช้ไม่ได้ เพราะเอกสารถูกแก้", "แท็บนี้คือ signed.pdf ที่ยังไม่ถูกแก้"])
        if f.read_bytes() != data or not w.cur.signed or w.tabs.widget(1).state.signed:
            c.bad.append(f"signed, edited: original kept {f.read_bytes() == data}")
        return c.done()


@check("closing a tab, or moving it to its own window, while its page is still being read (automatic OCR): the reading stops, its card goes away, the next tab is read at once, the moved page is read in its new window; the same when that page is deleted")
def _(b):
    import time
    from . import ocr
    bad, main = [], b.main; keep = ocr.ocr_png_lines, main.OcrEta.learn; read = []

    def slow(_png, *_a):                               # อ่านนานจนกว่าจะถูกสั่งหยุด (หน้าสแกนจริงใช้ 5-30 วินาที)
        job = ocr._running.job; read.append(job); end = time.monotonic() + 15
        while not job.stopped and time.monotonic() < end:
            time.sleep(0.02)
        return []

    def scan(name, pages=1):
        d = pymupdf.open(); pic = pages_doc(1)[0].get_pixmap(dpi=40); [d.new_page() for _k in range(pages)]; [p.insert_image(p.rect, pixmap=pic) for p in d]; return b.file(d, name)
    says = lambda w: w.busy.detail.text() if w.busy_active() else ""
    begun = lambda w, name, n: b.until(lambda: name in says(w) and len(read) > n, 4)      # การ์ดขึ้นก่อนเธรดเริ่มเสมอ: เครื่องช้าต้องรอทั้งสองอย่าง
    ocr.ocr_png_lines, main.OcrEta.learn = slow, staticmethod(lambda *a: None)
    try:
        w = b.win(); w.tessdata = w.tess_exe = "x"
        for case in ("the only tab", "one of two", "moved"):
            n = len(read); w.load(scan("first.pdf")); w.set_mode("edittext"); begun(w, "first.pdf", n)
            if case != "the only tab":
                w.load(scan("second.pdf")); w.tabs.setCurrentIndex(0); b.pump(50)
            if "first.pdf" not in says(w):
                bad.append(f"{case}: not reading, {says(w)!r}")
            n = len(read); t = time.monotonic(); nw = w.detach_tab(0) if case == "moved" else w.close_tab(0); b.pump(30)
            if "first.pdf" in says(w) or not read[n - 1].stopped:
                bad.append(f"{case}: still reading a file that is gone, {says(w)!r}")
            if case == "the only tab":
                b.pump(700); bad += [f"{case}: card on the start page {says(w)!r}"] * bool(says(w))
                continue
            begun(w, "second.pdf", n); bad += [f"{case}: the next tab waits, {says(w)!r} after {time.monotonic() - t:.1f}s"] * ("second.pdf" not in says(w))
            if case == "moved":
                n = len(read); nw.tessdata = nw.tess_exe = "x"; nw.set_mode("edittext"); begun(nw, "first.pdf", n)
                bad += [f"moved: not read in its own window, {says(nw)!r}, tried {nw.cur.auto_ocr_tried}"] * ("first.pdf" not in says(nw)); nw.close()
            w.close_tab(0); b.pump(50)
        n = len(read); w.load(scan("two.pdf", 2)); w.set_mode("edittext"); begun(w, "two.pdf", n)
        n, was = len(read), says(w); _answers(w, [], "ลบหน้า")      # ลบหน้าที่กำลังอ่าน: หน้าถัดไปไม่ต้องรอ
        w.viewer.finish_inline(); w.thumbs.setCurrentRow(0); w.delete_pages(); left = w.doc.page_count; b.until(lambda: len(read) > n, 4); b.pump(50)
        bad += [f"page deleted while it is read: was {was!r}, {left} left, stopped {read[n - 1].stopped}, now {says(w)!r}"] * (not was or left != 1 or not read[n - 1].stopped or len(read) != n + 1 or "two.pdf" not in says(w)); w.cur.dirty = False
    finally:
        [j.stop() for j in read]; b.until(lambda: getattr(w, "_auto_ocr_worker", None) is None, 5); ocr.ocr_png_lines, main.OcrEta.learn = keep
    return not bad, "; ".join(bad)[:900] or f"ok, {len(read)} pages started"


@check("save as another file while the page is still being read (automatic OCR): the words go to the new file's tab, the original stays as it was; the unsaved copy kept for a crash goes away")
def _(b):
    import time
    from . import recovery as R
    bad, main = [], b.main; d = pymupdf.open(); p = d.new_page(); p.insert_image(p.rect, pixmap=pages_doc(1)[0].get_pixmap(dpi=40)); src = Path(b.file(d, "scan.pdf")); was = src.read_bytes()
    w = b.win(); w.load(str(src)); st = w.cur; keep = main.OcrEta.learn, w._busy_stop, w._auto_ocr; kept = lambda: [p for p in R.root().rglob("*.pdf")] if R.root().exists() else []

    class Job:
        index, cancelled, mp, t0, held = 0, False, 8.7, time.monotonic(), False

        def wait(self, *_a):
            return True

        def deleteLater(self):
            pass
    main.OcrEta.learn = staticmethod(lambda *a: None); w._busy_stop = w._auto_ocr = lambda *_a: None
    try:
        with _Desk(b) as k:
            _edit(w, "MINE"); st.backup(force=True).result(20); before = len(kept())
            w._auto_ocr_worker = st.ocr_worker = Job(); k.name = b.dir / "scan done.pdf"; _f12(b, w); R.STORE.pool.submit(int).result(10)
            if before != 1 or kept():
                bad.append(f"copies kept for a crash: {before}, after saving {len(kept())}")
            w._auto_ocr_done(st, 0, [{"text": "READ BY OCR", "bbox": (250, 330, 900, 400)}], ""); b.pump(100)
            if _names(w) != ["scan.pdf", "scan done.pdf"] or w.cur is st or texts(w.doc) != [""] or w.dirty or src.read_bytes() != was:
                bad.append(f"original: {_names(w)}, {texts(w.doc)}, dirty {w.dirty}")
            if "READ BY OCR" not in texts(st.doc)[0] or "MINE" not in texts(st.doc)[0] or not st.dirty or [w.seg_tabs.tabText(i) for i in range(2)] != ["scan.pdf", "* scan done.pdf"]:
                bad.append(f"new file: {texts(st.doc)}, dirty {st.dirty}, {[w.seg_tabs.tabText(i) for i in range(2)]}")
            st.dirty = False
    finally:
        main.OcrEta.learn, w._busy_stop, w._auto_ocr = keep; w._auto_ocr_worker = st.ocr_worker = None
    return not bad, "; ".join(bad)[:900] or "ok"


class _Explorer:
    """ดับเบิลคลิก PDF ใน Explorer ขณะโปรแกรมเปิดอยู่ (ช่องรับไฟล์จำลอง)."""

    def __init__(self, w, *files):
        self.w, self.queue = w, [("\n".join(str(f) for f in files) or "<show>").encode("utf-8") + single.END]
        w.ipc = self; w._ipc_receive(); w.ipc = None

    def hasPendingConnections(self):
        return bool(self.queue)

    def nextPendingConnection(self):
        data = [self.queue.pop()]

        class Link:
            waitForReadyRead = lambda *_a: bool(data)
            readAll = lambda *_a: data.pop() if data else b""
            state = write = waitForBytesWritten = disconnectFromServer = deleteLater = lambda *_a: None
        return Link()


def _ask_while(b, w, happens, seen, answer=None, closing=None):
    """หน้าต่างถามของจริง (ล็อกโปรแกรม) ที่มีเรื่องอื่นเข้ามาระหว่างเปิดค้างอยู่ แล้วผู้ใช้ค่อยตอบ. closing = เรื่องที่เข้ามาหลังกดตอบแล้ว ก่อนคำสั่งที่ถามจะได้ทำต่อ."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QDialog
    d = QDialog(w); d.resize(200, 80); QTimer.singleShot(60, d, happens)
    QTimer.singleShot(500, d, lambda: (seen.append((_names(w), w.path and w.path.name, w.state_label.text())), d.accept(), closing and closing())); d.exec(); d.deleteLater()
    return answer


@check("a PDF double-clicked in Explorer while the program is asking something (save as, another file, take pages out, close a tab, a menu) waits and says so; the command works on the file it was asked for, then the PDF opens")
def _(b):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QFileDialog, QMenu, QMessageBox
    from .i18n import tr
    bad, Q = [], QMessageBox; late = [Path(b.file(pages_doc(1, f"LATE{n} "), f"late{n}.pdf")) for n in range(5)]
    for n, (what, run, want) in enumerate((("save as", lambda w: w.save_as(), ["new0.pdf"]), ("another file", lambda w: w.save_another(), ["mine1.pdf", "new1.pdf"]), ("take pages out", lambda w: w.extract_pages(), ["mine2.pdf"]),
                                           ("close, save", lambda w: w.close_tab(0), []), ("menu", lambda w: menu(w), ["mine4.pdf"]))):
        def menu(w):
            m = QMenu(w); m.addAction("x"); QTimer.singleShot(60, m, lambda: _Explorer(w, late[4])); QTimer.singleShot(400, m, lambda: (seen.append((_names(w), w.path.name, w.state_label.text())), m.close())); m.exec(w.mapToGlobal(w.rect().center())); m.deleteLater()
        src, out, seen = Path(b.file(pages_doc(2, "MINE "), f"mine{n}.pdf")), b.dir / f"new{n}.pdf", []; w = b.win(); w.load(str(src)); st = w.cur
        with _Desk(b):
            _edit(w, "EDITED"); come = lambda: _Explorer(w, late[n])
            QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: _ask_while(b, w, come, seen, (str(out), "")))
            Q.question = staticmethod(lambda *a, **k: _ask_while(b, w, come, seen, Q.Save))
            run(w)
            during = seen[0] if seen else ([], "", "")
            if not seen or during[0] != [src.name] or during[1] != src.name or late[n].name not in during[2] or tr("[รอเปิด]") not in during[2]:
                bad.append(f"{what}: while asking {seen}")
            b.until(lambda: late[n].name in _names(w), 3); b.pump(60)
        if _names(w) != want + [late[n].name] or w.path != late[n] or w.dirty or "LATE" not in texts(w.doc)[0]:
            bad.append(f"{what}: tabs {_names(w)}, here {w.path}")
        got = _words(out) if out.exists() else ""; mine = _words(src)
        if {"save as": "EDITED" not in got or "EDITED" in mine, "another file": "EDITED" not in got or "EDITED" in mine, "take pages out": "MINE" not in got or "LATE" in got, "close, save": "EDITED" not in mine, "menu": not st.dirty}[what]:
            bad.append(f"{what}: written {got[:40]!r}, original {mine[:40]!r}")
        for x in w._states():
            x.dirty = False
        w.close()
    return not bad, "; ".join(bad)[:900] or "ok"


@check("a PDF or a finished update that comes in the instant a question is answered waits until the command has done its work: the command never lands on the file that came in")
def _(b):
    from types import SimpleNamespace
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    bad, Q, main = [], QMessageBox, b.main; late = [Path(b.file(pages_doc(1, f"LATE{n} "), f"late{n}.pdf")) for n in range(4)]
    for n, (what, run, want) in enumerate((("save as", lambda w: w.save_as(), ["new0.pdf"]), ("another file", lambda w: w.save_another(), ["mine1.pdf", "new1.pdf"]),
                                           ("take pages out", lambda w: w.extract_pages(), ["mine2.pdf"]), ("close, save", lambda w: w.close_tab(0), []))):
        src, out, seen, order = Path(b.file(pages_doc(2, "MINE "), f"mine{n}.pdf")), b.dir / f"new{n}.pdf", [], []; w = b.win(); w.load(str(src)); w._ask_install = lambda *a: order.append("update")
        w.upd_prog = SimpleNamespace(close=lambda: None, deleteLater=lambda: None)

        def comes(w=w, n=n):
            w._update_downloaded(3, 100); _Explorer(w, late[n])
        with _Desk(b):
            _edit(w, "EDITED")
            QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: _ask_while(b, w, lambda: None, seen, (str(out), ""), comes))
            Q.question = staticmethod(lambda *a, **k: _ask_while(b, w, lambda: None, seen, Q.Save, comes))
            run(w); order.append("command done"); b.until(lambda: late[n].name in _names(w) and "update" in order, 4); b.pump(60)
        if order != ["command done", "update"] or _names(w) != want + [late[n].name] or w.path != late[n]:
            bad.append(f"{what}: {order}, tabs {_names(w)}, here {w.path and w.path.name}")
        got, mine = _words(out) if out.exists() else "", _words(src)
        if "LATE" in got + mine or "EDITED" not in (mine if what == "close, save" else got) or _words(late[n]) != f"LATE{n} 1":
            bad.append(f"{what}: written {got[:40]!r}, original {mine[:40]!r}, the file that came in {_words(late[n])[:40]!r}")
        for x in w._states():
            x.dirty = False
        w.close()
    return not bad, "; ".join(bad)[:900] or "ok"


@check("while a question is open: automatic OCR and a finished update wait for the answer; a PDF that arrives while the program is closing opens in a new program; a file that is open already (other window, other address) is shown, not opened twice; Windows shutting down keeps unsaved work")
def _(b):
    import json
    import time
    from types import SimpleNamespace
    from PySide6.QtCore import QProcess
    from PySide6.QtWidgets import QMessageBox
    from . import recovery as R, updater
    from .i18n import tr
    bad, main, seen = [], b.main, []; late = Path(b.file(pages_doc(1, "LATE "), "late.pdf"))
    # OCR อัตโนมัติอ่านเสร็จตอนหน้าต่างถามเปิดอยู่
    d = pymupdf.open(); p = d.new_page(); p.insert_image(p.rect, pixmap=pages_doc(1)[0].get_pixmap(dpi=40)); w = b.win(); w.load(b.file(d, "scan.pdf")); st = w.cur; keep = main.OcrEta.learn, w._busy_stop, w._auto_ocr

    class Job:
        index, cancelled, mp, t0, held = 0, False, 8.7, time.monotonic(), False
        wait = lambda *_a: True
        deleteLater = lambda *_a: None
    main.OcrEta.learn = staticmethod(lambda *a: None); w._busy_stop = w._auto_ocr = lambda *_a: None
    try:
        w._auto_ocr_worker = st.ocr_worker = Job(); wrote = []
        _ask_while(b, w, lambda: (w._auto_ocr_done(st, 0, [{"text": "READ BY OCR", "bbox": (250, 330, 900, 400)}], ""), wrote.append("READ" in texts(st.doc)[0])), seen); b.until(lambda: w._auto_ocr_worker is None, 4)
        if wrote != [False] or "READ BY OCR" not in texts(st.doc)[0]:
            bad.append(f"OCR: written while asking {wrote}, afterwards {texts(st.doc)}")
    finally:
        main.OcrEta.learn, w._busy_stop, w._auto_ocr = keep; w._auto_ocr_worker = st.ocr_worker = None
    # อัปเดตโหลดเสร็จ
    asked = []; w.upd_prog = SimpleNamespace(close=lambda: None, deleteLater=lambda: None); w._ask_install = lambda *a: asked.append(a)
    _ask_while(b, w, lambda: (w._update_downloaded(3, 100), asked.append("still asking")), seen); b.until(lambda: len(asked) > 1, 3)
    if asked != ["still asking", (3, 100)]:
        bad.append(f"update: {asked}")
    # ไฟล์ที่เปิดอยู่แล้ว: อีกหน้าต่าง และอีกที่อยู่
    mine = Path(b.file(pages_doc(1, "MINE "), "mine.pdf")); w.load(str(mine)); other = w.detach_tab(w.tabs.currentIndex()); b.pump(60); n = w.tabs.count(); w.load(str(mine))
    if w.tabs.count() != n or other.path != mine or "mine.pdf" not in w.state_label.text() or tr("[เปิดอยู่แล้ว]") not in w.state_label.text():
        bad.append(f"open in the other window: {_names(w)}, {w.state_label.text()!r}")
    share = b.dir / "drive z"
    try:
        share.symlink_to(mine.parent, target_is_directory=True)
    except OSError:                     # Windows ไม่ให้สร้างลิงก์: ของจริงอยู่ใน tests/ci_save_check.py
        share = None
    if share is not None:
        other.load(str(share / "mine.pdf"))
        if _names(other) != ["mine.pdf"]:
            bad.append(f"second address: {_names(other)}")
    # Windows ปิดเครื่อง: งานที่ยังไม่บันทึกของทุกหน้าต่างลงดิสก์ทันที
    kept = lambda: len([p for p in R.root().rglob("*.pdf")]) if R.root().exists() else 0
    for x in w._states():
        x.dirty = False; x.drop_backup()
    R.STORE.pool.submit(int).result(10); was = kept(); _edit(other, "UNSAVED"); _edit(w, "UNSAVED"); main._last_backup()
    if kept() != was + 2:
        bad.append(f"shutting down: {kept() - was} of 2 kept")
    # ปิดโปรแกรมแล้วมีไฟล์เข้ามาตอนถาม 'บันทึกก่อนไหม'
    for x in w._states():
        x.dirty = False
    w.close(); ran, upd = [], []; start, apply_, ask, home = QProcess.startDetached, updater.apply_and_restart, QMessageBox.question, main.app_dir; [x.close() for x in main._live_windows() if x is not other]
    QProcess.startDetached = staticmethod(lambda exe, args: ran.append(args)); updater.apply_and_restart = lambda restart=True: upd.append(restart); main.app_dir = lambda: b.dir
    QMessageBox.question = staticmethod(lambda *a, **k: _ask_while(b, z, lambda: _Explorer(z, late), seen, QMessageBox.Discard))
    try:
        z = other; z.close(); z = b.win(); z.load(str(mine)); _edit(z, "MORE"); z._install_on_exit = True; z.close()
        back = json.loads((b.dir / main.REOPEN_FILE).read_text(encoding="utf-8")) if (b.dir / main.REOPEN_FILE).exists() else None
        if len(ran) != 1 or ran[0][-1:] != [str(late)] or str(mine) in ran[0] or upd != [True] or back != [str(late)] or main._WAITING or "MINE 1" != _words(mine):
            bad.append(f"closing: started {ran}, update {upd}, reopen {back}, waiting {main._WAITING}")
    finally:
        QProcess.startDetached, updater.apply_and_restart, QMessageBox.question, main.app_dir = start, apply_, ask, home; main._WAITING.clear()
    return not bad, "; ".join(bad)[:900] or "ok"


class _English:
    """หน้าอังกฤษ: ทุกข้อความแปลที่ต้นทางด้วย tr() ตั้ง LANG ก่อนสร้างหน้าต่างจึงเหมือนโปรแกรมจริงทุกอย่าง."""

    def __enter__(self):
        from . import i18n
        self.i18n = i18n; self.lang, self.i18n.LANG = self.i18n.LANG, "en"; return self

    def __exit__(self, *_e):
        self.i18n.LANG = self.lang


@check("English window: what the user wrote is never translated — file names, choices and values of form fields, words read from a picture, search words, comments, history; the program's own words still are")
def _(b):
    from types import SimpleNamespace as NS
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from . import i18n
    from .dialogs import WatermarkDialog
    from .scandialog import ScanTextDialog
    bad = []; T = pymupdf; b.close()
    with _English(), _Desk(b) as k:
        d = pymupdf.open(); p = d.new_page()
        for n, (kind, name, val, opts) in enumerate(((T.PDF_WIDGET_TYPE_COMBOBOX, "combo", "ขาว", ["ขาว", "แดง", "ไม่มี", "หน้า 1"]), (T.PDF_WIDGET_TYPE_LISTBOX, "list", "ใช่", ["ใช่", "ลบ & ปิด", "ไม่มี"]), (T.PDF_WIDGET_TYPE_TEXT, "text", "ชื่อ", None))):
            x = T.Widget(); x.field_type, x.field_name, x.rect, x.field_value = kind, name, T.Rect(72, 72 + 60 * n, 300, 112 + 60 * n), val
            if opts:
                x.choice_values = opts
            p.add_widget(x)
        a = p.add_freetext_annot((72, 400, 300, 440), "ลบ"); a.set_info(title="ผู้ขาย", content="ลบ"); a.update(); p.insert_text((72, 500), "LINE")
        folder = b.dir / "งาน หน้า 2"; folder.mkdir(); src = folder / "หน้า 3.pdf"; src.write_bytes(d.tobytes()); w = b.win(); w.load(str(src)); w.show(); b.pump(60)
        val = lambda n: next(x.field_value for x in w.doc[0].widgets() if x.field_name == n); ref = lambda n: next(x.xref for x in w.doc[0].widgets() if x.field_name == n)
        shown = {"tab": w.seg_tabs.tabText(0), "window": w.windowTitle(), "history": w.hist_list.item(0).text() if w.hist_list.count() else ""}
        if any("หน้า 3.pdf" not in t for t in shown.values()) or not shown["history"].startswith(("▶ Opened", "Opened")):
            bad.append(f"file name shown as {shown}")
        ed = w._ff_open(0, ref("combo")); b.pump(40); got = [ed.itemText(i) for i in range(ed.count())], ed.text(); w.viewer.finish_inline(); b.pump(30)
        if got != (["ขาว", "แดง", "ไม่มี", "หน้า 1"], "ขาว") or val("combo") != "ขาว" or w.dirty:
            bad.append(f"combo box: {got}, looking at it wrote {val('combo')!r}, dirty {w.dirty}")
        ed = w._ff_open(0, ref("combo")); b.pump(40); ed.setCurrentIndex(1); w.viewer.finish_inline(); b.pump(30)
        if val("combo") != "แดง" or "= แดง" not in w.hist_list.item(1).text() or "Filled" not in w.hist_list.item(1).text():
            bad.append(f"combo box: chose แดง, file has {val('combo')!r}, history {w.hist_list.item(1).text()!r}")
        menu = []

        def choose():
            m = QApplication.activePopupWidget(); menu.extend(x.text() for x in m.actions()); QTest.mouseClick(m, Qt.LeftButton, Qt.NoModifier, m.actionGeometry(m.actions()[1]).center())
        b.when(QApplication.activePopupWidget, choose); w._fill_field(0, T.Point(150, 150))
        if menu != ["ใช่", "ลบ && ปิด", "ไม่มี"] or val("list") != "ลบ & ปิด":
            bad.append(f"list box: menu {menu}, file has {val('list')!r}")
        ed = w._ff_open(0, ref("text")); b.pump(40); t = ed.text(); w.viewer.finish_inline(); b.pump(30)
        if t != "ชื่อ" or val("text") != "ชื่อ":
            bad.append(f"text field: {t!r}, {val('text')!r}")
        w._show_comments(); b.pump(40); rows = [w.cm_list.item(i).text() for i in range(w.cm_list.count())]
        if len(rows) != 1 or not rows[0].startswith("Page 1") or 'ผู้ขาย: "ลบ"' not in rows[0]:
            bad.append(f"comments {rows}")
        w.search.setText("ลบ"); w.search_pop.setText(w.search.text()); w.search_pop.show(); b.pump(40); t = w.search_pop.text(); w.search_pop.hide(); w.search.clear()
        dlg = ScanTextDialog(w, [NS(crop=p.get_pixmap(clip=(0, 0, 90, 20)), segments=[NS(text="ชื่อ", band=(0, 0, 90, 20), conf=95.0, bold=False)])]); dlg.show(); b.pump(40); read = [x.text() for x in dlg.edits]; dlg.close(); dlg.deleteLater()
        mark = WatermarkDialog(w, 1); mark.show(); b.pump(20); own = mark.ed.text(); mark.close(); mark.deleteLater()
        if t != "ลบ" or read != ["ชื่อ"] or own != "COPY":
            bad.append(f"search {t!r}, read from a picture {read}, watermark {own!r}")
        k.name = folder / "ลบ หน้า 4.pdf"; w.save_another(); b.pump(60); told = w.state_label.text()
        if _names(w) != ["หน้า 3.pdf", "ลบ หน้า 4.pdf"] or [w.seg_tabs.tabText(i) for i in range(2)] != _names(w) or not told.startswith("[Saved] ลบ หน้า 4.pdf is in the next tab") or "หน้า 3.pdf, without the edits" not in told:
            bad.append(f"saved: {[w.seg_tabs.tabText(i) for i in range(w.seg_tabs.count())]}, told {told!r}")
        w.log("[OK]", f"บันทึกแล้ว: {src} (1 KB)"); line = w.logbox.toPlainText().splitlines()[-1]
        if str(src) not in line or "Saved" not in line:
            bad.append(f"log {line!r}")
        for s, want in (("แก้ข้อความ หน้า 1: 'ขาว' → 'แดง' (ลบ)", "Edited text, page 1: 'ขาว' → 'แดง' (Delete)"), ("หน้า 3", "Page 3"), (f"ผู้สร้าง: {i18n.own('ลบ')}", "ลบ")):
            if want not in i18n.tr(s) or "\u2060" in i18n.tr(s):
                bad.append(f"{s!r} became {i18n.tr(s)!r}")
        for st in w._states():
            st.dirty = False
    return not bad, "; ".join(bad)[:900] or "ok"


def tour(b, look, note=lambda s: None, where=None) -> tuple[int, int]:
    """เปิดทุกคำสั่ง เครื่องมือ เมนู แผง และหน้าต่างของโปรแกรม แล้วส่งให้ look(หน้าต่าง) ดูทีละอัน (ดูอย่างเดียว).
    ใช้ร่วมกัน: เทสต์ภาษาอังกฤษ (ข้อความ) และเทสต์ธีม (ความชัดของไอคอน/ตัวหนังสือ/ตัวเลื่อน). คืน (จำนวนคำสั่ง, จำนวนหน้าต่าง)."""
    from types import SimpleNamespace as NS
    from PySide6.QtCore import QPoint, QTimer
    from PySide6.QtGui import QAction, QContextMenuEvent
    from PySide6.QtWidgets import QComboBox, QDialog, QFileDialog, QMenu
    from shiboken6 import isValid
    from . import recent
    from .scandialog import ScanTextDialog
    qa, wins, where, see = b.qa, set(), [""] if where is None else where, look; b.close(); old = b.main._live_windows()

    def look(top):
        wins.add(type(top).__name__ + ":" + top.windowTitle()); see(top)

    def modal():
        """หน้าต่างถาม/เมนูที่โผล่: อ่านแล้วปิด (Esc)."""
        m = qa.activePopupWidget() or qa.activeModalWidget()
        if m is not None and not busy:                    # look() รอให้จอนิ่งได้: นาฬิกาต้องไม่เรียกซ้อน
            busy.append(1)
            try:
                look(m)
            finally:
                busy.clear()
            if isValid(m):
                m.reject() if isinstance(m, QDialog) else m.close()
    done, busy, tick = set(), [], QTimer(); tick.timeout.connect(modal); keep = {n: getattr(QFileDialog, n) for n in ("getOpenFileName", "getOpenFileNames", "getSaveFileName", "getExistingDirectory")}

    def native(back):
        def f(_p, title, at="", kinds="", *_a, **_k):
            note(title); note(kinds); return back
        return staticmethod(f)
    try:
        for n in keep:
            setattr(QFileDialog, n, native("" if n == "getExistingDirectory" else ([], "") if n == "getOpenFileNames" else ("", "")))
        with _English():
            d = pages_doc(3, "PAGE "); p = d[0]; f = pymupdf.Widget(); f.field_name, f.field_type, f.field_value = "f", pymupdf.PDF_WIDGET_TYPE_TEXT, "val"; f.rect = pymupdf.Rect(300, 200, 450, 225); p.add_widget(f)
            p.insert_image(pymupdf.Rect(300, 300, 400, 380), pixmap=pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 40), 0)); p.add_highlight_annot(pymupdf.Rect(72, 90, 200, 110)); p.add_text_annot((400, 100), "NOTE")
            qa.clipboard().clear(); recent.clear(); recent.add(b.file(pages_doc(1), "sample.pdf"))      # ข้อความที่คัดลอกไว้และชื่อโฟลเดอร์ไทยของเทสต์ก่อนหน้า ไม่ใช่คำของโปรแกรม
            w = b.win(d); ask = b.main.MainWindow._ask; w._ask = lambda x: ask(w, x); tick.start(20); look(w); stop = {w.a_exit, w.a_default_pdf, w.a_ocr_all, w.a_check_upd, *w.lang_actions, *w.theme_actions}
            for mode in b.main.MODES:
                where[0] = "tool " + mode; w.set_mode(mode); b.pump(30); look(w)
            w.set_mode("select")
            for a in w.findChildren(QAction):
                if not isValid(a) or a in stop or not a.text() or a.menu() is not None or "OCR" in a.text() or a.text() in ("Edge", "Restart"):
                    continue
                if w.tabs.count() < 1 or w.doc is None or w.doc.page_count < 2:
                    w.load(b.file(pages_doc(3, "PAGE "))); b.pump(20)
                where[0] = a.text(); done.add(where[0]); a.trigger(); b.pump(30); look(w)
                for o in b.main._live_windows():
                    if o is not w and o not in old:
                        look(o)
            where[0] = "right-click in the page list"; w._thumb_menu(w.thumbs.visualItemRect(w.thumbs.item(0)).center()); b.pump(40)
            where[0] = "right-click on the tab"; w._tab_menu(w.seg_tabs.tabRect(0).center()); b.pump(40)
            for st in w._states():
                st.dirty = False
            d = typed_doc(2); d[0].insert_image(pymupdf.Rect(300, 300, 400, 380), pixmap=pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 40), 0)); d[0].add_highlight_annot(pymupdf.Rect(60, 70, 200, 84))
            d[0].add_freetext_annot(pymupdf.Rect(300, 420, 420, 450), "BOX", fontsize=11)
            for mode in ("select", "edittext", "comment"):             # เมนูคลิกขวา: ข้อความ รูป ไฮไลต์ กล่อง ช่องฟอร์ม ที่ว่าง
                x = b.win(d if mode == "select" else pymupdf.open("pdf", d.tobytes())); x.set_mode(mode); b.pump(40); pw = x.viewer.pages[0]
                for spot in ((80, 138), (350, 340), (100, 78), (360, 435), (360, 212), (60, 600)):
                    where[0] = f"{mode}: right-click at {spot}"; at = pw.disp_rect(pymupdf.Rect(spot, (spot[0] + 1, spot[1] + 1))).center().toPoint()
                    qa.sendEvent(pw, QContextMenuEvent(QContextMenuEvent.Mouse, at, pw.mapToGlobal(at))); b.pump(30); look(x)
                x.cur.dirty = False
            for kind in ("text", "field", "note", "box", "add"):        # กล่องพิมพ์ทุกแบบ และแผงขวาของมัน
                where[0] = "typing: " + kind; x = b.win(typed_doc(2)); start_typing(b, x, kind, 0); look(x); x.viewer.finish_inline(); b.pump(30); look(x); x.cur.dirty = False
            # สิ่งที่ไม่มีคำสั่งของตัวเอง: แถบหลังเลือกข้อความ/พื้นที่ ป้ายบอกที่วางหน้า แถบมีรุ่นใหม่ หน้าต่างตอนเปิดโปรแกรม หน้าต่างอ่านจากรูป หน้าเปรียบเทียบที่มีผลแล้ว
            where[0] = "after selecting text"; x = b.win(typed_doc(3), mode="pointer"); x.viewer.select_all(0); b.pump(40); look(x)
            where[0] = "after selecting an area"; x.viewer.set_sel(0, [], pymupdf.Rect(60, 60, 300, 200)); x.viewer.show_bar(); b.pump(40); look(x); x.viewer.clear_sel()
            where[0] = "where the page will be put"; x._show_insert_mark(1); b.pump(40); look(x); x.thumbs._drop_at = None
            where[0] = "new version"; x._on_update_found(NS(version="99.0", notes="", page=""), False); b.pump(40); look(x)
            where[0] = "start"; dlg = b.main.StartupUpdate(); dlg._timer.stop(); dlg.show(); b.pump(30); look(dlg); dlg.reject(); dlg.deleteLater()
            where[0] = "text read from a picture"; dlg = ScanTextDialog(x, [NS(crop=typed_doc(1)[0].get_pixmap(clip=(60, 60, 200, 100)), segments=[NS(text="TOTAL", band=(0, 0, 140, 40), conf=60.0, bold=False)])]); dlg.show(); b.pump(40)
            look(dlg); dlg.close(); dlg.deleteLater()
            where[0] = "compare"; x.load(b.file(pages_doc(3, "OTHER "))); c = x.compare_files(); b.until(lambda: c.result is not None); c.resize(1200, 760); b.pump(80); look(c); c.close()
            for m in x.findChildren(QMenu):                            # ทุกเมนู รวมเมนูย่อยและเมนูของปุ่ม
                if isValid(m) and isValid(x):
                    where[0] = "menu " + (m.title() or m.parentWidget().objectName()); m.popup(x.mapToGlobal(QPoint(40, 60))); b.pump(5)
                    if isValid(m):
                        look(m); m.close()
            for mode in ("comment", "textbox"):                        # รายการเลื่อนลงทุกช่องในแผงขวา
                x.set_mode(mode); b.pump(30)
                for cb in x.findChildren(QComboBox):
                    if isValid(cb) and cb.isVisible() and cb.count():
                        where[0] = "list of " + cb.currentText(); cb.showPopup(); b.pump(5); look(cb.view().window()); cb.hidePopup()
            for st in x._states():
                st.dirty = False
            where[0] = "All tools"; w.a_all.trigger(); b.pump(60); look(w)
            where[0] = "working"; w._busy_start("อ่าน OCR", "หน้า 1/3"); b.pump(20); look(w); w._busy_stop()
    finally:
        tick.stop()
        for n, fn in keep.items():
            setattr(QFileDialog, n, staticmethod(fn))
    return len(done), len(wins)


@check("English window: every command, tool, menu, panel and window — no Thai word of the program is left, and every question can be answered")
def _(b):
    import re
    from . import i18n
    from PySide6.QtWidgets import (QAbstractButton, QComboBox, QGroupBox, QLabel, QLineEdit, QListWidget, QMenu, QPlainTextEdit, QSpinBox, QDoubleSpinBox,
                                   QTableWidget, QTabWidget, QWidget)
    thai, left, where = re.compile("[\u0e01-\u0e5b]"), {}, ["start"]

    def note(s):
        t = str(s or ""); a, cut, z = t.partition("…")
        if cut and any(n.startswith(a) and n.endswith(z) for n in i18n._own if len(n) > len(t)):       # ชื่อ/โฟลเดอร์ของผู้ใช้ที่ย่อตรงกลางให้พอดีช่อง
            return
        for own in (*i18n._own, "ภาษา / Language", "ภาษาไทย", "IT๙"):   # ชื่อไฟล์ของผู้ใช้ เมนูภาษาที่ตั้งใจให้มีสองภาษา และชื่อฟอนต์ (TH SarabunIT๙)
            t = t.replace(own, "")
        if thai.search(t):
            left.setdefault(t, where[0])

    def look(top):
        """อ่านทุกข้อความของหน้าต่างนี้ (ดูอย่างเดียว)."""
        for x in [top, *top.findChildren(QWidget)]:
            note(x.windowTitle()); note(x.toolTip()); acts = x.actions()
            for a in acts:
                note(a.text()); note(a.toolTip())
            if isinstance(x, (QLabel, QAbstractButton)):
                note(x.text())
            elif isinstance(x, (QGroupBox, QMenu)):
                note(x.title())
            elif isinstance(x, QLineEdit):
                note(x.placeholderText()); note(x.text())
            elif isinstance(x, QPlainTextEdit):
                [note(t) for t in x.toPlainText().split("\n")]; note(x.placeholderText())
            elif isinstance(x, QComboBox):
                [note(x.itemText(i)) for i in range(x.count())]
            elif isinstance(x, QTabWidget):
                [note(x.tabText(i)) for i in range(x.count())]
            elif isinstance(x, QListWidget):
                [note(x.item(i).text()) for i in range(x.count())]
            elif isinstance(x, QTableWidget):
                [note(x.item(r, c).text()) for r in range(x.rowCount()) for c in range(x.columnCount()) if x.item(r, c)]
            elif isinstance(x, (QSpinBox, QDoubleSpinBox)):
                note(x.prefix() + x.suffix() + x.specialValueText())
    done, wins = tour(b, look, note, where)
    return not left, f"{done} commands, {wins} windows and menus" + ("; still Thai: " + "; ".join(f"{k[:70]!r} ({v})" for k, v in list(left.items())[:40]) if left else "")


@check("English window, real clicks in every question with named buttons: Delete pages (mouse, Delete key, Cancel, Enter), Overwrite / Save as a new file, Remove from list, any other button does what it says")
def _(b):
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QMessageBox, QPushButton
    from . import i18n, recent
    bad, qa = [], b.qa; ask = b.main.MainWindow._ask; b.close()

    def answer(what):
        """กดปุ่มที่มีชื่อนี้ด้วยเมาส์ หรือกดคีย์ เมื่อหน้าต่างถามโผล่."""
        said = []

        def go(left=400):
            m = qa.activeModalWidget(); hit = [x for x in m.findChildren(QPushButton) if x.isVisible()] if m is not None else []
            if not hit:
                return QTimer.singleShot(50, lambda: go(left - 1)) if left else None
            said.extend(x.text() for x in hit); one = next((x for x in hit if x.text() == what), None)
            if one is not None:
                QTest.mouseClick(one, Qt.LeftButton)
            elif isinstance(what, str):
                m.reject()
            else:
                QTest.keyClick(m, what)
        QTimer.singleShot(60, go); return said
    with _English():
        src = Path(b.file(pages_doc(3, "PAGE "), "หน้า 3.pdf")); w = b.win(); w._ask = lambda d: ask(w, d); w.load(str(src)); w.show(); b.pump(60)
        for what, left in (("Cancel", 3), (Qt.Key_Return, 3), (Qt.Key_Escape, 3), ("Delete pages", 2), (Qt.Key_Delete, 1)):
            said = answer(what); w.delete_pages(); b.pump(40)
            if w.doc.page_count != left or said != ["Delete pages", "Cancel"]:
                bad.append(f"delete a page, {what}: {w.doc.page_count} pages left ({left}), buttons {said}")
        for what in ("Overwrite", "Cancel", "Save as a new file"):
            w.undo(); _edit(w, what); other = pages_doc(1, "COLLEAGUE ").tobytes(); src.write_bytes(other); new = b.dir / f"new {what}.pdf"
            with _Desk(b) as k:
                k.name = new; said = answer(what); w.save(); b.pump(40)
            got = _words(src); ok = {"Overwrite": "Overwrite" in got and not w.dirty, "Cancel": "COLLEAGUE" in got and w.dirty and not new.exists(), "Save as a new file": "COLLEAGUE" in got and new.exists() and w.path == new}[what]
            if not ok or said != ["Save as a new file", "Overwrite", "Cancel"]:
                bad.append(f"file changed by someone else, {what}: {got!r}, unsaved {w.dirty}, buttons {said}")
        gone = str(b.dir / "งาน หน้า 9.pdf"); recent.add(gone); said = answer("Remove from list"); w.open_recent(gone)
        if any(p == gone for p, _t in recent.items()) or said != ["Remove from list", "Keep"]:
            bad.append(f"file gone, remove from the list: still there {any(p == gone for p, _t in recent.items())}, buttons {said}")
        for role in (QMessageBox.AcceptRole, QMessageBox.ActionRole, QMessageBox.DestructiveRole):
            m = QMessageBox(QMessageBox.Information, "PDFThai", "x"); m.addButton(i18n.tr("ปิด"), QMessageBox.RejectRole); mine = m.addButton(i18n.tr("เปิดโฟลเดอร์"), role); said = answer(i18n.tr("เปิดโฟลเดอร์")); ask(w, m)
            if m.clickedButton() is not mine:
                bad.append(f"{role}: the button that was pressed is not recognised, buttons {said}")
        for st in w._states():
            st.dirty = False
    return not bad, "; ".join(bad)[:900] or "ok"


@check("the name typed for a new PDF always ends in .pdf (BL 01.26), and a file that has that name is not replaced without asking: save as, another file, take pages out")
def _(b):
    bad = []; src = Path(_page_with(b, "org.pdf", "ORIG", "TWO"))
    with _Desk(b) as k:
        for n, run in enumerate(("save_as", "save_another", "extract_pages")):
            b.close(); w = b.win(); w.load(str(src)); _edit(w, "MINE"); k.name = b.dir / f"BL {n}.26"; real = b.dir / f"BL {n}.26.pdf"; real.write_bytes(b"old"); k.yes = False; k.said.clear(); getattr(w, run)(); b.pump(80)
            if real.read_bytes() != b"old" or len(k.said) != 1 or real.name not in k.said[0] or _names(w) != ["org.pdf"] or k.name.exists():
                bad.append(f"{run}, answer no: asked {k.said}, {_names(w)}")
            k.yes = True; k.said.clear(); getattr(w, run)(); b.pump(80)
            if real.read_bytes() == b"old" or "ORIG" not in _words(real) or len(k.said) != 1 or k.name.exists():
                bad.append(f"{run}, answer yes: asked {k.said}")
            k.name = b.dir / f"NEW {n}.PDF"; k.said.clear(); w.tabs.setCurrentIndex(0); getattr(w, run)(); b.pump(80)
            if not k.name.exists() or k.said:
                bad.append(f"{run}, .PDF: asked {k.said}")
            for st in w._states():
                st.dirty = False
    return not bad, "; ".join(bad)[:900] or "ok"


@check("About shows who made the program; the menu of the Save button has all four ways to save, in both languages")
def _(b):
    from . import i18n
    bad, old = [], i18n.LANG
    try:
        with _Desk(b) as k:
            for lang in ("th", "en"):
                i18n.LANG = lang; w = b.win(pages_doc(1)); k.said.clear(); w.a_about.trigger(); shown = i18n.tr(k.said[0]) if k.said else ""
                if "Created by Teerawat P." not in shown.split("\n") or b.main.VERSION not in shown or lang == "en" and i18n._THAI.search(shown):
                    bad.append(f"{lang} about: {shown!r}")
                if [a for a in w.save_menu.actions()] != [w.a_save, w.a_saveas, w.a_saveother, w.a_saveall] or not all(a.isEnabled() for a in w.save_menu.actions()):
                    bad.append(f"{lang} menu: {[a.text() for a in w.save_menu.actions()]}")
                if lang == "en" and (i18n.tr(w.a_saveother.text()), i18n._THAI.search(w.a_saveother.toolTip())) != ("Save as another file…", None):
                    bad.append(f"name: {w.a_saveother.text()!r}, {w.a_saveother.toolTip()!r}")
    finally:
        i18n.LANG = old
    return not bad, "; ".join(bad)[:600] or "ok"


@check("update: while someone else has the program open from the same folder nothing is replaced, the program opens with a clear message and the rest is installed next time; it never tries again and again by itself")
def _(b):
    import sys
    from . import i18n, updater as U
    main, bad, ran, argv, old = b.main, [], [], sys.argv[:], i18n.LANG; base = b.dir / "program"; stage = base / U.UPDATE_DIR
    keep = [(o, n, getattr(o, n)) for o, n in ((U, "app_dir"), (main, "app_dir"), (U, "can_self_update"), (U, "apply_and_restart"))]

    def start(version, left, *args):
        """เปิดโปรแกรมตอนที่ _update มีไฟล์เหลืออยู่ left ไฟล์ -> (เปิดต่อไหม, ข้อความ, สั่งติดตั้งไหม)."""
        stage.mkdir(parents=True, exist_ok=True); (stage / "_version.txt").write_text(version)
        for k in range(left):
            (stage / f"{k}.dll").write_bytes(b"x")
        ran.clear(); sys.argv = ["PDFThai.exe", *args]; go, told = main._startup_update([])
        return go, told, len(ran)
    try:
        U.app_dir = main.app_dir = lambda: base; U.can_self_update = lambda: True; U.apply_and_restart = lambda restart=True: ran.append(restart)
        for name, version, args in (("downloaded, not installed", "999.0.0", ()), ("half installed: the program itself is new already", main.VERSION, ())):
            if (got := start(version, 2, *args)) != (False, None, 1):
                bad.append(f"{name}: {got}")
        go, told, n = start("999.0.0", 2, "--updated", "a.pdf"); i18n.LANG = "en"; said = i18n.tr("[เตือน] " + (told or "")); i18n.LANG = old
        if not go or n or "999.0.0" not in (told or "") or i18n._THAI.search(said) or "[Warning]" not in said or sys.argv != ["PDFThai.exe", "a.pdf"] or not (stage / "1.dll").exists():
            bad.append(f"just tried: opens {go}, installs {n}, says {said!r}, {sys.argv}")
        for p in stage.glob("*.dll"):
            p.unlink()
        if (got := start(main.VERSION, 0, "--updated")) != (True, None, 0) or stage.exists():
            bad.append(f"all files are in place, only the empty folder was left: {got}, still there: {stage.exists()}")
        w = b.win(); w.tell_updated(); one = w.state_label.text(); w.state_label.setText("-"); w.tell_updated()
        if main.VERSION not in one or w.state_label.text() != "-":
            bad.append(f"after an update: {one!r}")
    finally:
        i18n.LANG = old; sys.argv = argv; [setattr(o, n, f) for o, n, f in keep]
    s = U.make_script("PDFThai.exe", True).split("\r\n"); at = lambda t: next((i for i, x in enumerate(s) if t in x), -1)
    if not -1 < at("geq") < at("robocopy") < at("errorlevel 8") < at("rmdir") < s.index(":start") < at("--updated") or "goto start" not in s[at("errorlevel 8")] or "goto start" not in s[at("geq")]:
        bad.append(f"script: {s}")
    return not bad, "; ".join(bad)[:900] or f"says {said[:60]!r}"


@check("update check: when GitHub says too many questions (a whole office behind one address) the newest version is found on the release page, same file and size; another failure is still told")
def _(b):
    import io, json, urllib.error
    from . import updater as U
    keep, asked, bad = U.urllib.request.urlopen, [], []; tag, asset = f"{U.SITE}/tag/v9.8.7", f"{U.SITE}/download/v9.8.7/{U.ASSET}"

    class Answer(io.BytesIO):
        def __init__(self, url, body=b"", status=200, **head):
            super().__init__(body); self.url, self.status, self.headers = url, status, {k.replace("_", "-"): v for k, v in head.items()}

        def geturl(self):
            return self.url

    def web(code, page=tag, part=True):
        def urlopen(req, timeout=None, context=None):
            asked.append(req.full_url)
            if req.full_url == U.API:
                if code != 200:
                    raise urllib.error.HTTPError(U.API, code, "rate limit exceeded", {}, None)
                return Answer(U.API, json.dumps({"tag_name": "v9.8.7", "assets": [{"name": U.ASSET, "browser_download_url": asset, "size": 4321}], "html_url": tag}).encode())
            if req.full_url == f"{U.SITE}/latest":
                return Answer(page)
            if req.full_url != asset or req.get_header("Range") != "bytes=0-0":
                raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)
            return Answer("https://store/x", b"x", 206, Content_Range="bytes 0-0/4321") if part else Answer("https://store/x", b"x" * 9, Content_Length="4321")
        return urlopen
    try:
        for code, part in ((200, True), (403, True), (429, True), (503, False)):
            asked.clear(); U.urllib.request.urlopen = web(code, part=part); r = U.latest_release()
            if r is None or (r.version, r.url, r.size, r.page) != ("9.8.7", asset, 4321, tag) or (code == 200) != (asked == [U.API]):
                bad.append(f"{code}: {r}, asked {asked}")
        U.urllib.request.urlopen = web(403, page=U.SITE); r = U.latest_release()       # ยังไม่มีรุ่นไหนปล่อยเลย
        if r is not None:
            bad.append(f"no release: {r}")
        U.urllib.request.urlopen = web(403, page=f"{U.SITE}/tag/v1.2.3")               # มีรุ่นแต่ไม่มีไฟล์
        try:
            bad.append(f"no file: {U.latest_release()}")
        except OSError as e:
            if "404" not in str(e):
                bad.append(f"no file: {e}")
    finally:
        U.urllib.request.urlopen = keep
    return not bad, "; ".join(bad)[:700] or "asked the API, then the release page"


@check("a badly damaged file: pages that fell out of the page list are found again in their old place, a deleted page is not brought back, missing or half-read page content is told in words, an edit on such a page shows and is saved; nothing left = said so")
def _(b):
    import re
    from .i18n import tr
    pymupdf.TOOLS.mupdf_display_errors(False)
    bad = []
    whole = pages_doc(3, "PAGE ").tobytes(); tree = next(m for m in re.finditer(rb"/Kids\s*\[([^\]]*)\]", whole)); refs = re.findall(rb"\d+ 0 R", tree[1]); wrong = lambda r: b"0" * (len(r) - 4) + b" 0 R"
    long = pymupdf.open(); p = long.new_page(); [p.insert_text((40, 40 + 2 * i), f"LINE {i * i * 7919 % 99991}", fontsize=8) for i in range(380)]; p.clean_contents(); full = len(" ".join(p.get_text().split())); long = long.tobytes(deflate=True)
    body = max(re.finditer(rb"stream\r?\n(.*?)endstream", long, re.S), key=lambda m: len(m[1]) if b"/Length1" not in long[max(0, m.start() - 200):m.start()] else 0); mid = body.start(1) + len(body[1]) // 2
    one = pages_doc(1, "PAGE "); x = one[0].get_contents()[0]; one.xref_set_key(one[0].xref, "Contents", f"[{x} 0 R]"); one = re.sub(rb"/Contents\s*\[\s*%d 0 R" % x, lambda m: m[0].replace(b"%d 0 R" % x, b"%d9 0 R" % x), one.tobytes())
    lost, bare = whole.replace(tree[0], tree[0].replace(refs[1], wrong(refs[1]))), whole.replace(tree[0], b"/Kidz" + tree[0][5:])
    for what, data, pages, told in (("one page fell out", lost, ["PAGE 1", "PAGE 2", "PAGE 3"], "[เตือน]"), ("the list is unreadable", bare, ["PAGE 1", "PAGE 2", "PAGE 3"], "[เตือน]"),
                                    ("no list at all", re.sub(rb"/Pages (\d+ 0 R)", rb"/Pagez \1", bare), ["PAGE 1", "PAGE 2", "PAGE 3"], "[ไฟล์เสียหนัก]"),
                                    ("content missing", one, [""], "[เตือน]"), ("content breaks off", long[:mid] + b"\xff\0\xff" + long[mid + 3:], None, "[เตือน]"), ("nothing left", re.sub(rb"/Type\s*/Page\b", b"/Type/Pugs", bare), [], "")):
        f = Path(b.file(pages_doc(1), "broken.pdf")); f.write_bytes(data); w = b.win()
        with _Desk(b) as k:
            w.load(str(f)); b.pump(60)
            if not pages and pages is not None:
                if _names(w) or not any(tr("ไฟล์เสียเกินกว่าจะกู้") in s for s in k.said):
                    bad.append(f"{what}: tabs {_names(w)}, said {k.said}")
                w.close(); continue
            got = [" ".join(p.get_text().split()) for p in w.doc]
            if (got != pages if pages else not 60 < len(got[0]) < full) or not w.state_label.text().startswith(tr(told)) or not w.dirty:
                bad.append(f"{what}: pages {[g[:40] for g in got]}, told {w.state_label.text()!r}")
            _edit(w, "EDITED"); k.said.clear(); w.save(); q = pymupdf.open("pdf", f.read_bytes())
            if "EDITED" not in q[0].get_text() or q.page_count != len(got) or k.said:
                bad.append(f"{what}: saved {q[0].get_text()[-60:]!r}, {q.page_count} pages, said {k.said}")
        for s in w._states():
            s.dirty = False
        w.close()
    from .repair import open_pdf
    d = pages_doc(3, "PAGE "); gone = d.page_xref(2); d.xref_set_key(int(d.xref_get_key(d.pdf_catalog(), "Pages")[1].split()[0]), "Kids", f"[{d.page_xref(0)} 0 R 9999 0 R]"); d.xref_set_key(int(d.xref_get_key(d.pdf_catalog(), "Pages")[1].split()[0]), "Count", "2")
    f.write_bytes(d.tobytes()); r = open_pdf(str(f)); got = [" ".join(p.get_text().split()) for p in r.doc]        # หน้า 2 กับหน้า 3 (ลบแล้ว) ต่างก็ไม่มีใครชี้ถึง: ไม่รู้ว่าอันไหน
    if got != ["PAGE 1"] or r.lost != 1:
        bad.append(f"deleted page: {got}, lost {r.lost}")
    d = pages_doc(1, "PAGE "); x = d.get_new_xref(); d.update_object(x, "<<>>"); d.update_stream(x, b"", compress=False); d.xref_set_key(x, "Filter", "/FlateDecode")       # ชิ้นเนื้อหาว่างเปล่า: ไฟล์ปกติ
    d.xref_set_key(d[0].xref, "Contents", f"[{d[0].get_contents()[0]} 0 R {x} 0 R]"); f.write_bytes(d.tobytes()); r = open_pdf(str(f))
    if r.repaired or r.holes or "PAGE 1" not in r.doc[0].get_text() or len(r.doc[0].get_contents()) != 2:
        bad.append(f"an empty piece of content is called damage: {r.repaired}, {r.log}, {r.doc[0].get_contents()}")
    return not bad, "; ".join(bad)[:1200] or "6 kinds of damage"
