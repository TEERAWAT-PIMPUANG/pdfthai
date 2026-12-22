"""ผังหน้า (page tree) ของ PDF: ซ่อมให้ลบ/แทรกหน้าได้ถูก และลบหน้าแบบตรวจผลทุกครั้ง.

ไฟล์จากโปรแกรมรวม PDF บางตัว โหนดกลางของผังหน้าไม่มี /Parent หรือชี้ไปรากเก่า — เปิดดูได้ปกติ
แต่ MuPDF ลบ/แทรกหน้าแล้วจำนวนหน้าที่รากไม่เปลี่ยน: หน้าหายไปจากไฟล์ แต่แถบหน้าโหลดไม่ได้จึงค้างของเดิม.
"""
from __future__ import annotations

import io
import re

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
