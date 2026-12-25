"""หน้า PDF -> คำสั่งวาดแบบลายเส้น (ตัวอักษร เส้น กรอบ) สำหรับส่งเครื่องพิมพ์.

ทำไม: ส่งทั้งหน้าเป็นภาพ = ขอบตัวอักษรเป็นสีเทา เครื่องพิมพ์แสดงสีเทาด้วยเม็ดจุด ตัวหนังสือจึงเบลอ
ส่งเป็นลายเส้น = เครื่องพิมพ์ลงหมึกดำเต็มที่ความละเอียดของมันเอง (แบบเดียวกับ Acrobat / Foxit)

ใช้รูปร่างตัวอักษรจาก MuPDF (ตัวเดียวกับที่วาดบนจอ) ไม่ใช้ฟอนต์ของ Windows -> ภาษาไทยไม่เพี้ยน
ส่วนที่เป็นลายเส้นไม่ได้ (โปร่งใส ไล่สี ลวดลาย ฟอนต์แบบรูป) คืนเป็น 'กรอบภาพ' ให้ผู้เรียกวาดเป็นภาพทับ
"""
from __future__ import annotations

import time

import pymupdf
from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPainterPathStroker, QTransform

mupdf = pymupdf.mupdf
MAX_STEPS = 150_000       # แบบแปลน/กราฟที่มีเส้นนับแสน: เลิกแปลง ใช้ภาพแทน (ช้าและไฟล์คิวพิมพ์ใหญ่)
MAX_SECONDS = 6.0
CHUNK = 40                # ตัวอักษรต่อ 1 คำสั่งวาด (ไดรเวอร์เก่ารับลายเส้นยาวมากไม่ได้)
BLACK = ((0, 0, 0),) * 2
WHITE = ((255, 255, 255),) * 2


def _qt(m) -> QTransform:
    return QTransform(m.a, m.b, m.c, m.d, m.e, m.f)


def _rect(r) -> QRectF:
    return QRectF(QPointF(max(-1e6, r.x0), max(-1e6, r.y0)), QPointF(min(1e6, r.x1), min(1e6, r.y1)))


class _Walker(mupdf.FzPathWalker2):
    """อ่านเส้นของ MuPDF ลง QPainterPath."""

    def __init__(self):
        super().__init__()
        self.use_virtual_moveto(); self.use_virtual_lineto(); self.use_virtual_curveto(); self.use_virtual_closepath()
        self.path = QPainterPath(); self.steps = 0

    def moveto(self, ctx, x, y):
        self.path.moveTo(x, y); self.steps += 1

    def lineto(self, ctx, x, y):
        self.path.lineTo(x, y); self.steps += 1

    def curveto(self, ctx, a, b, c, d, e, f):
        self.path.cubicTo(a, b, c, d, e, f); self.steps += 1

    def closepath(self, ctx):
        self.path.closeSubpath()

    def read(self, fz_path) -> QPainterPath:
        self.path = QPainterPath()
        mupdf.fz_walk_path(fz_path, self, self.m_internal)
        return self.path


class Glyphs:
    """รูปร่างตัวอักษรที่อ่านแล้ว ใช้ซ้ำได้ทั้งงานพิมพ์ (ถือฟอนต์ไว้ด้วย: ที่อยู่ในหน่วยความจำจะไม่ถูกใช้ซ้ำ)."""

    def __init__(self):
        self.walker = _Walker(); self.fonts = {}; self.paths = {}

    def get(self, font, gid):
        key = font.m_internal_value()
        if key not in self.fonts:
            self.fonts[key] = font, bool(mupdf.ll_fz_font_t3_procs(font.m_internal))
        if self.fonts[key][1]:
            return None                         # ฟอนต์แบบรูป (Type 3): ไม่มีลายเส้น
        p = self.paths.get((key, gid))
        if p is None:
            try:
                o = mupdf.fz_outline_glyph(font, gid, mupdf.FzMatrix())
                p = self.walker.read(o) if o.m_internal else QPainterPath()
            except Exception:
                p = QPainterPath()              # ถ้าเป็นตัวที่มองเห็นได้จริง ขั้นตรวจเทียบภาพจะจับได้
            p.setFillRule(Qt.WindingFill)
            self.paths[key, gid] = p
        return p


DRAWS = ("fill_path", "stroke_path", "fill_text", "stroke_text", "fill_shade", "fill_image", "fill_image_mask")
NESTS = ("clip_path", "clip_stroke_path", "clip_text", "clip_stroke_text", "clip_image_mask", "pop_clip", "begin_mask", "end_mask",
         "begin_group", "end_group", "begin_tile", "end_tile")


class _Upto(mupdf.FzDevice2):
    """ส่งคำสั่งวาดต่อไปให้อุปกรณ์จริง แค่ count คำสั่งแรก (ภาพพื้นหลังที่ยังไม่มีตัวหนังสือซึ่งวาดทีหลัง)."""

    def __init__(self, target, count: int):
        super().__init__()
        self.target, self.left = target, count
        for n in DRAWS + NESTS + ("set_default_colorspaces",):
            getattr(self, "use_virtual_" + n)()


def _forward(name):
    # ตัวเรียกชั้นล่างสุด: รับตัวชี้สีที่ MuPDF ส่งมาได้ตรงๆ (ตัวครอบของ Python ต้องการ list)
    fn = getattr(mupdf._mupdf, {"begin_tile": "ll_fz_begin_tile_tid", "end_mask": "ll_fz_end_mask_tr"}.get(name, "ll_fz_" + name))

    def f(self, ctx, *a):
        if name in DRAWS:
            self.left -= 1
            if self.left < 0:
                return None
        return fn(self.target.m_internal, *a)
    return f


for _n in DRAWS + NESTS + ("set_default_colorspaces",):
    setattr(_Upto, _n, _forward(_n))


class _Reader(mupdf.FzDevice2):
    """อุปกรณ์วาดของ MuPDF ที่จดคำสั่งไว้แทนการวาด. ops = [(ชนิด, ข้อมูล, สี, ตัวตัดขอบ, กรอบ)] หน่วยเป็น pt ของหน้า.
    hard = [[กรอบที่ต้องเป็นภาพ, ลำดับใน ops, จำนวนคำสั่งวาดที่ผ่านมาแล้ว]]"""

    def __init__(self, page_rect: QRectF, glyphs: Glyphs):
        super().__init__()
        for n in DRAWS + NESTS:
            getattr(self, "use_virtual_" + n)()
        self.draws = 0
        self.page = page_rect; self.glyphs = glyphs; self.walker = _Walker()
        self.ops, self.hard, self.stack = [], [], []
        self.dead = 0; self.error = None; self.colors = {}; self.t0 = time.monotonic(); self.full = False

    # ---- สถานะ
    def _clip_box(self) -> QRectF:
        r = self.page
        for kind, path, box in self.stack:
            if box is not None:
                r = r.intersected(box)
        return r

    def _skip(self) -> bool:
        if not self.full and (self.walker.steps + self.glyph_count() > MAX_STEPS or time.monotonic() - self.t0 > MAX_SECONDS):
            self.full = True
        return self.full or self.dead > 0

    def glyph_count(self):
        return len(self.ops) * 4

    def _push(self, kind, path=None, box=None):
        self.stack.append((kind, path, box)); self.dead += kind == "dead"

    def _pop(self):
        if self.stack and self.stack.pop()[0] == "dead":
            self.dead -= 1
            if self.dead == 0 and self.hard:
                self.hard[-1][2] = self.draws       # เนื้อหาข้างในจบตรงนี้

    def _hard(self, box: QRectF):
        """บริเวณที่ต้องเป็นภาพ."""
        if self.dead == 0:
            b = box.intersected(self._clip_box())
            if b.width() > 0 and b.height() > 0:
                self.hard.append([b, len(self.ops), self.draws])

    def _add(self, kind, data, color, box: QRectF):
        lim = self._clip_box()
        if not box.intersects(lim) and not (box.width() <= 0 or box.height() <= 0):
            return
        clips = [(p, b) for k, p, b in self.stack if k == "clip" and not (p is None and b.contains(box))]
        self.ops.append((kind, data, color, clips, box))

    def _color(self, cs, color):
        """-> (สีที่พิมพ์, สีบนจอ). หมึกดำล้วน (CMYK 0,0,0,K) บนจอเป็นเทาเข้ม แต่พิมพ์เป็นดำแท้ ไม่ให้ต้องใช้เม็ดจุด."""
        if not cs:
            return BLACK
        c = mupdf.FzColorspace(mupdf.ll_fz_keep_colorspace(cs))
        n = mupdf.fz_colorspace_n(c); v = tuple(mupdf.floats_getitem(color, i) for i in range(n))
        key = c.m_internal_value(), v
        if key not in self.colors:
            seen = mupdf.fz_convert_color(c, color, mupdf.fz_device_rgb(), mupdf.FzColorspace(), mupdf.FzColorParams())[:3]
            ink = (1 - v[3],) * 3 if n == 4 and mupdf.fz_colorspace_is_cmyk(c) and max(v[:3]) <= 0.001 else seen
            self.colors[key] = tuple(tuple(max(0, min(255, round(x * 255))) for x in rgb) for rgb in (ink, seen))
        return self.colors[key]

    # ---- เส้นและกรอบ
    def _path(self, path) -> QPainterPath:
        return self.walker.read(mupdf.FzPath(mupdf.ll_fz_keep_path(path)))

    def fill_path(self, ctx, path, even_odd, ctm, cs, color, alpha, params):
        self.draws += 1
        if self._skip():
            return
        p = _qt(ctm).map(self._path(path)); p.setFillRule(Qt.OddEvenFill if even_odd else Qt.WindingFill)
        if alpha < 0.999:
            return self._hard(p.boundingRect())
        if p.elementCount():
            self._add("fill", p, self._color(cs, color), p.boundingRect())

    @staticmethod
    def _pen(stroke, ctm):
        """-> (ตัวสร้างขอบเส้น, ความหนาเป็น pt). ความหนา 0 = เส้นบางที่สุดที่เครื่องพิมพ์ทำได้."""
        s = QPainterPathStroker(); w = stroke.linewidth
        s.setCapStyle({1: Qt.RoundCap, 2: Qt.SquareCap}.get(stroke.start_cap, Qt.FlatCap))
        s.setJoinStyle({1: Qt.RoundJoin, 2: Qt.BevelJoin}.get(stroke.linejoin, Qt.SvgMiterJoin))
        s.setMiterLimit(max(1.0, stroke.miterlimit))
        if stroke.dash_len:
            d = [max(0.0, mupdf.floats_getitem(stroke.dash_list, i)) for i in range(stroke.dash_len)]
            if len(d) % 2:
                d *= 2
            if sum(d) > 0:
                k = w or 1.0
                s.setDashPattern([max(1e-3, x / k) for x in d]); s.setDashOffset(stroke.dash_phase / k)
        return s, w

    def _stroke(self, p: QPainterPath, stroke, ctm, cs, color, alpha):
        t = _qt(ctm); pen, w = self._pen(stroke, ctm); k = abs(t.determinant()) ** .5 or 1.0
        box = t.mapRect(p.boundingRect()); g = max(w * k, 0.5) * (stroke.miterlimit if stroke.linejoin == 0 and p.elementCount() > 2 else 1)
        if alpha < 0.999:
            g = max(w * k, 0.5); return self._hard(box.adjusted(-g, -g, g, g))
        self._add("stroke", (p, t, pen, w, k), self._color(cs, color), box.adjusted(-g, -g, g, g))

    def stroke_path(self, ctx, path, stroke, ctm, cs, color, alpha, params):
        self.draws += 1
        if not self._skip():
            p = self._path(path)
            if p.elementCount():
                self._stroke(p, stroke, ctm, cs, color, alpha)

    def clip_path(self, ctx, path, even_odd, ctm, scissor):
        if self._skip():
            return self._push("skip")
        p = _qt(ctm).map(self._path(path)); p.setFillRule(Qt.OddEvenFill if even_odd else Qt.WindingFill)
        box = p.boundingRect(); r = as_rect(p)
        self._push("clip", None if r is not None else p, box)

    def clip_stroke_path(self, ctx, path, stroke, ctm, scissor):
        self._dead_clip(lambda: mupdf.ll_fz_bound_path(path, stroke, ctm))

    def _dead_clip(self, bound):
        if not self._skip():
            self._hard(_rect(bound()))
        self._push("dead")

    def pop_clip(self, ctx):
        self._pop()

    # ---- ตัวอักษร
    def _runs(self, text, ctm):
        """-> (ฟอนต์แบบรูปอยู่ในนี้ไหม, [(ลายเส้น, ตำแหน่ง)])."""
        out = []; t = mupdf.FzMatrix(ctm); type3 = False
        node = text.head
        while node:
            span = mupdf.FzTextSpan(node); font = span.font(); m = span.trm(); count = node.len; node = node.next
            for i in range(count):
                it = span.items(i)
                if it.gid < 0:
                    continue
                g = self.glyphs.get(font, it.gid)
                if g is None:
                    type3 = True; break
                if g.elementCount():
                    out.append((g, QTransform(m.a, m.b, m.c, m.d, it.x, it.y)))
        return type3, out, _qt(t)

    def fill_text(self, ctx, text, ctm, cs, color, alpha, params):
        self.draws += 1
        if self._skip():
            return
        type3, gl, t = self._runs(text, ctm)
        if type3 or alpha < 0.999:
            return self._hard(_rect(mupdf.ll_fz_bound_text(text, None, ctm)).adjusted(-1, -1, 1, 1))
        rgb = self._color(cs, color)
        for k in range(0, len(gl), CHUNK):
            p = QPainterPath(); p.setFillRule(Qt.WindingFill)
            for g, m in gl[k:k + CHUNK]:
                p.addPath((m * t).map(g))
            self._add("text", p, rgb, p.boundingRect())

    def stroke_text(self, ctx, text, stroke, ctm, cs, color, alpha, params):
        self.draws += 1
        if self._skip():
            return
        type3, gl, _ = self._runs(text, ctm)
        if type3 or alpha < 0.999:
            return self._hard(_rect(mupdf.ll_fz_bound_text(text, stroke, ctm)).adjusted(-1, -1, 1, 1))
        for k in range(0, len(gl), CHUNK):
            p = QPainterPath()
            for g, m in gl[k:k + CHUNK]:
                p.addPath(m.map(g))
            self._stroke(p, stroke, ctm, cs, color, alpha)

    def clip_text(self, ctx, text, ctm, scissor):
        self._dead_clip(lambda: mupdf.ll_fz_bound_text(text, None, ctm))

    def clip_stroke_text(self, ctx, text, stroke, ctm, scissor):
        self._dead_clip(lambda: mupdf.ll_fz_bound_text(text, stroke, ctm))

    # ---- รูป
    def fill_image(self, ctx, image, ctm, alpha, params):
        self.draws += 1
        if self._skip():
            return
        t = _qt(ctm); box = t.mapRect(QRectF(0, 0, 1, 1)); img = mupdf.FzImage(mupdf.ll_fz_keep_image(image))
        if alpha < 0.999 or image.mask or not _straight(t):
            return self._hard(box)
        self._add("image", (img, t, None), None, box)

    def fill_image_mask(self, ctx, image, ctm, cs, color, alpha, params):
        """รูปแบบแม่พิมพ์ (แฟกซ์/สแกนขาวดำ): พื้นใต้รูปว่าง = วาดเป็นรูปทึบได้ ไม่ต้องใช้ความโปร่งใส."""
        self.draws += 1
        if self._skip():
            return
        t = _qt(ctm); box = t.mapRect(QRectF(0, 0, 1, 1))
        under = len(self.ops) > 3000 or any(o[4].intersects(box) and o[2] != WHITE for o in self.ops)
        if alpha < 0.999 or under or not _straight(t) or any(h[0].intersects(box) for h in self.hard):
            return self._hard(box)
        self._add("image", (mupdf.FzImage(mupdf.ll_fz_keep_image(image)), t, self._color(cs, color)), None, box)

    def clip_image_mask(self, ctx, image, ctm, scissor):
        if not self._skip():
            self._hard(_qt(ctm).mapRect(QRectF(0, 0, 1, 1)))
        self._push("dead")

    # ---- โปร่งใส ไล่สี ลวดลาย
    def fill_shade(self, ctx, shade, ctm, alpha, params):
        self.draws += 1
        if not self._skip():
            self._hard(_rect(mupdf.ll_fz_bound_shade(shade, ctm)))

    def begin_mask(self, ctx, area, luminosity, cs, bc, params):
        if not self._skip():
            self._hard(_rect(area))
        self._push("dead")                      # end_mask ไม่ปิด: เนื้อหาหลังหน้ากากอยู่ต่อจนถึง pop_clip

    def end_mask(self, ctx, fn):
        pass

    def begin_group(self, ctx, area, cs, isolated, knockout, blendmode, alpha):
        plain = blendmode == 0 and alpha > 0.999 and not knockout
        if not plain and not self._skip():
            self._hard(_rect(area))
        self._push("skip" if plain else "dead")

    def end_group(self, ctx):
        self._pop()

    def begin_tile(self, ctx, area, view, xstep, ystep, ctm, *a):
        if not self._skip():
            self._hard(_rect(mupdf.ll_fz_transform_rect(area, ctm)))
        self._push("dead"); return 0

    def end_tile(self, ctx):
        self._pop()


def _straight(t: QTransform) -> bool:
    """รูปวางตรง (รวมหมุนทีละ 90 องศาและพลิก)."""
    e = 1e-3 * (abs(t.m11()) + abs(t.m12()) + abs(t.m21()) + abs(t.m22()))
    return (abs(t.m12()) <= e and abs(t.m21()) <= e) or (abs(t.m11()) <= e and abs(t.m22()) <= e)


def as_rect(p: QPainterPath) -> QRectF | None:
    """เส้นนี้เป็นสี่เหลี่ยมตั้งตรงรูปเดียวหรือไม่."""
    n = p.elementCount()
    if n not in (4, 5):
        return None
    e = [p.elementAt(i) for i in range(n)]
    if not e[0].isMoveTo() or any(not x.isLineTo() for x in e[1:]):
        return None
    q = [(x.x, x.y) for x in e]
    if n == 5 and (abs(q[4][0] - q[0][0]) > 1e-3 or abs(q[4][1] - q[0][1]) > 1e-3):
        return None
    a = all(abs(q[i][i % 2 == 0] - q[(i + 1) % 4][i % 2 == 0]) < 1e-3 for i in range(4))   # y x y x
    b = all(abs(q[i][i % 2 == 1] - q[(i + 1) % 4][i % 2 == 1]) < 1e-3 for i in range(4))   # x y x y
    return p.boundingRect() if a or b else None


def run(page: pymupdf.Page, dev, annots: bool, m=None):
    p = page.this if isinstance(page.this, mupdf.FzPage) else page.this.super()
    (mupdf.fz_run_page if annots else mupdf.fz_run_page_contents)(p, dev, m or mupdf.FzMatrix(), mupdf.FzCookie())


def read_page(page: pymupdf.Page, annots: bool, glyphs: Glyphs) -> _Reader:
    """จดคำสั่งวาดของหน้า. ผล: .ops, .hard, .full (ซับซ้อนเกินไป ใช้ภาพทั้งหน้า)."""
    dev = _Reader(QRectF(0, 0, page.rect.width, page.rect.height), glyphs)
    try:
        run(page, dev, annots)
        mupdf.fz_close_device(dev)
    except Exception as e:
        dev.error = e; dev.full = True
    return dev


# ------------------------------------------------------------------ วาด
def _image(fz_img, stencil, gray: bool) -> tuple[QImage, bool]:
    """-> (รูป, เป็นรูปขาวดำล้วนหรือไม่)."""
    pix = mupdf.fz_get_unscaled_pixmap_from_image(fz_img); bitonal = fz_img.bpc() == 1
    if stencil is not None:
        px = pymupdf.Pixmap("raw", pix)
        im = QImage(px.samples, px.width, px.height, px.stride, QImage.Format_Indexed8).copy()
        im.setColorTable([QColor(*(round(255 + (c - 255) * a / 255) for c in stencil)).rgb() for a in range(256)])
        im = im.convertToFormat(QImage.Format_RGB32); bitonal = True
    else:
        cs = pix.colorspace(); one = cs.m_internal and mupdf.fz_colorspace_is_gray(cs)
        want = mupdf.fz_device_gray() if gray or one else mupdf.fz_device_rgb()
        if pix.alpha() or not cs.m_internal or cs.m_internal_value() != want.m_internal_value():
            pix = mupdf.fz_convert_pixmap(pix, want, mupdf.FzColorspace(), mupdf.FzDefaultColorspaces(), mupdf.FzColorParams(), 0)
        px = pymupdf.Pixmap("raw", pix)
        im = QImage(px.samples, px.width, px.height, px.stride, QImage.Format_Grayscale8 if px.n == 1 else QImage.Format_RGB888).copy()
    return (im.convertToFormat(QImage.Format_Grayscale8) if gray else im), bitonal


def _snap(r: QRectF) -> QRectF:
    """ชิดจุดของเครื่องพิมพ์: เส้นตารางหนาเท่ากันทุกเส้น และไม่บางจนหาย."""
    def one(a, b):
        w = max(1, round(b - a))
        return (round((a + b - w) / 2), w) if w < 14 else (round(a), max(1, round(b) - round(a)))
    x, w = one(r.left(), r.right()); y, h = one(r.top(), r.bottom())
    return QRectF(x, y, w, h)


def _outline(op, m: QTransform) -> QPainterPath:
    """ขอบของเส้น เป็นพื้นที่ที่ลงหมึก (หน่วยจุดของเครื่องพิมพ์ บางสุด 1 จุด)."""
    p, t, pen, w, k = op; full = t * m; s = abs(full.determinant()) ** .5 or 1.0
    pen.setWidth(max(w, 1.0 / s)); pen.setCurveThreshold(0.2 / s)
    return full.map(pen.createStroke(p))


def _grid(op, m: QTransform):
    """เส้นตาราง/กรอบที่ตั้งตรงทั้งหมด -> สี่เหลี่ยมทีละเส้น (หนาเท่ากันทุกเส้น). เป็นเส้นแบบอื่น = None."""
    p, t, pen, w, k = op; full = t * m; s = abs(full.determinant()) ** .5 or 1.0
    if pen.dashPattern() or p.elementCount() > 4000:
        return None
    if any(p.elementAt(i).isCurveTo() for i in range(p.elementCount())):
        return None
    w = max(1.0, w * s); round_end = pen.capStyle() == Qt.RoundCap or pen.joinStyle() in (Qt.RoundJoin, Qt.BevelJoin)
    if round_end and w > 6:
        return None                             # ปลายมนที่มองเห็นได้
    out = []
    for poly in full.map(p).toSubpathPolygons():
        q = [poly.at(i) for i in range(poly.count())]
        q = [a for i, a in enumerate(q) if not i or abs(a.x() - q[i - 1].x()) + abs(a.y() - q[i - 1].y()) > 1e-6]
        if len(q) < 2:
            return None
        closed = poly.count() > 2 and poly.isClosed()
        for i in range(len(q) - 1):
            a, b = q[i], q[i + 1]; dx, dy = abs(a.x() - b.x()), abs(a.y() - b.y())
            if min(dx, dy) > 0.05:
                return None
            ea = w / 2 if closed or i > 0 or pen.capStyle() != Qt.FlatCap else 0
            eb = w / 2 if closed or i < len(q) - 2 or pen.capStyle() != Qt.FlatCap else 0
            if dx >= dy:
                if a.x() > b.x():
                    a, b, ea, eb = b, a, eb, ea
                out.append(QRectF(a.x() - ea, a.y() - w / 2, dx + ea + eb, w))
            else:
                if a.y() > b.y():
                    a, b, ea, eb = b, a, eb, ea
                out.append(QRectF(a.x() - w / 2, a.y() - ea, w, dy + ea + eb))
    return out


def _boxes(p: QPainterPath):
    """พื้นที่ทึบที่เป็นสี่เหลี่ยมล้วนและไม่ทับกัน -> ทีละรูป. มีรูปอื่นปนหรือเจาะรู = None."""
    n = p.elementCount()
    if n > 1000 or n % 5 and n != 4:
        return None
    out = []
    for poly in p.toSubpathPolygons():
        q = QPainterPath(); q.addPolygon(poly); r = as_rect(q)
        if r is None or any(r.intersects(x) for x in out):
            return None
        out.append(r)
    return out


def paint(p: QPainter, dev: _Reader, m: QTransform, gray: bool, snap: bool = True, start: int = 0, stop: int | None = None):
    """วาดคำสั่งที่จดไว้. m = จาก pt ของหน้าไปเป็นจุดของเครื่องพิมพ์. snap=False ใช้ตอนตรวจเทียบภาพ (สีแบบบนจอ)."""
    p.setPen(Qt.NoPen)
    for kind, data, colors, clips, box in dev.ops[start:stop]:
        if colors is not None:
            rgb = colors[0 if snap else 1]
            v = round(0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]); c = QColor(v, v, v) if gray else QColor(*rgb)
        path, rects, saved = None, None, False
        if kind == "stroke":
            rects = _grid(data, m); path = _outline(data, m) if rects is None else None
        elif kind != "image":
            path = m.map(data)
            if kind == "fill":
                rects = _boxes(path)
        if rects is not None and all(q is None for q, _ in clips):      # สี่เหลี่ยมตัดด้วยสี่เหลี่ยม: คำนวณเอง ไม่ต้องสั่งตัดขอบ
            for _, b in clips:
                b = m.mapRect(b)
                rects = [QRectF(QPointF(max(r.left(), b.left()), max(r.top(), b.top())),
                                QPointF(min(r.right(), b.right()), min(r.bottom(), b.bottom()))) for r in rects]
            rects = [r for r in rects if r.width() >= 0 and r.height() >= 0]
        elif clips:
            p.save(); saved = True
            for i, (q, b) in enumerate(clips):
                cp = m.map(q) if q is not None else QPainterPath()
                if q is None:
                    r = m.mapRect(b); cp.addRect(_snap(r) if snap else r)
                p.setClipPath(cp, Qt.IntersectClip if i else Qt.ReplaceClip)
        if kind == "image":
            _draw_image(p, data, m, gray, snap)
        elif rects is not None:
            for r in rects:
                p.fillRect(_snap(r) if snap else r, c)
        else:
            p.fillPath(path, c)
        if saved:
            p.restore()


def _draw_image(p: QPainter, data, m: QTransform, gray: bool, snap: bool):
    fz_img, t, stencil = data; stencil = stencil and stencil[0 if snap else 1]
    im, bitonal = _image(fz_img, stencil, gray); full = t * m; r = full.mapRect(QRectF(0, 0, 1, 1))
    x0, y0, x1, y1 = round(r.left()), round(r.top()), round(r.right()), round(r.bottom())
    W, H = max(1, x1 - x0), max(1, y1 - y0)
    turned = abs(full.m11()) < abs(full.m12())
    if turned or full.m11() < 0 or full.m22() < 0:
        sg = lambda v: (v > 0) - (v < 0)
        im = im.transformed(QTransform(0, sg(full.m12()), sg(full.m21()), 0, 0, 0) if turned
                            else QTransform(sg(full.m11()), 0, 0, sg(full.m22()), 0, 0))
    kx, ky = W / im.width(), H / im.height()
    if kx < 1 or ky < 1:                        # รูปละเอียดกว่าเครื่องพิมพ์: ย่อเอง (ไดรเวอร์ย่อแบบทิ้งจุด เส้นบางหาย)
        im = im.scaled(min(W, im.width()), min(H, im.height()), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    elif not bitonal and min(kx, ky) > 2.5:     # รูปหยาบ: ขยายให้เนียนก่อน (สแกนขาวดำล้วนไม่แตะ ขอบต้องคม)
        im = im.scaled(W // 2, H // 2, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    p.drawImage(QRect(x0, y0, W, H), im)
