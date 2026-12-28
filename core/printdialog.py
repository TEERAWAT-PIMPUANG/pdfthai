"""หน้าต่างพิมพ์ภาษาไทย + ตัวอย่างก่อนพิมพ์."""
from __future__ import annotations

import time

import pymupdf
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QImage, QPageLayout, QPageSize, QPainter, QPen, QPixmap
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QRadioButton,
    QVBoxLayout,
)

from . import chrome, printers
from .chrome import IntBox, StatusLabel
from .i18n import tr
from .printjob import ACTUAL, FIT, SHRINK, PrintOptions, hard_image, page_matrix, parse_range, place

PAPERS = [("A4", QPageSize.A4), ("A3", QPageSize.A3), ("A5", QPageSize.A5),
          ("Letter", QPageSize.Letter), ("Legal", QPageSize.Legal)]


class PrintDialog(QDialog):
    """หน้าต่างขึ้นทันทีเสมอ: เครื่องพิมพ์ในวงแลนอาจตอบช้าเป็นนาที จึงอ่านแค่รายชื่อ แล้วติดต่อเฉพาะตัวที่เลือก ในเธรด (core/printers.py)."""
    PATIENCE = 500               # ms ก่อนบอกว่ากำลังรอเครื่องพิมพ์ (ปกติตอบก่อนนี้ ข้อความไม่กะพริบ)
    FRESH = 30                   # วินาทีที่คำตอบยังเชื่อได้ เก่ากว่านี้ถามใหม่ก่อนพิมพ์

    def __init__(self, parent, doc: pymupdf.Document, current: int, selected: list[int]):
        super().__init__(parent)
        self.setWindowTitle(tr("พิมพ์"))
        self.doc, self.current, self.selected = doc, current, selected
        self.printer = None                       # เปิดเมื่อเครื่องพิมพ์ตอบแล้วเท่านั้น (_with_printer)
        self._answers: dict[str, tuple[float, str]] = {}      # ชื่อ -> (เวลาที่ตอบ, ผลของ printers.knock)
        self._asking: dict[str, float] = {}       # ชื่อที่ยังไม่ตอบ -> เวลาที่เริ่มถาม
        self._then = None                         # งานที่ทำทันทีที่เครื่องพิมพ์ตอบ (กดพิมพ์ไปแล้ว)
        self.preview_index = 0

        root = QHBoxLayout(self)
        left = QVBoxLayout(); root.addLayout(left, 0)

        # เครื่องพิมพ์
        g = QGroupBox(tr("เครื่องพิมพ์")); f = QFormLayout(g); left.addWidget(g)
        self.cb_printer = QComboBox()
        self.printers, default = printers.names()
        for name in self.printers:
            self.cb_printer.addItem(name + (tr("  (ค่าเริ่มต้น)") if name == default else ""), name)
        self.cb_printer.setCurrentIndex(self.cb_printer.findData(default) if default else -1)       # -1: ยังไม่มีค่าเริ่มต้น (_contact ให้ Windows เลือก)
        if not self.printers:
            self.cb_printer.addItem(tr("ไม่พบเครื่องพิมพ์ในเครื่องนี้"), ""); self.cb_printer.setCurrentIndex(0)
        f.addRow(tr("ชื่อ:"), self.cb_printer)
        self.btn_props = QPushButton(tr("ตั้งค่าขั้นสูงของเครื่องพิมพ์…"))
        self.btn_props.clicked.connect(lambda: self._with_printer(self._native_dialog))
        self.btn_props.setEnabled(bool(self.printers)); f.addRow("", self.btn_props)
        self.sp_copies = IntBox(); self.sp_copies.setRange(1, 999)
        f.addRow(tr("จำนวนชุด:"), self.sp_copies)

        # ช่วงหน้า
        g = QGroupBox(tr("หน้าที่จะพิมพ์")); v = QVBoxLayout(g); left.addWidget(g)
        self.rb_all = QRadioButton(tr(f"ทุกหน้า ({doc.page_count} หน้า)"))
        self.rb_cur = QRadioButton(tr(f"หน้าปัจจุบัน (หน้า {current + 1})"))
        self.rb_sel = QRadioButton(tr(f"หน้าที่เลือกในแถบหน้า ({len(selected)} หน้า)"))
        self.rb_sel.setEnabled(bool(selected))
        h = QHBoxLayout(); self.rb_custom = QRadioButton(tr("กำหนดเอง:"))
        self.ed_range = QLineEdit(placeholderText=tr("เช่น 1-3, 5, 8"))
        h.addWidget(self.rb_custom); h.addWidget(self.ed_range)
        self.rb_all.setChecked(True)
        self.grp_range = QButtonGroup(self)
        for rb in (self.rb_all, self.rb_cur, self.rb_sel, self.rb_custom):
            self.grp_range.addButton(rb); rb.toggled.connect(self._refresh)
        v.addWidget(self.rb_all); v.addWidget(self.rb_cur); v.addWidget(self.rb_sel); v.addLayout(h)
        self.ed_range.textEdited.connect(lambda: (self.rb_custom.setChecked(True), self._refresh()))
        self.lb_range = QLabel(""); self.lb_range.setWordWrap(True); v.addWidget(self.lb_range)

        # กระดาษและขนาด
        g = QGroupBox(tr("กระดาษและขนาด")); f = QFormLayout(g); left.addWidget(g)
        self.cb_paper = QComboBox()
        for name, ps in PAPERS:
            self.cb_paper.addItem(tr(name), ps)
        self.cb_paper.currentIndexChanged.connect(self._refresh)
        f.addRow(tr("กระดาษ:"), self.cb_paper)
        self.cb_scale = QComboBox()
        self.cb_scale.addItem(tr("พอดีกระดาษ"), FIT)
        self.cb_scale.addItem(tr("ขนาดจริง (100%)"), ACTUAL)
        self.cb_scale.addItem(tr("ย่อเฉพาะหน้าที่ใหญ่เกินกระดาษ"), SHRINK)
        self.cb_scale.currentIndexChanged.connect(self._refresh)
        f.addRow(tr("ขนาด:"), self.cb_scale)
        self.cb_duplex = QComboBox()
        self.cb_duplex.addItem(tr("พิมพ์หน้าเดียว"), QPrinter.DuplexNone)
        self.cb_duplex.addItem(tr("สองหน้า — พลิกด้านยาว"), QPrinter.DuplexLongSide)
        self.cb_duplex.addItem(tr("สองหน้า — พลิกด้านสั้น"), QPrinter.DuplexShortSide)
        f.addRow(tr("สองหน้า:"), self.cb_duplex)
        self.ck_rotate = QCheckBox(tr("หมุนหน้าแนวนอนให้พอดีกระดาษอัตโนมัติ")); self.ck_rotate.setChecked(True)
        self.ck_annots = QCheckBox(tr("พิมพ์ไฮไลต์ / โน้ต / คอมเมนต์")); self.ck_annots.setChecked(True)
        self.ck_gray = QCheckBox(tr("พิมพ์ขาวดำ (ประหยัดหมึกสี)"))
        self.ck_image = QCheckBox(tr("พิมพ์เป็นภาพ (ใช้เมื่อตัวหนังสือหายหรือเพี้ยนบนกระดาษ)"))
        for ck in (self.ck_rotate, self.ck_annots, self.ck_gray, self.ck_image):
            ck.toggled.connect(self._refresh); f.addRow("", ck)
        left.addStretch(1)

        # ตัวอย่าง
        right = QVBoxLayout(); root.addLayout(right, 1)
        right.addWidget(QLabel(tr("ตัวอย่างก่อนพิมพ์")))
        self.preview = QLabel(alignment=Qt.AlignCenter)
        self.preview.setMinimumSize(360, 480)
        self.preview.setObjectName("preview")
        right.addWidget(self.preview, 1)
        nav = QHBoxLayout(); right.addLayout(nav)
        self.btn_prev = QPushButton(tr("◀ ก่อนหน้า")); self.btn_next = QPushButton(tr("ถัดไป ▶"))
        self.lb_prev = QLabel(""); self.lb_prev.setAlignment(Qt.AlignCenter)
        self.btn_prev.clicked.connect(lambda: self._move_preview(-1))
        self.btn_next.clicked.connect(lambda: self._move_preview(1))
        nav.addWidget(self.btn_prev); nav.addWidget(self.lb_prev, 1); nav.addWidget(self.btn_next)
        self.lb_wait = StatusLabel(); right.addWidget(self.lb_wait)          # มีที่ของตัวเองเสมอ: ข้อความขึ้นแล้วหน้าต่างไม่ขยับ
        bb = QDialogButtonBox()
        self.btn_print = bb.addButton(tr("พิมพ์"), QDialogButtonBox.AcceptRole)
        bb.addButton(tr("ยกเลิก"), QDialogButtonBox.RejectRole)
        bb.accepted.connect(self._accept); bb.rejected.connect(self.reject)
        right.addWidget(bb)
        self.cb_printer.currentIndexChanged.connect(self._picked)
        self._clock = QTimer(self, interval=200, timeout=self._tell)
        self._refresh()

    # ---------------------------------------------------------------- เครื่องพิมพ์
    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(100, self, self._contact)      # หน้าต่างขึ้นก่อน แล้วค่อยติดต่อล่วงหน้า: กดพิมพ์แล้วไม่ต้องรอ

    def done(self, r):
        self._then = None; self._clock.stop()
        super().done(r)

    def _picked(self, *_):
        self._then = None                        # เปลี่ยนเครื่องพิมพ์ระหว่างรอตัวเดิม = ไม่พิมพ์ตัวเดิมแล้ว
        self._contact(); self._refresh()

    def _contact(self, again: bool = False):
        name = self.cb_printer.currentData() if self.cb_printer.currentIndex() >= 0 else ""
        if self.printers and name not in self._asking and (again or name not in self._answers):
            self._asking[name] = time.monotonic(); printers.ask(name, self._answered)
        self._tell()

    def _answered(self, name: str, why: str):
        self._asking.pop(name, None)
        if not name:                             # Windows เลือกค่าเริ่มต้นให้แล้ว: ใช้เมื่อผู้ใช้ยังไม่ได้เลือกเอง
            self._answers[name] = (0.0, "")
            if self.cb_printer.currentIndex() < 0:
                self.cb_printer.setCurrentIndex(self.cb_printer.findData(why))
            self._tell(); return
        self._answers[name] = (time.monotonic(), why)
        then = self._then if name == self.cb_printer.currentData() else None
        if then is not None:
            self._then = None
            if why in ("", printers.OFFLINE):
                self._refresh(); self._go(then); return
            self._refresh(); self._tell()
            QMessageBox.warning(self, tr("พิมพ์"), tr("ติดต่อเครื่องพิมพ์นี้ไม่ได้ จึงยังไม่ได้พิมพ์\nเลือกเครื่องพิมพ์อื่น หรือตรวจว่าเครื่องพิมพ์และเครื่องที่แชร์เปิดอยู่ แล้วกดพิมพ์ใหม่"))
            return
        self._tell()

    def _tell(self):
        """บอกเป็นคำว่าเครื่องพิมพ์ที่เลือกเป็นอย่างไร. ตอบปกติ = ไม่มีข้อความ."""
        name = self.cb_printer.currentData() or ""; since = self._asking.get(name); _, why = self._answers.get(name, (0, ""))
        if self.printers and not name:
            text = "[ยังไม่ได้เลือกเครื่องพิมพ์] เลือกชื่อเครื่องพิมพ์ก่อน" if since is None or (time.monotonic() - since) * 1000 >= self.PATIENCE else ""
        elif since is not None:
            text = ("[รอเครื่องพิมพ์ตอบ] ตอบแล้วจะพิมพ์ให้ทันที" if self._then else "[กำลังติดต่อ] เครื่องพิมพ์นี้ตอบช้า รอสักครู่"
                    if (time.monotonic() - since) * 1000 >= self.PATIENCE else "")
        else:
            text = {"": "", printers.OFFLINE: "[ออฟไลน์] Windows แจ้งว่าเครื่องพิมพ์นี้ไม่ได้ต่ออยู่"}.get(why, f"[ติดต่อไม่ได้] เครื่องพิมพ์นี้ไม่ตอบ (รหัส {why})")
        if self.lb_wait.text() != tr(text):
            self.lb_wait.setText(text)
        if since is not None and self.isVisible():
            self._clock.start()
        else:
            self._clock.stop()

    def _with_printer(self, then):
        """ทำ then() เมื่อเครื่องพิมพ์ที่เลือกตอบแล้ว. ระหว่างรอหน้าต่างไม่ค้าง กดยกเลิกหรือเลือกเครื่องอื่นได้."""
        if not self.cb_printer.currentData():
            self._tell(); return
        when, why = self._answers.get(self.cb_printer.currentData(), (0.0, "?"))
        if why in ("", printers.OFFLINE) and time.monotonic() - when < self.FRESH:
            self._go(then); return
        self._then = then
        self._contact(again=True); self._refresh()

    def _go(self, then):
        name = self.cb_printer.currentData()
        if self.printer is None or self.printer.printerName() != name:      # ตัวเดิม: ห้ามเปิดใหม่ ค่าที่ตั้งในหน้าต่างของเครื่องพิมพ์จะหาย
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                self.printer = printers.open_printer(name)
            finally:
                QApplication.restoreOverrideCursor()
        if self.printer is None:
            QMessageBox.warning(self, tr("พิมพ์"), tr("เปิดเครื่องพิมพ์ไม่ได้ (เครื่องพิมพ์ออฟไลน์หรือถูกยกเลิก)")); return
        then()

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
        dlg.setWindowTitle(tr("ตั้งค่าเครื่องพิมพ์"))
        if dlg.exec() == QDialog.Accepted:
            p = self.printer; i = self.cb_printer.findData(p.printerName())
            if i >= 0:
                self._answers[p.printerName()] = (time.monotonic(), ""); self.cb_printer.setCurrentIndex(i)      # เพิ่งเปิดได้จากหน้าต่างนั้น
            self.sp_copies.setValue(p.copyCount())
            for box, now in ((self.cb_paper, p.pageLayout().pageSize().id()), (self.cb_duplex, p.duplex())):      # ไม่งั้นค่าในหน้าต่างนี้ทับสิ่งที่เพิ่งเลือก
                k = next((k for k in range(box.count()) if box.itemData(k) == now), -1)
                if k >= 0:
                    box.setCurrentIndex(k)
            self.ck_gray.setChecked(p.colorMode() == QPrinter.GrayScale)

    def _move_preview(self, d):
        self.preview_index += d
        self._refresh()

    def _refresh(self, *_):
        try:
            pages = self._pages()
            self._range_ok = True
            self.lb_range.setText(tr(f"จะพิมพ์ {len(pages)} หน้า"))
            self.btn_print.setEnabled(bool(self.cb_printer.currentData()) and bool(pages) and self._then is None)
        except ValueError as e:
            pages = []
            self._range_ok = False
            self.lb_range.setText(tr(f"[ผิดพลาด] {e}"))
            self.btn_print.setEnabled(False)
        if not pages:
            self.preview.setText(tr("ไม่มีหน้าที่จะพิมพ์")); self.lb_prev.setText("")
            return
        self.preview_index = max(0, min(self.preview_index, len(pages) - 1))
        self.btn_prev.setEnabled(self.preview_index > 0)
        self.btn_next.setEnabled(self.preview_index < len(pages) - 1)
        i = pages[self.preview_index]
        self.lb_prev.setText(tr(f"แผ่นที่ {self.preview_index + 1} / {len(pages)}  (หน้า {i + 1} ของเอกสาร)"))
        self.preview.setPixmap(self._preview_pixmap(i))

    def _preview_pixmap(self, i: int) -> QPixmap:
        size_pt = QPageSize(self.cb_paper.currentData()).size(QPageSize.Point)
        margin = 12.0  # ขอบที่เครื่องพิมพ์ทั่วไปพิมพ์ไม่ถึง (pt)
        box_w, box_h = max(self.preview.width(), 360) - 20, max(self.preview.height(), 480) - 20
        dpr = self.devicePixelRatioF()          # จอ 125%: วาดที่จุดจริงของจอ ไม่งั้นตัวอย่างเบลอ
        k = min(box_w / size_pt.width(), box_h / size_pt.height()) * dpr
        W, H = int(size_pt.width() * k), int(size_pt.height() * k)
        canvas = QImage(W, H, QImage.Format_RGB32); canvas.fill(chrome.paper("sheet"))
        p = QPainter(canvas)
        area = QRectF(margin * k, margin * k, W - 2 * margin * k, H - 2 * margin * k)
        opts = self.options() if getattr(self, "_range_ok", False) else PrintOptions(pages=[i])
        page = self.doc[i]
        pw, ph = page.rect.width, page.rect.height
        rotate = opts.auto_rotate and ((pw > ph) == (area.height() >= area.width())) and abs(pw - ph) > 1
        target = place(pw, ph, area, 72 * k, opts, rotate)
        r = target.toAlignedRect().intersected(canvas.rect())
        p.drawImage(r, hard_image(page, page_matrix(pw, ph, target, rotate), r, opts.annots, opts.grayscale, soft=True))
        p.setPen(QPen(chrome.paper("margin"), 1, Qt.DashLine))
        p.drawRect(area)
        p.end(); canvas.setDevicePixelRatio(dpr)
        return QPixmap.fromImage(canvas)

    def _accept(self):
        try:
            self.options()
        except ValueError as e:
            QMessageBox.warning(self, tr("พิมพ์"), tr(str(e))); return
        self._with_printer(self._finish)

    def _finish(self):
        try:
            self.opts = self.options()           # ระหว่างรอเครื่องพิมพ์ ผู้ใช้อาจแก้ช่วงหน้า
        except ValueError as e:
            QMessageBox.warning(self, tr("พิมพ์"), tr(str(e))); return
        self._apply_to_printer()
        self.accept()
