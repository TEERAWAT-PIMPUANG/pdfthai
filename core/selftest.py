"""ทดสอบตัวเองแบบไม่เปิดหน้าจอ: PDFThai.exe --selftest -> เขียนผลลง selftest.txt ข้างโปรแกรม."""
import re

import pymupdf

from .ocr import ocr_document
from .paths import app_dir, find_tessdata, find_tesseract_exe
from .repair import open_pdf

TH = "ใบแจ้งหนี้ เลขที่ 2569/001\nบริษัท ตัวอย่าง จำกัด\nจำนวนเงินรวมทั้งสิ้น 15,000 บาท"


def run() -> int:
    out = app_dir() / "selftest.txt"
    lines, fails = [], 0
    try:
        font = app_dir() / "fonts" / "Sarabun-Regular.ttf"
        d = pymupdf.open(); p = d.new_page()
        p.insert_font(fontname="th", fontfile=str(font))
        p.insert_text((72, 100), TH, fontname="th", fontsize=20)
        pix = p.get_pixmap(dpi=300)
        scan = pymupdf.open(); sp = scan.new_page(width=p.rect.width, height=p.rect.height)
        sp.insert_image(sp.rect, pixmap=pix)
        broken = re.sub(rb"startxref\s+\d+", b"startxref\n999999", scan.tobytes())
        f = app_dir() / "_selftest_broken.pdf"; f.write_bytes(broken)
        r = open_pdf(str(f)); f.unlink()
        ok = r.ok and r.repaired
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] repair broken xref")
        td, exe = find_tessdata(), find_tesseract_exe()
        lines.append(f"tessdata={td} tesseract={exe}")
        doc, text, _ = ocr_document(r.doc, td, exe)
        hit = [w for w in ("บริษัท", "15,000", "บาท") if w in text]
        ok = len(hit) == 3 and bool(doc[0].search_for("บริษัท"))
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] thai ocr + search: {hit}")
        lines.append("OCR text:\n" + text)

        # แก้ข้อความเดิม (ไทย) แล้วบันทึก-เปิดใหม่ ต้องอ่าน/ค้นหาได้ถูกต้องและ baseline ไม่เลื่อน
        from .textedit import find_line, replace_line
        from .thaitext import search_page
        e = pymupdf.open(); ep = e.new_page()
        ep.insert_font(fontname="th", fontfile=str(font))
        ep.insert_text((72, 100), "ราคา 888 บาท", fontname="th", fontsize=16)
        ep.insert_text((72, 120), "บรรทัดถัดไป", fontname="th", fontsize=16)
        ln = find_line(ep, pymupdf.Point(90, 96))
        new = "ราคา 999 บาท ทั้งสิ้น"
        er = replace_line(e, ln, new)
        e2 = pymupdf.open("pdf", e.tobytes(garbage=4, deflate=True))
        got = find_line(e2[0], pymupdf.Point(90, 96))
        ok = (er.ok and got is not None and got.text == new and abs(got.origin.y - 100) < 0.5
              and bool(search_page(e2[0], "ทั้งสิ้น")) and "บรรทัดถัดไป" in e2[0].get_text())
        fails += not ok
        lines.append(f"[{'PASS' if ok else 'FAIL'}] edit thai text: {got.text if got else None!r} font={er.font_label}")

        # พิมพ์ (ส่งออกเป็น PDF ผ่านระบบพิมพ์ของ Qt) — 2 หน้า: แนวตั้ง + แนวนอน
        from PySide6.QtWidgets import QApplication
        from PySide6.QtPrintSupport import QPrinter
        from PySide6.QtGui import QPageSize
        from .printjob import PrintOptions, paint_pages
        _app = QApplication.instance() or QApplication([])
        pd = pymupdf.open(); pd.new_page(); lp = pd.new_page(width=842, height=595)
        lp.insert_font(fontname="th", fontfile=str(font)); lp.insert_text((50, 80), "ทดสอบพิมพ์", fontname="th", fontsize=20)
        outp = app_dir() / "_selftest_print.pdf"
        pr = QPrinter(QPrinter.HighResolution); pr.setOutputFormat(QPrinter.PdfFormat)
        pr.setOutputFileName(str(outp)); pr.setPageSize(QPageSize(QPageSize.A4))
        n = paint_pages(pd, pr, PrintOptions(pages=[0, 1]))
        po = pymupdf.open(str(outp)); cnt = po.page_count; po.close(); outp.unlink()
        ok = n == 2 and cnt == 2
        fails += not ok
        lines.append(f"[{'PASS' if ok else 'FAIL'}] print 2 pages -> {cnt} sheets")
    except Exception as e:
        import traceback
        fails += 1; lines.append("[FAIL] exception\n" + traceback.format_exc())
    lines.insert(0, "RESULT: " + ("PASS" if fails == 0 else f"FAIL ({fails})"))
    out.write_text("\n".join(lines), encoding="utf-8")
    return 0 if fails == 0 else 1
