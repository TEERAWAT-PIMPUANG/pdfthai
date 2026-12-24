"""แถบชื่อหน้าต่าง (ลากย้าย, พับ, ย่อ/ขยาย, ปิด) ต้องอยู่ในจอเสมอ — หน้าต่างหลักทุกแบบใช้ตัวนี้.

ต้นเหตุเดิม: setGeometry() ของ Qt นับเฉพาะเนื้อใน ไม่รวมแถบชื่อ. ตั้งเท่าพื้นที่จอพอดี = แถบชื่ออยู่เหนือขอบจอทันทีที่ออกจากเต็มจอ.
"""
from __future__ import annotations

import sys

from PySide6.QtCore import QEvent, QObject, QRect, Qt, QTimer
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import QApplication, QMainWindow

WIDTH, HEIGHT = 1400, 900     # ขนาดที่ใช้สบายเมื่อจอพอ
GRIP = 120                    # เห็นแถบชื่อกว้างเท่านี้ขึ้นไป = ลากได้
WATCH = True                  # เทสต์อื่นปิดไว้: จอจำลองเล็กกว่าหน้าต่างที่ทดสอบ
EDGE = 24                     # Windows นับขอบโปร่งใสรอบหน้าต่างด้วย (หน้าต่างที่ชิดครึ่งจอจึงใหญ่กว่าจอเล็กน้อย)
BIG = Qt.WindowMinimized | Qt.WindowMaximized | Qt.WindowFullScreen


def roomy(av: QRect) -> QRect:
    """เนื้อในของหน้าต่างขนาดปกติที่เหลือที่ให้แถบชื่อและขอบรอบด้านเสมอ."""
    w, h = min(WIDTH, int(av.width() * 0.9)), min(HEIGHT, int(av.height() * 0.85))
    return QRect(av.x() + (av.width() - w) // 2, av.y() + (av.height() - h) // 2, w, h)


def open_window(w) -> None:
    """เปิดหน้าต่างแรก. จอเล็กหรือสเกล 125-150% = เต็มจอ โดยขนาดปกติที่จำไว้ (ตอนกดย่อ) ต้องเล็กกว่าจอ."""
    scr = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
    if scr is None:
        w.show(); return
    av = scr.availableGeometry()
    w.setGeometry(roomy(av))
    w.showMaximized() if WIDTH > av.width() - 40 or HEIGHT > av.height() - 60 else w.show()


def like(w, other) -> None:
    """ให้ w ใช้ขนาดและตำแหน่งปกติเหมือนอีกหน้าต่าง (อีกหน้าต่างเต็มจออยู่ = ขนาดก่อนขยาย ไม่ใช่ขนาดเต็มจอ)."""
    w.setGeometry(other.normalGeometry() if other.windowState() & BIG else other.geometry())


def unfold(w) -> None:
    """เปิดหน้าต่างที่พับอยู่ให้กลับเป็นแบบเดิม: เดิมเต็มจอต้องเต็มจอ (showNormal() เลิกเต็มจอไปด้วย)."""
    if w.isMinimized():
        w.setWindowState(w.windowState() & ~Qt.WindowMinimized)


def placed(frame: QRect, inner: QRect, screens: list, home: QRect) -> QRect | None:
    """เนื้อในตำแหน่งใหม่เมื่อแถบชื่อใช้ไม่ได้ (None = ใช้ได้อยู่แล้ว ไม่ขยับ). screens = พื้นที่ใช้งานของทุกจอ, home = จอของหน้าต่างนี้."""
    bar = QRect(frame.x(), frame.y(), frame.width(), max(inner.y() - frame.y(), 1))
    seen = [av.intersected(bar) for av in screens]
    seen = [s for s in seen if s.height() >= max(bar.height() - 8, 1)]
    wide = sum(av.width() for av in screens if av.top() <= bar.bottom() and bar.top() <= av.bottom())      # กางข้ามหลายจอได้ ไม่ใช่ล้นจอ
    tall = sum(av.height() for av in screens if av.left() <= frame.right() and frame.left() <= av.right())
    if sum(s.width() for s in seen) >= min(GRIP, bar.width()) and frame.width() <= wide + EDGE and frame.height() <= tall + EDGE:
        return None
    left, top = inner.x() - frame.x(), inner.y() - frame.y()
    right, bottom = frame.right() - inner.right(), frame.bottom() - inner.bottom()
    room, fit = home.adjusted(left, top, -right, -bottom), roomy(home)
    w = inner.width() if inner.width() <= room.width() else fit.width()
    h = inner.height() if inner.height() <= room.height() else fit.height()
    return QRect(max(room.x(), min(inner.x(), room.right() + 1 - w)), max(room.y(), min(inner.y(), room.bottom() + 1 - h)), w, h)


def keep_title(w) -> None:
    scr = w.screen()
    if not WATCH or not w.isVisible() or w.windowState() & BIG or scr is None:
        return
    av, was = scr.availableGeometry(), w.geometry()
    to = placed(w.frameGeometry(), was, [s.availableGeometry() for s in QGuiApplication.screens()], av)
    if to is None or to == was:
        return
    full = was.width() >= av.width() - EDGE and was.height() >= av.height() - EDGE       # กางเท่าจออยู่ = ผู้ใช้ใช้แบบเต็มจอ: เต็มจอจริงที่มีแถบชื่อ
    w.setGeometry(roomy(av) if full else to)
    if full:
        w.showMaximized()


def _held() -> bool:
    """กดปุ่มเมาส์ค้างอยู่ (กำลังลากหรือยืดหน้าต่าง — Qt ไม่เห็นปุ่มที่กดบนแถบชื่อ ต้องถาม Windows)."""
    if sys.platform != "win32":
        return False
    import ctypes
    return any(ctypes.windll.user32.GetAsyncKeyState(k) & 0x8000 for k in (1, 2))


class _Guard(QObject):
    """ตรวจทุกครั้งที่หน้าต่างเปิด ขยับ เปลี่ยนขนาด หรือออกจากเต็มจอ/พับ ไม่ว่าใครเป็นคนสั่ง (Windows, จอดับ, ถอดจอ). ลากอยู่ = รอปล่อยเมาส์ก่อน."""

    def __init__(self, w):
        super().__init__(w)
        self.timer = QTimer(self, singleShot=True, interval=120)
        self.timer.timeout.connect(self._check)
        w.installEventFilter(self)

    def eventFilter(self, _w, e):
        if e.type() in (QEvent.Show, QEvent.WindowStateChange, QEvent.Move, QEvent.Resize):
            self.timer.start()
        return False

    def _check(self):
        self.timer.start() if _held() else keep_title(self.parent())


_SCREENS: list = []


def guard(w) -> None:
    """เรียกครั้งเดียวตอนสร้างหน้าต่าง."""
    _Guard(w)
    app = QGuiApplication.instance()
    if not _SCREENS and app is not None:          # ถอดจอ เปลี่ยนความละเอียด/สเกล ต่อ Remote Desktop
        _SCREENS.append(app)
        later = lambda *_: QTimer.singleShot(500, lambda: [keep_title(x) for x in QApplication.topLevelWidgets() if isinstance(x, QMainWindow)])
        watch = lambda s: s.availableGeometryChanged.connect(later)
        app.screenRemoved.connect(later); app.primaryScreenChanged.connect(later); app.screenAdded.connect(watch)
        for s in app.screens():
            watch(s)
