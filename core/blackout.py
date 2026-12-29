"""ปิดทับข้อมูลลับ: ทุกอย่างใต้กรอบดำต้องหายจากไฟล์จริง ไม่ใช่แค่มองไม่เห็น.

apply_redactions() ของ MuPDF ลบแค่เนื้อหน้า (ตัวอักษร รูป เส้น) กล่องข้อความ และลิงก์ ใช้ตรงๆ แล้วมี 2 เรื่อง:
- ช่องฟอร์ม โน้ต ไฮไลต์ ตราประทับ ไฟล์แนบ ใต้กรอบยังอยู่ในไฟล์ — ค่าในช่องเป็นตัวดำบนพื้นดำ ดูเหมือนปิดแล้ว แต่ค้นหา/คัดลอกได้
- เครื่องหมายปิดทับที่โปรแกรมอื่นทำค้างไว้ในหน้า ถูกลงมือลบไปด้วยทั้งที่ไม่ได้สั่ง"""
from __future__ import annotations

import re

import pymupdf

from .alttext import in_step
from .i18n import tr
from .keepall import drop_patterns, lean, own_register, resources, sharers
from .linecut import cut
from .pagetree import _ANNOTS, _M, _marks, erase_rects
from .thaitext import FLAGS_TEXT

FIELD, NOTE, LINK = "ช่องฟอร์ม", "คอมเมนต์", "ลิงก์"
LEFT = "left"                # รูปวาดทึบที่ยื่นออกนอกกรอบ: ลบบางส่วนไม่ได้ ผู้เรียกต้องเตือน
_SHAPES = {"Square", "Circle", "Line", "Ink", "Polygon", "PolyLine"}      # กรอบ/เส้นที่วาดล้อมรอบกรอบดำ: เก็บไว้; อยู่ใต้กรอบทั้งชิ้น หรือเส้นลากผ่านใต้กรอบ: เอาออก
_ON_PAGE = {"Widget", "Stamp"}            # ส่วนที่พ้นกรอบดำต้องยังเห็นอยู่ (ปิดแค่เลขท้ายในช่อง ตัวหน้าไม่หาย)


def _reals(o, key: str) -> list[float]:
    a = _M.pdf_dict_gets(o, key)
    return [_M.pdf_to_real(_M.pdf_array_get(a, i)) for i in range(_M.pdf_array_len(a))]


def _arrow(o, r: pymupdf.Rect, tm) -> tuple[pymupdf.Rect, list[pymupdf.Point]] | None:
    """กล่องข้อความที่มีเส้นชี้: (กล่อง, แนวเส้น). กรอบ Rect คลุมที่ว่างใต้เส้นชี้ด้วย: ปิดทับตรงนั้นไม่ได้แตะคอมเมนต์."""
    cl, rd = _reals(o, "CL"), _reals(o, "RD")
    if _M.pdf_to_name(_M.pdf_dict_gets(o, "IT")) != "FreeTextCallout" or len(cl) < 4 or len(rd) != 4 or min(rd) < 0:
        return None
    return pymupdf.Rect(r.x0 + rd[0], r.y0 + rd[3], r.x1 - rd[2], r.y1 - rd[1]), [pymupdf.Point(x, y) * tm for x, y in zip(cl[::2], cl[1::2])]


def _spots(o, r: pymupdf.Rect, tm) -> list[pymupdf.Rect]:
    """ส่วนที่วางทับหน้าจริง: ไฮไลต์/ขีดฆ่าหลายบรรทัด = ทีละบรรทัด ไม่ใช่กรอบรวม."""
    a = _M.pdf_dict_gets(o, "QuadPoints")
    q = [_M.pdf_to_real(_M.pdf_array_get(a, i)) for i in range(_M.pdf_array_len(a))]
    return [(pymupdf.Rect(min(q[i:i + 8:2]), min(q[i + 1:i + 8:2]), max(q[i:i + 8:2]), max(q[i + 1:i + 8:2])) * tm).normalize()
            for i in range(0, len(q) - 7, 8)] or [r]


def _strokes(o, tm) -> list[list[pymupdf.Point]]:
    """แนวเส้นจริงของปากกา/เส้น/รูปหลายเหลี่ยม. กรอบ Rect ของปากกาใหญ่กว่าเส้นหลาย pt: ใช้ตัดสินไม่ได้."""
    def pts(a):
        v = [_M.pdf_to_real(_M.pdf_array_get(a, i)) for i in range(_M.pdf_array_len(a))]
        return [pymupdf.Point(x, y) * tm for x, y in zip(v[::2], v[1::2])]
    ink, ring = _M.pdf_dict_gets(o, "InkList"), pts(_M.pdf_dict_gets(o, "Vertices"))
    if _M.pdf_to_name(_M.pdf_dict_gets(o, "Subtype")) == "Polygon":
        ring += ring[:1]
    return [s for s in [pts(_M.pdf_array_get(ink, i)) for i in range(_M.pdf_array_len(ink))] + [ring, pts(_M.pdf_dict_gets(o, "L"))] if s]


def _through(line: list[pymupdf.Point], r: pymupdf.Rect) -> bool:
    """เส้นนี้มีช่วงไหนอยู่ในกรอบไหม."""
    for a, b in zip(line, line[1:] or line):
        lo, hi = 0.0, 1.0
        for d, room in ((a.x - b.x, a.x - r.x0), (b.x - a.x, r.x1 - a.x), (a.y - b.y, a.y - r.y0), (b.y - a.y, r.y1 - a.y)):
            if not d:
                lo = lo if room >= 0 else 2.0
            elif d < 0:
                lo = max(lo, room / d)
            else:
                hi = min(hi, room / d)
        if lo <= hi:
            return True
    return False


def _burn(page: pymupdf.Page, o) -> None:
    """ฝังหน้าตาของช่องฟอร์ม/ตราประทับลงเนื้อหน้าที่เดิม แล้วส่วนใต้กรอบดำถูกลบไปพร้อมข้อความของหน้า (วิธีวางตาม PDF 12.5.5)."""
    n = _M.pdf_dict_getp(o, "AP/N")
    if not _M.pdf_is_stream(n):
        n = _M.pdf_dict_gets(n, _M.pdf_to_name(_M.pdf_dict_gets(o, "AS")))                 # ช่องติ๊ก: ภาพของสถานะตอนนี้
    if not _M.pdf_is_stream(n) or _M.pdf_to_int(_M.pdf_dict_gets(o, "F")) & 0b100010:      # ซ่อนอยู่: ไม่มีอะไรให้เห็น
        return
    nums = lambda d, k: [_M.pdf_to_real(_M.pdf_array_get(_M.pdf_dict_gets(d, k), i)) for i in range(_M.pdf_array_len(_M.pdf_dict_gets(d, k)))]
    box, rect, m = nums(n, "BBox"), pymupdf.Rect(nums(o, "Rect")).normalize(), nums(n, "Matrix")
    t = (pymupdf.Rect(box).normalize() * pymupdf.Matrix(m if len(m) == 6 else (1, 0, 0, 1, 0, 0))).normalize() if len(box) == 4 else pymupdf.Rect()
    if t.is_empty or rect.is_empty:
        return
    sx, sy = rect.width / t.width, rect.height / t.height
    if not page.is_wrapped:
        page.wrap_contents()
    own_register(page)
    obj = pymupdf._as_pdf_page(page).obj()
    res = _M.pdf_dict_get_inheritable(obj, _M.PDF_ENUM_NAME_Resources)
    if not res.m_internal:
        res = _M.pdf_dict_put_dict(obj, _M.PDF_ENUM_NAME_Resources, 2)
    forms = _M.pdf_dict_gets(res, "XObject")
    if not forms.m_internal:
        forms = _M.pdf_dict_put_dict(res, _M.PDF_ENUM_NAME_XObject, 2)
    k = 0
    while _M.pdf_dict_gets(forms, f"ptBurn{k}").m_internal:
        k += 1
    _M.pdf_dict_puts(forms, f"ptBurn{k}", n)
    pymupdf.TOOLS._insert_contents(page, f"q {sx:.6f} 0 0 {sy:.6f} {rect.x0 - t.x0 * sx:.4f} {rect.y0 - t.y0 * sy:.4f} cm /ptBurn{k} Do Q\n".encode(), True)


def _prune(arr, gone: set[int], deep: int = 0) -> None:
    """เอาช่องใน gone ออกจากต้นไม้ช่องของฟอร์ม. ช่องแม่ที่ไม่เหลือลูกแล้วออกไปด้วย (ค่าของช่องมักเก็บที่ตัวแม่)."""
    for i in reversed(range(_M.pdf_array_len(arr))):
        o = _M.pdf_array_get(arr, i); kids, num = _M.pdf_dict_gets(o, "Kids"), _M.pdf_to_num(o)
        had = _M.pdf_array_len(kids)
        if had and deep < 40:
            _prune(kids, gone, deep + 1)
        if num in gone or had and not _M.pdf_array_len(kids):
            gone.add(num); _M.pdf_array_delete(arr, i)


def black_out(page: pymupdf.Page, rect) -> dict[str, int]:
    """ลบทุกอย่างใต้ rect ออกจากไฟล์แล้วทากรอบดำ. คืนจำนวนของที่วางทับหน้าและถูกเอาออกเพราะแตะกรอบ {FIELD|NOTE|LINK: จำนวน}
    และ LEFT = จำนวนรูปวาดทึบที่ยังอยู่ในไฟล์เพราะยื่นออกนอกกรอบ."""
    rect, doc = pymupdf.Rect(rect), page.parent
    others = sharers(doc, [page.number])            # หน้าอื่นที่ใช้ทะเบียนเดียวกัน: ยังชี้ไปรูปเดิมก่อนปิดทับ
    pg = pymupdf._as_pdf_page(page); obj, tm = pg.obj(), page.transformation_matrix
    arr = _M.pdf_dict_get(obj, _ANNOTS)
    size = _M.pdf_array_len(arr)
    all_ = [(o, kind, r) for o, kind, r in _marks(page) if kind != "Redact"]          # เครื่องหมายของโปรแกรมอื่น: ไม่ได้สั่ง ไม่แตะ

    def hit(kind, o, r):
        if kind in _SHAPES:
            return rect.contains(r) or any(_through(s, rect + (0.3, 0.3, -0.3, -0.3)) for s in _strokes(o, tm))
        way = _arrow(o, r, tm) if kind == "FreeText" else None
        if way and _through(way[1], rect):
            return True
        r = way[0] if way else r
        return any(min(s.x1, rect.x1) - max(s.x0, rect.x0) > 0.3 and min(s.y1, rect.y1) - max(s.y0, rect.y0) > 0.3 for s in _spots(o, r, tm))
    num = lambda o: _M.pdf_to_num(o)
    gone = [m for m in all_ if m[1] != "Popup" and hit(m[1], m[0], m[2])]
    nums = {num(m[0]) for m in gone} - {0}
    more = True
    while more:                     # คำตอบใต้คอมเมนต์ และหน้าต่างเด้งของมัน ไปด้วยกัน
        extra = [m for m in all_ if m not in gone and nums & {num(_M.pdf_dict_gets(m[0], k)) for k in (("Parent",) if m[1] == "Popup" else ("IRT",))}]
        gone += extra; nums |= {num(m[0]) for m in extra} - {0}; more = bool(extra)
    for o, _k, _r in gone:          # กล่องของชุด 'ขีดฆ่า + คอมเมนต์': ตัวขีดฆ่าที่ไม่ได้ถูกปิดเก็บข้อความเดียวกันไว้อีกชุด
        if _M.pdf_to_name(_M.pdf_dict_gets(o, "RT")) == "Group" and num(_M.pdf_dict_gets(o, "IRT")) not in nums:
            for key in ("Contents", "RC"):
                _M.pdf_dict_dels(_M.pdf_dict_gets(o, "IRT"), key)
    form, wipe, count = _M.pdf_dict_getp(_M.pdf_trailer(pymupdf._as_pdf_document(doc)), "Root/AcroForm"), set(nums), {}
    for o, kind, _r in gone:
        if kind in _ON_PAGE:
            _burn(page, o)
        if kind != "Popup":
            name = {"Widget": FIELD, "Link": LINK}.get(kind, NOTE); count[name] = count.get(name, 0) + 1
    if FIELD in count:
        _prune(_M.pdf_dict_gets(form, "Fields"), wipe); _prune(_M.pdf_dict_gets(form, "CO"), wipe)
        _M.pdf_dict_dels(form, "XFA")                 # ฟอร์ม XFA เก็บค่าทุกช่องไว้อีกชุด
    for i in reversed(range(size)):
        if any(not _M.pdf_objcmp(_M.pdf_array_get(arr, i), o) for o, _k, _r in gone):
            _M.pdf_array_delete(arr, i)
    for key in ("Thumb", "PieceInfo", "Metadata"):   # ภาพย่อ/ต้นฉบับของโปรแกรมที่สร้างไฟล์: มีเนื้อหาก่อนปิดทับ
        _M.pdf_dict_dels(obj, key)
    _M.pdf_sync_page(pg)
    for x in wipe - {0}:             # ล้างตัววัตถุด้วย: โครงสร้างแท็ก/รายการอื่นอาจยังชี้มา แล้วค่าจะตามไปในไฟล์ที่บันทึก
        doc.update_object(x, "<<>>")
    if _pictured(page):
        erase_rects(page, [rect]); drop_patterns(page)
        if _pictured(page) and _pattern_under(page, rect):
            raise ValueError(tr("ใต้กรอบเป็นภาพแบบลวดลายเติมพื้น ลบเฉพาะส่วนไม่ได้"))
    with in_step(page):              # เส้นที่ถูกตัดก็เป็นเนื้อที่หายไป: คำสำรองของช่วงนั้นต้องไปด้วย
        cut(page, rect); erase_rects(page, [rect], fill=(0, 0, 0))
    for x in others:
        lean(doc, x)
    left = text_under(page, rect)
    if left:                         # ห้ามบอกว่าปิดแล้วทั้งที่ยังอ่านได้
        raise ValueError(tr(f"ยังมีข้อความเหลืออยู่ใต้กรอบ {len(left)} ตัวอักษร"))
    n = _lines_under(page, rect)
    return {**count, LEFT: n} if n else count


def _pictured(page) -> bool:
    """หน้านี้มีลวดลายเติมพื้นที่ข้างในเป็นรูปหรือข้อความไหม (PowerPoint/เบราว์เซอร์ใช้กับรูปพื้นหลัง). ไลบรารีลบให้ไม่ได้ และไม่บอก."""
    doc, seen, todo = page.parent, set(), [resources(page)]
    while todo:
        res = todo.pop()
        for kind in ("Pattern", "XObject"):
            d = _M.pdf_dict_gets(res, kind)
            for i in range(_M.pdf_dict_len(d)):
                o = _M.pdf_dict_get_val(d, i); n = _M.pdf_to_num(o)
                if n in seen or not _M.pdf_is_stream(o):
                    continue
                seen.add(n)
                if kind == "Pattern" and re.search(rb"\b(Do|Tj|TJ|ID)\b|['\"]\s", doc.xref_stream(n) or b""):
                    return True
                if kind == "Pattern" or _M.pdf_to_name(_M.pdf_dict_gets(o, "Subtype")) == "Form":
                    todo.append(_M.pdf_dict_gets(o, "Resources"))
    return False


def _pattern_under(page, rect) -> bool:
    """หลังลบแล้ว (ยังไม่ทากรอบดำ) ใต้กรอบต้องเรียบ."""
    pix = page.get_pixmap(clip=(pymupdf.Rect(rect) + (1, 1, -1, -1)) * page.rotation_matrix, annots=False, alpha=False)
    return any(max(ch) - min(ch) > 24 for ch in (pix.samples[k::3] for k in range(3)) if ch)


def _lines_under(page, rect) -> int:
    """รูปวาดทึบที่ยื่นออกนอกกรอบ (เช่น ลายเซ็นที่เป็นรูปทึบ): cut() ตัดได้เฉพาะเส้น พวกนี้ยังอยู่ทั้งชิ้น.
    เส้นตาราง/กรอบสี่เหลี่ยม และมุมโค้งของแผ่นพื้นหลังที่ใหญ่กว่ากรอบมาก ไม่ใช่ข้อมูล ไม่นับ."""
    r, n = pymupdf.Rect(rect) + (1, 1, -1, -1), 0
    if r.is_empty:
        return 0
    for d in page.get_cdrawings():
        under, box = 0, pymupdf.Rect(d["rect"])
        if box.x1 < r.x0 or box.x0 > r.x1 or box.y1 < r.y0 or box.y0 > r.y1:
            continue
        for it in ((k[0], *map(pymupdf.Point, k[1:])) for k in d["items"] if k[0] in ("l", "c")):
            if it[0] == "c":
                p = it[1:5]; pts = [pymupdf.Point(*(sum(w * getattr(q, a) for w, q in zip(((1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3), p)) for a in "xy")) for t in (k / 12 for k in range(13))]
            elif it[0] == "l" and abs(it[1].x - it[2].x) > 0.5 and abs(it[1].y - it[2].y) > 0.5:
                pts = list(it[1:3])
            else:
                continue
            under += _through(pts, r)
        n += under > 2 or bool(under) and box.width * box.height < 4 * pymupdf.Rect(rect).width * pymupdf.Rect(rect).height
    return n


def text_under(page: pymupdf.Page, rect) -> str:
    """ตัวอักษรที่ยังอ่าน/คัดลอกได้ใต้กรอบ (นับที่กลางตัว). get_text() ให้พิกัดก่อนหมุนเสมอ เหมือน rect."""
    r = pymupdf.Rect(rect) + (1, 1, -1, -1)
    return "".join(c["c"] for b in page.get_text("rawdict", flags=FLAGS_TEXT)["blocks"] for ln in b.get("lines", []) for s in ln["spans"]
                   for c in s["chars"] if c["c"].strip() and r.contains((pymupdf.Rect(c["bbox"]).tl + pymupdf.Rect(c["bbox"]).br) / 2))
