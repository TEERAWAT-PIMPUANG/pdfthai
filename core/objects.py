"""รูปภาพบนหน้า (โลโก้, ลายเซ็น, ตรายาง) ในโหมดแก้ไข: หา, ย้าย, ย่อ/ขยาย, ลบ.

- ไฟล์จาก Microsoft Print to PDF มักหั่นรูปเป็นชิ้นเล็กๆ หลายร้อยชิ้น -> รวมชิ้นเล็กที่ติดกันเป็นรูปเดียว
  (รูปขนาดปกติเป็นรูปเดี่ยวเสมอ จึงไม่ถูกรวมกับรูปอื่นแม้วางทับกัน)
- ลบเฉพาะคำสั่งวาดรูปนั้นจริงๆ (ไม่ใช้การลบตามพื้นที่ ซึ่งจะลบรูปอื่นที่ทับกันอยู่ไปด้วย)
- รูปชิ้นเล็กหลายชิ้นถูกรวมเป็นรูปเดียว (300 dpi, พื้นโปร่งใส) ตอนย้าย
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pymupdf

TILE = 6.0  # ด้านสั้นกว่านี้ = ชิ้นส่วนของรูป


@dataclass
class ImgObj:
    rect: pymupdf.Rect
    parts: list = field(default_factory=list)   # กรอบของรูปย่อยแต่ละชิ้น
    xref: int = 0                                # รูปเดี่ยว: xref ของรูป (ใช้ซ้ำตอนย้าย ไม่ต้องสร้างใหม่)


def image_objects(page: pymupdf.Page, gap: float = 1.5) -> list[ImgObj]:
    pr = page.rect
    singles, tiles = [], []
    for info in page.get_image_info(xrefs=True):
        r = pymupdf.Rect(info["bbox"])
        vis = r & pr
        if vis.is_empty or r.width * r.height > pr.width * pr.height * 0.6:  # พื้นหลัง/หน้าสแกน
            continue
        if min(r.width, r.height) < TILE:
            tiles.append(r)
        else:
            singles.append(ImgObj(pymupdf.Rect(r), [pymupdf.Rect(r)], info.get("xref") or 0))
    groups: list[list] = []   # [rect รวม, ชิ้นส่วน]
    for r in sorted(tiles, key=lambda r: (r.y0, r.x0)):
        grown = pymupdf.Rect(r.x0 - gap, r.y0 - gap, r.x1 + gap, r.y1 + gap)
        hit = [g for g in groups if g[0].intersects(grown)]
        if not hit:
            groups.append([pymupdf.Rect(r), [r]])
            continue
        base = hit[0]
        base[0] = pymupdf.Rect(base[0]) | r
        base[1].append(r)
        for g in hit[1:]:  # ชิ้นนี้เชื่อมหลายกลุ่มเข้าด้วยกัน
            base[0] = pymupdf.Rect(base[0]) | g[0]
            base[1] += g[1]
            groups.remove(g)
    merged = True
    while merged:  # รวมกลุ่มที่โตจนชนกันทีหลัง (กลุ่มที่เกิดก่อนไม่ได้ถูกตรวจซ้ำตอนกลุ่มอื่นขยาย)
        merged = False
        for i in range(len(groups)):
            gi = groups[i][0]
            grown = pymupdf.Rect(gi.x0 - gap, gi.y0 - gap, gi.x1 + gap, gi.y1 + gap)
            for j in range(len(groups) - 1, i, -1):
                if grown.intersects(groups[j][0]):
                    groups[i][0] = pymupdf.Rect(groups[i][0]) | groups[j][0]
                    groups[i][1] += groups[j][1]
                    del groups[j]
                    merged = True
            if merged:
                break
    objs = singles + [ImgObj(g[0], g[1]) for g in groups if g[0].width >= 6 and g[0].height >= 6]
    return objs


def object_at(objs: list[ImgObj], pt: pymupdf.Point) -> ImgObj | None:
    hits = [o for o in objs if o.rect.contains(pt)]
    return min(hits, key=lambda o: o.rect.width * o.rect.height) if hits else None


# ------------------------------------------------------------------ ลบคำสั่งวาดรูปแบบเจาะจง
def _matmul(a, b):
    return (a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3],
            a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3],
            a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5])


def remove_images(page: pymupdf.Page, parts: list[pymupdf.Rect], tol: float = 0.05) -> int:
    """ลบคำสั่งวาดรูป (Do / รูปในบรรทัด) ที่กรอบตรงกับ parts — สิ่งอื่นบนหน้าไม่ถูกแตะ."""
    import pikepdf
    names = {img[7] for img in page.get_images(full=True)}
    pdf = pikepdf.new()  # ต้องเก็บไว้ ไม่งั้น stream ถูกเก็บกวาดก่อน parse
    try:
        ops = pikepdf.parse_content_stream(pikepdf.Stream(pdf, page.read_contents()))
    except Exception:
        return 0
    tm = page.transformation_matrix
    targets = [pymupdf.Rect(r) for r in parts]
    ctm, stack, out, removed = (1, 0, 0, 1, 0, 0), [], [], 0
    for operands, op in ops:
        name = str(op)
        if name == "q":
            stack.append(ctm)
        elif name == "Q" and stack:
            ctm = stack.pop()
        elif name == "cm":
            ctm = _matmul(tuple(float(x) for x in operands), ctm)
        elif (name == "Do" and str(operands[0])[1:] in names) or name == "INLINE IMAGE":
            pts = [pymupdf.Point(x * ctm[0] + y * ctm[2] + ctm[4], x * ctm[1] + y * ctm[3] + ctm[5]) * tm
                   for x, y in ((0, 0), (1, 0), (0, 1), (1, 1))]
            bb = pymupdf.Rect(min(p.x for p in pts), min(p.y for p in pts), max(p.x for p in pts), max(p.y for p in pts))
            err, hit = min(((max(abs(t.x0 - bb.x0), abs(t.y0 - bb.y0), abs(t.x1 - bb.x1), abs(t.y1 - bb.y1)), i)
                            for i, t in enumerate(targets)), default=(9e9, None))
            if hit is not None and err < tol:
                hit = targets[hit]
                targets.remove(hit)
                removed += 1
                continue
        out.append((operands, op))
    if removed:
        doc = page.parent
        x = doc.get_new_xref()
        doc.update_object(x, "<<>>")
        doc.update_stream(x, pikepdf.unparse_content_stream(out))
        page.set_contents(x)
    return removed


def _reload(page):
    return page.parent.reload_page(page)  # MuPDF แคชเนื้อหาหน้าเดิมไว้ ต้องโหลดใหม่หลัง set_contents


def _render_parts(page: pymupdf.Page, obj: ImgObj, dpi: int = 300) -> pymupdf.Pixmap:
    """ภาพของรูปที่ประกอบจากหลายชิ้น — เฉพาะชิ้นของรูปนี้ พื้นโปร่งใส."""
    tmp = pymupdf.open()
    tmp.insert_pdf(page.parent, from_page=page.number, to_page=page.number, annots=False, widgets=False)
    tp = tmp[0]
    tp.add_redact_annot(tp.rect, fill=False)  # ลบข้อความและเส้นในสำเนา
    tp.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                        graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED,
                        text=pymupdf.PDF_REDACT_TEXT_REMOVE)
    own = {(round(r.x0, 1), round(r.y0, 1), round(r.x1, 1), round(r.y1, 1)) for r in obj.parts}
    others = [pymupdf.Rect(i["bbox"]) for i in tp.get_image_info()
              if (round(i["bbox"][0], 1), round(i["bbox"][1], 1), round(i["bbox"][2], 1), round(i["bbox"][3], 1)) not in own
              and pymupdf.Rect(i["bbox"]).intersects(obj.rect)]
    if others and remove_images(tp, others):
        tp = _reload(tp)
    return tp.get_pixmap(clip=obj.rect, dpi=dpi, alpha=True, annots=False)


def move_object(page: pymupdf.Page, obj: ImgObj, dst: pymupdf.Rect):
    """ย้าย/ย่อ/ขยายรูปไปที่กรอบ dst. คืนหน้าที่โหลดใหม่ หรือ None ถ้าลบรูปเดิมไม่ได้ (ไม่เปลี่ยนอะไร)."""
    pix = None if obj.xref else _render_parts(page, obj)
    if remove_images(page, obj.parts) == 0:
        return None
    page = _reload(page)
    if obj.xref:
        page.insert_image(dst, xref=obj.xref, keep_proportion=False)
    else:
        page.insert_image(dst, pixmap=pix, keep_proportion=False)
    return _reload(page)


def delete_object(page: pymupdf.Page, obj: ImgObj):
    """ลบรูป. คืนหน้าที่โหลดใหม่ หรือ None."""
    return _reload(page) if remove_images(page, obj.parts) else None
