"""เปรียบเทียบ PDF 2 ไฟล์: ข้อความ (ไทย/อังกฤษ/ตัวเลข) + ภาพ/เส้น/ตรายาง. ไม่มีหน้าจอ (ดู compare_ui.py).

หลักการ
- เทียบเป็น "คำ" ไม่ใช่บรรทัด: ตัดบรรทัดใหม่หรือข้อความเลื่อนหน้า ไม่นับว่าต่าง
- จำนวนช่องว่าง, แบบอักษร, ขนาด, สี ไม่นับว่าต่าง; ตัวพิมพ์เล็ก/ใหญ่ เครื่องหมาย และตัวเลขทุกตัวนับ
- ลองเรียงข้อความ 2 แบบ (ตามไฟล์ / ตามตำแหน่งที่ตาเห็น) ใช้แบบที่จับคู่ได้มากกว่า เพราะสองไฟล์อาจมาจากคนละโปรแกรม
- หน้าที่มาจาก OCR ติดธง ocr เสมอ (ตัวอ่านผิดได้ ผู้ใช้ต้องดูภาพเอง)
พิกัดทั้งหมด = พิกัดที่ตาเห็น (หักการหมุนหน้าแล้ว)."""
from __future__ import annotations

import bisect
import difflib
import re
from collections import Counter
from dataclasses import dataclass, field

import pymupdf

from .thaitext import FLAGS_TEXT, PUA_THAI, tokenize

KINDS = {"edit": "แก้", "add": "เพิ่ม", "del": "ถูกลบ", "move": "ย้ายที่", "gfx": "ภาพ",
         "pageadd": "เพิ่มหน้า", "pagedel": "หน้าถูกลบ", "pagemove": "ย้ายหน้า"}


@dataclass(slots=True)
class Tok:
    key: str                 # ใช้เทียบ
    text: str                # ใช้แสดง
    rect: pymupdf.Rect
    page: int
    chunk: int = 0           # คำที่ติดกัน (คั่นด้วยช่องว่าง) — แสดงทั้งก้อน
    line: int = 0            # บรรทัดตามที่ตาเห็น
    cell: int = 0            # ช่อง: ช่วงที่ไม่มีช่องว่างกว้างคั่น


@dataclass
class Change:
    kind: str
    a: list = field(default_factory=list)      # [(หน้า, Rect)] ในไฟล์เดิม
    b: list = field(default_factory=list)      # ในไฟล์ใหม่
    old: str = ""
    new: str = ""
    context: str = ""                          # คำที่อยู่ก่อนหน้าในบรรทัดเดียวกัน
    ocr: bool = False
    at_a: tuple | None = None                  # ไม่มีของฝั่งนี้: จุดที่ควรอยู่ (หน้า, Point)
    at_b: tuple | None = None

    @property
    def label(self) -> str:
        return KINDS[self.kind]


@dataclass
class Result:
    changes: list
    pages: list                                # [(หน้าเดิม|None, หน้าใหม่|None)]
    ocr_a: set = field(default_factory=set)
    ocr_b: set = field(default_factory=set)
    unread_a: set = field(default_factory=set)  # หน้าที่เป็นภาพและอ่านไม่ได้: ไม่ได้เทียบข้อความ
    unread_b: set = field(default_factory=set)
    gfx_skipped: list = field(default_factory=list)  # คู่หน้าที่ไม่ได้เทียบภาพ/เส้น
    words: int = 0                             # จำนวนคำที่ตรงกัน
    ink_a: list = field(default_factory=list)  # กรอบคำต่อหน้า (ใช้วางป้ายไม่ให้บังตัวหนังสือ)
    ink_b: list = field(default_factory=list)

    def counts(self) -> Counter:
        return Counter(c.kind for c in self.changes)


# ---------------------------------------------------------------- อ่านคำ
_SAME = {"\u00a0": " ", "\u2007": " ", "\u202f": " ", "\t": " ", "–": "-", "—": "-", "‐": "-", "‑": "-", "−": "-", "’": "'", "‘": "'",
         "“": '"', "”": '"', "\u00ad": "-", "\u200b": "", "\ufeff": "", "ﬁ": "fi", "ﬂ": "fl", "ﬀ": "ff", "ﬃ": "ffi", "ﬄ": "ffl"}
_VOWEL = set("\u0e31") | {chr(c) for c in range(0x0e34, 0x0e3b)}
_TONE = {chr(c) for c in range(0x0e48, 0x0e4d)}
_PART = re.compile(r"[\u0e00-\u0e7f]+|[^\W_\u0e00-\u0e7f]+(?:[.,/:'\-][^\W_\u0e00-\u0e7f]+)*|([^\w\s])\1{2,}|_{3,}|.", re.S)


def _chars(raw: list) -> list:
    """[(ตัวอักษร, Rect)] -> แบบมาตรฐาน: สระอำที่ถูกแยก, วรรณยุกต์สลับสระ, ขีด/เครื่องหมายคำพูดหลายแบบ."""
    out: list = []
    for c, r in raw:
        c = _SAME.get(c, c)
        c = chr(PUA_THAI[ord(c)]) if len(c) == 1 and ord(c) in PUA_THAI else c
        if not c:
            continue
        if c == "\u0e32" and out and out[-1][0] == "\u0e4d":
            out[-1] = ("\u0e33", out[-1][1] | r); continue
        if c == "\u0e32" and len(out) > 1 and out[-1][0] in _TONE and out[-2][0] == "\u0e4d":     # น + ํ + ้ + า
            tone = out.pop(); out[-1] = tone; out.append(("\u0e33", r)); continue
        if c in _VOWEL and out and out[-1][0] in _TONE:
            tone = out.pop(); out += [(c, r), tone]; continue
        out += [(x, r) for x in c]
    return out


def page_tokens(page: pymupdf.Page, pno: int) -> list[Tok]:
    """คำทั้งหมดในหน้า ตามลำดับในไฟล์ (ใส่เลขบรรทัด/ช่องตามที่ตาเห็นให้แล้ว)."""
    m, box = page.rotation_matrix, page.rect
    toks: list[Tok] = []
    seen: dict = {}
    chunk = 0
    for b in page.get_text("rawdict", flags=FLAGS_TEXT).get("blocks", []):
        for ln in b.get("lines", []):
            raw = []
            for sp in ln["spans"]:
                for ch in sp["chars"]:
                    raw.append((ch["c"], pymupdf.Rect(ch["bbox"]) * m))
            word: list = []
            for c, r in [*_chars(raw), (" ", None)]:
                if not c.isspace():
                    word.append((c, r)); continue
                if not word:
                    continue
                chunk += 1
                s, pos = "".join(x[0] for x in word), 0
                for part in _PART.finditer(s):
                    t = part.group()
                    for w in (tokenize(t) if "\u0e00" <= t[0] <= "\u0e7f" else [t]):
                        rs = [x[1] for x in word[pos:pos + len(w)]]; pos += len(w)
                        rect = pymupdf.Rect(rs[0])
                        for x in rs[1:]:
                            rect |= x
                        key = w[0] * 3 if len(w) > 2 and len(set(w)) == 1 and not w.isalnum() else w       # เส้นประ ....... ยาวไม่เท่ากัน = เหมือนกัน
                        if not rect.intersects(box):
                            continue
                        spot = (key, round(rect.x0 / 2), round(rect.y0 / 2))
                        if spot in seen:            # พิมพ์ซ้ำที่เดิม (ทำตัวหนาปลอม)
                            continue
                        seen[spot] = 1
                        toks.append(Tok(key, w, rect, pno, chunk))
                word = []
    _layout(toks)
    return toks


def _layout(toks: list[Tok]) -> None:
    """เลขบรรทัด/ช่องตามตำแหน่งที่ตาเห็น."""
    line, yc, h, row = -1, None, 0.0, []
    cell = 0

    def close():
        nonlocal cell
        row.sort(key=lambda t: t.rect.x0)
        prev = None
        for t in row:
            if prev is None or t.rect.x0 - prev > max(10.0, 1.1 * t.rect.height):
                cell += 1
            t.cell = cell
            prev = max(prev or 0, t.rect.x1) if prev is not None else t.rect.x1
    for t in sorted(toks, key=lambda t: (t.rect.y0 + t.rect.y1)):
        c = (t.rect.y0 + t.rect.y1) / 2
        if yc is None or c - yc > 0.5 * max(4.0, min(h, t.rect.height)):
            close(); row = []; line += 1; yc, h = c, t.rect.height
        t.line = line; row.append(t)
    close()


# ---------------------------------------------------------------- จับคู่คำ
def _lis(pairs: list) -> list:
    """คู่ (i, j) เรียงตาม i -> ชุดที่ j เพิ่มขึ้นยาวที่สุด."""
    tails, idx, back = [], [], [-1] * len(pairs)
    for k, (_i, j) in enumerate(pairs):
        p = bisect.bisect_left(tails, j)
        back[k] = idx[p - 1] if p else -1
        if p == len(tails):
            tails.append(j); idx.append(k)
        else:
            tails[p] = j; idx[p] = k
    out, k = [], idx[-1] if idx else -1
    while k >= 0:
        out.append(pairs[k]); k = back[k]
    return out[::-1]


def match_keys(A: list, B: list) -> list:
    """คู่ (i, j) ของคำที่ตรงกัน ลำดับไม่ไขว้กัน. หมุดคำที่มีครั้งเดียวก่อน (เอกสารยาวไม่ช้า) แล้วเทียบละเอียดระหว่างหมุด."""
    out: list = []
    stack = [(0, len(A), 0, len(B))]
    while stack:
        a0, a1, b0, b1 = stack.pop()
        while a0 < a1 and b0 < b1 and A[a0] == B[b0]:
            out.append((a0, b0)); a0 += 1; b0 += 1
        while a0 < a1 and b0 < b1 and A[a1 - 1] == B[b1 - 1]:
            a1 -= 1; b1 -= 1; out.append((a1, b1))
        n, m = a1 - a0, b1 - b0
        if not n or not m:
            continue
        if n * m <= 250_000:
            for i, j, k in difflib.SequenceMatcher(None, A[a0:a1], B[b0:b1], autojunk=False).get_matching_blocks():
                out += [(a0 + i + x, b0 + j + x) for x in range(k)]
            continue
        pins = []
        for g in (4, 2, 1):
            ga = [tuple(A[i:i + g]) for i in range(a0, a1 - g + 1)]; gb = [tuple(B[j:j + g]) for j in range(b0, b1 - g + 1)]
            ca, cb = Counter(ga), Counter(gb)
            where = {t: b0 + j for j, t in enumerate(gb) if cb[t] == 1}
            pins = _lis([(a0 + i, where[t]) for i, t in enumerate(ga) if ca[t] == 1 and t in where])
            if pins:
                break
        if not pins:             # ไม่มีคำเฉพาะเลย: แบ่งครึ่ง (กันเวลาบานปลาย)
            if n + m > 6000:
                stack += [(a0, a0 + n // 2, b0, b0 + m // 2), (a0 + n // 2, a1, b0 + m // 2, b1)]; continue
            for i, j, k in difflib.SequenceMatcher(None, A[a0:a1], B[b0:b1]).get_matching_blocks():
                out += [(a0 + i + x, b0 + j + x) for x in range(k)]
            continue
        pa, pb = a0, b0
        for i, j in pins:
            if i >= pa and j >= pb:
                stack.append((pa, i, pb, j)); out.append((i, j)); pa, pb = i + 1, j + 1
        stack.append((pa, a1, pb, b1))
    return sorted(out)


def _visual(toks: list[Tok]) -> list[Tok]:
    return sorted(toks, key=lambda t: (t.page, t.line, t.rect.x0))


def _match(ta: list[Tok], tb: list[Tok]):
    """(คำไฟล์เดิม, คำไฟล์ใหม่, คู่) ในลำดับที่จับคู่ได้มากที่สุด."""
    best = None
    for order in (lambda t: t, _visual):
        x, y = order(ta), order(tb)
        p = match_keys([t.key for t in x], [t.key for t in y])
        # คะแนน: จำนวนคำที่ตรง หักด้วยจำนวนจุดที่ขาดตอน (ตรงติดกันยาวๆ ดีกว่าตรงกระจาย)
        breaks = sum(1 for (i, j), (k, l) in zip(p, p[1:]) if k != i + 1 or l != j + 1)
        s = len(p) - 0.2 * breaks
        if best is None or s > best[0] + 0.5:
            best = (s, x, y, p)
        if len(p) == len(ta) == len(tb):
            break
    return best[1:]


# ---------------------------------------------------------------- สร้างรายการจุดต่าง
def _text(ts: list[Tok]) -> str:
    out, prev = "", None
    for t in ts:
        out += (" " if prev is not None and prev.chunk != t.chunk or prev is not None and prev.page != t.page else "") + t.text
        prev = t
    return out


def _rects(ts: list[Tok]) -> list:
    """กรอบต่อบรรทัด/ช่อง."""
    out: dict = {}
    for t in ts:
        k = (t.page, t.line, t.cell)
        out[k] = out[k] | t.rect if k in out else pymupdf.Rect(t.rect)
    return [(k[0], r) for k, r in out.items()]


def _groups(ts: list[Tok]) -> list:
    out: list = []
    for t in ts:
        k = (t.page, t.line, t.cell)
        if not out or out[-1][0] != k:
            out.append((k, []))
        out[-1][1].append(t)
    return [g for _k, g in out]


def _tail(s: str, n: int) -> str:
    """n ตัวท้าย ตัดที่ช่องว่าง/ต้นคำ ไม่ผ่ากลางคำไทย."""
    if len(s) <= n:
        return s
    out = ""
    for w in reversed([w for part in re.findall(r"\s+|\S+", s) for w in tokenize(part)]):
        if len(out) + len(w) > n:
            break
        out = w + out
    return out.strip()


class _Text:
    """คู่คำ -> รายการจุดต่าง."""

    def __init__(self, ta, tb, pages: dict, ocr_a, ocr_b):
        self.A, self.B, pairs = _match(ta, tb)
        self.pages, self.ocr_a, self.ocr_b = pages, ocr_a, ocr_b
        self.pairs = self._tidy(pairs)

    def _tidy(self, pairs):
        """คำสั้น/เครื่องหมายที่บังเอิญตรงกันคั่นกลางจุดต่างในช่องเดียวกัน -> รวมเป็นจุดเดียว (อ่านรู้เรื่องกว่า)."""
        runs, cur = [], []
        for p in pairs:
            if cur and p == (cur[-1][0] + 1, cur[-1][1] + 1):
                cur.append(p)
            else:
                cur and runs.append(cur); cur = [p]
        cur and runs.append(cur)
        keep = []
        for r in runs:
            (i, j), (k, l) = r[0], r[-1]
            weak = sum(len(self.A[x].key) for x, _y in r if self.A[x].key[0].isalnum()) <= (2 if len(r) == 1 else 0)
            A, B = self.A, self.B
            inside = 0 < i and k + 1 < len(A) and 0 < j and l + 1 < len(B) and A[i - 1].cell == A[i].cell == A[k + 1].cell and B[j - 1].cell == B[j].cell == B[l + 1].cell
            hole = lambda q: q[0] - 1 not in self._ia and q[1] - 1 not in self._ib
            self._ia = {x for x, _ in keep}; self._ib = {y for _, y in keep}
            if weak and inside and hole((i, j)):
                continue
            keep += r
        return keep

    def changes(self) -> list[Change]:
        A, B, out = self.A, self.B, []
        i = j = 0
        for k, l in [*self.pairs, (len(A), len(B))]:
            if k > i or l > j:
                out += self._split(i, k, j, l)
            i, j = k + 1, l + 1
        return self._moves(self._settle(out))

    def _near(self, a: list[Tok], b: list[Tok]) -> bool:
        p = self.pages.get(a[0].page, a[0].page)
        return abs(p - b[0].page) <= 1           # ข้อความล้นไปหน้าถัดไปได้

    def _split(self, i, k, j, l) -> list:
        """ช่วงที่ไม่ตรงกัน -> จุดต่าง (แยกตามช่องของตาราง ไม่รวมหลายช่องเป็นก้อนเดียว)."""
        ga, gb = _groups(self.A[i:k]), _groups(self.B[j:l])
        if ga and gb and len(ga) == len(gb):
            return [(x, y, i, j) for x, y in zip(ga, gb)]
        if ga and gb and (len(ga) > 1 or len(gb) > 1):      # จับคู่ช่องที่ตำแหน่งตรงกันก่อน ที่เหลือ = เพิ่ม/ลบ
            out, left = [], list(gb)
            for x in ga:
                y = next((y for y in left if self._same_place(x, y)), None)
                if y:
                    left.remove(y)
                out.append((x, y or [], i, j))
            solo = [n for n, o in enumerate(out) if not o[1]]
            if len(solo) == len(left):
                for n, y in zip(solo, left):
                    out[n] = (out[n][0], y, i, j)
                left = []
            if len(solo) == len(out) and left:              # จับช่องไม่ได้เลย: ข้อความต่อเนื่องที่ตัดบรรทัดต่างกัน
                return [(self.A[i:k], self.B[j:l], i, j)]
            return out + [([], y, i, j) for y in left]
        return [(self.A[i:k], self.B[j:l], i, j)]

    def _same_place(self, x, y, tol=14.0) -> bool:
        a, b = x[0].rect, y[0].rect
        return self._near(x, y) and abs(a.y0 - b.y0) < tol and (abs(a.x0 - b.x0) < tol or abs(x[-1].rect.x1 - y[-1].rect.x1) < tol)

    def _settle(self, parts: list) -> list:
        """ลำดับอ่านต่างกันแต่อยู่ตำแหน่งเดิม = ไม่ต่าง."""
        dele = [p for p in parts if p[0] and not p[1]]
        gone = set()
        for q in parts:
            if q[0] or not q[1]:
                continue
            key = [t.key for t in q[1]]
            for d in dele:
                if id(d) not in gone and [t.key for t in d[0]] == key and self._same_place(d[0], q[1], 8.0):
                    gone |= {id(d), id(q)}; break
        return [p for p in parts if id(p) not in gone and (p[0] or p[1])]

    def _chunk(self, seq: list[Tok], part: list[Tok]) -> list[Tok]:
        """ขยายให้ครบคำที่ติดกัน (เลขที่ตู้ รหัสสินค้า) เพื่อแสดงผล."""
        if not part or any("\u0e00" <= c <= "\u0e7f" for t in part for c in t.key):
            return part
        ids = {(t.page, t.chunk) for t in part}
        full = [t for t in seq if (t.page, t.chunk) in ids]
        return full if len(full) <= len(part) + 6 and not any("\u0e00" <= t.key[0] <= "\u0e7f" for t in full) else part

    def _anchor(self, seq, n):
        """จุดระหว่างคำก่อนหน้ากับคำถัดไป (ฝั่งที่ไม่มีข้อความนั้น)."""
        if n > 0:
            t = seq[n - 1]; return t.page, pymupdf.Point(t.rect.x1 + 1, t.rect.y1)
        if seq:
            t = seq[0]; return t.page, pymupdf.Point(t.rect.x0 - 1, t.rect.y1)
        return None

    def _make(self, kind, a, b, i, j) -> Change:
        sa = self._chunk(self.A, a) if kind == "edit" else a
        sb = self._chunk(self.B, b) if kind == "edit" else b
        old, new = _text(sa), _text(sb)
        if old == new:
            sa, sb, old, new = a, b, _text(a), _text(b)
        seq, first = (self.A, sa[0]) if sa else (self.B, sb[0])
        before = [t for t in seq if t.page == first.page and t.line == first.line and t.rect.x1 <= first.rect.x0 + 1]
        ctx = _text(sorted(before, key=lambda t: t.rect.x0)[-8:])
        at_a, at_b = None if sa else self._anchor(self.A, i), None if sb else self._anchor(self.B, j)
        pa, pb = {t.page for t in sa} | ({at_a[0]} if at_a else set()), {t.page for t in sb} | ({at_b[0]} if at_b else set())
        return Change(kind, _rects(sa), _rects(sb), old, new, _tail(ctx, 40), bool(pa & self.ocr_a or pb & self.ocr_b), at_a, at_b)

    def _moves(self, parts: list) -> list[Change]:
        out, dele = [], {}
        for p in parts:
            if p[0] and not p[1]:
                dele.setdefault(tuple(t.key for t in p[0]), []).append(p)
        taken = set()
        for p in parts:
            if p[1] and not p[0]:
                k = tuple(t.key for t in p[1])
                if dele.get(k) and sum(len(x) for x in k) >= 3:
                    d = dele[k].pop(0); taken |= {id(d), id(p)}
                    out.append((d, self._make("move", d[0], p[1], d[2], p[3])))
        for p in parts:
            if id(p) in taken:
                continue
            a, b, i, j = p
            if a and b and not self._near(a, b) and difflib.SequenceMatcher(None, _text(a), _text(b)).ratio() < 0.5:
                out += [(p, self._make("del", a, [], i, j)), (p, self._make("add", [], b, i, j))]
            else:
                out.append((p, self._make("edit" if a and b else "del" if a else "add", a, b, i, j)))
        return [c for _p, c in out]


# ---------------------------------------------------------------- ภาพ เส้น ตรายาง
TILE = 6
MAX_GFX = 12


def _tiles(page: pymupdf.Page):
    """ความมืดที่สุดของแต่ละช่อง 6×6 pt."""
    pix = page.get_pixmap(colorspace=pymupdf.csGRAY, alpha=False)
    w, h, st, s = pix.width // TILE, pix.height // TILE, pix.stride, pix.samples
    rows = []
    for ty in range(h):
        base = [s[(ty * TILE + k) * st:(ty * TILE + k) * st + w * TILE] for k in range(TILE)]
        if all(min(b, default=255) > 235 for b in base):
            rows.append([255] * w); continue
        rows.append([min(min(b[x:x + TILE]) for b in base) for x in range(0, w * TILE, TILE)])
    return rows


def _gfx(pa, pb, ta: list[Tok], tb: list[Tok], pairs: list) -> tuple[list, list]:
    """บริเวณที่มีภาพ/เส้นเฉพาะไฟล์เดิม, เฉพาะไฟล์ใหม่ (ไม่นับตัวหนังสือ — เทียบเป็นคำไปแล้ว)."""
    A, B = _tiles(pa), _tiles(pb)
    ys = sorted({(round(a.rect.y0), round(b.rect.y0 - a.rect.y0, 1)) for a, b in pairs})

    def shift(y, back):          # เนื้อหาถูกดันลง: เทียบกับตำแหน่งที่เลื่อนไปแล้ว
        if not ys:
            return 0.0
        k = min(bisect.bisect_left(ys, (y, -9999)), len(ys) - 1)
        k = min((x for x in (k - 1, k) if x >= 0), key=lambda x: abs(ys[x][0] - y))
        return -ys[k][1] if back else ys[k][1]

    def mask(ts, W, H):
        m = set()
        for t in ts:
            r = t.rect + (-2, -3, 2, 3)
            m |= {(x, y) for y in range(max(0, int(r.y0 // TILE)), min(H, int(r.y1 // TILE) + 1))
                  for x in range(max(0, int(r.x0 // TILE)), min(W, int(r.x1 // TILE) + 1))}
        return m
    ma, mb = mask(ta, len(A[0]) if A else 0, len(A)), mask(tb, len(B[0]) if B else 0, len(B))

    def only(X, Y, mx, my, back):
        got = set()
        H, W = len(Y), len(Y[0]) if Y else 0
        rev = sorted({(y + d, d) for y, d in ys}) if back else ys
        for y, row in enumerate(X):
            dark = [x for x, v in enumerate(row) if v < 205 and (x, y) not in mx]
            if not dark:
                continue
            yp = y * TILE
            if rev:
                k = min(bisect.bisect_left(rev, (yp, -9999)), len(rev) - 1)
                near = {round((-rev[q][1] if back else rev[q][1]) / TILE) for q in (k - 1, k) if q >= 0} | {0}
            else:
                near = {0}
            for x in dark:
                hit = False
                for d in near:
                    for ny in range(max(0, y + d - 1), min(H, y + d + 2)):
                        for nx in range(max(0, x - 1), min(W, x + 2)):
                            if Y[ny][nx] <= row[x] + 45 or (nx, ny) in my:
                                hit = True; break
                        if hit:
                            break
                    if hit:
                        break
                if not hit:
                    got.add((x, y))
        return got
    return _blobs(only(A, B, ma, mb, False)), _blobs(only(B, A, mb, ma, True))


def _blobs(cells: set) -> list[pymupdf.Rect]:
    out, left = [], set(cells)
    while left:
        todo, box = [left.pop()], []
        while todo:
            x, y = todo.pop(); box.append((x, y))
            for dx in range(-3, 4):
                for dy in range(-3, 4):
                    q = (x + dx, y + dy)
                    if q in left:
                        left.discard(q); todo.append(q)
        if len(box) >= 3:
            xs, ys = [p[0] for p in box], [p[1] for p in box]
            out.append(pymupdf.Rect(min(xs) * TILE, min(ys) * TILE, (max(xs) + 1) * TILE, (max(ys) + 1) * TILE))
    return sorted(out, key=lambda r: (r.y0, r.x0))


# ---------------------------------------------------------------- ทั้งไฟล์
def _page_map(tx: _Text, na: int, nb: int, size_a: list, size_b: list) -> dict:
    votes: dict = {}
    for i, j in tx.pairs:
        votes.setdefault(tx.A[i].page, Counter())[tx.B[j].page] += len(tx.A[i].key)
    out, used = {}, set()
    for a, c in sorted(votes.items(), key=lambda v: -max(v[1].values())):
        for b, n in c.most_common():
            if b not in used and n >= 0.15 * min(size_a[a] or 1, size_b[b] or 1):
                out[a] = b; used.add(b); break
    return out


def _fill(pmap: dict, na: int, nb: int, size_a: list, size_b: list, sim) -> None:
    """หน้าที่ยังไม่มีคู่: หน้าที่ถูกย้าย (ข้อความคล้ายกัน) แล้วค่อยจับตามลำดับ (หน้าภาพ หรือแก้ทั้งหน้า)."""
    A = [a for a in range(na) if a not in pmap]; B = [b for b in range(nb) if b not in pmap.values()]
    for s, a, b in sorted(((sim(a, b), a, b) for a in A for b in B if size_a[a] and size_b[b]), reverse=True):
        if s >= 0.5 and a in A and b in B:
            pmap[a] = b; A.remove(a); B.remove(b)
    for a in list(A):
        lo = max((pmap[x] for x in pmap if x < a), default=-1); hi = min((pmap[x] for x in pmap if x > a), default=nb)
        b = next((b for b in B if lo < b < hi and bool(size_a[a]) == bool(size_b[b]) and (not size_a[a] or na == nb)), None)
        if b is not None:
            pmap[a] = b; A.remove(a); B.remove(b)


def compare_steps(da: pymupdf.Document, db: pymupdf.Document, ocr_a=(), ocr_b=(), unread_a=(), unread_b=(), graphics: bool = True):
    """ตัวสร้าง: yield (สัดส่วน 0-1, ข้อความ) ระหว่างทำ แล้ว return Result. ทำในเธรดหลัก (MuPDF ใช้ข้ามเธรดไม่ได้)."""
    na, nb = da.page_count, db.page_count
    ocr_a, ocr_b, unread_a, unread_b = set(ocr_a), set(ocr_b), set(unread_a), set(unread_b)
    TA, TB = [], []
    for n, (d, T, name) in enumerate(((da, TA, "เดิม"), (db, TB, "ใหม่"))):
        for i in range(d.page_count):
            yield 0.5 * (n * na + i) / (na + nb), f"อ่านข้อความไฟล์{name} หน้า {i + 1}/{d.page_count}"
            T.append(page_tokens(d[i], i))
    yield 0.5, "กำลังจับคู่ข้อความ"
    size_a, size_b = ([sum(len(t.key) for t in p) for p in T] for T in (TA, TB))
    flat = lambda T, ps: [t for i in ps for t in T[i]]
    tx = _Text(flat(TA, range(na)), flat(TB, range(nb)), {}, ocr_a, ocr_b)
    pmap = _page_map(tx, na, nb, size_a, size_b)
    bag = lambda ts: Counter(t.key for t in ts if len(t.key) > 1)

    def sim(a, b):
        x, y = bag(TA[a]), bag(TB[b])
        return 2 * sum((x & y).values()) / max(1, sum(x.values()) + sum(y.values()))
    _fill(pmap, na, nb, size_a, size_b, sim)
    spill_a, spill_b = Counter(tx.A[i].page for i, _ in tx.pairs), Counter(tx.B[j].page for _, j in tx.pairs)
    # หน้าที่ไม่มีคู่แต่ข้อความส่วนใหญ่มีอยู่ในหน้าอื่นของอีกไฟล์ = ข้อความล้นไปหน้าใหม่ ไม่ใช่หน้าที่เพิ่ม/ลบ
    spill_a = {a for a in range(na) if a not in pmap and TA[a] and spill_a[a] >= 0.5 * len(TA[a])}
    spill_b = {b for b in range(nb) if b not in pmap.values() and TB[b] and spill_b[b] >= 0.5 * len(TB[b])}
    changes: list[Change] = []
    order = _lis(sorted(pmap.items()))                     # หน้าที่ลำดับเดิม; นอกนั้น = ถูกย้าย
    moved = sorted(set(pmap.items()) - set(order))
    for a in range(na):
        if a not in pmap and a not in spill_a:
            changes.append(Change("pagedel", a=[(a, da[a].rect)], old=_text(TA[a])[:200], ocr=a in ocr_a))
    for b in range(nb):
        if b not in pmap.values() and b not in spill_b:
            changes.append(Change("pageadd", b=[(b, db[b].rect)], new=_text(TB[b])[:200], ocr=b in ocr_b))
    for a, b in moved:
        changes.append(Change("pagemove", a=[(a, da[a].rect)], b=[(b, db[b].rect)], old=str(a + 1), new=str(b + 1)))
    texts = [(sorted([a for a, _ in order] + list(spill_a)), sorted([b for _, b in order] + list(spill_b))), *(([a], [b]) for a, b in moved)]
    pair_of: dict = {}
    words = 0
    for pa, pb in texts:
        t = _Text(flat(TA, pa), flat(TB, pb), pmap, ocr_a, ocr_b)
        changes += t.changes(); words += len(t.pairs)
        for i, j in t.pairs:
            x, y = t.A[i], t.B[j]
            if pmap.get(x.page) == y.page:
                pair_of.setdefault(x.page, []).append((x, y))
    skipped = []
    for n, (a, b) in enumerate(sorted(pmap.items()) if graphics else ()):
        yield 0.55 + 0.45 * n / max(1, len(pmap)), f"เทียบภาพและเส้น หน้า {a + 1}/{na}"
        ra, rb = da[a].rect, db[b].rect
        if a in ocr_a or b in ocr_b or a in unread_a and b not in unread_b or b in unread_b and a not in unread_a \
                or abs(ra.width - rb.width) > 0.03 * ra.width or abs(ra.height - rb.height) > 0.03 * ra.height:
            skipped.append((a, b)); continue
        x, y = _gfx(da[a], db[b], TA[a], TB[b], pair_of.get(a, []))
        if len(x) + len(y) > MAX_GFX:                      # ต่างกระจายทั้งหน้า: จุดเดียวพอ ไม่ใช่ร้อยจุด
            j = lambda rs: [(rs[0] | pymupdf.Rect(min(r.x0 for r in rs), min(r.y0 for r in rs), max(r.x1 for r in rs), max(r.y1 for r in rs)))] if rs else []
            x, y = j(x), j(y)
        while x or y:
            r = x.pop(0) if x else None
            q = next((q for q in y if r is not None and (q & r).is_valid and not (q & r).is_empty), None) if r else y.pop(0)
            if r is not None and q is not None:
                y.remove(q)
            c = Change("gfx", [(a, r)] if r else [], [(b, q)] if q else [])
            c.old, c.new = ("มีภาพ/เส้น" if r else ""), ("มีภาพ/เส้น" if q else "")
            c.at_a = None if r else (a, pymupdf.Point(q.x0, q.y0)); c.at_b = None if q else (b, pymupdf.Point(r.x0, r.y0))
            changes.append(c)
    back = {b: a for a, b in pmap.items()}

    def place(c: Change):
        if c.b:
            p, r = c.b[0]; return p, 0, r.y0, r.x0
        a, r = c.a[0]
        if c.at_b:
            return c.at_b[0], 0, c.at_b[1].y - 8, c.at_b[1].x
        near = max((x for x in pmap if x < a), default=None)
        return (pmap[near] if near is not None else -1), 1, a, 0
    changes.sort(key=place)
    pages = [(back.get(b), b) for b in range(nb)]
    for a in range(na):
        if a not in pmap:
            at = next((k for k, (x, _y) in enumerate(pages) if x is not None and x > a), len(pages))
            pages.insert(at, (a, None))
    yield 1.0, "เสร็จ"
    return Result(changes, pages, ocr_a, ocr_b, unread_a, unread_b, skipped, words, [[t.rect for t in p] for p in TA], [[t.rect for t in p] for p in TB])


def compare(da, db, **kw) -> Result:
    g = compare_steps(da, db, **kw)
    while True:
        try:
            next(g)
        except StopIteration as e:
            return e.value


# ---------------------------------------------------------------- ข้อความอธิบาย + รายงาน
def where(c: Change) -> str:
    if c.kind == "pagemove":
        return f"หน้าเดิม {c.a[0][0] + 1} → หน้าใหม่ {c.b[0][0] + 1}"
    pa, pb = (c.a[0][0] + 1 if c.a else None), (c.b[0][0] + 1 if c.b else None)
    if pa and pb:
        return f"หน้า {pb}" if pa == pb else f"หน้าเดิม {pa} / หน้าใหม่ {pb}"
    return f"หน้า {pb} ของไฟล์ใหม่" if pb else f"หน้า {pa} ของไฟล์เดิม"


def describe(c: Change) -> str:
    cut = lambda s, n=160: s if len(s) <= n else s[:n].rstrip() + "…"
    if c.kind == "gfx":
        return "ภาพ/เส้น/ตรายาง ต่างกัน" if c.a and c.b else "มีภาพ/เส้น/ตรายาง เพิ่มในไฟล์ใหม่" if c.b else "ภาพ/เส้น/ตรายาง หายไปจากไฟล์ใหม่"
    if c.kind == "pagemove":
        return "หน้านี้ถูกย้ายที่"
    if c.kind in ("pageadd", "pagedel"):
        return cut(c.new or c.old, 80)
    if c.kind == "edit":
        return f"{cut(c.old)}  →  {cut(c.new)}"
    return cut(c.old if c.kind == "del" else c.new)


def doubt(r: Result, c: Change) -> str:
    """คำที่หาไม่เจอในหน้าสแกน อาจยังอยู่ในภาพ แค่ OCR อ่านตก — ห้ามบอกว่าถูกลบเฉยๆ."""
    at, scans = (c.at_b, r.ocr_b) if c.kind == "del" else (c.at_a, r.ocr_a) if c.kind == "add" else (None, ())
    return "OCR ไม่พบคำนี้ในภาพสแกน อาจยังอยู่ — ดูภาพ" if at and at[0] in scans else ""


def notes(r: Result) -> list[str]:
    """สิ่งที่ผลเปรียบเทียบอาจพลาด — ต้องบอกผู้ใช้เสมอ."""
    f = lambda s: ", ".join(str(x + 1) for x in sorted(s)[:12]) + (" …" if len(s) > 12 else "")
    out = []
    for s, name in ((r.ocr_a, "เดิม"), (r.ocr_b, "ใหม่")):
        if s:
            out.append(f"[OCR] ไฟล์{name} หน้า {f(s)} เป็นภาพสแกน ตัวอ่านอาจผิด — ดูภาพประกอบด้วย")
    for s, name in ((r.unread_a, "เดิม"), (r.unread_b, "ใหม่")):
        if s:
            out.append(f"[อ่านไม่ได้] ไฟล์{name} หน้า {f(s)} เป็นภาพที่ไม่มีข้อความให้เทียบ")
    if r.gfx_skipped:
        out.append(f"[ไม่ได้เทียบภาพ] หน้า {f({b for _a, b in r.gfx_skipped})}: เทียบเฉพาะข้อความ (เป็นภาพสแกน หรือขนาดกระดาษต่างกัน)")
    return out


def tag_spot(box, w: float, h: float, words: list, used: list, page) -> tuple[float, float] | None:
    """มุมซ้ายบนของป้าย w×h ข้างกรอบ box ที่ไม่บังตัวหนังสือ/ป้ายอื่น/หลุดหน้า (หน่วยเดียวกันทั้งหมด, กรอบ = (x0,y0,x1,y1)). ไม่มีที่ว่าง = None."""
    x0, y0, x1, y1 = box
    mid = (y0 + y1 - h) / 2
    for x, y in ((x0 - w - 2, mid), (x0, y0 - h - 1), (x1 + 2, mid), (x0, y1 + 1), (x1 - w, y0 - h - 1), (x1 - w, y1 + 1), (x0 - w - 2, y0 - h), (x1 + 2, y1)):
        if x < page[0] or y < page[1] or x + w > page[2] or y + h > page[3]:
            continue
        if not any(x < r[2] and r[0] < x + w and y < r[3] - 1 and r[1] + 1 < y + h for r in (*words, *used)):
            return x, y
    return None


def tag_beside(spot, w: float, h: float, words: list, marks: list, used: list, page) -> tuple[float, float]:
    """ไม่มีที่ว่างข้างกรอบ (tag_spot = None): ที่ใกล้ spot ที่สุดที่ไม่ทับป้ายอื่นและไม่หลุดหน้า จึงเรียงข้างกัน.
    เลี่ยงจุดต่างอื่น (marks) และตัวหนังสือ (words) ถ้าไม่ต้องไปไกล. แถวนั้นแน่นจนไม่มีที่ = คืน spot (ในหน้า)."""
    x0, y0 = max(page[0], min(spot[0], page[2] - w)), max(page[1], min(spot[1], page[3] - h))
    reach = 8 * (h + 1)                         # ไกลกว่านี้ดูไม่ออกแล้วว่าเป็นป้ายของจุดไหน
    words, marks, used = ([r for r in rs if r[1] < y0 + h + reach and y0 - reach < r[3]] for rs in (words, marks, used))
    hit = lambda x, rs: next((r for r in rs if x < r[2] and r[0] < x + w), None)
    best = None
    for k in range(9):
        far = k * (h + 1)
        if best and far >= best[0]:
            break
        for y in {y0 + far, y0 - far}:
            if y < page[1] or y + h > page[3]:
                continue
            tags, spots, text = ([r for r in rs if y < r[3] and r[1] < y + h] for rs in (used, marks, words))
            for wall in (tags, tags + spots):
                for right in (True, False):
                    x = x0
                    while page[0] <= x and x + w <= page[2] and (r := hit(x, wall)):       # ชนอะไร = ขยับไปชิดข้างอันนั้น
                        x = r[2] + 1 if right else r[0] - w - 1
                    if x < page[0] or x + w > page[2]:
                        continue
                    cost = abs(x - x0) + far + (3 * h if hit(x, spots) else 0) + (h if hit(x, text) else 0)
                    if best is None or cost < best[0]:
                        best = cost, x, y
    return best[1:] if best else (x0, y0)


INK = {"edit": (0.04, 0.34, 0.82), "add": (0.04, 0.34, 0.82), "del": (0.1, 0.1, 0.1), "gfx": (0.42, 0.1, 0.6)}


def report(da: pymupdf.Document, db: pymupdf.Document, name_a: str, name_b: str, r: Result, items: list | None = None, tr=lambda s: s) -> pymupdf.Document:
    """รายงาน PDF: หน้าแรก = สรุป + รายการ, ต่อด้วยหน้าที่ต่างกันวางคู่ (เดิม | ใหม่) มีหมายเลขและป้ายข้อความทุกจุด."""
    from . import textbox as T
    items = r.changes if items is None else items
    num = {id(c): n for n, c in enumerate(r.changes, 1)}
    out = pymupdf.open(); W, H, M = 842, 595, 36
    st = T.plain(T.with_changes(T.TBStyle(), size=10)); big, small = T.with_changes(st, size=16), T.with_changes(st, size=8)
    page, y = None, H

    def put(text, style, x=M, width=W - 2 * M):
        nonlocal page, y
        h = T.fit_height(text, width, style)
        if page is None or y + h > H - M:
            page, y = out.new_page(width=W, height=H), M
        T.add_page_text(page, pymupdf.Rect(x, y, x + width, y + h), text, style, wrap=True); y += h - 2
    put(tr("ผลเปรียบเทียบไฟล์"), big)
    put(f"{tr('ไฟล์เดิม')}: {name_a}\n{tr('ไฟล์ใหม่')}: {name_b}", st)
    cnt = Counter(c.kind for c in items)
    hid = len(r.changes) - len(items)
    put(tr(f"ต่างกัน {len(r.changes)} จุด") + (" — " + tr(f"ซ่อนอยู่ {hid}") if hid else "") + (": " + " • ".join(f"{tr(KINDS[k])} {cnt[k]}" for k in KINDS if cnt[k]) if items else ""), st)
    for n in notes(r):
        put(tr(n), small)
    y += 6
    for c in items:
        put(f"{num[id(c)]}. [{tr(c.label)}]{' [OCR]' if c.ocr else ''} {tr(where(c))}: {tr(describe(c)) if c.kind in ('gfx', 'pagemove') else describe(c)}{'  (' + tr(doubt(r, c)) + ')' if doubt(r, c) else ''}", st)
    a2, b2 = (pymupdf.open("pdf", d.tobytes(encryption=pymupdf.PDF_ENCRYPT_NONE)) for d in (da, db))
    for d in (a2, b2):
        d.bake()                    # ช่องฟอร์ม/คอมเมนต์ต้องเห็นในรายงาน
    for pa, pb in r.pages:
        here = [c for c in items if any(p == pa for p, _ in c.a) or any(p == pb for p, _ in c.b)]
        if not here:
            continue
        pg = out.new_page(width=W, height=H)
        for side, (d, pno, name) in enumerate(((a2, pa, "ไฟล์เดิม"), (b2, pb, "ไฟล์ใหม่"))):
            x0 = 12 + side * (W / 2); cell = pymupdf.Rect(x0, 28, x0 + W / 2 - 24, H - 12)
            T.add_page_text(pg, pymupdf.Rect(x0, 8, x0 + W / 2 - 24, 24), f"{tr(name)} — " + (tr(f"หน้า {pno + 1}") if pno is not None else tr("ไม่มีหน้านี้")), small, wrap=False)
            if pno is None:
                continue
            pr = d[pno].rect; k = min(cell.width / pr.width, cell.height / pr.height)
            box = pymupdf.Rect(cell.x0, cell.y0, cell.x0 + pr.width * k, cell.y0 + pr.height * k)
            pg.show_pdf_page(box, d, pno); pg.draw_rect(box, color=(0.6, 0.6, 0.6), width=0.5)
            used, own = [], lambda c: [q for p, q in (c.b if side else c.a) if p == pno]
            f = lambda q: (box.x0 + q.x0 * k, box.y0 + q.y0 * k, box.x0 + q.x1 * k, box.y0 + q.y1 * k)
            marks = [f(q) for c in here if not c.kind.startswith("page") for q in own(c)]
            for c in here:
                rs = own(c)
                if not rs or c.kind in ("pageadd", "pagedel", "pagemove"):
                    continue
                col = INK.get(c.kind, INK["edit"])
                for q in rs:
                    q = pymupdf.Rect(box.x0 + q.x0 * k, box.y0 + q.y0 * k, box.x0 + q.x1 * k, box.y0 + q.y1 * k) + (-1, -1, 1, 1)
                    pg.draw_rect(q, color=col, width=0.9, dashes="[3 2] 0" if c.kind in ("del", "gfx") else None)
                q = rs[0]
                tag = T.with_changes(small, size=6, color=(1, 1, 1)); near = [f(z) for z in (r.ink_b if side else r.ink_a)[pno]]
                for t in (f"{num[id(c)]} {tr(c.label)}", str(num[id(c)])):
                    w = T_len(t) + 4; at = tag_spot(f(q), w, 8, near, used, tuple(box))
                    if at:
                        break
                at = at or tag_beside((f(q)[0] - 1, f(q)[1] - 9), w, 8, near, marks, used, tuple(box))
                lab = pymupdf.Rect(*at, at[0] + w, at[1] + 8); used.append(tuple(lab))
                pg.draw_rect(lab, color=col, fill=col, width=0.3)
                T.add_page_text(pg, lab + (-1, -3.2, 40, 6), t, tag, wrap=False)
    out.subset_fonts()
    return out


def T_len(t: str) -> float:
    from .textbox import bundled_font
    return pymupdf.Font(fontfile=bundled_font()).text_length(t, fontsize=6)
