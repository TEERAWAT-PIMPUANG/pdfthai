"""เครื่องมือหน้าเอกสาร: ลายน้ำ, หัว-ท้ายกระดาษ/เลขหน้า/Bates, รูปภาพ -> PDF, ลายเซ็น/ตรายาง."""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import pymupdf

from .keepall import add_resource
from .objects import photo_pixmap, readable
from .pagetree import insert_pages
from .paths import app_dir
from .thaitext import html_escape, insert_text_box

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".gif", ".webp", ".jxr", ".jpx", ".jp2"}


def _font(bold=False) -> tuple[bytes, str]:
    name = "Sarabun-Bold.ttf" if bold else "Sarabun-Regular.ttf"
    return (app_dir() / "fonts" / name).read_bytes(), name


def _rgb(c) -> str:
    return "#%02x%02x%02x" % tuple(int(v * 255) for v in c)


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
        name = add_resource(page, "ExtGState", "PDFThaiWM", gs)
        for x in page.get_contents():
            if x not in before:  # ครอบเฉพาะคำสั่งวาดลายน้ำด้วยความโปร่งใส
                data = page.parent.xref_stream(x)
                if b" Do" in data:
                    page.parent.update_stream(x, f"q /{name} gs\n".encode() + data + b"\nQ\n")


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
            mx, my = min(hf.margin_x, W * 0.2), max(0.0, min(hf.margin_y, (H - 2 * hgt) / 2))       # หน้าเตี้ยกว่าระยะขอบสองข้าง (สติกเกอร์): หัวชิดบน ท้ายชิดล่าง ไม่ซ้อนกัน
            y0 = my if slot[0] == "h" else max(0.0, H - my - hgt)
            vis = pymupdf.Rect(mx, y0, W - mx, y0 + hgt)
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
            try:
                img = pymupdf.open(f)
            except Exception:            # WebP
                img = pymupdf.open("png", readable(Path(f).read_bytes()))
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
    return sorted((p for p in stamp_dir().glob("*.png") if p.is_file()), key=lambda p: p.stat().st_mtime, reverse=True)


STAMP_MAX = 2400            # จุด: เต็มความกว้าง A4 ยังได้ราว 290 dpi


def _safe_name(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|]+', "_", name).strip() or "stamp"
    p = stamp_dir() / f"{name}.png"
    k = 2
    while p.exists():
        p = stamp_dir() / f"{name} ({k}).png"; k += 1
    return p.name


def _alpha(pix) -> bytes:
    return pix.samples[pix.n - 1::pix.n]


def _sheet_is_clear(pix) -> bool:
    """พื้นหลังของรูปใสอยู่แล้ว: ขอบรอบรูปส่วนใหญ่มองทะลุได้."""
    if not pix.alpha:
        return False
    a, w = _alpha(pix), pix.width
    edge = a[:w] + a[-w:] + a[::w] + a[w - 1::w]
    return sum(v < 128 for v in edge) > len(edge) / 2


def has_clear_background(path: str) -> bool:
    return _sheet_is_clear(photo_pixmap(Path(path).read_bytes()))


def _on_white(pix) -> pymupdf.Pixmap:
    """ตัดช่องความใสโดยวางบนพื้นขาว. ห้ามใช้ Pixmap(pix, 0) เฉยๆ: จุดที่ใสเก็บสีเป็น 0 จึงกลายเป็นสีดำ."""
    if not pix.alpha:
        return pix
    rgb, holes = pymupdf.Pixmap(pix, 0), _alpha(pix).translate(bytes(range(255, -1, -1)))
    add = bytearray(len(rgb.samples)); add[0::3] = add[1::3] = add[2::3] = holes
    # สีที่เก็บคูณความใสไว้แล้ว: สี + (255 - ความใส) ไม่เกิน 255 ทุกไบต์ จึงบวกทั้งรูปเป็นเลขตัวเดียวได้ (ไม่มีการทด)
    both = int.from_bytes(rgb.samples, "big") + int.from_bytes(add, "big")
    return pymupdf.Pixmap(pymupdf.csRGB, pix.width, pix.height, both.to_bytes(len(add), "big"), 0)


def _even_paper(pix) -> pymupdf.Pixmap:
    """รูปที่ถ่ายด้วยมือถือ: กระดาษไม่ขาวสนิทและมีเงา -> ปรับให้กระดาษขาวเท่ากันทั้งแผ่น (หมึกคงสีเดิม). กระดาษขาวอยู่แล้ว = คืนรูปเดิม.
    วิธี: แบ่งเป็นช่องเล็กๆ หาสีกระดาษของแต่ละช่อง (ช่องที่เป็นหมึกทึบใช้สีของช่องข้างๆ) แล้วหารรูปด้วยสีกระดาษนั้น."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage, QPainter, qRgb
    im = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888)
    w = min(pix.width, 384); small = im.scaled(w, max(1, round(w * pix.height / pix.width)), Qt.IgnoreAspectRatio, Qt.SmoothTransformation).convertToFormat(QImage.Format_RGB888)
    w, h = small.width(), small.height(); nx, ny = max(2, w // 16), max(2, h // 16); px, line = bytes(small.constBits()), small.bytesPerLine()
    xs, ys = [k * w // nx for k in range(nx + 1)], [k * h // ny for k in range(ny + 1)]
    cell = {}
    for j in range(ny):
        for i in range(nx):
            rows = [px[y * line + 3 * xs[i]: y * line + 3 * xs[i + 1]] for y in range(ys[j], ys[j + 1])]
            if rows and rows[0]:
                cell[i, j] = tuple(sorted(b"".join(r[c::3] for r in rows))[int(0.8 * (len(rows) * len(rows[0]) // 3 - 1))] for c in range(3))
    edge = [min(v) for (i, j), v in cell.items() if i in (0, nx - 1) or j in (0, ny - 1)]
    if not edge or sum(v >= 232 for v in edge) >= 0.85 * len(edge):
        return pix
    sheet = sorted(cell.values(), key=sum)[int(0.75 * (len(cell) - 1))]             # สีกระดาษโดยรวม

    def is_paper(c) -> bool:
        k = [(a + 1) / (b + 1) for a, b in zip(c, sheet)]
        return sum(k) / 3 > 0.4 and max(k) < 1.25 * min(k)                          # มืดกว่ามาก หรือสีคนละโทน = หมึก
    paper = {k: v for k, v in cell.items() if is_paper(v)}
    if len(paper) < 0.3 * len(cell):
        return pix
    while len(paper) < len(cell):
        for k in [k for k in cell if k not in paper]:
            near = [paper[q] for q in ((k[0] + dx, k[1] + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)) if q in paper]
            if near:
                cell[k] = tuple(sum(v) // len(near) for v in zip(*near))
        more = {k: cell[k] for k in cell if k not in paper and any((k[0] + dx, k[1] + dy) in paper for dx in (-1, 0, 1) for dy in (-1, 0, 1))}
        paper.update(more)
    back = QImage(nx, ny, QImage.Format_RGB32)
    for (i, j), c in paper.items():
        back.setPixel(i, j, qRgb(*(255 - round(v * 0.96) for v in c)))
    out = im.convertToFormat(QImage.Format_RGB32); p = QPainter(out)
    p.setCompositionMode(QPainter.CompositionMode_ColorDodge)                        # จุด / (1 - ภาพที่ทับ) = จุด / สีกระดาษ
    p.drawImage(0, 0, back.scaled(out.size(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)); p.end()
    out = out.convertToFormat(QImage.Format_RGB888); n = 3 * pix.width; raw, line = bytes(out.constBits()), out.bytesPerLine()
    return pymupdf.Pixmap(pymupdf.csRGB, pix.width, pix.height, raw if line == n else b"".join(raw[y * line: y * line + n] for y in range(pix.height)), 0)


def _ink_only(pix, threshold: int, ink_from=None) -> pymupdf.Pixmap:
    """กระดาษ (สว่างกว่าเกณฑ์) = ใส, หมึก = ทึบด้วยสีเดิม, ขอบหมึก = ค่อยๆ ใส. ink_from = รูปที่ใช้สีของหมึก (ความใสยังดูจาก pix)."""
    gray = pymupdf.Pixmap(pymupdf.csGRAY, pix).samples
    # หมึกของรูปนี้เข้มแค่ไหน: ปากกาน้ำเงิน/ตราแดงสว่างกว่าหมึกดำ ถ้าใช้เกณฑ์ของหมึกดำ เส้นจะจางลง
    n = Counter(gray); ink = [(v, n[v]) for v in range(160) if n[v]]; want, floor = 0.75 * sum(k for _v, k in ink), 60
    for v, k in ink:
        want -= k
        if want <= 0:
            floor = min(max(v, 60), 140); break
    table = bytes(0 if v >= threshold else min(255, (threshold - v) * 255 // (threshold - floor)) for v in range(256))
    out = pymupdf.Pixmap(ink_from or pix, 1)
    out.set_alpha(gray.translate(table), premultiply=True)       # False = PNG ที่ได้สีเพี้ยนตรงที่ไม่ทึบเต็ม (น้ำเงินเป็นเขียว แดงเป็นเทา)
    return out


def add_stamp_from_image(path: str, name: str, remove_white: bool = True, threshold: int = 225) -> Path:
    """นำเข้ารูป (สแกนลายเซ็น/ตรายาง) -> PNG เก็บในคลัง. รูปที่พื้นใสอยู่แล้วเก็บตามเดิมเสมอ."""
    pix = photo_pixmap(Path(path).read_bytes())       # ถ่ายลายเซ็นด้วยมือถือ: ตั้งตรงตามที่ตาเห็น
    if not pix.colorspace or pix.colorspace.n != 3:
        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
    k = STAMP_MAX / max(pix.width, pix.height)
    if k < 1:                                         # รูปจากมือถือ 12 ล้านจุด: ไฟล์ PDF โตขึ้นสิบกว่า MB ต่อการวางหนึ่งครั้ง โดยไม่คมขึ้น
        pix = pymupdf.Pixmap(pix, max(1, round(pix.width * k)), max(1, round(pix.height * k)), None)
    if remove_white and not _sheet_is_clear(pix):
        pix = _on_white(pix); pix = _ink_only(_even_paper(pix), threshold, ink_from=pix)       # หาหมึกจากภาพที่ปรับกระดาษให้ขาวเท่ากันแล้ว แต่สีหมึกคือสีในรูปของผู้ใช้
    out = stamp_dir() / _safe_name(name)
    _keep_png(out, pix.tobytes("png")); set_stamp_ink(out, None)       # ชื่อนี้เคยมีสีที่เลือกไว้ของรูปเก่าที่ลบไปแล้ว
    return out


def _keep_png(out: Path, data: bytes) -> None:
    """เขียนครบก่อนค่อยใช้ชื่อจริง: เครื่องดับกลางทางต้องไม่เหลือรูปครึ่งเดียวในคลัง."""
    tmp = out.with_name(out.name + ".tmp"); tmp.write_bytes(data); os.replace(tmp, out)


def save_stamp_png(png_bytes: bytes, name: str) -> Path:
    out = stamp_dir() / _safe_name(name)
    _keep_png(out, png_bytes); set_stamp_ink(out, None)
    return out


# สีหมึกที่เลือกให้แต่ละรูปในคลัง: จดแยกไว้ ไม่แก้ไฟล์รูป จึงกลับไปสีเดิมได้เสมอ (ทุกสีมีชื่อกำกับ)
INKS = [("ดำ", (0.0, 0.0, 0.0)), ("น้ำเงินเข้ม", (0.04, 0.08, 0.43)), ("น้ำเงิน", (0.1, 0.2, 0.7)), ("แดง", (0.85, 0.1, 0.1)), ("เขียว", (0.1, 0.55, 0.2)), ("ม่วง", (0.5, 0.2, 0.7))]


def _inks() -> dict:
    try:
        d = json.loads((stamp_dir() / "inks.json").read_text(encoding="utf-8"))
        return {k: tuple(min(1.0, max(0.0, float(x))) for x in v) for k, v in d.items() if len(v) == 3}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def stamp_ink(stamp: Path) -> tuple | None:
    """สีหมึกที่ผู้ใช้เลือกให้รูปนี้ (None = สีเดิมของไฟล์)."""
    return _inks().get(Path(stamp).name)


def set_stamp_ink(stamp: Path, rgb: tuple | None) -> None:
    d = _inks(); had = d.pop(Path(stamp).name, None)
    if rgb is not None:
        d[Path(stamp).name] = [round(float(v), 4) for v in rgb]
    if rgb is not None or had is not None:
        tmp = stamp_dir() / "inks.json.tmp"; tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8"); os.replace(tmp, stamp_dir() / "inks.json")


@lru_cache(maxsize=64)
def _tintable(path: str, _mtime: int) -> bool:
    try:
        return _sheet_is_clear(pymupdf.Pixmap(path))
    except Exception:                       # ไฟล์รูปในคลังเสีย (เครื่องดับตอนเก็บ): รูปอื่นต้องยังใช้ได้
        return False


def readable_stamp(stamp: Path) -> bool:
    """ไฟล์รูปในคลังเปิดได้ครบ. ไฟล์ที่ขาดท้าย MuPDF บางครั้งเปิดเป็นรูปเปล่าโดยไม่บอก จึงดูตัวปิดท้าย (IEND) ด้วย."""
    try:
        data = Path(stamp).read_bytes()
        return pymupdf.Pixmap(data).width > 0 and (data[:4] != b"\x89PNG" or b"IEND" in data)
    except Exception:
        return False


def can_tint(stamp: Path) -> bool:
    """เปลี่ยนสีหมึกได้เฉพาะรูปที่พื้นใส: พื้นทึบไม่รู้ว่าตรงไหนคือหมึก (จะกลายเป็นสีทั้งแผ่น)."""
    return _tintable(str(stamp), Path(stamp).stat().st_mtime_ns)


@lru_cache(maxsize=8)
def _tinted(path: str, _mtime: int, rgb: tuple) -> bytes:
    pix = pymupdf.Pixmap(path); a = _alpha(pix); out = bytearray(4 * len(a)); out[3::4] = a
    for k, c in enumerate(rgb):                 # รูปร่างและขอบนุ่มอยู่ในช่องความใส: เปลี่ยนแต่สี (เก็บแบบคูณความใสไว้แล้ว)
        out[k::4] = a.translate(bytes(round(v * c) for v in range(256)))
    return pymupdf.Pixmap(pymupdf.csRGB, pix.width, pix.height, bytes(out), 1).tobytes("png")


def stamp_png(stamp: Path) -> bytes:
    """รูปพร้อมวาง: ใช้สีหมึกที่เลือกไว้ ถ้ามี."""
    rgb = stamp_ink(stamp)
    if rgb is None or not can_tint(stamp):
        return Path(stamp).read_bytes()
    return _tinted(str(stamp), Path(stamp).stat().st_mtime_ns, rgb)


def place_stamp(page: pymupdf.Page, stamp: Path, rect: pymupdf.Rect) -> pymupdf.Rect:
    """วางรูปตามกรอบ (คงสัดส่วน). ถ้ากรอบเป็นจุด -> กว้าง 120pt (หน้าเล็ก: 60 % ของหน้า) กึ่งกลางที่จุดคลิก."""
    png = stamp_png(stamp); pix = pymupdf.Pixmap(png)
    ratio = pix.height / max(pix.width, 1)
    if rect.width < 8 or rect.height < 8:
        w = min(120.0, page.rect.width * 0.6, page.rect.height * 0.6 / ratio)       # หน้าเล็ก (สติกเกอร์): ไม่ล้นหน้า
        c = rect.tl
        rect = pymupdf.Rect(c.x - w / 2, c.y - w * ratio / 2, c.x + w / 2, c.y + w * ratio / 2)
    page.insert_image(rect * page.derotation_matrix, stream=png, keep_proportion=True,
                      overlay=True, rotate=page.rotation)
    return rect
