"""เทสต์รูปวาด (core/draw.py, core/draw_ui.py): เครื่องหมายถูก/กากบาท และการแก้สี ความหนา ขนาดหลังวาด. ลงทะเบียนกับชุดใน selftest_gui.all_checks()."""
from __future__ import annotations

import pymupdf

from . import draw
from .i18n import tr
from .selftest_box import _Mouse
from .selftest_gui import check

RED, BLUE = (0.85, 0.0, 0.0), (0.0, 0.3, 0.9)
P, R = pymupdf.Point, pymupdf.Rect
THINGS = {"arrow": (P(100, 100), P(200, 130)), "line": (P(100, 160), P(200, 160)), "rect": R(100, 200, 200, 260), "ellipse": R(250, 200, 350, 260),
          "pen": [P(100, 300), P(130, 340), P(180, 310)], "check": R(300, 300, 320, 320), "cross": R(350, 300, 370, 320)}


def _near(a, b, tol=0.06) -> bool:
    return max(abs(u - v) for u, v in zip(a, b)) <= tol


def _page(rot=0, crop=False) -> pymupdf.Document:
    d = pymupdf.open(); p = d.new_page(width=595, height=842)
    p.insert_text((60, 80), "Sample page for drawing", fontsize=16)
    for k in range(3):
        p.insert_text((60, 430 + k * 14), "A paragraph lies here and stays editable under a large frame.", fontsize=11)
    p.draw_rect((60, 560, 74, 574)); p.insert_text((80, 571), "Agree", fontsize=11)
    if crop:
        p.set_cropbox(R(30, 40, 560, 800))
    p.set_rotation(rot)
    return pymupdf.open("pdf", d.tobytes())


def _stroke(p) -> list:
    """กลางแนวเส้นของกรอบ/วงรีที่ล้อมกลางหน้า วัดจากภาพที่วาดจริง: ซ้าย บน ขวา ล่าง (ค่าที่อ่านจากไฟล์บอกไม่ได้ว่าโปรแกรมวาดเส้นตรงไหน)."""
    k = 8; pm = p.get_pixmap(matrix=pymupdf.Matrix(k, k), colorspace=pymupdf.csGRAY); out, px = [], pm.samples
    for v in ([px[pm.height // 2 * pm.stride + x] < 140 for x in range(pm.width)], [px[y * pm.stride + pm.width // 2] < 140 for y in range(pm.height)]):
        a = v.index(True); z = v.index(False, a); e = len(v) - v[::-1].index(True); s = max(i for i in range(e) if not v[i]) + 1
        out.append(((a + z) / 2 / k, (s + e) / 2 / k))
    return [out[0][0], out[1][0], out[0][1], out[1][1]]


@check("drawings keep their place, colour, width and dashes when one of them is changed; every kind can be resized and lines can be moved by their ends, on straight, turned and cropped pages, also after saving")
def _(b):
    for rot, crop in ((0, False), (90, False), (270, True)):
        d = _page(rot, crop)
        for what, arg in THINGS.items():
            p = d[0]; a = draw.add(p, what, arg, RED, 2.0); a.update(); x = a.xref; was = draw.look(p, x)
            if was.what != what or not _near(was.color, RED, 0.01) or was.width != 2:
                return False, f"{rot} {what}: drawn as {was.what} {was.color} {was.width}"
            draw.restyle(p, x, width=5.0); draw.restyle(p, x, color=BLUE); now = draw.look(p, x)
            if not _near(now.frame, was.frame) or now.width != 5 or not _near(now.color, BLUE, 0.01) or now.what != what:
                return False, f"{rot} {what}: restyled {now}"
            f = was.frame; to = R(f.x0 + 10, f.y0 + 5, f.x0 + 10 + f.width * 1.5, f.y0 + 5 + f.height * 2); draw.reshape(p, x, to)
            d = pymupdf.open("pdf", d.tobytes()); p = d[0]; back = [draw.read(p, a) for a in p.annots()][-1]      # บันทึกแล้วเปิดใหม่
            if not _near(back.frame, to) or back.width != 5 or not _near(back.color, BLUE, 0.01) or back.what != what:
                return False, f"{rot} {what}: resized to {to}, reopened as {back}"
            if back.ends:
                draw.set_ends(p, back.xref, P(60, 60), P(90, 400)); now = draw.look(p, back.xref)
                if not _near((*now.ends[0], *now.ends[1]), (60, 60, 90, 400)) or now.what != what:
                    return False, f"{rot} {what}: ends {now.ends}"
        if len(list(d[0].annots())) != len(THINGS):
            return False, f"{rot}: {len(list(d[0].annots()))} drawings"
    d = _page(); p = d[0]; a = p.add_rect_annot(R(100, 100, 200, 150)); a.set_border(width=1, dashes=[4, 2]); a.set_colors(stroke=(0, 0, 0), fill=(1, 1, 0.6)); a.set_info(content="a remark", title="Somebody"); a.update()      # จากโปรแกรมอื่น
    x = a.xref; draw.restyle(p, x, color=BLUE); draw.restyle(p, x, width=3.0); draw.reshape(p, x, R(120, 120, 260, 200)); a = next(q for q in p.annots() if q.xref == x)
    if list(a.border["dashes"]) != [4, 2] or not _near(a.colors["fill"], (1, 1, 0.6), 0.01) or a.info["content"] != "a remark" or a.info["title"] != "Somebody":
        return False, f"a dashed, filled frame with a remark lost something: {a.border} {a.colors} {a.info}"
    for what in ("rect", "ellipse"):
        for rot, crop in ((0, False), (90, False), (0, True)):
            d = pymupdf.open(); p = d.new_page(width=300, height=300); crop and p.set_cropbox(R(10, 0, 290, 300)); p.set_rotation(rot); at = R(90, 120, 190, 180) if crop else R(100, 120, 200, 180); a = draw.add(p, what, at, (0, 0, 0), 2.0); a.update(); x = a.xref
            seen = lambda r: tuple((R(r) * p.rotation_matrix).normalize())
            for step, to in (("width 6", at), ("resized", at + (-12, -10, 12, 10)), ("width 1", at + (-12, -10, 12, 10))):
                draw.reshape(p, x, to) if step == "resized" else draw.restyle(p, x, width=float(step[-1])); got = _stroke(p)
                if not _near(got, seen(to), 0.15) or not _near(draw.look(p, x).frame, to):
                    return False, f"{rot} {what}, {step}: the line is drawn at {got}, wanted {seen(to)}, read as {draw.look(p, x).frame}"
    return True, "7 kinds x 3 kinds of pages"


@check("draw with a real mouse: check mark and cross by a click, by a drag and into a form's box; after drawing, colour, width and size change from the panel, the handles, the menu and the keys; every step can be undone")
def _(b):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest
    for rot in (0, 90):
        w = b.win(_page(rot), size=(1300, 900)); v = w.viewer; m = _Mouse(b, w); first = w.doc[0].get_pixmap(dpi=80).samples
        at = lambda x, y: m.pw.disp_rect(R(x, y, x, y)).center()
        got = lambda: (w._drawn_selected() or (0, None))[1]
        look = lambda: got().look
        click = lambda p: (m.press(p), m.release(), b.pump(40))
        span = lambda p, q: (m.drag(p, q.x() - p.x(), q.y() - p.y()), b.pump(40))
        w.set_mode("check"); b.pump(40)
        if w._insp_w is not getattr(w, "draw_panel", 0) or w.draw_panel.place.isVisible():
            return False, f"{rot}: the draw tool shows no settings for the next drawing"
        click(at(300, 200))
        if got() is None or look().what != "check" or not _near(look().frame, (293, 193, 307, 207), 1.5) or len(w.history) != 1:
            return False, f"{rot}: a click with the check mark: {got() and look()}, {len(w.history)} steps"
        a, low, z = (P(q) * w.doc[0].rotation_matrix for q in look().paths[0])
        if not a.x < low.x < z.x or not z.y < a.y < low.y:                      # ตั้งตรงตามที่ตาเห็น แม้หน้าถูกหมุน
            return False, f"{rot}: the check mark does not stand upright: {a} {low} {z}"
        w.set_mode("cross"); span(at(400, 200), at(440, 230))
        if look().what != "cross" or not _near(look().frame, (400, 200, 440, 230), 1.5):
            return False, f"{rot}: a dragged cross {look()}"
        click(at(67, 567))                                     # ช่อง □ ในแบบฟอร์ม
        if look().what != "cross" or not R(60, 560, 74, 574).contains(look().frame) or look().frame.width < 5:
            return False, f"{rot}: a cross in a box {look()}"
        n = len(w.history); v.select_ann(None); click(at(67, 567))
        if got() is None or len(w.history) != n:
            return False, f"{rot}: a second click on a marked box must take the mark, not draw another"
        w.set_mode("ellipse"); v.select_ann(None); click(at(200, 300))
        if got() is not None or len(w.history) != n or not w.state_label.text().startswith("["):
            return False, f"{rot}: a click without a drag with the ellipse tool: '{w.state_label.text()}'"
        w.set_mode("rect"); span(at(120, 250), at(260, 330)); f = R(look().frame); p = w.draw_panel
        if look().what != "rect" or not p.place.isVisible() or p.b_del.isHidden():
            return False, f"{rot}: panel after drawing {look()}"
        k = p.color.findText(tr("น้ำเงิน")); p.color.setCurrentIndex(k); p.color.activated.emit(k); b.pump(40); p.width.setValue(4); b.pump(40)
        if not _near(look().color, BLUE, 0.01) or look().width != 4 or not _near(look().frame, f):
            return False, f"{rot}: colour and width in the panel {look()}"
        sw = p.sw.value(); p.sw.setValue(sw + 10); b.pump(40); g = look().frame; wide = (g.width - f.width, g.height - f.height)
        if not _near(wide, (0, 10 / 25.4 * 72) if rot else (10 / 25.4 * 72, 0), 0.4):
            return False, f"{rot}: 10 mm wider in the panel: {wide}"
        g = R(look().frame); h = m.pw._ann_handles(got())["br"]; span(h, h + QPointF(30, 20)); z = v.zoom; grew = (look().frame.width - g.width, look().frame.height - g.height)
        if not _near(grew, (20 / z, 30 / z) if rot else (30 / z, 20 / z), 1.2) or look().width != 4:
            return False, f"{rot}: a corner pulled 30x20 px: {grew}"
        g = R(look().frame); c = m.pw.disp_rect(g); c = QPointF(c.left() + c.width() * 0.3, c.top()); span(c, c + QPointF(-25, 0)); QTest.keyClick(m.pw, Qt.Key_Down, Qt.ShiftModifier); b.pump(40)
        q = look().frame * w.doc[0].rotation_matrix; o = g * w.doc[0].rotation_matrix
        if abs(q.x0 - o.x0 + 25 / z) > 1.2 or abs(q.y0 - o.y0 - 10) > 1.2 or abs(q.width - o.width) > 0.2:
            return False, f"{rot}: dragged left, Shift+Down: {o} -> {q}"
        w._set_ann_style(color=RED); b.pump(20); m.pw.viewer.request_action.emit("annotlook", 0, (got(), (None, 1.0), None)); b.pump(40)      # เมนูวาด > สีเส้น, คลิกขวา > ความหนา
        if not _near(look().color, RED, 0.01) or look().width != 1:
            return False, f"{rot}: colour and width from the menus {look()}"
        QTest.keyClick(m.pw, Qt.Key_Escape); b.pump(40)
        if got() is not None or w.mode != "rect":
            return False, f"{rot}: Esc must only let go of the drawing: {got()} {w.mode}"
        v.select_ann(0, next(it.xref for it in v.annots_on(0) if it.look.what == "rect")); g = look().frame
        n = len(w.history); c = m.pw.disp_rect(g).center(); span(c, c + QPointF(30, 25)); q = look()      # ในกรอบใหญ่ที่เพิ่งวาด: วาดชิ้นใหม่ ไม่ใช่ย้ายกรอบ
        if len(v.annots_on(0)) != 5 or len(w.history) != n + 1 or max(q.frame.width, q.frame.height) > 30 / v.zoom + 4:
            return False, f"{rot}: drawing inside a large frame: {q}"
        w.undo(); b.pump(40)
        w.set_mode("arrow"); span(at(330, 380), at(420, 350)); a0, a1 = look().ends; h = m.pw._ann_handles(got())
        if set(h) != {"a", "b"}:
            return False, f"{rot}: handles of an arrow {set(h)}"
        span(h["b"], at(450, 300)); e0, e1 = look().ends
        if look().what != "arrow" or not _near(e0, a0, 0.1) or not _near(e1, (450, 300), 1.5):
            return False, f"{rot}: the head pulled to 450,300: {e0} {e1}"
        w._show_comments(); b.pump(60); names = " / ".join(w.cm_list.item(i).text() for i in range(w.cm_list.count()))
        if any(tr(draw.NAMES[k]) not in names for k in ("check", "cross", "rect", "arrow")):
            return False, f"{rot}: comment list {names}"
        n = len(w.history); QTest.keyClick(m.pw, Qt.Key_Delete); b.pump(40)
        if got() is not None or len(w.history) != n + 1 or len(v.annots_on(0)) != 4:
            return False, f"{rot}: Delete: {len(w.history) - n} steps, left {[(it.look.what, it.look.frame) for it in v.annots_on(0)]}"
        paper = w.doc[0].rect + (-3, -3, 3, 3); size = m.pw.size()
        for tool in ("rect", "check", "arrow", "pen"):          # ลากเลยขอบกระดาษ: หยุดที่ขอบ ไม่หลุดไปนอกหน้า
            w.set_mode(tool); v.select_ann(None); span(QPointF(size.width() - 90, size.height() - 70), QPointF(size.width() + 300, size.height() + 200)); q = look().frame * w.doc[0].rotation_matrix
            if not paper.contains(q) or q.width < 40:
                return False, f"{rot}: {tool} dragged over the edge of the paper: {q}"
        v.select_ann(0, next(it.xref for it in reversed(v.annots_on(0)) if it.look.what == "rect")); c = m.pw.disp_rect(look().frame); span(QPointF(c.center().x(), c.top()), QPointF(c.center().x() + 400, c.top() + 300)); q = look().frame * w.doc[0].rotation_matrix
        p.sx.setValue(5000); b.pump(30); r = look().frame * w.doc[0].rotation_matrix
        n = len(w.history); QTest.keyClick(m.pw, Qt.Key_Right, Qt.ShiftModifier); b.pump(30)
        if not paper.contains(q) or not paper.contains(r) or p.sx.value() > 300 or len(w.history) != n or not w.state_label.text().startswith("["):
            return False, f"{rot}: moved over the edge by mouse {q}, by the panel {r} ({p.sx.value()}), by a key: {len(w.history) - n} steps '{w.state_label.text()}'"
        while w.history:
            w.undo(); b.pump(15)
        if w.doc[0].get_pixmap(dpi=80).samples != first:
            return False, f"{rot}: undo to the start does not give the first page"
    return True, "check mark, cross, frame, arrow on straight and turned pages"


@check("the same frame dragged from any of its four corners is the same size, with every tool that takes a frame (black-out, drawings, comment, text box) and at a small zoom")
def _(b):
    from PySide6.QtCore import QPointF
    bad = []
    for rot in (0, 90):
        w = b.win(_page(rot), size=(1000, 700)); v = w.viewer; m = _Mouse(b, w); got = []
        v.request_action.disconnect(); v.request_action.connect(lambda mode, i, what: got.append(R(what)))
        for mode in ("redact", "rect", "comment", "textbox"):
            for zoom in (0.5, 1.3):
                got.clear(); v.set_zoom(zoom); w.set_mode(mode); b.pump(30); x0, y0, x1, y1 = (40, 60, 120, 100) if rot else (60, 40, 140, 80)
                for p, q in (((x0, y0), (x1, y1)), ((x1, y1), (x0, y0)), ((x1, y0), (x0, y1)), ((x0, y1), (x1, y0))):
                    m.drag(QPointF(*p), q[0] - p[0], q[1] - p[1])
                want = (R(x0, y0, x1, y1) * pymupdf.Matrix(1 / v.zoom, 1 / v.zoom) * w.doc[0].derotation_matrix).normalize()
                bad += [(rot, mode, zoom, len(got), [tuple(round(k, 1) for k in g) for g in got], "want", want)] * (len(got) != 4 or any(not _near(g, want, 0.01) for g in got))
        b.close()
    return not bad, str(bad[:3] or "ok")


@check("drawings while editing text: a large frame over a paragraph does not block it, a click on its line takes the frame; the pointer takes the drawing under the mouse, not the big one around it")
def _(b):
    w = b.win(_page(), size=(1300, 900), mode="rect"); v = w.viewer; m = _Mouse(b, w)
    at = lambda x, y: m.pw.disp_rect(R(x, y, x, y)).center()
    click = lambda p: (m.press(p), m.release(), b.pump(60))
    a, z = at(40, 400), at(480, 480); m.drag(a, z.x() - a.x(), z.y() - a.y()); b.pump(40)
    w.set_mode("check"); click(at(430, 475))
    big, small = (it.xref for it in sorted(v.annots_on(0), key=lambda it: -abs(it.box)))
    w.set_mode("edittext"); click(at(150, 427))
    if not v.inline_active():
        return False, "text under a large frame can no longer be edited"
    v.finish_inline(); click(at(40, 440))
    if v.inline_active() or v.sel_ann != (0, big):
        return False, f"a click on the frame's line: {v.sel_ann}"
    v.select_ann(None); w.set_mode("pointer"); click(at(430, 475))
    if v.sel_ann != (0, small):
        return False, f"the pointer took {v.sel_ann}, not the check mark {small}"
    w.set_mode("check"); click(at(200, 250)); under = v.sel_ann; w.set_mode("rect"); a, z = at(120, 180), at(400, 330); m.drag(a, z.x() - a.x(), z.y() - a.y()); b.pump(40); over = v.sel_ann      # กรอบที่วาดทีหลังล้อมเครื่องหมายไว้
    w.set_mode("pointer"); click(at(200, 250))
    if under in (None, over) or v.sel_ann != under:
        return False, f"the pointer took {v.sel_ann}, not the check mark {under} inside the newer frame {over}"
    return True, ""


@check("with the comment list open, Delete still works where the user is: on a drawing, on a paragraph, on a page picture; in the list it deletes the chosen comment")
def _(b):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    w = b.win(_page(), size=(1300, 900), mode="check"); v = w.viewer; m = _Mouse(b, w)
    for x in (200, 300, 400):
        p = m.pw.disp_rect(R(x, 200, x, 200)).center(); m.press(p); m.release()
    w._show_comments(); b.pump(80); w.cm_list.setCurrentRow(0); m.pw.setFocus(); b.pump(40)
    QTest.keyClick(m.pw, Qt.Key_Delete); b.pump(60); left = sorted(round(it.look.frame.x0) for it in v.annots_on(0))
    if left != [193, 293]:
        return False, f"Delete on the third drawing left {left} (the first one is only chosen in the list)"
    w.set_mode("edittext"); b.pump(40); pa = next(p for p in v.paras_on(0) if p.text.startswith("Sample")); v.select_para(0, pa); m.pw.setFocus(); b.pump(20)
    QTest.keyClick(m.pw, Qt.Key_Delete); b.pump(80)
    if "Sample page" in w.doc[0].get_text() or len(v.annots_on(0)) != 2:
        return False, "Delete on a chosen paragraph did not delete it"
    w.cm_list.setCurrentRow(0); w.cm_list.setFocus(); b.pump(20); QTest.keyClick(w.cm_list, Qt.Key_Delete); b.pump(60)
    if len(v.annots_on(0)) != 1:
        return False, "Delete in the list did not delete the chosen comment"
    asked = []; keep = w.delete_pages; w.delete_pages = lambda *a, **k: asked.append(1)
    try:
        w.thumbs.setFocus(); QTest.keyClick(w.thumbs, Qt.Key_Delete); b.pump(40)
    finally:
        w.delete_pages = keep
    return asked == [1], "drawing, paragraph, list, page" if asked else "Delete on a page picture does not reach the page command"
