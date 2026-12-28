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
import itertools
import re
import statistics
from bisect import bisect_left
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from . import fontstyle, reflow, widefont
from .heavy import adding, aside
from .layers import apart, erase_apart, flat, prune, strips, waist
from .linecut import cut, lies_in
from .pagetree import content_only, erase_rects, field_boxes, insert_pages, shift_marks
from .paths import app_dir
from .thaitext import FLAGS_TEXT, _parse_cmap, html_escape, insert_text_box, join_lines, normal_index, normalize_thai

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
    block: int = -1
    lead: str = ""          # ช่องว่างนำหน้า (ย่อหน้าบรรทัดแรก) — origin.x คือจุดเริ่มของช่องว่างนี้
    styles: list = field(default_factory=list)   # รูปแบบตัวอักษรทีละตัวของ lead+text: (ฟอนต์, หนา, เอียง, ขนาด, สี)
    trail: bool = False     # มีช่องว่างท้ายบรรทัด (ภาษาไทย: เว้นวรรคก่อนขึ้นบรรทัดใหม่)
    cell: bool = False      # ช่องตาราง (มีข้อความอื่นในแถวเดียวกัน) — ไม่รวมกับแถวบน
    lim_l: float = 0.0      # ขอบซ้าย/ขวาที่ห้ามล้ำ (เส้นตาราง/ข้อความข้างเคียง) 0 = ไม่มี
    lim_r: float = 0.0
    xs: list = field(default_factory=list)       # กึ่งกลางแนวนอนของแต่ละตัว (คู่กับ styles)
    under: list = field(default_factory=list)    # ขีดเส้นใต้ทีละตัว 0/1/2 (คู่กับ styles) — [] = ไม่มี
    under_rules: list = field(default_factory=list)   # เส้นใต้ที่วาดอยู่ในหน้า [(กรอบ, หนา, สี, (y, x0, x1))]
    ocr: bool = False       # ข้อความ OCR ที่มองไม่เห็นวางทับภาพสแกน (หน้าตาจริงอยู่ในภาพ)
    at: list = field(default_factory=list)       # จุดเริ่ม (x) ของแต่ละตัว (คู่กับ styles)
    wide: list = field(default_factory=list)     # ความกว้างของตัวอักษรแต่ละตัว ไม่รวมระยะห่างที่ไฟล์เพิ่ม/ลด (คู่กับ styles)
    blanks: list = field(default_factory=list)   # กรอบของช่องว่างล้วนที่เป็นชิ้นแยก (คนละฟอนต์) — ลบไปพร้อมบรรทัด ไม่งั้นย่อหน้าเข้าไปเรื่อยๆ ทุกครั้งที่แก้
    ys: list = field(default_factory=list)       # เส้นฐานของแต่ละตัว (คู่กับ styles): ตัวยก หรือข้อความอื่นที่จ่อชิดในแถวเดียวกันแต่คนละเส้นฐาน
    marks: list = field(default_factory=list)    # จุดวางของวรรณยุกต์/สระกว้าง 0 ที่พ้นกรอบบรรทัด (ท้ายบรรทัด: ใหญ่ อยู่ สิทธิ์) — ลบตามกรอบไม่โดน
    filled: bool = False    # พิมพ์ทับจุดไข่ปลา/ขีดล่างของแบบฟอร์ม (คำตอบในช่อง) — เป็นย่อหน้าของตัวเองเสมอ

    @property
    def ink(self) -> pymupdf.Rect:
        """ที่ที่ตาเห็นว่าเป็นตัวหนังสือ. กรอบ (bbox) ของฟอนต์ไทยสูงจนล้ำบรรทัดข้างเคียง ใช้ตัดสินว่าทับกันหรือชี้อันไหนไม่ได้."""
        return pymupdf.Rect(self.bbox.x0, self.origin.y - self.size * 0.75, self.bbox.x1, self.origin.y + self.size * 0.25)


_DOTS = re.compile(r"[.…_․‥](?:[ \u00a0]{0,2}[.…_․‥])+")
_DOT_N = {"…": 3, "_": 2, "‥": 2}


def dot_runs(ln: LineInfo) -> list[tuple[int, int]]:
    """ช่วงของจุดไข่ปลา/ขีดล่างที่เว้นไว้ให้เติม ในบรรทัดนี้: [(เริ่ม, จบ)] ของ lead + text."""
    return [m.span() for m in _DOTS.finditer(ln.lead + ln.text) if sum(_DOT_N.get(c, 1) for c in m.group() if not c.isspace()) >= 8]


def _mark_filled(lines: list[LineInfo]) -> None:
    """ข้อความที่วางทับจุดไข่ปลา = คำตอบในช่อง ไม่รวมเป็นย่อหน้าเดียวกับคำตอบของช่องบน/ล่าง. lines เรียงตามเส้นฐานแล้ว."""
    from .cells import boxes_in
    ys = [ln.origin.y for ln in lines]
    for ln in lines:
        for r in boxes_in(ln):                  # □ ○ ที่เป็นตัวอักษร: เครื่องหมายในช่องติ๊กที่เรียงลงมาไม่ใช่ย่อหน้าเดียวกัน
            for o in lines[bisect_left(ys, r.y0 - 2):bisect_left(ys, r.y1 + 2)]:
                if o is not ln and r.contains(((o.ink.x0 + o.ink.x1) / 2, (o.ink.y0 + o.ink.y1) / 2)) and o.ink.width <= r.width * 1.3:
                    o.filled = True
        runs = dot_runs(ln) if not ln.ocr and len(ln.at) == len(ln.wide) == len(ln.lead) + len(ln.text) else ()
        for a, z in runs:
            x0, x1 = ln.at[a], ln.at[z - 1] + ln.wide[z - 1]
            for o in lines[bisect_left(ys, ln.origin.y - ln.size):bisect_left(ys, ln.origin.y + ln.size)]:
                both = o.ink & pymupdf.Rect(x0, ln.ink.y0, x1, ln.ink.y1) if o is not ln else pymupdf.Rect()
                if both.width > 2 and both.height > min(o.size, ln.size) * 0.3:
                    o.filled = True


@dataclass
class EditResult:
    ok: bool
    font_label: str = ""
    font_kind: str = ""      # "embedded" | "system" | "fallback"
    scale: float = 1.0
    message: str = ""


def paint_over(page: pymupdf.Page, rect, color) -> None:
    """ทาสีพื้นกระดาษทับตัวอักษรในภาพสแกน. วาดกรอบเดียวกันสองครั้งในคำสั่งเดียว: มองเห็นเหมือนครั้งเดียว
    แต่จำได้ว่าเป็นรอยทาของเรา ไม่ใช่กล่อง/ช่องตารางที่แบ่งย่อหน้า."""
    sh = page.new_shape()
    sh.draw_rect(rect); sh.draw_rect(rect)
    sh.finish(color=None, fill=color)
    sh.commit(overlay=True)


def _painted(d: dict) -> bool:
    """เส้น/กล่องจาก get_drawings() ชิ้นนี้เป็นรอยทาของ paint_over()."""
    it = d.get("items") or []
    return d.get("type") == "f" and len(it) == 2 and it[0][0] == it[1][0] == "re" and tuple(it[0][1]) == tuple(it[1][1])


class _Rules(tuple):
    """(แนวนอน, แนวตั้ง) + thin = เส้นแนวนอนบางที่อาจเป็นเส้นใต้: [(กรอบ, หนา, สี, (y, x0, x1))]."""
    thin: list = []
    rings: list = []           # วงกลม/วงรีเล็กที่วาดเป็นเส้น ข้างในว่าง: [(กรอบ, ความหนาเส้น)]
    dark: list = []            # กล่องเล็กสีทึบ (โลโก้ ปุ่ม หัวข้อ): ไม่ใช่ช่องให้พิมพ์


def _is_shape(items: list) -> bool:
    """รูปทึบที่ไม่ใช่สี่เหลี่ยม = ตัวอักษรที่ถูกแปลงเป็นลายเส้น (Print to PDF) หรือภาพวาด: ขอบของมันไม่ใช่เส้นตาราง."""
    return any(it[0] == "c" for it in items) or sum(it[0] == "l" for it in items) > 4


def _drawn(page: pymupdf.Page) -> list[dict]:
    """get_drawings() ที่ไม่แปลงลายเส้นของตัวอักษรทีละเส้น (หน้าเดียวมีได้เป็นแสน): รูปทึบเล็กๆ ได้ whole = True และเหลือ
    แค่สี่เหลี่ยมใน items."""
    out = page.get_cdrawings()
    for d in out:
        r, items = pymupdf.Rect(d["rect"]), d["items"]
        d["rect"], d["shape"] = r, d["type"] == "f" and _is_shape(items)
        d["whole"] = len(items) > 400 or d["shape"] and min(r.width, r.height) <= 30
        if d["shape"] and d["whole"]:
            items = [it for it in items if it[0] in ("re", "qu")]
        d["items"] = [("re", pymupdf.Rect(it[1]).normalize(), it[2]) if it[0] == "re" else ("qu", pymupdf.Quad(it[1])) if it[0] == "qu"
                      else (it[0], *map(pymupdf.Point, it[1:])) for it in items]
    return out


def _page_rules(page: pymupdf.Page, drawn: list | None = None) -> tuple[list, list]:
    """เส้นตาราง/ขอบกล่อง: (แนวนอน [(y, x0, x1)], แนวตั้ง [(x, y0, y1)]) — อ่านทีละเส้นใน path (ตารางทั้งตารางมักเป็น path เดียว)."""
    hr, vr, thin, rings, dark = [], [], [], [], []
    try:
        with content_only(page):       # กรอบ/เส้นของคอมเมนต์ไม่ใช่เส้นตาราง
            drawings = _drawn(page) if drawn is None else drawn
    except Exception:
        return _Rules((hr, vr))

    def add_rect(r, box_v=True):
        if r.width >= 4 and r.height <= 2.5:
            hr.append(((r.y0 + r.y1) / 2, r.x0, r.x1))
            w = max(r.height, 0.0 if fill_only else float(d.get("width") or 0))
            thin.append((pymupdf.Rect(r), w, tuple((d.get("fill") if fill_only else d.get("color")) or (0, 0, 0)), hr[-1]))
        elif r.height >= 4 and r.width <= 2.5:
            vr.append(((r.x0 + r.x1) / 2, r.y0, r.y1))
        elif r.width >= 4 and r.height >= 4:
            hr.extend([(r.y0, r.x0, r.x1), (r.y1, r.x0, r.x1)])
            if box_v:
                vr.extend([(r.x0, r.y0, r.y1), (r.x1, r.y0, r.y1)])

    for d in drawings:
        fill_only = d.get("type") == "f"
        if fill_only and all(c >= 0.95 for c in (d.get("fill") or (0, 0, 0))):
            continue     # พื้นขาว (เช่น ทาลบตัวอักษรในภาพสแกน) มองไม่เห็น = ไม่ใช่เส้นตาราง
        if _painted(d):
            continue     # รอยทาทับของเราบนกระดาษสี
        box_v = not fill_only      # กล่องสีทึบ: ใช้แค่ขอบบน-ล่างแบ่งย่อหน้า ไม่ใช่เส้นแบ่งคอลัมน์
        items, shape = d["items"], d["shape"]
        if d.get("fill") and sum(d["fill"]) < 1.8 and 5 <= min(d["rect"].width, d["rect"].height) <= 60:
            dark.append(d["rect"])
        if not fill_only and 2 <= len(items) <= 12 and all(it[0] == "c" for it in items) and max(d["rect"].width, d["rect"].height) <= 42 \
                and all(c >= 0.9 for c in (d.get("fill") or (1,))):
            rings.append((pymupdf.Rect(d["rect"]), float(d.get("width") or 1)))
            continue
        if not items and not shape:
            add_rect(pymupdf.Rect(d["rect"]), box_v)
            continue
        for it in items:
            if it[0] == "l":
                if shape:
                    continue
                a, b = it[1], it[2]
                add_rect(pymupdf.Rect(min(a.x, b.x), min(a.y, b.y), max(a.x, b.x), max(a.y, b.y)), box_v)
            elif it[0] == "re":
                add_rect(pymupdf.Rect(it[1]), box_v)
            elif it[0] == "qu":
                add_rect(it[1].rect, box_v)
    out = _Rules((hr, vr)); out.thin, out.rings, out.dark = thin, rings, dark
    return out


def _mark_underlines(lines: list[LineInfo], rules) -> None:
    """เส้นบางที่อยู่ใต้ตัวอักษรพอดี (กว้างไม่เกินข้อความ ชิดเส้นฐาน) = ขีดเส้นใต้ ไม่ใช่เส้นตาราง."""
    vr = rules[1]
    for r, w, col, key in getattr(rules, "thin", []):
        y, x0, x1 = key
        for L in lines:
            s = L.size
            if L.ocr or not (0.02 * s <= y - L.origin.y <= 0.38 * s) or w > 0.13 * s + 0.4 or x1 - x0 < 0.3 * s:
                continue
            if x0 < L.bbox.x0 - 2 or x1 > L.bbox.x1 + 2:
                continue
            if any(min(abs(vx - x0), abs(vx - x1)) < 1 and a - 1 <= y <= b + 1 for vx, a, b in vr):
                continue                    # ต่อกับเส้นตั้ง = เส้นตาราง
            L.under_rules.append((r, w, col, key))
            if len(L.under) != len(L.styles):
                L.under = [0] * len(L.styles)
            for i, x in enumerate(L.xs[:len(L.under)]):
                if x0 - 0.5 <= x <= x1 + 0.5:
                    L.under[i] = min(2, L.under[i] + 1)
            break


def _rule_between(vr, x_a: float, x_b: float, y: float, size: float) -> bool:
    """มีเส้นตั้งคั่น. เส้นที่สั้นกว่าตัวอักษร = ตัว I / l ที่เป็นลายเส้น ไม่ใช่เส้นแบ่งช่อง."""
    return any(x_a - 0.5 <= x <= x_b + 0.5 and y0 - 1 <= y <= y1 + 1 and y1 - y0 >= 0.95 * size for x, y0, y1 in vr)


def _cell_segments(spans: list, vr: list) -> list[list]:
    """แบ่งบรรทัดเป็นช่องตาราง: ตัดที่เส้นแนวตั้งของตาราง หรือช่องว่างกว้างเกิน 2 เท่าขนาดตัวอักษร (ไม่มีช่องว่างคั่น)."""
    chars = [(si, c) for si, sp in enumerate(spans) for c in sp.get("chars", [])]
    if not chars:
        return [spans]
    cuts, run_x1, prev, base = [], None, None, None
    for i, (si, c) in enumerate(chars):
        if not c["c"].strip():
            continue
        if c["bbox"][2] - c["bbox"][0] > 0.05:           # คนละเส้นฐานทั้งที่ขนาดเท่ากัน (ไม่ใช่ตัวยก): ข้อความอื่นที่ลากมาวางข้างๆ
            y, z = c["origin"][1], spans[si]["size"]
            if base and abs(y - base[0]) > z * 0.35 and abs(z - base[1]) < z * 0.1:
                cuts.append((prev, i)); run_x1 = None
            elif run_x1 is not None and c["bbox"][0] < run_x1 - z * 0.3 and not (chars[prev][1]["c"] == c["c"] and abs(chars[prev][1]["origin"][0] - c["origin"][0]) < z * 0.15):
                cuts.append((prev, i)); run_x1 = None    # ถอยหลังมาทับตัวก่อนหน้า: ข้อความอื่นที่วางเกยท้าย (ไม่ใช่ตัวเดิมเขียนซ้ำให้ดูหนา)
            base = y, z
        if run_x1 is not None:
            size = spans[si]["size"]
            x0 = c["bbox"][0]
            y = c["origin"][1] - size * 0.3
            spaced = any(not chars[k][1]["c"].strip() for k in range(prev + 1, i))
            gap = x0 - run_x1     # เส้นตารางพาดผ่านกลางคำ (ข้อความล้นช่อง) = ไม่ตัด
            if (gap > size * 0.15 and _rule_between(vr, run_x1, x0, y, size)) or (gap > size * 2.0 and not spaced):
                cuts.append((prev, i))
                run_x1 = None
        prev = i
        run_x1 = max(run_x1 if run_x1 is not None else -1e9, c["bbox"][2])
    if not cuts:
        return [spans]
    bounds, start = [], 0
    for end_prev, nxt in cuts:
        bounds.append((start, end_prev + 1)); start = nxt
    bounds.append((start, len(chars)))
    segs = []
    for a, b in bounds:
        seg = []
        for si, c in chars[a:b]:
            if not seg or seg[-1]["_si"] != si:
                sp = spans[si]
                seg.append({"_si": si, "font": sp["font"], "flags": sp["flags"], "size": sp["size"],
                            "color": sp["color"], "origin": c["origin"], "chars": [], "text": "",
                            "bbox": pymupdf.Rect(c["bbox"])})
            seg[-1]["chars"].append(c); seg[-1]["text"] += c["c"]; seg[-1]["bbox"] |= pymupdf.Rect(c["bbox"])
        segs.append(seg)
    return segs


def lines_on_page(page: pymupdf.Page, rules=None) -> list[LineInfo]:
    out = []
    rules = rules if rules is not None else _page_rules(page)
    _hr, vr = rules
    with content_only(page):           # ข้อความในกล่องคอมเมนต์/ช่องฟอร์มแก้ที่กล่อง/ช่อง ไม่ใช่เนื้อหน้า
        d = page.get_text("rawdict", flags=FLAGS_TEXT)
        try:
            trace = page.get_texttrace()
        except Exception:
            trace = []
    hidden = [tuple(t["bbox"]) for t in trace if t.get("type") == 3]
    for bi, b in enumerate(d["blocks"]):
        for ln in b.get("lines", []):
            if abs(ln["dir"][1]) > 0.01:
                continue
            all_spans = [dict(sp, text="".join(c["c"] for c in sp["chars"])) for sp in ln["spans"]]
            if not any(sp["text"].strip() for sp in all_spans):
                continue
            segs = _cell_segments(all_spans, vr)
            for seg in segs:
                spans = [s for s in seg if s["text"].strip()]
                if not spans:
                    continue
                main = max(spans, key=lambda s: len(s["text"].strip()))
                full, st, xs, at, wide, ys = "", [], [], [], [], []
                for sp in seg:
                    t = normalize_text(sp["text"])
                    c = sp["color"]
                    key = (_base_font_name(sp["font"]), bool(sp["flags"] & 16) or "bold" in sp["font"].lower(),
                           bool(sp["flags"] & 2) or "italic" in sp["font"].lower(), round(sp["size"], 2),
                           ((c >> 16 & 255) / 255, (c >> 8 & 255) / 255, (c & 255) / 255))
                    full += t
                    st += [key] * len(t)
                    order = normal_index(sp["text"])
                    xs += [(sp["chars"][q]["bbox"][0] + sp["chars"][q]["bbox"][2]) / 2 for q in order]
                    at += [sp["chars"][q]["origin"][0] for q in order]
                    ys += [sp["chars"][q]["origin"][1] for q in order]
                    wide += [sp["chars"][q]["bbox"][2] - sp["chars"][q]["bbox"][0] for q in order]
                raw = full.rstrip()
                text = raw.strip()
                lead = re.sub(r"\s", "\u00a0", raw[:len(raw) - len(raw.lstrip())])  # ย่อหน้าด้วยช่องว่าง
                st, xs, at, wide = st[:len(raw)], xs[:len(raw)], at[:len(raw)], wide[:len(raw)]
                c = main["color"]
                if len(segs) == 1:
                    bbox = pymupdf.Rect(ln["bbox"])
                else:
                    bbox = pymupdf.Rect(seg[0]["bbox"])
                    for sp in seg[1:]:
                        bbox |= sp["bbox"]
                # ช่องว่างท้ายบรรทัดไม่นับ: เส้นให้เติมในแบบฟอร์ม ("ชื่อ ______") ทำด้วยช่องว่างยาวๆ เคยถูกมองว่าเต็มบรรทัดแล้วรวมกับบรรทัดล่าง
                bbox.x1 = min(bbox.x1, max(c["bbox"][2] for sp in spans for c in sp["chars"] if c["c"].strip()))
                out.append(LineInfo(
                    page_no=page.number, bbox=bbox, text=text,
                    font=_base_font_name(main["font"]), size=main["size"],
                    color=((c >> 16 & 255) / 255, (c >> 8 & 255) / 255, (c & 255) / 255),
                    origin=pymupdf.Point(seg[0]["origin"][0] if lead else spans[0]["origin"][0], spans[0]["origin"][1]),
                    bold=bool(main["flags"] & 16) or "bold" in main["font"].lower(),
                    italic=bool(main["flags"] & 2) or "italic" in main["font"].lower(),
                    span_bboxes=[pymupdf.Rect(s["bbox"]) for s in spans], block=bi, lead=lead, styles=st, xs=xs, at=at, wide=wide, ys=ys[:len(raw)],
                    trail=full != full.rstrip(),
                    blanks=[pymupdf.Rect(s["bbox"]) for s in seg if s["text"] and not s["text"].strip()],
                ))
    _mark_cells(out, vr, field_boxes(page))
    for L in out if hidden else ():
        mids = [((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2) for r in L.span_bboxes]
        L.ocr = any(x0 <= x < x1 and y0 <= y < y1 for x, y in mids for x0, y0, x1, y1 in hidden)
    _mark_underlines(out, rules)
    _loose_marks(out, trace)
    return out


def _loose_marks(lines: list[LineInfo], trace: list) -> None:
    """วรรณยุกต์/สระกว้าง 0 ที่ฟอนต์วางเลยขอบขวาของบรรทัด หรือยกขึ้นสูง: จำจุดวางไว้ ไม่งั้นลบ/ย้ายบรรทัดแล้วค้างอยู่ที่เดิม."""
    rows = sorted(lines, key=lambda l: l.origin.y)
    ys = [l.origin.y for l in rows]
    for t in trace:
        for _code, _gid, (x, y), box in t["chars"]:
            if box[2] - box[0] > 0.01:
                continue
            for l in itertools.islice(rows, bisect_left(ys, y - t["size"] * 0.25), None):       # เส้นฐานแรกที่อยู่ใต้ (หรือตรง) จุดวาง
                if l.origin.y - y > l.size * 0.9:
                    break
                if l.bbox.x0 - 0.2 <= x <= l.bbox.x1 + l.size * 0.25:
                    if x > l.bbox.x1 - 0.1 or l.origin.y - y > l.size * 0.3:
                        l.marks.append((x, min(y, l.origin.y)))
                    break


def _mark_cells(lines: list[LineInfo], vr: list, fields: list = ()) -> None:
    """ช่องตาราง = มีข้อความอื่นในแถวเดียวกัน (คั่นด้วยเส้นตาราง/ช่องว่างกว้าง) • ขอบซ้าย-ขวาที่ห้ามล้ำ = ข้อความข้างเคียง/เส้นแนวตั้ง."""
    for L in lines:
        y = L.origin.y - L.size * 0.3
        lim_l, lim_r = -1e9, 1e9
        for x, y0, y1 in vr:
            if y0 - 1 <= y <= y1 + 1:
                if x >= L.bbox.x1 - 0.5:
                    lim_r = min(lim_r, x)
                elif x <= L.bbox.x0 + 0.5:
                    lim_l = max(lim_l, x)
        for o in lines:
            if o is L or abs(o.origin.y - L.origin.y) > max(L.size, o.size) * 0.35:
                continue
            if o.bbox.x0 >= L.bbox.x1 - 0.5:
                gap = o.bbox.x0 - L.bbox.x1
                lim_r = min(lim_r, o.bbox.x0)
            elif o.bbox.x1 <= L.bbox.x0 + 0.5:
                gap = L.bbox.x0 - o.bbox.x1
                lim_l = max(lim_l, o.bbox.x1)
            else:
                continue
            if gap >= L.size * 0.8 or _rule_between(vr, min(L.bbox.x1, o.bbox.x1), max(L.bbox.x0, o.bbox.x0), y, L.size):
                L.cell = True
        for r, filled in fields:                   # ป้ายข้างช่องฟอร์ม: ยาวขึ้นได้แค่ถึงช่อง ไม่มุดใต้ช่อง
            if r.y0 <= y <= r.y1 and (r.x0 >= L.bbox.x1 - 0.5 or r.x1 <= L.bbox.x0 + 0.5):
                lim_l, lim_r = (lim_l, min(lim_r, r.x0)) if r.x0 >= L.bbox.x1 - 0.5 else (max(lim_l, r.x1), lim_r)
                L.cell = L.cell or filled
        L.lim_l = lim_l if lim_l > -1e9 else 0.0
        L.lim_r = lim_r if lim_r < 1e9 else 0.0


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
def _system_fonts() -> dict[str, str]:
    """ชื่อฟอนต์ (normalize) -> ไฟล์ ในเครื่อง."""
    from . import fontdb
    idx = dict(fontdb.by_name())
    for f in (app_dir() / "fonts").glob("*.ttf"):   # ฟอนต์ที่มากับโปรแกรม (Sarabun) นับเป็นฟอนต์ในเครื่อง
        idx.setdefault(fontdb.norm(f.stem), str(f))
    return idx


def _chars_used_with_font(doc: pymupdf.Document, font: str) -> set[str]:
    """ตัวอักษรที่ไฟล์ใช้กับฟอนต์นี้จริง = ตัวที่มีรูปอักษรฝังอยู่แน่นอน."""
    used: set[str] = set()
    for page in doc:
        for b in page.get_text("dict", flags=FLAGS_TEXT)["blocks"]:
            for ln in b.get("lines", []):
                for s in ln["spans"]:
                    if _base_font_name(s["font"]) == font:
                        used.update(normalize_text(s["text"]))
    return used


def _glyph_ids(page, font: str) -> dict[int, int]:
    """รหัสตัวอักษร -> เลขรูปอักษรที่หน้านี้ใช้จริงกับฟอนต์นี้ (ไฟล์ที่ตัดฟอนต์มักไม่เก็บตารางรหัสไว้ในฟอนต์)."""
    return {c[0]: c[1] for t in page.get_texttrace() if _base_font_name(t["font"]) == font for c in t["chars"]}


def _symbols(doc, x: int) -> list[tuple[int, int]]:
    """(รหัส, เลขรูปอักษร) ของสัญลักษณ์ (U+E000–F8FF) ตามที่ไฟล์จดไว้กับฟอนต์นี้."""
    t, v = doc.xref_get_key(x, "ToUnicode")
    if t != "xref" or doc.xref_get_key(x, "Encoding")[1] != "/Identity-H":
        return []
    sub = re.search(r"(\d+) \d+ R", doc.xref_get_key(x, "DescendantFonts")[1])
    if sub and doc.xref_get_key(int(sub[1]), "CIDToGIDMap")[0] == "xref":       # เลขในหน้าไม่ใช่เลขรูปอักษร
        return []
    return [(ord(u), g) for g, u in _parse_cmap(doc.xref_stream(int(v.split()[0]))).items() if len(u) == 1 and "\ue000" <= u <= "\uf8ff"]


def _inner_name(doc, x: int) -> str:
    """ชื่อของฟอนต์ชั้นใน (Type0 -> DescendantFonts): MuPDF รายงานชื่อนี้กับข้อความ ซึ่งไม่ตรงกับชื่อชั้นนอกได้."""
    sub = re.search(r"(\d+) \d+ R", doc.xref_get_key(x, "DescendantFonts")[1])
    name = doc.xref_get_key(int(sub[1]), "BaseFont")[1] if sub else ""
    return _base_font_name(re.sub(r"#([0-9A-Fa-f]{2})", lambda m: chr(int(m[1], 16)), name.lstrip("/")))


def _full_name(doc, page, font: str) -> str:
    """MuPDF ตัดชื่อฟอนต์ที่ 31 ตัวอักษร ("ABCDEF+TimesNewRomanPS-BoldItal"): หาชื่อเต็มจากรายการฟอนต์ของหน้า."""
    if len(font) >= 24:
        for f in page.get_fonts(full=True):
            for n in (_base_font_name(f[3]), _inner_name(doc, f[0])):
                if len(n) > len(font) and n.startswith(font):
                    return n
    return font


def shown_font(name: str) -> str:
    """ชื่อฟอนต์ที่ผู้ใช้อ่านได้: Word เขียน "TH SarabunIT๙" เป็น UTF-8 แต่ MuPDF อ่านทีละไบต์ได้ "TH SarabunITà¹"."""
    try:
        s = name.encode("latin-1").decode("utf-8", "ignore")
    except UnicodeError:
        return name
    return s if _THAI.search(s) else name


def _embedded_font(doc, page, font: str) -> tuple[bytes, str] | None:
    font = _full_name(doc, page, font); plain = lambda n: re.sub(r"regular$", "", _norm(n))

    def named(pg) -> list[tuple[int, str]]:
        fonts = [(f[0], f[1], _base_font_name(f[3])) for f in pg.get_fonts(full=True) if f[1] not in ("n/a", "")]
        # ชื่อในไฟล์กับชื่อที่อ่านได้ต่างกันได้ ("Cordia New Regular" = "CordiaNew", ชั้นใน "ABC-Roman" ของชั้นนอก "ABC Regular")
        return [f[:2] for f in fonts if f[2] == font] or [f[:2] for f in fonts if plain(f[2]) == plain(font)] or [f[:2] for f in fonts if _inner_name(doc, f[0]) == font]
    got: dict[bytes, str] = {}
    marks: dict[tuple, None] = {}
    here = named(page)
    for x, ext in dict.fromkeys(here + [f for pg in doc for f in named(pg)] if here else ()):      # ชุดของหน้านี้ก่อน แล้วชุดในหน้าอื่น (ตัวอักษรที่หน้านี้ไม่ได้ฝัง)
        try:
            _n, ext2, _t, buf = doc.extract_font(x)
        except Exception:
            continue
        if buf and len(got) < 12:
            got.setdefault(buf, ext2 or ext)
            marks.update(dict.fromkeys(_symbols(doc, x)))
    if not got:
        return None
    first = next(iter(got.items()))
    ttf = tuple(b for b, e in got.items() if e == "ttf")
    if first[1] != "ttf":
        return first
    mine = {doc.extract_font(x)[3] for x, _e in here}
    return fontstyle.whole(ttf, tuple(marks)) or fontstyle.whole(tuple(b for b in ttf if b in mine)) or fontstyle.whole(ttf[:1]), "ttf"


_DRAWN: dict = {}


def _drawable(font_bytes: bytes, chars) -> bool:
    """ฟอนต์ที่ฝังมีเส้นของตัวอักษรเหล่านี้จริง (ฟอนต์ที่ถูกตัดย่ออาจเหลือรหัสแต่รูปว่าง)."""
    k = hash(font_bytes)
    if k not in _DRAWN:
        try:
            import io
            from fontTools.ttLib import TTFont
            f = TTFont(io.BytesIO(font_bytes), lazy=True)
            _DRAWN[k] = (f.getBestCmap() or {}, f["glyf"], {})
        except Exception:
            _DRAWN[k] = None
    if _DRAWN[k] is None:
        return False
    cmap, glyf, seen = _DRAWN[k]
    for c in chars:
        if c not in seen:
            g = cmap.get(ord(c))
            seen[c] = bool(g) and g in glyf.keys() and glyf[g].numberOfContours != 0
        if not seen[c]:
            return False
    return True


_BASE14 = {"helvetica": "helv", "arial": "helv", "calibri": "helv", "segoe": "helv", "tahoma": "helv",
           "verdana": "helv", "liberationsans": "helv", "arimo": "helv",
           "times": "tiro", "liberationserif": "tiro", "tinos": "tiro", "cambria": "tiro", "georgia": "tiro",
           "garamond": "tiro", "bookantiqua": "tiro", "courier": "cour", "consolas": "cour", "cousine": "cour"}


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


def _has_all(fontfile_or_buf, need) -> bool:
    try:
        f = pymupdf.Font(fontbuffer=fontfile_or_buf) if isinstance(fontfile_or_buf, bytes) \
            else (pymupdf.Font(fontfile_or_buf[7:]) if fontfile_or_buf.startswith("base14:") else pymupdf.Font(fontfile=fontfile_or_buf))
        return all(f.has_glyph(ord(c)) for c in need)
    except Exception:
        return False


_THAI_MARKS = re.compile(r"[\u0e31\u0e34-\u0e3a\u0e47-\u0e4e]")
_LAYOUT_CACHE: dict = {}


def _can_shape_thai(font_bytes: bytes) -> bool:
    """ฟอนต์มีตารางจัดวางวรรณยุกต์ (GSUB/GPOS) ไหม — ฟอนต์ที่ถูกตัดตารางทิ้ง (เช่นจาก Print to PDF)
    ถ้าใช้พิมพ์ไทยใหม่ วรรณยุกต์จะซ้อนทับสระบน."""
    key = hashlib.md5(font_bytes).hexdigest()
    if key not in _LAYOUT_CACHE:
        try:
            import io as _io
            from fontTools.ttLib import TTFont
            tags = set(TTFont(_io.BytesIO(font_bytes), lazy=True).reader.keys())
            _LAYOUT_CACHE[key] = bool(tags & {"GSUB", "GPOS"})
        except Exception:
            _LAYOUT_CACHE[key] = True
    return _LAYOUT_CACHE[key]


def choose_font(doc, page, line: LineInfo, text: str, pre=None) -> tuple[bytes, str, str, str]:
    """คืนค่า (font bytes, ext, ป้ายชื่อ, ชนิด). pre = (ฟอนต์ฝัง, ตัวอักษรที่ใช้) ที่หาไว้แล้ว.
    ลำดับ: ฟอนต์ที่ฝังในไฟล์ -> ฟอนต์ชื่อเดียวกันในเครื่อง -> ฟอนต์ในเครื่องที่ความกว้างตรงกัน
           -> ฟอนต์มาตรฐาน PDF ที่ใกล้เคียง -> Sarabun (สำรอง)."""
    from . import fontdb
    need = set(text) - {" ", "\n", "\u00a0"}
    emb = pre[0] if pre else _embedded_font(doc, page, line.font)
    used = (pre[1] if pre else _chars_used_with_font(doc, line.font)) if emb else set()
    thai_marks = bool(_THAI_MARKS.search(text))
    if emb and (need <= used or _drawable(emb[0], need - used)) and _has_all(emb[0], need) and (not thai_marks or _can_shape_thai(emb[0])):
        return emb[0], emb[1], f"{shown_font(line.font)} (ฟอนต์เดิมในไฟล์)", "embedded"
    sysf = _system_fonts()
    base = _norm(_full_name(doc, page, line.font))
    style_free = re.sub(r"(bold|italic|regular|oblique|mt|psmt)+$", "", base)
    cands = [base]
    if line.bold:
        cands += [style_free + "bold", style_free + "boldmt", style_free + "bolditalic" if line.italic else ""]
    elif line.italic:
        cands += [style_free + "italic"]
    cands += [style_free, style_free + "regular", style_free + "mt"]
    for c in cands:
        path = sysf.get(c)
        if path and emb and (also := fontdb.twins(path)):
            path = fontdb.closest([path, *also], emb[0], _glyph_ids(page, line.font))
        if path and _has_all(path, need):
            return Path(path).read_bytes(), Path(path).suffix[1:], \
                f"{Path(path).name} (ฟอนต์ในโปรแกรม)" if fontdb.is_bundled(path) else f"{Path(path).name} (ฟอนต์ในเครื่อง)", "system"
    if any("\uf000" <= c <= "\uf0ff" for c in need):          # Wingdings/Symbol ที่ไม่ได้ฝัง: ใช้ของเครื่อง
        for c in cands:
            data = fontstyle.whole((Path(sysf[c]).read_bytes(),)) if c in sysf else None
            if data and _has_all(data, need):
                return data, "ttf", f"{Path(sysf[c]).name} (ฟอนต์ในเครื่อง)", "system"
    known = any(c in sysf for c in cands if c)      # รู้แล้วว่าเป็นฟอนต์ไหน แค่ไม่มีตัวอักษรที่พิมพ์เพิ่ม -> ไม่ต้องเดาฟอนต์อื่น
    if emb and used and not known:  # ชื่อไม่ตรง/ถูกลบ: ระบุจากความกว้างตัวอักษร
        hit = fontdb.identify(emb[0], used, line.italic, line.bold)
        if hit and hit[2] < 0.004 and _has_all(hit[0], need):
            if hit[0].startswith("base14:"):
                return pymupdf.Font(hit[0][7:]).buffer, "otf", f"{hit[1]} — ความกว้างตรงกับฟอนต์เดิม", "system"
            return Path(hit[0]).read_bytes(), Path(hit[0]).suffix[1:], \
                f"{hit[1]} (ฟอนต์ในโปรแกรม — ความกว้างตรงกับ {shown_font(line.font)})" if fontdb.is_bundled(hit[0]) else f"{hit[1]} (ฟอนต์ในเครื่อง — ความกว้างตรงกับ {shown_font(line.font)})", "system"
    if not _THAI.search(text):
        b14 = _base14(line)
        if b14:
            return pymupdf.Font(b14).buffer, "otf", f"{pymupdf.Font(b14).name} (แทน {shown_font(line.font)} — ไม่มีในเครื่อง)", "substitute"
    fb = app_dir() / "fonts" / ("Sarabun-Bold.ttf" if line.bold else "Sarabun-Regular.ttf")
    return fb.read_bytes(), "ttf", f"Sarabun{' Bold' if line.bold else ''} (แทน {shown_font(line.font)} — ไม่มีในเครื่อง)", "fallback"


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


def _room_right(page, line: LineInfo, lines: list | None = None) -> float:
    """ขอบขวาที่วางได้โดยไม่ทับข้อความอื่นในแนวเดียวกัน."""
    limit = page.rect.x1 - 18
    mid = (line.bbox.y0 + line.bbox.y1) / 2
    for other in lines_on_page(page) if lines is None else lines:
        if other.bbox == line.bbox:
            continue
        if other.bbox.y0 < mid < other.bbox.y1 and other.bbox.x0 >= line.bbox.x1 - 1:
            limit = min(limit, other.bbox.x0 - 2)
    if line.lim_r:
        limit = min(limit, line.lim_r - 1.5)
    return max(limit, line.bbox.x1)


def _erase(page, lines: list[LineInfo]) -> None:
    """ลบตัวอักษรของบรรทัดที่ระบุ — แถบแคบรอบ baseline (ไม่โดนบรรทัดข้างเคียง/เส้นตาราง/รูป)."""
    # ข้อความล่องหนของ OCR: ลบทั้งกรอบ (ภาพไม่ถูกแตะ)
    if not lines:
        return
    rects = strips(lines)
    wipe = lambda pg: erase_rects(pg, rects, images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
    with aside(page):                    # หน้าที่มีลายเส้นเป็นแสน: ทำเฉพาะท่อนที่มีข้อความ
        parts = apart(page, lines)
        erase_apart(page, parts, wipe) if parts else wipe(page)      # มีข้อความอื่นทับอยู่: ลบเฉพาะชั้นของเรา
        prune(page)
    # เส้นใต้ไปกับข้อความ (ลบเฉพาะเส้นที่อยู่ในกรอบทั้งเส้น — เส้นตารางไม่โดน)
    erase_rects(page, [r + (-w - 0.3, -w - 0.3, w + 0.3, w + 0.3) for ln in lines for r, w, *_ in ln.under_rules],
                images=pymupdf.PDF_REDACT_IMAGE_NONE, text=pymupdf.PDF_REDACT_TEXT_NONE,
                graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED)


def _place(page, x: float, baseline: float, text: str, font_bytes, ext, size, color, room) -> bool:
    """วางข้อความ 1 บรรทัดให้ baseline ตรงตำแหน่งที่กำหนดพอดี."""
    base, ox, _w = _layout(text, font_bytes, ext, size, color, room)
    x0, top = x - ox, baseline - base
    rect = pymupdf.Rect(x0, top, x0 + room + ox + 5, top + size * 4)
    spare, _ = _insert(page, rect, text, font_bytes, ext, size, color)
    return spare >= 0


# ------------------------------------------------------------------ ย่อหน้า (กลุ่มข้อความ)
@dataclass
class Paragraph:
    page_no: int
    lines: list[LineInfo]
    breaks: list[str]          # ระหว่างบรรทัด: " " = ตัดบรรทัดอัตโนมัติ, "\n" = ขึ้นบรรทัดใหม่จริง, "" = หั่นกลางคำ (กรอบแคบกว่าคำ)
    justified: bool = False    # จัดชิดขอบสองด้าน
    col_right: float = 0.0     # ขอบขวาของคอลัมน์ (ใช้ตัดบรรทัด)
    align: str = "left"        # บรรทัดเดียว: left | right | center (ข้อความยาวขึ้น/สั้นลงยังชิดตำแหน่งเดิม)
    margins: tuple = (0.0, 0.0)  # ขอบซ้าย-ขวาของเนื้อหาในหน้า
    cover: list = field(default_factory=list)   # ข้อความ OCR: (กรอบ, สีพื้น)|None ของแต่ละบรรทัด ทาทับตัวอักษรเดิมในภาพก่อนวางข้อความใหม่
    kept: object = None        # กรอบที่ผู้ใช้ลากขนาดเองไว้ (boxsize.Kept) — None = กรอบพอดีข้อความ

    @property
    def bbox(self) -> pymupdf.Rect:
        r = pymupdf.Rect(self.lines[0].bbox)
        for l in self.lines[1:]:
            r |= l.bbox
        return r

    @property
    def box(self) -> tuple | None:
        """(ซ้าย, บน, ขวา, ขอบล่างที่ผู้ใช้ลากไว้ | 0) ของกรอบที่ผู้ใช้ลากขนาดเอง."""
        return self.kept.box if self.kept else None

    @property
    def frame(self) -> pymupdf.Rect:
        """กรอบที่เห็นบนจอ: พอดีข้อความ หรือขนาดที่ผู้ใช้ลากไว้ (ข้อความล้น = ยืดลงตามข้อความ)."""
        b = self.box
        return pymupdf.Rect(b[0], b[1], b[2], max(b[3], self.bbox.y1)) if b else self.bbox

    def text_styles(self) -> tuple[str, list]:
        """ข้อความทั้งย่อหน้า + รูปแบบตัวอักษรทีละตัว (ตรงกันทุกตำแหน่ง)."""
        return self.joined()[:2]

    def rule_look(self) -> dict:
        """เส้นใต้ในไฟล์: จำนวนเส้น -> ([ระยะจากเส้นฐาน], ความหนา) เป็นเท่าของขนาดตัวอักษร — บรรทัดที่วางใหม่ต้องหน้าตาเหมือนบรรทัดข้างๆ."""
        got: dict = {}
        for l in self.lines:
            for n in {1, 2} & set(l.under):
                ys = sorted({round((key[0] - l.origin.y) / l.size, 3) for _r, _w, _c, key in l.under_rules})
                ys = [y for i, y in enumerate(ys) if not i or y - ys[i - 1] > 0.02]
                if len(ys) == n and n not in got:
                    got[n] = ys, max(w for _r, w, _c, _k in l.under_rules) / l.size
        return got

    def underlines(self) -> list:
        """ขีดเส้นใต้ทีละตัว (0/1/2) คู่กับ text_styles()."""
        return [u or 0 for u in self.joined(lambda l: l.under, 0)[1]]

    def joined(self, get=lambda l: l.styles, empty=None) -> tuple[str, list, list]:
        """(ข้อความ, ค่าทีละตัว, ช่วง [เริ่ม, จบ) ของแต่ละบรรทัดในข้อความ)."""
        def st(l):
            v = get(l)
            s = v if len(v) == len(l.lead) + len(l.text) else []
            return s or [empty] * (len(l.lead) + len(l.text))
        f = self.lines[0]
        out, sty = f.lead + f.text, list(st(f))   # สำเนา: ห้ามแก้ styles ของบรรทัดแรก (เรียกซ้ำแล้วตัวหนาหาย)
        spans = [(0, len(out))]
        for prev_line, br, l in zip(self.lines, self.breaks, self.lines[1:]):
            ls = st(l)
            prev = sty[-1] if sty else None
            if br == "\n":
                out += "\n"; sty.append(prev)
                piece, ps = l.lead + l.text, ls
            else:
                piece, ps = l.text, ls[len(l.lead):]
                if br and piece and out and (self.kept or prev_line.trail or not (_THAI.match(out[-1]) and _THAI.match(piece[0]))):      # "" = คำเดียวกันที่ถูกหั่น, กรอบที่ลากไว้ = จำไว้ว่ามีช่องว่างจริง
                    out += " "; sty.append(prev)
            spans.append((len(out), len(out) + len(piece)))
            out += piece; sty += ps
        return out, sty, spans

    @property
    def text(self) -> str:
        return self.text_styles()[0]

    @property
    def first(self) -> LineInfo:
        return self.lines[0]


_BULLET = re.compile(r"^\s*([-–•●▪*]|\d{1,3}[.)]|[a-zA-Zก-ฮ][.)])(\s|$)")


def _separator(ln: LineInfo) -> bool:
    """บรรทัดเส้นคั่น เช่น '=====' หรือ '-----' (ไม่มีตัวอักษร/ตัวเลข)."""
    return not re.search(r"\w", ln.text)


def _tabbed(ln: LineInfo) -> bool:
    """บรรทัดที่มีช่องว่างใหญ่ระหว่างคำ (จัดคอลัมน์ด้วย tab เช่น 'TO : ลูกค้า') — ไม่รวมกับบรรทัดอื่น."""
    xs = sorted(ln.span_bboxes, key=lambda r: r.x0)
    return any(b.x0 - a.x1 > ln.size * 1.5 for a, b in zip(xs, xs[1:]))


def paragraphs_on_page(page: pymupdf.Page, page_rules=None) -> list[Paragraph]:
    page_rules = _page_rules(page) if page_rules is None else page_rules
    lines = sorted(lines_on_page(page, page_rules), key=lambda l: (round(l.origin.y, 1), l.origin.x))
    _mark_filled(sorted(lines, key=lambda l: l.origin.y))
    under = {u[3] for l in lines for u in l.under_rules}
    rules = [h for h in page_rules[0] if h not in under]      # เส้นใต้ข้อความไม่ใช่เส้นแบ่งย่อหน้า
    paras: list[Paragraph] = []

    def separated(a: LineInfo, b: LineInfo) -> bool:
        lo, hi = a.origin.y, b.origin.y - b.size * 0.6
        x0, x1 = min(a.bbox.x0, b.bbox.x0), max(a.bbox.x1, b.bbox.x1)
        return any(lo < y < hi and rx1 > x0 and rx0 < x1 for y, rx0, rx1 in rules)

    # หน้าผสม: ข้อความ OCR ในรูป (หัวจดหมาย ฯลฯ) ไม่เอามาปนกับข้อความจริงตอนหาขอบ/แนวจัดชิด
    pool = {k: [l for l in lines if l.ocr == k] for k in (False, True)}
    plain = {k: [l for l in v if not l.filled] for k, v in pool.items()}          # คำตอบในช่องแบบฟอร์มไม่ใช่ขอบคอลัมน์ (ยาวเลยขอบ = จุดตัดบรรทัดของแบบฟอร์มเปลี่ยน)
    edge_r = {k: max((l.bbox.x1 for l in v), default=page.rect.width) for k, v in plain.items()}
    edge_l = {k: min((l.bbox.x0 for l in v), default=0) for k, v in plain.items()}

    pics = [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()] if pool[True] and pool[False] else []

    def same_kind(a: LineInfo, b: LineInfo) -> bool:
        """OCR กับข้อความจริงไม่รวมกัน ยกเว้นบรรทัดที่เคยแก้ในภาพสแกน (ทั้งคู่อยู่ในรูปเดียวกัน) -> ยังเป็นย่อหน้าเดิม."""
        mid = lambda l: pymupdf.Point((l.bbox.x0 + l.bbox.x1) / 2, (l.bbox.y0 + l.bbox.y1) / 2)
        return a.ocr == b.ocr or any(r.contains(mid(a)) and r.contains(mid(b)) for r in pics)

    def same_style(a: LineInfo, b: LineInfo) -> bool:
        if a.bold == b.bold and a.font == b.font or a.ocr != b.ocr:
            return True
        # บรรทัดที่มีตัวหนาปนกลางประโยค (เช่น ชื่อบริษัทตัวหนายาวเกินครึ่งบรรทัด): ถ้าบรรทัดบนยาวจนตัดคำลงมา
        # และใช้ฟอนต์ตระกูลเดียวกัน = ย่อหน้าเดียวกัน (ไม่งั้นแก้แล้วบรรทัดล่างไม่ถูกดันลง ข้อความทับกัน)
        sa, sb = {k[:2] for k in a.styles if k}, {k[:2] for k in b.styles if k}
        mixed = len({k[1] for k in sa}) > 1 or len({k[1] for k in sb}) > 1
        return (mixed and bool({k[0] for k in sa} & {k[0] for k in sb})
                and a.bbox.x1 >= edge_r[a.ocr] - a.size * 2.5)

    for ln in lines:
        target = None
        if not _tabbed(ln) and not ln.cell and not ln.filled:     # ช่องตาราง: แก้เฉพาะช่องนั้น ไม่รวมกับแถวบน
            for p in paras:
                a = p.lines[-1]
                dy = ln.origin.y - a.origin.y
                left = min(l.origin.x for l in p.lines)
                indent_ok = (len(p.lines) == 1 and 0 < a.origin.x - ln.origin.x <= a.size * 8
                             and a.bbox.x1 > ln.bbox.x0 + (a.bbox.x1 - a.bbox.x0) * 0.5)  # ย่อหน้าบรรทัดแรก
                if (same_kind(a, ln) and not a.filled and not _tabbed(a) and same_style(a, ln) and not _separator(a)
                        and not _separator(ln) and abs(a.size - ln.size) <= a.size * (0.12 if a.ocr == ln.ocr else 0.35)
                        and a.size * 0.8 <= dy <= a.size * 1.75
                        and (abs(ln.origin.x - left) <= a.size * 1.2 or indent_ok) and not separated(a, ln)):
                    target = p
                    break
        if target:
            target.lines.append(ln)
        else:
            paras.append(Paragraph(page.number, [ln], []))
    for p in paras:  # ตัดสินว่าแต่ละรอยต่อเป็นการตัดบรรทัดอัตโนมัติหรือขึ้นบรรทัดใหม่จริง
        lines = plain[p.first.ocr] + [l for l in p.lines if l.filled]
        page_left, page_right = edge_l[p.first.ocr], edge_r[p.first.ocr]
        left = min(l.bbox.x0 for l in p.lines)
        # ขอบขวาของคอลัมน์ = บรรทัดที่ยาวที่สุดในหน้าที่เริ่มในคอลัมน์เดียวกัน
        right = max([l.bbox.x1 for l in p.lines] +
                    [l.bbox.x1 for l in lines if left - 5 <= l.bbox.x0 <= max(x.bbox.x1 for x in p.lines)
                     and not _tabbed(l)])
        lims = [l.lim_r for l in p.lines if l.lim_r]
        if lims:     # ไม่ล้ำเส้นตาราง/ช่องถัดไป
            right = max(min(right, min(lims) - 1.5), max(l.bbox.x1 for l in p.lines))
        gw = right - left
        p.col_right = right
        if len(p.lines) == 1:
            ln0 = p.lines[0]
            row_right = max(l.bbox.x1 for l in lines if abs(l.origin.y - ln0.origin.y) < 1.5 and l.bbox.x0 >= ln0.bbox.x0 - 1)
            mid = (ln0.bbox.x0 + ln0.bbox.x1) / 2
            same_x0 = sum(1 for o in lines if o is not ln0 and abs(o.bbox.x0 - ln0.bbox.x0) < 0.8)
            if ((not ln0.cell or (row_right <= ln0.bbox.x1 + 1 and not same_x0))
                    and row_right >= page_right - 3 and ln0.bbox.x0 > page_left + (page_right - page_left) * 0.45):
                p.align = "right"
            elif abs(mid - page.rect.width / 2) < 3 and ln0.bbox.x0 > page_left + 20:
                p.align = "center"
            elif ln0.cell:     # ตัวเลขชิดขวาในคอลัมน์ตาราง: ขอบขวาตรงกับแถวอื่นมากกว่าขอบซ้าย
                same_r = sum(1 for o in lines if o is not ln0 and abs(o.bbox.x1 - ln0.bbox.x1) < 0.8)
                same_l = sum(1 for o in lines if o is not ln0 and abs(o.bbox.x0 - ln0.bbox.x0) < 0.8)
                if same_r >= 2 and same_r > same_l and re.fullmatch(r"[-+(]?[\d,]*\.?\d+\)?%?", ln0.text.replace(" ", "")):
                    p.align = "right"
        p.margins = (page_left, page_right)
        for a, b in zip(p.lines, p.lines[1:]):
            first_word = (b.text.split() or [""])[0]
            w_word = b.bbox.width * len(first_word) / max(len(b.text), 1)
            soft = (a.bbox.x1 + w_word + a.size * 0.3 > right - a.size * 0.5
                    and gw >= a.size * 20                 # กลุ่มแคบ (ป้ายชื่อ/ที่อยู่) = ขึ้นบรรทัดจริง
                    and a.bbox.width >= gw * 0.75
                    and not (b.ocr and re.match(r"\S{1,12}\s*:", b.text))   # หัวจดหมาย: 'TEL : …' = ขึ้นบรรทัดใหม่จริง
                    and not _BULLET.match(b.lead + b.text) and not b.lead)  # บรรทัดถัดไปขึ้นต้นด้วย - • 1.
            p.breaks.append(" " if soft else "\n")
    words = None
    for p in paras:
        if " " not in p.breaks:
            continue
        if words is None:
            with content_only(page):
                words = page.get_text("words", flags=FLAGS_TEXT)
        gaps = []
        for ln in p.lines:
            ws = sorted((w for w in words if ln.bbox.y0 - 1 <= (w[1] + w[3]) / 2 <= ln.bbox.y1 + 1
                         and w[0] >= ln.bbox.x0 - 1 and w[2] <= ln.bbox.x1 + 1), key=lambda w: w[0])
            g = [b[0] - a[2] for a, b in zip(ws, ws[1:])]
            gaps.append(sum(g) / len(g) / ln.size if g else None)
        soft = [g for g, br in zip(gaps, p.breaks) if br == " " and g is not None]
        tight = min((g for g in gaps if g is not None), default=None)
        soft_x1 = [l.bbox.x1 for l, br in zip(p.lines, p.breaks) if br == " "]
        if soft and tight is not None:
            med = sorted(soft)[len(soft) // 2]
            same_edge = len(soft_x1) >= 2 and max(soft_x1) - min(soft_x1) < 1.5
            p.justified = med > tight * 1.1 or same_edge
    return paras


def paragraph_at(page: pymupdf.Page, pt: pymupdf.Point) -> Paragraph | None:
    for p in paragraphs_on_page(page):
        for l in p.lines:
            r = l.bbox
            if pymupdf.Rect(r.x0 - 2, r.y0 - 2, r.x1 + 2, r.y1 + 2).contains(pt):
                return p
    return None


def block_lines(page: pymupdf.Page, line: LineInfo) -> list[LineInfo]:
    """บรรทัดทั้งหมดในย่อหน้าเดียวกับ line (เรียงบนลงล่าง)."""
    for p in paragraphs_on_page(page):
        if any(l.bbox == line.bbox for l in p.lines):
            return p.lines
    return [line]


def block_text(lines: list[LineInfo]) -> str:
    return join_lines([l.text for l in lines])


# ------------------------------------------------------------------ วางทั้งย่อหน้า
@dataclass
class BlockOptions:
    push: bool = True     # ข้อความยาวขึ้น -> ดันเนื้อหาด้านล่างลง
    fit: bool = False     # ย่อตัวอักษรให้พอดีที่ว่างเดิม (แทนการดัน)
    size_k: float = 1.0   # ผู้ใช้เปลี่ยนขนาดตัวอักษร: เท่าของขนาดเดิม (ระยะบรรทัดปรับตาม)
    box: tuple | None = None      # ผู้ใช้ลากขนาดกรอบ: (ซ้าย, บน, ขวา, ขอบล่างที่ตั้งเอง | 0) — None = ตามเดิม


@dataclass
class BlockResult:
    ok: bool
    lines: int = 0
    scale: float = 1.0
    pushed: float = 0.0          # ดันเนื้อหาด้านล่างลงกี่ pt (ติดลบ = ดึงกลับขึ้น)
    overlap: bool = False        # ทับเนื้อหาด้านล่าง
    beside: bool = False         # ทับข้อความด้านข้าง (ลากกรอบกว้างไปบนข้อความอื่น)
    still: bool = False          # ข้อความทุกบรรทัดอยู่ที่เดิม ไม่มีอะไรถูกเขียนลงหน้า
    off_page: float = 0.0        # ล้นขอบกระดาษกี่ pt
    font_label: str = ""
    font_kind: str = ""
    message: str = ""
    bottom: float = 0.0          # baseline+descent ของบรรทัดสุดท้าย (pt)
    push: tuple | None = None    # เนื้อหาที่ดันลงแล้ว: (จาก y, ถึง y, ระยะ)
    plan: reflow.Plan | None = None


_BASE_CACHE: dict = {}


def _baseline_offset(font_bytes, ext, size, color, lh) -> float:
    key = (hashlib.md5(font_bytes).hexdigest(), round(size, 2), round(lh, 2))
    if key not in _BASE_CACHE:
        tmp = pymupdf.open()
        p = tmp.new_page(width=400, height=size * 6 + lh * 3)
        _insert_lines(p, pymupdf.Rect(0, 0, 400, p.rect.height), ["Hg"], font_bytes, ext, size, color, lh)
        spans = [s for b in p.get_text("dict")["blocks"] for l in b.get("lines", []) for s in l["spans"]]
        _BASE_CACHE[key] = (spans[0]["origin"][1], spans[0]["origin"][0]) if spans else (size, 0.0)
    return _BASE_CACHE[key]


def _insert_lines(page, rect, lines, font_bytes, ext, size, color, lh):
    h = hashlib.md5(font_bytes).hexdigest()[:12]
    fname = f"f{h}.{ext if ext in ('ttf', 'otf', 'cff') else 'ttf'}"
    rgb = "#%02x%02x%02x" % tuple(int(c * 255) for c in color)
    css = (f"@font-face{{font-family:f{h};src:url({fname});}}"
           f"*{{font-family:f{h};font-size:{size:.2f}px;color:{rgb};white-space:pre;margin:0;padding:0;"
           f"line-height:{lh:.2f}px;}}body{{padding-top:{size:.2f}px;}}")
    return insert_text_box(page, rect, "<br>".join(html_escape(t) for t in lines), css, font_bytes, fname, scale_low=1)


def _edges(d: dict) -> list[pymupdf.Rect]:
    """ชิ้นของรูปวาด 1 ชุดที่ข้อความห้ามทับ: เส้นทีละเส้น (หลายเส้นอยู่ในชุดเดียวกันได้) และขอบล่างของกรอบ/พื้นสีที่ข้อความอยู่ข้างใน."""
    w = max(d.get("width") or 0, 0.2) / 2 if "s" in d["type"] else 0.1
    fat = lambda r: r + (-w, -w, w, w) if min(r.width, r.height) <= 0 else r        # เส้นแนวนอน/ตั้งสูง/กว้าง 0: ก็เป็นเนื้อหา
    if d["whole"]:                                       # ภาพวาด/แผนที่ หรือตัวอักษรที่เป็นลายเส้น
        return [fat(pymupdf.Rect(d["rect"]))]
    seen = "s" in d["type"] or min(d.get("fill") or (1,)) < 0.97                      # พื้นขาว: ไม่มีใครเห็นขอบ
    out = []
    for it in d["items"]:
        r = pymupdf.Rect(it[1]) if it[0] == "re" else it[1].rect if it[0] == "qu" else None
        if r is None:
            q = [pymupdf.Point(p) for p in it[1:]]
            r = pymupdf.Rect(min(p.x for p in q), min(p.y for p in q), max(p.x for p in q), max(p.y for p in q))
        elif seen and r.height >= 3:
            out.append(fat(pymupdf.Rect(r.x0, r.y1, r.x1, r.y1)))
        out.append(fat(r))
    return out


@dataclass
class OnPage:
    """ของที่อยู่บนหน้า (อ่านครั้งเดียวต่อการแก้หนึ่งครั้ง)."""
    items: list              # กรอบของเนื้อหาทุกชิ้นที่ข้อความห้ามทับ
    lines: list              # บรรทัดข้อความ
    rules: tuple             # เส้นตาราง/ขอบกล่อง (แนวนอน, แนวตั้ง)


def _content_items(page) -> OnPage:
    try:
        drawn = _drawn(page)
    except Exception:
        drawn = []
    marked = next(page.annots(), None) or next(page.widgets(), None)            # เส้นของคอมเมนต์ปนอยู่ใน drawn: ห้ามใช้เป็นเส้นตาราง
    rules = _page_rules(page, None if marked else drawn); lines = lines_on_page(page, rules)
    # ข้อความ: ขอบบน = หัวตัวอักษรที่เห็น (กรอบของฟอนต์ไทยสูงเลยขึ้นไปถึงบรรทัดบน: บรรทัดชิดใต้ย่อหน้าเคยไม่ถูกนับว่าอยู่ข้างล่าง)
    items = [pymupdf.Rect(l.bbox) if l.ocr else pymupdf.Rect(l.bbox.x0, max(l.bbox.y0, l.origin.y - l.size * 0.65), l.bbox.x1, l.bbox.y1) for l in lines]
    for d in drawn:
        if d["rect"].height < page.rect.height * 0.9:
            items += _edges(d)
    for info in page.get_image_info():
        items.append(pymupdf.Rect(info["bbox"]))
    for a in page.annots() or []:
        items.append(pymupdf.Rect(a.rect))
    for w in page.widgets() or []:
        items.append(pymupdf.Rect(w.rect))
    page_r = page.rect
    return OnPage([r for r in items if not r.is_empty and r.height < page_r.height * 0.9], lines, rules)  # ไม่นับพื้นหลังเต็มหน้า


def split_text(page, y_from: float, y_to: float) -> tuple[list, list]:
    """ข้อความทุกชิ้นบนหน้า -> (กรอบลบของชิ้นที่อยู่ในแถบ, ของชิ้นที่อยู่นอกแถบ). แถบลบบางมากกลางตัว ไม่โดนบรรทัดข้างเคียงแม้บรรทัดชิดกัน."""
    out = [], []
    with content_only(page):
        blocks = page.get_text("rawdict", flags=FLAGS_TEXT & ~pymupdf.TEXT_PRESERVE_IMAGES)["blocks"]
    for ln in (ln for b in blocks for ln in b.get("lines", ())):
        flat = abs(ln["dir"][1]) < 0.01
        base = [s["origin"][1] - s["size"] * 0.3 for s in ln["spans"] if s["chars"]]
        if not base:
            continue
        r = pymupdf.Rect(ln["bbox"])
        mid = max(base) if flat else (r.y0 + r.y1) / 2
        to = out[0] if y_from <= mid <= y_to else out[1]
        for s in ln["spans"]:
            for c in s["chars"] if not flat else []:             # ข้อความตะแคง: ทีละตัว
                b = pymupdf.Rect(c["bbox"]); to.append(b + (b.width * 0.3, b.height * 0.3, -b.width * 0.3, -b.height * 0.3))
            if flat and s["chars"]:
                x0, x1 = min(c["bbox"][0] for c in s["chars"]), max(c["bbox"][2] for c in s["chars"])
                a, b = waist(s["bbox"][1], s["bbox"][3])
                to.append(pymupdf.Rect(x0 - 0.05, a, x1 + 0.15, b))
    return out


def _shift_down(page, y_from: float, y_to: float, dy: float, photo=None) -> None:
    """ย้ายทุกอย่างในแถบ y_from..y_to ลงไป dy (ข้อความยังเป็นข้อความ ค้นหา/แก้ได้). photo = ภาพสแกนที่ข้อความนี้อยู่ข้างใน."""
    from .shove import shove
    from .textmove import lift
    if shove(page, y_from, y_to, dy, photo):
        shift_marks(page, y_from, y_to, dy)
        return
    # ทำในที่เดิมไม่ได้ (ลวดลายพื้น หน้ากากโปร่งใส): ตัดเป็นสำเนาแล้ววางที่ใหม่
    doc = page.parent
    band = pymupdf.Rect(page.rect.x0, y_from, page.rect.x1, y_to)
    # หัวตัวอักษร/วรรณยุกต์ที่ยื่นเลยขอบบนของแถบ (บรรทัดชิดกัน) โดนตัดตามแถบ: ยกบรรทัดนั้นทั้งบรรทัดแยกไปวาง
    tall = [l for l in lines_on_page(page) if not l.ocr and y_from <= l.origin.y - l.size * 0.3 <= y_to and l.origin.y - l.size * (1.2 if _THAI.search(l.text) else 0.8) < y_from]
    drop = lift(page, tall) if tall else None
    inside, outside = split_text(page, y_from, y_to)
    src = pymupdf.open()
    insert_pages(src, doc, from_page=page.number, to_page=page.number, annots=False, widgets=False)
    sp = src[0]  # สำเนาต้องเหลือเฉพาะแถบนี้ — กันข้อความนอกแถบค้างในไฟล์ (มองไม่เห็นแต่ค้นเจอ)
    how = dict(images=pymupdf.PDF_REDACT_IMAGE_PIXELS, graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
               text=pymupdf.PDF_REDACT_TEXT_NONE)
    only_text = dict(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
    erase_rects(sp, outside, **only_text)          # ข้อความแบ่งทีละบรรทัดตามเส้นฐาน ไม่ใช่ตามกรอบแถบ: บรรทัดที่ชิดขอบแถบเคยถูกลบทั้งสองฝั่ง
    erase_rects(page, inside, **only_text)
    erase_rects(sp, [r for r in (pymupdf.Rect(sp.rect.x0, sp.rect.y0 - 1, sp.rect.x1, y_from),
                                 pymupdf.Rect(sp.rect.x0, y_to, sp.rect.x1, sp.rect.y1 + 1)) if r.height > 0], **how)
    erase_rects(page, [band], **how)
    prune(sp); prune(page)
    src = pymupdf.open("pdf", flat(src.tobytes(garbage=3)))
    if lies_in(page, band):                   # MuPDF เผื่อความหนาเส้น 10 เท่า: เส้นตารางใกล้ขอบแถบไม่ถูกลบ กลายเป็นสองเส้น (เดิม + ที่ดันลง)
        cut(page, band, lines=True)
    page.show_pdf_page(band + (0, dy, 0, dy), src, 0, clip=band, keep_proportion=False)
    if drop:
        drop(0, dy)
    shift_marks(page, y_from, y_to, dy)       # คอมเมนต์ ลิงก์ ช่องฟอร์ม ตามข้อความของมันลงไป


_KIND_RANK = {"embedded": 0, "system": 1, "synth": 1, "user": 1, "part": 2, "mixed": 2, "substitute": 3, "fallback": 4}


def clean_text(text: str) -> str:
    text = "\n".join(l.rstrip() for l in text.strip("\n").split("\n"))
    return text if text.strip() else ""


def _clean_index(text: str) -> list[int]:
    """ตำแหน่งตัวอักษรที่ clean_text() เก็บไว้ (รูปแบบทีละตัวยังตรงกันหลังตัดช่องว่างท้ายบรรทัด)."""
    a, b = len(text) - len(text.lstrip("\n")), len(text.rstrip("\n"))
    keep, i = [], a
    for ln in text[a:b].split("\n"):
        keep += range(i, i + len(ln.rstrip()))
        i += len(ln) + 1
        keep.append(i - 1)
    return keep[:-1]


@dataclass
class StyledFonts:
    styles: list            # รูปแบบทีละตัวอักษรของข้อความใหม่
    fonts: dict             # รูปแบบ -> (ฟอนต์, ext, ป้าย, ชนิด, ฟอนต์ไทย, ตัวคูณขนาด)
    under: list = field(default_factory=list)   # ขีดเส้นใต้ทีละตัว 0/1/2
    whole: bool = False     # ผู้ใช้เลือกฟอนต์ใหม่ให้ทั้งย่อหน้า: วางใหม่ทุกบรรทัด
    rules: dict = field(default_factory=dict)   # หน้าตาเส้นใต้ในไฟล์ (Paragraph.rule_look)

    @property
    def primary(self):
        return self.fonts[self.styles[0]] if self.styles else next(iter(self.fonts.values()))

    @property
    def kind(self) -> str:
        return max((f[3] for f in self.fonts.values()), key=lambda k: _KIND_RANK.get(k, 0))

    @property
    def label(self) -> str:
        labels = list(dict.fromkeys(f[2] for f in self.fonts.values()))
        return " / ".join(labels)


class BlockEditor:
    """แก้ทั้งย่อหน้า: เลือกฟอนต์ (แยกตามตัวหนา/ธรรมดา), พรีวิวบนสำเนาหน้า, แล้วค่อยลงไฟล์จริง."""

    def __init__(self, doc: pymupdf.Document, para: Paragraph):
        self.doc, self.para = doc, para
        page = doc[para.page_no]
        self.rotated = bool(page.rotation)
        self.src = pymupdf.open()
        insert_pages(self.src, doc, from_page=para.page_no, to_page=para.page_no)
        self.src_bytes = self.src.tobytes()
        self.scan_fonts, self.scan_names = None, set()
        if any(l.ocr for l in para.lines) and not page.rotation:
            self._prepare_scan(page)
        self.base_text, self.base_styles = para.text_styles()
        self.base_under = para.underlines()
        self._marks: tuple | None = None      # (ข้อความ, [(หนา|None, เอียง|None, เส้นใต้)]) ที่ผู้ใช้ตั้งทีละตัว
        self._pre: dict = {}
        self._fonts: dict = {}
        self.override: str | None = None
        self._space: dict = {}                # ที่ว่างรอบย่อหน้า (ของแต่ละกรอบ), หน้าที่ไม่มีย่อหน้านี้, บรรทัดเดิมที่ยกออกมา (สร้างเมื่อใช้)
        self._items: OnPage | None = None
        self._blank: tuple | None = None
        self._ink: tuple | None = None
        self.known = _Known()

    def _prepare_scan(self, page):
        """ข้อความ OCR: อ่านสี/ขนาด/ตัวหนา/ตัวเอียง/ตำแหน่งจากหมึกในภาพ -> ข้อความใหม่หน้าตาเหมือนต้นฉบับ."""
        import dataclasses
        from . import scanstyle
        para = self.para
        files = _scan_font_files(any(_THAI.search(l.text) for l in para.lines))
        if not files:
            return
        self.scan_fonts = files
        self.scan_names = {_norm(pymupdf.Font(fontfile=f).name) for row in files for f in row}
        para.cover = []
        whole = scanstyle.look(page) if any(ln.ocr for ln in para.lines) else None
        seen = [scanstyle.sample(page, ln.bbox, whole) if ln.ocr else None for ln in para.lines]
        got = []
        for st, ln in zip(seen, para.lines):     # ย่อหน้ายาว: 3 บรรทัดแรกแบบเดียวกัน = บรรทัดที่เหลือแบบนั้นด้วย (คลิกแล้วไม่หน่วง)
            known = {(m.bold, m.italic) for m in got if m}
            style = known.pop() if len(known) == 1 and sum(m is not None for m in got) >= 3 else None
            got.append(scanstyle.match(st, ln.text, files, style) if st else None)
        if any(got):    # ทั้งย่อหน้าหมึกเดียวกัน: ค่าวัดต่อบรรทัดแกว่งเล็กน้อย -> ใช้ค่ากลาง (บรรทัดที่สีต่างจริงคงไว้)
            mid = tuple(statistics.median(m.color[k] for m in got if m) for k in range(3))
            for m in got:
                if m and max(abs(a - b) for a, b in zip(m.color, mid)) < 0.16:
                    m.color = mid
        for i, (ln, st, m) in enumerate(zip(list(para.lines), seen, got)):
            para.cover.append(None)               # คู่กับบรรทัด: ทาทับเฉพาะบรรทัดที่แก้
            if m is None or not (2 <= m.size <= 200):
                continue
            name = pymupdf.Font(fontfile=files[m.bold][m.italic]).name
            key = (name, m.bold, m.italic, round(m.size, 2), m.color)
            para.lines[i] = dataclasses.replace(
                ln, size=m.size, color=m.color, bold=m.bold, italic=m.italic, font=name,
                origin=pymupdf.Point(m.x, m.baseline), styles=[key] * (len(ln.lead) + len(ln.text)))
            pad = max(0.8, st.ink.height * 0.12)
            para.cover[-1] = ((st.ink | ln.bbox) + (-pad, -pad, pad, pad), st.bg)

    # ---------------------------------------------------------------- ฟอนต์
    def set_override(self, path: str | None):
        """ผู้ใช้เลือกฟอนต์เอง (None = อัตโนมัติ)."""
        self.override = path
        self._fonts.clear()

    def set_marks(self, text: str, marks: list):
        """รูปแบบที่ผู้ใช้ตั้งเองทีละตัวอักษร: (หนา, เอียง, เส้นใต้) — None = ตามต้นฉบับ."""
        self._marks = (text, marks) if len(text) == len(marks) else None

    def restyled(self, opts: BlockOptions) -> bool:
        """ผู้ใช้เปลี่ยนขนาด ฟอนต์ หนา/เอียง หรือเส้นใต้."""
        marks = self._marks[1] if self._marks else []
        return abs(opts.size_k - 1) > 1e-3 or self.override is not None or any(b is not None or i is not None for b, i, _u in marks) \
            or bool(marks) and [u for *_x, u in marks] != list(self.base_under)

    def _marks_for(self, text: str) -> list | None:
        if not self._marks:
            return None
        raw, m = self._marks
        if raw == text:
            return m
        return [m[i] for i in _clean_index(raw)] if clean_text(raw) == text else None

    def _variant_font(self, need, key):
        """ฟอนต์ตัวหนา/เอียง (หรือกลับเป็นปกติ) ของฟอนต์เดิม: ไฟล์จริงในเครื่อง -> สร้างจากฟอนต์เดิม -> Sarabun."""
        name, b, i, _s, _c, orig = key
        base = self.font_for("".join(need) or " ", orig, part=False)
        th = {c for c in need if _THAI.match(c)}
        main = need - th if base[4] else need
        thai_fb = Path(_sarabun(b, i)).read_bytes() if base[4] else None
        k, kt = base[5], base[6] if len(base) > 6 else 1.0
        sysf = _system_fonts()
        n = _norm(_full_name(self.doc, self.doc[self.para.page_no], name))
        free = re.sub(r"(bold|italic|regular|oblique|mt|psmt)+$", "", n)
        path = next((sysf[c] for c in (n, free, free + "regular", free + "mt") if c in sysf), None)
        if path is None and base[3] != "substitute":
            try:
                from . import fontdb
                hit = fontdb.identify(base[0], set(self.base_text), bool(orig and orig[2]), bool(orig and orig[1]))
                path = hit[0] if hit and hit[2] < 0.004 and not hit[0].startswith("base14:") else None
            except Exception:
                path = None
        word = " ".join(w for w, on in (("หนา", b), ("เอียง", i)) if on) or "ปกติ"
        if path:
            v = fontstyle.variant(path, b, i)
            if fontstyle._info(v)[1:] == (b, i) and _has_all(v, main):
                return (Path(v).read_bytes(), Path(v).suffix[1:], f"{pymupdf.Font(fontfile=v).name} (ตัว{word})",
                        "synth" if fontstyle.is_synth(Path(v).read_bytes()) else "system", thai_fb, k, kt)
        if base[3] == "substitute" or base[3] == "fallback":
            code = _base14(self._line_for(key)) if not th or base[4] else None
            if code:
                f = pymupdf.Font(code)
                return f.buffer, "otf", f"{f.name} (ตัว{word})", "substitute", thai_fb, k, kt
        if not (orig and (orig[1] and not b or orig[2] and not i)):      # ทำให้หนา/เอียงขึ้น: สร้างจากฟอนต์ที่ใช้อยู่
            data = fontstyle.synth(base[0], b and not (orig and orig[1]), i and not (orig and orig[2]))
            if data and _has_all(data, main) and (not th or base[4] or _can_shape_thai(data)):
                return data, "ttf", f"{shown_font(name)} (สร้างตัว{word}จากฟอนต์เดิม)", "synth", thai_fb, k, kt
        v = _sarabun(b, i) if th else (_scan_font_files() or [[_sarabun(0, 0), _sarabun(0, 1)], [_sarabun(1, 0), _sarabun(1, 1)]])[b][i]
        fb = Path(v).read_bytes()
        return fb, "ttf", f"{pymupdf.Font(fontbuffer=fb).name} (แทนตัว{word}ของ {name})", "fallback", None, 1.0, 1.0

    def _pre_for(self, fontname: str):
        if fontname not in self._pre:
            emb = _embedded_font(self.doc, self.doc[self.para.page_no], fontname)
            self._pre[fontname] = (emb, _chars_used_with_font(self.doc, fontname) if emb else set())
        return self._pre[fontname]

    def _line_for(self, key) -> LineInfo:
        import dataclasses
        f = self.para.first
        if not key:
            return f
        return dataclasses.replace(f, font=key[0], bold=key[1], italic=key[2], size=key[3], color=key[4])

    def _width_factor(self, font_bytes: bytes, thai: bool = False) -> float:
        """ฟอนต์แทนกว้าง/แคบกว่าฟอนต์เดิม -> ปรับขนาดให้ข้อความเดิมกว้างเท่าเดิม (บรรทัดไม่เลื่อน)."""
        page = self.doc[self.para.page_no]
        boxes = [pymupdf.Rect(l.bbox) for l in self.para.lines]
        with content_only(page):
            words = page.get_text("words", flags=FLAGS_TEXT)
        words = [w for w in words
                 if any(pymupdf.Rect(w[:4]).intersects(b) for b in boxes) and not any(map(widefont.is_wide, w[4]))
                 and (bool(_THAI.search(w[4])) if thai == "only" else (thai or not _THAI.search(w[4])))]
        if not words:
            return 1.0
        f = pymupdf.Font(fontbuffer=font_bytes)
        size = self.para.first.size
        real = sum(w[2] - w[0] for w in words)
        est = sum(f.text_length(w[4], fontsize=size) for w in words)
        if est <= 0:
            return 1.0
        k = real / est
        return 1.0 if abs(k - 1) < 0.03 else max(0.55, min(1.5, k))

    def _partly(self, need: set, line: LineInfo, pre: tuple):
        """ฟอนต์ในไฟล์มีเกือบครบ ขาดแค่บางตัวที่เพิ่งพิมพ์: ใช้ฟอนต์เดิมต่อ แล้วใช้ฟอนต์แทนเฉพาะตัวที่ขาด (ไม่เปลี่ยนหน้าตาทั้งบรรทัด)."""
        emb, used = pre
        if not emb:
            return None
        miss = {c for c in need if not ((c in used or _drawable(emb[0], {c})) and _has_all(emb[0], {c}))}
        if not miss or miss == need or any(_THAI.match(c) for c in miss) or \
                _THAI_MARKS.search("".join(need)) and not _can_shape_thai(emb[0]):       # ตัวไทย: สระ/วรรณยุกต์ต้องอยู่ฟอนต์เดียวกับพยัญชนะ
            return None
        sub = choose_font(self.doc, self.doc[self.para.page_no], line, "".join(miss), pre=(None, set()))
        k = self._width_factor(sub[0], thai=True) if sub[3] in ("substitute", "fallback") else 1.0
        few = "".join(sorted(miss))[:8] + ("…" if len(miss) > 8 else "")
        return emb[0], emb[1], f"{shown_font(line.font)} (ฟอนต์เดิมในไฟล์) + {pymupdf.Font(fontbuffer=sub[0]).name} เฉพาะ {few}", "part", sub[0], 1.0, k, frozenset(miss)

    def font_for(self, text: str, key=None, part: bool = True):
        """(ฟอนต์หลัก, ext, ป้ายชื่อ, ชนิด, ฟอนต์ไทยเสริม|None, ตัวคูณขนาด) สำหรับข้อความในรูปแบบ key."""
        need = frozenset(set(text) - {" ", "\n", "\u00a0"})
        ck = (need, key, part)
        if ck in self._fonts:
            return self._fonts[ck]
        wide = {c for c in need if widefont.is_wide(c)}
        if wide:                      # จีน/ญี่ปุ่น/เกาหลี: ฟอนต์ที่เลือกได้ไม่มี -> เลือกฟอนต์จากตัวที่เหลือ แล้ว reflow.run_font ใช้ widefont เฉพาะตัวเหล่านี้
            res = self._pick(need, ck, key, part)
            if not _has_all(res[0], wide) and not (res[4] and _has_all(res[4], wide)):
                res = self._pick(need - wide, (need - wide, key, part), key, part)
                res = (*res[:2], f"{res[2]} + {widefont.NAME} เฉพาะ {''.join(sorted(wide))[:8]}{'…' if len(wide) > 8 else ''}", *res[3:])
            self._fonts[ck] = res
            return res
        return self._pick(need, ck, key, part)

    def _pick(self, need: frozenset, ck: tuple, key, part: bool):
        line = self._line_for(key)
        page = self.doc[self.para.page_no]
        thai = {c for c in need if _THAI.match(c)}
        sb = app_dir() / "fonts" / ("Sarabun-Bold.ttf" if line.bold else "Sarabun-Regular.ttf")
        if self.scan_fonts and not self.override and (key is None or _norm(key[0]) in self.scan_names):   # ข้อความจากภาพสแกน: ฟอนต์ไม่มีเชิงแบบเอกสารพิมพ์
            path = self.scan_fonts[bool(line.bold)][bool(line.italic)]
            fb = Path(path).read_bytes()
            res = (fb, Path(path).suffix[1:], f"{pymupdf.Font(fontbuffer=fb).name} (เลียนแบบตัวพิมพ์ในภาพสแกน)",
                   "scan", None, 1.0)
            if thai and not _has_all(fb, thai):
                res = (*res[:2], res[2] + " + Sarabun เฉพาะคำไทย", "scan",
                       Path(_sarabun(line.bold, line.italic)).read_bytes(), 1.0)
            self._fonts[ck] = res
            return res
        if self.override:
            _f, ob, oi = fontstyle._info(self.override)
            forced = key is not None and len(key) > 5       # ผู้ใช้ติ๊กหนา/เอียงเอง; ไม่งั้นคำที่เดิมหนา/เอียงยังคงหนา/เอียง
            path = fontstyle.variant(self.override, line.bold if forced else line.bold or ob, line.italic if forced else line.italic or oi)
            sb = Path(_sarabun(line.bold, line.italic))
            fb = Path(path).read_bytes()
            res = (fb, Path(path).suffix[1:], f"{pymupdf.Font(fontbuffer=fb).name} (เลือกเอง)", "user", None, 1.0)
            if thai and not _has_all(fb, thai):
                res = (*res[:2], res[2] + " + Sarabun เฉพาะคำไทย", "user", sb.read_bytes(), 1.0)
            self._fonts[ck] = res
            return res
        if key is not None and len(key) > 5:
            self._fonts[ck] = self._variant_font(set(need), key)
            return self._fonts[ck]
        pre = self._pre_for(line.font)
        res = choose_font(self.doc, page, line, "".join(need) or " ", pre=pre)
        if part and res[3] in ("substitute", "fallback") and (some := self._partly(set(need), line, pre)):
            self._fonts[ck] = some
            return some
        if res[3] == "fallback" and thai and need - thai:
            # ฟอนต์เดิมไม่มีอักษรไทย: ใช้ฟอนต์เดิมกับภาษาอังกฤษ/ตัวเลข + Sarabun เฉพาะคำไทย
            prim = choose_font(self.doc, page, line, "".join(need - thai), pre=pre)
            if prim[3] != "fallback":
                res = (prim[0], prim[1], prim[2] + " + Sarabun เฉพาะคำไทย", "mixed", sb.read_bytes())
        res = res if len(res) == 5 else (*res, None)
        k = 1.0
        if res[3] in ("substitute", "fallback") or "ไม่มีในเครื่อง" in res[2]:
            k = self._width_factor(res[0], thai=res[3] == "fallback")
            if k != 1.0:
                res = (*res[:2], res[2] + f" ปรับขนาด {k:.0%} ให้กว้างเท่าเดิม", *res[3:])
        kt = 1.0
        if res[4]:  # ฟอนต์ไทยเสริม (Sarabun): ปรับขนาดให้คำไทยกว้างเท่าของเดิม
            kt = self._width_factor(res[4], thai="only")
            if kt != 1.0:
                res = (*res[:2], res[2] + f" (ไทย {kt:.0%})", *res[3:])
        self._fonts[ck] = (*res, k, kt)
        return self._fonts[ck]

    def char_styles(self, text: str) -> list:
        """รูปแบบของแต่ละตัวอักษรในข้อความใหม่: ส่วนที่ไม่เปลี่ยนคงรูปแบบเดิม, ส่วนที่พิมพ์ใหม่ใช้รูปแบบของตำแหน่งนั้น."""
        bst = self.base_styles
        default = next((k for k in bst if k), None)
        return [k or default for k in self._carry(text, bst)]

    def _carry(self, text: str, bst: list) -> list:
        out = []
        for tag, i1, i2, j1, j2 in reflow.opcodes(self.base_text, text):
            if tag == "equal":
                out += bst[i1:i2]
            elif tag in ("replace", "insert"):
                if tag == "replace" and i1 < len(bst):
                    src = bst[i1]
                elif i1 > 0:  # พิมพ์ต่อท้าย -> ใช้รูปแบบตัวก่อนหน้า (ถ้าเป็นช่องว่าง ดูตัวก่อนนั้นอีก)
                    src = bst[i1 - 1]
                else:
                    src = bst[0] if bst else None
                out += [src] * (j2 - j1)
        return out

    def fonts_for(self, text: str) -> StyledFonts:
        styles = self.char_styles(text) if text else [next((k for k in self.base_styles if k), None)]
        marks = self._marks_for(text) if text else None
        under = [u for *_x, u in marks] if marks else [u or 0 for u in self._carry(text, self.base_under)] if any(self.base_under) else []
        if marks:
            f = self.para.first
            for n, (b, i, _u) in enumerate(marks):
                k = styles[n] or (f.font, f.bold, f.italic, round(f.size, 2), f.color)
                nb, ni = k[1] if b is None else b, k[2] if i is None else i
                if (nb, ni) != (k[1], k[2]):
                    styles[n] = (k[0], nb, ni, k[3], k[4], k)
        keys = list(dict.fromkeys(styles)) or [None]
        fonts = {k: self.font_for("".join(c for c, s2 in zip(text, styles) if s2 == k) or " ", k) for k in keys}
        return StyledFonts(styles, fonts, under, self.override is not None, self.para.rule_look() if any(under) else {})

    # ---------------------------------------------------------------- กล่องแก้ข้อความบนหน้า
    def layout(self, text: str, opts: BlockOptions) -> tuple[StyledFonts, reflow.Plan]:
        """แผนวางข้อความที่กำลังพิมพ์ (text ตามที่อยู่ในกล่อง รวมช่องว่างท้าย)."""
        if opts.box not in self._space:
            page = self.doc[self.para.page_no]
            if self._items is None:               # ลากกรอบ: ของบนหน้าไม่เปลี่ยน อ่านครั้งเดียว
                self._items = _content_items(page)
            self._space = {opts.box: surroundings(page, self.para, opts.box, self._items)}
        sf = self.fonts_for(text)
        return sf, solve(self.para, text, sf, opts, self._space[opts.box])[0]

    def blank_page(self, push: tuple | None = None) -> pymupdf.Page:
        """หน้าที่ไม่มีข้อความของย่อหน้านี้ = พื้นหลังของแถวที่กำลังเปลี่ยน. push = เนื้อหาด้านล่างที่ดันลงแล้ว (BlockResult.push)."""
        if self._blank is None or self._blank[0] != push:
            done = tuple(range(len(self.para.lines))), ()
            page, _ = self.known.step(self.known.open(self.src_bytes), done, lambda pg: _clear(pg, self.para, *done))
            if push:
                page, _ = self.known.step(page, (done, push), lambda pg: _push_down(pg, self.para, push))
            self._blank = push, self.known.doc, page
        return self._blank[2]

    def lifted(self, which: tuple) -> pymupdf.Page:
        """หน้าโปร่งใสที่มีเฉพาะบรรทัดเดิมเหล่านี้ (บรรทัดที่เลื่อนลงโดยหน้าตาเดิม)."""
        if self._ink is None or self._ink[0] != which:
            from .textmove import lift
            src = pymupdf.open("pdf", self.src_bytes); r = src[0].rect
            out = pymupdf.open(); page = out.new_page(width=r.width, height=r.height)
            lift(src[0], [self.para.lines[i] for i in which])(0, 0, page)
            self._ink = which, out, out[0]
        return self._ink[2]

    def preview(self, text: str, opts: BlockOptions, zoom: float):
        text = clean_text(text)
        res = apply_block(self.known.open(self.src_bytes), self.para, text, self.fonts_for(text), opts, self._space.get(opts.box), self.known)
        pix = self.known.page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False, annots=True)
        return pix, res

    def commit(self, text: str, opts: BlockOptions) -> BlockResult:
        text = clean_text(text)
        return apply_block(self.doc[self.para.page_no], self.para, text, self.fonts_for(text), opts, self._space.get(opts.box))


_SCAN_REG = ["arial", "liberationsans", "liberationsansregular", "helvetica", "dejavusans"]
_SCAN_BOLD = ["arialbold", "arialbd", "liberationsansbold", "helveticabold", "dejavusansbold"]
_SCAN_ITALIC = ["arialitalic", "ariali", "liberationsansitalic", "helveticaoblique", "dejavusansoblique"]
_SCAN_BI = ["arialbolditalic", "arialbi", "liberationsansbolditalic", "helveticaboldoblique", "dejavusansboldoblique"]


def _sarabun(bold: bool, italic: bool) -> str:
    name = {(0, 0): "Regular", (1, 0): "Bold", (0, 1): "Italic", (1, 1): "BoldItalic"}[(int(bool(bold)), int(bool(italic)))]
    return str(app_dir() / "fonts" / f"Sarabun-{name}.ttf")


def _scan_font_files(thai: bool = False):
    """ฟอนต์สำหรับข้อความที่มาจากภาพสแกน: files[หนา][เอียง]. อังกฤษ = Arial (Windows) / Liberation Sans / DejaVu Sans,
    ย่อหน้าที่มีภาษาไทย = Sarabun ทั้งหมด (Arial ไม่มีอักษรไทย — ใช้ฟอนต์เดียวขนาดจึงตรงกันทั้งบรรทัด)."""
    if thai:
        return [[_sarabun(b, i) for i in (0, 1)] for b in (0, 1)]
    try:
        from . import fontdb
        idx = fontdb.by_name()
    except Exception:
        return None
    pick = lambda names: next((idx[n] for n in names if n in idx and Path(idx[n]).exists()), None)
    reg = pick(_SCAN_REG)
    if not reg:
        return None
    bold, ital = pick(_SCAN_BOLD) or reg, pick(_SCAN_ITALIC) or reg
    return [[reg, ital], [bold, pick(_SCAN_BI) or bold]]


def block_geometry(page: pymupdf.Page, para: Paragraph, on: list | None = None) -> tuple[float, float, float]:
    """(ขอบซ้าย, ขอบขวาที่ตัดบรรทัด, ระยะบรรทัด) ของย่อหน้า."""
    lines, first = para.lines, para.first
    rest = lines[1:] if len(lines) > 1 and para.breaks[0] == " " else lines
    x0 = min(l.origin.x for l in rest)   # บรรทัดแรกอาจย่อหน้าเข้าไป
    multi = len(lines) > 1 and " " in para.breaks
    right = max(max(l.bbox.x1 for l in lines), para.col_right) if multi else _room_right(page, first, on)
    return x0, max(right, max(l.bbox.x1 for l in lines)), line_pitch(para)


def line_pitch(para: Paragraph) -> float:
    gaps = [b.origin.y - a.origin.y for a, b in zip(para.lines, para.lines[1:]) if b.origin.y - a.origin.y > 1]
    return sorted(gaps)[len(gaps) // 2] if gaps else para.first.size * 1.2


def block_room(page: pymupdf.Page, para: Paragraph, on: list | None = None) -> tuple[float, float, float]:
    """block_geometry() + ข้อความบรรทัดเดียวที่ชิดขวา/กลาง: ขยายไปได้ถึงไหน."""
    x0, right, lh = block_geometry(page, para, on)
    first = para.first
    if para.align == "right":     # ชิดขวา: ขยายไปทางซ้ายได้ถึงขอบเนื้อหา (ในตาราง: ถึงเส้น/ช่องทางซ้าย)
        x0 = max(para.margins[0], first.lim_l + 1.5) if first.lim_l else para.margins[0]
        x0, right = min(x0, first.bbox.x0), first.bbox.x1
    elif para.align == "center":
        mid = first.bbox.x0 + first.bbox.width / 2
        half = max(min(mid - para.margins[0], para.margins[1] - mid), first.bbox.width / 2)
        x0, right = mid - half, mid + half
    return x0, right, lh


@dataclass
class Space:
    """ที่ว่างรอบย่อหน้าบนหน้านั้น (ไม่เปลี่ยนระหว่างแก้)."""
    x0: float                # ขอบซ้าย / ขอบขวาที่ตัดบรรทัด / ระยะบรรทัด
    right: float
    lh: float
    below: list              # กรอบของเนื้อหาถัดลงไป (ข้อความ/ตาราง/รูป) ในแนวคอลัมน์เดียวกัน
    next_top: float
    page_limit: float
    old_bottom: float
    frame: reflow.Frame | None = None      # ผู้ใช้ลากขนาดกรอบไว้
    wide: list = field(default_factory=list)   # เนื้อหาถัดลงไปทั้งความกว้างหน้า (ดันทั้งแถบ: คอลัมน์ข้างๆ ก็ต้องลงไปด้วยกัน)
    floor: float = 0.0                     # ขอบล่างที่ผู้ใช้ลากไว้: ข้อความใช้ที่ได้ถึงตรงนี้
    lines: list = field(default_factory=list)  # บรรทัดข้อความทั้งหน้า (ก่อนแก้)


def surroundings(page: pymupdf.Page, para: Paragraph, box: tuple | None = None, seen: OnPage | None = None) -> Space:
    """box = กรอบที่กำลังลาก (None = กรอบที่ลากไว้ก่อนหน้า หรือกรอบพอดีข้อความ), seen = _content_items(page) ที่อ่านไว้แล้ว."""
    seen = seen or _content_items(page)
    box, frame, pb = box or para.box, None, para.bbox
    old_bottom, now = para.lines[-1].origin.y + para.first.size * 0.25, pb
    if box:                                # ย้ายทั้งก้อนไปที่กรอบใหม่ก่อน แล้วดูว่าใต้กรอบนั้นมีอะไร
        was = para.frame
        frame = reflow.Frame(was.x1, box[0] - was.x0, box[1] - was.y0)
        x0, right, lh = box[0], box[2], line_pitch(para)
        old_bottom, now = old_bottom + frame.dy, pb + (frame.dx, frame.dy, frame.dx, frame.dy)
    else:
        x0, right, lh = block_room(page, para, seen.lines)
    mine = [u[0] for l in para.lines for u in l.under_rules]       # เส้นใต้ของย่อหน้านี้เอง ไม่ใช่เนื้อหาถัดลงไป
    wide = [r for r in seen.items if r.y0 >= old_bottom - 0.5
            and not any(abs(r.y0 - m.y0) < 2 and r.x0 >= m.x0 - 2 and r.x1 <= m.x1 + 2 and r.height < 3 for m in mine)
            and not r.intersects(pb) and not r.intersects(now)]
    below = [r for r in wide if r.x1 > x0 and r.x0 < right]
    return Space(x0, right, lh, below, min((r.y0 for r in below), default=page.rect.y1), page.rect.y1 - 14, old_bottom,
                 frame, wide, box[3] if box else 0.0, seen.lines)


def solve(para: Paragraph, text: str, sf: StyledFonts, opts: BlockOptions, sp: Space) -> tuple[reflow.Plan, float]:
    """(แผนวางข้อความ, ย่อเหลือกี่เท่า) — ใช้ทั้งตอนวางลงหน้าและในกล่องแก้ จึงเห็นตรงกันทุกตัวอักษร."""
    uk, scale = max(0.2, min(opts.size_k, 8.0)), 1.0
    limit = max(sp.next_top if sp.below else sp.page_limit, sp.floor)
    limit = max(limit, sp.old_bottom + 0.1)      # ช่องแคบ: ที่เดิมวางได้อยู่แล้ว = พอดี (ไม่ย่อตัวอักษรทั้งที่ยังไม่ได้แก้)
    while True:
        pl = reflow.plan(para, text, sf, sp.x0, sp.right, sp.lh, uk, scale, sp.frame)
        if not opts.fit or pl.rows[-1].y + para.first.size * pl.k * 0.25 <= limit or scale <= 0.6:
            return pl, scale
        scale -= 0.05


def _runs_over(para: Paragraph, pl: reflow.Plan, sp: Space) -> bool:
    """แถวใหม่ทับข้อความอื่นที่เดิมไม่ได้ทับไหม (ไม่นับของที่อยู่ใต้กรอบ: ตรวจแยกแล้ว)."""
    mid = lambda y, size: (y - size * 0.55, y - size * 0.05)
    size, mine = para.first.size * pl.k, {(round(l.origin.x, 1), round(l.origin.y, 1)) for l in para.lines}
    was = [(l.bbox.x0, l.bbox.x1, *mid(l.origin.y, l.size)) for l in para.lines]
    now = [(r.x + 1, r.x + r.width - 1, *mid(r.y, size)) for r in pl.rows if r.z > r.a]
    hit = lambda rows, o: any(a < o.bbox.x1 and z > o.bbox.x0 and t < o.origin.y - o.size * 0.05 and b > o.origin.y - o.size * 0.55 for a, z, t, b in rows)
    return any(hit(now, o) and not hit(was, o) for o in sp.lines
               if (round(o.origin.x, 1), round(o.origin.y, 1)) not in mine and o.bbox.y0 < max(sp.next_top, sp.old_bottom))


class _Known:
    """ขั้นที่ช้าของการวางย่อหน้าบนสำเนา ซึ่งได้ผลเดิมแทบทุกครั้งที่กดแป้น (เอาบรรทัดเดิมออก ดันเนื้อหาด้านล่าง):
    ทำครั้งเดียว ครั้งต่อไปหยิบหน้าหลังทำขั้นนั้นมาใช้ต่อ."""

    def __init__(self):
        self.at: dict = {}               # ขั้นที่ทำแล้ว -> (ไฟล์หลังทำขั้นนั้น, ของที่ได้จากขั้นนั้น)
        self.doc = self.page = None      # หน้าที่กำลังทำอยู่

    def open(self, data: bytes) -> pymupdf.Page:
        self.doc = pymupdf.open("pdf", data); self.page = self.doc[0]
        return self.page

    def step(self, page, key, work):
        if key in self.at:
            data, got = self.at[key]
            return self.open(data), got
        got = work(page)
        while len(self.at) > 5:
            del self.at[next(iter(self.at))]
        self.at[key] = page.parent.tobytes(), got
        return page, got


def _hide(page, para: Paragraph, which) -> None:
    """ลบบรรทัดเดิมออกจากหน้า (ภาพสแกน: ทาสีพื้นกระดาษทับตัวอักษรในภาพด้วย)."""
    _erase(page, [para.lines[i] for i in which])
    cover = [para.cover[i] for i in which if i < len(para.cover) and para.cover[i]]
    if cover:
        with adding(page):
            for c in cover:
                paint_over(page, *c)


def _push_down(page, para: Paragraph, push: tuple) -> None:
    """ดันเนื้อหาด้านล่างลง. ภาพสแกนที่ถูกตัดเลื่อนลง: ช่องที่เปิดออกเป็นสีพื้นกระดาษ ไม่ใช่แถบขาว."""
    at = para.first.bbox
    bg = next((c[1] for c in para.cover if c), None)
    scan = next((r for r in (pymupdf.Rect(i["bbox"]) for i in (page.get_image_info() if bg else [])) if r.x0 <= at.x0 and r.x1 >= at.x1 and r.y0 <= at.y0), None)
    _shift_down(page, *push, scan)
    if scan:
        gap = pymupdf.Rect(scan.x0, push[0] - 1, scan.x1, push[0] + push[2] + 1) & page.rect      # เผื่อ 1 pt: จุดภาพที่ถูกตัดกลางจุดเป็นสีขาว
        if not gap.is_empty:
            paint_over(page, gap, bg)


def draw_underlines(page, tmp, text: str, sf: StyledFonts, rows: list, size: float, dx: float = 0.0, dy: float = 0.0) -> None:
    """ขีดเส้นใต้: วัดตำแหน่งจากข้อความที่เพิ่งวาง (tmp = ผลของ reflow.compose)."""
    if tmp is not None and any(sf.under) and len(sf.under) == len(text):
        want = [list(zip(text[r.a:r.z], sf.under[r.a:r.z])) for r in rows]
        fontstyle.draw_rules(page, fontstyle.flag_segs(tmp[0], want, size), dx, dy, sf.rules)


def _clear(page, para: Paragraph, away: tuple, move: tuple = ()) -> list:
    """เอาบรรทัดเดิมออกจากหน้า: away = ทิ้ง, move = [บรรทัดที่เลื่อนไปด้วยกัน, …] -> ตัววางคืนของแต่ละชุด."""
    from .textmove import lift
    drops = [lift(page, [para.lines[i] for i in ii]) for ii in move]      # ยกบรรทัดที่ต้องเลื่อนออกก่อน (เหมือนเดิมทุกจุด)
    _hide(page, para, away)
    return drops


def apply_block(page: pymupdf.Page, para: Paragraph, new_text: str, sf: StyledFonts, opts: BlockOptions,
                sp: Space | None = None, known: _Known | None = None) -> BlockResult:
    """วางข้อความใหม่ของย่อหน้า: ลบและวางเฉพาะบรรทัดที่เปลี่ยน บรรทัดอื่นไม่แตะ (ถ้าจำนวนบรรทัดเปลี่ยน เลื่อนลงทั้งหน้าตาเดิม).
    sp = ที่ว่างรอบย่อหน้าที่หาไว้แล้ว. known = กำลังพรีวิวบนสำเนา: ผลอยู่ที่ known.page (อาจเป็นคนละสำเนากับ page)."""
    step = known.step if known else lambda pg, _key, work: (pg, work(pg))
    first, lines = para.first, para.lines
    if page.rotation:
        return BlockResult(False, message="หน้านี้ถูกหมุน — หมุนกลับเป็น 0° ก่อนแก้ข้อความ")
    label, kind = sf.label, sf.kind
    new_text = clean_text(new_text)
    if not new_text:
        step(page, (away := tuple(range(len(lines))), ()), lambda pg: _clear(pg, para, away))
        return BlockResult(True, 0, 1.0, font_label=label, font_kind=kind, message="ลบทั้งย่อหน้าแล้ว",
                           bottom=first.origin.y)
    sp = sp or surroundings(page, para, opts.box)
    pl, scale = solve(para, new_text, sf, opts, sp)
    bottom = pl.rows[-1].y + first.size * pl.k * 0.25
    used = {sf.styles[i] for r in pl.fresh for i in range(r.a, r.z)}
    if used:                     # ฟอนต์ที่บอกผู้ใช้ = ฟอนต์ของบรรทัดที่วางใหม่จริง
        us = StyledFonts([], {key: f for key, f in sf.fonts.items() if key in used})
        label, kind = us.label, us.kind
    res = BlockResult(True, len(pl.rows), scale, font_label=label, font_kind=kind, bottom=bottom, plan=pl)
    if opts.box and pl.still and len(pl.rows) == len(lines):      # ลากแค่กรอบ ข้อความไม่ขยับ: ไม่แตะหน้า
        res.still, res.message = True, f"{len(pl.rows)} บรรทัด"
        return res
    stay = {r.line for r in pl.rows if r.line >= 0 and not r.dy and not r.dx}
    move: dict = {}
    for r in pl.rows:
        if r.line >= 0 and (r.dy or r.dx):
            move.setdefault((round(r.dx, 2), round(r.dy, 2)), []).append(r.line)
    res.beside = bool(opts.box) and _runs_over(para, pl, sp)
    away = tuple(i for i in range(len(lines)) if i not in stay and all(i not in ii for ii in move.values()))
    done = away, tuple(map(tuple, move.values()))
    page, drops = step(page, done, lambda pg: _clear(pg, para, *done))
    grow, below = bottom - sp.old_bottom, sp.below
    same = para.kept.reach if opts.box and para.kept and para.kept.pushed > 0.5 else 0.0

    def room(items, step):           # (เลื่อนลงได้อีกเท่าไร, ขอบล่าง) ของเนื้อหาหลัก ไม่รวมท้ายกระดาษที่แยกห่างลงไป
        end, full = items[0].y1, max(r.y1 for r in items)
        if same and (held := [r.y1 for r in items if r.y1 <= same + 0.5]):      # กรอบนี้เคยดันแล้ว: ดัน/ดึงชุดเดิม
            end = max(held)
            return next((r.y0 - 4 - end for r in items if r.y0 > end), sp.page_limit + 10 - end), end
        for r in items[1:]:
            if r.y0 > end + step + 6 and r.y0 > page.rect.height * 0.85:
                return r.y0 - 4 - end, end
            if r.y0 > end + step + 6 and sp.page_limit + 10 - full < step:       # ท้ายหน้าเต็ม: ดันแค่ก่อนถึงช่องว่างที่พอ
                return r.y0 - 4 - end, end
            end = max(end, r.y1)
        return sp.page_limit + 10 - end, end
    if grow > 0.5 and below and bottom > sp.next_top - 1 and opts.push and not opts.fit:
        items = sorted(sp.wide, key=lambda r: r.y0)
        free, end = room(items, grow)
        if free < grow and same:
            same = 0.0; free, end = room(items, grow)
        if free < grow:              # ที่ว่างไม่พอให้คงระยะห่างเดิม: เลื่อนเท่าที่พ้นกัน ดีกว่าปล่อยให้ทับ
            need = bottom + first.size * 0.35 - sp.next_top
            free, end = room(items, need)
            grow = max(need, min(grow, free))
        if free < grow:
            res.off_page = grow - free
            res.overlap = True
        else:
            res.push = ((sp.old_bottom + sp.next_top) / 2 if sp.next_top > sp.old_bottom else sp.next_top - 0.5, end + 1, grow)
            page, _ = step(page, (done, res.push), lambda pg: _push_down(pg, para, res.push))
            res.pushed = grow
    elif below and bottom > sp.next_top + 0.5:
        res.overlap = True
    elif opts.box and para.kept and para.kept.pushed > 0.5 and grow < -0.5 and opts.push and below:
        back = min(para.kept.pushed, -grow, sp.next_top - bottom - min(1, max(0, sp.next_top - sp.old_bottom)))      # ลากกรอบแคบแล้วลากกว้างกลับ: เนื้อหาที่เคยดันลงกลับที่เดิม
        if back > 0.5:
            _free, end = room(sorted(sp.wide, key=lambda r: r.y0), 0)
            res.push, res.pushed = ((max(sp.old_bottom, bottom) + sp.next_top) / 2, end + 1, -back), -back
            page, _ = step(page, (done, res.push), lambda pg: _push_down(pg, para, res.push))
    if not below and bottom > sp.page_limit:
        res.off_page = bottom - sp.page_limit
    with adding(page):
        for by, drop in zip(move, drops):
            drop(*by, page)
        tmp = reflow.typeset(page, new_text, sf, pl, first.size, first.color)
        draw_underlines(page, tmp, new_text, sf, pl.fresh, first.size * pl.k, page.rect.x0, page.rect.y0)
    parts = [f"{len(pl.rows)} บรรทัด"]
    if scale < 0.999:
        parts.append(f"ย่อตัวอักษรเหลือ {scale:.0%}")
    if res.pushed > 0:
        parts.append(f"ดันเนื้อหาด้านล่างลง {res.pushed:.0f} pt")
    elif res.pushed:
        parts.append(f"ดึงเนื้อหาด้านล่างกลับขึ้น {-res.pushed:.0f} pt")
    if res.off_page:
        parts.append(f"ล้นขอบกระดาษ {res.off_page * 25.4 / 72:.0f} มม.")
    elif res.overlap:
        parts.append("ทับเนื้อหาด้านล่าง")
    if res.beside:
        parts.append("ทับข้อความด้านข้าง")
    res.message = " • ".join(parts)
    return res


def replace_block(doc: pymupdf.Document, lines: list[LineInfo], new_text: str) -> EditResult:
    """(ใช้ใน selftest) แก้ทั้งย่อหน้าแบบย่อให้พอดี — ไม่ดันเนื้อหาอื่น."""
    page = doc[lines[0].page_no]
    para = Paragraph(page.number, lines, [" "] * (len(lines) - 1))
    para.col_right = max(l.bbox.x1 for l in lines)
    ed = BlockEditor(doc, para)
    r = ed.commit(new_text, BlockOptions(push=False, fit=True))
    return EditResult(r.ok, r.font_label, r.font_kind, r.scale, r.message)


def replace_line(doc: pymupdf.Document, line: LineInfo, new_text: str) -> EditResult:
    page = doc[line.page_no]
    if page.rotation:
        return EditResult(False, message="หน้านี้ถูกหมุน — หมุนกลับเป็น 0° ก่อนแก้ข้อความ")
    new_text = new_text.replace("\n", " ").strip()
    if new_text:
        new_text = line.lead + new_text
    font_bytes, ext, label, kind = choose_font(doc, page, line, new_text or " ")
    _erase(page, [line])
    if not new_text:
        return EditResult(True, label, kind, 1.0, "ลบข้อความทั้งบรรทัดแล้ว")
    # วัดขนาด แล้วย่อถ้ายาวเกินที่ว่าง (บรรทัดอื่นไม่ขยับ)
    room = _room_right(page, line) - line.origin.x
    size, scale = line.size, 1.0
    _b, _ox, w = _layout(new_text, font_bytes, ext, size, line.color, room)
    if w > room > 0:
        scale = room / w
        size = line.size * scale
    if not _place(page, line.origin.x, line.origin.y, new_text, font_bytes, ext, size, line.color, room):
        return EditResult(False, label, kind, scale, "วางข้อความไม่สำเร็จ (พื้นที่ไม่พอ)")
    msg = f"ข้อความยาวกว่าที่ว่าง — ย่อตัวอักษรเหลือ {scale:.0%}" if scale < 0.999 else ""
    return EditResult(True, label, kind, scale, msg)
