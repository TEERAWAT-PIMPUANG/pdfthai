"""หน้าต่างพิมพ์ภาษาไทย + ตัวอย่างก่อนพิมพ์."""
from __future__ import annotations

import pymupdf
from PySide6.QtCore import QRectF, QSizeF, Qt
from PySide6.QtGui import QColor, QImage, QPageLayout, QPageSize, QPainter, QPen, QPixmap
from PySide6.QtPrintSupport import QPrintDialog, QPrinter, QPrinterInfo
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QRadioButton,
    QVBoxLayout, QWidget,
)

from .chrome import IntBox
from .i18n import tr
from .printjob import ACTUAL, FIT, SHRINK, PrintOptions, hard_image, page_matrix, parse_range, place

PAPERS = [("A4", QPageSize.A4), ("A3", QPageSize.A3), ("A5", QPageSize.A5),
          ("Letter", QPageSize.Letter), ("Legal", QPageSize.Legal)]


class PrintDialog(QDialog):
    def __init__(self, parent, doc: pymupdf.Document, current: int, selected: list[int]):
        super().__init__(parent)
        self.setWindowTitle("พิมพ์")
        self.doc, self.current, self.selected = doc, current, selected
        self.printer = QPrinter(QPrinter.HighResolution)
        self.preview_index = 0

        root = QHBoxLayout(self)
        left = QVBoxLayout(); root.addLayout(left, 0)

        # เครื่องพิมพ์
        g = QGroupBox("เครื่องพิมพ์"); f = QFormLayout(g); left.addWidget(g)
        self.cb_printer = QComboBox()
        self.printers = QPrinterInfo.availablePrinters()
        default = QPrinterInfo.defaultPrinterName()
        for p in self.printers:
            self.cb_printer.addItem(p.printerName() + (tr("  (ค่าเริ่มต้น)") if p.printerName() == default else ""), p.printerName())
        if default:
            self.cb_printer.setCurrentIndex(max(0, self.cb_printer.findData(default)))
        if not self.printers:
            self.cb_printer.addItem("ไม่พบเครื่องพิมพ์ในเครื่องนี้", "")
        f.addRow("ชื่อ:", self.cb_printer)
        self.btn_props = QPushButton("ตั้งค่าขั้นสูงของเครื่องพิมพ์…")
        self.btn_props.clicked.connect(self._native_dialog)
        f.addRow("", self.btn_props)
        self.sp_copies = IntBox(); self.sp_copies.setRange(1, 999)
        f.addRow("จำนวนชุด:", self.sp_copies)

        # ช่วงหน้า
        g = QGroupBox("หน้าที่จะพิมพ์"); v = QVBoxLayout(g); left.addWidget(g)
        self.rb_all = QRadioButton(f"ทุกหน้า ({doc.page_count} หน้า)")
        self.rb_cur = QRadioButton(f"หน้าปัจจุบัน (หน้า {current + 1})")
        self.rb_sel = QRadioButton(f"หน้าที่เลือกในแถบหน้า ({len(selected)} หน้า)")
        self.rb_sel.setEnabled(bool(selected))
        h = QHBoxLayout(); self.rb_custom = QRadioButton("กำหนดเอง:")
        self.ed_range = QLineEdit(placeholderText="เช่น 1-3, 5, 8")
        h.addWidget(self.rb_custom); h.addWidget(self.ed_range)
        self.rb_all.setChecked(True)
        self.grp_range = QButtonGroup(self)
        for rb in (self.rb_all, self.rb_cur, self.rb_sel, self.rb_custom):
            self.grp_range.addButton(rb); rb.toggled.connect(self._refresh)
        v.addWidget(self.rb_all); v.addWidget(self.rb_cur); v.addWidget(self.rb_sel); v.addLayout(h)
        self.ed_range.textEdited.connect(lambda: (self.rb_custom.setChecked(True), self._refresh()))
        self.lb_range = QLabel(""); self.lb_range.setWordWrap(True); v.addWidget(self.lb_range)

        # กระดาษและขนาด
        g = QGroupBox("กระดาษและขนาด"); f = QFormLayout(g); left.addWidget(g)
        self.cb_paper = QComboBox()
        for name, ps in PAPERS:
            self.cb_paper.addItem(name, ps)
        self.cb_paper.currentIndexChanged.connect(self._refresh)
        f.addRow("กระดาษ:", self.cb_paper)
        self.cb_scale = QComboBox()
        self.cb_scale.addItem("พอดีกระดาษ", FIT)
        self.cb_scale.addItem("ขนาดจริง (100%)", ACTUAL)
        self.cb_scale.addItem("ย่อเฉพาะหน้าที่ใหญ่เกินกระดาษ", SHRINK)
        self.cb_scale.currentIndexChanged.connect(self._refresh)
        f.addRow("ขนาด:", self.cb_scale)
        self.cb_duplex = QComboBox()
        self.cb_duplex.addItem("พิมพ์หน้าเดียว", QPrinter.DuplexNone)
        self.cb_duplex.addItem("สองหน้า — พลิกด้านยาว", QPrinter.DuplexLongSide)
        self.cb_duplex.addItem("สองหน้า — พลิกด้านสั้น", QPrinter.DuplexShortSide)
        f.addRow("สองหน้า:", self.cb_duplex)
        self.ck_rotate = QCheckBox("หมุนหน้าแนวนอนให้พอดีกระดาษอัตโนมัติ"); self.ck_rotate.setChecked(True)
        self.ck_annots = QCheckBox("พิมพ์ไฮไลต์ / โน้ต / คอมเมนต์"); self.ck_annots.setChecked(True)
        self.ck_gray = QCheckBox("พิมพ์ขาวดำ (ประหยัดหมึกสี)")
        self.ck_image = QCheckBox("พิมพ์เป็นภาพ (ใช้เมื่อตัวหนังสือหายหรือเพี้ยนบนกระดาษ)")
        for ck in (self.ck_rotate, self.ck_annots, self.ck_gray, self.ck_image):
            ck.toggled.connect(self._refresh); f.addRow("", ck)
        left.addStretch(1)

        # ตัวอย่าง
        right = QVBoxLayout(); root.addLayout(right, 1)
        right.addWidget(QLabel("ตัวอย่างก่อนพิมพ์"))
        self.preview = QLabel(alignment=Qt.AlignCenter)
        self.preview.setMinimumSize(360, 480)
        self.preview.setStyleSheet("background:#6b6b6b;")
        right.addWidget(self.preview, 1)
        nav = QHBoxLayout(); right.addLayout(nav)
        self.btn_prev = QPushButton("◀ ก่อนหน้า"); self.btn_next = QPushButton("ถัดไป ▶")
        self.lb_prev = QLabel(""); self.lb_prev.setAlignment(Qt.AlignCenter)
        self.btn_prev.clicked.connect(lambda: self._move_preview(-1))
        self.btn_next.clicked.connect(lambda: self._move_preview(1))
        nav.addWidget(self.btn_prev); nav.addWidget(self.lb_prev, 1); nav.addWidget(self.btn_next)
        bb = QDialogButtonBox()
        self.btn_print = bb.addButton("พิมพ์", QDialogButtonBox.AcceptRole)
        bb.addButton("ยกเลิก", QDialogButtonBox.RejectRole)
        bb.accepted.connect(self._accept); bb.rejected.connect(self.reject)
        right.addWidget(bb)
        self.btn_print.setEnabled(bool(self.printers))
        self._refresh()

    # ---------------------------------------------------------------- helpers
    def _pages(self) -> list[int]:
        if self.rb_cur.isChecked():
            return [self.current]
        if self.rb_sel.isChecked():
            return list(self.selected)
        if self.rb_custom.isChecked():
            return parse_range(self.ed_range.text(), self.doc.page_count)
        return list(range(self.doc.page_count))

    def options(self) -> PrintOptions:
        return PrintOptions(pages=self._pages(), scaling=self.cb_scale.currentData(),
                            annots=self.ck_annots.isChecked(), auto_rotate=self.ck_rotate.isChecked(),
                            grayscale=self.ck_gray.isChecked(), as_image=self.ck_image.isChecked())

    def _apply_to_printer(self):
        name = self.cb_printer.currentData()
        if name:
            self.printer.setPrinterName(name)
        self.printer.setPageSize(QPageSize(self.cb_paper.currentData()))
        self.printer.setPageOrientation(QPageLayout.Portrait)
        self.printer.setDuplex(self.cb_duplex.currentData())
        self.printer.setColorMode(QPrinter.GrayScale if self.ck_gray.isChecked() else QPrinter.Color)
        self.printer.setCopyCount(self.sp_copies.value())
        self.printer.setCollateCopies(True)
        self.printer.setDocName("PDFThai")

    def _native_dialog(self):
        self._apply_to_printer()
        dlg = QPrintDialog(self.printer, self)
        dlg.setWindowTitle("ตั้งค่าเครื่องพิมพ์")
        if dlg.exec() == QDialog.Accepted:
            i = self.cb_printer.findData(self.printer.printerName())
            if i >= 0:
                self.cb_printer.setCurrentIndex(i)
            self.sp_copies.setValue(self.printer.copyCount())

    def _move_preview(self, d):
        self.preview_index += d
        self._refresh()

    def _refresh(self, *_):
        try:
            pages = self._pages()
            self._range_ok = True
            self.lb_range.setText(f"จะพิมพ์ {len(pages)} หน้า")
            self.btn_print.setEnabled(bool(self.printers) and bool(pages))
        except ValueError as e:
            pages = []
            self._range_ok = False
            self.lb_range.setText(f"[ผิดพลาด] {e}")
            self.btn_print.setEnabled(False)
        if not pages:
            self.preview.setText("ไม่มีหน้าที่จะพิมพ์"); self.lb_prev.setText("")
            return
        self.preview_index = max(0, min(self.preview_index, len(pages) - 1))
        self.btn_prev.setEnabled(self.preview_index > 0)
        self.btn_next.setEnabled(self.preview_index < len(pages) - 1)
        i = pages[self.preview_index]
        self.lb_prev.setText(f"แผ่นที่ {self.preview_index + 1} / {len(pages)}  (หน้า {i + 1} ของเอกสาร)")
        self.preview.setPixmap(self._preview_pixmap(i))

    def _preview_pixmap(self, i: int) -> QPixmap:
        size_pt = QPageSize(self.cb_paper.currentData()).size(QPageSize.Point)
        margin = 12.0  # ขอบที่เครื่องพิมพ์ทั่วไปพิมพ์ไม่ถึง (pt)
        box_w, box_h = max(self.preview.width(), 360) - 20, max(self.preview.height(), 480) - 20
        dpr = self.devicePixelRatioF()          # จอ 125%: วาดที่จุดจริงของจอ ไม่งั้นตัวอย่างเบลอ
        k = min(box_w / size_pt.width(), box_h / size_pt.height()) * dpr
        W, H = int(size_pt.width() * k), int(size_pt.height() * k)
        canvas = QImage(W, H, QImage.Format_RGB32); canvas.fill(QColor("white"))
        p = QPainter(canvas)
        area = QRectF(margin * k, margin * k, W - 2 * margin * k, H - 2 * margin * k)
        opts = self.options() if getattr(self, "_range_ok", False) else PrintOptions(pages=[i])
        page = self.doc[i]
        pw, ph = page.rect.width, page.rect.height
        rotate = opts.auto_rotate and ((pw > ph) == (area.height() >= area.width())) and abs(pw - ph) > 1
        target = place(pw, ph, area, 72 * k, opts, rotate)
        r = target.toAlignedRect().intersected(canvas.rect())
        p.drawImage(r, hard_image(page, page_matrix(pw, ph, target, rotate), r, opts.annots, opts.grayscale, soft=True))
        p.setPen(QPen(QColor(160, 160, 160), 1, Qt.DashLine))
        p.drawRect(area)
        p.end(); canvas.setDevicePixelRatio(dpr)
        return QPixmap.fromImage(canvas)

    def _accept(self):
        try:
            self.opts = self.options()
        except ValueError as e:
            QMessageBox.warning(self, "พิมพ์", str(e)); return
        self._apply_to_printer()
        self.accept()
