"""คีย์ลัดที่เป็นเครื่องหมาย (= - [ ]) บนแป้นพิมพ์ไทย.
Windows ส่งปุ่ม = ของแป้นไทยมาเป็น 'ช' และ - เป็น 'ข'. Qt เผื่อไว้เฉพาะปุ่ม A-Z กับ 0-9 (Ctrl+S ใช้ได้ทุกภาษา) แต่ไม่เผื่อปุ่มเครื่องหมาย:
Ctrl+= / Ctrl+- / Ctrl+] / Ctrl+[ จึงเงียบ. ดูจากตัวอักษรที่ส่งมาไม่พอ (วัดบน Windows จริง: Ctrl+Shift+- มาเป็น '_', Ctrl+[ มาเป็น '%')
จึงดูรหัสปุ่มจริง แล้วถาม Windows ว่าปุ่มนั้นบนแป้นที่ใช้อยู่พิมพ์ตัวละตินหรือไม่. ตรวจกับปุ่มจริง: tests/ci_keys_check.py"""
import ctypes
import sys

from PySide6.QtCore import QKeyCombination, Qt
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication

SIGNS = {0xBB: Qt.Key_Equal, 0xBD: Qt.Key_Minus, 0xDB: Qt.Key_BracketLeft, 0xDD: Qt.Key_BracketRight}      # VK_OEM_PLUS / MINUS / 4 / 6
_user = None


def _prints(vk: int) -> int:
    """รหัสตัวอักษรที่ปุ่มนี้พิมพ์ได้บนแป้นที่ใช้อยู่ (0 = ไม่รู้ / ไม่ใช่ Windows). ปุ่มเน้นเสียงของแป้นยุโรปได้ค่าเกิน 0x80000000."""
    global _user
    if sys.platform != "win32":
        return 0
    if _user is None:
        _user = ctypes.WinDLL("user32"); _user.GetKeyboardLayout.argtypes = [ctypes.c_uint32]; _user.GetKeyboardLayout.restype = ctypes.c_void_p
        _user.MapVirtualKeyExW.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]; _user.MapVirtualKeyExW.restype = ctypes.c_uint32
    return _user.MapVirtualKeyExW(vk, 2, _user.GetKeyboardLayout(0))


def real_key(e):
    """คีย์ของปุ่มที่กดพร้อม Ctrl. แป้นที่ปุ่มนั้นพิมพ์ตัวละติน (อังกฤษ เยอรมัน ...) คืนตามเดิมเสมอ: ปุ่มเดียวกันเป็นคนละเครื่องหมาย."""
    vk = e.nativeVirtualKey()
    return SIGNS[vk] if vk in SIGNS and e.modifiers() & Qt.ControlModifier and 0xFF < _prints(vk) < 0x10000 else e.key()


def run_shortcut(e) -> bool:
    """เรียกคำสั่งของหน้าต่างที่ใช้อยู่ เมื่อ Qt หาคีย์ลัดไม่เจอเพราะแป้นพิมพ์. คืน True ถ้ามีคำสั่งรับ."""
    mods = e.modifiers() & ~Qt.KeypadModifier; k = real_key(e)
    if k == e.key() or mods & ~(Qt.ControlModifier | Qt.ShiftModifier) or QApplication.activePopupWidget() is not None:
        return False
    win = QApplication.activeWindow(); seq = QKeySequence(QKeyCombination(mods, k))
    if win is None:
        return False
    for a in win.findChildren(QAction):
        if a.isEnabled() and seq in a.shortcuts():
            a.trigger(); return True
    for s in win.findChildren(QShortcut):
        if s.isEnabled() and s.key() == seq:
            s.activated.emit(); return True
    return False
