"""ผังหน้า (page tree) ของ PDF: ซ่อมให้ลบ/แทรกหน้าได้ถูก และลบหน้าแบบตรวจผลทุกครั้ง.

ไฟล์จากโปรแกรมรวม PDF บางตัว โหนดกลางของผังหน้าไม่มี /Parent หรือชี้ไปรากเก่า — เปิดดูได้ปกติ
แต่ MuPDF ลบ/แทรกหน้าแล้วจำนวนหน้าที่รากไม่เปลี่ยน: หน้าหายไปจากไฟล์ แต่แถบหน้าโหลดไม่ได้จึงค้างของเดิม.
"""
from __future__ import annotations

import io
import re
from contextlib import contextmanager

import pymupdf

_REF = re.compile(r"(\d+)\s+\d+\s+R")


def _ref(doc, x: int, key: str) -> int:
    kind, v = doc.xref_get_key(x, key)
    m = _REF.fullmatch(v.strip()) if kind == "xref" else None
    return int(m.group(1)) if m else 0


def _kids(doc, x: int) -> list[int] | None:
    """เลขวัตถุของลูกทุกตัว; None = ไม่ใช่โหนดกลาง (เป็นหน้า)."""
    kind, v = doc.xref_get_key(x, "Kids")
    if kind == "xref":
        v = doc.xref_object(int(_REF.match(v).group(1)))
    elif kind != "array":
        return None
    return [int(n) for n in _REF.findall(v)]


def fix_tree(doc: pymupdf.Document) -> int:
    """ซ่อม /Parent และ /Count ของโหนดกลางให้ตรงกับผังจริง. คืนจำนวนจุดที่ซ่อม (0 = ปกติ)."""
    if not doc.is_pdf or doc.needs_pass:
        return 0
    root = _ref(doc, doc.pdf_catalog(), "Pages")
    if not root:
        return 0
    seen, todo = set(), []            # todo = [(โหนด, แม่, จำนวนหน้าในโหนด)]

    def walk(x, parent):
        if x in seen:
            raise ValueError("loop")
        seen.add(x)
        kids = _kids(doc, x)
        if kids is None:
            return 1
        at = len(todo); todo.append(None)
        n = sum(walk(k, x) for k in kids)
        todo[at] = (x, parent, n)
        return n
    try:
        if walk(root, 0) != doc.page_count:
            return 0                  # ผังเสียแบบอื่น: ไม่เดา ปล่อยให้ remove_pages() ตรวจผลและใช้วิธีสำรอง
    except (ValueError, RecursionError):
        return 0
    fixed = 0
    for x, parent, n in todo:
        if parent and _ref(doc, x, "Parent") != parent:
            doc.xref_set_key(x, "Parent", f"{parent} 0 R"); fixed += 1
        if doc.xref_get_key(x, "Count")[1] != str(n):
            doc.xref_set_key(x, "Count", str(n)); fixed += 1
    return fixed


def _acro(doc) -> tuple[int, str]:
    """(วัตถุ, คำนำหน้าคีย์) ของ /AcroForm; (0, "") = ไม่มี."""
    cat = doc.pdf_catalog()
    x = _ref(doc, cat, "AcroForm")
    return (x, "") if x else (cat, "AcroForm/") if doc.xref_get_key(cat, "AcroForm")[0] == "dict" else (0, "")


def fix_fields(doc: pymupdf.Document) -> int:
    """ช่องฟอร์มที่อยู่บนหน้าแต่ไม่อยู่ในรายชื่อ /AcroForm/Fields: ใส่คืน (ไม่งั้นคัดลอก/รวมหน้าแล้วช่องหาย
    และโปรแกรมอื่นไม่เห็นเป็นฟอร์ม). คืนจำนวนที่ใส่เพิ่ม."""
    if not doc.is_pdf or doc.needs_pass:
        return 0
    tops = {}
    for page in doc:
        for x, kind, _ in page.annot_xrefs():
            if kind != pymupdf.PDF_ANNOT_WIDGET:
                continue
            seen = set()
            while x not in seen:
                seen.add(x)
                up = _ref(doc, x, "Parent")
                if not up or doc.xref_get_key(up, "Type")[1] == "/Page":
                    break
                x = up
            tops[x] = 1
    if not tops:
        return 0
    x, pre = _acro(doc)
    if not x:
        doc.xref_set_key(doc.pdf_catalog(), "AcroForm", "<</Fields[]/DA(/Helv 0 Tf 0 g)>>")
        x, pre = _acro(doc)
    kind, v = doc.xref_get_key(x, pre + "Fields")
    if kind == "xref":
        v = doc.xref_object(int(_REF.match(v).group(1)))
    have = [int(n) for n in _REF.findall(v)] if kind in ("array", "xref") else []
    new = [t for t in tops if t not in have]
    if new:
        doc.xref_set_key(x, pre + "Fields", "[" + " ".join(f"{n} 0 R" for n in have + new) + "]")
    return len(new)


def select_pages(doc: pymupdf.Document, order: list[int]) -> None:
    """เรียง/เลือกหน้า แล้วคืนข้อมูลฟอร์มที่ doc.select() ทิ้งไป (/AcroForm: รายชื่อช่อง ฟอนต์ ค่าเริ่มต้น)."""
    x, pre = _acro(doc)
    keep = {k: doc.xref_get_key(x, pre + k) for k in ("DR", "DA", "Q", "NeedAppearances")} if x else {}
    doc.select(order)
    fix_fields(doc)
    x, pre = _acro(doc)
    for k, (kind, v) in keep.items():
        if x and kind != "null" and doc.xref_get_key(x, pre + k)[0] in ("null", "string" if k == "DA" else "null"):
            doc.xref_set_key(x, pre + k, pymupdf.get_pdf_str(v) if kind == "string" else v)


def insert_pages(dst: pymupdf.Document, src: pymupdf.Document, **kw) -> None:
    """dst.insert_pdf(src) โดยไม่ทำให้ไฟล์ต้นทางเสีย: PyMuPDF ล้าง /AcroForm/Fields ของต้นทางทุกครั้งที่คัดลอก
    (เมื่อ /AcroForm เป็นวัตถุแยก — ฟอร์มจาก Acrobat เกือบทั้งหมด) ช่องฟอร์มจึงหายจากการคัดลอกครั้งถัดไปและจากไฟล์ที่บันทึก."""
    x, pre = _acro(src) if src.is_pdf else (0, "")
    keep = [(k, *src.xref_get_key(x, pre + k)) for k in ("Fields", "CO")] if x else []
    try:
        dst.insert_pdf(src, **kw)
    finally:
        for k, kind, v in keep:
            if src.xref_get_key(x, pre + k) != (kind, v) and kind in ("array", "xref", "null"):
                src.xref_set_key(x, pre + k, v)


def _check(doc, want: int):
    if doc.page_count != want:
        raise ValueError(f"{doc.page_count} != {want}")
    for i in range(want):
        doc[i].rect


def remove_pages(doc: pymupdf.Document, pages: list[int], data: bytes) -> tuple[pymupdf.Document, list[str]]:
    """ลบหน้า แล้วตรวจว่าหายจริงและหน้าที่เหลือเปิดได้ครบ. data = ไฟล์ก่อนลบ (ใช้เมื่อต้องเปลี่ยนวิธี).
    คืน (เอกสารผลลัพธ์, สาเหตุของวิธีที่ใช้ไม่ได้). ทุกวิธีไม่สำเร็จ = ValueError."""
    gone, n = set(pages), doc.page_count
    keep = [i for i in range(n) if i not in gone]
    why = []

    def direct():
        fix_tree(doc)
        left = [doc.page_xref(i) for i in keep]
        doc.delete_pages(sorted(gone))
        _check(doc, len(keep))
        if [doc.page_xref(i) for i in range(len(keep))] != left:
            raise ValueError("wrong pages left")
        return doc

    def select():
        d = pymupdf.open("pdf", data)
        fix_tree(d); select_pages(d, keep); _check(d, len(keep))
        return d

    def qpdf():
        import pikepdf
        buf = io.BytesIO()
        with pikepdf.open(io.BytesIO(data)) as pdf:
            for i in sorted(gone, reverse=True):
                del pdf.pages[i]
            pdf.save(buf)
        d = pymupdf.open("pdf", buf.getvalue()); _check(d, len(keep))
        return d

    for way in (direct, select, qpdf):
        try:
            return way(), why
        except Exception as e:
            why.append(f"{way.__name__}: {type(e).__name__}: {e}")
    raise ValueError(" / ".join(why))


# ---------------------------------------------------------------- เนื้อหน้า กับของที่วางทับ (คอมเมนต์ ลิงก์ ช่องฟอร์ม)
_M = pymupdf.mupdf
_ANNOTS = _M.PDF_ENUM_NAME_Annots


@contextmanager
def content_only(page: pymupdf.Page):
    """ใน with หน้านี้มีแต่เนื้อหน้า: คอมเมนต์ ลิงก์ ช่องฟอร์ม ถูกถอดไว้ก่อน แล้วใส่กลับตามเดิมทุกอัน.

    ต้องใช้เพราะ get_text()/get_drawings()/get_image_info() เอาข้อความ เส้น รูป ของคอมเมนต์มาปนกับเนื้อหน้า
    และ apply_redactions() ลบกล่องข้อความกับลิงก์ทุกอันที่แตะกรอบ (MuPDF ตั้งใจ: ไว้ปิดทับความลับ)
    กับลงมือปิดทับทุกจุดที่โปรแกรมอื่นแค่ทำเครื่องหมายไว้."""
    pg = pymupdf._as_pdf_page(page, required=False)
    saved = _M.pdf_dict_get(pg.obj(), _ANNOTS) if pg.m_internal else None
    if saved is None or not _M.pdf_array_len(saved):
        yield page
        return
    _M.pdf_dict_del(pg.obj(), _ANNOTS); _M.pdf_sync_page(pg)
    try:
        yield page
    finally:
        _M.pdf_dict_put(pg.obj(), _ANNOTS, saved); _M.pdf_sync_page(pg)


def erase_rects(page: pymupdf.Page, rects, fill=False, **how) -> None:
    """ลบตัวอักษร/รูป/เส้นในกรอบ rects ออกจากเนื้อหน้า (how = ตัวเลือกของ apply_redactions).
    คอมเมนต์ ลิงก์ ช่องฟอร์มที่ทับกรอบอยู่ครบ. ใช้แทน apply_redactions() ทุกที่ ยกเว้นคำสั่ง 'ปิดทับข้อมูลลับ'."""
    rects = [pymupdf.Rect(r) for r in rects]
    if not rects:
        return
    with content_only(page):
        for r in rects:
            page.add_redact_annot(r, fill=fill)
        page.apply_redactions(**how)


def _marks(page: pymupdf.Page):
    """ทุกอันที่วางทับหน้า: (วัตถุ, ชนิดใน PDF, กรอบในพิกัดหน้าก่อนหมุน)."""
    pg = pymupdf._as_pdf_page(page, required=False)
    if not pg.m_internal:
        return
    arr, tm = _M.pdf_dict_get(pg.obj(), _ANNOTS), page.transformation_matrix
    for i in range(_M.pdf_array_len(arr)):
        o = _M.pdf_array_get(arr, i); rect = _M.pdf_dict_gets(o, "Rect")
        if _M.pdf_array_len(rect) == 4:
            a, b, c, d = (_M.pdf_to_real(_M.pdf_array_get(rect, k)) for k in range(4))
            yield o, _M.pdf_to_name(_M.pdf_dict_gets(o, "Subtype")), (pymupdf.Rect(min(a, c), min(b, d), max(a, c), max(b, d)) * tm).normalize()


def flat_rect(page: pymupdf.Page) -> pymupdf.Rect:
    """กรอบหน้าในพิกัดก่อนหมุน (พิกัดเดียวกับคอมเมนต์/ข้อความ). page.rect บนหน้าที่หมุนเป็นขนาดบนจอ เทียบกันตรงๆ ไม่ได้."""
    return (page.rect * page.derotation_matrix).normalize()


def field_boxes(page: pymupdf.Page) -> list[tuple[pymupdf.Rect, bool]]:
    """ช่องฟอร์มบนหน้า: (กรอบ, มีค่ากรอกไว้ไหม)."""
    out = []
    for o, kind, r in _marks(page):
        if kind == "Widget":
            v = _M.pdf_dict_gets_inheritable(o, "V")
            text = _M.pdf_to_name(v) if _M.pdf_is_name(v) else _M.pdf_to_text_string(v) if _M.pdf_is_string(v) else ""
            out.append((r, text.strip() not in ("", "Off")))
    return out


def _slide(o, dx: float, dy: float) -> None:
    """เลื่อนตัวเลขตำแหน่งทุกชุด (หน่วยในไฟล์ แกน y ชี้ขึ้น). ภาพที่วาดไว้ตามกรอบ (Rect) ไปเอง ไม่ต้องวาดใหม่."""
    def go(a):
        for k in range(_M.pdf_array_len(a)):
            _M.pdf_array_put(a, k, _M.pdf_new_real(_M.pdf_to_real(_M.pdf_array_get(a, k)) + (dy if k % 2 else dx)))
    for key in ("Rect", "QuadPoints", "Vertices", "L", "CL"):
        go(_M.pdf_dict_gets(o, key))
    ink = _M.pdf_dict_gets(o, "InkList")
    for k in range(_M.pdf_array_len(ink)):
        go(_M.pdf_array_get(ink, k))


def slide_mark(page: pymupdf.Page, xref: int, dx: float, dy: float) -> None:
    """ย้ายคอมเมนต์ dx, dy (พิกัดหน้าก่อนหมุน) หน้าตาเดิมทุกจุด: set_rect()/update() ย้ายไฮไลต์ เส้น ลายมือไม่ได้
    และวาดกล่องใหม่จนฟอนต์/สีเปลี่ยน."""
    back = ~page.transformation_matrix
    d = pymupdf.Point(dx, dy) * back - pymupdf.Point(0, 0) * back
    _slide(_M.pdf_new_indirect(pymupdf._as_pdf_document(page.parent), xref, 0), d.x, d.y)
    _M.pdf_sync_page(pymupdf._as_pdf_page(page))


def shift_marks(page: pymupdf.Page, y0: float, y1: float, dy: float) -> int:
    """คอมเมนต์ ลิงก์ ช่องฟอร์ม ในแถบ y0..y1 เลื่อนลง dy ตามข้อความ (หน้าที่ไม่หมุน). คืนจำนวนที่เลื่อน."""
    n = 0
    for o, kind, r in list(_marks(page)):
        on_text = kind == "Link" or _M.pdf_array_len(_M.pdf_dict_gets(o, "QuadPoints")) > 0
        if not (y0 <= (r.y0 + r.y1) / 2 <= y1 if on_text else r.y0 >= y0 - 0.5 and r.y1 <= y1 + 0.5):
            continue                          # ไฮไลต์/ลิงก์ไปกับบรรทัดที่มันทับ; กล่อง/กรอบไปเมื่ออยู่ในแถบทั้งอัน
        _slide(o, 0, -dy)
        n += 1
    if n:
        _M.pdf_sync_page(pymupdf._as_pdf_page(page))
    return n
