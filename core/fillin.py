"""พิมพ์ลงช่องว่างของแบบฟอร์มที่ไม่ใช่ฟอร์ม PDF (จุดไข่ปลา ….. / ขีดล่าง ____ / วงเล็บเว้นว่างใต้ลายเซ็น)
และคัดลอก-วางข้อความบนหน้า.

- ช่องว่าง = ตัวอักษรจุด/ขีดที่เรียงติดกันในข้อความจริงของหน้า ไม่ต้องสร้างช่องฟอร์มลงไฟล์: พิมพ์แล้วเป็นข้อความปกติ
  วางเหนือจุดเล็กน้อย ฟอนต์/ขนาดตามคำที่อยู่หน้าช่อง ยาวเกินช่อง = ย่อตัวอักษร (ไม่ต่ำกว่า LEAST)
- ช่องที่พิมพ์แล้วแก้/ย้าย/ลบได้เหมือนข้อความอื่น (textedit แยกข้อความบนจุดเป็นย่อหน้าของตัวเอง)
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path

import pymupdf

from . import textbox as TB
from .fontstyle import variant
from .textedit import dot_runs, shown_font

MIME = "application/x-pdfthai-pagetext"
LEAST = 0.6                    # ย่อตัวอักษรให้พอดีช่องได้ถึงกี่เท่าของขนาดเดิม
LIFT = 0.12                    # ยกข้อความเหนือจุดกี่เท่าของขนาด (ไม่ให้จุดขีดทับตัวหนังสือ)
EDGE = 6.0                          # pt ที่เว้นจากขอบขวาของกระดาษ
_SIGN = re.compile(r"\([ \u00a0]{8,}\)")
_PAGE_NO = re.compile(r"[\s\u00a0]*[0-9๐-๙]{1,4}[\s\u00a0]*")


@dataclass
class Blank:
    rect: pymupdf.Rect         # พื้นที่ที่คลิกได้
    base: float                # เส้นฐานของจุด
    size: float
    look: tuple                # รูปแบบของคำที่อยู่หน้าช่อง (ฟอนต์, หนา, เอียง, ขนาด, สี)
    name: str = ""             # คำที่อยู่หน้าช่อง ("อายุ") ใช้บอกผู้ใช้
    middle: bool = False       # ในวงเล็บใต้ลายเซ็น: ข้อความอยู่กลางช่อง
    value: object = None       # ย่อหน้าที่พิมพ์ไว้บนช่องนี้แล้ว
    owner: object = None       # ย่อหน้าที่จุดเป็นส่วนหนึ่งของมัน
    edge: float = math.inf     # ขอบขวาของกระดาษ: ข้อความห้ามเลย (เลยแล้วหายไปจากกระดาษ)
    # ช่องสี่เหลี่ยม/วงกลม (core/cells.py)
    shape: str = ""            # "box" | "ring" ("" = จุดไข่ปลา/ขีดล่าง/วงเล็บ)
    inside: object = None      # พื้นที่ในช่องที่วางตัวอักษรได้ (ไม่รวมเส้น)
    table: bool = False        # ช่องของตาราง (มีช่องบน/ล่างต่อกัน)
    line: object = None        # บรรทัดที่ช่องนี้เป็นตัวอักษรตัวหนึ่งของมัน (None = ช่องที่วาดเป็นเส้น)
    said: str = ""             # ข้อความที่พิมพ์ไว้ในช่องแล้ว
    on: list = field(default_factory=list, compare=False, repr=False)       # บรรทัดของข้อความนั้น
    mates: list = field(default_factory=list, compare=False, repr=False)    # ช่องทั้งแถว (เลขชุดเดียวกัน) เรียงซ้ายไปขวา รวมตัวเอง
    nth: int = 0               # ช่องที่เท่าไรของแถว

    def holds(self, x: float, y: float) -> bool:
        """คลิกตรงนี้ = ช่องนี้. ช่องที่วาดเป็นเส้น: บนเส้นขอบเองไม่นับ (คลิกเส้น = เลือกกรอบ)."""
        r = self.rect
        if self.shape:
            p = 0.0 if self.line is not None else min(2.0, 0.15 * min(r.width, r.height))
            return r.x0 + p <= x <= r.x1 - p and r.y0 + p <= y <= r.y1 - p
        return r.x0 - 1 <= x <= r.x1 + 1 and r.y0 <= y <= r.y1


def on_line(spots: list, x: float, y: float, near: float) -> bool:
    """ชี้ที่เส้นขอบของช่อง □ ○ ที่วาดเป็นเส้น (ไม่ใช่ตาราง) ห่างไม่เกิน near pt."""
    for b in spots:
        if not b.shape or b.table or b.line is not None or b.holds(x, y):
            continue
        r = b.rect
        if b.shape == "ring":
            if abs(math.hypot(x - (r.x0 + r.x1) / 2, y - (r.y0 + r.y1) / 2) - (r.width + r.height) / 4) <= near:
                return True
        elif r.x0 - near <= x <= r.x1 + near and r.y0 - near <= y <= r.y1 + near:
            return True
    return False


def blanks(paras: list, edge: float = math.inf) -> list[Blank]:
    """ช่องว่างให้เติมทั้งหน้า เรียงตามการอ่าน (บนลงล่าง ซ้ายไปขวา)."""
    out = []
    rows = [(p, ln) for p in paras for ln in p.lines]
    for p, ln in rows:
        t = ln.lead + ln.text
        if ln.ocr or len(ln.at) != len(t) or len(ln.wide) != len(t):
            continue
        spots = [(a, z, False) for a, z in dot_runs(ln)] + [(m.start() + 1, m.end() - 1, True) for m in _SIGN.finditer(t)]
        for a, z, middle in sorted(spots):
            x0, x1 = ln.at[a], ln.at[z - 1] + ln.wide[z - 1]
            if x1 - x0 < ln.size * 1.1 or (not middle and _leads_to_page(rows, ln, t[:a], t[z:], x1)):
                continue
            k = a - 1
            while k > 0 and t[k].isspace():
                k -= 1
            look = ln.styles[k if k >= 0 else a] or ln.styles[a]
            b = Blank(pymupdf.Rect(x0, ln.ink.y0, x1, ln.ink.y1 + ln.size * 0.1), ln.origin.y, ln.size, look, _name(t[:a]), middle, owner=p, edge=edge)
            b.value = next((q for q, v in rows if v is not ln and _covers(v, b)), None)
            out.append(b)
    return order(out)


def turned(paras: list, back: pymupdf.Matrix) -> list[Blank]:
    """ช่องว่างบนหน้าที่หมุนไว้ (upright_paras) ในพิกัดก่อนหมุน: ใช้ชี้/วาดกรอบเท่านั้น จะพิมพ์ต้องปรับหน้าให้ตรงก่อน."""
    mine = {id(p.real): p for p in paras}
    return [replace(b, rect=(b.rect * back).normalize(), owner=mine[id(b.owner)], value=b.value and mine[id(b.value)])
            for b in blanks([p.real for p in paras])]


def _name(before: str) -> str:
    """คำที่อยู่หน้าช่อง: ตัวหนังสือชุดสุดท้ายก่อนจุด."""
    got = [w for w in (w.strip(":：*“\"") for w in re.findall(r"[^.…_․‥\s\u00a0()]+", before)) if w]
    return got[-1][-24:] if got else ""


def _covers(v, b: Blank) -> bool:
    both = v.ink & b.rect
    return both.width > 2 and both.height > min(v.size, b.size) * 0.3 and bool(re.search(r"[^\s\u00a0.…_․‥]", v.text))


def _leads_to_page(rows: list, ln, before: str, after: str, x1: float) -> bool:
    """จุดนำสายตาในสารบัญ ('บทที่ 1 ......... 12') ไม่ใช่ช่องให้เติม."""
    if not re.search(r"\w", before):
        return False
    if after:
        return bool(_PAGE_NO.fullmatch(after))
    return any(v is not ln and abs(v.origin.y - ln.origin.y) < ln.size * 0.3 and -1 < v.bbox.x0 - x1 < ln.size * 3 and not v.filled
               and _PAGE_NO.fullmatch(v.text) for _p, v in rows)


def at(spots: list, x: float, y: float) -> Blank | None:
    return next((b for b in spots if b.shape and b.holds(x, y)), None) or next((b for b in spots if b.holds(x, y)), None)


def order(spots: list) -> list:
    """เรียงตามการอ่าน: บนลงล่าง แล้วซ้ายไปขวา. จุดไข่ปลากับช่อง □ ในบรรทัดเดียวกันมีเส้นฐานไม่เท่ากันพอดี จึงจัดเป็นบรรทัดก่อน."""
    out, row = [], []
    for b in sorted(spots, key=lambda b: b.base):
        if row and b.base - row[0].base > 5:
            out += sorted(row, key=lambda q: q.rect.x0); row = []
        row.append(b)
    return out + sorted(row, key=lambda q: q.rect.x0)


# ---------------------------------------------------------------- หน้าตาของข้อความ
_ARABIC = {"thsarabunit": "thsarabunpsk", "thniramitit": "thniramitas"}        # ฟอนต์ IT๙ วาดเลข 0-9 เป็นเลขไทย -> ตัวเดียวกันที่เลขเป็น 0-9


def style_like(look: tuple, spare: TB.TBStyle, whole: bool = False) -> TB.TBStyle:
    """รูปแบบเดียวกับข้อความบนหน้า. ไม่มีฟอนต์นั้นในเครื่อง = ฟอนต์ของ spare ขนาดเท่าเดิม.
    whole = เหมือนทุกอย่าง (คัดลอกข้อความ). ช่องว่าง: ป้ายตัวหนาไม่ได้แปลว่าคำตอบต้องหนา และพิมพ์ 0-9 ต้องเห็น 0-9."""
    from . import fontdb
    font, bold, italic, size, color = look
    name, path = spare.font_name, spare.font_path
    key = fontdb.norm(shown_font(font))
    plain = re.sub(r"(bold|italic|oblique|regular|psmt|mt)+$", "", key)
    if not whole:
        plain = key = _ARABIC.get(plain.removesuffix("9"), plain)
    idx = _files()
    for k in dict.fromkeys(k for k in (plain, plain + "regular", plain + "mt", plain + "psmt", key) if k):
        p = idx.get(k)
        if p and Path(p).suffix.lower() in (".ttf", ".otf"):
            name, path = fontdb.database().get(p, {}).get("name", Path(p).stem.replace("-", " ")).replace(" Regular", ""), p
            break
    return TB.plain(TB.TBStyle(font_name=name, font_path=path, size=round(size * 4) / 4, color=tuple(color) if whole else spare.color,
                               bold=bool(bold) and whole, italic=bool(italic) and whole))


def _files() -> dict:
    from .textedit import _system_fonts
    return _system_fonts()


def width(text: str, st: TB.TBStyle) -> float:
    font = pymupdf.Font(fontfile=variant(st.base_font(), st.bold, st.italic))
    return font.text_length(text, fontsize=st.size)


def seat(b: Blank, st: TB.TBStyle, text: str) -> tuple[TB.TBStyle, pymupdf.Rect, bool]:
    """(รูปแบบที่ย่อให้พอดีช่องแล้ว, กรอบกล่องพิมพ์, ยังยาวเกินช่องไหม). เส้นฐานอยู่เหนือจุดเสมอไม่ว่าขนาดไหน."""
    gap = 0.0 if b.middle else min(st.size * 0.4, b.rect.width * 0.08)
    room, w = b.rect.width - gap - 1, width(text, st) if text else 0.0
    if w > room:
        size = max(st.size * LEAST, math.floor(st.size * room / w * 4) / 4)
        paper = b.edge - EDGE - (b.rect.x0 + gap)
        if w * size / st.size > paper > 0:                   # เลยขอบกระดาษ = ตัวหนังสือหาย: ย่อต่อจนอยู่บนกระดาษครบ
            size = st.size * paper / w
        w, st = w * size / st.size, replace(st, size=size)
    pad = TB.inner(st)
    x = max(b.rect.x0, (b.rect.x0 + b.rect.x1 - w) / 2) if b.middle else b.rect.x0 + gap
    y = b.base - b.size * LIFT - TB.first_baseline(st) - pad
    return st, pymupdf.Rect(x - pad, y, x + max(w, 1) + pad, y + st.size * TB.LINE_H + 2 * pad), w > room + 0.5


# ---------------------------------------------------------------- คัดลอก-วาง
def packed(para, spare: TB.TBStyle, where: tuple) -> bytes:
    """ข้อความ + รูปแบบ + ที่เดิม สำหรับวางบนหน้า (ข้ามไฟล์/ข้ามหน้าต่างได้). where = (ไฟล์, หน้า)."""
    text, styles = para.text_styles()
    looks = Counter(k for k, c in zip(styles, text) if k and not c.isspace())
    f = para.first
    st = style_like(looks.most_common(1)[0][0] if looks else (f.font, f.bold, f.italic, f.size, f.color), spare, whole=True)
    under = Counter(u for u, c in zip(para.underlines(), text) if not c.isspace())
    if under:
        st = replace(st, under=under.most_common(1)[0][0])
    r = para.frame if para.kept else para.bbox
    # ย่อหน้าที่ตัดบรรทัดเอง: วางแล้วต้องกว้างเท่าเดิม; ที่เหลือวางเป็นบรรทัดตามเดิม
    return json.dumps({"text": text, "style": st.to_json(), "w": r.width if para.kept or " " in para.breaks or "" in para.breaks else 0,
                       "rect": list(r), "doc": where[0], "page": where[1]}, ensure_ascii=False).encode("utf-8")
