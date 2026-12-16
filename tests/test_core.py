"""ทดสอบ: ไฟล์เสีย 3 แบบ + OCR ไทยจากหน้าสแกน."""
import sys, pathlib, re
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import pymupdf
from core.repair import open_pdf, save_clean
from core.ocr import ocr_document
from core.paths import find_tessdata, find_tesseract_exe

TMP = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp")
FONT = "/usr/share/fonts/opentype/tlwg/Loma.otf"
TH = "ใบแจ้งหนี้ เลขที่ 2569/001\nบริษัท ตัวอย่าง จำกัด\nจำนวนเงินรวมทั้งสิ้น 15,000 บาท"

def make_good():
    d = pymupdf.open(); p = d.new_page()
    p.insert_font(fontname="th", fontfile=FONT)
    p.insert_text((72, 100), TH, fontname="th", fontsize=20)
    return d.tobytes()

good = make_good()
cases = {
    "xref เสีย (offset ผิด)": re.sub(rb"startxref\s+\d+", b"startxref\n999999", good),
    "ไฟล์ขาดท้าย (ตาราง xref/trailer หาย)": good[: good.rfind(b"xref")],
    "ขยะหน้า header": b"GARBAGE\r\n" * 50 + good,
}
for name, data in cases.items():
    f = TMP / "bad.pdf"; f.write_bytes(data)
    r = open_pdf(str(f))
    txt = r.doc[0].get_text() if r.ok else ""
    ok = r.ok and "15,000" in txt
    print(f"[{'ผ่าน' if ok else 'ไม่ผ่าน'}] {name}: วิธี={r.method} ซ่อม={r.repaired} หน้า={r.pages}")
    if ok:
        save_clean(r.doc, str(TMP / "fixed.pdf"))
        assert pymupdf.open(str(TMP / "fixed.pdf")).is_repaired is False

# OCR: ทำหน้า "สแกน" (ภาพล้วน ไม่มีข้อความ)
src = pymupdf.open("pdf", good)
pix = src[0].get_pixmap(dpi=200)
scan = pymupdf.open(); sp = scan.new_page(width=src[0].rect.width, height=src[0].rect.height)
sp.insert_image(sp.rect, pixmap=pix)
assert scan[0].get_text().strip() == ""
out, text, log = ocr_document(scan, find_tessdata(), find_tesseract_exe())
print("--- OCR ---"); print(text.strip())
words = ["ใบแจ้งหนี้", "บริษัท", "จำกัด", "เลขที่", "15,000", "บาท"]
hit = [w for w in words if w in text]
print(f"[{'ผ่าน' if len(hit)==len(words) else 'ไม่ผ่าน'}] OCR พบคำ {len(hit)}/{len(words)}: {hit}")
print("ค้นหาในไฟล์ผลลัพธ์ 'บาท':", "ค้นหาได้" if out[0].search_for("บาท") or "บาท" in out[0].get_text() else "ค้นหาไม่ได้")
