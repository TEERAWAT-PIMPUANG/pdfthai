"""หัวแถบหน้า (ซ้ายมือ): ชื่อ, ปุ่ม − + ย่อ/ขยายภาพหน้า, จำนวนหน้า. แถบแคบ: จำนวนหน้าซ่อนก่อน ปุ่มอยู่ครบเสมอ."""
from __future__ import annotations

from PySide6.QtCore import QSize, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QToolButton, QWidget

from .i18n import tr


class PageHead(QWidget):
    zoom = Signal(int)                 # -1 = ย่อ (แถวละหลายหน้าขึ้น), +1 = ขยาย
    NARROW = 130                       # เท่าความกว้างน้อยสุดของแถบหน้า: หัวแถบห้ามดันแถบให้กว้างขึ้น

    def __init__(self, title: str):
        super().__init__()
        self.setObjectName("dockHead")
        row = self.row = QHBoxLayout(self); row.setSpacing(4)
        self.name = QLabel(tr(title)); self.name.setObjectName("dockTitle")
        f = self.name.font(); f.setPointSizeF(f.pointSizeF() * 1.5); self.name.setFont(f)
        self.count = QLabel(""); self.count.setObjectName("sub")
        self.less, self.more = QToolButton(), QToolButton()
        for b, sign, name, tip, step in ((self.less, "−", "ย่อภาพหน้า", "ย่อภาพหน้า — เห็นหลายหน้าพร้อมกัน (Ctrl + หมุนล้อเมาส์ลง)", -1),
                                         (self.more, "+", "ขยายภาพหน้า", "ขยายภาพหน้า (Ctrl + หมุนล้อเมาส์ขึ้น)", 1)):
            b.setObjectName("pageZoom"); b.setText(sign); b.setAccessibleName(tr(name)); b.setToolTip(tr(tip)); b.setFixedSize(28, 26)
            b.clicked.connect(lambda _=False, s=step: self.zoom.emit(s))
        row.addWidget(self.name); row.addWidget(self.less); row.addWidget(self.more); row.addStretch(1); row.addWidget(self.count)
        self.set_open(False)

    def set_open(self, on: bool):
        """ไม่มีไฟล์เปิดอยู่: ไม่มีภาพหน้าให้ย่อ."""
        self.less.setVisible(on); self.more.setVisible(on); self._fit()

    def say(self, text: str):
        self.count.setText(text); self._fit()

    def _fit(self):
        body = self.name.sizeHint().width() + (0 if self.less.isHidden() else 2 * 28 + 2 * 4)
        side = 14 if body + 24 <= self.width() else max(2, (self.width() - body) // 2)      # แถบแคบสุด: ลดขอบ ไม่ตัดชื่อหรือปุ่ม
        self.row.setContentsMargins(side, 12, min(side, 10), 6)
        self.count.setVisible(bool(self.count.text()) and body + 24 + 12 + self.count.sizeHint().width() <= self.width())

    def resizeEvent(self, e):
        super().resizeEvent(e); self._fit()

    def minimumSizeHint(self):
        return QSize(self.NARROW, super().minimumSizeHint().height())
