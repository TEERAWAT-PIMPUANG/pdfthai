"""ทดสอบตัวเองแบบไม่เปิดหน้าจอ: PDFThai.exe --selftest -> เขียนผลลง selftest.txt ข้างโปรแกรม."""
import re

import pymupdf

from .ocr import ocr_document
from .paths import app_dir, find_tessdata, find_tesseract_exe
from .repair import open_pdf
from .thaitext import FLAGS_TEXT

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

        # v0.6: ตัดคำไทย / แก้ทั้งย่อหน้า / ลายน้ำ+หัวท้าย+Bates / รหัสผ่าน
        from .thaitext import tokenize
        from .textedit import block_lines, replace_block
        from .pagetools import Watermark, HeaderFooter, add_watermark, add_header_footer
        toks = tokenize("บริษัทตัวอย่างจำกัด")
        ok = len(toks) >= 3
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] thai word tokenize: {toks}")
        b = pymupdf.open(); bp = b.new_page()
        bp.insert_font(fontname="th", fontfile=str(font))
        bp.insert_text((72, 100), "ย่อหน้าแรก บรรทัดหนึ่ง", fontname="th", fontsize=14)
        bp.insert_text((72, 118), "บรรทัดสอง", fontname="th", fontsize=14)
        bp.insert_text((72, 300), "ย่อหน้าถัดไปต้องอยู่ครบ", fontname="th", fontsize=14)
        bl = block_lines(bp, find_line(bp, pymupdf.Point(90, 96)))
        para = "ข้อความใหม่ที่ยาวมากสำหรับทดสอบการตัดบรรทัดภาษาไทยอัตโนมัติ " * 4
        rb = replace_block(b, bl, para.strip())
        t = b[0].get_text()
        ok = rb.ok and "ย่อหน้าถัดไปต้องอยู่ครบ" in t and bool(search_page(b[0], "อัตโนมัติ"))
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] paragraph edit: {rb.message}")
        # แก้บนหน้า: ย่อหน้ายาวขึ้น -> ตารางด้านล่างถูกดันลง ไม่ซ้ำ ไม่ทับ
        from .textedit import BlockEditor, BlockOptions, paragraphs_on_page
        q = pymupdf.open(); qp = q.new_page()
        for k, t in enumerate(["Our company is one of the leading logistics providers in",
                               "Thailand, serving customers with end-to-end services under",
                               "ISO 9001: 2015 for your consideration."]):
            qp.insert_text((72, 100 + k * 12), t, fontname="helv", fontsize=10)
        qp.draw_rect(pymupdf.Rect(72, 140, 400, 200), color=(0, 0, 0))
        qp.insert_text((80, 160), "Ocean Freight 888", fontname="helv", fontsize=10)
        pq = [x for x in paragraphs_on_page(qp) if len(x.lines) == 3]
        y_before = qp.search_for("Ocean Freight")[0].y0
        rq = BlockEditor(q, pq[0]).commit(pq[0].text + " ข้อความไทยเพิ่มเติมเพื่อให้ยาวขึ้นอีกหลายบรรทัด" * 4,
                                          BlockOptions(push=True)) if pq else None
        tq = q[0].get_text(flags=FLAGS_TEXT)
        moved = q[0].search_for("Ocean Freight")
        ok = (rq is not None and rq.ok and rq.pushed > 0 and not rq.overlap and tq.count("Ocean Freight") == 1
              and tq.count("Our company") == 1 and moved and moved[0].y0 > y_before + 5
              and bool(search_page(q[0], "ข้อความไทยเพิ่มเติม")))
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] inline edit push-down: {rq and rq.message}")

        # ระบุฟอนต์จากความกว้างตัวอักษร (กรณีชื่อฟอนต์ถูกลบ): Helvetica ต้องจับคู่กับ Arial/Helvetica ได้
        from . import fontdb
        hit = fontdb.identify(pymupdf.Font("helv").buffer, set("The quick brown fox 0123456789"))
        ok = len(fontdb.database()) > 0 and hit is not None and hit[2] < 0.004
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] font identify: {len(fontdb.database())} fonts, match={hit and hit[1]}")

        add_watermark(b, [0], Watermark("สำเนา"))
        n_hf = add_header_footer(b, [0], HeaderFooter(slots={"fr": "{bates}"}, bates_prefix="RCL-"))
        t = b[0].get_text()
        ok = n_hf == 1 and "RCL-000001" in t
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] watermark + bates: {n_hf}")
        enc = b.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="1234", owner_pw="own-9876")
        x = pymupdf.open("pdf", enc)
        ok = x.needs_pass and x.authenticate("1234") > 0 and "RCL-000001" in x[0].get_text()
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] password AES-256")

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
