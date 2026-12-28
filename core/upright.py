"""หน้าที่หมุนไว้ (/Rotate) -> ตรงจริง โดยหน้าตาบนจอเหมือนเดิมทุกจุด.

เครื่องมือวาง/แก้ทำงานในพิกัดก่อนหมุน: บนหน้าที่หมุน กล่องข้อความ รูป ลายเซ็นจึงออกมาตะแคงหรือลงผิดที่
และข้อความที่ตาเห็นว่าตรงกลับเป็นข้อความแนวตั้ง แก้ไม่ได้ -> ปรับหน้าให้ตรงก่อน แล้วทุกเครื่องมือใช้ได้เหมือนหน้าปกติ.
ไม่ใช้ Page.remove_rotation(): ทิ้งกรอบครอบตัด (CropBox) วาดช่องฟอร์มใหม่จนฟอนต์ไทยหาย และลวดลายพื้น (Pattern) เลื่อน."""
from __future__ import annotations

from types import SimpleNamespace

import pymupdf

from .i18n import tr
from .pagetree import _ANNOTS, _M, insert_pages

_TURN = {90: (0, -1, 1, 0), 180: (-1, 0, 0, -1), 270: (0, 1, -1, 0)}        # หมุนตามเข็ม
_POINTS = ("QuadPoints", "Vertices", "L", "CL")
_ALIKE = 24                                  # ความเข้มเฉลี่ยของช่อง 8x8 พิกเซลต่างกันได้ไม่เกินนี้ (จาก 255): ปรับถูก ≤ 6, ของเล็กสุดหาย/เลื่อน ≥ 70


def upright(page: pymupdf.Page, check: bool = True) -> pymupdf.Matrix:
    """ปรับหน้าให้ตรง (Rotate = 0). คืนเมทริกซ์ พิกัดหน้าเดิมก่อนหมุน -> พิกัดใหม่.
    ภาพไม่เหมือนเดิม = คืนหน้าเดิมแล้วแจ้ง ValueError (check=False: สำเนาที่ใช้คำนวณเท่านั้น)."""
    rot = page.rotation % 360
    if rot not in _TURN:
        return pymupdf.Matrix(1, 1)
    doc, back, was = page.parent, pymupdf.Matrix(page.rotation_matrix), _look(page) if check else None
    pdf, pg = pymupdf._as_pdf_document(doc), pymupdf._as_pdf_page(page)
    annots = _M.pdf_dict_get(pg.obj(), _ANNOTS)
    nums = [page.xref] + [n for n in [_M.pdf_to_num(annots)] + [_M.pdf_to_num(_M.pdf_array_get(annots, i))
                                                                for i in range(_M.pdf_array_len(annots))] if n]
    old = {n: _M.pdf_deep_copy_obj(_M.pdf_resolve_indirect(_M.pdf_new_indirect(pdf, n, 0))) for n in dict.fromkeys(nums)}
    try:
        _turn(doc, page, rot)
        if not check or _differ(was, _look(doc[page.number])) <= _ALIKE:
            return back
        raise ValueError(tr("ปรับหน้าให้ตรงแล้วภาพไม่เหมือนเดิม"))
    except Exception:
        for n, o in old.items():
            _M.pdf_update_object(pdf, n, o)
        _M.pdf_sync_page(pg)
        raise


def seen(page: pymupdf.Page) -> pymupdf.Page:
    """หน้าตามที่ตาเห็น: หน้าปกติ = ตัวมันเอง, หน้าที่หมุนไว้ = สำเนาที่ปรับตรงแล้ว (ใช้อ่าน/เรนเดอร์เท่านั้น)."""
    if not page.rotation % 360:
        return page
    tmp = pymupdf.open(); insert_pages(tmp, page.parent, from_page=page.number, to_page=page.number)
    upright(tmp[0], check=False)
    out = tmp[0]
    out._keep = tmp                    # หน้าอยู่ได้เท่าที่เอกสารสำเนายังเปิด
    return out


def upright_paras(doc: pymupdf.Document, index: int, flat=None, rules=None) -> list:
    """กรอบข้อความตามที่ตาเห็นบนหน้าที่หมุนไว้ โดยยังไม่แตะหน้าจริง (คลิกแก้แล้วจึงปรับหน้า).
    ใช้ชี้ วาดกรอบ และคัดลอกข้อความเท่านั้น; พิกัดก่อนหมุนเหมือนของอื่นบนหน้า. flat, rules = หน้าที่ปรับตรงแล้วกับเส้นบนหน้านั้น (ถ้ามีแล้ว)."""
    from .textedit import paragraphs_on_page
    back = doc[index].derotation_matrix
    old = lambda r: (pymupdf.Rect(r) * back).normalize()
    return [SimpleNamespace(bbox=old(pa.bbox), frame=old(pa.bbox), kept=None, text=pa.text, real=pa,          # real = ย่อหน้าบนหน้าที่ตรงแล้ว
                            lines=[SimpleNamespace(bbox=old(ln.bbox), ink=old(ln.ink), size=ln.size, lead="", text=ln.text, xs=[], ocr=ln.ocr) for ln in pa.lines])
            for pa in paragraphs_on_page(flat or seen(doc[index]), rules)]


def leaning_text(page: pymupdf.Page, pt) -> bool:
    """จุดนี้มีข้อความที่ตาเห็นว่าตะแคงหรือกลับหัว (แก้ได้เมื่อหมุนหน้าให้อ่านตรงแล้ว)."""
    m = page.rotation_matrix
    spin = pymupdf.Matrix(m.a, m.b, m.c, m.d, 0, 0)
    return any(pymupdf.Rect(ln["bbox"]).contains(pt) and (abs((d := pymupdf.Point(ln["dir"]) * spin).y) > 0.95 or d.x < -0.95)
               for b in page.get_text("dict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE)["blocks"] for ln in b.get("lines", ()))


def _look(page) -> pymupdf.Pixmap:
    """ภาพย่อ 1 พิกเซล = ค่าเฉลี่ย 8x8: ขอบตัวอักษรที่จัดลงพิกเซลใหม่ไม่ต่าง แต่ของหาย/เลื่อนเห็นชัด."""
    k = min(80 / 72, 1100 / max(page.rect.width, page.rect.height, 1))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(k, k), alpha=False)
    pix.shrink(3)
    return pix


def _differ(a: pymupdf.Pixmap, b: pymupdf.Pixmap) -> int:
    """จุดที่ต่างกันมากที่สุด (0-255)."""
    if abs(a.width - b.width) > 1 or abs(a.height - b.height) > 1:
        return 255
    x, y, w = a.samples, b.samples, 3 * min(a.width, b.width)
    return max((abs(p - q) for r in range(min(a.height, b.height))
                for p, q in zip(x[r * a.stride:r * a.stride + w], y[r * b.stride:r * b.stride + w])), default=0)


def _nums(a) -> list[float]:
    return [_M.pdf_to_real(_M.pdf_array_get(a, i)) for i in range(_M.pdf_array_len(a))]


def _turn(doc: pymupdf.Document, page: pymupdf.Page, rot: int) -> None:
    pdf, pg = pymupdf._as_pdf_document(doc), pymupdf._as_pdf_page(page)
    obj = pg.obj()
    media = _nums(_M.pdf_dict_gets_inheritable(obj, "MediaBox")) or [0, 0, 612, 792]
    a, b, c, d = _TURN[rot]
    spin = pymupdf.Matrix(a, b, c, d, 0, 0)
    r0 = (pymupdf.Rect(media).normalize() * spin).normalize()
    m = pymupdf.Matrix(a, b, c, d, -r0.x0, -r0.y0)             # พิกัดใน PDF เดิม -> ใหม่ (มุมกระดาษล่างซ้าย = 0, 0)

    def arr(vals):
        out = _M.pdf_new_array(pdf, len(vals))
        for v in vals:
            _M.pdf_array_push_real(out, v)
        return out

    def move(v):
        return arr([q for i in range(0, len(v) - 1, 2) for q in tuple(pymupdf.Point(v[i], v[i + 1]) * m)])

    def box(v):
        r = (pymupdf.Rect(v).normalize() * m).normalize()
        return arr([r.x0, r.y0, r.x1, r.y1])
    copies: dict[int, int] = {}

    def copy(o, by):                  # สำเนาที่หมุนแล้ว: ตัวเดิมอาจใช้ร่วมกับหน้าอื่น/ช่องอื่น
        num = _M.pdf_to_num(o)
        if not num:
            return o
        if num not in copies:
            copies[num] = x = doc.get_new_xref()
            doc.update_object(x, "<<>>"); doc.xref_copy(num, x)
            new = pymupdf.Matrix(*(_nums(_M.pdf_dict_gets(o, "Matrix")) or (1, 0, 0, 1, 0, 0))) * by
            doc.xref_set_key(x, "Matrix", "[" + " ".join(f"{v:.6f}" for v in new) + "]")
        return _M.pdf_new_indirect(pdf, copies[num], 0)

    # ---- เนื้อหน้า
    body = _M.pdf_dict_gets(obj, "Contents")
    if _M.pdf_is_array(body):          # รายการเนื้อหาอาจใช้ร่วมกับหน้าอื่น: ของหน้านี้แยกต่างหาก
        _M.pdf_dict_puts(obj, "Contents", _M.pdf_copy_array(body))
    if not page.is_wrapped:
        page.wrap_contents()
    pymupdf.TOOLS._insert_contents(page, ("q " + " ".join(f"{v:.4f}" for v in m) + " cm\n").encode(), False)
    pymupdf.TOOLS._insert_contents(page, b"\nQ\n", True)
    res = _M.pdf_dict_get_inheritable(obj, _M.PDF_ENUM_NAME_Resources)
    pats = _M.pdf_dict_gets(res, "Pattern")
    if _M.pdf_dict_len(pats):          # ลวดลาย/ไล่สี ยึดพิกัดกระดาษ ไม่ตามคำสั่งหมุนเนื้อหา
        mine, new = _M.pdf_copy_dict(res), _M.pdf_new_dict(pdf, _M.pdf_dict_len(pats))
        for i in range(_M.pdf_dict_len(pats)):
            _M.pdf_dict_put(new, _M.pdf_dict_get_key(pats, i), copy(_M.pdf_dict_get_val(pats, i), m))
        _M.pdf_dict_puts(mine, "Pattern", new)
        _M.pdf_dict_puts(obj, "Resources", mine)
    for key in ("CropBox", "BleedBox", "TrimBox", "ArtBox"):
        v = _nums(_M.pdf_dict_gets_inheritable(obj, key) if key == "CropBox" else _M.pdf_dict_gets(obj, key))
        if len(v) == 4:
            _M.pdf_dict_puts(obj, key, box(v))
    _M.pdf_dict_puts(obj, "MediaBox", box(media))
    _M.pdf_dict_puts(obj, "Rotate", _M.pdf_new_int(0))
    _M.pdf_dict_dels(obj, "Thumb")

    # ---- คอมเมนต์ ลิงก์ ช่องฟอร์ม
    annots = _M.pdf_dict_get(obj, _ANNOTS)
    for i in range(_M.pdf_array_len(annots)):
        o = _M.pdf_array_get(annots, i)
        rect, kind = _nums(_M.pdf_dict_gets(o, "Rect")), _M.pdf_to_name(_M.pdf_dict_gets(o, "Subtype"))
        if len(rect) != 4:
            continue
        for key in _POINTS:
            v = _nums(_M.pdf_dict_gets(o, key))
            if v:
                _M.pdf_dict_puts(o, key, move(v))
        ink = _M.pdf_dict_gets(o, "InkList")
        if _M.pdf_array_len(ink):
            new = _M.pdf_new_array(pdf, _M.pdf_array_len(ink))
            for k in range(_M.pdf_array_len(ink)):
                _M.pdf_array_push(new, move(_nums(_M.pdf_array_get(ink, k))))
            _M.pdf_dict_puts(o, "InkList", new)
        if _M.pdf_to_int(_M.pdf_dict_gets(o, "F")) & 16:       # NoRotate (โน้ต): ไอคอนตั้งตรงเสมอ หมุนรอบมุมซ้ายบน
            r = pymupdf.Rect(rect).normalize(); at = pymupdf.Point(r.x0, r.y1) * m
            _M.pdf_dict_puts(o, "Rect", arr([at.x, at.y - r.height, at.x + r.width, at.y]))
            continue
        _M.pdf_dict_puts(o, "Rect", box(rect))
        rd = _nums(_M.pdf_dict_gets(o, "RD"))
        if len(rd) == 4:               # ระยะขอบ ซ้าย-ล่าง-ขวา-บน หมุนตามกรอบ
            k = rot // 90
            _M.pdf_dict_puts(o, "RD", arr(rd[k:] + rd[:k]))
        # ทิศของข้อความข้างใน (วาดใหม่ทีหลังต้องได้ทิศเดิม): ช่องฟอร์ม = MK/R, กล่องข้อความ = Rotate
        if kind == "Widget":
            mk = _M.pdf_dict_gets(o, "MK")
            mk = _M.pdf_copy_dict(mk) if _M.pdf_dict_len(mk) else _M.pdf_new_dict(pdf, 1)
            _M.pdf_dict_puts(mk, "R", _M.pdf_new_int((_M.pdf_to_int(_M.pdf_dict_gets(mk, "R")) - rot) % 360))
            _M.pdf_dict_puts(o, "MK", mk)
        elif kind == "FreeText":
            _M.pdf_dict_puts(o, "Rotate", _M.pdf_new_int((_M.pdf_to_int(_M.pdf_dict_gets(o, "Rotate")) - rot) % 360))
        ap = _M.pdf_dict_gets(o, "AP")
        if not _M.pdf_dict_len(ap):
            continue
        new = _M.pdf_new_dict(pdf, 3)
        for k in range(_M.pdf_dict_len(ap)):
            v = _M.pdf_dict_get_val(ap, k)
            if not _M.pdf_is_stream(v) and _M.pdf_dict_len(v):       # ช่องติ๊ก: ภาพแยกตามสถานะ
                states = _M.pdf_new_dict(pdf, _M.pdf_dict_len(v))
                for n in range(_M.pdf_dict_len(v)):
                    _M.pdf_dict_put(states, _M.pdf_dict_get_key(v, n), copy(_M.pdf_dict_get_val(v, n), spin))
                v = states
            else:
                v = copy(v, spin)
            _M.pdf_dict_put(new, _M.pdf_dict_get_key(ap, k), v)
        _M.pdf_dict_puts(o, "AP", new)
    _M.pdf_sync_page(pg)
