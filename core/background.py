"""งานในเธรดที่อาจค้างนาน (เครือข่าย เครื่องพิมพ์): ถือเธรดไว้จนมันจบเอง ไม่ว่าเจ้าของจะถูกปิดไปแล้วหรือไม่."""
from __future__ import annotations

from PySide6.QtCore import QThread, QTimer
from shiboken6 import isValid

THREADS: list = []         # thread ที่ยังทำงานอยู่


def reap():
    THREADS[:] = [t for t in THREADS if isValid(t) and t.isRunning()]


def run(t: QThread) -> QThread:
    """เริ่ม thread และถือไว้จนมันจบเอง: ถ้าเจ้าของ (แท็บ หน้าต่าง กล่อง) ถูกทิ้งตอน thread ยังทำงาน โปรแกรมทั้งตัวล้มทันที."""
    reap(); THREADS.append(t)
    t.finished.connect(lambda: QTimer.singleShot(100, reap))
    t.start()
    return t


def left(ms: int = 2000) -> bool:
    """ก่อนจบโปรแกรม: รอสั้นๆ แล้วบอกว่ายังมี thread ค้างไหม (เช่นตรวจอัปเดตตอนเน็ตช้า)."""
    return any(isValid(t) and t.isRunning() and not t.wait(ms) for t in THREADS)
