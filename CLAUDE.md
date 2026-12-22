# PDFThai

- อ่าน `docs/LESSONS.md` ก่อนแก้โค้ด — กฎข้อ 1–10 ห้ามฝ่าฝืน และเพิ่มแถวทุกครั้งที่แก้บั๊ก
- ผู้ใช้ตาบอดสี (ส้ม/แดง): สถานะต้องมีข้อความกำกับ ห้ามใช้สีอย่างเดียว
- ทดสอบ: `QT_QPA_PLATFORM=offscreen python3 app.py --selftest` แล้วดู `selftest.txt`
- push ขึ้น `main` = CI build บน Windows และออก release ให้ผู้ใช้ทันที (ยกเว้นแก้เฉพาะ `.md` / `docs/`)
- ห้ามใช้ numpy / pandas (ไม่ได้แพ็กไปกับโปรแกรม)
