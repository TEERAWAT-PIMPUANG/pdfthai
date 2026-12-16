"""พิมพ์เอกสาร: วาดแต่ละหน้าด้วย MuPDF แล้วส่งเป็นภาพความละเอียดสูงให้เครื่องพิมพ์.

ข้อดี: สิ่งที่พิมพ์ออกมาตรงกับที่เห็นบนจอ (ฟอนต์ไทย/วรรณยุกต์/ไฮไลต์) ไม่ขึ้นกับไดรเวอร์เครื่องพิมพ์
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

import pymupdf
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage, QPainter, QTransform
from PySide6.QtPrintSupport import QPrinter

FIT, ACTUAL, SHRINK = "fit", "actual", "shrink"


@dataclass
class PrintOptions:
    pages: list[int]                 # เลขหน้าเริ่มที่ 0
    scaling: str = FIT
    annots: bool = True
    auto_rotate: bool = True
    grayscale: bool = False
    max_dpi: int = 300


def parse_range(text: str, page_count: int) -> list[int]:
    """'1-3, 5, 8-' -> [0,1,2,4,7,...]  (ValueError ถ้ารูปแบบผิด)."""
    out: list[int] = []
    text = text.replace(" ", "")
    if not text:
        raise ValueError("ยังไม่ได้ระบุหน้า")
    for part in text.split(","):
        m = re.fullmatch(r"(\d*)-(\d*)|(\d+)", part)
        if not m:
            raise ValueError(f"รูปแบบไม่ถูกต้อง: '{part}' (ตัวอย่าง: 1-3, 5, 8)")
        if m.group(3):
            a = b = int(m.group(3))
        else:
            a = int(m.group(1)) if m.group(1) else 1
            b = int(m.group(2)) if m.group(2) else page_count
        if a < 1 or b > page_count or a > b:
            raise ValueError(f"ช่วงหน้า '{part}' อยู่นอก 1–{page_count}")
        out += [i - 1 for i in range(a, b + 1) if i - 1 not in out]
    return out


def render_page(page: pymupdf.Page, dpi: int, annots: bool, gray: bool) -> QImage:
    cs = pymupdf.csGRAY if gray else pymupdf.csRGB
    pix = page.get_pixmap(dpi=dpi, annots=annots, colorspace=cs, alpha=False)
    fmt = QImage.Format_Grayscale8 if gray else QImage.Format_RGB888
    return QImage(pix.samples, pix.width, pix.height, pix.stride, fmt).copy()


def place(page_w_pt: float, page_h_pt: float, area: QRectF, res: float, opts: PrintOptions,
          rotate: bool) -> QRectF:
    """คำนวณกรอบที่จะวางภาพหน้า (หน่วย device pixel ของเครื่องพิมพ์)."""
    w_pt, h_pt = (page_h_pt, page_w_pt) if rotate else (page_w_pt, page_h_pt)
    actual_w, actual_h = w_pt / 72 * res, h_pt / 72 * res
    fit = min(area.width() / actual_w, area.height() / actual_h)
    if opts.scaling == FIT:
        s = fit
    elif opts.scaling == SHRINK:
        s = min(1.0, fit)
    else:
        s = 1.0
    w, h = actual_w * s, actual_h * s
    if opts.scaling == ACTUAL:  # ขนาดจริง: ชิดมุมซ้ายบน (เหมือนกระดาษจริง)
        return QRectF(area.left(), area.top(), w, h)
    return QRectF(area.left() + (area.width() - w) / 2, area.top() + (area.height() - h) / 2, w, h)


def paint_pages(doc: pymupdf.Document, printer: QPrinter, opts: PrintOptions,
                progress: Callable[[int, int], bool] | None = None) -> int:
    """ส่งหน้าที่เลือกไปยังเครื่องพิมพ์. คืนจำนวนหน้าที่พิมพ์ (หยุดถ้า progress คืน False)."""
    painter = QPainter()
    if not painter.begin(printer):
        raise RuntimeError("เปิดเครื่องพิมพ์ไม่ได้ (เครื่องพิมพ์ออฟไลน์หรือถูกยกเลิก)")
    done = 0
    try:
        res = printer.resolution()
        dpi = max(96, min(res, opts.max_dpi))
        area = QRectF(painter.viewport())
        paper_portrait = area.height() >= area.width()
        for n, i in enumerate(opts.pages):
            if progress and progress(n, len(opts.pages)) is False:
                printer.abort()
                break
            if n:
                printer.newPage()
            page = doc[i]
            pw, ph = page.rect.width, page.rect.height
            rotate = opts.auto_rotate and ((pw > ph) == paper_portrait) and abs(pw - ph) > 1
            img = render_page(page, dpi, opts.annots, opts.grayscale)
            if rotate:
                img = img.transformed(QTransform().rotate(-90), Qt.SmoothTransformation)
            target = place(pw, ph, area, res, opts, rotate)
            painter.drawImage(target, img)
            done += 1
        if progress:
            progress(len(opts.pages), len(opts.pages))
    finally:
        painter.end()
    return done
