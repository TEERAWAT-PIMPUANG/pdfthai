"""ทดสอบของที่อยู่บนหน้า (docs/LESSONS.md กฎข้อ 15-16): คอมเมนต์ ลิงก์ ช่องฟอร์ม รูป และหน้าที่หมุน/ครอบตัด
แก้อย่างหนึ่งแล้ว อย่างอื่นต้องไม่หาย ไม่เคลื่อน ไม่เปลี่ยนหน้าตา. ข้อมูลสมมติเท่านั้น. ลงทะเบียนต่อท้าย core/selftest_gui.py
"""
from __future__ import annotations

import tempfile

import pymupdf

from . import textbox as TB
from .selftest_gui import _drop, check, latin_font, pages_doc, sarabun

W, H = 520, 740                # ขนาดหน้าที่ใช้เทียบ (ตามที่ตาเห็น)
KINDS = ("highlight", "underline", "strike", "squiggly", "square", "circle", "line", "pen", "polygon", "note", "box", "own", "stamp", "file", "link",
         "field", "redact")


# ---------------------------------------------------------------- ตัวช่วย
def _norm(s: str) -> str:
    """Arial บน Windows: ช่องว่าง = NBSP, ขีด = U+00AD."""
    return s.replace("\xa0", " ").replace("\xad", "-")


def _text(p, x, y, s, size=12):
    p.insert_text((x, y), s, fontname="ar", fontfile=latin_font(), fontsize=size)


def _pic(w=90, h=60, alpha=False) -> pymupdf.Pixmap:
    """รูปที่ทุกมุมต่างกัน: แดงมุมซ้ายบน เขียวมุมขวาล่าง พื้นน้ำเงิน."""
    px = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, w, h), False); px.set_rect(px.irect, (40, 90, 200))
    px.set_rect(pymupdf.IRect(0, 0, w // 3, h // 3), (200, 60, 40)); px.set_rect(pymupdf.IRect(w * 2 // 3, h * 2 // 3, w, h), (30, 160, 60))
    if alpha:
        px = pymupdf.Pixmap(px, 1); px.set_alpha(bytes((255 if (i // w) % 20 < 10 else 60) for i in range(w * h)))
    return px


def put(p, kind: str, r, text: str) -> None:
    """วางของชนิดหนึ่งทับกรอบ r แบบที่โปรแกรมอื่นวางมา (own = กล่องของโปรแกรมนี้)."""
    r = pymupdf.Rect(r)
    if kind == "link":
        return p.insert_link({"kind": pymupdf.LINK_URI, "from": r, "uri": "http://example.com/" + text})
    if kind == "field":
        f = pymupdf.Widget(); f.field_name, f.field_type, f.rect = "F" + text, pymupdf.PDF_WIDGET_TYPE_TEXT, r
        f.field_value, f.text_fontsize = text, 10
        p.add_widget(f); return
    if kind == "own":
        TB.add_textbox(p, r, text, TB.TBStyle(size=9, font_name="Sarabun", font_path=sarabun())); return
    a = {"highlight": lambda: p.add_highlight_annot(r), "underline": lambda: p.add_underline_annot(r), "strike": lambda: p.add_strikeout_annot(r),
         "squiggly": lambda: p.add_squiggly_annot(r), "square": lambda: p.add_rect_annot(r), "circle": lambda: p.add_circle_annot(r),
         "line": lambda: p.add_line_annot(r.bl, r.br), "pen": lambda: p.add_ink_annot([[tuple(r.tl), tuple(r.br), tuple(r.tr)]]),
         "polygon": lambda: p.add_polygon_annot([r.tl, r.tr, r.br]), "note": lambda: p.add_text_annot(r.tl, text),
         "box": lambda: p.add_freetext_annot(r, text, fontsize=9, text_color=(0, 0, 0.8), fill_color=(1, 1, 0.8), border_width=1),
         "stamp": lambda: p.add_stamp_annot(r, 0), "file": lambda: p.add_file_annot(r.tl, text.encode(), text + ".txt"),
         "redact": lambda: p.add_redact_annot(r)}[kind]()
    if kind != "redact":
        a.set_info(content=text); a.update()


def marks(p) -> list[tuple]:
    """ของทุกชิ้นบนหน้าที่ไม่ใช่เนื้อหน้า: (ชนิด, ข้อความ, กรอบ + จุดมุมของเส้น, หน้าตาที่เก็บในไฟล์)."""
    d, out = p.parent, [("Link", x.get("uri", ""), tuple(x["from"]), b"") for x in p.get_links()]
    for x in [*(p.annots() or []), *(p.widgets() or [])]:
        ap = d.xref_get_key(x.xref, "AP/N"); is_field = isinstance(x, pymupdf.Widget); at = [] if is_field or x.type[1] == "FreeText" else x.vertices or []
        at = [q for v in at for q in (v if isinstance(v[0], (tuple, list)) else [v])]                 # ปากกา = หลายเส้น เส้นละหลายจุด
        out.append(("Field" if is_field else x.type[1], str(x.field_value) if is_field else x.info.get("content") or "", (*x.rect, *(c for q in at for c in q)),
                    d.xref_stream(int(ap[1].split()[0])) if ap[0] == "xref" else b""))
    return sorted((k, t, tuple(round(v, 1) for v in r), look) for k, t, r, look in out)


def _same(a: list, b: list, dx=0.0, dy=0.0, tol=0.3) -> bool:
    return len(a) == len(b) and all(p[:2] == q[:2] and p[3] == q[3] and len(p[2]) == len(q[2])
                                    and max(abs(v - u - (dy if k % 2 else dx)) for k, (u, v) in enumerate(zip(p[2], q[2]))) <= tol for p, q in zip(a, b))


def _raw(doc) -> str:
    """ทุกอย่างในไฟล์ที่บันทึก (ถอดการบีบอัดแล้ว) + สิ่งที่โปรแกรมอ่านได้."""
    d = pymupdf.open("pdf", doc.tobytes(garbage=3)); out = []
    for x in range(1, d.xref_length()):
        out.append(d.xref_object(x))
        if d.xref_is_stream(x):
            out.append((d.xref_stream(x) or b"").decode("latin-1"))
    for p in d:
        out += [p.get_text(), str([a.info for a in p.annots()]), str([(f.field_name, f.field_value) for f in p.widgets()])]
    return "\n".join(out)


def _diff(a: pymupdf.Pixmap, b: pymupdf.Pixmap) -> int:
    from .upright import _differ
    return _differ(a, b)


def _look(p) -> pymupdf.Pixmap:
    from .upright import _look
    return _look(p)


def _words(p) -> list[tuple]:
    m = p.rotation_matrix
    return sorted((_norm(c[4]), *(round(v / 2) for v in (pymupdf.Rect(c[:4]) * m).normalize().tl)) for c in p.get_text("words"))


class Hand:
    """เมาส์และแป้นพิมพ์จริงบนหน้าแรก: พิกัดเป็น pt ตามที่ตาเห็น."""

    def __init__(self, b, w):
        self.b, self.w = b, w

    def at(self, x, y):
        from PySide6.QtCore import QPoint
        z = self.w.viewer.zoom
        return QPoint(round(x * z), round(y * z))

    def click(self, x, y):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        QTest.mouseMove(self.w.viewer.pages[0], self.at(3, 3)); QTest.mouseMove(self.w.viewer.pages[0], self.at(x, y)); self.b.pump(8)
        QTest.mouseClick(self.w.viewer.pages[0], Qt.LeftButton, Qt.NoModifier, self.at(x, y)); self.b.pump(25)

    def drag(self, a, q):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        pw, s, e = self.w.viewer.pages[0], self.at(*a), self.at(*q)
        QTest.mouseMove(pw, self.at(3, 3)); QTest.mouseMove(pw, s); self.b.pump(8); QTest.mousePress(pw, Qt.LeftButton, Qt.NoModifier, s)
        for k in (0.3, 0.7, 1):
            QTest.mouseMove(pw, s + (e - s) * k); self.b.pump(4)
        QTest.mouseRelease(pw, Qt.LeftButton, Qt.NoModifier, e); self.b.pump(25)

    def key(self, k, mod=None):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        QTest.keyClick(self.w.viewer.pages[0], getattr(Qt, k), mod or Qt.NoModifier); self.b.pump(20)

    def type(self, s, end=False):
        from PySide6.QtGui import QTextCursor
        e = self.w.viewer.inline
        if not self.w.viewer.inline_active():
            raise ValueError("nothing to type in: " + self.w.state_label.text())
        if hasattr(e, "set_text"):
            e.set_text(s)
        else:
            ed = e if hasattr(e, "insertPlainText") else e.edit
            if end:
                ed.moveCursor(QTextCursor.End)
            ed.insertPlainText(s)
        self.b.pump(8); self.w.viewer.finish_inline(); self.b.pump(30)

    def mode(self, m):
        self.w.set_mode(m); self.b.pump(8)


# ---------------------------------------------------------------- คอมเมนต์ / ลิงก์ / ฟอร์ม เหนือข้อความของหน้า
@check("page text under comments, links, form fields and waiting black-out marks: edit, delete or move it and every one of them stays as it was")
def _(b):
    bad = []; d = pymupdf.open()
    for kind in KINDS:
        p = d.new_page(width=420, height=300)
        for k in range(3):
            _text(p, 60, 80 + 40 * k, f"Line {k} word here")
        r = p.search_for("Line 1 word here")[0]; put(p, kind, r if kind != "field" else (r.x0 + 60, r.y0 - 1, r.x1 + 90, r.y1 + 1), "MARK")       # ช่องฟอร์มที่บังทั้งบรรทัด: คลิกแล้วเป็นช่อง ไม่ใช่ข้อความ
    src = d.tobytes()
    for op in ("edit", "delete", "move"):
        w = b.win(pymupdf.open("pdf", src), mode="edittext")
        for i, kind in enumerate(KINDS):
            was, old = marks(w.doc[i]), _norm(w.doc[i].get_text()); pa = next((x for x in w.viewer.paras_on(i) if "Line 1" in _norm(x.text)), None)
            if pa is None or _norm(pa.text) != "Line 1 word here" or not was:
                bad.append(f"{kind}: page text and comment are mixed up {pa and pa.text!r} {len(was)}"); continue
            if op == "edit":
                w._start_inline(i, pa); b.pump(10); w.viewer.inline.edit.insertPlainText("Q"); w.viewer.finish_inline()
            elif op == "delete":
                w._para_delete(i, pa)
            else:
                w._para_move(i, pa, 100, 120)
            b.pump(10); now, t = marks(w.doc[i]), _norm(w.doc[i].get_text())
            if not _same(was, now) or t == old or "Line 0 word here" not in t or "Line 2 word here" not in t:
                bad.append(f"{op} under {kind}: {[m[:3] for m in was]} -> {[m[:3] for m in now]}, text changed {t != old}")
        b.close()
    return not bad, str(bad[:6] or "ok")


@check("text pushed down by a longer paragraph takes its own comments, links and form fields along, unchanged; what is above stays")
def _(b):
    from PySide6.QtGui import QTextCursor
    d = pymupdf.open(); p = d.new_page(); bad = []; _text(p, 60, 60, "Top line"); put(p, "highlight", p.search_for("Top line")[0], "TOP"); _text(p, 60, 100, "First paragraph to edit")
    for k, kind in enumerate(KINDS):
        _text(p, 60, 140 + 36 * k, f"Row {k:02d} text"); put(p, kind, p.search_for(f"Row {k:02d} text")[0], f"M{k:02d}")
    _text(p, 300, 122, "Near line"); r = p.search_for("Near line")[0]; put(p, "link", (r.x0 - 4, r.y0 - 13, r.x1 + 4, r.y1 + 2), "NEAR")        # ลิงก์กรอบสูงกว่าบรรทัด: ไปกับบรรทัดที่มันทับ
    w = b.win(d, mode="edittext"); p = w.doc[0]; was = marks(p); row = p.search_for("Row 05 text")[0]
    pa = next(x for x in w.viewer.paras_on(0) if _norm(x.text).startswith("First")); w._start_inline(0, pa); b.pump(20); e = w.viewer.inline.edit
    e.moveCursor(QTextCursor.End); e.insertPlainText("\nsecond line added\nthird line added"); w.viewer.finish_inline(); b.pump(60)
    p = w.doc[0]; now = marks(p); dy = p.search_for("Row 05 text")[0].y0 - row.y0
    top = [m for m in was if m[1] == "TOP"], [m for m in now if m[1] == "TOP"]; low = [m for m in was if m[1] != "TOP"], [m for m in now if m[1] != "TOP"]
    if dy < 15 or not _same(*top) or not _same(*low, dy=dy, tol=0.6):
        bad.append(f"moved by {dy:.1f}: " + str([(a[:3], c[:3]) for a, c in zip(*low) if not _same([a], [c], dy=dy, tol=0.6)][:4]) + f" {len(was)} -> {len(now)}")
    w.undo(); b.pump(40)
    if not _same(was, marks(w.doc[0])):
        bad.append("undo")
    return not bad, str(bad or "ok")


@check("edit mode: a comment box is edited, dragged and deleted as a box, never as text of the page; a picture in a stamp is not a page picture")
def _(b):
    from .objects import image_objects
    bad = []
    for kind in ("own", "box"):
        d = pymupdf.open(); p = d.new_page(width=W, height=H)
        for k in range(3):
            _text(p, 60, 80 + 40 * k, f"Line {k} word here")
        put(p, kind, (250, 200, 400, 230), "BOXED"); w = b.win(d, mode="edittext", size=(1100, 900)); h = Hand(b, w)
        page = lambda: b"".join(w.doc.xref_stream(x) for x in w.doc[0].get_contents()); was = page()
        if len(w.viewer.paras_on(0)) != 3 or any("BOXED" in x.text for x in w.viewer.paras_on(0)):
            bad.append(f"{kind}: the box counts as page text")
        h.click(262, 208); e = type(w.viewer.inline).__name__
        if e not in ("TextBoxEditor", "NoteEditor"):
            bad.append(f"{kind}: click opened {e}"); b.close(); continue
        h.type("ZZ"); m = marks(w.doc[0])
        if len(m) != 1 or "ZZ" not in m[0][1] or "BOXED" not in m[0][1] or page() != was:
            bad.append(f"{kind}: after typing {[x[:3] for x in m]} page text changed {page() != was}")
        w.viewer.select_ann(None); x0, y0 = m[0][2][:2]; h.drag((x0 + 12, y0 + 9), (x0 - 60, y0 + 120)); n = marks(w.doc[0])
        if len(n) != 1 or n[0][1] != m[0][1] or not (abs(n[0][2][0] - x0 + 72) < 2 and abs(n[0][2][1] - y0 - 111) < 2) or page() != was:
            bad.append(f"{kind}: dragged {m[0][2]} -> {[x[:3] for x in n]}")
        w.viewer.select_ann(0, w.viewer.annots_on(0)[0].xref); h.key("Key_Delete")
        if marks(w.doc[0]) or page() != was or len(w.viewer.paras_on(0)) != 3:
            bad.append(f"{kind}: Delete left {[x[:3] for x in marks(w.doc[0])]}, paragraphs {len(w.viewer.paras_on(0))}")
        w.undo(); b.pump(30)
        if marks(w.doc[0]) != n:
            bad.append(f"{kind}: undo")
        b.close()
    d = pymupdf.open(); p = d.new_page(); p.insert_image(pymupdf.Rect(60, 60, 150, 120), pixmap=_pic()); p.add_stamp_annot(pymupdf.Rect(200, 200, 290, 260), stamp=_pic())
    got = [tuple(round(v) for v in o.rect) for o in image_objects(d[0])]
    if got != [(60, 60, 150, 120)]:
        bad.append(f"page pictures {got}")
    return not bad, str(bad or "ok")


@check("a text box laid over an empty form field, whatever program made it: click edits the box (not the empty field), clearing it and Delete frees the field")
def _(b):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    bad = []
    for kind in ("own", "box"):
        for mode in ("edittext", "pointer"):
            for at in ((262, 111), (330, 111)):                      # บนกล่อง และในช่องส่วนที่กล่องคลุม
                d = pymupdf.open(); p = d.new_page(width=W, height=H); f = pymupdf.Widget()
                f.field_name, f.field_type, f.rect = "F", pymupdf.PDF_WIDGET_TYPE_TEXT, pymupdf.Rect(250, 100, 420, 122); p.add_widget(f)
                put(p, kind, (255, 102, 345, 120), "Typed over"); w = b.win(d, mode=mode, size=(1100, 900)); h = Hand(b, w); tag = f"{kind}/{mode}/{at[0]}"
                h.click(*at); e = w.viewer.inline; name = type(e).__name__
                if name not in ("TextBoxEditor", "NoteEditor") or "Typed over" not in e.text().replace("\xa0", " "):
                    bad.append(f"{tag}: click opened {name}"); b.close(); continue
                h.type("AB"); m = marks(w.doc[0])
                if [x[0] for x in m] != ["Field", "FreeText"] or "AB" not in m[1][1] or m[0][1]:
                    bad.append(f"{tag}: typed {[x[:2] for x in m]}")
                h.click(*at); e = w.viewer.inline; (e if hasattr(e, "selectAll") else e.edit).selectAll()
                (e if hasattr(e, "insertPlainText") else e.edit).insertPlainText(""); w.viewer.finish_inline(); b.pump(30)
                if [x[:2] for x in marks(w.doc[0])] != [x[:2] for x in m] or "Delete" not in w.state_label.text():
                    bad.append(f"{tag}: cleared {[x[:2] for x in marks(w.doc[0])]} told {w.state_label.text()!r}")
                QTest.keyClick(QApplication.focusWidget() or w, Qt.Key_Delete); b.pump(30)
                if [x[0] for x in marks(w.doc[0])] != ["Field"]:
                    bad.append(f"{tag}: Delete left {[x[:2] for x in marks(w.doc[0])]}, focus {type(QApplication.focusWidget()).__name__}")
                h.click(*at)
                if type(w.viewer.inline).__name__ != "FieldEditor":
                    bad.append(f"{tag}: the freed field opened {type(w.viewer.inline).__name__}")
                b.close()
    return not bad, str(bad or "ok")


@check("moving a comment keeps its font, colours and arrow heads (other programs' boxes too); copying or resizing a box never shrinks it; Ctrl+arrow marks stay")
def _(b):
    from .annots import annot_items, move_annot
    bad = []; d = pymupdf.open(); p = d.new_page()
    for k, kind in enumerate(x for x in KINDS if x not in ("file", "link", "field", "redact")):
        put(p, kind, (60 + 120 * (k % 4), 60 + 90 * (k // 4), 150 + 120 * (k % 4), 95 + 90 * (k // 4)), f"M{k:02d}")
    d = pymupdf.open("pdf", d.tobytes()); p = d[0]; items = [(i.xref, i.content) for i in annot_items(p)]
    if len(items) != 13:
        bad.append(f"{len(items)} of 13 can be selected")
    for x, t in items:
        was = marks(d[0]); move_annot(d[0], x, 7, 11); now = marks(d[0])
        mine = [m for m in was if m[1] == t], [m for m in now if m[1] == t]; rest = [m for m in was if m[1] != t], [m for m in now if m[1] != t]
        if not _same(*mine, dx=7, dy=11) or not _same(*rest):
            bad.append(f"moved {t}: {[m[:3] for m in mine[0]]} -> {[m[:3] for m in mine[1]]}")
    d = pymupdf.open(); d.new_page(width=W, height=H); put(d[0], "own", (100, 100, 260, 140), "กล่อง One"); w = b.win(d, size=(1100, 900)); size = []
    for k in range(3):                                   # คัดลอกกล่องที่เพิ่งวาง ซ้ำ ๆ: ขนาดต้องเท่าเดิมทุกครั้ง
        it = w.viewer.annots_on(0)[-1]; w.copy_annot(0, it); w.paste_image_clipboard(0, pymupdf.Point(100, 200 + 100 * k)); b.pump(30)
        r = [m[2] for m in marks(w.doc[0])]; size.append(sorted({(round(q[2] - q[0]), round(q[3] - q[1])) for q in r}))
    if len(size[-1]) != 1 or len(marks(w.doc[0])) != 4:
        bad.append(f"copies have sizes {size}")
    return not bad, str(bad or "ok")


# ---------------------------------------------------------------- สแกนที่มีคอมเมนต์
@check("scanned page with long comments: still read by OCR (comments are not read as page text), search never says 'not found', pictures with OCR text move alone")
def _(b):
    from . import find, ocr
    from .objects import image_objects, place_object
    from .paths import find_tessdata, find_tesseract_exe
    bad = []; q = pymupdf.open(); p = q.new_page()
    for k in range(6):
        p.insert_text((60, 100 + 60 * k), f"INVOICE NUMBER {k} TOTAL AMOUNT", fontsize=20)
    d = pymupdf.open(); p = d.new_page(); p.insert_image(p.rect, pixmap=q[0].get_pixmap(dpi=150)); note = "PLEASE CHECK THIS COMMENT TEXT WITH THE SUPPLIER"
    put(p, "box", (80, 300, 400, 345), note); put(p, "field", (80, 600, 400, 620), "VALUE TYPED INTO A LONG FORM FIELD"); p = d[0]
    if not ocr.page_needs_ocr(p) or not ocr.is_scanned_page(p) or not find.read_page(p).unread:
        bad.append(f"counted as read: {ocr.page_needs_ocr(p)} {ocr.is_scanned_page(p)} {find.read_page(p).unread}")
    e = pymupdf.open("pdf", d.tobytes()); e.xref_set_key(e[0].xref, "Annots", "null"); e = pymupdf.open("pdf", e.tobytes())
    if marks(e[0]) or ocr.page_scan_png(p, 72) != ocr.page_scan_png(e[0], 72):
        bad.append("comments are in the picture that OCR reads")
    line = [{"text": "X", "bbox": tuple(v * 300 / 72 for v in (85, 305, 390, 330))}]
    if len(ocr.lines_clear_of_text(p, line)) != 1:
        bad.append("a line under the comment was dropped")
    td, exe = find_tessdata(), find_tesseract_exe(); was = marks(p)
    if not (td and exe):
        return False, "no tesseract"
    r = ocr.read_pages([d], td, exe, "eng"); t = " ".join(x["text"] for x in r[0][0].lines) if r and r[0] else ""
    if "INVOICE" not in t.upper() or "SUPPLIER" in t.upper() or "TYPED" in t.upper():
        bad.append(f"OCR read {t[:200]!r}")
    ocr.apply_reads(d, r[0]); p = d[0]
    if not _same(was, marks(p)) or ocr.page_needs_ocr(p) or find.read_page(p).unread:
        bad.append("after OCR: comments changed or the page still counts as unread")
    d = pymupdf.open(); p = d.new_page(); p.insert_image(pymupdf.Rect(60, 60, 300, 160), pixmap=_pic(240, 100)); lines = [{"text": "WORDS IN PICTURE", "bbox": tuple(v * 300 / 72 for v in (80, 100, 240, 118)), "size": 12}]
    ocr.add_ocr_layer(p, lines); put(p, "box", (80, 98, 250, 120), "BOX ON PICTURE"); put(p, "link", (80, 100, 240, 118), "L"); d = pymupdf.open("pdf", d.tobytes()); p = d[0]; was = marks(p); o = image_objects(p)[0]; dst = o.rect + (0, 300, 0, 300)
    place_object(p, o, dst); ocr.move_image_ocr(d[0], o.rect, dst); at = [round(c[1]) for c in d[0].get_text("words") if c[4] == "WORDS"]
    if not _same(was, marks(d[0])) or len(at) != 1 or at[0] < 390:
        bad.append(f"moved picture: comments same {_same(was, marks(d[0]))}, OCR text at {at}")
    return not bad, str(bad or "ok")


def _bl_page() -> pymupdf.Document:
    """แบบฟอร์มสมมติ: ที่อยู่ฝั่งซ้ายอยู่ระดับใกล้กับเลขที่เอกสารฝั่งขวา."""
    d = pymupdf.open(); p = d.new_page()
    for i, t in enumerate(("CONSIGNEE", "EXAMPLE POWER PRODUCTS (CITY) CO.,LTD", "NO.1, SAMPLE SOUTH ROAD, NEW AREA,", "EXAMPLE CITY, 401120", "TEL: (038) 000-111-2")):
        _text(p, 36, 150 + i * 11.3, t, 7.5)
    _text(p, 375, 184.9, "B/L NO. : EXMPL20301234A", 9); _text(p, 36, 300, "Item", 8); _text(p, 36, 311, "No.", 8)
    _text(p, 120, 305, "Description of Goods", 8); _text(p, 375, 305, "31,350.00", 8); _text(p, 120, 330, "TOTAL", 8); _text(p, 375, 330, "KGS", 8)
    return d


@check("OCR: a line the eye sees is never dropped (short labels like B/L NO., words read with doubt); doubtful words are read again, sure words are not touched")
def _(b):
    from . import ocr
    from .paths import find_tessdata, find_tesseract_exe
    td, exe, bad = find_tessdata(), find_tesseract_exe(), []
    if not (td and exe):
        return False, "no tesseract"
    word = lambda line, x, y, wd, h, conf, t: {"line": line, "x": x, "y": y, "w": wd, "h": h, "conf": conf, "text": t}
    group = lambda ws: [(ln["text"], len(ln["review"])) for ln in ocr._group_lines(ws, 30.0)]
    # ค่าจริงจาก Tesseract 5.5: ป้ายอ่านชัด เลขมั่นใจ 16% -> เดิมหายทั้งบรรทัด
    bl = [word((7, 1, 9), 1560, 785, 65, 33, 92, "B/L"), word((7, 1, 9), 1639, 785, 71, 29, 93, "NO."), word((7, 1, 9), 1724, 793, 10, 21, 77, ":"),
          word((7, 1, 9), 1750, 787, 302, 27, 16, "EKMPL203012344")]
    body = [word((1, 1, k), 100 + 160 * j, 60 * k, 150, 31, 92, "ข้อความ") for k in range(1, 7) for j in range(3)]
    got = group(body + bl + [word((8, 1, 1), 100, 900, 52, 24, 97, "No."), word((8, 1, 2), 100, 960, 60, 24, 95, "KGS"), word((8, 1, 3), 100, 990, 20, 24, 95, "B")])
    if got[-4:] != [("B/L NO. : EKMPL203012344", 1), ("No.", 0), ("KGS", 0), ("B", 0)]:
        bad.append(f"short or doubtful words: {got[-4:]}")
    # วรรณยุกต์ลอยที่ถูกอ่านเป็นอักษรอังกฤษ: ยังต้องทิ้ง (ค่าจริงจากชุดทดสอบไทย)
    junk = [word((9, 1, k), 100, 1000 + 40 * k, 12, h, c, t) for k, (h, c, t) in enumerate(((9, 96, "a"), (31, 36, "pg"), (29, 34, "Vv"), (14, 75, "v"), (19, 82, "&"), (10, 12, "MR")))]
    if group(body + junk) != group(body):
        bad.append(f"junk kept: {group(body + junk)[6:]}")
    # เส้นประในฟอร์มอ่านเป็นตัวอักษรสูง 3 จุด: บรรทัดต้องไม่แตกเป็นเศษ
    dots = [word((3, 1, 1), 306, 1155, 80, 50, 80, "ชื่อ"), word((3, 1, 1), 400, 1155, 90, 50, 80, "ตัวแทน")] + [word((3, 1, 1), 510 + 30 * k, 1201, 19, 3, 60, "ง") for k in range(5)]
    if len(group(dots)) != 1:
        bad.append(f"dotted line broke the words: {group(dots)}")
    # อ่านซ้ำของจริง: ผลรอบแรกที่ผิดใส่เอง ภาพและรอบสองเป็นของจริง
    d = _bl_page(); png = ocr.page_scan_png(d[0]); k = 300 / 72; calls = []

    def at(t, line, conf, say=None):
        r = d[0].search_for(t)[0] * k; return word(line, round(r.x0), round(r.y0 + r.height * .2), round(r.width), round(r.height * .6), conf, say or t)

    def read(img, change=lambda t: t):
        calls.append(1)
        with tempfile.TemporaryDirectory() as tmp:
            return [{**x, "text": change(x["text"])} for x in ocr._run_tesseract_tsv(img, exe, td, "tha+eng", tmp)]
    first = [at("EXAMPLE CITY", (5, 1, 1), 95, "SURE BUT DIFFERENT"), at("B/L", (5, 1, 1), 93, "B/X"), at("NO. :", (5, 1, 1), 92), at("EXMPL20301234A", (5, 1, 1), 16, "EKMPL2030123"),
             at("Description of Goods", (6, 1, 1), 70, "escription of Goods"), at("ption", (6, 1, 2), 62, "inti"), at("31,350.00", (6, 1, 3), 50)]
    ws = ocr._second_look(png, first, read); got = [ln for ln in ocr._group_lines(ws, 30.0)]; txt = [ln["text"] for ln in got]
    if len(calls) != 1 or sorted(txt) != sorted(["SURE BUT DIFFERENT", "B/X NO. : EXMPL20301234A", "Description of Goods", "31,350.00"]):
        bad.append(f"second look: {len(calls)} extra reads, {txt}")
    else:
        r, want = pymupdf.Rect(got[txt.index("B/X NO. : EXMPL20301234A")]["bbox"]) / k, d[0].search_for("B/L NO. : EXMPL20301234A")[0]
        if abs(r.x0 - want.x0) > 2 or abs(r.x1 - want.x1) > 2 or not want.y0 < (r.y0 + r.y1) / 2 < want.y1:
            bad.append(f"second look put the words at {r}, they are at {want}")
    worse = ocr._second_look(png, first, lambda i: read(i, lambda t: t.replace(",", ".").replace("EXMPL20301234A", "เงอเงอเงอเงอ")))
    if not {"31,350.00", "EKMPL2030123"} <= {x["text"] for x in worse}:
        bad.append(f"a worse second reading was taken: {[x['text'] for x in worse]}")
    # รอบสองล้ม = ใช้ผลรอบแรก; กดยกเลิก = หยุด
    real, n = ocr._run_tesseract_tsv, []

    def broken(*a, **kw):
        n.append(1)
        if len(n) % 2 == 0:
            raise RuntimeError("second reading failed")
        return first
    job = ocr.OcrJob(); job.begin()
    try:
        ocr._run_tesseract_tsv = lambda img, *a, **kw: first if img is png else real(img, *a, **kw)
        with tempfile.TemporaryDirectory() as tmp:
            if "EXMPL20301234A" not in [x["text"] for x in ocr.read_words(png, exe, td, "eng", tmp)]:
                bad.append("doubtful words were not read again")
        ocr._run_tesseract_tsv = broken
        if ocr.read_words(png, exe, td, "eng", ".") != first:
            bad.append("second reading failed: the first one was lost")
        job.stopped = True
        try:
            ocr.read_words(png, exe, td, "eng", "."); bad.append("cancel was ignored")
        except RuntimeError:
            pass
    finally:
        ocr._run_tesseract_tsv = real; ocr.OcrJob().begin()
    # ทั้งขั้นตอนกับ Tesseract จริง
    scan = pymupdf.open(); scan.new_page().insert_image(scan[0].rect, pixmap=d[0].get_pixmap(dpi=300))
    got = ocr.read_pages([scan], td, exe)[0][0].lines; box = [pymupdf.Rect(ln["bbox"]) / k for ln in got]
    miss = [w[4] for w in d[0].get_text("words") if any(c.isalnum() for c in w[4]) and not any(r.contains(pymupdf.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2)) for r in box)]
    if miss or not any("B/L" in ln["text"] and "20301234A" in ln["text"] for ln in got):
        bad.append(f"whole page: no box on {miss}, read {[ln['text'] for ln in got]}")
    return not bad, str(bad or "ok")


@check("page whose text is drawn as outlines (Print to PDF): read by OCR even without a picture, letter shapes are not table lines")
def _(b):
    from . import ocr, textedit as T
    bad = []; src = pymupdf.open(); p = src.new_page(); rows = ("SHIPPER NAME", "THAI LILLIE RUBBER CO., LTD.", "BILL OF LADING", "TILE IN ITEM IS ILL", "PLACE OF DELIVERY", "MULTI PORT SHIPMENT")
    for k, t in enumerate(rows):
        _text(p, 60, 100 + 60 * k, t, 9)
    p.draw_rect(pymupdf.Rect(50, 480, 400, 510)); p.draw_line((200, 480), (200, 510)); _text(p, 60, 498, "LEFT CELL", 9); _text(p, 204, 498, "RIGHT CELL", 9)
    d = pymupdf.open("pdf", pymupdf.open("svg", src[0].get_svg_image(text_as_path=True).encode()).convert_to_pdf())
    q = pymupdf.open(); q.new_page(); r = q.new_page()
    for k in range(30):
        r.draw_line((50, 50 + 20 * k), (500, 50 + 20 * k))
    if [ocr.is_scanned_page(x) for x in (d[0], q[0], q[1])] != [True, False, False] or d[0].get_images() or d[0].get_text().strip():
        bad.append(f"should be read / blank / ruled page: {[ocr.is_scanned_page(x) for x in (d[0], q[0], q[1])]}")
    flat = sorted({round(y) for y, x0, x1 in T._page_rules(d[0])[0]})
    if flat != [480, 510]:               # ขีดของตัว L / T / E = เส้นตาราง/ขีดเส้นใต้ปลอม
        bad.append(f"table lines at {flat}, there are only 480 and 510")
    for shift in (0, 1, 2, 3):           # ตำแหน่งตัวอักษรของ OCR คลาดจากของจริงได้: ช่องว่างไปตกบนก้านตัว L / I
        e = pymupdf.open("pdf", d.tobytes()); k = 300 / 72
        lines = [{"text": t, "bbox": tuple(v * k for v in src[0].search_for(t)[0] + (shift, 1.5, shift, -1.5))} for t in (*rows, "LEFT CELL RIGHT CELL")[:6]]
        cell = src[0].search_for("LEFT CELL")[0] | src[0].search_for("RIGHT CELL")[0]
        lines += [{"text": "LEFT CELL" + " " * 40 + "RIGHT CELL", "bbox": tuple(v * k for v in cell)}]
        ocr.add_ocr_layer(e[0], lines); got = [x.text for x in T.paragraphs_on_page(e[0])]
        if got[:6] != list(rows) or [x.strip() for x in got[6:]] != ["LEFT CELL", "RIGHT CELL"]:
            bad.append(f"shift {shift}: {got}")
    return not bad, str(bad or "ok")


@check("undo after OCR takes the [Check] labels away with the text; redo is one step")
def _(b):
    d = pymupdf.open(); p = d.new_page(); p.insert_image(p.rect, pixmap=_pic(300, 420)); w = b.win(d); st, w._auto_ocr_worker = w.cur, None
    lines = [{"text": "READ TEXT", "bbox": (300, 300, 900, 360), "size": 12, "review": [(300, 300, 500, 360)]}]
    w._auto_ocr_done(st, 0, lines, None); b.pump(60); a = "READ" in w.doc[0].get_text(), len(st.viewer.ocr_review.get(0, []))
    w.undo(); b.pump(60); c = "READ" in w.doc[0].get_text(), len(st.viewer.ocr_review.get(0, []))
    return a == (True, 1) and c == (False, 0), f"after OCR {a}, after undo {c}"


# ---------------------------------------------------------------- ปิดทับข้อมูลลับ
@check("black-out: nothing under the box is left in the saved file, whatever it was (text, form field, comment, note, stamp, attachment, link); the rest stays")
def _(b):
    from .blackout import black_out
    bad = []; zone = pymupdf.Rect(100, 190, 300, 215); d = pymupdf.open(); kinds = ("text",) + tuple(k for k in KINDS if k != "redact")
    for k, kind in enumerate(kinds):
        p = d.new_page()
        for r, s in ((zone, f"HIDEME{k}"), (zone + (0, 210, 0, 210), f"KEEPME{k:02d}")):
            p.insert_text((r.x0 + 4, r.y1 - 6), s, fontname="helv", fontsize=11) if kind == "text" else put(p, kind, r, s)
    p = d.new_page(); p.insert_text((104, 209), "HIDEME text", fontname="helv", fontsize=11); p.insert_text((104, 419), "KEEPME99", fontname="helv", fontsize=11)
    p.insert_text((320, 209), "KEEPME98", fontname="helv", fontsize=11); p.add_redact_annot((250, 185, 400, 220)); p.add_redact_annot(zone + (0, 210, 0, 210)); d = pymupdf.open("pdf", d.tobytes())    # ป้ายรอปิดทับของคนอื่น: ห้ามไปปิดหรือเอาออกให้เขา
    for i in range(d.page_count):
        black_out(d[i], zone + (-3, -3, 3, 3))
    t = _raw(d)
    if "HIDEME" in t:
        bad.append("left in the file: " + str(sorted({t[max(0, i - 20):i + 12] for i in range(len(t)) if t.startswith("HIDEME", i)})[:4]))
    lost = [kinds[k] for k in range(len(kinds)) if f"KEEPME{k:02d}" not in t] + (["other's mark"] if "KEEPME99" not in t or "KEEPME98" not in t or len(marks(d[-1])) != 2 else [])
    if lost:
        bad.append(f"also gone outside the box: {lost}")
    d = pymupdf.open(); p = d.new_page(); put(p, "field", zone, "HIDEME"); put(p, "field", zone + (0, 210, 0, 210), "KEEPME8"); x = next(iter(p.widgets())).xref; cat = d.pdf_catalog()
    par = d.get_new_xref(); d.update_object(par, f"<</FT/Tx/T(par)/V(HIDEME)/Kids[{x} 0 R]>>"); d.xref_set_key(x, "Parent", f"{par} 0 R"); d.xref_set_key(x, "V", "null"); d.xref_set_key(x, "T", "null")
    t, v = d.xref_get_key(cat, "AcroForm"); at = (lambda k: (int(v.split()[0]), k)) if t == "xref" else (lambda k: (cat, "AcroForm/" + k))
    d.xref_set_key(*at("Fields"), d.xref_get_key(*at("Fields"))[1].replace(f"{x} 0 R", f"{par} 0 R")); d.xref_set_key(*at("CO"), f"[{x} 0 R {par} 0 R]")
    xfa = d.get_new_xref(); d.update_object(xfa, "<<>>"); d.update_stream(xfa, b"<xfa><v>HIDEME</v></xfa>"); d.xref_set_key(*at("XFA"), f"{xfa} 0 R")
    tag = d.get_new_xref(); d.update_object(tag, f"<</Type/StructTreeRoot/K[<</S/Form/K<</Type/OBJR/Obj {x} 0 R>>>>]>>"); d.xref_set_key(cat, "StructTreeRoot", f"{tag} 0 R")
    d = pymupdf.open("pdf", d.tobytes()); black_out(d[0], zone + (-3, -3, 3, 3)); t = _raw(d)       # ค่าเก็บที่ช่องแม่ และมีที่อื่นอ้างถึงช่องนี้อยู่
    if "HIDEME" in t or "KEEPME8" not in t:
        bad.append(f"value kept by the parent field: {t.count('HIDEME')} left, other field kept {'KEEPME8' in t}")
    for rot in (0, 90, 180, 270):                             # ปิดแค่ครึ่งช่อง: ครึ่งที่เหลือยังเห็น; หน้าหมุน + ครอบตัด
        d = pymupdf.open(); p = d.new_page(); put(p, "field", zone, "HIDEME SHOWN9"); p.set_cropbox(pymupdf.Rect(40, 40, 560, 800)); p.set_rotation(rot); d = pymupdf.open("pdf", d.tobytes()); p = d[0]
        r = next(pymupdf.Rect(c[:4]) for c in p.get_text("words") if c[4] == "HIDEME"); black_out(p, r + (-3, -3, 1, 3)); t = _raw(d); mid = (pymupdf.Rect(r) * d[0].rotation_matrix).normalize()
        if "HIDEME" in t or "SHOWN9" not in d[0].get_text() or max(d[0].get_pixmap().pixel(int((mid.x0 + mid.x1) / 2), int((mid.y0 + mid.y1) / 2))) > 10:
            bad.append(f"half a field, rotated {rot}: {t.count('HIDEME')} left, page says {d[0].get_text()!r}")
    d = pymupdf.open(); p = d.new_page(); x0, y0, x1, y1 = zone                 # ลายมือ/เส้นที่ลากผ่านใต้กรอบ: ไป; วงหรือกรอบที่ล้อมรอบ: อยู่
    for s, fn in (("HIDEME pen", lambda: p.add_ink_annot([[(x0 - 40, y0 + 8), (x0 + 30, y0 + 12), (x0 + 60, y0 + 9)]])), ("HIDEME line", lambda: p.add_line_annot((x0 + 50, y0 - 60), (x0 + 60, y1 + 60))),
                  ("HIDEME poly", lambda: p.add_polyline_annot([(x0 - 50, y0 - 50), (x0 + 20, y0 + 5), (x0 - 50, y1 + 50)])), ("KEEP ring", lambda: p.add_ink_annot([[(x0 - 20, y0 - 20), (x1 + 20, y0 - 20), (x1 + 20, y1 + 20), (x0 - 20, y1 + 20), (x0 - 20, y0 - 20)]])),
                  ("KEEP frame", lambda: p.add_rect_annot(zone + (-20, -20, 20, 20))), ("KEEP triangle", lambda: p.add_polygon_annot([(x0 - 200, y1 + 60), (x1 + 200, y1 + 60), ((x0 + x1) / 2, y0 - 400)])), ("KEEP beside", lambda: p.add_line_annot((x0, y1 + 9), (x1, y1 + 9)))):
        a = fn(); a.set_info(content=s); a.update()
    d = pymupdf.open("pdf", d.tobytes()); black_out(d[0], zone); left = sorted(m[1] for m in marks(d[0]))
    if left != ["KEEP beside", "KEEP frame", "KEEP ring", "KEEP triangle"] or "HIDEME" in _raw(d):
        bad.append(f"drawings: kept {left}")
    d = pymupdf.open(); p = d.new_page(); put(p, "field", zone, "HIDEME"); put(p, "note", zone, "HIDEME"); w = b.win(d)
    from PySide6.QtWidgets import QMessageBox
    keep = QMessageBox.__dict__["warning"]; QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.Yes)
    try:
        w._on_page_action("redact", 0, zone + (-3, -3, 3, 3)); b.pump(40)
    finally:
        QMessageBox.warning = keep
    told = w.state_label.text(); gone = "HIDEME" not in _raw(w.doc); w.undo(); b.pump(40)
    if not gone or "1" not in told or "หน้า 1" not in told or _raw(w.doc).count("HIDEME") < 2:
        bad.append(f"in the program: gone {gone}, told {told!r}, undo {_raw(w.doc).count('HIDEME')}")
    return not bad, str(bad or "ok")


# ---------------------------------------------------------------- หน้าที่หมุน / ครอบตัด
def _sheet(crop: bool, rot: int = 0) -> pymupdf.Document:
    """หน้าเดียวกันทุกมุมหมุน: ตาเห็นเหมือนกันหมด ต่างที่ค่า /Rotate ในไฟล์."""
    from . import upright as U
    d = pymupdf.open(); x, y = (40, 70) if crop else (0, 0); p = d.new_page(width=W + 2 * x, height=H + y + (40 if crop else 0))
    if crop:
        p.set_cropbox(pymupdf.Rect(x, y, x + W, y + H)); p = d[0]
    _text(p, 60, 80, "First paragraph to edit"); _text(p, 60, 130, "Second line below")
    for r in range(3):
        for c, t in enumerate((f"Item {r}", "12", "1,250.00")):
            _text(p, [70, 200, 330][c], 200 + 20 * r, t)
    for r in range(4):
        p.draw_line((60, 186 + 20 * r), (420, 186 + 20 * r), width=0.7)
    p.insert_image(pymupdf.Rect(60, 300, 150, 360), pixmap=_pic()); put(p, "own", (300, 300, 430, 330), "กล่องเดิม OWN"); put(p, "box", (300, 360, 420, 385), "FOREIGN"); put(p, "field", (60, 400, 200, 420), "VAL")
    if rot:
        U._turn(d, d[0], 360 - rot); d[0].set_rotation(rot)
    return pymupdf.open("pdf", d.tobytes())


def _acts() -> dict:
    """คำสั่งที่ทำด้วยเมาส์/แป้นพิมพ์จริง. คืนสิ่งที่คัดลอกได้ (ถ้ามี)."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    from . import pagetools as PT
    clip = lambda: QApplication.clipboard()
    copied = lambda h, k: (h.w.viewer.bar.run(k), h.b.pump(30), _norm(clip().text()))[2]

    def area(h):
        h.mode("area"); h.drag((55, 180), (300, 370)); h.w.viewer.bar.run("sel_copyimg"); h.b.pump(40); im = clip().image()
        im = im.scaled(12, 12, Qt.IgnoreAspectRatio, Qt.SmoothTransformation); return [tuple(v // 64 for v in im.pixelColor(x, y).getRgb()[:3]) for x in range(12) for y in (3, 8)]

    def paste(h):
        im = QImage(90, 60, QImage.Format_RGB888); im.fill(Qt.red); clip().setImage(im); h.mode("edittext")
        h.w.paste_image_clipboard(0, h.w.viewer.pages[0].to_pdf(h.at(300, 560))); h.b.pump(40)

    def boxkey(h):
        h.mode("pointer"); h.click(350, 312)
        for k in ("Key_Left", "Key_Left", "Key_Up"):
            h.key(k, Qt.ShiftModifier)

    def whole(h, fn):                    # คำสั่งทั้งไฟล์: ลายน้ำ หัว-ท้ายกระดาษ
        h.w._snapshot(); fn(h.w.doc); h.w._changed("ทดสอบ", rebuild=False, pages=[0])

    def find(h):
        h.w.search.setText("1,250.00"); h.w.do_search(); h.w.do_search(); h.b.pump(40); v, m = h.w.viewer, h.w.doc[0].rotation_matrix
        see = lambda r: tuple(round(x / 3) for x in (r * m).normalize()); return [see(r) for _i, r in v.hits], v.hit_now and see(v.hit_now[1])
    return {
        "edit text": lambda h: (h.mode("edittext"), h.click(100, 77), h.type(" NEW ไทย", True))[3:],
        "edit a table cell": lambda h: (h.mode("edittext"), h.click(345, 197), h.type("9", True))[3:],
        "move a paragraph": lambda h: (h.mode("edittext"), h.drag((110, 119.5), (210, 460)))[2:],
        "delete a paragraph": lambda h: (h.mode("edittext"), h.click(110, 119.5), h.key("Key_Delete"))[3:],
        "move a picture": lambda h: (h.mode("edittext"), h.drag((110, 335), (250, 500)))[2:],
        "comment box": lambda h: (h.mode("comment"), h.click(250, 520), h.type("กล่องใหม่ Hello"))[3:],
        "add text in a frame": lambda h: (h.mode("textbox"), h.drag((80, 500), (200, 560)), h.type("เพิ่มข้อความ one two three four"))[3:],
        "signature": lambda h: (h.mode("stamp"), h.drag((250, 500), (400, 600)))[2:],
        "paste a picture": paste,
        "copy a box": lambda h: (h.mode("pointer"), h.click(350, 312), h.key("Key_C", Qt.ControlModifier), h.w.paste_image_clipboard(0, h.w.viewer.pages[0].to_pdf(h.at(100, 560))), h.b.pump(40))[5:],
        "move a box with arrows": boxkey,
        "edit a box": lambda h: (h.mode("comment"), h.click(350, 372), h.type(" more", True))[3:],
        "strike with comment": lambda h: (h.mode("pointer"), h.drag((62, 126), (160, 126)), h.w.viewer.bar.run("sel_comment"), h.b.pump(30), h.type("THIRD"))[5:],
        "highlight": lambda h: (h.mode("highlight"), h.drag((62, 126), (160, 126)))[2:],
        "underline by dragging": lambda h: (h.mode("underline"), h.drag((62, 126), (160, 126)))[2:],
        "underline": lambda h: (h.mode("pointer"), h.drag((62, 126), (160, 126)), h.w.viewer.bar.run("sel_underline"), h.b.pump(20))[4:],
        "strike out an area": lambda h: (h.mode("area"), h.drag((55, 110), (170, 140)), h.w.viewer.bar.run("sel_strike"), h.b.pump(20))[4:],
        "copy text": lambda h: (h.mode("pointer"), h.drag((62, 76), (150, 126)), copied(h, "sel_copy"))[2:],
        "copy an area as picture": area,
        "rectangle": lambda h: (h.mode("rect"), h.drag((100, 500), (250, 600)))[2:],
        "fill a form field": lambda h: (h.mode("pointer"), h.click(120, 410), h.type("NEW ไทย"))[3:],
        "search": find,
        "watermark": lambda h: whole(h, lambda d: PT.add_watermark(d, [0], PT.Watermark(text="WATER"))),
        "header and footer": lambda h: whole(h, lambda d: PT.add_header_footer(d, [0], PT.HeaderFooter(slots={"hl": "HEAD", "fr": "FOOT 1"}))),
    }


@check("rotated and cropped pages: the same clicks, drags, typing and keys give the same page as on a plain page, and undo puts everything back")
def _(b):
    bad = []; stamp = b.dir / "sign.png"; _pic().save(str(stamp)); acts = _acts()
    keep = b.main.MainWindow._auto_ocr; b.main.MainWindow._auto_ocr = lambda self: None
    try:
        for crop, names in ((False, list(acts)), (True, ["edit text", "move a picture", "comment box", "signature", "strike with comment", "copy text", "copy an area as picture", "move a box with arrows", "watermark", "header and footer"])):
            hands = {}
            for rot in (None, 0, 90, 180, 270) if crop else (None, 90, 180, 270):          # None = หน้าธรรมดา ใช้เทียบ
                w = b.win(_sheet(crop and rot is not None, rot or 0), size=(1100, 900)); w.stamp_path = stamp; hands[rot] = Hand(b, w)
            start = _look(hands[None].w.doc[0]); off = [r for r in hands if _diff(start, _look(hands[r].w.doc[0])) > 24 or hands[r].w.doc[0].rotation != (r or 0)]
            if off:
                return False, f"the test pages differ {off}"
            for n, name in enumerate(names):
                want = None
                for rot in (None, 0 if crop else (90, 180, 270)[(n + 1) % 3], (90, 180, 270)[n % 3]):       # เวลาพอประมาณ: แต่ละคำสั่งลอง 2 แบบ
                    h = hands[rot]; w = h.w; v = w.viewer
                    try:
                        got = acts[name](h)
                    except Exception as e:
                        bad.append(f"{name}, rotated {rot}: {type(e).__name__} {e}"); got = None
                    v.finish_inline(); out = _look(w.doc[0]), _words(w.doc[0]), got
                    if want is None:
                        want = out
                        if _diff(start, out[0]) < 12 and not got:
                            bad.append(f"{name}: did nothing on the plain page")
                    elif _diff(want[0], out[0]) > 24 or want[1] != out[1] or want[2] != out[2]:
                        miss = [x for x in want[1] if x not in out[1]][:3]
                        bad.append(f"{name}, rotated {rot}{' cropped' if crop else ''}: picture differs {_diff(want[0], out[0])}, words {miss}, copied same {want[2] == out[2]}")
                    while w.history:
                        w.undo()
                    b.pump(4)
                    if _diff(start, _look(w.doc[0])) > 12 or w.doc[0].rotation != (rot or 0):
                        bad.append(f"{name}, rotated {rot}: undo leaves {_diff(start, _look(w.doc[0]))}, rotation {w.doc[0].rotation}")
                    v.select_ann(None); v.select_obj(None); w.search.clear()
            b.close()
    finally:
        b.main.MainWindow._auto_ocr = keep
    return not bad, str(bad[:6] or f"{len(acts)} commands")


@check("straightening a rotated page: looks the same with every kind of comment, field and pattern on it, other pages and the file on failure stay untouched")
def _(b):
    from . import upright as U
    bad = []
    for rot in (90, 180, 270):
        for how in ("plain", "crop", "unit", "outside"):
            d = pymupdf.open(); d.new_page(width=600, height=850); d.new_page(width=600, height=850); p = d[0]
            for k in range(len(KINDS)):
                _text(p, 60, 120 + 38 * k, f"Row {k:02d} 1,234.00"); put(p, KINDS[k], (260, 108 + 38 * k, 420, 126 + 38 * k), f"M{k:02d}")
            tile = d.get_new_xref(); d.update_object(tile, "<</Type/Pattern/PatternType 1/PaintType 1/TilingType 1/BBox[0 0 50 50]/XStep 50/YStep 50/Resources<<>>>>")      # ลวดลายยึดพิกัดกระดาษ
            d.update_stream(tile, b"1 0 0 rg 0 0 25 25 re f"); d.xref_set_key(tile, "Type", "/Pattern"); t, v = d.xref_get_key(p.xref, "Resources")
            d.xref_set_key(*((int(v.split()[0]), "Pattern") if t == "xref" else (p.xref, "Resources/Pattern")), f"<</P0 {tile} 0 R>>")
            pymupdf.TOOLS._insert_contents(p, b"q /Pattern cs /P0 scn 450 300 110 300 re f Q", True)
            for i in (0, 1):
                x = d.get_new_xref(); d.update_object(x, "[%s]" % d.xref_get_key(p.xref, "Contents")[1].strip("[]")) if i == 0 else None; shared = x if i == 0 else shared
                d.xref_set_key(d[i].xref, "Contents", f"{shared} 0 R"); d.xref_set_key(d[i].xref, "Resources", d.xref_get_key(p.xref, "Resources")[1])
                if how == "crop":
                    d.xref_set_key(d[i].xref, "CropBox", "[40 60 560 800]")
                elif how == "unit":
                    d.xref_set_key(d[i].xref, "UserUnit", "2")
                elif how == "outside":
                    d.xref_set_key(d[i].xref, "CropBox", "[-30 -20 560 900]")
                d[i].set_rotation(rot)
            d = pymupdf.open("pdf", d.tobytes()); p = d[0]; was, other, words, n = _look(p), _look(d[1]), _words(p), marks(p); at = p.search_for("Row 04")[0]
            objs = {x: d.xref_object(x) for x in [p.xref] + [a.xref for a in p.annots()] + [f.xref for f in p.widgets()]}; keep = U._ALIKE; U._ALIKE = -1
            try:
                U.upright(p); bad.append(f"{rot} {how}: a wrong result was accepted")
            except ValueError:
                pass
            finally:
                U._ALIKE = keep
            if {x: d.xref_object(x) for x in objs} != objs or d[0].rotation != rot or _diff(was, _look(d[0])):
                bad.append(f"{rot} {how}: not put back after a failure")
            try:
                m = U.upright(d[0]); p = d[0]; to = (at * m).normalize(); now = p.search_for("Row 04")[0]
                turned = [(a[:2], [round(v) for v in a[2][4:]], [round(v) for i in range(4, len(a[2]), 2) for v in pymupdf.Point(c[2][i], c[2][i + 1]) * m]) for a, c in zip(marks(p), n)]      # จุดมุมของเส้น/ไฮไลต์ในไฟล์ ไม่ใช่แค่ภาพ
                off = [a[:2] for a, c in zip(marks(p), n) if a[0] not in ("Text", "FileAttachment") and max(abs(u - v) for u, v in zip(a[2][:4], (pymupdf.Rect(c[2][:4]) * (m if a[0] != "Link" else pymupdf.Matrix(1, 1))).normalize())) > 1.5] + \
                      [k for k, a, c in turned if len(a) != len(c) or any(abs(u - v) > 1 for u, v in zip(a, c))]
                if p.rotation or _diff(was, _look(p)) > 12 or _diff(other, _look(d[1])) or d[1].rotation != rot or _words(p) != words or [x[:2] for x in marks(p)] != [x[:2] for x in n] or off or max(abs(a - c) for a, c in zip(to, now)) > 1.5:
                    bad.append(f"{rot} {how}: looks {_diff(was, _look(p))}, other page {_diff(other, _look(d[1]))}, words same {_words(p) == words}, comments {len(marks(p))}/{len(n)} off {off[:3]}, {to} {now}")
            except ValueError as e:
                bad.append(f"{rot} {how}: {e}")
    return not bad, str(bad[:4] or "ok")


@check("a drag ends where the button is let go, even if the last move never came or one from somewhere else slipped in: select an area or words, move and resize text, comments and pictures")
def _(b):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    bad, done = [], 0

    def look(w):
        v = w.viewer; s = v.sel and (len(v.sel["idx"]), v.sel["area"] and [round(x) for x in v.sel["area"]])
        return s, _words(w.doc[0]), [m[:3] for m in marks(w.doc[0])], [[round(x) for x in i["bbox"]] for i in w.doc[0].get_image_info()], [round(x) for p in v.paras_on(0) for x in p.frame], len(w.history)
    for k, (name, mode, at, by) in enumerate((("area", "area", (300, 300), (120, 90)), ("words", "select", (62, 98), (60, 0)), ("text", "edittext", "frame", (90, 120)), ("text box size", "edittext", "side", (80, 0)),
                               ("comment", "select", (110, 430), (90, 60)), ("picture", "edittext", (330, 480), (-60, 50)), ("line", "line", (300, 300), (120, 90)))):
        got = []; odd = ("no last move", "a move from somewhere else")[k % 2]
        for how in ("as usual", odd):
            d = pymupdf.open(); p = d.new_page(width=W, height=H); _text(p, 60, 100, "Normal text here"); p.add_freetext_annot(pymupdf.Rect(60, 400, 180, 460), "BOX")
            pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 20, 20)); pix.set_rect(pix.irect, (10, 90, 200)); p.insert_image(pymupdf.Rect(300, 450, 360, 510), pixmap=pix)
            w = b.win(pymupdf.open("pdf", d.tobytes()), size=(1100, 900)); h = Hand(b, w); h.mode(mode); v = w.viewer; pw = v.pages[0]; f = v.paras_on(0)[0].frame
            s = h.at(*({"frame": (f.x0 + 20, f.y0), "side": (f.x1, (f.y0 + f.y1) / 2)}.get(at) if isinstance(at, str) else at)); e = s + h.at(*by); was = look(w)
            QTest.mouseMove(pw, s); b.pump(8); QTest.mousePress(pw, Qt.LeftButton, Qt.NoModifier, s); QTest.mouseMove(pw, s + (e - s) * 0.4)
            if how != "no last move":
                QTest.mouseMove(pw, e)
            if how.startswith("a move"):
                QTest.mouseMove(pw, s + QPoint(1, 1))
            QTest.mouseRelease(pw, Qt.LeftButton, Qt.NoModifier, e); b.pump(40); got.append(look(w)); b.close()
        done += got[0] != was
        if got[0] == was or got[1] != got[0]:
            bad.append(f"{name}: does something {got[0] != was}, the same with {odd}: {got[1] == got[0]}")
    return not bad, "; ".join(bad)[:700] or f"{done} kinds of drag"


@check("text that lies sideways: told how to edit it, page and file untouched; after turning the page it can be edited, and a cancelled edit never asks to save")
def _(b):
    bad = []; d = pymupdf.open(); p = d.new_page(width=W, height=H); _text(p, 60, 100, "Normal text here"); p.insert_text((200, 400), "SIDEWAYS label", rotate=90, fontname="ar", fontfile=latin_font(), fontsize=14)
    w = b.win(d, size=(1100, 900)); h = Hand(b, w); h.mode("edittext"); h.click(196, 350); told = w.state_label.text()
    if "ตะแคง" not in told or w.history or w.viewer.inline_active():
        bad.append(f"clicked sideways text: {told!r}")
    h.mode("area"); h.drag((180, 290), (210, 410)); w.viewer.bar.run("sel_highlight"); b.pump(20); p = w.doc[0]; q = [pymupdf.Rect(a.rect) for a in p.annots()]
    if len(q) != 1 or q[0].width > 30 or not 80 < q[0].height < 130:
        bad.append(f"highlight over sideways text spreads out: {q}")          # แถบต้องไปตามทิศตัวหนังสือ ไม่โป่งออกข้าง
    del p; w.undo(); w.viewer.select_ann(None); h.mode("edittext")
    w.rotate(90); b.pump(60); w.dirty = False; n = len(w.history); see = lambda s: (pymupdf.Rect(w.doc[0].search_for(s)[0]) * w.doc[0].rotation_matrix).normalize()
    h.click(600, 30); q = see("Normal"); h.click((q.x0 + q.x1) / 2, (q.y0 + q.y1) / 2)
    if w.doc[0].rotation != 90 or len(w.history) != n or w.dirty:
        bad.append("a click on empty space or sideways text changed the page")
    q = see("SIDEWAYS"); h.click((q.x0 + q.x1) / 2, (q.y0 + q.y1) / 2)
    if not w.viewer.inline_active():
        return False, f"{bad} cannot edit after turning: {w.state_label.text()!r}"
    w.viewer.inline.cancel(); b.pump(40)
    if w.dirty or len(w.history) != n + 1:
        bad.append(f"cancelled edit: asks to save {w.dirty}, steps {len(w.history) - n}")
    h.click((q.x0 + q.x1) / 2, (q.y0 + q.y1) / 2); h.type(" NEW", True); w.rotate(-90); b.pump(40)
    if "label NEW" not in _norm(w.doc[0].get_text()) or not w.dirty or tuple(round(v) for v in w.doc[0].rect) != (0, 0, W, H):
        bad.append(f"edited and turned back: {w.doc[0].get_text()!r} {w.doc[0].rect}")
    return not bad, str(bad or "ok")


# ---------------------------------------------------------------- รูป
def _placed(kind: str) -> pymupdf.Document:
    """รูปที่วางแบบหมุน/กลับด้าน/เอียง/ตัดขอบ/จาง/แม่พิมพ์สี."""
    d = pymupdf.open(); p = d.new_page(width=400, height=400)
    if kind.startswith("turned"):
        p.insert_image(pymupdf.Rect(50, 50, 140, 140), pixmap=_pic(), rotate=int(kind[6:]))
    elif kind == "stencil":
        x = d.get_new_xref(); d.update_object(x, "<</Type/XObject/Subtype/Image/Width 8/Height 8/ImageMask true/BitsPerComponent 1>>"); d.update_stream(x, bytes([0xF0] * 4 + [0x0F] * 4))
        d.xref_set_key(p.xref, "Resources", f"<</XObject<</Im {x} 0 R>>>>"); y = d.get_new_xref(); d.update_object(y, "<<>>"); d.update_stream(y, b"q 0.8 0.1 0.1 rg 90 0 0 60 50 290 cm /Im Do Q"); d.xref_set_key(p.xref, "Contents", f"{y} 0 R")
    elif kind in ("plain", "see-through"):
        p.insert_image(pymupdf.Rect(50, 50, 140, 110), pixmap=_pic(alpha=kind != "plain"))
    else:
        p.insert_image(pymupdf.Rect(0, 0, 1, 1), pixmap=_pic()); n = p.get_images()[0][7].encode(); t, v = d.xref_get_key(p.xref, "Resources")
        d.xref_set_key(*((int(v.split()[0]), "ExtGState") if t == "xref" else (p.xref, "Resources/ExtGState")), "<</G4<</ca .6/CA .6>>>>")
        d.update_stream(p.get_contents()[-1], {"mirrored": b"q -90 0 0 60 140 290 cm /%s Do Q", "upside down": b"q 90 0 0 -60 50 350 cm /%s Do Q", "slanted": b"q 80 20 -14 56 60 280 cm /%s Do Q",
                                               "clipped": b"q 65 300 50 35 re W n 90 0 0 60 50 290 cm /%s Do Q", "faded": b"q /G4 gs 90 0 0 60 50 290 cm /%s Do Q"}[kind] % n)
    return pymupdf.open("pdf", d.tobytes())


@check("pictures placed turned, mirrored, slanted, clipped, faded or as a stencil keep their look when moved, sent back or enlarged")
def _(b):
    from .objects import image_objects, place_object
    bad = []
    for kind in ("plain", "turned90", "turned180", "turned270", "mirrored", "upside down", "slanted", "stencil", "see-through", "clipped", "faded"):
        d = _placed(kind); o = image_objects(d[0])[0]; r = pymupdf.Rect(o.rect); a = d[0].get_pixmap(clip=r, alpha=False)
        for act, dst, front in (("move", r + (150, 170, 150, 170), None), ("send back", r, False), ("enlarge", pymupdf.Rect(180, 180, 180 + r.width * 1.5, 180 + r.height * 1.5), None)):
            e = pymupdf.open("pdf", d.tobytes()); place_object(e[0], image_objects(e[0])[0], pymupdf.Rect(dst), front); k = 1 / 1.5 if act == "enlarge" else 1
            c = e[0].get_pixmap(clip=dst, matrix=pymupdf.Matrix(k, k), alpha=False); size = abs(a.width - c.width) + abs(a.height - c.height)
            off = sum(abs(x - y) > 70 for x, y in zip(a.samples, c.samples)) / len(a.samples) if not size else 1
            o2 = image_objects(e[0]); raw = e.extract_image(o2[0].xref)["width"] if len(o2) == 1 and o2[0].xref else 0
            if off > 0.03 or len(o2) != 1 or kind not in ("stencil", "clipped", "faded") and raw != 90:        # รูปเดิมทั้งก้อน ไม่ใช่ภาพถ่ายซ้ำ
                bad.append(f"{act} {kind}: {off:.0%} of it changed, {len(o2)} pictures, size off by {size}, pixels across {raw}")
    return not bad, str(bad[:6] or "ok")


def phone_jpg(turn: int) -> bytes:
    """รูปถ่ายแบบมือถือ: พิกเซลเก็บทิศเดียวเสมอ แล้วบอกทิศจริงไว้ใน EXIF (1-8)."""
    j = _pic(120, 60).tobytes("jpg", jpg_quality=95)
    ex = b"Exif\0\0MM\0*\0\0\0\x08\0\x01\x01\x12\0\x03\0\0\0\x01\0" + bytes([turn]) + b"\0\0\0\0\0\0"
    return j[:2] + b"\xff\xe1" + (len(ex) + 2).to_bytes(2, "big") + ex + j[2:]


@check("phone photos stand upright when pasted, inserted, used as replacement or as a signature, on rotated pages too; more than 20 pictures or a broken one is told")
def _(b):
    from .objects import image_objects
    from .pagetools import add_stamp_from_image
    bad = []; red = lambda c: c[0] > 150 and c[2] < 100; green = lambda c: c[1] > 120 and c[0] < 100 and c[2] < 120
    at = {1: "TL BR", 2: "TR BL", 3: "BR TL", 4: "BL TR", 5: "TL BR", 6: "TR BL", 7: "BR TL", 8: "BL TR"}        # มุมที่สีแดงกับเขียวต้องอยู่ เมื่อมองในโปรแกรมดูรูป

    def corners(pm, r) -> str:
        spot = {"TL": (0.12, 0.12), "TR": (0.88, 0.12), "BL": (0.12, 0.88), "BR": (0.88, 0.88)}
        c = {k: pm.pixel(int(r.x0 + r.width * x), int(r.y0 + r.height * y))[:3] for k, (x, y) in spot.items()}
        return " ".join([next((k for k in c if red(c[k])), "-"), next((k for k in c if green(c[k])), "-")])
    d = pymupdf.open(); d.new_page(width=W, height=H); d.new_page(width=W, height=H).set_rotation(90); w = b.win(d)
    for turn, want in at.items():
        data = phone_jpg(turn); f = b.dir / f"phone{turn}.jpg"; f.write_bytes(data); tall = turn > 4
        for page in (0, 1):
            see = lambda: (image_objects(w.doc[page])[0].rect * w.doc[page].rotation_matrix).normalize()
            w._place_images(page, pymupdf.Point(250, 300), "วางรูป", [("photo", lambda: data, None)]); r = see(); got = corners(w.doc[page].get_pixmap(alpha=False), r)
            from PySide6.QtWidgets import QFileDialog
            w._img_new = None; dlg = QFileDialog.getOpenFileName; QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (str(f), ""))
            try:
                w._obj_action("objreplace", page, image_objects(w.doc[page])[0], None)
            finally:
                QFileDialog.getOpenFileName = dlg
            o = image_objects(w.doc[page])[0]; w._obj_action("objmove", page, o, o.rect + (15, 20, 15, 20)); q = see(); again = corners(w.doc[page].get_pixmap(alpha=False), q)
            if got != want or again != want or (r.height > r.width) != tall or (q.height > q.width) != tall:
                bad.append(f"EXIF {turn} page {page + 1}: {got} / after replace and move {again}, should be {want}, size {r.width:.0f}x{r.height:.0f}")
            while w.history:
                w.undo()
        pm = pymupdf.Pixmap(str(add_stamp_from_image(str(f), f"photo{turn}", remove_white=False)))
        if corners(pm, pymupdf.Rect(pm.irect)) != want or (pm.width, pm.height) != ((60, 120) if tall else (120, 60)):
            bad.append(f"EXIF {turn} as signature: {corners(pm, pymupdf.Rect(pm.irect))} {pm.width}x{pm.height}")
    png = _pic(20, 20).tobytes("png"); most = b.main.IMAGES_MAX
    w._place_images(0, pymupdf.Point(200, 200), "แทรกรูป", [(f"p{i}.png", lambda: png, None) for i in range(most + 3)]); n, told = len(w.doc[0].get_image_info()), w.state_label.text()
    if n != most or "ยังไม่ได้ใส่อีก 3 รูป" not in told:
        bad.append(f"{most + 3} pictures: {n} placed, told {told!r}")
    w.undo(); w._place_images(0, pymupdf.Point(200, 200), "แทรกรูป", [("bad.png", lambda: b"no picture", None), ("ok.png", lambda: png, None)])
    if len(w.doc[0].get_image_info()) != 1 or "เปิดไม่ได้ 1 รูป" not in w.state_label.text():
        bad.append(f"broken picture: {len(w.doc[0].get_image_info())} placed, told {w.state_label.text()!r}")
    return not bad, str(bad[:5] or "ok")


def _signature(kind: str) -> tuple[bytes, str]:
    """ลายเซ็นสมมติ: เส้นน้ำเงินปากกา + วงตราแดง. clear = พื้นใส, sheet = พื้นขาว, photo = กระดาษถ่ายรูป (เทาอมเหลือง)."""
    from PySide6.QtCore import QBuffer, QIODevice, QPointF
    from PySide6.QtGui import QColor, QImage, QPainter, QPen
    im = QImage(600, 240, QImage.Format_ARGB32); im.fill(QColor(0, 0, 0, 0) if kind.startswith("clear") else QColor(236, 234, 226) if kind == "photo" else QColor(255, 255, 255))
    p = QPainter(im); p.setRenderHint(QPainter.Antialiasing); p.setPen(QPen(QColor(70, 110, 200), 14)); p.drawPolyline([QPointF(*q) for q in ((40, 200), (150, 40), (220, 200), (330, 60))])
    p.setPen(QPen(QColor(205, 45, 40), 14)); p.drawEllipse(QPointF(460, 120), 90, 90); p.end()
    ext = "webp" if kind.endswith("webp") else "jpg" if kind == "photo" else "png"
    if kind == "sheet":
        im = im.convertToFormat(QImage.Format_RGB32)
    buf = QBuffer(); buf.open(QIODevice.WriteOnly); im.save(buf, ext.upper(), 95)
    return bytes(buf.data()), ext


@check("signature pictures, both answers, both themes: the sheet is clear (never black), ink keeps its colour, seen in the list; stays so after move, resize, page turned, saved and opened again; a picture that is clear already is not asked about; WebP opens everywhere")
def _(b):
    from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox
    from .dialogs import StampDialog
    from .objects import image_objects, readable
    from .pagetools import add_stamp_from_image, images_to_pdf, list_stamps
    from .selftest_theme import SHAPE, Shot, ratio, themed
    BAND, bad = (255, 230, 128), []; near = lambda p, q, d=30: max(abs(x - y) for x, y in zip(p[:3], q)) <= d
    INK = {"pen": (185, 120, (70, 110, 200)), "stamp": (370, 120, (205, 45, 40)), "sheet": (20, 20, None), "inside the ring": (460, 120, None)}      # จุดในรูป 600x240

    def look(page, r, tint=None):
        """สีที่เห็นบนหน้า ณ จุดหมึกและจุดพื้น (tint = สีกระดาษของรูปที่ไม่ได้ลบพื้น)."""
        pm = page.get_pixmap(dpi=144, alpha=False); out = []
        for name, (x, y, ink) in INK.items():
            q = pymupdf.Point(r.x0 + r.width * x / 600, r.y0 + r.height * y / 240) * page.rotation_matrix * 2; got = pm.pixel(int(q.x), int(q.y))
            if not near(got, ink or tint or BAND):
                out.append(f"{name} {got}")
        return out
    asked, keep = [], (QFileDialog.getOpenFileName, QInputDialog.getText, QMessageBox.question, QMessageBox.warning)
    QMessageBox.warning = staticmethod(lambda *a, **k: bad.append(f"warning: {a[2]!r}"))
    try:
        for theme in ("light", "dark"):
            with themed(b, theme):
                d = pymupdf.open()
                for turn in (0, 90):
                    p = d.new_page(width=600, height=800); p.draw_rect(p.rect, color=None, fill=[v / 255 for v in BAND]); p.set_rotation(turn)
                w = b.win(d)
                for kind in ("clear", "clear webp", "clear with hole", "sheet", "photo"):
                    data, ext = _signature("sheet" if kind == "clear with hole" else kind)
                    if kind == "clear with hole":            # พื้นขาวทึบ แต่ข้างในวงใส (และมีช่องความใส)
                        pm = pymupdf.Pixmap(pymupdf.Pixmap(data), 1); a = bytearray(b"\xff" * (600 * 240))
                        for y in range(100, 140):
                            a[y * 600 + 430: y * 600 + 490] = bytes(60)
                        pm.set_alpha(bytes(a), premultiply=True); data = pm.tobytes("png")
                    for yes in (True, False):
                        what = f"{theme}, {kind}, {'remove white' if yes else 'keep'}"; f = b.dir / f"sig {theme} {kind} {yes}.{ext}"; f.write_bytes(data); asked.clear()
                        QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (str(f), "")); QInputDialog.getText = staticmethod(lambda *a, **k: (f.stem, True))
                        QMessageBox.question = staticmethod(lambda *a, **k: asked.append(1) or (QMessageBox.Yes if yes else QMessageBox.No))
                        dlg = StampDialog(w); dlg.show(); dlg._import(); b.pump(30)
                        clear = kind in ("clear", "clear webp")
                        if len(asked) != (not clear) or dlg.lst.currentItem() is None or dlg.lst.currentItem().text() != f.stem:
                            bad.append(f"{what}: asked {len(asked)} times, chosen {dlg.lst.currentItem() and dlg.lst.currentItem().text()!r}")
                        seen = Shot(dlg.lst.viewport()); q = dlg.lst.visualItemRect(dlg.lst.currentItem()); top = [c for c, _n in seen.colors(q.adjusted(8, 8, -8, -28))]
                        if max(ratio(c, 0xffffff) for c in top) < SHAPE or 0xffffff not in top[:2]:
                            bad.append(f"{what}: not seen in the list")
                        dlg._use(); dlg.deleteLater(); w.stamp_path = dlg.chosen
                        kept, src = pymupdf.Pixmap(str(add_stamp_from_image(str(f), 'direct', remove_white=yes) if clear else dlg.chosen)), pymupdf.Pixmap(readable(data))
                        if clear and (kept.samples[3::4] != src.samples[3::4] or max(abs(x - y) for x, y in zip(kept.samples, src.samples)) > 2):      # 2 = ปัดเศษตอนเก็บ PNG
                            bad.append(f"{what}: a clear picture was changed")
                        if kind in ("sheet", "photo") and yes:            # ขอบหมึก (ใสบางส่วน) ต้องเป็นสีเดิมของจุดนั้นด้วย ไม่ใช่แค่กลางเส้น
                            k, o, soft = kept.samples, src.samples, [i for i in range(600 * 240) if 60 < kept.samples_mv[4 * i + 3] < 250]
                            off = [i for i in soft if any(abs(k[4 * i + c] - o[src.n * i + c] * k[4 * i + 3] / 255) > 3 for c in range(3))]
                            if len(soft) < 100 or off:
                                bad.append(f"{what}: {len(off)} of {len(soft)} soft points have another colour")
                        if not yes and not clear:
                            continue
                        for page in (0, 1):
                            w.set_mode("stamp"); w._on_page_action("stamp", page, pymupdf.Rect(100, 100, 400, 220))
                            o = image_objects(w.doc[page])
                            if not o:
                                bad.append(f"{what}: nothing placed"); break
                            got = [look(w.doc[page], o[0].rect)]
                            w._obj_action("objmove", page, o[0], pymupdf.Rect(200, 300, 380, 372)); got.append(look(w.doc[page], image_objects(w.doc[page])[0].rect))
                            again = pymupdf.open("pdf", w.doc.tobytes()); got.append(look(again[page], image_objects(again[page])[0].rect))
                            if any(got):
                                bad.append(f"{what}, page {page + 1}: placed {got[0]}, moved {got[1]}, saved {got[2]}")
                            while w.history:
                                w.undo()
                w.dirty = False
        data, _e = _signature("clear webp"); f = b.dir / "web.webp"; f.write_bytes(data); doc, _log = images_to_pdf([str(f)], skipped=(skipped := []))
        if skipped or doc.page_count != 1 or max(doc[0].get_pixmap(alpha=False).pixel(2, 2)) < 250:
            bad.append(f"WebP to PDF: skipped {skipped}, {doc.page_count} pages")
        w = b.win(pages_doc(1)); w._place_images(0, pymupdf.Point(300, 400), "แทรกรูป", [("web.webp", f.read_bytes, None)])
        if len(w.doc[0].get_image_info()) != 1:
            bad.append("WebP not inserted")
    finally:
        QFileDialog.getOpenFileName, QInputDialog.getText, QMessageBox.question, QMessageBox.warning = keep
        for s in list_stamps():
            s.unlink()
    return not bad, "; ".join(bad[:6]) or "ok"


@check("ink colour of a signature: every named colour and an own one show in the list and on the page (also turned), the shape stays the same, the file is not touched, Original brings the first colour back, kept for next time, not for a new picture of the same name; a solid picture says why not")
def _(b):
    import re
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QColorDialog
    from . import i18n
    from .dialogs import StampDialog
    from .objects import image_objects
    from .pagetools import INKS, add_stamp_from_image, can_tint, list_stamps, stamp_ink, stamp_png
    from .selftest_theme import Shot
    bad, own, pick, lang = [], (123, 45, 67), QColorDialog.getColor, i18n.LANG; d = pymupdf.open(); d.new_page(width=600, height=800); d.new_page(width=600, height=800).set_rotation(90); w = b.win(d)
    near = lambda p, q: max(abs(x - y) for x, y in zip(p, q)) <= 6; byte = lambda c: tuple(round(v * 255) for v in c); f = b.dir / "sig.png"; f.write_bytes(_signature("sheet")[0])
    sig = add_stamp_from_image(str(f), "me"); solid = add_stamp_from_image(str(f), "solid", remove_white=False); was = sig.read_bytes(); shape = pymupdf.Pixmap(was).samples[3::4]

    def placed(page):
        w.stamp_path = sig; w._on_page_action("stamp", page, pymupdf.Rect(100, 100, 400, 220)); r = image_objects(w.doc[page])[0].rect; pm = w.doc[page].get_pixmap(dpi=144, alpha=False); out = []
        for x, y in ((185, 120), (370, 120), (20, 20)):              # เส้นปากกา, วงตรา, พื้น
            q = pymupdf.Point(r.x0 + r.width * x / 600, r.y0 + r.height * y / 240) * w.doc[page].rotation_matrix * 2; out.append(pm.pixel(int(q.x), int(q.y)))
        w.undo(); return out

    def dialog(item=sig):
        dlg = StampDialog(w); dlg.show(); dlg.lst.setCurrentRow([dlg.lst.item(i).text() for i in range(dlg.lst.count())].index(item.stem)); b.pump(20); return dlg

    def choose(dlg, k):
        dlg.ink.setCurrentIndex(k); dlg.ink.activated.emit(k); b.pump(20)
    try:
        QColorDialog.getColor = staticmethod(lambda *a, **k: QColor(*own)); first = [placed(0), placed(1)]
        for i18n.LANG in ("th", "en"):
            dlg = dialog(); words = [dlg.ink.itemText(i) for i in range(dlg.ink.count())] + [dlg.ink_note.text()]
            if len(set(words)) != len(INKS) + 3 or any(bool(re.search("[\u0e01-\u0e5b]", t)) != (i18n.LANG == "th") for t in words):
                bad.append(f"{i18n.LANG}: words {words}")
            for k, (name, want) in enumerate([(n, byte(c)) for n, c in INKS] + [("own", own)], 1):
                choose(dlg, k); q = dlg.lst.visualItemRect(dlg.lst.currentItem()).adjusted(8, 8, -8, -28); seen = [((c >> 16) & 255, (c >> 8) & 255, c & 255) for c, _n in Shot(dlg.lst.viewport()).colors(q)][:3]
                if not any(near(c, want) for c in seen) or name == "own" and f"#{own[0]:02X}{own[1]:02X}{own[2]:02X}" not in dlg.ink.currentText():
                    bad.append(f"{name} in the list: {seen}, box says {dlg.ink.currentText()!r}")
                for page in (0, 1):
                    got = placed(page)
                    if not (near(got[0], want) and near(got[1], want) and min(got[2]) == 255):
                        bad.append(f"{name} on page {page + 1}: {got}, should be {want}")
                if pymupdf.Pixmap(stamp_png(sig)).samples[3::4] != shape or sig.read_bytes() != was:
                    bad.append(f"{name}: the shape or the file changed")
            dlg.close(); dlg.deleteLater(); dlg = dialog()
            if "#" not in dlg.ink.currentText() or dlg.ink.count() != len(INKS) + 3:
                bad.append(f"next time: {dlg.ink.currentText()!r}, {dlg.ink.count()} rows")
            choose(dlg, 0)
            if [placed(0), placed(1)] != first or stamp_ink(sig) is not None or dlg.ink.count() != len(INKS) + 2:
                bad.append("Original does not bring the first colour back")
            dlg.lst.setCurrentRow(1 - dlg.lst.currentRow()); b.pump(20)
            if can_tint(solid) or dlg.ink.isEnabled() or not dlg.ink_note.text().startswith("["):
                bad.append(f"solid picture: {dlg.ink_note.text()!r}")
            dlg.close(); dlg.deleteLater()
        i18n.LANG = lang; dlg = dialog(); choose(dlg, 4); sig.unlink(); again = add_stamp_from_image(str(f), "me"); dlg.close(); dlg.deleteLater()
        if again != sig or stamp_ink(again) is not None:
            bad.append("a new picture got the colour of the one that was deleted")
    finally:
        QColorDialog.getColor = pick; i18n.LANG = lang
        for s in list_stamps():
            s.unlink()
    return not bad, "; ".join(bad[:6]) or "ok"


@check("page list after every command that changes pages — rotate (top buttons, buttons on the picture twice, many pages), straighten, file dropped, copy and paste, from another window, blank, undo, redo: at once every picture has its page's shape, none overlap, a click hits the right page, the list does not jump")
def _(b):
    from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, Qt, QUrl
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtTest import QTest
    bad, tall, wide = [], (595, 842), (842, 595)

    def doc(*sizes):
        d = pymupdf.open()
        for i, (w_, h) in enumerate(sizes):
            d.new_page(width=w_, height=h).insert_text((72, 100), f"PAGE {i + 1} text", fontname="ar", fontfile=latin_font(), fontsize=24)
        return d

    def tidy(w, what):
        """ไม่สลับหน้าต่าง ไม่ย่อขยาย: ผลต้องถูกทันที."""
        th = w.thumbs; b.pump(30); n = th.count(); rs = [th.visualItemRect(th.item(i)) for i in range(n)]
        gaps = {rs[i + 1].top() - rs[i].bottom() for i in range(n - 1)}; wrong = []
        for i in range(n):
            s, r = th.item(i).icon().availableSizes()[0], w.doc[i].rect
            if abs(s.width() / s.height() - r.width / r.height) > 0.03 or not rs[i].contains(th._icon_rect(th.item(i))) or th.viewport().rect().contains(rs[i].center()) and th.itemAt(rs[i].center()) is not th.item(i):
                wrong.append(i + 1)
        if n != w.doc.page_count or len(gaps) != 1 or min(gaps) < 1 or wrong:
            bad.append(f"{what}: {n} rows for {w.doc.page_count} pages, space between them {sorted(gaps)}, wrong picture {wrong[:5]}")
    for sizes in ((wide,) * 3, (tall, wide, tall), (wide,) * 40):
        w = b.win(doc(*sizes)); th = w.thumbs; name = f"{len(sizes)} pages: "; mid = len(sizes) // 2; tidy(w, name + "opened")
        w.set_mode("select"); w.viewer.goto(mid); th.setCurrentRow(mid); b.pump(40)
        spot = lambda i: th.visualItemRect(th.item(i)).top()
        y = spot(mid); w._rotate_pages([mid], 90); tidy(w, name + "rotate one")
        if len(sizes) > 5 and abs(spot(mid) - y) > 2:
            bad.append(f"{name}the rotated page moved {spot(mid) - y} px in the list")
        th.selectAll(); w.a_rot_r.trigger(); tidy(w, name + "rotate all"); w.undo(); tidy(w, name + "undo"); w.redo(); tidy(w, name + "redo")
        th.clearSelection(); th.scrollToItem(th.item(mid)); b.pump(30); at = QPointF(th._icon_rect(th.item(mid)).center() - QPoint(30, 0))
        b.qa.sendEvent(th.viewport(), QMouseEvent(QEvent.MouseMove, at, th.viewport().mapToGlobal(at), Qt.NoButton, Qt.NoButton, Qt.NoModifier)); b.pump(30)
        turn = w.doc[mid].rotation; right = th.rot_bar.findChildren(b.main.QToolButton)[0]
        for k in (1, 2):                      # กดปุ่มเดิมที่เดิมสองครั้งติดกัน ไม่ขยับเมาส์
            if not th.rot_bar.isVisible() or th._hover_row != mid:
                bad.append(f"{name}turn button gone before click {k}"); break
            QTest.mouseClick(right, Qt.LeftButton); tidy(w, name + f"turn button, click {k}")
            if not th.visualItemRect(th.item(mid)).contains(th.rot_bar.geometry()):
                bad.append(f"{name}after click {k} the turn button lies on another page")
        if (w.doc[mid].rotation - turn) % 360 != 180:
            bad.append(f"{name}two clicks turned the page by {(w.doc[mid].rotation - turn) % 360}")
        if len(sizes) > 5:
            continue
        md = QMimeData(); md.setUrls([QUrl.fromLocalFile(b.file(doc(tall, wide)))]); r = th.visualItemRect(th.item(0))
        _drop(b, th.viewport(), md, QPoint(r.center().x(), r.bottom() - 4)); tidy(w, name + "file dropped")
        th.clearSelection(); th.item(1).setSelected(True); th.item(2).setSelected(True); w.copy_pages(); w.paste_pages(0); tidy(w, name + "copy and paste")
        w._rotate_pages([0, 1], -90); tidy(w, name + "rotate the pasted pages")
        o = b.win(doc(wide, tall)); o.thumbs.selectAll(); w._pages_dropped(o.thumbs, 1); tidy(w, name + "dragged from another window"); w._rotate_pages([1], 90); tidy(w, name + "rotate a page from another window")
        w.insert_blank(); tidy(w, name + "blank page"); w._rotate_pages([w.viewer.current], 90); tidy(w, name + "rotate the blank page")
        for st in w._states() + o._states():
            st.dirty = False
        o.close()
    d = doc(tall, tall, tall); d[1].insert_text((300, 500), "SIDEWAYS WORDS", fontname="ar", fontfile=latin_font(), fontsize=20, rotate=90); d[1].set_rotation(90)
    w = b.win(d); w.set_mode("edittext"); w.viewer.goto(1); tidy(w, "turned page opened"); p = next((p for p in w.viewer.paras_on(1) if "SIDEWAYS" in p.text), None)
    if p is None or w._straight("edittext", 1, pymupdf.Rect(p.bbox)) is None or w.doc[1].rotation:
        bad.append(f"the turned page is not straightened for editing: {p and p.text}, turned {w.doc[1].rotation}")
    tidy(w, "straighten to edit")
    return not bad, "; ".join(bad)[:900] or "ok"
