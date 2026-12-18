"""แก้ข้อความบนหน้าโดยตรง (แบบ Acrobat): กล่องแก้ไขวางทับย่อหน้า + พรีวิวผลจริงทั้งหน้าแบบสด.

- พิมพ์แล้ว ~0.3 วินาที หน้ากระดาษจะแสดงผลจริงที่จะบันทึก (บรรทัดที่ล้นต่อลงมา, ตารางถูกดันลง)
- แถบเหนือกล่อง: ตกลง / ยกเลิก / ลบย่อหน้า / ดันเนื้อหาด้านล่าง / ย่อให้พอดี + สถานะเป็นข้อความ
- Ctrl+Enter หรือคลิกที่อื่นบนหน้า = ตกลง, Esc = ยกเลิก
"""
from __future__ import annotations

import pymupdf
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QPixmap, QTextBlockFormat, QTextCursor
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFrame, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy, QTextEdit)

from .textedit import BlockEditor, BlockOptions, BlockResult, Paragraph, block_geometry

_FAMILIES: dict[int, str] = {}


def _qt_family(font_bytes: bytes, fallback: str) -> str:
    key = hash(font_bytes)
    if key not in _FAMILIES:
        fid = QFontDatabase.addApplicationFontFromData(font_bytes)
        fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
        _FAMILIES[key] = fams[0] if fams else fallback
    return _FAMILIES[key]


class _Edit(QTextEdit):
    submit = Signal()
    cancel = Signal()
    size_step = Signal(float)

    def keyPressEvent(self, e):
        if e.modifiers() & Qt.ControlModifier and e.key() in (Qt.Key_Greater, Qt.Key_Less, Qt.Key_BracketRight, Qt.Key_BracketLeft):
            self.size_step.emit(1.0 if e.key() in (Qt.Key_Greater, Qt.Key_BracketRight) else -1.0); return   # Ctrl+] / Ctrl+[ = ขยาย/ย่อ
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and e.modifiers() & Qt.ControlModifier:
            self.submit.emit(); return
        if e.key() == Qt.Key_Escape:
            self.cancel.emit(); return
        super().keyPressEvent(e)


class InlineTextEditor(QObject):
    committed = Signal(str, object)   # ข้อความใหม่, BlockOptions
    cancelled = Signal()
    finished = Signal()               # ปิดกล่องแล้ว (ทั้งตกลง/ยกเลิก) — ให้หน้าต่างหลักซ่อนแถบ

    def __init__(self, page_widget, editor: BlockEditor, para: Paragraph, zoom: float):
        super().__init__(page_widget)
        self.pw, self.ed, self.para, self.zoom = page_widget, editor, para, zoom
        self.original = para.text
        in_cell = any(l.cell for l in para.lines)   # ช่องตาราง: ย่อให้พอดีช่อง (ดันลงจะทำให้เส้นตารางขาด)
        self.opts = BlockOptions(push=not in_cell, fit=in_cell)
        self.result: BlockResult | None = None
        self._busy = False
        self.closed = False
        page = editor.doc[para.page_no]
        self.x0, self.right, self.lh = block_geometry(page, para)
        first = para.first
        self.anchor_r = None     # ชิดขวา (เช่น ตัวเลขในตาราง): กล่องแก้ยึดขอบขวา ขยายไปทางซ้ายได้ถึงเส้น/ช่องข้างเคียง
        if para.align == "right" and len(para.lines) == 1:
            lb = max(para.margins[0], first.lim_l + 1.5) if first.lim_l else para.margins[0]
            self.x0, self.right, self.anchor_r = min(lb, first.bbox.x0), first.bbox.x1, first.bbox.x1
        self.size = first.size

        z = zoom
        fb = editor.fonts_for(self.original).primary[0]
        fam = _qt_family(fb, "Times New Roman" if first.font.lower().startswith("times") else "Arial")
        qf = QFont(fam)
        dpi = page_widget.logicalDpiY() or 96
        self.base_pt = max(1.0, self.size * z * 72 / dpi)
        self.uk = 1.0   # ขนาดที่ผู้ใช้เลือก (เท่าของขนาดเดิม)
        qf.setPointSizeF(self.base_pt)   # ขนาดเศษส่วนได้ ให้ตัดบรรทัดตรงกับผลจริง
        qf.setHintingPreference(QFont.PreferNoHinting)
        qf.setBold(first.bold); qf.setItalic(first.italic)

        self.edit = _Edit(page_widget)
        self.edit.setAcceptRichText(False)
        self.edit.setFont(qf)
        self.edit.setFrameShape(QFrame.NoFrame)
        self.edit.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.edit.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.edit.setLineWrapMode(QTextEdit.FixedPixelWidth)
        self.edit.setLineWrapColumnOrWidth(int((self.right - self.x0) * z / 1.005))  # ตัวจัดหน้าเผื่อ 0.5%
        self.edit.setWordWrapMode(self.edit.wordWrapMode().WrapAtWordBoundaryOrAnywhere)
        if self.anchor_r is not None:
            opt = self.edit.document().defaultTextOption(); opt.setAlignment(Qt.AlignRight)
            self.edit.document().setDefaultTextOption(opt)
        self.edit.document().setDocumentMargin(0)
        c = QColor.fromRgbF(*first.color)
        self.edit.setStyleSheet(f"QTextEdit{{background:white; color:{c.name()}; border:1px dashed #0050ff;}}")
        self.edit.setPlainText(self.original)
        self._apply_line_height()
        self.edit.submit.connect(self.commit)
        self.edit.size_step.connect(lambda d: self.size_box.setValue(self.size_box.value() + d))
        self.edit.cancel.connect(self.cancel)
        self.edit.textChanged.connect(self._on_text)

        # แถบควบคุม — MainWindow นำไปใส่แถบเครื่องมือ "แก้ข้อความ" (ไม่บังเนื้อหาบนหน้า)
        # แผงด้านขวา "ข้อความ" — MainWindow นำไปใส่แผงแก้ข้อความ (ไม่บังเนื้อหาบนหน้า)
        self.bar = QFrame()
        b_ok = QPushButton("✓ ตกลง"); b_ok.setToolTip("Ctrl+Enter หรือคลิกที่อื่นบนหน้า"); b_ok.clicked.connect(self.commit)
        b_no = QPushButton("✕ ยกเลิก"); b_no.setToolTip("Esc"); b_no.clicked.connect(self.cancel)
        b_del = QPushButton("ลบย่อหน้า"); b_del.clicked.connect(self._delete)
        self.ck_push = QCheckBox("ดันเนื้อหาด้านล่างลง"); self.ck_push.setChecked(self.opts.push)
        self.ck_fit = QCheckBox("ย่อให้พอดีที่เดิม"); self.ck_fit.setChecked(self.opts.fit)
        self.ck_push.toggled.connect(self._on_opts); self.ck_fit.toggled.connect(self._on_opts)
        self.font_box = QComboBox()
        self.font_box.setEditable(True)
        self.font_box.setInsertPolicy(QComboBox.NoInsert)
        self.font_box.setMinimumWidth(170)
        self.font_box.setToolTip("ฟอนต์ที่ใช้: อัตโนมัติ = ฟอนต์เดิมในไฟล์ → ฟอนต์เดียวกันในเครื่อง → ฟอนต์ที่กว้างเท่ากัน → Sarabun")
        self.font_box.addItem("ฟอนต์: อัตโนมัติ (แนะนำ)", None)
        try:
            from .fontdb import font_list
            for name, path in font_list():
                self.font_box.addItem(name, path)
        except Exception:
            pass
        self.font_box.currentIndexChanged.connect(self._on_font)
        self.size_box = QDoubleSpinBox()
        self.size_box.setDecimals(1); self.size_box.setRange(4.0, 96.0); self.size_box.setSingleStep(0.5)
        self.size_box.setPrefix("ขนาด "); self.size_box.setSuffix(" pt")
        self.size_box.setValue(round(self.size, 1))
        self.size_box.setToolTip("ขนาดตัวอักษร (ทั้งย่อหน้า) — Ctrl+] ขยาย, Ctrl+[ ย่อ")
        self.size_box.setMinimumWidth(120)
        self.size_box.valueChanged.connect(self._on_size)
        self.status = QLabel("")
        self.status.setStyleSheet("font-weight:bold;")
        self.status.setMaximumWidth(380)   # ข้อความยาว (เช่นภาษาอังกฤษ) ไม่ดันแถบทั้งแถบไปซ่อน
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)   # จอแคบ: ตัดข้อความแทน (ดูเต็มที่ tooltip)
        self.status.setMinimumWidth(0)
        self.font_label = QLabel(f"ฟอนต์: {editor.fonts_for(self.original).label}")
        self.font_label.setStyleSheet("color:#333;")
        self.font_label.setMaximumWidth(320)
        self.font_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.font_label.setMinimumWidth(0)
        hint = QLabel("ลากขอบกรอบ = ย้ายข้อความ (ที่เดิมเป็นพื้นว่าง) • Ctrl+Enter = ตกลง • Esc = ยกเลิก • Ctrl+] / Ctrl+[ = ขยาย/ย่อตัวอักษร")
        from .chrome import build_inspector
        scan = any(getattr(ln, "ocr", False) for ln in para.lines)
        build_inspector(self.bar, "ข้อความ", f"{'ข้อความจากภาพสแกน' if scan else 'ย่อหน้า'} หน้า {para.page_no + 1}",
                        self.font_box, self.font_label, self.size_box, self.ck_push, self.ck_fit, self.status, hint,
                        b_del, b_no, b_ok)

        self.timer = QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(300)
        self.timer.timeout.connect(self._preview)
        self._place(len(para.lines))
        self.edit.show(); self.edit.raise_()
        self.edit.setFocus()
        cur = self.edit.textCursor(); cur.movePosition(QTextCursor.End); self.edit.setTextCursor(cur)
        self._set_status("[แก้ไข] พิมพ์ได้เลย — หน้าจะแสดงผลจริงขณะพิมพ์")

    # ---------------------------------------------------------------- layout
    def _apply_line_height(self):
        self._busy = True
        cur = QTextCursor(self.edit.document()); cur.select(QTextCursor.Document)
        fmt = QTextBlockFormat(); fmt.setLineHeight(self.lh * self.uk * self.zoom, 2)  # 2 = FixedHeight
        cur.mergeBlockFormat(fmt)
        self._busy = False

    def _place(self, n_lines: int):
        z = self.zoom
        first = self.para.first
        top = first.origin.y - self.size * 1.0
        x = int(self.x0 * z) - 3
        y = int(top * z) - 2
        # กรอบพอดีข้อความ: กว้างเท่าย่อหน้าเดิม/บรรทัดที่ยาวที่สุด (ไม่เกินระยะตัดบรรทัด)
        wrap = (self.right - self.x0) * z
        para_w = (self.para.bbox.x1 - self.x0) * z
        ideal = self.edit.document().idealWidth()
        w = int(min(wrap, max(para_w, ideal))) + 8
        if self.anchor_r is not None:
            w = int(min(wrap, max(self.para.bbox.width * z, ideal))) + 8
            x = int(self.anchor_r * z) + 5 - w
        h = int((max(n_lines, 1) * self.lh * self.uk + self.size * self.uk * 0.4) * z) + 6
        doc_h = int(self.edit.document().size().height()) + 6
        self.edit.setGeometry(x, y, w, max(h, doc_h))

    def _set_status(self, text: str):
        self.status.setText(text)
        self.status.setToolTip(self.status.text())  # ข้อความเต็มเมื่อถูกตัด

    # ---------------------------------------------------------------- events
    def _on_text(self):
        if self._busy:
            return
        self._apply_line_height()
        self._place(self.result.lines if self.result else len(self.para.lines))
        self.timer.start()

    def _on_opts(self, *_):
        if self.sender() is self.ck_fit and self.ck_fit.isChecked():
            self.ck_push.setChecked(False)
        elif self.sender() is self.ck_push and self.ck_push.isChecked():
            self.ck_fit.setChecked(False)
        self.opts = BlockOptions(push=self.ck_push.isChecked(), fit=self.ck_fit.isChecked(), size_k=self.uk)
        self.timer.start(10)

    def _on_size(self, v):
        self.uk = v / self.size if self.size else 1.0
        if abs(v - round(self.size, 1)) < 0.05:   # กลับมาขนาดเดิม = ขนาดเดิมเป๊ะ
            self.uk = 1.0
        f = self.edit.font(); f.setPointSizeF(self.base_pt * self.uk); self.edit.setFont(f)
        self._apply_line_height()
        self.opts = BlockOptions(push=self.opts.push, fit=self.opts.fit, size_k=self.uk)
        self._place(self.result.lines if self.result else len(self.para.lines))
        self.timer.start(10)

    def _on_font(self, i):
        self.ed.set_override(self.font_box.itemData(i))
        path = self.font_box.itemData(i)
        if path:
            fam = _qt_family(open(path, "rb").read(), self.edit.font().family())
            f = self.edit.font(); f.setFamily(fam); self.edit.setFont(f)
        self.timer.start(10)

    def text(self) -> str:
        return self.edit.toPlainText()

    def _preview(self):
        if self.closed:
            return
        try:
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
        self._place(res.lines)
        if not res.ok:
            self._set_status(f"[ผิดพลาด] {res.message}")
        elif res.off_page:
            self._set_status(f"[เตือน: ล้นขอบกระดาษ {res.off_page * 25.4 / 72:.0f} มม.] ตัดข้อความหรือติ๊ก 'ย่อให้พอดี'")
        elif res.overlap:
            self._set_status("[เตือน: ทับเนื้อหาด้านล่าง] ติ๊ก 'ดันเนื้อหาด้านล่างลง' หรือ 'ย่อให้พอดี'")
        elif res.pushed:
            self._set_status(f"[ดันลง {res.pushed:.0f} pt] {res.lines} บรรทัด — เนื้อหาด้านล่างเลื่อนตาม")
        elif res.scale < 0.999:
            self._set_status(f"[ย่อ {res.scale:.0%}] {res.lines} บรรทัด")
        else:
            self._set_status(f"[พอดี] {res.lines} บรรทัด")
        warn = "[ฟอนต์แทน] " if res.font_kind in ("fallback", "substitute") else ""
        self.font_label.setText(f"{warn}ฟอนต์: {res.font_label}")
        if res.scale < 0.999:   # ย่อให้พอดี: บอกขนาดจริงที่ได้
            self.font_label.setText(f"{warn}ฟอนต์: {res.font_label} • ย่อเหลือ {self.size * self.uk * res.scale:.1f} pt")
        self.font_label.setToolTip(self.font_label.text())

    def _delete(self):
        self.edit.blockSignals(True); self.edit.setPlainText(""); self.edit.blockSignals(False)
        self.commit()

    def commit(self):
        if self.closed:
            return
        text = self.text()
        self.close()
        same_style = abs(self.uk - 1) < 1e-3 and self.font_box.currentIndex() == 0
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
        self.closed = True
        self.timer.stop()
        self.edit.hide(); self.edit.deleteLater()
        self.finished.emit()
