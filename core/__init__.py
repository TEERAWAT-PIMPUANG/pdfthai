"""แก้จุดที่ PyMuPDF คำนวณผิด (ยังผิดใน 2.3) ก่อนส่วนอื่นของโปรแกรมใช้งาน (อัปเกรดไลบรารีแล้วลองเอาออก: เทสต์ยังผ่าน = ไลบรารีแก้แล้ว)."""
import pymupdf as _mu

_m = _mu.mupdf


def _paper(pg):
    """(เมทริกซ์ พิกัดในไฟล์ PDF -> บนจอ, กรอบหน้าบนจอ) ตามที่ MuPDF ใช้วาดจริง."""
    box, t = _m.FzRect(_m.FzRect.Fixed_UNIT), _m.FzMatrix()
    _m.pdf_page_transform(pg, box, t)
    return t, _m.fz_transform_rect(box, t)


def _page_matrix(page) -> _mu.Matrix:
    """พิกัดในไฟล์ PDF -> พิกัดหน้าก่อนหมุน. ของเดิมลืมระยะครอบตัด (CropBox) เมื่อหน้าถูกหมุน:
    รูป ลายน้ำ กรอบดำ ลายเซ็น กล่องข้อความ ที่วางบนหน้าแบบนั้นไปลงผิดที่เท่าระยะที่ตัด."""
    pg = page._pdf_page(required=False)
    if not pg.m_internal:
        return _mu.Matrix(1, 1)
    t = _paper(pg)[0]
    out = _mu.Matrix(t.a, t.b, t.c, t.d, t.e, t.f)
    return out * page.derotation_matrix if page.rotation % 360 else out


def _rotate_matrix(pg):
    """พิกัดหน้าก่อนหมุน -> บนจอ. ของเดิมวัดจาก CropBox ในไฟล์ตรงๆ: ผิดเมื่อหน้ามี UserUnit หรือ CropBox ใหญ่กว่ากระดาษ."""
    rot = _mu.JM_page_rotation(pg) if pg.m_internal else 0
    if not rot:
        return _m.FzMatrix()
    r = _paper(pg)[1]
    w, h = r.x1 - r.x0, r.y1 - r.y0
    return _m.fz_make_matrix(*{90: (0, 1, -1, 0, w, 0), 180: (-1, 0, 0, -1, w, h), 270: (0, -1, 1, 0, 0, h)}[rot])


_mu.Page.transformation_matrix = property(_page_matrix)
_mu.JM_rotate_page_matrix = _rotate_matrix
_mu.Page.derotation_matrix = property(lambda page: ~page.rotation_matrix)      # ของเดิมคิดแยกใน C++ ไม่ตรงกับตัวบน: กรอบคอมเมนต์ (annot.rect) เคลื่อน
# 2.3 เปลี่ยน Annot.rect เป็นกรอบใน "Rect" ของคอมเมนต์: ไฮไลต์/เส้น/ลายมือไม่มี (เตือนรัวๆ) และกรอบสี่เหลี่ยมไม่รวมเส้นขอบ.
# ทั้งโปรแกรมใช้ rect = กรอบที่วาดจริงบนจอ (ค่าเดิม) ซึ่ง 2.3 ย้ายไปชื่อ bounds
_mu.Annot.rect = _mu.Annot.bounds
