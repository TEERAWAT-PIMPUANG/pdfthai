"""ทดสอบตัวเองแบบไม่เปิดหน้าจอ: PDFThai.exe --selftest -> เขียนผลลง selftest.txt ข้างโปรแกรม."""
import re

import pymupdf

from .ocr import ocr_document
from .paths import app_dir, find_tessdata, find_tesseract_exe
from .repair import open_pdf
from .thaitext import FLAGS_TEXT

TH = "ใบแจ้งหนี้ เลขที่ 2569/001\nบริษัท ตัวอย่าง จำกัด\nจำนวนเงินรวมทั้งสิ้น 15,000 บาท"


def _bad_tree(n: int, name: str) -> bytes:
    """PDF ที่โหนดกลางของผังหน้าไม่มี /Parent (แบบที่โปรแกรมรวม PDF บางตัวเขียน)."""
    d = pymupdf.open()
    for i in range(n):
        d.new_page().insert_text((60, 80), f"{name}{i + 1}", fontsize=30)
    xs = [d.page_xref(i) for i in range(n)]
    root = int(d.xref_get_key(d.pdf_catalog(), "Pages")[1].split()[0])
    mid = d.get_new_xref()
    d.update_object(mid, f"<</Type/Pages/Count {n}/Kids[{' '.join(f'{x} 0 R' for x in xs)}]>>")
    for x in xs:
        d.xref_set_key(x, "Parent", f"{mid} 0 R")
    d.xref_set_key(root, "Kids", f"[{mid} 0 R]")
    return d.tobytes()


# ชื่อคลาส/คำสั่งของ Qt ที่รับข้อความไปแสดง: ลำดับของช่องที่เป็นข้อความ
_SHOWN = {"QLabel": (0,), "QPushButton": (0, 1), "QCheckBox": (0,), "QRadioButton": (0,), "QAction": (0, 1), "QMenu": (0,), "QGroupBox": (0,), "QDockWidget": (0,), "QToolBar": (0,), "QLineEdit": (0,),
          "QProgressDialog": (0, 1), "QMessageBox": (1, 2), "QTableWidgetItem": (0,), "QListWidgetItem": (0, 1), "QTreeWidgetItem": (0, 1), "setText": (0,), "setToolTip": (0,), "setStatusTip": (0,),
          "setWindowTitle": (0,), "setTitle": (0,), "setTabText": (1,), "setTabToolTip": (1,), "addTab": (1, 2), "insertTab": (2, 3), "setPlaceholderText": (0,), "setItemText": (1,), "addItem": (0, 1), "addItems": (0,),
          "insertItem": (1, 2), "setSuffix": (0,), "setPrefix": (0,), "setSpecialValueText": (0,), "setLabelText": (0,), "setInformativeText": (0,), "setDetailedText": (0,), "addAction": (0, 1), "addMenu": (0, 1),
          "addSection": (0,), "addRow": (0,), "insertRow": (1,), "addButton": (0,), "showMessage": (0,), "appendPlainText": (0,), "information": (1, 2), "warning": (1, 2), "critical": (1, 2), "question": (1, 2), "about": (1, 2),
          "getText": (1, 2), "getInt": (1, 2), "getDouble": (1, 2), "getItem": (1, 2, 3), "getMultiLineText": (1, 2), "getColor": (2,), "showText": (1,), "setHorizontalHeaderLabels": (0,), "setIconText": (0,), "drawText": tuple(range(8))}


def _text_rules(root) -> list[str]:
    """LESSONS กฎ 22: ข้อความไทยทุกคำต้องผ่าน tr() ก่อนถึง Qt; ตัวแปลไม่แตะหน้าต่างที่เปิดอยู่; โค้ดไม่ตัดสินใจจากข้อความบนจอ."""
    import ast
    import re
    thai, hits = re.compile("[\u0e01-\u0e5b]"), []
    name = lambda c: getattr(c.func, "id", getattr(c.func, "attr", "")) if isinstance(c, ast.Call) else ""

    def raw(x) -> bool:
        """มีข้อความไทยที่ยังไม่ผ่าน tr()."""
        if isinstance(x, ast.Lambda) or name(x) in ("tr", "trs"):
            return False
        return isinstance(x, ast.Constant) and isinstance(x.value, str) and bool(thai.search(x.value)) or any(raw(y) for y in ast.iter_child_nodes(x))
    for f in [root / "app.py", *sorted((root / "core").glob("*.py"))]:
        if f.name.startswith("selftest"):
            continue
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            at = f"{f.name}:{getattr(n, 'lineno', 0)}"
            if isinstance(n, ast.Call):
                k = name(n)
                if any(raw(a) for i, a in enumerate(n.args) if i in _SHOWN.get(k, ())) or any(raw(a.value) for a in n.keywords if a.arg in ("text", "title", "placeholderText", "toolTip", "windowTitle")):
                    hits.append(f"{at} {k}()")
                if k == "__init__" and n.args and raw(n.args[0]):
                    hits.append(f"{at} __init__()")
                if k == "findChildren" and f.name not in ("app.py", "keys.py") or k == "setattr" and n.args and getattr(n.args[0], "id", "")[:1] == "Q" and getattr(n.args[0], "id", "")[1:2].isupper():
                    hits.append(f"{at} {k}()")
                if k.startswith(("getOpenFile", "getSaveFile", "getExistingDir")) and f.name != "dialogs.py":
                    hits.append(f"{at} {k}(): use dialogs.pick_file / pick_save / pick_folder / ask_pdf_name")
            elif isinstance(n, (ast.Assign, ast.AugAssign)):          # QLabel.setText = ...: แก้ Qt ทั้งโปรแกรม
                hits += [f"{at} {ast.unparse(t)} =" for t in getattr(n, "targets", None) or [n.target] if isinstance(t, ast.Attribute) and re.fullmatch(r"Q[A-Z]\w+", getattr(t.value, "id", ""))]
            elif isinstance(n, ast.Compare):                         # ถ้า text() == "ลบหน้า": หน้าอังกฤษไม่มีวันจริง
                sides = [n.left, *n.comparators]
                if any(raw(x) for x in sides) and any(name(c) in ("text", "currentText", "itemText", "tabText", "title", "windowTitle", "toolTip") for x in sides for c in ast.walk(x)):
                    hits.append(f"{at} compares the text on the screen")
    return hits


def _unwritten(log: str, text: str) -> list[str]:
    """รุ่นใน CHANGELOG ที่แก้มากข้อกว่าแถวใน LESSONS. ชุดเลข 0.6.x และ 1.0.x ขึ้นไป."""
    import re
    rows: dict = {}
    for cell in re.findall(r"^\| ([^|]*?) (?:\[|\|)", text, re.M):
        for s, a, b in re.findall(r"(?<![\d.])(\d+\.\d+)\.(\d+)(?:\s*[–-]\s*(?:\1\.)?(\d+)(?![\d.]))?", cell):
            for v in range(int(a), int(b or a) + 1):
                rows[s, v] = rows.get((s, v), 0) + 1
    out = []
    for s, v, t in re.findall(r"^\| v(\d+\.\d+)\.(\d+)[^|]*\| (.*)$", log, re.M):
        need = len(re.findall(r"แก้\s*:|แก้บั๊ก", t)); need = min(need, 1) if s == "0.6" and int(v) < 89 else need        # ตั้งแต่ 0.6.89: 'แก้:' หนึ่งข้อ = อย่างน้อยหนึ่งแถว
        if rows.get((s, int(v)), 0) < need:
            out.append(f"v{s}.{v}: {need} fixes in docs/CHANGELOG.md, {rows.get((s, int(v)), 0)} rows in docs/LESSONS.md")
    return out


def _lessons_rules(root) -> list[str]:
    """ทุกบั๊กที่แก้ต้องถูกจด: รุ่นใน CHANGELOG ที่มี 'แก้:' ต้องมีแถวใน LESSONS และเทสต์ที่ LESSONS อ้างชื่อต้องมีจริง."""
    import re
    log, notes = root / "docs" / "CHANGELOG.md", root / "docs" / "LESSONS.md"
    if not log.exists() or not notes.exists():
        return []
    out = _unwritten(log.read_text(encoding="utf-8"), text := notes.read_text(encoding="utf-8"))
    code = "\n".join(f.read_text(encoding="utf-8") for d in ("core", "tests") for f in sorted((root / d).glob("*.py")) if f.name.startswith(("selftest", "ci_")))
    names = [part.strip() for q in re.findall(r"เทสต์ [\"“]([^\"”]+)[\"”]", text) for part in q.split("…") if part.strip()]
    return out + [f"docs/LESSONS.md names a test that does not exist: {n}" for n in dict.fromkeys(names) if n not in code]


_PAIRS = (          # (ตัวหนังสือ/รูปทรง, พื้นที่มันไปอยู่, ความชัดขั้นต่ำ) ต้องผ่านทั้งธีมสว่างและมืด
    ("ink", ("bar", "bg", "stage", "chip", "field", "seg", "segon", "hover", "soft", "card"), 4.5), ("sub", ("bar", "bg", "stage", "chip", "field", "seg", "card", "hover"), 4.5),
    ("onaccent", ("accent",), 4.5), ("tint", ("bar", "chip", "hover"), 3), ("accent", ("bar", "bg"), 3), ("scroll", ("track", "bar", "hover"), 3), ("scrollon", ("track", "hover"), 3), ("dis", ("bar", "chip"), 1.8))


def _colour_rules(root) -> list[str]:
    """LESSONS กฎ 25: สีของหน้าต่างอยู่ใน core/chrome.py ที่เดียว (THEMES สองธีมครบทุกชื่อ, PAPER สำหรับสิ่งที่วาดบนกระดาษ).
    สีที่เขียนไว้ที่อื่นถูกเพียงธีมเดียว: ไอคอนเทาเข้มมองไม่เห็นในธีมมืด."""
    import ast
    import re
    hexa = re.compile(r"#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b(?!\s*[{:#])|\brgba?\(\s*\d")
    words = re.compile(r"(?:background|color|border)[\w-]*\s*:[^;{}]*\b(?:white|black|gr[ae]y|red|green|blue|yellow|orange|pink|purple|navy|silver)\b")
    names = {"white", "black", "red", "green", "blue", "cyan", "magenta", "yellow", "gray", "darkGray", "lightGray", "darkRed", "darkGreen", "darkBlue", "darkCyan", "darkMagenta", "darkYellow"}
    hits = []

    def scan(f, tree, skip=()):
        for n in ast.walk(tree):
            if n in skip:
                continue
            at, name = f"{f.name}:{getattr(n, 'lineno', 0)}", getattr(getattr(n, "func", None), "attr", getattr(getattr(n, "func", None), "id", ""))
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and (m := hexa.search(n.value) or words.search(n.value)):
                hits.append(f"{at} {m[0][:30]}")
            elif isinstance(n, ast.Attribute) and (n.attr in names and ast.unparse(n.value) in ("Qt", "Qt.GlobalColor") or n.attr in ("standardIcon", "standardPixmap")):
                hits.append(f"{at} {ast.unparse(n)}")
            elif name == "QColor" and n.args and all(isinstance(a, ast.Constant) for a in n.args) or name == "QPalette" and f.name != "chrome.py":
                hits.append(f"{at} {ast.unparse(n)}")
            elif name == "setStyleSheet":          # สีที่ไม่มีชื่อตัวรับ ไหลลงไปถึงเมนูและปุ่มลูกทุกตัว (เมนูคลิกขวาขาวบนขาว)
                css = "".join(c.value for c in ast.walk(n) if isinstance(c, ast.Constant) and isinstance(c.value, str))
                if re.search(r"background|color", css) and "{" not in css:
                    hits.append(f"{at} a colour without a selector reaches every menu and button inside")
    for f in [root / "app.py", *sorted((root / "core").glob("*.py"))]:
        src = f.read_text(encoding="utf-8")
        if f.name.startswith("selftest") or f.name in ("chrome.py", "printjob.py", "printvec.py") or "PySide6" not in src:      # printjob/printvec วาดลงกระดาษของเครื่องพิมพ์ ไม่ใช่หน้าต่าง
            continue
        scan(f, ast.parse(src))
    f = root / "core" / "chrome.py"; tree = ast.parse(f.read_text(encoding="utf-8"))
    table = {t.targets[0].id: t for t in tree.body if isinstance(t, ast.Assign) and getattr(t.targets[0], "id", "") in ("THEMES", "PAPER")}
    scan(f, tree, {n for t in table.values() for n in ast.walk(t)})
    from . import chrome
    from .selftest_theme import ratio
    light, dark = chrome.THEMES["light"], chrome.THEMES["dark"]
    if one := sorted(set(light) ^ set(dark)):
        return hits + [f"{k!r} is missing in one theme" for k in one]
    num = lambda c: int(c[-6:], 16)
    for theme, t in chrome.THEMES.items():
        hits += [f"{theme} theme: {a} on {b} is only {c:.1f}, needs {want}" for a, backs, want in _PAIRS for b in backs if (c := ratio(num(t[a]), num(t[b]))) < want]
    return hits


def _source_rules() -> tuple[bool, str]:
    """กฎใน docs/LESSONS.md: คำสั่ง PyMuPDF ที่เคยทำไฟล์เสีย ต้องเรียกผ่าน core/pagetree.py เท่านั้น."""
    import ast
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    if not (root / "app.py").exists():
        return True, "skipped (no source files)"
    bad = re.compile(r"\.(insert_pdf|delete_pages?)\((?!\))|\bdoc\.select\(")
    hits = [f"{f.name}:{n}" for f in [root / "app.py", *sorted((root / "core").glob("*.py"))]
            if f.name not in ("pagetree.py", "selftest.py")
            for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1) if bad.search(line)]
    if hits:
        return False, "use insert_pages / select_pages / remove_pages: " + ", ".join(hits)
    listed = (root / "core" / "selftest_gui.py").read_text(encoding="utf-8").split("def all_checks(", 1)[-1].split("return CHECKS", 1)[0]
    lost = [f.stem for f in sorted((root / "core").glob("selftest_*.py")) if f.stem != "selftest_gui" and not re.search(rf"\b{f.stem}\b", listed) and "@check(" in f.read_text(encoding="utf-8")]
    if lost:                                          # ไม่ได้ลงทะเบียน = เทสต์ในไฟล์นั้นไม่ถูกรัน หรือรันซ้ำทุกส่วนในชุดที่แบ่งงาน
        return False, "name the file in selftest_gui.all_checks(): " + ", ".join(lost)
    # apply_redactions() ลบคอมเมนต์/ลิงก์ที่ทับกรอบไปด้วย (ใช้ erase_rects / black_out), remove_rotation() ทิ้งกรอบครอบตัดและวาดช่องฟอร์มใหม่ (ใช้ core/upright.py)
    hits = [f"{f.name}:{n.lineno}" for f in [root / "app.py", *sorted((root / "core").glob("*.py"))] if f.name not in ("pagetree.py", "selftest.py")
            for n in ast.walk(ast.parse(f.read_text(encoding="utf-8")))
            if isinstance(n, ast.Call) and getattr(n.func, "attr", "") in ("apply_redactions", "remove_rotation")]
    if hits:
        return False, "use erase_rects / black_out / upright: " + ", ".join(hits)
    hits = [f"{f.name}:{n.lineno}" for f in [root / "app.py", *sorted((root / "core").glob("*.py"))]      # เขียนทับไฟล์ผู้ใช้ตรงๆ: ไดรฟ์หลุดกลางทาง ไฟล์เดิมเหลือครึ่งเดียว
            for n in ast.walk(ast.parse(f.read_text(encoding="utf-8")))
            if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "save" and any(k.arg in ("garbage", "deflate") for k in n.keywords)]
    if hits:
        return False, "use safefile.put(path, doc.tobytes(...)): " + ", ".join(hits)
    hits = [f"{f.name}:{n}" for f in [root / "app.py", *sorted((root / "core").glob("*.py"))] if not f.name.startswith("selftest") and f.name not in ("annots.py", "clean.py", "textbox.py")
            for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1) if ".delete_annot(" in line]
    if hits:                                                # ลบคอมเมนต์ = คำตอบของคนอื่นใต้คอมเมนต์นั้นหายไปด้วย: แก้ต้องแก้ตัวเดิม
        return False, "delete comments with annots.delete_group(), change them in place with textbox.restyle() / take_over(): " + ", ".join(hits)
    slow = re.compile(r"QPrinterInfo\b|QPrinter\(QPrinter\.HighResolution\)")      # ติดต่อเครื่องพิมพ์ในวงแลนจากเธรดหลัก: หน้าต่างค้างเป็นนาทีเมื่อเครื่องที่แชร์ปิดอยู่
    hits = [f"{f.name}:{n}" for f in [root / "app.py", *sorted((root / "core").glob("*.py"))] if f.name != "printers.py" and not f.name.startswith("selftest")
            for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1) if slow.search(line)]
    if hits:
        return False, "contact printers only through core/printers.py: " + ", ".join(hits)
    hits = [f.name for f in sorted((root / "core").glob("*.py")) if f.name not in ("repair.py", "compare_ui.py") and not f.name.startswith("selftest") and ".needs_pass" in f.read_text(encoding="utf-8")]
    if hits:                                                # อ่าน needs_pass หลังใส่รหัส = กุญแจถอดรหัสหาย หน้าว่างทั้งไฟล์
        return False, "use doc.is_encrypted, never needs_pass after a password: " + ", ".join(hits)
    hits = [f.name for f in sorted((root / "core").glob("*.py")) if f.name not in ("paths.py", "selftest.py") and "__file__" in f.read_text(encoding="utf-8")]
    if hits:
        return False, "the packed program keeps fonts/tessdata next to the .exe, use paths.app_dir(), not __file__: " + ", ".join(hits)
    hits = [f"{f.name}:{n}" for f in [root / "app.py", *sorted((root / "core").glob("*.py"))] if f.name not in ("dialogs.py", "selftest.py")
            for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1) if "getSaveFileName(" in line and ".pdf" in line]
    if hits:
        return False, "a name like 'BL 01.26' may come back without .pdf, use dialogs.ask_pdf_name(): " + ", ".join(hits)
    hits = [f"{f.name}:{n}" for f in [root / "app.py", *sorted((root / "core").glob("*.py"))] if not f.name.startswith("selftest")
            for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1) if re.search(r"\.doc\.tobytes\([^)]*garbage=[2-9]", line)]
    if hits:                                                # จัดเลขวัตถุใหม่ในเอกสารที่เปิดอยู่: รูป/ลายเซ็นที่ใส่หลังจากนั้นเสีย
        return False, "garbage >= 2 renumbers the open document, use keepall.packed(doc): " + ", ".join(hits)
    hits = [f.name for f in [root / "app.py", *sorted((root / "core").glob("*.py"))] if f.name != "i18n.py" and not f.name.startswith("selftest") and "_settings_path(" in f.read_text(encoding="utf-8")]
    if hits:
        return False, "write settings only with i18n.put(): " + ", ".join(hits)
    crash = re.compile(r"aa_level\(\s*(?:9|10)\s*\)")        # MuPDF 1.28 ล้มทั้งโปรแกรมเมื่อวาดแค่บางส่วนของหน้าที่ระดับ 9/10
    hits = [f"{f.name}:{n}" for f in [root / "app.py", *sorted((root / "core").glob("*.py"))] if f.name != "selftest.py"
            for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1) if crash.search(line)]
    if hits:
        return False, "MuPDF crashes at anti-alias level 9/10, use 0-8: " + ", ".join(hits)
    hits = [f"{f.name}:{n.lineno}" for f in [root / "app.py", *sorted((root / "core").glob("*.py"))]      # ทำรูปเทา/CMYK อ่านไม่ได้ และย่อโลโก้ที่ใช้ซ้ำทุกหน้าจนเบลอ
            for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))) if isinstance(n, ast.Attribute) and n.attr == "rewrite_images"]
    if hits:
        return False, "rewrite_images() damages pictures, use core/shrink.py: " + ", ".join(hits)
    hits = [f"{f.name}:{n.lineno}" for f in [root / "app.py", *sorted((root / "core").glob("*.py"))] if not f.name.startswith("selftest") and f.name != "textfix.py"      # ตัวกรองของ MuPDF ทำข้อความขยับ และตัวหนาแบบลากเส้นขอบอ้วน
            for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))) if isinstance(n, ast.Attribute) and n.attr == "clean_contents"
            or isinstance(n, ast.Call) and any(k.arg == "clean" and getattr(k.value, "value", False) for k in n.keywords)]
    if hits:
        return False, "clean=True / clean_contents() moves text and makes drawn bold fat, call textfix.tidy(page) or do not clean: " + ", ".join(hits)
    for f in [root / "app.py", *sorted((root / "core").glob("*.py"))]:
        t = ast.parse(f.read_text(encoding="utf-8")) if not f.name.startswith("selftest") else ast.Module([], [])
        safe = {id(c) for w in ast.walk(t) if isinstance(w, ast.With) and any("strokes_kept" in ast.dump(i) for i in w.items) for c in ast.walk(w)}
        hits += [f"{f.name}:{n.lineno}" for n in ast.walk(t) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") in ("scrub", "apply_redactions", "clean_contents") and id(n) not in safe]
    if hits:
        return False, "scrub() / apply_redactions() only inside 'with textfix.strokes_kept(...)': " + ", ".join(hits)
    hits = [f"{f.name}:{n.lineno}" for f in [root / "app.py", *sorted((root / "core").glob("*.py"))] for n in ast.walk(ast.parse(f.read_text(encoding="utf-8")))      # PySide ทิ้ง context เงียบๆ: คีย์กลายเป็นของทั้งหน้าต่าง
            if isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) == "QShortcut" and len(n.args) > 2 and any(k.arg == "context" for k in n.keywords)]
    if hits:
        return False, "QShortcut(key, parent, function, context=...) ignores the context, write activated=function: " + ", ".join(hits)
    real = []             # เลขบัตรประชาชน/เลขผู้เสียภาษีจริง (เลขท้ายตรงตามสูตร) ห้ามอยู่ในโค้ดหรือเอกสาร: ใช้ 0123456789012 แทน (กฎข้อ 13)
    for f in [root / "app.py", *sorted((root / "core").glob("*.py")), *sorted((root / "tests").glob("*.py")), *sorted(root.glob("*.md")), *sorted((root / "docs").glob("*.md"))]:
        for m in re.finditer(r"(?<![\d.])(?:\d{13}|\d([ -])\d{4}\1\d{5}\1\d\d\1\d)(?![\d.])", f.read_text(encoding="utf-8") if f.exists() else ""):
            d = [int(c) for c in m[0] if c.isdigit()]
            if (11 - sum(k * (13 - i) for i, k in enumerate(d[:12])) % 11) % 10 == d[12]:
                real.append(f.name)
    if real:
        return False, "a real tax / ID number is in: " + ", ".join(real)
    twice = []            # คำแปลซ้ำคนละความหมาย: ตัวหลังทับตัวหน้าเงียบๆ (เคยทำชื่อสี "น้ำเงิน" กลายเป็น Navy ทั้งโปรแกรม)
    for d in ast.walk(ast.parse((root / "core" / "i18n.py").read_text(encoding="utf-8"))):
        if isinstance(d, ast.Dict):
            seen: dict = {}
            twice += [k.value for k, v in zip(d.keys, d.values) if isinstance(k, ast.Constant) and seen.setdefault(k.value, ast.dump(v)) != ast.dump(v)]
    if twice:
        return False, "translated twice with different words in core/i18n.py: " + ", ".join(map(str, twice))
    heavy = re.compile(r"^\s*(?:import|from)\s+(?:numpy|pandas)\b", re.M)      # ถูกตัดออกจากโปรแกรมที่ปล่อย: import แล้วพังบนเครื่องผู้ใช้
    hits = [f.name for f in [root / "app.py", *sorted((root / "core").glob("*.py"))] if heavy.search(f.read_text(encoding="utf-8"))]
    if hits:
        return False, "numpy/pandas are not in the build: " + ", ".join(hits)
    hits = _lessons_rules(root)
    if hits:
        return False, "; ".join(hits[:12])
    hits = _text_rules(root)
    if hits:
        return False, "translate where the text is made, tr(\"…\"), and never touch Qt windows from the translator (LESSONS rule 22): " + "; ".join(hits[:12])
    hits = _colour_rules(root)
    if hits:
        return False, "colours belong in THEMES / PAPER of core/chrome.py, read them with color(name) / paper(name) (LESSONS rule 25): " + "; ".join(hits[:12])
    from .selftest_lessons import untranslated
    left = untranslated(root)
    if left:
        return False, "still Thai in the English version (add to core/i18n.py): " + "; ".join(left[:8])
    app = ast.parse((root / "app.py").read_text(encoding="utf-8"))
    start = next(n for n in app.body if isinstance(n, ast.FunctionDef) and n.name == "main")
    if not any(isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == "sys.excepthook" for n in ast.walk(start)):
        return False, "main() in app.py must set sys.excepthook (otherwise errors on the user's PC are never shown)"
    bat = root / "build_windows.bat"
    if bat.exists():
        raw = bat.read_bytes()
        if not raw.isascii() or raw.count(b"\n") != raw.count(b"\r\n"):
            return False, "build_windows.bat must be plain ASCII with CRLF line ends (cmd.exe closes at once otherwise)"
    return True, "ok"


def _delete_pages_gui() -> tuple[bool, str]:
    """หน้าต่างจริง: วางไฟล์ลงแถบหน้า -> เลือกหน้า -> Delete -> ยืนยัน (ปุ่ม Delete / คลิกเมาส์) -> หน้าต้องหายจากไฟล์และแถบหน้า."""
    import sys
    import tempfile
    import time
    from pathlib import Path
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QPushButton
    main = sys.modules["__main__"]
    if not hasattr(main, "MainWindow"):
        return True, "skipped (not run from app.py)"
    qa = QApplication.instance() or QApplication([])

    def pump(ms):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            qa.processEvents(); time.sleep(0.005)
    got = []
    with tempfile.TemporaryDirectory() as td:
        base, add = Path(td) / "base.pdf", Path(td) / "add.pdf"
        base.write_bytes(_bad_tree(2, "base")); add.write_bytes(_bad_tree(1, "add"))
        for how in ("key", "mouse"):
            for at in (2, 0):
                main.MainWindow.startup_checked = True
                w = main.MainWindow(); w.resize(1200, 760); w.show(); w.load(str(base)); pump(150)
                th = w.thumbs
                th.files_dropped.emit([str(add)], at); pump(150)
                n1 = th.count()
                th.scrollToItem(th.item(at))
                QTest.mouseClick(th.viewport(), Qt.LeftButton, pos=th.visualItemRect(th.item(at)).center()); pump(100)
                popup, asked = [], []

                def answer(left=200):                # รอจนหน้าต่างโผล่จริง (เครื่องช้า): กดก่อน = ไม่มีใครตอบ ค้างตลอดไป
                    box = qa.activeModalWidget()
                    if box is None:
                        return QTimer.singleShot(50, lambda: answer(left - 1)) if left else None
                    asked.append(1)
                    if how == "key":
                        QTest.keyClick(box, Qt.Key_Delete)
                    else:
                        QTest.mouseClick(next(b for b in box.findChildren(QPushButton) if b is not box.defaultButton()), Qt.LeftButton)
                    if box.isVisible():
                        popup.append("popup still open"); box.reject()
                QTimer.singleShot(300, answer)
                QTest.keyClick(th, Qt.Key_Delete); pump(200)
                left = [w.doc[i].get_text().strip() for i in range(w.doc.page_count)]
                popup += [] if len(asked) == 1 else ["no popup"]
                got.append((how, at, n1, th.count(), left, popup))
                if th.selectedItems() or w.focusWidget() is not th or "[" not in w.thumb_count.text():
                    popup.append(f"after delete: focus {type(w.focusWidget()).__name__}, label {w.thumb_count.text()!r}")
                QTimer.singleShot(300, answer)          # กด Delete ซ้ำทันทีโดยไม่คลิกหน้าใหม่ = ลบหน้าที่กำลังดู
                QTest.keyClick(th, Qt.Key_Delete); pump(200)
                if (th.count(), w.doc.page_count) != (1, 1):
                    popup.append(f"second Delete did nothing: {th.count()} pages")
                for st in w._states():
                    st.dirty = False
                w.close(); pump(30)
    return all(g[2:] == (3, 2, ["base1", "base2"], []) for g in got), str(got)


def _text_over_field_gui() -> tuple[bool, str]:
    """ข้อความพิมพ์ทับช่องฟอร์มที่ว่าง: คลิก = แก้ข้อความนั้น (ไม่ใช่ช่องเปล่ามาบัง); รายชื่อช่องในไฟล์ว่าง: คัดลอกหน้าแล้วช่องไม่หาย."""
    import sys
    import tempfile
    import time
    from pathlib import Path
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    main = sys.modules["__main__"]
    if not hasattr(main, "MainWindow"):
        return True, "skipped (not run from app.py)"
    qa = QApplication.instance() or QApplication([])
    d = pymupdf.open(); p = d.new_page()
    for k in range(2):
        w = pymupdf.Widget(); w.field_name, w.field_type = f"f{k}", pymupdf.PDF_WIDGET_TYPE_TEXT
        w.rect = pymupdf.Rect(100, 100 + 60 * k, 300, 122 + 60 * k); p.add_widget(w)
    p.insert_text((106, 116), "1 2345 67890", fontsize=12); p.insert_text((90, 176), "....................", fontsize=12)
    x = d.get_new_xref(); d.update_object(x, "<</Fields[]/DA(/Helv 0 Tf 0 g)>>")      # แบบ Acrobat: /AcroForm เป็นวัตถุแยก
    d.xref_set_key(d.pdf_catalog(), "AcroForm", f"{x} 0 R")
    got = []
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "over.pdf"; f.write_bytes(d.tobytes())
        main.MainWindow.startup_checked = True
        w = main.MainWindow(); w.resize(1200, 760); w.show(); w.load(str(f)); w.set_mode("edittext")
        for k in range(2):
            end = time.monotonic() + 0.3
            while time.monotonic() < end:
                qa.processEvents(); time.sleep(0.005)
            pw = w.viewer.pages[0]
            QTest.mouseClick(pw, Qt.LeftButton, pos=pw.disp_rect(pymupdf.Rect(100, 100 + 60 * k, 300, 122 + 60 * k)).center().toPoint())
            ed = w.viewer.inline
            got.append((type(ed).__name__, ed.text() if ed else None))
            if ed:
                ed.cancel()
        from .pagetree import insert_pages
        for _ in range(2):          # คัดลอกซ้ำ: ต้นทางต้องไม่เสีย
            c = pymupdf.open(); insert_pages(c, w.doc)
            got.append(len(list(c[0].widgets())))
        got.append(w.doc.xref_get_key(x, "Fields")[1].count(" R"))
        for st in w._states():
            st.dirty = False
        w.close()
    return got == [("InlineTextEditor", "1 2345 67890"), ("FieldEditor", ""), 2, 2, 2], str(got)


def run() -> int:
    out = app_dir() / "selftest.txt"
    lines, fails = [], 0
    from . import onscreen
    onscreen.WATCH = False          # จอจำลอง 800x800 เล็กกว่าหน้าต่างที่ทดสอบ (เทสต์แถบชื่อเปิดเอง)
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
        # ซ่อมวรรณยุกต์ที่ OCR อ่านหล่น (ต้องใช้พจนานุกรม+ความถี่คำที่แพ็กมาด้วย) และไม่แตะคำที่ถูกอยู่แล้ว
        from .thaifix import fix_thai
        fx = [fix_thai(t) for t in ("ใบแจ้งหนีเลขที 2569/001", "น้าหนักรวม", "เปิดเป็นแท็บใหม่", "ลบหน้า", "ไม่ใช่แค่ทับสีดำ")]
        ok = fx == ["ใบแจ้งหนี้เลขที่ 2569/001", "น้ำหนักรวม", "เปิดเป็นแท็บใหม่", "ลบหน้า", "ไม่ใช่แค่ทับสีดำ"]
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] thai ocr mark repair: {fx}")
        # โหมดแก้ไขบนหน้าสแกน: OCR อัตโนมัติ -> ย่อหน้าคลิกแก้ได้ทันที (ไม่ต้องกดเมนู)
        from .ocr import is_scanned_page, page_scan_png, ocr_png_lines, add_ocr_layer
        from .textedit import paragraphs_on_page as _pop
        ap = r.doc[0]
        was = is_scanned_page(ap)
        n_ocr = add_ocr_layer(ap, ocr_png_lines(page_scan_png(ap), td, exe))
        aps = [x.text for x in _pop(ap)]
        ok = was and n_ocr > 0 and not is_scanned_page(ap) and any("บริษัท" in t for t in aps)
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] auto ocr in edit mode: {aps}")

        # หน้าผสม: ข้อความจริง + หัวจดหมายที่เป็นรูป -> อ่านเฉพาะรูป ข้อความจริงไม่ซ้ำ และข้อความตามรูปเมื่อย้าย
        from .ocr import image_ocr_targets, ocr_image_lines, lines_clear_of_text, move_image_ocr
        from .objects import render_object
        hd = pymupdf.open(); hp = hd.new_page(width=400, height=60)
        hp.insert_font(fontname="th", fontfile=str(font))
        hp.insert_text((10, 25), "บริษัท ขนส่งไทย จำกัด", fontname="th", fontsize=14)
        hp.insert_text((10, 48), "TAX ID NO. 0123456789012", fontname="th", fontsize=12)
        md = pymupdf.open(); mp = md.new_page()
        mp.insert_image(pymupdf.Rect(50, 40, 450, 100), stream=hp.get_pixmap(dpi=200).tobytes("png"))
        mp.insert_text((60, 200), "Real body text of this letter stays as it is.", fontsize=11)
        got = []
        for ob in image_ocr_targets(mp):
            px = render_object(mp, ob, 300, alpha=False); px.set_origin(0, 0)
            got += ocr_image_lines(px, ob.rect, td, exe)
        add_ocr_layer(mp, lines_clear_of_text(mp, got))
        at0 = mp.search_for("0123456789012")
        move_image_ocr(mp, pymupdf.Rect(50, 40, 450, 100), pymupdf.Rect(50, 340, 450, 400))
        at1 = mp.search_for("0123456789012")
        ok = (len(at0) == 1 and len(at1) == 1 and abs(at1[0].y0 - at0[0].y0 - 300) < 2
              and mp.get_text().count("Real body") == 1)
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] ocr of images on a mixed page: {[g['text'] for g in got]} {at0} {at1}")

        # ช่องฟอร์ม: ฟอนต์/ขนาด/สีที่เลือก อยู่ครบหลังบันทึก, วรรณยุกต์ไม่โดนตัด, ล้างช่องได้, คัดลอกหน้าไปไฟล์อื่นแล้วยังครบ
        from . import formfield as FF, textbox as TBX
        from dataclasses import replace as _rep
        fd = pymupdf.open(); fp = fd.new_page()
        for k, nm in enumerate(("a", "b")):
            fw = pymupdf.Widget(); fw.field_name, fw.field_type = nm, pymupdf.PDF_WIDGET_TYPE_TEXT
            fw.rect = pymupdf.Rect(50, 50 + k * 40, 300, 75 + k * 40); fw.text_fontsize = 0; fp.add_widget(fw)
        xs = [w.xref for w in fd[0].widgets()]
        fst = _rep(TBX.plain(TBX.TBStyle(font_name="Sarabun", font_path=TBX.bundled_font())), size=11, color=(0.85, 0.1, 0.1))
        FF.set_field(fd, 0, xs[0], "ที่นี่ เที่ยง 123", fst); FF.set_field(fd, 0, xs[1], "gone", fst); FF.clear(fd[0], xs[1])
        got = []
        dst = pymupdf.open(); dst.new_page(); dst.insert_pdf(pymupdf.open("pdf", fd.tobytes(garbage=3)), start_at=1)
        for fdoc, pno in ((pymupdf.open("pdf", fd.tobytes(garbage=3)), 0), (dst, 1)):
            fg = fdoc[pno]; fws = list(fg.widgets())
            pm = fg.get_pixmap(dpi=144, clip=fws[0].rect + (0, -4, 0, 4))
            red = [y for y in range(pm.height) if any(pm.pixel(x, y)[0] > 150 > 90 > pm.pixel(x, y)[1] for x in range(pm.width))]
            s0 = FF.style_of(fg, fws[0])
            got.append((fws[0].field_value, fws[1].field_value or "", round(fws[0].text_fontsize, 1), s0.size, "Sarabun" in s0.font_name,
                        bool(red) and red[-1] - red[0] >= 25))
        ok = all(g == ("ที่นี่ เที่ยง 123", "", 11.0, 11, True, True) for g in got)
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] form field font/size/colour: {got}")

        # ตัวหนา/เอียง/ขีดเส้นใต้: ฟอนต์จริง + ฟอนต์ที่สร้างให้, อ่านกลับมาแก้ต่อได้, เอาออกได้
        from . import fontstyle as FST
        from .textedit import BlockEditor, BlockOptions, paragraphs_on_page
        reg = TBX.bundled_font()
        made = FST.synth(open(reg, "rb").read(), True, True)
        bd = pymupdf.open(); bp = bd.new_page()
        bp.insert_font("sb", reg); bp.insert_text((60, 100), "ที่นี่ Total amount 123", fontname="sb", fontsize=14)
        seen = []
        for mark in ((True, True, 2), (False, False, 0)):
            para = next(p for p in paragraphs_on_page(bp) if "Total" in p.text)
            be = BlockEditor(bd, para); be.set_marks(para.text, [mark] * len(para.text))
            be.commit(para.text, BlockOptions(push=False))
            bp = bd[0]; para = next(p for p in paragraphs_on_page(bp) if "Total" in p.text)
            ks, us = para.text_styles()[1], para.underlines()
            seen.append((para.text, all(k[1] for k in ks if k), all(k[2] for k in ks if k), set(us), len(bp.get_drawings())))
        ok = (bool(made) and FST.is_synth(made) and [s[1:] for s in seen] == [(True, True, {2}, 2), (False, False, {0}, 0)]
              and all("ที่นี่" in s[0] and "123" in s[0] for s in seen))
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] bold/italic/underline: {seen}")

        # OCR หลายไฟล์พร้อมกัน (ทุกแท็บ): ผลถูกไฟล์ถูกหน้า, บุ๊กมาร์กอยู่ครบ, ไฟล์ที่มีข้อความแล้วไม่ถูกแตะ
        from .ocr import read_pages, apply_reads
        many = []
        for nums in (("1111", "2222"), ("3333",), None, ("4444",)):
            od = pymupdf.open()
            for num in nums or ("",):
                sd = pymupdf.open(); sp = sd.new_page(width=400, height=200)
                sp.insert_text((30, 60), f"Container number {num}", fontsize=18)
                op = od.new_page(width=400, height=200)
                if nums:
                    op.insert_image(op.rect, stream=sp.get_pixmap(dpi=200).tobytes("png"))
                else:
                    op.insert_text((30, 60), "This page already has real text in it", fontsize=14)
            od.set_toc([[1, "chapter", 1]])
            many.append(od)
        steps = []
        res = read_pages(many, td, exe, progress=lambda *a: steps.append(a[3]) or True)
        chg = [apply_reads(d2, r2) for d2, r2 in zip(many, res)]
        ok = (chg == [[0, 1], [0], [], [0]] and all(d2.get_toc() for d2 in many) and steps == sorted(steps)
              and all(many[a].load_page(b).search_for(t) for a, b, t in ((0, 0, "1111"), (0, 1, "2222"), (1, 0, "3333"), (3, 0, "4444"))))
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] ocr of several files at once: {chg} {[[x.error for x in r2 if x.error] for r2 in res]}")

        # แก้บรรทัดที่เป็นรูป: ตัวเอียง/ตัวหนา/สี ต้องเหมือนต้นฉบับ (อังกฤษ = Arial ของ Windows, ไทย = Sarabun ในโปรแกรม)
        from .textedit import _scan_font_files, BlockEditor as _BE, BlockOptions as _BO
        want, seen = [], []
        for txt, col in (("TAX ID NO. 0123456789012", (0.22, 0.25, 0.24)), ("บริษัท ขนส่งไทย จำกัด 99/1", (0.1, 0.2, 0.6))):
            files = _scan_font_files("บ" in txt)
            for b, it in ((0, 0), (0, 1), (1, 0), (1, 1)):
                sd = pymupdf.open(); sp = sd.new_page(width=400, height=60)
                sp.insert_font(fontname="t", fontfile=files[b][it])
                sp.insert_text((20, 35), txt, fontname="t", fontsize=8, color=col)
                pg = pymupdf.open(); pp = pg.new_page(width=400, height=60)
                pp.insert_image(pp.rect, stream=sp.get_pixmap(dpi=170).tobytes("jpeg", jpg_quality=75))
                k = 300 / 72
                wd = pymupdf.Font(fontfile=files[b][it]).text_length(txt, fontsize=8)
                add_ocr_layer(pp, [{"text": txt, "bbox": (20 * k, 28.5 * k, (20 + wd) * k, 36.5 * k)}])
                ed = _BE(pg, _pop(pp)[0]); f0 = ed.para.first
                r1 = ed.commit(ed.para.text.replace("0", "8").replace("9", "8"), _BO())      # ข้อความต้องเปลี่ยนจริงทั้งสองแบบ (ไม่เปลี่ยน = ไม่แตะไฟล์)
                sty = pg[0].get_text("dict")["blocks"]
                got_font = next((x["font"] for bl in sty for l in bl.get("lines", []) for x in l["spans"]), "")
                want.append((bool(b), bool(it))); seen.append((f0.bold, f0.italic))
                ok = (r1.ok and seen[-1] == want[-1] and max(abs(x - y) for x, y in zip(f0.color, col)) < 0.15
                      and abs(f0.size - 8) < 0.6 and ("Italic" in got_font) == bool(it))
                if not ok:
                    lines.append(f"  style mismatch: {txt} want {want[-1]} got {seen[-1]} color {f0.color} size {f0.size:.2f} font {got_font}")
                    fails += 1
        lines.append(f"[{'PASS' if want == seen else 'FAIL'}] edited image text keeps italic/bold/colour: {seen}")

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

        # ตาราง (เช่น statement ธนาคาร): ทั้งแถวเป็นข้อความชุดเดียว -> ต้องแยกเป็นช่อง แก้ในช่องเดิม ไม่รวมแถว
        t2 = pymupdf.open(); tp = t2.new_page(width=600, height=300)
        for x in (30, 90, 250, 350, 590):
            tp.draw_line((x, 40), (x, 120), color=(0, 0, 0), width=0.5)
        for k, (d_, de, am) in enumerate([("01-04-26", "Transfer Withdrawal", "123.75"), ("02-04-26", "QR Transfer Deposit", "1,250.00")]):
            y = 60 + k * 13
            tp.insert_text((33, y), d_, fontname="helv", fontsize=9)
            tp.insert_text((93, y), de, fontname="helv", fontsize=9)
            tp.insert_text((347 - pymupdf.get_text_length(am, "helv", 9), y), am, fontname="helv", fontsize=9)
        tps = paragraphs_on_page(tp)
        cell = [x for x in tps if x.text == "123.75"]
        rt = BlockEditor(t2, cell[0]).commit("9,123.75", BlockOptions(push=False, fit=True)) if cell else None
        hit = tp.search_for("9,123.75")
        ok = (len(tps) == 6 and all(len(x.lines) == 1 for x in tps) and cell and cell[0].align == "right"
              and rt is not None and rt.ok and hit and abs(hit[0].x1 - 347) < 2 and hit[0].x0 > 250)
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] table cell edit in place: {[x.text for x in tps]}")

        # ภาพสแกน + ข้อความ OCR ล่องหน: แก้แล้วต้องได้สีเดิม (แดง) และทาพื้นทับตัวเดิม • ลากย้าย: ที่เดิมว่าง
        from .ocr import _add_invisible_text
        from .textmove import move_paragraph
        src = pymupdf.open(); sp_ = src.new_page(width=300, height=120)
        sp_.insert_text((20, 40), "TO: BANGKOK PORT", fontname="helv", fontsize=12, color=(0.95, 0.35, 0.38))
        sp_.insert_text((20, 80), "VESSEL ALPHA", fontname="helv", fontsize=12)
        scan = sp_.get_pixmap(dpi=200)
        s2 = pymupdf.open(); s2p = s2.new_page(width=300, height=120)
        s2p.insert_image(s2p.rect, pixmap=scan)
        _add_invisible_text(s2p, [{"text": "TO: BANGKOK PORT", "bbox": (20, 31, 120, 40)},
                                  {"text": "VESSEL ALPHA", "bbox": (20, 71, 102, 80)}], 1.0)
        po = [x for x in paragraphs_on_page(s2p) if x.text.startswith("TO:")]
        ro = BlockEditor(s2, po[0]).commit("TO: BANGKOK PORT - OK", BlockOptions(push=False)) if po else None
        spans = [sp for b in s2p.get_text("dict")["blocks"] for l in b.get("lines", []) for sp in l["spans"]
                 if "OK" in sp["text"]]
        col = spans[0]["color"] if spans else 0
        red = (col >> 16 & 255) > 200 and (col >> 8 & 255) < 150
        pv = [x for x in paragraphs_on_page(s2p) if x.text.startswith("VESSEL")]
        if pv:
            move_paragraph(s2, pv[0], 120, 0)
        old = s2p.get_pixmap(clip=pymupdf.Rect(20, 70, 100, 81), dpi=72)
        blank = min(old.samples) > 200
        moved = s2p.get_pixmap(clip=pymupdf.Rect(140, 70, 220, 81), dpi=72)
        ok = bool(po and ro and ro.ok and red and pv and blank and min(moved.samples) < 120
                  and any(x.text.startswith("VESSEL") and x.bbox.x0 > 130 for x in paragraphs_on_page(s2p)))
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] scanned text edit/move: red={red} blank={blank}")
        # ย้ายข้อความปกติ: ฟอนต์เดิม ที่เดิมว่าง แก้ต่อได้
        m = pymupdf.open(); mp = m.new_page(width=300, height=120)
        mp.insert_text((20, 40), "Move me please", fontname="tiro", fontsize=11)
        pm_ = [x for x in paragraphs_on_page(mp) if x.text == "Move me please"]
        if pm_:
            move_paragraph(m, pm_[0], 0, 50)
        after = [x for x in paragraphs_on_page(mp) if x.text == "Move me please"]
        ok = bool(after and abs(after[0].bbox.y0 - pm_[0].bbox.y0 - 50) < 1 and "Times" in after[0].first.font
                  and not mp.search_for("Move", clip=pymupdf.Rect(0, 25, 300, 45)))
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] move text block: {after and after[0].first.font}")

        # ระบุฟอนต์จากความกว้างตัวอักษร (กรณีชื่อฟอนต์ถูกลบ): Helvetica ต้องจับคู่กับ Arial/Helvetica ได้
        from . import fontdb
        hit = fontdb.identify(pymupdf.Font("helv").buffer, set("The quick brown fox 0123456789"))
        ok = len(fontdb.database()) > 0 and hit is not None and hit[2] < 0.004
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] font identify: {len(fontdb.database())} fonts, match={hit and hit[1]}")

        # ไฟล์แบบ Microsoft Print to PDF: Tf ใหญ่มาก + Tm เล็กมาก -> ต้องแก้ก่อน ไม่งั้น MuPDF ทำระยะ TJ หายตอนแก้ไข
        from .textfix import needs_text_scale_fix, normalize_text_scale
        g = pymupdf.open(); gp = g.new_page(width=400, height=200)
        gp.insert_text((10, 190), ".", fontname="helv", fontsize=1)
        fn = next(f[4] for f in gp.get_fonts())
        x = g.get_new_xref(); g.update_object(x, "<<>>")
        g.update_stream(x, f"BT /{fn} 655.36 Tf 0.0183 0 0 0.0183 40 120 Tm [(Freight) -4000 (Rate) -6000 (USD)] TJ ET "
                           f"0 0 1 rg 300 20 40 20 re f".encode())
        gp.set_contents(x); gp = g.reload_page(gp)
        need = needs_text_scale_fix(gp)
        before = [(w[4], round(w[0], 1)) for w in gp.get_text("words")]
        normalize_text_scale(gp); gp = g.reload_page(gp)
        gp.add_redact_annot(pymupdf.Rect(295, 165, 345, 185)); gp.apply_redactions(images=0, graphics=1, text=0)
        after = [(w[4], round(w[0], 1)) for w in gp.get_text("words")]
        ok = need and before == after and len(before) == 3
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] print-to-pdf text scale: {before} -> {after}")

        # รูปภาพ: ตรายางที่ถูกหั่นเป็นชิ้นเล็ก 120 ชิ้น + ลายเซ็นรูปเดียว -> ต้องเห็นเป็น 2 รูป ย้าย/ย่อได้ ไม่เหลือเศษ
        from .objects import delete_object, image_objects, move_object
        m = pymupdf.open(); mp = m.new_page(width=400, height=300)
        mp.insert_text((40, 40), "Authorized signature", fontname="helv", fontsize=11)
        tile = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 4, 2), False); tile.set_rect(tile.irect, (30, 60, 200))
        for i in range(12):
            for j in range(10):
                mp.insert_image(pymupdf.Rect(200 + i * 4, 100 + j * 2, 204 + i * 4, 102 + j * 2), pixmap=tile)
        sig = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 20), False); sig.set_rect(sig.irect, (20, 20, 120))
        mp.insert_image(pymupdf.Rect(60, 100, 150, 130), pixmap=sig)
        objs = image_objects(mp)
        stamp = max(objs, key=lambda o: len(o.parts))
        mp = move_object(mp, stamp, pymupdf.Rect(220, 200, 316, 240))
        left = [i for i in mp.get_image_info() if pymupdf.Rect(i["bbox"]).intersects(pymupdf.Rect(199, 99, 249, 121))]
        objs2 = image_objects(mp)
        mp = delete_object(mp, min(objs2, key=lambda o: o.rect.x0))
        objs3 = image_objects(mp)
        ok = (len(objs) == 2 and len(stamp.parts) == 120 and not left and len(objs2) == 2 and len(objs3) == 1
              and abs(objs3[0].rect.x0 - 220) < 0.5 and "Authorized signature" in mp.get_text())
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] image move/resize/delete: {len(objs)} objs, "
                                      f"{len(stamp.parts)} tiles, leftover {len(left)}, after delete {len(objs3)}")

        # จัดชั้นรูป: ไว้หลังข้อความ/หน้าข้อความ + กรณีพื้นทึบอยู่ชั้นเดียวกับข้อความ (ต้องไม่ทำให้รูปหายไป)
        from .objects import place_object
        L = pymupdf.open(); lp = L.new_page(width=400, height=200)
        lp.draw_rect(lp.rect, color=None, fill=(1, 1, 1))
        lp.insert_text((50, 100), "BEHIND TEXT TEST", fontname="helv", fontsize=20)
        F = pymupdf.open(); fp = F.new_page(width=400, height=200)
        fp.show_pdf_page(fp.rect, L, 0)  # ทั้งหน้าเป็นกลุ่มเดียว: พื้นขาว + ข้อความ
        blob = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 20), False); blob.set_rect(blob.irect, (40, 90, 220))
        lp.insert_image(pymupdf.Rect(60, 80, 200, 110), pixmap=blob, keep_proportion=False)
        o1 = image_objects(lp)[0]
        lp, r_back = place_object(lp, o1, o1.rect, front=False)
        lp, r_front = place_object(lp, image_objects(lp)[0], o1.rect, front=True)
        fp.insert_image(pymupdf.Rect(60, 80, 200, 110), pixmap=blob, keep_proportion=False)
        fp, r_hid = place_object(fp, image_objects(fp)[0], pymupdf.Rect(60, 80, 200, 110), front=False)
        ok = (o1.layer == "front" and r_back == "back" and r_front == "front" and r_hid == "hidden"
              and len(image_objects(fp)) == 1 and "BEHIND TEXT TEST" in lp.get_text())
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] image layer: {o1.layer} -> {r_back} -> {r_front}, "
                                      f"solid background case: {r_hid}")

        # ตัวอักษรที่เป็นรูป (สแกนแยกชั้น) -> ข้อความจริงที่แก้ได้
        if exe and td:
            from . import scan2text
            from .objects import image_objects as _io
            from .thaitext import insert_text_box as _itb
            tsrc = pymupdf.open(); tp = tsrc.new_page(width=300, height=60)
            sb = (app_dir() / "fonts" / "Sarabun-Bold.ttf").read_bytes()
            _itb(tp, tp.rect, "ค่าขนส่ง 5,700.00", "@font-face{font-family:s;src:url(s.ttf);}"
                 "*{font-family:s;font-size:16px;color:#1f2a55;white-space:pre}", sb, "s.ttf")
            tpix = tp.get_pixmap(clip=pymupdf.Rect(0, 0, 170, 30), dpi=300, alpha=True)
            sd = pymupdf.open(); spg = sd.new_page(width=400, height=200)
            spg.insert_image(pymupdf.Rect(40, 40, 210, 70), pixmap=tpix)
            ot = scan2text.recognize(spg, _io(spg)[0], exe, td)
            spg, sn = scan2text.apply(spg, ot, [x.text for x in ot.segments],
                                      str(app_dir() / "fonts" / "Sarabun-Regular.ttf"), str(app_dir() / "fonts" / "Sarabun-Bold.ttf"))
            stext = spg.get_text()
            ok = "5,700.00" in stext and "ขนส่ง" in stext and not spg.get_image_info() and ot.segments[0].bold
            fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] image text -> editable text: {stext.strip()!r}")

        # ภาษาอังกฤษ: แปลข้อความที่มีตัวแปร/แท็กได้ และสลับภาษาได้
        from . import i18n
        old_lang = i18n.LANG; i18n.LANG = "en"
        try:
            t1 = i18n.tr("[สำเร็จ] ย้าย/ปรับขนาดรูป หน้า 2 → 33×14 มม. (อยู่หลังข้อความ)")
            t2 = i18n.tr("    ไว้หน้าข้อความ (Ctrl+])")
            t3 = i18n.tr("[สำเร็จ] ลบคอมเมนต์ (ขีดฆ่า) หน้า 1")
        finally:
            i18n.LANG = old_lang
        ok = t1 == "[OK] Moved/resized image, page 2 → 33×14 mm (behind text)" and t2 == "    In front of text (Ctrl+])" \
            and i18n.tr("บันทึก") == "บันทึก" \
            and t3 == "[OK] Deleted comment (Strikethrough), page 1"
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] english ui: {t1}")

        # เลือกข้อความ (เคอร์เซอร์ตัว I) + คัดลอก + คอมเมนต์ (ขีดฆ่า + กล่องข้อความภาษาไทย)
        from .textsel import page_text, caret_at, range_sel, sel_text, line_rects
        from .annots import add_freetext, free_spot
        sd = pymupdf.open(); sp = sd.new_page()
        sp.insert_font(fontname="th", fontfile=str(font))
        sp.insert_text((72, 100), "ค่าขนส่ง 5,700.00 บาท", fontname="th", fontsize=16)
        sp.insert_text((72, 130), "ภาษีมูลค่าเพิ่ม 399.00 บาท", fontname="th", fontsize=16)
        ptx = page_text(sp)
        w0 = [w for w in sp.get_text("words") if w[4] == "5,700.00"][0]
        w1 = [w for w in sp.get_text("words") if w[4] == "399.00"][0]
        idx = range_sel(ptx, caret_at(ptx, pymupdf.Point(w0[0] + 0.5, (w0[1] + w0[3]) / 2)),
                        caret_at(ptx, pymupdf.Point(w1[2] - 0.5, (w1[1] + w1[3]) / 2)))
        txt = sel_text(ptx, idx)
        rects = line_rects(ptx, idx)
        sp.add_strikeout_annot([r.quad for r in rects])
        sb = rects[0] | rects[-1]
        box = free_spot([ln.rect for ln in ptx.lines], sp.rect, sb, 120, 30)
        add_freetext(sp, box, "แก้เป็น 6,200.00 บาท", (0, 0, 0))
        sd2 = pymupdf.open("pdf", sd.tobytes())
        ft = [a for a in sd2[0].annots() if a.type[1] == "FreeText"]
        ok = txt == "5,700.00 บาท\nภาษีมูลค่าเพิ่ม 399.00" and len(rects) == 2 and ft \
            and ft[0].info["content"] == "แก้เป็น 6,200.00 บาท" and not any(box.intersects(ln.rect) for ln in ptx.lines)
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] select text + comment box: {txt!r}")
        # ลากย้ายกล่องคอมเมนต์: กล่องย้ายพอดี เส้นชี้ยังชี้ที่ข้อความเดิม ข้อความไทยคงอยู่
        from .annots import annot_items, move_annot
        tip0 = pymupdf.Point(sb.x1, (sb.y0 + sb.y1) / 2)
        ca = add_freetext(sp, pymupdf.Rect(300, 300, 420, 330), "ย้ายได้", (0, 0, 0), (tip0, pymupdf.Point(300, 310)))
        x = move_annot(sp, ca.xref, 40, -20)
        it = next(i for i in annot_items(sp) if i.xref == x)
        ok = abs(it.box.x0 - 340) < 0.5 and abs(it.box.y0 - 280) < 0.5 and it.tip is not None \
            and abs(it.tip.x - tip0.x) < 0.5 and it.content == "ย้ายได้"
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] move comment box: {[round(v) for v in it.box]}")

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
        # หน้าตา (v0.6.34): ไอคอน SVG + แผง 'ทั้งหมด' สร้างได้ในตัว exe
        from PySide6.QtGui import QAction
        from . import chrome
        ic = chrome.icon("draw"); css = chrome.qss()
        at = chrome.AllTools(None, [[("ทดสอบ", [QAction("แก้ข้อความ", _app)])]])
        ok = (not ic.isNull() and not ic.pixmap(22, 22).isNull() and "toolGroup" in css and len(at.chips) == 1)
        fails += not ok
        lines.append(f"[{'PASS' if ok else 'FAIL'}] ui chrome: icon={not ic.isNull()} chips={len(at.chips)}")
        # ย่อหน้าที่มีตัวหนายาวกลางบรรทัด (v0.6.36): รวมเป็นย่อหน้าเดียว + ตัวหนาไม่หายเมื่ออ่านรูปแบบซ้ำ/แก้ไข
        from .textedit import BlockEditor, BlockOptions, paragraphs_on_page
        bf = app_dir() / "fonts" / "Sarabun-Bold.ttf"
        mb = pymupdf.open(); mp = mb.new_page(width=420, height=200)
        mp.insert_font(fontname="r", fontfile=str(font)); mp.insert_font(fontname="b", fontfile=str(bf))
        fr, fbd = pymupdf.Font(fontfile=str(font)), pymupdf.Font(fontfile=str(bf))
        x = 40; segs = [("r", "แจ้งว่า "), ("b", "บริษัท ตัวอย่าง ชิปปิ้ง (ประเทศไทย) จำกัด"), ("r", " จะเริ่ม")]
        for fn, t in segs:
            mp.insert_text((x, 60), t, fontname=fn, fontsize=11); x += (fr if fn == "r" else fbd).text_length(t, fontsize=11)
        mp.insert_text((40, 76), "ดำเนินการในวันที่ 1 ธันวาคม 2569", fontname="r", fontsize=11)
        mb = pymupdf.open("pdf", mb.tobytes())
        mps = [p_ for p_ in paragraphs_on_page(mb[0]) if p_.text.startswith("แจ้งว่า")]
        n_bold = []
        if mps:
            for _ in range(3):
                n_bold.append(sum(1 for k in mps[0].text_styles()[1] if k and k[1]))
            BlockEditor(mb, mps[0]).commit(mps[0].text + " ทดสอบ", BlockOptions())
        bold_after = any("Bold" in s_["font"] for b_ in mb[0].get_text("dict")["blocks"] for l_ in b_.get("lines", [])
                         for s_ in l_["spans"])
        ok = bool(mps) and len(mps[0].lines) == 2 and len(set(n_bold)) == 1 and n_bold[0] > 20 and bold_after
        fails += not ok
        lines.append(f"[{'PASS' if ok else 'FAIL'}] mixed-bold paragraph: lines={len(mps[0].lines) if mps else 0} "
                     f"bold chars={n_bold} kept after edit={bold_after}")

        # กล่องข้อความคอมเมนต์ (v0.6.37): ฟอนต์/ขนาด/เส้นกรอบ/พื้นหลัง เก็บใน /PDFThaiTB, ย้ายได้, รูปแบบคงอยู่หลังบันทึก
        from . import textbox as TBX
        from .annots import move_annot
        tdoc = pymupdf.open(); tpg = tdoc.new_page(width=400, height=300)
        tst = TBX.TBStyle(font_name="Sarabun", font_path=str(font), size=14, border=(0.85, 0.35, 0), bw=2, fill=(1, 0.98, 0.8))
        ta = TBX.add_textbox(tpg, pymupdf.Rect(50, 50, 250, 50), "TEST Comment Text\nบรรทัดที่สอง ภาษาไทย", tst)
        tx = ta.xref; h1 = ta.rect.height; del ta
        tx = TBX.restyle(tpg, tx, st=TBX.with_changes(tst, fill=None, size=12))
        tx = move_annot(tpg, tx, 30, 40)
        tx2 = TBX.restyle(tpg, tx, st=TBX.with_changes(tst, border=None), min_h=90)   # กรอบโปร่งใส + ลากสูงไว้
        tsz = [a_ for a_ in tpg.annots() if a_.xref == tx2][0].rect
        tok2 = TBX.get_min_h(tdoc, tx2) == 90 and abs(tsz.height - 90) < 0.6 and not TBX.has_border(TBX.get_style(tdoc, tx2))
        tx3 = TBX.restyle(tpg, tx2, rect=pymupdf.Rect(tsz.x0, tsz.y0, tsz.x0 + 120, tsz.y1))   # กว้างอย่างเดียว: สูงคงเดิม
        tsz3 = [a_ for a_ in tpg.annots() if a_.xref == tx3][0].rect
        tok2 = tok2 and abs(tsz3.width - 120) < 0.6 and abs(tsz3.height - 90) < 0.6
        fails += not tok2
        lines.append(f"[{'PASS' if tok2 else 'FAIL'}] text box resize + transparent border: {tuple(round(v) for v in tsz3)}")
        tx = TBX.restyle(tpg, tx3, st=TBX.with_changes(tst, fill=None, size=12), rect=pymupdf.Rect(tsz.x0, tsz.y0, tsz.x0 + 200, tsz.y0), min_h=0)
        tdoc = pymupdf.open("pdf", tdoc.tobytes()); tpg = tdoc[0]
        tas = [a_ for a_ in tpg.annots() or [] if a_.xref == tx]
        tsty = TBX.get_style(tdoc, tx)
        trect = pymupdf.Rect(tas[0].rect) if tas else pymupdf.Rect()
        tpix = tpg.get_pixmap(clip=trect, dpi=72)
        tdark = sum(1 for i in range(0, len(tpix.samples), 3) if tpix.samples[i] < 120)
        ttext = tpg.get_text("text", clip=trect + (-2, -2, 2, 2))
        ok = (bool(tas) and tsty is not None and tsty.size == 12 and tsty.fill is None and tsty.bw == 2
              and abs(trect.x0 - 80) < 0.5 and abs(trect.y0 - 90) < 0.5 and h1 > 30 and tdark > 50
              and "ภาษาไทย" in tas[0].info.get("content", ""))
        fails += not ok
        lines.append(f"[{'PASS' if ok else 'FAIL'}] comment text box: rect={tuple(round(v) for v in trect)} "
                     f"style={tsty.size if tsty else None}pt bw={tsty.bw if tsty else None} dark px={tdark}")
        # แทรกรูป + ลดความละเอียด (v0.6.40): ขนาดบนกระดาษคงเดิม, พิกเซลลดตาม dpi, รูปทึบ = JPEG
        from .objects import effective_dpi, image_objects, paste_image, resample_object
        idoc = pymupdf.open(); ipg = idoc.new_page(width=400, height=400)
        grad = pymupdf.Pixmap(pymupdf.csRGB, 600, 300, bytes((x * 255 // 600) for _ in range(300) for x in range(600) for _c in range(3)), False)
        ipg = paste_image(ipg, grad.tobytes("png"), pymupdf.Rect(50, 50, 194, 122))   # 600 px / 2 นิ้ว = 300 dpi
        io = image_objects(ipg)[0]; d0 = effective_dpi(ipg, io)
        ipg, nbytes = resample_object(ipg, io, 150)
        io2 = image_objects(ipg)[0]; d1 = effective_dpi(ipg, io2)
        iok = (abs(d0 - 300) < 2 and d1 is not None and abs(d1 - 150) < 3 and max(abs(a_ - b_) for a_, b_ in zip(io2.rect, io.rect)) < 1
               and idoc.xref_get_key(io2.xref, "Filter")[1] == "/DCTDecode")
        fails += not iok
        lines.append(f"[{'PASS' if iok else 'FAIL'}] image insert + resample: {d0:.0f} -> {d1:.0f} dpi, {nbytes} bytes")
        # แท็บในกล่องข้อความ (v0.6.44): ตอนวาดจริงต้องหยุดที่ระยะแท็บเดียวกับตอนพิมพ์ (ไม่ยุบเหลือ 1 ช่อง)
        kdoc = pymupdf.open(); kpg = kdoc.new_page()
        kst = TBX.with_changes(TBX.load_default(), size=12, border=None, bw=0)
        TBX.add_textbox(kpg, pymupdf.Rect(50, 50, 450, 60), "Freight\t\tUSD 1\nInsurance\t\tUSD 2", kst)
        kdoc = pymupdf.open("pdf", kdoc.tobytes())
        kws = [w_ for w_ in kdoc[0].get_text("words") if w_[4] == "USD"]
        kx0 = 50 + TBX.inner(kst)
        kok = len(kws) == 2 and all(abs((w_[0] - kx0) - n * TBX.TAB) < 1.5 for w_, n in zip(kws, (3, 3)))
        fails += not kok
        lines.append(f"[{'PASS' if kok else 'FAIL'}] text box tab stops: USD at {[round(w_[0] - kx0, 1) for w_ in kws]} pt (want {3 * TBX.TAB:g})")
        # เพิ่มข้อความลงหน้า (v0.6.49): แท็บตรงจุดหยุด, ทั้งบรรทัดเป็นกล่องเดียว (โหมดแก้ไขย้าย/ลบได้ทั้งบรรทัด), ลบกล่องได้
        from .textedit import paragraphs_on_page
        from .textmove import delete_paragraph
        adoc = pymupdf.open(); apg = adoc.new_page()
        ast = TBX.with_changes(TBX.load_default("addtext"), size=12)
        TBX.add_page_text(apg, pymupdf.Rect(60, 60, 300, 80), "Freight\t\tUSD 1\nInsurance\t\tUSD 2", ast, wrap=False)
        apg.insert_text((60, 300), "keep me", fontsize=12)
        ax0 = 60 + TBX.inner(ast)
        aus = [c_["origin"][0] - ax0 for b_ in apg.get_text("rawdict")["blocks"] for l_ in b_.get("lines", [])
               for s_ in l_["spans"] for c_ in s_["chars"] if c_["c"] == "U"]
        aps = paragraphs_on_page(adoc[0])
        aone = [pa_ for pa_ in aps if "Freight" in pa_.text]
        aok = len(aus) == 2 and all(abs(u_ - 3 * TBX.TAB) < 2.0 for u_ in aus) and len(aone) == 1 and "USD 1" in aone[0].text.replace("\xa0", " ")   # Tahoma: ช่องว่างอ่านกลับเป็น NBSP
        _f = pymupdf.Font(fontfile=ast.usable_font())
        adiag = (f" | paras={[pa_.text for pa_ in aps]!r} | units="
                 f"{[(hex(ord(c_)), _f.has_glyph(ord(c_)), round(_f.text_length(c_, fontsize=12), 2)) for c_ in ' \u2007\u2002\u2004\u2005\u2006\u2009\u200a']}"
                 f" | exp={sorted(set(hex(ord(c_)) for c_ in TBX.expand_tabs('Freight\t\tUSD 1', ast) if not c_.isalnum()))}")
        if aok:
            l0 = aone[0].lines[0]
            fch = next((c_ for b_ in apg.get_text("rawdict")["blocks"] for l_ in b_.get("lines", []) for s_ in l_["spans"]
                        for c_ in s_["chars"] if c_["c"] == "F"), None)
            adiag = (f" | line0 size={l0.size:.2f} origin={tuple(round(v_, 1) for v_ in l0.origin)} "
                     f"spans={[tuple(round(v_, 1) for v_ in r_) for r_ in l0.span_bboxes]} "
                     f"F bbox={fch and tuple(round(v_, 1) for v_ in fch['bbox'])}")
            delete_paragraph(adoc, aone[0])
            left = adoc[0].get_text()
            aok = "Freight" not in left and "USD" not in left and "keep me" in left
            adiag += f" | left={left!r}"
        fails += not aok
        lines.append(f"[{'PASS' if aok else 'FAIL'}] add text to page: {ast.font_name}, USD at {[round(u_, 1) for u_ in aus]} pt, "
                     f"one box={len(aone) == 1}, delete box ok={aok}" + ("" if aok else adiag))
        ok, diag = _source_rules()
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] source rules: {diag}")
        ok, diag = _text_over_field_gui()
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] click text typed over an empty form field: {diag}")
        ok, diag = _delete_pages_gui()
        fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] drop a PDF on the page list, then delete it (key / mouse): {diag}")
        from .selftest_gui import run_all
        for name, ok, diag in run_all():
            fails += not ok; lines.append(f"[{'PASS' if ok else 'FAIL'}] {name}: {diag}")
    except Exception as e:
        import traceback
        fails += 1; lines.append("[FAIL] exception\n" + traceback.format_exc())
    lines.insert(0, "RESULT: " + ("PASS" if fails == 0 else f"FAIL ({fails})"))
    out.write_text("\n".join(lines), encoding="utf-8")
    return 0 if fails == 0 else 1
