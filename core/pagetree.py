"""ผังหน้า (page tree) ของ PDF: ซ่อมให้ลบ/แทรกหน้าได้ถูก และลบหน้าแบบตรวจผลทุกครั้ง.

ไฟล์จากโปรแกรมรวม PDF บางตัว โหนดกลางของผังหน้าไม่มี /Parent หรือชี้ไปรากเก่า — เปิดดูได้ปกติ
แต่ MuPDF ลบ/แทรกหน้าแล้วจำนวนหน้าที่รากไม่เปลี่ยน: หน้าหายไปจากไฟล์ แต่แถบหน้าโหลดไม่ได้จึงค้างของเดิม.
"""
from __future__ import annotations

import io
import re
from contextlib import contextmanager, nullcontext

import pymupdf

from . import keepall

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


def fix_boxes(doc: pymupdf.Document) -> int:
    """กรอบครอปที่ไม่ทับกระดาษเลย: MuPDF แสดงหน้าเป็น 612x792 แต่ตอนเขียนกลับใช้กรอบเดิม ข้อความที่แก้จึงหายทั้งหน้า.
    ใช้ขอบกระดาษแทน (Acrobat แสดงแบบนั้น). คืนจำนวนหน้าที่แก้."""
    if not doc.is_pdf or doc.is_encrypted:
        return 0
    pdf, n = pymupdf._as_pdf_document(doc), 0
    for i in range(doc.page_count):
        page = _M.pdf_lookup_page_obj(pdf, i); boxes = [_M.pdf_dict_gets_inheritable(page, k) for k in ("MediaBox", "CropBox")]
        if not all(_M.pdf_array_len(b) == 4 for b in boxes):
            continue
        media, crop = ([_M.pdf_to_real(_M.pdf_array_get(b, k)) for k in range(4)] for b in boxes)
        over = [min(max(media[k], media[k + 2]), max(crop[k], crop[k + 2])) - max(min(media[k], media[k + 2]), min(crop[k], crop[k + 2])) for k in (0, 1)]
        if min(over) <= 0 and media[0] != media[2] and media[1] != media[3]:
            _M.pdf_dict_puts(page, "CropBox", _M.pdf_copy_array(boxes[0])); n += 1
    return n


def fix_tree(doc: pymupdf.Document) -> int:
    """ซ่อม /Parent และ /Count ของโหนดกลางให้ตรงกับผังจริง. คืนจำนวนจุดที่ซ่อม (0 = ปกติ)."""
    if not doc.is_pdf or doc.is_encrypted:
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


def _list(doc, x: int, key: str) -> list[int]:
    """เลขวัตถุในรายการ (เก็บตรง ๆ หรือเป็นวัตถุแยกก็ได้)."""
    kind, v = doc.xref_get_key(x, key)
    if kind == "xref":
        v = doc.xref_object(int(_REF.match(v).group(1)))
    return [int(n) for n in _REF.findall(v)] if kind in ("array", "xref") else []


def fix_fields(doc: pymupdf.Document) -> int:
    """ช่องฟอร์มที่อยู่บนหน้าแต่ไม่อยู่ในรายชื่อ /AcroForm/Fields: ใส่คืน (ไม่งั้นคัดลอก/รวมหน้าแล้วช่องหาย
    และโปรแกรมอื่นไม่เห็นเป็นฟอร์ม). ช่องที่แม่ไม่นับเป็นลูก (/Kids ว่างหลัง doc.select()): ใส่คืนด้วย. คืนจำนวนที่ใส่เพิ่ม."""
    if not doc.is_pdf or doc.is_encrypted:
        return 0
    tops, back = {}, 0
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
                kids = _list(doc, up, "Kids")
                if x not in kids:
                    doc.xref_set_key(up, "Kids", "[" + " ".join(f"{n} 0 R" for n in kids + [x]) + "]"); back += 1
                x = up
            tops[x] = 1
    if not tops:
        return 0
    x, pre = _acro(doc)
    if not x:
        doc.xref_set_key(doc.pdf_catalog(), "AcroForm", "<</Fields[]/DA(/Helv 0 Tf 0 g)>>")
        x, pre = _acro(doc)
    have = _list(doc, x, pre + "Fields")
    new = [t for t in tops if t not in have]
    if new:
        doc.xref_set_key(x, pre + "Fields", "[" + " ".join(f"{n} 0 R" for n in have + new) + "]")
    return len(new) + back


def select_pages(doc: pymupdf.Document, order: list[int]) -> None:
    """เรียงหน้า (order มีครบทุกหน้า) = แก้เฉพาะผังหน้า ของอื่นในไฟล์ไม่ถูกแตะ.
    เลือกบางหน้า = doc.select() แล้วคืนสิ่งที่มันทิ้ง: ฟอร์ม และข้อมูลทั้งไฟล์ที่ไม่ผูกกับหน้า."""
    if sorted(order) == list(range(doc.page_count)):
        keepall.reorder(doc, order)
        return
    cat = doc.pdf_catalog(); whole = {k: doc.xref_get_key(cat, k) for k in ("Names/EmbeddedFiles", "AF", "OutputIntents", "Metadata", "Lang", "ViewerPreferences", "PageMode", "PageLayout", "MarkInfo")}
    x, pre = _acro(doc)
    keep = {k: doc.xref_get_key(x, pre + k) for k in ("DR", "DA", "Q", "NeedAppearances")} if x else {}
    doc.select(order)
    fix_fields(doc)
    x, pre = _acro(doc)
    for k, (kind, v) in keep.items():
        if x and kind != "null" and doc.xref_get_key(x, pre + k)[0] in ("null", "string" if k == "DA" else "null"):
            doc.xref_set_key(x, pre + k, pymupdf.get_pdf_str(v) if kind == "string" else v)
    cat = doc.pdf_catalog()
    for k, (kind, v) in whole.items():
        if kind != "null" and doc.xref_get_key(cat, k)[0] == "null":
            doc.xref_set_key(cat, k, pymupdf.get_pdf_str(v) if kind == "string" else v)


def insert_pages(dst: pymupdf.Document, src: pymupdf.Document, **kw) -> None:
    """คัดลอกหน้าเข้า dst. ใช้แทน insert_pdf ทุกที่: PyMuPDF เขียนทับ /AcroForm/Fields ของไฟล์ต้นทาง
    (เมื่อ /AcroForm เป็นวัตถุแยก — ฟอร์มจาก Acrobat เกือบทั้งหมด) ช่องฟอร์มจึงหายจากไฟล์ที่เปิดอยู่. links=False = ไม่เอาลิงก์, annots=False = ไม่เอาคอมเมนต์และลิงก์.
    insert_pdf() ทิ้งของหลายอย่างเงียบๆ จึงให้มันพามาแค่เนื้อหน้ากับช่องฟอร์ม ที่เหลือ keepall.bring_* พามาเอง (later=True = ผู้เรียกเรียก _bring() เอง)."""
    x, pre = _acro(src) if src.is_pdf else (0, "")
    keep = [(k, *src.xref_get_key(x, pre + k)) for k in ("Fields", "CO")] if x else []
    since = dst.xref_length(); notes, later = kw.pop("annots", True), kw.pop("later", False); had, links = dst.page_count, kw.pop("links", notes)
    try:
        dst.insert_pdf(src, links=False, annots=False, **kw)
    finally:
        for k, kind, v in keep:
            if src.xref_get_key(x, pre + k) != (kind, v) and kind in ("array", "xref", "null"):
                src.xref_set_key(x, pre + k, v)
    at = kw.get("start_at", -1); at = at if 0 <= at < had else had; n = dst.page_count - had
    first = max(kw.get("from_page", 0), 0)
    if not later:
        _bring(dst, src, {first + i: at + i for i in range(n)}, since, notes, links)


def _bring(dst, src, where: dict[int, int], since: int, notes: bool = True, links: bool = True) -> None:
    keepall.bring_look(dst, src, where)
    if notes:
        keepall.bring_notes(dst, src, where)
    keepall.bring_layers(dst, src, min(where.values(), default=0), len(where))      # หลังคอมเมนต์: คอมเมนต์ก็อยู่ในชั้นได้
    if links:
        keepall.bring_links(dst, src, where)
    keepall.no_strays(dst, since)


def insert_file(dst: pymupdf.Document, src: pymupdf.Document, at: int = -1) -> None:
    """รวมทั้งไฟล์: หน้า + สารบัญ + ไฟล์แนบ. at = แทรกก่อนหน้านี้ (-1 = ต่อท้าย)."""
    first = at if 0 <= at < dst.page_count else dst.page_count
    insert_pages(dst, src, start_at=at)
    if src.is_pdf:
        keepall.bring_outline(dst, src, first); keepall.bring_files(dst, src)


def copy_pages(src: pymupdf.Document, pages: list[int]) -> pymupdf.Document:
    """เอกสารใหม่ที่มีเฉพาะหน้าเหล่านี้ ลิงก์ระหว่างหน้าที่ไปด้วยกันยังใช้ได้ (คัดลอก/แยกหน้า). ไฟล์แนบและสารบัญไม่ไป."""
    out = pymupdf.open()
    if len(pages) > 1 and src.is_form_pdf:      # ช่องเดียวที่อยู่หลายหน้า (เช่น เลข B/L ทุกหน้า): คัดลอกทีละหน้า = ได้ช่องซ้ำ ชื่อเปลี่ยน ผังฟอร์มวน
        part = pymupdf.open("pdf", src.tobytes(encryption=pymupdf.PDF_ENCRYPT_NONE)); select_pages(part, pages)
        insert_pages(out, part, later=True)
    else:
        for k, i in enumerate(pages):
            insert_pages(out, src, from_page=i, to_page=i, later=True, final=k == len(pages) - 1)
    _bring(out, src, {i: k for k, i in enumerate(pages)}, 1)
    keepall.own_marks(out)
    for i in range(out.page_count):          # รูปของหน้าอื่นที่อยู่ในทะเบียนร่วม ไม่ติดไปด้วย
        keepall.lean(out, out.page_xref(i))
    return out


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
    shared = set(keepall.sharers(doc, gone)); shared = [k for k, i in enumerate(keep) if doc.page_xref(i) in shared]      # ทะเบียนร่วมยังชี้ไปรูปของหน้าที่ลบ
    why = []

    def direct():
        fix_tree(doc)
        left, old = [doc.page_xref(i) for i in keep], keepall.footprint(doc, gone)
        doc.delete_pages(sorted(gone))
        _check(doc, len(keep))
        if [doc.page_xref(i) for i in range(len(keep))] != left:
            raise ValueError("wrong pages left")
        keepall.wipe(doc, old); _check(doc, len(keep))
        return doc

    def select():
        d = pymupdf.open("pdf", data)
        fix_tree(d); old = keepall.footprint(d, gone); select_pages(d, keep); keepall.wipe(d, old); _check(d, len(keep))
        return d

    def qpdf():
        import pikepdf
        buf = io.BytesIO()
        with pikepdf.open(io.BytesIO(data)) as pdf:
            for i in sorted(gone, reverse=True):
                page = pdf.pages[i].obj
                del pdf.pages[i]
                for k in [k for k in page.keys() if k != "/Type"]:      # มีใครชี้มาอยู่ เนื้อหน้าก็ไม่ติดไปในไฟล์
                    del page[k]
            pdf.save(buf)
        d = pymupdf.open("pdf", buf.getvalue()); _check(d, len(keep))
        return d

    for way in (direct, select, qpdf):
        try:
            d = way()
            if shared:
                keepall.own_registers(d)
            for k in shared:
                keepall.lean(d, d.page_xref(k))
            return d, why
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
    from .alttext import in_step
    from .heavy import aside
    from .textfix import letters_apart, steady, strokes_kept
    words = not fill and how.get("images") == pymupdf.PDF_REDACT_IMAGE_NONE and how.get("graphics") == pymupdf.PDF_REDACT_LINE_ART_NONE
    with aside(page) if words else nullcontext():        # ลบแต่ข้อความ: ท่อนที่มีแต่ลายเส้นไม่ต้องกรอง
        steady(page)
        with strokes_kept(page.parent, [page.number]), letters_apart(page), in_step(page), content_only(page):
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


def on_page(page: pymupdf.Page, r, dx: float, dy: float) -> tuple[float, float]:
    """ระยะที่ย้ายกรอบ r ได้โดยไม่เลยขอบกระดาษ (เลยออกไปแล้วกลับมาจับด้วยเมาส์ไม่ได้). ที่เลยอยู่ก่อน: ไม่เลยไปกว่าเดิม."""
    lim = flat_rect(page)
    return min(max(dx, min(lim.x0 - r[0], 0)), max(lim.x1 - r[2], 0)), min(max(dy, min(lim.y0 - r[1], 0)), max(lim.y1 - r[3], 0))


def brought_in(page: pymupdf.Page, r) -> pymupdf.Rect:
    """กรอบ r เลื่อนกลับเข้ามาในกระดาษ (ใหญ่กว่ากระดาษ = ชิดมุมบนซ้าย)."""
    lim, r = flat_rect(page), pymupdf.Rect(r)
    dx, dy = max(min(lim.x1 - r.x1, 0), lim.x0 - r.x0), max(min(lim.y1 - r.y1, 0), lim.y0 - r.y0)
    return r + (dx, dy, dx, dy)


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
