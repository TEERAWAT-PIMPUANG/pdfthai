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
sys.exit(0 if ok and rules else 1)
