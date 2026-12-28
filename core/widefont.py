"""ฟอนต์ของอักษรจีน/ญี่ปุ่น/เกาหลี ที่ฟอนต์ไทยและละตินไม่มี: Droid Sans Fallback ที่มากับ MuPDF (Apache-2.0) มีครบทุกเครื่อง.

ทั้งชุด 3.5 MB: ฝังทั้งไฟล์ทำให้ PDF โตขึ้น 1.7 MB ต่อการแก้หนึ่งครั้ง -> ฝังเฉพาะตัวอักษรที่ใช้ (~200 ไบต์ต่อตัว)."""
from __future__ import annotations

import io
import re
import threading
from functools import lru_cache

import pymupdf

from .ocrlang import NO_SPACE, WIDE

NAME = "Droid Sans Fallback"
_WIDE = re.compile(f"[{WIDE}{NO_SPACE}]")
_lock = threading.Lock()


def is_wide(ch: str) -> bool:
    return ch >= "\u1100" and bool(_WIDE.match(ch))


@lru_cache(maxsize=1)
def full() -> bytes:
    """ทั้งชุด: ไว้วัดความกว้างเท่านั้น ห้ามฝัง."""
    return pymupdf.Font("cjk").buffer


@lru_cache(maxsize=1)
def _parsed():
    from fontTools.ttLib import TTFont
    f = TTFont(io.BytesIO(full()), lazy=True)
    return f, f.getBestCmap(), f.getGlyphSet()


def lacks(font: pymupdf.Font, ch: str) -> bool:
    """ตัวนี้ต้องใช้ฟอนต์ของไฟล์นี้แทน font ไหม."""
    return is_wide(ch) and not font.has_glyph(ord(ch))


@lru_cache(maxsize=256)
def mini(chars: frozenset, bold: bool = False, italic: bool = False) -> bytes:
    """ฟอนต์ที่มีเฉพาะ chars. ความกว้างเท่ากับทั้งชุดเสมอ (หนา/เอียงก็เท่ากัน) ที่วัดไว้จึงตรง."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.recordingPen import DecomposingRecordingPen
    from fontTools.pens.transformPen import TransformPen
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    with _lock:                                   # ตัวอ่านฟอนต์ใช้พร้อมกันหลายเธรดไม่ได้
        f, cmap, gs = _parsed()
        upm, d = f["head"].unitsPerEm, round(f["head"].unitsPerEm * 0.04) if bold else 0
        glyphs, wide, codes = {".notdef": TTGlyphPen(None).glyph()}, {".notdef": (upm, 0)}, {}
        for c in sorted(chars):
            g = cmap.get(ord(c))
            if g is None:
                continue
            n, pen, rec = f"u{ord(c):04X}", TTGlyphPen(None), DecomposingRecordingPen(gs)
            gs[g].draw(rec)
            for dx in ((-d // 2, d - d // 2) if d else (0,)):
                rec.replay(TransformPen(pen, (1, 0, 0.21 if italic else 0, 1, dx, 0)))
            glyphs[n], codes[ord(c)] = pen.glyph(), n
            wide[n] = (f["hmtx"][g][0], 0)
        up, down = f["hhea"].ascent, f["hhea"].descent
    b = FontBuilder(upm, isTTF=True)
    b.setupGlyphOrder(list(glyphs)); b.setupCharacterMap(codes); b.setupGlyf(glyphs)
    b.setupHorizontalMetrics({n: (w, b.font["glyf"][n].xMin if getattr(b.font["glyf"][n], "numberOfContours", 0) else 0) for n, (w, _l) in wide.items()})
    b.setupHorizontalHeader(ascent=up, descent=down)
    style = " ".join(w for w, on in (("Bold", bold), ("Italic", italic)) if on) or "Regular"
    b.setupNameTable({"familyName": NAME, "styleName": style, "fullName": f"{NAME} {style}", "psName": f"DroidSansFallback-{style.replace(' ', '')}"})
    b.setupOS2(sTypoAscender=up, sTypoDescender=down, usWinAscent=up, usWinDescent=-down); b.setupPost(keepGlyphNames=False)
    out = io.BytesIO(); b.save(out)
    return out.getvalue()


def in_html(html: str, css: str, fonts: list[bytes]) -> tuple[str, str, list]:
    """ตัวจีน/ญี่ปุ่น/เกาหลีใน html ที่ fonts ไม่มี: ให้ใช้ฟอนต์ย่อส่วน (ไม่งั้น MuPDF ฝังทั้งชุดให้เองทุกครั้งที่วาง).
    คืน (html, css, ฟอนต์ที่ต้องเพิ่ม)."""
    tags = re.split(r"(<[^>]*>)", html)
    need = {c for t in tags[::2] for c in t if is_wide(c)}
    if need:
        own = [pymupdf.Font(fontbuffer=fb) for fb in fonts]
        cmap = _parsed()[1]
        need = {c for c in need if ord(c) in cmap and not any(f.has_glyph(ord(c)) for f in own)}
    if not need:
        return html, css, []
    run = re.compile("[" + "".join(map(re.escape, sorted(need))) + "]+")
    tags[::2] = [run.sub(lambda m: f'<span style="font-family:widefont">{m[0]}</span>', t) for t in tags[::2]]
    return "".join(tags), "@font-face{font-family:widefont;src:url(widefont.ttf);}" + css, [(mini(frozenset(need)), "widefont.ttf")]
