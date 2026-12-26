"""ช่องฟอร์ม PDF (AcroForm): กรอกข้อความด้วยฟอนต์/ขนาด/สีที่เลือก.

- ค่าที่กรอกเก็บใน /V ตามมาตรฐาน (โปรแกรมอื่นอ่าน/แก้ต่อได้) ส่วนหน้าตา (appearance) วาดเองด้วยฟอนต์จริงที่เลือก
- รูปแบบเก็บใน /PDFThaiFF ของช่อง (JSON) และเขียนขนาด/สีลง /DA ด้วย (โปรแกรมอื่นมาแก้ช่องนี้จะได้ขนาด/สีเดิม)
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, replace
from pathlib import Path

import pymupdf

from . import fontstyle
from . import textbox as T
from .keepall import _M, _obj

FF_KEY = "PDFThaiFF"
PAD = 2.0                  # ระยะขอบในช่อง (pt) เท่ากับ Acrobat
TEXT, COMBO, LIST = pymupdf.PDF_WIDGET_TYPE_TEXT, pymupdf.PDF_WIDGET_TYPE_COMBOBOX, pymupdf.PDF_WIDGET_TYPE_LISTBOX
_THAI = re.compile(r"[\u0e00-\u0e7f]")


@dataclass
class Field:
    xref: int
    page: int
    kind: int
    name: str
    rect: pymupdf.Rect
    value: str
    multiline: bool = False
    comb: int = 0              # > 0 = ช่องแบบแยกตัวอักษรทีละช่องย่อย (จำนวนช่อง)
    password: bool = False
    readonly: bool = False
    maxlen: int = 0
    align: int = 0             # 0 ซ้าย 1 กลาง 2 ขวา
    fill: tuple | None = None
    border: tuple | None = None
    bw: float = 0.0
    choices: tuple = ()
    editable: bool = False     # combobox ที่พิมพ์ค่าเองได้

    @property
    def text_like(self) -> bool:
        return self.kind in (TEXT, COMBO)


def widget(page, xref: int):
    return next((w for w in page.widgets() or [] if w.xref == xref), None)


def _inherit(doc, xref: int, key: str):
    """ค่าที่สืบทอดจากช่องแม่ (/Parent) ได้ เช่น /Q /DA /MaxLen."""
    for _ in range(8):
        t, v = doc.xref_get_key(xref, key)
        if t != "null":
            return t, v
        t, v = doc.xref_get_key(xref, "Parent")
        if t != "xref":
            break
        xref = int(v.split()[0])
    return "null", "null"


def info(page, w) -> Field:
    doc, fl = page.parent, w.field_flags or 0
    q = _inherit(doc, w.xref, "Q")
    maxlen = w.text_maxlen or 0
    multi = w.field_type == TEXT and bool(fl & pymupdf.PDF_TX_FIELD_IS_MULTILINE)
    comb = maxlen if w.field_type == TEXT and fl & pymupdf.PDF_TX_FIELD_IS_COMB and maxlen and not multi else 0
    col = lambda c: tuple(c) if c and len(c) == 3 else (tuple(c) * 3 if c and len(c) == 1 else None)
    opts = tuple((o[1] if isinstance(o, (list, tuple)) else o) for o in (w.choice_values or []))
    v = w.field_value
    v = "" if v in (None, False) else str(v).replace("\r\n", "\n").replace("\r", "\n")
    if w.field_type in (COMBO, LIST):       # /V เก็บรหัส (THLCH) แต่บนหน้าเห็นชื่อ (Laem Chabang)
        v = next((o[1] for o in w.choice_values or [] if isinstance(o, (list, tuple)) and o[0] == v), v)
    return Field(w.xref, page.number, w.field_type, w.field_label or w.field_name or "", pymupdf.Rect(w.rect),
                 v, multi, comb,
                 w.field_type == TEXT and bool(fl & pymupdf.PDF_TX_FIELD_IS_PASSWORD),
                 bool(fl & pymupdf.PDF_FIELD_IS_READ_ONLY), maxlen, int(q[1]) if q[0] == "int" else 0,
                 col(w.fill_color), col(w.border_color), float(w.border_width or 0) if w.border_color else 0.0,
                 opts, w.field_type == COMBO and bool(fl & pymupdf.PDF_CH_FIELD_IS_EDIT))


# ---------------------------------------------------------------- รูปแบบ
def _family(da_font: str) -> tuple[str, str]:
    """ฟอนต์ใน /DA (Helv, TiRo, Cour, ArialMT …) -> (ชื่อ, ไฟล์ในเครื่อง)."""
    n = (da_font or "").lower()
    want = (["timesnewroman", "liberationserif"] if n.startswith(("ti", "times")) else
            ["couriernew", "liberationmono"] if n.startswith("co") else ["arial", "liberationsans"])
    try:
        from . import fontdb
        idx = fontdb.by_name()
        for k in ([fontdb.norm(da_font)] if da_font and n not in ("helv", "tiro", "cour", "zadb") else []) + want:
            for c in (k, k + "regular"):
                p = idx.get(c)
                if p and Path(p).suffix.lower() in (".ttf", ".otf") and Path(p).exists():
                    return fontdb.database()[p]["name"].replace(" Regular", ""), p
    except Exception:
        pass
    return T.default_font()


def saved_style(doc, xref: int) -> T.TBStyle | None:
    try:
        t, v = doc.xref_get_key(xref, FF_KEY)
        if t == "string":
            return T.TBStyle.from_json(v)
    except Exception:
        pass
    return None


def is_auto(page, w) -> bool:
    """ช่องนี้ใช้ขนาดอัตโนมัติ (ย่อให้พอดีช่อง) ไหม."""
    try:
        t, v = page.parent.xref_get_key(w.xref, FF_KEY)
        if t == "string":
            return bool(json.loads(v).get("auto"))
    except Exception:
        pass
    return not w.text_fontsize


def lead(text: str) -> float:
    """ระยะบรรทัด (เท่าของขนาด): ไทยต้องเผื่อสระบน-ล่าง อังกฤษชิดได้แบบ Acrobat."""
    return T.LINE_H if _THAI.search(text) else 1.15


def style_of(page, w, f: Field | None = None) -> T.TBStyle:
    """รูปแบบของช่อง: ที่เคยตั้งไว้ > ตามที่ผู้ทำฟอร์มกำหนด (/DA). ขนาด 0 (อัตโนมัติ) = คำนวณให้พอดีช่อง."""
    st = saved_style(page.parent, w.xref)
    if st:
        return T.plain(st)
    f = f or info(page, w)
    name, path = _family(w.text_font)
    c = w.text_color or (0, 0, 0)
    c = tuple(c) * 3 if len(c) == 1 else tuple(c)[:3] if len(c) == 3 else (0.0, 0.0, 0.0)
    st = T.plain(T.TBStyle(font_name=name, font_path=path, size=w.text_fontsize or 12.0, color=c))
    return st if w.text_fontsize else replace(st, size=auto_size(f, f.value, st))


def with_glyphs(st: T.TBStyle, text: str) -> T.TBStyle:
    """พิมพ์ไทยในฟอนต์ที่ไม่มีอักษรไทย (เช่น Arial): เปลี่ยนเป็น Tahoma/Sarabun ให้ ไม่ปล่อยให้เป็นฟอนต์สุ่ม."""
    th = _THAI.search(text)
    if th and not _has(st.base_font(), th.group(0)):
        name, path = T.default_font()
        return replace(st, font_name=name, font_path=path)
    return st


_GLYPH: dict = {}


def _has(path: str, ch: str) -> bool:
    k = (path, ch)
    if k not in _GLYPH:
        _GLYPH[k] = bool(pymupdf.Font(fontfile=path).has_glyph(ord(ch)))
    return _GLYPH[k]


def _inner(f: Field) -> float:
    return PAD + (f.bw if f.border else 0.0)


def _dims(f: Field, turn: int = 0) -> tuple[float, float]:
    return (f.rect.height, f.rect.width) if turn in (90, 270) else (f.rect.width, f.rect.height)


def _shown(f: Field, text: str) -> str:
    return "*" * len(text) if f.password else text


_STACK = re.compile("[\u0e31\u0e34-\u0e37\u0e47\u0e4d][\u0e48-\u0e4c]|[\u0e48-\u0e4b]\u0e33")
_INK: dict = {}


def _ink(path: str, ch: str) -> tuple[float, float]:
    """(สูงเหนือเส้นฐาน, ลึกใต้เส้นฐาน) ของหมึกจริง เท่าของขนาด — วัดจากฟอนต์."""
    k = (path, ch)
    if k not in _INK:
        d = pymupdf.open(); p = d.new_page(width=600, height=400)
        st = T.TBStyle(font_path=path, size=100)
        _put(p, pymupdf.Rect(100, 100, 600, 400), ch, st)
        pm = p.get_pixmap(colorspace=pymupdf.csGRAY, alpha=False)
        rows = [y for y in range(pm.height) if min(pm.samples[y * pm.stride: y * pm.stride + pm.width]) < 128]
        base = 100 + (0.35 + lead(ch) / 2) * 100
        _INK[k] = ((base - rows[0]) / 100, (rows[-1] + 1 - base) / 100) if rows else (0.75, 0.22)
    return _INK[k]


def _span(text: str, st: T.TBStyle) -> tuple[float, float]:
    """ความสูงหมึกเหนือ/ใต้เส้นฐาน (pt) ที่ข้อความนี้ต้องใช้ — ไทยที่มีวรรณยุกต์ซ้อนสระสูงกว่า."""
    th = _THAI.search(text)
    a, b = _ink(st.base_font(), "\u0e1b\u0e35\u0e48\u0e01\u0e39" if _STACK.search(text) else "\u0e01\u0e35\u0e01\u0e39" if th else "Hg")
    if st.under:                                     # เส้นใต้ต้องไม่ตกขอบช่อง
        b = max(b, fontstyle.rule_ys(1.0, st.under)[-1] + 0.05)
    return a * st.size, b * st.size


def baseline(f: Field, text: str, st: T.TBStyle, turn: int = 0) -> float:
    """เส้นฐานบรรทัดแรก (pt จากขอบบนช่อง) — ใช้ทั้งตอนพิมพ์และตอนวาดจริง จึงไม่ขยับ."""
    up, down = _span(text, st)
    if f.multiline:
        return max(min(_inner(f), 2) + st.size * (0.35 + lead(text) / 2), up + 1)
    h = _dims(f, turn)[1]
    y = h / 2 + 0.35 * st.size                       # กึ่งกลางแนวตั้ง
    if y - up < 1 or y + down > h - 1:               # ช่องเตี้ย: เลื่อนให้วรรณยุกต์ไม่โดนตัด
        y = min(up + 1, h - 1 - down) if up + down <= h - 2 else (h + up - down) / 2
    return y


def fits(f: Field, text: str, st: T.TBStyle, turn: int = 0) -> bool:
    """ข้อความอยู่ในช่องครบไหม (ไม่ถูกตัด)."""
    if not text:
        return True
    st, (w, h) = with_glyphs(st, text), _dims(f, turn)
    pad = _inner(f)
    if f.multiline:
        top = baseline(f, text, st, turn) - st.size * (0.35 + lead(text) / 2)
        return top + _used(text, st, w - 2 * pad, f.align) <= h + st.size * 0.35
    tall = sum(_span(text, st)) <= h
    return tall if f.comb else tall and _width(_shown(f, text), st) <= w - 2 * pad + 0.8


def auto_size(f: Field, text: str, st: T.TBStyle, turn: int = 0) -> float:
    """ขนาดอัตโนมัติ: ไม่เกิน 12 pt และย่อลงจนข้อความพอดีช่อง."""
    h = _dims(f, turn)[1]
    s = 12.0 if f.multiline else max(5.0, min(12.0, (h - 2) / 1.25))
    while s > 5 and not fits(f, text, replace(st, size=s), turn):
        s -= 0.5
    return round(s, 1)


# ---------------------------------------------------------------- วาด
def _put(tp, rect, text, st, align=0) -> float:
    css, arch, deco = T._setup(text, st)
    css += f" div {{text-align: {('left', 'center', 'right')[align]}; line-height: {lead(text)};}}"
    head = T._raised("", st)[1]
    spare = T.put_html(tp, rect + (-T.HTML_DX, -head, -T.HTML_DX, 0), text, st, css, arch, deco)
    return rect.height - spare if spare >= 0 else rect.height


def _used(text, st, width, align=0) -> float:
    d = pymupdf.open(); p = d.new_page(width=width + 10, height=4000)
    return _put(p, pymupdf.Rect(0, 0, max(width, 5), 4000), text, st, align)


def _width(text, st) -> float:
    """ความกว้างจริงหลังจัดรูปอักษร (รวมฟอนต์สำรอง)."""
    d = pymupdf.open(); p = d.new_page(width=8000, height=st.size * 4)
    _put(p, pymupdf.Rect(0, 0, 7990, st.size * 4), text, st)
    xs = [c["bbox"][2] for b in p.get_text("rawdict")["blocks"] for l in b.get("lines", []) for s in l["spans"] for c in s["chars"]]
    return max(xs, default=0.0)


def _appearance(doc, f: Field, text: str, st: T.TBStyle, turn: int) -> int:
    """พื้น + กรอบของช่อง + ข้อความ เป็น Form XObject -> xref."""
    st, (w, h) = with_glyphs(st, text), _dims(f, turn)
    tmp = pymupdf.open(); tp = tmp.new_page(width=w, height=h)
    if f.fill or (f.border and f.bw):
        b = f.bw / 2 if f.border else 0
        tp.draw_rect(pymupdf.Rect(b, b, w - b, h - b), color=f.border if f.bw else None, fill=f.fill, width=f.bw if f.border else 0)
    pad, t = _inner(f), _shown(f, text)
    top = baseline(f, t, st, turn) - st.size * (0.35 + lead(t) / 2)
    if f.kind == LIST:
        t = "\n".join(f.choices); rh = st.size * lead(t); fit = max(1, int((h - 2 * pad) / rh))
        pick = next((i for i, o in enumerate(f.choices) if o == text), -1); top = max(0, pick - fit + 1)
        for k, o in enumerate(f.choices[top: top + fit]):
            y = pad + k * rh
            if top + k == pick:              # แถบทึบบนแถวที่เลือก (แบบเดียวกับ Acrobat)
                tp.draw_rect(pymupdf.Rect(pad / 2, y, w - pad / 2, y + rh), color=None, fill=(0.6, 0.757, 0.855))
            if o.strip():
                _put(tp, pymupdf.Rect(pad, y, pad + 8000, y + 500), o, st)
    elif t and f.multiline:
        _put(tp, pymupdf.Rect(pad, top, w - pad, 4000), t, st, f.align)
    elif t and f.comb:
        cw = w / f.comb
        for i, ch in enumerate(t[: f.comb]):
            if ch.strip():
                x = i * cw + (cw - _width(ch, st)) / 2
                _put(tp, pymupdf.Rect(x, baseline(f, t, st, turn) - st.size * (0.35 + lead(ch) / 2), x + 500, top + 500), ch, st)
    elif t:
        t = t.replace("\n", " ")
        tw = _width(t, st) if f.align else 0
        x = {0: pad, 1: (w - tw) / 2, 2: w - pad - tw}[f.align]
        _put(tp, pymupdf.Rect(x, top, x + 8000, top + 500), t, st)
    if t:
        fontstyle.draw_rules(tp, fontstyle.all_segs(tp, st.under, st.size, st.color))
        try:
            tmp.subset_fonts()       # ฝังเฉพาะตัวอักษรที่ใช้ (ไม่งั้นแต่ละช่องพกฟอนต์ทั้งไฟล์)
        except Exception:
            pass
    memo: dict = {}
    tp = tmp[0]
    res = tmp.xref_get_key(tp.xref, "Resources")
    res_s = T._remap(res[1], doc, tmp, memo) if res[0] in ("dict", "xref") else "<<>>"
    W, H = f.rect.width, f.rect.height
    mat = {90: f"[0 1 -1 0 {W:.3f} 0]", 180: f"[-1 0 0 -1 {W:.3f} {H:.3f}]", 270: f"[0 -1 1 0 0 {H:.3f}]"}.get(turn, "[1 0 0 1 0 0]")
    x = doc.get_new_xref()
    doc.update_object(x, f"<< /Type /XObject /Subtype /Form /BBox [0 0 {w:.3f} {h:.3f}] /Matrix {mat} /Resources {res_s} >>")
    doc.update_stream(x, b"/Tx BMC\nq\n" + tp.read_contents() + b"\nQ\nEMC\n")
    return x


def _turn(doc, xref: int) -> int:
    t, v = doc.xref_get_key(xref, "MK/R")
    return int(v) % 360 if t == "int" else 0


def paint(page, w, text: str, st: T.TBStyle, auto: bool = False) -> None:
    """แทนหน้าตาของช่องด้วยฟอนต์ที่เลือก (เรียกหลัง w.update())."""
    doc = page.parent
    f = info(page, w)
    doc.xref_set_key(w.xref, FF_KEY, pymupdf.get_pdf_str(json.dumps({**asdict(st), "auto": auto}, ensure_ascii=False)))
    doc.xref_set_key(w.xref, "AP", f"<</N {_appearance(doc, f, text, st, _turn(doc, w.xref))} 0 R>>")


def put_value(doc, xref: int, val: str) -> None:
    """เก็บงานที่ PyMuPDF ไม่ทำ: ค่าว่างไม่ถูกเขียน (ช่องล้างไม่ลง) และค่าแบบ rich text เดิม (/RV) ค้างอยู่."""
    own = xref
    if doc.xref_get_key(xref, "T")[0] == "null":
        t, v = doc.xref_get_key(xref, "Parent")
        own = int(v.split()[0]) if t == "xref" else xref
    for x in {own, xref}:
        if doc.xref_get_key(x, "RV")[0] != "null":
            doc.xref_set_key(x, "RV", "null")
    if not val:
        doc.xref_set_key(own, "V", "()")
        if own != xref and doc.xref_get_key(xref, "V")[0] != "null":
            doc.xref_set_key(xref, "V", "null")


def clear(page, xref: int) -> None:
    """ล้างค่าช่องเดียว คงฟอนต์/ขนาด/สีที่ตั้งไว้."""
    w = widget(page, xref)
    if w.field_type in (pymupdf.PDF_WIDGET_TYPE_CHECKBOX, pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON):
        return _mark(page.parent, xref, "Off", set())
    if w.field_type not in (TEXT, COMBO, LIST):
        return
    st, auto = saved_style(page.parent, xref), is_auto(page, w)
    put_value(page.parent, xref, "")
    w = widget(page, xref)              # อ่านใหม่หลังล้างค่า แล้ววาดช่องเปล่า
    w.field_value = ""
    w.update()
    if w.field_type == LIST:
        page.parent.xref_set_key(_owner(page.parent, xref), "I", "null"); _paint_list(page, w, "")
    elif st:
        paint(page, w, "", st, auto)


def _put_code(doc, w, val: str) -> None:
    """รายการเลือก: เก็บรหัสตามมาตรฐาน ไม่ใช่ชื่อที่เห็น (ปลายทางอ่านฟอร์มด้วยรหัส). เรียกหลัง w.update()."""
    opts = [tuple(o[:2]) if isinstance(o, (list, tuple)) else (o, o) for o in w.choice_values or []]
    i = next((i for i, o in enumerate(opts) if o[1] == val), None)
    own = _owner(doc, w.xref)
    if i is not None and opts[i][0] != val:
        doc.xref_set_key(own, "V", pymupdf.get_pdf_str(opts[i][0]))
        if own != w.xref:
            doc.xref_set_key(w.xref, "V", "null")
    if w.field_type == LIST:
        doc.xref_set_key(own, "I", "null" if i is None else f"[{i}]")


def _paint_list(page, w, shown: str) -> None:
    """กล่องรายการ: MuPDF วาดรายชื่อเฉยๆ ไม่บอกว่าเลือกตัวไหน และวาดไทยไม่ได้ -> วาดเองให้เห็นแถวที่เลือก."""
    f = info(page, w); st = with_glyphs(replace(style_of(page, w, f), size=w.text_fontsize or 12.0), "\n".join(f.choices))
    page.parent.xref_set_key(w.xref, "AP", f"<</N {_appearance(page.parent, f, shown, st, _turn(page.parent, w.xref))} 0 R>>")


def _write(page, w, val: str, st: T.TBStyle, auto: bool) -> None:
    """ค่า + รูปแบบลงช่อง: /V, /DA (0 = ขนาดอัตโนมัติตามมาตรฐาน) และหน้าตา."""
    doc = page.parent
    w.field_value = val
    w.update()
    put_value(doc, w.xref, val)
    if w.field_type == COMBO:
        _put_code(doc, w, val)
    n = Path(st.font_path).stem.lower() + st.font_name.lower()
    font = "TiRo" if "times" in n or ("serif" in n and "sans" not in n) else "Cour" if "cour" in n or "mono" in n else "Helv"
    c = " ".join(f"{v:g}" for v in st.color)
    # เขียนที่ตัวช่องเอง: PyMuPDF ไม่ยอมเขียน /DA ให้ช่องที่มีช่องแม่ (ขนาด/สีจะค้างค่าเดิม)
    doc.xref_set_key(w.xref, "DA", pymupdf.get_pdf_str(f"{c} rg /{font} {0 if auto else st.size:g} Tf"))
    paint(page, w, val, st, auto)


def _owner(doc, xref: int) -> int:
    """ตัวที่ถือชื่อและค่าของช่อง (ช่องที่วางหลายที่ เก็บค่าไว้ที่แม่)."""
    if doc.xref_get_key(xref, "T")[0] == "null":
        t, v = doc.xref_get_key(xref, "Parent")
        return int(v.split()[0]) if t == "xref" else xref
    return xref


def drop_xfa(doc) -> None:
    """ฟอร์ม XFA เก็บค่าทุกช่องไว้อีกชุด และ Acrobat แสดงชุดนั้น: กรอกแล้วต้องเอาออก ไม่งั้นปลายทางเห็นค่าเดิม."""
    cat = doc.pdf_catalog()
    t, v = doc.xref_get_key(cat, "AcroForm")
    path = (int(v.split()[0]), "XFA") if t == "xref" else (cat, "AcroForm/XFA")
    if t != "null" and doc.xref_get_key(*path)[0] != "null":
        doc.xref_set_key(*path, "null")


def _pages_of(doc, xrefs: set[int], index: int) -> list[int]:
    if len(xrefs) < 2:
        return [index]
    return sorted({index} | {i for i in range(doc.page_count) if any(a[0] in xrefs for a in doc[i].annot_xrefs())})


def _states(doc, xref: int) -> list[str]:
    """ค่า "ติ๊กอยู่" ของช่องนี้ (ชื่อรูปเครื่องหมายที่ไม่ใช่ Off)."""
    ap = _M.pdf_dict_getp(_obj(doc, xref), "AP/N")
    if _M.pdf_is_stream(ap) or not _M.pdf_is_dict(ap):
        return []
    return [n for n in (_M.pdf_to_name(_M.pdf_dict_get_key(ap, i)) for i in range(_M.pdf_dict_len(ap))) if n != "Off"]


def _mark(doc, xref: int, value: str, on: set[int]) -> None:
    """ค่า value ลงตัวที่ถือชื่อช่อง และเครื่องหมายของทุกช่องชื่อเดียวกัน (on = ช่องที่ติ๊ก)."""
    own = _owner(doc, xref)
    for x in {xref, *_twins(doc, xref)}:
        o = _obj(doc, x)
        _M.pdf_dict_puts(o, "AS", _M.pdf_new_name(value if x in on else "Off"))
        if x != own:
            _M.pdf_dict_dels(o, "V")
    _M.pdf_dict_puts(_obj(doc, own), "V", _M.pdf_new_name(value if on else "Off"))


def tick(doc, index: int, xref: int) -> tuple[bool, str, list[int]]:
    """คลิกช่องติ๊ก/ปุ่มเลือก. คืน (ติ๊กอยู่ไหม, ค่า, หน้าที่เปลี่ยน). ช่องชื่อเดียวกันที่อยู่ที่อื่นเปลี่ยนตามมาตรฐาน:
    ค่าอยู่ที่แม่ และทุกช่องที่มีค่านั้นติ๊กพร้อมกัน (ปุ่มเลือก: เฉพาะปุ่มที่คลิก เว้นแต่ฟอร์มสั่งให้พร้อมกัน)."""
    page = doc[index]; w = widget(page, xref)
    if w is None:
        raise ValueError("ไม่พบช่องฟอร์ม")
    radio, unison = w.field_type == pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON, bool((w.field_flags or 0) & 1 << 25)
    was = _M.pdf_to_name(_M.pdf_dict_gets(_obj(doc, xref), "AS"))
    if not _states(doc, xref):              # ฟอร์มที่ไม่มีรูปเครื่องหมายมาให้: ให้ไลบรารีวาด
        w.field_value = "Off"; w.update()
    mine = next(iter(_states(doc, xref)), "Yes")
    on = radio or was != mine
    kin = {xref, *_twins(doc, xref)}
    drop_xfa(doc)
    _mark(doc, xref, mine, {x for x in kin if x == xref or ((not radio or unison) and mine in _states(doc, x))} if on else set())
    return on, mine, _pages_of(doc, kin, index)


def choose(doc, index: int, xref: int, shown: str) -> list[int]:
    """เลือกรายการในกล่องรายการ (list box)."""
    kin = {xref, *_twins(doc, xref)}; pages = _pages_of(doc, kin, index); drop_xfa(doc)
    for i in pages:
        page = doc[i]
        for w in [w for w in page.widgets() or [] if w.xref in kin]:
            w.field_value = shown; w.update(); put_value(doc, w.xref, shown); _put_code(doc, w, shown); _paint_list(page, w, shown)
    return pages


def _twins(doc, xref: int) -> list[int]:
    """ช่องชื่อเดียวกันที่อยู่หลายที่ในเอกสาร (ค่าต้องเปลี่ยนพร้อมกัน)."""
    t, v = doc.xref_get_key(xref, "Parent")
    if t != "xref" or doc.xref_get_key(xref, "T")[0] != "null":
        return []
    t, v = doc.xref_get_key(int(v.split()[0]), "Kids")
    kids = [int(x) for x in re.findall(r"(\d+) \d+ R", v)] if t == "array" else []
    return [k for k in kids if k != xref]


def set_field(doc, index: int, xref: int, text: str | None, st: T.TBStyle, auto: bool = False) -> list[int]:
    """กรอกค่า + รูปแบบลงช่อง (text=None = คงค่าเดิม เปลี่ยนแค่รูปแบบ). คืนหน้าที่เปลี่ยน."""
    page = doc[index]
    w = widget(page, xref)
    if w is None:
        raise ValueError("ไม่พบช่องฟอร์ม")
    old = info(page, w).value
    val = old if text is None else text
    _settle(doc); drop_xfa(doc)
    _write(page, w, val, st, auto)
    pages = {index}
    twins = set(_twins(doc, xref)) if val != old else set()
    if twins:
        for i in range(doc.page_count):
            pg = page if i == index else doc[i]
            for w2 in list(pg.widgets() or []):
                if w2.xref in twins:
                    s2, a2 = style_of(pg, w2), is_auto(pg, w2)
                    if a2:
                        s2 = replace(s2, size=auto_size(info(pg, w2), val, s2, _turn(doc, w2.xref)))
                    _write(pg, w2, val, s2, a2)
                    pages.add(i)
    return sorted(pages)


def _settle(doc) -> None:
    """/NeedAppearances true = โปรแกรมอื่นจะวาดทุกช่องใหม่ด้วยฟอนต์ตัวเอง (ฟอนต์ที่เลือกหาย).
    วาดช่องที่ยังไม่มีหน้าตาให้ครบ แล้วปิดค่านี้."""
    cat = doc.pdf_catalog()
    t, v = doc.xref_get_key(cat, "AcroForm")
    path = (int(v.split()[0]), "NeedAppearances") if t == "xref" else (cat, "AcroForm/NeedAppearances")
    if doc.xref_get_key(*path)[1] != "true":
        return
    for p in doc:
        for w in p.widgets() or []:
            if doc.xref_get_key(w.xref, "AP")[0] == "null" and w.field_type in (TEXT, COMBO, LIST):
                w.update()
    doc.xref_set_key(*path, "false")


def style_all(doc, st: T.TBStyle, auto: bool = False) -> tuple[int, list[int], int]:
    """ใช้รูปแบบเดียวกับทุกช่องข้อความในไฟล์ (รวมช่องที่ยังว่าง). คืน (จำนวนช่อง, หน้าที่เปลี่ยน, จำนวนช่องที่ข้อความล้น)."""
    n, pages, over = 0, set(), 0
    _settle(doc); drop_xfa(doc)
    for p in doc:
        for w in list(p.widgets() or []):
            f = info(p, w)
            if not f.text_like or f.readonly:
                continue
            s = replace(st, size=auto_size(f, f.value, st, _turn(doc, w.xref))) if auto else st
            _write(p, w, f.value, with_glyphs(s, f.value), auto)
            over += not fits(f, f.value, s, _turn(doc, w.xref))
            n += 1; pages.add(p.number)
    return n, sorted(pages), over


def neighbours(doc, index: int, xref: int, step: int):
    """ช่องข้อความถัดไป/ก่อนหน้า (Tab / Shift+Tab) ตามลำดับในไฟล์ ข้ามหน้าได้ -> (หน้า, xref) หรือ None."""
    rng = range(index, doc.page_count) if step > 0 else range(index, -1, -1)
    for i in rng:
        xs = [w.xref for w in doc[i].widgets() or [] if w.field_type in (TEXT, COMBO)
              and not (w.field_flags or 0) & pymupdf.PDF_FIELD_IS_READ_ONLY]
        if step < 0:
            xs.reverse()
        if i == index and xref in xs:
            xs = xs[xs.index(xref) + 1:]
        if xs:
            return i, xs[0]
    return None
