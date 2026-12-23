"""ซ่อมชั้นข้อความที่ถอดออกมาเพี้ยน (เช่น 'เรืÉอง', 'ŚŝŞš') ของไฟล์จาก Microsoft Print to PDF ฯลฯ.

สาเหตุ: ไฟล์ไม่มีตาราง ToUnicode ให้รูปอักษรบางตัว (วรรณยุกต์ที่ถูกขยับตำแหน่ง, ตัวเลขแบบอื่น)
โปรแกรมอ่าน PDF จึงเดาเป็นรหัสรูปอักษรตรงๆ -> ได้ตัวละตินแปลกๆ.

วิธีซ่อม: วาดรูปอักษรที่ไม่รู้ค่า เทียบรูปร่างกับรูปอักษรที่รู้ค่าในฟอนต์เดียวกัน
(วรรณยุกต์ที่ถูกยกขึ้นมีรูปเหมือนตัวปกติ แค่ตำแหน่งต่าง) แล้วเติมลงตาราง ToUnicode.
"""
from __future__ import annotations

import io
import re

import pymupdf

from .thaitext import FLAGS_TEXT, _fix_tounicode, _parse_cmap

_N = 32  # ขนาดภาพที่ใช้เทียบ


class _Flatten:
    """เก็บโครงรูปอักษรเป็นเส้นหลายเหลี่ยม (โค้งถูกแบ่งเป็นเส้นตรงสั้นๆ)."""

    def __init__(self, glyphset):
        from fontTools.pens.basePen import BasePen

        polys = self.polys = []

        class Pen(BasePen):
            def _moveTo(self, p):
                polys.append([p])

            def _lineTo(self, p):
                polys[-1].append(p)

            def _curveToOne(self, p1, p2, p3):
                p0 = polys[-1][-1]
                for i in range(1, 9):
                    t = i / 8
                    a = (1 - t) ** 3; b = 3 * (1 - t) ** 2 * t; c = 3 * (1 - t) * t ** 2; d = t ** 3
                    polys[-1].append((a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0],
                                      a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]))

            def _qCurveToOne(self, p1, p2):
                p0 = polys[-1][-1]
                for i in range(1, 7):
                    t = i / 6
                    polys[-1].append(((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t ** 2 * p2[0],
                                      (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t ** 2 * p2[1]))

            def _closePath(self):
                pass

        self.pen = Pen(glyphset)


def _glyph_shape(tt, gid: int):
    """(ภาพขาวดำ _N×_N ของรูปอักษรที่ย่อให้พอดีกรอบ, กว้าง, สูง) — None ถ้าไม่มีเส้น."""
    try:
        name = tt.getGlyphName(gid)
        gs = tt.getGlyphSet()
        fl = _Flatten(gs)
        gs[name].draw(fl.pen)
    except Exception:
        return None
    pts = [p for poly in fl.polys for p in poly]
    if len(pts) < 3:
        return None
    x0 = min(p[0] for p in pts); x1 = max(p[0] for p in pts)
    y0 = min(p[1] for p in pts); y1 = max(p[1] for p in pts)
    w, h = x1 - x0, y1 - y0
    if w <= 0 or h <= 0:
        return None
    s = (_N - 2) / max(w, h)
    doc = pymupdf.open(); page = doc.new_page(width=_N, height=_N)
    sh = page.new_shape()
    for poly in fl.polys:
        if len(poly) >= 3:
            sh.draw_polyline([pymupdf.Point(1 + (x - x0) * s, _N - 1 - (y - y0) * s) for x, y in poly] + [
                pymupdf.Point(1 + (poly[0][0] - x0) * s, _N - 1 - (poly[0][1] - y0) * s)])
    sh.finish(color=None, fill=(0, 0, 0), even_odd=True, closePath=True)
    sh.commit()
    pix = page.get_pixmap(alpha=False, colorspace=pymupdf.csGRAY)
    bits = bytes(1 if v < 128 else 0 for v in pix.samples)
    return bits, w, h


def _iou(a: bytes, b: bytes) -> float:
    inter = sum(1 for x, y in zip(a, b) if x and y)
    union = sum(1 for x, y in zip(a, b) if x or y)
    return inter / union if union else 0.0


def _known_font_map(basefont: str, buf: bytes, nglyphs: int, old: dict) -> dict:
    """รหัสรูปอักษร -> ตัวอักษร จากตารางของฟอนต์เอง หรือฟอนต์ชื่อเดียวกันในเครื่อง/ที่มากับโปรแกรม (ไฟล์ที่บันทึกมักตัดตารางนี้ทิ้ง).
    ใช้เมื่อค่าที่รู้อยู่แล้วตรงกันเกือบทั้งหมดเท่านั้น (กันฟอนต์ชื่อเดียวกันคนละรุ่น)."""
    from . import fontdb
    from .paths import app_dir
    from .thaitext import _glyph_unicode_map
    name = fontdb.norm(basefont.split("+", 1)[-1])
    files = [f for f in (app_dir() / "fonts").glob("*.ttf") if fontdb.norm(f.stem) in (name, name + "regular")]
    try:
        files += [fontdb.by_name()[n] for n in (name, name + "regular") if n in fontdb.by_name()]
    except Exception:
        pass
    for src in (buf, *files):
        try:
            data = src if isinstance(src, bytes) else open(src, "rb").read()
            m = _glyph_unicode_map(data)
            both = [g for g in old if g in m and old[g] != chr(g)]
            same = sum(old[g] == m[g] for g in both)
            if len(both) >= 5 and same >= 0.9 * len(both) and any(old.get(g) != u for g, u in m.items()) and pymupdf.Font(fontbuffer=data).glyph_count == nglyphs:
                return m
        except Exception:
            continue
    return {}


def _boxes(tt, gid: int) -> list[tuple[float, float, float, float]]:
    """กรอบ (x0, y0, x1, y1) ของเส้นรอบรูปแต่ละเส้นในรูปอักษร."""
    try:
        gs = tt.getGlyphSet(); fl = _Flatten(gs); gs[tt.getGlyphName(gid)].draw(fl.pen)
        return [(min(p[0] for p in c), min(p[1] for p in c), max(p[0] for p in c), max(p[1] for p in c)) for c in fl.polys if c]
    except Exception:
        return []


def _is_ring(tt, gid: int) -> bool:
    """วงกลมเปล่าลอยเหนือเส้นฐาน (ํ): เส้นนอกกับเส้นในศูนย์กลางเดียวกัน — ไม้โทก็มีห่วง แต่ห่วงอยู่มุมเดียว."""
    b = sorted(_boxes(tt, gid), key=lambda r: r[0] - r[2])
    if len(b) != 2 or b[0][1] <= 0:
        return False
    (x0, y0, x1, y1), (u0, v0, u1, v1) = b
    w, h = x1 - x0, y1 - y0
    return 0.75 < w / max(h, 1) < 1.33 and abs(x0 + x1 - u0 - u1) < 0.2 * w and abs(y0 + y1 - v0 - v1) < 0.2 * h


_is_thai = lambda u: "\u0e00" < u <= "\u0e7f"


def _misread(tt, old: dict, exact: dict) -> dict:
    """รูปอักษรที่ตารางในไฟล์บอกค่าผิด -> ค่าที่ถูก ('' = ยังไม่รู้). Microsoft Word เขียนผิดเป็นประจำ: 'ำ' วาดด้วย ํ กับ า
    แต่จดว่า า = 'ำ' และ ํ = ช่องว่างหรือ '้' -> 'ภาษา' อ่านได้ 'ภำษำ', 'สำเนา' อ่านได้ 'ส้าเนา' แก้แล้วเพี้ยนทั้งบรรทัด.
    ตารางในฟอนต์ที่ฝังมา (exact) ถูกเสมอ ถ้าไม่มีดูจากรูปร่าง."""
    out = {}
    for g, u in old.items():
        if g in exact:
            if exact[g] != u and _is_thai(exact[g]) and (not u.strip() or _is_thai(u)) and {u, exact[g]} != {"\u0e32", "\u0e45"} and _boxes(tt, g):
                out[g] = exact[g]
        elif u == "\u0e33":                   # 'ำ' จริงต้องมีวงกลมลอยอยู่เหนือตัว
            rows = _boxes(tt, g)
            top = max(rows, key=lambda r: r[3] - r[1])[3] if rows else 0
            if rows and not any(r[1] >= 0.85 * top for r in rows):
                out[g] = "\u0e32"
        elif not u.strip():
            if _boxes(tt, g):                 # ช่องว่างที่มีรูป
                out[g] = "\u0e4d" if _is_ring(tt, g) and any(map(_is_thai, old.values())) else ""
        elif u in "\u0e48\u0e49\u0e4a\u0e4b\u0e4c" and _is_ring(tt, g):
            out[g] = "\u0e4d"
    return out


def repair_text_layer(doc: pymupdf.Document) -> int:
    """เติมค่าตัวอักษรที่หายไป และแก้ค่าที่ผิดใน ToUnicode. คืนจำนวนรูปอักษรที่ซ่อม."""
    try:
        import logging
        from fontTools.ttLib import TTFont
        logging.getLogger("fontTools").setLevel(logging.ERROR)
    except ImportError:
        return 0
    # ตัวอักษรที่ถอดได้จริงต่อฟอนต์ (ชื่อ span)
    # (MuPDF เรียกชื่อฟอนต์ตามไฟล์ฟอนต์ "Sarabun-Regular" แต่ในไฟล์อาจเขียน "Sarabun Regular" -> เทียบแบบตัดเครื่องหมาย)
    key = lambda n: re.sub(r"[^a-z0-9\u0e00-\u0e7f]", "", n.split("+", 1)[-1].lower())
    seen: dict[str, set] = {}
    alone: dict[str, set] = {}              # ตัวที่เคยตามหลังตัวอักษรที่ไม่ใช่ไทย
    for page in doc:
        for b in page.get_text("rawdict", flags=FLAGS_TEXT)["blocks"]:
            for ln in b.get("lines", []):
                for s in ln["spans"]:
                    cs, k = [c["c"] for c in s["chars"]], key(s["font"])
                    seen.setdefault(k, set()).update(cs)
                    alone.setdefault(k, set()).update(c for a, c in zip([" ", *cs], cs) if not "\u0e00" <= a <= "\u0e7f")
    fixed_total, done = 0, set()
    for page in doc:
        for xref, ext, ftype, basefont, *_ in page.get_fonts():
            if xref in done or ftype != "Type0" or ext not in ("ttf",):
                continue
            done.add(xref)
            obj = doc.xref_object(xref, compressed=True)
            m = re.search(r"/ToUnicode (\d+) 0 R", obj)
            if not m or "/Identity-H" not in obj:
                continue
            chars = seen.get(key(basefont), set())
            cmap_xref = int(m.group(1))
            old = _parse_cmap(doc.xref_stream(cmap_xref))
            values = set("".join(old.values()))
            try:
                buf = doc.extract_font(xref)[3]
                tt = TTFont(io.BytesIO(buf), lazy=True)
                nglyphs = tt["maxp"].numGlyphs
            except Exception:
                continue
            # รูปอักษรที่ไม่มีค่า: MuPDF ให้รหัสรูปอักษรออกมาเป็นตัวอักษรตรงๆ
            unknown = sorted({ord(c) for c in chars if ord(c) not in old and c not in values
                              and 0x80 <= ord(c) < nglyphs and not (0x0E00 <= ord(c) <= 0x0E7F)})
            if not unknown and not any(map(_is_thai, old.values())):
                continue
            exact = _known_font_map(basefont, buf, nglyphs, old)
            wrong = _misread(tt, old, exact)
            add = {g: u for g, u in wrong.items() if u}
            if any(map(_is_thai, old.values())):
                unknown += [g for g, u in wrong.items() if not u]
            refs = []
            for gid, u in ({**old, **add}.items() if unknown else ()):
                if len(u) == 1 and not u.isspace():
                    shp = _glyph_shape(tt, gid)
                    if shp:
                        refs.append((u, shp))
            for gid in unknown:
                if gid in exact:                 # รู้แน่จากตารางในฟอนต์ ไม่ต้องเดาจากรูปร่าง
                    add[gid] = exact[gid]; continue
                shp = _glyph_shape(tt, gid)
                if not shp:
                    continue
                scores = []
                thai = gid in wrong or chr(gid) not in alone.get(key(basefont), ())      # อยู่หลังตัวไทยเสมอ -> เทียบกับตัวไทยเท่านั้น (ไม้เอก คล้าย ')
                for u, (bits, w, h) in refs:
                    if thai and not "\u0e00" <= u <= "\u0e7f":
                        continue
                    # วรรณยุกต์ที่ถูกยก/หลบ มักเป็นรูปย่อ (~0.75-0.8 เท่า) -> ยอมให้ขนาดต่างได้พอสมควร
                    if not (0.68 < shp[1] / w < 1.45 and 0.68 < shp[2] / h < 1.45):
                        continue
                    scores.append((_iou(shp[0], bits), u))
                scores = sorted(((v, u) for u, v in {u: v for v, u in sorted(scores)}.items()), reverse=True)      # คู่แข่งต้องเป็นคนละตัวอักษร
                if scores and scores[0][0] >= 0.72 and (len(scores) == 1 or scores[0][0] - scores[1][0] >= 0.15):
                    add[gid] = scores[0][1]
            if add:
                _fix_tounicode(doc, cmap_xref, add)
                fixed_total += len(add)
    return fixed_total


# ------------------------------------------------------------------ แก้บั๊ก MuPDF: ฟอนต์ใหญ่มาก + ตัวคูณเล็กมาก
_BIG_TF = re.compile(rb"\s\d{3,}(\.\d+)?\s+Tf")


def needs_text_scale_fix(page: pymupdf.Page) -> bool:
    """หน้าที่ใช้ Tf ขนาดหลักร้อย + Tm ย่อเล็ก (แบบ Microsoft Print to PDF) — MuPDF ลบข้อความแล้ว
    ระยะห่างตัวอักษร (TJ) หาย ทำให้คำอื่นในหน้าขยับ."""
    try:
        return bool(_BIG_TF.search(page.read_contents()))
    except Exception:
        return False


def normalize_text_scale(page: pymupdf.Page) -> bool:
    """เขียน content stream ใหม่ให้ขนาดฟอนต์เป็นค่าปกติ (ผลการแสดงผลเหมือนเดิมทุกจุด).
    Tm ถูกหารด้วยตัวคูณ k, ส่วน Tf/Td/TD/TL/Tc/Tw/Ts/" คูณด้วย k — TJ ไม่ต้องเปลี่ยน."""
    import pikepdf
    raw = page.read_contents()
    pdf = pikepdf.new()
    try:
        ops = pikepdf.parse_content_stream(pikepdf.Stream(pdf, raw))
    except Exception:
        return False
    out = []
    num = float
    k_cur = 1.0       # ตัวคูณของ BT ปัจจุบัน
    k_emit = 1.0      # ค่าใน graphics state ปัจจุบันถูกเขียนด้วยตัวคูณเท่าไร
    orig: dict = {}   # ค่าต้นฉบับของ text state: Tf=(font,size), Tc, Tw, TL, Ts
    stack = []
    changed = False

    def emit_state(k):
        if "Tf" in orig:
            out.append(([orig["Tf"][0], round(orig["Tf"][1] * k, 6)], pikepdf.Operator("Tf")))
        for op in ("Tc", "Tw", "TL", "Ts"):
            if op in orig:
                out.append(([round(orig[op] * k, 6)], pikepdf.Operator(op)))

    for operands, op in ops:
        name = str(op)
        try:
            if name == "q":
                stack.append((dict(orig), k_emit))
            elif name == "Q" and stack:
                orig, k_emit = stack.pop()
            elif name == "BT":
                out.append((operands, op))
                k_cur = 1.0
                if k_emit != 1.0:
                    emit_state(1.0); k_emit = 1.0
                continue
            elif name == "Tm":
                a, b, c, d, e, f = (num(x) for x in operands)
                det = abs(a * d - b * c) ** 0.5
                k = det if 0 < det < 0.5 else 1.0
                if k != 1.0:
                    out.append(([round(a / k, 9), round(b / k, 9), round(c / k, 9), round(d / k, 9), e, f], op))
                    changed = True
                else:
                    out.append((operands, op))
                k_cur = k
                if k_emit != k_cur:
                    emit_state(k_cur); k_emit = k_cur
                continue
            elif name == "Tf":
                orig["Tf"] = (operands[0], num(operands[1]))
                if k_emit != 1.0:
                    out.append(([operands[0], round(num(operands[1]) * k_emit, 6)], op)); continue
            elif name in ("Tc", "Tw", "TL", "Ts"):
                orig[name] = num(operands[0])
                if k_emit != 1.0:
                    out.append(([round(num(operands[0]) * k_emit, 6)], op)); continue
            elif name in ("Td", "TD") and k_emit != 1.0:
                if name == "TD":
                    orig["TL"] = -num(operands[1])
                out.append(([round(num(operands[0]) * k_emit, 6), round(num(operands[1]) * k_emit, 6)], op)); continue
            elif name == '"' and k_emit != 1.0:
                orig["Tw"], orig["Tc"] = num(operands[0]), num(operands[1])
                out.append(([round(num(operands[0]) * k_emit, 6), round(num(operands[1]) * k_emit, 6), operands[2]], op)); continue
            elif name == "TD":
                orig["TL"] = -num(operands[1])
        except Exception:
            return False
        out.append((operands, op))
    if not changed:
        return False
    data = pikepdf.unparse_content_stream(out)
    doc = page.parent
    x = doc.get_new_xref()
    doc.update_object(x, "<<>>")
    doc.update_stream(x, data)
    page.set_contents(x)
    return True


def fix_document(doc: pymupdf.Document) -> tuple[int, int]:
    """ซ่อมสิ่งที่มองไม่เห็นแต่ทำให้แก้/ค้นหาไม่ได้. คืน (รูปอักษรที่เติมค่า, หน้าที่ปรับรูปแบบ)."""
    glyphs = repair_text_layer(doc)
    pages = 0
    for page in doc:
        if needs_text_scale_fix(page) and normalize_text_scale(page):
            pages += 1
    return glyphs, pages
