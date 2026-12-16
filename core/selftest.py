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
    except Exception as e:
        import traceback
        fails += 1; lines.append("[FAIL] exception\n" + traceback.format_exc())
    lines.insert(0, "RESULT: " + ("PASS" if fails == 0 else f"FAIL ({fails})"))
    out.write_text("\n".join(lines), encoding="utf-8")
    return 0 if fails == 0 else 1
