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
import statistics
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from . import fontstyle
from .pagetree import insert_pages
from .paths import app_dir
from .thaitext import FLAGS_TEXT, html_escape, insert_text_box, join_lines, normalize_thai, thai_runs, wrap_text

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


@dataclass
class EditResult:
    ok: bool
    font_label: str = ""
    font_kind: str = ""      # "embedded" | "system" | "fallback"
    scale: float = 1.0
    message: str = ""


class _Rules(tuple):
    """(แนวนอน, แนวตั้ง) + thin = เส้นแนวนอนบางที่อาจเป็นเส้นใต้: [(กรอบ, หนา, สี, (y, x0, x1))]."""
    thin: list = []


def _page_rules(page: pymupdf.Page) -> tuple[list, list]:
    """เส้นตาราง/ขอบกล่อง: (แนวนอน [(y, x0, x1)], แนวตั้ง [(x, y0, y1)]) — อ่านทีละเส้นใน path (ตารางทั้งตารางมักเป็น path เดียว)."""
    hr, vr, thin = [], [], []
    try:
        drawings = page.get_drawings()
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
        box_v = not fill_only      # กล่องสีทึบ: ใช้แค่ขอบบน-ล่างแบ่งย่อหน้า ไม่ใช่เส้นแบ่งคอลัมน์
        items = d.get("items") or []
        if not items:
            add_rect(pymupdf.Rect(d["rect"]), box_v)
            continue
        for it in items:
            if it[0] == "l":
                a, b = it[1], it[2]
                add_rect(pymupdf.Rect(min(a.x, b.x), min(a.y, b.y), max(a.x, b.x), max(a.y, b.y)), box_v)
            elif it[0] == "re":
                add_rect(pymupdf.Rect(it[1]), box_v)
            elif it[0] == "qu":
                add_rect(it[1].rect, box_v)
    out = _Rules((hr, vr)); out.thin = thin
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


def _rule_between(vr, x_a: float, x_b: float, y: float) -> bool:
    return any(x_a - 0.5 <= x <= x_b + 0.5 and y0 - 1 <= y <= y1 + 1 for x, y0, y1 in vr)


def _cell_segments(spans: list, vr: list) -> list[list]:
    """แบ่งบรรทัดเป็นช่องตาราง: ตัดที่เส้นแนวตั้งของตาราง หรือช่องว่างกว้างเกิน 2 เท่าขนาดตัวอักษร (ไม่มีช่องว่างคั่น)."""
    chars = [(si, c) for si, sp in enumerate(spans) for c in sp.get("chars", [])]
    if not chars:
        return [spans]
    cuts, run_x1, prev = [], None, None
    for i, (si, c) in enumerate(chars):
        if not c["c"].strip():
            continue
        if run_x1 is not None:
            size = spans[si]["size"]
            x0 = c["bbox"][0]
            y = c["origin"][1] - size * 0.3
            spaced = any(not chars[k][1]["c"].strip() for k in range(prev + 1, i))
            gap = x0 - run_x1     # เส้นตารางพาดผ่านกลางคำ (ข้อความล้นช่อง) = ไม่ตัด
            if (gap > size * 0.15 and _rule_between(vr, run_x1, x0, y)) or (gap > size * 2.0 and not spaced):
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
    d = page.get_text("rawdict", flags=FLAGS_TEXT)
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
                full, st, xs = "", [], []
                for sp in seg:
                    t = normalize_text(sp["text"])
                    c = sp["color"]
                    key = (_base_font_name(sp["font"]), bool(sp["flags"] & 16) or "bold" in sp["font"].lower(),
                           bool(sp["flags"] & 2) or "italic" in sp["font"].lower(), round(sp["size"], 2),
                           ((c >> 16 & 255) / 255, (c >> 8 & 255) / 255, (c & 255) / 255))
                    full += t
                    st += [key] * len(t)
                    cs = sp["chars"]
                    xs += [(cs[min(q * len(cs) // max(len(t), 1), len(cs) - 1)]["bbox"][0]
                            + cs[min(q * len(cs) // max(len(t), 1), len(cs) - 1)]["bbox"][2]) / 2 for q in range(len(t))]
                raw = full.rstrip()
                text = raw.strip()
                lead = re.sub(r"\s", "\u00a0", raw[:len(raw) - len(raw.lstrip())])  # ย่อหน้าด้วยช่องว่าง
                st, xs = st[:len(raw)], xs[:len(raw)]
                c = main["color"]
                if len(segs) == 1:
                    bbox = pymupdf.Rect(ln["bbox"])
                else:
                    bbox = pymupdf.Rect(seg[0]["bbox"])
                    for sp in seg[1:]:
                        bbox |= sp["bbox"]
                out.append(LineInfo(
                    page_no=page.number, bbox=bbox, text=text,
                    font=_base_font_name(main["font"]), size=main["size"],
                    color=((c >> 16 & 255) / 255, (c >> 8 & 255) / 255, (c & 255) / 255),
                    origin=pymupdf.Point(spans[0]["origin"]),
                    bold=bool(main["flags"] & 16) or "bold" in main["font"].lower(),
                    italic=bool(main["flags"] & 2) or "italic" in main["font"].lower(),
                    span_bboxes=[pymupdf.Rect(s["bbox"]) for s in spans], block=bi, lead=lead, styles=st, xs=xs,
                    trail=full != full.rstrip(),
                ))
    _mark_cells(out, vr)
    try:
        hidden = [pymupdf.Rect(t["bbox"]) for t in page.get_texttrace() if t.get("type") == 3]
    except Exception:
        hidden = []
    if hidden:
        for L in out:
            L.ocr = any(any(h.contains((r.tl + r.br) / 2) for h in hidden) for r in L.span_bboxes)
    _mark_underlines(out, rules)
    return out


def _mark_cells(lines: list[LineInfo], vr: list) -> None:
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
            if gap >= L.size * 0.8 or _rule_between(vr, min(L.bbox.x1, o.bbox.x1), max(L.bbox.x0, o.bbox.x0), y):
                L.cell = True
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
                        used.update(s["text"])
    return used


def _embedded_font(doc, page, font: str) -> tuple[bytes, str] | None:
    plain = lambda n: re.sub(r"regular$", "", _norm(n))
    fonts = [(f[0], f[1], _base_font_name(f[3])) for f in page.get_fonts(full=True) if f[1] not in ("n/a", "")]
    # ชื่อในไฟล์กับชื่อที่อ่านได้ต่างกันได้ ("Cordia New Regular" = "CordiaNew")
    for x, ext, _n in [f for f in fonts if f[2] == font] or [f for f in fonts if plain(f[2]) == plain(font)]:
        try:
            _n, ext2, _t, buf = doc.extract_font(x)
        except Exception:
            continue
        if buf:
            return buf, ext2 or ext
    return None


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
        return emb[0], emb[1], f"{line.font} (ฟอนต์เดิมในไฟล์)", "embedded"
    sysf = _system_fonts()
    base = _norm(line.font)
    style_free = re.sub(r"(bold|italic|regular|oblique|mt|psmt)+$", "", base)
    cands = [base]
    if line.bold:
        cands += [style_free + "bold", style_free + "boldmt", style_free + "bolditalic" if line.italic else ""]
    elif line.italic:
        cands += [style_free + "italic"]
    cands += [style_free, style_free + "regular", style_free + "mt"]
    for c in cands:
        if c in sysf and _has_all(sysf[c], need):
            return Path(sysf[c]).read_bytes(), Path(sysf[c]).suffix[1:], \
                f"{Path(sysf[c]).name} (ฟอนต์ในเครื่อง)", "system"
    known = any(c in sysf for c in cands if c)      # รู้แล้วว่าเป็นฟอนต์ไหน แค่ไม่มีตัวอักษรที่พิมพ์เพิ่ม -> ไม่ต้องเดาฟอนต์อื่น
    if emb and used and not known:  # ชื่อไม่ตรง/ถูกลบ: ระบุจากความกว้างตัวอักษร
        hit = fontdb.identify(emb[0], used, line.italic, line.bold)
        if hit and hit[2] < 0.004 and _has_all(hit[0], need):
            if hit[0].startswith("base14:"):
                return pymupdf.Font(hit[0][7:]).buffer, "otf", f"{hit[1]} — ความกว้างตรงกับฟอนต์เดิม", "system"
            return Path(hit[0]).read_bytes(), Path(hit[0]).suffix[1:], \
                f"{hit[1]} (ฟอนต์ในเครื่อง — ความกว้างตรงกับ {line.font})", "system"
    if not _THAI.search(text):
        b14 = _base14(line)
        if b14:
            return pymupdf.Font(b14).buffer, "otf", f"{pymupdf.Font(b14).name} (แทน {line.font} — ไม่มีในเครื่อง)", "substitute"
    fb = app_dir() / "fonts" / ("Sarabun-Bold.ttf" if line.bold else "Sarabun-Regular.ttf")
    return fb.read_bytes(), "ttf", f"Sarabun{' Bold' if line.bold else ''} (แทน {line.font} — ไม่มีในเครื่อง)", "fallback"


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
    if line.lim_r:
        limit = min(limit, line.lim_r - 1.5)
    return max(limit, line.bbox.x1)


def _erase(page, lines: list[LineInfo]) -> None:
    """ลบตัวอักษรของบรรทัดที่ระบุ — แถบแคบรอบ baseline (ไม่โดนบรรทัดข้างเคียง/เส้นตาราง/รูป)."""
    for ln in lines:
        y, s = ln.origin.y, ln.size
        for r in ln.span_bboxes:
            if ln.ocr:   # ข้อความล่องหนของ OCR: ลบทั้งกรอบ (ภาพไม่ถูกแตะ)
                page.add_redact_annot(pymupdf.Rect(r), fill=False)
            else:
                page.add_redact_annot(pymupdf.Rect(r.x0, y - s * 0.55, r.x1, y + s * 0.05), fill=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                          graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
    rules = [(r, w) for ln in lines for r, w, *_ in ln.under_rules]
    for r, w in rules:           # เส้นใต้ไปกับข้อความ (ลบเฉพาะเส้นที่อยู่ในกรอบทั้งเส้น — เส้นตารางไม่โดน)
        page.add_redact_annot(r + (-w - 0.3, -w - 0.3, w + 0.3, w + 0.3), fill=False)
    if rules:
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, text=pymupdf.PDF_REDACT_TEXT_NONE,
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
    breaks: list[str]          # ระหว่างบรรทัด: " " = ตัดบรรทัดอัตโนมัติ, "\n" = ขึ้นบรรทัดใหม่จริง
    justified: bool = False    # จัดชิดขอบสองด้าน
    col_right: float = 0.0     # ขอบขวาของคอลัมน์ (ใช้ตัดบรรทัด)
    align: str = "left"        # บรรทัดเดียว: left | right | center (ข้อความยาวขึ้น/สั้นลงยังชิดตำแหน่งเดิม)
    margins: tuple = (0.0, 0.0)  # ขอบซ้าย-ขวาของเนื้อหาในหน้า
    cover: list = field(default_factory=list)   # ข้อความ OCR: [(กรอบ, สีพื้น)] ทาทับตัวอักษรเดิมในภาพก่อนวางข้อความใหม่

    @property
    def bbox(self) -> pymupdf.Rect:
        r = pymupdf.Rect(self.lines[0].bbox)
        for l in self.lines[1:]:
            r |= l.bbox
        return r

    def text_styles(self) -> tuple[str, list]:
        """ข้อความทั้งย่อหน้า + รูปแบบตัวอักษรทีละตัว (ตรงกันทุกตำแหน่ง)."""
        return self._joined(lambda l: l.styles, None)

    def underlines(self) -> list:
        """ขีดเส้นใต้ทีละตัว (0/1/2) คู่กับ text_styles()."""
        return [u or 0 for u in self._joined(lambda l: l.under, 0)[1]]

    def _joined(self, get, empty) -> tuple[str, list]:
        def st(l):
            v = get(l)
            s = v if len(v) == len(l.lead) + len(l.text) else []
            return s or [empty] * (len(l.lead) + len(l.text))
        f = self.lines[0]
        out, sty = f.lead + f.text, list(st(f))   # สำเนา: ห้ามแก้ styles ของบรรทัดแรก (เรียกซ้ำแล้วตัวหนาหาย)
        for prev_line, br, l in zip(self.lines, self.breaks, self.lines[1:]):
            ls = st(l)
            prev = sty[-1] if sty else None
            if br == "\n":
                out += "\n" + l.lead + l.text
                sty += [prev] + ls
            else:
                piece, ps = l.text, ls[len(l.lead):]
                if not piece:
                    continue
                if out and (prev_line.trail or not (_THAI.match(out[-1]) and _THAI.match(piece[0]))):
                    out += " "; sty.append(prev)
                out += piece; sty += ps
        return out, sty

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


def paragraphs_on_page(page: pymupdf.Page) -> list[Paragraph]:
    page_rules = _page_rules(page)
    lines = sorted(lines_on_page(page, page_rules), key=lambda l: (round(l.origin.y, 1), l.origin.x))
    under = {u[3] for l in lines for u in l.under_rules}
    rules = [h for h in page_rules[0] if h not in under]      # เส้นใต้ข้อความไม่ใช่เส้นแบ่งย่อหน้า
    paras: list[Paragraph] = []

    def separated(a: LineInfo, b: LineInfo) -> bool:
        lo, hi = a.origin.y, b.origin.y - b.size * 0.6
        x0, x1 = min(a.bbox.x0, b.bbox.x0), max(a.bbox.x1, b.bbox.x1)
        return any(lo < y < hi and rx1 > x0 and rx0 < x1 for y, rx0, rx1 in rules)

    # หน้าผสม: ข้อความ OCR ในรูป (หัวจดหมาย ฯลฯ) ไม่เอามาปนกับข้อความจริงตอนหาขอบ/แนวจัดชิด
    pool = {k: [l for l in lines if l.ocr == k] for k in (False, True)}
    edge_r = {k: max((l.bbox.x1 for l in v), default=page.rect.width) for k, v in pool.items()}
    edge_l = {k: min((l.bbox.x0 for l in v), default=0) for k, v in pool.items()}

    def same_style(a: LineInfo, b: LineInfo) -> bool:
        if a.bold == b.bold and a.font == b.font:
            return True
        # บรรทัดที่มีตัวหนาปนกลางประโยค (เช่น ชื่อบริษัทตัวหนายาวเกินครึ่งบรรทัด): ถ้าบรรทัดบนยาวจนตัดคำลงมา
        # และใช้ฟอนต์ตระกูลเดียวกัน = ย่อหน้าเดียวกัน (ไม่งั้นแก้แล้วบรรทัดล่างไม่ถูกดันลง ข้อความทับกัน)
        sa, sb = {k[:2] for k in a.styles if k}, {k[:2] for k in b.styles if k}
        mixed = len({k[1] for k in sa}) > 1 or len({k[1] for k in sb}) > 1
        return (mixed and bool({k[0] for k in sa} & {k[0] for k in sb})
                and a.bbox.x1 >= edge_r[a.ocr] - a.size * 2.5)

    for ln in lines:
        target = None
        if not _tabbed(ln) and not ln.cell:     # ช่องตาราง: แก้เฉพาะช่องนั้น ไม่รวมกับแถวบน
            for p in paras:
                a = p.lines[-1]
                dy = ln.origin.y - a.origin.y
                left = min(l.origin.x for l in p.lines)
                indent_ok = (len(p.lines) == 1 and 0 < a.origin.x - ln.origin.x <= a.size * 8
                             and a.bbox.x1 > ln.bbox.x0 + (a.bbox.x1 - a.bbox.x0) * 0.5)  # ย่อหน้าบรรทัดแรก
                if (a.ocr == ln.ocr and not _tabbed(a) and same_style(a, ln) and not _separator(a)
                        and not _separator(ln) and abs(a.size - ln.size) <= a.size * 0.12
                        and a.size * 0.8 <= dy <= a.size * 1.75
                        and (abs(ln.origin.x - left) <= a.size * 1.2 or indent_ok) and not separated(a, ln)):
                    target = p
                    break
        if target:
            target.lines.append(ln)
        else:
            paras.append(Paragraph(page.number, [ln], []))
    for p in paras:  # ตัดสินว่าแต่ละรอยต่อเป็นการตัดบรรทัดอัตโนมัติหรือขึ้นบรรทัดใหม่จริง
        lines = pool[p.first.ocr]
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


@dataclass
class BlockResult:
    ok: bool
    lines: int = 0
    scale: float = 1.0
    pushed: float = 0.0          # ดันเนื้อหาด้านล่างลงกี่ pt
    overlap: bool = False        # ทับเนื้อหาด้านล่าง
    off_page: float = 0.0        # ล้นขอบกระดาษกี่ pt
    font_label: str = ""
    font_kind: str = ""
    message: str = ""
    bottom: float = 0.0          # baseline+descent ของบรรทัดสุดท้าย (pt)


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


def _insert_lines(page, rect, lines, font_bytes, ext, size, color, lh, thai_fb=None, indent=0.0, thai_k=1.0):
    h = hashlib.md5(font_bytes).hexdigest()[:12]
    fname = f"f{h}.{ext if ext in ('ttf', 'otf', 'cff') else 'ttf'}"
    rgb = "#%02x%02x%02x" % tuple(int(c * 255) for c in color)
    css = (f"@font-face{{font-family:f{h};src:url({fname});}}"
           f"*{{font-family:f{h};font-size:{size:.2f}px;color:{rgb};white-space:pre;margin:0;padding:0;"
           f"line-height:{lh:.2f}px;}}body{{padding-top:{size:.2f}px;text-indent:{indent:.2f}px;}}")
    extra = ()
    if thai_fb:
        th = hashlib.md5(thai_fb).hexdigest()[:12]
        css += f"@font-face{{font-family:t{th};src:url(t{th}.ttf);}}.th{{font-family:t{th};font-size:{size * thai_k:.2f}px;}}"
        extra = ((thai_fb, f"t{th}.ttf"),)

        def esc(t):
            return "".join(f'<span class="th">{html_escape(r)}</span>' if is_th else html_escape(r)
                           for r, is_th in thai_runs(t))
    else:
        esc = html_escape
    html = "<br>".join(esc(t) for t in lines)
    return insert_text_box(page, rect, html, css, font_bytes, fname, extra_fonts=extra, scale_low=1)


def _map_styles(wrapped: list[str], text: str, styles: list) -> list[list[tuple[str, object]]]:
    """จับคู่ตัวอักษรในบรรทัดที่ตัดแล้ว กลับไปหารูปแบบในข้อความเต็ม."""
    out, pos = [], 0
    for line in wrapped:
        row = []
        for ch in line:
            while pos < len(text) and text[pos] != ch and not (text[pos].isspace() and ch.isspace()):
                pos += 1
            row.append((ch, styles[min(pos, len(styles) - 1)]))
            pos += 1
        out.append(row)
    return out


def _insert_styled(page, rect, rows, fonts: dict, ratio: float, lh: float, first: LineInfo, indent: float = 0.0):
    """วางหลายบรรทัดที่มีหลายรูปแบบ (เช่น 'Date:' ตัวหนา + วันที่ตัวธรรมดา) ในกล่องเดียว."""
    css, extra, files = [], [], {}

    def fname(fb, ext):
        h = hashlib.md5(fb).hexdigest()[:12]
        if h not in files:
            files[h] = f"f{h}.{ext if ext in ('ttf', 'otf', 'cff') else 'ttf'}"
            css.append(f"@font-face{{font-family:f{h};src:url({files[h]});}}")
            extra.append((fb, files[h]))
        return f"f{h}"

    cls = {}
    for i, (key, f) in enumerate(fonts.items()):
        fam = fname(f[0], f[1])
        size = (key[3] if key else first.size) * ratio
        col = key[4] if key else first.color
        rgb = "#%02x%02x%02x" % tuple(int(c * 255) for c in col)
        css.append(f".s{i}{{font-family:{fam};font-size:{size:.2f}px;color:{rgb};}}")
        if f[4]:
            tk = f[6] if len(f) > 6 else 1.0
            css.append(f".t{i}{{font-family:{fname(f[4], 'ttf')};font-size:{size * tk:.2f}px;}}")
        cls[key] = (i, bool(f[4]))
    base = first.size * ratio
    css.insert(0, f"*{{white-space:pre;margin:0;padding:0;line-height:{lh:.2f}px;font-size:{base:.2f}px;}}"
                  f"body{{padding-top:{base:.2f}px;text-indent:{indent:.2f}px;}}")
    html_rows = []
    for row in rows:
        h, k = "", 0
        while k < len(row):
            key = row[k][1]
            j = k
            while j < len(row) and row[j][1] == key:
                j += 1
            seg = "".join(c for c, _ in row[k:j])
            i, has_th = cls.get(key, (0, False))
            inner = "".join(f'<span class="t{i}">{html_escape(r)}</span>' if (th and has_th) else html_escape(r)
                            for r, th in thai_runs(seg))
            h += f'<span class="s{i}">{inner}</span>'
            k = j
        html_rows.append(h)
    main_fb, main_name = extra[0]
    return insert_text_box(page, rect, "<br>".join(html_rows), "".join(css), main_fb, main_name,
                           extra_fonts=extra[1:], scale_low=1)


def _content_items(page) -> list[pymupdf.Rect]:
    items = [pymupdf.Rect(l.bbox) for l in lines_on_page(page)]
    try:
        items += [pymupdf.Rect(d["rect"]) for d in page.get_drawings()]
    except Exception:
        pass
    for info in page.get_image_info():
        items.append(pymupdf.Rect(info["bbox"]))
    for a in page.annots() or []:
        items.append(pymupdf.Rect(a.rect))
    for w in page.widgets() or []:
        items.append(pymupdf.Rect(w.rect))
    page_r = page.rect
    return [r for r in items if not r.is_empty and r.height < page_r.height * 0.9]  # ไม่นับพื้นหลังเต็มหน้า


def _shift_down(page, y_from: float, y_to: float, dy: float) -> None:
    """ย้ายทุกอย่างในแถบ y_from..y_to ลงไป dy (ข้อความยังเป็นข้อความ ค้นหา/แก้ได้)."""
    doc = page.parent
    W = page.rect.width
    band = pymupdf.Rect(page.rect.x0, y_from, page.rect.x1, y_to)
    src = pymupdf.open()
    insert_pages(src, doc, from_page=page.number, to_page=page.number, annots=False, widgets=False)
    sp = src[0]  # สำเนาต้องเหลือเฉพาะแถบนี้ — กันข้อความนอกแถบค้างในไฟล์ (มองไม่เห็นแต่ค้นเจอ)
    for r in (pymupdf.Rect(sp.rect.x0, sp.rect.y0 - 1, sp.rect.x1, y_from),
              pymupdf.Rect(sp.rect.x0, y_to, sp.rect.x1, sp.rect.y1 + 1)):
        if r.height > 0:
            sp.add_redact_annot(r, fill=False)
    sp.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
                        graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
                        text=pymupdf.PDF_REDACT_TEXT_REMOVE)
    page.add_redact_annot(band, fill=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
                          graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
                          text=pymupdf.PDF_REDACT_TEXT_REMOVE)
    page.show_pdf_page(band + (0, dy, 0, dy), src, 0, clip=band, keep_proportion=False)
    for a in list(page.annots() or []):
        r = pymupdf.Rect(a.rect)
        if r.y0 >= y_from - 0.5 and r.y1 <= y_to + 0.5:
            a.set_rect(r + (0, dy, 0, dy)); a.update()
    for w in list(page.widgets() or []):
        r = pymupdf.Rect(w.rect)
        if r.y0 >= y_from - 0.5 and r.y1 <= y_to + 0.5:
            w.rect = r + (0, dy, 0, dy); w.update()
            from .formfield import repaint
            repaint(page, w)       # คงฟอนต์/ขนาด/สีที่ตั้งไว้
    for lk in page.get_links():
        r = pymupdf.Rect(lk["from"])
        if r.y0 >= y_from - 0.5 and r.y1 <= y_to + 0.5:
            lk["from"] = r + (0, dy, 0, dy); page.update_link(lk)


_KIND_RANK = {"embedded": 0, "system": 1, "synth": 1, "user": 1, "mixed": 2, "substitute": 3, "fallback": 4}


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
        self.scan_fonts = None
        if any(l.ocr for l in para.lines) and not page.rotation:
            self._prepare_scan(page)
        self.base_text, self.base_styles = para.text_styles()
        self.base_under = para.underlines()
        self._marks: tuple | None = None      # (ข้อความ, [(หนา|None, เอียง|None, เส้นใต้)]) ที่ผู้ใช้ตั้งทีละตัว
        self._pre: dict = {}
        self._fonts: dict = {}
        self._k: float | None = None
        self.override: str | None = None

    def _prepare_scan(self, page):
        """ข้อความ OCR: อ่านสี/ขนาด/ตัวหนา/ตัวเอียง/ตำแหน่งจากหมึกในภาพ -> ข้อความใหม่หน้าตาเหมือนต้นฉบับ."""
        import dataclasses
        from . import scanstyle
        para = self.para
        files = _scan_font_files(any(_THAI.search(l.text) for l in para.lines))
        if not files:
            return
        self.scan_fonts = files
        para.cover = []
        seen = [scanstyle.sample(page, ln.bbox) for ln in para.lines]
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
            if m is None or not (2 <= m.size <= 200):
                continue
            name = pymupdf.Font(fontfile=files[m.bold][m.italic]).name
            key = (name, m.bold, m.italic, round(m.size, 2), m.color)
            para.lines[i] = dataclasses.replace(
                ln, size=m.size, color=m.color, bold=m.bold, italic=m.italic, font=name,
                origin=pymupdf.Point(m.x, m.baseline), styles=[key] * (len(ln.lead) + len(ln.text)))
            pad = max(0.8, st.ink.height * 0.12)
            para.cover.append(((st.ink | ln.bbox) + (-pad, -pad, pad, pad), st.bg))

    # ---------------------------------------------------------------- ฟอนต์
    def set_override(self, path: str | None):
        """ผู้ใช้เลือกฟอนต์เอง (None = อัตโนมัติ)."""
        self.override = path
        self._fonts.clear()

    def set_marks(self, text: str, marks: list):
        """รูปแบบที่ผู้ใช้ตั้งเองทีละตัวอักษร: (หนา, เอียง, เส้นใต้) — None = ตามต้นฉบับ."""
        self._marks = (text, marks) if len(text) == len(marks) else None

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
        base = self.font_for("".join(need) or " ", orig)
        th = {c for c in need if _THAI.match(c)}
        main = need - th if base[4] else need
        thai_fb = Path(_sarabun(b, i)).read_bytes() if base[4] else None
        k, kt = base[5], base[6] if len(base) > 6 else 1.0
        sysf = _system_fonts()
        n = _norm(name)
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
                return data, "ttf", f"{name} (สร้างตัว{word}จากฟอนต์เดิม)", "synth", thai_fb, k, kt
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
        words = [w for w in page.get_text("words", flags=FLAGS_TEXT)
                 if any(pymupdf.Rect(w[:4]).intersects(b) for b in boxes)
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

    def font_for(self, text: str, key=None):
        """(ฟอนต์หลัก, ext, ป้ายชื่อ, ชนิด, ฟอนต์ไทยเสริม|None, ตัวคูณขนาด) สำหรับข้อความในรูปแบบ key."""
        need = frozenset(set(text) - {" ", "\n", "\u00a0"})
        ck = (need, key)
        if ck in self._fonts:
            return self._fonts[ck]
        line = self._line_for(key)
        page = self.doc[self.para.page_no]
        thai = {c for c in need if _THAI.match(c)}
        sb = app_dir() / "fonts" / ("Sarabun-Bold.ttf" if line.bold else "Sarabun-Regular.ttf")
        if self.scan_fonts and not self.override:   # ข้อความจากภาพสแกน: ฟอนต์ไม่มีเชิงแบบเอกสารพิมพ์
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
        import difflib
        base = self.base_text
        out = []
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, base, text, autojunk=False).get_opcodes():
            if tag == "equal":
                out += bst[i1:i2]
            elif tag in ("replace", "insert"):
                if tag == "replace" and i1 < len(bst):
                    src = bst[i1]
                elif i1 > 0:  # พิมพ์ต่อท้าย -> ใช้รูปแบบตัวก่อนหน้า (ถ้าเป็นช่องว่าง ดูตัวก่อนนั้น)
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
        return StyledFonts(styles, fonts, under)

    def preview(self, text: str, opts: BlockOptions, zoom: float):
        text = clean_text(text)
        tmp = pymupdf.open("pdf", self.src_bytes)
        res = apply_block(tmp[0], self.para, text, self.fonts_for(text), opts)
        pix = tmp[0].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False, annots=True)
        return pix, res

    def commit(self, text: str, opts: BlockOptions) -> BlockResult:
        text = clean_text(text)
        return apply_block(self.doc[self.para.page_no], self.para, text, self.fonts_for(text), opts)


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


def block_geometry(page: pymupdf.Page, para: Paragraph) -> tuple[float, float, float]:
    """(ขอบซ้าย, ขอบขวาที่ตัดบรรทัด, ระยะบรรทัด) ของย่อหน้า."""
    lines, first = para.lines, para.first
    rest = lines[1:] if len(lines) > 1 and para.breaks[0] == " " else lines
    x0 = min(l.origin.x for l in rest)   # บรรทัดแรกอาจย่อหน้าเข้าไป (ดู para_indent)
    multi = len(lines) > 1 and " " in para.breaks
    right = max(max(l.bbox.x1 for l in lines), para.col_right) if multi else _room_right(page, first)
    right = max(right, max(l.bbox.x1 for l in lines))
    gaps = [b.origin.y - a.origin.y for a, b in zip(lines, lines[1:]) if b.origin.y - a.origin.y > 1]
    lh = sorted(gaps)[len(gaps) // 2] if gaps else first.size * 1.2
    return x0, right, lh


def para_indent(para: Paragraph) -> float:
    if len(para.lines) > 1 and para.breaks[0] == " ":
        return max(0.0, para.first.origin.x - min(l.origin.x for l in para.lines[1:]))
    return 0.0


def apply_block(page: pymupdf.Page, para: Paragraph, new_text: str, sf: StyledFonts, opts: BlockOptions) -> BlockResult:
    first, lines = para.first, para.lines
    if page.rotation:
        return BlockResult(False, message="หน้านี้ถูกหมุน — หมุนกลับเป็น 0° ก่อนแก้ข้อความ")
    font_bytes, ext, _label, _kind, thai_fb, size_k = sf.primary[:6]
    thai_k = sf.primary[6] if len(sf.primary) > 6 else 1.0
    label, kind = sf.label, sf.kind
    styled = len(sf.fonts) > 1
    new_text = clean_text(new_text)
    x0, right, lh = block_geometry(page, para)
    indent = para_indent(para)
    if para.align == "right":     # ชิดขวา: ขยายไปทางซ้ายได้ถึงขอบเนื้อหา (ในตาราง: ถึงเส้น/ช่องทางซ้าย)
        x0 = max(para.margins[0], first.lim_l + 1.5) if first.lim_l else para.margins[0]
        x0 = min(x0, first.bbox.x0)
    elif para.align == "center":
        half = min(first.bbox.x0 + first.bbox.width / 2 - para.margins[0],
                   para.margins[1] - first.bbox.x0 - first.bbox.width / 2)
        x0 = first.bbox.x0 + first.bbox.width / 2 - half
        right = x0 + 2 * half
    width = right - x0
    uk = max(0.2, min(opts.size_k, 8.0))
    lh = lh * uk                                   # ตัวใหญ่ขึ้น ระยะบรรทัดห่างขึ้นตาม
    oy = first.origin.y + first.size * (uk - 1) * 0.8   # ขอบบนของข้อความอยู่ที่เดิม (ไม่ล้ำขึ้นไปทับบรรทัดบน)
    lh_ratio = lh / first.size
    old_bottom = lines[-1].origin.y + first.size * 0.25
    pb = para.bbox
    # เนื้อหาถัดลงไป (ข้อความ/ตาราง/รูป) ที่อยู่ในแนวคอลัมน์เดียวกัน
    mine = [u[0] for l in lines for u in l.under_rules]       # เส้นใต้ของย่อหน้านี้เอง ไม่ใช่เนื้อหาถัดลงไป
    below = [r for r in _content_items(page)
             if not any(abs(r.y0 - m.y0) < 2 and r.x0 >= m.x0 - 2 and r.x1 <= m.x1 + 2 and r.height < 3 for m in mine)
             and r.y0 >= old_bottom - 0.5 and r.x1 > x0 and r.x0 < right and not r.intersects(pb)]
    next_top = min((r.y0 for r in below), default=page.rect.y1)
    page_limit = page.rect.y1 - 14
    _erase(page, lines)
    for r, bg in para.cover:     # ข้อความจากภาพสแกน: ทาพื้นทับตัวอักษรเดิมในภาพ
        page.draw_rect(r, color=None, fill=bg, overlay=True)
    if not new_text:
        return BlockResult(True, 0, 1.0, font_label=label, font_kind=kind, message="ลบทั้งย่อหน้าแล้ว",
                           bottom=first.origin.y)
    size, scale = first.size * size_k * uk, 1.0
    limit = next_top if below else page_limit
    while True:
        line_h = lh * scale            # ระยะบรรทัดคงเดิม (ไม่เปลี่ยนตามการปรับขนาดฟอนต์แทน)
        wrapped, ends = [], []
        for hi, hp in enumerate(new_text.split("\n")):
            w = wrap_text(hp, font_bytes, size, width, thai_fb, thai_scale=thai_k,
                          first_width=(width - indent) if hi == 0 else None)
            wrapped += w
            ends += [False] * (len(w) - 1) + [True]
        bottom = oy + (len(wrapped) - 1) * line_h + size * 0.25
        if not opts.fit or bottom <= limit or scale <= 0.6:
            break
        scale -= 0.05
        size = first.size * size_k * uk * scale
    res = BlockResult(True, len(wrapped), scale, font_label=label, font_kind=kind, bottom=bottom)
    grow = bottom - old_bottom
    if grow > 0.5 and below and bottom > next_top - 1 and opts.push and not opts.fit:
        # หาเนื้อหาหลัก (ไม่รวมท้ายกระดาษที่แยกห่างลงไป) แล้วดันลง
        items = sorted(below, key=lambda r: r.y0)
        body_bottom = items[0].y1
        footer_top = None
        for r in items[1:]:
            if r.y0 > body_bottom + grow + 6 and r.y0 > page.rect.height * 0.85:
                footer_top = r.y0
                break
            body_bottom = max(body_bottom, r.y1)
        floor = (footer_top - 4) if footer_top else page_limit + 10
        if body_bottom + grow > floor:
            res.off_page = body_bottom + grow - floor
            res.overlap = True
        else:
            y_from = (old_bottom + next_top) / 2 if next_top > old_bottom else next_top - 0.5
            _shift_down(page, y_from, body_bottom + 1, grow)
            res.pushed = grow
    elif below and bottom > next_top + 0.5:
        res.overlap = True
    if not below and bottom > page_limit:
        res.off_page = bottom - page_limit
    # ย่อหน้าชิดขอบสองด้าน: วางทีละคำให้ชิดขวา (ยกเว้นบรรทัดสุดท้ายของย่อหน้า/บรรทัดที่มีภาษาไทย)
    html_lines = list(wrapped)
    tw = None
    if para.justified and not styled:
        tw, jf = pymupdf.TextWriter(page.rect), pymupdf.Font(fontbuffer=font_bytes)
        used_tw = False
        for k, ln in enumerate(wrapped):
            words = ln.split(" ")
            if ends[k] or len(words) < 2 or _THAI.search(ln):
                continue
            ws = [jf.text_length(w, fontsize=size) for w in words]
            natural = sum(ws)
            ind = indent if k == 0 else 0.0
            if natural < (width - ind) * 0.75 or natural > width - ind:
                continue
            extra = (width - ind - natural) / (len(words) - 1)
            x, y = x0 + ind, oy + k * line_h
            for w, wd in zip(words, ws):
                if w:
                    tw.append((x, y), w, font=jf, fontsize=size)
                x += wd + extra
            html_lines[k] = ""
            used_tw = True
        if used_tw:
            tw.write_text(page, color=first.color)
        else:
            tw = None
    base, ox = _baseline_offset(font_bytes, ext, size, first.color, line_h)
    top = oy - base
    if len(wrapped) == 1 and para.align in ("right", "center"):
        f_main = pymupdf.Font(fontbuffer=font_bytes)
        f_th = pymupdf.Font(fontbuffer=thai_fb) if thai_fb else None
        wnat = sum((f_th if (th and f_th) else f_main).text_length(r, fontsize=size * (thai_k if (th and f_th) else 1))
                   for r, th in thai_runs(wrapped[0]))
        anchor = first.bbox.x1 if para.align == "right" else first.bbox.x0 + first.bbox.width / 2
        x0 = anchor - wnat if para.align == "right" else anchor - wnat / 2
        indent = 0.0
    rect = pymupdf.Rect(x0 - ox, top, x0 + width + size * 2, top + size * 2 + len(wrapped) * line_h + size * 2)
    def put(pg):
        if styled:
            return _insert_styled(pg, rect, _map_styles(wrapped, new_text, sf.styles), sf.fonts,
                                  size / first.size, line_h, first, indent)[0]
        if any(html_lines):
            return _insert_lines(pg, rect, html_lines, font_bytes, ext, size, first.color, line_h, thai_fb,
                                 indent=indent, thai_k=thai_k)[0]
        return 0
    if put(page) < 0:
        return BlockResult(False, message="วางข้อความไม่สำเร็จ (พื้นที่ไม่พอ)")
    if any(sf.under) and len(sf.under) == len(new_text):     # ขีดเส้นใต้: วัดตำแหน่งตัวอักษรจากหน้าเปล่าที่วางแบบเดียวกัน
        tmp = pymupdf.open(); tp = tmp.new_page(width=page.rect.width, height=page.rect.height)
        put(tp)
        if tw is not None:
            tw.write_text(tp, color=first.color)
        fontstyle.draw_rules(page, fontstyle.flag_segs(tp, _map_styles(wrapped, new_text, sf.under), size))
    parts = [f"{len(wrapped)} บรรทัด"]
    if scale < 0.999:
        parts.append(f"ย่อตัวอักษรเหลือ {scale:.0%}")
    if res.pushed:
        parts.append(f"ดันเนื้อหาด้านล่างลง {res.pushed:.0f} pt")
    if res.off_page:
        parts.append(f"ล้นขอบกระดาษ {res.off_page * 25.4 / 72:.0f} มม.")
    elif res.overlap:
        parts.append("ทับเนื้อหาด้านล่าง")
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
