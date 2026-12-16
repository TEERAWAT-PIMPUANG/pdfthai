"""CI: ลงทะเบียนเปิดไฟล์ PDF + ไอคอน (HKCU) แล้วอ่านกลับ จากนั้นลบทิ้ง."""
import sys
import winreg
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import winassoc  # noqa: E402

exe = str(Path(sys.argv[1]).resolve() / "PDFThai.exe")
winassoc.register(exe)
H = winreg.HKEY_CURRENT_USER
cmd = winassoc.registered_command()
icon = winassoc._get(H, rf"Software\Classes\{winassoc.PROGID}\DefaultIcon")
owp = winassoc._get(H, r"Software\Classes\.pdf\OpenWithProgids", winassoc.PROGID)
reg = winassoc._get(H, r"Software\RegisteredApplications", "PDFThai")
ok = cmd == f'"{exe}" "%1"' and icon and "pdfthai.ico" in icon.lower() and owp == "" and reg == winassoc.CAPS
print("command:", cmd); print("icon:", icon); print("registered:", reg)
winassoc.unregister()
gone = winassoc.registered_command() is None
print("RESULT:", "PASS" if ok and gone else "FAIL")
sys.exit(0 if ok and gone else 1)
