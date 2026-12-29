"""กล่องข้อความคอมเมนต์ (เครื่องมือ 'คอมเมนต์'): คลิก/ลากบนหน้า -> พิมพ์ในกล่องได้เลย.

- ปรับได้: ฟอนต์ (ฟอนต์ในเครื่อง), ขนาด, สีตัวอักษร, ความหนา/สีเส้นกรอบ, สีพื้นหลัง (หรือโปร่งใส)
- เก็บเป็นคอมเมนต์ FreeText มาตรฐาน (โปรแกรมอื่นเห็นข้อความในรายการคอมเมนต์) แต่วาดหน้าตาเอง
  (appearance stream) ด้วยฟอนต์ที่เลือกจริง + จัดคำไทยด้วย HarfBuzz -> เปิดที่ไหนก็หน้าตาเหมือนกัน
- รูปแบบเก็บไว้ในคีย์ /PDFThaiTB ของคอมเมนต์ (JSON) เพื่อย้าย/แก้/เปลี่ยนรูปแบบภายหลังได้
"""
from __future__ import annotations

import functools
import html
import json
import os
import re
from dataclasses import asdict, dataclass, replace
from pathlib import Path

import pymupdf

from . import fontstyle, i18n, widefont
from .pagetree import flat_rect
from .paths import app_dir
from .thaitext import fix_new_fonts, thai_runs, wrap_text

_M = pymupdf.mupdf

TB_KEY = "PDFThaiTB"
TBH_KEY = "PDFThaiTBH"   # ความสูงที่ผู้ใช้ลากกำหนด (pt) — ไม่มี = สูงพอดีข้อความ
PAD = 3.0          # ระยะขอบในกล่อง (pt) ไม่รวมความหนาเส้น
LINE_H = 1.3       # ระยะบรรทัด (เท่าของขนาดตัวอักษร)
HTML_DX = 1.0      # insert_htmlbox วางตัวแรกที่ x + 1 pt (วัดแล้วคงที่ทุกขนาด)
TAB = 36.0         # ระยะแท็บ (pt) = ½ นิ้ว แบบ Word — กล่องพิมพ์บนจอใช้ค่าเดียวกัน (ตอนพิมพ์กับตอนวาดจริงตรงกัน)
MIN_W = 40.0

# ทุกสีมีชื่อกำกับ (ไม่ใช้สีอย่างเดียวบอกความหมาย)
COLORS = [("ดำ", (0.0, 0.0, 0.0)), ("แดง", (0.85, 0.1, 0.1)), ("ส้ม", (0.85, 0.35, 0.0)),
          ("เหลืองเข้ม", (0.8, 0.6, 0.0)), ("เขียว", (0.1, 0.55, 0.2)), ("ฟ้า", (0.15, 0.55, 0.9)),
          ("น้ำเงิน", (0.1, 0.2, 0.7)), ("ม่วง", (0.5, 0.2, 0.7)), ("เทา", (0.45, 0.45, 0.45)), ("ขาว", (1.0, 1.0, 1.0))]
FILLS = [("ไม่มีพื้น (โปร่งใส)", None), ("ขาว", (1.0, 1.0, 1.0)), ("เหลืองอ่อน", (1.0, 0.98, 0.8)),
         ("ฟ้าอ่อน", (0.88, 0.94, 1.0)), ("เขียวอ่อน", (0.9, 0.97, 0.88)), ("ชมพูอ่อน", (1.0, 0.9, 0.92)),
         ("เทาอ่อน", (0.93, 0.93, 0.93))]
BORDERS = [("ไม่มีเส้น (โปร่งใส)", None)] + COLORS
WIDTHS = [("ไม่มีเส้นกรอบ", 0.0), ("บาง 0.5 pt", 0.5), ("1 pt", 1.0), ("1.5 pt", 1.5), ("หนา 2 pt", 2.0),
          ("หนามาก 3 pt", 3.0)]


NAMES_EN = {"ดำ": "Black", "แดง": "Red", "ส้ม": "Orange", "เหลืองเข้ม": "Dark yellow", "เขียว": "Green",
            "ฟ้า": "Sky blue", "น้ำเงิน": "Blue", "ม่วง": "Purple", "เทา": "Grey", "ขาว": "White",
            "ไม่มีพื้น (โปร่งใส)": "None", "ไม่มีเส้น (โปร่งใส)": "None",
            "เหลืองอ่อน": "Light yellow", "ฟ้าอ่อน": "Light blue", "เขียวอ่อน": "Light green", "ชมพูอ่อน": "Light pink",
            "เทาอ่อน": "Light grey", "ไม่มีเส้นกรอบ": "No border", "บาง 0.5 pt": "Thin 0.5 pt", "หนา 2 pt": "Thick 2 pt",
            "หนามาก 3 pt": "Extra thick 3 pt"}


def disp(name: str) -> str:
    """ชื่อสี/ความหนาตามภาษาของโปรแกรม (แยกจากพจนานุกรมรวม เพื่อไม่ชนคำเดียวกันที่อื่น)."""
    from . import i18n
    return NAMES_EN.get(name, name) if i18n.LANG == "en" else name


def has_border(st) -> bool:
    return st.border is not None and st.bw > 0


def color_name(rgb, table=None) -> str:
    table = table or COLORS
    if rgb is None:
        return table[0][0] if table[0][1] is None else "—"
    best = min(table, key=lambda t: 9 if t[1] is None else sum((a - b) ** 2 for a, b in zip(t[1], rgb)))
    return best[0]


def bundled_font() -> str:
    return str(app_dir() / "fonts" / "Sarabun-Regular.ttf")


def default_font() -> tuple[str, str]:
    """(ชื่อ, ไฟล์) ฟอนต์เริ่มต้น: Tahoma (มีในทุก Windows, อ่านไทยชัด) ไม่งั้น Sarabun ที่มากับโปรแกรม."""
    if os.name == "nt":
        p = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "tahoma.ttf"
        if p.exists():
            return "Tahoma", str(p)
    return "Sarabun", bundled_font()


@dataclass
class TBStyle:
    font_name: str = ""
    font_path: str = ""
    size: float = 12.0
    color: tuple = (0.0, 0.0, 0.0)
    border: tuple | None = (0.85, 0.35, 0.0)   # None = ไม่มีเส้น (โปร่งใส)
    bw: float = 1.5
    fill: tuple | None = None
    bold: bool = False
    italic: bool = False
    under: int = 0             # ขีดเส้นใต้ 0 / 1 / 2 เส้น

    def base_font(self) -> str:
        p = self.font_path
        if p and Path(p).exists() and Path(p).suffix.lower() in (".ttf", ".otf"):
            return p
        return bundled_font()

    def usable_font(self) -> str:
        """ไฟล์ฟอนต์จริงที่ใช้วาด (รวมตัวหนา/เอียง)."""
        p = self.base_font()
        return fontstyle.variant(p, self.bold, self.italic) if self.bold or self.italic else p

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @staticmethod
    def from_json(s: str) -> "TBStyle":
        d = json.loads(s)
        st = TBStyle()
        for k, v in d.items():
            if hasattr(st, k):
                setattr(st, k, tuple(v) if isinstance(v, list) else v)
        return st


# ---------------------------------------------------------------- ค่าที่ใช้ล่าสุด (จำไว้ใช้กับกล่องถัดไป)
def plain(st: TBStyle) -> TBStyle:
    """รูปแบบ 'เพิ่มข้อความ': ไม่มีเส้นกรอบ ไม่มีพื้น (ตัวอักษรล้วน)."""
    return replace(st, border=None, bw=0.0, fill=None)


def load_default(key: str = "textbox") -> TBStyle:
    try:
        d = i18n._load().get(key)
        if d:
            st = TBStyle.from_json(json.dumps(d))
            if st.font_path and Path(st.font_path).exists():
                return plain(st) if key == "addtext" else st
    except Exception:
        pass
    name, path = default_font()
    st = TBStyle(font_name=name, font_path=path)
    return plain(st) if key == "addtext" else st


def load_note() -> TBStyle | None:
    """รูปแบบที่ผู้ใช้ตั้งไว้ให้กล่อง 'ขีดฆ่า + คอมเมนต์' (None = ยังไม่เคยเปลี่ยน / ฟอนต์นั้นไม่อยู่แล้ว)."""
    try:
        st = TBStyle.from_json(json.dumps(i18n._load()["strikenote"]))
        return st if Path(st.font_path).exists() else None
    except Exception:
        return None


def save_default(st: TBStyle, key: str = "textbox") -> None:
    i18n.put(**{key: asdict(st)})


# ---------------------------------------------------------------- จัดหน้าข้อความ / วาดหน้าตา
def _css(st: TBStyle, fp: Path) -> str:
    c = ",".join(str(round(v * 255)) for v in st.color)
    return (f"@font-face {{font-family: TB; src: url({fp.name});}} "
            f"* {{font-family: TB, sans-serif; font-size: {st.size}pt; color: rgb({c}); margin: 0; padding: 0; "
            f"line-height: {LINE_H};}} div {{white-space: pre-wrap;}}")


def _body(text: str) -> str:
    return "".join(f"<div>{html.escape(ln) or '&#160;'}</div>" for ln in text.split("\n"))


_THAI = re.compile(r"[\u0e00-\u0e7f]+")


def _setup(text: str, st: TBStyle):
    """(css, archive, ฟังก์ชันแต่ง html). ฟอนต์ไม่มีอักษรไทย: คำไทยใช้ Sarabun แบบเดียวกัน (ไม่งั้นไทยไม่หนา และคัดลอก/ค้นหาไม่ได้)."""
    fp = Path(st.usable_font())
    css, arch, deco = _css(st, fp), pymupdf.Archive(str(fp.parent)), (lambda h: h)
    if _THAI.search(text) and not pymupdf.Font(fontfile=str(fp)).has_glyph(0x0E01):
        th = Path(fontstyle.variant(bundled_font(), st.bold, st.italic))
        arch.add(str(th.parent))
        css += f" @font-face {{font-family: TH; src: url({th.name});}} .th {{font-family: TH;}}"
        deco = lambda h: _THAI.sub(lambda m: f'<span class="th">{m.group(0)}</span>', h)
    return css, arch, deco


def _raised(text: str, st: TBStyle) -> tuple[str, float]:
    """(html, ระยะเผื่อเหนือบรรทัดแรก pt). MuPDF ตัดทุกอย่างที่สูงเกินขอบบนของกรอบ -> วรรณยุกต์ซ้อนสระ (นี้ ที่ เที่ยง)
    ในบรรทัดแรกหายบางส่วน: เริ่มกรอบให้สูงขึ้นแล้วเว้นช่องว่างเท่ากันไว้ข้างบน ข้อความอยู่ที่เดิม."""
    head = round(st.size * 0.6, 2)
    return f'<div style="padding-top: {head}pt; line-height: 0; font-size: 0"></div>' + _body(text), head


def put_html(tp, rect: pymupdf.Rect, text: str, st: TBStyle, css: str, arch, deco) -> float:
    """วางข้อความลงกรอบ -> ที่เหลือแนวตั้ง (pt, -1 = ไม่พอดี). ข้อความต้องไม่หายเงียบๆ:
    MuPDF ตัดบรรทัดที่ช่องว่างเท่านั้น คำไทยติดกันยาวกว่ากรอบ (หรือคำเดียวยาวกว่ากรอบ) = ไม่วาดเลยทั้งกล่อง -> ตัดบรรทัดให้ก่อน."""
    spare, doc = -1.0, tp.parent
    start = doc.xref_length()
    for k in (1.0, 0.94, 0.85, 0.7):             # วัดคลาดเคลื่อน (ฟอนต์สำรอง) -> ตัดให้แคบลงอีก
        body, _head = _raised(_wrapped(text, (rect.width - HTML_DX) * k, st), st)
        h, c, more = widefont.in_html(deco(body), css, [_font_file(st.usable_font())])
        for fb, name in more:
            arch.add(fb, name)
        spare, _ = tp.insert_htmlbox(rect, h, css=c, archive=arch, scale_low=1)
        if spare >= 0:
            break
    if _THAI.search(text) or max(text, default="") > "\uffff":
        fix_new_fonts(doc, start, [_font_file(p) for p in {st.usable_font(), fontstyle.variant(bundled_font(), st.bold, st.italic)}])
    return spare


@functools.lru_cache(maxsize=8)
def _font_file(path: str) -> bytes:
    return Path(path).read_bytes()


def _wrapped(text: str, width: float, st: TBStyle) -> str:
    """ขึ้นบรรทัดใหม่ในย่อหน้าที่ MuPDF ตัดเองไม่ได้ (มีคำไทย หรือมีคำยาวกว่ากรอบ) — ไทยตัดตามคำ. ย่อหน้าอื่นคงเดิม."""
    if not text or width <= 1:
        return text
    fp = st.usable_font()
    font = pymupdf.Font(fontfile=fp)
    wide = lambda s, f=font: f.text_length(s, fontsize=st.size) > width
    th = None
    if _THAI.search(text) and not font.has_glyph(0x0E01):
        th = _font_file(fontstyle.variant(bundled_font(), st.bold, st.italic))
    out = []
    for ln in text.split("\n"):
        thai = _THAI.search(ln)
        full = sum((pymupdf.Font(fontbuffer=th).text_length(r, fontsize=st.size) if t else font.text_length(r, fontsize=st.size))
                   for r, t in thai_runs(ln)) if th and thai else font.text_length(ln, fontsize=st.size)
        if full <= width or not (thai or any(wide(w) for w in ln.split())):
            out.append(ln); continue
        lead = ln[:len(ln) - len(ln.lstrip())]
        rows = wrap_text(ln, _font_file(fp), st.size, width, th)
        rows[0] = lead + rows[0].lstrip("\u00a0 ")
        out += rows
    return "\n".join(out)


def first_baseline(st: TBStyle) -> float:
    """เส้นฐานบรรทัดแรก (pt จากขอบบนของข้อความ) ที่ _flow() วาดจริง — วัดจาก MuPDF: 0.95 × ขนาด + 1 pt."""
    return st.size * (LINE_H / 2 + 0.3) + 1


def inner(st: TBStyle) -> float:
    return (st.bw if has_border(st) else 0.0) + PAD


def _flow(tp, x0: float, y0: float, x1: float, text: str, st: TBStyle) -> float:
    """วางข้อความลงหน้า tp เริ่มที่ (x0, y0) กว้างถึง x1 -> ความสูงที่ใช้ (pt).
    บรรทัดที่มีแท็บ: แต่ละช่วงวางที่จุดหยุดแท็บถัดไป (ทุก TAB pt) เหมือนตอนพิมพ์ —
    HTML ยุบแท็บเหลือช่องว่างเดียว จึงวาดทีละช่วงเอง."""
    fp = Path(st.usable_font())
    css, arch, deco = _setup(text, st)
    one = st.size * LINE_H
    big = 4000.0

    def box(x, y, txt):
        # MuPDF วางตัวอักษรเยื้องขวา 1 pt จากขอบกรอบเสมอ -> ชดเชย ให้ตรงกับกล่องพิมพ์บนจอ
        head = _raised("", st)[1]
        spare = put_html(tp, pymupdf.Rect(x - HTML_DX, y - head, max(x + 1, x1) - HTML_DX, y + big), txt, st, css, arch, deco)
        return big - spare if spare >= 0 else one
    if "\t" not in text:
        return box(x0, y0, text or " ")
    t2 = pymupdf.open(); p2 = t2.new_page(width=200, height=big)
    sp, _ = p2.insert_htmlbox(pymupdf.Rect(0, 0, 100, big), _body(" "), css=css, archive=arch, scale_low=1)
    extra = max(0.0, (big - sp) - one) if sp >= 0 else 0.0     # ส่วนเกินต่อกล่อง (นับครั้งเดียว ไม่ใช่ทุกบรรทัด)
    font = pymupdf.Font(fontfile=str(fp))
    y, plain = y0, []

    def flush():
        nonlocal y
        if plain:
            y += box(x0, y, "\n".join(plain)) - extra; plain.clear()
    for ln in text.split("\n"):
        if "\t" not in ln:
            plain.append(ln); continue
        flush()
        x, h = 0.0, one
        for i, seg in enumerate(ln.split("\t")):
            if i:
                x = (int(x // TAB) + 1) * TAB
            wd = font.text_length(seg, fontsize=st.size)
            if seg and x and x0 + x + min(wd, 3 * st.size) > x1:      # แท็บพ้นขอบขวา -> ขึ้นบรรทัดใหม่ (ข้อความต้องไม่หาย)
                y += h; x, h = 0.0, one
            if seg:
                h = max(h, box(x0 + x, y, seg) - extra)
            x += wd
        y += h
    flush()
    return y - y0 + extra


def one_line(text: str, st: TBStyle) -> float:
    """ความกว้างกล่อง (pt) ที่ไม่มีบรรทัดไหนถูกตัด."""
    font = pymupdf.Font(fontfile=st.usable_font())
    return max(font.text_length(ln, fontsize=st.size) for ln in text.split("\n")) + 2 * inner(st) + HTML_DX + 1


def fit_height(text: str, width: float, st: TBStyle) -> float:
    """ความสูงกล่อง (pt) ที่พอดีข้อความเมื่อกว้าง width."""
    pad = inner(st)
    tw = max(10.0, width - 2 * pad)
    tmp = pymupdf.open(); tp = tmp.new_page(width=tw + 10, height=4000)
    used = _flow(tp, 0, 0, tw, text or " ", st)
    return max(used, st.size * LINE_H) + 2 * pad + 1


def turn_of(doc, xref: int) -> int:
    """ข้อความในกล่องตะแคงไปกี่องศา (ทวนเข็ม) เทียบกับหน้า: กล่องที่วางไว้ก่อนหมุนหน้า."""
    t, v = doc.xref_get_key(xref, "Rotate")
    return int(v) % 360 if t == "int" else 0


def reading_size(rect: pymupdf.Rect, turn: int) -> tuple[float, float]:
    """(กว้าง, สูง) ตามแนวที่อ่านข้อความในกล่อง."""
    return (rect.height, rect.width) if turn in (90, 270) else (rect.width, rect.height)


def _appearance(doc, rect: pymupdf.Rect, text: str, st: TBStyle, turn: int = 0) -> int:
    """วาดกล่อง (พื้น + กรอบ + ข้อความ) เป็น Form XObject ในไฟล์ -> xref."""
    w, h = reading_size(rect, turn)
    tmp = pymupdf.open(); tp = tmp.new_page(width=w, height=h)
    if st.fill is not None or has_border(st):
        hb = st.bw / 2 if has_border(st) else 0
        tp.draw_rect(pymupdf.Rect(hb, hb, w - hb, h - hb),
                     color=st.border if has_border(st) else None, fill=st.fill, width=st.bw if has_border(st) else 0)
    pad = inner(st)
    if text:
        _flow(tp, pad, pad, w - pad, text, st)
        fontstyle.draw_rules(tp, fontstyle.all_segs(tp, st.under, st.size, st.color))
    res = tmp.xref_get_key(tp.xref, "Resources")
    memo: dict[int, int] = {}
    res_s = _remap(res[1], doc, tmp, memo) if res[0] in ("dict", "xref") else "<<>>"
    x = doc.get_new_xref()
    mat = {90: f"[0 1 -1 0 {h:.3f} 0]", 180: f"[-1 0 0 -1 {w:.3f} {h:.3f}]", 270: f"[0 -1 1 0 0 {w:.3f}]"}.get(turn)
    doc.update_object(x, f"<< /Type /XObject /Subtype /Form /BBox [0 0 {w:.3f} {h:.3f}] {'/Matrix ' + mat if mat else ''} /Resources {res_s} >>")
    doc.update_stream(x, tp.read_contents())
    return x


_REF = re.compile(r"(\d+) \d+ R\b")
_STREAM_KEYS = re.compile(r"/(Filter|DecodeParms|Length)\b\s*(\d+ 0 R|\d+|/\w+|\[[^\]]*\]|<<(?:[^<>]|<<[^<>]*>>)*>>)")


def _remap(obj: str, dst, src, memo) -> str:
    return _REF.sub(lambda m: f"{_graft(dst, src, int(m.group(1)), memo)} 0 R", obj)


def _graft(dst, src, xref: int, memo: dict) -> int:
    """คัดลอกวัตถุ (ฟอนต์ ฯลฯ) จากไฟล์ชั่วคราวเข้าไฟล์จริง โดยไม่แตะรายการหน้า
    (แทรกหน้าแล้วลบจะทำให้ตัวอ้างอิงหน้าที่เปิดค้างไว้ในโปรแกรมใช้ไม่ได้)."""
    if xref in memo:
        return memo[xref]
    nx = dst.get_new_xref()
    memo[xref] = nx
    obj = src.xref_object(xref, compressed=False)
    if src.xref_is_stream(xref):
        data = src.xref_stream(xref)
        obj = _STREAM_KEYS.sub("", obj)
        dst.update_object(nx, _remap(obj, dst, src, memo))
        dst.update_stream(nx, data)
    else:
        dst.update_object(nx, _remap(obj, dst, src, memo))
    return nx


# ---------------------------------------------------------------- กล่องที่มีเส้นชี้ ('ขีดฆ่า + คอมเมนต์')
NOTE_DS = "font-family:sans-serif;font-size:10pt;color:#000000;padding:3pt;"     # หน้าตากล่องแบบเดิม (add_freetext)
NOTE_FILL = (1.0, 0.98, 0.8)
CALLOUT = "/FreeTextCallout"


def note_style(border=(0.85, 0.0, 0.0)) -> TBStyle:
    """รูปแบบเริ่มต้นของกล่อง 'ขีดฆ่า + คอมเมนต์': ตัวเล็ก พื้นเหลืองอ่อน กรอบสีเดียวกับเส้นขีดฆ่า."""
    name, path = default_font()
    return TBStyle(font_name=name, font_path=path, size=10.0, border=tuple(border), bw=1.0, fill=NOTE_FILL)


def drawn_here(doc, xref: int) -> bool:
    """กล่องที่ไฟล์นี้วาดด้วย _appearance() (มีรูปแบบเก็บไว้)."""
    return doc.xref_get_key(xref, TB_KEY)[0] == "string"


def get_style(doc, xref: int) -> TBStyle | None:
    """รูปแบบของกล่องที่โปรแกรมนี้สร้าง. กล่อง 'ขีดฆ่า + คอมเมนต์' จากรุ่นก่อน v1.0.1 ไม่ได้เก็บรูปแบบไว้: หน้าตามีแบบเดียว."""
    try:
        if drawn_here(doc, xref):
            return TBStyle.from_json(doc.xref_get_key(xref, TB_KEY)[1])
        if doc.xref_get_key(xref, "DS")[1] == NOTE_DS:
            from .annots import border_rgb
            return note_style(border_rgb(doc, xref))
    except Exception:
        pass
    return None


def numbers(doc, xref: int, key: str) -> list[float] | None:
    t, v = doc.xref_get_key(xref, key)
    if t != "array":
        return None
    try:
        return [float(x) for x in v.strip("[] ").split()]
    except ValueError:
        return None


def geometry(page, a) -> tuple[pymupdf.Rect, pymupdf.Point | None]:
    """(กล่องข้อความจริงของคอมเมนต์ FreeText ไม่รวมเส้นชี้, ปลายเส้นชี้หรือ None) พิกัดหน้า. Rect ในไฟล์คลุมเส้นชี้ด้วย."""
    doc, r = page.parent, pymupdf.Rect(a.rect)
    rd = numbers(doc, a.xref, "RD")
    if rd and len(rd) == 4:   # RD = ระยะขอบ ซ้าย ล่าง ขวา บน (พิกัด PDF) -> พิกัดหน้า: บน=ล่าง
        r = pymupdf.Rect(r.x0 + rd[0], r.y0 + rd[3], r.x1 - rd[2], r.y1 - rd[1])
    if not drawn_here(doc, a.xref):          # กล่องที่วาดเอง: กรอบพอดีภาพ (หักเส้นอีก = คัดลอก/ลากแล้วเล็กลงทีละนิด)
        hw = (a.border.get("width") or 0) / 2   # กรอบเส้นทำให้กล่องใหญ่ขึ้นครึ่งเส้น: ตัดออก ไม่งั้นย้ายแต่ละครั้งกล่องโตขึ้น
        r = pymupdf.Rect(r.x0 + hw, r.y0 + hw, r.x1 - hw, r.y1 - hw)
    # CL มีความหมายเฉพาะกล่องแบบมีเส้นชี้ (IT = FreeTextCallout): PyMuPDF ใส่ CL ขยะ [0 0 …] ให้กล่องธรรมดาด้วย
    cl = numbers(doc, a.xref, "CL") if doc.xref_get_key(a.xref, "IT")[1] == CALLOUT else None
    return r, pymupdf.Point(cl[0], cl[1]) * page.transformation_matrix if cl and len(cl) >= 4 else None


def touch(tip, r) -> pymupdf.Point | None:
    """จุดที่เส้นชี้แตะขอบกล่อง: ด้านที่หันไปหาปลายเส้น ห่างจากมุมนิดหนึ่ง. None = ปลายอยู่ในกล่อง (ไม่ต้องมีเส้น)."""
    over_x, over_y = max(r.x0 - tip.x, tip.x - r.x1), max(r.y0 - tip.y, tip.y - r.y1)
    if max(over_x, over_y) <= 0:
        return None

    def along(v, a, b):
        m = min(6.0, (b - a) / 2)
        return min(max(v, a + m), b - m)
    if over_x >= over_y:
        return pymupdf.Point(r.x0 if tip.x < r.x0 else r.x1, along(tip.y, r.y0, r.y1))
    return pymupdf.Point(along(tip.x, r.x0, r.x1), r.y0 if tip.y < r.y0 else r.y1)


def pointer(tip, r, st: TBStyle) -> tuple[list, tuple, float]:
    """เส้นชี้จากกล่อง r ไปที่ tip: ([(จุด, จุด), …] = เส้น + หัวลูกศรสองข้าง, สี, ความหนา). กล่องไม่มีเส้นกรอบ: ใช้สีตัวอักษร."""
    color, w = (st.border, st.bw) if has_border(st) else (st.color, 1.0)
    at = touch(tip, r)
    if at is None:
        return [], color, w
    d = at - tip; n = max(abs(d), 0.01); arm = min(4 + 2.5 * w, n * 0.6); ux, uy = d.x / n * arm, d.y / n * arm
    heads = [pymupdf.Point(tip.x + ux * 0.88 - k * uy * 0.47, tip.y + uy * 0.88 + k * ux * 0.47) for k in (1, -1)]
    return [(tip, at), (tip, heads[0]), (tip, heads[1])], color, w


def _pointed(page, r: pymupdf.Rect, box: int, st: TBStyle, tip) -> tuple[pymupdf.Rect, int]:
    """(กรอบที่คลุมทั้งกล่องและเส้นชี้, ภาพใหม่ = เส้นชี้ + ภาพกล่องเดิม box)."""
    doc, (lines, color, w) = page.parent, pointer(tip, r, st)
    whole = pymupdf.Rect(r)
    for q in (q for ln in lines for q in ln):
        whole |= pymupdf.Rect(q.x - w, q.y - w, q.x + w, q.y + w)
    at = lambda q: f"{q.x - whole.x0:.3f} {whole.y1 - q.y:.3f}"
    draw = "".join(f"{at(p)} m {at(q)} l S\n" for p, q in lines)
    x = doc.get_new_xref()
    doc.update_object(x, f"<< /Type /XObject /Subtype /Form /BBox [0 0 {whole.width:.3f} {whole.height:.3f}] /Resources << /XObject << /Box {box} 0 R >> >> >>")
    doc.update_stream(x, (f"q {w:g} w 1 J 1 j {' '.join(f'{c:.4f}' for c in color)} RG\n{draw}Q\n"
                          f"q 1 0 0 1 {r.x0 - whole.x0:.3f} {whole.y1 - r.y1:.3f} cm /Box Do Q").encode())
    return whole, x


def get_min_h(doc, xref: int) -> float:
    try:
        t, v = doc.xref_get_key(xref, TBH_KEY)
        return float(v) if t in ("int", "real", "float") else 0.0
    except Exception:
        return 0.0


def inside(page, r: pymupdf.Rect, turn: int = 0) -> pymupdf.Rect:
    """กล่องล้นขอบหน้าทางท้ายข้อความ: เลื่อนกลับเข้ามา. กล่องสูงกว่าหน้า: หัวข้อความต้องไม่หลุดออกไปอีกฝั่ง
    (ไม่งั้นลดขนาดตัวอักษรกลับแล้วทั้งกล่องอยู่นอกหน้า มองไม่เห็นและคลิกไม่ได้)."""
    lim = flat_rect(page) + (2, 2, -2, -2)
    up, left = min(lim.y1 - r.y1, 0), min(lim.x1 - r.x1, 0)              # เลื่อนขึ้น/ซ้ายเท่าที่ล้น
    down, right = max(lim.y0 - r.y0, 0), max(lim.x0 - r.x0, 0)
    dx = min(right, max(lim.x1 - r.x1, 0)) if turn == 270 else max(left, min(lim.x0 - r.x0, 0)) if turn == 90 else 0
    dy = min(down, max(lim.y1 - r.y1, 0)) if turn == 180 else max(up, min(lim.y0 - r.y0, 0)) if turn == 0 else 0
    return r + (dx, dy, dx, dy)


def add_textbox(page, rect: pymupdf.Rect, text: str, st: TBStyle, title: str | None = None, fit: bool = True,
                min_h: float = 0.0, turn: int = 0, tip=None):
    """สร้างกล่องข้อความคอมเมนต์. tip = ปลายเส้นชี้ (พิกัดหน้า) ถ้ามี. fit = สูงพอดีข้อความ (ความกว้างคงตามที่ให้) แต่ไม่ต่ำกว่า min_h
    (ความสูงที่ผู้ใช้ลากขยายไว้ — ข้อความไม่มีวันถูกตัด)."""
    doc = page.parent
    r = pymupdf.Rect(rect)
    w, h = reading_size(r, turn)
    w = max(w, MIN_W)
    if fit:
        h = max(min_h, fit_height(text, w, st))
    # หัวข้อความอยู่กับที่ กล่องยืดไปทางท้ายข้อความ
    r = {90: pymupdf.Rect(r.x0, r.y1 - w, r.x0 + h, r.y1), 180: pymupdf.Rect(r.x1 - w, r.y1 - h, r.x1, r.y1),
         270: pymupdf.Rect(r.x1 - h, r.y0, r.x1, r.y0 + w)}.get(turn, pymupdf.Rect(r.x0, r.y0, r.x0 + w, r.y0 + h))
    r = inside(page, r, turn)
    a = page.add_freetext_annot(r, text or " ", fontsize=st.size, text_color=st.color, fill_color=st.fill,
                                border_width=st.bw if has_border(st) else 0)
    a.set_info(content=text, title=title or os.environ.get("USERNAME", "PDFThai"), subject="กล่องข้อความ")
    a.update()
    xref = a.xref
    del a
    doc.xref_set_key(xref, TB_KEY, pymupdf.get_pdf_str(st.to_json()))
    doc.xref_set_key(xref, "CL", "null")     # ไม่มีเส้นชี้
    if min_h > 0:
        doc.xref_set_key(xref, TBH_KEY, f"{min_h:.2f}")
    if turn:
        doc.xref_set_key(xref, "Rotate", str(turn))
    ap, whole, back = _appearance(doc, r, text, st, turn), r, ~page.transformation_matrix
    if tip is not None:                      # Rect = กล่อง + เส้นชี้, RD = ระยะจาก Rect ถึงกล่อง (มาตรฐาน PDF: โปรแกรมอื่นเห็นเป็นกล่องมีเส้นชี้)
        tip = pymupdf.Point(tip); whole, ap = _pointed(page, r, ap, st, tip)
        a, b = tip * back, (touch(tip, r) or tip) * back
        for k, v in (("IT", CALLOUT), ("LE", "/OpenArrow"), ("CL", f"[{a.x:.3f} {a.y:.3f} {b.x:.3f} {b.y:.3f}]"),
                     ("RD", f"[{r.x0 - whole.x0:.3f} {whole.y1 - r.y1:.3f} {whole.x1 - r.x1:.3f} {r.y0 - whole.y0:.3f}]")):
            doc.xref_set_key(xref, k, v)
        a = None
    pr = whole * back                        # พิกัดในไฟล์ PDF (กรอบพอดีภาพที่วาด ไม่บวกความหนาเส้นเพิ่ม)
    doc.xref_set_key(xref, "Rect", f"[{pr.x0:.3f} {pr.y0:.3f} {pr.x1:.3f} {pr.y1:.3f}]")
    doc.xref_set_key(xref, "AP", f"<</N {ap} 0 R>>")
    return next(x for x in page.annots() if x.xref == xref)


OWN = ("IRT", "RT", "Popup", "NM", "CreationDate", "P", "T", "F")      # ของคอมเมนต์ตัวเดิม ไม่ใช่หน้าตา: การผูก คำตอบ ผู้เขียน


def take_over(page, xref: int, new: int) -> int:
    """ให้คอมเมนต์ xref มีหน้าตา/ข้อความ/ตำแหน่งของ new แล้วเอา new ออก. ตัวเดิมยังเป็นตัวเดิม: ลบแล้วสร้างใหม่ทำให้คำตอบ
    (reply) ของคนอื่นที่ผูกกับกล่องถูกลบไปด้วยเงียบๆ และการผูกกับขีดฆ่าหลุด."""
    doc = page.parent; pdf = pymupdf._as_pdf_document(doc)
    old, src = (_M.pdf_load_object(pdf, x) for x in (xref, new))
    keys = lambda o: [_M.pdf_to_name(_M.pdf_dict_get_key(o, k)) for k in range(_M.pdf_dict_len(o))]
    for k in keys(old):
        if k not in OWN:
            _M.pdf_dict_dels(old, k)
    for k in keys(src):
        if k not in OWN or not _M.pdf_dict_gets(old, k).m_internal:
            _M.pdf_dict_puts(old, k, _M.pdf_deep_copy_obj(_M.pdf_dict_gets(src, k)))
    page.delete_annot(next(a for a in page.annots() if a.xref == new))
    _M.pdf_sync_page(pymupdf._as_pdf_page(page))
    return xref


def restyle(page, xref: int, st: TBStyle | None = None, text: str | None = None, rect=None,
            min_h: float | None = None) -> int:
    """วาดกล่องเดิมใหม่ด้วยรูปแบบ/ข้อความ/ตำแหน่ง/ความสูงใหม่ (สิ่งที่ไม่ให้มา = คงเดิม, เส้นชี้ยังชี้ที่เดิม) -> xref เดิม.
    rect = กล่องข้อความ (ไม่รวมเส้นชี้). เปลี่ยนข้อความ: ขีดฆ่าที่ผูกกันและเก็บข้อความเดียวกันไว้เปลี่ยนตาม."""
    from .annots import group_of
    doc = page.parent
    a = next((x for x in page.annots() or [] if x.xref == xref), None)
    if a is None:
        raise ValueError("ไม่พบกล่องข้อความ")
    mh = get_min_h(doc, xref) if min_h is None else min_h
    st, was = st or get_style(doc, xref) or TBStyle(), a.info.get("content", "")
    txt, title = was if text is None else text, a.info.get("title") or None
    r, tip = geometry(page, a)
    r = r if rect is None else pymupdf.Rect(rect)
    if txt != was:
        mates = set(group_of(page, xref)) - {xref}
        for m in page.annots() or []:
            if m.xref in mates and m.info.get("content", "") == was:
                m.set_info(content=txt)
    return take_over(page, xref, add_textbox(page, r, txt, st, title=title, min_h=mh, turn=turn_of(doc, xref), tip=tip).xref)


def expand_tabs(text: str, st: TBStyle) -> str:
    """แท็บ -> ช่องว่างกว้างรวมเท่าระยะถึงจุดหยุดแท็บ (คลาดไม่เกินราว ½ pt).
    ใช้กับ 'เพิ่มข้อความ' ที่เขียนลงหน้า: ทั้งบรรทัดเป็นข้อความชุดเดียว -> โหมดแก้ไขเห็นเป็นกล่องเดียว ย้าย/ลบได้ทั้งบรรทัด
    (ถ้าวาดทีละช่วงเหมือนกล่องคอมเมนต์ จะกลายเป็นหลายกล่องแยกกัน)."""
    if "\t" not in text:
        return text
    font = pymupdf.Font(fontfile=st.usable_font())
    units = [(" ", font.text_length(" ", fontsize=st.size))]
    for c in "\u2007\u2002\u2004\u2005\u2006\u2009\u200a":   # figure/en/⅓/¼/⅙ em/thin/hair space (เฉพาะที่ฟอนต์มี)
        if font.has_glyph(ord(c)):
            units.append((c, font.text_length(c, fontsize=st.size)))
    units = [u for u in units if u[1] > 0.1]

    def fill(gap):
        best = ("", gap)
        big = max(units, key=lambda u: u[1])
        for a_c, a_w in units:
            for b_c, b_w in units:
                for n in range(int(gap / a_w) + 2):
                    rest = gap - n * a_w
                    m = max(0, round(rest / b_w)) if b_w else 0
                    err = abs(rest - m * b_w)
                    if err < abs(best[1]) - 1e-6:
                        best = (a_c * n + b_c * m, err)
        return best[0] if best[0] or gap < min(u[1] for u in units) / 2 else big[0]
    out = []
    for ln in text.split("\n"):
        if "\t" not in ln:
            out.append(ln); continue
        x, acc = 0.0, ""
        for i, seg in enumerate(ln.split("\t")):
            if i:
                stop = (int((x + 0.01) // TAB) + 1) * TAB
                acc += fill(stop - x)
                x = stop          # นับจากจุดหยุดที่ตั้งใจ (ไม่สะสมเศษที่คลาด)
            acc += seg
            x += font.text_length(seg, fontsize=st.size)
        out.append(acc)
    return "\n".join(out)


def add_page_text(page, rect: pymupdf.Rect, text: str, st: TBStyle, wrap: bool) -> pymupdf.Rect:
    """'เพิ่มข้อความ': เขียนข้อความลงเนื้อหาหน้า (ไม่ใช่คอมเมนต์) ตำแหน่ง/ระยะแท็บตรงกับกล่องพิมพ์บนจอ.
    wrap=False = ไม่ตัดบรรทัด (กล่องพิมพ์กว้างตามข้อความ) -> เผื่อความกว้างให้ MuPDF ไม่ตัดบรรทัดเพราะวัดต่างกันนิดหน่อย.
    คืนกรอบที่ใช้จริง."""
    st = plain(st)
    pad = inner(st)
    r = pymupdf.Rect(rect)
    x1 = r.x1 - pad if wrap else max(r.x1 - pad, min(page.rect.x1, r.x1 + r.width * 0.5 + 20))
    used = _flow(page, r.x0 + pad, r.y0 + pad, x1, expand_tabs(text, st), st)
    if st.under:                 # หาตำแหน่งบรรทัดจากหน้าเปล่า (หน้าจริงมีข้อความอื่นปน)
        tmp = pymupdf.open(); tp = tmp.new_page(width=page.rect.width, height=page.rect.height)
        _flow(tp, r.x0 + pad, r.y0 + pad, x1, expand_tabs(text, st), st)
        fontstyle.draw_rules(page, fontstyle.all_segs(tp, st.under, st.size, st.color))
    return pymupdf.Rect(r.x0, r.y0, r.x1, r.y0 + used + 2 * pad)


def with_changes(st: TBStyle, **kw) -> TBStyle:
    return replace(st, **kw)
