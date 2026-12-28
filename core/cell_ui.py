"""พิมพ์ลงช่อง □ ○ บนหน้าเลย: เห็นตัวอักษรในช่องตรงที่จะบันทึก พิมพ์แล้วเลื่อนไปช่องถัดไปเอง (ตัวหาช่องและที่วางอยู่ใน core/cells.py)."""
from __future__ import annotations

from dataclasses import replace

import pymupdf
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QApplication, QMenu, QTextEdit

from . import cells, chrome
from . import formfield as FF
from . import textbox as T
from .i18n import tr
from .textbox_ui import FillEditor, TextBoxEditor, qt_font

HIT_W = 2


class CellEditor(FillEditor):
    """แถวของช่อง (ช่องละตัวอักษร) หรือช่องเดี่ยว (หลายตัวได้ ย่อให้พอดี).
    พิมพ์ = ลงช่องแล้วไปช่องถัดไป, Backspace = ลบถอยหลัง, ซ้าย/ขวา/Home/End/คลิก = เลือกช่อง, Space = เว้นช่องนี้ (ช่องเดี่ยวที่ว่าง = เครื่องหมายถูก),
    Tab = ช่องกรอกถัดไป, Enter หรือคลิกที่อื่น = เสร็จ, Esc = ยกเลิก."""
    mark = Signal(str)               # ขอวางเครื่องหมายแทนตัวอักษร: "check" | "cross"
    note = Signal(str)               # บอกผู้ใช้ที่แถบสถานะ (กดแล้วไม่มีอะไรลงช่อง)

    def __init__(self, pw, blank, st: T.TBStyle, size: float | None = None):
        self.row, self.at, self.size = blank.mates, blank.nth, size
        self.one = len(self.row) == 1
        self.was = [b.said for b in self.row]; self.slots = list(self.was)
        self.original = self.text()
        if self.one:
            self.at = 0
        self.old, self.whole, self.lit = [], False, True          # ย้อนขณะพิมพ์, Ctrl+A, เคอร์เซอร์กะพริบ
        self.left = 0                                             # ตัวอักษรที่เกินจำนวนช่องในการวาง/พิมพ์ครั้งล่าสุด
        self.paper = [_paper(pw, b) if b.said else None for b in self.row]
        super().__init__(pw, blank, st)
        self.setCursorWidth(0); self.viewport().setCursor(Qt.IBeamCursor)
        self.blink = QTimer(self); self.blink.timeout.connect(self._tick); self.blink.start(530)

    # ---------------------------------------------------------------- ขนาดและตำแหน่ง
    def _spot(self, _t: str):
        st, _r, _at = cells.seat(self.row[0], self.want, self.slots[0] if self.one else "", self.size)
        return st, self.frame(), False

    def frame(self) -> pymupdf.Rect:
        return cells.whole(self.row[0])

    def _seat(self, anew: bool = False):
        self.st, self.rect_pt, self.over = self._spot("")
        self.setStyleSheet("QTextEdit{background:transparent; border:0; padding:0;}")
        self.setFont(qt_font(self.st.usable_font(), self.st.size * self.pw.viewer.zoom, self.pw.logicalDpiY() or 96))
        self._fit(); self.viewport().update(); self.adapted.emit()

    def _fit(self):
        r = self._box()
        self.setGeometry(int(r.x()) - 2, int(r.y()) - 2, int(r.width()) + 6, int(r.height()) + 6)

    def apply_style(self, st: T.TBStyle):
        if not self._ready:
            return TextBoxEditor.apply_style(self, st)
        if abs(st.size - self.st.size) >= 0.01:          # ตั้งขนาดเองที่แผงขวา (ใหญ่เกินช่อง = ย่อให้พอดี)
            self.size = st.size
        self.want = replace(st, size=self.want.size)
        self._seat(True)

    def _px(self, b) -> QRectF:
        """กรอบของช่องในพิกัดของกล่องพิมพ์."""
        z = self.pw.viewer.zoom
        return QRectF(b.rect.x0 * z - self.x(), b.rect.y0 * z - self.y(), b.rect.width * z, b.rect.height * z)

    def paintEvent(self, _e):
        z, p = self.pw.viewer.zoom, QPainter(self.viewport())
        p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.TextAntialiasing)
        dpi = self.pw.logicalDpiY() or 96
        for k, (b, t) in enumerate(zip(self.row, self.slots)):
            if self.paper[k] is not None and t != self.was[k]:      # ของเดิมบนหน้าอยู่ข้างใต้: ปิดไว้ระหว่างแก้
                q = b.inside; p.fillRect(QRectF(q.x0 * z - self.x(), q.y0 * z - self.y(), q.width * z, q.height * z), self.paper[k])
            if t and t != self.was[k]:
                st, _r, o = cells.seat(b, FF.with_glyphs(self.want, t), t, self.size)
                f = qt_font(st.usable_font(), st.size * z, dpi)
                p.setFont(f); p.setPen(QColor.fromRgbF(*st.color)); p.drawText(QPointF(o.x * z - self.x(), o.y * z - self.y()), t)
        pen = QColor(chrome.PAPER["typing"])
        if self.whole:
            p.setPen(QPen(pen, HIT_W, Qt.DashLine))
            for b in self.row:
                p.drawRect(self._px(b))
        elif self.at < len(self.row):
            r = self._px(self.row[self.at])
            p.setPen(QPen(pen, HIT_W + 1)); p.drawRect(r)
            if self.lit:                                 # เคอร์เซอร์: ท้ายตัวอักษรของช่องเดี่ยว / กลางช่องที่ว่าง
                x = r.center().x()
                if self.slots[self.at]:
                    st, q, o = cells.seat(self.row[self.at], FF.with_glyphs(self.want, self.slots[self.at]), self.slots[self.at], self.size)
                    x = min(r.right() - 2, (q.x1 - T.inner(st)) * z - self.x() + 1)
                p.setPen(QPen(pen, 1.5)); p.drawLine(QPointF(x, r.top() + r.height() * 0.2), QPointF(x, r.bottom() - r.height() * 0.2))
        p.end()

    def _tick(self):
        self.lit = not self.lit; self.viewport().update()

    # ---------------------------------------------------------------- ข้อความ
    def text(self) -> str:
        return "".join(self.slots)

    toPlainText = text

    def _keep(self):
        self.old.append((list(self.slots), self.at))

    def _shown(self):
        self.lit = True; self.whole = False
        self._seat()

    def insertPlainText(self, t: str):
        t = t.replace("\r", "").replace("\n", " ").replace("\t", " ")
        if not t:
            return
        self._keep()
        if self.whole:
            self.slots, self.at = [""] * len(self.row), 0
        if self.one:
            got = cells.clusters(self.slots[0] + t)
            self.slots[0] = "".join(got).lstrip()
            return self._shown()
        self.left = left = 0
        for c in cells.clusters(t):
            if cells.joins(c):                      # สระบน/ล่าง วรรณยุกต์: อยู่กับตัวก่อนหน้า
                k = self.at - 1
                if k >= 0 and self.slots[k]:
                    self.slots[k] += c
                else:
                    self.note.emit(tr("[ยังไม่ลงช่อง] สระหรือวรรณยุกต์ต้องพิมพ์หลังตัวอักษร"))
            elif self.at >= len(self.row):
                left += not cells.skips(c)
            elif c.isspace() and len(t) == 1:       # Space = เว้นช่องนี้ไว้
                self.slots[self.at] = ""; self.at += 1
            elif cells.skips(c):                    # ขีดที่คั่นกลุ่มเลข: แบบฟอร์มเว้นช่องให้แล้ว
                if len(t) == 1:
                    self.note.emit(tr("[ข้ามขีด] ช่องของแบบฟอร์มแยกกลุ่มเลขไว้แล้ว ไม่ต้องพิมพ์ขีด"))
            else:
                self.slots[self.at] = c; self.at += 1
        self.left = left
        if left:
            self.note.emit(tr(f"[ครบทุกช่องแล้ว] มี {len(self.row)} ช่อง เกินมา {left} ตัว ไม่ได้ลง — Enter = เสร็จ • Backspace = ลบ"))
        self._shown()

    def set_text(self, t: str):
        self._keep(); self.slots, self.at = [""] * len(self.row), 0
        self.insertPlainText(t) if t else self._shown()

    def _erase(self, back: bool):
        self._keep()
        if self.whole:
            self.slots, self.at = [""] * len(self.row), 0
        elif self.one:
            self.slots[0] = "".join(cells.clusters(self.slots[0])[:-1]) if back else ""
        else:
            if back and self.at and (self.at >= len(self.row) or not self.slots[self.at]):
                self.at -= 1
            if self.at < len(self.row):
                self.slots[self.at] = ""
        self._shown()

    def paste(self):
        self.insertFromMimeData(QApplication.clipboard().mimeData())

    def insertFromMimeData(self, md):
        t = " ".join(md.text().split()) if md is not None else ""
        if t:
            self.insertPlainText(t)
        else:
            self.note.emit(tr("[วางไม่ได้] ไม่มีข้อความในคลิปบอร์ด"))

    def copy(self):
        if self.text():
            QApplication.clipboard().setText(self.text())

    def cut(self):
        self.copy(); self.set_text("")

    def undo(self):
        if self.old:
            self.slots, self.at = self.old.pop(); self._shown()

    def redo(self):
        pass

    def clear(self):
        self.set_text("")

    # ---------------------------------------------------------------- คีย์บอร์ดและเมาส์
    def keyPressEvent(self, e):
        k, mod = e.key(), e.modifiers()
        ctrl = bool(mod & Qt.ControlModifier) and not mod & Qt.AltModifier          # AltGr = Ctrl+Alt: พิมพ์ตัวอักษรได้
        if k in (Qt.Key_Escape, Qt.Key_Tab, Qt.Key_Backtab, Qt.Key_Return, Qt.Key_Enter):
            return super().keyPressEvent(e)
        if ctrl:
            act = {Qt.Key_V: self.paste, Qt.Key_C: self.copy, Qt.Key_X: self.cut, Qt.Key_Z: self.undo}.get(k)
            if act:
                return act()
            if k == Qt.Key_A:
                self.whole = True; return self.viewport().update()
            if self._style_key(e):
                return
            return e.ignore()
        n = len(self.row)
        if k in (Qt.Key_Backspace, Qt.Key_Delete):
            return self._erase(k == Qt.Key_Backspace)
        to = {Qt.Key_Left: self.at - 1, Qt.Key_Right: self.at + 1, Qt.Key_Home: 0, Qt.Key_End: n - 1}.get(k)
        if to is not None:
            self.at, self.whole, self.lit = max(0, min(to, n - 1)), False, True
            return self.viewport().update()
        t = e.text()
        if self.one and t == " " and not self.slots[0]:
            return self.mark.emit("check")
        if t and t.isprintable():
            return self.insertPlainText(t)
        e.ignore()

    def inputMethodEvent(self, e):
        if e.commitString():
            self.insertPlainText(e.commitString())
        e.accept()

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return e.accept()
        x = e.position().x()
        self.at = min(range(len(self.row)), key=lambda k: abs(self._px(self.row[k]).center().x() - x))
        self.whole, self.lit = False, True
        self.viewport().update()

    def mouseMoveEvent(self, e):
        e.accept()

    def mouseReleaseEvent(self, e):
        e.accept()

    def mouseDoubleClickEvent(self, e):
        self.mousePressEvent(e)

    def contextMenuEvent(self, e):
        m = QMenu(self)
        for name, text in (("check", "เครื่องหมายถูกในช่องนี้"), ("cross", "กากบาทในช่องนี้")):
            m.addAction(chrome.icon(name, 18), tr(text), lambda _=False, n=name: self.mark.emit(n))
        m.addSeparator()
        m.addAction(tr("วาง") + "\tCtrl+V", self.paste); m.addAction(tr("คัดลอก") + "\tCtrl+C", self.copy); m.addAction(tr("ล้างช่อง"), self.clear)
        m.exec(e.globalPos())

    # ---------------------------------------------------------------- จบ
    def commit(self):
        if self.closed:
            return
        self.closed = True; self.blink.stop()
        self.emptied = not self.text()
        self.hide(); self.deleteLater()
        self.done.emit(self.text()) if self.slots != self.was else self.cancelled.emit()

    def cancel(self):
        self.blink.stop(); QTextEdit.setUpdatesEnabled(self, False)
        super().cancel()


def _paper(pw, b) -> QColor:
    """สีพื้นในช่องตามที่เห็นบนหน้า (ช่องที่แรเงาไว้ต้องไม่กลายเป็นขาวระหว่างแก้)."""
    pm, z = pw.pixmap(), pw.viewer.zoom
    if pm is None or pm.isNull():
        return QColor(chrome.PAPER["sheet"])
    k, q = pm.devicePixelRatio(), b.inside
    img = pm.copy(int(q.x0 * z * k), int(q.y0 * z * k), max(1, int(q.width * z * k)), max(1, int(q.height * z * k))).toImage()
    seen: dict = {}
    for x in range(0, img.width(), 2):
        for y in range(0, img.height(), 2):
            c = img.pixel(x, y); seen[c] = seen.get(c, 0) + 1
    return QColor(max(seen, key=seen.get)) if seen else QColor(chrome.PAPER["sheet"])
