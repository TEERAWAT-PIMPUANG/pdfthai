"""ส่วนหน้าจอของกล่องข้อความคอมเมนต์: กล่องพิมพ์บนหน้า (หน้าตาเหมือนผลจริง) + แผงรูปแบบทางขวา."""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QByteArray, QEvent, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QFontMetricsF, QPainter, QPen, QTextBlockFormat, QTextCursor,
                           QTextOption)
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QLabel, QPushButton, QSizePolicy, QTextEdit,
                               QVBoxLayout)

import pymupdf

from . import chrome, fillin, fontdb, fontstyle
from . import formfield as FF
from . import textbox as T
from .chrome import NumBox, StyleRow
from .i18n import tr

_FAM: dict[str, str] = {}
_WEIGHT: dict[str, tuple] = {}


def qt_family(path: str) -> str:
    if path not in _FAM:
        data = fontdb.renamed(path)
        fid = QFontDatabase.addApplicationFontFromData(QByteArray(data)) if data else QFontDatabase.addApplicationFont(path)
        fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
        _FAM[path] = fams[0] if fams else "Tahoma"
    return _FAM[path]


def qt_font(path: str, px: float, dpi: float) -> QFont:
    """ฟอนต์บนจอตรงกับไฟล์ที่เลือก (รวมตัวหนา/เอียง: ชื่อตระกูลอย่างเดียว Qt จะหยิบตัวปกติ)."""
    f = QFont(qt_family(path))
    if path not in _WEIGHT:
        try:
            m = pymupdf.Font(fontfile=path); _WEIGHT[path] = (bool(m.is_bold), bool(m.is_italic))
        except Exception:
            _WEIGHT[path] = (False, False)
    f.setBold(_WEIGHT[path][0]); f.setItalic(_WEIGHT[path][1])
    f.setPointSizeF(max(1.0, px * 72 / dpi)); f.setHintingPreference(QFont.PreferNoHinting)
    return f


def paint_underlines(edit: QTextEdit, under_at, size_px: float, color=None):
    """วาดเส้นใต้ในกล่องพิมพ์ตรงกับที่จะบันทึก (Qt วาดเส้นคู่เองไม่ได้). under_at(ตำแหน่ง) = 0/1/2."""
    doc = edit.document()
    p = QPainter(edit.viewport()); p.setRenderHint(QPainter.Antialiasing)
    p.translate(-edit.horizontalScrollBar().value(), -edit.verticalScrollBar().value())
    b = doc.begin()
    while b.isValid():
        lay, o, text, base = b.layout(), doc.documentLayout().blockBoundingRect(b).topLeft(), b.text(), b.position()
        for k in range(lay.lineCount() if lay else 0):
            ln = lay.lineAt(k); i, end = ln.textStart(), ln.textStart() + ln.textLength()
            while i < end:
                u, j = under_at(base + i), i
                while j < end and under_at(base + j) == u:
                    j += 1
                a, z = i, j
                while a < z and text[a].isspace():
                    a += 1
                while z > a and text[z - 1].isspace():
                    z -= 1
                if u and z > a:
                    xa, xb = ln.cursorToX(a), ln.cursorToX(z)
                    xa, xb = (v[0] if isinstance(v, (tuple, list)) else v for v in (xa, xb))
                    c = color(base + a) if color else edit.palette().color(edit.foregroundRole())
                    p.setPen(QPen(c, max(1.0, fontstyle.rule_w(size_px))))
                    for off in fontstyle.rule_ys(size_px, u):
                        y = o.y() + ln.y() + ln.ascent() + off
                        p.drawLine(QPointF(o.x() + xa, y), QPointF(o.x() + xb, y))
                i = j
        b = b.next()
    p.end()


def pymupdf_rect(r):
    return pymupdf.Rect(r)


def _css_rgb(c) -> str:
    return "transparent" if c is None else QColor.fromRgbF(*c).name()


class TextBoxEditor(QTextEdit):
    """พิมพ์ในกล่องบนหน้าได้เลย: ฟอนต์/ขนาด/กรอบ/พื้น ตรงกับที่จะบันทึก, กล่องสูงขึ้นเองตามข้อความ.
    คลิกที่อื่น / Ctrl+Enter / Esc = เสร็จ (กล่องว่าง = ไม่สร้าง)."""
    done = Signal(str)
    cancelled = Signal()
    style_key = Signal(object)       # Ctrl+B / I / U ระหว่างพิมพ์
    _fitting = False

    def __init__(self, pw, rect_pt, st: T.TBStyle, text: str = "", kind: str = "comment", autowidth: bool = False,
                 most: float = 0.0, tip=None):
        super().__init__(pw)
        self.pw, self.rect_pt, self.st = pw, pymupdf_rect(rect_pt), st
        self.kind = kind          # "comment" = กล่องคอมเมนต์ | "text" = เพิ่มข้อความลงหน้า (เนื้อหา PDF จริง)
        self.autowidth = autowidth   # กว้างขึ้นเองตามข้อความ (ไม่ตัดบรรทัดจนชนขอบกระดาษ) แบบ Acrobat 'Add Text'
        self.capped = False          # กว้างจนชนขอบขวาของหน้า -> เริ่มตัดบรรทัด
        self.most, self.tip = most, tip      # กว้างสุด (pt, 0 = ถึงขอบหน้า), ปลายเส้นชี้ (พิกัดหน้า) ถ้ามี
        self.closed = self.emptied = False
        self.xref = None          # แก้กล่องเดิม = xref ของกล่องนั้น
        self.setAcceptRichText(False)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setLineWrapMode(QTextEdit.WidgetWidth)
        self.document().setUseDesignMetrics(True)
        self.setPlaceholderText(tr("พิมพ์ข้อความ…"))
        self.setPlainText(text)
        self.moveCursor(QTextCursor.End)
        self.textChanged.connect(self._fit)
        self.apply_style(st)
        self.show(); self.raise_(); self.setFocus()

    def apply_style(self, st: T.TBStyle):
        self.st = st
        z = self.pw.viewer.zoom
        dpi = self.pw.logicalDpiY() or 96
        f = qt_font(st.usable_font(), st.size * z, dpi)
        self.setFont(f); self.document().setDefaultFont(f)
        bw = max(1, round(st.bw * z)) if T.has_border(st) else 0
        border = f"{bw}px solid {_css_rgb(st.border)}" if bw else f"1px dashed {chrome.PAPER['guide']}"   # ไม่มีเส้น: เส้นประให้เห็นตอนพิมพ์
        self.setStyleSheet(f"QTextEdit{{background:{_css_rgb(st.fill) if st.fill is not None else 'transparent'};"
                           f"color:{_css_rgb(st.color)}; border:{border};}}")
        self.document().setDocumentMargin(T.PAD * z)
        self.setTabStopDistance(T.TAB * z)   # ระยะแท็บเท่าตอนวาดจริง (ไม่งั้นพิมพ์แล้วห่าง กดออกแล้วชิด)
        self._fit()

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.st.under:
            c = QColor.fromRgbF(*self.st.color)
            paint_underlines(self, lambda _p: self.st.under, self.st.size * self.pw.viewer.zoom, lambda _p: c)

    def _lines(self):
        """ระยะบรรทัดและเส้นฐานเท่ากับตอนวาดจริงทุกฟอนต์ (ไม่งั้นพิมพ์เสร็จแล้วข้อความขยับ)."""
        z, doc = self.pw.viewer.zoom, self.document()
        high = self.st.size * T.LINE_H * z
        b = doc.begin()
        while b.isValid():
            if abs(b.blockFormat().lineHeight() - high) > 0.01:
                bf = QTextBlockFormat(); bf.setLineHeight(high, QTextBlockFormat.FixedHeight.value)
                QTextCursor(b).mergeBlockFormat(bf)
            b = b.next()
        doc.documentLayout().documentSize()                  # จัดบรรทัดให้เสร็จก่อนวัด
        lay = doc.begin().layout()
        if not lay.lineCount():
            return
        ln = lay.lineAt(0)
        bw = max(1, round(self.st.bw * z)) if T.has_border(self.st) else 1
        want = round((T.inner(self.st) + T.first_baseline(self.st)) * z) - bw    # px จากขอบในของกล่อง
        root = doc.rootFrame(); ff = root.frameFormat()
        top = max(0, round(want - ln.y() - ln.ascent()))      # Qt วางบล็อกที่พิกเซลเต็มเสมอ
        x = self._box().x(); side = max(0.0, T.inner(self.st) * z - bw)      # เส้นประตอนพิมพ์ (ไม่มีกรอบจริง) กินที่ 1 จุด: หักออก ไม่งั้นพิมพ์เสร็จแล้วตัวหนังสือขยับไปซ้าย
        left = max(0.0, side + x - round(x))                                 # ช่องพิมพ์เริ่มที่พิกเซลเต็ม แต่หน้าวาดตามเศษจริง
        if abs(top - ff.topMargin()) > 0.05 or abs(left - ff.leftMargin()) > 0.05 or abs(2 * side - left - ff.rightMargin()) > 0.05:
            ff.setTopMargin(top); ff.setLeftMargin(left); ff.setRightMargin(max(0.0, 2 * side - left)); root.setFrameFormat(ff)

    def _fit(self):
        if self._fitting:
            return
        self._fitting = True
        try:
            self._lines()
            self._fit_box()
        finally:
            self._fitting = False

    def _box(self) -> QRectF:
        """กล่องบนจอ (พิกเซล). rect_pt เป็นพิกัดตามที่ตาเห็น: หน้าที่หมุนไว้จะถูกปรับให้ตรงตอนวาง ข้อความจึงลงตรงที่พิมพ์."""
        z, r = self.pw.viewer.zoom, self.rect_pt
        return QRectF(r.x0 * z, r.y0 * z, r.width * z, r.height * z)

    def _fit_box(self):
        z = self.pw.viewer.zoom
        bw = max(1, round(self.st.bw * z)) if T.has_border(self.st) else 1
        if self.autowidth:
            r = self._box()
            self.document().setTextWidth(-1)
            nat = self.document().size().width()
            ph = self.fontMetrics().horizontalAdvance(self.placeholderText()) + 2 * T.PAD * z
            room = min(self.pw.width() - r.x() - 2, self.most * z or 1e9)
            want = max(nat, ph if not self.toPlainText() else 0, 24 * z) + 2 * bw + 3
            self.capped = want > room
            w = max(10.0, min(want, room))
            self.rect_pt.x1 = self.rect_pt.x0 + w / z
        r = self._box()
        self.document().setTextWidth(max(10.0, r.width() - 2 * bw))
        h = max(self.document().size().height(), self.fontMetrics().lineSpacing() + 2 * T.PAD * z) + 2 * bw
        self.setGeometry(round(r.x()), round(r.y()), round(r.width()), int(h + 1))
        self.verticalScrollBar().setValue(0)
        if self.tip is not None:
            self.pw.update()             # เส้นชี้วาดบนหน้า ตามกล่องที่โตขึ้น

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape or (e.key() in (Qt.Key_Return, Qt.Key_Enter) and e.modifiers() & Qt.ControlModifier):
            self.commit(); return
        if self._style_key(e):
            return
        super().keyPressEvent(e)

    def _style_key(self, e) -> bool:
        if e.modifiers() == Qt.ControlModifier and e.key() in (Qt.Key_B, Qt.Key_I, Qt.Key_U):
            self.style_key.emit(e); return True
        return False

    def text(self) -> str:
        return self.toPlainText()

    def commit(self):
        if self.closed:
            return
        self.closed = True
        t = self.toPlainText().rstrip()
        self.emptied = not t.strip()            # ลบจนหมดแล้วตกลง (ไม่ใช่ Esc)
        self.hide(); self.deleteLater()
        (self.done.emit(t) if t.strip() else self.cancelled.emit())

    def cancel(self):
        if self.closed:
            return
        self.closed = True
        self.hide(); self.deleteLater()
        self.cancelled.emit()


class _FieldMixin:
    """ส่วนที่ช่องพิมพ์กับช่องรายการใช้ร่วมกัน (กรอกฟอร์มในช่องบนหน้าเลย ไม่มีหน้าต่างเด้ง)."""

    def _init_field(self, f: FF.Field, auto: bool, turn: int):
        self.f, self.xref, self.auto, self.turn = f, f.xref, auto, turn
        self.kind, self.closed, self.step, self.autowidth = "field", False, 0, False

    def overflow(self) -> bool:
        return not FF.fits(self.f, self.text(), self.st, self.turn)

    def _adapt(self) -> bool:
        """ปรับตามข้อความ: ขนาดอัตโนมัติ + เปลี่ยนฟอนต์ถ้าพิมพ์ไทยในฟอนต์ที่ไม่มีอักษรไทย. คืน True ถ้าเปลี่ยน."""
        st = FF.with_glyphs(self.st, self.text())
        if self.auto:
            st = replace(st, size=FF.auto_size(self.f, self.text(), st, self.turn))
        if st == self.st:
            return False
        self.apply_style(st)
        return True

    def _end(self, text):
        if self.closed:
            return
        self.closed = True
        self.hide(); self.deleteLater()
        self.cancelled.emit() if text is None else self.done.emit(text)

    def commit(self):
        self._end(self.text())

    def cancel(self):
        self._end(None)

    def _key(self, e) -> bool:
        """คีย์ร่วม: Esc = ยกเลิก, Tab / Shift+Tab = ช่องถัดไป/ก่อนหน้า, Enter = เสร็จ (ช่องหลายบรรทัด: Ctrl+Enter)."""
        k = e.key()
        if k == Qt.Key_Escape:
            self.cancel(); return True
        if k in (Qt.Key_Tab, Qt.Key_Backtab):
            self.step = -1 if k == Qt.Key_Backtab or e.modifiers() & Qt.ShiftModifier else 1
            self.commit(); return True
        if k in (Qt.Key_Return, Qt.Key_Enter) and (not self.f.multiline or e.modifiers() & Qt.ControlModifier):
            self.commit(); return True
        return False


class FieldEditor(_FieldMixin, TextBoxEditor):
    """พิมพ์ในช่องฟอร์ม: ขนาดกรอบคงที่ ข้อความอยู่ตำแหน่งเดียวกับที่จะบันทึก."""
    adapted = Signal()          # ขนาด/ฟอนต์ถูกปรับตามข้อความ หรือความยาวเปลี่ยน -> แผงขวาอัปเดต

    def __init__(self, pw, f: FF.Field, st: T.TBStyle, auto: bool, turn: int):
        self._init_field(f, auto, turn)
        self._busy = True
        TextBoxEditor.__init__(self, pw, f.rect, st, f.value, kind="field")
        self._init_field(f, auto, turn)
        self.setPlaceholderText("")
        self._busy = False
        self.apply_style(st)
        self.textChanged.connect(self._typed)

    def apply_style(self, st: T.TBStyle):
        self.st, f = st, self.f
        z, was, self._busy = self.pw.viewer.zoom, self._busy, True
        r = self.pw.disp_rect(self.rect_pt)
        self.setGeometry(round(r.x()), round(r.y()), max(8, round(r.width())), max(8, round(r.height())))
        font = qt_font(st.usable_font(), st.size * z, self.pw.logicalDpiY() or 96)
        self.setFont(font); self.document().setDefaultFont(font); self.document().setDocumentMargin(0)
        # ช่องที่ว่างอยู่เดิม: พื้นใส เห็นเส้น/ข้อความที่พิมพ์ไว้บนหน้า (พื้นทึบใช้บังค่าเดิมของช่องระหว่างแก้เท่านั้น)
        bg = _css_rgb(f.fill) if f.fill else chrome.PAPER["sheet"] if f.value else "transparent"
        self.setStyleSheet(f"QTextEdit{{background:{bg}; color:{_css_rgb(st.color)}; border:1px solid {chrome.PAPER['typing']}; padding:0;}}")
        lh, text = FF.lead(self.toPlainText()), self.toPlainText()
        opt = self.document().defaultTextOption()
        opt.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere if f.multiline else QTextOption.NoWrap)
        opt.setAlignment((Qt.AlignLeft, Qt.AlignHCenter, Qt.AlignRight)[f.align])
        self.document().setDefaultTextOption(opt)
        fm = QFontMetricsF(font)
        side = max(0, round(FF._inner(f) * z) - 1)
        if f.multiline:                                 # ระยะบรรทัดเท่าตอนวาดจริง
            cur = QTextCursor(self.document()); cur.select(QTextCursor.Document)
            bf = QTextBlockFormat(); bf.setLineHeight(st.size * lh * z, QTextBlockFormat.FixedHeight.value)
            cur.mergeBlockFormat(bf)
            top = FF.baseline(f, text, st, self.turn) * z - (st.size * lh * z - fm.descent())
        else:
            top = FF.baseline(f, text, st) * z - fm.ascent()
        self.setViewportMargins(side, max(0, round(top) - 1), side, 0)
        self._busy = was
        self.verticalScrollBar().setValue(0)

    def _fit(self):
        pass                                             # กรอบตายตัวตามช่อง ไม่ขยายตามข้อความ

    def _typed(self):
        if self._busy:
            return
        self._busy = True
        n = self.f.maxlen
        if n and len(self.toPlainText()) > n:            # ช่องจำกัดจำนวนตัวอักษร
            pos = self.textCursor().position()
            self.setPlainText(self.toPlainText()[:n])
            c = self.textCursor(); c.setPosition(min(pos, n)); self.setTextCursor(c)
        self._busy = False
        if not self._adapt():
            self.apply_style(self.st)
        self.adapted.emit()

    def text(self) -> str:
        return self.toPlainText()

    def set_text(self, t: str):
        self.setPlainText(t); self.moveCursor(QTextCursor.End)

    def insertFromMimeData(self, md):
        t = md.text()
        self.insertPlainText(t if self.f.multiline else " ".join(t.splitlines()))

    def keyPressEvent(self, e):
        if not self._key(e) and not self._style_key(e):
            QTextEdit.keyPressEvent(self, e)


class FillEditor(TextBoxEditor):
    """พิมพ์ลงช่องว่างของแบบฟอร์ม (จุดไข่ปลา): นั่งบนเส้นจุดเสมอ ยาวเกินช่อง = ย่อตัวอักษรให้เห็นทันที.
    Tab / Shift+Tab = ช่องถัดไป/ก่อนหน้า, Enter หรือคลิกที่อื่น = เสร็จ, Esc = ยกเลิก."""
    adapted = Signal()

    _ready = False

    def __init__(self, pw, blank, st: T.TBStyle):
        self.blank, self.want, self.step = blank, st, 0
        now, r, self.over = self._spot("")
        super().__init__(pw, r, now, kind="text", autowidth=True)
        self._ready = True
        self.setPlaceholderText(""); self._seat(True)
        self.textChanged.connect(self._seat)

    def _spot(self, t: str):
        """(รูปแบบ, กรอบกล่องพิมพ์, ยาวเกินช่องไหม) ของข้อความ t."""
        return fillin.seat(self.blank, FF.with_glyphs(self.want, t), t)

    def frame(self):
        """กรอบที่บอกว่ากำลังพิมพ์ช่องไหน."""
        return self.blank.rect

    def _seat(self, anew: bool = False):
        """ขนาดและตำแหน่งตามข้อความตอนนี้ (สูตรเดียวกับตอนลงหน้า)."""
        t = self.toPlainText()
        st, self.rect_pt, self.over = self._spot(t)
        if not anew and st == self.st:
            return self._fit()
        super().apply_style(st)
        self.adapted.emit()

    def apply_style(self, st: T.TBStyle):
        """แผงขวาเปลี่ยนฟอนต์/ขนาด/สี: เป็นค่าที่ต้องการ แล้วค่อยย่อให้พอดีช่อง."""
        if not self._ready:
            return super().apply_style(st)
        # แผงแสดงขนาดที่ย่อแล้ว: ไม่ได้แตะขนาด = ยังต้องการขนาดเต็มเหมือนเดิม
        self.want = replace(st, size=self.want.size) if abs(st.size - self.st.size) < 0.01 else st
        self._seat(True)

    def insertFromMimeData(self, md):
        self.insertPlainText(" ".join(md.text().split("\n")).strip())

    def keyPressEvent(self, e):
        k = e.key()
        if k == Qt.Key_Escape:
            self.cancel(); return
        if k in (Qt.Key_Tab, Qt.Key_Backtab):
            self.step = -1 if k == Qt.Key_Backtab or e.modifiers() & Qt.ShiftModifier else 1
            self.commit(); return
        if k in (Qt.Key_Return, Qt.Key_Enter):
            self.commit(); return
        if not self._style_key(e):
            QTextEdit.keyPressEvent(self, e)


class FieldCombo(_FieldMixin, QComboBox):
    """ช่องรายการเลือกในฟอร์ม: เลือกจากรายการตรงช่องได้เลย ปรับฟอนต์/ขนาด/สีที่แผงขวาได้เหมือนกัน."""
    done = Signal(str)
    cancelled = Signal()
    adapted = Signal()

    def __init__(self, pw, f: FF.Field, st: T.TBStyle, auto: bool, turn: int):
        QComboBox.__init__(self, pw)
        self._init_field(f, auto, turn)
        self.pw, self.rect_pt = pw, pymupdf_rect(f.rect)
        self.setEditable(f.editable)
        self.addItems(list(f.choices))         # ตัวเลือกเป็นคำในไฟล์: ห้ามแปล (คำแปลจะถูกเขียนลงไฟล์)
        i = self.findText(f.value)
        self.setCurrentIndex(i)
        if i < 0 and f.editable:
            self.setEditText(f.value)
        self.apply_style(st)
        self.currentTextChanged.connect(lambda _t: (self._adapt(), self.adapted.emit()))
        self.show(); self.raise_(); self.setFocus()

    def apply_style(self, st: T.TBStyle):
        self.st = st
        z, r = self.pw.viewer.zoom, self.pw.disp_rect(self.rect_pt)
        self.setGeometry(round(r.x()), round(r.y()), max(24, round(r.width())), max(12, round(r.height())))
        font = qt_font(st.usable_font(), st.size * z, self.pw.logicalDpiY() or 96)
        self.setFont(font)
        self.setStyleSheet(f"QComboBox{{color:{_css_rgb(st.color)}; background:{_css_rgb(self.f.fill) if self.f.fill else chrome.PAPER['sheet']};"
                           f"border:1px solid {chrome.PAPER['typing']}; border-radius:0; padding:0 2px; min-height:0;}}")

    def text(self) -> str:
        return self.currentText()

    def set_text(self, t: str):
        self.setEditText(t) if self.isEditable() else self.setCurrentIndex(self.findText(t))

    def event(self, e):
        if e.type() == QEvent.KeyPress and e.key() in (Qt.Key_Tab, Qt.Key_Backtab) and self._key(e):
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        if not self._key(e):
            super().keyPressEvent(e)


def _narrow(b: QComboBox):
    """ไม่ให้ชื่อยาว (ฟอนต์/สี) ดันแผงจนล้นจอ — ย่อตามความกว้างแผง ชื่อเต็มอยู่ในรายการ."""
    b.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    b.setMinimumContentsLength(8)


def _color_box(table, prefix: str) -> QComboBox:
    b = QComboBox()
    for name, c in table:
        b.addItem(chrome.swatch(c), f"{tr(prefix.strip())} {T.disp(name)}", c)   # ชื่อสีกำกับทุกช่อง
    b.setIconSize(QSize(14, 14))
    _narrow(b)
    return b


class TextBoxPanel(QFrame):
    """แผงขวา 'กล่องข้อความ': ฟอนต์ ขนาด สีตัวอักษร เส้นกรอบ สีกรอบ พื้นหลัง."""
    changed = Signal(object)        # TBStyle ใหม่
    delete_clicked = Signal()
    auto_changed = Signal(bool)     # ช่องฟอร์ม: ขนาดอัตโนมัติ (พอดีช่อง)
    all_clicked = Signal()          # ช่องฟอร์ม: ใช้รูปแบบนี้กับทุกช่อง

    def __init__(self, st: T.TBStyle):
        super().__init__()
        self._keep = False
        self.setObjectName("inspector"); self.setAttribute(Qt.WA_StyledBackground, True)
        v = QVBoxLayout(self); v.setContentsMargins(16, 14, 16, 16); v.setSpacing(12)
        t = QLabel(tr("กล่องข้อความ")); t.setObjectName("inspTitle"); self.title = t
        f = t.font(); f.setPointSizeF(f.pointSizeF() * 1.5); t.setFont(f); v.addWidget(t)
        self.sub = QLabel(""); self.sub.setObjectName("sub"); self.sub.setWordWrap(True); v.addWidget(self.sub)

        self.font_box = QComboBox(); self.font_box.setEditable(True); self.font_box.setInsertPolicy(QComboBox.NoInsert)
        self.font_box.setToolTip(tr("ฟอนต์ในเครื่องและที่มากับโปรแกรม (พิมพ์ชื่อเพื่อค้นหา)"))
        self.font_box.addItem(tr("Sarabun (มากับโปรแกรม)"), T.bundled_font())
        try:
            from .fontdb import font_list
            for name, path in font_list():
                if path.lower().endswith((".ttf", ".otf")):
                    self.font_box.addItem(name, path)
        except Exception:
            pass
        self.size_box = NumBox(); self.size_box.setRange(5, 96); self.size_box.setDecimals(1)
        self.size_box.setSingleStep(1); self.size_box.setPrefix(tr("ขนาด ")); self.size_box.setSuffix(" pt")
        self.color_box = _color_box(T.COLORS, "ตัวอักษร: ")
        self.style_row = StyleRow()
        self.width_box = QComboBox()
        for name, w in T.WIDTHS:
            self.width_box.addItem(f"{tr('เส้นกรอบ:')} {T.disp(name)}", w)
        _narrow(self.width_box); _narrow(self.font_box)
        self.border_box = _color_box(T.BORDERS, "สีกรอบ: ")
        self.fill_box = _color_box(T.FILLS, "พื้นหลัง: ")

        def card(*ws):
            c = QFrame(); c.setObjectName("card")
            cl = QVBoxLayout(c); cl.setContentsMargins(12, 10, 12, 10); cl.setSpacing(8)
            for w in ws:
                cl.addWidget(w)
            return c
        self.auto_box = QCheckBox(tr("ขนาดอัตโนมัติ (ย่อให้พอดีช่อง)"))
        self.auto_box.toggled.connect(lambda on: None if self._loading else self.auto_changed.emit(on))
        self.auto_box.hide()
        v.addWidget(card(self.font_box, self.size_box, self.auto_box, self.color_box, self.style_row))
        self.b_all = QPushButton(tr("ใช้รูปแบบนี้กับทุกช่องในไฟล์")); self.b_all.clicked.connect(self.all_clicked)
        self.b_all.setToolTip(tr("ตั้งฟอนต์/ขนาด/สีนี้ให้ช่องข้อความทุกช่อง รวมช่องที่ยังไม่ได้กรอก (Ctrl+Z ย้อนได้)"))
        self.b_all.hide(); v.addWidget(self.b_all)
        self.card2 = card(self.width_box, self.border_box, self.fill_box)
        v.addWidget(self.card2)
        self.status = QLabel(""); self.status.setWordWrap(True); self.status.setStyleSheet("font-weight:bold;")
        v.addWidget(self.status)
        hint = QLabel(tr("คลิกบนหน้า = กล่องใหม่ (ลากกรอบ = กำหนดความกว้าง) • ลากกล่อง = ย้าย • ลากจุดที่มุม/ขอบ = ย่อ-ขยายกล่อง • "
                      "คลิกกล่อง = แก้ข้อความ • Delete = ลบกล่องที่เลือก • ค่าที่ตั้งไว้ใช้กับกล่องถัดไปด้วย"))
        hint.setObjectName("sub"); hint.setWordWrap(True); v.addWidget(hint)
        self.hint = hint
        self.kind = "comment"
        self._hints = {"comment": hint.text(), "text": (
            "คลิกตรงไหนก็ได้บนหน้า แล้วพิมพ์ได้เลย (ลากกรอบ = กำหนดความกว้าง) • ระหว่างพิมพ์: คลุมดำ / Space / Tab / "
            "เปลี่ยนฟอนต์-ขนาด-สี ได้ • คลิกที่อื่น = เสร็จ (ข้อความกลายเป็นเนื้อหาในหน้า) • "
            "ย้าย/ลบทีหลัง: เครื่องมือ 'แก้ไข' → ลากขอบกรอบ = ย้าย, ชี้ขอบกรอบ + Delete = ลบ"), "field": (
            "พิมพ์ในช่องได้เลย แล้วปรับฟอนต์/ขนาด/สีที่นี่ เห็นผลทันที • Tab = ช่องถัดไป • Shift+Tab = ช่องก่อนหน้า • "
            "Enter หรือคลิกที่อื่น = เสร็จ • Esc = ยกเลิก • กลับมาแก้ทีหลัง: คลิกช่องนั้นอีกครั้ง")}
        v.addStretch(1)
        self.b_del = QPushButton(tr("ลบกล่องนี้")); self.b_del.clicked.connect(self.delete_clicked)
        v.addWidget(self.b_del)
        for w in (self.font_box, self.size_box, self.color_box, self.width_box, self.border_box, self.fill_box,
                  self.status, hint):
            w.setSizePolicy(QSizePolicy.Preferred, w.sizePolicy().verticalPolicy())
            w.setMinimumWidth(0)
        self._loading = False
        self.set_style(st)
        self.font_box.currentIndexChanged.connect(self._font_picked)
        self.style_row.changed.connect(self._emit)
        self.size_box.valueChanged.connect(self._emit)
        for b in (self.color_box, self.width_box, self.border_box, self.fill_box):
            b.currentIndexChanged.connect(self._emit)

    @staticmethod
    def _pick(box: QComboBox, value, eq=None):
        best, bd = 0, None
        for i in range(box.count()):
            d = box.itemData(i)
            if eq is not None:
                if eq(d, value):
                    return box.setCurrentIndex(i)
                continue
            if (d is None) != (value is None):
                continue
            dist = 0 if d is None else sum((a - b) ** 2 for a, b in zip(d, value))
            if bd is None or dist < bd:
                best, bd = i, dist
        box.setCurrentIndex(best)

    def set_style(self, st: T.TBStyle):
        self._loading = True
        self.st = st
        self.style_row.set(st.bold, st.italic, st.under)
        i = self.font_box.findData(st.font_path)
        if i < 0 and st.font_path:
            self.font_box.addItem(st.font_name or st.font_path, st.font_path); i = self.font_box.count() - 1
        self.font_box.setCurrentIndex(max(i, 0))
        self.size_box.setValue(st.size)
        self._pick(self.color_box, st.color)
        self._pick(self.width_box, st.bw, eq=lambda d, v: abs(d - v) < 1e-3)
        self._pick(self.border_box, st.border)
        self._pick(self.fill_box, st.fill)
        self._loading = False

    def set_kind(self, kind: str):
        """comment = กล่องคอมเมนต์ (มีเส้นกรอบ/พื้น) | text = เพิ่มข้อความลงหน้า (แค่ฟอนต์/ขนาด/สี)."""
        if kind == self.kind:
            return
        self.kind = kind
        self.title.setText(tr({"text": "เพิ่มข้อความ", "field": "ช่องฟอร์ม"}.get(kind, "กล่องข้อความ")))
        self.card2.setVisible(kind == "comment")
        self.auto_box.setVisible(kind == "field"); self.b_all.setVisible(kind == "field")
        self.hint.setText(tr(self._hints[kind]))
        self.b_del.setText(tr({"text": "ทิ้งข้อความนี้", "field": "ล้างช่องนี้"}.get(kind, "ลบกล่องนี้")))

    def set_auto(self, on: bool):
        self._loading, was = True, self._loading
        self.auto_box.setChecked(on)
        self._loading = was

    def set_state(self, sub: str, status: str, can_delete: bool):
        self.sub.setText(tr(sub)); self.status.setText(tr(status)); self.b_del.setEnabled(can_delete)

    def current(self) -> T.TBStyle:
        return T.TBStyle(font_name=self.font_box.currentText().replace(" (มากับโปรแกรม)", "").replace(" (bundled)", ""),
                         font_path=self.font_box.currentData() or T.bundled_font(), size=self.size_box.value(),
                         color=self.color_box.currentData(), border=self.border_box.currentData(),
                         bw=self.width_box.currentData(), fill=self.fill_box.currentData(),
                         bold=self.style_row.bold.isChecked(), italic=self.style_row.italic.isChecked(),
                         under=self.style_row.under.currentIndex())

    def _font_picked(self, *_):
        """เลือก 'Tahoma Bold' = Tahoma + ติ๊กตัวหนา (เอาติ๊กออกได้ทีหลัง)."""
        if self._loading or not self.font_box.currentData():
            return
        path, b, i = fontstyle.split(self.font_box.currentData())
        if b or i:
            self._loading = True
            k = self.font_box.findData(path)
            if k >= 0:
                self.font_box.setCurrentIndex(k)
                self.style_row.set(b or self.style_row.bold.isChecked(), i or self.style_row.italic.isChecked(),
                                   self.style_row.under.currentIndex())
            self._loading = False
        self._emit()

    def _emit(self, *_):
        if self._loading:
            return
        self.st = self.current()
        self.changed.emit(self.st)
