"""PDFThai — โปรแกรม PDF แบบ portable สำหรับใช้ในองค์กร (ต้นแบบ v0.1).

ฟีเจอร์: เปิด/ซ่อมไฟล์ PDF เสีย, OCR ภาษาไทยให้ค้นหาได้, ค้นหาคำ, ส่งออกข้อความ
"""
from __future__ import annotations

import sys
from pathlib import Path

import pymupdf
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QAction, QImage, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QLabel, QLineEdit, QMainWindow, QMessageBox,
    QPlainTextEdit, QProgressDialog, QScrollArea, QSplitter, QToolBar, QWidget,
    QVBoxLayout,
)

from core.ocr import ocr_document
from core.paths import find_tessdata, find_tesseract_exe
from core.repair import open_pdf, save_clean

APP_NAME = "PDFThai"
# สถานะบอกด้วยข้อความเสมอ (ไม่ใช้สีอย่างเดียว)
TAG_OK, TAG_WARN, TAG_ERR, TAG_INFO = "[สำเร็จ]", "[เตือน]", "[ผิดพลาด]", "[ข้อมูล]"


class OcrWorker(QThread):
    progressed = Signal(int, int, str)
    finished_ok = Signal(object, str, list)
    failed = Signal(str)

    def __init__(self, doc, tessdata, exe):
        super().__init__()
        self.doc, self.tessdata, self.exe = doc, tessdata, exe
        self.cancel = False

    def run(self):
        try:
            def cb(i, total, msg):
                self.progressed.emit(i, total, msg)
                return not self.cancel
            # ทำงานกับสำเนา ไม่ให้ชนกับหน้าจอที่กำลังวาดเอกสารเดิม
            src = pymupdf.open("pdf", self.doc.tobytes())
            out, text, log = ocr_document(src, self.tessdata, self.exe, progress=cb)
            self.finished_ok.emit(out, text, log)
        except Exception as e:
            self.failed.emit(str(e))


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1200, 850)
        self.setAcceptDrops(True)
        self.doc: pymupdf.Document | None = None
        self.path: Path | None = None
        self.page_no = 0
        self.zoom = 1.25
        self.ocr_text = ""
        self.hits: list = []
        self.dirty = False

        self.view = QLabel(alignment=Qt.AlignCenter)
        self.view.setText("ลากไฟล์ PDF มาวาง หรือกด เปิดไฟล์ (Ctrl+O)")
        scroll = QScrollArea(widgetResizable=True)
        scroll.setWidget(self.view)

        self.logbox = QPlainTextEdit(readOnly=True)
        self.logbox.setPlaceholderText("บันทึกการทำงาน")
        right = QWidget(); lay = QVBoxLayout(right); lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(QLabel("บันทึกการทำงาน"))
        lay.addWidget(self.logbox)

        split = QSplitter()
        split.addWidget(scroll); split.addWidget(right)
        split.setSizes([850, 350])
        self.setCentralWidget(split)
        self._build_toolbar()
        self.page_label = QLabel("")
        self.state_label = QLabel("")
        self.statusBar().addWidget(self.state_label, 1)
        self.statusBar().addPermanentWidget(self.page_label)
        self._report_engines()
        self._update_actions()

    # ---------- UI ----------
    def _act(self, text, slot, shortcut=None, tip=None):
        a = QAction(text, self)
        a.triggered.connect(slot)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        a.setToolTip(f"{tip or text}" + (f" ({shortcut})" if shortcut else ""))
        return a

    def _build_toolbar(self):
        tb = QToolBar("หลัก"); tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.addToolBar(tb)
        self.a_open = self._act("เปิดไฟล์", self.open_dialog, "Ctrl+O")
        self.a_save = self._act("บันทึกเป็น…", self.save_as, "Ctrl+S",
                                "บันทึกเป็นไฟล์ใหม่ที่โครงสร้างถูกต้อง (ซ่อมแล้ว)")
        self.a_ocr = self._act("OCR ภาษาไทย", self.run_ocr, "Ctrl+R",
                               "อ่านข้อความจากหน้าที่เป็นภาพสแกน ให้ค้นหา/คัดลอกได้")
        self.a_txt = self._act("ส่งออกข้อความ…", self.export_text, "Ctrl+E")
        self.a_prev = self._act("◀ ก่อนหน้า", lambda: self.goto(self.page_no - 1), "PgUp")
        self.a_next = self._act("ถัดไป ▶", lambda: self.goto(self.page_no + 1), "PgDown")
        self.a_zin = self._act("ขยาย +", lambda: self.set_zoom(self.zoom * 1.2), "Ctrl+=")
        self.a_zout = self._act("ย่อ −", lambda: self.set_zoom(self.zoom / 1.2), "Ctrl+-")
        for a in (self.a_open, self.a_save, None, self.a_ocr, self.a_txt, None,
                  self.a_prev, self.a_next, self.a_zin, self.a_zout, None):
            tb.addSeparator() if a is None else tb.addAction(a)
        tb.addWidget(QLabel(" ค้นหา: "))
        self.search = QLineEdit(placeholderText="พิมพ์คำแล้วกด Enter")
        self.search.setMaximumWidth(220)
        self.search.returnPressed.connect(self.do_search)
        tb.addWidget(self.search)
        f = QAction(self); f.setShortcut(QKeySequence("Ctrl+F"))
        f.triggered.connect(lambda: self.search.setFocus()); self.addAction(f)

    def _update_actions(self):
        has = self.doc is not None
        for a in (self.a_save, self.a_ocr, self.a_txt, self.a_prev, self.a_next,
                  self.a_zin, self.a_zout):
            a.setEnabled(has)
        self.search.setEnabled(has)
        if has:
            self.page_label.setText(f"หน้า {self.page_no + 1} / {self.doc.page_count}   ซูม {int(self.zoom * 100)}%")
            self.setWindowTitle(f"{'* ' if self.dirty else ''}{self.path.name if self.path else 'ไม่มีชื่อ'} — {APP_NAME}")

    def log(self, tag, msg):
        self.logbox.appendPlainText(f"{tag} {msg}")

    def _report_engines(self):
        self.tessdata = find_tessdata()
        self.tess_exe = find_tesseract_exe()
        if not self.tessdata:
            self.log(TAG_WARN, "ไม่พบโมเดลภาษาไทย (tessdata/tha.traineddata) — ใช้ OCR ไม่ได้")
        elif self.tess_exe:
            self.log(TAG_INFO, "OCR พร้อม: tesseract (แม่นยำ)")
        else:
            self.log(TAG_WARN, "ไม่พบ tesseract — ใช้ OCR สำรองในตัว (แม่นยำน้อยกว่า)")

    # ---------- เปิด/บันทึก ----------
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            if u.toLocalFile().lower().endswith(".pdf"):
                self.load(u.toLocalFile()); break

    def open_dialog(self):
        f, _ = QFileDialog.getOpenFileName(self, "เปิดไฟล์ PDF", "", "PDF (*.pdf);;ทุกไฟล์ (*)")
        if f:
            self.load(f)

    def load(self, path):
        if not self._confirm_discard():
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            res = open_pdf(path)
        finally:
            QApplication.restoreOverrideCursor()
        self.logbox.appendPlainText(f"\n── {Path(path).name} ──")
        for line in res.log:
            self.log(TAG_INFO, line)
        if res.doc is not None and res.doc.needs_pass:
            from PySide6.QtWidgets import QInputDialog
            pw, ok = QInputDialog.getText(self, "รหัสผ่าน", "ไฟล์นี้มีรหัสผ่าน:", QLineEdit.Password)
            if not ok or not res.doc.authenticate(pw):
                self.log(TAG_ERR, "รหัสผ่านไม่ถูกต้อง"); return
            res.pages = res.doc.page_count
        if not res.ok and not (res.doc and res.doc.page_count):
            self.log(TAG_ERR, "เปิดไฟล์ไม่ได้ — ไฟล์เสียเกินกว่าจะกู้")
            QMessageBox.critical(self, APP_NAME, "เปิดไฟล์ไม่ได้: ไฟล์เสียเกินกว่าจะกู้\nดูรายละเอียดในบันทึกการทำงาน")
            return
        self.doc, self.path, self.page_no, self.ocr_text, self.hits = res.doc, Path(path), 0, "", []
        self.dirty = res.repaired
        if res.repaired:
            self.log(TAG_WARN, f"ไฟล์เสีย — ซ่อมแล้วด้วย {res.method} ({res.doc.page_count} หน้า) กด 'บันทึกเป็น…' เพื่อเก็บไฟล์ที่ซ่อมแล้ว")
            self.state_label.setText("⚠ ไฟล์นี้ถูกซ่อม — ยังไม่ได้บันทึก")
        else:
            self.log(TAG_OK, f"เปิดได้ปกติ ({res.doc.page_count} หน้า)")
            self.state_label.setText("✔ ไฟล์ปกติ")
        scanned = sum(1 for p in self.doc if len(p.get_text().strip()) < 20)
        if scanned:
            self.log(TAG_INFO, f"มี {scanned} หน้าที่เป็นภาพ/ไม่มีข้อความ — ใช้ 'OCR ภาษาไทย' เพื่อให้ค้นหาได้")
        self.render()

    def save_as(self):
        if not self.doc:
            return
        default = str(self.path.with_name(self.path.stem + "_fixed.pdf")) if self.path else ""
        f, _ = QFileDialog.getSaveFileName(self, "บันทึกเป็น", default, "PDF (*.pdf)")
        if not f:
            return
        if self.path and Path(f).resolve() == self.path.resolve():
            QMessageBox.warning(self, APP_NAME, "ห้ามบันทึกทับไฟล์ต้นฉบับ — กรุณาตั้งชื่อใหม่")
            return
        try:
            save_clean(self.doc, f)
        except Exception as e:
            self.log(TAG_ERR, f"บันทึกไม่สำเร็จ: {e}")
            QMessageBox.critical(self, APP_NAME, f"บันทึกไม่สำเร็จ:\n{e}"); return
        self.log(TAG_OK, f"บันทึกแล้ว: {f}")
        self.dirty = False
        self.state_label.setText(f"✔ บันทึกแล้ว: {Path(f).name}")
        self._update_actions()

    def _confirm_discard(self):
        if not self.dirty:
            return True
        r = QMessageBox.question(self, APP_NAME, "ยังไม่ได้บันทึกการเปลี่ยนแปลง ต้องการทิ้งหรือไม่?")
        return r == QMessageBox.Yes

    def closeEvent(self, e):
        e.accept() if self._confirm_discard() else e.ignore()

    # ---------- แสดงผล ----------
    def render(self):
        if not self.doc:
            return
        page = self.doc[self.page_no]
        pix = page.get_pixmap(matrix=pymupdf.Matrix(self.zoom, self.zoom), alpha=False)
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
        if self.hits:
            from PySide6.QtGui import QPainter, QPen, QColor
            p = QPainter(img)
            p.setPen(QPen(QColor(0, 90, 255), 3))  # กรอบน้ำเงินหนา — ไม่ใช้แดง/ส้ม
            for pno, r in self.hits:
                if pno == self.page_no:
                    p.drawRect(int(r.x0 * self.zoom), int(r.y0 * self.zoom),
                               int(r.width * self.zoom), int(r.height * self.zoom))
            p.end()
        self.view.setPixmap(QPixmap.fromImage(img))
        self._update_actions()

    def goto(self, n):
        if self.doc and 0 <= n < self.doc.page_count:
            self.page_no = n; self.render()

    def set_zoom(self, z):
        self.zoom = min(max(z, 0.3), 5.0); self.render()

    def do_search(self):
        q = self.search.text().strip()
        if not self.doc or not q:
            return
        self.hits = [(i, r) for i, p in enumerate(self.doc) for r in p.search_for(q)]
        if not self.hits:
            self.log(TAG_INFO, f"ไม่พบ '{q}' (ถ้าเป็นไฟล์สแกน ให้ทำ OCR ก่อน)")
            self.state_label.setText(f"ค้นหา '{q}': ไม่พบ")
        else:
            pages = sorted({i + 1 for i, _ in self.hits})
            self.log(TAG_OK, f"พบ '{q}' {len(self.hits)} แห่ง ในหน้า {', '.join(map(str, pages))}")
            self.state_label.setText(f"ค้นหา '{q}': พบ {len(self.hits)} แห่ง (กรอบสีน้ำเงิน)")
            nxt = [i for i, _ in self.hits if i >= self.page_no]
            self.page_no = nxt[0] if nxt else self.hits[0][0]
        self.render()

    # ---------- OCR ----------
    def run_ocr(self):
        if not self.doc:
            return
        if not self.tessdata:
            QMessageBox.warning(self, APP_NAME, "ไม่พบโมเดลภาษาไทย\nวางไฟล์ tha.traineddata ในโฟลเดอร์ tessdata ข้างโปรแกรม")
            return
        self.prog = QProgressDialog("กำลัง OCR…", "ยกเลิก", 0, self.doc.page_count, self)
        self.prog.setWindowTitle("OCR ภาษาไทย"); self.prog.setWindowModality(Qt.WindowModal)
        self.prog.setMinimumDuration(0)
        self.worker = OcrWorker(self.doc, self.tessdata, self.tess_exe)
        self.prog.canceled.connect(lambda: setattr(self.worker, "cancel", True))
        self.worker.progressed.connect(lambda i, t, m: (self.prog.setValue(i), self.prog.setLabelText(f"กำลัง OCR {m}")))
        self.worker.finished_ok.connect(self._ocr_done)
        self.worker.failed.connect(self._ocr_failed)
        self.a_ocr.setEnabled(False)
        self.worker.start()

    def _ocr_done(self, out, text, log):
        self.prog.close()
        for line in log:
            self.log(TAG_INFO, line)
        if any("ยกเลิก" in l for l in log):
            self.log(TAG_WARN, "OCR ถูกยกเลิก — ไม่เปลี่ยนแปลงเอกสาร")
        else:
            self.doc, self.ocr_text, self.hits, self.dirty = out, text, [], True
            self.log(TAG_OK, "OCR เสร็จ — ค้นหาคำได้แล้ว กด 'บันทึกเป็น…' เพื่อเก็บไฟล์")
            self.log(TAG_WARN, "ตรวจทานผลเสมอ: Tesseract อาจอ่านวรรณยุกต์ (่ ้) หลุด")
            self.state_label.setText("⚠ OCR แล้ว — ยังไม่ได้บันทึก")
            self.render()
        self._update_actions()

    def _ocr_failed(self, msg):
        self.prog.close()
        self.log(TAG_ERR, f"OCR ล้มเหลว: {msg}")
        QMessageBox.critical(self, APP_NAME, f"OCR ล้มเหลว:\n{msg}")
        self._update_actions()

    def export_text(self):
        if not self.doc:
            return
        text = self.ocr_text or "\n\n".join(p.get_text() for p in self.doc)
        if not text.strip():
            QMessageBox.information(self, APP_NAME, "ไม่มีข้อความ — ถ้าเป็นไฟล์สแกน ให้ทำ OCR ก่อน"); return
        default = str(self.path.with_suffix(".txt")) if self.path else ""
        f, _ = QFileDialog.getSaveFileName(self, "ส่งออกข้อความ", default, "ข้อความ (*.txt)")
        if f:
            Path(f).write_text(text, encoding="utf-8-sig")  # BOM ให้ Notepad เปิดไทยถูก
            self.log(TAG_OK, f"ส่งออกข้อความแล้ว: {f}")


def main():
    if "--selftest" in sys.argv:
        from core.selftest import run
        sys.exit(run())
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    w = MainWindow(); w.show()
    if len(sys.argv) > 1:
        w.load(sys.argv[1])
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
