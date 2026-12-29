"""ภาษาหน้าโปรแกรม ไทย/English.

โค้ดเขียนข้อความเป็นภาษาไทยตามเดิม แล้วแปลตอนแสดงผล (setText, เมนู, หน้าต่าง, บันทึกการทำงาน)
- ตรงทั้งข้อความ -> EN[ข้อความ]
- ข้อความที่มีตัวแปร -> แม่แบบ '{}' (แปลค่าตัวแปรที่เป็นไทยซ้ำอีกชั้น)
เปลี่ยนภาษาแล้วต้องเปิดโปรแกรมใหม่ (เหมือน Acrobat)
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

_THAI = re.compile(r"[฀-๿]")


def _settings_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "PDFThai" / "settings.json"


def _read() -> dict:
    """ค่าทั้งหมดในไฟล์ตั้งค่า. ไม่มีไฟล์/ไฟล์เสีย = {}, มีแต่เปิดไม่ได้ (ถูกโปรแกรมอื่นจับไว้) = PermissionError."""
    try:
        d = json.loads(_settings_path().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}


def _load() -> dict:
    for _k in range(3):
        try:
            return _read()
        except PermissionError:
            time.sleep(0.03)
        except Exception:
            break
    return {}


def put(**values) -> bool:
    """จดค่าลงไฟล์ตั้งค่า. ทุกที่ต้องใช้ตัวนี้: เขียนครบก่อนค่อยแทนไฟล์เดิม (เขียนทับตรงๆ แล้วเครื่องดับ = ค่าทุกอย่างและรายการไฟล์ล่าสุดหาย).
    อ่านของเดิมไม่ได้ = ไม่จด (ไม่งั้นค่าอื่นหายหมด). จดไม่ได้ = คืน False ไม่ใช่เหตุให้คำสั่งของผู้ใช้ล้ม."""
    p = _settings_path(); tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")
    for _k in range(5):
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps({**_read(), **values}, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, p)
            return True
        except PermissionError:               # โปรแกรมกันไวรัสจับไฟล์ไว้ชั่วครู่
            time.sleep(0.05)
        except (OSError, TypeError, ValueError):
            break
    try:
        tmp.unlink(missing_ok=True)
    except OSError:
        pass
    return False


def get_lang() -> str:
    lang = os.environ.get("PDFTHAI_LANG") or _load().get("lang", "th")
    return lang if lang in ("th", "en") else "th"


def set_lang(lang: str):
    put(lang=lang)


LANG = get_lang()

EN: dict[str, str] = {
    # v0.6.92
    "รูปที่ไม่มีหน้าไหนแสดง": "Pictures that no page shows", "รูปที่ปิดทับ ลบ หรืออยู่ในหน้าที่ลบไปแล้ว ผู้รับยังดึงออกจากไฟล์ได้": "A picture that was blacked out, deleted or on a deleted page can still be taken out of the file",
    "[เปิดไม่ได้] {}": "[Cannot open] {}", "[เปิดไม่ได้] ไฟล์รูปนี้เสีย — ลบออกแล้วเพิ่มรูปอีกครั้ง": "[Cannot open] This picture file is damaged — delete it and add the picture again",
    # v0.6.89: บันทึกเป็นอีกไฟล์
    "[รอเปิด] {} จะเปิดให้เองเมื่อตอบหน้าต่างที่ถามอยู่ หรืองานที่ทำอยู่เสร็จ": "[Waiting] {} opens by itself when you have answered the open question, or the running job is done",
    "[เปิดอยู่แล้ว] {} อยู่อีกหน้าต่างหนึ่ง": "[Already open] {} is in the other window",
    "บันทึกเป็นอีกไฟล์…": "Save as another file…", "บันทึกเป็นอีกไฟล์": "Save as another file",
    "เก็บงานที่แก้เป็นไฟล์ใหม่ แล้วเปิดคู่กับต้นฉบับที่ยังไม่ถูกแก้": "Keep the edits in a new file, and open it next to the unedited original",
    "[บันทึกแล้ว] {} อยู่แท็บถัดไป": "[Saved] {} is in the next tab",
    "แท็บนี้คือ {} ที่ยังไม่ถูกแก้": "This tab is {}, without the edits",
    "แท็บนี้คือ {} ตามที่บันทึกไว้ล่าสุด": "This tab is {}, as it was last saved",
    "แท็บนี้คือ {} ฉบับล่าสุดที่คนอื่นบันทึกไว้": "This tab is {}, the latest version saved by someone else",
    "งานนี้ยังไม่เคยเป็นไฟล์ จึงไม่มีต้นฉบับให้เปิดคู่": "This work was never a file before, so there is no original to open next to it",
    "เปิดต้นฉบับ {} คู่กันไม่ได้: ไฟล์ถูกย้าย ลบ หรือไดรฟ์ไม่ได้เชื่อมต่อ": "The original {} cannot be opened next to it: moved, deleted, or its drive is not connected",
    "เปิดต้นฉบับ {} คู่กันไม่ได้": "The original {} could not be opened next to it",
    "[ยังไม่ได้บันทึก] นี่คือชื่อของต้นฉบับ — ตั้งชื่ออื่น ต้นฉบับจะได้ไม่ถูกทับ": "[Not saved] This is the name of the original — choose another name so the original is not overwritten",
    "มีไฟล์ชื่อ {} อยู่แล้ว — บันทึกทับไหม?": "A file named {} already exists — overwrite it?",
    # v0.6.85: คำสั่งพื้นฐาน (เห็นทั้งหน้า, หน้าแรก/สุดท้าย, ไปหน้าที่, ปิดทุกแท็บ, เปิดแท็บคืน, บันทึกทุกแท็บ)
    "เห็นทั้งหน้า": "Fit page", "หน้าแรก": "First page", "หน้าสุดท้าย": "Last page", "ไปหน้าที่…": "Go to page…",
    "มุมมองและแท็บ": "View and tabs", "ซูมเข้า": "Zoom in", "ซูมออก": "Zoom out", "ซูมให้กว้างพอดีจอ": "Zoom to fit the width",
    "ซูมให้เห็นทั้งหน้า": "Zoom to fit the whole page", "ซูม 100% เท่าขนาดจริง": "Zoom to 100%, the actual size", "บันทึกทุกแท็บ": "Save all tabs", "บันทึกทุกไฟล์ที่แก้ไว้ในครั้งเดียว": "Save every changed file at once",
    "ปิดทุกแท็บ": "Close all tabs", "ปิดแท็บอื่น ({})": "Close other tabs ({})", "เปิดแท็บที่เพิ่งปิด": "Reopen closed tab",
    "กว้าง / ทั้งหน้า / 100%": "Width / page / 100%", "หน้าแรก / หน้าสุดท้าย": "First / last page",
    "[ไปหน้า] {} / {}": "[Page] {} / {}", "[ไม่มีหน้า {}] ไฟล์นี้มี {} หน้า": "[No page {}] This file has {} pages",
    "[ไปหน้าที่…] พิมพ์เลขหน้า 1-{} ในช่องที่แถบล่าง แล้วกด Enter": "[Go to page] Type a page number, 1-{}, in the box at the bottom, then press Enter",
    "[ปิดแล้ว] {} — เปิดแท็บนี้คืน: Ctrl+Shift+T": "[Closed] {} — reopen this tab: Ctrl+Shift+T",
    "[ปิดแล้ว] {} แท็บ — เปิดคืนทีละแท็บ: Ctrl+Shift+T": "[Closed] {} tabs — reopen one at a time: Ctrl+Shift+T",
    "[ไม่มีแท็บให้ปิด] เปิดอยู่แท็บเดียว": "[Nothing to close] Only one tab is open", "[ยกเลิก] ยังไม่ได้ปิดแท็บไหน": "[Cancelled] No tab was closed",
    "[ไม่มีแท็บที่เพิ่งปิด] ไฟล์ที่เคยเปิดอยู่ใน 'ไฟล์ล่าสุด' (Ctrl+Shift+O)": "[No closed tab] Files you opened before are in 'Recent files' (Ctrl+Shift+O)",
    "[ไม่พบไฟล์] {} ถูกย้าย ลบ หรือไดรฟ์ไม่ได้เชื่อมต่อ": "[File not found] {} was moved, deleted, or its drive is not connected",
    "[เปิดแท็บคืน] {} — การแก้ที่ไม่ได้บันทึกตอนปิดไม่กลับมา": "[Reopened] {} — changes you did not save when closing are not restored", "[เปิดแท็บคืน] {}": "[Reopened] {}",
    "[ไม่มีอะไรต้องบันทึก] ทุกแท็บบันทึกแล้ว": "[Nothing to save] Every tab is already saved",
    "[เตือน] บันทึกได้ {} ไฟล์ ยังไม่ได้บันทึก {} ไฟล์: {}": "[Warning] {} files saved, {} not saved: {}",
    "[บันทึกไม่สำเร็จ] ไฟล์เดิมไม่เปลี่ยน และงานที่แก้ยังอยู่ในโปรแกรม:": "[Not saved] The original files are unchanged and your work is still open here:",
    # v0.6.84: หน้าคีย์ลัดทั้งหมด (F1)
    "คีย์ลัดทั้งหมด": "Keyboard shortcuts", "F1 หรือ Esc = ปิด": "F1 or Esc = close", "เครื่องมือ (กดตัวเดียว)": "Tools (one key)", "แก้ไขและค้นหา": "Edit and find",
    "หน้าจอและหน้า": "View and pages", "ตอนพิมพ์ข้อความ": "While typing", "บนหน้า": "On the page", "หน้าต่างเปรียบเทียบ": "Compare window",
    "จุดต่างถัดไป / ก่อนหน้า": "Next / previous difference", "ตัวหนา / เอียง / ขีดเส้นใต้": "Bold / italic / underline", "ตัวอักษรใหญ่ขึ้น / เล็กลง": "Bigger / smaller text",
    "ช่องกรอกถัดไป / ก่อนหน้า": "Next / previous blank", "เครื่องหมายถูกในช่อง □ ○": "Tick a □ ○ box", "ลบสิ่งที่เลือก": "Delete selected", "ขยับ 1 pt (Shift = 10 pt)": "Move 1 pt (Shift = 10 pt)", "เก็บข้อความที่พิมพ์": "Finish typing", "เลือกข้อความทั้งหน้า": "Select all text on page",
    "กลับเครื่องมือชี้": "Back to Pointer", "ซูมด้วยเมาส์": "Zoom with the mouse", "แสดง/ซ่อนแถบเมนู": "Show / hide menu bar", "หน้าคีย์ลัดนี้": "This page",
    "ล้อเมาส์": "Wheel", "จุดที่พบถัดไป / ก่อนหน้า": "Next / previous match", "หน้าก่อน / ถัดไป": "Previous / next page", "ซูมเข้า / ออก": "Zoom in / out", "หมุนขวา / ซ้าย": "Rotate right / left",
    "เลิกทำ / ทำซ้ำ": "Undo / redo", "พับแผงขวา": "Collapse right panel", "รูป: ไว้หน้า / หลังข้อความ": "Image: before / behind text",
    # v0.6.80: บันทึกปลอดภัย (ไดรฟ์เครือข่าย / คนอื่นแก้ไฟล์เดียวกัน / ลายเซ็นดิจิทัล)
    "ไฟล์นี้มีลายเซ็นดิจิทัล — แก้แล้วบันทึก ลายเซ็นจะใช้ไม่ได้ (โปรแกรมจะถามก่อนบันทึกทับ)": "This file has a digital signature — editing and saving makes the signature invalid (you will be asked before it is overwritten)",
    "[มีลายเซ็นดิจิทัล] เปิดไฟล์แล้ว — แก้แล้วบันทึก ลายเซ็นจะใช้ไม่ได้": "[Digitally signed] File opened — editing and saving makes the signature invalid",
    "[มีลายเซ็นดิจิทัล] บันทึกทับ = ลายเซ็นจะใช้ไม่ได้ ผู้รับจะเห็นว่าเอกสารถูกแก้หลังเซ็น": "[Digitally signed] Overwrite = the signature becomes invalid; the receiver will see that the document was changed after signing",
    "[มีคนแก้ไฟล์นี้] หลังจากที่คุณเปิด มีคนอื่นหรือโปรแกรมอื่นบันทึกไฟล์นี้": "[File changed by someone else] After you opened it, another person or program saved this file",
    "บันทึกทับ = สิ่งที่เขาแก้จะหายไป": "Overwrite = their changes will be lost",
    "บันทึกเป็นไฟล์ใหม่": "Save as a new file", "บันทึกทับ": "Overwrite",
    "[ไม่ได้บันทึก] ยังไม่ได้แก้อะไร จึงไม่เขียนทับ เพื่อให้ลายเซ็นดิจิทัลยังใช้ได้": "[Not saved] Nothing was changed, so the file is left as it is and the digital signature stays valid",
    "[ยังไม่ได้บันทึก] ยกเลิกแล้ว — ไฟล์เดิมไม่เปลี่ยน": "[Not saved yet] Cancelled — the file on disk is unchanged",
    "[ยังไม่ได้บันทึก] ไฟล์ชื่อนี้เปิดอยู่ในโปรแกรม — ตั้งชื่อใหม่ หรือปิดไฟล์นั้นก่อน": "[Not saved yet] A file with this name is open in the program — use another name, or close that file first",
    "[ยังไม่ได้บันทึก] ไฟล์เหล่านี้ต้องไปที่แท็บนั้นแล้วกดบันทึกเอง:": "[Not saved yet] Go to the tab of each of these files and save it yourself:",
    "มีลายเซ็นดิจิทัล": "digitally signed", "มีคนอื่นแก้ไฟล์นี้": "changed by someone else",
    "ไฟล์เดิมถูกย้ายหรือลบไปแล้ว จึงสร้างใหม่ที่เดิม": "the file had been moved or deleted, so it was created again in the same place",
    "ลายเซ็นดิจิทัลในไฟล์ใหม่ใช้ไม่ได้ เพราะเอกสารถูกแก้": "the digital signature is not valid in the new file, because the document was changed",
    "[บันทึกไม่สำเร็จ]": "[Not saved]", "[บันทึกไม่สำเร็จ] งานยังอยู่ในโปรแกรม ยังไม่ได้ลงไฟล์": "[Not saved] Your work is still in the program, not in the file",
    "ไฟล์เดิมไม่เปลี่ยน และงานที่แก้ยังอยู่ครบในโปรแกรม": "The file on disk is unchanged, and all your edits are still in the program",
    "ลองใช้ 'บันทึกเป็น…' เก็บไว้ที่อื่นก่อน": "Try 'Save as…' to keep it somewhere else for now",
    "ไฟล์นี้เปิดอยู่ในโปรแกรมอื่น หรือมีคนอื่นเปิดใช้อยู่": "This file is open in another program or in use by someone else",
    "ที่เก็บไฟล์เต็ม หรือใช้เกินโควตา": "The disk is full or your quota is used up",
    "ที่อยู่กับชื่อไฟล์รวมกันยาวเกินที่ Windows รับได้ (259 ตัวอักษร) — ตั้งชื่อให้สั้นลง หรือบันทึกในโฟลเดอร์ที่ตื้นกว่านี้": "The folder and file name together are longer than Windows allows (259 characters) — use a shorter name, or save in a folder that is not so deep",
    "ติดต่อที่เก็บไฟล์ไม่ได้ — ไดรฟ์เครือข่ายหลุด หรือโฟลเดอร์ถูกย้าย": "The location cannot be reached — the network drive is disconnected or the folder was moved",
    "ไม่มีสิทธิ์เขียนที่นี่ ไฟล์เป็นแบบอ่านอย่างเดียว หรือเปิดอยู่ในโปรแกรมอื่น": "You may not write here, the file is read-only, or it is open in another program",
    # v0.6.46: เครื่องมือชี้อัจฉริยะ
    "ชี้ (เครื่องมือหลัก) — ชี้ที่ตัวอักษร = เคอร์เซอร์ I ลากคลุมเพื่อเลือกข้อความ • ลากจากที่ว่าง = เลือกพื้นที่ (Ctrl+ลาก = เลือกพื้นที่ทับข้อความ) • ดับเบิลคลิก = เลือกคำ • คลิกคอมเมนต์/กล่องข้อความ = เลือก/ลากย้าย, Delete = ลบ":
        "Pointer (main tool) — over text = I-beam, drag to select text • drag from an empty spot = select area "
        "(Ctrl+drag = area even over text) • double-click = select word • click a comment/text box = select/drag to move, Delete = delete",
    # v0.6.45: พับแผงขวาเข้าขอบ
    "พับเข้าขอบ ▸": "Collapse ▸", "พับแผงคุณสมบัติเข้าขอบ": "Collapse properties panel to edge",
    "พับแผงคุณสมบัติเข้าขอบขวา / กางออก": "Collapse / expand the properties panel",
    "กางแผงคุณสมบัติออก (พับ/กางค้างไว้ จำไว้ครั้งหน้า)": "Expand the properties panel (stays as you leave it, remembered next time)",
    "พับแผงนี้เก็บเข้าขอบขวา (ค้างไว้ จำไว้ครั้งหน้า) — กดแถบ 'คุณสมบัติ' ที่ขอบเพื่อกางออก":
        "Collapse this panel to the right edge (stays, remembered next time) — click the 'Properties' tab on the edge to expand",
    "[พับแผง] แผงคุณสมบัติพับเข้าขอบขวา — กดแถบ 'คุณสมบัติ' ที่ขอบเพื่อกางออก":
        "[Collapsed] Properties panel folded to the right edge — click the 'Properties' tab on the edge to expand",
    "[กางแผง] แผงคุณสมบัติกางค้างไว้": "[Expanded] Properties panel stays open",
    "• พับแผงนี้เข้าขอบ: ปุ่ม 'พับเข้าขอบ ▸' ด้านบน หรือ Shift+F4 (กางคืน: กดแถบที่ขอบขวา)":
        "• Collapse this panel: the 'Collapse ▸' button above or Shift+F4 (expand: click the tab on the right edge)",
    # v0.6.44: แยกหน้าต่าง / เปิดโฟลเดอร์ / คัดลอก-วางกล่องข้อความ
    "คัดลอก (Ctrl+C)": "Copy (Ctrl+C)", "วางกล่องข้อความ (Ctrl+V)": "Paste text box (Ctrl+V)",
    "วาง (คลิปบอร์ดไม่มีกล่องข้อความ/รูป)": "Paste (clipboard has no text box/image)",
    "[คัดลอกแล้ว] กล่องข้อความ \"{}\" — วางด้วย Ctrl+V หรือคลิกขวาที่ว่าง → วาง":
        "[Copied] Text box \"{}\" — paste with Ctrl+V, or right-click an empty spot → Paste",
    "[คัดลอกแล้ว] ข้อความคอมเมนต์ {} ตัวอักษร": "[Copied] Comment text, {} characters",
    "[วางไม่ได้] ข้อมูลในคลิปบอร์ดเสีย: {}": "[Cannot paste] Clipboard data is damaged: {}",
    "วางกล่องข้อความ หน้า {}: \"{}\"": "Paste text box, page {}: \"{}\"",
    "เปิดในหน้าต่างใหม่": "Open in New Window", "เปิดในหน้าต่างใหม่  (ลากแท็บออกได้)": "Open in New Window  (or drag the tab out)",
    "เปิดในหน้าต่างใหม่ (ต้องเปิดไว้มากกว่า 1 ไฟล์)": "Open in New Window (needs more than 1 open file)",
    "ย้ายไฟล์นี้ไปเปิดอีกหน้าต่าง (หรือลากแท็บออกนอกแถบ)": "Move this file to another window (or drag its tab out of the bar)",
    "เปิดโฟลเดอร์ที่เก็บไฟล์": "Open Containing Folder", "คัดลอกที่อยู่ไฟล์": "Copy File Path",
    "เปิด File Explorer ที่โฟลเดอร์ของไฟล์นี้ (เลือกไฟล์ไว้ให้)": "Open File Explorer at this file's folder (file selected)",
    "[เตือน] ไฟล์นี้ยังไม่ได้บันทึก / ไม่พบไฟล์ในเครื่อง": "[Warning] This file is not saved yet / not found on disk",
    "[เปิดโฟลเดอร์] {}": "[Folder opened] {}",
    "[แยกหน้าต่าง] {} เปิดในหน้าต่างใหม่แล้ว": "[New window] {} is now in a new window",
    "[แยกไม่ได้] ต้องเปิดไว้มากกว่า 1 ไฟล์ จึงจะแยกไฟล์ไปอีกหน้าต่างได้": "[Cannot split] Open more than 1 file to move one to another window",
    "ย้ายมาจากหน้าต่างอื่น: {}": "Moved here from another window: {}",
    # v0.6.49: เพิ่มข้อความพิมพ์บนหน้าได้เลย / ลบกล่องข้อความด้วย Delete ในโหมดแก้ไข
    "เพิ่มข้อความ — คลิกตรงไหนก็ได้แล้วพิมพ์เลย (ลากกรอบ = กำหนดความกว้าง) • คลิกที่อื่น = เสร็จ • ย้าย/ลบทีหลัง: เครื่องมือแก้ไข → ลากขอบกรอบ / Delete":
        "Add text — click anywhere and type (drag = set width) • click elsewhere = done • move/delete later: Edit tool → drag the frame edge / Delete",
    "[พร้อม] คลิกตรงไหนก็ได้บนหน้า แล้วพิมพ์ได้เลย": "[Ready] Click anywhere on the page and start typing",
    "[พิมพ์อยู่] คลุมดำ/Space/Tab/ฟอนต์/ขนาด ปรับได้ — คลิกที่อื่น / Esc = เสร็จ":
        "[Typing] Select / Space / Tab / font / size all work — click elsewhere / Esc = done",
    "[พิมพ์อยู่] พิมพ์ได้เลย — คลุมดำ / Space / Tab / ฟอนต์-ขนาด ที่แผงขวา • คลิกที่อื่น / Esc = เสร็จ":
        "[Typing] Type now — select / Space / Tab / font & size in the right panel • click elsewhere / Esc = done",
    "[เลือกกล่อง] \"{}\" — Delete = ลบ • ลากขอบ = ย้าย • ลากลูกศรกึ่งกลางขอบ = ปรับขนาดกรอบ • คลิกข้างใน = แก้ข้อความ • Esc = เลิกเลือก":
        "[Box selected] \"{}\" — Delete = delete • drag edge = move • drag the arrow in the middle of a side = resize the box • click inside = edit text • Esc = deselect",
    "[เลือกอยู่] Delete = ลบ • ลากขอบ = ย้าย • ลากลูกศร = ปรับขนาด": "[Selected] Delete = delete • drag edge = move • drag arrow = resize",
    "ลากขอบ = ย้าย • Delete = ลบกล่องนี้ • คลิกขอบ = เลือก": "Drag edge = move • Delete = delete this box • click edge = select",
    "ค่าสำหรับข้อความถัดไป": "Settings for the next text", "ทิ้งข้อความนี้": "Discard this text",
    "คลิกตรงไหนก็ได้บนหน้า แล้วพิมพ์ได้เลย (ลากกรอบ = กำหนดความกว้าง) • ระหว่างพิมพ์: คลุมดำ / Space / Tab / "
    "เปลี่ยนฟอนต์-ขนาด-สี ได้ • คลิกที่อื่น = เสร็จ (ข้อความกลายเป็นเนื้อหาในหน้า) • "
    "ย้าย/ลบทีหลัง: เครื่องมือ 'แก้ไข' → ลากขอบกรอบ = ย้าย, ชี้ขอบกรอบ + Delete = ลบ":
        "Click anywhere on the page and type (drag = set width) • while typing: select / Space / Tab / change font, size, colour • "
        "click elsewhere = done (the text becomes page content) • move/delete later: 'Edit' tool → drag the frame edge = move, point at the edge + Delete = delete",
    "ลบข้อความ หน้า {}: \"{}\" (Ctrl+Z = คืน)": "Deleted text, page {}: \"{}\" (Ctrl+Z = undo)",
    "ลบข้อความจากภาพสแกน หน้า {}: \"{}\" (Ctrl+Z = คืน)": "Deleted scanned text, page {}: \"{}\" (Ctrl+Z = undo)",
    "ลบข้อความไม่สำเร็จ หน้า {}: {}": "Could not delete text, page {}: {}",
    "หน้านี้ถูกหมุน — หมุนกลับเป็น 0° ก่อนลบข้อความ": "This page is rotated — rotate it back to 0° before deleting text",
    "เพิ่มข้อความ หน้า {}: \"{}\" ({} {} pt) — ย้าย/ลบทีหลัง: เครื่องมือแก้ไข → ลากขอบกรอบ / Delete":
        "Added text, page {}: \"{}\" ({} {} pt) — move/delete later: Edit tool → drag the frame edge / Delete",
    "เพิ่มข้อความไม่สำเร็จ: {}": "Could not add text: {}", "ไม่ได้เพิ่มข้อความ (ว่าง)": "No text added (empty)",
    "[แก้ข้อความบนหน้า] ข้อความนี้พิมพ์ทับไว้ ไม่ได้อยู่ในช่อง '{}' — แก้ได้เลย, คลิกที่อื่น = ตกลง (ลบข้อความนี้ออกแล้วจึงกรอกลงช่องได้)":
        "[Editing page text] This text was typed on the page, not in field '{}' — just edit it, click elsewhere = OK (delete it to fill in the field itself)",
    # v0.6.59: หนา/เอียง/ขีดเส้นใต้ + ลบคอมเมนต์หลายรายการ
    "ตัวเอียง": "Italic", "ไม่มี": "None", "1 เส้น": "1 line", "2 เส้น": "2 lines",
    "{} (ตัวหนา)": "{} (bold)", "{} (ตัวเอียง)": "{} (italic)", "{} (ตัวหนา เอียง)": "{} (bold italic)", "{} (ตัวปกติ)": "{} (regular)",
    "{} (สร้างตัวหนาจากฟอนต์เดิม)": "{} (bold made from the original font)", "{} (สร้างตัวเอียงจากฟอนต์เดิม)": "{} (italic made from the original font)",
    "{} (สร้างตัวหนา เอียงจากฟอนต์เดิม)": "{} (bold italic made from the original font)",
    "{} (แทนตัวหนาของ {})": "{} (replaces the bold of {})", "{} (แทนตัวเอียงของ {})": "{} (replaces the italic of {})",
    "{} (แทนตัวหนา เอียงของ {})": "{} (replaces the bold italic of {})", "{} (แทนตัวปกติของ {})": "{} (replaces the regular of {})",
    "ลบคอมเมนต์ ({})": "Delete comments ({})", "ลบคอมเมนต์ {} รายการ หน้า {}": "Deleted {} comments, page {}",
    "ลบรายการที่เลือก (Delete) — Ctrl+A = เลือกทั้งหมด, Ctrl/Shift + คลิก = เลือกหลายรายการ":
        "Delete the selected comments (Delete) — Ctrl+A = select all, Ctrl/Shift + click = select several",
    "{} รายการ • Ctrl+A แล้ว Delete = ลบทั้งหมด": "{} comments • Ctrl+A, Delete = delete all",
    "คลิก = ไปที่หน้า • ดับเบิลคลิก = แก้ข้อความ • Ctrl/Shift + คลิก = เลือกหลายรายการ • Ctrl+A = เลือกทั้งหมด • Delete = ลบที่เลือก":
        "Click = go to the page • double-click = edit text • Ctrl/Shift + click = select several • Ctrl+A = select all • Delete = delete the selected ones",
    "กด Delete อีกครั้ง = ลบ • Esc = ยกเลิก": "Press Delete again = delete • Esc = cancel",
    "[ลบแล้ว] หน้า {} — เหลือ {} หน้า • กด Delete อีก = ลบหน้าที่กำลังดู • Ctrl+Z = เลิกทำ":
        "[Deleted] page {} — {} pages left • press Delete again = delete the page you are viewing • Ctrl+Z = undo",
    "[ลบแล้ว] เหลือ {}": "[Deleted] {} left",
    "[ยังไม่ได้เลือกอะไร] ลบทั้งหน้า: คลิกหน้าในแถบซ้ายแล้วกด Delete • ลบข้อความ/รูป: คลิกขอบกรอบก่อน":
        "[Nothing selected] Delete a page: click it in the left panel, then press Delete • Text/picture: click its frame first",
    "หน้าที่กำลังอ่าน OCR ถูกลบไปแล้ว — ไม่ได้ใช้ผล": "The page being read by OCR was deleted — result not used",
    "ลบหน้าแบบปกติไม่ได้ ({}) — ใช้วิธีสำรอง": "Normal page delete failed ({}) — using the fallback",
    "ลบหน้าไม่สำเร็จ: {}": "Could not delete the pages: {}", "ลบหน้าไม่สำเร็จ:\n{}": "Could not delete the pages:\n{}",
    "คำสั่งทำงานไม่สำเร็จ: {}": "The command failed: {}",
    "หนา/เอียง/ขีดเส้นใต้: คลุมคำก่อน = เฉพาะคำนั้น, ไม่คลุม = ทั้งย่อหน้า • ลากลูกศรกึ่งกลางขอบกรอบ = ปรับขนาดกรอบ • ลากขอบกรอบ = ย้ายข้อความ (ที่เดิมเป็นพื้นว่าง) • Ctrl+Enter = ตกลง • Esc = ยกเลิก • Ctrl+] / Ctrl+[ = ขยาย/ย่อตัวอักษร":
        "Bold/italic/underline: select words first = only those words, nothing selected = the whole paragraph • Drag the arrow in the middle of a side = resize the box • Drag the frame edge = move the text (old spot left blank) • Ctrl+Enter = OK • Esc = cancel • Ctrl+] / Ctrl+[ = bigger/smaller text",
    # v0.6.58: กรอกฟอร์มในช่อง + คัดลอก/วางหน้า
    "ช่องฟอร์ม": "Form field", "ล้างช่องนี้": "Clear this field", "ขนาดอัตโนมัติ (ย่อให้พอดีช่อง)": "Auto size (fit the field)",
    "ใช้รูปแบบนี้กับทุกช่องในไฟล์": "Use this style for every field",
    "ตั้งฟอนต์/ขนาด/สีนี้ให้ช่องข้อความทุกช่อง รวมช่องที่ยังไม่ได้กรอก (Ctrl+Z ย้อนได้)":
        "Set this font/size/color on every text field, including empty ones (Ctrl+Z undoes it)",
    "พิมพ์ในช่องได้เลย แล้วปรับฟอนต์/ขนาด/สีที่นี่ เห็นผลทันที • Tab = ช่องถัดไป • Shift+Tab = ช่องก่อนหน้า • Enter หรือคลิกที่อื่น = เสร็จ • Esc = ยกเลิก • กลับมาแก้ทีหลัง: คลิกช่องนั้นอีกครั้ง":
        "Type in the field, then set font/size/color here and see it right away • Tab = next field • Shift+Tab = previous field • Enter or click elsewhere = done • Esc = cancel • To change it later: click the field again",
    "{} • หน้า {}": "{} • page {}", "{} • หน้า {} • {}/{} ตัวอักษร": "{} • page {} • {}/{} characters",
    "[ล้นช่อง] ข้อความยาวเกินช่อง ส่วนที่ล้นจะมองไม่เห็น — ติ๊ก 'ขนาดอัตโนมัติ' หรือลดขนาด":
        "[Too long] The text does not fit, the rest will not be visible — tick 'Auto size' or use a smaller size",
    "[พอดีช่อง] เปลี่ยนฟอนต์/ขนาด/สีแล้วเห็นผลทันที": "[Fits] Font/size/color changes show right away",
    "[กรอกช่อง] พิมพ์ได้เลย — ฟอนต์/ขนาด/สี ปรับที่แผงขวา • Tab = ช่องถัดไป • Esc = ยกเลิก":
        "[Fill in] Just type — font/size/color in the right panel • Tab = next field • Esc = cancel",
    "[ยกเลิก] ช่อง '{}' คงค่าเดิม": "[Cancelled] Field '{}' keeps its value",
    "กรอกช่องไม่สำเร็จ: {}": "Could not fill the field: {}", "กรอก '{}' = {} ({} {} pt, สี{})": "Filled '{}' = {} ({} {} pt, {})",
    "ช่อง '{}': ข้อความยาวเกินช่อง ส่วนที่ล้นจะมองไม่เห็น": "Field '{}': the text does not fit, the rest is not visible",
    "[ล้นช่อง] '{}' ยาวเกินช่อง — คลิกช่องแล้วติ๊ก 'ขนาดอัตโนมัติ' หรือลดขนาด":
        "[Too long] '{}' does not fit — click the field and tick 'Auto size' or use a smaller size",
    "ตั้งรูปแบบ {} ช่อง: {} {} สี{}": "Set the style of {} fields: {} {} {}", "ขนาดอัตโนมัติ": "auto size",
    "ใช้รูปแบบเดียวกันแล้ว มี {} ช่องที่ข้อความล้น ส่วนที่ล้นจะมองไม่เห็น": "Style applied, but the text does not fit in {} fields",
    "[ล้นช่อง] ตั้งแล้ว {} ช่อง แต่ {} ช่องข้อความล้น — ติ๊ก 'ขนาดอัตโนมัติ' แล้วกดอีกครั้ง หรือ Ctrl+Z":
        "[Too long] {} fields set, but the text does not fit in {} — tick 'Auto size' and press again, or Ctrl+Z",
    "[ตั้งแล้ว] ใช้รูปแบบนี้กับ {} ช่อง — Ctrl+Z ย้อนได้": "[Done] Style used for {} fields — Ctrl+Z undoes it",
    "คัดลอกหน้า {} ({} หน้า)": "Copy page {} ({} pages)", "วาง {} หน้า ก่อนหน้า {}": "Paste {} pages before page {}",
    "วาง {} หน้า หลังหน้า {}": "Paste {} pages after page {}", "วางหน้า (ยังไม่ได้คัดลอกหน้า)": "Paste pages (nothing copied yet)",
    "[คัดลอกแล้ว] หน้า {} ({} หน้า) — ไปที่ไฟล์ปลายทาง คลิกขวาที่แถบหน้า → วาง (หรือ Ctrl+V)":
        "[Copied] Page {} ({} pages) — go to the other file, right-click its page panel → Paste (or Ctrl+V)",
    "วางหน้าไม่สำเร็จ: {}": "Could not paste the pages: {}", "วาง {} หน้าจาก {} เป็นหน้า {}": "Pasted {} pages from {} as page {}",
    # v0.6.56: OCR ทุกแท็บที่เปิดอยู่
    "OCR ทุกแท็บที่เปิดอยู่": "OCR all open tabs", "OCR ไฟล์นี้ (ทุกหน้า)": "OCR this file (all pages)",
    "อ่านทุกไฟล์ที่เปิดอยู่ในหน้าต่างนี้ในครั้งเดียว — หน้าที่มีข้อความแล้วข้าม":
        "Read every file open in this window in one go — pages that already have text are skipped",
    "อ่าน OCR ทุกแท็บ": "OCR all tabs", "กำลังยกเลิก…": "Cancelling…", "ผล OCR ทุกแท็บ": "OCR results, all tabs",
    "ไฟล์ {}/{}: {} • หน้า {}/{} • {} วินาที": "File {}/{}: {} • page {}/{} • {} s",
    "อ่านแล้ว {} จาก {} ไฟล์ — ยังไม่ได้บันทึกลงไฟล์": "Read {} of {} files — not saved to disk yet",
    "ผล": "Result", "[สำเร็จ] อ่านได้ {} หน้า": "[Done] {} pages read",
    "[ข้าม] มีข้อความอยู่แล้ว ไฟล์ไม่ถูกแก้": "[Skipped] already has text, file not changed",
    "[ยกเลิก] ยังไม่ได้อ่านให้ครบ ไฟล์ไม่ถูกแก้": "[Cancelled] not fully read, file not changed",
    "[ล้มเหลว] อ่านไม่ได้ ไฟล์ไม่ถูกแก้": "[Failed] could not be read, file not changed",
    "[ข้าม] แท็บถูกปิดไปแล้ว": "[Skipped] tab was closed",
    " — ยังไม่มีชื่อไฟล์ ต้องกดบันทึกเอง": " — no file name yet, save it yourself",
    "OCR ยังอ่านผิดได้ โดยเฉพาะตัวเลขและชื่อเฉพาะ — ตรวจก่อนนำไปใช้ • ดับเบิลคลิก = ไปที่แท็บนั้น":
        "OCR can still be wrong, especially numbers and names — check before using • double-click = go to that tab",
    "ปิด (บันทึกเองทีหลัง)": "Close (save later)", "บันทึกทับไฟล์เดิม {} ไฟล์": "Save over {} original files",
    "บันทึกเฉพาะไฟล์ที่อ่าน OCR ได้ — รวมการแก้ไขอื่นที่ค้างอยู่ในไฟล์นั้นด้วย":
        "Saves only the files OCR read — including any other unsaved edits in them",
    "OCR เสร็จ {}: อ่านได้ {} หน้า — ค้นหา/คัดลอกข้อความได้แล้ว": "OCR done {}: {} pages read — text can be searched and copied",
    "[ไม่ต้องอ่าน] ทุกหน้ามีข้อความอยู่แล้ว — ค้นหา/คัดลอกได้เลย": "[Nothing to read] every page already has text — search/copy works",
    "ไม่มีหน้าที่ต้องอ่าน — ทุกหน้ามีข้อความอยู่แล้ว ไฟล์ไม่ถูกแก้": "No pages to read — every page already has text, file not changed",
    "[ยกเลิก] OCR ถูกยกเลิก — ไม่เปลี่ยนแปลงเอกสาร": "[Cancelled] OCR cancelled — document not changed",
    "OCR ล้มเหลว — ดูรายละเอียดใน 'บันทึกการทำงาน'": "OCR failed — see the Activity log for details",
    "[เตือน] บันทึกได้ {} ไฟล์ ไม่สำเร็จ {} ไฟล์": "[Warning] {} files saved, {} failed", "[บันทึกแล้ว] {} ไฟล์": "[Saved] {} files",
    # v0.6.54: OCR อัตโนมัติกับรูปในหน้าผสม
    "กำลังอ่าน OCR — กด 'ยกเลิก' ก่อน แล้วค่อยปิดโปรแกรม": "Reading OCR — press Cancel first, then close the app",
    "หน้า {} มีตัวหนังสือที่เป็นรูป — กำลังอ่านข้อความ ({}) • {} วินาที": "Page {} has text stored as an image — reading it ({}) • {} s",
    "OCR อัตโนมัติ หน้า {}: อ่านตัวหนังสือในรูปได้ {} บรรทัด — คลิกข้อความเพื่อแก้ได้เลย":
        "Auto OCR page {}: read {} lines from images — click the text to edit it",
    "หน้า {}: รูปในหน้านี้ไม่มีตัวหนังสือที่อ่านได้ชัด — คงเป็นรูป (ต้องการแปลงเอง: ดับเบิลคลิกที่รูป)":
        "Page {}: no clearly readable text in this page's images — kept as images (to convert one yourself, double-click it)",
    "หน้า {}: มีข้อความอยู่แล้ว — อ่านเพิ่มจากรูป {} บรรทัด": "Page {}: already has text — read {} more lines from images",
    "หน้า {}: อ่านรูปในหน้าไม่สำเร็จ ({})": "Page {}: could not read the images on this page ({})",
    # v0.6.53: ลากไฟล์วางกลางจอ = แท็บใหม่ / ลากวางแถบหน้า = แทรก
    "[เปิดแท็บใหม่] ต้องการรวมไฟล์ ให้ลากไฟล์ไปวางที่แถบหน้าซ้ายมือแทน (มีเส้นบอกตำแหน่งแทรก)":
        "[New tab] To merge files instead, drop them on the page panel on the left (a line shows where they go)",
    # v0.6.48: การ์ด "อ่าน OCR" (spinner + %)
    "อ่าน OCR": "Reading OCR",
    "หน้า {} เป็นภาพสแกน — กำลังอ่านข้อความ ({})": "Page {} is a scanned image — reading text ({})",
    "หน้า {} เป็นภาพสแกน — กำลังอ่านข้อความ ({}) • {} วินาที": "Page {} is a scanned image — reading text ({}) • {} s",
    "หน้า {}/{} • {} วินาที": "Page {}/{} • {} s", "หน้า {}/{}": "Page {}/{}",
    "รูปที่ {}/{} หน้า {} • {} วินาที": "Image {}/{} on page {} • {} s", "รูปที่ {}/{} หน้า {}": "Image {}/{} on page {}",
    "กำลังยกเลิก… (รอหน้าที่อ่านอยู่ให้เสร็จก่อน)": "Cancelling… (waiting for the current page to finish)",
    "กำลังยกเลิก… (รอรูปที่อ่านอยู่ให้เสร็จก่อน)": "Cancelling… (waiting for the current image to finish)",
    "ประมาณจากเวลาที่ใช้ครั้งก่อน (Tesseract ไม่รายงานความคืบหน้าภายในหน้า)":
        "Estimated from previous runs (Tesseract does not report progress within a page)",
    "[ยกเลิก] หยุดอ่าน OCR หน้า {} — อ่านทีหลังได้ที่ปุ่ม OCR": "[Cancelled] Stopped OCR on page {} — run it later with the OCR button",
    "ยกเลิก OCR อัตโนมัติ หน้า {} — ไม่ได้ใช้ผล": "Auto OCR on page {} cancelled — result discarded",
    "[ยกเลิก] หยุดแปลงตัวอักษรในรูป": "[Cancelled] Stopped converting text in images",
    "[ไม่ได้แปลง] ไฟล์ถูกแก้ระหว่างที่อ่าน — กดแปลงตัวอักษรในรูปอีกครั้ง": "[Not converted] The file changed while the picture was being read — choose Convert text in image again",
    # v0.6.43: แถบแท็บไฟล์ด้านล่าง / ค้นหาแบบย่อ / ยืนยันลบหน้า / ตรวจอัปเดต
    "ไฟล์ทั้งหมด ({})": "All files ({})", "ไฟล์ที่เปิด": "Open files",
    "รายชื่อไฟล์ที่เปิดอยู่ทั้งหมด — คลิกเพื่อไปที่ไฟล์นั้น": "All open files — click to switch to that file",
    "ค้นหา — Enter = ค้นหา/ถัดไป, Esc = ปิด": "Find — Enter = find/next, Esc = close",
    "ลบหน้า {} ({} หน้า) ออกจากไฟล์นี้?": "Delete page {} ({} pages) from this file?",
    "เลิกทำได้ด้วย Ctrl+Z (ก่อนบันทึก)": "You can undo with Ctrl+Z (before saving)",
    "[กำลังตรวจ] ตรวจสอบเวอร์ชันล่าสุด… (ตอนนี้ v{})": "[Checking] Looking for the latest version… (current v{})",
    "[ล่าสุดแล้ว] ใช้ v{} ซึ่งเป็นเวอร์ชันล่าสุด": "[Up to date] v{} is the latest version",
    "[อัปเดต] มีเวอร์ชันใหม่ v{} (ตอนนี้ v{})": "[Update] New version v{} (current v{})",
    "มีเวอร์ชันใหม่ v{} (ตอนนี้ v{})": "New version v{} available (current v{})",
    "โหลด v{} ไว้แล้ว — จะติดตั้งตอนปิดโปรแกรม\n(ตอนนี้ v{})": "v{} is already downloaded — it installs when you close the app\n(current v{})",
    "มีเวอร์ชันใหม่: v{} (ตอนนี้ v{})\nอัปเดตเลยไหม?\n\nโปรแกรมจะโหลดเฉพาะไฟล์ที่เปลี่ยน แล้วถามก่อนปิดเพื่อติดตั้ง":
        "New version: v{} (current v{})\nUpdate now?\n\nOnly changed files are downloaded; you are asked before closing to install",
    # ---- แท็ก/สถานะ
    "[สำเร็จ]": "[OK]", "[เตือน]": "[Warning]", "[ผิดพลาด]": "[Error]", "[ข้อมูล]": "[Info]",
    "อยู่หน้าข้อความ": "in front of text", "อยู่หลังข้อความ": "behind text", "ไม่ทับข้อความ": "not over text",
    # ---- โหมด
    "เลือก/เลื่อน": "Select / scroll",
    "แก้ไข — คลิกข้อความ = แก้ (Ctrl+Enter = ตกลง) • ลากคลุมพื้นที่ = เลือกทั้งกล่องพร้อมข้อความ • คลิกเส้น/กรอบ/รูป = เลือก "
    "• ลากขอบกรอบข้อความ = ย้าย • Delete = ลบ • คลิกขวา = เมนู":
        "Edit — click text = edit (Ctrl+Enter = OK) • drag across an area = select the whole box with its text • click a line/box/image = select it "
        "• drag a text frame's edge = move • Delete = remove • right-click = menu",
    "ไฮไลต์ — ลากคลุมข้อความ": "Highlight — drag over text",
    "โน้ต — คลิกตำแหน่งที่ต้องการ": "Note — click where you want it",
    "เพิ่มข้อความ — ลากกรอบที่ต้องการ": "Add text — drag a box",
    "ปิดทับข้อมูลลับ — ลากคลุมส่วนที่ต้องการลบถาวร": "Redact — drag over what to remove permanently",
    "วางลายเซ็น/ตรายาง — คลิกตำแหน่ง หรือลากกรอบกำหนดขนาด (Esc เพื่อหยุด)":
        "Place signature/stamp — click a spot or drag a box to set size (Esc to stop)",
    "โหมด: {}": "Mode: {}",
    # ---- เมนู/ปุ่มหลัก
    "ไฟล์": "File", "แก้ไข": "Edit", "มุมมอง": "View", "จัดระเบียบหน้า": "Organize pages", "เครื่องมือ": "Tools",
    "ช่วยเหลือ": "Help", "หลัก": "Main", "เครื่องมือทั้งหมด": "All tools", "หน้า": "Page", "บันทึกการทำงาน": "Activity log",
    "เปิด": "Open", "บันทึก": "Save", "บันทึกเป็น…": "Save as…", "ปิดแท็บนี้": "Close tab", "แท็บถัดไป": "Next tab",
    "แท็บก่อนหน้า": "Previous tab", "พิมพ์…": "Print…", "พิมพ์เอกสาร": "Print document", "ลายเซ็น/ตรายาง": "Signature / stamp",
    "วางลายเซ็นหรือตรายางจากคลัง": "Place a signature or stamp from your library",
    "รหัสผ่าน/สิทธิ์…": "Password / permissions…",
    "ตั้งรหัสเปิดไฟล์ / จำกัดการพิมพ์-คัดลอก-แก้ไข": "Set an open password / restrict printing, copying, editing",
    "ลายน้ำ…": "Watermark…", "หัว-ท้ายกระดาษ / เลขหน้า…": "Header, footer, page no.…",
    "หัว-ท้ายกระดาษ, เลขหน้า, เลข Bates": "Header and footer, page numbers, Bates numbers",
    "สร้าง PDF จากรูปภาพ…": "Create PDF from images…", "ล้างค่าในฟอร์ม": "Clear form", "รวมไฟล์": "Combine files",
    "รวม PDF หลายไฟล์ต่อท้ายเอกสารนี้": "Append PDFs to the end of this document",
    "แทรกหน้าจากไฟล์…": "Insert pages from file…", "แยกหน้าที่เลือก…": "Extract selected pages…",
    "หมุนซ้าย": "Rotate left", "หมุนขวา": "Rotate right", "ลบหน้า": "Delete pages",
    "ลบหน้าที่เลือกในแถบหน้า (หรือหน้าปัจจุบัน)": "Delete pages selected in the thumbnails (or the current page)",
    "แทรกหน้าว่าง": "Insert blank page", 
    "ทำให้ไฟล์สแกนค้นหา/คัดลอกข้อความได้": "Make scanned files searchable/copyable",
    "ลดขนาดไฟล์": "Reduce file size", "ซ่อมและบันทึก": "Repair and save",
    "บันทึกเป็นไฟล์ใหม่ที่โครงสร้างถูกต้อง": "Save as a new, structurally valid file",
    "ส่งออกข้อความ…": "Export text…", "ส่งออกเป็นรูปภาพ…": "Export as images…", "เลิกทำ": "Undo",
    "คุณสมบัติเอกสาร": "Document properties", "หน้าก่อน": "Previous page", "หน้าถัดไป": "Next page",
    "ขยาย": "Zoom in", "ย่อ": "Zoom out", "กว้างพอดี": "Fit width", "พอดี": "Fit", "ออก": "Exit",
    "ค้นหา": "Find", "ตรวจสอบอัปเดต…": "Check for updates…", "เกี่ยวกับ": "About", "ค้นหา:": "Find:",
    "พิมพ์คำแล้วกด Enter": "Type and press Enter", "แก้ไขและคอมเมนต์": "Edit and comment",
    "ลายเซ็นและฟอร์ม": "Sign and forms", "ปกป้องข้อมูล": "Protect", "หน้ากระดาษ": "Pages", "สแกนและ OCR": "Scan and OCR",
    "ปรับแต่งไฟล์": "Optimize", "ส่งออก": "Export", "เลือก": "Select", "ไฮไลต์": "Highlight", "โน้ต": "Note",
    "เพิ่มข้อความ": "Add text", "ปิดทับข้อมูล": "Redact", "แก้ข้อความ": "Edit", "อัปเดต": "Update",
    "อัปเดตเลย": "Update now", "ดูว่ามีอะไรใหม่": "What's new", "  แก้ข้อความ:  ": "  Edit text:  ",
    "ลากไฟล์ PDF มาวาง หรือกด เปิดไฟล์ (Ctrl+O)": "Drop a PDF here, or press Open (Ctrl+O)",
    "ไม่มีชื่อ": "Untitled", "ช่อง": "Field", "ยังไม่ได้บันทึก": "Not saved",
    # ---- รูปภาพในโหมดแก้ไข
    "รูป": "Image", "ไว้หน้าข้อความ": "In front of text", "ไว้หลังข้อความ": "Behind text", "ลบรูป": "Delete image",
    "ยกเลิกเลือก": "Deselect", "ไว้หน้าข้อความ (Ctrl+])": "In front of text (Ctrl+])",
    "ไว้หลังข้อความ (Ctrl+[)": "Behind text (Ctrl+[)", "ลบรูป (Delete)": "Delete image (Delete)",
    "คัดลอกรูป (Ctrl+C)": "Copy image (Ctrl+C)", "บันทึกรูปเป็นไฟล์…": "Save image as…", "แทนที่รูป…": "Replace image…",
    "วางรูป (Ctrl+V)": "Paste image (Ctrl+V)", "วางรูป (ไม่มีรูปในคลิปบอร์ด)": "Paste image (clipboard has no image)",
    "แก้ข้อความย่อหน้านี้": "Edit this paragraph", "คัดลอกข้อความนี้ (Ctrl+C)": "Copy this text (Ctrl+C)", "วางข้อความ (Ctrl+V)": "Paste text (Ctrl+V)",
    # v0.6.100: คัดลอก-วางข้อความบนหน้า + พิมพ์ลงช่องว่างของแบบฟอร์ม (จุดไข่ปลา)
    "[คัดลอกแล้ว] \"{}\" — Ctrl+V = วางบนหน้าตรงเมาส์ (วางใน Word/Excel ได้ด้วย)":
        "[Copied] \"{}\" — Ctrl+V = paste on the page at the mouse (also works in Word/Excel)",
    "[ยังไม่ได้คัดลอก] ชี้หรือเลือกข้อความก่อน แล้วกด Ctrl+C": "[Nothing copied] Point at or select a text first, then press Ctrl+C",
    "[วางแล้ว] ลากขอบกรอบ = ย้าย • คลิกข้างใน = แก้ข้อความ • Delete = ลบ": "[Pasted] Drag the frame edge = move • click inside = edit • Delete = delete",
    "วางข้อความ": "Paste text", "วางข้อความ หน้า {}: \"{}\" ({} {} pt)": "Pasted text, page {}: \"{}\" ({} {} pt)",
    "[วางไม่ได้] ข้อความยาวเกิน 1 หน้ากระดาษ — แบ่งวางทีละส่วน": "[Cannot paste] The text is longer than one page — paste it in parts",
    "พิมพ์ลงช่องว่างตรงนี้": "Type in this blank", "ช่องว่าง": "blank", "พิมพ์ลงช่องว่าง": "Type in the blank",
    "[ช่องว่าง] คลิก = พิมพ์ลงช่องนี้": "[Blank] Click = type here", "[พิมพ์ไว้แล้ว] คลิก = แก้ข้อความในช่องนี้": "[Filled] Click = edit the text in this blank",
    "[พิมพ์ลงช่อง] '{}' — Tab = ช่องถัดไป • Enter หรือคลิกที่อื่น = เสร็จ • Esc = ยกเลิก":
        "[Typing] '{}' — Tab = next blank • Enter or click elsewhere = done • Esc = cancel",
    "[พิมพ์ลงช่อง] ยาวเกินช่อง = ย่อตัวอักษรให้เอง • Tab = ช่องถัดไป": "[Typing] Long text shrinks to fit the blank • Tab = next blank",
    "[ยาวเกินช่อง] ย่อตัวอักษรแล้วยังทับข้อความถัดไป": "[Too long] Still covers the next text after shrinking",
    "[ยาวเกินช่อง] ย่อตัวอักษรแล้วยังทับข้อความถัดไป — คลิกที่ข้อความแล้วตัดให้สั้นลง":
        "[Too long] Still covers the next text after shrinking — click the text and shorten it",
    "[ย่อให้พอดีช่อง] ตัวอักษร {} → {} pt": "[Shrunk to fit] Text {} → {} pt", "ไม่ได้พิมพ์ลงช่อง (ว่าง)": "Nothing typed in the blank",
    "พิมพ์ลงช่อง '{}' หน้า {}: \"{}\" ({} {} pt)": "Typed in '{}', page {}: \"{}\" ({} {} pt)",
    "ช่อง '{}': ข้อความยาวเกินช่องแม้ย่อตัวอักษรแล้ว — ทับข้อความถัดไป": "'{}': too long even after shrinking — covers the next text",
    "[สุดแล้ว] ไม่มีช่องว่างที่ยังไม่ได้พิมพ์ถัดจากนี้": "[End] No empty blank after this one",
    "[สุดแล้ว] ไม่มีช่องว่างที่ยังไม่ได้พิมพ์ก่อนหน้านี้": "[End] No empty blank before this one",
    "[แบบฟอร์ม] หน้านี้มีช่องว่าง {} ช่อง — คลิกที่ ........ หรือช่อง □ ○ แล้วพิมพ์ได้เลย": "[Form] {} blanks on this page — click a ........ blank and type",
    "จัดชั้น": "Arrange",
    " [เตือน: เกินขอบกระดาษ]": " [Warning: outside the page]",
    "รูปที่เลือก {}×{} มม. • {}": "Selected image {}×{} mm • {}",
    " (ตั้งไว้: {}ข้อความ เมื่อย้ายไปทับ)": " (set: {} text once moved over it)", "หน้า": "Page", "หลัง": "behind",
    "ย้าย/ปรับขนาดรูป หน้า {} → {}×{} มม. ({})": "Moved/resized image, page {} → {}×{} mm ({})",
    "จัดชั้นรูป หน้า {}: {}": "Arranged image, page {}: {}",
    "รูปนี้ยังไม่ทับข้อความ — จำไว้ว่า '{}' จะมีผลเมื่อย้ายไปทับข้อความ":
        "This image is not over any text — '{}' is remembered and applies once it is moved over text",
    "แก้รูปไม่สำเร็จ หน้า {}: {}": "Image change failed, page {}: {}", "ลบรูป หน้า {}": "Deleted image, page {}",
    "รูปนี้มองไม่เห็นอยู่ก่อนแล้ว (รูปเปล่า จางมาก หรือถูกบังมิด) — สิ่งที่ยังเห็นตรงนั้นเป็นเส้นหรือพื้นที่วาดไว้ ไม่ใช่รูป":
        "This image could not be seen to begin with (blank, very faint or fully covered) — what you still see there is drawn lines or fill, not the image",
    "หาคำสั่งวาดรูปนี้ในหน้าไม่พบ (รูปอาจอยู่ในกลุ่มวัตถุซ้อน)":
        "Could not find this image's drawing command on the page (it may be inside a nested object)",
    "ไว้หลังข้อความไม่ได้: ข้อความกับพื้นหลังทึบอยู่ในชั้นเดียวกัน รูปจะถูกบังมิด — คงไว้หน้าข้อความ":
        "Cannot put behind text: the text and a solid background are in the same layer, so the image would be "
        "hidden — kept in front of text",
    "คัดลอกรูปแล้ว ({}×{} มม.)": "Image copied ({}×{} mm)", "วางรูป หน้า {}": "Pasted image, page {}",
    "แทนที่รูป หน้า {}": "Replaced image, page {}", "บันทึกรูปแล้ว: {}": "Image saved: {}",
    "คัดลอกข้อความแล้ว ({} ตัวอักษร)": "Text copied ({} characters)",
    "เลือกรูปใหม่": "Choose new image", "บันทึกรูป": "Save image", "รูป PNG (*.png)": "PNG image (*.png)",
    # ---- คอมเมนต์
    "ขีดเส้นใต้ — ลากคลุมข้อความ": "Underline — drag over text", "ขีดฆ่า — ลากคลุมข้อความ": "Strikethrough — drag over text",
    "ลูกศร — ลากจากหางไปหัวลูกศร": "Arrow — drag from tail to head", "เส้นตรง — ลากจากจุดเริ่มไปจุดจบ": "Line — drag from start to end",
    "กรอบสี่เหลี่ยม — ลากกรอบ": "Rectangle — drag a box", "วงรี/วงกลม — ลากกรอบ": "Ellipse/circle — drag a box",
    "ปากกา — ลากเพื่อวาดอิสระ": "Pen — drag to draw freehand",
    "ขีดเส้นใต้": "Underline", "ขีดฆ่า": "Strikethrough", "ลูกศร": "Arrow", "เส้นตรง": "Line", "กรอบสี่เหลี่ยม": "Rectangle",
    "วงรี": "Ellipse", "ปากกา": "Pen", "วงรี/วงกลม": "Ellipse/circle", "คอมเมนต์": "Comment", "สีเส้น": "Line colour",
    "ความหนาเส้น": "Line width", "แดง": "Red", "น้ำเงิน": "Blue", "ดำ": "Black", "เขียว": "Green", "ม่วง": "Purple",
    "บาง 1 pt": "Thin 1 pt", "กลาง 2 pt": "Medium 2 pt", "หนา 3 pt": "Thick 3 pt", "รายการคอมเมนต์": "Comment list",
    "ดูคอมเมนต์ทั้งหมดในไฟล์ — ไปที่หน้า, แก้ข้อความ, ลบ": "See all comments in the file — go to page, edit text, delete",
    "เส้นหยัก": "Squiggly", "กล่องข้อความ": "Text box", "เส้น/ลูกศร": "Line/arrow", "รูปหลายเหลี่ยม": "Polygon",
    "เส้นหลายช่วง": "Polyline", "ตรา": "Stamp", "แทรกข้อความ": "Insert text", "เสียง": "Sound",
    "แก้ข้อความคอมเมนต์": "Edit comment text", "ลบคอมเมนต์": "Delete comment", "ข้อความคอมเมนต์:": "Comment text:",
    "{} {} คำ หน้า {}": "{}: {} words, page {}", "{} หน้า {}": "{}, page {}",
    "สี": "colour ", "เหลือง": "Yellow", "ส้ม": "Orange",
    "แก้คอมเมนต์ หน้า {}": "Edited comment, page {}", "ลบคอมเมนต์ ({}) หน้า {}": "Deleted comment ({}), page {}",
    # ---- แปลงรูปเป็นข้อความ
    "แปลงตัวอักษรในรูปนี้เป็นข้อความ (OCR)…": "Convert text in this image to editable text (OCR)…",
    "แปลงตัวอักษรที่เป็นรูปทั้งหน้านี้ (OCR)…": "Convert all image text on this page (OCR)…",
    "แปลงตัวอักษรในรูปเป็นข้อความ (OCR)": "Convert image text to editable text (OCR)",
    "ตรวจทานทุกบรรทัดเทียบกับภาพต้นฉบับทางซ้ายก่อนกดแปลง — OCR อาจอ่านวรรณยุกต์/ตัวเลขผิด\n"
    "บรรทัดที่มี [ตรวจ] = โปรแกรมไม่มั่นใจ • ลบข้อความในช่องจนว่าง = ลบบรรทัดนั้นออกจากหน้า":
        "Check every line against the original image on the left before converting — OCR may misread tone marks/digits\n"
        "[Check] = low confidence • empty a box = remove that line from the page",
    "ฟอนต์:": "Font:", "ตัวหนา:": "Bold:", "ตามต้นฉบับ (อัตโนมัติ)": "As in original (auto)",
    "ตัวหนาทั้งหมด": "All bold", "ตัวธรรมดาทั้งหมด": "All regular", "ภาพต้นฉบับ": "Original image",
    "ข้อความที่อ่านได้ (แก้ได้)": "Recognized text (editable)", "สถานะ": "Status", "[ตรวจ] ": "[Check] ",
    "ตัวธรรมดา": "regular", "แปลงเป็นข้อความ": "Convert to text", "Sarabun (ในโปรแกรม)": "Sarabun (built-in)",
    "ต้องมี Tesseract และโมเดลภาษาไทยจึงจะแปลงตัวอักษรในรูปได้": "Tesseract and the Thai model are needed to convert image text",
    "กำลังอ่านตัวอักษรในรูป…": "Reading text in images…", "อ่านรูปไม่สำเร็จ: {}": "Could not read image: {}",
    "ไม่พบตัวอักษรในรูป": "No text found in the image", "แปลงเป็นข้อความไม่สำเร็จ: {}": "Conversion failed: {}",
    "แปลงตัวอักษรในรูปเป็นข้อความ {} บรรทัด หน้า {} — คลิกย่อหน้าเพื่อแก้ได้เลย":
        "Converted {} lines of image text to text, page {} — click a paragraph to edit",
    "ตรวจทานตัวเลขและวรรณยุกต์อีกครั้ง — ข้อความมาจาก OCR": "Double-check numbers and tone marks — the text comes from OCR",
    "รูปที่เลือก: ลากเพื่อย้าย • ดับเบิลคลิก = แปลงตัวอักษรในรูปเป็นข้อความ • คลิกขวา = เมนูเครื่องมือ":
        "Image selected: drag to move • double-click = convert its text to editable text • right-click = tools menu",
    "[ตรวจ] ตัวหนา": "[Check] bold", "[ตรวจ] ตัวธรรมดา": "[Check] regular",
    # ---- ภาษา
    "เปลี่ยนภาษาเป็น {} — ต้องเปิดโปรแกรมใหม่": "Language changed to {} — restart required",
    # ---- ข้อความไดนามิกหลัก
    "แก้ไขแล้ว — ยังไม่ได้บันทึก: {}": "Edited — not saved: {}",
    "PDF และรูปภาพ (*.pdf {});;PDF (*.pdf);;{};;ทุกไฟล์ (*)": "PDF and images (*.pdf {});;PDF (*.pdf);;{};;All files (*)",
    "บันทึกแล้ว: {} ({} KB)": "Saved: {} ({} KB)", "[บันทึกแล้ว] {}": "[Saved] {}",
    "หมุน{} หน้า {}": "Rotated {}, pages {}", "ขวา": "right", "ซ้าย": "left",
    "ลบหน้า {}": "Deleted pages {}", "แทรกหน้าว่างหลังหน้า {}": "Inserted a blank page after page {}",
    "แยกหน้า {} ไปที่ {}": "Extracted pages {} to {}", "เพิ่ม {} หน้าจาก {} ไฟล์": "Added {} pages from {} files",
    "PDF และรูปภาพ (*.pdf {})": "PDF and images (*.pdf {})",
    "กำลังแก้ข้อความหน้า {} — Ctrl+Enter หรือคลิกที่อื่น = ตกลง, Esc = ยกเลิก":
        "Editing text on page {} — Ctrl+Enter or click elsewhere = OK, Esc = cancel",
    "แก้ข้อความ หน้า {}: '{}' → '{}' ({})": "Edited text, page {}: '{}' → '{}' ({})",
    "ติ๊ก '{}': {}": "Checked '{}': {}", "ล้างค่าฟอร์ม {} ช่อง": "Cleared {} form fields",
    "ใส่ลายน้ำ '{}' {} หน้า": "Added watermark '{}' to {} pages", "ใส่หัว-ท้ายกระดาษ {} หน้า{}": "Added header/footer to {} pages{}",
    "สร้าง PDF จากรูป {} หน้า — กด 'บันทึก' เพื่อตั้งชื่อไฟล์": "Created a PDF from {} images — press 'Save' to name the file",
    "ตรวจสอบอัปเดตไม่ได้: {}": "Could not check for updates: {}",
    "[อัปเดต] มีเวอร์ชันใหม่ v{}  (ตอนนี้ v{})": "[Update] New version v{}  (current v{})",
    "มีเวอร์ชันใหม่ v{}": "New version v{} available", "อัปเดตเป็น v{}": "Update to v{}",
    "อัปเดตไม่สำเร็จ: {}": "Update failed: {}", "โหลดอัปเดตแล้ว: {} ไฟล์ ({} MB)": "Update downloaded: {} files ({} MB)",
    "OCR ล้มเหลว: {}": "OCR failed: {}", "OCR ล้มเหลว:\n{}": "OCR failed:\n{}",
    "ลดขนาด: {} KB → ประมาณ {} KB ({} เล็กลง) — กดบันทึกเพื่อเก็บ": "Reduced: {} KB → about {} KB ({} smaller) — press Save to keep",
    "ส่งออก {} รูป ไปที่ {}": "Exported {} images to {}",
    "ลากมา {} ไฟล์ — ต้องการทำอะไร?": "{} files dropped — what do you want to do?",
    "ไฟล์นี้มีฟอร์ม {} ช่อง (กรอบน้ำเงินเส้นประ) — คลิกช่องเพื่อกรอก":
        "This file has {} form fields (dashed blue boxes) — click a field to fill it",
    "ไฟล์เสีย — ซ่อมแล้วด้วย {} กด 'บันทึกเป็น…' เพื่อเก็บไฟล์ที่ซ่อมแล้ว":
        "File was damaged — repaired with {}. Press 'Save as…' to keep the repaired file",
    "เปิดได้ปกติ ({} หน้า)": "Opened normally ({} pages)",
    "มี {} หน้าที่เป็นภาพ — ใช้ 'OCR' เพื่อให้ค้นหาได้": "{} pages are images — use 'OCR' to make them searchable",
    "ลบหน้า {} ?": "Delete pages {}?", "วาง '{}' หน้า {}": "Placed '{}' on page {}",
    "ไฮไลต์ {} คำ หน้า {}": "Highlighted {} words, page {}",
    "ไฮไลต์พื้นที่ หน้า {} (ไม่มีข้อความให้เลือก)": "Highlighted an area, page {} (no selectable text)",
    "แก้ข้อความไม่สำเร็จ: {}": "Text edit failed: {}", "แก้ข้อความไม่สำเร็จ:\n{}": "Text edit failed:\n{}",
    "ฟอนต์ถูกแทนที่: ไม่พบฟอนต์ {} ในเครื่อง — ใช้ {} (ติดตั้งฟอนต์นั้นใน Windows หรือเลือกฟอนต์เองในแถบแก้ข้อความ)":
        "Font substituted: {} is not installed — using {} (install that font in Windows or pick a font in the edit bar)",
    "[เตือน] ฟอนต์ถูกแทนที่ด้วย {}": "[Warning] Font substituted with {}",
    "ข้อความล้นขอบกระดาษ {} มม. — กด Ctrl+Z แล้วตัดข้อความให้สั้นลง": "Text runs {} mm off the page — press Ctrl+Z and shorten it",
    "วาง '{}': คลิกบนหน้า หรือลากกรอบ • Esc เพื่อหยุด": "Place '{}': click on the page or drag a box • Esc to stop",
    "ช่อง '{}' เป็นแบบอ่านอย่างเดียว": "Field '{}' is read-only", "เลือก '{}' = {}": "Chose '{}' = {}",
    "ล้างค่าในฟอร์มทั้งหมด ({} ช่อง)?": "Clear all form fields ({} fields)?",
    "ตั้งการป้องกันแล้ว ({}) — มีผลเมื่อกดบันทึก": "Protection set ({}) — applies when you save",
    "ไม่พบ '{}' (ถ้าเป็นไฟล์สแกน ให้ทำ OCR ก่อน)": "'{}' not found (for scanned files, run OCR first)",
    "พบ {} แห่ง": "{} found", "พบ '{}' {} แห่ง หน้า {} (กรอบสีน้ำเงิน)": "Found '{}' {} times, pages {} (blue boxes)",
    "อัปเดตเป็น v{} เรียบร้อย": "Updated to v{}", "[สำเร็จ] อัปเดตเป็น v{} แล้ว": "[OK] Updated to v{}",
    "ตรวจสอบอัปเดตไม่ได้ (เช็กอินเทอร์เน็ต)\n{}": "Could not check for updates (check the internet connection)\n{}",
    "มีอะไรใหม่ใน v{}": "What's new in v{}",
    "อัปเดตอัตโนมัติใช้ได้เฉพาะ PDFThai.exe บน Windows\nดาวน์โหลดเองได้ที่:\n{}":
        "Auto-update works only for PDFThai.exe on Windows\nDownload manually from:\n{}",
    "อัปเดตเป็น v{}?\n\nโปรแกรมจะโหลดเฉพาะไฟล์ที่เปลี่ยน แล้วถามก่อนปิดเพื่อติดตั้ง":
        "Update to v{}?\n\nOnly changed files are downloaded; you will be asked before the app closes to install",
    "อัปเดตไม่สำเร็จ:\n{}\n\nดาวน์โหลดเองได้ที่:\n{}": "Update failed:\n{}\n\nDownload manually from:\n{}",
    "โหลด v{} เสร็จแล้ว ({} ไฟล์, {} MB)\nปิดโปรแกรมเพื่อติดตั้งและเปิดใหม่เลยไหม?\n\n(ถ้าเลือก No จะติดตั้งให้ตอนปิดโปรแกรมครั้งถัดไป)":
        "v{} downloaded ({} files, {} MB)\nClose the app to install and reopen now?\n\n(If you choose No, it installs the next time you close the app)",
    "กำลังส่งหน้า {} / {} ไปที่ {}": "Sending page {} / {} to {}",
    "ยกเลิกการพิมพ์ (ส่งไปแล้ว {} หน้า)": "Printing cancelled ({} pages already sent)",
    "ส่งงานพิมพ์ {} หน้า × {} ชุด ไปที่ {}": "Printed {} pages × {} copies to {}",
    "[สำเร็จ] ส่งงานพิมพ์แล้ว {} หน้า": "[OK] Printed {} pages", "ส่งออกข้อความแล้ว: {}": "Text exported: {}",
    "{} v{} พร้อม — OCR: tesseract (แม่นยำ)": "{} v{} ready — OCR: tesseract (accurate)", "{} เปิดอยู่แล้ว": "{} is already open",
    "บันทึกไม่สำเร็จ: {} (ไฟล์อาจเปิดอยู่ในโปรแกรมอื่น)": "Save failed: {} (the file may be open in another program)",
    "บันทึกไม่สำเร็จ:\n{}\n\nลองใช้ 'บันทึกเป็น…'": "Save failed:\n{}\n\nTry 'Save as…'",
    "บันทึกไม่สำเร็จ: {}": "Save failed: {}", "บันทึกไม่สำเร็จ:\n{}": "Save failed:\n{}",
    "ไฟล์: {}": "File: {}", "ขนาดไฟล์: {}": "File size: {}", "จำนวนหน้า: {}": "Pages: {}",
    "ขนาดหน้าแรก: {} × {} มม.": "First page size: {} × {} mm", "ชื่อเรื่อง: {}": "Title: {}", "ผู้สร้าง: {}": "Author: {}",
    "สร้างด้วย: {} / {}": "Created with: {} / {}", "PDF เวอร์ชัน: {}": "PDF version: {}", "เข้ารหัส: {}": "Encryption: {}",
    "ข้ามไฟล์ {}: เปิดไม่ได้": "Skipped {}: cannot open", "{} เสีย — ซ่อมก่อนรวม": "{} is damaged — repaired before combining",
    "ฟอนต์: {} (ฟอนต์เดิมไม่มีอักษรไทย)": "Font: {} (the original font has no Thai characters)", "ฟอนต์: {} (ฟอนต์เดิมไม่มีตัวนี้)": "Font: {} (missing in the original font)",
    "{} (ฟอนต์เดิมในไฟล์) + {} เฉพาะ {}": "{} (font in the file) + {} only for {}", "{} + {} เฉพาะ {}": "{} + {} only for {}", "ฟอนต์: {}": "Font: {}",
    "ใช้เวอร์ชันล่าสุดอยู่แล้ว (v{})": "You have the latest version (v{})",
    "พิมพ์ไม่สำเร็จ: {}": "Printing failed: {}", "พิมพ์ไม่สำเร็จ:\n{}": "Printing failed:\n{}",
    "ลดขนาดไม่สำเร็จ: {}": "Size reduction failed: {}",
    "หน้า {} หน้าตาเปลี่ยนไป": "Page {} no longer looks the same",
    "คงรูปเดิมไว้ {} หน้า เพราะย่อแล้วหน้าตาเปลี่ยน": "Kept the original images on {} page(s): they looked different after reducing",
    "กู้รูป {} รูปที่เสียจากคำสั่งลดขนาดไฟล์ของรุ่นก่อน — ยังไม่ได้บันทึก กดบันทึกเพื่อเก็บ": "Recovered {} image(s) damaged by Reduce file size in an older version — not saved yet, press Save to keep",
    "[กู้รูปแล้ว] {} รูปกลับมาอ่านได้ — ยังไม่ได้บันทึก": "[Recovered] {} image(s) readable again — not saved yet",
    "{} v{}\nโปรแกรม PDF สำหรับใช้ภายในองค์กร\nCreated by Teerawat P.\nใช้ MuPDF (AGPL), qpdf, Tesseract, ฟอนต์ Sarabun (OFL)":
        "{} v{}\nPDF editor for internal company use\nCreated by Teerawat P.\nUses MuPDF (AGPL), qpdf, Tesseract, Sarabun font (OFL)",
    "ซ่อมการอ่านตัวอักษรที่เพี้ยน {} รูปอักษร (เช่น วรรณยุกต์/ตัวเลข) — ค้นหา/คัดลอกได้ถูกต้องแล้ว":
        "Repaired {} garbled glyph mappings (e.g. Thai tone marks/digits) — search and copy now work",
    "ปรับรูปแบบข้อความ {} หน้า ให้แก้ข้อความได้โดยคำอื่นไม่ขยับ (หน้าตาเหมือนเดิม)":
        "Normalized text on {} pages so editing won't shift other words (appearance unchanged)",
    "ไฟล์นี้จดสระ/วรรณยุกต์ไทยไว้ผิด โปรแกรมอ่านจากรูปให้แล้ว แต่ยังไม่แน่ใจ: {} — ตรวจข้อความที่คัดลอกกับหน้าเอกสาร":
        "This file lists Thai vowels/tone marks wrongly. They were read from their shapes; not certain: {} — check copied text against the page",
    "[ตรวจ] สระ/วรรณยุกต์ที่อ่านไม่แน่ใจ: {} — ตรวจข้อความที่คัดลอก": "[Check] Thai marks read with doubt: {} — check the text you copy",
    "ซ่อมชั้นข้อความไม่สำเร็จ: {}": "Text-layer repair failed: {}", "ฟอนต์ ({}): ": "Font ({}): ",
    "เพิ่มโน้ต หน้า {}": "Added note, page {}", " (ย่อตัวอักษรเหลือ {} ให้พอดีกรอบ)": " (text shrunk to {} to fit the box)",
    "เพิ่มข้อความ หน้า {}{}": "Added text, page {}{}", "กรอก '{}' = {}": "Filled '{}' = {}", "กำลัง OCR {}": "Running OCR on {}",
    "ข้ามไฟล์ {}": "Skipped {}", "ปิดทับข้อมูลถาวร หน้า {}": "Redacted permanently, page {}",
    "ช่องนี้รับได้ไม่เกิน {} ตัวอักษร": "This field accepts at most {} characters", "หน้า {}": "Page {}",
    "รูปที่เลือก (หน้า {}) {}×{} มม. • ตอนนี้: {}": "Selected image (page {}) {}×{} mm • now: {}",
    # ---- ข้อความคงที่ (app)
    "เลิกทำแล้ว": "Undone", "เปิดไฟล์ (เลือกได้หลายไฟล์ — เปิดเป็นแท็บ)": "Open files (multiple allowed — each opens in a tab)",
    "บันทึกเป็น": "Save as", "ยังไม่ได้บันทึกการเปลี่ยนแปลง\nต้องการบันทึกก่อนหรือไม่?": "Changes are not saved.\nSave first?",
    "เรียงหน้าใหม่แล้ว": "Pages reordered", "แยกหน้าเป็นไฟล์ใหม่": "Extract pages to a new file",
    "เลือกไฟล์ที่จะรวมต่อท้าย (PDF หรือรูปภาพ)": "Choose files to append (PDF or images)", "แทรกหน้าจากไฟล์": "Insert pages from file",
    "[ใหม่] PDF จากรูปภาพ — ยังไม่ได้บันทึก": "[New] PDF from images — not saved", "กำลังเตรียม…": "Preparing…",
    "ยกเลิก": "Cancel", "กำลังส่งงานพิมพ์…": "Printing…", "พิมพ์": "Print", "กำลัง OCR…": "Running OCR…", "ระดับ:": "Level:",
    "ส่งออกข้อความ": "Export text", "ข้อความ (*.txt)": "Text (*.txt)", "เลือกโฟลเดอร์ที่จะบันทึกรูป": "Choose a folder for the images",
    "ส่งออกเป็นรูปภาพ": "Export as images", "ความละเอียด (dpi):": "Resolution (dpi):",
    "ไม่พบโมเดลภาษาไทย (tessdata/tha.traineddata) — ใช้ OCR ไม่ได้": "Thai OCR model not found (tessdata/tha.traineddata) — OCR unavailable",
    "เปิดเป็นแท็บใหม่": "Open in new tabs", "รวมต่อท้ายไฟล์นี้": "Append to this file", "รหัสผ่าน": "Password",
    "ไฟล์นี้มีรหัสผ่าน:": "This file has a password:", "เปิดไฟล์ไม่ได้ — ไฟล์เสียเกินกว่าจะกู้": "Cannot open — the file is damaged beyond repair",
    "เปิดไฟล์ไม่ได้: ไฟล์เสียเกินกว่าจะกู้\nดูรายละเอียดในบันทึกการทำงาน": "Cannot open: the file is damaged beyond repair\nSee the activity log for details",
    "ไฟล์นี้จำกัดสิทธิ์ไว้ (เช่น ห้ามพิมพ์/ห้ามแก้) — ตอนบันทึกจะคงไว้ (เปลี่ยน/ลบได้ที่ 'รหัสผ่าน/สิทธิ์')":
        "This file has restrictions (such as no printing or editing) — they are kept when you save (change or remove them in 'Password / permissions')",
    "ไฟล์นี้มีรหัสผ่าน — ตอนบันทึกจะคงการป้องกันไว้ (เปลี่ยน/ลบได้ที่ 'รหัสผ่าน/สิทธิ์')":
        "This file has a password — protection is kept when saving (change/remove it in 'Password / permissions')",
    "[เตือน] ไฟล์นี้ถูกซ่อม — ยังไม่ได้บันทึก": "[Warning] This file was repaired — not saved",
    "[ปกติ] เปิดไฟล์แล้ว": "[Normal] File opened", "ลบทุกหน้าไม่ได้ ต้องเหลืออย่างน้อย 1 หน้า": "Cannot delete every page — at least 1 must remain",
    "หน้านี้ถูกหมุน — หมุนกลับเป็น 0° ก่อนแก้ข้อความ": "This page is rotated — rotate it back to 0° before editing text",
    "[เตือน] ข้อความล้นขอบกระดาษ": "[Warning] Text runs off the page", "ไฟล์นี้ไม่มีฟอร์ม": "This file has no form",
    "[ป้องกัน] จะเข้ารหัสตอนบันทึก — ยังไม่ได้บันทึก": "[Protected] Will be encrypted on save — not saved",
    "ลบการป้องกันแล้ว — มีผลเมื่อกดบันทึก": "Protection removed — applies when you save",
    "[ไม่ป้องกัน] จะบันทึกแบบไม่มีรหัสผ่าน": "[Unprotected] Will be saved without a password",
    "เลือกรูปภาพ": "Choose images", "ไม่มีรูปที่เปิดได้": "No images could be opened", "ไม่พบ": "Not found",
    "ติดตั้งอัปเดต": "Install update", "ไม่พบเครื่องพิมพ์ในเครื่องนี้ — ติดตั้งเครื่องพิมพ์ใน Windows ก่อน":
        "No printer found on this computer — install a printer in Windows first",
    "ไม่พบโมเดลภาษาไทย\nวางไฟล์ tha.traineddata ในโฟลเดอร์ tessdata ข้างโปรแกรม":
        "Thai OCR model not found\nPut tha.traineddata in the tessdata folder next to the program",
    "OCR ถูกยกเลิก — ไม่เปลี่ยนแปลงเอกสาร": "OCR cancelled — document unchanged",
    "มาตรฐาน (รูป 150 dpi, คุณภาพ 75%)": "Standard (images 150 dpi, quality 75%)",
    "เล็กที่สุด (รูป 96 dpi, คุณภาพ 60%)": "Smallest (images 96 dpi, quality 60%)",
    "คุณภาพสูง (รูป 220 dpi, คุณภาพ 85%)": "High quality (images 220 dpi, quality 85%)",
    "ไม่มีข้อความ — ถ้าเป็นไฟล์สแกน ให้ทำ OCR ก่อน": "No text — for scanned files, run OCR first",
    "ไม่พบ tesseract — ใช้ OCR สำรองในตัว (แม่นยำน้อยกว่า)": "tesseract not found — using the built-in fallback OCR (less accurate)",
    "รหัสผ่านไม่ถูกต้อง": "Wrong password",
    "ไม่พบข้อความตรงนี้ (ถ้าเป็นไฟล์สแกน ให้ทำ OCR ก่อน หรือใช้ 'เพิ่มข้อความ')":
        "No text here (for scanned files, run OCR first, or use 'Add text')",
    "ข้อความโน้ต:": "Note text:",
    "ข้อความทับเนื้อหาด้านล่าง — กด Ctrl+Z แล้วเลือก 'ดันเนื้อหาด้านล่างลง' หรือ 'ย่อให้พอดี'":
        "Text overlaps content below — press Ctrl+Z and choose 'Push content below down' or 'Shrink to fit'",
    "[เตือน] ข้อความทับเนื้อหาด้านล่าง": "[Warning] Text overlaps content below", "ต้องใส่รหัสเพื่อเปิด": "Open password required",
    "จำกัดสิทธิ์": "Permissions restricted", "(ไม่มีรายละเอียด)": "(no details)",
    "OCR เสร็จ แต่แท็บของไฟล์นั้นถูกปิดไปแล้ว — ไม่ได้ใช้ผล": "OCR finished, but that file's tab was closed — result discarded",
    "OCR เสร็จ — ค้นหา/คัดลอกข้อความได้แล้ว": "OCR finished — text can now be searched/copied",
    "ตรวจทานผลเสมอ: Tesseract อาจอ่านวรรณยุกต์ (่ ้) หลุด": "Always proofread: Tesseract may miss Thai tone marks (่ ้)",
    "ข้อความ (รองรับภาษาไทย):": "Text (Thai supported):", "ขนาดตัวอักษร (pt):": "Font size (pt):",
    " (กรอบเล็กเกินไป — ข้อความไม่ถูกใส่)": " (box too small — text not added)", "ยกเลิกการแก้ข้อความ": "Text edit cancelled",
    "ไม่เลือก": "None", "ข้าม": "Skip", "ใช่": "Yes", "ไม่": "No",
    "ข้อความ/ภาพใต้กรอบจะถูกลบออกจากไฟล์อย่างถาวร (ไม่ใช่แค่ทับสีดำ)\nช่องฟอร์ม คอมเมนต์ และลิงก์ที่แตะกรอบถูกเอาออกด้วย\nดำเนินการต่อ?":
        "Text/images under the box will be removed from the file permanently (not just covered in black)\n"
        "Form fields, comments and links that touch the box are removed too\nContinue?",
    "(เอาออกด้วยเพราะแตะกรอบ: {})": "(also removed, touching the box: {})", "ใต้กรอบเป็นภาพแบบลวดลายเติมพื้น ลบเฉพาะส่วนไม่ได้": "The picture under the box is a fill pattern; part of it cannot be removed", "ปิดทับหน้า {}: ยังมีรูปวาดที่ยื่นออกนอกกรอบ {} ชิ้น": "Black out page {}: {} drawing(s) reach outside the box and are still there",
    "[มีรูปชื่อเดียวกันอยู่แล้ว {} ไฟล์] ในโฟลเดอร์นี้ เขียนทับไหม?\n\n{}": "[{} pictures with these names already exist] Replace the ones in this folder?\n\n{}", "[ยังไม่ได้ส่งออก] ไฟล์รูปเดิมไม่เปลี่ยน": "[Not exported] The existing pictures were not changed",
    "[ปิดทับยังไม่หมด] ใต้กรอบยังมีรูปวาด {} ชิ้นที่ยื่นออกนอกกรอบ (เช่น ลายเซ็น)": "[Not fully blacked out] {} drawing(s) under the box reach outside it (such as a signature)",
    "ข้อความ รูป และเส้นใต้กรอบถูกลบแล้ว แต่รูปวาดพวกนี้ยังอยู่ในไฟล์ทั้งชิ้น คนที่เอากรอบดำออกได้จะเห็น\nลากกรอบใหม่ให้คลุมทั้งชิ้น": "Text, pictures and lines under the box are gone, but these drawings are still in the file; anyone who removes the black box can see them.\nDraw the box again so that it covers the whole drawing.",
    "ยังมีข้อความเหลืออยู่ใต้กรอบ {} ตัวอักษร": "{} letters are still there under the box",
    "กรอกข้อมูล": "Fill in", "ช่องลายเซ็นดิจิทัล — ใช้ 'ลายเซ็น/ตรายาง' วางรูปลายเซ็นแทน":
        "Digital signature field — use 'Signature / stamp' to place a signature image instead",
    # ---- dialogs.py
    "คลังของคุณ (เก็บไว้ที่ {})": "Your library (stored in {})", "เปิดรูปไม่ได้:\n{}": "Cannot open image:\n{}",
    "ลบ '{}' ออกจากคลัง?": "Remove '{}' from the library?", "[ผิดพลาด] {}": "[Error] {}",
    "รูปภาพ (*.jpg *.jpeg *.png *.tif *.tiff *.bmp *.gif *.webp)": "Images (*.jpg *.jpeg *.png *.tif *.tiff *.bmp *.gif *.webp)",
    "ตกลง": "OK", "ใช้กับหน้า": "Apply to pages", "เลือกสี": "Choose colour", "ลายเซ็น / ตรายาง": "Signature / stamp",
    "สีหมึก:": "Ink colour:", "สีเดิมของไฟล์": "Original", "น้ำเงินเข้ม": "Dark blue", "เลือกสีเอง…": "Other colour…", "กำหนดเอง {}": "Custom {}",
    "ใช้กับรูปที่เลือก ไฟล์เดิมไม่ถูกแก้ กลับไปสีเดิมได้": "For the selected picture. The file is not changed; Original brings its colour back.",
    "[เปลี่ยนสีไม่ได้] รูปนี้มีพื้นหลังทึบ — เพิ่มรูปอีกครั้ง แล้วตอบ 'ใช่' ให้ทำพื้นใส": "[Cannot change the colour] This picture has a solid background. Add it again and answer 'Yes' to make the white transparent.",
    "ใช้รายการนี้ → คลิกบนหน้าเพื่อวาง": "Use this → click on the page to place", "วาดลายเซ็น": "Draw signature",
    "ล้าง": "Clear", "เลือกรูปลายเซ็น/ตรายาง": "Choose a signature/stamp image",
    "ชื่อ": "Name", "ตั้งชื่อ:": "Name:", "พื้นหลัง": "Background",
    "ทำพื้นหลังสีขาวให้โปร่งใส?\n(แนะนำสำหรับลายเซ็น/ตรายางที่สแกนมา)": "Make the white background transparent?\n(Recommended for scanned signatures/stamps)",
    "รหัสผ่านและสิทธิ์": "Password and permissions", "ต้องใส่รหัสผ่านเพื่อเปิดไฟล์": "Require a password to open the file",
    "จำกัดสิทธิ์ (ต้องใช้รหัสเจ้าของเพื่อปลดล็อก)": "Restrict permissions (owner password needed to unlock)",
    "อนุญาตให้พิมพ์": "Allow printing", "อนุญาตให้คัดลอกข้อความ/รูป": "Allow copying text/images",
    "อนุญาตให้แก้ไขเอกสาร": "Allow editing", "อนุญาตให้คอมเมนต์และกรอกฟอร์ม": "Allow comments and form filling",
    "ไม่ใช้รหัสผ่าน (ลบการป้องกันออกตอนบันทึก)": "No password (remove protection on save)", "รหัสเปิดไฟล์": "Open password",
    "สิทธิ์การใช้งาน": "Permissions", "ใส่ลายน้ำ": "Add watermark", "สำเนา": "COPY", "ข้อความ:": "Text:",
    "ขนาดตัวอักษร:": "Font size:", "สี:": "Colour:", "ความทึบ:": "Opacity:", "มุม:": "Angle:", "ตัวหนา": "Bold",
    "ตำแหน่ง:": "Position:", "หัว-ท้ายกระดาษ / เลขหน้า / Bates": "Header and footer / page numbers / Bates",
    "ข้อความ (เว้นว่างได้)": "Text (optional)", "หน้า {page} / {total}": "Page {page} / {total}", " มม.": " mm",
    "ระยะขอบซ้าย-ขวา:": "Left/right margin:", "ระยะขอบบน-ล่าง:": "Top/bottom margin:", "เลขหน้าเริ่มที่:": "Start page number at:",
    "เลข Bates": "Bates numbering", "คำนำหน้า:": "Prefix:", "เริ่มที่:": "Start at:", "จำนวนหลัก:": "Digits:",
    "สร้าง PDF จากรูปภาพ": "Create PDF from images", "+ เพิ่มรูป": "+ Add images", "ลบที่เลือก": "Remove selected",
    "ขนาดหน้า:": "Page size:", "ขอบ:": "Margin:", "ทำ OCR ต่อเลย (ให้ค้นหาข้อความได้)": "Run OCR afterwards (make text searchable)",
    "เลือกรูป": "Choose images", "ทุกหน้า": "All pages", "กำหนดเอง": "Custom", "เช่น 1-3, 5": "e.g. 1-3, 5",
    "วาดลายเซ็นใหม่…": "Draw new signature…", "เพิ่มจากไฟล์รูป…": "Add from image file…", "ลบ": "Delete",
    "วิธีวาง: คลิกตรงจุดที่ต้องการ (กว้าง 120 pt) หรือลากกรอบเพื่อกำหนดขนาดเอง • วางได้หลายจุด กด Esc หรือปุ่ม 'เลือก' เพื่อหยุด":
        "How to place: click where you want it (120 pt wide) or drag a box to set the size • place as many as you like; "
        "press Esc or 'Select' to stop",
    "ชื่อ เช่น ลายเซ็นผู้จัดการ": "Name, e.g. My signature", "ชื่อ:": "Name:", "บันทึกลงคลัง": "Save to library",
    "รหัสเจ้าของ (ห้ามซ้ำกับรหัสเปิดไฟล์)": "Owner password (must differ from the open password)",
    "ใช้การเข้ารหัส AES-256 • มีผลเมื่อกดบันทึก • ถ้าลืมรหัส จะเปิดไฟล์ไม่ได้อีก":
        "Uses AES-256 encryption • applies when you save • if you forget the password, the file cannot be opened",
    "ขึ้นบรรทัดใหม่ด้วย \\n เช่น สำเนา\\nห้ามเผยแพร่": "New line with \\n, e.g. COPY\\nDO NOT DISTRIBUTE",
    "เฉียง 45°": "Diagonal 45°", "แนวนอน 0°": "Horizontal 0°", "เฉียง -45°": "Diagonal -45°", "แนวตั้ง 90°": "Vertical 90°",
    "ทับบนเนื้อหา (เห็นแน่นอน แม้เป็นไฟล์สแกน)": "On top of content (always visible, even on scans)",
    "อยู่ใต้เนื้อหา": "Behind content", "กลาง": "Centre",
    "รหัสพิเศษ: {page} เลขหน้า • {total} จำนวนหน้า • {date} วันที่ (พ.ศ.) • {date_en} วันที่ (ค.ศ.) • {file} ชื่อไฟล์ • {bates} เลข Bates":
        "Codes: {page} page number • {total} page count • {date} date (Buddhist year) • {date_en} date (AD) • {file} file name • {bates} Bates number",
    "เลขหน้า กลางล่าง": "Page number, bottom centre", "Bates ขวาล่าง": "Bates, bottom right", "วันที่ ขวาบน": "Date, top right",
    "เช่น RCL-": "e.g. RCL-", "ใส่": "Apply", "หัวซ้าย": "Header left", "หัวกลาง": "Header centre", "หัวขวา": "Header right",
    "ท้ายซ้าย": "Footer left", "ท้ายกลาง": "Footer centre", "ท้ายขวา": "Footer right",
    "ลากเพื่อเรียงลำดับหน้า:": "Drag to reorder pages:", "A4 (วางรูปพอดีกระดาษ)": "A4 (fit image to page)",
    "ขนาดเท่ารูป": "Same as image", "สร้าง PDF": "Create PDF", "ยังไม่ได้วาด": "Nothing drawn yet", "ลายเซ็น": "Signature",
    "เพิ่มรูป": "Add images", "รหัสเปิดไฟล์ต้องยาวอย่างน้อย 4 ตัว": "The open password must be at least 4 characters",
    "ยืนยัน": "Confirm", "พิมพ์รหัสเปิดไฟล์อีกครั้ง:": "Type the open password again:", "หัวกระดาษ": "Header",
    "ท้ายกระดาษ": "Footer", "ตัวอย่างหน้าแรก: ": "First page preview: ",
    "รหัสเจ้าของต้องยาวอย่างน้อย 4 ตัว": "The owner password must be at least 4 characters",
    "รหัสเจ้าของต้องไม่ซ้ำกับรหัสเปิดไฟล์": "The owner password must differ from the open password",
    "รหัสเปิดไฟล์ไม่ตรงกัน": "Open passwords do not match", "(ยังไม่มีข้อความ)": "(no text yet)",
    # ---- inlineedit.py
    "ฟอนต์: {}  •  {} pt": "Font: {}  •  {} pt", "{}ฟอนต์: {}  •  {} pt": "{}Font: {}  •  {} pt",
    "[ผิดพลาด] พรีวิวไม่ได้: {}": "[Error] Preview failed: {}",
    "[เตือน: ล้นขอบกระดาษ {} มม.] ตัดข้อความหรือติ๊ก 'ย่อให้พอดี'": "[Warning: {} mm off the page] Shorten the text or tick 'Shrink to fit'",
    "[ดันลง {} pt] {} บรรทัด — เนื้อหาด้านล่างเลื่อนตาม": "[Pushed down {} pt] {} lines — content below moves too",
    "[ย่อ {}] {} บรรทัด": "[Shrunk {}] {} lines", "[พอดี] {} บรรทัด": "[Fits] {} lines", "✓ ตกลง": "✓ OK",
    "Ctrl+Enter หรือคลิกที่อื่นบนหน้า": "Ctrl+Enter or click elsewhere on the page", "✕ ยกเลิก": "✕ Cancel",
    "ลบย่อหน้า": "Delete paragraph", "ดันเนื้อหาด้านล่างลง": "Push content below down", "ย่อให้พอดีที่เดิม": "Shrink to fit",
    "ฟอนต์ที่ใช้: อัตโนมัติ = ฟอนต์เดิมในไฟล์ → ฟอนต์เดียวกันในเครื่องหรือในโปรแกรม → ฟอนต์ที่กว้างเท่ากัน → Sarabun":
        "Font: Auto = font embedded in the file → same font on this PC or in the program → font with matching widths → Sarabun",
    "ฟอนต์: อัตโนมัติ (แนะนำ)": "Font: Auto (recommended)",
    "[แก้ไข] พิมพ์ได้เลย — หน้าจะแสดงผลจริงขณะพิมพ์": "[Editing] Type — the page updates live",
    "[ฟอนต์แทน] ": "[Substitute font] ",
    "[เตือน: ทับเนื้อหาด้านล่าง] ติ๊ก 'ดันเนื้อหาด้านล่างลง' หรือ 'ย่อให้พอดี'":
        "[Warning: overlaps content below] Tick 'Push content below down' or 'Shrink to fit'",
    # ---- printdialog.py / printjob.py
    "ทุกหน้า ({} หน้า)": "All pages ({} pages)", "หน้าปัจจุบัน (หน้า {})": "Current page (page {})",
    "หน้าที่เลือกในแถบหน้า ({} หน้า)": "Pages selected in thumbnails ({} pages)",
    "แผ่นที่ {} / {}  (หน้า {} ของเอกสาร)": "Sheet {} / {}  (document page {})", "จะพิมพ์ {} หน้า": "{} pages will print",
    "เครื่องพิมพ์": "Printer", "ตั้งค่าขั้นสูงของเครื่องพิมพ์…": "Advanced printer settings…", "จำนวนชุด:": "Copies:",
    "หน้าที่จะพิมพ์": "Pages to print", "กำหนดเอง:": "Custom:", "กระดาษและขนาด": "Paper and scaling", "กระดาษ:": "Paper:",
    "พอดีกระดาษ": "Fit to paper", "ขนาดจริง (100%)": "Actual size (100%)", "ย่อเฉพาะหน้าที่ใหญ่เกินกระดาษ": "Shrink oversized pages only",
    "ขนาด:": "Scale:", "พิมพ์หน้าเดียว": "One-sided", "สองหน้า — พลิกด้านยาว": "Two-sided — flip on long edge",
    "สองหน้า — พลิกด้านสั้น": "Two-sided — flip on short edge", "สองหน้า:": "Duplex:",
    "หมุนหน้าแนวนอนให้พอดีกระดาษอัตโนมัติ": "Auto-rotate landscape pages to fit the paper",
    "พิมพ์ไฮไลต์ / โน้ต / คอมเมนต์": "Print highlights / notes / comments", "พิมพ์ขาวดำ (ประหยัดหมึกสี)": "Print in black and white (saves colour ink)",
    "พิมพ์เป็นภาพ (ใช้เมื่อตัวหนังสือหายหรือเพี้ยนบนกระดาษ)": "Print as a picture (only if text is missing or wrong on paper)",
    "◀ ก่อนหน้า": "◀ Previous", "ถัดไป ▶": "Next ▶", "ตั้งค่าเครื่องพิมพ์": "Printer settings",
    "[กำลังติดต่อ] เครื่องพิมพ์นี้ตอบช้า รอสักครู่": "[Connecting] This printer is slow to answer, please wait",
    "[รอเครื่องพิมพ์ตอบ] ตอบแล้วจะพิมพ์ให้ทันที": "[Waiting for the printer] Prints as soon as it answers",
    "[ยังไม่ได้เลือกเครื่องพิมพ์] เลือกชื่อเครื่องพิมพ์ก่อน": "[No printer chosen] Choose a printer name first",
    "[ออฟไลน์] Windows แจ้งว่าเครื่องพิมพ์นี้ไม่ได้ต่ออยู่": "[Offline] Windows says this printer is not connected",
    "[ติดต่อไม่ได้] เครื่องพิมพ์นี้ไม่ตอบ (รหัส {})": "[No answer] This printer does not answer (code {})",
    "ติดต่อเครื่องพิมพ์นี้ไม่ได้ จึงยังไม่ได้พิมพ์\nเลือกเครื่องพิมพ์อื่น หรือตรวจว่าเครื่องพิมพ์และเครื่องที่แชร์เปิดอยู่ แล้วกดพิมพ์ใหม่":
        "This printer does not answer, so nothing was printed.\nChoose another printer, or check that the printer and the computer sharing it are on, then print again.",
    "ไม่พบเครื่องพิมพ์ในเครื่องนี้": "No printer found on this computer", "เช่น 1-3, 5, 8": "e.g. 1-3, 5, 8",
    "ตัวอย่างก่อนพิมพ์": "Print preview", "ไม่มีหน้าที่จะพิมพ์": "No pages to print", "  (ค่าเริ่มต้น)": "  (default)",
    "รูปแบบไม่ถูกต้อง: '{}' (ตัวอย่าง: 1-3, 5, 8)": "Invalid format: '{}' (example: 1-3, 5, 8)",
    "ช่วงหน้า '{}' อยู่นอก 1–{}": "Page range '{}' is outside 1–{}", "ยังไม่ได้ระบุหน้า": "No pages specified",
    "เปิดเครื่องพิมพ์ไม่ได้ (เครื่องพิมพ์ออฟไลน์หรือถูกยกเลิก)": "Could not open the printer (offline or cancelled)",
    # ---- textedit.py / fontdb.py
    "Sarabun{} (แทน {} — ไม่มีในเครื่อง)": "Sarabun{} (instead of {} — not installed)", "{} บรรทัด": "{} lines",
    "ข้อความยาวกว่าที่ว่าง — ย่อตัวอักษรเหลือ {}": "Text is longer than the space — shrunk to {}",
    "{} (ฟอนต์เดิมในไฟล์)": "{} (font in the file)", "ย่อตัวอักษรเหลือ {}": "text shrunk to {}",
    "ดันเนื้อหาด้านล่างลง {} pt": "pushed content below down {} pt", "ล้นขอบกระดาษ {} มม.": "{} mm off the page",
    "{} (ฟอนต์ในโปรแกรม)": "{} (bundled font)", "{} (ฟอนต์ในโปรแกรม — ความกว้างตรงกับ {})": "{} (bundled font — widths match {})",
    "{} (ฟอนต์ในเครื่อง)": "{} (installed font)", "{} (ฟอนต์ในเครื่อง — ความกว้างตรงกับ {})": "{} (installed font — widths match {})",
    "{} (แทน {} — ไม่มีในเครื่อง)": "{} (instead of {} — not installed)", "{} (เลือกเอง)": "{} (chosen)",
    "{} — ความกว้างตรงกับฟอนต์เดิม": "{} — widths match the original font", " ปรับขนาด {} ให้กว้างเท่าเดิม": " scaled {} to keep the original width",
    " (ไทย {})": " (Thai {})", "ลบข้อความทั้งบรรทัดแล้ว": "Deleted the whole line", "วางข้อความไม่สำเร็จ (พื้นที่ไม่พอ)": "Could not place the text (not enough space)",
    "ไม่มีในเครื่อง": "not installed", "ลบทั้งย่อหน้าแล้ว": "Deleted the whole paragraph", "ทับเนื้อหาด้านล่าง": "overlaps content below",
    " + Sarabun เฉพาะคำไทย": " + Sarabun for Thai words only",
    "Helvetica (ฟอนต์มาตรฐาน PDF)": "Helvetica (standard PDF font)", "Helvetica Bold (ฟอนต์มาตรฐาน PDF)": "Helvetica Bold (standard PDF font)",
    "Times (ฟอนต์มาตรฐาน PDF)": "Times (standard PDF font)", "Times Bold (ฟอนต์มาตรฐาน PDF)": "Times Bold (standard PDF font)",
    "Courier (ฟอนต์มาตรฐาน PDF)": "Courier (standard PDF font)", "Courier Bold (ฟอนต์มาตรฐาน PDF)": "Courier Bold (standard PDF font)",
    # ---- updater / repair / ocr / pagetools
    "โหลด {}/{}: {}": "Downloading {}/{}: {}", "กำลังอ่านรายการไฟล์บนเซิร์ฟเวอร์…": "Reading the file list on the server…",
    "กำลังเทียบไฟล์กับเครื่องนี้…": "Comparing files with this PC…", "โหลดเสร็จ": "Download complete", "ยกเลิกโดยผู้ใช้": "Cancelled by user",
    "โหลดทั้งไฟล์ (เครือข่ายไม่รองรับการโหลดบางส่วน)…": "Downloading the whole file (network does not support partial downloads)…",
    "เซิร์ฟเวอร์ไม่รองรับการโหลดบางส่วน": "The server does not support partial downloads", "กำลังโหลดทั้งไฟล์…": "Downloading the whole file…",
    "ซ่อมด้วย qpdf สำเร็จ ได้ {} หน้า": "Repaired with qpdf: {} pages", "อ่านไฟล์ไม่ได้: {}": "Cannot read file: {}",
    "MuPDF เปิดไม่ได้: {}": "MuPDF cannot open it: {}", "qpdf ซ่อมไม่ได้: {}": "qpdf cannot repair it: {}", "หน้า {}: {}": "Page {}: {}",
    "MuPDF เปิดได้แต่ไม่พบหน้า — ลองซ่อมด้วย qpdf": "MuPDF opened it but found no pages — trying qpdf",
    "ไฟล์มีรหัสผ่าน — ต้องใส่รหัสก่อน": "The file has a password — enter it first",
    "ผังหน้าพัง": "the page list is broken", "ไม่เหลือหน้าที่อ่านได้": "no readable page is left", "หาหน้าในไฟล์ไม่ได้: {}": "Could not look for pages in the file: {}",
    "สร้างผังหน้าใหม่จากหน้าที่ยังอยู่ในไฟล์ ได้ {} หน้า": "Made a new page list from the pages still in the file: {} page(s)",
    "ไฟล์เสีย — MuPDF สร้างโครงสร้างใหม่ให้แล้ว": "File was damaged — MuPDF rebuilt its structure",
    "เครื่องยนต์ OCR: {}": "OCR engine: {}", "หน้า {}: OCR แล้ว ({} ตัวอักษร)": "Page {}: OCR done ({} characters)",
    "[ไม่ใช้ผล OCR] หน้า {} ถูกแก้ระหว่างที่กำลังอ่าน — จะอ่านใหม่จากหน้าปัจจุบัน": "[OCR result not used] Page {} was changed while it was being read — it will be read again",
    "หน้า {}: มีข้อความอยู่แล้ว — ข้าม": "Page {}: already has text — skipped", "หน้า {}/{}": "Page {}/{}",
    "หน้า {}: OCR ล้มเหลว ({}) — คงหน้าเดิมไว้": "Page {}: OCR failed ({}) — page kept as is", "เสร็จ": "Done",
    "ฝังใน MuPDF (สำรอง)": "built into MuPDF (fallback)",
    "ลายน้ำ": "Watermark", "รหัสผ่าน/สิทธิ์": "Password / permissions", "หัว-ท้ายกระดาษ / เลขหน้า": "Header and footer / page numbers",
    "แยกหน้าที่เลือก": "Extract selected pages",
    "ลากไฟล์ PDF/รูปมาวางตรงนี้ = รวมเป็นไฟล์เดียว (แทรกตรงจุดที่วาง)\nลากภาพย่อ = เรียงหน้าใหม่ • ปุ่ม ⟲ ⟳ บนภาพย่อ = หมุนหน้า • คลิกขวา = เมนูหน้า\nCtrl + หมุนล้อเมาส์ = ย่อ/ขยายภาพหน้า":
        "Drop PDF/image files here = combine into one file (inserted where you drop)\n"
        "Drag thumbnails = reorder pages • ⟲ ⟳ buttons on a thumbnail = rotate • right-click = page menu\n"
        "Ctrl + mouse wheel = smaller/larger page pictures",
    "แทรกที่นี่ (ก่อนหน้า {})": "Insert here (before page {})", "ก่อนหน้า {}": "Before page {}", "ต่อท้ายไฟล์": "Append to end", "{}: {} หน้า": "{}: {} pages",
    "ข้ามไฟล์ {}: เปิดไม่ได้ ({})": "Skipped {}: cannot open ({})",
    # ---- เลือกข้อความ / แถบคำสั่ง / คอมเมนต์ / ประวัติ (v0.7)
    "เลือกพื้นที่ — ลากกรอบคลุมส่วนที่ต้องการ แล้วเลือกคำสั่งจากแถบที่ขึ้นมา (Ctrl+C = คัดลอก)":
        "Select area — drag a box over what you need, then pick a command from the bar that appears (Ctrl+C = copy)",
    "เลือกข้อความ — ลากคลุมข้อความ แล้วเลือกคำสั่งจากแถบที่ขึ้นมา (Ctrl+C = คัดลอก, ดับเบิลคลิก = เลือกคำ)":
        "Select text — drag over text, then pick a command from the bar that appears (Ctrl+C = copy, double-click = word)",
    "คอมเมนต์ — ลากคลุมข้อความ: ขีดฆ่า + กล่องให้พิมพ์ข้อความ": "Comment — drag over text: strikethrough + a box to type in",
    "เลือกพื้นที่": "Select area", "เลือกข้อความ": "Select text", "เลือกและแก้ไข": "Select and edit",
    "ฟ้า": "Sky blue", "ชมพู": "Pink",
    "คัดลอก": "Copy", "คัดลอกเป็นรูป": "Copy as image", "ไฮไลต์ ({})": "Highlight ({})",
    "ไฮไลต์สี{} — กดลูกศรเพื่อเลือกสีอื่น": "Highlight in {} — click the arrow for other colors",
    "ไฮไลต์ สีอื่น": "Highlight, other color", "สีไฮไลต์": "Highlight color", "วาด": "Draw", "หมุน": "Rotate",
    "คัดลอกข้อความที่เลือก (Ctrl+C)": "Copy the selected text (Ctrl+C)",
    "คัดลอกพื้นที่ที่เลือกเป็นรูปภาพ": "Copy the selected area as an image",
    "ขีดฆ่าข้อความที่เลือก แล้วพิมพ์คอมเมนต์ในกล่องข้อความ": "Strike through the selected text, then type a comment in a text box",
    "แปะโน้ตท้ายข้อความที่เลือก": "Attach a note after the selected text",
    "เลือกข้อความทั้งหน้า (Ctrl+A)": "Select all text on this page (Ctrl+A)",
    "ค้นหา (Ctrl+F)": "Search (Ctrl+F)", "พิมพ์ข้อความที่นี่…": "Type here…",
    "โน้ต — พิมพ์แล้วกด ตกลง (Ctrl+Enter)": "Note — type, then press OK (Ctrl+Enter)",
    "[พิมพ์อยู่] ขีดฆ่าแล้ว พิมพ์คอมเมนต์ในกล่องได้เลย — ฟอนต์ ขนาด สี กรอบ ปรับที่แผงขวา • คลิกที่อื่น = เสร็จ • ไม่พิมพ์ = ขีดฆ่าอย่างเดียว":
        "[Typing] Struck through. Type the comment in the box — font, size, colour, border: right panel • click elsewhere = done • nothing typed = strike-through only",
    "พิมพ์คอมเมนต์ แล้วกด ตกลง / Ctrl+Enter / คลิกที่อื่น — Esc = ไม่ใส่ข้อความ":
        "Type the comment, then OK / Ctrl+Enter / click elsewhere — Esc = no text",
    "ยกเลิกคอมเมนต์": "Comment cancelled",
    "[คัดลอกแล้ว] {} ตัวอักษร — วางที่อื่นได้ด้วย Ctrl+V": "[Copied] {} characters — paste anywhere with Ctrl+V",
    "คัดลอกข้อความ {} ตัวอักษร: '{}'": "Copied {} characters: '{}'",
    "[คัดลอกแล้ว] รูปขนาด {}×{} พิกเซล — วางที่อื่นได้ด้วย Ctrl+V": "[Copied] image {}×{} px — paste anywhere with Ctrl+V",
    "คัดลอกพื้นที่เป็นรูป หน้า {} ({}×{} พิกเซล)": "Copied area as image, page {} ({}×{} px)",
    "ไม่มีข้อความที่เลือก — ถ้าเป็นไฟล์สแกน ให้ทำ OCR ก่อน": "No text selected — for a scanned file, run OCR first",
    "ไฮไลต์ ({}) หน้า {}: '{}'": "Highlight ({}), page {}: '{}'",
    "ขีดเส้นใต้ หน้า {}: '{}'": "Underline, page {}: '{}'", "ขีดฆ่า หน้า {}: '{}'": "Strikethrough, page {}: '{}'",
    "ขีดฆ่า หน้า {}: '{}' (ไม่ได้พิมพ์คอมเมนต์)": "Strikethrough, page {}: '{}' (no comment typed)",
    "คอมเมนต์ หน้า {}: ขีดฆ่า '{}' + \"{}\"": "Comment, page {}: struck '{}' + \"{}\"",
    "คอมเมนต์ หน้า {}: \"{}\"": "Comment, page {}: \"{}\"", "โน้ต หน้า {}: \"{}\"": "Note, page {}: \"{}\"",
    "ทำซ้ำ": "Redo", "ย้อนกลับ 1 ขั้น": "Go back 1 step", "ทำซ้ำขั้นที่ย้อนไป": "Redo the step you undid",
    "ประวัติการแก้ไข": "Edit history", "ดูทุกขั้นที่แก้ไข แล้วคลิกเพื่อย้อนกลับ": "See every edit and click one to go back to it",
    "ประวัติ": "History", "↶ เลิกทำ": "↶ Undo", "↷ ทำซ้ำ": "↷ Redo", "ตอนนี้": "now", "ย้อนแล้ว": "undone",
    "คลิกขั้นใดก็ได้เพื่อย้อนไปที่ขั้นนั้น (ย้อนแล้วยังทำซ้ำกลับได้)": "Click any step to go back to it (you can still redo afterwards)",
    "เลิกทำ: {}": "Undo: {}", "ทำซ้ำ: {}": "Redo: {}", "เลิกทำ {} ขั้น": "Undid {} steps", "ทำซ้ำ {} ขั้น": "Redid {} steps",
    "{} — กด Ctrl+Z / Ctrl+Y หรือคลิกในแผงประวัติเพื่อย้อน/ทำซ้ำ": "{} — press Ctrl+Z / Ctrl+Y or click in the History panel to undo/redo",
    "ขั้นที่เก่ากว่านี้ถูกล้างแล้ว (เก็บย้อนหลังได้ {} ขั้น)": "Older steps were cleared (up to {} steps are kept)",
    "เปิดไฟล์": "Opened file", "เปิดไฟล์ {}": "Opened {}", "สร้าง PDF จากรูป {} หน้า": "Created PDF from {} images",
    "เครื่องมือ": "Tools",
    "[รอเลือก] คลิกย่อหน้าที่จะแก้ข้อความ • คลิกรูป/ลายเซ็นเพื่อย้ายหรือย่อ-ขยาย • Esc = ออกจากโหมดแก้ไข":
        "[Waiting] Click a paragraph to edit its text • click an image/signature to move or resize • Esc = leave edit mode",
    # ---- กล่องข้อความคอมเมนต์ (v0.6.37)
    "คอมเมนต์ (กล่องข้อความ) — คลิกบนหน้าแล้วพิมพ์ได้เลย (ลากกรอบ = กำหนดความกว้าง) • ลากกล่อง = ย้าย • ฟอนต์/ขนาด/เส้นกรอบ/พื้นหลัง ปรับที่แผงขวา":
        "Comment (text box) — click on the page and type (drag a frame = set width) • drag a box = move • font/size/border/background in the right panel",
    "ขีดฆ่า + คอมเมนต์": "Strike + comment", "พิมพ์ข้อความ…": "Type here…", "กล่องข้อความ": "Text box",
    "ฟอนต์ในเครื่องและที่มากับโปรแกรม (พิมพ์ชื่อเพื่อค้นหา)": "Installed and bundled fonts (type a name to search)", "Sarabun (มากับโปรแกรม)": "Sarabun (bundled)",
    "ตัวอักษร:": "Text:", "เส้นกรอบ:": "Border:", "สีกรอบ:": "Border colour:", "พื้นหลัง:": "Background:",
    "ไม่มีเส้นกรอบ": "No border", "บาง 0.5 pt": "Thin 0.5 pt", "หนา 2 pt": "Thick 2 pt", "หนามาก 3 pt": "Extra thick 3 pt",
    "ไม่มีพื้น (โปร่งใส)": "None", "เหลืองอ่อน": "Light yellow", "ฟ้าอ่อน": "Light blue", "เขียวอ่อน": "Light green",
    "ชมพูอ่อน": "Light pink", "เทาอ่อน": "Light grey", "เหลืองเข้ม": "Dark yellow",
    "ลบกล่องนี้": "Delete this box",
    "คลิกบนหน้า = กล่องใหม่ (ลากกรอบ = กำหนดความกว้าง) • ลากกล่อง = ย้าย • ลากจุดที่มุม/ขอบ = ย่อ-ขยายกล่อง • คลิกกล่อง = แก้ข้อความ • Delete = ลบกล่องที่เลือก • ค่าที่ตั้งไว้ใช้กับกล่องถัดไปด้วย":
        "Click on the page = new box (drag = set width) • drag a box = move • drag a corner/edge handle = resize • click a box = edit text • Delete = delete the selected box • settings carry over to the next box",
    "กำลังพิมพ์ หน้า {}": "Typing, page {}", "กล่องที่เลือก หน้า {}": "Selected box, page {}", "ค่าสำหรับกล่องถัดไป": "Settings for the next box",
    "[พิมพ์อยู่] คลิกที่อื่น / Esc / Ctrl+Enter = เสร็จ": "[Typing] Click elsewhere / Esc / Ctrl+Enter = done",
    "[เลือกอยู่] เปลี่ยนค่าแล้วมีผลกับกล่องนี้ทันที": "[Selected] Changes apply to this box immediately",
    "[พร้อม] คลิกบนหน้าเพื่อวางกล่องข้อความ": "[Ready] Click on the page to place a text box",
    "[พิมพ์อยู่] พิมพ์ในกล่องได้เลย — คลิกที่อื่น / Esc / Ctrl+Enter = เสร็จ • ฟอนต์/สี/เส้นกรอบ ปรับที่แผงขวา":
        "[Typing] Type in the box — click elsewhere / Esc / Ctrl+Enter = done • font/colour/border in the right panel",
    "ไม่ได้สร้างกล่องข้อความ (กล่องว่าง)": "No text box created (empty)", "ไม่มีการเปลี่ยนแปลง": "No changes",
    "กล่องข้อความ หน้า {}: \"{}\"": "Text box, page {}: \"{}\"", "แก้กล่องข้อความ หน้า {}: \"{}\"": "Edited text box, page {}: \"{}\"",
    "ลากเพื่อย้าย • คลิก = แก้ข้อความ • Delete = ลบ": "Drag to move • click = edit text • Delete = delete",
    # ---- v0.6.38: ย่อ-ขยายกล่อง, แผงขวาค้าง, กรอบตอนแก้ข้อความ
    "ลากเพื่อย้าย • ลากจุดที่มุม/ขอบ = ย่อ-ขยาย • คลิก = แก้ข้อความ • Delete = ลบ":
        "Drag to move • drag a corner/edge handle = resize • click = edit text • Delete = delete",
    "ลากเพื่อย้าย • ลากจุดที่มุม/ขอบ = ย่อ-ขยาย • ดับเบิลคลิก = แก้ข้อความ • Delete = ลบ":
        "Drag to move • drag a corner/edge handle = resize • double-click = edit text • Delete = delete",
    "ย่อ-ขยายกล่อง: {} × {} มม. — ปล่อยเมาส์เพื่อใช้ขนาดนี้": "Resize box: {} × {} mm — release to apply",
    "ปรับขนาดกล่องข้อความ หน้า {}: {} × {} มม.": "Resized text box, page {}: {} × {} mm",
    "ปรับขนาดกล่องข้อความไม่สำเร็จ: {}": "Could not resize text box: {}",
    "แผงคุณสมบัติด้านขวา": "Properties panel (right)", "คุณสมบัติ": "Properties",
    "ยังไม่ได้เลือกอะไร": "Nothing selected", "[ว่าง] ไม่มีค่าให้ปรับตอนนี้": "[Idle] Nothing to adjust right now",
    "เลือกอยู่: {} หน้า {}": "Selected: {}, page {}", "[เลือกอยู่] Delete = ลบ • คลิกขวา = เมนู": "[Selected] Delete = delete • right-click = menu",
    "• คอมเมนต์ → คลิกบนหน้าเพื่อวางกล่องข้อความ แล้วปรับฟอนต์/ขนาด/เส้นกรอบ/พื้นหลังที่นี่\n• แก้ข้อความ → คลิกย่อหน้าแล้วปรับฟอนต์/ขนาดที่นี่\n• ช่องฟอร์ม → คลิกช่องแล้วพิมพ์ในช่องได้เลย ปรับฟอนต์/ขนาด/สีที่นี่\n• คลิกกล่องข้อความที่มีอยู่ → ปรับรูปแบบกล่องนั้นได้ทันที\n• รูป: Ctrl+V วางรูปที่คัดลอกไว้ / Ctrl+Shift+I แทรกรูปจากไฟล์ → ปรับตำแหน่ง/ขนาด/ความละเอียดที่นี่\n• พับแผงนี้เข้าขอบ: ปุ่ม 'พับเข้าขอบ ▸' ด้านบน หรือ Shift+F4 (กางคืน: กดแถบที่ขอบขวา)":
        "• Comment → click on the page to place a text box, then set font/size/border/background here\n• Edit → click a paragraph, then set font/size here\n• Form field → click it and type in place, set font/size/color here\n• Click an existing text box → restyle it right away\n• Images: Ctrl+V pastes a copied image / Ctrl+Shift+I inserts from a file → set position/size/resolution here\n• Collapse this panel: the 'Collapse ▸' button above or Shift+F4 (expand: click the tab on the right edge)",
    "กำลังแก้ข้อความ — คลิกที่อื่น / Ctrl+Enter = ตกลง • Esc = ยกเลิก": "Editing — click elsewhere / Ctrl+Enter = OK • Esc = cancel",
    # ---- v0.6.40: แทรก/วางรูป + แผงรูปภาพ
    "แทรกรูป…": "Insert image…", "วางรูป": "Paste image", "แทรกรูป": "Insert image",
    "แทรกรูปจากไฟล์ (PNG, JPG ฯลฯ) ลงหน้านี้ แล้วลาก/ปรับขนาดได้": "Insert an image file (PNG, JPG…) on this page, then drag/resize it",
    "วางรูปที่คัดลอกไว้ (จากโปรแกรมอื่น หรือไฟล์รูปที่กด Ctrl+C ใน File Explorer)": "Paste a copied image (from another app, or an image file copied in File Explorer)",
    "แทรกรูปจากไฟล์… (Ctrl+Shift+I)": "Insert image from file… (Ctrl+Shift+I)",
    "รูปภาพ": "Image", "รูปที่เลือก หน้า {}": "Selected image, page {}", "ตำแหน่ง/ขนาด เป็นมิลลิเมตร (วัดจากมุมซ้ายบนของหน้า)": "Position/size in mm (from the page's top-left corner)",
    "กว้าง ": "Width ", "สูง ": "Height ", " มม.": " mm", "คงสัดส่วนรูป": "Keep aspect ratio",
    "300 dpi — พิมพ์คมชัด": "300 dpi — sharp print", "200 dpi — พิมพ์ทั่วไป": "200 dpi — normal print",
    "150 dpi — ดูบนจอชัด ไฟล์เล็ก": "150 dpi — screen, small file", "96 dpi — ไฟล์เล็กสุด": "96 dpi — smallest file",
    "ลดความละเอียดเหลือเท่านี้": "Reduce to this resolution", "ไว้หน้าข้อความ": "In front of text", "ไว้หลังข้อความ": "Behind text",
    "แทนที่รูป…": "Replace image…", "แทรกรูปใหม่…": "New image…", "ลบรูป": "Delete image",
    "ความละเอียดตอนนี้ ≈ {} dpi ({}×{} พิกเซล)": "Current resolution ≈ {} dpi ({}×{} px)",
    "ความละเอียดตอนนี้: — (รูปนี้ประกอบจากหลายชิ้น)": "Current resolution: — (image made of several pieces)",
    "[เลือกอยู่] พิมพ์ตัวเลขแล้วกด Enter = ย้าย/ปรับขนาดทันที": "[Selected] Type a number and press Enter = move/resize now",
    "ลากรูป = ย้าย • ลากมุม = ย่อ-ขยาย (กด Shift = ไม่คงสัดส่วน) • ลูกศร = ขยับ 1 pt (Shift = 10 pt) • Ctrl+C / Ctrl+V = คัดลอก/วางรูป • Delete = ลบ":
        "Drag = move • drag a corner = resize (Shift = free ratio) • arrows = nudge 1 pt (Shift = 10 pt) • Ctrl+C / Ctrl+V = copy/paste • Delete = delete",
    "วางรูป หน้า {}: {}×{} มม.": "Pasted image, page {}: {}×{} mm", "แทรกรูป หน้า {}: {}×{} มม.": "Inserted image, page {}: {}×{} mm",
    "[วางแล้ว] ลากรูป = ย้าย • ลากมุม = ย่อ-ขยาย • ปรับตำแหน่ง/ขนาด/ความละเอียดได้ที่แผงขวา":
        "[Placed] Drag = move • drag a corner = resize • position/size/resolution in the right panel",
    "[วางไม่ได้] ไฟล์ที่คัดลอกไว้ไม่ใช่รูป (รองรับ PNG, JPG, BMP, GIF, TIFF)": "[Cannot paste] The copied file is not an image (PNG, JPG, BMP, GIF, TIFF)",
    "[วางไม่ได้] คลิปบอร์ดไม่มีรูป — คัดลอกรูปก่อน (ข้อความ: ใช้ 'เพิ่มข้อความ' แล้ววาง)":
        "[Cannot paste] No image on the clipboard — copy an image first (for text: use 'Add text' and paste)",
    "เปิดรูปไม่ได้ ({}): {}": "Could not open image ({}): {}",
    "[ไม่ได้ลด] รูปนี้ละเอียด ≈ {} dpi อยู่แล้ว — ลดได้อย่างเดียว เลือกค่าที่ต่ำกว่านี้": "[Not reduced] This image is already ≈ {} dpi — resolution can only be reduced; pick a lower value",
    "ปรับความละเอียดรูป หน้า {} เป็น {} dpi ({})": "Image resolution, page {} → {} dpi ({})",
    "ปรับความละเอียดรูป หน้า {} เป็น {} dpi ({} → {})": "Image resolution, page {} → {} dpi ({} → {})",
    "ปรับความละเอียดรูปไม่สำเร็จ หน้า {}: {}": "Could not change image resolution, page {}: {}",
    # ---- บังคับตรวจอัปเดตตอนเปิดโปรแกรม (v0.6.35)
    "[กำลังตรวจ]": "[Checking]", "[อัปเดต]": "[Update]", "[ติดตั้ง]": "[Installing]",
    "ตรวจสอบอัปเดตก่อนเปิดโปรแกรม…": "Checking for updates before starting…",
    "อัปเดตเป็นแบบบังคับ — ใช้เวลาไม่กี่วินาที": "Updates are required — this takes a few seconds",
    "มีเวอร์ชันใหม่ v{} — กำลังโหลด…": "New version v{} — downloading…",
    "ห้ามปิดหน้าต่างนี้ — เสร็จแล้วโปรแกรมจะติดตั้งและเปิดใหม่ให้เอง": "Do not close this window — PDFThai will install and restart by itself",
    "โหลด v{} เสร็จ — กำลังติดตั้งและเปิดใหม่…": "v{} downloaded — installing and restarting…",
    "ตรวจสอบอัปเดตไม่ได้ ({}) — เปิดใช้งานเวอร์ชันเดิม v{} ไปก่อน จะตรวจอีกครั้งตอนเปิดโปรแกรมครั้งถัดไป":
        "Could not check for updates ({}) — running the current v{} for now; will check again next start",
    "อัปเดตเป็น v{} ไม่สำเร็จ ({}) — เปิดใช้งานเวอร์ชันเดิมไปก่อน จะลองใหม่ตอนเปิดครั้งถัดไป":
        "Update to v{} failed ({}) — running the current version; will retry next start",
    "ยังติดตั้ง v{} ไม่ได้ เพราะไฟล์ของโปรแกรมถูกใช้อยู่ (ผู้ใช้อื่นหรือเครื่องอื่นเปิดจากโฟลเดอร์เดียวกัน) — เปิดใช้งาน v{} ไปก่อน จะลองใหม่ตอนเปิดครั้งถัดไป":
        "v{} could not be installed yet because the program files are in use (another user or PC has it open from the same folder) — running v{} for now; will retry next start",
    "หมดเวลา": "timed out",
    # ---- หน้าตาแบบ D (v0.6.34)
    "เครื่องมือทั้งหมด": "All tools", "ทั้งหมด": "All tools", "ค้นหาเครื่องมือ… (Ctrl+K)": "Search tools… (Ctrl+K)",
    "กด Alt เพื่อแสดงแถบเมนูแบบเดิม • Esc = ปิด": "Press Alt to show the classic menu bar • Esc = close",
    "แถบหน้า": "Page panel", "ซ่อน/แสดงแถบหน้า": "Show/hide the page panel", "ชื่อไฟล์": "File name",
    "เปิดไฟล์ PDF หรือลากไฟล์มาวางที่นี่": "Open a PDF or drop a file here",
    "แก้ไขแล้ว · ยังไม่บันทึก · {} หน้า": "Edited · not saved · {} pages", "{} หน้า": "{} pages",
    "{} · กำลังดู": "{} · viewing",
    "ย่อภาพหน้า": "Smaller page pictures", "ขยายภาพหน้า": "Larger page pictures",
    "ย่อภาพหน้า — เห็นหลายหน้าพร้อมกัน (Ctrl + หมุนล้อเมาส์ลง)": "Smaller — see more pages at once (Ctrl + mouse wheel down)",
    "ขยายภาพหน้า (Ctrl + หมุนล้อเมาส์ขึ้น)": "Larger (Ctrl + mouse wheel up)",
    "[ภาพหน้า] แสดงแถวละ {} หน้า": "[Page pictures] {} in each row",
    "[ภาพหน้าใหญ่สุดแล้ว]": "[Largest page pictures]", "[ภาพหน้าเล็กสุดแล้ว]": "[Smallest page pictures]",
    "[ภาพหน้า] แสดงแถวละ 1 หน้า": "[Page pictures] One in each row",
    "[ภาพหน้าใหญ่สุดแล้ว] ลากขอบขวาของแถบหน้าให้กว้างขึ้น ภาพจะใหญ่ขึ้นอีก": "[Largest page pictures] Drag the right edge of the Page panel to make them larger",
    "[ภาพหน้าเล็กสุดแล้ว] ลากขอบขวาของแถบหน้าให้กว้างขึ้น จะเรียงได้หลายหน้าขึ้นอีก": "[Smallest page pictures] Drag the right edge of the Page panel to fit more pages in a row",
    "หน้า {} · กำลังดู": "Page {} · viewing", "จัดหน้า": "Pages", "หมุน แทรก แยก รวม ลบหน้า": "Rotate, insert, extract, merge, delete pages",
    "วาด: ลูกศร เส้นตรง กรอบ วงรี ปากกา (กดลูกศรเล็กเพื่อเลือกแบบ/สี)":
        "Draw: arrow, line, rectangle, ellipse, pen (small arrow = choose shape/colour)",
    "ธีม": "Theme", "ธีมสว่าง": "Light theme", "ธีมมืด": "Dark theme", "ภาษาไทย": "ภาษาไทย (Thai)",
    "ต้องเปิดโปรแกรมใหม่เพื่อเปลี่ยนธีม — เปิดใหม่เลยไหม?\nRestart PDFThai now to change the theme?":
        "Restart PDFThai now to change the theme?",
    "ข้อความ": "Text", "ยังไม่ได้เลือกย่อหน้า": "No paragraph selected",
    "ข้อความจากภาพสแกน หน้า {}": "Scanned text, page {}", "ย่อหน้า หน้า {}": "Paragraph, page {}",
    "[รอเลือก] คลิกย่อหน้าที่จะแก้ข้อความ": "[Waiting] Click the paragraph you want to edit",
    "ลากคลุมพื้นที่ = เลือกทั้งกล่องพร้อมข้อความข้างใน แล้วย้าย ย่อ-ขยาย หรือลบ • คลิกเส้น กรอบ รูป หรือลายเซ็น = เลือกชิ้นนั้น • ลากขอบกรอบข้อความ = ย้าย • ลากลูกศรกึ่งกลางขอบ = ปรับขนาดกรอบ • Esc = ออกจากโหมดแก้ไข":
        "Drag across an area = select the whole box with the text in it, then move, resize or delete it • click a line, box, image or signature = select that piece • drag a text frame edge = move • drag the arrow in the middle of a side = resize the box • Esc = leave edit mode",
    "ลากขอบกรอบ = ย้ายข้อความ (ที่เดิมเป็นพื้นว่าง) • Ctrl+Enter = ตกลง • Esc = ยกเลิก • Ctrl+] / Ctrl+[ = ขยาย/ย่อตัวอักษร":
        "Drag the frame edge = move the text (old spot left blank) • Ctrl+Enter = OK • Esc = cancel • Ctrl+] / Ctrl+[ = bigger/smaller text",
    "ฟอนต์: —": "Font: —", "ปรับแต่งและส่งออก": "Optimize and export", "โปรแกรม": "App",
    # ---- OCR ไทยแม่นขึ้น + ป้าย [ตรวจ] (v0.6.33)
    "[ตรวจ]": "[Check]",
    "เติมวรรณยุกต์/สระที่ OCR อ่านหล่นให้ {} บรรทัด (เทียบพจนานุกรม)":
        "Restored Thai tone marks/vowels dropped by OCR in {} lines (dictionary check)",
    "ตรวจทานผลเสมอ — คำที่อ่านไม่ชัด {} จุด มีป้าย [ตรวจ] กำกับบนหน้า":
        "Always review the result — {} unclear words are labelled [Check] on the page",
    # ---- OCR อัตโนมัติในโหมดแก้ไข (v0.6.32)
    "[กำลังอ่าน] หน้า {} เป็นภาพสแกน — กำลังอ่านข้อความ (OCR อัตโนมัติ) รอสักครู่…":
        "[Reading] Page {} is a scan — reading its text (automatic OCR), please wait…",
    "OCR อัตโนมัติไม่สำเร็จ หน้า {}: {}": "Automatic OCR failed, page {}: {}",
    "หน้า {}: ไม่พบตัวอักษรในภาพสแกน": "Page {}: no text found in the scan",
    "OCR อัตโนมัติ หน้า {}: อ่านได้ {} บรรทัด — คลิกข้อความเพื่อแก้ได้เลย":
        "Automatic OCR, page {}: {} lines read — click the text to edit it",
    # ---- ลากภาพย่อเพื่อย้ายหน้า (v0.6.29)
    "วางเป็นหน้า {}": "Drop as page {}", "วาง {} หน้า เริ่มหน้า {}": "Drop {} pages from page {}",
    "ย้ายหน้า {} ไปเป็นหน้า {}": "Moved page(s) {} to position {}",
    # ---- ย้ายข้อความ / แก้ข้อความ OCR ให้เหมือนต้นฉบับ (v0.6.27)
    "คลิกในกรอบ = แก้ข้อความ • ลากขอบกรอบ = ย้าย • ลากลูกศร = ปรับขนาด": "Click inside = edit text • drag the frame edge = move • drag arrow = resize",
    "กำลังย้ายข้อความ — ปล่อยเมาส์เพื่อวาง (ที่เดิมจะว่าง)": "Moving text — release to drop (the old spot becomes blank)",
    "ย้ายข้อความ หน้า {}: \"{}\" ({}, {} มม.)": "Moved text, page {}: \"{}\" ({}, {} mm)",
    "ย้ายข้อความจากภาพสแกน หน้า {}: \"{}\" ({}, {} มม.)": "Moved scanned text, page {}: \"{}\" ({}, {} mm)",
    "ย้ายข้อความไม่สำเร็จ หน้า {}: {}": "Could not move text, page {}: {}",
    "หน้านี้ถูกหมุน — หมุนกลับเป็น 0° ก่อนย้ายข้อความ": "This page is rotated — rotate it back to 0° before moving text",
    "{} (เลียนแบบตัวพิมพ์ในภาพสแกน)": "{} (matching the scanned print)",
    # ---- ขนาดตัวอักษรในโหมดแก้ข้อความ (v0.6.24)
    "ขนาดตัวอักษร (ทั้งย่อหน้า) — Ctrl+] ขยาย, Ctrl+[ ย่อ": "Font size (whole paragraph) — Ctrl+] bigger, Ctrl+[ smaller",
    "ขนาด ": "Size ", "ขนาด — pt": "Size — pt", "ขนาด {} pt": "size {} pt", "ย่อเหลือ {} pt": "shrunk to {} pt",
    # ---- เครื่องมือชี้ / ลบคอมเมนต์ / ไอคอน / เปิดไฟล์ PDF (v0.6.22)
    "ชี้": "Pointer",
    "ชี้ — คลิกที่ไฮไลต์/ขีดฆ่า/ขีดเส้นใต้/คอมเมนต์/โน้ต เพื่อเลือก แล้วกด Delete = ลบ (กล่องข้อความลากย้ายได้, คลิกขวา = เมนู)":
        "Pointer — click a highlight/strikethrough/underline/comment/note to select it, then Delete = remove (text boxes can be dragged, right-click = menu)",
    "Delete = ลบ": "Delete = remove", "ลากเพื่อย้าย • Delete = ลบ": "Drag to move • Delete = remove",
    "ลากเพื่อย้าย • ดับเบิลคลิก = แก้ข้อความ • Delete = ลบ": "Drag to move • Double-click = edit text • Delete = remove",
    "เลือกแล้ว: {} — {}": "Selected: {} — {}", "ลบ{}นี้ (Delete)": "Remove this {} (Delete)",
    "เปลี่ยนสีไฮไลต์": "Change highlight color", "เปลี่ยนสีไฮไลต์เป็น{} หน้า {}": "Changed highlight to {}, page {}",
    "แก้ข้อความคอมเมนต์ (ดับเบิลคลิก)": "Edit comment text (double-click)",
    "แก้คอมเมนต์ — พิมพ์แล้วกด ตกลง (Ctrl+Enter)": "Edit comment — type, then press OK (Ctrl+Enter)",
    "แก้คอมเมนต์ หน้า {}: \"{}\"": "Edited comment, page {}: \"{}\"",
    "ข้อความว่าง: กล่องเดิมยังอยู่และเลือกไว้ให้แล้ว — กด Delete ถ้าจะลบ": "Empty text: the box is still there and is selected — press Delete to remove it",
    "ย้ายคอมเมนต์ ({}) หน้า {}": "Moved comment ({}), page {}", "ย้ายคอมเมนต์ไม่สำเร็จ: {}": "Could not move comment: {}",
    "ตั้งเป็นโปรแกรมเปิดไฟล์ PDF…": "Set as default PDF app…",
    "ให้ไฟล์ PDF ในเครื่องแสดงไอคอน PDFThai และดับเบิลคลิกแล้วเปิดด้วย PDFThai":
        "Show the PDFThai icon on PDF files and open them with PDFThai on double-click",
    "ใช้ได้เฉพาะ PDFThai.exe บน Windows": "Only available in PDFThai.exe on Windows",
    "ลงทะเบียนโปรแกรมเปิด PDF ไม่สำเร็จ: {}": "Could not register as PDF app: {}",
    "ลงทะเบียนไม่สำเร็จ (เครื่ององค์กรอาจล็อกไว้):\n{}": "Registration failed (company PC may be locked down):\n{}",
    "ลงทะเบียน PDFThai เป็นตัวเลือกเปิดไฟล์ PDF แล้ว (คลิกขวาไฟล์ → Open with → PDFThai)":
        "PDFThai registered as a PDF app (right-click a file → Open with → PDFThai)",
    "PDFThai เป็นโปรแกรมเปิดไฟล์ PDF อยู่แล้ว": "PDFThai is already the default PDF app",
    "ย้ายโฟลเดอร์โปรแกรมแล้ว — อัปเดตการเปิดไฟล์ PDF ให้ชี้ที่ใหม่": "Program folder moved — PDF file association updated",
    "Windows ไม่ให้โปรแกรมตั้งตัวเองเป็นโปรแกรมหลัก — ต้องกดเลือกเองครั้งเดียว:\n\n1. หน้า Settings จะเปิดขึ้นมา\n2. ที่ .pdf กดแล้วเลือก PDFThai\n\nเสร็จแล้วไฟล์ PDF ทุกไฟล์จะเป็นไอคอน PDFThai และดับเบิลคลิกจะเปิดเป็นแท็บในโปรแกรมนี้\n(ถ้าองค์กรล็อกโปรแกรมเปิด PDF ไว้ จะเปลี่ยนไม่ได้ — ใช้ คลิกขวา → Open with → PDFThai แทน)": "Windows does not let programs make themselves the default — you choose it once:\n\n"
        "1. The Settings page will open\n2. Click .pdf and choose PDFThai\n\n"
        "Afterwards every PDF file shows the PDFThai icon and double-click opens it as a tab here\n"
        "(If your company locks the PDF app, this cannot be changed — use right-click → Open with → PDFThai instead)",
    "Esc = ปิด • Alt = แถบเมนูแบบเดิม": "Esc = close • Alt = classic menu bar", "คอมเมนต์และวาด": "Comment and draw",
    "สแกนและส่งออก": "Scan and export", "ลงนามและปกป้อง": "Sign and protect", "แสดง": "Show", "ภาษา": "Language", "ไม่พบเครื่องมือที่ค้นหา": "No matching tool",
    # ---- ไฟล์ล่าสุด / กู้คืน / ล้างข้อมูลแฝง (v0.6.71)
    "เปิดอยู่": "Open now", "เปิดล่าสุด": "Recently opened", "ไฟล์ที่เปิดอยู่ และไฟล์ที่เปิดล่าสุด  (Ctrl+Shift+O)": "Open files and recently opened files  (Ctrl+Shift+O)",
    "เปิดไฟล์…": "Open file…", "หรือลากไฟล์ PDF มาวางตรงไหนก็ได้": "or drop a PDF anywhere here", "รวม PDF หลายไฟล์ต่อท้ายเอกสารนี้ (ยังไม่เปิดไฟล์ = รวมเป็นไฟล์ใหม่)": "Add PDF files to the end of this document (no file open = combine into a new file)",
    "เลือกไฟล์ที่จะรวมเป็นไฟล์เดียว (PDF หรือรูปภาพ)": "Choose files to combine into one (PDF or images)", "[ไม่ได้รวม {} ไฟล์] เปิดไม่ได้หรือรหัสผ่านไม่ถูกต้อง:": "[{} files not included] Could not be opened, or wrong password:",
    "ข้ามไฟล์ {}: รหัสผ่านไม่ถูกต้อง": "Skipped {}: wrong password", "รวม {} ไฟล์ ได้ {} หน้า": "Combined {} files into {} pages", "รวม {} ไฟล์ ได้ {} หน้า — กด 'บันทึก' เพื่อตั้งชื่อไฟล์": "Combined {} files into {} pages — press 'Save' to name the file",
    "[ใหม่] รวม {} ไฟล์ เรียงตามชื่อไฟล์ — ยังไม่ได้บันทึก (ลากหน้าในแถบซ้ายเพื่อสลับลำดับ)": "[New] Combined {} files in file-name order — not saved yet (drag pages in the left panel to reorder)",
    "ไฟล์ล่าสุด": "Recent files", "ไฟล์ล่าสุด…": "Recent files…", "เลือกจากไฟล์ที่เพิ่งเปิด": "Choose from files you opened recently", "ล้างรายการ": "Clear list",
    "ลบแค่รายชื่อ ไม่ได้ลบไฟล์": "Clears the names only; no file is deleted", "เปิดไฟล์อื่น…": "Open another file…", "เอาออกจากรายการ": "Remove from list", "เก็บไว้": "Keep",
    "ยังไม่มีไฟล์ที่เคยเปิด": "No files opened yet", "วันนี้ {}": "Today {}", "เมื่อวาน {}": "Yesterday {}",
    "ไฟล์ถูกย้าย ลบ เปลี่ยนชื่อ หรือไดรฟ์ยังไม่ได้ต่อ": "It was moved, deleted or renamed, or the drive is not connected",
    "กู้คืนงานที่ยังไม่บันทึก": "Recover unsaved work", "[พบงานค้าง {} ไฟล์] ครั้งก่อนโปรแกรมปิดไปโดยยังไม่ได้บันทึก": "[{} unsaved files found] The program closed last time before they were saved",
    "สำรองล่าสุด {}": "Last backup: {}", "กู้คืนแล้วไฟล์จะเปิดเป็นแท็บให้ตรวจก่อน ยังไม่ทับไฟล์เดิมจนกว่าจะกดบันทึก": "Recovered files open as tabs so you can check them. The original is not changed until you save",
    "ลบที่เลือกทิ้ง": "Delete selected", "ไว้ทีหลัง": "Ask me later", "กู้คืนที่เลือก": "Recover selected", "ลบงานค้าง {} ไฟล์ทิ้ง? กู้คืนอีกไม่ได้": "Delete {} unsaved files? They cannot be recovered again",
    "กู้คืนไม่สำเร็จ: {}": "Could not recover: {}", "กู้คืนแล้ว: {}": "Recovered: {}", "กู้คืนงานค้าง {}": "Recovered {}", "[กู้คืนแล้ว ยังไม่บันทึก] {} — ตรวจดูแล้วกดบันทึก": "[Recovered, not saved] {} — check it, then save",
    "ข้อความที่กำลังพิมพ์ค้างอยู่ตอนโปรแกรมปิด ยังไม่ได้ลงในหน้า": "Text you were typing when the program closed (not on the page yet)", "คัดลอกข้อความ": "Copy text",
    "สำรองงานอัตโนมัติไม่สำเร็จ: {}": "Automatic backup failed: {}", "[เตือน] สำรองงานอัตโนมัติไม่ได้ — กดบันทึกบ่อยๆ ไว้ก่อน": "[Warning] Automatic backup is not working — save often",
    "ล้างข้อมูลแฝงก่อนส่ง…": "Remove hidden info…", "ล้างข้อมูลแฝงก่อนส่ง": "Remove hidden information", "หาและลบชื่อผู้สร้าง คอมเมนต์ ไฟล์แนบ ฯลฯ แล้วบันทึกเป็นไฟล์ใหม่": "Find and remove author names, comments, attachments etc., saved as a new file",
    "[พบ {} หมวด] ข้อมูลที่ผู้รับอาจเห็นได้ แม้ไม่ปรากฏบนหน้ากระดาษ": "[{} kinds found] Information the recipient could see even though it is not on the page", "[ไม่พบข้อมูลแฝง] ส่งไฟล์นี้ได้เลย": "[No hidden information found] This file is ready to send",
    "ข้อมูลผู้สร้างไฟล์": "Author and file details", "ชื่อคน/บริษัท โปรแกรมที่ใช้ วันที่สร้างและแก้ไข": "Names, company, program used, dates created and changed",
    "คอมเมนต์และชื่อผู้เขียน": "Comments and author names", "กล่องข้อความ/ไฮไลต์/ตรายางยังเห็นเหมือนเดิมแต่แก้ไม่ได้แล้ว ส่วนโน้ตและข้อความที่ซ่อนอยู่ในคอมเมนต์ถูกลบ": "Text boxes, highlights and stamps still look the same but can no longer be edited; notes and hidden comment text are removed",
    "ไฟล์แนบ": "Attached files", "ไฟล์อื่นที่ฝังมากับ PDF": "Other files embedded in this PDF", "สคริปต์และคำสั่งอัตโนมัติ": "Scripts and automatic actions", "โค้ดที่ทำงานเองเมื่อเปิดไฟล์": "Code that runs by itself when the file is opened",
    "ลิงก์ไปไฟล์ในเครื่อง": "Links to files on your computer", "บอกชื่อโฟลเดอร์/เซิร์ฟเวอร์ของบริษัท (ลิงก์เว็บไซต์ไม่ถูกลบ)": "They reveal company folder/server names (web links are kept)",
    "ข้อมูลในรูปถ่าย": "Photo details", "วันที่ถ่าย รุ่นกล้อง พิกัด GPS (ภาพไม่เปลี่ยน)": "Date taken, camera, GPS position (the picture does not change)",
    "หน้าที่ซ่อนอยู่ในไฟล์": "Hidden pages in the file", "หน้าที่ถูกลบหรือไม่ได้เลือกตอนแยกไฟล์ แต่เนื้อหายังอยู่ในไฟล์": "Pages that were deleted or not chosen when splitting, but whose content is still in the file",
    "ข้อมูลที่โปรแกรมอื่นฝังไว้": "Data left by other programs", "ข้อมูลภายในของโปรแกรมที่ใช้ทำไฟล์ และภาพย่อเก่า": "Private data of the program that made the file, and old thumbnails",
    "ข้อความ OCR ที่มองไม่เห็น": "Invisible OCR text", "ลบแล้วไฟล์สแกนจะค้นหา/คัดลอกข้อความไม่ได้": "If removed, a scanned file can no longer be searched or copied",
    "ช่องฟอร์มที่ยังแก้ได้": "Editable form fields", "ฝังค่าที่กรอกลงหน้า ผู้รับแก้ไม่ได้": "Puts the filled-in values on the page so the recipient cannot change them",
    "ชื่อเรื่อง": "Title", "ผู้สร้าง": "Author", "หัวข้อ": "Subject", "คำค้น": "Keywords", "สร้างด้วยโปรแกรม": "Made with", "แปลงด้วยโปรแกรม": "Converted with", "วันที่สร้าง": "Created", "วันที่แก้ไข": "Changed",
    "และอีก {} รายการ": "and {} more", "ตรวจแล้วไม่พบ": "Checked, not found", "บันทึกเป็นไฟล์ใหม่ ไฟล์เดิมไม่ถูกแก้": "Saved as a new file; the original is not changed", "ล้างและบันทึกเป็น…": "Remove and save as…",
    "[เตือน] หน้า {} มีข้อความใต้กรอบทึบ ยังคัดลอกได้": "[Warning] Page {} has text under a solid box that can still be copied", "เครื่องมือนี้ไม่ลบให้ — ใช้ 'ปิดทับข้อมูล' ครอบตรงนั้นก่อน แล้วค่อยล้าง": "This tool does not remove it — cover it with 'Redact' first, then run this again",
    "[เตือน] มีข้อความใต้กรอบทึบอีก {} หน้า": "[Warning] {} more pages have text under a solid box", "[เตือน] มีเลเยอร์ที่ปิดไว้ ผู้รับเปิดดูได้": "[Warning] Hidden layers that the recipient can turn on", "เครื่องมือนี้ไม่ลบเลเยอร์": "This tool does not remove layers",
    "[เตือน] ไฟล์นี้มีลายเซ็นดิจิทัล — ล้างแล้วลายเซ็นจะใช้ไม่ได้": "[Warning] This file is digitally signed — the signature will no longer be valid", "[เตือน] ยังเหลือ": "[Warning] Still there", "[เตือน] ข้อความใต้กรอบทึบยังอยู่ ผู้รับคัดลอกได้": "[Warning] Text under solid boxes is still there and can be copied",
    "[ล้างแล้ว แต่ยังมีเรื่องต้องดู]": "[Removed, but please check]", "[ล้างแล้ว ตรวจซ้ำแล้วไม่พบ]": "[Removed and checked again: nothing left]", "ลบแล้ว": "Removed", "[ล้างแล้ว] {}": "[Removed] {}", "เปิดโฟลเดอร์": "Open folder",
    "บันทึกไฟล์ที่ล้างแล้ว": "Save the cleaned file", "ไฟล์นี้เปิดอยู่ในโปรแกรม — ตั้งชื่อใหม่ เพื่อไม่ให้ทับต้นฉบับ": "This file is open in the program — choose another name so the original is not overwritten",
    "ตรวจข้อมูลแฝงไม่สำเร็จ — ดูรายละเอียดในบันทึกการทำงาน": "Could not check for hidden information — see the activity log", "ล้างข้อมูลแฝงไม่สำเร็จ:\n{}": "Could not remove hidden information:\n{}",
    # ---- ค้นหาทุกไฟล์ / แทนที่
    "ค้นหา/แทนที่": "Find/replace", "ค้นหาในทุกไฟล์ที่เปิดอยู่ และแทนที่คำในไฟล์นี้หลายแห่งในครั้งเดียว": "Search every open file, and replace a word in many places of this file at once",
    "ค้นทุกไฟล์ที่เปิด: Ctrl+Shift+F": "Search every open file: Ctrl+Shift+F", "จุดที่พบถัดไป": "Next match", "จุดที่พบก่อนหน้า": "Previous match", "ค้นหาในทุกไฟล์ที่เปิด": "Search every open file", "ตรงตัวพิมพ์เล็ก-ใหญ่": "Match case", "ทั้งคำ": "Whole word",
    "แทนที่ด้วย": "Replace with", "แทนที่คำนี้…": "Replace this word…", "แทนที่ {} แห่ง": "Replace {}", "ลบ {} แห่ง": "Delete {}", "ไม่ติ๊กเลย": "Untick all", "ติ๊กทั้งหมด": "Tick all", "กำลังตรวจ…": "Checking…",
    "พิมพ์คำหรือตัวเลข แล้วกด Enter": "Type a word or number, then press Enter", "[กำลังค้น] {}/{} ไฟล์": "[Searching] {}/{} files", "[กำลังค้น]": "[Searching]", "[เสร็จ] พบใน {} จาก {} ไฟล์": "[Done] Found in {} of {} files",
    "[พบ {} แห่ง]": "[{} found]", "[พบ {} แห่ง + บางส่วน {}]": "[{} found + {} partial]", "[พบแค่บางส่วน {} แห่ง]": "[{} partial only]", "[ไม่พบ]": "[Not found]",
    "[ค้นไม่ได้ ต้องทำ OCR ก่อน]": "[Cannot search, run OCR first]", "[ไม่พบ แต่บางหน้ายังไม่ได้ OCR]": "[Not found, but some pages need OCR]", "[ไม่พบ แต่มีรูปที่ยังไม่ได้อ่าน]": "[Not found, but there are unread pictures]",
    "ไฟล์ที่ดูอยู่": "this file", "[เป็นส่วนของคำอื่น]": "[Part of a longer word]", "[เขียนต่างกัน]": "[Written differently]", "[เป็นคำใหม่อยู่แล้ว]": "[Already the new word]", "[แทนที่ไม่ได้: {}]": "[Cannot replace: {}]",
    "แสดง {} จาก {} แห่ง": "Showing {} of {}", "หน้า {} มีภาพที่ยังไม่ได้อ่าน — กด OCR (Ctrl+R) แล้วจะค้นให้ใหม่": "Page {} has pictures that were not read — run OCR (Ctrl+R) and the search is repeated",
    "[พบ {} แห่ง] '{}' หน้า {} — Enter = จุดถัดไป": "[{} found] '{}' page {} — Enter = next", "[พบ {} แห่ง + บางส่วน {}] '{}' หน้า {} — Enter = จุดถัดไป": "[{} found + {} partial] '{}' page {} — Enter = next",
    "[พบแค่บางส่วน {} แห่ง] '{}' หน้า {} — Enter = จุดถัดไป • เจอแค่ในเลข/คำที่ยาวกว่า": "[{} partial only] '{}' page {} — Enter = next • only inside longer numbers/words",
    "ต้อง OCR ก่อน": "Needs OCR", "ไม่พบ '{}'": "Not found: '{}'", "ไม่พบ '{}' — หน้า {} เป็นภาพ ให้ทำ OCR ก่อน": "Not found: '{}' — page {} is a picture, run OCR first",
    "เป็นช่องตัวเลือกของฟอร์ม": "a choice field of the form", "ช่องฟอร์มนี้ล็อกไว้": "this form field is locked", "เป็นกล่องข้อความจากโปรแกรมอื่น": "a text box from another program", "ข้อความในกล่องกับที่แสดงไม่ตรงกัน": "the box shows other text than it stores",
    "หน้านี้ถูกหมุน": "this page is rotated", "ข้อความเอียง หรือกระจายอยู่หลายช่อง": "slanted text, or spread over several cells", "คำนี้ขึ้นบรรทัดใหม่กลางคำ": "a line break in the middle of the word",
    "แก้ตรงนี้ไม่ได้": "cannot be edited here", "คำใหม่ยาวเกินที่ว่าง": "the new word is too long for the space", "ลองวางแล้วข้อความในหน้าไม่ครบ": "a trial run lost other text on the page", "คำใหม่ยาวเกินช่อง": "the new word is too long for the field",
    "เกินจำนวนตัวอักษรของช่อง ({})": "more characters than the field allows ({})", "กล่องจะว่างเปล่า — ลบกล่องเอง": "the box would be empty — delete the box yourself",
    "[ผิดพลาด] ค้นหาไม่สำเร็จ": "[Error] Search failed", "[ไฟล์เพิ่งเปลี่ยน] กำลังค้นใหม่ — ตรวจรายการแล้วกดอีกครั้ง": "[File just changed] Searching again — check the list, then press again", "[รอก่อน] กำลังอ่าน OCR อยู่ — เสร็จแล้วกดอีกครั้ง": "[Wait] OCR is running — press again when it is done",
    "กำลังแทนที่": "Replacing", "{} แห่ง ใน {}": "{} places in {}", "กำลังแทนที่ — รอให้เสร็จก่อน แล้วค่อยปิดโปรแกรม": "Replacing — wait until it is done before closing", "[ยกเลิกแล้ว] ไฟล์ไม่ถูกแก้": "[Cancelled] The file was not changed",
    "[แทนที่ไม่สำเร็จ] ไฟล์กลับเป็นเหมือนเดิม": "[Replace failed] The file is back as it was", "แทนที่ไม่สำเร็จ: {}": "Replace failed: {}", "แทนที่ '{}' → '{}' {} แห่ง หน้า {}": "Replaced '{}' → '{}' in {} places, page {}", "ลบคำ '{}' {} แห่ง หน้า {}": "Deleted '{}' in {} places, page {}",
    "[แทนที่แล้ว {} แห่ง]": "[Replaced {}]", "[ไม่ได้แทนที่]": "[Nothing replaced]", "[ข้าม {} แห่ง] เหตุผลอยู่ในรายการ": "[Skipped {}] reasons are in the list", "[ย่อตัวอักษร] บางแห่งเหลือ {} ให้พอดีที่": "[Text made smaller] down to {} in places, to fit",
    "[ฟอนต์แทน] เครื่องนี้ไม่มีฟอนต์เดิม ตรวจหน้าตาด้วย": "[Other font] the original font is not on this computer, please check the look", "Ctrl+Z = เลิกทำทั้งหมด": "Ctrl+Z = undo all", "ข้าม หน้า {} '{}': {}": "Skipped page {} '{}': {}",
    # ---- เปรียบเทียบไฟล์
    "เปรียบเทียบไฟล์…": "Compare files…", "เปรียบเทียบไฟล์": "Compare files", "เปรียบเทียบ": "Compare",
    "เทียบ 2 ไฟล์วางคู่กัน บอกคำ/ตัวเลข/ภาพที่ต่างกันทุกจุด": "Compare 2 files side by side: every changed word, number and picture",
    "ไฟล์เดิม": "Old file", "ไฟล์ใหม่": "New file", "⇄ สลับ": "⇄ Swap", "สลับไฟล์เดิมกับไฟล์ใหม่": "Swap the old and new file",
    "เลือกไฟล์จากเครื่อง…": "Choose a file…", "— เลือกไฟล์ —": "— choose a file —", "เลือกไฟล์ PDF": "Choose a PDF file",
    "ไฟล์เดิม: เลือกด้านบน หรือลากไฟล์ PDF มาวางที่นี่": "Old file: choose above, or drop a PDF here",
    "ไฟล์ใหม่: เลือกด้านบน หรือลากไฟล์ PDF มาวางที่นี่": "New file: choose above, or drop a PDF here",
    "เลือก 2 ไฟล์ แล้วกด 'เปรียบเทียบ'": "Choose 2 files, then press 'Compare'", "กำลังเปรียบเทียบ…": "Comparing…",
    "แก้": "Changed", "เพิ่ม": "Added", "ถูกลบ": "Removed", "ย้ายที่": "Moved", "ภาพ": "Picture", "เพิ่มหน้า": "Page added", "หน้าถูกลบ": "Page removed", "ย้ายหน้า": "Page moved",
    "ไม่มีหน้านี้ในไฟล์นี้": "This page is not in this file", "ไม่มีหน้านี้": "page not in this file", "ไม่มีตรงนี้": "not here",
    "◀ ก่อนหน้า": "◀ Previous", "ถัดไป ▶": "Next ▶", "จุดก่อนหน้า": "Previous difference", "จุดถัดไป": "Next difference",
    "คัดลอกรายการ": "Copy list", "บันทึกรายงาน PDF…": "Save PDF report…", "บันทึกรายงาน PDF": "Save PDF report", "ต่อจาก": "after", "พอดี": "Fit",
    "ซ่อนคำที่ OCR อาจอ่านตก": "Hide words OCR may have missed", "ซ่อนคำที่ OCR อาจอ่านตก ({})": "Hide words OCR may have missed ({})", "ซ่อนอยู่ {}": "{} hidden",
    "ต่างกัน {} จุด": "{} differences", "[ไม่พบจุดต่าง] ข้อความตรงกัน {} คำ": "[No differences] {} words match",
    "[เทียบข้อความไม่ได้] ทั้งสองไฟล์ไม่มีข้อความ เทียบได้เฉพาะภาพ และไม่พบจุดต่าง": "[Text not compared] Neither file has text; only the pictures were compared and no difference was found",
    "[เลือกไฟล์ซ้ำ] ไฟล์เดิมกับไฟล์ใหม่เป็นไฟล์เดียวกัน": "[Same file] The old and new file are the same file",
    "[ยกเลิกแล้ว] ยังไม่มีผลเปรียบเทียบ": "[Cancelled] No result yet", "[ผิดพลาด] เปรียบเทียบไม่สำเร็จ": "[Error] Could not compare",
    "[ครบแล้ว] วนกลับไปจุดแรก": "[End] Back to the first difference", "[จุดแรกแล้ว] วนไปจุดสุดท้าย": "[Start] Went to the last difference",
    "[คัดลอกแล้ว] {} จุด — วางในอีเมลหรือแชทได้เลย": "[Copied] {} differences — paste into an email or chat",
    "[บันทึกแล้ว] {}": "[Saved] {}", "[บันทึกไม่สำเร็จ] {}": "[Not saved] {}", "แท็บนี้ถูกปิดไปแล้ว": "This tab has been closed", "เปิดไฟล์ไม่ได้": "Cannot open the file",
    "อ่านข้อความไฟล์เดิม หน้า {}": "Reading old file, page {}", "อ่านข้อความไฟล์ใหม่ หน้า {}": "Reading new file, page {}", "กำลังจับคู่ข้อความ": "Matching text",
    "เทียบภาพและเส้น หน้า {}": "Comparing pictures and lines, page {}", "อ่าน OCR ไฟล์เดิม หน้า {} ({})": "OCR old file, page {} ({})", "อ่าน OCR ไฟล์ใหม่ หน้า {} ({})": "OCR new file, page {} ({})",
    "หน้าเดิม {} → หน้าใหม่ {}": "old page {} → new page {}", "หน้าเดิม {} / หน้าใหม่ {}": "old page {} / new page {}",
    "หน้า {} ของไฟล์ใหม่": "page {} of the new file", "หน้า {} ของไฟล์เดิม": "page {} of the old file",
    "ภาพ/เส้น/ตรายาง ต่างกัน": "Picture, line or stamp is different", "มีภาพ/เส้น/ตรายาง เพิ่มในไฟล์ใหม่": "Picture, line or stamp added in the new file",
    "ภาพ/เส้น/ตรายาง หายไปจากไฟล์ใหม่": "Picture, line or stamp missing from the new file", "หน้านี้ถูกย้ายที่": "This page was moved",
    "[OCR] ไฟล์เดิม หน้า {} เป็นภาพสแกน ตัวอ่านอาจผิด — ดูภาพประกอบด้วย": "[OCR] Old file, page {} is a scan and may be misread — check the image too",
    "[OCR] ไฟล์ใหม่ หน้า {} เป็นภาพสแกน ตัวอ่านอาจผิด — ดูภาพประกอบด้วย": "[OCR] New file, page {} is a scan and may be misread — check the image too",
    "[อ่านไม่ได้] ไฟล์เดิม หน้า {} เป็นภาพที่ไม่มีข้อความให้เทียบ": "[Not readable] Old file, page {} is a picture with no text to compare",
    "[อ่านไม่ได้] ไฟล์ใหม่ หน้า {} เป็นภาพที่ไม่มีข้อความให้เทียบ": "[Not readable] New file, page {} is a picture with no text to compare",
    "[ไม่ได้เทียบภาพ] หน้า {}: เทียบเฉพาะข้อความ (เป็นภาพสแกน หรือขนาดกระดาษต่างกัน)": "[Pictures not compared] Page {}: text only (scanned page or different paper size)",
    "ผลเปรียบเทียบไฟล์": "File comparison", "OCR ไม่พบคำนี้ในภาพสแกน อาจยังอยู่ — ดูภาพ": "OCR did not find this in the scan; it may still be there — check the image",
    # ---- ตรวจทั้งระบบ v0.6.76: ผลของคำสั่งที่ไม่สำเร็จ / ไฟล์เสีย / รหัสผ่าน
    "[ยังไม่ได้เปิดไฟล์] เปิดไฟล์ก่อน แล้วค่อยค้นหา": "[No file open] Open a file first, then search",
    "{}ไม่สำเร็จ: {}": "{} failed: {}", "{}ไม่สำเร็จ — ไฟล์กลับเป็นเหมือนเดิม": "{} failed — the file is back as it was",
    "แปลงเป็นข้อความไม่สำเร็จ — ไฟล์กลับเป็นเหมือนเดิม": "Could not convert to text — the file is back as it was",
    "[ผิดพลาด] คำสั่งทำงานไม่สำเร็จ — ไฟล์กลับเป็นเหมือนเดิม: {}": "[Error] The command failed — the file is back as it was: {}",
    "ใส่หัว-ท้ายกระดาษ": "Add header/footer", "ลดขนาด": "Reduce file size", "หมุนหน้า": "Rotate pages", "เรียงหน้า": "Reorder pages", "วางหน้า": "Paste pages",
    "แก้คอมเมนต์": "Edit comment", "เพิ่มคอมเมนต์": "Add comment", "ลงกล่องข้อความ": "Save the text box", "กรอกช่อง": "Fill the field",
    "ได้ {} หน้า แต่ควรได้ {} หน้า": "got {} pages but expected {}",
    "ข้อความที่พิมพ์คัดลอกไว้ให้แล้ว วางใหม่ได้ด้วย Ctrl+V": "The text you typed was copied for you — paste it again with Ctrl+V",
    "บันทึกไม่สำเร็จ (ไฟล์อาจเปิดอยู่ในโปรแกรมอื่น):": "Could not save (the file may be open in another program):",
    "เปิดไฟล์ไม่ได้: {}": "Could not open the file: {}", "ไฟล์เสียเกินกว่าจะกู้": "the file is too damaged to recover", "ไฟล์นี้ไม่ใช่ PDF": "this file is not a PDF",
    "ไฟล์ว่าง ไม่มีข้อมูล — ดาวน์โหลดหรือคัดลอกไม่สำเร็จ": "the file is empty — the download or copy did not finish",
    "ไฟล์นี้เป็นหน้าเว็บ ไม่ใช่ PDF — มักเกิดจากดาวน์โหลดตอนยังไม่ได้เข้าสู่ระบบ ให้ดาวน์โหลดใหม่": "this file is a web page, not a PDF — usually downloaded while not signed in; download it again",
    "ไฟล์นี้เป็นรูปภาพ ไม่ใช่ PDF — แปลงเป็น PDF ให้แล้ว": "This file is a picture, not a PDF — converted to PDF",
    "ไฟล์นี้เป็นรูปภาพ ไม่ใช่ PDF — แปลงเป็น PDF ให้แล้ว ยังไม่ได้บันทึก": "This file is a picture, not a PDF — converted to PDF, not saved yet",
    "กู้ได้ {} จาก {} หน้า": "recovered {} of {} pages", "[ไฟล์เสีย] กู้ได้ {} จาก {} หน้า": "[Damaged file] Recovered {} of {} pages",
    "[ไฟล์เสีย] กู้ได้ {} จาก {} หน้า — ยังไม่ได้บันทึก": "[Damaged file] Recovered {} of {} pages — not saved yet",
    "[ไฟล์เสียหนัก] กู้ได้ {} หน้า แต่ไม่รู้ว่าเดิมมีกี่หน้า": "[Badly damaged file] Recovered {} pages, but the original number of pages is unknown",
    "[ไฟล์เสียหนัก] กู้ได้ {} หน้า ไม่รู้ว่าเดิมมีกี่หน้า — ยังไม่ได้บันทึก": "[Badly damaged file] Recovered {} pages, original count unknown — not saved yet", "กู้ได้ {} หน้า ไม่รู้ว่าเดิมมีกี่หน้า": "recovered {} pages, original count unknown",
    "หน้าที่กู้ได้ก็อาจมีรูปหรือข้อความหายไป — เทียบกับต้นฉบับก่อนใช้": "The recovered pages may also have lost pictures or text — compare with the original before use",
    "มักเกิดจากดาวน์โหลดหรือคัดลอกไม่ครบ: ขอไฟล์ใหม่จากต้นทาง\nไฟล์เดิมในเครื่องยังไม่ถูกแก้": "Usually an unfinished download or copy: ask for the file again.\nThe file on your computer was not changed.",
    "[เตือน] ไฟล์นี้ถูกซ่อม บางหน้าอาจมีรูปหรือข้อความหายไป ตรวจก่อนใช้ — ยังไม่ได้บันทึก": "[Warning] This file was repaired; some pages may have lost pictures or text, check before use — not saved yet",
    "[หน้าไม่ครบ] ไฟล์เสีย หน้าที่เหลือกู้ไม่ได้ ตรวจกับต้นฉบับ:": "[Pages missing] Damaged files, the other pages cannot be recovered; check against the originals:",
    "[ไม่ได้เพิ่มหน้า] เปิดไฟล์ที่เลือกไม่ได้": "[No pages added] The chosen files could not be opened",
    "[ไม่ได้ใส่ {} รูป] เปิดไม่ได้หรือเปิดได้ไม่ครบ:": "[{} pictures not added] They could not be opened, or only in part:",
    "[เตือน] เปิดไม่ได้ {} รูป": "[Warning] {} pictures could not be opened",
    "[เปิดไม่ได้] รองรับเฉพาะไฟล์ PDF และรูปภาพ": "[Cannot open] Only PDF files and pictures are supported",
    "[รหัสผ่านไม่ถูกต้อง] ลองอีกครั้ง": "[Wrong password] Try again", "ยังไม่ได้เปิด {} — ไม่ได้ใส่รหัสผ่านที่ถูกต้อง": "{} was not opened — no correct password was given",
    "[ยังไม่ได้กู้คืน] {} — สำเนายังอยู่ จะถามใหม่ครั้งหน้า": "[Not recovered] {} — the copy is kept, you will be asked again next time",
    "แยกหน้า {} ไปที่ {} — ไฟล์ใหม่ไม่มีรหัสผ่าน": "Extracted pages {} to {} — the new file has no password",
    "[ทำไม่ได้] รายการคอมเมนต์เปลี่ยนไปแล้ว — โหลดรายการใหม่ให้แล้ว เลือกอีกครั้ง": "[Not done] The comment list had changed — it was reloaded, please select again",
    "[ยังไม่มีคำค้น] พิมพ์คำในช่องค้นหาแล้วกด Enter": "[Nothing to search for] Type a word in the search box and press Enter",
    "[ใช้ไม่ได้] ช่อง '{}' ไม่มีตัวเลือกให้เลือก": "[Not available] Field '{}' has no choices",
    "[ใช้ไม่ได้] '{}' เป็นปุ่มสั่งงานในฟอร์ม โปรแกรมนี้ไม่รันคำสั่งในไฟล์": "[Not available] '{}' is an action button of the form; this program does not run commands inside files",
    "[ควรตรวจ] อ่านได้ {} หน้า บางหน้าล้มเหลว": "[Please check] Read {} pages, some pages failed",
    "[หน้าแรก] ไม่มีหน้าก่อนหน้านี้แล้ว": "[First page] There is no earlier page", "[หน้าสุดท้าย] ไม่มีหน้าถัดไปแล้ว": "[Last page] There is no next page",
    "[ไม่ได้ลด] ไฟล์นี้เล็กอยู่แล้ว ({} KB) — ไฟล์ไม่ถูกแก้": "[Not reduced] This file is already small ({} KB) — nothing was changed",
    "[เส้นที่ใช้วาด] สี{} หนา {} pt — ใช้กับชิ้นต่อไป": "[Pen] {}, {} pt — used for the next item", "ล้างข้อมูลแฝงแล้ว: {} ({})": "Hidden information removed: {} ({})",
    "ปิด": "Close", "หาคำสั่งวาดรูปนี้ในหน้าไม่พบ": "the command that draws this picture was not found on the page",
    "ไม่พบคอมเมนต์": "comment not found", "ไม่พบช่องฟอร์ม": "form field not found", "ไม่พบกล่องข้อความ": "text box not found",
    " (ตั้งไว้: หน้าข้อความ เมื่อย้ายไปทับ)": " (set: in front of text once moved over it)", " (ตั้งไว้: หลังข้อความ เมื่อย้ายไปทับ)": " (set: behind text once moved over it)",
    # ---- v0.6.76: หน้าที่หมุนไว้, รูปหลายรูป, ปิดทับข้อมูล
    "ลิงก์": "link", "วางลายเซ็น/ตรายาง": "Place signature / stamp", "วางกล่องข้อความ": "Paste text box", "ปรับหน้าให้ตรง": "Straighten the page",
    "ปรับหน้าให้ตรงแล้วภาพไม่เหมือนเดิม": "the page would look different after straightening",
    "ปรับหน้า {} ที่หมุนไว้ให้ตรงเพื่อแก้ไข (หน้าตาเหมือนเดิม)": "Straightened rotated page {} for editing (looks the same)",
    "[ทำไม่ได้] ปรับหน้าให้ตรงแล้ว แต่หาข้อความ/รูปเดิมไม่พบ — คลิกเลือกใหม่อีกครั้ง":
        "[Not done] The page is straight now, but the text/image was not found again — click it once more",
    "[แก้ตรงนี้ไม่ได้] ข้อความตรงนี้ตะแคงอยู่ — กดปุ่มหมุนหน้าให้อ่านตรงก่อน แล้วคลิกแก้ (เสร็จแล้วหมุนกลับได้)":
        "[Cannot edit here] This text is sideways — rotate the page so it reads upright, then click to edit (you can rotate it back after)",
    "ใส่ได้ครั้งละ {} รูป — ยังไม่ได้ใส่อีก {} รูป": "Up to {} images at a time — {} more were not placed",
    "วางรูป หน้า {}: {}×{} มม. ({} รูป)": "Pasted image, page {}: {}×{} mm ({} images)",
    "แทรกรูป หน้า {}: {}×{} มม. ({} รูป)": "Inserted image, page {}: {}×{} mm ({} images)",
    # ---- v0.6.76: ข้อความที่โหมด English ยังขึ้นเป็นไทย (core/selftest_lessons.py untranslated() ไล่ครบทุกข้อความในโค้ด)
    "[ไม่พบไฟล์] {}": "[File not found] {}", "[ไฟล์เสีย] {} — ยังไม่ได้บันทึก": "[Damaged file] {} — not saved yet",
    "ตรวจข้อมูลแฝงไม่สำเร็จ: {}": "Could not check for hidden information: {}", "ล้างข้อมูลแฝงไม่สำเร็จ: {}": "Could not remove hidden information: {}",
    "ฟอนต์ ({}): {}": "Fonts ({}): {}", "วางข้อความ OCR ไม่สำเร็จ {}: {}": "Could not add the OCR text to {}: {}", "มีภาพ/เส้น": "picture or lines",
    "ฟอนต์ถูกแทนที่: ใช้ {}": "Font substituted: {} is used", "[ฟอนต์แทน]": "[Substitute font]",
    "{} ปรับขนาด {} ให้กว้างเท่าเดิม": "{}, scaled to {} to keep the width", "{} (ไทย {})": "{} (Thai text at {})", "{} + Sarabun เฉพาะคำไทย": "{} + Sarabun for Thai words only",
    "เปลี่ยนรูปแบบกล่องข้อความ หน้า {}: {} pt, เส้นกรอบ {} {} pt, พื้น {}": "Text box style, page {}: {} pt, border {} {} pt, background {}",
    "ขาว": "White", "ไม่มีเส้น (โปร่งใส)": "None",
    "[ผิดพลาด] จัดบรรทัดไม่ได้: {}": "[Error] Could not lay out the lines: {}", "[ผิดพลาด] วาดข้อความไม่ได้: {}": "[Error] Could not draw the text: {}",
    "วางข้อความไม่สำเร็จ": "the text could not be placed", "อ่านหน้าไม่ได้": "the page could not be read", "หยุดอ่านแล้ว": "reading was stopped",
    # v0.6.88: ปรับขนาดกรอบข้อความ
    "ลากซ้าย-ขวา = ปรับความกว้าง ข้อความตัดบรรทัดใหม่ ตัวอักษรขนาดเดิม": "Drag left/right = change the width; lines wrap again, letters keep their size",
    "ลากขึ้น-ลง = เลื่อนขอบบน ข้อความเลื่อนตาม": "Drag up/down = move the top edge; the text follows",
    "ลากขึ้น-ลง = ปรับความสูง เผื่อที่ว่างไว้พิมพ์เพิ่ม": "Drag up/down = change the height; leaves room for typing",
    "ปรับกรอบข้อความ หน้า {}: \"{}\" กว้าง {} มม. ({})": "Text box resized, page {}: \"{}\" {} mm wide ({})",
    "[ยังไม่ได้ปรับกรอบ] หน้านี้เปลี่ยนไประหว่างลาก — ลองลากใหม่อีกครั้ง": "[Box not resized] The page changed during the drag — please drag again",
    "ปรับขนาดกรอบไม่สำเร็จ หน้า {}: {}": "Could not resize the box, page {}: {}", "ปรับขนาดกรอบไม่ได้ หน้า {}: {}": "This box cannot be resized, page {}: {}",
    "[กรอบใหม่] ข้อความในไฟล์ยังไม่เปลี่ยน — คลิกในกรอบแล้วพิมพ์เพิ่มได้ • Ctrl+Z = กรอบเดิม":
        "[New box] The text in the file has not changed — click inside and type more • Ctrl+Z = previous box",
    "[ยกเลิกแล้ว] กรอบกลับเป็นขนาดเดิม": "[Cancelled] The box is back to its previous size",
    "ข้อความทับข้อความด้านข้าง — กด Ctrl+Z หรือลากขอบกรอบให้แคบลง": "The text overlaps the text beside it — press Ctrl+Z or drag the box narrower",
    "[สุดขอบกระดาษ]": "[Edge of the page]", "[แคบสุดแล้ว] คำที่ยาวที่สุดต้องใช้ที่เท่านี้": "[Narrowest] The longest word needs this much",
    "[เตี้ยสุดแล้ว] ข้อความต้องใช้ที่เท่านี้": "[Lowest] The text needs this much", "กว้าง {} × สูง {} มม. • {} บรรทัด": "{} wide × {} high mm • {} lines",
    "ปล่อย = ตกลง • Esc = ยกเลิก": "Release = OK • Esc = cancel", "[เตือน: ล้นขอบกระดาษ]": "[Warning: off the page]", "[เตือน: ทับเนื้อหาด้านล่าง]": "[Warning: overlaps the content below]",
    "[เตือน: ทับข้อความด้านข้าง]": "[Warning: overlaps the text beside it]",
    "[เตือน: ทับข้อความด้านข้าง] ลากขอบขวาหรือซ้ายของกรอบให้แคบลง": "[Warning: overlaps the text beside it] Drag the right or left side to make the box narrower",
    "[ดันเนื้อหาด้านล่างลง {} มม.]": "[Pushes the content below down {} mm]", "[ดึงเนื้อหาด้านล่างกลับขึ้น {} มม.]": "[Pulls the content below back up {} mm]",
    "[ย่อตัวอักษรเหลือ {}]": "[Letters shrunk to {}]", "ทับข้อความด้านข้าง": "overlaps the text beside it", "ดึงเนื้อหาด้านล่างกลับขึ้น {} pt": "pulled the content below back up {} pt",
    # v0.6.96: ภาษาที่ OCR อ่าน (core/ocr_ui.py)
    "ไทย": "Thai", "อังกฤษ": "English", "จีน": "Chinese", "จีน (ตัวย่อ)": "Chinese (Simplified)", "จีน (ตัวเต็ม)": "Chinese (Traditional)",
    "ญี่ปุ่น": "Japanese", "เกาหลี": "Korean", "เวียดนาม": "Vietnamese",
    "การอ่านข้อความ (OCR)": "Text recognition", "ภาษาที่อ่าน": "Languages", "อ่านเป็น {}": "Read as {}", "ข้อความนี้มาจาก OCR": "Text comes from OCR",
    "เปลี่ยน…": "Change…", "เลือกภาษาแล้วอ่านซ้ำ": "Choose languages and read again", "ภาษา OCR / อ่านซ้ำ…": "OCR languages / read again…",
    "ดูว่าหน้านี้อ่านเป็นภาษาอะไร เลือกภาษา (จีน ญี่ปุ่น เกาหลี เวียดนาม) แล้วอ่านซ้ำเฉพาะหน้านี้หรือทั้งไฟล์":
        "See which languages this page was read as, choose languages (Chinese, Japanese, Korean, Vietnamese) and read this page or the whole file again",
    "เฉพาะหน้านี้": "This page only", "ทุกหน้าของไฟล์นี้": "All pages of this file", "ข้อความที่แก้ไว้แล้วไม่ถูกทับ": "Text you have already edited is kept.",
    "อ่านซ้ำ": "Read again", "อ่าน": "Read", "หน้า {} จาก {}": "Page {} of {}",
    "[ยังไม่ได้อ่าน] ตั้งแต่เปิดไฟล์นี้": "[Not read] since this file was opened.",
    "เลือกภาษา หรือปล่อยเป็นอัตโนมัติ แล้วกดอ่าน": "Choose languages, or leave it on Automatic, then press Read.",
    "อัตโนมัติ (แนะนำ)": "Automatic (recommended)", "ไทย + อังกฤษ และเติมจีนให้เองเมื่อเจอ": "Thai + English, and Chinese is added when it is found",
    "[เสร็จ] เจอภาษา{} จึงเติมให้อัตโนมัติ": "[Done] {} was found and added automatically.",
    "[เสร็จ] อ่านไทย + อังกฤษ ไม่เจอภาษาจีน": "[Done] Read as Thai + English. No Chinese was found.",
    "[เสร็จ] อ่านตามภาษาที่เลือก": "[Done] Read with the languages you chose.",
    "อ่านเป็นภาษา{}: {} แห่ง": "Places read as {}: {}", "มีป้าย [ตรวจ]: {} จุด เทียบกับตัวหนังสือบนหน้า": "Marked [Check]: {}, please compare with the page",
    "ไม่มีจุดที่ต้องตรวจ": "Nothing marked [Check]", " — เจอในหน้านี้": " — found", " — ไม่มีไฟล์ภาษา": " — not installed",
    "เลือกแล้ว {} จาก {}": "{} of {} chosen", " — เอาออกหนึ่งภาษาก่อนถ้าจะเลือกภาษาอื่น": " — untick one to choose another",
    "[ต้องเลือก] อย่างน้อยหนึ่งภาษา": "[Required] Choose at least one language.",
    "[ระวัง] ไม่เลือกอังกฤษ = ตัวอักษรอังกฤษและรหัสอาจอ่านผิด": "[Careful] Without English, English words and codes may be misread.",
    "ยิ่งน้อยภาษายิ่งเร็วและผิดน้อย": "Fewer languages = faster and fewer mistakes.",
    "เลือกภาษาไม่ได้ — ไม่พบ Tesseract หรือโมเดลภาษาในโฟลเดอร์โปรแกรม": "Languages cannot be chosen — Tesseract or the language files were not found in the program folder",
    "[ไม่เจอตัวหนังสือ] อ่านซ้ำแล้วไม่พบตัวหนังสือในภาพ — ข้อความเดิมอยู่ครบ ไฟล์ไม่ถูกแก้":
        "[No text found] Read again, but the picture has no readable text — the text from before is kept, the file is not changed",
    "OCR เสร็จ {}: อ่านได้ {} หน้า ({}) — ค้นหา/คัดลอกข้อความได้แล้ว": "OCR done {}: {} pages read ({}) — text can be searched and copied",
    "OCR อัตโนมัติ หน้า {}: อ่านได้ {} บรรทัด ({}) — คลิกข้อความเพื่อแก้ได้เลย": "Auto OCR on page {}: {} lines read ({}) — click the text to edit it",
    # v0.6.101: พื้นที่ / กล่อง / เส้น ในโหมดแก้ไข (core/area.py)
    "พื้นที่": "Area", "กล่อง": "Box", "เส้น": "Line", "กล่อง {}": "Boxes: {}", "เส้น {}": "Lines: {}", "ข้อความ (บรรทัด) {}": "Text lines: {}", "ข้อความ (บรรทัด)": "Text lines", "รูป {}": "Images: {}",
    "คอมเมนต์ {}": "Comments: {}", "ช่องฟอร์ม {}": "Form fields: {}", "ลิงก์ {}": "Links: {}", "ส่วนของภาพสแกน": "part of the scanned picture", "ของที่มองไม่เห็น": "nothing visible",
    "เส้นหนา {} pt": "line {} pt", "ไม่มีเส้นขอบ": "no outline", "[เลือก{}] {}×{} มม. • {}": "[{} selected] {}×{} mm • {}",
    "ปล่อยเมาส์ = เลือกทุกอย่างในกรอบนี้": "Release = select everything in this frame",
    "[เลือกพื้นที่] {} — ลาก = ย้ายทั้งหมด • ลากมุม = ย่อ-ขยาย • Delete = ลบ • Esc = เลิกเลือก": "[Area selected] {} — drag = move it all • drag a corner = resize • Delete = remove • Esc = deselect",
    "[เลือกเส้น] ลาก = ย้าย • ลากปลาย = ยืด-หด • Delete = ลบ • ความหนา: แผงขวา หรือคลิกขวา": "[Line selected] Drag = move • drag an end = longer/shorter • Delete = remove • width: right panel or right-click",
    "[เลือกกล่อง] ลาก = ย้าย • ลากจุดที่ขอบ = ปรับขนาด • Delete = ลบ • ความหนาเส้น: แผงขวา หรือคลิกขวา": "[Box selected] Drag = move • drag a handle = resize • Delete = remove • line width: right panel or right-click",
    "เลือกของบนหน้านี้ไม่ได้ หน้า {}: {}": "Nothing can be selected on page {}: {}",
    "[ไม่มีอะไรถูกเลือก] ลากให้คลุมทั้งกล่องหรือทั้งบรรทัด (ของที่โผล่ออกนอกกรอบจะไม่ถูกเลือก)": "[Nothing selected] Drag across the whole box or the whole line (anything sticking out is not selected)",
    "[ยังไม่ได้ทำ] หน้านี้เปลี่ยนไปหลังจากเลือกไว้ — เลือกใหม่อีกครั้ง": "[Not done] This page changed after you selected it — select it again",
    "เนื้อหน้านี้เสีย อ่านเป็นคำสั่งไม่ได้": "the content of this page is damaged", "อ่านตำแหน่งข้อความของหน้านี้ไม่ได้": "the text positions on this page cannot be read",
    "แยกข้อความตรงนี้ออกจากข้อความข้างๆ ไม่ได้": "this text cannot be separated from the text next to it", "ข้อความในหน้านี้จะเพี้ยน จึงไม่ทำ": "it would have changed other text on this page",
    "ข้อความในหน้านี้จะหาย จึงไม่ทำ": "text on this page would have been lost", "ที่เลือกไว้ไม่มีเส้นให้ปรับความหนา": "the selection has no line to change",
    "{}ที่เลือก หน้า {}": "Selected {}, page {}", "ลบ{}": "Delete {}", "ลบ{} (Delete)": "Delete {} (Delete)", "ลบ{} หน้า {}: {}": "Deleted {}, page {}: {}", "ย้าย{} หน้า {} ({}, {} มม.)": "Moved {}, page {} ({}, {} mm)",
    "ปรับขนาด{} หน้า {} → {}×{} มม.": "Resized {}, page {} → {}×{} mm", "ความหนาเส้นของ{} หน้า {} → {} pt": "Line width of the {}, page {} → {} pt", "จัดชั้น{} หน้า {}: {}": "Arranged {}, page {}: {}",
    "แก้{}ไม่สำเร็จ หน้า {} — หน้านี้กลับเป็นเหมือนเดิม: {}": "Could not change the {}, page {} — the page is back as it was: {}",
    "ตรงนี้ไม่มีข้อความทับอยู่ จึงยังเห็นเหมือนเดิม": "No text overlaps it here, so it still looks the same",
    "เลือกทุกอย่างในกล่องนี้ (รวมข้อความ)": "Select everything in this box (with its text)", "เลือกทุกอย่างในกล่องนี้": "Select everything in this box",
    "คัดลอกข้อความในพื้นที่ (Ctrl+C)": "Copy the text in the area (Ctrl+C)", "ความหนาเส้น (pt)": "Line width (pt)",
    "ไว้หน้าสุด (Ctrl+])": "Bring to front (Ctrl+])", "ไว้หน้าสุด": "In front", "คงสัดส่วน": "Keep proportions", "[เลือกอยู่] {}": "[Selected] {}",
    "ลากในกรอบ = ย้ายทั้งหมด • ลากมุม = ย่อ-ขยายทุกอย่างตามกัน (กด Shift = ไม่คงสัดส่วน) • ลูกศร = ขยับ 1 pt (Shift = 10 pt) • Ctrl+C = คัดลอกข้อความ • Delete = ลบ • Esc = เลิกเลือก":
        "Drag inside = move it all • drag a corner = resize everything together (Shift = free proportions) • arrow keys = nudge 1 pt (Shift = 10 pt) • Ctrl+C = copy the text • Delete = remove • Esc = deselect",
    "ลาก = ย้าย • ลากจุดที่ขอบ = ปรับขนาด (เส้นหนาเท่าเดิม) • ลูกศร = ขยับ 1 pt (Shift = 10 pt) • Delete = ลบ • Esc = เลิกเลือก • จะให้ข้อความในกล่องไปด้วย: กด 'เลือกทุกอย่างในกล่องนี้' หรือลากคลุมทั้งกล่อง":
        "Drag = move • drag a handle = resize (the line keeps its width) • arrow keys = nudge 1 pt (Shift = 10 pt) • Delete = remove • Esc = deselect • to take the text along: press 'Select everything in this box' or drag across the whole box",
    # v0.6.101: ช่อง □ ○ ของแบบฟอร์ม + เครื่องหมายถูก/กากบาท + แก้รูปวาดหลังวาด (core/cells.py, core/draw.py)
    "เครื่องหมายถูก": "Check mark", "กากบาท": "Cross", "เดิม": "same",
    "เครื่องหมายถูก — คลิกตรงที่ต้องการ (บนช่อง □ ○ ของแบบฟอร์ม = พอดีช่อง) หรือลากกำหนดขนาด": "Check mark — click where you want it (on a □ ○ box of a form = fits the box) or drag the size",
    "กากบาท — คลิกตรงที่ต้องการ (บนช่อง □ ○ ของแบบฟอร์ม = พอดีช่อง) หรือลากกำหนดขนาด": "Cross — click where you want it (on a □ ○ box of a form = fits the box) or drag the size",
    "วาด: เครื่องหมายถูก กากบาท ลูกศร เส้นตรง กรอบ วงรี ปากกา (กดลูกศรเล็กเพื่อเลือกแบบ/สี)": "Draw: check mark, cross, arrow, line, rectangle, ellipse, pen (click the small arrow to choose the shape or colour)",
    "[มีเครื่องหมายแล้ว] คลิก = เลือกเครื่องหมายนี้": "[Already marked] Click = select this mark", "[ช่องว่าง] คลิกเพื่อวาด{}พอดีช่องนี้": "[Blank] Click to draw to fit this box: {}",
    "[ช่องว่าง {} ช่อง] คลิก = พิมพ์ทีละช่อง": "[{} boxes] Click = type one character per box",
    "[ช่องว่าง] คลิก = พิมพ์ลงช่องนี้ • คลิกขวา = เครื่องหมายถูก/กากบาท": "[Blank] Click = type here • right-click = check mark or cross",
    "พิมพ์ลงช่อง '{}' หน้า {}: \"{}\"": "Filled '{}', page {}: \"{}\"", "ล้างช่อง '{}' หน้า {}": "Cleared '{}', page {}", "ช่อง '{}' มี {} ช่อง: เกินมา {} ตัว ไม่ได้ลง": "'{}' has {} boxes: {} extra characters were left out",
    "[ลงแล้ว {} จาก {} ช่อง] ยังมีช่องว่างเหลือ — คลิกที่แถวเดิมเพื่อพิมพ์ต่อ": "[{} of {} boxes filled] Some boxes are still empty — click the row again to go on",
    "[ลงไม่หมด] มี {} ช่อง เกินมา {} ตัว ไม่ได้ลง": "[Not all fitted] {} boxes, {} extra characters were left out",
    "[ครบทุกช่องแล้ว] มี {} ช่อง เกินมา {} ตัว ไม่ได้ลง — Enter = เสร็จ • Backspace = ลบ": "[All boxes are full] {} boxes, {} extra characters left out — Enter = done • Backspace = erase",
    "[ยังไม่ได้วาด] กดเมาส์ค้างแล้วลาก": "[Nothing drawn] Hold the mouse button and drag",
    "พิมพ์ลงช่องนี้": "Type in this box", "ใส่เครื่องหมายถูกในช่องนี้": "Put a check mark in this box", "ใส่กากบาทในช่องนี้": "Put a cross in this box", "วงรอบช่องนี้": "Circle this box",
    "เครื่องหมายถูกในช่องนี้": "Check mark in this box", "กากบาทในช่องนี้": "Cross in this box", "ล้างช่อง": "Clear the box", "วาง": "Paste",
    "ลากเพื่อย้าย • ลากจุดที่ปลาย = ปรับเส้น • คลิกขวา = สี/ความหนา • Delete = ลบ": "drag to move • drag an end = adjust the line • right-click = colour/width • Delete = remove",
    "ลากเพื่อย้าย • ลากจุดที่ขอบ = ปรับขนาด • คลิกขวา = สี/ความหนา • Delete = ลบ": "drag to move • drag a handle = resize • right-click = colour/width • Delete = remove",
    "ปรับขนาด: {} × {} มม. — ปล่อยเมาส์เพื่อใช้ขนาดนี้": "Resize: {} × {} mm — release to use this size",
    "เปลี่ยน{} หน้า {}: สี{} หนา {} pt": "Changed {}, page {}: {}, {} pt", "เปลี่ยน{} หน้า {}: สี{}": "Changed {}, page {}: {}", "ปรับขนาด{} หน้า {}: {} × {} มม.": "Resized {}, page {}: {} × {} mm",
    "ปรับ{}ไม่สำเร็จ หน้า {}: {}": "Could not change {}, page {}: {}", "ไม่พบรูปวาดนี้แล้ว": "this drawing is no longer there", "หาช่อง □ ○ ในหน้า {} ไม่ได้: {}": "Could not look for □ ○ boxes on page {}: {}",
    "[พิมพ์ลงช่อง] '{}' {} ช่อง — พิมพ์ต่อกันได้เลย เลื่อนช่องให้เอง • Backspace = ลบถอยหลัง • Tab = ช่องกรอกถัดไป • Enter = เสร็จ":
        "[Typing] '{}', {} boxes — just type on, it moves to the next box by itself • Backspace = erase backwards • Tab = next blank • Enter = done",
    "[พิมพ์ลงช่อง] '{}' — Space = เครื่องหมายถูก • คลิกขวา = กากบาท • Tab = ช่องถัดไป • Enter = เสร็จ • Esc = ยกเลิก":
        "[Typing] '{}' — Space = check mark • right-click = cross • Tab = next blank • Enter = done • Esc = cancel",
    "[พิมพ์ลงช่อง] Space = เครื่องหมายถูก • ตัวอักษรพอดีช่องให้เอง • Tab = ช่องถัดไป": "[Typing] Space = check mark • the text is sized to fit the box • Tab = next blank",
    "[พิมพ์ลงช่อง] ช่องละตัว เลื่อนช่องให้เอง • Tab = ช่องกรอกถัดไป": "[Typing] One character per box, moves on by itself • Tab = next blank", "ไม่ได้แก้ช่องนี้": "Nothing changed in this box",
    "[วางไม่ได้] ไม่มีข้อความในคลิปบอร์ด": "[Cannot paste] There is no text on the clipboard", "[ยังไม่ลงช่อง] สระหรือวรรณยุกต์ต้องพิมพ์หลังตัวอักษร": "[Not placed] A vowel or tone mark must follow a letter",
    "[ถึงขอบหน้าแล้ว] เลื่อนไปทางนี้ต่อไม่ได้": "[At the edge of the page] It cannot go further this way",
    "[ข้ามขีด] ช่องของแบบฟอร์มแยกกลุ่มเลขไว้แล้ว ไม่ต้องพิมพ์ขีด": "[Dash skipped] The form already groups the boxes, no dash needed",
    "ลากที่เส้น = ย้าย • ลากจุดที่ขอบ = ปรับขนาด (เส้นหนาเท่าเดิม) • กด Shift = สลับคงสัดส่วน/อิสระ • ลูกศร = ขยับ 1 pt (Shift = 10 pt) • Delete = ลบ • Esc = เลิกเลือก":
        "Drag the line = move • drag a handle = resize (the line keeps its width) • Shift = switch keep proportions/free • arrow keys = nudge 1 pt (Shift = 10 pt) • Delete = remove • Esc = deselect",
    "ลาก = ย้าย • ลากจุดที่ปลาย = ย้ายปลายเส้น (Shift = ตรงหรือเอียง 45°) • ลูกศร = ขยับ 1 pt (Shift = 10 pt) • Delete = ลบ • Esc = เลิกเลือก":
        "Drag = move • drag an end = move that end (Shift = straight or 45°) • arrow keys = nudge 1 pt (Shift = 10 pt) • Delete = remove • Esc = deselect",
    "คลิก = วางเครื่องหมาย • คลิกบนช่อง □ ○ ของแบบฟอร์ม = พอดีช่อง • ลาก = กำหนดขนาดเอง": "Click = place the mark • click on a □ ○ box of a form = fits the box • drag = your own size",
    "ลากจากหางไปหัวลูกศร • คลิกรูปวาดที่มีอยู่ = เลือกเพื่อแก้": "Drag from tail to head • click an existing drawing = select it to change it",
    "ลากกรอบ • คลิกบนช่อง □ ○ ของแบบฟอร์ม = ล้อมช่องนั้น • คลิกรูปวาดที่มีอยู่ = เลือกเพื่อแก้": "Drag a frame • click on a □ ○ box of a form = goes around it • click an existing drawing = select it to change it",
    "ลากเพื่อวาดอิสระ • คลิกรูปวาดที่มีอยู่ = เลือกเพื่อแก้": "Drag to draw freely • click an existing drawing = select it to change it",
    "ค่าสำหรับชิ้นต่อไป": "Settings for the next drawing", "[พร้อมวาด]": "[Ready to draw]", "ชิ้นที่เลือก หน้า {}": "Selected drawing, page {}", "ลบชิ้นนี้": "Delete this drawing",
    "[เลือกอยู่] เปลี่ยนค่าแล้วมีผลกับชิ้นนี้ทันที": "[Selected] Changes apply to this drawing at once", "สีเดิมในไฟล์": "Colour from the file",
    "เส้นนี้ผูกกับข้อความ: เปลี่ยนสีหรือลบได้ แต่ย้ายไม่ได้ • Delete = ลบ • Esc = เลิกเลือก": "This line belongs to the text: change its colour or delete it, it cannot be moved • Delete = remove • Esc = deselect",
}
# คำอังกฤษกลางประโยคเป็นตัวเล็ก (Moved area, …)
for _th, _en in (("พื้นที่", "area"), ("กล่อง", "box"), ("เส้น", "line")):
    EN.update({f"{_th}ที่เลือก หน้า {{}}": f"Selected {_en}, page {{}}", f"ลบ{_th}": f"Delete {_en}", f"ลบ{_th} (Delete)": f"Delete {_en} (Delete)",
               f"ลบ{_th} หน้า {{}}: {{}}": f"Deleted {_en}, page {{}}: {{}}", f"ย้าย{_th} หน้า {{}} ({{}}, {{}} มม.)": f"Moved {_en}, page {{}} ({{}}, {{}} mm)",
               f"ปรับขนาด{_th} หน้า {{}} → {{}}×{{}} มม.": f"Resized {_en}, page {{}} → {{}}×{{}} mm", f"ความหนาเส้นของ{_th} หน้า {{}} → {{}} pt": f"Line width of the {_en}, page {{}} → {{}} pt",
               f"จัดชั้น{_th} หน้า {{}}: {{}}": f"Arranged {_en}, page {{}}: {{}}",
               f"แก้{_th}ไม่สำเร็จ หน้า {{}} — หน้านี้กลับเป็นเหมือนเดิม: {{}}": f"Could not change the {_en}, page {{}} — the page is back as it was: {{}}"})

_templates: list = []
_own: dict[str, None] = {}              # ชื่อไฟล์และที่อยู่ไฟล์ของผู้ใช้: ห้ามแปล ('หน้า 3.pdf' ไม่ใช่ 'Page 3.pdf')
_MARK = "\u2060"                         # คร่อมข้อความของผู้ใช้ (มองไม่เห็น) — ดู own()
_OWNED = re.compile(_MARK + "(.*?)" + _MARK, re.S)


def keep(*paths) -> None:
    """จำชื่อไฟล์ของผู้ใช้ไว้ ไม่ให้ tr() แปลส่วนนั้นของข้อความ. เรียกเมื่อโปรแกรมรู้จักไฟล์ใหม่ (เปิด บันทึก เลือก ลากมาวาง)."""
    for p in map(str, filter(None, paths)):
        k = max(p.rfind("/"), p.rfind("\\")); name = p[k + 1:]
        for t in (p if k >= 0 else "", p[:max(k, 0)], name if "." in name else ""):       # ไม่มีนามสกุล: อาจตรงกับชื่อปุ่ม จำไม่ได้
            if t and _THAI.search(t):
                _own.pop(t, None); _own[t] = None
    while len(_own) > 900:
        del _own[next(iter(_own))]


def own(s: str) -> str:
    """ข้อความของผู้ใช้ที่จะใส่ในประโยคของโปรแกรม (ใช้เมื่อไม่ได้อยู่ในเครื่องหมายคำพูด ซึ่ง tr() ไม่แปลให้อยู่แล้ว)."""
    return f"{_MARK}{s}{_MARK}" if LANG == "en" and isinstance(s, str) and _THAI.search(s) else s


def _compile():
    for th, en in EN.items():
        if "{}" not in th:
            continue
        lit = [p.replace("\x00", "{").replace("\x01", "}") for p in th.replace("{{", "\x00").replace("}}", "\x01").split("{}")]
        rx = re.compile("^" + "(.*?)".join(re.escape(p) for p in lit) + "$", re.S)
        # ช่องที่อยู่ในเครื่องหมายคำพูด หรือหลัง ' = ' คือข้อความของผู้ใช้ (คำในเอกสาร ชื่อช่อง ค่าที่กรอก): คงไว้ตามเดิม
        theirs = tuple(p.endswith(("\"", "'", "«", "“", " = ")) for p in lit[:-1])
        _templates.append((len(th) - 2 * th.count("{}"), rx, en, theirs))
    _templates.sort(key=lambda t: -t[0])


_compile()
_WRAP = re.compile(r"^(\s*(?:✓\s*)?)(\S.*?)(\s*)$", re.S)
_TAG = re.compile(r"^(\[[^\]]{1,40}\])(\s*)(.*)$", re.S)


def tr(s):
    """แปลข้อความไทยเป็นอังกฤษ (ถ้าตั้งเป็น English). ข้อความอื่นคืนตามเดิม. ชื่อไฟล์และข้อความของผู้ใช้ในประโยคไม่ถูกแปล (keep, own)."""
    if LANG != "en" or not isinstance(s, str) or not s or not _THAI.search(s):
        return s
    theirs: list[str] = []

    def hide(t) -> str:
        theirs.append(t); return f"\ue000{chr(0xE100 + len(theirs) - 1)}"
    out = _OWNED.sub(lambda m: hide(m[1]), s) if _MARK in s else s
    for name in sorted((n for n in _own if n in out), key=len, reverse=True):
        out = out.replace(name, hide(name))
    out = _tr(out)
    for i in range(len(theirs) - 1, -1, -1):
        out = out.replace(f"\ue000{chr(0xE100 + i)}", theirs[i])
    return out


def trs(items) -> list:
    """แปลทั้งรายการ (ตัวเลือกในช่องเลือก หัวตาราง)."""
    return [tr(x) for x in items]


def _fill(m, en, theirs, depth):
    return en.format(*(g if mine else _tr(g, depth + 1) for g, mine in zip(m.groups(), theirs)))


def _tr(s, _depth: int = 0):
    if not s or not _THAI.search(s) or _depth > 4:
        return s
    if s in EN:
        return EN[s]
    if s.startswith("["):  # แม่แบบที่ขึ้นต้นด้วยแท็กเอง เช่น "[ดันลง {} pt] ..."
        for _, rx, en, theirs in _templates:
            if rx.pattern.startswith("^\\["):
                mm = rx.match(s)
                if mm:
                    try:
                        return _fill(mm, en, theirs, _depth)
                    except (IndexError, KeyError, ValueError):
                        pass
    m = _TAG.match(s)    # แท็กสถานะมาตรฐาน [สำเร็จ] ฯลฯ ก่อนแม่แบบกว้างๆ
    if m and m.group(1) in EN and m.group(3):
        return EN[m.group(1)] + m.group(2) + _tr(m.group(3), _depth + 1)
    m = _WRAP.match(s)   # ช่องว่าง/เครื่องหมาย ✓ หัวท้าย
    if m and (m.group(1) or m.group(3)):
        return m.group(1) + _tr(m.group(2), _depth + 1) + m.group(3)
    for _, rx, en, theirs in _templates:
        m = rx.match(s)
        if m:
            try:
                return _fill(m, en, theirs, _depth)
            except (IndexError, KeyError, ValueError):
                continue
    m = _TAG.match(s)
    if m and (m.group(1) in EN or m.group(3)):
        return _tr(m.group(1), _depth + 1) + m.group(2) + _tr(m.group(3), _depth + 1)
    for sep in ("\n", " • ", "  •  ", " | ", " + "):
        if sep in s:
            return sep.join(_tr(p, _depth + 1) for p in s.split(sep))
    return s


# ------------------------------------------------------------------ ติดตั้งกับ Qt
DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")


def install(app=None):
    """เรียกก่อนสร้างหน้าต่างแรก: ตัวเลขเป็น 0-9 ทั้งสองภาษา.

    ตั้งใจให้ไม่มีอย่างอื่น: ห้ามดัก event, ห้ามแก้ method ของ Qt และห้ามไล่แก้ข้อความของหน้าต่างที่สร้างแล้ว (LESSONS กฎ 22).
    แปลที่ต้นทางเท่านั้น: tr("ข้อความของโปรแกรม") ก่อนส่งให้ปุ่ม/ป้าย/หน้าต่าง. ลืมเรียก = เห็นคำไทย ไม่ใช่ปุ่มใช้ไม่ได้."""
    # Windows ที่ตั้ง Region เป็นไทย: Qt ใช้เลขไทย (LOCALE_SNATIVEDIGITS) ในช่องตัวเลขและแถบความคืบหน้าเสมอ
    # ไม่ว่าโปรแกรมเลือกภาษาอะไร และแม้ Windows เองแสดง 0-9. หน้าต่างที่สร้างแล้วไม่เปลี่ยนตาม จึงต้องตั้งก่อน
    from PySide6.QtCore import QLocale
    QLocale.setDefault(QLocale(QLocale.English, QLocale.UnitedStates))
