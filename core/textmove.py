"""ย้ายกลุ่มข้อความไปตำแหน่งใหม่ (ลากขอบกรอบในโหมดแก้ไข) — ที่เดิมกลายเป็นพื้นว่าง.

- ข้อความปกติ (เวกเตอร์): คัดลอกคำสั่งวาดตัวอักษรเดิมไปวางที่ใหม่ (ฟอนต์/ระยะห่างเดิมทุกตัว) แล้วลบที่เดิม
- ข้อความ OCR บนภาพสแกน: ตัดพิกเซลหมึกเดิม (พื้นโปร่งใส) ไปวางที่ใหม่, ทาสีพื้นกระดาษทับที่เดิม,
  และย้ายข้อความล่องหนตามไป (ยังค้นหา/คัดลอกได้)
"""
from __future__ import annotations

import pymupdf

from .heavy import adding, shed
from .layers import apart, flat, layer, others
from .pagetree import erase_rects, insert_pages
from .textedit import Paragraph, _erase, lines_on_page, paint_over


def _redraw_rules(page, lines, dx: float, dy: float) -> None:
    """เส้นใต้ย้ายตามข้อความ."""
    for ln in lines:
        for r, w, col, (y, x0, x1) in ln.under_rules:
            page.draw_line((x0 + dx, y + dy), (x1 + dx, y + dy), color=col, width=w, overlay=True)


def move_paragraph(doc: pymupdf.Document, para: Paragraph, dx: float, dy: float) -> str:
    page = doc[para.page_no]
    if page.rotation:
        raise ValueError("หน้านี้ถูกหมุน — หมุนกลับเป็น 0° ก่อนย้ายข้อความ")
    lift(page, para.lines)(dx, dy)
    return "ข้อความจากภาพสแกน" if any(l.ocr for l in para.lines) else "ข้อความ"


def lift(page, lines: list):
    """ยกบรรทัดออกจากหน้า (ที่เดิมว่าง) -> คืนฟังก์ชัน (dx, dy, หน้าอื่น=None) ที่วางลงที่ใหม่โดยหน้าตาเดิมทุกจุด."""
    kinds = (_lift_scan, [l for l in lines if l.ocr]), (_lift_vector, [l for l in lines if not l.ocr])      # ย่อหน้าในภาพสแกนที่แก้บางบรรทัดแล้ว: มีทั้งสองแบบ
    drops = [f(page, ls) for f, ls in kinds if ls]
    return lambda dx, dy, onto=None: [d(dx, dy, onto) for d in drops] and None


def _lift_vector(page, lines: list):
    box = pymupdf.Rect(lines[0].bbox)
    for ln in lines[1:]:
        box |= ln.bbox
    box = (box + (-1.5, -1.5, 1.5, 1.5)) & page.rect      # ชิดขอบกระดาษ: ส่วนที่เลยขอบถูกตัด ภาพที่วางจึงเลื่อน/ยืด
    # สำเนาหน้าที่เหลือแต่ตัวอักษรของกลุ่มนี้ (ลบข้อความอื่น/รูป/เส้นที่ยื่นเข้ามาในกรอบ) -> ไม่มีข้อความแฝงซ้ำในไฟล์
    tmp = pymupdf.open()
    insert_pages(tmp, page.parent, from_page=page.number, to_page=page.number, annots=False, widgets=False)
    tp = tmp[0]; shed(tp)
    parts = apart(page, lines)         # มีข้อความอื่นทับอยู่: เริ่มจากสำเนาที่มีแค่ชั้นของกลุ่มนี้
    if parts:
        tmp = layer(page, parts[0]); tp = tmp[0]
    rest = others(tp, lines, box)      # ทีละตัวอักษร: ข้อความอื่นที่จ่อชิดในแถวเดียวกันอ่านได้เป็นบรรทัดเดียวกับของเรา
    own = [m for ln in lines for m in ln.marks]
    rest += [pymupdf.Rect(x - 0.1, y - ln.size * 0.1, x + 0.15, y) for ln in lines_on_page(tp) for x, y in ln.marks       # วรรณยุกต์ท้ายบรรทัดอื่น
             if not any(abs(x - p) < 0.3 and abs(y - q) < 0.3 for p, q in own)]
    W, H = tp.rect.width, tp.rect.height
    far = 3000                         # รวมของที่อยู่นอกกระดาษ: มองไม่เห็นแต่เคยติดไปกับสำเนาทุกครั้งที่ย้าย
    rest += [r for r in (pymupdf.Rect(-far, -far, W + far, box.y0), pymupdf.Rect(-far, box.y1, W + far, H + far),
                         pymupdf.Rect(-far, box.y0, box.x0, box.y1), pymupdf.Rect(box.x1, box.y0, W + far, box.y1))
             if r.width > 0 and r.height > 0]
    how = dict(images=pymupdf.PDF_REDACT_IMAGE_REMOVE, graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED)
    erase_rects(tp, rest, **how)
    erase_rects(tp, [box], text=pymupdf.PDF_REDACT_TEXT_NONE, **how)    # ย้ายเฉพาะตัวอักษร: ไม่เอาเส้น/พื้น/รูปในกรอบไปด้วย
    tp.clean_contents()
    src = pymupdf.open("pdf", flat(tmp.tobytes(garbage=4)))   # ทิ้งฟอนต์/รูปที่ไม่ได้ใช้
    # ลบที่เดิมก่อน (ถ้าย้ายนิดเดียว ที่ใหม่ทับที่เดิม จะไม่โดนลบไปด้วย)
    _erase(page, lines)

    def drop(dx: float, dy: float, onto=None) -> None:
        to = onto or page
        to.show_pdf_page(box + (dx, dy, dx, dy), src, 0, clip=box, overlay=True, keep_proportion=False)
        _redraw_rules(to, lines, dx, dy)
    return drop


def _lift_scan(page, lines: list):
    from . import scanstyle
    from .ocr import _FONT
    items, seen = [], scanstyle.look(page)
    for ln in lines:
        st = scanstyle.sample(page, ln.bbox, seen)
        ink = (st.ink | ln.bbox) if st else pymupdf.Rect(ln.bbox)
        pad = max(0.8, ink.height * 0.15)
        r = (ink + (-pad, -pad, pad, pad)) & page.rect
        bg = st.bg if st else (1, 1, 1)
        items.append((ln, r, bg, scanstyle.transparent_crop(page, r, bg, seen)))
    _erase(page, lines)                            # ข้อความล่องหนเดิม
    with adding(page):
        for ln, r, bg, pix in items:               # ที่เดิม = พื้นกระดาษโล่ง
            paint_over(page, r, bg)

    def drop(dx: float, dy: float, onto=None) -> None:
        to, font = onto or page, pymupdf.Font(fontfile=str(_FONT))
        with adding(to):
            to.insert_font(fontname="ocrth", fontfile=str(_FONT))
            for ln, r, bg, pix in items:
                to.insert_image(r + (dx, dy, dx, dy), pixmap=pix, overlay=True)
                b = ln.bbox + (dx, dy, dx, dy)             # ข้อความล่องหนตามไป (ค้นหา/คัดลอกได้)
                size = max(b.height * 0.8, 4)
                natural = font.text_length(ln.text, fontsize=size) or 1
                origin = pymupdf.Point(b.x0, b.y1 - b.height * 0.2)
                to.insert_text(origin, ln.text, fontname="ocrth", fontsize=size, render_mode=3,
                               morph=(origin, pymupdf.Matrix(b.width / natural, 1)))
    return drop


def delete_paragraph(doc: pymupdf.Document, para: Paragraph) -> str:
    """ลบกลุ่มข้อความทั้งกล่อง (โหมดแก้ไข: ชี้ขอบกรอบ/เลือกกล่อง แล้วกด Delete) — ที่เดิมเป็นพื้นว่าง."""
    page = doc[para.page_no]
    if page.rotation:
        raise ValueError("หน้านี้ถูกหมุน — หมุนกลับเป็น 0° ก่อนลบข้อความ")
    if any(l.ocr for l in para.lines):     # ข้อความจากภาพสแกน: ทาสีพื้นกระดาษทับหมึก + ลบข้อความล่องหน
        from . import scanstyle
        boxes, seen = [], scanstyle.look(page)
        for ln in para.lines:
            st = scanstyle.sample(page, ln.bbox, seen)
            ink = (st.ink | ln.bbox) if st else pymupdf.Rect(ln.bbox)
            pad = max(0.8, ink.height * 0.15)
            boxes.append(((ink + (-pad, -pad, pad, pad)) & page.rect, st.bg if st else (1, 1, 1)))
        _erase(page, para.lines)
        with adding(page):
            for r, bg in boxes:
                paint_over(page, r, bg)
        return "ข้อความจากภาพสแกน"
    _erase(page, para.lines)
    return "ข้อความ"
