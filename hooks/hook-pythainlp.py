# แทน hook ของ pyinstaller-hooks-contrib (ที่ดึงโมเดลทั้งหมด ~45 MB)
# PDFThai ใช้แค่ตัดคำ newmm -> ต้องการเพียงพจนานุกรม + stopwords (โหลดตอน import)
from PyInstaller.utils.hooks import collect_data_files

datas = collect_data_files("pythainlp", includes=["corpus/words_th.txt", "corpus/stopwords_th.txt"])
hiddenimports = ["pythainlp.tokenize.newmm"]
