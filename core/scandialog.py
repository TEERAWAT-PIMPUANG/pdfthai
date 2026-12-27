"""หน้าตรวจทานก่อนแปลงตัวอักษรที่เป็นรูปเป็นข้อความ: ภาพต้นฉบับ | ข้อความที่อ่านได้ (แก้ได้) | สถานะ."""
from __future__ import annotations

import pymupdf
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QScrollArea, QVBoxLayout, QWidget)

from .i18n import tr, trs
from .scan2text import font_choices

LOW_CONF = 90


class ScanTextDialog(QDialog):
    def __init__(self, parent, items: list):
        """items = [ObjText]."""
        super().__init__(parent)
        self.setWindowTitle(tr("แปลงตัวอักษรในรูปเป็นข้อความ (OCR)"))
        self.resize(900, 600)
        self.items = items
        v = QVBoxLayout(self)
        info = QLabel(tr("ตรวจทานทุกบรรทัดเทียบกับภาพต้นฉบับทางซ้ายก่อนกดแปลง — OCR อาจอ่านวรรณยุกต์/ตัวเลขผิด\n"
                      "บรรทัดที่มี [ตรวจ] = โปรแกรมไม่มั่นใจ • ลบข้อความในช่องจนว่าง = ลบบรรทัดนั้นออกจากหน้า"))
        info.setWordWrap(True)
        v.addWidget(info)
        h = QHBoxLayout()
        h.addWidget(QLabel(tr("ฟอนต์:")))
        self.font_box = QComboBox()
        self.fonts = font_choices()
        for i, (name, _r, _b) in enumerate(self.fonts):
            self.font_box.addItem(tr("Sarabun (ในโปรแกรม)") if i == 0 else name)      # ตัวแรกเป็นคำของโปรแกรม ที่เหลือเป็นชื่อฟอนต์จริง
        h.addWidget(self.font_box, 1)
        h.addWidget(QLabel(tr("ตัวหนา:")))
        self.bold_box = QComboBox()
        self.bold_box.addItems(trs(["ตามต้นฉบับ (อัตโนมัติ)", "ตัวหนาทั้งหมด", "ตัวธรรมดาทั้งหมด"]))
        h.addWidget(self.bold_box)
        v.addLayout(h)
        grid_w = QWidget(); g = QGridLayout(grid_w); g.setColumnStretch(1, 1)
        for c, t in enumerate(("ภาพต้นฉบับ", "ข้อความที่อ่านได้ (แก้ได้)", "สถานะ")):
            lab = QLabel(tr(t)); lab.setStyleSheet("font-weight:bold;"); g.addWidget(lab, 0, c)
        self.edits = []
        row = 1
        for ot in items:
            crop = ot.crop
            for sg in ot.segments:
                x0, y0, x1, y1 = sg.band
                r = pymupdf.IRect(max(0, x0), max(0, y0), min(crop.width, x1), min(crop.height, y1))
                pm = None
                if not r.is_empty:
                    img = QImage(crop.samples, crop.width, crop.height, crop.stride,
                                 QImage.Format_RGB888).copy(r.x0, r.y0, r.width, r.height)
                    pm = QPixmap.fromImage(img)
                    if pm.height() > 44:
                        pm = pm.scaledToHeight(44, Qt.SmoothTransformation)
                    if pm.width() > 420:
                        pm = pm.scaledToWidth(420, Qt.SmoothTransformation)
                lab = QLabel(); lab.setObjectName("scanPic")
                if pm is not None:
                    lab.setPixmap(pm)
                g.addWidget(lab, row, 0)
                ed = QLineEdit(sg.text); ed.setMinimumWidth(260)
                f = ed.font(); f.setPointSize(f.pointSize() + 2); ed.setFont(f)
                g.addWidget(ed, row, 1)
                st = ("[ตรวจ] " if sg.conf < LOW_CONF else "") + ("ตัวหนา" if sg.bold else "ตัวธรรมดา")
                stl = QLabel(tr(st))
                if sg.conf < LOW_CONF:
                    stl.setStyleSheet("font-weight:bold;")
                g.addWidget(stl, row, 2)
                self.edits.append(ed)
                row += 1
        g.setRowStretch(row, 1)
        sc = QScrollArea(); sc.setWidget(grid_w); sc.setWidgetResizable(True)
        v.addWidget(sc, 1)
        bb = QDialogButtonBox()
        ok = bb.addButton(tr("แปลงเป็นข้อความ"), QDialogButtonBox.AcceptRole)
        bb.addButton(tr("ยกเลิก"), QDialogButtonBox.RejectRole)
        ok.setDefault(True)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def result_values(self):
        """คืน (ข้อความต่อ ObjText, (ฟอนต์ธรรมดา, ฟอนต์หนา), bold: None/True/False)."""
        texts, k = [], 0
        for ot in self.items:
            texts.append([e.text() for e in self.edits[k:k + len(ot.segments)]])
            k += len(ot.segments)
        _n, fr, fb = self.fonts[self.font_box.currentIndex()]
        bold = {0: None, 1: True, 2: False}[self.bold_box.currentIndex()]
        return texts, (fr, fb), bold
