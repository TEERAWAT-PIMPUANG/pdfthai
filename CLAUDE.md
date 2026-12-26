# PDFThai

- อ่าน `docs/LESSONS.md` ก่อนแก้โค้ด (มีปัญหา = ค้นอาการในนั้นก่อน) — กฎข้อ 1–21 ห้ามฝ่าฝืน และเพิ่มแถวทุกครั้งที่แก้บั๊ก
- ผู้ใช้ตาบอดสี (ส้ม/แดง): สถานะต้องมีข้อความกำกับ ห้ามใช้สีอย่างเดียว
- ทดสอบ: `QT_QPA_PLATFORM=offscreen python3 app.py --selftest` แล้วดู `selftest.txt` (หน้าจอ: `core/selftest_gui.py`, ของบนหน้า/หน้าที่หมุน/รูป: `core/selftest_page.py`, แก้ข้อความ: `core/selftest_text.py`, กรอบข้อความ/ข้อความทับกัน/ดันเนื้อหา: `core/selftest_box.py`, บทเรียนเก่า: `core/selftest_lessons.py`, พิมพ์: `core/selftest_print.py`, คำสั่งพื้นฐาน/แท็บ/ซูม: `core/selftest_basic.py`, อื่นๆ: `core/selftest.py`)
- push ขึ้น `main` = CI build บน Windows และออก release ให้ผู้ใช้ทันที (ยกเว้นแก้เฉพาะ `.md` / `docs/`)
- ห้ามใช้ numpy / pandas (ไม่ได้แพ็กไปกับโปรแกรม)
