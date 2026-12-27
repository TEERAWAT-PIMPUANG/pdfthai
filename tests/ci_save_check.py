"""ทดสอบบน Windows จริง (CI): บันทึกไฟล์บนโฟลเดอร์แชร์จริง ขณะที่คนอื่นแก้/เปิด/ล็อกไฟล์ ไม่มีสิทธิ์ หรือแชร์หลุด.
งานต้องไม่หาย ไม่ทับงานคนอื่นเงียบๆ และต้องบอกเหตุเป็นคำ. ต้องรันด้วยสิทธิ์ผู้ดูแล (สร้างแชร์)
ใช้: python tests/ci_save_check.py [โฟลเดอร์โค้ด]"""
import ctypes, os, pathlib, stat, subprocess, sys, tempfile, time, traceback

SRC = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parent.parent).resolve()
os.environ["APPDATA"] = os.environ["LOCALAPPDATA"] = tempfile.mkdtemp(); os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(SRC)); os.chdir(SRC)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import pymupdf
import app as main
from PySide6.QtCore import QElapsedTimer
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

qa = QApplication(sys.argv); qa.setStyle("Fusion")
LOCAL = pathlib.Path(tempfile.mkdtemp(prefix="pdft")); NAME = "pdftcheck"; NET = pathlib.Path(rf"\\localhost\{NAME}")
bad, said, errors = [], [], []; no = [0]
sys.excepthook = lambda t, e, tb: (errors.append(f"{t.__name__}: {e}"), traceback.print_exception(t, e, tb, file=sys.stdout), sys.stdout.flush())      # ล้มกลางทางต้องเห็นเหตุ ไม่ใช่จบเงียบๆ


def ps(cmd):
    r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True)
    if r.returncode:
        print("powershell:", r.stderr.strip()[:300])


share = lambda: ps(f"New-SmbShare -Name {NAME} -Path '{LOCAL}' -FullAccess Everyone | Out-Null")
unshare = lambda: ps(f"Get-SmbShare -Name {NAME} -EA SilentlyContinue | Remove-SmbShare -Force; Get-SmbSession -EA SilentlyContinue | Close-SmbSession -Force")


def pump(ms=150):
    t = QElapsedTimer(); t.start()
    while t.elapsed() < ms:
        qa.processEvents()


def pdf(t):
    d = pymupdf.open(); d.new_page().insert_text((72, 100), t); return d.tobytes()


def words(f):
    try:
        return " ".join(pymupdf.open("pdf", pathlib.Path(f).read_bytes())[0].get_text().split())
    except Exception as e:
        return f"UNREADABLE {type(e).__name__}"


for n in ("critical", "warning", "information"):
    setattr(QMessageBox, n, staticmethod(lambda *a, **k: said.append(a[2])))
want = [""]


def ask(m):
    said.append(m.text()); hit = next((b for b in m.buttons() if b.text() == main.tr(want[0])), None); m.clickedButton = lambda: hit; return 0


def opened(name, text="ORIG"):
    (LOCAL / name).write_bytes(pdf(text)); w = main.MainWindow(); w.check_update = lambda *a, **k: None; w._ask = ask; w.show(); w.load(str(NET / name)); pump()
    w._snapshot(); w.doc[0].insert_text((72, 300), "MINE"); w._changed("t", rebuild=False, pages=[0]); said.clear(); return w, LOCAL / name


def case(name, ok, detail=""):
    no[0] += 1; ok = ok and not errors
    print("PASS" if ok else "FAIL", no[0], name, "|", detail, "| told:", [s.replace("\n", " / ")[:150] for s in said], *errors, flush=True); errors.clear()
    if not ok:
        bad.append(name)


def save(w):
    t = time.perf_counter(); w.save(); return f"{time.perf_counter() - t:.1f} s"


def litter():
    return [p.name for p in LOCAL.iterdir() if p.suffix == ".tmp"]


k32 = ctypes.WinDLL("kernel32", use_last_error=True); k32.CreateFileW.restype = ctypes.c_void_p; k32.CloseHandle.argtypes = [ctypes.c_void_p]
hold = lambda f, mode: k32.CreateFileW(str(f), 0x80000000, mode, None, 3, 0, None)       # เปิดอ่าน, mode = ยอมให้คนอื่นทำอะไรได้ (0 = ไม่ยอมเลย, 1 = อ่านได้)
unshare(); share()
try:
    w, f = opened("a.pdf"); t = save(w); case("save on a shared folder", words(f) == "ORIG MINE" and not w.dirty and not litter(), t)
    pump(3000); w._snapshot(); w._changed("t", rebuild=False, pages=[0]); said.clear(); save(w); case("save again later: no false question", not said and not w.dirty)
    w, f = opened("b.pdf"); time.sleep(0.05); f.write_bytes(pdf("COLLEAGUE")); want[0] = "ยกเลิก"; save(w); case("someone else saved in between, Cancel", words(f) == "COLLEAGUE" and w.dirty and len(said) == 1)
    said.clear(); QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(NET / "b_new.pdf"), "")); want[0] = "บันทึกเป็นไฟล์ใหม่"; save(w)
    case("someone else saved in between, Save as a new file", words(f) == "COLLEAGUE" and words(LOCAL / "b_new.pdf") == "ORIG MINE" and not w.dirty)
    # บันทึกเป็นอีกไฟล์: ต้นฉบับบนไดรฟ์กลางกลับมาเปิดคู่กัน, ชื่อเดิมผ่านไดรฟ์ที่แมปไว้ (P:) = ไฟล์เดียวกัน ห้ามทับ, ไดรฟ์หลุด = งานอยู่ในไฟล์ใหม่
    name = lambda f: setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(f), ""))); tabs = lambda w: [st.path.name for st in w._states()]
    w, f = opened("h.pdf"); name(NET / "h2.pdf"); t = time.perf_counter(); w.save_another(); t = time.perf_counter() - t; pump()
    case("save as another file on a shared folder", tabs(w) == ["h.pdf", "h2.pdf"] and words(f) == "ORIG" and words(LOCAL / "h2.pdf") == "ORIG MINE" and not w.dirty and w.path.name == "h.pdf" and "MINE" not in w.doc[0].get_text() and not said and not litter(), f"{t:.1f} s")
    ps(f"New-SmbMapping -LocalPath P: -RemotePath '{NET}' | Out-Null"); w, f = opened("m.pdf"); before = f.read_bytes(); name(r"P:\m.pdf"); there = os.path.exists(r"P:\m.pdf"); w.save_another()
    case("save as another file: the original's name through a mapped drive", there and tabs(w) == ["m.pdf"] and f.read_bytes() == before and w.dirty and len(said) == 1, f"drive P: works {there}")
    said.clear(); w.save_as(); case("save as: the same file through a mapped drive is a plain save", tabs(w) == ["m.pdf"] and str(w.path).startswith("\\\\") and words(f) == "ORIG MINE" and not w.dirty and not said); ps("Remove-SmbMapping -LocalPath P: -Force")
    w, f = opened("k.pdf"); before = f.read_bytes(); name(LOCAL / "k2.pdf"); unshare(); t = time.perf_counter(); w.save_another(); t = time.perf_counter() - t; share()
    case("save as another file, network drive gone", tabs(w) == ["k2.pdf"] and words(LOCAL / "k2.pdf") == "ORIG MINE" and f.read_bytes() == before and not w.dirty and "k.pdf" in w.state_label.text(), f"{t:.1f} s | {w.state_label.text()}")
    for who, mode in (("locked by another program", 0), ("open for reading in another program", 1)):
        w, f = opened(f"c{mode}.pdf"); before = f.read_bytes(); h = hold(f, mode); want[0] = "ยกเลิก"; t = save(w); k32.CloseHandle(h)
        case(who, f.read_bytes() == before and w.dirty and len(said) == 1 and not litter(), t)
        said.clear(); save(w); case(who + ": closed, save again", words(f) == "ORIG MINE" and not w.dirty)
    w, f = opened("d.pdf"); before = f.read_bytes(); os.chmod(f, stat.S_IREAD); save(w); ok = f.read_bytes() == before and w.dirty and len(said) == 1 and not litter(); os.chmod(f, stat.S_IWRITE); case("read-only file", ok)
    w, f = opened("e.pdf"); before = f.read_bytes(); ps(f"icacls '{LOCAL}' /deny 'Everyone:(W)' | Out-Null"); save(w); ps(f"icacls '{LOCAL}' /remove:d Everyone | Out-Null")
    case("no permission to write in the folder", f.read_bytes() == before and w.dirty and len(said) == 1 and not litter())
    w, f = opened("g.pdf"); before = f.read_bytes(); unshare(); t = save(w); case("network drive gone", f.read_bytes() == before and w.dirty and len(said) == 1 and "ไดรฟ์เครือข่ายหลุด" in said[0], t)
    said.clear(); t0 = time.perf_counter(); w.show_props(); w.open_folder(); w.open_recent(str(NET / "g.pdf")); case("network drive gone: properties, open folder, recent file", len(said) == 2, f"{time.perf_counter() - t0:.1f} s")
    (LOCAL / "still.pdf").write_bytes(pdf("X")); q = main.app_dir() / main.REOPEN_FILE; q.write_text(main.json.dumps([str(NET / "g.pdf"), str(LOCAL / "still.pdf")]), encoding="utf-8")
    got = main._reopen_files(); q.unlink(missing_ok=True); case("network drive gone: the other files still open again after an update", got == [str(LOCAL / "still.pdf")], str(len(got)))
    share(); said.clear(); save(w); case("network drive back: save again", words(f) == "ORIG MINE" and not w.dirty and not litter())
    deep = LOCAL                             # โฟลเดอร์ลึกจนที่อยู่ยาวเกิน 259: ห้ามบอกว่าไดรฟ์หลุด. เครื่องทั่วไปไม่เปิด LongPathsEnabled (เครื่อง CI เปิด)
    while len(str(deep)) < 200:
        deep = deep / "folder name 0123456789"; deep.mkdir()
    KEY = r"HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem"; long_names = lambda on: ps(f"Set-ItemProperty '{KEY}' LongPathsEnabled {on}")
    code = f"import sys; sys.path.insert(0, r'{SRC}'); sys.stdout.reconfigure(encoding='utf-8'); from core import safefile as S\ntry: S.put(sys.argv[1], open(sys.argv[2], 'rb').read()); print('saved')\nexcept OSError as e: print(e.winerror, S.why(e))"
    (LOCAL / "long.pdf").write_bytes(pdf("LONG"))
    for on in (0, 1):
        long_names(on)                       # มีผลกับโปรแกรมที่เปิดหลังจากนี้
        for n in (259, 260, 300):
            f = deep / ("n" * (n - len(str(deep)) - 5) + ".pdf"); f.unlink(missing_ok=True)
            told = subprocess.run([sys.executable, "-c", code, str(f), str(LOCAL / "long.pdf")], capture_output=True, text=True, encoding="utf-8").stdout.strip()
            case(f"path of {len(str(f))} characters, long names {'on' if on else 'off'}", (told == "saved" and words(f) == "LONG") if on or n < 260 else ("259" in told and not list(deep.glob("~*.tmp"))), told)
    if (SRC / "core" / "safefile.py").exists():          # สองเครื่องบันทึกไฟล์เดียวกันรัวๆ: ไฟล์ต้องอ่านได้ครบเสมอ
        code = f"import sys; sys.path.insert(0, r'{SRC}'); from core import safefile as S; d = open(sys.argv[1], 'rb').read()\nfor _ in range(60):\n    try: S.put(sys.argv[2], d)\n    except PermissionError: pass"
        for n in (1, 2):
            (LOCAL / f"in{n}").write_bytes(pdf(f"WRITER{n}") + b"\n%" + b"x" * 400000 * n)
        f = LOCAL / "both.pdf"; f.write_bytes(pdf("WRITER1")); runs = [subprocess.Popen([sys.executable, "-c", code, str(LOCAL / f"in{n}"), str(NET / "both.pdf")]) for n in (1, 2)]; seen = set()
        while any(r.poll() is None for r in runs):
            try:
                seen.add(words(f))
            except OSError:
                pass
            time.sleep(0.01)
        seen.add(words(f)); case("two computers save the same file again and again", all(r.returncode == 0 for r in runs) and {s for s in seen if "PermissionError" not in s} <= {"WRITER1", "WRITER2"} and not litter(), str(sorted(seen)))
finally:
    unshare()
print("saving on a shared folder:", "FAIL " + "; ".join(bad) if bad else "PASS")
sys.stdout.flush(); os._exit(1 if bad else 0)
