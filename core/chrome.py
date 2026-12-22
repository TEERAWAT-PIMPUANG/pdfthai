"""หน้าตาแบบ D (iOS minimal): ธีมสว่าง/มืด, ไอคอนเส้น, หน้าต่าง "เครื่องมือทั้งหมด", แผงแก้ข้อความด้านขวา.

หลักการ: สถานะไม่บอกด้วยสีอย่างเดียว — ปุ่มที่เลือกอยู่ = พื้นทึบ + ตัวหนา + มีชื่อกำกับเสมอ.
"""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QIcon, QKeySequence, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QAbstractButton, QComboBox, QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QScrollArea, QSizePolicy,
                               QToolButton, QVBoxLayout, QWidget)

from .i18n import _load, _settings_path, tr

# ---------------------------------------------------------------- ธีม
THEMES = {
    "light": dict(bg="#f2f2f7", bar="#ffffff", line="#d8d8dd", ink="#1c1c1e", sub="#6c6c70", seg="#e3e3e8",
                  segon="#ffffff", chip="#f2f2f7", hover="#e5e5ea", stage="#e9e9ee", accent="#0066d6",
                  soft="#dbe8fb", field="#ffffff", dis="#aeaeb2", tint="#0066d6", card="#ffffff"),
    "dark": dict(bg="#000000", bar="#1c1c1e", line="#38383a", ink="#f2f2f7", sub="#98989f", seg="#2c2c2e",
                 segon="#636366", chip="#2c2c2e", hover="#3a3a3c", stage="#111113", accent="#0066d6",
                 soft="#16314f", field="#2c2c2e", dis="#636366", tint="#6cb0ff", card="#2c2c2e"),
}


def get_theme() -> str:
    t = _load().get("theme", "light")
    return t if t in THEMES else "light"


def set_theme(theme: str) -> None:
    import json
    d = _load(); d["theme"] = theme
    p = _settings_path(); p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")


THEME = get_theme()
P = THEMES[THEME]


def apply_palette(app) -> None:
    """สีพื้นฐานของ Qt (กล่องโต้ตอบ ช่องกรอก รายการ) ให้เข้ากับธีม."""
    pal = QPalette()
    c = lambda k: QColor(P[k])
    pal.setColor(QPalette.Window, c("bar")); pal.setColor(QPalette.WindowText, c("ink"))
    pal.setColor(QPalette.Base, c("field")); pal.setColor(QPalette.AlternateBase, c("chip"))
    pal.setColor(QPalette.Text, c("ink")); pal.setColor(QPalette.Button, c("chip"))
    pal.setColor(QPalette.ButtonText, c("ink")); pal.setColor(QPalette.ToolTipBase, c("bar"))
    pal.setColor(QPalette.ToolTipText, c("ink")); pal.setColor(QPalette.PlaceholderText, c("sub"))
    pal.setColor(QPalette.Highlight, c("accent")); pal.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    pal.setColor(QPalette.Link, c("tint"))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, c("dis"))
    app.setPalette(pal)


def _arrow_files() -> dict:
    """ลูกศรขึ้น/ลง (SVG) สำหรับช่องตัวเลข/ช่องเลือก — QSS ต้องใช้ไฟล์ภาพ จึงเขียนลงโฟลเดอร์ชั่วคราว
    (สไตล์ของเราใส่กรอบให้ช่อง ทำให้ Qt ไม่วาดลูกศรเดิมให้ = มองไม่เห็น)."""
    import tempfile
    from pathlib import Path
    d = Path(tempfile.gettempdir()) / "pdfthai_ui"
    d.mkdir(parents=True, exist_ok=True)
    out = {}
    for name, pts in (("up", "2,8 6,4 10,8"), ("down", "2,4 6,8 10,4")):
        for state, col in (("", P["ink"]), ("_dis", P["dis"])):
            f = d / f"{name}{state}_{col.lstrip('#')}.svg"
            if not f.exists():
                f.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">'
                             f'<polyline points="{pts}" fill="none" stroke="{col}" stroke-width="1.8" '
                             f'stroke-linecap="round" stroke-linejoin="round"/></svg>', encoding="utf-8")
            out[name + state] = f.as_posix()
    return out


def qss() -> str:
    a = _arrow_files()
    return _QSS % P + """
QSpinBox, QDoubleSpinBox { padding-right:24px; }
QSpinBox::up-button, QDoubleSpinBox::up-button { subcontrol-origin:border; subcontrol-position:top right; width:22px;
    border-left:1px solid %(line)s; border-bottom:1px solid %(line)s; border-top-right-radius:8px; background:%(chip)s; }
QSpinBox::down-button, QDoubleSpinBox::down-button { subcontrol-origin:border; subcontrol-position:bottom right; width:22px;
    border-left:1px solid %(line)s; border-bottom-right-radius:8px; background:%(chip)s; }
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover, QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover { background:%(hover)s; }
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow { image:url(%(up)s); width:11px; height:11px; }
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow { image:url(%(down)s); width:11px; height:11px; }
QSpinBox::up-arrow:disabled, QDoubleSpinBox::up-arrow:disabled, QSpinBox::up-arrow:off, QDoubleSpinBox::up-arrow:off { image:url(%(up_dis)s); }
QSpinBox::down-arrow:disabled, QDoubleSpinBox::down-arrow:disabled, QSpinBox::down-arrow:off, QDoubleSpinBox::down-arrow:off { image:url(%(down_dis)s); }
QComboBox { padding-right:26px; }
QComboBox::drop-down { subcontrol-origin:padding; subcontrol-position:center right; width:24px; border:none; background:transparent; }
QComboBox::down-arrow { image:url(%(down)s); width:11px; height:11px; }
QComboBox::down-arrow:disabled { image:url(%(down_dis)s); }
QFrame#busyCard { background:%(bar)s; border:1px solid %(line)s; border-radius:14px; }
QWidget#busyShade { background:rgba(0,0,0,70); }
QLabel#busyPct { font-size:22px; font-weight:bold; color:%(ink)s; }
QLabel#busyTitle { font-weight:bold; color:%(ink)s; }
QProgressBar#busyBar { border:none; background:%(hover)s; border-radius:3px; }
QProgressBar#busyBar::chunk { background:%(accent)s; border-radius:3px; }
""" % dict(P, **a)


_QSS = """
QMainWindow { background:%(bg)s; }
QToolBar#titletb { background:%(bar)s; border:none; padding:6px 12px; spacing:8px; }
QToolBar#tooltb { background:%(bar)s; border:none; border-bottom:1px solid %(line)s; padding:3px 10px; spacing:4px; }
QToolBar#tabtb { background:%(bg)s; border:none; padding:2px; spacing:6px; }
QTabBar#docTabs { background:transparent; }
QTabBar#docTabs::tab { width:200px; background:%(chip)s; border:1px solid %(line)s; border-bottom:none; padding:3px 6px 3px 12px;
    margin:0px 1px 0px 0px; border-top-left-radius:8px; border-top-right-radius:8px; color:%(sub)s; }
QTabBar#docTabs::tab:selected { background:%(bar)s; color:%(ink)s; font-weight:bold; border:1px solid %(line)s; border-bottom:none;
    border-top:3px solid %(accent)s; padding:1px 6px 3px 12px; }
QTabBar#docTabs::tab:hover:!selected { background:%(hover)s; color:%(ink)s; }
QTabBar#docTabs::scroller { width:64px; }
QTabBar#docTabs QToolButton { background:%(bar)s; border:1px solid %(line)s; border-radius:6px; margin:1px; min-width:28px; }
QTabBar#docTabs QToolButton:hover { background:%(hover)s; }
QToolButton#filesBtn { border:1px solid %(line)s; border-radius:7px; padding:1px 10px; background:%(bar)s; color:%(ink)s; }
QToolButton#filesBtn:hover { background:%(hover)s; }
QFrame#toolGroup { background:%(chip)s; border-radius:12px; }
QFrame#toolGroup QToolButton { border:none; border-radius:9px; padding:1px 3px; min-width:56px; color:%(ink)s; background:transparent; }
QFrame#toolGroup QToolButton:hover { background:%(hover)s; }
QFrame#toolGroup QToolButton:checked { background:%(accent)s; color:#ffffff; font-weight:bold; }
QFrame#toolGroup QToolButton:disabled { color:%(dis)s; background:transparent; font-weight:normal; }
QFrame#toolGroup QToolButton[popupMode="1"] { padding-right:14px; }
QFrame#toolGroup QToolButton::menu-button { border:none; width:14px; }
QFrame#toolSep { background:%(line)s; }
QToolButton#flat { border:none; border-radius:8px; padding:4px 6px; color:%(ink)s; background:transparent; }
QToolButton#flat:hover { background:%(hover)s; }
QToolButton#flat:disabled { color:%(dis)s; }
QPushButton#pill { background:%(accent)s; color:#ffffff; border:none; border-radius:14px; padding:5px 18px; font-weight:bold; }
QPushButton#pill:disabled { background:%(hover)s; color:%(dis)s; }
QLabel#docTitle { font-weight:bold; color:%(ink)s; }
QLabel#docSub, QLabel#sub { color:%(sub)s; }
QTabBar#segTabs { background:%(seg)s; border-radius:10px; }
QTabBar#segTabs::tab { background:transparent; border:none; padding:5px 12px; margin:3px 1px; border-radius:8px; color:%(ink)s; }
QTabBar#segTabs::tab:selected { background:%(segon)s; font-weight:bold; }
QTabBar#segTabs::tab:hover:!selected { background:%(hover)s; }
QFrame#pill2 { background:%(chip)s; border-radius:12px; }
QFrame#pill2 QToolButton { border:none; border-radius:10px; min-width:24px; min-height:22px; color:%(tint)s; font-size:15px; }
QFrame#pill2 QToolButton:hover { background:%(hover)s; }
QFrame#pill2 QComboBox { border:none; background:transparent; min-width:96px; }
QLineEdit#searchField { background:%(seg)s; border:none; border-radius:9px; padding:5px 8px; color:%(ink)s; }
QLineEdit#searchField:focus { border:2px solid %(accent)s; }
QTabWidget::pane { border:none; }
QDockWidget { color:%(ink)s; }
QDockWidget::title { background:%(bar)s; padding:6px 8px; }
QWidget#dockHead { background:%(bg)s; }
QLabel#dockTitle { font-weight:bold; color:%(ink)s; }
QListWidget#thumbs { background:%(bg)s; border:none; color:%(sub)s; }
QListWidget#thumbs::item { border:3px solid transparent; border-radius:10px; padding:4px; }
QListWidget#thumbs::item:selected { background:transparent; border:3px solid %(accent)s; color:%(ink)s; font-weight:bold; }
QStatusBar { background:%(bar)s; border-top:1px solid %(line)s; color:%(sub)s; }
QStatusBar QLabel { color:%(ink)s; }
QListWidget { background:%(field)s; border:1px solid %(line)s; border-radius:8px; color:%(ink)s; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox { border:1px solid %(line)s; border-radius:8px; padding:4px 8px; background:%(field)s; color:%(ink)s; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus { border:2px solid %(accent)s; }
QPushButton { background:%(chip)s; color:%(ink)s; border:1px solid %(line)s; border-radius:9px; padding:6px 14px; }
QPushButton:hover { background:%(hover)s; }
QPushButton:disabled { color:%(dis)s; }
QPushButton#okBtn { background:%(accent)s; color:#ffffff; border:none; font-weight:bold; }
QPushButton#okBtn:disabled { background:%(hover)s; color:%(dis)s; }
QFrame#card { background:%(card)s; border:1px solid %(line)s; border-radius:12px; }
QWidget#inspector { background:%(bar)s; }
QScrollArea#inspScroll, QWidget#inspSlot { background:%(bar)s; border:none; }
QWidget#inspHost { background:%(bar)s; border-left:1px solid %(line)s; }
QToolButton#foldBtn { border:1px solid %(line)s; border-radius:7px; padding:2px 8px; background:%(bar)s; color:%(ink)s; }
QToolButton#foldBtn:hover { background:%(hover)s; }
QLabel#inspTitle { font-weight:bold; color:%(ink)s; }
QMenu { background:%(bar)s; color:%(ink)s; border:1px solid %(line)s; padding:4px; }
QMenu::item { padding:6px 26px 6px 22px; border:1px solid transparent; border-radius:6px; color:%(ink)s; background:transparent; }
QMenu::item:selected { background:%(soft)s; border:1px solid %(accent)s; }
QMenu::item:disabled { color:%(dis)s; }
QMenu::separator { height:1px; background:%(line)s; margin:4px 8px; }
QMenuBar { background:%(bar)s; color:%(ink)s; }
QFrame#allTools { background:%(bar)s; border:1px solid %(line)s; border-radius:16px; }
QFrame#allTools QToolButton { background:transparent; border:1px solid transparent; border-radius:7px; padding:3px 8px; color:%(ink)s; text-align:left; }
QFrame#toolCard { background:%(chip)s; border-radius:12px; }
QFrame#allTools QToolButton:hover { background:%(hover)s; border-color:%(accent)s; }
QFrame#allTools QToolButton:disabled { color:%(dis)s; background:transparent; font-weight:normal; }
QFrame#allTools QToolButton:checked { background:%(accent)s; color:#ffffff; font-weight:bold; }
QLabel#grpTitle { color:%(sub)s; font-weight:bold; }
QScrollArea#allScroll, QWidget#allBody { background:transparent; border:none; }
"""


# ---------------------------------------------------------------- ไอคอนเส้น
ICONS = {
    "pointer": "M5 3l14 8-6 2-2 6z", "area": "M4 4h4M12 4h4M20 4v4M20 12v4M20 20h-4M12 20H8M4 20v-4M4 12V8",
    "select": "M9 4h6M12 4v16M9 20h6", "edittext": "M4 20h4L20 8l-4-4L4 16z", "textbox": "M5 5h14M12 5v14",
    "highlight": "M4 20h16M7 16l9-9 3 3-9 9H7z", "comment": "M4 5h16v11H9l-5 4z", "draw": "M4 20c4-1 6-4 8-8s4-6 8-8",
    "sign": "M3 17c3-6 5-6 6-2s3 4 5-2 3 0 7 0M3 21h18", "pages": "M7 3h7l5 5v13H7zM14 3v5h5",
    "ocr": "M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4M8 12h8", "more": "M4 6h16M4 12h16M4 18h16",
    "undo": "M9 14L4 9l5-5M4 9h10a6 6 0 010 12h-3", "redo": "M15 14l5-5-5-5M20 9H10a6 6 0 000 12h3",
    "search": "M11 4a7 7 0 100 14 7 7 0 000-14zM20 20l-4-4", "print": "M6 9V3h12v6M6 18H4v-7h16v7h-2M8 14h8v7H8z",
    "side": "M4 5h16v14H4zM9 5v14", "open": "M3 7h6l2 2h10v10H3z",
}


def _render(path: str, color: str, size: int) -> QPixmap:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
           f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="{path}"/></svg>')
    dpr = 2
    pm = QPixmap(size * dpr, size * dpr); pm.fill(Qt.transparent)
    p = QPainter(pm)
    QSvgRenderer(QByteArray(svg.encode())).render(p, QRectF(0, 0, size * dpr, size * dpr))
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def icon(name: str, size: int = 22, tint: bool = False) -> QIcon:
    """ไอคอนเส้น: ปกติ = สีตัวอักษร (หรือสีเน้นถ้า tint), เลือกอยู่ = ขาว (บนพื้นทึบ), ใช้ไม่ได้ = เทา."""
    d = ICONS[name]
    ic = QIcon()
    base = _render(d, P["tint"] if tint else P["ink"], size)
    white = _render(d, "#ffffff", size)
    dis = _render(d, P["dis"], size)
    for mode in (QIcon.Normal, QIcon.Active):
        ic.addPixmap(base, mode, QIcon.Off); ic.addPixmap(white, mode, QIcon.On)
    ic.addPixmap(dis, QIcon.Disabled, QIcon.Off); ic.addPixmap(dis, QIcon.Disabled, QIcon.On)
    return ic


# ---------------------------------------------------------------- หน้าต่าง "เครื่องมือทั้งหมด"
class AllTools(QFrame):
    """ทุกคำสั่งของโปรแกรม (Ctrl+K): หมวดเป็นการ์ด เรียงเป็นคอลัมน์สูงพอๆ กัน, ทุกปุ่มกว้างเท่ากัน
    ไอคอน + ชื่อชิดซ้าย + คีย์ลัดชิดขวา. พิมพ์ค้นหาได้ Enter = ทำคำสั่งแรก. คลิก = ใช้คำสั่งแล้วปิด."""
    ROW_H = 30
    COL_W = 250

    def __init__(self, parent, groups: list[tuple[str, list]]):
        super().__init__(parent, Qt.Popup)
        self.setObjectName("allTools")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.groups = groups
        v = QVBoxLayout(self); v.setContentsMargins(18, 16, 18, 14); v.setSpacing(12)
        head = QHBoxLayout()
        t = QLabel("เครื่องมือทั้งหมด"); f = t.font(); f.setPointSizeF(f.pointSizeF() * 1.45); f.setBold(True); t.setFont(f)
        head.addWidget(t, 1)
        self.find = QLineEdit(); self.find.setObjectName("searchField"); self.find.setFixedWidth(260)
        self.find.setPlaceholderText("ค้นหาเครื่องมือ… (Ctrl+K)"); self.find.setClearButtonEnabled(True)
        self.find.textChanged.connect(self._filter)
        self.find.returnPressed.connect(self._run_first)
        head.addWidget(self.find)
        v.addLayout(head)
        self.body = QWidget(); self.body.setObjectName("allBody")
        self.cols = QHBoxLayout(self.body); self.cols.setContentsMargins(0, 0, 0, 0); self.cols.setSpacing(14)
        self.sections, self.chips = [], []
        for title, acts in groups:
            card = QFrame(); card.setObjectName("toolCard")
            bl = QVBoxLayout(card); bl.setContentsMargins(10, 8, 10, 10); bl.setSpacing(2)
            lab = QLabel(title); lab.setObjectName("grpTitle"); bl.addWidget(lab)
            items = []
            for a in acts:
                b = _ToolItem(a, self.ROW_H)
                b.clicked.connect(lambda _=False, a=a: (self.close(), a.trigger()))
                bl.addWidget(b)
                items.append((b, a)); self.chips.append((b, a))
            self.sections.append((card, items))
        sc = QScrollArea(); sc.setObjectName("allScroll"); sc.setWidget(self.body); sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame); sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        v.addWidget(sc, 1)
        foot = QLabel("กด Alt เพื่อแสดงแถบเมนูแบบเดิม • Esc = ปิด"); foot.setObjectName("sub")
        v.addWidget(foot)
        self._ncols = 0
        self._tall, self._tall_cards = 6.0, 1

    def _arrange(self, ncols: int):
        """แจกหมวดลงคอลัมน์ตามลำดับ ให้แต่ละคอลัมน์สูงใกล้กันที่สุด (ไม่มีคอลัมน์ยาวโด่งอยู่คอลัมน์เดียว)."""
        while self.cols.count():
            it = self.cols.takeAt(0)
            if it.layout():
                while it.layout().count():
                    it.layout().takeAt(0)
                it.layout().deleteLater()
        vis = [(c, sum(1 for b, _ in items if not b.isHidden())) for c, items in self.sections]
        vis = [(c, n) for c, n in vis if n]
        hs = [n + 1.6 for _, n in vis]                 # ความสูงโดยประมาณ (หน่วย = แถว)
        target = sum(hs) / max(ncols, 1)
        cols, cur, acc = [], [], 0.0
        for (c, _n), h in zip(vis, hs):                # ตัดคอลัมน์ตามลำดับหมวด เมื่อเกินค่าเฉลี่ย
            if cur and acc + h / 2 > target and len(cols) < ncols - 1:
                cols.append(cur); cur, acc = [], 0.0
            cur.append(c); acc += h
        if cur:
            cols.append(cur)
        hmap = dict(zip([c for c, _ in vis], hs))
        self._tall = max([sum(hmap[c] for c in col) for col in cols] + [6.0])   # คอลัมน์สูงสุด (แถว)
        self._tall_cards = max([len(col) for col in cols] + [1])
        for col in cols:
            lay = QVBoxLayout(); lay.setSpacing(12)
            for c in col:
                lay.addWidget(c)
            lay.addStretch(1)
            self.cols.addLayout(lay, 1)
        for i in range(len(cols), ncols):            # คอลัมน์ว่าง: คงความกว้างเท่ากัน
            lay = QVBoxLayout(); lay.addStretch(1); self.cols.addLayout(lay, 1)
        for c, items in self.sections:
            c.setVisible(any(not b.isHidden() for b, _ in items))

    def _filter(self, text: str):
        q = text.strip().lower()
        for card, items in self.sections:
            for b, a in items:
                hit = not q or q in b.label.lower() or q in a.text().lower() or q in a.toolTip().lower()
                b.setVisible(hit)
        self._arrange(self._ncols or 3)

    def _run_first(self):
        for b, a in self.chips:
            if b.isVisible() and b.isEnabled():
                b.click(); return

    def popup(self, anchor: QWidget | None = None):
        for b, a in self.chips:
            b.sync()
        scrn = (anchor.screen() if anchor is not None else None) or QGuiApplication.primaryScreen()
        scr = scrn.availableGeometry()
        self._ncols = max(2, min(4, (scr.width() - 80) // (self.COL_W + 14)))
        # คอลัมน์กว้างพอสำหรับชื่อ + คีย์ลัดที่ยาวที่สุด (ภาษาอังกฤษยาวกว่าไทย) เท่าที่จอมี
        need = max([b.need_width() for b, _ in self.chips] + [0]) + 20
        col = max(self.COL_W, min(need, (scr.width() - 20 - 36) // self._ncols - 14))
        w = self._ncols * (col + 14) + 36
        self.find.clear(); self._filter("")
        # สูงพอดีคอลัมน์ที่ยาวที่สุด (ไม่ต้องเลื่อน) ถ้าจอพอ
        h = min(int(self._tall * (self.ROW_H + 2) + 120), scr.height() - 60)
        self.resize(w, h)
        if anchor is not None:
            g = anchor.mapToGlobal(QPoint(anchor.width(), anchor.height() + 6))
            x = max(scr.left() + 10, min(g.x() - w, scr.right() - w - 10))
            y = max(scr.top() + 10, min(g.y(), scr.bottom() - h - 10))
            self.move(x, y)
        self.show(); self.find.setFocus()


class _ToolItem(QToolButton):
    """แถวคำสั่งใน 'เครื่องมือทั้งหมด': กว้างเต็มการ์ด, ไอคอน + ชื่อ, คีย์ลัดชิดขวา, ที่เลือกอยู่มี ✓ (ไม่ใช้สีอย่างเดียว)."""

    def __init__(self, action, h):
        super().__init__()
        self.action_ = action
        self.label = tr(action.text()).replace("&", "").rstrip("…")     # แปลก่อนตัด "…" (คำแปลผูกกับชื่อเต็ม)
        self.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.setIconSize(QSize(16, 16))
        self.setFixedHeight(h)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setToolTip(action.toolTip())
        self.setCheckable(action.isCheckable())
        sc = action.shortcut().toString(QKeySequence.NativeText) if action.shortcut() else ""
        self.shortcut_text = sc

    def sync(self):
        a = self.action_
        on = a.isCheckable() and a.isChecked()
        self.setEnabled(a.isEnabled()); self.setChecked(on)
        ic = a.icon()
        if ic.isNull():                                # ไม่มีไอคอน → เว้นช่องให้ชื่อตรงแนวเดียวกัน
            pm = QPixmap(16, 16); pm.fill(Qt.transparent); ic = QIcon(pm)
        self.setIcon(ic)
        self._fit()

    def _sc_font(self):
        f = QFont(self.font()); f.setBold(False); f.setPointSizeF(max(7.0, f.pointSizeF() * 0.85))
        return f

    def _side(self) -> int:
        """พื้นที่ที่ไม่ใช่ชื่อ: ขอบ + ไอคอน ทางซ้าย และคีย์ลัด + ช่องว่างคั่น ทางขวา."""
        sc = QFontMetrics(self._sc_font()).horizontalAdvance(self.shortcut_text) + 10 + 14 if self.shortcut_text else 10
        return 9 + self.iconSize().width() + 8 + sc

    def _text_font(self):
        f = QFont(self.font()); f.setBold(self.isCheckable())      # ที่เลือกอยู่เป็นตัวหนา: เผื่อไว้เลย ความกว้างไม่กระโดด
        return f

    def need_width(self) -> int:
        """ความกว้างที่ชื่อ (+ ✓) กับคีย์ลัดไม่ชนกัน."""
        self.ensurePolished()
        t = ("✓ " if self.isCheckable() else "") + self.label
        return QFontMetrics(self._text_font()).horizontalAdvance(t) + self._side() + 4

    def _fit(self):
        """จอแคบจนไม่พอ: ย่อชื่อด้วย "…" แทนการทับคีย์ลัด."""
        t = ("✓ " if self.isCheckable() and self.isChecked() else "") + self.label
        room = self.width() - self._side()
        t = QFontMetrics(self._text_font()).elidedText(t, Qt.ElideRight, room) if room > 40 else t
        if t != self.text():
            self.setText(t)

    def resizeEvent(self, e):
        super().resizeEvent(e); self._fit()

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.shortcut_text:
            p = QPainter(self)
            p.setFont(self._sc_font())
            p.setPen(self.palette().color(QPalette.PlaceholderText) if not self.isChecked() else QColor("#ffffff"))
            p.drawText(self.rect().adjusted(0, 0, -10, 0), Qt.AlignRight | Qt.AlignVCenter, self.shortcut_text)
            p.end()


class EdgeTab(QAbstractButton):
    """แถบตั้งที่ขอบหน้าต่าง (ตอนพับแผงเข้าขอบ): ลูกศร + ชื่อแผงเขียนแนวตั้ง — กดเพื่อกางแผงออก."""

    def __init__(self, text: str):
        super().__init__()
        self.setText(text); self.setCursor(Qt.PointingHandCursor)
        self.setFixedWidth(34)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)

    def sizeHint(self):
        return QSize(34, self.fontMetrics().horizontalAdvance(self.text()) + 60)

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        r = self.rect()
        p.fillRect(r, QColor(P["bg"]))
        p.setPen(QColor(P["line"])); p.drawLine(r.topLeft(), r.bottomLeft())
        f = p.font(); f.setBold(True); f.setPointSizeF(f.pointSizeF() * 1.05); p.setFont(f)
        tw = p.fontMetrics().horizontalAdvance(self.text())
        tab = QRectF(3, 6, r.width() - 6, tw + 44)          # ปุ่มแท็บตั้ง: กรอบ + ลูกศร + ชื่อ (ไม่ใช้สีอย่างเดียว)
        p.setBrush(QColor(P["hover"] if self.underMouse() else P["bar"])); p.setPen(QColor(P["line"]))
        p.drawRoundedRect(tab, 7, 7)
        p.setPen(QColor(P["ink"]))
        cx, cy = tab.center().x(), tab.y() + 14          # ลูกศรชี้ซ้าย = กางแผงออกมาทางซ้าย
        from PySide6.QtGui import QPolygonF
        from PySide6.QtCore import QPointF
        p.setBrush(QColor(P["ink"])); p.setPen(Qt.NoPen)
        p.drawPolygon(QPolygonF([QPointF(cx - 4, cy), QPointF(cx + 3, cy - 5), QPointF(cx + 3, cy + 5)]))
        p.setPen(QColor(P["ink"]))
        p.save(); fm = p.fontMetrics(); p.translate(tab.center().x() - (fm.ascent() - fm.descent()) / 2, tab.y() + 30); p.rotate(90)
        p.drawText(0, 0, self.text())
        p.restore(); p.end()

    def enterEvent(self, e):
        self.update(); super().enterEvent(e)

    def leaveEvent(self, e):
        self.update(); super().leaveEvent(e)


class _Flow(QWidget):
    """ชิปเรียงซ้ายไปขวาแล้วขึ้นบรรทัดใหม่ (แบบ flow layout เรียบง่าย)."""

    def __init__(self):
        super().__init__()
        self.items: list[QWidget] = []

    def add(self, w):
        w.setParent(self); self.items.append(w)

    def _lay(self, width, apply=True):
        x = y = 0; row_h = 0
        for w in self.items:
            if w.isHidden():
                continue
            s = w.sizeHint()
            if x and x + s.width() > width:
                x = 0; y += row_h + 6; row_h = 0
            if apply:
                w.setGeometry(x, y, s.width(), s.height())
            x += s.width() + 6; row_h = max(row_h, s.height())
        return y + row_h

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        return self._lay(w, apply=False)

    def sizeHint(self):
        return QSize(300, self._lay(300, apply=False))

    def minimumSizeHint(self):
        return QSize(120, self._lay(max(self.width(), 120), apply=False))

    def resizeEvent(self, e):
        self._lay(self.width())
        self.setMinimumHeight(self._lay(self.width(), apply=False))


# ---------------------------------------------------------------- แผงแก้ข้อความ (ด้านขวา)
class StyleRow(QWidget):
    """ตัวหนา / ตัวเอียง / ขีดเส้นใต้ 1-2 เส้น (มีข้อความกำกับทุกปุ่ม ไม่ใช้สีอย่างเดียว)."""
    changed = Signal(str)          # "bold" | "italic" | "under" (ที่เพิ่งเปลี่ยน)

    def __init__(self):
        super().__init__()
        v = QVBoxLayout(self); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(8)
        h = QHBoxLayout(); h.setSpacing(14)
        self.bold, self.italic = QCheckBox(tr("ตัวหนา")), QCheckBox(tr("ตัวเอียง"))
        f = self.bold.font(); f.setBold(True); self.bold.setFont(f)
        f = self.italic.font(); f.setItalic(True); self.italic.setFont(f)
        self.bold.setToolTip("Ctrl+B"); self.italic.setToolTip("Ctrl+I")
        h.addWidget(self.bold); h.addWidget(self.italic); h.addStretch(1)
        v.addLayout(h)
        self.under = QComboBox(); self.under.setToolTip("Ctrl+U")
        for n, t in enumerate(("ไม่มี", "1 เส้น", "2 เส้น")):
            self.under.addItem(f"{tr('ขีดเส้นใต้')}: {tr(t)}", n)
        v.addWidget(self.under)
        self._quiet = False
        self.bold.toggled.connect(lambda _: self._emit("bold"))
        self.italic.toggled.connect(lambda _: self._emit("italic"))
        self.under.currentIndexChanged.connect(lambda _: self._emit("under"))

    def _emit(self, what):
        if not self._quiet:
            self.changed.emit(what)

    def set(self, bold: bool, italic: bool, under: int):
        self._quiet = True
        self.bold.setChecked(bool(bold)); self.italic.setChecked(bool(italic)); self.under.setCurrentIndex(int(under))
        self._quiet = False

    def key(self, e) -> bool:
        """Ctrl+B / Ctrl+I / Ctrl+U จากกล่องพิมพ์."""
        if not (e.modifiers() & Qt.ControlModifier) or e.modifiers() & (Qt.ShiftModifier | Qt.AltModifier):
            return False
        if e.key() == Qt.Key_B:
            self.bold.toggle()
        elif e.key() == Qt.Key_I:
            self.italic.toggle()
        elif e.key() == Qt.Key_U:
            self.under.setCurrentIndex(0 if self.under.currentIndex() else 1)
        else:
            return False
        return True


def build_inspector(frame: QWidget, title: str, subtitle: str, font_box, font_label, size_box, style_row,
                    ck_push, ck_fit, status, hint, b_del, b_no, b_ok) -> None:
    """จัดวางตัวควบคุมการแก้ข้อความเป็นแผงแนวตั้งแบบ iOS (การ์ดเป็นกลุ่ม)."""
    frame.setObjectName("inspector")
    frame.setAttribute(Qt.WA_StyledBackground, True)
    v = QVBoxLayout(frame); v.setContentsMargins(16, 14, 16, 16); v.setSpacing(12)
    t = QLabel(title); t.setObjectName("inspTitle")
    f = t.font(); f.setPointSizeF(f.pointSizeF() * 1.5); t.setFont(f)
    v.addWidget(t)
    s = QLabel(subtitle); s.setObjectName("sub"); s.setWordWrap(True); v.addWidget(s)

    def card(*ws):
        c = QFrame(); c.setObjectName("card")
        cl = QVBoxLayout(c); cl.setContentsMargins(12, 10, 12, 10); cl.setSpacing(8)
        for w in ws:
            cl.addWidget(w)
        return c
    for lab in (font_label, status, hint):
        lab.setWordWrap(True)
        lab.setMaximumWidth(16777215); lab.setMinimumWidth(0)
        lab.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
    font_label.setObjectName("sub"); font_label.setStyleSheet("")
    hint.setObjectName("sub")
    font_box.setMinimumWidth(0); size_box.setMinimumWidth(0)
    v.addWidget(card(font_box, font_label, size_box, style_row))
    v.addWidget(card(ck_push, ck_fit))
    v.addWidget(status)
    v.addWidget(hint)
    v.addStretch(1)
    b_ok.setObjectName("okBtn")
    row = QGridLayout(); row.setSpacing(8)
    row.addWidget(b_no, 0, 0); row.addWidget(b_ok, 0, 1)
    row.addWidget(b_del, 1, 0, 1, 2)
    v.addLayout(row)


# ---------------------------------------------------------------- กำลังทำงาน (Spinner + %)
class Spinner(QWidget):
    """วงหมุน — บอกว่าโปรแกรมยังทำงานอยู่ (ไม่ได้ค้าง)."""

    def __init__(self, size=34):
        super().__init__()
        from PySide6.QtCore import QTimer
        self.setFixedSize(size, size)
        self._a = 0
        self._t = QTimer(self, interval=30)
        self._t.timeout.connect(self._tick)

    def _tick(self):
        self._a = (self._a + 12) % 360
        self.update()

    def start(self):
        self._t.start()

    def stop(self):
        self._t.stop()

    def paintEvent(self, e):
        from PySide6.QtGui import QPen
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(4, 4, self.width() - 8, self.height() - 8)
        p.setPen(QPen(QColor(P["hover"]), 4)); p.drawEllipse(r)
        pen = QPen(QColor(P["accent"]), 4); pen.setCapStyle(Qt.RoundCap); p.setPen(pen)
        p.drawArc(r, int(-self._a * 16), int(100 * 16))
        p.end()


class BusyOverlay(QWidget):
    """การ์ด 'กำลังอ่าน OCR' : spinner + เปอร์เซ็นต์ + แถบ + รายละเอียด (+ ปุ่มยกเลิก).
    modal = มีม่านทับทั้งหน้าต่าง กดอย่างอื่นไม่ได้จนเสร็จ; ไม่ modal = การ์ดลอยด้านบน ทำงานอื่นต่อได้.
    % ที่ได้จากการประมาณ (Tesseract ไม่บอกความคืบหน้าในหน้า) มีคำว่า 'ประมาณ' กำกับ."""

    def __init__(self, host: QWidget):
        super().__init__(host)
        from PySide6.QtWidgets import QProgressBar, QPushButton
        self.host = host
        self.setObjectName("busyShade"); self.setAttribute(Qt.WA_StyledBackground, True)
        self.card = QFrame(self); self.card.setObjectName("busyCard"); self.card.setFixedWidth(380)
        g = QGridLayout(self.card); g.setContentsMargins(18, 14, 18, 14); g.setHorizontalSpacing(14); g.setVerticalSpacing(6)
        self.spin = Spinner()
        self.title = QLabel(""); self.title.setObjectName("busyTitle")
        self.pct = QLabel("0%"); self.pct.setObjectName("busyPct")
        self.bar = QProgressBar(); self.bar.setObjectName("busyBar"); self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False); self.bar.setFixedHeight(6)
        self.detail = QLabel(""); self.detail.setObjectName("sub"); self.detail.setWordWrap(True)
        self.cancel_btn = QPushButton(tr("ยกเลิก"))
        g.addWidget(self.spin, 0, 0, 2, 1, Qt.AlignTop)
        g.addWidget(self.title, 0, 1); g.addWidget(self.pct, 0, 2, Qt.AlignRight)
        g.addWidget(self.bar, 1, 1, 1, 2)
        g.addWidget(self.detail, 2, 0, 1, 3)
        g.addWidget(self.cancel_btn, 3, 2, Qt.AlignRight)
        self.modal = False
        self.on_cancel = None
        self.cancel_btn.clicked.connect(lambda: self.on_cancel and self.on_cancel())
        host.installEventFilter(self)
        self.hide()

    def start(self, title: str, detail: str = "", modal: bool = False, cancel=None):
        self.modal = modal
        self.on_cancel = cancel
        self.cancel_btn.setVisible(cancel is not None); self.cancel_btn.setEnabled(True)
        self.hide()
        if modal:    # หน้าต่างลอยแบบ modal ทับหน้าต่างหลัก: กันคลิก/คีย์ลัด (เช่น Ctrl+Z) ระหว่างอ่าน
            self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint)
            self.setAttribute(Qt.WA_TranslucentBackground, True)
            self.setWindowModality(Qt.WindowModal)
        else:        # การ์ดเล็กในหน้าต่าง ทำงานอื่นต่อได้
            self.setWindowModality(Qt.NonModal)
            self.setWindowFlags(Qt.Widget)
            self.setAttribute(Qt.WA_TranslucentBackground, False)
        self.setAttribute(Qt.WA_StyledBackground, modal)
        self.title.setText(title); self.detail.setText(detail)
        self.set_progress(0)
        self._place(); self.show(); self.raise_(); self.spin.start()

    def set_progress(self, pct: float, detail: str | None = None, estimated: bool = False):
        pct = max(0.0, min(100.0, pct))
        self.pct.setText(f"{'~' if estimated else ''}{pct:.0f}%")
        self.pct.setToolTip(tr("ประมาณจากเวลาที่ใช้ครั้งก่อน (Tesseract ไม่รายงานความคืบหน้าภายในหน้า)") if estimated else "")
        self.bar.setValue(int(pct * 10))
        if detail is not None:
            self.detail.setText(detail)

    def stop(self):
        self.spin.stop(); self.hide(); self.on_cancel = None

    def _place(self):
        h = self.host.rect()
        self.card.adjustSize()
        if self.modal:     # ม่านทั้งหน้าต่าง + การ์ดกลางจอ
            self.setGeometry(QRect(self.host.mapToGlobal(QPoint(0, 0)), h.size()))
            self.card.move((h.width() - self.card.width()) // 2, max(20, (h.height() - self.card.height()) // 3))
        else:              # การ์ดลอยด้านบนกลาง (ไม่บังการทำงาน)
            self.setGeometry((h.width() - self.card.width()) // 2, 118, self.card.width(), self.card.height())
            self.card.move(0, 0)

    def eventFilter(self, obj, e):
        from PySide6.QtCore import QEvent
        if obj is self.host and e.type() in (QEvent.Resize, QEvent.Move) and self.isVisible():
            self._place()
        return False
