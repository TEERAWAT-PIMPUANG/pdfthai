"""หาโฟลเดอร์ของโปรแกรม (รองรับทั้งรันจากซอร์สและแบบ portable ที่แพ็กด้วย PyInstaller)."""
import os
import sys
from pathlib import Path


def app_dir() -> Path:
    """โฟลเดอร์ที่ไฟล์ .exe (หรือ app.py) อยู่ — ใช้หา tessdata ที่วางไว้ข้างโปรแกรม."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def find_tesseract_exe() -> str | None:
    """tesseract.exe แบบ portable ใน ./tesseract/ ข้างโปรแกรม -> ที่ติดตั้งในระบบ."""
    import shutil
    for name in ("tesseract.exe", "tesseract"):
        cand = app_dir() / "tesseract" / name
        if cand.exists():
            return str(cand)
    return shutil.which("tesseract")


def find_tessdata() -> str | None:
    """ลำดับการหา: ./tessdata ข้างโปรแกรม -> TESSDATA_PREFIX -> ที่ติดตั้งในระบบ."""
    local = app_dir() / "tessdata"
    if (local / "tha.traineddata").exists():
        return str(local)
    env = os.environ.get("TESSDATA_PREFIX")
    if env and (Path(env) / "tha.traineddata").exists():
        return env
    try:
        import pymupdf
        found = pymupdf.get_tessdata()
        if found and (Path(found) / "tha.traineddata").exists():
            return found
    except Exception:
        pass
    return None
