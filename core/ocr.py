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
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import pymupdf

from .pagetree import content_only, erase_rects, insert_pages
from .paths import app_dir
from .upright import seen, upright

_FONT = app_dir() / "fonts" / "Sarabun-Regular.ttf"
_TH = "฀-๿"
_SPACE_BETWEEN_THAI = re.compile(rf"(?<=[{_TH}]) (?=[{_TH}])")


def clean_thai(text: str) -> str:
    text = text.replace("ํา", "ำ")  # ํ + า -> ำ (สระอำที่ถูกแยก)
    text = text.replace("ํ า", "ำ")
    return _SPACE_BETWEEN_THAI.sub("", text)


def page_needs_ocr(page: pymupdf.Page, min_chars: int = 20) -> bool:
    """หน้าที่มีข้อความจริงอยู่แล้วไม่ต้อง OCR (กันข้อความซ้อน). ข้อความในกล่องคอมเมนต์/ช่องฟอร์มไม่นับ: ตัวหน้ายังเป็นภาพอยู่."""
    with content_only(page):
        return len(page.get_text("text").strip()) < min_chars


_running = threading.local()


class OcrJob:
    """ให้หยุด Tesseract ที่กำลังอ่านอยู่ในเธรดนั้นได้ทันที (กดยกเลิก / ปิดโปรแกรม) ไม่ต้องรอจบหน้า."""
    def __init__(self):
        self.procs, self.stopped = set(), False

    def begin(self):          # เรียกในเธรดที่จะอ่าน
        _running.job = self

    def stop(self):
        self.stopped = True
        for p in list(self.procs):
            if p.poll() is None:
                p.kill()


def _run_tesseract_tsv(pix, exe, tessdata, language, workdir, page_mode: bool = True, threads: int = 0) -> list[dict]:
    """คืนรายการคำ: text, conf, bbox (พิกัดพิกเซล), key บรรทัด. pix = Pixmap หรือ bytes ของ PNG.
    threads > 0 = รันหลายตัวพร้อมกัน: จำกัดคอร์ต่อตัว (ไม่งั้นแย่งกันจนช้าลงหลายเท่า) และลดความสำคัญ เครื่องไม่หน่วง."""
    img = Path(workdir) / "p.png"
    base = Path(workdir) / "out"
    img.write_bytes(pix) if isinstance(pix, bytes) else pix.save(str(img))
    env = dict(os.environ, TESSDATA_PREFIX=tessdata)
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    if threads:
        env["OMP_THREAD_LIMIT"] = str(threads)
        if os.name == "nt":
            flags |= subprocess.BELOW_NORMAL_PRIORITY_CLASS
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
            job.procs.add(p)
            if job.stopped:
                p.kill()
        so, se = p.communicate()
        if job is not None:
            job.procs.discard(p)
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
    rects, gone = [pymupdf.Rect(r) for r in rects], []
    for sp in page.get_texttrace():
        if sp.get("type") != 3:
            continue
        cs = [pymupdf.Rect(c[3]) for c in sp["chars"]]
        inside = sum(any(r.contains((c.tl + c.br) / 2) for r in rects) for c in cs)
        if cs and inside * 2 >= len(cs):
            gone.append(sp["bbox"])
    erase_rects(page, gone, images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
    return len(gone)


# ---------------------------------------------------------------- หน้าผสม: มีข้อความจริง + รูปที่มีตัวหนังสือ (หัวจดหมาย ฯลฯ)
MIN_IMG_W, MIN_IMG_H = 50.0, 8.0     # pt — เล็กกว่านี้คือไอคอน/เศษรูป
GOOD_CONF, GOOD_SHARE = 60, 0.75     # รูปต้องอ่านชัด >= 75% ของตัวอักษร (วัดจริง: หัวจดหมาย ~95%, ตรายาง 35-70%, ลายเซ็น 0)


def _hidden_chars(page) -> list[pymupdf.Point]:
    return [(pymupdf.Rect(c[3]).tl + pymupdf.Rect(c[3]).br) / 2
            for sp in page.get_texttrace() if sp.get("type") == 3 for c in sp["chars"]]


def image_ocr_targets(page: pymupdf.Page) -> list:
    """รูปในหน้าผสมที่ควรลองอ่าน: ใหญ่พอมีตัวหนังสือ และยังไม่มีข้อความ OCR ทับอยู่ (รวมรูปพื้นหลังเต็มหน้า)."""
    page = seen(page)
    with content_only(page):
        return _image_ocr_targets(page)


def _image_ocr_targets(page: pymupdf.Page) -> list:
    from .objects import ImgObj, image_objects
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
    return _image_lines(words, rect, min_conf, dpi)


def _image_lines(words: list[dict], rect: pymupdf.Rect, min_conf: float, dpi: int) -> list[dict]:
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
    with content_only(page):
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
    with content_only(page):
        under = [r for r in (pymupdf.Rect(i["bbox"]) for i in page.get_image_info()) if abs(r) > area * 1.05]
        trace = page.get_texttrace()
    mine = []
    for sp in trace:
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
    erase_rects(page, [(b.x0, b.y0 + b.height * 0.35, b.x1, b.y1 - b.height * 0.35) for _, b in mine],
                images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
    if dst is not None and src.width > 0 and src.height > 0:
        fx, fy = dst.width / src.width, dst.height / src.height
        at = lambda x, y: (dst.x0 + (x - src.x0) * fx, dst.y0 + (y - src.y0) * fy)
        _add_invisible_text(page, [{"text": ln["text"], "bbox": at(*ln["bbox"][:2]) + at(*ln["bbox"][2:])}
                                   for ln, _ in mine], 1.0)
    return len(mine)


def _ocr_page_builtin(pix, tessdata, language) -> tuple[bytes, str]:
    data = pix.pdfocr_tobytes(language=language, tessdata=tessdata)
    return data, pymupdf.open("pdf", data)[0].get_text("text")


@dataclass
class PageRead:
    """ผลอ่าน 1 หน้า (ยังไม่วางลงเอกสาร)."""
    page: int
    kind: str                 # "scan" ทั้งหน้า / "images" เฉพาะรูปในหน้าที่มีข้อความ / "skip" ไม่ต้องอ่าน / "error"
    lines: list = field(default_factory=list)
    error: str = ""


def ocr_workers(tasks: int) -> tuple[int, int]:
    """(จำนวน Tesseract ที่รันพร้อมกัน, คอร์ต่อตัว). ตัวหนึ่งใช้แรม ~300 MB จึงจำกัดไว้ 4 ตัว."""
    cpu = os.cpu_count() or 2
    n = max(1, min(4, cpu, tasks))
    return n, max(1, cpu // n)


def read_pages(docs: list, tessdata: str, exe: str, language: str = "tha+eng", dpi: int = 300, force: bool = False,
               min_conf: float = 30.0, progress: Callable[[int, int, int, float], bool] | None = None,
               job: OcrJob | None = None) -> list[list[PageRead]]:
    """OCR ทุกหน้าของหลายเอกสาร (อ่านพร้อมกันหลายหน้า ข้ามไฟล์ได้). ไม่แก้เอกสาร — นำผลไปวางด้วย apply_reads.
    progress(หน้าที่เสร็จ, ทั้งหมด, เอกสารที่กำลังอ่าน, สัดส่วนงานที่เสร็จ 0-1) คืน False = ยกเลิก.
    ยกเลิก = คืนผลเท่าที่อ่านเสร็จ (เอกสารที่ยังไม่ครบ จะมีรายการน้อยกว่าจำนวนหน้า).
    MuPDF ใช้ข้ามเธรดไม่ได้: เรนเดอร์ในเธรดที่เรียกเท่านั้น เธรดย่อยรันแต่ Tesseract."""
    from .objects import render_object
    job = job or OcrJob()
    out: list[list[PageRead]] = [[] for _ in docs]
    need = [(d, p, force or page_needs_ocr(docs[d][p])) for d in range(len(docs)) for p in range(docs[d].page_count)]
    weight = [1.0 if n else 0.08 for _, _, n in need]      # หน้าที่มีข้อความแล้วใช้เวลาน้อยมาก
    total, all_w, done_w = len(need), sum(weight) or 1.0, 0.0
    workers, threads = ocr_workers(sum(n for *_, n in need) or 1)

    def read(png):
        job.begin()
        with tempfile.TemporaryDirectory() as tmp:
            return _run_tesseract_tsv(png, exe, tessdata, language, tmp, threads=threads if workers > 1 else 0)

    def prepare(d, p, scan):
        page = docs[d][p]
        if scan:                       # ไม่วาดคอมเมนต์/ช่องฟอร์มลงภาพ: ข้อความในนั้นค้นเจออยู่แล้ว ไม่ใช่เนื้อหน้า
            pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False, annots=False)
            pix.set_dpi(dpi, dpi)
            return [] if pix.is_unicolor else [(None, pool.submit(read, pix.tobytes("png")))]
        jobs, page = [], seen(page)
        for ob in image_ocr_targets(page):
            pix = render_object(page, ob, dpi, alpha=False); pix.set_origin(0, 0)
            if not pix.is_unicolor:
                jobs.append((pymupdf.Rect(ob.rect), pool.submit(read, pix.tobytes("png"))))
        return jobs

    def finish(k, jobs, err):
        d, p, scan = need[k]
        if not err:
            try:
                lines = []
                for rect, fut in jobs:
                    words = fut.result()
                    lines += _group_lines(words, min_conf) if rect is None else _image_lines(words, rect, min_conf, dpi)
                if not scan:
                    lines = lines_clear_of_text(seen(docs[d][p]), lines, dpi)
                return PageRead(p, "scan" if scan else "images" if lines else "skip", lines)
            except Exception as e:
                err = str(e)
        return PageRead(p, "error", [], err)

    waiting: deque = deque()
    with ThreadPoolExecutor(workers) as pool:
        def settle() -> bool:
            """เก็บผลหน้าถัดไปตามลำดับ. False = ถูกยกเลิก."""
            nonlocal done_w
            k, jobs, err = waiting.popleft()
            r = finish(k, jobs, err)
            if job.stopped:
                return False
            out[need[k][0]].append(r)
            done_w += weight[k]
            nxt = need[min(k + 1, total - 1)][0]
            return not progress or progress(k + 1, total, nxt, done_w / all_w) is not False
        go = not progress or progress(0, total, 0, 0.0) is not False
        for k, (d, p, scan) in enumerate(need):
            if not go or job.stopped:
                break
            try:
                waiting.append((k, prepare(d, p, scan), ""))
            except Exception as e:
                waiting.append((k, [], str(e) or "อ่านหน้าไม่ได้"))
            # หน้าที่ไม่ต้องรอเก็บผลเลย; ที่เหลือค้างไว้ไม่เกินจำนวนที่รันพร้อมกัน + 1 (ไม่กินแรม)
            while go and waiting and (len(waiting) > workers or all(f.done() for _, f in waiting[0][1])):
                go = settle()
        while go and waiting:
            go = settle()
        if not go:
            job.stop()
            pool.shutdown(wait=True, cancel_futures=True)
    return out


def apply_reads(doc: pymupdf.Document, reads: list[PageRead], dpi: int = 300) -> list[int]:
    """วางผลจาก read_pages เป็นข้อความล่องหนลงเอกสารเดิม (บุ๊กมาร์ก ฟอร์ม ลิงก์ อยู่ครบ). คืนหน้าที่เปลี่ยน."""
    changed = []
    for r in reads:
        if not r.lines:
            continue
        page = doc[r.page]
        if page.rotation:            # สแกนที่หมุนไว้: ทำให้เป็น 0° (หน้าตาเดิม) พิกัดข้อความจึงตรงกับภาพที่อ่าน
            try:
                upright(page)
            except ValueError as e:
                r.kind, r.error, r.lines = "error", str(e), []
                continue
            page = doc[r.page]
        _add_invisible_text(page, r.lines, 72 / dpi)
        changed.append(r.page)
    return changed


def reads_text(doc: pymupdf.Document, reads: list[PageRead]) -> str:
    """ข้อความทั้งเอกสารหลัง OCR (ก่อนเรียก apply_reads) — ใช้ตอนส่งออกเป็น .txt."""
    texts = []
    for r in reads:
        rows, prev = [], None
        for ln in r.lines:
            if prev is not None and ln["block"] != prev and r.kind == "scan":
                rows.append("")
            rows.append(ln["text"]); prev = ln["block"]
        own = doc[r.page].get_text("text") if r.kind != "scan" else ""
        texts.append("\n".join(t for t in (own, "\n".join(rows)) if t))
    return PAGE_SEP.join(texts)


PAGE_SEP = "\n\n" + "=" * 20 + " หน้าถัดไป " + "=" * 20 + "\n\n"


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
    log = [f"เครื่องยนต์ OCR: {'tesseract (portable)' if exe else 'ฝังใน MuPDF (สำรอง)'}"]
    if exe:
        cb = (lambda k, n, d, f: progress(k, n, f"หน้า {min(k + 1, n)}/{n}")) if progress else None
        reads = read_pages([doc], tessdata, exe, language, dpi, force, min_conf, cb)[0]
        text = reads_text(doc, reads)
        out = pymupdf.open("pdf", doc.tobytes())
        apply_reads(out, reads, dpi)
        log += read_log(reads)
        if len(reads) < doc.page_count:
            log.append("ยกเลิกโดยผู้ใช้")
        return out, text, log
    # สำรอง: ไม่มี tesseract.exe — ใช้ตัวที่ฝังใน MuPDF (สร้างหน้าใหม่ทีละหน้า)
    out, texts, total = pymupdf.open(), [], doc.page_count
    for i, page in enumerate(doc):
        if progress and progress(i, total, f"หน้า {i + 1}/{total}") is False:
            log.append("ยกเลิกโดยผู้ใช้")
            break
        if not force and not page_needs_ocr(page):
            insert_pages(out, doc, from_page=i, to_page=i)
            texts.append(page.get_text("text"))
            log.append(f"หน้า {i + 1}: มีข้อความอยู่แล้ว — ข้าม")
            continue
        pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False)
        pix.set_dpi(dpi, dpi)
        try:
            data, raw = _ocr_page_builtin(pix, tessdata, language)
            insert_pages(out, pymupdf.open("pdf", data))
        except Exception as e:
            insert_pages(out, doc, from_page=i, to_page=i)
            texts.append("")
            log.append(f"หน้า {i + 1}: OCR ล้มเหลว ({e}) — คงหน้าเดิมไว้")
            continue
        texts.append(clean_thai(raw))
        log.append(f"หน้า {i + 1}: OCR แล้ว ({len(raw.strip())} ตัวอักษร)")
    if progress:
        progress(total, total, "เสร็จ")
    return out, PAGE_SEP.join(texts), log


def read_log(reads: list[PageRead]) -> list[str]:
    out = []
    for r in reads:
        n = f"หน้า {r.page + 1}: "
        if r.kind == "scan":
            out.append(n + f"OCR แล้ว ({sum(len(ln['text']) for ln in r.lines)} ตัวอักษร)")
        elif r.kind == "images":
            out.append(n + f"มีข้อความอยู่แล้ว — อ่านเพิ่มจากรูป {len(r.lines)} บรรทัด")
        elif r.kind == "error":
            out.append(n + f"OCR ล้มเหลว ({r.error}) — คงหน้าเดิมไว้")
        else:
            out.append(n + "มีข้อความอยู่แล้ว — ข้าม")
    return out
