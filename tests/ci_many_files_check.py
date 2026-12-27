"""ทดสอบบน Windows จริง (CI) กับตัวที่แพ็กแล้ว: เลือก PDF หลายไฟล์แล้วกด Enter ใน Explorer = เปิดโปรแกรมพร้อมกันหนึ่งครั้งต่อไฟล์
ต้องเหลือโปรแกรมตัวเดียวที่มีครบทุกไฟล์; เปิดไฟล์จากไดรฟ์ที่แมปไว้ต้องจำที่อยู่แบบไดรฟ์; โปรแกรมถูกบังคับปิดแล้วต้องเปิดใหม่ได้ทันที
ใช้: python tests/ci_many_files_check.py dist/PDFThai"""
import ctypes, json, os, pathlib, subprocess, sys, tempfile, time

EXE = pathlib.Path(sys.argv[1]).resolve() / "PDFThai.exe"
home = pathlib.Path(tempfile.mkdtemp()); env = dict(os.environ, APPDATA=str(home), LOCALAPPDATA=str(home)); bad = []
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import pymupdf

docs = home / "เอกสาร ทดสอบ"; docs.mkdir()
for k in range(1, 10):
    d = pymupdf.open(); d.new_page().insert_text((72, 72), f"file {k}"); d.save(str(docs / f"file {k}.pdf"))


def start(*files):
    return subprocess.Popen([str(EXE), "--no-update-check", *map(str, files)], env=env)


def opened() -> list[str]:
    try:
        return [r[0] for r in json.loads((home / "PDFThai" / "settings.json").read_text(encoding="utf-8")).get("recent", [])]
    except (OSError, ValueError):
        return []


def wait(what, ok, seconds=60):
    t = time.monotonic()
    while not ok():
        if time.monotonic() - t > seconds:
            bad.append(what); print("[FAIL]", what, "| still running:", sum(p.poll() is None for p in runs), "| opened:", [os.path.basename(f) for f in opened()]); return
        time.sleep(0.2)
    print(f"[PASS] {what} ({time.monotonic() - t:.1f}s)")


runs = []
try:
    runs += [start(docs / f"file {k}.pdf") for k in range(1, 7)]
    wait("six files opened at the same moment: one program is left", lambda: sum(p.poll() is None for p in runs) == 1 and len(opened()) == 6)
    time.sleep(3)                                            # ตัวที่เหลือต้องยังอยู่ และไม่มีตัวไหนตามมา
    names = sorted(os.path.basename(f) for f in opened()); left = [p for p in runs if p.poll() is None]
    if len(left) != 1 or names != [f"file {k}.pdf" for k in range(1, 7)] or any(p.poll() for p in runs if p not in left):
        bad.append("one program with all six files"); print("[FAIL] left", len(left), "files", names, "exit codes", [p.poll() for p in runs])
    subprocess.run(["subst", "X:", str(docs)], check=True)
    runs.append(start(r"X:\file 7.pdf"))
    wait("a file on a mapped drive goes to the same program and keeps its drive letter", lambda: runs[-1].poll() == 0 and opened()[:1] == [r"X:\file 7.pdf"])
    # โปรแกรมที่เปิดอยู่ค้าง 15 วินาที (ทำงานหนัก/ไดรฟ์เครือข่ายช้า): ตัวที่มาใหม่ต้องรอจนถึงมือ ไฟล์ต้องไม่หายเงียบๆ
    nt, k32 = ctypes.WinDLL("ntdll"), ctypes.WinDLL("kernel32"); k32.OpenProcess.restype = ctypes.c_void_p; nt.NtSuspendProcess.argtypes = nt.NtResumeProcess.argtypes = [ctypes.c_void_p]
    h = k32.OpenProcess(0x0800, False, left[0].pid); held = nt.NtSuspendProcess(h) == 0; runs.append(start(docs / "file 8.pdf")); time.sleep(15); waiting = runs[-1].poll() is None; nt.NtResumeProcess(h)
    print("held", held, "| the new start was still waiting", waiting); bad += ["a start while the program is busy waits"] * (not (held and waiting))
    wait("a file opened while the program was busy for 15 seconds arrives", lambda: runs[-1].poll() == 0 and [os.path.basename(f) for f in opened()[:1]] == ["file 8.pdf"])
    for p in left:
        p.kill(); p.wait()
    runs.append(start(docs / "file 9.pdf"))
    wait("after the program was forced to stop, the next start works at once", lambda: runs[-1].poll() is None and any(f.endswith("file 9.pdf") for f in opened()), 25)
finally:
    subprocess.run(["subst", "X:", "/d"], capture_output=True)
    for p in runs:
        if p.poll() is None:
            p.kill()
print("RESULT: FAIL — " + "; ".join(bad) if bad else "RESULT: PASS — many files, one program")
sys.exit(bool(bad))
