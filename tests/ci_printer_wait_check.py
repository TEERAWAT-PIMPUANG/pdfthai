"""ทดสอบบน Windows จริง (CI): เครื่องพิมพ์ในวงแลนที่ตอบช้าหรือไม่ตอบ ต้องไม่ทำให้หน้าต่างพิมพ์ขึ้นช้าหรือค้าง.
ดักคำสั่ง OpenPrinterW ของ Windows ในโปรเซสนี้: ชื่อที่ขึ้นต้นด้วย Office ตอบช้าครั้งแรก, Dead ไม่ตอบเลย (เหมือนเครื่องที่แชร์ปิดอยู่)
ใช้: python tests/ci_printer_wait_check.py [โฟลเดอร์โค้ด]   ต้องลงเครื่องพิมพ์ Office1-3 และ Dead1 ไว้ก่อน (ดู workflow)"""
import ctypes, os, pathlib, sys, tempfile, threading, time
from ctypes import wintypes as W

SRC = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parent.parent).resolve()
sys.path.insert(0, str(SRC)); os.chdir(SRC); sys.stdout.reconfigure(encoding="utf-8", errors="replace")
os.environ["APPDATA"] = os.environ["LOCALAPPDATA"] = tempfile.mkdtemp(); os.environ.pop("QT_QPA_PLATFORM", None)
import winreg
import pymupdf
import app as main
from PySide6.QtPrintSupport import QPrinterInfo
from PySide6.QtWidgets import QApplication, QMessageBox

WAIT = 3.0; MAIN = threading.get_ident(); calls, awake, bad = [], set(), []
k32, spool = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("winspool.drv")
k32.VirtualProtect.argtypes = [ctypes.c_void_p, ctypes.c_size_t, W.DWORD, ctypes.POINTER(W.DWORD)]
at = ctypes.cast(spool.OpenPrinterW, ctypes.c_void_p).value; real = ctypes.string_at(at, 14); lock = threading.RLock()
KIND = ctypes.WINFUNCTYPE(W.BOOL, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, use_last_error=True); original = KIND(at)


@KIND
def slow_open(name, handle, defaults):
    who = ctypes.wstring_at(name) if name else ""
    if who.startswith(("Office", "Dead")):
        calls.append((who, "main" if threading.get_ident() == MAIN else "thread"))
        if who not in awake:
            time.sleep(WAIT)
        if who.startswith("Dead"):
            k32.SetLastError(1722); ctypes.set_last_error(1722); return 0
        awake.add(who)
    with lock:
        ctypes.memmove(at, real, 14)
        try:
            return original(name, handle, defaults)
        finally:
            ctypes.memmove(at, jump, 14)


jump = b"\xff\x25\0\0\0\0" + ctypes.cast(slow_open, ctypes.c_void_p).value.to_bytes(8, "little")
k32.VirtualProtect(at, 14, 0x40, ctypes.byref(W.DWORD())); ctypes.memmove(at, jump, 14)


def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what, flush=True); bad.extend([] if ok else [what])


def default(name=None):
    """ตั้งค่าเริ่มต้นของผู้ใช้ (None = ไม่มี: Windows ต้องเปิดทุกตัวเพื่อเลือกให้)."""
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows NT\CurrentVersion\Windows") as k:
        if name:
            winreg.SetValueEx(k, "Device", 0, winreg.REG_SZ, name + ",winspool,FILE:"); return
        try:
            winreg.DeleteValue(k, "Device")
        except OSError:
            pass


default("Office1"); qa = QApplication([]); qa.setStyle("Fusion"); names = list(QPrinterInfo.availablePrinterNames()); print("printers:", names)
if not {"Office1", "Office2", "Office3", "Dead1"} <= set(names):
    print("FAIL the test printers are not installed\nRESULT: FAIL"); sys.stdout.flush(); os._exit(1)
main.MainWindow.startup_checked = True
from core.printdialog import PrintDialog
doc = pymupdf.open(); doc.new_page().insert_text((60, 100), "TOTAL 48,500 THB", fontsize=20); said = []
QMessageBox.warning = staticmethod(lambda *a, **k: said.append(a[2]))
longest = 0.0


def pump(until, secs):
    """รอแบบโปรแกรมจริง. คืนเวลาที่รอ; longest = ช่วงที่หน้าต่างไม่ขยับนานที่สุด."""
    global longest
    t0 = last = time.time()
    while not until() and time.time() - t0 < secs:
        qa.processEvents(); now = time.time(); longest = max(longest, now - last); last = now; time.sleep(.005)
    return time.time() - t0


doc.save(os.environ["APPDATA"] + "/print.pdf"); win = main.MainWindow(); win.show(); win.load(os.environ["APPDATA"] + "/print.pdf"); pump(lambda: False, 1.5); awake.clear(); calls.clear(); seen = []


def shown_after(what):
    """กดคำสั่งพิมพ์ในหน้าต่างหลักจริง แล้วจับเวลาจนหน้าต่างพิมพ์อยู่บนจอ."""
    def ask(dlg):
        seen[:] = [dlg]; dlg.show(); qa.processEvents(); return 0
    if hasattr(PrintDialog, "FRESH"):          # หน้าต่างก่อนหน้านี้ถามค้างไว้ในเธรด: รอให้จบ ไม่นับปนกัน
        from core import background
        pump(lambda: not any(x.isRunning() for x in background.THREADS), 30)
    awake.clear(); calls.clear(); win._ask = ask; t = time.time(); win.print_doc(); shown = time.time() - t
    print(f"{what}: print window on the screen after {shown:.2f}s; printers opened before that: {calls}", flush=True)
    check(shown < 2 and not calls, f"{what}: the window is on the screen without waiting for any printer"); return seen[0]


w = shown_after("first time")
if hasattr(w, "lb_wait"):
    w.reject()
    default(); w = shown_after("no default printer set"); check(w.cb_printer.currentIndex() == -1 and not w.btn_print.isEnabled(), "nothing is chosen yet, Print is off")
    longest = 0; secs = pump(lambda: w.cb_printer.currentIndex() >= 0, 40); check(w.cb_printer.currentIndex() >= 0 and longest < .8, f"Windows chose {w.cb_printer.currentData()} after {secs:.1f}s, longest stop {longest:.2f}s; opened {calls}")
    w.reject(); default("Office1"); w = shown_after("again"); longest = 0
    pick = lambda n: w.cb_printer.setCurrentIndex(w.cb_printer.findData(n))
    pick("Office2"); calls.clear(); pump(lambda: "[" in w.lb_wait.text(), 2); check("[" in w.lb_wait.text(), f"says it is waiting: {w.lb_wait.text()}")
    w.btn_print.click(); print("after Print:", w.lb_wait.text()); check(w.isVisible() and not w.btn_print.isEnabled(), "Print waits for the printer, the window stays usable")
    secs = pump(lambda: not w.isVisible(), 20); check(w.result() == 1 and w.printer is not None, f"goes on by itself when the printer answers ({secs:.1f}s)")
    check(longest < .8, f"the window never stood still: longest {longest:.2f}s; printers opened {calls}")
    check({n for n, _ in calls} <= {"Office1", "Office2"}, "only the default and the chosen printer were contacted")
    from core.printjob import paint_pages
    out = pathlib.Path(tempfile.mkdtemp()) / "job.prn"; w.printer.setOutputFileName(str(out)); n = paint_pages(doc, w.printer, w.opts); size = 0
    for _ in range(40):
        time.sleep(.5); size = out.stat().st_size if out.exists() else 0
        if size:
            break
    check(n == 1 and size > 500, f"the job reached the driver of that printer: {n} page, {size} bytes")
    w = PrintDialog(None, doc, 0, []); w.show(); pick("Dead1"); w.btn_print.click(); longest = 0
    secs = pump(lambda: bool(said), 20); check(len(said) == 1 and w.isVisible() and longest < .8, f"a printer that never answers: told after {secs:.1f}s, window still open, longest stop {longest:.2f}s: {w.lb_wait.text()}")
    check(w.btn_print.isEnabled() and "1722" in w.lb_wait.text(), "Print can be pressed again")
    pick("Office2"); w.btn_print.click(); secs = pump(lambda: not w.isVisible(), 10); check(w.result() == 1 and secs < 3, f"another printer can be used at once ({secs:.1f}s)")
print("RESULT:", "FAIL" if bad else "PASS"); sys.stdout.flush(); os._exit(1 if bad else 0)
