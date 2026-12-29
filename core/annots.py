"""คอมเมนต์ที่สร้างจากข้อความที่เลือก: กล่องข้อความ (FreeText) ภาษาไทย + หาที่วางกล่องไม่ให้ทับข้อความ."""
from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass

import pymupdf

from . import draw, textbox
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
    """หาที่ว่างใกล้ข้อความที่เลือก สำหรับวางกล่องคอมเมนต์ (ทับข้อความอื่นน้อยที่สุด): รอบข้อความที่เลือก และชิดขอบของสิ่งที่วางอยู่บนหน้า.
    ไล่จากใกล้ไปไกล คะแนนของที่ไกลกว่าไม่มีทางดีกว่าแล้ว = หยุด (หน้าที่มีข้อความหลายร้อยบรรทัดก็ไม่หน่วง)."""
    cx, cy = (sb.x0 + sb.x1) / 2, (sb.y0 + sb.y1) / 2
    xs = {sb.x1 + 12, pr.x1 - w - 6, pr.x0 + 6, sb.x0, cx - w / 2}
    ys = {sb.y0 - 4, sb.y1 + 6, sb.y0 - h - 6} | {sb.y0 + k * 8 for k in range(-10, 11)}
    obs = [(o.x0, o.y0, o.x1, o.y1) for o in obstacles]
    side_x = {round(v / 4) * 4.0 for o in obs for v in (o[2] + 7, o[0] - w - 7)}
    side_y = {round(v / 4) * 4.0 for o in obs for v in (o[3] + 6, o[1] - h - 6)}
    spots = {(x, y) for x in xs for y in ys | side_y} | {(x, y) for x in side_x for y in ys}
    far = lambda s: math.hypot(s[0] + w / 2 - cx, s[1] + h / 2 - cy) * 12       # ใกล้สำคัญพอๆ กับไม่ทับ: เส้นชี้ยาวข้ามข้อความอ่านยากกว่ากล่องที่บังนิดเดียว

    def under(x, y, o):
        a, b = min(x + w, o[2]) - max(x, o[0]), min(y + h, o[3]) - max(y, o[1])
        return a * b if a > 0 and b > 0 else 0.0
    best, best_score = None, math.inf
    for x, y in sorted((s for s in spots if pr.x0 + 2 <= s[0] <= pr.x1 - 2 - w and pr.y0 + 2 <= s[1] <= pr.y1 - 2 - h), key=lambda s: (far(s), s)):
        if far((x, y)) >= best_score:
            break
        score = far((x, y)) + sum(under(x, y, o) for o in obs) + 3 * under(x, y, tuple(sb))
        if score < best_score:
            best, best_score = pymupdf.Rect(x, y, x + w, y + h), score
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


def annot_items(page) -> list[AnnItem]:
    out = []
    for a in page.annots() or []:
        t = a.type[1]
        if t not in MOVABLE and t not in MARKUP:
            continue
        parts = None
        if t == "FreeText":
            box, tip = textbox.geometry(page, a)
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


def border_rgb(doc, xref: int, default=(0, 0, 0)):
    """สีกรอบของกล่องข้อความ (อ่านจากภาพที่วาดไว้ เพราะ rich text ไม่เก็บสีกรอบแยก)."""
    try:
        ap = doc.xref_get_key(xref, "AP/N")
        x = int(ap[1].split()[0]) if ap[0] == "xref" else 0
        stream = doc.xref_stream(x).decode("latin-1") if x else ""
        m = re.search(r"([\d.]+) ([\d.]+) ([\d.]+) RG", stream)
        if m:
            return tuple(float(v) for v in m.groups())
    except Exception:
        pass
    return default


def move_annot(page, xref: int, dx: float, dy: float, text: str | None = None,
               size: tuple[float, float] | None = None) -> int:
    """ย้ายคอมเมนต์ dx, dy (pt). กล่องข้อความ: ย้ายเฉพาะกล่อง เส้นชี้ยังชี้ที่เดิม. text = เปลี่ยนข้อความไปด้วย:
    กล่องของโปรแกรมนี้กว้างเท่าเดิม สูงตามข้อความ, กล่องของโปรแกรมอื่นใช้ size. คืน xref (ตัวเดิม)."""
    a = next((x for x in page.annots() or [] if x.xref == xref), None)
    if a is None:
        raise ValueError("ไม่พบคอมเมนต์")
    doc, box, tip = page.parent, None, None
    if a.type[1] == "FreeText":
        box, tip = textbox.geometry(page, a)
    drawn, turn = box is not None and textbox.drawn_here(doc, xref), textbox.turn_of(doc, xref)
    ours = drawn or box is not None and textbox.get_style(doc, xref) is not None
    if box is None or text is None and size is None and (tip is None or not ours and (box.contains(tip) or turn)):
        # ข้อความในกล่อง/เส้นชี้ไม่เปลี่ยน: เลื่อนตำแหน่งอย่างเดียว ฟอนต์ สี ขนาด หัวลูกศร คงเดิมทุกอย่าง
        if text is not None:
            a.set_info(content=text)
        r = pymupdf.Rect(a.rect) + (dx, dy, dx, dy)
        if drawn:
            r = textbox.inside(page, r, turn)
        dx, dy = r.x0 - a.rect.x0, r.y0 - a.rect.y0
        if dx or dy:
            slide_mark(page, xref, dx, dy)
        return xref
    box = box + (dx, dy, dx, dy)
    if drawn or ours and (text is not None or turn):
        del a
        return textbox.restyle(page, xref, text=text, rect=box)
    if size:
        box = pymupdf.Rect(box.x0, box.y0, box.x0 + size[0], box.y0 + size[1])
    at, had = textbox.touch(tip, box) if tip is not None else None, doc.xref_get_key(xref, "CL")
    new = add_freetext(page, box, a.info.get("content", "") if text is None else text, border_rgb(doc, xref), (tip, at) if at is not None else None,
                       title=a.info.get("title") or None).xref
    if tip is not None and at is None:       # กล่องทับปลายเส้นชี้: ไม่มีเส้นให้เห็น แต่ต้องจำที่ชี้ไว้ ลากกล่องออกแล้วเส้นกลับมา
        doc.xref_set_key(new, "IT", textbox.CALLOUT); doc.xref_set_key(new, "CL", had[1])
    del a
    return textbox.take_over(page, xref, new)
