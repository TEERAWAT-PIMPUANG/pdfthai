"""ชุดทดสอบหน้าต่างทั้งหมดบนหน้าจออังกฤษ (ผู้ใช้จริงใช้หน้าจอนี้). เดิมเทสต์ทุกตัวรันแต่หน้าไทย จึงไม่มีใครเห็นว่า
ปุ่มในหน้าต่างถามของหน้าอังกฤษกดแล้วไม่ทำงาน (LESSONS กฎ 22). แบ่ง 4 ส่วนรันพร้อมกันบนจอเสมือน.
ใช้: python tests/ci_english_check.py            ทั้งหมด
     python tests/ci_english_check.py "ชื่อเทสต์"   เฉพาะตัวที่ชื่อมีคำนี้"""
import faulthandler
import os
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
PARTS = 4
LIMIT = 300                    # วินาทีต่อเทสต์หนึ่งตัว


def both_languages():
    """เทสต์เทียบคำไทย: ข้อความบนหน้าจออังกฤษจำต้นฉบับไทยของตัวเองไว้ จึงเทียบได้ทั้งสองภาษา (ใช้ในเทสต์เท่านั้น)."""
    from core import i18n
    back: dict = {}; plain_tr = i18n.tr

    def tr(s):
        out = plain_tr(s)
        if isinstance(s, str) and out != s and len(out) > 2:
            back[str(out)] = str(s)
        return out
    i18n.tr = tr

    class Both(str):
        __hash__ = str.__hash__

        def both(self):
            t = str(self)
            for en in sorted((e for e in back if e in t), key=len, reverse=True):
                t = t.replace(en, back[en])
            return str(self), t

        def __contains__(self, x):
            return any(str.__contains__(t, x) or str.__contains__(t, plain_tr(x)) for t in self.both())

        def __eq__(self, o):
            return isinstance(o, str) and any(str.__eq__(t, str(o)) for t in self.both())

        def __ne__(self, o):
            return not self == o

        def startswith(self, x, *a):
            return any(str.startswith(t, x, *a) for t in self.both())

        def endswith(self, x, *a):
            return any(str.endswith(t, x, *a) for t in self.both())

        def count(self, x, *a):
            return max(str.count(t, x, *a) for t in self.both())

        def splitlines(self, *a):
            return [Both(x) for x in str.splitlines(self, *a)]

        def split(self, *a, **k):
            return [Both(x) for x in str.split(self, *a, **k)]
    return Both


def part(which: str):
    os.environ["PDFTHAI_LANG"] = "en"; os.chdir(ROOT); sys.path.insert(0, str(ROOT)); sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    alarm = lambda: faulthandler.dump_traceback_later(LIMIT, exit=True, file=sys.stdout)          # ค้าง: บอกว่าค้างที่บรรทัดไหน แล้วจบ
    alarm()
    both = both_languages()                                  # ก่อน import app: ทุกโมดูลหยิบ tr() ตัวนี้ไป
    import app
    sys.modules["__main__"] = app
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import QAbstractButton, QLabel, QListWidgetItem, QMessageBox, QPlainTextEdit
    from core import chrome, selftest_gui as G
    G.all_checks()                                           # ทุกไฟล์เทสต์ ก่อนแบ่งงาน
    for cls, name in ((chrome.StatusLabel, "text"), (QLabel, "text"), (QAbstractButton, "text"), (QListWidgetItem, "text"), (QMessageBox, "text"), (QAction, "text"), (QPlainTextEdit, "toPlainText")):
        setattr(cls, name, lambda self, _f=getattr(cls, name): both(_f(self)))
    box, ask, rows = G.Fakes._box, G.Fakes._text, G.rows
    G.Fakes._box = lambda self, p, title, text, *a, **k: box(self, p, title, both(text), *a, **k)
    G.Fakes._text = lambda self, p, title, label, *a, **k: ask(self, p, title, both(label), *a, **k)
    G.rows = lambda *a, **k: [both(x) for x in rows(*a, **k)]
    if which[0] == "/":
        k = int(which[1:]); G.CHECKS[:] = G.CHECKS[k::PARTS]
        if k:
            G.EXTRA = []
    else:
        G.CHECKS[:] = [c for c in G.CHECKS if which in c[0]]; G.EXTRA = []
    G.CHECKS[:] = [(name, lambda b, _f=f: (alarm(), _f(b))[1]) for name, f in G.CHECKS]          # นับเวลาใหม่ทุกเทสต์: เทสต์เพิ่มขึ้นทุกรุ่น เวลารวมไม่ใช่การค้าง
    for name, ok, note in G.run_all():
        print("PASS" if ok else "FAIL", name, "::", note[-900:], flush=True)
    print("END", flush=True); sys.stdout.flush(); os._exit(0)


def main():
    if len(sys.argv) > 1:
        return part(sys.argv[1])
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")       # ข้อผิดพลาดมีคำไทย จอของ Windows เป็น cp1252
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", OMP_THREAD_LIMIT="1", PYTHONIOENCODING="utf-8")
    if os.name == "nt":
        env.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
    logs = [tempfile.TemporaryFile() for _ in range(PARTS)]          # ไฟล์ ไม่ใช่ท่อ: ท่อของ Windows เล็ก เต็มแล้วส่วนที่ยังไม่ถูกอ่านหยุดรอ
    run = [subprocess.Popen([sys.executable, __file__, f"/{k}"], stdout=logs[k], stderr=subprocess.STDOUT, cwd=ROOT, env=dict(env, APPDATA=(d := tempfile.mkdtemp()), LOCALAPPDATA=d)) for k in range(PARTS)]
    passed, bad = 0, []
    for k, p in enumerate(run):
        p.wait(timeout=900); logs[k].seek(0); out = logs[k].read().decode("utf-8", "replace"); lines = out.splitlines(); passed += sum(x.startswith("PASS") for x in lines)
        bad += [f"[FAIL] {x[5:]}" for x in lines if x.startswith("FAIL")] + ([] if "END" in lines else [f"[FAIL] part {k} stopped early: " + out[-6000:]])
    print("\n".join(bad)); print(f"RESULT: {'FAIL' if bad or passed < 150 else 'PASS'} — {passed} window checks on the English screen", flush=True)
    sys.exit(bool(bad) or passed < 150)


if __name__ == "__main__":
    main()
