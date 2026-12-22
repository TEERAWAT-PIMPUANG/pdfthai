"""เปิดและซ่อม PDF ที่เสียหรือไม่ตรงมาตรฐาน.

ขั้นที่ 1: MuPDF เปิดไฟล์ (สร้าง xref ใหม่อัตโนมัติถ้าเสีย)
ขั้นที่ 2: ถ้า MuPDF เปิดไม่ได้หรือได้ 0 หน้า -> ให้ qpdf (ผ่าน pikepdf) ซ่อมแล้วลองใหม่
"""
from __future__ import annotations

import io
from dataclasses import dataclass, field

import pikepdf
import pymupdf

from .pagetree import fix_fields, fix_tree


@dataclass
class OpenResult:
    doc: pymupdf.Document | None
    repaired: bool = False
    method: str = ""
    pages: int = 0
    log: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.doc is not None and self.pages > 0


def _drain_warnings() -> list[str]:
    text = pymupdf.TOOLS.mupdf_warnings(reset=True) or ""
    return [line for line in text.splitlines() if line.strip()]


def open_pdf(path: str) -> OpenResult:
    pymupdf.TOOLS.mupdf_display_errors(False)
    _drain_warnings()
    res = OpenResult(doc=None)

    # อ่านเข้าหน่วยความจำ — ไม่ล็อกไฟล์ต้นฉบับ (สำคัญบน Windows)
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as e:
        res.log.append(f"อ่านไฟล์ไม่ได้: {e}")
        return res

    # ขั้นที่ 1: MuPDF
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
        if doc.needs_pass:
            res.log.append("ไฟล์มีรหัสผ่าน — ต้องใส่รหัสก่อน")
            res.doc, res.method = doc, "MuPDF"
            return res
        if doc.page_count > 0:
            # บังคับโหลดทุกหน้าเพื่อให้เจอปัญหาตั้งแต่ตอนเปิด
            bad = []
            for i in range(doc.page_count):
                try:
                    doc[i].get_text("text")
                except Exception as e:  # หน้าเสียบางหน้า
                    bad.append(f"หน้า {i + 1}: {e}")
            res.doc, res.method = doc, "MuPDF"
            res.pages = doc.page_count
            res.repaired = bool(doc.is_repaired)
            try:
                fix_fields(doc)        # ช่องฟอร์มไม่อยู่ในรายชื่อของไฟล์: ใส่คืน
                fix_tree(doc)          # ผังหน้าผิด (ไฟล์จากโปรแกรมรวม PDF): ไม่งั้นลบ/แทรกหน้าแล้วจำนวนหน้าไม่ตรง
            except Exception as e:
                res.log.append(f"page tree: {e}")
            res.log += _drain_warnings() + bad
            if res.repaired:
                res.log.insert(0, "ไฟล์เสีย — MuPDF สร้างโครงสร้างใหม่ให้แล้ว")
            return res
        res.log.append("MuPDF เปิดได้แต่ไม่พบหน้า — ลองซ่อมด้วย qpdf")
    except Exception as e:
        res.log.append(f"MuPDF เปิดไม่ได้: {e}")
    res.log += _drain_warnings()

    # ขั้นที่ 2: qpdf
    try:
        with pikepdf.open(io.BytesIO(data), attempt_recovery=True) as pdf:
            buf = io.BytesIO()
            pdf.save(buf)
        doc = pymupdf.open(stream=buf.getvalue(), filetype="pdf")
        res.doc, res.method, res.repaired = doc, "qpdf", True
        res.pages = doc.page_count
        res.log.append(f"ซ่อมด้วย qpdf สำเร็จ ได้ {res.pages} หน้า")
    except Exception as e:
        res.log.append(f"qpdf ซ่อมไม่ได้: {e}")
    res.log += _drain_warnings()
    return res


def save_clean(doc: pymupdf.Document, out_path: str, **kw) -> None:
    """บันทึกเป็นไฟล์ใหม่ที่โครงสร้างถูกต้อง (เขียน xref ใหม่ ลบ object ที่ไม่ใช้)."""
    doc.save(out_path, garbage=4, deflate=True, clean=True, **kw)
