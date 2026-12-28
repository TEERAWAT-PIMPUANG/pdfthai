"""คอมเมนต์ที่สร้างจากข้อความที่เลือก: กล่องข้อความ (FreeText) ภาษาไทย + หาที่วางกล่องไม่ให้ทับข้อความ."""
from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass

import pymupdf

from . import draw
from .pagetree import slide_mark

# คอมเมนต์ที่ลากย้ายได้ (ไฮไลต์/ขีดฆ่า/ขีดเส้นใต้ ผูกกับข้อความ — ไม่ย้าย)
MOVABLE = {"FreeText", "Text", "Square", "Circle", "Ink", "Line", "Polygon", "PolyLine", "Stamp", "Caret"}
MARKUP = {"Highlight", "Underline", "StrikeOut", "Squiggly"}   # เลือก/ลบได้ด้วยเครื่องมือ 'ชี้' (ย้ายไม่ได้)


def _rc_xml(text: str) -> str:
    """ข้อความแบบ rich text ของกล่องคอมเมนต์ (ไม่มีช่องว่างนำหน้า ไม่งั้นบรรทัดแรกจะเยื้อง)."""
    esc = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    body = "".join(f"<p>{ln or '&#160;'}</p>" for ln in esc.split("\n"))
    return ('<?xml version="1.0"?><body xmlns="http://www.w3.org/1999/xhtml" '
            'xmlns:xfa="http://www.xfa.org/schema/xfa-data/1.0/" xfa:APIVersion="Acrobat:8.0.0" xfa:spec="2.4">'
            + body + "</body>")


def add_freetext(page, rect, text, border, callout=None, fs=10, title=None):
    """กล่องคอมเมนต์ (FreeText) ภาษาไทยได้: rich text + เส้นชี้ (ถ้ามี)."""
    kw = {"callout": callout, "line_end": pymupdf.PDF_ANNOT_LE_OPEN_ARROW} if callout else {}
    a = page.add_freetext_annot(rect, "x", fontsize=fs, richtext=True, border_width=1, fill_color=(1, 1, 0.88),
                                border_color=border, style=f"font-family:sans-serif;font-size:{fs}pt;color:#000000;padding:3pt;", **kw)
    if callout:       # MuPDF 1.28 แปลงพิกัดเส้นชี้กลับทาง: หน้าที่ครอบตัดไว้ เส้นชี้ไปผิดที่ (เลื่อน 2 เท่าของระยะที่ตัด)
        back = ~page.transformation_matrix
        page.parent.xref_set_key(a.xref, "CL", "[" + " ".join(f"{q.x:.3f} {q.y:.3f}" for q in (pymupdf.Point(c) * back for c in callout)) + "]")
    set_freetext(page.parent, a, text, title)
    return a


def free_spot(obstacles, pr, sb, w, h):
    """หาที่ว่างใกล้ข้อความที่เลือก สำหรับวางกล่องคอมเมนต์ (ทับข้อความอื่นน้อยที่สุด)."""
    cx, cy = (sb.x0 + sb.x1) / 2, (sb.y0 + sb.y1) / 2
    xs = [sb.x1 + 12, pr.x1 - w - 6, pr.x0 + 6, sb.x0, cx - w / 2]
    ys = [sb.y0 - 4, sb.y1 + 6, sb.y0 - h - 6] + [sb.y0 + k * 8 for k in range(-10, 11)]
    best, best_score = None, None
    for x in xs:
        for y in ys:
            r = pymupdf.Rect(x, y, x + w, y + h)
            if r.x0 < pr.x0 + 2 or r.x1 > pr.x1 - 2 or r.y0 < pr.y0 + 2 or r.y1 > pr.y1 - 2:
                continue
            cover = sum(abs(r & o) for o in obstacles if r.intersects(o))
            if r.intersects(sb):
                cover += 3 * abs(r & sb)
            dist = math.hypot((r.x0 + r.x1) / 2 - cx, (r.y0 + r.y1) / 2 - cy)
            score = cover + dist * 12   # ใกล้สำคัญพอๆ กับไม่ทับ: เส้นชี้ยาวข้ามข้อความอ่านยากกว่า
            if best_score is None or score < best_score:
                best, best_score = r, score
    return best or pymupdf.Rect(sb.x0, sb.y1 + 6, sb.x0 + w, sb.y1 + 6 + h)


def set_freetext(doc, a, text, title=None):
    doc.xref_set_key(a.xref, "RC", pymupdf.get_pdf_str(_rc_xml(text)))
    a.set_info(content=text, title=title or os.environ.get("USERNAME", "PDFThai"))
    a.update()


@dataclass
class AnnItem:
    xref: int
    kind: str                      # ชนิดใน PDF เช่น FreeText
    box: pymupdf.Rect              # ส่วนที่คลิก/ลากได้ (กล่องข้อความ ไม่รวมเส้นชี้)
    tip: pymupdf.Point | None = None   # ปลายเส้นชี้ (ชี้ไปที่ข้อความ)
    content: str = ""
    parts: list | None = None          # ไฮไลต์/ขีดฆ่า: กรอบแต่ละบรรทัด (ใช้คลิกให้ตรงข้อความ)
    look: object = None                # รูปวาด: สี ความหนา แนวเส้น (draw.Look)

    @property
    def movable(self) -> bool:
        return self.kind in MOVABLE

    def on_stroke(self, pt, pad: float) -> bool:
        """จุดนี้อยู่บนเส้นของรูปวาด (ไม่ใช่แค่ในกรอบของมัน)."""
        return self.look is not None and self.look.sized and self.look.away(pt) <= pad

    def grabbed(self, pt, zoom: float) -> bool:
        """จับรูปวาดที่เลือกอยู่: ที่เส้นของมัน หรือที่ไหนก็ได้ของรูปเล็ก. ในกรอบใหญ่ไม่นับ: ตรงนั้นวาดชิ้นใหม่/ลากคลุมต่อได้."""
        if self.look is None or not self.look.sized:
            return False
        return self.on_stroke(pt, 5 / zoom) or min(self.look.frame.width, self.look.frame.height) * zoom < 44 and self.hit(pt)

    def hit(self, pt, pad: float = 2) -> bool:
        rs = self.parts or [self.box if self.box.width >= 8 and self.box.height >= 8 else self.box + (-4, -4, 4, 4)]
        return any((r + (-pad, -pad, pad, pad)).contains(pt) for r in rs)


def _num_array(doc, xref, key):
    t, v = doc.xref_get_key(xref, key)
    if t != "array":
        return None
    try:
        return [float(x) for x in v.strip("[] ").split()]
    except ValueError:
        return None


def freetext_geometry(page, a) -> tuple[pymupdf.Rect, pymupdf.Point | None]:
    """กล่องข้อความจริงของ FreeText (ตัดส่วนเส้นชี้ออก) + ปลายเส้นชี้ (พิกัดหน้า)."""
    from . import textbox as TB
    doc = page.parent
    r = pymupdf.Rect(a.rect)
    if TB.get_style(doc, a.xref) is not None:            # กล่องของโปรแกรมนี้: Rect = กรอบที่วาดพอดี (หักเส้นอีก = คัดลอก/ลากแล้วเล็กลงทีละนิด)
        return r, None
    rd = _num_array(doc, a.xref, "RD")
    if rd and len(rd) == 4:   # RD = ระยะขอบ ซ้าย ล่าง ขวา บน (พิกัด PDF) -> พิกัดหน้า: บน=ล่าง
        r = pymupdf.Rect(r.x0 + rd[0], r.y0 + rd[3], r.x1 - rd[2], r.y1 - rd[1])
    hw = (a.border.get("width") or 0) / 2   # กรอบเส้นทำให้กล่องใหญ่ขึ้นครึ่งเส้น: ตัดออก ไม่งั้นย้ายแต่ละครั้งกล่องโตขึ้น
    r = pymupdf.Rect(r.x0 + hw, r.y0 + hw, r.x1 - hw, r.y1 - hw)
    # CL มีความหมายเฉพาะกล่องแบบมีเส้นชี้ (IT = FreeTextCallout): PyMuPDF ใส่ CL ขยะ [0 0 …] ให้กล่องธรรมดาด้วย
    cl = _num_array(doc, a.xref, "CL") if doc.xref_get_key(a.xref, "IT")[1] == "/FreeTextCallout" else None
    tip = None
    if cl and len(cl) >= 4:
        tip = pymupdf.Point(cl[0], cl[1]) * page.transformation_matrix
    return r, tip


def annot_items(page) -> list[AnnItem]:
    out = []
    for a in page.annots() or []:
        t = a.type[1]
        if t not in MOVABLE and t not in MARKUP:
            continue
        parts = None
        if t == "FreeText":
            box, tip = freetext_geometry(page, a)
        else:
            box, tip = pymupdf.Rect(a.rect), None
        if t in MARKUP:
            v = a.vertices or []
            parts = [pymupdf.Quad(*v[i:i + 4]).rect for i in range(0, len(v) - 3, 4)] or None
        out.append(AnnItem(a.xref, t, box, tip, (a.info.get("content") or ""), parts, draw.read(page, a)))
    return out


def group_of(page, xref: int) -> list[int]:
    """คอมเมนต์ที่ผูกกันเป็นชุด (ขีดฆ่า + กล่องข้อความ): ลบ/เลือกพร้อมกัน."""
    doc = page.parent
    out = {xref}
    for a in page.annots() or []:
        irt = doc.xref_get_key(a.xref, "IRT")
        rt = doc.xref_get_key(a.xref, "RT")
        if irt[0] == "xref" and rt[1] == "/Group":
            parent = int(irt[1].split()[0])
            if parent == xref or a.xref == xref:
                out |= {parent, a.xref}
    return sorted(out)


def link_group(doc, child_xref: int, parent_xref: int):
    doc.xref_set_key(child_xref, "IRT", f"{parent_xref} 0 R")
    doc.xref_set_key(child_xref, "RT", "/Group")


def delete_group(page, xref: int) -> int:
    xs = group_of(page, xref)
    n = 0
    for x in xs:   # MuPDF ลบอันที่ตอบกลับ (IRT) ไปด้วยเอง: หาใหม่ทุกรอบ
        a = next((k for k in page.annots() or [] if k.xref == x), None)
        if a is not None:
            page.delete_annot(a); n += 1
    return n


def border_rgb(doc, a, default=(0, 0, 0)):
    """สีกรอบของกล่องข้อความ (อ่านจากภาพที่วาดไว้ เพราะ rich text ไม่เก็บสีกรอบแยก)."""
    try:
        ap = doc.xref_get_key(a.xref, "AP/N")
        x = int(ap[1].split()[0]) if ap[0] == "xref" else 0
        stream = doc.xref_stream(x).decode("latin-1") if x else ""
        m = re.search(r"([\d.]+) ([\d.]+) ([\d.]+) RG", stream)
        if m:
            return tuple(float(v) for v in m.groups())
    except Exception:
        pass
    return default


def _clamp(p: pymupdf.Point, r: pymupdf.Rect) -> pymupdf.Point:
    return pymupdf.Point(min(max(p.x, r.x0), r.x1), min(max(p.y, r.y0), r.y1))


def move_annot(page, xref: int, dx: float, dy: float, text: str | None = None,
               size: tuple[float, float] | None = None) -> int:
    """ย้ายคอมเมนต์ dx, dy (pt). กล่องข้อความ: ย้ายเฉพาะกล่อง เส้นชี้ยังชี้ที่เดิม.
    text/size = เปลี่ยนข้อความ/ขนาดกล่องไปด้วย. คืน xref ใหม่ (กล่องที่ต้องวาดใหม่ถูกสร้างใหม่)."""
    a = next((x for x in page.annots() or [] if x.xref == xref), None)
    if a is None:
        raise ValueError("ไม่พบคอมเมนต์")
    from . import textbox as TB
    doc, box, tip = page.parent, None, None
    own = a.type[1] == "FreeText" and TB.get_style(doc, xref) is not None
    if a.type[1] == "FreeText":
        box, tip = freetext_geometry(page, a)
    turn = TB.turn_of(doc, xref)
    if box is None or text is None and size is None and (tip is None or box.contains(tip) or turn):
        # ข้อความในกล่อง/เส้นชี้ไม่เปลี่ยน: เลื่อนตำแหน่งอย่างเดียว ฟอนต์ สี ขนาด หัวลูกศร คงเดิมทุกอย่าง
        if text is not None:
            a.set_info(content=text)
        r = pymupdf.Rect(a.rect) + (dx, dy, dx, dy)
        if own:
            r = TB.inside(page, r, turn)
        dx, dy = r.x0 - a.rect.x0, r.y0 - a.rect.y0
        if dx or dy:
            slide_mark(page, xref, dx, dy)
        return xref
    if own:                       # กล่องข้อความ (เครื่องมือคอมเมนต์): สร้างใหม่ด้วยรูปแบบเดิม
        r = pymupdf.Rect(a.rect) + (dx, dy, dx, dy)
        if size:
            r = pymupdf.Rect(r.x0, r.y0, r.x0 + size[0], r.y0 + size[1])
        del a
        return TB.restyle(page, xref, text=text, rect=r)
    box = box + (dx, dy, dx, dy)
    if size:
        box = pymupdf.Rect(box.x0, box.y0, box.x0 + size[0], box.y0 + size[1])
    txt = a.info.get("content", "") if text is None else text
    title = a.info.get("title") or None
    border = border_rgb(doc, a)
    callout = (tip, _clamp(tip, box)) if tip is not None and not box.contains(tip) else None
    irt, rt = doc.xref_get_key(a.xref, "IRT"), doc.xref_get_key(a.xref, "RT")
    page.delete_annot(a)
    new = add_freetext(page, box, txt, border, callout, title=title).xref
    if irt[0] == "xref" and rt[1] == "/Group":   # คงการผูกกับขีดฆ่าไว้
        link_group(doc, new, int(irt[1].split()[0]))
    return new
