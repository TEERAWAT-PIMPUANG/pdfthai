"""ทดสอบบน Windows จริง (CI): พิมพ์ผ่านระบบพิมพ์ของ Windows แล้วดูสิ่งที่ออกจากไดรเวอร์.
ตัวหนังสือต้องเป็นลายเส้น (ไม่ใช่ภาพขอบเทา = เบลอบนกระดาษ) และทุกหน้าต้องเหมือนต้นฉบับ
ใช้: python tests/ci_print_check.py [โฟลเดอร์โค้ด] [ชื่อเครื่องพิมพ์]   เอกสารเป็นข้อมูลสมมติทั้งหมด"""
import os, pathlib, subprocess, sys, tempfile, time

SRC = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parent.parent).resolve()
PRINTER = sys.argv[2] if len(sys.argv) > 2 else "Microsoft Print to PDF"
sys.path.insert(0, str(SRC)); os.chdir(SRC)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import importlib.util
import pymupdf
from PySide6.QtGui import QPageSize
from PySide6.QtPrintSupport import QPrinter, QPrinterInfo
from PySide6.QtWidgets import QApplication
from core import printjob as J

qa = QApplication(sys.argv); TMP = pathlib.Path(tempfile.mkdtemp(prefix="pdftprint")); bad = []
OLD = not hasattr(J, "print_page")                                  # รุ่นก่อน 0.6.81: ใช้เทียบเท่านั้น
if OLD:
    sys.modules["core.printvec"] = type(sys)("core.printvec")
spec = importlib.util.spec_from_file_location("core.selftest_print", pathlib.Path(__file__).resolve().parent.parent / "core" / "selftest_print.py")
P = importlib.util.module_from_spec(spec); sys.modules[spec.name] = P; spec.loader.exec_module(P)


def to_paper(doc, name, **opts):
    """พิมพ์ผ่านไดรเวอร์จริง. -> (ไฟล์ที่ไดรเวอร์เขียน, เครื่องพิมพ์, [(หน้า, กรอบ, หมุน)])."""
    out = TMP / (name + ".out")                                     # ไม่ใช้ .pdf: Qt จะเขียน PDF เองโดยไม่ผ่านไดรเวอร์
    pr = QPrinter(QPrinter.HighResolution); pr.setPrinterName(PRINTER); pr.setOutputFileName(str(out))
    pr.setOutputFormat(QPrinter.NativeFormat); pr.setPageSize(QPageSize(QPageSize.A4)); t = time.time()
    if OLD:
        J.paint_pages(doc, pr, J.PrintOptions(pages=list(range(len(doc))))); placed = []
    else:
        placed = P.send(doc, pr, **opts)
    size = -1
    for _ in range(120):                                            # ตัวจัดคิวพิมพ์เขียนไฟล์ทีหลัง
        time.sleep(.5); now = out.stat().st_size if out.exists() else 0
        if now and now == size:
            break
        size = now
    print(f"{name}: {len(doc)} pages, {pr.resolution()} dpi, {time.time() - t:.1f}s, {size // 1024} KB")
    return out, pr, placed


def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what); bad.extend([] if ok else [what])


print("Qt printers:", [p.printerName() for p in QPrinterInfo.availablePrinters()])
doc = P.sample(); out, pr, placed = to_paper(doc, "vector")
if PRINTER != "Microsoft Print to PDF":
    print("driver file:", out); sys.stdout.flush(); os._exit(0)
paper = pymupdf.open("pdf", out.read_bytes())
check(len(paper) == len(doc), f"pages on paper: {len(paper)} of {len(doc)}")
g = P.gray_share(paper[0], P.TEXT_AREA); n = len(paper[0].get_images())
check(g < 1 and n == 0, f"text leaves the driver as sharp outlines: gray {g:.1f}% of the ink, {n} pictures on the page")
if not OLD:
    d = P.differs(doc, paper, pr, placed)
    check(all(x[1] <= 12 for x in d), f"paper looks like the page (page, cells that differ, share sent as picture): {d}")
    check(all(s < .25 for i, _, s in d if i != 5), "only the transparent parts are sent as a picture")
    out, pr, placed = to_paper(doc, "image", as_image=True); d = P.differs(doc, pymupdf.open("pdf", out.read_bytes()), pr, placed)
    check(all(x[1] <= 12 for x in d), f"'print as a picture': same look {d}")
print("RESULT:", "FAIL" if bad else "PASS"); sys.stdout.flush(); os._exit(1 if bad else 0)
