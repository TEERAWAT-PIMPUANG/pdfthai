"""เทสต์แถบหน้า: ย่อ/ขยายภาพหน้า (แถวละหลายหน้า), เส้นบอกจุดวาง, ลากไฟล์และลากหน้าลงถูกที่, เลื่อนเองเมื่อลากค้างใกล้ขอบ.
หน้าทดสอบแต่งขึ้นทั้งหมด. ลงทะเบียนกับชุดใน selftest_gui.all_checks()."""
from __future__ import annotations

import pymupdf

from . import i18n
from .i18n import tr
from .selftest_gui import _drop, check, texts


def _mixed(n: int) -> pymupdf.Document:
    """แนวตั้งปนแนวนอน: ช่องในแถวเดียวกันสูงไม่เท่ากัน."""
    d = pymupdf.open()
    for i in range(n):
        w, h = (842, 595) if i % 3 == 1 else (595, 842)
        d.new_page(width=w, height=h).insert_text((72, 100), f"P{i + 1}", fontsize=40)
    return d


def _open(b, doc, width: int, cols: int = 1):
    from PySide6.QtCore import Qt
    i18n.put(thumb_cols=1)
    w = b.win(doc); th = w.thumbs
    w.resizeDocks([w.dock_thumbs], [width], Qt.Horizontal); b.steady(lambda: (th.width(), th.iconSize().width()))
    while th.cols < cols:
        was = th.cols; w.page_head.less.click()
        if th.cols == was:
            break
    b.pump(30)
    return w, th


def _rows(th) -> list[list[int]]:
    """หน้าที่อยู่แถวเดียวกันบนจอ (วัดจากตำแหน่งจริง ไม่ถามโปรแกรม)."""
    out: dict = {}
    for i in range(th.count()):
        out.setdefault(th.visualItemRect(th.item(i)).top(), []).append(i)
    return [out[y] for y in sorted(out)]


def _wheel(b, th, turns: float, at=None, ctrl=True):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    at = QPointF(at or th.viewport().rect().center())
    b.qa.sendEvent(th.viewport(), QWheelEvent(at, QPointF(th.viewport().mapToGlobal(at.toPoint())), QPoint(), QPoint(0, int(120 * turns)), Qt.NoButton,
                                              Qt.ControlModifier if ctrl else Qt.NoModifier, Qt.NoScrollPhase, False))
    b.pump(30)


@check("page panel: the − and + buttons and Ctrl + mouse wheel put more or fewer pages in a row, every row is full, and the end is told in words")
def _(b):
    from PySide6.QtCore import Qt
    bad = []
    w, th = _open(b, _mixed(20), 345); say = w.state_label.text; head = w.page_head; one, z = len(th._seen()), w.viewer.zoom
    if th.cols != 1 or not (head.less.isVisible() and head.more.isVisible()):
        bad.append(f"at the start {th.cols} in a row, buttons seen {head.less.isVisible()} {head.more.isVisible()}")
    head.more.click()
    if th.cols != 1 or not say().startswith("[") or "ใหญ่สุด" not in say() and "Largest" not in say():
        bad.append(f"+ at the largest: {th.cols} in a row, told {say()!r}")
    for turn in (lambda: head.less.click(), lambda: _wheel(b, th, -1)):
        was = th.cols; turn(); b.pump(30); rows = _rows(th)
        if th.cols != was + 1 or any(len(r) != th.cols for r in rows[:-1]) or tr(f"[ภาพหน้า] แสดงแถวละ {th.cols} หน้า") != say():
            bad.append(f"smaller: {was} -> {th.cols}, rows {[len(r) for r in rows]}, told {say()!r}")
        if any(th.visualItemRect(th.item(i)).right() >= th.viewport().width() for i in range(20)):
            bad.append(f"{th.cols} in a row: a page is cut at the right edge")
    if th.cols != 3 or len(th._seen()) < 4 * one:
        bad.append(f"{th.cols} in a row shows {len(th._seen())} pages, one in a row {one}")
    small = th.cols; head.less.click()
    if th.cols != small or "เล็กสุด" not in say() and "Smallest" not in say():
        bad.append(f"− at the smallest: {th.cols} in a row, told {say()!r}")
    v = th.verticalScrollBar().value(); _wheel(b, th, -1, ctrl=False)
    if th.cols != small or th.verticalScrollBar().maximum() and th.verticalScrollBar().value() == v:
        bad.append("the wheel without Ctrl does not scroll the list")
    _wheel(b, th, 0.5); half = th.cols; _wheel(b, th, 0.5)            # แผ่นสัมผัส: ส่งมาทีละครึ่งจังหวะ
    if (half, th.cols) != (small, small - 1):
        bad.append(f"half turns of the wheel: {small} -> {half} -> {th.cols}")
    if w.viewer.zoom != z:
        bad.append(f"the page itself was zoomed {z} -> {w.viewer.zoom}")
    w.resizeDocks([w.dock_thumbs], [900], Qt.Horizontal); b.steady(lambda: (th.width(), th.iconSize().width()))
    for button, end in ((head.less, th.MOST), (head.more, 1)):      # แถบกว้างมาก: ไปได้สุดทาง และไม่บอกให้ลากแถบกว้างขึ้นอีกถ้าไม่ช่วย
        for _k in range(th.MOST + 1):
            button.click()
        if th.width() > 800 and (th.cols != end or say() != tr("[ภาพหน้าเล็กสุดแล้ว]" if end > 1 else "[ภาพหน้าใหญ่สุดแล้ว]")):
            bad.append(f"a panel of {th.width()} px: {th.cols} in a row, told {say()!r}")
    w.close_tab(0); b.pump(30)
    if head.less.isVisible():
        bad.append("the buttons are shown with no file open")
    return not bad, f"{bad or f'{one} pages seen at 1 in a row, more at each step'}"


@check("page panel: a file or a page dropped anywhere lands where the line showed, at every picture size (also in the space between two pages)")
def _(b):
    from PySide6.QtCore import QMimeData, QPoint, QUrl
    bad, n = [], 0; new = b.file(_mixed(1), "dropped.pdf"); K = 8; names = [f"P{i + 1}" for i in range(K)]
    for cols in (1, 2, 3):
        w, th = _open(b, _mixed(K), 345, cols); r = [th.visualItemRect(th.item(i)) for i in range(K)]; gap = th.spacing() // 2
        if th.cols != cols:
            bad.append(f"wanted {cols} in a row, got {th.cols}"); continue
        if cols == 1:
            spots = [(QPoint(r[0].center().x(), r[0].bottom() + gap), 1), (QPoint(1, r[1].bottom() - 3), 2), (QPoint(r[0].center().x(), 1), 0), (QPoint(r[1].center().x(), r[1].top() + 4), 1)]
        else:
            last, low = _rows(th)[0][-1], max(q.bottom() for q in r[:cols])
            spots = [(QPoint(r[0].right() + gap, r[0].center().y()), 1), (QPoint(r[1].center().x() - 4, r[1].center().y()), 1), (QPoint(r[1].center().x() + 4, r[1].center().y()), 2),
                     (QPoint(th.viewport().width() - 2, r[last].center().y()), cols), (QPoint(r[cols].left() + 2, r[cols].center().y()), cols), (QPoint(1, 1), 0),
                     (QPoint(r[0].center().x() - 4, low + gap), 0), (QPoint(r[1].center().x() + 4, low), 2)]
            sb = th.verticalScrollBar()
            if not sb.maximum():                       # ใต้แถวสุดท้าย และที่ว่างท้ายแถวที่ไม่เต็ม
                spots += [(QPoint(5, max(r[i].bottom() for i in _rows(th)[-1]) + 20), K), (QPoint(r[-1].right() + 30, r[-1].center().y()), K)]
        for pos, at in spots:
            for move in (False, True):
                n += 1; th.verticalScrollBar().setValue(0); th.clearSelection()
                if move:
                    th.item(4).setSelected(True); md = th.model().mimeData([th.indexFromItem(th.item(4))])
                    want = [x for x in names[:at] if x != "P5"] + ["P5"] + [x for x in names[at:] if x != "P5"]
                else:
                    md = QMimeData(); md.setUrls([QUrl.fromLocalFile(new)]); want = names[:at] + ["P1"] + names[at:]
                _drop(b, th.viewport(), md, pos, wait=40); got = texts(w.doc)
                if got != want:
                    bad.append(f"{cols} in a row, {'page' if move else 'file'} at {pos.x()},{pos.y()}: {got}")
                if not move and (th.selected_pages() != [at] or at not in th._seen() or w.viewer.current != at):
                    bad.append(f"{cols} in a row: the new page is {at + 1}, selected {[k + 1 for k in th.selected_pages()]}, on the screen {[k + 1 for k in th._seen()]}, looking at {th.viewing + 1}")
                if th._drop_at is not None or th._edge_timer.isActive():
                    bad.append("the line stays after the drop")
                if got != names:
                    w.undo(); b.pump(20)
        w.dirty = False
    return not bad, f"{n} drops: {'; '.join(bad[:4]) or 'all where the line was'}"


@check("page panel: with several pages in a row the line stands between the two pages, with arrows and words, inside the panel, in both themes")
def _(b):
    from PySide6.QtCore import QRect
    from .selftest_theme import SHAPE, TEXT, Shot, themed
    bad = []
    for theme in ("light", "dark"):
        with themed(b, theme):
            w, th = _open(b, _mixed(8), 345, 3); r = [th.visualItemRect(th.item(i)) for i in range(8)]; W = th.viewport().width()
            for at, end, x in ((0, False, r[0].left()), (1, False, (r[0].right() + r[1].left()) // 2), (3, True, r[2].right()), (3, False, r[3].left()), (8, True, r[7].right())):
                th._drop_kind, th._drop_at = "files", None; th.viewport().update(); b.pump(30); off = Shot(th.viewport())
                th._drop_at, th._drop_end = at, end; th.viewport().update(); b.pump(30); on = Shot(th.viewport())
                rows = [y for y in range(on.h) if on.px[y * on.n: y * on.n + on.w] != off.px[y * off.n: y * off.n + off.w]]
                if not rows:
                    bad.append(f"{theme} {at}: nothing is drawn"); continue
                y0, y1 = rows[0] / on.k, rows[-1] / on.k; home = r[at - 1] if end else r[at]
                if y0 < home.top() - 2 or y1 > max(q.bottom() for q in r if q.top() == home.top()) + 3 or y1 - y0 < home.height() * 0.8:
                    bad.append(f"{theme} {at}: the line runs {y0:.0f}-{y1:.0f}, the row is {home.top()}-{home.bottom()}")
                cols = [k for k in range(on.w) if on.px[int((y0 + 12) * on.k) * on.n + k] != off.px[int((y0 + 12) * off.k) * off.n + k]]      # ใต้ลูกศรบน: มีแต่เส้น
                if not cols or abs(sum(cols) / len(cols) / on.k - x) > 9 or len(cols) / on.k > 6:
                    bad.append(f"{theme} {at}: the line stands at {[c / on.k for c in cols[:1] + cols[-1:]]}, wanted {x}")
                mid = int((r[at - 1] if end else r[at]).top() + (y1 - y0) / 2); band = QRect(0, mid - 9, W, 18)
                if (c := on.text(band)) < TEXT or (s := on.text(QRect(max(0, x - 9), int(y0), 18, 9))) < SHAPE:
                    bad.append(f"{theme} {at}: words {c:.1f}, arrow {s if c >= TEXT else 0:.1f}")
            th._drop_at = None; w.dirty = False
    return not bad, f"{'; '.join(bad[:4]) or 'seen in both themes'}"


@check("page panel: wherever the mouse is during a drag, the line and its whole words are on the screen (also when the end of the page is below the edge)")
def _(b):
    from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl
    from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent
    from .selftest_theme import Shot
    bad, n = [], 0; f = b.file(_mixed(1), "seen.pdf"); md = QMimeData(); md.setUrls([QUrl.fromLocalFile(f)]); b.hold = md
    for cols in (1, 3):
        w, th = _open(b, _mixed(24), 345, cols); vp, sb = th.viewport(), th.verticalScrollBar(); H = vp.height(); step = th.visualItemRect(th.item(0)).height() // 3
        for k in range(5):
            sb.setValue(k * step); vp.update(); b.pump(60); y0 = sb.value(); off = Shot(vp)
            for y in (50, H // 3, H // 2, H * 3 // 4, H - 50):          # ห่างขอบพอที่รายการจะไม่เลื่อนเอง
                n += 1
                for E in (QDragEnterEvent, QDragMoveEvent):
                    b.qa.sendEvent(vp, E(QPoint(70, y), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier))
                b.pump(15); on = Shot(vp)
                rows = [q for q in range(on.h) if on.px[q * on.n: q * on.n + on.w] != off.px[q * off.n: q * off.n + off.w]]
                frame = [q / on.k for q in rows if sum(on.px[q * on.n + x] != off.px[q * off.n + x] for x in range(0, on.w, 2)) * 2 / on.k > 60]       # เส้นขอบบน-ล่างของป้ายคำ
                side = [q for q in rows if any(on.px[q * on.n + x] != off.px[q * off.n + x] for x in range(int(8 * on.k)))]; seen = len(side if cols == 1 else rows) / on.k      # ลูกศรซ้ายของเส้นนอน / ความยาวเส้นตั้ง
                if seen < (9 if cols == 1 else 26):
                    bad.append(f"{cols} in a row, scrolled {y0}, mouse at {y} of {H}: only {seen:.0f} px of the line for page {th._drop_at + 1} are seen")
                if sb.value() != y0 or not frame or not 17 <= frame[-1] - frame[0] <= 20:
                    bad.append(f"{cols} in a row, scrolled {y0}, mouse at {y} of {H}: line for page {th._drop_at + 1}, words drawn from {frame[:1]} to {frame[-1:]}")
            b.qa.sendEvent(vp, QDragLeaveEvent()); b.pump(15)
    return not bad, f"{n} places: {'; '.join(bad[:4]) or 'always seen'}"


@check("page panel: holding a drag near the top or bottom edge scrolls by itself, stops at the end and when the drag leaves")
def _(b):
    from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl
    from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent
    bad = []; f = b.file(_mixed(1), "held.pdf")
    for cols in (1, 3):
        w, th = _open(b, _mixed(60), 345, cols); sb, vp = th.verticalScrollBar(), th.viewport(); md = QMimeData(); md.setUrls([QUrl.fromLocalFile(f)]); b.hold = md
        def go(y):
            for E in (QDragEnterEvent, QDragMoveEvent):
                b.qa.sendEvent(vp, E(QPoint(60, y), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier))
        go(vp.height() // 2); b.pump(200)
        if sb.value():
            bad.append(f"{cols} in a row: scrolls while the mouse is in the middle")
        spots = [(r.center().x(), r.center().y(), r.top()) for r in (th.visualItemRect(th.item(i)) for i in range(60))]
        def at(y):                                   # หน้าที่ควรแทรกเมื่อชี้ที่ y: คิดจากตำแหน่งภาพ ไม่ใช่จากระยะที่เลื่อน (หนึ่งหน้าอาจสูงกว่าที่เลื่อนไป)
            y += sb.value(); top = max(t for _x, _y, t in spots if t <= y)
            return sum(m < y for _x, m, _t in spots) if cols == 1 else sum(t < top or t == top and x < 60 for x, _m, t in spots)
        go(vp.height() - 4); wrong = []
        def look():
            if th._drop_at != at(vp.height() - 4):
                wrong.append((sb.value(), th._drop_at, at(vp.height() - 4)))
            return sb.value() > 600
        if not b.until(look, 10) or wrong:           # เมาส์นิ่ง: เหตุการณ์ลากไม่มาอีก
            bad.append(f"{cols} in a row: held at the bottom edge, scrolled {sb.value()}, wrong line (scrolled, shown, wanted) {wrong[:3]}")
        go(4); y = sb.value()
        if not b.until(lambda: sb.value() < y - 100, 10):
            bad.append(f"{cols} in a row: held at the top edge, scrolled {sb.value() - y}")
        sb.setValue(sb.maximum() - 5); go(vp.height() - 4)
        if not b.until(lambda: not th._edge_timer.isActive(), 5) or sb.value() != sb.maximum():
            bad.append(f"{cols} in a row: does not stop at the end")
        sb.setValue(200); go(vp.height() - 4); b.qa.sendEvent(vp, QDragLeaveEvent()); y = sb.value(); b.pump(150)
        if sb.value() != y or th._drop_at is not None:
            bad.append(f"{cols} in a row: goes on after the drag left")
    return not bad, f"{'; '.join(bad) or 'both picture sizes'}"


@check("page panel: the picture size is kept for other tabs, new windows and the next start; a narrow panel shows fewer and gives it back; the page looked at stays in view")
def _(b):
    from PySide6.QtCore import Qt
    bad = []; w, th = _open(b, _mixed(40), 345); w.load(b.file(_mixed(12), "second.pdf")); other = w.thumbs; b.pump(100)
    w.viewer.goto(8); b.pump(150); other.scrollToItem(other.item(8)); w.page_head.less.click(); w.page_head.less.click(); b.pump(50)
    if (other.cols, i18n._load().get("thumb_cols")) != (3, 3) or 8 not in other._seen():
        bad.append(f"{other.cols} in a row, kept {i18n._load().get('thumb_cols')}, page 9 seen {8 in other._seen()}")
    w.tabs.setCurrentIndex(0); b.pump(250)
    if w.thumbs is not th or th.cols != 3 or any(len(r) != 3 for r in _rows(th)[:-1]):
        bad.append(f"the other tab shows {th.cols} in a row")
    top = lambda i: th.visualItemRect(th.item(i)).center().y()
    for page, turn in ((30, w.page_head.more.click), (30, w.page_head.more.click), (30, w.page_head.less.click), (30, w.page_head.less.click)):
        w.viewer.goto(page); b.until(lambda: th.viewing == page, 3); th.scrollToItem(th.item(page)); b.pump(30); turn(); b.pump(30)
        if page not in th._seen():
            bad.append(f"{th.cols} in a row: page {page + 1} went out of view, seen {th._seen()}")
    th.scrollToItem(th.item(20)); b.pump(30); y = top(20)
    for turns in (1, 1, -1, -1):                 # ล้อเมาส์: หน้าที่ชี้อยู่ใต้เมาส์คงอยู่ที่เดิม
        _wheel(b, th, turns, th.visualItemRect(th.item(20)).center())
        if abs(top(20) - y) > 3 or 20 not in th._seen():
            bad.append(f"{th.cols} in a row: the page under the mouse moved {top(20) - y} px")
    o = b.win(_mixed(9)); o.resizeDocks([o.dock_thumbs], [345], Qt.Horizontal); b.pump(400)
    if o.thumbs.cols != 3:
        bad.append(f"a new window shows {o.thumbs.cols} in a row")
    w.resizeDocks([w.dock_thumbs], [1], Qt.Horizontal); b.until(lambda: th.cols == 1, 3); narrow = (w.dock_thumbs.width(), th.cols); h = w.page_head
    if narrow != (th.minimumWidth(), 1) or not (h.less.isVisible() and h.more.isVisible()) or h.more.geometry().right() >= h.width() or h.name.width() < h.name.sizeHint().width():
        bad.append(f"narrow panel {narrow}: title {h.name.width()} of {h.name.sizeHint().width()} px, + ends at {h.more.geometry().right()} of {h.width()}")
    h.less.click()                              # แคบเกินกว่าจะเรียงสองหน้า: บอกเป็นคำ และไม่ลืมที่เลือกไว้
    if not w.state_label.text().startswith("["):
        bad.append("− in a narrow panel says nothing")
    w.resizeDocks([w.dock_thumbs], [345], Qt.Horizontal)
    if not b.until(lambda: th.cols == 3, 3):
        bad.append(f"wide again: {th.cols} in a row")
    for wrong in ("x", None, -4, 99, [2]):       # ไฟล์ตั้งค่าเสีย: โปรแกรมต้องเปิดได้
        i18n.put(thumb_cols=wrong); q = b.win(_mixed(4)); q.resizeDocks([q.dock_thumbs], [345], Qt.Horizontal); b.pump(300)
        if not 1 <= q.thumbs.cols <= 3 or q.thumbs.count() != 4:
            bad.append(f"a setting of {wrong!r} gives {q.thumbs.cols} in a row")
    i18n.put(thumb_cols=1)
    return not bad, f"{'; '.join(bad) or 'kept'}"


@check("page panel: small pictures keep a whole label, the page looked at is marked in words, the arrow keys go page by page, rotate buttons stay on their page")
def _(b):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QFontMetrics, QMouseEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QStyle, QStyleOptionViewItem
    bad = []; w, th = _open(b, _mixed(130), 200, 2)
    for i in (0, 9, 120, 5):
        if i == 5:                              # แถบกว้างขึ้น แถวละ 3 หน้า
            w.resizeDocks([w.dock_thumbs], [345], Qt.Horizontal); b.until(lambda: th.iconSize().width() > 100, 3); w.page_head.less.click(); b.pump(30)
        w.viewer.goto(i); b.until(lambda: th.viewing == i, 3); it = th.item(i)
        if str(i + 1) not in it.text() or not ("·" in it.text() or "▶" in it.text()) or sum("·" in th.item(k).text() or "▶" in th.item(k).text() for k in range(130)) != 1:
            bad.append(f"page {i + 1} is marked {it.text()!r}")
        for k in (i, i + 1):
            o = QStyleOptionViewItem(); th.initViewItemOption(o); th.itemDelegate().initStyleOption(o, th.indexFromItem(th.item(k))); o.rect = th.visualItemRect(th.item(k))
            room = th.style().subElementRect(QStyle.SE_ItemViewItemText, o, th).width()
            if QFontMetrics(o.font).horizontalAdvance(o.text) > room:
                bad.append(f"the label {o.text!r} is cut ({room} px)")
        lines = _rows(th); left = {th.visualItemRect(th.item(k)).left() - th.visualItemRect(th.item(k % th.cols)).left() for k in range(130)}
        if len(lines[0]) != (3 if i == 5 else 2) or any(len(q) != len(lines[0]) for q in lines[:-1]) or left != {0}:
            bad.append(f"page {i + 1} marked: rows of {sorted({len(q) for q in lines})}, columns out of line by {sorted(left)}")
    th.setCurrentRow(4); th.setFocus(); went = []
    for key in (Qt.Key_Right, Qt.Key_Right, Qt.Key_Left, Qt.Key_Down, Qt.Key_Up, Qt.Key_Home, Qt.Key_Left):
        QTest.keyClick(th, key); b.pump(40); went.append((th.currentRow(), w.viewer.current))
    if went != [(k, k) for k in (5, 6, 5, 8, 5, 0, 0)]:
        bad.append(f"keys went to {went}")
    if len(th.selected_pages()) != 1:
        bad.append(f"the keys left {th.selected_pages()} selected")
    b.pump(100); at = QPointF(th._icon_rect(th.item(1)).center())
    b.qa.sendEvent(th.viewport(), QMouseEvent(QEvent.MouseMove, at, th.viewport().mapToGlobal(at), Qt.NoButton, Qt.NoButton, Qt.NoModifier)); b.pump(30)
    if not th.rot_bar.isVisible() or not th.visualItemRect(th.item(1)).contains(th.rot_bar.geometry()):
        bad.append(f"rotate buttons at {th.rot_bar.geometry()}, page 2 at {th.visualItemRect(th.item(1))}")
    elif th.rot_bar.geometry().adjusted(-8, -8, 8, 8).contains(at.toPoint()):
        bad.append("the rotate buttons lie over the middle of a small picture: a click there turns the page")
    else:
        QTest.mouseClick(th.rot_bar.findChildren(b.main.QToolButton)[0], Qt.LeftButton); b.pump(60); r = [th.visualItemRect(th.item(i)) for i in range(12)]
        if [p.rotation for p in w.doc][:4] != [0, 90, 0, 0] or any(r[i].intersects(r[j]) for i in range(12) for j in range(i)) or any(len(q) != 3 for q in _rows(th)[:-1]):
            bad.append(f"after a turn: rotation {[p.rotation for p in w.doc][:4]}, rows {_rows(th)[:3]}")
    w.dirty = False
    return not bad, f"{'; '.join(bad[:4]) or 'all pages'}"
