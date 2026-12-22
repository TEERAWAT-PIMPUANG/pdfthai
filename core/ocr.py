"""OCR ภาษาไทย.

เครื่องยนต์ที่ใช้ (เลือกอัตโนมัติ):
  1. tesseract.exe แบบ portable (โฟลเดอร์ ./tesseract) — แม่นกว่า, เก็บวรรณยุกต์ได้ดีกว่า
  2. Tesseract ที่ฝังใน MuPDF — สำรอง ไม่ต้องมี exe แต่ข้อความที่ได้แตกบรรทัด/วรรณยุกต์หลุดมากกว่า
ทั้งคู่ใช้โมเดลในโฟลเดอร์ ./tessdata (tha.traineddata, eng.traineddata)
ผลลัพธ์: PDF ที่มีชั้นข้อความล่องหนทับภาพ (ค้นหา/คัดลอกได้) + ข้อความดิบ
"""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Callable

import pymupdf

from .paths import app_dir

_FONT = app_dir() / "fonts" / "Sarabun-Regular.ttf"
_TH = "฀-๿"
_SPACE_BETWEEN_THAI = re.compile(rf"(?<=[{_TH}]) (?=[{_TH}])")


def clean_thai(text: str) -> str:
    text = text.replace("ํา", "ำ")  # ํ + า -> ำ (สระอำที่ถูกแยก)
    text = text.replace("ํ า", "ำ")
    return _SPACE_BETWEEN_THAI.sub("", text)


def page_needs_ocr(page: pymupdf.Page, min_chars: int = 20) -> bool:
    """หน้าที่มีข้อความจริงอยู่แล้วไม่ต้อง OCR (กันข้อความซ้อน)."""
    return len(page.get_text("text").strip()) < min_chars


_running = threading.local()


class OcrJob:
    """ให้หยุด Tesseract ที่กำลังอ่านอยู่ในเธรดนั้นได้ทันที (กดยกเลิก / ปิดโปรแกรม) ไม่ต้องรอจบหน้า."""
    def __init__(self):
        self.proc, self.stopped = None, False

    def begin(self):          # เรียกในเธรดที่จะอ่าน
        _running.job = self

    def stop(self):
        self.stopped = True
        p = self.proc
        if p is not None and p.poll() is None:
            p.kill()


def _run_tesseract_tsv(pix, exe, tessdata, language, workdir, page_mode: bool = True) -> list[dict]:
    """คืนรายการคำ: text, conf, bbox (พิกัดพิกเซล), key บรรทัด."""
    img = Path(workdir) / "p.png"
    base = Path(workdir) / "out"
    pix.save(str(img))
    env = dict(os.environ, TESSDATA_PREFIX=tessdata)
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    # psm 4 (คอลัมน์เดียว ขนาดอักษรต่างกันได้) + Sauvola (ปรับเกณฑ์ขาวดำทีละบริเวณ): วัดกับชุดทดสอบไทย
    # ข้อผิดพลาดลดจาก 5.4% -> 3.3% และไม่ทำให้ฟอร์ม 2 คอลัมน์แย่ลง (psm 6 พังกับฟอร์ม)
    # รูปเล็กที่ตัดมาทีละรูป (scan2text) ใช้ค่าเดิม: ค่าใหม่อ่าน 'W/H' ในรูปเล็กผิด
    job = getattr(_running, "job", None)
    if job is not None and job.stopped:
        raise RuntimeError("หยุดอ่านแล้ว")
    args = (
        [exe, str(img), str(base), "-l", language,
         *(["--psm", "4", "-c", "thresholding_method=2"] if page_mode else ["--psm", "3"]), "tsv"])
    with subprocess.Popen(args, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags) as p:
        if job is not None:
            job.proc = p
            if job.stopped:
                p.kill()
        so, se = p.communicate()
    if p.returncode:
        raise subprocess.CalledProcessError(p.returncode, args, so, se)
    words = []
    for row in base.with_suffix(".tsv").read_text("utf-8").splitlines()[1:]:
        c = row.split("\t")
        if len(c) < 12 or c[0] != "5" or not c[11].strip():
            continue
        words.append({
            "line": (int(c[2]), int(c[3]), int(c[4])),
            "x": int(c[6]), "y": int(c[7]), "w": int(c[8]), "h": int(c[9]),
            "conf": float(c[10]), "text": c[11].strip(),
        })
    return words


def _is_mark_noise(text: str) -> bool:
    """บรรทัดขยะที่เกิดจาก Tesseract อ่านวรรณยุกต์ลอยเป็นอักษรอังกฤษ เช่น 'id pg a'."""
    if re.search(rf"[{_TH}0-9]", text):
        return False
    letters = re.sub(r"[^A-Za-z]", "", text)
    return len(letters) <= 6 and all(len(t) <= 3 for t in text.split())


REVIEW_CONF = 70     # คำที่ Tesseract มั่นใจต่ำกว่านี้ = ขึ้นป้าย [ตรวจ]


def _review_boxes(ws: list[dict]) -> list[tuple]:
    """คำที่ควรตรวจ: คำไทยที่ Tesseract มั่นใจ < 70% (วรรณยุกต์หลุดบ่อย) หรือคำใดๆ < 40%;
    คำที่ติดกันรวมเป็นกรอบเดียว (ป้ายเดียว ไม่รกหน้า)."""
    out = []
    for w in ws:
        th = bool(re.search(rf"[{_TH}]", w["text"]))
        if w["conf"] < (REVIEW_CONF if th else 40):
            b = (w["x"], w["y"], w["x"] + w["w"], w["y"] + w["h"])
            if out and b[0] - out[-1][2] < 1.5 * w["h"]:
                a = out[-1]
                out[-1] = (a[0], min(a[1], b[1]), b[2], max(a[3], b[3]))
            else:
                out.append(b)
    return out


def join_words(ws: list[dict], h: float) -> str:
    """ต่อคำ: ระหว่างคำไทยเว้นวรรคเฉพาะที่ช่องว่างกว้างจริง (Tesseract ตัดคำไทยเป็นท่อนๆ เอง)."""
    t = ws[0]["text"]
    for a, b in zip(ws, ws[1:]):
        thai = re.match(rf"[{_TH}]", a["text"][-1]) and re.match(rf"[{_TH}]", b["text"][0])
        t += (" " if b["x"] - (a["x"] + a["w"]) > 0.55 * h else "") if thai else " "
        t += b["text"]
    return t.replace("ํา", "ำ")


def _group_lines(words: list[dict], min_conf: float) -> list[dict]:
    from .thaifix import fix_thai
    lines: dict = {}
    for w in words:
        if w["conf"] < min_conf:
            continue
        lines.setdefault(w["line"], []).append(w)
    out = []
    for key in sorted(lines):
        ws = sorted(lines[key], key=lambda w: w["x"])
        # Tesseract มักรวม "ป้ายชื่อ ......... ตัวเลข" ที่ห่างกันมากเป็นบรรทัดเดียว: ตัดเป็นช่องแยก
        # (ไม่งั้นแก้/ย้ายข้อความแล้วตัวอักษรถูกยืดคร่อมช่องว่าง และตำแหน่งตัวอักษรเพี้ยน)
        h = sorted(w["h"] for w in ws)[len(ws) // 2]
        parts, cur = [], [ws[0]]
        for w in ws[1:]:
            prev = cur[-1]
            if w["x"] - (prev["x"] + prev["w"]) > 2.0 * h:
                parts.append(cur); cur = []
            cur.append(w)
        parts.append(cur)
        for ws in parts:
            raw = join_words(ws, h)
            if _is_mark_noise(raw):
                continue
            text = fix_thai(raw)          # เติมวรรณยุกต์/สระที่ OCR ทำหล่น (เทียบพจนานุกรม)
            x0 = min(w["x"] for w in ws); y0 = min(w["y"] for w in ws)
            x1 = max(w["x"] + w["w"] for w in ws); y1 = max(w["y"] + w["h"] for w in ws)
            review = _review_boxes(ws)
            out.append({"text": text, "bbox": (x0, y0, x1, y1), "block": key[0],
                        "fixed": text != raw, "review": review})
    return out


def _add_invisible_text(page: pymupdf.Page, lines: list[dict], scale: float) -> None:
    """วางข้อความล่องหน (render_mode=3) ทับตำแหน่งบรรทัด — ภาพเดิมไม่ถูกแตะ."""
    if not lines:
        return
    page.insert_font(fontname="ocrth", fontfile=str(_FONT))
    font = pymupdf.Font(fontfile=str(_FONT))
    for ln in lines:
        x0, y0, x1, y1 = (v * scale for v in ln["bbox"])
        size = max((y1 - y0) * 0.8, 4)
        natural = font.text_length(ln["text"], fontsize=size) or 1
        sx = (x1 - x0) / natural
        origin = pymupdf.Point(x0, y1 - (y1 - y0) * 0.2)
        page.insert_text(origin, ln["text"], fontname="ocrth", fontsize=size,
                         render_mode=3, morph=(origin, pymupdf.Matrix(sx, 1)))


def is_scanned_page(page: pymupdf.Page) -> bool:
    """หน้าสแกน = มีรูปแต่ไม่มีข้อความ (ต้อง OCR ก่อนจึงจะแก้ข้อความได้)."""
    try:
        return page_needs_ocr(page) and bool(page.get_images())
    except Exception:
        return False


def page_scan_png(page: pymupdf.Page, dpi: int = 300) -> bytes:
    """ภาพหน้าสำหรับ OCR (ทำในเธรดหลัก — เอกสาร MuPDF ใช้ข้ามเธรดไม่ได้)."""
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False, annots=False)
    pix.set_dpi(dpi, dpi)
    return pix.tobytes("png")


def ocr_png_lines(png: bytes, tessdata: str, exe: str, language: str = "tha+eng",
                  min_conf: float = 30.0) -> list[dict]:
    """OCR ภาพหน้าเดียว -> บรรทัด (พิกัดพิกเซล) — ทำในเธรดแยกได้."""
    pix = pymupdf.Pixmap(png)
    with tempfile.TemporaryDirectory() as tmp:
        words = _run_tesseract_tsv(pix, exe, tessdata, language, tmp)
    return _group_lines(words, min_conf)


def add_ocr_layer(page: pymupdf.Page, lines: list[dict], dpi: int = 300) -> int:
    """วางข้อความ OCR ล่องหนลงหน้าเดิม (ภาพไม่ถูกแตะ). คืนจำนวนบรรทัด."""
    _add_invisible_text(page, lines, 72 / dpi)
    return len(lines)


def remove_ocr_text(page: pymupdf.Page, rects) -> int:
    """ลบข้อความล่องหนของ OCR ที่อยู่ในกรอบรูปที่กำลังแปลงเป็นข้อความจริง (ไม่ให้ข้อความซ้อน 2 ชุด).
    บรรทัด OCR หนึ่งอาจคร่อมหลายรูป: ลบเมื่อตัวอักษร >= ครึ่งหนึ่งอยู่ในกรอบรูปใดรูปหนึ่ง."""
    rects, n = [pymupdf.Rect(r) for r in rects], 0
    for sp in page.get_texttrace():
        if sp.get("type") != 3:
            continue
        cs = [pymupdf.Rect(c[3]) for c in sp["chars"]]
        inside = sum(any(r.contains((c.tl + c.br) / 2) for r in rects) for c in cs)
        if cs and inside * 2 >= len(cs):
            page.add_redact_annot(pymupdf.Rect(sp["bbox"]), fill=False); n += 1
    if n:
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                              graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
    return n


# ---------------------------------------------------------------- หน้าผสม: มีข้อความจริง + รูปที่มีตัวหนังสือ (หัวจดหมาย ฯลฯ)
MIN_IMG_W, MIN_IMG_H = 50.0, 8.0     # pt — เล็กกว่านี้คือไอคอน/เศษรูป
GOOD_CONF, GOOD_SHARE = 60, 0.75     # รูปต้องอ่านชัด >= 75% ของตัวอักษร (วัดจริง: หัวจดหมาย ~95%, ตรายาง 35-70%, ลายเซ็น 0)


def _hidden_chars(page) -> list[pymupdf.Point]:
    return [(pymupdf.Rect(c[3]).tl + pymupdf.Rect(c[3]).br) / 2
            for sp in page.get_texttrace() if sp.get("type") == 3 for c in sp["chars"]]


def image_ocr_targets(page: pymupdf.Page) -> list:
    """รูปในหน้าผสมที่ควรลองอ่าน: ใหญ่พอมีตัวหนังสือ และยังไม่มีข้อความ OCR ทับอยู่ (รวมรูปพื้นหลังเต็มหน้า)."""
    from .objects import ImgObj, image_objects
    if page.rotation:
        return []
    pr = page.rect
    objs = list(image_objects(page))
    for info in page.get_image_info(xrefs=True):     # รูปใหญ่ (สแกนทั้งหน้าที่มีข้อความจริงเพิ่มทีหลัง): image_objects ไม่นับ
        r = pymupdf.Rect(info["bbox"])
        if r.width * r.height > pr.width * pr.height * 0.6 and not (r & pr).is_empty:
            objs.append(ImgObj(r, [pymupdf.Rect(r)], info.get("xref") or 0))
    objs = [o for o in objs if (o.rect & pr).width >= MIN_IMG_W and (o.rect & pr).height >= MIN_IMG_H]
    if not objs:
        return []
    hid = _hidden_chars(page)
    return [o for o in objs if sum(o.rect.contains(c) for c in hid) < 3]


def _script_soup(text: str) -> bool:
    """โลโก้ที่ OCR อ่านมั่ว เช่น 'ISเม บ๕2เมบ': ชิ้นสั้นล้วน แต่ปนอักษร >= 3 ชนิด."""
    if any(len(t) >= 6 for t in text.split()) or len(text) > 16:
        return False
    kinds = [r"[ก-ฮะ-์]", r"[A-Za-z]", r"[0-9]", r"[๐-๙]"]
    return sum(bool(re.search(k, text)) for k in kinds) >= 3


def readable_image(words: list[dict]) -> bool:
    """True = รูปนี้เป็นตัวหนังสือที่อ่านได้ชัด. ลายเซ็น/ตรายาง/รูปถ่าย/โลโก้คำเดียว = False (คงเป็นรูป ลากย้ายได้ตามเดิม)."""
    size = lambda w: len(re.sub(r"[^\w]", "", w["text"]))
    total = sum(size(w) for w in words)
    good = [w for w in words if w["conf"] >= GOOD_CONF and size(w)]
    n = sum(size(w) for w in good)
    return n >= 8 and len(good) >= 2 and n >= GOOD_SHARE * total


def ocr_image_lines(pix: pymupdf.Pixmap, rect: pymupdf.Rect, tessdata: str, exe: str, language: str = "tha+eng",
                    min_conf: float = 30.0, dpi: int = 300) -> list[dict]:
    """OCR รูปเดียวในหน้าผสม -> บรรทัดในพิกัดของหน้า (พิกเซลที่ dpi) เหมือน ocr_png_lines. ไม่แตะเอกสาร — ใช้ในเธรดแยกได้."""
    with tempfile.TemporaryDirectory() as tmp:
        words = _run_tesseract_tsv(pix, exe, tessdata, language, tmp)
    if not readable_image(words):
        return []
    dx, dy = rect.x0 * dpi / 72, rect.y0 * dpi / 72
    out = []
    for ln in _group_lines(words, min_conf):
        if _script_soup(ln["text"]):
            continue
        mv = lambda b: (b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy)
        out.append({**ln, "bbox": mv(ln["bbox"]), "review": [mv(b) for b in ln["review"]]})
    return out


def lines_clear_of_text(page: pymupdf.Page, lines: list[dict], dpi: int = 300) -> list[dict]:
    """ตัดบรรทัด OCR ที่ทับข้อความจริงบนหน้าออก (ข้อความซ้อน 2 ชุด = คลิกแก้ผิดตัว)."""
    k = 72 / dpi
    words = [pymupdf.Rect(w[:4]) for w in page.get_text("words")]
    out = []
    for ln in lines:
        r = pymupdf.Rect(ln["bbox"]) * k
        r = pymupdf.Rect(r.x0, r.y0 + r.height * 0.25, r.x1, r.y1 - r.height * 0.25)
        hit = sum((w & r).width for w in words if w.intersects(r))
        if hit < 0.2 * r.width:
            out.append(ln)
    return out


def move_image_ocr(page: pymupdf.Page, src: pymupdf.Rect, dst: pymupdf.Rect | None) -> int:
    """รูปที่มีข้อความ OCR ถูกย้าย/ย่อ/ขยาย: ข้อความล่องหนตามไปด้วย. dst=None = รูปถูกลบ/แทนที่ ลบข้อความทิ้ง.
    ไม่แตะข้อความของภาพสแกนใหญ่ที่อยู่ใต้รูปนี้ (เช่น ลายเซ็นที่วางบนหน้าสแกน). คืนจำนวนบรรทัด."""
    src, area = pymupdf.Rect(src), abs(pymupdf.Rect(src))
    under = [r for r in (pymupdf.Rect(i["bbox"]) for i in page.get_image_info()) if abs(r) > area * 1.05]
    mine = []
    for sp in page.get_texttrace():
        if sp.get("type") != 3 or not sp["chars"]:
            continue
        b = pymupdf.Rect(sp["bbox"])
        c = (b.tl + b.br) / 2
        if src.contains(c) and not any(r.contains(c) for r in under):
            y = sp["chars"][0][2][1]                        # เส้นฐาน
            h = b.height / 0.8                              # กลับสูตรของ _add_invisible_text (size รวมการยืดแนวนอน ใช้ไม่ได้)
            mine.append(({"text": "".join(chr(ch[0]) for ch in sp["chars"]),
                          "bbox": (b.x0, y - h * 0.8, b.x1, y + h * 0.2)}, b))
    if not mine:
        return 0
    for _, b in mine:
        page.add_redact_annot(pymupdf.Rect(b.x0, b.y0 + b.height * 0.35, b.x1, b.y1 - b.height * 0.35), fill=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
    if dst is not None and src.width > 0 and src.height > 0:
        fx, fy = dst.width / src.width, dst.height / src.height
        at = lambda x, y: (dst.x0 + (x - src.x0) * fx, dst.y0 + (y - src.y0) * fy)
        _add_invisible_text(page, [{"text": ln["text"], "bbox": at(*ln["bbox"][:2]) + at(*ln["bbox"][2:])}
                                   for ln, _ in mine], 1.0)
    return len(mine)


def _ocr_page_builtin(pix, tessdata, language) -> tuple[bytes, str]:
    data = pix.pdfocr_tobytes(language=language, tessdata=tessdata)
    return data, pymupdf.open("pdf", data)[0].get_text("text")


def ocr_document(
    doc: pymupdf.Document,
    tessdata: str,
    exe: str | None = None,
    language: str = "tha+eng",
    dpi: int = 300,
    force: bool = False,
    min_conf: float = 30.0,
    progress: Callable[[int, int, str], bool] | None = None,
) -> tuple[pymupdf.Document, str, list[str]]:
    """คืนค่า (เอกสารใหม่ที่ค้นหาได้, ข้อความทั้งหมด, log). progress คืน False เพื่อยกเลิก."""
    out = pymupdf.open()
    texts: list[str] = []
    log: list[str] = [f"เครื่องยนต์ OCR: {'tesseract (portable)' if exe else 'ฝังใน MuPDF (สำรอง)'}"]
    total = doc.page_count
    with tempfile.TemporaryDirectory() as tmp:
        for i, page in enumerate(doc):
            if progress and progress(i, total, f"หน้า {i + 1}/{total}") is False:
                log.append("ยกเลิกโดยผู้ใช้")
                break
            if not force and not page_needs_ocr(page):
                out.insert_pdf(doc, from_page=i, to_page=i)
                texts.append(page.get_text("text"))
                got = []
                if exe:      # หน้าผสม: อ่านเฉพาะรูปที่มีตัวหนังสือ (หัวจดหมาย ฯลฯ)
                    from .objects import render_object
                    try:
                        for ob in image_ocr_targets(page):
                            pix = render_object(page, ob, dpi, alpha=False); pix.set_origin(0, 0)
                            if not pix.is_unicolor:
                                got += ocr_image_lines(pix, ob.rect, tessdata, exe, language, min_conf, dpi)
                        got = lines_clear_of_text(page, got, dpi)
                        _add_invisible_text(out[-1], got, 72 / dpi)
                    except Exception as e:
                        got = []
                        log.append(f"หน้า {i + 1}: อ่านรูปในหน้าไม่สำเร็จ ({e})")
                if got:
                    texts[-1] += "\n" + "\n".join(ln["text"] for ln in got)
                    log.append(f"หน้า {i + 1}: มีข้อความอยู่แล้ว — อ่านเพิ่มจากรูป {len(got)} บรรทัด")
                else:
                    log.append(f"หน้า {i + 1}: มีข้อความอยู่แล้ว — ข้าม")
                continue
            pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False)
            pix.set_dpi(dpi, dpi)
            try:
                if exe:
                    words = _run_tesseract_tsv(pix, exe, tessdata, language, tmp)
                    lines = _group_lines(words, min_conf)
                    out.insert_pdf(doc, from_page=i, to_page=i)  # คงหน้าเดิม (คุณภาพเดิม)
                    _add_invisible_text(out[-1], lines, 72 / dpi)
                    page_text, prev = [], None
                    for ln in lines:
                        if prev is not None and ln["block"] != prev:
                            page_text.append("")
                        page_text.append(ln["text"]); prev = ln["block"]
                    raw = "\n".join(page_text)
                else:
                    data, raw = _ocr_page_builtin(pix, tessdata, language)
                    out.insert_pdf(pymupdf.open("pdf", data))
                    raw = clean_thai(raw)
            except Exception as e:
                out.insert_pdf(doc, from_page=i, to_page=i)
                texts.append("")
                log.append(f"หน้า {i + 1}: OCR ล้มเหลว ({e}) — คงหน้าเดิมไว้")
                continue
            texts.append(raw)
            log.append(f"หน้า {i + 1}: OCR แล้ว ({len(raw.strip())} ตัวอักษร)")
    if progress:
        progress(total, total, "เสร็จ")
    sep = "\n\n" + "=" * 20 + " หน้าถัดไป " + "=" * 20 + "\n\n"
    return out, sep.join(texts), log
