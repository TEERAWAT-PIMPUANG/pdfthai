"""หยิบของที่ 'วาด' บนหน้า: คลิกเส้น/กรอบ = ชิ้นเดียว, ลากคลุม = ทุกอย่างในพื้นที่ (กล่อง ข้อความ รูป คอมเมนต์ ช่องฟอร์ม) แล้วลบ ย้าย ย่อ-ขยาย ปรับความหนาเส้น.

เส้นกับกรอบในไฟล์ PDF ไม่ใช่ 'วัตถุ' เป็นแค่คำสั่งวาดเรียงกันไป. ที่นี่อ่านคำสั่งทั้งหน้าครั้งเดียว (Sheet) จดว่าคำสั่งไหนวาดอะไรตรงไหน (Mark)
แล้วแยกเนื้อหน้าเป็นสองส่วน: ของที่เลือก กับที่เหลือ. ย้าย = เขียนส่วนที่เลือกใหม่ใต้พิกัดที่เลื่อน ข้อความจึงยังเป็นข้อความ (ค้นหา แก้ต่อได้) เส้นยังคม.
หน้าที่หมุนไว้ใช้ได้เลย: ทุกอย่างคิดในพิกัดก่อนหมุน."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from decimal import Decimal

import pymupdf

from . import heavy
from .alttext import in_step
from .drawn import _COLOR, _FILL, _LINE, _PATH, _SAYS, _STATE, _UNIT, _Broken, _dim, _kind, _mul, _op, _pack, _read, forsake
from .keepall import _M, _obj, _pdf, resources
from .layers import _KINDS, _names
from .linecut import _subpaths
from .pagetree import _marks, content_only, flat_rect, insert_pages
from .shove import _undo

THIN = 4.0                     # พื้นทึบที่บางกว่านี้ = เส้น (Word, Chrome วาดเส้นตารางเป็นสี่เหลี่ยมบาง)
OVER = 4.0                     # ลากคลุมขาดไปแค่นี้ ยังถือว่าคลุมทั้งชิ้น
EDGE = 3.0                     # กรอบตัดของหน้ากินขอบกล่องไปไม่เกินนี้ = ไม่ได้ตั้งใจตัด (Chrome/Edge: เส้นขวาเหลือครึ่งเดียว)
_ONE = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
_MOST = 400                    # ห่อมากกว่านี้ = ไฟล์ที่ห่อทุกคำ: ไม่คลี่
_TEXT = {"Tf", "Tc", "Tw", "Tz", "TL", "Tr", "Ts"}
_PLACE = {"BT", "ET", "Td", "TD", "Tm", "T*"}
_FRONT = ("Tf", "Do", "gs", "cs", "CS", "sh")


class Cannot(Exception):
    """ทำกับหน้านี้ไม่ได้ (บอกผู้ใช้ด้วยข้อความนี้)."""


@dataclass
class Mark:
    """ของหนึ่งชิ้นที่คำสั่งเดียววาด. พิกัดหน้าก่อนหมุน."""
    at: int                    # คำสั่งที่วาด
    first: int                 # คำสั่งแรกของเส้นทาง
    kind: str                  # path image form shade
    box: tuple                 # กรอบที่เห็น (ตัดขอบแล้ว)
    ctm: tuple
    how: str = ""
    width: float = 0.0         # ความหนาเส้น (pt), 0 = ไม่มีเส้น
    fill: tuple | None = None
    line: tuple | None = None
    soft: int = 0              # 1 = จาง, 2 = ระบายผ่านหน้ากากความจาง (เงาของกล่อง)
    clip: tuple | None = None
    cuts: tuple = ()           # กรอบตัดที่มีผลอยู่: ((คำสั่ง, กรอบ, สี่เหลี่ยมไหม), …)
    full: tuple = ()           # กรอบก่อนถูกตัด


@dataclass
class _Say:
    """คำสั่งเขียนข้อความหนึ่งคำสั่ง."""
    line: tuple                # เมทริกซ์ต้นบรรทัด
    ctm: tuple
    size: float
    wide: float
    rise: float
    row: int                   # คำสั่งที่เขียนต่อกันโดยไม่ตั้งตำแหน่งใหม่ = เลขเดียวกัน
    shown: bool = True         # ไม่ใช่ข้อความล่องหน (OCR)
    cuts: tuple = ()
    off: bool = False          # อยู่ในเลเยอร์ที่ปิดอยู่


@dataclass
class Picked:
    """ของที่เลือก. sel: {คำสั่ง: None ทั้งชิ้น | เส้นย่อยที่เลือก | ตัวอักษรที่เลือก (จริง/เท็จทีละตัว)}."""
    sheet: "Sheet"
    sel: dict
    rect: pymupdf.Rect
    what: str = "area"         # area box line shape
    marks: list = field(default_factory=list)      # เลขวัตถุของคอมเมนต์ ช่องฟอร์ม ลิงก์
    count: dict = field(default_factory=dict)      # box line text image note field link
    width: float = 0.0         # ความหนาเส้น (pt), 0 = ไม่มีเส้นให้ปรับ
    layer: str | None = None   # "back" = มีข้อความเขียนทับอยู่
    photo: tuple = ()          # หน้าสแกน: (คำสั่งวาดภาพ, กรอบส่วนที่คลุม) ตัดภาพเฉพาะส่วนนี้ไป


def _box(pts, m) -> tuple:
    q = [(x * m[0] + y * m[2] + m[4], x * m[1] + y * m[3] + m[5]) for x, y in pts]
    xs, ys = [p[0] for p in q], [p[1] for p in q]
    return min(xs), min(ys), max(xs), max(ys)


def _at(p, m) -> tuple:
    return p[0] * m[0] + p[1] * m[2] + m[4], p[0] * m[1] + p[1] * m[3] + m[5]


def _meet(a, b) -> tuple:
    return a if b is None else (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))


def _seen(b, clip, cuts=()) -> tuple:
    """กรอบที่เห็น. ถูกกรอบตัดสี่เหลี่ยมกินขอบไปนิดเดียว = คิดเต็มชิ้น."""
    return b if clip is None or all(rect and _within(b, c, EDGE) for _i, c, rect in cuts) else _meet(b, clip)


def _join(a, b) -> tuple:
    return b if a is None else (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _near(a, b, pad: float = 0.0) -> bool:
    return a[0] <= b[2] + pad and a[2] >= b[0] - pad and a[1] <= b[3] + pad and a[3] >= b[1] - pad


def _within(a, b, pad: float = 0.0) -> bool:
    return a[0] >= b[0] - pad and a[1] >= b[1] - pad and a[2] <= b[2] + pad and a[3] <= b[3] + pad


def _size(b) -> float:
    return max(b[2] - b[0], 0) * max(b[3] - b[1], 0)


def _scale(m) -> float:
    return abs(m[0] * m[3] - m[1] * m[2]) ** 0.5


def _white(c) -> bool:
    """สีที่มองไม่เห็นบนกระดาษ."""
    if not c or c[0] not in ("g", "rg", "k", "sc", "scn"):
        return False
    try:
        v = [float(x) for x in c[1]]
    except (TypeError, ValueError):
        return False
    return max(v) < 0.02 if len(v) == 4 else bool(v) and min(v) > 0.97


def _points(ops) -> list:
    out = []
    for a, o in ops:
        v = [float(x) for x in a]
        out += [(v[0], v[1]), (v[0] + v[2], v[1]), (v[0], v[1] + v[3]), (v[0] + v[2], v[1] + v[3])] if o == "re" else list(zip(v[0::2], v[1::2]))
    return out


def _trace(subs) -> list:
    """[(ส่วนย่อย, ปิดไหม)] -> คำสั่งสร้างเส้น."""
    out = []
    for segs, closed in subs:
        at = None
        for s in segs:
            if s[0] != at:
                out.append(_op("m", *s[0]))
            out.append(_op("l" if len(s) == 2 else "c", *(v for q in s[1:] for v in q))); at = s[-1]
        if closed:
            out.append(_op("h"))
    return out


# ---------------------------------------------------------------- อ่านทั้งหน้า
class Sheet:
    def __init__(self, page):
        self.doc, self.number, self.tm, self.frame = page.parent, page.number, tuple(page.transformation_matrix), tuple(flat_rect(page))
        raw = page.read_contents(); self.stamp = hash(raw)
        try:
            base, self._keep = _read(raw)
        except _Broken as e:
            raise Cannot("เนื้อหน้านี้เสีย อ่านเป็นคำสั่งไม่ได้") from e
        self.ops, self.top, self.folds, self.lent = [], [], [], {}      # folds: [(เริ่ม, จบ, คำสั่งวาดห่อเดิม)] ห่อที่คลี่ไว้ (ในความจำเท่านั้น)
        self._own, self._named, self._count, self._keeps = resources(page), {}, 0, []
        self._spread(base, lambda kind, n: (n, _M.pdf_dict_gets(_M.pdf_dict_gets(self._own, kind), n)), None, 0, False)
        self.marks, self.says, self._sizes = [], {}, {}
        self._walk(); self._text = None

    def fits(self, page) -> bool:
        """หน้านี้ยังเป็นเนื้อเดิมที่อ่านไว้."""
        return page.parent is self.doc and page.number == self.number and hash(page.read_contents()) == self.stamp

    # ------------------------------------------------ คลี่ห่อ (Form XObject)
    def _spread(self, ops, find, top, deep: int, faint: bool) -> None:
        import pikepdf
        stack = []
        for k, (q, o) in enumerate(ops):
            at = k if top is None else top; it = None
            kind = _KINDS.get(o)
            if kind and (a := q[0]):
                i = 0 if o in _FRONT else len(a) - 1
                if len(a) and isinstance(a[i], pikepdf.Name):
                    name, it = find(kind[1:], str(a[i])[1:])
                    if name != str(a[i])[1:]:
                        a = list(a); a[i] = pikepdf.Name("/" + name); q = _op(o, *a)[0]
            if o == "q":
                stack.append(faint)
            elif o == "Q" and stack:
                faint = stack.pop()
            elif o == "gs" and it is not None:
                faint = faint or _dim(it)
            elif o == "Do" and it is not None and _kind(it) == "Form" and self._opens(it, faint, deep):
                self._unroll((q, o), it, find, at, deep, faint); continue
            self.ops.append((q, o)); self.top.append(at)

    def _opens(self, form, faint: bool, deep: int) -> bool:
        keys = {k for k, _v in _names(form)}
        if keys & {"OC", "Ref"} or "Group" in keys and faint or deep > 12 or self._count >= _MOST:      # เลเยอร์ที่ปิดได้ / จางทั้งกลุ่มพร้อมกัน: ถือเป็นชิ้นเดียว
            return False
        self._count += 1
        return True

    def _unroll(self, call, form, find, top: int, deep: int, faint: bool) -> None:
        own = _M.pdf_dict_gets(form, "Resources")

        def lend(kind: str, n: str):
            it = _M.pdf_dict_gets(_M.pdf_dict_gets(own, kind), n)
            if not it.m_internal:
                return n, it
            num = _M.pdf_to_num(it); key = (kind, num or (n, _M.pdf_to_num(form)))
            if key not in self._named:
                free, k = n, 0
                while (have := self.lent.get((kind, free)) or _M.pdf_dict_gets(_M.pdf_dict_gets(self._own, kind), free)).m_internal and (_M.pdf_objcmp(have, it) or not num):
                    k += 1; free = f"{n}x{k}"
                self._named[key] = free
                if not _M.pdf_dict_gets(_M.pdf_dict_gets(self._own, kind), free).m_internal:
                    self.lent[kind, free] = it
            return self._named[key], it
        nums = lambda key: [_M.pdf_to_real(_M.pdf_array_get(_M.pdf_dict_gets(form, key), i)) for i in range(_M.pdf_array_len(_M.pdf_dict_gets(form, key)))]
        try:
            body, keep = _read(self.doc.xref_stream(_M.pdf_to_num(form)) or b"")
        except _Broken:
            self.ops.append(call); self.top.append(top); return
        self._keeps.append(keep); start, box = len(self.ops), nums("BBox")
        head = [_op("q")] + ([_op("cm", *m)] if len(m := nums("Matrix")) == 6 else [])
        if len(box) == 4:
            head += [_op("re", box[0], box[1], box[2] - box[0], box[3] - box[1]), _op("W"), _op("n")]
        deepness, inner = 0, []
        for q, o in body:
            deepness += (o == "q") - (o == "Q")
            if deepness < 0:                             # Q เกินในห่อ ไม่มีผลกับข้างนอก
                deepness = 0; continue
            inner.append((q, o))
        self.ops += head; self.top += [top] * len(head)
        self._spread(inner, lend if _M.pdf_is_dict(own) else find, top, deep + 1, faint)
        self.ops += [_op("Q")] * (deepness + 1); self.top += [top] * (deepness + 1)
        self.folds.append((start, len(self.ops), call))

    # ------------------------------------------------ คำสั่งไหนวาดอะไรตรงไหน
    def _res(self, kind: str, name: str):
        return self.lent.get((kind, name)) or _M.pdf_dict_gets(_M.pdf_dict_gets(self._own, kind), name)

    def _walk(self) -> None:
        ctm, clip, wide, fill, line, soft, off = self.tm, None, 1.0, ("g", ["0"]), ("G", ["0"]), 0, 0
        size, hz, lead, mode, rise, row, base = 1.0, 1.0, 0.0, 0, 0.0, 0, _ONE
        stack, first, tags, cuts = [], None, [], (); cut = False
        for i, (q, o) in enumerate(self.ops):
            if o in _PATH:
                first = i if first is None else first
            elif o in ("W", "W*"):
                cut = True
            elif o in _FILL or o in _LINE or o == "n":
                if first is not None and (pts := _points((p[0], n) for p, n in self.ops[first:i] if n in _PATH)):
                    box = _box(pts, ctm)
                    if o != "n" and not off:
                        w = wide * _scale(ctm) if o not in ("f", "F", "f*") else 0.0
                        self.marks.append(Mark(i, first, "path", _seen(box, clip, cuts), ctm, o, w, fill if o in _FILL else None, line if w else None, soft, clip, cuts, box))
                    if cut:
                        clip = _meet(box, clip); cuts += ((i, box, len(pts) in (4, 5) and all(min(abs(x - box[0]), abs(x - box[2])) < 0.01 and min(abs(y - box[1]), abs(y - box[3])) < 0.01 for x, y in (_at(p, ctm) for p in pts))),)
                first, cut = None, False
            elif o == "q":
                stack.append((ctm, clip, wide, fill, line, soft, size, hz, lead, mode, rise, cuts))
            elif o == "Q":
                if stack:
                    ctm, clip, wide, fill, line, soft, size, hz, lead, mode, rise, cuts = stack.pop()
            elif o == "cm":
                ctm = _mul(tuple(float(x) for x in q[0]), ctm)
            elif o == "w":
                wide = float(q[0][0])
            elif o in _COLOR:
                if _COLOR[o] == "f":
                    fill = (o, [str(x) for x in q[0]])
                else:
                    line = (o, [str(x) for x in q[0]])
            elif o == "gs":
                it = self._res("ExtGState", str(q[0][0])[1:]); lw = _M.pdf_dict_gets(it, "LW")
                wide = _M.pdf_to_real(lw) if lw.m_internal else wide
                mask, ca = _M.pdf_dict_gets(it, "SMask"), _M.pdf_dict_gets(it, "ca")
                soft = 2 if _M.pdf_is_dict(mask) else max(soft, 1) if ca.m_internal and _M.pdf_to_real(ca) < 1 else 0 if mask.m_internal else soft
            elif o in ("BDC", "BMC"):
                hide = o == "BDC" and str(q[0][0]) == "/OC" and self._hidden(q[0][1])
                tags.append(hide); off += hide
            elif o == "EMC":
                off -= tags.pop() if tags else 0
            elif o in ("Do", "INLINE IMAGE", "sh"):
                if off:
                    continue
                it = self._res("XObject", str(q[0][0])[1:]) if o == "Do" else None
                kind = "shade" if o == "sh" else "form" if it is not None and _kind(it) == "Form" else "image"
                if kind == "form":
                    b = _M.pdf_dict_gets(it, "BBox"); m = _M.pdf_dict_gets(it, "Matrix")
                    r = [_M.pdf_to_real(_M.pdf_array_get(b, k)) for k in range(4)] if _M.pdf_array_len(b) == 4 else (0, 0, 0, 0)
                    box = _box([(r[0], r[1]), (r[2], r[1]), (r[0], r[3]), (r[2], r[3])], _mul(tuple(_M.pdf_to_real(_M.pdf_array_get(m, k)) for k in range(6)), ctm) if _M.pdf_array_len(m) == 6 else ctm)
                else:
                    box = _box(_UNIT, ctm) if kind == "image" else clip or self.frame
                self.marks.append(Mark(i, i, kind, _meet(box, clip), ctm, o, soft=soft, clip=clip, cuts=cuts, full=box))
            elif o == "Tf":
                size = float(q[0][1])
            elif o == "Tz":
                hz = float(q[0][0]) / 100
            elif o == "TL":
                lead = float(q[0][0])
            elif o == "Tr":
                mode = int(q[0][0])
            elif o == "Ts":
                rise = float(q[0][0])
            elif o == "BT":
                base = _ONE; row += 1
            elif o in ("Td", "TD"):
                x, y = (float(v) for v in q[0]); lead = -y if o == "TD" else lead
                base = _mul((1, 0, 0, 1, x, y), base); row += 1
            elif o == "Tm":
                base = tuple(float(v) for v in q[0]); row += 1
            elif o == "T*":
                base = _mul((1, 0, 0, 1, 0, -lead), base); row += 1
            elif o in _SAYS:
                if o in ("'", '"'):
                    base = _mul((1, 0, 0, 1, 0, -lead), base); row += 1
                self.says[i] = _Say(base, ctm, size, hz, rise, row, mode not in (3, 7) and not off, cuts, bool(off))

    def _hidden(self, name) -> bool:
        """เลเยอร์ที่ปิดอยู่: มองไม่เห็น เลือกไม่ได้."""
        import pikepdf
        if not isinstance(name, pikepdf.Name):
            return False
        o = self._res("Properties", str(name)[1:])
        return bool(o.m_internal and _M.pdf_is_ocg_hidden(_pdf(self.doc), _M.PdfResourceStack(), "View", o))

    # ------------------------------------------------ ตัวอักษรของแต่ละคำสั่ง
    @property
    def text(self) -> dict:
        """{คำสั่งเขียน: ([(x, y, กรอบ, รหัส, เลขรูปในฟอนต์)], แนวตั้งไหม)}. ระบายสีไม่ซ้ำกันให้แต่ละคำสั่งในสำเนา แล้วให้ MuPDF อ่านกลับว่าตัวไหนมาจากคำสั่งไหน อยู่ที่ไหน."""
        if self._text is None:
            self._text = self._letters() if self.says else {}
        return self._text

    def _letters(self) -> dict:
        tmp = pymupdf.open(); insert_pages(tmp, self.doc, from_page=self.number, to_page=self.number, annots=False, widgets=False)
        page = tmp[0]; twin = Sheet(page)
        if len(twin.ops) != len(self.ops):
            raise Cannot("อ่านตำแหน่งข้อความของหน้านี้ไม่ได้")
        probe, code = [], {}
        for i, (q, o) in enumerate(twin.ops):
            if o in _SAYS:
                n = len(code) + 1; code[n] = i
                probe += [_op("rg", *(round((n >> s & 255) / 255, 5) for s in (16, 8, 0))), _op("Tr", 0), (q, o)]
            elif o in _TEXT or o in _PLACE or o in ("q", "Q", "cm", "gs"):      # ป้ายกำกับ (ActualText) ไม่เอา: ตัวอักษรที่อ่านได้เปลี่ยน
                probe.append((q, o))
        twin.lend(page); cs = _M.pdf_dict_gets(resources(page), "ColorSpace")
        if _M.pdf_is_dict(cs):
            _M.pdf_dict_dels(cs, "DefaultRGB")
        page.set_contents(heavy.new(tmp, _pack(probe)))
        out: dict = {}
        for s in page.get_texttrace():
            i = code.get(sum(round(v * 255) << k for v, k in zip(s["color"], (16, 8, 0))) if len(s["color"]) == 3 else 0)
            if i is not None:
                out.setdefault(i, ([], s["wmode"]))[0].extend((*c[2], c[3], c[0], c[1]) for c in s["chars"] if c[1] >= 0)
        return out

    def exact(self, m: Mark) -> tuple | None:
        """กรอบจริงของห่อที่เป็นชิ้นเดียว (กรอบที่ไฟล์จดไว้มักกว้างเท่าหน้า)."""
        if m.at not in self._sizes:
            tmp = pymupdf.open(); insert_pages(tmp, self.doc, from_page=self.number, to_page=self.number, annots=False, widgets=False)
            twin = Sheet(tmp[0]); twin.lend(tmp[0]); tmp[0].set_contents(heavy.new(tmp, _pack(_only(twin.ops, {m.at: [twin.ops[m.at]]})))); box = None
            for _kind, r in tmp[0].get_bboxlog():
                box = _join(box, r)
            self._sizes[m.at] = box and _meet(box, m.clip)
        return self._sizes[m.at]

    def lend(self, page, ops=None) -> None:
        """ของในทะเบียนของห่อที่คลี่แล้ว ไปอยู่ในทะเบียนของหน้า (ops = เฉพาะที่คำสั่งเหล่านี้เรียกใช้)."""
        lent = self.lent
        if ops is not None and lent:
            import pikepdf
            used = {(_KINDS[o][1:], str(a)[1:]) for q, o in ops if o in _KINDS for a in q[0] if isinstance(a, pikepdf.Name)}
            lent = {k: v for k, v in lent.items() if k in used}
        if not lent:
            return
        pdf, res = _pdf(page.parent), _M.pdf_copy_dict(resources(page)); parts: dict = {}
        for (kind, name), it in lent.items():
            if kind not in parts:
                old = _M.pdf_dict_gets(res, kind); parts[kind] = _M.pdf_copy_dict(old) if _M.pdf_is_dict(old) else _M.pdf_new_dict(pdf, 2)
            _M.pdf_dict_puts(parts[kind], name, it)
        for kind, part in parts.items():
            _M.pdf_dict_puts(res, kind, part)
        _M.pdf_dict_puts(_M.pdf_lookup_page_obj(pdf, page.number), "Resources", res)


# ---------------------------------------------------------------- เลือก
def _pieces(sheet: Sheet, m: Mark) -> list:
    """เส้นย่อยในคำสั่งวาดเดียว: [({เลขเส้นย่อย}, กรอบ)]. ตารางทั้งตารางมักวาดรวดเดียว. พื้นทึบที่ซ้อนกัน (รูเจาะ) แยกไม่ได้ = ชิ้นเดียว."""
    subs = _subpaths([(q[0], o) for q, o in sheet.ops[m.first:m.at] if o in _PATH]) or []
    out = [[{k}, _box([p for s in segs for p in s], m.ctm)] for k, (segs, _c) in enumerate(subs) if segs]
    if m.fill is None or len(out) > 3000:
        return out
    done: list = []
    for one in out:
        hit = [g for g in done if _near(g[1], one[1], -0.01)]
        for g in hit:
            one = [one[0] | g[0], _join(one[1], g[1])]; done.remove(g)
        done.append(one)
    return done


def _covered(b, area) -> bool:
    x, y = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    return _within(b, area, OVER) and area[0] <= x <= area[2] and area[1] <= y <= area[3]


def _rows(sheet: Sheet, area, lines: list) -> dict:
    """ตัวอักษรที่คลุม: {คำสั่ง: None | [เลือกไหม, …]} ตัดสินทีละบรรทัด (คลุมเกินครึ่งบรรทัด = ทั้งบรรทัด) จะได้ไม่มีคำไหนขาดครึ่ง."""
    near = [(k, ln) for k, ln in enumerate(lines) if _near(tuple(ln.bbox), area)]
    groups: dict = {}
    for i, say in sheet.says.items():
        if say.off or i not in sheet.text:
            continue
        got = sheet.text[i][0]
        if not got or not _near((min(g[2][0] for g in got), min(g[2][1] for g in got), max(g[2][2] for g in got), max(g[2][3] for g in got)), area, 2) and not near:
            continue
        for n, (_x, y, b, *_c) in enumerate(got):
            x, mid = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            home = min(((abs(ln.origin.y - y), k) for k, ln in near if ln.bbox.x0 - 1 <= x <= ln.bbox.x1 + 1 and ln.bbox.y0 - 1 <= mid <= ln.bbox.y1 + 1), default=(0, None))[1]
            groups.setdefault(("line", home) if home is not None else ("say", i), []).append((i, n, area[0] <= x <= area[2] and area[1] <= mid <= area[3]))
    out: dict = {}
    for g in groups.values():
        if sum(hit for *_x, hit in g) * 2 >= len(g):
            for i, n, _h in g:
                out.setdefault(i, [False] * len(sheet.text[i][0]))[n] = True
    for i, flags in out.items():
        if all(flags):
            out[i] = None
        elif not _per(sheet, i):                         # ตัดระหว่างตัวอักษรของคำสั่งนี้ไม่ได้: ไปทั้งคำสั่ง
            out[i] = None if sum(flags) * 2 >= len(flags) else ()
    return {i: f for i, f in out.items() if f != ()}


def pick_area(page, sheet: Sheet, area, lines: list = ()) -> Picked | None:
    """ทุกอย่างที่อยู่ในกรอบ area. ของที่ใหญ่กว่ากรอบ (พื้นหลัง เส้นที่ลากยาวออกไป) ไม่ติดมา. None = ไม่มีอะไร."""
    area = tuple(area); sel, rect, seen, n = {}, None, [], {"box": 0, "line": 0, "text": 0, "image": 0, "note": 0, "field": 0, "link": 0}
    widths: list = []
    for m in sheet.marks:
        if not _near(m.box, area) or m.box[0] > m.box[2] or m.box[1] > m.box[3]:
            continue
        if m.kind != "path":
            box = sheet.exact(m) if m.kind == "form" and not _covered(m.box, area) else m.box
            if box is None or not _covered(box, area):
                continue
            sel[m.at] = None; rect = _join(rect, box); n["image"] += 1; continue
        bits = [(None, m.box)] if _covered(m.box, area) else [(k, c) for k, b in _pieces(sheet, m) if _covered(c := _seen(b, m.clip, m.cuts), area)]
        for k, b in bits:
            sel[m.at] = None if k is None or sel.get(m.at, k) is None else (sel.get(m.at) or frozenset()) | frozenset(k)
            rect = _join(rect, b)
        if not bits or _white(m.fill) and not m.width or m.soft:
            continue
        for _k, b in _pieces(sheet, m) if bits[0][0] is None else bits:
            thin = min(b[2] - b[0], b[3] - b[1]) <= THIN; b = _seen(b, m.clip, m.cuts)
            if thin or m.width:
                widths.append(m.width or min(b[2] - b[0], b[3] - b[1]))
            if not any(max(abs(p - q) for p, q in zip(b, s)) < 3 for s in seen):
                seen.append(b); n["line" if thin else "box"] += 1
    body = None
    for m in reversed(sheet.marks):                      # เงาที่บานเลยกรอบที่ลากคลุม: ไปกับกล่องของมัน ไม่ทิ้งไว้ที่เดิม
        if m.kind != "path" or m.soft != 2:
            body = m
        elif body is not None and m.at not in sel and body.at in sel and body.kind == "path" and _fits(m, m.full, body, body.full):
            sel[m.at] = None; rect = _join(rect, m.box)
    ink = _rows(sheet, area, lines); sel.update(ink)
    for i, flags in ink.items():
        for k, (_x, _y, b, *_c) in enumerate(sheet.text[i][0]):
            rect = _join(rect, b) if flags is None or flags[k] else rect
    n["text"] = len({round(g[1] / 2) for i, f in ink.items() for k, g in enumerate(sheet.text[i][0]) if f is None or f[k]})
    marks = []
    for o, kind, r in _marks(page):
        r = tuple(r)
        if kind != "Popup" and _covered(r, area):
            marks.append(_M.pdf_to_num(o)); rect = _join(rect, r); n["field" if kind == "Widget" else "link" if kind == "Link" else "note"] += 1
    photo = _scan(sheet, sel, area)
    if photo:
        rect = _join(rect, photo[1])
    if rect is None:
        return None
    return Picked(sheet, sel, pymupdf.Rect(rect), "area", marks, n, max(set(widths), key=widths.count) if widths else 0.0, photo=photo)


def letters(got: Picked, text) -> list:
    """ตัวอักษรที่เลือก เป็นลำดับใน textsel.PageText: เฉพาะที่อยู่ในของที่เลือก ไม่เอาข้อความอื่นที่ทับอยู่ตรงเดียวกัน."""
    mine: dict = {}
    for i, flags in got.sel.items():
        for k, (_x, _y, b, c, *_g) in enumerate(got.sheet.text.get(i, ((),))[0]):
            if flags is None or flags[k]:
                mine.setdefault(chr(c), []).append(pymupdf.Point((b[0] + b[2]) / 2, (b[1] + b[3]) / 2) * text.m)
    return [i for i, (c, r, _n) in enumerate(text.chars) if any(abs(q.x - (r.x0 + r.x1) / 2) < 3 and r.y0 - 3 <= q.y <= r.y1 + 3 for q in mine.get(c, ()))]


def _scan(sheet: Sheet, sel: dict, area) -> tuple:
    """คลุมบนหน้าสแกน: ในกรอบไม่มีอะไรที่วาดเลย หรือมีข้อความล่องหนของ OCR -> สิ่งที่ตาเห็นอยู่ในภาพ. พื้นหลังของเอกสารที่พิมพ์มาไม่นับ."""
    if any(i in sheet.says and sheet.says[i].shown or i not in sheet.says for i in sel) and not any(i in sheet.says and not sheet.says[i].shown for i in sel):
        return ()
    for m in reversed(sheet.marks):
        if m.kind == "image" and m.at not in sel and _size(m.box) > _size(sheet.frame) * 0.6:
            part = _meet(area, m.box)
            return (m.at, part) if part[2] - part[0] > 2 and part[3] - part[1] > 2 else ()
    return ()


# ---------------------------------------------------------------- คลิกเลือกเส้น/กรอบ
def _away(p, segs, m) -> float:
    """ระยะจากจุดถึงเส้น (หน้า). เส้นโค้งคิดเป็นเส้นตรงสั้นๆ."""
    best = math.inf
    for s in segs:
        if len(s) == 4:
            dots = [tuple(sum(c * q[k] for c, q in zip(((1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3), s)) for k in (0, 1)) for t in (i / 12 for i in range(13))]
        else:
            dots = s
        dots = [_at(q, m) for q in dots]
        for a, b in zip(dots, dots[1:]):
            dx, dy = b[0] - a[0], b[1] - a[1]; n = dx * dx + dy * dy
            t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / n)) if n else 0.0
            best = min(best, math.hypot(a[0] + t * dx - p[0], a[1] + t * dy - p[1]))
    return best


def _is_line(m: Mark, b) -> bool:
    return min(b[2] - b[0], b[3] - b[1]) <= (THIN if not m.width else 0.5)


def light(page) -> bool:
    """เนื้อหน้านี้เบาพอจะหาเส้นใต้เมาส์ทุกครั้งที่ขยับไหม."""
    return len(page.read_contents()) + 6 * sum(len(page.parent.xref_stream_raw(x[0]) or b"") for x in page.get_xobjects()) < 200_000


def touches(sheet: Sheet, pt, tol: float = 3.0) -> bool:
    """จุดนี้อยู่บนเส้นหรือขอบกล่องไหม."""
    return len(sheet.marks) < 6000 and _under_point(sheet, pt, tol, True)[0] is not None


def pick_at(sheet: Sheet, pt, tol: float = 3.0) -> Picked | None:
    """ชิ้นที่จุดนี้: เส้นที่คลิกโดน (บนสุดก่อน) แล้วพื้นสีหรือกรอบที่เล็กสุดที่ล้อมจุดนี้. พื้นหลังเกือบทั้งหน้าไม่นับ."""
    hit, around = _under_point(sheet, pt, tol)
    if not hit and not around:
        return None
    m, ks, b = hit or around
    return _line(sheet, m, ks, b) if _is_line(m, b) else _solid(sheet, m, ks, b)


def _under_point(sheet: Sheet, pt, tol: float, edges: bool = False) -> tuple:
    """(เส้นที่โดน, พื้น/กรอบที่ล้อมจุดนี้). edges = หาเฉพาะเส้นที่โดน."""
    p, big = (pt[0], pt[1]), _size(sheet.frame) * 0.6; hit = around = None
    spot = (p[0], p[1], p[0], p[1])
    for m in reversed(sheet.marks):
        if m.kind != "path" or not _near(m.box, spot, tol) or _white(m.fill) and not m.width or _white(m.line) and m.fill is None:
            continue
        subs = _subpaths([(q[0], o) for q, o in sheet.ops[m.first:m.at] if o in _PATH]) or []
        for ks, b in _pieces(sheet, m):
            seen = _seen(b, m.clip, m.cuts); ks = frozenset(ks)
            if not _near(seen, spot, tol) or not _near(b, spot, tol):
                continue
            if _is_line(m, b):                           # เส้น
                far = _away(p, [s for k in ks for s in subs[k][0]], m.ctm) if m.width else max(b[0] - p[0], p[0] - b[2], b[1] - p[1], p[1] - b[3], 0)
                if far <= tol + m.width / 2 and hit is None:
                    hit = m, ks, b
            elif m.width and not m.soft and _away(p, [s for k in ks for s in subs[k][0]], m.ctm) <= tol + m.width / 2:
                hit = hit or (m, ks, b)
            elif not edges and _within(spot, seen) and _size(seen) < big and (m.fill is not None or any(subs[k][1] or subs[k][0][0][0] == subs[k][0][-1][-1] for k in ks)):
                if around is None or _size(b) < _size(around[2]) * 0.98:
                    around = m, ks, b
        if hit:
            break
    return hit, around


def _done(sheet: Sheet, got: list, what: str) -> Picked:
    """got: [(Mark, เส้นย่อย, กรอบ)]."""
    sel, rect, widths = {}, None, []
    for m, ks, b in got:
        sel[m.at] = (sel.get(m.at) or frozenset()) | ks; rect = _join(rect, _seen(b, m.clip, m.cuts))
        if not m.soft and (m.width or _is_line(m, b)):
            widths.append(m.width or min(b[2] - b[0], b[3] - b[1]))
    for m, _ks, _b in got:
        if sel[m.at] is not None and len(sel[m.at]) == len([1 for segs, _c in _subpaths([(q[0], o) for q, o in sheet.ops[m.first:m.at] if o in _PATH]) or [] if segs]):
            sel[m.at] = None
    last = max(sel); area = tuple(rect)
    filled = any(m.fill is not None and not _is_line(m, b) for m, _ks, b in got)
    over = filled and any(i > last and sheet.says[i].shown and any(_near(g[2], area, -1) for g in v[0]) for i, v in sheet.text.items())
    return Picked(sheet, sel, pymupdf.Rect(rect), what, [], {"line" if what == "line" else "box": 1}, max(set(widths), key=widths.count) if widths else 0.0, "back" if over else None)


def _fits(m: Mark, b, n: Mark, c) -> bool:
    """สองชิ้นนี้เป็นกล่องเดียวกันไหม (เงา พื้น เส้นกรอบ): กรอบ b ของ m กับ c ของ n. เงาบานออกไปได้ไกลตามที่หน้าเว็บตั้งไว้."""
    if (m.soft == 2) != (n.soft == 2):
        shade, body = (b, c) if m.soft == 2 else (c, b)
        return _within(body, shade, 8) and _within(shade, body, 30)
    return _within(c, b, 8) and _within(b, c, 8) and min(_size(c), _size(b)) > 0.6 * max(_size(c), _size(b))


def _solid(sheet: Sheet, m: Mark, ks, b) -> Picked:
    """กล่องหนึ่งกล่อง: เงา พื้น เส้นกรอบ มักเป็นคนละคำสั่งที่วาดติดกัน กรอบเกือบเท่ากัน -> ไปด้วยกัน."""
    got, k = [(m, ks, b)], sheet.marks.index(m)
    for step in (-1, 1):
        last, j = m, k + step
        while 0 <= j < len(sheet.marks):
            n = sheet.marks[j]; lo, hi = sorted((n.at, last.at))
            if n.kind != "path" or any(sheet.ops[i][1] in _SAYS for i in range(lo, hi)):
                break
            box = _box(_points((q[0], o) for q, o in sheet.ops[n.first:n.at] if o in _PATH), n.ctm)
            if not _fits(m, b, n, box):
                break
            got.append((n, frozenset(x for g, _b in _pieces(sheet, n) for x in g), box)); last = n; j += step
    return _done(sheet, got, "box")


def _line(sheet: Sheet, m: Mark, ks, b) -> Picked:
    """เส้นหนึ่งเส้น: ท่อนที่ต่อกันสีเดียวกันหนาเท่ากัน = เส้นเดียว (ตารางวาดทีละช่อง). สี่เส้นที่ล้อมเป็นกรอบพอดี = กล่อง."""
    pool = []
    for n in sheet.marks:
        if n.kind == "path" and not n.soft and not (_white(n.fill) and not n.width) and (n.width or min(n.box[2] - n.box[0], n.box[3] - n.box[1]) <= THIN or n.at - n.first > 1):
            pool += [(n, frozenset(k), c) for k, c in _pieces(sheet, n) if _is_line(n, c)]
        if len(pool) > 4000:
            break
    start = next((q for q in pool if q[0] is m and q[1] == ks), (m, ks, b))
    box = _frame(pool, start)
    if box:
        return _done(sheet, box, "box")
    flat = b[2] - b[0] >= b[3] - b[1]; thick = lambda q: q[0].width or min(q[2][2] - q[2][0], q[2][3] - q[2][1])
    tint = lambda q: q[0].line if q[0].width else q[0].fill
    mid = lambda c: (c[1] + c[3]) / 2 if flat else (c[0] + c[2]) / 2
    same = [q for q in pool if q is not start and (q[2][2] - q[2][0] >= q[2][3] - q[2][1]) == flat and abs(mid(q[2]) - mid(b)) < 0.3 and abs(thick(q) - thick(start)) < 0.2 and tint(q) == tint(start)]
    got, grew = [start], True
    while grew:
        grew = False
        for q in same:
            if q not in got and any(_near(q[2], g[2], 0.6) for g in got):
                got.append(q); grew = True
    return _done(sheet, got, "line")


def _frame(pool: list, start) -> list | None:
    """เส้นที่แตะกันต่อเนื่องจากเส้นนี้ ถ้ารวมแล้วเป็นกรอบสี่เหลี่ยมพอดี (ครบสี่ด้าน ไม่มีเส้นข้างใน)."""
    got, todo = [start], [start]
    while todo:
        a = todo.pop()
        for q in pool:
            if q not in got and _near(q[2], a[2], 1.2):
                got.append(q); todo.append(q)
        if len(got) > 40:
            return None
    r = None
    for q in got:
        r = _join(r, q[2])
    if min(r[2] - r[0], r[3] - r[1]) < 8:
        return None
    sides = {"l": 0.0, "r": 0.0, "t": 0.0, "b": 0.0}
    for _m, _k, c in got:
        w, h = c[2] - c[0], c[3] - c[1]
        side = [s for s, ok in (("l", c[2] - r[0] <= THIN), ("r", r[2] - c[0] <= THIN), ("t", c[3] - r[1] <= THIN), ("b", r[3] - c[1] <= THIN)) if ok]
        if not side:
            return None
        for s in side:
            sides[s] += h if s in "lr" else w
    return got if min(sides["l"], sides["r"]) >= 0.9 * (r[3] - r[1]) and min(sides["t"], sides["b"]) >= 0.9 * (r[2] - r[0]) else None


# ---------------------------------------------------------------- เขียนใหม่
def _n(v: float) -> Decimal:
    return Decimal(format(v, ".9f"))


def _cm(m) -> tuple:
    return _op("cm", *map(_n, m))


def _tidy(ops: list) -> list:
    """q ที่ซ้อนกันโดยไม่มีอะไรคั่น และ cm ที่ติดกัน รวมเป็นอันเดียว: ลากชิ้นเดิมซ้ำๆ แล้วเนื้อหน้าไม่ลึกขึ้นเรื่อยๆ."""
    pair, stack, drop = {}, [], set()
    for i, (_q, o) in enumerate(ops):
        if o == "q":
            stack.append(i)
        elif o == "Q" and stack:
            pair[i] = stack.pop()
    for i, a in pair.items():
        if i + 1 in pair and not any(o in ("BDC", "BMC") for _q, o in ops[pair[i + 1]:a]):
            drop |= {i, a}
    out: list = []
    for i, one in enumerate(ops):
        if i in drop:
            continue
        if one[1] == "cm" and out and out[-1][1] == "cm":
            out[-1] = _cm(_mul(tuple(float(x) for x in one[0][0]), tuple(float(x) for x in out[-1][0][0]))); continue
        if one[1] == "BT" and out and out[-1][1] == "ET":
            out.pop(); continue
        out.append(one)
    return out


def _free(sheet: Sheet, sel: dict) -> set:
    """กรอบตัดสี่เหลี่ยมที่ไม่ได้ตัดอะไรในของที่เลือก (หรือกินขอบไปนิดเดียว): ไม่ต้องติดไป."""
    hold, free = set(), set()
    for m in sheet.marks:
        if m.at in sel:
            for i, c, rect in m.cuts:
                (free if rect and _within(m.full, c, EDGE) else hold).add(i)
    for i in sel:
        if i in sheet.says and i in sheet.text:
            for k, c, rect in sheet.says[i].cuts:
                (free if rect and all(_within(g[2], c, EDGE) for g in sheet.text[i][0]) else hold).add(k)
    return free - hold


def _only(ops: list, gives: dict, free=()) -> list:
    """แค่ของที่เลือก (gives: {คำสั่ง: คำสั่งที่ใช้แทน}) กับสถานะ (พิกัด สี กรอบตัด ฟอนต์ ความจาง) ที่มันใช้. ของอื่นทั้งหน้าไม่ติดไป."""
    if not gives:
        return []
    out: list = []; marks, seen, live = [], [{}], [False]            # seen: สถานะที่ยังไม่มีอะไรใช้ -> ค่าใหม่มาแทน ทิ้งค่าเก่าได้
    end, says = max(gives), any(ops[i][1] in _SAYS for i in gives); path: list = []; cut = False

    def used():
        for k in range(len(live)):
            live[k] = True; seen[k] = {}

    def set_(slot, q, pairs=False):
        old = seen[-1]
        if not pairs:
            for n in old.pop(slot, []):
                out[n] = None
        old.setdefault(slot, []).append(len(out)); out.append(q)
    for k, q in enumerate(ops[:end + 1]):
        o = q[1]
        if o == "q":
            marks.append(len(out)); out.append(q); live.append(False); seen.append({})
        elif o == "Q":
            if marks:
                at = marks.pop(); seen.pop()
                if live.pop():
                    out.append(q)
                else:
                    del out[at:]
        elif o in _PATH:
            path.append(q)
        elif o in ("W", "W*"):
            path.append(q); cut = True
        elif o in _FILL or o in _LINE or o == "n":
            if k in gives:
                out += gives[k]; used()
            if cut and k not in free:
                out += path + [_op("n")]; seen[-1] = {}
            path, cut = [], False
        elif k in gives:
            if o == '"' and says:
                set_("Tw", _op("Tw", q[0][0])); set_("Tc", _op("Tc", q[0][1]))
            out += gives[k]; used()
        elif o == '"' and says:
            set_("Tw", _op("Tw", q[0][0])); set_("Tc", _op("Tc", q[0][1]))
        elif o == "cm":
            out.append(q)
        elif o == "gs":
            out.append(q); seen[-1] = {}
        elif o in _STATE or o in _TEXT and says and o != "TL":
            set_(_COLOR.get(o, o), q, o in ("sc", "scn", "SC", "SCN"))      # ค่านี้ต้องใช้คู่กับ cs/CS ที่ตั้งไว้ก่อน
    return [q for q in out if q is not None] + [_op("Q")] * len(marks)


def _ink(sheet: Sheet, m: Mark, ks, move=None, pt: float | None = None) -> list:
    """เส้นชุดนี้ (เฉพาะเส้นย่อย ks). move = ย่อ-ขยายแล้วเส้นยังหนาเท่าเดิม, pt = ความหนาใหม่."""
    body = [q for q in sheet.ops[m.first:m.at] if q[1] in _PATH]
    if move is None and pt is None or m.soft:
        if ks is None:
            return body + [sheet.ops[m.at]]
        return _trace(_some(body, m.how, ks)) + [_op(_shut(m.how))]
    move = move or _ONE; back = _undo(m.ctm); out = []
    subs = _some(body, m.how, ks)
    for segs, closed in subs:
        r = _box([p for s in segs for p in s], m.ctm)
        if m.width or not _is_line(m, r):
            to = lambda p: _at(_at(_at(p, m.ctm), move), back)
            out.append(([tuple(map(to, s)) for s in segs], closed)); continue
        flat = r[2] - r[0] >= r[3] - r[1]; t = (pt or min(r[2] - r[0], r[3] - r[1])) / 2; x0, y0, x1, y1 = _box([(r[0], r[1]), (r[2], r[3])], move)
        x0, y0, x1, y1 = (x0, (y0 + y1) / 2 - t, x1, (y0 + y1) / 2 + t) if flat else ((x0 + x1) / 2 - t, y0, (x0 + x1) / 2 + t, y1)
        c = [_at(p, back) for p in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
        out.append(([(c[0], c[1]), (c[1], c[2]), (c[2], c[3])], True))
    undo = [_cm(_mul(_mul(m.ctm, _undo(move)), back))] if move != _ONE else []
    wide = [_op("w", _n(pt / (_scale(m.ctm) or 1)))] if pt and m.width else []
    return [_op("q")] + undo + wide + _trace(out) + [_op(_shut(m.how)), _op("Q")]


def _shut(how: str) -> str:
    """s b b* ปิดเส้นสุดท้ายให้เอง: เราปิดไว้ในเส้นทางแล้ว."""
    return {"s": "S", "b": "B", "b*": "B*"}.get(how, how)


def _some(body: list, how: str, ks) -> list:
    subs = [(segs, closed or how in ("s", "b", "b*") and k == last) for last in [len(_subpaths([(q[0], o) for q, o in body]) or []) - 1]
            for k, (segs, closed) in enumerate(_subpaths([(q[0], o) for q, o in body]) or [])]
    out = []
    for k, (segs, closed) in enumerate(subs):
        if segs and (ks is None or k in ks):
            if closed and len(segs) > 1 and len(segs[-1]) == 2 and segs[-1][-1] == segs[0][0]:      # h ลากกลับจุดเริ่มให้เอง
                segs = segs[:-1]
            out.append((segs, closed))
    return out


# ------------------------------------------------ ข้อความ
def _bits(q) -> list:
    last = q[0][-1]
    import pikepdf
    return list(last) if isinstance(last, pikepdf.Array) else [last]


def _strings(q) -> int:
    import pikepdf
    return sum(len(bytes(x)) for x in _bits(q) if isinstance(x, pikepdf.String))


def _per(sheet: Sheet, i: int) -> int:
    """กี่ไบต์ต่อตัวอักษร (0 = ไม่รู้ แยกทีละตัวไม่ได้)."""
    n, g = _strings(sheet.ops[i][0]), len(sheet.text.get(i, ((), 0))[0])
    return 1 if g and n == g else 2 if g and n == g * 2 else 0


def _say(sheet: Sheet, i: int, flags, skip) -> tuple[list, object]:
    """คำสั่งเขียนเดิมที่เหลือเฉพาะตัวอักษรที่ flags เป็นจริง. ตัวที่ข้ามไปเว้นที่ไว้เท่าเดิม ตัวหลังจึงไม่ขยับ.
    skip = ตัวแรกที่ถูกข้ามและยังไม่ได้เว้นที่ (ต่อกันข้ามคำสั่งในแถวเดียวกัน)."""
    import pikepdf
    say, (glyphs, upright) = sheet.says[i], sheet.text[i]; per = _per(sheet, i) or 0
    m = _undo(_mul(say.line, say.ctm)); out, run, k = [], b"", 0

    def gap(a, b) -> Decimal:
        p, q = _at(a, m), _at(b, m)
        return _n(-(q[1] - p[1]) / say.size * 1000 if upright else -(q[0] - p[0]) / (say.size * say.wide) * 1000)
    if not per:
        keep = flags is None or any(flags)
        if not keep:
            return [], skip or glyphs[0]
        return ([gap(skip, glyphs[0])] if skip else []) + _bits(sheet.ops[i][0]), None
    for x in _bits(sheet.ops[i][0]):
        if not isinstance(x, pikepdf.String):
            if skip is None:
                out += ([pikepdf.String(run)] if run else []) + [x]; run = b""
            continue
        raw = bytes(x)
        for n in range(0, len(raw), per):
            if flags is None or flags[k]:
                if skip is not None:
                    out += ([pikepdf.String(run)] if run else []) + [gap(skip, glyphs[k])]; run, skip = b"", None
                run += raw[n:n + per]
            elif skip is None:
                skip = glyphs[k]
            k += 1
        if run:
            out.append(pikepdf.String(run)); run = b""
    return out, skip


def _spoken(sheet: Sheet, i: int, flags) -> list:
    """ตัวอักษรที่เลือกในคำสั่งนี้ เขียนได้ด้วยตัวเอง (ตั้งตำแหน่งเอง ไม่พึ่งคำสั่งก่อนหน้า)."""
    import pikepdf
    say, (glyphs, upright) = sheet.says[i], sheet.text[i]
    k = 0 if flags is None else flags.index(True)
    gives, _skip = _say(sheet, i, flags, None)
    while gives and not isinstance(gives[0], pikepdf.String):          # ระยะหน้าตัวแรก: ตำแหน่งของตัวแรกคิดไว้แล้ว
        gives.pop(0)
    back = _undo(say.ctm); a, b, c, d, _e, _f = say.line
    if upright:                                          # แนวตั้ง: จุดเริ่มที่อ่านได้เลื่อนไปจากจุดเขียน
        first = next(sheet.text[j][0][0] for j in sorted(sheet.says) if sheet.says[j].row == say.row and j in sheet.text)
        p, q = _at(first, back), _at(glyphs[k], back); e, f = say.line[4] + q[0] - p[0], say.line[5] + q[1] - p[1]
    else:
        x, y = _at(glyphs[k], back); e, f = x - say.rise * c, y - say.rise * d
    return [_op("BT"), _op("Tm", *map(_n, (a, b, c, d, e, f))), _op("TJ", pikepdf.Array(gives)), _op("ET")]


# ------------------------------------------------ แยกสองส่วน
def _settle(sheet: Sheet, sel: dict, whole: bool) -> tuple[list, dict, dict]:
    """(คำสั่งทั้งหน้าที่ห่อซึ่งไม่ถูกแตะกลับเป็นห่อเดิม, {ตำแหน่งใหม่: ตำแหน่งเดิม}, ห่อที่เลือกทั้งห่อ {ตำแหน่งใหม่: คำสั่ง})."""
    skip, calls = {}, {}
    paint = {m.at for m in sheet.marks if m.box[0] <= m.box[2] and m.box[1] <= m.box[3]} | {i for i, q in sheet.says.items() if _strings(sheet.ops[i][0])}
    for a, b, call in sorted(sheet.folds, key=lambda f: (f[0], -f[1])):
        if any(s <= a and b <= e for s, e in skip.items()):
            continue
        mine = [i for i in sel if a <= i < b]
        if not mine:
            skip[a] = b; calls[a] = call, False
        elif whole and all(i in sel and sel[i] is None for i in paint if a <= i < b):
            skip[a] = b; calls[a] = call, True
    ops, src, taken, i = [], {}, {}, 0
    while i < len(sheet.ops):
        if i in skip:
            if calls[i][1]:
                taken[len(ops)] = calls[i][0]
            ops.append(calls[i][0]); i = skip[i]; continue
        src[len(ops)] = i; ops.append(sheet.ops[i]); i += 1
    return ops, src, taken


def _four(area, m) -> list:
    """กรอบบนหน้า เป็นเส้นทางในหน่วยของ m."""
    back = _undo(m); a, b, c, d = (tuple(map(_n, _at(p, back))) for p in ((area[0], area[1]), (area[2], area[1]), (area[2], area[3]), (area[0], area[3])))
    return [_op("m", *a), _op("l", *b), _op("l", *c), _op("l", *d), _op("h")]


def _split(sheet: Sheet, sel: dict, move=None, pt: float | None = None, swap: bool = False, photo: tuple = (), paper=()) -> tuple[list, list, dict]:
    """(เนื้อที่เหลือ, เนื้อของที่เลือก, {ตำแหน่งใน ops เดิม: ตำแหน่งในเนื้อที่เหลือ}). swap = เส้นที่เลือกเขียนใหม่ในที่เดิม (ปรับความหนา).
    photo = ส่วนของภาพสแกนที่ไปด้วย ที่เดิมทาสีกระดาษ paper."""
    ops, src, taken = _settle(sheet, {**sel, photo[0]: ()} if photo else sel, move is None and pt is None)
    by, gives, change = {m.at: m for m in sheet.marks}, {k: [q] for k, q in taken.items()}, {}
    for k, i in src.items():
        if i not in sel:
            continue
        o = ops[k][1]
        if i in by and by[i].kind == "path":
            gives[k] = _ink(sheet, by[i], sel[i], move, pt)
        elif o in _SAYS:
            gives[k] = _spoken(sheet, i, sel[i])
        else:
            gives[k] = [ops[k]]
    rest: list = []; where, path, skip, row = {}, [], None, -1; cut = False
    opened: list = []                                    # [คำสั่งที่เปิด, ตรงไหนใน rest, หยิบอะไรออกไปไหม, เหลืออะไรวาดไหม]

    def close(k: int, tail) -> bool:
        """ปิด q หรือ BT. ข้างในถูกหยิบไปหมดแล้ว = ทิ้งเปลือก ไม่งั้นลากของชิ้นเดิมซ้ำๆ เนื้อหน้ายาวขึ้นทุกครั้ง."""
        at, a, taken_, left = opened.pop()
        if opened:
            opened[-1][2] |= taken_; opened[-1][3] |= left
        if left or not taken_:
            return False
        stay = [q for q in rest[a:] if q[1] not in tail]
        if tail == {"q"} and any(q[1] in ("BDC", "BMC", "EMC") for q in stay):
            return False
        rest[a:] = [] if tail == {"q"} else stay
        for n in range(at, k + 1):
            where[n] = min(where[n], a)
        return True
    for k, q in enumerate(ops):
        o, i = q[1], src.get(k, -1); where[k] = len(rest)
        if o in ("q", "BT"):
            opened.append([k, len(rest), False, False])
        elif opened and (k in gives or o in _FILL or o in _LINE or o in _SAYS or o in ("Do", "sh", "INLINE IMAGE")):
            opened[-1][2] |= k in gives; opened[-1][3] |= k not in gives or sel.get(i) is not None or swap
        elif opened and (o == "Q" and ops[opened[-1][0]][1] == "q" and close(k, {"q"}) or o == "ET" and ops[opened[-1][0]][1] == "BT" and close(k, _PLACE)):
            continue
        if o in _PATH or o in ("W", "W*"):
            cut = cut or o[0] == "W"; path.append(q); continue
        if o in _FILL or o in _LINE or o == "n":
            if k not in gives:
                rest += path + [q]
            else:
                if sel[i] is not None:                   # เส้นอื่นในคำสั่งเดียวกันอยู่ที่เดิม
                    body = [p for p in path if p[1] in _PATH]; n = len(_subpaths([(p[0], p[1]) for p in ((x[0][0], x[1]) for x in body)]) or [])
                    left = _some(body, o, frozenset(range(n)) - sel[i])
                    rest += _trace(left) + [_op(_shut(o))] if left else []
                if swap:
                    a = len(rest); rest += gives[k]; change[k] = a, len(rest)
                if cut:
                    rest += path + [_op("n")]
            path, cut = [], False; continue
        if path:                                         # เส้นที่ไม่ได้วาด
            rest += path; path = []
        if o in _SAYS and i >= 0:
            if sheet.says[i].row != row:
                row, skip = sheet.says[i].row, None
            if k in gives or skip is not None:
                rest += [_op("Tw", q[0][0]), _op("Tc", q[0][1])] if o == '"' else []
                rest += [_op("T*")] if o in ("'", '"') else []
                if i not in sheet.text:
                    if not _strings(q[0]):
                        continue
                    raise Cannot("แยกข้อความตรงนี้ออกจากข้อความข้างๆ ไม่ได้")
                flags = None if k not in gives else [False] * len(sheet.text[i][0]) if sel[i] is None else [not f for f in sel[i]]
                bits, skip = _say(sheet, i, flags, skip)
                if bits:
                    import pikepdf
                    rest.append(_op("TJ", pikepdf.Array(bits)))
                continue
        if k in gives and not swap:
            continue
        rest.append(q)
        if photo and i == photo[0]:
            rest += [_op("q"), _op("rg", *map(_n, paper)), *_four(photo[1], by[i].ctm), _op("f"), _op("Q")]
    where[len(ops)] = len(rest) + len(path); rest += path
    loose = _free(sheet, sel); mine = _only(ops, gives, {k for k, i in src.items() if i in loose})
    if photo:
        k = next(k for k, i in src.items() if i == photo[0])
        mine = [_op("q"), *_four(photo[1], sheet.tm), _op("W"), _op("n"), *_only(ops, {k: [ops[k]]}), _op("Q")] + mine
    return rest, mine, change if swap else where


# ---------------------------------------------------------------- ลงหน้า
def _holding(ops: list, end: int) -> tuple[list, int, bool]:
    """(คำสั่งที่ทำให้ได้สถานะเดิมตรง ops[end], q ที่ยังเปิดอยู่, มีสถานะนอก q ไหม)."""
    out, marks, path, cut, slots = [], [], [], False, [{}]
    for q in ops[:end]:
        o = q[1]
        if o == "q":
            marks.append(len(out)); out.append(q); slots.append({})
        elif o == "Q":
            if marks:
                del out[marks.pop():]; slots.pop()
        elif o in _PATH or o in ("W", "W*"):
            path.append(q); cut = cut or o[0] == "W"
        elif o in _FILL or o in _LINE or o == "n":
            if cut:
                out += [p for p in path] + [_op("n")]; slots[-1] = {}
            path, cut = [], False
        elif o in ("cm", "gs"):
            out.append(q); slots[-1] = {}
        elif o in _STATE or o in _TEXT:
            slot = _COLOR.get(o, o)
            if o not in ("sc", "scn", "SC", "SCN") and slot in slots[-1]:
                out[slots[-1][slot]] = None
            if o not in ("sc", "scn", "SC", "SCN", "cs", "CS"):
                slots[-1][slot] = len(out)
            else:
                slots[-1].pop(slot, None)
            out.append(q)
    first = marks[0] if marks else len(out)
    return [q for q in out if q is not None], len(marks), any(q is not None for q in out[:first])


def _insert(ops: list, at: int, block: list) -> tuple[list, int]:
    """แทรก block ที่ตำแหน่ง at โดยไม่ติดพิกัด/กรอบตัด/สีของเนื้อรอบๆ -> (เนื้อใหม่, block เริ่มตรงไหน)."""
    state, deep, loose = _holding(ops, at)
    if at >= len(ops) and not state:
        return ops + block, len(ops)
    if not state:
        return ops[:at] + block + ops[at:], at
    head = [_op("q")] if loose else []
    before = head + ops[:at] + [_op("Q")] * (deep + bool(loose))
    if at >= len(ops):
        return before + block, len(before)
    after = head + state + ops[at:]; _s, left, _l = _holding(before + after, len(before) + len(after))
    return before + block + after + [_op("Q")] * (left if loose else 0), len(before)


def _even(ops: list) -> list:
    """ทิ้ง Q ที่ไม่มีคู่ (ไฟล์เพี้ยน): ไม่งั้นมันปิด q ที่เราเปิดครอบไว้."""
    deep, out = 0, []
    for q in ops:
        deep += (q[1] == "q") - (q[1] == "Q")
        if deep < 0:
            deep = 0; continue
        out.append(q)
    return out


def _write(page, sheet: Sheet, ops: list) -> None:
    calls = lambda some: {str(q[0][0])[1:] for q, o in some if o == "Do"}
    old = calls(_read(page.read_contents())[0]); sheet.lend(page, ops)
    with in_step(page):
        page.set_contents(heavy.new(page.parent, _pack(ops)))
    forsake(page, old - calls(ops))


def _turned(m, tm) -> tuple:
    """เมทริกซ์ที่ทำงานบนหน้า เขียนในหน่วยของไฟล์."""
    return _mul(_mul(tm, m), _undo(tm))


def fit(src, dst) -> pymupdf.Matrix:
    """เมทริกซ์ที่พากรอบ src ไปเป็น dst (ด้านที่แบน เช่นเส้นเดียว: เลื่อนอย่างเดียว)."""
    w, h = src[2] - src[0], src[3] - src[1]
    a, d = (dst[2] - dst[0]) / w if w > 0.01 else 1.0, (dst[3] - dst[1]) / h if h > 0.01 else 1.0
    a, d = (1.0 if abs(a - 1) < 1e-6 else a), (1.0 if abs(d - 1) < 1e-6 else d)
    return pymupdf.Matrix(a, 0.0, 0.0, d, dst[0] - src[0] * a, dst[1] - src[1] * d)


def _glyphs(page) -> list:
    """ตัวอักษรทุกตัวที่เนื้อหน้าเขียน: (x, y, รหัส, เลขรูปในฟอนต์, วิธีวาด). ไม่ใช้ get_text(): มันขยับจุดเริ่มของสระ/วรรณยุกต์เอง.
    ตัวหนาที่ทั้งระบายและลากเส้น (Crystal Reports) MuPDF นับสองครั้ง ต่างกันที่วิธีวาด."""
    with content_only(page):
        return [(*c[2], c[0], c[1], s["type"]) for s in page.get_texttrace() for c in s["chars"] if c[1] >= 0]


def _check(page, was: list, sheet: Sheet, sel: dict, move) -> None:
    """นับตัวอักษรทั้งหน้าหลังทำ: ตัวที่เลือกอยู่ที่ใหม่ (หรือหายไป) ตัวอื่นอยู่ที่เดิมครบ. ไม่ตรง = ยกเลิกทั้งคำสั่ง."""
    spots: dict = {}
    for i, flags in sel.items():
        for k, (x, y, _b, c, g) in enumerate(sheet.text[i][0] if i in sheet.says else ()):
            if flags is None or flags[k]:
                for t in (0, 1, 3):
                    spots.setdefault((c, g, t, round(x)), []).append((x, y))

    def mine(x, y, c, g, t) -> bool:                        # ตัวเดียวกันเขียนซ้ำที่เดิม เลือกไว้ตัวเดียว: นับตัวเดียว
        hit = next(((v, q) for a in (0, -1, 1) for v in (spots.get((c, g, t, round(x) + a), ()),) for q in v if abs(q[0] - x) < 0.01 and abs(q[1] - y) < 0.01), None)
        if hit:
            hit[0].remove(hit[1])
        return hit is not None
    want: dict = {}; left = 0
    for x, y, c, g, t in was:
        if spots and mine(x, y, c, g, t):
            if move is None:
                continue
            x, y = _at((x, y), move)
        want.setdefault((c, g, t, round(x)), []).append((x, y)); left += 1
    for x, y, c, g, t in _glyphs(page):
        hit = next(((v, q) for a in (0, -1, 1) for v in (want.get((c, g, t, round(x) + a), ()),) for q in v if abs(q[0] - x) < 0.1 and abs(q[1] - y) < 0.1), None)
        if hit is None:
            raise Cannot("ข้อความในหน้านี้จะเพี้ยน จึงไม่ทำ")
        hit[0].remove(hit[1]); left -= 1
    if left:
        raise Cannot("ข้อความในหน้านี้จะหาย จึงไม่ทำ")


def _bend(o, m) -> None:
    """คอมเมนต์ ช่องฟอร์ม ลิงก์ ไปตามเมทริกซ์ (หน่วยของไฟล์)."""
    def go(a, square=False):
        v = [_M.pdf_to_real(_M.pdf_array_get(a, k)) for k in range(_M.pdf_array_len(a))]
        p = [_at(q, m) for q in zip(v[0::2], v[1::2])]
        if square and len(p) == 2:
            p = [(min(p[0][0], p[1][0]), min(p[0][1], p[1][1])), (max(p[0][0], p[1][0]), max(p[0][1], p[1][1]))]
        for k, x in enumerate(x for q in p for x in q):
            _M.pdf_array_put(a, k, _M.pdf_new_real(x))
    go(_M.pdf_dict_gets(o, "Rect"), True)
    for key in ("QuadPoints", "Vertices", "L", "CL"):
        go(_M.pdf_dict_gets(o, key))
    ink = _M.pdf_dict_gets(o, "InkList")
    for k in range(_M.pdf_array_len(ink)):
        go(_M.pdf_array_get(ink, k))


def _drop_marks(page, xrefs: list) -> None:
    from .annots import delete_group
    from .keepall import _drop_fields
    if not xrefs:
        return
    doc = page.parent; notes = {a.xref for a in page.annots() or []}
    for x in xrefs:
        if x in notes:
            delete_group(page, x)
    arr = _M.pdf_dict_gets(_obj(doc, page.xref), "Annots")
    for k in reversed(range(_M.pdf_array_len(arr))):
        if _M.pdf_to_num(_M.pdf_array_get(arr, k)) in xrefs:
            _M.pdf_array_delete(arr, k)
    _drop_fields(doc, set(xrefs)); _M.pdf_sync_page(pymupdf._as_pdf_page(page))


def _again(page, got: Picked, spans: list, rect, layer=None) -> Picked:
    """ของชิ้นเดิมหลังเขียนใหม่ (คำสั่งในช่วง spans ของเนื้อหน้า) ยังถูกเลือกอยู่ ลากต่อได้เลย แม้ไปวางทับของอื่น."""
    s = Sheet(page); ins = lambda i: any(a <= s.top[i] < b for a, b in spans)
    sel = {m.at: None for m in s.marks if ins(m.at)} | {i: None for i in s.says if ins(i) and i in s.text}
    return Picked(s, sel, pymupdf.Rect(rect), got.what, got.marks, got.count, got.width, layer)


def _paper(page, photo: tuple) -> tuple:
    """สีกระดาษรอบส่วนของภาพสแกนที่จะยกออก (ค่ากลางของจุดรอบขอบ)."""
    if not photo:
        return ()
    x0, y0, x1, y1 = photo[1]
    pix = page.get_pixmap(matrix=pymupdf.Matrix(1, 1), clip=(pymupdf.Rect(x0 - 2, y0 - 2, x1 + 2, y1 + 2) * page.rotation_matrix).normalize(), colorspace=pymupdf.csRGB, alpha=False, annots=False)
    w, h = pix.width, pix.height; edge = [pix.pixel(x, y) for y in range(h) for x in (range(w) if y < 2 or y >= h - 2 else (0, w - 1))]
    return tuple(sorted(p[k] for p in edge)[len(edge) // 2] / 255 for k in range(3))


def remove(page, got: Picked) -> None:
    was = _glyphs(page); rest, _mine, _w = _split(got.sheet, got.sel, photo=got.photo, paper=_paper(page, got.photo))
    _write(page, got.sheet, rest); _drop_marks(page, got.marks); _check(page, was, got.sheet, got.sel, None)


def place(page, got: Picked, dst, front: bool | None = None) -> Picked:
    """ย้าย/ย่อ-ขยายไปที่ dst. กล่องหรือเส้นที่คลิกเลือก: เส้นหนาเท่าเดิม. พื้นที่ที่ลากคลุม: ทุกอย่างย่อ-ขยายตามกัน.
    front None = กล่องที่มีข้อความเขียนทับอยู่ ยังอยู่หลังข้อความ นอกนั้นอยู่บนสุด."""
    sheet, was, r = got.sheet, _glyphs(page), got.rect; move = tuple(fit(tuple(r), tuple(dst)))
    dst = pymupdf.Rect(r.x0 * move[0] + move[4], r.y0 * move[3] + move[5], r.x1 * move[0] + move[4], r.y1 * move[3] + move[5])      # ที่ไปอยู่จริง (ด้านที่แบนไม่ยืด)
    grown = abs(move[0] - 1) > 1e-6 or abs(move[3] - 1) > 1e-6
    rest, mine, where = _split(sheet, got.sel, move if grown and got.what != "area" else None, photo=got.photo, paper=_paper(page, got.photo))
    file = _turned(move, sheet.tm); rest = _even(rest)
    block = _tidy([_op("q"), _cm(file)] + mine + [_op("Q")]) if mine else []
    back = got.layer == "back" if front is None else not front
    at = _under(sheet, got.sel, tuple(dst), where, len(rest)) if back and mine else len(rest)
    ops, start = _insert(rest, at, block); _write(page, sheet, ops)
    if got.marks:
        for o, _kind_, _r in list(_marks(page)):
            if _M.pdf_to_num(o) in got.marks:
                _bend(o, file)
        _M.pdf_sync_page(pymupdf._as_pdf_page(page))
    _check(page, was, sheet, got.sel, move)
    return _again(page, got, [(start, start + len(block))], dst, "back" if at < len(rest) else None)


def _under(sheet: Sheet, sel: dict, dst, where: dict, end: int) -> int:
    """ที่แทรกที่สูงที่สุดที่ข้อความซึ่งเห็นอยู่ตรง dst ยังอยู่ข้างหน้า."""
    cover = max((m.at for m in sheet.marks if m.at not in sel and not m.soft and (m.fill is not None or m.kind == "image") and _within(dst, m.box, 1)), default=-1)
    first = min((i for i, (g, _v) in sheet.text.items() if i not in sel and i > cover and sheet.says[i].shown and any(_near(c[2], dst, -0.5) for c in g)), default=None)
    if first is None:
        return end
    for a, b, _c in sorted(sheet.folds):                 # ข้อความในห่อ: แทรกก่อนห่อ
        if a <= first < b:
            first = a; break
    while first > 0 and sheet.ops[first][1] != "BT" and sheet.ops[first][1] not in ("q", "Q"):
        first -= 1
    _ops, src, _t = _settle(sheet, sel, True); at = {i: k for k, i in src.items()}
    k = at.get(first)
    if k is None:                                        # หัวของห่อที่กลับเป็นห่อเดิม
        k = max((n for i, n in at.items() if i < first), default=-1) + 1
    return where.get(k, end)


def restyle(page, got: Picked, pt: float) -> Picked:
    """เส้นทุกเส้นที่เลือกหนา pt ที่เดิม ชั้นเดิม."""
    was = _glyphs(page); sheet = got.sheet; by = {m.at: m for m in sheet.marks}
    lines = {}
    for i, ks in got.sel.items():
        m = by.get(i)
        if m is None or m.kind != "path" or m.soft:
            continue
        bits = [(k, b) for k, b in _pieces(sheet, m) if (ks is None or k <= ks) and (m.width or _is_line(m, b) and not _white(m.fill))]
        if bits:
            lines[i] = None if ks is None and len(bits) == len(_pieces(sheet, m)) else frozenset(x for k, _b in bits for x in k)
    if not lines:
        raise Cannot("ที่เลือกไว้ไม่มีเส้นให้ปรับความหนา")
    keep = [k for k in got.sel if k not in lines]; sheet.text      # ของเดิมต้องอ่านก่อนเขียนทับ
    tight = any(m.at in lines and not _within(m.full, c, -pt / 2) for m in sheet.marks for _i, c, _r in (m.cuts if m.at in lines else ()))
    if tight:                                            # กรอบตัดของหน้าจะกินเส้นที่หนาขึ้น: เขียนนอกกรอบตัด
        rest, mine, where = _split(sheet, lines, None, pt); rest = _even(rest); top = max(lines)
        _ops, src, _t = _settle(sheet, lines, False); block = _tidy([_op("q")] + mine + [_op("Q")])
        rest, a = _insert(rest, next(where[k] for k, i in src.items() if i == top), block); spans = [(a, a + len(block))]
    else:
        rest, _m, change = _split(sheet, lines, None, pt, swap=True); spans = list(change.values())
    _write(page, sheet, rest); _check(page, was, sheet, {}, None)
    new = _again(page, got, spans, got.rect, got.layer); new.width = pt
    return new if not keep else _rejoin(page, got, new)


def _rejoin(page, got: Picked, new: Picked) -> Picked:
    """ปรับเส้นแล้ว ของอื่นที่เลือกไว้ด้วยกัน (พื้น ข้อความ รูป) ยังถูกเลือกอยู่: หาคู่จากชนิดและกรอบเดิม."""
    s, old = new.sheet, got.sheet; by = {m.at: m for m in old.marks}
    want = [(by[i].kind, by[i].box, ks) for i, ks in got.sel.items() if i in by]
    for m in s.marks:
        hit = next((w for w in want if w[0] == m.kind and max(abs(a - b) for a, b in zip(w[1], m.box)) < 0.01), None)
        if hit and m.at not in new.sel:
            new.sel[m.at] = hit[2]
    says = {}
    for i, ks in got.sel.items():
        if i in old.text and old.text[i][0]:
            says.setdefault(tuple(round(v, 2) for v in old.text[i][0][0][:2]) + (len(old.text[i][0]),), []).append(ks)
    for i, (g, _v) in s.text.items():
        ks = says.get(tuple(round(v, 2) for v in g[0][:2]) + (len(g),)) if g else None
        if ks:
            new.sel[i] = ks.pop(0)
    return new
