"""หยิบรูปออกจากหน้าพร้อมรูปทรงที่วาดทับมัน และหยิบรูปที่ซ้อนอยู่ในกลุ่มวัตถุ (Form XObject) ได้.

กล่องที่มีเงาใน Word/Excel/LibreOffice ส่งออกเป็นของสองอย่าง: 'รูป' ของเงาจางๆ กับพื้นและเส้นกรอบที่วาดทับทันที. ตาเห็นเป็นกล่องเดียว
แต่ในไฟล์มีแค่เงาที่เป็นรูป -> ลบ/ย้ายรูปแล้วกล่องอยู่ที่เดิม เหมือนกดแล้วไม่ทำงาน. ที่นี่ถือว่าเงากับกล่องเป็นชิ้นเดียวกัน.
หลายโปรแกรมยังห่อรูป (หรือทั้งหน้า) ไว้ใน Form XObject: ห่อรูปเดียว = หยิบทั้งห่อ, ห่อรวมกับของอื่น = คลี่ห่อออกก่อน."""
from __future__ import annotations

from dataclasses import dataclass, field

import pymupdf

from . import heavy
from .keepall import _M, _pdf, drop_images, inside_of, lean, listing, resources, sharers
from .layers import _KINDS, _names, layer, slim
from .pagetree import insert_pages

_PATH = {"m", "l", "c", "v", "y", "h", "re"}
_FILL = {"f", "F", "f*", "B", "B*", "b", "b*"}
_LINE = {"S", "s"}
_SAYS = {"Tj", "TJ", "'", '"'}
_UNIT = ((0, 0), (1, 0), (0, 1), (1, 1))
_COLOR = {"cs": "f", "sc": "f", "scn": "f", "g": "f", "rg": "f", "k": "f", "CS": "s", "SC": "s", "SCN": "s", "G": "s", "RG": "s", "K": "s"}
_STATE = {"w", "J", "j", "M", "d", "ri", "i", "gs", *_COLOR}


def _mul(a, b):
    return (a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3], a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3],
            a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5])


def _box(pts, ctm, tm) -> pymupdf.Rect:
    pts = [pymupdf.Point(x * ctm[0] + y * ctm[2] + ctm[4], x * ctm[1] + y * ctm[3] + ctm[5]) * tm for x, y in pts]
    return pymupdf.Rect(min(p.x for p in pts), min(p.y for p in pts), max(p.x for p in pts), max(p.y for p in pts))


def _points(a, o) -> list:
    v = [float(x) for x in a]
    return [(v[0], v[1]), (v[0] + v[2], v[1]), (v[0], v[1] + v[3]), (v[0] + v[2], v[1] + v[3])] if o == "re" else list(zip(v[0::2], v[1::2]))


def _within(r, box, pad: float) -> bool:                # Rect.contains() ตอบว่าไม่ใช่ กับเส้นตรงที่กรอบกว้าง 0
    return r.x0 >= box.x0 - pad and r.y0 >= box.y0 - pad and r.x1 <= box.x1 + pad and r.y1 <= box.y1 + pad


class _Broken(Exception):
    """เนื้อหน้าเสีย อ่านเป็นคำสั่งไม่ได้."""


def _read(data: bytes) -> tuple[list, object]:
    """[(คำสั่งทั้งก้อน, ชื่อคำสั่ง)] และเจ้าของ (ต้องอยู่จนเขียนเสร็จ ไม่งั้นรูปในบรรทัดถูกเก็บกวาดก่อน). ค่าของคำสั่ง = ก้อน[0]:
    แกะเฉพาะตอนใช้ หน้าที่มีแสนเส้นจึงไม่ช้า."""
    import pikepdf
    pdf = pikepdf.new()
    try:
        return [(q, str(q[1])) for q in pikepdf.parse_content_stream(pikepdf.Stream(pdf, data))], pdf
    except Exception as e:
        raise _Broken from e


def _op(o: str, *args) -> tuple:
    import pikepdf
    return (list(args), pikepdf.Operator(o)), o


def _pack(ops: list) -> bytes:
    import pikepdf
    return pikepdf.unparse_content_stream([q for q, _o in ops])


def _kind(o) -> str:
    return _M.pdf_to_name(_M.pdf_dict_gets(o, "Subtype"))


def _soft(res, name: str) -> bool:
    return _dim(_M.pdf_dict_gets(_M.pdf_dict_gets(res, "ExtGState"), name))


def _dim(o) -> bool:
    """สถานะนี้ทำให้ของที่วาดจาง/มีหน้ากาก (เงาใช้แบบนี้)."""
    ca = _M.pdf_dict_gets(o, "ca")
    return _M.pdf_is_dict(_M.pdf_dict_gets(o, "SMask")) or bool(ca.m_internal and _M.pdf_to_real(ca) < 1)


def _pictured(doc, form, seen: set) -> bool:
    """ในห่อนี้มีรูปไหม (ไม่มี = ไม่ต้องอ่านเนื้อ: บางไฟล์ห่อทุกคำ)."""
    num = _M.pdf_to_num(form)
    if num in seen:
        return False
    seen.add(num); res = _M.pdf_dict_gets(form, "Resources")
    if not _M.pdf_is_dict(res):                          # ห่อแบบเก่ายืมทะเบียนของหน้า: อ่านดูเลย
        return True
    return any(_kind(o) == "Image" or _kind(o) == "Form" and _pictured(doc, o, seen) for _n, o in _names(_M.pdf_dict_gets(res, "XObject"))) or b"ID" in (doc.xref_stream(num) or b"")


class _Want:
    """กรอบของรูปที่ตามหา: เจอแล้วขีดออกทีละชิ้น."""

    def __init__(self, parts, tol: float):
        self.left, self.tol = [pymupdf.Rect(r) for r in parts], tol

    def hit(self, bb) -> bool:
        err, k = min(((max(abs(t.x0 - bb.x0), abs(t.y0 - bb.y0), abs(t.x1 - bb.x1), abs(t.y1 - bb.y1)), k) for k, t in enumerate(self.left)), default=(9e9, None))
        if err < self.tol:
            del self.left[k]
            return True
        return False


def _inside(doc, form, above, ctm, tm, want: _Want, deep: int = 0) -> tuple[bool, bool, bool]:
    """(มีรูปที่ตามหา, มีของอื่นด้วย, รูปจาง/มีหน้ากาก) ในห่อนี้."""
    if deep > 20 or not _pictured(doc, form, set()):
        return False, True, False
    res = _M.pdf_dict_gets(form, "Resources"); res = res if _M.pdf_is_dict(res) else above
    m = _M.pdf_dict_gets(form, "Matrix")
    ctm = _mul(tuple(_M.pdf_to_real(_M.pdf_array_get(m, i)) for i in range(6)), ctm) if _M.pdf_array_len(m) == 6 else ctm
    got = other = soft = False; stack = []; ops, _keep = _read(doc.xref_stream(_M.pdf_to_num(form)) or b""); xo = _M.pdf_dict_gets(res, "XObject")
    for q, o in ops:
        if o == "q":
            stack.append(ctm)
        elif o == "Q" and stack:
            ctm = stack.pop()
        elif o == "cm":
            ctm = _mul(tuple(float(x) for x in q[0]), ctm)
        elif o == "gs":
            soft = soft or _soft(res, str(q[0][0])[1:])
        elif o in _FILL or o in _LINE or o in _SAYS or o == "sh":
            other = True
        elif o == "INLINE IMAGE" or o == "Do":
            it = None if o != "Do" else _M.pdf_dict_gets(xo, str(q[0][0])[1:])
            if it is not None and _kind(it) == "Form":
                g, x, s = _inside(doc, it, res, ctm, tm, want, deep + 1)
                got, other, soft = got or g, other or x, soft or s
            elif want.hit(_box(_UNIT, ctm, tm)):
                got = True; soft = soft or it is not None and bool(_M.pdf_dict_gets(it, "SMask").m_internal)
            else:
                other = True
        if got and other:
            break
    return got, other, soft


@dataclass
class _Found:
    ops: list
    keep: object                                       # เจ้าของของ ops
    pics: set = field(default_factory=set)             # ตำแหน่งคำสั่งวาดรูป (หรือวาดห่อที่มีแต่รูปนี้)
    shape: list = field(default_factory=list)          # รูปทรงที่วาดทับ: [(คำสั่งแรกของเส้นทาง, คำสั่งระบาย)]
    wrapped: bool = False
    mixed: int = -1                                    # รูปอยู่ในห่อเดียวกับของอื่น: ตำแหน่งที่วาดห่อ
    faint: bool = False                                # ตรงที่วาดห่อนั้น สถานะจาง/มีหน้ากาก


def _find(page, parts, tol: float, whole: bool) -> _Found:
    doc, res, tm = page.parent, resources(page), page.transformation_matrix
    f = _Found(*_read(page.read_contents())); want = _Want(parts, tol); xo = _M.pdf_dict_gets(res, "XObject")
    ctm, faint, stack, at = (1, 0, 0, 1, 0, 0), False, [], None
    for i, (q, o) in enumerate(f.ops):
        if o == "q":
            stack.append((ctm, faint))
        elif o == "Q" and stack:
            ctm, faint = stack.pop()
        elif o == "cm":
            ctm = _mul(tuple(float(x) for x in q[0]), ctm)
        elif o == "gs":
            faint = faint or _soft(res, str(q[0][0])[1:])
        elif o == "INLINE IMAGE" or o == "Do":
            it, soft = None if o != "Do" else _M.pdf_dict_gets(xo, str(q[0][0])[1:]), faint
            if it is not None and _kind(it) == "Form":
                got, other, s = _inside(doc, it, res, ctm, tm, want)
                if not got:
                    continue
                if other:
                    f.mixed, f.faint = i, faint
                    return f
                f.wrapped, soft = True, soft or s
            elif want.hit(_box(_UNIT, ctm, tm)):
                soft = soft or it is not None and (bool(_M.pdf_dict_gets(it, "SMask").m_internal) or _blank(doc, it))
            else:
                continue
            f.pics.add(i); at = i, ctm, list(stack), soft
            if not want.left:
                break
    if whole and at and not want.left:
        area = pymupdf.Rect(parts[0])
        for r in parts[1:]:
            area |= r
        f.shape = _shape(f.ops, *at, tm, area)
    return f


def _blank(doc, image) -> bool:
    """รูปเปล่าสีเดียวทั้งรูป: ที่ตาเห็นคือเส้นที่วาดทับ ไม่ใช่รูป."""
    if _M.pdf_to_int(_M.pdf_dict_gets(image, "Width")) * _M.pdf_to_int(_M.pdf_dict_gets(image, "Height")) > 4_000_000:
        return False
    try:
        return pymupdf.Pixmap(doc, _M.pdf_to_num(image)).is_unicolor
    except Exception:
        return False


def _shape(ops: list, i: int, ctm, stack: list, soft: bool, tm, area) -> list:
    """รูปทรงที่วาดทับรูปทันทีและอยู่ในกรอบของรูป (พื้นทึบ แล้วตามด้วยเส้นกรอบ/ไล่สี). เจอของอื่นคั่น = จบ.
    มีแต่เส้นกรอบ ไม่มีพื้น: นับเฉพาะรูปที่เป็นเงาหรือรูปเปล่า ไม่งั้นลบโลโก้ในช่องตารางแล้วเส้นตารางหาย."""
    stack = [(m, None) for m, _s in stack]; cover = clip = None; cut = False; first = None; pts: list = []; out = []
    for j in range(i + 1, len(ops)):
        q, o = ops[j]
        if o == "q":
            stack.append((ctm, clip))
        elif o == "Q" and stack:
            ctm, clip = stack.pop()
        elif o == "cm":
            ctm = _mul(tuple(float(x) for x in q[0]), ctm)
        elif o in _PATH:
            first = j if first is None else first; pts += [(x, y, ctm) for x, y in _points(q[0], o)]
        elif o in ("W", "W*"):
            cut = True
        elif o in _FILL or o in _LINE or o in ("n", "sh"):
            r = _box([p[:2] for p in pts], ctm, tm) if pts else None
            if o == "sh":
                r = clip
            elif cut and r is not None:
                clip = r if clip is None else clip & r
            if o != "n":
                if r is None:
                    break
                if cover is None:
                    share = r.width * r.height / max(area.width * area.height, 1e-6)
                    edge = max(r.x0 - area.x0, r.y0 - area.y0, area.x1 - r.x1, area.y1 - r.y1)
                    if not _within(r, area, 1.5) or not (share >= (0.5 if soft else 0.7) or soft and share >= 0.2 and edge <= 15) or o in _LINE and not soft:
                        break
                    cover = r
                elif not _within(r, cover, 2):
                    break
                out.append((j if first is None else first, j))
            first, pts, cut = None, [], False
        elif o in _SAYS or o in ("Do", "INLINE IMAGE"):
            break
    return out


# ---------------------------------------------------------------- เนื้อหน้าสองส่วน: ของชิ้นนี้ / ที่เหลือ
def _rest(ops: list, pics: set, shape: list) -> list:
    out, at = [], 0
    for a, z in shape:
        out += [q for k, q in enumerate(ops[at:a], at) if k not in pics]
        if any(o in ("W", "W*") for _q, o in ops[a:z]):      # เส้นทางเดียวกันใช้ตัดขอบของชิ้นต่อไปด้วย
            out += ops[a:z] + [_op("n")]
        at = z + 1
    return out + [q for k, q in enumerate(ops[at:], at) if k not in pics]


def _just(ops: list, pics: set, shape: list) -> list:
    """แค่ของชิ้นนี้ กับสถานะ (พิกัด สี กรอบตัด ความจาง) ที่มันใช้. ของอื่นทั้งหน้าไม่ติดไป."""
    out: list = [None]; marks, seen = [], [{}]           # seen: สถานะล่าสุดที่ยังไม่มีอะไรใช้ -> ค่าใหม่มาแทน ทิ้งค่าเก่าได้
    paint = pics | {z for _a, z in shape}; end = max(paint); path: list = []; cut = False; live = [False]

    def used():
        for k in range(len(live)):
            live[k] = True; seen[k] = {}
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
            if k in paint:
                out += path + [q]; used()
            elif cut:
                out += path + [_op("n")]; seen[-1] = {}
            path, cut = [], False
        elif k in paint:
            out.append(q); used()
        elif o == "cm":
            out.append(q)
        elif o in _STATE and o != "gs":
            slot = _COLOR.get(o, o); old = seen[-1]
            if o not in ("sc", "scn", "SC", "SCN"):      # ค่านี้ต้องใช้คู่กับ cs/CS ที่ตั้งไว้ก่อน
                for n in old.pop(slot, []):
                    out[n] = None
            old.setdefault(slot, []).append(len(out)); out.append(q)
        elif o == "gs":
            out.append(q); seen[-1] = {}
    return [q for q in out if q is not None] + [_op("Q")] * len(marks)


# ---------------------------------------------------------------- คลี่ห่อ
def _unfold(page, f: _Found) -> bool:
    """วาดของในห่อลงบนหน้าตรงๆ แทนห่อ (หน้าตาเดิม) -> รูปข้างในเป็นของหน้า จัดการได้เหมือนรูปทั่วไป. ห่ออื่นที่ใช้ร่วมกันไม่ถูกแตะ."""
    import pikepdf
    doc, pdf = page.parent, _pdf(page.parent); name = str(f.ops[f.mixed][0][0][0])[1:]
    res = resources(page); form = _M.pdf_dict_gets(_M.pdf_dict_gets(res, "XObject"), name); keys = {k for k, _v in _names(form)}
    if keys & {"OC", "Ref"} or "Group" in keys and f.faint:          # เลเยอร์ที่ปิดได้ / จางทั้งกลุ่มพร้อมกัน: คลี่แล้วหน้าตาเปลี่ยน
        return False
    own = _M.pdf_dict_gets(form, "Resources"); new_res = _M.pdf_copy_dict(res); parts, named = {}, {}

    def lend(kind: str, n: str) -> str:
        if (kind, n) in named:
            return named[kind, n]
        it = _M.pdf_dict_gets(_M.pdf_dict_gets(own, kind), n)
        if not it.m_internal:
            return n
        if kind not in parts:
            old = _M.pdf_dict_gets(res, kind); parts[kind] = _M.pdf_copy_dict(old) if _M.pdf_is_dict(old) else _M.pdf_new_dict(pdf, 2)
        free, k = n, 1
        while (have := _M.pdf_dict_gets(parts[kind], free)).m_internal and _M.pdf_objcmp(have, it):
            k += 1; free = f"{n}x{k}"
        _M.pdf_dict_puts(parts[kind], free, it); named[kind, n] = free
        return free
    nums = lambda key: [_M.pdf_to_real(_M.pdf_array_get(_M.pdf_dict_gets(form, key), i)) for i in range(_M.pdf_array_len(_M.pdf_dict_gets(form, key)))]
    body, _keep = _read(doc.xref_stream(_M.pdf_to_num(form)) or b""); box = nums("BBox")
    new = [_op("q")] + ([_op("cm", *m)] if len(m := nums("Matrix")) == 6 else [])
    if len(box) == 4:
        new += [_op("re", box[0], box[1], box[2] - box[0], box[3] - box[1]), _op("W"), _op("n")]
    deep = 0
    for q, o in body:
        deep += (o == "q") - (o == "Q")
        if deep < 0:                                     # Q เกินในห่อ ไม่มีผลกับข้างนอก
            deep = 0; continue
        kind = _KINDS.get(o)
        if kind and _M.pdf_is_dict(own) and (a := list(q[0])):
            at = 0 if o in ("Tf", "Do", "gs", "cs", "CS", "sh") else len(a) - 1
            if isinstance(a[at], pikepdf.Name):
                a[at] = pikepdf.Name("/" + lend(kind[1:], str(a[at])[1:])); q = _op(o, *a)[0]
        new.append((q, o))
    new += [_op("Q")] * (deep + 1)
    page.set_contents(heavy.new(doc, _pack(f.ops[:f.mixed] + new + f.ops[f.mixed + 1:])))
    for kind, part in parts.items():
        _M.pdf_dict_puts(new_res, kind, part)
    _M.pdf_dict_puts(_M.pdf_lookup_page_obj(pdf, page.number), "Resources", new_res)
    if not any(o == "Do" and str(q[0][0])[1:] == name for k, (q, o) in enumerate(f.ops) if k != f.mixed) and ("XObject", name) not in named:
        drop_images(page, {name})
    return True


# ---------------------------------------------------------------- หยิบออก / วางกลับ
@dataclass
class Taken:
    count: int = 0                                     # รูปที่เอาออกได้ (คำสั่ง)
    top: pymupdf.Document | None = None                # ของที่หยิบมา หน้าตาเดิม ไว้วางใหม่ (ไม่มี = รูปธรรมดา)


def take(page, parts: list, tol: float = 0.05, whole: bool = True, lift: str = "") -> Taken:
    """เอารูปที่กรอบตรงกับ parts ออกจากหน้า สิ่งอื่นไม่ถูกแตะ. whole = รวมรูปทรงที่วาดทับรูป (กล่องที่มีเงา).
    lift "all" = คืนทั้งชิ้นไว้วางใหม่ (เฉพาะรูปที่มีรูปทรงหรืออยู่ในห่อ), "shape" = คืนแต่รูปทรง."""
    if not parts:
        return Taken()
    try:
        look = None
        for _ in range(12):
            f = _find(page, parts, tol, whole)
            if f.mixed < 0:
                break
            look = look or _look(page)
            if not _unfold(page, f):
                return Taken()
        else:
            return Taken()
    except _Broken:
        return Taken()
    if not f.pics or look and sum(abs(p - q) > 40 for p, q in zip(look, _look(page))) > len(look) * 0.002:      # ดูของจริง: คลี่แล้วหน้าตาเปลี่ยน = ไม่ทำ
        return Taken()
    pics = f.pics if lift != "shape" else set()
    top = slim(layer(page, _pack(_just(f.ops, pics, f.shape)))) if lift and (f.shape or f.wrapped and pics) else None
    doc, names = page.parent, {str(q[0][0])[1:] for q, o in (f.ops[i] for i in f.pics) if o == "Do"}
    rest = _rest(f.ops, f.pics, f.shape)
    page.set_contents(heavy.new(doc, _pack(rest)))
    names -= {str(q[0][0])[1:] for q, o in rest if o == "Do"}
    forsake(page, names)
    return Taken(len(f.pics), top)


def forsake(page, names: set) -> None:
    """รูป/ห่อที่หน้านี้ไม่ได้วาดแล้วต้องไม่ค้างในไฟล์: หน้าอื่นและห่ออื่นอาจใช้ทะเบียนชุดเดียวกัน (LibreOffice ใช้ชุดเดียวทั้งไฟล์) และยังชี้มา."""
    if not names:
        return
    doc = page.parent; xo = _M.pdf_dict_gets(resources(page), "XObject"); gone = set().union(*(inside_of(_M.pdf_dict_gets(xo, n)) for n in names))
    others = sharers(doc, [page.number]); drop_images(page, names)
    for x in [*others, *listing(doc, [page.xref, *others], gone)]:
        lean(doc, x)


def _look(page) -> bytes:
    """ภาพของหน้าตามเนื้อในไฟล์ตอนนี้ (หน้าที่เปิดอยู่ยังจำเนื้อเดิม)."""
    tmp = pymupdf.open(); insert_pages(tmp, page.parent, from_page=page.number, to_page=page.number, annots=False, widgets=False)
    return tmp[0].get_pixmap(dpi=36, alpha=False, annots=False).samples


def put(page, top: pymupdf.Document, src: pymupdf.Rect, dst: pymupdf.Rect) -> None:
    """วางของที่ take() หยิบมา: กรอบ src ไปอยู่ที่ dst (ยังเป็นเส้นคมเหมือนเดิม)."""
    box = (pymupdf.Rect(src) + (-2, -2, 2, 2)) & top[0].rect
    page.show_pdf_page(box * pymupdf.Rect(src).torect(dst), top, 0, clip=box, overlay=True, keep_proportion=False)
