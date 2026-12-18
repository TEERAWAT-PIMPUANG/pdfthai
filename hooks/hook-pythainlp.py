# แทน hook ของ pyinstaller-hooks-contrib (ที่ดึงโมเดลทั้งหมด ~45 MB)
# PDFThai ใช้แค่ตัดคำ newmm -> ต้องการเพียงพจนานุกรม + stopwords (โหลดตอน import)
# + ความถี่คำ TNC (1.6 MB) ไว้ซ่อมวรรณยุกต์ที่ OCR อ่านหล่น (core/thaifix.py)
from PyInstaller.utils.hooks import collect_data_files

datas = collect_data_files("pythainlp", includes=["corpus/words_th.txt", "corpus/stopwords_th.txt", "corpus/tnc_freq.txt"])
hiddenimports = ["pythainlp.tokenize.newmm", "pythainlp.corpus.tnc"]
