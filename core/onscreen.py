"""แถบชื่อหน้าต่าง (ลากย้าย, พับ, ย่อ/ขยาย, ปิด) ต้องอยู่ในจอเสมอ — หน้าต่างหลักทุกแบบใช้ตัวนี้.

ต้นเหตุเดิม: setGeometry() ของ Qt นับเฉพาะเนื้อใน ไม่รวมแถบชื่อ. ตั้งเท่าพื้นที่จอพอดี = แถบชื่ออยู่เหนือขอบจอทันทีที่ออกจากเต็มจอ.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QRect, Qt, QTimer
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import QApplication, QMainWindow

WIDTH, HEIGHT = 1400, 900     # ขนาดที่ใช้สบายเมื่อจอพอ
GRIP = 120                    # เห็นแถบชื่อกว้างเท่านี้ขึ้นไป = ลากได้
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
    ok = any(s.height() >= bar.height() - 8 and s.height() > 0 and s.width() >= min(GRIP, bar.width()) for s in seen)
    if ok and frame.width() <= max(av.width() for av in screens) + EDGE and frame.height() <= max(av.height() for av in screens) + EDGE:
        return None
    left, top = inner.x() - frame.x(), inner.y() - frame.y()
    right, bottom = frame.right() - inner.right(), frame.bottom() - inner.bottom()
    room, fit = home.adjusted(left, top, -right, -bottom), roomy(home)
    w = inner.width() if inner.width() <= room.width() else fit.width()
    h = inner.height() if inner.height() <= room.height() else fit.height()
    return QRect(max(room.x(), min(inner.x(), room.right() + 1 - w)), max(room.y(), min(inner.y(), room.bottom() + 1 - h)), w, h)


def keep_title(w) -> None:
    scr = w.screen()
    if not w.isVisible() or w.windowState() & BIG or scr is None:
        return
    to = placed(w.frameGeometry(), w.geometry(), [s.availableGeometry() for s in QGuiApplication.screens()], scr.availableGeometry())
    if to is not None:
        w.setGeometry(to)


class _Guard(QObject):
    """ตรวจหลังเปิด/ออกจากเต็มจอ/ออกจากพับ. ไม่ตรวจระหว่างลาก: Windows ดูแลเองและไม่แย่งเมาส์จากผู้ใช้."""

    def __init__(self, w):
        super().__init__(w)
        self.timer = QTimer(self, singleShot=True, interval=60)
        self.timer.timeout.connect(self._check)
        w.installEventFilter(self)

    def eventFilter(self, _w, e):
        if e.type() in (QEvent.Show, QEvent.WindowStateChange):
            self.timer.start()
        return False

    def _check(self):
        keep_title(self.parent())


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
