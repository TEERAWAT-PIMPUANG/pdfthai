"""เทสต์พื้นที่/กล่อง/เส้นในโหมดแก้ไข (core/area.py): คลิกเลือกเส้นหรือกรอบ, ลากคลุมทั้งกล่องแล้วย้าย ย่อ-ขยาย ลบ, ความหนาเส้น.
หน้าทดสอบแต่งขึ้น (แบบเดียวกับที่ Edge/Chrome พิมพ์เป็น PDF). ลงทะเบียนกับชุดใน selftest_gui.all_checks()."""
from __future__ import annotations

import pymupdf

from . import area, heavy, objects
from .keepall import add_resource, packed
from .selftest_box import _Mouse
from .selftest_drawn import _apart, _photo, _re, _see
from .selftest_gui import check
from .textedit import lines_on_page
from .textsel import page_text, sel_text

BOX = pymupdf.Rect(360.3, 600.4, 540.3, 650.4)                   # กล่องมีเงา
PLAIN = pymupdf.Rect(60, 560, 220, 620)                  # กล่องธรรมดา
TABLE = pymupdf.Rect(60, 200, 360, 260)                  # ตาราง 3x2 เส้นเป็นสี่เหลี่ยมบาง วาดทีละช่อง
WORDS = ("MADE BY", "SAMPLE NAME", "01/02/2030 10:00")
OVER = BOX + (-12, -8, 12, 14)                           # ลากคลุมกล่องพร้อมเงา


def _soft_shadow(p, r) -> str:
    """เงาแบบ CSS box-shadow: สีดำผ่านหน้ากากความจางที่เป็นรูป. หน้าไม่ได้วาดรูปนั้นเอง."""
    d = p.parent; w, h = int(r.width), int(r.height)
    pix = pymupdf.Pixmap(pymupdf.csGRAY, w, h, bytes(min(90, 12 * min(x, y, w - 1 - x, h - 1 - y)) for y in range(h) for x in range(w)), False)
    im = d.get_new_xref(); d.update_object(im, f"<</Type/XObject/Subtype/Image/Width {w}/Height {h}/ColorSpace/DeviceGray/BitsPerComponent 8>>"); d.update_stream(im, pix.samples)
    x, y, w, h = map(float, _re(p, r).split()[:4])
    fm = d.get_new_xref(); d.update_object(fm, f"<</Type/XObject/Subtype/Form/BBox[{x} {y} {x + w} {y + h}]/Group<</S/Transparency/CS/DeviceGray>>/Resources<</XObject<</X7 {im} 0 R>>>>>>")
    d.update_stream(fm, f"q {w} 0 0 {h} {x} {y} cm /X7 Do Q".encode())
    a = add_resource(p, "ExtGState", "GS", f"<</Type/ExtGState/SMask<</Type/Mask/S/Luminosity/G {fm} 0 R>>>>"); b = add_resource(p, "ExtGState", "GN", "<</Type/ExtGState/SMask/None>>")
    return f"q 0 0 0 rg /{a} gs {x} {y} {w} {h} re f /{b} gs Q"


def _write(p, code: str) -> None:
    p.set_contents(heavy.new(p.parent, p.read_contents() + f"\n{code}\n".encode()))


def _page(shadow=True, box=True, words=True, plain=True, extra=False, cut=0.4) -> pymupdf.Document:
    d = pymupdf.open(); p = d.new_page(width=595, height=842)
    p.insert_text((60, 90), "Sample page printed from a browser", fontsize=16); p.insert_text((60, 700), "Text below the boxes stays", fontsize=11)
    for r in range(2):
        for c in range(3):
            p.insert_text((TABLE.x0 + 8 + c * 100, TABLE.y0 + 20 + r * 30), f"{'ABC'[c]}{r + 1} cell", fontsize=10)
    x0, y0, x1, y1 = TABLE; code = "q 0.5 g "
    for r in range(3):
        code += " ".join(_re(p, (x0 + c * 100, y0 + r * 30, x0 + c * 100 + 100, y0 + r * 30 + 0.75)) + " f" for c in range(3)) + " "
    for c in range(4):
        code += " ".join(_re(p, (x0 + c * 100, y0 + r * 30, x0 + c * 100 + 0.75, y0 + r * 30 + 30)) + " f" for r in range(2)) + " "
    if plain:
        code += f"Q q 0 G 1.5 w {_re(p, PLAIN)} S "
    code += "Q "
    if box:
        code += (_soft_shadow(p, BOX + (-10, -6, 10, 12)) if shadow else "") + f" q 595 0 0 -842 0 842 cm Q q {_re(p, (20, 20, BOX.x1 - cut, 822))} W n 0 G 0.75 w {_re(p, BOX)} S Q"      # กรอบตัดของหน้ากินเส้นขวาไปบางส่วน
    _write(p, code)
    if words:
        for k, t in enumerate(WORDS):
            p.insert_text((400, 615 + k * 14), t, fontsize=10, color=(0.1, 0.3, 0.8) if k == 1 else (0, 0, 0), render_mode=0 if k else 2)      # บรรทัดแรก: ตัวหนาแบบ Crystal Reports (ระบาย + ลากเส้น)
    if extra:                                            # รูป คอมเมนต์ ช่องฟอร์ม ลิงก์ ในกล่องธรรมดา
        p.insert_image(pymupdf.Rect(70, 570, 110, 600), stream=_photo(200, 40, 40)); p.add_highlight_annot(pymupdf.Rect(120, 570, 160, 582))
        w = pymupdf.Widget(); w.field_name, w.field_type, w.rect, w.field_value = "f1", pymupdf.PDF_WIDGET_TYPE_TEXT, pymupdf.Rect(120, 588, 200, 604), "abc"; p.add_widget(w)
        p.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(70, 603, 110, 614), "uri": "https://example.com"})
    return pymupdf.open("pdf", d.tobytes())


def _pick(page, r):
    return area.pick_area(page, area.Sheet(page), tuple(r), lines_on_page(page))


def _at(page, x, y):
    return area.pick_at(area.Sheet(page), pymupdf.Point(x, y))


def _spots(page) -> dict:
    """คำ -> (ซ้าย, บน, ขนาดตัวอักษร)."""
    return {s["text"].strip(): (s["bbox"][0], s["origin"][1], s["size"]) for b in page.get_text("dict")["blocks"] for ln in b.get("lines", []) for s in ln["spans"] if s["text"].strip()}


def _near(a, b, tol=0.6) -> bool:
    return max(abs(p - q) for p, q in zip(a, b)) <= tol


@check("a box printed from Edge/Chrome: its shadow is no picture to pick, a click takes shadow and frame together; delete, move, stretch and line thickness work and touch nothing else")
def _(b):
    bad = []; d = _page(); p = d[0]; none, words = _see(_page(box=False)[0]), p.get_text()
    raw = [i for i in p.get_image_info(xrefs=True)]; bad += [("the page proves nothing: no picture in the shadow", raw)] * (len(raw) != 1 or bool(raw[0]["xref"]))
    bad += [("the mask of the shadow is offered as an image", objects.image_objects(p))] * bool(objects.image_objects(p))
    for name, (x, y) in {"frame": (BOX.x0, 630), "right side": (BOX.x1, 610), "inside": (375, 640)}.items():
        g = _at(p, x, y); bad += [(name, g and (g.what, tuple(g.rect), g.width, g.count))] * (g is None or g.what != "box" or not _near(g.rect, BOX + (-10, -6, 10, 12), 1) or abs(g.width - 0.75) > 0.01)
    area.remove(p, _at(p, BOX.x0, 630)); n = _apart(_see(p), none); bad += [("delete", n, p.get_text() != words)] * (n > 3 or p.get_text() != words)
    d = _page(); p = d[0]; g = _at(p, BOX.x0, 630); g = area.place(p, g, g.rect + (-150, 90, -150, 90)); want = _page(box=False)
    code = _soft_shadow(want[0], BOX + (-160, 84, -140, 102)); _write(want[0], f"{code} q 0 G 0.75 w {_re(want[0], BOX + (-150, 90, -150, 90))} S Q")
    n = _apart(_see(p), _see(want[0])); bad += [("move", n)] * (n > 30) + [("move changed the words", p.get_text())] * (p.get_text() != words)
    g = area.place(p, g, pymupdf.Rect(g.rect.x0, g.rect.y0, g.rect.x1 + 80, g.rect.y1 + 40)); s = area.Sheet(p); f = [m for m in s.marks if m.width and _near(m.box, (210, 690, 470, 780), 14)]
    bad += [("stretching changed the thickness", [(m.width, m.box) for m in f])] * (len(f) != 1 or abs(f[0].width - 0.75) > 0.01)
    for w in (3, 0.5):
        g = area.restyle(p, g, w); s = area.Sheet(p); f = [m.width for m in s.marks if m.width and _near(m.box, (210, 690, 470, 780), 14)]; bad += [("thickness", w, f, g.width)] * (len(f) != 1 or abs(f[0] - w) > 0.01 or g.width != w)
    size = len(p.read_contents())
    for _k in range(6):
        g = area.place(p, g, g.rect + (2, -3, 2, -3))
    bad += [("the page grows with every move", size, len(p.read_contents()))] * (len(p.read_contents()) > size + 60)
    return not bad, f"{bad[:5]}"


@check("frames and lines without a shadow: a click takes one frame, or one whole line drawn piece by piece; words in it stay, a background is not taken, a click on nothing takes nothing")
def _(b):
    bad = []; d = _page(); p = d[0]; words = p.get_text(); base = _see(_page(plain=False)[0])
    for x, y in ((PLAIN.x0, 590), (140, 600)):
        g = _at(p, x, y); bad += [("frame", x, g and (g.what, tuple(g.rect), g.width))] * (g is None or g.what != "box" or not _near(g.rect, PLAIN) or abs(g.width - 1.5) > 0.01)
    area.remove(p, _at(p, PLAIN.x0, 590)); n = _apart(_see(p), base); bad += [("delete a frame", n)] * (n > 3 or p.get_text() != words)
    d = _page(); p = d[0]; g = _at(p, 130, TABLE.y0 + 30.4)
    bad += [("a table line is three pieces", g and (g.what, tuple(g.rect), len(g.sel), g.width))] * (g is None or g.what != "line" or not _near(g.rect, (60, 230, 360, 230.75)) or abs(g.width - 0.75) > 0.02)
    g = area.place(p, g, g.rect + (0, 12, 0, 12)); g = area.restyle(p, g, 2); ln = [m.box for m in area.Sheet(p).marks if m.kind == "path" and abs((m.box[1] + m.box[3]) / 2 - 242.375) < 0.6 and m.box[2] - m.box[0] > 90]
    bad += [("line moved and made 2 pt", ln)] * (not ln or min(m[0] for m in ln) > 60.6 or max(m[2] for m in ln) < 359.4 or any(abs(m[3] - m[1] - 2) > 0.05 for m in ln)) + [("words", p.get_text())] * (p.get_text() != words)
    for at in ((300, 760), (480, 150)):
        g = _at(_page()[0], *at); bad += [("nothing there", at, g and g.rect)] * (g is not None)
    d = _page(); _write(d[0], ""); d[0].set_contents(heavy.new(d, f"q 1 1 0.9 rg {_re(d[0], d[0].rect)} f Q\n".encode() + d[0].read_contents())); g = _at(d[0], 300, 760); bad += [("the paper colour of the whole page was taken", g and g.rect)] * (g is not None)
    d = pymupdf.open(); p = d.new_page(width=300, height=300); p.draw_rect((40, 40, 200, 120), color=None, fill=(1, 0.9, 0.5)); p.insert_text((60, 80), "on the box", fontsize=12); d = pymupdf.open("pdf", d.tobytes()); p = d[0]
    g = _at(p, 180, 110); g = area.place(p, g, g.rect + (10, 10, 10, 10)); top = _see(p); dark = sum(v < 90 for v in top[1])
    bad += [("a filled box moved over its own words hides them", dark, g.layer)] * (dark < 60 or g.layer != "back"); g = area.place(p, g, g.rect, front=True); dark = sum(v < 90 for v in _see(p)[1]); bad += [("bring to front", dark)] * (dark > 5)
    g = area.place(p, g, g.rect, front=False); dark = sum(v < 90 for v in _see(p)[1]); bad += [("send behind the words", dark)] * (dark < 60)
    return not bad, f"{bad[:5]}"


@check("drag across a box: box, words, picture, comment, form field and link move, grow and go together on straight and turned pages; the rest of the page does not move, there and back looks the same")
def _(b):
    bad = []
    for rot in (0, 90, 180, 270):
        d = _page(extra=True, cut=-9); d[0].set_rotation(rot); p = d[0]; full, was = _see(p), _spots(p)
        g = _pick(p, OVER); bad += [(rot, "what was taken", g and g.count, g and tuple(g.rect))] * (g is None or g.count["box"] != 1 or g.count["text"] != 3 or g.count["line"] or g.count["image"] or not _near(g.rect, BOX + (-10, -6, 10, 12), 1))
        g = area.place(p, g, g.rect + (-120, 60, -120, 60)); now = _spots(p)
        bad += [(rot, "move", t, was.get(t), now.get(t))
                for t in was if not _near(now.get(t, (0, 0, 0)), (was[t][0] - 120, was[t][1] + 60, was[t][2]) if t in WORDS else was[t], 0.05)][:3]
        g = area.place(p, g, g.rect + (120, -60, 120, -60)); n = _apart(_see(p), full); bad += [(rot, "there and back", n)] * (n > 12)
        r = g.rect; g = area.place(p, g, pymupdf.Rect(r.x0 - 60, r.y0 - 200, r.x0 - 60 + r.width * 1.5, r.y0 - 200 + r.height * 1.5)); now = _spots(p)
        bad += [(rot, "grow", t, now.get(t))
                for t in was if not _near(now.get(t, (0, 0, 0)), (r.x0 - 60 + (was[t][0] - r.x0) * 1.5, r.y0 - 200 + (was[t][1] - r.y0) * 1.5, was[t][2] * 1.5) if t in WORDS else was[t], 0.1)][:3]
        area.remove(p, g); left = p.get_text(); bad += [(rot, "delete", left)] * (any(t in left for t in WORDS) or "Text below" not in left)
        saved = pymupdf.open("pdf", packed(d)); bad += [(rot, "deleted words are still in the saved file")] * any(b"SAMPLE NAME" in (saved.xref_stream(x) or b"") for x in range(1, saved.xref_length()) if saved.xref_is_stream(x))
        # กล่องที่มีรูป คอมเมนต์ ช่องฟอร์ม ลิงก์
        g = _pick(p, PLAIN + (-3, -3, 3, 3)); c = g and g.count; bad += [(rot, "mixed area", c)] * (not c or [c[k] for k in ("box", "image", "note", "field", "link")] != [1, 1, 1, 1, 1])
        g = area.place(p, g, g.rect + (30, 40, 30, 40)); p = d[0]
        at = {"image": pymupdf.Rect(p.get_image_info()[0]["bbox"]), "note": next(p.annots()).rect, "field": next(p.widgets()).rect, "link": pymupdf.Rect(p.get_links()[0]["from"])}
        turn = pymupdf.Matrix(p.derotation_matrix)
        want = {"image": (100, 610, 140, 640), "field": (150, 628, 230, 644), "link": (100, 643, 140, 654)}
        bad += [(rot, k, tuple(at[k])) for k, r in want.items() if not _near(at[k], r, 1.5) and not _near((at[k] * turn).normalize(), r, 1.5)]
        g = area.place(p, g, g.rect + (-30, -40, -30, -40)); area.remove(p, g); p = d[0]
        bad += [(rot, "delete a mixed area", len(p.get_image_info()), len(list(p.annots())), len(list(p.widgets())), len(p.get_links()))] * bool(p.get_image_info() or list(p.annots()) or list(p.widgets()) or p.get_links())
        del p
    d = _page(); p = d[0]; g = _pick(p, BOX + (-3, -3, 3, 3)); bad += [("a tight band leaves the shadow behind", tuple(g.rect))] * (not _near(g.rect, BOX + (-10, -6, 10, 12), 1))
    y = 700 - 615 + 1; g = area.place(p, g, g.rect + (-330, y, -330, y)); t = page_text(p); t = sel_text(t, area.letters(g, t)); bad += [("copy takes the words it lies on", t)] * (t.split("\n") != list(WORDS))
    p = _page()[0]; bad += [("half a box was taken", g and g.count)] * bool((g := _pick(p, (360, 560, 450, 612))) and g.count["box"])
    g = _pick(p, (58, 198, 200, 262)); bad += [("cutting through a table takes the lines that stick out", g and tuple(g.rect))] * (g is not None and g.rect.x1 > 204)
    bad += [("an empty place gave something", _pick(p, (400, 300, 500, 350)))] * (_pick(p, (400, 300, 500, 350)) is not None)
    return not bad, f"{bad[:5]}"


@check("drag across a box on a scanned page: the picture piece moves with its recognised words, the old place gets the colour of the paper; delete takes the words too")
def _(b):
    from .ocr import _add_invisible_text
    bad = []; v = pymupdf.open(); p = v.new_page(width=400, height=500); p.draw_rect(p.rect, color=None, fill=(0.93, 0.92, 0.88))
    p.draw_rect((60, 60, 260, 140), color=(0, 0, 0), width=1.5); p.insert_text((80, 90), "BOX ON A SCAN", fontsize=14); p.insert_text((60, 300), "far away", fontsize=12); photo = p.get_pixmap(dpi=150).tobytes("jpg")
    for rot, read in ((0, True), (90, True), (0, False)):
        d = pymupdf.open(); q = d.new_page(width=400, height=500); q.insert_image(q.rect, stream=photo)
        if read:
            _add_invisible_text(q, [{"text": "BOX ON A SCAN", "bbox": (80, 78, 200, 94)}, {"text": "far away", "bbox": (60, 289, 110, 304)}], 1.0)
        q.set_rotation(rot); q = d[0]; dark = lambda r: sum(x < 100 for x in d[0].get_pixmap(clip=(pymupdf.Rect(r) * d[0].rotation_matrix).normalize(), colorspace=pymupdf.csGRAY, alpha=False).samples)
        had = dark((55, 55, 265, 145)); g = _pick(q, (50, 50, 270, 150)); bad += [(rot, read, "picked", g and g.count, g and g.photo)] * (g is None or not g.photo or g.count["text"] != (1 if read else 0))
        g = area.place(q, g, g.rect + (80, 200, 80, 200)); old, new = dark((55, 55, 265, 145)), dark((135, 255, 345, 345)); bad += [(rot, read, "move", had, old, new)] * (old > 3 or abs(new - had) > had * 0.15)
        pix = d[0].get_pixmap(alpha=False); x, y = pymupdf.Point(160, 110) * d[0].rotation_matrix; bad += [(rot, read, "paper colour", pix.pixel(int(x), int(y)))] * (max(abs(a - c) for a, c in zip(pix.pixel(int(x), int(y)), (237, 235, 224))) > 6)
        if read:
            at = q.search_for("BOX ON A SCAN"); at = at and at[0]; bad += [(rot, "the words did not follow", at)] * (not at or abs(at.x0 - 160) > 4 or abs(at.y0 - 278) > 6)
        area.remove(q, g); bad += [(rot, read, "delete", dark((135, 255, 345, 345)), q.get_text())] * (dark((135, 255, 345, 345)) > 3 or "BOX" in q.get_text() or read and "far away" not in q.get_text())
        del q
    return not bad, f"{bad[:5]}"


@check("areas on the screen with a real mouse: drag a band = area with its label, drag it, resize by a corner, thickness and size in the panel, copy, Esc, Delete, undo to the start; clicking and editing text still work")
def _(b):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QContextMenuEvent, QGuiApplication
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    bad = []
    for rot in (0, 90):
        d = _page(extra=True); rot and d[0].insert_text((380, 645), "TURN", fontsize=10, rotate=90); d[0].set_rotation(rot); w = b.win(d, mode="edittext"); v, m = w.viewer, _Mouse(b, w); first, raw = _see(w.doc[0]), w.doc[0].read_contents()

        def spot(x, y):
            r = m.pw.disp_rect(pymupdf.Rect(x, y, x + 0.01, y + 0.01)); return QPointF(r.x(), r.y())

        def band(r, lift=True):
            a, z = spot(r[0], r[1]), spot(r[2], r[3]); c = (a + z) / 2; v.ensureVisible(int(m.pw.x() + c.x()), int(m.pw.y() + c.y()), 200, 150); b.pump(40)
            m.press(a); m.pull(z.x() - a.x(), z.y() - a.y())
            if lift:
                m.release()
        band(OVER, False); live = m.pw.band and m.pw.band["cur"] is not None; m.release(); g = v.selected_obj(0); say = w.state_label.text()
        bad += [(rot, "band", live, g and g.count, say)] * (not live or not isinstance(g, area.Picked) or g.count["text"] < 3 or not ("เลือกพื้นที่" in say or "Area selected" in say))
        if not isinstance(g, area.Picked):
            continue
        bad += [(rot, "the page was turned upright", w.doc[0].rotation, len(w.cur.history))] * (w.doc[0].rotation != rot or bool(w.cur.history))
        bad += [(rot, "panel", w.edit_bar.isVisible() and w._insp_w is getattr(w, "area_panel", 0))] * (w._insp_w is not getattr(w, "area_panel", 0))
        QGuiApplication.clipboard().clear(); QTest.keyClick(m.pw, Qt.Key_C, Qt.ControlModifier); b.pump(30); t = QGuiApplication.clipboard().text()
        bad += [(rot, "copy", t)] * (not rot and t.split("\n") != list(WORDS))
        old = pymupdf.Rect(g.rect); f = m.pw.disp_rect(pymupdf.Rect(next(q for q in v.paras_on(0) if (WORDS[1] if not rot else "TURN") in q.text).bbox)); m.drag(QPointF(f.left() - 2, f.center().y()), -70, -50); g = v.selected_obj(0); z = v.zoom; go = pymupdf.Point(-70 / z, -50 / z) * w.doc[0].derotation_matrix - pymupdf.Point(0, 0) * w.doc[0].derotation_matrix
        bad += [(rot, "drag", g and tuple(g.rect), tuple(old), w.state_label.text())] * (g is None or not _near(g.rect, old + (go.x, go.y, go.x, go.y), 1.5) or not _near(_spots(w.doc[0]).get(WORDS[0], (0, 0))[:2], (400 + go.x, 615 + go.y), 1.5))
        bad += [(rot, "dragging it turned the page upright", w.doc[0].rotation)] * (w.doc[0].rotation != rot)
        seen = m.pw.disp_rect(g.rect); m.drag(QPointF(m.pw._area_handles(g, seen)["br"]), 60, 10); g = v.selected_obj(0); now = m.pw.disp_rect(g.rect)
        bad += [(rot, "corner", now.width(), seen.width(), _spots(w.doc[0]).get(WORDS[0]))] * (not seen.width() + 40 < now.width() < seen.width() + 90 or abs(now.width() / now.height() - seen.width() / seen.height()) > 0.05 or _spots(w.doc[0]).get(WORDS[0], (0, 0, 0))[2] < 10.8)
        w.area_panel.width.setValue(2.5); b.pump(80); s = area.Sheet(w.doc[0]); bad += [(rot, "thickness", [x.width for x in s.marks if x.width])] * (not any(abs(x.width - 2.5) < 0.02 for x in s.marks)); g = v.selected_obj(0)
        k = 25.4 / 72; r = (g.rect * w.doc[0].rotation_matrix).normalize(); pan = w.area_panel; bad += [(rot, "numbers in the panel are not what is seen", pan.sx.value(), r.x0 * k)] * (abs(pan.sx.value() - r.x0 * k) > 0.1 or abs(pan.sh.value() - r.height * k) > 0.1)
        pan.sx.setValue(pan.sx.value() + 10); b.pump(80); g = v.selected_obj(0); r2 = (g.rect * w.doc[0].rotation_matrix).normalize(); bad += [(rot, "X in the panel", r2.x0 - r.x0)] * (abs(r2.x0 - r.x0 - 10 / k) > 0.5 or abs(r2.y0 - r.y0) > 0.2)
        QTest.keyClick(m.pw, Qt.Key_Down, Qt.ShiftModifier); b.pump(60); g = v.selected_obj(0); r3 = (g.rect * w.doc[0].rotation_matrix).normalize(); bad += [(rot, "Shift + Down", r3.y0 - r2.y0)] * (abs(r3.y0 - r2.y0 - 10) > 0.1)
        QTest.keyClick(m.pw, Qt.Key_Escape); b.pump(40); bad += [(rot, "Esc", v.selected_obj(0))] * (v.selected_obj(0) is not None or w._insp_w is w.area_panel)
        steps = len(w.cur.history); band(tuple(g.rect + (-6, -6, 6, 6))); QTest.keyClick(m.pw, Qt.Key_Delete); b.pump(80); left = w.doc[0].get_text(); bad += [(rot, "Delete", left, w.state_label.text())] * (WORDS[0] in left or "Text below" not in left or v.selected_obj(0) is not None or len(w.cur.history) != steps + 1)
        while w.cur.history:
            w.undo(); b.pump(30)
        bad += [(rot, "undo to the start", _apart(_see(w.doc[0]), first))] * (w.doc[0].read_contents() != raw or _see(w.doc[0]) != first)
        if rot:
            continue
        # กล่องที่คลิกเลือก
        steps = len(w.cur.history); a = spot(PLAIN.x0, 610); v.ensureVisible(int(m.pw.x() + a.x()), int(m.pw.y() + a.y()), 200, 150); b.pump(40); a = spot(PLAIN.x0, 610); m.drag(a, 40, 0); g = v.selected_obj(0); bad += [("dragging from an unselected frame moved it", len(w.cur.history))] * (len(w.cur.history) != steps)
        m.press(spot(PLAIN.x0, 610)); m.release(); g = v.selected_obj(0); bad += [("click on a frame", g and (g.what, tuple(g.rect)), w.state_label.text())] * (g is None or g.what != "box" or not _near(g.rect, PLAIN))
        if g is not None:
            m.drag(QPointF(m.pw._area_handles(g, m.pw.disp_rect(g.rect))["r"]), 50, 0); g = v.selected_obj(0); bad += [("stretch by the side", tuple(g.rect))] * (not _near(g.rect, PLAIN + (0, 0, 50 / v.zoom, 0), 1.5)); said = []

            def menu():
                x = QApplication.activePopupWidget(); said.extend(a.text() for a in x.actions()); next(a for a in x.actions() if "Delete" in a.text()).trigger(); x.close()
            b.when(lambda: QApplication.activePopupWidget() is not None, menu); at = spot(PLAIN.x0, 590).toPoint(); QApplication.sendEvent(m.pw, QContextMenuEvent(QContextMenuEvent.Mouse, at, m.pw.mapToGlobal(at))); b.pump(120)
            bad += [("right-click menu", said)] * (len(said) < 4 or v.selected_obj(0) is not None or _at(w.doc[0], PLAIN.x0, 590) is not None)
        # ข้อความ: คลิก = แก้, กดแล้วลากออก = คลุมพื้นที่, คลิกข้อความในพื้นที่ที่เลือก = แก้
        x = spot(405, 612); v.ensureVisible(int(m.pw.x() + x.x()), int(m.pw.y() + x.y()), 200, 150); b.pump(40); m.press(spot(405, 612)); m.release(); on = v.inline_active(); w.viewer.inline.cancel() if on else None; b.pump(60); bad += [("a click on words no longer edits them",)] * (not on)
        m.press(spot(405, 612)); m.pull(90, 70); m.release(); g = v.selected_obj(0); bad += [("press on words, drag away", v.inline_active(), g and g.count)] * (v.inline_active() or not isinstance(g, area.Picked) or not g.count["text"])
        band(OVER); m.press(spot(405, 612)); m.release(); bad += [("click on words inside the area", v.inline_active())] * (not v.inline_active() or v.sel_area is not None); w.viewer.inline.cancel() if v.inline_active() else None; b.pump(60)
        band(tuple(PLAIN + (-4, -4, 4, 4))); steps = len(w.cur.history); m.drag(spot(150, 596), 30, 20); f = next(w.doc[0].widgets()).rect; bad += [("dragging an area by a form field in it", tuple(f), v.inline_active())] * (len(w.cur.history) != steps + 1 or v.inline_active() or not _near(f, (120 + 30 / v.zoom, 588 + 20 / v.zoom, 200 + 30 / v.zoom, 604 + 20 / v.zoom), 1.5))
        m.press(spot(150 + 30 / v.zoom, 596 + 20 / v.zoom)); m.release(); bad += [("a click on a form field in the area", v.inline_active())] * (not v.inline_active() or v.sel_area is not None); v.finish_inline(); b.pump(60); w.undo(); b.pump(60)
        band((62, 130, 500, 130.5)); bad += [("a flat band says nothing", w.state_label.text())] * (not w.state_label.text().startswith("["))
        band((400, 300, 480, 350)); bad += [("an empty band says nothing", w.state_label.text())] * (v.sel_area is not None or not w.state_label.text().startswith("["))
        m.press(spot(480, 330)); m.release(); bad += [("a click on nothing says nothing", w.state_label.text())] * (v.sel_area is not None or not ("ไม่พบข้อความ" in w.state_label.text() or "No text" in w.state_label.text()))
        band(OVER); w.cur.path = b.dir / "area_saved.pdf"; w.save(); b.pump(150); bad += [("a selection from before saving is still held", v.sel_area)] * (v.sel_area is not None)
    return not bad, f"{bad[:5]}"


@check("an area that holds one straight line only (its frame is flat): corners, arrow keys and the numbers in the panel make it longer or move it, never thicker or huge")
def _(b):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest
    bad = []
    for name, code, line in (("drawn", "0 G 1.25 w 60 442 m 300 442 l S", (60, 400, 300, 400)), ("filled", "0 g 60 441.75 240 0.5 re f", (60, 399.75, 300, 400.25)), ("upright", "0 G 1.25 w 300 442 m 300 242 l S", (300, 400, 300, 600))):
        d = pymupdf.open(); d.new_page(width=595, height=842); _write(d[0], code); w = b.win(d, size=(1300, 900), mode="edittext"); v = w.viewer; b.pump(60); m = _Mouse(b, w, 0); flat, z = name != "upright", v.zoom
        at = lambda: tuple(w.doc[0].get_drawings()[0]["rect"]); w._on_page_action("areapick", 0, pymupdf.Rect(line) + (-9, -9, 9, 9)); b.pump(40); g = v.selected_obj(0)
        if g is None or g.what != "area" or not _near(at(), line, 0.1):
            bad.append((name, "picked", g and (g.what, tuple(g.rect)), at())); continue
        m.drag(QPointF(m.pw._area_handles(g, m.pw.disp_rect(g.rect))["br"]), 40, 40); g = v.selected_obj(0); want = pymupdf.Rect(line) + ((0, 0, 40 / z, 0) if flat else (0, 0, 0, 40 / z))
        bad += [(name, "corner", at(), tuple(want), w.state_label.text())] * (g is None or not _near(at(), want, 0.8) or not _near(g.rect, at(), 0.8))
        QTest.keyClick(m.pw, Qt.Key_Down, Qt.ShiftModifier); b.pump(60); want += (0, 10, 0, 10); bad += [(name, "arrow key", at(), tuple(want))] * (not _near(at(), want, 0.8))
        pan, k = w.area_panel, 25.4 / 72; pan.sx.setValue(pan.sx.value() + 10); b.pump(60); want += (10 / k, 0, 10 / k, 0); bad += [(name, "X in the panel", at(), tuple(want))] * (not _near(at(), want, 0.8))
        long, thick = (pan.sw, pan.sh) if flat else (pan.sh, pan.sw); long.setValue(long.value() + 10); b.pump(60); want += (0, 0, 10 / k, 0) if flat else (0, 0, 0, 10 / k)
        bad += [(name, "length in the panel", at(), tuple(want), long.isEnabled(), thick.isEnabled())] * (not _near(at(), want, 0.8) or thick.isEnabled() or abs(min(pymupdf.Rect(at()).width, pymupdf.Rect(at()).height) - min(want.width, want.height)) > 0.02)
        g = area.place(w.doc[0], v.selected_obj(0), want + (0, 0, 7, 0) if not flat else want + (0, 0, 0, 7)); bad += [(name, "the frame is not where the line is", tuple(g.rect), at())] * (name == "drawn" and not _near(g.rect, at(), 0.1))
        bad += [(name, "error on the screen", w.logbox.toPlainText()[-200:])] * ("ไม่สำเร็จ" in w.logbox.toPlainText())
    return not bad, f"{bad[:5]}"


@check("areas: a page that changed after it was picked, a damaged page and a failure half way are told in words and change nothing; marks [Check] and resized text boxes follow the area")
def _(b):
    bad = []; w = b.win(_page(), mode="edittext"); v = w.viewer; w._on_page_action("areapick", 0, pymupdf.Rect(OVER)); g = v.selected_obj(0)
    v.ocr_review[0] = [pymupdf.Rect(400, 605, 450, 617), pymupdf.Rect(60, 690, 120, 702)]; w._on_page_action("objmove", 0, (g, g.rect + (-100, 20, -100, 20))); rv = sorted(tuple(map(round, r)) for r in v.ocr_review[0])
    bad += [("[Check] marks", rv)] * (rv != [(60, 690, 120, 702), (300, 625, 350, 637)])
    stale = v.selected_obj(0); _write(w.doc[0], "1 0 0 rg 20 20 40 40 re f"); raw, n = w.doc[0].read_contents(), len(w.cur.history); w._on_page_action("objdelete", 0, (stale, None)); b.pump(40)
    bad += [("a page that changed", w.state_label.text())] * (w.doc[0].read_contents() != raw or len(w.cur.history) != n or not w.state_label.text().startswith("["))
    v.rerender([0]); w._on_page_action("areapick", 0, pymupdf.Rect(PLAIN + (-3, -3, 3, 3))); g = v.selected_obj(0); look, n, keep = _see(w.doc[0]), len(w.cur.history), area._check

    def fail(*a):
        raise area.Cannot("ข้อความในหน้านี้จะเพี้ยน จึงไม่ทำ")
    area._check = fail
    try:
        w._on_page_action("objmove", 0, (g, g.rect + (9, 9, 9, 9)))
    finally:
        area._check = keep
    b.pump(40); tail = w.logbox.toPlainText()[-160:]; bad += [("a failure half way", len(w.cur.history), tail)] * (_see(w.doc[0]) != look or len(w.cur.history) != n or not ("จึงไม่ทำ" in tail or "would have changed" in tail))
    d = _page(); d[0].set_contents(heavy.new(d, b"q (never closed 1 0 0 rg 10 10 50 50 re f")); w = b.win(d, mode="edittext"); w._on_page_action("areapick", 0, pymupdf.Rect(0, 500, 300, 842)); b.pump(40); say = w.state_label.text() + w.logbox.toPlainText()[-200:]
    bad += [("a damaged page", say)] * (w.viewer.sel_area is not None or "[" not in say)
    return not bad, f"{bad[:5]}"
