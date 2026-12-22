"""อ่านรูปแบบตัวอักษรจากภาพสแกน (ข้อความ OCR ที่มองไม่เห็นวางทับภาพ).

ใช้ตอนแก้/ย้ายข้อความ OCR: สีหมึก, สีพื้น, ขอบหมึกจริง, ขนาดตัวอักษร, ตัวหนา —
เพื่อให้ข้อความใหม่หน้าตาเหมือนต้นฉบับ และลบที่เดิมด้วยสีพื้นของกระดาษ.
"""
from __future__ import annotations

import functools
import math
import statistics
from dataclasses import dataclass
from pathlib import Path

import pymupdf

ZOOM = 4.0          # ~288 dpi
_DESC = set("gjpqy,;")
_ASC = set("bdfhklt")
_ANGLES = range(-6, 28, 3)


@dataclass
class ScanStyle:
    bg: tuple                 # สีพื้น (0-1)
    color: tuple              # สีหมึก (0-1)
    ink: pymupdf.Rect         # ขอบหมึกของตัวอักษร (pt) — แถบหลักของบรรทัด
    stroke: float             # ความหนาเส้น (pt)
    band: tuple = ()          # (หมึก, y0, y1) ไว้คำนวณ curve เมื่อต้องใช้
    run: float = 0.0          # ความกว้างเส้นเฉลี่ยตามแนวนอน (pt)
    peak: float = 1.0         # จุดเข้มสุดเข้มกว่า color กี่เท่า (เพดานตอนชดเชยสีจาง)
    mass: float = 0.0         # ปริมาณหมึก: พื้นที่ (pt²) ถ้าทุกจุดเข้มเท่า color


    @functools.cached_property
    def curve(self) -> tuple:
        """ลายเซ็นมุมเอียงของเส้นตั้ง (ดู _slant_curve)."""
        return _slant_curve(*self.band)


def _median3(vals) -> tuple:
    return tuple(statistics.median(v[k] for v in vals) for k in range(3))


def sample(page: pymupdf.Page, rect: pymupdf.Rect) -> ScanStyle | None:
    """อ่านภาพในกรอบ (ขยายขอบเล็กน้อยให้เห็นพื้น) แล้วแยกหมึกออกจากพื้น."""
    pad = max(rect.height * 0.45, 1.5)
    clip = (pymupdf.Rect(rect) + (-pad, -pad, pad, pad)) & page.rect
    if clip.is_empty:
        return None
    pix = page.get_pixmap(matrix=pymupdf.Matrix(ZOOM, ZOOM), clip=clip, alpha=False, annots=False,
                          colorspace=pymupdf.csRGB)
    w, h, n, s, st = pix.width, pix.height, pix.n, pix.samples, pix.stride
    if w < 4 or h < 4:
        return None
    px = lambda x, y: (s[y * st + x * n], s[y * st + x * n + 1], s[y * st + x * n + 2])
    border = [px(x, y) for y in (0, 1, h - 2, h - 1) for x in range(0, w, 2)] + \
             [px(x, y) for x in (0, 1, w - 2, w - 1) for y in range(0, h, 2)]
    # พื้น = สีที่สว่างกว่าครึ่งหนึ่งของขอบ (ขอบอาจโดนเส้นตาราง/หมึกบ้าง)
    border.sort(key=sum)
    bg = _median3(border[len(border) // 2:])
    dist = lambda c: max(abs(c[0] - bg[0]), abs(c[1] - bg[1]), abs(c[2] - bg[2]))
    # ความต่างจากพื้นของทุกจุด (0-255) — ใช้ translate/map แทนวนทีละจุด: เร็วขึ้นหลายเท่า คลิกแล้วไม่หน่วง
    flat = s if st == w * n else b"".join(s[y * st: y * st + w * n] for y in range(h))
    far = bytes(map(max, *(flat[k::n].translate(bytes(min(255, round(abs(v - bg[k]))) for v in range(256))) for k in range(3))))
    rows = [0] * h
    ink = []
    for y in range(h):
        for x, d in enumerate(far[y * w: y * w + w]):
            if d > 70:
                rows[y] += 1
                ink.append((d, px(x, y), x, y))
    if len(ink) < 8:
        return None
    # แถบหลักของบรรทัด: แถวที่มีหมึกต่อเนื่องกันรอบกลางกรอบ OCR (ไม่รวมเส้นตาราง/บรรทัดข้างเคียง)
    cy0, cy1 = int((rect.y0 - clip.y0) * ZOOM), int((rect.y1 - clip.y0) * ZOOM)
    core = [rows[y] for y in range(max(0, cy0), min(h, cy1))] or [max(rows)]
    rmax = max(core) or 1
    ok = [max(2, rmax * 0.03) <= rows[y] < w * 0.9 for y in range(h)]
    mid = min(max((cy0 + cy1) // 2, 0), h - 1)
    if not ok[mid]:
        near = [y for y in range(max(0, cy0), min(h, cy1)) if ok[y]]
        if not near:
            return None
        mid = min(near, key=lambda y: abs(y - mid))
    y0 = y1 = mid
    gap = max(1, int(ZOOM * 0.5))
    while True:
        nxt = next((y for y in range(y0 - 1, max(-1, y0 - 1 - gap), -1) if ok[y]), None)
        if nxt is None:
            break
        y0 = nxt
    while True:
        nxt = next((y for y in range(y1 + 1, min(h, y1 + 1 + gap)) if ok[y]), None)
        if nxt is None:
            break
        y1 = nxt
    y1 += 1
    band = [(d, c, x, y) for d, c, x, y in ink if y0 <= y < y1]
    if not band:
        return None
    xs = sorted(x for _, _, x, _ in band)
    x0, x1 = xs[max(0, int(len(xs) * 0.002))], xs[min(len(xs) - 1, int(len(xs) * 0.998))] + 1
    strong = sorted(band, key=lambda t: -t[0])[: max(4, len(band) // 2)]   # หมึกเข้ม (ขอบตัวอักษรจาง)
    color = tuple(v / 255 for v in _median3([c for _, c, _, _ in strong]))
    # ความหนาเส้น: ช่วงหมึกเข้มตามแนวนอน (เปอร์เซ็นไทล์ 25 = ก้านตัวอักษร ไม่นับเส้นนอน/ภาพเบลอ)
    dmax = max(d for d, _, _, _ in band)
    dark = {(x, y) for d, _, x, y in band if d > dmax * 0.5}
    runs = []
    for y in range(y0, y1):
        run = 0
        for x in range(w + 1):
            if (x, y) in dark:
                run += 1
            elif run:
                runs.append(run); run = 0
    runs.sort()
    stroke = (runs[len(runs) // 4] if runs else 0) / ZOOM
    core_runs = runs[len(runs) // 10: max(1, len(runs) * 6 // 10)]      # ก้านตัวอักษร ไม่นับเส้นนอน
    # ปริมาณหมึกรวม (นับขอบตัวอักษรที่จางด้วย) — ใช้หาสีหมึกจริงเมื่อภาพละเอียดต่ำจนเส้นบางไม่มีจุดไหนเข้มเต็ม
    full, total = dist([v * 255 for v in color]), 0
    for y in range(y0, y1):
        total += sum(d for d in far[y * w + x0: y * w + min(x1, w)] if d > 20)
    k = 1 / ZOOM
    return ScanStyle(bg=tuple(v / 255 for v in bg), color=color,
                     ink=pymupdf.Rect(clip.x0 + x0 * k, clip.y0 + y0 * k, clip.x0 + x1 * k, clip.y0 + y1 * k),
                     stroke=stroke, band=(band, y0, y1),
                     run=sum(core_runs) / max(len(core_runs), 1) / ZOOM, mass=total / max(full, 1) / ZOOM ** 2,
                     peak=max(1.0, strong[len(strong) // 50][0] / max(full, 1)) ** 1.5)


def _slant_curve(band, y0: int, y1: int) -> tuple:
    """เฉือนหมึกกลับทีละมุม: เส้นตั้งเรียงตรงคอลัมน์กันที่มุมไหน คะแนนมุมนั้นสูง. คืนคะแนนต่อมุม (ค่าเฉลี่ย 0)."""
    left = min(x for _, _, x, _ in band)      # บรรทัดยาว: ดูช่วงต้นพอ (~15 ตัวอักษร) เวลาไม่โตตามความยาว
    band = [t for t in band if t[2] < left + (y1 - y0) * 12]
    cy, sm = (y0 + y1) / 2, max(3, round((y1 - y0) / 8))     # sm: เฉลี่ยข้ามขอบพิกเซลของภาพความละเอียดต่ำ
    out = []
    for deg in _ANGLES:
        k, prof = math.tan(math.radians(deg)), {}
        for d, _, x, y in band:
            v = x - (cy - y) * k
            i = math.floor(v); f = v - i
            prof[i] = prof.get(i, 0) + d * (1 - f)
            prof[i + 1] = prof.get(i + 1, 0) + d * f
        lo, hi = min(prof), max(prof)
        run, sq = 0.0, 0.0
        for i in range(lo, hi + sm + 1):
            run += prof.get(i, 0) - prof.get(i - sm, 0)
            sq += run * run
        out.append(sq)
    m = sum(out) / len(out)
    return tuple(v / m - 1 for v in out)


def _corr(a, b) -> float:
    n = math.sqrt(sum(x * x for x in a) * sum(y * y for y in b))
    return sum(x * y for x, y in zip(a, b)) / n if n else 0.0


def cap_ratios(font_bytes: bytes) -> tuple[float, float, float]:
    """(ความสูงตัวใหญ่, ความสูงตัวเล็ก, หางล่าง) ต่อ 1 em ของฟอนต์."""
    try:
        from fontTools.ttLib import TTFont
        import io
        t = TTFont(io.BytesIO(font_bytes), lazy=True)
        upm = t["head"].unitsPerEm
        os2 = t["OS/2"]
        cap = getattr(os2, "sCapHeight", 0) or 0.716 * upm
        xh = getattr(os2, "sxHeight", 0) or 0.519 * upm
        desc = abs(t["hhea"].descent) * 0.85 if "hhea" in t else 0.21 * upm
        return cap / upm, xh / upm, min(desc / upm, 0.25)
    except Exception:
        return 0.716, 0.519, 0.21


def size_and_baseline(st: ScanStyle, text: str, font_bytes: bytes) -> tuple[float, float]:
    """ขนาดตัวอักษร + เส้นฐาน ให้ข้อความใหม่สูง/กว้างเท่าหมึกเดิม."""
    cap, xh, desc = cap_ratios(font_bytes)
    t = text.strip()
    has_desc = any(c in _DESC for c in t)
    tall = any(c.isupper() or c.isdigit() or c in _ASC for c in t)
    top = cap if tall else xh
    bot = desc if has_desc else 0.0
    size_h = st.ink.height / max(top + bot, 0.3)
    size = size_h
    try:
        natural = pymupdf.Font(fontbuffer=font_bytes).text_length(t, fontsize=1)
        if natural > 0:
            size_w = st.ink.width / natural
            if 0.82 < size_w / size_h < 1.18:     # ตรงกันพอ = ใช้ความกว้าง (แม่นกว่า)
                size = size_w
    except Exception:
        pass
    baseline = st.ink.y1 - bot * size
    return size, baseline


_DIAGONAL = set("AVWXYZMNKvwxyzk/\\7%")     # เส้นทแยงล้วน บอกไม่ได้ว่าตัวตรงหรือตัวเอียง


def _drawn(text: str, font_file: str, size: float) -> ScanStyle | None:
    """วัดข้อความเดียวกันที่วาดด้วยฟอนต์ในเครื่อง ด้วยวิธีเดียวกับที่วัดภาพสแกน."""
    f = pymupdf.Font(fontfile=font_file)
    w = f.text_length(text, fontsize=size)
    doc = pymupdf.open()
    page = doc.new_page(width=w + size * 4, height=size * 5)
    tw = pymupdf.TextWriter(page.rect)
    tw.append((size * 2, size * 3), text, font=f, fontsize=size)
    tw.write_text(page, color=(0, 0, 0))
    return sample(page, pymupdf.Rect(size * 2, size * 2.22, size * 2 + w, size * 3.22))


@dataclass
class Match:
    bold: bool
    italic: bool
    color: tuple              # สีหมึกจริง
    size: float               # ขนาดตัวอักษรในฟอนต์ที่เลือก
    x: float                  # จุดเริ่มวางตัวอักษร (ก่อนช่องว่างด้านซ้ายของตัวแรก)
    baseline: float


def match(st: ScanStyle, text: str, files, style: tuple | None = None) -> Match | None:
    """วาดข้อความเดียวกันด้วยฟอนต์ 4 แบบ (files[หนา][เอียง]) แล้วเทียบกับหมึกจริง -> หนา/เอียง/สี/ขนาด/เส้นฐาน.
    แม่นกว่าวัดมุมหรือความหนาตรงๆ เพราะผลไม่ขึ้นกับตัวอักษรในคำ (เช่น 'WAVY 7/7' มีเส้นเอียงอยู่แล้ว).
    style=(หนา, เอียง) = รู้แบบแล้ว วัดเฉพาะสี/ขนาด/ตำแหน่ง (เร็วกว่า ~3 เท่า)."""
    text = " ".join(text.split())
    if not text:
        return None

    def draw(b, i):       # (หมึกที่วาด, ขนาดที่พอดีกับต้นฉบับ, ตัวคูณ)
        s0 = min(max(size_and_baseline(st, text, _read(files[b][i]))[0], 3), 150)
        r = _drawn(text, files[b][i], s0)
        if r is None or r.ink.width <= 0 or r.ink.height <= 0:
            return None
        kw, kh = st.ink.width / r.ink.width, st.ink.height / r.ink.height
        thai = any("\u0e00" <= c <= "\u0e7f" for c in text)      # ไทย: OCR อ่านวรรณยุกต์หล่น ความสูงเชื่อได้น้อยกว่า
        k = kw if (0.6 < kw / kh < 1.6 if thai else 0.82 < kw / kh < 1.18) else kh
        return r, s0 * k, k
    reg = draw(*(style or (0, 0)))
    if reg is None:
        return None
    italic, bold, ref = False, False, reg
    if style:
        bold, italic = style
    solid = [c for c in text if c.isalnum()]
    if not style and files[0][1] != files[0][0] and sum(c not in _DIAGONAL for c in solid) >= max(3, len(solid) * 0.4):
        it = draw(0, 1)
        ci = _corr(st.curve, it[0].curve) if it else 0.0
        gap = ci - _corr(st.curve, reg[0].curve)
        if gap > 0 and (ci > 0.9 or gap > 0.8):     # ตัวเอียงจริงได้ 0.95+ ; ก้ำกึ่งกว่านี้มักเพราะ OCR อ่านข้อความผิด
            italic, ref = True, it
    if not style and files[1][italic] != files[0][italic]:
        bd = draw(1, int(italic))
        if bd:
            r0, r1 = ref[0].run * ref[2], bd[0].run * bd[2]
            if r1 > r0 and (st.run - r0) / (r1 - r0) > 0.55:     # หมึกฟุ้งในสแกนจริงดันตัวธรรมดาขึ้นถึง ~0.5
                bold, ref = True, bd
    r, size, k = ref
    # สีหมึก: เส้นบางในภาพความละเอียดต่ำไม่มีจุดไหนเข้มเต็ม -> เข้มขึ้นจนปริมาณหมึกรวมเท่าต้นฉบับ (คงเฉดสีเดิม)
    up = min(max(st.mass / (r.mass * k * k) if r.mass else 1.0, 1.0), st.peak)
    room = min((b / (b - c) for b, c in zip(st.bg, st.color) if b - c > 0.02), default=1.0)   # ช่องสีไม่ติดลบ
    up = min(up, max(room, 1.0))
    s0 = size / k
    return Match(bool(bold), bool(italic), tuple(min(1.0, max(0.0, b - (b - c) * up)) for b, c in zip(st.bg, st.color)),
                 size, st.ink.x0 - (r.ink.x0 - s0 * 2) * k, st.ink.y1 - (r.ink.y1 - s0 * 3) * k)


def is_bold(st: ScanStyle) -> bool:
    """สำรองเมื่อเทียบฟอนต์ไม่ได้: ก้านตัวอักษรหนากว่า ~14.5% ของความสูงหมึก = ตัวหนา."""
    return st.ink.height > 0 and st.stroke / st.ink.height > 0.145


@functools.lru_cache(maxsize=16)
def _read(path: str) -> bytes:
    return Path(path).read_bytes()


def transparent_crop(page: pymupdf.Page, rect: pymupdf.Rect, bg: tuple) -> pymupdf.Pixmap:
    """ภาพบริเวณ rect โดยพื้นกระดาษโปร่งใส (เหลือแต่หมึก) — ใช้ย้ายตัวอักษรในภาพสแกน."""
    pix = page.get_pixmap(matrix=pymupdf.Matrix(ZOOM, ZOOM), clip=rect, alpha=False, annots=False,
                          colorspace=pymupdf.csRGB)
    b = [int(v * 255) for v in bg]
    s, n = pix.samples, pix.n
    alpha = bytearray(pix.width * pix.height)
    k = 0
    for y in range(pix.height):
        base = y * pix.stride
        for x in range(pix.width):
            i = base + x * n
            d = max(abs(s[i] - b[0]), abs(s[i + 1] - b[1]), abs(s[i + 2] - b[2]))
            alpha[k] = 0 if d < 25 else 255 if d > 85 else int((d - 25) * 255 / 60)
            k += 1
    out = pymupdf.Pixmap(pix, 1)
    out.set_alpha(bytes(alpha))
    return out
