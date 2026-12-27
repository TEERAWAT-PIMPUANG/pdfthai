"""ทดสอบบน Windows (CI): 1) กฎในโค้ดต้นฉบับ (docs/LESSONS.md — ตัว exe ไม่มีโค้ดให้ตรวจ)  2) โหลดบางส่วนจาก release จริง
3) สคริปต์ติดตั้งอัปเดตย้ายไฟล์ถูก."""
import pathlib, subprocess, sys, tempfile, zipfile, io
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from core import updater
from core.selftest import _source_rules

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
rules, why = _source_rules()
print("source rules:", "PASS" if rules else "FAIL", why)

dist = pathlib.Path(sys.argv[1])
rel = updater.latest_release()
print("latest release:", rel and rel.version)
if rel:
    f = io.BufferedReader(updater.HttpRangeFile(rel.url, rel.size), buffer_size=256 * 1024)
    need = updater.plan_update(zipfile.ZipFile(f), dist)
    print(f"files that differ from latest release: {len(need)} "
          f"({sum(i.compress_size for i in need) / 2**20:.1f} MB) e.g. {[updater._rel(i.filename) for i in need[:5]]}")

base = pathlib.Path(tempfile.mkdtemp()) / "โฟลเดอร์ไทย"; base.mkdir()
(base / "old.txt").write_text("old"); (base / "keep.txt").write_text("keep")
st = base / updater.UPDATE_DIR / "_internal"; st.mkdir(parents=True)
(base / updater.UPDATE_DIR / "old.txt").write_text("new")
(st / "lib.dll").write_text("dll")
(base / updater.UPDATE_DIR / "_version.txt").write_text("9.9.9")
script = base / updater.SCRIPT
script.write_text(updater.make_script("NoSuchApp.exe", restart=False), encoding="ascii")
subprocess.run(["cmd", "/c", str(script)], check=False, timeout=60)
ok = ((base / "old.txt").read_text() == "new" and (base / "_internal" / "lib.dll").exists()
      and (base / "keep.txt").exists() and not (base / updater.UPDATE_DIR).exists()
      and not (base / "_version.txt").exists() and not script.exists())
print("apply script:", "PASS" if ok else "FAIL", sorted(str(p.relative_to(base)) for p in base.rglob("*")))


# ไฟล์หนึ่งถูกโปรแกรมอื่นล็อกไว้ (แอนตี้ไวรัสกำลังสแกน): ต้องเก็บส่วนที่ย้ายไม่ได้ไว้ แล้วย้ายต่อครั้งหน้าจนครบ
import ctypes
from ctypes import wintypes
k32 = ctypes.WinDLL("kernel32"); k32.CreateFileW.restype = wintypes.HANDLE; k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
k32.CloseHandle.argtypes = [wintypes.HANDLE]
stage = base / updater.UPDATE_DIR; stage.mkdir()
for n in ("a.dll", "b.dll", "c.dll"):
    (base / n).write_text("old"); (stage / n).write_text("newer")
(stage / "_version.txt").write_text("9.9.9"); (base / "Other.exe").write_text("x")
h = k32.CreateFileW(str(base / "b.dll"), 0x80000000, 0, None, 3, 0, None)       # เปิดแบบไม่ให้ใครแตะ
run = lambda: (script.write_text(updater.make_script("Other.exe", restart=False).replace("/R:30", "/R:2"), encoding="ascii"), subprocess.run(["cmd", "/c", str(script)], check=False, timeout=90))
state = lambda: ([(base / n).read_text() if n != "b.dll" or not held else "locked" for n in ("a.dll", "b.dll", "c.dll")], updater.pending_version(base))
held = True; run(); first = state(); k32.CloseHandle(h); held = False; middle = state(); run(); last = state()
kept = h not in (None, ctypes.c_void_p(-1).value) and first == (["newer", "locked", "newer"], "9.9.9") and middle[0][1] == "old" and last == (["newer"] * 3, None) and not stage.exists() and (base / "Other.exe").read_text() == "x"
print("a locked file is replaced next time, not forgotten:", "PASS" if kept else "FAIL", first, middle, last)
sys.exit(0 if ok and rules and kept else 1)
