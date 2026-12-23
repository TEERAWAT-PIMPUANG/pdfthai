"""เครื่องมือหน้าเอกสาร: ลายน้ำ, หัว-ท้ายกระดาษ/เลขหน้า/Bates, รูปภาพ -> PDF, ลายเซ็น/ตรายาง."""
from __future__ import annotations

import datetime as _dt
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from .objects import photo_pixmap
from .pagetree import insert_pages
from .paths import app_dir
from .thaitext import html_escape, insert_text_box

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".gif", ".webp", ".jxr", ".jpx", ".jp2"}


def _font(bold=False) -> tuple[bytes, str]:
    name = "Sarabun-Bold.ttf" if bold else "Sarabun-Regular.ttf"
    return (app_dir() / "fonts" / name).read_bytes(), name


def _rgb(c) -> str:
    return "#%02x%02x%02x" % tuple(int(v * 255) for v in c)


def _set_resource(page: pymupdf.Page, kind: str, name: str, value: str) -> None:
    """เพิ่ม resource (เช่น ExtGState) ให้หน้า — รองรับ Resources ที่เป็น object แยก."""
    doc = page.parent
    t, v = doc.xref_get_key(page.xref, "Resources")
    if t == "xref":
        target, prefix = int(v.split()[0]), ""
    else:
        target, prefix = page.xref, "Resources/"
    t2, v2 = doc.xref_get_key(target, f"{prefix}{kind}")
    if t2 == "xref":
        doc.xref_set_key(int(v2.split()[0]), name, value)
    else:
        doc.xref_set_key(target, f"{prefix}{kind}/{name}", value)


# ------------------------------------------------------------------ ลายน้ำ
@dataclass
class Watermark:
    text: str
    size: float = 60
    color: tuple = (0.6, 0.6, 0.6)
    opacity: float = 0.3
    angle: float = 45
    bold: bool = True
    on_top: bool = True


def add_watermark(doc: pymupdf.Document, pages: list[int], wm: Watermark) -> None:
    fb, fname = _font(wm.bold)
    lines = wm.text.splitlines() or [" "]
    font = pymupdf.Font(fontbuffer=fb)
    w = max(font.text_length(l, fontsize=wm.size) for l in lines) * 1.1 + 20
    h = wm.size * 1.5 * len(lines) + 20
    src = pymupdf.open()
    sp = src.new_page(width=w, height=h)
    css = (f"@font-face{{font-family:wm;src:url({fname});}}"
           f"*{{font-family:wm;font-size:{wm.size}px;color:{_rgb(wm.color)};text-align:center;line-height:1.3;}}"
           f"body{{padding-top:{wm.size * 0.2}px;}}")
    insert_text_box(sp, sp.rect, "<br>".join(html_escape(l) for l in lines), css, fb, fname)
    gs = f"<</Type/ExtGState/ca {wm.opacity:.2f}/CA {wm.opacity:.2f}>>"
    for i in pages:
        page = doc[i]
        pr = page.rect
        c = pymupdf.Point(pr.width / 2, pr.height / 2)
        # กรอบที่จุใส่ข้อความหลังหมุน (show_pdf_page จะย่อให้พอดีกรอบ)
        rect = pymupdf.Rect(c.x - w / 2, c.y - h / 2, c.x + w / 2, c.y + h / 2)
        rad = abs(wm.angle) * 3.14159265 / 180
        import math
        bw = w * abs(math.cos(rad)) + h * abs(math.sin(rad))
        bh = w * abs(math.sin(rad)) + h * abs(math.cos(rad))
        k = min(1.0, pr.width * 0.9 / bw, pr.height * 0.9 / bh)
        rect = pymupdf.Rect(c.x - bw * k / 2, c.y - bh * k / 2, c.x + bw * k / 2, c.y + bh * k / 2)
        rect = rect * page.derotation_matrix
        before = set(page.get_contents())
        page.show_pdf_page(rect, src, 0, rotate=wm.angle + page.rotation, overlay=wm.on_top)      # หน้าหมุนตามเข็ม = ลายน้ำหมุนทวนเข็มเพิ่มเท่ากัน (ลบ = กลับหัวบนหน้า 90/270)
        _set_resource(page, "ExtGState", "PDFThaiWM", gs)
        for x in page.get_contents():
            if x not in before:  # ครอบเฉพาะคำสั่งวาดลายน้ำด้วยความโปร่งใส
                data = page.parent.xref_stream(x)
                if b" Do" in data:
                    page.parent.update_stream(x, b"q /PDFThaiWM gs\n" + data + b"\nQ\n")


# ------------------------------------------------------------------ หัว-ท้ายกระดาษ / เลขหน้า / Bates
SLOTS = ("hl", "hc", "hr", "fl", "fc", "fr")


@dataclass
class HeaderFooter:
    slots: dict = field(default_factory=dict)  # เช่น {"fc": "หน้า {page} / {total}"}
    size: float = 10
    color: tuple = (0, 0, 0)
    margin_x: float = 36
    margin_y: float = 24
    start_number: int = 1
    bates_prefix: str = ""
    bates_start: int = 1
    bates_digits: int = 6
    file_name: str = ""


def expand(template: str, hf: HeaderFooter, n: int, total: int) -> str:
    bates = f"{hf.bates_prefix}{hf.bates_start + n:0{hf.bates_digits}d}"
    today = _dt.date.today()
    return (template.replace("{page}", str(hf.start_number + n))
            .replace("{total}", str(hf.start_number + total - 1))
            .replace("{date}", f"{today.day:02d}/{today.month:02d}/{today.year + 543}")
            .replace("{date_en}", today.strftime("%d/%m/%Y"))
            .replace("{file}", hf.file_name)
            .replace("{bates}", bates))


def add_header_footer(doc: pymupdf.Document, pages: list[int], hf: HeaderFooter) -> int:
    fb, fname = _font(False)
    total = len(pages)
    for n, i in enumerate(pages):
        page = doc[i]
        W, H = page.rect.width, page.rect.height
        for slot, tpl in hf.slots.items():
            if not tpl.strip():
                continue
            text = expand(tpl, hf, n, total)
            align = {"l": "left", "c": "center", "r": "right"}[slot[1]]
            hgt = hf.size * 2.2
            y0 = hf.margin_y if slot[0] == "h" else H - hf.margin_y - hgt
            vis = pymupdf.Rect(hf.margin_x, y0, W - hf.margin_x, y0 + hgt)
            css = (f"@font-face{{font-family:hf;src:url({fname});}}"
                   f"*{{font-family:hf;font-size:{hf.size}px;color:{_rgb(hf.color)};text-align:{align};}}"
                   f"body{{padding-top:{hf.size * 0.3}px;}}")
            insert_text_box(page, vis * page.derotation_matrix, html_escape(text), css, fb, fname,
                            rotate=page.rotation)
    return total


# ------------------------------------------------------------------ รูปภาพ -> PDF
PAGE_SIZES = {"A4": (595, 842), "Letter": (612, 792)}


def images_to_pdf(files: list[str], page_size: str = "image", margin: float = 0,
                  skipped: list[str] | None = None) -> tuple[pymupdf.Document, list[str]]:
    """page_size: 'image' = ขนาดเท่ารูป, 'A4'/'Letter' = วางรูปพอดีกระดาษ (หมุนแนวกระดาษตามรูป).
    รูปที่อ่านไม่ได้ (หรืออ่านได้ไม่ครบทุกหน้า) ใส่ชื่อไว้ใน skipped ให้ผู้เรียกบอกผู้ใช้ — รูปอื่นทำต่อ."""
    out = pymupdf.open()
    log = []
    for f in files:
        name, at, total = Path(f).name, out.page_count, 0
        try:
            img = pymupdf.open(f)
            total = img.page_count
            for k in range(total):       # TIFF หลายหน้า
                pdf = pymupdf.open("pdf", img.convert_to_pdf(from_page=k, to_page=k))      # รูปเสียจะล้มตรงนี้ ไม่ใช่ตอน open
                r = pdf[0].rect
                if page_size == "image":
                    insert_pages(out, pdf)
                else:
                    pw, ph = PAGE_SIZES[page_size]
                    if r.width > r.height:
                        pw, ph = ph, pw
                    pg = out.new_page(width=pw, height=ph)
                    pg.show_pdf_page(pymupdf.Rect(margin, margin, pw - margin, ph - margin), pdf, 0, keep_proportion=True)
            log.append(f"{name}: {total} หน้า")
        except Exception as e:
            got = out.page_count - at
            log.append(f"ข้ามไฟล์ {name}: เปิดไม่ได้ ({e})")
            if skipped is not None:
                skipped.append(f"{name} ({got}/{total})" if got else name)
    return out, log


# ------------------------------------------------------------------ ลายเซ็น / ตรายาง
def stamp_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    d = Path(base) / "PDFThai" / "stamps"
    d.mkdir(parents=True, exist_ok=True)
    return d


def list_stamps() -> list[Path]:
    return sorted(stamp_dir().glob("*.png"), key=lambda p: p.stat().st_mtime, reverse=True)


def _safe_name(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|]+', "_", name).strip() or "stamp"
    p = stamp_dir() / f"{name}.png"
    k = 2
    while p.exists():
        p = stamp_dir() / f"{name} ({k}).png"; k += 1
    return p.name


def add_stamp_from_image(path: str, name: str, remove_white: bool = True, threshold: int = 225) -> Path:
    """นำเข้ารูป (สแกนลายเซ็น/ตรายาง) -> PNG พื้นใส เก็บในคลัง."""
    pix = photo_pixmap(Path(path).read_bytes())       # ถ่ายลายเซ็นด้วยมือถือ: ตั้งตรงตามที่ตาเห็น
    if pix.alpha:
        pix = pymupdf.Pixmap(pix, 0)
    if pix.colorspace and pix.colorspace.n != 3:
        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
    if remove_white:
        gray = pymupdf.Pixmap(pymupdf.csGRAY, pix)
        # สว่างกว่าเกณฑ์ = โปร่งใส, เข้มขึ้น = ทึบขึ้นตามความเข้ม (ขอบเนียน)
        table = bytes(0 if v >= threshold else min(255, int((threshold - v) * 255 / max(threshold - 60, 1)))
                      for v in range(256))
        alpha = gray.samples.translate(table)
        pix = pymupdf.Pixmap(pix, 1)
        pix.set_alpha(alpha, premultiply=False)
    out = stamp_dir() / _safe_name(name)
    # ตัดขอบว่างรอบรูป
    pix.save(str(out))
    return out


def save_stamp_png(png_bytes: bytes, name: str) -> Path:
    out = stamp_dir() / _safe_name(name)
    out.write_bytes(png_bytes)
    return out


def place_stamp(page: pymupdf.Page, stamp: Path, rect: pymupdf.Rect) -> pymupdf.Rect:
    """วางรูปตามกรอบ (คงสัดส่วน). ถ้ากรอบเป็นจุด -> กว้าง 120pt กึ่งกลางที่จุดคลิก."""
    pix = pymupdf.Pixmap(str(stamp))
    ratio = pix.height / max(pix.width, 1)
    if rect.width < 8 or rect.height < 8:
        w = 120.0
        c = rect.tl
        rect = pymupdf.Rect(c.x - w / 2, c.y - w * ratio / 2, c.x + w / 2, c.y + w * ratio / 2)
    page.insert_image(rect * page.derotation_matrix, filename=str(stamp), keep_proportion=True,
                      overlay=True, rotate=page.rotation)
    return rect
