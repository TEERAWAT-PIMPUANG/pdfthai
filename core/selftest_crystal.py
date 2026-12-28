"""เทสต์ไฟล์จาก Crystal Reports: ตารางตัวอักษรจดสระ/วรรณยุกต์/ำ เป็นพยัญชนะ และชื่อฟอนต์ลงท้าย +5. ข้อมูลในเทสต์แต่งขึ้นทั้งหมด."""
from __future__ import annotations

import io
import re
from pathlib import Path

import pymupdf

from . import find
from . import textedit as T
from . import thaimarks
from .selftest_gui import check, sarabun
from .textfix import fix_document
from .thaitext import insert_text_box, normalize_thai

LINES = ["บริษัท ตัวอย่างขนส่ง จำกัด (สำนักงานใหญ่)", "ใบแจ้งหนี้ ค่าบริการนำเข้าสินค้าทางเรือ", "เลขที่บัญชี 100-2-30045 ที่อยู่ ถนนสุขุมวิท",
         "จำนวนเงินที่ต้องชำระทั้งสิ้น 1,250.00 บาท", "ผู้จัดทำ ผู้ตรวจสอบ ลิขสิทธิ์ น้ำหนัก ก็"]


def crystal(lines: list, name: str = "Zq-Form+5", wide: float = 1.15, two: bool = False, size: float = 16) -> pymupdf.Document:
    """หน้าแบบ Crystal Reports: ฟอนต์ตัดเหลือเฉพาะรูปที่ใช้ รหัสเรียงตามที่พบ และทุกรูปในพยางค์จดค่าเป็นตัวแรกของพยางค์.
    wide = ยืดรูปให้ไม่เท่าฟอนต์ไหนในเครื่อง (ต้องอ่านจากรูปร่าง), two = แบบรหัสละ 2 ไบต์ (Type0)."""
    from fontTools.ttLib import TTFont, newTable
    from fontTools.ttLib.tables._c_m_a_p import cmap_format_4
    from fontTools.ttLib.tables._g_l_y_f import GlyphCoordinates
    from fontTools.ttLib.tables.ttProgram import Program
    f = TTFont(sarabun()); cmap = f.getBestCmap(); glyf, hmtx = f["glyf"], f["hmtx"]; codes, value, body = {}, {}, []
    for i, text in enumerate(lines):
        text = re.sub("([\u0e48-\u0e4b]?)\u0e33", "\u0e4d\\1\u0e32", text); run, head = [], ""
        for ch in text:
            head = head if ch in thaimarks.MARKS or ch == "\u0e32" and run and run[-1][0] in "\u0e4d\u0e48\u0e49" and "\u0e4d" in "".join(c for c, _ in run[-2:]) else ch
            if ch not in codes:
                codes[ch] = len(codes) + 33; value[codes[ch]] = head
            run.append((ch, codes[ch]))
        body.append(b"BT /F %g Tf 1 0 0 1 40 %g Tm <%s> Tj ET" % (size, 250 - i * 40, "".join(f"{c:04X}" if two else f"{c:02X}" for _, c in run).encode()))
    order = [".notdef", *(cmap[ord(ch)] for ch in codes)]
    for g in {*order}:
        q = glyf[g]
        if q.isComposite():
            xy, ends, flags = q.getCoordinates(glyf); q.numberOfContours, q.coordinates, q.endPtsOfContours, q.flags = len(ends), xy, ends, flags; del q.components
        if q.numberOfContours > 0:
            q.coordinates = GlyphCoordinates([(round(x * wide), y) for x, y in q.coordinates]); q.program = Program(); q.program.fromBytecode(b""); q.recalcBounds(glyf)
    out = TTFont(); out.setGlyphOrder(order)
    out["head"], out["hhea"], out["maxp"], out["OS/2"], out["name"], out["post"] = (f[t] for t in ("head", "hhea", "maxp", "OS/2", "name", "post"))
    out["post"].formatType = 3.0; out["glyf"], out["loca"], out["hmtx"], out["cmap"] = (newTable(t) for t in ("glyf", "loca", "hmtx", "cmap"))
    out["glyf"].glyphs, out["glyf"].glyphOrder = {g: glyf[g] for g in order}, order
    out["hmtx"].metrics = {g: (round(hmtx[g][0] * wide), round(hmtx[g][1] * wide)) for g in order}
    t = cmap_format_4(4); t.platformID, t.platEncID, t.language, t.cmap = 3, 0, 0, {0xF000 + c: cmap[ord(ch)] for ch, c in codes.items()}
    out["cmap"].tableVersion, out["cmap"].tables = 0, [t]
    buf = io.BytesIO(); out.save(buf); d = pymupdf.open(); d.new_page(width=460, height=300); new = d.get_new_xref; up = f["head"].unitsPerEm
    file, desc, uni, font, sub = new(), new(), new(), new(), new()
    d.update_object(file, "<<>>"); d.update_stream(file, buf.getvalue())
    d.update_object(desc, f"<</Type/FontDescriptor/FontName/{name}/Flags 4/FontBBox[-500 -400 1200 1100]/ItalicAngle 0/Ascent 1000/Descent -300/CapHeight 700/StemV 80/FontFile2 {file} 0 R>>")
    pad = 4 if two else 2; rows = b"".join(b"<%0*X> <%0*X> <%s>\n" % (pad, c, pad, c, u.encode("utf-16-be").hex().encode()) for c, u in value.items())
    d.update_object(uni, "<<>>"); d.update_stream(uni, b"1 begincodespacerange <%s> <%s> endcodespacerange\n%d beginbfrange\n%sendbfrange\n" % (b"00" * (pad // 2), b"FF" * (pad // 2), len(value), rows))
    w = [round(out["hmtx"][cmap[ord(ch)]][0] * 1000 / up) for ch in codes]; last = 32 + len(codes)
    if two:
        gids = b"\0\0" * 33 + b"".join(k.to_bytes(2, "big") for k in range(1, len(order))); gid = new(); d.update_object(gid, "<<>>"); d.update_stream(gid, gids)
        d.update_object(sub, f"<</Type/Font/Subtype/CIDFontType2/BaseFont/{name}/CIDSystemInfo<</Registry(Adobe)/Ordering(Identity)/Supplement 0>>/FontDescriptor {desc} 0 R/CIDToGIDMap {gid} 0 R/W[33[{' '.join(map(str, w))}]]>>")
        d.update_object(font, f"<</Type/Font/Subtype/Type0/BaseFont/{name}/Encoding/Identity-H/DescendantFonts[{sub} 0 R]/ToUnicode {uni} 0 R>>")
    else:
        d.update_object(sub, "null")
        d.update_object(font, f"<</Type/Font/Subtype/TrueType/BaseFont/{name}/FirstChar 33/LastChar {last}/Widths[{' '.join(map(str, w))}]/FontDescriptor {desc} 0 R/ToUnicode {uni} 0 R>>")
    x = new(); d.update_object(x, "<<>>"); d.update_stream(x, b"\n".join(body)); d[0].set_contents(x)
    d.xref_set_key(d[0].xref, "Resources", f"<</Font<</F {font} 0 R>>>>")
    return pymupdf.open("pdf", d.tobytes())


def _said(d) -> list[str]:
    return [" ".join(normalize_thai(x).split()) for x in d[0].get_text().splitlines() if x.strip()]


@check("a file from Crystal Reports: vowels and tone marks listed as the consonant before them are read from their shapes, found and copied right, the page looks the same; a normal file is not touched; a mark that is not certain is reported")
def _(b):
    bad = []; back = LINES[::-1]                   # ลำดับกลับ: 'ทำ' มาก่อน า ตัวแรก = า ก็ถูกจดผิดด้วย
    for lines, two, wide, name in ((LINES, False, 1.15, "Zq-Form+5"), (back, True, 1.15, "Zq-Form+5"), (back, False, 1.0, "Sarabun+5"), (back, False, 0.85, "ABCDEF+ZqForm")):
        d = crystal(lines, name, wide, two); was, look = _said(d), d[0].get_pixmap(dpi=120).samples; real = thaimarks.solve
        if wide == 1.0:                            # มีฟอนต์นี้ในเครื่อง: รู้ค่าแน่นอนจากเส้นรอบรูป ไม่ต้องเดา
            thaimarks.solve = lambda runs, shapes: ({}, set())
        try:
            got = fix_document(d)
        finally:
            thaimarks.solve = real
        d = pymupdf.open("pdf", d.tobytes()); here = f"{name} x{wide} {'Type0' if two else 'TrueType'}"
        if was == lines or any("จำ" in x or "ทำ" in x for x in was):
            bad.append(f"{here}: the test page is not broken")
        if _said(d) != lines or got.unsure:
            bad.append(f"{here}: {[(x, y) for x, y in zip(lines, _said(d)) if x != y]}, not certain {got.unsure!r}")
        table = d.xref_stream(int(d.xref_get_key(d[0].get_fonts()[0][0], "ToUnicode")[1].split()[0]))
        if {len(x) for x in re.findall(rb"<([0-9A-F]+)> <", table.split(b"beginbfchar", 1)[1])} != {4 if two else 2} or (b"<00> <FF>" in table) == two:
            bad.append(f"{here}: the letter table has the wrong code length (Acrobat cannot read it)")
        if d[0].get_pixmap(dpi=120).samples != look or fix_document(d) != (0, 0):
            bad.append(f"{here}: the page changed, or it is repaired twice")
        ix = find.read_page(d[0]); hits = [len(find.find(ix, 0, t)) for t in ("จำกัด", "น้ำหนัก", "ลิขสิทธิ์", "บริษัท")]
        if hits != [1, 1, 1, 1]:
            bad.append(f"{here}: found {hits}")
        if name != "ABCDEF+ZqForm" and {s["font"] for bl in d[0].get_text("dict")["blocks"] for ln in bl["lines"] for s in ln["spans"]} != {name[:-2]}:
            bad.append(f"{here}: the font keeps the name with the number")
    plain = pymupdf.open(); p = plain.new_page(width=460, height=300)
    insert_text_box(p, pymupdf.Rect(40, 40, 420, 260), "ใหญ่ ฐาน ฎีกา ปฏิบัติ กฎุมพี กตัญญู ฤดู จำกัด น้ำ ก๎า " * 3, "@font-face{font-family:s;src:url(s.ttf);}*{font-family:s;font-size:14px}",
                    Path(sarabun()).read_bytes(), "s.ttf")
    plain = pymupdf.open("pdf", plain.tobytes()); was = plain[0].get_text()
    if thaimarks.rename(plain) or thaimarks.cure(plain) != (0, "") or plain[0].get_text() != was:
        bad.append("a normal file was changed")
    if thaimarks.rename(crystal(LINES[:1], "ABCDEF+2012")) or thaimarks.rename(crystal(LINES[:1], "Tahoma+5")) != 1:
        bad.append("which font names are put right")
    if thaimarks.solve(["ฟ\ue000"], {"\ue000": {"\u0e34": 0.9, "\u0e35": 0.89}})[1] != {"\ue000"} or thaimarks.solve(["บร\ue000ษัท"], {"\ue000": {"\u0e34": 0.8, "\u0e35": 0.9}}) != ({"\ue000": "\u0e34"}, set()):
        bad.append("certain and not certain are mixed up")
    return not bad, "; ".join(bad)[:900] or "4 kinds of files"


@check("a file from Crystal Reports in the window: selecting a line and Copy gives the same Thai text as on the page, a paragraph is edited with the real font of that name, doubt is written in the status line")
def _(b):
    bad = []; w = b.win(crystal(LINES, "Sarabun+5", 1.0)); pt = w.viewer.ptext(0)
    w.viewer.select_all(0); w._sel_action("copy", 0, w.viewer.sel_payload()); got = [" ".join(x.split()) for x in b.qa.clipboard().text().splitlines() if x.strip()]
    if got != LINES or not pt:
        bad.append(f"copied {[(x, y) for x, y in zip(LINES, got) if x != y] or got}")
    if w.dirty or "[" not in w.state_label.text():
        bad.append(f"opening it: {w.state_label.text()!r}, unsaved {w.dirty}")
    pa = next(p for p in T.paragraphs_on_page(w.doc[0]) if "ใบแจ้งหนี้" in p.text)
    r = T.BlockEditor(w.doc, pa).commit(pa.text.replace("ใบแจ้งหนี้", "ใบกำกับภาษี"), T.BlockOptions())
    if not r.ok or "Sarabun-Regular" not in r.font_label or "ใบกำกับภาษี" not in " ".join(_said(w.doc)):
        bad.append(f"edited: {r.font_kind} {r.font_label!r}, {_said(w.doc)}")
    real = thaimarks.solve
    thaimarks.solve = lambda runs, shapes: (lambda v: (v[0], set(list(v[0])[:1])))(real(runs, shapes))
    try:
        w = b.win(crystal(LINES)); text = w.state_label.text()
    finally:
        thaimarks.solve = real
    if "◌" not in text or not text.startswith("["):
        bad.append(f"doubt is not shown: {text!r}")
    return not bad, "; ".join(bad)[:900] or "ok"


@check("many Crystal Reports invoices in one file: every page reads right and is worked out by itself, so a file of a hundred invoices does not take a hundred times longer per page")
def _(b):
    from .pagetree import insert_pages
    one = [crystal(LINES[:3]), crystal(LINES[2:5], "Zq-Form+6"), crystal(LINES[3:], "Zq-Form+7", two=True)]; alone, sizes, real = [], [], thaimarks.solve
    try:
        thaimarks.solve = lambda runs, shapes: (sizes.append(len(shapes)), real(runs, shapes))[1]
        for d in one:
            c = pymupdf.open("pdf", d.tobytes()); fix_document(c); alone.append(c[0].get_text())
        most = max(sizes); sizes.clear(); d = pymupdf.open()
        for _k in range(8):
            for x in one:
                insert_pages(d, x)
        d = pymupdf.open("pdf", d.tobytes()); fix_document(d); wrong = [i + 1 for i in range(d.page_count) if d[i].get_text() != alone[i % 3]]
    finally:
        thaimarks.solve = real
    return d.page_count == 24 and not wrong and len(sizes) == 24 and max(sizes) <= most and alone[0] != one[0][0].get_text(), f"{d.page_count} pages, wrong {wrong}, worked out in {len(sizes)} parts of up to {max(sizes)} shapes (one page alone {most})"
