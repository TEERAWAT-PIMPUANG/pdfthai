"""ทดสอบบน Windows จริง (CI): คีย์ลัดทุกตัวต้องทำงานทั้งตอนแป้นพิมพ์เป็นอังกฤษและไทย — กดปุ่มจริงผ่าน SendInput แป้นเปลี่ยนด้วย Windows เอง.
ใช้: python tests/ci_keys_check.py [โฟลเดอร์โค้ด]"""
import ctypes, os, pathlib, sys, tempfile
from ctypes import wintypes

SRC = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parent.parent).resolve()
os.environ["APPDATA"] = tempfile.mkdtemp(); os.environ.pop("QT_QPA_PLATFORM", None)
sys.path.insert(0, str(SRC)); os.chdir(SRC)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import pymupdf
import app as main
from PySide6.QtCore import QElapsedTimer, QEvent, QObject
from PySide6.QtGui import QAction, QShortcut
from PySide6.QtWidgets import QApplication

user = ctypes.WinDLL("user32", use_last_error=True)
HKL = ctypes.c_void_p
user.LoadKeyboardLayoutW.argtypes = [wintypes.LPCWSTR, wintypes.UINT]; user.LoadKeyboardLayoutW.restype = HKL
user.ActivateKeyboardLayout.argtypes = [HKL, wintypes.UINT]; user.ActivateKeyboardLayout.restype = HKL
user.GetKeyboardLayout.argtypes = [wintypes.DWORD]; user.GetKeyboardLayout.restype = HKL
user.VkKeyScanExW.argtypes = [wintypes.WCHAR, HKL]; user.VkKeyScanExW.restype = ctypes.c_short
user.MapVirtualKeyExW.argtypes = [wintypes.UINT, wintypes.UINT, HKL]; user.MapVirtualKeyExW.restype = wintypes.UINT
user.SetForegroundWindow.argtypes = [wintypes.HWND]


class Key(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class Mouse(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("data", wintypes.DWORD), ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class Both(ctypes.Union):
    _fields_ = [("ki", Key), ("mi", Mouse)]


class Input(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", Both)]


# ปุ่มที่ไม่ใช่ตัวอักษร: (scan code, เป็นปุ่มชุดขยาย)
NAMED = {"Tab": (0x0F, 0), "F1": (0x3B, 0), "F3": (0x3D, 0), "F4": (0x3E, 0), "F8": (0x42, 0), "F12": (0x58, 0), "PgUp": (0x49, 1), "PgDown": (0x51, 1), "Del": (0x53, 1), "Backspace": (0x0E, 0),
         "Ctrl": (0x1D, 0), "Shift": (0x2A, 0), "Alt": (0x38, 0), "Home": (0x47, 1), "End": (0x4F, 1), "Esc": (0x01, 0), "Return": (0x1C, 0)}
qa = QApplication(sys.argv); qa.setStyle("Fusion"); bad = []
US, TH = user.LoadKeyboardLayoutW("00000409", 0), user.LoadKeyboardLayoutW("0000041E", 0)


class Heard(QObject):
    """จดปุ่มที่ Windows ส่งมาจริง: ใช้ดูตอนมีคีย์ไม่ทำงาน."""
    keys = []

    def eventFilter(self, obj, e):
        if e.type() in (QEvent.KeyPress, QEvent.ShortcutOverride) and e.key() < 0x01000020 and len(self.keys) < 12:
            self.keys.append(f"{'press' if e.type() == QEvent.KeyPress else 'ask'} key={e.key():#x} vk={e.nativeVirtualKey():#x} mods={e.modifiers().value:#x} text={e.text()!r}")
        return False


def pump(ms=60):
    t = QElapsedTimer(); t.start()
    while t.elapsed() < ms:
        qa.processEvents()


def scan(name):
    """ปุ่มบนแป้นที่พิมพ์ตัวนี้เมื่อเป็นภาษาอังกฤษ = ปุ่มที่ผู้ใช้กดตามป้ายบนแป้น."""
    return NAMED[name] if name in NAMED else (user.MapVirtualKeyExW(user.VkKeyScanExW(name.lower(), US) & 0xFF, 0, US), 0)


def press(combo):
    Heard.keys.clear(); keys = [scan(k) for k in combo.split("+")]; seq = [(k, 0) for k in keys] + [(k, 2) for k in reversed(keys)]
    arr = (Input * len(seq))(*[Input(1, Both(ki=Key(0, sc, 8 | up | ext, 0, 0))) for (sc, ext), up in seq])
    if user.SendInput(len(seq), arr, ctypes.sizeof(Input)) != len(seq):
        raise SystemExit(f"FAIL SendInput {ctypes.get_last_error()}")
    pump()


def layout(h, w):
    w.activateWindow(); w.raise_(); user.SetForegroundWindow(int(w.winId())); pump(200)
    user.ActivateKeyboardLayout(h, 0x100); pump(200)
    now = (user.GetKeyboardLayout(0) or 0) & 0xFFFF; want = (h or 0) & 0xFFFF
    if now != want or not w.isActiveWindow():
        raise SystemExit(f"FAIL keyboard layout {now:#x}, wanted {want:#x}, window active {w.isActiveWindow()}")


def see(lang, what, ok, got):
    if not ok:
        bad.append(f"{lang} {what}")
    print("PASS" if ok else "FAIL", lang, what, "" if ok else f"| got {got} | Windows sent {Heard.keys}", flush=True)


main.MainWindow.startup_checked = True; heard = Heard(); qa.installEventFilter(heard)
tmp = pathlib.Path(tempfile.mkdtemp()); d = pymupdf.open()
for n in range(2):
    d.new_page().insert_text((72, 100), f"alpha beta {n}", fontsize=14)
d.save(tmp / "a.pdf"); d.save(tmp / "b.pdf"); d.save(tmp / "c.pdf")

# ---- 1. ทุกคำสั่งในหน้าต่างหลัก: ถอดงานจริงออก เหลือแค่จดว่าคำสั่งไหนถูกเรียก
w = main.MainWindow(); main.onscreen.open_window(w); w.load(str(tmp / "a.pdf")); w.load(str(tmp / "b.pdf")); pump(800)
got, acts = [], [a for a in w.findChildren(QAction) if a.shortcuts()]
for a in acts:
    a.triggered.disconnect(); a.setEnabled(True); a.triggered.connect(lambda _=False, a=a: got.append(a.text()))
print("shortcuts:", sum(len(a.shortcuts()) for a in acts))
for lang, h in (("English", US), ("Thai", TH)):
    w.viewer.setFocus(); layout(h, w)
    for a in acts:
        for s in a.shortcuts():
            a.setEnabled(True); got.clear(); k = s.toString(); press(k); see(lang, k, got == [a.text()], got)

# ---- 2. ตอนพิมพ์บนหน้า และหน้าต่างเปรียบเทียบ (คีย์ที่ไม่ได้อยู่ในเมนู)
w2 = main.MainWindow(); main.onscreen.open_window(w2); w2.load(str(tmp / "c.pdf")); pump(600); w2.set_mode("edittext"); pump(200)
for lang, h in (("English", US), ("Thai", TH)):
    w2._start_inline(0, w2.viewer.paras_on(0)[0]); pump(200); ed = w2.viewer.inline.edit; steps, styles = [], []
    ed.size_step.connect(steps.append); ed.style_key.connect(lambda e: styles.append(e.key())); ed.setFocus(); layout(h, w2)
    press("Ctrl+]"); see(lang, "typing Ctrl+]", steps == [1.0], steps); steps.clear()
    press("Ctrl+["); see(lang, "typing Ctrl+[", steps == [-1.0], steps)
    for k in "BIU":
        styles.clear(); press("Ctrl+" + k); see(lang, "typing Ctrl+" + k, len(styles) == 1, styles)
    w2.viewer.inline.cancel(); pump(100)
c = w2.compare_files(); c.show(); pump(400); calls = []
c.set_zoom = lambda z: calls.append("in" if z > c.panes[0].zoom else "out")
for lang, h in (("English", US), ("Thai", TH)):
    layout(h, c)
    for k, want in (("Ctrl+=", "in"), ("Ctrl+-", "out")):
        calls.clear(); press(k); see(lang, "compare " + k, calls == [want], calls)
# ---- 3. หน้าคีย์ลัด: F1 เปิด, F1 / Esc ปิด
c.close(); pump(300)
for lang, h in (("English", US), ("Thai", TH)):
    layout(h, w2); w2.viewer.setFocus(); got = []
    for k in ("F1", "F1", "F1", "Esc"):
        press(k); pump(200); got.append(w2.key_sheet.isVisible() if getattr(w2, "key_sheet", None) else None)
    see(lang, "F1 page", got == [True, False, True, False], got)
print("RESULT:", "FAIL " + ", ".join(bad) if bad else "PASS", flush=True)
sys.stdout.flush(); os._exit(1 if bad else 0)
