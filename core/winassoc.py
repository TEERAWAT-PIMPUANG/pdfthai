"""ไอคอนไฟล์ PDF + 'เปิดด้วย PDFThai' บน Windows (เขียนเฉพาะของผู้ใช้คนนี้ ไม่ต้องใช้สิทธิ์ admin).

Windows ไม่ยอมให้โปรแกรมตั้งตัวเองเป็นโปรแกรมเปิด PDF หลักเอง: ผู้ใช้ต้องเลือกในหน้า Settings > Default apps
โปรแกรมทำได้แค่ (1) ลงทะเบียนให้ไปโผล่ในรายการให้เลือก (2) เปิดหน้า Settings ของ PDFThai ให้
พอผู้ใช้เลือกแล้ว ไฟล์ PDF ทุกไฟล์จะแสดงไอคอนของ PDFThai
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from urllib.parse import quote

from .paths import app_dir

PROGID = "PDFThai.Document"
APP = "PDFThai"
EXE = "PDFThai.exe"
CLASSES = r"Software\Classes"
CAPS = r"Software\PDFThai\Capabilities"


def available() -> bool:
    return sys.platform == "win32" and getattr(sys, "frozen", False)


def exe_path() -> str:
    return str(Path(sys.executable).resolve())


def icon_ref(exe: str) -> str:
    ico = app_dir() / "assets" / "pdfthai.ico"
    return f'"{ico}"' if ico.exists() else f'"{exe}",0'


def _set(root, path, name, value):
    import winreg
    with winreg.CreateKeyEx(root, path, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)


def _get(root, path, name=""):
    import winreg
    try:
        with winreg.OpenKey(root, path) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def register(exe: str | None = None) -> None:
    """ลงทะเบียน PDFThai เป็นตัวเลือกเปิด PDF + ไอคอนเอกสาร (HKCU)."""
    import winreg
    H = winreg.HKEY_CURRENT_USER
    exe = exe or exe_path()
    cmd = f'"{exe}" "%1"'
    icon = icon_ref(exe)
    _set(H, rf"{CLASSES}\{PROGID}", "", "เอกสาร PDF (PDFThai)")
    _set(H, rf"{CLASSES}\{PROGID}", "FriendlyTypeName", "PDF Document")
    _set(H, rf"{CLASSES}\{PROGID}\DefaultIcon", "", icon)
    _set(H, rf"{CLASSES}\{PROGID}\shell\open\command", "", cmd)
    _set(H, rf"{CLASSES}\.pdf\OpenWithProgids", PROGID, "")
    _set(H, rf"{CLASSES}\Applications\{EXE}", "FriendlyAppName", APP)
    _set(H, rf"{CLASSES}\Applications\{EXE}\DefaultIcon", "", icon)
    _set(H, rf"{CLASSES}\Applications\{EXE}\SupportedTypes", ".pdf", "")
    _set(H, rf"{CLASSES}\Applications\{EXE}\shell\open\command", "", cmd)
    _set(H, CAPS, "ApplicationName", APP)
    _set(H, CAPS, "ApplicationDescription", "โปรแกรมอ่าน-แก้ไข PDF ภาษาไทย")
    _set(H, CAPS, "ApplicationIcon", icon)
    _set(H, rf"{CAPS}\FileAssociations", ".pdf", PROGID)
    _set(H, r"Software\RegisteredApplications", APP, CAPS)
    notify()


def notify():
    """บอก Explorer ให้วาดไอคอนไฟล์ใหม่."""
    try:
        import ctypes
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)   # SHCNE_ASSOCCHANGED
    except Exception:
        pass


def registered_command() -> str | None:
    import winreg
    return _get(winreg.HKEY_CURRENT_USER, rf"{CLASSES}\{PROGID}\shell\open\command")


def refresh_if_moved() -> bool:
    """โปรแกรม portable ถูกย้ายโฟลเดอร์: แก้ที่อยู่ในรีจิสทรีให้ตรง (เฉพาะเมื่อเคยลงทะเบียนไว้)."""
    if not available():
        return False
    cur = registered_command()
    if cur is not None and cur != f'"{exe_path()}" "%1"':
        register()
        return True
    return False


def is_default() -> bool:
    import winreg
    pid = _get(winreg.HKEY_CURRENT_USER,
               r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.pdf\UserChoice", "ProgId")
    return pid in (PROGID, f"Applications\\{EXE}")


def open_settings():
    """เปิดหน้า Settings > Default apps > PDFThai (Windows 11) หรือหน้า Default apps (Windows 10)."""
    for uri in (f"ms-settings:defaultapps?registeredAppUser={quote(APP)}", "ms-settings:defaultapps"):
        try:
            os.startfile(uri)
            return
        except OSError:
            continue


def unregister() -> None:
    import winreg
    H = winreg.HKEY_CURRENT_USER

    def delete_tree(path):
        try:
            with winreg.OpenKey(H, path, 0, winreg.KEY_ALL_ACCESS) as k:
                while True:
                    try:
                        sub = winreg.EnumKey(k, 0)
                    except OSError:
                        break
                    delete_tree(rf"{path}\{sub}")
            winreg.DeleteKey(H, path)
        except OSError:
            pass
    for p in (rf"{CLASSES}\{PROGID}", rf"{CLASSES}\Applications\{EXE}", r"Software\PDFThai\Capabilities"):
        delete_tree(p)
    for path, name in ((rf"{CLASSES}\.pdf\OpenWithProgids", PROGID), (r"Software\RegisteredApplications", APP)):
        try:
            with winreg.OpenKey(H, path, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, name)
        except OSError:
            pass
    notify()
