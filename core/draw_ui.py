"""แผงขวา 'วาด': สี ความหนา และขนาดของรูปวาดที่เลือก (หรือค่าของชิ้นต่อไปเมื่อยังไม่ได้เลือก)."""
from __future__ import annotations

from PySide6.QtCore import QSize, Signal
from PySide6.QtWidgets import QComboBox, QLabel, QPushButton

from . import chrome, draw
from .i18n import tr
from .image_ui import _Placed

SELECTED_HINT = ("ลากที่เส้น = ย้าย • ลากจุดที่ขอบ = ปรับขนาด (เส้นหนาเท่าเดิม) • กด Shift = สลับคงสัดส่วน/อิสระ • ลูกศร = ขยับ 1 pt (Shift = 10 pt) • Delete = ลบ • Esc = เลิกเลือก")
LINE_HINT = "ลาก = ย้าย • ลากจุดที่ปลาย = ย้ายปลายเส้น (Shift = ตรงหรือเอียง 45°) • ลูกศร = ขยับ 1 pt (Shift = 10 pt) • Delete = ลบ • Esc = เลิกเลือก"
TOOL_HINT = {"check": "คลิก = วางเครื่องหมาย • คลิกบนช่อง □ ○ ของแบบฟอร์ม = พอดีช่อง • ลาก = กำหนดขนาดเอง", "arrow": "ลากจากหางไปหัวลูกศร • คลิกรูปวาดที่มีอยู่ = เลือกเพื่อแก้",
             "rect": "ลากกรอบ • คลิกบนช่อง □ ○ ของแบบฟอร์ม = ล้อมช่องนั้น • คลิกรูปวาดที่มีอยู่ = เลือกเพื่อแก้", "pen": "ลากเพื่อวาดอิสระ • คลิกรูปวาดที่มีอยู่ = เลือกเพื่อแก้"}
TOOL_HINT.update(cross=TOOL_HINT["check"], line=TOOL_HINT["arrow"], ellipse=TOOL_HINT["rect"])


class DrawPanel(_Placed):
    color_changed = Signal(object)     # (r, g, b)
    width_changed = Signal(float)      # pt
    delete_clicked = Signal()

    def __init__(self, colors):
        super().__init__()
        v = self._start("วาด"); self._what, self._colors = "", list(colors)
        sub = lambda t: (q := QLabel(tr(t)), q.setObjectName("sub"))[0]
        self.color = QComboBox(); self.color.setIconSize(QSize(14, 14))
        for name, rgb in self._colors:
            self.color.addItem(chrome.swatch(rgb), tr(name), rgb)      # ชื่อสีกำกับทุกช่อง
        self.color.activated.connect(lambda _i: self._loading or self.color.currentData() is None or self.color_changed.emit(self.color.currentData()))
        self.width_t = sub("ความหนาเส้น (pt)")
        self.width = chrome.NumBox(); self.width.setDecimals(2); self.width.setRange(0.1, 30); self.width.setSingleStep(0.5); self.width.setKeyboardTracking(False)
        self.width.valueChanged.connect(lambda w: self._loading or self.width_changed.emit(w))
        v.addWidget(self._card(sub("สีเส้น"), self.color, self.width_t, self.width))
        self.place = self._place_card("คงสัดส่วน"); v.addWidget(self.place)
        self.status = chrome.WrapLabel(); self.status.setStyleSheet("font-weight:bold;"); v.addWidget(self.status)
        self.hint = QLabel(""); self.hint.setObjectName("sub"); self.hint.setWordWrap(True); v.addWidget(self.hint)
        v.addStretch(1)
        self.b_del = QPushButton(""); self.b_del.clicked.connect(self.delete_clicked); v.addWidget(self.b_del)

    def _show(self, rgb, width: float):
        k = next((i for i, (_n, c) in enumerate(self._colors) if rgb is not None and max(abs(a - b) for a, b in zip(c, rgb)) < 0.02), None)
        while self.color.count() > len(self._colors):
            self.color.removeItem(len(self._colors))
        if k is None:                                 # สีที่โปรแกรมอื่นตั้งไว้: บอกว่าเป็นสีเดิม ไม่เดาชื่อ
            self.color.addItem(chrome.swatch(rgb), tr("สีเดิมในไฟล์"), None); k = len(self._colors)
        self.color.setCurrentIndex(k); self.width.setValue(width)

    def set_next(self, what: str, rgb, width: float):
        """ยังไม่ได้เลือกชิ้นไหน: ค่าที่จะใช้วาดชิ้นต่อไป."""
        self._loading = True; self._what = ""
        self.title.setText(tr(draw.NAMES[what])); self.sub.setText(tr("ค่าสำหรับชิ้นต่อไป"))
        self._show(rgb, width)
        for w in (self.width_t, self.width):
            w.setVisible(True)
        self.place.setVisible(False); self.b_del.setVisible(False)
        self.status.setText(tr("[พร้อมวาด]")); self.hint.setText(tr(TOOL_HINT[what]))
        self._loading = False

    def set_drawn(self, page_no: int, look: draw.Look, rect):
        """rect = กรอบที่ตาเห็น (หน้าที่หมุนไว้: หลังหมุน)."""
        self._loading = True
        name = tr(draw.NAMES[look.what])
        self.title.setText(name); self.sub.setText(tr(f"ชิ้นที่เลือก หน้า {page_no + 1}"))
        self._show(look.color, look.width)
        for w in (self.width_t, self.width, self.place):
            w.setVisible(look.sized)
        self.b_del.setVisible(True); self.b_del.setText(tr("ลบชิ้นนี้"))
        wide, high = rect.width >= 0.5, rect.height >= 0.5          # เส้นที่นอน/ตั้งพอดี: ปรับได้แต่ความยาว
        self.sw.setMinimum(1 if wide else 0); self.sh.setMinimum(1 if high else 0)
        self.sw.setEnabled(wide); self.sh.setEnabled(high); self.lock.setVisible(wide and high)
        if look.what != self._what:                   # ผู้ใช้ติ๊กเองแล้ว อยู่ตามนั้นจนกว่าจะเลือกของชนิดอื่น
            self._what = look.what; self.lock.setChecked(look.what in draw.SHAPES or look.what == "pen")
        self._show_place(rect)
        self.status.setText(tr("[เลือกอยู่] เปลี่ยนค่าแล้วมีผลกับชิ้นนี้ทันที"))
        self.hint.setText(tr(LINE_HINT if look.ends else SELECTED_HINT if look.sized else "เส้นนี้ผูกกับข้อความ: เปลี่ยนสีหรือลบได้ แต่ย้ายไม่ได้ • Delete = ลบ • Esc = เลิกเลือก"))
        self._loading = False
