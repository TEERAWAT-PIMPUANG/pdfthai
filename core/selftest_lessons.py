"""ทดสอบบทเรียนเก่าใน docs/LESSONS.md ที่เคยไม่มีอะไรเฝ้า (ลองเอาบั๊กเดิมใส่กลับแล้วเทสต์ชุดอื่นไม่ล้ม).
ข้อมูลสมมติเท่านั้น. ลงทะเบียนต่อท้าย core/selftest_gui.py
"""
from __future__ import annotations

import ast
import re

import pymupdf

from . import textedit as T
from .i18n import tr
from .selftest_gui import check, latin_font, sarabun, scan_doc
from .selftest_text import _bold, _kind, _lines, _norm, _para, _sheet, _zoom


# ---------------------------------------------------------------- คำแปล (โหมด English): ใช้จาก core/selftest.py _source_rules()
NOT_SHOWN = {"ภาษา / Language", "ภาษาไทย", "ทดสอบ", "ปี่กู", "กีกู",                       # ชื่อภาษา / ข้อความวัดขนาด
             "ต้องเปิดโปรแกรมใหม่เพื่อเปลี่ยนภาษา — เปิดใหม่เลยไหม?\nRestart PDFThai now to change the language?",      # ตั้งใจให้เห็นสองภาษา
             "เอกสาร PDF (PDFThai)", "โปรแกรมอ่าน-แก้ไข PDF ภาษาไทย", "OCR แล้ว", " หน้าถัดไป "}                 # ทะเบียน Windows / ใช้นับในโค้ด
PIECES = {      # ชิ้นส่วนของข้อความที่ยาวกว่า -> ข้อความเต็มตามที่ขึ้นจอจริง (ตรวจทั้งข้อความ)
    " (ตั้งไว้: {}ข้อความ เมื่อย้ายไปทับ)": (" (ตั้งไว้: หน้าข้อความ เมื่อย้ายไปทับ)", " (ตั้งไว้: หลังข้อความ เมื่อย้ายไปทับ)"),
    'ย้าย{} หน้า {}: "{}" ({}, {} มม.)': ('ย้ายข้อความ หน้า 3: "abc" (+12, -5 มม.)', 'ย้ายข้อความจากภาพสแกน หน้า 3: "abc" (+12, -5 มม.)'),
    'ลบ{} หน้า {}: "{}{}" (Ctrl+Z = คืน)': ('ลบข้อความ หน้า 3: "abc…" (Ctrl+Z = คืน)', 'ลบข้อความจากภาพสแกน หน้า 3: "abc" (Ctrl+Z = คืน)'),
    "{} {} ขั้น": ("เลิกทำ 3 ขั้น", "ทำซ้ำ 3 ขั้น"), "วาง {} หน้า": ("วาง 2 หน้า ก่อนหน้า 3",),
    "{} ก่อนหน้า {}": ("วาง 2 หน้า ก่อนหน้า 3",), "{} หลังหน้า {}": ("วาง 2 หน้า หลังหน้า 3",),
    "ขีดฆ่า '{}' + ": ("คอมเมนต์ หน้า 2: ขีดฆ่า 'abc' + \"note\"",),
    " • ขนาด {} pt": ("แก้ข้อความ หน้า 3: 'ab' → 'cd' (2 บรรทัด • ขนาด 12.0 pt)",), " • {}/{} ตัวอักษร": ("name1 • หน้า 2 • 3/10 ตัวอักษร", "ช่องฟอร์ม • หน้า 2 • 3/10 ตัวอักษร"),
    "{} หน้า {}: {}×{} มม.": ("วางรูป หน้า 1: 20×30 มม.", "แทรกรูป หน้า 1: 20×30 มม."), " ({} รูป)": ("วางรูป หน้า 1: 20×30 มม. (3 รูป)", "แทรกรูป หน้า 1: 20×30 มม. (3 รูป)"),
    "ปรับความละเอียดรูป หน้า {} เป็น {} dpi": ("ปรับความละเอียดรูป หน้า 3 เป็น 150 dpi (900 KB → 120 KB)", "ปรับความละเอียดรูป หน้า 3 เป็น 150 dpi (120 KB)"),
    "เปลี่ยนรูปแบบกล่องข้อความ หน้า {}: {} {} pt, เส้นกรอบ {} {} pt, พื้น {}": ("เปลี่ยนรูปแบบกล่องข้อความ หน้า 2: Arial 12 pt, เส้นกรอบ แดง 1 pt, พื้น ไม่มีพื้น (โปร่งใส)",
                                                                  "เปลี่ยนรูปแบบกล่องข้อความ หน้า 2: Arial 12 pt, เส้นกรอบ ไม่มี 0 pt, พื้น ขาว"),
    "หน้า {} • {} วินาที": ("หน้า 1/4 • 12 วินาที",), "ไฟล์ {}/{}: {} • หน้า {} • {} วินาที": ("ไฟล์ 1/3: a.pdf • หน้า 1/4 • 12 วินาที",),
    "[ไฟล์เสีย] {} — ยังไม่ได้บันทึก": ("[ไฟล์เสีย] กู้ได้ 3 จาก 5 หน้า — ยังไม่ได้บันทึก", "[ไฟล์เสีย] กู้ได้ 3 หน้า ไม่รู้ว่าเดิมมีกี่หน้า — ยังไม่ได้บันทึก"),
    "ฟอนต์ ({}): ": ("ฟอนต์ (3): Arial, Tahoma …",), " — ไฟล์ใหม่ไม่มีรหัสผ่าน": ("แยกหน้า 1-3 ไปที่ x.pdf — ไฟล์ใหม่ไม่มีรหัสผ่าน",),
    "เปิดไม่ได้": ("ข้ามไฟล์ a.pdf: เปิดไม่ได้",), " — หน้า {} เป็นภาพ ให้ทำ OCR ก่อน": ("ไม่พบ 'abc' — หน้า 2-3 เป็นภาพ ให้ทำ OCR ก่อน",),
    "{} '{}' หน้า {} — Enter = จุดถัดไป": ("[พบ 3 แห่ง] 'abc' หน้า 1-3 — Enter = จุดถัดไป", "[พบ 3 แห่ง + บางส่วน 2] 'abc' หน้า 1-3 — Enter = จุดถัดไป"),
    " • เจอแค่ในเลข/คำที่ยาวกว่า": ("[พบแค่บางส่วน 2 แห่ง] 'abc' หน้า 1 — Enter = จุดถัดไป • เจอแค่ในเลข/คำที่ยาวกว่า",),
    "เดิม": ("อ่านข้อความไฟล์เดิม หน้า 1/3", "อ่าน OCR ไฟล์เดิม หน้า 1 (1/3)"), "ใหม่": ("อ่านข้อความไฟล์ใหม่ หน้า 1/3", "อ่าน OCR ไฟล์ใหม่ หน้า 1 (1/3)"),
    "อ่านข้อความไฟล์{} หน้า {}/{}": ("อ่านข้อความไฟล์เดิม หน้า 1/3", "อ่านข้อความไฟล์ใหม่ หน้า 1/3"), "อ่าน OCR ไฟล์{} หน้า {} ({}/{})": ("อ่าน OCR ไฟล์ใหม่ หน้า 1 (1/3)", "อ่าน OCR ไฟล์เดิม หน้า 1 (1/3)"),
    "[OCR] ไฟล์{} หน้า {} เป็นภาพสแกน ตัวอ่านอาจผิด — ดูภาพประกอบด้วย": tuple(f"[OCR] ไฟล์{n} หน้า 1, 2 … เป็นภาพสแกน ตัวอ่านอาจผิด — ดูภาพประกอบด้วย" for n in ("เดิม", "ใหม่")),
    "[อ่านไม่ได้] ไฟล์{} หน้า {} เป็นภาพที่ไม่มีข้อความให้เทียบ": tuple(f"[อ่านไม่ได้] ไฟล์{n} หน้า 1 เป็นภาพที่ไม่มีข้อความให้เทียบ" for n in ("เดิม", "ใหม่")),
    "ข้อความจากภาพสแกน": ("ข้อความจากภาพสแกน หน้า 3",), "ย่อหน้า": ("ย่อหน้า หน้า 3",), "[ฟอนต์แทน] ": ("[ฟอนต์แทน] ฟอนต์: Arial",),
    "{}ฟอนต์: {}": ("[ฟอนต์แทน] ฟอนต์: Arial", "ฟอนต์: Arial"), "{}ฟอนต์: {} • ย่อเหลือ {} pt": ("[ฟอนต์แทน] ฟอนต์: Arial • ย่อเหลือ 9.5 pt", "ฟอนต์: Arial • ย่อเหลือ 9.5 pt"),
    "OCR แล้ว ({} ตัวอักษร)": ("หน้า 1: OCR แล้ว (30 ตัวอักษร)",), "มีข้อความอยู่แล้ว — อ่านเพิ่มจากรูป {} บรรทัด": ("หน้า 1: มีข้อความอยู่แล้ว — อ่านเพิ่มจากรูป 3 บรรทัด",),
    "OCR ล้มเหลว ({}) — คงหน้าเดิมไว้": ("หน้า 1: OCR ล้มเหลว (อ่านหน้าไม่ได้) — คงหน้าเดิมไว้", "หน้า 1: OCR ล้มเหลว (หยุดอ่านแล้ว) — คงหน้าเดิมไว้"),
    "มีข้อความอยู่แล้ว — ข้าม": ("หน้า 1: มีข้อความอยู่แล้ว — ข้าม",), " (มากับโปรแกรม)": ("Sarabun (มากับโปรแกรม)",),
    "หนา": ("Arial (ตัวหนา)", "Arial (ตัวหนา เอียง)"), "เอียง": ("Arial (ตัวเอียง)",), "ปกติ": ("Arial (ตัวปกติ)",), "{} (ตัว{})": ("Arial (ตัวหนา)", "Arial (ตัวเอียง)", "Arial (ตัวหนา เอียง)", "Arial (ตัวปกติ)"),
    "{} (สร้างตัว{}จากฟอนต์เดิม)": tuple(f"Arial (สร้างตัว{n}จากฟอนต์เดิม)" for n in ("หนา", "เอียง", "หนา เอียง")),
    "{} (แทนตัว{}ของ {})": tuple(f"Sarabun Bold (แทนตัว{n}ของ Arial)" for n in ("หนา", "เอียง", "หนา เอียง", "ปกติ")),
    " ปรับขนาด {} ให้กว้างเท่าเดิม": ("Sarabun (แทน Arial — ไม่มีในเครื่อง) ปรับขนาด 92% ให้กว้างเท่าเดิม", "Helvetica (แทน Arial — ไม่มีในเครื่อง) ปรับขนาด 92% ให้กว้างเท่าเดิม"),
    " (ไทย {})": ("Arial.ttf (ฟอนต์ในเครื่อง) + Sarabun เฉพาะคำไทย (ไทย 95%)",),
}


def _thai_texts(tree) -> dict:
    """{ข้อความไทยในโค้ด: บรรทัด} — f-string เป็นแม่แบบ {} ไม่นับ docstring."""
    skip = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.ClassDef, ast.Module)) and n.body
            and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    skip |= {id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in n.values}
    out: dict = {}
    for n in ast.walk(tree):
        if id(n) in skip:
            continue
        s = "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in n.values) if isinstance(n, ast.JoinedStr) else n.value if isinstance(n, ast.Constant) else None
        if isinstance(s, str) and re.search("[ก-ฮ].*[ก-ฮ]", s, re.S) and "ก-" not in s:        # มีคำไทยจริง ไม่ใช่สระตัวเดียวหรือชุดอักขระของ regex
            out.setdefault(s, n.lineno)
    return out


def untranslated(root) -> list[str]:
    """ข้อความในโค้ดที่โหมด English ยังขึ้นเป็นไทย -> เพิ่มใน core/i18n.py (ชิ้นส่วนที่ต่อกับข้อความอื่น: ใส่ข้อความเต็มใน PIECES)."""
    from . import i18n
    left, lang = [], i18n.LANG
    i18n.LANG = "en"
    try:
        for f in [root / "app.py", *sorted((root / "core").glob("*.py"))]:
            if f.name.startswith("selftest") or f.name in ("i18n.py", "thaitext.py", "thaifix.py", "thaimarks.py"):
                continue
            for s, line in _thai_texts(ast.parse(f.read_text(encoding="utf-8"))).items():
                tries = [[w] for w in PIECES[s]] if s in PIECES else [[s.replace("{}", v).replace("%d", v).replace("%s", v) for v in ("5", "x")]]
                left += [f"{f.name}:{line} {t[0]!r}" for t in tries if s not in NOT_SHOWN and all(re.search("[ก-ฮ]", i18n.tr(x)) for x in t)]
    finally:
        i18n.LANG = lang
    return left


def _dark(p, r, limit=140, zoom=3) -> int:
    """จำนวนจุดหมึกเข้มในกรอบ r."""
    px = p.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=r, colorspace=pymupdf.csGRAY)
    return sum(v < limit for v in px.samples)



@check("version numbers: 1.0.0 is newer than every 0.6 version, 1.0.10 is newer than 1.0.9; a fix that is not written down in LESSONS is found in both series")
def _(b):
    from .selftest import _unwritten
    from .updater import parse_version as pv
    order = ["0.6.9", "v0.6.101", "0.6.999", "v1.0.0", "1.0.1", "1.0.9", "v1.0.10", "1.1.0", "2.0.0"]
    bad = [(x, y) for x, y in zip(order, order[1:]) if not pv(x) < pv(y)] + [pv("v1.0.0")] * (pv("v1.0.0") != pv("1.0.0"))
    fix = "\u0e41\u0e01\u0e49: "                                 # 'แก้:' หนึ่งข้อ = หนึ่งแถว
    for v, far in (("1.0.3", "0.6.3"), ("0.6.101", "1.0.101"), ("1.2.7", "1.0.7")):
        log, s = f"| v{v} | {fix}one \u2022 {fix}two |", v.rsplit(".", 1)
        row = lambda x: f"| {x} [n] | text |\n"
        got = [len(_unwritten(log, t)) for t in ("", row(v), row(v) * 2, row(f"{s[0]}.{int(s[1]) - 1}\u2013{int(s[1]) + 1}") + row(v), row(far) * 2)]
        bad += [(v, got)] * (got != [1, 1, 0, 0, 1])
    return not bad, str(bad or "ok")

@check("page text is told apart from comment boxes and form fields; table cells stay separate; a line drawn through a word does not split it")
def _(b):
    d, p = _sheet(); put = lambda x, y, t, f="ar": p.insert_text((x, y), t, fontname=f, fontsize=11)
    put(60, 80, "Page words here"); p.add_freetext_annot((60, 100, 200, 120), "BOXWORDS", fontsize=11).update()
    w = pymupdf.Widget(); w.field_name, w.field_type, w.rect, w.field_value = "a", pymupdf.PDF_WIDGET_TYPE_TEXT, pymupdf.Rect(60, 130, 200, 148), "FIELDWORDS"; p.add_widget(w)
    f = pymupdf.Font(fontfile=latin_font()); x = 60
    for t in ("120", "CTNS", "4,500"):                        # ช่องตารางแคบ: ห่างกันนิดเดียว คั่นด้วยเส้นตั้ง
        put(x, 180, t); x += f.text_length(t, 11) + 3; p.draw_line((x, 168), (x, 184), width=0.5); x += 3
    p.draw_line((60, 168), (x, 168), width=0.5); p.draw_line((60, 184), (x, 184), width=0.5)
    put(60, 230, "Overflowing"); cut = 60 + f.text_length("Overfl", 11); p.draw_line((cut, 215), (cut, 240), width=0.5)      # ข้อความล้นช่อง เส้นตารางพาดกลางคำ
    d = pymupdf.open("pdf", d.tobytes()); got = [_norm(q.text) for q in T.paragraphs_on_page(d[0])]
    return got == ["Page words here", "120", "CTNS", "4,500", "Overflowing"], str(got)


def _nameless(file: str, text: str, blank: str, size=14) -> pymupdf.Document:
    """ฟอนต์ฝังที่ชื่อหาย (แบบ Microsoft Print to PDF) และตัวอักษร blank ถูกตัดย่อ: ยังมีรหัสแต่รูปว่าง."""
    import io
    from fontTools.ttLib import TTFont
    from fontTools.ttLib.tables._g_l_y_f import Glyph
    f = TTFont(file); cmap, buf = f.getBestCmap(), io.BytesIO()
    for c in blank:
        g = Glyph(); g.numberOfContours = 0; f["glyf"][cmap[ord(c)]] = g
    f.save(buf); d = pymupdf.open(); p = d.new_page(width=400, height=200); p.insert_font("f", fontbuffer=buf.getvalue()); p.insert_text((60, 100), text, fontname="f", fontsize=size)
    d = pymupdf.open("pdf", d.tobytes())
    for x in range(1, d.xref_length()):
        for k in ("BaseFont", "FontName"):
            if k in d.xref_get_keys(x):
                d.xref_set_key(x, k, "/CIDFont+F1")
    return pymupdf.open("pdf", d.tobytes())


@check("edit text: letters missing from the file's own font are drawn (never blank), in the same family and weight even when the font has lost its name")
def _(b):
    from . import fontdb
    idx, text, out, bad = fontdb.by_name(), "Rate 100 per ton of steel", [], []
    mono = next((idx[n] for n in ("couriernewbold", "courbd", "liberationmonobold") if n in idx), _bold())         # ตัวหนากว้างเท่าตัวธรรมดา: แยกได้ด้วยความหนาเท่านั้น
    for name, file, lost in (("regular", latin_font(), False), ("bold", _bold(), False), ("regular", latin_font(), True), ("bold", _bold(), True), ("typewriter bold", mono, True)):
        if lost:
            d = _nameless(file, text, "279USD")
        else:
            d = pymupdf.open(); p = d.new_page(width=400, height=200); p.insert_font("f", file); p.insert_text((60, 100), text, fontname="f", fontsize=14); d.subset_fonts(); d = pymupdf.open("pdf", d.tobytes(garbage=3))
        pa = T.paragraphs_on_page(d[0])[0]; r = T.BlockEditor(d, pa).commit(_norm(pa.text).replace("100", "279 USD"), T.BlockOptions()); hit = d[0].search_for("279")
        want = pymupdf.Font(fontfile=file).text_length("279", 14); e = pymupdf.open(); q = e.new_page(width=400, height=200); q.insert_font("f", file); q.insert_text((60, 100), "279", fontname="f", fontsize=14)
        full = _dark(q, (58, 86, 60 + want + 2, 104)); ink = _dark(d[0], hit[0] + (-1, 0, 1, 0)) if hit else 0        # หมึกที่ควรได้ / ที่ได้จริง
        out.append(f"{name}{' without name' if lost else ''}: {r.font_label[:60]!r} ink {ink}/{full}")
        if not r.ok or not hit or abs(hit[0].width - want) > 1.2 or not 0.93 < ink / full < 1.07 or r.font_kind != "system":
            bad.append(out[-1])
    return not bad, "; ".join(bad or out)


@check("edit box tells in words: another font is used, text lies over what is below, text runs off the paper; the real result shows by itself while typing")
def _(b):
    d, word = _kind("3 lines"); w = b.win(d, mode="edittext", size=(1000, 800)); v = w.viewer; _zoom(b, v); out = {}
    w._start_inline(0, _para(w.doc[0], word)); ie = v.inline; ie.edit.insertPlainText(" now")
    out["shown by itself"] = b.until(lambda: ie.status.text().startswith("[พอดี]"), 5) and ie.result is not None and not ie.layers
    ie.ck_push.setChecked(False); ie.edit.insertPlainText(" Every box is packed and sealed." * 14); ie.timer.stop(); ie._preview(); out["over what is below"] = "[เตือน: ทับเนื้อหาด้านล่าง]" in ie.status.text()
    ie.ck_push.setChecked(True); ie.edit.insertPlainText(" Every box is packed and sealed." * 20); ie.timer.stop(); ie._preview(); out["off the paper"] = "[เตือน: ล้นขอบกระดาษ" in ie.status.text()
    v.cancel_inline() if hasattr(v, "cancel_inline") else ie.cancel(); b.pump(20)
    e = pymupdf.open(); p = e.new_page(); p.insert_text((80, 120), "Reference number 12345", fontname="helv", fontsize=14)
    for x in range(1, e.xref_length()):
        if e.xref_get_key(x, "Subtype")[1] == "/Type1":
            e.xref_set_key(x, "BaseFont", "/NoSuchFontXyz")
    w = b.win(pymupdf.open("pdf", e.tobytes()), mode="edittext"); w._start_inline(0, w.viewer.paras_on(0)[0]); ie = w.viewer.inline; ie.edit.insertPlainText("6"); ie.timer.stop(); ie._preview()
    out["another font"] = "[ฟอนต์แทน]" in ie.font_label.text(); ie.cancel()
    return all(out.values()), ", ".join(f"{k}: {'told' if x else 'NOT TOLD'}" for k, x in out.items())


@check("opening a file: 'Print to PDF' text is evened out so nothing moves when it is edited; form fields missing from the file's list are put back")
def _(b):
    from .pagetree import erase_rects
    from .textfix import needs_text_scale_fix
    g = pymupdf.open(); p = g.new_page(width=400, height=200); p.insert_text((10, 190), ".", fontname="helv", fontsize=1)
    fn = next(f[4] for f in p.get_fonts()); x = g.get_new_xref(); g.update_object(x, "<<>>")
    g.update_stream(x, f"BT /{fn} 655.36 Tf 0.0183 0 0 0.0183 40 120 Tm [(Freight) -4000 (Rate) -6000 (USD)] TJ ET".encode()); p.set_contents(x)
    g = pymupdf.open("pdf", g.tobytes()); at = lambda pg: [(q[4], round(q[0], 1)) for q in pg.get_text("words")]; was = at(g[0])
    w = b.win(g); erase_rects(w.doc[0], [pymupdf.Rect(300, 20, 340, 60)]); w.doc[0].clean_contents(); even = needs_text_scale_fix(g[0]) and at(w.doc[0]) == was
    f = pymupdf.open(); q = f.new_page(); a = pymupdf.Widget(); a.field_name, a.field_type, a.rect, a.field_value = "lost", pymupdf.PDF_WIDGET_TYPE_TEXT, pymupdf.Rect(60, 60, 200, 80), "KEEP"; q.add_widget(a)
    f = pymupdf.open("pdf", f.tobytes()); cat = f.pdf_catalog(); t, v = f.xref_get_key(cat, "AcroForm"); ax = int(v.split()[0]) if t == "xref" else cat; key = "Fields" if t == "xref" else "AcroForm/Fields"
    f.xref_set_key(ax, key, "[]"); w2 = b.win(pymupdf.open("pdf", f.tobytes())); t, v = w2.doc.xref_get_key(w2.doc.pdf_catalog(), "AcroForm")
    lst = w2.doc.xref_get_key(int(v.split()[0]), "Fields")[1] if t == "xref" else w2.doc.xref_get_key(w2.doc.pdf_catalog(), "AcroForm/Fields")[1]; back = " 0 R" in lst
    return even and back, f"other words stay when something is erased: {even}, field list after opening {lst!r}"


@check("text pushed down leaves no hidden copy of the page in the file")
def _(b):
    d, p = _sheet(320, 500); put = lambda y, t: p.insert_text((40, y), t, fontname="ar", fontsize=12)
    put(50, "TOPWORD stays above"); put(90, "OLDWORD of goods"); put(130, "BELOWWORD goes down"); put(470, "FOOTWORD stays")
    d = pymupdf.open("pdf", d.tobytes()); pa = _para(d[0], "OLDWORD")
    r = T.BlockEditor(d, pa).commit("New words " * 30, T.BlockOptions()); d = pymupdf.open("pdf", d.tobytes(garbage=3)); all_ = _norm(d[0].get_text(flags=0, clip=pymupdf.INFINITE_RECT()))
    n = {k: all_.count(k) for k in ("TOPWORD", "OLDWORD", "BELOWWORD", "FOOTWORD")}
    return r.pushed > 5 and n == {"TOPWORD": 1, "OLDWORD": 0, "BELOWWORD": 1, "FOOTWORD": 1}, f"pushed {r.pushed:.0f} pt, copies in the file (seen or not) {n}"


@check("a justified line stays justified after an edit; English words are never cut in half; wrapping adds nothing to the text; counting ignores how 'am' is stored")
def _(b):
    from .find import _squash
    from .thaitext import tokenize, wrap_text
    even, now = True, []
    for new in ("carriers", "agent", "ship"):                # ยาวขึ้น / สั้นลง: ขอบขวาต้องอยู่ที่เดิม
        d, word = _kind("justified"); pa = _para(d[0], word); edge = pa.lines[0].bbox.x1; T.BlockEditor(d, pa).commit(pa.text.replace("carrier", new), T.BlockOptions())
        now.append(round(_para(d[0], word).lines[0].bbox.x1, 1)); even = even and abs(now[-1] - edge) < 0.6
    whole = "container" in tokenize("ตู้container2026ที่ท่าเรือ") or "container2026" in tokenize("ตู้container2026ที่ท่าเรือ")
    from pathlib import Path
    t = "ที่อยู่บริษัทขนส่งสินค้าระหว่างประเทศ จำกัด container terminal ลาดกระบัง"; rows = wrap_text(t, Path(sarabun()).read_bytes(), 12, 110)
    same = "".join("".join(rows).split()) == "".join(t.split()) and len(rows) > 2 and "\u200b" not in "".join(rows)
    whole = whole and tokenize("value(s) A/B-12.5") == ["value(s)", " ", "A/B-12.5"]
    count = _squash("น้ำ 12") == _squash("น้\u0e4d\u0e32 12") == _squash("น้\u0e4d \u0e32 12") and _squash("A\uf0b7B") == _squash("AB") and _squash("น้ำ") != _squash("นำ")
    return even and whole and same and count, f"right edge {edge:.1f} -> {now}, whole word {whole}, rows {rows}, counting {count}"


@check("comment tool: strike-through and its box are one set: deleting either removes both, one undo brings both back")
def _(b):
    from .annots import annot_items
    bad = []
    for which in ("StrikeOut", "FreeText"):
        d, _word = _kind("3 lines"); w = b.win(d, mode="comment"); r = w.doc[0].search_for("condition")[0]
        w._comment_box(0, None, [r], "condition"); w.viewer.inline.edit.setPlainText("please check"); w.viewer.finish_inline(); b.pump(60)
        kinds = lambda: sorted(i.kind for i in annot_items(w.doc[0])); made = kinds()
        w._annot_action("annotdelete", 0, next((i for i in annot_items(w.doc[0]) if i.kind == which), None), None, None); gone = kinds(); w.undo(); back = kinds()
        if (made, gone, back) != (["FreeText", "StrikeOut"], [], ["FreeText", "StrikeOut"]):
            bad.append(f"deleting the {which}: {made} -> {gone} -> undo {back}")
    return not bad, str(bad or "ok")


@check("a picture that was read by OCR: its text moves with it, goes away with it, and one undo brings both back")
def _(b):
    from .objects import image_objects
    from .ocr import _add_invisible_text
    d, p = _sheet(); pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 90, 40), False); pix.clear_with(200)
    p.insert_text((60, 300), "Body text", fontname="ar", fontsize=11); p.insert_image((60, 60, 240, 140), pixmap=pix)
    _add_invisible_text(p, [{"text": "LETTERHEAD", "bbox": (70, 80, 170, 96)}], 1.0); w = b.win(pymupdf.open("pdf", d.tobytes()), mode="edittext"); pic = lambda: image_objects(w.doc[0])
    at = lambda: [(round(r.x0), round(r.y0)) for r in w.doc[0].search_for("LETTERHEAD")]; a = at(); o = pic()[0]; w._obj_action("objmove", 0, o, o.rect + (30, 40, 30, 40)); m = at()
    w._obj_action("objdelete", 0, pic()[0], None); gone = at(), len(pic()); w.undo(); back = at(), len(pic())
    ok = len(a) == len(m) == 1 and abs(m[0][0] - a[0][0] - 30) <= 1 and abs(m[0][1] - a[0][1] - 40) <= 1 and gone == ([], 0) and back == (m, 1)
    return ok, f"text at {a}, picture moved (30, 40): {m}, picture deleted: {gone}, undo: {back}"


@check("only pictures of readable words become text: logos, signatures and noise stay pictures")
def _(b):
    from .ocr import readable_image
    row = lambda *ws: [{"text": t, "conf": c} for t, c in ws]
    got = {"letterhead": readable_image(row(("Example", 94), ("Trading", 91), ("Bangkok", 90))), "logo": readable_image(row(("ACME", 95))), "one long word": readable_image(row(("INTERNATIONAL", 96))),
           "signature": readable_image(row(("Ahk", 22), ("~", 10), ("zu", 41), ("lll", 35))), "noise": readable_image(row(("Total", 93), ("goods", 92), ("|i|ll||ii|lil", 12), ("wwvvwmwv", 20), ("ooeoceo", 15)))}
    return got == {"letterhead": True, "logo": False, "one long word": False, "signature": False, "noise": False}, str(got)


@check("stopping OCR stops the reader at once, not when the page is done")
def _(b):
    import threading
    import time
    from .ocr import OcrJob, _run_tesseract_tsv
    w = b.win()
    if not (w.tessdata and w.tess_exe):
        return False, "no tesseract"
    d = pymupdf.open(); p = d.new_page()
    for k in range(95):
        p.insert_text((30, 34 + 8.2 * k), " ".join(f"word{(k * 97 + i * 7919) % 9973}" for i in range(17)), fontsize=7)
    pix, job, out = p.get_pixmap(dpi=300), OcrJob(), []

    def read():
        job.begin()
        try:
            out.append(len(_run_tesseract_tsv(pix, w.tess_exe, w.tessdata, "tha+eng")))
        except Exception as e:
            out.append(type(e).__name__)
    t = threading.Thread(target=read); t.start(); began = b.until(lambda: job.procs, 20); b.pump(150); t0 = time.monotonic(); job.stop(); t.join(90); took = time.monotonic() - t0
    return began and len(out) == 1 and isinstance(out[0], str) and took < 5, f"stopped after {took:.1f}s, result {out} (a number = the whole page was read)"


@check("OCR works when the program folder and the Windows user name are Thai: no path is ever given to Tesseract, on every way a picture is read")
def _(b):
    import os
    import shutil
    import subprocess
    import tempfile
    from pathlib import Path
    from . import ocr, scan2text
    w = b.win()
    if not (w.tessdata and w.tess_exe):
        return False, "no tesseract"
    d = pymupdf.open(); p = d.new_page(); p.insert_text((60, 100), "INVOICE TOTAL 9999", fontsize=22); pix = p.get_pixmap(dpi=200); given, real, temp = [], subprocess.Popen, tempfile.tempdir
    s = pymupdf.open(); s.new_page().insert_image(s[0].rect, pixmap=p.get_pixmap(dpi=200))

    def popen(args, **kw):
        if args[0] == w.tess_exe:             # ตัว exe เอง Windows เป็นคนเปิด (ชื่อไทยได้); ที่เหลือ Tesseract อ่านเอง
            given.append([*args[1:], (kw.get("env") or os.environ).get("TESSDATA_PREFIX", "")])
        return real(args, **kw)
    inside, here = pymupdf.Pixmap.pdfocr_tobytes, os.getcwd()

    def builtin(self, *a, **kw):              # ตัวสำรองใน MuPDF ก็ส่งที่อยู่ต่อให้ Tesseract
        given.append([str(kw.get("tessdata"))]); return inside(self, *a, **kw)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        thai = Path(td) / "โปรแกรม ไทย"; shutil.copytree(w.tessdata, thai / "tessdata"); (thai / "Temp").mkdir(); data = str(thai / "tessdata"); obj = type("O", (), {"rect": s[0].rect})()
        try:
            tempfile.tempdir, subprocess.Popen, pymupdf.Pixmap.pdfocr_tobytes = str(thai / "Temp"), popen, builtin
            read = {"page": lambda: [x["text"] for x in ocr.ocr_png_lines(pix.tobytes("png"), data, w.tess_exe)], "words": lambda: [x["text"] for x in ocr.read_words(pix, w.tess_exe, data, "tha+eng")],
                    "picture": lambda: [g.text for g in scan2text.recognize_pix(pix, obj, w.tess_exe, data).segments], "file": lambda: [ocr.ocr_document(s, data, w.tess_exe)[0][0].get_text()],
                    "file without tesseract.exe": lambda: [ocr.ocr_document(s, data, None)[0][0].get_text()]}
            got = {}
            for k, f in read.items():
                try:
                    got[k] = " ".join(f()).split()
                except Exception as e:
                    got[k] = [f"{type(e).__name__}: {e}"[:200]]
        finally:
            tempfile.tempdir, subprocess.Popen, pymupdf.Pixmap.pdfocr_tobytes = temp, real, inside
    bad = {k: v for k, v in got.items() if "9999" not in " ".join(v)}; paths = [a for g in given for a in g if not a.isascii() or "/" in a or "\\" in a]
    return len(given) >= 5 and not bad and not paths and os.getcwd() == here, f"{len(given)} reads, not read {bad}, paths given {paths[:3]}, working folder {'kept' if os.getcwd() == here else os.getcwd()}"


@check("form field inside a group: size and colour are kept in the field itself, the others in the group do not change")
def _(b):
    from . import formfield as F
    from . import textbox as TB
    d = pymupdf.open(); p = d.new_page()
    for k in range(2):
        f = pymupdf.Widget(); f.field_name, f.field_type, f.rect, f.field_value, f.text_fontsize = f"k{k}", pymupdf.PDF_WIDGET_TYPE_TEXT, pymupdf.Rect(80, 80 + 40 * k, 260, 104 + 40 * k), "old", 9; p.add_widget(f)
    d = pymupdf.open("pdf", d.tobytes()); xs = [w.xref for w in d[0].widgets()]; up = d.get_new_xref()
    d.update_object(up, f"<< /T (grp) /FT /Tx /DA (0 g /Helv 9 Tf) /Kids [{xs[0]} 0 R {xs[1]} 0 R] >>")
    for k, x in enumerate(xs):
        d.xref_set_key(x, "Parent", f"{up} 0 R"); d.xref_set_key(x, "T", f"(k{k})"); d.xref_set_key(x, "V", "(old)")
    t, v = d.xref_get_key(d.pdf_catalog(), "AcroForm"); d.xref_set_key(int(v.split()[0]) if t == "xref" else d.pdf_catalog(), "Fields" if t == "xref" else "AcroForm/Fields", f"[{up} 0 R]")
    d = pymupdf.open("pdf", d.tobytes()); a, z = sorted((w.xref for w in d[0].widgets()), key=lambda x: d.xref_get_key(x, "T")[1])
    F.set_field(d, 0, a, "new", TB.with_changes(F.style_of(d[0], F.widget(d[0], a)), size=17, color=(0.8, 0, 0))); d = pymupdf.open("pdf", d.tobytes())
    da = [d.xref_get_key(x, "DA")[1] for x in (a, z, int(d.xref_get_key(a, "Parent")[1].split()[0]))]; size = [F.style_of(d[0], F.widget(d[0], x)).size for x in (a, z)]
    return "17 Tf" in da[0] and da[1] == "null" and " 9 Tf" in da[2] and size == [17, 9], f"/DA of field, sister, group: {da}, sizes {size}"


@check("compare files: a hyphen stored as a soft hyphen (Arial on Windows) is no difference")
def _(b):
    from . import compare as C
    def bill(dash):
        d = pymupdf.open(); p = d.new_page(); p.insert_font("h", latin_font()); p.insert_text((60, 80), f"Invoice INV{dash}2041 of 12{dash}03{dash}2026", fontname="h", fontsize=11)
        return pymupdf.open("pdf", d.tobytes())
    a, z = bill("-"), bill("\u00ad"); r = C.compare(a, z); x = C.compare(a, bill("/"))
    return not r.changes and bool(x.changes), f"{z[0].get_text().strip()!r}: {[C.describe(c) for c in r.changes]}, really different: {len(x.changes)}"


@check("compare window: the page after a page with marks is not painted over, also where one file has no such page")
def _(b):
    def doc(gross, pages, extra=""):
        d = pymupdf.open()
        for n in range(pages):
            p = d.new_page(); p.insert_text((72, 100), f"GROSS {gross} page{n}", fontsize=12); p.insert_text((72, 700), f"PORT BKK{extra}", fontsize=12)
        return d
    bad, seen = [], 0
    for new_side in (1, 0):                         # ข้อความเพิ่มอยู่ฝั่งไหน ป้ายสีทึบอยู่ฝั่งนั้น
        files = [doc("12500", 3), doc("12560", 2, " EXTRA")]
        w = b.win(files[1 - new_side]); w.load(b.file(files[new_side], f"new{new_side}.pdf")); c = w.compare_files(); b.until(lambda: c.result is not None); c.resize(1200, 760); b.pump(120)
        for k in range(1, len(c.panes[0].rows)):
            c.panes[0].verticalScrollBar().setValue(int(c.panes[0].tops[k]) - 250); b.pump(60)      # เห็นท้ายหน้าก่อนที่มีป้าย กับหัวหน้านี้พร้อมกัน
            for p in c.panes:
                im = p.viewport().grab().toImage(); dpr = im.devicePixelRatio(); q = p.page_rect(k)
                x, y = (q.x() + q.width() * 0.8, q.y() + 30) if q else (p.viewport().width() * 0.8, p.tops[k] - p.verticalScrollBar().value() + 60)
                if y >= p.viewport().height():
                    bad.append(f"page {k + 1} not on the screen"); continue
                got = im.pixelColor(int(x * dpr), int(y * dpr)).name(); seen += 1
                if got != ("#ffffff" if q else b.main.chrome.P["stage"].lower()):
                    bad.append(f"side {p.side} page {k + 1}{'' if q else ' (missing)'}: {got}")
        w.close(); b.pump(30)
    return not bad and seen == 8, f"{seen} places looked at, wrong: {bad or 'none'}"


@check("compare files: number labels never cover each other or leave the page, on the screen and in the report")
def _(b):
    from . import compare as C, compare_ui as U
    d = pymupdf.open(); p = d.new_page()
    for k in range(66):                             # หน้าแน่น: ไม่มีที่ว่างข้างจุดต่าง
        p.insert_text((40, 60 + 11 * k), f"ITEM {k:02d} CODE 1234.56.78 USD 715.00 VALUE 31,528.65 RATE 0.00 BASE 2,207.01 ORIGIN CER ABC45 NO {k:02d} OK", fontsize=8)
    ink = [pymupdf.Rect(w[:4]) for w in p.get_text("words")]; at = lambda q: (0, pymupdf.Point(q.x1 + 1, q.y1)); X, cs = C.Change, []
    cs += [X("add", b=[(0, ink[175 + 2 * n])], new="N", at_a=at(ink[175])) for n in range(5)]          # เพิ่ม 5 อย่างที่จุดเดียวกัน
    cs += [X("del", a=[(0, ink[235 + n])], old="O", at_b=at(ink[235])) for n in range(3)]
    cs += [X("gfx", b=[(0, ink[-1 - n])], at_a=(0, pymupdf.Point(593, 838))) for n in range(4)]        # มุมล่างขวาของกระดาษ
    cs += [X("edit", a=[(0, ink[300 + n])], b=[(0, ink[300 + n])], old="O", new="N") for n in range(12)]
    r = C.Result(cs, [(0, 0)], ink_a=[ink], ink_b=[ink]); panes = [U.Pane(0), U.Pane(1)]; bad = []
    panes[0].other, panes[1].other = panes[1], panes[0]
    over = lambda t: [(i, j) for i, q in enumerate(t) for j in range(i) if q[0] + .5 < t[j][2] and t[j][0] + .5 < q[2] and q[1] + .5 < t[j][3] and t[j][1] + .5 < q[3]]
    for p in panes:
        p.set_doc(d); p.result, p.numbers, p.shown = r, {id(c): n for n, c in enumerate(cs, 1)}, list(cs)
    for p in panes:
        p.set_rows(r.pages); p.resize(700, 900); p.show()
    try:
        for z in (0.5, 1.17, 2.0):
            for p in panes:
                p.zoom = z; p.relayout(); b.pump(20); p.viewport().grab(); pg = p.page_rect(0); t = [(q.left(), q.top(), q.right(), q.bottom()) for *_x, q in p.laid[0]]
                if len(t) != len(cs) or over(t) or any(q[0] < -1 or q[1] < -1 or q[2] > pg.width() + 1 or q[3] > pg.height() + 1 for q in t):
                    bad.append(f"zoom {z} side {p.side}: {len(t)} labels, {len(over(t))} on top of each other")
        p = panes[0]; text = lambda: (p.viewport().grab(), [x[3] for x in p.laid[0]])[1]
        # จุดที่เลือก/กรอง ป้ายต้องเปลี่ยนตาม ไม่ใช่ของที่จำไว้
        p.shown = cs[:2]; two = len(text()); p.numbers = {id(c): n for n, c in enumerate(cs, 71)}; new = [t.split()[0] for t in text()]
        if two != 2 or new != ["71", "72"]:
            bad.append(f"labels stay old after a filter: {two} {new}")
        p.result = C.Result(cs, [(0, 0)], ink_a=[[]], ink_b=[[]]); p.sel = cs[0]; on = text()[0]; p.sel = None; off = text()[0]
        if on.split()[0] != "71" or len(on.split()) < 2 or off != "71":
            bad.append(f"label of the selected difference: {on!r}, not selected {off!r}")
    finally:
        for p in panes:
            p.set_doc(None); p.close(); p.deleteLater()
    pg = C.report(d, d, "a.pdf", "b.pdf", r)[-1]; t = [tuple(x["rect"]) for x in pg.get_drawings() if x.get("fill") and abs(x["rect"].height - 8) < 0.6]
    if len(t) < len(cs) or over(t):
        bad.append(f"report: {len(t)} labels, {len(over(t))} on top of each other")
    return not bad, f"{len(cs)} differences: {bad or 'all labels readable'}"


def _page_with(b, name, *words):
    d = pymupdf.open()
    for t in words:
        d.new_page().insert_text((72, 100), t)
    return b.file(d, name)


def _edit(w, t):
    w._snapshot(); w.doc[0].insert_text((72, 300), t); w._changed("t", rebuild=False, pages=[0])


def _answers(w, said, label):
    """กล่องถาม: จำข้อความ แล้วกดปุ่ม label แทนผู้ใช้."""
    def ask(m):
        said.append(m.text()); hit = next((x for x in m.buttons() if x.text() == b_text(label)), None); m.clickedButton = lambda: hit; return 0
    from .i18n import tr as b_text
    w._ask = ask


def _signed(data: bytes) -> bytes:
    """ไฟล์ที่ลงลายเซ็นแบบเพิ่มต่อท้าย (ใบรับรองปลอม) เว้นเลขวัตถุไว้ 1 เลขเหมือนโปรแกรมลงลายเซ็นจริง."""
    import re
    n = int(re.findall(rb"/Size (\d+)", data)[-1]); root = re.findall(rb"/Root (\d+ 0 R)", data)[-1]; prev = int(re.findall(rb"startxref\s+(\d+)", data)[-1])
    at = len(data) + 1; head = b"%d 0 obj\n<</Type/Sig/Filter/Adobe.PPKLite/SubFilter/adbe.pkcs7.detached/ByteRange[0 %010d %010d %010d]/Contents" ; body = b"<" + b"00" * 64 + b">"; tail = b">>\nendobj\n"
    a = at + len(head % (n + 1, 0, 0, 0)); c = a + len(body); x = c + len(tail)
    end = tail + b"xref\n%d 1\n%010d 00000 n \ntrailer\n<</Size %d/Root %b/Prev %d>>\nstartxref\n%d\n%%%%EOF\n" % (n + 1, at, n + 2, root, prev, x)
    return data + b"\n" + head % (n + 1, a, c, len(end)) + body + end


@check("save: a file changed by someone else is never overwritten without asking; a save that fails leaves the old file, no litter, and the work in the program")
def _(b):
    import errno, os, time
    from pathlib import Path
    from . import safefile as SF
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    bad, said = [], []; words = lambda f: " ".join(pymupdf.open(str(f))[0].get_text().split())
    keep = QMessageBox.critical, QMessageBox.warning, QFileDialog.getSaveFileName, SF.os.replace, SF.os.fsync
    for n in ("critical", "warning"):
        setattr(QMessageBox, n, staticmethod(lambda *a, **k: said.append(a[2])))
    pick = lambda f: setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(f), "")))
    try:
        f = Path(_page_with(b, "share.pdf", "ORIG", "TWO")); w = b.win(); w.load(str(f)); other = Path(_page_with(b, "other.pdf", "COLLEAGUE", "TWO")).read_bytes()
        os.utime(f, (1, 1)); _edit(w, "MINE"); _answers(w, said, "ยกเลิก"); w.save()          # เวลาแก้ขยับเอง (ไดรฟ์เครือข่าย) เนื้อไฟล์เดิม = ไม่ถาม
        if said or w.dirty or words(f) != "ORIG MINE":
            bad.append(f"only the time changed: asked {len(said)}, {words(f)}")
        for label, want, dirty in (("ยกเลิก", "COLLEAGUE", True), ("บันทึกเป็นไฟล์ใหม่", "COLLEAGUE", False), ("บันทึกทับ", "ORIG MINE NEXT", False)):
            f = Path(_page_with(b, "share.pdf", "ORIG MINE", "TWO")); b.close(); w = b.win(); w.load(str(f)); _edit(w, "NEXT"); f.write_bytes(other); new = b.dir / "mine_new.pdf"; pick(new)
            said.clear(); _answers(w, said, label); w.save()
            if len(said) != 1 or "[" not in said[0] or words(f) != want or w.dirty != dirty or (label == "บันทึกเป็นไฟล์ใหม่" and words(new) != "ORIG MINE NEXT"):
                bad.append(f"changed by someone else, {label}: asked {len(said)}, {words(f)}, dirty {w.dirty}")
        for win, name, long in ((206, "a", True), (3, "a" * 300, True), (3, "a", False)):       # ชื่อยาวเกิน Windows ไม่ใช่ไดรฟ์หลุด
            e = OSError(errno.ENOENT, "x", "tmp", None, "/" + name); e.winerror = win
            if ("259" in SF.why(e)) != long:
                bad.append(f"name of {len(name)} letters, error {win}: {SF.why(e)}")
        # เขียนไม่สำเร็จแต่ละแบบ
        before = f.read_bytes(); own = f.with_name(f.name + ".tmp"); own.write_bytes(b"own"); _edit(w, "LATER")
        def boom(no, win=None):
            def go(*a, **k):
                e = PermissionError(no, "x") if no == errno.EACCES else OSError(no, "x")
                if win:
                    e.winerror = win
                raise e
            return go
        for what, name, no, win, say in (("drive full", "fsync", errno.ENOSPC, None, "ที่เก็บไฟล์เต็ม หรือใช้เกินโควตา"), ("drive gone", "replace", errno.EIO, 64, "ติดต่อที่เก็บไฟล์ไม่ได้ — ไดรฟ์เครือข่ายหลุด หรือโฟลเดอร์ถูกย้าย"),
                                         ("open elsewhere", "replace", errno.EACCES, 32, "ไฟล์นี้เปิดอยู่ในโปรแกรมอื่น หรือมีคนอื่นเปิดใช้อยู่"), ("may not write", "replace", errno.EACCES, 5, "ไม่มีสิทธิ์เขียนที่นี่ ไฟล์เป็นแบบอ่านอย่างเดียว หรือเปิดอยู่ในโปรแกรมอื่น")):
            said.clear(); setattr(SF.os, name, boom(no, win))
            try:
                w.save()
            finally:
                SF.os.replace, SF.os.fsync = keep[3], keep[4]
            if len(said) != 1 or tr(say) not in said[0] or f.read_bytes() != before or not w.dirty or list(f.parent.glob("~*.tmp")) or "[บันทึกไม่สำเร็จ]" not in w.state_label.text():
                bad.append(f"{what}: {said}, file {'same' if f.read_bytes() == before else 'CHANGED'}, dirty {w.dirty}")
        old = Path(_page_with(b, "export.pdf", "OLD EXPORT")); pick(old); said.clear(); SF.os.fsync = boom(errno.ENOSPC)      # ส่งออกทับไฟล์เดิมแล้วไดรฟ์หลุด: ไฟล์เดิมต้องยังอยู่
        try:
            w.extract_pages()
        finally:
            SF.os.fsync = keep[4]
        if words(old) != "OLD EXPORT" or len(said) != 1:
            bad.append(f"export over a file: {words(old)}, told {len(said)}")
        w.save()
        if w.dirty or own.read_bytes() != b"own" or "LATER" not in words(f):
            bad.append("saving again after the drive is back")
        w2 = b.win(); w2.load(str(old)); pick(old); said.clear(); _edit(w, "ONTO"); w.save_as()          # ไฟล์นั้นเปิดอยู่อีกหน้าต่าง
        if words(old) != "OLD EXPORT" or len(said) != 1 or w.path.name != "share.pdf":
            bad.append("save as onto a file that is open in another window")
        f.unlink(); w.save()
        if w.dirty or not f.exists() or "—" not in w.state_label.text():
            bad.append(f"file moved away by someone: {w.state_label.text()}")
        _edit(w, "OCR"); f.write_bytes(other); said.clear(); w._save_states([w.cur])                  # บันทึกหลายไฟล์ทีเดียว: ไม่ทับให้เอง
        if words(f) != "COLLEAGUE" or not w.dirty or len(said) != 1:
            bad.append("saving several files overwrites someone's work")
        w.dirty = False
    finally:
        QMessageBox.critical, QMessageBox.warning, QFileDialog.getSaveFileName, SF.os.replace, SF.os.fsync = keep
    return not bad, f"{bad or 'all kept'}"


@check("digitally signed file: not called damaged, opening and saving without a change keeps it byte for byte, an edit asks before the signature is lost")
def _(b):
    from pathlib import Path
    from . import safefile as SF
    from PySide6.QtWidgets import QFileDialog
    bad, said = [], []; plain = Path(_page_with(b, "plain.pdf", "CONTRACT", "TWO")).read_bytes(); data = _signed(plain); keep = QFileDialog.getSaveFileName
    if SF.is_signed(plain) or not SF.is_signed(data) or SF.is_signed(pymupdf.open("pdf", data).tobytes(garbage=4)):
        bad.append("signature recognised wrongly")
    f = b.dir / "signed.pdf"; f.write_bytes(data); new = b.dir / "copy.pdf"
    try:
        QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(new), ""))
        w = b.win(); w.load(str(f)); _answers(w, said, "ยกเลิก")
        if w.dirty or "[มีลายเซ็นดิจิทัล]" not in w.state_label.text():
            bad.append(f"opened: dirty {w.dirty}, {w.state_label.text()}")
        w.save(); w.save_as()
        if f.read_bytes() != data or new.read_bytes() != data or said:
            bad.append("saving without a change breaks the signature")
        w = b.win(); w.load(str(f)); _edit(w, "MINE"); new = b.dir / "copy2.pdf"
        for label, kept in (("ยกเลิก", True), ("บันทึกเป็นไฟล์ใหม่", True)):
            said.clear(); _answers(w, said, label); w.save()
            if len(said) != 1 or (f.read_bytes() == data) != kept:
                bad.append(f"edited, {label}: asked {len(said)}")
        if not new.exists() or "ลายเซ็น" not in w.state_label.text():
            bad.append(f"new file: {w.state_label.text()}")
        w = b.win(); w.load(str(f)); _edit(w, "MINE"); said.clear(); _answers(w, said, "บันทึกทับ"); w.save(); _edit(w, "MORE"); w.save()
        if len(said) != 1 or f.read_bytes() == data or w.dirty:
            bad.append(f"overwrite: asked {len(said)} times")
    finally:
        QFileDialog.getSaveFileName = keep
    return not bad, f"{bad or 'signature kept until the user decides'}"


@check("long file: page pictures are drawn only where the user looks, undo does not draw them all again, none stays blank on the screen")
def _(b):
    d = pymupdf.open()
    for n in range(150):
        d.new_page().insert_text((72, 100), f"PAGE {n}", fontsize=40)
    w = b.win(d); th, bad = w.thumbs, []; n0, draw = [0], th._draw_icon
    def count(i):
        n0[0] += 1; draw(i)
    th._draw_icon = count; blank = lambda: [i for i in th._seen() if i in th._todo]
    b.pump(600); seen = th._seen()
    if not 0 < len(seen) < 40 or blank() or len(th._todo) < 80:
        bad.append(f"after opening: rows on the screen {len(seen)}, blank {blank()}, not drawn {len(th._todo)}")
    ink = lambda i: (lambda im: any(im.pixelColor(x, y).lightness() < 128 for x in range(im.width()) for y in range(im.height())))(th.item(i).icon().pixmap(th.item(i).icon().availableSizes()[0]).toImage())
    w.viewer.goto(140); b.pump(500)
    if 140 not in th._seen() or blank() or not ink(140):
        bad.append(f"after a jump: {th._seen()}, blank {blank()}")
    size = th.visualItemRect(th.item(100)).size(); n0[0] = 0; _edit(w, "X"); w.undo(); th.viewport().repaint()
    if blank():                                     # ภาพแรกที่ขึ้นจอต้องเป็นภาพจริงแล้ว ไม่ใช่กระดาษเปล่าแวบหนึ่ง
        bad.append(f"blank paper flashes after undo: {blank()}")
    b.pump(500)
    if n0[0] > 60 or blank() or th.count() != 150 or th.visualItemRect(th.item(100)).size() != size:
        bad.append(f"undo drew {n0[0]} pictures, blank {blank()}")
    w._snapshot(); w.doc[140].draw_rect((0, 0, 595, 842), fill=(0, 0, 0)); w._changed("t", rebuild=False, pages=[140]); b.pump(60)
    im = th.item(140).icon().pixmap(th.item(140).icon().availableSizes()[0]).toImage()
    if im.pixelColor(im.width() // 2, im.height() // 2).lightness() > 60:
        bad.append("the picture of an edited page is old")
    w.dirty = False
    return not bad, f"{bad or 'drawn where needed'}"


@check("text box: the frame keeps its full thickness inside the box, on all sides")
def _(b):
    from . import textbox as TB
    bad = []
    for bw in (1.0, 3.0):
        d = pymupdf.open(); p = d.new_page(width=300, height=200); st = TB.with_changes(TB.load_default(), size=14, border=(0, 0, 0), bw=bw, fill=None)
        x = TB.add_textbox(p, pymupdf.Rect(60, 60, 220, 120), " ", st, min_h=60); r = next(pymupdf.Rect(a.rect) for a in p.annots() if a.xref == (x if isinstance(x, int) else x.xref)); z = 8
        px = p.get_pixmap(matrix=pymupdf.Matrix(z, z), colorspace=pymupdf.csGRAY); dark = lambda pts: sum(px.pixel(int(q[0] * z), int(q[1] * z))[0] < 128 for q in pts) / z
        mx, my = (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2; step = [(k + 0.5) / z for k in range(int((bw + 4) * z))]
        got = [dark([(r.x0 - 2 + s, my) for s in step]), dark([(r.x1 + 2 - s, my) for s in step]), dark([(mx, r.y0 - 2 + s) for s in step]), dark([(mx, r.y1 + 2 - s) for s in step])]
        if any(abs(g - bw) > 0.3 for g in got):
            bad.append((bw, got))
    return not bad, f"thickness left, right, top, bottom: {bad or 'as set'}"


@check("watermark stays see-through; Windows screen scale is used as it is")
def _(b):
    from .pagetools import Watermark, add_watermark
    d = pymupdf.open(); d.new_page(width=300, height=300); add_watermark(d, [0], Watermark("DRAFT", size=70, color=(0, 0, 0), opacity=0.3)); darkest = min(d[0].get_pixmap(colorspace=pymupdf.csGRAY).samples)

    class Screen:
        def __init__(self, k): self.k = k
        def devicePixelRatioF(self): return self.k
    scale = [b.main._dpr(Screen(k)) for k in (1.0, 1.25, 1.5)]
    return 165 <= darkest <= 200 and scale == [1.0, 1.25, 1.5], f"darkest point of a black 30% watermark {darkest} (0 = solid), scales {scale}"


@check("update check at the start: the same or an older version opens the program at once, a newer one is downloaded")
def _(b):
    from types import SimpleNamespace as R
    m, ran = b.main, []; keep = m._run; m._run = lambda t: ran.append(type(t).__name__) or t; out = []
    try:
        for v in (m.VERSION, "0.0.1", "999.0.0", None):
            ran.clear(); g = m.StartupUpdate(); g.show(); g._found(R(version=v, notes="", page="", url="", size=0) if v else None); out.append((g.isVisible(), g.rel is not None, list(ran))); g.done(0); g.deleteLater()
    finally:
        m._run = keep
    return out == [(False, False, []), (False, False, []), (True, True, ["UpdateDownload"]), (False, False, [])], str(out)


@check("page list at its narrowest: the message after deleting a page does not push the page aside; icons keep one size while the scroll bar comes and goes")
def _(b):
    from PySide6.QtCore import QPoint, Qt
    w = b.win(_book(6)); w.resizeDocks([w.dock_thumbs], [1], Qt.Horizontal); b.pump(400); at = lambda: (w.dock_thumbs.width(), w.viewer.mapTo(w, QPoint(0, 0)).x()); a = at()
    for n in range(2):
        w.thumbs.setCurrentRow(1); _confirm(b, w, w.delete_pages); b.pump(120)
    z, said = at(), w.thumb_count.text(); left = w.doc.page_count
    th = w.thumbs; w.resizeDocks([w.dock_thumbs], [230], Qt.Horizontal); b.pump(500); seen, bars = set(), set(); rows = [th.visualItemRect(th.item(i)) for i in range(th.count())]; tall = rows[-1].bottom() - rows[0].top() + 2 * th.spacing()
    for k in range(-30, 31, 6):                             # ความสูงรอบจุดที่แถบเลื่อนโผล่/หายพอดี
        w.resize(w.width(), w.height() + tall + k - th.viewport().height()); b.pump(40)
        for _n in range(3):
            b.pump(170); seen.add(th.iconSize().width()); bars.add(th.verticalScrollBar().maximum() > 0)
    return a == z and "[ลบแล้ว]" in said and left == 4 and len(seen) == 1, f"panel and page {a} -> {z} after {said!r}, icon widths {sorted(seen)}, scroll bar seen on/off {sorted(bars)}"


def _book(n):
    from .selftest_gui import pages_doc
    return pages_doc(n)


def _confirm(b, w, act):
    """กดคำสั่งที่ถามยืนยัน แล้วกดปุ่มแรก (ตกลง) ในหน้าต่างที่ถาม."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QMessageBox

    def yes():
        box = b.qa.activeModalWidget()
        if isinstance(box, QMessageBox):
            next(x for x in box.buttons() if box.buttonRole(x) in (QMessageBox.DestructiveRole, QMessageBox.AcceptRole)).click()
        else:
            QTimer.singleShot(30, yes)
    QTimer.singleShot(30, yes); act()


@check("English mode: the OCR log of a file has no Thai left, whatever the file is called")
def _(b):
    from . import i18n
    from .ocr import PageRead
    line = [{"text": "READ", "bbox": (250, 330, 900, 400), "block": 0}]; old, i18n.LANG = i18n.LANG, "en"
    try:
        w = b.win(scan_doc()); w.load(b.file(scan_doc(), "LOG 1.pdf")); st = w.cur; w._auto_ocr = lambda: None
        w._apply_ocr(st, {"done": True, "reads": [PageRead(0, "scan", line), PageRead(0, "images", line), PageRead(0, "error", error="x")]}, False)
        got = [i18n.tr(x) for x in w.logbox.toPlainText().split("\n") if "LOG 1.pdf" in x]      # หน้าต่างจริงแปลตอนเขียนลงช่อง
    finally:
        i18n.LANG = old
    left = [x for x in got if re.search("[\u0e00-\u0e7f]", x)]
    return not left and len(got) >= 3, f"{left or got}"


@check("older fixes that had no test: status bar after the last file is closed, white covers between two lines, letters of lines that touch, OCR of a file with nothing to read")
def _(b):
    from PySide6.QtCore import QPointF
    bad = []
    w = b.win(_three()); high = w.statusBar().height()       # v0.6.73 เลขหน้า/ซูมของไฟล์ที่ปิดไปแล้วค้างอยู่
    if not all(x.isVisible() for x in w._doc_status):
        bad.append("page number and zoom are not on the status bar")
    w.close_tab(0); b.pump(60)
    if any(x.isVisible() for x in w._doc_status) or w.statusBar().height() != high:
        bad.append(f"status bar still shows the closed file, height {high} -> {w.statusBar().height()}")
    for fill, want in ((None, 1), ((1, 1, 1), 1), ((0.2, 0.2, 0.2), 2)):       # v0.6.27 พื้นขาวที่ทาลบตัวอักษร ถูกนับเป็นเส้นตาราง
        d = pymupdf.open(); p = d.new_page()
        for y, t in ((100, "The quick brown fox jumps over the lazy dog and runs"), (114, "far away over the hills where nobody can find it")):
            p.insert_text((60, y), t, fontname="ar", fontfile=latin_font(), fontsize=11)
        if fill:
            p.draw_rect((60, 102, 330, 106.5), color=None, fill=fill)
        n = len(T.paragraphs_on_page(p))
        if n != want:
            bad.append(f"two lines with a cover {fill} between them: {n} paragraphs ({want})")
    d = pymupdf.open(); p = d.new_page()                                          # v0.6.52 คลิกบนตัวอักษร ได้ขอบกรอบของบรรทัดข้างๆ
    for y, t, size in ((200, "HEADING gjpqy", 20), (212, "small words right below it", 10), (223, "OTHER HEAD", 14)):
        p.insert_text((60, y), t, fontname="ar", fontfile=latin_font(), fontsize=size)
    w = b.win(d, mode="edittext"); pw = w.viewer.pages[0]; ps = w.viewer.paras_on(0); near = 0
    for pa in ps:
        r = pymupdf.Rect(pa.bbox); steps = [r.y0 + 0.5 + k * (r.height - 1) / 8 for k in range(9)]
        for y in steps:
            pt = pymupdf.Point(r.x0 + 12, y); q = pw.disp_rect(pymupdf.Rect(pt, pt + (0.1, 0.1))).topLeft(); mine = w.viewer.para_at(0, pw.to_pdf(q.toPoint())); hit = pw.para_edge(QPointF(q))
            near += any(o is not mine and pw.para_frame(o).adjusted(-4, -4, 4, 4).contains(QPointF(q)) for o in ps)
            if mine is not None and hit is not None and hit is not mine:
                bad.append(f"on the letters of {mine.text[:12]!r} the frame of {hit.text[:12]!r} is taken"); break
    if len(ps) < 2 or not near:
        bad.append(f"the lines do not touch: {len(ps)} paragraphs, {near} points near another frame")
    w = b.win(_three()); w.load(b.file(_three())); w.run_ocr_all(); b.until(lambda: not w.busy_active(), 30); b.pump(60)       # v0.6.56 ไม่มีอะไรต้องอ่าน แต่ขึ้นว่าแก้ไขแล้ว
    if any(st.dirty or st.history for st in w._states()):
        bad.append(f"OCR with nothing to read marks the files as changed: {[(st.dirty, len(st.history)) for st in w._states()]}")
    return not bad, "; ".join(bad)[:900] or "ok"


def _three():
    d = pymupdf.open()
    for t in ("ONE page of words", "TWO page of words", "THREE page of words"):
        d.new_page().insert_text((72, 100), t + " that needs no reading at all", fontname="ar", fontfile=latin_font(), fontsize=12)
    return d
