"""หน้าต่างตั้งค่า: ลายเซ็น/ตรายาง, รหัสผ่าน, ลายน้ำ, หัว-ท้ายกระดาษ, รูปภาพ -> PDF."""
from __future__ import annotations

import os
from pathlib import Path

import pymupdf

from .i18n import keep, own, tr, trs
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPoint, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QSlider, QVBoxLayout, QWidget,
)

from . import chrome
from . import pagetools as pt
from .chrome import IntBox, NumBox, StatusLabel
from .printjob import parse_range


def _buttons(dlg, ok_text="ตกลง"):
    bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    bb.button(QDialogButtonBox.Ok).setText(tr(ok_text))
    bb.button(QDialogButtonBox.Cancel).setText(tr("ยกเลิก"))
    bb.accepted.connect(dlg.accept); bb.rejected.connect(dlg.reject)
    return bb


class PageRangeBox(QGroupBox):
    """เลือกหน้า: ทุกหน้า / กำหนดเอง."""

    def __init__(self, page_count: int, title="ใช้กับหน้า"):
        super().__init__(tr(title))
        self.n = page_count
        h = QHBoxLayout(self)
        self.cb = QComboBox(); self.cb.addItems(trs(["ทุกหน้า", "กำหนดเอง"]))
        self.ed = QLineEdit(placeholderText=tr("เช่น 1-3, 5"))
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
        self.setIcon(chrome.swatch(self.color, 18))

    def _pick(self):
        c = QColorDialog.getColor(QColor(*(int(v * 255) for v in self.color)), self, tr("เลือกสี"))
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

    def mousePressEvent(self, e):
        p = QPainterPath(e.position()); self.paths.append(p); self.update()

    def mouseMoveEvent(self, e):
        if self.paths:
            self.paths[-1].lineTo(e.position()); self.update()

    def paintEvent(self, e):
        p = QPainter(self); p.fillRect(self.rect(), chrome.paper("sheet"))
        p.setPen(QPen(chrome.paper("base"), 1, Qt.DashLine))
        y = int(self.height() * 0.75); p.drawLine(20, y, self.width() - 20, y)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(chrome.paper("pen"), self.pen_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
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
        p.setPen(QPen(chrome.paper("pen"), self.pen_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        for path in self.paths:
            p.drawPath(path)
        p.end()
        ba = QByteArray(); buf = QBuffer(ba); buf.open(QIODevice.WriteOnly); img.save(buf, "PNG")
        return bytes(ba)


class StampDialog(QDialog):
    """คลังลายเซ็น/ตรายาง — เลือกแล้วคลิกบนหน้าเพื่อวาง."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(tr("ลายเซ็น / ตรายาง"))
        self.resize(620, 460)
        self.chosen: Path | None = None
        v = QVBoxLayout(self)
        v.addWidget(QLabel(tr(f"คลังของคุณ (เก็บไว้ที่ {pt.stamp_dir()})")))
        self.lst = QListWidget(); self.lst.setViewMode(QListWidget.IconMode)
        self.lst.setIconSize(QSize(160, 80)); self.lst.setResizeMode(QListWidget.Adjust)
        self.lst.setSpacing(8); self.lst.itemDoubleClicked.connect(lambda _: self._use())
        v.addWidget(self.lst, 1)
        h = QHBoxLayout(); v.addLayout(h); h.addWidget(QLabel(tr("สีหมึก:")))
        self.ink = QComboBox(); self.ink.setObjectName("stampInk"); self.ink.setMinimumWidth(190); self.ink.activated.connect(self._set_ink)
        self.ink.addItem(chrome.swatch(None), tr("สีเดิมของไฟล์"), None)
        for name, rgb in pt.INKS:
            self.ink.addItem(chrome.swatch(rgb), tr(name), rgb)
        self.ink.addItem(tr("เลือกสีเอง…"), "pick"); h.addWidget(self.ink)
        self.ink_note = QLabel(); self.ink_note.setWordWrap(True); h.addWidget(self.ink_note, 1)
        self.lst.currentItemChanged.connect(lambda *_: self._show_ink())
        h = QHBoxLayout(); v.addLayout(h)
        for text, fn in (("วาดลายเซ็นใหม่…", self._draw), ("เพิ่มจากไฟล์รูป…", self._import),
                         ("ลบ", self._delete)):
            b = QPushButton(tr(text)); b.clicked.connect(fn); h.addWidget(b)
        h.addStretch(1)
        self.btn_use = QPushButton(tr("ใช้รายการนี้ → คลิกบนหน้าเพื่อวาง"))
        self.btn_use.setDefault(True); self.btn_use.clicked.connect(self._use)
        h.addWidget(self.btn_use)
        v.addWidget(QLabel(tr("วิธีวาง: คลิกตรงจุดที่ต้องการ (กว้าง 120 pt) หรือลากกรอบเพื่อกำหนดขนาดเอง • "
                           "วางได้หลายจุด กด Esc หรือปุ่ม 'เลือก' เพื่อหยุด")))
        self._reload()

    def _reload(self):
        self.lst.clear()
        for p in pt.list_stamps():
            ok = pt.readable_stamp(p); it = QListWidgetItem(self._thumb(p), p.stem if ok else tr(f"[เปิดไม่ได้] {own(p.stem)}")); it.setData(Qt.UserRole, str(p)); it.setData(Qt.UserRole + 1, ok)
            self.lst.addItem(it)
        if self.lst.count():
            self.lst.setCurrentRow(0)
        self._show_ink()

    def _thumb(self, p: Path) -> QIcon:
        pm = self._on_paper(p); ic = QIcon(pm); ic.addPixmap(pm, QIcon.Selected)      # เลือกอยู่: ชื่อมีแถบสี รูปต้องเห็นสีจริง ไม่ย้อมฟ้า
        return ic

    def _show_ink(self):
        """ช่องสีหมึกตามรูปที่เลือกอยู่."""
        it = self.lst.currentItem(); p = Path(it.data(Qt.UserRole)) if it else None; ok = p is not None and pt.can_tint(p); rgb = pt.stamp_ink(p) if ok else None
        while self.ink.count() > len(pt.INKS) + 2:                 # สีที่เลือกเองของรูปก่อนหน้า
            self.ink.removeItem(len(pt.INKS) + 1)
        k = next((i for i in range(len(pt.INKS) + 1) if self.ink.itemData(i) == rgb or rgb and i and max(abs(a - b) for a, b in zip(self.ink.itemData(i), rgb)) < 0.003), -1)
        if k < 0:
            k, code = len(pt.INKS) + 1, QColor.fromRgbF(*rgb).name().upper(); self.ink.insertItem(k, chrome.swatch(rgb), tr(f"กำหนดเอง {code}"), rgb)
        good = it is not None and bool(it.data(Qt.UserRole + 1)); self.btn_use.setEnabled(good)
        self.ink.setCurrentIndex(k); self.ink.setEnabled(ok)
        self.ink_note.setText("" if p is None else tr("[เปิดไม่ได้] ไฟล์รูปนี้เสีย — ลบออกแล้วเพิ่มรูปอีกครั้ง") if not good else tr("ใช้กับรูปที่เลือก ไฟล์เดิมไม่ถูกแก้ กลับไปสีเดิมได้") if ok else
                              tr("[เปลี่ยนสีไม่ได้] รูปนี้มีพื้นหลังทึบ — เพิ่มรูปอีกครั้ง แล้วตอบ 'ใช่' ให้ทำพื้นใส"))

    def _set_ink(self, k: int):
        it = self.lst.currentItem(); p = Path(it.data(Qt.UserRole)); rgb = self.ink.itemData(k)
        if rgb == "pick":
            c = QColorDialog.getColor(QColor.fromRgbF(*(pt.stamp_ink(p) or pt.INKS[0][1])), self, tr("เลือกสี"))
            if not c.isValid():
                return self._show_ink()
            rgb = (c.redF(), c.greenF(), c.blueF())
        pt.set_stamp_ink(p, tuple(rgb) if rgb else None); it.setIcon(self._thumb(p)); self._show_ink()

    def _on_paper(self, p: Path) -> QPixmap:
        """ภาพย่อบนกระดาษขาวเหมือนตอนวางบนหน้า (หมึกเข้มพื้นใสวางบนธีมมืดตรงๆ จะมองไม่เห็น)."""
        k, box = self.devicePixelRatioF(), self.lst.iconSize(); out = QPixmap(box * k); out.fill(chrome.paper("sheet"))
        im = QPixmap(); im.loadFromData(pt.stamp_png(p)); m = round(5 * k)
        if not im.isNull():
            im = im.scaled(out.width() - 2 * m, out.height() - 2 * m, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            q = QPainter(out); q.drawPixmap((out.width() - im.width()) // 2, (out.height() - im.height()) // 2, im); q.end()
        out.setDevicePixelRatio(k)
        return out

    def _draw(self):
        d = QDialog(self); d.setWindowTitle(tr("วาดลายเซ็น"))
        v = QVBoxLayout(d); pad = SignaturePad(); v.addWidget(pad)
        h = QHBoxLayout(); v.addLayout(h)
        name = QLineEdit(placeholderText=tr("ชื่อ เช่น ลายเซ็นผู้จัดการ")); h.addWidget(QLabel(tr("ชื่อ:"))); h.addWidget(name, 1)
        clr = QPushButton(tr("ล้าง")); clr.clicked.connect(lambda: (pad.paths.clear(), pad.update())); h.addWidget(clr)
        v.addWidget(_buttons(d, "บันทึกลงคลัง"))
        if d.exec() == QDialog.Accepted:
            data = pad.png_bytes()
            if not data:
                QMessageBox.information(self, tr("วาดลายเซ็น"), tr("ยังไม่ได้วาด")); return
            pt.save_stamp_png(data, name.text() or tr("ลายเซ็น"))
            self._reload()

    def _import(self):
        f = pick_file(self, "เลือกรูปลายเซ็น/ตรายาง", IMAGE_FILTER)
        if not f:
            return
        name, ok = QInputDialog.getText(self, tr("ชื่อ"), tr("ตั้งชื่อ:"), text=Path(f).stem)
        if not ok:
            return
        try:                                   # พื้นใสอยู่แล้ว: ไม่มีอะไรให้ถาม
            white = not pt.has_clear_background(f) and QMessageBox.question(
                self, tr("พื้นหลัง"), tr("ทำพื้นหลังสีขาวให้โปร่งใส?\n(แนะนำสำหรับลายเซ็น/ตรายางที่สแกนมา)")) == QMessageBox.Yes
            pt.add_stamp_from_image(f, name or Path(f).stem, remove_white=white)
        except Exception as e:
            QMessageBox.warning(self, tr("เพิ่มรูป"), tr(f"เปิดรูปไม่ได้:\n{e}")); return
        self._reload()

    def _delete(self):
        it = self.lst.currentItem()
        if it and QMessageBox.question(self, tr("ลบ"), tr(f"ลบ '{Path(it.data(Qt.UserRole)).stem}' ออกจากคลัง?")) == QMessageBox.Yes:
            p = Path(it.data(Qt.UserRole)); p.unlink(missing_ok=True); pt.set_stamp_ink(p, None); self._reload()

    def _use(self):
        it = self.lst.currentItem()
        if it and it.data(Qt.UserRole + 1):
            self.chosen = Path(it.data(Qt.UserRole)); self.accept()


# ------------------------------------------------------------------ รหัสผ่าน
class SecurityDialog(QDialog):
    def __init__(self, parent, current: dict | None):
        super().__init__(parent)
        self.setWindowTitle(tr("รหัสผ่านและสิทธิ์"))
        v = QVBoxLayout(self)
        self.ck_open = QCheckBox(tr("ต้องใส่รหัสผ่านเพื่อเปิดไฟล์"))
        self.ed_open = QLineEdit(echoMode=QLineEdit.Password, placeholderText=tr("รหัสเปิดไฟล์"))
        self.ck_perm = QCheckBox(tr("จำกัดสิทธิ์ (ต้องใช้รหัสเจ้าของเพื่อปลดล็อก)"))
        self.ed_owner = QLineEdit(echoMode=QLineEdit.Password, placeholderText=tr("รหัสเจ้าของ (ห้ามซ้ำกับรหัสเปิดไฟล์)"))
        self.ck_print = QCheckBox(tr("อนุญาตให้พิมพ์")); self.ck_print.setChecked(True)
        self.ck_copy = QCheckBox(tr("อนุญาตให้คัดลอกข้อความ/รูป"))
        self.ck_edit = QCheckBox(tr("อนุญาตให้แก้ไขเอกสาร"))
        self.ck_annot = QCheckBox(tr("อนุญาตให้คอมเมนต์และกรอกฟอร์ม")); self.ck_annot.setChecked(True)
        self.ck_none = QCheckBox(tr("ไม่ใช้รหัสผ่าน (ลบการป้องกันออกตอนบันทึก)"))
        g = QGroupBox(tr("รหัสเปิดไฟล์")); gl = QVBoxLayout(g); gl.addWidget(self.ck_open); gl.addWidget(self.ed_open); v.addWidget(g)
        g = QGroupBox(tr("สิทธิ์การใช้งาน")); gl = QVBoxLayout(g)
        for w in (self.ck_perm, self.ed_owner, self.ck_print, self.ck_copy, self.ck_edit, self.ck_annot):
            gl.addWidget(w)
        v.addWidget(g)
        v.addWidget(self.ck_none)
        v.addWidget(QLabel(tr("ใช้การเข้ารหัส AES-256 • มีผลเมื่อกดบันทึก • ถ้าลืมรหัส จะเปิดไฟล์ไม่ได้อีก")))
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
                QMessageBox.warning(self, tr("รหัสผ่าน"), tr("รหัสเปิดไฟล์ต้องยาวอย่างน้อย 4 ตัว")); return
            if self.ck_perm.isChecked():
                if len(self.ed_owner.text()) < 4:
                    QMessageBox.warning(self, tr("รหัสผ่าน"), tr("รหัสเจ้าของต้องยาวอย่างน้อย 4 ตัว")); return
                if self.ck_open.isChecked() and self.ed_owner.text() == self.ed_open.text():
                    QMessageBox.warning(self, tr("รหัสผ่าน"), tr("รหัสเจ้าของต้องไม่ซ้ำกับรหัสเปิดไฟล์")); return
            if self.ck_open.isChecked():
                again, ok = QInputDialog.getText(self, tr("ยืนยัน"), tr("พิมพ์รหัสเปิดไฟล์อีกครั้ง:"), QLineEdit.Password)
                if not ok or again != self.ed_open.text():
                    QMessageBox.warning(self, tr("รหัสผ่าน"), tr("รหัสเปิดไฟล์ไม่ตรงกัน")); return
        super().accept()


# ------------------------------------------------------------------ ลายน้ำ
class WatermarkDialog(QDialog):
    def __init__(self, parent, page_count: int):
        super().__init__(parent)
        self.setWindowTitle(tr("ใส่ลายน้ำ"))
        f = QFormLayout(self)
        self.ed = QLineEdit(tr("สำเนา")); f.addRow(tr("ข้อความ:"), self.ed)
        f.addRow("", QLabel(tr("ขึ้นบรรทัดใหม่ด้วย \\n เช่น สำเนา\\nห้ามเผยแพร่")))
        self.sp_size = IntBox(); self.sp_size.setRange(10, 200); self.sp_size.setValue(72); f.addRow(tr("ขนาดตัวอักษร:"), self.sp_size)
        self.color = ColorButton((0.75, 0.0, 0.0)); f.addRow(tr("สี:"), self.color)
        self.sl = QSlider(Qt.Horizontal); self.sl.setRange(5, 100); self.sl.setValue(25)
        self.lb = QLabel("25%"); self.sl.valueChanged.connect(lambda v: self.lb.setText(f"{v}%"))
        h = QHBoxLayout(); h.addWidget(self.sl); h.addWidget(self.lb); f.addRow(tr("ความทึบ:"), h)
        self.cb_angle = QComboBox(); self.cb_angle.addItems(trs(["เฉียง 45°", "แนวนอน 0°", "เฉียง -45°", "แนวตั้ง 90°"]))
        f.addRow(tr("มุม:"), self.cb_angle)
        self.ck_bold = QCheckBox(tr("ตัวหนา")); self.ck_bold.setChecked(True); f.addRow("", self.ck_bold)
        self.cb_layer = QComboBox(); self.cb_layer.addItems(trs(["ทับบนเนื้อหา (เห็นแน่นอน แม้เป็นไฟล์สแกน)", "อยู่ใต้เนื้อหา"]))
        f.addRow(tr("ตำแหน่ง:"), self.cb_layer)
        self.rng = PageRangeBox(page_count); f.addRow(self.rng)
        ok = _buttons(self, "ใส่ลายน้ำ"); f.addRow(ok)

    def value(self) -> tuple[pt.Watermark, list[int]]:
        angle = {0: 45, 1: 0, 2: -45, 3: 90}[self.cb_angle.currentIndex()]
        wm = pt.Watermark(self.ed.text().replace("\\n", "\n"), self.sp_size.value(), self.color.color,
                          self.sl.value() / 100, angle, self.ck_bold.isChecked(), self.cb_layer.currentIndex() == 0)
        return wm, self.rng.pages()


# ------------------------------------------------------------------ หัว-ท้ายกระดาษ
class HeaderFooterDialog(QDialog):
    def __init__(self, parent, page_count: int, file_name: str):
        super().__init__(parent)
        self.setWindowTitle(tr("หัว-ท้ายกระดาษ / เลขหน้า / Bates"))
        self.file_name = file_name
        v = QVBoxLayout(self)
        g = QGroupBox(tr("ข้อความ (เว้นว่างได้)")); grid = QGridLayout(g); v.addWidget(g)
        for c, t in enumerate(("ซ้าย", "กลาง", "ขวา")):
            grid.addWidget(QLabel(tr(t)), 0, c + 1, alignment=Qt.AlignCenter)
        self.eds = {}
        for r, (row, label) in enumerate((("h", "หัวกระดาษ"), ("f", "ท้ายกระดาษ"))):
            grid.addWidget(QLabel(tr(label)), r + 1, 0)
            for c, col in enumerate("lcr"):
                ed = QLineEdit(); self.eds[row + col] = ed; grid.addWidget(ed, r + 1, c + 1)
        self.eds["fc"].setText(tr("หน้า {page} / {total}"))
        v.addWidget(QLabel(tr("รหัสพิเศษ: {page} เลขหน้า • {total} จำนวนหน้า • {date} วันที่ (พ.ศ.) • "
                           "{date_en} วันที่ (ค.ศ.) • {file} ชื่อไฟล์ • {bates} เลข Bates")))
        quick = QHBoxLayout(); v.addLayout(quick)
        for text, slot, val in (("เลขหน้า กลางล่าง", "fc", "หน้า {page} / {total}"),
                                ("Bates ขวาล่าง", "fr", "{bates}"), ("วันที่ ขวาบน", "hr", "{date}")):
            b = QPushButton("+ " + tr(text)); b.clicked.connect(lambda _=False, s=slot, x=tr(val): self.eds[s].setText(tr(x)))
            quick.addWidget(b)
        f = QFormLayout(); v.addLayout(f)
        self.sp_size = IntBox(); self.sp_size.setRange(6, 36); self.sp_size.setValue(10); f.addRow(tr("ขนาดตัวอักษร:"), self.sp_size)
        self.color = ColorButton((0, 0, 0)); f.addRow(tr("สี:"), self.color)
        self.sp_mx = NumBox(); self.sp_mx.setRange(0, 50); self.sp_mx.setValue(12.7); self.sp_mx.setSuffix(tr(" มม."))
        self.sp_my = NumBox(); self.sp_my.setRange(0, 50); self.sp_my.setValue(8.5); self.sp_my.setSuffix(tr(" มม."))
        f.addRow(tr("ระยะขอบซ้าย-ขวา:"), self.sp_mx); f.addRow(tr("ระยะขอบบน-ล่าง:"), self.sp_my)
        self.sp_start = IntBox(); self.sp_start.setRange(0, 99999); self.sp_start.setValue(1); f.addRow(tr("เลขหน้าเริ่มที่:"), self.sp_start)
        g = QGroupBox(tr("เลข Bates")); bf = QFormLayout(g); v.addWidget(g)
        self.ed_prefix = QLineEdit(placeholderText=tr("เช่น RCL-")); bf.addRow(tr("คำนำหน้า:"), self.ed_prefix)
        self.sp_bstart = IntBox(); self.sp_bstart.setRange(0, 99999999); self.sp_bstart.setValue(1); bf.addRow(tr("เริ่มที่:"), self.sp_bstart)
        self.sp_digits = IntBox(); self.sp_digits.setRange(1, 12); self.sp_digits.setValue(6); bf.addRow(tr("จำนวนหลัก:"), self.sp_digits)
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
            self.preview.setText(tr(f"[ผิดพลาด] {e}"))


# ------------------------------------------------------------------ ถามไฟล์/ตัวเลือก (ที่เดียวของโปรแกรม)
# ชื่อหน้าต่างและชนิดไฟล์แปลที่นี่ และชื่อไฟล์ที่ผู้ใช้เลือกถูกจำด้วย keep() เสมอ จึงไม่ถูกแปลเมื่อไปอยู่ในประโยค
def pick_files(parent, title: str, kinds: str = "PDF (*.pdf)") -> list[str]:
    fs, _ = QFileDialog.getOpenFileNames(parent, tr(title), "", tr(kinds)); keep(*fs)
    return list(fs)


def pick_file(parent, title: str, kinds: str = "PDF (*.pdf)") -> str:
    f, _ = QFileDialog.getOpenFileName(parent, tr(title), "", tr(kinds)); keep(f)
    return f


def pick_save(parent, title: str, default: str, kinds: str) -> str:
    """ไฟล์ที่ไม่ใช่ PDF (รูป ข้อความ). PDF ใช้ ask_pdf_name()."""
    f, _ = QFileDialog.getSaveFileName(parent, tr(title), default, tr(kinds)); keep(f)
    return f


def pick_folder(parent, title: str) -> str:
    d = QFileDialog.getExistingDirectory(parent, tr(title)); keep(d)
    return d


def pick_item(parent, title: str, label: str, items: list[str]) -> int | None:
    """เลือก 1 อย่างจากรายการ. คืนลำดับ (ไม่ใช่ข้อความ: ข้อความเปลี่ยนตามภาษา). None = ยกเลิก."""
    shown = trs(items); got, ok = QInputDialog.getItem(parent, tr(title), tr(label), shown, 0, False)
    return shown.index(got) if ok and got in shown else None


# ------------------------------------------------------------------ รูปภาพ -> PDF
def ask_pdf_name(parent, title: str, default: str) -> str:
    """ถามชื่อไฟล์ PDF ที่จะเขียน. '' = ยกเลิก. ชื่อที่มีจุด ("BL 01.26") หน้าต่างของ Windows อาจนับว่ามีนามสกุลแล้ว ไม่เติม .pdf ให้."""
    f, _ = QFileDialog.getSaveFileName(parent, tr(title), default, "PDF (*.pdf)")
    if f and not f.lower().endswith(".pdf"):
        f += ".pdf"                       # หน้าต่างถามเรื่องทับไฟล์จากชื่อที่ยังไม่มี .pdf: ต้องถามเอง
        if os.path.exists(f) and QMessageBox.question(parent, tr("บันทึกทับ"), tr(f"มีไฟล์ชื่อ {os.path.basename(f)} อยู่แล้ว — บันทึกทับไหม?"),
                                                      QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return ""
    keep(f)
    return f


def ask_password(parent, doc, name: str) -> str | None:
    """ถามรหัสผ่านของไฟล์จนกว่าจะถูก (ไม่เกิน 5 ครั้ง). คืนรหัส หรือ None = ยกเลิก/ผิดครบ. ใส่ผิดต้องบอกว่าผิด ไม่ใช่ปิดไปเงียบๆ."""
    note = ""
    for _ in range(5):
        pw, ok = QInputDialog.getText(parent, tr("รหัสผ่าน"), tr(f"{name}\n" + note + tr("ไฟล์นี้มีรหัสผ่าน:")), QLineEdit.Password)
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
        self.setWindowTitle(tr("สร้าง PDF จากรูปภาพ"))
        self.resize(520, 420)
        v = QVBoxLayout(self)
        v.addWidget(QLabel(tr("ลากเพื่อเรียงลำดับหน้า:")))
        self.lst = QListWidget(); self.lst.setDragDropMode(QListWidget.InternalMove)
        for f in files:
            it = QListWidgetItem(Path(f).name); it.setData(Qt.UserRole, f); self.lst.addItem(it)
        v.addWidget(self.lst, 1)
        h = QHBoxLayout(); v.addLayout(h)
        b = QPushButton(tr("+ เพิ่มรูป")); b.clicked.connect(self._add); h.addWidget(b)
        b = QPushButton(tr("ลบที่เลือก")); b.clicked.connect(lambda: [self.lst.takeItem(self.lst.row(i)) for i in self.lst.selectedItems()]); h.addWidget(b)
        h.addStretch(1)
        f = QFormLayout(); v.addLayout(f)
        self.cb = QComboBox(); self.cb.addItems(trs(["A4 (วางรูปพอดีกระดาษ)", "Letter", "ขนาดเท่ารูป"])); f.addRow(tr("ขนาดหน้า:"), self.cb)
        self.sp_m = NumBox(); self.sp_m.setRange(0, 30); self.sp_m.setValue(5); self.sp_m.setSuffix(tr(" มม.")); f.addRow(tr("ขอบ:"), self.sp_m)
        self.ck_ocr = QCheckBox(tr("ทำ OCR ภาษาไทยต่อเลย (ให้ค้นหาข้อความได้)")); f.addRow("", self.ck_ocr)
        v.addWidget(_buttons(self, "สร้าง PDF"))

    def _add(self):
        for f in pick_files(self, "เลือกรูป", IMAGE_FILTER):
            it = QListWidgetItem(Path(f).name); it.setData(Qt.UserRole, f); self.lst.addItem(it)

    def value(self):
        files = [self.lst.item(i).data(Qt.UserRole) for i in range(self.lst.count())]
        size = {0: "A4", 1: "Letter", 2: "image"}[self.cb.currentIndex()]
        return files, size, self.sp_m.value() * 72 / 25.4, self.ck_ocr.isChecked()


IMAGE_FILTER = "รูปภาพ (*.jpg *.jpeg *.png *.tif *.tiff *.bmp *.gif *.webp)"
