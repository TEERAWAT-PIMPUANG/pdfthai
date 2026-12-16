"""คอมเมนต์ที่สร้างจากข้อความที่เลือก: กล่องข้อความ (FreeText) ภาษาไทย + หาที่วางกล่องไม่ให้ทับข้อความ."""
from __future__ import annotations

import math
import os

import pymupdf


def _rc_xml(text: str) -> str:
    """ข้อความแบบ rich text ของกล่องคอมเมนต์ (ไม่มีช่องว่างนำหน้า ไม่งั้นบรรทัดแรกจะเยื้อง)."""
    esc = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    body = "".join(f"<p>{ln or '&#160;'}</p>" for ln in esc.split("\n"))
    return ('<?xml version="1.0"?><body xmlns="http://www.w3.org/1999/xhtml" '
            'xmlns:xfa="http://www.xfa.org/schema/xfa-data/1.0/" xfa:APIVersion="Acrobat:8.0.0" xfa:spec="2.4">'
            + body + "</body>")


def add_freetext(page, rect, text, border, callout=None, fs=10):
    """กล่องคอมเมนต์ (FreeText) ภาษาไทยได้: rich text + เส้นชี้ (ถ้ามี)."""
    kw = {"callout": callout, "line_end": pymupdf.PDF_ANNOT_LE_OPEN_ARROW} if callout else {}
    a = page.add_freetext_annot(rect, "x", fontsize=fs, richtext=True, border_width=1, fill_color=(1, 1, 0.88),
                                border_color=border, style=f"font-family:sans-serif;font-size:{fs}pt;color:#000000;padding:3pt;", **kw)
    set_freetext(page.parent, a, text)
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


def set_freetext(doc, a, text):
    doc.xref_set_key(a.xref, "RC", pymupdf.get_pdf_str(_rc_xml(text)))
    a.set_info(content=text, title=os.environ.get("USERNAME", "PDFThai"))
    a.update()
