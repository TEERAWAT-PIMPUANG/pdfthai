"""OCR ภาษาไทย.

เครื่องยนต์ที่ใช้ (เลือกอัตโนมัติ):
  1. tesseract.exe แบบ portable (โฟลเดอร์ ./tesseract) — แม่นกว่า, เก็บวรรณยุกต์ได้ดีกว่า
  2. Tesseract ที่ฝังใน MuPDF — สำรอง ไม่ต้องมี exe แต่ข้อความที่ได้แตกบรรทัด/วรรณยุกต์หลุดมากกว่า
ทั้งคู่ใช้โมเดลในโฟลเดอร์ ./tessdata (tha.traineddata, eng.traineddata)
ผลลัพธ์: PDF ที่มีชั้นข้อความล่องหนทับภาพ (ค้นหา/คัดลอกได้) + ข้อความดิบ
"""
from __future__ import annotations

import itertools
import os
import re
import subprocess
import threading
import zlib
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Callable

import pymupdf
from PySide6.QtCore import QBuffer, QIODevice, QPoint, QRect
from PySide6.QtGui import QImage, QPainter

from . import ocrlang, widefont
from .pagetree import content_only, erase_rects, flat_rect, insert_pages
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


def _run_tesseract_tsv(pix, exe, tessdata, language, page_mode: bool = True, threads: int = 0) -> list[dict]:
    """คืนรายการคำ: text, conf, bbox (พิกัดพิกเซล), key บรรทัด. pix = Pixmap หรือ bytes ของ PNG.
    threads > 0 = รันหลายตัวพร้อมกัน: จำกัดคอร์ต่อตัว (ไม่งั้นแย่งกันจนช้าลงหลายเท่า) และลดความสำคัญ เครื่องไม่หน่วง."""
    # ห้ามส่งที่อยู่ไฟล์ให้ Tesseract: มันอ่านได้เฉพาะตัวอักษรของภาษาระบบ Windows โฟลเดอร์/ชื่อผู้ใช้ภาษาไทยบน Windows อังกฤษกลายเป็น '?'
    # -> ให้มันเริ่มทำงานในโฟลเดอร์ tessdata เอง (Windows รับชื่อไทยได้) ภาพส่งเข้าและผลรับออกทางท่อ ไม่ผ่านไฟล์
    env = dict(os.environ, TESSDATA_PREFIX=".")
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
        [exe, "stdin", "stdout", "-l", language,
         *(["--psm", "4", "-c", "thresholding_method=2"] if page_mode else ["--psm", "3"]), "tsv"])
    with subprocess.Popen(args, env=env, cwd=tessdata, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags) as p:
        if job is not None:
            job.procs.add(p)
            if job.stopped:
                p.kill()
        so, se = p.communicate(pix if isinstance(pix, bytes) else pix.tobytes("png"))
        if job is not None:
            job.procs.discard(p)
    if p.returncode:
        raise subprocess.CalledProcessError(p.returncode, args, so, se)
    words = []
    for row in so.decode("utf-8").splitlines()[1:]:
        c = row.split("\t")
        if len(c) < 12 or c[0] != "5" or not c[11].strip():
            continue
        words.append({
            "line": (int(c[2]), int(c[3]), int(c[4])),
            "x": int(c[6]), "y": int(c[7]), "w": int(c[8]), "h": int(c[9]),
            "conf": float(c[10]), "text": c[11].strip(),
        })
    return words


def _is_mark_noise(ws: list[dict], page_h: float) -> bool:
    """บรรทัดขยะที่เกิดจาก Tesseract อ่านวรรณยุกต์ลอยเป็นอักษรอังกฤษ เช่น 'id pg a'.
    คำสั้นที่อ่านชัดไม่ใช่ขยะ ('B/L NO. :', 'No.', 'ETA', 'KGS'): เคยทิ้งจนคลิกแก้ไม่ได้ (LESSONS 0.6.82).
    วัดจริง: ขยะที่ยาว 2 ตัวขึ้นไปมั่นใจไม่เกิน 40% ที่เหลือเป็นตัวเดียว เตี้ยกว่าครึ่งบรรทัด."""
    text = " ".join(w["text"] for w in ws)
    if re.search(rf"[{_TH}0-9{ocrlang.WIDE}]", text):
        return False
    if len(re.sub(r"[^A-Za-z]", "", text)) > 6 or any(len(t) > 3 for t in text.split()):
        return False
    for w in ws:
        n = len(re.sub(r"[^A-Za-z]", "", w["text"]))
        if n >= 2 and w["conf"] >= LOOK_CONF:
            return False
        if re.fullmatch(r"[A-HK-Z][.:)]?", w["text"]) and w["conf"] >= 85 and w["h"] >= 0.6 * page_h:
            return False
    return True


REVIEW_CONF = 70     # คำที่ Tesseract มั่นใจต่ำกว่านี้ = ขึ้นป้าย [ตรวจ]


def _review_boxes(ws: list[dict]) -> list[tuple]:
    """คำที่ควรตรวจ: คำไทย/จีน/ญี่ปุ่น/เกาหลีที่ Tesseract มั่นใจ < 70% (วรรณยุกต์หลุดบ่อย) หรือคำใดๆ < 40% (อ่านซ้ำแล้วได้ไม่เหมือนรอบแรก: < 80%);
    คำที่ติดกันรวมเป็นกรอบเดียว (ป้ายเดียว ไม่รกหน้า)."""
    out = []
    for w in ws:
        th = bool(re.search(rf"[{_TH}{ocrlang.WIDE}]", w["text"]))
        if w["conf"] < (REVIEW_CONF if th else 80 if w.get("again") else 40):
            b = (w["x"], w["y"], w["x"] + w["w"], w["y"] + w["h"])
            if out and b[0] - out[-1][2] < 1.5 * w["h"]:
                a = out[-1]
                out[-1] = (a[0], min(a[1], b[1]), b[2], max(a[3], b[3]))
            else:
                out.append(b)
    return out


def join_words(ws: list[dict], h: float) -> str:
    """ต่อคำ: ระหว่างคำไทย (และข้างตัวจีน/ญี่ปุ่น) เว้นวรรคเฉพาะที่ช่องว่างกว้างจริง (Tesseract ตัดเป็นท่อนๆ เอง)."""
    t, no = ws[0]["text"], ocrlang.NO_SPACE
    for a, b in zip(ws, ws[1:]):
        p, q = a["text"][-1], b["text"][0]
        wide = [bool(re.match(rf"[{no}]", c)) for c in (p, q)]
        room = 0.8 * max(h, a["h"], b["h"]) if all(wide) else 0.55 * h if re.match(rf"[{_TH}]", p) and re.match(rf"[{_TH}]", q) else 0.25 * h if any(wide) else -1e9
        t += " " if b["x"] - (a["x"] + a["w"]) > room else ""
        t += b["text"]
    return t.replace("ํา", "ำ")


def _parts(words: list[dict]) -> list[tuple]:
    """คำ -> [(บรรทัด, ความสูงตัวอักษร, คำในช่องนั้น)].
    Tesseract มักรวม "ป้ายชื่อ ......... ตัวเลข" ที่ห่างกันมากเป็นบรรทัดเดียว: ตัดเป็นช่องแยก
    (ไม่งั้นแก้/ย้ายข้อความแล้วตัวอักษรถูกยืดคร่อมช่องว่าง และตำแหน่งตัวอักษรเพี้ยน)"""
    lines, out = {}, []
    for w in words:
        lines.setdefault(w["line"], []).append(w)
    for key in sorted(lines):
        ws = sorted(lines[key], key=lambda w: w["x"])
        hs = sorted(w["h"] for w in ws if w["h"] >= 6) or [6]      # เส้นประในฟอร์มถูกอ่านเป็นตัวอักษรสูง 3 จุด: ไม่นับ
        h = hs[len(hs) // 2]
        cur = [ws[0]]
        for w in ws[1:]:
            if w["x"] - (cur[-1]["x"] + cur[-1]["w"]) > 2.0 * h:
                out.append((key, h, cur)); cur = []
            cur.append(w)
        out.append((key, h, cur))
    return out


LOOK_CONF = 60       # คำที่มั่นใจต่ำกว่านี้ = อ่านบรรทัดนั้นใหม่แบบตัดเฉพาะส่วน
_size = lambda w: len(re.sub(r"[^\w]", "", w["text"]))


_bare = lambda ws: re.sub(r"[^\w]", "", "".join(w["text"] for w in ws))


def _sure(ws: list[dict]) -> float:
    """ความมั่นใจเฉลี่ยต่อตัวอักษร."""
    n = sum(_size(w) for w in ws)
    return sum(_size(w) * w["conf"] for w in ws) / n if n else 0.0


def _doubts(ws: list[dict]) -> list[tuple]:
    """ช่วงคำที่ไม่มั่นใจในบรรทัด -> [(คำ, ซ้ายสุด, ขวาสุด)] ขอบ = คำที่มั่นใจข้างๆ."""
    out, run, left = [], [], -1e9
    for w in ws:
        if w["conf"] >= LOOK_CONF or w.get("lang"):       # จุดที่อ่านด้วยภาษาอื่นแล้ว: ไทย + อังกฤษไม่ต้องลองซ้ำ
            if run:
                out.append((run, left, w["x"]))
            run, left = [], w["x"] + w["w"]
        else:
            run.append(w)
    return out + ([(run, left, 1e9)] if run else [])


def _span(ws: list[dict]) -> tuple:
    return (min(w["x"] for w in ws), min(w["y"] for w in ws),
            max(w["x"] + w["w"] for w in ws), max(w["y"] + w["h"] for w in ws))


def _page_h(words: list[dict]) -> int:
    """ความสูงตัวอักษรทั่วไปของหน้า."""
    hs = sorted(w["h"] for w in words if w["h"] >= 6)
    return hs[len(hs) // 2] if hs else 0


def _twice(a: list[dict], b: list[dict]) -> bool:
    """ข้อความเดียวที่ Tesseract อ่านเป็น 2 บรรทัดซ้อนกัน ('escription of Goods' + 'inti f Good')."""
    if not all(any(_size(w) >= 2 for w in ws) for ws in (a, b)):
        return False
    p, q = _span(a), _span(b)
    w, h = min(p[2], q[2]) - max(p[0], q[0]), min(p[3], q[3]) - max(p[1], q[1])
    return w >= 0.5 * min(p[2] - p[0], q[2] - q[0]) and h >= 0.5 * min(p[3] - p[1], q[3] - q[1])


def _sheet(pix, boxes: list[tuple]) -> tuple[bytes, list] | None:
    """ตัดหลายส่วนของภาพมาเรียงลงกระดาษแผ่นเดียว = เรียก Tesseract ครั้งเดียว. boxes = [(กรอบ, ความสูงอักษร)] -> (PNG, [(กรอบที่ตัด, y บนแผ่น)])."""
    # QImage ใช้ในเธรดเบื้องหลังได้ (MuPDF ไม่ได้: หน้าจออาจกำลังวาดหน้าอยู่)
    src = QImage.fromData(pix if isinstance(pix, bytes) else pix.tobytes("png"))
    if src.isNull():
        return None
    spots, y = [], 40
    for b, h in boxes:
        p = max(4, round(0.3 * h))
        x = max(p, round(h))                      # เผื่อข้าง 1 ตัวอักษร: ตัวแรกที่รอบแรกอ่านตก ('escription' -> 'Description')
        r = QRect(b[0] - x, b[1] - p, b[2] - b[0] + 2 * x, b[3] - b[1] + 2 * p) & src.rect()
        spots.append((r, y)); y += r.height() + max(40, h)
    sheet = QImage(max(r.width() for r, _ in spots) + 80, y, QImage.Format_RGB888)
    sheet.fill(0xFFFFFFFF)
    sheet.setDotsPerMeterX(src.dotsPerMeterX()); sheet.setDotsPerMeterY(src.dotsPerMeterY())
    qp = QPainter(sheet)
    for r, y in spots:
        qp.drawImage(QPoint(40, y), src, r)
    qp.end()
    buf = QBuffer(); buf.open(QIODevice.WriteOnly); sheet.save(buf, "PNG", 90)
    return bytes(buf.data()), spots


def _other_language(pix, words: list[dict], read: Callable, lang: str, auto: bool) -> list[dict]:
    """แทนจุดที่เป็นภาษา lang. ลองอ่านเฉพาะจุดที่อ่านไม่ออกก่อน: หน้าไทยล้วนที่มีตรายาง/ลายเซ็นไม่ต้องเสียเวลาอ่านทั้งหน้าอีกรอบ.
    ผลของรอบลองใช้ต่อด้วย: คำสั้นกลางบรรทัดไทย (电线) อ่านทั้งหน้าไม่ออก แต่ตัดมาอ่านเดี่ยวๆ ออก."""
    h, spots = _page_h(words), []
    boxes = ocrlang.unread(words, h)
    if boxes and (cut := _sheet(pix, [(b, h) for b in boxes])):
        for w in read(cut[0], lang):
            r, y = min(cut[1], key=lambda s: abs(s[1] + s[0].height() / 2 - w["y"] - w["h"] / 2))
            spots.append({**w, "x": w["x"] - 40 + r.x(), "y": w["y"] - y + r.y()})
    if auto and words and not ocrlang.hint(spots, lang):
        return words
    words = ocrlang.merge(words, read(pix, lang), lang, known=not auto)
    done = [(w["x"] + w["w"] / 2, w["y"] + w["h"] / 2) for w in words if w.get("lang")]
    if not done and auto:
        return words
    left = [b for b in boxes if not any(b[0] - h <= x <= b[2] + h and b[1] - h / 2 <= y <= b[3] + h / 2 for x, y in done)]       # จุดที่ได้จากทั้งหน้าแล้วไม่เอาซ้ำ
    return ocrlang.merge(words, [w for w in spots if any(b[0] - h <= w["x"] + w["w"] / 2 <= b[2] + h and b[1] - h / 2 <= w["y"] + w["h"] / 2 <= b[3] + h / 2 for b in left)], lang, known=True)


def _second_look(pix, words: list[dict], read: Callable) -> list[dict]:
    """อ่านส่วนที่ไม่มั่นใจซ้ำ: ข้อความคนละคอลัมน์ที่อยู่ระดับใกล้กัน Tesseract รวมเป็นบรรทัดเดียวแล้วอ่านเพี้ยน
    (เลข B/L มั่นใจ 16% -> ตัดมาอ่านเดี่ยวๆ ได้ 83%). ตัดทุกส่วนมาเรียงในภาพเดียว = เรียก Tesseract เพิ่มแค่ 1 ครั้งต่อหน้า."""
    todo, parts, page_h = [], _parts(words), _page_h(words)
    while parts:
        key, h, ws = parts.pop(0)
        same = [p for p in parts if _twice(ws, p[2])]
        if same:
            parts = [p for p in parts if not any(p is q for q in same)]
            group = sorted([(key, h, ws), *same], key=lambda p: -sum(map(_size, p[2])))
            todo.append((*group[0][:2], [p[2] for p in group]))      # ใช้เลขบรรทัดของตัวหลัก ไม่ใช่ของเศษวรรณยุกต์
        elif any(w["conf"] < LOOK_CONF and not w.get("lang") and _size(w) >= 2 and w["h"] >= 0.5 * page_h for w in ws):
            todo.append((key, h, [ws]))           # เตี้ยกว่าครึ่ง = เส้นประ/เศษวรรณยุกต์; ตัดทั้งช่อง (ตัดแคบกว่านี้อ่านผิดเพิ่ม)
    if not todo:
        return words
    cut = _sheet(pix, [(_span(sum(group, [])), h) for _, h, group in todo])
    if cut is None:
        return words
    new, spots = read(cut[0]), cut[1]
    count = lambda ws: sum(map(_size, ws))
    gone, out = set(), []

    def swap(old, sub, key):
        gone.update(id(w) for w in old)
        out.extend({**w, "line": key, "again": True} for w in sub)
    for (key, h, group), (r, y) in zip(todo, spots):
        b = _span(sum(group, []))
        rows = {}                                 # บรรทัดหลักเท่านั้น: เศษวรรณยุกต์/เส้นตารางที่ติดขอบมาเป็นบรรทัดแยก
        for w in new:
            if y - 10 <= w["y"] + w["h"] / 2 <= y + r.height() + 10:
                rows.setdefault(w["line"], []).append({**w, "x": w["x"] - 40 + r.x(), "y": w["y"] - y + r.y()})
        got = [w for w in max(rows.values(), key=count, default=[])      # เส้นตารางข้างข้อความ = '|'
               if not re.fullmatch(r"[|¦!\[\]{}_—-]+", w["text"]) or (w["h"] < 1.5 * h and b[0] <= w["x"] + w["w"] / 2 <= b[2])]
        if len(group) > 1:
            if _sure(got) >= max(75, _sure(group[0]) - 5) and count(got) >= 0.9 * count(group[0]):
                swap(sum(group, []), got, key)
            continue
        for run, x0, x1 in _doubts(group[0]):     # แทนเฉพาะช่วงที่ไม่มั่นใจ คำที่อ่านชัดแล้วไม่แตะ
            sub = [w for w in got if x0 < w["x"] + w["w"] / 2 < x1]
            if _sure(sub) < _sure(run) + 5 or count(sub) < 0.6 * count(run):
                continue
            if re.search(f"[{_TH}]", _bare(sub)) and not re.search(f"[{_TH}]", _bare(group[0])):
                continue                          # ทั้งช่องไม่มีไทยเลย: 'NO.' ไม่ใช่ 'เงอ'
            if _bare(sub) == _bare(run) and min(w["conf"] for w in run) >= 30:
                continue                          # ต่างกันแค่เครื่องหมาย (31,350.00 กับ 31.350.00): คงผลจากทั้งหน้า
            swap(run, sub, key)
    return [w for w in words if id(w) not in gone] + out


def read_words(pix, exe, tessdata, language: str = ocrlang.AUTO, threads: int = 0) -> list[dict]:
    """อ่านทั้งภาพ -> แทนจุดที่เป็นภาษาอื่น (ocrlang) -> อ่านส่วนที่ยังไม่มั่นใจซ้ำ (รอบหลังล้ม = ใช้ผลเท่าที่ได้)."""
    base, more, auto = ocrlang.plan(language)
    read = lambda p, lang=base: _run_tesseract_tsv(p, exe, tessdata, lang, threads=threads)
    words = read(pix)
    try:
        for lang in (k for k in more if k in ocrlang.have(tessdata)):
            words = _other_language(pix, words, read, lang, auto)
        return _second_look(pix, words, read)
    except Exception:
        job = getattr(_running, "job", None)
        if job is not None and job.stopped:
            raise
        return words


def _keep(words: list[dict], min_conf: float) -> list[dict]:
    """ตัดคำที่ไม่มั่นใจทิ้ง ยกเว้นคำที่อยู่ติดคำที่อ่านชัดในบรรทัดเดียวกัน (ตาเห็นว่ามีตัวหนังสือ ต้องคลิกแก้ได้; ขึ้นป้าย [ตรวจ])."""
    out = []
    for _, h, ws in _parts(words):
        good = any(w["conf"] >= LOOK_CONF and _size(w) >= 2 for w in ws)
        out += [w for w in ws if w["conf"] >= min_conf or w.get("lang") or (good and _size(w) >= 2 and 0.5 * h <= w["h"] <= 1.8 * h)]
    return out


def _group_lines(words: list[dict], min_conf: float) -> list[dict]:
    from .thaifix import fix_thai
    words = _keep(words, min_conf)
    page_h = _page_h(words)
    out = []
    for key, h, ws in _parts(words):
        raw = join_words(ws, h)
        if _is_mark_noise(ws, page_h):
            continue
        text = fix_thai(raw)          # เติมวรรณยุกต์/สระที่ OCR ทำหล่น (เทียบพจนานุกรม)
        x0 = min(w["x"] for w in ws); y0 = min(w["y"] for w in ws)
        x1 = max(w["x"] + w["w"] for w in ws); y1 = max(w["y"] + w["h"] for w in ws)
        review = _review_boxes(ws)
        out.append({"text": text, "bbox": (x0, y0, x1, y1), "block": key[0],
                    "fixed": text != raw, "review": review, "langs": sorted({w["lang"] for w in ws if w.get("lang")})})
    return out


def _add_invisible_text(page: pymupdf.Page, lines: list[dict], scale: float) -> None:
    """วางข้อความล่องหน (render_mode=3) ทับตำแหน่งบรรทัด — ภาพเดิมไม่ถูกแตะ."""
    if not lines:
        return
    page.insert_font(fontname="ocrth", fontfile=str(_FONT))
    font, sh = pymupdf.Font(fontfile=str(_FONT)), page.new_shape()      # เขียนลงหน้าครั้งเดียว: เขียนทีละบรรทัด = อ่านเนื้อทั้งหน้าใหม่ทุกบรรทัด
    fonts, wide = {False: ("ocrth", font)}, frozenset(c for ln in lines for c in ln["text"] if widefont.lacks(font, c))
    if wide:                              # จีน/ญี่ปุ่น/เกาหลี: Sarabun ไม่มี ค้นหาและคลิกแก้จะไม่เจอ
        data = widefont.mini(wide)
        fonts[True] = f"ocrw{zlib.crc32(data):08x}", pymupdf.Font(fontbuffer=data)       # ชื่อตามเนื้อ: หน้านี้อาจมีชุดก่อนหน้าที่ตัวอักษรไม่ครบ
        page.insert_font(fontname=fonts[True][0], fontbuffer=data)
    for ln in lines:
        x0, y0, x1, y1 = (v * scale for v in ln["bbox"])
        size = max((y1 - y0) * 0.8, 4)
        runs = [(*fonts[w], "".join(g)) for w, g in itertools.groupby(ln["text"], key=wide.__contains__)]
        natural = [f.text_length(t, fontsize=size) for _n, f, t in runs]
        sx, x = (x1 - x0) / (sum(natural) or 1), x0
        for (name, _f, t), w in zip(runs, natural):
            origin = pymupdf.Point(x, y1 - (y1 - y0) * 0.2)
            sh.insert_text(origin, t, fontname=name, fontsize=size, render_mode=3, morph=(origin, pymupdf.Matrix(sx, 1)))
            x += w * sx
    sh.commit()


def drawn_text(page: pymupdf.Page) -> bool:
    """มีรูปทึบมากพอที่จะเป็นตัวหนังสือที่ถูกแปลงเป็นลายเส้น (หน้าว่าง/ตารางเปล่ามีไม่กี่ชิ้น)."""
    with content_only(page):
        return sum(k[0] == "fill-path" for k in page.get_bboxlog()) > 50


def is_scanned_page(page: pymupdf.Page) -> bool:
    """หน้าสแกน = มีรูปหรือตัวหนังสือที่เป็นลายเส้น (Print to PDF) แต่ไม่มีข้อความ (ต้อง OCR ก่อนจึงจะแก้ข้อความได้)."""
    try:
        return page_needs_ocr(page) and (bool(page.get_images()) or drawn_text(page))
    except Exception:
        return False


def _erase_text(page: pymupdf.Page) -> None:
    erase_rects(page, [flat_rect(page)], images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)


def _picture_of(page: pymupdf.Page) -> pymupdf.Page:
    """หน้าตามที่ตาเห็น เหลือแต่ภาพกับเส้น: ข้อความจริงบนหน้าสแกน (พิมพ์ทับไว้) ห้ามเข้า OCR ไม่งั้นได้ซ้ำ 2 ชุด.
    หน้าที่ไม่มีข้อความ = ตัวมันเอง, มี = สำเนาที่ลบข้อความแล้ว."""
    with content_only(page):
        if not page.get_text("text").strip():
            return page
    if not page.rotation % 360:
        tmp = pymupdf.open(); insert_pages(tmp, page.parent, from_page=page.number, to_page=page.number)
        page = tmp[0]; page._keep = tmp
    else:
        page = seen(page)
    keep = page._keep; _erase_text(page)
    page = keep[0]; page._keep = keep
    return page


def page_scan(page: pymupdf.Page, dpi: int = 300) -> pymupdf.Pixmap:
    """ภาพหน้าสำหรับ OCR (ทำในเธรดหลัก — เอกสาร MuPDF ใช้ข้ามเธรดไม่ได้). ไม่มีคอมเมนต์ ช่องฟอร์ม และข้อความจริง."""
    pix = _picture_of(page).get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False, annots=False)
    pix.set_dpi(dpi, dpi)
    return pix


def page_scan_png(page: pymupdf.Page, dpi: int = 300) -> bytes:
    return page_scan(page, dpi).tobytes("png")


def still_there(lines: list[dict], was: pymupdf.Pixmap, now: pymupdf.Pixmap | None, at=(0.0, 0.0)) -> bool:
    """ภาพตรงบรรทัดที่อ่านได้ยังเหมือนตอนที่อ่านทุกบรรทัดไหม (at = มุมซ้ายบนของภาพในพิกัดของบรรทัด).
    ไม่เหมือน = ถูกปิดทับ ลบ ย้าย หรือหมุนไประหว่างอ่าน: วางผลลงไป = ข้อความลับที่ปิดทับแล้วกลับมาในไฟล์."""
    if now is None or (was.width, was.height, was.n) != (now.width, now.height, now.n):
        return False
    a, b, n, st = was.samples_mv, now.samples_mv, was.n, was.stride
    for ln in lines:
        x0, y0, x1, y1 = (int(v - at[k % 2]) + (k > 1) for k, v in enumerate(ln["bbox"]))
        x0, x1 = max(x0, 0) * n, min(x1, was.width) * n
        for y in range(max(y0, 0) * st, min(y1, was.height) * st, st):
            p, q = a[y + x0:y + x1], b[y + x0:y + x1]
            if p != q and max(abs(i - j) for i, j in zip(p, q)) > 24:
                return False
    return True


def ocr_png_lines(png: bytes, tessdata: str, exe: str, language: str = ocrlang.AUTO,
                  min_conf: float = 30.0) -> list[dict]:
    """OCR ภาพหน้าเดียว -> บรรทัด (พิกัดพิกเซล) — ทำในเธรดแยกได้."""
    pix = pymupdf.Pixmap(png)
    return _group_lines(read_words(pix, exe, tessdata, language), min_conf)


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
    erase_rects(page, gone, images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE, text=pymupdf.PDF_REDACT_TEXT_REMOVE_INVISIBLE)
    return len(gone)


# ---------------------------------------------------------------- หน้าผสม: มีข้อความจริง + รูปที่มีตัวหนังสือ (หัวจดหมาย ฯลฯ)
MIN_IMG_W, MIN_IMG_H = 50.0, 8.0     # pt — เล็กกว่านี้คือไอคอน/เศษรูป
GOOD_CONF, GOOD_SHARE = 60, 0.75     # รูปต้องอ่านชัด >= 75% ของตัวอักษร (วัดจริง: หัวจดหมาย ~95%, ตรายาง 35-70%, ลายเซ็น 0)


BIG = 0.6                            # รูปใหญ่กว่านี้ของหน้า = ภาพสแกนทั้งหน้า


def strip_hidden(page: pymupdf.Page) -> None:
    """ลบข้อความล่องหน (ผล OCR เดิม) ทั้งหน้า. ข้อความที่ตาเห็น รูป เส้น อยู่ครบ."""
    erase_rects(page, [flat_rect(page)], images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE, text=pymupdf.PDF_REDACT_TEXT_REMOVE_INVISIBLE)


def _picture_only(page: pymupdf.Page) -> bool:
    """อ่านซ้ำ: เหลือแต่ภาพบนหน้า (ทำบนสำเนา) — ข้อความที่ผู้ใช้แก้ไว้แล้วไม่ถูกอ่านซ้ำมาซ้อนอีกชุด. คืน True = ภาพสแกนทั้งหน้า."""
    with content_only(page):
        trace = page.get_texttrace()
        area, big = abs(page.rect), max((abs(pymupdf.Rect(i["bbox"]) & page.rect) for i in page.get_image_info()), default=0)
    seen_, hid = (sum(len(t["chars"]) for t in trace if (t.get("type") == 3) is k) for k in (False, True))
    whole = big > BIG * area or drawn_text(page) and (hid >= seen_ or seen_ < 20)       # ตัวหนังสือเป็นลายเส้น (Print to PDF) ที่เคยอ่านแล้ว
    if trace:
        _erase_text(page)
    return whole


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
        if r.width * r.height > pr.width * pr.height * BIG and not (r & pr).is_empty:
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


def ocr_image_lines(pix: pymupdf.Pixmap, rect: pymupdf.Rect, tessdata: str, exe: str, language: str = ocrlang.AUTO,
                    min_conf: float = 30.0, dpi: int = 300) -> list[dict]:
    """OCR รูปเดียวในหน้าผสม -> บรรทัดในพิกัดของหน้า (พิกเซลที่ dpi) เหมือน ocr_png_lines. ไม่แตะเอกสาร — ใช้ในเธรดแยกได้."""
    return _image_lines(read_words(pix, exe, tessdata, language), rect, min_conf, dpi)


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


def _swap_content(page: pymupdf.Page, new: pymupdf.Document) -> None:
    """แทนเนื้อของหน้าด้วยหน้าแรกของ new (ภาพตามที่ตาเห็น + ข้อความ). ตัวหน้าและของที่วางทับไม่ถูกแตะ."""
    doc, rot = page.parent, page.rotation
    x = doc.get_new_xref(); doc.update_object(x, "<<>>"); doc.update_stream(x, b" ")
    page.set_contents(x); doc.xref_set_key(page.xref, "Resources", "<<>>")
    page.set_rotation(0)
    try:
        page.show_pdf_page(page.rect, new, 0, rotate=rot, keep_proportion=False)
    finally:
        page.set_rotation(rot)


def _ocr_page_builtin(pix, tessdata, language) -> tuple[bytes, str]:
    here = None
    if not str(tessdata).isascii():       # Tesseract ข้างใน MuPDF ก็อ่านที่อยู่ชื่อไทยไม่ได้บน Windows อังกฤษ: เข้าไปอยู่ในโฟลเดอร์นั้นระหว่างอ่านแทน
        here = os.getcwd(); os.chdir(tessdata); tessdata = "."
    try:
        data = pix.pdfocr_tobytes(language=language, tessdata=tessdata)
    finally:
        if here is not None:
            with suppress(OSError):       # โฟลเดอร์เดิมอยู่บนไดรฟ์ที่เพิ่งหลุด
                os.chdir(here)
    return data, pymupdf.open("pdf", data)[0].get_text("text")


@dataclass
class PageRead:
    """ผลอ่าน 1 หน้า (ยังไม่วางลงเอกสาร)."""
    page: int
    kind: str                 # "scan" ทั้งหน้า / "images" เฉพาะรูปในหน้าที่มีข้อความ / "skip" ไม่ต้องอ่าน / "error"
    lines: list = field(default_factory=list)
    error: str = ""
    rects: list = field(default_factory=list)      # "images": กรอบของรูปที่อ่านได้


def ocr_workers(tasks: int) -> tuple[int, int]:
    """(จำนวน Tesseract ที่รันพร้อมกัน, คอร์ต่อตัว). ตัวหนึ่งใช้แรม ~300 MB จึงจำกัดไว้ 4 ตัว."""
    cpu = os.cpu_count() or 2
    n = max(1, min(4, cpu, tasks))
    return n, max(1, cpu // n)


def read_pages(docs: list, tessdata: str, exe: str, language=ocrlang.AUTO, dpi: int = 300, force: bool = False,
               min_conf: float = 30.0, progress: Callable[[int, int, int, float], bool] | None = None,
               job: OcrJob | None = None, again: bool = False) -> list[list[PageRead]]:
    """OCR ทุกหน้าของหลายเอกสาร (อ่านพร้อมกันหลายหน้า ข้ามไฟล์ได้). ไม่แก้เอกสาร — นำผลไปวางด้วย apply_reads.
    progress(หน้าที่เสร็จ, ทั้งหมด, เอกสารที่กำลังอ่าน, สัดส่วนงานที่เสร็จ 0-1) คืน False = ยกเลิก.
    ยกเลิก = คืนผลเท่าที่อ่านเสร็จ (เอกสารที่ยังไม่ครบ จะมีรายการน้อยกว่าจำนวนหน้า).
    MuPDF ใช้ข้ามเธรดไม่ได้: เรนเดอร์ในเธรดที่เรียกเท่านั้น เธรดย่อยรันแต่ Tesseract.
    language = ภาษาเดียวกันทุกไฟล์ หรือรายการต่อไฟล์. again = อ่านซ้ำหน้าที่เคยอ่านแล้ว (docs ต้องเป็นสำเนา: ข้อความบนหน้าถูกลบออกก่อนอ่าน)."""
    from .objects import render_object
    langs = language if isinstance(language, list) else [language] * len(docs)
    job = job or OcrJob()
    out: list[list[PageRead]] = [[] for _ in docs]
    if again:
        for d in docs:
            for p in d:
                if p.rotation:
                    with suppress(ValueError):
                        upright(p)
        need = [(d, p, _picture_only(docs[d][p])) for d in range(len(docs)) for p in range(docs[d].page_count)]
    else:
        need = [(d, p, force or page_needs_ocr(docs[d][p])) for d in range(len(docs)) for p in range(docs[d].page_count)]
    weight = [1.0 if n else 0.08 for _, _, n in need]      # หน้าที่มีข้อความแล้วใช้เวลาน้อยมาก
    total, all_w, done_w = len(need), sum(weight) or 1.0, 0.0
    workers, threads = ocr_workers(sum(n for *_, n in need) or 1)

    def read(png, d):
        job.begin()
        return read_words(png, exe, tessdata, langs[d], threads=threads if workers > 1 else 0)

    def prepare(d, p, scan):
        page = docs[d][p]
        if scan:                       # ไม่วาดคอมเมนต์/ช่องฟอร์มลงภาพ: ข้อความในนั้นค้นเจออยู่แล้ว ไม่ใช่เนื้อหน้า
            pix = page_scan(page, dpi)
            return [] if pix.is_unicolor else [(None, pool.submit(read, pix.tobytes("png"), d))]
        jobs, page = [], seen(page)
        for ob in image_ocr_targets(page):
            pix = render_object(page, ob, dpi, alpha=False); pix.set_origin(0, 0)
            if not pix.is_unicolor:
                jobs.append((pymupdf.Rect(ob.rect), pool.submit(read, pix.tobytes("png"), d)))
        return jobs

    def finish(k, jobs, err):
        d, p, scan = need[k]
        if not err:
            try:
                lines, rects = [], []
                for rect, fut in jobs:
                    words = fut.result()
                    got = _group_lines(words, min_conf) if rect is None else _image_lines(words, rect, min_conf, dpi)
                    lines += got
                    rects += [rect] if got and rect is not None else []
                lines = lines_clear_of_text(seen(docs[d][p]), lines, dpi)
                return PageRead(p, "scan" if scan else "images" if lines else "skip", lines, rects=rects)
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


def apply_reads(doc: pymupdf.Document, reads: list[PageRead], dpi: int = 300, again: bool = False) -> list[int]:
    """วางผลจาก read_pages เป็นข้อความล่องหนลงเอกสารเดิม (บุ๊กมาร์ก ฟอร์ม ลิงก์ อยู่ครบ). คืนหน้าที่เปลี่ยน.
    again = แทนข้อความล่องหนชุดเดิม (หน้าที่รอบใหม่อ่านไม่ได้อะไรเลย: คงชุดเดิมไว้)."""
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
        if again:
            if r.kind == "images":
                remove_ocr_text(page, r.rects)
            else:
                strip_hidden(page)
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
        own = doc[r.page].get_text("text")
        texts.append("\n".join(t for t in (own, "\n".join(rows)) if t))
    return PAGE_SEP.join(texts)


PAGE_SEP = "\n\n" + "=" * 20 + " หน้าถัดไป " + "=" * 20 + "\n\n"


def ocr_document(
    doc: pymupdf.Document,
    tessdata: str,
    exe: str | None = None,
    language: str = ocrlang.AUTO,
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
    # สำรอง: ไม่มี tesseract.exe — ใช้ตัวที่ฝังใน MuPDF. เปลี่ยนเฉพาะเนื้อของหน้าที่อ่าน: คอมเมนต์ ลิงก์ ฟอร์ม สารบัญ อยู่ครบ
    out, texts, total = pymupdf.open("pdf", doc.tobytes()), [], doc.page_count
    for i, page in enumerate(doc):
        if progress and progress(i, total, f"หน้า {i + 1}/{total}") is False:
            log.append("ยกเลิกโดยผู้ใช้")
            break
        if not force and not page_needs_ocr(page):
            texts.append(page.get_text("text"))
            log.append(f"หน้า {i + 1}: มีข้อความอยู่แล้ว — ข้าม")
            continue
        pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False, annots=False)
        pix.set_dpi(dpi, dpi)
        try:
            data, raw = _ocr_page_builtin(pix, tessdata, "tha+eng" if language == ocrlang.AUTO else language)
            _swap_content(out[i], pymupdf.open("pdf", data))
        except Exception as e:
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
