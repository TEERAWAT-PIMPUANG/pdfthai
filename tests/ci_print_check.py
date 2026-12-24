"""ทดสอบบน Windows จริง (CI): พิมพ์ผ่านระบบพิมพ์ของ Windows แล้วดูสิ่งที่ออกจากไดรเวอร์.
ตัวหนังสือต้องเป็นลายเส้น (ไม่ใช่ภาพขอบเทา = เบลอบนกระดาษ) และทุกหน้าต้องเหมือนต้นฉบับ
ใช้: python tests/ci_print_check.py [โฟลเดอร์โค้ด] [ชื่อเครื่องพิมพ์]   เอกสารเป็นข้อมูลสมมติทั้งหมด"""
import os, pathlib, subprocess, sys, tempfile, time

SRC = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parent.parent).resolve()
PRINTER = sys.argv[2] if len(sys.argv) > 2 else "Microsoft Print to PDF"
sys.path.insert(0, str(SRC)); os.chdir(SRC)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import pymupdf
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPageSize, QPainter, QTransform
from PySide6.QtPrintSupport import QPrinter, QPrinterInfo
from PySide6.QtWidgets import QApplication
from core import printjob as J

qa = QApplication(sys.argv); TMP = pathlib.Path(tempfile.mkdtemp(prefix="pdftprint"))
FONT = str(SRC / "fonts" / "Sarabun-Regular.ttf"); T = "บริษัท ตัวอย่าง จำกัด น้ำหนัก ค่าขนส่ง 1,234.50 Sample text"
OLD = not hasattr(J, "print_page"); bad = []


def sample():
    d = pymupdf.open()
    def page(w=595, h=842, n=14):
        p = d.new_page(width=w, height=h); p.insert_font("s", FONT)
        for i in range(n):
            p.insert_text((50, 80 + i * 28), f"{i + 1} {T}", fontname="s", fontsize=9 + i % 6)
        return p
    p = page()                                                      # 0 ตัวหนังสือ + ตาราง
    for i in range(6):
        p.draw_line((50, 500 + i * 24), (545, 500 + i * 24), width=.5)
    for i in range(5):
        p.draw_line((50 + i * 123.75, 500), (50 + i * 123.75, 620), width=.5)
    p.draw_rect((50, 660, 300, 700), color=(0, 0, 1), fill=(.9, .95, 1), width=1)
    p.insert_text((60, 685), "CMYK 0123", fontsize=14, color=(0, 0, 0, 1))
    p = page()                                                      # 1 ไฮไลต์ โปร่งใส รูปมีพื้นใส
    p.add_highlight_annot(p.search_for("Sample")[:3]); p.draw_rect((60, 520, 300, 600), color=None, fill=(1, 0, 0), fill_opacity=.3)
    p.insert_image((350, 520, 450, 620), filename=str(SRC / "assets" / "icon.png"))
    p = page(842, 595, 8)                                           # 2 แนวนอน
    p = page(); p.set_rotation(90)                                  # 3 หน้าที่ถูกหมุน
    p = d.new_page(); g = d[0].get_pixmap(dpi=200, colorspace="gray"); p.insert_image(p.rect, pixmap=g)   # 4 สแกน
    return pymupdf.open("pdf", d.tobytes())


def to_paper(doc, name, **opts):
    """พิมพ์ผ่านไดรเวอร์จริง. -> (ไฟล์ที่ไดรเวอร์เขียน, เครื่องพิมพ์, [(หน้า, กรอบ, หมุน)])."""
    out = TMP / (name + ".out")                                     # ไม่ใช้ .pdf: Qt จะเขียน PDF เองโดยไม่ผ่านไดรเวอร์
    pr = QPrinter(QPrinter.HighResolution); pr.setPrinterName(PRINTER); pr.setOutputFileName(str(out))
    pr.setOutputFormat(QPrinter.NativeFormat); pr.setPageSize(QPageSize(QPageSize.A4)); placed = []
    if not OLD:
        real = J.print_page
        def spy(painter, page, target, rotate, *a):
            share = real(painter, page, target, rotate, *a); placed.append((page.number, target, rotate, share)); return share
        J.print_page = spy
    t = time.time()
    try:
        n = J.paint_pages(doc, pr, J.PrintOptions(pages=list(range(len(doc))), **opts))
    finally:
        if not OLD:
            J.print_page = real
    size = -1
    for _ in range(120):                                            # ตัวจัดคิวพิมพ์เขียนไฟล์ทีหลัง
        time.sleep(.5); now = out.stat().st_size if out.exists() else 0
        if now and now == size:
            break
        size = now
    print(f"{name}: {n} pages, {pr.resolution()} dpi, {time.time() - t:.1f}s, {size // 1024} KB")
    return out, pr, placed


def gray_share(page, clip):
    """สัดส่วนจุดเทาในหมึก เมื่อเครื่องพิมพ์ 600 จุดวาดหน้านี้ (ตัวอักษรดำล้วนที่เป็นลายเส้น = 0)."""
    mu = pymupdf.mupdf; mu.fz_set_aa_level(0)
    try:
        b = page.get_pixmap(dpi=600, clip=clip, colorspace="gray").samples
    finally:
        mu.fz_set_aa_level(8)
    h = [b.count(bytes([v])) for v in range(256)]; ink = sum(h[:225])
    return 100 * sum(h[31:225]) / max(1, ink)


def differs(doc, paper, pr, placed):
    """จำนวนช่องที่กระดาษไม่เหมือนต้นฉบับ ต่อหน้า."""
    res = pr.resolution(); ml = pr.pageLayout().paintRectPixels(res).topLeft(); out = []
    for (i, target, rot, share), q in zip(placed, paper):
        x = q.get_pixmap(dpi=120); got = QImage(x.samples, x.width, x.height, x.stride, QImage.Format_RGB888).copy()
        want = QImage(got.size(), QImage.Format_RGB32); want.fill(Qt.white)
        im = J.render_page(doc[i], 200, True, False); im = im.transformed(QTransform().rotate(-90)) if rot else im
        p = QPainter(want); p.setRenderHint(QPainter.SmoothPixmapTransform); p.scale(120 / res, 120 / res); p.translate(ml); p.drawImage(target, im); p.end()
        w, h = got.width() // 6, got.height() // 6
        a, b = [y.scaled(w * 6, h * 6).scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).convertToFormat(QImage.Format_RGB888) for y in (got, want)]
        n = a.bytesPerLine(); a, b = bytes(a.constBits()), bytes(b.constBits())
        out.append((i, sum(1 for y in range(h) for k in range(y * n, y * n + 3 * w) if abs(a[k] - b[k]) > 45), round(share, 2)))
    return out


def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what); bad.extend([] if ok else [what])


print("Qt printers:", [p.printerName() for p in QPrinterInfo.availablePrinters()])
doc = sample(); out, pr, placed = to_paper(doc, "vector")
if PRINTER != "Microsoft Print to PDF":
    print("driver file:", out); sys.exit(0)
paper = pymupdf.open("pdf", out.read_bytes())
check(len(paper) == len(doc), f"pages on paper: {len(paper)} of {len(doc)}")
g = gray_share(paper[0], pymupdf.Rect(40, 60, 560, 480)); n = len(paper[0].get_images())
check(g < 1 and n == 0, f"text leaves the driver as sharp outlines: gray {g:.1f}% of the ink, {n} pictures on the page")
if not OLD:
    d = differs(doc, paper, pr, placed)
    check(all(x[1] <= 12 for x in d), f"paper looks like the page (page, cells that differ, share sent as picture): {d}")
    check(all(s < .25 for _, _, s in d), "only the transparent parts are sent as a picture")
    out, pr, placed = to_paper(doc, "image", as_image=True); paper = pymupdf.open("pdf", out.read_bytes()); d = differs(doc, paper, pr, placed)
    g = gray_share(paper[0], pymupdf.Rect(40, 60, 560, 480))
    check(all(x[1] <= 12 for x in d) and g < 1, f"'print as picture': same look {d}, gray {g:.1f}%")
print("RESULT:", "FAIL" if bad else "PASS"); sys.stdout.flush(); os._exit(1 if bad else 0)
