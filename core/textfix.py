"""ซ่อมชั้นข้อความที่ถอดออกมาเพี้ยน (เช่น 'เรืÉอง', 'ŚŝŞš') ของไฟล์จาก Microsoft Print to PDF ฯลฯ.

สาเหตุ: ไฟล์ไม่มีตาราง ToUnicode ให้รูปอักษรบางตัว (วรรณยุกต์ที่ถูกขยับตำแหน่ง, ตัวเลขแบบอื่น)
โปรแกรมอ่าน PDF จึงเดาเป็นรหัสรูปอักษรตรงๆ -> ได้ตัวละตินแปลกๆ.

วิธีซ่อม: วาดรูปอักษรที่ไม่รู้ค่า เทียบรูปร่างกับรูปอักษรที่รู้ค่าในฟอนต์เดียวกัน
(วรรณยุกต์ที่ถูกยกขึ้นมีรูปเหมือนตัวปกติ แค่ตำแหน่งต่าง) แล้วเติมลงตาราง ToUnicode.
ไฟล์ที่จดสระ/วรรณยุกต์เป็นพยัญชนะ (Crystal Reports) ดู thaimarks.py.
"""
from __future__ import annotations

import io
import re
from contextlib import contextmanager
from decimal import Decimal

import pymupdf

from . import heavy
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
            m = re.search(r"/ToUnicode (\d+) \d+ R", obj)
            if not m or "/Identity-H" not in obj:
                continue
            chars = seen.get(key(basefont), set())
            cmap_xref = int(m.group(1))
            old = _parse_cmap(doc.xref_stream(cmap_xref) or b"")          # ตารางเสีย = ไม่มีตาราง ฟอนต์อื่นต้องได้ซ่อมต่อ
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


# ------------------------------------------------------------------ แก้บั๊ก MuPDF: ตัวกรองเนื้อหน้าทำระยะห่างตัวอักษรหาย
_BIG_TF = re.compile(rb"[\s-]\d{3,}(\.\d*)?\s+Tf")
_TZ = re.compile(rb"(-?[\d.]+)\s+Tz\b")


def _drifts(data: bytes) -> bool:
    """MuPDF กรองเนื้อหน้า (apply_redactions / clean_contents) แล้วระยะ TJ เพี้ยน 2 แบบ ทำให้คำอื่นในหน้าขยับ:
    Tf หลักร้อย + Tm ย่อเล็ก (Microsoft Print to PDF) = ระยะหายหมด, บีบ/ยืดตัวอักษรด้วย Tz = ระยะผิดสัดส่วน."""
    return b"Tf" in data and bool(_BIG_TF.search(data)) or b"Tz" in data and any(float(m[1]) != 100 for m in _TZ.finditer(data) if re.fullmatch(rb"-?\d*\.?\d*", m[1]) and re.search(rb"\d", m[1]))


def needs_text_scale_fix(page: pymupdf.Page) -> bool:
    try:
        return _drifts(page.read_contents())
    except Exception:
        return False


def _even(raw: bytes) -> bytes | None:
    """เขียน content stream ใหม่: ขนาดฟอนต์เป็นค่าปกติ และไม่มี Tz (ย้ายไปอยู่ใน Tm). ภาพเหมือนเดิมทุกจุด. None = ไม่ต้องแก้/แก้ไม่ได้.
    ทุกคำสั่งขึ้นบรรทัด (Td TD T* ' ") กลายเป็น Tm ที่คำนวณแล้ว — ตัวเลขใน TJ ไม่ต้องเปลี่ยน."""
    import pikepdf
    Op, pdf, used = pikepdf.Operator, pikepdf.new(), False
    n = lambda v: Decimal(f"{v:.9f}".rstrip("0").rstrip(".") or "0")

    def state(want):                                              # เขียนเฉพาะค่าที่ต่างจากที่เขียนไปแล้ว
        for x, y in want.items():
            old = done.get(x, ("", 0.0) if x == "Tf" else 100.0 if x == "Tz" else 0.0)
            if (old[0] != y[0] or abs(old[1] - y[1]) > 1e-7) if x == "Tf" else abs(old - y) > 1e-7:
                done[x] = y; out.append(([y[0], n(y[1])] if x == "Tf" else [n(y)], Op(x)))
    try:
        ops = pikepdf.parse_content_stream(pikepdf.Stream(pdf, raw))
        st = {"Tz": 1.0, "TL": 0.0}; stack, out = [], []          # ค่าในไฟล์เดิม
        done: dict = {}; done_stack = []                          # ค่าที่เขียนออกไปแล้ว
        line, k, h, fresh = pymupdf.Matrix(1, 1), 1.0, 1.0, False  # บรรทัดปัจจุบัน, ตัวคูณขนาด, การบีบที่อยู่ใน Tm แล้ว, รอเขียน Tm
        for operands, op in ops:
            name = str(op); v = [float(x) for x in operands] if name in ("Tm", "Td", "TD", "Tc", "Tw", "TL", "Ts", "Tz") else ()
            if name == "q":
                stack.append(dict(st)); done_stack.append(dict(done))
            elif name == "Q" and stack:
                st, done = stack.pop(), done_stack.pop()
            elif name == "BT":
                line, k, h, fresh = pymupdf.Matrix(1, 1), 1.0, 1.0, True
            elif name == "Tm":
                line, fresh = pymupdf.Matrix(*v), True
                det = abs(line.a * line.d - line.b * line.c) ** 0.5; k = det if 0 < det < 0.5 else 1.0
                continue
            elif name in ("Td", "TD"):
                st["TL"] = -v[1] if name == "TD" else st["TL"]
                line, fresh = pymupdf.Matrix(1, 0, 0, 1, *v) * line, True
                continue
            elif name == "T*":
                line, fresh = pymupdf.Matrix(1, 0, 0, 1, 0, -st["TL"]) * line, True
                continue
            elif name == "Tf":
                st["Tf"] = (operands[0], float(operands[1])); continue
            elif name in ("Tc", "Tw", "TL", "Ts"):
                st[name] = v[0]; continue
            elif name == "Tz":
                st["Tz"] = v[0] / 100; continue
            elif name in ("Tj", "TJ", "'", '"'):
                if name == '"':
                    st["Tw"], st["Tc"] = float(operands[0]), float(operands[1])
                if name in ("'", '"'):
                    line, fresh = pymupdf.Matrix(1, 0, 0, 1, 0, -st["TL"]) * line, True
                k_ = k if "Tf" in st else 1.0                     # ฟอนต์มาจากหน้าที่เรียกฟอร์มนี้: ปรับขนาดไม่ได้
                if fresh:
                    h, fresh = st["Tz"] or 1.0, False; used = used or k_ != 1 or h != 1
                    out.append(([*(n(x / k_) for x in (line.a * h, line.b * h, line.c, line.d)), n(line.e), n(line.f)], Op("Tm")))
                state({"Tz": st["Tz"] / h * 100, **({"Tf": (st["Tf"][0], st["Tf"][1] * k_)} if "Tf" in st else {}),      # Tz เปลี่ยนกลางบรรทัด: เหลือส่วนต่างไว้
                       **{x: st[x] * k_ for x in ("Tc", "Tw", "Ts") if x in st}})
                out.append(([operands[-1]], Op("TJ" if name == "TJ" else "Tj")))
                continue
            elif name == "Do":                                    # ฟอร์มรับค่าตัวอักษรจากหน้าไปใช้ต่อ
                state({"Tz": st["Tz"] * 100, **{x: st[x] for x in ("Tf", "Tc", "Tw", "TL", "Ts") if x in st}})
            out.append((operands, op))
        return pikepdf.unparse_content_stream(out) if used else None
    except Exception:
        return None


def normalize_text_scale(page: pymupdf.Page) -> bool:
    """เขียนเนื้อหน้าใหม่ให้ตัวกรองของ MuPDF ไม่ทำข้อความขยับ (ผลการแสดงผลเหมือนเดิมทุกจุด)."""
    data = _even(page.read_contents())
    if not data:
        return False
    doc = page.parent
    page.set_contents(heavy.new(doc, data))
    return True


def steady(page: pymupdf.Page) -> None:
    """เรียกก่อนกรองเนื้อหน้าทุกครั้ง (pagetree.erase_rects / clean_contents): ทั้งหน้า และเนื้อในฟอร์มที่หน้านั้นวางไว้."""
    if needs_text_scale_fix(page):
        normalize_text_scale(page)
    doc = page.parent
    for x in {t[0] for t in doc.get_page_xobjects(page.number)}:
        try:
            raw = doc.xref_stream(x)
        except Exception:
            continue
        data = _even(raw) if raw and _drifts(raw) else None
        if data:
            heavy.put(doc, x, data)


# ------------------------------------------------------------------ แก้บั๊ก MuPDF 1.28: ลบตัวอักษรกลางคำสั่ง ข้อความที่เหลือเลื่อนไปซ้าย
_SPACES = re.compile(rb"begincodespacerange(.*?)endcodespacerange", re.S)
_JOIN = re.compile(rb"\((?:\\.|[^\\()]|\((?:\\.|[^\\()])*\))*\)|<[0-9A-Fa-f]*>(?!>)", re.S)


def _code_sizes(page: pymupdf.Page) -> dict[tuple[int, str], int]:
    """(xref ของฟอร์ม หรือ 0 = หน้า, ชื่อฟอนต์) -> กี่ไบต์ต่อตัวอักษร (-1 / -2 = จีน เกาหลี / ญี่ปุ่นแบบเก่า: 1 หรือ 2 ไบต์ตามตัวแรก)."""
    doc, out = page.parent, {}
    for xref, _ext, kind, _base, name, enc, ref in page.get_fonts(full=True):
        n = 1
        if kind == "Type0":
            t, v = doc.xref_get_key(xref, "Encoding") if xref else ("name", enc or "")      # 0 = ฟอนต์เขียนไว้ในทะเบียนของหน้าตรงๆ
            if t == "xref":
                sizes = {len(h) // 2 for m in _SPACES.finditer(doc.xref_stream(int(v.split()[0])) or b"") for h in re.findall(rb"<([0-9A-Fa-f]+)>", m[1])}
                n = sizes.pop() if len(sizes) == 1 else 0
            else:
                n = (-2 if "RKSJ" in v else -1 if any(w in v for w in ("GBK-", "GBKp", "GB-EUC", "GBpc", "B5", "UHC", "KSC-EUC", "KSCpc")) else
                     2 if any(w in v for w in ("Identity", "UCS2", "UTF16")) or v in ("/H", "/V") else 0)
        if n:
            out[ref, name] = n
    return out


def _codes(t: bytes, n: int) -> list[bytes]:
    if n > 0:
        return [t[k:k + n] for k in range(0, len(t), n)]
    out, k = [], 0
    while k < len(t):
        w = 1 if t[k] <= 0x80 or n == -2 and 0xA0 <= t[k] <= 0xDF else 2
        out.append(t[k:k + w]); k += w
    return out


def _apart(raw: bytes, size: dict[str, int]) -> bytes | None:
    """เขียนทุกคำสั่งวางข้อความ (TJ Tj ' ") เป็น TJ ที่สตริงละหนึ่งตัวอักษร (ภาพเหมือนเดิม). None = ไม่มีอะไรต้องแยก."""
    import pikepdf
    Op, S, out, font, stack, used = pikepdf.Operator, pikepdf.String, [], None, [], False
    pdf = pikepdf.new()                                       # ต้องมีชื่อถือไว้: ไม่งั้นถูกทิ้งก่อนอ่าน stream เสร็จ
    try:
        for ins in pikepdf.parse_content_stream(pikepdf.Stream(pdf, raw)):
            name = str(ins.operator)
            if name == "q":
                stack.append(font)
            elif name == "Q" and stack:
                font = stack.pop()
            elif name == "Tf":
                font = str(ins.operands[0])[1:]
            elif name in ("TJ", "Tj", "'", '"') and (n := size.get(font)):
                if name == '"':                                    # aw ac สตริง: ตั้งช่องไฟแล้วขึ้นบรรทัดใหม่
                    out += [([ins.operands[0]], Op("Tw")), ([ins.operands[1]], Op("Tc"))]
                if name in ("'", '"'):
                    out.append(([], Op("T*")))
                arr = []
                for x in ins.operands[0] if name == "TJ" else [ins.operands[-1]]:
                    if isinstance(x, S):
                        arr += map(S, _codes(bytes(x), n))
                    else:
                        arr.append(x)
                used = used or len(arr) > 1
                ins = ([pikepdf.Array(arr)], Op("TJ"))
            out.append(ins)
        return pikepdf.unparse_content_stream(out) if used else None
    except Exception:
        return None


def _together(raw: bytes) -> bytes:
    """ต่อสตริงที่อยู่ติดกันกลับเป็นสตริงเดียว."""
    if b"ID" in raw and re.search(rb"\bBI\b", raw):              # มีรูปฝังในคำสั่ง: ข้อมูลรูปอาจหน้าตาเหมือนสตริง ปล่อยไว้แบบแยก
        return raw
    out, at, last = [], 0, None                               # last = (ชนิด, ตำแหน่งที่จบ) ของสตริงก่อนหน้า
    for m in _JOIN.finditer(raw):
        t = m[0]
        if last and last[0] == t[:1] and not raw[last[1]:m.start()].strip():
            out[-1] = out[-1][:-1]; out.append(t[1:])
        else:
            out += [raw[at:m.start()], t]
        at = m.end(); last = (t[:1], at)
    return b"".join(out) + raw[at:]


def _forms(page: pymupdf.Page) -> set[int]:
    return {t[0] for t in page.parent.get_page_xobjects(page.number)}


@contextmanager
def letters_apart(page: pymupdf.Page):
    """คร่อมการลบเนื้อหน้า. MuPDF 1.28: ตัวแรกที่ลบกลางสตริงใน TJ ไม่ถูกนับระยะ ข้อความหลังจากนั้นบนบรรทัดเลื่อนไปซ้ายหนึ่งตัวอักษร
    (แก้แล้วในรุ่นถัดไปของ MuPDF: sent_tm ใน pdf-op-filter.c). สตริงละหนึ่งตัว = ไม่มีตัวไหนอยู่กลางสตริง."""
    doc, size, was = page.parent, _code_sizes(page), {}        # was: xref -> (เนื้อเดิม, เนื้อที่แยกแล้ว)
    data = _apart(page.read_contents(), {n: k for (r, n), k in size.items() if not r})
    if data:
        x = doc.get_new_xref(); doc.update_object(x, "<<>>"); doc.update_stream(x, data, compress=False); page.set_contents(x); was[x] = (None, data)      # ไม่บีบ: MuPDF เขียนทับทันที (บีบช้ากว่าลบ 5 เท่า)
    for f in _forms(page):
        raw = doc.xref_stream(f)
        if raw and (data := _apart(raw, {n: k for (r, n), k in size.items() if r == f})):
            doc.update_stream(f, data, compress=False); was[f] = (raw, data)
    try:
        yield
    finally:                                                             # ลบไม่สำเร็จก็ต้องคืนเนื้อเดิม
        page = doc[page.number] if was else page
        for x in {*page.get_contents(), *_forms(page), *was} if was else ():
            raw = doc.xref_stream(x); old, mine = was.get(x, (None, None))
            data = old if old and raw == mine else _together(raw or b"")     # ฟอร์มที่หน้าอื่นใช้ร่วม: MuPDF ลบในสำเนา ตัวเดิมต้องกลับเป็นเหมือนเดิม
            if raw and data != raw:
                heavy.put(doc, x, data) if data is old else doc.update_stream(x, data, compress=False)


# ------------------------------------------------------------------ แก้บั๊ก MuPDF 1.28: ตัวหนาแบบวาดเส้นขอบ (Tr 1/2/5/6) อ้วนหรือผอมไปทั้งหน้าหลังกรอง
_STROKED = re.compile(rb"(?<![\d.])[1256]\s+Tr\b")
_PIN = b"9876543 9876543"                                    # จุดไกลนอกกระดาษเสมอ แม้หน้าที่ย่อพิกัดไว้
_PINS = re.compile(rb"9876543 9876543 m\s+9876543 9876543 l\s+S\s*")


def _pin(raw: bytes) -> bytes | None:
    """วางเส้นยาวศูนย์นอกกระดาษไว้ก่อนข้อความที่วาดเส้นขอบ เมื่อความหนา/แบบเส้นเพิ่งเปลี่ยน. ตัวกรองเขียนคำสั่ง w J j M d ออกมา
    เฉพาะตอนเจอเส้น ไม่เขียนตอนเจอข้อความ (ความหนาจึงหาย). None = ไม่มีข้อความแบบนี้."""
    if not _STROKED.search(raw):
        return None
    import pikepdf
    Op, out, mode, stale, stack, used = pikepdf.Operator, [], 0, False, [], False
    far, pdf = [9876543, 9876543], pikepdf.new()
    try:
        for ins in pikepdf.parse_content_stream(pikepdf.Stream(pdf, raw)):
            name = str(ins.operator)
            if name == "q":
                stack.append((mode, stale))
            elif name == "Q" and stack:
                mode, stale = stack.pop()
            elif name == "Tr":
                mode = int(ins.operands[0])
            elif name in ("w", "J", "j", "M", "d", "gs"):
                stale = True
            elif name in ("S", "s", "B", "B*", "b", "b*"):
                stale = False
            elif name in ("Tj", "TJ", "'", '"') and stale and mode in (1, 2, 5, 6):
                out += [(far, Op("m")), (far, Op("l")), ([], Op("S"))]; stale, used = False, True
            out.append(ins)
        return pikepdf.unparse_content_stream(out) if used else None
    except Exception:
        return None


@contextmanager
def strokes_kept(doc: pymupdf.Document, numbers):
    """คร่อมทุกคำสั่งที่กรองเนื้อหน้า (apply_redactions / clean_contents / scrub): ความหนาเส้นขอบของตัวอักษรอยู่ครบ."""
    was: dict = {}                                            # ฟอร์ม -> (เนื้อเดิม, เนื้อที่วางหมุดแล้ว)
    for i in numbers:
        page = doc[i]
        if data := _pin(page.read_contents()):
            page.set_contents(heavy.new(doc, data)); was.setdefault(0, None)
        for f in _forms(page):
            raw = doc.xref_stream(f)
            if raw and (data := _pin(raw)):
                heavy.put(doc, f, data); was[f] = (raw, data)
    try:
        yield
    finally:
        for x in {x for i in numbers for x in (*doc[i].get_contents(), *_forms(doc[i]))} | set(was) - {0} if was else ():
            raw = doc.xref_stream(x) or b""
            if _PIN in raw:
                old, mine = was.get(x) or (None, None)
                heavy.put(doc, x, old if raw == mine else _PINS.sub(b"", raw))


def tidy(page: pymupdf.Page) -> None:
    """แทน page.clean_contents() ทุกที่: ตัวกรองของ MuPDF ไม่ทำข้อความขยับและตัวหนาไม่อ้วน."""
    steady(page)
    with strokes_kept(page.parent, [page.number]):
        page.clean_contents()


class Fixed(tuple):
    """(รูปอักษรที่ซ่อม, หน้าที่ปรับรูปแบบ) + unsure = สระ/วรรณยุกต์ที่อ่านจากรูปแล้วยังไม่แน่ใจ, named = ฟอนต์ที่แก้ชื่อ."""
    unsure, named = "", 0


def fix_document(doc: pymupdf.Document) -> Fixed:
    """ซ่อมสิ่งที่มองไม่เห็นแต่ทำให้แก้/ค้นหาไม่ได้. คืน (รูปอักษรที่เติมค่า, หน้าที่ปรับรูปแบบ)."""
    from . import thaimarks
    named = thaimarks.rename(doc); marks, unsure = thaimarks.cure(doc)
    glyphs = marks + repair_text_layer(doc)
    pages = 0
    for page in doc:
        if _BIG_TF.search(page.read_contents()) and normalize_text_scale(page):      # Tz: ปรับตอนจะลบ (steady) ไม่ใช่ทุกหน้าตอนเปิด
            pages += 1
    out = Fixed((glyphs, pages)); out.unsure, out.named = unsure, named
    return out
