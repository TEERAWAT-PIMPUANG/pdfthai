"""PDFThai — โปรแกรม PDF แบบ portable สำหรับใช้ในองค์กร (v0.2).

หน้าจอ: แถบภาพย่อ (ซ้าย) | เอกสารเลื่อนต่อเนื่อง (กลาง) | แผงเครื่องมือ (ขวา) | บันทึกการทำงาน (ล่าง)
"""
from __future__ import annotations

import contextlib
import itertools
import json
import os
import re
import sys
import time
import uuid
from dataclasses import replace
from pathlib import Path

import pymupdf
from PySide6.QtCore import QEvent, QItemSelectionModel, QMimeData, QPoint, QPointF, QRect, QRectF, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import (
    QPolygon, QAction, QActionGroup, QBrush, QColor, QCursor, QFont, QFontMetrics, QIcon, QImage, QKeySequence, QMouseEvent, QPainter,
    QPen, QPixmap, QShortcut, QTextDocument,
)
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDockWidget, QFrame, QHBoxLayout,
    QCheckBox, QDialog, QInputDialog, QLabel, QLayout, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
    QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QProgressDialog, QPushButton, QScrollArea, QSizePolicy,
    QStackedWidget, QTabBar, QTabWidget, QToolBar, QToolButton, QVBoxLayout, QWidget, QAbstractItemView,
    QAbstractSpinBox, QTextEdit,
    QTableWidget, QTableWidgetItem, QHeaderView, QStyledItemDelegate,
)

from shiboken6 import isValid

from core.ocr import ocr_document, page_needs_ocr
from core.textedit import BlockEditor, LineInfo, Paragraph, lines_on_page, paragraphs_on_page, shown_font
from core.textedit import _page_rules as page_rules
from core import chrome
from core.chrome import AllTools
from core.find_ui import FindPanel
from core.keysheet import KeySheet
from core.page_head import PageHead
from core import boxsize
from core.inlineedit import SIDE_CURSOR, BoxDrag, InlineTextEditor, LiveText
from core import textbox as TB
from core import formfield as FF
from core import cells, draw, fillin
from core.cell_ui import CellEditor
from core.draw_ui import DrawPanel
from core.textbox_ui import FieldCombo, FieldEditor, FillEditor, TextBoxEditor, TextBoxPanel
from core.background import THREADS as _BG_THREADS, left as _threads_left, run as _run
from core.annots import annot_items, delete_group, free_spot, group_of, link_group, move_annot
from core.textsel import area_sel, caret_at, line_rects, on_text, page_text, range_sel, reading_quad, sel_text, word_sel
from core.objects import (delete_object, effective_dpi, fit_rect, glance, image_objects, object_at, paste_image, photo, pixel_size,
                          place_object, render_object, resample_object, unlike)
from core.image_ui import AreaPanel, ImagePanel
from core import i18n, ocr_ui, ocrlang
from core.ocr_ui import LangRow, OcrPanel
from core import onscreen, recent, recovery, safefile, start_ui
from core import dialogs
from core.i18n import tr, trs
from core.keys import real_key, run_shortcut
from core.thaitext import FLAGS_TEXT, FLAGS_WORDS, clip_text, normalize_thai
from core.paths import app_dir, find_tessdata, find_tesseract_exe
from core import area as areas, pagetools
from core.blackout import LEFT, black_out
from core.dialogs import (IMAGE_FILTER, HeaderFooterDialog, ImagesDialog, SecurityDialog, StampDialog,
                          WatermarkDialog, ask_password, ask_pdf_name, lost_note)
from core.repair import OpenResult, open_pdf, save_clean, unlock
from core.shrink import shrink
from core.pagetree import brought_in, copy_pages, fix_tree, insert_file, insert_pages, on_page, remove_pages, select_pages
from core.upright import leaning_text, seen, upright, upright_paras

APP_NAME = "PDFThai"
HISTORY_MAX = 30   # จำนวนขั้นที่ย้อนกลับได้ต่อไฟล์
HISTORY_MB = 600   # และรวมไม่เกินเท่านี้ต่อไฟล์ (ทุกขั้นเก็บทั้งไฟล์: สแกน 60 MB × 30 ขั้น = 1.8 GB) แต่ย้อนได้อย่างน้อย 5 ขั้น
from core._version import VERSION
# สถานะบอกด้วยข้อความเสมอ (ไม่ใช้สีอย่างเดียว)
LAYER_TXT = {"front": "อยู่หน้าข้อความ", "back": "อยู่หลังข้อความ", None: "ไม่ทับข้อความ"}
TAG_OK, TAG_WARN, TAG_ERR, TAG_INFO = "[สำเร็จ]", "[เตือน]", "[ผิดพลาด]", "[ข้อมูล]"
HIT_PEN = chrome.paper("hit")
COMMENT_MODES = ("highlight", "underline", "strike", "comment", "note", "arrow", "line", "rect", "ellipse", "pen", "check", "cross")
IMAGES_MAX = 20                                          # วาง/แทรกรูปได้ครั้งละกี่รูป
AREA_WIDTHS = (0.25, 0.5, 0.75, 1, 1.5, 2, 3, 4.5, 6)    # ความหนาเส้น (pt) ในเมนูคลิกขวา
EDIT_CONTENT = ("level", "edittext", "fillblank", "parmove", "pardelete", "objmove", "objdelete", "objlayer", "objreplace", "objocr", "pageocr")
TEXT_MARK_MODES = ("highlight", "underline", "strike")   # ลากเลือกข้อความด้วยเคอร์เซอร์ตัว I
DRAW_MODES = ("check", "cross", "arrow", "line", "rect", "ellipse", "pen")


def ann_name(it) -> str:
    """ชื่อของคอมเมนต์ที่เลือก (รูปวาดบอกเป็นชนิดที่วาด เช่น ลูกศร กากบาท)."""
    return draw.NAMES[it.look.what] if it.look is not None else ANN_TYPES.get(it.kind, it.kind)


def annot_name(page, a) -> str:
    """ชื่อเดียวกัน อ่านจากคอมเมนต์ในไฟล์."""
    got = draw.read(page, a)
    return draw.NAMES[got.what] if got is not None else ANN_TYPES.get(a.type[1], a.type[1])


def area_name(got) -> str:
    """ชื่อของที่เลือกในโหมดแก้ไข."""
    return {"area": "พื้นที่", "line": "เส้น"}.get(got.what, "กล่อง")


def area_text(got) -> str:
    """ในพื้นที่ที่เลือกมีอะไรบ้าง เป็นตัวหนังสือ."""
    c = got.count
    parts = [f"{name} {c[k]}" for k, name in (("box", "กล่อง"), ("line", "เส้น"), ("text", "ข้อความ (บรรทัด)"), ("image", "รูป"), ("note", "คอมเมนต์"), ("field", "ช่องฟอร์ม"), ("link", "ลิงก์")) if c.get(k)]
    if got.what != "area":
        return f"เส้นหนา {got.width:.4g} pt" if got.width else "ไม่มีเส้นขอบ"
    return " • ".join(parts + (["ส่วนของภาพสแกน"] if got.photo else [])) or "ของที่มองไม่เห็น"


# สีไฮไลต์: มีชื่อสีกำกับเสมอ (ไม่มีส้ม/แดง — แยกจากกันยากสำหรับผู้ที่ตาบอดสี)
HL_COLORS = [("เหลือง", (1, 0.92, 0.25)), ("เขียว", (0.55, 0.92, 0.45)), ("ฟ้า", (0.5, 0.82, 1)),
             ("ชมพู", (1, 0.62, 0.86)), ("ม่วง", (0.78, 0.66, 1))]
HL = {"name": HL_COLORS[0][0], "rgb": HL_COLORS[0][1]}   # สีไฮไลต์ที่ใช้ล่าสุด
# สีคอมเมนต์: ชื่อสีเป็นตัวหนังสือเสมอ (ไม่ใช้สีอย่างเดียวบอกความหมาย)
ANN_COLORS = [("แดง", (0.85, 0, 0)), ("น้ำเงิน", (0, 0.3, 0.9)), ("ดำ", (0, 0, 0)), ("เขียว", (0, 0.55, 0.2)),
              ("ม่วง", (0.5, 0.1, 0.7))]
NOTE_W = 200.0                   # กล่อง 'ขีดฆ่า + คอมเมนต์' ตอนสร้าง: กว้างตามข้อความ ไม่เกินเท่านี้ (pt) — ลากขยายต่อได้
ANN_WIDTHS = [("บาง 1 pt", 1.0), ("กลาง 2 pt", 2.0), ("หนา 3 pt", 3.0)]
ANN_TYPES = {"Highlight": "ไฮไลต์", "Underline": "ขีดเส้นใต้", "StrikeOut": "ขีดฆ่า", "Squiggly": "เส้นหยัก",
             "Text": "โน้ต", "FreeText": "กล่องข้อความ", "Line": "เส้น/ลูกศร", "Square": "กรอบสี่เหลี่ยม",
             "Circle": "วงรี", "Ink": "ปากกา", "Polygon": "รูปหลายเหลี่ยม", "PolyLine": "เส้นหลายช่วง",
             "Stamp": "ตรา", "FileAttachment": "ไฟล์แนบ", "Caret": "แทรกข้อความ", "Sound": "เสียง"}        # กรอบผลค้นหา: น้ำเงิน
SEL_PEN = chrome.paper("ink")         # กรอบที่กำลังลาก: ดำเส้นประ
MODES = {
    "pointer": "ชี้ (เครื่องมือหลัก) — ชี้ที่ตัวอักษร = เคอร์เซอร์ I ลากคลุมเพื่อเลือกข้อความ • ลากจากที่ว่าง = เลือกพื้นที่ "
               "(Ctrl+ลาก = เลือกพื้นที่ทับข้อความ) • ดับเบิลคลิก = เลือกคำ • คลิกคอมเมนต์/กล่องข้อความ = เลือก/ลากย้าย, Delete = ลบ",
    "area": "เลือกพื้นที่ — ลากกรอบคลุมส่วนที่ต้องการ แล้วเลือกคำสั่งจากแถบที่ขึ้นมา (Ctrl+C = คัดลอก)",
    "select": "เลือกข้อความ — ลากคลุมข้อความ แล้วเลือกคำสั่งจากแถบที่ขึ้นมา (Ctrl+C = คัดลอก, ดับเบิลคลิก = เลือกคำ)",
    "edittext": "แก้ไข — คลิกข้อความ = แก้ (Ctrl+Enter = ตกลง) • ลากคลุมพื้นที่ = เลือกทั้งกล่องพร้อมข้อความ • คลิกเส้น/กรอบ/รูป = เลือก "
                "• ลากขอบกรอบข้อความ = ย้าย • Delete = ลบ • คลิกขวา = เมนู",
    "highlight": "ไฮไลต์ — ลากคลุมข้อความ",
    "underline": "ขีดเส้นใต้ — ลากคลุมข้อความ",
    "strike": "ขีดฆ่า — ลากคลุมข้อความ",
    "comment": "คอมเมนต์ (กล่องข้อความ) — คลิกบนหน้าแล้วพิมพ์ได้เลย (ลากกรอบ = กำหนดความกว้าง) • ลากกล่อง = ย้าย • ฟอนต์/ขนาด/เส้นกรอบ/พื้นหลัง ปรับที่แผงขวา",
    "arrow": "ลูกศร — ลากจากหางไปหัวลูกศร",
    "line": "เส้นตรง — ลากจากจุดเริ่มไปจุดจบ",
    "rect": "กรอบสี่เหลี่ยม — ลากกรอบ",
    "ellipse": "วงรี/วงกลม — ลากกรอบ",
    "pen": "ปากกา — ลากเพื่อวาดอิสระ",
    "check": "เครื่องหมายถูก — คลิกตรงที่ต้องการ (บนช่อง □ ○ ของแบบฟอร์ม = พอดีช่อง) หรือลากกำหนดขนาด",
    "cross": "กากบาท — คลิกตรงที่ต้องการ (บนช่อง □ ○ ของแบบฟอร์ม = พอดีช่อง) หรือลากกำหนดขนาด",
    "note": "โน้ต — คลิกตำแหน่งที่ต้องการ",
    "textbox": "เพิ่มข้อความ — คลิกตรงไหนก็ได้แล้วพิมพ์เลย (ลากกรอบ = กำหนดความกว้าง) • คลิกที่อื่น = เสร็จ • ย้าย/ลบทีหลัง: เครื่องมือแก้ไข → ลากขอบกรอบ / Delete",
    "redact": "ปิดทับข้อมูลลับ — ลากคลุมส่วนที่ต้องการลบถาวร",
    "stamp": "วางลายเซ็น/ตรายาง — คลิกตำแหน่ง หรือลากกรอบกำหนดขนาด (Esc เพื่อหยุด)",
}


# หน้าตาโปรแกรม: สว่าง เรียบ ปุ่มที่เลือกอยู่ = กรอบหนา + ตัวหนา (ไม่ใช้สีอย่างเดียวบอกสถานะ)


# ---------------------------------------------------------------- OCR worker
class OcrWorker(QThread):
    """OCR ทั้งไฟล์ หนึ่งหรือหลายไฟล์ (ทุกแท็บ) — ทำบนสำเนา ผลนำไปวางในเธรดหลักเมื่อเสร็จ."""
    progressed = Signal(int, int, int, float)      # หน้าที่เสร็จ, ทั้งหมด, ไฟล์ที่กำลังอ่าน, สัดส่วนงาน 0-1
    finished_ok = Signal(list)                     # ต่อไฟล์: dict(reads, done) | dict(out, log, done)
    failed = Signal(str)

    def __init__(self, datas, tessdata, exe, langs=None, again=False, page=None):
        """langs = ภาษาต่อไฟล์, again = อ่านซ้ำหน้าที่เคยอ่านแล้ว, page = datas เป็นสำเนาของหน้านี้หน้าเดียว."""
        super().__init__()
        self.datas, self.tessdata, self.exe = datas, tessdata, exe
        self.langs, self.again, self.page = langs or [ocrlang.AUTO] * len(datas), again, page
        self.cancel = False
        from core.ocr import OcrJob
        self.job = OcrJob()

    def stop(self):
        self.cancel = True
        self.job.stop()

    def run(self):
        from core.ocr import read_pages
        try:
            docs = [pymupdf.open("pdf", b) for b in self.datas]; self.datas = []      # อ่านเสร็จแล้วสำเนาทุกไฟล์ไม่ค้างในแรม
            if self.exe:
                cb = lambda *a: (self.progressed.emit(*a), not self.cancel)[1]
                res = read_pages(docs, self.tessdata, self.exe, self.langs, progress=cb, job=self.job, again=self.again)
                self.finished_ok.emit([{"reads": r, "done": len(r) == d.page_count, "lang": k, "again": self.again, "page": self.page}
                                       for d, r, k in zip(docs, res, self.langs)])
                return
            total, base, out = sum(d.page_count for d in docs), 0, []     # สำรอง: ไม่มี tesseract.exe
            for k, d in enumerate(docs):
                cb = lambda i, n, m, k=k, b=base: (self.progressed.emit(b + i, total, k, (b + i) / total), not self.cancel)[1]
                o, _text, log = ocr_document(d, self.tessdata, None, self.langs[k], progress=cb)
                out.append({"out": o, "log": log, "done": not self.cancel})
                base += d.page_count
            self.finished_ok.emit(out)
        except Exception as e:
            self.failed.emit(str(e))


class PageOcrWorker(QThread):
    """OCR หน้าเดียวเบื้องหลัง (โหมดแก้ไขบนหน้าสแกน) — ส่งภาพเข้า ได้บรรทัดข้อความออก."""
    done = Signal(object, int, list, str)     # แท็บ, หน้า, บรรทัด, ข้อผิดพลาด

    def __init__(self, st, index, png, tessdata, exe):
        super().__init__()
        self.st, self.index, self.png, self.tessdata, self.exe = st, index, png, tessdata, exe
        self.lang, self.step = st.language, st.step
        from core.ocr import OcrJob
        self.job = OcrJob()

    def run(self):
        from core.ocr import ocr_png_lines
        self.job.begin()
        try:
            self.done.emit(self.st, self.index, ocr_png_lines(self.png, self.tessdata, self.exe, self.lang), "")
        except Exception as e:
            self.done.emit(self.st, self.index, [], str(e))


class ObjOcrWorker(QThread):
    """OCR รูปในหน้า (แปลงตัวอักษรในรูปเป็นข้อความ) ทีละรูปในเธรดแยก — ภาพเรนเดอร์มาจากเธรดหลักแล้ว."""
    step = Signal(int)                 # เริ่มรูปที่ k
    done = Signal(list, list)          # ผล, ข้อผิดพลาด

    def __init__(self, jobs, exe, tessdata, lang=ocrlang.AUTO):
        super().__init__()
        self.jobs, self.exe, self.tessdata, self.cancel, self.lang = jobs, exe, tessdata, False, lang

    def run(self):
        from core import scan2text
        out, errs = [], []
        for k, (pix, ob) in enumerate(self.jobs):
            if self.cancel:
                break
            self.step.emit(k)
            try:
                ot = scan2text.recognize_pix(pix, ob, self.exe, self.tessdata, self.lang)
                if ot and ot.segments:
                    out.append(ot)
            except Exception as ex:
                errs.append(str(ex))
        self.done.emit(out, errs)


class ImageOcrWorker(QThread):
    """หน้าผสม: อ่านรูปที่มีตัวหนังสือ (หัวจดหมาย ฯลฯ) ทีละรูปเบื้องหลัง — ภาพเรนเดอร์มาจากเธรดหลักแล้ว."""
    done = Signal(object, int, list, str)     # แท็บ, หน้า, [(กรอบรูป, บรรทัด)], ข้อผิดพลาด

    def __init__(self, st, index, jobs, tessdata, exe):
        super().__init__()
        self.st, self.index, self.jobs, self.tessdata, self.exe = st, index, jobs, tessdata, exe
        self.cancelled, self.lang, self.step = False, st.language, st.step
        from core.ocr import OcrJob
        self.job = OcrJob()

    def run(self):
        from core.ocr import ocr_image_lines
        self.job.begin()
        out, err = [], ""
        for pix, rect in self.jobs:
            if self.cancelled:
                break
            try:
                lines = ocr_image_lines(pix, rect, self.tessdata, self.exe, self.lang)
                if lines:
                    out.append((rect, lines))
            except Exception as e:
                err = str(e)
        self.done.emit(self.st, self.index, out, err)


class OcrEta:
    """ประมาณเวลา OCR จากครั้งก่อน (วินาทีต่อล้านพิกเซล) — Tesseract ไม่บอกความคืบหน้าภายในหน้า
    จึงใช้เวลาที่ผ่านไปเทียบกับที่คาด แสดงเป็น '~%' (ไม่เกิน 99% จนกว่าจะเสร็จจริง)."""
    KEY = "ocr_s_per_mp"

    @staticmethod
    def rate() -> float:
        try:
            return max(0.05, float(i18n._load().get(OcrEta.KEY, 0.9)))
        except Exception:
            return 0.9

    @staticmethod
    def expect(mp: float) -> float:
        return max(1.5, OcrEta.rate() * mp + 0.8)

    @staticmethod
    def learn(mp: float, secs: float):
        if mp <= 0.05 or secs <= 0:
            return
        r = 0.6 * OcrEta.rate() + 0.4 * (max(0.0, secs - 0.8) / mp)
        i18n.put(**{OcrEta.KEY: round(r, 3)})

    @staticmethod
    def frac(elapsed: float, expected: float) -> float:
        """0..0.99: เส้นตรงถึง 90% ตามเวลาที่คาด แล้วค่อยๆ ขยับ (ช้ากว่าที่คาดก็ยังขยับ ไม่ดูค้าง)."""
        import math
        x = elapsed / max(expected, 0.1)
        return 0.9 * x if x < 1 else 0.9 + 0.09 * (1 - math.exp(-(x - 1) * 1.5))

    @staticmethod
    def page_mp(page, dpi=300) -> float:
        return page.rect.width / 72 * dpi * page.rect.height / 72 * dpi / 1e6


# ---------------------------------------------------------------- page view
def _dpr(w) -> float:
    """สเกลจอของ Windows (125% = 1.25): วาดหน้า PDF ที่ความละเอียดจริงของจอ ไม่ให้ภาพถูกยืดจนเบลอ."""
    try:
        return max(1.0, float(w.devicePixelRatioF()))
    except Exception:
        return 1.0


def _pix_to_qpixmap(pix, dpr: float = 1.0) -> QPixmap:
    img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
    pm = QPixmap.fromImage(img)
    pm.setDevicePixelRatio(dpr)
    return pm


def _crop(pm: QPixmap, r) -> QPixmap:
    """ตัดภาพบางส่วน (r เป็นพิกัดบนจอ) — คำนึงถึงสเกลจอ."""
    d = pm.devicePixelRatio()
    out = pm.copy(QRectF(r.x() * d, r.y() * d, r.width() * d, r.height() * d).toAlignedRect())
    out.setDevicePixelRatio(d)
    return out


class PageWidget(QLabel):
    def __init__(self, viewer: "DocViewer", index: int):
        super().__init__()
        self.viewer, self.index = viewer, index
        self.rendered_zoom = None
        self.drag_start: QPoint | None = None
        self.drag_rect: QRect | None = None
        self.obj_drag: dict | None = None
        self.drag_end = None
        self.drag_path: list = []
        self.last_pt: pymupdf.Point | None = None   # กำลังลากรูป: {"obj", "kind": move|tl|tr|bl|br, "start", "orig", "cur", "pix"}
        self.text_anchor: int | None = None          # กำลังลากเลือกข้อความ: ตำแหน่งเริ่ม
        self.ann_drag: dict | None = None            # กำลังลากย้ายคอมเมนต์: {"item", "start", "orig", "cur", "pix"}
        self.ann_resize: dict | None = None          # กำลังย่อ-ขยายกล่องข้อความ: {"item", "key", "start", "orig", "cur"}
        self.para_size: dict | None = None           # กำลังลากลูกศรปรับขนาดกรอบข้อความ: {"para", "side", "start", "live": BoxDrag | None}
        self._grip = None                            # เมาส์ชี้ลูกศรด้านไหนของกรอบ (l r t b)
        self.para_drag: dict | None = None           # กำลังลากขอบกรอบข้อความ (โหมดแก้ไข): {"para", "start", "orig", "cur", "pix"}
        self.band: dict | None = None                # กำลังลากคลุมพื้นที่ (โหมดแก้ไข): {"start", "cur" ยังไม่ลาก = None, "text": ย่อหน้าที่กดลงไป}
        self._mouse_at = None                        # ตำแหน่งเมาส์ล่าสุดที่คิดไปแล้ว
        self.setAlignment(Qt.AlignCenter)
        self.setFocusPolicy(Qt.ClickFocus)
        self.setMouseTracking(True)

    # พิกัดหน้าจอ -> พิกัด PDF
    def to_pdf(self, pt: QPoint) -> pymupdf.Point:
        page = self.viewer.doc[self.index]
        z = self.viewer.zoom
        return pymupdf.Point(pt.x() / z, pt.y() / z) * page.derotation_matrix

    def to_pdf_rect(self, r: QRect) -> pymupdf.Rect:
        a, b = self.to_pdf(r.topLeft()), self.to_pdf(r.bottomRight())
        return pymupdf.Rect(a, b).normalize()

    def mousePressEvent(self, e):
        mode = self.viewer.mode; self._mouse_at = e.position()
        if e.button() == Qt.MiddleButton:   # กดล้อเมาส์ค้างแล้วลาก = มือจับเลื่อนหน้า
            self.viewer.pan_start(e.globalPosition(), self); e.accept(); return
        typing = self._typing()
        if typing is not None and e.button() == Qt.LeftButton and typing.grab(e.position()):      # ลูกศรของกรอบที่กำลังพิมพ์อยู่: ปรับขนาด ไม่ใช่ตกลง
            typing.edit.setFocus(); return
        field = self.viewer.inline_active() and getattr(self.viewer.inline, "kind", "") == "field"
        fill = self.viewer.inline_active() and isinstance(self.viewer.inline, FillEditor)
        if self.viewer.finish_inline():  # คลิกที่อื่นระหว่างแก้ข้อความ = ตกลง
            pt = self.to_pdf(e.position().toPoint())
            if not (field and self.viewer.widget_at(self.index, pt) is not None or fill and self.viewer.hole_at(self.index, pt) is not None):
                if mode == "edittext" and e.button() == Qt.LeftButton:      # กดค้างแล้วลากต่อ = คลุมพื้นที่
                    self.band = {"start": e.position(), "cur": None, "text": None, "quiet": True}
                return                    # กรอกฟอร์ม: คลิกช่องอื่น = ไปช่องนั้นเลย ไม่ต้องคลิกซ้ำ
        held = self.viewer.selected_obj(self.index) if mode == "edittext" and e.button() == Qt.LeftButton else None
        if isinstance(held, areas.Picked) and held.what == "area" and (kind := self._obj_hit(held, e.position())):      # พื้นที่ที่เลือกอยู่: จับทั้งพื้นที่ก่อนของข้างใน (ช่องฟอร์ม ข้อความ)
            self.setFocus(); return self._grab(held, kind, e.position())
        field = None
        if e.button() == Qt.LeftButton and mode in ("select", "area", "pointer", "edittext"):
            pt = self.to_pdf(e.position().toPoint())
            it, k = self._ann_handle_at(e.position())
            if self.viewer.widget_at(self.index, pt) is not None and not (
                    mode == "edittext" and self._field_text_edge(e.position(), pt)):
                field = pt
            if field is not None and not k:
                if it is not None and it.look is None and it.hit(pt, 0):      # กล่องคอมเมนต์ที่เลือกอยู่ทับช่อง: ลาก = ย้ายกล่อง, คลิกเฉยๆ = เหมือนคลิกช่อง
                    r = self.disp_rect(it.box)
                    self.ann_drag = {"item": it, "start": e.position(), "orig": r, "cur": QRectF(r), "pix": _crop(self.pixmap(), r) if self.pixmap() else None, "field": pt}
                    return
                self.viewer.request_action.emit("form", self.index, pymupdf.Rect(pt, pt))
                return
        if e.button() != Qt.LeftButton:
            return super().mousePressEvent(e)
        self.setFocus()
        if mode in ("select", "area", "pointer", "comment", "edittext") or mode in DRAW_MODES:   # คลิกบนคอมเมนต์ = เลือก (กล่องข้อความ/โน้ต/รูปวาด ลากย้ายได้)
            it, k = self._ann_handle_at(e.position())
            if k:   # จุดจับที่มุม/ขอบของที่เลือก = ย่อ-ขยาย
                r = self.disp_rect(it.look.frame if it.look else it.box)
                self.ann_resize = {"item": it, "key": k, "start": e.position(), "orig": r, "cur": QRectF(r), "field": field}      # field: จุดจับทับช่องฟอร์ม คลิกเฉยๆ = คลิกช่อง
                if it.look is not None:
                    self.ann_resize["ends"] = [self._to_disp(q) for q in it.look.ends or ()]
                return
        if mode in DRAW_MODES:                  # ชิ้นที่เลือกอยู่: ลากย้ายได้เลย; ที่อื่น = วาดชิ้นใหม่
            it = self.viewer.selected_ann(self.index)
            if it is not None and it.grabbed(self.to_pdf(e.position().toPoint()), self.viewer.zoom):
                r = self.disp_rect(it.box)
                self.ann_drag = {"item": it, "start": e.position(), "orig": r, "cur": QRectF(r), "pix": _crop(self.pixmap(), r) if self.pixmap() else None}
                return
            self.viewer.select_ann(None)
        if mode in ("select", "area", "pointer", "comment", "edittext"):
            it = self._box_at(self.to_pdf(e.position().toPoint())) if mode == "edittext" \
                else self.viewer.annot_at(self.index, self.to_pdf(e.position().toPoint()))
            if it is not None:
                self.viewer.clear_sel()
                if mode == "edittext":
                    self.viewer.select_obj(None); self.viewer.select_para(None)
                self.viewer.select_ann(self.index, it.xref)
                if mode == "pointer" and not it.movable:   # ไฮไลต์/ขีดฆ่าทับข้อความ: คลิก = เลือกคอมเมนต์, ลาก = เลือกข้อความใต้
                    ptx = self.viewer.ptext(self.index)
                    pt = self.to_pdf(e.position().toPoint())
                    if on_text(ptx, pt, 3):
                        self.text_anchor = caret_at(ptx, pt)
                    return
                if it.movable:
                    r = self.disp_rect(it.box)
                    self.ann_drag = {"item": it, "start": e.position(), "orig": r, "cur": QRectF(r),
                                     "pix": _crop(self.pixmap(), r) if self.pixmap() else None}
                elif mode == "comment" and it.kind == "FreeText":
                    self.ann_drag = {"item": it, "start": e.position(), "orig": self.disp_rect(it.box),
                                     "cur": self.disp_rect(it.box), "pix": None}
                return
            self.viewer.select_ann(None)
        if mode in ("select", "area", "pointer") or mode in TEXT_MARK_MODES:
            self.viewer.clear_sel()
            pt = self.to_pdf(e.position().toPoint())
            ptx = self.viewer.ptext(self.index)
            force_area = bool(e.modifiers() & Qt.ControlModifier)   # ชี้ + Ctrl ลาก = กรอบพื้นที่แม้เริ่มบนตัวอักษร
            if mode == "select" or (mode in TEXT_MARK_MODES and on_text(ptx, pt, 4)) \
                    or (mode == "pointer" and not force_area and on_text(ptx, pt, 3)):
                self.text_anchor = caret_at(ptx, pt)
                if self.text_anchor is not None:
                    return
            if mode == "select":
                return
            # เลือกพื้นที่ / หน้าสแกนที่ไม่มีข้อความ: ลากกรอบ
        if mode == "edittext":
            pos = e.position()
            sel = self.viewer.selected_obj(self.index)
            if not (isinstance(sel, areas.Picked) and self._obj_hit(sel, pos)) and not self._level(pos):      # พื้นที่/กล่องที่เลือกไว้ทำงานบนหน้าที่หมุนได้เลย
                return
            pt = self.to_pdf(pos.toPoint())
            sel = self.viewer.selected_obj(self.index)
            kind = self._obj_hit(sel, pos) if sel else None
            loose = kind in (None, "move") and not (kind and isinstance(sel, areas.Picked))      # กล่อง/เส้นที่เลือกอยู่มาก่อนขอบของข้อความ
            if kind is None and (cell := self.viewer.cell_at(self.index, pt)) is not None:      # ช่อง □ ○ ในแบบฟอร์ม: ปล่อยเมาส์ = พิมพ์ลงช่องนั้น, ลากต่อ = คลุมพื้นที่
                self.viewer.select_obj(None); self.viewer.select_para(None)
                mark = cells.mark_in(cell, self.viewer.annots_on(self.index))
                if mark is not None:            # มีเครื่องหมายแล้ว: เลือกเครื่องหมายนั้น
                    return self.viewer.select_ann(self.index, mark.xref)
                self.band = {"start": pos, "cur": None, "text": None, "cell": pt}
                return
            loose = loose and not (kind is None and self._cell_line(pos))
            grip = self.para_grip(pos) if loose else None
            if grip is not None:      # ลูกศรกึ่งกลางขอบ: ปรับขนาดกรอบ (คลิกเฉยๆ = เลือกกล่อง เหมือนคลิกขอบ)
                if self.viewer.selected_para(self.index) is not grip[0]:
                    self.viewer.select_para(None)
                self.viewer.select_obj(None)
                self.para_size = {"para": grip[0], "side": grip[1], "start": pos, "live": None}
                self.update()
                return
            pa_edge = self.para_edge(pos) if loose else None
            if pa_edge is None or self.viewer.selected_para(self.index) is not pa_edge:
                self.viewer.select_para(None)
            if pa_edge is not None:   # ขอบกรอบข้อความ: ลากย้าย (คลิกเฉยๆ = เลือกกล่อง → Delete ลบได้)
                self.viewer.select_obj(None)
                r = self.para_frame(pa_edge)
                self.para_drag = {"para": pa_edge, "start": pos, "orig": r, "cur": QRectF(r),
                                  "pix": _crop(self.pixmap(), r) if self.pixmap() else None}
                self.update()
                return
            if kind is None and self.viewer.hole_at(self.index, pt) is not None:      # จุดไข่ปลาในแบบฟอร์ม: พิมพ์ลงช่องนั้น
                self.viewer.select_obj(None)
                self.viewer.request_action.emit("fillblank", self.index, pymupdf.Rect(pt, pt))
                return
            if kind is None:  # ข้อความมาก่อน ถ้าไม่ได้คลิกบนรูปที่เลือกอยู่
                pa = self.viewer.para_at(self.index, pt)
                ob = None if pa else self.viewer.obj_at(self.index, pt)
                if ob is None:                       # ข้อความ = แก้เลย, ที่ว่าง/เส้น = รอดูว่าคลิกหรือลาก
                    self.viewer.select_obj(None)
                    self.band = {"start": pos, "cur": None, "text": pa}
                    if pa:
                        self.viewer.request_action.emit("edittext", self.index, pymupdf.Rect(pt, pt))
                    return
                self.viewer.select_obj(self.index, ob.rect)
                sel, kind = ob, "move"
            self.setFocus()
            return self._grab(sel, kind, pos)
        if mode == "note":
            self.viewer.request_action.emit("note", self.index, pymupdf.Rect(self.to_pdf(e.position().toPoint()), self.to_pdf(e.position().toPoint())))
            return
        self.drag_start = e.position().toPoint()
        self.drag_end = self.drag_start
        self.drag_rect = QRect(self.drag_start, self.drag_start)
        self.drag_path = [self.drag_start]

    def mouseMoveEvent(self, e):
        self._mouse_at = e.position()
        if self.viewer.panning:
            self.viewer.pan_move(e.globalPosition()); return
        mode = self.viewer.mode
        pt = self.to_pdf(e.position().toPoint())
        self.last_pt = pt
        if self.para_size is not None:
            return self._size_move(e.position())
        if self.band is not None:
            if e.buttons() & Qt.LeftButton or e.type() != QEvent.MouseMove:
                return self._band_move(e.position())
            self.band = None; self.update()
        typing = self._typing()
        if typing is not None:
            if typing.held:
                return typing.pull(e.position())
            k = None if e.buttons() else typing.side_at(e.position())
            if k:
                self.setCursor(SIDE_CURSOR[k]); return
        if self.ann_drag is not None:
            d = self.ann_drag
            d["cur"] = d["orig"].translated(e.position().x() - d["start"].x(), e.position().y() - d["start"].y())
            self.update()
            return
        if self.ann_resize is not None and self.ann_resize["item"].look is not None:
            self._pull_drawn(e.position(), bool(e.modifiers() & Qt.ShiftModifier)); return
        if self.ann_resize is not None:
            d = self.ann_resize
            at = QPointF(min(max(e.position().x(), 0), self.width()), min(max(e.position().y(), 0), self.height()))      # ไม่เลยขอบกระดาษ: ขอบกล่องที่อยู่นอกหน้าลากกลับไม่ได้
            dx, dy = at.x() - d["start"].x(), at.y() - d["start"].y()
            o, k, z = d["orig"], d["key"], self.viewer.zoom
            L, T, R, B = o.left(), o.top(), o.right(), o.bottom()
            if "l" in k:
                L = min(L + dx, R - TB.MIN_W * z)
            if "r" in k:
                R = max(R + dx, L + TB.MIN_W * z)
            if "t" in k:
                T = min(T + dy, B - 14 * z)
            if "b" in k:
                B = max(B + dy, T + 14 * z)
            d["cur"] = QRectF(QPointF(L, T), QPointF(R, B))
            self.update()
            return
        got = self.viewer.selected_obj(self.index) if mode == "edittext" and self.obj_drag is None and self.para_drag is None and typing is None else None
        if isinstance(got, areas.Picked) and got.what == "area" and (k := self._obj_hit(got, e.position())):      # ในพื้นที่ที่เลือก: จับทั้งพื้นที่
            if self.viewer.hover or self.viewer.edge_hover:
                self.viewer.hover = self.viewer.edge_hover = self._grip = None; self.update()
            self._point_hole(None); self.setCursor({"move": Qt.SizeAllCursor, **self.HANDLE_CURSOR}[k]); return
        if (mode in ("select", "area", "pointer", "comment", "edittext") or mode in DRAW_MODES) and self.drag_start is None and self.text_anchor is None \
                and self.para_drag is None and self.obj_drag is None:
            it, k = self._ann_handle_at(e.position())
            if k:
                self.setCursor(self.HANDLE_CURSOR.get(k, Qt.CrossCursor))
                return
            if mode in DRAW_MODES:
                it = self.viewer.selected_ann(self.index)
                self._point_hole(pt if mode in self.CELL_TOOLS else None)
                self.setCursor(Qt.SizeAllCursor if it is not None and it.grabbed(pt, self.viewer.zoom) else Qt.CrossCursor)
                return
            if mode == "edittext" and not self.viewer.inline_active() and self._box_at(pt) is not None:   # กล่องข้อความ: คลิก = แก้, ลาก = ย้าย
                if self.viewer.hover or self.viewer.edge_hover:
                    self.viewer.hover = self.viewer.edge_hover = None; self.update()
                self.setCursor(Qt.SizeAllCursor)
                return
            if mode == "comment":
                it = self.viewer.annot_at(self.index, pt)
                self.setCursor(Qt.SizeAllCursor if it is not None else Qt.CrossCursor)
                return
        if self.para_drag is not None:
            d = self.para_drag
            d["cur"] = d["orig"].translated(e.position().x() - d["start"].x(), e.position().y() - d["start"].y())
            self.update()
            return
        if mode in ("select", "area", "pointer") and self.drag_start is None and self.text_anchor is None:
            it = self.viewer.annot_at(self.index, pt)
            if it is not None:
                self.setCursor(Qt.SizeAllCursor if it.movable else Qt.PointingHandCursor)
                return
            if mode == "pointer":   # ชี้อัจฉริยะ: ตัวอักษร = I, ช่องฟอร์ม = มือ, ที่ว่าง = ลูกศร (ลากได้กรอบพื้นที่)
                if self.viewer.widget_at(self.index, pt) is not None:
                    self.setCursor(Qt.PointingHandCursor)
                elif not (e.modifiers() & Qt.ControlModifier) and on_text(self.viewer.ptext(self.index), pt, 3):
                    self.setCursor(Qt.IBeamCursor)
                else:
                    self.setCursor(Qt.ArrowCursor)
                return
        if self.text_anchor is not None:
            b = caret_at(self.viewer.ptext(self.index), pt)
            if b is not None:
                rs = range_sel(self.viewer.ptext(self.index), self.text_anchor, b)
                if rs and self.viewer.sel_ann and self.viewer.sel_ann[0] == self.index:
                    self.viewer.select_ann(None)    # เริ่มลากเลือกข้อความจากบนไฮไลต์ = เลิกเลือกไฮไลต์
                self.viewer.set_sel(self.index, rs)
            return
        if mode == "textbox" and self.drag_start is None:
            self._point_hole(pt)
        if mode in ("select", "area") or mode in TEXT_MARK_MODES:
            if self.drag_start is None:
                if mode in ("select", "area") and self.viewer.widget_at(self.index, pt) is not None:
                    self.setCursor(Qt.PointingHandCursor)
                elif mode == "area":
                    self.setCursor(Qt.CrossCursor)
                elif mode == "select" or on_text(self.viewer.ptext(self.index), pt, 4):
                    self.setCursor(Qt.IBeamCursor)
                else:
                    self.setCursor(Qt.CrossCursor)   # หน้าสแกน: ลากกรอบแทน
            if mode == "select":
                return
        if mode == "edittext" and not self.obj_drag and self.viewer.widget_at(self.index, pt) is not None \
                and not self._field_text_edge(e.position(), pt):
            self.viewer.edge_hover = None
            self.setCursor(Qt.IBeamCursor)       # ช่องฟอร์มในโหมดแก้ไข: คลิก = แก้ข้อความในช่อง
            return
        if self.viewer.mode == "edittext" and self.obj_drag:
            self._drag_obj(e.position(), bool(e.modifiers() & Qt.ShiftModifier))
            return
        if self.viewer.mode == "edittext":
            pos = e.position()
            sel = self.viewer.selected_obj(self.index)
            kind = self._obj_hit(sel, pos) if sel else None
            held = isinstance(sel, areas.Picked) and kind is not None
            if kind is None and not self.viewer.inline_active() and not self.viewer.para_at(self.index, self.to_pdf(pos.toPoint())) \
                    and self.viewer.obj_at(self.index, self.to_pdf(pos.toPoint())):
                kind = "move"
            free = kind in (None, "move") and not held and not self.viewer.inline_active()
            if free and kind is None and self.viewer.cell_at(self.index, pt) is not None:      # ช่อง □ ○: มาก่อนขอบของข้อความที่อยู่ติดกัน
                self.viewer.edge_hover = self._grip = None; self._point_hole(pt); self.setCursor(Qt.IBeamCursor)
                if self.viewer.hover is not None:
                    self.viewer.hover = None; self.update()
                return
            text_side = free and not (kind is None and self._cell_line(pos))
            grip = self.para_grip(pos) if text_side else None
            edge = grip[0] if grip else self.para_edge(pos) if text_side else None
            neh = (self.index, edge) if edge is not None else None
            if (grip and grip[1]) != self._grip:
                self._grip = grip and grip[1]; self.update()
            if (neh and tuple(neh[1].bbox)) != (self.viewer.edge_hover and tuple(self.viewer.edge_hover[1].bbox)):
                self.update()
            self.viewer.edge_hover = neh
            if edge is not None:
                kind = "move"
                fw = QApplication.focusWidget()
                if fw is not self and not isinstance(fw, (QLineEdit, QAbstractSpinBox, QTextEdit, QPlainTextEdit, QComboBox)):
                    self.setFocus()    # ชี้ขอบกรอบ (สี่แฉก) แล้วกด Delete ได้ทันที
            if kind is None and free and self._point_hole(pt):       # ชี้ช่องว่างในแบบฟอร์ม: บอกว่าคลิกแล้วพิมพ์ลงช่องนี้
                self.setCursor(Qt.IBeamCursor)
                if self.viewer.hover is not None:
                    self.viewer.hover = None; self.update()
                return
            self._point_hole(None)
            in_text = kind is None and self.viewer.para_at(self.index, self.to_pdf(pos.toPoint())) is not None
            drawn = kind is None and free and not in_text and self.viewer.shape_near(self.index, pt)
            self.setCursor(SIDE_CURSOR[self._grip] if grip else Qt.IBeamCursor if in_text else Qt.PointingHandCursor if drawn
                           else {None: Qt.CrossCursor, "move": Qt.SizeAllCursor, **self.HANDLE_CURSOR}[kind])
            pa = None if held else edge or self.viewer.para_at(self.index, self.to_pdf(e.position().toPoint()))
            key = (self.index, tuple(pa.frame)) if pa else None
            if key != self.viewer.hover:
                self.viewer.hover = key
                self.update()
            return
        if self.drag_start is not None:
            q = e.position().toPoint()                 # ลากเลยขอบกระดาษ = หยุดที่ขอบ (ของที่อยู่นอกหน้าจับด้วยเมาส์ไม่ได้อีก)
            self.drag_end = QPoint(min(max(q.x(), 0), self.width() - 1), min(max(q.y(), 0), self.height() - 1))
            a, b = self.drag_start, self.drag_end      # ไม่ใช้ QRect.normalized(): ลากย้อน (ขวาไปซ้าย/ล่างขึ้นบน) แล้วกรอบหดข้างละ 1 จุดจอ
            self.drag_rect = QRect(QPoint(min(a.x(), b.x()), min(a.y(), b.y())), QPoint(max(a.x(), b.x()), max(a.y(), b.y())))
            if self.viewer.mode == "pen":
                self.drag_path.append(self.drag_end)
            self.update()

    def _point_hole(self, pt):
        """ชี้ช่องว่างในแบบฟอร์มอยู่ไหม (จำไว้วาดกรอบ + ป้าย)."""
        v = self.viewer
        b = None if pt is None or v.inline_active() else v.hole_at(self.index, pt)
        was, v.hole = v.hole, None if b is None else (self.index, b)
        if (was and was[1]) is not b:
            self.update()
        return b

    def leaveEvent(self, e):
        self._point_hole(None)
        eh = self.viewer.edge_hover
        if eh and eh[0] == self.index:     # ออกจากหน้า = ไม่ได้ชี้ขอบกรอบแล้ว (Delete ไม่ลบกล่องที่ไม่ได้ชี้)
            self.viewer.edge_hover = self._grip = None
            self.update()
        super().leaveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MiddleButton and self.viewer.panning:
            self.viewer.pan_end(); return
        if e.button() == Qt.LeftButton and e.position() != self._mouse_at:     # การลากจบตรงจุดที่ปล่อย ไม่ใช่จุดสุดท้ายที่ได้ข่าวการขยับ
            self.mouseMoveEvent(e)
        if self.para_size is not None:
            if e.button() == Qt.LeftButton:
                self._size_done()
            return
        if self.band is not None and e.button() == Qt.LeftButton:
            return self._band_done()
        typing = self._typing()
        if typing is not None and typing.held and e.button() == Qt.LeftButton:
            typing.drop(); typing.edit.setFocus(); return
        if self.ann_resize is not None and self.ann_resize["item"].look is not None:
            return self._drawn_done()
        if self.ann_resize is not None:
            d, self.ann_resize = self.ann_resize, None
            c, o = d["cur"], d["orig"]
            if max(abs(c.left() - o.left()), abs(c.top() - o.top()), abs(c.right() - o.right()), abs(c.bottom() - o.bottom())) >= 2:
                z, m = self.viewer.zoom, self.viewer.doc[self.index].derotation_matrix
                a, b = pymupdf.Point(c.left() / z, c.top() / z) * m, pymupdf.Point(c.right() / z, c.bottom() / z) * m
                self.viewer.request_action.emit("annotresize", self.index,
                                                (d["item"], pymupdf.Rect(a, b).normalize(), d["key"] not in ("l", "r")))
            elif d["field"] is not None:
                self.viewer.request_action.emit("form", self.index, pymupdf.Rect(d["field"], d["field"]))
            self.update()
            return
        if self.ann_drag is not None:
            d, self.ann_drag = self.ann_drag, None
            dx, dy = d["cur"].left() - d["orig"].left(), d["cur"].top() - d["orig"].top()
            if abs(dx) >= 2 or abs(dy) >= 2:
                v = self._flat_move(dx / self.viewer.zoom, dy / self.viewer.zoom)
                self.viewer.request_action.emit("annotmove", self.index, (d["item"], v.x, v.y))
            elif "field" in d:
                self.viewer.request_action.emit("form", self.index, pymupdf.Rect(d["field"], d["field"]))
            elif self.viewer.mode in ("comment", "edittext") and d["item"].kind == "FreeText":   # คลิกกล่อง (ไม่ลาก) = แก้ข้อความ
                self.viewer.request_action.emit("annotedit", self.index, (d["item"], None, None))
            self.update()
            return
        if self.para_drag is not None:
            d, self.para_drag = self.para_drag, None
            dx, dy = d["cur"].left() - d["orig"].left(), d["cur"].top() - d["orig"].top()
            z = self.viewer.zoom
            if abs(dx) >= 2 or abs(dy) >= 2:
                self.viewer.request_action.emit("parmove", self.index, (d["para"], dx / z, dy / z))
            else:   # คลิกที่ขอบเฉยๆ = เลือกกล่อง (Delete = ลบ, ลาก = ย้าย, คลิกข้างใน = แก้ข้อความ)
                self.viewer.select_para(self.index, d["para"])
                self.viewer.request_action.emit("parselect", self.index, (d["para"],))
            self.update()
            return
        if self.text_anchor is not None:
            self.text_anchor = None
            sel = self.viewer.sel
            if not sel or sel["page"] != self.index or not sel["idx"]:
                self.viewer.clear_sel()
                return
            if self.viewer.mode in TEXT_MARK_MODES:   # เครื่องมือไฮไลต์/ขีดฆ่า ฯลฯ: ทำทันที
                self.viewer.request_action.emit(self.viewer.mode, self.index, self.viewer.sel_payload())
                self.viewer.clear_sel()
            else:
                self.viewer.show_bar()
            return
        if self.obj_drag:
            d, self.obj_drag = self.obj_drag, None
            cur, orig = d["cur"], d["orig"]
            if max(abs(cur.left() - orig.left()), abs(cur.top() - orig.top()),
                   abs(cur.right() - orig.right()), abs(cur.bottom() - orig.bottom())) >= 1.5:
                self._emit_move(d["obj"], cur)
            elif d["kind"] == "move" and isinstance(d["obj"], areas.Picked) and d["obj"].what == "area":      # คลิกเฉยๆ ในพื้นที่ที่เลือก: เลิกเลือก แล้วทำตามที่คลิก
                self.viewer.select_obj(None)
                for kind, down in ((QEvent.MouseButtonPress, Qt.LeftButton), (QEvent.MouseButtonRelease, Qt.NoButton)):
                    again = QMouseEvent(kind, d["start"], QPointF(self.mapToGlobal(d["start"])), Qt.LeftButton, down, e.modifiers())
                    (self.mousePressEvent if down else self.mouseReleaseEvent)(again)
            self.update()
            return
        if self.drag_start is None:
            return
        r, a, b, path = self.drag_rect, self.drag_start, self.drag_end, self.drag_path
        self.drag_start = self.drag_rect = None
        self.drag_path = []
        self.update()
        mode = self.viewer.mode
        if mode in DRAW_MODES and (b - a).manhattanLength() <= 6 and len(path) < 6:      # คลิก ไม่ได้ลาก
            return self.viewer.request_action.emit("drawclick", self.index, (mode, self.to_pdf(a)))
        if mode in ("line", "arrow"):
            if (b - a).manhattanLength() > 6:
                self.viewer.request_action.emit(mode, self.index, (self.to_pdf(a), self.to_pdf(b)))
            return
        if mode == "pen":
            if len(path) > 1:
                self.viewer.request_action.emit(mode, self.index, [self.to_pdf(q) for q in path])
            return
        if mode in ("area", "pointer"):
            if r and r.width() > 4 and r.height() > 4:
                area = self.to_pdf_rect(r)
                self.viewer.set_sel(self.index, area_sel(self.viewer.ptext(self.index), area), area)
                self.viewer.show_bar()
            return
        if r and self.viewer.mode == "textbox":   # เพิ่มข้อความ: คลิก = เคอร์เซอร์กะพริบตรงนั้น, ลากกว้าง = กำหนดความกว้าง
            rr = self.to_pdf_rect(r) if r.width() > 12 else pymupdf.Rect(self.to_pdf(r.topLeft()), self.to_pdf(r.topLeft()))
            hole = r.width() <= 12 and self.viewer.hole_at(self.index, rr.tl) is not None      # คลิกบนจุดไข่ปลา: พิมพ์ลงช่องนั้น
            self.viewer.request_action.emit("fillblank" if hole else "textbox", self.index, rr)
        elif r and r.width() > 4 and r.height() > 4:
            self.viewer.request_action.emit(self.viewer.mode, self.index, self.to_pdf_rect(r))
        elif r and self.viewer.mode == "comment":  # คลิกเฉยๆ = กล่องข้อความกว้างมาตรฐาน
            p = self.to_pdf(r.topLeft())
            self.viewer.request_action.emit("comment", self.index, pymupdf.Rect(p, p))
        elif r and self.viewer.mode == "stamp":  # คลิกเฉยๆ = วางขนาดมาตรฐาน
            p = self.to_pdf(r.topLeft())
            self.viewer.request_action.emit("stamp", self.index, pymupdf.Rect(p, p))

    # ---------------------------------------------------------------- ลากคลุมพื้นที่ (โหมดแก้ไข)
    def _band_move(self, pos: QPointF):
        b = self.band
        if b["cur"] is None:
            if (pos - b["start"]).manhattanLength() < 6:
                return
            if b["text"] is not None:              # กดลงบนข้อความ (เปิดช่องแก้แล้ว): ต้องลากออกนอกกรอบข้อความก่อน จึงนับว่าคลุมพื้นที่
                if self.para_frame(b["text"]).adjusted(-6, -4, 6, 4).contains(pos):
                    return
                typing = self._typing()
                if typing is None or typing.text().strip() != typing.original.strip():      # พิมพ์ไปแล้ว: ไม่ทิ้งข้อความ
                    self.band = None; return
                typing.cancel()
            self.viewer.hover = self.viewer.edge_hover = None
        full = QRectF(self.rect())
        b["cur"] = QPointF(min(max(pos.x(), full.left()), full.right()), min(max(pos.y(), full.top()), full.bottom()))
        self.setFocus(); self.setCursor(Qt.CrossCursor); self.update()

    def _band_done(self):
        b, self.band = self.band, None
        self.update()
        if b["cur"] is None:
            if b.get("cell"):
                return self.viewer.request_action.emit("fillblank", self.index, pymupdf.Rect(b["cell"], b["cell"]))
            if b["text"] is None and not b.get("quiet"):
                pt = self.to_pdf(b["start"].toPoint())
                self.viewer.request_action.emit("shapepick", self.index, pymupdf.Rect(pt, pt))
            return
        r, z = QRectF(b["start"], b["cur"]).normalized(), self.viewer.zoom
        self.viewer.request_action.emit("areapick", self.index, (pymupdf.Rect(r.left() / z, r.top() / z, r.right() / z, r.bottom() / z)
                                                                 * self.viewer.doc[self.index].derotation_matrix).normalize())

    def _level(self, pos: QPointF) -> bool:
        """จะจับข้อความ/รูปบนหน้าที่หมุนไว้: ปรับหน้าให้ตรงก่อน (หน้าตาเดิม). False = ปรับไม่ได้ (บอกบนจอแล้ว)."""
        v, pt = self.viewer, self.to_pdf(pos.toPoint())
        if v.doc[self.index].rotation and (v.para_at(self.index, pt) or v.obj_at(self.index, pt) or self.para_edge(pos) or self.para_grip(pos)):
            v.request_action.emit("level", self.index, (None,))
            return not v.doc[self.index].rotation
        return True

    def _flat_move(self, dx: float, dy: float) -> pymupdf.Point:
        """ระยะที่ลากบนจอ (pt) -> ระยะในพิกัดก่อนหมุน."""
        m = self.viewer.doc[self.index].derotation_matrix
        return pymupdf.Point(dx, dy) * m - pymupdf.Point(0, 0) * m

    # ---------------------------------------------------------------- ย้ายกลุ่มข้อความ (โหมดแก้ไข)
    def para_frame(self, pa) -> QRectF:
        """กรอบเส้นประของกลุ่มข้อความ (ตรงกับที่วาดบนจอ)."""
        return self._text_frame(pa.frame, self.viewer.doc[self.index].rotation_matrix)

    def _text_frame(self, bbox, turn) -> QRectF:
        """สูตรเดียวของกรอบข้อความบนจอ: ตอนชี้ ตอนเลือก ตอนลาก และตอนแก้ ต้องอยู่ที่เดียวกัน."""
        z, rr = self.viewer.zoom, pymupdf.Rect(bbox) * turn
        return QRectF(int(rr.x0 * z) - 3, int(rr.y0 * z) - 2, int(rr.width * z) + 6, int(rr.height * z) + 4)

    def _cell_line(self, pos: QPointF) -> bool:
        """ชี้เส้นของช่อง □ ○: มาก่อนลูกศรและขอบของข้อความข้างช่อง (ที่ซูมต่ำเขตจับกว้างจนทับเส้น) เว้นแต่ข้อความนั้นถูกเลือกไว้แล้ว."""
        v, pt = self.viewer, self.to_pdf(pos.toPoint())
        if not fillin.on_line(v.holes_on(self.index), pt.x, pt.y, min(3.0, max(1.0, 2 / v.zoom))):
            return False
        sel = v.selected_para(self.index); grip = self.para_grip(pos) if sel is not None else None
        return sel is None or not (grip and grip[0] is sel or self.para_edge(pos) is sel)

    # ---------------------------------------------------------------- ปรับขนาดกรอบข้อความ (ลูกศรกึ่งกลางขอบ 4 ด้าน)
    def _typing(self) -> InlineTextEditor | None:
        """กล่องแก้ข้อความที่เปิดอยู่บนหน้านี้."""
        ie = self.viewer.inline if self.viewer.inline_active() else None
        return ie if isinstance(ie, InlineTextEditor) and ie.pw is self else None

    def live_frame(self, live: LiveText) -> QRectF:
        """กรอบของย่อหน้าที่กำลังพิมพ์/กำลังลากขนาด: ที่เดียวกับกรอบตอนชี้."""
        turn = self.viewer.doc[self.index].rotation_matrix
        if live.opts.box or live.para.box:
            return self._text_frame(live.frame(), turn)
        fr = self.para_frame(live.para)
        return fr.united(QRectF(live.edit.geometry()).adjusted(-2, -1, 2, 1)) if isinstance(live, InlineTextEditor) else fr

    def para_grip(self, pos: QPointF):
        """ชี้ลูกศรกึ่งกลางขอบ -> (ย่อหน้า, ด้าน) หรือ None. กล่องที่เลือกอยู่มาก่อน; กล่องอื่น: ตัวหนังสือของกล่องข้างๆ มาก่อน."""
        v = self.viewer
        sel, over = v.selected_para(self.index), None
        for pa in ([sel] if sel is not None else []) + [p for p in v.paras_on(self.index) if p is not sel]:
            f = self.para_frame(pa)
            side = boxsize.side_at(f, pos.x(), pos.y()) if f.adjusted(-12, -12, 12, 12).contains(pos) else None
            if side is None:
                continue
            if pa is not sel:
                over = over or [v.text_at(self.index, self.to_pdf(pos.toPoint()))]
                if over[0] is not None and over[0] is not pa and not boxsize.lies_on(pa, over[0]):
                    continue
            return pa, side
        return None

    def _size_move(self, pos: QPointF):
        d = self.para_size
        if d["live"] is None:
            if (pos - d["start"]).manhattanLength() < 3:
                return
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                d["live"] = live = BoxDrag(self, BlockEditor(self.viewer.doc, d["para"]), d["para"], self.viewer.zoom)
            except Exception as e:
                self.para_size = None
                self.viewer.request_action.emit("parsizefail", self.index, (e,)); self.update()
                return
            finally:
                QApplication.restoreOverrideCursor()
            live.grab(d["start"], d["side"])
        d["live"].pull(pos)

    def _size_done(self):
        """ปล่อยเมาส์: ลงหน้า / ไม่ได้ลาก = เลือกกล่อง."""
        d, self.para_size = self.para_size, None
        live = d["live"]
        if live is None or not live.held[5]:
            self.viewer.select_para(self.index, d["para"])
            self.viewer.request_action.emit("parselect", self.index, (d["para"],))
        elif live.changed:
            live.end()
            self.viewer.request_action.emit("parsize", self.index, (d["para"], live.ed, live.opts))
        else:
            self._size_undo(live)
        self.update()

    def _size_undo(self, live: BoxDrag | None):
        """เลิกลาก: ภาพหน้ากลับเป็นของเดิม."""
        if live is not None:
            live.end()
            if self.viewer.doc is not None and self.index < self.viewer.doc.page_count:
                self.viewer.rerender([self.index])

    def cancel_size(self) -> bool:
        """Esc / มีคำสั่งอื่นแทรกระหว่างลาก: เลิกลาก ไม่มีอะไรเปลี่ยน."""
        d, self.para_size = self.para_size, None
        if d is None:
            return False
        self._size_undo(d["live"]); self.update()
        return True

    @staticmethod
    def _arrows(p: QPainter, f: QRectF, held: str | None = None):
        """ลูกศรชี้ออกกึ่งกลางขอบ 4 ด้าน (รูปทรงบอกทิศ ไม่ใช้สีบอก). held = ด้านที่กำลังชี้/ลาก: ใหญ่ขึ้น."""
        p.save(); p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(chrome.paper("sheet"), 1.5)); p.setBrush(QBrush(HIT_PEN))
        for k, (x, y) in boxsize.middle(f).items():
            n = 10.0 if k == held else 8.0
            dx, dy = {"l": (-1, 0), "r": (1, 0), "t": (0, -1), "b": (0, 1)}[k]
            p.drawPolygon([QPointF(x + dx * (n + 1), y + dy * (n + 1)), QPointF(x + dx + dy * n * 0.8, y + dy + dx * n * 0.8),
                           QPointF(x + dx - dy * n * 0.8, y + dy - dx * n * 0.8)])
        p.restore()

    def _field_text_edge(self, pos: QPointF, pt) -> bool:
        """ชี้ขอบกรอบของข้อความที่พิมพ์ทับช่องฟอร์มว่าง = ลากย้าย/เลือก/ปรับขนาดได้เหมือนข้อความทั่วไป."""
        pa = (self.para_grip(pos) or (self.para_edge(pos),))[0]
        return pa is not None and self.viewer.text_in_field(self.index, pt) is pa

    def para_edge(self, pos: QPointF):
        """ชี้ที่ขอบกรอบข้อความ (ไม่ใช่ข้างใน) = จับลากย้ายได้ แบบ Acrobat."""
        got = None
        for pa in self.viewer.paras_on(self.index):
            f = self.para_frame(pa)
            if not f.adjusted(-4, -4, 4, 4).contains(pos):
                continue
            bv = min(4.0, max(1.0, (f.height() - 8) / 2))
            if not f.adjusted(4, bv, -4, -bv).contains(pos):
                other = self.viewer.para_at(self.index, self.to_pdf(pos.toPoint()))
                if other is not None and other is not pa and not boxsize.lies_on(pa, other):   # บรรทัดชิดกัน: ชี้บนตัวอักษรกล่องอื่น = ตัวอักษรมาก่อน
                    continue
                if got is None or boxsize.lies_on(pa, got):      # กล่องเล็กที่วางทับกล่องใหญ่มาก่อน
                    got = pa
        return got

    # ---------------------------------------------------------------- รูปภาพ (โหมดแก้ไข)
    HANDLE = 5
    HANDLE_CURSOR = {"tl": Qt.SizeFDiagCursor, "br": Qt.SizeFDiagCursor, "tr": Qt.SizeBDiagCursor,
                     "bl": Qt.SizeBDiagCursor, "l": Qt.SizeHorCursor, "r": Qt.SizeHorCursor,
                     "t": Qt.SizeVerCursor, "b": Qt.SizeVerCursor}

    def _box_at(self, pt):
        """กล่องข้อความ (คอมเมนต์) หรือรูปวาดใต้เมาส์ หรือ None. โหมดแก้ข้อความแก้ในกล่องนั้น ไม่ใช่เนื้อหน้า
        (เส้น/กรอบ/ไฮไลต์ที่ทับข้อความไม่นับ: คลิกแล้วยังแก้ข้อความข้างใต้ได้)."""
        it = self.viewer.annot_at(self.index, pt)
        if it is None or it.kind == "FreeText":
            return it
        near = it.on_stroke(pt, 3 / self.viewer.zoom) or (self.index, it.xref) == self.viewer.sel_ann and it.grabbed(pt, self.viewer.zoom)      # คลิกบนเส้นของรูปวาด หรือชิ้นที่เลือกอยู่
        return it if near and self.viewer.para_at(self.index, pt) is None else None

    def _sel_tb(self):
        """กล่องข้อความ (เครื่องมือคอมเมนต์) ที่เลือกอยู่บนหน้านี้ หรือ None."""
        it = self.viewer.selected_ann(self.index)
        if it is None or it.kind != "FreeText" or not TB.get_style(self.viewer.doc, it.xref):
            return None
        return it

    @staticmethod
    def _box_handles(r: QRectF) -> dict:
        cx, cy = r.center().x(), r.center().y()
        return {"tl": QPointF(r.left(), r.top()), "t": QPointF(cx, r.top()), "tr": QPointF(r.right(), r.top()),
                "r": QPointF(r.right(), cy), "br": QPointF(r.right(), r.bottom()), "b": QPointF(cx, r.bottom()),
                "bl": QPointF(r.left(), r.bottom()), "l": QPointF(r.left(), cy)}

    CELL_TOOLS = ("check", "cross", "rect", "ellipse")          # เครื่องมือวาดที่คลิกบนช่อง □ ○ แล้วพอดีช่อง

    def _ann_handles(self, it) -> dict:
        """จุดจับของกล่องข้อความ/รูปวาดที่เลือก (พิกัดจอ): เส้น = หัวกับท้าย, รูปเล็ก = เฉพาะมุม (จุดกลางขอบจะเบียดจนลากย้ายไม่ได้)."""
        if it.look is None:
            return self._box_handles(self.disp_rect(it.box))
        if not it.look.sized:
            return {}
        if it.look.ends:
            return dict(zip("ab", map(self._to_disp, it.look.ends)))
        r = self._drawn_frame(it.look); h = self._box_handles(r)
        thin = [k for k, bad in ((("l", "r"), r.height() < 44), (("t", "b"), r.width() < 44)) if bad for k in k]
        return {k: c for k, c in h.items() if k not in thin}

    def _drawn_frame(self, look) -> QRectF:
        """กรอบของรูปวาดที่เลือก: รูปเล็ก (เครื่องหมายในช่อง) ห่างออกอีก จุดจับจะได้ไม่บังรูป."""
        r = self._around(self.disp_rect(look.frame)); out = 6 if min(r.width(), r.height()) < 44 and not look.ends else 0
        return r.adjusted(-out, -out, out, out)

    def _ann_handle_at(self, pos: QPointF):
        it = self.viewer.selected_ann(self.index)
        if it is None or it.look is None and self._sel_tb() is None:
            return None, None
        for k, c in self._ann_handles(it).items():
            if abs(c.x() - pos.x()) <= self.HANDLE + 2 and abs(c.y() - pos.y()) <= self.HANDLE + 2:
                return it, k
        return it, None

    def _to_disp(self, q) -> QPointF:
        q = pymupdf.Point(q) * self.viewer.doc[self.index].rotation_matrix
        return QPointF(q.x * self.viewer.zoom, q.y * self.viewer.zoom)

    def _to_flat(self, q: QPointF) -> pymupdf.Point:
        return pymupdf.Point(q.x() / self.viewer.zoom, q.y() / self.viewer.zoom) * self.viewer.doc[self.index].derotation_matrix

    def _pull_drawn(self, pos: QPointF, shift: bool):
        """กำลังลากจุดจับของรูปวาด: เส้น = ย้ายปลาย (Shift = ตรง/เอียง 45°), อื่นๆ = ย่อ-ขยาย (Shift = สลับการคงสัดส่วน)."""
        d = self.ann_resize; look, k, o = d["item"].look, d["key"], d["orig"]
        page = QRectF(self.rect()); pos = QPointF(min(max(pos.x(), 0), page.right()), min(max(pos.y(), 0), page.bottom()))
        if k in "ab":
            far = d["ends"][k == "a"]
            if shift:
                dx, dy = pos.x() - far.x(), pos.y() - far.y(); n = max(abs(dx), abs(dy))
                pos = QPointF(far.x() + (dx > 0 or -1) * n * (abs(dx) * 2 > abs(dy)), far.y() + (dy > 0 or -1) * n * (abs(dy) * 2 > abs(dx)))
            d["to"] = [pos, far] if k == "a" else [far, pos]
            d["cur"] = QRectF(*d["to"]).normalized()
            return self.update()
        least, dx, dy = draw.LEAST * self.viewer.zoom, pos.x() - d["start"].x(), pos.y() - d["start"].y()
        L, T, R, B = o.left(), o.top(), o.right(), o.bottom()
        wide, high = o.width() > 0.5, o.height() > 0.5                      # เส้นปากกาที่นอน/ตั้งพอดี: ยืดได้แต่ความยาว
        if "l" in k and wide:
            L = min(L + dx, R - least)
        if "r" in k and wide:
            R = max(R + dx, L + least)
        if "t" in k and high:
            T = min(T + dy, B - least)
        if "b" in k and high:
            B = max(B + dy, T + least)
        if len(k) == 2 and wide and high and (look.what in draw.SHAPES or look.what == "pen") != shift:      # มุม: คงสัดส่วน
            f = max((R - L) / o.width(), (B - T) / o.height())
            w, h = o.width() * f, o.height() * f
            L, R = (R - w, R) if "l" in k else (L, L + w)
            T, B = (B - h, B) if "t" in k else (T, T + h)
        d["cur"] = QRectF(QPointF(L, T), QPointF(R, B))
        self.update()

    def _drawn_done(self):
        d, self.ann_resize = self.ann_resize, None
        c, o = d["cur"], d["orig"]
        if "to" in d and max((p - q).manhattanLength() for p, q in zip(d["to"], d["ends"])) >= 2:
            self.viewer.request_action.emit("annotshape", self.index, (d["item"], tuple(map(self._to_flat, d["to"])), None))
        elif "to" not in d and max(abs(c.left() - o.left()), abs(c.top() - o.top()), abs(c.right() - o.right()), abs(c.bottom() - o.bottom())) >= 1.5:
            self.viewer.request_action.emit("annotshape", self.index, (d["item"], pymupdf.Rect(self._to_flat(c.topLeft()), self._to_flat(c.bottomRight())).normalize(), None))
        elif d["field"] is not None:
            self.viewer.request_action.emit("form", self.index, pymupdf.Rect(d["field"], d["field"]))
        self.update()

    def _paint_pointer(self, p: QPainter, tip, r: QRectF, st, over=None):
        """เส้นชี้จากกล่อง r (พิกัดจอ) ไปที่ tip (พิกัดหน้า) แบบเดียวกับที่จะลงไฟล์. over = ทาทับเส้นนั้นด้วยสีนี้."""
        z = self.viewer.zoom; at = self._to_disp(tip)
        lines, color, w = TB.pointer(pymupdf.Point(at.x() / z, at.y() / z), pymupdf.Rect(r.left() / z, r.top() / z, r.right() / z, r.bottom() / z), st)
        p.setPen(QPen(over or QColor.fromRgbF(*color), max(1.0, w * z) + 2 * bool(over), Qt.SolidLine, Qt.RoundCap))
        for a, b in lines:
            p.drawLine(QPointF(a.x * z, a.y * z), QPointF(b.x * z, b.y * z))

    def _paint_pull(self, p: QPainter, d: dict):
        """รูปวาดในขนาดใหม่ระหว่างลาก (ความหนาเส้นเท่าเดิม)."""
        look, c, o, z = d["item"].look, d["cur"], d["orig"], self.viewer.zoom
        p.setPen(QPen(QColor.fromRgbF(*(look.color or (0, 0, 0))), max(1.0, look.width * z))); p.setBrush(Qt.NoBrush)
        if "to" in d:
            return p.drawLine(*d["to"])
        fx, fy = (c.width() / o.width() if o.width() > 0.5 else 1), (c.height() / o.height() if o.height() > 0.5 else 1)
        for path in look.paths:
            p.drawPolyline([QPointF(c.left() + (q.x() - o.left()) * fx, c.top() + (q.y() - o.top()) * fy) for q in map(self._to_disp, path)])

    def disp_rect(self, r: pymupdf.Rect) -> QRectF:
        z = self.viewer.zoom
        rr = r * self.viewer.doc[self.index].rotation_matrix
        return QRectF(rr.x0 * z, rr.y0 * z, rr.width * z, rr.height * z)

    def _corners(self, r: QRectF):
        return {"tl": r.topLeft(), "tr": r.topRight(), "bl": r.bottomLeft(), "br": r.bottomRight()}

    @staticmethod
    def _around(r: QRectF) -> QRectF:
        """กรอบของพื้นที่/กล่อง/เส้นที่เลือก: ห่างจากของจริงเล็กน้อย จะได้เห็นเส้นที่กำลังปรับ."""
        return r.adjusted(-5, -5, 5, 5)

    def _area_handles(self, got, r: QRectF) -> dict:
        """จุดจับ: พื้นที่ = มุม (ย่อ-ขยายทุกอย่างตามกัน), กล่อง = มุมกับกลางขอบ, เส้น = หัวกับท้าย."""
        f = self._around(r); h = self._box_handles(f)
        if got.what == "line":
            return {k: h[k] for k in (("l", "r") if f.width() >= f.height() else ("t", "b"))}
        return self._corners(f) if got.what == "area" else h

    def _obj_hit(self, obj, pos: QPointF):
        r = self.disp_rect(obj.rect)
        if isinstance(obj, areas.Picked):
            for k, c in self._area_handles(obj, r).items():
                if abs(c.x() - pos.x()) <= self.HANDLE + 2 and abs(c.y() - pos.y()) <= self.HANDLE + 2:
                    return k
            if not self._around(r).contains(pos):
                return None
            on_edge = not r.adjusted(5, 5, -5, -5).contains(pos)
            return "move" if obj.what == "area" or on_edge or self.viewer.para_at(self.index, self.to_pdf(pos.toPoint())) is None else None      # ข้อความในกล่องยังคลิกแก้ได้
        for k, c in self._corners(r).items():
            if abs(c.x() - pos.x()) <= self.HANDLE + 2 and abs(c.y() - pos.y()) <= self.HANDLE + 2:
                return k
        return "move" if r.adjusted(-2, -2, 2, 2).contains(pos) else None

    def _grab(self, sel, kind: str, pos: QPointF):
        """เริ่มลากของที่เลือก (รูป พื้นที่ กล่อง เส้น). kind = "move" หรือจุดจับที่ขอบ."""
        r = self.disp_rect(sel.rect)
        whole = not isinstance(sel, areas.Picked) or sel.what == "area"      # กล่อง/เส้นที่คลิกเลือก: ข้อความข้างในไม่ไปด้วย ภาพที่ลากจึงมีแต่กรอบ
        self.obj_drag = {"obj": sel, "kind": kind, "start": pos, "orig": r, "cur": QRectF(r),
                         "pix": _crop(self.pixmap(), r) if self.pixmap() and whole else None}
        self.update()

    def _drag_obj(self, pos: QPointF, free: bool):
        d = self.obj_drag
        o, dx, dy = d["orig"], pos.x() - d["start"].x(), pos.y() - d["start"].y()
        if d["kind"] == "move":
            d["cur"] = o.translated(dx, dy)
        elif d["kind"] in ("l", "r", "t", "b"):              # กลางขอบ: ยืดด้านเดียว
            k = d["kind"]
            d["cur"] = QRectF(QPointF(min(o.left() + dx, o.right() - 6) if k == "l" else o.left(), min(o.top() + dy, o.bottom() - 6) if k == "t" else o.top()),
                              QPointF(max(o.right() + dx, o.left() + 6) if k == "r" else o.right(), max(o.bottom() + dy, o.top() + 6) if k == "b" else o.bottom()))
        else:
            k = d["kind"]
            anchor = {"tl": o.bottomRight(), "tr": o.bottomLeft(), "bl": o.topRight(), "br": o.topLeft()}[k]
            corner = self._corners(o)[k] + QPointF(dx, dy)
            w, h = abs(corner.x() - anchor.x()), abs(corner.y() - anchor.y())
            if not free:  # ล็อกสัดส่วน: ใช้ด้านที่ขยับมากกว่า
                s = max([n / m for n, m in ((w, o.width()), (h, o.height())) if m > 1] or [1.0])      # พื้นที่แบน (มีแต่เส้นเดียว): ด้านที่แบนไม่นับ
                w, h = o.width() * s, o.height() * s
            w, h = (max(w, 6) if o.width() > 1 else o.width()), (max(h, 6) if o.height() > 1 else o.height())
            x = anchor.x() if k in ("tr", "br") else anchor.x() - w
            y = anchor.y() if k in ("bl", "br") else anchor.y() - h
            d["cur"] = QRectF(x, y, w, h)
        self.update()

    def _paint_area(self, p, got):
        """พื้นที่/กล่อง/เส้นที่เลือก: กรอบทึบ + จุดจับ + ป้ายบอกว่าเลือกอะไรอยู่ (ไม่ใช้สีอย่างเดียว)."""
        d, z = self.obj_drag, self.viewer.zoom
        r = d["cur"] if d else self.disp_rect(got.rect)
        if d and d["cur"] != d["orig"]:
            p.setPen(QPen(chrome.paper("old"), 1, Qt.DotLine)); p.setBrush(Qt.NoBrush)
            if d["pix"] is not None:
                p.fillRect(d["orig"], chrome.paper("fade")); p.setOpacity(0.85); p.drawPixmap(r, d["pix"], QRectF(d["pix"].rect())); p.setOpacity(1)
            p.drawRect(d["orig"])
            if d["pix"] is None:                         # กล่อง/เส้น: เห็นแนวที่จะไปอยู่
                p.setPen(QPen(chrome.paper("ink"), max(1.0, got.width * z)))
                p.drawLine(*((QPointF(r.left(), r.center().y()), QPointF(r.right(), r.center().y())) if r.width() >= r.height() else (QPointF(r.center().x(), r.top()), QPointF(r.center().x(), r.bottom())))) \
                    if got.what == "line" else p.drawRect(r)
        f = self._around(r)
        p.setPen(QPen(HIT_PEN, 2, Qt.SolidLine if got.what == "area" else Qt.DashLine)); p.setBrush(Qt.NoBrush); p.drawRect(f)
        p.setPen(QPen(chrome.paper("ink"), 1)); p.setBrush(QBrush(chrome.paper("sheet")))
        for c in self._area_handles(got, r).values():
            p.drawRect(QRectF(c.x() - self.HANDLE, c.y() - self.HANDLE, self.HANDLE * 2, self.HANDLE * 2))
        p.setBrush(Qt.NoBrush)
        page = self.viewer.doc[self.index].rect; mm = lambda v: v / z * 25.4 / 72
        label = tr(f"[เลือก{area_name(got)}] {mm(r.width()):.0f}×{mm(r.height()):.0f} มม. • {area_text(got)}")
        if r.left() < 0 or r.top() < 0 or r.right() > page.width * z or r.bottom() > page.height * z:
            label += tr(" [เตือน: เกินขอบกระดาษ]")
        ft = p.font(); ft.setPointSizeF(8); p.setFont(ft)
        self._tag(p, f, label)

    def _emit_move(self, obj, cur: QRectF):
        z = self.viewer.zoom  # ใช้ค่าทศนิยมเต็ม ไม่ปัดเป็นพิกเซล
        dst = (pymupdf.Rect(cur.left() / z, cur.top() / z, cur.right() / z, cur.bottom() / z)
               * self.viewer.doc[self.index].derotation_matrix).normalize()
        self.viewer.request_action.emit("objmove", self.index, (obj, dst))

    def mouseDoubleClickEvent(self, e):
        """ดับเบิลคลิกรูปในโหมดแก้ไข = แปลงตัวอักษรในรูปเป็นข้อความ, โหมดเลือกข้อความ = เลือกคำ."""
        if self.viewer.mode in ("select", "area", "pointer") and e.button() == Qt.LeftButton:
            it = self.viewer.annot_at(self.index, self.to_pdf(e.position().toPoint()))
            if it is not None:
                self.ann_drag = None
                if it.kind in ("FreeText", "Text"):
                    self.viewer.request_action.emit("annotedit", self.index, (it, None, None))
                return
            idx = word_sel(self.viewer.ptext(self.index), self.to_pdf(e.position().toPoint()))
            self.text_anchor = None
            if idx:
                self.viewer.set_sel(self.index, idx)
                self.viewer.show_bar()
            return
        if self.viewer.mode == "edittext" and not self.viewer.inline_active() and e.button() == Qt.LeftButton:
            pt = self.to_pdf(e.position().toPoint())
            ob = None if self.viewer.para_at(self.index, pt) else self.viewer.obj_at(self.index, pt)
            if ob is not None:
                self.obj_drag = None
                self.viewer.request_action.emit("objocr", self.index, (ob, None))
                return
        super().mouseDoubleClickEvent(e)

    def contextMenuEvent(self, e):
        """คลิกขวาในโหมดแก้ไข = เมนูเครื่องมือ: รูป (แม้มีข้อความทับ), ข้อความ, วางรูป."""
        got = self.viewer.selected_obj(self.index) if self.viewer.mode == "edittext" and not self.viewer.inline_active() else None
        if isinstance(got, areas.Picked) and self._around(self.disp_rect(got.rect)).contains(QPointF(e.pos())):
            return self._area_menu(got, e.globalPos())
        box = self._box_at(self.to_pdf(e.pos())) if self.viewer.mode == "edittext" else None
        if (self.viewer.mode in ("select", "area", "pointer", "comment") or self.viewer.mode in DRAW_MODES or box is not None) and not self.viewer.inline_active():
            m = chrome.once_menu(self)
            pt = self.to_pdf(e.pos())
            it = box or self.viewer.annot_at(self.index, pt)
            if it is not None:
                self.viewer.select_ann(self.index, it.xref)
                emit = lambda mode, arg=None: self.viewer.request_action.emit(mode, self.index, (it, arg, None))
                if it.kind in ("FreeText", "Text"):
                    m.addAction(tr("คัดลอก (Ctrl+C)"), lambda: emit("annotcopy"))
                    m.addAction(tr("แก้ข้อความคอมเมนต์ (ดับเบิลคลิก)"), lambda: emit("annotedit"))
                if it.kind == "Highlight":
                    sub = m.addMenu(tr("เปลี่ยนสีไฮไลต์"))
                    for name, rgb in HL_COLORS:
                        sub.addAction(tr(name), lambda n=name, c=rgb: emit("annotcolor", (n, c)))
                if it.look is not None:
                    sub = m.addMenu(tr("สีเส้น"))
                    for name, rgb in ANN_COLORS:
                        same = it.look.color is not None and max(abs(a - b) for a, b in zip(rgb, it.look.color)) < 0.02
                        sub.addAction(chrome.swatch(rgb), ("✓ " if same else "    ") + tr(name), lambda c=rgb: emit("annotlook", (c, None)))
                    if it.look.sized:
                        sub = m.addMenu(tr("ความหนาเส้น"))
                        for wd in AREA_WIDTHS:
                            sub.addAction(("✓ " if abs(wd - it.look.width) < 0.01 else "    ") + f"{wd:g} pt", lambda w=wd: emit("annotlook", (None, float(w))))
                    m.addSeparator()
                m.addAction(tr(f"ลบ{ann_name(it)}นี้ (Delete)"), lambda: emit("annotdelete"))
                m.exec(e.globalPos())
                return
            md = QApplication.clipboard().mimeData()
            if md is not None and md.hasFormat(TB_MIME):
                m.addAction(tr("วางกล่องข้อความ (Ctrl+V)"), lambda: self.viewer.request_action.emit("objpaste", self.index, (None, pt)))
            elif not QApplication.clipboard().image().isNull():
                m.addAction(tr("วางรูป (Ctrl+V)"), lambda: self.viewer.request_action.emit("objpaste", self.index, (None, pt)))
            else:
                m.addAction(tr("วาง (คลิปบอร์ดไม่มีกล่องข้อความ/รูป)")).setEnabled(False)
            if self.viewer.mode == "comment" or self.viewer.mode in DRAW_MODES:
                m.exec(e.globalPos())
                return
            m.addSeparator()
            sel = self.viewer.sel
            if sel and sel["page"] == self.index:
                self.viewer.bar.fill_menu(m)
            else:
                m.addAction(tr("เลือกข้อความทั้งหน้า (Ctrl+A)"), lambda: self.viewer.select_all(self.index))
            m.exec(e.globalPos())
            return
        if self.viewer.mode not in ("edittext", "textbox") or self.viewer.inline_active():
            return super().contextMenuEvent(e)
        if not self._level(QPointF(e.pos())):
            return
        pt = self.to_pdf(e.pos())
        ob = self.viewer.obj_at(self.index, pt)
        if ob is None and self.viewer.mode == "edittext" and self.viewer.para_at(self.index, pt) is None and self.viewer.shape_near(self.index, pt):
            self.viewer.request_action.emit("shapepick", self.index, pymupdf.Rect(pt, pt))      # คลิกขวาบนเส้น/ขอบกล่อง = เลือกให้เลย
            got = self.viewer.selected_obj(self.index)
            if isinstance(got, areas.Picked):
                return self._area_menu(got, e.globalPos())
        pa, hole = self.viewer.para_at(self.index, pt), self.viewer.hole_at(self.index, pt)
        emit = lambda mode, arg: self.viewer.request_action.emit(mode, self.index, arg)
        m = chrome.once_menu(self)
        if ob is not None:
            self.viewer.select_obj(self.index, ob.rect)
            layer = self.viewer.layer_of(self.index, ob)
            m.addAction(tr("แปลงตัวอักษรในรูปนี้เป็นข้อความ (OCR)…"), lambda: emit("objocr", (ob, None)))
            m.addSeparator()
            sub = m.addMenu(tr("จัดชั้น"))
            sub.addAction(tr(("✓ " if layer == "front" else "    ") + "ไว้หน้าข้อความ (Ctrl+])"),
                          lambda: emit("objlayer", (ob, True)))
            sub.addAction(tr(("✓ " if layer == "back" else "    ") + "ไว้หลังข้อความ (Ctrl+[)"),
                          lambda: emit("objlayer", (ob, False)))
            m.addAction(tr("คัดลอกรูป (Ctrl+C)"), lambda: emit("objcopy", (ob, None)))
            m.addAction(tr("บันทึกรูปเป็นไฟล์…"), lambda: emit("objsave", (ob, None)))
            m.addAction(tr("แทนที่รูป…"), lambda: emit("objreplace", (ob, None)))
            m.addSeparator()
            m.addAction(tr("ลบรูป (Delete)"), lambda: emit("objdelete", (ob, None)))
            m.addSeparator()
        if hole is not None and hole.shape:
            m.addAction(tr("พิมพ์ลงช่องนี้"), lambda: emit("fillblank", pymupdf.Rect(pt, pt)))
            for name, text in (("check", "ใส่เครื่องหมายถูกในช่องนี้"), ("cross", "ใส่กากบาทในช่องนี้"), ("ellipse", "วงรอบช่องนี้")):
                m.addAction(chrome.icon(name, 18), tr(text), lambda n=name: emit("drawclick", (n, pt)))
            m.addSeparator()
        if pa is not None:
            if hole is not None and not hole.shape:
                m.addAction(tr("พิมพ์ลงช่องว่างตรงนี้"), lambda: emit("fillblank", pymupdf.Rect(pt, pt)))
            m.addAction(tr("แก้ข้อความย่อหน้านี้"), lambda: self.viewer.request_action.emit("edittext", self.index, pymupdf.Rect(pt, pt)))
            m.addAction(tr("คัดลอกข้อความนี้ (Ctrl+C)"), lambda: emit("paracopy", (pa, None)))
            m.addSeparator()
        if self.viewer.objs_on(self.index):
            m.addAction(tr("แปลงตัวอักษรที่เป็นรูปทั้งหน้านี้ (OCR)…"), lambda: emit("pageocr", (None, None)))
            m.addSeparator()
        md = QApplication.clipboard().mimeData()
        if md is not None and md.hasFormat(TB_MIME):
            m.addAction(tr("วางกล่องข้อความ (Ctrl+V)"), lambda: emit("objpaste", (None, pt)))
        elif md is not None and (self.viewer.text_waiting(md) or md.hasText() and not md.hasUrls() and hole is not None and hole.value is None):
            m.addAction(tr("วางข้อความ (Ctrl+V)"), lambda: emit("objpaste", (None, pt)))
        else:
            has = not QApplication.clipboard().image().isNull()
            a = m.addAction(tr("วางรูป (Ctrl+V)" if has else "วางรูป (ไม่มีรูปในคลิปบอร์ด)"), lambda: emit("objpaste", (None, pt)))
            a.setEnabled(has)
        m.addAction(tr("แทรกรูปจากไฟล์… (Ctrl+Shift+I)"), lambda: emit("objinsert", (None, pt)))
        m.exec(e.globalPos())

    def _area_menu(self, got, at):
        """เมนูคลิกขวาของพื้นที่/กล่อง/เส้นที่เลือก."""
        emit = lambda mode, arg=None: self.viewer.request_action.emit(mode, self.index, (got, arg))
        m = chrome.once_menu(self)
        if got.what == "box":
            m.addAction(tr("เลือกทุกอย่างในกล่องนี้ (รวมข้อความ)"), lambda: emit("areainside"))
        if got.count.get("text"):
            m.addAction(tr("คัดลอกข้อความในพื้นที่ (Ctrl+C)"), lambda: emit("objcopy"))
        if got.width:
            sub = m.addMenu(tr("ความหนาเส้น"))
            for w in AREA_WIDTHS:
                sub.addAction(("✓ " if abs(w - got.width) < 0.05 else "    ") + f"{w:g} pt", lambda w=w: emit("areawidth", w))
        sub = m.addMenu(tr("จัดชั้น"))
        sub.addAction(tr("ไว้หน้าสุด (Ctrl+])"), lambda: emit("objlayer", True))
        sub.addAction(tr("ไว้หลังข้อความ (Ctrl+[)"), lambda: emit("objlayer", False))
        m.addSeparator()
        m.addAction(tr(f"ลบ{area_name(got)} (Delete)"), lambda: emit("objdelete"))
        m.exec(at)

    def keyPressEvent(self, e):
        sel = self.viewer.selected_obj(self.index) if self.viewer.mode == "edittext" else None
        k, ctrl = real_key(e), bool(e.modifiers() & Qt.ControlModifier)
        if self.para_size is not None:          # กำลังลากขนาดกรอบ: Esc = เลิก, แป้นอื่นรอปล่อยเมาส์
            if k == Qt.Key_Escape:
                self.cancel_size()
                self.viewer.request_action.emit("parsizeoff", self.index, ())
            e.accept(); return
        if self.band is not None and k == Qt.Key_Escape:      # กำลังลากคลุม: เลิก
            self.band = None; self.update(); e.accept(); return
        edit = self.viewer.mode == "edittext"
        if self.viewer.mode in ("select", "area", "pointer", "comment") or self.viewer.mode in DRAW_MODES or (edit and not self.viewer.inline_active() and self.viewer.edge_hover is None):
            it = self.viewer.selected_ann(self.index)
            if it is not None:
                if ctrl and k == Qt.Key_C and not self.viewer.sel:
                    self.viewer.request_action.emit("annotcopy", self.index, (it, None, None)); e.accept(); return
                if k in (Qt.Key_Delete, Qt.Key_Backspace):
                    self.viewer.request_action.emit("annotdelete", self.index, (it, None, None)); e.accept(); return
                if k == Qt.Key_Escape:
                    self.viewer.select_ann(None); e.accept(); return
                if k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down) and it.movable:
                    step = 10 if e.modifiers() & Qt.ShiftModifier else 1
                    dx = {Qt.Key_Left: -step, Qt.Key_Right: step}.get(k, 0)
                    dy = {Qt.Key_Up: -step, Qt.Key_Down: step}.get(k, 0)
                    v = self._flat_move(dx, dy)
                    self.viewer.request_action.emit("annotmove", self.index, (it, v.x, v.y)); e.accept(); return
            if ctrl and k == Qt.Key_C and self.viewer.sel:
                self.viewer.bar.run("sel_copy"); e.accept(); return
            if ctrl and k == Qt.Key_A and not edit:
                self.viewer.select_all(self.index); e.accept(); return
            if k == Qt.Key_Escape and self.viewer.sel:
                self.viewer.clear_sel(); e.accept(); return
        if self.viewer.mode == "edittext" and not self.viewer.inline_active():
            eh = self.viewer.edge_hover   # ชี้ขอบกรอบ (สี่แฉก) มาก่อน แล้วจึงกล่องที่คลิกเลือกไว้
            tgt, pa = eh if eh else (self.index, self.viewer.selected_para(self.index))
            if k in (Qt.Key_Delete, Qt.Key_Backspace) and pa is not None:
                self.viewer.request_action.emit("pardelete", tgt, (pa,)); e.accept(); return
            if k == Qt.Key_Escape and self.viewer.sel_para:
                self.viewer.select_para(None); e.accept(); return
        if self.viewer.mode in ("edittext", "textbox") and not self.viewer.inline_active() and ctrl and k == Qt.Key_C and sel is None:
            # กล่องที่ชี้ขอบ > ที่เลือกไว้ > ที่อยู่ใต้เมาส์
            tgt, pa = self.viewer.edge_hover or (self.index, self.viewer.selected_para(self.index) or (self.viewer.para_at(self.index, self.last_pt) if self.last_pt else None))
            self.viewer.request_action.emit("paracopy", tgt, (pa, None)); e.accept(); return
        if self.viewer.mode in ("edittext", "textbox") and ctrl and k == Qt.Key_V:
            page = self.viewer.doc[self.index]
            pt = self.last_pt or pymupdf.Point(page.rect.width / 3, page.rect.height / 3) * page.derotation_matrix
            self.viewer.request_action.emit("objpaste", self.index, (None, pt)); e.accept(); return
        if sel is None:
            return super().keyPressEvent(e)
        if ctrl and k == Qt.Key_C:
            self.viewer.request_action.emit("objcopy", self.index, (sel, None))
        elif k in (Qt.Key_Delete, Qt.Key_Backspace):
            self.viewer.request_action.emit("objdelete", self.index, (sel, None))
        elif k == Qt.Key_Escape:
            self.viewer.select_obj(None)
        elif e.modifiers() & Qt.ControlModifier and k in (Qt.Key_BracketRight, Qt.Key_BraceRight):
            self.viewer.request_action.emit("objlayer", self.index, (sel, True))
        elif e.modifiers() & Qt.ControlModifier and k in (Qt.Key_BracketLeft, Qt.Key_BraceLeft):
            self.viewer.request_action.emit("objlayer", self.index, (sel, False))
        elif k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            step = 10 if e.modifiers() & Qt.ShiftModifier else 1  # pt
            dx = {Qt.Key_Left: -step, Qt.Key_Right: step}.get(k, 0)
            dy = {Qt.Key_Up: -step, Qt.Key_Down: step}.get(k, 0)
            v = self._flat_move(dx, dy)
            self.viewer.request_action.emit("objmove", self.index, (sel, sel.rect + (v.x, v.y, v.x, v.y)))
        else:
            return super().keyPressEvent(e)
        e.accept()

    def paintEvent(self, e):
        p = QPainter(self); p.fillRect(e.rect(), chrome.paper("sheet")); p.end()     # กระดาษขาว (ห้ามใช้สไตล์: ไหลลงไปถึงเมนูคลิกขวา ตัวขาวบนพื้นขาวในธีมมืด)
        super().paintEvent(e)
        if not self.viewer.doc or self.index >= self.viewer.doc.page_count:      # หน้าถูกลบ/ย้ายแล้ว กำลังรอถูกแทนที่
            return
        p = QPainter(self)
        z = self.viewer.zoom
        page = self.viewer.doc[self.index]
        ie = self.viewer.inline if self.viewer.inline_active() else None
        ie = ie if ie is not None and hasattr(ie, "para") and ie.edit.parentWidget() is self else None
        size = self.para_size and self.para_size["live"]
        ie = ie or size                   # ลากขนาดกรอบ = วาดสดแบบเดียวกับตอนพิมพ์
        if ie is not None:
            ie.paint(p)                   # แถวที่กำลังพิมพ์ (แถวที่ไม่ได้แก้ = ภาพหน้าเดิม)
        p.setPen(QPen(HIT_PEN, 3))
        for pno, r in self.viewer.hits:
            if pno == self.index:
                rr = r * page.rotation_matrix
                p.drawRect(QRect(int(rr.x0 * z), int(rr.y0 * z), int(rr.width * z), int(rr.height * z)))
        if self.viewer.hit_now and self.viewer.hit_now[0] == self.index and self.viewer.hits is self.viewer.find_hits:      # จุดที่กำลังดู: เส้นหนา + ป้ายลำดับ
            fr = self.disp_rect(self.viewer.hit_now[1]).adjusted(-4, -4, 4, 4)
            p.setPen(QPen(HIT_PEN, 3, Qt.DashLine)); p.drawRect(fr)
            self._tag(p, fr, self.viewer.hit_tag)
        if self.viewer.mode == "edittext":
            # กรอบทุกกลุ่มข้อความ (เทาเส้นประ) แสดงทั้งตอนชี้และตอนกำลังแก้ (หน้าตาไม่เปลี่ยนเมื่อคลิกเข้าไป)
            p.setPen(QPen(chrome.paper("dots"), 1, Qt.DotLine))
            seated = {id(ln) for b in self.viewer.holes_on(self.index) if b.said and not b.table for ln in b.on}      # ตัวอักษรในช่อง □ ○: ช่องเป็นกรอบอยู่แล้ว
            for pa in self.viewer.paras_on(self.index):
                if ie is not None and tuple(pa.bbox) == tuple(ie.para.bbox) or seated and all(id(ln) in seated for ln in pa.lines):
                    continue
                p.drawRect(self._text_frame(ie.shifted(pa.frame) if ie is not None else pa.frame, page.rotation_matrix).toRect())
        if ie is not None and self.viewer.mode == "edittext":
            # ย่อหน้าที่กำลังแก้: กรอบตำแหน่งเดียวกับกรอบตอนชี้ (น้ำเงิน) + ป้ายบอกสถานะ (ไม่ใช้สีอย่างเดียว)
            fr = self.live_frame(ie)
            p.setPen(QPen(HIT_PEN, 2, Qt.SolidLine if ie.held else Qt.DashLine)); p.setBrush(Qt.NoBrush)
            p.drawRect(fr)
            f = p.font(); f.setPointSizeF(8); p.setFont(f)
            self._tag(p, fr, ie.label() if ie.held and ie.held[5] else "กำลังแก้ข้อความ — คลิกที่อื่น / Ctrl+Enter = ตกลง • Esc = ยกเลิก", 12)
            self._arrows(p, fr, ie.held and ie.held[0])
        if self.viewer.mode == "edittext" and not self.viewer.inline_active():
            rv = self.viewer.ocr_review.get(self.index)
            if rv:   # คำที่ OCR ไม่มั่นใจ: กรอบเส้นประหนา + ป้ายข้อความ [ตรวจ] (ไม่ใช้สีอย่างเดียว)
                f = p.font(); f.setPointSizeF(7); p.setFont(f)
                for q in rv:
                    rr = q * page.rotation_matrix
                    qr = QRectF(rr.x0 * z - 2, rr.y0 * z - 2, rr.width * z + 4, rr.height * z + 4)
                    p.setPen(QPen(chrome.paper("check"), 1.5, Qt.DashLine)); p.setBrush(Qt.NoBrush)
                    p.drawRect(qr)
                    self._tag(p, qr, "[ตรวจ]")
            d = self.para_drag
            sp = self.viewer.selected_para(self.index)
            over = self.viewer.hover if self.viewer.hover and self.viewer.hover[0] == self.index and d is None and not size else None
            if over and not (sp is not None and over[1] == tuple(sp.frame)):      # ชี้กล่องที่เลือกอยู่: ป้ายของกล่องที่เลือกป้ายเดียว ไม่ซ้อนกัน
                p.setPen(QPen(HIT_PEN, 2, Qt.DashLine))
                hr = self._text_frame(self.viewer.hover[1], page.rotation_matrix)
                p.drawRect(hr.toRect())
                f = p.font(); f.setPointSizeF(8); p.setFont(f)
                eh = self.viewer.edge_hover
                self._tag(p, hr, SIDE_TIP[self._grip] if self._grip else "ลากขอบ = ย้าย • Delete = ลบกล่องนี้ • คลิกขอบ = เลือก" if eh and eh[0] == self.index
                          else "คลิกในกรอบ = แก้ข้อความ • ลากขอบกรอบ = ย้าย • ลากลูกศร = ปรับขนาด", 12)
                self._arrows(p, hr, self._grip)
            if sp is not None and d is None and not size:   # กล่องที่เลือก: เส้นทึบหนา + ป้าย (ไม่ใช้สีอย่างเดียว)
                sr = self.para_frame(sp)
                p.setPen(QPen(HIT_PEN, 2.5, Qt.SolidLine)); p.setBrush(Qt.NoBrush)
                p.drawRect(sr)
                f = p.font(); f.setPointSizeF(8); p.setFont(f)
                on = self._grip if over and over[1] == tuple(sp.frame) else None
                self._tag(p, sr, SIDE_TIP[on] if on else "[เลือกอยู่] Delete = ลบ • ลากขอบ = ย้าย • ลากลูกศร = ปรับขนาด", 12)
                self._arrows(p, sr, on)
            if d is not None:   # กำลังย้าย: ที่เดิมจาง + ภาพข้อความตามเมาส์ + ป้ายบอก
                if d["cur"] != d["orig"]:
                    p.fillRect(d["orig"], chrome.paper("fade"))
                    p.setPen(QPen(chrome.paper("old"), 1, Qt.DotLine)); p.drawRect(d["orig"])
                    if d["pix"] is not None:
                        p.setOpacity(0.85); p.drawPixmap(d["cur"], d["pix"], QRectF(d["pix"].rect())); p.setOpacity(1)
                p.setPen(QPen(HIT_PEN, 2, Qt.SolidLine)); p.setBrush(Qt.NoBrush)
                p.drawRect(d["cur"])
                f = p.font(); f.setPointSizeF(8); p.setFont(f)
                self._tag(p, d["cur"], "กำลังย้ายข้อความ — ปล่อยเมาส์เพื่อวาง (ที่เดิมจะว่าง)")
        if self.viewer.mode == "edittext" and not self.viewer.inline_active():
            # รูปภาพ: กรอบเส้นประยาว-สั้น + ป้าย "รูป" (ไม่ใช้สีอย่างเดียวบอกสถานะ)
            sel = self.viewer.selected_obj(self.index)
            f = p.font(); f.setPointSizeF(8); p.setFont(f)
            whole = sel if isinstance(sel, areas.Picked) else None
            for ob in self.viewer.objs_on(self.index):
                if ob is sel or whole is not None and whole.rect.contains(ob.rect):
                    continue
                r = self.disp_rect(ob.rect)
                p.setPen(QPen(chrome.paper("old"), 1, Qt.DashDotLine)); p.setBrush(Qt.NoBrush)
                p.drawRect(r)
                self._tag(p, r, "รูป")
            if whole is not None:
                self._paint_area(p, whole)
            elif sel is not None:
                d = self.obj_drag
                r = d["cur"] if d else self.disp_rect(sel.rect)
                if d and d["cur"] != d["orig"]:
                    p.fillRect(d["orig"], chrome.paper("fade"))  # ตำแหน่งเดิมจางลง
                    p.setPen(QPen(chrome.paper("old"), 1, Qt.DotLine)); p.drawRect(d["orig"])
                    if d["pix"] is not None:
                        p.setOpacity(0.85); p.drawPixmap(r, d["pix"], QRectF(d["pix"].rect())); p.setOpacity(1)
                p.setPen(QPen(HIT_PEN, 2, Qt.SolidLine)); p.setBrush(Qt.NoBrush)
                p.drawRect(r)
                p.setPen(QPen(chrome.paper("ink"), 1)); p.setBrush(QBrush(chrome.paper("sheet")))
                for c in self._corners(r).values():
                    p.drawRect(QRectF(c.x() - self.HANDLE, c.y() - self.HANDLE, self.HANDLE * 2, self.HANDLE * 2))
                p.setBrush(Qt.NoBrush)
                pr = self.viewer.doc[self.index].rect
                z = self.viewer.zoom
                label = (f"รูปที่เลือก {r.width() / z * 25.4 / 72:.0f}×{r.height() / z * 25.4 / 72:.0f} มม. • "
                         f"{self.viewer.layer_text(self.index, sel)}")
                if r.left() < 0 or r.top() < 0 or r.right() > pr.width * z or r.bottom() > pr.height * z:
                    label += " [เตือน: เกินขอบกระดาษ]"
                self._tag(p, r, label)
        if self.band is not None and self.band["cur"] is not None:      # กำลังลากคลุมพื้นที่: เส้นประ + ป้าย
            r = QRectF(self.band["start"], self.band["cur"]).normalized()
            p.fillRect(r, chrome.paper("area")); p.setPen(QPen(SEL_PEN, 1.5, Qt.DashLine)); p.setBrush(Qt.NoBrush); p.drawRect(r)
            f = p.font(); f.setPointSizeF(8); p.setFont(f)
            self._tag(p, r, "ปล่อยเมาส์ = เลือกทุกอย่างในกรอบนี้")
        typing = self.viewer.inline if self.viewer.inline_active() and isinstance(self.viewer.inline, FillEditor) else None
        hole = typing.blank if typing is not None and typing.pw is self else self.viewer.hole[1] if self.viewer.hole and self.viewer.hole[0] == self.index else None
        if hole is not None:      # ช่องว่างในแบบฟอร์ม: กรอบ + ป้าย (ไม่ใช้สีอย่างเดียว)
            r = self.disp_rect(typing.frame() if typing is not None else cells.whole(hole) if hole.shape else hole.rect).adjusted(-1, -3, 1, 2)
            p.setPen(QPen(HIT_PEN, 2, Qt.SolidLine if typing else Qt.DashLine)); p.setBrush(Qt.NoBrush); p.drawRect(r)
            if not typing:        # กำลังพิมพ์: บอกที่แถบสถานะและแผงขวา ป้ายตรงนี้จะบังช่องของแถวบน
                f = p.font(); f.setPointSizeF(8); p.setFont(f)
                self._tag(p, r, self._hole_tip(hole))
        ed = self.viewer.inline if self.viewer.inline_active() and self.viewer.inline.parent() is self else None
        if getattr(ed, "tip", None) is not None:     # กำลังพิมพ์ในกล่องที่มีเส้นชี้: เห็นเส้นตามกล่องที่โตขึ้น
            self._paint_pointer(p, ed.tip, QRectF(ed.geometry()), ed.st)
        it = self.viewer.selected_ann(self.index)
        if it is not None:   # คอมเมนต์ที่เลือก: กรอบน้ำเงินหนา + ป้ายข้อความ (ไม่ใช้สีอย่างเดียว)
            d = self.ann_drag
            r = d["cur"] if d else self.disp_rect(it.box)
            if it.look is not None and it.look.sized and not d:
                r = self._drawn_frame(it.look).adjusted(2, 2, -2, -2)
            rs = self.ann_resize if self.ann_resize and self.ann_resize["item"].xref == it.xref else None
            is_tb = self._sel_tb() is not None
            sized, ends = is_tb or it.look is not None and it.look.sized, it.look is not None and bool(it.look.ends)
            if rs:
                r = rs["cur"]
                if it.look is not None:
                    self._paint_pull(p, rs)
            if d and d["cur"] != d["orig"]:
                p.fillRect(d["orig"], chrome.paper("fade"))
                p.setPen(QPen(chrome.paper("old"), 1, Qt.DotLine)); p.drawRect(d["orig"])
                if d["pix"] is not None:
                    p.setOpacity(0.85); p.drawPixmap(r, d["pix"], QRectF(d["pix"].rect())); p.setOpacity(1)
            if it.tip is not None and (d and d["cur"] != d["orig"] or rs and is_tb):
                look = TB.get_style(self.viewer.doc, it.xref) or TB.TBStyle(border=None)
                self._paint_pointer(p, it.tip, (d or rs)["orig"], look, chrome.paper("fade"))       # เส้นเดิมบนภาพหน้า: จางลง
                self._paint_pointer(p, it.tip, r, look)
            p.setPen(QPen(HIT_PEN, 2, Qt.DashLine)); p.setBrush(Qt.NoBrush)
            for pr in (it.parts or []):   # ไฮไลต์/ขีดฆ่า: กรอบทุกบรรทัด
                p.drawRect(self.disp_rect(pr).adjusted(-2, -2, 2, 2))
            if not it.parts and not ends:
                p.drawRect(r if is_tb else r.adjusted(-2, -2, 2, 2))
            if sized and not d and not (rs and not is_tb):   # จุดจับย่อ-ขยาย (กล่อง: มุม + กลางขอบ, เส้น: หัวกับท้าย)
                p.setPen(QPen(chrome.paper("ink"), 1)); p.setBrush(QBrush(chrome.paper("sheet")))
                for c in (self._box_handles(r) if is_tb else self._ann_handles(it)).values():
                    p.drawRect(QRectF(c.x() - self.HANDLE + 1, c.y() - self.HANDLE + 1, self.HANDLE * 2 - 2, self.HANDLE * 2 - 2))
                p.setBrush(Qt.NoBrush)
            f = p.font(); f.setPointSizeF(8); p.setFont(f)
            tip = "Delete = ลบ"
            if it.movable:
                tip = "ลากเพื่อย้าย • Delete = ลบ"
            if it.look is not None and it.look.sized:
                tip = "ลากเพื่อย้าย • ลากจุดที่ปลาย = ปรับเส้น • คลิกขวา = สี/ความหนา • Delete = ลบ" if ends else "ลากเพื่อย้าย • ลากจุดที่ขอบ = ปรับขนาด • คลิกขวา = สี/ความหนา • Delete = ลบ"
            if it.kind in ("FreeText", "Text"):
                tip = "ลากเพื่อย้าย • ดับเบิลคลิก = แก้ข้อความ • Delete = ลบ"
            if is_tb:
                tip = ("ลากเพื่อย้าย • ลากจุดที่มุม/ขอบ = ย่อ-ขยาย • คลิก = แก้ข้อความ • Delete = ลบ" if self.viewer.mode in ("comment", "edittext")
                       else "ลากเพื่อย้าย • ลากจุดที่มุม/ขอบ = ย่อ-ขยาย • ดับเบิลคลิก = แก้ข้อความ • Delete = ลบ")
            if rs:
                wide, high = (f"{q / self.viewer.zoom * 25.4 / 72:.0f}" for q in (r.width(), r.height()))
                self._tag(p, r.adjusted(-2, -2, 2, 2), f"ย่อ-ขยายกล่อง: {wide} × {high} มม. — ปล่อยเมาส์เพื่อใช้ขนาดนี้" if is_tb else
                                                       f"ปรับขนาด: {wide} × {high} มม. — ปล่อยเมาส์เพื่อใช้ขนาดนี้")
            else:
                self._tag(p, r.adjusted(-2, -2, 2, 2), f"เลือกแล้ว: {tr(ann_name(it))} — {tip}")
        sel = self.viewer.sel
        if sel and sel["page"] == self.index:
            if sel["area"] is not None:   # พื้นที่ที่เลือก: คลุมเทาเข้ม + เส้นประ + ป้ายข้อความ
                r = self.disp_rect(sel["area"])
                p.fillRect(r, chrome.paper("area"))
                p.setPen(QPen(SEL_PEN, 1, Qt.DashLine)); p.setBrush(Qt.NoBrush); p.drawRect(r)
            for rr in self.viewer.sel_rects():
                p.fillRect(self.disp_rect(rr), chrome.paper("picked"))
        if self.viewer.mode in ("select", "area", "pointer", "edittext"):  # ช่องฟอร์ม: กรอบน้ำเงินเส้นประ
            fields = self.viewer.widgets_on(self.index)
            if fields:
                p.setPen(QPen(HIT_PEN, 1, Qt.DashLine))
                for r in fields:
                    rr = r * page.rotation_matrix
                    p.drawRect(QRect(int(rr.x0 * z), int(rr.y0 * z), int(rr.width * z), int(rr.height * z)))
        if self.drag_rect:
            mode = self.viewer.mode
            if mode in COMMENT_MODES and mode not in ("highlight", "underline", "strike"):
                c = self.viewer.ann_color
                p.setPen(QPen(QColor.fromRgbF(*c), max(1.0, self.viewer.ann_width * self.viewer.zoom)))
                if mode in ("line", "arrow"):
                    p.drawLine(self.drag_start, self.drag_end)
                elif mode == "ellipse":
                    p.drawEllipse(self.drag_rect)
                elif mode == "pen":
                    p.drawPolyline(self.drag_path)
                elif mode in draw.SHAPES:
                    q = QRectF(self.drag_rect)
                    for s in draw.SHAPES[mode]:
                        p.drawPolyline([QPointF(q.x() + x * q.width(), q.y() + y * q.height()) for x, y in s])
                else:
                    p.drawRect(self.drag_rect)
            elif mode in ("area", "pointer"):
                p.fillRect(self.drag_rect, chrome.paper("area"))
                p.setPen(QPen(SEL_PEN, 1, Qt.DashLine))
                p.drawRect(self.drag_rect)
            else:
                p.setPen(QPen(SEL_PEN, 1, Qt.DashLine))
                p.drawRect(self.drag_rect)
        p.end()

    def _hole_tip(self, b) -> str:
        """ป้ายของช่องว่างที่ชี้อยู่: คลิกแล้วจะเกิดอะไร."""
        tool = self.viewer.mode if self.viewer.mode in DRAW_MODES else ""
        if not b.shape:
            return "[พิมพ์ไว้แล้ว] คลิก = แก้ข้อความในช่องนี้" if b.value else "[ช่องว่าง] คลิก = พิมพ์ลงช่องนี้"
        if cells.mark_in(b, self.viewer.annots_on(self.index)) is not None:
            return "[มีเครื่องหมายแล้ว] คลิก = เลือกเครื่องหมายนี้"
        if tool:
            return f"[ช่องว่าง] คลิกเพื่อวาด{draw.NAMES[tool]}พอดีช่องนี้"
        if any(q.said for q in b.mates):
            return "[พิมพ์ไว้แล้ว] คลิก = แก้ข้อความในช่องนี้"
        return f"[ช่องว่าง {len(b.mates)} ช่อง] คลิก = พิมพ์ทีละช่อง" if len(b.mates) > 1 else "[ช่องว่าง] คลิก = พิมพ์ลงช่องนี้ • คลิกขวา = เครื่องหมายถูก/กากบาท"

    @staticmethod
    def _tag(p: QPainter, r: QRectF, text: str, up: int = 0):
        """ป้ายเหนือกรอบ r. up = เว้นที่ให้ลูกศรบนขอบ."""
        fm, rows = p.fontMetrics(), []
        for t in tr(text).split(" • "):          # ยาวกว่าหน้า (จอเล็ก/ซูมออก): ขึ้นบรรทัดใหม่ที่จุดคั่น ไม่ถูกตัดหาย
            if rows and fm.horizontalAdvance(f"{rows[-1]} • {t}") + 10 < p.window().width():
                rows[-1] += " • " + t
            else:
                rows.append(t)
        text = "\n".join(rows)
        w, h = max(fm.horizontalAdvance(t) for t in rows) + 8, fm.height() * len(rows) + 2
        y = r.top() - up - h if r.top() - up - h >= 0 else r.top() - h if r.top() - h >= 0 else r.top()
        x = max(0.0, min(r.left(), p.window().width() - w - 1))       # กรอบชิดขอบขวาของหน้า: ป้ายไม่ถูกตัด
        box = QRectF(x, y, w, h)
        p.fillRect(box, chrome.paper("tag"))
        p.setPen(QPen(chrome.paper("ink"), 1))
        p.drawRect(box)
        p.drawText(box, Qt.AlignCenter, text)


SIDE_TIP = {"l": "ลากซ้าย-ขวา = ปรับความกว้าง ข้อความตัดบรรทัดใหม่ ตัวอักษรขนาดเดิม", "r": "ลากซ้าย-ขวา = ปรับความกว้าง ข้อความตัดบรรทัดใหม่ ตัวอักษรขนาดเดิม",
            "t": "ลากขึ้น-ลง = เลื่อนขอบบน ข้อความเลื่อนตาม", "b": "ลากขึ้น-ลง = ปรับความสูง เผื่อที่ว่างไว้พิมพ์เพิ่ม"}


class SelBar(QFrame):
    """แถบคำสั่งที่ขึ้นหลังลากเลือกข้อความ/พื้นที่: คัดลอก ไฮไลต์(เลือกสี) ขีดเส้นใต้ ขีดฆ่า คอมเมนต์ โน้ต."""

    def __init__(self, viewer: "DocViewer"):
        super().__init__(viewer.container)
        self.viewer = viewer
        self.setObjectName("selbar")
        h = QHBoxLayout(self); h.setContentsMargins(4, 3, 4, 3); h.setSpacing(2)
        self.buttons = {}
        for key, name, text in (("sel_copy", "copy", "คัดลอก"), ("sel_copyimg", "image", "คัดลอกเป็นรูป"),
                                ("sel_highlight", "highlight", "ไฮไลต์"), ("sel_underline", "underline", "ขีดเส้นใต้"),
                                ("sel_strike", "strike", "ขีดฆ่า"), ("sel_comment", "strikenote", "ขีดฆ่า + คอมเมนต์"),
                                ("sel_note", "note", "โน้ต")):
            b = QToolButton(); b.setText(tr(text)); b.setIcon(chrome.icon(name, 18)); b.setIconSize(QSize(18, 18))
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            b.clicked.connect(lambda _=False, k=key: self.run(k))
            h.addWidget(b); self.buttons[key] = b
        b = self.buttons["sel_highlight"]
        b.setPopupMode(QToolButton.MenuButtonPopup)
        self.hl_menu = QMenu(b)
        b.setMenu(self.hl_menu)
        self.hl_menu.aboutToShow.connect(self._fill_hl)
        self.buttons["sel_copy"].setToolTip(tr("คัดลอกข้อความที่เลือก (Ctrl+C)"))
        self.buttons["sel_copyimg"].setToolTip(tr("คัดลอกพื้นที่ที่เลือกเป็นรูปภาพ"))
        self.buttons["sel_comment"].setToolTip(tr("ขีดฆ่าข้อความที่เลือก แล้วพิมพ์คอมเมนต์ในกล่องข้อความ"))
        self.buttons["sel_note"].setToolTip(tr("แปะโน้ตท้ายข้อความที่เลือก"))
        self.hide()

    def _fill_hl(self):
        self.hl_menu.clear()
        for name, rgb in HL_COLORS:
            a = self.hl_menu.addAction(chrome.swatch(rgb), tr(("✓ " if name == HL["name"] else "    ") + name))
            a.triggered.connect(lambda _=False, n=name, c=rgb: self.run("sel_highlight", (n, c)))

    def update_labels(self):
        self.buttons["sel_highlight"].setText(tr(f"ไฮไลต์ ({HL['name']})"))
        self.buttons["sel_highlight"].setToolTip(tr(f"ไฮไลต์สี{HL['name']} — กดลูกศรเพื่อเลือกสีอื่น"))

    def fill_menu(self, m: QMenu):
        """เมนูคลิกขวา: คำสั่งเดียวกับแถบ."""
        sel = self.viewer.sel
        has_text, area = bool(sel and sel["idx"]), bool(sel and sel["area"] is not None)
        self.update_labels()
        for k, b in self.buttons.items():
            if (k in ("sel_copy", "sel_underline", "sel_strike") and not has_text) or (k == "sel_copyimg" and not area):
                continue
            m.addAction(b.icon(), b.text(), lambda k=k: self.run(k))
            if k == "sel_highlight":
                sub = m.addMenu(tr("ไฮไลต์ สีอื่น"))
                for name, rgb in HL_COLORS:
                    sub.addAction(tr(("✓ " if name == HL["name"] else "    ") + name),
                                  lambda n=name, c=rgb: self.run("sel_highlight", (n, c)))

    def run(self, key, color=None):
        v = self.viewer
        if not v.sel:
            return
        if color is not None:
            HL["name"], HL["rgb"] = color
        payload = v.sel_payload()
        index = v.sel["page"]
        if key != "sel_copy":   # คัดลอกแล้วยังเลือกไว้
            v.clear_sel()
        v.request_action.emit(key, index, payload)

    def show_for(self, pw: "PageWidget", r: QRectF, area: bool, has_text: bool):
        self.update_labels()
        self.buttons["sel_copyimg"].setVisible(area)
        self.buttons["sel_copy"].setVisible(has_text)
        for k in ("sel_underline", "sel_strike"):
            self.buttons[k].setVisible(has_text)
        self.adjustSize()
        x = pw.x() + int(r.left())
        y = pw.y() + int(r.bottom()) + 8
        if y + self.height() > pw.y() + pw.height():
            y = pw.y() + int(r.top()) - self.height() - 8
        x = max(pw.x(), min(x, pw.x() + pw.width() - self.width()))
        self.move(x, max(0, y))
        self.show(); self.raise_()


class NoteEditor(QFrame):
    """กล่องพิมพ์คอมเมนต์/โน้ตบนหน้า: Ctrl+Enter หรือคลิกที่อื่น = ตกลง, Esc = ยกเลิก."""
    done = Signal(str)
    cancelled = Signal()

    def __init__(self, pw: "PageWidget", r: QRectF, title: str, text: str = ""):
        super().__init__(pw)
        self.closed, self.original = False, text
        self.setObjectName("noteed")
        v = QVBoxLayout(self); v.setContentsMargins(6, 4, 6, 6); v.setSpacing(4)
        lab = QLabel(tr(title)); lab.setStyleSheet("font-weight:bold;"); v.addWidget(lab)      # แปลเดี๋ยวนี้: ความกว้างวัดก่อนกล่องโผล่
        self.edit = QPlainTextEdit(); self.edit.setPlaceholderText(tr("พิมพ์ข้อความที่นี่…"))
        self.edit.installEventFilter(self)
        if text:
            self.edit.setPlainText(text); self.edit.moveCursor(self.edit.textCursor().MoveOperation.End)
        v.addWidget(self.edit, 1)
        h = QHBoxLayout(); h.setSpacing(4)
        ok = QPushButton(tr("✓ ตกลง")); ok.setToolTip("Ctrl+Enter"); ok.clicked.connect(self.commit)
        no = QPushButton(tr("✕ ยกเลิก")); no.setToolTip("Esc"); no.clicked.connect(self.cancel)
        h.addWidget(ok); h.addWidget(no); h.addStretch(1); v.addLayout(h)
        w, hgt = max(int(r.width()), 230, self.minimumSizeHint().width()), max(int(r.height()), 130)     # หัวกล่องต้องอ่านได้ครบ
        x = int(min(max(r.left(), 0), max(pw.width() - w, 0)))
        y = int(min(max(r.top(), 0), max(pw.height() - hgt, 0)))
        self.setGeometry(x, y, w, hgt)
        self.show(); self.raise_(); self.edit.setFocus()

    def eventFilter(self, obj, e):
        from PySide6.QtCore import QEvent
        if obj is self.edit and e.type() == QEvent.KeyPress:
            if e.key() in (Qt.Key_Return, Qt.Key_Enter) and e.modifiers() & Qt.ControlModifier:
                self.commit(); return True
            if e.key() == Qt.Key_Escape:
                self.cancel(); return True
        return False

    def text(self) -> str:
        return self.edit.toPlainText()

    def commit(self):
        if self.closed:
            return
        self.closed = True
        text = self.text()
        self.hide(); self.deleteLater()
        self.done.emit(text)

    def cancel(self):
        if self.closed:
            return
        self.closed = True
        self.hide(); self.deleteLater()
        self.cancelled.emit()


_PAGE_KEY = itertools.count(1)      # ตัวตนของหน้า ไม่ซ้ำกันทั้งโปรแกรม (ดู DocViewer._follow_pages)


class DocViewer(QScrollArea):
    current_changed = Signal(int)
    request_action = Signal(str, int, object)
    obj_selected = Signal()
    ann_selected = Signal()
    trouble = Signal(str)            # ส่วนหนึ่งของหน้าอ่านไม่ได้: บอกในบันทึกการทำงาน
    zoom_changed = Signal()

    def __init__(self):
        super().__init__()
        self.doc: pymupdf.Document | None = None
        self.zoom = 1.0
        self.fit = "width"                  # "width" = กว้างพอดี, "page" = เห็นทั้งหน้า, None = ซูมที่เลือกเอง
        self._fit_size = (595.0, 842.0)      # ขนาดหน้าที่ใช้คิด "เห็นทั้งหน้า"
        self.mode = "pointer"
        self.hits: list = []
        self.hit_now, self.hit_tag, self.find_hits = None, "", None      # จุดที่พบซึ่งกำลังดูอยู่ (หน้า, กรอบ) + ลำดับ "2/7"
        self.page_ids: list[int] = []     # เลขวัตถุของแต่ละหน้า (ดู _follow_pages)
        self.page_keys: list[int] = []    # ตัวตนของแต่ละหน้า: ไม่เปลี่ยนแม้บันทึกแล้วเลขวัตถุถูกจัดใหม่
        self.new_keys: list[int] | None = None      # รู้ตัวตนของหน้าในไฟล์ที่กำลังจะเปิด (เลิกทำ/คืนไฟล์/ลบหน้า)
        self.ocr_review: dict = {}   # หน้า -> [Rect] คำที่ OCR ไม่มั่นใจ (ขึ้นป้าย [ตรวจ] ในโหมดแก้ไข)
        self.hover = None
        self._lines: dict[int, list] = {}
        self._fields: dict[int, list] = {}
        self._objs: dict[int, list] = {}
        self.sel_obj: tuple | None = None   # (หน้า, กรอบ) ของรูปที่เลือก
        self._holes: dict = {}
        self._flat: dict = {}               # หน้า -> (หน้าที่ปรับตรงแล้ว ถ้าหมุนไว้, เส้นบนหน้า) ที่อ่านไว้ตอนหาย่อหน้า
        self.hole: tuple | None = None      # (หน้า, fillin.Blank) ช่องว่างในแบบฟอร์มที่เมาส์ชี้อยู่
        self.sel_para: tuple | None = None  # (หน้า, bbox) กล่องข้อความที่เลือก (คลิกขอบกรอบในโหมดแก้ไข)
        self.edge_hover: tuple | None = None   # (หน้า, ย่อหน้า) ที่เมาส์ชี้ขอบกรอบอยู่ (เคอร์เซอร์สี่แฉก)
        self.sel_area: tuple | None = None  # (หน้า, areas.Picked) พื้นที่ที่ลากคลุม / กล่อง / เส้นที่คลิกเลือก
        self._sheets: dict = {}             # หน้า -> areas.Sheet เนื้อหน้าที่อ่านไว้แล้ว (เก็บไม่กี่หน้า)
        self._calm: dict = {}               # หน้า -> เนื้อเบาพอจะหาเส้นตอนขยับเมาส์ไหม
        self.layer_pref: dict = {}
        self.boxes: dict = {}                    # หน้า -> [boxsize.Kept] กรอบข้อความที่ผู้ใช้ลากขนาดไว้
        self.ann_color, self.ann_width = ANN_COLORS[0][1], 1.5          # (หน้า, กรอบ) -> ชั้นที่ผู้ใช้เลือกไว้ (จำไว้แม้รูปยังไม่ทับข้อความ)
        self.inline: InlineTextEditor | None = None
        self.state = None   # DocTab ที่เป็นเจ้าของ
        self.pages: list[PageWidget] = []
        self._current = 0
        self.container = QWidget()
        self.container.setObjectName("pages")
        self.vbox = QVBoxLayout(self.container)
        self.vbox.setSpacing(14)
        self.vbox.setContentsMargins(20, 20, 20, 20)
        self.vbox.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.vbox.setSizeConstraint(QLayout.SetMinimumSize)
        self.setWidget(self.container)
        self.setWidgetResizable(True)
        self.verticalScrollBar().valueChanged.connect(self._on_scroll)
        self.placeholder = QLabel(tr("ลากไฟล์ PDF มาวาง หรือกด เปิดไฟล์ (Ctrl+O)"))
        self.placeholder.setObjectName("emptyHint")
        self.placeholder.setAlignment(Qt.AlignCenter); self.vbox.addWidget(self.placeholder, 0, Qt.AlignHCenter)
        self.sel: dict | None = None     # {"page", "idx": ตัวอักษรที่เลือก, "area": กรอบพื้นที่ หรือ None}
        self._ptext: dict = {}
        self._annots: dict = {}
        self.sel_ann: tuple | None = None   # (หน้า, xref) ของคอมเมนต์ที่เลือก
        self.bar = SelBar(self)
        self._pan = None
        self.container.installEventFilter(self)   # พื้นที่เทารอบหน้ากระดาษ: กดล้อเมาส์ลากได้เหมือนกัน
        self._render_timer = QTimer(self); self._render_timer.setSingleShot(True)
        self._render_timer.timeout.connect(self.render_visible)

    # ---------------------------------------------------------------- เลือกข้อความ / พื้นที่
    def ptext(self, index: int):
        if index not in self._ptext:
            try:
                self._ptext[index] = page_text(self.doc[index])
            except Exception:
                from core.textsel import PageText
                self._ptext[index] = PageText()
        return self._ptext[index]

    def set_sel(self, index, idx, area=None):
        old = self.sel["page"] if self.sel else None
        self.sel = {"page": index, "idx": list(idx), "area": area}
        for i in {old, index} - {None}:
            if 0 <= i < len(self.pages):
                self.pages[i].update()

    # ---------------------------------------------------------------- คอมเมนต์ที่ลากย้ายได้
    def annots_on(self, index: int) -> list:
        if index not in self._annots:
            try:
                self._annots[index] = annot_items(self.doc[index])
            except Exception:
                self._annots[index] = []
        return self._annots[index]

    def annot_at(self, index: int, pt):
        """คอมเมนต์ใต้เมาส์ (อันบนสุดก่อน). ไฮไลต์/ขีดฆ่า/ขีดเส้นใต้ เลือกได้เฉพาะเครื่องมือ 'ชี้'
        (โหมดอื่นคลิกตรงนั้นแล้วต้องเลือกข้อความได้ตามปกติ)."""
        markup = self.mode == "pointer" or self.mode in DRAW_MODES
        hits = [it for it in reversed(self.annots_on(index)) if (it.movable or markup) and it.hit(pt)]
        sure = [it for it in hits if it.look is None or not it.look.sized or it.look.away(pt) <= 4]      # กรอบใหญ่ที่ล้อมของอื่นไว้: ของที่คลิกโดนเส้นจริงมาก่อน
        return sure[0] if sure else min(hits, key=lambda it: abs(it.box), default=None)

    def select_ann(self, index, xref=None):
        old = self.sel_ann
        self.sel_ann = None if index is None else (index, xref)
        for i in {old[0] if old else None, index} - {None}:
            if 0 <= i < len(self.pages):
                self.pages[i].update()
        if old != self.sel_ann:
            self.ann_selected.emit()

    def selected_ann(self, index: int):
        if not self.sel_ann or self.sel_ann[0] != index:
            return None
        return next((it for it in self.annots_on(index) if it.xref == self.sel_ann[1]), None)

    def clear_sel(self):
        self.bar.hide()
        if self.sel:
            i = self.sel["page"]
            self.sel = None
            if 0 <= i < len(self.pages):
                self.pages[i].update()

    def sel_rects(self) -> list:
        if not self.sel:
            return []
        return line_rects(self.ptext(self.sel["page"]), self.sel["idx"])

    def sel_payload(self) -> dict:
        s = self.sel
        pt = self.ptext(s["page"])
        return {"rects": line_rects(pt, s["idx"]), "text": sel_text(pt, s["idx"]), "area": s["area"]}

    def select_all(self, index):
        pt = self.ptext(index)
        if pt:
            self.set_sel(index, range(len(pt.chars)))
            self.show_bar()

    def show_bar(self):
        s = self.sel
        if not s or not (0 <= s["page"] < len(self.pages)):
            return
        pw = self.pages[s["page"]]
        rects = [pw.disp_rect(r) for r in self.sel_rects()]
        if s["area"] is not None:
            rects.append(pw.disp_rect(s["area"]))
        if not rects:
            return self.clear_sel()
        u = rects[0]
        for r in rects[1:]:
            u = u.united(r)
        self.bar.show_for(pw, u, s["area"] is not None, bool(s["idx"]))

    # ---------------------------------------------------------------- กดล้อเมาส์ค้าง = มือจับเลื่อนหน้า
    @property
    def panning(self) -> bool:
        return self._pan is not None

    def pan_start(self, gpos, w):
        self._pan = (QPointF(gpos), self.horizontalScrollBar().value(), self.verticalScrollBar().value(), w,
                     w.cursor() if w.testAttribute(Qt.WA_SetCursor) else None)
        w.setCursor(Qt.ClosedHandCursor)

    def pan_move(self, gpos):
        p0, h0, v0, _w, _c = self._pan
        self.horizontalScrollBar().setValue(int(h0 - (gpos.x() - p0.x())))
        self.verticalScrollBar().setValue(int(v0 - (gpos.y() - p0.y())))

    def pan_end(self):
        _p, _h, _v, w, c = self._pan
        self._pan = None
        if c is not None:
            w.setCursor(c)
        else:
            w.unsetCursor()

    def eventFilter(self, obj, e):
        from PySide6.QtCore import QEvent
        if obj is self.container:
            t = e.type()
            if t == QEvent.MouseButtonPress and e.button() == Qt.MiddleButton:
                self.pan_start(e.globalPosition(), self.container); return True
            if t == QEvent.MouseMove and self.panning:
                self.pan_move(e.globalPosition()); return True
            if t == QEvent.MouseButtonRelease and e.button() == Qt.MiddleButton and self.panning:
                self.pan_end(); return True
        return super().eventFilter(obj, e)

    # ---------------------------------------------------------------- Ctrl + ล้อเมาส์ = ซูม
    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier and self.doc:
            steps = e.angleDelta().y() / 120
            if steps:
                self.zoom_at(self.zoom * (1.15 ** steps), e.position())
            e.accept()
            return
        super().wheelEvent(e)

    def zoom_at(self, z: float, vpos: QPointF):
        """ซูมโดยให้จุดใต้เมาส์อยู่ที่เดิม."""
        z = min(max(z, 0.2), 6.0)
        if not self.pages or abs(z - self.zoom) < 1e-4:
            return
        self.finish_inline()
        hb, vb = self.horizontalScrollBar(), self.verticalScrollBar()
        cx, cy = hb.value() + vpos.x(), vb.value() + vpos.y()
        w = min(self.pages, key=lambda p: 0 if p.y() <= cy <= p.y() + p.height() else min(abs(p.y() - cy), abs(p.y() + p.height() - cy)))
        rx = (cx - w.x()) / max(w.width(), 1)
        ry = (cy - w.y()) / max(w.height(), 1)
        self.fit = None
        self.zoom = z
        self.relayout(keep=False)
        self.container.layout().activate()
        self.container.adjustSize()
        hb.setValue(int(w.x() + rx * w.width() - vpos.x()))
        vb.setValue(int(w.y() + ry * w.height() - vpos.y()))
        self.zoom_changed.emit()

    def widgets_on(self, index: int) -> list:
        if index not in self._fields:
            ws = [(pymupdf.Rect(w.rect), w.field_type == pymupdf.PDF_WIDGET_TYPE_TEXT and not w.field_value)
                  for w in (self.doc[index].widgets() or [])]
            self._fields[index] = [r for r, _ in ws]
            self._blank[index] = [b for _, b in ws]       # ช่องข้อความที่ยังว่าง
        return self._fields[index]

    def widget_at(self, index: int, pt):
        for k, r in enumerate(self.widgets_on(index)):
            if r.contains(pt):
                return k
        return None

    def paras_on(self, index: int) -> list:
        if index not in self._lines:
            # ข้อความในช่องฟอร์มแก้ที่ช่อง ไม่ใช่เนื้อหาหน้า (ช่องที่ว่าง: ข้อความตรงนั้นเป็นของหน้า)
            fields = [r for r, blank in zip(self.widgets_on(index), self._blank[index]) if not blank]
            page = self.doc[index]; flat = seen(page); rules = page_rules(flat)
            self._flat[index] = flat if page.rotation else None, rules          # หาช่อง □ ○ ทีหลัง (holes_on) ไม่ต้องอ่านเส้นบนหน้าซ้ำ
            self._lines[index] = [pa for pa in (upright_paras(self.doc, index, flat, rules) if page.rotation else boxsize.apply(paragraphs_on_page(page, rules), self.boxes.get(index, [])))
                                  if not any(r.contains((pymupdf.Rect(pa.bbox).tl + pymupdf.Rect(pa.bbox).br) / 2) for r in fields)]
        return self._lines[index]

    def holes_on(self, index: int) -> list:
        """ช่องว่างจุดไข่ปลา/ขีดล่าง และช่อง □ ○ ของหน้านี้ (fillin.Blank) ที่ไม่มีช่องฟอร์มจริงทับอยู่ เรียงตามการอ่าน."""
        paras = self.paras_on(index)
        if self._holes.get(index, (None,))[0] is not paras:
            real = self.widgets_on(index)
            page = self.doc[index]
            flat, rules = self._flat.pop(index, None) or (seen(page) if page.rotation else None, None)
            spots = fillin.turned(paras, page.derotation_matrix) if page.rotation else fillin.blanks(paras, page.rect.x1)
            try:
                if page.rotation:
                    spots += cells.turned(cells.cells(flat, [p.real for p in paras], rules), page.derotation_matrix, {id(p.real): p for p in paras})
                else:
                    spots += cells.cells(page, paras, rules)
            except Exception as ex:          # หน้าแปลกๆ: ไม่มีช่อง □ ○ ให้คลิก แต่อย่างอื่นบนหน้าต้องใช้ได้
                self.trouble.emit(f"หาช่อง □ ○ ในหน้า {index + 1} ไม่ได้: {ex}")
            self._holes[index] = paras, fillin.order([b for b in spots if not any(r.intersects(b.rect) for r in real)])
        return self._holes[index][1]

    def hole_at(self, index: int, pt):
        b = fillin.at(self.holes_on(index), pt.x, pt.y)
        if b is None:
            return None
        if b.shape:                            # รูปในช่องตารางเล็ก (โลโก้): เป็นของรูป
            ob = self.obj_at(index, pt)
            return b if ob is None or abs(ob.rect) > 4 * abs(b.rect) else None
        top = self.para_at(index, pt)          # มีข้อความอื่นทับอยู่ตรงที่ชี้: ชี้ข้อความนั้น ไม่ใช่ช่องว่าง
        return b if top is None or top is b.owner else None

    def cell_at(self, index: int, pt):
        """ช่อง □ ○ ใต้เมาส์ (ไม่รวมจุดไข่ปลา)."""
        b = self.hole_at(index, pt)
        return b if b is not None and b.shape else None

    @staticmethod
    def text_waiting(md) -> bool:
        """คลิปบอร์ดมีข้อความให้วางบนหน้า (ไม่ใช่รูป/ไฟล์)."""
        return md.hasFormat(fillin.MIME) or md.hasText() and bool(md.text().strip()) and not md.hasImage() and not md.hasUrls()

    def text_in_field(self, index: int, pt):
        """คลิกช่องฟอร์มที่ว่าง แต่มีข้อความพิมพ์ไว้บนหน้าตรงนั้น (โปรแกรมอื่นพิมพ์ทับ ไม่ได้กรอกลงช่อง):
        คืนกล่องคอมเมนต์หรือย่อหน้านั้น — ไม่งั้นช่องว่างพื้นขาวจะบังข้อความแล้วแก้ไม่ได้."""
        k = self.widget_at(index, pt)
        if k is None or not self._blank[index][k]:
            return None
        r = self._fields[index][k]
        for it in reversed(self.annots_on(index)):          # กล่องข้อความของทุกโปรแกรม: ไม่ใช่เนื้อหน้า paras_on() จึงไม่มีให้
            b = pymupdf.Rect(it.box)
            if it.kind == "FreeText" and it.content.strip() and (r.contains((b.tl + b.br) / 2) or it.hit(pt, 0)):
                return it
        best, most = None, 1           # ตัวหนังสือจริงอย่างน้อย 2 ตัว (จุดไข่ปลา/วงเล็บ/หางตัวข้างๆ ไม่นับ)
        for pa in self.paras_on(index):
            n = 0
            for ln in pa.lines:
                if r.y0 <= (ln.bbox.y0 + ln.bbox.y1) / 2 <= r.y1:
                    n += sum(r.x0 <= x <= r.x1 and c.isalnum() for c, x in zip(ln.lead + ln.text, ln.xs))
            if n > most:
                best, most = pa, n
        return best

    def objs_on(self, index: int) -> list:
        if index not in self._objs:
            try:
                self._objs[index] = image_objects(self.doc[index])
            except Exception:
                self._objs[index] = []
        return self._objs[index]

    def obj_at(self, index: int, pt):
        return object_at(self.objs_on(index), pt)

    def sheet_on(self, index: int) -> "areas.Sheet":
        """เนื้อหน้านี้เป็นคำสั่งทีละคำสั่ง สำหรับเลือกเส้น/กรอบ/พื้นที่. อ่านไม่ได้ = areas.Cannot."""
        if index not in self._sheets:
            for k in list(self._sheets)[:-2]:
                del self._sheets[k]
            self._sheets[index] = areas.Sheet(self.doc[index])
        return self._sheets[index]

    def shape_near(self, index: int, pt) -> bool:
        """เมาส์ชี้เส้นหรือขอบกล่องอยู่ไหม (เคอร์เซอร์รูปมือ). หน้าที่เนื้อหาหนักไม่หาตอนขยับเมาส์ คลิกแล้วค่อยหา."""
        if index not in self._calm:
            try:
                self._calm[index] = areas.light(self.doc[index])
            except Exception:
                self._calm[index] = False
        try:
            return self._calm[index] and areas.touches(self.sheet_on(index), pt)
        except Exception:
            self._calm[index] = False
            return False

    def _forget_sheet(self, index: int):
        """เนื้อหน้านี้อาจเปลี่ยนแล้ว: ที่เลือกไว้ใช้ต่อได้เฉพาะถ้าเนื้อยังเหมือนเดิม."""
        self._sheets.pop(index, None); self._calm.pop(index, None)
        if self.sel_area and self.sel_area[0] == index and not (index < self.doc.page_count and self.sel_area[1].sheet.fits(self.doc[index])):
            self.select_area(None)

    def select_area(self, index, got=None):
        """เลือกพื้นที่ที่ลากคลุม / กล่อง / เส้น (areas.Picked)."""
        self.sel_obj, self.sel_area = None, None if index is None or got is None else (index, got)
        for w in self.pages:
            w.update()
        self.obj_selected.emit()

    def select_obj(self, index, rect=None):
        self.sel_area = None
        self.sel_obj = None if index is None else (index, pymupdf.Rect(rect))
        for w in self.pages:
            w.update()
        self.obj_selected.emit()

    def layer_text(self, index, obj) -> str:
        if obj.layer:
            return LAYER_TXT[obj.layer]
        pref = self.layer_of(index, obj)
        return tr("ไม่ทับข้อความ") + tr(f" (ตั้งไว้: {'หน้า' if pref == 'front' else 'หลัง'}ข้อความ เมื่อย้ายไปทับ)" if pref else "")

    def layer_of(self, index, obj):
        return obj.layer or self.layer_pref.get((index, tuple(round(v, 1) for v in obj.rect)))

    def select_para(self, index, para=None):
        self.sel_para = None if index is None or para is None else (index, tuple(para.bbox))
        for w in self.pages:
            w.update()

    def selected_para(self, index: int):
        if not self.sel_para or self.sel_para[0] != index:
            return None
        return next((pa for pa in self.paras_on(index) if tuple(pa.bbox) == self.sel_para[1]), None)

    def selected_obj(self, index: int):
        """ของที่เลือกในโหมดแก้ไข: รูป (ImgObj) หรือ พื้นที่/กล่อง/เส้น (areas.Picked)."""
        if self.sel_area:
            return self.sel_area[1] if self.sel_area[0] == index else None
        if not self.sel_obj or self.sel_obj[0] != index:
            return None
        want = self.sel_obj[1]
        best = min(self.objs_on(index), default=None,
                   key=lambda o: max(abs(o.rect.x0 - want.x0), abs(o.rect.y0 - want.y0), abs(o.rect.x1 - want.x1), abs(o.rect.y1 - want.y1)))
        if best is None or max(abs(best.rect.x0 - want.x0), abs(best.rect.y0 - want.y0),
                               abs(best.rect.x1 - want.x1), abs(best.rect.y1 - want.y1)) > 2:
            return None
        return best

    def para_at(self, index: int, pt):
        """ย่อหน้าใต้เมาส์: ตัวหนังสือก่อน แล้วที่ว่างในกรอบที่ผู้ใช้ลากขนาดไว้ (คลิกแล้วพิมพ์ได้)."""
        pa = self.text_at(index, pt)
        return pa if pa is not None or not self.boxes.get(index) else next((q for q in self.paras_on(index) if q.kept and q.frame.contains(pt)), None)

    def text_at(self, index: int, pt):
        return boxsize.pick(self.paras_on(index), pt.x, pt.y)

    def inline_active(self) -> bool:
        return self.inline is not None and not self.inline.closed

    def clear_review(self, index: int, rect) -> None:
        """แก้/ย้ายข้อความตรงนั้นแล้ว = ตรวจแล้ว: เอาป้าย [ตรวจ] ออก."""
        r = pymupdf.Rect(rect)
        left = [q for q in self.ocr_review.get(index, []) if not q.intersects(r)]
        if left:
            self.ocr_review[index] = left
        else:
            self.ocr_review.pop(index, None)

    def keep_box(self, index: int, para, text: str, opts, res) -> "boxsize.Kept | None":
        """ข้อความของ para ลงหน้าแล้ว (res = BlockResult): จำกรอบที่ลากไว้ และเลื่อนกรอบอื่นตามเนื้อหาที่ถูกดันลง."""
        new = boxsize.keep(para, text, opts, res)
        rest = boxsize.pushed([k for k in self.boxes.get(index, []) if k is not para.kept], res.push)
        self.boxes[index] = rest + ([new] if new else [])
        self._lines.pop(index, None)
        return new

    def renumbered(self):
        """บันทึกแล้วเลขวัตถุในไฟล์ถูกจัดใหม่: ทิ้งเลขที่จำไว้ (ไม่งั้นคลิกกล่อง/ช่องฟอร์มแล้วหาไม่เจอ)."""
        if self.sel_ann:
            self.select_ann(None)
        self.page_ids = [self.doc.page_xref(i) for i in range(self.doc.page_count)] if self.doc and self.doc.is_pdf else []
        self._annots.clear(); self._fields.clear(); self._blank.clear(); self._objs.clear(); self._sheets.clear()
        if self.sel_area:                # จำเลขวัตถุของคอมเมนต์/ช่องฟอร์มในพื้นที่ไว้: ใช้ต่อไม่ได้
            self.select_area(None)

    def finish_inline(self) -> bool:
        """มีกล่องแก้ข้อความค้างอยู่ -> ตกลงก่อน. คืน True ถ้ามี. กำลังลากขนาดกรอบ = เลิกลาก (ยังไม่ได้ปล่อยเมาส์ ไม่ถือว่าสั่ง)."""
        for w in self.pages:
            w.cancel_size()
        if self.inline_active():
            self.inline.commit()
            return True
        return False

    def _follow_pages(self, doc):
        """เลขหน้าเปลี่ยน (ลบ/แทรก/เรียง/เลิกทำ): ป้าย [ตรวจ], ชั้นรูปที่เลือกไว้, รายการหน้าที่ OCR แล้ว และ OCR ที่กำลังอ่าน ต้องตามหน้าเดิมไป.
        เทียบด้วยเลขวัตถุได้เฉพาะไฟล์ชุดเดียวกัน: เลิกทำข้ามการบันทึก = คนละชุด ต้องใช้ตัวตนที่จำไว้กับขั้นนั้น (new_keys)."""
        ids, old, keys = self.page_ids, self.page_keys, self.new_keys
        self.new_keys = None
        self.page_ids = [doc.page_xref(i) for i in range(doc.page_count)] if doc and doc.is_pdf else []
        if keys is None or len(keys) != len(self.page_ids):
            known = dict(zip(ids, old))
            keys = [known.get(x) or next(_PAGE_KEY) for x in self.page_ids]
        self.page_keys = list(keys)
        if not old or old == self.page_keys:
            return
        now = {k: i for i, k in enumerate(self.page_keys)}
        to = {i: now[k] for i, k in enumerate(old) if k in now}
        self.ocr_review = {to[i]: v for i, v in self.ocr_review.items() if i in to}
        self.layer_pref = {(to[i], r): v for (i, r), v in self.layer_pref.items() if i in to}
        self.boxes = {to[i]: v for i, v in self.boxes.items() if i in to}
        st = getattr(self, "state", None)
        if st is not None:
            st.auto_ocr_tried = {to[i] for i in st.auto_ocr_tried if i in to}
            if st.ocr_worker is not None:
                st.ocr_worker.index = to.get(st.ocr_worker.index, -1)      # -1 = หน้านั้นถูกลบ ทิ้งผล

    def _view_at(self, ay: int = 0):
        """จำว่าจออยู่ตรงไหน: หน้าที่อยู่ห่างขอบบนของจอ ay พิกเซล + ตำแหน่งในหน้านั้น. คู่กับ _view_back() —
        ขนาดหน้าเปลี่ยน (หมุน/ซูม/ย่อหน้าต่าง) หรือวาดใหม่ทั้งหมด (เลิกทำ) แล้วจอต้องยังอยู่ที่เดิม ไม่เด้งไปหน้าอื่น."""
        y = self.verticalScrollBar().value() + ay
        i = next((k for k, w in enumerate(self.pages) if w.y() + w.height() > y), len(self.pages) - 1)
        w = self.pages[i]
        return i, y - w.y(), w.height(), ay, (self.horizontalScrollBar().value() + self.viewport().width() / 2) / max(self.container.width(), 1)

    def _view_back(self, at):
        i, d, h, ay, cx = at
        if not 0 <= i < len(self.pages):
            return
        self.container.layout().activate()
        self.container.adjustSize()          # แถบเลื่อนต้องรู้ความสูงใหม่ก่อน ไม่งั้นเลื่อนไปไม่ถึง
        w = self.pages[i]
        self.verticalScrollBar().setValue(round(w.y() + (d * w.height() / h if 0 < d and h else d) - ay))
        self.horizontalScrollBar().setValue(round(cx * self.container.width() - self.viewport().width() / 2))

    def set_doc(self, doc, keep_page: int = 0):
        self.finish_inline()
        keys, at = self.page_keys, self._view_at() if self.pages else None
        self.doc = doc
        self._follow_pages(doc)
        self._lines = {}
        self._holes, self._flat, self.hole = {}, {}, None
        self._fields = {}
        self._blank = {}
        self._objs = {}
        self._sheets, self._calm, self.sel_area = {}, {}, None
        self._ptext = {}
        self._annots = {}
        self.sel_ann = None
        self.clear_sel()
        self.sel_obj = None
        self.sel_para = self.edge_hover = None
        self.obj_selected.emit()
        self.hover = None
        for w in self.pages:
            self.vbox.removeWidget(w)
            w.setParent(None)
            w.deleteLater()
        self.pages = []
        self.placeholder.setVisible(doc is None)
        if doc is None:
            return
        for i in range(doc.page_count):
            w = PageWidget(self, i)
            self.vbox.addWidget(w, 0, Qt.AlignHCenter)
            w.show()                     # ยังไม่ show = เลย์เอาต์นับว่าสูง 0 เลื่อนไปที่เดิมไม่ได้
            self.pages.append(w)
        self.relayout(keep=False)
        self.vbox.activate()
        if at is not None and keys and keys == self.page_keys:       # หน้าเดิมครบลำดับเดิม (เลิกทำ/ทำซ้ำ/ลดขนาด): จอต้องไม่ขยับ
            self._view_back(at)
            self.render_visible()
            return
        self.goto(min(keep_page, doc.page_count - 1))
        if keep_page:       # แถบเลื่อนยังไม่รู้ความสูงใหม่ -> เด้งไปหน้า 1: ไปอีกครั้งหลังจัดวางเสร็จ
            QTimer.singleShot(0, lambda: self.doc is doc and self.pages and self.goto(self._want))

    def _fit_zoom(self) -> float:
        """ซูมกว้างพอดี. เผื่อที่ให้แถบเลื่อนเสมอ ไม่ว่าตอนนี้มีหรือไม่มี: คิดจากความกว้างที่เห็นตอนนั้น
        หน้าที่สูงเกือบพอดีจอจะวนไม่จบ (มีแถบ → หน้าเล็กลง → ไม่มีแถบ → หน้าใหญ่ขึ้น → มีแถบ …) จอกะพริบค้าง."""
        room = self.maximumViewportSize(); bar = self.verticalScrollBar().sizeHint().width()
        if self.fit == "page":               # 30 = ขอบบน 20 + ล่าง 10 ของหน้า: ไปหน้าไหนก็เห็นครบทั้งบนและล่าง
            w, h = self._fit_size
            return max(0.2, min((room.width() - bar - 60) / w, (room.height() - bar - 30) / h))
        maxw = max(p.rect.width for p in self.doc) or 1
        return max(0.2, (room.width() - bar - 60) / maxw)

    def _middle(self, i: int | None = None):
        """เห็นทั้งหน้า: หน้านั้นอยู่กลางจอแนวนอน (ในไฟล์มีหน้าอื่นที่กว้างกว่าจอ แถบเลื่อนแนวนอนค้างอยู่ที่ขอบ หน้านี้จึงตกขอบขวา)."""
        if self.fit == "page" and self.pages:
            w = self.pages[min(self._current if i is None else i, len(self.pages) - 1)]
            self.horizontalScrollBar().setValue(w.x() + (w.width() - self.viewport().width()) // 2)

    def _page_size(self, i: int) -> tuple:
        r = self.doc[max(0, min(i, self.doc.page_count - 1))].rect
        return max(r.width, 1), max(r.height, 1)

    def relayout(self, keep=True):
        """จัดขนาดทุกหน้าใหม่. keep = จอยังอยู่ที่เดิม (False = ผู้เรียกเลื่อนเอง)."""
        if not self.doc:
            return
        at = self._view_at() if keep and self.pages else None
        if self.fit == "page":
            self._fit_size = self._page_size(self._current)
        if self.fit:
            self.zoom = self._fit_zoom()
        self.bar.hide()
        near = {w.index for w in self._visible_range()}
        for w in self.pages:
            r = self.doc[w.index].rect
            pm = w.pixmap() if w.index in near else None
            w.setFixedSize(int(r.width * self.zoom), int(r.height * self.zoom))
            w.rendered_zoom = None
            if pm is not None and not pm.isNull():   # ภาพเดิมขยายชั่วคราว (ไม่กะพริบขาว) จนกว่าจะวาดใหม่
                d = pm.devicePixelRatio()
                sp = pm.scaled(w.size() * d, Qt.IgnoreAspectRatio, Qt.FastTransformation)
                sp.setDevicePixelRatio(d)
                w.setPixmap(sp)
            else:
                w.clear()
        if at is not None:
            self._view_back(at)
            self._middle()
        self._render_timer.start(120)

    def set_zoom(self, z: float | str | None):
        """z = ขนาด, None / "width" = กว้างพอดี, "page" = เห็นทั้งหน้า."""
        self.finish_inline()
        fit = "width" if z is None else z if isinstance(z, str) else None
        if not self.pages:
            self.fit = fit
            return
        at, page = self._view_at(self.viewport().height() // 2), self._current      # กลางจออยู่ที่เดิม
        self.fit = fit
        if fit is None:
            self.zoom = min(max(z, 0.2), 6.0)
        self.relayout(keep=False)
        self._view_back(at)
        if fit == "page":
            self.goto(page)                  # หน้าที่กำลังดู (เลขในช่องหน้า) ไม่ใช่หน้าที่บังเอิญอยู่กลางจอ: จอเล็กเห็นหลายหน้าพร้อมกัน

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.doc and self.pages and not self.inline_active():
            if self.fit and abs(self._fit_zoom() - self.zoom) > 1e-6:
                sb = self.verticalScrollBar(); end = self.fit == "page" and 0 < sb.value() == sb.maximum()
                self.relayout()
                if end:                       # หน้าสุดท้าย: Qt ดึงจอขึ้นก่อนถึงตรงนี้ ต้องชิดท้ายไว้ ไม่งั้นท้ายหน้าตกขอบ
                    sb.setValue(sb.maximum())
            self._render_timer.start(120)         # จอสูงขึ้น: หน้าที่เพิ่งโผล่มาต้องวาดด้วย ไม่ใช่รอให้เลื่อนก่อน

    def changeEvent(self, e):
        super().changeEvent(e)
        from PySide6.QtCore import QEvent
        if e.type() == getattr(QEvent.Type, "DevicePixelRatioChange", None) or e.type() == QEvent.ScreenChangeInternal:
            self._render_timer.start(50)   # ย้ายหน้าต่างไปจอที่สเกลต่างกัน: วาดใหม่ให้คม

    def _visible_range(self):
        top = self.verticalScrollBar().value()
        bottom = top + self.viewport().height()
        return [w for w in self.pages if w.y() + w.height() >= top and w.y() <= bottom]

    def render_visible(self):
        if not self.doc:
            return
        vis = self._visible_range()
        dpr = _dpr(self.viewport())
        for w in vis:
            pm = w.pixmap()
            stale_dpr = pm is not None and not pm.isNull() and abs(pm.devicePixelRatio() - dpr) > 0.01
            if w.rendered_zoom != self.zoom or stale_dpr:
                page = self.doc[w.index]
                k = self.zoom * dpr
                pix = page.get_pixmap(matrix=pymupdf.Matrix(k, k), alpha=False, annots=True)
                w.setPixmap(_pix_to_qpixmap(pix, dpr))
                w.rendered_zoom = self.zoom
                if w.para_size and w.para_size["live"]:
                    w.para_size["live"].page_drawn()
                if self.inline_active() and getattr(self.inline, "pw", None) is w and hasattr(self.inline, "page_drawn"):
                    self.inline.page_drawn()      # ย้ายจอ/เลื่อนไปไกลแล้วกลับมาระหว่างพิมพ์: วาดสิ่งที่พิมพ์ทับภาพใหม่
        # คืนหน่วยความจำหน้าที่อยู่ไกล
        if vis:
            lo, hi = vis[0].index - 6, vis[-1].index + 6
            for w in self.pages:
                if (w.index < lo or w.index > hi) and w.rendered_zoom is not None:
                    w.clear(); w.rendered_zoom = None
            mid = self.verticalScrollBar().value() + self.viewport().height() // 3
            cur = next((w.index for w in vis if w.y() + w.height() >= mid), vis[0].index)
            if cur != self._current:
                self._current = cur
                self.current_changed.emit(cur)

    def _on_scroll(self, _):
        self.render_visible()

    def goto(self, i: int):
        if 0 <= i < len(self.pages):
            if self.fit == "page" and not self.inline_active() and self._page_size(i) != self._fit_size:
                self._current = i; self.relayout(keep=False); self.container.layout().activate(); self.container.adjustSize(); self.zoom_changed.emit()      # หน้าขนาดอื่นในไฟล์เดียวกัน: เห็นครบทุกหน้า
            self.container.layout().activate()
            self.verticalScrollBar().setValue(self.pages[i].y() - 10 if i else 0)       # หน้าแรก = บนสุดจริงๆ
            self._middle(i)
            self.render_visible()
            self._current = self._want = i
            self.current_changed.emit(i)

    def show_rect(self, i: int, r):
        """ไปหน้า i และเลื่อนให้เห็นกรอบ r (พิกัด pt). เห็นอยู่แล้ว = ไม่เลื่อน."""
        if not 0 <= i < len(self.pages):
            return
        def spot():
            pw = self.pages[i]; q = pw.disp_rect(pymupdf.Rect(r)).translated(pw.x(), pw.y())
            top, left = self.verticalScrollBar().value(), self.horizontalScrollBar().value()
            return q, QRectF(left, top, self.viewport().width(), self.viewport().height()).contains(q)
        if not spot()[1]:
            if i != self.current:
                self.goto(i)
            q, seen = spot()
            if not seen:
                self.ensureVisible(int(q.center().x()), int(q.center().y()), int(min(q.width() / 2 + 40, self.viewport().width() / 2)), int(self.viewport().height() * 0.35))
            self.render_visible()
        self._current = self._want = i
        self.current_changed.emit(i)

    def _sel_follows(self, was):
        """หน้าถูกแก้ (เลิกทำ แทนที่คำ OCR) ทั้งที่ยังเลือกข้อความอยู่: ตัวที่เลือกจำเป็นลำดับในหน้า ลำดับเปลี่ยนแล้ว = เลิกเลือก
        (เดิม: แถบเลือกและ Ctrl+C ได้ข้อความอื่น หรือวาดหน้าไม่ได้). was = ตัวอักษรของหน้านั้นก่อนแก้."""
        now, idx = self.ptext(self.sel["page"]).chars, self.sel["idx"]
        if any(i >= len(now) or i >= len(was.chars) or now[i][0] != was.chars[i][0] or abs(now[i][1].tl - was.chars[i][1].tl) > 0.5 for i in idx):
            self.clear_sel()

    def rerender(self, indexes=None):
        held = self._ptext.get(self.sel["page"]) if self.sel and self.sel["idx"] else None
        for i in (indexes if indexes is not None else set(self._lines) | set(self._objs) | set(self._fields) | set(self._ptext) | set(self._annots) | set(self._sheets) | ({self.sel_area[0]} if self.sel_area else set())):
            self._ptext.pop(i, None)
            self._annots.pop(i, None)
            self._lines.pop(i, None)
            self._fields.pop(i, None)
            self._objs.pop(i, None)
            self._forget_sheet(i)
        if held is not None and self.sel["page"] not in self._ptext:
            self._sel_follows(held)
        for w in self.pages:
            if indexes is None or w.index in indexes:
                w.rendered_zoom = None
        self.render_visible()
        for w in self.pages:
            w.update()

    @property
    def current(self):
        return self._current


# ---------------------------------------------------------------- thumbnails
class _PageCell(QStyledItemDelegate):
    """ช่องของหนึ่งหน้า. หลายหน้าต่อแถว: ทุกช่องกว้างเท่ากัน (ชื่อที่ยาวกว่าต้องไม่ดันแถวให้เหลือน้อยหน้าลง)."""

    def sizeHint(self, o, index):
        s, th = super().sizeHint(o, index), self.parent()
        if th.cols > 1:
            s.setWidth(th.cell_width())
        return s


class ThumbList(QListWidget):
    """แถบหน้า: ลากภาพย่อเพื่อเรียงหน้า, ลากไฟล์ PDF/รูปมาวางเพื่อรวม (แทรกตรงจุดที่วาง), ปุ่มหมุนบนภาพย่อ."""
    reordered = Signal(list)
    files_dropped = Signal(list, int)      # ไฟล์, ตำแหน่งที่แทรก (index ของหน้าใหม่หน้าแรก)
    pages_dropped = Signal(object, int)    # แถบหน้าของอีกหน้าต่างที่ลากหน้ามา, ตำแหน่งที่แทรก
    rotate_page = Signal(int, int)         # หน้า, องศา
    key_page = Signal(int)                 # เลื่อนด้วยคีย์บอร์ด (ลูกศร/PgUp/PgDn/Home/End) -> ไปหน้านั้น
    copy_pressed = Signal()                # กด Ctrl+C บนแถบหน้า -> คัดลอกหน้าที่เลือก
    delete_pressed = Signal()              # กด Delete บนแถบหน้า -> ถามยืนยันลบหน้าที่เลือก
    zoomed = Signal(int)                   # Ctrl + ล้อเมาส์: -1 = ย่อ, +1 = ขยาย
    SMALL, LARGE, MOST = 56, 520, 8        # ภาพหน้ากว้างน้อยสุด/มากสุด (px), แถวละไม่เกินกี่หน้า

    def __init__(self):
        super().__init__()
        self.want = self.cols = 1          # แถวละกี่หน้า: ที่ผู้ใช้เลือก / ที่ได้จริง (แถบแคบวางได้น้อยกว่า)
        self.viewing, self._wheel = -1, 0
        self.setItemDelegate(_PageCell(self))
        self.setObjectName("thumbs")
        self.setViewMode(QListWidget.IconMode)
        self.setFlow(QListWidget.TopToBottom)
        self.setWrapping(False)
        self.setIconSize(QSize(120, 160))
        self.setSpacing(6)
        self.setMovement(QListWidget.Static)     # ไม่ให้ภาพย่อลอยไปทับกัน: ลากแล้วแทรกตามเส้นบอกตำแหน่ง
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)   # setMovement(Static) ปิดรับการวางที่ viewport -> ลากไฟล์/ลากเรียงหน้าไม่ติด
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setMinimumWidth(130)        # ลากขอบแถบหน้าเพื่อขยาย/ย่อ: ภาพย่อโตตามความกว้าง
        self.setResizeMode(QListWidget.Adjust)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)   # ภาพย่อกว้างพอดีเสมอ ไม่มีแถบเลื่อนแนวนอน
        self._doc = None
        self._todo: set[int] = set()        # แถวที่ยังไม่ได้วาดภาพจริง
        self._blank: dict = {}
        self._near_timer = QTimer(self); self._near_timer.timeout.connect(self._near)
        self._resize_timer = QTimer(self); self._resize_timer.setSingleShot(True)
        self._resize_timer.timeout.connect(self._fit_icons)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.setToolTip(tr("ลากไฟล์ PDF/รูปมาวางตรงนี้ = รวมเป็นไฟล์เดียว (แทรกตรงจุดที่วาง)\n"
                        "ลากภาพย่อ = เรียงหน้าใหม่ • ปุ่ม ⟲ ⟳ บนภาพย่อ = หมุนหน้า • คลิกขวา = เมนูหน้า\n"
                        "Ctrl + หมุนล้อเมาส์ = ย่อ/ขยายภาพหน้า"))
        self._drop_at: int | None = None
        self._drop_end = False         # หลายหน้าต่อแถว: วางท้ายแถวนี้ (ไม่ใช่ต้นแถวถัดไป ซึ่งเป็นลำดับเดียวกัน)
        self._drop_pos = QPoint()
        self._edge_timer = QTimer(self); self._edge_timer.setInterval(30); self._edge_timer.timeout.connect(self._edge_scroll)
        self._drop_kind = "files"      # files = ไฟล์จากข้างนอก, move = ย้ายหน้าในไฟล์นี้
        self.setDragEnabled(True)
        self.viewport().setMouseTracking(True)
        self._hover_row = -1
        self.rot_bar = QWidget(self.viewport()); self.rot_bar.setObjectName("rotBar")
        hb = QVBoxLayout(self.rot_bar); hb.setContentsMargins(0, 0, 0, 0); hb.setSpacing(4)
        for text, tip, deg in (("⟳", "หมุนขวา", 90), ("⟲", "หมุนซ้าย", -90)):   # ขวาอยู่บน ซ้ายอยู่ล่าง
            b = QToolButton(self.rot_bar); b.setText(tr(text)); b.setToolTip(tr(tip)); b.setAutoRaise(False)
            b.setFixedSize(26, 24)
            b.clicked.connect(lambda _=False, d=deg: self._rot_clicked(d))
            hb.addWidget(b)
        self.rot_bar.hide()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self.count():   # ไม่ได้เลือกหน้าไหน = หน้าที่กำลังดู
            self.delete_pressed.emit(); e.accept(); return
        if e.key() == Qt.Key_C and e.modifiers() & Qt.ControlModifier:
            self.copy_pressed.emit(); e.accept(); return
        before = self.currentRow()
        super().keyPressEvent(e)
        row = self.currentRow()
        if row != before and 0 <= row < self.count():   # ลูกศรขึ้น-ลง ฯลฯ = เปลี่ยนหน้าที่ดูด้วย (เหมือนคลิก)
            self.scrollToItem(self.item(row))
            self.key_page.emit(row)

    # ---------------------------------------------------------------- ปุ่มหมุนบนภาพย่อ
    def _icon_rect(self, it) -> QRect:
        """กรอบภาพหน้ากระดาษในช่องรายการ (ไม่รวมข้อความ 'หน้า N' ด้านล่าง)."""
        r = self.visualItemRect(it)
        sz = it.icon().availableSizes()
        box = self.iconSize()
        if sz and sz[0].width() > 0 and sz[0].height() > 0:   # สัดส่วนภาพจริง ย่อให้พอดีช่องไอคอน
            k = min(box.width() / sz[0].width(), box.height() / sz[0].height())
            w, h = int(sz[0].width() * k), int(sz[0].height() * k)
        else:
            w, h = box.width(), box.height()
        w, h = min(w, r.width()), min(h, r.height() - 20)
        x = r.center().x() - w // 2
        return QRect(x, r.top() + 2, w, h)

    def _rot_clicked(self, deg):
        if 0 <= self._hover_row < self.count():
            self.rotate_page.emit(self._hover_row, deg)

    def mouseMoveEvent(self, e):
        super().mouseMoveEvent(e)
        it = self.itemAt(e.position().toPoint())
        row = self.row(it) if it else -1
        if row != self._hover_row:
            self._hover_row = row
            if row < 0:
                self.rot_bar.hide()
            else:
                self._place_bar(it); self.rot_bar.show(); self.rot_bar.raise_()

    def _place_bar(self, it):
        ir = self._icon_rect(it); small = self.iconSize().width() < 100      # ภาพเล็ก: ปุ่มเล็กชิดมุมบน ไม่ขวางการคลิก/ลากหน้า
        for b in self.rot_bar.findChildren(QToolButton):
            b.setFixedSize(*(20, 19) if small else (26, 24))
        self.rot_bar.layout().setSpacing(1 if small else 4); self.rot_bar.adjustSize()      # ชิดขอบขวาของภาพย่อ กึ่งกลางแนวตั้ง
        self.rot_bar.move(min(ir.right() - self.rot_bar.width() - (1 if small else 4), self.viewport().width() - self.rot_bar.width() - 2),
                          ir.top() + 6 if small else ir.center().y() - self.rot_bar.height() // 2)

    def leaveEvent(self, e):
        super().leaveEvent(e)
        if not self.rot_bar.geometry().contains(self.viewport().mapFromGlobal(self.cursor().pos())):
            self.rot_bar.hide(); self._hover_row = -1

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        self.rot_bar.hide(); self._hover_row = -1

    # ---------------------------------------------------------------- ลากไฟล์จาก Explorer มาวาง
    @staticmethod
    def _files(md):
        out = []
        for u in md.urls() if md.hasUrls() else []:
            f = u.toLocalFile()
            if f and Path(f).suffix.lower() in (".pdf", *pagetools.IMAGE_EXT):
                out.append(f)
        return out

    def _line(self, y: int) -> range:
        """แถวของภาพหน้าที่ความสูง y (ช่องว่างใต้แถว = แถวนั้น, เหนือแถวแรก = แถวแรก)."""
        top = lambda i: self.visualItemRect(self.item(i)).top()
        a, z = 0, self.count() - 1
        while a < z:                     # หน้าสุดท้ายที่ขอบบนไม่เลย y (ขอบบนเรียงจากน้อยไปมากเสมอ)
            m = (a + z + 1) // 2
            a, z = (m, z) if top(m) <= y else (a, m - 1)
        t, first, last = top(a), a, a
        while first > 0 and top(first - 1) == t:
            first -= 1
        while last + 1 < self.count() and top(last + 1) == t:
            last += 1
        return range(first, last + 1)

    def _insert_index(self, pos) -> int:
        """วางตรงนี้ = แทรกก่อนหน้าที่เท่าไร. ชี้ช่องว่างระหว่างหน้าหรือข้างหน้า = ที่ใกล้สุด (เดิมได้หน้าแรกสุด)."""
        self._drop_end = False
        if not self.count():
            return 0
        line = self._line(pos.y()); rect = lambda i: self.visualItemRect(self.item(i))
        if self.cols == 1:
            return line[-1] + (1 if pos.y() > rect(line[-1]).center().y() else 0)
        if line[-1] == self.count() - 1 and pos.y() > max(rect(i).bottom() for i in line):       # ใต้แถวสุดท้าย = ต่อท้าย
            at = self.count()
        else:
            at = next((i for i in line if pos.x() < rect(i).center().x()), line[-1] + 1)
        self._drop_end = at > line[-1]
        return at

    @staticmethod
    def _internal(md) -> bool:
        return md.hasFormat("application/x-qabstractitemmodeldatalist")

    def _drag_source(self, e):
        """แถบหน้าที่ภาพย่อถูกลากมา (อาจเป็นของอีกหน้าต่าง)."""
        return e.source()

    def _foreign(self, e):
        """ลากหน้ามาจากแถบหน้าอื่น (คนละไฟล์) -> แถบนั้น, ไม่ใช่ = None."""
        src = self._drag_source(e) if self._internal(e.mimeData()) else None
        return src if isinstance(src, ThumbList) and src is not self else None

    def dragEnterEvent(self, e):
        if self._foreign(e) and self._doc is None:      # ยังไม่มีไฟล์ให้แทรก
            e.ignore(); return
        if self._files(e.mimeData()) or self._internal(e.mimeData()):
            e.acceptProposedAction(); return
        super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        md = e.mimeData()
        if self._foreign(e) and self._doc is None:
            e.ignore(); return
        if self._files(md) or self._internal(md):
            self._drop_kind = "files" if self._files(md) or self._foreign(e) else "move"
            self._drop_pos = e.position().toPoint(); self._drop_at = self._insert_index(self._drop_pos)
            self._edge_timer.start() if self._edge_step() and not self._edge_timer.isActive() else None
            self.viewport().update()
            e.setDropAction(Qt.CopyAction if self._drop_kind == "files" else Qt.MoveAction)
            e.accept(); return
        super().dragMoveEvent(e)

    def _edge_step(self) -> int:
        """ลากใกล้ขอบบน/ล่าง: เลื่อนรอบละกี่ px (ยิ่งชิดขอบยิ่งเร็ว), 0 = ไม่ได้อยู่ใกล้ขอบ."""
        y, h, near = self._drop_pos.y(), self.viewport().height(), 44
        deep = near - y if y < near else y - (h - near) if y > h - near else 0
        return 0 if deep <= 0 else (-1 if y < near else 1) * (3 + min(deep, near) // 2)

    def _edge_scroll(self):
        """ลากค้างไว้ใกล้ขอบ = เลื่อนต่อเอง ไม่ต้องขยับเมาส์ (ไฟล์หลายหน้า)."""
        sb, step = self.verticalScrollBar(), self._edge_step() if self._drop_at is not None else 0
        if not step or not sb.minimum() <= sb.value() + (1 if step > 0 else -1) <= sb.maximum():
            self._edge_timer.stop(); return
        sb.setValue(sb.value() + step); self._drop_at = self._insert_index(self._drop_pos); self.viewport().update()

    def _drag_over(self):
        self._drop_at, self._drop_end = None, False; self._edge_timer.stop(); self.viewport().update()

    def move_order(self, rows: list[int], at: int) -> list[int]:
        """ลำดับหน้าใหม่เมื่อย้ายหน้าที่เลือก (rows) ไปแทรกก่อนตำแหน่ง at (นับตามลำดับเดิม)."""
        rows = sorted(set(rows))
        keep = [r for r in range(self.count()) if r not in rows]
        before = [r for r in keep if r < at]
        after = [r for r in keep if r >= at]
        return [self.item(r).data(Qt.UserRole) for r in before + rows + after]

    def dragLeaveEvent(self, e):
        self._drag_over()
        super().dragLeaveEvent(e)

    def dropEvent(self, e):
        files = self._files(e.mimeData())
        if files:
            at = self._insert_index(e.position().toPoint())
            self._drag_over()
            e.acceptProposedAction()
            self.files_dropped.emit(files, at)
            return
        if not self._internal(e.mimeData()):
            e.ignore(); return
        at = self._insert_index(e.position().toPoint())
        self._drag_over()
        src = self._foreign(e)
        if src is not None:              # มาจากอีกไฟล์ = คัดลอกหน้ามาแทรก (ต้นทางไม่เปลี่ยน)
            e.setDropAction(Qt.CopyAction); e.accept()
            if self._doc is not None and src.selected_pages():
                QTimer.singleShot(0, lambda: self.pages_dropped.emit(src, at))
            return
        rows = sorted(self.row(it) for it in self.selectedItems())
        e.setDropAction(Qt.CopyAction)   # จัดการเอง: ไม่ให้ Qt ลบรายการต้นทาง
        e.accept()
        if not rows:
            return
        order = self.move_order(rows, at)
        self.moved_pages = [self.item(r).data(Qt.UserRole) for r in rows]
        if order != sorted(order):
            QTimer.singleShot(0, lambda: self.reordered.emit(order))   # หลังจบการลาก ค่อยเรียงไฟล์ใหม่

    def _drop_text(self, fm, room: int) -> str:
        """คำบนป้ายบอกที่วางหน้า: แบบเต็มถ้าที่พอ ไม่พอใช้แบบสั้น (แถบหน้าแคบเคยตัดหัวท้ายจนอ่านไม่ออก)."""
        n = self._drop_at + 1
        if self._drop_kind == "move":
            sel = sorted(self.row(it) for it in self.selectedItems()); n -= sum(1 for r in sel if r < self._drop_at)
            words = [tr(f"วางเป็นหน้า {n}") if len(sel) <= 1 else tr(f"วาง {len(sel)} หน้า เริ่มหน้า {n}"), tr(f"หน้า {n}")]
        else:
            words = [tr(f"แทรกที่นี่ (ก่อนหน้า {n})"), tr(f"ก่อนหน้า {n}")] if self._drop_at < self.count() else [tr("ต่อท้ายไฟล์")]
        return next((t for t in words if fm.horizontalAdvance(t) <= room), words[-1])

    def paintEvent(self, e):
        super().paintEvent(e)
        if self._drop_at is None:
            return
        if self.cols > 1 and self.count():
            return self._paint_between()
        if self.count() == 0:
            y = 20
        elif self._drop_at >= self.count():
            y = self.visualItemRect(self.item(self.count() - 1)).bottom() + 3
        elif self._drop_at == 0:
            y = self.visualItemRect(self.item(0)).top() - 2
        else:   # กึ่งกลางช่องว่างระหว่างสองหน้า
            y = (self.visualItemRect(self.item(self._drop_at - 1)).bottom() + self.visualItemRect(self.item(self._drop_at)).top()) // 2
        y = max(3, min(y, self.viewport().height() - 11))      # ปลายหน้าอยู่นอกจอ: เส้นและคำยังต้องเห็น
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.Antialiasing)
        W = self.viewport().width()
        ink = chrome.color("ink")         # วาดบนพื้นของแถบหน้า (ไม่ใช่กระดาษ): สีตามธีม เดิมดำตายตัว ธีมมืดมองไม่เห็น
        p.setPen(QPen(ink, 3)); p.drawLine(8, y, W - 8, y)
        p.setBrush(ink); p.setPen(Qt.NoPen)   # ลูกศรสองข้าง: เห็นตำแหน่งแทรกชัดแม้ไม่ดูสี
        p.drawPolygon(QPolygon([QPoint(1, y - 6), QPoint(9, y), QPoint(1, y + 6)]))
        p.drawPolygon(QPolygon([QPoint(W - 1, y - 6), QPoint(W - 9, y), QPoint(W - 1, y + 6)]))
        f = p.font(); f.setBold(True); p.setFont(f)
        self._drop_label(p, W // 2, y, ink)
        p.end()

    def _drop_label(self, p, x: int, y: int, ink):
        """ป้ายคำคร่อมเส้นที่ (x, y) ไม่บังชื่อหน้า และไม่เลยขอบแถบ."""
        W = self.viewport().width(); txt = self._drop_text(p.fontMetrics(), W - 34)
        w = min(p.fontMetrics().horizontalAdvance(txt) + 10, W - 24)
        box = QRect(min(max(x - w // 2, 2), W - w - 3), max(0, min(y - 9, self.viewport().height() - 20)), w, 18)
        p.setBrush(Qt.NoBrush)
        p.fillRect(box, chrome.color("bar")); p.setPen(QPen(ink, 1)); p.drawRect(box)
        p.drawText(box, Qt.AlignCenter, txt)

    def _paint_between(self):
        """หลายหน้าต่อแถว: เส้นตั้งระหว่างสองหน้า + ลูกศรบนล่าง + ป้ายคำ."""
        rect = lambda i: self.visualItemRect(self.item(i)); at, n = self._drop_at, self.count()
        end = self._drop_end or at >= n; r = rect(at - 1) if end else rect(at); mates = [rect(i) for i in self._line(r.top())]
        x = min(max(r.right() + 1 + self.spacing() // 2 if end else r.left() - self.spacing() // 2, 7), self.viewport().width() - 8)
        top, low = r.top() + 2, max(q.bottom() for q in mates) - 2
        p = QPainter(self.viewport()); p.setRenderHint(QPainter.Antialiasing); ink = chrome.color("ink")
        p.setPen(QPen(ink, 3)); p.drawLine(x, top, x, low)
        p.setBrush(ink); p.setPen(Qt.NoPen)
        p.drawPolygon(QPolygon([QPoint(x - 6, top - 2), QPoint(x + 6, top - 2), QPoint(x, top + 7)]))
        p.drawPolygon(QPolygon([QPoint(x - 6, low + 2), QPoint(x + 6, low + 2), QPoint(x, low - 7)]))
        f = p.font(); f.setBold(True); p.setFont(f)
        self._drop_label(p, x, (top + low) // 2, ink)
        p.end()

    def sizeHint(self):
        return QSize(170, 400)

    def _icon_for(self, page) -> QIcon:
        d = _dpr(self)
        isz = self.iconSize()
        s = min(isz.width() / page.rect.width, isz.height() / page.rect.height) * d
        pix = page.get_pixmap(matrix=pymupdf.Matrix(s, s), alpha=False)
        return QIcon(_pix_to_qpixmap(pix, d))

    def _target_icon(self) -> QSize:
        # คิดจากความกว้างของแถบเอง (เผื่อแถบเลื่อนไว้เสมอ) — ไม่ใช้ความกว้างที่เหลือหลังแถบเลื่อน
        # (เดิม: ภาพใหญ่ -> มีแถบเลื่อน -> ที่แคบลง -> ภาพเล็ก -> แถบเลื่อนหาย -> ภาพใหญ่ ... วนไปมา/ล้นแนวนอน)
        most = next((n for n in range(self.MOST, 1, -1) if self._icon_width(n) >= self.SMALL), 1)
        n = min(self.want, most); w = min(self._icon_width(n), self.LARGE)
        w = w if n > 1 else max(100, w)
        if n != self.cols:
            self._lay(n)
        return QSize(w, int(w * 4 / 3))

    def _icon_width(self, n: int) -> int:
        """ภาพกว้างเท่าไรเมื่อวางแถวละ n หน้า (22 = กรอบและระยะรอบภาพของช่อง)."""
        room = self.width() - 2 * self.frameWidth() - self.verticalScrollBar().sizeHint().width()
        return (room - (n + 1) * self.spacing() - (4 if n > 1 else 0)) // n - 22      # 4: Qt ขึ้นแถวใหม่ก่อนชิดขอบพอดี

    def cell_width(self) -> int:
        return self.iconSize().width() + 22

    def _lay(self, n: int):
        self.cols = n
        self.setFlow(QListWidget.TopToBottom if n == 1 else QListWidget.LeftToRight); self.setWrapping(n > 1)

    def set_columns(self, n: int, at: QPoint | None = None) -> bool:
        """ย่อ/ขยายภาพหน้า = แถวละ n หน้า. หน้าที่ชี้อยู่ (หรือหน้าที่กำลังดู) ยังอยู่ในสายตา. คืน False = ได้เท่าเดิม."""
        was = self.cols; self.want = min(max(1, n), self.MOST); seen = self._seen(); it = self.itemAt(at) if at is not None else None
        keep = self.row(it) if it else self.viewing if self.viewing in seen else seen.start
        y = self.visualItemRect(self.item(keep)).center().y() if self.count() else 0
        self._fit_icons()
        if self.count():
            now = self.visualItemRect(self.item(keep)).center().y()      # ถามก่อนอ่านแถบเลื่อน: การถามทำให้ Qt จัดช่องใหม่ แถบเลื่อนเปลี่ยนค่า
            sb = self.verticalScrollBar(); sb.setValue(sb.value() + now - y)
        return self.cols != was

    def page_text(self, i: int) -> str:
        """ชื่อใต้ภาพ: แบบเต็มถ้าที่พอ. หน้าที่กำลังดูมีคำหรือเครื่องหมายบอกเสมอ ไม่ใช่สีอย่างเดียว."""
        n = i + 1; words = [tr(f"หน้า {n} · กำลังดู"), tr(f"{n} · กำลังดู"), f"▶ {n}"] if i == self.viewing else [tr(f"หน้า {n}"), str(n)]
        f = QFont(self.font()); f.setBold(True); fm = QFontMetrics(f); room = self.iconSize().width() + (2 if self.cols > 1 else -16)      # แถวละหน้า: ช่องโตตามชื่อได้ แต่ต้องไม่เลยขอบแถบ
        return next((t for t in words if fm.horizontalAdvance(t) <= room), words[-1])

    def mark(self, i: int):
        """หน้า i = หน้าที่กำลังดู."""
        was, self.viewing = self.viewing, i
        for k in {was, i}:
            if 0 <= k < self.count() and self.item(k).text() != (t := self.page_text(k)):
                self.item(k).setText(t)

    def wheelEvent(self, e):
        if not e.modifiers() & Qt.ControlModifier:
            return super().wheelEvent(e)
        self._wheel += e.angleDelta().y(); e.accept()      # แผ่นสัมผัสส่งมาทีละนิด: ครบหนึ่งจังหวะของล้อจึงเปลี่ยน
        while abs(self._wheel) >= 120:
            step = 1 if self._wheel > 0 else -1; self._wheel -= 120 * step; self._zoom_at = e.position().toPoint(); self.zoomed.emit(step)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if e.size().width() != e.oldSize().width():   # สูงเปลี่ยน/แถบเลื่อนโผล่-หาย ไม่ต้องย่อขยายภาพ
            self._resize_timer.start(150)

    def _fit_icons(self):
        """ความกว้างแถบหน้าเปลี่ยน -> ภาพย่อขนาดตามแถบ (วาดใหม่ให้คม)."""
        was = self.cols; t = self._target_icon()
        if was == self.cols and abs(t.width() - self.iconSize().width()) * self.cols < 8:
            return
        self.setIconSize(t)
        doc = self._doc
        if doc is None:
            return
        for i in range(min(self.count(), doc.page_count)):
            self._wait_icon(i); self.item(i).setText(self.page_text(i))
        self.rot_bar.hide(); self._hover_row = -1

    def load(self, doc):
        self.clear(); self._todo.clear()
        self._doc, self.viewing = doc, -1
        if not doc:
            return
        self.setIconSize(self._target_icon())
        for i in range(doc.page_count):
            it = QListWidgetItem(self.page_text(i))
            it.setData(Qt.UserRole, i)
            it.setTextAlignment(Qt.AlignHCenter)
            self.addItem(it); self._wait_icon(i)

    # ---- ภาพย่อวาดเฉพาะหน้าที่เห็น + รอบๆ (วาดครบทุกหน้าทุกครั้ง: เลิกทำ 1 ขั้นในไฟล์สแกน 200 หน้า = รอ 5 วินาที)
    def _wait_icon(self, i):
        """ใส่กระดาษเปล่าขนาดเท่าภาพจริงไว้ก่อน (ช่องไม่ขยับเมื่อภาพจริงมา)."""
        try:
            d = _dpr(self); r = self._doc[self.item(i).data(Qt.UserRole)].rect; isz = self.iconSize()
            s = min(isz.width() / r.width, isz.height() / r.height) * d; q = (r * pymupdf.Matrix(s, s)).irect; key = (q.width, q.height, d)
            if key not in self._blank:
                if len(self._blank) > 40:
                    self._blank.clear()
                pm = QPixmap(max(1, q.width), max(1, q.height)); pm.fill(chrome.paper("sheet")); pm.setDevicePixelRatio(d); self._blank[key] = QIcon(pm)
            self.item(i).setIcon(self._blank[key]); self._todo.add(i)
        except Exception:                # หน้าเสีย: ยังต้องมีช่องของมัน (เลขหน้าอื่นไม่เลื่อน)
            self.item(i).setIcon(QIcon()); self._todo.discard(i)

    def _draw_icon(self, i):
        self._todo.discard(i)
        try:
            self.item(i).setIcon(self._icon_for(self._doc[self.item(i).data(Qt.UserRole)]))
        except Exception:
            self.item(i).setIcon(QIcon())

    def _seen(self) -> range:
        """แถวที่เห็นบนจอตอนนี้."""
        if not self.count():
            return range(0)
        vp = self.viewport().rect(); line = self._line(vp.top()); a = b = line.start
        if max(self.visualItemRect(self.item(i)).bottom() for i in line) < vp.top():      # แถวนั้นพ้นขอบบนไปหมดแล้ว
            a = b = min(line.stop, self.count() - 1)
        while b < self.count() and self.visualItemRect(self.item(b)).top() <= vp.bottom():
            b += 1
        return range(a, b)

    def _near(self):
        """ว่างอยู่: วาดหน้ารอบๆ ที่เห็นไว้ล่วงหน้าทีละหน้า เลื่อนต่อจึงไม่ต้องรอ."""
        r = self._seen(); i = min((k for k in self._todo if r.start - 12 <= k < r.stop + 12), key=lambda k: abs(k - r.start), default=None)
        if i is None or self._doc is None or not self.isVisible():
            self._near_timer.stop(); return
        self._draw_icon(i)

    def viewportEvent(self, e):
        if e.type() == QEvent.Paint and self._todo and self._doc is not None:
            t = time.monotonic()
            for i in self._seen():       # ก่อนระบายจอ: ผู้ใช้ไม่เห็นกระดาษเปล่า. สแกนหนัก: ใช้ไม่เกิน 20 ms ที่เหลือตัวจับเวลาวาดตามทันที เลื่อนจึงไม่กระตุก
                if i in self._todo and time.monotonic() - t < 0.02:
                    self._draw_icon(i)
            if self._todo and not self._near_timer.isActive():
                self._near_timer.start(15)
        return super().viewportEvent(e)

    def refresh_pages(self, doc, pages):
        """วาดภาพย่อของหน้าเหล่านี้ใหม่. หน้าเปลี่ยนแนว (หมุน): Qt ปรับขนาดช่องของหน้านั้น แต่ไม่เลื่อนช่องถัดไปให้
        ภาพย่อจึงทับกันจนกว่าหน้าต่างจะถูกจัดใหม่ — ต้องสั่งจัดเอง และให้หน้าที่หมุนอยู่ที่เดิมบนจอ."""
        self._doc = doc; pages = [i for i in pages if 0 <= i < self.count()]
        if not pages:
            return
        shape = lambda: [self.item(i).icon().availableSizes() for i in pages]
        was, seen, row, bar = shape(), self._seen(), self._hover_row, self.rot_bar.isVisible()
        keep = row if bar and row in pages else next((i for i in pages if i in seen), seen.start)
        top = lambda: self.visualItemRect(self.item(keep)).top()
        y = top()
        for i in pages:
            self._wait_icon(i)
        if shape() != was:
            self.doItemsLayout(); sb = self.verticalScrollBar(); sb.setValue(sb.value() + top() - y)
            if bar and 0 <= row < self.count():      # ปุ่มหมุนยังอยู่ใต้เมาส์ กดซ้ำได้เลย
                self._hover_row = row; r = self.visualItemRect(self.item(row))
                if not r.contains(self.rot_bar.geometry()):
                    self._place_bar(self.item(row))
                self.rot_bar.show(); self.rot_bar.raise_()
        for i in self._seen():
            if i in self._todo and i in pages:
                self._draw_icon(i)

    def selected_pages(self):
        return sorted(it.data(Qt.UserRole) for it in self.selectedItems())


class DocTab:
    """1 แท็บ = 1 ไฟล์: หน้าจอ, ภาพย่อ, ประวัติเลิกทำ และค่าป้องกันของไฟล์นั้น."""

    def __init__(self):
        self.viewer = DocViewer()
        self.viewer.state = self
        self.thumbs = ThumbList()
        self.doc: pymupdf.Document | None = None
        self.path: Path | None = None
        self.history: list[dict] = []   # [{"data": ไฟล์ก่อนแก้, "msg": สิ่งที่แก้}] — ใช้เลิกทำ/แผงประวัติ
        self.redo: list[dict] = []      # ขั้นที่ย้อนไปแล้ว (ทำซ้ำได้)
        self.base_msg = "เปิดไฟล์"
        self._dirty = False
        self.rev = 0                    # เพิ่มทุกครั้งที่แก้ (สำรองอัตโนมัติดูว่ามีอะไรใหม่ไหม)
        self.rec_key, self.rec_saved, self.rec_cost, self.rec_time = uuid.uuid4().hex, None, 0.0, 0.0
        self.disk: tuple | None = None  # ลายนิ้วมือไฟล์บนดิสก์ตอนเปิด/บันทึกล่าสุด
        self.digest: str | None = None  # เนื้อไฟล์นั้น (เวลาแก้บนไดรฟ์เครือข่ายขยับเองได้)
        self.signed = False             # มีลายเซ็นดิจิทัลที่ยังใช้ได้: บันทึกทับ = ลายเซ็นใช้ไม่ได้
        self.security: dict | None = None
        self.disk_pw = ""               # รหัสที่เปิดไฟล์บนดิสก์ได้ (security = รหัสที่จะใช้ตอนบันทึก อาจเพิ่งเปลี่ยน)
        self.copies_to: Path | None = None      # โฟลเดอร์ที่ 'บันทึกเป็นอีกไฟล์' ครั้งก่อนเก็บไว้
        self.ocr_worker = None          # OCR อัตโนมัติที่กำลังอ่านหน้าของแท็บนี้
        self.cell_style = None          # (รูปแบบ, ขนาด หรือ None = พอดีช่อง) ที่ผู้ใช้เลือกเองตอนพิมพ์ลงช่อง □ ○
        self.fill_style = None          # ฟอนต์/ขนาด/สีที่ผู้ใช้เลือกเองตอนพิมพ์ลงช่องว่างในแบบฟอร์ม (None = ตามแบบฟอร์ม)
        self.auto_ocr_tried: set = set()   # หน้าที่ลอง OCR อัตโนมัติแล้ว (ไม่ทำซ้ำ)
        self.ocr_langs: list | None = None      # ภาษาที่ผู้ใช้เลือกให้ไฟล์นี้ (None = อัตโนมัติ)
        self.ocr_reads: dict = {}       # รหัสหน้า (page_keys) -> อ่านไปแล้วอย่างไร (ocr_ui.Read)

    @property
    def language(self) -> str:
        return "+".join(self.ocr_langs) if self.ocr_langs else ocrlang.AUTO

    @property
    def step(self) -> tuple:
        """ไฟล์อยู่ขั้นไหน: ค่าเดิม = ไม่มีใครแก้ ย้อน หรือทำซ้ำตั้งแต่ดูครั้งก่อน."""
        return self.rev, len(self.history), len(self.redo)

    @property
    def dirty(self) -> bool:
        return self._dirty

    @dirty.setter
    def dirty(self, on: bool):
        self._dirty = bool(on)
        if on:
            self.rev += 1
        else:
            self.drop_backup()          # บันทึกแล้ว/ย้อนกลับแล้ว: ไม่ต้องเก็บสำเนา

    # ---- สำรองงานที่ยังไม่บันทึก (core/recovery.py)
    def backup(self, force: bool = False):
        """เก็บสำเนาถ้ามีอะไรใหม่. คืน Future หรือ None (ไม่มีอะไรต้องทำ). เรียกในเธรดหลักเท่านั้น."""
        ie = self.viewer.inline if self.doc is not None and self.viewer.inline_active() else None
        typing = ie.text() if ie is not None else ""
        if typing == getattr(ie, "original", ""):
            typing = ""
        state = (self.rev, typing)
        if self.doc is None or not (self._dirty or typing) or state == self.rec_saved:
            return None
        t = time.monotonic()
        if not force and t - self.rec_time < 30 * self.rec_cost:      # ไฟล์ใหญ่มาก: เว้นระยะ ไม่ให้หน้าจอหน่วงบ่อย
            return None
        kw = dict(encryption=pymupdf.PDF_ENCRYPT_AES_256, **self.security) if self.security else dict(encryption=pymupdf.PDF_ENCRYPT_NONE)
        hid = getattr(self.viewer.window(), "_tb_hidden", None)       # กล่องข้อความที่กำลังแก้ถูกซ่อนไว้: สำเนาต้องเห็นกล่อง
        hid = hid if hid and ie is not None and getattr(ie, "xref", None) == hid[0] else None
        try:
            if hid:
                self.doc.xref_set_key(hid[0], "F", hid[1] or "4")
            data = self.doc.tobytes(**kw)
        finally:
            if hid:
                self.doc.xref_set_key(hid[0], "F", "2")
        self.rec_saved, self.rec_time, self.rec_cost = state, time.monotonic(), time.monotonic() - t
        meta = {"name": self.path.name if self.path else tr("ไม่มีชื่อ") + ".pdf", "path": str(self.path) if self.path else None, "disk": self.disk,
                "time": time.time(), "pages": self.doc.page_count, "typing": "" if self.security else typing, "version": VERSION}
        return recovery.STORE.save(self.rec_key, data, meta)

    def drop_backup(self):
        if self.rec_saved is not None:
            self.rec_saved = None
            return recovery.STORE.drop(self.rec_key)


def _tab_attr(name, default):
    return property(lambda self: getattr(self.cur, name) if self.cur else default(),
                    lambda self, v: setattr(self.cur, name, v) if self.cur else None)


# ---------------------------------------------------------------- updater
class UpdateCheck(QThread):
    found = Signal(object)
    failed = Signal(str)

    def __init__(self, timeout: float = 10):
        super().__init__()
        self.timeout = timeout

    def run(self):
        try:
            from core.updater import latest_release
            self.found.emit(latest_release(self.timeout))
        except Exception as e:
            self.failed.emit(str(e))


class UpdateDownload(QThread):
    progressed = Signal(str, int, int)
    done = Signal(int, int)
    failed = Signal(str)

    def __init__(self, rel):
        super().__init__()
        self.rel, self.cancel = rel, False

    def run(self):
        try:
            from core.updater import download_update
            n, b = download_update(self.rel, lambda m, d, t: (self.progressed.emit(m, d, t), not self.cancel)[1])
            self.done.emit(n, b)
        except Exception as e:
            self.failed.emit(str(e))


REOPEN_FILE = "_reopen.json"   # ไฟล์ที่ผู้ใช้สั่งเปิดตอนโปรแกรมต้องปิดไปอัปเดต -> เปิดคืนหลังอัปเดต


class StartupUpdate(QDialog):
    """เปิดโปรแกรม = ตรวจอัปเดตก่อนทุกครั้ง (บังคับ). มีเวอร์ชันใหม่ -> โหลด ติดตั้ง เปิดใหม่ให้เอง ข้ามไม่ได้.
    ไม่มีอินเทอร์เน็ต/เซิร์ฟเวอร์ไม่ตอบใน CHECK_SECS -> เปิดใช้งานต่อ (ไม่ล็อกคนออกจากงาน) แล้วแจ้งในบันทึก."""
    CHECK_SECS = 6

    def __init__(self):
        super().__init__(None, Qt.Dialog | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setObjectName("card"); self.setFixedWidth(420)
        v = QVBoxLayout(self); v.setContentsMargins(24, 20, 24, 20); v.setSpacing(10)
        t = QLabel(tr(f"PDFThai v{VERSION}")); t.setStyleSheet("font-size:17px; font-weight:bold;")
        self.msg = QLabel(tr("[กำลังตรวจ] ตรวจสอบอัปเดตก่อนเปิดโปรแกรม…")); self.msg.setWordWrap(True)
        self.bar = QProgressBar(); self.bar.setRange(0, 0); self.bar.setTextVisible(False); self.bar.setFixedHeight(8)
        self.note = QLabel(tr("อัปเดตเป็นแบบบังคับ — ใช้เวลาไม่กี่วินาที")); self.note.setObjectName("sub"); self.note.setWordWrap(True)
        for x in (t, self.msg, self.bar, self.note):
            v.addWidget(x)
        self.result = "open"      # open = เปิดโปรแกรมต่อ, restart = ปิดเพื่อติดตั้งแล้ว
        self.warn = None          # ข้อความเตือนที่จะลงบันทึกหลังหน้าต่างหลักเปิด
        self.rel = None
        self._chk = UpdateCheck(self.CHECK_SECS)
        self._chk.found.connect(self._found); self._chk.failed.connect(self._offline)
        self._timer = QTimer(self, singleShot=True, interval=int(self.CHECK_SECS * 1000) + 1500)
        self._timer.timeout.connect(lambda: self._offline("หมดเวลา"))

    def run(self) -> str:
        _run(self._chk); self._timer.start()
        self.exec()
        return self.result

    def _offline(self, e):
        if self.rel is not None or not self.isVisible():
            return
        self._timer.stop()
        self.warn = f"ตรวจสอบอัปเดตไม่ได้ ({e}) — เปิดใช้งานเวอร์ชันเดิม v{VERSION} ไปก่อน จะตรวจอีกครั้งตอนเปิดโปรแกรมครั้งถัดไป"
        self.accept()

    def _found(self, rel):
        from core.updater import parse_version
        self._timer.stop()
        if not self.isVisible():
            return
        if rel is None or parse_version(rel.version) <= parse_version(VERSION):
            self.accept(); return
        self.rel = rel
        self.msg.setText(tr(f"[อัปเดต] มีเวอร์ชันใหม่ v{rel.version} — กำลังโหลด…"))
        self.note.setText(tr("ห้ามปิดหน้าต่างนี้ — เสร็จแล้วโปรแกรมจะติดตั้งและเปิดใหม่ให้เอง"))
        self._dl = UpdateDownload(rel)
        self._dl.progressed.connect(self._prog)
        self._dl.done.connect(self._downloaded)
        self._dl.failed.connect(self._dl_failed)
        _run(self._dl)

    def _prog(self, m, d, t):
        if t:
            self.bar.setRange(0, 1000); self.bar.setValue(int(d / t * 1000))
            self.note.setText(tr(f"{m}  {d / 2**20:.1f} / {t / 2**20:.1f} MB"))

    def _dl_failed(self, e):
        self.warn = f"อัปเดตเป็น v{self.rel.version} ไม่สำเร็จ ({e}) — เปิดใช้งานเวอร์ชันเดิมไปก่อน จะลองใหม่ตอนเปิดครั้งถัดไป"
        self.accept()

    def _downloaded(self, n, nbytes):
        self.msg.setText(tr(f"[ติดตั้ง] โหลด v{self.rel.version} เสร็จ — กำลังติดตั้งและเปิดใหม่…"))
        self.result = "restart"
        self.accept()

    def keyPressEvent(self, e):   # Esc ปิดหน้าต่างไม่ได้ (บังคับอัปเดต)
        if e.key() != Qt.Key_Escape:
            super().keyPressEvent(e)

    def closeEvent(self, e):
        e.ignore()


def _startup_update(files: list[str]) -> tuple[bool, str | None]:
    """คืน (เปิดโปรแกรมต่อไหม, ข้อความเตือน). เฉพาะตัว exe บน Windows; รันจากซอร์ส/ทดสอบ = ข้าม."""
    from core.updater import apply_and_restart, can_self_update, parse_version, pending_version
    if not can_self_update() or "--no-update-check" in sys.argv:
        return True, None
    reopen = app_dir() / REOPEN_FILE
    pend = pending_version()
    if pend and parse_version(pend) >= parse_version(VERSION):  # โหลดค้างไว้จากครั้งก่อน หรือย้ายไฟล์ไม่ครบ -> ติดตั้งเลย
        if "--updated" in sys.argv:        # เพิ่งลองแล้วไม่สำเร็จ: เปิดให้ใช้ก่อน ไม่วนติดตั้งซ้ำ
            sys.argv.remove("--updated")
            return True, f"ยังติดตั้ง v{pend} ไม่ได้ เพราะไฟล์ของโปรแกรมถูกใช้อยู่ (ผู้ใช้อื่นหรือเครื่องอื่นเปิดจากโฟลเดอร์เดียวกัน) — เปิดใช้งาน v{VERSION} ไปก่อน จะลองใหม่ตอนเปิดครั้งถัดไป"
        restart = True
    elif "--updated" in sys.argv:          # เพิ่งอัปเดตเสร็จ ไม่ต้องตรวจซ้ำ
        return True, None
    else:
        dlg = StartupUpdate()
        restart = dlg.run() == "restart"
        if not restart:
            return True, dlg.warn
    try:
        reopen.write_text(json.dumps(list(dict.fromkeys(_reopen_files() + files)), ensure_ascii=False), encoding="utf-8")      # ดับเบิลคลิกอีกไฟล์ตอนกำลังติดตั้ง: ไฟล์แรกต้องไม่หายจากรายการ
    except Exception:
        pass
    apply_and_restart()
    return False, None


def _reopen_files() -> list[str]:
    f = app_dir() / REOPEN_FILE
    try:
        files = json.loads(f.read_text(encoding="utf-8")); f.unlink()
        return [x for x in files if isinstance(x, str) and os.path.exists(x)]
    except Exception:
        return []


# ---------------------------------------------------------------- main window
PAGES_MIME = "application/x-pdfthai-pages"  # คลิปบอร์ด: หน้าที่คัดลอกจากแถบหน้า (ไฟล์ PDF ย่อยทั้งก้อน)
TB_MIME = "application/x-pdfthai-textbox"   # คลิปบอร์ด: กล่องข้อความคอมเมนต์ (ข้อความ + รูปแบบ + ขนาด)


def release_clipboard():
    """ก่อนปิดโปรแกรม: คืนคลิปบอร์ดที่เป็นข้อมูลเฉพาะของเรา (หน้า/กล่องข้อความ) — ปล่อยไว้ Qt จะทำลายหลัง Python ปิดแล้ว = โปรแกรมล้มตอนปิด.
    ข้อความธรรมดาที่ติดมาด้วยยังวางในโปรแกรมอื่นได้."""
    cb = QApplication.clipboard()
    md = cb.mimeData()
    if md is not None and (md.hasFormat(PAGES_MIME) or md.hasFormat(TB_MIME)):
        text = md.text() if md.hasText() else ""
        cb.setText(text) if text else cb.clear()


BACKUP_MS = 8000       # สำรองงานที่ยังไม่บันทึกทุกกี่มิลลิวินาที (ทำเฉพาะเมื่อมีการแก้ใหม่)
_COMPARE: list = []   # หน้าต่างเปรียบเทียบที่เปิดอยู่
_WINDOWS: list = []   # ทุกหน้าต่างหลักในโปรแกรม (ลากแท็บออก = หน้าต่างใหม่ในโปรแกรมเดียวกัน)


_WAITING: list = []       # ไฟล์ที่ดับเบิลคลิกใน Explorer ตอนโปรแกรมกำลังถามอะไรอยู่: เปิดเมื่อตอบเสร็จ
_CLOSED: list = []        # แท็บที่ปิดไปในรอบนี้ (จำในแรมเท่านั้น): (ที่อยู่ไฟล์, หน้า, ซูม, มีการแก้ที่ไม่ได้บันทึก)
FITS = {"width": "กว้างพอดี", "page": "เห็นทั้งหน้า"}      # ชื่อในช่องซูม (ช่องแคบ: ชื่อยาวกว่านี้ตัวแรกหาย)


def _live_windows(exclude=None) -> list:
    out = []
    for w in list(_WINDOWS):
        try:
            if w is not exclude and w.isVisible():
                out.append(w)
        except RuntimeError:          # ถูกลบไปแล้ว
            _WINDOWS.remove(w)
    return out


def _last_backup():
    """เก็บสำเนางานที่ยังไม่บันทึกทุกแท็บเดี๋ยวนี้ และรอจนลงดิสก์ (รอบปกติทุก 8 วินาที ไฟล์ใหญ่ห่างกว่านั้น)."""
    jobs = []
    for w in _live_windows():
        for st in w._states():
            with contextlib.suppress(Exception):
                jobs.append(st.backup(force=True))
    until = time.monotonic() + 4        # Windows รอโปรแกรมราว 5 วินาที
    for j in filter(None, jobs):
        with contextlib.suppress(Exception):
            j.result(max(0.1, until - time.monotonic()))


_LOOPS = 0          # รอบเหตุการณ์ของโปรแกรมเองตอนไม่มีอะไรถาม (main ตั้งเป็น 1 ก่อน app.exec)


def _asking() -> bool:
    """มีหน้าต่างถาม เมนู หรืองานที่ล็อกหน้าต่างค้างอยู่ไหม. ระหว่างนั้นห้ามเปลี่ยนแท็บหรือเนื้อไฟล์จากเบื้องหลัง:
    คำสั่งที่รอคำตอบอยู่จะไปทำกับไฟล์ผิด (บันทึกผิดไฟล์ / ปิดแท็บแล้วงานหาย)."""
    # หน้าต่างถามที่เพิ่งกดตอบ 'ไม่ได้ถามแล้ว' แต่คำสั่งที่ถามยังไม่ได้ทำต่อ: รอบเหตุการณ์ของมันยังซ้อนอยู่ เรื่องที่เข้ามาตอนนั้นจะแทรกก่อนคำสั่ง
    return QThread.currentThread().loopLevel() > _LOOPS or QApplication.activeModalWidget() is not None or QApplication.activePopupWidget() is not None \
        or any(w.busy_active() and w.busy.modal for w in _live_windows())


def _when_free(fn):
    """ทำเดี๋ยวนี้ หรือทันทีที่ไม่มีอะไรถามค้างอยู่. ใช้กับทุกเรื่องที่เข้ามาเอง (ไฟล์จาก Explorer, โหลดอัปเดตเสร็จ)."""
    if _asking():
        QTimer.singleShot(250, QApplication.instance(), lambda: _when_free(fn))
    else:
        fn()


def _on_crash(etype, e, tb):
    """ข้อผิดพลาดที่ไม่คาดคิด: บอกในหน้าต่างที่ใช้อยู่ (หน้าต่างแรกอาจปิดไปแล้ว บอกตรงนั้น = ไม่มีใครเห็น)."""
    wins = _live_windows()
    w = next((x for x in wins if x.isActiveWindow()), wins[0] if wins else None)
    (w._crash_note if w is not None else sys.__excepthook__)(etype, e, tb)


class _DocTabBar(QTabBar):
    """แท็บไฟล์: ลากแท็บออกนอกแถบ (ขึ้น/ลงเกิน ~40 px) = แยกเป็นหน้าต่างใหม่ ณ ตำแหน่งที่ปล่อย."""
    detach = Signal(int, QPoint)

    def __init__(self):
        super().__init__()
        self._press = None
        f = self.font(); f.setBold(True); self.setFont(f)     # ย่อชื่อยาวตามความกว้างตัวหนา (แท็บที่ดูอยู่) ไม่งั้นตัวแรก-ตัวท้ายถูกตัดครึ่ง

    def mousePressEvent(self, e):
        self._press = self.tabAt(e.position().toPoint()) if e.button() == Qt.LeftButton else None
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        p = e.position().toPoint()
        if (self._press is not None and self._press >= 0 and e.buttons() & Qt.LeftButton and self.count() > 1
                and (p.y() < -40 or p.y() > self.height() + 40)):
            i, g = self._press, e.globalPosition().toPoint()
            self._press = None
            from PySide6.QtGui import QMouseEvent
            rel = QMouseEvent(QEvent.MouseButtonRelease, e.position(), e.globalPosition(), Qt.LeftButton,
                              Qt.NoButton, Qt.NoModifier)
            super().mouseReleaseEvent(rel)            # จบการลากสลับลำดับของ Qt ก่อน
            QTimer.singleShot(0, lambda: self.detach.emit(i, g))
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._press = None
        super().mouseReleaseEvent(e)


class MainWindow(QMainWindow):
    # ค่าของไฟล์ในแท็บปัจจุบัน
    doc = _tab_attr("doc", lambda: None)
    path = _tab_attr("path", lambda: None)
    history = _tab_attr("history", list)
    dirty = _tab_attr("dirty", lambda: False)
    security = _tab_attr("security", lambda: None)

    def __init__(self, secondary: bool = False):
        super().__init__()
        self.secondary = secondary        # หน้าต่างที่แยกแท็บออกมา (ไม่ตรวจอัปเดตซ้ำ)
        _WINDOWS.append(self)
        onscreen.guard(self)
        self.resize(onscreen.WIDTH, onscreen.HEIGHT)
        self.setAcceptDrops(True)
        self.stamp_path: Path | None = None
        self.mode = "pointer"           # เครื่องมือหลัก: ชี้ = เลือกข้อความ/พื้นที่/คอมเมนต์ได้ในตัวเดียว

        self.home = DocViewer()            # หน้าว่าง (ตอนไม่มีไฟล์เปิดอยู่)
        self.recent_panel = start_ui.RecentPanel(VERSION, [("เปิดไฟล์…", self.open_dialog), ("รวมไฟล์", self.merge_files), ("สร้าง PDF จากรูปภาพ", self.images_to_pdf)])
        self.home.placeholder.hide(); self.home.vbox.setAlignment(Qt.AlignCenter); self.home.vbox.addWidget(self.recent_panel, 0, Qt.AlignHCenter)
        self.recent_panel.opened.connect(self.open_recent)
        self._backup_timer = QTimer(self); self._backup_timer.timeout.connect(self._backup_tick); self._backup_timer.start(BACKUP_MS)
        self.home_thumbs = ThumbList()
        self.thumb_cols = min(max(1, int(c)), ThumbList.MOST) if isinstance(c := i18n._load().get("thumb_cols", 1), (int, float)) else 1      # แถบหน้า: แถวละกี่หน้า
        self.home_thumbs.files_dropped.connect(lambda files, at: self._handle_drop(files))
        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True); self.tabs.setMovable(True); self.tabs.setDocumentMode(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.central = QStackedWidget()
        self.central.addWidget(self.home); self.central.addWidget(self.tabs)
        self.setCentralWidget(self.central)
        self._last_viewer = None

        self.thumb_stack = QStackedWidget(); self.thumb_stack.addWidget(self.home_thumbs)
        d = QDockWidget(tr("หน้า"), self); d.setWidget(self.thumb_stack)
        d.setFeatures(QDockWidget.DockWidgetClosable)
        self.page_head = PageHead("หน้า"); self.page_head.zoom.connect(self._zoom_thumbs); self.thumb_count = self.page_head.count
        d.setTitleBarWidget(self.page_head)
        self.addDockWidget(Qt.LeftDockWidgetArea, d)
        self.dock_thumbs = d

        self.logbox = QPlainTextEdit(readOnly=True)
        d = QDockWidget(tr("บันทึกการทำงาน"), self); d.setWidget(self.logbox)
        d.setFeatures(QDockWidget.DockWidgetClosable)
        self.addDockWidget(Qt.BottomDockWidgetArea, d)
        self.resizeDocks([d], [120], Qt.Vertical)
        d.hide()   # ซ่อนไว้ให้หน้าจอโล่ง — เปิดได้ที่ มุมมอง > บันทึกการทำงาน (ขั้นที่แก้ไขดูได้ในแผง ประวัติ)
        self.dock_log = d
        self.setTabPosition(Qt.RightDockWidgetArea, QTabWidget.North)

        self._build_actions()
        self._build_menus()
        self._build_toolbars()
        self._build_comments_panel()
        self._build_history_panel()
        self._build_find_panel()
        self.dock_comments.hide(); self.dock_history.hide(); self.dock_find.hide()   # หน้าจอโล่ง: เปิดจาก "ทั้งหมด" เมื่อต้องการ
        self.mode_actions["highlight"].setText(tr(f"ไฮไลต์ ({HL['name']})"))
        self._build_statusbar()
        self._report_engines()
        self._build_update_bar()
        self._build_edit_bar()
        self._build_all_tools()
        # แถบเมนูแบบเดิมซ่อนไว้ (ทุกคำสั่งอยู่ในแถบเครื่องมือ + "ทั้งหมด") — กด Alt เพื่อแสดง; คีย์ลัดใช้ได้ตลอด
        for a in self.findChildren(QAction):
            if a.shortcut() and a not in self.actions():
                self.addAction(a)
        self.menuBar().hide()
        QApplication.instance().installEventFilter(self)
        self._alt_alone = False
        self._update_ui()
        if not getattr(self, "startup_checked", False) and not secondary:   # ตรวจตอนเปิดไปแล้ว ไม่ต้องตรวจซ้ำ
            QTimer.singleShot(2500, lambda: self.check_update(manual=False))
        # สแกนฟอนต์ในเครื่องล่วงหน้า (ครั้งแรกอาจใช้หลายวินาที ครั้งต่อไปใช้แคช) — ใช้ตอนแก้ข้อความ
        import threading
        from core import fontdb
        from core.thaitext import tokenize
        threading.Thread(target=lambda: (fontdb.database(), tokenize("ทดสอบ")), daemon=True).start()      # พจนานุกรมตัดคำ ~1 วินาที: ไม่ให้ไปหน่วงตัวแรกที่พิมพ์

    # ------------------------------------------------------------ แท็บ
    @property
    def cur(self) -> DocTab | None:
        w = self.tabs.currentWidget() if hasattr(self, "tabs") else None
        return w.state if w is not None else None

    @property
    def viewer(self) -> DocViewer:
        return self.cur.viewer if self.cur else self.home

    @property
    def thumbs(self) -> ThumbList:
        return self.cur.thumbs if self.cur else self.home_thumbs

    def _states(self) -> list[DocTab]:
        try:
            return [self.tabs.widget(i).state for i in range(self.tabs.count())]
        except RuntimeError:                 # หน้าต่างนี้ปิดและถูกทิ้งไปแล้ว (แผงของหน้าต่างอื่นอาจยังจำไว้)
            return []

    def _ask(self, dlg) -> int:
        """เปิดกล่อง แล้วทิ้งกล่องก่อนหน้า. ทิ้งทันทีที่ปิดไม่ได้ เพราะผู้เรียกยังอ่านค่าจากกล่องอยู่ (เดิมทุกกล่องค้างใต้หน้าต่างหลัก แรมเพิ่มทุกครั้งที่เปิด)."""
        old, self._asked = getattr(self, "_asked", None), dlg
        if old is not None:
            old.deleteLater()
        return dlg.exec()

    def _new_tab(self, title: str, at: int | None = None) -> DocTab:
        t = DocTab()
        v, th = t.viewer, t.thumbs
        v.current_changed.connect(lambda i, v=v: v is self.viewer and self._on_page_changed(i))
        v.request_action.connect(self._on_page_action)
        v.zoom_changed.connect(lambda v=v: v is self.viewer and self._update_ui())
        v.ann_selected.connect(lambda v=v: v is self.viewer and self._tb_sync())
        v.trouble.connect(lambda t: self.log(TAG_WARN, t, show=False))
        v.obj_selected.connect(lambda v=v: v is self.viewer and v.sel_obj and self.state_label.setText(
            tr("รูปที่เลือก: ลากเพื่อย้าย • ดับเบิลคลิก = แปลงตัวอักษรในรูปเป็นข้อความ • คลิกขวา = เมนูเครื่องมือ")))
        v.obj_selected.connect(lambda v=v: v is self.viewer and v.sel_area and self.state_label.setText(self._area_says(v.sel_area[1])))
        v.obj_selected.connect(lambda v=v: v is self.viewer and not v.inline_active() and self._edit_bar_idle())
        th.itemClicked.connect(lambda it, v=v, th=th: v.goto(th.row(it)))
        th.key_page.connect(lambda row, v=v: v.goto(row))
        th.delete_pressed.connect(lambda v=v: v is self.viewer and self.delete_pages())
        th.copy_pressed.connect(self.copy_pages)
        th.reordered.connect(self.reorder_pages)
        th.files_dropped.connect(lambda files, at: self._merge(files, at=at))
        th.pages_dropped.connect(self._pages_dropped)
        th.rotate_page.connect(self._rotate_from_thumb)
        th.want = self.thumb_cols; th.zoomed.connect(lambda step, th=th: self._zoom_thumbs(step, th._zoom_at))
        th.customContextMenuRequested.connect(self._thumb_menu)
        self.thumb_stack.addWidget(th)
        v.mode = self.mode
        i = self.tabs.insertTab(self.tabs.count() if at is None else at, v, tr(title))
        self.central.setCurrentWidget(self.tabs)
        self.tabs.setCurrentIndex(i)
        return t

    def _on_tab_changed(self, _i):
        if self._last_viewer is not None and self._last_viewer is not self.viewer:
            try:
                self._last_viewer.finish_inline()
            except RuntimeError:   # แท็บถูกปิดไปแล้ว
                pass
        self._last_viewer = self.viewer if self.cur else None
        self._refresh_comments()
        if self.cur:
            self.viewer.ann_color, self.viewer.ann_width = self.ann_color, self.ann_width
        if not self.cur:
            self._edit_bar_idle()
            self.central.setCurrentWidget(self.home)
            self.thumb_stack.setCurrentWidget(self.home_thumbs)
            self.state_label.setText("")
        else:
            self.thumb_stack.setCurrentWidget(self.thumbs)
            self.set_mode(self.mode)
            self._on_page_changed(self.viewer.current)
            self.search_info.setText("")
        self._update_ui()

    def close_tab(self, i: int):
        w = self.tabs.widget(i)
        if w is None:
            return False
        self.tabs.setCurrentIndex(i)
        w.finish_inline()
        if not self._confirm_discard():
            return False
        w.state.drop_backup(); name = w.state.path and w.state.path.name
        self._drop_tab(w)
        if name:
            self.state_label.setText(tr(f"[ปิดแล้ว] {name} — เปิดแท็บนี้คืน: Ctrl+Shift+T"))
        return True

    def close_tabs(self, keep: int = -1):
        """ปิดทุกแท็บ หรือทุกแท็บยกเว้น keep. ถามเรื่องที่ยังไม่บันทึกให้ครบก่อน: กดยกเลิกที่ไฟล์ไหน = ไม่ปิดสักแท็บ."""
        self.viewer.finish_inline()
        kept, here = self.tabs.widget(keep), self.viewer; todo = [st.viewer for st in self._states() if st.viewer is not kept]
        if not todo:
            return self.state_label.setText(tr("[ไม่มีแท็บให้ปิด] เปิดอยู่แท็บเดียว"))
        if not self._confirm_all(todo):
            self.tabs.setCurrentWidget(here)
            return self.state_label.setText(tr("[ยกเลิก] ยังไม่ได้ปิดแท็บไหน"))
        if kept is not None:
            self.tabs.setCurrentWidget(kept)
        was, self._quiet_ocr = getattr(self, "_quiet_ocr", False), True      # แท็บที่โผล่มาระหว่างปิด: อย่าเริ่มอ่าน OCR
        try:
            for v in todo:
                v.state.drop_backup(); self._drop_tab(v)
        finally:
            self._quiet_ocr = was
        self.state_label.setText(tr(f"[ปิดแล้ว] {len(todo)} แท็บ — เปิดคืนทีละแท็บ: Ctrl+Shift+T"))

    def reopen_tab(self):
        """เปิดไฟล์ของแท็บที่เพิ่งปิด ที่หน้าและซูมเดิม (ล่าสุดก่อน). สิ่งที่เลือกไม่บันทึกไว้ไม่กลับมา — ต้องบอก."""
        opened = {recent._key(st.path) for w in _live_windows() for st in w._states() if st.path}
        while _CLOSED and recent._key(_CLOSED[-1][0]) in opened:
            _CLOSED.pop()
        if not _CLOSED:
            return self.state_label.setText(tr("[ไม่มีแท็บที่เพิ่งปิด] ไฟล์ที่เคยเปิดอยู่ใน 'ไฟล์ล่าสุด' (Ctrl+Shift+O)"))
        path, page, zoom, lost = _CLOSED[-1]
        try:
            there = path.exists()
        except OSError:
            there = False
        if not there:
            _CLOSED.pop()
            return self.state_label.setText(tr(f"[ไม่พบไฟล์] {path.name} ถูกย้าย ลบ หรือไดรฟ์ไม่ได้เชื่อมต่อ"))
        self.load(str(path))
        if not self.path or recent._key(self.path) != recent._key(path):      # เปิดไม่ได้ / ยกเลิกรหัสผ่าน: กดใหม่ได้ (โปรแกรมบอกเหตุไปแล้ว)
            return
        _CLOSED.pop(); v = self.viewer; v.set_zoom(zoom); self._update_ui()
        QTimer.singleShot(0, lambda: v.state is not None and v.goto(min(page, len(v.pages) - 1)))
        if not self.dirty:                   # ไฟล์เสียที่ซ่อมใหม่ มีคำเตือนของมันอยู่แล้ว
            self.state_label.setText(tr(f"[เปิดแท็บคืน] {path.name} — การแก้ที่ไม่ได้บันทึกตอนปิดไม่กลับมา" if lost else f"[เปิดแท็บคืน] {path.name}"))

    def _drop_tab(self, w):
        """เอาแท็บออก และคืนแรมของไฟล์นั้นทั้งหมด (เนื้อไฟล์ ประวัติเลิกทำ ภาพที่วาดไว้)."""
        st = w.state
        if st.path:
            _CLOSED[:] = [c for c in _CLOSED if recent._key(c[0]) != recent._key(st.path)][-19:] + [(Path(st.path), w.current, w.fit or w.zoom, st.dirty)]
        self._leave_ocr(st)
        self.tabs.removeTab(self.tabs.indexOf(w))
        self.thumb_stack.removeWidget(st.thumbs)
        st.thumbs.deleteLater(); w.deleteLater()
        st.doc = None; st.history = []; st.redo = []
        if self._last_viewer is w:
            self._last_viewer = None
        self._on_tab_changed(self.tabs.currentIndex())
        pymupdf.TOOLS.store_shrink(100)        # รูปที่ MuPDF ถอดไว้ของไฟล์ที่ปิดแล้วยังค้างอยู่ (โตได้ถึง 256 MB)

    def _release(self):
        """หน้าต่างนี้ปิดแล้วแต่โปรแกรมยังเปิดอยู่: คืนแรมของทุกไฟล์ในนี้แล้วทิ้งหน้าต่าง
        (ปิดเฉยๆ = แค่ซ่อน ไฟล์กับประวัติเลิกทำค้างในแรมจนปิดโปรแกรม)."""
        self._quiet_ocr = True               # เอาแท็บออกทีละแท็บ: อย่าเริ่มอ่าน OCR แท็บที่ขึ้นมาแทน
        while self.tabs.count():
            self._drop_tab(self.tabs.widget(0))
        QTimer.singleShot(5000, self.deleteLater)      # งานที่ตั้งเวลาไว้ (ไม่เกิน 1 วินาที) ต้องจบก่อน

    # ------------------------------------------------------------ แยกแท็บเป็นหน้าต่างใหม่ / เปิดโฟลเดอร์
    def _tab_menu(self, pos):
        i = self.seg_tabs.tabAt(pos)
        if i < 0:
            return
        st = self.tabs.widget(i).state
        m = chrome.once_menu(self)
        a = m.addAction(tr("เปิดในหน้าต่างใหม่  (ลากแท็บออกได้)"), lambda: self.detach_tab(i))
        if self.tabs.count() < 2:
            a.setEnabled(False); a.setText(tr("เปิดในหน้าต่างใหม่ (ต้องเปิดไว้มากกว่า 1 ไฟล์)"))
        b = m.addAction(tr("เปิดโฟลเดอร์ที่เก็บไฟล์"), lambda: self.open_folder(st.path))
        b.setEnabled(bool(st.path))
        c = m.addAction(tr("คัดลอกที่อยู่ไฟล์"), lambda: QApplication.clipboard().setText(str(st.path)))
        c.setEnabled(bool(st.path))
        m.addSeparator()
        m.addAction(tr("ปิดแท็บนี้"), lambda: self.close_tab(i))
        n = self.tabs.count() - 1
        m.addAction(tr(f"ปิดแท็บอื่น ({n})"), lambda: self.close_tabs(keep=i)).setEnabled(n > 0)
        m.addAction(self.a_close_all); m.addAction(self.a_reopen)
        m.exec(self.seg_tabs.mapToGlobal(pos))

    def open_folder(self, path=None):
        """เปิด File Explorer ที่โฟลเดอร์ของไฟล์ และเลือกไฟล์นั้นไว้ให้."""
        path = Path(path or self.path or "")
        if not str(path) or not os.path.exists(path):
            return self.state_label.setText(tr("[เตือน] ไฟล์นี้ยังไม่ได้บันทึก / ไม่พบไฟล์ในเครื่อง"))
        if sys.platform == "win32":
            import subprocess
            subprocess.Popen(f'explorer /select,"{os.path.normpath(str(path))}"')
        else:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))
        self.state_label.setText(tr(f"[เปิดโฟลเดอร์] {path.parent}"))

    def detach_tab(self, i: int, gpos: QPoint | None = None):
        """ย้ายแท็บ i ไปหน้าต่างใหม่ (โปรแกรมเดียวกัน) — ย้ายทั้งไฟล์ที่แก้ค้าง, เลิกทำ/ทำซ้ำ, หน้าที่ดู, ซูม."""
        w = self.tabs.widget(i)
        if w is None:
            return None
        if self.tabs.count() < 2:
            self.state_label.setText(tr("[แยกไม่ได้] ต้องเปิดไว้มากกว่า 1 ไฟล์ จึงจะแยกไฟล์ไปอีกหน้าต่างได้"))
            return None
        w.finish_inline()
        st = w.state; self._leave_ocr(st)
        nw = MainWindow(secondary=True)
        onscreen.like(nw, self)
        if gpos is not None:
            nw.move(gpos - QPoint(160, 20))
        else:
            nw.move(nw.pos() + QPoint(48, 48))
        nw.show()
        nw._adopt(st, w.current, w.fit or w.zoom, self.tabs.tabText(i))
        self.tabs.removeTab(self.tabs.indexOf(w))
        self.thumb_stack.removeWidget(st.thumbs)
        st.thumbs.deleteLater(); w.deleteLater()
        if self._last_viewer is w:
            self._last_viewer = None
        self._on_tab_changed(self.tabs.currentIndex())
        name = st.path.name if st.path else tr("ไม่มีชื่อ")
        self.state_label.setText(tr(f"[แยกหน้าต่าง] {name} เปิดในหน้าต่างใหม่แล้ว"))
        nw.raise_(); nw.activateWindow()
        return nw

    def _adopt(self, src: "DocTab", page: int = 0, zoom: float | str | None = None, title: str = ""):
        t = self._new_tab(title or (src.path.name if src.path else "ไม่มีชื่อ"))
        for k in ("doc", "path", "history", "redo", "base_msg", "dirty", "security", "auto_ocr_tried", "ocr_langs", "ocr_reads"):
            setattr(t, k, getattr(src, k))
        for k in ("page_ids", "page_keys", "ocr_review", "layer_pref", "boxes"):
            setattr(t.viewer, k, getattr(src.viewer, k))
        t.disk_pw, t.copies_to = src.disk_pw, src.copies_to
        t.disk, t.digest, t.signed, t.rec_key, t.rec_saved = src.disk, src.digest, src.signed, src.rec_key, src.rec_saved      # สำเนาสำรองย้ายตามไปด้วย
        src.rec_key, src.rec_saved = uuid.uuid4().hex, None
        src.doc = None; src.history = []; src.redo = []
        t.viewer.set_doc(t.doc)
        t.thumbs.load(t.doc)
        if zoom is not None:
            t.viewer.set_zoom(zoom)
        QTimer.singleShot(0, lambda: t.viewer.goto(page))
        self.log(TAG_INFO, f"ย้ายมาจากหน้าต่างอื่น: {t.path or title}")
        self._update_ui()
        return t

    def _confirm_all(self, viewers=None) -> bool:
        for v in viewers if viewers is not None else [st.viewer for st in self._states()]:
            if v.state.dirty:
                self.tabs.setCurrentWidget(v)
                if not self._confirm_discard():
                    return False
        return True

    # ------------------------------------------------------------ actions
    def _act(self, text, slot, shortcut=None, icon=None, tip=None, checkable=False):
        a = QAction(tr(text), self)
        if icon is not None:
            a.setIcon(icon if isinstance(icon, QIcon) else
                      chrome.icon(icon, 18))
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        a.setToolTip(tr(tr(tip or text) + (f"  ({shortcut})" if shortcut else "")))
        a.setCheckable(checkable)
        if slot:
            a.triggered.connect(slot)
        return a

    def _build_actions(self):
        self.a_open = self._act("เปิด", self.open_dialog, "Ctrl+O", "open")
        self.a_save = self._act("บันทึก", self.save, "Ctrl+S", "save")
        self.a_saveas = self._act("บันทึกเป็น…", self.save_as, "Ctrl+Shift+S")
        self.a_saveother = self._act("บันทึกเป็นอีกไฟล์…", self.save_another, "F12", None, "เก็บงานที่แก้เป็นไฟล์ใหม่ แล้วเปิดคู่กับต้นฉบับที่ยังไม่ถูกแก้")
        self.a_saveall = self._act("บันทึกทุกแท็บ", self.save_all, None, None, "บันทึกทุกไฟล์ที่แก้ไว้ในครั้งเดียว")
        self.a_recent = self._act("ไฟล์ล่าสุด…", lambda: self.show_recent(), "Ctrl+Shift+O", None, "เลือกจากไฟล์ที่เพิ่งเปิด")
        self.recent_menu = QMenu(tr("ไฟล์ล่าสุด"), self); self.recent_menu.aboutToShow.connect(self._fill_recent)
        self.a_clean = self._act("ล้างข้อมูลแฝงก่อนส่ง…", lambda: self.clean_hidden(), None, None,
                                 "หาและลบชื่อผู้สร้าง คอมเมนต์ ไฟล์แนบ ฯลฯ แล้วบันทึกเป็นไฟล์ใหม่")
        self.a_close = self._act("ปิดแท็บนี้", self.close_doc, "Ctrl+W")
        self.a_close_all = self._act("ปิดทุกแท็บ", lambda: self.close_tabs(), "Ctrl+Shift+W")
        self.a_reopen = self._act("เปิดแท็บที่เพิ่งปิด", self.reopen_tab, "Ctrl+Shift+T")
        self.a_next_tab = self._act("แท็บถัดไป", lambda: self.tabs.setCurrentIndex((self.tabs.currentIndex() + 1) % max(self.tabs.count(), 1)), "Ctrl+Tab")
        self.a_prev_tab = self._act("แท็บก่อนหน้า", lambda: self.tabs.setCurrentIndex((self.tabs.currentIndex() - 1) % max(self.tabs.count(), 1)), "Ctrl+Shift+Tab")
        self.a_print = self._act("พิมพ์…", self.print_doc, "Ctrl+P", "print", "พิมพ์เอกสาร")
        self.a_stamp = self._act("ลายเซ็น/ตรายาง", self.choose_stamp, "S", "sign", "วางลายเซ็นหรือตรายางจากคลัง")
        self.a_security = self._act("รหัสผ่าน/สิทธิ์…", self.set_security, None, "lock", "ตั้งรหัสเปิดไฟล์ / จำกัดการพิมพ์-คัดลอก-แก้ไข")
        self.a_watermark = self._act("ลายน้ำ…", self.add_watermark, None, "drop")
        self.a_hf = self._act("หัว-ท้ายกระดาษ / เลขหน้า…", self.add_header_footer, None, "hf", "หัว-ท้ายกระดาษ, เลขหน้า, เลข Bates")
        self.a_img2pdf = self._act("สร้าง PDF จากรูปภาพ…", self.images_to_pdf, None, "img2pdf")
        self.a_clearform = self._act("ล้างค่าในฟอร์ม", self.clear_form, None, "clear")
        self.a_merge = self._act("รวมไฟล์", self.merge_files, None, "merge", "รวม PDF หลายไฟล์ต่อท้ายเอกสารนี้ (ยังไม่เปิดไฟล์ = รวมเป็นไฟล์ใหม่)")
        self.a_compare = self._act("เปรียบเทียบไฟล์…", lambda: self.compare_files(), "Ctrl+Shift+D", "compare", "เทียบ 2 ไฟล์วางคู่กัน บอกคำ/ตัวเลข/ภาพที่ต่างกันทุกจุด")
        self.a_insert = self._act("แทรกหน้าจากไฟล์…", self.insert_from_file, None, "insert")
        self.a_extract = self._act("แยกหน้าที่เลือก…", self.extract_pages, None, "extract")
        self.a_rot_l = self._act("หมุนซ้าย", lambda: self.rotate(-90), "Ctrl+Shift+-", "rotl")
        self.a_rot_r = self._act("หมุนขวา", lambda: self.rotate(90), "Ctrl+Shift+=", "rotr")
        self.a_delete = self._act("ลบหน้า", self.delete_pages, None, "trash", "ลบหน้าที่เลือกในแถบหน้า (หรือหน้าปัจจุบัน)")
        self.a_blank = self._act("แทรกหน้าว่าง", self.insert_blank, None, "blank")
        self.a_ocr_lang = self._act("ภาษา OCR / อ่านซ้ำ…", self.show_ocr_panel, None, "globe",
                                    "ดูว่าหน้านี้อ่านเป็นภาษาอะไร เลือกภาษา (จีน ญี่ปุ่น เกาหลี เวียดนาม) แล้วอ่านซ้ำเฉพาะหน้านี้หรือทั้งไฟล์")
        self.a_ocr = self._act("OCR", self.run_ocr, "Ctrl+R", "ocr", "ทำให้ไฟล์สแกนค้นหา/คัดลอกข้อความได้")
        self.a_ocr_all = self._act("OCR ทุกแท็บที่เปิดอยู่", self.run_ocr_all, "Ctrl+Shift+R", None,
                                   "อ่านทุกไฟล์ที่เปิดอยู่ในหน้าต่างนี้ในครั้งเดียว — หน้าที่มีข้อความแล้วข้าม")
        self.a_compress = self._act("ลดขนาดไฟล์", self.compress, None, "shrink")
        self.a_repair = self._act("ซ่อมและบันทึก", self.save_as, None, "repair", "บันทึกเป็นไฟล์ใหม่ที่โครงสร้างถูกต้อง")
        self.a_txt = self._act("ส่งออกข้อความ…", self.export_text, "Ctrl+E", "txt")
        self.a_comments = self._act("รายการคอมเมนต์", lambda: self._show_comments(), "Ctrl+Shift+M", "list",
                                    "ดูคอมเมนต์ทั้งหมดในไฟล์ — ไปที่หน้า, แก้ข้อความ, ลบ")
        self.a_img = self._act("ส่งออกเป็นรูปภาพ…", self.export_images, None, "image")
        self.a_undo = self._act("เลิกทำ", self.undo, "Ctrl+Z", "undo", "ย้อนกลับ 1 ขั้น")
        self.a_redo = self._act("ทำซ้ำ", self.redo, "Ctrl+Y", "redo", "ทำซ้ำขั้นที่ย้อนไป")
        self.a_redo.setShortcuts([QKeySequence("Ctrl+Y"), QKeySequence("Ctrl+Shift+Z")])
        self.a_history = self._act("ประวัติการแก้ไข", lambda: (self.dock_history.show(), self.dock_history.raise_()),
                                   "Ctrl+H", "history", "ดูทุกขั้นที่แก้ไข แล้วคลิกเพื่อย้อนกลับ")
        self.a_replace = self._act("ค้นหา/แทนที่", lambda: self._show_find(True), "Ctrl+Shift+F", None,
                                   "ค้นหาในทุกไฟล์ที่เปิดอยู่ และแทนที่คำในไฟล์นี้หลายแห่งในครั้งเดียว")
        self.a_props = self._act("คุณสมบัติเอกสาร", self.show_props, "Ctrl+D")
        self.a_folder = self._act("เปิดโฟลเดอร์ที่เก็บไฟล์", lambda: self.open_folder(), None, None,
                                  "เปิด File Explorer ที่โฟลเดอร์ของไฟล์นี้ (เลือกไฟล์ไว้ให้)")
        self.a_detach = self._act("เปิดในหน้าต่างใหม่", lambda: self.detach_tab(self.tabs.currentIndex()), None, None,
                                  "ย้ายไฟล์นี้ไปเปิดอีกหน้าต่าง (หรือลากแท็บออกนอกแถบ)")
        self.a_insert_img = self._act("แทรกรูป…", lambda: self.insert_image_file(), "Ctrl+Shift+I", "image",
                                      "แทรกรูปจากไฟล์ (PNG, JPG ฯลฯ) ลงหน้านี้ แล้วลาก/ปรับขนาดได้")
        self.a_paste = self._act("วางรูป", lambda: self.paste_image_clipboard(), "Ctrl+V", None,
                                 "วางรูปที่คัดลอกไว้ (จากโปรแกรมอื่น หรือไฟล์รูปที่กด Ctrl+C ใน File Explorer)")

        self.a_prev = self._act("หน้าก่อน", lambda: self._step_page(-1), "PgUp", "up")
        self.a_next = self._act("หน้าถัดไป", lambda: self._step_page(1), "PgDown", "down")
        self.a_first = self._act("หน้าแรก", lambda: self._go_page(0), "Home"); self.a_last = self._act("หน้าสุดท้าย", lambda: self._go_page(self.doc.page_count - 1), "End")
        for a, k in ((self.a_first, "Home"), (self.a_last, "End")):      # ช่องพิมพ์และรายการต่างๆ ใช้ Home / End เองก่อน: ไม่มีใครใช้จึงถึง keyPressEvent ของหน้าต่าง
            a.setShortcuts([QKeySequence(k), QKeySequence("Ctrl+" + k)]); a.setShortcutContext(Qt.WidgetShortcut)
        self.a_goto = self._act("ไปหน้าที่…", self.ask_page, "Ctrl+G")
        self.a_zin = self._act("ขยาย", lambda: self._zoom_to(self.viewer.zoom * 1.2), "Ctrl+=", "zoomin", "ซูมเข้า")
        self.a_zout = self._act("ย่อ", lambda: self._zoom_to(self.viewer.zoom / 1.2), "Ctrl+-", "zoomout", "ซูมออก")
        self.a_fit = self._act("กว้างพอดี", lambda: self._zoom_to("width"), "Ctrl+0", "fitw", "ซูมให้กว้างพอดีจอ")
        self.a_fit_page = self._act("เห็นทั้งหน้า", lambda: self._zoom_to("page"), "Ctrl+2", None, "ซูมให้เห็นทั้งหน้า")
        self.a_actual = self._act("ขนาดจริง (100%)", lambda: self._zoom_to(96 / 72), "Ctrl+1", None, "ซูม 100% เท่าขนาดจริง")

        self.mode_group = QActionGroup(self)
        self.mode_actions = {}
        for key, (label, pic, sc) in {
            "pointer": ("ชี้", "pointer", "Shift+V"), "area": ("เลือกพื้นที่", "area", "M"), "select": ("เลือกข้อความ", "select", "V"),
            "edittext": ("แก้ข้อความ", "edittext", "E"), "highlight": ("ไฮไลต์", "highlight", "H"), "comment": ("คอมเมนต์", "comment", "C"),
            "note": ("โน้ต", "note", "N"), "textbox": ("เพิ่มข้อความ", "textbox", "T"),
            "underline": ("ขีดเส้นใต้", "underline", "U"), "strike": ("ขีดฆ่า", "strike", "K"), "arrow": ("ลูกศร", "arrow", "A"),
            "line": ("เส้นตรง", "line", "L"), "rect": ("กรอบสี่เหลี่ยม", "rect", "R"), "ellipse": ("วงรี", "ellipse", "O"),
            "pen": ("ปากกา", "pen", "P"), "check": ("เครื่องหมายถูก", "check", "Y"), "cross": ("กากบาท", "cross", "X"),
            "redact": ("ปิดทับข้อมูล", "redact", None),
        }.items():
            a = self._act(label, lambda _=False, k=key: self.set_mode(k), sc, pic, MODES[key], checkable=True)
            self.mode_group.addAction(a)
            self.mode_actions[key] = a
        self.mode_actions["pointer"].setChecked(True)

        self.doc_actions = [self.a_print, self.a_replace, self.a_stamp, self.a_security, self.a_clean, self.a_watermark, self.a_hf,
                            self.a_clearform, self.a_save, self.a_saveas, self.a_saveother, self.a_saveall, self.a_close, self.a_close_all, self.a_insert,
                            self.a_extract, self.a_rot_l, self.a_rot_r, self.a_delete, self.a_blank,
                            self.a_ocr, self.a_ocr_lang, self.a_compress, self.a_repair, self.a_txt, self.a_img,
                            self.a_insert_img, self.a_paste, self.a_props, self.a_folder, self.a_detach, self.a_prev, self.a_next, self.a_first, self.a_last, self.a_goto, self.a_zin, self.a_zout, self.a_fit, self.a_fit_page, self.a_actual, self.a_history,
                            *self.mode_actions.values()]

    def _build_menus(self):
        mb = self.menuBar()
        m = mb.addMenu(tr("ไฟล์"))
        for a in (self.a_open, self.a_recent, self.a_img2pdf, None, self.a_save, self.a_saveas, self.a_saveother, self.a_saveall, None, self.a_print, None,
                  self.a_merge, self.a_compare, None, self.a_security, self.a_clean, None,
                  self.a_txt, self.a_img, None, self.a_props, self.a_folder, self.a_detach, None, self.a_close, self.a_close_all, self.a_reopen):
            m.addSeparator() if a is None else m.addAction(a)
        self.a_default_pdf = self._act("ตั้งเป็นโปรแกรมเปิดไฟล์ PDF…", self.set_default_pdf, None, None,
                                       "ให้ไฟล์ PDF ในเครื่องแสดงไอคอน PDFThai และดับเบิลคลิกแล้วเปิดด้วย PDFThai")
        m.addAction(self.a_default_pdf)
        m.addSeparator()
        self.a_exit = self._act("ออก", self.close, "Ctrl+Q"); m.addAction(self.a_exit)
        self.comment_menu = QMenu(tr("คอมเมนต์"), self)
        for k in COMMENT_MODES:
            self.comment_menu.addAction(self.mode_actions[k])
        self.comment_menu.addSeparator()
        self.color_menu = QMenu(tr("สีเส้น"), self)
        g1 = QActionGroup(self)
        for i, (name, rgb) in enumerate(ANN_COLORS):
            a = QAction(chrome.swatch(rgb), tr(name), self, checkable=True); a.setChecked(i == 0)
            a.triggered.connect(lambda _=False, c=rgb: self._set_ann_style(color=c))
            g1.addAction(a); self.color_menu.addAction(a)
        self.width_menu = QMenu(tr("ความหนาเส้น"), self)
        g2 = QActionGroup(self)
        for name, wd in ANN_WIDTHS:
            a = QAction(tr(name), self, checkable=True); a.setChecked(wd == 2.0)
            a.triggered.connect(lambda _=False, x=wd: self._set_ann_style(width=x))
            g2.addAction(a); self.width_menu.addAction(a)
        self.hl_menu = QMenu(tr("สีไฮไลต์"), self)
        self.hl_menu.aboutToShow.connect(self._fill_hl_menu)
        self._fill_hl_menu()
        self.comment_menu.addMenu(self.hl_menu)
        self.comment_menu.addMenu(self.color_menu)
        self.comment_menu.addMenu(self.width_menu)
        self.ann_color, self.ann_width = ANN_COLORS[0][1], 2.0
        self.tb_style = TB.load_default()   # รูปแบบกล่องข้อความที่ใช้ล่าสุด
        self.sc_style = TB.load_note()       # รูปแบบกล่อง 'ขีดฆ่า + คอมเมนต์' ที่ใช้ล่าสุด (None = ยังไม่เคยเปลี่ยน)
        self.at_style = TB.load_default("addtext")   # รูปแบบ 'เพิ่มข้อความ' ที่ใช้ล่าสุด (ไม่มีกรอบ/พื้น)
        self.props_on = bool(i18n._load().get("props_panel", True))   # แผงขวาแสดงค้างไว้ (ผู้ใช้ปิดได้ที่ มุมมอง)
        self.tb_panel = None
        self._tb_hidden = None
        self.comment_menu.addSeparator()
        m = mb.addMenu(tr("แก้ไข"))
        m.addAction(self.a_undo); m.addAction(self.a_redo); m.addAction(self.a_history); m.addSeparator()
        for k, a in self.mode_actions.items():
            if k not in COMMENT_MODES:
                m.addAction(a)
        m.addMenu(self.comment_menu)
        m.addSeparator()
        m.addAction(self.a_insert_img); m.addAction(self.a_paste)
        m.addSeparator()
        self.a_find = self._act("ค้นหา", self._focus_search, "Ctrl+F"); m.addAction(self.a_find)
        m.addAction(self.a_replace)
        self.a_find_next = self._act("จุดที่พบถัดไป", lambda: self.do_search(1), "F3"); self.a_find_prev = self._act("จุดที่พบก่อนหน้า", lambda: self.do_search(-1), "Shift+F3")
        m.addAction(self.a_find_next); m.addAction(self.a_find_prev)
        m = mb.addMenu(tr("มุมมอง"))
        for a in (self.a_zin, self.a_zout, self.a_fit, self.a_fit_page, self.a_actual, None, self.a_prev, self.a_next, self.a_first, self.a_last, self.a_goto, None,
                  self.a_next_tab, self.a_prev_tab):
            m.addSeparator() if a is None else m.addAction(a)
        m.addSeparator()
        m.addAction(self.dock_thumbs.toggleViewAction())
        m.addAction(self.dock_log.toggleViewAction())
        self.a_panel = QAction(tr("แผงคุณสมบัติด้านขวา"), self, checkable=True)
        self.a_panel.setChecked(self.props_on)
        self.a_panel.toggled.connect(self._set_props_on)
        m.addAction(self.a_panel)
        self.a_fold = QAction(tr("พับแผงคุณสมบัติเข้าขอบ"), self, checkable=True)
        self.a_fold.setShortcut(QKeySequence("Shift+F4"))
        self.a_fold.setToolTip(tr("พับแผงคุณสมบัติเข้าขอบขวา / กางออก") + "  (Shift+F4)")
        self.a_fold.toggled.connect(self._set_props_collapsed)
        m.addAction(self.a_fold)
        m.addSeparator()
        lm = m.addMenu(tr("ภาษา / Language"))
        grp = QActionGroup(self)
        self.lang_actions = []
        for code, label in (("th", "ภาษาไทย"), ("en", "English")):
            a = QAction(tr(label), self, checkable=True)
            a.setChecked(i18n.LANG == code)
            a.triggered.connect(lambda _=False, c=code: self.set_language(c))
            grp.addAction(a); lm.addAction(a); self.lang_actions.append(a)
        tm = m.addMenu(tr("ธีม"))
        grp = QActionGroup(self)
        self.theme_actions = []
        for code, label in (("light", "ธีมสว่าง"), ("dark", "ธีมมืด")):
            a = QAction(tr(label), self, checkable=True)
            a.setChecked(chrome.THEME == code)
            a.triggered.connect(lambda _=False, c=code: self.set_theme(c))
            grp.addAction(a); tm.addAction(a); self.theme_actions.append(a)
        m = mb.addMenu(tr("จัดระเบียบหน้า"))
        for a in (self.a_rot_l, self.a_rot_r, None, self.a_insert, self.a_blank, self.a_extract, None, self.a_delete):
            m.addSeparator() if a is None else m.addAction(a)
        m = mb.addMenu(tr("เครื่องมือ"))
        for a in (self.a_compare, None, self.a_ocr, self.a_ocr_all, self.a_ocr_lang, self.a_watermark, self.a_hf, self.a_clearform, None, self.a_compress, self.a_repair):
            m.addSeparator() if a is None else m.addAction(a)
        m = mb.addMenu(tr("ช่วยเหลือ"))
        self.a_check_upd = self._act("ตรวจสอบอัปเดต…", lambda: self.check_update(manual=True))
        m.addAction(self.a_check_upd)
        m.addSeparator()
        self.a_about = self._act("เกี่ยวกับ", lambda: QMessageBox.about(
            self, APP_NAME, tr(f"{APP_NAME} v{VERSION}\nโปรแกรม PDF สำหรับใช้ภายในองค์กร\nCreated by Teerawat P.\n"
            "ใช้ MuPDF (AGPL), qpdf, Tesseract, ฟอนต์ Sarabun (OFL)")))
        self.a_keys = self._act("คีย์ลัดทั้งหมด", self.show_keys, "F1"); m.addAction(self.a_keys)
        m.addAction(self.a_about)

    def _build_toolbars(self):
        """แบบ D: แถวบน = แท็บไฟล์ + ชื่อไฟล์ + ค้นหา/พิมพ์/บันทึก, แถวสอง = เครื่องมือมีชื่อกำกับทุกปุ่ม."""
        from PySide6.QtWidgets import QTabBar
        ma = self.mode_actions
        for k, name in (("pointer", "pointer"), ("area", "area"), ("select", "select"), ("edittext", "edittext"),
                        ("textbox", "textbox"), ("highlight", "highlight"), ("comment", "comment")):
            ma[k].setIcon(chrome.icon(name))
        self.a_stamp.setIcon(chrome.icon("sign")); self.a_ocr.setIcon(chrome.icon("ocr"))
        self.a_undo.setIcon(chrome.icon("undo", 20, tint=True)); self.a_redo.setIcon(chrome.icon("redo", 20, tint=True))
        self.a_print.setIcon(chrome.icon("print", 20, tint=True))

        def spacer():
            w = QWidget(); w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred); return w

        def flat(action=None, text_beside=False):
            b = QToolButton(); b.setObjectName("flat")
            if action is not None:
                b.setDefaultAction(action)
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon if text_beside else Qt.ToolButtonIconOnly)
            b.setIconSize(QSize(20, 20))
            return b

        # ---- แถวเครื่องมือ (กระชับ): [แถบหน้า][เลิกทำ][ทำซ้ำ] • เครื่องมือ • [ค้นหา][เปิด][พิมพ์][บันทึก]
        #      อยู่ใต้แถวแท็บไฟล์, ซูมอยู่แถบสถานะ (มุมขวาล่าง แบบ Acrobat/Word)
        self.a_side = QAction(chrome.icon("side", 20, tint=True), tr("แถบหน้า"), self)
        self.a_side.setToolTip(tr("ซ่อน/แสดงแถบหน้า")); self.a_side.triggered.connect(
            lambda: self.dock_thumbs.setVisible(not self.dock_thumbs.isVisible()))
        self.doc_title = QLabel(APP_NAME)   # ชื่อไฟล์อยู่ที่แท็บด้านบน + ชื่อหน้าต่าง
        self.doc_sub = QLabel(""); self.doc_sub.setObjectName("docSub")
        # ---- แถวเครื่องมือ
        tb = chrome.tool_bar(tr("เครื่องมือ"), "tooltb"); tb.setMovable(False); tb.setFloatable(False)
        tb.toggleViewAction().setVisible(False)
        self.addToolBar(Qt.TopToolBarArea, tb)
        tb.addWidget(flat(self.a_side))
        self._undo_btns = [flat(self.a_undo), flat(self.a_redo)]
        for b in self._undo_btns:
            tb.addWidget(b)
        tb.addWidget(spacer())
        grp = QFrame(); grp.setObjectName("toolGroup")
        gl = QHBoxLayout(grp); gl.setContentsMargins(3, 2, 3, 2); gl.setSpacing(1)

        def tool(action, menu=None, name=None):
            b = QToolButton(); b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon); b.setIconSize(QSize(20, 20))
            b.setDefaultAction(action)
            if menu is not None:
                b.setPopupMode(QToolButton.MenuButtonPopup); b.setMenu(menu)
            if name:
                b.setIcon(chrome.icon(name))
            gl.addWidget(b)
            return b

        def sep():
            f = QFrame(); f.setObjectName("toolSep"); f.setFixedSize(1, 30); gl.addSpacing(3); gl.addWidget(f); gl.addSpacing(3)
        # "เลือกพื้นที่"/"เลือกข้อความ" ไม่อยู่บนแถบ: เครื่องมือชี้ทำได้ทั้งคู่ (ยังใช้ M / V และอยู่ใน "ทั้งหมด")
        for k in ("pointer", "edittext", "textbox"):
            tool(ma[k])
        sep()
        self.hl_btn = tool(ma["highlight"], self.hl_menu)
        self.cm_menu = QMenu(tr("คอมเมนต์"), self)
        for k in ("comment", "note", "underline", "strike"):
            self.cm_menu.addAction(ma[k])
        self.cm_menu.addSeparator(); self.cm_menu.addAction(self.a_comments)
        self.cm_btn = tool(ma["comment"], self.cm_menu)
        self.draw_menu = QMenu(tr("วาด"), self)
        for k in DRAW_MODES:
            self.draw_menu.addAction(self.mode_actions[k])
        self.draw_menu.addSeparator()
        self.draw_menu.addMenu(self.color_menu); self.draw_menu.addMenu(self.width_menu)
        self.a_draw = QAction(chrome.icon("draw"), tr("วาด"), self, checkable=True)
        self.a_draw.setToolTip(tr("วาด: เครื่องหมายถูก กากบาท ลูกศร เส้นตรง กรอบ วงรี ปากกา (กดลูกศรเล็กเพื่อเลือกแบบ/สี)"))
        self.a_draw.triggered.connect(lambda: self.set_mode(self._last_draw))
        self._last_draw = "pen"
        self.draw_btn = tool(self.a_draw, self.draw_menu)
        tool(self.a_stamp)
        sep()
        self.page_menu = QMenu(tr("จัดหน้า"), self)
        for a in (self.a_rot_l, self.a_rot_r, None, self.a_insert, self.a_blank, self.a_extract, self.a_merge, None, self.a_delete):
            self.page_menu.addSeparator() if a is None else self.page_menu.addAction(a)
        self.a_pages = QAction(chrome.icon("pages"), tr("จัดหน้า"), self)
        self.a_pages.setToolTip(tr("หมุน แทรก แยก รวม ลบหน้า"))
        self.pages_btn = tool(self.a_pages)
        self.pages_btn.setPopupMode(QToolButton.InstantPopup); self.pages_btn.setMenu(self.page_menu)
        self.ocr_menu = QMenu("OCR", self)
        self.ocr_menu.addAction(tr("OCR ไฟล์นี้ (ทุกหน้า)"), self.run_ocr)
        self.ocr_menu.addAction(self.a_ocr_all)
        self.ocr_menu.addSeparator(); self.ocr_menu.addAction(self.a_ocr_lang)
        self.ocr_btn = tool(self.a_ocr, self.ocr_menu)
        sep()
        self.a_all = QAction(chrome.icon("more"), tr("ทั้งหมด"), self)
        self.a_all.setShortcut(QKeySequence("Ctrl+K")); self.a_all.setToolTip(tr("เครื่องมือทั้งหมด") + "  (Ctrl+K)")
        self.a_all.triggered.connect(lambda: self.all_tools.popup(self.all_btn))
        self.all_btn = tool(self.a_all)
        tb.addWidget(grp)
        tb.addWidget(spacer())
        self.search = QLineEdit(placeholderText=tr("ค้นหา (Ctrl+F)")); self.search.setObjectName("searchField")
        self.search.setClearButtonEnabled(True); self.search.setFixedWidth(190)
        self.search.addAction(chrome.icon("search", 18), QLineEdit.LeadingPosition)
        self.search.returnPressed.connect(self.do_search)
        self._search_act = tb.addWidget(self.search)
        # จอแคบกว่า 1600: ช่องค้นหาย่อเหลือปุ่มแว่นขยาย (กด/Ctrl+F = ช่องค้นหาลอยขึ้นมา) ชื่อเครื่องมือจะได้ไม่ถูกตัด
        self.a_search_btn = QAction(chrome.icon("search", 20, tint=True), tr("ค้นหา"), self)
        self.a_search_btn.setToolTip(tr("ค้นหา") + "  (Ctrl+F)"); self.a_search_btn.triggered.connect(self._focus_search)
        self._search_btn_act = tb.addWidget(flat(self.a_search_btn))
        self.search_pop = QLineEdit(self); self.search_pop.setObjectName("searchField")
        self.search_pop.setWindowFlags(Qt.Popup); self.search_pop.setFixedWidth(260)
        self.search_pop.setPlaceholderText(tr("ค้นหา — Enter = ค้นหา/ถัดไป, Esc = ปิด")); self.search_pop.setClearButtonEnabled(True)
        self.search_pop.returnPressed.connect(lambda: (self.search.setText(self.search_pop.text()), self.do_search()))
        self.search_info = QLabel(""); self.search_info.setObjectName("docSub")
        tb.addWidget(self.search_info)
        self.a_open.setIcon(chrome.icon("open", 20, tint=True))
        self._io_acts = [tb.addWidget(flat(self.a_open)), tb.addWidget(flat(self.a_print))]
        self.save_btn = QPushButton(tr("บันทึก")); self.save_btn.setObjectName("pill")
        self.save_btn.setToolTip(self.a_save.toolTip()); self.save_btn.clicked.connect(self.a_save.trigger)
        # ลูกศรติดกับปุ่มบันทึก = บันทึกเป็น…: ถ้าหาไม่เจอ คนจะกดบันทึกทับต้นฉบับ
        self.save_more = QToolButton(); self.save_more.setObjectName("pillMore"); self.save_more.setIconSize(QSize(14, 14))
        self.save_more.setIcon(chrome.icon("caret", 14, on_accent=True)); self.save_more.setToolTip(tr("บันทึกเป็น…") + "  (Ctrl+Shift+S)")
        self.save_menu = QMenu(tr("บันทึก"), self); self.save_menu.addAction(self.a_save); self.save_menu.addAction(self.a_saveas)
        self.save_menu.addAction(self.a_saveother); self.save_menu.addAction(self.a_saveall)
        self.save_more.setPopupMode(QToolButton.InstantPopup); self.save_more.setMenu(self.save_menu)
        self.save_more.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Ignored)      # สูงเท่าปุ่มบันทึกเสมอ
        self.a_save.changed.connect(lambda: (self.save_btn.setEnabled(self.a_save.isEnabled()), self.save_more.setEnabled(self.a_save.isEnabled())))
        box = QWidget(); hb = QHBoxLayout(box); hb.setContentsMargins(0, 0, 0, 0); hb.setSpacing(1)
        hb.addWidget(self.save_btn); hb.addWidget(self.save_more); box.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        tb.addWidget(box)

        # ---- ซูม: แถบสถานะมุมขวาล่าง
        pill = QFrame(); pill.setObjectName("pill2"); pl = QHBoxLayout(pill); pl.setContentsMargins(2, 0, 2, 0); pl.setSpacing(0)
        zo = QToolButton(); zo.setText("−"); zo.setToolTip(self.a_zout.toolTip()); zo.clicked.connect(self.a_zout.trigger)
        zi = QToolButton(); zi.setText("+"); zi.setToolTip(self.a_zin.toolTip()); zi.clicked.connect(self.a_zin.trigger)
        self.zoom_box = QComboBox(); self.zoom_box.setEditable(True)
        self.zoom_box.addItems(trs([*FITS.values(), "50%", "75%", "100%", "125%", "150%", "200%", "300%"]))
        self.zoom_box.activated.connect(self._zoom_from_box)
        self.zoom_box.lineEdit().returnPressed.connect(self._zoom_from_box)
        self.zoom_box.lineEdit().setAlignment(Qt.AlignCenter)
        self.zoom_box.setFixedWidth(118)
        pl.addWidget(zo); pl.addWidget(self.zoom_box); pl.addWidget(zi)
        self._zoom_btns = (zo, zi)
        self._zoom_pill = pill

        # ---- แท็บไฟล์บนสุด (เครื่องมืออยู่ใต้แท็บ แบบเบราว์เซอร์/Acrobat): กว้างเท่ากันทุกแท็บ,
        #      เปิดเยอะจนล้น = ปุ่ม ◀ ▶ เลื่อนดู + ปุ่มรายชื่อไฟล์ทั้งหมด, ลากแท็บออก = แยกหน้าต่าง
        bt = chrome.tool_bar(tr("ไฟล์ที่เปิด"), "tabtb"); bt.setMovable(False); bt.setFloatable(False)
        bt.toggleViewAction().setVisible(False)
        self.insertToolBar(tb, bt); self.insertToolBarBreak(tb)
        self.files_btn = QToolButton(); self.files_btn.setObjectName("filesBtn")
        self.files_btn.setPopupMode(QToolButton.InstantPopup)
        self.files_btn.setToolTip(tr("ไฟล์ที่เปิดอยู่ และไฟล์ที่เปิดล่าสุด  (Ctrl+Shift+O)"))
        self.files_menu = QMenu(self.files_btn); self.files_btn.setMenu(self.files_menu)
        self.files_menu.aboutToShow.connect(self._fill_files_menu)
        bt.addWidget(self.files_btn)
        self.seg_tabs = _DocTabBar(); self.seg_tabs.setObjectName("docTabs")
        self.seg_tabs.setDrawBase(False); self.seg_tabs.setExpanding(False); self.seg_tabs.setTabsClosable(True)
        self.seg_tabs.setMovable(True); self.seg_tabs.setElideMode(Qt.ElideMiddle); self.seg_tabs.setUsesScrollButtons(True)
        self.seg_tabs.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.seg_tabs.currentChanged.connect(lambda i: i >= 0 and i != self.tabs.currentIndex() and self.tabs.setCurrentIndex(i))
        self.seg_tabs.tabCloseRequested.connect(self.close_tab)
        self.seg_tabs.tabMoved.connect(lambda a, b: self.tabs.tabBar().moveTab(a, b))
        self.seg_tabs.detach.connect(lambda i, g: self.detach_tab(i, g))
        self.seg_tabs.setContextMenuPolicy(Qt.CustomContextMenu)
        self.seg_tabs.customContextMenuRequested.connect(self._tab_menu)
        bt.addWidget(self.seg_tabs)
        self.tabs.tabBar().hide()
        bt.addWidget(self.doc_sub)
        self.tabs_tb = bt
        bt.hide()
        self.tool_tb = self.title_tb = tb

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit_toolbar()

    def _fit_toolbar(self):
        """จอแคบ (เช่น 1366/1280): ย่อแถวเครื่องมือ — เลิกทำ/ทำซ้ำเหลือแต่ไอคอน, ช่องซูมแคบลง — ไม่ให้ตกไปอยู่ใน »"""
        if not hasattr(self, "_undo_btns"):
            return
        w = self.width()
        compact = w < 1440
        self._search_act.setVisible(not compact); self._search_btn_act.setVisible(compact)
        for a in self._io_acts:   # จอ 1280–1366: ปุ่มเปิด/พิมพ์หลบไป (ยังใช้ Ctrl+O / Ctrl+P / 'ทั้งหมด' ได้)
            a.setVisible(w >= 1300)

    def show_keys(self):
        """F1 = หน้าคีย์ลัดทั้งหมด."""
        if getattr(self, "key_sheet", None) is None:
            self.key_sheet = KeySheet(self)
        self.key_sheet.popup(self.all_btn)

    def _build_all_tools(self):
        """5 คอลัมน์ 11-13 แถวเท่าๆ กัน (เพิ่มคำสั่งใหม่: ใส่คอลัมน์ที่สั้นสุดที่ความหมายตรง) + การตั้งค่าโปรแกรมที่แถบล่าง."""
        ma = self.mode_actions
        for a, name in ((ma["note"], "note"), (ma["underline"], "underline"), (ma["strike"], "strike"), (ma["arrow"], "arrow"), (ma["line"], "line"),
                        (ma["rect"], "rect"), (ma["ellipse"], "ellipse"), (ma["pen"], "pen"), (ma["check"], "check"), (ma["cross"], "cross"), (ma["redact"], "redact"),
                        (self.a_insert_img, "image"), (self.a_paste, "paste"), (self.a_history, "history"), (self.a_comments, "list"), (self.a_replace, "replace"),
                        (self.a_save, "save"), (self.a_saveas, "saveas"), (self.a_saveother, "saveother"), (self.a_saveall, "saveall"), (self.a_merge, "merge"), (self.a_compare, "compare"), (self.a_img2pdf, "img2pdf"),
                        (self.a_recent, "history"), (self.a_clean, "broom"), (self.a_props, "props"), (self.a_folder, "folder"), (self.a_detach, "newwin"), (self.a_close, "close"),
                        (self.a_rot_l, "rotl"), (self.a_rot_r, "rotr"), (self.a_insert, "insert"), (self.a_blank, "blank"), (self.a_extract, "extract"), (self.a_goto, "goto"),
                        (self.a_delete, "trash"), (self.a_watermark, "drop"), (self.a_hf, "hf"), (self.a_clearform, "clear"), (self.a_security, "lock"),
                        (self.a_ocr_all, "ocrall"), (self.a_compress, "shrink"), (self.a_repair, "repair"), (self.a_txt, "txt"), (self.a_img, "imgout")):
            a.setIcon(chrome.icon(name, 18)); a.setProperty("toolIcon", name)
        for a, name in ((self.a_open, "open"), (self.a_print, "print"), (self.a_undo, "undo"), (self.a_redo, "redo")):
            a.setProperty("toolIcon", name)
        self.dock_log.toggleViewAction().setText(tr("บันทึกการทำงาน"))
        self.dock_thumbs.toggleViewAction().setText(tr("แถบหน้า"))
        columns = [
            [("เลือกและแก้ไข", [ma[k] for k in ("pointer", "area", "select", "edittext", "textbox")]
              + [self.a_insert_img, self.a_paste, self.a_replace, self.a_undo, self.a_redo, self.a_history])],
            [("คอมเมนต์และวาด", [ma[k] for k in COMMENT_MODES if k not in DRAW_MODES] + [ma[k] for k in DRAW_MODES] + [self.a_comments])],
            [("จัดระเบียบหน้า", [self.a_rot_l, self.a_rot_r, self.a_insert, self.a_blank, self.a_extract, self.a_delete,
                             self.a_merge, self.a_img2pdf, self.a_watermark, self.a_hf, self.a_goto])],
            [("ไฟล์", [self.a_open, self.a_recent, self.a_save, self.a_saveas, self.a_saveother, self.a_print, self.a_compare, self.a_props,
                      self.a_folder, self.a_detach, self.a_close])],
            [("สแกนและส่งออก", [self.a_ocr, self.a_ocr_all, self.a_ocr_lang, self.a_txt, self.a_img, self.a_compress, self.a_repair]),
             ("ลงนามและปกป้อง", [self.a_stamp, self.a_clearform, self.a_security, self.a_clean, ma["redact"]])],
        ]
        footer = [
            [("แสดง", [self.dock_thumbs.toggleViewAction(), self.dock_log.toggleViewAction(), self.a_panel, self.a_fold])],
            [("ธีม", self.theme_actions), ("ภาษา", self.lang_actions), ("โปรแกรม", [self.a_default_pdf, self.a_check_upd, self.a_keys, self.a_about])],
        ]
        more = ("มุมมองและแท็บ", [self.a_zin, self.a_zout, self.a_fit, self.a_fit_page, self.a_actual, self.a_prev, self.a_next, self.a_first, self.a_last,
                                  self.a_find, self.a_find_next, self.a_find_prev, self.a_saveall, self.a_close_all, self.a_reopen, self.a_next_tab, self.a_prev_tab, self.a_exit])
        self.all_tools = AllTools(self, columns, footer, more)

    def set_theme(self, code):
        if code == chrome.THEME:
            return
        chrome.set_theme(code)
        r = QMessageBox.question(self, APP_NAME, tr("ต้องเปิดโปรแกรมใหม่เพื่อเปลี่ยนธีม — เปิดใหม่เลยไหม?\n"
                                 "Restart PDFThai now to change the theme?"))
        if r == QMessageBox.Yes:
            self._restart = True
            self.close()

    def eventFilter(self, obj, e):
        # กด Alt อย่างเดียวแล้วปล่อย = แสดง/ซ่อนแถบเมนูแบบเดิม (เหมือนโปรแกรม Windows ทั่วไป)
        t = e.type()
        if t == QEvent.KeyPress:
            self._alt_alone = e.key() == Qt.Key_Alt and not e.isAutoRepeat()
            return run_shortcut(e)            # แป้นไทย: Ctrl+= ฯลฯ ที่ Qt หาคำสั่งไม่เจอ
        elif t == QEvent.KeyRelease and e.key() == Qt.Key_Alt and getattr(self, "_alt_alone", False):
            self._alt_alone = False
            if QApplication.activeWindow() is self:
                self.menuBar().setVisible(not self.menuBar().isVisible())
        elif t == QEvent.MouseButtonPress:
            self._alt_alone = False
        return False

    def _sync_tabs(self):
        """แท็บไฟล์แบบ segmented ด้านบน = กระจกของแท็บจริง (QTabWidget ซ่อนแถบตัวเองไว้)."""
        sb, tw = self.seg_tabs, self.tabs
        sb.blockSignals(True)
        while sb.count() > tw.count():
            sb.removeTab(sb.count() - 1)
        while sb.count() < tw.count():
            sb.addTab("")
        for i in range(tw.count()):
            t = tw.tabText(i).replace("&", "&&")        # & ในชื่อไฟล์ต้องเห็น ไม่ใช่ปุ่มลัด
            if sb.tabText(i) != t:
                sb.setTabText(i, t)
            sb.setTabToolTip(i, tw.tabToolTip(i))
        sb.setCurrentIndex(tw.currentIndex())
        self.tabs_tb.setVisible(tw.count() > 0)
        self.files_btn.setText(tr(f"ไฟล์ทั้งหมด ({tw.count()})"))
        sb.blockSignals(False)

    def _fill_files_menu(self):
        """ปุ่ม 'ไฟล์ทั้งหมด': ไฟล์ที่เปิดอยู่ (ที่ดูอยู่มี ✓ ไม่ใช้สีอย่างเดียว) + ไฟล์ที่เปิดล่าสุดซึ่งยังไม่ได้เปิดอยู่ + เปิดไฟล์อื่น."""
        m, tw = self.files_menu, self.tabs
        m.clear()
        start_ui.add_title(m, "เปิดอยู่")
        for i in range(tw.count()):
            on = i == tw.currentIndex()
            a = m.addAction(("✓ " if on else "      ") + f"{i + 1}. " + tw.tabText(i).replace("&", "&&"))
            a.setToolTip(tw.tabToolTip(i))
            a.triggered.connect(lambda _=False, i=i: self.tabs.setCurrentIndex(i))
        opened = {recent._key(st.path) for w in _live_windows() for st in w._states() if st.path}
        rows = [r for r in recent.items() if recent._key(r[0]) not in opened][:8]
        if rows:
            m.addSeparator(); start_ui.add_title(m, "เปิดล่าสุด")
            start_ui.add_recent(m, self.open_recent, rows, numbered=False)
        m.addSeparator()
        m.addAction("      " + tr("เปิดไฟล์อื่น…") + "\tCtrl+O", self.open_dialog)
        m.addAction("      " + tr("ปิดทุกแท็บ") + "\tCtrl+Shift+W", self.a_close_all.trigger)

    def _fill_hl_menu(self):
        self.hl_menu.clear()
        for name, rgb in HL_COLORS:
            a = self.hl_menu.addAction(chrome.swatch(rgb), tr(("✓ " if name == HL["name"] else "    ") + name))
            a.triggered.connect(lambda _=False, n=name, c=rgb: self._set_hl(n, c))

    def _set_hl(self, name, rgb):
        HL["name"], HL["rgb"] = name, rgb
        self.mode_actions["highlight"].setText(tr(f"ไฮไลต์ ({name})"))
        self.set_mode("highlight")

    def _build_statusbar(self):
        sb = self.statusBar()
        self.state_label = chrome.StatusLabel(); sb.addWidget(self.state_label)        # ผลของคำสั่งได้ที่ก่อน
        self.mode_label = chrome.StatusLabel(); sb.addWidget(self.mode_label, 1)        # คำอธิบายเครื่องมือใช้ที่ที่เหลือ
        self.mode_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        lab = QLabel(tr("หน้า")); sb.addPermanentWidget(lab)
        self.page_spin = chrome.PageBox(); self.page_spin.setToolTip(tr("ไปหน้าที่…") + "  (Ctrl+G)")
        self.page_spin.typed.connect(self._page_typed); self.page_spin.left.connect(self._page_left)
        self.page_spin.cancelled.connect(lambda: (self._show_page_no(), self.viewer.setFocus()))
        sb.addPermanentWidget(self.page_spin)
        self.page_total = QLabel("/ 0"); sb.addPermanentWidget(self.page_total)
        if hasattr(self, "_zoom_pill"):
            sb.addPermanentWidget(self._zoom_pill)
        self._doc_status = [lab, self.page_spin, self.page_total, self.mode_label] + ([self._zoom_pill] if hasattr(self, "_zoom_pill") else [])
        sb.setMinimumHeight(sb.sizeHint().height())        # ซ่อนแล้วแถบล่างไม่เตี้ยลง หน้าจอไม่ขยับ

    def _zoom_from_box(self, *_):
        t = self.zoom_box.currentText().strip().rstrip("%")
        fit = next((k for k, name in FITS.items() if t in (name, tr(name))), None)
        try:
            z = fit or float(t) / 100 * 96 / 72
        except ValueError:
            z = 0.0
        self._zoom_to(z) if fit or 0 < z < 1e6 else self._update_ui()      # พิมพ์อย่างอื่น: กลับเป็นค่าเดิม

    def _zoom_to(self, z):
        self.viewer.set_zoom(z); self._update_ui()

    # ------------------------------------------------------------ state
    def log(self, tag, msg, show=None):
        """บันทึกการทำงาน + แถบสถานะ (แผงบันทึกซ่อนอยู่ตามปกติ: ลงบันทึกอย่างเดียว = กดแล้วจอเงียบ, กฎข้อ 5).
        show=False: รายละเอียดเสริมที่ตามหลังผลหลัก ไม่ให้ทับผลบนแถบสถานะ. ห้ามใช้กับ TAG_ERR."""
        self.logbox.appendPlainText(tr(f"{tag} {msg}"))
        if (tag != TAG_INFO if show is None else show) and hasattr(self, "state_label"):
            self.state_label.setText(tr(f"{tag} {msg}"))

    def _crash_note(self, etype, e, tb):
        """ข้อผิดพลาดที่ไม่คาดคิด: บอกบนจอ + ลงบันทึกกิจกรรม (เดิมใน .exe เงียบ เห็นแค่ 'กดแล้วไม่ทำงาน')."""
        import traceback
        sys.__excepthook__(etype, e, tb) if sys.__stderr__ else None
        try:
            back = any([w._undo_half() for w in _live_windows()])
            at = traceback.extract_tb(tb)[-1]
            self.log(TAG_ERR, f"คำสั่งทำงานไม่สำเร็จ: {etype.__name__}: {e} ({Path(at.filename).name}:{at.lineno})")
            self.state_label.setText(tr(f"[ผิดพลาด] คำสั่งทำงานไม่สำเร็จ — ไฟล์กลับเป็นเหมือนเดิม: {e}" if back
                                     else f"[ผิดพลาด] คำสั่งทำงานไม่สำเร็จ: {e}"))
        except Exception:
            pass

    def _undo_half(self, only: DocTab | None = None) -> bool:
        """คำสั่งล้มกลางทางโดยไม่คาดคิด (จำไฟล์ไว้แล้วแต่ยังไม่ถึง _changed): คืนไฟล์ก่อนแก้ ไม่ให้เหลือของที่แก้ไปครึ่งเดียว
        และไม่ทิ้งขั้นที่ไม่มีชื่อไว้ในประวัติ. กำลังพิมพ์อยู่ = ขั้นนั้นรอข้อความ ไม่ใช่คำสั่งที่ล้ม."""
        if getattr(self, "_trying", False):       # _attempt() คืนไฟล์เอง
            return False
        done = False
        for st in [only] if only else self._states():
            if st.doc is not None and st.history and st.history[-1]["msg"] is None and not st.viewer.inline_active():
                self._rollback(st); done = True
        return done

    def _report_engines(self):
        self.tessdata = find_tessdata()
        self.tess_exe = find_tesseract_exe()
        if not self.tessdata:
            self.log(TAG_WARN, "ไม่พบโมเดลภาษาไทย (tessdata/tha.traineddata) — ใช้ OCR ไม่ได้")
        elif self.tess_exe:
            self.log(TAG_INFO, f"{APP_NAME} v{VERSION} พร้อม — OCR: tesseract (แม่นยำ)")
        else:
            self.log(TAG_WARN, "ไม่พบ tesseract — ใช้ OCR สำรองในตัว (แม่นยำน้อยกว่า)")

    def _update_ui(self):
        has = self.doc is not None
        for a in self.doc_actions:
            a.setEnabled(has)
        self.a_undo.setEnabled(has and bool(self.history))
        self.a_redo.setEnabled(has and bool(self.cur and self.cur.redo))
        key = (id(self.cur), len(self.history), len(self.cur.redo) if self.cur else 0, self.cur.base_msg if self.cur else "")
        if key != getattr(self, "_hist_key", None):
            self._hist_key = key
            self._refresh_history()
        self.search.setEnabled(has)
        name = self.path.name if self.path else (tr("ไม่มีชื่อ") if has else "")
        self.setWindowTitle(f"{'* ' if self.dirty else ''}{name}{' — ' if name else ''}{APP_NAME}")
        if has:
            self.page_total.setText(f"/ {self.doc.page_count}"); self.page_spin.set_pages(self.doc.page_count)
            self.zoom_box.setCurrentIndex(list(FITS).index(self.viewer.fit) if self.viewer.fit else self.zoom_box.findText(f"{round(self.viewer.zoom * 72 / 96 * 100)}%"))      # แถบเลือกในรายการตรงกับที่ใช้อยู่
            self.zoom_box.setEditText(tr(FITS[self.viewer.fit]) if self.viewer.fit else f"{round(self.viewer.zoom * 72 / 96 * 100)}%")
        for w in self._doc_status:          # ไม่มีไฟล์เปิด: ไม่ค้างเลขหน้า/ซูม/วิธีใช้เครื่องมือของไฟล์ที่ปิดไปแล้ว
            w.setVisible(has)
        self.mode_label.setText(tr(f"โหมด: {MODES[self.mode]}"))
        i = self.tabs.currentIndex()
        if has and i >= 0:
            self.tabs.setTabText(i, f"{'* ' if self.dirty else ''}{self.path.name if self.path else tr('ไม่มีชื่อ')}")
            self.tabs.setTabToolTip(i, str(self.path) if self.path else tr("ยังไม่ได้บันทึก"))
        self.a_ocr_all.setEnabled(self.tabs.count() > 1)
        self.a_next_tab.setEnabled(self.tabs.count() > 1); self.a_prev_tab.setEnabled(self.tabs.count() > 1)
        self.a_draw.setEnabled(has); self.a_pages.setEnabled(has); self.save_btn.setEnabled(has)
        self.a_draw.setChecked(self.mode in DRAW_MODES)
        self._sync_tabs()
        if has:
            self.doc_title.setText(self.path.name if self.path else tr("ไม่มีชื่อ"))
            n = self.doc.page_count
            self.doc_sub.setText(tr(f"แก้ไขแล้ว · ยังไม่บันทึก · {n} หน้า" if self.dirty else f"{n} หน้า"))
            self.page_head.say(tr(f"{n} หน้า"))
            self._mark_viewing(self.viewer.current)
        else:
            self.doc_title.setText(APP_NAME); self.doc_sub.setText(tr("เปิดไฟล์ PDF หรือลากไฟล์มาวางที่นี่"))
            self.page_head.say("")
        self.page_head.set_open(has)
        self.finder.sync()

    def _on_page_changed(self, i):
        if self.mode == "edittext":
            QTimer.singleShot(300, self._auto_ocr)
        self.page_spin.blockSignals(True); self.page_spin.setValue(i + 1); self.page_spin.blockSignals(False)
        if 0 <= i < self.thumbs.count():
            self.thumbs.blockSignals(True)
            self.thumbs.setCurrentRow(i, QItemSelectionModel.NoUpdate)
            self.thumbs.blockSignals(False)
            self._mark_viewing(i)
        QTimer.singleShot(250, self, self._ocr_sync)

    def _mark_viewing(self, i):
        """ภาพย่อหน้าที่กำลังดู: กรอบเน้น + ข้อความ "· กำลังดู" (ไม่บอกด้วยสีอย่างเดียว)."""
        if 0 <= i < self.thumbs.count():
            self.thumbs.mark(i)

    def _zoom_thumbs(self, step: int, at: QPoint | None = None):
        """ปุ่ม − + บนหัวแถบหน้า / Ctrl + ล้อเมาส์: ย่อ = แถวละหลายหน้าขึ้น. จำไว้ใช้กับทุกไฟล์และครั้งต่อไป."""
        th = self.thumbs; was, want = th.cols, th.want
        if self.doc is None:
            return
        if not th.set_columns(was - step, at):       # ไปต่อไม่ได้: บอกว่าต้องทำอะไร ไม่เงียบ
            th.want = want
            if was == th.MOST if step < 0 else th.iconSize().width() >= th.LARGE:      # แถบกว้างกว่านี้ก็ไม่ช่วยแล้ว
                return self.state_label.setText(tr("[ภาพหน้าใหญ่สุดแล้ว]" if step > 0 else "[ภาพหน้าเล็กสุดแล้ว]"))
            return self.state_label.setText(tr("[ภาพหน้าใหญ่สุดแล้ว] ลากขอบขวาของแถบหน้าให้กว้างขึ้น ภาพจะใหญ่ขึ้นอีก" if step > 0
                                               else "[ภาพหน้าเล็กสุดแล้ว] ลากขอบขวาของแถบหน้าให้กว้างขึ้น จะเรียงได้หลายหน้าขึ้นอีก"))
        self.thumb_cols = th.cols; i18n.put(thumb_cols=th.cols)
        for st in self._states():
            if st.thumbs is not th:
                st.thumbs.want = th.cols; st.thumbs._fit_icons()
        self.state_label.setText(tr(f"[ภาพหน้า] แสดงแถวละ {th.cols} หน้า"))

    def set_mode(self, key):
        if key != "edittext" or self.mode != key:
            self.viewer.finish_inline()
        if key != "edittext":
            self.viewer.select_obj(None)
            self.viewer.select_para(None)
            self.viewer.edge_hover = None
        if key != self.mode and self._ocr_open():      # เปลี่ยนเครื่องมือ = ไปแผงของเครื่องมือนั้น
            self._insp_w = None; self._insp_slot.removeWidget(self.ocr_panel); self.ocr_panel.hide()
        self.mode = key
        self.viewer.mode = key
        if hasattr(self, "edit_bar") and not self.viewer.inline_active():
            self._edit_bar_idle()
        self.viewer.ann_color, self.viewer.ann_width = self.ann_color, self.ann_width
        if key in DRAW_MODES:
            self._last_draw = key
        if hasattr(self, "a_draw"):
            self.a_draw.setChecked(key in DRAW_MODES)
        if key in self.mode_actions:
            self.mode_actions[key].setChecked(True)
        else:  # โหมดพิเศษ (วางลายเซ็น) — ไม่มีปุ่มโหมดค้างไว้
            self.mode_group.setExclusive(False)
            for a in self.mode_actions.values():
                a.setChecked(False)
            self.mode_group.setExclusive(True)
        if key not in ("select", "area", "pointer"):
            self.viewer.clear_sel()
        if key not in ("select", "area", "pointer"):
            self.viewer.select_ann(None)
            self.viewer.hole = None
        cur = Qt.ArrowCursor if key == "pointer" else Qt.CrossCursor if key == "area" else \
            Qt.IBeamCursor if key in ("select", "textbox") or key in TEXT_MARK_MODES else Qt.CrossCursor
        for w in self.viewer.pages:
            w.setCursor(cur)
        self._update_ui()
        if key == "edittext":
            QTimer.singleShot(0, self._auto_ocr)

    # ---------------------------------------------------------------- OCR อัตโนมัติในโหมดแก้ไข
    # ------------------------------------------------------------ การ์ด "อ่าน OCR" (spinner + %)
    def _busy_start(self, title, detail, modal=False, cancel=None, owner=None):
        """owner = งาน OCR อัตโนมัติที่การ์ดนี้พูดแทน (None = คำสั่งที่ผู้ใช้กด). การ์ดมีใบเดียว: งานหนึ่งจบต้องไม่ปิดการ์ดของอีกงาน
        เพราะการ์ดแบบ modal คือสิ่งที่กันไม่ให้ผู้ใช้ไปแท็บอื่นระหว่างที่คำสั่งยังทำไม่เสร็จ."""
        if getattr(self, "busy", None) is None:
            self.busy = chrome.BusyOverlay(self)
            self._busy_timer = QTimer(self, interval=200)
            self._busy_timer.timeout.connect(self._busy_tick)
        self._busy_fn, self._busy_owner = None, owner
        self.busy.start(title, detail, modal, cancel)
        self._busy_timer.start()

    def _busy_tick(self):
        w = getattr(self, "_auto_ocr_worker", None)
        if w is not None and w.index < 0 and not w.cancelled:      # หน้าที่กำลังอ่านถูกลบไปแล้ว: เลิกอ่าน ไม่ให้การ์ดค้างและหน้าถัดไปรอ
            return self._stop_ocr(w)
        if self._busy_fn is not None and self.busy.isVisible():
            try:
                self._busy_fn()
            except Exception:
                pass

    def _busy_stop(self, owner=None):
        if getattr(self, "busy", None) is None or self._busy_owner is not owner:
            return
        self._busy_timer.stop(); self._busy_fn = self._busy_owner = None
        self.busy.stop()
        w = getattr(self, "_auto_ocr_worker", None)
        if owner is None and w is not None and not w.cancelled and not getattr(w, "held", False) and getattr(w, "show_card", None):
            w.show_card()                    # OCR อัตโนมัติที่อ่านอยู่ก่อนคำสั่งนี้ยังไม่เสร็จ: บอกต่อ ไม่เงียบ

    def _auto_ocr(self):
        """โหมดแก้ไขบนหน้าสแกน: อ่านข้อความจากภาพให้เอง (ไม่ต้องกดเมนู OCR) แล้วคลิกแก้ได้เลย."""
        from core.ocr import is_scanned_page, page_scan_png
        st = self.cur
        if (self.mode != "edittext" or not st or not st.doc or not self.tessdata or not self.tess_exe
                or getattr(self, "_auto_ocr_worker", None) is not None or getattr(self, "_quiet_ocr", False)
                or (self.busy_active() and self.busy.modal)):
            return
        i = st.viewer.current
        if not (0 <= i < st.doc.page_count) or i in st.auto_ocr_tried:
            return
        st.auto_ocr_tried.add(i)
        page = seen(st.doc[i])
        if not is_scanned_page(page):
            return self._auto_ocr_images(st, i, page)
        try:
            png = page_scan_png(page)
        except Exception as e:
            return self.log(TAG_ERR, f"OCR อัตโนมัติไม่สำเร็จ หน้า {i + 1}: {e}")
        msg = f"[กำลังอ่าน] หน้า {i + 1} เป็นภาพสแกน — กำลังอ่านข้อความ (OCR อัตโนมัติ) รอสักครู่…"
        self.state_label.setText(tr(msg))
        self.log(TAG_INFO, msg)
        import time
        mp, t0 = OcrEta.page_mp(page), time.monotonic()
        exp = OcrEta.expect(mp)
        w = PageOcrWorker(st, i, png, self.tessdata, self.tess_exe)
        w.done.connect(self._auto_ocr_done)
        w.cancelled, w.mp, w.t0 = False, mp, t0
        self._auto_ocr_worker = st.ocr_worker = w
        name = st.path.name if st.path else ""

        def card():
            self._busy_start(tr("อ่าน OCR"), tr(f"หน้า {i + 1} เป็นภาพสแกน — กำลังอ่านข้อความ ({name})"),
                             cancel=lambda: self._cancel_auto_ocr(w), owner=w)
            self._busy_fn = tick

        def tick():
            el = time.monotonic() - w.t0
            self.busy.set_progress(OcrEta.frac(el, exp) * 100,
                                   tr(f"หน้า {i + 1} เป็นภาพสแกน — กำลังอ่านข้อความ ({name}) • {el:.0f} วินาที"), estimated=True)
        w.show_card = card; card()
        _run(w)

    def _auto_ocr_images(self, st, i, page):
        """หน้าผสม (มีข้อความจริงอยู่แล้ว): อ่านเฉพาะรูปที่มีตัวหนังสือ — ลายเซ็น/ตรายาง/โลโก้คงเป็นรูป."""
        from core.ocr import image_ocr_targets
        jobs = []
        try:
            for ob in image_ocr_targets(page):
                pix = render_object(page, ob, 300, alpha=False); pix.set_origin(0, 0)
                if not pix.is_unicolor:
                    jobs.append((pix, pymupdf.Rect(ob.rect)))
        except Exception as e:
            return self.log(TAG_ERR, f"OCR อัตโนมัติไม่สำเร็จ หน้า {i + 1}: {e}")
        if not jobs:
            return
        import time
        w = ImageOcrWorker(st, i, jobs, self.tessdata, self.tess_exe)
        w.mp, w.t0 = sum(px.width * px.height for px, _ in jobs) / 1e6, time.monotonic()
        w.done.connect(self._auto_ocr_images_done)
        self._auto_ocr_worker = st.ocr_worker = w
        exp, name = OcrEta.expect(w.mp), st.path.name if st.path else ""
        text = lambda: tr(f"หน้า {i + 1} มีตัวหนังสือที่เป็นรูป — กำลังอ่านข้อความ ({name}) • {time.monotonic() - w.t0:.0f} วินาที")

        def card():     # เสร็จเร็วกว่าครึ่งวินาที = ไม่ต้องโผล่การ์ดมากะพริบ
            if self._auto_ocr_worker is not w or w.cancelled or getattr(w, "held", False) or self.busy_active():
                return
            self._busy_start(tr("อ่าน OCR"), text(), cancel=lambda: self._cancel_auto_ocr(w), owner=w)
            self._busy_fn = lambda: self.busy.set_progress(OcrEta.frac(time.monotonic() - w.t0, exp) * 100, text(), estimated=True)
        w.show_card = card
        _run(w)
        QTimer.singleShot(500, card)

    def busy_active(self) -> bool:
        return getattr(self, "busy", None) is not None and self.busy.isVisible()

    def _auto_ocr_hold(self, st, again) -> bool:
        """อ่านเสร็จตอนผู้ใช้กำลังพิมพ์ในไฟล์นั้น: รอให้พิมพ์เสร็จก่อนค่อยวางผล (วางตอนนี้ = ปิดกล่องที่พิมพ์อยู่).
        ระหว่างรอ OCR ยังนับว่าทำงานอยู่ เลขหน้าจึงยังตามหน้าเดิม (_follow_pages) และไม่เริ่มอ่านหน้าใหม่ซ้อน."""
        w = self._auto_ocr_worker
        if w is None or w.cancelled or st not in self._states() or not (st.viewer.inline_active() or self.finder.busy or _asking()):
            return False
        if not getattr(w, "held", False):
            w.held = True; self._busy_stop(w)
        QTimer.singleShot(700, self, lambda: self._auto_ocr_worker is w and again())
        return True

    def _auto_ocr_late(self) -> bool:
        """ปิดหน้าต่างไปแล้ว แต่ผล OCR ที่ค้างอยู่ในคิวเพิ่งมาถึง: ทิ้ง."""
        return self._auto_ocr_worker is None and not self.isVisible()

    def _auto_ocr_images_done(self, st, i, found, err):
        if self._auto_ocr_late() or self._auto_ocr_hold(st, lambda: self._auto_ocr_images_done(st, i, found, err)):
            return
        w, self._auto_ocr_worker = self._auto_ocr_worker, None
        st.ocr_worker, i = None, w.index if w is not None else i       # หน้าอาจเลื่อน/ถูกลบระหว่างอ่าน
        w.wait(2000); w.deleteLater(); w.show_card = None      # ไม่ให้ตัวงานกับการ์ดจับมือกันค้างในหน่วยความจำ
        self._busy_stop(w)
        if w.cancelled:
            self.log(TAG_INFO, f"ยกเลิก OCR อัตโนมัติ หน้า {i + 1} — ไม่ได้ใช้ผล" if i >= 0 else "หน้าที่กำลังอ่าน OCR ถูกลบไปแล้ว — ไม่ได้ใช้ผล")
        elif err and not found:
            self.log(TAG_ERR, f"OCR อัตโนมัติไม่สำเร็จ หน้า {i + 1}: {err}")
        elif i < 0:
            self.log(TAG_INFO, "หน้าที่กำลังอ่าน OCR ถูกลบไปแล้ว — ไม่ได้ใช้ผล")
        elif st in self._states() and self._ocr_stale(w, st, i, found=found):
            self._ocr_reread(st, i)
        elif found:
            self._apply_image_ocr(st, i, found)
        else:
            self.log(TAG_INFO, f"หน้า {i + 1}: รูปในหน้านี้ไม่มีตัวหนังสือที่อ่านได้ชัด — คงเป็นรูป (ต้องการแปลงเอง: ดับเบิลคลิกที่รูป)")
        QTimer.singleShot(0, self._auto_ocr)

    def _apply_image_ocr(self, st, i, found):
        """วางข้อความล่องหนทับรูป. ผู้ใช้ทำงานต่อได้ระหว่างอ่าน -> ใช้ผลเฉพาะรูปที่ยังอยู่ที่เดิม."""
        from core.ocr import add_ocr_layer, image_ocr_targets, lines_clear_of_text
        if st not in self._states() or not st.doc or i >= st.doc.page_count:
            return
        page = seen(st.doc[i])
        now = [o.rect for o in image_ocr_targets(page)]
        lines = [ln for r, ls in found if any(max(abs(a - b) for a, b in zip(r, q)) < 1 for q in now) for ln in ls]
        lines = lines_clear_of_text(page, lines)
        del page
        if not lines:
            return
        self._snapshot(st, auto=st.viewer.page_keys[i])
        try:
            self._upright(i, st)
            add_ocr_layer(st.doc[i], lines)
        except Exception as e:
            self._rollback(st)
            return self.log(TAG_ERR, f"OCR อัตโนมัติไม่สำเร็จ หน้า {i + 1}: {e}")
        rv = [pymupdf.Rect(b) * (72 / 300) for ln in lines for b in ln.get("review", [])]
        if rv:
            st.viewer.ocr_review[i] = st.viewer.ocr_review.get(i, []) + rv
        st.ocr_reads[st.viewer.page_keys[i]] = ocr_ui.note(st.language, lines)
        self._changed(f"OCR อัตโนมัติ หน้า {i + 1}: อ่านตัวหนังสือในรูปได้ {len(lines)} บรรทัด — คลิกข้อความเพื่อแก้ได้เลย",
                      rebuild=False, pages=[i], st=st)
        self.log(TAG_WARN, f"ตรวจทานผลเสมอ — คำที่อ่านไม่ชัด {len(rv)} จุด มีป้าย [ตรวจ] กำกับบนหน้า", show=False)

    @staticmethod
    def _ocr_stale(w, st, i, lines=(), found=None) -> bool:
        """ไฟล์ถูกแก้ระหว่างที่ OCR อ่าน และตรงที่อ่านได้ไม่เหมือนเดิมแล้ว (ปิดทับ ลบ ย้าย หมุน): ห้ามวางผล.
        วางลงไป = ข้อความลับที่เพิ่งปิดทับกลับมาซ่อนอยู่ในไฟล์."""
        from core.ocr import image_ocr_targets, page_scan, still_there
        if getattr(w, "step", None) in (None, st.step) or st.doc is None or i >= st.doc.page_count:
            return False
        page = st.doc[i]
        whole = lambda px: [{"bbox": (0, 0, px.width, px.height)}]          # อ่านไม่ได้อะไรเลย: ดูทั้งภาพ (หน้าตะแคงที่เพิ่งหมุนให้ตรง)
        if found is None:
            was = pymupdf.Pixmap(w.png)
            return not still_there(lines or whole(was), was, page_scan(page))
        page = seen(page); now, k = image_ocr_targets(page), 300 / 72
        for rect, ls in found or [(r, []) for _px, r in w.jobs]:
            was = next(px for px, r in w.jobs if r == rect)
            ob = next((o for o in now if max(abs(a - b) for a, b in zip(rect, o.rect)) < 1), None)
            at = (rect.x0 * k, rect.y0 * k) if ls else (0, 0)
            if ob is None or not still_there(ls or whole(was), was, render_object(page, ob, 300, alpha=False), at):
                return True
        return False

    def _ocr_reread(self, st, i):
        st.auto_ocr_tried.discard(i)          # อ่านใหม่จากหน้าที่เป็นอยู่ตอนนี้ (เมื่ออยู่โหมดแก้ไขหน้านี้)
        self.log(TAG_INFO, f"[ไม่ใช้ผล OCR] หน้า {i + 1} ถูกแก้ระหว่างที่กำลังอ่าน — จะอ่านใหม่จากหน้าปัจจุบัน", show=True)

    def _stop_ocr(self, w):
        w.cancelled = True
        w.job.stop()
        self._busy_stop(w)

    def _cancel_auto_ocr(self, w):
        self._stop_ocr(w)
        self.state_label.setText(tr(f"[ยกเลิก] หยุดอ่าน OCR หน้า {w.index + 1} — อ่านทีหลังได้ที่ปุ่ม OCR"))

    def _leave_ocr(self, st):
        """แท็บกำลังไปจากหน้าต่างนี้ (ปิด / แยกหน้าต่าง) ระหว่างที่หน้าของมันถูกอ่าน OCR อยู่: หยุดอ่านและเก็บการ์ด
        ไม่งั้นการ์ดค้างทับหน้าแรกหรือไฟล์อื่น และแท็บที่เหลือต้องรองานที่ไม่มีใครใช้. หน้านั้นไม่นับว่าอ่านแล้ว (หน้าต่างใหม่อ่านให้เอง)."""
        w = st.ocr_worker
        if w is not None and w is getattr(self, "_auto_ocr_worker", None) and not w.cancelled:
            st.auto_ocr_tried.discard(w.index); self._stop_ocr(w)

    def _auto_ocr_done(self, st, i, lines, err):
        from core.ocr import add_ocr_layer, lines_clear_of_text
        if self._auto_ocr_late() or self._auto_ocr_hold(st, lambda: self._auto_ocr_done(st, i, lines, err)):
            return
        w, self._auto_ocr_worker = self._auto_ocr_worker, None
        st.ocr_worker, i = None, w.index if w is not None else i       # หน้าอาจเลื่อน/ถูกลบระหว่างอ่าน
        cancelled = bool(getattr(w, "cancelled", False))
        if w is not None:
            w.wait(2000); w.deleteLater(); w.show_card = None
            if not err and not cancelled:
                import time
                OcrEta.learn(w.mp, time.monotonic() - w.t0)
        self._busy_stop(w)
        if cancelled:
            self.log(TAG_INFO, f"ยกเลิก OCR อัตโนมัติ หน้า {i + 1} — ไม่ได้ใช้ผล" if i >= 0 else "หน้าที่กำลังอ่าน OCR ถูกลบไปแล้ว — ไม่ได้ใช้ผล")
        elif err:
            self.log(TAG_ERR, f"OCR อัตโนมัติไม่สำเร็จ หน้า {i + 1}: {err}")
        elif i < 0:
            self.log(TAG_INFO, "หน้าที่กำลังอ่าน OCR ถูกลบไปแล้ว — ไม่ได้ใช้ผล")
        elif st in self._states() and st.doc and i < st.doc.page_count and self._ocr_stale(w, st, i, lines):
            self._ocr_reread(st, i)
        elif st in self._states() and st.doc and i < st.doc.page_count:
            read, lines = len(lines), lines_clear_of_text(seen(st.doc[i]), lines)      # ข้อความที่มีอยู่แล้วไม่วางซ้ำ
            if read and not lines:
                self.log(TAG_INFO, f"หน้า {i + 1}: มีข้อความอยู่แล้ว — ข้าม", show=True)
            elif not lines and st.doc[i].get_text("text").strip():
                self.log(TAG_INFO, f"หน้า {i + 1}: รูปในหน้านี้ไม่มีตัวหนังสือที่อ่านได้ชัด — คงเป็นรูป (ต้องการแปลงเอง: ดับเบิลคลิกที่รูป)", show=True)
            elif not lines:
                self.log(TAG_WARN, f"หน้า {i + 1}: ไม่พบตัวอักษรในภาพสแกน")
            else:
                self._snapshot(st, auto=st.viewer.page_keys[i])
                try:
                    self._upright(i, st)           # อ่านจากภาพตามที่ตาเห็น: พิกัดตรงกันเมื่อหน้าไม่หมุน
                    add_ocr_layer(st.doc[i], lines)
                except Exception as e:
                    self._rollback(st)
                    return self.log(TAG_ERR, f"OCR อัตโนมัติไม่สำเร็จ หน้า {i + 1}: {e}")
                k = 72 / 300
                st.viewer.ocr_review[i] = [pymupdf.Rect(b) * k for ln in lines for b in ln.get("review", [])]
                n_fix = sum(1 for ln in lines if ln.get("fixed"))
                n_rev = len(st.viewer.ocr_review[i])
                info = st.ocr_reads[st.viewer.page_keys[i]] = ocr_ui.note(st.language, lines)
                self._changed(f"OCR อัตโนมัติ หน้า {i + 1}: อ่านได้ {len(lines)} บรรทัด ({ocrlang.label(info.langs)}) — คลิกข้อความเพื่อแก้ได้เลย",
                              rebuild=False, pages=[i], st=st)
                self._ocr_sync()
                if n_fix:
                    self.log(TAG_INFO, f"เติมวรรณยุกต์/สระที่ OCR อ่านหล่นให้ {n_fix} บรรทัด (เทียบพจนานุกรม)")
                self.log(TAG_WARN, f"ตรวจทานผลเสมอ — คำที่อ่านไม่ชัด {n_rev} จุด มีป้าย [ตรวจ] กำกับบนหน้า", show=False)
        QTimer.singleShot(0, self._auto_ocr)    # เลื่อนไปหน้าอื่นระหว่างรอ: ทำหน้าปัจจุบันต่อ

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape and self.viewer.mode not in ("select", "area", "pointer"):
            self.set_mode("pointer"); return
        if e.key() in (Qt.Key_Home, Qt.Key_End) and self.doc and not e.modifiers() & ~(Qt.ControlModifier | Qt.KeypadModifier):      # ไม่มีส่วนไหนใช้ปุ่มนี้
            (self.a_first if e.key() == Qt.Key_Home else self.a_last).trigger(); return
        if e.key() == Qt.Key_Delete and self.doc:    # ไม่มีส่วนไหนรับปุ่มนี้ = ไม่มีอะไรถูกเลือก: อย่าเงียบ
            self.state_label.setText(tr("[ยังไม่ได้เลือกอะไร] ลบทั้งหน้า: คลิกหน้าในแถบซ้ายแล้วกด Delete • ลบข้อความ/รูป: คลิกขอบกรอบก่อน"))
        super().keyPressEvent(e)

    def _obj_action(self, mode, index, obj, arg):
        v, page = self.viewer, self.doc[index]
        key = lambda r: (index, tuple(round(x, 1) for x in r))
        pref = v.layer_of(index, obj)
        if mode == "objlayer" and obj.layer is None:  # ยังไม่ทับข้อความ: จำไว้ใช้ตอนย้ายไปทับ
            v.layer_pref[key(obj.rect)] = "front" if arg else "back"
            v.select_obj(index, obj.rect)
            self.log(TAG_INFO, f"รูปนี้ยังไม่ทับข้อความ — จำไว้ว่า '{'ไว้หน้าข้อความ' if arg else 'ไว้หลังข้อความ'}' "
                               "จะมีผลเมื่อย้ายไปทับข้อความ", show=True)
            return
        stream = None
        if mode == "objreplace":
            f = dialogs.pick_file(self, "เลือกรูปใหม่", IMAGE_FILTER)
            if not f:
                return
            stream = Path(f).read_bytes()
            try:
                _d, _t, iw, ih, _dpi = photo(stream)
            except Exception as ex:
                return self.log(TAG_ERR, f"แก้รูปไม่สำเร็จ หน้า {index + 1}: {ex}")
            arg = fit_rect(obj.rect, iw, ih)
        self._snapshot()
        res, was = None, glance(page, obj.rect)
        try:
            if mode == "objdelete":
                ok = delete_object(page, obj)
            elif mode == "objreplace":
                dst = arg
                ok, res = place_object(page, obj, obj.rect, pref != "back", stream=stream, swap=True)
            else:
                dst = arg if mode == "objmove" else obj.rect
                front = (pref != "back") if mode == "objmove" else arg
                ok, res = place_object(page, obj, dst, front)
            err = "หาคำสั่งวาดรูปนี้ในหน้าไม่พบ (รูปอาจอยู่ในกลุ่มวัตถุซ้อน)"
        except Exception as ex:
            ok, err = None, ex
        if not ok:
            self._rollback()
            return self.log(TAG_ERR, f"แก้รูปไม่สำเร็จ หน้า {index + 1}: {err}")
        if mode in ("objdelete", "objreplace", "objmove"):   # ข้อความ OCR ในรูป (หัวจดหมาย ฯลฯ) ตามรูปไป / ลบไปกับรูป
            from core.ocr import move_image_ocr
            if move_image_ocr(self.doc[index], obj.rect, dst if mode == "objmove" else None):
                rv = v.ocr_review.get(index, [])
                v.clear_review(index, obj.rect)
                if mode == "objmove":
                    m = obj.rect.torect(dst)
                    v.ocr_review[index] = v.ocr_review.get(index, []) + [q * m for q in rv if q.intersects(obj.rect)]
        unseen = mode in ("objdelete", "objmove") and not (mode == "objmove" and dst.intersects(obj.rect)) and not unlike(was, glance(self.doc[index], obj.rect))
        blank = lambda: unseen and self.log(TAG_WARN, "รูปนี้มองไม่เห็นอยู่ก่อนแล้ว (รูปเปล่า จางมาก หรือถูกบังมิด) — สิ่งที่ยังเห็นตรงนั้นเป็นเส้นหรือพื้นที่วาดไว้ ไม่ใช่รูป")
        if mode == "objdelete":
            v.select_obj(None)
            self._changed(f"ลบรูป หน้า {index + 1}", rebuild=False, pages=[index])
            return blank()
        v.layer_pref.pop(key(obj.rect), None)
        if pref and res is None:
            v.layer_pref[key(dst)] = pref
        v.select_obj(index, dst)
        mm = lambda x: x * 25.4 / 72
        where = {"front": "อยู่หน้าข้อความ", "back": "อยู่หลังข้อความ", "hidden": "อยู่หน้าข้อความ", None: "ไม่ทับข้อความ"}[res]
        msg = (f"ย้าย/ปรับขนาดรูป หน้า {index + 1} → {mm(dst.width):.0f}×{mm(dst.height):.0f} มม. ({where})"
               if mode == "objmove" else f"แทนที่รูป หน้า {index + 1}" if mode == "objreplace"
               else f"จัดชั้นรูป หน้า {index + 1}: {where}")
        self._changed(msg, rebuild=False, pages=[index])
        blank()
        if res == "hidden":
            self.log(TAG_WARN, "ไว้หลังข้อความไม่ได้: ข้อความกับพื้นหลังทึบอยู่ในชั้นเดียวกัน รูปจะถูกบังมิด — คงไว้หน้าข้อความ")

    # ---------------------------------------------------------------- พื้นที่ / กล่อง / เส้น (โหมดแก้ไข)
    @staticmethod
    def _area_says(got) -> str:
        """แถบสถานะเมื่อเลือกได้แล้ว: เลือกอะไรอยู่ ทำอะไรต่อได้."""
        if got.what == "area":
            return tr(f"[เลือกพื้นที่] {area_text(got)} — ลาก = ย้ายทั้งหมด • ลากมุม = ย่อ-ขยาย • Delete = ลบ • Esc = เลิกเลือก")
        if got.what == "line":
            return tr("[เลือกเส้น] ลาก = ย้าย • ลากปลาย = ยืด-หด • Delete = ลบ • ความหนา: แผงขวา หรือคลิกขวา")
        return tr("[เลือกกล่อง] ลาก = ย้าย • ลากจุดที่ขอบ = ปรับขนาด • Delete = ลบ • ความหนาเส้น: แผงขวา หรือคลิกขวา")

    def _area_pick(self, mode, index, rect):
        """shapepick = คลิกที่ว่าง/เส้น/กล่อง, areapick = ลากคลุมพื้นที่."""
        v = self.viewer
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            page = self.doc[index]
            got = areas.pick_area(page, v.sheet_on(index), rect, lines_on_page(page)) if mode == "areapick" else areas.pick_at(v.sheet_on(index), rect.tl)
            err = None
        except Exception as ex:
            got, err = None, ex
        finally:
            QApplication.restoreOverrideCursor()
        if got is not None:
            v.select_para(None); return v.select_area(index, got)
        v.select_area(None)
        if err is not None:
            return self.log(TAG_ERR, f"เลือกของบนหน้านี้ไม่ได้ หน้า {index + 1}: {err}")
        if mode == "areapick":
            return self.state_label.setText(tr("[ไม่มีอะไรถูกเลือก] ลากให้คลุมทั้งกล่องหรือทั้งบรรทัด (ของที่โผล่ออกนอกกรอบจะไม่ถูกเลือก)"))
        self._on_page_action("edittext", index, rect)      # คลิกที่ว่างจริงๆ: บอกเหมือนเดิมว่าไม่พบข้อความ

    def _area_action(self, mode, index, got, arg=None):
        """ย้าย ย่อ-ขยาย ลบ จัดชั้น ปรับความหนาเส้น ของพื้นที่/กล่อง/เส้นที่เลือก."""
        v, name = self.viewer, area_name(got)
        if mode == "objcopy":
            return self._area_copy(index, got)
        page = self.doc[index]
        if not got.sheet.fits(page):
            v.select_area(None)
            return self.state_label.setText(tr("[ยังไม่ได้ทำ] หน้านี้เปลี่ยนไปหลังจากเลือกไว้ — เลือกใหม่อีกครั้ง"))
        if mode == "areainside":
            return self._area_pick("areapick", index, got.rect + (-1, -1, 1, 1))
        old, new, err = pymupdf.Rect(got.rect), None, None
        self._snapshot()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            if mode == "objdelete":
                areas.remove(page, got)
            elif mode == "areawidth":
                new = areas.restyle(page, got, arg)
            else:
                new = areas.place(page, got, old if mode == "objlayer" else arg, arg if mode == "objlayer" else None)
        except Exception as ex:
            err = ex
        finally:
            QApplication.restoreOverrideCursor()
        del page
        if err is not None:
            self._rollback()
            return self.log(TAG_ERR, f"แก้{name}ไม่สำเร็จ หน้า {index + 1} — หน้านี้กลับเป็นเหมือนเดิม: {err}")
        if got.what == "area" and mode in ("objdelete", "objmove"):       # ป้าย [ตรวจ] และกรอบที่ลากขนาดไว้ ไปกับข้อความ
            self._area_marks(index, old, None if new is None else new.rect)
        mm = lambda x: x * 25.4 / 72
        if mode == "objdelete":
            msg = f"ลบ{name} หน้า {index + 1}: {area_text(got)}"
        elif mode == "areawidth":
            msg = f"ความหนาเส้นของ{name} หน้า {index + 1} → {arg:g} pt"
        elif mode == "objlayer":
            msg = f"จัดชั้น{name} หน้า {index + 1}: {'ไว้หน้าสุด' if arg else 'ไว้หลังข้อความ'}"
        elif max(abs(new.rect.width - old.width), abs(new.rect.height - old.height)) > 0.05:
            r = new.rect * self.doc[index].rotation_matrix
            msg = f"ปรับขนาด{name} หน้า {index + 1} → {mm(r.width):.0f}×{mm(r.height):.0f} มม."
        else:
            t = self.doc[index].rotation_matrix; d = pymupdf.Point(new.rect.tl) * t - pymupdf.Point(old.tl) * t
            msg = f"ย้าย{name} หน้า {index + 1} ({mm(d.x):+.1f}, {mm(d.y):+.1f} มม.)"
        self._changed(msg, rebuild=False, pages=[index])
        v.select_area(index if new else None, new)
        if new:
            v._sheets[index] = new.sheet
        self.state_label.setText(tr(f"แก้ไขแล้ว — ยังไม่ได้บันทึก: {msg}"))
        if mode == "objlayer" and not arg and new.layer != "back":
            self.log(TAG_INFO, "ตรงนี้ไม่มีข้อความทับอยู่ จึงยังเห็นเหมือนเดิม", show=True)

    def _area_marks(self, index, old, new):
        """สิ่งที่โปรแกรมจำไว้คู่กับข้อความในพื้นที่: ตามไป / หายไปด้วย."""
        v = self.viewer; m = areas.fit(old, new) if new is not None else None      # torect() ล้มเมื่อพื้นที่มีแต่เส้นนอนเส้นเดียว (สูง 0)
        mid = lambda r: old.contains((pymupdf.Rect(r).tl + pymupdf.Rect(r).br) / 2)
        rv = v.ocr_review.get(index)
        if rv:
            left = [q for q in rv if not mid(q)] + ([q * m for q in rv if mid(q)] if m is not None else [])
            v.ocr_review[index] = left
            if not left:
                del v.ocr_review[index]
        kept = v.boxes.get(index)
        if kept:
            inside = lambda k: any(old.contains(pymupdf.Point(x, y)) for x, y, _t in k.rows)
            same = m is not None and abs(new.width - old.width) < 0.05 and abs(new.height - old.height) < 0.05
            v.boxes[index] = [k.carried(new.x0 - old.x0, new.y0 - old.y0) if inside(k) else k for k in kept if same or not inside(k)]

    def _area_copy(self, index, got):
        """Ctrl+C: ข้อความในพื้นที่ (ไม่มีข้อความ = คัดลอกเป็นรูป)."""
        v = self.viewer
        text = sel_text(v.ptext(index), areas.letters(got, v.ptext(index))) if got.count.get("text") else ""
        self._sel_action("copy", index, {"rects": [], "text": text, "area": got.rect})

    def _area_sync(self) -> bool:
        """แผงขวาของพื้นที่/กล่อง/เส้นที่เลือก."""
        v = self.viewer
        if self.mode != "edittext" or not self.cur or not v.sel_area or v.inline_active():
            return False
        i, got = v.sel_area
        if getattr(self, "area_panel", None) is None:
            p = self.area_panel = AreaPanel()
            p.geometry_changed.connect(self._area_geometry)
            p.width_changed.connect(lambda w: self._area_do("areawidth", w))
            p.layer.connect(lambda front: self._area_do("objlayer", front))
            p.inside_clicked.connect(lambda: self._area_do("areainside", None))
            p.delete_clicked.connect(lambda: self._area_do("objdelete", None))
        self.area_panel.set_area(i, got, (got.rect * self.doc[i].rotation_matrix).normalize(), area_name(got), area_text(got))
        self._set_inspector(self.area_panel)
        return True

    def _area_do(self, mode, arg):
        if self.viewer.sel_area:
            i, got = self.viewer.sel_area
            self._area_action(mode, i, got, arg)

    def _area_geometry(self, x, y, w, h):
        if not self.viewer.sel_area:
            return
        i, got = self.viewer.sel_area
        seen = (got.rect * self.doc[i].rotation_matrix).normalize()
        w, h = (w if seen.width >= 1 else seen.width), (h if seen.height >= 1 else seen.height)      # ด้านที่แบน: ช่องกรอกปัดเป็น 0.1 มม. ใช้ขนาดจริง
        dst = (pymupdf.Rect(x, y, x + w, y + h) * self.doc[i].derotation_matrix).normalize()      # ช่องกรอกเป็นพิกัดที่ตาเห็น
        if max(abs(a - b) for a, b in zip(dst, got.rect)) >= 0.2:
            self._area_action("objmove", i, got, dst)

    def _para_move(self, index, para, dx, dy):
        """ลากขอบกรอบข้อความ = ย้ายไปที่ใหม่ ที่เดิมเป็นพื้นว่าง."""
        from core.textmove import move_paragraph
        self._snapshot()
        try:
            kind = move_paragraph(self.doc, para, dx, dy)
        except Exception as ex:
            self._rollback()
            return self.log(TAG_ERR, f"ย้ายข้อความไม่สำเร็จ หน้า {index + 1}: {ex}")
        mm = lambda v: v * 25.4 / 72
        self.viewer.hover = None
        if para.kept:                        # กรอบที่ลากขนาดไว้ ตามข้อความไป
            self.viewer.boxes[index] = [k.carried(dx, dy) if k is para.kept else k for k in self.viewer.boxes.get(index, [])]
        self.viewer.clear_review(index, para.bbox)
        self._changed(f"ย้าย{kind} หน้า {index + 1}: \"{para.text[:30]}\" ({mm(dx):+.0f}, {mm(dy):+.0f} มม.)",
                      rebuild=False, pages=[index])
        self._keep_picked(index, para.bbox + (dx, dy, dx, dy))

    def _keep_picked(self, index, rect):
        """ย้าย/วางข้อความแล้ว: กล่องนั้นยังถูกเลือกอยู่ ลากต่อ คัดลอก หรือกด Delete ได้เลย."""
        far = lambda p: max(abs(a - b) for a, b in zip(p.bbox, rect))
        pa = min(self.viewer.paras_on(index), key=far, default=None)
        pa = pa if pa is not None and far(pa) < 4 else None      # ไปรวมกับย่อหน้าอื่นแล้ว: ไม่เลือกให้
        self.viewer.select_para(index if pa else None, pa)
        return pa

    def _para_size(self, index, para, ed, opts):
        """ลากลูกศรกึ่งกลางขอบกรอบแล้วปล่อย: ข้อความตัดบรรทัดใหม่ตามกรอบ (Ctrl+Z คืนได้)."""
        v = self.viewer
        if not any(p is para or tuple(p.bbox) == tuple(para.bbox) and p.text == para.text for p in v.paras_on(index)):
            v.rerender([index])
            return self.state_label.setText(tr("[ยังไม่ได้ปรับกรอบ] หน้านี้เปลี่ยนไประหว่างลาก — ลองลากใหม่อีกครั้ง"))
        self._snapshot()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            r = ed.commit(para.text, opts)
            err = r.message
        except Exception as ex:
            r, err = None, str(ex)
        finally:
            QApplication.restoreOverrideCursor()
        if r is None or not r.ok:
            self._rollback()
            return self.log(TAG_ERR, f"ปรับขนาดกรอบไม่สำเร็จ หน้า {index + 1}: {err}")
        self._box_placed(self.cur, index, para, para.text, opts, r)
        self._placed_notes(para, r)

    def _box_placed(self, st, index, para, text, opts, r):
        """กรอบใหม่ลงหน้าแล้ว: จำกรอบ บอกผล แล้วเลือกกล่องค้างไว้ (ลากต่อ/กด Delete ได้เลย)."""
        v, mm = st.viewer, 25.4 / 72
        v.hover = v.edge_hover = None
        new = v.keep_box(index, para, text, opts, r)
        t = text.replace("\n", " ")
        f = opts.box
        what = f"ปรับกรอบข้อความ หน้า {index + 1}: \"{t[:30]}{'…' if len(t) > 30 else ''}\" กว้าง {(f[2] - f[0]) * mm:.0f} มม. ({r.message})"
        if r.still:                          # ลากแค่กรอบ: ไฟล์ไม่เปลี่ยน จึงไม่ถามให้บันทึก แต่ Ctrl+Z ต้องคืนกรอบเดิม ไม่ใช่ย้อนงานก่อนหน้า
            st.history[-1]["msg"] = what
            self.log(TAG_OK, what)
            self.state_label.setText(tr("[กรอบใหม่] ข้อความในไฟล์ยังไม่เปลี่ยน — คลิกในกรอบแล้วพิมพ์เพิ่มได้ • Ctrl+Z = กรอบเดิม"))
            v.rerender([index]); self._refresh_history(); self._update_ui()
        else:
            v.clear_review(index, para.bbox)
            self._changed(what, rebuild=False, pages=[index], st=st)
        pa = next((p for p in v.paras_on(index) if new and p.kept is new), None)
        v.select_para(index if pa else None, pa)

    def _placed_notes(self, para, r):
        """ผลที่ผู้ใช้ต้องรู้หลังวางข้อความ: ฟอนต์ถูกแทน / ล้นกระดาษ / ทับของอื่น."""
        if r.font_kind in ("fallback", "substitute"):
            self.log(TAG_WARN, f"ฟอนต์ถูกแทนที่: ไม่พบฟอนต์ {shown_font(para.first.font)} ในเครื่อง — ใช้ {r.font_label} "
                     "(ติดตั้งฟอนต์นั้นใน Windows หรือเลือกฟอนต์เองในแถบแก้ข้อความ)")
            self.state_label.setText(tr(f"[เตือน] ฟอนต์ถูกแทนที่ด้วย {r.font_label}"))
        elif r.font_kind == "mixed":
            self.log(TAG_INFO, f"ฟอนต์: {r.font_label} (ฟอนต์เดิมไม่มีอักษรไทย)")
        elif r.font_kind == "part":
            self.log(TAG_INFO, f"ฟอนต์: {r.font_label} (ฟอนต์เดิมไม่มีตัวนี้)")
        else:
            self.log(TAG_OK, f"ฟอนต์: {r.font_label}", show=False)
        if r.off_page:
            self.log(TAG_WARN, f"ข้อความล้นขอบกระดาษ {r.off_page * 25.4 / 72:.0f} มม. — กด Ctrl+Z แล้วตัดข้อความให้สั้นลง")
            self.state_label.setText(tr("[เตือน] ข้อความล้นขอบกระดาษ"))
        elif r.overlap:
            self.log(TAG_WARN, "ข้อความทับเนื้อหาด้านล่าง — กด Ctrl+Z แล้วเลือก 'ดันเนื้อหาด้านล่างลง' หรือ 'ย่อให้พอดี'")
            self.state_label.setText(tr("[เตือน] ข้อความทับเนื้อหาด้านล่าง"))
        elif r.beside:
            self.log(TAG_WARN, "ข้อความทับข้อความด้านข้าง — กด Ctrl+Z หรือลากขอบกรอบให้แคบลง")
            self.state_label.setText(tr("[เตือน] ข้อความทับข้อความด้านข้าง — กด Ctrl+Z หรือลากขอบกรอบให้แคบลง"))

    def _para_delete(self, index, para):
        """โหมดแก้ไข: ชี้ขอบกรอบ (สี่แฉก) หรือคลิกเลือกกล่อง แล้วกด Delete = ลบทั้งกล่อง (Ctrl+Z คืนได้)."""
        from core.textmove import delete_paragraph
        self._snapshot()
        try:
            kind = delete_paragraph(self.doc, para)
        except Exception as ex:
            self._rollback()
            return self.log(TAG_ERR, f"ลบข้อความไม่สำเร็จ หน้า {index + 1}: {ex}")
        v = self.viewer
        v.hover = None
        v.select_para(None)
        v.edge_hover = None
        v.boxes[index] = [k for k in v.boxes.get(index, []) if k is not para.kept]
        v.clear_review(index, para.bbox)
        t = para.text.replace("\n", " ")
        self._changed(f"ลบ{kind} หน้า {index + 1}: \"{t[:30]}{'…' if len(t) > 30 else ''}\" (Ctrl+Z = คืน)",
                      rebuild=False, pages=[index])

    def _scan_to_text(self, index, objs):
        """OCR รูป -> ตรวจทาน -> แทนด้วยข้อความจริงที่แก้ได้."""
        from core import scan2text
        from core.scandialog import ScanTextDialog
        from core.ocr import remove_ocr_text
        if not self.tess_exe or not self.tessdata:
            QMessageBox.warning(self, APP_NAME, tr("ต้องมี Tesseract และโมเดลภาษาไทยจึงจะแปลงตัวอักษรในรูปได้"))
            return
        import time
        from PySide6.QtCore import QEventLoop
        st = self.cur; page, step0 = st.doc[index], st.step      # ผลต้องลงไฟล์นี้ แม้ระหว่างอ่าน/ตรวจทานแท็บที่เห็นจะเปลี่ยน
        jobs = []
        for ob in objs:
            try:
                jobs.append((scan2text.render_pix(page, ob), ob))
            except Exception as ex:
                self.log(TAG_WARN, f"อ่านรูปไม่สำเร็จ: {ex}")
        if not jobs:
            return
        n = len(jobs)
        mps = [pix.width * pix.height / 1e6 for pix, _ in jobs]
        wk = ObjOcrWorker(jobs, self.tess_exe, self.tessdata, st.language)
        prog = {"k": 0, "t": time.monotonic(), "t00": time.monotonic(), "res": None}
        loop = QEventLoop()

        def cancel():
            wk.cancel = True
            self.busy.cancel_btn.setEnabled(False)
            self.busy.detail.setText(tr("กำลังยกเลิก… (รอรูปที่อ่านอยู่ให้เสร็จก่อน)"))

        def step(k):
            if k:
                OcrEta.learn(mps[k - 1], time.monotonic() - prog["t"])
            prog["k"], prog["t"] = k, time.monotonic()

        def tick():
            k = prog["k"]
            f = OcrEta.frac(time.monotonic() - prog["t"], OcrEta.expect(mps[k]))
            if not wk.cancel:
                self.busy.set_progress((k + f) / n * 100,
                                       tr(f"รูปที่ {k + 1}/{n} หน้า {index + 1} • {time.monotonic() - prog['t00']:.0f} วินาที"),
                                       estimated=True)

        def done(out, errs):
            prog["res"] = (out, errs)
            loop.quit()
        wk.step.connect(step); wk.done.connect(done)
        self._busy_start(tr("อ่าน OCR"), tr(f"รูปที่ 1/{n} หน้า {index + 1}"), modal=True, cancel=cancel)
        self._busy_fn = tick
        _run(wk)
        if prog["res"] is None:
            loop.exec()
        wk.wait(5000)
        self._busy_stop()
        items, errs = prog["res"]
        for ex in errs:
            self.log(TAG_WARN, f"อ่านรูปไม่สำเร็จ: {ex}")
        if wk.cancel:
            self.state_label.setText(tr("[ยกเลิก] หยุดแปลงตัวอักษรในรูป"))
            return
        if not items:
            self.state_label.setText(tr("ไม่พบตัวอักษรในรูป"))
            QMessageBox.information(self, APP_NAME, tr("ไม่พบตัวอักษรในรูป"))
            return
        dlg = ScanTextDialog(self, items)
        if self._ask(dlg) != QDialog.Accepted:
            return
        texts, (fr, fb), bold = dlg.result_values()
        if st not in self._states() or st.step != step0:       # เลขหน้าและรูปที่จำไว้ใช้ไม่ได้แล้ว
            self.state_label.setText(tr("[ไม่ได้แปลง] ไฟล์ถูกแก้ระหว่างที่อ่าน — กดแปลงตัวอักษรในรูปอีกครั้ง"))
            return
        self._snapshot(st)
        n = 0
        try:
            remove_ocr_text(st.doc[index], [ot.obj.rect for ot in items])   # OCR อัตโนมัติวางไว้แล้ว: ไม่ให้ซ้อน
            for ot, tx in zip(items, texts):
                page, c = scan2text.apply(st.doc[index], ot, tx, fr, fb, bold)
                n += c
        except Exception as ex:
            self._rollback(st)
            self.log(TAG_ERR, f"แปลงเป็นข้อความไม่สำเร็จ: {ex}")
            QMessageBox.warning(self, APP_NAME, tr(tr("แปลงเป็นข้อความไม่สำเร็จ — ไฟล์กลับเป็นเหมือนเดิม") + f"\n{ex}")); return
        st.viewer.select_obj(None)
        self._changed(f"แปลงตัวอักษรในรูปเป็นข้อความ {n} บรรทัด หน้า {index + 1} — คลิกย่อหน้าเพื่อแก้ได้เลย",
                      rebuild=False, pages=[index], st=st)
        self.log(TAG_WARN, "ตรวจทานตัวเลขและวรรณยุกต์อีกครั้ง — ข้อความมาจาก OCR", show=False)

    def _obj_export(self, mode, index, obj):
        page = self.doc[index]
        move = lambda r: (pymupdf.Rect(r) * page.rotation_matrix).normalize()
        try:                               # หน้าที่หมุนไว้: รูปออกมาตรงตามที่ตาเห็น
            pix = render_object(seen(page), replace(obj, rect=move(obj.rect), parts=[move(r) for r in obj.parts]), 300, whole=True)
        except Exception as ex:
            return self.log(TAG_ERR, f"อ่านรูปไม่สำเร็จ: {ex}")
        if mode == "objsave":
            f = dialogs.pick_save(self, "บันทึกรูป", str(Path.home() / "image.png"), "รูป PNG (*.png)")
            if f and self._exported(f, lambda: safefile.put(f, pix.tobytes("png"))):
                self.log(TAG_OK, f"บันทึกรูปแล้ว: {f}")
            return
        fmt = QImage.Format_RGBA8888 if pix.alpha else QImage.Format_RGB888
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, fmt).copy()
        img.setDotsPerMeterX(round(300 / 0.0254)); img.setDotsPerMeterY(round(300 / 0.0254))
        QApplication.clipboard().setImage(img)
        self.log(TAG_OK, f"คัดลอกรูปแล้ว ({pix.width / 300 * 25.4:.0f}×{pix.height / 300 * 25.4:.0f} มม.)")

    # ---------------------------------------------------------------- แทรก/วางรูป
    def _target_point(self):
        """หน้า + จุดที่จะวางรูป: ตรงเมาส์ถ้าชี้อยู่บนหน้า ไม่งั้นกลางจอของหน้าปัจจุบัน."""
        v = self.viewer
        w = QApplication.widgetAt(QCursor.pos())
        while w is not None and w not in v.pages:
            w = w.parentWidget()
        if w is not None:
            return w.index, w.to_pdf(w.mapFromGlobal(QCursor.pos())), True
        i = v.current
        pw = v.pages[i]
        vp = v.viewport()
        c = pw.mapFrom(vp, vp.rect().center())
        c = QPoint(min(max(c.x(), 0), pw.width()), min(max(c.y(), 0), pw.height()))
        return i, pw.to_pdf(c), True

    def _place_images(self, index, pt, what: str, items: list) -> None:
        """วาง/แทรกรูปในขั้นเดียว. items = [(ชื่อ, อ่านไบต์, dpi หรือ None)]. กึ่งกลางที่จุด pt ขนาดตามความละเอียดของรูป
        (ไม่เกิน 80% ของหน้า). รูปที่เปิดไม่ได้ข้ามและบอก; เปิดไม่ได้เลยสักรูป = ไม่แตะหน้า."""
        good = []
        for name, read, dpi in items[:IMAGES_MAX]:
            try:
                data, turn, iw, ih, res = photo(read())
                good.append((data, turn, iw, ih, dpi or (res if res >= 50 else 96)))
            except Exception as ex:
                self.log(TAG_ERR, f"เปิดรูปไม่ได้ ({name}): {ex}")
        if not good:
            return

        def put():
            at, out = pt * self._upright(index), []
            pr = self.doc[index].rect
            for k, (data, turn, iw, ih, dpi) in enumerate(good):
                w, h = iw * 72 / dpi, ih * 72 / dpi
                s = min(1, pr.width * 0.8 / w, pr.height * 0.8 / h)
                w, h = w * s, h * s
                x0 = min(max(at.x + k * 18 - w / 2, 0), pr.width - w); y0 = min(max(at.y + k * 18 - h / 2, 0), pr.height - h)
                out.append(pymupdf.Rect(x0, y0, x0 + w, y0 + h))
                paste_image(self.doc[index], data, out[-1], turn)
            return out
        ok, rects = self._attempt(what, put, self.doc.page_count)
        if ok:
            self._show_placed(index, rects, what, bad=min(len(items), IMAGES_MAX) - len(good))
            if len(items) > IMAGES_MAX:
                self.log(TAG_WARN, f"ใส่ได้ครั้งละ {IMAGES_MAX} รูป — ยังไม่ได้ใส่อีก {len(items) - IMAGES_MAX} รูป")

    def _show_placed(self, index, rects, what, bad=0):
        """หลังวางรูป: เข้าโหมดแก้ไข (จับลาก/ย่อ-ขยายได้ทันที) + เลือกรูปล่าสุด + แผงขวาแสดงขนาด/ความละเอียด."""
        mm = 25.4 / 72
        r = rects[-1]
        self._changed(f"{what} หน้า {index + 1}: {r.width * mm:.0f}×{r.height * mm:.0f} มม."
                      + (f" ({len(rects)} รูป)" if len(rects) > 1 else ""), rebuild=False, pages=[index])
        if self.mode != "edittext":
            self._quiet_ocr = True   # วางรูปบนหน้าสแกน: ไม่ต้อง OCR อัตโนมัติทันที
            self.set_mode("edittext")
            QTimer.singleShot(800, lambda: setattr(self, "_quiet_ocr", False))
        self.viewer.goto(index)
        self.viewer.select_obj(index, r)
        self.state_label.setText((tr(f"[เตือน] เปิดไม่ได้ {bad} รูป") + " • " if bad else "")
                                 + tr("[วางแล้ว] ลากรูป = ย้าย • ลากมุม = ย่อ-ขยาย • ปรับตำแหน่ง/ขนาด/ความละเอียดได้ที่แผงขวา"))

    def paste_image_clipboard(self, index=None, pt=None):
        """Ctrl+V: กล่องข้อความที่คัดลอกไว้ (Ctrl+C) หรือรูป — รูปที่คัดลอกจากโปรแกรมอื่น / ไฟล์รูปใน File Explorer."""
        if not self.cur:
            return
        md = QApplication.clipboard().mimeData()
        if index is None and md is not None and md.hasFormat(PAGES_MIME):
            return self.paste_pages()
        if md is not None and md.hasFormat(TB_MIME):
            return self.paste_textbox(bytes(md.data(TB_MIME)), index, pt)
        if md is not None and (self.viewer.text_waiting(md) or md.hasText() and not md.hasUrls() and self._over_blank(index, pt)):
            try:
                d = json.loads(bytes(md.data(fillin.MIME)).decode("utf-8")) if md.hasFormat(fillin.MIME) else {"text": md.text()}
                return self._paste_text(d, index, pt)
            except (ValueError, KeyError, TypeError) as ex:
                return self.state_label.setText(tr(f"[วางไม่ได้] ข้อมูลในคลิปบอร์ดเสีย: {ex}"))
        exts = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff", ".webp", ".jfif"}
        files = [Path(u.toLocalFile()) for u in (md.urls() if md and md.hasUrls() else []) if u.isLocalFile()]
        files = [f for f in files if f.suffix.lower() in exts and f.is_file()]
        img = QApplication.clipboard().image() if not files else None
        if not files and (img is None or img.isNull()):
            if md and md.hasUrls():
                return self.state_label.setText(tr("[วางไม่ได้] ไฟล์ที่คัดลอกไว้ไม่ใช่รูป (รองรับ PNG, JPG, BMP, GIF, TIFF)"))
            return self.state_label.setText(tr("[วางไม่ได้] คลิปบอร์ดไม่มีรูป — คัดลอกรูปก่อน (ข้อความ: ใช้ 'เพิ่มข้อความ' แล้ววาง)"))
        if index is None:
            index, pt, _ = self._target_point()
        if files:
            return self._place_images(index, pt, "วางรูป", [(f.name, f.read_bytes, None) for f in files])
        from PySide6.QtCore import QBuffer, QIODevice
        buf = QBuffer(); buf.open(QIODevice.WriteOnly)
        img.save(buf, "PNG")
        dpi = img.dotsPerMeterX() * 0.0254
        self._place_images(index, pt, "วางรูป", [("รูป", lambda: bytes(buf.data()), dpi if dpi >= 50 else 96)])

    def _para_copy(self, index, pa):
        """Ctrl+C / คลิกขวาบนกล่องข้อความในหน้า: ข้อความล้วน (วางใน Word ฯลฯ) + รูปแบบ (วางบนหน้าด้วย Ctrl+V)."""
        if pa is None:
            return self.state_label.setText(tr("[ยังไม่ได้คัดลอก] ชี้หรือเลือกข้อความก่อน แล้วกด Ctrl+C"))
        md = QMimeData(); md.setText(clip_text(pa.text))
        if isinstance(pa, Paragraph):            # หน้าที่หมุนไว้: คัดลอกได้แต่ข้อความ
            md.setData(fillin.MIME, fillin.packed(pa, self.at_style, (f"{os.getpid()}:{id(self.doc)}", index)))
        QApplication.clipboard().setMimeData(md)
        one = pa.text.replace("\n", " / ").strip()
        self.log(TAG_OK, f"คัดลอกข้อความแล้ว ({len(pa.text)} ตัวอักษร)", show=False)
        self.state_label.setText(tr(f"[คัดลอกแล้ว] \"{one[:40]}{'…' if len(one) > 40 else ''}\" — Ctrl+V = วางบนหน้าตรงเมาส์ (วางใน Word/Excel ได้ด้วย)"))

    def _over_blank(self, index, pt) -> bool:
        """เมาส์อยู่บนช่องว่างของแบบฟอร์มที่ยังไม่ได้พิมพ์ (Excel ส่งมาทั้งรูปและข้อความ: ตรงนี้ต้องการข้อความ)."""
        if index is None:
            index, pt, _ = self._target_point()
        b = self.viewer.hole_at(index, pt) if pt is not None else None
        return b is not None and b.value is None

    def _paste_text(self, d: dict, index=None, pt=None):
        """วางข้อความลงเนื้อหน้า (เหมือน 'เพิ่มข้อความ') ตรงเมาส์; บนช่องว่างของแบบฟอร์ม = ลงช่องนั้น."""
        text = clip_text(d["text"]).replace("\r\n", "\n").replace("\r", "\n").rstrip()
        st = TB.TBStyle.from_json(d["style"]) if d.get("style") else self.at_style
        if index is None:
            index, pt, _ = self._target_point()
        v = self.viewer
        v.finish_inline()
        b = v.hole_at(index, pt) if pt is not None else None
        if b is not None and b.shape and (len(b.mates) > 1 or cells.fits(b, st, text)):              # ช่อง □ ○: กระจายลงทีละช่อง
            ed = self._fill_open(index, b)
            return ed and (ed.insertPlainText(text), ed.commit())
        if b is not None and not b.shape and b.value is None and "\n" not in text:
            b = self._hole_straight(index, b)
            return b and self._fill_put(self.cur, index, b, text, self.cur.fill_style or fillin.style_like(b.look, self.at_style))
        big = tr("[วางไม่ได้] ข้อความยาวเกิน 1 หน้ากระดาษ — แบ่งวางทีละส่วน")
        if len(text) > 8000:
            return self.state_label.setText(big)
        m = self._begin(index, "วางข้อความ")
        if m is None:
            return
        page = self.doc[index]; pr = page.rect
        src = pymupdf.Rect(d["rect"]) if d.get("page") == index and d.get("doc") == f"{os.getpid()}:{id(self.doc)}" else None
        pt = None if pt is None else pymupdf.Point(pt) * m
        pad, lines = TB.inner(st), text.split("\n")
        wide = d.get("w") or min(max(fillin.width(x, st) for x in lines) + 1, pr.width - 20)
        wrap = bool(d.get("w")) or any(fillin.width(x, st) > wide for x in lines)
        tall = TB.fit_height(text, wide + 2 * pad, st) if wrap else len(lines) * st.size * TB.LINE_H + 2 * pad
        if tall > pr.height - 4:
            del page
            self._rollback()
            return self.state_label.setText(big)
        base = pad + TB.first_baseline(st)
        if pt is None or src is not None and src.contains(pt):       # ชี้อยู่บนต้นฉบับ: วางใต้ต้นฉบับ
            x, y = (src.x0 - pad, src.y1 + st.size * 1.7 - base) if src is not None else (36, 36)
        else:
            x, y = pt.x - pad, pt.y - st.size * TB.LINE_H / 2 - pad
        # วางซ้ำที่เดิม: ลงมาอยู่ใต้อันก่อน ไม่ซ้อนสนิทจนนึกว่าไม่ได้วาง (ห่าง 2 เท่าของขนาด = ไม่กลายเป็นย่อหน้าเดียวกัน)
        for q in sorted((q for q in v.paras_on(index) if q.text.strip() == text.strip()), key=lambda q: q.first.origin.y):
            if abs(q.first.origin.x - x - pad) < 4 and abs(q.first.origin.y - y - base) < 4:
                y = q.lines[-1].origin.y + st.size * 2 - base
        x = max(pr.x0 + 2, min(x, pr.x1 - 2 - wide - 2 * pad)); y = max(pr.y0 + 2, min(y, pr.y1 - 2 - tall))
        try:
            TB.add_page_text(page, pymupdf.Rect(x, y, x + wide + 2 * pad, y + tall), text, st, wrap=wrap)
        except Exception as ex:
            self._rollback()
            return self._typed_lost("วางข้อความ", ex, text)
        del page
        one = text.replace("\n", " / ")
        self._changed(f"วางข้อความ หน้า {index + 1}: \"{one[:40]}{'…' if len(one) > 40 else ''}\" ({st.font_name} {st.size:g} pt)", rebuild=False, pages=[index])
        if self.mode != "edittext":
            self._quiet_ocr = True               # เหมือนวางรูป: ไม่ต้อง OCR อัตโนมัติทันที
            self.set_mode("edittext")
            QTimer.singleShot(800, lambda: setattr(self, "_quiet_ocr", False))
        pa = v.text_at(index, pymupdf.Point(x + pad + 2, y + pad + TB.first_baseline(st) - st.size * 0.3))
        v.select_para(index if pa else None, pa)
        self.state_label.setText(tr("[วางแล้ว] ลากขอบกรอบ = ย้าย • คลิกข้างใน = แก้ข้อความ • Delete = ลบ"))

    # ---------------------------------------------------------------- พิมพ์ลงช่องว่างของแบบฟอร์ม (จุดไข่ปลา ....)
    def _fill_blank(self, index, pt):
        b = self.viewer.hole_at(index, pt)
        if b is None:                            # หน้าเพิ่งถูกปรับ/แก้: ไม่มีช่องตรงนี้แล้ว
            return self._on_page_action("edittext", index, pymupdf.Rect(pt, pt))
        if b.shape:
            mark = cells.mark_in(b, self.viewer.annots_on(index))
            if mark is not None:
                return self.viewer.select_ann(index, mark.xref)
        elif b.value is not None:
            return self._start_inline(index, b.value)
        self._fill_open(index, b)

    def _fill_open(self, index, b):
        viewer, tab = self.viewer, self.cur
        viewer.finish_inline()
        b = self._hole_straight(index, b)
        if b is None:
            return None
        viewer.hole = viewer.hover = None
        if b.shape:
            ed = self._cell_editor(tab, index, b)
        else:
            ed = FillEditor(viewer.pages[index], b, tab.fill_style or fillin.style_like(b.look, self.at_style))
        viewer.inline = ed
        ed.style_key.connect(lambda e: self.tb_panel.style_row.key(e))
        ed.done.connect(lambda t: self._fill_done(tab, index, ed, t))
        ed.cancelled.connect(lambda: self._fill_done(tab, index, ed, None))
        ed.adapted.connect(self._tb_sync)
        c = ed.pw.disp_rect(b.rect).center()
        viewer.ensureVisible(round(ed.pw.x() + c.x()), round(ed.pw.y() + c.y()), 60, 80)
        ed.pw.update()
        self.state_label.setText(tr(f"[พิมพ์ลงช่อง] '{b.name or tr('ช่องว่าง')}' — Tab = ช่องถัดไป • Enter หรือคลิกที่อื่น = เสร็จ • Esc = ยกเลิก") if not b.shape else
                                 tr(f"[พิมพ์ลงช่อง] '{b.name or tr('ช่องว่าง')}' {len(b.mates)} ช่อง — พิมพ์ต่อกันได้เลย เลื่อนช่องให้เอง • Backspace = ลบถอยหลัง • Tab = ช่องกรอกถัดไป • Enter = เสร็จ" if len(b.mates) > 1 else
                                    f"[พิมพ์ลงช่อง] '{b.name or tr('ช่องว่าง')}' — Space = เครื่องหมายถูก • คลิกขวา = กากบาท • Tab = ช่องถัดไป • Enter = เสร็จ • Esc = ยกเลิก"))
        self._tb_sync()
        return ed

    def _cell_editor(self, tab, index, b):
        """กล่องพิมพ์ของช่อง □ ○: ช่องที่พิมพ์ไว้แล้วใช้รูปแบบเดิมของมัน."""
        looks = [s for q in b.mates for ln in q.on for s in ln.styles if s]
        if looks:
            st, size = fillin.style_like(looks[0], self.at_style, whole=True), max(s[3] for s in looks)
        else:
            st, size = tab.cell_style or (fillin.style_like(b.look, self.at_style), None)
        ed = CellEditor(self.viewer.pages[index], b, st, size)
        ed.note.connect(self.state_label.setText)

        def mark(what):
            q = ed.row[min(ed.at, len(ed.row) - 1)]
            c = (q.rect.tl + q.rect.br) / 2
            ed.commit()
            if tab is self.cur:
                self._draw_click(index, what, c)
        ed.mark.connect(mark)
        return ed

    def _hole_straight(self, index, b):
        """ช่องว่างบนหน้าที่หมุนไว้: ปรับหน้าให้ตรงก่อน แล้วคืนช่องเดิมในพิกัดใหม่ (None = ปรับไม่ได้ บอกผู้ใช้แล้ว)."""
        if not self.doc[index].rotation:
            return b
        c = pymupdf.Point((b.rect.x0 + b.rect.x1) / 2, (b.rect.y0 + b.rect.y1) / 2)
        r = self._straight("fillblank", index, pymupdf.Rect(c, c))
        return None if r is None else fillin.at(self.viewer.holes_on(index), r.x0, r.y0)

    def _fill_done(self, tab, index, ed, text):
        QTimer.singleShot(0, self._tb_sync)
        if tab is None or tab.doc is None:
            return
        if text is None:
            tab.viewer.rerender([index])
            self.state_label.setText(tr("ไม่ได้แก้ช่องนี้" if isinstance(ed, CellEditor) and ed.original else "ไม่ได้พิมพ์ลงช่อง (ว่าง)"))
        elif not (self._cells_put(tab, index, ed) if isinstance(ed, CellEditor) else self._fill_put(tab, index, ed.blank, text, ed.want)):
            return
        if ed.step and tab is self.cur:
            self._fill_next(index, ed.blank, ed.step)

    def _fill_put(self, tab, index, b, text, want) -> bool:
        """ลงข้อความในช่องว่าง (ตำแหน่ง/ขนาดเดียวกับที่เห็นตอนพิมพ์)."""
        text = text.strip()
        want = FF.with_glyphs(want, text)
        st, r, over = fillin.seat(b, want, text)
        self._snapshot(tab)
        try:
            TB.add_page_text(tab.doc[index], r, text, st, wrap=False)
        except Exception as ex:
            self._rollback(tab)
            self._typed_lost("พิมพ์ลงช่องว่าง", ex, text)
            return False
        self._changed(f"พิมพ์ลงช่อง '{b.name or tr('ช่องว่าง')}' หน้า {index + 1}: \"{text[:40]}{'…' if len(text) > 40 else ''}\" ({st.font_name} {st.size:g} pt)",
                      rebuild=False, pages=[index], st=tab)
        if over:
            self.log(TAG_WARN, f"ช่อง '{b.name or tr('ช่องว่าง')}': ข้อความยาวเกินช่องแม้ย่อตัวอักษรแล้ว — ทับข้อความถัดไป")
            self.state_label.setText(tr("[ยาวเกินช่อง] ย่อตัวอักษรแล้วยังทับข้อความถัดไป — คลิกที่ข้อความแล้วตัดให้สั้นลง"))
        elif st.size < want.size - 0.01:
            self.state_label.setText(tr(f"[ย่อให้พอดีช่อง] ตัวอักษร {want.size:g} → {st.size:g} pt"))
        return True

    def _cells_put(self, tab, index, ed) -> bool:
        """ลงตัวอักษรทีละช่อง (ตำแหน่ง/ขนาดเดียวกับที่เห็นตอนพิมพ์) เป็นการแก้ครั้งเดียว."""
        b, said = ed.row[0], list(ed.slots)
        self._snapshot(tab)
        try:
            cells.write(tab.doc[index], ed.row, said, ed.want, ed.size)
        except Exception as ex:
            self._rollback(tab)
            self._typed_lost("พิมพ์ลงช่องว่าง", ex, "".join(said))
            return False
        text, full = "".join(said), sum(map(bool, said))
        name = b.name or tr("ช่องว่าง")
        self._changed(f"พิมพ์ลงช่อง '{name}' หน้า {index + 1}: \"{text[:40]}\"" if text else f"ล้างช่อง '{name}' หน้า {index + 1}", rebuild=False, pages=[index], st=tab)
        if len(said) > 1 and text and full < len(said):
            self.state_label.setText(tr(f"[ลงแล้ว {full} จาก {len(said)} ช่อง] ยังมีช่องว่างเหลือ — คลิกที่แถวเดิมเพื่อพิมพ์ต่อ"))
        if ed.left:
            self.log(TAG_WARN, f"ช่อง '{name}' มี {len(said)} ช่อง: เกินมา {ed.left} ตัว ไม่ได้ลง")
            self.state_label.setText(tr(f"[ลงไม่หมด] มี {len(said)} ช่อง เกินมา {ed.left} ตัว ไม่ได้ลง"))
        return True

    def _fill_next(self, index, b, step):
        """Tab: ช่องว่างถัดไป/ก่อนหน้าที่ยังไม่มีข้อความ (ข้ามหน้าได้). ช่อง □ ที่เรียงเป็นแถว = ช่องเดียว."""
        v, n = self.viewer, self.doc.page_count
        for i in range(index, n if step > 0 else -1, step):
            every = v.holes_on(i)
            if i == index and every:
                edge = (b.mates or [b])[-1 if step > 0 else 0]
                k = min(range(len(every)), key=lambda k: abs(every[k].rect.x0 - edge.rect.x0) + abs(every[k].rect.y0 - edge.rect.y0))
                every = every[k + 1:] if step > 0 else every[:k]
            row = [q for q in every if q.value is None and not q.nth and not any(m.said for m in q.mates)
                   and (not q.shape or cells.mark_in(q, v.annots_on(i)) is None)]
            if row:
                return self._fill_open(i, row[0 if step > 0 else -1])
            if abs(i - index) >= 20:             # ไฟล์ยาวมาก: ไม่ไล่อ่านทั้งไฟล์จนจอค้าง
                break
        self.state_label.setText(tr("[สุดแล้ว] ไม่มีช่องว่างที่ยังไม่ได้พิมพ์ถัดจากนี้" if step > 0 else "[สุดแล้ว] ไม่มีช่องว่างที่ยังไม่ได้พิมพ์ก่อนหน้านี้"))

    def copy_annot(self, index, it):
        """Ctrl+C บนกล่องข้อความ: เก็บข้อความ + รูปแบบ + ขนาด (วางซ้ำได้ทุกไฟล์/ทุกหน้าต่าง) และข้อความล้วน (วางในโปรแกรมอื่น)."""
        from PySide6.QtCore import QMimeData
        doc = self.doc
        a = next((x for x in doc[index].annots() or [] if x.xref == it.xref), None)
        text = (a.info.get("content", "") if a is not None else "") or it.content or ""
        md = QMimeData(); md.setText(text)
        st = TB.get_style(doc, it.xref) if it.kind == "FreeText" else None
        if st is not None:
            r = pymupdf.Rect(it.box); w, h = TB.reading_size(r, TB.turn_of(doc, it.xref))
            md.setData(TB_MIME, json.dumps({"text": text, "style": st.to_json(), "w": w, "h": h,
                                            "rect": [r.x0, r.y0, r.x1, r.y1], "page": index,
                                            "doc": f"{os.getpid()}:{id(doc)}",
                                            "min_h": TB.get_min_h(doc, it.xref)}, ensure_ascii=False).encode("utf-8"))
        QApplication.clipboard().setMimeData(md)
        one = text.replace("\n", " / ")[:40]
        self.state_label.setText(tr(f"[คัดลอกแล้ว] กล่องข้อความ \"{one}\" — วางด้วย Ctrl+V หรือคลิกขวาที่ว่าง → วาง"
                                 if st is not None else f"[คัดลอกแล้ว] ข้อความคอมเมนต์ {len(text)} ตัวอักษร"))

    def paste_textbox(self, raw: bytes, index=None, pt=None):
        """วางกล่องข้อความที่คัดลอกไว้: ตรงเมาส์/จุดที่คลิกขวา; ถ้าชี้อยู่บนกล่องต้นฉบับ (เพิ่งกด Ctrl+C) = เยื้องลงขวา 12 pt."""
        try:
            d = json.loads(raw.decode("utf-8"))
            st = TB.TBStyle.from_json(d["style"])
        except Exception as ex:
            return self.state_label.setText(tr(f"[วางไม่ได้] ข้อมูลในคลิปบอร์ดเสีย: {ex}"))
        if index is None:
            index, pt, _ = self._target_point()
        w, h = float(d["w"]), float(d["h"])
        same = d.get("doc") == f"{os.getpid()}:{id(self.doc)}" and d.get("page") == index
        m = self._begin(index, "วางกล่องข้อความ")
        if m is None:
            return
        page, src = self.doc[index], pymupdf.Rect(d["rect"])
        src = (src * m).normalize() if same else src
        pt = None if pt is None else pymupdf.Point(pt) * m
        if pt is None or (same and src.contains(pt)):
            x0, y0 = (src.x0 + 12, src.y0 + 12) if same else (36, 36)
        else:
            x0, y0 = pt.x, pt.y
        pr = page.rect
        x0 = min(max(pr.x0 + 2, x0), max(pr.x0 + 2, pr.x1 - w - 2))
        y0 = min(max(pr.y0 + 2, y0), max(pr.y0 + 2, pr.y1 - h - 2))
        try:
            a = TB.add_textbox(page, pymupdf.Rect(x0, y0, x0 + w, y0 + h), d.get("text", ""), st,
                               min_h=float(d.get("min_h") or 0))
        except Exception as ex:
            self._rollback()
            self.log(TAG_ERR, f"วางกล่องข้อความไม่สำเร็จ: {ex}")
            return QMessageBox.critical(self, APP_NAME, tr(tr("วางกล่องข้อความไม่สำเร็จ — ไฟล์กลับเป็นเหมือนเดิม") + f"\n{ex}"))
        x = a.xref
        del a, page
        one = d.get("text", "").replace("\n", " / ")[:40]
        self._changed(f"วางกล่องข้อความ หน้า {index + 1}: \"{one}\"", rebuild=False, pages=[index])
        self.viewer.select_ann(index, x)
        QTimer.singleShot(0, self._tb_sync)

    def insert_image_file(self, index=None, pt=None):
        if not self.cur:
            return
        files = dialogs.pick_files(self, "แทรกรูป", IMAGE_FILTER)
        if not files:
            return
        if index is None:
            index, pt, _ = self._target_point()
        self._place_images(index, pt, "แทรกรูป", [(Path(f).name, Path(f).read_bytes, None) for f in files])

    # ---------------------------------------------------------------- แผงขวา 'รูปภาพ'
    def _img_sync(self) -> bool:
        v = self.viewer
        if self.mode != "edittext" or not self.cur or not v.sel_obj or v.inline_active():
            return False
        i = v.sel_obj[0]
        ob = v.selected_obj(i)
        if ob is None:
            return False
        if getattr(self, "img_panel", None) is None:
            p = self.img_panel = ImagePanel()
            p.geometry_changed.connect(self._img_geometry)
            p.resample.connect(self._img_resample)
            p.layer.connect(lambda front: self._img_do("objlayer", front))
            p.replace_clicked.connect(lambda: self._img_do("objreplace", None))
            p.delete_clicked.connect(lambda: self._img_do("objdelete", None))
            p.insert_clicked.connect(lambda: self.insert_image_file())
        page = self.doc[i]
        self.img_panel.set_image(i, ob.rect, v.layer_of(i, ob), pixel_size(page, ob), effective_dpi(page, ob))
        del page
        self._set_inspector(self.img_panel)
        return True

    def _img_sel(self):
        v = self.viewer
        if not v.sel_obj:
            return None, None
        return v.sel_obj[0], v.selected_obj(v.sel_obj[0])

    def _img_do(self, mode, arg):
        i, ob = self._img_sel()
        if ob is not None:
            self._obj_action(mode, i, ob, arg)

    def _img_geometry(self, x, y, w, h):
        i, ob = self._img_sel()
        if ob is None:
            return
        dst = pymupdf.Rect(x, y, x + w, y + h)
        if max(abs(a - b) for a, b in zip(dst, ob.rect)) < 0.2:
            return
        self._obj_action("objmove", i, ob, dst)

    def _img_resample(self, dpi):
        i, ob = self._img_sel()
        if ob is None:
            return
        page = self.doc[i]
        cur = effective_dpi(page, ob)
        if cur is not None and dpi >= cur * 0.95:
            del page
            return self.state_label.setText(tr(f"[ไม่ได้ลด] รูปนี้ละเอียด ≈ {cur:.0f} dpi อยู่แล้ว — ลดได้อย่างเดียว เลือกค่าที่ต่ำกว่านี้"))
        old = len(self.doc.xref_stream_raw(ob.xref) or b"") if ob.xref else 0
        rect = pymupdf.Rect(ob.rect)
        self._snapshot()
        try:
            pg, n = resample_object(page, ob, dpi)
        except Exception as ex:
            pg, n, err = None, 0, ex
        else:
            err = "หาคำสั่งวาดรูปนี้ในหน้าไม่พบ"
        del page
        ok = pg is not None
        del pg
        if not ok:
            self._rollback()
            return self.log(TAG_ERR, f"ปรับความละเอียดรูปไม่สำเร็จ หน้า {i + 1}: {err}")
        kb = lambda b: f"{b / 1024:.0f} KB"
        self._changed(f"ปรับความละเอียดรูป หน้า {i + 1} เป็น {dpi} dpi"
                      + (f" ({kb(old)} → {kb(n)})" if old else f" ({kb(n)})"), rebuild=False, pages=[i])
        self.viewer.select_obj(i, rect)

    @staticmethod
    def _line_quads(page, rect):
        """คำที่อยู่ในกรอบ รวมเป็นแถบเดียวต่อบรรทัด (ขีดเส้นใต้/ขีดฆ่าต่อเนื่อง ไม่ขาดช่วงระหว่างคำ)."""
        lines, n, m = {}, 0, page.rotation_matrix
        for w in page.get_text("words", flags=FLAGS_WORDS):
            r = pymupdf.Rect(w[:4])
            if r.intersects(rect):
                k = (w[5], w[6]); n += 1
                lines[k] = lines[k] | r if k in lines else r
        # ทิศของแต่ละบรรทัด: ข้อความแนวตั้งต้องได้แถบแนวตั้ง (ไม่งั้นไฮไลต์โป่งออกข้างเป็นก้อนใหญ่)
        dirs = [(pymupdf.Rect(l["bbox"]), pymupdf.Point(l["dir"]) * pymupdf.Matrix(m.a, m.b, m.c, m.d, 0, 0))
                for b in page.get_text("dict", flags=FLAGS_WORDS)["blocks"] for l in b.get("lines", [])] if lines else []
        way = lambda r: next((d for box, d in dirs if (r.tl + r.br) / 2 in box), (1, 0))
        return [reading_quad(r, page, way(r)) for r in lines.values()], n

    @staticmethod
    def _sign(a):
        a.set_info(title=os.environ.get("USERNAME", "PDFThai"))
        a.update()

    def _set_ann_style(self, color=None, width=None):
        if color is not None:
            self.ann_color = color
        if width is not None:
            self.ann_width = width
        if self.cur:
            self.viewer.ann_color, self.viewer.ann_width = self.ann_color, self.ann_width
        self._style_ticks()
        got = self._drawn_selected()
        if got:                                    # เลือกรูปวาดอยู่: เปลี่ยนชิ้นนั้นด้วย
            return self._annot_action("annotlook", got[0], got[1], (color, width if got[1].look.sized else None), None)
        self.state_label.setText(tr(f"[เส้นที่ใช้วาด] สี{self._line_color(self.ann_color)} หนา {self.ann_width:g} pt — ใช้กับชิ้นต่อไป"))
        if self.mode in DRAW_MODES:
            self._tb_sync()

    @staticmethod
    def _line_color(rgb) -> str:
        return next((tr(n) for n, c in ANN_COLORS if rgb is not None and max(abs(a - b) for a, b in zip(c, rgb)) < 0.02), "")

    def _style_ticks(self):
        """ติ๊กในเมนูสี/ความหนาตรงกับค่าที่จะใช้วาดชิ้นต่อไป."""
        for m, on in ((self.color_menu, [c == self.ann_color for _n, c in ANN_COLORS]), (self.width_menu, [w == self.ann_width for _n, w in ANN_WIDTHS])):
            for a, yes in zip(m.actions(), on):
                a.setChecked(yes)

    # ---------------------------------------------------------------- รูปวาด (ลูกศร เส้น กรอบ วงรี ปากกา ถูก กากบาท)
    def _drawn_selected(self):
        """(หน้า, คอมเมนต์) ของรูปวาดที่เลือกอยู่ หรือ None."""
        v = self.viewer
        it = v.selected_ann(v.sel_ann[0]) if self.cur and v.doc is not None and v.sel_ann else None
        return (v.sel_ann[0], it) if it is not None and it.look is not None else None

    def _draw(self, index, what, arg, width=None, over=None):
        """วาดหนึ่งชิ้นแล้วเลือกไว้ให้ปรับต่อได้เลย. over = เครื่องหมายเดิมในช่องที่ถูกแทน."""
        self._snapshot()
        page = self.doc[index]
        if over is not None:
            delete_group(page, over.xref)
        a = draw.add(page, what, arg, self.ann_color, width or self.ann_width)
        self._sign(a); x = a.xref
        del a, page
        self._changed(f"{tr(draw.NAMES[what])} หน้า {index + 1}", rebuild=False, pages=[index])
        self.viewer.select_ann(index, x)

    def _draw_click(self, index, what, pt):
        """คลิกด้วยเครื่องมือวาด (ไม่ได้ลาก): บนช่อง □ ○ = พอดีช่อง, ถูก/กากบาทที่อื่น = ขนาดมาตรฐาน, บนรูปวาดที่มีอยู่ = เลือก."""
        v = self.viewer
        cell = v.cell_at(index, pt) if what in PageWidget.CELL_TOOLS else None
        if cell is not None:
            was = cells.mark_in(cell, v.annots_on(index))
            if was is not None and (was.look.what == what or self.mode in DRAW_MODES):
                return v.select_ann(index, was.xref)
            r, width = draw.in_cell(cell, what, self.ann_width)
            return self._draw(index, what, r, width, was if was is not None and was.look.what in draw.SHAPES and what in draw.SHAPES else None)
        it = v.annot_at(index, pt)
        if it is not None and it.look is not None and (what not in draw.SHAPES or it.look.what in draw.SHAPES):
            return v.select_ann(index, it.xref)
        if what in draw.SHAPES:
            return self._draw(index, what, draw.spot(self.doc[index], pt))
        self.state_label.setText(tr("[ยังไม่ได้วาด] กดเมาส์ค้างแล้วลาก"))

    def _draw_sync(self) -> bool:
        """แผงขวาของรูปวาดที่เลือก หรือค่าของชิ้นต่อไปเมื่อใช้เครื่องมือวาดอยู่."""
        got = self._drawn_selected()
        if got is None and self.mode not in DRAW_MODES or not self.cur or self.viewer.inline_active():
            return False
        p = getattr(self, "draw_panel", None)
        if p is None:
            p = self.draw_panel = DrawPanel(ANN_COLORS)
            p.color_changed.connect(lambda c: self._set_ann_style(color=c)); p.width_changed.connect(lambda w: self._set_ann_style(width=w))
            p.geometry_changed.connect(self._draw_geometry)
            p.delete_clicked.connect(lambda: (g := self._drawn_selected()) and self._annot_action("annotdelete", *g, None, None))
        if got is None:
            p.set_next(self.mode, self.ann_color, self.ann_width)
        else:
            i, it = got
            p.set_drawn(i, it.look, (it.look.frame * self.doc[i].rotation_matrix).normalize() if it.look.sized else it.box)
        self._set_inspector(p)
        return True

    def _draw_geometry(self, x, y, w, h):
        got = self._drawn_selected()
        if got is None or not got[1].look.sized:
            return
        i, it = got; seen_at = (it.look.frame * self.doc[i].rotation_matrix).normalize()
        w, h = (w if seen_at.width >= 0.5 else seen_at.width), (h if seen_at.height >= 0.5 else seen_at.height)      # ด้านที่แบน: ช่องกรอกปัดเป็น 0.1 มม. ใช้ขนาดจริง
        want = (pymupdf.Rect(x, y, x + w, y + h) * self.doc[i].derotation_matrix).normalize(); dst = brought_in(self.doc[i], want)
        if max(abs(a - b) for a, b in zip(dst, it.look.frame)) >= 0.2:
            self._annot_action("annotshape", i, it, dst, None)
        if dst != want:                            # เลขที่เลยขอบหน้า: ช่องกรอกกลับมาบอกตำแหน่งจริง
            self._draw_sync(); self.state_label.setText(tr("[ถึงขอบหน้าแล้ว] เลื่อนไปทางนี้ต่อไม่ได้"))

    # ---------------------------------------------------------------- แผงคอมเมนต์
    def _build_comments_panel(self):
        w = QWidget(); v = QVBoxLayout(w); v.setContentsMargins(4, 4, 4, 4)
        self.cm_info = QLabel(""); v.addWidget(self.cm_info)     # บรรทัดเดียว: จอเตี้ยแล้วรายการไม่ถูกบีบ
        self.cm_info.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.cm_list = QListWidget(); self.cm_list.setWordWrap(True)
        self.cm_list.setTextElideMode(Qt.ElideNone); self.cm_list.setSpacing(2); self.cm_list.setItemDelegate(chrome.Rows(self.cm_list, 0))
        self.cm_list.setSelectionMode(QAbstractItemView.ExtendedSelection)     # Ctrl/Shift + คลิก, Ctrl+A
        self.cm_list.setMinimumHeight(70)
        self.cm_list.itemSelectionChanged.connect(self._comment_selected)
        for key in (Qt.Key_Delete, Qt.Key_Backspace):
            QShortcut(QKeySequence(key), self.cm_list, activated=self._comment_delete, context=Qt.WidgetShortcut)      # ส่งฟังก์ชันเป็นตัวที่ 3 แล้ว PySide ทิ้ง context: Delete ทั้งหน้าต่างถูกแย่งไป
        self.cm_list.itemClicked.connect(self._comment_goto)
        self.cm_list.itemDoubleClicked.connect(self._comment_edit)
        v.addWidget(self.cm_list, 1)
        h = QHBoxLayout()
        self.cm_edit = b1 = QPushButton(tr("แก้ข้อความคอมเมนต์")); b1.clicked.connect(lambda: self._comment_edit(self.cm_list.currentItem()))
        self.cm_del = b2 = QPushButton(tr("ลบคอมเมนต์")); b2.setToolTip(tr("ลบรายการที่เลือก (Delete) — Ctrl+A = เลือกทั้งหมด, Ctrl/Shift + คลิก = เลือกหลายรายการ"))
        b2.clicked.connect(self._comment_delete)
        h.addWidget(b1); h.addWidget(b2); v.addLayout(h)
        d = QDockWidget(tr("คอมเมนต์"), self); d.setWidget(w)
        d.setFeatures(QDockWidget.DockWidgetClosable)
        self.addDockWidget(Qt.RightDockWidgetArea, d)
        d.visibilityChanged.connect(lambda vis: vis and self._refresh_comments())
        self.dock_comments = d
        self.menuBar().actions()[2].menu().addAction(d.toggleViewAction())

    def _show_comments(self):
        self.dock_comments.show(); self.dock_comments.raise_()
        self._refresh_comments()

    def _refresh_comments(self):
        if not hasattr(self, "cm_list") or not self.dock_comments.isVisible():
            return
        self.cm_list.clear()
        if not self.cur or not self.doc:
            self.cm_info.setText(""); return
        n = 0
        for page in self.doc:
            for a in page.annots() or []:
                t = a.type[1]
                if t in ("Popup", "Widget", "Link", "Redact"):
                    continue
                kind = annot_name(page, a)
                info = a.info
                if t in ("Highlight", "Underline", "StrikeOut", "Squiggly"):
                    body = page.get_textbox(a.rect).strip().replace("\n", " ")
                else:
                    body = (info.get("content") or "").strip()
                author = info.get("title") or ""
                text = f"{tr('หน้า')} {page.number + 1} • {tr(kind)}"
                cname = self._color_name((a.colors or {}).get("stroke") or (a.colors or {}).get("fill"), t)
                if cname:
                    text += f" • {tr('สี')}{tr(cname)}" if i18n.LANG == "th" else f" • {tr(cname)}"
                if author:
                    text += f" • {author}"
                if body:
                    text += f": \"{body[:120]}\""
                it = QListWidgetItem(text)
                it.setData(Qt.UserRole, (page.number, a.xref, tuple(a.rect)))
                self.cm_list.addItem(it); n += 1
        self.cm_info.setText(tr(f"{n} รายการ • Ctrl+A แล้ว Delete = ลบทั้งหมด"))
        tip = tr("คลิก = ไปที่หน้า • ดับเบิลคลิก = แก้ข้อความ • Ctrl/Shift + คลิก = เลือกหลายรายการ • Ctrl+A = เลือกทั้งหมด • Delete = ลบที่เลือก")
        self.cm_info.setToolTip(tip); self.cm_list.setToolTip(tip)
        self._comment_selected()

    def _comment_selected(self):
        n = len(self.cm_list.selectedItems())
        self.cm_del.setText(tr(f"ลบคอมเมนต์ ({n})") if n > 1 else tr("ลบคอมเมนต์"))
        self.cm_del.setEnabled(n > 0); self.cm_edit.setEnabled(n == 1)

    @staticmethod
    def _color_name(rgb, t):
        """ชื่อสีของคอมเมนต์เป็นตัวหนังสือ (สีที่ใกล้ที่สุด)."""
        if not rgb or len(rgb) != 3:
            return ""
        names = (HL_COLORS + [("เหลือง", (1, 1, 0))]) if t == "Highlight" else \
            ANN_COLORS + [("เหลือง", (1, 0.85, 0)), ("เหลือง", (1, 1, 0)), ("ส้ม", (1, 0.5, 0))]
        return min(names, key=lambda n: sum((a - b) ** 2 for a, b in zip(n[1], rgb)))[0]

    def _comment_goto(self, it):
        if it is None:
            return
        pno, xref, r = it.data(Qt.UserRole)
        self.viewer.hits = [(pno, pymupdf.Rect(r))]
        self.viewer.goto(pno)
        self.viewer.rerender([pno])

    def _find_annot(self, it):
        if it is None or not self.doc:
            return None, None
        pno, xref, _ = it.data(Qt.UserRole)
        page = self.doc[pno]
        return page, next((a for a in page.annots() or [] if a.xref == xref), None)

    def _comment_edit(self, it):
        page, a = self._find_annot(it)
        if a is None:
            return self._comments_stale() if it is not None else None
        text, ok = QInputDialog.getMultiLineText(self, tr("คอมเมนต์"), tr("ข้อความคอมเมนต์:"), a.info.get("content", ""))
        if ok:
            self._snapshot()
            try:
                if a.type[1] == "FreeText":   # กล่องข้อความ: ปรับขนาดกล่องให้พอดีข้อความใหม่
                    x = a.xref
                    del a
                    move_annot(page, x, 0, 0, text=text, size=self._ft_size(text))
                else:
                    was, mates = a.info.get("content", ""), group_of(page, a.xref)
                    a.set_info(content=text); a.update()
                    for x in [q.xref for q in page.annots() if q.xref in mates and q.type[1] == "FreeText" and was and q.info.get("content", "") == was]:
                        move_annot(page, x, 0, 0, text=text, size=self._ft_size(text))      # ขีดฆ่า + กล่อง: ข้อความเดียวกัน
            except Exception as ex:
                self._rollback()
                return self._typed_lost("แก้คอมเมนต์", ex, text)
            self._changed(f"แก้คอมเมนต์ หน้า {page.number + 1}", rebuild=False, pages=[page.number])

    def _comments_stale(self):
        """รายการในแผงไม่ตรงกับไฟล์แล้ว: โหลดรายการใหม่ ห้ามบอกว่าทำสำเร็จ."""
        self._refresh_comments()
        self.state_label.setText(tr("[ทำไม่ได้] รายการคอมเมนต์เปลี่ยนไปแล้ว — โหลดรายการใหม่ให้แล้ว เลือกอีกครั้ง"))

    def _comment_delete(self):
        """ลบคอมเมนต์ที่เลือกทั้งหมดในครั้งเดียว (ย้อนกลับได้ด้วย Ctrl+Z ครั้งเดียว)."""
        items = [it.data(Qt.UserRole) for it in self.cm_list.selectedItems()]
        if not items or not self.doc:
            return
        self.viewer.finish_inline()
        first = min(self.cm_list.row(it) for it in self.cm_list.selectedItems())
        self._snapshot()
        n, kinds = 0, []
        for pno in sorted({d[0] for d in items}):
            page = self.doc[pno]
            for x in [d[1] for d in items if d[0] == pno]:
                a = next((a for a in page.annots() or [] if a.xref == x), None)
                if a is None:            # ถูกลบไปพร้อมคู่ของมันแล้ว (ขีดฆ่า + กล่องข้อความ)
                    n += 1; continue
                kinds.append(annot_name(page, a))
                del a
                delete_group(page, x); n += 1
        if not kinds:                    # ไม่ได้ลบอะไรเลย: ห้ามขึ้นว่าลบแล้ว
            self.history.pop()
            return self._comments_stale()
        self.viewer.hits = []
        self.viewer.select_ann(None)
        pages = sorted({d[0] for d in items})
        self._changed(f"ลบคอมเมนต์ ({kinds[0]}) หน้า {pages[0] + 1}" if n == 1 and kinds else
                      f"ลบคอมเมนต์ {n} รายการ หน้า {self._fmt(pages)}", rebuild=False, pages=pages)
        if self.cm_list.count():         # เลือกรายการถัดไปไว้: กด Delete ต่อได้เลย
            self.cm_list.setCurrentRow(min(first, self.cm_list.count() - 1))
        self.cm_list.setFocus()

    def _snapshot(self, st: DocTab | None = None, auto=None):
        """จำไฟล์ก่อนแก้ (เลิกทำ). auto = เลขประจำหน้าที่ OCR อัตโนมัติกำลังวางผล (ผู้ใช้ไม่ได้สั่ง: ไม่ล้างขั้นที่ทำซ้ำได้). ทุกคำสั่งที่แก้ไฟล์ผ่านตรงนี้ จึงเก็บข้อความที่พิมพ์ค้างลงหน้าเดิมก่อนเสมอ (กฎข้อ 11):
        ปล่อยให้เก็บทีหลัง = เลขหน้าเปลี่ยนไปแล้ว ข้อความไปทับหน้าอื่น หรือหายไปเลย."""
        st = st or self.cur
        st.viewer.finish_inline()
        st.history.append({"data": st.doc.tobytes(), "msg": None, **self._marks_now(st), **({} if auto is None else {"auto": auto})})
        if auto is None:
            st.redo.clear()   # แก้ใหม่แล้ว ทำซ้ำขั้นที่ย้อนไปไม่ได้
        keep = min(HISTORY_MAX, max(5, HISTORY_MB * 2 ** 20 // max(len(st.history[-1]["data"]), 1)))
        if len(st.history) > keep:
            del st.history[:-keep]
            st.base_msg = "ขั้นที่เก่ากว่านี้ถูกล้างแล้ว (เก็บย้อนหลังได้ %d ขั้น)" % keep

    @staticmethod
    def _marks_now(st) -> dict:
        """สิ่งที่จำคู่กับไฟล์แต่ละขั้น: เลขประจำหน้า, ป้าย [ตรวจ] ของ OCR (พิกัดเปลี่ยนเมื่อปรับหน้าที่หมุนไว้ให้ตรง) และขนาดกรอบที่ลากไว้."""
        return {"keys": list(st.viewer.page_keys), "review": {i: list(v) for i, v in st.viewer.ocr_review.items()},
                "boxes": {i: list(v) for i, v in st.viewer.boxes.items()}, "reads": dict(st.ocr_reads)}

    def _rollback(self, st: DocTab | None = None):
        """ทำไม่สำเร็จกลางทาง: คืนไฟล์ก่อนแก้ทั้งไฟล์ (ไม่ให้เหลือของที่แก้ไปครึ่งเดียว และไม่ทิ้งขั้นว่างไว้ในประวัติ)."""
        st = st or self.cur
        e = st.history.pop()
        st.doc, st.viewer.new_keys = pymupdf.open("pdf", e["data"]), e.get("keys")
        self._reload(st)
        st.viewer.ocr_review, st.viewer.boxes, st.viewer._lines, st.ocr_reads = e.get("review", {}), e.get("boxes", {}), {}, e.get("reads", {})
        self._refresh_comments()
        self._update_ui()

    def _attempt(self, what: str, fn, pages: int | None = None):
        """คำสั่งที่แก้ทั้งไฟล์: สำเร็จครบ หรือไม่เปลี่ยนเลย. pages = จำนวนหน้าที่ต้องได้ (ตรวจผลจริง, กฎข้อ 4).
        คืน (สำเร็จไหม, ผลของ fn). ไม่สำเร็จ = คืนไฟล์เดิมและบอกบนจอแล้ว."""
        st = self.cur
        self._snapshot(st)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        self._trying = True
        try:
            out = fn()
            if pages is not None and st.doc.page_count != pages:
                raise ValueError(tr(f"ได้ {st.doc.page_count} หน้า แต่ควรได้ {pages} หน้า"))
            return True, out
        except Exception as e:
            err = e
        finally:
            self._trying = False
            QApplication.restoreOverrideCursor()
        self._rollback(st)
        self.log(TAG_ERR, f"{what}ไม่สำเร็จ: {err}")
        QMessageBox.critical(self, APP_NAME, tr(tr(f"{what}ไม่สำเร็จ — ไฟล์กลับเป็นเหมือนเดิม") + f"\n{err}"))
        return False, None

    # ---------------------------------------------------------------- หน้าที่หมุนไว้: ปรับให้ตรงก่อนวาง/แก้ (หน้าตาเดิม)
    def _upright(self, index: int, st: DocTab | None = None) -> pymupdf.Matrix:
        """เรียกหลัง _snapshot. ของใหม่ที่วางจึงตรงตามที่ตาเห็น. คืนเมทริกซ์แปลงพิกัดเดิม -> ใหม่ (หน้าไม่หมุน = ไม่เปลี่ยนอะไร).
        ทำไม่ได้ = ValueError หน้าคงเดิม."""
        v = (st or self.cur).viewer
        page = v.doc[index]
        if not page.rotation:
            return pymupdf.Matrix(1, 1)
        m = upright(page)
        move = lambda r: (pymupdf.Rect(r) * m).normalize()
        for hits in {id(h): h for h in (v.hits, v.find_hits) if h}.values():
            hits[:] = [(p, move(r)) if p == index else (p, r) for p, r in hits]
        if v.hit_now and v.hit_now[0] == index:
            v.hit_now = (index, move(v.hit_now[1]))
        if index in v.ocr_review:
            v.ocr_review[index] = [move(r) for r in v.ocr_review[index]]
        if v.sel_obj and v.sel_obj[0] == index:
            v.sel_obj = (index, move(v.sel_obj[1]))
        v.sel_para, v.hover, v.edge_hover = None, None, None
        v.boxes.pop(index, None)
        return m

    def _begin(self, index: int, what: str) -> pymupdf.Matrix | None:
        """_snapshot + ปรับหน้าให้ตรง ก่อนวางของใหม่. None = ทำไม่ได้ (คืนไฟล์และบอกบนจอแล้ว)."""
        self._snapshot()
        try:
            return self._upright(index)
        except Exception as e:
            self._rollback()
            self.log(TAG_ERR, f"{what}ไม่สำเร็จ: {e}")
            QMessageBox.critical(self, APP_NAME, tr(tr(f"{what}ไม่สำเร็จ — ไฟล์กลับเป็นเหมือนเดิม") + f"\n{e}"))
            return None

    def _straight(self, mode: str, index: int, arg):
        """แก้เนื้อหาบนหน้าที่หมุนไว้: ปรับหน้าให้ตรง แล้วหาข้อความ/รูปเดิมในพิกัดใหม่.
        คืนอาร์กิวเมนต์ของคำสั่งในพิกัดใหม่ หรือ None = ทำไม่ได้ (บอกแล้ว)."""
        v, was = self.viewer, self.cur.dirty
        text = isinstance(arg, pymupdf.Rect)
        first = v.para_at(index, arg.tl) if text else arg[0]
        if text and first is None and (mode != "fillblank" or v.hole_at(index, arg.tl) is None):         # ไม่มีข้อความตรงที่คลิก: ไม่ต้องแตะหน้า
            return arg
        m = self._begin(index, "ปรับหน้าให้ตรง")
        if m is None:
            return None
        self._changed(f"ปรับหน้า {index + 1} ที่หมุนไว้ให้ตรงเพื่อแก้ไข (หน้าตาเหมือนเดิม)", rebuild=False, pages=[index])
        if not was:                        # ยังไม่ได้แก้อะไรจริง: ปิดไฟล์แล้วไม่ต้องถามให้บันทึก
            self.dirty = False; self._update_ui()
        QTimer.singleShot(0, self._auto_ocr)
        move = lambda r: (pymupdf.Rect(r) * m).normalize()
        if text:
            return move(arg)
        if first is not None:
            para = hasattr(first, "lines")
            want, pool = move(first.bbox if para else first.rect), v.paras_on(index) if para else v.objs_on(index)
            far = lambda o: max(abs(a - b) for a, b in zip(o.bbox if para else o.rect, want))
            first = min(pool, key=far, default=None)
            if first is None or far(first) > 3:
                self.state_label.setText(tr("[ทำไม่ได้] ปรับหน้าให้ตรงแล้ว แต่หาข้อความ/รูปเดิมไม่พบ — คลิกเลือกใหม่อีกครั้ง"))
                return None
            if not para:
                v.select_obj(index, first.rect)
        return (first, *(move(x) if isinstance(x, pymupdf.Rect) else x for x in arg[1:]))

    def _typed_lost(self, what: str, err, text: str):
        """ลงข้อความที่พิมพ์ไม่สำเร็จ: ไม่ให้ข้อความหายไปเฉยๆ (กฎข้อ 14)."""
        self.log(TAG_ERR, f"{what}ไม่สำเร็จ: {err}")
        msg = tr(f"{what}ไม่สำเร็จ — ไฟล์กลับเป็นเหมือนเดิม") + f"\n{err}"
        if text and text.strip():
            QApplication.clipboard().setText(text)
            msg += "\n\n" + tr("ข้อความที่พิมพ์คัดลอกไว้ให้แล้ว วางใหม่ได้ด้วย Ctrl+V") + f":\n{text[:300]}"
        QMessageBox.warning(self, APP_NAME, tr(msg))

    def _exported(self, f, write) -> bool:
        """เขียนไฟล์ส่งออก. เขียนไม่ได้ (เปิดอยู่ในโปรแกรมอื่น/ไม่มีสิทธิ์/ดิสก์เต็ม) ต้องบอกบนจอ."""
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            write()
            return True
        except Exception as e:
            err = e
        finally:
            QApplication.restoreOverrideCursor()
        self.log(TAG_ERR, f"บันทึกไม่สำเร็จ: {err}")
        QMessageBox.critical(self, APP_NAME, tr(tr("[บันทึกไม่สำเร็จ]") + " " + tr(safefile.why(err)) + f"\n\n{f}"))
        return False

    def _changed(self, msg, rebuild=True, pages=None, st: DocTab | None = None):
        st = st or self.cur
        st.dirty = True
        if st.history and st.history[-1]["msg"] is None:
            st.history[-1]["msg"] = msg
        self.log(TAG_OK, msg)
        self.state_label.setText(tr(f"แก้ไขแล้ว — ยังไม่ได้บันทึก: {msg}"))
        if rebuild:
            self._reload(st)
        else:
            st.viewer.rerender(pages)
            st.thumbs.refresh_pages(st.doc, pages or [])
        self._refresh_comments()
        self._refresh_history()
        if st is not self.cur:
            j = self.tabs.indexOf(st.viewer)
            self.tabs.setTabText(j, f"* {st.path.name if st.path else tr('ไม่มีชื่อ')}")
        self._update_ui()

    def _reload(self, st: DocTab):
        """วาดทั้งหน้าจอและแถบหน้าใหม่. หน้าจอวาดไม่ได้ (หน้าเสีย) แถบหน้าก็ยังต้องตรงกับไฟล์."""
        th, y = st.thumbs, st.thumbs.verticalScrollBar().value()
        away = th.currentItem() is not None and not th.viewport().rect().intersects(th.visualItemRect(th.currentItem()))   # เลื่อนแถบไปดูหน้าอื่นอยู่
        try:
            st.viewer.set_doc(st.doc, keep_page=st.viewer.current)
        finally:
            th.load(st.doc)
            th.doItemsLayout(); th.verticalScrollBar().setValue(y)       # แถบหน้าไม่เด้งกลับหน้า 1
            if st is self.cur and th.count():
                self._on_page_changed(min(st.viewer.current, th.count() - 1))
                if away:
                    th.verticalScrollBar().setValue(y)

    def undo(self):
        """เลิกสิ่งที่ผู้ใช้ทำล่าสุด. OCR อัตโนมัติที่เสร็จตามมาทีหลังย้อนไปพร้อมกัน (แล้วอ่านใหม่ให้เอง) — ผู้ใช้ไม่ได้สั่ง จึงไม่นับเป็น 1 ครั้ง."""
        st = self.cur
        if st is None or st.doc is None:
            return
        st.viewer.finish_inline()
        n = next((k for k, e in enumerate(reversed(st.history)) if "auto" not in e), 0)
        again = {e["auto"] for e in st.history[len(st.history) - n:]}
        self._jump(-1 - n)
        if again:                        # หน้าที่ OCR หายไปด้วย: อ่านใหม่
            st.auto_ocr_tried -= {i for i, k in enumerate(st.viewer.page_keys) if k in again}
            QTimer.singleShot(0, self._auto_ocr)

    def redo(self):
        st = self.cur
        if st is None or st.doc is None:
            return
        st.viewer.finish_inline()
        rest = st.redo[-2::-1]           # ตัวท้าย = ขั้นที่จะทำซ้ำ, ก่อนหน้านั้น = ขั้นถัดๆ ไป
        self._jump(1 + next((k for k, e in enumerate(rest) if "auto" not in e), len(rest)))

    def _jump(self, steps: int):
        """เลิกทำ (steps < 0) / ทำซ้ำ (steps > 0) หลายขั้นในครั้งเดียว แล้ววาดหน้าใหม่ครั้งเดียว."""
        st = self.cur
        if st is None or st.doc is None or not steps:
            return
        self.viewer.finish_inline()
        data, done = None, []
        cur, marks = st.doc.tobytes(), self._marks_now(st)
        for _ in range(abs(steps)):
            src, dst = (st.history, st.redo) if steps < 0 else (st.redo, st.history)
            if not src:
                break
            e = src.pop()
            dst.append({"data": cur, "msg": e["msg"], **marks, **({"auto": e["auto"]} if "auto" in e else {})})
            cur = data = e["data"]
            marks = {k: e[k] for k in ("keys", "review", "boxes", "reads") if k in e}
            if not ("auto" in e and abs(steps) > 1):
                done.append(e["msg"] or "แก้ไข")
        if data is None:
            return
        done = done or [e["msg"] or "แก้ไข"]
        st.doc, st.viewer.new_keys = pymupdf.open("pdf", data), marks.get("keys")
        st.dirty = True
        st.viewer.hits = []
        word = "เลิกทำ" if steps < 0 else "ทำซ้ำ"
        msg = f"{word}: {done[0]}" if len(done) == 1 else f"{word} {len(done)} ขั้น"
        self.log(TAG_OK, msg)
        self.state_label.setText(tr(f"{msg} — กด Ctrl+Z / Ctrl+Y หรือคลิกในแผงประวัติเพื่อย้อน/ทำซ้ำ"))
        self._reload(st)
        st.viewer.ocr_review, st.viewer.boxes, st.viewer._lines, st.ocr_reads = marks.get("review", {}), marks.get("boxes", {}), {}, marks.get("reads", {})
        self._refresh_comments()
        self._refresh_history()
        self._update_ui()

    # ---------------------------------------------------------------- แผงประวัติ (ย้อนกลับได้)
    def _build_history_panel(self):
        w = QWidget(); v = QVBoxLayout(w); v.setContentsMargins(4, 4, 4, 4)
        self.hist_info = QLabel(tr("คลิกขั้นใดก็ได้เพื่อย้อนไปที่ขั้นนั้น (ย้อนแล้วยังทำซ้ำกลับได้)"))
        self.hist_info.setToolTip(tr("คลิกขั้นใดก็ได้เพื่อย้อนไปที่ขั้นนั้น (ย้อนแล้วยังทำซ้ำกลับได้)"))
        self.hist_info.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed); self.hist_info.setWordWrap(True); v.addWidget(self.hist_info)
        self.hist_list = QListWidget(); self.hist_list.setWordWrap(True); self.hist_list.setSpacing(1)
        self.hist_list.setTextElideMode(Qt.ElideNone); self.hist_list.setItemDelegate(chrome.Rows(self.hist_list, 0))
        self.hist_list.itemClicked.connect(self._history_goto)
        self.hist_list.setMinimumHeight(70)
        v.addWidget(self.hist_list, 1)
        h = QHBoxLayout()
        b1 = QPushButton(tr("↶ เลิกทำ")); b1.clicked.connect(self.undo)
        b2 = QPushButton(tr("↷ ทำซ้ำ")); b2.clicked.connect(self.redo)
        h.addWidget(b1); h.addWidget(b2); v.addLayout(h)
        d = QDockWidget(tr("ประวัติ"), self); d.setWidget(w)
        d.setFeatures(QDockWidget.DockWidgetClosable)
        self.addDockWidget(Qt.RightDockWidgetArea, d)
        self.tabifyDockWidget(self.dock_comments, d)
        d.visibilityChanged.connect(lambda vis: vis and self._refresh_history())
        self.dock_history = d

    def _refresh_history(self):
        if not hasattr(self, "hist_list"):
            return
        self.hist_list.clear()
        st = self.cur
        if not st or st.doc is None:
            return
        rows = [("base", st.base_msg)] + [("done", e["msg"] or "แก้ไข") for e in st.history] \
            + [("undone", e["msg"] or "แก้ไข") for e in reversed(st.redo)]
        now = len(st.history)
        bold = QFont(self.hist_list.font()); bold.setBold(True)
        ital = QFont(self.hist_list.font()); ital.setItalic(True)
        for i, (kind, msg) in enumerate(rows):
            msg = tr(msg)
            if i == now:
                text = f"▶ {msg}  ← {tr('ตอนนี้')}"
            elif kind == "undone":
                text = f"↶ ({tr('ย้อนแล้ว')}) {msg}"
            else:
                text = f"{i}. {msg}" if i else msg
            it = QListWidgetItem(text)
            it.setData(Qt.UserRole, i)
            if i == now:
                it.setFont(bold)
            elif kind == "undone":
                it.setFont(ital); it.setForeground(chrome.color("sub"))
            self.hist_list.addItem(it)
        self.hist_list.scrollToItem(self.hist_list.item(now))

    def _history_goto(self, it):
        if it is None or not self.cur:
            return
        self._jump(it.data(Qt.UserRole) - len(self.cur.history))

    # ------------------------------------------------------------ file
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        allf = [u.toLocalFile() for u in e.mimeData().urls()]; i18n.keep(*allf)
        e.acceptProposedAction()
        # ถามหลังจบการลาก: ถ้าเปิดหน้าต่างถามระหว่าง drop, Explorer บน Windows จะค้างรอ
        QTimer.singleShot(0, lambda: self._handle_drop(allf))

    def _handle_drop(self, allf):
        images = [f for f in allf if Path(f).suffix.lower() in pagetools.IMAGE_EXT]
        pdfs = [f for f in allf if f.lower().endswith(".pdf")]
        if not pdfs and not images:
            if allf:
                self.state_label.setText(tr("[เปิดไม่ได้] รองรับเฉพาะไฟล์ PDF และรูปภาพ"))
            return
        n = self.tabs.count()
        # วางกลางหน้าทำงาน = เปิดเป็นแท็บใหม่ทันที (ไม่ถาม) • จะรวมไฟล์ ให้ลากไปวางที่แถบหน้าซ้ายมือ (มีเส้นบอกตำแหน่งแทรก)
        for f in pdfs:
            self.load(f)
        if images:   # รูป = สร้าง PDF จากรูปเป็นแท็บใหม่
            self.images_to_pdf(images)
        if pdfs and self.tabs.count() > n and not self.dirty:     # เปิดไม่ได้/ถูกซ่อม: ข้อความนั้นสำคัญกว่า ไม่ทับ
            self.state_label.setText(tr("[เปิดแท็บใหม่] ต้องการรวมไฟล์ ให้ลากไฟล์ไปวางที่แถบหน้าซ้ายมือแทน (มีเส้นบอกตำแหน่งแทรก)"))

    def open_dialog(self):
        files = dialogs.pick_files(self, "เปิดไฟล์ (เลือกได้หลายไฟล์ — เปิดเป็นแท็บ)",
                                   f"PDF และรูปภาพ (*.pdf {IMAGE_FILTER.split('(')[1][:-1]});;PDF (*.pdf);;{IMAGE_FILTER};;ทุกไฟล์ (*)")
        images = [f for f in files if Path(f).suffix.lower() in pagetools.IMAGE_EXT]
        for f in files:
            if f not in images:
                self.load(f)
        if images:
            self.images_to_pdf(images)

    def load(self, path, at: int | None = None, pw: str | None = None, again: bool = False):
        """เปิดไฟล์เป็นแท็บใหม่ (at = ตำแหน่งแท็บ). pw = รหัสที่รู้อยู่แล้ว ลองก่อนถาม, again = เพิ่งเปิดไฟล์นี้ไป: เรื่องไฟล์เสียบอกแล้ว ไม่ต้องขึ้นกล่องซ้ำ."""
        i18n.keep(path)
        for w in [self, *_live_windows(exclude=self)]:      # เปิดอยู่แล้ว (หน้าต่างไหนก็ตาม) -> ไปที่แท็บนั้น ไม่เปิดซ้ำเป็นสองชุดที่แก้แยกกัน
            for st in w._states():
                if st.path and safefile.same(st.path, path):
                    w.tabs.setCurrentWidget(st.viewer); w.state_label.setText(tr(f"{st.path.name} เปิดอยู่แล้ว"))
                    if w is not self:
                        self.state_label.setText(tr(f"[เปิดอยู่แล้ว] {st.path.name} อยู่อีกหน้าต่างหนึ่ง")); w._come_front()
                    return w
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            res = open_pdf(path)
        finally:
            QApplication.restoreOverrideCursor()
        self.logbox.appendPlainText(f"\n── {Path(path).name} ──")
        for line in res.log:
            self.log(TAG_INFO, line)
        if res.doc is not None and res.doc.needs_pass:
            if pw is None or not res.doc.authenticate(pw):
                pw = ask_password(self, res.doc, Path(path).name)
            if pw is None:
                self.log(TAG_WARN, f"ยังไม่ได้เปิด {Path(path).name} — ไม่ได้ใส่รหัสผ่านที่ถูกต้อง"); return
            guard = self._security_of(res.doc, pw); unlock(res)
        else:
            pw = ""; guard = self._security_of(res.doc, "") if res.doc is not None else None      # อ่านก่อนซ่อม: สำเนาที่ซ่อมไม่มีรหัสแล้ว
        unsure = ""                                  # สระ/วรรณยุกต์ที่ไฟล์จดผิด และอ่านจากรูปแล้วยังไม่แน่ใจ
        if res.doc is not None and not res.doc.is_encrypted and res.doc.page_count:
            try:  # ซ่อมสิ่งที่มองไม่เห็น: ตัวอักษรที่ถอดเพี้ยน, รูปแบบข้อความที่ทำให้แก้แล้วคำอื่นขยับ
                from core.textfix import fix_document
                fixed = fix_document(res.doc); g, pg = fixed; unsure = " ".join("◌" + u if "\u0e31" <= u != "\u0e32" else u for u in fixed.unsure)
                if g or pg or fixed.named:
                    res.doc = pymupdf.open("pdf", res.doc.tobytes())
                if g:
                    self.log(TAG_INFO, f"ซ่อมการอ่านตัวอักษรที่เพี้ยน {g} รูปอักษร (เช่น วรรณยุกต์/ตัวเลข) — ค้นหา/คัดลอกได้ถูกต้องแล้ว")
                if pg:
                    self.log(TAG_INFO, f"ปรับรูปแบบข้อความ {pg} หน้า ให้แก้ข้อความได้โดยคำอื่นไม่ขยับ (หน้าตาเหมือนเดิม)")
            except Exception as e:
                self.log(TAG_WARN, f"ซ่อมชั้นข้อความไม่สำเร็จ: {e}")
        if res.doc is None or res.doc.page_count == 0:
            why = res.why or "ไฟล์เสียเกินกว่าจะกู้"
            self.log(TAG_ERR, f"เปิดไฟล์ไม่ได้: {why}")
            QMessageBox.critical(self, APP_NAME, tr(f"{Path(path).name}\n\n" + tr(f"เปิดไฟล์ไม่ได้: {why}")))
            return
        self._new_tab(Path(path).name, at)
        self.doc, self.path, self.history = res.doc, Path(path), []; self.cur.disk_pw = pw
        self.cur.base_msg = f"เปิดไฟล์ {Path(path).name}"; self.cur.disk, self.cur.digest, self.cur.signed = res.stamp, res.digest, res.signed
        self._remember(path)
        self.security = guard
        if guard:
            self.log(TAG_INFO, "ไฟล์นี้มีรหัสผ่าน — ตอนบันทึกจะคงการป้องกันไว้ (เปลี่ยน/ลบได้ที่ 'รหัสผ่าน/สิทธิ์')" if guard["user_pw"] else
                     "ไฟล์นี้จำกัดสิทธิ์ไว้ (เช่น ห้ามพิมพ์/ห้ามแก้) — ตอนบันทึกจะคงไว้ (เปลี่ยน/ลบได้ที่ 'รหัสผ่าน/สิทธิ์')")
        nfields = sum(len(list(p.widgets() or [])) for p in res.doc)
        if nfields:
            self.log(TAG_INFO, f"ไฟล์นี้มีฟอร์ม {nfields} ช่อง (กรอบน้ำเงินเส้นประ) — คลิกช่องเพื่อกรอก")
        self.viewer.hits = []
        self.dirty = res.repaired or res.converted or bool(res.healed)
        got = f"กู้ได้ {res.pages} จาก {res.pages + res.lost} หน้า"
        if res.repaired:
            self.log(TAG_WARN, f"ไฟล์เสีย — ซ่อมแล้วด้วย {res.method} กด 'บันทึกเป็น…' เพื่อเก็บไฟล์ที่ซ่อมแล้ว")
            self.state_label.setText(tr(f"[ไฟล์เสีย] {got} — ยังไม่ได้บันทึก" if res.lost else
                                     f"[ไฟล์เสียหนัก] กู้ได้ {res.pages} หน้า ไม่รู้ว่าเดิมมีกี่หน้า — ยังไม่ได้บันทึก" if res.unsure else
                                     "[เตือน] ไฟล์นี้ถูกซ่อม บางหน้าอาจมีรูปหรือข้อความหายไป ตรวจก่อนใช้ — ยังไม่ได้บันทึก" if res.holes else
                                     "[เตือน] ไฟล์นี้ถูกซ่อม — ยังไม่ได้บันทึก"))
        elif res.converted:
            self.log(TAG_WARN, "ไฟล์นี้เป็นรูปภาพ ไม่ใช่ PDF — แปลงเป็น PDF ให้แล้ว ยังไม่ได้บันทึก")
        elif res.healed:
            self.log(TAG_WARN, f"กู้รูป {res.healed} รูปที่เสียจากคำสั่งลดขนาดไฟล์ของรุ่นก่อน — ยังไม่ได้บันทึก กดบันทึกเพื่อเก็บ")
            self.state_label.setText(tr(f"[กู้รูปแล้ว] {res.healed} รูปกลับมาอ่านได้ — ยังไม่ได้บันทึก"))
        else:
            self.log(TAG_OK, f"เปิดได้ปกติ ({self.doc.page_count} หน้า)")
            self.state_label.setText(tr("[ปกติ] เปิดไฟล์แล้ว"))
        if res.signed:
            self.log(TAG_INFO, "ไฟล์นี้มีลายเซ็นดิจิทัล — แก้แล้วบันทึก ลายเซ็นจะใช้ไม่ได้ (โปรแกรมจะถามก่อนบันทึกทับ)")
            if not (res.repaired or res.converted):
                self.state_label.setText(tr("[มีลายเซ็นดิจิทัล] เปิดไฟล์แล้ว — แก้แล้วบันทึก ลายเซ็นจะใช้ไม่ได้"))
        if unsure:
            self.log(TAG_WARN, f"ไฟล์นี้จดสระ/วรรณยุกต์ไทยไว้ผิด โปรแกรมอ่านจากรูปให้แล้ว แต่ยังไม่แน่ใจ: {unsure} — ตรวจข้อความที่คัดลอกกับหน้าเอกสาร")
            if not (res.repaired or res.converted or res.healed or res.signed):
                self.state_label.setText(tr(f"[ตรวจ] สระ/วรรณยุกต์ที่อ่านไม่แน่ใจ: {unsure} — ตรวจข้อความที่คัดลอก"))
        scanned = sum(1 for p in self.doc if page_needs_ocr(p))
        if scanned:
            self.log(TAG_INFO, f"มี {scanned} หน้าที่เป็นภาพ — ใช้ 'OCR' เพื่อให้ค้นหาได้")
        self.viewer.set_doc(self.doc)
        self.thumbs.load(self.doc)
        self._update_ui()
        if (res.lost or res.unsure) and not again:       # หน้าหายไปต้องบอกให้เห็นแน่ๆ: แถบสถานะอย่างเดียวมองข้ามได้ แล้วส่งเอกสารไม่ครบให้คนอื่น
            QMessageBox.warning(self, APP_NAME, tr(f"{Path(path).name}\n\n" + lost_note(res)))

    # ------------------------------------------------------------ ไฟล์ล่าสุด
    def _remember(self, path):
        recent.add(path)
        for w in _live_windows():
            w.recent_panel.refresh()

    def open_recent(self, path: str):
        i18n.keep(path)
        try:
            ok = Path(path).exists()
        except OSError:
            ok = False
        if ok:
            self.load(path); return
        m = QMessageBox(QMessageBox.Warning, APP_NAME, tr(f"[ไม่พบไฟล์] {Path(path).name}\n{recent.folder(path)}\n\n" + tr("ไฟล์ถูกย้าย ลบ เปลี่ยนชื่อ หรือไดรฟ์ยังไม่ได้ต่อ")), parent=self)
        rm = m.addButton(tr("เอาออกจากรายการ"), QMessageBox.AcceptRole); keep = m.addButton(tr("เก็บไว้"), QMessageBox.RejectRole)
        m.setDefaultButton(keep); self._ask(m)
        if m.clickedButton() is rm:
            recent.remove(path)
            for w in _live_windows():
                w.recent_panel.refresh()

    def _fill_recent(self, menu=None):
        start_ui.fill_menu(menu or self.recent_menu, self.open_recent, lambda: [w.recent_panel.refresh() for w in _live_windows()])

    def show_recent(self):
        """Ctrl+Shift+O: เมนูของปุ่ม 'ไฟล์ทั้งหมด' (มีไฟล์เปิดอยู่) หรือเมนูไฟล์ล่าสุด (ยังไม่เปิดไฟล์)."""
        b, m = (self.files_btn, self.files_menu) if self.files_btn.isVisible() else (self.all_btn, self.recent_menu)
        m.popup(b.mapToGlobal(QPoint(0, b.height())))

    # ------------------------------------------------------------ สำรอง / กู้คืนงานที่ยังไม่บันทึก
    def _backup_tick(self):
        if QApplication.mouseButtons() != Qt.NoButton:      # กำลังลากอยู่: รอบหน้าค่อยเก็บ
            return
        for st in self._states():
            last = getattr(self, "_backup_job", None)
            if last is not None and last.done() and last.exception() is not None:
                if not getattr(self, "_backup_warned", False):
                    self._backup_warned = True
                    self.log(TAG_WARN, f"สำรองงานอัตโนมัติไม่สำเร็จ: {last.exception()}")
                    self.state_label.setText(tr("[เตือน] สำรองงานอัตโนมัติไม่ได้ — กดบันทึกบ่อยๆ ไว้ก่อน"))
                st.rec_saved = None; self._backup_job = None
            try:
                self._backup_job = st.backup() or getattr(self, "_backup_job", None)
            except Exception as e:
                self.log(TAG_WARN, f"สำรองงานอัตโนมัติไม่สำเร็จ: {e}", show=not getattr(self, "_backup_warned", False))
                self._backup_warned = True

    def offer_recovery(self) -> int:
        """มีงานค้างจากครั้งก่อน: ถามว่าจะกู้ไหม. คืนจำนวนไฟล์ที่กู้."""
        items = recovery.orphans()
        if not items:
            return 0
        d = start_ui.RecoveryDialog(self, items)
        self._ask(d); picked = d.picked()
        if d.choice == "delete":
            r = QMessageBox.question(self, APP_NAME, tr(f"ลบงานค้าง {len(picked)} ไฟล์ทิ้ง? กู้คืนอีกไม่ได้"), QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if r == QMessageBox.Yes:
                for o in picked:
                    o.remove()
            return 0
        return sum(self._restore(o) for o in picked) if d.choice == "restore" else 0

    def _restore(self, o) -> bool:
        try:
            doc = pymupdf.open("pdf", o.pdf.read_bytes()); pw = ""
            if doc.needs_pass:
                pw = ask_password(self, doc, o.name)
                if pw is None:
                    self.state_label.setText(tr(f"[ยังไม่ได้กู้คืน] {o.name} — สำเนายังอยู่ จะถามใหม่ครั้งหน้า"))
                    return False
            guard = self._security_of(doc, pw)
            if pw:
                doc = unlock(OpenResult(doc=doc))
            if not doc.page_count:
                raise ValueError(tr("เปิดไฟล์ไม่ได้"))
        except Exception as e:
            self.log(TAG_ERR, f"กู้คืนไม่สำเร็จ: {o.name}: {e}")
            QMessageBox.warning(self, APP_NAME, tr(f"กู้คืนไม่สำเร็จ: {o.name}\n{e}")); return False
        path = o.target()
        self._new_tab(path.name if path else "ไม่มีชื่อ")
        self.doc, self.path, self.history, self.security = doc, path, [], None
        self.security = guard
        self.cur.base_msg = f"กู้คืนงานค้าง {o.name}"
        self.cur.disk = recovery.stamp(path) if path else None; self.cur.disk_pw = pw
        with contextlib.suppress(OSError):
            self.cur.signed = bool(path) and safefile.is_signed(path.read_bytes())
        self.viewer.hits = []
        self.dirty = True
        self.viewer.set_doc(self.doc); self.thumbs.load(self.doc)
        try:
            self.cur.backup(force=True).result(60)       # มีสำเนาใหม่แล้วเท่านั้น ถึงลบของเก่า
            o.remove()
        except Exception as e:
            self.log(TAG_WARN, f"สำรองงานอัตโนมัติไม่สำเร็จ: {e}")
        self.log(TAG_OK, f"กู้คืนแล้ว: {o.name}")
        self._update_ui()
        self.state_label.setText(tr(f"[กู้คืนแล้ว ยังไม่บันทึก] {o.name} — ตรวจดูแล้วกดบันทึก"))
        if o.meta.get("typing"):
            m = QMessageBox(QMessageBox.Information, APP_NAME, tr("ข้อความที่กำลังพิมพ์ค้างอยู่ตอนโปรแกรมปิด ยังไม่ได้ลงในหน้า") + f":\n\n{o.meta['typing'][:600]}", parent=self)
            cp = m.addButton(tr("คัดลอกข้อความ"), QMessageBox.AcceptRole); m.addButton(tr("ปิด"), QMessageBox.RejectRole); self._ask(m)
            if m.clickedButton() is cp:
                QApplication.clipboard().setText(o.meta["typing"])
        return True

    @staticmethod
    def _security_of(doc, pw: str) -> dict | None:
        """ค่าป้องกันเดิมของไฟล์ (ตอนบันทึกจะคงไว้). None = ไม่ได้ป้องกันอะไร.
        ไฟล์ที่ห้ามพิมพ์/แก้แต่เปิดได้เลย: is_encrypted เป็น False ต้องดู metadata. รหัสเจ้าของไม่รู้ = สุ่มใหม่ (ห้ามซ้ำกับรหัสเปิด สิทธิ์จะไม่มีผล)."""
        import secrets
        if not (pw or (doc.metadata or {}).get("encryption")):
            return None
        every, perms = 3900, doc.permissions                          # 3900 = ทุกสิทธิ์ที่ PDF มี
        free = perms & every == every
        if free and not pw:
            return None
        return {"user_pw": pw, "owner_pw": pw if free else secrets.token_hex(16), "permissions": -1 if free else perms}

    # ------------------------------------------------------------ ล้างข้อมูลแฝง
    def clean_hidden(self):
        """ลบข้อมูลที่มองไม่เห็นออกจากสำเนา แล้วบันทึกเป็นไฟล์ใหม่ให้ส่งออก."""
        from core import clean
        from core.clean_ui import CleanDialog
        if not self.doc:
            return
        self.viewer.finish_inline()
        st = self.cur; name = st.path.name if st.path else tr("ไม่มีชื่อ") + ".pdf"
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            src = pymupdf.open("pdf", st.doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_NONE)); found = clean.scan(src)
        except Exception as e:
            self.log(TAG_ERR, f"ตรวจข้อมูลแฝงไม่สำเร็จ: {e}"); found = None
        finally:
            QApplication.restoreOverrideCursor()
        if found is None:
            QMessageBox.warning(self, APP_NAME, tr("ตรวจข้อมูลแฝงไม่สำเร็จ — ดูรายละเอียดในบันทึกการทำงาน")); return
        dlg = CleanDialog(self, found, name)
        if self._ask(dlg) != QDialog.Accepted:
            return
        keys = dlg.keys()
        default = str(st.path.with_name(st.path.stem + "_clean.pdf")) if st.path else "clean.pdf"
        f = ask_pdf_name(self, "บันทึกไฟล์ที่ล้างแล้ว", default)
        if not f:
            return
        if any(s.path and safefile.same(s.path, f) for m in _live_windows() for s in m._states()):
            QMessageBox.warning(self, APP_NAME, tr("ไฟล์นี้เปิดอยู่ในโปรแกรม — ตั้งชื่อใหม่ เพื่อไม่ให้ทับต้นฉบับ")); return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            out = clean.clean(src, keys)
            left = [k for k in clean.scan(out).count if k in keys]       # ตรวจซ้ำจากไฟล์ที่ล้างแล้วจริง
            kw = dict(encryption=pymupdf.PDF_ENCRYPT_AES_256, **st.security) if st.security else {}
            safefile.put(f, out.tobytes(garbage=1, deflate=True, **kw))
        except Exception as e:
            QApplication.restoreOverrideCursor()
            self.log(TAG_ERR, f"ล้างข้อมูลแฝงไม่สำเร็จ: {e}")
            QMessageBox.critical(self, APP_NAME, tr(f"ล้างข้อมูลแฝงไม่สำเร็จ:\n{e}")); return
        QApplication.restoreOverrideCursor()
        done = ", ".join(tr(clean.ITEMS[k][0]) for k in clean.ITEMS if k in keys and k not in left)
        warn = [tr("[เตือน] ยังเหลือ") + ": " + ", ".join(tr(clean.ITEMS[k][0]) for k in left)] if left else []
        if found.covered:
            warn.append(tr("[เตือน] ข้อความใต้กรอบทึบยังอยู่ ผู้รับคัดลอกได้"))
        self.log(TAG_WARN if warn else TAG_OK, f"ล้างข้อมูลแฝงแล้ว: {f} ({done})")
        self.state_label.setText(tr(f"[ล้างแล้ว] {Path(f).name}"))
        m = QMessageBox(QMessageBox.Warning if warn else QMessageBox.Information, APP_NAME, tr("\n\n".join([
            (tr("[ล้างแล้ว แต่ยังมีเรื่องต้องดู]") if warn else tr("[ล้างแล้ว ตรวจซ้ำแล้วไม่พบ]")) + f" {Path(f).name}", tr("ลบแล้ว") + ": " + done, *warn])), parent=self)
        m.addButton(tr("ปิด"), QMessageBox.RejectRole); fo = m.addButton(tr("เปิดโฟลเดอร์"), QMessageBox.ActionRole); self._ask(m)
        if m.clickedButton() is fo:
            self.open_folder(Path(f))

    def close_doc(self):
        if self.tabs.count():
            self.close_tab(self.tabs.currentIndex())

    def _write(self, target: str, st: DocTab | None = None) -> str:
        """เขียนไฟล์ของแท็บ (ครบทั้งไฟล์ หรือไฟล์เดิมไม่เปลี่ยน). คืน digest ของไฟล์ที่เขียน."""
        st = st or self.cur
        st.viewer.finish_inline()        # พิมพ์ค้างอยู่แล้วกดบันทึก: เก็บข้อความนั้นก่อน
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            done = save_clean(st.doc, target, **(dict(encryption=pymupdf.PDF_ENCRYPT_AES_256, **st.security) if st.security else {}))
            st.disk_pw = st.security["user_pw"] if st.security else ""
            return done
        finally:
            QApplication.restoreOverrideCursor()
            st.viewer.renumbered()       # เลขวัตถุเปลี่ยนแล้วแม้บันทึกไม่สำเร็จ
            if st is self.cur:
                self._refresh_comments()  # แผงคอมเมนต์จำเลขเดิมไว้: กดลบแล้วหาไม่เจอ

    def _save_failed(self, e, hint=""):
        """บันทึกไม่ได้: บอกเหตุเป็นคำ และบอกว่างานยังอยู่."""
        self.log(TAG_ERR, f"บันทึกไม่สำเร็จ: {e}")
        self.state_label.setText(tr("[บันทึกไม่สำเร็จ] งานยังอยู่ในโปรแกรม ยังไม่ได้ลงไฟล์"))
        QMessageBox.critical(self, APP_NAME, tr("\n\n".join(filter(None, [
            tr("[บันทึกไม่สำเร็จ]") + " " + tr(safefile.why(e)), tr("ไฟล์เดิมไม่เปลี่ยน และงานที่แก้ยังอยู่ครบในโปรแกรม"), hint and tr(hint)]))))

    def _may_overwrite(self, st: DocTab) -> str:
        """ก่อนบันทึกทับไฟล์เดิม: '' = ทับได้เลย, 'gone' = ไฟล์เดิมหายไป (สร้างใหม่ได้), 'over' = ผู้ใช้สั่งทับ, 'new' = บันทึกเป็นไฟล์ใหม่, 'no' = ยกเลิก."""
        state = safefile.changed(st.path, st.disk, st.digest); why = []
        if state == "changed":
            when = safefile.stamp(st.path); when = time.strftime("%d/%m/%Y %H:%M", time.localtime(when[0] / 1e9)) if when else "-"
            why.append(tr("[มีคนแก้ไฟล์นี้] หลังจากที่คุณเปิด มีคนอื่นหรือโปรแกรมอื่นบันทึกไฟล์นี้") + f" ({when})\n" + tr("บันทึกทับ = สิ่งที่เขาแก้จะหายไป"))
        if st.signed:
            why.append(tr("[มีลายเซ็นดิจิทัล] บันทึกทับ = ลายเซ็นจะใช้ไม่ได้ ผู้รับจะเห็นว่าเอกสารถูกแก้หลังเซ็น"))
        if not why:
            return state
        m = QMessageBox(QMessageBox.Warning, APP_NAME, tr(f"{st.path.name}\n\n" + "\n\n".join(why)))
        new = m.addButton(tr("บันทึกเป็นไฟล์ใหม่"), QMessageBox.AcceptRole); over = m.addButton(tr("บันทึกทับ"), QMessageBox.DestructiveRole)
        no = m.addButton(tr("ยกเลิก"), QMessageBox.RejectRole); m.setDefaultButton(new); m.setEscapeButton(no); self._ask(m)
        return "new" if m.clickedButton() is new else "over" if m.clickedButton() is over else "no"

    def save(self):
        if not self.doc:
            return
        if not self.path:
            return self.save_as()
        st = self.cur; st.viewer.finish_inline()
        if st.signed and not st.dirty:
            return self.state_label.setText(tr("[ไม่ได้บันทึก] ยังไม่ได้แก้อะไร จึงไม่เขียนทับ เพื่อให้ลายเซ็นดิจิทัลยังใช้ได้"))
        how = self._may_overwrite(st)
        if how == "new":
            return self.save_as()
        if how == "no":
            return self.state_label.setText(tr("[ยังไม่ได้บันทึก] ยกเลิกแล้ว — ไฟล์เดิมไม่เปลี่ยน"))
        try:
            done = self._write(str(self.path)); st.signed = False
        except Exception as e:
            return self._save_failed(e, "ลองใช้ 'บันทึกเป็น…' เก็บไว้ที่อื่นก่อน")
        self._saved(str(self.path), done, "ไฟล์เดิมถูกย้ายหรือลบไปแล้ว จึงสร้างใหม่ที่เดิม" if how == "gone" else "")

    def save_all(self):
        """บันทึกทุกแท็บที่แก้ไว้. ไฟล์ที่ผู้ใช้ต้องตัดสินใจ (ยังไม่มีชื่อ มีลายเซ็น มีคนอื่นแก้) = เปิดแท็บนั้นแล้วถามทีละไฟล์."""
        self.viewer.finish_inline(); todo = [st for st in self._states() if st.dirty]
        if not todo:
            return self.state_label.setText(tr("[ไม่มีอะไรต้องบันทึก] ทุกแท็บบันทึกแล้ว"))
        back = self.viewer; ok, bad, held = self._save_quiet(todo); left = [st for st, _e in bad]
        for st in held:
            self.tabs.setCurrentWidget(st.viewer); self.save()
            ok, left = (ok + 1, left) if not st.dirty else (ok, left + [st])
        self.tabs.setCurrentWidget(back); self._update_ui()
        names = [st.path.name if st.path else tr("ไม่มีชื่อ") for st in left]
        self.state_label.setText(tr(f"[บันทึกแล้ว] {ok} ไฟล์" if not left else f"[เตือน] บันทึกได้ {ok} ไฟล์ ยังไม่ได้บันทึก {len(left)} ไฟล์: {', '.join(names)}"))
        if bad:
            QMessageBox.warning(self, APP_NAME, tr(tr("[บันทึกไม่สำเร็จ] ไฟล์เดิมไม่เปลี่ยน และงานที่แก้ยังอยู่ในโปรแกรม:") + "\n\n"
                                + "\n".join(f"{st.path.name} — {tr(safefile.why(e))}" for st, e in bad)))

    def save_as(self):
        """แท็บนี้กลายเป็นไฟล์ใหม่ (ต้นฉบับอยู่บนดิสก์เหมือนเดิม)."""
        if self.doc:
            self.viewer.finish_inline()
            self._save_new("บันทึกเป็น", str(self.path.with_name(self.path.stem + "_edit.pdf")) if self.path else "", self.save)

    def save_another(self):
        """บันทึกเป็นอีกไฟล์: งานที่แก้เก็บลงไฟล์ใหม่ แล้วเปิดคู่กับต้นฉบับที่ยังไม่ถูกแก้ (กรอกแบบฟอร์มเดิมใบต่อไปได้เลย).
        แท็บที่แก้อยู่กลายเป็นไฟล์ใหม่ทั้งแท็บ (ประวัติเลิกทำตามไป) ต้นฉบับอ่านใหม่จากดิสก์มาแทรกที่เดิม: อ่านไม่ได้ งานก็อยู่ครบในไฟล์ใหม่แล้ว."""
        if not self.doc:
            return
        st, v = self.cur, self.viewer; v.finish_inline()
        src, pw, was, edited = st.path, st.disk_pw, (st.disk, st.digest), st.dirty; at = self.tabs.indexOf(v); look = v.fit or v.zoom, v.current, v._view_at()

        def itself():
            QMessageBox.warning(self, APP_NAME, tr("[ยังไม่ได้บันทึก] นี่คือชื่อของต้นฉบับ — ตั้งชื่ออื่น ต้นฉบับจะได้ไม่ถูกทับ"))
        note = self._save_new("บันทึกเป็นอีกไฟล์", str(self._free_name(src, st.copies_to)) if src else "", itself)
        if note is None:
            return
        told = [f"[บันทึกแล้ว] {st.path.name}"] + ([note] if note else []); state = safefile.changed(src, *was) if src else ""
        if src is None:
            told.append("งานนี้ยังไม่เคยเป็นไฟล์ จึงไม่มีต้นฉบับให้เปิดคู่")
        elif state == "gone":
            told.append(f"เปิดต้นฉบับ {src.name} คู่กันไม่ได้: ไฟล์ถูกย้าย ลบ หรือไดรฟ์ไม่ได้เชื่อมต่อ")
        else:
            self.load(str(src), at, pw, again=True); new = self.cur
            if new is st:                       # อ่านไม่ได้ / ไม่ใส่รหัส: เหตุบอกไปแล้ว
                told.append(f"เปิดต้นฉบับ {src.name} คู่กันไม่ได้")
            else:
                new.copies_to = st.path.parent; self._look_like(new.viewer, *look)
                told[0] = f"[บันทึกแล้ว] {st.path.name} อยู่แท็บถัดไป"
                told.append(f"แท็บนี้คือ {src.name} ฉบับล่าสุดที่คนอื่นบันทึกไว้" if state == "changed" else
                            f"แท็บนี้คือ {src.name} ที่ยังไม่ถูกแก้" if edited else f"แท็บนี้คือ {src.name} ตามที่บันทึกไว้ล่าสุด")
                if new.dirty:                   # ไฟล์เสียที่ซ่อมใหม่ / กู้รูปใหม่: คำเตือนนั้นยังต้องเห็น
                    told.append(self.state_label.text())
        self._update_ui(); self.state_label.setText(" • ".join(tr(t) for t in told))

    @staticmethod
    def _free_name(src: Path, folder: Path | None) -> Path:
        """ชื่อที่เสนอให้: ชื่อเดิม_2.pdf หรือเลขถัดไปที่ยังไม่มีไฟล์."""
        folder = folder if folder is not None and os.path.isdir(folder) else src.parent
        names = (folder / f"{src.stem}_{n}.pdf" for n in range(2, 100))
        return next((p for p in names if not os.path.exists(p)), folder / f"{src.stem}_new.pdf")

    def _look_like(self, v, zoom, page, at):
        """ให้จออยู่หน้า/ซูม/ตำแหน่งเดียวกับที่ดูอยู่ก่อนหน้า."""
        def back():
            if v.state is not None and v.pages:
                same = at[0] < len(v.pages) and abs(v.pages[at[0]].height() - at[2]) <= 1       # หน้าขนาดเดิม: ตรงจุดเดิมพอดี
                v._view_back(at) if same else v.goto(min(page, len(v.pages) - 1))
        v.set_zoom(zoom); back(); QTimer.singleShot(0, v, back)

    def _save_new(self, title: str, default: str, itself) -> str | None:
        """ถามชื่อ แล้วเขียนแท็บนี้ลงไฟล์ใหม่. คืนหมายเหตุ ('' = ไม่มี) หรือ None = ไม่ได้บันทึก. itself() = ผู้ใช้เลือกไฟล์ของแท็บนี้เอง."""
        st = self.cur
        f = ask_pdf_name(self, title, default)
        if not f:
            return None
        if self.path and safefile.same(f, self.path):          # เลือกไฟล์เดิม
            itself(); return None
        if any(s.path and s is not st and safefile.same(s.path, f) for m in _live_windows() for s in m._states()):
            QMessageBox.warning(self, APP_NAME, tr("[ยังไม่ได้บันทึก] ไฟล์ชื่อนี้เปิดอยู่ในโปรแกรม — ตั้งชื่อใหม่ หรือปิดไฟล์นั้นก่อน")); return None
        note, same = "", None
        try:
            if st.signed and not st.dirty:                  # ไม่ได้แก้: คัดลอกไฟล์เดิมทั้งไฟล์ ลายเซ็นจึงยังใช้ได้
                with contextlib.suppress(OSError):
                    same = self.path.read_bytes()
            if same is not None and safefile.digest(same) == st.digest:
                done = safefile.put(f, same)
            else:
                note = "ลายเซ็นดิจิทัลในไฟล์ใหม่ใช้ไม่ได้ เพราะเอกสารถูกแก้" if st.signed else ""
                done = self._write(f); st.signed = False
        except Exception as e:
            self._save_failed(e); return None
        self.path = Path(f)
        self._saved(f, done, note)
        return note

    def _saved(self, f, digest=None, note=""):
        self.dirty = False
        st = self.cur; st.disk, st.digest = recovery.stamp(f), digest; self._remember(f)
        self.log(TAG_OK, f"บันทึกแล้ว: {f} ({(st.disk or (0, 0))[1] / 1024:,.0f} KB)")
        self.state_label.setText(tr(f"[บันทึกแล้ว] {Path(f).name}") + (f" — {tr(note)}" if note else ""))
        self._update_ui()

    def _confirm_discard(self):
        if not self.dirty:
            return True
        name = self.path.name if self.path else tr("ไม่มีชื่อ")          # ปิดหลายแท็บ: ต้องรู้ว่าถามถึงไฟล์ไหน
        r = QMessageBox.question(self, APP_NAME, f"{name}\n\n" + tr("ยังไม่ได้บันทึกการเปลี่ยนแปลง\nต้องการบันทึกก่อนหรือไม่?"),
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            self.save()
            return not self.dirty
        return r == QMessageBox.Discard

    def set_language(self, code):
        if code == i18n.LANG:
            return
        i18n.set_lang(code)
        r = QMessageBox.question(self, APP_NAME, tr("ต้องเปิดโปรแกรมใหม่เพื่อเปลี่ยนภาษา — เปิดใหม่เลยไหม?\n"
                                 "Restart PDFThai now to change the language?"))
        if r == QMessageBox.Yes:
            self._restart = True
            self.close()

    def closeEvent(self, e):
        if self.busy_active() and self.busy.modal:     # OCR ทั้งเอกสาร/แปลงรูปกำลังทำงาน: ปิดตอนนี้โปรแกรมจะล้ม
            e.ignore(); self._restart = False
            self.busy.detail.setText(tr("กำลังแทนที่ — รอให้เสร็จก่อน แล้วค่อยปิดโปรแกรม" if self.finder.busy else "กำลังอ่าน OCR — กด 'ยกเลิก' ก่อน แล้วค่อยปิดโปรแกรม"))
            return
        if self.cur:
            self.viewer.finish_inline()
        if not self._confirm_all():
            e.ignore(); self._restart = False; return
        for st in self._states():      # ถามบันทึกครบแล้ว: สำเนาสำรองหมดหน้าที่
            st.drop_backup(); st.rec_saved = None
        self._backup_timer.stop()
        others = _live_windows(exclude=self)
        restart = getattr(self, "_restart", False)
        files_all = []
        if restart:   # เปิดโปรแกรมใหม่ = ปิดทุกหน้าต่าง (ถามบันทึกทีละหน้าต่าง) แล้วเปิดไฟล์ทั้งหมดคืน
            for o in others:
                files_all += [str(o.tabs.widget(i).state.path) for i in range(o.tabs.count()) if o.tabs.widget(i).state.path]
                if not o.close():
                    e.ignore(); self._restart = False; return
            others = []
        e.accept()
        w, self._auto_ocr_worker = getattr(self, "_auto_ocr_worker", None), None
        if w is not None:     # ปิดระหว่างอ่าน OCR: ทิ้งผล แต่รอ thread จบก่อนออก (ทำลาย thread ที่ยังวิ่ง = โปรแกรมล้ม)
            w.cancelled, w.show_card = True, None
            w.done.disconnect()
            w.job.stop()
            w.wait(8000)
        if not others:
            for c in list(_COMPARE):     # หน้าต่างหลักปิดหมด = ปิดโปรแกรม
                c.close()
        if others:    # ยังมีหน้าต่างอื่นเปิดอยู่: ส่งต่อหน้าที่ (ติดตั้งอัปเดตตอนปิด) ให้หน้าต่างที่เหลือ
            heir = others[0]
            if getattr(self, "_install_on_exit", False):
                heir._install_on_exit = True; heir.upd_rel = self.upd_rel
            if getattr(self, "ipc", None) is not None:       # ช่องรับไฟล์ที่ดับเบิลคลิกใน Explorer
                self.ipc.newConnection.disconnect(); self.ipc.setParent(heir)
                heir.ipc, self.ipc = self.ipc, None
                heir.ipc.newConnection.connect(heir._ipc_receive)
            self._release()
            for o in others:
                o._update_ui()               # แผงค้นหาของหน้าต่างอื่นเลิกแสดงไฟล์ในหน้าต่างนี้
            return
        if getattr(self, "ipc", None) is not None:   # เลิกรับไฟล์ก่อน ไม่งั้นไฟล์ที่ดับเบิลคลิกตอนนี้ถูกส่งมาที่ตัวที่กำลังปิด แล้วไม่เปิด
            self.ipc.close()
        from core import single
        single.leave()
        waiting, _WAITING[:] = _WAITING[:], []       # ไฟล์ที่รอเปิดอยู่ตอนถาม 'บันทึกก่อนปิดไหม': ผู้ใช้ยังอยากดู เปิดโปรแกรมใหม่ให้
        update = getattr(self, "_install_on_exit", False)
        if waiting and update:
            with contextlib.suppress(OSError):
                (app_dir() / REOPEN_FILE).write_text(json.dumps(waiting), encoding="utf-8")
        if restart or waiting and not update:
            from PySide6.QtCore import QProcess
            files = [str(self.tabs.widget(i).state.path) for i in range(self.tabs.count())
                     if restart and self.tabs.widget(i).state.path] + files_all + waiting
            args = files if getattr(sys, "frozen", False) else [str(Path(__file__).resolve())] + files
            QProcess.startDetached(sys.executable, args)
        if update:
            from core.updater import apply_and_restart
            apply_and_restart(restart=bool(waiting))

    def set_default_pdf(self):
        from core import winassoc
        if not winassoc.available():
            QMessageBox.information(self, APP_NAME, tr("ใช้ได้เฉพาะ PDFThai.exe บน Windows")); return
        try:
            winassoc.register()
        except Exception as e:
            self.log(TAG_ERR, f"ลงทะเบียนโปรแกรมเปิด PDF ไม่สำเร็จ: {e}")
            QMessageBox.warning(self, APP_NAME, tr(f"ลงทะเบียนไม่สำเร็จ (เครื่ององค์กรอาจล็อกไว้):\n{e}")); return
        self.log(TAG_OK, "ลงทะเบียน PDFThai เป็นตัวเลือกเปิดไฟล์ PDF แล้ว (คลิกขวาไฟล์ → Open with → PDFThai)")
        if winassoc.is_default():
            QMessageBox.information(self, APP_NAME, tr("PDFThai เป็นโปรแกรมเปิดไฟล์ PDF อยู่แล้ว")); return
        QMessageBox.information(
            self, APP_NAME,
            tr("Windows ไม่ให้โปรแกรมตั้งตัวเองเป็นโปรแกรมหลัก — ต้องกดเลือกเองครั้งเดียว:\n\n"
            "1. หน้า Settings จะเปิดขึ้นมา\n"
            "2. ที่ .pdf กดแล้วเลือก PDFThai\n\n"
            "เสร็จแล้วไฟล์ PDF ทุกไฟล์จะเป็นไอคอน PDFThai และดับเบิลคลิกจะเปิดเป็นแท็บในโปรแกรมนี้\n"
            "(ถ้าองค์กรล็อกโปรแกรมเปิด PDF ไว้ จะเปลี่ยนไม่ได้ — ใช้ คลิกขวา → Open with → PDFThai แทน)"))
        winassoc.open_settings()

    def _ipc_receive(self):
        """มีคนดับเบิลคลิกไฟล์ PDF ขณะโปรแกรมเปิดอยู่: เปิดเป็นแท็บใหม่ในหน้าต่างที่ใช้ล่าสุด
        (หน้าต่างนี้อาจถูกปิดไปแล้วถ้ามีหน้าต่างที่แยกออกมายังเปิดอยู่)."""
        from core import single
        files = single.read(self.ipc)
        aw = QApplication.activeWindow()
        live = _live_windows()
        target = aw if aw in live else (live[-1] if live else self)
        if not target.isVisible():
            target.show()
        if files and _asking():         # กำลังถามอะไรอยู่: คำตอบต้องลงไฟล์ที่ถาม ไม่ใช่ไฟล์ที่เพิ่งเข้ามา
            _WAITING.extend(files); _when_free(target._open_waiting)
            target.state_label.setText(tr(f"[รอเปิด] {', '.join(Path(f).name for f in files)} จะเปิดให้เองเมื่อตอบหน้าต่างที่ถามอยู่ หรืองานที่ทำอยู่เสร็จ"))
            return target._come_front()
        for f in files:
            target = target.load(f) or target
        target._come_front()

    def _come_front(self):
        onscreen.unfold(self)
        self.raise_(); self.activateWindow()

    @staticmethod
    def _open_waiting():
        files, _WAITING[:] = _WAITING[:], []
        live = _live_windows()
        if files and live:
            aw = QApplication.activeWindow(); w = aw if aw in live else live[-1]
            for f in files:
                w = w.load(f) or w
            w._come_front()

    def compare_files(self):
        """หน้าต่างเปรียบเทียบ 2 ไฟล์. เปิดอยู่ 2 แท็บพอดี = เทียบให้ทันที (แท็บซ้าย = เดิม, ขวา = ใหม่)."""
        from core.compare_ui import CompareWindow
        name = lambda st: st.path.name if st.path else tr("ไม่มีชื่อ")
        w = CompareWindow(lambda: [(name(st), st) for m in _live_windows() for st in m._states() if st.doc], self.tessdata, self.tess_exe, self.windowIcon())
        _COMPARE.append(w); w.closed.connect(lambda x: x in _COMPARE and _COMPARE.remove(x))
        sts = [st for st in self._states() if st.doc]
        if len(sts) == 2:
            w.set_tab(0, sts[0], name(sts[0])); w.set_tab(1, sts[1], name(sts[1]))
        elif self.cur and self.doc:
            w.set_tab(1, self.cur, name(self.cur))
        onscreen.like(w, self)
        w.showMaximized() if self.isMaximized() else w.show()
        QTimer.singleShot(0, w._stale)
        return w

    def show_props(self):
        m = self.doc.metadata or {}
        on_disk = recovery.stamp(self.path) if self.path else None
        size = f"{on_disk[1] / 1024:,.0f} KB" if on_disk else "-"
        fonts = sorted({f[3] for p in self.doc for f in p.get_fonts()})
        r = self.doc[0].rect
        QMessageBox.information(self, tr("คุณสมบัติเอกสาร"), tr("\n".join([
            f"ไฟล์: {self.path or '-'}", f"ขนาดไฟล์: {size}", f"จำนวนหน้า: {self.doc.page_count}",
            f"ขนาดหน้าแรก: {r.width * 25.4 / 72:.0f} × {r.height * 25.4 / 72:.0f} มม.",
            f"ชื่อเรื่อง: {i18n.own(m.get('title') or '-')}", f"ผู้สร้าง: {i18n.own(m.get('author') or '-')}",
            f"สร้างด้วย: {m.get('creator') or '-'} / {m.get('producer') or '-'}",
            f"PDF เวอร์ชัน: {m.get('format') or '-'}", f"เข้ารหัส: {'ใช่' if self.security else 'ไม่'}",
            f"ฟอนต์ ({len(fonts)}): " + (", ".join(fonts[:12]) + (" …" if len(fonts) > 12 else "")),
        ])))

    # ------------------------------------------------------------ pages
    def _go_page(self, i: int):
        """ไปหน้า i แล้วบอกว่าอยู่หน้าไหน (กดแล้วไม่เงียบ แม้อยู่หน้านั้นอยู่แล้ว)."""
        n = self.doc.page_count
        if not 0 <= i < n:
            self._show_page_no()
            return self.state_label.setText(tr(f"[ไม่มีหน้า {i + 1}] ไฟล์นี้มี {n} หน้า"))
        self.viewer.goto(i); self._show_page_no()
        self.state_label.setText(tr(f"[ไปหน้า] {i + 1} / {n}"))

    def _show_page_no(self):
        self.page_spin.setValue(self.viewer.current + 1)

    def ask_page(self):
        """Ctrl+G: พิมพ์เลขหน้าในช่องที่แถบล่าง (ไม่มีหน้าต่างเด้ง)."""
        self.viewer.finish_inline(); self._show_page_no()
        self.page_spin.setFocus(Qt.ShortcutFocusReason); self.page_spin.selectAll()
        self.state_label.setText(tr(f"[ไปหน้าที่…] พิมพ์เลขหน้า 1-{self.doc.page_count} ในช่องที่แถบล่าง แล้วกด Enter"))

    def _page_typed(self, i: int):
        if self.cur:
            self._go_page(i - 1); self.viewer.setFocus()

    def _page_left(self, i: int):
        """คลิกที่อื่นหลังพิมพ์เลขหน้า: ไปหน้านั้น. ไม่ได้เปลี่ยนเลข = หน้าอยู่ที่เดิม ไม่เด้งไปหัวหน้า."""
        if self.cur and i != self.viewer.current + 1:
            self._go_page(i - 1)

    def _step_page(self, d: int):
        i = self.viewer.current + d
        if 0 <= i < self.doc.page_count:
            self.viewer.goto(i)
        else:
            self.state_label.setText(tr("[หน้าแรก] ไม่มีหน้าก่อนหน้านี้แล้ว" if d < 0 else "[หน้าสุดท้าย] ไม่มีหน้าถัดไปแล้ว"))

    def _target_pages(self):
        sel = self.thumbs.selected_pages()
        return sel if sel else [self.viewer.current]

    def rotate(self, deg):
        self._rotate_pages(self._target_pages(), deg)

    def _rotate_pages(self, pages, deg):
        if not self._attempt("หมุนหน้า", lambda: [self.doc[i].set_rotation((self.doc[i].rotation + deg) % 360) for i in pages])[0]:
            return
        self._changed(f"หมุน{'ขวา' if deg > 0 else 'ซ้าย'} หน้า {self._fmt(pages)}", rebuild=False, pages=pages)
        self.viewer.relayout()   # ขนาดหน้าเปลี่ยน (แนวตั้ง/แนวนอน) — ภาพย่อและที่เลือกไว้คงอยู่

    def _rotate_from_thumb(self, row, deg):
        """ปุ่มหมุนบนภาพย่อ: ถ้าหน้านั้นอยู่ในกลุ่มที่เลือกไว้ หมุนทั้งกลุ่ม ไม่งั้นหมุนหน้าเดียว."""
        sel = self.thumbs.selected_pages()
        self._rotate_pages(sel if row in sel else [row], deg)

    def delete_pages(self):
        pages = self._target_pages()
        if len(pages) >= self.doc.page_count:
            QMessageBox.warning(self, APP_NAME, tr("ลบทุกหน้าไม่ได้ ต้องเหลืออย่างน้อย 1 หน้า")); return
        box = QMessageBox(QMessageBox.Warning, tr("ลบหน้า"),
                          tr(f"ลบหน้า {self._fmt(pages)} ({len(pages)} หน้า) ออกจากไฟล์นี้?") + "\n\n"
                          + tr("เลิกทำได้ด้วย Ctrl+Z (ก่อนบันทึก)"), parent=self)
        b_del = box.addButton(tr("ลบหน้า"), QMessageBox.DestructiveRole)
        b_no = box.addButton(tr("ยกเลิก"), QMessageBox.RejectRole)
        box.setDefaultButton(b_no)   # กด Enter เผลอ = ไม่ลบ
        again = QShortcut(QKeySequence(Qt.Key_Delete), box, b_del.click)   # กด Delete อีกครั้ง = ยืนยัน
        again.setAutoRepeat(False)       # กดค้างไว้ไม่นับ (กันลบเผลอ)
        box.setInformativeText(tr("กด Delete อีกครั้ง = ลบ • Esc = ยกเลิก"))
        self._ask(box)
        if box.clickedButton() is not b_del:
            return
        self.viewer.finish_inline()      # พิมพ์ค้างอยู่: เก็บก่อน (ไม่งั้นข้อความไปลงหน้าผิดหลังเลขหน้าเลื่อน)
        self._snapshot()
        data = self.cur.history[-1]["data"]
        try:
            self.cur.doc, why = remove_pages(self.doc, pages, data)      # ตรวจผลทุกครั้ง ไม่สำเร็จ = เปลี่ยนวิธี
            self.viewer.new_keys = [k for i, k in enumerate(self.viewer.page_keys) if i not in set(pages)]     # วิธีสำรองให้เลขวัตถุชุดใหม่
        except Exception as e:
            self._rollback()
            self.log(TAG_ERR, f"ลบหน้าไม่สำเร็จ: {e}")
            QMessageBox.critical(self, APP_NAME, tr(f"ลบหน้าไม่สำเร็จ:\n{e}")); return
        for w in why:
            self.log(TAG_WARN, f"ลบหน้าแบบปกติไม่ได้ ({w}) — ใช้วิธีสำรอง")
        self.viewer._current = min(pages[0], self.doc.page_count - 1)     # ดูต่อที่เดิม ไม่เด้งไปหน้า 1
        self._changed(f"ลบหน้า {self._fmt(pages)}")
        # บอกผลเป็นข้อความตรงที่ผู้ใช้มอง: หน้าถัดไปอาจหน้าตาเหมือนหน้าที่ลบ (ต้นฉบับ/สำเนา) ดูจากภาพย่อไม่รู้ว่าลบแล้ว
        n = self.doc.page_count
        self.state_label.setText(tr(f"[ลบแล้ว] หน้า {self._fmt(pages)} — เหลือ {n} หน้า • กด Delete อีก = ลบหน้าที่กำลังดู • Ctrl+Z = เลิกทำ"))
        self.page_head.say(tr(f"[ลบแล้ว] เหลือ {n}"))          # หัวแถบไม่ดันแถบหน้าให้กว้าง (หน้ากระดาษจะขยับ)
        self.thumbs.setCurrentRow(self.viewer._current, QItemSelectionModel.NoUpdate)
        self.thumbs.scrollToItem(self.thumbs.currentItem(), QAbstractItemView.PositionAtCenter)
        self.thumbs.setFocus()           # กด Delete / ลูกศร ต่อได้เลย ไม่ต้องคลิกแถบหน้าใหม่

    def insert_blank(self):
        i, n = self.viewer.current, self.doc.page_count
        r = self.doc[i].rect
        if self._attempt("แทรกหน้าว่าง", lambda: self.doc.new_page(i + 1, width=r.width, height=r.height), n + 1)[0]:
            self._changed(f"แทรกหน้าว่างหลังหน้า {i + 1}")

    def reorder_pages(self, order):
        moved = [p for p in getattr(self.thumbs, "moved_pages", []) if p in order]
        self.thumbs.moved_pages = []
        if not self._attempt("เรียงหน้า", lambda: select_pages(self.doc, order), len(order))[0]:
            return
        if moved:
            new = [order.index(p) for p in moved]
            self._changed(f"ย้ายหน้า {self._fmt(moved)} ไปเป็นหน้า {self._fmt(new)}")
            th = self.thumbs
            th.clearSelection()
            for i in new:
                if 0 <= i < th.count():
                    th.item(i).setSelected(True)
            if 0 <= new[0] < th.count():
                th.scrollToItem(th.item(new[0]))
                self.viewer.goto(new[0])
        else:
            self._changed("เรียงหน้าใหม่แล้ว")

    def extract_pages(self):
        self.viewer.finish_inline()      # พิมพ์ค้างอยู่: ไฟล์ที่แยกออกไปต้องมีข้อความนั้นด้วย
        pages = self._target_pages()
        default = str(self.path.with_name(f"{self.path.stem}_p{pages[0] + 1}-{pages[-1] + 1}.pdf")) if self.path else ""
        f = ask_pdf_name(self, "แยกหน้าเป็นไฟล์ใหม่", default)
        if not f:
            return

        def write():
            out = copy_pages(self.doc, pages)
            if out.page_count != len(pages):
                raise ValueError(tr(f"ได้ {out.page_count} หน้า แต่ควรได้ {len(pages)} หน้า"))
            safefile.put(f, out.tobytes(garbage=4, deflate=True))
        if self._exported(f, write):
            self.log(TAG_OK, f"แยกหน้า {self._fmt(pages)} ไปที่ {f}" + (" — ไฟล์ใหม่ไม่มีรหัสผ่าน" if self.security else ""))

    def _append_files(self, doc, files, at=None) -> int:
        """ต่อไฟล์ PDF/รูปเข้า doc. คืนจำนวนหน้าที่เพิ่ม. ไฟล์ที่เข้าไม่ได้/หน้าไม่ครบต้องบอกบนจอ (เอกสารขาดไปโดยไม่รู้ตัวอันตรายกว่ารวมไม่ได้)."""
        added, skipped, short, start = 0, [], [], doc.page_count
        for f in files:
            name = Path(f).name
            if Path(f).suffix.lower() in pagetools.IMAGE_EXT:
                bad: list[str] = []
                src, log = pagetools.images_to_pdf([f], "A4", 14, bad)
                if not src.page_count:
                    self.log(TAG_ERR, log[0] if log else f"ข้ามไฟล์ {name}"); skipped.append(name); continue
                short += bad                 # TIFF หลายหน้าที่เสียบางหน้า
            else:
                res = open_pdf(f); src = res.doc
                if src is not None and src.needs_pass:
                    QApplication.setOverrideCursor(Qt.ArrowCursor)
                    pw = ask_password(self, src, name)
                    QApplication.restoreOverrideCursor()
                    if pw is None:
                        self.log(TAG_ERR, f"ข้ามไฟล์ {name}: รหัสผ่านไม่ถูกต้อง"); skipped.append(name); continue
                    src = unlock(res)
                if src is None or src.page_count == 0:
                    self.log(TAG_ERR, f"ข้ามไฟล์ {name}: {res.why or 'เปิดไม่ได้'}"); skipped.append(name); continue
                if res.repaired:
                    self.log(TAG_WARN, f"{name} เสีย — ซ่อมก่อนรวม")
                if res.lost or res.unsure:
                    short.append(f"{name}: " + tr(f"กู้ได้ {res.pages} จาก {res.pages + res.lost} หน้า" if res.lost else f"กู้ได้ {res.pages} หน้า ไม่รู้ว่าเดิมมีกี่หน้า"))
            if src.is_pdf:                   # เหมือนตอนเปิดไฟล์: ตัวอักษรที่ถอดเพี้ยน
                try:
                    from core.textfix import fix_document
                    fix_document(src)
                except Exception as e:
                    self.log(TAG_WARN, f"ซ่อมชั้นข้อความไม่สำเร็จ: {e}")
            insert_file(doc, src, -1 if at is None else at + added)
            added += src.page_count
            if doc.page_count != start + added:
                raise ValueError(f"{name}: " + tr(f"ได้ {doc.page_count - start} หน้า แต่ควรได้ {added} หน้า"))
        msg = [tr(f"[ไม่ได้รวม {len(skipped)} ไฟล์] เปิดไม่ได้หรือรหัสผ่านไม่ถูกต้อง:") + "\n\n" + "\n".join(skipped)] if skipped else []
        if short:
            msg.append(tr("[หน้าไม่ครบ] ไฟล์เสีย หน้าที่เหลือกู้ไม่ได้ ตรวจกับต้นฉบับ:") + "\n\n" + "\n".join(short))
        if msg:
            QApplication.setOverrideCursor(Qt.ArrowCursor)
            QMessageBox.warning(self, APP_NAME, tr("\n\n".join(msg)))
            QApplication.restoreOverrideCursor()
        return added

    def _merge(self, files, at=None):
        def add():
            fix_tree(self.doc)
            return self._append_files(self.doc, files, at)
        ok, added = self._attempt("เพิ่มหน้า", add)
        if not ok:
            return
        if not added:                    # เข้าไม่ได้สักไฟล์ (บอกในกล่องแล้ว): ไฟล์ไม่เปลี่ยน ไม่ทิ้งขั้นว่างไว้ในประวัติ
            self.history.pop()
            return self.state_label.setText(tr("[ไม่ได้เพิ่มหน้า] เปิดไฟล์ที่เลือกไม่ได้"))
        self._changed(f"เพิ่ม {added} หน้าจาก {len(files)} ไฟล์")
        if at is not None:                       # วางไฟล์บนแถบหน้า
            self._show_new(at, added)

    def merge_files(self):
        files = dialogs.pick_files(self, "เลือกไฟล์ที่จะรวมต่อท้าย (PDF หรือรูปภาพ)" if self.doc else "เลือกไฟล์ที่จะรวมเป็นไฟล์เดียว (PDF หรือรูปภาพ)",
                                   f"PDF และรูปภาพ (*.pdf {IMAGE_FILTER.split('(')[1][:-1]})")
        if files:
            self._merge(files) if self.doc else self.combine_new(files)

    def combine_new(self, files):
        """ยังไม่เปิดไฟล์: รวมหลายไฟล์เป็นเอกสารใหม่ (ยังไม่บันทึก) ต้นฉบับไม่ถูกแก้. ลำดับ = ชื่อไฟล์ (2 มาก่อน 10)."""
        files = sorted(files, key=lambda f: [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.split(r"([0-9]+)", Path(f).name.lower()) if x])
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            doc = pymupdf.open(); n = self._append_files(doc, files)
        finally:
            QApplication.restoreOverrideCursor()
        if not n:
            return
        self._new_tab("ไม่มีชื่อ")
        self.doc, self.path, self.history, self.security = doc, None, [], None
        self.cur.base_msg = f"รวม {len(files)} ไฟล์ ได้ {n} หน้า"
        self.viewer.hits = []
        self.dirty = True
        self.viewer.set_doc(self.doc); self.thumbs.load(self.doc)
        self.log(TAG_OK, f"รวม {len(files)} ไฟล์ ได้ {n} หน้า — กด 'บันทึก' เพื่อตั้งชื่อไฟล์")
        self.state_label.setText(tr(f"[ใหม่] รวม {len(files)} ไฟล์ เรียงตามชื่อไฟล์ — ยังไม่ได้บันทึก (ลากหน้าในแถบซ้ายเพื่อสลับลำดับ)"))
        self._update_ui()

    def insert_from_file(self):
        f = dialogs.pick_file(self, "แทรกหน้าจากไฟล์")
        if f:
            self._merge([f], at=self.viewer.current + 1)

    def _thumb_menu(self, pos):
        if not self.doc:
            return
        th, m = self.thumbs, chrome.once_menu(self)
        it = th.itemAt(pos)
        n = self.doc.page_count
        pages = self._target_pages()
        m.addAction(tr(f"คัดลอกหน้า {self._fmt(pages)} ({len(pages)} หน้า)") + "\tCtrl+C", self.copy_pages)
        clip = self._pages_clip()
        if clip:
            row = th.row(it) if it else n - 1
            what = f"วาง {clip['n']} หน้า"
            for text, at in ((f"{what} ก่อนหน้า {row + 1}", row), (f"{what} หลังหน้า {row + 1}", row + 1)):
                a = m.addAction(tr(text), lambda at=at: self.paste_pages(at))
                a.setToolTip(clip["name"])
                a.hovered.connect(lambda at=at: self._show_insert_mark(at))     # เส้นดำบอกตำแหน่งที่จะแทรก
        else:
            m.addAction(tr("วางหน้า (ยังไม่ได้คัดลอกหน้า)")).setEnabled(False)
        m.addSeparator()
        for a in (self.a_rot_l, self.a_rot_r, None, self.a_blank, self.a_insert, self.a_extract, None, self.a_delete):
            m.addSeparator() if a is None else m.addAction(a)
        m.setToolTipsVisible(True)
        self._page_menu = m
        m.exec(th.mapToGlobal(pos))
        th._drop_at = None; th.viewport().update()

    def _show_insert_mark(self, at: int):
        th = self.thumbs
        th._drop_kind, th._drop_at = "files", at
        th.viewport().update()

    def _pages_clip(self) -> dict | None:
        """หน้าที่คัดลอกไว้ในคลิปบอร์ด: {n, name, pdf} หรือ None."""
        md = QApplication.clipboard().mimeData()
        if md is None or not md.hasFormat(PAGES_MIME):
            return None
        try:
            head, pdf = bytes(md.data(PAGES_MIME)).split(b"\n", 1)
            return {**json.loads(head), "pdf": pdf}
        except Exception:
            return None

    def copy_pages(self):
        """คัดลอกหน้าที่เลือกในแถบหน้า (เลือกหลายหน้าได้ด้วย Ctrl/Shift) ไว้วางในไฟล์อื่น แท็บอื่น หรือหน้าต่างอื่น."""
        if not self.doc:
            return
        self.viewer.finish_inline()
        pages = self._target_pages()
        out = copy_pages(self.doc, pages)
        head = {"n": len(pages), "name": self.path.name if self.path else tr("ไม่มีชื่อ")}
        md = QMimeData()
        md.setData(PAGES_MIME, json.dumps(head).encode() + b"\n" + out.tobytes(garbage=4, deflate=True))      # 3 ช้ากว่า 4 มาก (หลายร้อยหน้า = เป็นนาที)
        QApplication.clipboard().setMimeData(md)
        self.state_label.setText(tr(f"[คัดลอกแล้ว] หน้า {self._fmt(pages)} ({len(pages)} หน้า) — ไปที่ไฟล์ปลายทาง คลิกขวาที่แถบหน้า → วาง (หรือ Ctrl+V)"))

    def paste_pages(self, at: int | None = None):
        """แทรกหน้าที่คัดลอกไว้ก่อนตำแหน่ง at (ไม่บอก = หลังหน้าที่เลือก/หน้าที่ดูอยู่)."""
        clip = self._pages_clip()
        if not self.doc or not clip:
            return
        self.viewer.finish_inline()
        if at is None:
            at = self._target_pages()[-1] + 1
        try:
            src = pymupdf.open("pdf", clip["pdf"])
            n = src.page_count
        except Exception as e:
            return self.log(TAG_ERR, f"วางหน้าไม่สำเร็จ: {e}")
        self._insert_copied(src, clip["name"], at)

    def _pages_dropped(self, source, at: int):
        """ลากภาพย่อจากอีกหน้าต่างมาวาง = คัดลอกหน้านั้นมาแทรก."""
        win = source.window()
        self.viewer.finish_inline()
        if isinstance(win, MainWindow) and win.doc:
            win.viewer.finish_inline()
        out = copy_pages(source._doc, source.selected_pages())
        name = win.path.name if isinstance(win, MainWindow) and win.path else tr("ไม่มีชื่อ")
        self._insert_copied(pymupdf.open("pdf", out.tobytes()), name, at)

    def _insert_copied(self, src, name: str, at: int):
        n = src.page_count
        if not self._attempt("วางหน้า", lambda: (fix_tree(self.doc), insert_pages(self.doc, src, start_at=at)), self.doc.page_count + n)[0]:
            return
        self._changed(f"วาง {n} หน้าจาก {name} เป็นหน้า {self._fmt(list(range(at, at + n)))}")
        self._show_new(at, n)

    def _show_new(self, at: int, n: int):
        """หน้าที่เพิ่งเข้ามา: เลือกไว้และพาไปดู เห็นทันทีว่าอยู่ตรงไหน (ไม่พาหน้าจอไปด้วย แถบหน้าจะเลื่อนกลับไปหน้าที่ดูอยู่)."""
        th = self.thumbs; th.clearSelection()
        for i in range(at, min(at + n, th.count())):
            th.item(i).setSelected(True)
        if at < th.count():
            th.scrollToItem(th.item(at)); self.viewer.goto(at)

    @staticmethod
    def _fmt(pages):
        return ", ".join(str(p + 1) for p in pages[:10]) + (" …" if len(pages) > 10 else "")

    # ------------------------------------------------------------ comments / edit
    def _on_page_action(self, mode, index, rect):
        if mode.startswith("sel_"):
            return self._sel_action(mode[4:], index, rect)
        if mode.startswith("annot"):
            return self._annot_action(mode, index, *rect)
        if mode in TEXT_MARK_MODES and isinstance(rect, dict):   # ลากเลือกข้อความด้วยเครื่องมือไฮไลต์/ขีดฆ่า/คอมเมนต์
            return self._sel_action(mode, index, rect)
        if mode in ("shapepick", "areapick"):
            return self._area_pick(mode, index, rect)
        if isinstance(rect, tuple) and rect and isinstance(rect[0], areas.Picked):      # หน้าที่หมุนไว้ก็ทำได้เลย ไม่ต้องปรับให้ตรง
            return self._area_action(mode, index, *rect)
        if mode in EDIT_CONTENT and self.doc[index].rotation:
            rect = self._straight(mode, index, rect)
            if rect is None:
                return
        if mode == "level":
            return
        if mode == "paracopy":
            return self._para_copy(index, rect[0])
        if mode == "fillblank":
            return self._fill_blank(index, rect.tl)
        if mode == "drawclick":
            return self._draw_click(index, *rect)
        if mode in ("objocr", "pageocr"):
            objs = [rect[0]] if mode == "objocr" else list(self.viewer.objs_on(index))
            return self._scan_to_text(index, objs)
        if mode == "parmove":
            return self._para_move(index, *rect)
        if mode == "pardelete":
            return self._para_delete(index, *rect)
        if mode == "parsize":
            return self._para_size(index, *rect)
        if mode == "parsizeoff":
            return self.state_label.setText(tr("[ยกเลิกแล้ว] กรอบกลับเป็นขนาดเดิม"))
        if mode == "parsizefail":
            return self.log(TAG_ERR, f"ปรับขนาดกรอบไม่ได้ หน้า {index + 1}: {rect[0]}")
        if mode == "parselect":
            t = rect[0].text.replace("\n", " ")
            return self.state_label.setText(tr(f"[เลือกกล่อง] \"{t[:30]}\" — Delete = ลบ • ลากขอบ = ย้าย • ลากลูกศรกึ่งกลางขอบ = ปรับขนาดกรอบ • คลิกข้างใน = แก้ข้อความ • Esc = เลิกเลือก"))
        if mode in ("objcopy", "objsave"):
            return self._obj_export(mode, index, rect[0])
        if mode == "objpaste":
            return self.paste_image_clipboard(index, rect[1])
        if mode == "objinsert":
            return self.insert_image_file(index, rect[1])
        if mode in ("objmove", "objdelete", "objlayer", "objreplace"):  # ก่อนเปิดหน้า: MuPDF โหลดหน้าใหม่ไม่ได้ถ้ามีตัวอ้างอิงหน้าซ้อน
            return self._obj_action(mode, index, *rect)
        page = self.doc[index]
        if mode == "form":
            return self._fill_field(index, rect.tl)
        if mode == "stamp" and self.stamp_path:
            del page

            def put():
                r = (rect * self._upright(index)).normalize()
                pagetools.place_stamp(self.doc[index], self.stamp_path, r)
            if self._attempt("วางลายเซ็น/ตรายาง", put, self.doc.page_count)[0]:
                self._changed(f"วาง '{self.stamp_path.stem}' หน้า {index + 1}", rebuild=False, pages=[index])
            return
        if mode == "edittext":
            if self.mode != "edittext":          # เมนูคลิกขวาจากเครื่องมือ 'เพิ่มข้อความ'
                self.set_mode("edittext")
            pa = self.viewer.para_at(index, rect.tl)
            if not pa and leaning_text(page, rect.tl):
                self.state_label.setText(tr("[แก้ตรงนี้ไม่ได้] ข้อความตรงนี้ตะแคงอยู่ — กดปุ่มหมุนหน้าให้อ่านตรงก่อน แล้วคลิกแก้ (เสร็จแล้วหมุนกลับได้)"))
                return
            if not pa:
                self.state_label.setText(tr("ไม่พบข้อความตรงนี้ (ถ้าเป็นไฟล์สแกน ให้ทำ OCR ก่อน หรือใช้ 'เพิ่มข้อความ')"))
                return
            return self._start_inline(index, pa)
        if mode == "comment":   # กล่องข้อความ: คลิก/ลากบนหน้า แล้วพิมพ์ในกล่องได้เลย
            del page
            return self._tb_new(index, rect)
        if mode in ("highlight", "underline", "strike"):
            quads, n = self._line_quads(page, rect)
            name = {"highlight": "ไฮไลต์", "underline": "ขีดเส้นใต้", "strike": "ขีดฆ่า"}[mode]
            self._snapshot()
            if quads:
                add = {"highlight": page.add_highlight_annot, "underline": page.add_underline_annot,
                       "strike": page.add_strikeout_annot}[mode]
                a = add(quads)
                a.set_colors(stroke=HL["rgb"] if mode == "highlight" else self.ann_color)
                msg = f"{name} {n} คำ หน้า {index + 1}"
            elif mode == "highlight":  # หน้าสแกน: ไฮไลต์เป็นกรอบ
                a = page.add_rect_annot(rect); a.set_colors(stroke=HL["rgb"], fill=HL["rgb"]); a.set_opacity(0.4)
                msg = f"ไฮไลต์พื้นที่ หน้า {index + 1} (ไม่มีข้อความให้เลือก)"
            else:
                self.history.pop()
                self.state_label.setText(tr("ไม่มีข้อความ — ถ้าเป็นไฟล์สแกน ให้ทำ OCR ก่อน"))
                return
            self._sign(a)
            self._changed(msg, rebuild=False, pages=[index])
        elif mode in DRAW_MODES:
            del page
            return self._draw(index, mode, rect)
        elif mode == "note":
            text, ok = QInputDialog.getMultiLineText(self, tr("โน้ต"), tr("ข้อความโน้ต:"))
            if ok and text.strip():
                self._snapshot()
                a = page.add_text_annot(rect.tl, text, icon="Note")
                self._sign(a)
                self._changed(f"เพิ่มโน้ต หน้า {index + 1}", rebuild=False, pages=[index])
        elif mode == "textbox":
            del page
            return self._at_new(index, rect)
        elif mode == "redact":
            if QMessageBox.warning(self, tr("ปิดทับข้อมูล"),
                                   tr("ข้อความ/ภาพใต้กรอบจะถูกลบออกจากไฟล์อย่างถาวร (ไม่ใช่แค่ทับสีดำ)\n"
                                   "ช่องฟอร์ม คอมเมนต์ และลิงก์ที่แตะกรอบถูกเอาออกด้วย\nดำเนินการต่อ?"),
                                   QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
                return
            del page
            ok, gone = self._attempt("ปิดทับข้อมูล", lambda: black_out(self.doc[index], rect), self.doc.page_count)
            if ok:
                left = gone.pop(LEFT, 0)
                also = ", ".join(f"{tr(k)} {n}" for k, n in gone.items())
                self._changed(tr(f"ปิดทับข้อมูลถาวร หน้า {index + 1}") + (" " + tr(f"(เอาออกด้วยเพราะแตะกรอบ: {also})") if also else ""),
                              rebuild=False, pages=[index])
                if left:
                    self.log(TAG_WARN, f"ปิดทับหน้า {index + 1}: ยังมีรูปวาดที่ยื่นออกนอกกรอบ {left} ชิ้น")
                    QMessageBox.warning(self, APP_NAME, tr(f"[ปิดทับยังไม่หมด] ใต้กรอบยังมีรูปวาด {left} ชิ้นที่ยื่นออกนอกกรอบ (เช่น ลายเซ็น)") + "\n"
                                        + tr("ข้อความ รูป และเส้นใต้กรอบถูกลบแล้ว แต่รูปวาดพวกนี้ยังอยู่ในไฟล์ทั้งชิ้น คนที่เอากรอบดำออกได้จะเห็น\nลากกรอบใหม่ให้คลุมทั้งชิ้น"))

    # ---------------------------------------------------------------- คำสั่งจากแถบเลือกข้อความ
    def _sel_action(self, kind, index, p):
        rects, text, area = p["rects"], p["text"], p["area"]
        short = text.replace("\n", " ")
        short = short[:40] + ("…" if len(short) > 40 else "")
        if kind == "copy":
            if not text:
                return self._sel_action("copyimg", index, p)
            QApplication.clipboard().setText(clip_text(text))
            self.state_label.setText(tr(f"[คัดลอกแล้ว] {len(text)} ตัวอักษร — วางที่อื่นได้ด้วย Ctrl+V"))
            return self.log(TAG_OK, f"คัดลอกข้อความ {len(text)} ตัวอักษร: '{short}'", show=False)
        if kind == "copyimg":
            page = self.doc[index]
            clip = (pymupdf.Rect(area) * page.rotation_matrix).normalize() if area else page.rect      # พิกัดบนจอ (หน้าที่หมุนไว้)
            pix = page.get_pixmap(dpi=200, clip=clip, annots=True)
            img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
            QApplication.clipboard().setImage(img)
            self.state_label.setText(tr(f"[คัดลอกแล้ว] รูปขนาด {pix.width}×{pix.height} พิกเซล — วางที่อื่นได้ด้วย Ctrl+V"))
            return self.log(TAG_OK, f"คัดลอกพื้นที่เป็นรูป หน้า {index + 1} ({pix.width}×{pix.height} พิกเซล)", show=False)
        if kind in ("comment", "note"):
            anchor = (rects[-1] if rects else area) if (rects or area) else None
            if anchor is None:
                return
            return self._comment_box(index, area if not rects else None, rects, text, note=(kind == "note"))
        if not rects:
            if kind == "highlight" and area is not None:   # ไม่มีข้อความ: ไฮไลต์เป็นกรอบ
                return self._on_page_action("highlight", index, area)
            return self.state_label.setText(tr("ไม่มีข้อความที่เลือก — ถ้าเป็นไฟล์สแกน ให้ทำ OCR ก่อน"))
        page = self.doc[index]
        self._snapshot()
        add = {"highlight": page.add_highlight_annot, "underline": page.add_underline_annot,
               "strike": page.add_strikeout_annot}[kind]
        a = add([reading_quad(r, page) for r in rects])
        a.set_colors(stroke=HL["rgb"] if kind == "highlight" else self.ann_color)
        self._sign(a)
        name = {"highlight": f"ไฮไลต์ ({HL['name']})", "underline": "ขีดเส้นใต้", "strike": "ขีดฆ่า"}[kind]
        del a, page
        self._changed(f"{name} หน้า {index + 1}: '{short}'", rebuild=False, pages=[index])

    def _comment_box(self, index, area, rects, text, note=False):
        """คอมเมนต์: ขีดฆ่าข้อความที่เลือก + กล่องข้อความมีเส้นชี้ (พิมพ์ในกล่องบนหน้าเลย ปรับได้เหมือนกล่องคอมเมนต์).
        โน้ต: ไอคอนโน้ตท้ายข้อความ."""
        if not rects and not note:              # หน้าไม่มีข้อความ: กล่องข้อความในกรอบที่ลาก
            return self._tb_new(index, area)
        st, viewer, turned = self.cur, self.viewer, bool(self.doc[index].rotation)
        m = self._begin(index, "เพิ่มคอมเมนต์")
        if m is None:
            return
        rects = [(pymupdf.Rect(r) * m).normalize() for r in rects]
        page = self.doc[index]
        pr = page.rect
        if rects:
            sb = pymupdf.Rect(rects[0])
            for r in rects[1:]:
                sb |= r
        else:
            sb = (pymupdf.Rect(area) * m).normalize()
        short = text.replace("\n", " ")[:40]
        if not note:
            a = page.add_strikeout_annot([r.quad for r in rects])
            a.set_colors(stroke=self.ann_color)
            self._sign(a)
            x = a.xref
            del a, page
            viewer.rerender([index])
            style, wide = self.sc_style or TB.note_style(self.ann_color), min(NOTE_W, max(TB.MIN_W, pr.width - 12))
            room = free_spot(self._taken(self.doc[index]), pr, sb, wide, TB.fit_height("A\nA", wide, style))
            self._tb_open(index, room, style, tip=self._tip_at(sb, room), most=wide,
                          done=lambda ed, t: self._comment_done(st, index, t or "", (ed, room), sb, x, short, note, turned))
            return self.state_label.setText(tr("[พิมพ์อยู่] ขีดฆ่าแล้ว พิมพ์คอมเมนต์ในกล่องได้เลย — ฟอนต์ ขนาด สี กรอบ ปรับที่แผงขวา • คลิกที่อื่น = เสร็จ • ไม่พิมพ์ = ขีดฆ่าอย่างเดียว"))
        del page
        viewer.rerender([index])
        W = 200.0                               # ที่วางกล่องพิมพ์โน้ต: ขอบขวาถ้ามีที่ ไม่งั้นใต้ข้อความ
        if not rects:
            box = pymupdf.Rect(sb) if sb.width >= 60 else pymupdf.Rect(sb.x0, sb.y0, sb.x0 + W, sb.y0 + 60)
        elif pr.x1 - sb.x1 >= W + 24:
            box = pymupdf.Rect(sb.x1 + 18, max(pr.y0 + 4, sb.y0 - 10), sb.x1 + 18 + W, max(pr.y0 + 4, sb.y0 - 10) + 60)
        else:
            x0 = min(max(pr.x0 + 4, sb.x0), pr.x1 - 4 - W)
            y0 = sb.y1 + 14 if sb.y1 + 80 < pr.y1 else sb.y0 - 74
            box = pymupdf.Rect(x0, y0, x0 + W, y0 + 60)
        pw = viewer.pages[index]
        ed = NoteEditor(pw, pw.disp_rect(box), "โน้ต — พิมพ์แล้วกด ตกลง (Ctrl+Enter)")
        viewer.inline = ed
        self.state_label.setText(tr("พิมพ์คอมเมนต์ แล้วกด ตกลง / Ctrl+Enter / คลิกที่อื่น — Esc = ไม่ใส่ข้อความ"))
        ed.done.connect(lambda t: self._comment_done(st, index, t, None, sb, None, short, note, turned))
        ed.cancelled.connect(lambda: self._comment_done(st, index, "", None, sb, None, short, note, turned))

    @staticmethod
    def _taken(page) -> list:
        """กรอบของบรรทัดข้อความ (ทุกทิศ) รูป และคอมเมนต์บนหน้า: กล่องคอมเมนต์ใหม่ไม่ควรบัง."""
        lines: dict = {}
        for x0, y0, x1, y1, _w, bk, ln, _n in page.get_text("words"):
            lines[bk, ln] = lines.get((bk, ln), pymupdf.Rect(x0, y0, x1, y1)) | pymupdf.Rect(x0, y0, x1, y1)
        out = list(lines.values()) + [pymupdf.Rect(b[:4]) for b in page.get_text("blocks") if b[6] == 1]
        return out + [TB.geometry(page, x)[0] if x.type[1] == "FreeText" else pymupdf.Rect(x.rect)
                      for x in page.annots() or [] if x.type[1] in ("FreeText", "Text", "Square", "Circle")]

    @staticmethod
    def _tip_at(sb, box) -> pymupdf.Point:
        """ปลายเส้นชี้ที่ขอบข้อความที่ขีดฆ่า (sb) ด้านที่หันไปหากล่อง."""
        mx, my = (sb.x0 + sb.x1) / 2, (sb.y0 + sb.y1) / 2
        bx = min(max(mx, box.x0 + 6), box.x1 - 6)
        if box.x0 >= sb.x1 or box.x1 <= sb.x0 or box.y0 < sb.y1 and box.y1 > sb.y0:
            return pymupdf.Point(sb.x0 if box.x1 <= sb.x0 else sb.x1, my)
        return pymupdf.Point(bx, sb.y1 if box.y0 >= sb.y1 else sb.y0)

    @staticmethod
    def _ft_size(text, fs=10):
        """ขนาดกล่องคอมเมนต์ (pt) ที่พอดีข้อความ: กว้างสุด 200 pt แล้วตัดบรรทัด."""
        doc = QTextDocument(); f = QFont("Tahoma"); f.setPixelSize(fs); doc.setDefaultFont(f)
        doc.setDocumentMargin(0); doc.setPlainText(text)
        W = min(max(doc.idealWidth() * 1.1 + 16, 70), 200)
        doc.setTextWidth(W - 14)
        return W, doc.size().height() * 1.3 + 12

    # ---------------------------------------------------------------- ย้าย/แก้/ลบ คอมเมนต์ที่มีอยู่
    def _annot_action(self, mode, index, it, dx, dy):
        kind = tr(ann_name(it))
        if mode in ("annotshape", "annotlook"):      # รูปวาด: ขนาด/ปลายเส้น, สี/ความหนา
            page = self.doc[index]
            self._snapshot()
            try:
                if mode == "annotlook":
                    draw.restyle(page, it.xref, *dx)
                elif isinstance(dx, tuple):
                    draw.set_ends(page, it.xref, *dx)
                else:
                    draw.reshape(page, it.xref, dx)
                now = draw.look(page, it.xref)
            except Exception as e:
                del page
                self._rollback()
                return self.log(TAG_ERR, f"ปรับ{kind}ไม่สำเร็จ หน้า {index + 1}: {e}")
            turned = (now.frame * page.rotation_matrix).normalize(); mm = 25.4 / 72
            del page
            if mode == "annotlook":
                name = self._line_color(now.color) or tr("เดิม")
                self._changed(f"เปลี่ยน{kind} หน้า {index + 1}: สี{name} หนา {now.width:g} pt" if now.sized else f"เปลี่ยน{kind} หน้า {index + 1}: สี{name}", rebuild=False, pages=[index])
            else:
                self._changed(f"ปรับขนาด{kind} หน้า {index + 1}: {turned.width * mm:.0f} × {turned.height * mm:.0f} มม.", rebuild=False, pages=[index])
            return self.viewer.select_ann(index, it.xref) if self.viewer.sel_ann != (index, it.xref) else self._tb_sync()
        if mode == "annotcopy":
            return self.copy_annot(index, it)
        if mode == "annotmove":
            dx, dy = on_page(self.doc[index], it.box, dx, dy)
            if not (dx or dy):
                self.viewer.pages[index].update()
                return self.state_label.setText(tr("[ถึงขอบหน้าแล้ว] เลื่อนไปทางนี้ต่อไม่ได้"))
            self._snapshot()
            try:
                x = move_annot(self.doc[index], it.xref, dx, dy)
            except Exception as e:
                self._rollback()
                return self.log(TAG_ERR, f"ย้ายคอมเมนต์ไม่สำเร็จ: {e}")
            self._changed(f"ย้ายคอมเมนต์ ({kind}) หน้า {index + 1}", rebuild=False, pages=[index])
            self.viewer.select_ann(index, x)
            return
        if mode == "annotresize":   # ลากจุดจับกล่องข้อความ: กว้างตามที่ลาก, สูง = ตามที่ลากแต่ไม่น้อยกว่าข้อความ
            rect, turn = dx, TB.turn_of(self.doc, it.xref)
            tall = TB.reading_size(rect, turn)[1]
            h_changed = abs(tall - TB.reading_size(it.box, turn)[1]) > 0.5
            self._snapshot()
            try:
                x = TB.restyle(self.doc[index], it.xref, rect=rect, min_h=tall if h_changed else None)
            except Exception as e:
                self._rollback()
                return self.log(TAG_ERR, f"ปรับขนาดกล่องข้อความไม่สำเร็จ: {e}")
            page = self.doc[index]
            nr = next((TB.geometry(page, a)[0] for a in page.annots() or [] if a.xref == x), rect)
            del page
            mm = 25.4 / 72
            self._changed(f"ปรับขนาดกล่องข้อความ หน้า {index + 1}: {nr.width * mm:.0f} × {nr.height * mm:.0f} มม.",
                          rebuild=False, pages=[index])
            self.viewer.select_ann(index, x)
            return
        if mode == "annotdelete":
            page = self.doc[index]
            xs = group_of(page, it.xref)
            kinds = [annot_name(page, a) for a in page.annots() or [] if a.xref in xs]
            if not kinds:
                return
            self._snapshot()
            delete_group(page, it.xref)   # ขีดฆ่า + กล่องข้อความที่ผูกกัน ลบพร้อมกัน
            del page
            self.viewer.select_ann(None)
            return self._changed(f"ลบคอมเมนต์ ({' + '.join(kinds)}) หน้า {index + 1}", rebuild=False, pages=[index])
        if mode == "annotcolor":
            name, rgb = dx
            page = self.doc[index]
            a = next((x for x in page.annots() or [] if x.xref == it.xref), None)
            if a is None:
                return
            self._snapshot()
            a.set_colors(stroke=rgb); a.update()
            del a, page
            self._changed(f"เปลี่ยนสีไฮไลต์เป็น{name} หน้า {index + 1}", rebuild=False, pages=[index])
            self.viewer.select_ann(index, it.xref)
            return
        if mode == "annotedit" and it.kind == "FreeText" and TB.get_style(self.doc, it.xref):
            return self._tb_edit(index, it)
        if mode == "annotedit":   # พิมพ์แก้บนหน้า ตรงกล่องเดิม
            viewer, st = self.viewer, self.cur
            pw = viewer.pages[index]
            r = pw.disp_rect(it.box)
            if it.kind != "FreeText":              # โน้ต ฯลฯ: พิมพ์ใต้ไอคอน
                r = QRectF(r.left(), r.bottom(), 200 * viewer.zoom, 60 * viewer.zoom)
            ed = NoteEditor(pw, r, "แก้คอมเมนต์ — พิมพ์แล้วกด ตกลง (Ctrl+Enter)", it.content)
            viewer.inline = ed
            ed.done.connect(lambda t: self._annot_edit_done(st, index, it, t))

    def _annot_edit_done(self, st, index, it, text):
        text = text.strip()
        if st is None or st.doc is None or text == it.content.strip():
            return
        if not text:
            return self._ann_emptied(st, index, it.xref)
        self._snapshot(st)
        try:
            if it.kind == "FreeText":              # กล่องถูกสร้างใหม่: ให้ตรงตามที่ตาเห็น
                self._upright(index, st)
            x = move_annot(st.doc[index], it.xref, 0, 0, text=text, size=self._ft_size(text) if it.kind == "FreeText" else None)
        except Exception as ex:
            self._rollback(st)
            return self._typed_lost("แก้คอมเมนต์", ex, text)
        self._changed(f"แก้คอมเมนต์ หน้า {index + 1}: \"{text.replace(chr(10), ' / ')[:50]}\"", rebuild=False, pages=[index], st=st)
        st.viewer.select_ann(index, x)

    def _ann_emptied(self, st, index, xref):
        """ลบตัวหนังสือในกล่องจนหมด: กล่องยังอยู่แต่เลือกไว้ให้ กด Delete ต่อได้เลย (กล่องที่ทับช่องฟอร์มคลิกเลือกเองไม่ได้)."""
        st.viewer.select_ann(index, xref)
        on = QApplication.focusWidget()
        if index < len(st.viewer.pages) and (on is None or st.viewer.isAncestorOf(on)):       # คลิกไปช่องอื่นแล้ว (เช่นช่องค้นหา): ไม่แย่งเคอร์เซอร์
            st.viewer.pages[index].setFocus()
        self.state_label.setText(tr("ข้อความว่าง: กล่องเดิมยังอยู่และเลือกไว้ให้แล้ว — กด Delete ถ้าจะลบ"))

    def _comment_done(self, st, index, typed, *how):
        QTimer.singleShot(0, self._tb_sync)
        if st is None or st.doc is None:
            return
        try:
            self._comment_put(st, index, typed.strip(), *how)
        except Exception as ex:
            self._rollback(st)
            self._typed_lost("เพิ่มคอมเมนต์", ex, typed)

    def _comment_put(self, st, index, typed, box, sb, strike_xref, short, note, turned):
        one_line = typed.replace("\n", " / ")[:50]
        page = st.doc[index]
        if not typed:
            if strike_xref:   # ไม่พิมพ์อะไร: เหลือแค่ขีดฆ่า
                return self._changed(f"ขีดฆ่า หน้า {index + 1}: '{short}' (ไม่ได้พิมพ์คอมเมนต์)", rebuild=False, pages=[index], st=st)
            if turned:                # ปรับหน้าให้ตรงไว้แล้วแต่ไม่ได้พิมพ์: คืนหน้าเดิม
                self._rollback(st)
            else:
                st.history.pop()
            return self.state_label.setText(tr("ยกเลิกคอมเมนต์"))
        if note:
            a = page.add_text_annot(pymupdf.Point(min(sb.x1 + 2, page.rect.x1 - 20), max(sb.y0 - 4, 0)), typed, icon="Note")
            self._sign(a)
            del a, page
            return self._changed(f"โน้ต หน้า {index + 1}: \"{one_line}\"", rebuild=False, pages=[index], st=st)
        ed, room = box
        rect = pymupdf.Rect(ed.rect_pt)
        rect.x1 = rect.x0 + min(max(rect.width, TB.one_line(typed, ed.st)), room.width)
        rect.y1 = rect.y0 + TB.fit_height(typed, rect.width, ed.st)
        rect, taken = TB.inside(page, rect), self._taken(page)
        cover = lambda q: sum(abs(q & o) for o in taken if q.intersects(o))
        if cover(rect) > 1:                     # รู้ขนาดจริงแล้วกล่องบังข้อความของหน้า: ย้ายไปที่ว่างใกล้ที่สุดที่บังน้อยกว่า
            free = free_spot(taken, page.rect, sb, rect.width, rect.height)
            rect = free if cover(free) < cover(rect) - 1 else rect
        x = TB.add_textbox(page, rect, typed, ed.st, tip=self._tip_at(sb, rect)).xref
        link_group(page.parent, x, strike_xref)      # ชุดเดียวกัน: ลบขีดฆ่าแล้วกล่องข้อความหายไปด้วย
        next(q for q in page.annots() if q.xref == strike_xref).set_info(content=typed)
        del page
        self._changed(f"คอมเมนต์ หน้า {index + 1}: ขีดฆ่า '{short}' + \"{one_line}\"", rebuild=False, pages=[index], st=st)
        st.viewer.select_ann(index, x)               # เลือกไว้ให้: เห็นจุดจับย่อ-ขยาย และแผงฟอนต์/ขนาด/กรอบ

    # ---------------------------------------------------------------- กล่องข้อความคอมเมนต์
    def _tb_selected(self):
        """(หน้า, xref, รูปแบบ) ของกล่องข้อความที่เลือกอยู่ หรือ None."""
        v = self.viewer if self.cur else None
        if not v or not v.sel_ann or not self.doc:
            return None
        i, x = v.sel_ann
        st = TB.get_style(self.doc, x)
        return (i, x, st) if st else None

    def _tb_sync(self) -> bool:
        """แสดงแผง 'กล่องข้อความ' เมื่ออยู่ในเครื่องมือคอมเมนต์ / กำลังพิมพ์ในกล่อง / เลือกกล่องอยู่. คืน True ถ้าแสดง."""
        if not hasattr(self, "edit_bar"):
            return False
        field = self._ff()
        editing = isinstance(self.viewer.inline, TextBoxEditor) and not self.viewer.inline.closed if self.cur else False
        sel = None if editing else self._tb_selected()
        if self._ocr_open() and not (field or editing or sel or self._drawn_selected()):       # แผงภาษา OCR อยู่จนกว่าจะปิด เลือกของอื่น หรือเปลี่ยนเครื่องมือ
            return False
        if not (field or editing or sel) and self._draw_sync():
            return True
        if self.mode == "edittext" and not (field or editing or sel):
            if self.cur and not self.viewer.inline_active():
                self._edit_bar_idle()          # เลิกเลือกกล่องแล้ว: กลับเป็นแผงแก้ข้อความ
            return False
        if not (self.mode in ("comment", "textbox") or editing or sel or field):
            if self.cur:
                self._props_idle()
            return False
        if getattr(self, "tb_panel", None) is None:
            self.tb_panel = TextBoxPanel(self.tb_style)
            self.tb_panel._keep = True
            self.tb_panel.changed.connect(self._tb_changed)
            self.tb_panel.delete_clicked.connect(self._tb_delete)
            self.tb_panel.auto_changed.connect(self._ff_auto)
            self.tb_panel.all_clicked.connect(self._ff_all)
        p = self.tb_panel
        if field is not None:
            self._ff_panel(field, p)
            self._set_inspector(p)
            return True
        txt = (editing and self.viewer.inline.kind == "text") or (not editing and not sel and self.mode == "textbox")
        p.set_kind("text" if txt else "comment")
        if editing and txt:
            ed = self.viewer.inline
            p.set_style(ed.st)
            fill, cell = isinstance(ed, FillEditor), isinstance(ed, CellEditor)
            p.set_state(f"กำลังพิมพ์ หน้า {ed.pw.index + 1}", ("[พิมพ์ลงช่อง] Space = เครื่องหมายถูก • ตัวอักษรพอดีช่องให้เอง • Tab = ช่องถัดไป" if cell and ed.one else
                        "[พิมพ์ลงช่อง] ช่องละตัว เลื่อนช่องให้เอง • Tab = ช่องกรอกถัดไป" if cell else "[ยาวเกินช่อง] ย่อตัวอักษรแล้วยังทับข้อความถัดไป" if ed.over else
                        "[พิมพ์ลงช่อง] ยาวเกินช่อง = ย่อตัวอักษรให้เอง • Tab = ช่องถัดไป") if fill else "[พิมพ์อยู่] คลุมดำ/Space/Tab/ฟอนต์/ขนาด ปรับได้ — คลิกที่อื่น / Esc = เสร็จ", True)
        elif txt:
            p.set_style(self.at_style)
            p.set_state("ค่าสำหรับข้อความถัดไป", "[พร้อม] คลิกตรงไหนก็ได้บนหน้า แล้วพิมพ์ได้เลย", False)
        elif editing:
            ed = self.viewer.inline
            p.set_style(ed.st)
            p.set_state(f"กำลังพิมพ์ หน้า {ed.pw.index + 1}", "[พิมพ์อยู่] คลิกที่อื่น / Esc / Ctrl+Enter = เสร็จ", ed.xref is not None)
        elif sel:
            p.set_style(sel[2])
            p.set_state(f"กล่องที่เลือก หน้า {sel[0] + 1}", "[เลือกอยู่] เปลี่ยนค่าแล้วมีผลกับกล่องนี้ทันที", True)
        else:
            p.set_style(self.tb_style)
            p.set_state("ค่าสำหรับกล่องถัดไป", "[พร้อม] คลิกบนหน้าเพื่อวางกล่องข้อความ", False)
        self._set_inspector(p)
        return True

    def _tb_changed(self, st):
        v = self.viewer
        fe = self._ff()
        if fe is not None:
            if abs(st.size - fe.st.size) > 0.01:
                fe.auto = False               # ตั้งขนาดเอง = เลิกใช้ขนาดอัตโนมัติ
            fe.apply_style(TB.plain(st))
            fe._adapt()
            if not self.tb_panel.font_box.lineEdit().hasFocus() and not self.tb_panel.size_box.hasFocus():
                fe.setFocus()
            return self._ff_panel(fe, self.tb_panel)
        if self.tb_panel.kind == "field":
            return
        ed = v.inline if isinstance(v.inline, TextBoxEditor) and not v.inline.closed else None
        if isinstance(ed, CellEditor):
            ed.apply_style(TB.plain(st)); ed.setFocus()
            self.cur.cell_style = ed.want, ed.size
            return
        if isinstance(ed, FillEditor):           # ช่องว่างในแบบฟอร์ม: ใช้กับช่องต่อไปของไฟล์นี้ ไม่เปลี่ยนค่าของ 'เพิ่มข้อความ'
            ed.apply_style(TB.plain(st)); ed.setFocus()
            self.cur.fill_style = ed.want
            return
        if (ed is not None and ed.kind == "text") or (ed is None and self.tb_panel.kind == "text"):
            self.at_style = TB.plain(st)
            TB.save_default(self.at_style, "addtext")
            if ed is not None:
                ed.apply_style(self.at_style)
                ed.setFocus()
            return
        sel = None if ed is not None else self._tb_selected()
        tip = ed.tip if ed is not None else getattr(v.selected_ann(sel[0]), "tip", None) if sel else None
        if tip is not None:                     # กล่องมีเส้นชี้: จำแยกจากกล่องคอมเมนต์
            self.sc_style = st
            TB.save_default(st, "strikenote")
        else:
            self.tb_style = st
            TB.save_default(st)
        if isinstance(v.inline, TextBoxEditor) and not v.inline.closed:
            v.inline.apply_style(st)
            v.inline.setFocus()
            return
        if sel:
            i, x, _old = sel
            self._snapshot()
            nx = TB.restyle(self.doc[i], x, st)
            self._changed(f"เปลี่ยนรูปแบบกล่องข้อความ หน้า {i + 1}: {st.font_name} {st.size:g} pt, "
                          f"เส้นกรอบ {TB.color_name(st.border) if st.bw else 'ไม่มี'} {st.bw:g} pt, "
                          f"พื้น {TB.color_name(st.fill, TB.FILLS)}", rebuild=False, pages=[i])
            v.select_ann(i, nx)

    def _tb_delete(self):
        v = self.viewer
        if self._ff() is not None:            # ล้างช่องนี้
            self._ff().set_text(""); self._ff().setFocus()
            return self._tb_sync()
        if isinstance(v.inline, TextBoxEditor) and not v.inline.closed:
            ed = v.inline
            if ed.xref is None:
                return ed.cancel()   # กล่องใหม่ / 'เพิ่มข้อความ' ที่ยังไม่เสร็จ = ทิ้ง
            it = next((a for a in v.annots_on(ed.pw.index) if a.xref == ed.xref), None)
            ed.cancel()
            if it is not None:
                self._annot_action("annotdelete", ed.pw.index, it, 0, 0)
            return
        sel = self._tb_selected()
        if sel:
            it = next((a for a in v.annots_on(sel[0]) if a.xref == sel[1]), None)
            if it is not None:
                self._annot_action("annotdelete", sel[0], it, 0, 0)
        self._tb_sync()

    def _tb_open(self, index, rect, st, text="", xref=None, tip=None, most=0.0, done=None):
        """rect = กรอบตามที่ตาเห็น (pt). tip = ปลายเส้นชี้ (พิกัดหน้า). most = กว้างขึ้นเองตามข้อความจนถึงเท่านี้ (0 = กว้างคงที่)."""
        viewer, tab = self.viewer, self.cur
        viewer.finish_inline()
        ed = TextBoxEditor(viewer.pages[index], rect, st, text, autowidth=most > 0, most=most, tip=tip)
        ed.xref, ed.original = xref, text
        done = done or (lambda ed, t: self._tb_done(tab, index, ed, t))
        viewer.inline = ed
        if hasattr(ed, "style_key"):
            ed.style_key.connect(lambda e: self.tb_panel.style_row.key(e))
        self.state_label.setText(tr("[พิมพ์อยู่] พิมพ์ในกล่องได้เลย — คลิกที่อื่น / Esc / Ctrl+Enter = เสร็จ • ฟอนต์/สี/เส้นกรอบ ปรับที่แผงขวา"))
        ed.done.connect(lambda t: done(ed, t))
        ed.cancelled.connect(lambda: done(ed, None))
        self._tb_sync()
        return ed

    def _seen(self, index, rect) -> pymupdf.Rect:
        """พิกัดก่อนหมุน -> กรอบตามที่ตาเห็นบนจอ (pt)."""
        return (pymupdf.Rect(rect) * self.doc[index].rotation_matrix).normalize()

    def _tb_new(self, index, rect):
        page = self.doc[index]
        pr, r = page.rect, self._seen(index, rect)
        if r.width < 20:      # คลิกเฉยๆ: กว้าง 200 pt จากจุดที่คลิก (ไม่ล้นขอบขวา)
            room = pr.x1 - 6 - r.x0; w = min(200.0, room if room >= 80 else max(pr.width - 12, 20.0))      # หน้าเล็ก (สติกเกอร์ ป้าย): กล่องต้องไม่หลุดออกนอกหน้าทางซ้าย
            x = max(pr.x0, min(r.x0, pr.x1 - 6 - w)); r = pymupdf.Rect(x, r.y0, x + w, r.y0 + 20)
        del page
        self._tb_open(index, r, self.tb_style)

    # ---------------------------------------------------------------- เพิ่มข้อความ (พิมพ์บนหน้าได้เลย แบบ Acrobat 'Add Text')
    def _at_new(self, index, rect):
        """คลิกบนหน้า = เคอร์เซอร์ตัว I กะพริบตรงนั้น พิมพ์ได้เลย (ไม่มีหน้าต่างถาม).
        ลากกรอบ = กำหนดความกว้าง (ตัดบรรทัดเอง). คลิกที่อื่น = เขียนลงเนื้อหาหน้า."""
        st, pr = self.at_style, self.doc[index].rect
        pad, lh = TB.inner(st), st.size * TB.LINE_H
        r = self._seen(index, rect)
        fixed = r.width >= 20
        x0 = max(pr.x0 + 2, r.x0 - pad)
        y0 = max(pr.y0 + 2, (r.y0 if fixed else r.y0 - lh / 2) - pad)   # คลิก = กลางบรรทัดแรกอยู่ตรงจุดที่คลิก
        x1 = min(pr.x1 - 2, r.x1 + pad) if fixed else x0 + 40
        viewer, tab = self.viewer, self.cur
        viewer.finish_inline()
        ed = TextBoxEditor(viewer.pages[index], pymupdf.Rect(x0, y0, x1, y0 + lh + 2 * pad), st, "",
                           kind="text", autowidth=not fixed)
        viewer.inline = ed
        if hasattr(ed, "style_key"):
            ed.style_key.connect(lambda e: self.tb_panel.style_row.key(e))
        ed.done.connect(lambda t: self._at_done(tab, index, ed, t))
        ed.cancelled.connect(lambda: self._at_done(tab, index, ed, None))
        self.state_label.setText(tr("[พิมพ์อยู่] พิมพ์ได้เลย — คลุมดำ / Space / Tab / ฟอนต์-ขนาด ที่แผงขวา • คลิกที่อื่น / Esc = เสร็จ"))
        self._tb_sync()
        return ed

    def _at_done(self, tab, index, ed, text):
        QTimer.singleShot(0, self._tb_sync)
        if tab is None or tab.doc is None:
            return
        if text is None:
            tab.viewer.rerender([index])
            return self.state_label.setText(tr("ไม่ได้เพิ่มข้อความ (ว่าง)"))
        self._snapshot(tab)
        try:
            self._upright(index, tab)
            TB.add_page_text(tab.doc[index], ed.rect_pt, text, ed.st, wrap=not ed.autowidth or ed.capped)
        except Exception as ex:
            self._rollback(tab)
            return self._typed_lost("เพิ่มข้อความ", ex, text)
        one = text.replace("\n", " / ")
        self._changed(f"เพิ่มข้อความ หน้า {index + 1}: \"{one[:50]}{'…' if len(one) > 50 else ''}\" "
                      f"({ed.st.font_name} {ed.st.size:g} pt) — ย้าย/ลบทีหลัง: เครื่องมือแก้ไข → ลากขอบกรอบ / Delete",
                      rebuild=False, pages=[index], st=tab)

    def _tb_edit(self, index, it):
        page = self.doc[index]
        a = next((x for x in page.annots() or [] if x.xref == it.xref), None)
        if a is None:
            return
        st = TB.get_style(self.doc, it.xref)
        box, tip = TB.geometry(page, a)
        rect, text = self._seen(index, box), a.info.get("content", "")
        f = self.doc.xref_get_key(it.xref, "F")
        self._tb_hidden = (it.xref, f[1] if f[0] != "null" else None)
        self.doc.xref_set_key(it.xref, "F", "2")     # ซ่อนกล่องเดิมระหว่างพิมพ์ (ไม่ซ้อนสองชั้น)
        del a, page
        self.viewer.rerender([index])
        self.viewer.select_ann(None)
        self._tb_open(index, rect, st, text, xref=it.xref, tip=tip)

    def _tb_done(self, tab, index, ed, text):
        if tab is None or tab.doc is None:
            return
        doc = tab.doc
        hidden = getattr(self, "_tb_hidden", None)
        self._tb_hidden = None
        if ed.xref is not None and hidden and hidden[0] == ed.xref:
            doc.xref_set_key(ed.xref, "F", hidden[1] or "4")   # แสดงกล่องเดิมคืน
        st = ed.st
        if text is None or (ed.xref is not None and text == (next((a.info.get("content", "") for a in doc[index].annots() or []
                                                                    if a.xref == ed.xref), None)) and st == TB.get_style(doc, ed.xref)):
            tab.viewer.rerender([index])
            self.state_label.setText(tr("ไม่ได้สร้างกล่องข้อความ (กล่องว่าง)" if ed.xref is None and text is None else "ไม่มีการเปลี่ยนแปลง"))
            if ed.xref is not None and ed.emptied:
                self._ann_emptied(tab, index, ed.xref)
            QTimer.singleShot(0, self._tb_sync)
            return
        self._snapshot(tab)
        one = text.replace("\n", " / ")[:50]
        try:
            if ed.xref is None:
                self._upright(index, tab)
            page = doc[index]
            if ed.xref is None:
                a = TB.add_textbox(page, ed.rect_pt, text, st)
                x = a.xref
                del a
                msg = f"กล่องข้อความ หน้า {index + 1}: \"{one}\""
            else:
                x = TB.restyle(page, ed.xref, st, text=text)
                msg = f"แก้กล่องข้อความ หน้า {index + 1}: \"{one}\""
        except Exception as ex:
            self._rollback(tab)
            return self._typed_lost("ลงกล่องข้อความ", ex, text)
        del page
        self._changed(msg, rebuild=False, pages=[index], st=tab)
        tab.viewer.select_ann(index, x)
        QTimer.singleShot(0, self._tb_sync)

    def _start_inline(self, index: int, para):
        if self.doc[index].rotation:
            QMessageBox.information(self, APP_NAME, tr("หน้านี้ถูกหมุน — หมุนกลับเป็น 0° ก่อนแก้ข้อความ")); return
        viewer = self.viewer
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            ed = BlockEditor(self.doc, para)
        finally:
            QApplication.restoreOverrideCursor()
        viewer.hover = None
        pw = viewer.pages[index]
        ie = InlineTextEditor(pw, ed, para, viewer.zoom)
        viewer.inline = ie
        pw.update()
        self._set_inspector(ie.bar)
        ie.finished.connect(self._edit_bar_idle)
        ie.committed.connect(lambda text, opts: self._inline_commit(viewer, ed, para, text, opts))
        ie.cancelled.connect(lambda: (viewer.rerender([index]), self.state_label.setText(tr("ยกเลิกการแก้ข้อความ"))))
        self.state_label.setText(tr(f"กำลังแก้ข้อความหน้า {index + 1} — Ctrl+Enter หรือคลิกที่อื่น = ตกลง, Esc = ยกเลิก"))

    def _inline_commit(self, viewer, ed, para, text, opts):
        idx = para.page_no
        st = viewer.state  # อาจไม่ใช่แท็บปัจจุบัน (สลับแท็บระหว่างแก้)
        if st is None or st.doc is None:
            return
        self._snapshot(st)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            r = ed.commit(text, opts)
        except Exception as e:
            r = None; err = str(e)
        finally:
            QApplication.restoreOverrideCursor()
        if r is None or not r.ok:
            self._rollback(st)
            return self._typed_lost("แก้ข้อความ", err if r is None else r.message, text)
        viewer.clear_review(idx, para.bbox)
        if opts.box and text == para.text and not ed.restyled(opts):      # ระหว่างพิมพ์ ลากแค่ขนาดกรอบ
            self._box_placed(st, idx, para, text, opts, r)
            return self._placed_notes(para, r)
        viewer.keep_box(idx, para, text, opts, r)
        old = para.text.replace("\n", " ")
        new = text.replace("\n", " ")
        k = next((i for i, (a, b) in enumerate(zip(old, new)) if a != b), min(len(old), len(new)))
        k = max(0, k - 10)  # แสดงช่วงที่เปลี่ยน
        old_s, new_s = ("…" if k else "") + old[k:k + 40], ("…" if k else "") + new[k:k + 40]
        if old == new:   # เปลี่ยนแค่ขนาด/ฟอนต์
            old_s = new_s = (new[:40] + ("…" if len(new) > 40 else ""))
        if abs(opts.size_k - 1) > 1e-3:
            r.message += f" • ขนาด {para.first.size * opts.size_k:.1f} pt"
        self._changed(f"แก้ข้อความ หน้า {idx + 1}: '{old_s}' → '{new_s}' ({r.message})",
                      rebuild=False, pages=[idx], st=st)
        self._placed_notes(para, r)

    # ------------------------------------------------------------ ลายเซ็น / ฟอร์ม / รหัสผ่าน / หน้ากระดาษ
    def choose_stamp(self):
        dlg = StampDialog(self)
        if self._ask(dlg) == QDialog.Accepted and dlg.chosen:
            self.stamp_path = dlg.chosen
            self.set_mode("stamp")
            self.state_label.setText(tr(f"วาง '{dlg.chosen.stem}': คลิกบนหน้า หรือลากกรอบ • Esc เพื่อหยุด"))

    def _fill_field(self, index: int, pt):
        page = self.doc[index]
        w = next((x for x in page.widgets() if pymupdf.Rect(x.rect).contains(pt)), None)
        if w is None:
            return
        T = pymupdf
        name = w.field_label or w.field_name or "ช่อง"
        if w.field_flags & T.PDF_FIELD_IS_READ_ONLY:
            self.state_label.setText(tr(f"ช่อง '{name}' เป็นแบบอ่านอย่างเดียว")); return
        ft = w.field_type
        if ft in (T.PDF_WIDGET_TYPE_CHECKBOX, T.PDF_WIDGET_TYPE_RADIOBUTTON):
            x = w.xref
            del w, page
            self._snapshot()
            on, val, pages = FF.tick(self.doc, index, x)
            msg = f"เลือก '{name}' = {val}" if ft == T.PDF_WIDGET_TYPE_RADIOBUTTON else f"ติ๊ก '{name}': {'เลือก' if on else 'ไม่เลือก'}"
            return self._changed(msg, rebuild=False, pages=pages)
        elif ft in (T.PDF_WIDGET_TYPE_TEXT, T.PDF_WIDGET_TYPE_COMBOBOX):
            x = w.xref
            del w, page
            on = self.viewer.text_in_field(index, pt)
            if on is None:
                return self._ff_open(index, x)
            if hasattr(on, "kind"):             # กล่องคอมเมนต์ที่วางทับช่อง
                self._annot_action("annotedit", index, on, None, None)
            else:
                self._start_inline(index, on)
            return self.state_label.setText(tr(f"[แก้ข้อความบนหน้า] ข้อความนี้พิมพ์ทับไว้ ไม่ได้อยู่ในช่อง '{name}' — แก้ได้เลย, คลิกที่อื่น = ตกลง (ลบข้อความนี้ออกแล้วจึงกรอกลงช่องได้)"))
        elif ft == T.PDF_WIDGET_TYPE_LISTBOX:
            opts = [o[1] if isinstance(o, (list, tuple)) else o for o in (w.choice_values or [])]
            m = chrome.once_menu(self); now = FF.info(page, w).value
            for o in opts:
                a = QAction(o.replace("&", "&&"), m); a.setData(o); m.addAction(a); a.setCheckable(True); a.setChecked(o == now)
            pw = self.viewer.pages[index]
            if not opts:
                self.state_label.setText(tr(f"[ใช้ไม่ได้] ช่อง '{name}' ไม่มีตัวเลือกให้เลือก")); return
            a = m.exec(pw.mapToGlobal(pw.disp_rect(pymupdf.Rect(w.rect)).bottomLeft().toPoint()))
            if a is None:
                return
            x = w.xref
            del w, page
            self._snapshot()
            return self._changed(f"เลือก '{name}' = {a.data()}", rebuild=False, pages=FF.choose(self.doc, index, x, a.data()))
        elif ft == T.PDF_WIDGET_TYPE_SIGNATURE:
            self.state_label.setText(tr("ช่องลายเซ็นดิจิทัล — ใช้ 'ลายเซ็น/ตรายาง' วางรูปลายเซ็นแทน")); return
        else:
            self.state_label.setText(tr(f"[ใช้ไม่ได้] '{name}' เป็นปุ่มสั่งงานในฟอร์ม โปรแกรมนี้ไม่รันคำสั่งในไฟล์"))

    # ---------------------------------------------------------------- กรอกช่องฟอร์มบนหน้า + แผงฟอนต์/ขนาด/สีทางขวา
    def _ff(self):
        """ช่องฟอร์มที่กำลังกรอกอยู่ในแท็บนี้ (หรือ None)."""
        ed = self.viewer.inline if self.cur else None
        return ed if ed is not None and not ed.closed and getattr(ed, "kind", "") == "field" else None

    def _ff_open(self, index: int, xref: int):
        """คลิกช่อง = พิมพ์ในช่องได้เลย (ไม่มีหน้าต่างเด้ง) และแผงขวาปรับฟอนต์/ขนาด/สีของช่องนั้น."""
        viewer, tab = self.viewer, self.cur
        viewer.finish_inline()
        page = self.doc[index]
        w = FF.widget(page, xref)
        if w is None:
            return
        f = FF.info(page, w)
        st, auto, turn = FF.with_glyphs(FF.style_of(page, w, f), f.value), FF.is_auto(page, w), FF._turn(self.doc, xref)
        del w, page
        ed = (FieldCombo if f.kind == FF.COMBO else FieldEditor)(viewer.pages[index], f, st, auto, turn)
        ed.before, ed.original = (f.value, st, auto), f.value
        viewer.inline = ed
        if hasattr(ed, "style_key"):
            ed.style_key.connect(lambda e: self.tb_panel.style_row.key(e))
        ed.done.connect(lambda t: self._ff_done(tab, index, ed, t))
        ed.cancelled.connect(lambda: self._ff_done(tab, index, ed, None))
        ed.adapted.connect(self._tb_sync)
        c = ed.geometry().center()
        viewer.ensureVisible(ed.pw.x() + c.x(), ed.pw.y() + c.y(), 60, 80)
        self.state_label.setText(tr("[กรอกช่อง] พิมพ์ได้เลย — ฟอนต์/ขนาด/สี ปรับที่แผงขวา • Tab = ช่องถัดไป • Esc = ยกเลิก"))
        self._tb_sync()
        if f.kind == FF.COMBO and not f.value and f.choices:
            QTimer.singleShot(0, lambda: None if ed.closed else ed.showPopup())
        return ed

    def _ff_done(self, tab, index, ed, text):
        QTimer.singleShot(0, lambda: self.cur and not self.viewer.inline_active() and self._edit_bar_idle())
        if tab is None or tab.doc is None:
            return
        name = ed.f.name or tr("ช่อง")
        if text is None or (text, ed.st, ed.auto) == ed.before:
            tab.viewer.rerender([index])
            if text is None:
                self.state_label.setText(tr(f"[ยกเลิก] ช่อง '{name}' คงค่าเดิม"))
        else:
            over = ed.overflow()
            self._snapshot(tab)
            try:
                pages = FF.set_field(tab.doc, index, ed.xref, text, ed.st, ed.auto)
            except Exception as ex:
                self._rollback(tab)
                return self._typed_lost("กรอกช่อง", ex, text)
            one = text.replace("\n", " / ")
            self._changed(f"กรอก '{name}' = {one[:40]}{'…' if len(one) > 40 else ''} ({ed.st.font_name} {ed.st.size:g} pt, "
                          f"สี{TB.color_name(ed.st.color)})", rebuild=False, pages=pages, st=tab)
            if over:
                self.log(TAG_WARN, f"ช่อง '{name}': ข้อความยาวเกินช่อง ส่วนที่ล้นจะมองไม่เห็น")
                self.state_label.setText(tr(f"[ล้นช่อง] '{name}' ยาวเกินช่อง — คลิกช่องแล้วติ๊ก 'ขนาดอัตโนมัติ' หรือลดขนาด"))
        if ed.step and tab is self.cur:
            nx = FF.neighbours(tab.doc, index, ed.xref, ed.step)
            if nx:
                self._ff_open(*nx)

    def _ff_panel(self, ed, p):
        p.set_kind("field")
        p.set_style(ed.st); p.set_auto(ed.auto)
        n = f" • {len(ed.text())}/{ed.f.maxlen} ตัวอักษร" if ed.f.maxlen else ""
        p.set_state(f"{ed.f.name or 'ช่องฟอร์ม'} • หน้า {ed.f.page + 1}{n}",
                    "[ล้นช่อง] ข้อความยาวเกินช่อง ส่วนที่ล้นจะมองไม่เห็น — ติ๊ก 'ขนาดอัตโนมัติ' หรือลดขนาด" if ed.overflow()
                    else "[พอดีช่อง] เปลี่ยนฟอนต์/ขนาด/สีแล้วเห็นผลทันที", bool(ed.text()))

    def _ff_auto(self, on: bool):
        ed = self._ff()
        if ed is not None:
            ed.auto = on
            ed._adapt()
            ed.setFocus()
            self._tb_sync()

    def _ff_all(self):
        """ใช้ฟอนต์/ขนาด/สีของช่องที่แก้อยู่กับทุกช่องข้อความในไฟล์ (ทำต่อในช่องเดิมได้เลย)."""
        ed = self._ff()
        if ed is None:
            return
        index, xref, st, auto = ed.f.page, ed.xref, ed.st, ed.auto
        self.viewer.finish_inline()
        self._snapshot()
        n, pages, over = FF.style_all(self.doc, st, auto)
        size = "ขนาดอัตโนมัติ" if auto else f"{st.size:g} pt"
        self._changed(f"ตั้งรูปแบบ {n} ช่อง: {st.font_name} {size} สี{TB.color_name(st.color)}", rebuild=False, pages=pages)
        self._ff_open(index, xref)
        if over:
            self.log(TAG_WARN, f"ใช้รูปแบบเดียวกันแล้ว มี {over} ช่องที่ข้อความล้น ส่วนที่ล้นจะมองไม่เห็น")
        self.state_label.setText(tr(f"[ล้นช่อง] ตั้งแล้ว {n} ช่อง แต่ {over} ช่องข้อความล้น — ติ๊ก 'ขนาดอัตโนมัติ' แล้วกดอีกครั้ง หรือ Ctrl+Z" if over
                                 else f"[ตั้งแล้ว] ใช้รูปแบบนี้กับ {n} ช่อง — Ctrl+Z ย้อนได้"))

    def clear_form(self):
        self.viewer.finish_inline()
        n = sum(len(list(p.widgets() or [])) for p in self.doc)
        if not n:
            QMessageBox.information(self, APP_NAME, tr("ไฟล์นี้ไม่มีฟอร์ม")); return
        if QMessageBox.question(self, APP_NAME, tr(f"ล้างค่าในฟอร์มทั้งหมด ({n} ช่อง)?")) != QMessageBox.Yes:
            return
        self._snapshot()
        pages = []
        FF.drop_xfa(self.doc)
        for p in self.doc:
            for w in list(p.widgets() or []):
                FF.clear(p, w.xref)       # ฟอนต์/ขนาด/สีที่ตั้งไว้ยังอยู่ กรอกใหม่ได้เลย
                pages.append(p.number)
        self._changed(f"ล้างค่าฟอร์ม {n} ช่อง", rebuild=False, pages=sorted(set(pages)))

    def set_security(self):
        dlg = SecurityDialog(self, self.security)
        if self._ask(dlg) != QDialog.Accepted:
            return
        self.security = dlg.result_settings()
        self.dirty = True
        if self.security:
            parts = []
            if self.security["user_pw"]:
                parts.append("ต้องใส่รหัสเพื่อเปิด")
            if self.security["permissions"] != -1:
                parts.append("จำกัดสิทธิ์")
            self.log(TAG_OK, f"ตั้งการป้องกันแล้ว ({', '.join(parts)}) — มีผลเมื่อกดบันทึก")
            self.state_label.setText(tr("[ป้องกัน] จะเข้ารหัสตอนบันทึก — ยังไม่ได้บันทึก"))
        else:
            self.log(TAG_OK, "ลบการป้องกันแล้ว — มีผลเมื่อกดบันทึก")
            self.state_label.setText(tr("[ไม่ป้องกัน] จะบันทึกแบบไม่มีรหัสผ่าน"))
        self._update_ui()

    def add_watermark(self):
        dlg = WatermarkDialog(self, self.doc.page_count)
        if self._ask(dlg) != QDialog.Accepted:
            return
        try:
            wm, pages = dlg.value()
        except ValueError as e:
            QMessageBox.warning(self, APP_NAME, tr(str(e))); return
        if not wm.text.strip():
            return
        if not self._attempt("ใส่ลายน้ำ", lambda: pagetools.add_watermark(self.doc, pages, wm), self.doc.page_count)[0]:
            return
        self._changed(f"ใส่ลายน้ำ '{wm.text[:20]}' {len(pages)} หน้า")

    def add_header_footer(self):
        dlg = HeaderFooterDialog(self, self.doc.page_count, self.path.name if self.path else "")
        if self._ask(dlg) != QDialog.Accepted:
            return
        try:
            hf, pages = dlg.value()
        except ValueError as e:
            QMessageBox.warning(self, APP_NAME, tr(str(e))); return
        if not hf.slots:
            return
        ok, n = self._attempt("ใส่หัว-ท้ายกระดาษ", lambda: pagetools.add_header_footer(self.doc, pages, hf), self.doc.page_count)
        if not ok:
            return
        extra = f" (Bates {pagetools.expand('{bates}', hf, 0, n)}–{pagetools.expand('{bates}', hf, n - 1, n)})" \
            if any("{bates}" in t for t in hf.slots.values()) else ""
        self._changed(f"ใส่หัว-ท้ายกระดาษ {n} หน้า{extra}")

    def images_to_pdf(self, files=None):
        if not files:
            files = dialogs.pick_files(self, "เลือกรูปภาพ", IMAGE_FILTER)
            if not files:
                return
        dlg = ImagesDialog(self, list(files))
        if self._ask(dlg) != QDialog.Accepted:
            return
        files, size, margin, do_ocr = dlg.value()
        if not files:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            bad: list[str] = []
            doc, log = pagetools.images_to_pdf(files, size, margin, bad)
        finally:
            QApplication.restoreOverrideCursor()
        for l in log:
            self.log(TAG_INFO if "ข้าม" not in l else TAG_ERR, l)
        if not doc.page_count:
            QMessageBox.warning(self, APP_NAME, tr("ไม่มีรูปที่เปิดได้")); return
        self._new_tab("ไม่มีชื่อ")
        self.doc, self.path, self.history, self.security = doc, None, [], None
        self.cur.base_msg = f"สร้าง PDF จากรูป {doc.page_count} หน้า"
        self.viewer.hits = []
        self.dirty = True
        self.viewer.set_doc(self.doc); self.thumbs.load(self.doc)
        self.log(TAG_OK, f"สร้าง PDF จากรูป {doc.page_count} หน้า — กด 'บันทึก' เพื่อตั้งชื่อไฟล์")
        self.state_label.setText(tr("[ใหม่] PDF จากรูปภาพ — ยังไม่ได้บันทึก"))
        self._update_ui()
        if bad:
            QMessageBox.warning(self, APP_NAME, tr(tr(f"[ไม่ได้ใส่ {len(bad)} รูป] เปิดไม่ได้หรือเปิดได้ไม่ครบ:") + "\n\n" + "\n".join(bad)))
        if do_ocr:
            self.run_ocr()

    # ------------------------------------------------------------ search
    def _focus_search(self):
        if self._search_act.isVisible():
            self.search.setFocus(); self.search.selectAll()
            return
        b = self.tool_tb.widgetForAction(self._search_btn_act)
        p = b.mapToGlobal(QPoint(b.width(), b.height() + 4))
        self.search_pop.setText(self.search.text()); self.search_pop.selectAll()
        self.search_pop.move(p.x() - self.search_pop.width(), p.y())
        self.search_pop.show(); self.search_pop.setFocus()

    def do_search(self, step: int = 1):
        """Enter = ค้นหา / จุดถัดไป. ไฟล์ที่ดูอยู่ได้ผลทันที ไฟล์อื่นที่เปิดอยู่ค้นต่อในแผง 'ค้นหา'."""
        q = self.search.text().strip()
        if not self.doc:
            return self.state_label.setText(tr("[ยังไม่ได้เปิดไฟล์] เปิดไฟล์ก่อน แล้วค่อยค้นหา"))
        v, F1 = self.viewer, self.finder
        if not q:
            v.hits, v.hit_now = [], None; self.search_info.setText(""); v.rerender([])
            self._focus_search()
            return self.state_label.setText(tr("[ยังไม่มีคำค้น] พิมพ์คำในช่องค้นหาแล้วกด Enter"))
        again = F1.query == q and v.hit_now is not None and v.hits is getattr(v, "find_hits", None)
        if not self.dock_find.isVisible() and not self._find_closed and self.props_on and not self.props_collapsed:
            self._open_find()           # แผงขวากางอยู่แล้ว: หน้ากระดาษไม่ขยับ
        f = F1.search(q, others=self.dock_find.isVisible())
        now = None
        if f.hits:
            old = next((k for k, h in enumerate(f.hits) if again and (h.page, h.rects[0]) == v.hit_now), None)
            now = f.hits[(old + step) % len(f.hits)] if old is not None else next((h for h in f.hits if h.page >= v.current), f.hits[0])
        self.mark_hits(f, now)
        full = [h for h in f.hits if h.kind != "part"]
        if not f.hits:
            self.log(TAG_INFO, f"ไม่พบ '{q}'" + (f" — หน้า {self._fmt(f.unread)} เป็นภาพ ให้ทำ OCR ก่อน" if f.unread else ""))
            self.state_label.setText(tr(f"{f.status()} '{q}'"))
        else:
            pages = sorted({h.page for h in f.hits})
            if not again:
                self.log(TAG_OK, f"พบ '{q}' {len(f.hits)} แห่ง หน้า {self._fmt(pages)} (กรอบสีน้ำเงิน)")
            self.state_label.setText(tr(f"{f.status()} '{q}' หน้า {self._fmt(pages)} — Enter = จุดถัดไป" + ("" if full else " • เจอแค่ในเลข/คำที่ยาวกว่า")))
        if not self.dock_find.isVisible() and len([st for w in _live_windows() for st in w._states() if st.doc]) > 1:
            self.state_label.setText(self.state_label.text() + " • " + tr("ค้นทุกไฟล์ที่เปิด: Ctrl+Shift+F"))

    def mark_hits(self, f, now):
        """วาดกรอบทุกจุดที่พบในไฟล์ f และเลื่อนไปที่จุด now (None = ไม่เลื่อน)."""
        v = f.st.viewer
        v.hits = v.find_hits = [(h.page, r) for h in f.hits for r in h.rects]
        v.hit_now, v.hit_tag = None, ""
        if f.st is self.cur:
            self.search_info.setText(tr(f"พบ {len(f.hits)} แห่ง" if f.hits else "ต้อง OCR ก่อน" if f.unread else "ไม่พบ"))
        if now is not None:
            v.hit_now, v.hit_tag = (now.page, now.rects[0]), f"{f.hits.index(now) + 1}/{len(f.hits)}"
            v.show_rect(now.page, now.rects[0])
        v.rerender([])

    def show_hit(self, f, h):
        """คลิกผลในแผงค้นหา: ไปที่ไฟล์ (แท็บ/หน้าต่าง) และจุดนั้น."""
        self.tabs.setCurrentWidget(f.st.viewer)
        if not self.isActiveWindow():
            self.raise_(); self.activateWindow()
        if h is not None:
            self.mark_hits(f, h)

    def _open_find(self):
        new = self.dock_find.isHidden()
        self.dock_find.show(); self.dock_find.raise_()
        if new and self.edit_bar.isVisible():      # รายการผลต้องอ่านได้หลายบรรทัด: ขอครึ่งบนของแถบขวา (ผู้ใช้ลากเส้นแบ่งเองได้)
            h = self.centralWidget().height()
            self.resizeDocks([self.dock_find, self.edit_bar], [int(h * 0.58), int(h * 0.42)], Qt.Vertical)

    def _show_find(self, replace: bool = False):
        self._find_closed = False
        if replace and self.cur:
            self.viewer.finish_inline()          # ข้อความที่พิมพ์ค้างอยู่ลงหน้าก่อน แล้วค่อยค้น
        self._open_find()
        q = self.search.text().strip()
        if q and self.doc and self.finder.query != q:
            self.do_search()
        self.finder.set_replace(replace or self.finder.replacing)
        if not replace:
            self.finder.edit.setFocus()

    def _find_toggled(self, _vis):
        """ปิดแผงเอง = ค้นครั้งต่อไปไม่เด้งขึ้นมาอีก (เปิดคืนด้วย Ctrl+Shift+F)."""
        if self.isVisible():
            self._find_closed = self.dock_find.isHidden()

    def _build_find_panel(self):
        self.finder = FindPanel(self, _live_windows); self._find_closed = False
        d = QDockWidget(tr("ค้นหา"), self); d.setWidget(self.finder)
        d.setFeatures(QDockWidget.DockWidgetClosable)
        self.addDockWidget(Qt.RightDockWidgetArea, d); self.tabifyDockWidget(self.dock_comments, d)
        self.dock_find = d
        d.visibilityChanged.connect(self._find_toggled)

    # ------------------------------------------------------------ update
    def _build_edit_bar(self):
        """แผงด้านขวา "ข้อความ": แสดงตลอดโหมดแก้ข้อความ (หน้ากระดาษไม่กระตุก), ปุ่มกดได้เมื่อคลิกย่อหน้า."""
        d = QDockWidget(tr("ข้อความ"), self)
        d.setFeatures(QDockWidget.NoDockWidgetFeatures)
        d.setTitleBarWidget(QWidget())
        d.setFixedWidth(300)   # กว้างคงที่: เปลี่ยนเนื้อหาแผงแล้วหน้ากระดาษ/ซูมไม่ขยับ
        # [แถบขอบ (ตอนพับ)] [หัวแผง: ปุ่มพับ + เนื้อหาแผงที่สลับตามสิ่งที่เลือก]
        host = QWidget(); host.setObjectName("inspHost"); host.setAttribute(Qt.WA_StyledBackground, True)
        hl = QHBoxLayout(host); hl.setContentsMargins(0, 0, 0, 0); hl.setSpacing(0)
        self.props_edge = chrome.EdgeTab(tr("คุณสมบัติ"))
        self.props_edge.setToolTip(tr("กางแผงคุณสมบัติออก (พับ/กางค้างไว้ จำไว้ครั้งหน้า)"))
        self.props_edge.clicked.connect(lambda: self._set_props_collapsed(False))
        body = QWidget(); bl = QVBoxLayout(body); bl.setContentsMargins(0, 0, 0, 0); bl.setSpacing(0)
        head = QHBoxLayout(); head.setContentsMargins(10, 6, 10, 0); head.addStretch(1)
        self.props_fold = QToolButton(); self.props_fold.setObjectName("foldBtn")
        self.props_fold.setText(tr("พับเข้าขอบ ▸"))
        self.props_fold.setToolTip(tr("พับแผงนี้เก็บเข้าขอบขวา (ค้างไว้ จำไว้ครั้งหน้า) — กดแถบ 'คุณสมบัติ' ที่ขอบเพื่อกางออก"))
        self.props_fold.clicked.connect(lambda: self._set_props_collapsed(True))
        head.addWidget(self.props_fold)
        bl.addLayout(head)
        # เปิดหลายแผงพร้อมกัน (คอมเมนต์ + ประวัติ + คุณสมบัติ) ที่ไม่พอ: เลื่อนดูได้ ไม่บีบช่องจนตัวหนังสือขาด
        slot = QWidget(); slot.setObjectName("inspSlot"); slot.setMinimumWidth(1)   # กว้างเท่าแผงเสมอ ไม่ล้นขวา
        self._insp_slot = QVBoxLayout(slot); self._insp_slot.setContentsMargins(0, 0, 0, 0)
        sc = QScrollArea(); sc.setObjectName("inspScroll"); sc.setWidget(slot); sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame); sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sc.setMinimumHeight(160)
        self._insp_scroll = sc
        bl.addWidget(sc, 1)
        hl.addWidget(self.props_edge); hl.addWidget(body, 1)
        d.setWidget(host)
        self._insp_body, self._insp_w = body, None
        self.addDockWidget(Qt.RightDockWidgetArea, d)
        d.hide()
        self.edit_bar = d
        self.props_collapsed = bool(i18n._load().get("props_collapsed", False))
        self._apply_props_fold()

    def inspector(self):
        """เนื้อหาแผงขวาที่แสดงอยู่ (แผงกล่องข้อความ / รูป / แก้ข้อความ / คุณสมบัติ)."""
        return self._insp_w

    def _set_inspector(self, w):
        old = self._insp_w
        if old is not w:
            if old is not None:
                self._insp_slot.removeWidget(old); old.hide()
            self._insp_slot.addWidget(w); w.show()
            self._insp_w = w
            self._insp_scroll.verticalScrollBar().setValue(0)
        if old is not None and old is not w and not getattr(old, "_keep", False):
            old.setParent(None); old.deleteLater()
        self.edit_bar.setVisible(bool(self.cur) and self.props_on)

    def _apply_props_fold(self):
        c = self.props_collapsed
        self._insp_body.setVisible(not c)
        self.props_edge.setVisible(c)
        self.edit_bar.setFixedWidth(34 if c else 300)
        if hasattr(self, "a_fold"):
            self.a_fold.blockSignals(True); self.a_fold.setChecked(c); self.a_fold.blockSignals(False)

    def _set_props_collapsed(self, on: bool):
        """พับแผงขวาเข้าขอบ / กางออก — ค้างตามที่เลือก (ไม่กางเองตอนคลิกกล่อง) และจำไว้ครั้งหน้า."""
        self.props_collapsed = bool(on)
        self._save_pref("props_collapsed", self.props_collapsed)
        self._apply_props_fold()
        self.state_label.setText(tr("[พับแผง] แผงคุณสมบัติพับเข้าขอบขวา — กดแถบ 'คุณสมบัติ' ที่ขอบเพื่อกางออก" if on
                                 else "[กางแผง] แผงคุณสมบัติกางค้างไว้"))

    def _save_pref(self, key, value):
        i18n.put(**{key: value})

    def _set_props_on(self, on: bool):
        """เปิด/ปิดแผงคุณสมบัติด้านขวา (จำไว้ครั้งหน้า). ปิดแล้วยังพิมพ์/แก้ได้ด้วยคีย์บอร์ดตามปกติ."""
        self.props_on = on
        self._save_pref("props_panel", on)
        self.edit_bar.setVisible(bool(self.cur) and on)

    def _props_idle(self):
        """แผงขวาตอนไม่มีอะไรให้ปรับ: แสดงค้างไว้ (ไม่หาย-โผล่) + บอกว่าต้องทำอะไรถึงจะปรับได้."""
        if getattr(self, "props_panel", None) is None:
            f = QFrame(); f.setObjectName("inspector"); f.setAttribute(Qt.WA_StyledBackground, True)
            f._keep = True
            v = QVBoxLayout(f); v.setContentsMargins(16, 14, 16, 16); v.setSpacing(10)
            t = QLabel(tr("คุณสมบัติ")); ft = t.font(); ft.setPointSizeF(ft.pointSizeF() * 1.5); t.setFont(ft)
            f.sub = QLabel(""); f.sub.setObjectName("sub"); f.sub.setWordWrap(True)
            f.status = QLabel(""); f.status.setWordWrap(True); f.status.setStyleSheet("font-weight:bold;")
            hint = QLabel(tr("• คอมเมนต์ → คลิกบนหน้าเพื่อวางกล่องข้อความ แล้วปรับฟอนต์/ขนาด/เส้นกรอบ/พื้นหลังที่นี่\n"
                          "• แก้ข้อความ → คลิกย่อหน้าแล้วปรับฟอนต์/ขนาดที่นี่\n"
                          "• ช่องฟอร์ม → คลิกช่องแล้วพิมพ์ในช่องได้เลย ปรับฟอนต์/ขนาด/สีที่นี่\n"
                          "• คลิกกล่องข้อความที่มีอยู่ → ปรับรูปแบบกล่องนั้นได้ทันที\n"
                          "• รูป: Ctrl+V วางรูปที่คัดลอกไว้ / Ctrl+Shift+I แทรกรูปจากไฟล์ → ปรับตำแหน่ง/ขนาด/ความละเอียดที่นี่\n"
                          "• พับแผงนี้เข้าขอบ: ปุ่ม 'พับเข้าขอบ ▸' ด้านบน หรือ Shift+F4 (กางคืน: กดแถบที่ขอบขวา)"))
            hint.setObjectName("sub"); hint.setWordWrap(True)
            for w in (t, f.sub, f.status, hint):
                v.addWidget(w)
            v.addStretch(1)
            self.props_panel = f
        f = self.props_panel
        it = self.viewer.selected_ann(self.viewer.sel_ann[0]) if self.cur and self.viewer.sel_ann else None
        if it is not None:
            f.sub.setText(tr(f"เลือกอยู่: {tr(ann_name(it))} หน้า {self.viewer.sel_ann[0] + 1}"))
            f.status.setText(tr("[เลือกอยู่] Delete = ลบ • คลิกขวา = เมนู"))
        else:
            f.sub.setText(tr("ยังไม่ได้เลือกอะไร"))
            f.status.setText(tr("[ว่าง] ไม่มีค่าให้ปรับตอนนี้"))
        self._set_inspector(f)

    # ---- แผงภาษา OCR (core/ocr_ui.py)
    def show_ocr_panel(self):
        """แผงขวา: หน้านี้อ่านเป็นภาษาอะไร เลือกภาษาแล้วอ่านซ้ำ."""
        if not self.cur or not self.doc:
            return
        if not self.tess_exe or not self.tessdata:
            QMessageBox.warning(self, APP_NAME, tr("เลือกภาษาไม่ได้ — ไม่พบ Tesseract หรือโมเดลภาษาในโฟลเดอร์โปรแกรม"))
            return
        self.viewer.finish_inline()
        if getattr(self, "ocr_panel", None) is None:
            self.ocr_panel = p = OcrPanel(ocrlang.have(self.tessdata))
            p.read.connect(self._read_again); p.closed.connect(self._close_ocr_panel)
        if not self.props_on:                 # ผู้ใช้สั่งเปิดแผงนี้เอง: แผงขวาที่ปิด/พับไว้ต้องออกมา ไม่ใช่กดแล้วเงียบ
            self.a_panel.setChecked(True); self.props_on or self._set_props_on(True)
        if self.props_collapsed:
            self._set_props_collapsed(False)
        self._set_inspector(self.ocr_panel)
        self._ocr_sync()

    def _close_ocr_panel(self):
        if self._ocr_open():
            self._insp_w = None; self._insp_slot.removeWidget(self.ocr_panel); self.ocr_panel.hide()
        self._edit_bar_idle()

    def _ocr_open(self) -> bool:
        p = getattr(self, "ocr_panel", None)
        return p is not None and self._insp_w is p

    def _ocr_sync(self):
        """แผงภาษา/แถวภาษาตามหน้าและไฟล์ที่กำลังดู."""
        if not self.cur or not self.doc:
            return
        if not self._ocr_open():
            return self._lang_row_sync() if self.mode == "edittext" else None
        st = self.cur; i = max(0, min(st.viewer.current, st.doc.page_count - 1))
        key = st.viewer.page_keys[i]
        self.ocr_panel.show_page((id(st), key), i + 1, st.doc.page_count, st.ocr_reads.get(key), st.ocr_langs)

    def _read_again(self, langs: list, whole: bool):
        """ปุ่ม 'อ่านซ้ำ' ในแผงภาษา."""
        st = self.cur
        if not st or not st.doc:
            return
        self._start_ocr([st], many=False, again=langs, page=None if whole else st.viewer.current)

    def _lang_row_sync(self):
        """แถว 'อ่านเป็น …' ในแผงแก้ข้อความ (ตอนยังไม่ได้เลือกย่อหน้า) — เฉพาะหน้าที่ข้อความมาจาก OCR."""
        st, f = self.cur, self._insp_w
        if not st or not st.doc or not hasattr(f, "lang") or not self.tess_exe or not self.tessdata:
            return
        i = max(0, min(st.viewer.current, st.doc.page_count - 1))
        ocr = any(ln.ocr for p in st.viewer.paras_on(i) for ln in p.lines)
        want = (ocr, st.ocr_reads.get(st.viewer.page_keys[i])) if ocr else None
        if f.lang and f.lang[0] == want:
            return
        if f.lang:
            f.layout().removeWidget(f.lang[1]); f.lang[1].hide(); f.lang[1].deleteLater(); f.lang = None
        if want:
            f.lang = want, LangRow(want[1], self.show_ocr_panel)
            f.layout().insertWidget(2, f.lang[1])

    def _edit_bar_idle(self):
        if not self.cur:
            self.edit_bar.hide()
            return
        if self.mode != "edittext":
            if not self._tb_sync() and not self._ocr_open():
                self._props_idle()
            return
        if self._drawn_selected() and self._draw_sync():
            return
        if self._area_sync() or self._img_sync() or self._ocr_open():
            return
        f = QFrame()
        fb = QComboBox(); fb.addItem(tr("ฟอนต์: อัตโนมัติ (แนะนำ)"))
        sz = chrome.NumBox(); sz.setSpecialValueText(tr("ขนาด — pt"))
        ws = [fb, QLabel(tr("ฟอนต์: —")), sz, QCheckBox(tr("ดันเนื้อหาด้านล่างลง")), QCheckBox(tr("ย่อให้พอดีที่เดิม"))]
        v = self.viewer
        n = sum(b.value is None and not b.said and not b.nth and not b.table for b in v.holes_on(v.current)) if v.doc is not None and v.pages and 0 <= v.current < v.doc.page_count else 0
        status = QLabel(tr(f"[แบบฟอร์ม] หน้านี้มีช่องว่าง {n} ช่อง — คลิกที่ ........ หรือช่อง □ ○ แล้วพิมพ์ได้เลย" if n >= 3 else "[รอเลือก] คลิกย่อหน้าที่จะแก้ข้อความ"))
        status.setWordWrap(True)
        hint = QLabel(tr("ลากคลุมพื้นที่ = เลือกทั้งกล่องพร้อมข้อความข้างใน แล้วย้าย ย่อ-ขยาย หรือลบ • คลิกเส้น กรอบ รูป หรือลายเซ็น = เลือกชิ้นนั้น • ลากขอบกรอบข้อความ = ย้าย • ลากลูกศรกึ่งกลางขอบ = ปรับขนาดกรอบ • Esc = ออกจากโหมดแก้ไข"))
        bs = [QPushButton(tr("ลบย่อหน้า")), QPushButton(tr("ยกเลิก")), QPushButton(tr("ตกลง"))]
        for w in ws + bs:
            w.setEnabled(False)
        status.setStyleSheet("font-weight:bold;")
        style = chrome.StyleRow(); style.setEnabled(False)
        chrome.build_inspector(f, "ข้อความ", "ยังไม่ได้เลือกย่อหน้า", ws[0], ws[1], ws[2], style, ws[3], ws[4],
                               status, hint, *bs)
        f.lang = None
        self._set_inspector(f)
        self._lang_row_sync()

    def _build_update_bar(self):
        bar = chrome.tool_bar(tr("อัปเดต"), "updbar"); bar.setMovable(False)
        bar.toggleViewAction().setVisible(False)       # ไม่ให้เมนูคลิกขวาของแถบเปิดแถบเปล่าขึ้นมา
        self.addToolBarBreak(); self.addToolBar(Qt.TopToolBarArea, bar)
        self.upd_label = QLabel(""); self.upd_label.setStyleSheet("padding:4px 8px;")
        bar.addWidget(self.upd_label)
        b1 = QPushButton(tr("อัปเดตเลย")); b1.clicked.connect(self.start_update)
        b2 = QPushButton(tr("ดูว่ามีอะไรใหม่")); b2.clicked.connect(self._show_notes)
        b3 = QPushButton(tr("ไว้ทีหลัง")); b3.clicked.connect(lambda: bar.hide())
        for b in (b1, b2, b3):
            bar.addWidget(b)
        bar.hide()
        self.upd_bar, self.upd_rel = bar, None

    def tell_updated(self):
        """เปิดมาหลังติดตั้งรุ่นใหม่เสร็จ."""
        if "--updated" in sys.argv:
            sys.argv.remove("--updated")
            self.log(TAG_OK, f"อัปเดตเป็น v{VERSION} เรียบร้อย")
            self.state_label.setText(tr(f"[สำเร็จ] อัปเดตเป็น v{VERSION} แล้ว"))

    def check_update(self, manual: bool):
        if manual and getattr(self, "_install_on_exit", False) and self.upd_rel:
            QMessageBox.information(self, APP_NAME, tr(f"โหลด v{self.upd_rel.version} ไว้แล้ว — จะติดตั้งตอนปิดโปรแกรม\n(ตอนนี้ v{VERSION})"))
            return
        if manual:
            self.state_label.setText(tr(f"[กำลังตรวจ] ตรวจสอบเวอร์ชันล่าสุด… (ตอนนี้ v{VERSION})"))
        self._upd_manual = manual
        t = UpdateCheck()
        t.found.connect(lambda rel, m=manual: self._here() and self._on_update_found(rel, m))
        t.failed.connect(lambda e, m=manual: self._here() and self._on_update_error(e, m))
        _run(t)

    def _here(self) -> bool:
        """หน้าต่างนี้ยังเปิดอยู่ไหม (ผลจากเบื้องหลังอาจกลับมาหลังผู้ใช้ปิดหน้าต่างไปแล้ว)."""
        return isValid(self) and self.isVisible()

    def _on_update_error(self, e, manual=False):
        self.log(TAG_WARN if manual else TAG_INFO, f"ตรวจสอบอัปเดตไม่ได้: {e}")
        if manual:
            QMessageBox.warning(self, APP_NAME, tr(f"ตรวจสอบอัปเดตไม่ได้ (เช็กอินเทอร์เน็ต)\n{e}"))

    def _on_update_found(self, rel, manual=False):
        """เทียบเลขรุ่นก่อนเสมอ: ล่าสุดแล้ว = ซ่อนแถบอัปเดต (ถ้าค้างอยู่) + แจ้งว่าล่าสุด, ใหม่กว่า = แจ้ง/ถาม."""
        from core.updater import parse_version
        if rel is None or parse_version(rel.version) <= parse_version(VERSION):
            self.upd_bar.hide(); self.upd_rel = None
            if manual:
                self.state_label.setText(tr(f"[ล่าสุดแล้ว] ใช้ v{VERSION} ซึ่งเป็นเวอร์ชันล่าสุด"))
                QMessageBox.information(self, APP_NAME, tr(f"ใช้เวอร์ชันล่าสุดอยู่แล้ว (v{VERSION})"))
            return
        self.upd_rel = rel
        self.log(TAG_INFO, f"มีเวอร์ชันใหม่ v{rel.version} (ตอนนี้ v{VERSION})")
        if manual:   # กดตรวจเอง: ถามเลย ไม่ต้องขึ้นแถบค้าง
            self.upd_bar.hide()
            self.state_label.setText(tr(f"[อัปเดต] มีเวอร์ชันใหม่ v{rel.version} (ตอนนี้ v{VERSION})"))
            self.start_update()
            return
        self.upd_label.setText(tr(f"[อัปเดต] มีเวอร์ชันใหม่ v{rel.version}  (ตอนนี้ v{VERSION})"))
        self.upd_bar.show()

    def _show_notes(self):
        if self.upd_rel:
            QMessageBox.information(self, tr(f"มีอะไรใหม่ใน v{self.upd_rel.version}"),
                                    tr(self.upd_rel.notes or "(ไม่มีรายละเอียด)"))

    def start_update(self):
        from core.updater import can_self_update
        rel = self.upd_rel
        if not rel:
            return
        if not can_self_update():
            QMessageBox.information(self, APP_NAME, tr("อัปเดตอัตโนมัติใช้ได้เฉพาะ PDFThai.exe บน Windows\n"
                                    f"ดาวน์โหลดเองได้ที่:\n{rel.page}"))
            return
        if QMessageBox.question(self, tr("อัปเดต"), tr(f"มีเวอร์ชันใหม่: v{rel.version} (ตอนนี้ v{VERSION})\nอัปเดตเลยไหม?\n\n"
                                "โปรแกรมจะโหลดเฉพาะไฟล์ที่เปลี่ยน แล้วถามก่อนปิดเพื่อติดตั้ง")) != QMessageBox.Yes:
            return
        self.upd_prog = QProgressDialog(tr("กำลังเตรียม…"), tr("ยกเลิก"), 0, 0, self)
        self.upd_prog.setWindowTitle(tr(f"อัปเดตเป็น v{rel.version}"))
        self.upd_prog.setWindowModality(Qt.WindowModal); self.upd_prog.setMinimumDuration(0)
        self.upd_prog.setMinimumWidth(460)
        self._dl = UpdateDownload(rel)
        self.upd_prog.canceled.connect(lambda: setattr(self._dl, "cancel", True))

        def prog(msg, d, t):
            if not self._here():
                return
            if t:
                self.upd_prog.setMaximum(1000); self.upd_prog.setValue(int(d / t * 1000))
                msg += f"\n{d / 2**20:.1f} / {t / 2**20:.1f} MB"
            else:
                self.upd_prog.setMaximum(0)
            self.upd_prog.setLabelText(tr(msg))
        self._dl.progressed.connect(prog)
        self._dl.done.connect(self._update_downloaded)
        self._dl.failed.connect(self._update_failed)
        _run(self._dl)

    def _update_failed(self, e):
        self.upd_prog.close(); self.upd_prog.deleteLater()
        self.log(TAG_ERR, f"อัปเดตไม่สำเร็จ: {e}")
        if "ยกเลิก" not in e:
            QMessageBox.warning(self, APP_NAME, tr(f"อัปเดตไม่สำเร็จ:\n{e}\n\nดาวน์โหลดเองได้ที่:\n{self.upd_rel.page}"))

    def _update_downloaded(self, n, nbytes):
        self.upd_prog.close(); self.upd_prog.deleteLater()
        self.log(TAG_OK, f"โหลดอัปเดตแล้ว: {n} ไฟล์ ({nbytes / 2**20:.1f} MB)")
        _when_free(lambda: self._here() and self._ask_install(n, nbytes))      # อีกหน้าต่างอาจถามอะไรค้างอยู่

    def _ask_install(self, n, nbytes):
        from core.updater import apply_and_restart
        if QMessageBox.question(self, tr("ติดตั้งอัปเดต"),
                                tr(f"โหลด v{self.upd_rel.version} เสร็จแล้ว ({n} ไฟล์, {nbytes / 2**20:.1f} MB)\n"
                                "ปิดโปรแกรมเพื่อติดตั้งและเปิดใหม่เลยไหม?\n\n"
                                "(ถ้าเลือก No จะติดตั้งให้ตอนปิดโปรแกรมครั้งถัดไป)")) == QMessageBox.Yes:
            if not self._confirm_all():
                return
            for st in self._states():
                st.dirty = False
            apply_and_restart()
            QApplication.quit()
        else:
            self._install_on_exit = True
            self.upd_bar.hide()

    # ------------------------------------------------------------ print
    def print_doc(self):
        from core.printdialog import PrintDialog
        from core.printjob import paint_pages
        self.viewer.finish_inline()      # พิมพ์ค้างอยู่: ต้องออกกระดาษด้วย
        dlg = PrintDialog(self, self.doc, self.viewer.current, self.thumbs.selected_pages())
        if not dlg.printers:
            self.log(TAG_WARN, "ไม่พบเครื่องพิมพ์ในเครื่องนี้ — ติดตั้งเครื่องพิมพ์ใน Windows ก่อน")
        if self._ask(dlg) != QDialog.Accepted:
            return
        opts, printer = dlg.opts, dlg.printer
        prog = QProgressDialog(tr("กำลังส่งงานพิมพ์…"), tr("ยกเลิก"), 0, len(opts.pages), self)
        prog.setWindowTitle(tr("พิมพ์")); prog.setWindowModality(Qt.WindowModal); prog.setMinimumDuration(300)

        def cb(n, total):
            prog.setValue(n); prog.setLabelText(tr(f"กำลังส่งหน้า {min(n + 1, total)} / {total} ไปที่ {printer.printerName()}"))
            QApplication.processEvents()
            return not prog.wasCanceled()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            done = paint_pages(self.doc, printer, opts, cb)
        except Exception as e:
            self.log(TAG_ERR, f"พิมพ์ไม่สำเร็จ: {e}")
            QMessageBox.critical(self, APP_NAME, tr(f"พิมพ์ไม่สำเร็จ:\n{e}")); return
        finally:
            QApplication.restoreOverrideCursor(); prog.close(); prog.deleteLater()
        if done < len(opts.pages):
            self.log(TAG_WARN, f"ยกเลิกการพิมพ์ (ส่งไปแล้ว {done} หน้า)")
        else:
            self.log(TAG_OK, f"ส่งงานพิมพ์ {done} หน้า × {printer.copyCount()} ชุด ไปที่ {printer.printerName()}")
            self.state_label.setText(tr(f"[สำเร็จ] ส่งงานพิมพ์แล้ว {done} หน้า"))

    # ------------------------------------------------------------ tools
    def run_ocr(self):
        """OCR ทุกหน้าของไฟล์ที่ดูอยู่."""
        if self.cur and self.doc:
            self._start_ocr([self.cur], many=False)

    def run_ocr_all(self):
        """OCR ทุกแท็บที่เปิดอยู่ในหน้าต่างนี้ — หน้าที่มีข้อความแล้วข้าม ไฟล์ที่ไม่มีอะไรต้องอ่านไม่ถูกแก้."""
        sts = [st for st in self._states() if st.doc]
        if sts:
            self._start_ocr(sts, many=True)

    def _start_ocr(self, sts, many, again: list | None = None, page=None):
        """again = อ่านซ้ำด้วยภาษาชุดนี้ ([] = อัตโนมัติ), page = เฉพาะหน้านั้น."""
        if not self.tessdata:
            QMessageBox.warning(self, APP_NAME, tr("ไม่พบโมเดลภาษาไทย\nวางไฟล์ tha.traineddata ในโฟลเดอร์ tessdata ข้างโปรแกรม"))
            return
        if self.busy_active() and self.busy.modal:
            return
        import time
        from core.ocr import ocr_workers
        for st in sts:
            st.viewer.finish_inline()
        w0 = getattr(self, "_auto_ocr_worker", None)
        if w0 is not None and not w0.cancelled:      # OCR อัตโนมัติอ่านหน้าเดียวกันอยู่: หยุดก่อน ไม่ให้ข้อความซ้อน 2 ชุด
            self._cancel_auto_ocr(w0)
        names = [st.path.name if st.path else tr("ไม่มีชื่อ") for st in sts]
        docs = [st.doc if page is None else copy_pages(st.doc, [page]) for st in sts]
        total = sum(d.page_count for d in docs)
        self.worker = wk = OcrWorker([d.tobytes() for d in docs], self.tessdata, self.tess_exe,
                                       [st.language if again is None else "+".join(again) or ocrlang.AUTO for st in sts], again is not None, page)
        self._ocr_run = (sts, names, many)
        t0 = time.monotonic()
        per = OcrEta.expect(max(OcrEta.page_mp(p) for d in docs for p in d)) if total <= 50 else OcrEta.expect(8.7)
        prog = {"n": 0, "k": 0, "f": 0.0, "shown": 0.0, "t": t0}

        def cancel():
            wk.stop()
            self.busy.cancel_btn.setEnabled(False)
            self.busy.detail.setText(tr("กำลังยกเลิก…"))

        def page(n, _total, k, f):
            prog.update(n=n, k=k, f=f, t=time.monotonic())

        def detail():
            pg = f"{min(prog['n'] + 1, total)}/{total}"
            el = f"{time.monotonic() - t0:.0f}"
            if many:
                return tr(f"ไฟล์ {prog['k'] + 1}/{len(sts)}: {names[prog['k']]} • หน้า {pg} • {el} วินาที")
            return tr(f"หน้า {pg} • {el} วินาที")

        def tick():
            if wk.cancel:
                return
            f, el = prog["f"], time.monotonic() - t0
            # งานที่เหลือ: จากความเร็วจริงของหน้าที่เสร็จแล้ว (ยังไม่มี = เวลาที่จำไว้จากครั้งก่อน)
            whole = (prog["t"] - t0) / f if f > 0 else per * max(1.0, total / ocr_workers(total)[0])
            step = (ocr_workers(total)[0] + 1) / total      # เดาล่วงหน้าได้ไม่เกินหน้าที่กำลังอ่านพร้อมกัน
            est = min(max(f, OcrEta.frac(el, whole)), f + step, 0.99)
            prog["shown"] = max(prog["shown"], est)
            self.busy.set_progress(prog["shown"] * 100, detail(), estimated=True)
        self._busy_start(tr("อ่าน OCR ทุกแท็บ") if many else tr("อ่าน OCR"), detail(), modal=True, cancel=cancel)
        self._busy_fn = tick
        wk.progressed.connect(page)
        wk.finished_ok.connect(self._ocr_done)
        wk.failed.connect(self._ocr_failed)
        self.a_ocr.setEnabled(False)
        _run(wk)

    def _ocr_done(self, results):
        self.worker.wait(2000)
        self._busy_stop()
        sts, names, many = self._ocr_run
        cancelled, report = self.worker.cancel, []
        for st, name, r in zip(sts, names, results):
            try:
                state, n = self._apply_ocr(st, r, cancelled)
            except Exception as e:
                self._undo_half(st)
                self.log(TAG_ERR, f"วางข้อความ OCR ไม่สำเร็จ {name}: {e}")
                state, n = "fail", 0
            report.append((st, name, state, n))
        if not many:
            state, n = report[0][2:]
            if state == "cancel":
                self.log(TAG_WARN, "OCR ถูกยกเลิก — ไม่เปลี่ยนแปลงเอกสาร")
                self.state_label.setText(tr("[ยกเลิก] OCR ถูกยกเลิก — ไม่เปลี่ยนแปลงเอกสาร"))
            elif state == "none" and self.worker.again:
                self.log(TAG_WARN, "[ไม่เจอตัวหนังสือ] อ่านซ้ำแล้วไม่พบตัวหนังสือในภาพ — ข้อความเดิมอยู่ครบ ไฟล์ไม่ถูกแก้")
            elif state == "none":
                self.log(TAG_INFO, "ไม่มีหน้าที่ต้องอ่าน — ทุกหน้ามีข้อความอยู่แล้ว ไฟล์ไม่ถูกแก้")
                self.state_label.setText(tr("[ไม่ต้องอ่าน] ทุกหน้ามีข้อความอยู่แล้ว — ค้นหา/คัดลอกได้เลย"))
            elif state == "part":
                self.log(TAG_WARN, f"[ควรตรวจ] อ่านได้ {n} หน้า บางหน้าล้มเหลว")
            elif state == "fail":
                QMessageBox.critical(self, APP_NAME, tr("OCR ล้มเหลว — ดูรายละเอียดใน 'บันทึกการทำงาน'"))
        self._update_ui()
        self._ocr_sync()
        if many:
            self._ocr_report(report)

    def _apply_ocr(self, st, r, cancelled) -> tuple[str, int]:
        """วางผลลงแท็บนั้น. คืน (สถานะ, จำนวนหน้าที่อ่านได้): ok / part / none / cancel / fail / closed."""
        from core.ocr import apply_reads, read_log
        if st not in self._states() or not st.doc:
            return "closed", 0
        if not r["done"]:
            return "cancel" if cancelled else "fail", 0
        name = st.path.name if st.path else tr("ไม่มีชื่อ")
        if "out" in r:         # ตัวสำรองใน MuPDF: ได้เอกสารใหม่ทั้งไฟล์
            for line in r["log"]:
                self.log(TAG_INFO, line)
            n = sum("OCR แล้ว" in line for line in r["log"])
            if not n:
                return "none", 0
            self._snapshot(st)
            st.doc = r["out"]
            st.viewer.hits = []
            self._changed(f"OCR เสร็จ {name}: อ่านได้ {n} หน้า — ค้นหา/คัดลอกข้อความได้แล้ว", st=st)
            return "ok", n
        reads, pages, again, only = r["reads"], [], r.get("again", False), r.get("page")
        if only is not None:
            reads[0].page = only          # อ่านจากสำเนาที่มีหน้าเดียว
        if any(x.lines for x in reads):
            self._snapshot(st)
            pages = apply_reads(st.doc, reads, again=again)
            if again and only is None:        # ทั้งไฟล์: หน้าที่อ่านทีหลังใช้ภาษาเดียวกัน (ยกเลิก/ไม่สำเร็จ = ไม่เปลี่ยน)
                st.ocr_langs = None if r["lang"] == ocrlang.AUTO else r["lang"].split("+")
            if not pages:
                st.history.pop()       # วางไม่ได้สักหน้า: ไฟล์ไม่ถูกแตะ
        bad = [x for x in reads if x.kind == "error"]
        for line in read_log([x for x in reads if x.kind != "skip"]):
            self.log(TAG_INFO, f"{name} — {tr(line)}")      # แปลเฉพาะข้อความ: ชื่อไฟล์นำหน้าทำให้หาคำแปลทั้งบรรทัดไม่เจอ
        if not pages:
            return ("fail" if bad else "none"), 0
        st.viewer.hits = []
        for x in reads:        # คำที่อ่านไม่ชัด: ป้าย [ตรวจ] ในโหมดแก้ข้อความ
            rv = [pymupdf.Rect(b) * (72 / 300) for ln in x.lines for b in ln.get("review", [])]
            if rv:
                st.viewer.ocr_review[x.page] = rv
            elif again and x.page in pages:
                st.viewer.ocr_review.pop(x.page, None)
            if x.page in pages:
                st.ocr_reads[st.viewer.page_keys[x.page]] = ocr_ui.note(r.get("lang", st.language), x.lines)
        langs = ocrlang.label({k for i in pages for k in st.ocr_reads[st.viewer.page_keys[i]].langs})
        self._changed(f"OCR เสร็จ {name}: อ่านได้ {len(pages)} หน้า ({langs}) — ค้นหา/คัดลอกข้อความได้แล้ว", st=st)
        st.auto_ocr_tried.update(x.page for x in reads if x.kind != "error")
        self.log(TAG_WARN, "ตรวจทานผลเสมอ: Tesseract อาจอ่านวรรณยุกต์ (่ ้) หลุด", show=False)
        return ("part" if bad else "ok"), len(pages)

    def _ocr_report(self, report):
        """สรุปผลทีละไฟล์เป็นข้อความ + ปุ่มบันทึกทุกไฟล์ที่อ่านแล้ว (ไม่บันทึกทับให้เองโดยไม่ถาม)."""
        text = {"ok": "[สำเร็จ] อ่านได้ {} หน้า", "part": "[ควรตรวจ] อ่านได้ {} หน้า บางหน้าล้มเหลว",
                "none": "[ข้าม] มีข้อความอยู่แล้ว ไฟล์ไม่ถูกแก้", "cancel": "[ยกเลิก] ยังไม่ได้อ่านให้ครบ ไฟล์ไม่ถูกแก้",
                "fail": "[ล้มเหลว] อ่านไม่ได้ ไฟล์ไม่ถูกแก้", "closed": "[ข้าม] แท็บถูกปิดไปแล้ว"}
        done = [x for x in report if x[2] in ("ok", "part")]
        savable = [x[0] for x in done if x[0].path]
        d = QDialog(self); d.setWindowTitle(tr("ผล OCR ทุกแท็บ")); d.resize(720, 420)
        v = QVBoxLayout(d)
        v.addWidget(QLabel(tr(f"อ่านแล้ว {len(done)} จาก {len(report)} ไฟล์ — ยังไม่ได้บันทึกลงไฟล์")))
        tb = QTableWidget(len(report), 2, d); tb.setHorizontalHeaderLabels([tr("ไฟล์"), tr("ผล")])
        tb.verticalHeader().hide(); tb.setEditTriggers(QTableWidget.NoEditTriggers)
        tb.setSelectionBehavior(QTableWidget.SelectRows)
        for k, (st, name, state, n) in enumerate(report):
            msg = tr(text[state].format(n))
            if state in ("ok", "part") and not st.path:
                msg += tr(" — ยังไม่มีชื่อไฟล์ ต้องกดบันทึกเอง")
            for c, t in enumerate((name, msg)):
                it = QTableWidgetItem(t); it.setToolTip(t); tb.setItem(k, c, it)
        tb.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        tb.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        tb.cellDoubleClicked.connect(lambda r, _c: report[r][0] in self._states()
                                     and self.tabs.setCurrentIndex(self._states().index(report[r][0])))
        v.addWidget(tb, 1)
        note = QLabel(tr("OCR ยังอ่านผิดได้ โดยเฉพาะตัวเลขและชื่อเฉพาะ — ตรวจก่อนนำไปใช้ • ดับเบิลคลิก = ไปที่แท็บนั้น"))
        note.setWordWrap(True); v.addWidget(note)
        h = QHBoxLayout(); h.addStretch(1)
        later = QPushButton(tr("ปิด (บันทึกเองทีหลัง)")); later.clicked.connect(d.reject); h.addWidget(later)
        save = QPushButton(tr(f"บันทึกทับไฟล์เดิม {len(savable)} ไฟล์")); save.setEnabled(bool(savable)); h.addWidget(save)
        save.setToolTip(tr("บันทึกเฉพาะไฟล์ที่อ่าน OCR ได้ — รวมการแก้ไขอื่นที่ค้างอยู่ในไฟล์นั้นด้วย"))
        save.clicked.connect(lambda: (d.accept(), self._save_states(savable)))
        later.setDefault(True)
        v.addLayout(h)
        d.setAttribute(Qt.WA_DeleteOnClose)
        self._ocr_dlg = d
        d.open()

    def _save_quiet(self, sts) -> tuple[int, list, list]:
        """บันทึกทับทีละไฟล์โดยไม่ถาม. คืน (จำนวนที่สำเร็จ, [(ไฟล์, ข้อผิดพลาด)], [ไฟล์ที่ผู้ใช้ต้องตัดสินใจเอง: ไม่ทับให้])."""
        ok, bad, held = 0, [], []
        for st in sts:
            if not st.path or st.signed or safefile.changed(st.path, st.disk, st.digest) == "changed":
                held.append(st); continue
            try:
                st.digest = self._write(str(st.path), st)
                st.dirty = False; st.disk = recovery.stamp(st.path); ok += 1
                self.log(TAG_OK, f"บันทึกแล้ว: {st.path} ({(st.disk or (0, 0))[1] / 1024:,.0f} KB)")
                self.tabs.setTabText(self.tabs.indexOf(st.viewer), st.path.name)
            except Exception as e:
                bad.append((st, e))
                self.log(TAG_ERR, f"บันทึกไม่สำเร็จ: {st.path.name}: {e} (ไฟล์อาจเปิดอยู่ในโปรแกรมอื่น)")
        self._update_ui()
        return ok, bad, held

    def _save_states(self, sts):
        ok, bad, held = self._save_quiet([st for st in sts if st in self._states() and st.path])
        bad = [st.path.name for st, _e in bad]; held = [st.path.name + " — " + tr("มีลายเซ็นดิจิทัล" if st.signed else "มีคนอื่นแก้ไฟล์นี้") for st in held]
        if bad or held:
            self.state_label.setText(tr(f"[เตือน] บันทึกได้ {ok} ไฟล์ ไม่สำเร็จ {len(bad) + len(held)} ไฟล์"))
            QMessageBox.warning(self, APP_NAME, tr("\n\n".join(filter(None, [
                bad and tr("บันทึกไม่สำเร็จ (ไฟล์อาจเปิดอยู่ในโปรแกรมอื่น):") + "\n" + "\n".join(bad),
                held and tr("[ยังไม่ได้บันทึก] ไฟล์เหล่านี้ต้องไปที่แท็บนั้นแล้วกดบันทึกเอง:") + "\n" + "\n".join(held)]))))
        else:
            self.state_label.setText(tr(f"[บันทึกแล้ว] {ok} ไฟล์"))

    def _ocr_failed(self, msg):
        self._busy_stop()
        self.log(TAG_ERR, f"OCR ล้มเหลว: {msg}")
        QMessageBox.critical(self, APP_NAME, tr(f"OCR ล้มเหลว:\n{msg}"))
        self._update_ui()

    def compress(self):
        q = dialogs.pick_item(self, "ลดขนาดไฟล์", "ระดับ:", [
            "มาตรฐาน (รูป 150 dpi, คุณภาพ 75%)", "เล็กที่สุด (รูป 96 dpi, คุณภาพ 60%)",
            "คุณภาพสูง (รูป 220 dpi, คุณภาพ 85%)"])
        if q is None:
            return
        dpi, qual = ((150, 75), (96, 60), (220, 85))[q]
        self.viewer.finish_inline()
        before = len(self.doc.tobytes(deflate=True))       # บีบอัดแบบเดียวกับตอนบันทึก ไม่งั้นบอกว่าลดได้เกินจริง

        def small():
            out = shrink(self.doc, dpi, qual)          # ตรวจทุกหน้าว่าหน้าตาเหมือนเดิม (กฎข้อ 4)
            self.viewer.renumbered()         # garbage จัดเลขวัตถุใหม่ในไฟล์ที่เปิดอยู่ด้วย (กฎข้อ 10)
            return out
        ok, out = self._attempt("ลดขนาด", small, self.doc.page_count)
        if not ok:
            return
        after, kept = out
        if after > before * 0.98:
            self._rollback()             # ไม่เล็กลง: คงรูปความละเอียดเดิมไว้
            return self.log(TAG_WARN, f"[ไม่ได้ลด] ไฟล์นี้เล็กอยู่แล้ว ({before / 1024:,.0f} KB) — ไฟล์ไม่ถูกแก้")
        self._changed(f"ลดขนาด: {before / 1024:,.0f} KB → ประมาณ {after / 1024:,.0f} KB "
                      f"({(1 - after / max(before, 1)):.0%} เล็กลง) — กดบันทึกเพื่อเก็บ")
        if kept:
            self.log(TAG_WARN, f"คงรูปเดิมไว้ {kept} หน้า เพราะย่อแล้วหน้าตาเปลี่ยน")

    def export_text(self):
        self.viewer.finish_inline()
        text = "\n\n".join(normalize_thai(p.get_text(flags=FLAGS_TEXT)) for p in self.doc)      # อ่านจากไฟล์ตอนนี้เสมอ (รวมชั้นข้อความ OCR และที่แก้หลัง OCR)
        if not text.strip():
            QMessageBox.information(self, APP_NAME, tr("ไม่มีข้อความ — ถ้าเป็นไฟล์สแกน ให้ทำ OCR ก่อน")); return
        default = str(self.path.with_suffix(".txt")) if self.path else ""
        f = dialogs.pick_save(self, "ส่งออกข้อความ", default, "ข้อความ (*.txt)")
        if f and self._exported(f, lambda: safefile.put(f, text.replace("\n", os.linesep).encode("utf-8-sig"))):
            self.log(TAG_OK, f"ส่งออกข้อความแล้ว: {f}")

    def export_images(self):
        self.viewer.finish_inline()
        d = dialogs.pick_folder(self, "เลือกโฟลเดอร์ที่จะบันทึกรูป")
        if not d:
            return
        dpi, ok = QInputDialog.getInt(self, tr("ส่งออกเป็นรูปภาพ"), tr("ความละเอียด (dpi):"), 150, 72, 600)
        if not ok:
            return
        stem = self.path.stem if self.path else "page"
        out = [Path(d) / f"{stem}_{i + 1:03d}.png" for i in range(self.doc.page_count)]; old = sum(f.exists() for f in out)
        if old and QMessageBox.question(self, APP_NAME, tr(f"[มีรูปชื่อเดียวกันอยู่แล้ว {old} ไฟล์] ในโฟลเดอร์นี้ เขียนทับไหม?\n\n{d}")) != QMessageBox.Yes:
            return self.state_label.setText(tr("[ยังไม่ได้ส่งออก] ไฟล์รูปเดิมไม่เปลี่ยน"))
        if self._exported(d, lambda: [safefile.put(f, p.get_pixmap(dpi=dpi).tobytes("png")) for f, p in zip(out, self.doc)]):
            self.log(TAG_OK, f"ส่งออก {self.doc.page_count} รูป ไปที่ {d}")


def main():
    if "--selftest" in sys.argv:
        from core.selftest import run
        sys.exit(run())
    if sys.platform == "win32":   # ไอคอนบนแถบงานเป็นของ PDFThai (ไม่ใช่ของ Python)
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PDFThai.PDFThai")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    chrome.apply(app)
    ico = app_dir() / "assets" / "icon.png"
    if ico.exists():
        app.setWindowIcon(QIcon(str(ico)))
    files = [os.path.abspath(a) for a in sys.argv[1:] if not a.startswith("--") and a.lower().endswith(".pdf")]      # ไม่ใช่ resolve(): ไดรฟ์ Z: จะกลายเป็นชื่อเซิร์ฟเวอร์เต็มที่ผู้ใช้ไม่รู้จัก
    from core import single
    single.DOOR = door = single.Door()
    if not door.enter(files):        # เปิดอยู่แล้ว (หรือกำลังเปิด): ส่งไฟล์ไปเป็นแท็บในตัวนั้น แล้วจบ
        sys.exit(0)
    i18n.install(app)
    go, upd_warn = _startup_update(door.files)
    if not go:
        door.leave(); sys.exit(0)
    MainWindow.startup_checked = upd_warn is None
    w = MainWindow()
    sys.excepthook = _on_crash
    app.commitDataRequest.connect(lambda _m: _last_backup(), Qt.DirectConnection)       # Windows กำลังปิดเครื่อง: เก็บงานที่ยังไม่บันทึกไว้กู้คืน
    onscreen.open_window(w)
    if upd_warn:
        w.log(TAG_WARN, upd_warn); w.state_label.setText(tr("[เตือน] " + upd_warn))
    else:
        w.tell_updated()
    w.ipc = door.hand_over(w._ipc_receive)
    try:
        from core import winassoc
        if winassoc.available() and winassoc.refresh_if_moved():
            w.log(TAG_INFO, "ย้ายโฟลเดอร์โปรแกรมแล้ว — อัปเดตการเปิดไฟล์ PDF ให้ชี้ที่ใหม่")
    except Exception:
        pass
    try:
        w.offer_recovery()
    except Exception as e:              # กู้ไม่ได้ ต้องไม่ทำให้เปิดโปรแกรมไม่ได้
        w.log(TAG_ERR, f"กู้คืนไม่สำเร็จ: {e}")
    for a in _reopen_files() + door.files:        # อ่านตรงนี้: ไฟล์ที่เลือกพร้อมกันใน Explorer ทยอยมาถึงระหว่างเปิด
        w.load(a)
    global _LOOPS
    _LOOPS = 1
    code = app.exec()
    release_clipboard()
    if _threads_left():              # ทิ้ง thread ที่ยังทำงาน = Windows ขึ้นว่าโปรแกรมหยุดทำงาน: จบทันทีแทน
        recovery.STORE.pool.shutdown(); os._exit(code)
    sys.exit(code)


if __name__ == "__main__":
    main()
