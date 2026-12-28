"""เทสต์แบบฟอร์มจุดไข่ปลา: พิมพ์ลงช่อง คัดลอก-วางข้อความบนหน้า และกล่องเล็กที่วางทับย่อหน้าใหญ่.
ใช้เมาส์และแป้นพิมพ์จริง. ข้อมูลในเทสต์แต่งขึ้น. ลงทะเบียนกับชุดใน selftest_gui.all_checks()."""
from __future__ import annotations

import re

import pymupdf

from . import fillin
from . import textbox as TB
from .pagetree import insert_pages
from .paths import app_dir
from .selftest_box import _Mouse
from .selftest_gui import check
from .textedit import paragraphs_on_page

IT9 = app_dir() / "fonts" / "thai" / "THSarabunIT9-Regular.ttf"
ROWS = ["ข้าพเจ้า" + "." * 60 + "อายุ" + "." * 14 + "ปี อาชีพ " + "." * 40,
        "วันออกบัตร" + "." * 34 + "วันหมดอายุ" + "." * 38 + "สัญชาติ" + "." * 30,
        "ในนามของสถานประกอบการ" + "." * 60 + "ทะเบียนนิติบุคคล",
        "เลขที่" + "." * 44 + "หมู่ที่" + "." * 20 + "ซอย" + "." * 50]


def _form() -> pymupdf.Document:
    """หนังสือมอบอำนาจแต่งขึ้น: ย่อหน้าจุดไข่ปลา 4 แถว, ขีดล่าง, วงเล็บใต้ลายเซ็น, บรรทัดสารบัญ."""
    d = pymupdf.open(); p = d.new_page(width=595, height=842); p.insert_font("it", fontfile=str(IT9))
    for i, t in enumerate(ROWS):
        p.insert_text((50, 150 + i * 18), t, fontname="it", fontsize=16)
    for x, y, t in ((50, 300, "ลงชื่อ" + "_" * 20 + "ผู้มอบอำนาจ"), (75, 320, "(" + "\u00a0" * 40 + ")"), (50, 380, "บทที่ 1 การขนส่ง" + "." * 50 + " 12"), (50, 420, "จบ")):
        p.insert_text((x, y), t, fontname="it", fontsize=16)
    return d


def _lying(rot: int) -> pymupdf.Document:
    """แบบฟอร์มเดียวกันที่เนื้อนอนอยู่ในไฟล์ แล้วไฟล์สั่งหมุน (/Rotate) ให้ตาเห็นตรง."""
    d, q = _form(), pymupdf.open(); w, h = (595, 842) if rot == 180 else (842, 595)
    p = q.new_page(width=w, height=h); p.show_pdf_page(p.rect, d, 0, rotate=rot); p.set_rotation(rot)
    return pymupdf.open("pdf", q.tobytes())


def _names(v, i=0) -> list:
    return [b.name for b in v.holes_on(i)]


def _hole(v, name, i=0):
    return next(b for b in v.holes_on(i) if b.name == name)


def _spot(m, b, x=None):
    """จุดบนจอกลางช่องว่าง (หรือห่างจากหัวช่อง x pt)."""
    from PySide6.QtCore import QPointF
    c = m.pw.disp_rect(b.rect)
    return QPointF(c.left() + x * m.w.viewer.zoom if x else c.center().x(), c.center().y())


def _key(b, to, key, mod=None):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    QTest.keyClick(to, key, mod or Qt.NoModifier); b.pump(60)


def _page_words(page, but=()) -> list:
    """คำของแบบฟอร์มเดิม (ไม่นับที่เราเติม)."""
    return sorted(q.text for q in paragraphs_on_page(page) if q.text not in but)


@check("a form's .... or ____ blanks: click and type sits on the dots, Tab goes on, long text shrinks, the form's own words stay; a table of contents is no blank")
def _(b):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    bad = []
    for tool in ("edittext", "textbox"):
        w = b.win(_form(), mode=tool); m = _Mouse(b, w); v = w.viewer; own = _page_words(w.doc[0])
        want = ["ข้าพเจ้า", "อายุ", "อาชีพ", "วันออกบัตร", "วันหมดอายุ", "สัญชาติ", "ในนามของสถานประกอบการ", "เลขที่", "หมู่ที่", "ซอย", "ลงชื่อ", ""]
        if [n.replace("\u0e4d\u0e32", "\u0e33") for n in _names(v)] != want:
            bad.append(f"{tool}: blanks {_names(v)}"); continue
        m.hover(_spot(m, _hole(v, "ข้าพเจ้า")))
        if not v.hole or v.hole[1].name != "ข้าพเจ้า" or m.pw.cursor().shape() != Qt.IBeamCursor:
            bad.append(f"{tool}: pointing at a blank shows nothing")
        m.press(_spot(m, _hole(v, "ข้าพเจ้า"))); m.release(); ed = v.inline
        if type(ed).__name__ != "FillEditor" or ed.st.size != 16 or "ข้าพเจ้า" not in w.state_label.text():
            bad.append(f"{tool}: clicked: {type(ed).__name__} {w.state_label.text()!r}"); continue
        seen = {}
        for name, t in (("ข้าพเจ้า", "นาย ทดสอบ ระบบ"), ("อายุ", "35"), ("อาชีพ", "พนักงานนำเข้าสินค้าทางทะเล"), ("วันออกบัตร", ""), ("วันหมดอายุ", "15 มกราคม 2573")):
            ed = v.inline
            if ed is None or ed.closed or ed.blank.name != name:
                bad.append(f"{tool}: Tab went to {ed and ed.blank.name}, not {name}"); break
            QTest.keyClicks(ed, "") if not t else ed.insertPlainText(t); b.pump(20)
            seen[name] = pymupdf.Rect(ed.rect_pt), ed.st, ed.over
            _key(b, ed, Qt.Key_Tab)
        ed = v.inline; _key(b, ed, Qt.Key_Backtab)      # ช่องว่างก่อนหน้าที่ยังไม่ได้พิมพ์
        if v.inline.blank.name != "วันออกบัตร":
            bad.append(f"{tool}: Shift+Tab went to {v.inline.blank.name}")
        v.inline.insertPlainText("เลิก"); _key(b, v.inline, Qt.Key_Escape)
        if v.inline_active() or "เลิก" in w.doc[0].get_text():
            bad.append(f"{tool}: Esc kept the text")
        got = {h.name: h for h in v.holes_on(0)}
        for name, t in (("ข้าพเจ้า", "นาย ทดสอบ ระบบ"), ("อายุ", "35"), ("อาชีพ", "พนักงานนำเข้าสินค้าทางทะเล"), ("วันหมดอายุ", "15 มกราคม 2573")):
            h, (r, st, over) = got[name], seen[name]; q = h.value
            if q is None or q.text != t:
                bad.append(f"{tool} {name}: on the page {q and q.text!r}"); continue
            ln = q.first; up = h.base - ln.origin.y
            if not 1 < up < 3 or ln.bbox.x0 < h.rect.x0 or ln.bbox.x1 > h.rect.x1 + 0.5 or over:
                bad.append(f"{tool} {name}: {up:.1f} above the dots, x {ln.bbox.x0:.0f}-{ln.bbox.x1:.0f} in {h.rect.x0:.0f}-{h.rect.x1:.0f}")
            if abs(ln.origin.x - r.x0 - TB.inner(st)) > 0.6 or abs(ln.origin.y - r.y0 - TB.inner(st) - TB.first_baseline(st)) > 0.6 or abs(ln.size - st.size) > 0.1:
                bad.append(f"{tool} {name}: moved when it was put on the page")
            if (name == "อาชีพ") != (ln.size < 15.9):
                bad.append(f"{tool} {name}: size {ln.size}")
        fill = [h.value.text for h in got.values() if h.value]
        if _page_words(w.doc[0], fill) != own or len(w.history) != 4:
            bad.append(f"{tool}: the form's own words changed, or {len(w.history)} steps")
        w.undo(); b.pump(60)
        if any("2573" in q.text for q in v.paras_on(0)) or len([h for h in v.holes_on(0) if h.value]) != 3:
            bad.append(f"{tool}: undo")
    return not bad, "; ".join(bad)[:1200]


@check("filling a form: another blank takes one click, a filled one opens its own text, too long is told, digits stay 0-9, the look chosen is kept for the next blank")
def _(b):
    from dataclasses import replace

    from PySide6.QtCore import Qt
    w = b.win(_form(), mode="edittext"); m = _Mouse(b, w); v = w.viewer; bad = []
    click = lambda h, x=None: (m.press(_spot(m, h, x)), m.release())
    click(_hole(v, "ข้าพเจ้า")); v.inline.insertPlainText("สมชาย"); click(_hole(v, "เลขที่"))
    if not v.inline_active() or v.inline.blank.name != "เลขที่" or _hole(v, "ข้าพเจ้า").value is None:
        bad.append("typing, then a click on another blank: needs a second click")
    v.inline.insertPlainText("0123456789"); face = pymupdf.Font(fontfile=v.inline.st.usable_font()); v.finish_inline(); b.pump(60)
    shape = lambda f, c: round(f.glyph_advance(ord(c)), 3)                  # เลข 1 ที่วาดเป็น ๑ กว้างเท่า ๑ (glyph_bbox ให้กรอบของทั้งฟอนต์ ใช้แยกไม่ได้)
    thai = pymupdf.Font(fontfile=str(IT9))
    if shape(thai, "1") != shape(thai, "๑") or shape(face, "1") == shape(face, "๑"):      # ฟอนต์ของแบบฟอร์มวาด 0-9 เป็นเลขไทย ของที่พิมพ์ลงไปต้องไม่ใช่
        bad.append(f"digits typed 0-9 are drawn as Thai digits: {v.inline.st.font_path[-30:]}")
    n = len(w.history); click(_hole(v, "ข้าพเจ้า"), 100)      # จุดที่เหลือในช่องที่พิมพ์แล้ว: แก้ข้อความในช่อง ไม่ใช่พิมพ์ทับอีกชั้น
    if type(v.inline).__name__ != "InlineTextEditor" or v.inline.para.text != "สมชาย":
        bad.append(f"filled blank clicked: {type(v.inline).__name__}")
    else:
        v.inline.edit.selectAll(); v.inline.edit.insertPlainText("สมหญิง รักดี"); v.finish_inline(); b.pump(100)
        if _hole(v, "ข้าพเจ้า").value is None or _hole(v, "ข้าพเจ้า").value.text != "สมหญิง รักดี" or len(w.history) != n + 1:
            bad.append(f"edited value: {_hole(v, 'ข้าพเจ้า').value}")
    click(_hole(v, "อายุ")); v.inline.insertPlainText("สามสิบห้าปีบริบูรณ์เมื่อวานนี้เอง"); b.pump(20); over = v.inline.over; _key(b, v.inline, Qt.Key_Return)
    if not over or "[ยาวเกินช่อง]" not in w.state_label.text() or v.inline_active():
        bad.append(f"too long: {w.state_label.text()!r}")
    long = "พนักงานขับรถบรรทุกสินค้าอันตรายประจำสำนักงานใหญ่ฝ่ายปฏิบัติการขนส่งและคลังสินค้า"; h = _hole(v, "สัญชาติ")       # ช่องริมขวาของกระดาษ: เลยขอบ = ตัวหนังสือหาย
    page = w.doc[0].rect; own = [q.text for q in v.paras_on(0) if "วันออกบัตร" in q.text]
    click(h); v.inline.insertPlainText(long); b.pump(20); _key(b, v.inline, Qt.Key_Return); got = _hole(v, "สัญชาติ").value
    if got is None or got.text != long or got.bbox.x1 > page.x1 or "[ยาวเกินช่อง]" not in w.state_label.text():
        bad.append(f"long text in the last blank of a row: {got and got.text!r} up to {got and got.bbox.x1:.0f} of {page.x1:.0f}")
    if [q.text for q in v.paras_on(0) if "วันออกบัตร" in q.text] != own:
        bad.append("a long value changes the form's own paragraph")
    click(_hole(v, "หมู่ที่")); w._tb_changed(replace(v.inline.st, size=12.0, color=(0.0, 0.0, 1.0))); v.inline.insertPlainText("9"); _key(b, v.inline, Qt.Key_Tab)
    if v.inline.blank.name != "ซอย" or v.inline.st.size != 12 or v.inline.st.color != (0.0, 0.0, 1.0) or w.at_style.color == (0.0, 0.0, 1.0):
        bad.append(f"look kept: {v.inline.blank.name} {v.inline.st.size} {v.inline.st.color}, 'Add text' {w.at_style.color}")
    v.inline.insertPlainText("แถวบน"); v.finish_inline(); b.pump(60)
    sign = next(h for h in v.holes_on(0) if h.middle); click(sign); v.inline.insertPlainText("นาย ก"); v.finish_inline(); b.pump(60)
    q = next(h for h in v.holes_on(0) if h.middle).value; mid = q and (q.bbox.x0 + q.bbox.x1) / 2
    if q is None or abs(mid - (sign.rect.x0 + sign.rect.x1) / 2) > 2:
        bad.append(f"name in the brackets: middle {mid}")
    # ค่าของช่องบน-ล่างที่ตรงกันพอดี ต้องเป็นคนละกล่อง (แก้/ย้ายทีละช่องได้)
    d = _form(); st = fillin.style_like(fillin.blanks(paragraphs_on_page(d[0]))[0].look, TB.load_default("addtext"))
    for y, t in ((150, "บรรทัดหนึ่ง"), (168, "บรรทัดสอง"), (186, "บรรทัดสาม")):
        TB.add_page_text(d[0], pymupdf.Rect(170, y - 2 - TB.first_baseline(st) - TB.inner(st), 260, y + 5), t, st, wrap=False)
    apart = [q.text for q in paragraphs_on_page(d[0]) if "บรรทัด" in q.text]
    if len(apart) != 3:
        bad.append(f"values above each other: {apart}")
    return not bad, "; ".join(bad)[:1200]


@check("a small text lying on a big paragraph: click, edge, arrows and right-click get the small one at any height; dragged again and again; the paragraph stays")
def _(b):
    from PySide6.QtCore import QPointF, Qt
    w = b.win(_form(), mode="edittext"); m = _Mouse(b, w); v = w.viewer; bad = []; own = _page_words(w.doc[0])
    st = TB.plain(TB.TBStyle(font_name="Sarabun", font_path=TB.bundled_font(), size=12)); w._snapshot()
    TB.add_page_text(w.doc[0], pymupdf.Rect(300, 100, 400, 116), "ทดสอบวาง", st, wrap=False); w._changed("วาง", rebuild=False, pages=[0]); b.pump(80)
    small = lambda: next(q for q in v.paras_on(0) if q.text == "ทดสอบวาง")
    for k, (dx, dy) in enumerate(((-140, 40), (10, 3), (6, 4), (3, 3), (-8, 5), (5, 4), (12, 9), (-20, -14), (30, 11), (0, 7))):
        if k in (0, 5):
            v.set_zoom(0.6 if k else 1.3); b.pump(60)
        q = small(); f = m.pw.para_frame(q); z = v.zoom; was = pymupdf.Rect(q.bbox)
        m.drag(QPointF(f.right() - 1, f.bottom()) if k % 2 else QPointF(f.left() + 1, f.top()), dx * z, dy * z)      # มุมกรอบ: จอเล็ก กล่องเตี้ยจนกลางขอบเป็นลูกศรทั้งขอบ
        q = small(); c = QPointF(m.pw.para_frame(q).center()); pt = m.pw.to_pdf(c.toPoint())
        if abs(q.bbox.x0 - was.x0 - dx) > 1 or abs(q.bbox.y0 - was.y0 - dy) > 1:
            bad.append(f"drag {k}: went {q.bbox.x0 - was.x0:.0f},{q.bbox.y0 - was.y0:.0f}, not {dx},{dy}")
        if v.para_at(0, pt) is not q or v.selected_para(0) is not q:
            bad.append(f"after drag {k}: under the mouse {v.para_at(0, pt) and v.para_at(0, pt).text[:12]!r}, selected {v.selected_para(0) is q}")
        v.select_para(None); f = m.pw.para_frame(q)
        if m.pw.para_edge(QPointF(f.left(), f.top() + 4)) is not q or (m.pw.para_grip(QPointF(f.right() + 3, f.center().y())) or (None,))[0] is not q:
            bad.append(f"after drag {k}: edge or arrow is not the small one's")
    m.press(m.pw.para_frame(small()).center()); m.release()
    if type(v.inline).__name__ != "InlineTextEditor" or v.inline.para.text != "ทดสอบวาง":
        bad.append("a click inside opens another text")
    v.inline.cancel() if v.inline_active() else None; b.pump(60)
    big = next(q for q in v.paras_on(0) if "ข้าพเจ้า" in q.text); r = big.lines[0].bbox; z = v.zoom      # ย่อหน้าใหญ่ยังคลิกแก้ได้จากคำของมัน
    m.press(m.pw.disp_rect(pymupdf.Rect(r.x0 + 6, r.y0, r.x0 + 10, r.y1)).center()); m.release()
    if type(v.inline).__name__ != "InlineTextEditor" or "ข้าพเจ้า" not in v.inline.para.text:
        bad.append("the paragraph itself cannot be opened from its words")
    v.inline.cancel() if v.inline_active() else None; b.pump(60)
    if _page_words(w.doc[0], ("ทดสอบวาง",)) != own:
        bad.append("the paragraph changed")
    # โปรแกรมดู (เครื่องมือชี้): ลากคลุมข้อความที่ทับจุด ได้ข้อความนั้น ไม่ใช่จุด
    from .textsel import caret_at, range_sel, sel_text
    ptx, r = v.ptext(0), small().bbox; y = small().first.origin.y - 3
    got = sel_text(ptx, range_sel(ptx, caret_at(ptx, pymupdf.Point(r.x0, y)), caret_at(ptx, pymupdf.Point(r.x1, y))))
    if got.strip() != "ทดสอบวาง":
        bad.append(f"dragging over it with the pointer selects {got[:40]!r}")
    return not bad, "; ".join(bad)[:1200]


@check("text on the page: Ctrl+C and right-click copy it, Ctrl+V puts it back on a page with the same look, also text from other programs; never silent")
def _(b):
    from PySide6.QtCore import QMimeData, QPoint, Qt
    from PySide6.QtGui import QContextMenuEvent, QImage
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    clip = QApplication.clipboard(); bad = []
    w = b.win(_form(), mode="textbox"); m = _Mouse(b, w); v = w.viewer
    where = lambda x, y: m.pw.disp_rect(pymupdf.Rect(x, y, x, y)).topLeft()
    w.at_style = TB.plain(TB.TBStyle(font_name="Sarabun", font_path=TB.bundled_font(), size=14, color=(0.0, 0.0, 0.8)))
    m.press(where(100, 500)); m.release(); v.inline.insertPlainText("ข้อความ ทดสอบ 123"); v.finish_inline(); b.pump(80)
    mine = lambda: [q for q in v.paras_on(0) if "ทดสอบ 123" in q.text]
    copy = lambda: (clip.clear(), m.pw.setFocus(), _key(b, m.pw, Qt.Key_C, Qt.ControlModifier), clip.text())[-1]
    spot = m.pw.para_frame(mine()[0]).center()
    m.hover(spot)
    if copy() != "ข้อความ ทดสอบ 123" or "[คัดลอกแล้ว]" not in w.state_label.text():
        bad.append(f"right after 'Add text', Ctrl+C: {clip.text()!r} {w.state_label.text()!r}")

    def menu(pos, pick):
        """คลิกขวา เลือกคำสั่งที่ขึ้นต้นด้วย pick -> ชื่อทุกคำสั่งในเมนู."""
        names = []

        def act():
            pop = QApplication.activePopupWidget(); acts = [a for a in pop.actions() if a.isEnabled() and not a.isSeparator()]
            names.extend(a.text() for a in acts); a = next((a for a in acts if a.text().startswith(pick)), None)
            pop.close()
            if a:
                a.trigger()
        b.when(QApplication.activePopupWidget, act)
        QApplication.sendEvent(m.pw, QContextMenuEvent(QContextMenuEvent.Mouse, pos.toPoint(), m.pw.mapToGlobal(pos.toPoint()))); b.pump(120)
        return names
    from .i18n import tr
    for tool in ("textbox", "edittext"):
        w.set_mode(tool); b.pump(60); clip.clear(); names = menu(spot, tr("คัดลอกข้อความนี้ (Ctrl+C)"))
        if clip.text() != "ข้อความ ทดสอบ 123":
            bad.append(f"{tool}: right-click copy: {clip.text()!r}, menu {names[:4]}")
    f = m.pw.para_frame(mine()[0]); m.press(QPointF_(f.left(), f.top() + 4)); m.release(); m.hover(where(300, 700))
    if v.selected_para(0) is None or copy() != "ข้อความ ทดสอบ 123":
        bad.append(f"selected box, Ctrl+C: {clip.text()!r}")
    names = menu(where(300, 600), tr("วางข้อความ (Ctrl+V)")); q = mine()[-1]
    look = lambda q: (q.first.styles[0][0], round(q.first.size, 1), tuple(round(c, 1) for c in q.first.color))
    if len(mine()) != 2 or look(mine()[0]) != look(mine()[1]) or abs(q.bbox.x0 - 300) > 3 or not q.bbox.y0 < 600 < q.bbox.y1 or v.selected_para(0) is not q:
        bad.append(f"pasted: {[(x.text, look(x), x.bbox) for x in mine()]}, menu {names[-3:]}")
    m.hover(where(320, 600)); w.paste_image_clipboard(0, pymupdf.Point(300, 600)); b.pump(60)
    at = sorted((round(x.first.origin.x), round(x.first.origin.y)) for x in mine())
    if len(mine()) != 3 or len(set(at)) != 3:
        bad.append(f"pasted twice at one place: {at}")
    w2 = b.win(_form(), mode="edittext"); w2.paste_image_clipboard(0, pymupdf.Point(200, 500)); b.pump(60)      # ไฟล์อื่น/หน้าต่างอื่น
    if not any("ทดสอบ 123" in q.text and round(q.first.size) == 14 for q in w2.viewer.paras_on(0)):
        bad.append("another file: not pasted")
    h = next(x for x in w2.viewer.holes_on(0) if x.name == "ซอย"); w2.paste_image_clipboard(0, pymupdf.Point(h.rect.x0 + 30, h.base - 3)); b.pump(60)
    h = next(x for x in w2.viewer.holes_on(0) if x.name == "ซอย")
    if h.value is None or "ทดสอบ 123" not in h.value.text:
        bad.append("pasted on a blank: not in the blank")
    clip.setText("บรรทัดแรก\r\nline two\tB\r\n"); w2.paste_image_clipboard(0, pymupdf.Point(100, 600)); b.pump(60); t = w2.doc[0].get_text()
    if "line two" not in t or "[วางแล้ว]" not in w2.state_label.text():
        bad.append(f"text from another program: {w2.state_label.text()!r}")
    long = "คำยาวมาก " * 60; clip.setText(long); w2.paste_image_clipboard(0, pymupdf.Point(400, 820)); b.pump(60)
    out = [q.bbox for q in w2.viewer.paras_on(0) if "คำยาวมาก" in q.text]
    if not out or not all(pymupdf.Rect(0, 0, 595, 842).contains(r) for r in out):
        bad.append(f"long text goes off the page: {out[:2]}")
    n = len(w2.history); clip.setText("แถวยาว\n" * 90); w2.paste_image_clipboard(0, pymupdf.Point(100, 100)); b.pump(60)
    if "[วางไม่ได้]" not in w2.state_label.text() or len(w2.history) != n or "แถวยาว" in w2.doc[0].get_text():
        bad.append(f"text longer than a page: {w2.state_label.text()!r}")
    im = QImage(30, 20, QImage.Format_RGB888); im.fill(Qt.red)
    both = lambda t: (md := QMimeData(), md.setImageData(im), md.setText(t))[0]
    clip.setMimeData(both("alt")); n = len(w2.viewer.objs_on(0))
    w2.paste_image_clipboard(0, pymupdf.Point(300, 700)); b.pump(60)
    if len(w2.viewer.objs_on(0)) != n + 1:
        bad.append("a picture with text beside it is no longer pasted as a picture")
    clip.setMimeData(both("จาก Excel")); h = next(x for x in w2.viewer.holes_on(0) if x.name == "หมู่ที่"); w2.paste_image_clipboard(0, pymupdf.Point(h.rect.x0 + 9, h.base - 3)); b.pump(60)
    h = next(x for x in w2.viewer.holes_on(0) if x.name == "หมู่ที่")
    if h.value is None or h.value.text != "จาก Excel" or len(w2.viewer.objs_on(0)) != n + 1:
        bad.append(f"an Excel cell (picture + text) pasted on a blank: {h.value and h.value.text!r}")
    m2 = _Mouse(b, w2); w2.viewer.select_para(None); w2.viewer.select_obj(None); m2.hover(m2.pw.disp_rect(pymupdf.Rect(560, 30, 561, 31)).center()); clip.setText("เดิม")
    m2.pw.setFocus(); _key(b, m2.pw, Qt.Key_C, Qt.ControlModifier)
    if clip.text() != "เดิม" or "[ยังไม่ได้คัดลอก]" not in w2.state_label.text():
        bad.append(f"Ctrl+C on nothing: {clip.text()!r} {w2.state_label.text()!r}")
    clip.clear()
    return not bad, "; ".join(bad)[:1300]


def QPointF_(x, y):
    from PySide6.QtCore import QPointF
    return QPointF(x, y)


@check("a form on a page kept turned: point, click, type, Tab and paste in a blank work as on a straight page; the page looks the same")
def _(b):
    from PySide6.QtCore import Qt
    from .upright import _differ, _look, seen
    bad = []
    for rot in (90, 180, 270):
        d = _lying(rot)
        w = b.win(d, mode="edittext"); m = _Mouse(b, w); v = w.viewer; flat = [x.name for x in fillin.blanks(paragraphs_on_page(seen(d[0])))]
        if not flat or sorted(_names(v)) != sorted(flat):
            bad.append(f"{rot}: blanks {_names(v)}, straight {flat}"); continue
        was = _look(w.doc[0]); at = _spot(m, _hole(v, "อายุ")); m.hover(at)
        if not v.hole or v.hole[1].name != "อายุ" or not w.doc[0].rotation:
            bad.append(f"{rot}: pointing at a blank: {v.hole and v.hole[1].name!r}, page turned {w.doc[0].rotation}")
        m.press(at); m.release(); ed = v.inline
        if type(ed).__name__ != "FillEditor" or ed.blank.name != "อายุ":
            bad.append(f"{rot}: a click opens {type(ed).__name__}"); continue
        if _differ(was, _look(w.doc[0])) > 24:
            bad.append(f"{rot}: the page looks different after the click")
        ed.insertPlainText("45"); _key(b, ed, Qt.Key_Tab); nxt = v.inline
        if type(nxt).__name__ != "FillEditor" or nxt.blank.name != "อาชีพ":
            bad.append(f"{rot}: Tab goes to {getattr(getattr(nxt, 'blank', None), 'name', None)!r}")
        v.finish_inline(); b.pump(60); got = _hole(v, "อายุ")
        if got.value is None or got.value.text != "45" or abs(got.value.first.origin.y - got.base) > 4:
            bad.append(f"{rot}: typed value {got.value and got.value.text!r}")
    d = _form(); insert_pages(d, _lying(90)); w = b.win(d, mode="edittext"); v = w.viewer                # Tab จากช่องสุดท้ายของหน้าตรง ไปช่องแรกของหน้าที่หมุนไว้
    ed = w._fill_open(0, v.holes_on(0)[-1]); ed.insertPlainText("ก"); _key(b, ed, Qt.Key_Tab); ed = v.inline
    if type(ed).__name__ != "FillEditor" or ed.pw.index != 1 or w.doc[1].rotation or ed.blank.name != v.holes_on(1)[0].name:
        bad.append(f"Tab on to a turned page: {type(ed).__name__}, page turned {w.doc[1].rotation}")
    else:
        ed.insertPlainText("ข"); v.finish_inline(); b.pump(60); got = v.holes_on(1)[0].value
        if got is None or got.text != "ข":
            bad.append(f"typed on the turned page after Tab: {got and got.text!r}")
    w = b.win(_lying(90), mode="edittext"); v = w.viewer; h = _hole(v, "ซอย"); c = pymupdf.Point((h.rect.x0 + h.rect.x1) / 2, (h.rect.y0 + h.rect.y1) / 2)
    from PySide6.QtWidgets import QApplication
    QApplication.clipboard().setText("สุขใจ 7"); w.paste_image_clipboard(0, c); b.pump(80); got = _hole(v, "ซอย")
    if got.value is None or got.value.text != "สุขใจ 7" or got.value.bbox.width < got.value.bbox.height:
        bad.append(f"pasted on a blank of a turned page: {got.value and got.value.text!r}")
    return not bad, "; ".join(bad)
