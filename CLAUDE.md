# PDFThai

- อ่าน `docs/LESSONS.md` ก่อนแก้โค้ด (มีปัญหา = ค้นอาการในนั้นก่อน) — กฎข้อ 1–30 ห้ามฝ่าฝืน และเพิ่มแถวทุกครั้งที่แก้บั๊ก
- ผู้ใช้ตาบอดสี (ส้ม/แดง): สถานะต้องมีข้อความกำกับ ห้ามใช้สีอย่างเดียว
- ทดสอบ: `QT_QPA_PLATFORM=offscreen python3 app.py --selftest` แล้วดู `selftest.txt` (หน้าจอ: `core/selftest_gui.py`, ของบนหน้า/หน้าที่หมุน/รูป: `core/selftest_page.py`, แก้ข้อความ: `core/selftest_text.py`, กรอบข้อความ/ข้อความทับกัน/ดันเนื้อหา: `core/selftest_box.py`, บทเรียนเก่า: `core/selftest_lessons.py`, พิมพ์: `core/selftest_print.py`, คำสั่งพื้นฐาน/แท็บ/ซูม: `core/selftest_basic.py`, บันทึกเป็นอีกไฟล์/ชื่อไฟล์: `core/selftest_save.py`, ฟอนต์ไทยที่มากับโปรแกรม: `core/selftest_font.py`, ไฟล์จาก Crystal Reports (สระ/วรรณยุกต์ที่ไฟล์จดผิด): `core/selftest_crystal.py`, ภาษาที่ OCR อ่าน/แผงเลือกภาษา/ตัวจีน: `core/selftest_lang.py`, OCR ซ้ำกับข้อความเดิม/หน้าถูกแก้ระหว่างอ่าน: `core/selftest_ocr.py`, ช่อง □ ○ ของแบบฟอร์ม: `core/selftest_cells.py`, รูปวาด/ถูก/กากบาท: `core/selftest_draw.py`, อื่นๆ: `core/selftest.py`)
- push ขึ้น `main` = CI build บน Windows และออก release ให้ผู้ใช้ทันที (ยกเว้นแก้เฉพาะ `.md` / `docs/`)
- ข้อความที่ผู้ใช้เห็นทุกคำผ่าน `tr("…")` และเพิ่มคำแปลใน `core/i18n.py`; ข้อความของผู้ใช้ห้ามแปล; ตัวแปลห้ามแตะหน้าต่าง (กฎ 22–23). ทดสอบหน้าอังกฤษ: `python3 tests/ci_english_check.py`
- สีทุกสีของหน้าต่างอยู่ใน `core/chrome.py` (`THEMES` / `PAPER`) อ่านผ่าน `chrome.color()` / `chrome.paper()`; ห้ามเขียนรหัสสีที่อื่น (กฎ 25, `core/selftest_theme.py` วัดความชัดทุกหน้าต่างทั้งสองธีม)
- ห้ามใช้ numpy / pandas (ไม่ได้แพ็กไปกับโปรแกรม)
- `fonts/thai/`: ห้ามแก้ไฟล์ฟอนต์และห้ามลบไฟล์สัญญาอนุญาต; ห้ามเปลี่ยนชื่อ `PDFThai-windows.zip` (ลิงก์ดาวน์โหลดใน README ใช้ชื่อนี้)
