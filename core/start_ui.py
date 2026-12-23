"""หน้าแรก (ไฟล์ล่าสุด) และหน้าต่างกู้คืนงานค้าง."""
from __future__ import annotations

import time

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFontMetrics, QPainter, QPixmap
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMenu, QPushButton, QSizePolicy, QToolButton, QVBoxLayout, QWidget, QWidgetAction

from . import chrome, recent
from .i18n import tr
from .paths import app_dir


class _Row(QToolButton):
    """1 ไฟล์: ชื่อ (หนา) + โฟลเดอร์ และเวลาที่เปิดชิดขวา."""

    def __init__(self, path: str, when: float):
        super().__init__()
        self.path = path
        self.setObjectName("flat"); self.setCursor(Qt.PointingHandCursor); self.setToolTip(path); self.setFixedHeight(46)
        self.setSizePolicy(self.sizePolicy().Policy.Expanding, self.sizePolicy().Policy.Fixed)
        h = QHBoxLayout(self); h.setContentsMargins(10, 4, 12, 4); h.setSpacing(10)
        ic = QLabel(); ic.setPixmap(chrome.icon("pages", 20).pixmap(QSize(20, 20))); h.addWidget(ic)
        t = QVBoxLayout(); t.setSpacing(0); h.addLayout(t, 1)
        self.name, self.dir = QLabel(), QLabel(); f = self.name.font(); f.setBold(True); self.name.setFont(f); self.dir.setObjectName("sub")
        for x in (self.name, self.dir):
            x.setTextFormat(Qt.PlainText); x.setMinimumWidth(10); t.addWidget(x)
        w = QLabel(tr(recent.ago(when))); w.setObjectName("sub"); h.addWidget(w)
        for x in (ic, self.name, self.dir, w):
            x.setAttribute(Qt.WA_TransparentForMouseEvents)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        w = self.width() - 200
        base = self.path.replace("\\", "/").rsplit("/", 1)[-1]
        self.name.setText(QFontMetrics(self.name.font()).elidedText(base, Qt.ElideMiddle, w))
        self.dir.setText(QFontMetrics(self.dir.font()).elidedText(recent.folder(self.path), Qt.ElideMiddle, w))


class _Logo(QWidget):
    """ไอคอนโปรแกรม: ย่อจากรูปใหญ่ให้พอดีจุดจริงของจอ (จอ 125% ไม่เบลอ)."""

    def __init__(self, size: int):
        super().__init__()
        self.setFixedSize(size, size); self.src = QPixmap(str(app_dir() / "assets" / "icon.png")); self.pix = None

    def paintEvent(self, _):
        if self.src.isNull():
            return
        r = self.devicePixelRatioF(); n = round(self.width() * r)
        if self.pix is None or self.pix.width() != n:
            self.pix = self.src.scaled(n, n, Qt.KeepAspectRatio, Qt.SmoothTransformation); self.pix.setDevicePixelRatio(r)
        QPainter(self).drawPixmap(0, 0, self.pix)


class RecentPanel(QFrame):
    """หน้าแรก (ยังไม่เปิดไฟล์): ซ้าย = ไอคอนโปรแกรมกับคำสั่งเริ่มงาน, ขวา = ไฟล์ล่าสุด."""
    opened = Signal(str)
    SHOW, WIDTH, LEFT = 8, 900, 244

    def __init__(self, version: str, actions):
        """actions = [(ข้อความปุ่ม, ฟังก์ชัน)] ปุ่มแรกเป็นปุ่มหลัก."""
        super().__init__()
        self.setObjectName("card"); self.setMinimumWidth(600); self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        h = QHBoxLayout(self); h.setContentsMargins(1, 1, 1, 1); h.setSpacing(0)
        left = QFrame(); left.setObjectName("brand"); left.setFixedWidth(self.LEFT); h.addWidget(left)
        b = QVBoxLayout(left); b.setContentsMargins(24, 28, 24, 20); b.setSpacing(8)
        self.logo = _Logo(88); b.addWidget(self.logo, 0, Qt.AlignHCenter); b.addSpacing(4)
        t = QLabel("PDFThai"); t.setObjectName("brandName"); b.addWidget(t, 0, Qt.AlignHCenter)
        t = QLabel(f"v{version}"); t.setObjectName("sub"); b.addWidget(t, 0, Qt.AlignHCenter); b.addSpacing(16)
        self.buttons = []
        for text, run in actions:
            x = QPushButton(tr(text)); x.setMinimumHeight(34); x.clicked.connect(lambda _=False, run=run: run()); b.addWidget(x)
            if not self.buttons:
                x.setObjectName("okBtn")
            self.buttons.append(x)
        b.addSpacing(16); b.addStretch(1)
        t = QLabel(tr("หรือลากไฟล์ PDF มาวางตรงไหนก็ได้")); t.setObjectName("sub"); t.setWordWrap(True); t.setAlignment(Qt.AlignCenter); b.addWidget(t)
        self.v = QVBoxLayout(); self.v.setContentsMargins(16, 14, 16, 14); self.v.setSpacing(2); h.addLayout(self.v, 1)
        head = QHBoxLayout(); head.setSpacing(8); head.setContentsMargins(0, 0, 0, 6); self.v.addLayout(head)
        t = QLabel(tr("ไฟล์ล่าสุด")); t.setObjectName("inspTitle"); t.setMinimumHeight(32); head.addWidget(t, 1)
        self.clear_btn = QPushButton(tr("ล้างรายการ")); self.clear_btn.setToolTip(tr("ลบแค่รายชื่อ ไม่ได้ลบไฟล์")); self.clear_btn.clicked.connect(lambda: (recent.clear(), self.refresh())); head.addWidget(self.clear_btn)
        self.none = QLabel(tr("ยังไม่มีไฟล์ที่เคยเปิด")); self.none.setObjectName("sub"); self.v.addWidget(self.none)
        self.rows: list[_Row] = []
        self.v.addStretch(1)
        self.refresh()

    def sizeHint(self):
        return QSize(self.WIDTH, super().sizeHint().height())

    def refresh(self):
        for r in self.rows:
            self.v.removeWidget(r); r.hide(); r.deleteLater()
        self.rows = []
        for path, when in recent.items()[:self.SHOW]:
            r = _Row(path, when); r.clicked.connect(lambda _=False, p=path: self.opened.emit(p))
            r.setContextMenuPolicy(Qt.CustomContextMenu); r.customContextMenuRequested.connect(lambda pos, r=r: self._menu(r, pos))
            self.v.insertWidget(self.v.count() - 1, r); self.rows.append(r)      # ก่อนช่องว่างท้ายสุด
        self.none.setVisible(not self.rows); self.clear_btn.setVisible(bool(self.rows))
        self.updateGeometry()

    def _menu(self, row, pos):
        m = chrome.once_menu(self); m.addAction(tr("เอาออกจากรายการ"), lambda: (recent.remove(row.path), self.refresh()))
        m.exec(row.mapToGlobal(pos))


def add_recent(menu: QMenu, open_file, rows, numbered: bool = True) -> None:
    """เพิ่มไฟล์ล่าสุดลงเมนู: ชื่อ + เวลาที่เปิดชิดขวา (ที่อยู่เต็มใน tooltip)."""
    fm = QFontMetrics(menu.font())
    for n, (path, when) in enumerate(rows, 1):
        base = fm.elidedText(path.replace("\\", "/").rsplit("/", 1)[-1], Qt.ElideMiddle, 380).replace("&", "&&")
        a = menu.addAction((f"&{n}. " if n < 10 else f"{n}. ") * numbered + ("      " if not numbered else "") + base + "\t" + tr(recent.ago(when)))
        a.setToolTip(path); a.triggered.connect(lambda _=False, p=path: open_file(p))
    menu.setToolTipsVisible(True)


def add_title(menu: QMenu, text: str) -> None:
    """หัวข้อกลุ่มในเมนู (กดไม่ได้)."""
    lab = QLabel(tr(text)); lab.setObjectName("grpTitle"); lab.setContentsMargins(14, 6, 14, 3)
    a = QWidgetAction(menu); a.setDefaultWidget(lab); a.setText(tr(text)); a.setEnabled(False); menu.addAction(a)


def fill_menu(menu: QMenu, open_file, cleared) -> None:
    """เติมเมนู 'ไฟล์ล่าสุด'."""
    menu.clear()
    rows = recent.items()
    add_recent(menu, open_file, rows)
    if not rows:
        menu.addAction(tr("ยังไม่มีไฟล์ที่เคยเปิด")).setEnabled(False)
    else:
        menu.addSeparator(); menu.addAction(tr("ล้างรายการ"), lambda: (recent.clear(), cleared()))


class RecoveryDialog(QDialog):
    """งานที่ยังไม่บันทึกจากครั้งก่อน. choice = "restore" | "delete" | "later"."""

    def __init__(self, parent, items):
        super().__init__(parent)
        self.items, self.choice = items, "later"
        self.setWindowTitle(tr("กู้คืนงานที่ยังไม่บันทึก")); self.resize(600, 340)
        v = QVBoxLayout(self); v.setContentsMargins(18, 16, 18, 14); v.setSpacing(10)
        t = QLabel(tr(f"[พบงานค้าง {len(items)} ไฟล์] ครั้งก่อนโปรแกรมปิดไปโดยยังไม่ได้บันทึก")); t.setObjectName("inspTitle"); t.setWordWrap(True); v.addWidget(t)
        self.list = QListWidget(); self.list.setWordWrap(True); self.list.setTextElideMode(Qt.ElideNone); self.list.setSpacing(2); v.addWidget(self.list, 1)
        self.list.setItemDelegate(chrome.Rows(self.list))
        for o in items:
            m = o.meta; n = m.get("pages")
            x = QListWidgetItem(o.name + "\n" + tr(f"สำรองล่าสุด {recent.ago(o.when)}") + (f"  •  {tr(f'{n} หน้า')}" if n else "") + (f"  •  {recent.folder(m['path'])}" if m.get("path") else ""))
            x.setFlags(x.flags() | Qt.ItemIsUserCheckable); x.setCheckState(Qt.Checked); self.list.addItem(x)
        self.list.itemChanged.connect(self._sync)
        q = QLabel(tr("กู้คืนแล้วไฟล์จะเปิดเป็นแท็บให้ตรวจก่อน ยังไม่ทับไฟล์เดิมจนกว่าจะกดบันทึก")); q.setObjectName("sub"); q.setWordWrap(True); v.addWidget(q)
        h = QHBoxLayout(); v.addLayout(h)
        self.del_btn = QPushButton(tr("ลบที่เลือกทิ้ง")); self.later_btn = QPushButton(tr("ไว้ทีหลัง")); self.ok_btn = QPushButton(tr("กู้คืนที่เลือก")); self.ok_btn.setObjectName("okBtn"); self.ok_btn.setDefault(True)
        h.addWidget(self.del_btn); h.addStretch(1); h.addWidget(self.later_btn); h.addWidget(self.ok_btn)
        for b, c in ((self.del_btn, "delete"), (self.later_btn, "later"), (self.ok_btn, "restore")):
            b.clicked.connect(lambda _=False, c=c: (setattr(self, "choice", c), self.accept()))

    def _sync(self, *_):
        on = bool(self.picked()); self.del_btn.setEnabled(on); self.ok_btn.setEnabled(on)

    def picked(self) -> list:
        return [o for i, o in enumerate(self.items) if self.list.item(i).checkState() == Qt.Checked]
