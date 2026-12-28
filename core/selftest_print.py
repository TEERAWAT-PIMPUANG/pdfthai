"""เทสต์การพิมพ์: ตัวหนังสือออกเป็นลายเส้นคม และสิ่งที่พิมพ์เหมือนหน้าในไฟล์ (เอกสารสมมติทั้งหมด).
tests/ci_print_check.py ใช้ตัวช่วยชุดเดียวกันกับไดรเวอร์เครื่องพิมพ์จริงของ Windows"""
from __future__ import annotations

import tempfile
from pathlib import Path

import pymupdf
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage, QPageSize, QPainter, QTransform
from PySide6.QtPrintSupport import QPrinter

from . import printjob as J
from . import printvec
from .paths import app_dir
from .selftest_gui import check

WORDS = "บริษัท ตัวอย่าง จำกัด น้ำหนัก ค่าขนส่ง 1,234.50 Sample text"
TEXT_AREA = pymupdf.Rect(40, 60, 560, 480)       # หน้าแรกของ sample(): ตัวหนังสือดำล้วน


def sample() -> pymupdf.Document:
    """0 ตัวหนังสือ+ตาราง+ดำ CMYK, 1 ไฮไลต์+โปร่งใส+รูปพื้นใส, 2 แนวนอน, 3 หน้าที่หมุน, 4 สแกน, 5 พื้นหลังไล่สีทั้งหน้า, 6 แฟกซ์ขาวดำ."""
    d = pymupdf.open(); font = str(app_dir() / "fonts" / "Sarabun-Regular.ttf")

    def page(w=595, h=842, n=14):
        p = d.new_page(width=w, height=h); p.insert_font("s", font)
        for i in range(n):
            p.insert_text((50, 80 + i * 28), f"{i + 1} {WORDS}", fontname="s", fontsize=9 + i % 6)
        return p
    p = page()
    for i in range(6):
        p.draw_line((50, 500 + i * 24), (545, 500 + i * 24), width=.5)
    for i in range(5):
        p.draw_line((50 + i * 123.75, 500), (50 + i * 123.75, 620), width=.5)
    p.draw_rect((50, 660, 300, 700), color=(0, 0, 1), fill=(.9, .95, 1), width=1)
    p.insert_text((60, 685), "CMYK 0123", fontsize=14, color=(0, 0, 0, 1))
    p = page(); p.add_highlight_annot(p.search_for("Sample")[:3])
    p.draw_rect((60, 520, 300, 600), color=None, fill=(1, 0, 0), fill_opacity=.3)
    pic = app_dir() / "assets" / "icon.png"
    if pic.exists():
        p.insert_image((350, 520, 450, 620), filename=str(pic))
    page(842, 595, 8)
    page().set_rotation(90)
    scan = d[0].get_pixmap(dpi=200, colorspace="gray"); p = d.new_page(); p.insert_image(p.rect, pixmap=scan)
    p = page(960, 540, 8); x = d.get_new_xref()
    d.update_object(x, "<</ShadingType 2/ColorSpace/DeviceRGB/Coords[0 0 960 540]/Extend[true true]"
                       "/Function<</FunctionType 2/Domain[0 1]/C0[1 1 1]/C1[.7 .8 1]/N 1>>>>")
    kind, v = d.xref_get_key(p.xref, "Resources"); at = (int(v.split()[0]), "") if kind == "xref" else (p.xref, "Resources/")
    d.xref_set_key(at[0], at[1] + "Shading", f"<</Sh1 {x} 0 R>>")
    c = p.get_contents()[0]; d.update_stream(c, b"q /Sh1 sh Q\n" + d.xref_stream(c))
    p = d.new_page(); w, h = scan.width // 8 * 8, scan.height; n = scan.stride; s = scan.samples; x = d.get_new_xref()   # แฟกซ์: แม่พิมพ์ 1 บิต
    rows = (s[y * n:y * n + w].translate(bytes([49] * 128 + [48] * 128)) for y in range(h))
    d.update_object(x, f"<</Type/XObject/Subtype/Image/ImageMask true/Width {w}/Height {h}/BitsPerComponent 1/Decode[1 0]>>")
    d.update_stream(x, b"".join(int(r, 2).to_bytes(w // 8, "big") for r in rows))
    p.insert_text((50, 20), " "); kind, v = d.xref_get_key(p.xref, "Resources"); at = (int(v.split()[0]), "") if kind == "xref" else (p.xref, "Resources/")
    d.xref_set_key(at[0], at[1] + "XObject", f"<</Fax {x} 0 R>>"); d.update_stream(p.get_contents()[0], b"q 0 g 595 0 0 842 0 0 cm /Fax Do Q")
    return pymupdf.open("pdf", d.tobytes())


def send(doc, printer: QPrinter, **opts) -> list:
    """พิมพ์ทุกหน้า. -> [(หน้า, กรอบบนกระดาษ, หมุน, สัดส่วนที่ส่งเป็นภาพ)]."""
    placed = []; real = J.print_page

    def spy(painter, page, target, rotate, *a):
        share = real(painter, page, target, rotate, *a); placed.append((page.number, target, rotate, share)); return share
    J.print_page = spy
    try:
        J.paint_pages(doc, printer, J.PrintOptions(pages=list(range(len(doc))), **opts))
    finally:
        J.print_page = real
    return placed


def gray_share(page, clip) -> float:
    """% จุดเทาในหมึก เมื่อเครื่องพิมพ์ 600 จุดวาดหน้านี้ (ตัวอักษรดำล้วนที่เป็นลายเส้น = 0; ภาพขอบนุ่ม = 50 -> เบลอบนกระดาษ)."""
    mu = pymupdf.mupdf; mu.fz_set_aa_level(0)
    try:
        b = page.get_pixmap(dpi=600, clip=clip, colorspace="gray").samples
    finally:
        mu.fz_set_aa_level(8)
    return _gray(b)


def _gray(b: bytes) -> float:
    n = lambda lo, hi: len(b) - len(b.translate(None, bytes(range(lo, hi))))
    return 100 * n(31, 225) / max(1, n(0, 225))


def differs(doc, paper, printer: QPrinter, placed) -> list:
    """[(หน้า, จำนวนช่องที่กระดาษไม่เหมือนไฟล์, สัดส่วนที่ส่งเป็นภาพ)]."""
    res = printer.resolution(); corner = printer.pageLayout().paintRectPixels(res).topLeft(); out = []
    for (i, target, rot, share), sheet in zip(placed, paper):
        x = sheet.get_pixmap(dpi=120); got = QImage(x.samples, x.width, x.height, x.stride, QImage.Format_RGB888).copy()
        want = QImage(got.size(), QImage.Format_RGB32); want.fill(Qt.white)
        im = J.render_page(doc[i], 200, True, False); im = im.transformed(QTransform().rotate(-90)) if rot else im
        p = QPainter(want); p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.scale(120 / res, 120 / res); p.translate(corner); p.drawImage(target, im); p.end()
        w, h = got.width() // 6, got.height() // 6
        a, b = [y.scaled(w * 6, h * 6).scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).convertToFormat(QImage.Format_RGB888) for y in (got, want)]
        n = a.bytesPerLine(); a, b = bytes(a.constBits()), bytes(b.constBits())
        out.append((i, sum(1 for y in range(h) for k in range(y * n, y * n + 3 * w) if abs(a[k] - b[k]) > 45), round(share, 2)))
    return out


def on_paper(doc, **opts):
    """พิมพ์ลงกระดาษจำลอง (PDF 600 จุด). -> (กระดาษ, เครื่องพิมพ์, placed)."""
    f = Path(tempfile.mkdtemp(prefix="pdftprint")) / "paper.pdf"
    pr = QPrinter(QPrinter.HighResolution); pr.setOutputFormat(QPrinter.PdfFormat); pr.setResolution(600)
    pr.setOutputFileName(str(f)); pr.setPageSize(QPageSize(QPageSize.A4))
    placed = send(doc, pr, **opts); paper = pymupdf.open("pdf", f.read_bytes()); f.unlink(); f.parent.rmdir()
    return paper, pr, placed


@check("print: text leaves as sharp outlines (no gray edges), every kind of page looks the same on paper, only what is transparent goes out as a picture")
def _(b):
    doc = sample(); paper, pr, placed = on_paper(doc); d = differs(doc, paper, pr, placed)
    gray = gray_share(paper[0], TEXT_AREA); pics = len(paper[0].get_images())
    small = gray_share(paper[1], pymupdf.Rect(40, 440, 330, 480))
    words = len(paper[5].get_drawings()); shade = sum(x[2] * x[3] for x in paper[5].get_images()) / (placed[5][1].width() * placed[5][1].height())
    black = gray_share(paper[0], pymupdf.Rect(64, 658, 150, 684))
    ok = (len(paper) == len(doc) == len(placed) and gray < 1 and small < 1 and black < 1 and shade < .3 and pics == 0 and all(n <= 12 for _, n, _ in d)
          and all(s < .25 for i, _, s in d if i != 5) and words >= 8)
    return ok, f"gray {gray:.1f}% (was 50%), CMYK black {black:.1f}%, shading sent with {shade:.2f} of the dots, pictures {pics}, page/differs/picture share {d}, words over a shaded page as outlines: {words}"


@check("print as a picture: same look, text edges stay hard; black and white prints no colour; a 1200-dot printer gets whole dots")
def _(b):
    doc = sample(); paper, pr, placed = on_paper(doc, as_image=True); d = differs(doc, paper, pr, placed)
    edge = _gray(b"".join(pymupdf.Pixmap(paper, x[0]).samples for x in paper[0].get_images()))
    paper, pr, placed = on_paper(doc, grayscale=True); colour = 0
    for sheet in paper:
        s = sheet.get_pixmap(dpi=40).samples; colour += sum(1 for r, g, u in zip(s[::3], s[1::3], s[2::3]) if max(r, g, u) - min(r, g, u) > 3)
    im = QImage(1200, 1200, QImage.Format_RGB32); im.fill(Qt.white); p = QPainter(im); o = J.PrintOptions([0], as_image=True)
    J.print_page(p, doc[0], QRectF(-1000, -1000, 9917, 14033), False, o, 1200, printvec.Glyphs()); p.end()
    pairs = [im.pixel(x, y) == im.pixel(x + 1, y) == im.pixel(x, y + 1) for y in range(0, 1200, 8) for x in range(0, 1200, 4)]
    dark = sum(1 for y in range(0, 1200, 8) for x in range(0, 1200, 4) if im.pixelColor(x, y).lightness() < 60)
    ok = all(n <= 12 for _, n, _ in d) and edge < 12 and colour == 0 and all(pairs) and dark > 200
    return ok, f"page/differs {[x[:2] for x in d]}, gray {edge:.0f}% (thin table lines), coloured dots in black and white {colour}, 1200 dots: {sum(pairs)}/{len(pairs)} whole, ink {dark}"


@check("print: a letter that cannot be drawn as an outline is noticed before printing and that spot goes out as a picture")
def _(b):
    doc = pymupdf.open(); p = doc.new_page(); p.insert_text((60, 100), "TOTAL 48,500 THB", fontsize=11); real = printvec.Glyphs.get; hidden = []

    def broken(self, font, gid):
        g = real(self, font, gid)
        if g is not None and g.elementCount():
            hidden.append(gid) if not hidden else None
            return printvec.QPainterPath() if gid == hidden[0] else g
        return g
    printvec.Glyphs.get = broken
    try:
        paper, pr, placed = on_paper(doc); d = differs(doc, paper, pr, placed)
    finally:
        printvec.Glyphs.get = real
    whole, _, plain = on_paper(doc)
    return bool(hidden) and d[0][1] == 0 and 0 < placed[0][3] < .05 and plain[0][3] == 0 and len(paper[0].get_images()) > 0, f"spots that differ {d[0][1]}, sent as picture {placed[0][3]:.4f}, normal page {plain[0][3]}"


@check("print dialog: the preview is as sharp as the page on the screen, the default printer is named in the chosen language")
def _(b):
    from PySide6.QtGui import QPageSize as S
    from . import printdialog as D
    real = D.printers.names; D.printers.names = lambda: (["Office"], "Office")
    tr = D.tr; D.tr = lambda s: "<" + tr(s) + ">"
    try:
        doc = sample(); w = D.PrintDialog(None, doc, 0, []); label = w.cb_printer.itemText(0); k = w.devicePixelRatioF()
        im = w._preview_pixmap(0).toImage().convertToFormat(QImage.Format_Grayscale8); im.setDevicePixelRatio(1); w.deleteLater()
    finally:
        D.printers.names, D.tr = real, tr
    paper = S(S.A4).size(S.Point); z = im.width() / paper.width(); area = QRectF(12 * z, 12 * z, im.width() - 24 * z, im.height() - 24 * z)
    want = QImage(im.size(), QImage.Format_Grayscale8); want.fill(255); p = QPainter(want); p.setRenderHint(QPainter.SmoothPixmapTransform)
    t = J.place(595, 842, area, 72 * z, J.PrintOptions([0]), False); big = J.render_page(doc[0], round(72 * t.width() / 595 * 8), True, True)
    p.drawImage(t.toAlignedRect(), big.scaled(t.toAlignedRect().size(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)); p.end()
    x0, y0, x1, y1 = int(50 * z), int(70 * z), int(400 * z), int(480 * z)
    pts = [(im.pixelColor(x, y).lightness(), want.pixelColor(x, y).lightness()) for y in range(y0, y1) for x in range(x0, x1)]
    off = sum(abs(a - c) for a, c in pts) / max(1, sum(255 - c for _, c in pts))
    return off < .5 and label.startswith("Office<"), f"difference from a perfect small picture: {off:.2f} of the ink, printer: {label}"


@check("network printers: the print window opens at once and never stands still, only the chosen printer is contacted; Print waits, goes on by itself, can be cancelled; no answer is told in words; settings made in the printer's own window are kept")
def _(b):
    import threading
    import time
    from PySide6.QtWidgets import QDialog, QMessageBox
    from . import printdialog as D
    gate, ready, seen, said, bad, opened = {n: threading.Event() for n in "ABC"}, threading.Event(), [], [], [], []
    here = threading.get_ident(); answer = {"A": "", "B": "1722", "C": ""}

    def knock(name):
        seen.append((name, threading.get_ident() != here)); gate[name].wait(5); return answer[name]

    class Fake(QPrinter):
        def __init__(self, name):
            super().__init__(QPrinter.HighResolution); self.setOutputFormat(QPrinter.PdfFormat); self.of = name; opened.append(name)

        def printerName(self):
            return self.of

        def setDuplex(self, d):                      # เครื่องพิมพ์ PDF ของ Qt ไม่จำค่านี้
            self.two = d

        def duplex(self):
            return getattr(self, "two", QPrinter.DuplexNone)

    class Own:                                       # หน้าต่างตั้งค่าของ Windows: ผู้ใช้เลือก A3 สองหน้า
        def __init__(self, printer, _):
            self.p = printer

        def setWindowTitle(self, _):
            pass

        def exec(self):
            self.p.setPageSize(QPageSize(QPageSize.A3)); self.p.setDuplex(QPrinter.DuplexLongSide); self.p.tray = "3"; return QDialog.Accepted
    keep = [(D.printers, n, getattr(D.printers, n)) for n in ("names", "pick", "knock", "open_printer")] + [(D, "QPrintDialog", D.QPrintDialog), (QMessageBox, "warning", QMessageBox.warning)]
    D.printers.names, D.printers.knock, D.printers.open_printer, D.QPrintDialog = lambda: (list("ABC"), "A"), knock, Fake, Own
    QMessageBox.warning = staticmethod(lambda *a, **k: said.append(a[2]))
    doc = pymupdf.open(); doc.new_page(); doc.new_page()
    need = lambda ok, what: bad.extend([] if ok else [what])

    def fresh():
        t = time.monotonic(); w = D.PrintDialog(None, doc, 0, []); w.show(); b.pump(30); need(time.monotonic() - t < 1.5, "slow to open"); return w
    try:
        w = fresh(); need(not opened, "a printer was opened before the window was shown"); b.until(lambda: seen); spot = w.lb_wait.geometry()
        need(b.until(lambda: "[" in w.lb_wait.text()), "does not say it is waiting"); need(w.lb_wait.geometry() == spot, "the window moved")
        w.btn_print.click(); b.pump(50); need(w.isVisible() and not w.btn_print.isEnabled(), "Print did not wait"); one = w.lb_wait.text()
        w.ed_range.setText("2"); w.rb_custom.setChecked(True); need(not w.btn_print.isEnabled(), "Print twice while waiting"); gate["A"].set()
        need(b.until(lambda: not w.isVisible()) and w.result() == QDialog.Accepted and w.opts.pages == [1] and opened == ["A"], f"did not go on: {opened}")
        need(seen == [("A", True)], f"contacted {seen}"); w.deleteLater()
        gate["A"].clear(); w = fresh(); w.btn_print.click(); b.pump(30); w.reject(); gate["A"].set(); b.pump(300); need(w.result() == QDialog.Rejected and opened == ["A"] and not said, "printed after Cancel"); w.deleteLater()
        gate["A"].clear(); w = fresh(); w.btn_print.click(); w.cb_printer.setCurrentIndex(1); need(w.btn_print.isEnabled(), "still waiting for the printer that was left"); b.pump(30); gate["A"].set(); b.pump(300)      # เปลี่ยนใจไปตัวอื่นระหว่างรอ
        need(w.isVisible() and opened == ["A"], "printed on the printer that was left"); w.btn_print.click(); gate["B"].set()
        need(b.until(lambda: said) and w.isVisible() and w.btn_print.isEnabled() and "1722" in w.lb_wait.text(), f"no answer: {said}, {w.lb_wait.text()}")
        w.cb_printer.setCurrentIndex(2); gate["C"].set(); w.btn_props.click(); need(b.until(lambda: opened[-1] == "C" and w.cb_paper.currentText() == "A3"), "paper chosen in the printer's window is not taken over")
        w.btn_print.click(); need(b.until(lambda: not w.isVisible()) and opened == ["A", "C"] and w.printer.tray == "3" and w.printer.duplex() == QPrinter.DuplexLongSide and w.printer.pageLayout().pageSize().id() == QPageSize.A3,
                                  f"settings of the printer's window lost: {opened}"); w.deleteLater()
        answer["A"] = D.printers.OFFLINE; w = fresh(); need(b.until(lambda: "[" in w.lb_wait.text()), "offline is not told"); two = w.lb_wait.text(); w.btn_print.click()
        need(b.until(lambda: not w.isVisible()) and w.result() == QDialog.Accepted, "an offline printer must still take the job (it waits in the queue)"); w.deleteLater()
        D.printers.names = lambda: (list("ABC"), ""); D.printers.pick = lambda: (seen.append(("?", threading.get_ident() != here)), ready.wait(5), "C")[2]      # ไม่มีค่าเริ่มต้น
        w = fresh(); need(w.cb_printer.currentIndex() == -1 and not w.btn_print.isEnabled() and b.until(lambda: "[" in w.lb_wait.text()), "no default printer: not told"); ready.set()
        need(b.until(lambda: w.cb_printer.currentData() == "C") and w.btn_print.isEnabled() and w.lb_wait.text() == "", "the printer Windows chose is not selected"); w.deleteLater()
        ready.clear(); w = fresh(); w.cb_printer.setCurrentIndex(0); b.pump(30); ready.set(); b.pump(200); need(w.cb_printer.currentData() == "A", "own choice was changed"); w.deleteLater()
        need(all(t for _, t in seen), "a printer was contacted on the main thread")
    finally:
        for g in (*gate.values(), ready):
            g.set()
        for o, n, v in keep:
            setattr(o, n, v)
    return not bad, f"{bad[:4]} | {one} | {two}"
