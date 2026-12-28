"""เทสต์รอบ v0.6.92: ของที่ลบแล้วต้องไม่ค้างในไฟล์ ของที่ไม่ได้แตะต้องอยู่ที่เดิม และสิ่งที่ทำหลังบันทึกต้องได้ผลเหมือนก่อนบันทึก.
ลงทะเบียนกับชุดเดียวกับ core/selftest_gui.py"""
from __future__ import annotations

import re
import time
from contextlib import nullcontext
from pathlib import Path

import pymupdf

from . import blackout, clean, keepall, objects, pagetools, pagetree
from .selftest_gui import Fakes, check, pages_doc, sarabun

_RED, _BLUE, _GREEN = (204, 0, 0), (0, 0, 204), (0, 136, 0)
_SPOT = pymupdf.Rect(100, 100, 220, 150)


def _plain(rgb, w=120, h=50, alpha=True) -> pymupdf.Pixmap:
    q = pymupdf.Pixmap(pymupdf.csRGB, (0, 0, w, h), alpha); q.clear_with(255); q.set_rect(q.irect, (*rgb, 255) if alpha else rgb)
    return q


def _inside(data: bytes, rgb) -> int:
    """กี่รูปในไฟล์ที่ยังมีสีนี้ (ไม่ว่ามีหน้าไหนวาดหรือไม่)."""
    d, n = pymupdf.open("pdf", data), 0
    for x in range(1, d.xref_length()):
        if d.xref_is_stream(x) and "/Image" in d.xref_object(x, compressed=True):
            s = pymupdf.Pixmap(d, x); n += any(tuple(s.samples[k:k + 3]) == rgb for k in range(0, len(s.samples) - 3, s.n * 7))
    return n


def _one_list(kind: str) -> pymupdf.Document:
    """4 หน้าใช้ทะเบียนรูปร่วมกัน (ไฟล์จากโปรแกรมอื่น หรือไฟล์ที่บันทึกแล้ว) — รูปแดงวาดเฉพาะหน้า 2."""
    d = pymupdf.open(); [d.new_page().insert_text((50, 50), "page") for _ in range(4)]
    d[1].insert_image(_SPOT, pixmap=_plain(_RED, alpha=False)); xo = d.xref_get_key(d[1].xref, "Resources/XObject")[1]; x = d.get_new_xref()
    d.update_object(x, xo if xo.startswith("<<") else d.xref_object(int(xo.split()[0])))
    for p in d:
        font = d.xref_get_key(p.xref, "Resources/Font")[1]; d.xref_set_key(p.xref, "Resources", f"<</Font {font}/XObject {x} 0 R>>")
    if kind != "picture list":
        r = d.get_new_xref(); d.update_object(r, d.xref_get_key(d[0].xref, "Resources")[1])
        for p in d:
            d.xref_set_key(p.xref, "Resources", "null" if kind == "page tree" else f"{r} 0 R")
        if kind == "page tree":
            d.xref_set_key(int(d.xref_get_key(d[0].xref, "Parent")[1].split()[0]), "Resources", f"{r} 0 R")
    return pymupdf.open("pdf", d.tobytes())


@check("pages that share one list of pictures: a picture that is blacked out, deleted, or on a page that is left out or deleted is not in the saved file any more; the other pages look the same")
def _(b):
    bad = []

    def leave(d):
        return pagetree.remove_pages(d, [1], d.tobytes())[0]
    for kind in ("one register", "page tree", "picture list"):
        if [len(p.get_images()) for p in _one_list(kind)] != [1] * 4 or _inside(_one_list(kind).tobytes(), _RED) != 1:
            bad.append((kind, "the test file is not what it should be")); continue
        for what, fn, left in (("copy page 3", lambda d: pagetree.copy_pages(d, [2]), 0), ("copy page 2", lambda d: pagetree.copy_pages(d, [1]), 1), ("delete page 2", leave, 0),
                               ("black out", lambda d: blackout.black_out(d[1], _SPOT + (-9, -9, 9, 9)) and None, 0), ("black out half", lambda d: blackout.black_out(d[1], pymupdf.Rect(90, 90, 160, 160)) and None, 1),
                               ("delete picture", lambda d: objects.delete_object(d[1], objects.image_objects(d[1])[0]) and None, 0)):
            d = _one_list(kind); d = fn(d) or d; n = _inside(keepall.packed(d), _RED); bad += [(kind, what, f"{n} left, should be {left}")] * (n != left)
            z = pymupdf.open("pdf", keepall.packed(d)); bad += [(kind, what, "text of a page is gone")] * any("page" not in p.get_text() for p in z)
        old = _one_list(kind); [old.update_stream(x, re.sub(rb"/\S+ Do", b"", old.xref_stream(x))) for x in old[1].get_contents()]      # ไฟล์ที่ปิดทับไว้ด้วยรุ่นก่อน v0.6.92: รูปยังค้างอยู่
        n = clean.scan(old).count.get("unseen"), _inside(clean.clean(old, {"unseen"}).tobytes(), _RED), clean.scan(_one_list(kind)).count.get("unseen")
        bad += [(kind, "remove hidden information", n)] * (n != (1, 0, None))
        d = _one_list(kind); d[2].insert_image(_SPOT, pixmap=_plain(_BLUE, alpha=False)); pagetree.insert_pages(d, pagetree.copy_pages(pages_doc(1), [0]), start_at=4)
        bad += [(kind, "picture added to page 3 goes along with page 4")] * (_inside(keepall.packed(pagetree.copy_pages(d, [3])), _BLUE) > 0)
        pagetools.place_stamp(d[3], _file(b, "own", _GREEN), _SPOT); bad += [(kind, "signature listed on other pages")] * any(len(p.get_images()) > 1 + (p.number == 2) for p in list(d)[:3])
    return not bad, str(bad[:6] or "nothing left behind")


def _file(b, name: str, rgb) -> Path:
    f = Path(b.dir) / f"{name}.png"; _plain(rgb).save(str(f)); return f


def _borrowing(kind) -> pymupdf.Document:
    """หน้า 1 ไม่ได้วาดรูปเอง แต่ตราประทับ / ลวดลายเติมพื้น / ฟอร์มซ้อน ที่ไม่มีทะเบียนของตัวเอง ใช้รูปจากทะเบียนของหน้า."""
    d = pymupdf.open(); d.new_page(width=300, height=300); d.new_page(width=300, height=300); p = d[0]; p.insert_image((200, 200, 240, 240), pixmap=_plain(_RED, alpha=False))
    name, body = p.get_images(full=True)[0][7], p.get_contents()[-1]; do = f"q 90 0 0 90 50 160 cm /{name} Do Q".encode()
    for c in p.get_contents():
        d.update_stream(c, b" ")
    if kind == "stamp":
        a = p.add_rect_annot((50, 50, 140, 140)); a.update(); ap = int(d.xref_get_key(a.xref, "AP/N")[1].split()[0]); d.xref_set_key(ap, "Resources", "null"); d.update_stream(ap, do)
    elif kind == "pattern":
        x = d.get_new_xref(); d.update_object(x, "<</Type/Pattern/PatternType 1/PaintType 1/TilingType 1/BBox[0 0 300 300]/XStep 300/YStep 300>>"); d.update_stream(x, do)
        d.xref_set_key(p.xref, "Resources/Pattern", f"<</P0 {x} 0 R>>"); d.update_stream(body, b"/Pattern cs /P0 scn 0 0 300 300 re f")
    else:
        inner, outer = d.get_new_xref(), d.get_new_xref(); form = "/Type/XObject/Subtype/Form/BBox[0 0 300 300]"
        d.update_object(inner, f"<<{form}>>"); d.update_stream(inner, do); d.update_object(outer, f"<<{form}>>"); d.update_stream(outer, b"/Inner Do")
        d.xref_set_key(p.xref, "Resources/XObject/Inner", f"{inner} 0 R"); d.xref_set_key(p.xref, "Resources/XObject/Outer", f"{outer} 0 R"); d.update_stream(body, b"/Outer Do")
    return pymupdf.open("pdf", d.tobytes())


@check("a stamp, a pattern or a form that uses a picture from the list of its page: the picture stays when pages are copied, deleted or cleaned")
def _(b):
    bad = []
    for kind in ("stamp", "pattern", "form in a form"):
        d = _borrowing(kind); want = d[0].get_pixmap().samples; left = pagetree.remove_pages(_borrowing(kind), [1], d.tobytes())[0]
        bad += [(kind, "the picture is not drawn, the check proves nothing")] * (want.count(bytes(_RED)) < 4000); bad += [(kind, "counted as hidden")] * ("unseen" in clean.scan(d).count)
        for name, o in (("copy", pagetree.copy_pages(d, [0])), ("delete the other page", left), ("clean", clean.clean(d, {"unseen"}))):
            bad += [(kind, name, "picture gone")] * (pymupdf.open("pdf", keepall.packed(o))[0].get_pixmap().samples != want)
    return not bad, str(bad or "ok")


@check("a signature placed again after saving, deleting its page, blacking it out …: the right picture on the screen and in the file, the same one and another one")
def _(b):
    one, two = _file(b, "one", _RED), _file(b, "two", _BLUE); bad = []; at = lambda d, i: d[i].get_pixmap().pixel(160, 125)
    with Fakes(b) as fk:
        for again in (True, False):
            w = b.win(pages_doc(5)); w.cur.path = Path(fk.out()); f = str(w.cur.path)
            for i in range(5):                      # วาง บันทึก วางหน้าถัดไป บันทึก …
                w.stamp_path, want = (one, _RED) if again or i % 2 == 0 else (two, _BLUE); w.set_mode("stamp"); w._on_page_action("stamp", i, pymupdf.Rect(_SPOT)); b.pump(20)
                bad += [("page", i + 1, "same" if again else "other", at(w.doc, i), w.state_label.text()[:80])] * (at(w.doc, i) != want)
                w._write(f); bad += [("file, page", i + 1, at(pymupdf.open(f), i))] * (at(pymupdf.open(f), i) != want)
            w.dirty = False
        bad += [("message", fk.seen)] * bool(fk.seen)
    for what, fn in (("page deleted", lambda d: pagetree.remove_pages(d, [1], d.tobytes())[0]), ("picture deleted", lambda d: objects.delete_object(d[1], objects.image_objects(d[1])[0]) and None),
                     ("blacked out", lambda d: blackout.black_out(d[1], _SPOT) and None), ("half blacked out", lambda d: blackout.black_out(d[1], pymupdf.Rect(90, 90, 160, 160)) and None),
                     ("packed", lambda d: keepall.packed(d) and None), ("pages chosen", lambda d: pagetree.select_pages(d, [0, 2, 3, 4]))):
        for f, want in ((one, _RED), (two, _BLUE)):
            d = pages_doc(5); pagetools.place_stamp(d[1], one, pymupdf.Rect(_SPOT)); d = fn(d) or d; pagetools.place_stamp(d[2], f, pymupdf.Rect(_SPOT))
            got = at(d, 2), at(pymupdf.open("pdf", keepall.packed(d)), 2); bad += [(what, f.stem, got)] * (got != (want, want))
    d = pages_doc(3); pagetools.place_stamp(d[1], one, pymupdf.Rect(_SPOT)); d.add_ocg("x"); ids = [d.page_xref(i) for i in range(3)] + [d[1].get_images()[0][0]]; pagetree.remove_pages(d, [0], d.tobytes()); keepall.packed(d)
    bad += [("saving renumbered the open document", ids)] * ([d.page_xref(i) for i in range(2)] + [d[0].get_images()[0][0]] != ids[1:])
    return not bad, str(bad[:4] or "ok")


# ---------------------------------------------------------------- ลบคำกลางบรรทัด
_LINE = {"kern": b"[(Orig)-120(inal WOR)80(DS he)-300(re 123)(45 end)] TJ", "one string": b"[(Original WORDS here 12345 end)] TJ", "escapes": rb"[(Ori\(gi\)nal W\\ORDS \150ere 12345 end)] TJ",
         "spaced": b"2 Tc 5 Tw [(Original WORDS here 12345 end)] TJ", "narrow": b"80 Tz [(Original WORDS here 12345 end)] TJ", "plain": b"(Original WORDS here 12345 end) Tj",
         "pieces": b"(Orig) Tj (inal WORDS) Tj 1 Tc (h) Tj (ere 12) Tj (345 end) Tj", "quotes": b"16 TL (Original) Tj (WORDS here) ' 3 1 (12345 end) \"",
         "Japanese": b"[<" + "神戸港KOBE貨物12ﾃｽﾄ輸入".encode("cp932").hex().encode() + b">] TJ", "Chinese": b"[<" + "上海港SHA货物12进口公司".encode("gbk").hex().encode() + b">] TJ"}
_CJK = ("<</Type/Font/Subtype/Type0/BaseFont/{0}/Encoding/{1}/DescendantFonts[<</Type/Font/Subtype/CIDFontType0/BaseFont/{0}/CIDSystemInfo<</Registry(Adobe)/Ordering({2})/Supplement 2>>/DW 1000"
        "/FontDescriptor<</Type/FontDescriptor/FontName/{0}/Flags 4/FontBBox[0 -200 1000 900]/ItalicAngle 0/Ascent 800/Descent -200/CapHeight 700/StemV 80>>>>]>>")


def _line(kind: str, form: bool, pages=1) -> pymupdf.Document:
    d = pymupdf.open(); font = {"Japanese": _CJK.format("HeiseiMin-W3", "90ms-RKSJ-H", "Japan1"), "Chinese": _CJK.format("STSong-Light", "GBK-EUC-H", "GB1")}.get(kind, "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>")
    res = f"<</Font<</F {font}>>>>"; body = b"BT /F 18 Tf 90 642 Td " + _LINE[kind] + b" ET"; f = d.get_new_xref(); d.update_object(f, f"<</Type/XObject/Subtype/Form/BBox[0 0 595 842]/Resources {res}>>"); d.update_stream(f, body)
    for _i in range(pages):
        p = d.new_page(); c = d.get_new_xref(); d.update_object(c, "<<>>"); d.update_stream(c, b"q /Fm Do Q" if form else body); p.set_contents(c)
        d.xref_set_key(p.xref, "Resources", f"<</XObject<</Fm {f} 0 R>>>>" if form else res)
    return pymupdf.open("pdf", d.tobytes())


def _spots(p) -> list:
    """[(ตัวอักษร, กรอบแคบบนตัวนั้นตัวเดียว)] ของตัวที่ตาเห็น."""
    mid = lambda q: q[0] + (q[2] - q[0]) * 0.35                          # ตัวครึ่งความกว้างของญี่ปุ่น: หมึกอยู่ครึ่งซ้าย
    return [(c["c"], pymupdf.Rect(mid(c["bbox"]) - 0.6, c["origin"][1] - 5, mid(c["bbox"]) + 0.6, c["origin"][1] - 1))
            for bl in p.get_text("rawdict")["blocks"] for ln in bl.get("lines", []) for s in ln["spans"] for c in s["chars"] if c["c"].strip()]


def _letters(p) -> list:
    return [(c["c"], round(c["origin"][0], 1), round(c["origin"][1], 1)) for bl in p.get_text("rawdict")["blocks"] for ln in bl.get("lines", []) for s in ln["spans"] for c in s["chars"]]


@check("a word in the middle of a line is erased or blacked out: every other letter stays where it was (one letter or a whole word, all ways of writing a line, Thai, Japanese, Chinese, inside a form two pages use); a box whose edge cuts a letter works too")
def _(b):
    bad = []
    for kind in _LINE:
        for form in (False, True):
            src = _line(kind, form, 2 if form else 1).tobytes(); full = _letters(pymupdf.open("pdf", src)[0]); n = 0
            for x in range(96, 180, 9):
                d = pymupdf.open("pdf", src); pagetree.erase_rects(d[0], [pymupdf.Rect(x + 0.4, 150, x + 61, 230)]); d = pymupdf.open("pdf", d.tobytes(garbage=3)); now = _letters(d[0])
                n += len(now) < len(full); moved = [c for c in now if c not in full]; bad += [(kind, form, x, "moved", moved[:2])] * bool(moved)
                if form:
                    bad += [(kind, x, "the other page changed")] * (_letters(d[1]) != full or not any(re.sub(rb"\s", b"", d.xref_stream(f[0]) or b"").count(b"(") <= _LINE[kind].count(b"(") for f in d.get_page_xobjects(1)))
            bad += [(kind, form, "nothing was erased")] * (n < 8)
            for c, box in _spots(pymupdf.open("pdf", src)[0]):                # ตัวเดียว: MuPDF 1.28 ลืมระยะของมันแม้ในคำสั่ง Tj ธรรมดา
                d = pymupdf.open("pdf", src); pagetree.erase_rects(d[0], [box]); now = [q for q in _letters(d[0]) if q[0].strip()]; was = [q for q in full if q[0].strip()]
                bad += [(kind, form, f"one letter {c}", len(was) - len(now), [q for q in now if q not in was][:2])] * (len(now) != len(was) - 1 or any(q not in was for q in now))
    for text, font in (("Original WORDS here 12345 iiillmmm", None), ("ที่อยู่ WAREHOUSE กรุงเทพ 12345 iiillm", sarabun())):
        d = pymupdf.open(); p = d.new_page(); font and p.insert_font("S", font); p.insert_text((90, 200), text, fontname="S" if font else "helv", fontsize=18); src = d.tobytes(); full = _letters(pymupdf.open("pdf", src)[0]); no = 0
        for k in range(24):                         # ขอบกรอบตัดผ่านตัวอักษรทุกตำแหน่ง: ต้องปิดได้เสมอ
            d = pymupdf.open("pdf", src); r = pymupdf.Rect(100 + k * 1.3, 180, 177 + k * 1.3, 206)
            try:
                blackout.black_out(d[0], r)
            except ValueError as e:
                no += 1; bad += [("refused", text[:8], k, str(e)[-60:])] * (no == 1); continue
            moved = [c for c in _letters(d[0]) if c not in full]; bad += [("moved", text[:8], k, moved[:2])] * bool(moved)
            bad += [("not black", k)] * (d[0].get_pixmap().pixel(int(r.x0 + r.x1) // 2, 193) != (0, 0, 0))
    return not bad, str(bad[:5] or "ok")


def _bold(form: bool) -> pymupdf.Document:
    """ตัวหนาแบบ Crystal Reports / Word: ระบายแล้วลากเส้นขอบบางๆ (2 Tr) บนหน้าที่มีเส้นตารางหนากว่า และค่าที่ตั้งไว้ก่อน/หลัง q Q."""
    body = (b"6 w 60 700 m 300 700 l S BT /F 20 Tf 60 640 Td (Edit this line) Tj 0 -60 Td 2 Tr 0 J 0.3 w (BOLD HEADING) Tj 0 Tr ( plain) Tj ET "
            b"q 1.2 w BT /F 20 Tf 2 Tr 60 520 Td (thick) Tj ET Q BT /F 20 Tf 2 Tr 60 460 Td (thin again) Tj ET 60 420 m 300 420 l S q 4 w 60 400 m 300 400 l S Q "
            b"2 w q 0.4 w BT /F 20 Tf 2 Tr 60 360 Td (inner) Tj ET Q BT /F 20 Tf 2 Tr 60 320 Td (after inner) Tj ET")
    d = pymupdf.open(); p = d.new_page(); res = "<</Font<</F<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>>>>>"; f, c = d.get_new_xref(), d.get_new_xref()
    d.update_object(f, f"<</Type/XObject/Subtype/Form/BBox[0 0 595 842]/Resources {res}>>"); d.update_stream(f, body); d.update_object(c, "<<>>"); d.update_stream(c, b"q /Fm Do Q" if form else body)
    p.set_contents(c); d.xref_set_key(p.xref, "Resources", f"<</XObject<</Fm {f} 0 R>>>>" if form else res)
    return pymupdf.open("pdf", d.tobytes())


@check("bold made by drawing round the letters (Crystal Reports, Word): its thickness stays when another line is edited, deleted, blacked out or moved and when the file is cleaned, on the page and inside a form")
def _(b):
    from . import layers, textfix, textmove
    from .textedit import lines_on_page
    bad, below = [], pymupdf.Rect(0, 215, 595, 842)                           # ทุกอย่างใต้บรรทัดที่แก้
    look = lambda d: d[0].get_pixmap(dpi=100, clip=below).samples

    def moved(d):
        ln = next(ln for ln in lines_on_page(d[0]) if ln.text.startswith("Edit")); textmove.lift(d[0], [ln])(200, -60)

    def bold_moved(d):                                                       # ย้ายตัวหนาเอง: หน้าตาเดิมที่ที่ใหม่ (288 pt = 400 จุดภาพพอดี)
        for start, top in (("thick", 300), ("thin", 360), ("after", 500)):
            part = lambda x: d[0].get_pixmap(dpi=100, clip=(55 + x, top, 180 + x, top + 28)).samples
            was = part(0); textmove.lift(d[0], [next(ln for ln in lines_on_page(d[0]) if ln.text.startswith(start))])(288, 0)
            off = sum(abs(x - y) > 60 for x, y in zip(was, part(288))); bad.extend([(form, start, "the bold word itself looks different after moving", off)] * (off > 60))
    for form in (False, True):
        first = look(_bold(form)); fat, kept = _bold(form), textfix.strokes_kept
        textfix.strokes_kept = lambda *a: nullcontext()
        try:
            pagetree.erase_rects(fat[0], [pymupdf.Rect(62, 185, 66, 200)], images=0, graphics=0)
        finally:
            textfix.strokes_kept = kept
        if look(fat) == first:                                                # MuPDF แก้เองแล้ว: ถอด strokes_kept ได้
            bad.append((form, "MuPDF keeps the thickness by itself now, the check proves nothing"))
        for name, how in (("a letter erased", lambda d: pagetree.erase_rects(d[0], [pymupdf.Rect(62, 185, 66, 200)], images=0, graphics=0)), ("blacked out", lambda d: blackout.black_out(d[0], pymupdf.Rect(60, 180, 120, 208))),
                          ("cleaned", lambda d: clean.clean(d, {"ocr"})), ("copied layer", layers.slim), ("moved", moved), ("bold moved", bold_moved)):
            d = _bold(form); d = how(d) if name in ("cleaned", "copied layer") else (how(d), d)[1]; d = d if isinstance(d, pymupdf.Document) else pymupdf.open("pdf", d)
            off = sum(abs(x - y) > 60 for x, y in zip(first, look(d))) if name != "bold moved" else 0
            bad += [(form, name, "points that look different", off)] * (off > 0)
            q = pymupdf.open("pdf", keepall.packed(d)); bad += [(form, name, "helper marks left in the file")] * any(textfix._PIN in (q.xref_stream(x) or b"") for x in range(1, q.xref_length()) if q.xref_is_stream(x))
    return not bad, str(bad[:5] or "ok")


@check("a page with its own unit (UserUnit): the black box and the paper colour cover exactly the box that was drawn")
def _(b):
    from .textedit import paint_over
    bad = []
    for unit in ("0.5", "1.5", "2"):
        for turn in (0, 90):
            for what in ("black", "paint"):
                d = pymupdf.open(); d.new_page(); d.xref_set_key(d[0].xref, "UserUnit", unit); d.xref_set_key(d[0].xref, "Rotate", str(turn)); d = pymupdf.open("pdf", d.tobytes()); p = d[0]
                f = pagetree.flat_rect(p); r = pymupdf.Rect(f.width * 0.2, f.height * 0.4, f.width * 0.6, f.height * 0.5)
                blackout.black_out(p, r) if what == "black" else paint_over(p, r, (0, 0, 0)); p = d[0]; k = 300 / p.rect.width; q = p.get_pixmap(matrix=pymupdf.Matrix(k, k)); want = (r * p.rotation_matrix).normalize() * k
                dark = [(x, y) for y in range(0, q.height, 2) for x in range(0, q.width, 2) if q.pixel(x, y) == (0, 0, 0)]
                got = pymupdf.Rect(min(x for x, _y in dark), min(y for _x, y in dark), max(x for x, _y in dark), max(y for _x, y in dark)) if dark else pymupdf.Rect()
                bad += [(unit, turn, what, tuple(round(v) for v in got), tuple(round(v) for v in want))] * (not dark or any(abs(g - v) > 5 for g, v in zip(got, want)))
    return not bad, str(bad[:4] or "ok")


@check("very small pages (labels): header and footer, a clicked signature and a clicked comment all stay on the page and do not cover each other")
def _(b):
    st, bad = _file(b, "s", _RED), []
    for W, H in ((150, 100), (100, 60), (80, 30), (60, 90)):
        d = pymupdf.open(); d.new_page(width=W, height=H); pagetools.add_header_footer(d, [0], pagetools.HeaderFooter(slots={"hc": "T", "fc": "B"})); at = {x[4]: pymupdf.Rect(x[:4]) for x in d[0].get_text("words")}
        ok = set(at) == {"T", "B"} and all(r.y0 > -3 and r.y1 < H + 3 for r in at.values()) and at["T"].y0 < at["B"].y0
        bad += [((W, H), {k: tuple(map(round, r)) for k, r in at.items()})] * (not ok)
        r = pagetools.place_stamp(d[0], st, pymupdf.Rect(W / 2, H / 2, W / 2, H / 2)); bad += [((W, H), "signature", tuple(map(round, r)))] * (not d[0].rect.contains(r))
        w = b.win(pymupdf.open("pdf", d.tobytes())); w.set_mode("comment"); w._tb_new(0, pymupdf.Rect(W - 8, H / 2, W - 8, H / 2)); ed = w.viewer.inline; ed.insertPlainText("ab"); w.viewer.finish_inline(); b.pump(30)
        p = w.doc[0]; a = next(p.annots(), None); bad += [((W, H), "comment", a and tuple(map(round, a.rect)))] * (a is None or a.rect.x0 < -2 or a.rect.x1 > W + 2); w.dirty = False
    return not bad, str(bad[:4] or "ok")


# ---------------------------------------------------------------- เปิดโปรแกรม ไฟล์ตั้งค่า คลังลายเซ็น
@check("many files opened at once: one program takes them all, also while it is still starting; a second start hands over and leaves; the next start after closing works")
def _(b):
    import os
    import threading
    from .single import Door
    bad, n = [], f"PDFThai-test-{os.getpid()}-{id(b)}"; lock = Path(b.dir) / "open.lock"; new = lambda: Door(n, lock)
    first = new(); bad += ["the first did not open"] * (not first.enter(["a.pdf"])); got = {}

    def start(k):
        got[k] = new().enter([f"{k}.pdf"])
    ts = [threading.Thread(target=start, args=(k,)) for k in range(4)]; [t.start() for t in ts]
    b.until(lambda: not any(t.is_alive() for t in ts), 15); b.pump(50); [t.join(5) for t in ts]
    bad += [f"others: {got}, files {first.files}"] * (list(got.values()) != [False] * 4 or sorted(first.files) != ["0.pdf", "1.pdf", "2.pdf", "3.pdf", "a.pdf"])
    late = []; server = first.hand_over(lambda: late.extend(__import__("core.single", fromlist=["read"]).read(server)))       # หน้าต่างหลักเปิดแล้ว
    t = threading.Thread(target=start, args=("late",)); t.start(); b.until(lambda: late and not t.is_alive(), 10); t.join(5); bad += [f"after the window opened: {late}"] * (late != ["late.pdf"] or got["late"])
    def slow_one():                                   # เครื่องหนัก: ต่อสายได้แล้ว อีกครู่หนึ่งถึงได้ส่ง
        from PySide6.QtNetwork import QLocalSocket
        c = QLocalSocket(); c.connectToServer(n); c.waitForConnected(2000); time.sleep(1.2); c.write(b"slow.pdf\n\0"); c.waitForBytesWritten(1000); got["answer"] = b""
        for _k in range(100):                         # รอสั้นๆ หลายครั้ง: รอยาวครั้งเดียวในเธรด = ตัวรับในโปรแกรมเดียวกันขยับไม่ได้
            c.waitForReadyRead(20); got["answer"] += bytes(c.readAll()); time.sleep(0.005)
            if got["answer"]:
                break
    late.clear(); t = threading.Thread(target=slow_one); t.start(); b.until(lambda: late and not t.is_alive(), 10); t.join(5); bad += [f"a slow sender: {late}, answer {got.get('answer')}"] * (late != ["slow.pdf"] or got.get("answer") != b"ok")
    from . import single                              # ตัวที่เปิดอยู่ตัดสายโดยไม่ตอบ = ยังไม่ได้รับ ต้องส่งใหม่
    late.clear(); keep, cuts = single.read, []

    def hang_up(srv):
        cuts.append(srv.nextPendingConnection().close()); return []
    single.read = hang_up; t = threading.Thread(target=start, args=("cut",)); t.start(); b.until(lambda: cuts, 5); single.read = keep
    b.until(lambda: "cut.pdf" in late and not t.is_alive(), 10); t.join(5)
    bad += [f"cut off, not sent again: {late}"] * ("cut.pdf" not in late or got.get("cut"))
    late.clear(); t0 = time.monotonic(); keep, single.PATIENCE = single.PATIENCE, 0.3             # ตัวที่เปิดอยู่กำลังทำงานหนัก ไม่ได้อ่าน: เงียบ = ยังไม่ถึงมือ ห้ามถือว่าส่งแล้ว
    try:
        busy = new().give(["busy.pdf"], time.monotonic() + 0.8); took = time.monotonic() - t0
    finally:
        single.PATIENCE = keep
    bad += [f"nobody answered but the file counts as handed over: {busy}, waited {took:.1f}s"] * (busy or not 0.7 < took < 3); b.pump(200)
    late.clear(); t = threading.Thread(target=start, args=("wait",)); t.start(); time.sleep(4.0); waited = t.is_alive()      # นานกว่า PATIENCE: ยังรออยู่ แล้วได้ไฟล์เมื่อว่าง
    b.until(lambda: "wait.pdf" in late and not t.is_alive(), 10); t.join(5); bad += [f"busy for four seconds: waited {waited}, got {late}, own window {got.get('wait')}"] * (not waited or late != ["wait.pdf"] or got.get("wait") is not False)
    server.close(); first.leave(); again = new(); bad += ["cannot open again after closing"] * (not again.enter([])); again.leave()
    slow = new(); held = slow.lock.tryLock(0); other = new(); out = {}

    def other_one():                                  # ตัวแรกได้ล็อกแต่ยังไม่รับไฟล์: อีกตัวรอ. ใครชนะก็ต้องอ่านสายต่อ เหมือนโปรแกรมจริง
        out["late"] = other.enter(["x.pdf"])
        while out["late"] and "end" not in out:
            other.server.waitForNewConnection(20); time.sleep(0.01)
        out["files"] = list(other.files); other.leave()
    t = threading.Thread(target=other_one); t.start(); b.pump(400)
    waiting = t.is_alive(); slow.lock.unlock(); ok = slow.enter(["first.pdf"]); out["end"] = 1; b.until(lambda: not t.is_alive(), 10); b.pump(50); t.join(5)
    has = sorted(slow.files if ok else out.get("files", [])); one = (ok, out.get("late")) in ((True, False), (False, True)) and has == ["first.pdf", "x.pdf"]
    bad += [f"started together: held {held}, waited {waiting}, {ok} / {out}, files {has}"] * (not (held and waiting and one)); slow.leave()
    return not bad, str(bad or "ok")


@check("settings file: a value is written whole or not at all, the others stay; a file that is damaged, holds something else or is held by another program never stops the program or empties the settings")
def _(b):
    import json
    import os
    from . import chrome, i18n, recent
    keep, f, bad = i18n._settings_path, Path(b.dir) / "set" / "settings.json", []; real, read = os.replace, Path.read_text
    i18n._settings_path = lambda: f
    try:
        bad += ["first value"] * (not i18n.put(a=1) or json.loads(f.read_text(encoding="utf-8")) != {"a": 1}); i18n.put(b=[2]); bad += ["second value"] * (json.loads(f.read_text(encoding="utf-8")) != {"a": 1, "b": [2]})
        for text in ("", "{\"a\": 1", "[1, 2]", "null", '{"recent": 5, "theme": ["x"], "lang": 3}', '{"recent": [1, null, ["x"], {"a": 1}]}'):
            f.write_text(text, encoding="utf-8")
            try:
                i18n.get_lang(); chrome.get_theme(); recent.items(); recent.add(str(f)); w = b.win(pages_doc(1)); w.dirty = False
                bad += [f"{text!r}: {json.loads(f.read_text(encoding='utf-8'))}"] * (not isinstance(json.loads(f.read_text(encoding="utf-8")), dict))
            except Exception as e:
                bad.append(f"{text!r}: {type(e).__name__} {e}")
        f.write_text('{"a": 1, "b": 2}', encoding="utf-8"); n = []

        def busy(*a):
            n.append(1)
            if len(n) < 3:
                raise PermissionError("held")
            return real(*a)
        os.replace = busy; bad += ["held for a moment"] * (not i18n.put(c=3) or json.loads(f.read_text(encoding="utf-8")) != {"a": 1, "b": 2, "c": 3})
        os.replace = lambda *a: (_ for _ in ()).throw(PermissionError("held")); bad += ["held for long"] * (i18n.put(c=4) or json.loads(f.read_text(encoding="utf-8")) != {"a": 1, "b": 2, "c": 3} or len(list(f.parent.iterdir())) != 1); os.replace = real

        def shut(self, *a, **k):
            if self == f:
                raise PermissionError("held")
            return read(self, *a, **k)
        Path.read_text = shut; ok = i18n.put(c=5); Path.read_text = read; bad += ["could not be read: the other settings are gone"] * (ok or json.loads(f.read_text(encoding="utf-8")) != {"a": 1, "b": 2, "c": 3})
    finally:
        i18n._settings_path, os.replace, Path.read_text = keep, real, read
    return not bad, str(bad or "ok")


@check("signature photographed with a phone (grey or yellow paper, a shadow over it, 12 million points): the paper is clear everywhere, the ink stays, and the PDF does not grow by megabytes")
def _(b):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QBrush, QColor, QImage, QLinearGradient, QPainter, QPen, QPolygonF
    bad = []; W, H = 1600, 1000

    def photo(a, z, warm=(1, 1, 1), shadow=0.0, size=(W, H)):
        im = QImage(W, H, QImage.Format_RGB32); g = QLinearGradient(0, 0, W, H * 0.6); c = lambda v: QColor(*(min(255, int(v * k)) for k in warm)); g.setColorAt(0, c(a)); g.setColorAt(1, c(z)); p = QPainter(im); p.fillRect(im.rect(), QBrush(g)); p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(int(25 * a / 255), int(40 * a / 255), int(130 * a / 255)), 16)); p.drawPolyline([QPointF(300 + 100 * i, 350 if i % 2 else 650) for i in range(11)])
        if shadow:
            p.setPen(Qt.NoPen); p.setBrush(QColor(0, 0, 0, int(255 * shadow))); p.drawPolygon(QPolygonF([QPointF(W * 0.7, 0), QPointF(W, 0), QPointF(W, H), QPointF(W * 0.45, H)]))
        p.end(); f = str(Path(b.dir) / f"photo{len(list(Path(b.dir).glob('photo*')))}.jpg"); im.scaled(*size).save(f, "JPG", 88); return f
    for name, f in (("evening", photo(190, 120)), ("very dark", photo(110, 70)), ("yellow paper", photo(240, 215, (1, 0.93, 0.55))), ("shadow", photo(230, 190, shadow=0.35)), ("12 MP", photo(215, 160, size=(4000, 3000)))):
        out = pagetools.add_stamp_from_image(f, "p " + name); q = pymupdf.Pixmap(str(out)); w, h, a = q.width, q.height, q.samples[3::4]; at = lambda x, y: a[int(y * h / H) * w + int(x * w / W)]
        paper = [at(x, y) for x in range(20, W, 90) for y in (30, 150, 250, 760, 850, 960)]; thick = [at(300 + 100 * i, (350 if i % 2 else 650) + (6 if i % 2 else -6)) for i in range(1, 10)]
        hazy = sum(v > 0 for v in paper) / len(paper); bad += [f"{name}: paper not clear at {hazy:.0%}"] * (hazy > (0.08 if name == "shadow" else 0.0)); bad += [f"{name}: ink {thick}"] * (min(thick) < 200)
        d = pages_doc(1); n = len(keepall.packed(d)); pagetools.place_stamp(d[0], out, pymupdf.Rect(_SPOT)); grown = len(keepall.packed(d)) - n; bad += [f"{name}: the file grew by {grown // 1024} KB"] * (grown > 900_000 or max(w, h) > pagetools.STAMP_MAX)
        out.unlink()
    return not bad, str(bad or "ok")


@check("a damaged picture in the signature list: the window opens, says so in words, the others can be used, it can be deleted; a picture is stored whole or not at all")
def _(b):
    from PySide6.QtWidgets import QMessageBox
    from .dialogs import StampDialog
    from .i18n import tr
    good, broken = pagetools.stamp_dir() / "good one.png", pagetools.stamp_dir() / "cut off.png"; _plain(_RED).save(str(good)); broken.write_bytes(good.read_bytes()[:60]); (pagetools.stamp_dir() / "folder.png").mkdir(exist_ok=True); bad = []; keep = QMessageBox.question
    try:
        w = b.win(pages_doc(1)); dlg = StampDialog(w); dlg.show(); b.pump(40); rows = {dlg.lst.item(i).text(): i for i in range(dlg.lst.count())}; name = tr("[เปิดไม่ได้] {}").format("cut off")
        bad += [f"list {list(rows)}"] * (name not in rows or "good one" not in rows or any("folder" in r for r in rows))
        if not bad:
            dlg.lst.setCurrentRow(rows[name]); b.pump(20); bad += ["a damaged one can be chosen"] * dlg.btn_use.isEnabled(); bad += [f"no words: {dlg.ink_note.text()!r}"] * (len(dlg.ink_note.text()) < 10)
            dlg.lst.setCurrentRow(rows["good one"]); b.pump(20); bad += ["the good one cannot be chosen"] * (not dlg.btn_use.isEnabled())
            dlg.lst.setCurrentRow(rows[name]); asked = []; QMessageBox.question = staticmethod(lambda *a, **k: asked.append(a[2]) or QMessageBox.Yes); dlg._delete(); b.pump(20); bad += [f"not deleted: {asked}"] * (broken.exists() or not good.exists() or "cut off" not in str(asked))
        dlg.close(); dlg.deleteLater()
        before = good.read_bytes(); real = Path.write_bytes
        Path.write_bytes = lambda self, data: real(self, data[:50]) and (_ for _ in ()).throw(OSError("disk full"))      # เครื่องดับ/ดิสก์เต็มกลางทาง
        try:
            pagetools.save_stamp_png(before + b"x", "good one"); bad.append("no error told")
        except OSError:
            pass
        finally:
            Path.write_bytes = real
        bad += ["the picture that was there is damaged"] * (good.read_bytes() != before)
        half = [f.name for f in pagetools.stamp_dir().glob("good one*.png") if f != good]; bad += [f"half a picture in the list: {half}"] * bool(half)
    finally:
        QMessageBox.question = keep; good.unlink(missing_ok=True); broken.unlink(missing_ok=True); (pagetools.stamp_dir() / "folder.png").rmdir(); [f.unlink() for f in pagetools.stamp_dir().glob("good one*")]
    return not bad, str(bad or "ok")
