"""จัดบรรทัดของย่อหน้าที่กำลังแก้ — บรรทัดที่ไม่ได้แก้ไม่ลบ ไม่วางใหม่ (หน้าตาเดิมทุกจุด).

plan()    = ข้อความใหม่แบ่งเป็นแถวตรงไหน แต่ละคำอยู่ที่ไหน แถวไหนเป็นบรรทัดเดิมที่ไม่ต้องแตะ
            ใช้ที่เดียวทั้งตอนวางลงหน้า (textedit.apply_block) และในกล่องแก้ (inlineedit) -> ตอนแก้กับตอนเสร็จตรงกัน
typeset() = วางเฉพาะแถวใหม่ลงหน้า ณ พิกัดที่กำหนด (จัดตัวอักษรด้วย HarfBuzz วรรณยุกต์ไทยถูกตำแหน่ง)
"""
from __future__ import annotations

import bisect
import difflib
import hashlib
import io
import re
from dataclasses import dataclass, field
from functools import lru_cache

import pymupdf

from . import widefont
from .thaitext import _CLUSTER, fix_new_fonts, html_escape, tokenize

_THAI = re.compile(r"[\u0e00-\u0e7f]")
_GLYPH = re.compile(r".[\u0e31\u0e33-\u0e3a\u0e47-\u0e4e]*", re.S)      # ตัวที่กินที่ 1 ตัว + สระบน/ล่าง/วรรณยุกต์/ำ ที่ต้องวางพร้อมกัน
_ALIKE = {0xA0: " ", 0xAD: "-"}      # ฟอนต์ Windows คืนช่องว่าง/ขีดเป็นรหัสอื่น: เทียบแล้วต้องถือว่าเหมือนกัน
_LOOSE = {"fallback", "substitute", "mixed"}      # ฟอนต์แทน: ตัวอักษรกว้างไม่เท่าของเดิม
WIDER = 0.035                         # ไฟล์ที่บีบช่องว่างให้พอดีบรรทัด: ยอมให้เกินได้เท่าเดิม ไม่เกินนี้


@lru_cache(maxsize=24)
def _font(data: bytes) -> pymupdf.Font:
    return pymupdf.Font(fontbuffer=data)


@dataclass
class Row:
    a: int                      # ช่วงตัวอักษรในข้อความ [a, z) ไม่รวมช่องว่างท้ายแถว
    z: int
    nxt: int                    # จุดเริ่มแถวถัดไป
    x: float                    # จุดเริ่มเส้นฐาน (pt)
    y: float = 0.0
    width: float = 0.0
    s: float = 1.0              # ขนาดตัวอักษรของแถวนี้ (เท่า) — ฟอนต์แทนที่กว้างไม่เท่าเดิม
    parts: list = field(default_factory=list)      # [(เริ่ม, จบ, x)] แต่ละคำอยู่ตรงไหน
    line: int = -1              # >= 0: บรรทัดเดิมบรรทัดนี้ ไม่ได้แก้
    dy: float = 0.0             # บรรทัดเดิมที่ต้องเลื่อนลง (หน้าตาเดิม)
    dx: float = 0.0             # บรรทัดเดิมที่ต้องเลื่อนไปด้านข้าง (ลากขอบซ้าย/บนของกรอบ)
    like: int = -1              # แถวใหม่ที่มาแทนบรรทัดเดิมบรรทัดนี้ (ระยะบรรทัด)
    hard: bool = False          # แถวแรกของย่อหน้า (ต้นข้อความ/หลัง Enter)
    at: list = field(default_factory=list)         # บรรทัดเดิม: จุดเริ่มของแต่ละตัวบนหน้าจริง


@dataclass
class Frame:
    """กรอบที่ผู้ใช้ลากขนาดเอง (core/boxsize.py): ข้อความตัดบรรทัดใหม่ตามความกว้าง ตัวอักษรขนาดเดิม แล้วเลื่อนทั้งก้อนตามขอบซ้าย/บน."""
    was: float                  # ขอบขวาของกรอบก่อนลาก
    dx: float = 0.0
    dy: float = 0.0


@dataclass
class Plan:
    rows: list
    k: float = 1.0              # ขนาดตัวอักษรเป็นกี่เท่าของเดิม
    adv: list = field(default_factory=list)     # กว้างของตัวอักษรทีละตัวตามฟอนต์ที่จะวาง
    least: float = 0.0          # กรอบแคบสุดที่ไม่ต้องหั่นคำ (คิดเฉพาะตอนมี Frame)

    @property
    def still(self) -> bool:
        """ทุกแถวเป็นบรรทัดเดิมที่เดิม = ไม่มีอะไรต้องเขียนลงหน้า."""
        return all(r.line >= 0 and not r.dx and not r.dy for r in self.rows)

    @property
    def fresh(self) -> list:
        """แถวที่ต้องวางใหม่."""
        return [r for r in self.rows if r.line < 0]

    def carets(self, r: Row) -> list:
        """ตำแหน่ง x ของช่องไฟหน้าตัวอักษรทุกตัวในแถว: r.a, r.a+1, … (รวมช่องว่างท้ายแถว) -> r.nxt."""
        out, pen = list(r.at), r.x + r.width
        for a, z, x in r.parts if not r.at else []:
            pen = x
            for i in range(a, z):
                out.append(pen); pen += self.adv[i] * r.s
        for i in range(r.z, r.nxt):
            out.append(pen); pen += self.adv[i]
        return [*out, pen]


# ------------------------------------------------------------------ เทียบข้อความเดิมกับใหม่
_LAST: list = [None, None]


def opcodes(base: str, text: str) -> list[tuple]:
    """SequenceMatcher.get_opcodes() ที่ตัดส่วนต้น/ท้ายที่เหมือนกันออกก่อน (เรียกทุกครั้งที่กดแป้น)."""
    base, text = base.translate(_ALIKE), text.translate(_ALIKE)
    if _LAST[0] == (base, text):
        return _LAST[1]
    n0, n1, a, b = len(base), len(text), 0, 0
    while a < min(n0, n1) and base[a] == text[a]:
        a += 1
    while b < min(n0, n1) - a and base[n0 - 1 - b] == text[n1 - 1 - b]:
        b += 1
    out = [("equal", 0, a, 0, a)] if a else []
    o, t = base[a:n0 - b], text[a:n1 - b]
    if len(o) * len(t) > 250_000:          # วางทับก้อนใหญ่มาก: ถือว่าเปลี่ยนทั้งก้อน (ไม่งั้นหน่วงทุกตัวที่พิมพ์)
        out.append(("replace", a, n0 - b, a, n1 - b))
    else:
        out += [(tag, i1 + a, i2 + a, j1 + a, j2 + a)
                for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, o, t, autojunk=False).get_opcodes()]
    if b:
        out.append(("equal", n0 - b, n0, n1 - b, n1))
    _LAST[:] = (base, text), out
    return out


# ------------------------------------------------------------------ ความกว้างตัวอักษร
def run_font(fonts: dict, key, ch: str, base: float, k: float) -> tuple[bytes, float, bool]:
    """(ฟอนต์, ขนาด, เป็นฟอนต์เสริมไหม) ที่จะใช้วางตัวอักษรนี้จริง. ฟอนต์เสริม = คำไทย หรือเฉพาะตัวที่ฟอนต์หลักไม่มี (ช่องที่ 8)."""
    f = fonts.get(key) or next(iter(fonts.values()))
    size = (key[3] if key else base) * k
    if f[4] and (ch in f[7] if len(f) > 7 else _THAI.match(ch)):
        return f[4], size * (f[6] if len(f) > 6 else 1.0), True
    if widefont.is_wide(ch) and widefont.lacks(_font(f[0]), ch):
        return widefont.full(), size, True
    return f[0], size * (f[5] if len(f) > 5 and f[5] else 1.0), False


def advances(text: str, styles: list, fonts: dict, base: float, k: float) -> list[float]:
    out, seen = [], {}
    for ch, key in zip(text, styles):
        c = (ch, key)
        if c not in seen:
            if ch == "\n":
                seen[c] = 0.0
            else:
                fb, size, _th = run_font(fonts, key, ch, base, k)
                seen[c] = _font(fb).text_length(" " if ch in "\u00a0\t" else ch, fontsize=1) * size
        out.append(seen[c])
    return out


@dataclass
class _Old:
    """บรรทัดเดิม 1 บรรทัดบนหน้า วัดจากตำแหน่งจริงของตัวอักษร."""
    at: list                    # จุดเริ่มของแต่ละตัว
    real: list                  # ตัวถัดไปเริ่มห่างไปเท่าไร (รวมช่องว่างที่ถูกยืด/ระยะตัวอักษรของไฟล์)
    tight: list                 # เท่าเดิม แต่ช่องว่างที่ถูกยืดนับเท่าปกติ (บีบกลับได้)
    big: set                    # ตัวแรกหลังช่องว่างกว้างมาก (จัดคอลัมน์ด้วยช่องว่าง): อยู่ที่เดิมเหมือน tab
    ratio: float                # ระยะระหว่างตัวอักษรในคำเป็นกี่เท่าของฟอนต์ที่จะวาง
    x: float
    end: float                  # ขอบขวาของตัวที่เห็น

    @property
    def need(self) -> float:
        return sum(self.tight)


def _old_line(ln, text: str, adv: list, off: int, stretched: bool, exact: bool) -> _Old:
    x, at = ln.origin.x, ln.at[off:]
    base = [i for i, w in enumerate(adv) if w > 0.01]          # ตัวที่กินที่ (ไม่ใช่สระบน/วรรณยุกต์)
    if ln.ocr or not exact or len(at) != len(text) or not base:
        pos, acc = [], x
        for w in adv:
            pos.append(acc); acc += w
        return _Old(pos, list(adv), list(adv), set(), 1.0, x, ln.bbox.x1)
    real, size = [0.0] * len(text), max(ln.size, 1.0)
    inner = want = 0.0
    for i, j in zip(base, base[1:]):
        real[i] = at[j] - at[i] if -0.3 * size < at[j] - at[i] else adv[i]
        if not text[i].isspace() and not text[j].isspace() and abs(real[i] - adv[i]) < 0.4 * size:
            inner, want = inner + real[i], want + adv[i]
    ratio = inner / want if want > size else 1.0
    ratio = ratio if 0.8 < ratio < 1.25 else 1.0
    real[base[-1]] = adv[base[-1]] * ratio
    tight, big, i = list(real), set(), 0
    while i < len(text):
        j = i
        while j < len(text) and text[j].isspace():
            j += 1
        if j > i:
            got, usual = sum(real[i:j]), sum(adv[i:j]) * ratio
            if got - usual > size:
                big.add(j)
            if got > usual and (stretched or j in big):
                tight[i:j] = [adv[q] * ratio for q in range(i, j)]
        i = max(j, i + 1)
    return _Old(at, real, tight, big, ratio, x, at[base[-1]] + real[base[-1]])


# ------------------------------------------------------------------ แบ่งแถว
def _skip(text: str, p: int) -> int:
    """ข้ามช่องว่างท้ายแถว (ไม่ข้ามการขึ้นบรรทัดใหม่)."""
    while p < len(text) and text[p] != "\n" and text[p].isspace():
        p += 1
    return p


def _cuts(text: str, a: int, z: int) -> list[int]:
    """จุดสิ้นสุดของแต่ละคำในช่วง [a, z)."""
    out, p = [], a
    for t in tokenize(text[a:z]):
        p += len(t); out.append(p)
    return out or [z]


def _fill_row(text: str, a: int, cuts: list, adv: list, room: float, walls=()) -> int:
    """เติมคำจาก a ให้ได้มากที่สุดใน room -> จุดจบ."""
    end, run, p = a, 0.0, a
    for c in cuts[bisect.bisect_right(cuts, a):]:
        if p in walls and end > a:
            break
        run += sum(adv[p:c])
        if not text[p:c].strip():
            p = c; continue
        if run > room and end > a:
            break
        if run > room:              # คำแรกยาวกว่าทั้งแถว: หั่นทีละตัว (สระ/วรรณยุกต์ติดกับพยัญชนะเสมอ)
            q, w = a, 0.0
            for m in _CLUSTER.finditer(text, a, c):
                g = sum(adv[m.start():m.end()])
                if q > a and w + g > room:
                    break
                q, w = m.end(), w + g
            return q
        end = p = c
    return end


def _spread(text: str, parts: list, adv: list, s: float, slack: float) -> list:
    """ช่องว่างหลายตัวที่กว้าง/แคบกว่าปกติ (จัดคอลัมน์): วางเป็นช่วงๆ ให้เต็มช่วงเดิม ไม่งั้นอ่านกลับมาเป็นคนละบรรทัด."""
    out = []
    for (a, b, x), (_a, _b, after) in zip(parts, [*parts[1:], (0, 0, None)]):
        w = a + len(text[a:b].rstrip())
        start = x + sum(adv[a:w]) * s
        lag = after - start - sum(adv[w:b]) * s if after is not None else 0.0
        n = min(b - w, int(abs(lag) / slack) + 1)
        if n < 2:
            out.append((a, b, x)); continue
        at = [w + (b - w) * i // n for i in range(n)]
        out.append((a, at[1], x) if w > a else (a, at[1], start))
        out += [(p, q, start + (after - start) * (p - w) / (b - w)) for p, q in zip(at[1:], [*at[2:], b])]
    return out


def _apart(text: str, a: int, z: int, stops: set, real: list, adv: list, slack: float) -> set:
    """ไฟล์ที่บีบ/ขยายระยะห่างตัวอักษร (Word: Character spacing): จุดที่ต้องแยกวาง ให้ทุกตัวเพี้ยนจากที่เดิมไม่เกิน slack
    ไม่งั้นคำที่วางด้วยความกว้างของฟอนต์ล้ำไปทับคำถัดไป."""
    out, lag = set(), 0.0
    for m in _GLYPH.finditer(text, a, z):
        p = m.start()
        if p in stops or text[p].isspace():
            lag = 0.0
        elif abs(lag) > slack:
            out.add(p); lag = 0.0
        lag += sum(real[p:m.end()]) - sum(adv[p:m.end()])
    return out


def rough(para, text: str, uk: float = 1.0) -> Plan:
    """แผนสำรองเมื่อคำนวณแผนจริงไม่ได้: แถวละบรรทัดที่กด Enter ตัวอักษรกว้างเท่ากัน."""
    f, rows, at = para.first, [], 0
    adv = [0.0 if c == "\n" else f.size * uk * 0.5 for c in text]
    gap = f.size * uk * 1.3
    for n, t in enumerate(text.split("\n")):
        z = at + len(t)
        rows.append(Row(at, z, min(z + 1, len(text)), f.origin.x, f.origin.y + n * gap, sum(adv[at:z]), parts=[(at, z, f.origin.x)], hard=True))
        at = z + 1
    return Plan(rows, uk, adv)


def _shift(rows: list, fr: Frame | None) -> list:
    """เลื่อนทุกแถวตามขอบซ้าย/บนของกรอบ (บรรทัดเดิมยังเป็นบรรทัดเดิม แค่ย้ายที่)."""
    for r in rows if fr and (fr.dx or fr.dy) else []:
        r.x += fr.dx; r.y += fr.dy
        r.at = [v + fr.dx for v in r.at]
        r.parts = [(a, z, v + fr.dx) for a, z, v in r.parts]
        if r.line >= 0:
            r.dx += fr.dx; r.dy += fr.dy
    return rows


def _least(para, text: str, wide: list, left: float) -> float:
    """กว้างของคำที่ยาวที่สุด รวมระยะที่บรรทัดเยื้องเข้าไป."""
    most, at = 0.0, 0
    for t in tokenize(text):
        most, at = max(most, sum(wide[at:at + len(t.rstrip())])), at + len(t)
    return most + max(0.0, max(ln.origin.x for ln in para.lines) - left) * (para.align == "left")


def plan(para, text: str, sf, left: float, right: float, lh: float, uk: float = 1.0, scale: float = 1.0, frame: Frame | None = None) -> Plan:
    """แบ่ง text เป็นแถว. left/right/lh = textedit.block_room(); uk = ขนาดที่ผู้ใช้ตั้ง, scale = ย่อให้พอดี (เท่าของเดิม).
    frame = กรอบที่ผู้ใช้ลากขนาดเอง: left/right คือขอบของกรอบนั้น."""
    lines, first, k = para.lines, para.first, uk * scale
    if frame:                                            # คิดที่ตำแหน่งเดิมก่อน แล้วค่อยเลื่อนทั้งก้อน: บรรทัดที่ตัดที่เดิมยังเป็นบรรทัดเดิม
        left, right = left - frame.dx, right - frame.dx
    turn = frame is not None and abs(right - frame.was) > 0.01      # กว้างเปลี่ยน = ตัดบรรทัดใหม่
    was_right = frame.was if turn else right
    n, n1 = len(lines), len(text)
    old, st0, spans = para.joined()
    un0 = para.underlines()
    default = next((s for s in st0 if s), None)
    st0 = [s or default for s in st0]
    st1 = sf.styles if len(sf.styles) == n1 else [default] * n1
    un1 = sf.under if len(sf.under) == n1 else [0] * n1
    same_size = abs(k - 1) < 1e-6
    adv = advances(text, st1, sf.fonts, first.size, k)
    src, to = [-1] * n1, [-1] * (len(old) + 1)           # ตัวอักษรใหม่ -> เดิม, เดิม -> ใหม่ (-1 = เปลี่ยน/พิมพ์ใหม่)
    to[len(old)] = n1
    for tag, i1, i2, j1, _j2 in opcodes(old, text):
        for d in range(i2 - i1 if tag == "equal" else 0):
            to[i1 + d] = j1 + d
            if st0[i1 + d] == st1[j1 + d] and un0[i1 + d] == un1[j1 + d]:
                src[j1 + d] = i1 + d

    if same_size and not turn and not sf.whole and n1 == len(old) and src == list(range(n1)):       # ยังไม่ได้แก้อะไร: บรรทัดเดิมทุกบรรทัด
        rows = [Row(s, e, spans[i + 1][0] if i + 1 < n else n1, ln.origin.x, ln.origin.y, ln.bbox.x1 - ln.origin.x, line=i, like=i,
                    hard=not i or para.breaks[i - 1] == "\n",
                    at=ln.at[len(ln.at) - (e - s):] if len(ln.at) >= e - s else [])
                for i, (ln, (s, e)) in enumerate(zip(lines, spans))]
        for r in rows:
            r.parts = [] if r.at else [(r.a, r.z, r.x)]
        return Plan(_shift(rows, frame), k, adv, _least(para, text, adv, left) if frame else 0.0)

    # ---- ย่อหน้าจริง (คั่นด้วย Enter) ของบรรทัดเดิม
    head = [0] * n
    for i in range(1, n):
        head[i] = i if para.breaks[i - 1] == "\n" else head[i - 1]
    last = [i == n - 1 or para.breaks[i] == "\n" for i in range(n)]
    cont = [lines[i].origin.x for i in range(n) if head[i] != i]
    single = para.align in ("right", "center") and (n == 1 or frame is not None)

    # ---- วัดบรรทัดเดิมจากตำแหน่งจริงของตัวอักษร -> คำที่ไม่ได้แก้อยู่ที่เดิม และตัดบรรทัดที่เดิม แม้ฟอนต์ที่จะวางกว้างไม่เท่ากัน
    a0 = advances(old, st0, sf.fonts, first.size, 1.0)
    was = []
    for i, (ln, (s, e)) in enumerate(zip(lines, spans)):
        off = len(ln.lead) if i and head[i] != i else 0      # ต่อบรรทัด: ช่องว่างนำหน้าไม่อยู่ในข้อความ
        was.append(_old_line(ln, old[s:e], a0[s:e], off, para.justified,
                             not sf.whole and all(st0[q] in sf.fonts for q in range(s, e))))
    home, here = [], 0                                       # ตัวอักษรใหม่อยู่ในช่วงของบรรทัดเดิมบรรทัดไหน
    real, tight = [], []
    for i in range(n1):
        q = src[i]
        while q >= 0 and here < n - 1 and q >= spans[here + 1][0]:
            here += 1
        home.append(here)
        d = q - spans[here][0]
        kept = q >= 0 and 0 <= d < len(was[here].real)
        real.append(was[here].real[d] * k if kept else adv[i] * was[here].ratio)
        tight.append(was[here].tight[d] * k if kept else adv[i] * was[here].ratio)
    over = max((o.need / (was_right - o.x) - 1 for o in was if was_right > o.x + 1), default=0.0)
    over = min(max(0.0, over), WIDER)
    edge = right if turn else max((was[i].end for i in range(n) if not last[i]), default=right)     # ขอบขวาของบรรทัดที่เต็ม

    def at(hard: bool, j: int) -> float:
        """ขอบซ้ายของแถว: แถวแรกของย่อหน้า / แถวต่อ."""
        if single:
            return left
        if hard:
            return lines[head[j]].origin.x
        if head[j] != j:
            return lines[j].origin.x
        if j + 1 < n and head[j + 1] == j:
            return lines[j + 1].origin.x
        return min(cont) if cont else lines[j].origin.x

    begins = {s: i for i, (s, e) in reversed(list(enumerate(spans))) if e > s}

    def untouched(q: int, hard: bool) -> int:
        """บรรทัดเดิมที่เริ่มตรงนี้และเนื้อเดิมทั้งบรรทัด (-1 = ไม่มี)."""
        j = begins.get(src[q], -1) if same_size and not sf.whole and q < n1 and src[q] >= 0 else -1
        if j < 0:
            return -1
        s, e = spans[j]
        if q + e - s > n1 or any(src[q + d] != s + d for d in range(e - s)):
            return -1
        if turn and para.justified and not last[j] and abs(was[j].end - right) > 0.5:
            return -1                                    # ชิดสองขอบ: ตัดที่เดิมแต่ขอบขวาย้ายแล้ว ต้องยืด/หดตามกรอบ
        return j if (head[j] == j) == hard or abs(lines[j].origin.x - at(hard, j)) < 0.05 else -1

    walls: set = set()                                   # แถวห้ามเลยจุดนี้

    def words(q: int, z: int) -> list[int]:
        """จุดที่ตัดบรรทัดได้ในช่วง [q, z). รอยตัดบรรทัดเดิม = ตัดได้เสมอ และคำที่ตามมาต้องขึ้นไปพร้อมกันทั้งก้อนที่เดิมไม่พอดีบรรทัด
        (Word ตัดคำไทยหยาบกว่าพจนานุกรมเรา: ไม่งั้นแก้ตัวเดียวแล้วเศษคำไหลขึ้นทุกบรรทัด)."""
        out = set(_cuts(text, q, z))
        for i in range(n - 1):
            if last[i]:
                continue
            e = to[spans[i][1] - 1] + 1 if spans[i][1] and to[spans[i][1] - 1] >= 0 else -1
            b = to[spans[i + 1][0]] if to[spans[i + 1][0]] >= 0 else _skip(text, e) if e > 0 else -1
            if not q < b < z:
                continue
            out.add(b)
            e = e if 0 < e <= b else b
            if (was[i].big or was[i + 1].big) and b - e == spans[i + 1][0] - spans[i][1]:
                walls.add(b)                             # บรรทัดแบบฟอร์มที่จัดด้วยช่องว่างกว้าง: ไม่ไหลรวมกับบรรทัดอื่น
            if turn and right < was_right:
                continue                                 # กรอบแคบลง: คำไหลลงอย่างเดียว ไม่มีอะไรต้องดึงขึ้น
            room = was_right - lines[i].origin.x
            free = (room * (1 + over) + 0.3 - was[i].need + 2 * lines[i].size * (not turn)) * k      # ลบไม่กี่ตัว: ยังไม่ดึงคำขึ้นมา บรรทัดที่เหลือไม่ขยับ
            for c in sorted(c for c in out if c > b):
                if c >= z or sum(tight[e:c]) > free:
                    out -= {m for m in out if b < m < c}
                    break
        return sorted(out)

    rows: list[Row] = []
    q, hard, cur, ref = 0, True, 0, 0                    # cur = บรรทัดเดิมที่แถวนี้มาแทน (-1 = หลุดจังหวะแล้ว), ref = บรรทัดเดิมล่าสุด
    cuts, seg = [], -1
    while not rows or q < n1 or hard:
        z = text.find("\n", q); z = n1 if z < 0 else z
        if z != seg:
            cuts, seg = words(q, z), z
        x = at(hard, cur if cur >= 0 else ref)
        room = right - x
        end = _fill_row(text, q, cuts, tight, room * (1 + over) + 0.3, walls)
        end = q + len(text[q:end].rstrip()) if text[q:end].strip() else end       # "TIME / " ช่องว่างติดมากับเครื่องหมาย: เป็นช่องว่างระหว่างแถว
        j = untouched(q, hard)
        if j >= 0 and end == q + spans[j][1] - spans[j][0]:       # เนื้อเดิม ตัดที่เดิม: ไม่แตะ
            p = _skip(text, end)
            nl = p < n1 and text[p] == "\n"
            rows.append(Row(q, end, p + nl, lines[j].origin.x, width=was[j].end - was[j].x, line=j, like=j, hard=hard, at=was[j].at))
            q, hard, cur, ref = p + nl, nl, j + 1 if j + 1 < n else -1, j
            continue
        nxt = _skip(text, end)
        done = nxt >= z
        rows.append(Row(q, end, z + 1 if done and z < n1 else max(nxt, end), x, like=cur, hard=hard))
        cur = cur + 1 if 0 <= cur < n - 1 and rows[-1].nxt == to[spans[cur + 1][0]] else -1
        if done and z >= n1:
            break
        q, hard = rows[-1].nxt, done
        if cur < 0 and q < n1 and src[q] in begins:      # กลับมาตรงกับต้นบรรทัดเดิม
            cur = begins[src[q]]
        if cur >= 0:
            ref = cur

    # ---- ตำแหน่งของแต่ละคำในแถว
    ink = [(ln.wide[len(ln.wide) - (e - s) + d], a0[s + d]) for ln, (s, e) in zip(lines, spans) if len(ln.wide) >= e - s
           for d in range(e - s) if not old[s + d].isspace() and a0[s + d] > 0.01]
    normal = bool(ink) and abs(sum(w for w, _a in ink) / sum(a for _w, a in ink) - 1) < 0.015      # ตัวอักษรในไฟล์กว้างเท่าฟอนต์ (ต่างกันแค่ระยะห่าง)
    seen = [i for i in range(n1) if not text[i].isspace()]
    whole = sum(tight[i] for i in seen) / max(sum(adv[i] for i in seen), 0.01)      # ฟอนต์แทนกว้างกว่า/แคบกว่าเดิมกี่เท่า (ทั้งย่อหน้า)
    for r in rows:
        if r.z <= r.a or r.line >= 0:
            continue
        exact = not {sf.fonts[st1[i]][3] for i in range(r.a, r.z) if st1[i] in sf.fonts} & _LOOSE
        inside = [i for i in range(r.a, r.z) if not text[i].isspace()]
        flat = sum(adv[i] for i in inside)
        fit = sum(tight[i] for i in inside) / flat if flat > first.size * k * 6 else whole      # แถวสั้น: ไม่กี่ตัวอักษรบอกสัดส่วนไม่ได้
        if abs(fit - 1) > (0.002 if not exact else 9.0 if normal else 0.03):
            r.s = min(max(fit, 0.8), 1.25)               # ฟอนต์แทน: ปรับขนาดเล็กน้อยให้กว้างเท่าเดิม
        gaps = [m.end() + r.a for m in re.finditer(r"\s+", text[r.a:r.z]) if m.start() and m.end() + r.a < r.z]
        gaps = [g for g in gaps if text[r.a:g].strip()]
        stops = set(gaps)
        if text[r.a].isspace():                          # ช่องว่างนำหน้า: คำแรกอยู่ที่เดิม
            stops.add(r.z - len(text[r.a:r.z].lstrip()))
        if exact and r.s == 1:                           # ระยะตัวอักษรของไฟล์: คำไทยที่ติดกันก็อยู่ที่เดิมด้วย
            stops |= {c for c in _cuts(text, r.a, r.z) if r.a < c < r.z and text[r.a:c].strip()}
            stops |= _apart(text, r.a, r.z, stops, real, adv, first.size * k * 0.012)
        stops = sorted(stops)
        # ชิดสองขอบ: คำจากหลายบรรทัดมาอยู่แถวเดียวกัน ช่องว่างที่บรรทัดเดิมยืดไว้ไม่เท่ากัน -> เริ่มจากช่องว่างปกติแล้วยืดเท่ากันทั้งแถว
        void = tight if para.justified and (turn or len({home[i] for i in inside if src[i] >= 0}) > 1) else real
        pen, xs, o = r.x, [r.x], was[r.like] if 0 <= r.like < n else None
        for a, b in zip([r.a, *stops], stops):
            word = len(text[a:b].rstrip()) + a
            pen += sum(real[a:word])
            d = src[b] - spans[r.like][0] if o and src[b] >= 0 else -1
            if o and same_size and 0 <= d < len(o.at) and home[b] == r.like and d in o.big:
                pen = max(o.at[d], pen + sum(tight[word:b]))              # คอลัมน์ที่จัดด้วยช่องว่าง: คำหลังช่องว่างอยู่ที่เดิม
            else:
                pen += sum(void[word:b])
            xs.append(pen)
        tail = [r.a, *stops][-1]
        r.width = pen + sum(real[tail:r.z]) - r.x
        room, full = right - r.x, r.nxt < n1 and text[r.nxt - 1] != "\n" and r.nxt > r.z
        extra = 0.0
        if gaps:
            if para.justified and full and (r.width >= (edge - r.x) * 0.75 or o and o.big):
                extra = edge - r.x - r.width
            elif r.width > room + 0.3:
                extra = room - r.width
            low = -min(sum(void[len(text[r.a:g].rstrip()) + r.a:g]) for g in gaps) * 0.6 * len(gaps)
            extra = max(extra, low)
            if extra > len(gaps) * 0.7 * first.size * k and not (o and o.big):      # ช่องว่างน้อยแต่ต้องยืดมาก (ไทย): ปล่อยชิดซ้าย ไม่ให้แถวขาดเป็นท่อน
                extra = 0.0
        if extra:
            xs = [v + extra * bisect.bisect_right(gaps, a) / len(gaps) for v, a in zip(xs, [r.a, *stops])]
            r.width += extra
        r.parts = list(zip([r.a, *stops], [*stops, r.z], xs))
        if single:
            anchor = (right if frame else first.bbox.x1) if para.align == "right" else (left + right if frame else first.bbox.x0 + first.bbox.x1) / 2
            move = (anchor - r.width if para.align == "right" else anchor - r.width / 2) - r.x
            r.x += move
            r.parts = [(a, b, v + move) for a, b, v in r.parts]
        joined = r.parts[:1]                             # คำที่ต่อกันพอดีอยู่แล้ว: วางเป็นชิ้นเดียว
        for a, b, v in r.parts[1:]:
            pa, _pb, pv = joined[-1]
            if abs(pv + sum(adv[pa:a]) * r.s - v) < 0.04:
                joined[-1] = (pa, b, pv)
            else:
                joined.append((a, b, v))
        r.parts = _spread(text, joined, adv, r.s, first.size * k * 0.4)

    # ---- เส้นฐาน: ระยะบรรทัดเดิมของแต่ละบรรทัด แถวที่เพิ่มใช้ระยะค่ากลาง
    back = frame is not None and para.kept is not None and abs(uk - para.kept.full) < 1e-6      # คืนขนาดเดิมของตัวที่เคยย่อให้พอดี: ตอนย่อเส้นฐานไม่ได้ขยับ
    y = first.origin.y + (0.0 if back else first.size * (uk - 1) * 0.8)     # ตัวใหญ่ขึ้น: ขอบบนอยู่ที่เดิม
    used: set = set()
    for i, r in enumerate(rows):
        if i:
            g = lines[r.like].origin.y - lines[r.like - 1].origin.y if r.like > 0 and r.like not in used else 0.0
            y += (g if g > 1 else lh) * k
        used.add(r.like)
        r.y = y
        if r.line >= 0:
            r.dy = 0.0 if abs(y - lines[r.line].origin.y) < 0.01 else y - lines[r.line].origin.y
            if not r.dy:
                r.y = y = lines[r.line].origin.y
            if single and turn:                          # ชิดขวา/กึ่งกลาง: บรรทัดเดิมตามขอบกรอบไป
                b = lines[r.line].bbox
                move = right - b.x1 if para.align == "right" else (left + right - b.x0 - b.x1) / 2
                if abs(move) > 0.5:
                    r.x, r.dx, r.at, r.parts = r.x + move, move, [v + move for v in r.at], [(p, q, v + move) for p, q, v in r.parts]
    return Plan(_shift(rows, frame), k, adv, _least(para, text, tight, left) if frame else 0.0)


# ------------------------------------------------------------------ วางลงหน้า
def compose(page, text: str, sf, rows: list, base: float, k: float, color):
    """วางแถวที่ให้มาบนหน้าเปล่าขนาดเท่า page ณ พิกัดของแผน -> (เอกสาร 1 หน้า, ฟอนต์ที่ใช้) หรือ (None, [])."""
    css, files, cls, items = ["body,p{margin:0;padding:0;white-space:pre;}"], {}, {}, []

    wide = frozenset(c for r in rows for c in text[r.a:r.z] if widefont.is_wide(c))

    def family(fb, ext):
        h = hashlib.md5(fb).hexdigest()[:12]
        if h not in files:
            files[h] = (fb, f"f{h}.{ext if ext in ('ttf', 'otf', 'cff') else 'ttf'}")
            css.append(f"@font-face{{font-family:f{h};src:url({files[h][1]});}}")
        return f"f{h}"

    def style(i, s):
        key = sf.styles[i]
        fb, size, th = run_font(sf.fonts, key, text[i], base, k * s)
        if fb is widefont.full():                        # จีน/ญี่ปุ่น/เกาหลี: ฝังเฉพาะตัวที่ใช้
            fb = widefont.mini(wide, *(key[1:3] if key else (False, False)))
        c = (key, th, s, fb if th else None)
        if c not in cls:
            f = sf.fonts.get(key) or next(iter(sf.fonts.values()))
            col = "#%02x%02x%02x" % tuple(int(v * 255) for v in (key[4] if key else color)[:3])
            cls[c] = (f"s{len(cls)}", size)
            css.append(f".{cls[c][0]}{{font-family:{family(fb, 'ttf' if th else f[1])};font-size:{size:.3f}px;color:{col};}}")
        return cls[c]

    for r in rows:
        for n, (a, z, x) in enumerate(r.parts):
            tail = " " if n == len(r.parts) - 1 and text[r.z:r.nxt].strip("\n") else ""      # เว้นวรรคก่อนขึ้นบรรทัด (ไทย) ต้องไม่หาย
            html, em, i = "", 0.0, a
            while i < z:
                name, size = style(i, r.s)
                j = i + 1
                while j < z and style(j, r.s)[0] == name:
                    j += 1
                html += f'<span class="{name}">{html_escape(text[i:j].replace(chr(9), " "))}{tail if j >= z else ""}</span>'
                em, i = max(em, size), j
            if html:
                items.append((x, r.y, em, html))
    if not items:
        return None, []
    # หนึ่งชิ้น = หนึ่ง <p> สูงพอดีกรอบเดียว: Story ไหลลงกรอบละชิ้น ได้พิกัดตรงเป๊ะโดยโหลดฟอนต์ครั้งเดียว
    # (เส้นฐานของ MuPDF ในแถวสูง H = 0.8em + (H - em) / 2)
    arch = pymupdf.Archive()
    for fb, name in files.values():
        arch.add(fb, name)
    story = pymupdf.Story(html="".join(f'<p style="line-height:{em * 3:.3f}px">{h}</p>' for _x, _y, em, h in items),
                          user_css="".join(css), archive=arch)
    paper = pymupdf.Rect(0, 0, page.rect.width, page.rect.height)

    def where(n, _filled):
        x, y, em, _h = items[min(n, len(items) - 1)]
        top = y - page.rect.y0 - 0.8 * em - em
        return (paper if n == 0 else None), pymupdf.Rect(x - page.rect.x0, top, x + 20000, top + em * 3 + 0.02), None

    buf = io.BytesIO()
    writer = pymupdf.DocumentWriter(buf)
    story.write(writer, where)
    writer.close()
    tmp = pymupdf.open("pdf", buf.getvalue())
    if tmp.page_count != 1:
        raise ValueError("วางข้อความไม่สำเร็จ")
    return tmp, [fb for fb, _name in files.values()]


def typeset(page, text: str, sf, pl: Plan, base: float, color):
    """วางแถวใหม่ทั้งหมดของแผนลงหน้า -> เอกสารชั่วคราวที่มีเฉพาะข้อความที่วาง (ไว้วัดตำแหน่งเส้นใต้) หรือ None."""
    tmp, fonts = compose(page, text, sf, pl.fresh, base, pl.k, color)
    if tmp is not None:
        doc, start = page.parent, page.parent.xref_length()
        page.show_pdf_page(page.rect, tmp, 0, overlay=True)
        fix_new_fonts(doc, start, fonts)
    return tmp
