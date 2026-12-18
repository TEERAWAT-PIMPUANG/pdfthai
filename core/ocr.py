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
    subprocess.run(
        [exe, str(img), str(base), "-l", language,
         *(["--psm", "4", "-c", "thresholding_method=2"] if page_mode else ["--psm", "3"]), "tsv"],
        env=env, check=True, capture_output=True, creationflags=flags,
    )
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
