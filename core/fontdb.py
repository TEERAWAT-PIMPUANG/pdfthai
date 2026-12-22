"""ฐานข้อมูลฟอนต์ในเครื่อง + ระบุฟอนต์จากความกว้างตัวอักษร.

ใช้เมื่อชื่อฟอนต์ใน PDF ถูกลบ (เช่น 'CIDFont+F1' จาก Microsoft Print to PDF):
เทียบความกว้างของตัวอักษรที่ไฟล์ใช้ กับฟอนต์ทุกตัวในเครื่อง -> ได้ฟอนต์ที่ตรงกัน.
สแกนครั้งแรกแล้วเก็บแคชไว้ที่ %APPDATA%/PDFThai/fontdb.json (ครั้งถัดไปเร็ว).
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pymupdf

# ตัวอักษรที่เก็บความกว้างไว้เทียบ: ASCII + ไทย
_CPS = list(range(32, 127)) + list(range(0x0E01, 0x0E5C))
_DB: dict | None = None
_BASE14 = {"helv": "Helvetica (ฟอนต์มาตรฐาน PDF)", "hebo": "Helvetica Bold (ฟอนต์มาตรฐาน PDF)",
           "tiro": "Times (ฟอนต์มาตรฐาน PDF)", "tibo": "Times Bold (ฟอนต์มาตรฐาน PDF)",
           "cour": "Courier (ฟอนต์มาตรฐาน PDF)", "cobo": "Courier Bold (ฟอนต์มาตรฐาน PDF)"}


def norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def font_dirs() -> list[Path]:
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


def database() -> dict[str, dict]:
    """path -> {name, mtime, w: {codepoint: advance(em)}}."""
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
        for f in d.rglob("*"):
            if f.suffix.lower() not in (".ttf", ".otf", ".ttc"):
                continue
            try:
                st = f.stat()
            except OSError:
                continue
            key = str(f)
            ent = cache.get(key)
            if ent and ent.get("mtime") == int(st.st_mtime) and ent.get("size") == st.st_size:
                db[key] = ent
                continue
            if st.st_size > 25 * 2**20:  # ฟอนต์จีน/ญี่ปุ่นขนาดใหญ่ ไม่ใช่เป้าหมาย
                continue
            try:
                fo = pymupdf.Font(fontfile=key)
                db[key] = {"name": fo.name, "mtime": int(st.st_mtime), "size": st.st_size,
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
    idx: dict[str, str] = {}
    for path, ent in database().items():
        idx.setdefault(norm(ent["name"]), path)
        idx.setdefault(norm(Path(path).stem), path)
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
    best = None
    for path, name, w, it, bo in cands:
        common = [k for k in probe if k in w]
        if len(common) < len(probe) * 0.9:
            continue
        err = sum(abs(probe[k] - w[k]) for k in common) / len(common)
        err += 0.0005 * (it != italic) + 0.0008 * (bo != bold) + 0.0002 * path.startswith("base14:")  # เท่ากัน -> เลือกแบบตรง/ไฟล์จริง
        if best is None or err < best[2]:
            best = (path, name, err)
    return best
