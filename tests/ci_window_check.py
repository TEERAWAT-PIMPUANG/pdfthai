"""ทดสอบบน Windows จริง (CI): หน้าต่างบันทึกของ Windows กับไฟล์ที่เข้ามาระหว่างนั้น, ปิดเครื่องทั้งที่ยังไม่บันทึก, และปุ่ม พับ / ย่อ-ขยาย / ปิด และแถบชื่อต้องอยู่ในจอเสมอ — ถามตำแหน่งปุ่มจาก Windows เอง ไม่ใช่จาก Qt.
ใช้: python tests/ci_window_check.py [โฟลเดอร์โค้ด] [โฟลเดอร์เก็บภาพจอ]"""
import ctypes, faulthandler, os, pathlib, sys, tempfile
from ctypes import wintypes

SRC = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parent.parent).resolve()
SHOTS = pathlib.Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else None
os.environ["APPDATA"] = os.environ["LOCALAPPDATA"] = tempfile.mkdtemp(); os.environ.pop("QT_QPA_PLATFORM", None)
sys.path.insert(0, str(SRC)); os.chdir(SRC)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import pymupdf
import app as main
from PySide6.QtCore import QElapsedTimer, Qt, QTimer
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

# ไฟล์ถูกดับเบิลคลิกใน Explorer ขณะหน้าต่างบันทึกของ Windows เปิดค้างอยู่: งานต้องลงไฟล์ที่ถาม แล้วไฟล์ใหม่ค่อยเปิด
faulthandler.dump_traceback_later(90, exit=True)         # หน้าต่างของ Windows ค้าง = ล้ม ไม่ใช่รอจนหมดเวลา
FOUND = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM); user.EnumWindows.argtypes = [FOUND, wintypes.LPARAM]
user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]; user.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user.IsWindowVisible.argtypes = [wintypes.HWND]; user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]


def asking():
    """หน้าต่างถามชื่อไฟล์ของ Windows ที่เป็นของโปรแกรมนี้."""
    out = []

    def one(h, _l):
        pid, name = wintypes.DWORD(), ctypes.create_unicode_buffer(64); user.GetWindowThreadProcessId(h, ctypes.byref(pid)); user.GetClassNameW(h, name, 64)
        if pid.value == os.getpid() and name.value == "#32770" and user.IsWindowVisible(h):
            out.append(h)
        return True
    user.EnumWindows(FOUND(one), 0); return out


class Sent(Ipc):
    def __init__(self, f):
        self.data = [str(f).encode("utf-8")]

    hasPendingConnections = lambda self: bool(self.data)

    def nextPendingConnection(self):
        data = [self.data.pop()]
        return type("Link", (), dict(waitForReadyRead=lambda *_a: bool(data), readAll=lambda *_a: data.pop(), close=lambda *_a: None))()


def edit(w, text):
    w._snapshot(); w.doc[0].insert_text((60, 200), text); w._changed("t", rebuild=False, pages=[0])


words = lambda f: " ".join(pymupdf.open("pdf", f.read_bytes())[0].get_text().split()) if f.exists() else "no file"
late, new, note, ticks = tmp / "late.pdf", tmp / "a_edit.pdf", [], [0]; d = pymupdf.open(); d.new_page().insert_text((60, 80), "LATE"); d.save(str(late)); edit(w, "MINE")


def drive():
    ticks[0] += 1; h = asking()
    if h and not note and ticks[0] > 8:
        note.append(main._asking()); w.ipc = Sent(late); w._ipc_receive(); note.append(len(w._states()))
    elif h and note:
        user.PostMessageW(h[0], 0x0111, 1, 0)            # ปุ่ม Save


t = QTimer(); t.timeout.connect(drive); t.start(150); w.save_as(); t.stop(); pump(1200); got = [st.path.name for st in w._states()]
ok = note == [True, 1] and words(new) == "TITLE BAR a.pdf MINE" and words(late) == "LATE" and got == ["a_edit.pdf", "late.pdf"]
print("PASS" if ok else "FAIL", "12 file opened from Explorer while the Windows save window is open |", note, words(new), "|", words(late), "|", got, "|", w.state_label.text(), flush=True); bad += [] if ok else ["12 save window"]
# Windows กำลังปิดเครื่อง (WM_QUERYENDSESSION): งานที่ยังไม่บันทึกต้องมีสำเนาก่อนตอบว่า 'ปิดได้'
from core import recovery
qa.commitDataRequest.connect(lambda _m: main._last_backup(), Qt.DirectConnection); edit(w, "UNSAVED")
kept = lambda: sum(1 for f in recovery.root().rglob("*.pdf")) if recovery.root().exists() else 0; was = kept(); yes = user.SendMessageW(int(w.winId()), 0x0011, 0, None); now = kept(); user.SendMessageW(int(w.winId()), 0x0016, 0, None)
ok = yes == 1 and now > was; print("PASS" if ok else "FAIL", "13 Windows shuts down with unsaved work | answer", yes, "| copies", was, "->", now, flush=True); bad += [] if ok else ["13 shut down"]
print("window buttons:", "FAIL " + ", ".join(bad) if bad else "PASS")
sys.stdout.flush(); os._exit(1 if bad else 0)
