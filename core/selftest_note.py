"""เทสต์กล่อง 'ขีดฆ่า + คอมเมนต์' (กล่องข้อความที่มีเส้นชี้): ปรับกรอบ ขนาดตัวอักษร ฟอนต์ สี ได้เหมือนกล่องคอมเมนต์, เส้นชี้ตามกล่อง,
กล่องจากรุ่นก่อนปรับได้ด้วย, คำตอบของคนอื่นที่ผูกกับกล่องไม่หาย. หน้าทดสอบแต่งขึ้นทั้งหมด. ลงทะเบียนกับชุดใน selftest_gui.all_checks()."""
from __future__ import annotations

import pymupdf

from . import i18n, textbox as TB
from .annots import add_freetext, annot_items, link_group, move_annot
from .selftest_gui import check
from .selftest_page import Hand, _text
from .upright import upright

P, R = pymupdf.Point, pymupdf.Rect


def _sheet(lines=("Invoice number AB-0042", "Total amount 5,000 baht due", "Thank you"), size=(520, 740)):
    d = pymupdf.open(); p = d.new_page(width=size[0], height=size[1])
    for k, t in enumerate(lines):
        _text(p, 60, 100 + 60 * k, t)
    return d, p


def _box(p):
    return next(i for i in annot_items(p) if i.kind == "FreeText")


def _ink(p, q, near=1.5) -> bool:
    """มีหมึกตรงจุด q (พิกัดหน้าก่อนหมุน) ตามที่ตาเห็น."""
    q = P(q) * p.rotation_matrix; clip = R(q.x - near, q.y - near, q.x + near, q.y + near)
    px = p.get_pixmap(matrix=pymupdf.Matrix(4, 4), clip=clip, colorspace=pymupdf.csGRAY)
    return min(px.samples, default=255) < 215


def _line(p, tip, box) -> str:
    """เส้นชี้ต้องเห็นตลอดทางจาก tip ถึงขอบกล่อง ('' = ครบ). คำนวณปลายที่กล่องเองจากด้านที่ใกล้ที่สุด."""
    at = P(min(max(tip.x, box.x0), box.x1), min(max(tip.y, box.y0), box.y1)); miss = []
    if tip.x < box.x0 - 1 or tip.x > box.x1 + 1:
        if (box.x0 - tip.x if tip.x < box.x0 else tip.x - box.x1) >= max(box.y0 - tip.y, tip.y - box.y1):
            at.y = min(max(tip.y, box.y0 + 6), box.y1 - 6)
        else:
            at.x = min(max(tip.x, box.x0 + 6), box.x1 - 6)
    else:
        at.x = min(max(tip.x, box.x0 + 6), box.x1 - 6)
    for k in (0.15, 0.4, 0.65, 0.9):
        q = tip + (at - tip) * k
        if not _ink(p, q):
            miss.append((round(q.x), round(q.y)))
    return f"no line at {miss}" if miss else ""


def _older(p, border=(0.85, 0, 0)):
    """ขีดฆ่า + กล่องแบบที่ v1.0.0 และรุ่นก่อนเขียนลงไฟล์."""
    r = p.search_for("5,000 baht")[0]; s = p.add_strikeout_annot(r); s.set_info(content="old note"); s.update(); x = s.xref
    f = add_freetext(p, R(300, 300, 380, 325), "old note", border, (P((r.x0 + r.x1) / 2, r.y1), P(306, 300))); link_group(p.parent, f.xref, x)
    return f.xref, P((r.x0 + r.x1) / 2, r.y1)


@check("strike + comment with a real mouse: type in the box on the page; font size, colour and frame change from the panel, the handles stretch it, the arrow follows and keeps pointing at the struck words, undo and saving keep it all")
def _(b):
    bad = []; i18n.put(strikenote=None); d, p = _sheet(); w = b.win(d, mode="pointer", size=(1100, 900)); h = Hand(b, w); v = w.viewer
    r = w.doc[0].search_for("5,000 baht")[0]; mid = (r.y0 + r.y1) / 2; h.drag((r.x0 + 1, mid), (r.x1 - 1, mid)); v.bar.run("sel_comment"); b.pump(40)
    ed = v.inline
    if type(ed).__name__ != "TextBoxEditor" or w._insp_w is not w.tb_panel or not w.tb_panel.card2.isVisible():
        return False, f"typing opens in {type(ed).__name__}, panel {type(w._insp_w).__name__}"
    ed.insertPlainText("Please change"); w.tb_panel.size_box.setValue(14); b.pump(20); v.finish_inline(); b.pump(60)
    it = _box(w.doc[0]); tip = it.tip; st = TB.get_style(w.doc, it.xref)
    if st is None or st.size != 14 or tip is None or v.sel_ann != (0, it.xref):
        return False, f"after typing: style {st}, tip {tip}, selected {v.sel_ann}"
    if not (r + (-2, -2, 2, 2)).contains(tip):
        bad.append(f"the arrow points at {tip}, the struck words are at {r}")
    steps = [(tuple(it.box), 14.0)]

    def look(what, size):
        it = _box(w.doc[0]); steps.append((tuple(it.box), TB.get_style(w.doc, it.xref).size)); miss = _line(w.doc[0], tip, it.box)
        if abs(it.tip - tip) > 0.1 or miss or v.sel_ann != (0, it.xref) or steps[-1][1] != size:
            bad.append(f"{what}: tip {tip} -> {it.tip}, {miss}, selected {v.sel_ann}, size {steps[-1][1]}")
        return it.box
    was = look("typed", 14.0); h.drag((was.x0 + 12, was.y0 + 8), (was.x0 + 62, was.y0 + 128)); was = look("moved down", 14.0); h.drag(tuple(was.br), (was.x1 + 70, was.y1 + 50)); now = look("corner pulled", 14.0)
    if abs(now.x1 - was.x1 - 70) > 2 or abs(now.y1 - was.y1 - 50) > 2 or abs(now.x0 - was.x0) > 0.1:
        bad.append(f"corner pulled by 70, 50: {was} -> {now}")
    for side, to in (("l", (-30, 0)), ("r", (-40, 0)), ("t", (0, -20)), ("b", (0, 15))):
        q = look(f"before {side}", 14.0); c = {"l": (q.x0, (q.y0 + q.y1) / 2), "r": (q.x1, (q.y0 + q.y1) / 2), "t": ((q.x0 + q.x1) / 2, q.y0), "b": ((q.x0 + q.x1) / 2, q.y1)}[side]
        h.drag(c, (c[0] + to[0], c[1] + to[1])); n = look(f"side {side}", 14.0); k = "ltrb".index(side)
        if abs(n[k] - q[k] - (to[0] or to[1])) > 2 or any(abs(n[j] - q[j]) > 2 for j in range(4) if j != k):
            bad.append(f"side {side} pulled by {to}: {q} -> {n}")
    w.tb_panel.size_box.setValue(22); b.pump(30); big = look("size 22", 22.0)
    w.tb_panel.border_box.setCurrentIndex(next(i for i, (n, _c) in enumerate(TB.BORDERS) if n == "น้ำเงิน")); b.pump(30); look("blue frame", 22.0)
    h.drag((big.x0 + 12, big.y0 + 12), (big.x0 + 82, big.y0 + 112)); moved = look("moved", 22.0)
    if abs(moved.x0 - big.x0 - 70) > 2 or abs(moved.y0 - big.y0 - 100) > 2 or abs(moved.width - big.width) > 0.1:
        bad.append(f"moved by 70, 100: {big} -> {moved}")
    pr = w.doc[0].rect                                      # ลากจุดจับเลยขอบกระดาษ: หยุดที่ขอบ
    for side in "tblr":
        q = _box(w.doc[0]).box; mx, my = (q.x0 + q.x1) / 2, (q.y0 + q.y1) / 2; w.viewer.ensureVisible(round(mx * v.zoom), round(my * v.zoom)); b.pump(10)
        a, c = {"t": ((mx, q.y0), (mx, -60)), "b": ((mx, q.y1), (mx, pr.y1 + 60)), "l": ((q.x0, my), (-60, my)), "r": ((q.x1, my), (pr.x1 + 60, my))}[side]
        h.drag(a, c); n = _box(w.doc[0]).box
        if not (pr + (-1, -1, 1, 1)).contains(n) or n.width * n.height < q.width * q.height * 1.02:
            bad.append(f"side {side} pulled past the edge of the page {pr}: {q} -> {n}")
        w.undo(); b.pump(5); v.select_ann(0, _box(w.doc[0]).xref); b.pump(5)
    got = TB.get_style(w.doc, _box(w.doc[0]).xref)
    if TB.color_name(got.border, TB.BORDERS) != "น้ำเงิน" or "Please change" not in _box(w.doc[0]).content:
        bad.append(f"frame {got.border}, text {_box(w.doc[0]).content!r}")
    b2 = pymupdf.open("pdf", w.doc.tobytes(garbage=3)); it = _box(b2[0]); miss = _line(b2[0], it.tip, it.box)
    if max(abs(a - c) for a, c in zip(it.box, moved)) > 0.1 or miss or TB.get_style(b2, it.xref) != got:
        bad.append(f"saved and opened: {moved} -> {it.box}, {miss}")
    while w.cur.history and len([i for i in annot_items(w.doc[0])]) == 2:
        w.undo(); b.pump(5)
    if annot_items(w.doc[0]):
        bad.append(f"undone to the start: {[i.kind for i in annot_items(w.doc[0])]}")
    w.redo(); b.pump(5); it = _box(w.doc[0])
    if (tuple(round(x, 1) for x in it.box), TB.get_style(w.doc, it.xref).size) != (tuple(round(x, 1) for x in steps[0][0]), 14.0):
        bad.append(f"redo: {it.box}, was {steps[0]}")
    if w.sc_style is None or w.sc_style.size != 22 or w.tb_style.size == 22:
        bad.append(f"remembered for the next strike + comment {w.sc_style}, for the comment tool {w.tb_style.size}")
    i18n.put(strikenote=None)
    return not bad, "; ".join(bad) or "ok"


@check("strike + comment: long text does not end up over the words of the page, nothing typed leaves the strike-through only, very small and turned pages work, the box never leaves the page")
def _(b):
    bad = []; i18n.put(strikenote=None)
    lines = [f"Line {k} of the page with 5,00{k} baht and some more words here" for k in range(8)]
    for name, size, turn in (("page", (520, 740), 0), ("turned", (520, 740), 90), ("label", (170, 113), 0)):
        for typed in ("ok", "word " * 40, ""):
            d = pymupdf.open(); p = d.new_page(width=size[0], height=size[1])
            for k, t in enumerate(lines if name != "label" else ["Lot 5,003"]):
                _text(p, 60 if name != "label" else 12, 100 + 16 * k if name != "label" else 30, t, 11)
            words = [R(x[:4]) for x in p.get_text("words")]; p.set_rotation(turn); m = pymupdf.Matrix(p.rotation_matrix); w = b.win(d, size=(1000, 800)); tag = f"{name}/{typed[:4]!r}"; r = p.search_for("5,003" if name == "label" else "5,003 baht")
            w._comment_box(0, None, r, "5,003"); ed = w.viewer.inline; ed.setPlainText(typed.strip()); w.viewer.finish_inline(); b.pump(40)
            page, kinds = w.doc[0], sorted(i.kind for i in annot_items(w.doc[0]))
            if kinds != (["FreeText", "StrikeOut"] if typed else ["StrikeOut"]):
                bad.append(f"{tag}: {kinds}"); b.close(); continue
            if typed:
                it = _box(page); over = [x for x in words if abs((x * m).normalize() & it.box) > 4]     # หน้าที่หมุนถูกปรับให้ตรงแล้ว: คำอยู่ตามที่ตาเห็น
                if over and name != "label":
                    bad.append(f"{tag}: box {it.box} lies on {len(over)} words")
                if not (page.rect + (-1, -1, 1, 1)).contains(it.box):
                    bad.append(f"{tag}: box {it.box} leaves the page {page.rect}")
                if it.content != typed.strip() or name != "label" and _line(page, it.tip, it.box):
                    bad.append(f"{tag}: {it.content[:20]!r} {_line(page, it.tip, it.box)}")
            b.close()
    for turn in (0, 90, 180, 270):                                  # ตัวใหญ่จนกล่องยาวกว่าหน้า แล้วลดกลับ: กล่องต้องยังอยู่บนหน้า
        d, p = _sheet(); st = TB.note_style(); x = TB.add_textbox(p, R(200, 300, 300, 330), "word " * 60, st, turn=turn).xref
        for size in (40, 6):
            TB.restyle(p, x, TB.with_changes(st, size=size)); q = _box(p).box
            head = {0: q.y0, 90: q.x0, 180: p.rect.y1 - q.y1, 270: p.rect.x1 - q.x1}[turn]
            if head < 0 or size == 6 and not (p.rect + (-1, -1, 1, 1)).contains(q):
                bad.append(f"text turned {turn}, {size} pt: box {q} off the page")
    return not bad, "; ".join(bad) or "ok"


@check("strike + comment boxes made by an earlier version can be adjusted too: handles, size from the panel, typing in the box; moving alone does not change how they look, the arrow is never lost")
def _(b):
    bad = []; d, p = _sheet(); x, tip = _older(p); data = d.tobytes()
    d = pymupdf.open("pdf", data); p = d[0]; it = _box(p); old = p.get_pixmap(dpi=144, clip=it.box + (2, 2, -2, -2)).samples; x = it.xref
    for dx, dy in ((0, 60), (-160, -60 - round(it.box.y0 - tip.y) - 10), (160, 70 + round(it.box.y0 - tip.y))):         # ย้าย, ไปทับปลายเส้น, แล้วออกมา
        x = move_annot(p, x, dx, dy)
    n = _box(p)
    if abs(n.box.y0 - it.box.y0 - 60) > 1 or n.tip is None or abs(n.tip - tip) > 0.5 or _line(p, tip, n.box):
        bad.append(f"moved {it.box} -> {n.box}, tip {tip} -> {n.tip} {_line(p, tip, n.box) if n.tip else ''}")
    if p.get_pixmap(dpi=144, clip=n.box + (2, 2, -2, -2)).samples != old or TB.drawn_here(d, n.xref):
        bad.append("moving changed how the box looks")
    w = b.win(pymupdf.open("pdf", data), mode="pointer", size=(1100, 900)); h = Hand(b, w); v = w.viewer; q = _box(w.doc[0]).box
    h.click(q.x0 + 30, q.y0 + 12)
    if w._insp_w is not getattr(w, "tb_panel", None) or v.pages[0]._sel_tb() is None:
        return False, "; ".join(bad + ["selecting it shows no text box panel or handles"])
    h.drag(tuple(q.br), (q.x1 + 60, q.y1 + 40)); n = _box(w.doc[0])
    if abs(n.box.x1 - q.x1 - 60) > 2 or abs(n.box.y1 - q.y1 - 40) > 2 or _line(w.doc[0], tip, n.box):
        bad.append(f"stretched {q} -> {n.box} {_line(w.doc[0], tip, n.box)}")
    w.tb_panel.size_box.setValue(18); b.pump(30); n = _box(w.doc[0])
    if TB.get_style(w.doc, n.xref).size != 18 or n.content != "old note" or _line(w.doc[0], tip, n.box):
        bad.append(f"size 18: {TB.get_style(w.doc, n.xref)} {n.content!r}")
    v.pages[0].viewer.request_action.emit("annotedit", 0, (n, None, None)); b.pump(30); h.type(" longer", end=True)
    if [i.content for i in annot_items(w.doc[0])] != ["old note longer"] * 2 or type(v.inline).__name__ != "TextBoxEditor":
        bad.append(f"typed: {[(i.kind, i.content) for i in annot_items(w.doc[0])]} in {type(v.inline).__name__}")
    return not bad, "; ".join(bad) or "ok"


@check("a comment box with another person's reply: moving, resizing, restyling, typing or replacing words never loses the reply, the author or the link to the strike-through; the text of the strike-through follows the box, both ways")
def _(b):
    from .find import find, locate, read_page, replace
    bad = []
    for kind in ("plain", "arrow", "older"):
        d, p = _sheet()
        if kind == "older":
            x, _tip = _older(p)
        else:
            s = p.add_strikeout_annot(p.search_for("5,000 baht")[0]); s.set_info(content="old note"); s.update()
            x = TB.add_textbox(p, R(300, 300, 400, 330), "old note", TB.note_style(), title="Somchai", tip=P(150, 165) if kind == "arrow" else None).xref; link_group(d, x, s.xref)
        d.xref_set_key(x, "NM", "(box-1)"); d.xref_set_key(x, "F", "132"); a = p.add_text_annot((450, 60), "agreed"); d.xref_set_key(a.xref, "IRT", f"{x} 0 R"); a = None
        keep = lambda: (sorted(i.kind for i in annot_items(p)), [d.xref_get_key(_box(p).xref, k) for k in ("NM", "F", "IRT", "RT", "T")], [i.content for i in annot_items(p) if i.kind == "Text"])
        was = keep(); steps = [("move", lambda: move_annot(p, _box(p).xref, 20, 30)), ("resize", lambda: TB.restyle(p, _box(p).xref, rect=_box(p).box + (0, 0, 40, 40), min_h=60)),
                               ("restyle", lambda: TB.restyle(p, _box(p).xref, TB.with_changes(TB.get_style(d, _box(p).xref), size=15))), ("type", lambda: TB.restyle(p, _box(p).xref, text="new words"))]

        def swap():
            hits = [q for q in find(read_page(p), 0, "words")]; locate(p, hits, "words"); replace(d, hits, "words", "terms", lambda: None)
        steps.append(("replace", swap))
        wide = _box(p).box.width; steps.insert(0, ("text in the comment list", lambda: move_annot(p, _box(p).xref, 0, 0, text="old words", size=(33, 20))))
        for name, do in steps:
            do()
            if name == "text in the comment list" and abs(_box(p).box.width - wide) > 0.1:
                bad.append(f"{kind}, {name}: frame {wide} -> {_box(p).box.width}")
            if keep() != was:
                bad.append(f"{kind}, {name}: {was} -> {keep()}")
        if [i.content for i in annot_items(p) if i.kind == "StrikeOut"] != ["new terms"]:
            bad.append(f"{kind}: strike-through still says {[i.content for i in annot_items(p) if i.kind == 'StrikeOut']}")
    return not bad, "; ".join(bad) or "ok"


@check("words of the page that lie under the arrow of a comment, not under its box: found, replaced and edited as page text; the arrow box is replaced as a box; copies, turned pages and black-out treat the box as a box")
def _(b):
    bad = []; i18n.put(strikenote=None); d, p = _sheet(); _text(p, 200, 260, "Middle words"); r = p.search_for("5,000 baht")[0]
    TB.add_textbox(p, R(330, 330, 440, 360), "Box words", TB.note_style(), tip=P(r.x1, r.y1)); w = b.win(d, mode="edittext", size=(1100, 900)); h = Hand(b, w); v = w.viewer
    q = w.doc[0].search_for("Middle")[0]; h.click((q.x0 + q.x1) / 2, (q.y0 + q.y1) / 2)
    if not v.inline_active() or "Middle" not in v.inline.text():
        bad.append(f"click on words under the arrow opened {type(v.inline).__name__}")
    v.finish_inline(); b.pump(20)
    from .find import find, locate, read_page
    for word, want in (("Middle", "para"), ("Box", "box")):
        hits = find(read_page(w.doc[0]), 0, word); locate(w.doc[0], hits, word)
        if [x.target and x.target[0] for x in hits] != [want]:
            bad.append(f"{word}: {[(x.target and x.target[0], x.why) for x in hits]}")
    from .blackout import black_out
    for name, at, left in (("beside the arrow", R(320, 200, 360, 230), 2), ("on the arrow", R(230, 230, 260, 260), 1), ("on the box", R(390, 312, 440, 322), 1), ("on the struck words", R(150, 145, 190, 165), 0)):
        d, p = _sheet(); s = p.add_strikeout_annot(R(140, 146, 200, 164)); s.set_info(content="SECRETNOTE"); s.update()
        link_group(d, TB.add_textbox(p, R(330, 300, 440, 330), "SECRETNOTE", TB.note_style(), tip=P(150, 165)).xref, s.xref); s = None
        black_out(p, at); n = annot_items(p); raw = pymupdf.open("pdf", d.tobytes(garbage=3)); texts = [i.content for i in annot_items(raw[0])]
        if len(n) != left or left < 2 and any(texts):
            bad.append(f"black-out {name}: {len(n)} comments left (want {left}), they say {texts}")
    d, p = _sheet(); x = TB.add_textbox(p, R(300, 300, 400, 330), "Copy me", TB.note_style(), tip=P(150, 165)).xref; w = b.win(d, size=(1100, 900)); it = _box(w.doc[0])
    w.copy_annot(0, it); w.paste_image_clipboard(0, P(120, 420)); b.pump(30); two = [i for i in annot_items(w.doc[0]) if i.kind == "FreeText"]
    if len(two) != 2 or abs(two[1].box.width - it.box.width) > 0.5 or abs(two[1].box.height - it.box.height) > 0.5 or two[1].tip is not None:
        bad.append(f"copy of {it.box}: {[(i.box, i.tip) for i in two]}")
    for turn in (90, 180, 270):                                     # หน้าที่หมุน: เส้นชี้และกล่องอยู่ที่เดิมบนกระดาษ ปรับขนาดแล้วยังถูก
        d, p = _sheet(); x = TB.add_textbox(p, R(300, 300, 400, 330), "Turned", TB.note_style(), tip=P(150, 165)).xref; p.set_rotation(turn)
        x = TB.restyle(p, x, rect=R(300, 300, 420, 360), min_h=60); it = _box(p)
        if max(abs(a - c) for a, c in zip(it.box, (300, 300, 420, 360))) > 0.1 or abs(it.tip - P(150, 165)) > 0.1 or _line(p, it.tip, it.box):
            bad.append(f"turned {turn}: {it.box} {it.tip} {_line(p, it.tip, it.box)}")
        was = p.get_pixmap(dpi=100); upright(p); p = d[0]; it = _box(p); TB.restyle(p, it.xref); now = p.get_pixmap(dpi=100)
        if sum(abs(a - c) > 60 for a, c in zip(was.samples, now.samples)) or _line(p, it.tip, it.box):         # ปรับหน้าให้ตรงแล้ววาดกล่องใหม่: หน้าตาเดิมทุกจุด
            bad.append(f"straightened from {turn} and drawn again: looks different {_line(p, it.tip, it.box)}")
    return not bad, "; ".join(bad) or "ok"


@check("a selected comment box that lies on form fields: its handles stretch it and a drag moves it, the field does not open; a plain click still edits the box or opens the field")
def _(b):
    bad = []
    for mode in ("pointer", "edittext"):
        for value in ("", "filled in"):
            d, p = _sheet(); f = pymupdf.Widget(); f.field_name, f.field_type, f.rect, f.field_value = "F", pymupdf.PDF_WIDGET_TYPE_TEXT, R(180, 300, 480, 420), value; p.add_widget(f)
            x = TB.add_textbox(p, R(240, 340, 340, 370), "Over a field", TB.note_style(), tip=P(150, 165)).xref; w = b.win(d, mode=mode, size=(1100, 900)); h = Hand(b, w); v = w.viewer; tag = f"{mode}/{value!r}"
            v.select_ann(0, x); b.pump(5); q = _box(w.doc[0]).box; h.drag(tuple(q.br), (q.x1 + 50, q.y1 + 30)); n = _box(w.doc[0]).box
            if v.inline_active() or abs(n.x1 - q.x1 - 50) > 2 or abs(n.y1 - q.y1 - 30) > 2 or abs(n.tl - q.tl) > 0.5:
                bad.append(f"{tag}: corner pulled {q} -> {n}, opened {type(v.inline).__name__}"); v.finish_inline()
            q = _box(w.doc[0]).box; h.drag((q.x0 + 12, q.y0 + 9), (q.x0 - 18, q.y0 + 139)); n = _box(w.doc[0]).box
            if v.inline_active() or abs(n.x0 - q.x0 + 30) > 2 or abs(n.y0 - q.y0 - 130) > 2:
                bad.append(f"{tag}: dragged {q} -> {n}, opened {type(v.inline).__name__}"); v.finish_inline()
            w.undo(); b.pump(5); v.select_ann(0, _box(w.doc[0]).xref); b.pump(5); q = _box(w.doc[0]).box; h.click(q.x0 + 12, q.y0 + 9); want = "FieldEditor" if value else "TextBoxEditor"
            if type(v.inline).__name__ != want or not v.inline_active():
                bad.append(f"{tag}: a click opened {type(v.inline).__name__}, want {want}")
            v.finish_inline(); b.pump(5); q = _box(w.doc[0]).box; spots = {f"box {i}{j}": (q.x0 + 1 + (q.width - 2) * i / 2, q.y0 + 1 + (q.height - 2) * j / 2) for i in range(3) for j in range(3) if (i, j) != (1, 1)}
            for name, at in spots.items():                          # คลิกเฉยๆ ตรงจุดจับ (กล่องเล็ก/จอเล็ก: จุดจับคลุมเกือบทั้งกล่อง) = คลิกที่กล่อง
                v.select_ann(0, _box(w.doc[0]).xref); b.pump(5); h.click(*at)
                if type(v.inline).__name__ != want or not v.inline_active():
                    bad.append(f"{tag}: a click on the handle at {name} opened {type(v.inline).__name__}, want {want}")
                v.finish_inline(); b.pump(5)
            b.close()
    for kind, pts in (("check", ((200, 320), (214, 334))), ("line", ((200, 320), (260, 350)))):      # เครื่องหมายที่วาดทับช่องแล้วยังเลือกอยู่
        d, p = _sheet(); f = pymupdf.Widget(); f.field_name, f.field_type, f.rect = "F", pymupdf.PDF_WIDGET_TYPE_TEXT, R(180, 300, 480, 420); p.add_widget(f)
        w = b.win(d, mode=kind, size=(1100, 900)); h = Hand(b, w); v = w.viewer; h.drag(*pts); w.set_mode("pointer"); b.pump(5)
        it = next((i for i in v.annots_on(0) if i.look is not None), None)
        if it is None:
            bad.append(f"{kind}: nothing drawn, {[i.kind for i in v.annots_on(0)]}"); b.close(); continue
        v.select_ann(0, it.xref); b.pump(5); q = pymupdf.Rect(it.box); k = list(v.pages[0]._ann_handles(it).values())[-1]
        h.click(k.x() / v.zoom, k.y() / v.zoom)
        if type(v.inline).__name__ != "FieldEditor" or not v.inline_active():
            bad.append(f"{kind}: a click on the handle opened {type(v.inline).__name__}, want the field")
        v.finish_inline(); b.pump(5); v.select_ann(0, it.xref); b.pump(5); h.drag((k.x() / v.zoom, k.y() / v.zoom), (k.x() / v.zoom + 30, k.y() / v.zoom + 30))
        n = next(i for i in v.annots_on(0) if i.look is not None).box
        if v.inline_active() or n.width < q.width + 15:
            bad.append(f"{kind}: handle pulled {q} -> {n}, opened {type(v.inline).__name__ if v.inline_active() else None}")
        b.close()
    return not bad, "; ".join(bad) or "ok"
