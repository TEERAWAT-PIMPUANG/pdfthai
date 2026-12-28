"""เครื่องพิมพ์ของ Windows: รายชื่อ (ขึ้นทันที) และการติดต่อเครื่องพิมพ์ (อาจช้าเป็นนาที จึงทำในเธรดเสมอ).

"เปิด" เครื่องพิมพ์ในวงแลน = Windows ต้องคุยกับเครื่องที่แชร์เครื่องพิมพ์นั้น ถ้าเครื่องนั้นปิดหรือเลิกใช้แล้ว Windows รอจนหมดเวลา.
ห้ามใช้ในเธรดหลัก (วัดบน Windows จริง: tests/ci_printer_wait_check.py, LESSONS 0.6.99):
- QPrinterInfo.availablePrinters() เปิด**ทุกตัว**ที่ลงไว้; QPrinter() เปล่าๆ เปิดตัวค่าเริ่มต้นสิบกว่าครั้ง
- QPrinterInfo.defaultPrinterName(): เครื่องที่ไม่มีค่าเริ่มต้น Windows เปิดทุกตัวเพื่อเลือกให้
"""
from __future__ import annotations

import ctypes
import sys

from PySide6.QtCore import QThread, Signal
from PySide6.QtPrintSupport import QPrinter, QPrinterInfo
from shiboken6 import isValid

from . import background

OFFLINE = "offline"          # ติดต่อระบบพิมพ์ได้ แต่ Windows บอกว่าตัวเครื่องพิมพ์ไม่ได้ต่ออยู่ (งานรอในคิวได้)


def names() -> tuple[list[str], str]:
    """(ชื่อเครื่องพิมพ์ทั้งหมด, ชื่อตัวค่าเริ่มต้น หรือ "" ถ้ายังไม่ได้ตั้ง). อ่านสิ่งที่ Windows จดไว้ในเครื่องนี้ ไม่ติดต่อเครื่องพิมพ์."""
    all_ = list(QPrinterInfo.availablePrinterNames()); first = _default()
    return all_, first if first in all_ else ""


def _default() -> str:
    if sys.platform != "win32":
        return QPrinterInfo.defaultPrinterName()
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows NT\CurrentVersion\Windows") as k:
            return str(winreg.QueryValueEx(k, "Device")[0]).rsplit(",", 2)[0]          # "ชื่อ,winspool,พอร์ต"
    except OSError:
        return ""


def open_printer(name: str) -> QPrinter | None:
    """เปิดเครื่องพิมพ์ตัวนี้ตัวเดียว (เธรดหลัก หลังตัวนี้ตอบแล้ว). None = เปิดไม่ได้."""
    p = QPrinter(QPrinterInfo.printerInfo(name), QPrinter.HighResolution)
    return p if p.isValid() and p.printerName() == name else None


def pick() -> str:
    """ให้ Windows เลือกเครื่องพิมพ์ค่าเริ่มต้น (ในเธรด: Windows ลองเปิดทีละตัว)."""
    if sys.platform != "win32":
        return QPrinterInfo.defaultPrinterName()
    ask_, n = ctypes.WinDLL("winspool.drv").GetDefaultPrinterW, ctypes.c_uint32()      # ctypes ปล่อยให้หน้าต่างทำงานต่อระหว่างรอแน่นอน
    ask_(None, ctypes.byref(n)); buf = ctypes.create_unicode_buffer(max(n.value, 1))
    return buf.value if ask_(buf, ctypes.byref(n)) else ""


def knock(name: str) -> str:
    """ลองเปิดเครื่องพิมพ์ด้วยคำสั่งชุดเดียวกับที่ Qt จะใช้ (รอจนตอบหรือหมดเวลา). คืน "" = ใช้ได้, OFFLINE, หรือรหัสข้อผิดพลาดของ Windows.
    ผลพลอยได้: ไดรเวอร์ถูกโหลดแล้ว ตอนกดพิมพ์จริงจึงเร็ว."""
    if sys.platform != "win32":
        return ""
    from ctypes import wintypes as w
    spool, gdi = ctypes.WinDLL("winspool.drv", use_last_error=True), ctypes.WinDLL("gdi32", use_last_error=True)
    spool.OpenPrinterW.argtypes = [w.LPWSTR, ctypes.POINTER(w.HANDLE), ctypes.c_void_p]
    spool.GetPrinterW.argtypes = [w.HANDLE, w.DWORD, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD)]
    spool.ClosePrinter.argtypes = [w.HANDLE]
    gdi.CreateDCW.argtypes = [w.LPCWSTR, w.LPCWSTR, w.LPCWSTR, ctypes.c_void_p]; gdi.CreateDCW.restype = w.HDC
    gdi.DeleteDC.argtypes = [w.HDC]
    code = lambda: str(ctypes.get_last_error() or "?")
    h, n = w.HANDLE(), w.DWORD()
    if not spool.OpenPrinterW(name, ctypes.byref(h), None):
        return code()
    try:
        spool.GetPrinterW(h, 2, None, 0, ctypes.byref(n)); buf = ctypes.create_string_buffer(max(n.value, 1))
        if not n.value or not spool.GetPrinterW(h, 2, buf, n, ctypes.byref(n)):
            return code()
        com = ctypes.WinDLL("ole32"); mine = com.CoInitializeEx(None, 2) in (0, 1)       # ไดรเวอร์บางตัวต้องใช้ COM เหมือนเธรดหลัก
        try:
            dc = gdi.CreateDCW(None, name, None, None)        # แค่โหลดไดรเวอร์รอไว้: ไม่สำเร็จก็ไม่ใช่ว่าติดต่อไม่ได้
            if dc:
                gdi.DeleteDC(dc)
        finally:
            if mine:
                com.CoUninitialize()
        at = 13 * ctypes.sizeof(ctypes.c_void_p)              # PRINTER_INFO_2: ตัวชี้ 13 ตัว แล้วตามด้วย Attributes ... Status
        flags, status = (w.DWORD.from_buffer(buf, at + k).value for k in (0, 20))
        return OFFLINE if flags & 0x400 or status & 0x80 else ""        # ATTRIBUTE_WORK_OFFLINE, STATUS_OFFLINE
    finally:
        spool.ClosePrinter(h)


class _Knock(QThread):
    """name = "" : ให้ Windows เลือกค่าเริ่มต้นให้ (ตอบเป็นชื่อเครื่องพิมพ์)."""
    answered = Signal(str, str)      # ชื่อ, ผลของ knock()

    def __init__(self, name: str):
        super().__init__(); self.name, self.why = name, None

    def run(self):
        try:
            why = knock(self.name) if self.name else pick()
        except Exception as e:
            why = type(e).__name__ if self.name else ""
        self.why = why; self.answered.emit(self.name, why)


_asked: dict[str, _Knock] = {}


def ask(name: str, slot) -> None:
    """ติดต่อเครื่องพิมพ์ในเธรด (ชื่อว่าง = ให้ Windows เลือกให้) แล้วเรียก slot(ชื่อ, ผล). ตัวที่ยังไม่ตอบจากครั้งก่อน: รอคำตอบเดิม ไม่เปิดเธรดซ้อน."""
    k = _asked.get(name)
    if k is not None and isValid(k) and k.isRunning() and k.why is None:
        k.answered.connect(slot)
        if k.why is None:                # ยังไม่ตอบจริง: คำตอบจะมาทาง slot แน่นอน
            return
        k.answered.disconnect(slot)
    k = _asked[name] = _Knock(name); k.answered.connect(slot); background.run(k)
