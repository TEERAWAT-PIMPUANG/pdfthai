"""เทสต์รูปที่มีรูปทรงวาดทับ (กล่องที่มีเงาจาก Word/Excel) และรูปที่ห่ออยู่ใน Form XObject: ลบ ย้าย ปรับขนาด แทนที่ คัดลอก.
หน้าทดสอบแต่งขึ้น. ลงทะเบียนกับชุดใน selftest_gui.all_checks()."""
from __future__ import annotations

import pymupdf

from . import heavy, objects
from .keepall import _M, add_resource, packed
from .selftest_box import _Mouse
from .selftest_gui import check

BOX = pymupdf.Rect(330, 600, 503, 651)                   # กล่องที่ตาเห็น
AREA = BOX + (-4.5, -1.5, 4.5, 7.5)                      # รูปของเงา: กว้างกว่ากล่องทุกด้าน เหลื่อมลงล่าง
KINDS = ("fill and frame", "frame only", "rounded", "strips", "blank picture", "wrapped", "all wrapped")


def _shadow(w: int = 91, h: int = 30, blank: bool = False) -> bytes:
    """เงาเบลอ: ดำ จางออกไปทางขอบ (blank = รูปขาวล้วน)."""
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, w, h), not blank); pix.clear_with(255 if blank else 0)
    if not blank:
        pix.set_alpha(bytes(min(110, 28 * min(x, y, w - 1 - x, h - 1 - y)) for y in range(h) for x in range(w)))
    return pix.tobytes("png")


def _photo(r: int, g: int, b: int) -> bytes:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 30), False); pix.clear_with(255); pix.set_rect(pymupdf.IRect(3, 3, 37, 27), (r, g, b)); return pix.tobytes("png")


def _draw(page, code: str) -> None:
    pymupdf.TOOLS._insert_contents(page, f"\n{code}\n".encode(), True)


def _re(page, r) -> str:
    r = pymupdf.Rect(r) * ~page.transformation_matrix; r.normalize(); return f"{r.x0:.3f} {r.y0:.3f} {r.width:.3f} {r.height:.3f} re"


def _base() -> pymupdf.Document:
    """หน้าที่ไม่มีกล่อง: หัวเรื่อง เส้นตาราง รูปอื่น."""
    d = pymupdf.open(); p = d.new_page(width=595, height=842)
    p.insert_text((60, 90), "Sample page with a box", fontsize=16); p.insert_text((340, 560), "Authorized by", fontsize=11)
    p.insert_image(pymupdf.Rect(60, 120, 140, 180), stream=_photo(200, 40, 40))
    _draw(p, f"q 0.75 w {_re(p, (60, 400, 535, 595))} S {_re(p, (60, 480, 535, 595))} S Q")
    return d


def _add(p, kind: str, box=BOX) -> None:
    """กล่องที่มีเงา ตามที่แต่ละโปรแกรมส่งออก: รูปของเงา แล้ววาดรูปทรงทับทันที."""
    area = pymupdf.Rect(box) + (AREA - BOX)
    if kind == "all wrapped":
        d = _base(); d[0].set_contents(heavy.new(d, b" ")); _add(d[0], "fill and frame", box); p.show_pdf_page(p.rect, pymupdf.open("pdf", d.tobytes(garbage=3)), 0); return
    p.insert_image(area, stream=_shadow(blank=kind == "blank picture"), keep_proportion=False)
    if kind == "wrapped":                                # LibreOffice: เงาอยู่ในห่อของตัวเอง สั่งวาดด้วยสถานะจาง ทะเบียนใช้ชุดเดียวกับหน้า
        doc, x = p.parent, p.get_contents()[-1]; own = add_resource(p, "XObject", "Tr", "<</Type/XObject/Subtype/Form/BBox[0 0 595 842]/Group<</S/Transparency/CS/DeviceRGB>>>>")
        gs = add_resource(p, "ExtGState", "EGS", "<</ca 0.8>>"); form = _M.pdf_to_num(_M.pdf_dict_getp(_M.pdf_page_from_fz_page(p.this).obj(), f"Resources/XObject/{own}"))
        doc.update_stream(form, doc.xref_stream(x)); res = doc.get_new_xref(); doc.update_object(res, "<<>>")
        _M.pdf_update_object(pymupdf._as_pdf_document(doc), res, _M.pdf_copy_dict(_M.pdf_dict_gets(_M.pdf_page_from_fz_page(p.this).obj(), "Resources")))
        for o in (form, p.xref):
            doc.xref_set_key(o, "Resources", f"{res} 0 R")
        doc.update_stream(x, f"\nq /{gs} gs /{own} Do Q\n".encode())
    r = _re(p, box); x, y, w, h = map(float, r.split()[:4])
    if kind == "rounded":
        k = 8; r = (f"{x + k} {y} m {x + w - k} {y} l {x + w} {y} {x + w} {y} {x + w} {y + k} c {x + w} {y + h - k} l {x + w} {y + h} {x + w} {y + h} {x + w - k} {y + h} c "
                    f"{x + k} {y + h} l {x} {y + h} {x} {y + h} {x} {y + h - k} c {x} {y + k} l {x} {y} {x} {y} {x + k} {y} c h")
    fill = "" if kind in ("frame only", "blank picture") else f"1 1 0.8 rg {r} f*"
    if kind == "strips":                                 # ไล่สีเป็นแถบ
        fill += "".join(f" {1 - k / 20:.2f} 1 0.8 rg {x} {y} {w} {h - k * h / 10:.2f} re f" for k in range(1, 10))
    _draw(p, f"/Artifact BMC {fill} q 0.75 w 0 0 0 RG {r} S Q EMC")


def _page(kind: str, box=BOX) -> pymupdf.Document:
    d = _base(); _add(d[0], kind, box); return pymupdf.open("pdf", d.tobytes())


def _see(page) -> tuple:
    pix = page.get_pixmap(dpi=72, alpha=False); return pix.width, pix.samples


def _apart(a, b, near: int = 60) -> int:
    """จำนวนจุดที่ตาเห็นว่าต่าง."""
    return sum(abs(p - q) > near for p, q in zip(a[1], b[1])) if a[0] == b[0] and len(a[1]) == len(b[1]) else 10 ** 9


def _holds(d, blob: bytes) -> bool:
    """ไฟล์ที่บันทึกยังมีข้อมูลของรูปนี้ไหม."""
    d = pymupdf.open("pdf", packed(d)); return any(d.xref_is_stream(x) and d.xref_stream(x) == blob for x in range(1, d.xref_length()))


def _box(page, at=AREA):
    return min(objects.image_objects(page), key=lambda o: max(abs(p - q) for p, q in zip(o.rect, at)))


@check("a box with a shadow (Word, Excel, LibreOffice): the shadow is the only picture in it, yet delete, move and resize take the whole box, and nothing else on the page")
def _(b):
    bad, empty = [], _see(_base()[0])
    for kind in KINDS:
        d = _page(kind); o = _box(d[0]); full = _see(d[0]); words = d[0].get_text()
        bad += [(kind, "the page proves nothing", _apart(full, empty))] * (_apart(full, empty) < 300) + [(kind, "frame of the picture", o.rect)] * (max(abs(p - q) for p, q in zip(o.rect, AREA)) > 0.5)
        blob = d.xref_stream(o.xref)
        ok = objects.delete_object(d[0], o) is not None
        n = _apart(_see(d[0]), empty); bad += [(kind, "delete", ok, n)] * (not ok or n > 3) + [(kind, "words", d[0].get_text())] * (d[0].get_text() != words)
        bad += [(kind, "the deleted picture is still in the saved file")] * _holds(d, blob)
        d = _page(kind); size, at = 0, AREA
        for k, (dx, dy, s) in enumerate(((-200, 90, 1), (120, -350, 1), (-60, 30, 1.4), (30, 20, 1 / 1.4))):      # ย้ายไกล ย้ายทับที่เดิม ขยาย ย่อกลับ
            o = _box(d[0], at); at = pymupdf.Rect(o.rect.x0 + dx, o.rect.y0 + dy, o.rect.x0 + dx + o.rect.width * s, o.rect.y0 + dy + o.rect.height * s)
            pg, layer = objects.place_object(d[0], o, at); done = pg is not None; del pg
            want = _base(); wp = want[0]; m = AREA.torect(at); one = pymupdf.open(); q = one.new_page(width=595, height=842); _add(q, kind); clip = AREA + (-1, -1, 1, 1)
            wp.show_pdf_page(clip * m, one, 0, clip=clip, keep_proportion=False); n = _apart(_see(d[0]), _see(wp))
            bad += [(kind, "move", k, done, layer, n)] * (not done or n > 260)      # ขอบกรอบที่ถูกยืดปัดพิกเซลต่างกันได้
            if k == 3:                                   # ชิ้นที่ย้ายต้องไม่แบกของอื่นของหน้าไปด้วย: ลบรูปอื่นแล้วยังค้างในไฟล์
                o = _box(d[0], (60, 120, 140, 180)); blob = d.xref_stream(o.xref); ok = objects.delete_object(d[0], o) is not None; bad += [(kind, "a picture deleted later is still in the saved file", ok)] * (not ok or _holds(d, blob))
            now = len(packed(d)); bad += [(kind, "the file grows with every move", size, now)] * (k > 1 and now > size + 1500); size = now
    return not bad, f"{bad[:5]}"


@check("what lies on or around a picture but is no part of it stays: the lines of a table cell with a logo, a signature's box, a small label, a box after some words")
def _(b):
    bad = []
    r = pymupdf.Rect(330, 600, 503, 651); ink = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 20), True); ink.clear_with(0); ink.set_alpha(bytes(200 if abs(x / 3 - y) < 3 else 0 for y in range(20) for x in range(60)))
    pic = lambda p, s: p.insert_image(r, stream=s, keep_proportion=False)
    cell = lambda p, c="S", q=r: _draw(p, f"q 0.75 w 0 0 0 RG 1 1 0.6 rg {_re(p, q)} {c} Q")
    say = lambda p: p.insert_text((340, 640), "Signed", fontsize=11)
    cases = {"logo in a table cell": (lambda p: None, lambda p: pic(p, _photo(30, 90, 200)), cell),        # ก่อนรูป, รูป, หลังรูป
             "signature over its box": (lambda p: cell(p, "S", r + (2, 2, -2, -2)), lambda p: pic(p, ink.tobytes("png")), say),
             "small label on a photo": (lambda p: None, lambda p: pic(p, _photo(30, 90, 200)), lambda p: cell(p, "B", pymupdf.Rect(340, 610, 390, 640))),
             "box after words": (lambda p: None, lambda p: pic(p, _shadow()), lambda p: (say(p), cell(p, "S", r + (4, 2, -4, -8)))),
             "bigger panel": (lambda p: None, lambda p: pic(p, _shadow()), lambda p: cell(p, "B", r + (-30, -5, 30, 60)))}
    for name, (under, picture, over) in cases.items():
        d, want = _base(), _base()
        for q, steps in ((d, (under, picture, over)), (want, (under, over))):
            for step in steps:
                step(q[0])
        d = pymupdf.open("pdf", d.tobytes()); o = _box(d[0], r); ok = objects.delete_object(d[0], o) is not None; n = _apart(_see(d[0]), _see(want[0]))
        bad += [(name, ok, n)] * (not ok or n > 3)
    return not bad, f"{bad}"


@check("a picture wrapped in a group with the rest of the page (stamped and merged files) can be deleted and moved; another page with the same group, words and look stay")
def _(b):
    bad = []; src = _base(); p = src[0]; p.insert_image(pymupdf.Rect(200, 120, 280, 180), stream=_photo(20, 140, 60)); src = pymupdf.open("pdf", src.tobytes())
    for deep in (1, 3):
        inner = src
        for _k in range(deep):
            d = pymupdf.open()
            for _p in range(2):
                q = d.new_page(width=595, height=842); q.show_pdf_page(q.rect, inner, 0)
            d[0].insert_text((60, 700), "Stamped on top", fontname="tiro", fontsize=12); inner = d = pymupdf.open("pdf", d.tobytes())
        other, words, look = _see(d[1]), d[0].get_text(), _see(d[0]); at = pymupdf.Rect(200, 120, 280, 180); o = _box(d[0], at)
        pg, _l = objects.place_object(d[0], o, at + (150, 0, 150, 0)); moved = pg is not None; del pg
        gone = _apart(_see(d[0]), look); back = objects.place_object(d[0], _box(d[0], at + (150, 0, 150, 0)), at)[0] is not None
        bad += [(deep, "move", moved, gone, back, _apart(_see(d[0]), look))] * (not moved or gone < 3000 or not back or _apart(_see(d[0]), look) > 60)
        ok = objects.delete_object(d[0], _box(d[0], at)) is not None; left = [tuple(round(v) for v in x.rect) for x in objects.image_objects(d[0])]
        bad += [(deep, "delete", ok, left)] * (not ok or left != [(60, 120, 140, 180)]) + [(deep, "words", d[0].get_text())] * (sorted(d[0].get_text().split()) != sorted(words.split())) + [(deep, "the other page changed")] * (_see(d[1]) != other)
    d = pymupdf.open(); q = d.new_page(width=595, height=842); q.show_pdf_page(q.rect, src, 0); one = pymupdf.open("pdf", d.tobytes()); o = _box(one[0], at); blob = one.xref_stream(o.xref)
    ok = objects.delete_object(one[0], o) is not None; bad += [("the deleted picture is still in the saved file", ok)] * (not ok or _holds(one, blob)); x = q.get_contents()[-1]; gs = add_resource(q, "ExtGState", "Half", "<</ca 0.5/CA 0.5>>")
    d.update_stream(x, d.xref_stream(x).replace(b"q", f"q /{gs} gs".encode(), 1)); form = q.get_xobjects()[0][0]; d.xref_set_key(form, "Group", "<</S/Transparency>>"); d = pymupdf.open("pdf", d.tobytes())
    look, raw = _see(d[0]), d[0].read_contents(); ok = objects.delete_object(d[0], _box(d[0], pymupdf.Rect(200, 120, 280, 180)))        # จางทั้งกลุ่ม: คลี่แล้วหน้าตาเปลี่ยน -> ไม่ทำ และหน้าไม่ถูกแตะ
    bad += [("a faded group was taken apart", ok)] * (ok is not None or d[0].read_contents() != raw or _see(d[0]) != look)
    return not bad, f"{bad[:4]}"


@check("the box with a shadow on the screen: click and drag moves box and shadow, behind words it stays behind them, Delete removes it, undo gives it back, copy shows the box, replace leaves no box; a picture nobody can see says so")
def _(b):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtTest import QTest
    bad, empty = [], _see(_base()[0])
    for kind, rot in (("fill and frame", 0), ("wrapped", 0), ("all wrapped", 0), ("fill and frame", 90)):
        d = _page(kind); d[0].set_rotation(rot); w = b.win(d, mode="edittext"); m = _Mouse(b, w); v, name = w.viewer, f"{kind} {rot}"; first = _see(w.doc[0])
        o = _box(w.doc[0]); c = m.pw.disp_rect(o.rect); v.ensureVisible(int(m.pw.x() + c.center().x()), int(m.pw.y() + c.center().y()), 200, 200); b.pump(80)
        spot = QPointF(c.center()); m.drag(spot, -60, -130); b.pump(120)
        n, tag = _apart(_see(w.doc[0]), first), w.logbox.toPlainText()[-400:]; sel = v.selected_obj(0)
        bad += [(name, "drag", n, tag)] * (n < 300 or sel is None or "ย้าย" not in tag and "Moved" not in tag or "มองไม่เห็น" in tag or "could not be seen" in tag)
        QTest.keyClick(m.pw, Qt.Key_Delete); b.pump(120); page = w.doc[0]; look = _see(page)
        if not rot:
            bad += [(name, "Delete", _apart(look, empty), w.state_label.text())] * (_apart(look, empty) > 3)
        bad += [(name, "still an image there", len(v.objs_on(0)))] * (len(v.objs_on(0)) != 1); del page
        for _k in range(3 if rot else 2):
            w.undo(); b.pump(60)
        n = _apart(_see(w.doc[0]), first); bad += [(name, "undo", n)] * (n > 0)
    w = b.win(_page("fill and frame"), mode="edittext"); v = w.viewer; o = _box(w.doc[0]); QGuiApplication.clipboard().clear()
    w._on_page_action("objcopy", 0, (o, None)); im = QGuiApplication.clipboard().image(); k = 300 / 72; x, y = int(4.5 * k), int(20 * k)
    line = min(im.pixelColor(i, y).lightness() if im.pixelColor(i, y).alpha() > 200 else 255 for i in range(x - 4, x + 5)) if not im.isNull() else -1; mid = im.pixelColor(im.width() // 2, y) if line >= 0 else None
    bad += [("copy", line, mid and mid.getRgb())] * (not 0 <= line < 90 or mid.getRgb()[:3] != (255, 255, 204))
    f = b.dir / "other.png"; f.write_bytes(_photo(20, 30, 200)); from . import dialogs; ask = dialogs.pick_file; dialogs.pick_file = lambda *a, **k: str(f)
    try:
        w._on_page_action("objreplace", 0, (o, None)); b.pump(80)
    finally:
        dialogs.pick_file = ask
    at = w.doc[0].get_pixmap(clip=BOX, dpi=72, alpha=False); mid = at.pixel(at.width // 2, at.height // 2); side = at.pixel(3, at.height // 2); bad += [("replace", mid, side)] * (mid != (20, 30, 200) or min(side) < 250)
    d = _page("fill and frame", BOX); d[0].insert_text((345, 630), "Name on the box", fontsize=11); w = b.win(pymupdf.open("pdf", d.tobytes()), mode="edittext"); o = _box(w.doc[0]); bad += [("layer", o.layer)] * (o.layer != "back")
    w._on_page_action("objmove", 0, (o, o.rect + (6, 4, 6, 4))); b.pump(80); pix = w.doc[0].get_pixmap(clip=pymupdf.Rect(345, 618, 430, 634), dpi=100, alpha=False); dark = sum(max(pix.pixel(i, j)) < 90 for i in range(pix.width) for j in range(pix.height))
    bad += [("the words went under the box", dark, _box(w.doc[0], o.rect + (6, 4, 6, 4)).layer)] * (dark < 60 or _box(w.doc[0], o.rect + (6, 4, 6, 4)).layer != "back")
    d = _base(); d[0].insert_image(AREA, stream=_shadow(blank=True), keep_proportion=False); w = b.win(d, mode="edittext"); w._on_page_action("objdelete", 0, (_box(w.doc[0]), None)); b.pump(60); said = w.logbox.toPlainText()[-400:]
    bad += [("blank", said)] * ("มองไม่เห็น" not in said and "could not be seen" not in said)
    return not bad, f"{bad[:5]}"
