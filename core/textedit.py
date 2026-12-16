"""แก้ข้อความเดิมใน PDF ทีละบรรทัด.

ขั้นตอน:
 1. หาบรรทัดใต้จุดที่คลิก (ข้อความ, ฟอนต์, ขนาด, สี, ตำแหน่ง baseline)
 2. เลือกฟอนต์: ฟอนต์เดิมที่ฝังในไฟล์ (ถ้ามีครบทุกตัวอักษร) -> ฟอนต์ชื่อเดียวกันในเครื่อง -> Sarabun สำรอง
 3. ลบเฉพาะตัวอักษรของบรรทัดนั้น (เส้นตาราง/รูปไม่ถูกแตะ)
 4. วางข้อความใหม่ที่ baseline เดิม ด้วยการจัดตัวอักษร HarfBuzz (วรรณยุกต์ไทยถูกตำแหน่ง)
    - ไม่ดันบรรทัดอื่น: ถ้ายาวเกินที่ว่าง จะย่อขนาดตัวอักษรให้พอดี
"""
from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from .paths import app_dir
from .thaitext import FLAGS_TEXT, html_escape, insert_text_box, normalize_thai

_THAI = re.compile(r"[\u0e00-\u0e7f]")


def normalize_text(s: str) -> str:
    return normalize_thai(s)


def _base_font_name(name: str) -> str:
    name = name.split("+", 1)[1] if re.match(r"^[A-Z]{6}\+", name) else name
    return name


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


@dataclass
class LineInfo:
    page_no: int
    bbox: pymupdf.Rect
    text: str
    font: str
    size: float
    color: tuple
    origin: pymupdf.Point
    bold: bool
    italic: bool
    span_bboxes: list = field(default_factory=list)


@dataclass
class EditResult:
    ok: bool
    font_label: str = ""
    font_kind: str = ""      # "embedded" | "system" | "fallback"
    scale: float = 1.0
    message: str = ""


def lines_on_page(page: pymupdf.Page) -> list[LineInfo]:
    out = []
    d = page.get_text("dict", flags=FLAGS_TEXT)
    for b in d["blocks"]:
        for ln in b.get("lines", []):
            spans = [s for s in ln["spans"] if s["text"].strip()]
            if not spans or abs(ln["dir"][1]) > 0.01:
                continue
            main = max(spans, key=lambda s: len(s["text"].strip()))
            text = normalize_text("".join(s["text"] for s in ln["spans"])).strip()
            c = main["color"]
            out.append(LineInfo(
                page_no=page.number, bbox=pymupdf.Rect(ln["bbox"]), text=text,
                font=_base_font_name(main["font"]), size=main["size"],
                color=((c >> 16 & 255) / 255, (c >> 8 & 255) / 255, (c & 255) / 255),
                origin=pymupdf.Point(spans[0]["origin"]),
                bold=bool(main["flags"] & 16) or "bold" in main["font"].lower(),
                italic=bool(main["flags"] & 2) or "italic" in main["font"].lower(),
                span_bboxes=[pymupdf.Rect(s["bbox"]) for s in spans],
            ))
    return out


def find_line(page: pymupdf.Page, pt: pymupdf.Point) -> LineInfo | None:
    best, dist = None, 1e9
    for ln in lines_on_page(page):
        if pt in ln.bbox:
            return ln
        r = ln.bbox
        dx = max(r.x0 - pt.x, 0, pt.x - r.x1); dy = max(r.y0 - pt.y, 0, pt.y - r.y1)
        if dx + dy < dist:
            best, dist = ln, dx + dy
    return best if dist < 4 else None


# ------------------------------------------------------------------ fonts
_SYSTEM_FONTS: dict[str, str] | None = None


def _system_fonts() -> dict[str, str]:
    """ชื่อฟอนต์ (normalize) -> ไฟล์ ในเครื่อง (สแกนครั้งเดียว)."""
    global _SYSTEM_FONTS
    if _SYSTEM_FONTS is not None:
        return _SYSTEM_FONTS
    dirs = []
    if os.name == "nt":
        dirs.append(Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts")
        if os.environ.get("LOCALAPPDATA"):
            dirs.append(Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "Windows" / "Fonts")
    else:
        dirs += [Path("/usr/share/fonts"), Path.home() / ".fonts"]
    idx: dict[str, str] = {}
    for d in dirs:
        if not d.exists():
            continue
        for f in d.rglob("*"):
            if f.suffix.lower() not in (".ttf", ".otf"):
                continue
            try:
                name = pymupdf.Font(fontfile=str(f)).name
            except Exception:
                continue
            idx.setdefault(_norm(name), str(f))
            idx.setdefault(_norm(f.stem), str(f))
    _SYSTEM_FONTS = idx
    return idx


def _chars_used_with_font(doc: pymupdf.Document, font: str) -> set[str]:
    """ตัวอักษรที่ไฟล์ใช้กับฟอนต์นี้จริง = ตัวที่มีรูปอักษรฝังอยู่แน่นอน."""
    used: set[str] = set()
    for page in doc:
        for b in page.get_text("dict", flags=FLAGS_TEXT)["blocks"]:
            for ln in b.get("lines", []):
                for s in ln["spans"]:
                    if _base_font_name(s["font"]) == font:
                        used.update(s["text"])
    return used


def _embedded_font(doc, page, font: str) -> tuple[bytes, str] | None:
    for xref, ext, _type, basefont, *_ in page.get_fonts():
        if _base_font_name(basefont) == font and ext not in ("n/a", ""):
            try:
                _n, ext2, _t, buf = doc.extract_font(xref)
            except Exception:
                return None
            if buf:
                return buf, ext2 or ext
    return None


_BASE14 = {"helvetica": "helv", "arial": "helv", "times": "tiro", "courier": "cour"}


def _base14(line: LineInfo) -> str | None:
    n = _norm(line.font)
    for key, code in _BASE14.items():
        if n.startswith(key):
            if code == "helv":
                return {(0, 0): "helv", (1, 0): "hebo", (0, 1): "heit", (1, 1): "hebi"}[(line.bold, line.italic)]
            if code == "tiro":
                return {(0, 0): "tiro", (1, 0): "tibo", (0, 1): "tiit", (1, 1): "tibi"}[(line.bold, line.italic)]
            return {(0, 0): "cour", (1, 0): "cobo", (0, 1): "coit", (1, 1): "cobi"}[(line.bold, line.italic)]
    return None


def choose_font(doc, page, line: LineInfo, text: str) -> tuple[bytes, str, str, str]:
    """คืนค่า (font bytes, ext, ป้ายชื่อ, ชนิด)."""
    need = set(text) - {" "}
    emb = _embedded_font(doc, page, line.font)
    if emb:
        used = _chars_used_with_font(doc, line.font)
        try:
            f = pymupdf.Font(fontbuffer=emb[0])
            has_all = all(f.has_glyph(ord(c)) for c in need)
        except Exception:
            has_all = False
        if has_all and need <= used:
            return emb[0], emb[1], f"{line.font} (ฟอนต์เดิมในไฟล์)", "embedded"
    sysf = _system_fonts()
    base = _norm(line.font)
    style_free = re.sub(r"(bold|italic|regular|oblique|mt|psmt)+$", "", base)
    cands = [base]
    if line.bold:
        cands += [style_free + "bold"]
    cands += [style_free]
    for c in cands:
        if c in sysf:
            try:
                f = pymupdf.Font(fontfile=sysf[c])
                if all(f.has_glyph(ord(ch)) for ch in need):
                    return Path(sysf[c]).read_bytes(), Path(sysf[c]).suffix[1:], \
                        f"{Path(sysf[c]).name} (ฟอนต์ในเครื่อง)", "system"
            except Exception:
                pass
    if not _THAI.search(text):
        b14 = _base14(line)
        if b14:
            return pymupdf.Font(b14).buffer, "otf", f"{line.font} (ฟอนต์มาตรฐาน PDF)", "system"
    fb = app_dir() / "fonts" / ("Sarabun-Bold.ttf" if line.bold else "Sarabun-Regular.ttf")
    return fb.read_bytes(), "ttf", f"Sarabun{' Bold' if line.bold else ''} (ฟอนต์สำรอง)", "fallback"


# ------------------------------------------------------------------ write
def _layout(text, font_bytes, ext, size, color, width) -> tuple[float, float, float]:
    """วางข้อความในหน้าชั่วคราว คืน (ระยะ baseline จากขอบบน, ระยะ x, ความกว้างจริง)."""
    tmp = pymupdf.open()
    p = tmp.new_page(width=max(width, 50) + 200, height=size * 4 + 50)
    _insert(p, pymupdf.Rect(0, 0, p.rect.width, p.rect.height), text, font_bytes, ext, size, color)
    spans = [s for b in p.get_text("dict")["blocks"] for l in b.get("lines", []) for s in l["spans"]]
    if not spans:
        return size, 0.0, 0.0
    y = spans[0]["origin"][1]
    x0 = min(s["bbox"][0] for s in spans); x1 = max(s["bbox"][2] for s in spans)
    return y, spans[0]["origin"][0], x1 - x0


def _insert(page, rect, text, font_bytes, ext, size, color):
    # ชื่อไม่ซ้ำตามเนื้อฟอนต์ — กัน MuPDF หยิบฟอนต์ที่แคชไว้จากการแก้ครั้งก่อน (ซึ่งอาจตัวอักษรไม่ครบ)
    h = hashlib.md5(font_bytes).hexdigest()[:12]
    fname = f"f{h}.{ext if ext in ('ttf', 'otf', 'cff') else 'ttf'}"
    rgb = "#%02x%02x%02x" % tuple(int(c * 255) for c in color)
    css = (f"@font-face{{font-family:f{h};src:url({fname});}}"
           f"*{{font-family:f{h};font-size:{size:.2f}px;color:{rgb};white-space:pre;margin:0;padding:0;line-height:1.3;}}"
           f"body{{padding-top:{size:.2f}px;}}")  # เผื่อที่ด้านบน — วรรณยุกต์ซ้อนสระบนไม่ถูกตัดขอบ
    return insert_text_box(page, rect, html_escape(text), css, font_bytes, fname, scale_low=1)


def _room_right(page, line: LineInfo) -> float:
    """ขอบขวาที่วางได้โดยไม่ทับข้อความอื่นในแนวเดียวกัน."""
    limit = page.rect.x1 - 18
    mid = (line.bbox.y0 + line.bbox.y1) / 2
    for other in lines_on_page(page):
        if other.bbox == line.bbox:
            continue
        if other.bbox.y0 < mid < other.bbox.y1 and other.bbox.x0 >= line.bbox.x1 - 1:
            limit = min(limit, other.bbox.x0 - 2)
    return max(limit, line.bbox.x1)


def replace_line(doc: pymupdf.Document, line: LineInfo, new_text: str) -> EditResult:
    page = doc[line.page_no]
    if page.rotation:
        return EditResult(False, message="หน้านี้ถูกหมุน — หมุนกลับเป็น 0° ก่อนแก้ข้อความ")
    new_text = new_text.replace("\n", " ").strip()
    font_bytes, ext, label, kind = choose_font(doc, page, line, new_text or " ")

    # 1) ลบตัวอักษรเดิม: แถบแคบรอบ baseline ของแต่ละช่วงข้อความ (ไม่โดนบรรทัดข้างเคียง)
    y, s = line.origin.y, line.size
    for r in line.span_bboxes:
        page.add_redact_annot(pymupdf.Rect(r.x0, y - s * 0.55, r.x1, y + s * 0.05), fill=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                          graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
    if not new_text:
        return EditResult(True, label, kind, 1.0, "ลบข้อความทั้งบรรทัดแล้ว")

    # 2) วัดขนาด แล้วย่อถ้ายาวเกินที่ว่าง (บรรทัดอื่นไม่ขยับ)
    room = _room_right(page, line) - line.origin.x
    size = s
    base, ox, w = _layout(new_text, font_bytes, ext, size, line.color, room)
    scale = 1.0
    if w > room > 0:
        scale = room / w
        size = s * scale
        base, ox, w = _layout(new_text, font_bytes, ext, size, line.color, room)

    # 3) วางที่ baseline เดิม
    x0 = line.origin.x - ox
    top = line.origin.y - base
    rect = pymupdf.Rect(x0, top, x0 + room + ox + 5, top + size * 4)
    spare, _ = _insert(page, rect, new_text, font_bytes, ext, size, line.color)
    if spare < 0:
        return EditResult(False, label, kind, scale, "วางข้อความไม่สำเร็จ (พื้นที่ไม่พอ)")
    msg = ""
    if scale < 0.999:
        msg = f"ข้อความยาวกว่าที่ว่าง — ย่อตัวอักษรเหลือ {scale:.0%}"
    return EditResult(True, label, kind, scale, msg)
