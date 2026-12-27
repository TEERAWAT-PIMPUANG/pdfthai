"""แก้ข้อความบนหน้าโดยตรง (แบบ Acrobat): คลิกแล้วพิมพ์บนตัวหนังสือจริงของหน้า.

- คลิกเข้าไปแก้ ตัวหนังสือไม่ขยับ ไม่เปลี่ยนหน้าตา: ที่เห็นคือภาพหน้าเดิม กล่องพิมพ์โปร่งใส มีแค่เคอร์เซอร์กับสีคลุม
- พิมพ์แล้ว วาดใหม่เฉพาะแถวที่เปลี่ยน ด้วยแผนและตัววาดเดียวกับที่บันทึกลงไฟล์ (core/reflow.py) บรรทัดอื่นไม่แตะ
- หยุดพิมพ์ ~0.3 วินาที หน้ากระดาษแสดงผลจริงทั้งหน้า (ตารางด้านล่างถูกดันลง ฯลฯ)
- แถบขวา: ตกลง / ยกเลิก / ลบย่อหน้า / ดันเนื้อหาด้านล่าง / ย่อให้พอดี + สถานะเป็นข้อความ
- Ctrl+Enter หรือคลิกที่อื่นบนหน้า = ตกลง, Esc = ยกเลิก
- ลากลูกศรกึ่งกลางขอบกรอบ = ปรับขนาดกรอบ (core/boxsize.py) ทั้งระหว่างพิมพ์ (InlineTextEditor) และตอนยังไม่ได้พิมพ์ (BoxDrag)
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from itertools import accumulate

import pymupdf
from PySide6.QtCore import QMimeData, QObject, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPixmap, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFrame, QPushButton,
                               QSizePolicy, QTextEdit)

from . import boxsize, chrome, reflow
from .chrome import NumBox, StyleRow, WrapLabel, build_inspector
from .i18n import tr
from .keys import real_key
from .textedit import BlockEditor, BlockOptions, BlockResult, Paragraph, clean_text, draw_underlines
from .thaitext import tokenize

# รูปแบบที่ผู้ใช้ตั้งทีละตัว เก็บไปกับตัวอักษรในกล่องพิมพ์ (พิมพ์แทรก/ลบแล้วยังตามไปถูกที่): 1 = ใช่, 2 = ไม่
_P_BOLD, _P_ITALIC, _P_UNDER = 0x100000 + 11, 0x100000 + 12, 0x100000 + 13


def _label(names: str) -> str:
    """ชื่อฟอนต์หลายตัวต่อกัน: แปลทีละตัว."""
    return " / ".join(tr(n) for n in names.split(" / "))


@dataclass
class _Line:
    """แถวบนจอ (px บนหน้า): เคอร์เซอร์ตำแหน่ง a+i อยู่ที่ xs[i]."""
    a: int
    end: int             # ตำแหน่งเคอร์เซอร์สุดท้ายของแถว (แถวที่ตัดบรรทัดเอง = ต้นแถวถัดไป)
    xs: list
    top: float
    bottom: float
    base: float
    soft: bool           # แถวถัดไปต่อจากแถวนี้โดยไม่ได้กด Enter
    gap: bool            # มีช่องว่างท้ายแถว


SIDE_CURSOR = {"l": Qt.SizeHorCursor, "r": Qt.SizeHorCursor, "t": Qt.SizeVerCursor, "b": Qt.SizeVerCursor}


class _Edit(QTextEdit):
    """รับแป้นพิมพ์ เมาส์ คลิปบอร์ด และเลิกทำ แต่ไม่วาดตัวอักษรเอง (หน้ากระดาษวาดด้วยตัวเดียวกับผลจริง).
    เคอร์เซอร์ การคลุม และการคลิก ใช้ตำแหน่งตัวอักษรจาก rows ที่ InlineTextEditor คำนวณ."""
    submit = Signal()
    cancel = Signal()
    size_step = Signal(float)
    style_key = Signal(object)

    def __init__(self, parent):
        super().__init__(parent)
        self.rows: list[_Line] = []
        self.ink = chrome.paper("ink")
        self.words = str                              # ข้อความในกล่อง (ตั้งโดย InlineTextEditor)
        self._wide: list | None = None                # มีอักษรนอก BMP (อีโมจิ): Qt นับ 2 ตำแหน่ง
        self._on, self._tail, self._want, self._drag, self._twice = True, -1, None, None, -10**9
        self.live = None                              # InlineTextEditor: ลูกศรปรับขนาดกรอบที่ทับขอบของกล่องนี้
        self.setAcceptRichText(False)
        self.setAcceptDrops(False)
        self.setFrameShape(QFrame.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setLineWrapMode(QTextEdit.NoWrap)
        self.setStyleSheet("QTextEdit{background:transparent; border:none; padding:0; margin:0;}")
        self.viewport().setAutoFillBackground(False)
        self.viewport().setMouseTracking(True)
        self._blink = QTimer(self)
        self._blink.timeout.connect(self._flash)
        self.cursorPositionChanged.connect(self._moved)
        self.selectionChanged.connect(self.viewport().update)

    # ---- ตำแหน่งในข้อความ <-> ตำแหน่งของ Qt
    def set_rows(self, rows: list, text: str):
        self.rows = rows
        self._wide = [0, *accumulate(2 if c > "\uffff" else 1 for c in text)] if text and max(text) > "\uffff" else None
        self.viewport().update()

    def _out(self, i: int) -> int:
        return self._wide[min(i, len(self._wide) - 1)] if self._wide else i

    def _in(self, p: int) -> int:
        return next((i for i, v in enumerate(self._wide) if v >= p), len(self._wide) - 1) if self._wide else p

    def spot(self, pos: int | None = None) -> tuple[int, float]:
        """(แถว, x) ของเคอร์เซอร์."""
        p = self._in(self.textCursor().position() if pos is None else pos)
        k = max((i for i, r in enumerate(self.rows) if r.a <= p), default=0)
        if pos is None and k and self._tail == p == self.rows[k].a and self.rows[k - 1].soft:
            k -= 1                                    # กด End / คลิกท้ายแถว: อยู่ท้ายแถวนั้น ไม่ใช่ต้นแถวถัดไป
        r = self.rows[k]
        return k, r.xs[min(p - r.a, len(r.xs) - 1)]

    def _stops(self, k: int) -> list[int]:
        """ตำแหน่งที่วางเคอร์เซอร์ได้ในแถว k (สระ/วรรณยุกต์ไม่แยกจากพยัญชนะ)."""
        r = self.rows[k]
        last = r.end - (1 if r.soft and r.gap else 0)
        b = self.document().findBlock(self._out(r.a))
        lay, at = b.layout(), b.position()
        ok = [p for p in range(r.a, last + 1) if p in (r.a, last) or lay is None or lay.isValidCursorPosition(self._out(p) - at)]
        return ok or [r.a]

    def hit(self, x: float, y: float) -> tuple[int, bool]:
        """จุดบนหน้า (px) -> (ตำแหน่ง, อยู่ท้ายแถว)."""
        k = next((i for i, (a, b) in enumerate(zip(self.rows, self.rows[1:])) if y < (a.bottom + b.top) / 2), len(self.rows) - 1)
        r = self.rows[k]
        p = min(self._stops(k), key=lambda q: abs(r.xs[q - r.a] - x))
        return p, r.soft and p == r.end

    def _go(self, pos: int, keep: bool, tail: bool = False):
        c = self.textCursor()
        c.setPosition(self._out(pos), QTextCursor.KeepAnchor if keep else QTextCursor.MoveAnchor)
        self._tail = pos if tail else -1
        self.setTextCursor(c)
        self._show()

    def _moved(self):
        if self._tail != self._in(self.textCursor().position()):
            self._tail = -1
        self._show()

    # ---- วาดเคอร์เซอร์และสีคลุม
    def _origin(self) -> QPointF:
        return QPointF(self.pos() + self.viewport().pos())

    def caret(self) -> QRectF:
        k, x = self.spot()
        r = self.rows[k]
        return QRectF(x, r.top, max(1, self.cursorWidth()), r.bottom - r.top)

    def _show(self):
        self._on = True
        if self.hasFocus() and QApplication.cursorFlashTime() > 0:
            self._blink.start(QApplication.cursorFlashTime() // 2)
        self.viewport().update()

    def _flash(self):
        self._on = not self._on
        self.viewport().update()

    def focusInEvent(self, e):
        super().focusInEvent(e)
        self._show()

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self._blink.stop()
        self.viewport().update()

    def paintEvent(self, _e):
        if not self.rows:
            return
        p = QPainter(self.viewport())
        p.translate(-self._origin())
        c = self.textCursor()
        if c.hasSelection():
            col = QColor(self.palette().highlight().color()); col.setAlpha(100)
            a, z = self._in(c.selectionStart()), self._in(c.selectionEnd())
            for r in self.rows:
                s, e = max(a, r.a), min(z, r.end)
                more = 5 if a <= r.end < z and not r.soft else 0      # คลุมการขึ้นบรรทัดใหม่
                if s < e or more:
                    x0, x1 = r.xs[min(s, r.end) - r.a], r.xs[max(e, r.a) - r.a] + more
                    p.fillRect(QRectF(x0, r.top, x1 - x0, r.bottom - r.top), col)
        if self._on and self.hasFocus():
            p.fillRect(self.caret(), self.ink)
        p.end()

    def cursorRect(self, cursor=None) -> QRect:
        if not self.rows:
            return QRect()
        if cursor is None:
            return self.caret().translated(-self._origin()).toAlignedRect()
        k, x = self.spot(cursor.position())
        return QRectF(x, self.rows[k].top, 1, self.rows[k].bottom - self.rows[k].top).translated(-self._origin()).toAlignedRect()

    def cursorForPosition(self, pt) -> QTextCursor:
        c, o = QTextCursor(self.document()), self._origin()
        c.setPosition(self._out(self.hit(pt.x() + o.x(), pt.y() + o.y())[0]))
        return c

    def inputMethodQuery(self, q, *more):
        if q in (Qt.ImCursorRectangle, Qt.ImAnchorRectangle) and self.rows:      # หน้าต่างแป้นพิมพ์ภาษาอื่นขึ้นตรงเคอร์เซอร์
            return self.cursorRect()
        return super().inputMethodQuery(q, *more)

    def scrollContentsBy(self, _dx, _dy):
        self.viewport().update()          # ไม่มีการเลื่อนในกล่อง: ตัวหนังสืออยู่บนหน้า

    def wheelEvent(self, e):
        e.ignore()                        # ล้อเมาส์ = เลื่อนหน้า

    # ---- เมาส์
    def _word(self, pos: int) -> tuple[int, int]:
        text, at = self.words(), 0
        for t in tokenize(text):
            if at <= pos < at + len(t) or at + len(t) == pos == len(text):
                return at, at + len(t)
            at += len(t)
        return pos, pos

    def _para(self, pos: int) -> tuple[int, int]:
        text = self.words()
        z = text.find("\n", pos)
        return text.rfind("\n", 0, pos) + 1, len(text) if z < 0 else z

    def _grab(self, a: int, z: int):
        self._go(a, False); self._go(z, True)

    def _at(self, e) -> tuple[int, bool]:
        o = self._origin()
        return self.hit(e.position().x() + o.x(), e.position().y() + o.y())

    def _on_page(self, e) -> QPointF:
        return e.position() + self._origin()

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton or not self.rows:
            return super().mousePressEvent(e)
        if self.live and self.live.grab(self._on_page(e)):
            return e.accept()
        self._want = None
        pos, tail = self._at(e)
        if e.timestamp() - self._twice < QApplication.doubleClickInterval():      # คลิกครั้งที่สาม = ทั้งย่อหน้า
            self._drag = self._para(pos); self._grab(*self._drag)
        else:
            self._go(pos, bool(e.modifiers() & Qt.ShiftModifier), tail)
            self._drag = ()
        self._twice = -10**9
        e.accept()

    def mouseDoubleClickEvent(self, e):
        if e.button() != Qt.LeftButton or not self.rows:
            return super().mouseDoubleClickEvent(e)
        if self.live and self.live.side_at(self._on_page(e)):
            return e.accept()
        self._twice = e.timestamp()
        self._drag = self._word(self._at(e)[0]); self._grab(*self._drag)
        e.accept()

    def mouseMoveEvent(self, e):
        if self.live and self.live.held:
            self.live.pull(self._on_page(e)); return e.accept()
        if self._drag is None or not e.buttons() & Qt.LeftButton:
            k = self.live.side_at(self._on_page(e)) if self.live and not e.buttons() else None
            self.viewport().setCursor(SIDE_CURSOR.get(k, Qt.IBeamCursor))
            return super().mouseMoveEvent(e)
        pos, tail = self._at(e)
        if self._drag:                    # เริ่มจากดับเบิลคลิก: คลุมเพิ่มทีละคำ
            a, z = self._drag
            b, y = self._word(pos)
            self._grab(z, min(b, a)) if pos < a else self._grab(a, max(y, z))
        else:
            self._go(pos, True, tail)
        e.accept()

    def mouseReleaseEvent(self, e):
        if self.live and self.live.held and e.button() == Qt.LeftButton:
            if not self.live.drop():                  # กดแล้วปล่อยเฉยๆ ที่ขอบ = คลิกวางเคอร์เซอร์ตามปกติ
                pos, tail = self._at(e)
                self._go(pos, False, tail)
            return e.accept()
        if e.button() != Qt.LeftButton or self._drag is None:
            return super().mouseReleaseEvent(e)
        self._drag = None
        e.accept()

    # ---- แป้นพิมพ์
    def keyPressEvent(self, e):
        k, mods = real_key(e), e.modifiers() & ~Qt.KeypadModifier
        if self.live and self.live.held:              # กำลังลากขนาดกรอบ: Esc = กลับขนาดก่อนลาก (ที่พิมพ์ไว้ยังอยู่), แป้นอื่นรอปล่อยเมาส์
            if k == Qt.Key_Escape:
                self.live.let_go()
            return
        if mods & Qt.ControlModifier and k in (Qt.Key_Greater, Qt.Key_Less, Qt.Key_BracketRight, Qt.Key_BracketLeft):
            self.size_step.emit(1.0 if k in (Qt.Key_Greater, Qt.Key_BracketRight) else -1.0); return   # Ctrl+] / Ctrl+[ = ขยาย/ย่อ
        if k in (Qt.Key_Return, Qt.Key_Enter) and mods & Qt.ControlModifier:
            self.submit.emit(); return
        if k == Qt.Key_Escape:
            self.cancel.emit(); return
        if mods == Qt.ControlModifier and k in (Qt.Key_B, Qt.Key_I, Qt.Key_U):
            self.style_key.emit(e); return
        if mods in (Qt.NoModifier, Qt.ShiftModifier) and self.rows:
            step = {Qt.Key_Up: -1, Qt.Key_Down: 1, Qt.Key_PageUp: -len(self.rows), Qt.Key_PageDown: len(self.rows)}.get(k)
            row, x = self.spot()
            r = self.rows[row]
            if step is not None:          # แถวบน/ล่าง: ตรงแนวเดิมแม้ผ่านแถวสั้น
                to, x = max(0, min(row + step, len(self.rows) - 1)), x if self._want is None else self._want
                if to != row:
                    pos, tail = self.hit(x, self.rows[to].base - 1)
                    self._go(pos, mods == Qt.ShiftModifier, tail)
                    self._want = x
                return
            if k in (Qt.Key_Home, Qt.Key_End):
                self._want = None
                pos = r.a if k == Qt.Key_Home else self._stops(row)[-1]
                return self._go(pos, mods == Qt.ShiftModifier, k == Qt.Key_End and r.soft and pos == r.end)
        self._want = None
        super().keyPressEvent(e)

    def createMimeDataFromSelection(self) -> QMimeData:
        m = QMimeData(); m.setText(self.textCursor().selection().toPlainText())      # ข้อความล้วน ไม่มีฟอนต์ของโปรแกรมติดไป
        return m


class LiveText(QObject):
    """ย่อหน้าที่กำลังเปลี่ยน วาดสดบนหน้าด้วยแผนและตัววาดเดียวกับผลจริง + ลูกศรปรับขนาดกรอบ."""

    def __init__(self, page_widget, editor: BlockEditor, para: Paragraph, zoom: float):
        super().__init__(page_widget)
        self.pw, self.ed, self.para, self.zoom = page_widget, editor, para, zoom
        self.original = para.text
        in_cell = any(l.cell for l in para.lines)   # ช่องตาราง: ย่อให้พอดีช่อง (ดันลงจะทำให้เส้นตารางขาด)
        self.opts = BlockOptions(push=not in_cell, fit=in_cell)
        self.result: BlockResult | None = None
        self.closed = False
        self.size = para.first.size
        self.uk = 1.0                     # ขนาดที่ผู้ใช้เลือก (เท่าของขนาดเดิม)
        self.ink = QColor.fromRgbF(*para.first.color[:3])
        self.sf, self.plan = None, None
        self.push: tuple | None = None    # เนื้อหาด้านล่างที่ดันลงแล้วในภาพหน้าที่แสดงอยู่
        self.shown: list = []             # แถวที่อยู่ในภาพหน้าที่แสดงอยู่: [(ตัวตน, บน, ล่าง)] (pt)
        self.layers: list = []            # สิ่งที่วาดทับภาพหน้า: พื้นหลังของแถวที่เปลี่ยน แล้วตามด้วยแถวใหม่
        self._pics: dict = {}
        self._blank: tuple | None = None
        self.extent = pymupdf.Rect(para.bbox)      # ที่ที่ข้อความใช้อยู่ตอนนี้ (pt)
        self.held: tuple | None = None    # กำลังลากลูกศร: (ด้าน, จุดที่กด, กรอบตอนกด, opts ตอนกด, ขอบล่างที่ตั้งไว้ก่อนหน้า, ลากแล้วหรือยัง)
        self.stuck = ""                   # ลากต่อไม่ได้เพราะอะไร
        self.timer = QTimer(self); self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._preview)

    # ---- คลาสลูกกำหนด
    def text(self) -> str:
        return self.original

    def _marks(self) -> list:
        """(หนา|None, เอียง|None, เส้นใต้) ของทุกตัวอักษร."""
        return [(None, None, u) for u in self.ed.base_under]

    def _placed(self, rows: list, text: str):
        """แถวใหม่ (px) พร้อมแล้ว."""

    def _set_status(self, text: str):
        pass

    def _told(self, res: BlockResult):
        """พรีวิวเสร็จ."""

    # ---------------------------------------------------------------- ลากขนาดกรอบ
    def frame(self) -> pymupdf.Rect:
        """กรอบที่เห็นตอนนี้ (pt)."""
        b = self.opts.box or self.para.box
        return pymupdf.Rect(b[0], b[1], b[2], max(b[3], self.extent.y1)) if b else self.para.frame | self.extent

    def side_at(self, pos: QPointF) -> str | None:
        """จุดบนหน้า (px) อยู่ที่ลูกศรด้านไหน."""
        return None if self.closed else boxsize.side_at(self.pw.live_frame(self), pos.x(), pos.y(), True)

    def grab(self, pos: QPointF, side: str | None = None) -> bool:
        side = side or self.side_at(pos)
        if side is None:
            return False
        b = self.opts.box or self.para.box
        self.held, self.stuck = (side, QPointF(pos), self.frame(), self.opts, b[3] if b else 0.0, False), ""
        self.pw.update()
        return True

    def pull(self, pos: QPointF):
        side, at, f, opts, tall, moved = self.held
        d = pos - at
        if not moved and max(abs(d.x()), abs(d.y())) < 3:
            return
        self.held = side, at, f, opts, tall, True
        if not (self.opts.box or self.para.box):          # กว้างสุดของคำรู้หลังคิดแผนที่มีกรอบครั้งแรก
            self.opts = replace(opts, box=(f.x0, f.y0, f.x1, tall)); self._layout()
        need = self.plan.least, self.extent.y1 - self.extent.y0
        box, self.stuck = boxsize.pull(f, side, d.x() / self.zoom, d.y() / self.zoom, tall, need, self.ed.doc[self.para.page_no].rect)
        if box != self.opts.box:
            self.opts = replace(self.opts, box=box)
            self._layout()
            self.timer.start(150)
        self.pw.update()

    def drop(self) -> bool:
        """ปล่อยเมาส์. False = แค่คลิก ไม่ได้ลาก."""
        moved, self.held, self.stuck = self.held[5], None, ""
        if moved:
            self.timer.start(10)
        self.pw.update()
        return moved

    def let_go(self):
        """Esc ระหว่างลาก: กลับขนาดก่อนลาก."""
        self.opts, self.held, self.stuck = self.held[3], None, ""
        self._layout(); self.timer.start(10)

    def label(self) -> str:
        """ป้ายระหว่างลาก: ขนาด + ผลที่จะเกิด (ข้อความ ไม่ใช้สีอย่างเดียว)."""
        f, r, mm = self.frame(), self.result if not self.timer.isActive() else None, 25.4 / 72
        more = self.stuck or ("" if r is None else "[เตือน: ล้นขอบกระดาษ]" if r.off_page else "[เตือน: ทับเนื้อหาด้านล่าง]" if r.overlap
                              else "[เตือน: ทับข้อความด้านข้าง]" if r.beside else f"[ดันเนื้อหาด้านล่างลง {r.pushed * mm:.0f} มม.]" if r.pushed > 0
                              else f"[ดึงเนื้อหาด้านล่างกลับขึ้น {-r.pushed * mm:.0f} มม.]" if r.pushed
                              else f"[ย่อตัวอักษรเหลือ {r.scale:.0%}]" if r.scale < 0.999 else "")
        size = tr(f"กว้าง {f.width * mm:.0f} × สูง {f.height * mm:.0f} มม. • {len(self.plan.rows)} บรรทัด")
        return (tr(more) + " " if more else "") + size + " • " + tr("ปล่อย = ตกลง • Esc = ยกเลิก")

    def end(self):
        self.closed = True
        self.timer.stop()

    # ---------------------------------------------------------------- วาดบนหน้า
    def _layout(self):
        """ข้อความเปลี่ยน: แบ่งแถวใหม่ (แผนเดียวกับที่บันทึก) แล้ววางเคอร์เซอร์/กรอบตาม."""
        text, z = self.text(), self.zoom
        self.ed.set_marks(text, self._marks())
        try:
            self.sf, self.plan = self.ed.layout(text, self.opts)
        except Exception as e:            # คำนวณพลาด: ข้อความที่พิมพ์ต้องยังเห็นและตกลงได้
            self.sf, self.plan = None, reflow.rough(self.para, text, self.uk)
            self._set_status(f"[ผิดพลาด] จัดบรรทัดไม่ได้: {e}")
        rows, pl = [], self.plan
        for n, r in enumerate(pl.rows):
            ln = self.para.lines[r.line if r.line >= 0 else max(r.like, 0)]
            k = 1.0 if r.line >= 0 else pl.k
            soft = n + 1 < len(pl.rows) and text[r.nxt - 1:r.nxt] != "\n"
            end = r.nxt - (0 if soft or n + 1 == len(pl.rows) else 1)
            rows.append(_Line(r.a, end, [x * z for x in pl.carets(r)], (r.y - (ln.origin.y - ln.bbox.y0) * k) * z,
                              (r.y + (ln.bbox.y1 - ln.origin.y) * k) * z, r.y * z, soft, r.nxt > r.z))
        self.extent = pymupdf.Rect(min(r.xs[0] for r in rows), min(r.top for r in rows), max(max(r.xs) for r in rows), max(r.bottom for r in rows)) / z
        self._placed(rows, text)
        self._redraw()

    @staticmethod
    def _name(r, text: str, sf, k: float) -> tuple:
        """ตัวตนของแถว: ชื่อเดียวกัน = หน้าตาและตำแหน่งเดียวกันทุกจุด."""
        if r.line >= 0:
            return "old", r.line, round(r.dx, 2), round(r.dy, 2)
        st = tuple(sf.styles[r.a:r.z]) if sf else ()
        fonts = tuple((key, hash(sf.fonts[key][0]), sf.fonts[key][5:]) for key in dict.fromkeys(st) if key in sf.fonts) if sf else ()
        return ("new", round(r.x, 2), round(r.y, 2), round(r.s * k, 4), text[r.a:r.z], st, fonts,
                tuple(sf.under[r.a:r.z]) if sf else (), tuple((a - r.a, z - r.a, round(x - r.x, 2)) for a, z, x in r.parts))

    def _bands(self, rows: list, k: float) -> list:
        """[(แถว, บน, ล่าง)] (pt) แถบของแต่ละแถว: แบ่งระหว่างหางตัวอักษรแถวบนกับวรรณยุกต์แถวล่าง."""
        em, out = self.size * k, []
        cut = [a.y + min(max(b.y - a.y - em * 0.95, em * 0.22), em * 0.45) for a, b in zip(rows, rows[1:])]
        for n, r in enumerate(rows):
            out.append((r, cut[n - 1] if n else r.y - em * 1.4, cut[n] if n < len(cut) else r.y + em * 0.55))
        return out

    def _dpr(self) -> float:
        pm = self.pw.pixmap()
        return pm.devicePixelRatio() if pm is not None and not pm.isNull() else max(1.0, float(self.pw.devicePixelRatioF()))

    def _shot(self, page, r, dx: float = 0.0, dy: float = 0.0, alpha: bool = True) -> tuple:
        """ภาพส่วน r (pt บนจอ) ของหน้า ตรงพิกเซลกับภาพหน้าที่แสดง -> (ภาพ, จุดวาง). dx, dy = เลื่อนไป."""
        dpr = self._dpr()
        k = self.zoom * dpr
        pix = page.get_pixmap(matrix=pymupdf.Matrix(1, 0, 0, 1, dx, dy) * pymupdf.Matrix(k, k), clip=pymupdf.Rect(r) + (-dx, -dy, -dx, -dy),
                              alpha=alpha, annots=not alpha)
        img = QImage(pix.samples, pix.width, pix.height, pix.stride,
                     QImage.Format_RGBA8888_Premultiplied if alpha else QImage.Format_RGB888).copy()
        out = QPixmap.fromImage(img); out.setDevicePixelRatio(dpr)
        return out, QPointF(pix.x / dpr, pix.y / dpr)

    def _pictures(self, fresh: list):
        """วาดแถวที่ยังไม่มีภาพ."""
        page, text, pl, em = self.ed.doc[self.para.page_no], self.text(), self.plan, self.size * self.plan.k
        old: dict = {}
        for name, r in fresh:
            if r.line >= 0:
                old.setdefault((r.dx, r.dy), []).append(r.line)
        if old:                           # บรรทัดเดิมที่เลื่อนไป: ยกมาทั้งบรรทัด หน้าตาเดิม
            ink, names = self.ed.lifted(tuple(sorted(i for v in old.values() for i in v))), {id(r): name for name, r in fresh}
            for r, top, bottom in self._bands(pl.rows, pl.k):
                if r.line >= 0 and id(r) in names:
                    self._pics[names[id(r)]] = self._shot(ink, (0, top, page.rect.width, bottom), r.dx, r.dy)
        for name, r in fresh:             # ทีละแถว: แถวติดกันที่วรรณยุกต์เกยกันไม่ถูกวาดซ้ำ
            if r.line < 0 and self.sf:
                tmp, _fonts = reflow.compose(page, text, self.sf, [r], self.size, pl.k, self.para.first.color)
                if tmp is not None:
                    draw_underlines(tmp[0], tmp, text, self.sf, [r], em)
                    self._pics[name] = self._shot(tmp[0], (r.x - em, r.y - em * 1.6, r.x + r.width + em, r.y + em * 0.8))

    def _redraw(self):
        """หาว่าต้องวาดอะไรทับภาพหน้าที่แสดงอยู่ (แถวที่ยังเหมือนเดิม = ไม่แตะ)."""
        text = self.text()
        now = [(self._name(r, text, self.sf, self.plan.k), r) for r in self.plan.rows if r.z > r.a]
        had, want = {n for n, *_ in self.shown}, {n for n, _r in now}
        gone = [(top, bottom) for n, top, bottom in self.shown if n not in want]
        fresh = [(n, r) for n, r in now if n not in had]
        self.layers = []
        try:
            if gone:
                self._cover(gone)
            self._pics = {n: p for n, p in self._pics.items() if n in want or n in had}
            need = [(n, r) for n, r in fresh if n not in self._pics]
            if need:
                self._pictures(need)
        except Exception as e:
            self._set_status(f"[ผิดพลาด] วาดข้อความไม่ได้: {e}")
        for n, r in fresh:
            pic = self._pics.get(n)
            self.layers.append((None, *pic) if pic else (None, text[r.a:r.z], QPointF(r.x * self.zoom, r.y * self.zoom)))
        self.pw.update()

    def _cover(self, gone: list):
        """พื้นหลังจริงของแถวที่เปลี่ยน (หน้าที่ไม่มีย่อหน้านี้: สีพื้น/เส้น/รูปใต้ตัวอักษรยังอยู่)."""
        page, em = self.ed.blank_page(self.push), self.size
        top, bottom = min(t for t, _b in gone), max(b for _t, b in gone)
        key = self.push, self._dpr()
        if self._blank is None or self._blank[0] != key or self._blank[1] > top or self._blank[2] < bottom:
            top, bottom = min([top, *(t for _n, t, _b in self.shown)]) - em, max([bottom, *(b for _n, _t, b in self.shown)]) + em
            self._blank = key, top, bottom, *self._shot(page, (0, top, page.rect.width, bottom), alpha=False)
        _k, _t, _b, pic, at = self._blank
        for t, b in gone:
            self.layers.append((QRectF(0, t * self.zoom, page.rect.width * self.zoom, (b - t) * self.zoom), pic, at))

    def paint(self, p: QPainter):
        """เรียกจาก paintEvent ของหน้า ต่อจากภาพหน้า."""
        for clip, what, at in self.layers:
            p.save()
            if clip is not None:
                p.setClipRect(clip)
            if isinstance(what, str):     # วาดด้วยตัวเดียวกับผลจริงไม่ได้: ใช้ฟอนต์ของโปรแกรมแทน ข้อความต้องไม่หาย
                f = QFont("Sarabun"); f.setPixelSize(max(1, round(self.size * self.plan.k * self.zoom)))
                p.setFont(f); p.setPen(self.ink); p.drawText(at, what)
            else:
                p.drawPixmap(at, what)
            p.restore()

    def shifted(self, r):
        """กรอบ (pt) ของเนื้อหาด้านล่าง ตามภาพหน้าที่ดันลงแล้ว."""
        return r + (0, self.push[2], 0, self.push[2]) if self.push and self.push[0] <= (r.y0 + r.y1) / 2 <= self.push[1] else r

    def _first_rows(self):
        """ภาพหน้าที่แสดงอยู่มีข้อความเดิมครบทุกบรรทัด."""
        rows = [reflow.Row(0, 1, 1, ln.origin.x, ln.origin.y, line=i) for i, ln in enumerate(self.para.lines)]
        self.push = None
        self.shown = [(("old", r.line, 0.0, 0.0), top, bottom) for r, top, bottom in self._bands(rows, 1.0)]

    def page_drawn(self):
        """ภาพหน้าถูกวาดใหม่จากไฟล์ (ยังไม่มีสิ่งที่กำลังพิมพ์)."""
        self._pics.clear()                # สเกลจออาจเปลี่ยน
        self._first_rows()
        self._redraw()
        if self.result is not None:
            self.timer.start(300)

    def _preview(self):
        if self.closed:
            return
        try:
            self.ed.set_marks(self.text(), self._marks())
            dpr = max(1.0, float(self.pw.devicePixelRatioF()))   # สเกลจอ Windows: พรีวิวคมเท่าหน้าปกติ
            pix, res = self.ed.preview(self.text(), self.opts, self.zoom * dpr)
        except Exception as e:  # พรีวิวพลาดไม่ควรทำให้แก้ไม่ได้
            self._set_status(f"[ผิดพลาด] พรีวิวไม่ได้: {e}")
            return
        self.result = res
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
        pm = QPixmap.fromImage(img); pm.setDevicePixelRatio(dpr)
        self.pw.setPixmap(pm)
        self.pw.rendered_zoom = self.zoom  # กันตัวแสดงผลวาดทับพรีวิว
        self.push, self.shown = res.push, []
        if res.plan:
            text = clean_text(self.text()); sf = self.ed.fonts_for(text)
            self.shown = [(self._name(r, text, sf, res.plan.k), top, bottom) for r, top, bottom in self._bands(res.plan.rows, res.plan.k) if r.z > r.a]
        self._redraw()
        self._told(res)


class InlineTextEditor(LiveText):
    committed = Signal(str, object)   # ข้อความใหม่, BlockOptions
    cancelled = Signal()
    finished = Signal()               # ปิดกล่องแล้ว (ทั้งตกลง/ยกเลิก) — ให้หน้าต่างหลักซ่อนแถบ

    def __init__(self, page_widget, editor: BlockEditor, para: Paragraph, zoom: float):
        super().__init__(page_widget, editor, para, zoom)
        self._busy = True
        self.edit = _Edit(page_widget)
        self.edit.words = self.text
        self.edit.live, self.edit.ink = self, self.ink
        self.edit.setPlainText(self.original)
        if any(editor.base_under):                # เส้นใต้เดิมในไฟล์
            self._set_prop(_P_UNDER, None, 0, len(self.original), values=editor.base_under)
        self.edit.document().clearUndoRedoStacks()      # เลิกทำในกล่อง: ย้อนได้แค่ถึงข้อความเดิม
        self._marks0 = self._marks()
        self._first_rows()
        self._layout()
        self._busy = False
        self.edit.submit.connect(self.commit)
        self.edit.size_step.connect(lambda d: self.size_box.setValue(self.size_box.value() + d))
        self.edit.cancel.connect(self.cancel)
        self.edit.textChanged.connect(self._on_text)

        # แถบควบคุม — MainWindow นำไปใส่แถบเครื่องมือ "แก้ข้อความ" (ไม่บังเนื้อหาบนหน้า)
        # แผงด้านขวา "ข้อความ" — MainWindow นำไปใส่แผงแก้ข้อความ (ไม่บังเนื้อหาบนหน้า)
        self.bar = QFrame()
        b_ok = QPushButton(tr("✓ ตกลง")); b_ok.setToolTip(tr("Ctrl+Enter หรือคลิกที่อื่นบนหน้า")); b_ok.clicked.connect(self.commit)
        b_no = QPushButton(tr("✕ ยกเลิก")); b_no.setToolTip("Esc"); b_no.clicked.connect(self.cancel)
        b_del = QPushButton(tr("ลบย่อหน้า")); b_del.clicked.connect(self._delete)
        self.ck_push = QCheckBox(tr("ดันเนื้อหาด้านล่างลง")); self.ck_push.setChecked(self.opts.push)
        self.ck_fit = QCheckBox(tr("ย่อให้พอดีที่เดิม")); self.ck_fit.setChecked(self.opts.fit)
        self.ck_push.toggled.connect(self._on_opts); self.ck_fit.toggled.connect(self._on_opts)
        self.font_box = QComboBox()
        self.font_box.setEditable(True)
        self.font_box.setInsertPolicy(QComboBox.NoInsert)
        self.font_box.setMinimumWidth(170)
        self.font_box.setToolTip(tr("ฟอนต์ที่ใช้: อัตโนมัติ = ฟอนต์เดิมในไฟล์ → ฟอนต์เดียวกันในเครื่องหรือในโปรแกรม → ฟอนต์ที่กว้างเท่ากัน → Sarabun"))
        self.font_box.addItem(tr("ฟอนต์: อัตโนมัติ (แนะนำ)"), None)
        try:
            from .fontdb import font_list
            for name, path in font_list():
                self.font_box.addItem(name, path)
        except Exception:
            pass
        self.font_box.currentIndexChanged.connect(self._on_font)
        self.style_row = StyleRow()
        self.style_row.changed.connect(self._on_style)
        self.edit.style_key.connect(self.style_row.key)
        self.edit.selectionChanged.connect(self._sync_style)
        self.edit.cursorPositionChanged.connect(self._sync_style)
        self.size_box = NumBox()
        self.size_box.setDecimals(1); self.size_box.setRange(4.0, 96.0); self.size_box.setSingleStep(0.5)
        self.size_box.setPrefix(tr("ขนาด ")); self.size_box.setSuffix(" pt")
        self.size_box.setValue(round(self.size, 1))
        self.size_box.setToolTip(tr("ขนาดตัวอักษร (ทั้งย่อหน้า) — Ctrl+] ขยาย, Ctrl+[ ย่อ"))
        self.size_box.setMinimumWidth(120)
        self.size_box.valueChanged.connect(self._on_size)
        self.status = WrapLabel()
        self.status.setStyleSheet("font-weight:bold;")
        self.status.setMaximumWidth(380)   # ข้อความยาว (เช่นภาษาอังกฤษ) ไม่ดันแถบทั้งแถบไปซ่อน
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)   # จอแคบ: ตัดข้อความแทน (ดูเต็มที่ tooltip)
        self.status.setMinimumWidth(0)
        self.font_label = WrapLabel(tr(f"ฟอนต์: {_label(editor.fonts_for(self.original).label)}"))
        self.font_label.setMaximumWidth(320)
        self.font_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.font_label.setMinimumWidth(0)
        hint = WrapLabel(tr("หนา/เอียง/ขีดเส้นใต้: คลุมคำก่อน = เฉพาะคำนั้น, ไม่คลุม = ทั้งย่อหน้า • ลากลูกศรกึ่งกลางขอบกรอบ = ปรับขนาดกรอบ • ลากขอบกรอบ = ย้ายข้อความ (ที่เดิมเป็นพื้นว่าง) • Ctrl+Enter = ตกลง • Esc = ยกเลิก • Ctrl+] / Ctrl+[ = ขยาย/ย่อตัวอักษร"))
        scan = any(getattr(ln, "ocr", False) for ln in para.lines)
        build_inspector(self.bar, "ข้อความ", f"{'ข้อความจากภาพสแกน' if scan else 'ย่อหน้า'} หน้า {para.page_no + 1}",
                        self.font_box, self.font_label, self.size_box, self.style_row, self.ck_push, self.ck_fit, self.status, hint,
                        b_del, b_no, b_ok)

        self.edit.show(); self.edit.raise_()
        self.edit.setFocus()
        cur = self.edit.textCursor(); cur.movePosition(QTextCursor.End); self.edit.setTextCursor(cur)
        self._sync_style()
        self._set_status("[แก้ไข] พิมพ์ได้เลย — หน้าจะแสดงผลจริงขณะพิมพ์")

    # ---------------------------------------------------------------- หนา / เอียง / ขีดเส้นใต้
    def _marks(self) -> list:
        """(หนา|None, เอียง|None, เส้นใต้) ของทุกตัวอักษรในกล่อง (คู่กับ text())."""
        out, b = [], self.edit.document().begin()
        flag = {1: True, 2: False}
        while b.isValid():
            it = b.begin()
            while not it.atEnd():
                fr = it.fragment(); f = fr.charFormat()
                out += [(flag.get(f.intProperty(_P_BOLD)), flag.get(f.intProperty(_P_ITALIC)), f.intProperty(_P_UNDER))] * fr.length()
                it += 1
            b = b.next()
            if b.isValid():
                out.append(out[-1] if out else (None, None, 0))       # ขึ้นบรรทัดใหม่
        return out

    def _set_prop(self, prop: int, value, a: int, z: int, values=None):
        cur = QTextCursor(self.edit.document())
        i = a
        while i < z:
            j = i + 1
            if values is None:
                j = z
            else:
                while j < z and values[j] == values[i]:
                    j += 1
            f = QTextCharFormat(); f.setProperty(prop, int(value if values is None else values[i]))
            cur.setPosition(i); cur.setPosition(j, QTextCursor.KeepAnchor); cur.mergeCharFormat(f)
            i = j

    def _range(self) -> tuple[int, int]:
        c = self.edit.textCursor()
        return (c.selectionStart(), c.selectionEnd()) if c.hasSelection() else (0, len(self.text()))

    def _effective(self) -> list:
        """(หนา, เอียง, เส้นใต้) ที่เห็นจริงของทุกตัว (รวมรูปแบบเดิมในไฟล์)."""
        text, marks = self.text(), self._marks()
        if len(marks) != len(text):
            return []
        st = self.ed.char_styles(text) if text else []
        return [(bool(k and k[1]) if b is None else b, bool(k and k[2]) if i is None else i, u)
                for k, (b, i, u) in zip(st, marks)]

    def _sync_style(self):
        """แผงขวาแสดงรูปแบบของคำที่คลุม (ไม่คลุม = ทั้งย่อหน้า): ติ๊ก = ทุกตัวในช่วงนั้นเป็นแบบนั้น."""
        if self._busy or self.closed or not hasattr(self, "style_row"):
            return
        a, z = self._range()
        text = self.text()
        eff = [e for n, e in enumerate(self._effective()[a:z], a) if text[n].strip()]
        if eff:
            us = {e[2] for e in eff}
            self.style_row.set(all(e[0] for e in eff), all(e[1] for e in eff), us.pop() if len(us) == 1 else 0)

    @property
    def restyled(self) -> bool:
        """ผู้ใช้เปลี่ยนหนา/เอียง/เส้นใต้แล้ว."""
        return self._marks() != self._marks0

    def _on_style(self, what: str):
        a, z = self._range()
        if a >= z:
            return
        r = self.style_row
        prop, val = {"bold": (_P_BOLD, 1 if r.bold.isChecked() else 2), "italic": (_P_ITALIC, 1 if r.italic.isChecked() else 2),
                     "under": (_P_UNDER, r.under.currentIndex())}[what]
        self._set_prop(prop, val, a, z)           # -> _on_text() วาดใหม่
        self.edit.setFocus()
        self.timer.start(10)

    def _placed(self, rows: list, text: str):
        z = self.zoom; r = self.extent * z
        self.edit.setGeometry(QRectF(r.x0 - 2, r.y0 - 1, r.width + 6, r.height + 2).toAlignedRect())
        self.edit.set_rows(rows, text)

    def _set_status(self, text: str):
        if hasattr(self, "status"):
            self.status.setText(tr(text))
            self.status.setToolTip(self.status.text())  # ข้อความเต็มเมื่อถูกตัด

    # ---------------------------------------------------------------- events
    def _on_text(self):
        if self._busy:
            return
        last = max((b for _n, _t, b in self.shown), default=0.0)
        self._layout()
        now = max(b for _r, _t, b in self._bands(self.plan.rows, self.plan.k))
        self.timer.start(10 if now > last + self.size * 0.5 else 300)      # ข้อความยาวลงไปทับของด้านล่าง: ดันลงทันที ไม่ต้องรอ

    def _on_opts(self, *_):
        if self.sender() is self.ck_fit and self.ck_fit.isChecked():
            self.ck_push.setChecked(False)
        elif self.sender() is self.ck_push and self.ck_push.isChecked():
            self.ck_fit.setChecked(False)
        self.opts = replace(self.opts, push=self.ck_push.isChecked(), fit=self.ck_fit.isChecked(), size_k=self.uk)
        self._layout()
        self.timer.start(10)

    def _on_size(self, v):
        self.uk = v / self.size if self.size else 1.0
        if abs(v - round(self.size, 1)) < 0.05:   # กลับมาขนาดเดิม = ขนาดเดิมเป๊ะ
            self.uk = 1.0
        self.opts = replace(self.opts, size_k=self.uk)
        self._layout()
        self.timer.start(10)

    def _on_font(self, i):
        self.ed.set_override(self.font_box.itemData(i))
        self._layout()
        self.timer.start(10)

    def text(self) -> str:
        t = self.edit.toPlainText()          # Qt คืนช่องว่าง NBSP เป็นช่องว่างธรรมดา (ฟอนต์ Windows ใช้ NBSP) -> ไม่ได้แก้ = คืนของเดิม
        return self.original if t == self.original.replace("\u00a0", " ") else t

    def _told(self, res: BlockResult):
        if not res.ok:
            self._set_status(f"[ผิดพลาด] {res.message}")
        elif res.off_page:
            self._set_status(f"[เตือน: ล้นขอบกระดาษ {res.off_page * 25.4 / 72:.0f} มม.] ตัดข้อความหรือติ๊ก 'ย่อให้พอดี'")
        elif res.overlap:
            self._set_status("[เตือน: ทับเนื้อหาด้านล่าง] ติ๊ก 'ดันเนื้อหาด้านล่างลง' หรือ 'ย่อให้พอดี'")
        elif res.beside:
            self._set_status("[เตือน: ทับข้อความด้านข้าง] ลากขอบขวาหรือซ้ายของกรอบให้แคบลง")
        elif res.pushed > 0:
            self._set_status(f"[ดันลง {res.pushed:.0f} pt] {res.lines} บรรทัด — เนื้อหาด้านล่างเลื่อนตาม")
        elif res.scale < 0.999:
            self._set_status(f"[ย่อ {res.scale:.0%}] {res.lines} บรรทัด")
        else:
            self._set_status(f"[พอดี] {res.lines} บรรทัด")
        warn = "[ฟอนต์แทน] " if res.font_kind in ("fallback", "substitute") else ""
        self.font_label.setText(tr(f"{warn}ฟอนต์: {_label(res.font_label)}"))
        if res.scale < 0.999:   # ย่อให้พอดี: บอกขนาดจริงที่ได้
            self.font_label.setText(tr(f"{warn}ฟอนต์: {_label(res.font_label)} • ย่อเหลือ {self.size * self.uk * res.scale:.1f} pt"))
        self.font_label.setToolTip(self.font_label.text())

    def _delete(self):
        self.edit.blockSignals(True); self.edit.setPlainText(""); self.edit.blockSignals(False)
        self.commit()

    def commit(self):
        if self.closed:
            return
        text = self.text()
        self.ed.set_marks(text, self._marks())
        same_style = abs(self.uk - 1) < 1e-3 and self.font_box.currentIndex() == 0 and not self.restyled and not self.opts.box
        self.close()
        if text.strip() == self.original.strip() and same_style:
            self.cancelled.emit()
        else:
            self.committed.emit(text, self.opts)

    def cancel(self):
        if self.closed:
            return
        self.close()
        self.cancelled.emit()

    def close(self):
        self.end()
        self.edit.hide(); self.edit.deleteLater()
        self.finished.emit()


class BoxDrag(LiveText):
    """ลากลูกศรของกรอบที่ยังไม่ได้เข้าไปพิมพ์: เห็นข้อความตัดบรรทัดใหม่สดๆ ปล่อยเมาส์ = ลงหน้าเลย."""

    def __init__(self, page_widget, editor: BlockEditor, para: Paragraph, zoom: float):
        super().__init__(page_widget, editor, para, zoom)
        if para.kept and para.kept.full > 1.001:         # เคยย่อให้พอดีที่แคบ: เริ่มจากขนาดเดิม ที่ยังไม่พอค่อยย่อ
            self.uk = para.kept.full
            self.opts = replace(self.opts, size_k=self.uk)
        self._first_rows()
        self._layout()

    @property
    def changed(self) -> bool:
        b, was = self.opts.box, self.para.box or (*self.para.frame,)
        return b is not None and (max(abs(p - q) for p, q in zip(b[:3], was)) > 0.3 or b[3] > 0 and abs(b[3] - self.para.frame.y1) > 0.3)
