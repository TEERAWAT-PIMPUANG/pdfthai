"""ของที่วาดด้วยเครื่องมือวาด (ลูกศร เส้น กรอบ วงรี ปากกา เครื่องหมายถูก กากบาท): วาง อ่านค่า แล้วแก้สี ความหนา ขนาดทีหลัง.

- ทุกอย่างเป็นคอมเมนต์มาตรฐานของ PDF: Acrobat / Foxit เห็นและแก้ต่อได้ (ถูก/กากบาท = Ink จำชนิดไว้ในคีย์ KEY)
- ปรับขนาดด้วยจุดของเส้นจริง ไม่ใช่ยืดภาพ: ความหนาเส้นเท่าเดิมเสมอ
- พิกัดทุกตัวเป็นพิกัดหน้าก่อนหมุน (เหมือนคอมเมนต์อื่น); ถูก/กากบาทบนหน้าที่หมุนไว้ตั้งตรงตามที่ตาเห็น
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import pymupdf

from .pagetree import _M

KEY = "PDFThaiMark"
SHAPES = {"check": [[(0.0, 0.55), (0.36, 1.0), (1.0, 0.0)]], "cross": [[(0.0, 0.0), (1.0, 1.0)], [(1.0, 0.0), (0.0, 1.0)]]}      # จุดในกรอบ 1x1
MARK = 14.0                          # ขนาดถูก/กากบาทเมื่อคลิกเฉยๆ (pt)
LEAST = 3.0                          # เล็กสุดที่ยังจับได้
DRAWN = {"Line", "Square", "Circle", "Ink", "Polygon", "PolyLine"}       # แก้ได้ทั้งสี ความหนา ขนาด
TINTED = {"Underline", "StrikeOut", "Squiggly"}                         # ผูกกับข้อความ: แก้ได้เฉพาะสี
NAMES = {"arrow": "ลูกศร", "line": "เส้นตรง", "rect": "กรอบสี่เหลี่ยม", "ellipse": "วงรี", "pen": "ปากกา", "check": "เครื่องหมายถูก", "cross": "กากบาท",
         "polygon": "รูปหลายเหลี่ยม", "polyline": "เส้นหลายช่วง", "underline": "ขีดเส้นใต้", "strike": "ขีดฆ่า", "squiggly": "เส้นหยัก"}
_WHAT = {"Square": "rect", "Circle": "ellipse", "Polygon": "polygon", "PolyLine": "polyline", "Underline": "underline", "StrikeOut": "strike", "Squiggly": "squiggly"}


@dataclass
class Look:
    """ของที่วาดหนึ่งชิ้นตามที่อยู่ในไฟล์."""
    xref: int
    what: str                        # คีย์ใน NAMES
    color: tuple | None
    width: float
    frame: pymupdf.Rect              # กรอบของแนวเส้น (ไม่รวมความหนา)
    paths: list                      # แนวเส้น [[จุด]] ใช้ดูว่าคลิกโดนเส้นไหม
    ends: tuple | None = None        # (หัว, ท้าย) ของเส้นตรง/ลูกศร

    @property
    def sized(self) -> bool:
        return self.what not in ("underline", "strike", "squiggly")

    def away(self, pt) -> float:
        """ระยะจากจุดนี้ถึงขอบเส้นที่ใกล้สุด."""
        return max(0.0, min((_far(pt, a, b) for path in self.paths for a, b in zip(path, path[1:])), default=math.inf) - self.width / 2)


def _far(p, a, b) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy))) if dx or dy else 0.0
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def _find(page, xref: int):
    return next((a for a in page.annots() or [] if a.xref == xref), None)


def _around(points) -> pymupdf.Rect:
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return pymupdf.Rect(min(xs), min(ys), max(xs), max(ys))


def read(page, a) -> Look | None:
    """อ่านค่าของคอมเมนต์ (None = ไม่ใช่ของที่วาด)."""
    kind = a.type[1]
    if kind not in DRAWN and kind not in TINTED:
        return None
    width = (a.border or {}).get("width", 1); width = 1.0 if width is None or width < 0 else float(width)
    doc, ends, rect = page.parent, None, _middle(page, a, width) if kind in ("Square", "Circle") else pymupdf.Rect(a.rect)
    what = _WHAT.get(kind, "")
    points = a.vertices or []
    if kind == "Line":
        points = [tuple(p) for p in points[:2]]
        what = "arrow" if any(e not in (None, pymupdf.PDF_ANNOT_LE_NONE) for e in a.line_ends or ()) else "line"
        ends, paths = tuple(pymupdf.Point(p) for p in points), [points]
    elif kind == "Ink":
        mark = doc.xref_get_key(a.xref, KEY)[1].strip("/")
        what, paths = mark if mark in SHAPES else "pen", [[tuple(p) for p in s] for s in points]
    elif kind in ("Polygon", "PolyLine"):
        points = [tuple(p) for p in points]; paths = [points + points[:1] if kind == "Polygon" else points]
    elif kind == "Square":
        paths = [[tuple(p) for p in (rect.tl, rect.tr, rect.br, rect.bl, rect.tl)]]
    elif kind == "Circle":
        c, w, h = (rect.tl + rect.br) / 2, rect.width / 2, rect.height / 2
        paths = [[(c.x + w * math.cos(k * math.pi / 16), c.y + h * math.sin(k * math.pi / 16)) for k in range(33)]]
    else:
        paths = []
    every = [p for s in paths for p in s]
    if kind in ("Line", "Ink", "Polygon", "PolyLine"):
        if not every or kind == "Line" and len(every) < 2:
            return None
        rect = _around(every)
    col = (a.colors or {}).get("stroke") or None
    return Look(a.xref, what, _rgb(col), width, rect, paths, ends)


def _rgb(c) -> tuple | None:
    if not c:
        return None
    if len(c) == 1:
        return (c[0],) * 3
    if len(c) == 4:
        return tuple((1 - v) * (1 - c[3]) for v in c[:3])
    return tuple(c)


def look(page, xref: int) -> Look | None:
    a = _find(page, xref)
    return None if a is None else read(page, a)


# ---------------------------------------------------------------- วาด
def add(page, what: str, arg, color, width: float):
    """วาดใหม่. arg = (จุดเริ่ม, จุดจบ) ของเส้น, กรอบ, รายการจุดของปากกา. คืนคอมเมนต์ (ผู้เรียกลงชื่อแล้ว update())."""
    if what in ("arrow", "line"):
        a = page.add_line_annot(*arg)
        if what == "arrow":
            a.set_line_ends(pymupdf.PDF_ANNOT_LE_NONE, pymupdf.PDF_ANNOT_LE_OPEN_ARROW)
    elif what == "rect":
        a = page.add_rect_annot(arg)
    elif what == "ellipse":
        a = page.add_circle_annot(arg)
    elif what in SHAPES:
        a = page.add_ink_annot(strokes(page, what, arg))
        page.parent.xref_set_key(a.xref, KEY, "/" + what)
    else:
        a = page.add_ink_annot([[(p.x, p.y) for p in arg]])
    a.set_colors(stroke=color)
    a.set_border(width=width)
    return a


def strokes(page, what: str, rect) -> list:
    """เส้นของเครื่องหมายในกรอบ rect (พิกัดก่อนหมุน) ตั้งตรงตามที่ตาเห็น."""
    seen, back = (pymupdf.Rect(rect) * page.rotation_matrix).normalize(), page.derotation_matrix
    return [[tuple(pymupdf.Point(seen.x0 + x * seen.width, seen.y0 + y * seen.height) * back) for x, y in s] for s in SHAPES[what]]


def spot(page, pt) -> pymupdf.Rect:
    """กรอบของเครื่องหมายเมื่อคลิกเฉยๆ: กลางกรอบอยู่ตรงเมาส์ ไม่เลยขอบกระดาษ."""
    pr, h = pymupdf.Rect(page.rect) * page.derotation_matrix, MARK / 2
    pr.normalize()
    x, y = min(max(pt.x, pr.x0 + h + 1), pr.x1 - h - 1), min(max(pt.y, pr.y0 + h + 1), pr.y1 - h - 1)
    return pymupdf.Rect(x - h, y - h, x + h, y + h)


def in_cell(b, what: str, width: float) -> tuple[pymupdf.Rect, float]:
    """(กรอบ, ความหนาเส้น) ให้พอดีช่อง □ ○ (fillin.Blank). กรอบ/วงรี = ล้อมช่อง, ถูก/กากบาท = อยู่ในช่อง."""
    if what in ("rect", "ellipse"):
        gap = max(1.5, min(b.rect.width, b.rect.height) * 0.16) + width
        return b.rect + (-gap, -gap, gap, gap), width
    r, side = b.inside, min(b.inside.width, b.inside.height)
    width = min(width, side * 0.18)
    half = side * 0.47 - width * 0.35 if b.shape == "ring" else side * 0.42 - width / 2          # วงกลม: มุมของเครื่องหมายแตะขอบในพอดี
    c = (r.tl + r.br) / 2
    return pymupdf.Rect(c.x - half, c.y - half, c.x + half, c.y + half), width


# ---------------------------------------------------------------- แก้หลังวาด
def restyle(page, xref: int, color=None, width: float | None = None) -> None:
    """เปลี่ยนสี/ความหนา. ตำแหน่ง ขนาด และแบบเส้นประเดิมอยู่ครบ."""
    a = _need(page, xref); was = read(page, a)
    if color is not None:
        a.set_colors(stroke=color)
    if width is not None and was.sized:
        a.set_border(width=width)
    a.update()
    if width is not None and a.type[1] in ("Square", "Circle"):      # MuPDF ตรึงขอบนอกแล้วหดแนวเส้นเข้าใน: แนวเส้นต้องอยู่ที่เดิม
        _set_rect(page, a, was.frame)


def reshape(page, xref: int, frame) -> None:
    """ย้าย/ย่อ-ขยายให้แนวเส้นเต็มกรอบใหม่."""
    a = _need(page, xref); was = read(page, a); new = pymupdf.Rect(frame)
    if a.type[1] in ("Square", "Circle"):
        return _set_rect(page, a, new)
    old = was.frame
    kx, ky = (new.width / old.width if old.width > 0.01 else 1), (new.height / old.height if old.height > 0.01 else 1)
    _move_points(page, a, lambda p: (new.x0 + (p[0] - old.x0) * kx, new.y0 + (p[1] - old.y0) * ky))


def set_ends(page, xref: int, start, end) -> None:
    """ย้ายหัว/ท้ายของเส้นตรงหรือลูกศร."""
    to = iter((tuple(start), tuple(end)))
    _move_points(page, _need(page, xref), lambda _p: next(to))


def _need(page, xref: int):
    a = _find(page, xref)
    if a is None or read(page, a) is None:
        raise ValueError("ไม่พบรูปวาดนี้แล้ว")
    return a


def _raw(page, a):
    return _M.pdf_new_indirect(pymupdf._as_pdf_document(page.parent), a.xref, 0)


def _move_points(page, a, to) -> None:
    out, back = page.transformation_matrix, ~page.transformation_matrix
    o = _raw(page, a)

    def go(arr):
        for k in range(0, _M.pdf_array_len(arr) - 1, 2):
            p = pymupdf.Point(_M.pdf_to_real(_M.pdf_array_get(arr, k)), _M.pdf_to_real(_M.pdf_array_get(arr, k + 1))) * out
            q = pymupdf.Point(to((p.x, p.y))) * back
            _M.pdf_array_put(arr, k, _M.pdf_new_real(q.x)); _M.pdf_array_put(arr, k + 1, _M.pdf_new_real(q.y))
    for key in ("L", "Vertices"):
        go(_M.pdf_dict_gets(o, key))
    ink = _M.pdf_dict_gets(o, "InkList")
    for k in range(_M.pdf_array_len(ink)):
        go(_M.pdf_array_get(ink, k))
    a.update()


def _numbers(o, key: str) -> list:
    arr = _M.pdf_dict_gets(o, key)
    return [_M.pdf_to_real(_M.pdf_array_get(arr, k)) for k in range(_M.pdf_array_len(arr))]


def _middle(page, a, width: float) -> pymupdf.Rect:
    """กรอบ/วงรี: กลางแนวเส้นที่ตาเห็น = Rect ในไฟล์หักระยะ RD (ไม่มี RD = ขอบนอกของเส้นอยู่ที่ Rect)."""
    o = _raw(page, a); r, rd = _numbers(o, "Rect"), _numbers(o, "RD")
    if len(r) != 4:
        return pymupdf.Rect(a.rect)
    if len(rd) != 4:
        rd = [width / 2] * 4
    x0, x1, y0, y1 = *sorted(r[::2]), *sorted(r[1::2])
    if rd[0] + rd[2] > x1 - x0 or rd[1] + rd[3] > y1 - y0:             # RD ผิดปกติ
        rd = [0.0] * 4
    return (pymupdf.Rect(x0 + rd[0], y0 + rd[1], x1 - rd[2], y1 - rd[3]) * page.transformation_matrix).normalize()


def _set_rect(page, a, frame) -> None:
    """กรอบ/วงรี: ให้แนวเส้นอยู่ที่ frame พอดี (MuPDF เปลี่ยน RD เองตอนวาดใหม่ จึงวัดจากผลจริงแล้วขยับจนตรง)."""
    back, o, half = ~page.transformation_matrix, _raw(page, a), read(page, a).width / 2
    want = put = (pymupdf.Rect(frame) * back).normalize()

    def numbers(key, values):
        arr = _M.pdf_new_array(pymupdf._as_pdf_document(page.parent), 4)
        for v in values:
            _M.pdf_array_push_real(arr, v)
        _M.pdf_dict_puts(o, key, arr)
    cloudy = _M.pdf_dict_len(_M.pdf_dict_gets(o, "BE")) > 0            # ขอบก้อนเมฆ: ระยะ RD เป็นของลาย ไม่ใช่ของความหนา
    for _ in range(3):
        if not cloudy:
            numbers("RD", [half] * 4)
        numbers("Rect", put if cloudy else put + (-half, -half, half, half)); a.update()
        off = [w - g for w, g in zip(want, (_middle(page, a, 2 * half) * back).normalize())]
        if max(map(abs, off)) < 0.02:
            break
        put = pymupdf.Rect(*(p + d for p, d in zip(put, off)))
