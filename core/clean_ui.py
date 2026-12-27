"""หน้าต่าง 'ล้างข้อมูลแฝง': บอกว่าเจออะไร ให้เลือก แล้วบันทึกเป็นไฟล์ใหม่ (ไฟล์เดิมไม่ถูกแก้)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from . import clean as C
from .i18n import tr


def _short(s: str, n=60) -> str:
    return s if len(s) <= n else s[:n].rstrip() + "…"


def lines(found: C.Found, key: str) -> list[str]:
    """ตัวอย่างสิ่งที่พบ 1 หมวด."""
    out = []
    for a, b in found.detail.get(key, []):
        t = f"{tr(a)}: {b}" if key == "meta" and b else f"{a}: {b}" if a and b else tr(b) if key == "ocr" else a or b
        t = _short(t)
        if t and t not in out:
            out.append(t)
    return out[:4] + ([tr(f"และอีก {len(out) - 4} รายการ")] if len(out) > 4 else [])


class CleanDialog(QDialog):
    def __init__(self, parent, found: C.Found, name: str):
        super().__init__(parent)
        self.setWindowTitle(tr("ล้างข้อมูลแฝงก่อนส่ง")); self.resize(600, 600)
        self.found, self.boxes = found, {}
        v = QVBoxLayout(self); v.setContentsMargins(18, 16, 18, 14); v.setSpacing(10)
        n = len(found.count)
        t = QLabel(tr(f"[พบ {n} หมวด] ข้อมูลที่ผู้รับอาจเห็นได้ แม้ไม่ปรากฏบนหน้ากระดาษ") if n else tr("[ไม่พบข้อมูลแฝง] ส่งไฟล์นี้ได้เลย")); t.setObjectName("inspTitle"); t.setWordWrap(True)
        v.addWidget(t)
        s = QLabel(_short(name, 80)); s.setObjectName("sub"); v.addWidget(s)
        body = QWidget(); body.setObjectName("allBody"); bl = QVBoxLayout(body); bl.setContentsMargins(0, 0, 8, 0); bl.setSpacing(8)
        for page, text in found.covered[:5]:
            bl.addWidget(self._warn(tr(f"[เตือน] หน้า {page + 1} มีข้อความใต้กรอบทึบ ยังคัดลอกได้") + f": “{_short(text, 40)}”", "เครื่องมือนี้ไม่ลบให้ — ใช้ 'ปิดทับข้อมูล' ครอบตรงนั้นก่อน แล้วค่อยล้าง"))
        if len(found.covered) > 5:
            bl.addWidget(self._warn(tr(f"[เตือน] มีข้อความใต้กรอบทึบอีก {len(found.covered) - 5} หน้า"), ""))
        if found.layers:
            bl.addWidget(self._warn(tr("[เตือน] มีเลเยอร์ที่ปิดไว้ ผู้รับเปิดดูได้") + ": " + _short(", ".join(found.layers)), "เครื่องมือนี้ไม่ลบเลเยอร์"))
        if found.signed:
            bl.addWidget(self._warn(tr("[เตือน] ไฟล์นี้มีลายเซ็นดิจิทัล — ล้างแล้วลายเซ็นจะใช้ไม่ได้"), ""))
        for key, (title, on, note) in C.ITEMS.items():
            if key not in found.count:
                continue
            card = QFrame(); card.setObjectName("toolCard"); cl = QVBoxLayout(card); cl.setContentsMargins(12, 8, 12, 10); cl.setSpacing(3)
            cb = QCheckBox(f"{tr(title)} ({found.count[key]})"); cb.setChecked(on); f = cb.font(); f.setBold(True); cb.setFont(f)
            cb.toggled.connect(self._sync); cl.addWidget(cb); self.boxes[key] = cb
            for x in (tr(note), *["• " + y for y in lines(found, key)]):
                q = QLabel(x); q.setTextFormat(Qt.PlainText); q.setWordWrap(True); q.setContentsMargins(24, 0, 0, 0); cl.addWidget(q)
                if x == tr(note):
                    q.setObjectName("sub")
            bl.addWidget(card)
        rest = [tr(C.ITEMS[k][0]) for k in C.ITEMS if k not in found.count]
        if rest:
            q = QLabel(tr("ตรวจแล้วไม่พบ") + ": " + ", ".join(rest)); q.setObjectName("sub"); q.setWordWrap(True); bl.addWidget(q)
        bl.addStretch(1)
        sc = QScrollArea(); sc.setObjectName("allScroll"); sc.setWidget(body); sc.setWidgetResizable(True); sc.setFrameShape(QFrame.NoFrame)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); v.addWidget(sc, 1)
        q = QLabel(tr("บันทึกเป็นไฟล์ใหม่ ไฟล์เดิมไม่ถูกแก้")); q.setObjectName("sub"); v.addWidget(q)
        h = QHBoxLayout(); v.addLayout(h); h.addStretch(1)
        b = QPushButton(tr("ยกเลิก") if n else tr("ปิด")); b.clicked.connect(self.reject); h.addWidget(b)
        self.ok = QPushButton(tr("ล้างและบันทึกเป็น…")); self.ok.setObjectName("okBtn"); self.ok.setDefault(True); self.ok.clicked.connect(self.accept); h.addWidget(self.ok)
        self._sync()

    @staticmethod
    def _warn(text, note):
        f = QFrame(); f.setObjectName("card"); l = QVBoxLayout(f); l.setContentsMargins(12, 8, 12, 8); l.setSpacing(2)
        a = QLabel(tr(text)); a.setTextFormat(Qt.PlainText); a.setObjectName("inspTitle"); a.setWordWrap(True); l.addWidget(a)
        if note:
            b = QLabel(tr(note)); b.setObjectName("sub"); b.setWordWrap(True); l.addWidget(b)
        return f

    def keys(self) -> set:
        return {k for k, b in self.boxes.items() if b.isChecked()}

    def _sync(self):
        self.ok.setEnabled(bool(self.keys()))
