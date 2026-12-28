"""รูปภาพบนหน้า (โลโก้, ลายเซ็น, ตรายาง) ในโหมดแก้ไข: หา, ย้าย, ย่อ/ขยาย, ลบ.

- ไฟล์จาก Microsoft Print to PDF มักหั่นรูปเป็นชิ้นเล็กๆ หลายร้อยชิ้น -> รวมชิ้นเล็กที่ติดกันเป็นรูปเดียว
  (รูปขนาดปกติเป็นรูปเดี่ยวเสมอ จึงไม่ถูกรวมกับรูปอื่นแม้วางทับกัน)
- ลบเฉพาะคำสั่งวาดรูปนั้นจริงๆ (ไม่ใช้การลบตามพื้นที่ ซึ่งจะลบรูปอื่นที่ทับกันอยู่ไปด้วย)
- รูปชิ้นเล็กหลายชิ้นถูกรวมเป็นรูปเดียว (300 dpi, พื้นโปร่งใส) ตอนย้าย
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import pymupdf
from . import drawn, heavy
from .keepall import _M, resources
from .pagetree import content_only, erase_rects, flat_rect, insert_pages

TILE = 6.0  # ด้านสั้นกว่านี้ = ชิ้นส่วนของรูป


@dataclass
class ImgObj:
    rect: pymupdf.Rect
    parts: list = field(default_factory=list)   # กรอบของรูปย่อยแต่ละชิ้น
    xref: int = 0                                # รูปเดี่ยว: xref ของรูป (ใช้ซ้ำตอนย้าย ไม่ต้องสร้างใหม่)
    layer: str | None = None                     # "front" หน้าข้อความ / "back" หลังข้อความ / None ไม่ทับข้อความ
    matrix: tuple = ()                           # รูปเดี่ยว: การวางจริง (หมุน/กลับด้าน/เอียง) จากกรอบ 1x1 ไปพิกัดหน้า


def image_objects(page: pymupdf.Page, gap: float = 1.5) -> list[ImgObj]:
    with content_only(page):           # รูปในตราประทับ/คอมเมนต์ ไม่ใช่รูปของหน้า
        return _image_objects(page, gap)


def _image_objects(page: pymupdf.Page, gap: float) -> list[ImgObj]:
    pr = flat_rect(page)
    singles, tiles = [], []
    infos = page.get_image_info(xrefs=True); odd = [i for i in infos if not i.get("xref")]
    if odd:
        lost = _not_drawn(page, odd); infos = [i for i in infos if not any(i is k for k in lost)]
    for info in infos:
        r = pymupdf.Rect(info["bbox"])
        vis = r & pr
        if vis.is_empty or r.width * r.height > pr.width * pr.height * 0.6:  # พื้นหลัง/หน้าสแกน
            continue
        if min(r.width, r.height) < TILE:
            tiles.append(r)
        else:
            singles.append(ImgObj(pymupdf.Rect(r), [pymupdf.Rect(r)], info.get("xref") or 0, matrix=tuple(info["transform"])))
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
    if objs:
        log, spans = page.get_bboxlog(), _text_spans(page)
        for o in objs:
            o.layer = _layer(log, spans, o.parts, o.rect)
    return objs


def _not_drawn(page: pymupdf.Page, infos: list) -> list:
    """รูปที่หน้าไม่ได้วาดเอง: เป็นแค่หน้ากากความจางของเงากล่อง (Edge/Chrome พิมพ์เป็น PDF) หรือลายที่ใช้ระบายสี.
    เลือกเป็น 'รูป' ไม่ได้ เพราะไม่มีคำสั่งวาดรูปให้ย้ายหรือลบ — กล่องที่ใช้มันเลือกได้ผ่าน area.pick_at."""
    from . import area
    try:
        marks = [m for m in area.Sheet(page).marks if m.kind in ("image", "form")]
    except Exception:
        return []
    same = lambda m, b: m.kind == "form" or max(abs(p - q) for p, q in zip(m.full, b)) < 1
    return [i for i in infos if not any(area._near(m.box, i["bbox"], 1) and same(m, i["bbox"]) for m in marks)]


# ------------------------------------------------------------------ ลำดับชั้น: หน้า/หลังข้อความ
def _text_spans(page) -> list:
    """(ลำดับการวาด, กรอบตัวอักษร) ของข้อความที่มองเห็น (ข้ามข้อความล่องหนจาก OCR)."""
    try:
        out = []
        for t in page.get_texttrace():
            if t.get("type") == 3:
                continue
            for c in t["chars"]:  # รายตัวอักษร: span เดียวอาจคลุมหลายบรรทัด
                r = pymupdf.Rect(c[3])
                if c[0] > 32 and not r.is_empty:
                    out.append((t["seqno"], r))
        return out
    except Exception:
        return []


def _near(a, b, tol=0.6) -> bool:
    return abs(a[0] - b[0]) < tol and abs(a[1] - b[1]) < tol and abs(a[2] - b[2]) < tol and abs(a[3] - b[3]) < tol


def _layer(log, spans, parts, rect):
    want = [tuple(p) for p in parts]
    idx = [i for i, (t, r) in enumerate(log) if t == "fill-image" and any(_near(r, w) for w in want)]
    if not idx:
        return None
    over = [sq for sq, r in spans if (r & rect).get_area() > 0.3 * max(r.get_area(), 1e-6)]
    if not over:
        return None
    before = any(sq < min(idx) for sq in over)
    after = any(sq > max(idx) for sq in over)
    return "back" if after and not before else "front"


def _inv(m):
    a, b, c, d, e, f = m
    det = a * d - b * c
    return (d / det, -b / det, -c / det, a / det, (c * f - d * e) / det, (b * e - a * f) / det)


_PATH = {"m", "l", "c", "v", "y", "h", "re"}
_PAINT = {"f", "F", "f*", "B", "B*", "b", "b*", "S", "s", "n"}


def _gs_blocks(page, name) -> bool:
    """ExtGState ที่ทำให้รูปจาง/ผสมสี -> ห้ามแทรกรูปในช่วงนั้น."""
    o = _M.pdf_dict_gets(_M.pdf_dict_gets(resources(page), "ExtGState"), name)      # ทะเบียนอาจอยู่ที่ส่วนกลางของไฟล์ ไม่ใช่ในตัวหน้า
    ca, mode = _M.pdf_dict_gets(o, "ca"), _M.pdf_dict_gets(o, "BM")
    return bool(ca.m_internal and _M.pdf_to_real(ca) < 1 or _M.pdf_is_dict(_M.pdf_dict_gets(o, "SMask")) or _M.pdf_is_array(mode) or _M.pdf_to_name(mode) not in ("", "Normal", "Compatible"))


def _slots(page, ops, dst):
    """ตำแหน่งที่แทรกรูปได้ปลอดภัย: นอก BT/ET, ไม่อยู่กลางเส้น, clip ครอบรูปทั้งรูป, ไม่มีความโปร่งใสค้าง.
    คืน [(index, ctm)]."""
    tm = page.transformation_matrix
    ctm, clip, bad, path = (1, 0, 0, 1, 0, 0), None, False, []
    stack, bt, out = [], 0, []
    for k, (operands, op) in enumerate(ops):
        name = str(op)
        if bt == 0 and not path and not bad and (clip is None or clip.contains(dst)):
            out.append((k, ctm))
        if name == "q":
            stack.append((ctm, clip, bad))
        elif name == "Q":
            if stack:
                ctm, clip, bad = stack.pop()
        elif name == "cm":
            ctm = _matmul(tuple(float(x) for x in operands), ctm)
        elif name == "BT":
            bt += 1
        elif name == "ET":
            bt = max(0, bt - 1)
        elif name == "gs":
            bad = bad or _gs_blocks(page, str(operands[0])[1:])
        elif name in _PATH:
            v = [float(x) for x in operands]
            pts = [(v[0], v[1]), (v[0] + v[2], v[1] + v[3])] if name == "re" else list(zip(v[0::2], v[1::2]))
            path += [pymupdf.Point(x * ctm[0] + y * ctm[2] + ctm[4], x * ctm[1] + y * ctm[3] + ctm[5]) * tm for x, y in pts]
        elif name in ("W", "W*"):
            if path:
                r = pymupdf.Rect(min(p.x for p in path), min(p.y for p in path), max(p.x for p in path), max(p.y for p in path))
                clip = r if clip is None else clip & r
        elif name in _PAINT:
            path = []
    if bt == 0 and not path:
        out.append((len(ops), ctm))
    return out


def object_at(objs: list[ImgObj], pt: pymupdf.Point) -> ImgObj | None:
    hits = [o for o in objs if o.rect.contains(pt)]
    return min(hits, key=lambda o: o.rect.width * o.rect.height) if hits else None


# ------------------------------------------------------------------ ลบคำสั่งวาดรูปแบบเจาะจง
def _matmul(a, b):
    return (a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3],
            a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3],
            a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5])


def remove_images(page: pymupdf.Page, parts: list[pymupdf.Rect], tol: float = 0.05) -> int:
    """ลบคำสั่งวาดรูป (Do / รูปในบรรทัด) ที่กรอบตรงกับ parts — สิ่งอื่นบนหน้าไม่ถูกแตะ (รวมรูปทรงที่วาดทับ: ดู drawn.take)."""
    return drawn.take(page, parts, tol, whole=False).count


def _reload(page):
    """MuPDF แคชเนื้อหาหน้าเดิมไว้ ต้องโหลดใหม่หลัง set_contents."""
    doc, n = page.parent, page.number
    try:
        return doc.reload_page(page)
    except AssertionError:   # มีตัวอ้างอิงหน้านี้ค้างอยู่ที่อื่น -> เก็บกวาดแล้วโหลดใหม่
        import gc
        gc.collect()
        return doc[n]


def _solo(page: pymupdf.Page, obj: ImgObj) -> pymupdf.Page:
    """สำเนาหน้าที่เหลือแต่รูปนี้ (ไม่มีข้อความ เส้น คอมเมนต์ รูปอื่น): หน้าตาตามที่ตาเห็นจริง รวมส่วนที่ถูกตัด/จาง."""
    tmp = pymupdf.open()
    insert_pages(tmp, page.parent, from_page=page.number, to_page=page.number, annots=False, widgets=False)
    tp = tmp[0]
    erase_rects(tp, [tp.rect], images=pymupdf.PDF_REDACT_IMAGE_NONE,         # ลบข้อความและเส้นในสำเนา
                graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED, text=pymupdf.PDF_REDACT_TEXT_REMOVE)
    own = {(round(r.x0, 1), round(r.y0, 1), round(r.x1, 1), round(r.y1, 1)) for r in obj.parts}
    others = [pymupdf.Rect(i["bbox"]) for i in tp.get_image_info()
              if (round(i["bbox"][0], 1), round(i["bbox"][1], 1), round(i["bbox"][2], 1), round(i["bbox"][3], 1)) not in own
              and pymupdf.Rect(i["bbox"]).intersects(obj.rect)]
    if others and remove_images(tp, others):
        tp = _reload(tp)
    tp._keep = tmp                     # หน้าอยู่ได้เท่าที่เอกสารสำเนายังเปิด
    return tp


def _render_parts(page: pymupdf.Page, obj: ImgObj, dpi: int = 300, alpha: bool = True) -> pymupdf.Pixmap:
    """ภาพของรูปที่ประกอบจากหลายชิ้น — เฉพาะชิ้นของรูปนี้ พื้นโปร่งใส."""
    return _solo(page, obj).get_pixmap(clip=obj.rect, dpi=dpi, alpha=alpha, annots=False)


def _face(page: pymupdf.Page, r: pymupdf.Rect) -> bytes:
    """ภาพย่อ 12x12 ของกรอบ r (ใช้เทียบหน้าตารูปก่อน-หลังย้าย ขนาดต่างกันได้)."""
    kx, ky = 48 / max(r.width, 1e-3), 48 / max(r.height, 1e-3)
    pix = page.get_pixmap(matrix=pymupdf.Matrix(kx, 0, 0, ky, -r.x0 * kx, -r.y0 * ky), clip=r, alpha=False, annots=False)
    pix.shrink(2)
    return pix.samples


def _put_image(page: pymupdf.Page, obj: ImgObj, dst: pymupdf.Rect):
    """วางรูปเดี่ยวที่กรอบ dst โดยคงการหมุน/กลับด้าน/เอียงเดิม (insert_image วางตรงเสมอ รูปที่เคยหมุนจะหมุนกลับ). คืนหน้าที่โหลดใหม่."""
    page.insert_image(dst, xref=obj.xref, keep_proportion=False)
    if obj.matrix:
        a, b, c, d, e, f = obj.matrix
        if a <= 0 or d <= 0 or abs(b) > 1e-3 * a or abs(c) > 1e-3 * d:      # ไม่ได้วางตรงๆ
            m = (pymupdf.Matrix(1, 0, 0, -1, 0, 1) * pymupdf.Matrix(*obj.matrix) * obj.rect.torect(dst)
                 * ~page.transformation_matrix)                              # กรอบ 1x1 ของ PDF มีแถวบนของรูปอยู่ที่ y = 1
            x = page.get_contents()[-1]
            old = page.parent.xref_stream(x)
            page.parent.update_stream(x, re.sub(rb"[-\d.e ]+ cm", " ".join(f"{v:.5f}" for v in m).encode() + b" cm", old, count=1))
    return _reload(page)


def _send_back(page, dst):
    """ย้ายคำสั่งวาดรูปที่เพิ่งเพิ่ม (ท้ายสุด) ไปไว้ช้าที่สุดที่ยังอยู่ก่อนข้อความที่ทับกัน
    -> อยู่หลังข้อความ แต่ยังอยู่หน้าพื้นหลัง/กรอบตาราง. คืนหน้าที่โหลดใหม่."""
    import pikepdf
    doc = page.parent
    pdf = pikepdf.new()
    ops = list(pikepdf.parse_content_stream(pikepdf.Stream(pdf, page.read_contents())))
    last = [str(o[1]) for o in ops[-4:]]
    if last[-3:] == ["q", "Do", "Q"]:                     # วางทั้งชิ้น (drawn.put): ไม่มี cm ของตัวเอง
        ops.insert(-2, ([1, 0, 0, 1, 0, 0], pikepdf.Operator("cm")))
    elif last != ["q", "cm", "Do", "Q"]:
        return page
    group, rest = ops[-4:], ops[:-4]
    slots = _slots(page, rest, dst)
    end_ctm = slots[-1][1] if slots and slots[-1][0] == len(rest) else (1, 0, 0, 1, 0, 0)
    g_cm = _matmul(tuple(float(x) for x in group[1][0]), end_ctm)
    x = doc.get_new_xref(); doc.update_object(x, "<<>>")

    def build(k):
        i, ctm = slots[k]
        cm = _matmul(g_cm, _inv(ctm))
        ins = [group[0], (list(cm), pikepdf.Operator("cm")),
               group[2], group[3]]
        heavy.put(doc, x, pikepdf.unparse_content_stream(rest[:i] + ins + rest[i:]))
        page.set_contents(x)
        return _reload(page)

    def ok(pg):
        log, spans = pg.get_bboxlog(), _text_spans(pg)
        idx = [i for i, (t, r) in enumerate(log) if t == "fill-image" and _near(r, tuple(dst), 1.0)]
        if not idx:
            return False
        return not any(sq < idx[-1] for sq, r in spans if (r & dst).get_area() > 0.3 * max(r.get_area(), 1e-6))

    lo, hi = 0, len(slots) - 1          # หา k มากสุดที่ข้อความที่ทับกันยังวาดทีหลังรูป
    if hi < 0:
        return page
    while lo < hi:
        mid = (lo + hi + 1) // 2
        page = build(mid)
        if ok(page):
            lo = mid
        else:
            hi = mid - 1
    return build(lo)


def fit_rect(box: pymupdf.Rect, w: float, h: float) -> pymupdf.Rect:
    """กรอบขนาดสัดส่วน w:h ที่ใหญ่สุดในกล่อง box (กึ่งกลาง)."""
    s = min(box.width / w, box.height / h)
    cx, cy = (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2
    return pymupdf.Rect(cx - w * s / 2, cy - h * s / 2, cx + w * s / 2, cy + h * s / 2)


def render_object(page: pymupdf.Page, obj: ImgObj, dpi: int = 300, alpha: bool = True, whole: bool = False) -> pymupdf.Pixmap:
    """ภาพของรูปนี้อย่างเดียว (ไม่มีข้อความ/เส้นทับ) พื้นโปร่งใส (alpha=False = พื้นขาว) — ใช้คัดลอก/บันทึก/OCR.
    whole = รวมรูปทรงที่เป็นชิ้นเดียวกับรูป (กล่องที่มีเงา)."""
    if whole:
        tmp = pymupdf.open(); insert_pages(tmp, page.parent, from_page=page.number, to_page=page.number, annots=False, widgets=False)
        got = drawn.take(tmp[0], obj.parts, lift="all")
        if got.top:
            return got.top[0].get_pixmap(clip=obj.rect, dpi=dpi, alpha=alpha, annots=False)
    return _render_parts(page, obj, dpi, alpha)


def place_object(page: pymupdf.Page, obj: ImgObj, dst: pymupdf.Rect, front: bool | None = None,
                 stream: bytes | None = None, swap: bool = False):
    """ย้าย/ย่อ/ขยายรูปไปที่ dst และจัดชั้น (front=None คงชั้นเดิม). stream = แทนที่ด้วยรูปใหม่ (พอดีกรอบเดิม คงสัดส่วน).
    รูปทรงที่วาดทับรูป (กล่องที่มีเงา) ไปด้วยกัน; swap = ผู้ใช้เลือกรูปอื่นมาแทนทั้งชิ้น รูปทรงเดิมไม่เหลือ.
    คืน (หน้าที่โหลดใหม่ หรือ None ถ้าทำไม่ได้, ผล: "front" | "back" | "hidden" | None ไม่ทับข้อความ)."""
    if front is None:
        front = obj.layer != "back"
    if stream is not None:
        stream, turn, w, h, _dpi = photo(stream)
        dst = fit_rect(dst, w, h)
    was = _solo(page, obj) if stream is None else None
    got = drawn.take(page, obj.parts, lift="all" if stream is None else "" if swap else "shape")
    if not got.count:
        return None, None
    page = _reload(page)
    if stream is not None:
        page.insert_image(dst, stream=stream, keep_proportion=False, rotate=turn)
        if got.top:
            drawn.put(page, got.top, obj.rect, obj.rect)
    elif got.top:
        drawn.put(page, got.top, obj.rect, dst)
    elif obj.xref:
        page = _put_image(page, obj, dst)
        new = _face(_solo(page, ImgObj(dst, [dst], obj.xref)), dst)
        if max(abs(p - q) for p, q in zip(_face(was, obj.rect), new)) > 24:      # รูปถูกตัดขอบ/จาง/เป็นแม่พิมพ์สี: วางตามภาพที่ตาเห็นแทน
            remove_images(page, [dst], tol=0.5)
            page, obj = _reload(page), ImgObj(obj.rect, obj.parts)
    if stream is None and not obj.xref and not got.top:
        page.insert_image(dst, pixmap=was.get_pixmap(clip=obj.rect, dpi=300, alpha=True, annots=False), keep_proportion=False)
    page = _reload(page)
    if not front:
        page = _send_back(page, dst)
        # ตรวจว่ายังมองเห็น (ถ้ามีพื้นทึบวาดทับ รูปจะหายไปทั้งรูป) -> กลับไปไว้หน้าข้อความ
        objs = image_objects(page)
        me = min(objs, key=lambda o: max(abs(o.rect.x0 - dst.x0), abs(o.rect.y0 - dst.y0),
                                         abs(o.rect.x1 - dst.x1), abs(o.rect.y1 - dst.y1)), default=None)
        if me is not None and not _visible(page, me):
            pg, _ = place_object(page, me, dst, True)
            return pg, "hidden"
    objs = image_objects(page)
    me = next((o for o in objs if _near(tuple(o.rect), tuple(dst), 1.0)), None)
    return page, me.layer if me else None


def _camera_turn(data: bytes) -> int:
    """ทิศที่มือถือ/กล้องเขียนไว้ในไฟล์รูป (EXIF) เป็นเลขของ MuPDF: 1 ตรง, 2-4 หมุน 90/180/270, 5-8 กลับซ้ายขวาด้วย."""
    mu = pymupdf.mupdf
    return max(1, mu.fz_image_orientation(mu.fz_new_image_from_buffer(mu.fz_new_buffer_from_copied_data(data))))


def readable(data: bytes) -> bytes:
    """ข้อมูลรูปแบบที่ MuPDF อ่านได้. WebP (รูปที่บันทึกจากเว็บ/แชต) MuPDF ไม่รู้จัก: ให้ Qt อ่านแล้วเก็บเป็น PNG (ความใสอยู่ครบ)."""
    try:
        pymupdf.Pixmap(data)
        return data
    except Exception:
        from PySide6.QtCore import QBuffer, QIODevice
        from PySide6.QtGui import QImage
        im, buf = QImage.fromData(data), QBuffer(); buf.open(QIODevice.WriteOnly)
        if im.isNull() or not im.save(buf, "PNG"):
            raise
        return bytes(buf.data())


def photo_pixmap(data: bytes) -> pymupdf.Pixmap:
    """ภาพตามที่ตาเห็นในโปรแกรมดูรูป (หมุนตาม EXIF แล้ว) ขนาดพิกเซลเท่าเดิม."""
    data = readable(data)
    im, turn = pymupdf.Pixmap(data), _camera_turn(data)
    if turn == 1:
        return im
    w, h = (im.width, im.height) if turn in (3, 5, 7) else (im.height, im.width)
    d = pymupdf.open(stream=data, filetype="jpg"); r = d[0].rect
    out = d[0].get_pixmap(matrix=pymupdf.Matrix(w / r.width, h / r.height), alpha=False)
    out.set_dpi(im.xres or 96, im.yres or 96)
    return out


def photo(data: bytes) -> tuple[bytes, int, int, int, int]:
    """(ข้อมูล, องศาที่ต้องหมุนตอนวาง, กว้าง, สูง, dpi) ตามที่ตาเห็น. รูปจากมือถือเก็บพิกเซลตะแคงแล้วบอกทิศไว้ใน EXIF:
    PDF ไม่รู้จัก EXIF วางตรง ๆ จะตะแคง. ข้อมูลรูปเดิมใช้ต่อทั้งก้อน (ไฟล์ไม่บวม) ยกเว้นรูปกลับซ้ายขวา (พบน้อยมาก)."""
    data = readable(data)
    im, turn = pymupdf.Pixmap(data), _camera_turn(data)
    if turn > 4:
        im = photo_pixmap(data); data, turn = im.tobytes("jpg", jpg_quality=95), 1
    w, h = (im.height, im.width) if turn in (2, 4) else (im.width, im.height)
    return data, (turn - 1) * 90, w, h, im.xres or 0


def paste_image(page: pymupdf.Page, stream: bytes, dst: pymupdf.Rect, turn: int = 0):
    """วางรูปใหม่ (หน้าข้อความ). turn = องศาจาก photo(). คืนหน้าที่โหลดใหม่."""
    page.insert_image(dst, stream=stream, keep_proportion=False, rotate=turn)
    return _reload(page)


def glance(page, rect) -> bytes:
    """ภาพย่อของกรอบนี้บนหน้า ไว้เทียบก่อน-หลังด้วย unlike()."""
    clip = pymupdf.Rect(rect) & page.rect
    return b"" if clip.is_empty else page.get_pixmap(clip=clip, dpi=36, alpha=False).samples


def unlike(a: bytes, b: bytes) -> bool:
    """ตาเห็นต่างกันไหม (จางกว่านี้มองไม่ออก)."""
    if not a or len(a) != len(b):
        return True
    diff = sum(1 for i in range(0, len(a), 3) if abs(a[i] - b[i]) + abs(a[i + 1] - b[i + 1]) + abs(a[i + 2] - b[i + 2]) > 24)
    return diff > max(2, len(a) // 3 * 0.003)


def _visible(page, obj) -> bool:
    """เทียบภาพจริงกับภาพเมื่อไม่มีรูปนี้: ถ้าเหมือนกันแปลว่าถูกบังมิด."""
    a = glance(page, obj.rect)
    tmp = pymupdf.open()
    insert_pages(tmp, page.parent, from_page=page.number, to_page=page.number)
    tp = tmp[0]
    if not drawn.take(tp, obj.parts).count:
        return True
    return unlike(a, glance(_reload(tp), obj.rect))


def move_object(page: pymupdf.Page, obj: ImgObj, dst: pymupdf.Rect):
    """ย้าย/ย่อ/ขยายรูปไปที่กรอบ dst (คงชั้นเดิม). คืนหน้าที่โหลดใหม่ หรือ None ถ้าลบรูปเดิมไม่ได้."""
    return place_object(page, obj, dst)[0]


def delete_object(page: pymupdf.Page, obj: ImgObj):
    """ลบรูป พร้อมรูปทรงที่เป็นชิ้นเดียวกัน. คืนหน้าที่โหลดใหม่ หรือ None."""
    return _reload(page) if drawn.take(page, obj.parts).count else None


# ------------------------------------------------------------------ ความละเอียดรูป
def pixel_size(page: pymupdf.Page, obj: ImgObj) -> tuple[int, int] | None:
    """ขนาดรูปจริง (พิกเซล) ของรูปเดี่ยว — รูปที่ประกอบจากหลายชิ้นคืน None."""
    if not obj.xref:
        return None
    try:
        doc = page.parent
        w, h = (int(doc.xref_get_key(obj.xref, k)[1]) for k in ("Width", "Height"))
        return (h, w) if obj.matrix and abs(obj.matrix[1]) > abs(obj.matrix[0]) else (w, h)       # วางแบบหมุน 90°: นับตามแนวที่เห็น
    except Exception:
        return None


def effective_dpi(page: pymupdf.Page, obj: ImgObj) -> float | None:
    """ความละเอียดที่เห็นจริงบนกระดาษ (จุดต่อนิ้ว) = พิกเซล ÷ ขนาดที่วาง."""
    px = pixel_size(page, obj)
    if not px or obj.rect.width <= 0:
        return None
    return px[0] / (obj.rect.width / 72)


def encode_image(pix: pymupdf.Pixmap, quality: int = 88) -> bytes:
    """ภาพถ่าย/ภาพทึบ = JPEG (ไฟล์เล็ก), มีส่วนโปร่งใส = PNG (เก็บความโปร่งใส)."""
    if pix.alpha:
        a = pix.samples[pix.n - 1::pix.n]
        if min(a, default=255) < 250:
            return pix.tobytes("png")
        pix = pymupdf.Pixmap(pix, 0)   # ทึบทั้งรูป: ตัดช่องโปร่งใสทิ้ง
    if pix.colorspace and pix.colorspace.n not in (1, 3):
        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
    return pix.tobytes("jpeg", jpg_quality=quality)


def resample_object(page: pymupdf.Page, obj: ImgObj, dpi: int):
    """ลดความละเอียดรูปเหลือ dpi (ขนาดบนกระดาษเท่าเดิม, ชั้นเดิม). คืน (หน้าที่โหลดใหม่ | None, ขนาดไฟล์รูปใหม่ bytes)."""
    pix = _render_parts(page, obj, dpi, alpha=True)
    data = encode_image(pix)
    pg, _ = place_object(page, obj, obj.rect, None, stream=data)
    return pg, len(data)
