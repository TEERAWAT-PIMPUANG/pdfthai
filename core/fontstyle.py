"""ตัวหนา / ตัวเอียง / ขีดเส้นใต้ (1 หรือ 2 เส้น) — ใช้ร่วมกันทั้งแก้ข้อความ เพิ่มข้อความ กล่องคอมเมนต์ และช่องฟอร์ม.

ตัวหนา/เอียง: ใช้ไฟล์ฟอนต์จริงของตระกูลเดียวกันก่อน ถ้าไม่มี (เช่น Tahoma ไม่มีตัวเอียงใน Windows) สร้างไฟล์ฟอนต์ใหม่
จากตัวปกติ (เอนเส้นโครงร่าง / ซ้อนให้หนา) — เป็นฟอนต์จริง จึงหน้าตาเท่ากันทั้งตอนพิมพ์ ตอนบันทึก และในโปรแกรมอื่น
"""
from __future__ import annotations

import copy
import hashlib
import io
import re
from functools import lru_cache
from pathlib import Path

import pymupdf

from .paths import app_dir

SLANT = 0.2126             # tan 12° เท่าตัวเอียงทั่วไป
HEAVY = 0.045              # ความหนาที่เพิ่ม (เท่าของขนาด)
_STYLE = re.compile(r"[\s_-]*\b(regular|normal|roman|book|bold|italic|oblique)\b", re.I)
_CACHE: dict = {}
_INFO: dict = {}
_SYNTH: set = set()        # ลายนิ้วมือของฟอนต์ที่สร้างขึ้น (ตัวแสดงผลต้องไม่เอนซ้ำ)


# ---------------------------------------------------------------- ไฟล์ฟอนต์หนา/เอียง
def _info(path: str) -> tuple[str, bool, bool]:
    """(ชื่อตระกูล, หนา, เอียง) ของไฟล์ฟอนต์."""
    if path not in _INFO:
        try:
            from .fontdb import sfnt_names, true_name
            f = pymupdf.Font(fontfile=path)
            n = true_name(f.name, sfnt_names(path))
            b = bool(f.is_bold) or bool(re.search(r"\bbold\b", n, re.I))
            i = bool(f.is_italic) or bool(re.search(r"\b(italic|oblique)\b", n, re.I))
            _INFO[path] = (re.sub(r"[^a-z0-9ก-๙]", "", _STYLE.sub("", n).lower()), b, i)
        except Exception:
            _INFO[path] = ("", False, False)
    return _INFO[path]


def _family(path: str) -> dict[tuple[bool, bool], str]:
    """ไฟล์ทั้งตระกูล: (หนา, เอียง) -> ไฟล์."""
    fam = _info(path)[0]
    k = ("fam", fam)
    if fam and k not in _CACHE:
        out = {}
        for p in (app_dir() / "fonts").glob("*.ttf"):
            f, b, i = _info(str(p))
            if f == fam:
                out.setdefault((b, i), str(p))
        try:
            from .fontdb import database
            for p, e in database().items():
                if re.sub(r"[^a-z0-9ก-๙]", "", _STYLE.sub("", e["name"]).lower()) == fam:
                    f, b, i = _info(p)
                    out.setdefault((b, i), p)
        except Exception:
            pass
        _CACHE[k] = out
    out = dict(_CACHE.get(k, {}))
    out[_info(path)[1:]] = path
    return out


def split(path: str) -> tuple[str, bool, bool]:
    """เลือก 'Tahoma Bold' จากรายการ = Tahoma + ติ๊กหนา (เอาติ๊กออกได้). ไม่มีตัวปกติในเครื่อง = คงไฟล์นั้นไว้."""
    _f, b, i = _info(path)
    reg = _family(path).get((False, False))
    return (reg, b, i) if (b or i) and reg else (path, False, False)


def variant(path: str, bold: bool, italic: bool) -> str:
    """ไฟล์ฟอนต์ตระกูลเดียวกันแบบหนา/เอียง (สร้างให้ถ้าไม่มี). สร้างไม่ได้ = ไฟล์ที่ใกล้ที่สุด."""
    bold, italic = bool(bold), bool(italic)
    if _info(path)[1:] == (bold, italic):
        return path
    k = ("var", path, bold, italic)
    if k not in _CACHE:
        fam = _family(path)
        out = fam.get((bold, italic))
        if not out:
            for src in ((bold, False), (False, italic), (False, False)):     # เริ่มจากของจริงที่ใกล้ที่สุด
                if src in fam and (bold >= src[0] and italic >= src[1]):
                    out = _synth_file(fam[src], bold and not src[0], italic and not src[1]) or fam[src]
                    break
        _CACHE[k] = out or path
    return _CACHE[k]


def _synth_file(path: str, bold: bool, italic: bool) -> str | None:
    if not (bold or italic):
        return path
    from .fontdb import _cache_file
    try:
        raw = Path(path).read_bytes()
        name = f"{Path(path).stem}-{'b' if bold else ''}{'i' if italic else ''}-{hashlib.md5(raw).hexdigest()[:8]}.ttf"
        out = _cache_file().parent / "styles" / name
        if not out.exists():
            data = synth(raw, bold, italic)
            if not data:
                return None
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
        _SYNTH.add(hashlib.md5(out.read_bytes()).hexdigest())
        return str(out)
    except Exception:
        return None


def is_synth(data: bytes) -> bool:
    return hashlib.md5(data).hexdigest() in _SYNTH


def synth(data: bytes, bold: bool, italic: bool) -> bytes | None:
    """สร้างฟอนต์เอียง/หนาจากฟอนต์ปกติ (เฉพาะอักษรละติน ไทย เครื่องหมายทั่วไป). None = สร้างไม่ได้."""
    k = ("syn", hashlib.md5(data).hexdigest(), bold, italic)
    if k not in _CACHE:
        try:
            _CACHE[k] = _synth(data, bold, italic)
            _SYNTH.add(hashlib.md5(_CACHE[k]).hexdigest())
        except Exception:
            _CACHE[k] = None
    return _CACHE[k]


def _synth(data: bytes, bold: bool, italic: bool) -> bytes:
    import logging
    from fontTools import subset
    from fontTools.pens.cu2quPen import Cu2QuPen
    from fontTools.pens.recordingPen import DecomposingRecordingPen
    from fontTools.pens.transformPen import TransformPen
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    from fontTools.ttLib import TTFont, newTable
    logging.getLogger("fontTools").setLevel(logging.ERROR)
    f = TTFont(io.BytesIO(data), fontNumber=0)
    if len(f.getGlyphOrder()) > 400 and "cmap" in f:
        o = subset.Options(); o.layout_features = ["*"]; o.name_IDs = ["*"]; o.notdef_outline = True; o.hinting = False
        s = subset.Subsetter(o)
        s.populate(unicodes=[*range(32, 0x250), *range(0x0E00, 0x0E5C), *range(0x2010, 0x2060), *range(0x20A0, 0x20C0),
                             0x2122, 0x2190, 0x2191, 0x2192, 0x2193, 0x2212, 0x2264, 0x2265, 0x25A0, 0x25CF])
        s.subset(f)
    gs, order = f.getGlyphSet(), f.getGlyphOrder()
    upm, cff = f["head"].unitsPerEm, "glyf" not in f
    t, d = (SLANT if italic else 0.0), (round(upm * HEAVY) if bold else 0)
    new = {}
    for g in order:
        rec = DecomposingRecordingPen(gs); gs[g].draw(rec)
        tt = TTGlyphPen(None)
        pen = Cu2QuPen(tt, upm / 1000, reverse_direction=True) if cff else tt
        for dx in ((0, d) if d else (0,)):
            rec.replay(TransformPen(pen, (1, 0, t, 1, dx, 0)))
        new[g] = tt.glyph()
    hmtx = f["hmtx"].metrics
    if cff:
        f["loca"], f["glyf"] = newTable("loca"), newTable("glyf")
        f["glyf"].glyphOrder, f["glyf"].glyphs = order, {}
        mp = newTable("maxp"); mp.tableVersion = 0x00010000; mp.numGlyphs = len(order)
        for a in ("maxZones", "maxTwilightPoints", "maxStorage", "maxFunctionDefs", "maxInstructionDefs", "maxStackElements",
                  "maxSizeOfInstructions", "maxComponentElements", "maxPoints", "maxContours", "maxCompositePoints",
                  "maxCompositeContours", "maxComponentDepth"):
            setattr(mp, a, 1 if a == "maxZones" else 0)
        f["maxp"] = mp
        f.sfntVersion = "\x00\x01\x00\x00"
        if "post" in f:
            f["post"].formatType = 3.0
    glyf = f["glyf"]
    for g in order:
        glyf[g] = new[g]
        new[g].recalcBounds(glyf)
        adv = hmtx[g][0]
        hmtx[g] = (adv + d if d and adv else adv, getattr(new[g], "xMin", 0) or 0)
    for tag in ("CFF ", "CFF2", "VORG", "fpgm", "prep", "cvt ", "cvar", "gasp", "hdmx", "LTSH", "VDMX", "DSIG", "fvar", "gvar",
                "avar", "HVAR", "MVAR", "STAT", "EBDT", "EBLC", "EBSC", "kern" if d else "    "):
        if tag in f:
            del f[tag]
    if t and "GPOS" in f:
        _slant_anchors(f["GPOS"].table, t)          # วรรณยุกต์ไทยยังอยู่ตรงสระหลังเอน
    # ชื่อใหม่: ไม่ชนกับฟอนต์จริงที่ติดตั้งอยู่ และยังรู้ว่าเป็นตัวหนา/เอียงเมื่อกลับมาแก้
    old = pymupdf.Font(fontbuffer=data).name or "Font"
    word = (" Bold" if d else "") + (" Italic" if t else "")
    fam = re.sub(r"\s+", " ", re.sub(r"\bRegular\b", "", old)).strip() + word
    if "name" not in f:
        f["name"] = newTable("name"); f["name"].names = []
    for nid, v in ((1, fam + " PT"), (2, "Regular"), (3, fam + " PT"), (4, fam + " PT"), (6, re.sub(r"[^A-Za-z0-9-]", "", fam.replace(" ", "-")) or "Font" + word.replace(" ", "-")),
                   (16, fam + " PT"), (17, "Regular")):
        f["name"].setName(v, nid, 3, 1, 0x409)
        f["name"].setName(v.encode("ascii", "ignore").decode() or "Font", nid, 1, 0, 0)
    f["head"].macStyle = 0
    if "OS/2" in f:
        f["OS/2"].fsSelection = 64
    out = io.BytesIO(); f.save(out)
    data2 = out.getvalue()
    pymupdf.Font(fontbuffer=data2)                  # เปิดไม่ได้ = ถือว่าสร้างไม่สำเร็จ
    return data2


def _slant_anchors(root, t: float) -> None:
    seen, todo = set(), [root]
    while todo:
        o = todo.pop()
        if id(o) in seen or o is None:
            continue
        seen.add(id(o))
        if isinstance(o, (list, tuple)):
            todo += o
        elif isinstance(o, dict):
            todo += o.values()
        elif type(o).__module__.startswith("fontTools"):
            if type(o).__name__ == "Anchor":
                o.XCoordinate = round(o.XCoordinate + t * o.YCoordinate)
                continue
            if hasattr(o, "ensureDecompiled"):
                o.ensureDecompiled()
            todo += vars(o).values()


# ---------------------------------------------------------------- ขีดเส้นใต้
def rule_ys(size: float, n: int) -> list[float]:
    """ระยะของเส้นใต้จากเส้นฐาน (pt): 1 หรือ 2 เส้น."""
    return [size * 0.13] if n == 1 else [size * 0.12, size * 0.23] if n == 2 else []


def rule_w(size: float) -> float:
    return max(0.4, size * 0.055)


def draw_rules(page, segs, dx: float = 0.0, dy: float = 0.0, look: dict | None = None) -> None:
    """segs = [(x0, x1, เส้นฐาน, จำนวนเส้น, ขนาด, สี)]. look = หน้าตาเส้นใต้ของไฟล์ (Paragraph.rule_look)."""
    for x0, x1, y, n, size, color in segs:
        offs, w = (look or {}).get(n, (None, 0))
        for off in [o * size for o in offs] if offs else rule_ys(size, n):
            page.draw_line((x0 + dx, y + off + dy), (x1 + dx, y + off + dy), color=color, width=w * size if offs else rule_w(size), overlay=True)


def text_rows(page) -> list[list[dict]]:
    """ตัวอักษรทุกตัวในหน้า แยกเป็นบรรทัดตามเส้นฐาน: [{c, x0, x1, y, size, color}]."""
    rows: list[list[dict]] = []
    for b in page.get_text("rawdict")["blocks"]:
        for ln in b.get("lines", []):
            for s in ln["spans"]:
                col = tuple((s["color"] >> k & 255) / 255 for k in (16, 8, 0))
                for c in s["chars"]:
                    e = {"c": c["c"], "x0": c["bbox"][0], "x1": c["bbox"][2], "y": c["origin"][1], "size": s["size"], "color": col}
                    row = next((r for r in rows if abs(r[0]["y"] - e["y"]) < s["size"] * 0.45), None)
                    row.append(e) if row else rows.append([e])
    return sorted(rows, key=lambda r: r[0]["y"])


def all_segs(page, n: int, size: float, color) -> list[tuple]:
    """ขีดเส้นใต้ทุกบรรทัดในหน้า (กล่องข้อความ/ช่องฟอร์ม: ทั้งกล่องแบบเดียวกัน)."""
    out = []
    for row in text_rows(page) if n else []:
        ink = [c for c in row if c["c"].strip()]
        if ink:
            out.append((min(c["x0"] for c in ink), max(c["x1"] for c in ink), ink[0]["y"], n, size, color))
    return out


def flag_segs(page, rows: list[list[tuple[str, int]]], size: float) -> list[tuple]:
    """ขีดเส้นใต้เฉพาะตัวอักษรที่ระบุ: rows = ข้อความแต่ละบรรทัด [(ตัวอักษร, จำนวนเส้น)] เทียบกับที่วางจริงใน page."""
    out = []
    want = [r for r in rows if any(c.strip() for c, _ in r)]
    for row, exp in zip(text_rows(page), want):
        ink = [c for c in row if c["c"].strip()]
        ex: list = []                               # สระอำถูกแยกเป็น 2 ตัวตอนวาด
        n_ink = 0
        two = sum(c["c"] == "\u0e33" for c in ink) == 0
        for c, u in exp:
            m = 0 if not c.strip() else 2 if (c == "\u0e33" and two) else 1
            ex.append((n_ink, m, u)); n_ink += m
        if not ink:
            continue
        k = len(ink) / max(n_ink, 1)                # ปกติ = 1 (นับไม่ตรง: เทียบตามสัดส่วน)
        i = 0
        while i < len(ex):
            u, j = ex[i][2], i
            while j < len(ex) and ex[j][2] == u:
                j += 1
            a, b = ex[i][0], ex[j - 1][0] + ex[j - 1][1]
            part = ink[int(round(a * k)): max(int(round(b * k)), int(round(a * k)) + 1)] if b > a else []
            if u and part:
                out.append((min(c["x0"] for c in part), max(c["x1"] for c in part), part[0]["y"], u, size, part[0]["color"]))
            i = j
    return out


# ------------------------------------------------------------------ ฟอนต์ที่ฝังมาหลายชุด
def _codes(tt) -> dict[int, str]:
    """รหัส Unicode -> รูปอักษร รวมฟอนต์สัญลักษณ์ (Wingdings, Symbol: ตารางของมันเป็นรหัส U+F0xx ที่ MuPDF ไม่อ่าน)."""
    m = dict(tt.getBestCmap() or {})
    for sub in tt["cmap"].tables:
        if (sub.platformID, sub.platEncID) == (3, 0):
            for c, g in sub.cmap.items():
                m.setdefault(c if c >= 0xF000 else 0xF000 + c, g)
    return m


@lru_cache(maxsize=32)
def whole(bufs: tuple, marks: tuple = ()) -> bytes | None:
    """รวมฟอนต์เดียวกันที่ไฟล์ฝังมาแยกชุด (Microsoft Word: ชุดอักษรไทย + ชุดตัวเลข/อังกฤษ) เป็นชุดเดียว และให้ 'ำ' ใช้ได้เมื่อมี ํ กับ า
    (Word วาด 'ำ' ด้วยสองตัวนั้น จึงไม่ฝังตัว 'ำ' มา) และให้ใช้ฟอนต์สัญลักษณ์ (☐ ☑ •) ได้.
    marks = ((รหัส, เลขรูปอักษร), …) สัญลักษณ์ที่ไฟล์บอกเองว่าใช้รูปไหน — Word วาด ☐ ด้วยรูปเลข 0 ("ไม่มีตัวนี้") ของฟอนต์ Symbol. คืน None = ไม่ใช่ฟอนต์ตัวเดียวกัน รวมไม่ได้."""
    import io
    from fontTools.pens.recordingPen import DecomposingRecordingPen
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    from fontTools.ttLib import TTFont
    from fontTools.ttLib.tables._c_m_a_p import CmapSubtable
    try:
        tts = [TTFont(io.BytesIO(b), recalcBBoxes=False) for b in bufs]
        maps = [_codes(t) for t in tts]
        drawn = [lambda g, t=t: t["glyf"][g].numberOfContours != 0 for t in tts]
        has = lambda k, c: c in maps[k] and drawn[k](maps[k][c])
        thai = [sum(has(k, c) for c in range(0x0E01, 0x0E5C)) for k in range(len(tts))]
        k0 = max(range(len(tts)), key=lambda k: (bool({"GSUB", "GPOS"} & set(tts[k].reader.keys())), thai[k], len(maps[k])))      # ชุดที่จัดรูปไทยได้เป็นหลัก
        to, cmap = tts[k0], dict(maps[k0])
        for k, t in enumerate(tts):
            if k == k0:
                continue
            if t["maxp"].numGlyphs != to["maxp"].numGlyphs or t["head"].unitsPerEm != to["head"].unitsPerEm \
                    or any(t.getGlyphID(g) != to.getGlyphID(cmap[c]) for c, g in maps[k].items() if c in cmap):
                return None
            glyphs = t.getGlyphSet()
            for i, g in enumerate(t.getGlyphOrder()):
                me = to.getGlyphName(i)
                if to["glyf"][me].numberOfContours == 0 and (t["glyf"][g].numberOfContours != 0 or t["hmtx"][g][0] and not to["hmtx"][me][0]):
                    rec, pen = DecomposingRecordingPen(glyphs), TTGlyphPen(None)
                    glyphs[g].draw(rec); rec.replay(pen)
                    to["glyf"][me] = pen.glyph(); to["glyf"][me].recalcBounds(to["glyf"]); to["hmtx"][me] = t["hmtx"][g]
            cmap.update((c, to.getGlyphName(t.getGlyphID(g))) for c, g in maps[k].items() if c not in cmap)
        spare = (g for g in to.getGlyphOrder()[3:] if to["glyf"][g].numberOfContours == 0 and g not in cmap.values())
        for c, i in marks:
            if to["glyf"][to.getGlyphName(i)].numberOfContours == 0 or c in cmap and i:
                continue
            cmap[c] = to.getGlyphName(i)
            if not i:                           # รหัสที่ชี้ไปรูปเลข 0 ถือว่าไม่มี: ลอกรูปไปไว้ช่องว่าง
                g = next(spare); to["glyf"][g] = copy.deepcopy(to["glyf"][cmap[c]]); to["hmtx"][g] = to["hmtx"][cmap[c]]; cmap[c] = g
        ok = lambda c: c in cmap and to["glyf"][cmap[c]].numberOfContours != 0
        am = not ok(0x0E33) and ok(0x0E4D) and ok(0x0E32)
        if am:                                  # ตัวจัดรูปอักษรแยก 'ำ' เป็น ํ + า เสมอ รหัสนี้มีไว้บอกว่าฟอนต์มีตัวนี้และกว้างเท่า า
            cmap[0x0E33] = cmap[0x0E32]
        apple = [k for k in ("morx", "mort", "kerx", "feat", "trak") if k in to] if "GSUB" in to else []
        if len(tts) == 1 and not am and not apple and cmap == (to.getBestCmap() or {}):
            return bufs[0]
        for k in apple:                         # ตารางจัดอักษรของ Apple (ฟอนต์ TH Sarabun): มีอยู่แล้ว 'ำ' ไม่ถูกแยกเป็น ํ + า และวางวรรณยุกต์ไม่เหมือน Word
            del to[k]
        real = lambda sub: sub.isUnicode() and (sub.platformID, sub.platEncID) != (3, 0) and sub.format in (4, 12)
        if not any(map(real, to["cmap"].tables)):
            sub = CmapSubtable.newSubtable(4); sub.platformID, sub.platEncID, sub.language, sub.cmap = 3, 1, 0, {}
            to["cmap"].tables.append(sub)
        for sub in to["cmap"].tables:
            if real(sub):
                sub.cmap = {c: g for c, g in cmap.items() if sub.format == 12 or c < 0x10000}
        out = io.BytesIO(); to.save(out, reorderTables=None)
        return out.getvalue()
    except Exception:
        return bufs[0] if len(bufs) == 1 else None
