"""แผงขวา 'รูปภาพ' (โหมดแก้ไข เมื่อเลือกรูป): ตำแหน่ง/ขนาดเป็น มม., ความละเอียด, ชั้น, แทนที่/ลบ/แทรกรูป."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QPushButton, QSizePolicy, QVBoxLayout)

from .chrome import NumBox, WrapLabel
from .i18n import tr

MM = 25.4 / 72          # pt -> มม.
DPI_CHOICES = [(300, "300 dpi — พิมพ์คมชัด"), (200, "200 dpi — พิมพ์ทั่วไป"),
               (150, "150 dpi — ดูบนจอชัด ไฟล์เล็ก"), (96, "96 dpi — ไฟล์เล็กสุด")]


class _Placed(QFrame):
    """ส่วนที่แผงรูปภาพกับแผงพื้นที่ใช้ร่วมกัน: หัวแผง การ์ด และช่องตำแหน่ง/ขนาดเป็นมิลลิเมตร."""
    geometry_changed = Signal(float, float, float, float)   # x, y, w, h (pt)

    def _start(self, title: str) -> QVBoxLayout:
        self._keep, self._loading, self._ratio = True, False, 1.0
        self.setObjectName("inspector"); self.setAttribute(Qt.WA_StyledBackground, True)
        v = QVBoxLayout(self); v.setContentsMargins(16, 14, 16, 16); v.setSpacing(10)
        self.title = QLabel(tr(title)); f = self.title.font(); f.setPointSizeF(f.pointSizeF() * 1.5); self.title.setFont(f); v.addWidget(self.title)
        self.sub = QLabel(""); self.sub.setObjectName("sub"); self.sub.setWordWrap(True); v.addWidget(self.sub)
        return v

    @staticmethod
    def _card(*rows) -> QFrame:
        c = QFrame(); c.setObjectName("card")
        cl = QVBoxLayout(c); cl.setContentsMargins(12, 10, 12, 10); cl.setSpacing(8)
        for r in rows:
            (cl.addLayout if isinstance(r, (QGridLayout, QHBoxLayout)) else cl.addWidget)(r)
        return c

    def _place_card(self, keep: str) -> QFrame:
        def spin(prefix):
            s = NumBox(); s.setDecimals(1); s.setRange(-2000, 2000); s.setSingleStep(1)
            s.setPrefix(tr(prefix)); s.setKeyboardTracking(False)      # หน่วยอยู่ที่หัวการ์ด: ใส่ในช่องแล้วตัวท้ายถูกตัด
            s.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            s.valueChanged.connect(self._edited)
            return s
        self.sx, self.sy, self.sw, self.sh = spin("X "), spin("Y "), spin("กว้าง "), spin("สูง ")
        g = QGridLayout(); g.setSpacing(6)
        g.addWidget(self.sx, 0, 0); g.addWidget(self.sy, 0, 1); g.addWidget(self.sw, 1, 0); g.addWidget(self.sh, 1, 1)
        self.lock = QCheckBox(tr(keep)); self.lock.setChecked(True)
        pos_t = QLabel(tr("ตำแหน่ง/ขนาด เป็นมิลลิเมตร (วัดจากมุมซ้ายบนของหน้า)")); pos_t.setObjectName("sub"); pos_t.setWordWrap(True)
        return self._card(pos_t, g, self.lock)

    def _show_place(self, rect):
        self.sx.setValue(rect.x0 * MM); self.sy.setValue(rect.y0 * MM)
        self.sw.setValue(rect.width * MM); self.sh.setValue(rect.height * MM)
        self._ratio = rect.height / rect.width if rect.width else 1.0

    def _edited(self, *_):
        if self._loading:
            return
        s = self.sender()
        if self.lock.isChecked() and s in (self.sw, self.sh) and self._ratio:   # คงสัดส่วน: แก้ด้านหนึ่ง อีกด้านตาม
            self._loading = True
            if s is self.sw:
                self.sh.setValue(self.sw.value() * self._ratio)
            else:
                self.sw.setValue(self.sh.value() / self._ratio)
            self._loading = False
        self.geometry_changed.emit(self.sx.value() / MM, self.sy.value() / MM, self.sw.value() / MM, self.sh.value() / MM)


class ImagePanel(_Placed):
    resample = Signal(int)
    layer = Signal(bool)            # True = ไว้หน้าข้อความ
    replace_clicked = Signal()
    insert_clicked = Signal()
    delete_clicked = Signal()

    def __init__(self):
        super().__init__()
        v = self._start("รูปภาพ"); card = self._card
        v.addWidget(self._place_card("คงสัดส่วนรูป"))
        self.sw.setMinimum(1); self.sh.setMinimum(1)

        self.dpi_info = WrapLabel()
        self.dpi_box = QComboBox()
        for d, name in DPI_CHOICES:
            self.dpi_box.addItem(tr(name), d)
        self.dpi_box.setCurrentIndex(2)
        self.dpi_box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon); self.dpi_box.setMinimumContentsLength(8)
        self.b_dpi = QPushButton(tr("ลดความละเอียดเหลือเท่านี้"))
        self.b_dpi.clicked.connect(lambda: self.resample.emit(self.dpi_box.currentData()))
        v.addWidget(card(self.dpi_info, self.dpi_box, self.b_dpi))

        self.b_front, self.b_back = QPushButton(tr("ไว้หน้าข้อความ")), QPushButton(tr("ไว้หลังข้อความ"))
        self.b_front.clicked.connect(lambda: self.layer.emit(True))
        self.b_back.clicked.connect(lambda: self.layer.emit(False))
        h = QHBoxLayout(); h.setSpacing(6); h.addWidget(self.b_front); h.addWidget(self.b_back)
        self.b_replace, self.b_insert = QPushButton(tr("แทนที่รูป…")), QPushButton(tr("แทรกรูปใหม่…"))
        self.b_replace.clicked.connect(self.replace_clicked); self.b_insert.clicked.connect(self.insert_clicked)
        h2 = QHBoxLayout(); h2.setSpacing(6); h2.addWidget(self.b_replace); h2.addWidget(self.b_insert)
        v.addWidget(card(h, h2))

        self.status = QLabel(""); self.status.setWordWrap(True); self.status.setStyleSheet("font-weight:bold;")
        v.addWidget(self.status)
        hint = QLabel(tr("ลากรูป = ย้าย • ลากมุม = ย่อ-ขยาย (กด Shift = ไม่คงสัดส่วน) • ลูกศร = ขยับ 1 pt (Shift = 10 pt) • "
                      "Ctrl+C / Ctrl+V = คัดลอก/วางรูป • Delete = ลบ"))
        hint.setObjectName("sub"); hint.setWordWrap(True); v.addWidget(hint)
        v.addStretch(1)
        self.b_del = QPushButton(tr("ลบรูป")); self.b_del.clicked.connect(self.delete_clicked); v.addWidget(self.b_del)
        for w in (self.b_front, self.b_back, self.b_replace, self.b_insert):
            w.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed); w.setStyleSheet("padding:6px 3px;")   # ให้ "✓ …" เห็นครบในครึ่งแผง

    def set_image(self, page_no: int, rect, layer: str | None, px: tuple | None, dpi: float | None):
        self._loading = True
        self.sub.setText(tr(f"รูปที่เลือก หน้า {page_no + 1}"))
        self._show_place(rect)
        if px and dpi:
            self.dpi_info.setText(tr(f"ความละเอียดตอนนี้ ≈ {dpi:.0f} dpi ({px[0]}×{px[1]} พิกเซล)"))
        else:
            self.dpi_info.setText(tr("ความละเอียดตอนนี้: — (รูปนี้ประกอบจากหลายชิ้น)"))
        mark = lambda on, s: ("✓ " if on else "") + s   # ชั้นปัจจุบันมี ✓ (ไม่ใช้สีอย่างเดียว)
        self.b_front.setText(mark(layer in ("front", None), tr("ไว้หน้าข้อความ")))
        self.b_back.setText(mark(layer == "back", tr("ไว้หลังข้อความ")))
        self.status.setText(tr("[เลือกอยู่] พิมพ์ตัวเลขแล้วกด Enter = ย้าย/ปรับขนาดทันที"))
        self._loading = False


class AreaPanel(_Placed):
    """แผงขวาเมื่อเลือกพื้นที่ (ลากคลุม) กล่อง หรือเส้น ในโหมดแก้ไข."""
    width_changed = Signal(float)   # pt
    layer = Signal(bool)            # True = ไว้หน้าสุด
    inside_clicked = Signal()
    delete_clicked = Signal()

    def __init__(self):
        super().__init__()
        v = self._start("พื้นที่"); self._kind = ""
        self.what = WrapLabel(); self.what.setStyleSheet("font-weight:bold;")
        self.b_inside = QPushButton(tr("เลือกทุกอย่างในกล่องนี้")); self.b_inside.clicked.connect(self.inside_clicked)
        v.addWidget(self._card(self.what, self.b_inside))
        v.addWidget(self._place_card("คงสัดส่วน"))
        self.width_t = QLabel(tr("ความหนาเส้น (pt)")); self.width_t.setObjectName("sub")
        self.width = NumBox(); self.width.setDecimals(2); self.width.setRange(0.1, 30); self.width.setSingleStep(0.25); self.width.setKeyboardTracking(False)
        self.width.valueChanged.connect(lambda w: self._loading or self.width_changed.emit(w))
        self.width_card = self._card(self.width_t, self.width); v.addWidget(self.width_card)
        self.b_front, self.b_back = QPushButton(tr("ไว้หน้าสุด")), QPushButton(tr("ไว้หลังข้อความ"))
        self.b_front.clicked.connect(lambda: self.layer.emit(True)); self.b_back.clicked.connect(lambda: self.layer.emit(False))
        h = QHBoxLayout(); h.setSpacing(6); h.addWidget(self.b_front); h.addWidget(self.b_back); v.addWidget(self._card(h))
        self.hint = QLabel(""); self.hint.setObjectName("sub"); self.hint.setWordWrap(True); v.addWidget(self.hint)
        v.addStretch(1)
        self.b_del = QPushButton(""); self.b_del.clicked.connect(self.delete_clicked); v.addWidget(self.b_del)
        for w in (self.b_front, self.b_back):
            w.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed); w.setStyleSheet("padding:6px 3px;")

    def set_area(self, page_no: int, got, rect, name: str, text: str):
        """rect = กรอบที่ตาเห็น (หน้าที่หมุนไว้: หลังหมุน)."""
        self._loading = True
        whole, line = got.what == "area", got.what == "line"
        self.title.setText(tr(name)); self.sub.setText(tr(f"{name}ที่เลือก หน้า {page_no + 1}"))
        self.what.setText(tr(f"[เลือกอยู่] {text}"))
        self.b_inside.setVisible(got.what == "box")
        thin = line or min(rect.width, rect.height) < 1  # เส้น หรือพื้นที่ที่มีแต่เส้นเดียว: ปรับได้แต่ความยาว
        flat = rect.width >= rect.height
        self.sw.setMinimum(1 if not thin or flat else 0); self.sh.setMinimum(1 if not thin or not flat else 0)
        self.sw.setEnabled(not thin or flat); self.sh.setEnabled(not thin or not flat)
        self.lock.setVisible(not thin)
        if got.what != self._kind:                       # ผู้ใช้ติ๊กเองแล้ว อยู่ตามนั้นจนกว่าจะเลือกของชนิดอื่น
            self._kind = got.what; self.lock.setChecked(whole)
        self._show_place(rect)
        self.width_card.setVisible(got.width > 0); self.width.setValue(max(got.width, 0.1))
        mark = lambda on, s: ("✓ " if on else "") + s
        self.b_front.setText(mark(got.layer != "back", tr("ไว้หน้าสุด"))); self.b_back.setText(mark(got.layer == "back", tr("ไว้หลังข้อความ")))
        self.hint.setText(tr("ลากในกรอบ = ย้ายทั้งหมด • ลากมุม = ย่อ-ขยายทุกอย่างตามกัน (กด Shift = ไม่คงสัดส่วน) • ลูกศร = ขยับ 1 pt (Shift = 10 pt) • Ctrl+C = คัดลอกข้อความ • Delete = ลบ • Esc = เลิกเลือก"
                             if whole else "ลาก = ย้าย • ลากจุดที่ขอบ = ปรับขนาด (เส้นหนาเท่าเดิม) • ลูกศร = ขยับ 1 pt (Shift = 10 pt) • Delete = ลบ • Esc = เลิกเลือก • จะให้ข้อความในกล่องไปด้วย: กด 'เลือกทุกอย่างในกล่องนี้' หรือลากคลุมทั้งกล่อง"))
        self.b_del.setText(tr(f"ลบ{name}"))
        self._loading = False
