"""ทดสอบบน Windows จริง (CI): ปุ่ม พับ / ย่อ-ขยาย / ปิด และแถบชื่อต้องอยู่ในจอเสมอ — ถามตำแหน่งปุ่มจาก Windows เอง ไม่ใช่จาก Qt.
ใช้: python tests/ci_window_check.py [โฟลเดอร์โค้ด] [โฟลเดอร์เก็บภาพจอ]"""
import ctypes, os, pathlib, sys, tempfile
from ctypes import wintypes

SRC = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parent.parent).resolve()
SHOTS = pathlib.Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else None
os.environ["APPDATA"] = tempfile.mkdtemp(); os.environ.pop("QT_QPA_PLATFORM", None)
sys.path.insert(0, str(SRC)); os.chdir(SRC)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import pymupdf
import app as main
from PySide6.QtCore import QElapsedTimer
from PySide6.QtWidgets import QApplication

user = ctypes.WinDLL("user32", use_last_error=True)


class TitleBar(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcTitleBar", wintypes.RECT), ("state", wintypes.DWORD * 6), ("rect", wintypes.RECT * 6)]


class Monitor(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


user.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, ctypes.c_void_p]; user.SendMessageW.restype = ctypes.c_ssize_t
user.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]; user.MonitorFromWindow.restype = wintypes.HMONITOR
user.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(Monitor)]
box = lambda r: (r.left, r.top, r.right, r.bottom)
qa = QApplication(sys.argv); qa.setStyle("Fusion"); print("platform", qa.platformName(), "screen", qa.primaryScreen().availableGeometry().getRect(), "scale", qa.primaryScreen().devicePixelRatio())
bad = []


def pump(ms=500):
    t = QElapsedTimer(); t.start()
    while t.elapsed() < ms:
        qa.processEvents()


def see(what, w, big=None):
    """ปุ่มทั้ง 3 ต้องอยู่ในจอทั้งปุ่ม."""
    pump(); h = int(w.winId()); t = TitleBar(cbSize=ctypes.sizeof(TitleBar)); user.SendMessageW(h, 0x033F, 0, ctypes.byref(t))
    m = Monitor(cbSize=ctypes.sizeof(Monitor)); user.GetMonitorInfoW(user.MonitorFromWindow(h, 2), ctypes.byref(m)); l, tp, r, bt = box(m.rcWork)
    b = {n: box(t.rect[i]) for n, i in (("minimize", 2), ("maximize", 3), ("close", 5))}
    ok = all(x1 > x0 and y1 > y0 and x0 >= l - 1 and y0 >= tp - 1 and x1 <= r + 1 and y1 <= bt + 1 for x0, y0, x1, y1 in b.values()) and (big is None or w.isMaximized() == big)
    print("PASS" if ok else "FAIL", what, "| full screen" if w.isMaximized() else "| normal", "| screen", (l, tp, r, bt), "| buttons", b, flush=True)
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True); qa.primaryScreen().grabWindow(0).save(str(SHOTS / (what.replace(" ", "_") + ".png")))
    if not ok:
        bad.append(what)


main.MainWindow.startup_checked = True
w = main.MainWindow()
(main._show_on_screen if hasattr(main, "_show_on_screen") else main.onscreen.open_window)(w); see("1 opened", w)
w.showMaximized(); see("2 full screen", w, True)
w.showNormal(); see("3 restored", w, False)
tmp = pathlib.Path(tempfile.mkdtemp())
for n in ("a.pdf", "b.pdf"):
    d = pymupdf.open(); d.new_page().insert_text((60, 80), "TITLE BAR " + n); d.save(str(tmp / n)); w.load(str(tmp / n))


class Ipc:                    # ไฟล์ที่ส่งมาจาก Explorer ตอนโปรแกรมเปิดอยู่
    hasPendingConnections = close = lambda self: False


for big in (True, False):
    w.showMaximized() if big else w.showNormal(); pump(300); w.showMinimized(); pump(300); w.ipc = Ipc(); w._ipc_receive()
    see(f"{4 if big else 5} minimized from {'full screen' if big else 'normal'} then file opened", w, big)
w.showMaximized(); pump(300); nw = w.detach_tab(1); see("6 tab moved out", nw)
c = w.compare_files(); see("7 compare", c); c.showNormal(); see("8 compare restored", c, False); c.close()
nw.showNormal(); nw.move(80, -400); see("9 moved above the screen", nw, False)
# ภาพจากผู้ใช้ (v0.6.76): หน้าต่างแบบปกติที่เนื้อในเท่าพื้นที่จอพอดี แถบชื่ออยู่เหนือขอบจอทั้งแถบ
w.showNormal(); pump(300); w.setGeometry(w.screen().availableGeometry()); see("10 inside exactly as big as the screen", w)
w.showNormal(); pump(300); user.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND] + [ctypes.c_int] * 4 + [wintypes.UINT]
user.SetWindowPos(int(w.winId()), None, 100, -300, 700, 500, 0x14); see("11 put above the screen by another program", w, False)
print("window buttons:", "FAIL " + ", ".join(bad) if bad else "PASS")
sys.stdout.flush(); os._exit(1 if bad else 0)
