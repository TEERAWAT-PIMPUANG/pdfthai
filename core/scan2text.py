"""แปลงตัวอักษรที่เป็นรูป (ไฟล์สแกน/แฟกซ์/สแกนแบบแยกชั้นตัวอักษร) ให้เป็นข้อความจริงที่แก้ได้.

ขั้นตอน: OCR เฉพาะรูปนั้น (Tesseract ไทย+อังกฤษ) -> ผู้ใช้ตรวจทานทีละบรรทัด ->
ลบพิกเซลตัวอักษรเดิมเฉพาะในกรอบคำ (ส่วนอื่นของรูป เช่น เส้นตาราง คงอยู่) -> วางข้อความจริงตำแหน่งเดิม
ขนาดคำนวณจากความกว้างจริงของคำ, สีจากหมึกเดิม, แยกช่วงที่เว้นห่าง (คอลัมน์) ให้ตรงตำแหน่งเดิม.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from . import ocrlang
from .ocr import _other_language, _run_tesseract_tsv, clean_thai
from .objects import ImgObj, delete_object, place_object, render_object
from .paths import app_dir

DPI = 300
_TH = "฀-๿"


@dataclass
class Segment:
    """ข้อความหนึ่งช่วงในบรรทัด (ช่วงที่ห่างกันมากถือเป็นคนละคอลัมน์)."""
    text: str
    rect: pymupdf.Rect          # กรอบในหน้า (pt)
    baseline: float             # y ของเส้นฐาน (pt)
    conf: float                 # ความมั่นใจต่ำสุดของคำในช่วง
    words: list = field(default_factory=list)   # กรอบคำ (พิกเซล) ไว้ลบพิกเซลเดิม
    bold: bool = False
    size: float = 0.0
    stroke: float = 0.0         # ความหนาเส้นตัวอักษร (พิกเซล) ไว้เดาตัวหนา
    band: tuple = (0, 0, 0, 0)  # แถบที่ลบพิกเซลเดิม (พิกเซล) — รวมวรรณยุกต์/สระบน-ล่างที่ OCR ไม่ได้ตีกรอบ


@dataclass
class ObjText:
    obj: ImgObj
    segments: list
    color: tuple
    crop: pymupdf.Pixmap        # ภาพพื้นขาว ไว้แสดงในหน้าตรวจทาน


def _stroke(pix: pymupdf.Pixmap, boxes) -> float:
    """ความหนาเส้นโดยประมาณ = ค่ากลางของความยาวช่วงหมึกตามแนวนอน."""
    n, s, stride, runs = pix.n, pix.samples, pix.stride, []
    for (x0, y0, x1, y1) in boxes[:30]:
        for y in range(max(0, y0), min(pix.height, y1), 2):
            run = 0
            for x in range(max(0, x0), min(pix.width, x1 + 1)):
                i = y * stride + x * n
                if x < x1 and s[i] + s[i + 1] + s[i + 2] < 420:
                    run += 1
                elif run:
                    runs.append(run); run = 0
    return statistics.median(runs) if runs else 0.0


def _join(ws, mh) -> str:
    """ต่อคำจาก Tesseract: ภาษาไทยได้มาทีละตัวอักษร -> ใส่ช่องว่างเฉพาะที่เว้นห่างจริง หรือเปลี่ยนภาษา."""
    import re
    th = re.compile(f"[{_TH}]")
    out = ws[0]["text"]
    for a, b in zip(ws, ws[1:]):
        ta, tb = bool(th.search(a["text"])), bool(th.search(b["text"]))
        gap = b["x"] - (a["x"] + a["w"])
        wide = [bool(re.match(f"[{ocrlang.NO_SPACE}]", c)) for c in (a["text"][-1], b["text"][0])]       # จีน/ญี่ปุ่นเขียนติดกัน
        if (gap > (0.8 if all(wide) else 0.25) * mh) if any(wide) else (not ta and not tb) or ta != tb or gap > 0.4 * mh:
            out += " "
        out += b["text"]
    from .thaifix import fix_thai
    return fix_thai(out.replace("ํ า", "ำ").replace("ํา", "ำ"))   # เติมวรรณยุกต์ที่ OCR ทำหล่น


def _ink_color(pix: pymupdf.Pixmap, boxes) -> tuple:
    n, s, stride = pix.n, pix.samples, pix.stride
    vals = []
    for (x0, y0, x1, y1) in boxes[:40]:
        for y in range(max(0, y0), min(pix.height, y1), 2):
            for x in range(max(0, x0), min(pix.width, x1), 2):
                i = y * stride + x * n
                if s[i] + s[i + 1] + s[i + 2] < 3 * 140:
                    vals.append((s[i], s[i + 1], s[i + 2]))
    if not vals:
        return (0, 0, 0)
    vals.sort(key=sum)
    dark = vals[: max(1, len(vals) // 2)]       # ครึ่งที่เข้มที่สุด = สีหมึกจริง (ขอบตัวอักษรจะจางกว่า)
    return tuple(statistics.median(v[k] for v in dark) / 255 for k in range(3))


def recognize(page: pymupdf.Page, obj: ImgObj, exe: str, tessdata: str, lang: str = ocrlang.AUTO) -> ObjText | None:
    """OCR รูปหนึ่งรูป. คืน None ถ้าไม่พบตัวอักษร."""
    return recognize_pix(render_pix(page, obj), obj, exe, tessdata, lang)


def render_pix(page: pymupdf.Page, obj: ImgObj) -> pymupdf.Pixmap:
    """ภาพรูปบนพื้นขาวที่จะส่งให้ OCR (ทำในเธรดหลัก — ใช้หน้าเอกสาร)."""
    white = render_object(page, obj, DPI, alpha=False)
    white.set_origin(0, 0)
    return white


def recognize_pix(white: pymupdf.Pixmap, obj: ImgObj, exe: str, tessdata: str, lang: str = ocrlang.AUTO) -> ObjText | None:
    """ส่วน OCR ที่ไม่แตะเอกสาร — รันในเธรดแยกได้ (หน้าจอไม่ค้าง แสดงความคืบหน้าได้)."""
    base, more, auto = ocrlang.plan(lang)
    read = lambda p, k: _run_tesseract_tsv(p, exe, tessdata, k, page_mode=False)
    words = read(white, base)
    for k in (k for k in more if k in ocrlang.have(tessdata)):
        words = _other_language(white, words, read, k, auto)
    words = [w for w in words if w["conf"] >= 10 and w["text"].strip()]
    if not words:
        return None
    k = 72 / DPI
    ox, oy = obj.rect.x0, obj.rect.y0
    lines: dict = {}
    for w in words:
        lines.setdefault(w["line"], []).append(w)
    segs = []
    for key in sorted(lines):
        ws = sorted(lines[key], key=lambda w: w["x"])
        hs = sorted(w["h"] for w in ws)
        mh = hs[len(hs) // 2]
        # แยกช่วง: ช่องว่างระหว่างคำกว้างกว่า ~1.2 เท่าความสูงตัวอักษร = คนละคอลัมน์
        groups, cur = [], [ws[0]]
        for a, b in zip(ws, ws[1:]):
            if b["x"] - (a["x"] + a["w"]) > 1.2 * mh:
                groups.append(cur); cur = [b]
            else:
                cur.append(b)
        groups.append(cur)
        for g in groups:
            text = _join(g, mh)
            x0 = min(w["x"] for w in g); y0 = min(w["y"] for w in g)
            x1 = max(w["x"] + w["w"] for w in g); y1 = max(w["y"] + w["h"] for w in g)
            tall = [w for w in g if w["h"] >= 0.6 * mh] or g
            base_px = min(w["y"] + w["h"] for w in tall)     # คำที่ไม่มีหางล่าง = เส้นฐาน
            segs.append(Segment(text=text, rect=pymupdf.Rect(ox + x0 * k, oy + y0 * k, ox + x1 * k, oy + y1 * k),
                                baseline=oy + base_px * k, conf=min(w["conf"] for w in g),
                                words=[(w["x"], w["y"], w["x"] + w["w"], w["y"] + w["h"]) for w in g],
                                band=(x0 - 3, int(y0 - 0.45 * mh), x1 + 3, int(y1 + 0.25 * mh)),
                                stroke=_stroke(white, [(w["x"], w["y"], w["x"] + w["w"], w["y"] + w["h"]) for w in g])))
    color = _ink_color(white, [b for sg in segs for b in sg.words])
    # ตัวหนา: เส้นหนากว่า ~10.5% ของขนาดตัวอักษร (ธรรมดา ~8%, หนา ~13%)
    sar = pymupdf.Font(fontfile=str(app_dir() / "fonts" / "Sarabun-Regular.ttf"))
    _fit_sizes(segs, sar, sar, snap=False)
    for sg in segs:
        sg.bold = sg.stroke / max(sg.size * DPI / 72, 1) > 0.105
    return ObjText(obj=obj, segments=segs, color=color, crop=white)


# ------------------------------------------------------------------ ฟอนต์
FONT_PREF = ["Tahoma", "Leelawadee UI", "Microsoft Sans Serif", "Arial", "TH Sarabun New", "Angsana New",
             "Cordia New", "Browallia New"]


def font_choices() -> list[tuple[str, str, str]]:
    """[(ชื่อ, ไฟล์ตัวธรรมดา, ไฟล์ตัวหนา)] ฟอนต์ในเครื่องที่น่าจะใช้กับเอกสาร + Sarabun ในตัวโปรแกรม."""
    from .i18n import tr
    out = [(tr("Sarabun (ในโปรแกรม)"), str(app_dir() / "fonts" / "Sarabun-Regular.ttf"),
            str(app_dir() / "fonts" / "Sarabun-Bold.ttf"))]
    try:
        from . import fontdb
        fam: dict = {}
        for path, ent in fontdb.database().items():
            if ent.get("italic"):
                continue
            name = ent["name"]
            base = name.replace(" Bold", "").replace(" Regular", "").strip()
            d = fam.setdefault(base, {})
            d.setdefault("b" if ent.get("bold") or name.endswith("Bold") else "r", path)      # ของในเครื่องมาก่อนของที่มากับโปรแกรม
        pref = [f for f in FONT_PREF if f in fam] + sorted(f for f in fam if f not in FONT_PREF)
        for f in pref:
            d = fam[f]
            if "r" in d:
                out.append((f, d["r"], d.get("b", d["r"])))
    except Exception:
        pass
    # ค่าเริ่มต้น: Tahoma ถ้ามี (ฟอนต์ใบแจ้งหนี้/ใบกำกับภาษีที่พบบ่อย) ไม่งั้น Sarabun
    out.sort(key=lambda t: 0 if t[0] == "Tahoma" else 1)
    return out


def _fit_sizes(segs, font: pymupdf.Font, font_b: pymupdf.Font, snap: bool = True):
    """ขนาดตัวอักษรจากความกว้างจริง (คุมด้วยความสูง) แล้วปัดให้บรรทัดที่ใกล้กันใช้ขนาดเดียวกัน."""
    for sg in segs:
        f = font_b if sg.bold else font
        natural = f.text_length(sg.text, fontsize=1) or 1
        by_w = sg.rect.width / natural
        by_h = sg.rect.height * 0.80
        sg.size = min(max(by_w, by_h * 0.6), by_h * 1.4)
    if not snap:
        return
    sizes = sorted(sg.size for sg in segs)
    clusters = []
    for v in sizes:
        if clusters and v <= clusters[-1][0] * 1.10:
            clusters[-1].append(v)
        else:
            clusters.append([v])
    for sg in segs:
        c = next(c for c in clusters if c[0] <= sg.size <= c[-1])
        sg.size = round(statistics.median(c) * 2) / 2


def apply(page: pymupdf.Page, ot: ObjText, texts: list[str], font_reg: str, font_bold: str,
          bold: bool | None = None):
    """ลบพิกเซลตัวอักษรเดิมในกรอบคำ แล้ววางข้อความจริง. texts = ข้อความที่ผู้ใช้ตรวจแล้ว (ตามลำดับ segments).
    คืน (หน้าที่โหลดใหม่, จำนวนช่วงที่วาง)."""
    from .textedit import _baseline_offset, _insert_lines
    segs = ot.segments
    for sg, t in zip(segs, texts):
        sg.text = t.strip()
        if bold is not None:
            sg.bold = bold
    fr, fb = Path(font_reg).read_bytes(), Path(font_bold).read_bytes()
    _fit_sizes([s for s in segs if s.text], pymupdf.Font(fontbuffer=fr), pymupdf.Font(fontbuffer=fb))
    # 1) ลบพิกเซลตัวอักษรเดิม (เฉพาะกรอบคำ ขยาย 2px) — ส่วนอื่นของรูปคงไว้
    pix = render_object(page, ot.obj, DPI, alpha=True)
    pix.set_origin(0, 0)   # ภาพที่ตัดจากหน้ามีจุดเริ่มเป็นพิกัดหน้า — set_rect ใช้พิกัดนี้
    for sg in segs:
        x0, y0, x1, y1 = sg.band
        pix.set_rect(pymupdf.IRect(max(0, x0), max(0, y0), min(pix.width, x1), min(pix.height, y1)), (0,) * pix.n)
    left = _ink_ratio_alpha(pix)
    if left < 0.0005:
        page = delete_object(page, ot.obj) or page
    else:
        page, _ = place_object(page, ot.obj, ot.obj.rect, stream=pix.tobytes("png"))
    # 2) วางข้อความจริง
    n = 0
    for sg in segs:
        if not sg.text:
            continue
        fbytes = fb if sg.bold else fr
        ext = Path(font_bold if sg.bold else font_reg).suffix.lstrip(".").lower() or "ttf"
        lh = sg.size * 1.25
        base, ox = _baseline_offset(fbytes, ext, sg.size, ot.color, lh)
        f = pymupdf.Font(fontbuffer=fbytes)
        w = f.text_length(sg.text, fontsize=sg.size)
        top = sg.baseline - base
        rect = pymupdf.Rect(sg.rect.x0 - ox, top, max(sg.rect.x0 - ox + w * 1.3 + 20, sg.rect.x1 + 20),
                            top + lh * 2 + sg.size * 2)
        _insert_lines(page, rect, [sg.text], fbytes, ext, sg.size, ot.color, lh)
        n += 1
    return page, n


def _ink_ratio_alpha(pix: pymupdf.Pixmap) -> float:
    """สัดส่วนพิกเซลที่ยังทึบ (มีหมึก) ในภาพที่มีความโปร่งใส."""
    if not pix.alpha:
        return 1.0
    s, n = pix.samples, pix.n
    tot = pix.width * pix.height
    step = 3
    cnt = sum(1 for i in range(n - 1, len(s), n * step) if s[i] > 40 and sum(s[i - n + 1:i]) < 3 * 200)
    return cnt / max(1, tot / step)
