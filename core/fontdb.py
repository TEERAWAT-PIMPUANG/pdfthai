"""ฐานข้อมูลฟอนต์ในเครื่อง + ระบุฟอนต์จากความกว้างตัวอักษร.

นับฟอนต์มาตรฐานราชการไทยที่มากับโปรแกรม (fonts/thai) เป็นฟอนต์ในเครื่องด้วย: แก้ข้อความได้ฟอนต์เดิมโดยไม่ต้องลงฟอนต์.
ใช้เมื่อชื่อฟอนต์ใน PDF ถูกลบ (เช่น 'CIDFont+F1' จาก Microsoft Print to PDF):
เทียบความกว้างของตัวอักษรที่ไฟล์ใช้ กับฟอนต์ทุกตัวในเครื่อง -> ได้ฟอนต์ที่ตรงกัน.
สแกนครั้งแรกแล้วเก็บแคชไว้ที่ %APPDATA%/PDFThai/fontdb.json (ครั้งถัดไปเร็ว).
"""
from __future__ import annotations

import io
import json
import os
import re
import struct
from pathlib import Path

import pymupdf

from .paths import app_dir

# ตัวอักษรที่เก็บความกว้างไว้เทียบ: ASCII + ไทย
_CPS = list(range(32, 127)) + list(range(0x0E01, 0x0E5C))
_DB: dict | None = None
_READ: dict = {}                    # ฟอนต์ที่อ่านแล้วในการเปิดครั้งนี้: หน้าจอต้องใช้ก่อนสแกนเบื้องหลังเสร็จ ไม่ต้องอ่านซ้ำ
_NAMES: tuple = (None, {})          # (ฐานข้อมูลที่ใช้สร้าง, ชื่อ -> ไฟล์)
_BASE14 = {"helv": "Helvetica (ฟอนต์มาตรฐาน PDF)", "hebo": "Helvetica Bold (ฟอนต์มาตรฐาน PDF)",
           "tiro": "Times (ฟอนต์มาตรฐาน PDF)", "tibo": "Times Bold (ฟอนต์มาตรฐาน PDF)",
           "cour": "Courier (ฟอนต์มาตรฐาน PDF)", "cobo": "Courier Bold (ฟอนต์มาตรฐาน PDF)"}


def norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def bundled_dir() -> Path:
    """ฟอนต์มาตรฐานราชการไทย + TH Sarabun New ที่มากับโปรแกรม (สัญญาอนุญาตอยู่ในโฟลเดอร์เดียวกัน)."""
    return app_dir() / "fonts" / "thai"


def is_bundled(path) -> bool:
    return Path(path).parent == bundled_dir()


def font_dirs() -> list[Path]:
    """ฟอนต์ที่ผู้ใช้ลงไว้มาก่อน ของที่มากับโปรแกรมท้ายสุด (ชื่อซ้ำ = ใช้ของเครื่อง)."""
    return _system_dirs() + [bundled_dir()]


def _system_dirs() -> list[Path]:
    if os.name == "nt":
        dirs = [Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"]
        if os.environ.get("LOCALAPPDATA"):
            dirs.append(Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "Windows" / "Fonts")
        return dirs
    return [Path("/usr/share/fonts"), Path("/usr/local/share/fonts"), Path.home() / ".fonts"]


def _cache_file() -> Path:
    base = Path(os.environ.get("APPDATA") or Path.home() / ".config") / "PDFThai"
    return base / "fontdb.json"


def _widths(f: pymupdf.Font) -> dict[str, float]:
    out = {}
    for cp in _CPS:
        if f.has_glyph(cp):
            out[str(cp)] = round(f.glyph_advance(cp), 4)
    return out


def sfnt_names(path) -> dict[int, str]:
    """ชื่อในตารางชื่อของ Windows ภาษาอังกฤษ (1 ตระกูล, 2 แบบ, 6 PostScript). อ่านไม่ได้ = {}."""
    try:
        with open(path, "rb") as f:
            head = f.read(12)
            if head[:4] == b"ttcf":
                f.seek(12); f.seek(struct.unpack(">I", f.read(4))[0]); head = f.read(12)
            n = struct.unpack(">H", head[4:6])[0]; tables = f.read(16 * n)
            at = next((struct.unpack(">II", tables[k + 8:k + 16]) for k in range(0, 16 * n, 16) if tables[k:k + 4] == b"name"), None)
            if at is None:
                return {}
            f.seek(at[0]); d = f.read(at[1])
        count, base = struct.unpack(">HH", d[2:6]); out: dict[int, str] = {}
        for k in range(6, 6 + 12 * count, 12):
            plat, _enc, lang, which, size, pos = struct.unpack(">6H", d[k:k + 12])
            if plat == 3 and which in (1, 2, 6) and lang == 0x409:
                out[which] = d[base + pos:base + pos + size].decode("utf-16-be", "replace").strip("\0 ")
        return out
    except (OSError, struct.error, IndexError):
        return {}


def true_name(name: str, names: dict[int, str]) -> str:
    """ชื่อฟอนต์ที่ผู้ใช้รู้จัก. MuPDF ตัดชื่อที่ 31 ตัวอักษร และอ่านชื่อที่มีอักษรไทยไม่ได้ จึงหยิบชื่อของฟอนต์ต้นแบบมาแทน:
    "TH SarabunIT๙" ถูกเรียกว่า "TH SarabunPSK" แล้วเลข 0-9 กลายเป็นเลขไทย."""
    fam = names.get(1, "")
    return f"{fam} {names.get(2, '')}".strip() if fam and (not fam.isascii() or len(name) >= 31) else name


def renamed(path: str) -> bytes | None:
    """สำเนาในหน่วยความจำที่มีชื่อตระกูลของตัวเอง ใช้แสดงบนจอเท่านั้น. None = ใช้ไฟล์ตรง ๆ ได้.
    Qt เรียก TH SarabunIT๙ กับ TH SarabunPSK ด้วยชื่อเดียวกัน: ใช้ทั้งสองแบบในไฟล์เดียว ตัวที่เห็นตอนพิมพ์สลับกัน (เลขไทย/อารบิก)."""
    fam = sfnt_names(path).get(1, "")
    if not fam or fam.isascii():
        return None
    try:
        from fontTools.ttLib import TTFont
        with TTFont(path, fontNumber=0) as t:
            tab = t["name"]; style = tab.getDebugName(2) or "Regular"; fam = f"{fam.encode('ascii', 'ignore').decode()} PDFThai"
            tab.names = [n for n in tab.names if n.nameID not in (1, 3, 4, 6, 16, 17, 18, 21, 22)]
            for which, s in ((1, fam), (3, f"{fam} {style}"), (4, f"{fam} {style}"), (6, f"{fam}-{style}".replace(" ", ""))):
                tab.setName(s, which, 3, 1, 0x409); tab.setName(s, which, 1, 0, 0)
            out = io.BytesIO(); t.save(out)
            return out.getvalue()
    except Exception:
        return None


def database() -> dict[str, dict]:
    """path -> {name, mu (ชื่อที่ MuPDF เรียก), ps, mtime, w: {codepoint: advance(em)}}."""
    global _DB
    if _DB is not None:
        return _DB
    cache = {}
    try:
        cache = json.loads(_cache_file().read_text(encoding="utf-8"))
    except Exception:
        pass
    db, changed = {}, False
    for d in font_dirs():
        if not d.exists():
            continue
        for f in sorted(d.rglob("*")):
            if f.suffix.lower() not in (".ttf", ".otf", ".ttc"):
                continue
            try:
                st = f.stat()
            except OSError:
                continue
            key = str(f)
            ent = _READ.get(key) or cache.get(key)
            if ent and "mu" in ent and ent.get("mtime") == int(st.st_mtime) and ent.get("size") == st.st_size:
                db[key] = ent
                continue
            if st.st_size > 25 * 2**20:  # ฟอนต์จีน/ญี่ปุ่นขนาดใหญ่ ไม่ใช่เป้าหมาย
                continue
            try:
                fo = pymupdf.Font(fontbuffer=f.read_bytes()); names = sfnt_names(key)     # ห้าม fontfile=: MuPDF อ่านดิสก์โดยไม่ปล่อย GIL หน้าจอค้างจนอ่านจบ
                db[key] = _READ[key] = {"name": true_name(fo.name, names), "mu": fo.name, "ps": names.get(6, ""), "mtime": int(st.st_mtime), "size": st.st_size,
                           "bold": bool(fo.is_bold), "italic": bool(fo.is_italic), "w": _widths(fo)}
                changed = True
            except Exception:
                continue
    if changed:
        try:
            _cache_file().parent.mkdir(parents=True, exist_ok=True)
            _cache_file().write_text(json.dumps(db), encoding="utf-8")
        except Exception:
            pass
    _DB = db
    return db


def by_name() -> dict[str, str]:
    """ชื่อฟอนต์ (normalize) -> ไฟล์."""
    global _NAMES
    db = database(); idx: dict[str, str] = {}
    if _NAMES[0] is db:
        return _NAMES[1]
    for path, ent in db.items():
        idx.setdefault(norm(ent["name"]), path)
        idx.setdefault(norm(Path(path).stem), path)
    for path, ent in db.items():        # ชื่อ PostScript = ชื่อที่ Word เขียนลงไฟล์ PDF
        if norm(ent["ps"]):
            idx.setdefault(norm(ent["ps"]), path)
    _NAMES = (db, idx)
    return idx


def font_list() -> list[tuple[str, str]]:
    """[(ชื่อที่แสดง, ไฟล์)] เรียงตามชื่อ — ใช้ในช่องเลือกฟอนต์."""
    seen, out = set(), []
    for path, ent in sorted(database().items(), key=lambda kv: kv[1]["name"].lower()):
        if ent["name"] in seen:
            continue
        seen.add(ent["name"])
        out.append((ent["name"], path))
    return out


def identify(font_bytes: bytes, chars: set[str], italic: bool = False, bold: bool = False) -> tuple[str, str, float] | None:
    """หาฟอนต์ในเครื่อง (หรือฟอนต์มาตรฐาน PDF) ที่ความกว้างตัวอักษรตรงกับฟอนต์ที่ฝังมา.
    คืน (ไฟล์ หรือ 'base14:รหัส', ชื่อ, ค่าคลาดเคลื่อนเฉลี่ย em) — None ถ้าเทียบไม่ได้."""
    try:
        emb = pymupdf.Font(fontbuffer=font_bytes)
    except Exception:
        return None
    probe = {}
    for c in chars:
        cp = ord(c)
        if cp in _CPS and cp != 32 and emb.has_glyph(cp):
            probe[str(cp)] = emb.glyph_advance(cp)
    if len(probe) < 6:
        return None
    cands = [(p, e["name"], e["w"], e.get("italic", False), e.get("bold", False)) for p, e in database().items()]
    for code, label in _BASE14.items():
        cands.append((f"base14:{code}", label, _widths(pymupdf.Font(code)), False, "bold" in label.lower()))
    found = []
    for path, name, w, it, bo in cands:
        common = [k for k in probe if k in w]
        if len(common) < len(probe) * 0.9:
            continue
        err = sum(abs(probe[k] - w[k]) for k in common) / len(common)
        err += 0.0005 * (it != italic) + 0.0008 * (bo != bold) + 0.0002 * path.startswith("base14:")  # เท่ากัน -> เลือกแบบตรง/ไฟล์จริง
        found.append((path, name, err))
    if not found:
        return None
    best = min(found, key=lambda c: c[2]); near = [c for c in found if c[2] < best[2] + 0.0006]
    if len(near) > 1:         # กว้างเท่ากันทุกตัว (TH SarabunPSK / IT๙ ที่เลข 0-9 เป็นเลขไทย): ดูรูปร่างตัวอักษรที่ไฟล์ใช้จริง
        near.sort(key=lambda c: c[2]); real = [c[0] for c in near if not c[0].startswith("base14:")]
        if real and not best[0].startswith("base14:"):
            path = closest(real, font_bytes, {int(c): emb.has_glyph(int(c)) for c in probe})
            best = next(c for c in near if c[0] == path)
    return best


def _boxes(tt) -> tuple:
    """(ตาราง glyf, รหัส -> ชื่อรูปอักษร, หน่วยต่อ em)."""
    return tt["glyf"], tt.getBestCmap() or {}, tt["head"].unitsPerEm


def closest(paths: list[str], font_bytes: bytes, gids: dict[int, int]) -> str:
    """ไฟล์ที่รูปอักษรตรงกับฟอนต์ที่ฝังมาที่สุด (เท่ากัน = ไฟล์แรก). gids = รหัสตัวอักษร -> เลขรูปอักษรในฟอนต์ที่ฝัง.
    ใช้แยกฟอนต์ที่ชื่อหรือความกว้างเหมือนกันทุกตัวแต่รูปต่างกัน (TH SarabunPSK กับ IT๙ ที่เลข 0-9 เป็นเลขไทย)."""
    from fontTools.ttLib import TTFont
    box = lambda g: [getattr(g, k, 0) for k in ("xMin", "yMin", "xMax", "yMax")]
    try:
        emb = TTFont(io.BytesIO(font_bytes), lazy=True); eg, _c, eu = _boxes(emb)
        want = {c: [v / eu for v in box(eg[emb.getGlyphName(g)])] for c, g in gids.items() if g and g < len(emb.getGlyphOrder())}
    except Exception:
        return paths[0]
    best, low = paths[0], None
    for p in paths:
        try:
            with TTFont(p, lazy=True, fontNumber=0) as t:
                g, cmap, u = _boxes(t)
                gap = [max(abs(a - b / u) for a, b in zip(w, box(g[cmap[c]]))) for c, w in want.items() if c in cmap]
        except Exception:
            continue
        err = round(sum(gap) / len(gap), 4) if gap else 9.0
        if low is None or err < low:
            best, low = p, err
    return best


def twins(path: str) -> list[str]:
    """ไฟล์อื่นที่ MuPDF เรียกชื่อเดียวกัน: ไฟล์ PDF ที่ MuPDF เขียน (รวมไฟล์ที่โปรแกรมนี้บันทึก) เรียก TH SarabunIT๙ ว่า "TH SarabunPSK"."""
    db = database(); mu = norm(db.get(path, {}).get("mu", ""))
    return [p for p, e in db.items() if mu and p != path and norm(e["mu"]) == mu]
