"""กล่องข้อความคอมเมนต์ (เครื่องมือ 'คอมเมนต์'): คลิก/ลากบนหน้า -> พิมพ์ในกล่องได้เลย.

- ปรับได้: ฟอนต์ (ฟอนต์ในเครื่อง), ขนาด, สีตัวอักษร, ความหนา/สีเส้นกรอบ, สีพื้นหลัง (หรือโปร่งใส)
- เก็บเป็นคอมเมนต์ FreeText มาตรฐาน (โปรแกรมอื่นเห็นข้อความในรายการคอมเมนต์) แต่วาดหน้าตาเอง
  (appearance stream) ด้วยฟอนต์ที่เลือกจริง + จัดคำไทยด้วย HarfBuzz -> เปิดที่ไหนก็หน้าตาเหมือนกัน
- รูปแบบเก็บไว้ในคีย์ /PDFThaiTB ของคอมเมนต์ (JSON) เพื่อย้าย/แก้/เปลี่ยนรูปแบบภายหลังได้
"""
from __future__ import annotations

import html
import json
import os
import re
from dataclasses import asdict, dataclass, replace
from pathlib import Path

import pymupdf

from .paths import app_dir

TB_KEY = "PDFThaiTB"
PAD = 3.0          # ระยะขอบในกล่อง (pt) ไม่รวมความหนาเส้น
LINE_H = 1.3       # ระยะบรรทัด (เท่าของขนาดตัวอักษร)
MIN_W = 40.0

# ทุกสีมีชื่อกำกับ (ไม่ใช้สีอย่างเดียวบอกความหมาย)
COLORS = [("ดำ", (0.0, 0.0, 0.0)), ("แดง", (0.85, 0.1, 0.1)), ("ส้ม", (0.85, 0.35, 0.0)),
          ("เหลืองเข้ม", (0.8, 0.6, 0.0)), ("เขียว", (0.1, 0.55, 0.2)), ("ฟ้า", (0.15, 0.55, 0.9)),
          ("น้ำเงิน", (0.1, 0.2, 0.7)), ("ม่วง", (0.5, 0.2, 0.7)), ("เทา", (0.45, 0.45, 0.45)), ("ขาว", (1.0, 1.0, 1.0))]
FILLS = [("ไม่มีพื้น (โปร่งใส)", None), ("ขาว", (1.0, 1.0, 1.0)), ("เหลืองอ่อน", (1.0, 0.98, 0.8)),
         ("ฟ้าอ่อน", (0.88, 0.94, 1.0)), ("เขียวอ่อน", (0.9, 0.97, 0.88)), ("ชมพูอ่อน", (1.0, 0.9, 0.92)),
         ("เทาอ่อน", (0.93, 0.93, 0.93))]
WIDTHS = [("ไม่มีเส้นกรอบ", 0.0), ("บาง 0.5 pt", 0.5), ("1 pt", 1.0), ("1.5 pt", 1.5), ("หนา 2 pt", 2.0),
          ("หนามาก 3 pt", 3.0)]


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
    border: tuple = (0.85, 0.35, 0.0)
    bw: float = 1.5
    fill: tuple | None = None

    def usable_font(self) -> str:
        p = self.font_path
        if p and Path(p).exists() and Path(p).suffix.lower() in (".ttf", ".otf"):
            return p
        return bundled_font()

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
def _settings_file() -> Path:
    from .i18n import _settings_path
    return _settings_path()


def load_default() -> TBStyle:
    try:
        d = json.loads(_settings_file().read_text(encoding="utf-8")).get("textbox")
        if d:
            st = TBStyle.from_json(json.dumps(d))
            if st.font_path and Path(st.font_path).exists():
                return st
    except Exception:
        pass
    name, path = default_font()
    return TBStyle(font_name=name, font_path=path)


def save_default(st: TBStyle) -> None:
    try:
        p = _settings_file()
        d = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        d["textbox"] = asdict(st)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


# ---------------------------------------------------------------- จัดหน้าข้อความ / วาดหน้าตา
def _css(st: TBStyle, fp: Path) -> str:
    c = ",".join(str(round(v * 255)) for v in st.color)
    return (f"@font-face {{font-family: TB; src: url({fp.name});}} "
            f"* {{font-family: TB, sans-serif; font-size: {st.size}pt; color: rgb({c}); margin: 0; padding: 0; "
            f"line-height: {LINE_H};}} div {{white-space: pre-wrap;}}")


def _body(text: str) -> str:
    return "".join(f"<div>{html.escape(ln) or '&#160;'}</div>" for ln in text.split("\n"))


def inner(st: TBStyle) -> float:
    return st.bw + PAD


def fit_height(text: str, width: float, st: TBStyle) -> float:
    """ความสูงกล่อง (pt) ที่พอดีข้อความเมื่อกว้าง width."""
    fp = Path(st.usable_font())
    pad = inner(st)
    tw = max(10.0, width - 2 * pad)
    tmp = pymupdf.open(); tp = tmp.new_page(width=tw + 10, height=4000)
    spare, _ = tp.insert_htmlbox(pymupdf.Rect(0, 0, tw, 4000), _body(text or " "), css=_css(st, fp),
                                 archive=pymupdf.Archive(str(fp.parent)), scale_low=1)
    used = 4000 - spare if spare >= 0 else st.size * LINE_H
    return max(used, st.size * LINE_H) + 2 * pad + 1


def _appearance(doc, rect: pymupdf.Rect, text: str, st: TBStyle) -> int:
    """วาดกล่อง (พื้น + กรอบ + ข้อความ) เป็น Form XObject ในไฟล์ -> xref."""
    w, h = rect.width, rect.height
    fp = Path(st.usable_font())
    tmp = pymupdf.open(); tp = tmp.new_page(width=w, height=h)
    if st.fill is not None or st.bw > 0:
        tp.draw_rect(pymupdf.Rect(st.bw / 2, st.bw / 2, w - st.bw / 2, h - st.bw / 2),
                     color=st.border if st.bw > 0 else None, fill=st.fill, width=st.bw if st.bw > 0 else 0)
    pad = inner(st)
    if text:
        tp.insert_htmlbox(pymupdf.Rect(pad, pad, w - pad, h - pad + st.size), _body(text), css=_css(st, fp),
                          archive=pymupdf.Archive(str(fp.parent)), scale_low=1)
    res = tmp.xref_get_key(tp.xref, "Resources")
    memo: dict[int, int] = {}
    res_s = _remap(res[1], doc, tmp, memo) if res[0] in ("dict", "xref") else "<<>>"
    x = doc.get_new_xref()
    doc.update_object(x, f"<< /Type /XObject /Subtype /Form /BBox [0 0 {w:.3f} {h:.3f}] /Resources {res_s} >>")
    doc.update_stream(x, tp.read_contents())
    return x


_REF = re.compile(r"(\d+) 0 R\b")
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


def get_style(doc, xref: int) -> TBStyle | None:
    try:
        v = doc.xref_get_key(xref, TB_KEY)
        if v[0] == "string":
            return TBStyle.from_json(v[1])
    except Exception:
        pass
    return None


def add_textbox(page, rect: pymupdf.Rect, text: str, st: TBStyle, title: str | None = None, fit: bool = True):
    """สร้างกล่องข้อความคอมเมนต์. fit = ปรับความสูงให้พอดีข้อความ (ความกว้างคงตามที่ให้)."""
    doc = page.parent
    r = pymupdf.Rect(rect)
    if r.width < MIN_W:
        r.x1 = r.x0 + MIN_W
    if fit:
        r.y1 = r.y0 + fit_height(text, r.width, st)
    if r.y1 > page.rect.y1 - 2:   # ล้นขอบล่าง: เลื่อนขึ้น
        r = r + (0, page.rect.y1 - 2 - r.y1, 0, page.rect.y1 - 2 - r.y1)
    a = page.add_freetext_annot(r, text or " ", fontsize=st.size, text_color=st.color, fill_color=st.fill,
                                border_width=st.bw)
    a.set_info(content=text, title=title or os.environ.get("USERNAME", "PDFThai"), subject="กล่องข้อความ")
    a.update()
    xref = a.xref
    del a
    doc.xref_set_key(xref, TB_KEY, pymupdf.get_pdf_str(st.to_json()))
    doc.xref_set_key(xref, "CL", "null")     # ไม่มีเส้นชี้
    pr = r * ~page.transformation_matrix    # พิกัดในไฟล์ PDF (กรอบพอดีภาพที่วาด ไม่บวกความหนาเส้นเพิ่ม)
    doc.xref_set_key(xref, "Rect", f"[{pr.x0:.3f} {pr.y0:.3f} {pr.x1:.3f} {pr.y1:.3f}]")
    ap = _appearance(doc, r, text, st)
    doc.xref_set_key(xref, "AP", f"<</N {ap} 0 R>>")
    return next(x for x in page.annots() if x.xref == xref)


def restyle(page, xref: int, st: TBStyle | None = None, text: str | None = None, rect=None) -> int:
    """สร้างกล่องเดิมใหม่ด้วยรูปแบบ/ข้อความ/ตำแหน่งใหม่ (สิ่งที่ไม่ให้มาคงของเดิม). คืน xref ใหม่."""
    doc = page.parent
    a = next((x for x in page.annots() or [] if x.xref == xref), None)
    if a is None:
        raise ValueError("ไม่พบกล่องข้อความ")
    old = get_style(doc, xref) or TBStyle()
    st = st or old
    txt = a.info.get("content", "") if text is None else text
    title = a.info.get("title") or None
    r = pymupdf.Rect(rect) if rect is not None else pymupdf.Rect(a.rect)
    page.delete_annot(a)
    return add_textbox(page, r, txt, st, title=title).xref


def with_changes(st: TBStyle, **kw) -> TBStyle:
    return replace(st, **kw)
