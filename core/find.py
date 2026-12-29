"""ค้นหาทุกไฟล์ และค้นหา-แทนที่.

- ค้นจากตัวอักษรของหน้าโดยตรง: ไม่สนตัวพิมพ์ใหญ่-เล็ก, ข้ามบรรทัดได้, รองรับไทยทุกแบบที่ไฟล์เก็บ (ํ+า, วรรณยุกต์ก่อนสระ, รูปอักษรเฉพาะฟอนต์)
- ตัวเลข: 1250 = 1,250 = 1,250.00 (เทียบค่า) แต่ 1250 ใน 11250 ถูกบอกว่า 'เป็นส่วนของเลขอื่น'
- แทนที่: ข้อความบนหน้าใช้ BlockEditor ตัวเดียวกับการแก้ด้วยมือ (ฟอนต์/สีเดิม) โดยไม่ดันเนื้อหาอื่น; กล่องข้อความและช่องฟอร์มแก้ที่ตัวมันเอง
  ทุกย่อหน้าลองวางบนสำเนาและอ่านกลับก่อน — ไม่ผ่าน = ข้ามพร้อมเหตุผล ไม่ฝืนวาง
"""
from __future__ import annotations

import re
import unicodedata
from array import array
from collections import Counter
from dataclasses import dataclass, field, replace as _dc
from decimal import Decimal

import pymupdf

from . import formfield as FF
from . import textbox as TB
from .pagetree import content_only
from .thaitext import FLAGS_TEXT, PUA_THAI, normalize_thai

PART, FORM = "part", "form"            # เป็นส่วนของเลข/คำที่ยาวกว่า, เลขค่าเดียวกันแต่เขียนต่างกัน
MIN_SCALE = 0.7                        # ย่อตัวอักษรเล็กกว่านี้ = อ่านยาก ให้ผู้ใช้แก้เอง

_VOWEL = set("\u0e31\u0e34\u0e35\u0e36\u0e37\u0e38\u0e39\u0e3a")
_TONE = set("\u0e48\u0e49\u0e4a\u0e4b\u0e4c")
_MARK = _VOWEL | _TONE | {"\u0e47", "\u0e4d", "\u0e4e", "\u0e33"}
_SKIP = set("\u200b\u200c\u200d\u2060\ufeff")
# ฟอนต์ Windows ใช้รูปเดียวกันกับหลายรหัส อ่านกลับจึงได้อีกรหัส (Arial: ขีด - อ่านได้เป็น U+00AD)
_SAME = {"\u2219": "\u00b7", "\u2126": "\u03a9", "\u2206": "\u0394", "\u03bc": "\u00b5", "\u02c9": "\u00af", "\u2215": "/", "\u2044": "/",
         **{c: "-" for c in "\u00ad\u2010\u2011\u2012\u2013\u2212"}, **{c: "'" for c in "\u2018\u2019"}, **{c: '"' for c in "\u201c\u201d"},
         "\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl", "\ufb05": "st", "\ufb06": "st"}
_NUM = re.compile(r"(?<![\d])(?<!\d[.,])\d[\d,]*(?:\.\d+)?")


def fold(text, case: bool = False) -> tuple[str, list[tuple[int, int]]]:
    """ข้อความรูปแบบกลางสำหรับเทียบ + ช่วง (เริ่ม, จบ) เดิมของแต่ละตัว."""
    out: list[str] = []; at: list[tuple[int, int]] = []
    for i, c in enumerate(text):
        c = chr(PUA_THAI.get(ord(c), ord(c))) if len(c) == 1 else c
        if c in _SKIP:
            continue
        if c == "\u0e32" and out and out[-1] == "\u0e4d":
            out[-1], at[-1] = "\u0e33", (at[-1][0], i + 1); continue
        if c == "\u0e32" and len(out) > 1 and out[-1] in _TONE and out[-2] == "\u0e4d":
            out[-2:], at[-1] = [out[-1], "\u0e33"], (at[-1][0], i + 1); continue
        if c != "\n" and c.isspace():
            c = " "
        for k in _SAME.get(c, c):
            low = k if case else k.lower()
            out.append(low if len(low) == 1 else k); at.append((i, i + 1))
    for k in range(1, len(out)):
        if out[k] in _VOWEL and out[k - 1] in _TONE:
            out[k - 1], out[k] = out[k], out[k - 1]; at[k - 1], at[k] = at[k], at[k - 1]
    return "".join(out), at


def number(s: str) -> Decimal | None:
    """ค่าของตัวเลข (มีจุลภาคคั่นหลักพันถูกที่ หรือไม่มี). เลขที่ขึ้นต้นด้วย 0 เช่น 0871 = เลขเอกสาร ไม่ใช่จำนวน."""
    if not re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?|\d+(\.\d+)?", s) or re.match(r"0\d", s):
        return None
    return Decimal(s.replace(",", ""))


def _pattern(q: str, word: bool) -> re.Pattern:
    thai = lambda c: "\u0e00" <= c <= "\u0e7f"
    out, k = "", 0
    while k < len(q):
        c = q[k]
        if c.isspace():
            while k + 1 < len(q) and q[k + 1].isspace():
                k += 1
            out += r"\s+"
        else:
            out += re.escape(c)
            n = q[k + 1] if k + 1 < len(q) else ""
            if n and thai(c) and thai(n):
                out += r"\n?"                 # ไทยตัดบรรทัดกลางประโยคได้โดยไม่มีช่องว่าง
            elif c.isalpha() and n.isalpha():
                out += r"(?:-\n)?"            # คำอังกฤษที่ถูกตัดด้วยยัติภังค์ท้ายบรรทัด
        k += 1
    return re.compile(rf"(?<!\w){out}(?![\w])" if word else out)


def match(text, query: str, case: bool = False, word: bool = False) -> list[tuple[int, int, str]]:
    """[(เริ่ม, จบ, ชนิด)] ตำแหน่งใน text เดิม. ชนิด "" = ตรงตัว, PART, FORM."""
    q = fold(query.strip(), case)[0]
    if not q:
        return []
    t, at = fold(text, case)
    val = number(q)
    same = [(m.start(), m.end()) for m in _NUM.finditer(t) if number(m.group()) == val] if val is not None else []
    hits = [(a, b, "" if t[a:b] == q else FORM) for a, b in same]
    for m in _pattern(q, word).finditer(t):
        a, b = m.span()
        if any(x < b and a < y for x, y in same):
            continue
        before, after = t[max(0, a - 2):a], t[b:b + 2]
        part = (q[0].isdigit() and bool(re.search(r"\d[.,]?$", before))) or (q[-1].isdigit() and bool(re.match(r"[.,]?\d", after))) \
            or after[:1] in _MARK and after != ""
        hits.append((a, b, PART if part else ""))
    return [(min(x for x, _y in at[a:b]), max(y for _x, y in at[a:b]), k) for a, b, k in sorted(hits)]


# ------------------------------------------------------------------ อ่านหน้า
@dataclass
class Index:
    """ข้อความของ 1 หน้า (เก็บไว้ค้นซ้ำได้เร็ว ไม่ถือ page ไว้; เก็บแบบแน่นเพราะเปิดหลายไฟล์พร้อมกัน)."""
    chars: str                    # ตัวอักษร ("\n" คั่นบรรทัด)
    boxes: array                  # x0, y0, x1, y1 ของแต่ละตัว
    line: array                   # เลขบรรทัดของแต่ละตัว
    unread: bool = False          # เป็นภาพ/ลายเส้นที่ยังไม่ได้ OCR หรือถอดตัวอักษรไม่ได้: 'ไม่พบ' ไม่ได้แปลว่าไม่มี
    turn: int = 0                 # หน้าถูกหมุนไว้กี่องศา (ผลเรียงตามที่ตาเห็น)


def read_page(page: pymupdf.Page) -> Index:
    chars, boxes, line, n = [], array("f"), array("i"), 0
    for b in page.get_text("rawdict", flags=FLAGS_TEXT)["blocks"]:
        for ln in b.get("lines", []):
            cs = [c for sp in ln["spans"] for c in sp["chars"]]
            if not cs:
                continue
            flat = abs(ln["dir"][1]) < 0.01
            y0, y1 = ln["bbox"][1], ln["bbox"][3]
            for c in cs:
                x = c["bbox"]
                chars.append(c["c"][:1] or " "); boxes.extend((x[0], y0, x[2], y1) if flat else x); line.append(n)
            chars.append("\n"); boxes.extend((0, 0, 0, 0)); line.append(n); n += 1
    if page.first_annot or page.first_widget:       # กล่องคอมเมนต์/ช่องฟอร์มบนหน้าสแกน: ค้นเจอได้ แต่ตัวหน้ายังไม่ได้ OCR
        with content_only(page):
            seen = [c for c in page.get_text("text", flags=FLAGS_TEXT) if not c.isspace()]
    else:
        seen = [c for c in chars if not c.isspace()]
    ix = Index("".join(chars), boxes, line, turn=page.rotation % 360)
    if len(seen) < 20:
        ix.unread = bool(page.get_images()) or len(seen) < 5 and len(page.get_drawings()) > 50
    else:
        ix.unread = sum(c == "\ufffd" for c in seen) > 0.3 * len(seen)
    return ix


@dataclass
class Hit:
    page: int
    start: int
    end: int
    kind: str                     # "" | PART | FORM
    rects: list                   # กรอบต่อบรรทัด
    before: str
    text: str
    after: str
    target: tuple | None = None   # ("para", Paragraph, เริ่ม, จบ) | ("box"|"field", xref, ลำดับในกล่อง)
    why: str = ""                 # แทนที่ไม่ได้เพราะอะไร

    @property
    def key(self) -> tuple:
        return self.page, self.start, self.end


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", normalize_thai(s))


def _lead(s: str, cut: bool) -> str:
    """บริบทหน้าคำ: เริ่มที่ต้นคำ (ไม่ขึ้นต้นด้วยเศษคำ). … = ยังมีข้อความก่อนหน้านี้."""
    s = _clean(s)
    if cut:
        s = "…" + (s[1:] if " " not in s[:-1] else s.split(" ", 1)[1]).lstrip()
    return s.lstrip()


def _trail(s: str, rest: str) -> str:
    """บริบทหลังคำ: จบที่ท้ายคำ ไม่ตัดกลางเลข (เดิม 1,250.00 เห็นเป็น 1,250.0). … = ยังมีข้อความต่อจากนี้."""
    half = s[-1:].strip() and rest[:1].strip()
    s = _clean(s).rstrip()
    if half and " " in s.strip():
        s = s.rsplit(" ", 1)[0].rstrip()
    return s + "…" if rest.strip() else s


_EYE = {0: lambda r: (r.y0, r.x0), 90: lambda r: (r.x0, -r.y1), 180: lambda r: (-r.y1, -r.x1), 270: lambda r: (-r.x1, r.y0)}    # (บนลงล่าง, ซ้ายไปขวา) ของหน้าที่หมุนไว้


def find(ix: Index, pno: int, query: str, case: bool = False, word: bool = False, around: int = 18) -> list[Hit]:
    out = []
    for a, b, kind in match(ix.chars, query, case, word):
        by: dict[int, pymupdf.Rect] = {}
        for i in range(a, b):
            if not ix.chars[i].isspace():
                r = pymupdf.Rect(tuple(ix.boxes[4 * i:4 * i + 4])); by[ix.line[i]] = by[ix.line[i]] | r if ix.line[i] in by else r
        if by:
            out.append(Hit(pno, a, b, kind, list(by.values()), _lead(ix.chars[max(0, a - around - 1):a], a > around),
                           _clean(ix.chars[a:b]), _trail(ix.chars[b:b + around], ix.chars[b + around:b + around + 30])))
    eye = _EYE.get(ix.turn, _EYE[0])
    return sorted(out, key=lambda h: (round(eye(h.rects[0])[0] / 4), eye(h.rects[0])[1]))        # ลำดับที่ตาอ่าน ไม่ใช่ลำดับในไฟล์


def already(ix: Index, h: Hit, new: str, query: str, case: bool = False) -> bool:
    """ตรงนี้เป็นคำใหม่อยู่แล้ว (เช่น แทน ABC เป็น ABC LTD แล้วเจอ ABC LTD): แทนซ้ำจะกลายเป็น ABC LTD LTD."""
    n, q = fold(new.strip(), True)[0], fold(query.strip(), True)[0]
    if not n or n.lower() == q.lower():
        return False
    for m in re.finditer(re.escape(q.lower()), n.lower()):
        if fold(ix.chars[max(0, h.start - m.start()):h.end + len(n) - m.end()], True)[0].replace("\n", " ") == n:
            return True
    return False


# ------------------------------------------------------------------ แทนที่
def _center(r) -> pymupdf.Point:
    r = pymupdf.Rect(r)
    return pymupdf.Point((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2)


def locate(page: pymupdf.Page, hits: list[Hit], query: str, case: bool = False, word: bool = False) -> None:
    """หาว่าแต่ละจุดอยู่ในอะไร (ย่อหน้า / กล่องข้อความ / ช่องฟอร์ม) และแทนที่ได้ไหม."""
    from .textedit import paragraphs_on_page
    doc = page.parent
    fields = [(pymupdf.Rect(w.rect), FF.info(page, w)) for w in page.widgets() or [] if w.field_value not in (None, "", False)]
    notes = [(TB.geometry(page, a)[0], a.xref, a.info.get("content") or "") for a in page.annots() or [] if a.type[1] == "FreeText"]
    rest, inside = [], {}
    for h in hits:
        h.target, h.why = None, ""
        c = _center(h.rects[0])
        f = next((f for r, f in fields if r.contains(c)), None)
        n = next((x for r, x, _t in reversed(notes) if r.contains(c)), None) if f is None else None
        if f is None and n is None:
            rest.append(h)
        else:
            inside.setdefault(("field", f.xref) if f else ("box", n), []).append(h)
    for (kind, xref), hs in inside.items():
        f = next((f for _r, f in fields if f.xref == xref), None) if kind == "field" else None
        text = f.value if f else next(t for _r, x, t in notes if x == xref)
        found = [m for m in match(text, query, case, word)]
        why = ""
        if f and not f.text_like:
            why = "เป็นช่องตัวเลือกของฟอร์ม"
        elif f and (f.readonly or f.password):
            why = "ช่องฟอร์มนี้ล็อกไว้"
        elif f and f.kind == FF.COMBO and not f.editable:
            why = "เป็นช่องตัวเลือกของฟอร์ม"
        elif not f and TB.get_style(doc, xref) is None:
            why = "เป็นกล่องข้อความจากโปรแกรมอื่น"
        elif len(found) != len(hs):
            why = "ข้อความในกล่องกับที่แสดงไม่ตรงกัน"
        for k, h in enumerate(sorted(hs, key=lambda h: h.start)):
            h.why = why
            if not why:
                h.target = (kind, xref, k)
    if not rest:
        return
    if page.rotation:
        for h in rest:
            h.why = "หน้านี้ถูกหมุน"
        return
    spots = []            # [(ย่อหน้า, เริ่ม, จบ, จุดกลางของตัวแรก)]
    for pa in paragraphs_on_page(page):                   # เนื้อหน้าเท่านั้น (ข้อความในกล่อง/ช่องแยกไว้แล้วข้างบน)
        text, where, _spans = pa.joined(lambda l: [(x, (l.bbox.y0 + l.bbox.y1) / 2) for x in l.xs])
        for a, b, _k in match(text, query, case, word):
            p = next((w for w in where[a:b] if w), None)
            if p:
                spots.append((pa, a, b, p))
    for h in rest:
        r = pymupdf.Rect(h.rects[0])
        s = next((s for s in spots if r.x0 - 1 <= s[3][0] <= r.x1 + 1 and r.y0 - 1 <= s[3][1] <= r.y1 + 1), None)
        if s is None:
            h.why = "ข้อความเอียง หรือกระจายอยู่หลายช่อง"
        elif "\n" in s[0].text[s[1]:s[2]]:
            h.why = "คำนี้ขึ้นบรรทัดใหม่กลางคำ"
        else:
            spots.remove(s); h.target = ("para", s[0], s[1], s[2])


@dataclass
class Outcome:
    done: list = field(default_factory=list)        # Hit ที่แทนแล้ว
    pages: set = field(default_factory=set)
    skipped: list = field(default_factory=list)     # [(Hit, เหตุผล)]
    shrunk: float = 1.0                             # ย่อตัวอักษรมากสุดเหลือเท่าไร
    font: str = ""                                  # ใช้ฟอนต์แทน (เครื่องไม่มีฟอนต์เดิม)


def _swap(text: str, spans, new: str) -> str:
    for a, b in sorted(spans, reverse=True):
        text = text[:a] + new + text[b:]
    return text


def _squash(s) -> str:
    """ตัวอักษรที่ใช้เทียบว่าข้อความอยู่ครบ: ไม่นับช่องว่าง สัญลักษณ์ที่ไม่มีรหัสตัวอักษร และวิธีเก็บสระอำ."""
    return "".join(c for c in fold(s, True)[0].replace("\u0e33", "\u0e4d\u0e32") if not c.isspace() and unicodedata.category(c)[0] != "C")


def _page_squash(page) -> str:
    return _squash(read_page(page).chars)


def replace(*a, **k) -> Outcome:
    g = replace_steps(*a, **k)
    while True:
        try:
            next(g)
        except StopIteration as e:
            return e.value


def replace_steps(doc: pymupdf.Document, hits: list[Hit], query: str, new: str, begin, case: bool = False, word: bool = False):
    """แทนที่ทุกจุดใน hits (ผ่าน locate() แล้ว) ทีละย่อหน้า: yield ความคืบหน้า 0-1, คืน Outcome.
    เรียก begin() ก่อนแก้ไฟล์ครั้งแรก (เก็บประวัติเลิกทำ) — ก่อนหน้านั้นยังไม่แตะไฟล์ ยกเลิกได้; ไม่มีอะไรทำได้ = ไม่เรียก."""
    from .textedit import BlockEditor, BlockOptions, _content_items, apply_block, clean_text, surroundings
    out = Outcome()
    groups: dict = {}
    for h in hits:
        if h.target is None:
            out.skipped.append((h, h.why or "แก้ตรงนี้ไม่ได้")); continue
        t = h.target
        groups.setdefault((h.page, t[0], id(t[1]) if t[0] == "para" else t[1]), []).append(h)
    ready, linked, seen = [], set(), {}                              # seen = ของบนแต่ละหน้า (รอบลองไม่แตะไฟล์: อ่านครั้งเดียว)
    total = max(1, len(groups))
    for n, ((pno, kind, _i), hs) in enumerate(groups.items()):       # รอบแรก: ลองบนสำเนา ยังไม่แตะไฟล์
        yield n / total * 0.6
        try:
            if kind == "para":
                pa = hs[0].target[1]; old = pa.text
                text = _swap(old, [h.target[2:4] for h in hs], new)
                ed = BlockEditor(doc, pa); opts = BlockOptions(push=False, fit=True)
                tmp = pymupdf.open("pdf", ed.src_bytes)
                was = _page_squash(tmp[0])
                on = seen.get(pno) or seen.setdefault(pno, _content_items(doc[pno]))
                r = apply_block(tmp[0], pa, clean_text(text), ed.fonts_for(clean_text(text)), opts, surroundings(tmp[0], pa, None, on))
                if not r.ok:
                    raise ValueError(r.message)
                low, box = pa.lines[-1].origin.y + pa.first.size * 0.25, pa.bbox
                own = [u[3][0] for l in pa.lines for u in l.under_rules]
                crossed = r.bottom > low + 0.5 and any(low < y < r.bottom and x0 < box.x1 and x1 > box.x0 and not any(abs(y - o) < 2 for o in own)
                                                       for y, x0, x1 in on.rules[0])        # เส้นตาราง/เส้นคั่นใต้ข้อความ
                if r.overlap or r.off_page or r.scale < MIN_SCALE or crossed:
                    raise ValueError("คำใหม่ยาวเกินที่ว่าง")
                want = Counter(was); want.subtract(_squash(old)); want.update(_squash(text))      # ข้อความอื่นในหน้าต้องอยู่ครบ และคำใหม่ต้องอ่านได้
                if +want != Counter(_page_squash(tmp[0])):
                    raise ValueError("ลองวางแล้วข้อความในหน้าไม่ครบ")
                out.shrunk = min(out.shrunk, r.scale)
                if r.font_kind in ("fallback", "substitute"):
                    out.font = r.font_label
                ready.append((pno, kind, hs, lambda ed=ed, text=text, opts=opts, pno=pno: (ed.commit(text, opts), [pno])[1]))
            elif kind == "field":
                page = doc[pno]; w = FF.widget(page, hs[0].target[1]); f = FF.info(page, w)
                ms = match(f.value, query, case, word); val = _swap(f.value, [ms[h.target[2]][:2] for h in hs], new)
                if f.maxlen and len(val) > f.maxlen:
                    raise ValueError(f"เกินจำนวนตัวอักษรของช่อง ({f.maxlen})")
                turn, auto = FF._turn(doc, f.xref), FF.is_auto(page, w)
                st = FF.with_glyphs(FF.style_of(page, w, f), val)
                nf = _dc(f, value=val)
                if auto:
                    st = _dc(st, size=FF.auto_size(nf, val, st, turn))
                elif not FF.fits(nf, val, st, turn):
                    raise ValueError("คำใหม่ยาวเกินช่อง")
                twins = frozenset({f.xref, *FF._twins(doc, f.xref)})
                del w, page
                if len(twins) > 1 and twins in linked:
                    out.done += hs; continue        # ช่องชื่อเดียวกัน: เปลี่ยนตามช่องแรกอยู่แล้ว
                linked.add(twins)
                ready.append((pno, kind, hs, lambda pno=pno, f=f, val=val, st=st, auto=auto: FF.set_field(doc, pno, f.xref, val, st, auto)))
            else:
                xref = hs[0].target[1]
                old = next(a.info.get("content") or "" for a in doc[pno].annots() if a.xref == xref)
                ms = match(old, query, case, word); val = _swap(old, [ms[h.target[2]][:2] for h in hs], new)
                if not val.strip():
                    raise ValueError("กล่องจะว่างเปล่า — ลบกล่องเอง")

                def box(pno=pno, xref=xref, val=val):
                    TB.restyle(doc[pno], xref, text=val)
                    return [pno]
                ready.append((pno, kind, hs, box))
        except Exception as e:
            out.skipped += [(h, str(e) or type(e).__name__) for h in hs]
    if not ready:
        return out
    begin()
    for n, (_pno, _kind, hs, do) in enumerate(ready):
        yield 0.6 + n / len(ready) * 0.4
        out.pages.update(do()); out.done += hs
    return out
