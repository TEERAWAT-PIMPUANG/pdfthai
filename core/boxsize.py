"""กรอบข้อความที่ผู้ใช้ลากขนาดเอง (โหมดแก้ไข: ลูกศรกึ่งกลางขอบ 4 ด้าน) แบบกล่องข้อความใน Acrobat.

- ซ้าย/ขวา = ความกว้าง: ข้อความตัดบรรทัดใหม่ ตัวอักษรขนาดเดิม   - บน = ข้อความเลื่อนตามขอบบน   - ล่าง = เผื่อที่ว่างไว้พิมพ์
- ไฟล์ PDF ไม่มี "กรอบ": มีแต่ตัวหนังสือที่วางไว้. ขนาดที่ลากจึงจำไว้ในโปรแกรม (DocViewer.boxes) คู่กับตำแหน่งของแต่ละบรรทัด
  หาไม่เจอ (ข้อความถูกแก้/ย้ายด้วยทางอื่น) = กลับเป็นกรอบพอดีข้อความ ไม่เดา
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import pymupdf

from .textedit import clean_text

OUT, IN = 11, 4         # พิกเซลนอก/ในขอบที่นับว่าชี้ลูกศร
EDGE = 3                # pt: ลากได้ไม่ชิดขอบกระดาษกว่านี้ (วรรณยุกต์ท้ายแถวจะตกขอบ และลูกศรจับไม่ได้)


@dataclass(frozen=True)
class Kept:
    """กรอบ 1 กรอบที่ผู้ใช้ลากไว้ + ทางหาว่าเป็นของบรรทัดไหนบนหน้า."""
    rows: tuple             # ((x, y, ข้อความไม่นับช่องว่าง), …) จุดเริ่มของแต่ละบรรทัด
    breaks: tuple           # ระหว่างบรรทัด: เหมือน Paragraph.breaks — อ่านกลับจากหน้าเดาไม่ได้ว่าบรรทัดไหนคนกด Enter
    box: tuple              # (ซ้าย, บน, ขวา, ขอบล่างที่ตั้งเอง | 0)
    align: str = "left"
    justified: bool = False
    pushed: float = 0.0     # เนื้อหาด้านล่างถูกดันลงเพราะกรอบนี้กี่ pt (ลากกว้างกลับ = ดึงกลับขึ้น)
    reach: float = 0.0      # ดันถึงตรงไหนของหน้า (ตำแหน่งหลังดัน): ดึงกลับต้องเป็นชุดเดียวกัน ไม่งั้นท้ายกระดาษค้างอยู่ที่ใหม่
    full: float = 1.0       # ตัวอักษรถูกย่อให้พอดีที่: ขนาดเดิมเป็นกี่เท่าของตอนนี้ (ลากกว้างกลับ = ได้ขนาดเดิมคืน)

    def moved(self, dx: float, dy: float) -> "Kept":
        a, b, c, d = self.box
        return replace(self, rows=tuple((x + dx, y + dy, t) for x, y, t in self.rows), box=(a + dx, b + dy, c + dx, d + dy if d else 0))

    def carried(self, dx: float, dy: float) -> "Kept":
        """ผู้ใช้ลากกล่องไปที่อื่น: ใต้ที่ใหม่ไม่มีอะไรที่กรอบนี้เคยดันลง."""
        return replace(self.moved(dx, dy), pushed=0.0, reach=0.0)


def _plain(t: str) -> str:
    return "".join(t.split())


def keep(para, text: str, opts, res) -> Kept | None:
    """จำกรอบหลังวางข้อความแล้ว (res = BlockResult). None = ไม่ได้ลากไว้ หรือมีบรรทัดว่างคั่น (อ่านกลับมาเป็นคนละย่อหน้าอยู่แล้ว)."""
    box, rows, text = opts.box or para.box, res.plan.rows if res.plan else [], clean_text(text)
    if not box or not rows or any(r.z <= r.a for r in rows):
        return None
    want = opts.size_k if abs(opts.size_k - 1) > 1e-3 or not para.kept else para.kept.full
    down = max(0.0, (para.kept.pushed if para.kept else 0.0) + res.pushed)
    reach = (res.push[1] + res.push[2] if res.push else para.kept.reach if para.kept else 0.0) if down > 0.5 else 0.0
    return Kept(tuple((r.x, r.y, _plain(text[r.a:r.z])) for r in rows),
                tuple("\n" if text[r.nxt - 1:r.nxt] == "\n" else " " if r.nxt > r.z else "" for r in rows[:-1]),
                box, para.align, para.justified, down, reach, want / res.plan.k if want / res.plan.k > 1.001 else 1.0)


def _runs(p, gone: set) -> list:
    """ย่อหน้าที่ถูกดึงบางบรรทัดออก -> ส่วนที่เหลือ (บรรทัดติดกันยังเป็นย่อหน้าเดียวกัน)."""
    out, at = [], []
    for i, ln in enumerate(p.lines):
        if id(ln) in gone:
            at = []
        elif at:
            at.append(i)
        else:
            at = [i]; out.append(at)
    return [replace(p, lines=[p.lines[i] for i in r], breaks=[p.breaks[i] for i in r[:-1]]) for r in out]


def _part(ln, a: int, z: int):
    """ตัวที่ a ถึง z ของบรรทัด (นับรวมช่องว่างนำหน้า) เป็นบรรทัดของตัวเอง. None = มีแต่ช่องว่าง."""
    full = ln.lead + ln.text
    while z > a and full[z - 1].isspace():
        z -= 1
    if z <= a:
        return None
    text = full[a:z].lstrip()
    b = z - len(text)
    x0, x1 = ln.at[b], max(ln.at[i] + ln.wide[i] for i in range(b, z))
    lo, hi = ln.at[a] if a else -1e9, x1 if z < len(full) else 1e9
    cut = lambda rects: [r for r in (pymupdf.Rect(max(q.x0, lo), q.y0, min(q.x1, hi), q.y1) for q in rects) if r.width > 0]
    side = {k: getattr(ln, k)[a:z] for k in ("styles", "xs", "at", "ys", "wide", "under")}
    return replace(ln, text=text, lead=full[a:b], origin=pymupdf.Point(ln.at[a], ln.ys[b] if len(ln.ys) == len(full) else ln.origin.y), bbox=pymupdf.Rect(x0, ln.bbox.y0, x1, ln.bbox.y1),
                   span_bboxes=cut(ln.span_bboxes), blanks=cut(ln.blanks), marks=[m for m in ln.marks if lo <= m[0] <= hi],
                   trail=ln.trail if z == len(full) else full[z].isspace(), **side)


def _glue(a, b):
    """สองส่วนของแถวเดียวกันที่ถูกเส้นตารางผ่ากลาง -> บรรทัดเดียว."""
    end = max(x + w for x, w in zip(a.at, a.wide))
    n = 1 if a.trail or b.at[0] - end > a.size * 0.12 else 0
    room = max(b.at[0] - end, 0.0)
    under = [*a.under, *[a.under[-1] & b.under[0]] * n, *b.under] if a.under and b.under else []
    return replace(a, text=a.text + " " * n + b.lead + b.text, bbox=a.bbox | b.bbox, span_bboxes=a.span_bboxes + b.span_bboxes, blanks=a.blanks + b.blanks,
                   marks=a.marks + b.marks, trail=b.trail, under_rules=a.under_rules + [u for u in b.under_rules if u not in a.under_rules], lim_r=b.lim_r, under=under,
                   styles=[*a.styles, *a.styles[-1:] * n, *b.styles], xs=[*a.xs, *[end + room / 2] * n, *b.xs], at=[*a.at, *[end] * n, *b.at], ys=[*a.ys, *a.ys[-1:] * n, *b.ys], wide=[*a.wide, *[room] * n, *b.wide])


def _find(lines: list, x: float, y: float, t: str) -> tuple | None:
    """แถวที่จำไว้อยู่ตรงไหนบนหน้า -> (บรรทัด, บรรทัดบนหน้าที่ใช้ไป, เศษที่ไม่ใช่ของแถวนี้).
    เส้นตารางผ่ากลางแถว = อ่านได้หลายชิ้น, ข้อความอื่นมาจ่อท้าย/หัวแถว = อ่านได้เป็นบรรทัดเดียวกัน."""
    near = sorted((ln for ln in lines if abs(ln.origin.y - y) < 0.8 or any(abs(v - y) < 0.8 for v in ln.ys)), key=lambda ln: ln.origin.x)
    whole = [ln for ln in near if abs(ln.origin.x - x) < 1.5 and abs(ln.origin.y - y) < 0.8 and _plain(ln.lead + ln.text) == t]
    if whole:
        ln = min(whole, key=lambda ln: abs(ln.origin.x - x) + abs(ln.origin.y - y))
        return ln, [ln], []
    got, used, rest, want = None, [], [], t
    for ln in near:
        full = ln.lead + ln.text
        if not want or len(ln.at) != len(full) or len(ln.wide) != len(full):
            continue
        starts = [i for i, v in enumerate(ln.at) if abs(v - x) < 1.5 and abs((ln.ys[i] if len(ln.ys) == len(full) else ln.origin.y) - y) < 0.8] if got is None else [0]
        for a in sorted(starts, key=lambda i: abs(ln.at[i] - x)):
            z, n = a, 0
            while z < len(full) and n < len(want) and (full[z].isspace() or full[z] == want[n]):
                n += not full[z].isspace(); z += 1
            if not n or n < len(want) and z < len(full):           # ตัวอักษรไม่ตรง
                continue
            one = _part(ln, a, z)
            got, want = _glue(got, one) if got else one, want[n:]
            used.append(ln); rest += [q for q in (_part(ln, 0, a), _part(ln, z, len(full))) if q]
            break
    return (got, used, rest) if got and not want else None


def apply(paras: list, kept: list) -> list:
    """รวมบรรทัดของกรอบที่ลากไว้กลับเป็นย่อหน้าเดียว (ในตาราง/คอลัมน์แคบ อ่านจากหน้าได้เป็นคนละกล่อง)."""
    taken: set = set()
    for k in reversed(kept):                     # อันล่าสุดมาก่อน
        got, mine, rest = [], set(), []
        for x, y, t in k.rows:
            hit = _find([ln for p in paras for ln in p.lines if id(ln) not in taken and id(ln) not in mine], x, y, t)
            if hit is None:
                break
            got.append(hit[0]); mine |= {id(ln) for ln in hit[1]}; rest += hit[2]
        if len(got) < len(k.rows):
            continue
        n, base = next((i, p) for i, p in enumerate(paras) if any(id(ln) in mine for ln in p.lines))
        box = replace(base, lines=got, breaks=list(k.breaks), justified=k.justified, align=k.align, col_right=k.box[2], cover=[], kept=k)
        out: list = []
        for i, p in enumerate(paras):
            hit = any(id(ln) in mine for ln in p.lines)
            out += ([box] if i == n else []) + (_runs(p, mine) if hit else [p])
        paras = out + [replace(base, lines=[ln], breaks=[], cover=[], kept=None) for ln in rest]
        taken |= {id(ln) for ln in got}
    return paras


def pushed(kept: list, push: tuple | None) -> list:
    """เนื้อหาถูกดันลง (BlockResult.push = จาก y, ถึง y, ระยะ): กรอบตามข้อความของมันไป."""
    if not push:
        return kept
    low = lambda k: replace(k, reach=k.reach + push[2]) if push[0] <= k.reach <= push[1] + 0.5 else k
    return [low(k.moved(0, push[2]) if push[0] <= k.rows[0][1] <= push[1] else k) for k in kept]


# ------------------------------------------------------------------ กล่องที่วางทับกัน
def pick(paras: list, x: float, y: float):
    """ย่อหน้าที่มีตัวหนังสือตรงจุดนี้. หลายอันทับกัน: อันที่จุดนี้อยู่บนตัวหนังสือจริง แล้วอันที่เล็กกว่า —
    กล่องเล็กที่วางทับย่อหน้าใหญ่ต้องคลิกได้เสมอ ส่วนอันใหญ่ยังคลิกได้จากที่ว่างรอบๆ."""
    off = lambda r: max(r.x0 - x, x - r.x1, r.y0 - y, y - r.y1, 0.0)
    hit = [(off(ln.ink), p.bbox.get_area(), i) for i, p in enumerate(paras) for ln in p.lines if off(ln.bbox) <= 2]
    return paras[min(hit)[2]] if hit else None


def lies_on(pa, other) -> bool:
    """pa เป็นกล่องเล็กที่วางทับตัวหนังสือของ other: ขอบและลูกศรของ pa จับได้ก่อนตัวหนังสือข้างใต้."""
    if pa.bbox.get_area() >= other.bbox.get_area():
        return False
    over = lambda a, b: min((r := a.ink & b.ink).width, r.height) > min(a.size, b.size) * 0.3      # น้อยกว่านี้ = แค่บรรทัดที่อยู่ชิดกัน
    return any(over(a, b) for a in pa.lines for b in other.lines)


# ------------------------------------------------------------------ จุดจับ
def middle(f) -> dict:
    """กรอบ (QRectF) -> จุดกึ่งกลางของแต่ละด้าน (x, y)."""
    cx, cy = f.center().x(), f.center().y()
    return {"l": (f.left(), cy), "r": (f.right(), cy), "t": (cx, f.top()), "b": (cx, f.bottom())}


def side_at(f, x: float, y: float, typing: bool = False) -> str | None:
    """เมาส์ (px) อยู่ที่ลูกศรด้านไหนของกรอบ. typing = กำลังพิมพ์อยู่ในกรอบ: ข้างในเป็นที่วางเคอร์เซอร์ทั้งหมด."""
    best = None
    for k, (cx, cy) in middle(f).items():
        side = k in "lr"
        out = {"l": cx - x, "r": x - cx, "t": cy - y, "b": y - cy}[k]            # > 0 = นอกกรอบ
        along, half = (abs(y - cy), f.height()) if side else (abs(x - cx), f.width())
        deep = 1 if typing else min(IN, f.width() / 4) if side else min(IN, max(1.0, (f.height() - 8) / 2))
        if -deep <= out <= OUT and along <= max(3.0, min(9.0, half / 4)) and (best is None or abs(out) < best[0]):
            best = abs(out), k
    return best and best[1]


def pull(f, side: str, dx: float, dy: float, tall: float, need: tuple, page) -> tuple[tuple, str]:
    """ลากด้าน side ของกรอบ f (Rect, pt) ไป (dx, dy) -> (กรอบใหม่, ติดขอบอะไรอยู่).
    tall = ขอบล่างที่ผู้ใช้ตั้งไว้ก่อนหน้า (0 = ไม่ได้ตั้ง), need = (กว้าง, สูง) น้อยสุดที่ข้อความใช้, page = กรอบกระดาษ."""
    x0, y0, x1, y1 = f
    page = pymupdf.Rect(page) + (EDGE, EDGE, -EDGE, -EDGE)
    w, h = min(need[0], x1 - x0), min(need[1], y1 - y0)
    edge = "[สุดขอบกระดาษ]"
    if side in "lr":
        low, high, now = (x0 + w, max(page.x1, x1), x1 + dx) if side == "r" else (min(page.x0, x0), x1 - w, x0 + dx)
        at = min(max(now, low), high)
        full = (now > high) if side == "r" else (now < low)
        note = edge if full else "[แคบสุดแล้ว] คำที่ยาวที่สุดต้องใช้ที่เท่านี้" if at != now else ""
        return ((x0, y0, at, tall) if side == "r" else (at, y0, x1, tall)), note
    if side == "b":
        at = min(max(y1 + dy, y0 + h), max(page.y1, y1))
        return (x0, y0, x1, at), edge if y1 + dy > at else "[เตี้ยสุดแล้ว] ข้อความต้องใช้ที่เท่านี้" if at != y1 + dy else ""
    at = max(min(y0 + dy, max(page.y1 - h, y0)), min(page.y0, y0))
    return (x0, at, x1, y1), edge if at != y0 + dy else ""
