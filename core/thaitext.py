"""วางข้อความไทยลง PDF ให้ทั้ง 'ตาเห็นถูก' และ 'คัดลอก/ค้นหาได้ถูก'.

- จัดตัวอักษรด้วย HarfBuzz (insert_htmlbox) -> วรรณยุกต์ไม่ซ้อน/ไม่ลอย
- MuPDF เขียนตาราง ToUnicode ไม่ครบสำหรับรูปอักษรที่ฟอนต์สลับใช้ (เช่น ไม้โทตัวเล็กเหนือสระอิ)
  -> อ่านตาราง GSUB ของฟอนต์ แล้วเติมรหัสให้ครบ
"""
from __future__ import annotations

import io
import os
import re
from functools import lru_cache

import pymupdf

from . import widefont

# MuPDF ตัดวรรณยุกต์ที่ถูกจัดตำแหน่งทิ้งเมื่อเปิด MEDIABOX_CLIP -> ปิดไว้เสมอ
FLAGS_TEXT = pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_MEDIABOX_CLIP
FLAGS_SEARCH = pymupdf.TEXTFLAGS_SEARCH & ~pymupdf.TEXT_MEDIABOX_CLIP
FLAGS_WORDS = pymupdf.TEXTFLAGS_WORDS & ~pymupdf.TEXT_MEDIABOX_CLIP

# ฟอนต์ไทยของ Microsoft (Tahoma, Angsana, Cordia ฯลฯ) เก็บรูปสระ/วรรณยุกต์ที่เลื่อนตำแหน่งไว้ใน Private Use Area
PUA_THAI = {
    0xF700: 0x0E10, 0xF701: 0x0E34, 0xF702: 0x0E35, 0xF703: 0x0E36, 0xF704: 0x0E37,
    0xF705: 0x0E48, 0xF706: 0x0E49, 0xF707: 0x0E4A, 0xF708: 0x0E4B, 0xF709: 0x0E4C,
    0xF70A: 0x0E48, 0xF70B: 0x0E49, 0xF70C: 0x0E4A, 0xF70D: 0x0E4B, 0xF70E: 0x0E4C,
    0xF70F: 0x0E0D, 0xF710: 0x0E31, 0xF711: 0x0E4D, 0xF712: 0x0E47, 0xF713: 0x0E48,
    0xF714: 0x0E49, 0xF715: 0x0E4A, 0xF716: 0x0E4B, 0xF717: 0x0E4C, 0xF718: 0x0E38,
    0xF719: 0x0E39, 0xF71A: 0x0E3A,
    0xF71B: 0x0E0E, 0xF71C: 0x0E0F, 0xF71D: 0x0E2C,          # ฎ ฏ ฬ แบบตัดหาง (หน้าสระอุ อู) ในฟอนต์ราชการ
}


# ฟอนต์ไทยรุ่นเก่า (Loma, Angsana ฯลฯ): วรรณยุกต์ถูกวางก่อนสระบน/ล่าง -> เรียงกลับตามการพิมพ์
_VOWEL, _TONE = "\u0e31\u0e34-\u0e3a", "\u0e48-\u0e4c"
_SWAPPED = re.compile(f"([{_TONE}])([{_VOWEL}])")
_TYPED = re.compile(f"([{_VOWEL}])([{_TONE}])")
_AM = re.compile("\u0e4d([\u0e48-\u0e4b]?)\u0e32")     # สระอำที่ไฟล์เก็บแยก: ํ + (วรรณยุกต์) + า -> (วรรณยุกต์) + ำ ตามที่พิมพ์


def normalize_thai(s: str) -> str:
    s = _AM.sub("\\1\u0e33", s.translate(PUA_THAI))
    return _SWAPPED.sub(r"\2\1", s)


def normal_index(s: str) -> list[int]:
    """ตัวที่ k ของ normalize_thai(s) คือตัวที่เท่าไรของ s — ํ+า รวมเป็นตัวเดียว ตัวที่ตามมาต้องยังใช้ตำแหน่งของตัวเอง."""
    out, last = [], 0
    for m in _AM.finditer(s.translate(PUA_THAI)):
        out += [*range(last, m.start()), *([m.start() + 1] if m[1] else []), m.end() - 1]
        last = m.end()
    return out + list(range(last, len(s)))


def clip_text(s: str) -> str:
    """ข้อความสำหรับคลิปบอร์ด: ฟอนต์ Windows อ่านขีดกลับเป็น U+00AD และช่องว่างเป็น NBSP วางใน Excel แล้วค้น/เทียบไม่ตรง."""
    return s.replace("\u00ad", "-").replace("\u00a0", " ")


def search_page(page: pymupdf.Page, query: str) -> list:
    """ค้นหาแบบรองรับสระอำที่ถูกแยกเป็น ํ+า."""
    hits = page.search_for(query, flags=FLAGS_SEARCH)
    if "\u0e33" in query:
        hits += page.search_for(query.replace("\u0e33", "\u0e4d\u0e32"), flags=FLAGS_SEARCH)
    swapped = _TYPED.sub(r"\2\1", query)
    if swapped != query:
        hits += page.search_for(swapped, flags=FLAGS_SEARCH)
    return hits


_BFCHAR = re.compile(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>")


_GMAP_CACHE: dict[str, dict[int, str]] = {}


def _glyph_unicode_map(font_bytes: bytes) -> dict[int, str]:
    """gid -> ข้อความ unicode (แคชตามเนื้อฟอนต์ — อ่าน GSUB ครั้งเดียวต่อฟอนต์)."""
    import hashlib
    key = hashlib.md5(font_bytes).hexdigest()
    if key not in _GMAP_CACHE:
        _GMAP_CACHE[key] = _glyph_unicode_map_raw(font_bytes)
    return _GMAP_CACHE[key]


def _glyph_unicode_map_raw(font_bytes: bytes) -> dict[int, str]:
    """gid -> ข้อความ unicode รวมรูปอักษรทดแทนจาก GSUB."""
    try:
        from fontTools.ttLib import TTFont
    except ImportError:
        return {}
    try:
        tt = TTFont(io.BytesIO(font_bytes), lazy=True)
        cmap = tt.getBestCmap() or {}
    except Exception:
        return {}
    by_name: dict[str, str] = {}
    own = {g: chr(c) for c, g in sorted(cmap.items()) if 0xE000 <= c <= 0xF8FF and c not in PUA_THAI}       # รหัสส่วนตัวของฟอนต์: ใช้เมื่อ GSUB ไม่บอกว่ามาจากตัวไหน
    for cp, gname in sorted(cmap.items()):
        if own.get(gname) != chr(cp):
            by_name.setdefault(gname, chr(PUA_THAI.get(cp, cp)))
    if "GSUB" in tt:
        lookups = tt["GSUB"].table.LookupList.Lookup if tt["GSUB"].table.LookupList else []
        for _ in range(3):  # ส่งต่อหลายรอบ (ทดแทนซ้อนทดแทน)
            for lk in lookups:
                for st in lk.SubTable:
                    if lk.LookupType == 7:
                        st = st.ExtSubTable
                    t = st.LookupType if hasattr(st, "LookupType") else lk.LookupType
                    if t == 1 and hasattr(st, "mapping"):
                        for a, b in st.mapping.items():
                            if a in by_name and b not in by_name:
                                by_name[b] = by_name[a]
                    elif t == 3 and hasattr(st, "alternates"):
                        for a, alts in st.alternates.items():
                            for b in alts:
                                if a in by_name and b not in by_name:
                                    by_name[b] = by_name[a]
                    elif t == 4 and hasattr(st, "ligatures"):
                        for first, ligs in st.ligatures.items():
                            for lg in ligs:
                                parts = [first] + list(lg.Component)
                                if all(p in by_name for p in parts) and lg.LigGlyph not in by_name:
                                    by_name[lg.LigGlyph] = "".join(by_name[p] for p in parts)
                    elif t == 2 and hasattr(st, "mapping"):
                        for a, seq in st.mapping.items():
                            if a in by_name and len(seq) == 1 and seq[0] not in by_name:
                                by_name[seq[0]] = by_name[a]
    out = {}
    for gname, text in {**own, **by_name}.items():
        try:
            out[tt.getGlyphID(gname)] = text.replace("ฤา", "ฤๅ").replace("ฦา", "ฦๅ")       # รูปเดียวใช้กับ า และ ๅ: คำที่ถูกคือ ๅ (ฤๅษี)
        except Exception:
            pass
    return out


_CMAP_HEAD = (b"/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n"
              b"/CIDSystemInfo <</Registry(Adobe)/Ordering(UCS)/Supplement 0>> def\n"
              b"/CMapName /Adobe-Identity-UCS def\n/CMapType 2 def\n"
              b"1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n")
_CMAP_TAIL = b"endcmap\nCMapName currentdict /CMap defineresource pop\nend\nend\n"


def _parse_cmap(data: bytes) -> dict[int, str]:
    m: dict[int, str] = {}
    for blk in re.findall(rb"beginbfrange(.*?)endbfrange", data, re.S):
        for a, b, many, u in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(?:\[([^\]]*)\]|<([0-9A-Fa-f]+)>)", blk):
            lo, hi = int(a, 16), min(int(b, 16), 0xFFFF)
            try:
                if many:                     # แบบรายตัว: <a> <b> [<u1> <u2> …]
                    m.update((lo + i, bytes.fromhex(t.decode()).decode("utf-16-be")) for i, t in enumerate(re.findall(rb"<([0-9A-Fa-f]+)>", many)) if lo + i <= hi)
                else:                        # ตัวสุดท้ายนับขึ้นทีละ 1
                    s = bytes.fromhex(u.decode()).decode("utf-16-be")
                    m.update((lo + i, s[:-1] + chr(ord(s[-1]) + i)) for i in range(hi - lo + 1))
            except Exception:
                pass
    for blk in re.findall(rb"beginbfchar(.*?)endbfchar", data, re.S):
        for g, u in _BFCHAR.findall(blk):
            try:
                m[int(g, 16)] = bytes.fromhex(u.decode()).decode("utf-16-be")
            except Exception:
                pass
    return m


def _fix_tounicode(doc: pymupdf.Document, cmap_xref: int, gmap: dict[int, str], two: bool = True) -> int:
    """เขียน ToUnicode ใหม่: ค่าจากฟอนต์ (รวมรูปอักษรทดแทน) ทับค่าที่ MuPDF เดาไว้. two = รหัสละ 2 ไบต์ (Type0)."""
    old = _parse_cmap(doc.xref_stream(cmap_xref) or b"")
    merged = {**old, **gmap}
    changed = sum(1 for g, t in gmap.items() if old.get(g) != t)
    if not changed:
        return 0
    items = sorted(merged.items())
    body = b""
    for i in range(0, len(items), 100):
        chunk = items[i:i + 100]
        body += b"%d beginbfchar\n" % len(chunk)
        body += b"".join((b"<%04X> <%s>\n" if two else b"<%02X> <%s>\n") % (g, t.encode("utf-16-be").hex().upper().encode()) for g, t in chunk)
        body += b"endbfchar\n"
    doc.update_stream(cmap_xref, (_CMAP_HEAD if two else _CMAP_HEAD.replace(b"<0000> <FFFF>", b"<00> <FF>")) + body + _CMAP_TAIL)
    return changed


def insert_text_box(page: pymupdf.Page, rect: pymupdf.Rect, html: str, css: str,
                    font_bytes: bytes, font_file: str, extra_fonts=(), **kw):
    """insert_htmlbox + ซ่อม ToUnicode ของฟอนต์ที่เพิ่งฝัง. html ต้อง escape แล้ว.
    extra_fonts = [(bytes, ชื่อไฟล์)] ฟอนต์เพิ่มเติมที่ html อ้างถึง (เช่น ฟอนต์ไทยสำรอง)."""
    doc = page.parent
    start = doc.xref_length()
    fonts = [(font_bytes, font_file), *extra_fonts]
    html, css, more = widefont.in_html(html, css, [fb for fb, _fn in fonts])
    fonts += more
    arch = pymupdf.Archive()
    for fb, fn in fonts:
        arch.add(fb, fn)
    res = page.insert_htmlbox(rect, html, css=css, archive=arch, **kw)
    fix_new_fonts(doc, start, [fb for fb, _fn in fonts])
    return res


def _whose(doc, font: int, cmap_xref: int, fonts: list[bytes]) -> bytes | None:
    """ฟอนต์ที่ฝังตัวนี้คือไฟล์ไหนใน fonts. ไม่ใช่สักไฟล์ = ฟอนต์สำรองของ MuPDF (รัสเซีย ✓ ☐ อีโมจิ จีน): ห้ามเขียนตารางของเราทับ."""
    try:
        d = int(doc.xref_get_key(font, "DescendantFonts")[1].strip("[ ]").split()[0]); d = int(doc.xref_get_key(d, "FontDescriptor")[1].split()[0])
        x = next(int(v.split()[0]) for t, v in (doc.xref_get_key(d, k) for k in ("FontFile2", "FontFile3", "FontFile")) if t == "xref")
        size = int(doc.xref_get_key(x, "Length1")[1]) if doc.xref_get_key(x, "Length1")[0] == "int" else 0; same = [fb for fb in fonts if size in (0, len(fb))]
        if same and (raw := doc.xref_stream(x)) in same:
            return raw
    except Exception:
        pass
    old = _parse_cmap(doc.xref_stream(cmap_xref) or b"")       # ฝังไม่ตรงทั้งไฟล์ (เช่น หยิบหนึ่งแบบจาก .ttc): ดูว่ารหัสส่วนใหญ่ตรงกับฟอนต์ไหน
    score, best = max(((sum(m.get(g) == t for g, t in old.items()), k) for k, m in enumerate(map(_glyph_unicode_map, fonts))), default=(0, 0))
    return fonts[best] if old and score >= 0.5 * len(old) else None


def fix_new_fonts(doc: pymupdf.Document, start: int, fonts: list[bytes]):
    """ซ่อม ToUnicode ของฟอนต์ที่เพิ่งฝัง (xref ตั้งแต่ start): วรรณยุกต์ที่ถูกจัดตำแหน่งใช้รูปอักษรที่ MuPDF ไม่รู้รหัส
    ถ้าไม่ซ่อม 'ที่' จะค้นหาไม่เจอ/คัดลอกเป็นตัวแปลก. แก้เฉพาะฟอนต์ที่เป็นไฟล์เดียวกับใน fonts."""
    for x in range(start, doc.xref_length()):
        obj = doc.xref_object(x, compressed=True)
        if "/Subtype/Type0" in obj and (m := re.search(r"/ToUnicode (\d+) \d+ R", obj)):
            t = int(m.group(1)); raw = doc.xref_stream(t) or b""
            ok = re.sub(rb"<(10?[0-9A-Fa-f]{4})>", lambda h: b"<" + chr(int(h[1], 16)).encode("utf-16-be").hex().encode() + b">", raw)
            if ok != raw:                              # อีโมจิ: MuPDF เขียน <1F600> ต้องเป็นคู่ <D83DDE00>
                doc.update_stream(t, ok)
            fb = _whose(doc, x, t, fonts)
            if fb:
                _fix_tounicode(doc, t, _glyph_unicode_map(fb))


def html_escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ------------------------------------------------------------------ ตัดบรรทัดภาษาไทย
_THAI_RE = re.compile(r"[฀-๿]")


@lru_cache(maxsize=4096)
def _thai_words(chunk: str) -> tuple:
    """ตัดคำไทยของก้อนเดิมซ้ำทุกครั้งที่กดแป้น/ลากกรอบ: จำผลไว้."""
    os.environ.setdefault("PYTHAINLP_READ_ONLY", "1")  # ไม่สร้างโฟลเดอร์ใน home
    from pythainlp.tokenize import word_tokenize
    return tuple(word_tokenize(chunk, engine="newmm", keep_whitespace=True))


def tokenize(text: str) -> list[str]:
    """ตัดคำ: ภาษาอังกฤษ/ตัวเลขตัดที่ช่องว่างเท่านั้น (ไม่แยก 'value(s)'),
    ส่วนที่มีอักษรไทยใช้พจนานุกรม PyThaiNLP."""
    out: list[str] = []
    for chunk in re.findall(r"\s+|\S+", text):
        if chunk.isspace() or not _THAI_RE.search(chunk):
            out.append(chunk)
            continue
        try:
            out += _thai_words(chunk)
        except Exception:
            out.append(chunk)
    return out


_THAI_RUN = re.compile(r"[\u0e00-\u0e7f]+")


def thai_runs(text: str):
    """แยกข้อความเป็นช่วง (ข้อความ, เป็นไทยไหม)."""
    pos = 0
    for m in _THAI_RUN.finditer(text):
        if m.start() > pos:
            yield text[pos:m.start()], False
        yield m.group(), True
        pos = m.end()
    if pos < len(text):
        yield text[pos:], False


_CLUSTER = re.compile(r"[\u0e40-\u0e44]?.[\u0e30-\u0e3a\u0e45\u0e47-\u0e4e]*", re.S)


def wrap_text(text: str, font_bytes: bytes, size: float, width: float, thai_font_bytes: bytes | None = None,
              slack: float = 1.005, thai_scale: float = 1.0, first_width: float | None = None) -> list[str]:
    """ตัดข้อความเป็นบรรทัดที่กว้างไม่เกิน width (pt) — คำไทยไม่ถูกหั่นกลางคำ.
    thai_font_bytes = ฟอนต์ที่ใช้กับตัวอักษรไทย (ถ้าฟอนต์หลักไม่มีอักษรไทย)."""
    font = pymupdf.Font(fontbuffer=font_bytes)
    tfont = pymupdf.Font(fontbuffer=thai_font_bytes) if thai_font_bytes else None
    if tfont:
        meas = lambda s: sum((tfont.text_length(r, fontsize=size * thai_scale) if th else font.text_length(r, fontsize=size))
                             for r, th in thai_runs(s)) * slack
    else:
        meas = lambda s: font.text_length(s, fontsize=size) * slack  # เผื่อเล็กน้อย
    out: list[str] = []
    lw = lambda: first_width if (first_width is not None and not out) else width  # บรรทัดแรกอาจย่อหน้า
    for para in text.split("\n"):
        stripped = para.lstrip()
        line = re.sub(r"\s", "\u00a0", para[:len(para) - len(stripped)])  # คงช่องว่างย่อหน้าไว้
        para = stripped
        for tok in tokenize(para):
            if tok.isspace() and not line:
                continue
            cand = line + tok
            if meas(cand.rstrip()) <= lw():
                line = cand; continue
            if line.strip():
                out.append(line.rstrip()); line = ""
            if tok.isspace():
                continue
            if meas(tok) <= lw():
                line = tok; continue
            for ch in _CLUSTER.findall(tok):       # คำเดียวยาวกว่าบรรทัด -> หั่นทีละตัว (สระ/วรรณยุกต์ติดกับพยัญชนะ)
                if meas(line + ch) > lw() and line:
                    out.append(line); line = ""
                line += ch
        out.append(line.rstrip())
    return out


def join_lines(lines: list[str], keep_lead: bool = False) -> str:
    """รวมบรรทัดเป็นย่อหน้า: ไทยต่อไทยไม่เว้นวรรค, อย่างอื่นเว้น 1 ช่อง."""
    out = ""
    for k, ln in enumerate(lines):
        ln = ln.rstrip() if (keep_lead and k == 0) else ln.strip()
        if not ln:
            continue
        if out and not (_THAI_RE.match(out[-1]) and _THAI_RE.match(ln[0])):
            out += " "
        out += ln
    return out
