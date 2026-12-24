"""ชั่วคราว: หาลำดับที่ทำให้แถบชื่อหายทั้งแถบ บนจอ 1920x1080 @125% (Windows จริง)"""
import ctypes, os, pathlib, subprocess, sys, tempfile
from ctypes import wintypes as W
u = ctypes.WinDLL("user32", use_last_error=True); L = ctypes.c_long; UI = ctypes.c_uint
if sys.argv[1] == "screen":
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
    class DM(ctypes.Structure):
        _fields_ = [("name", ctypes.c_wchar * 32), ("spec", W.WORD), ("drv", W.WORD), ("size", W.WORD), ("extra", W.WORD), ("fields", W.DWORD), ("x", L), ("y", L), ("orient", W.DWORD), ("fixed", W.DWORD),
                    ("color", ctypes.c_short), ("dup", ctypes.c_short), ("yres", ctypes.c_short), ("tt", ctypes.c_short), ("coll", ctypes.c_short), ("form", ctypes.c_wchar * 32), ("logpix", W.WORD), ("bpp", W.DWORD),
                    ("w", W.DWORD), ("h", W.DWORD), ("flags", W.DWORD), ("freq", W.DWORD), ("r", W.DWORD * 8)]
    d = DM(); d.size = ctypes.sizeof(DM); u.EnumDisplaySettingsW(None, -1, ctypes.byref(d)); print("was", d.w, d.h)
    d.w, d.h, d.fields = 1920, 1080, 0x180000; print("set 1920x1080 ->", u.ChangeDisplaySettingsW(ctypes.byref(d), 0))
    class Luid(ctypes.Structure): _fields_ = [("lo", W.DWORD), ("hi", L)]
    class Src(ctypes.Structure): _fields_ = [("ad", Luid), ("id", UI), ("mode", UI), ("st", UI)]
    class Tgt(ctypes.Structure): _fields_ = [("ad", Luid), ("id", UI), ("b", UI * 9)]
    class Path_(ctypes.Structure): _fields_ = [("s", Src), ("t", Tgt), ("f", UI)]
    np, nm = UI(), UI(); u.GetDisplayConfigBufferSizes(2, ctypes.byref(np), ctypes.byref(nm)); ps = (Path_ * np.value)(); ms = (ctypes.c_byte * (64 * nm.value))()
    print("query", u.QueryDisplayConfig(2, ctypes.byref(np), ps, ctypes.byref(nm), ms, None), np.value, ctypes.sizeof(Path_))
    class Get(ctypes.Structure): _fields_ = [("type", ctypes.c_int), ("size", UI), ("ad", Luid), ("id", UI), ("mn", ctypes.c_int), ("cur", ctypes.c_int), ("mx", ctypes.c_int)]
    class Set(ctypes.Structure): _fields_ = [("type", ctypes.c_int), ("size", UI), ("ad", Luid), ("id", UI), ("rel", ctypes.c_int)]
    if np.value:
        g = Get(-3, ctypes.sizeof(Get), ps[0].s.ad, ps[0].s.id); print("get", u.DisplayConfigGetDeviceInfo(ctypes.byref(g)), g.mn, g.cur, g.mx)
        s = Set(-4, ctypes.sizeof(Set), ps[0].s.ad, ps[0].s.id, int(sys.argv[2])); print("set", u.DisplayConfigSetDeviceInfo(ctypes.byref(s)))
    sys.exit(0)
SRC = pathlib.Path(sys.argv[1]).resolve(); os.environ["APPDATA"] = tempfile.mkdtemp(); os.environ.pop("QT_QPA_PLATFORM", None); sys.path.insert(0, str(SRC)); os.chdir(SRC); sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import pymupdf, app as main
from PySide6.QtCore import QElapsedTimer, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QSizeGrip
u.SendMessageW.argtypes = [W.HWND, UI, W.WPARAM, W.LPARAM]; u.PostMessageW.argtypes = [W.HWND, UI, W.WPARAM, W.LPARAM]; u.IsZoomed.argtypes = [W.HWND]; u.GetWindowRect.argtypes = [W.HWND, ctypes.c_void_p]; u.ClientToScreen.argtypes = [W.HWND, ctypes.c_void_p]
u.GetWindowLongW.argtypes = [W.HWND, ctypes.c_int]
qa = QApplication(sys.argv); qa.setStyle("Fusion"); s0 = qa.primaryScreen(); print("==", SRC.name, "screen", s0.geometry().getRect(), "work", s0.availableGeometry().getRect(), "scale", s0.devicePixelRatio(), flush=True)
def pump(ms=250):
    t = QElapsedTimer(); t.start()
    while t.elapsed() < ms: qa.processEvents()
def see(what, w):
    pump(); h = int(w.winId()); r = W.RECT(); u.GetWindowRect(h, ctypes.byref(r)); p = W.POINT(0, 0); u.ClientToScreen(h, ctypes.byref(p)); grip = w.statusBar().findChildren(QSizeGrip); n = w.normalGeometry().getRect()
    print("HIDDEN" if p.y < 12 else "ok    ", f"{what:46} zoomed {u.IsZoomed(h)} qt-max {int(w.isMaximized())} frame ({r.left},{r.top},{r.right},{r.bottom}) client-top {p.y} grip {[g.isVisible() for g in grip]} caption {bool(u.GetWindowLongW(h, -16) & 0xC00000)} normal {n}", flush=True)
def cmd(w, c): u.SendMessageW(int(w.winId()), 0x0112, c, 0); pump(150)
MAX, MIN, RES = 0xF030, 0xF020, 0xF120
main.MainWindow.startup_checked = True; tmp = pathlib.Path(tempfile.mkdtemp())
def new():
    dlg = QDialog(); dlg.show(); pump(100); dlg.close()                   # เหมือนหน้าต่างตรวจอัปเดตก่อนเปิดโปรแกรม
    w = main.MainWindow(); (main._show_on_screen if hasattr(main, "_show_on_screen") else main.onscreen.open_window)(w); return w
def pdf(n, land=False):
    d = pymupdf.open(); d.new_page(width=842 if land else 595, height=595 if land else 842).insert_text((60, 80), n); d.save(str(tmp / n)); return str(tmp / n)
class Ipc:
    def __init__(s, *f): s.f = list(f)
    def hasPendingConnections(s): return bool(s.f)
    def nextPendingConnection(s):
        f = s.f.pop(); return type("C", (), {"n": 0, "waitForReadyRead": lambda c, t: (setattr(c, "n", c.n + 1), c.n < 2)[1], "readAll": lambda c: f.encode(), "close": lambda c: None})()
    def close(s): pass
w = new(); see("open", w); cmd(w, RES); see("button restore", w); cmd(w, MAX); see("button maximize", w); cmd(w, RES); see("button restore again", w); cmd(w, MIN); cmd(w, RES); see("minimize, taskbar", w)
cmd(w, MAX); cmd(w, MIN); w.ipc = Ipc(pdf("a.pdf")); w._ipc_receive(); see("full, minimize, open a file in Explorer", w); cmd(w, MAX); see("  then maximize", w); cmd(w, RES); see("  then restore", w)
cmd(w, MIN); w.ipc = Ipc(pdf("b.pdf", True)); w._ipc_receive(); see("normal, minimize, open a file in Explorer", w); cmd(w, MAX); cmd(w, MIN); w.ipc = Ipc("<show>"); w._ipc_receive(); see("full, minimize, start the program again", w)
cmd(w, MIN); w.ipc = Ipc("<show>"); w._ipc_receive(); see("  again", w); cmd(w, MAX); see("  then maximize", w)
for k in range(3): cmd(w, MIN); w.ipc = Ipc("<show>"); w._ipc_receive(); pump(200)
see("minimize + start x3", w); cmd(w, MAX); w.raise_(); w.activateWindow(); see("maximize, raise", w)
w.hide(); w.show(); see("hide/show", w); w.showFullScreen(); see("full screen (no title is right)", w); w.showNormal(); see("back", w)
c = w.compare_files(); see("compare", c); cmd(c, RES); see("compare restore", c); cmd(c, MAX); see("compare maximize", c); c.close()
nw = w.detach_tab(1); see("tab moved out", nw); cmd(nw, MAX); see("  maximize", nw); cmd(nw, RES); see("  restore", nw)
w.showNormal(); pump(300); w.setGeometry(w.screen().availableGeometry()); pump(20); see("setGeometry(work area) - the picture", w); r = W.RECT(); u.GetClientRect(int(w.winId()), ctypes.byref(r)); print("ok     client size", r.right, r.bottom)
for full in (True, False):                              # จอหายแล้วกลับมา (จอดับ/ถอดสาย)
    w.showMaximized() if full else w.showNormal(); pump(300)
    ps = lambda c: subprocess.Popen(["powershell", "-NoProfile", "-Command", c], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for c in ("Get-PnpDevice -Class Display -PresentOnly | Disable-PnpDevice -Confirm:$false", "Get-PnpDevice -Class Display | Enable-PnpDevice -Confirm:$false"):
        p = ps(c)
        while p.poll() is None: qa.processEvents()
        pump(1500); see(f"display {c.split('| ')[1][:7]} while {'full' if full else 'normal'}, {[s.geometry().getRect() for s in qa.screens()]}", w)
if len(sys.argv) > 2:                                   # เปลี่ยนสเกล/ความละเอียดระหว่างเปิดอยู่
    for rel in sys.argv[2].split(","):
        for full in (True, False):
            cmd(w, MAX if full else RES); p = subprocess.Popen([sys.executable, __file__, "screen", rel]); 
            while p.poll() is None: qa.processEvents()
            pump(1500); see(f"scale step {rel} while {'full' if full else 'normal'}, now {w.devicePixelRatio()}", w); cmd(w, RES if full else MAX); see("   toggled", w)
os._exit(0)
