"""พิมพ์เอกสาร: ตัวอักษรและเส้นส่งเป็นลายเส้น (คมเท่าที่เครื่องพิมพ์ทำได้) ที่เหลือส่งเป็นภาพ.

ห้ามกลับไปส่งทั้งหน้าเป็นภาพขอบนุ่ม: เครื่องพิมพ์แสดงสีเทาที่ขอบตัวอักษรด้วยเม็ดจุด ตัวหนังสือจะเบลอ (LESSONS 0.6.81)
1. printvec.read_page() อ่านคำสั่งวาดของหน้า (รูปร่างตัวอักษรจาก MuPDF เหมือนบนจอ ไม่พึ่งฟอนต์ใน Windows)
2. verify() วาดเทียบกับภาพจาก MuPDF ก่อนส่งทุกหน้า จุดไหนไม่ตรง = ใช้ภาพที่จุดนั้นแทน
3. ส่วนที่เป็นภาพ: ตรงจุดของเครื่องพิมพ์ 1:1 ขอบตัวอักษรคม ไม่มีสีเทา (hard_image)
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Callable

import pymupdf
from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QImage, QPainter, QTransform
from PySide6.QtPrintSupport import QPrinter

from . import printvec

FIT, ACTUAL, SHRINK = "fit", "actual", "shrink"


@dataclass
class PrintOptions:
    pages: list[int]                 # เลขหน้าเริ่มที่ 0
    scaling: str = FIT
    annots: bool = True
    auto_rotate: bool = True
    grayscale: bool = False
    as_image: bool = False           # ส่งทั้งหน้าเป็นภาพ (ทางออกเมื่อไดรเวอร์เครื่องพิมพ์วาดลายเส้นผิด)
    max_dpi: int = 600               # ความละเอียดสูงสุดของส่วนที่เป็นภาพ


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


def page_matrix(pw: float, ph: float, target: QRectF, rotate: bool) -> QTransform:
    """จาก pt ของหน้า (มุมซ้ายบน = 0,0) ไปเป็นจุดของเครื่องพิมพ์."""
    m = QTransform(0, -1, 1, 0, 0, pw) if rotate else QTransform()
    w, h = (ph, pw) if rotate else (pw, ph)
    return m * QTransform.fromScale(target.width() / w, target.height() / h) * QTransform.fromTranslate(target.x(), target.y())


def hard_image(page: pymupdf.Page, m: QTransform, r: QRect, annots: bool, gray: bool) -> QImage:
    """ภาพของบริเวณ r (หน่วยจุดของเครื่องพิมพ์) ขอบตัวอักษรคม ไม่มีสีเทา."""
    mu = pymupdf.mupdf
    text, gfx = mu.fz_text_aa_level(), mu.fz_graphics_aa_level()
    pix = mu.fz_new_pixmap_with_bbox(mu.fz_device_gray() if gray else mu.fz_device_rgb(),
                                     mu.FzIrect(r.left(), r.top(), r.left() + r.width(), r.top() + r.height()), mu.FzSeparations(), 0)
    mu.fz_clear_pixmap_with_value(pix, 255)
    p = page.this if isinstance(page.this, mu.FzPage) else page.this.super()
    try:
        # เส้น: ระดับปกติ (8) เท่านั้น — 0 = เส้นบางหาย, 9/10 = MuPDF 1.28 ล้มทั้งโปรแกรมเมื่อวาดแค่บางส่วนของหน้า
        mu.fz_set_text_aa_level(0); mu.fz_set_graphics_aa_level(8)
        dev = mu.fz_new_draw_device(mu.FzMatrix(), pix)
        (mu.fz_run_page if annots else mu.fz_run_page_contents)(
            p, dev, mu.FzMatrix(m.m11(), m.m12(), m.m21(), m.m22(), m.dx(), m.dy()), mu.FzCookie())
        mu.fz_close_device(dev)
    finally:
        mu.fz_set_text_aa_level(text); mu.fz_set_graphics_aa_level(gfx)
    px = pymupdf.Pixmap("raw", pix)
    return QImage(px.samples, px.width, px.height, px.stride, QImage.Format_Grayscale8 if gray else QImage.Format_RGB888).copy()


def merged(rects: list[QRect]) -> list[QRect]:
    """รวมกรอบที่ทับหรือชิดกัน."""
    out: list[QRect] = []
    for r in rects:
        again = True
        while again:
            again = False
            for x in out:
                if x.adjusted(-2, -2, 2, 2).intersects(r):
                    out.remove(x); r = r.united(x); again = True
                    break
        out.append(r)
    return out


CHECK = 2.0      # จุดต่อ pt ของภาพที่ใช้ตรวจเทียบ
CELL = 8         # ขนาดช่องที่เทียบ (จุด)
LIMIT = 20       # ความต่างเฉลี่ยของช่องที่ยอมรับ (0-255): ขอบตัวอักษรที่เกลี่ยต่างกันได้ไม่เกินนี้


def verify(page: pymupdf.Page, dev, annots: bool) -> list[QRectF]:
    """วาดคำสั่งที่จะส่ง เทียบกับภาพจาก MuPDF. คืนบริเวณ (pt) ที่ไม่ตรง: ตัวอักษรหาย สีผิด รูปหาย ฯลฯ"""
    k = min(CHECK, 1800 / max(page.rect.width, page.rect.height, 1))
    ref = page.get_pixmap(matrix=pymupdf.Matrix(k, k), annots=annots, alpha=False)
    ref = QImage(ref.samples, ref.width, ref.height, ref.stride, QImage.Format_RGB888).copy()
    im = QImage(ref.size(), QImage.Format_RGB32); im.fill(Qt.white)
    p = QPainter(im); p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    try:
        printvec.paint(p, dev, QTransform.fromScale(k, k), False, snap=False)
    finally:
        p.end()
    w, h = max(1, math.ceil(im.width() / CELL)), max(1, math.ceil(im.height() / CELL))
    small = [x.scaled(w * CELL, h * CELL).scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
             .convertToFormat(QImage.Format_RGB888) for x in (ref, im)]
    a, b = (bytes(x.constBits()) for x in small); line = small[0].bytesPerLine(); out = []
    for y in range(h):
        if a[y * line:y * line + 3 * w] == b[y * line:y * line + 3 * w]:
            continue
        for x in range(w):
            i = y * line + 3 * x
            if max(abs(a[i] - b[i]), abs(a[i + 1] - b[i + 1]), abs(a[i + 2] - b[i + 2])) > LIMIT:
                out.append(QRectF((x - .5) * CELL / k, (y - .5) * CELL / k, 2 * CELL / k, 2 * CELL / k))
    return out


def print_page(painter: QPainter, page: pymupdf.Page, target: QRectF, rotate: bool, opts: PrintOptions, res: int,
               glyphs: "printvec.Glyphs") -> float:
    """วาด 1 หน้าลงเครื่องพิมพ์. คืนสัดส่วนของหน้าที่ต้องส่งเป็นภาพ (0 = ลายเส้นทั้งหน้า, 1 = ภาพทั้งหน้า)."""
    m = page_matrix(page.rect.width, page.rect.height, target, rotate)
    full = target.toAlignedRect().intersected(painter.viewport())
    if full.isEmpty():
        return 0.0
    patches = [full]
    if not opts.as_image:
        dev = printvec.read_page(page, opts.annots, glyphs)
        if not dev.full:
            bad = dev.hard + verify(page, dev, opts.annots)
            patches = merged([m.mapRect(r).toAlignedRect().adjusted(-1, -1, 1, 1).intersected(full) for r in bad])
            patches = [r for r in patches if not r.isEmpty()]
            if sum(r.width() * r.height() for r in patches) > 0.7 * full.width() * full.height():
                patches = [full]
            if patches != [full]:
                painter.save()
                painter.setClipRect(full)
                printvec.paint(painter, dev, m, opts.grayscale)
                painter.restore()
    f = max(1, math.ceil(res / opts.max_dpi))      # เครื่องพิมพ์ 1200 จุด: ภาพ 600 จุด ขยายพอดี 2 เท่า
    for r in patches:
        x0, y0 = r.left() // f, r.top() // f; x1, y1 = -(-(r.left() + r.width()) // f), -(-(r.top() + r.height()) // f)
        step = max(64, 8_000_000 // max(1, x1 - x0))   # ทีละแถบ: หน่วยความจำไม่พุ่ง
        for y in range(y0, y1, step):
            q = QRect(x0, y, x1 - x0, min(step, y1 - y))
            img = hard_image(page, m * QTransform.fromScale(1 / f, 1 / f), q, opts.annots, opts.grayscale)
            painter.drawImage(QRect(q.x() * f, q.y() * f, q.width() * f, q.height() * f), img)
    return sum(r.width() * r.height() for r in patches) / (full.width() * full.height())


def paint_pages(doc: pymupdf.Document, printer: QPrinter, opts: PrintOptions,
                progress: Callable[[int, int], bool] | None = None) -> int:
    """ส่งหน้าที่เลือกไปยังเครื่องพิมพ์. คืนจำนวนหน้าที่พิมพ์ (หยุดถ้า progress คืน False)."""
    painter = QPainter()
    if not painter.begin(printer):
        raise RuntimeError("เปิดเครื่องพิมพ์ไม่ได้ (เครื่องพิมพ์ออฟไลน์หรือถูกยกเลิก)")
    done = 0
    try:
        res = printer.resolution(); glyphs = printvec.Glyphs()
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
            print_page(painter, page, place(pw, ph, area, res, opts, rotate), rotate, opts, res, glyphs)
            done += 1
        if progress:
            progress(len(opts.pages), len(opts.pages))
    finally:
        painter.end()
    return done
