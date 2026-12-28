"""หน้า 'คีย์ลัดทั้งหมด' (F1): ทุกคีย์ในหน้าเดียว. คีย์ของคำสั่งอ่านจากคำสั่งจริง (QAction) จึงไม่มีวันเขียนไม่ตรงกับที่ใช้ได้;
เทสต์บังคับว่าคำสั่งที่มีคีย์ลัดต้องอยู่ในหน้านี้ทุกคำสั่ง. คีย์ที่ไม่มีคำสั่ง (ตอนพิมพ์ เมาส์) เขียนไว้ใน columns()."""
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QFontMetrics, QGuiApplication, QKeySequence
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from .i18n import tr

SHORT = {"Del": "Delete", "PgDown": "PgDn"}


def keys_of(a) -> tuple:
    """คีย์ลัดหลักของคำสั่ง แยกทีละปุ่ม: Ctrl+Shift+S -> ("Ctrl", "Shift", "S")."""
    return tuple(SHORT.get(k, k) for k in a.shortcut().toString(QKeySequence.PortableText).split("+"))


def columns(w) -> list:
    """[[(หมวด, [(ชื่อ, [คีย์ชุดที่ 1, ชุดที่ 2, ...])]), ...] ต่อคอลัมน์]."""
    m = w.mode_actions
    one = lambda a, name=None: (name or a.text(), [keys_of(a)])
    two = lambda name, a, b: (name, [keys_of(a), keys_of(b)])
    last = lambda name, a, b: (name, [keys_of(a), keys_of(b)[-1:]])                 # Ctrl = / - : ปุ่มนำหน้าเหมือนกัน เขียนครั้งเดียว
    return [
        [("ไฟล์", [one(a) for a in (w.a_open, w.a_recent, w.a_save, w.a_saveas, w.a_saveother, w.a_print, w.a_compare, w.a_txt, w.a_props, w.a_close, w.a_close_all, w.a_reopen, w.a_next_tab, w.a_prev_tab, w.a_exit)]),
         ("หน้าต่างเปรียบเทียบ", [("จุดต่างถัดไป / ก่อนหน้า", [("F8",), ("Shift", "F8")])])],
        [("เครื่องมือ (กดตัวเดียว)", [one(m["edittext"]), one(m["textbox"]), one(m["highlight"], "ไฮไลต์")]
          + [one(m[k]) for k in ("underline", "strike", "comment", "note")] + [one(w.a_stamp)]
          + [one(m[k]) for k in ("pen", "check", "cross", "line", "arrow", "rect", "ellipse", "select", "area")])],
        [("แก้ไขและค้นหา", [two("เลิกทำ / ทำซ้ำ", w.a_undo, w.a_redo), one(w.a_history), one(w.a_find), one(w.a_replace), two("จุดที่พบถัดไป / ก่อนหน้า", w.a_find_next, w.a_find_prev),
                          one(w.a_comments), one(w.a_ocr), one(w.a_ocr_all), one(w.a_paste), one(w.a_insert_img)]),
         ("ตอนพิมพ์ข้อความ", [("ตัวหนา / เอียง / ขีดเส้นใต้", [("Ctrl", "B"), ("I",), ("U",)]), ("ตัวอักษรใหญ่ขึ้น / เล็กลง", [("Ctrl", "]"), ("[",)]), ("เก็บข้อความที่พิมพ์", [("Ctrl", "Enter")]),
                            ("ช่องกรอกถัดไป / ก่อนหน้า", [("Tab",), ("Shift", "Tab")]), ("เครื่องหมายถูกในช่อง □ ○", [("Space",)])])],
        [("หน้าจอและหน้า", [one(w.a_all, "เครื่องมือทั้งหมด"), last("ซูมเข้า / ออก", w.a_zin, w.a_zout), ("ซูมด้วยเมาส์", [("Ctrl", "ล้อเมาส์")]),
                          ("กว้าง / ทั้งหน้า / 100%", [keys_of(w.a_fit), keys_of(w.a_fit_page)[-1:], keys_of(w.a_actual)[-1:]]),
                          two("หน้าก่อน / ถัดไป", w.a_prev, w.a_next), two("หน้าแรก / หน้าสุดท้าย", w.a_first, w.a_last), one(w.a_goto), last("หมุนขวา / ซ้าย", w.a_rot_r, w.a_rot_l), one(w.a_fold, "พับแผงขวา"), ("แสดง/ซ่อนแถบเมนู", [("Alt",)]),
                          one(w.a_keys, "หน้าคีย์ลัดนี้")]),
         ("บนหน้า", [("กลับเครื่องมือชี้", [("Esc",), keys_of(m["pointer"])]), ("ลบสิ่งที่เลือก", [("Delete",)]), ("ขยับ 1 pt (Shift = 10 pt)", [("↑ ↓ ← →",)]),
                   ("คัดลอก", [("Ctrl", "C")]), ("เลือกข้อความทั้งหน้า", [("Ctrl", "A")]), ("รูป: ไว้หน้า / หลังข้อความ", [("Ctrl", "]"), ("[",)])])],
    ]


class KeySheet(QFrame):
    """กรอบลอยแบบเดียวกับ 'เครื่องมือทั้งหมด' ดูอย่างเดียว. ปิด: F1 / Esc / คลิกที่อื่น."""
    ROW_H = 25

    def __init__(self, parent):
        super().__init__(parent, Qt.Popup)
        self.setObjectName("allTools"); self.setAttribute(Qt.WA_StyledBackground, True)
        self.rows, self.area = [], None                    # rows = [(ชื่อ, [คีย์])] ที่แสดงอยู่; area = พื้นที่จอ (เทสต์กำหนดเอง)
        v = QVBoxLayout(self); v.setContentsMargins(14, 12, 14, 14); v.setSpacing(10)
        head = QHBoxLayout(); head.setSpacing(12)
        t = QLabel(tr("คีย์ลัดทั้งหมด")); f = t.font(); f.setPointSizeF(f.pointSizeF() * 1.3); f.setBold(True); t.setFont(f); head.addWidget(t)
        h = QLabel(tr("F1 หรือ Esc = ปิด")); h.setObjectName("sub"); head.addWidget(h); head.addStretch(1); v.addLayout(head)
        self.body = QWidget(); self.body.setObjectName("allBody"); line = QHBoxLayout(self.body); line.setContentsMargins(0, 0, 0, 0); line.setSpacing(8)
        for col in columns(parent):
            card = QFrame(self.body); card.setObjectName("toolCard"); c = QVBoxLayout(card); c.setContentsMargins(12, 7, 10, 8); c.setSpacing(0)
            for n, (title, items) in enumerate(col):
                g = QLabel(tr(title)); g.setObjectName("grpTitle"); g.setFixedHeight(self.ROW_H + (10 if n else 0)); g.setContentsMargins(0, 10 if n else 0, 0, 0); c.addWidget(g)
                for name, keys in items:
                    c.addLayout(self._row(name, keys))
            c.addStretch(1); line.addWidget(card, 1)
        self.scroll = QScrollArea(); self.scroll.setObjectName("allScroll"); self.scroll.setWidget(self.body); self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame); v.addWidget(self.scroll, 1); self.head = head

    def _row(self, name, keys):
        name = tr(name).rstrip("…"); h = QHBoxLayout(); h.setSpacing(3); lab = QLabel(tr(name)); lab.setFixedHeight(self.ROW_H); h.addWidget(lab); h.addSpacing(14); h.addStretch(1)
        for i, combo in enumerate(keys):
            if i:
                s = QLabel("/"); s.setObjectName("sub"); h.addWidget(s)
            for k in combo:
                cap = QLabel(tr(k)); cap.setObjectName("keyCap"); cap.setAlignment(Qt.AlignCenter); f = cap.font(); f.setPointSizeF(max(7.0, f.pointSizeF() * 0.85)); cap.setFont(f)
                cap.setFixedSize(max(20, QFontMetrics(f).horizontalAdvance(cap.text()) + 14), 19); h.addWidget(cap)
        self.rows.append((name, ["+".join(tr(k) for k in c) for c in keys])); return h

    def popup(self, anchor):
        scr = self.area or anchor.screen().availableGeometry() if anchor is not None else QGuiApplication.primaryScreen().availableGeometry()
        self.ensurePolished(); self.body.ensurePolished()
        need = self.body.sizeHint(); m = self.layout().contentsMargins()
        w, h = need.width() + m.left() + m.right() + 2, need.height() + m.top() + m.bottom() + self.head.sizeHint().height() + self.layout().spacing() + 2
        room_w, room_h, bar = scr.width() - 20, scr.height() - 20, self.scroll.verticalScrollBar().sizeHint().width() + 2
        w, h = w + (bar if h > room_h else 0), h + (bar if w > room_w else 0)                 # จอเล็ก: เลื่อนดูได้ ไม่ล้นจอ
        self.resize(min(w, room_w), min(h, room_h))
        if anchor is not None:
            win = anchor.window(); c = win.mapToGlobal(QPoint(win.width() // 2, 0)).x(); y = anchor.mapToGlobal(QPoint(0, anchor.height() + 6)).y()
            self.move(max(scr.left() + 10, min(c - self.width() // 2, scr.right() - self.width() - 10)), max(scr.top() + 10, min(y, scr.bottom() - self.height() - 10)))
        self.show(); self.setFocus()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_F1, Qt.Key_Escape):
            self.close(); return
        super().keyPressEvent(e)
