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
        fix_tree(d); d.select(keep); _check(d, len(keep))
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
