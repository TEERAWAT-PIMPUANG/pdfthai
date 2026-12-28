"""เทสต์ภาษาที่ OCR อ่าน: จีนในหน้าไทย อ่านซ้ำ แผงเลือกภาษา และการแก้บรรทัดที่มีจีน. หน้ากระดาษแต่งขึ้นทั้งหมด."""
from __future__ import annotations

import functools
from pathlib import Path

import pymupdf

from . import i18n, ocr, ocrlang, widefont
from . import textedit as T
from .selftest_font import _written
from .selftest_gui import check, sarabun

CARGO = ["ใบรายการสินค้านำเข้า", "ผู้ขาย: 上海示例贸易有限公司", "Invoice No.: EX-0001", "ถุงมือยาง 橡胶手套 1,200 PCS", "日期: 2027年01月05日", "Total 162,200.00"]
PLAIN = ["ใบขนสินค้าขาเข้า", "□ นำเข้าทั่วไป  □ นำเข้าชั่วคราว", "Invoice No.: EX-0002", "จำนวน 350 กล่อง น้ำหนัก 1,204.50 กก.", "Total 18,400.00"]


def scanned(*pages) -> pymupdf.Document:
    """หน้าสแกน: แต่ละบรรทัดเป็นภาพ (ไทย = Sarabun, จีนและกล่อง = ฟอนต์ใน MuPDF)."""
    out = pymupdf.open(); thai, wide = pymupdf.Font(fontfile=sarabun()), pymupdf.Font("cjk")
    for rows in pages:
        d = pymupdf.open(); p = d.new_page(width=420, height=300); w = pymupdf.TextWriter(p.rect)
        for i, row in enumerate(rows):
            x = 40
            for c in row:
                f = thai if thai.has_glyph(ord(c)) else wide
                w.append((x, 50 + i * 38), c, font=f, fontsize=15); x += f.glyph_advance(ord(c)) * 15
        w.write_text(p); q = out.new_page(width=420, height=300); q.insert_image(q.rect, pixmap=p.get_pixmap(dpi=220, alpha=False))
    return pymupdf.open("pdf", out.tobytes())


@functools.lru_cache(maxsize=8)
def _read(which: str, language: str, tessdata: str, exe: str) -> tuple[list, int]:
    """(บรรทัดที่อ่านได้, จำนวนครั้งที่เรียก Tesseract อ่านจีน)."""
    calls, real = [], ocr._run_tesseract_tsv

    def run(pix, e, t, language, *a, **kw):
        calls.append(language); return real(pix, e, t, language, *a, **kw)
    ocr._run_tesseract_tsv = run
    try:
        png = scanned({"cargo": CARGO, "plain": PLAIN}[which])[0].get_pixmap(dpi=300).tobytes("png")
        return ocr.ocr_png_lines(png, tessdata, exe, language), sum(c == "chi_sim" for c in calls)
    finally:
        ocr._run_tesseract_tsv = real


def _flat(lines) -> str:
    return "".join("".join(ln["text"] for ln in lines).split()).replace(":", ":")


@check("a Thai page with Chinese in it is read as Thai, English and Chinese without choosing anything: names, digits and dates are right, and a page without Chinese reads as before (tick boxes are not Chinese)")
def _(b):
    w = b.win(); bad = []
    got, _n = _read("cargo", ocrlang.AUTO, w.tessdata, w.tess_exe); text = _flat(got)
    bad += [f"{x!r} is missing" for x in ("上海示例贸易有限公司", "橡胶手套", "EX-0001", "1,200", "162,200.00", "2027年01月05日", "ใบรายการสินค้านำเข้า", "ผู้ขาย", "ถุงมือยาง") if x not in text]
    auto, n = _read("plain", ocrlang.AUTO, w.tessdata, w.tess_exe); alone, _n = _read("plain", "tha+eng", w.tessdata, w.tess_exe)
    if [(x["text"], x["bbox"]) for x in auto] != [(x["text"], x["bbox"]) for x in alone] or ocrlang.found(auto) or n > 1:
        bad.append(f"the page without Chinese changed ({n} Chinese readings): {_flat(auto)!r} / {_flat(alone)!r}")
    word = lambda text, conf, x, y, line: {"text": text, "conf": conf, "x": x, "y": y, "w": 40 * len(text), "h": 40, "line": line, "block": 0}
    seen = [word("ro", 30, 100, 100 * i, i) for i in range(6)]; box = [word("口口", 90, 100, 100 * i, i) for i in range(6)]; real = [word("货物", 90, 100, 100 * i, i) for i in range(6)]
    if ocrlang.merge(seen, box, "chi_sim", False) != seen or ocrlang.hint(box, "chi_sim") or ocrlang.found([{"langs": {w.get("lang") for w in ocrlang.merge(seen, real, "chi_sim", False)}}]) == {}:
        bad.append("tick boxes count as Chinese, or real letters do not")
    d = scanned(CARGO); r = ocr.PageRead(0, "scan", got); ocr.apply_reads(d, [r]); size = len(d.tobytes(garbage=3, deflate=True)) - len(scanned(CARGO).tobytes(garbage=3, deflate=True))
    hit = d[0].search_for("橡胶手套")
    if len(hit) != 1 or not 38 < hit[0].width < 85 or not 155 < (hit[0].y0 + hit[0].y1) / 2 < 166 or size > 120_000:
        bad.append(f"search finds {hit}, the file grew {size} bytes")
    return not bad, "; ".join(bad) or f"{len(got)} lines, {ocrlang.found(got)}"


@check("a line with Chinese is edited: every letter is drawn, only the letters used go into the file, the label names the font")
def _(b):
    d = _written(Path(sarabun()), "Seller: Example Trading", size=14)
    d = pymupdf.open("pdf", d.tobytes()); before, bad = len(d.tobytes(garbage=3, deflate=True)), []
    want = "Seller: 上海示例贸易有限公司 한국 ひらがな ผู้ขาย"
    r = T.BlockEditor(d, T.paragraphs_on_page(d[0])[0]).commit(want, T.BlockOptions()); grown = len(d.tobytes(garbage=3, deflate=True)) - before
    text = " ".join(T.normalize_text(d[0].get_text(flags=T.FLAGS_TEXT)).split())
    blank = [c for c in "上海示例贸易有限公司한국ひらがな" if any(s["font"].startswith(".notdef") for bl in d[0].get_text("dict")["blocks"] for ln in bl.get("lines", ()) for s in ln["spans"] if c in s["text"])]
    dark = [c for bl in d[0].get_text("rawdict")["blocks"] for ln in bl.get("lines", ()) for s in ln["spans"] for c in s["chars"]
            if widefont.is_wide(c["c"]) and d[0].get_pixmap(clip=c["bbox"], dpi=100, colorspace="gray").color_count(colors=False) < 2]
    if not r.ok or text != want or blank or dark or grown > 150_000 or widefont.NAME not in r.font_label:
        bad.append(f"ok {r.ok}, text {text!r}, not drawn {blank}{[c['c'] for c in dark]}, grew {grown} bytes, label {r.font_label!r}")
    return not bad, "; ".join(bad) or f"grew {grown} bytes, {r.font_label}"


@check("Chinese typed into a comment box, a table with tabs or text on the page, and a picture turned into text: the same look as with the whole font, a small file, each letter once")
def _(b):
    from dataclasses import replace
    from . import scan2text, textbox
    from .objects import image_objects
    w = b.win(); bad, real = [], widefont.in_html; st = textbox.TBStyle(font_name="Sarabun", font_path=sarabun())
    ways = {"comment box": lambda p, t: textbox.add_textbox(p, pymupdf.Rect(20, 20, 280, 60), t, st), "bold": lambda p, t: textbox.add_textbox(p, pymupdf.Rect(20, 20, 280, 60), t, replace(st, bold=True)),
            "on the page": lambda p, t: textbox.add_page_text(p, pymupdf.Rect(20, 20, 280, 60), t, st, True)}
    for name, put in ways.items():
        for text in ("Seller ผู้ขาย 上海示例 (货物)\nบรรทัดสอง 한국 ひら", "No.\t货物\tQty\n1\t橡胶手套\t12\n2\t电线\t5"):
            got = []
            for fn in (lambda h, c, f: (h, c, []), real):
                widefont.in_html = fn
                try:
                    d = pymupdf.open(); put(d.new_page(width=300, height=260), text)
                finally:
                    widefont.in_html = real
                got.append((d[0].get_pixmap(dpi=144).samples, len(d.tobytes(garbage=3, deflate=True))))
            if got[0][0] != got[1][0] or got[1][1] > 400_000 or got[1][1] > got[0][1] / 4:
                bad.append(f"{name}: same look {got[0][0] == got[1][0]}, {got[0][1]} -> {got[1][1]} bytes")
    d = pymupdf.open(); d.new_page().insert_image((60, 120, 480, 420), pixmap=scanned(CARGO)[0].get_pixmap(dpi=220)); d = pymupdf.open("pdf", d.tobytes())
    ot = scan2text.recognize(d[0], image_objects(d[0])[0], w.tess_exe, w.tessdata); text = [g.text for g in ot.segments]; flat = "".join("".join(text).split())
    scan2text.apply(d[0], ot, text, sarabun(), sarabun()); size = len(d.tobytes(garbage=3, deflate=True)); page = "".join(d[0].get_text().split())
    if any(flat.count(x) != 1 or page.count(x) != 1 for x in ("上海示例贸易有限公司", "橡胶手套", "日期", "2027年01月05日", "EX-0001", "1,200")) or "HER" in flat or size > 600_000:
        bad.append(f"picture to text: {text}, {size} bytes")
    return not bad, "; ".join(bad) or f"ok, {size} bytes"


@check("Read again with other languages: Chinese comes in, a line already edited stays once, a deleted one stays deleted, the page looks the same, undo gives the old reading back")
def _(b):
    w = b.win(scanned(CARGO)); bad = []; st = w.cur; st.ocr_langs = ["tha", "eng"]; w.set_mode("edittext")
    if not b.until(lambda: st.ocr_reads and not w.busy_active(), 90):
        return False, "auto OCR did not finish"
    paras = lambda: {p.text: p for p in st.viewer.paras_on(0)}
    k = next(p for t, p in paras().items() if "EX-0001" in t); w._start_inline(0, k); st.viewer.inline.edit.setPlainText("Invoice No.: NEW-777"); st.viewer.finish_inline(); b.pump(120)
    w._para_delete(0, next(p for t, p in paras().items() if "162,200" in t)); b.pump(120)
    text = lambda: _flat([{"text": st.doc[0].get_text(flags=T.FLAGS_TEXT)}]); shot = lambda: st.doc[0].get_pixmap(dpi=80).samples
    first, look, steps = text(), shot(), len(st.history)
    if "NEW-777" not in first or "162,200" in first or "上海示例" in first:
        bad.append(f"before: {first!r}")
    w.show_ocr_panel(); p = w.ocr_panel; p.ticks["chi_sim"].click(); p.ok.click()
    if not b.until(lambda: len(st.history) > steps and not w.busy_active(), 90):
        return False, "reading again did not finish"
    b.pump(150); now = text()
    if now.count("NEW-777") != 1 or "EX-0001" in now or "162,200" in now or "上海示例贸易有限公司" not in now or now.count("ใบรายการ") != 1 or shot() != look:
        bad.append(f"after: {now!r}, looks the same: {shot() == look}")
    if st.ocr_reads[st.viewer.page_keys[0]].langs != ["tha", "eng", "chi_sim"] or st.ocr_langs != ["tha", "eng"] or not p.isVisible() or p.auto.isChecked():
        bad.append(f"the panel does not show what was read, or 'this page only' changed the whole file: {st.ocr_reads}, {st.ocr_langs}, {p.sub.text()!r}")
    steps = len(st.history); p.auto.click(); p.all.click(); p.ok.click()                 # ทั้งไฟล์ อัตโนมัติ
    if not b.until(lambda: len(st.history) > steps and not w.busy_active(), 90) or st.ocr_langs is not None or text() != now or not st.ocr_reads[st.viewer.page_keys[0]].auto:
        bad.append(f"Automatic, all pages: {st.ocr_langs}, {st.ocr_reads}, same text {text() == now}")
    w.undo(); b.pump(100); w.undo(); b.pump(200)
    if text() != first or st.ocr_reads[st.viewer.page_keys[0]].langs != ["tha", "eng"] or p.chosen() != ["tha", "eng"]:
        bad.append(f"undo: {text() == first}, {st.ocr_reads}, {p.chosen()}")
    return not bad, "; ".join(bad) or "ok"


@check("Text recognition panel: at most 3 languages, one kind of Chinese, never none, Automatic comes back, it follows page, tab and new window, stays until closed, and its buttons are on the screen in both languages")
def _(b):
    bad, lang = [], i18n.LANG
    info = ocr_ui_read(["tha", "eng", "chi_sim"], {"chi_sim": 5}, 2)
    try:
        for i18n.LANG in ("en", "th"):
            w = b.win(scanned(PLAIN, PLAIN), size=(1536, 780)); st = w.cur; st.ocr_reads[st.viewer.page_keys[0]] = info
            w.a_panel.setChecked(False); w._set_props_collapsed(True); w.a_ocr_lang.trigger(); b.pump(150); p = w.ocr_panel
            if missing := [k for k in ocrlang.NAMES if k not in p._have]:
                bad.append(f"language files missing: {missing}")
            on = lambda: "+".join(p.chosen()); free = lambda: [k for k, c in p.ticks.items() if c.isEnabled() and not c.isChecked()]
            low = p.ok.mapTo(w, p.ok.rect().bottomLeft()).y()
            if not p.isVisible() or low > w.statusBar().y() or p.ok.visibleRegion().isEmpty() or p.ok.visibleRegion().boundingRect().height() < p.ok.height():
                bad.append(f"{i18n.LANG}: the Read again button is not on the screen ({low} of {w.statusBar().y()})")
            step = [on() == "tha+eng+chi_sim" and p.auto.isChecked() and free() == ["chi_tra"]]
            p.ticks["chi_tra"].click(); step.append(on() == "tha+eng+chi_tra" and not p.auto.isChecked())
            p.ticks["chi_tra"].click(); p.ticks["kor"].click(); step.append(on() == "tha+eng+kor" and free() == [])
            p.auto.click(); step.append(on() == "tha+eng" and p.auto.isChecked() and p.ok.isEnabled())
            for k in ("tha", "eng"):
                p.ticks[k].click()
            step.append(on() == "" and not p.ok.isEnabled() and "[" in p.count.text())
            sent = []; p.read.disconnect(); p.read.connect(lambda ks, whole: sent.append((ks, whole))); p.auto.click(); p.ok.click(); p.ticks["jpn"].click(); p.all.click(); p.ok.click(); step.append(sent == [([], False), (["tha", "eng", "jpn"], True)])
            for m in ("comment", "textbox", "pointer", "edittext"):       # แผงอยู่จนกว่าจะปิดหรือเปลี่ยนเครื่องมือ
                w.auto = w._auto_ocr; w._auto_ocr = lambda *a, **k: None
                w.set_mode(m); w.show_ocr_panel(); w._update_ui(); w._tb_sync(); w._edit_bar_idle(); b.pump(20); step.append(p.isVisible())
            one = p.sub.text(); st.viewer.goto(1); b.until(lambda: p.sub.text() != one, 5); step.append("2" in p.sub.text() and p.auto.isChecked() and on() == "tha+eng" and "[" in p.status.text())
            st.viewer.goto(0); b.until(lambda: p.sub.text() == one, 5); step.append(p.sub.text() == one)
            first = w.tabs.currentIndex(); w.load(b.file(scanned(PLAIN))); b.until(lambda: p.sub.text() != one, 5); step.append(p.isVisible() and on() == "tha+eng")
            st.ocr_langs = ["tha", "eng", "kor"]; nw = w.detach_tab(first); b.pump(100); step.append(nw.cur.ocr_langs == ["tha", "eng", "kor"] and list(nw.cur.ocr_reads.values()) == [info])
            p.no.click(); b.pump(50); step.append(not p.isVisible() and w._insp_w is not p)
            if not all(step):
                bad.append(f"{i18n.LANG}: wrong at step {[i for i, x in enumerate(step) if not x]}")
            b.close()
    finally:
        i18n.LANG = lang
    return not bad, "; ".join(bad) or "ok"


def ocr_ui_read(langs, found, check):
    from .ocr_ui import Read
    return Read(langs, True, found, check)
