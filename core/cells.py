"""ช่องสี่เหลี่ยม/วงกลมในแบบฟอร์มที่ไม่ใช่ฟอร์ม PDF (□ ○ เลขบัตรประชาชน 13 ช่อง, ช่องติ๊ก): หาช่อง จัดเป็นแถว
และคำนวณที่วางตัวอักษร/เครื่องหมายให้พอดีช่อง.

- ช่องมาได้สองแบบ: ตัวอักษร (□ ☐ ○ หรือฟอนต์ Wingdings) กับเส้นที่วาดบนหน้า (สี่เหลี่ยมเล็ก ช่องหวี วงกลม)
- ช่องที่เรียงติดกันในแถวเดียว = แถวเดียวกัน พิมพ์แล้วเลื่อนไปช่องถัดไปเอง; ช่องในตาราง (มีช่องบน/ล่างต่อกัน) = ช่องเดี่ยว
- ทุกช่องเป็น fillin.Blank ที่ shape ไม่ว่าง จึงใช้ทางเดียวกับจุดไข่ปลา (ชี้ คลิก Tab)
"""
from __future__ import annotations

import re
import unicodedata
from bisect import bisect_left
from dataclasses import replace

import pymupdf
from pymupdf import mupdf as _M

from . import textbox as TB
from .fillin import Blank, style_like
from .fontstyle import variant

SMALL, LARGE = 6.0, 40.0             # ด้านของช่อง (pt): เล็กกว่านี้ = จุด/ลาย, ใหญ่กว่านี้ = กล่องข้อความ/ตาราง
_BOX = set("□▢◻◽☐❏❐❑❒⬜⎕")
_RING = set("○◯⚪❍⭕◌")
_SYMBOL = {"wingdings": ({0x6F, 0x70, 0x71, 0x72, 0xA8}, {0x6D, 0xA1, 0xA2, 0xA3, 0xA6}), "wingdings2": ({0xA3, 0x2A}, {0x81}), "webdings": ({0x63}, set())}
_GAP = re.compile(r"[\s\u00a0\-–—./]*")        # สิ่งที่คั่นระหว่างช่องของเลขชุดเดียวกันได้ (□-□□□□-□□□□□-□□-□)
_SKIP = re.compile(r"[\s\u00a0\-–—./]")
FILL = 0.72                          # ตัวเลขสูงกี่เท่าของช่องด้านใน


def kind_of(ch: str, font: str) -> str:
    """ตัวอักษรนี้เป็นช่องว่างให้เติมไหม: "box" | "ring" | ""."""
    if ch in _BOX:
        return "box"
    if ch in _RING:
        return "ring"
    key = re.sub(r"[^a-z0-9]", "", font.lower())
    if "dings" in key:
        for name in ("wingdings2", "webdings", "wingdings"):
            if name in key:
                code, (box, ring) = ord(ch) & 0xFF if 0xF000 <= ord(ch) <= 0xF0FF else ord(ch), _SYMBOL[name]
                return "" if name == "wingdings" and "wingdings3" in key else "box" if code in box else "ring" if code in ring else ""
    return ""


# ---------------------------------------------------------------- หาช่อง
def cells(page, paras: list, rules=None) -> list[Blank]:
    """ช่องทั้งหน้า (หน้าที่ไม่หมุน). rules = เส้นบนหน้า (textedit._page_rules) ที่อ่านไว้แล้ว."""
    kept = _typed(page, paras)
    glyphs = [b.rect for b in kept]
    kept += [b for b in _drawn(page, paras, rules) if not any(g.contains((b.rect.tl + b.rect.br) / 2) for g in glyphs)]      # ช่องเดียวกันที่เป็นทั้งตัวอักษรและเส้น: นับครั้งเดียว
    if not kept:
        return []
    text = _Text(paras)
    kept = _settle(kept, text)
    _rows(kept, text)
    return [b for b in kept if not b.said or len(b.mates) > 1 or not b.table and _ours(b)]          # ช่องตารางที่มีข้อความ: แก้แบบข้อความปกติเสมอ (หัวตารางที่จัดกลางช่องอยู่ตำแหน่งเดียวกับที่เราวาง)


class _Text:
    """บรรทัดบนหน้า ค้นตามความสูงได้เร็ว (หน้าที่มีตารางใหญ่: ช่องหลายร้อย x บรรทัดหลายร้อย)."""

    def __init__(self, paras):
        self.rows = sorted(((ln.ink.y0, k, p, ln) for k, (p, ln) in enumerate((p, ln) for p in paras for ln in p.lines)), key=lambda r: r[:2])
        self.tops = [r[0] for r in self.rows]
        self.tall = max((r[3].ink.height for r in self.rows), default=0.0)

    def at(self, y0: float, y1: float):
        """(ย่อหน้า, บรรทัด) ที่แตะแถบ y0..y1."""
        for _t, _k, p, ln in self.rows[bisect_left(self.tops, y0 - self.tall - 0.01):bisect_left(self.tops, y1)]:
            if ln.ink.y1 > y0:
                yield p, ln


def _letters(ln) -> list:
    """[(ตัวอักษรที่มองเห็น, กึ่งกลาง x)] ไม่นับช่องว่างและตัว □ ○ เอง."""
    t = ln.lead + ln.text
    if len(ln.xs) != len(t) or len(ln.styles) != len(t):
        return []
    return [(c, x) for c, x, s in zip(t, ln.xs, ln.styles) if not c.isspace() and not kind_of(c, s[0] if s else "")]


def boxes_in(ln) -> list:
    """กรอบคร่าวๆ ของตัว □ ○ ในบรรทัด."""
    t = ln.lead + ln.text
    if ln.ocr or not len(ln.at) == len(ln.wide) == len(ln.styles) == len(t):
        return []
    return [pymupdf.Rect(ln.at[k], ln.origin.y - s[3], ln.at[k] + ln.wide[k], ln.origin.y + s[3] * 0.25)
            for k, (c, s) in enumerate(zip(t, ln.styles)) if s and (ord(c) > 0x2000 or "dings" in s[0].lower()) and kind_of(c, s[0])]


def _typed(page, paras) -> list[Blank]:
    spots = []
    for p in paras:
        for ln in p.lines:
            t = ln.lead + ln.text
            if ln.ocr or not len(ln.at) == len(ln.wide) == len(ln.styles) == len(t):
                continue
            for k, (c, s) in enumerate(zip(t, ln.styles)):
                if (ord(c) > 0x2000 or s and "dings" in s[0].lower()) and (shape := kind_of(c, s[0] if s else "")):
                    spots.append((p, ln, t, k, shape))
    if not spots:
        return []
    low = lambda ln, t, k: ln.ys[k] if len(ln.ys) == len(t) else ln.origin.y
    ink, out = _ink(page, [(ln.at[k], low(ln, t, k)) for _p, ln, t, k, _s in spots]), []
    for (p, ln, t, k, shape), r in zip(spots, ink):
        size, y = ln.styles[k][3] if ln.styles[k] else ln.size, low(ln, t, k)
        if r is None:                # ฟอนต์ไม่บอกขอบ: ประมาณจากความกว้างของตัว
            side = min(ln.wide[k], size) * 0.8
            r = pymupdf.Rect(ln.at[k] + (ln.wide[k] - side) / 2, y - side, ln.at[k] + (ln.wide[k] + side) / 2, y)
        if not (SMALL * 0.6 <= min(r.width, r.height) and max(r.width, r.height) <= LARGE) or not 0.6 <= r.width / r.height <= 1.6:
            continue
        look = next((ln.styles[q] for q in (*range(k - 1, -1, -1), *range(k + 1, len(t))) if ln.styles[q] and not t[q].isspace()
                     and not kind_of(t[q], ln.styles[q][0]) and "dings" not in ln.styles[q][0].lower()), ln.styles[k])
        out.append(_cell(page, r, 0.13 * min(r.width, r.height), shape, look, owner=p, line=ln))
    return out


def _ink(page, at: list) -> list:
    """ขอบที่ตาเห็นจริงของตัวอักษรที่จุดวาง at (กรอบที่ MuPDF รายงานกว้างเท่าระยะเดินของตัว ไม่ใช่ขอบของช่อง)."""
    key = lambda x, y: (round(x, 1), round(y, 1))
    want, got = {key(*q) for q in at}, {}
    gid = {key(*c[2]): c[1] for t in page.get_texttrace() for c in t["chars"] if key(*c[2]) in want}
    ys = sorted({y for _x, y in want})
    tp = page.get_textpage(flags=pymupdf.TEXT_PRESERVE_WHITESPACE)
    try:
        for b in tp.this:
            if b.m_internal.type != _M.FZ_STEXT_BLOCK_TEXT:
                continue
            for l in b:
                q = l.m_internal.bbox; i = bisect_left(ys, q.y0 - 1)
                if i >= len(ys) or ys[i] > q.y1 + 1:
                    continue
                for c in l:
                    m = c.m_internal; k = key(m.origin.x, m.origin.y)
                    if k in want and k in gid and m.font:
                        f = _M.fz_bound_glyph(_M.FzFont(_M.ll_fz_keep_font(m.font)), gid[k], _M.FzMatrix())
                        if f.x1 > f.x0 and f.y1 > f.y0:
                            got[k] = pymupdf.Rect(m.origin.x + f.x0 * m.size, m.origin.y - f.y1 * m.size, m.origin.x + f.x1 * m.size, m.origin.y - f.y0 * m.size)
    except Exception:
        pass                         # ไม่มีขอบจริง = ใช้ค่าประมาณ
    return [got.get(key(*q)) for q in at]


def _cell(page, r, thick: float, shape: str, look, owner=None, table=False, line=None) -> Blank:
    cx, cy = (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2
    if shape == "ring":              # สี่เหลี่ยมในวงกลม
        w, h = (r.width / 2 - thick) * 0.74, (r.height / 2 - thick) * 0.74
        inside = pymupdf.Rect(cx - w, cy - h, cx + w, cy + h)
    else:
        inside = r + (thick, thick, -thick, -thick)
    return Blank(pymupdf.Rect(r), r.y1, look[3] if look else 11.0, look or ("", False, False, 11.0, (0, 0, 0)), middle=True, owner=owner, edge=page.rect.x1,
                 shape=shape, inside=inside, table=table, line=line)


def _merged(segs: list) -> list:
    """เส้นที่อยู่แนวเดียวกันและต่อกัน = เส้นเดียว. segs = [(ตำแหน่ง, เริ่ม, จบ)]."""
    out: list = []
    for p, a, z in sorted((round(p * 2) / 2, a, z) for p, a, z in segs):
        if out and abs(out[-1][0] - p) < 0.3 and a <= out[-1][2] + 1:
            out[-1][2] = max(out[-1][2], z)
        else:
            out.append([p, a, z])
    return out


def _drawn(page, paras, rules=None) -> list[Blank]:
    from .textedit import _page_rules
    rules = _page_rules(page) if rules is None else rules
    H, V = _merged(rules[0]), _merged(rules[1])
    out = [_cell(page, r, w, "ring", None) for r, w in getattr(rules, "rings", []) if SMALL <= r.width <= LARGE and SMALL <= r.height <= LARGE and 0.75 <= r.width / r.height <= 1.33]
    if len(H) > 6000 or len(V) > 6000:
        return out
    ys, xs, boxes, reach = [h[0] for h in H], [v[0] for v in V], [], []      # reach = เส้นบน-ล่างของช่องยาวไปถึงไหน
    for x, a, z in V:
        if z - a < SMALL:
            continue
        cut = [h for h in H[bisect_left(ys, a - 1):bisect_left(ys, z + 1)] if h[1] <= x + 1 and h[2] >= x + SMALL]      # เส้นนอนที่ออกไปทางขวาจากเส้นตั้งนี้
        for t, u in zip(cut, cut[1:]):
            if not SMALL <= u[0] - t[0] <= LARGE:
                continue
            for w in V[bisect_left(xs, x + 1):bisect_left(xs, x + LARGE + 0.5)]:
                if w[1] <= t[0] + 1 and w[2] >= u[0] - 1:
                    if w[0] - x >= SMALL and min(t[2], u[2]) >= w[0] - 1 and 0.45 <= (w[0] - x) / (u[0] - t[0]) <= 2.2:
                        boxes.append(pymupdf.Rect(x, t[0], w[0], u[0])); reach.append((min(t[1], u[1]) if max(t[1], u[1]) < x - 4 else x, max(t[2], u[2]) if min(t[2], u[2]) > w[0] + 4 else w[0]))
                    break
    at = {(round(r.x0), round(r.y0)): r for r in boxes}
    near = lambda x, y: next((at[k] for k in ((round(x) + i, round(y) + j) for i in (0, -1, 1) for j in (0, -1, 1)) if k in at), None)
    foot = {(round(r.x0), round(r.y1)): r for r in boxes}
    under = lambda x, y: next((foot[k] for k in ((round(x) + i, round(y) + j) for i in (0, -1, 1) for j in (0, -1, 1)) if k in foot), None)
    look, dark = _common(paras), getattr(rules, "dark", [])
    ends = {(round(r.x1), round(r.y0)): r for r in boxes}
    left = lambda x, y: next((ends[k] for k in ((round(x) + i, round(y) + j) for i in (0, -1, 1) for j in (0, -1, 1)) if k in ends), None)
    for r, (a, z) in zip(boxes, reach):
        if any(q.contains((r.tl + r.br) / 2) for q in dark):
            continue
        same = lambda q: q is not None and abs(q.width - r.width) < 1.5 and abs(q.height - r.height) < 1.5
        table = any(q is not None and abs(q.width - r.width) < 1.5 for q in (near(r.x0, r.y1), under(r.x0, r.y0)))      # มีช่องบน/ล่างต่อกัน
        table = table or a < r.x0 and not same(left(r.x0, r.y0)) or z > r.x1 and not same(near(r.x1, r.y0))              # เส้นบน-ล่างยาวต่อไปเป็นช่องขนาดอื่น
        out.append(_cell(page, r, 0.8, "box", look, table=table))
    return out


def _common(paras):
    """รูปแบบตัวอักษรที่ใช้มากสุดบนหน้า: ช่องที่วาดเป็นเส้นไม่มีข้อความของตัวเองให้ดู."""
    n: dict = {}
    for p in paras:
        for ln in p.lines:
            for k in ln.styles:
                if k and "dings" not in k[0].lower():
                    n[k] = n.get(k, 0) + 1
    return max(n, key=n.get) if n else None


def _settle(kept: list[Blank], text: _Text) -> list[Blank]:
    """อ่านว่าช่องไหนพิมพ์ไว้แล้ว และทิ้งกล่องที่มีข้อความของหน้าพาดอยู่ (หัวตาราง ป้าย โลโก้): ไม่ใช่ช่องให้เติม."""
    met: dict = {}                       # บรรทัด -> (ย่อหน้า, บรรทัด, ตัวอักษรทั้งหมด, {ช่อง: ข้อความในช่อง})
    for k, b in enumerate(kept):
        for p, ln in text.at(b.rect.y0, b.rect.y1):
            if ln is b.line or not b.rect.y0 < (ln.ink.y0 + ln.ink.y1) / 2 < b.rect.y1 or ln.ink.x1 <= b.rect.x0 or ln.ink.x0 >= b.rect.x1:
                continue
            got = met.get(id(ln)) or met.setdefault(id(ln), (p, ln, _letters(ln), {}))
            said = "".join(c for c, x in got[2] if b.rect.x0 < x < b.rect.x1)
            if said:
                got[3][k] = said
    gone = set()
    for p, ln, every, parts in met.values():
        if ln.ocr or sum(map(len, parts.values())) != len(every):      # มีตัวอักษรนอกช่อง = ข้อความของหน้า
            gone |= set(parts); continue
        for k, said in parts.items():
            b = kept[k]; b.said += said; b.value = p; b.on.append(ln)
    return [b for k, b in enumerate(kept) if k not in gone]


def _ours(b: Blank) -> bool:
    """ข้อความในช่องเดี่ยวอยู่ตรงที่โปรแกรมนี้วางพอดี. ไม่ใช่ = ข้อความเดิมของหน้า แก้แบบข้อความปกติ (ฟอนต์และตำแหน่งเดิมทุกจุด)."""
    if len(b.on) != 1:
        return False
    ln = b.on[0]; look = next((s for s in ln.styles if s), None)
    if look is None or len(ln.at) != len(ln.lead + ln.text):
        return False
    st = style_like(look, TB.load_default("addtext"), whole=True)
    now, _r, at = seat(b, st, ln.text, look[3])
    return abs(now.size - look[3]) < 0.1 and abs(at.x - ln.at[len(ln.lead)]) < 0.6 and abs(at.y - ln.origin.y) < 0.4


def _rows(kept: list[Blank], text: _Text) -> None:
    """จัดแถว (mates, nth) และตั้งชื่อช่องจากคำข้างๆ."""
    rows: list[list] = []
    ends: dict = {}                      # แถบความสูง -> แถวที่ยังต่อได้
    for b in sorted(kept, key=lambda b: (b.shape, b.rect.x0)):
        band = round(b.rect.y0 / 8)
        row = next((r for k in (band, band - 1, band + 1) for r in ends.get(k, ()) if _follows(r[-1], b, text)), None) if not b.table else None
        if row is None:
            row = []; rows.append(row); ends.setdefault(band, []).append(row)
        row.append(b)
    for row in rows:
        single = any(len(clusters(b.said)) > 1 for b in row)      # ช่องหนึ่งมีหลายตัวอักษร: ไม่ใช่เลขชุดเดียวที่แยกช่องละตัว
        for k, b in enumerate(row):
            b.mates, b.nth = ([b], 0) if single else (row, k)
        for b in row if single else row[:1]:
            name = _beside(b.mates[0], b.mates[-1], text)
            for q in b.mates:
                q.name = name


def _follows(a: Blank, b: Blank, text: _Text) -> bool:
    w = a.rect.width
    if a.shape != b.shape or a.table or abs(b.rect.width - w) > w * 0.12 + 0.5 or abs(b.rect.y0 - a.rect.y0) > w * 0.15 + 0.5 or not -1 <= b.rect.x0 - a.rect.x1 <= w * 1.4:
        return False
    if b.rect.x0 - a.rect.x1 < 1:
        return True
    gap = pymupdf.Rect(a.rect.x1, a.rect.y0, b.rect.x0, a.rect.y1)
    return not any(ln.ink.intersects(gap) and any(gap.x0 < x < gap.x1 and not _GAP.fullmatch(c) and not kind_of(c, s[0] if s else "")
                                                   for c, x, s in zip(ln.lead + ln.text, ln.xs, ln.styles)) for _p, ln in text.at(gap.y0, gap.y1))


def _beside(a: Blank, z: Blank, text: _Text) -> str:
    """คำที่อยู่ข้างช่อง. แถวหลายช่อง: คำที่อยู่หน้า ("เลขบัตร □□□"), ช่องเดี่ยว: คำที่อยู่หลังมาก่อน ("○ ชาย")."""
    mid = (a.rect.y0 + a.rect.y1) / 2          # ตัว ○ มักลอยสูงกว่าตัวหนังสือข้างๆ: ดูครึ่งล่างของช่อง
    before = after = ""
    best = [120.0, 120.0]
    for _p, ln in text.at(mid - 2, max(mid + 0.01, a.rect.y1 - 1)):
        t, ok = ln.lead + ln.text, len(ln.xs) == len(ln.lead + ln.text)
        if not ok:
            continue
        left = "".join(c for c, x in zip(t, ln.xs) if x < a.rect.x0)
        right = "".join(c for c, x in zip(t, ln.xs) if x > z.rect.x1)
        clean = lambda s: "".join(c if not kind_of(c, "wingdings" if 0xF000 <= ord(c) <= 0xF0FF else "") and not 0xE000 <= ord(c) <= 0xF8FF else "." for c in s)
        for side, s, d in ((0, left, a.rect.x0 - min(ln.ink.x1, a.rect.x0)), (1, right, max(ln.ink.x0, z.rect.x1) - z.rect.x1)):
            if s.strip() and d < best[side]:
                words = [w for w in re.split(r"[.…_]+", clean(s)) if w.strip()]
                if words:
                    best[side] = d
                    if side:
                        after = words[0].strip(" :\u00a0")[:24]
                    else:
                        before = words[-1].strip(" :*\u00a0")[-24:] or before
    return (before or after) if a is not z else (after or before)


# ---------------------------------------------------------------- ข้อความที่พิมพ์ -> ทีละช่อง
def joins(c: str) -> bool:
    """สระบน/ล่าง วรรณยุกต์: ไม่กินช่องของตัวเอง."""
    return bool(unicodedata.combining(c[0])) or unicodedata.category(c[0]) == "Mn"


def skips(c: str) -> bool:
    """ขีด/ช่องว่าง/จุดที่ใช้คั่นกลุ่มเลข."""
    return bool(_SKIP.fullmatch(c))


def clusters(text: str) -> list[str]:
    """ตัดเป็นตัวอักษรที่ตาเห็นทีละตัว (สระบน/ล่าง วรรณยุกต์ อยู่กับพยัญชนะ)."""
    out: list[str] = []
    for c in text:
        if out and joins(c):
            out[-1] += c
        else:
            out.append(c)
    return out


# ---------------------------------------------------------------- ที่วางในช่อง
def _glyph(font, ch: str):
    """ขอบของหมึกของตัวอักษร (จากลายเส้นจริง: กรอบที่ฟอนต์จดไว้เป็นของทั้งฟอนต์)."""
    g = _M.fz_encode_character(font.this, ord(ch))
    if not g:
        return None
    r = _M.fz_bound_path(_M.fz_outline_glyph(font.this, g, _M.FzMatrix()), _M.FzStrokeState(None), _M.FzMatrix())
    return r if r.y1 > r.y0 else None


_heights: dict = {}


def _stacked(text: str, st) -> tuple[float, float]:
    """(ใต้เส้นฐาน, เหนือเส้นฐาน) ต่อขนาด 1 pt ของคำที่มีสระบน/ล่าง วรรณยุกต์: ฟอนต์ยกวรรณยุกต์ขึ้นเหนือสระตอนวาดจริง ('ขี่') จึงต้องวัดจากที่วาดแล้ว."""
    key = text, st.base_font(), st.bold, st.italic
    if key not in _heights:
        big = replace(TB.plain(st), size=100.0, under=False, color=(0, 0, 0)); d = pymupdf.open(); p = d.new_page(width=300 + 80 * len(text), height=400)
        TB.add_page_text(p, pymupdf.Rect(20, 100, p.rect.x1 - 20, 300), text, big, wrap=False)
        pm = p.get_pixmap(colorspace=pymupdf.csGRAY); base = 100 + TB.inner(big) + TB.first_baseline(big)
        rows = [y for y in range(pm.height) if min(pm.samples[y * pm.stride:(y + 1) * pm.stride]) < 160]
        if len(_heights) > 400:
            _heights.clear()
        _heights[key] = ((base - rows[-1] - 1) / 100, (base - rows[0]) / 100) if rows else (0.0, 0.7)
    return _heights[key]


def _measure(text: str, st) -> tuple[float, float, float, float]:
    """(กว้าง, ใต้เส้นฐาน, เหนือเส้นฐาน, สูงของเลข 0) ต่อขนาด 1 pt."""
    font = pymupdf.Font(fontfile=variant(st.base_font(), st.bold, st.italic))
    zero = _glyph(font, "0") or _glyph(font, "H")
    high = zero.y1 if zero is not None else 0.65
    boxes = [g for g in (_glyph(font, c) for c in text if not c.isspace()) if g is not None]
    if any(unicodedata.category(c) == "Mn" for c in text):
        return (font.text_length(text, fontsize=1) or 0.5, *_stacked(text, st), high)
    return (font.text_length(text, fontsize=1) or 0.5, min((g.y0 for g in boxes), default=0.0), max((g.y1 for g in boxes), default=high), high)


def seat(b: Blank, st, text: str, size: float | None = None):
    """(รูปแบบที่ขนาดพอดีช่องแล้ว, กรอบกล่องพิมพ์, จุดเริ่มเส้นฐาน). size = ขนาดที่ผู้ใช้ตั้งเอง (ใหญ่เกินช่อง = ย่อ)."""
    w, low, top, high = _measure(text or "0", st)
    r = b.inside
    most = min(r.width * 0.96 / w, r.height * 0.94 / max(top - min(low, 0), 0.1))
    pt = min(size or r.height * FILL / high, most)
    st = replace(st, size=pt)
    base = (r.y0 + r.y1) / 2 + high * pt / 2                                        # เลขทุกช่องอยู่เส้นฐานเดียวกัน
    gap = r.height * 0.03
    base = min(max(base, r.y0 + gap + top * pt), r.y1 - gap + min(low, 0) * pt)                 # สระบน/ล่าง หางตัว: ขยับให้อยู่ในช่องครบ
    x, pad = (r.x0 + r.x1) / 2 - w * pt / 2, TB.inner(st)
    y = base - TB.first_baseline(st) - pad
    return st, pymupdf.Rect(x - pad, y, x + w * pt + pad, y + pt * TB.LINE_H + 2 * pad), pymupdf.Point(x, base)


def fits(b: Blank, st, text: str) -> bool:
    """ลงช่องเดี่ยวแล้วยังอ่านออก (วางย่อหน้ายาวตอนเมาส์บังเอิญอยู่บนช่องติ๊ก = วางบนหน้าตามปกติ)."""
    return "\n" not in text and seat(b, st, text)[0].size >= 5


def turned(spots: list, back: pymupdf.Matrix, mine: dict) -> list[Blank]:
    """ช่องของหน้าที่ปรับตรงแล้ว -> พิกัดก่อนหมุน (ใช้ชี้ วาดกรอบ และวางเครื่องหมาย). mine = {id(ย่อหน้าจริง): ย่อหน้าที่ใช้ชี้}."""
    new = {id(b): replace(b, rect=(b.rect * back).normalize(), inside=(b.inside * back).normalize(), owner=mine.get(id(b.owner)), value=mine.get(id(b.value))) for b in spots}
    for b in spots:
        new[id(b)].mates = [new[id(m)] for m in b.mates]
    return list(new.values())


def whole(b: Blank) -> pymupdf.Rect:
    """กรอบของทั้งแถวที่ช่องนี้อยู่."""
    r = pymupdf.Rect(b.rect)
    for q in b.mates:
        r |= q.rect
    return r


def mark_in(b: Blank, items: list):
    """รูปวาด (annots.AnnItem) ที่วางให้ช่องนี้: กลางของมันอยู่กลางช่อง และไม่ใหญ่กว่าช่องมาก (กรอบใหญ่ที่ล้อมทั้งแถวไม่นับ)."""
    c, side = (b.rect.tl + b.rect.br) / 2, min(b.rect.width, b.rect.height)
    for it in reversed(items):
        if it.look is not None and it.look.sized:
            f = it.look.frame; m = (f.tl + f.br) / 2
            if abs(m.x - c.x) < side * 0.4 and abs(m.y - c.y) < side * 0.4 and max(f.width, f.height) < max(b.rect.width, b.rect.height) * 1.9 + 4:
                return it
    return None


# ---------------------------------------------------------------- ลงในช่อง
def write(page, row: list[Blank], said: list[str], st, size: float | None = None) -> list[int]:
    """เขียนข้อความทีละช่องของแถว. แตะเฉพาะช่องที่เปลี่ยน (ช่องอื่นที่อยู่บรรทัดเดียวกันในไฟล์เขียนคืนที่เดิม). คืนลำดับช่องที่เขียน."""
    from .formfield import with_glyphs
    from .textedit import _erase
    changed = [k for k, (b, t) in enumerate(zip(row, said)) if t != b.said]
    lines = {id(ln): ln for k in changed for ln in row[k].on}
    again = [k for k, b in enumerate(row) if k in changed or any(id(ln) in lines for ln in b.on)]
    if lines:
        _erase(page, list(lines.values()))
    for k in again:
        if said[k]:
            now, r, _at = seat(row[k], with_glyphs(st, said[k]), said[k], size)
            TB.add_page_text(page, r, said[k], now, wrap=False)
    return changed
