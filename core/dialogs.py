"""หน้าต่างตั้งค่า: ลายเซ็น/ตรายาง, รหัสผ่าน, ลายน้ำ, หัว-ท้ายกระดาษ, รูปภาพ -> PDF."""
from __future__ import annotations

from pathlib import Path

import pymupdf

from .i18n import tr
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPoint, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QSlider, QVBoxLayout, QWidget,
)

from . import pagetools as pt
from .chrome import IntBox, NumBox, StatusLabel
from .printjob import parse_range


def _buttons(dlg, ok_text="ตกลง"):
    bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    bb.button(QDialogButtonBox.Ok).setText(ok_text)
    bb.button(QDialogButtonBox.Cancel).setText("ยกเลิก")
    bb.accepted.connect(dlg.accept); bb.rejected.connect(dlg.reject)
    return bb


class PageRangeBox(QGroupBox):
    """เลือกหน้า: ทุกหน้า / กำหนดเอง."""

    def __init__(self, page_count: int, title="ใช้กับหน้า"):
        super().__init__(title)
        self.n = page_count
        h = QHBoxLayout(self)
        self.cb = QComboBox(); self.cb.addItems(["ทุกหน้า", "กำหนดเอง"])
        self.ed = QLineEdit(placeholderText="เช่น 1-3, 5")
        self.ed.setEnabled(False)
        self.cb.currentIndexChanged.connect(lambda i: self.ed.setEnabled(i == 1))
        h.addWidget(self.cb); h.addWidget(self.ed, 1)

    def pages(self) -> list[int]:
        if self.cb.currentIndex() == 0:
            return list(range(self.n))
        return parse_range(self.ed.text(), self.n)


class ColorButton(QPushButton):
    def __init__(self, color=(0, 0, 0)):
        super().__init__()
        self.color = color
        self.clicked.connect(self._pick)
        self._paint()

    def _paint(self):
        r, g, b = (int(c * 255) for c in self.color)
        self.setText(f"  #{r:02X}{g:02X}{b:02X}")  # บอกรหัสสีเป็นข้อความด้วย ไม่ใช้สีอย่างเดียว
        pm = QPixmap(18, 18); pm.fill(QColor(r, g, b)); self.setIcon(QIcon(pm))

    def _pick(self):
        c = QColorDialog.getColor(QColor(*(int(v * 255) for v in self.color)), self, "เลือกสี")
        if c.isValid():
            self.color = (c.redF(), c.greenF(), c.blueF()); self._paint()


# ------------------------------------------------------------------ ลายเซ็น / ตรายาง
class SignaturePad(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(520, 200)
        self.paths: list[QPainterPath] = []
        self.pen_w = 3.0
        self.setCursor(Qt.CrossCursor)
        self.setStyleSheet("background:white;")

    def mousePressEvent(self, e):
        p = QPainterPath(e.position()); self.paths.append(p); self.update()

    def mouseMoveEvent(self, e):
        if self.paths:
            self.paths[-1].lineTo(e.position()); self.update()

    def paintEvent(self, e):
        p = QPainter(self); p.fillRect(self.rect(), Qt.white)
        p.setPen(QPen(QColor(200, 200, 200), 1, Qt.DashLine))
        y = int(self.height() * 0.75); p.drawLine(20, y, self.width() - 20, y)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(10, 20, 110), self.pen_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        for path in self.paths:
            p.drawPath(path)

    def png_bytes(self) -> bytes | None:
        if not self.paths:
            return None
        box = self.paths[0].boundingRect()
        for path in self.paths[1:]:
            box = box.united(path.boundingRect())
        box = box.adjusted(-6, -6, 6, 6)
        scale = 3  # ความละเอียด 3 เท่า ให้คมตอนพิมพ์
        img = QImage(int(box.width() * scale), int(box.height() * scale), QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img); p.setRenderHint(QPainter.Antialiasing)
        p.scale(scale, scale); p.translate(-box.topLeft())
        p.setPen(QPen(QColor(10, 20, 110), self.pen_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        for path in self.paths:
            p.drawPath(path)
        p.end()
        ba = QByteArray(); buf = QBuffer(ba); buf.open(QIODevice.WriteOnly); img.save(buf, "PNG")
        return bytes(ba)


class StampDialog(QDialog):
    """คลังลายเซ็น/ตรายาง — เลือกแล้วคลิกบนหน้าเพื่อวาง."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("ลายเซ็น / ตรายาง")
        self.resize(620, 460)
        self.chosen: Path | None = None
        v = QVBoxLayout(self)
        v.addWidget(QLabel(f"คลังของคุณ (เก็บไว้ที่ {pt.stamp_dir()})"))
        self.lst = QListWidget(); self.lst.setViewMode(QListWidget.IconMode)
        self.lst.setIconSize(QSize(160, 80)); self.lst.setResizeMode(QListWidget.Adjust)
        self.lst.setSpacing(8); self.lst.itemDoubleClicked.connect(lambda _: self._use())
        v.addWidget(self.lst, 1)
        h = QHBoxLayout(); v.addLayout(h)
        for text, fn in (("วาดลายเซ็นใหม่…", self._draw), ("เพิ่มจากไฟล์รูป…", self._import),
                         ("ลบ", self._delete)):
            b = QPushButton(text); b.clicked.connect(fn); h.addWidget(b)
        h.addStretch(1)
        self.btn_use = QPushButton("ใช้รายการนี้ → คลิกบนหน้าเพื่อวาง")
        self.btn_use.setDefault(True); self.btn_use.clicked.connect(self._use)
        h.addWidget(self.btn_use)
        v.addWidget(QLabel("วิธีวาง: คลิกตรงจุดที่ต้องการ (กว้าง 120 pt) หรือลากกรอบเพื่อกำหนดขนาดเอง • "
                           "วางได้หลายจุด กด Esc หรือปุ่ม 'เลือก' เพื่อหยุด"))
        self._reload()

    def _reload(self):
        self.lst.clear()
        for p in pt.list_stamps():
            it = QListWidgetItem(QIcon(str(p)), p.stem); it.setData(Qt.UserRole, str(p))
            self.lst.addItem(it)
        if self.lst.count():
            self.lst.setCurrentRow(0)
        self.btn_use.setEnabled(self.lst.count() > 0)

    def _draw(self):
        d = QDialog(self); d.setWindowTitle("วาดลายเซ็น")
        v = QVBoxLayout(d); pad = SignaturePad(); v.addWidget(pad)
        h = QHBoxLayout(); v.addLayout(h)
        name = QLineEdit(placeholderText="ชื่อ เช่น ลายเซ็น ธีรวัฒน์"); h.addWidget(QLabel("ชื่อ:")); h.addWidget(name, 1)
        clr = QPushButton("ล้าง"); clr.clicked.connect(lambda: (pad.paths.clear(), pad.update())); h.addWidget(clr)
        v.addWidget(_buttons(d, "บันทึกลงคลัง"))
        if d.exec() == QDialog.Accepted:
            data = pad.png_bytes()
            if not data:
                QMessageBox.information(self, "วาดลายเซ็น", "ยังไม่ได้วาด"); return
            pt.save_stamp_png(data, name.text() or "ลายเซ็น")
            self._reload()

    def _import(self):
        f, _ = QFileDialog.getOpenFileName(self, "เลือกรูปลายเซ็น/ตรายาง", "",
                                           "รูปภาพ (*.png *.jpg *.jpeg *.bmp *.tif *.tiff)")
        if not f:
            return
        name, ok = QInputDialog.getText(self, "ชื่อ", "ตั้งชื่อ:", text=Path(f).stem)
        if not ok:
            return
        rm = QMessageBox.question(self, "พื้นหลัง", "ทำพื้นหลังสีขาวให้โปร่งใส?\n(แนะนำสำหรับลายเซ็น/ตรายางที่สแกนมา)")
        try:
            pt.add_stamp_from_image(f, name or Path(f).stem, remove_white=rm == QMessageBox.Yes)
        except Exception as e:
            QMessageBox.warning(self, "เพิ่มรูป", f"เปิดรูปไม่ได้:\n{e}"); return
        self._reload()

    def _delete(self):
        it = self.lst.currentItem()
        if it and QMessageBox.question(self, "ลบ", f"ลบ '{it.text()}' ออกจากคลัง?") == QMessageBox.Yes:
            Path(it.data(Qt.UserRole)).unlink(missing_ok=True); self._reload()

    def _use(self):
        it = self.lst.currentItem()
        if it:
            self.chosen = Path(it.data(Qt.UserRole)); self.accept()


# ------------------------------------------------------------------ รหัสผ่าน
class SecurityDialog(QDialog):
    def __init__(self, parent, current: dict | None):
        super().__init__(parent)
        self.setWindowTitle("รหัสผ่านและสิทธิ์")
        v = QVBoxLayout(self)
        self.ck_open = QCheckBox("ต้องใส่รหัสผ่านเพื่อเปิดไฟล์")
        self.ed_open = QLineEdit(echoMode=QLineEdit.Password, placeholderText="รหัสเปิดไฟล์")
        self.ck_perm = QCheckBox("จำกัดสิทธิ์ (ต้องใช้รหัสเจ้าของเพื่อปลดล็อก)")
        self.ed_owner = QLineEdit(echoMode=QLineEdit.Password, placeholderText="รหัสเจ้าของ (ห้ามซ้ำกับรหัสเปิดไฟล์)")
        self.ck_print = QCheckBox("อนุญาตให้พิมพ์"); self.ck_print.setChecked(True)
        self.ck_copy = QCheckBox("อนุญาตให้คัดลอกข้อความ/รูป")
        self.ck_edit = QCheckBox("อนุญาตให้แก้ไขเอกสาร")
        self.ck_annot = QCheckBox("อนุญาตให้คอมเมนต์และกรอกฟอร์ม"); self.ck_annot.setChecked(True)
        self.ck_none = QCheckBox("ไม่ใช้รหัสผ่าน (ลบการป้องกันออกตอนบันทึก)")
        g = QGroupBox("รหัสเปิดไฟล์"); gl = QVBoxLayout(g); gl.addWidget(self.ck_open); gl.addWidget(self.ed_open); v.addWidget(g)
        g = QGroupBox("สิทธิ์การใช้งาน"); gl = QVBoxLayout(g)
        for w in (self.ck_perm, self.ed_owner, self.ck_print, self.ck_copy, self.ck_edit, self.ck_annot):
            gl.addWidget(w)
        v.addWidget(g)
        v.addWidget(self.ck_none)
        v.addWidget(QLabel("ใช้การเข้ารหัส AES-256 • มีผลเมื่อกดบันทึก • ถ้าลืมรหัส จะเปิดไฟล์ไม่ได้อีก"))
        v.addWidget(_buttons(self))
        for ck in (self.ck_open, self.ck_perm, self.ck_none):
            ck.toggled.connect(self._sync)
        if current:
            self.ck_open.setChecked(bool(current.get("user_pw")))
            self.ed_open.setText(current.get("user_pw", ""))
            self.ck_perm.setChecked(bool(current.get("owner_pw")) and current.get("owner_pw") != current.get("user_pw"))
            self.ed_owner.setText(current.get("owner_pw", ""))
            perms = current.get("permissions", -1)
            for ck, bit in ((self.ck_print, pymupdf.PDF_PERM_PRINT), (self.ck_copy, pymupdf.PDF_PERM_COPY),
                            (self.ck_edit, pymupdf.PDF_PERM_MODIFY), (self.ck_annot, pymupdf.PDF_PERM_ANNOTATE)):
                if self.ck_perm.isChecked():
                    ck.setChecked(bool(perms & bit))              # แสดงสิทธิ์เดิม ไม่งั้นกด OK แล้วสิทธิ์เปลี่ยนเอง
        self._sync()

    def _sync(self):
        none = self.ck_none.isChecked()
        for w in (self.ck_open, self.ck_perm):
            w.setEnabled(not none)
        self.ed_open.setEnabled(not none and self.ck_open.isChecked())
        perm = not none and self.ck_perm.isChecked()
        for w in (self.ed_owner, self.ck_print, self.ck_copy, self.ck_edit, self.ck_annot):
            w.setEnabled(perm)

    def result_settings(self) -> dict | None:
        """None = ไม่เข้ารหัส; dict = ค่าที่ส่งให้ doc.save()."""
        if self.ck_none.isChecked() or not (self.ck_open.isChecked() or self.ck_perm.isChecked()):
            return None
        user = self.ed_open.text() if self.ck_open.isChecked() else ""
        owner = self.ed_owner.text() if self.ck_perm.isChecked() else ""
        perms = (pymupdf.PDF_PERM_ACCESSIBILITY)
        if not self.ck_perm.isChecked():
            perms = -1
        else:
            if self.ck_print.isChecked():
                perms |= pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_PRINT_HQ
            if self.ck_copy.isChecked():
                perms |= pymupdf.PDF_PERM_COPY
            if self.ck_edit.isChecked():
                perms |= pymupdf.PDF_PERM_MODIFY | pymupdf.PDF_PERM_ASSEMBLE
            if self.ck_annot.isChecked():
                perms |= pymupdf.PDF_PERM_ANNOTATE | pymupdf.PDF_PERM_FORM
        return {"user_pw": user, "owner_pw": owner or user, "permissions": perms}

    def accept(self):
        if not self.ck_none.isChecked():
            if self.ck_open.isChecked() and len(self.ed_open.text()) < 4:
                QMessageBox.warning(self, "รหัสผ่าน", "รหัสเปิดไฟล์ต้องยาวอย่างน้อย 4 ตัว"); return
            if self.ck_perm.isChecked():
                if len(self.ed_owner.text()) < 4:
                    QMessageBox.warning(self, "รหัสผ่าน", "รหัสเจ้าของต้องยาวอย่างน้อย 4 ตัว"); return
                if self.ck_open.isChecked() and self.ed_owner.text() == self.ed_open.text():
                    QMessageBox.warning(self, "รหัสผ่าน", "รหัสเจ้าของต้องไม่ซ้ำกับรหัสเปิดไฟล์"); return
            if self.ck_open.isChecked():
                again, ok = QInputDialog.getText(self, "ยืนยัน", "พิมพ์รหัสเปิดไฟล์อีกครั้ง:", QLineEdit.Password)
                if not ok or again != self.ed_open.text():
                    QMessageBox.warning(self, "รหัสผ่าน", "รหัสเปิดไฟล์ไม่ตรงกัน"); return
        super().accept()


# ------------------------------------------------------------------ ลายน้ำ
class WatermarkDialog(QDialog):
    def __init__(self, parent, page_count: int):
        super().__init__(parent)
        self.setWindowTitle("ใส่ลายน้ำ")
        f = QFormLayout(self)
        self.ed = QLineEdit("สำเนา"); f.addRow("ข้อความ:", self.ed)
        f.addRow("", QLabel("ขึ้นบรรทัดใหม่ด้วย \\n เช่น สำเนา\\nห้ามเผยแพร่"))
        self.sp_size = IntBox(); self.sp_size.setRange(10, 200); self.sp_size.setValue(72); f.addRow("ขนาดตัวอักษร:", self.sp_size)
        self.color = ColorButton((0.75, 0.0, 0.0)); f.addRow("สี:", self.color)
        self.sl = QSlider(Qt.Horizontal); self.sl.setRange(5, 100); self.sl.setValue(25)
        self.lb = QLabel("25%"); self.sl.valueChanged.connect(lambda v: self.lb.setText(f"{v}%"))
        h = QHBoxLayout(); h.addWidget(self.sl); h.addWidget(self.lb); f.addRow("ความทึบ:", h)
        self.cb_angle = QComboBox(); self.cb_angle.addItems(["เฉียง 45°", "แนวนอน 0°", "เฉียง -45°", "แนวตั้ง 90°"])
        f.addRow("มุม:", self.cb_angle)
        self.ck_bold = QCheckBox("ตัวหนา"); self.ck_bold.setChecked(True); f.addRow("", self.ck_bold)
        self.cb_layer = QComboBox(); self.cb_layer.addItems(["ทับบนเนื้อหา (เห็นแน่นอน แม้เป็นไฟล์สแกน)", "อยู่ใต้เนื้อหา"])
        f.addRow("ตำแหน่ง:", self.cb_layer)
        self.rng = PageRangeBox(page_count); f.addRow(self.rng)
        f.addRow(_buttons(self, "ใส่ลายน้ำ"))

    def value(self) -> tuple[pt.Watermark, list[int]]:
        angle = {0: 45, 1: 0, 2: -45, 3: 90}[self.cb_angle.currentIndex()]
        wm = pt.Watermark(self.ed.text().replace("\\n", "\n"), self.sp_size.value(), self.color.color,
                          self.sl.value() / 100, angle, self.ck_bold.isChecked(), self.cb_layer.currentIndex() == 0)
        return wm, self.rng.pages()


# ------------------------------------------------------------------ หัว-ท้ายกระดาษ
class HeaderFooterDialog(QDialog):
    def __init__(self, parent, page_count: int, file_name: str):
        super().__init__(parent)
        self.setWindowTitle("หัว-ท้ายกระดาษ / เลขหน้า / Bates")
        self.file_name = file_name
        v = QVBoxLayout(self)
        g = QGroupBox("ข้อความ (เว้นว่างได้)"); grid = QGridLayout(g); v.addWidget(g)
        for c, t in enumerate(("ซ้าย", "กลาง", "ขวา")):
            grid.addWidget(QLabel(t), 0, c + 1, alignment=Qt.AlignCenter)
        self.eds = {}
        for r, (row, label) in enumerate((("h", "หัวกระดาษ"), ("f", "ท้ายกระดาษ"))):
            grid.addWidget(QLabel(label), r + 1, 0)
            for c, col in enumerate("lcr"):
                ed = QLineEdit(); self.eds[row + col] = ed; grid.addWidget(ed, r + 1, c + 1)
        self.eds["fc"].setText("หน้า {page} / {total}")
        v.addWidget(QLabel("รหัสพิเศษ: {page} เลขหน้า • {total} จำนวนหน้า • {date} วันที่ (พ.ศ.) • "
                           "{date_en} วันที่ (ค.ศ.) • {file} ชื่อไฟล์ • {bates} เลข Bates"))
        quick = QHBoxLayout(); v.addLayout(quick)
        for text, slot, val in (("เลขหน้า กลางล่าง", "fc", "หน้า {page} / {total}"),
                                ("Bates ขวาล่าง", "fr", "{bates}"), ("วันที่ ขวาบน", "hr", "{date}")):
            b = QPushButton("+ " + tr(text)); b.clicked.connect(lambda _=False, s=slot, x=val: self.eds[s].setText(x))
            quick.addWidget(b)
        f = QFormLayout(); v.addLayout(f)
        self.sp_size = IntBox(); self.sp_size.setRange(6, 36); self.sp_size.setValue(10); f.addRow("ขนาดตัวอักษร:", self.sp_size)
        self.color = ColorButton((0, 0, 0)); f.addRow("สี:", self.color)
        self.sp_mx = NumBox(); self.sp_mx.setRange(0, 50); self.sp_mx.setValue(12.7); self.sp_mx.setSuffix(" มม.")
        self.sp_my = NumBox(); self.sp_my.setRange(0, 50); self.sp_my.setValue(8.5); self.sp_my.setSuffix(" มม.")
        f.addRow("ระยะขอบซ้าย-ขวา:", self.sp_mx); f.addRow("ระยะขอบบน-ล่าง:", self.sp_my)
        self.sp_start = IntBox(); self.sp_start.setRange(0, 99999); self.sp_start.setValue(1); f.addRow("เลขหน้าเริ่มที่:", self.sp_start)
        g = QGroupBox("เลข Bates"); bf = QFormLayout(g); v.addWidget(g)
        self.ed_prefix = QLineEdit(placeholderText="เช่น RCL-"); bf.addRow("คำนำหน้า:", self.ed_prefix)
        self.sp_bstart = IntBox(); self.sp_bstart.setRange(0, 99999999); self.sp_bstart.setValue(1); bf.addRow("เริ่มที่:", self.sp_bstart)
        self.sp_digits = IntBox(); self.sp_digits.setRange(1, 12); self.sp_digits.setValue(6); bf.addRow("จำนวนหลัก:", self.sp_digits)
        self.rng = PageRangeBox(page_count); v.addWidget(self.rng)
        self.preview = StatusLabel(); v.addWidget(self.preview)      # ข้อความยาว = "…" + เต็มใน tooltip (หน้าต่างไม่ยืดจนเลยจอ)
        for w in list(self.eds.values()) + [self.ed_prefix]:
            w.textChanged.connect(self._prev)
        for w in (self.sp_start, self.sp_bstart, self.sp_digits):
            w.valueChanged.connect(self._prev)
        v.addWidget(_buttons(self, "ใส่"))
        self._prev()

    def value(self) -> tuple[pt.HeaderFooter, list[int]]:
        mm = 72 / 25.4
        hf = pt.HeaderFooter({k: e.text() for k, e in self.eds.items() if e.text().strip()},
                             self.sp_size.value(), self.color.color, self.sp_mx.value() * mm,
                             self.sp_my.value() * mm, self.sp_start.value(), self.ed_prefix.text(),
                             self.sp_bstart.value(), self.sp_digits.value(), self.file_name)
        return hf, self.rng.pages()

    def _prev(self):
        try:
            hf, pages = self.value()
            n = len(pages)
            names = {"hl": "หัวซ้าย", "hc": "หัวกลาง", "hr": "หัวขวา", "fl": "ท้ายซ้าย", "fc": "ท้ายกลาง", "fr": "ท้ายขวา"}
            parts = [f"{tr(names[k])} = '{pt.expand(t, hf, 0, n)}'" for k, t in hf.slots.items()]
            self.preview.setText(tr("ตัวอย่างหน้าแรก: ") + (" • ".join(parts) or tr("(ยังไม่มีข้อความ)")))
        except ValueError as e:
            self.preview.setText(f"[ผิดพลาด] {e}")


# ------------------------------------------------------------------ รูปภาพ -> PDF
def ask_password(parent, doc, name: str) -> str | None:
    """ถามรหัสผ่านของไฟล์จนกว่าจะถูก (ไม่เกิน 5 ครั้ง). คืนรหัส หรือ None = ยกเลิก/ผิดครบ. ใส่ผิดต้องบอกว่าผิด ไม่ใช่ปิดไปเงียบๆ."""
    note = ""
    for _ in range(5):
        pw, ok = QInputDialog.getText(parent, tr("รหัสผ่าน"), f"{name}\n" + note + tr("ไฟล์นี้มีรหัสผ่าน:"), QLineEdit.Password)
        if not ok:
            return None
        if doc.authenticate(pw):
            return pw
        note = tr("[รหัสผ่านไม่ถูกต้อง] ลองอีกครั้ง") + "\n"
    return None


def lost_note(res) -> str:
    """ข้อความเตือนเมื่อไฟล์เสียจนหน้าหาย (เปิดไฟล์ / เทียบไฟล์ ใช้ข้อความเดียวกัน)."""
    return "\n\n".join(tr(x) for x in (
        f"[ไฟล์เสีย] กู้ได้ {res.pages} จาก {res.pages + res.lost} หน้า" if res.lost else f"[ไฟล์เสียหนัก] กู้ได้ {res.pages} หน้า แต่ไม่รู้ว่าเดิมมีกี่หน้า",
        "หน้าที่กู้ได้ก็อาจมีรูปหรือข้อความหายไป — เทียบกับต้นฉบับก่อนใช้" if res.holes else "",
        "มักเกิดจากดาวน์โหลดหรือคัดลอกไม่ครบ: ขอไฟล์ใหม่จากต้นทาง\nไฟล์เดิมในเครื่องยังไม่ถูกแก้") if x)


class ImagesDialog(QDialog):
    def __init__(self, parent, files: list[str]):
        super().__init__(parent)
        self.setWindowTitle("สร้าง PDF จากรูปภาพ")
        self.resize(520, 420)
        v = QVBoxLayout(self)
        v.addWidget(QLabel("ลากเพื่อเรียงลำดับหน้า:"))
        self.lst = QListWidget(); self.lst.setDragDropMode(QListWidget.InternalMove)
        for f in files:
            it = QListWidgetItem(Path(f).name); it.setData(Qt.UserRole, f); self.lst.addItem(it)
        v.addWidget(self.lst, 1)
        h = QHBoxLayout(); v.addLayout(h)
        b = QPushButton("+ เพิ่มรูป"); b.clicked.connect(self._add); h.addWidget(b)
        b = QPushButton("ลบที่เลือก"); b.clicked.connect(lambda: [self.lst.takeItem(self.lst.row(i)) for i in self.lst.selectedItems()]); h.addWidget(b)
        h.addStretch(1)
        f = QFormLayout(); v.addLayout(f)
        self.cb = QComboBox(); self.cb.addItems(["A4 (วางรูปพอดีกระดาษ)", "Letter", "ขนาดเท่ารูป"]); f.addRow("ขนาดหน้า:", self.cb)
        self.sp_m = NumBox(); self.sp_m.setRange(0, 30); self.sp_m.setValue(5); self.sp_m.setSuffix(" มม."); f.addRow("ขอบ:", self.sp_m)
        self.ck_ocr = QCheckBox("ทำ OCR ภาษาไทยต่อเลย (ให้ค้นหาข้อความได้)"); f.addRow("", self.ck_ocr)
        v.addWidget(_buttons(self, "สร้าง PDF"))

    def _add(self):
        fs, _ = QFileDialog.getOpenFileNames(self, "เลือกรูป", "", IMAGE_FILTER)
        for f in fs:
            it = QListWidgetItem(Path(f).name); it.setData(Qt.UserRole, f); self.lst.addItem(it)

    def value(self):
        files = [self.lst.item(i).data(Qt.UserRole) for i in range(self.lst.count())]
        size = {0: "A4", 1: "Letter", 2: "image"}[self.cb.currentIndex()]
        return files, size, self.sp_m.value() * 72 / 25.4, self.ck_ocr.isChecked()


IMAGE_FILTER = "รูปภาพ (*.jpg *.jpeg *.png *.tif *.tiff *.bmp *.gif *.webp)"
