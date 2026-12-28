"""เทสต์: OCR ไม่วางข้อความซ้ำกับที่หน้ามีอยู่แล้ว และไม่วางผลเก่าลงหน้าที่ถูกแก้ระหว่างอ่าน."""
from __future__ import annotations

from collections import Counter

import pymupdf

from . import ocr
from .selftest_gui import Fakes, check
from .selftest_page import _text

W, H = 595, 842


def _picture(rows, w=W, h=H) -> pymupdf.Pixmap:
    d = pymupdf.open(); p = d.new_page(width=w, height=h)
    for x, y, t in rows:
        _text(p, x, y, t, 14)
    return p.get_pixmap(dpi=200)


def turned(d, rot=90) -> pymupdf.Document:
    """หน้าเดียวกันแต่เนื้อนอนตะแคงอยู่ในไฟล์. rot=90 = ไฟล์สั่งหมุนไว้ให้ตาเห็นตรง, 0 = ตาเห็นตะแคง."""
    q = pymupdf.open(); p = q.new_page(width=d[0].rect.height, height=d[0].rect.width); p.show_pdf_page(p.rect, d, 0, rotate=90); p.set_rotation(rot)
    return pymupdf.open("pdf", q.tobytes())


def scan(rows, typed=()) -> pymupdf.Document:
    """หน้าสแกน (rows อยู่ในภาพ) ที่มีข้อความจริงพิมพ์ทับ (typed)."""
    d = pymupdf.open(); p = d.new_page(width=W, height=H); p.insert_image(p.rect, pixmap=_picture(rows))
    for x, y, t in typed:
        _text(p, x, y, t, 14)
    return pymupdf.open("pdf", d.tobytes())


def mixed(rows) -> pymupdf.Document:
    """หน้าที่มีข้อความจริงอยู่แล้ว + รูปที่มีตัวหนังสือ (rows นับจากมุมรูป)."""
    d = pymupdf.open(); p = d.new_page(width=W, height=H)
    for k in range(4):
        _text(p, 60, 60 + 16 * k, f"Real text on the page number {k}")
    p.insert_image(pymupdf.Rect(0, 200, W, 560), pixmap=_picture(rows, W, 360))
    return pymupdf.open("pdf", d.tobytes())


def words(page) -> Counter:
    return Counter(w[4] for w in page.get_text("words"))


def _reading(w):
    return getattr(w, "_auto_ocr_worker", None)


def _settle(b, w):
    """รอจน OCR อัตโนมัติหยุดจริง (อ่านจบแล้วอาจเริ่มอ่านใหม่)."""
    still = lambda: _reading(w) is None and (b.pump(300), _reading(w) is None)[1]
    return b.until(still, 40)


@check("text that is already on a scanned page is not laid on it a second time by OCR: by itself in Edit mode, with the button, in Compare, on a turned page; a printed label on the same row is read")
def _(b):
    from .paths import find_tessdata, find_tesseract_exe
    td, exe = find_tessdata(), find_tesseract_exe(); bad = []
    if not (td and exe):
        return False, "no tesseract"
    rows, typed = [(60, 200, "Shipper"), (60, 260, "Delivery order")], [(116, 200, "TYPED 77")]
    want = Counter(["Shipper", "Delivery", "order", "TYPED", "77"])
    small = pymupdf.open(); p = small.new_page(width=W, height=H); _text(p, 60, 100, "Normal text here"); pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 20, 20))
    pix.set_rect(pix.irect, (10, 90, 200)); p.insert_image(pymupdf.Rect(300, 450, 360, 510), pixmap=pix)
    once = scan([(60, 200, "INVOICE")])          # อ่านแล้วได้ข้อความสั้น: หน้ายังนับเป็นหน้าสแกน เปิดใหม่ต้องไม่ได้อีกชุด
    ocr.add_ocr_layer(once[0], ocr.ocr_png_lines(ocr.page_scan_png(once[0]), td, exe))
    for name, d, need in (("typed on a scan", scan(rows, typed), want), ("typed on a turned scan", turned(scan(rows, typed)), want),
                          ("short text and a picture", small, words(small[0])), ("read before", once, Counter(["INVOICE"]))):
        data = d.tobytes(); w = b.win(pymupdf.open("pdf", data), size=(1100, 900), mode="edittext")
        if not _settle(b, w) or words(w.doc[0]) != need:
            bad.append(f"{name}, by itself: {dict(words(w.doc[0]))}")
        if need is not want and w.history:
            bad.append(f"{name}: nothing to add, but the file counts as changed")
        b.close(); e = pymupdf.open("pdf", data); reads = ocr.read_pages([e], td, exe)[0]; whole = ocr.reads_text(e, reads); ocr.apply_reads(e, reads)
        if words(e[0]) != need or Counter(whole.split()) != need:
            bad.append(f"{name}, button: {dict(words(e[0]))}, as text {whole!r}")
    w = b.win(scan(rows, typed)); w.load(b.file(scan(rows, [(116, 200, "TYPED 78")]), "other.pdf")); b.pump(60); c = w.compare_files()
    if not b.until(lambda: c.result is not None, 40):
        bad.append("compare did not finish")
    else:
        got = [(x.kind, x.a_text if hasattr(x, "a_text") else "") for x in c.result.changes]
        if len(got) != 1 or c.result.unread_a or c.result.unread_b:
            bad.append(f"compare: {got} {c.result.unread_a} {c.result.unread_b}, {[c.list.item(i).text() for i in range(c.list.count())]}")
    c.close()
    return not bad, "; ".join(bad)[:900] or "each word once"


@check("a page changed while automatic OCR is reading it: a secret that was blacked out does not come back hidden in the file, a turned page or a moved picture is read again as it is now, undo gives the text back")
def _(b):
    from PySide6.QtWidgets import QMessageBox
    bad = []; secret = "987654321"
    rows = [(60, 100, "Public line of the paper"), (60, 200, f"Secret number {secret}")]
    top = pymupdf.Rect(40, 178, W - 40, 212)
    with Fakes(b) as fk:
        QMessageBox.warning = staticmethod(lambda _w, _t, s, *a, **k: (fk.seen.append(s), QMessageBox.Yes)[1])
        for kind, make, box in (("scan", lambda: scan(rows), top), ("picture", lambda: mixed(rows), top + (0, 200, 0, 200))):
            for what in ("black out", "black out, undo", "turn", "type"):
                w = b.win(turned(make(), 0) if what == "turn" else make(), size=(1100, 900)); w.set_mode("edittext"); st = w.cur
                if not b.until(lambda: _reading(w) is not None, 5):
                    bad.append(f"{kind}: not read by itself"); b.close(); continue
                job = _reading(w)
                if what.startswith("black"):
                    w._on_page_action("redact", 0, box)
                if what.endswith("undo"):
                    w.undo()
                if what == "turn":
                    w.rotate(90)
                if what == "type":              # ข้อความใหม่บนที่ว่าง: ผลที่อ่านได้ยังใช้ได้ ไม่ต้องอ่านใหม่
                    w._snapshot(); _text(w.doc[0], 60, 700, "A new line that is typed while reading"); w._changed("พิมพ์เพิ่ม", rebuild=False, pages=[0])
                early = _reading(w) is job; told = []; empty = {"lines": []} if kind == "scan" else {"found": []}
                if w._ocr_stale(job, st, 0, **empty) != (what in ("black out", "turn")):      # อ่านไม่ได้อะไรเลยจากหน้าเดิม
                    bad.append(f"{kind}, {what}: nothing was read, page is taken as {'the same' if what in ('black out', 'turn') else 'changed'}")
                keep, w._ocr_reread = w._ocr_reread, lambda *a: (keep(*a), told.append(w.state_label.text()))
                if not _settle(b, w):
                    bad.append(f"{kind}, {what}: still reading")
                n = words(w.doc[0]); gone = what == "black out"
                if not early or n["Public"] != 1 or n[secret] != (0 if gone else 1):
                    bad.append(f"{kind}, {what}: in time {early}, public {n['Public']}, secret {n[secret]}")
                if bool(told) != (what in ("black out", "turn")) or told and "OCR" not in told[0]:
                    bad.append(f"{kind}, {what}: told {told}")
                page = ocr.seen(w.doc[0]); at = page.search_for("Public"); shot = page.get_pixmap(clip=at[0]) if at else None      # ข้อความล่องหนต้องอยู่ตรงตัวหนังสือในภาพ
                if shot is None or shot.is_unicolor or not (at[0].width > at[0].height):
                    bad.append(f"{kind}, {what}: not on its letters {at}")
                if gone and secret.encode() in b"".join(w.doc.xref_stream(x) or b"" for x in range(1, w.doc.xref_length()) if w.doc.xref_is_stream(x)):
                    bad.append(f"{kind}: the secret is in the file")
                st.dirty = False; b.close()
    return not bad, "; ".join(bad)[:900] or "scan and picture"


@check("converting a picture to text while automatic OCR of the page ends or goes on: the window stays locked until the picture is read, the text lands in the file it came from; the card of an OCR that still reads comes back")
def _(b):
    import threading
    from types import SimpleNamespace as NS
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QDialog
    from . import scan2text, scandialog
    from .i18n import tr
    from .objects import image_objects
    d = pymupdf.open(); d.new_page(width=W, height=H).insert_image(pymupdf.Rect(40, 200, 555, 512), pixmap=_picture([(60, 100, "Shipper")], W, 360)); part = d.tobytes()
    main, bad = b.main, []; real = scan2text.recognize_pix, scan2text.apply, scandialog.ScanTextDialog, main._run, main.OcrEta.learn; main.OcrEta.learn = staticmethod(lambda *a: None)
    try:
        for case in ("OCR ends", "OCR goes on", "file edited", "other tab"):
            gate, seen, put = threading.Event(), [], []; w = b.win(scan([(60, 200, "OTHER")]), size=(1100, 900)); w.load(b.file(pymupdf.open("pdf", part), "scan.pdf")); st = w.cur
            main._run = lambda t: t; w.set_mode("edittext"); b.until(lambda: _reading(w) is not None, 5); job = _reading(w); main._run = real[3]       # OCR อัตโนมัติที่เทสต์กำหนดเองว่าจบเมื่อไร
            if job is None or not w.busy_active() or w.busy.modal:
                bad.append(f"{case}: automatic OCR did not start"); continue

            def read(_pix, obj, *_a, gate=gate):
                gate.wait(20); return NS(obj=obj, segments=[1])

            def dialog(*_a, case=case, w=w, st=st):
                if case == "file edited":
                    w._snapshot(st); w._changed("edited meanwhile", rebuild=False, pages=[0], st=st)
                if case == "other tab":
                    w.tabs.setCurrentIndex(0)
                return NS(result_values=lambda: (["TEXT"], (None, None), False))
            scan2text.recognize_pix, scandialog.ScanTextDialog = read, dialog; scan2text.apply = lambda page, *_a, put=put: (put.append(page.parent), (page, 1))[1]; w._ask = lambda _d: QDialog.Accepted

            def midway(case=case, w=w, st=st, job=job, gate=gate, seen=seen):
                if case != "OCR goes on":
                    job.done.emit(st, 0, [{"text": "READ BY OCR", "bbox": (250, 330, 900, 400), "block": 0}], "")
                seen.append((w.busy_active() and w.busy.modal, w.cur is st)); gate.set()
            QTimer.singleShot(150, w, midway); w._scan_to_text(0, image_objects(st.doc[0])[:1])
            if seen != [(True, True)]:
                bad.append(f"{case}: while the picture is read (locked, same tab) = {seen}")
            if [d is st.doc for d in put] != ([] if case == "file edited" else [True]):
                bad.append(f"{case}: text put in {['its file' if d is st.doc else 'another file' for d in put]}")
            if (tr("[ไม่ได้แปลง]") in tr(w.state_label.text())) != (case == "file edited"):
                bad.append(f"{case}: said {w.state_label.text()!r}")
            if (w.busy_active() and not w.busy.modal and w._busy_owner is job) != (case == "OCR goes on"):
                bad.append(f"{case}: card of the automatic OCR shown = {w.busy_active()}")
            w._stop_ocr(job); w._auto_ocr_worker = st.ocr_worker = None; w._auto_ocr = lambda: None
            if w.busy_active():
                bad.append(f"{case}: a card is left")
            for x in w._states():
                x.dirty = False
            w.close()
    finally:
        scan2text.recognize_pix, scan2text.apply, scandialog.ScanTextDialog, main._run, main.OcrEta.learn = real
    return not bad, "; ".join(bad)[:900] or "4 cases"
