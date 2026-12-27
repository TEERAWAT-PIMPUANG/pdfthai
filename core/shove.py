"""เลื่อนเนื้อหาทั้งแถบขึ้น/ลง "ในที่เดิมของไฟล์" และยืด/หดกรอบที่คร่อมแถบ (เหมือนแถวตารางใน Word ที่สูงขึ้นตามข้อความ).

วิธีเดิม (ตัดเป็นสำเนาแล้ววางทับ) เส้นข้างของกรอบขาดเป็นช่วง เส้นที่ไฟล์วาดรวมชุดเดียวกันไม่ตามลงมา ข้อความจึงทับเส้น และไฟล์ซ้อนชั้นขึ้นทุกครั้ง.
ที่นี่แก้ตัวเลขตำแหน่งในคำสั่งวาดเดิม: ข้อความ/รูปเลื่อนทั้งชิ้น จุดของเส้นที่อยู่ในแถบเลื่อน จุดที่อยู่นอกแถบอยู่ที่เดิม.
นับตัวอักษรหลังแก้ทุกครั้ง ไม่ตรง = คืนของเดิมแล้วบอก False ให้ผู้เรียกใช้วิธีเดิม."""
from __future__ import annotations

import pymupdf

from . import heavy
from .keepall import _M, _obj, resources
from .linecut import _box, _mul, _name, _subpaths
from .pagetree import content_only
from .thaitext import FLAGS_TEXT

_BUILD = {"m", "l", "c", "v", "y", "re", "h"}
_PAINT = {"S", "s", "f", "F", "f*", "B", "B*", "b", "b*", "n"}
_ONE = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


class _Cannot(Exception):
    """ไฟล์นี้ใช้สิ่งที่ผูกกับตำแหน่งบนหน้า (ลวดลายพื้น หน้ากากโปร่งใส): เลื่อนเฉพาะรูปทรงแล้วหน้าตาเปลี่ยน."""


def _undo(m):
    d = m[0] * m[3] - m[1] * m[2]
    if abs(d) < 1e-12:
        raise _Cannot
    a, b, c, e = m[3] / d, -m[1] / d, -m[2] / d, m[0] / d
    return a, b, c, e, -(m[4] * a + m[5] * c), -(m[4] * b + m[5] * e)


def _at(p, m):
    return p[0] * m[0] + p[1] * m[2] + m[4], p[0] * m[1] + p[1] * m[3] + m[5]


def _say(v, name: str) -> bytes:
    """คำสั่งหนึ่งบรรทัดในเนื้อหน้า."""
    return " ".join([*(format(x, ".7f") for x in v), name]).encode()


def _write(pk, out: list) -> bytes:
    """คำสั่งเดิม (ของ pikepdf) สลับกับที่เขียนใหม่ (bytes) -> เนื้อหน้า."""
    parts, same = [], []
    for x in out:
        if type(x) is not bytes:
            same.append(x); continue
        if same:
            parts.append(pk.unparse_content_stream(same)); same = []
        parts.append(x)
    return b"\n".join(parts + [pk.unparse_content_stream(same)] * bool(same))


class _Shove:
    def __init__(self, doc, lo: float, hi: float, up: float, photo: tuple | None):
        """lo..hi = แถบ (พิกัด PDF: y ขึ้น), up = เลื่อนขึ้นเท่าไร, photo = กรอบของภาพสแกนที่ต้องแบ่งเป็นสองส่วน."""
        import pikepdf
        self.pk, self.doc, self.pdf = pikepdf, doc, pikepdf.new()
        self.lo, self.hi, self.up, self.photo, self.count = lo, hi, up, photo, 0

    def inside(self, y: float) -> bool:
        return self.lo <= y <= self.hi

    def by(self, ctm) -> tuple:
        """เมทริกซ์ที่เลื่อนขึ้น up บนหน้า เขียนในหน่วยของ ctm."""
        return _mul(_mul(ctm, (1, 0, 0, 1, 0, self.up)), _undo(ctm))

    # ---------------------------------------------------------------- เส้นและพื้นสี
    def quick(self, ops, ctm) -> tuple:
        """เส้นชุดที่ไม่คร่อมขอบแถบ (ตัวอักษรที่เป็นลายเส้น: หน้าเดียวมีเป็นพันตัว): (รู้ผลแล้วไหม, เนื้อใหม่ | None = อยู่ที่เดิม)."""
        if ops[0][1] not in ("m", "re"):
            return False, None
        num = [[float(x) for x in v] for v, _name in ops]
        ys = []
        for v, (_v, name) in zip(num, ops):
            if name == "re":
                v = [v[0], v[1], v[0] + v[2], v[1], v[0] + v[2], v[1] + v[3], v[0], v[1] + v[3]]
            ys += [x * ctm[1] + y * ctm[3] + ctm[5] for x, y in zip(v[::2], v[1::2])]
        y0, y1 = min(ys), max(ys)
        if y1 < self.lo or y0 > self.hi:
            return True, None
        if not (self.inside(y0) and self.inside(y1)):
            return False, None
        back = _undo(ctm); dx, dy = self.up * back[2], self.up * back[3]
        return True, b"\n".join(_say((v[0] + dx, v[1] + dy, v[2], v[3]) if name == "re" else [x + (dy if i % 2 else dx) for i, x in enumerate(v)], name)
                               for v, (_v, name) in zip(num, ops))

    def path(self, ops, ctm, hides: bool = False) -> list | None:
        """คำสั่งสร้างเส้นชุดใหม่ หรือ None = ไม่มีจุดไหนต้องเลื่อน. hides = กรอบตัดขอบ (W) ไม่ใช่เส้นที่เห็น."""
        subs = _subpaths(ops)
        if not subs:
            return None
        out, back, moved = [], _undo(ctm), False
        for (segs, closed), kind in zip(subs, self._kinds(ops, len(subs))):
            pts = [q for s in segs for q in s]
            if not pts:
                continue
            page = [[_at(q, ctm) for q in s] for s in segs]
            x0, y0, x1, y1 = _box(pts, ctm)
            shift = self._rule(page, x0, y0, x1, y1, hides)
            new = [[_at((x, y + self.up), back) if shift(y) else q for q, (x, y) in zip(s, p)] for s, p in zip(segs, page)]
            moved = moved or any(shift(y) for p in page for _x, y in p)
            if kind == "re" and abs(new[0][0][1] - new[0][1][1]) < 1e-6 and abs(new[1][0][0] - new[1][1][0]) < 1e-6:
                (a, b), (c, d) = new[0][0], new[1][1]
                out.append(((a, b, c - a, d - b), "re")); continue
            at = None
            for s in new:
                if s[0] != at:
                    out.append((s[0], "m"))
                out.append((tuple(v for q in s[1:] for v in q), "l" if len(s) == 2 else "c")); at = s[-1]
            if closed:
                out.append(((), "h"))
        return out if moved else None

    @staticmethod
    def _kinds(ops, n: int) -> list:
        out = []
        shut = False
        for _v, name in ops:
            if name in ("m", "re"):
                out.append(name); shut = name == "re"
            elif name == "h":
                shut = True
            elif shut:
                out.append("m"); shut = False
        return out if len(out) == n else ["m"] * n

    def _rule(self, page, x0, y0, x1, y1, hides: bool):
        """จุดไหนของเส้นนี้เลื่อน: อยู่ในแถบ/นอกแถบทั้งเส้น = ทั้งเส้น, คร่อมขอบแถบ = ทีละจุด (ยืด) ยกเว้นรูปทรงที่ยืดแล้วเพี้ยน."""
        whole = self.inside((y0 + y1) / 2)
        if self.inside(y0) and self.inside(y1) or y1 < self.lo or y0 > self.hi:
            return lambda y: whole
        if hides:                                        # คร่อมขอบแถบ: ข้างในมีทั้งของที่เลื่อนและไม่เลื่อน ขยายออกได้ ห้ามหดเข้า (Word ตัดขอบทีละช่องตาราง)
            if any(len(p) > 2 or min(abs(p[0][0] - p[1][0]), abs(p[0][1] - p[1][1])) > 0.5 for p in page):
                return lambda y: False
            return lambda y: self.inside(y) and (y > (y0 + y1) / 2) == (self.up > 0)
        if y0 < self.lo:                                 # ยื่นเลยขอบล่างของแถบ: พื้นหลัง/กรอบทั้งหน้าอยู่ที่เดิม
            return lambda y: False
        if y1 - y0 < 3 or x1 - x0 < 16 and 0.6 < (x1 - x0) / (y1 - y0) < 1.7:      # เส้นหนา/ช่องติ๊ก
            return lambda y: whole
        for p in page:
            cross = len({self.inside(y) for _x, y in p}) > 1
            if cross and (len(p) > 2 or abs(p[0][0] - p[1][0]) > 0.5):             # โค้ง/เส้นเฉียงที่คร่อม
                return lambda y: whole
        return self.inside

    # ---------------------------------------------------------------- เนื้อหน้า/ฟอร์ม
    def run(self, raw: bytes, res, ctm, deep: int = 0) -> tuple | None:
        """(เนื้อใหม่, {ชื่อฟอร์มใหม่: เลขวัตถุ}) หรือ None = ไม่มีอะไรต้องเลื่อน."""
        pk = self.pk
        out, path, lines, stack, forms, done = [], [], [], [], {}, False      # lines = คำสั่งเดิมของ path
        lead, size, rise, tint, clip, winding = 0.0, 1.0, 0.0, [False, False], None, None
        line = real = _ONE                               # เมทริกซ์บรรทัด: ของไฟล์เดิม / ในเนื้อใหม่
        fresh = True
        put = lambda v, name: out.append(_say(v, name))
        step = lambda m, x, y: _mul((1, 0, 0, 1, x, y), m)

        def show():
            """ก่อนเขียนข้อความชุดใหม่: เส้นฐานอยู่ในแถบไหม."""
            nonlocal real, fresh, done
            if not fresh:
                return
            fresh = False
            m = _mul(line, ctm)
            tall = size * (m[2] ** 2 + m[3] ** 2) ** 0.5
            y = _at((0, rise), m)[1] + (0.3 * tall if abs(m[1]) < abs(m[0]) * 0.01 else 0)
            want = _mul(line, self.by(ctm)) if self.inside(y) else line
            if want != line:
                done = True
            if max(abs(p - q) for p, q in zip(want, real)) > 1e-9:
                put(want, "Tm"); real = want

        for ins in pk.parse_content_stream(pk.Stream(self.pdf, raw)):
            operands, op = ins
            name = str(op)
            if name in _BUILD:
                path.append((operands, name)); lines.append(ins); continue
            if name in ("W", "W*"):
                winding = name; continue
            if name in _PAINT:
                known, new = self.quick(path, ctm) if path else (True, None)
                if not known:
                    new = self.path(path, ctm, name == "n")
                if new is not None:
                    if name != "n" and (tint[0] and name not in ("S", "s") or tint[1] and name not in ("f", "F", "f*")):
                        raise _Cannot
                    done = True
                    if known:
                        out.append(new)
                    for v, o in () if known else new:
                        put(v, o)
                else:
                    out += lines
                if winding:
                    out.append(([], pk.Operator(winding)))
                    subs = _subpaths(path) or []
                    pts = [q for s, _c in subs for seg in s for q in seg]
                    if pts:
                        b = _box(pts, ctm)
                        clip = b if clip is None else (max(clip[0], b[0]), max(clip[1], b[1]), min(clip[2], b[2]), min(clip[3], b[3]))
                out.append(ins); path, lines, winding = [], [], None; continue
            v = [float(x) for x in operands] if name in ("cm", "Td", "TD", "Tm", "TL", "Ts") else []
            if name == "q":
                stack.append((ctm, lead, size, rise, list(tint), clip))
            elif name == "Q" and stack:
                ctm, lead, size, rise, tint, clip = stack.pop()
            elif name == "cm":
                ctm = _mul(v, ctm)
            elif name == "BT":
                line = real = _ONE; fresh = True
            elif name in ("Td", "TD"):
                if name == "TD":
                    lead = -v[1]
                line, real, fresh = step(line, *v), step(real, *v), True
            elif name == "Tm":
                line = real = tuple(v); fresh = True
            elif name == "TL":
                lead = v[0]
            elif name == "Ts":
                rise = v[0]
            elif name == "Tf":
                size = abs(float(operands[1])) or 1.0
            elif name == "T*":
                line, real, fresh = step(line, 0, -lead), step(real, 0, -lead), True
            elif name in ("'", '"'):                      # ขึ้นบรรทัดใหม่แล้วเขียน: แยกเป็นสองคำสั่ง
                if name == '"':
                    out += [([operands[0]], pk.Operator("Tw")), ([operands[1]], pk.Operator("Tc"))]
                out.append(([], pk.Operator("T*")))
                line, real, fresh = step(line, 0, -lead), step(real, 0, -lead), True
                show(); out.append(([operands[-1]], pk.Operator("Tj"))); continue
            elif name in ("Tj", "TJ"):
                show()
            elif name in ("g", "rg", "k", "cs", "sc"):
                tint[0] = False
            elif name in ("G", "RG", "K", "CS", "SC"):
                tint[1] = False
            elif name in ("scn", "SCN"):
                tint[name == "SCN"] = bool(operands) and isinstance(operands[-1], pk.Name)
            elif name == "gs":
                mask = _M.pdf_dict_gets(_M.pdf_dict_gets(_M.pdf_dict_gets(res, "ExtGState"), str(operands[0])[1:]), "SMask")
                if _M.pdf_is_dict(mask):
                    raise _Cannot
            elif name == "sh":
                if clip and self.inside(clip[1]) and self.inside(clip[3]):
                    done = True; out.append(([], pk.Operator("q"))); put(self.by(ctm), "cm"); out += [(operands, op), ([], pk.Operator("Q"))]; continue
            elif name == "INLINE IMAGE" or name == "Do" and self._kind(res, operands) == "Image":
                got = self.image(ctm)
                if got:
                    done = True
                    for hold, m in got:
                        out.append(([], pk.Operator("q")))
                        for v, o in hold:
                            put(v, o)
                        if m:
                            put(m, "cm")
                        out += [(operands, op), ([], pk.Operator("Q"))]
                    continue
            elif name == "Do" and self._kind(res, operands) == "Form":
                new = self.form(res, str(operands[0])[1:], ctm, deep)
                if new:
                    key = f"PDFThaiShove{new}"; forms[key] = new; done = True; ins = [pk.Name("/" + key)], op
            out.append(ins)
        return (_write(pk, out + lines), forms) if done else None

    @staticmethod
    def _kind(res, operands) -> str:
        return _M.pdf_to_name(_M.pdf_dict_gets(_M.pdf_dict_gets(_M.pdf_dict_gets(res, "XObject"), str(operands[0])[1:]), "Subtype"))

    def image(self, ctm) -> list:
        """[(คำสั่งตัดขอบ, เมทริกซ์ | None), …] วาดรูปกี่ครั้งตรงไหน. [] = อยู่ที่เดิม."""
        x0, y0, x1, y1 = _box([(0, 0), (1, 0), (1, 1), (0, 1)], ctm)
        if self.photo and max(abs(p - q) for p, q in zip(self.photo, (x0, y0, x1, y1))) < 1 and not (self.inside(y0) and self.inside(y1)):
            back = _undo(ctm)                            # ภาพสแกนทั้งหน้า: ส่วนที่อยู่ในแถบเลื่อน ส่วนอื่นอยู่ที่เดิม (ไฟล์ภาพเดิม ไม่ถูกตัด)

            def hold(*rows):
                ops = []
                for a, b in rows:
                    c = [_at(q, back) for q in ((x0, a), (x1, a), (x1, b), (x0, b))]
                    ops += [(c[0], "m"), *((q, "l") for q in c[1:]), ((), "h")]
                return [*ops, ((), "W"), ((), "n")]
            rows = [(a, b) for a, b in ((y0, max(y0, self.lo)), (min(y1, self.hi), y1)) if b > a]
            return [(hold(*rows), None)] * bool(rows) + [(hold((max(y0, self.lo) + self.up, min(y1, self.hi) + self.up)), self.by(ctm))]
        return [([], self.by(ctm))] if self.inside(y1) and self.inside((y0 + y1) / 2) else []      # รูปที่เริ่มเหนือแถบ (ข้างๆ ย่อหน้า พื้นหลัง): อยู่ที่เดิม ไม่หั่น

    def form(self, res, key: str, ctm, deep: int) -> int:
        """สำเนาของฟอร์มที่เลื่อนข้างในแล้ว (ฟอร์มเดิมอาจถูกวางหลายที่) หรือ 0 = ไม่ต้องแก้."""
        o = _M.pdf_dict_gets(_M.pdf_dict_gets(res, "XObject"), key); n = _M.pdf_to_num(o)
        self.count += 1
        if not n or deep > 40 or self.count > 2000:
            raise _Cannot
        nums = lambda k: tuple(_M.pdf_to_real(_M.pdf_array_get(_M.pdf_dict_gets(o, k), i)) for i in range(_M.pdf_array_len(_M.pdf_dict_gets(o, k))))
        mat, box = nums("Matrix"), nums("BBox")
        ctm = _mul(mat if len(mat) == 6 else _ONE, ctm)
        own = _M.pdf_dict_gets(o, "Resources"); own = own if _M.pdf_is_dict(own) else res
        got = self.run(self.doc.xref_stream(n) or b"", own, ctm, deep + 1)
        if not got:
            return 0
        doc = self.doc
        x = doc.get_new_xref(); doc.update_object(x, doc.xref_object(n)); doc.update_stream(x, got[0]); _name(doc, _obj(doc, x), own, got[1])
        if len(box) == 4:                                # กรอบตัดของฟอร์มตามเนื้อที่เลื่อน (ไม่หดเข้า: ข้างในตัดของตัวเองอยู่แล้ว)
            c = [_at(q, ctm) for q in ((box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3]))]
            back = _undo(ctm)
            q = [_at((a, b + d), back) for a, b in c for d in (0, self.up)]
            doc.xref_set_key(x, "BBox", "[%s]" % " ".join(format(v, ".5f") for v in (min(a for a, _ in q), min(b for _, b in q), max(a for a, _ in q), max(b for _, b in q))))
        return x


def _letters(page) -> list:
    """ตัวอักษรที่เห็นทุกตัว: (x, y, ตัวอักษร, ขนาด, แนวนอนไหม)."""
    with content_only(page):
        blocks = page.get_text("rawdict", flags=FLAGS_TEXT & ~pymupdf.TEXT_PRESERVE_IMAGES)["blocks"]
    return [(*c["origin"], c["c"], s["size"], abs(ln["dir"][1]) < 0.01) for b in blocks for ln in b.get("lines", ()) for s in ln["spans"] for c in s["chars"] if not c["c"].isspace()]


def _same(was: list, now: list, y0: float, y1: float, dy: float) -> bool:
    """ทุกตัวอยู่ครบ: ตัวในแถบเลื่อน dy พอดี ตัวนอกแถบอยู่ที่เดิม."""
    if len(was) != len(now):
        return False
    spots: dict = {}
    for x, y, c, *_ in now:
        spots.setdefault((c, round(x)), []).append((x, y))
    for x, y, c, size, flat in was:
        mid = y - 0.3 * size
        near = min(abs(mid - y0), abs(mid - y1)) < 0.05 * size
        ways = [y, y + dy] if near or not flat else [y + dy] if y0 <= mid <= y1 else [y]
        hit = next(((g, q) for k in (0, -1, 1) if (g := spots.get((c, round(x) + k))) for q in g if abs(q[0] - x) < 0.15 and any(abs(q[1] - w) < 0.15 for w in ways)), None)
        if hit is None:
            return False
        hit[0].remove(hit[1])
    return True


def shove(page: pymupdf.Page, y_from: float, y_to: float, dy: float, photo=None) -> bool:
    """เลื่อนทุกอย่างในแถบ y_from..y_to (พิกัดหน้า) ลง dy. photo = กรอบภาพสแกนที่ข้อความนี้อยู่ข้างใน. False = ทำไม่ได้ หน้าเหมือนเดิม."""
    import pikepdf
    doc, m = page.parent, page.transformation_matrix
    if page.rotation:
        return False
    flip = lambda r: tuple((pymupdf.Rect(r) * ~m).normalize())
    _x0, lo, _x1, hi = flip((0, y_from, 1, y_to))
    was, old = _letters(page), doc.xref_get_key(page.xref, "Contents")
    try:
        got = _Shove(doc, lo, hi, -dy, flip(photo) if photo else None).run(page.read_contents(), resources(page), _ONE)
    except (_Cannot, pikepdf.PdfError, ValueError, TypeError, IndexError, ArithmeticError):
        return False
    if not got:
        return not any(flat and y_from <= y - 0.3 * size <= y_to for _x, y, _c, size, flat in was)
    keep = resources(page)
    _name(doc, _M.pdf_lookup_page_obj(pymupdf._as_pdf_document(doc), page.number), keep, got[1])
    page.set_contents(heavy.new(doc, got[0]))
    if _same(was, _letters(page), y_from, y_to, dy):
        return True
    doc.xref_set_key(page.xref, "Contents", old[1])
    return False
