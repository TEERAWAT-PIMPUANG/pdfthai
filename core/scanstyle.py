"""อ่านรูปแบบตัวอักษรจากภาพสแกน (ข้อความ OCR ที่มองไม่เห็นวางทับภาพ).

ใช้ตอนแก้/ย้ายข้อความ OCR: สีหมึก, สีพื้น, ขอบหมึกจริง, ขนาดตัวอักษร, ตัวหนา —
เพื่อให้ข้อความใหม่หน้าตาเหมือนต้นฉบับ และลบที่เดิมด้วยสีพื้นของกระดาษ.
"""
from __future__ import annotations

import functools
import itertools
import math
import re
import statistics
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import pymupdf

ZOOM = 4.0          # ~288 dpi
_DESC = set("gjpqy,;")
_ASC = set("bdfhklt")
_ANGLES = range(-6, 28, 3)
INK = 70            # ต่างจากสีพื้นเกินนี้ (0-255) = หมึก
_KEEP = bytes(d if d > 20 else 0 for d in range(256))
_RUN = re.compile(b"\x01+")
GOOD = 0.97         # แถวหมึกของตัวอักษรที่วาดเองเหมือนต้นฉบับเท่านี้ = ขนาดถูก


@dataclass
class ScanStyle:
    bg: tuple                 # สีพื้น (0-1)
    color: tuple              # สีหมึก (0-1)
    ink: pymupdf.Rect         # ขอบหมึกของตัวอักษร (pt) — แถบหลักของบรรทัด
    stroke: float             # ความหนาเส้น (pt)
    band: tuple = ()          # (ความเข้มของแถบหลัก, กว้าง, จุดแรกที่มีหมึก) ไว้คำนวณ curve เมื่อต้องใช้
    run: float = 0.0          # ความกว้างเส้นเฉลี่ยตามแนวนอน (pt)
    peak: float = 1.0         # จุดเข้มสุดเข้มกว่า color กี่เท่า (เพดานตอนชดเชยสีจาง)
    rows: tuple = ()          # ปริมาณหมึกต่อแถวของทั้งกรอบที่อ่าน (แถวละ 1/ZOOM pt): พื้นที่ (pt²) ถ้าทุกจุดเข้มเท่า color
    top: float = 0.0          # แถวแรกอยู่ที่ y เท่าไร (pt)


    @functools.cached_property
    def curve(self) -> tuple:
        """ลายเซ็นมุมเอียงของเส้นตั้ง (ดู _slant_curve)."""
        return _slant_curve(*self.band)


def _median3(vals) -> tuple:
    return tuple(statistics.median(v[k] for v in vals) for k in range(3))


def look(page: pymupdf.Page) -> pymupdf.DisplayList:
    """หน้าที่อ่านไว้แล้วครั้งเดียว ส่งให้ sample()/transparent_crop() ทุกบรรทัด: อ่านใหม่ทุกบรรทัด = หน้าที่เนื้อหาหนักค้าง."""
    return page.get_displaylist(annots=0)


def _shot(page, clip, seen) -> pymupdf.Pixmap:
    return (seen or look(page)).get_pixmap(matrix=pymupdf.Matrix(ZOOM, ZOOM), colorspace=pymupdf.csRGB, alpha=0, clip=clip)


def sample(page: pymupdf.Page, rect: pymupdf.Rect, seen: pymupdf.DisplayList | None = None) -> ScanStyle | None:
    """อ่านภาพในกรอบ (ขยายขอบเล็กน้อยให้เห็นพื้น) แล้วแยกหมึกออกจากพื้น.
    ทำทีละแถว/คอลัมน์ด้วยคำสั่งของ bytes แทนวนทีละจุด: คลิกย่อหน้ายาวในภาพสแกนแล้วไม่ค้าง."""
    pad = max(rect.height * 0.45, 1.5)
    clip = (pymupdf.Rect(rect) + (-pad, -pad, pad, pad)) & page.rect
    if clip.is_empty:
        return None
    pix = _shot(page, clip, seen)
    w, h, n, s, st = pix.width, pix.height, pix.n, pix.samples, pix.stride
    if w < 4 or h < 4:
        return None
    flat = s if st == w * n else b"".join(s[y * st: y * st + w * n] for y in range(h))
    edge = lambda start, stop, step: zip(*(flat[start + k: stop: step] for k in range(3)))
    border = [c for y in (0, 1, h - 2, h - 1) for c in edge(y * w * n, (y + 1) * w * n, 2 * n)] + \
             [c for x in (0, 1, w - 2, w - 1) for c in edge(x * n, len(flat), 2 * w * n)]
    # พื้น = สีที่สว่างกว่าครึ่งหนึ่งของขอบ (ขอบอาจโดนเส้นตาราง/หมึกบ้าง)
    border.sort(key=sum)
    bg = _median3(border[len(border) // 2:])
    dist = lambda c: max(abs(c[0] - bg[0]), abs(c[1] - bg[1]), abs(c[2] - bg[2]))
    far = bytes(map(max, *(flat[k::n].translate(bytes(min(255, round(abs(v - bg[k]))) for v in range(256))) for k in range(3))))
    far = _no_rules(far, w, h, rect.height * ZOOM)          # ความต่างจากพื้นของทุกจุด (0-255)
    dark = far.translate(_over(INK))
    rows = [sum(dark[y * w: y * w + w]) for y in range(h)]
    if sum(rows) < 8:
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
    band = far[y0 * w: y1 * w]
    count = Counter(band.translate(None, bytes(range(INK + 1))))         # ความเข้ม -> กี่จุด (เฉพาะหมึก)
    total = sum(count.values())
    if not total:
        return None
    dots = dark[y0 * w: y1 * w]
    cols = [sum(dots[x::w]) for x in range(w)]
    speck = min(int(total * 0.002), 12)      # จุดเปื้อนเล็กๆ หัวท้ายไม่นับ (คิดเป็น % ล้วน บรรทัดยาวจะตัด "(" ตัวแรกทิ้ง)
    x0 = next(x for x, c in enumerate(itertools.accumulate(cols)) if c > speck)
    x1 = w - next(x for x, c in enumerate(itertools.accumulate(reversed(cols))) if c > speck)
    levels = sorted(count, reverse=True)
    pile = list(itertools.accumulate(count[d] for d in levels))
    level = lambda i: next(d for d, c in zip(levels, pile) if c > i)     # ความเข้มของจุดที่เข้มเป็นลำดับ i
    half = max(4, total // 2)                 # หมึกเข้ม (ขอบตัวอักษรจาง)
    strong = band.translate(_over(level(min(half, total) - 1) - 1))
    color = tuple(statistics.median(itertools.compress(flat[y0 * w * n + k: y1 * w * n: n], strong)) / 255 for k in range(3))
    # ความหนาเส้น: ช่วงหมึกเข้มตามแนวนอน (เปอร์เซ็นไทล์ 25 = ก้านตัวอักษร ไม่นับเส้นนอน/ภาพเบลอ)
    solid = band.translate(_over(max(INK, levels[0] // 2)))
    runs = sorted(len(r) for y in range(y1 - y0) for r in _RUN.findall(solid[y * w: y * w + w]))
    stroke = (runs[len(runs) // 4] if runs else 0) / ZOOM
    core_runs = runs[len(runs) // 10: max(1, len(runs) * 6 // 10)]      # ก้านตัวอักษร ไม่นับเส้นนอน
    # ปริมาณหมึกต่อแถว (นับขอบตัวอักษรที่จางด้วย ไม่นับแถวที่เป็นเส้นตาราง/ขีดเส้นใต้) — ใช้หาขนาด/เส้นฐาน และสีหมึกจริง
    # เมื่อภาพละเอียดต่ำจนเส้นบางไม่มีจุดไหนเข้มเต็ม
    full = max(dist([v * 255 for v in color]), 1) * ZOOM ** 2
    seen = far.translate(_KEEP)
    mass = tuple(0.0 if rows[y] > (x1 - x0) * 0.92 else sum(seen[y * w + x0: y * w + x1]) / full for y in range(h))
    k = 1 / ZOOM
    return ScanStyle(bg=tuple(v / 255 for v in bg), color=color,
                     ink=pymupdf.Rect(clip.x0 + x0 * k, clip.y0 + y0 * k, clip.x0 + x1 * k, clip.y0 + y1 * k),
                     stroke=stroke, band=(band, w, next(x for x, c in enumerate(cols) if c)),
                     run=sum(core_runs) / max(len(core_runs), 1) / ZOOM, rows=mass, top=clip.y0,
                     peak=max(1.0, level(min(half, total) // 50) * ZOOM ** 2 / full) ** 1.5)


def _over(d: int) -> bytes:
    """ตารางแปลง: เข้มกว่า d = 1, ไม่งั้น 0."""
    return bytes(v > d for v in range(256))


def _no_rules(far: bytes, w: int, h: int, line: float) -> bytes:
    """ตัดเส้นตาราง/ขีดเส้นใต้ออกจากหมึก: จุดต่อกันยาวเกินตัวอักษร (แนวตั้งสูงกว่าบรรทัด line, แนวนอนยาวกว่า 3 บรรทัดหรือเกือบเต็มกรอบ).
    ไม่ตัด = เส้นข้างช่องตารางถูกนับเป็นตัวอักษร ขนาดที่วัดได้ใหญ่เกินจริงถึง 2 เท่า."""
    dark = far.translate(_over(INK))
    out = bytearray(far)
    tall = re.compile(b"\\x01{%d,}" % max(8, math.ceil(line * 1.15)))
    for x in range(w):
        for m in tall.finditer(dark[x::w]):
            for i in range(max(0, x - 1), min(w, x + 2)):         # ขอบจางข้างเส้นด้วย
                out[m.start() * w + i: m.end() * w: w] = bytes(m.end() - m.start())
    long = re.compile(b"\\x01{%d,}" % max(8, math.ceil(min(line * 3, w * 0.9))))
    for y in range(h):
        for m in long.finditer(dark[y * w: y * w + w]):
            for i in range(max(0, y - 1), min(h, y + 2)):
                out[i * w + m.start(): i * w + m.end()] = bytes(m.end() - m.start())
    return bytes(out)


def _slant_curve(band: bytes, w: int, left: int) -> tuple:
    """เฉือนหมึกกลับทีละมุม: เส้นตั้งเรียงตรงคอลัมน์กันที่มุมไหน คะแนนมุมนั้นสูง. คืนคะแนนต่อมุม (ค่าเฉลี่ย 0)."""
    tall = len(band) // w
    wide = min(w - left, tall * 12)                          # บรรทัดยาว: ดูช่วงต้นพอ (~15 ตัวอักษร) เวลาไม่โตตามความยาว
    cy, sm = tall / 2, max(3, round(tall / 8))               # sm: เฉลี่ยข้ามขอบพิกเซลของภาพความละเอียดต่ำ
    strong = bytes(d if d > INK else 0 for d in range(256))
    rows = []
    for y in range(tall):                                    # แถวหนึ่ง = เลขจำนวนเต็มก้อนเดียว ช่องละ 32 บิต: เลื่อน/ถ่วงน้ำหนัก/บวกทั้งแถวในคำสั่งเดียว
        cell = bytearray(wide * 4)
        cell[::4] = band[y * w + left: y * w + left + wide].translate(strong)
        rows.append(int.from_bytes(cell, "little"))
    out, room = [], tall + 2
    for deg in _ANGLES:
        k, prof = math.tan(math.radians(deg)), 0
        for y, row in enumerate(rows):
            v = room - (cy - y) * k
            i = math.floor(v); f = round((v - i) * 64)
            prof += (row * (64 - f) << 32 * i) + (row * f << 32 * (i + 1))
        n = wide + 2 * room + 2
        cells = [0] * sm + list(memoryview(prof.to_bytes(n * 4, "little")).cast("I")) + [0] * sm
        run, sq = 0, 0
        for a, b in zip(cells[sm:], cells):
            run += a - b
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


def _align(st: ScanStyle, r: ScanStyle, base: float, em: float, k: float) -> tuple[float, float, float]:
    """เลื่อนตัวอักษรที่วาดเอง (r: เส้นฐานอยู่ที่ base, ขนาด em, ขยาย k เท่า) ขึ้นลงจนแถวหมึกตรงกับต้นฉบับ
    -> (ความเหมือน, เส้นฐานในหน้า, หมึกต้นฉบับ / หมึกที่วาดในแถวเดียวกัน).
    เทียบทั้งเส้น ไม่ใช่แค่ขอบบน/ล่างของหมึก: หาง g y p หรือวรรณยุกต์ที่มีไม่กี่ตัว ภาพหนึ่งนับ อีกภาพไม่นับ
    แล้วขนาดเพี้ยน 25% และบรรทัดกระโดดขึ้นลง."""
    zero = (base - r.top) * ZOOM
    has = [i for i, v in enumerate(r.rows) if v > 0]
    if not has:
        return -1.0, st.ink.y1, 1.0
    a, z = math.floor((has[0] - zero) * k), math.ceil((has[-1] + 1 - zero) * k)
    n, want = len(r.rows), []
    for j in range(a, z + 1):
        v = zero + (j + 0.5) / k - 0.5
        i = math.floor(v); f = v - i
        want.append((r.rows[i] if 0 <= i < n else 0.0) * (1 - f) + (r.rows[i + 1] if 0 <= i + 1 < n else 0.0) * f)
    m = sum(want) / len(want)
    diff = [v - m for v in want]
    norm = math.sqrt(sum(v * v for v in diff)) or 1.0
    size, last = em * k * ZOOM, (st.ink.y1 - st.top) * ZOOM
    pad = z - a + math.ceil(size) + 4
    have = [0.0] * pad + list(st.rows) + [0.0] * pad
    score = {}
    for b in range(math.floor(last - size * 0.45), math.ceil(last + size * 0.2) + 1):
        part = have[b + a + pad: b + z + 1 + pad]
        q = sum(part) / len(part)
        var = math.sqrt(sum((v - q) ** 2 for v in part))
        score[b] = sum(v * d for v, d in zip(part, diff)) / (var * norm) if var else -1.0
    b = max(score, key=score.get)
    lo, mid, hi = score.get(b - 1), score[b], score.get(b + 1)
    move = 0.0 if lo is None or hi is None or lo + hi - 2 * mid >= 0 else (lo - hi) / (2 * (lo + hi - 2 * mid))
    here = sum(have[b + a + pad + i] for i, v in enumerate(want) if v > 0)
    return mid, st.top + (b + move) / ZOOM, here / ((sum(want) or 1.0) * k)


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

    def draw(b, i):       # (หมึกที่วาด, ขนาดที่พอดีกับต้นฉบับ, ตัวคูณ, ผลของ _align)
        s0 = min(max(size_and_baseline(st, text, _read(files[b][i]))[0], 3), 150)
        r = _drawn(text, files[b][i], s0)
        if r is None or r.ink.width <= 0 or r.ink.height <= 0:
            return None
        k = st.ink.width / r.ink.width           # กว้างเท่าต้นฉบับ
        fit = _align(st, r, s0 * 3, s0, k)
        if fit[0] < GOOD:         # แถวหมึกไม่ตรง: OCR อ่านตัวอักษรหล่น หรือในบรรทัดมีช่องว่างกว้าง -> หาขนาดที่แถวหมึกตรงที่สุดแทน
            kh = st.ink.height / r.ink.height
            tries = {v: _align(st, r, s0 * 3, s0, v) for v in (kh * 0.5 * 1.035 ** i for i in range(37))}
            best = max(tries, key=lambda v: tries[v][0])
            if tries[best][0] > fit[0] + 0.04 and not 0.925 < best / k < 1.08:
                k, fit = best, tries[best]
        return r, s0 * k, k, fit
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
    r, size, k, (_same, baseline, ink) = ref
    # สีหมึก: เส้นบางในภาพความละเอียดต่ำไม่มีจุดไหนเข้มเต็ม -> เข้มขึ้นจนปริมาณหมึกรวมเท่าต้นฉบับ (คงเฉดสีเดิม)
    up = min(max(ink / k, 1.0), st.peak)
    room = min((b / (b - c) for b, c in zip(st.bg, st.color) if b - c > 0.02), default=1.0)   # ช่องสีไม่ติดลบ
    up = min(up, max(room, 1.0))
    s0 = size / k
    return Match(bool(bold), bool(italic), tuple(min(1.0, max(0.0, b - (b - c) * up)) for b, c in zip(st.bg, st.color)),
                 size, st.ink.x0 - (r.ink.x0 - s0 * 2) * k, baseline)


def is_bold(st: ScanStyle) -> bool:
    """สำรองเมื่อเทียบฟอนต์ไม่ได้: ก้านตัวอักษรหนากว่า ~14.5% ของความสูงหมึก = ตัวหนา."""
    return st.ink.height > 0 and st.stroke / st.ink.height > 0.145


@functools.lru_cache(maxsize=16)
def _read(path: str) -> bytes:
    return Path(path).read_bytes()


_FADE = [0 if d < 25 else 255 if d > 85 else int((d - 25) * 255 / 60) for d in range(256)]      # ต่างจากพื้นเท่านี้ -> ทึบเท่านี้


def transparent_crop(page: pymupdf.Page, rect: pymupdf.Rect, bg: tuple, seen: pymupdf.DisplayList | None = None) -> pymupdf.Pixmap:
    """ภาพบริเวณ rect โดยพื้นกระดาษโปร่งใส (เหลือแต่หมึก) — ใช้ย้ายตัวอักษรในภาพสแกน."""
    pix = _shot(page, rect, seen)
    s, n, w, st = pix.samples, pix.n, pix.width, pix.stride
    flat = s if st == w * n else b"".join(s[y * st: y * st + w * n] for y in range(pix.height))
    alpha = bytes(map(max, *(flat[k::n].translate(bytes(_FADE[abs(v - int(bg[k] * 255))] for v in range(256))) for k in range(3))))
    out = pymupdf.Pixmap(pix, 1)
    out.set_alpha(alpha)
    return out
