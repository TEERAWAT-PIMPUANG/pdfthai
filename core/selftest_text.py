"""ทดสอบการแก้ข้อความบนหน้า (docs/LESSONS.md กฎข้อ 7): คลิกแล้วไม่ขยับ แก้คำเดียวบรรทัดอื่นอยู่ที่เดิม ที่เห็นตอนพิมพ์ = ที่บันทึก
และข้อความในภาพสแกน (ขนาด/เส้นฐาน/สี วัดจากหมึกจริง). ข้อมูลสมมติเท่านั้น. ลงทะเบียนต่อท้าย core/selftest_gui.py
"""
from __future__ import annotations

import pymupdf

from . import fontstyle, reflow, scanstyle, textmove
from . import textedit as T
from .selftest_gui import check, latin_font, sarabun

Z = 2.0                        # ซูมที่ใช้เทียบภาพ
L3 = ("The goods described below were packed in good order", "and condition at the port of loading and will be sent",
      "to the buyer without delay after customs clearance.")
PAPER, INK = (0.97, 0.95, 0.88), (0.15, 0.15, 0.35)


# ---------------------------------------------------------------- ตัวช่วย
def _norm(s: str) -> str:
    """Arial บน Windows: ช่องว่าง = NBSP, ขีด = U+00AD."""
    return s.replace("\xa0", " ").replace("\xad", "-")


def _bold() -> str:
    from . import fontdb
    idx = fontdb.by_name()
    return next((idx[n] for n in ("arialbold", "arialbd", "liberationsansbold", "dejavusansbold") if n in idx), latin_font())


def _sheet(w=420, h=330) -> tuple:
    d = pymupdf.open(); p = d.new_page(width=w, height=h)
    for name, file in (("ar", latin_font()), ("ab", _bold()), ("sb", sarabun())):
        p.insert_font(name, file)
    return d, p


def _html(p, r, html: str, size=14, lh=22):
    from pathlib import Path
    from .thaitext import insert_text_box
    insert_text_box(p, pymupdf.Rect(r), html, f"@font-face{{font-family:s;src:url(s.ttf);}}*{{font-family:s;font-size:{size}px;line-height:{lh}px;color:#000}}",
                    Path(sarabun()).read_bytes(), "s.ttf")


def _kind(kind: str) -> tuple:
    """เอกสารหนึ่งหน้าที่มีย่อหน้าแบบ kind + คำที่ใช้หาย่อหน้านั้น."""
    d, p = _sheet(); fa, fb, fs = (pymupdf.Font(fontfile=f) for f in (latin_font(), _bold(), sarabun()))
    put = lambda x, y, t, f="ar", s=11, c=0: p.insert_text((x, y), t, fontname=f, fontsize=s, color=c)
    word = "goods"
    if kind in ("3 lines", "indent"):
        pad = "      " if kind == "indent" else ""                       # ย่อหน้าเข้าด้วยช่องว่างของฟอนต์อื่น
        put(60, 80, pad, "sb") if pad else None
        for i, t in enumerate(L3):
            put(60 + (fs.text_length(pad, 11) if not i else 0), 80 + 17.5 * i, t)
    elif kind == "thai":
        _html(p, (60, 60, 380, 170), "เรียน ผู้จัดการฝ่ายขนส่งสินค้า ตามที่บริษัทได้สั่งซื้อสินค้าทั้งหมดสิบสองกล่อง ขอให้จัดส่งภายในวันศุกร์นี้ที่คลังสินค้าใหญ่"); word = "ศุกร์"
    elif kind == "justified":                                            # ชิดสองด้าน + คำหนาอยู่กลางบรรทัด
        for i, t in enumerate(("The carrier shall deliver the goods described in this bill", "to the named consignee or to order in accordance with the",
                               "terms printed on the reverse side of this document and", "nothing more than that.")):
            ws = t.split(" "); fonts = [("ab", fb) if w in ("consignee", "reverse") else ("ar", fa) for w in ws]
            gap = (300 - sum(f.text_length(w, 11) for w, (_n, f) in zip(ws, fonts))) / (len(ws) - 1) if i < 3 else fa.text_length(" ", 11); x = 60
            for w, (n, f) in zip(ws, fonts):
                put(x, 80 + 15 * i, w + " ", n); x += f.text_length(w, 11) + gap
    elif kind == "bold":
        x = 60
        for n, f, t in (("ar", fa, "Please deliver the goods to "), ("ab", fb, "Example Trading"), ("ar", fa, " before noon")):
            put(x, 80, t, n); x += f.text_length(t, 11)
    elif kind == "right":
        for i, t in enumerate(("1,250.00", "1,310.50", "2,410.50")):
            put(60, 80 + 18 * i, f"Item {i}"); put(360 - fa.text_length(t, 11), 80 + 18 * i, t)
        word = "1,310.50"
    elif kind == "underline":
        t = "Terms for the goods below"; put(60, 80, t, s=12); p.draw_line((60, 82), (60 + fa.text_length(t, 12), 82), width=0.7)
    elif kind == "white":                                                # ตัวขาวบนพื้นเข้ม
        p.draw_rect((50, 62, 370, 90), color=None, fill=(0.1, 0.2, 0.5)); put(60, 80, "White words for the goods here", s=13, c=(1, 1, 1))
    elif kind == "columns":                                              # จัดคอลัมน์ด้วยช่องว่าง
        put(60, 80, "goods" + " " * 14 + "Qty 12" + " " * 9 + "Price 4,500.00")
    elif kind == "cell":                                                 # ช่องตารางที่สูงพอดีตัวอักษร: แถวล่างชิดจนเหลือที่น้อยกว่าหางตัวอักษร
        for y in (70.6, 82.6, 95):
            p.draw_line((56, y), (250, y), width=0.6)
        for x in (56, 150, 250):
            p.draw_line((x, 70.6), (x, 95), width=0.6)
        put(60, 80, "goods A-1"); put(156, 80, "12 pcs"); put(60, 92.4, "boxes"); put(156, 92.4, "7 pcs")
    elif kind == "scan":
        return _scan([(50, 60 + 18 * i, t) for i, t in enumerate(("Shipment details for the container", "loaded at the port of departure and",
                                                                 "sent to the consignee by sea freight."))] + [(50, 190, "Another paragraph here")]), "Shipment"
    put(60, 200, "Another paragraph further down the page.")
    return pymupdf.open("pdf", d.tobytes()), word


def _scan(rows: list, size=13, draw=None, ocr=None, font="", dpi=200) -> pymupdf.Document:
    """หน้าที่เป็นภาพสแกน (กระดาษสีครีม หมึกน้ำเงินเข้ม) + ข้อความ OCR ที่มองไม่เห็น. rows = [(x, y, ข้อความ)]."""
    from .ocr import _add_invisible_text
    file = font or latin_font(); f = pymupdf.Font(fontfile=file); s = pymupdf.open(); q = s.new_page(width=420, height=260)
    q.insert_font("f", file); q.draw_rect(q.rect, color=None, fill=PAPER)
    for x, y, t in rows:
        q.insert_text((x, y), t, fontname="f", fontsize=size, color=INK)
    if draw:
        draw(q)
    d = pymupdf.open(); p = d.new_page(width=420, height=260); p.insert_image(p.rect, pixmap=q.get_pixmap(dpi=dpi))
    _add_invisible_text(p, [{"text": ocr or t, "bbox": (x, y - size * 0.78, x + f.text_length(t, size), y + size * 0.22)} for x, y, t in rows], 1.0)
    return pymupdf.open("pdf", d.tobytes())


def _para(page, word: str):
    return next(q for q in T.paragraphs_on_page(page) if word in _norm(q.text))


def _zoom(b, v):
    v.set_zoom(Z); b.pump(60); b.until(lambda: v.pages[0].rendered_zoom == v.zoom, 5); b.pump(20)      # ระหว่างรอ หน้าเป็นภาพเก่าที่ยืดไว้


def _see(w, r):
    """ส่วน r (pt) ของหน้าแรกอย่างที่ตาเห็น: ภาพหน้า + สิ่งที่กล่องแก้วาดทับ (ไม่รวมกรอบ/เคอร์เซอร์)."""
    from PySide6.QtGui import QPainter, QPixmap
    v = w.viewer; pw = v.pages[0]; pm = pw.pixmap(); out = QPixmap(pm.size()); out.setDevicePixelRatio(pm.devicePixelRatio())
    p = QPainter(out); p.drawPixmap(0, 0, pm)
    if v.inline_active():
        v.inline.paint(p)
    p.end()
    k = pm.devicePixelRatio(); a = pw.disp_rect(pymupdf.Rect(r)).toRect()
    return out.toImage().copy(round(a.x() * k), round(a.y() * k), round(a.width() * k), round(a.height() * k))


def _unlike(a, b, tol=40) -> int:
    """จำนวนจุดที่ต่างกันจนตาเห็น."""
    from PySide6.QtGui import QImage
    a, b = (i.convertToFormat(QImage.Format_RGB888) for i in (a, b))
    if a.size() != b.size():
        return -1
    n, w = 0, a.width() * 3
    for y in range(a.height()):
        p, q = (bytes(i.constScanLine(y))[:w] for i in (a, b))
        if p != q:
            n += sum(max(abs(p[c + k] - q[c + k]) for k in (0, 1, 2)) > tol for c in range(0, w, 3))
    return n


def _lines(page) -> list[tuple]:
    """(ข้อความ, x, เส้นฐาน, ขอบขวา) ของทุกบรรทัด."""
    return [(_norm(l.text), round(l.origin.x, 1), round(l.origin.y, 1), round(l.bbox.x1, 1)) for l in T.lines_on_page(page)]


# ---------------------------------------------------------------- เทสต์
@check("edit text: nothing on the page moves on click; typing changes only its own line; what is seen while typing = what is saved; undo gives the same picture back")
def _(b):
    bad, plans = [], {}
    for kind in ("3 lines", "indent", "thai", "justified", "bold", "right", "underline", "white", "columns", "cell", "scan"):
        d, word = _kind(kind); w = b.win(d, mode="edittext", size=(1000, 800)); v = w.viewer; _zoom(b, v)
        page = w.doc[0]; pa = _para(page, word); r = (pa.bbox + (-6, -6, 40, 6)) & page.rect; was = _lines(page)
        a = _see(w, r); w._start_inline(0, pa); ie = v.inline
        got = [_unlike(a, _see(w, r))]                                      # คลิก
        ie.edit.insertPlainText("z"); typed = _see(w, r)
        above = pymupdf.Rect(r.x0, r.y0, r.x1, pa.lines[-2].origin.y + pa.first.size * 0.3) if len(pa.lines) > 1 else None
        if above:                                                            # พิมพ์ท้ายย่อหน้า: ทุกบรรทัดก่อนหน้าไม่ขยับแม้แต่จุดเดียว
            now = _see(w, above); v.inline.layers, keep = [], v.inline.layers
            got.append(_unlike(_see(w, above), now)); v.inline.layers = keep
        else:
            got.append(0)
        ie.timer.stop(); ie._preview(); shown = _see(w, r); got += [_unlike(typed, shown), len(ie.layers)]      # ภาพจริงมาแทนสิ่งที่เห็นตอนพิมพ์
        plans[kind] = [x.line for x in ie.plan.rows]
        v.finish_inline(); b.pump(5); v.rerender([0]); got.append(_unlike(shown, _see(w, r)))                   # บันทึกแล้ว
        new = _lines(w.doc[0]); kept = [x for x in was if x in new]; got.append(len(was) - len(kept))            # เปลี่ยนบรรทัดเดียว
        w.undo(); b.pump(30); v.render_visible(); got.append(_unlike(a, _see(w, r)))
        if got != [0, 0, got[2], 0, 0, 1, 0] or got[2] > (30 if kind == "thai" else 3) or "z" not in "".join(x[0] for x in new):
            bad.append((kind, dict(zip(("click", "lines above", "typed vs saved", "left over", "saved", "lines changed", "undo"), got)), [x for x in was if x not in new][:3]))
        w.cur.dirty = False; w.close(); b.pump(10)
    return not bad, f"{bad or 'all 0'}, rows drawn anew {plans}"


@check("edit text: words before the edit and the other lines keep their exact place, wrapped or not; columns made with spaces and fill-in blanks stay")
def _(b):
    bad = []
    for kind, a, z in (("3 lines", "described", "discribed"), ("3 lines", "goods", "goods and spare parts"), ("indent", "below", "belov"), ("justified", "order", "ordex"),
                       ("justified", "bill", "bil"), ("columns", "12", "13"), ("thai", "สิบสอง", "สิบสาม")):
        d, word = _kind(kind); pa = _para(d[0], word); was = {}
        for l in pa.lines:
            was[_norm(l.text)] = (l.origin.y, dict(zip((m for m in range(len(l.text))), l.at or l.xs)))
        text = pa.text; at = text.index(a) if a in text else _norm(text).index(a); ed = T.BlockEditor(d, pa)
        res = ed.commit(text[:at] + z + text[at + len(a):], T.BlockOptions()); new = _para(d[0], word)
        grew = len(new.lines) - len(pa.lines); shift = {round(n.origin.y - o.origin.y, 1) for o in pa.lines for n in new.lines if o.text == n.text}
        hit = next(i for i, l in enumerate(pa.lines) if a in _norm(l.text)); old, now = pa.lines[hit], new.lines[hit]
        head = _norm(old.text)[:_norm(old.text).index(a)]; xs = [abs((now.at or now.xs)[i] - (old.at or old.xs)[i]) for i in range(len(head))] if _norm(now.text).startswith(head) else [99]
        same = sum(any(o.text == n.text and abs(o.bbox.x1 - n.bbox.x1) < 0.2 and abs(o.origin.x - n.origin.x) < 0.2 for n in new.lines) for o in pa.lines)
        if not res.ok or same < len(pa.lines) - 1 - (grew > 0) or max(xs, default=0) > (3 if kind == "justified" else 0.8) or grew == 0 and shift - {0.0}:
            bad.append((kind, a, z, f"unchanged lines {same}/{len(pa.lines) - 1}", f"moved down {shift}", f"words before moved {max(xs, default=0):.1f} pt"))
    d, p = _sheet(); f = pymupdf.Font(fontfile=latin_font()); sp = f.text_length(" ", 11)
    for i, t in enumerate(("Name of the driver", "Licence plate", "Telephone")):                # บรรทัดให้กรอก: ช่องว่างยาวถึงขอบขวา
        p.insert_text((60, 80 + 18 * i), t + " " * int((300 - f.text_length(t, 11)) / sp), fontname="ar", fontsize=11)
    d = pymupdf.open("pdf", d.tobytes()); pa = _para(d[0], "Licence"); y = [l[2] for l in _lines(d[0])]
    joined = "\n" not in pa.text and len(pa.lines) > 1
    T.BlockEditor(d, pa).commit(pa.text.replace("plate", "plate no."), T.BlockOptions()); rows = sorted(_lines(d[0]), key=lambda l: l[2])
    if joined or [l[2] for l in rows] != y or not rows[1][0].startswith("Licence plate no."):
        bad.append(("fill-in lines", joined, rows))
    return not bad, f"{bad or 'ok'}"


@check("edit box: click, Home/End, arrows, double and triple click land on the letters seen; Ctrl+Z and Ctrl+Y work; a box left as it was changes nothing")
def _(b):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    d, word = _kind("3 lines"); w = b.win(d, mode="edittext", size=(1000, 800)); v = w.viewer; _zoom(b, v)
    w._start_inline(0, _para(w.doc[0], word)); ie = v.inline; e = ie.edit; pw = v.pages[0]; text = _norm(ie.text()); out = {}
    vp = e.viewport(); at = lambda s, dx=0.6: vp.mapFrom(pw, (lambda r: QPoint(round(r.left() + dx * Z), round(r.center().y())))(pw.disp_rect(w.doc[0].search_for(s)[0])))
    pos = lambda: e.textCursor().position(); sel = lambda: _norm(e.textCursor().selectedText()); gap = lambda: b.pump(0)
    for s in ("condition", "delay", "The"):                                 # ช่องไฟกลางคำ/ต้นแถว/แถวสุดท้าย
        QTest.mouseClick(vp, Qt.LeftButton, Qt.NoModifier, at(s)); out["click " + s] = pos() == text.index(s); gap()
    QTest.mouseClick(vp, Qt.LeftButton, Qt.NoModifier, at("condition")); x0 = e.cursorRect().x(); QTest.keyClick(e, Qt.Key_Down); QTest.keyClick(e, Qt.Key_Up)
    out["down, up = same place"] = pos() == text.index("condition") and e.cursorRect().x() == x0
    QTest.keyClick(e, Qt.Key_Home); out["Home"] = pos() == text.index("and condition"); QTest.keyClick(e, Qt.Key_End); out["End"] = text[:pos()].rstrip().endswith("will be sent")
    QTest.keyClick(e, Qt.Key_Home, Qt.ShiftModifier); out["Shift+Home"] = sel().strip() == L3[1]
    QTest.mouseDClick(vp, Qt.LeftButton, Qt.NoModifier, at("buyer", 4)); out["double click"] = sel().strip() == "buyer"
    QTest.mouseClick(vp, Qt.LeftButton, Qt.NoModifier, at("buyer", 4)); out["triple click"] = len(sel()) >= len(L3[2])
    QTest.qWait(1); e.selectAll(); out["Ctrl+A"] = len(sel()) == len(text)
    c = e.textCursor(); c.setPosition(len(text)); e.setTextCursor(c); QTest.keyClicks(e, " now"); typed = _norm(ie.text())
    for _k in range(8):
        QTest.keyClick(e, Qt.Key_Z, Qt.ControlModifier)
    back = _norm(ie.text())
    for _k in range(8):
        QTest.keyClick(e, Qt.Key_Y, Qt.ControlModifier)
    out["Ctrl+Z, Ctrl+Y"] = typed == text + " now" and back == text and _norm(ie.text()) == typed
    for _k in range(8):
        QTest.keyClick(e, Qt.Key_Z, Qt.ControlModifier)
    v.finish_inline(); b.pump(20); out["nothing to save"] = not w.cur.dirty and not w.cur.history
    d, word = _kind("underline"); w = b.win(d, mode="edittext", size=(1000, 800)); b.pump(60); w._start_inline(0, _para(w.doc[0], word)); ie = w.viewer.inline; had = ie._marks()
    QTest.keyClick(ie.edit, Qt.Key_Z, Qt.ControlModifier); out["Ctrl+Z at once keeps the underline"] = any(m[2] for m in had) and ie._marks() == had and not ie.restyled; w.viewer.finish_inline()
    return all(out.values()), ", ".join(f"{k}: {'ok' if x else 'NO'}" for k, x in out.items())


@check("edit text: when the engine fails, the words typed stay on the screen, the failure is told, and the text is still saved")
def _(b):
    d, word = _kind("3 lines"); w = b.win(d, mode="edittext", size=(1000, 800)); v = w.viewer; _zoom(b, v)
    w._start_inline(0, _para(w.doc[0], word)); ie = v.inline; r = ie.para.bbox + (0, -4, 60, 4); a = _see(w, r); out = []
    for name, mod in (("compose", reflow), ("solve", T)):
        real = getattr(mod, name)

        def boom(*_a, **_k):
            raise RuntimeError("no memory")
        setattr(mod, name, boom)
        try:
            ie.edit.insertPlainText(" Q"); ie.timer.stop(); out.append((name, "[" in ie.status.text() and "no memory" in ie.status.text(), 60 < _unlike(a, _see(w, r)) < 60000, "".join(_norm(x[1]) for x in ie.layers if isinstance(x[1], str)).endswith("clearance." + " Q" * (len(out) + 1))))
        finally:
            setattr(mod, name, real)
    ie.edit.insertPlainText("!"); ie.timer.stop(); clean = not any(isinstance(x[1], str) for x in ie.layers); v.finish_inline(); b.pump(20); saved = "clearance. Q Q!" in " ".join(_norm(w.doc[0].get_text()).split())
    return all(all(x[1:]) for x in out) and clean and saved, f"told / seen / drawn {out}, normal again {clean}, saved {saved}"


@check("picture OCR that finishes after the window was closed is dropped without an error")
def _(b):
    w = b.win(_kind("3 lines")[0]); st = w.cur; w.cur.dirty = False; w.close(); b.pump(10); out = []
    for f in (lambda: w._auto_ocr_images_done(st, 0, [], ""), lambda: w._auto_ocr_done(st, 0, [], "")):
        try:
            f(); out.append("ok")
        except Exception as e:
            out.append(repr(e))
    return out == ["ok", "ok"], str(out)


@check("scan: size, line and weight are read right next to table lines, underlines, few descenders, wide gaps and letters OCR missed")
def _(b):
    f, th = pymupdf.Font(fontfile=latin_font()), pymupdf.Font(fontfile=sarabun()); out, bad = [], []
    box = lambda x0, x1, y0, y1: lambda q: [q.draw_line(a, z, width=0.8) for a, z in (((x0, y0), (x1, y0)), ((x0, y1), (x1, y1)), ((x0, y0), (x0, y1)), ((x1, y0), (x1, y1)))]
    long = "sent to the consignee by sea freight."
    for name, rows, size, draw, ocr, font in (
            ("few descenders", [(50, 100, long)], 13, None, None, ""),
            ("table cell", [(50, 100, "Freight")], 11, box(46, 100, 88.8, 104.6), None, ""),
            ("Thai table cell", [(50, 100, "น้ำหนัก")], 12, box(46, 110, 86.5, 105.5), None, sarabun()),
            ("underlined", [(50, 100, "Total amount")], 12, lambda q: q.draw_line((50, 101.7), (50 + f.text_length("Total amount", 12), 101.7), width=0.7), None, ""),
            ("letters missed", [(50, 100, "ตู้คอนเทนเนอร์ที่ท่าเรือ")], 13, None, "ตูคอนเทนเนอรทีทาเรือ", sarabun()),
            ("gap", [(50, 100, "Total"), (150, 100, "4,500.00")], 12, None, None, ""),
            ("bold", [(50, 100, "Payment terms and conditions")], 12, None, None, _bold())):
        d = _scan(rows, size, draw, ocr, font); g = th if font == sarabun() else f; x1 = rows[-1][0] + g.text_length(rows[-1][2], size)
        st = scanstyle.sample(d[0], pymupdf.Rect(50, 100 - size * 0.78, x1, 100 + size * 0.22)); t = ocr or " ".join(r[2] for r in rows)
        m = scanstyle.match(st, t, T._scan_font_files(font == sarabun())) if st else None
        got = (m.size / size - 1, (m.baseline - 100) / size, m.bold) if m else (9, 9, None); out.append(f"{name} {got[0]:+.0%} {got[1]:+.0%}")
        if abs(got[0]) > 0.08 or abs(got[1]) > 0.06 or got[2] != (name == "bold"):
            bad.append(name)
    return not bad, f"wrong: {bad or 'none'} — size and base line against the truth: {', '.join(out)}"


@check("scan: after one line is edited the paragraph is still one paragraph; the next edit keeps the size, the old place is clean paper, moving and pushing down leave no white strip")
def _(b):
    d, word = _kind("scan"); pa = _para(d[0], word); T.BlockEditor(d, pa).commit(pa.text.replace("the port", "the big port"), T.BlockOptions())
    p1 = _para(d[0], word); kinds = [l.ocr for l in p1.lines]
    r = T.BlockEditor(d, p1).commit(p1.text.replace("consignee", "new consignee"), T.BlockOptions()); p2 = _para(d[0], word); sizes = [round(l.size, 1) for l in p2.lines if not l.ocr]
    base = [round(l.origin.y - 60 - 18 * i, 1) for i, l in enumerate(p2.lines) if not l.ocr]
    textmove.move_paragraph(d, p2, 40, 30); p3 = _para(d[0], word); real = [l.ocr for l in p3.lines] == [True, False, False]; moved = [len(p3.lines), round(p3.lines[0].bbox.x0 - pa.lines[0].bbox.x0)]
    textmove.delete_paragraph(d, p3); px = d[0].get_pixmap(dpi=100, clip=pymupdf.Rect(40, 40, 400, 160)); left = px.color_count()
    d, word = _kind("scan"); pa = _para(d[0], word)
    res = T.BlockEditor(d, pa).commit(pa.text + " " + " ".join(["All goods are packed in new boxes and every box has a number."] * 5), T.BlockOptions())
    px = d[0].get_pixmap(dpi=72); paper = px.pixel(5, 5); strip = [y for y in range(8, 252) if max(abs(a - c) for a, c in zip(px.pixel(410, y), paper)) > 3]
    ok = len(p1.lines) == 3 and kinds == [True, False, True] and r.ok and len(sizes) == 2 and all(abs(s - 13) < 0.5 for s in sizes) and all(abs(v) < 0.8 for v in base) \
        and real and moved[0] == 3 and abs(moved[1] - 40) <= 1 and left == 1 and res.pushed > 5 and not strip
    return ok, f"lines {len(p1.lines)} read from the picture {kinds}, sizes {sizes} (13), off the line {base} pt, moved {moved} (typed words still text: {real}), colours left where it was {left}, pushed {res.pushed:.0f} pt, white strip {strip[:3]}"


def _word(codes=True, ring=" ") -> pymupdf.Document:
    """ไฟล์แบบ Microsoft Word: ฟอนต์เดียวฝัง 2 ชุด (ไทย / อังกฤษ+ตัวเลข ไม่มีตัว Q ทั้งคู่), 'ำ' วาดด้วย ํ + า และตารางจดผิดว่า า = 'ำ', ํ = ring, ้ = ช่องว่าง.
    codes=False: ฟอนต์ที่ฝังไม่มีตารางรหัสด้วย (แบบ Print to PDF) ต้องดูจากรูปร่าง."""
    import io
    import struct
    from fontTools.ttLib import TTFont
    from fontTools.ttLib.tables._g_l_y_f import Glyph
    from fontTools.ttLib.tables.DefaultTable import DefaultTable
    from .thaitext import _CMAP_HEAD, _CMAP_TAIL, _parse_cmap
    def part(keep):
        f = TTFont(sarabun()); m = f.getBestCmap(); lost = {g for c, g in m.items() if not keep(c)} - {g for c, g in m.items() if keep(c)}
        for g in lost:
            e = Glyph(); e.numberOfContours = 0; f["glyf"][g] = e; f["hmtx"][g] = (0, 0)
        for g, (wide, left) in list(f["hmtx"].metrics.items()):
            f["hmtx"][g] = (round(wide * 1.08), left)                      # กว้างไม่เท่าฟอนต์ไหนในเครื่อง: ต้องใช้ฟอนต์ในไฟล์เท่านั้น
        for t in f["cmap"].tables:
            t.cmap = {c: g for c, g in t.cmap.items() if keep(c)}
        for n in f["name"].names:
            if n.nameID in (1, 3, 4, 6, 16):
                n.string = "ZqForm"
        f["morx"] = DefaultTable("morx"); f["morx"].data = struct.pack(">HHIIIII", 2, 0, 1, 0, 16, 0, 0)           # ตารางจัดอักษรของ Apple แบบว่าง (TH SarabunIT๙ มี): 'ำ' ไม่ถูกแยกให้
        buf = io.BytesIO(); f.save(buf); return buf.getvalue(), m
    (a, m), (lat, _m) = part(lambda c: c == 32 or 0xE00 < c < 0xE80 and c != 0xE33), part(lambda c: c < 0xE00 and c != 81)
    d = pymupdf.open(); p = d.new_page(width=420, height=160); p.insert_font("th", fontbuffer=a); p.insert_font("la", fontbuffer=lat); order = TTFont(io.BytesIO(a)).getReverseGlyphMap()
    p.insert_text((60, 80), "ภาษาไทยบ้านจ\u0e4dานวน", fontname="th", fontsize=16); p.insert_text((62 + pymupdf.Font(fontbuffer=a).text_length("ภาษาไทยบ้านจ\u0e4dานวน", 16), 80), "100 items", fontname="la", fontsize=16)
    d = pymupdf.open("pdf", d.tobytes()); wrong = {order[m[0xE32]]: "\u0e33", order[m[0xE4D]]: ring, **({order[m[0xE49]]: " "} if codes else {})}
    for x in {f[0] for f in d[0].get_fonts()}:
        cx = int(d.xref_get_key(x, "ToUnicode")[1].split()[0]); t = _parse_cmap(d.xref_stream(cx))
        if any("\u0e00" < u for u in t.values()):
            t.update(wrong)
        d.update_stream(cx, _CMAP_HEAD + b"%d beginbfchar\n" % len(t) + b"".join(b"<%04X> <%s>\n" % (g, u.encode("utf-16-be").hex().encode()) for g, u in sorted(t.items())) + b"endbfchar\n" + _CMAP_TAIL)
    if not codes:
        for x in range(1, d.xref_length()):
            if d.xref_get_key(x, "FontFile2")[0] == "xref":
                fx = int(d.xref_get_key(x, "FontFile2")[1].split()[0]); f = TTFont(io.BytesIO(d.xref_stream(fx))); del f["cmap"]; buf = io.BytesIO(); f.save(buf); d.update_stream(fx, buf.getvalue())
    return pymupdf.open("pdf", d.tobytes())


@check("a file from Microsoft Word: Thai letters listed wrong in the file are read right and found; editing keeps the file's own font, only a letter it does not have gets another font")
def _(b):
    from .textfix import fix_document
    from .thaitext import _parse_cmap, normalize_thai, search_page
    want, bad, out = "ภาษาไทยบ้านจำนวน100 items", [], []
    if _parse_cmap(b"beginbfrange <0001> <0003> [<0E01> <0E02> <00660069>] <0010> <0012> <0E10> endbfrange") != {1: "ก", 2: "ข", 3: "fi", 16: "ฐ", 17: "ฑ", 18: "ฒ"}:
        bad.append("letters listed one by one in the file are lost")       # เขียนตารางใหม่แล้วตัวอื่นต้องไม่หาย
    said = lambda d: _norm(normalize_thai(d[0].get_text())).replace("\n", "").replace("จำนวน 100", "จำนวน100").strip()
    for codes, ring in ((True, " "), (True, "\u0e49"), (False, " "), (False, "\u0e49")):
        d = _word(codes, ring); broken = said(d); was = d[0].get_pixmap(dpi=100).samples; fix_document(d); d = pymupdf.open("pdf", d.tobytes()); found = [len(search_page(d[0], t)) for t in ("ภาษา", "จำนวน", "บ้าน")]
        out.append(f"{broken!r} -> {said(d)!r}")
        if broken == want or said(d) != want or found != [1, 1, 1] or d[0].get_pixmap(dpi=100).samples != was or fix_document(d) != (0, 0):
            bad.append(f"with codes {codes}, ring listed as {ring!r}: {out[-1]}, found {found}")
    d = _word(); fix_document(d); src = pymupdf.open("pdf", d.tobytes()).tobytes()
    for new, kind, other in (("ภาษาไทยบ้านจำนวน100 item", "embedded", ""), ("ภาษาไทยบ้านจำนวน1050 items", "embedded", ""), ("ภาษาไทยบ้านจำนวนมาก100 items", "embedded", ""), ("ภาษาไทยบ้านจำนวน100 Qitems", "part", "Q")):
        d = pymupdf.open("pdf", src); before = d[0].get_pixmap(dpi=144); pa = T.paragraphs_on_page(d[0])[0]; r = T.BlockEditor(d, pa).commit(new if " 100" not in _norm(pa.text) else new.replace("100", " 100").replace("1050", " 1050"), T.BlockOptions())
        after = d[0].get_pixmap(dpi=144); end = int((60 + 1.08 * pymupdf.Font(fontfile=sarabun()).text_length("ภาษาไทย", 16)) * 2) - 2
        moved = sum(abs(before.pixel(x, y)[0] - after.pixel(x, y)[0]) > 40 for y in range(100, 190) for x in range(110, end))
        odd = "".join(s["text"] for bl in d[0].get_text("dict")["blocks"] for l in bl.get("lines", []) for s in l["spans"] if "ZqForm" not in s["font"].replace(" ", "")).strip()
        if said(d) != new or r.font_kind != kind or moved or odd != other:
            bad.append(f"{new!r}: read {said(d)!r}, {r.font_kind} {r.font_label!r}, dots changed before the edit {moved}, in another font {odd!r}")
    return not bad, "; ".join(bad or out)


@check("check boxes and other signs (Wingdings, Symbol, even one the font does not list) stay as they are when the text beside them is edited")
def _(b):
    import io
    from fontTools.ttLib import TTFont
    from .thaitext import _CMAP_HEAD, _CMAP_TAIL, _parse_cmap
    f = TTFont(sarabun()); m = f.getBestCmap()
    for t in f["cmap"].tables:
        t.cmap = {0xF0A8: m[ord("H")], 0xF081: m[ord("O")]}
    for n in f["name"].names:
        n.string = "ZqSigns"
    buf = io.BytesIO(); f.save(buf); d = pymupdf.open(); p = d.new_page(width=420, height=120); p.insert_font("sg", fontbuffer=buf.getvalue()); p.insert_font("ar", latin_font())
    sg = pymupdf.Font(fontbuffer=buf.getvalue())
    for k, c in enumerate("\uf0a8\uf0ff"):                                      # \uf0ff ไม่มีในฟอนต์: วาดด้วยรูปเลข 0 (Word ใช้เป็น ☐)
        p.insert_text((60, 50 + 40 * k), c, fontname="sg", fontsize=16); p.insert_text((62 + (sg.glyph_advance(ord(c)) if k == 0 else sg.glyph_advance(0xE000)) * 16, 50 + 40 * k), f"Invoice copy {k + 1}", fontname="ar", fontsize=12)
    d = pymupdf.open("pdf", d.tobytes())
    for x, *_f in d[0].get_fonts():
        if "ZqSigns" in _f[2]:
            cx = int(d.xref_get_key(x, "ToUnicode")[1].split()[0]); g = {**_parse_cmap(d.xref_stream(cx)), 0: "\uf0ff"}
            d.update_stream(cx, _CMAP_HEAD + b"%d beginbfchar\n" % len(g) + b"".join(b"<%04X> <%s>\n" % (i, u.encode("utf-16-be").hex().encode()) for i, u in g.items()) + b"endbfchar\n" + _CMAP_TAIL)
    f["cmap"].tables = f["cmap"].tables[-1:]; f["cmap"].tables[0].platEncID = 0; buf = io.BytesIO(); f.save(buf)         # ตารางแบบ 'ฟอนต์สัญลักษณ์' อย่างเดียว เหมือน Wingdings
    for x in range(1, d.xref_length()):
        if d.xref_get_key(x, "FontFile2")[0] == "xref" and "ZqSigns" in d.xref_get_key(x, "FontName")[1]:
            d.update_stream(int(d.xref_get_key(x, "FontFile2")[1].split()[0]), buf.getvalue())
    d = pymupdf.open("pdf", d.tobytes()); was = d[0].get_pixmap(dpi=144); bad, out = [], []
    if not pymupdf.Font(fontbuffer=fontstyle.whole((buf.getvalue(),))).has_glyph(0xF0A8):       # ฟอนต์สัญลักษณ์ของเครื่อง (ไฟล์ไม่ได้ฝังมา)
        bad.append("the font of the computer has no sign")
    for k in range(2):
        pa = next(q for q in T.paragraphs_on_page(d[0]) if f"copy {k + 1}" in _norm(q.text)); r = T.BlockEditor(d, pa).commit(pa.text + " now", T.BlockOptions())
        now = d[0].get_pixmap(dpi=144); area = [(x, y) for y in range(70 + 80 * k, 110 + 80 * k) for x in range(116, 140)]
        ink, gone = sum(was.pixel(x, y)[0] < 128 for x, y in area), sum(abs(was.pixel(x, y)[0] - now.pixel(x, y)[0]) > 90 for x, y in area)
        out.append(f"{pa.text[0]!r}: ink {ink}, changed {gone}, font {r.font_kind}")
        if len(pa.text) < 10 or not "\ue000" <= pa.text[0] <= "\uf8ff" or ink < 40 or gone > 6 or f"copy {k + 1} now" not in _norm(d[0].get_text()):
            bad.append(out[-1])
    return not bad, "; ".join(bad or out)


@check("letters set closer or wider than usual (Word: character spacing) stay where they are when the line is edited, and the underline keeps its look")
def _(b):
    bad, out = [], []
    said = "ลงทะเบียนการขนสงทางอากาศ รายการคา ref no 8842 shipping order"
    for how in ("-0.6 Tc", "0.9 Tc", "88 Tz"):
        d = pymupdf.open(); p = d.new_page(width=520, height=120); p.insert_font("sb", sarabun()); p.insert_text((40, 60), said, fontname="sb", fontsize=15)
        p.clean_contents(); x = p.get_contents()[0]; d.update_stream(x, d.xref_stream(x).replace(b"BT", b"BT " + how.encode(), 1))
        c0 = [c for t in p.get_texttrace() for c in t["chars"]]; p.draw_line((c0[0][2][0], 61.1), (c0[24][3][2], 61.1), width=0.3)
        d = pymupdf.open("pdf", d.tobytes()); pa = T.paragraphs_on_page(d[0])[0]
        def seen():
            return [(chr(c[0]), c[2][0], c[3][2] - c[3][0], t["size"]) for t in d[0].get_texttrace() for c in t["chars"] if c[0] != 32]
        def rules():
            return sorted((round(g["rect"].y0 - 60, 2), round(g["width"], 2)) for g in d[0].get_drawings() if g["rect"].width > 20)
        was, line = seen(), rules(); T.BlockEditor(d, pa).commit(pa.text + " x", T.BlockOptions()); now = seen()
        off = max(abs(a[1] - z[1]) for a, z in zip(was, now) if a[2] > 0.1); big = max(abs(a[3] - z[3]) for a, z in zip(was, now)); wide = max(z[2] / max(a[2], 0.1) for a, z in zip(was, now))
        out.append(f"{how}: moved {off:.2f}, size {big:.2f}, wider x{wide:.2f}, underline {line} -> {rules()}")
        if len(was) < 40 or len(now) != len(was) + 1 or [a[0] for a in was] != [z[0] for z in now[:-1]] or rules() != line or len(line) != 1 \
                or (off > 1.2 or wide > 1.03 if "Tz" in how else off > 0.35 or big > 0.01):
            bad.append(out[-1])
    return not bad, "; ".join(bad or out)
