"""เลือกข้อความบนหน้า (เคอร์เซอร์ตัว I แบบ Acrobat) และเลือกตามพื้นที่สี่เหลี่ยม.

ตัวอักษรเรียงตามลำดับการอ่าน: ลากจากจุดหนึ่งไปอีกจุด = เลือกทุกตัวอักษรระหว่างนั้น (ข้ามบรรทัดได้)
สระบน/ล่าง/วรรณยุกต์ไม่ถูกแยกออกจากพยัญชนะ
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import pymupdf

from .thaitext import FLAGS_TEXT, normalize_thai

# สระบน-ล่าง วรรณยุกต์ การันต์ (ห้ามตัดแยกจากตัวหน้า)
_MARKS = set(chr(c) for c in [0x0E31, *range(0x0E34, 0x0E3B), *range(0x0E47, 0x0E4F)])


@dataclass
class TLine:
    rect: pymupdf.Rect
    start: int     # ตัวแรกใน chars
    end: int       # หลังตัวสุดท้าย
    block: int


@dataclass
class PageText:
    """กรอบตัวอักษร/บรรทัดเป็นพิกัดตามที่ตาเห็น; จุด/กรอบที่รับเข้าและคืนออกเป็นพิกัดก่อนหมุนเหมือนของอื่นบนหน้า."""
    chars: list = field(default_factory=list)    # [(ตัวอักษร, Rect, เลขบรรทัด)]
    lines: list = field(default_factory=list)    # [TLine]
    m: pymupdf.Matrix = field(default_factory=lambda: pymupdf.Matrix(1, 1))      # ก่อนหมุน -> ตามที่ตาเห็น

    def __bool__(self):
        return bool(self.chars)


def page_text(page: pymupdf.Page) -> PageText:
    m = pymupdf.Matrix(page.rotation_matrix)
    pt, spin, see = PageText(m=m), pymupdf.Matrix(m.a, m.b, m.c, m.d, 0, 0), lambda r: (pymupdf.Rect(r) * m).normalize()
    blocks = page.get_text("rawdict", flags=FLAGS_TEXT, sort=True).get("blocks", [])
    if page.rotation:                     # หน้าที่หมุนไว้: เรียงบนลงล่างตามที่ตาเห็น
        blocks.sort(key=lambda b: (see(b["bbox"]).y1, see(b["bbox"]).x0))
    for bi, b in enumerate(blocks):
        for ln in b.get("lines", []):
            d = pymupdf.Point(ln["dir"]) * spin
            if abs(d.y) > 0.2 or d.x < 0 and page.rotation:      # ตาเห็นเป็นแนวตั้ง/กลับหัว: ข้าม
                continue
            start = len(pt.chars)
            lr = see(ln["bbox"])
            for sp in ln["spans"]:
                for ch in sp["chars"]:
                    r = see(ch["bbox"])
                    r.y0, r.y1 = lr.y0, lr.y1
                    pt.chars.append((ch["c"], r, len(pt.lines)))
            if len(pt.chars) > start:
                pt.lines.append(TLine(lr, start, len(pt.chars), bi))
    return pt


def _snap(pt: PageText, i: int) -> int:
    """ไม่ให้จุดตัดอยู่หน้าสระบน/วรรณยุกต์ (ตัดแล้วพยัญชนะจะแยกจากสระ)."""
    while 0 < i < len(pt.chars) and pt.chars[i][0] in _MARKS and pt.chars[i][2] == pt.chars[i - 1][2]:
        i += 1
    return i


def _rect_dist(r: pymupdf.Rect, p: pymupdf.Point) -> tuple[float, float]:
    dx = max(r.x0 - p.x, 0, p.x - r.x1)
    dy = max(r.y0 - p.y, 0, p.y - r.y1)
    return dx, dy


def caret_at(pt: PageText, p: pymupdf.Point) -> int | None:
    """ตำแหน่งเคอร์เซอร์ (ก่อนตัวที่ i) ที่ใกล้จุด p ที่สุด."""
    if not pt.lines:
        return None
    p = pymupdf.Point(p) * pt.m

    def dist(ln):
        dx, dy = _rect_dist(ln.rect, p)
        # ห่างแนวตั้งสำคัญกว่าแนวนอน; บรรทัดทับกัน (พิมพ์ทับเส้นจุดในแบบฟอร์ม): อันที่ชี้ตรงกลางตัวหนังสือ แล้วอันที่สั้นกว่า
        return math.hypot(dx * 0.5, dy), max(0.0, abs(p.y - (ln.rect.y0 + ln.rect.y1) / 2) - ln.rect.height * 0.3), ln.rect.width
    best = min(pt.lines, key=dist)
    for k in range(best.start, best.end):
        r = pt.chars[k][1]
        if p.x < (r.x0 + r.x1) / 2:
            return _snap(pt, k)
    return best.end


def on_text(pt: PageText, p: pymupdf.Point, pad: float = 2) -> bool:
    p = pymupdf.Point(p) * pt.m
    return any(pymupdf.Rect(ln.rect.x0 - pad, ln.rect.y0 - pad, ln.rect.x1 + pad, ln.rect.y1 + pad).contains(p)
               for ln in pt.lines)


def range_sel(pt: PageText, a: int, b: int) -> list[int]:
    lo, hi = sorted((a, b))
    return list(range(lo, hi))


def area_sel(pt: PageText, rect: pymupdf.Rect) -> list[int]:
    """ตัวอักษรที่จุดกึ่งกลางอยู่ในกรอบ."""
    out, rect = [], (pymupdf.Rect(rect) * pt.m).normalize()
    for i, (_c, r, _l) in enumerate(pt.chars):
        if rect.contains(pymupdf.Point((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2)):
            out.append(i)
    # สระ/วรรณยุกต์ที่ติดกับตัวที่เลือก: เลือกด้วย
    s = set(out)
    for i in list(out):
        j = i + 1
        while j < len(pt.chars) and pt.chars[j][0] in _MARKS and pt.chars[j][2] == pt.chars[i][2]:
            s.add(j); j += 1
    return sorted(s)


def word_sel(pt: PageText, p: pymupdf.Point) -> list[int]:
    """ดับเบิลคลิก = เลือกคำ (ภาษาไทยตัดคำด้วยพจนานุกรม)."""
    i = caret_at(pt, p)
    if i is None:
        return []
    i = min(i, len(pt.chars) - 1)
    ln = pt.lines[pt.chars[i][2]]
    text = "".join(c for c, _r, _l in pt.chars[ln.start:ln.end])
    try:
        from .thaitext import tokenize
        toks = tokenize(text)
    except Exception:
        toks = text.split(" ")
    pos = ln.start
    for t in toks:
        if pos <= i < pos + len(t):
            return [] if not t.strip() else list(range(pos, pos + len(t)))
        pos += len(t)
    return [i]


def line_rects(pt: PageText, idx: list[int]) -> list[pymupdf.Rect]:
    """กรอบแถบต่อบรรทัดของตัวที่เลือก (ใช้วาดแถบเลือก/ทำไฮไลต์ ขีดฆ่า ขีดเส้นใต้)."""
    by: dict[int, pymupdf.Rect] = {}
    for i in idx:
        c, r, l = pt.chars[i]
        by[l] = by[l] | r if l in by else pymupdf.Rect(r)
    # ตัดช่องว่างหัว-ท้ายบรรทัดออก
    out = []
    for l, r in by.items():
        ks = [i for i in idx if pt.chars[i][2] == l and pt.chars[i][0].strip()]
        if not ks:
            continue
        rr = pymupdf.Rect(pt.chars[ks[0]][1])
        for k in ks[1:]:
            rr |= pt.chars[k][1]
        out.append((rr * ~pt.m).normalize())
    return out


def reading_quad(r: pymupdf.Rect, page: pymupdf.Page, to=(1, 0)) -> pymupdf.Quad:
    """มุมของแถบข้อความเรียงตามทิศที่อ่าน (to = ทิศตามที่ตาเห็น): เส้นใต้/ขีดฆ่าบนหน้าที่หมุนไว้จึงอยู่ใต้/กลางตัวอักษร."""
    m = page.rotation_matrix
    d = pymupdf.Point(to) * ~pymupdf.Matrix(m.a, m.b, m.c, m.d, 0, 0)
    r = pymupdf.Rect(r)
    tl, tr, bl, br = r.tl, r.tr, r.bl, r.br
    return pymupdf.Quad(*((tl, tr, bl, br) if d.x > 0.7 else (br, bl, tr, tl) if d.x < -0.7
                          else (tr, br, tl, bl) if d.y > 0 else (bl, tl, br, tr)))


def sel_text(pt: PageText, idx: list[int]) -> str:
    """ข้อความที่เลือก: บรรทัดเดียวกัน (เช่นช่องตาราง) คั่นด้วยช่องว่าง, ขึ้นบรรทัดใหม่ตามเอกสาร."""
    parts: list[tuple[int, str]] = []
    for i in idx:
        c, _r, l = pt.chars[i]
        if parts and parts[-1][0] == l:
            parts[-1] = (l, parts[-1][1] + c)
        else:
            parts.append((l, c))
    out, prev = "", None
    for l, s in parts:
        s = s.strip()
        if not s:
            continue
        if prev is not None:
            a, b = pt.lines[prev].rect, pt.lines[l].rect
            same_row = min(a.y1, b.y1) - max(a.y0, b.y0) > 0.5 * min(a.height, b.height)
            out += " " if same_row else "\n"
        out += s
        prev = l
    return normalize_thai(out)
