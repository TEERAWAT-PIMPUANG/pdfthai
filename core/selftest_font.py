"""เทสต์ฟอนต์ไทยที่มากับโปรแกรม (fonts/thai): แก้ข้อความได้ฟอนต์เดิมโดยผู้ใช้ไม่ต้องลงฟอนต์."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pymupdf
from fontTools.ttLib import TTFont

from . import fontdb, fontstyle
from . import textedit as T
from .scan2text import font_choices
from .selftest_gui import check
from .selftest_lessons import _dark

ALL = 52                    # 12 ตระกูล x 4 แบบ + TH Sarabun New 4 แบบ
LONG = "Zq Sample Of A Very Long Family Name"


def _files() -> list[Path]:
    return sorted(fontdb.bundled_dir().glob("*.ttf"))


def _written(file: Path, text: str, name: bytes | None = None, cut: bool = True, size=18):
    """หน้ากระดาษที่มีข้อความฟอนต์นี้. name = ชื่อฟอนต์ที่โปรแกรมต้นทางเขียนไว้, cut = ฝังเฉพาะตัวที่ใช้ (แบบ Word)."""
    d = pymupdf.open(); p = d.new_page(width=560, height=120); a = pymupdf.Archive(); a.add(file.read_bytes(), "q.ttf")
    p.insert_htmlbox((40, 40, 540, 90), text, css=f"@font-face{{font-family:q;src:url(q.ttf)}} *{{font-family:q;font-size:{size}px}}", archive=a)
    return _again(d, name) if cut else d


def _again(d, name: bytes | None = None):
    """บันทึกแล้วเปิดใหม่ ฟอนต์เหลือเฉพาะตัวที่ใช้."""
    d.subset_fonts(); d = pymupdf.open("pdf", d.tobytes(garbage=3))
    if name:
        put = "/ABCDEF+" + "".join(chr(c) if 33 <= c <= 126 and chr(c) not in "#/()<>[]{}%" else f"#{c:02X}" for c in name)
        for x in range(1, d.xref_length()):
            for k in ("BaseFont", "FontName"):
                if d.xref_get_key(x, k)[0] == "name":
                    d.xref_set_key(x, k, put)
        d = pymupdf.open("pdf", d.tobytes())
    return d


def _names(file: Path) -> dict[str, bytes | None]:
    """ชื่อเดียวกันที่แต่ละโปรแกรมเขียนลงไฟล์ PDF ไม่เหมือนกัน."""
    n = fontdb.sfnt_names(file); fam = n[1] + ("" if n[2] == "Regular" else "," + n[2].replace(" ", ""))
    return {"MuPDF": None, "Word": fam.encode(), "PostScript": n[6].encode(), "Thai code page": n[6].encode("cp874")}


def _edit(d, old: str, new: str):
    pa = T.paragraphs_on_page(d[0])[0]
    return T.BlockEditor(d, pa).commit(pa.text.replace(old, new), T.BlockOptions())


def _look(d) -> tuple[int, float, str]:
    """(หมึก, ความกว้างของบรรทัด, ข้อความ)."""
    w = d[0].get_text("words", flags=T.FLAGS_TEXT)
    return _dark(d[0], d[0].rect), max(x[2] for x in w) - min(x[0] for x in w), T.normalize_text(d[0].get_text(flags=T.FLAGS_TEXT)).strip()


@check("Thai government fonts come with the program: text in every one of them is edited in the same font, digits too, on a PC that does not have it, again after saving")
def _(b):
    bad, n, want = [], 0, "สำนักงานศุลกากร เลขที่ นำเข้า 2570 ฉบับที่ 1834"
    for i, f in enumerate(_files()):
        names = _names(f); real = _look(_written(f, want, cut=False))
        for how in names if "IT9" in f.name else [list(names)[i % len(names)]]:
            d = _written(f, "กรมศุลกากร เลขที่ นำเข้า 2569", names[how]); n += 1
            r1 = _edit(d, "กรมศุลกากร", "สำนักงานศุลกากร"); d = _again(d); r2 = _edit(d, "2569", "2570 ฉบับที่ 1834"); got = _look(d)
            if not (r1.ok and r2.ok and r1.font_kind == r2.font_kind == "system" and abs(got[0] / real[0] - 1) < 0.04 and abs(got[1] - real[1]) < 2 and got[2] == want):
                bad.append(f"{f.stem} written by {how}: {r1.font_label!r}, {r2.font_label!r}, ink {got[0]}/{real[0]}, width {got[1]:.1f}/{real[1]:.1f}, {got[2]!r}")
    return not bad and len(_files()) == ALL, f"{n} files, {len(_files())} fonts; " + ("; ".join(bad[:6]) or "all the same")


@check("signs and letters the chosen font does not have (ticks, boxes, Russian, Japanese, emoji) and Thai letters without their tail: what is written in the file is what was typed, it is found, and editing it again starts from the same text")
def _(b):
    from . import keepall, textbox
    from .thaitext import search_page
    bad = []; words = ["✓ ผ่าน ☐ ไม่ผ่าน", "Импорт груза", "輸入通関 한국", "OK 😀 → B", "กฎุมพี ปฏู ฐุ ญู ฬุ", "ฤๅษี ปิ่น ที่นี้"]
    old = lambda: _written(fontdb.bundled_dir() / "THSarabunNew-Regular.ttf" if (fontdb.bundled_dir() / "THSarabunNew-Regular.ttf").exists() else _files()[0], "กรมศุลกากร", None)

    def line(t):
        d = old(); _edit(d, "กรมศุลกากร", t); return d

    def add(t):
        d = pymupdf.open(); textbox.add_page_text(d.new_page(), pymupdf.Rect(40, 40, 540, 120), t, textbox.TBStyle(size=20), False); return d

    def comment(t):
        d = pymupdf.open(); textbox.add_textbox(d.new_page(), pymupdf.Rect(40, 40, 540, 120), t, textbox.TBStyle(size=20)); d.bake(); return d
    bad += ["letters without their tail in files of other programs"] * (T.normalize_text("\uf71b\uf71c\uf71d") != "ฎฏฬ")
    for name, make in (("edited line", line), ("added text", add), ("comment put on the page", comment)):
        for t in words:
            d = pymupdf.open("pdf", keepall.packed(make(t))); got = T.normalize_text(d[0].get_text(flags=T.FLAGS_TEXT)).strip(); pa = T.paragraphs_on_page(d[0])
            bad += [f"{name}: {t!r} is {got!r} in the file"] * (got != T.normalize_text(t)); bad += [f"{name}: {w!r} not found"  for w in t.split() if not search_page(d[0], w)]
            bad += [f"{name}: edit again starts with {pa[0].text if pa else None!r}"] * (not pa or T.normalize_text(pa[0].text).strip() != T.normalize_text(t))
    return not bad, "; ".join(bad[:8]) or "all the same"


@check("edit panel: a font name that takes two lines squashes nothing, and a shorter message leaves no gap")
def _(b):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QAbstractButton, QAbstractSpinBox, QComboBox, QWidget
    d = _written(fontdb.bundled_dir() / "THKrub-Regular.ttf", "กรมศุลกากร เลขที่ นำเข้า 2569"); w = b.win(d, mode="edittext", size=(1280, 720)); w._start_inline(0, w.viewer.paras_on(0)[0]); ie = w.viewer.inline; bad, lines = [], []
    squeezed = lambda: [f"{type(x).__name__} {x.height()} px high, needs {x.minimumSizeHint().height()}" for x in ie.bar.findChildren(QWidget)
                        if x.isVisible() and isinstance(x, (QAbstractButton, QAbstractSpinBox, QComboBox)) and x.height() < x.minimumSizeHint().height() - 1]
    for name in ("ฟอนต์: THKrub-Regular.ttf (ฟอนต์ในโปรแกรม) + Sarabun เฉพาะคำไทย (ไทย 95%)", "ฟอนต์: a.ttf"):
        ie.font_label.setText(name); ie.status.setText(name); b.until(lambda: ie.font_label.isVisible() and ie.status.isVisible(), 5)
        b.until(lambda: not squeezed(), 3); b.pump(60)          # Qt จัดแผงหลายรอบ เครื่องที่ยุ่งใช้เวลานานกว่า 60 ms: ดูผลสุดท้าย
        bad += ["the edit panel is not shown"] * (not ie.font_label.isVisible()) + squeezed()
        for x in (ie.font_label, ie.status):
            line = x.fontMetrics().height(); need = x.fontMetrics().boundingRect(0, 0, x.width(), 9999, Qt.TextWordWrap, x.text()).height(); lines.append(round(x.height() / line, 1))
            if not need - 2 <= x.height() <= need + line * 0.8:
                bad.append(f"label {x.height()} px high for {need} px of text")
    ie.cancel()
    return not bad and lines[0] >= 1.8 > lines[2], "; ".join(bad) or f"lines {lines}"


@check("text box and form field on the screen: two fonts that Windows calls by one name (TH SarabunPSK and IT๙) never swap while both are used")
def _(b):
    from PySide6.QtGui import QFontMetricsF, QImage, QPainter
    from .textbox_ui import qt_font
    fam = fontdb.bundled_dir(); names = [f"{n}-{s}.ttf" for s in ("Regular", "Bold") for n in ("THSarabunPSK", "THSarabunIT9", "THNiramitAS", "THNiramitIT9")]; seen, bad = {}, []

    def drawn(f):
        im = QImage(460, 70, QImage.Format_Grayscale8); im.fill(255); p = QPainter(im); p.setFont(qt_font(str(f), 40, 96)); p.drawText(5, 50, "ผู้ 1234567890"); p.end()
        return sum(v < 140 for v in bytes(im.constBits())), QFontMetricsF(qt_font(str(f), 96, 96)).horizontalAdvance("ผู้ 1234567890")
    for turn in range(2):               # รอบสอง: ทุกฟอนต์อยู่ในโปรแกรมพร้อมกันแล้ว
        for n in names:
            got = drawn(fam / n); want = pymupdf.Font(fontfile=str(fam / n)).text_length("ผ 1234567890", 96)
            if seen.setdefault(n, got) != got or abs(got[1] / want - 1) > 0.01:
                bad.append(f"{n} turn {turn + 1}: {got} was {seen[n]}, real width {want:.0f}")
    return not bad and len(set(seen.values())) == len(names), "; ".join(bad) or f"{len(names)} fonts, each its own"


@check("bundled fonts: each is in the font list once under its own name, bold and italic are the real files, a font that is installed is used first, the licences lie beside them")
def _(b):
    files = _files(); listed = [n for n, p in fontdb.font_list()]; out = {}
    want = [(n[1] + " " + n[2]) for n in map(fontdb.sfnt_names, files)]; key = lambda s: fontdb.norm(s) + str("๙" in s)
    have = [key(n) for n in listed]
    out["in the list once"] = [w for w in want if have.count(key(w)) != 1] == []
    fam = {(b_, i): fontstyle.variant(str(fontdb.bundled_dir() / "THSarabunIT9-Regular.ttf"), b_, i) for b_ in (False, True) for i in (False, True)}
    out["real bold and italic"] = [Path(fam[k]).name for k in sorted(fam)] == [f"THSarabunIT9-{s}.ttf" for s in ("Regular", "Italic", "Bold", "BoldItalic")]
    d = _written(fontdb.bundled_dir() / "THKrub-Regular.ttf", "กรมศุลกากร 2569", b"THKrub"); pa = T.paragraphs_on_page(d[0])[0]; e = T.BlockEditor(d, pa)
    e.set_marks(pa.text, [(True, None, False)] * len(pa.text)); r = e.commit(pa.text, T.BlockOptions()); out["bold button"] = r.ok and "Krub Bold" in r.font_label and r.font_kind == "system"
    d = _written(fontdb.bundled_dir() / "THSarabunIT9-Regular.ttf", "กรมศุลกากร 2569", "Zq SampleIT๙".encode()); ln = T.lines_on_page(d[0])[0]
    out["name from Word can be read"] = T.shown_font(ln.font) == "Zq SampleIT๙" and T.shown_font("Café") == "Café" and "Zq SampleIT๙" in T.choose_font(d, d[0], ln, ln.text)[2]
    out["licences"] = all((fontdb.bundled_dir() / f).stat().st_size > 2000 for f in ("LICENSE-DIP-SIPA.txt", "LICENSE-THSarabunNew-GPL.txt"))
    out["plain file names"] = all(f.name.isascii() for f in files)
    mine = b.dir / "installed"; mine.mkdir(exist_ok=True); shutil.copy(fontdb.bundled_dir() / "THKrub-Regular.ttf", mine / "my krub.ttf")
    with TTFont(files[0]) as t:                 # ชื่อยาวเกินที่ MuPDF อ่านได้ และชื่อ PostScript (ที่ไฟล์ PDF ใช้) คนละคำกับชื่อที่แสดง
        for which, s in ((1, LONG), (2, "Bold"), (6, "ZqPSMT-Bold")):
            t["name"].setName(s, which, 3, 1, 0x409); t["name"].setName(s, which, 1, 0, 0)
        t["name"].setName(LONG + " Bold", 4, 3, 1, 0x409); t["name"].names = [n for n in t["name"].names if n.nameID < 16]; t.save(mine / "zq.ttf")
    kept = fontdb._DB, fontdb._system_dirs, fontdb._cache_file
    try:
        fontdb._DB, fontdb._system_dirs, fontdb._cache_file = None, lambda: [mine], lambda: b.dir / "fontdb.json"
        out["installed first"] = fontdb.by_name()["thkrub"] == str(mine / "my krub.ttf") and dict(fontdb.font_list())["TH Krub Regular"] == str(mine / "my krub.ttf") \
            and {n: r for n, r, _b in font_choices()}["TH Krub"] == str(mine / "my krub.ttf")
        out["long name, PostScript name"] = dict(fontdb.font_list()).get(LONG + " Bold") == fontdb.by_name().get("zqpsmtbold") == str(mine / "zq.ttf")
        ok = lambda: len(fontdb.database()) == ALL + 2 and fontdb.by_name().get("thsarabunit", "").endswith("THSarabunIT9-Regular.ttf")
        fontdb._DB = None; fontdb._READ.clear(); out["list kept between starts"] = ok() and not fontdb._READ
        old = {p: {"name": "TH Krub Regular", **{k: e[k] for k in ("mtime", "size", "bold", "italic", "w")}} for p, e in fontdb.database().items()}       # รายการที่รุ่นก่อน v0.6.91 จดไว้
        fontdb._cache_file().write_text(json.dumps(old), encoding="utf-8"); fontdb._DB = None; fontdb._READ.clear(); out["list of an older version is read again"] = ok()
    finally:
        fontdb._DB, fontdb._system_dirs, fontdb._cache_file = kept
    return all(out.values()), ", ".join(f"{k}: {'ok' if v else 'NO'}" for k, v in out.items())


@check("the first start on a PC reads every font of Windows in the background: the window keeps answering however slow the disk is, and what is read already is not read twice")
def _(b):
    import threading, time
    kept, real, by_file, read = (fontdb._DB, fontdb._cache_file, fontdb._system_dirs), fontdb.pymupdf.Font, [], []; gate = threading.Event(); slow = Path.read_bytes

    def font(*a, **k):
        by_file.extend([1] if a or "fontfile" in k else []); return real(*a, **k)

    def disk(p):
        if p.suffix == ".ttf":
            read.append(p.name)
            if threading.current_thread() is not threading.main_thread() and len(read) == 5:
                gate.wait(10)                # ดิสก์ช้า: เบื้องหลังรออยู่ที่ไฟล์นี้
        return slow(p)
    try:
        fontdb._DB, fontdb._cache_file, fontdb._system_dirs = None, lambda: b.dir / "first start.json", lambda: []; fontdb._READ.clear(); fontdb.pymupdf.Font, Path.read_bytes = font, disk
        t = threading.Thread(target=fontdb.database); t.start(); b.until(lambda: len(read) == 5, 10); n = 0; end = time.monotonic() + 0.3
        while time.monotonic() < end:
            b.pump(5); n += 1
        got = len(fontdb.database()); again = len(read) - len(set(read)); gate.set(); t.join(20)
    finally:
        gate.set(); fontdb.pymupdf.Font, Path.read_bytes = real, slow; fontdb._DB, fontdb._cache_file, fontdb._system_dirs = kept
    return not by_file and n > 10 and got == ALL and again <= 1, f"opened by MuPDF itself {len(by_file)}, window went on {n} times, {got} fonts, read twice {again}"


@check("font list of the window that turns a picture into text: a PC with Tahoma shows Tahoma first under its own name, Sarabun of the program second, in both languages")
def _(b):
    from types import SimpleNamespace as NS
    from . import i18n
    from .scandialog import ScanTextDialog
    pc = b.dir / "pc fonts"; pc.mkdir(exist_ok=True); bad = []
    with TTFont(fontdb.bundled_dir() / "THKrub-Regular.ttf") as t:
        for which, s in ((1, "Tahoma"), (2, "Regular"), (4, "Tahoma"), (6, "Tahoma")):
            t["name"].setName(s, which, 3, 1, 0x409); t["name"].setName(s, which, 1, 0, 0)
        t["name"].names = [n for n in t["name"].names if n.nameID < 16]; t.save(pc / "tahoma.ttf")
    kept, lang = (fontdb._DB, fontdb._system_dirs, fontdb._cache_file), i18n.LANG
    try:
        fontdb._DB, fontdb._system_dirs, fontdb._cache_file = None, lambda: [pc], lambda: b.dir / "fontdb_pc.json"
        for i18n.LANG, ours in (("th", "Sarabun (ในโปรแกรม)"), ("en", "Sarabun (built-in)")):
            dlg = ScanTextDialog(None, [NS(crop=pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 90, 20), 0), segments=[NS(text="A", band=(0, 0, 90, 20), conf=95.0, bold=False)])])
            got = [(dlg.font_box.itemText(i), Path(f[1]).name) for i, f in enumerate(dlg.fonts)][:2]; dlg.deleteLater()
            if got != [("Tahoma", "tahoma.ttf"), (ours, "Sarabun-Regular.ttf")]:
                bad.append(f"{i18n.LANG}: {got}")
    finally:
        i18n.LANG = lang; fontdb._DB, fontdb._system_dirs, fontdb._cache_file = kept
    return not bad, "; ".join(bad) or "ok"
