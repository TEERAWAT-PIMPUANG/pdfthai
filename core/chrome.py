"""หน้าตาแบบ D (iOS minimal): ธีมสว่าง/มืด, ไอคอนเส้น, หน้าต่าง "เครื่องมือทั้งหมด", แผงแก้ข้อความด้านขวา.

หลักการ: สถานะไม่บอกด้วยสีอย่างเดียว — ปุ่มที่เลือกอยู่ = พื้นทึบ + ตัวหนา + มีชื่อกำกับเสมอ.
"""
from __future__ import annotations

import math
import re

from PySide6.QtCore import QByteArray, QEvent, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QIcon, QKeySequence, QPainter, QPalette, QPen, QPixmap, QTextLayout, QTextOption
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QApplication, QAbstractButton, QComboBox, QCheckBox, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QScrollArea,
                               QSizePolicy, QSpinBox, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QToolBar, QToolButton, QVBoxLayout, QWidget)

from .i18n import DIGITS, _load, put, tr

# ---------------------------------------------------------------- ธีม
# สีทุกสีของโปรแกรมอยู่ในสองตารางนี้เท่านั้น (LESSONS กฎ 25; ตัวตรวจใน core/selftest.py ไม่ให้เขียนสีที่ไฟล์อื่น):
#   THEMES = หน้าต่าง ปุ่ม ไอคอน เมนู: ทุกชื่อมีค่าครบทั้งธีมสว่างและมืด อ่านผ่าน P["ชื่อ"] / color("ชื่อ")
#   PAPER  = สิ่งที่วาดทับหน้ากระดาษ: กระดาษขาวเสมอไม่ว่าธีมไหน จึงใช้ค่าเดียว อ่านผ่าน paper("ชื่อ")
THEMES = {
    "light": dict(bg="#f2f2f7", bar="#ffffff", line="#d8d8dd", ink="#1c1c1e", sub="#636366", seg="#e3e3e8",
                  segon="#ffffff", chip="#f2f2f7", hover="#e5e5ea", stage="#e9e9ee", accent="#0066d6",
                  soft="#dbe8fb", field="#ffffff", dis="#aeaeb2", tint="#0066d6", card="#ffffff",
                  onaccent="#ffffff", track="#e3e3e8", scroll="#6e6e73", scrollon="#48484a", shade="#46000000"),
    "dark": dict(bg="#000000", bar="#1c1c1e", line="#38383a", ink="#f2f2f7", sub="#a6a6ad", seg="#2c2c2e",
                 segon="#636366", chip="#2c2c2e", hover="#3a3a3c", stage="#111113", accent="#0066d6",
                 soft="#16314f", field="#2c2c2e", dis="#636366", tint="#6cb0ff", card="#2c2c2e",
                 onaccent="#ffffff", track="#1c1c1e", scroll="#98989f", scrollon="#d1d1d6", shade="#8c000000"),
}
PAPER = dict(
    sheet="#ffffff", ink="#000000", hit="#005aff",                       # กระดาษ, เส้น/จุดจับ, กรอบของสิ่งที่ชี้หรือเลือก
    dots="#969696", old="#6e6e6e", check="#282828",                      # กรอบย่อหน้า, ที่เดิมของสิ่งที่ลาก/กรอบรูป, คำที่ให้ตรวจ
    fade="#aaffffff", area="#2d000000", picked="#50006eff", tag="#e6ffffff",   # จางที่เดิม, พื้นที่ที่เลือก, ข้อความที่เลือก, พื้นป้าย
    typing="#0a64d6", guide="#8e8e93",                                   # กรอบช่องที่กำลังพิมพ์, เส้นประของกล่องที่ไม่มีกรอบ
    note="#fffde7", noteline="#333333", words="#1c1c1e", edge="#999999", # กล่องโน้ต
    hover="#dde6f5", desk="#6b6b6b", margin="#a0a0a0",                   # ปุ่มหมุนบนภาพย่อ, พื้นหลังตัวอย่างพิมพ์, ขอบที่พิมพ์ไม่ถึง
    pen="#0a146e", base="#c8c8c8",                                       # หมึกลายเซ็น, เส้นบรรทัดของช่องเซ็น
    changed="#0b57d0", gone="#1c1c1e", drawn="#6a1b9a", now="#5fffe828") # หน้าเปรียบเทียบ: แก้/เพิ่ม, หาย/ย้าย, รูปหรือเส้น, จุดที่กำลังดู


def get_theme() -> str:
    t = _load().get("theme", "light")
    return t if isinstance(t, str) and t in THEMES else "light"


def set_theme(theme: str) -> None:
    put(theme=theme)


THEME = get_theme()
P = dict(THEMES[THEME])          # สีของธีมที่ใช้อยู่ (ค่าเดียวที่ทั้งโปรแกรมอ่าน)


def color(name: str) -> QColor:
    """สีของหน้าต่างตามธีมที่ใช้อยู่."""
    return QColor(P[name])


def paper(name: str) -> QColor:
    """สีของสิ่งที่วาดทับหน้ากระดาษ (เหมือนกันทุกธีม)."""
    return QColor(PAPER[name])


def use(theme: str, app=None) -> None:
    """เปลี่ยนตารางสีของหน้าต่างที่จะเปิดต่อจากนี้ (ตัวตรวจธีมใช้; ผู้ใช้เปลี่ยนธีม = เปิดโปรแกรมใหม่)."""
    global THEME
    THEME = theme; P.clear(); P.update(THEMES[theme])
    if app is not None:
        apply(app)


def apply(app) -> None:
    """ใช้ธีมกับทั้งโปรแกรม ครั้งเดียวตอนเปิด: ทุกหน้าต่าง (รวมหน้าต่างที่จะเพิ่มในอนาคต) ได้ตารางสีเดียวกันโดยไม่ต้องสั่งเอง."""
    app.styleHints().setColorScheme(Qt.ColorScheme.Dark if THEME == "dark" else Qt.ColorScheme.Light)      # แถบหัวหน้าต่างและสิ่งที่ Qt วาดเอง
    c = color
    pal = QPalette(c("chip"), c("bar"))           # ทุกช่องสีมาจากตาราง ไม่เหลือช่องไหนให้ Windows เลือกเอง
    pal.setColor(QPalette.Window, c("bar")); pal.setColor(QPalette.WindowText, c("ink"))
    pal.setColor(QPalette.Base, c("field")); pal.setColor(QPalette.AlternateBase, c("chip"))
    pal.setColor(QPalette.Text, c("ink")); pal.setColor(QPalette.Button, c("chip"))
    pal.setColor(QPalette.ButtonText, c("ink")); pal.setColor(QPalette.ToolTipBase, c("bar"))
    pal.setColor(QPalette.ToolTipText, c("ink")); pal.setColor(QPalette.PlaceholderText, c("sub"))
    pal.setColor(QPalette.Highlight, c("accent").darker(112)); pal.setColor(QPalette.HighlightedText, c("onaccent"))
    pal.setColor(QPalette.Link, c("tint"))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, c("dis"))
    app.setPalette(pal)
    box = QPalette(pal); box.setColor(QPalette.Window, c("sub").lighter(140))     # Fusion วาดกรอบช่องติ๊กจากสี Window (เข้มลง 1.4 เท่า):
    for cls in ("QCheckBox", "QRadioButton"):                                      # ธีมมืดกรอบกลืนกับพื้นจนมองไม่เห็นช่อง
        app.setPalette(box, cls)
    app.setStyleSheet(qss())


def tool_bar(title: str, name: str) -> QToolBar:
    """แถบเครื่องมือที่ใช้สไตล์ของชื่อนี้. QToolBar วัดระยะขอบตั้งแต่ถูกสร้าง (ยังไม่มีชื่อ) แล้วไม่วัดใหม่: ต้องสั่งวัดหลังตั้งชื่อ."""
    b = QToolBar(title); b.setObjectName(name); st = b.style(); st.unpolish(b); st.polish(b)
    QApplication.sendEvent(b, QEvent(QEvent.StyleChange)); return b


def _arrow_files() -> dict:
    """ลูกศรขึ้น/ลง (SVG) สำหรับช่องตัวเลข/ช่องเลือก — QSS ต้องใช้ไฟล์ภาพ จึงเขียนลงโฟลเดอร์ชั่วคราว
    (สไตล์ของเราใส่กรอบให้ช่อง ทำให้ Qt ไม่วาดลูกศรเดิมให้ = มองไม่เห็น)."""
    import tempfile
    from pathlib import Path
    d = Path(tempfile.gettempdir()) / "pdfthai_ui"
    d.mkdir(parents=True, exist_ok=True)
    out = {}
    for name, pts in (("up", "2,8 6,4 10,8"), ("down", "2,4 6,8 10,4"), ("left", "8,2 4,6 8,10"), ("right", "4,2 8,6 4,10"), ("cross", "1.5,1.5 10.5,10.5 6,6 10.5,1.5 1.5,10.5")):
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
    return _QSS % dict(P, **a, **{"p_" + k: v for k, v in PAPER.items()}) + """
QScrollBar { background:%(track)s; border:none; }
QScrollBar:vertical { width:14px; margin:14px 0; }
QScrollBar:horizontal { height:14px; margin:0 14px; }
QScrollBar::handle { background:%(scroll)s; border-radius:4px; }
QScrollBar::handle:vertical { min-height:32px; margin:0 2px; }
QScrollBar::handle:horizontal { min-width:32px; margin:2px 0; }
QScrollBar::handle:hover, QScrollBar::handle:pressed { background:%(scrollon)s; }
QScrollBar::add-page, QScrollBar::sub-page { background:transparent; }
QScrollBar::add-line, QScrollBar::sub-line { background:%(track)s; border:none; subcontrol-origin:margin; }
QScrollBar::add-line:hover, QScrollBar::sub-line:hover { background:%(hover)s; }
QScrollBar::add-line:vertical { height:14px; subcontrol-position:bottom; }
QScrollBar::sub-line:vertical { height:14px; subcontrol-position:top; }
QScrollBar::add-line:horizontal { width:14px; subcontrol-position:right; }
QScrollBar::sub-line:horizontal { width:14px; subcontrol-position:left; }
QScrollBar::up-arrow { image:url(%(up)s); width:10px; height:10px; }
QScrollBar::down-arrow { image:url(%(down)s); width:10px; height:10px; }
QScrollBar::left-arrow { image:url(%(left)s); width:10px; height:10px; }
QScrollBar::right-arrow { image:url(%(right)s); width:10px; height:10px; }
QAbstractScrollArea::corner { background:%(track)s; border:none; }
QFrame#selbar QToolButton::menu-arrow { image:url(%(down)s); width:10px; height:10px; }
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
QWidget#busyShade { background:%(shade)s; }
QLabel#busyPct { font-size:22px; font-weight:bold; color:%(ink)s; }
QLabel#busyTitle { font-weight:bold; color:%(ink)s; }
QProgressBar#busyBar { border:none; background:%(hover)s; border-radius:3px; }
QProgressBar#busyBar::chunk { background:%(tint)s; border-radius:3px; }
""" % dict(P, **a)


_QSS = """
QMainWindow { background:%(bg)s; }
QToolBar#titletb { background:%(bar)s; border:none; padding:6px 12px; spacing:8px; }
QToolBar#tooltb { background:%(bar)s; border:none; border-bottom:1px solid %(line)s; padding:3px 10px; spacing:4px; }
QToolBar#tabtb { background:%(bg)s; border:none; padding:2px; spacing:6px; }
QTabBar#docTabs { background:transparent; }
QTabBar#docTabs::tab { width:200px; background:%(chip)s; border:1px solid %(line)s; border-bottom:none; padding:3px 6px 3px 12px;
    margin:0px 1px 0px 0px; border-top-left-radius:8px; border-top-right-radius:8px; color:%(sub)s; font-weight:normal; }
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
QFrame#toolGroup QToolButton:checked { background:%(accent)s; color:%(onaccent)s; font-weight:bold; }
QFrame#toolGroup QToolButton:disabled { color:%(dis)s; background:transparent; font-weight:normal; }
QFrame#toolGroup QToolButton[popupMode="1"] { padding-right:14px; }
QFrame#toolGroup QToolButton::menu-button { border:none; width:14px; }
QFrame#toolSep { background:%(line)s; }
QToolButton#pageZoom { border:1px solid %(line)s; border-radius:7px; padding:0; color:%(tint)s; background:%(bar)s; font-size:16px; }
QToolButton#pageZoom:hover { background:%(hover)s; }
QToolButton#flat { border:none; border-radius:8px; padding:4px 6px; color:%(ink)s; background:transparent; }
QToolButton#flat:hover { background:%(hover)s; }
QToolButton#flat:disabled { color:%(dis)s; }
QPushButton#pill { background:%(accent)s; color:%(onaccent)s; border:none; border-radius:0; border-top-left-radius:14px; border-bottom-left-radius:14px; padding:5px 12px 5px 18px; min-height:18px; font-weight:bold; }
QToolButton#pillMore { background:%(accent)s; border:none; border-radius:0; border-top-right-radius:14px; border-bottom-right-radius:14px; min-width:24px; padding:0 4px 0 0; }
QToolButton#pillMore::menu-indicator { image:none; width:0; }
QPushButton#pill:disabled, QToolButton#pillMore:disabled { background:%(hover)s; color:%(dis)s; }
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
QDockWidget { color:%(ink)s; titlebar-close-icon:url(%(cross)s); }
QDockWidget::close-button { border:none; border-radius:4px; background:transparent; }
QDockWidget::close-button:hover { background:%(hover)s; }
QDockWidget::title { background:%(bar)s; padding:6px 8px; }
QWidget#dockHead { background:%(bg)s; }
QLabel#dockTitle { font-weight:bold; color:%(ink)s; }
QListWidget#thumbs { background:%(bg)s; border:none; color:%(sub)s; }
QListWidget#thumbs::item { border:3px solid transparent; border-radius:10px; padding:4px; }
QListWidget#thumbs::item:selected { background:transparent; border:3px solid %(accent)s; color:%(ink)s; font-weight:bold; }
QStatusBar { background:%(bar)s; border-top:1px solid %(line)s; color:%(sub)s; }
QStatusBar QLabel { color:%(ink)s; }
QListWidget { background:%(field)s; border:1px solid %(line)s; border-radius:8px; color:%(ink)s; }
QLineEdit, QTextEdit, QPlainTextEdit { placeholder-text-color:%(sub)s; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox { border:1px solid %(line)s; border-radius:8px; padding:4px 8px; background:%(field)s; color:%(ink)s; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus { border:2px solid %(accent)s; }
QPushButton { background:%(chip)s; color:%(ink)s; border:1px solid %(line)s; border-radius:9px; padding:6px 14px; }
QPushButton:hover { background:%(hover)s; }
QPushButton:disabled { color:%(dis)s; }
QPushButton#okBtn { background:%(accent)s; color:%(onaccent)s; border:none; font-weight:bold; }
QPushButton#okBtn:disabled { background:%(hover)s; color:%(dis)s; }
QFrame#card { background:%(card)s; border:1px solid %(line)s; border-radius:12px; }
QWidget#inspector { background:%(bar)s; }
QScrollArea#inspScroll, QWidget#inspSlot { background:%(bar)s; border:none; }
QWidget#inspHost { background:%(bar)s; border-left:1px solid %(line)s; }
QToolButton#foldBtn { border:1px solid %(line)s; border-radius:7px; padding:2px 8px; background:%(bar)s; color:%(ink)s; }
QToolButton#foldBtn:hover { background:%(hover)s; }
QLabel#inspTitle { font-weight:bold; color:%(ink)s; }
QFrame#brand { background:%(chip)s; border:none; border-right:1px solid %(line)s; border-top-left-radius:11px; border-bottom-left-radius:11px; }
QLabel#brandName { font-size:22px; font-weight:bold; color:%(ink)s; }
QMenu { background:%(bar)s; color:%(ink)s; border:1px solid %(line)s; padding:4px; }
QMenu::item { padding:6px 26px 6px 22px; border:1px solid transparent; border-radius:6px; color:%(ink)s; background:transparent; }
QMenu::item:selected { background:%(soft)s; border:1px solid %(accent)s; }
QMenu::icon:checked { background:%(accent)s; border-radius:4px; }
QMenu::item:disabled { color:%(dis)s; }
QMenu::separator { height:1px; background:%(line)s; margin:4px 8px; }
QMenuBar { background:%(bar)s; color:%(ink)s; }
QFrame#allTools { background:%(bar)s; border:1px solid %(line)s; border-radius:16px; }
QFrame#allTools QToolButton { background:transparent; border:1px solid transparent; border-radius:7px; padding:1px 7px; color:%(ink)s; text-align:left; }
QFrame#toolCard { background:%(chip)s; border-radius:12px; }
QFrame#allTools QToolButton:hover { background:%(hover)s; border-color:%(accent)s; }
QFrame#allTools QToolButton:disabled { color:%(dis)s; background:transparent; font-weight:normal; }
QFrame#allTools QToolButton:checked { background:%(accent)s; color:%(onaccent)s; font-weight:bold; }
QFrame#allTools QToolButton[chip="true"] { border:1px solid %(line)s; text-align:center; }
QFrame#allTools QToolButton[chip="true"]:checked { background:%(hover)s; border:1px solid %(sub)s; color:%(ink)s; font-weight:bold; }
QFrame#allTools QToolButton[first="true"], QFrame#allTools QToolButton:focus { border:2px solid %(accent)s; padding:0px 6px; }
QLabel#grpTitle { color:%(sub)s; font-weight:bold; }
QLabel#keyCap { background:%(bar)s; border:1px solid %(sub)s; border-radius:5px; color:%(ink)s; }
QScrollArea#allScroll, QWidget#allBody { background:transparent; border:none; }
QWidget#pages { background:%(stage)s; }
QLabel#emptyHint { color:%(sub)s; font-size:18px; padding:80px; }
QFrame#selbar { background:%(bar)s; border:1px solid %(line)s; border-radius:10px; }
QFrame#selbar QToolButton { border:1px solid transparent; border-radius:7px; padding:4px 8px; color:%(ink)s; background:transparent; }
QFrame#selbar QToolButton:hover { background:%(hover)s; border-color:%(accent)s; }
QFrame#selbar QToolButton[popupMode="1"] { padding-right:22px; }
QFrame#selbar QToolButton::menu-button { border:none; width:18px; }
QToolBar#updbar { background:%(soft)s; border-bottom:1px solid %(line)s; }
QDialog#card { background:%(bar)s; border:1px solid %(line)s; border-radius:14px; }
QSlider::groove:horizontal { height:4px; background:%(hover)s; border-radius:2px; }
QSlider::sub-page:horizontal { background:%(tint)s; border-radius:2px; }
QSlider::handle:horizontal { background:%(scroll)s; width:16px; height:16px; margin:-6px 0; border-radius:8px; }
QSlider::handle:horizontal:hover { background:%(scrollon)s; }
QToolTip { background:%(bar)s; color:%(ink)s; border:1px solid %(sub)s; padding:3px 5px; }
QFrame#noteed { background:%(p_note)s; border:2px solid %(p_noteline)s; border-radius:4px; }
QFrame#noteed QLabel { color:%(p_words)s; }
QFrame#noteed QPlainTextEdit { background:%(p_sheet)s; color:%(p_words)s; border:1px solid %(p_edge)s; }
QWidget#rotBar QToolButton { background:%(p_sheet)s; color:%(p_words)s; border:1px solid %(p_noteline)s; border-radius:3px; font-size:15px; }
QWidget#rotBar QToolButton:hover { background:%(p_hover)s; }
QLabel#preview { background:%(p_desk)s; }
QLabel#scanPic { background:%(p_sheet)s; border:1px solid %(p_edge)s; padding:2px; }
"""


# ---------------------------------------------------------------- ไอคอนเส้น
ICONS = {
    "pointer": "M5 3l14 8-6 2-2 6z", "area": "M4 4h4M12 4h4M20 4v4M20 12v4M20 20h-4M12 20H8M4 20v-4M4 12V8",
    "select": "M9 4h6M12 4v16M9 20h6", "edittext": "M4 20h4L20 8l-4-4L4 16z", "textbox": "M5 5h14M12 5v14",
    "highlight": "M4 20h16M7 16l9-9 3 3-9 9H7z", "comment": "M4 5h16v11H9l-5 4z", "draw": "M4 20c4-1 6-4 8-8s4-6 8-8",
    "sign": "M3 17c3-6 5-6 6-2s3 4 5-2 3 0 7 0M3 21h18", "pages": "M7 3h7l5 5v13H7zM14 3v5h5",
    "ocr": "M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4M8 12h8", "globe": "M12 3.5a8.5 8.5 0 100 17 8.5 8.5 0 000-17zM3.5 12h17M12 3.5c3.2 3.4 3.2 13.6 0 17M12 3.5c-3.2 3.4-3.2 13.6 0 17", "more": "M4 6h16M4 12h16M4 18h16",
    "undo": "M9 14L4 9l5-5M4 9h10a6 6 0 010 12h-3", "redo": "M15 14l5-5-5-5M20 9H10a6 6 0 000 12h3",
    "replace": "M10 4a6 6 0 100 12 6 6 0 000-12zM14.5 14.5L17 17M13 21h8M18.5 18.5L21 21l-2.5 2.5",
    "search": "M11 4a7 7 0 100 14 7 7 0 000-14zM20 20l-4-4", "print": "M6 9V3h12v6M6 18H4v-7h16v7h-2M8 14h8v7H8z",
    "side": "M4 5h16v14H4zM9 5v14", "open": "M3 7h6l2 2h10v10H3z",
    # ชุดของ 'เครื่องมือทั้งหมด' (v0.6.70): ทุกคำสั่งใช้ไอคอนเส้นแบบเดียวกัน
    "image": "M4 5h16v14H4zM8.5 9.5h.01M4 17l5-5 4 4 3-3 4 4", "paste": "M8 5H5v16h14V5h-3M9 3h6v4H9z",
    "history": "M5 8a8 8 0 11-1 4M4 4v4h4M12 8v4l3 2", "underline": "M7 4v6a5 5 0 0010 0V4M5 20h14",
    "strike": "M4 12h16M16.5 7.5C15.5 3 7.5 3.500 7.500 8c0 1.500 1 2.500 2 3M7.500 16.500c1 4.500 9 4 9-.5 0-1-.3-1.800-1-2.500",
    "note": "M5 4h14v10l-6 6H5zM13 20v-6h6", "arrow": "M5 19L19 5M10 5h9v9", "line": "M5 19L19 5", "rect": "M4 6h16v12H4z",
    "ellipse": "M12 6c5 0 9 2.700 9 6s-4 6-9 6-9-2.700-9-6 4-6 9-6z", "pen": "M4 20l1.500-5L16 4.500l3.500 3.500L9 18.500zM14 6.500l3.500 3.500",
    "list": "M9 6h11M9 12h11M9 18h11M4.500 6h.01M4.500 12h.01M4.500 18h.01", "save": "M5 4h11l3 3v13H5zM8 4v5h7V4M8 20v-6h8v6",
    "caret": "M6 9l6 6 6-6", "copy": "M9 9h11v12H9zM15 9V3H4v12h5", "strikenote": "M4 5h16v11H9l-5 4zM8 10.500h8",
    "up": "M12 20V5M6 11l6-6 6 6", "down": "M12 4v15M6 13l6 6 6-6", "fitw": "M3 5v14M21 5v14M6 12h12M9 9l-3 3 3 3M15 9l3 3-3 3",
    "zoomin": "M11 4a7 7 0 100 14 7 7 0 000-14zM20 20l-4-4M11 8v6M8 11h6", "zoomout": "M11 4a7 7 0 100 14 7 7 0 000-14zM20 20l-4-4M8 11h6", "saveas": "M11 20H5V4h11l3 3v3M8 4v5h7V4M14 20l.8-3 4.700-4.700 2.200 2.200-4.700 4.700z",
    "saveother": "M4 4h7l3 3v9H4zM17 8h3v12H10v-1M9 8v5M6.500 10.500h5",
    "saveall": "M8 3h9l3 3v11H8zM11 3v4h5V3M11 17v-5h6v5M16 20.500H4V7", "merge": "M9 9h11v11H9zM15 9V4H4v11h5",
    "compare": "M3 4h7v16H3zM14 4h7v16h-7M5.500 9h2M16.500 9h2M16.500 13h2", "img2pdf": "M7 3h7l5 5v13H7zM14 3v5h5M9 18l3-4 2 2 1-1 2 3",
    "props": "M12 3a9 9 0 100 18 9 9 0 000-18zM12 11v5M12 8h.01", "folder": "M3 19V5h6l2 2h8v3M3 19l3-9h16l-3 9z",
    "newwin": "M14 4h6v6M20 4l-9 9M17 14v6H4V7h6", "close": "M6 6l12 12M18 6L6 18",
    "rotl": "M4 4v5h5M4.500 9A8 8 0 1112 20", "rotr": "M20 4v5h-5M19.500 9A8 8 0 1012 20",
    "insert": "M7 3h7l5 5v13H7zM13 11v6M10 14h6", "blank": "M7 3h7l5 5v13H7zM14 3v5h5", "extract": "M11 21H5V3h8l4 4v4M11 16h10M18 13l3 3-3 3",
    "trash": "M5 7h14M9 7V4h6v3M7 7l1 13h8l1-13M10.500 11v5M13.500 11v5", "drop": "M12 3s6 6.500 6 11a6 6 0 01-12 0c0-4.500 6-11 6-11z",
    "hf": "M5 3h14v18H5zM8 6.500h8M8 17.500h8", "clear": "M4 5h16v6H4zM4 16h8M16 15l4 4M20 15l-4 4", "lock": "M6 11h12v9H6zM8 11V8a4 4 0 018 0v3",
    "redact": "M4 5h16M4 19h16M4 10h16v4H4zM8 10l-3 4M12 10l-3 4M16 10l-3 4M20 10l-3 4", "ocrall": "M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4M8 10h8M8 14h8",
    "shrink": "M4 4l6 6M10 5v5H5M20 20l-6-6M14 19v-5h5", "repair": "M12 3l7 3v6c0 4-3 7-7 9-4-2-7-5-7-9V6zM12 9v6M9 12h6",
    "broom": "M20 4l-8 8M9 10l5 5-5 6H4l1-3-1-3zM7 16l2 2",
    "check": "M4 13l5 6L20 5", "goto": "M7 3h7l5 5v13H7zM3 14h10M10 11l3 3-3 3", "cross": "M5 5l14 14M19 5L5 19",
    "txt": "M7 3h7l5 5v13H7zM14 3v5h5M10 12h6M10 16h6", "imgout": "M20 11V5H4v14h8M4 16l5-5 4 4M15 18h6M18 15l3 3-3 3",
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


def icon(name: str, size: int = 22, tint: bool = False, on_accent: bool = False) -> QIcon:
    """ไอคอนเส้น: ปกติ = สีตัวอักษร (หรือสีเน้นถ้า tint), เลือกอยู่ = ขาวบนพื้นทึบสีเน้น (ปุ่มและเมนูเหมือนกัน), ใช้ไม่ได้ = เทา."""
    d = ICONS[name]
    ic = QIcon()
    base = _render(d, P["onaccent"] if on_accent else P["tint"] if tint else P["ink"], size)      # on_accent: อยู่บนปุ่มสีเน้น
    white = _render(d, P["onaccent"], size)
    dis = _render(d, P["dis"], size)
    for mode in (QIcon.Normal, QIcon.Active):
        ic.addPixmap(base, mode, QIcon.Off); ic.addPixmap(white, mode, QIcon.On)
    ic.addPixmap(dis, QIcon.Disabled, QIcon.Off); ic.addPixmap(dis, QIcon.Disabled, QIcon.On)
    return ic


def swatch(rgb, size: int = 14) -> QIcon:
    """ช่องสีตัวอย่าง (สีของเอกสาร) มีเส้นกรอบเสมอ: สีที่ใกล้กับพื้นเมนูก็ยังเห็นว่าเป็นช่องสี. None = โปร่งใส (เส้นทแยง)."""
    pm = QPixmap(size * 2, size * 2); pm.fill(Qt.transparent); pm.setDevicePixelRatio(2)
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing); p.setPen(color("sub"))
    if rgb is None:
        p.drawRect(1, 1, size - 3, size - 3); p.drawLine(2, size - 3, size - 3, 2)
    else:
        p.setBrush(QColor.fromRgbF(*rgb)); p.drawRoundedRect(1, 1, size - 3, size - 3, 3, 3)
    p.end()
    return QIcon(pm)


# ---------------------------------------------------------------- หน้าต่าง "เครื่องมือทั้งหมด"
def once_menu(parent) -> QMenu:
    """เมนูคลิกขวา: ปิดแล้วทิ้ง (เดิมค้างใต้หน้าต่างหลักทุกครั้งที่คลิกขวา)."""
    m = QMenu(parent); m.setAttribute(Qt.WA_DeleteOnClose)
    return m


# จุดที่ชื่อไฟล์ยาวๆ ไม่มีเว้นวรรคตัดบรรทัดได้: หลัง _ \ และจุดก่อนนามสกุล, คำติดกันเกิน 24 ตัว (ไม่แตะเลขทศนิยมและภาษาไทย)
_BREAK = re.compile(r"(?<=[_\\])(?=\w)|(?<=\.)(?=[A-Za-z])|(?<=[A-Za-z0-9]{24})(?=[A-Za-z0-9])")


class Rows(QStyledItemDelegate):
    """แถวที่ข้อความยาวหลายบรรทัด (ค้นหา คอมเมนต์ ประวัติ กู้คืน): เห็นครบทุกบรรทัดเสมอ + ช่องติ๊กมีกรอบชัดในธีมมืด.

    Qt ตัดบรรทัดท้ายทิ้งเงียบๆ เพราะ (1) ตอนวาดเดาว่าบรรทัดถัดไปสูงเท่าบรรทัดนี้ — บรรทัดไทยสูงกว่าบรรทัดอังกฤษ
    (2) ความกว้างที่ส่งมาให้คิดความสูง (opt.rect) ไม่เท่ากับที่ใช้วาด. ที่นี่จึงจัดบรรทัดเองด้วยความกว้างที่ใช้วาดจริง."""

    def __init__(self, parent, pad=6):
        super().__init__(parent); self.pad = pad       # pad = ที่ว่างเพิ่มต่อแถว

    def displayText(self, value, locale):
        return _BREAK.sub("\u200b", super().displayText(value, locale))      # เดิมล้นขอบขวาหายไปเงียบๆ

    def sizeHint(self, opt, ix):
        s = super().sizeHint(opt, ix)
        if ix.data(Qt.SizeHintRole) is not None or opt.widget is None:
            return s
        o = QStyleOptionViewItem(opt); self.initStyleOption(o, ix); st = o.widget.style()
        o.rect = QRect(0, 0, o.widget.viewport().width() - 2 * o.widget.spacing(), 9999)
        w = st.subElementRect(QStyle.SE_ItemViewItemText, o, o.widget).width() - 2 * (st.pixelMetric(QStyle.PM_FocusFrameHMargin, o, o.widget) + 1)
        lay, wrap = QTextLayout(o.text, o.font), QTextOption(); wrap.setWrapMode(QTextOption.WordWrap); lay.setTextOption(wrap)
        y = need = last = 0
        lay.beginLayout()
        while (ln := lay.createLine()).isValid():
            ln.setLineWidth(w); need = max(need, y + max(last, ln.height())); y += ln.height(); last = ln.height()
        lay.endLayout()
        return QSize(s.width(), max(st.pixelMetric(QStyle.PM_IndicatorHeight, o, o.widget), math.ceil(need)) + self.pad)

    def paint(self, p, opt, ix):
        super().paint(p, opt, ix)
        if ix.data(Qt.CheckStateRole) is not None:
            o = QStyleOptionViewItem(opt); self.initStyleOption(o, ix)
            r = QRectF(opt.widget.style().subElementRect(QStyle.SE_ItemViewItemCheckIndicator, o, opt.widget)).adjusted(0.5, 0.5, -0.5, -0.5)
            p.save(); p.setRenderHint(QPainter.Antialiasing); p.setPen(QPen(o.palette.text().color(), 1.2)); p.drawRoundedRect(r, 2, 2); p.restore()


class _Digits:
    """พิมพ์หรือวางเลขไทยในช่องตัวเลข (แป้นไทย Shift+เลข) = ได้เลขอารบิก ไม่ใช่กดแล้วเงียบ. ใช้แทน QSpinBox/QDoubleSpinBox ทุกช่อง."""
    def validate(self, text, pos):
        return super().validate(text.translate(DIGITS), pos)


class IntBox(_Digits, QSpinBox):
    pass


class NumBox(_Digits, QDoubleSpinBox):
    pass


class PageBox(IntBox):
    """ช่องเลขหน้าที่แถบล่าง: Enter = typed, คลิกที่อื่น = left, Esc = cancelled.
    ไม่จำกัดค่าสูงสุดที่จำนวนหน้า: ถ้าจำกัด พิมพ์ 15 ในไฟล์ 12 หน้าจะเหลือแค่ 1 แล้วพาไปหน้า 1 เงียบๆ."""
    typed = Signal(int)
    left = Signal(int)
    cancelled = Signal()

    def __init__(self):
        super().__init__(); self.setRange(1, 99999)

    def set_pages(self, n: int):
        """กว้างพอดีกับจำนวนหน้าของไฟล์ (ไม่กว้างตามค่าสูงสุด 5 หลัก)."""
        self.ensurePolished(); self.setFixedWidth(self.sizeHint().width() - (5 - min(5, max(2, len(str(n))))) * self.fontMetrics().horizontalAdvance("9"))

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        if e.reason() != Qt.PopupFocusReason:
            self.left.emit(self.value())

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.interpretText(); self.typed.emit(self.value()); e.accept(); return
        if e.key() == Qt.Key_Escape:
            self.cancelled.emit(); e.accept(); return
        super().keyPressEvent(e)


class StatusLabel(QLabel):
    """ข้อความแถบล่าง (บรรทัดเดียวเสมอ). ยาวเกินที่ = จบด้วย "…" และเอาเมาส์ชี้อ่านเต็มได้ — เดิมขาดกลางคำเงียบๆ
    ผลของคำสั่งและข้อผิดพลาดขึ้นที่นี่ จึงต้องอ่านได้ครบ. text() คืนข้อความเต็มเสมอ."""
    def __init__(self):
        super().__init__()
        self._full = ""
        self.setTextFormat(Qt.PlainText)      # ชื่อไฟล์ที่มี < > ไม่ถูกอ่านเป็น HTML

    def setText(self, t):
        self._full = " ".join(tr(str(t)).split())
        self.updateGeometry()
        self._fit()

    def text(self) -> str:
        return self._full

    def _fit(self):
        shown = self.fontMetrics().elidedText(self._full, Qt.ElideRight, self.contentsRect().width())
        QLabel.setText(self, shown)
        self.setToolTip(self._full if shown != self._full else "")

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()

    def sizeHint(self) -> QSize:
        fm = self.fontMetrics()
        return QSize(fm.horizontalAdvance(self._full) + 6 if self._full else 0, max(super().sizeHint().height(), fm.height()))

    def minimumSizeHint(self) -> QSize:
        return QSize(0, self.fontMetrics().height())


class AllTools(QFrame):
    """ทุกคำสั่งของโปรแกรม (Ctrl+K): 5 คอลัมน์กว้าง-สูงเท่ากัน เห็นครบโดยไม่ต้องเลื่อน, การตั้งค่าโปรแกรมแยกไว้แถบล่าง.
    พิมพ์ค้นหาได้ (Enter = คำสั่งแรกที่มีกรอบ + คำว่า Enter, ↓ = เลื่อนไปเลือกเอง). คลิก = ใช้คำสั่งแล้วปิด.

    columns = [[(ชื่อหมวด, [คำสั่ง]), ...] ต่อคอลัมน์], footer = [(ป้าย, [คำสั่ง]), ...] ต่อแถว.
    more = (ชื่อหมวด, [คำสั่ง]) ที่มีปุ่มอยู่ที่อื่นแล้ว: ปกติไม่แสดง (แผงกระชับเท่าเดิม) แต่พิมพ์ค้นหาแล้วเจอ."""
    ROW_H = 27
    MIN_COL, GAP, PAD = 176, 8, 14

    def __init__(self, parent, columns: list, footer: list = (), more: tuple = ()):
        super().__init__(parent, Qt.Popup)
        self.setObjectName("allTools")
        self.setAttribute(Qt.WA_StyledBackground, True)
        v = QVBoxLayout(self); v.setContentsMargins(self.PAD, 12, self.PAD, 10); v.setSpacing(10)
        head = QHBoxLayout(); head.setSpacing(12)
        t = QLabel(tr("เครื่องมือทั้งหมด")); f = t.font(); f.setPointSizeF(f.pointSizeF() * 1.3); f.setBold(True); t.setFont(f)
        head.addWidget(t)
        self.hint = QLabel(tr("Esc = ปิด • Alt = แถบเมนูแบบเดิม")); self.hint.setObjectName("sub"); head.addWidget(self.hint)
        head.addStretch(1)
        self.find = QLineEdit(); self.find.setObjectName("searchField"); self.find.setFixedWidth(250)
        self.find.setPlaceholderText(tr("ค้นหาเครื่องมือ… (Ctrl+K)")); self.find.setClearButtonEnabled(True)
        self.find.textChanged.connect(self._filter)
        self.find.returnPressed.connect(self._run_first)
        self.find.installEventFilter(self)
        head.addWidget(self.find)
        v.addLayout(head)
        self.body = QWidget(); self.body.setObjectName("allBody")
        self.grid = QGridLayout(self.body); self.grid.setContentsMargins(0, 0, 0, 0); self.grid.setSpacing(self.GAP)
        self.cards, self.parts, self.chips = [], [], []      # การ์ด 1 ใบ = 1 คอลัมน์; parts = (ป้ายหมวด, [ปุ่ม])
        for col in columns:
            card = QFrame(self.body); card.setObjectName("toolCard")      # ต้องมี parent: ไม่งั้นตอนสั่งแสดงจะเป็นหน้าต่างแยก แย่งโฟกัส แผงปิดเอง
            bl = QVBoxLayout(card); bl.setContentsMargins(6, 7, 6, 7); bl.setSpacing(0)
            for n, (title, acts) in enumerate(col):
                lab = QLabel(tr(title)); lab.setObjectName("grpTitle"); lab.setFixedHeight(self.ROW_H if n else self.ROW_H - 3); lab.setContentsMargins(8, 0, 0, 2)
                bl.addWidget(lab); self.parts.append((lab, [self._item(a, bl) for a in acts]))
            bl.addStretch(1); self.cards.append((card, [b for _l, bs in self.parts[-len(col):] for b in bs]))
        self.more = []                                       # เหมือน cards แต่ขึ้นเฉพาะตอนค้นหา
        if more:
            card = QFrame(self.body); card.setObjectName("toolCard"); card.hide(); bl = QVBoxLayout(card); bl.setContentsMargins(6, 7, 6, 7); bl.setSpacing(0)
            lab = QLabel(tr(more[0])); lab.setObjectName("grpTitle"); lab.setFixedHeight(self.ROW_H - 3); lab.setContentsMargins(8, 0, 0, 2); bl.addWidget(lab)
            self.more = [(card, lab, [self._item(a, bl, keep=False) for a in more[1]])]; bl.addStretch(1)
        self.none = QLabel(tr("ไม่พบเครื่องมือที่ค้นหา"), self); self.none.setObjectName("sub"); self.none.setAlignment(Qt.AlignCenter); self.none.hide()
        sc = QScrollArea(); sc.setObjectName("allScroll"); sc.setWidget(self.body); sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame); sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); self.scroll = sc
        v.addWidget(sc, 1); v.addWidget(self.none)
        self.foot = QWidget(); self.foot_rows = QVBoxLayout(self.foot); self.foot_rows.setContentsMargins(0, 0, 0, 0); self.foot_rows.setSpacing(5)
        self.foot_groups = []                                # [[กลุ่ม, ...] ต่อแถว] กลุ่ม = ป้าย + ปุ่ม
        for row in footer:
            self.foot_groups.append([])
            for title, acts in row:
                g = QWidget(self.foot); h = QHBoxLayout(g); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(5)
                lab = QLabel(tr(title)); lab.setObjectName("grpTitle"); lab.setContentsMargins(8, 0, 6, 0); h.addWidget(lab)
                self.parts.append((lab, [self._item(a, h, chip=True) for a in acts])); self.foot_groups[-1].append((g, lab))
        self.line = QFrame(); self.line.setObjectName("toolSep"); self.line.setFixedHeight(1)
        v.addWidget(self.line); v.addWidget(self.foot)
        self.line.setVisible(bool(footer)); self.foot.setVisible(bool(footer))
        self._ncols, self._first = 0, None
        self.area = None                                # พื้นที่จอที่ใช้ได้ (เทสต์กำหนดเอง)

    def _items(self) -> list:
        return [b for b, _a in self.chips] + [b for _c, _l, bs in self.more for b in bs]

    def _item(self, a, lay, chip=False, keep=True):
        b = _ToolItem(a, self.ROW_H, chip)
        b.clicked.connect(lambda _=False, a=a: (self.close(), a.trigger()))
        lay.addWidget(b)
        if keep:
            self.chips.append((b, a))
        return b

    def _arrange_foot(self, room: int) -> int:
        """จัดแถบล่าง: ตามแถวที่กำหนด หรือกลุ่มละแถวเมื่อจอแคบ. ป้ายต้นแถวกว้างเท่ากัน ปุ่มจึงเริ่มแนวเดียวกัน. คืนความกว้างที่ใช้."""
        def width(row):
            return sum(g.sizeHint().width() for g, _l in row) + 14 * (len(row) - 1)
        for row in self.foot_groups:
            for _g, lab in row:
                lab.setMinimumWidth(0)
        rows = self.foot_groups
        if max([width(r) for r in rows] + [0]) + 30 > room:
            rows = [[x] for r in rows for x in r]
        first = max([r[0][1].sizeHint().width() for r in rows] + [0])
        while self.foot_rows.count():
            self.foot_rows.takeAt(0).layout().deleteLater()
        for r in rows:
            r[0][1].setMinimumWidth(first)
            h = QHBoxLayout(); h.setSpacing(14); self.foot_rows.addLayout(h)
            for g, _l in r:
                h.addWidget(g)
            h.addStretch(1)
        return max([width(r) for r in rows] + [0])

    def _arrange(self):
        """วางการ์ดที่มีของเหลืออยู่ต่อกันจากซ้าย."""
        while self.grid.count():
            self.grid.takeAt(0)
        n = 0
        for card, bs in self.cards + [(c, bs) for c, _l, bs in self.more]:
            on = any(not b.isHidden() for b in bs); card.setVisible(on)
            if on:
                self.grid.addWidget(card, n // self._ncols, n % self._ncols); n += 1
        self.grid.setRowStretch(max(0, (n - 1) // self._ncols) + 1, 0)

    def _filter(self, text: str):
        q = " ".join(text.split()).lower()
        name = lambda b: q in b.label.lower() or q in b.action_.text().lower()
        extra = [(lab, bs) for _c, lab, bs in self.more]; parts = self.parts + extra      # extra: ชื่อหมวดไม่นับ ไม่งั้นค้น "แท็บ" ได้ทั้งหมวด
        hits = {b for lab, bs in self.parts for b in bs if not q or name(b) or q in lab.text().lower()} | {b for _l, bs in extra for b in bs if q and name(b)}
        if not hits:                                   # ไม่มีชื่อไหนตรง ค่อยดูคำอธิบาย (ไม่งั้นได้คำสั่งที่ไม่เกี่ยวปนมา)
            hits = {b for b in self._items() if q in b.action_.toolTip().lower()}
        for lab, bs in parts:
            for b in bs:
                b.setVisible(b in hits)
            lab.setVisible(any(b in hits for b in bs))
        self._arrange()
        shown = [b for b in self._items() if not b.isHidden()]
        # ชื่อขึ้นต้นด้วยคำที่พิมพ์มาก่อน แล้วค่อยชื่อที่มีคำนั้น แล้วค่อยคำอธิบาย
        rank = lambda b: (0 if b.label.lower().startswith(q) else 1 if q in b.label.lower() else 2) + 3 * b.chip      # การตั้งค่าไว้หลังเครื่องมือ
        self._first = min((b for b in shown if b.isEnabled()), key=rank, default=None) if q else None
        for b in self._items():
            b.mark(b is self._first)
        self.none.setVisible(not shown)

    def _run_first(self):
        if self._first is not None:
            self._first.click()

    def eventFilter(self, obj, e):
        if obj is self.find and e.type() == QEvent.KeyPress and e.key() == Qt.Key_Down:
            b = self._first or next((b for b in self._items() if not b.isHidden() and b.isEnabled()), None)
            if b is not None:
                b.setFocus(Qt.TabFocusReason)
            return True
        return super().eventFilter(obj, e)

    def popup(self, anchor: QWidget | None = None):
        scrn = (anchor.screen() if anchor is not None else None) or QGuiApplication.primaryScreen()
        scr = self.area or scrn.availableGeometry()
        for b in self._items():
            b.sync()
        room, bar = scr.width() - 20 - 2 * self.PAD - 2, self.scroll.verticalScrollBar().sizeHint().width() + 4
        n = max(1, len(self.cards))
        while n > 1 and (room - (n - 1) * self.GAP) // n < self.MIN_COL:      # จอแคบมาก: ลดคอลัมน์ (เลื่อนลงได้)
            n -= 1
        if n < len(self.cards) or scr.height() < 520:                         # ต้องมีแถบเลื่อน: เผื่อที่ไว้ ไม่ให้ทับคอลัมน์ขวา
            room -= bar
        self._ncols = n
        need = max([b.need_width() for _c, bs in self.cards for b in bs] + [0]) + 12
        col = max(self.MIN_COL, min(need, (room - (n - 1) * self.GAP) // n))
        for card in [c for c, _bs in self.cards] + [c for c, _l, _bs in self.more]:
            card.setFixedWidth(col)
        self.find.clear(); self._filter("")
        hs = [card.sizeHint().height() for card, _bs in self.cards]                 # สูงพอดีการ์ดที่สูงสุดของแต่ละแถว
        rows = [max(hs[i:i + n]) for i in range(0, len(hs), n)]
        fw = self._arrange_foot(room); edge = 2 * self.PAD + 2          # +2 = เส้นขอบหน้าต่าง
        w = n * col + (n - 1) * self.GAP + edge
        self.foot.updateGeometry(); self.foot_rows.activate(); self.layout().activate()            # จอเปลี่ยน: ขนาดขั้นต่ำเดิมต้องไม่ค้าง
        m = self.layout().contentsMargins(); sp = self.layout().spacing()
        rest = m.top() + m.bottom() + max(self.find.sizeHint().height(), self.hint.sizeHint().height()) + sp + 2
        if self.foot.isVisibleTo(self):
            rest += self.foot.sizeHint().height() + 1 + 2 * sp
        need_h = sum(rows) + (len(rows) - 1) * self.GAP + rest
        h = min(need_h, scr.height() - 20)
        if h < need_h:
            w += bar
        w = min(max(w, fw + edge), scr.width() - 20)
        self.resize(w, h)                          # ค้นหาแล้วหน้าต่างไม่กระโดด
        self.grid.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        if anchor is not None:
            win = anchor.window(); c = win.mapToGlobal(QPoint(win.width() // 2, 0)).x()      # กลางหน้าต่างโปรแกรม ใต้แถบเครื่องมือ
            y = anchor.mapToGlobal(QPoint(0, anchor.height() + 6)).y()
            self.move(max(scr.left() + 10, min(c - w // 2, scr.right() - w - 10)), max(scr.top() + 10, min(y, scr.bottom() - h - 10)))
        self.show(); self.find.setFocus()


class _ToolItem(QToolButton):
    """แถวคำสั่งใน 'เครื่องมือทั้งหมด': ไอคอน + ชื่อ, คีย์ลัดชิดขวา, ที่เลือกอยู่มี ✓ (ไม่ใช้สีอย่างเดียว).
    chip = ปุ่มสั้นในแถบล่าง (ไม่มีไอคอน กว้างตามชื่อ)."""

    def __init__(self, action, h, chip=False):
        super().__init__()
        self.action_, self.chip, self.first = action, chip, False
        self.label = tr(action.text()).replace("&", "").rstrip("…")     # แปลก่อนตัด "…" (คำแปลผูกกับชื่อเต็ม)
        self.setToolButtonStyle(Qt.ToolButtonTextOnly if chip else Qt.ToolButtonTextBesideIcon)
        self.setIconSize(QSize(0, 0) if chip else QSize(20, 16))      # 20: เว้นช่องไฟระหว่างไอคอนกับชื่อ
        self.setFixedHeight(h - 1 if chip else h)
        self.setSizePolicy(QSizePolicy.Fixed if chip else QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setToolTip(action.toolTip())
        self.setCheckable(action.isCheckable())
        if chip:
            self.setProperty("chip", True)
        sc = action.shortcut().toString(QKeySequence.NativeText) if action.shortcut() else ""
        self.shortcut_text = sc

    def sync(self):
        a = self.action_
        on = a.isCheckable() and a.isChecked()
        self.setEnabled(a.isEnabled()); self.setChecked(on)
        if self.chip:
            self.setFixedWidth(self.need_width())
        else:
            name = a.property("toolIcon")              # แถบบนใช้ไอคอนสีเน้น แต่ในแผงนี้ทุกตัวสีเดียวกัน
            ic = icon(name, 16) if name else a.icon()
            if ic.isNull():                            # ไม่มีไอคอน → เว้นช่องให้ชื่อตรงแนวเดียวกัน
                pm = QPixmap(16, 16); pm.fill(Qt.transparent); ic = QIcon(pm)
            self.setIcon(ic)
        self._fit()

    def mark(self, on: bool):
        """คำสั่งที่กด Enter แล้วจะทำงาน: กรอบ + คำว่า 'Enter' แทนคีย์ลัด."""
        if on != self.first:
            self.first = on
            if self.chip:
                self.setFixedWidth(self.need_width())
            self._fit(); self.setProperty("first", on); self.style().unpolish(self); self.style().polish(self); self.update()

    def right_text(self) -> str:
        return "" if self.chip else "Enter ↵" if self.first else self.shortcut_text      # ปุ่มแถบล่าง: คีย์ลัดอยู่ใน tooltip

    def full_text(self, checked: bool) -> str:
        return ("✓ " if checked else "") + self.label + ("  ↵ Enter" if self.chip and self.first else "")

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.click(); return
        super().keyPressEvent(e)

    def _sc_font(self):
        f = QFont(self.font()); f.setBold(False); f.setPointSizeF(max(7.0, f.pointSizeF() * 0.85))
        return f

    def _side(self) -> int:
        """พื้นที่ที่ไม่ใช่ชื่อ: ขอบ + ไอคอน ทางซ้าย และคีย์ลัด + ช่องว่างคั่น ทางขวา."""
        sc = QFontMetrics(self._sc_font()).horizontalAdvance(self.right_text()) + 8 + 10 if self.right_text() else 8
        return 9 + self.iconSize().width() + 8 + sc

    def _text_font(self):
        f = QFont(self.font()); f.setBold(self.isCheckable())      # ที่เลือกอยู่เป็นตัวหนา: เผื่อไว้เลย ความกว้างไม่กระโดด
        return f

    def need_width(self) -> int:
        """ความกว้างที่ชื่อ (+ ✓) กับคีย์ลัดไม่ชนกัน."""
        self.ensurePolished()
        t = self.full_text(self.isCheckable())
        return QFontMetrics(self._text_font()).horizontalAdvance(t) + self._side() + 4

    def _fit(self):
        """จอแคบจนไม่พอ: ย่อชื่อด้วย "…" แทนการทับคีย์ลัด."""
        t = self.full_text(self.isCheckable() and self.isChecked())
        room = self.width() - self._side()
        t = QFontMetrics(self._text_font()).elidedText(t, Qt.ElideRight, room) if room > 40 else t
        if t != self.text():
            self.setText(t)

    def resizeEvent(self, e):
        super().resizeEvent(e); self._fit()

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.right_text():
            p = QPainter(self)
            p.setFont(self._sc_font())
            p.setPen(color("onaccent" if self.isChecked() and not self.chip else "sub" if self.isEnabled() else "dis"))
            p.drawText(self.rect().adjusted(0, 0, -8, 0), Qt.AlignRight | Qt.AlignVCenter, self.right_text())
            p.end()


class EdgeTab(QAbstractButton):
    """แถบตั้งที่ขอบหน้าต่าง (ตอนพับแผงเข้าขอบ): ลูกศร + ชื่อแผงเขียนแนวตั้ง — กดเพื่อกางแผงออก."""

    def __init__(self, text: str):
        super().__init__()
        self.setText(tr(text)); self.setCursor(Qt.PointingHandCursor)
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


class WrapLabel(QLabel):
    """ข้อความหลายบรรทัดในการ์ดของแผงขวา: จองความสูงครบทุกบรรทัดเอง
    (Qt คิดความสูงการ์ดจากความกว้างของทั้งแผง ข้อความที่ขึ้นบรรทัดใหม่จึงแย่งที่ ช่องอื่นในการ์ดถูกบีบจนตัวหนังสือขาด)."""

    def __init__(self, text: str = ""):
        super().__init__(text)
        self.setWordWrap(True)

    def setText(self, t):
        super().setText(t); self._fit()

    def resizeEvent(self, e):
        super().resizeEvent(e); self._fit()

    def _fit(self):
        self.setMinimumHeight(0)            # ค่าเก่าค้างอยู่ = ข้อความสั้นลงแล้วยังเหลือช่องว่าง
        self.setMinimumHeight(max(0, self.heightForWidth(self.width())))


def build_inspector(frame: QWidget, title: str, subtitle: str, font_box, font_label, size_box, style_row,
                    ck_push, ck_fit, status, hint, b_del, b_no, b_ok) -> None:
    """จัดวางตัวควบคุมการแก้ข้อความเป็นแผงแนวตั้งแบบ iOS (การ์ดเป็นกลุ่ม)."""
    frame.setObjectName("inspector")
    frame.setAttribute(Qt.WA_StyledBackground, True)
    v = QVBoxLayout(frame); v.setContentsMargins(16, 14, 16, 16); v.setSpacing(12)
    t = QLabel(tr(title)); t.setObjectName("inspTitle")
    f = t.font(); f.setPointSizeF(f.pointSizeF() * 1.5); t.setFont(f)
    v.addWidget(t)
    s = QLabel(tr(subtitle)); s.setObjectName("sub"); s.setWordWrap(True); v.addWidget(s)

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
        self.title.setText(tr(title)); self.detail.setText(tr(detail))
        self.set_progress(0)
        self._place(); self.show(); self.raise_(); self.spin.start()

    def set_progress(self, pct: float, detail: str | None = None, estimated: bool = False):
        pct = max(0.0, min(100.0, pct))
        self.pct.setText(f"{'~' if estimated else ''}{pct:.0f}%")
        self.pct.setToolTip(tr("ประมาณจากเวลาที่ใช้ครั้งก่อน (Tesseract ไม่รายงานความคืบหน้าภายในหน้า)") if estimated else "")
        self.bar.setValue(int(pct * 10))
        if detail is not None:
            self.detail.setText(tr(detail))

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
