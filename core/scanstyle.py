"""อ่านรูปแบบตัวอักษรจากภาพสแกน (ข้อความ OCR ที่มองไม่เห็นวางทับภาพ).

ใช้ตอนแก้/ย้ายข้อความ OCR: สีหมึก, สีพื้น, ขอบหมึกจริง, ขนาดตัวอักษร, ตัวหนา —
เพื่อให้ข้อความใหม่หน้าตาเหมือนต้นฉบับ และลบที่เดิมด้วยสีพื้นของกระดาษ.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass

import pymupdf

ZOOM = 4.0          # ~288 dpi
_DESC = set("gjpqy,;")
_ASC = set("bdfhklt")


@dataclass
class ScanStyle:
    bg: tuple                 # สีพื้น (0-1)
    color: tuple              # สีหมึก (0-1)
    ink: pymupdf.Rect         # ขอบหมึกของตัวอักษร (pt) — แถบหลักของบรรทัด
    stroke: float             # ความหนาเส้น (pt)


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
    rows = [0] * h
    cols = [0] * w
    ink = []
    for y in range(h):
        base = y * st
        for x in range(w):
            i = base + x * n
            c = (s[i], s[i + 1], s[i + 2])
            d = dist(c)
            if d > 70:
                rows[y] += 1; cols[x] += 1
                ink.append((d, c, x, y))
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
    k = 1 / ZOOM
    return ScanStyle(bg=tuple(v / 255 for v in bg), color=color,
                     ink=pymupdf.Rect(clip.x0 + x0 * k, clip.y0 + y0 * k, clip.x0 + x1 * k, clip.y0 + y1 * k),
                     stroke=stroke)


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


def is_bold(st: ScanStyle) -> bool:
    """ก้านตัวอักษรหนากว่า ~14.5% ของความสูงหมึก = ตัวหนา (ธรรมดา ~7-12%, หนา ~17-22%)."""
    return st.ink.height > 0 and st.stroke / st.ink.height > 0.145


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
