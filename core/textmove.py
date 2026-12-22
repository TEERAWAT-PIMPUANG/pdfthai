"""ย้ายกลุ่มข้อความไปตำแหน่งใหม่ (ลากขอบกรอบในโหมดแก้ไข) — ที่เดิมกลายเป็นพื้นว่าง.

- ข้อความปกติ (เวกเตอร์): คัดลอกคำสั่งวาดตัวอักษรเดิมไปวางที่ใหม่ (ฟอนต์/ระยะห่างเดิมทุกตัว) แล้วลบที่เดิม
- ข้อความ OCR บนภาพสแกน: ตัดพิกเซลหมึกเดิม (พื้นโปร่งใส) ไปวางที่ใหม่, ทาสีพื้นกระดาษทับที่เดิม,
  และย้ายข้อความล่องหนตามไป (ยังค้นหา/คัดลอกได้)
"""
from __future__ import annotations

import pymupdf

from .pagetree import insert_pages
from .textedit import Paragraph, _erase, lines_on_page


def _redraw_rules(page, para: Paragraph, dx: float, dy: float) -> None:
    """เส้นใต้ย้ายตามข้อความ."""
    for ln in para.lines:
        for r, w, col, (y, x0, x1) in ln.under_rules:
            page.draw_line((x0 + dx, y + dy), (x1 + dx, y + dy), color=col, width=w, overlay=True)


def move_paragraph(doc: pymupdf.Document, para: Paragraph, dx: float, dy: float) -> str:
    page = doc[para.page_no]
    if page.rotation:
        raise ValueError("หน้านี้ถูกหมุน — หมุนกลับเป็น 0° ก่อนย้ายข้อความ")
    if any(l.ocr for l in para.lines):
        return _move_scan(page, para, dx, dy)
    return _move_vector(doc, page, para, dx, dy)


def _same(a, b) -> bool:
    return abs(a.bbox.x0 - b.bbox.x0) < 0.3 and abs(a.bbox.y0 - b.bbox.y0) < 0.3 and a.text == b.text


def _move_vector(doc, page, para: Paragraph, dx: float, dy: float) -> str:
    box = pymupdf.Rect(para.bbox) + (-1.5, -1.5, 1.5, 1.5)
    # สำเนาหน้าที่เหลือแต่ตัวอักษรของกลุ่มนี้ (ลบข้อความอื่น/รูป/เส้นที่ยื่นออกนอกกรอบ)
    tmp = pymupdf.open()
    insert_pages(tmp, doc, from_page=para.page_no, to_page=para.page_no, annots=False, widgets=False)
    tp = tmp[0]
    for ln in lines_on_page(tp):
        if not any(_same(ln, m) for m in para.lines):
            y, sz = ln.origin.y, ln.size
            for r in ln.span_bboxes:      # แถบแคบรอบเส้นฐาน (ไม่โดนตัวอักษรของกลุ่มที่ย้ายซึ่งอยู่ชิดกัน)
                band = pymupdf.Rect(r.x0, y - sz * 0.55, r.x1, y + sz * 0.05)
                if band.intersects(box):
                    tp.add_redact_annot(band, fill=False)
    W, H = tp.rect.width, tp.rect.height
    for r in (pymupdf.Rect(-10, -10, W + 10, box.y0), pymupdf.Rect(-10, box.y1, W + 10, H + 10),
              pymupdf.Rect(-10, box.y0, box.x0, box.y1), pymupdf.Rect(box.x1, box.y0, W + 10, box.y1)):
        if r.width > 0 and r.height > 0:
            tp.add_redact_annot(r, fill=False)
    tp.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_REMOVE,
                        graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED)
    tp.add_redact_annot(box, fill=False)    # ย้ายเฉพาะตัวอักษร: ไม่เอาเส้น/พื้น/รูปในกรอบไปด้วย
    tp.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_REMOVE,
                        graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED, text=pymupdf.PDF_REDACT_TEXT_NONE)
    tp.clean_contents()
    src = pymupdf.open("pdf", tmp.tobytes(garbage=4, deflate=True))   # ทิ้งฟอนต์/รูปที่ไม่ได้ใช้
    # ลบที่เดิมก่อน (ถ้าย้ายนิดเดียว ที่ใหม่ทับที่เดิม จะไม่โดนลบไปด้วย)
    _erase(page, para.lines)
    page.show_pdf_page(box + (dx, dy, dx, dy), src, 0, clip=box, overlay=True, keep_proportion=False)
    _redraw_rules(page, para, dx, dy)
    return "ข้อความ"


def _move_scan(page, para: Paragraph, dx: float, dy: float) -> str:
    from . import scanstyle
    from .ocr import _FONT
    items = []
    for ln in para.lines:
        st = scanstyle.sample(page, ln.bbox)
        ink = (st.ink | ln.bbox) if st else pymupdf.Rect(ln.bbox)
        pad = max(0.8, ink.height * 0.15)
        r = (ink + (-pad, -pad, pad, pad)) & page.rect
        bg = st.bg if st else (1, 1, 1)
        items.append((ln, r, bg, scanstyle.transparent_crop(page, r, bg)))
    _erase(page, para.lines)                       # ข้อความล่องหนเดิม
    for ln, r, bg, pix in items:                   # ที่เดิม = พื้นกระดาษโล่ง
        page.draw_rect(r, color=None, fill=bg, overlay=True)
    font = pymupdf.Font(fontfile=str(_FONT))
    page.insert_font(fontname="ocrth", fontfile=str(_FONT))
    for ln, r, bg, pix in items:
        page.insert_image(r + (dx, dy, dx, dy), pixmap=pix, overlay=True)
        b = ln.bbox + (dx, dy, dx, dy)             # ข้อความล่องหนตามไป (ค้นหา/คัดลอกได้)
        size = max(b.height * 0.8, 4)
        natural = font.text_length(ln.text, fontsize=size) or 1
        origin = pymupdf.Point(b.x0, b.y1 - b.height * 0.2)
        page.insert_text(origin, ln.text, fontname="ocrth", fontsize=size, render_mode=3,
                         morph=(origin, pymupdf.Matrix(b.width / natural, 1)))
    return "ข้อความจากภาพสแกน"


def delete_paragraph(doc: pymupdf.Document, para: Paragraph) -> str:
    """ลบกลุ่มข้อความทั้งกล่อง (โหมดแก้ไข: ชี้ขอบกรอบ/เลือกกล่อง แล้วกด Delete) — ที่เดิมเป็นพื้นว่าง."""
    page = doc[para.page_no]
    if page.rotation:
        raise ValueError("หน้านี้ถูกหมุน — หมุนกลับเป็น 0° ก่อนลบข้อความ")
    if any(l.ocr for l in para.lines):     # ข้อความจากภาพสแกน: ทาสีพื้นกระดาษทับหมึก + ลบข้อความล่องหน
        from . import scanstyle
        boxes = []
        for ln in para.lines:
            st = scanstyle.sample(page, ln.bbox)
            ink = (st.ink | ln.bbox) if st else pymupdf.Rect(ln.bbox)
            pad = max(0.8, ink.height * 0.15)
            boxes.append(((ink + (-pad, -pad, pad, pad)) & page.rect, st.bg if st else (1, 1, 1)))
        _erase(page, para.lines)
        for r, bg in boxes:
            page.draw_rect(r, color=None, fill=bg, overlay=True)
        return "ข้อความจากภาพสแกน"
    _erase(page, para.lines)
    return "ข้อความ"
