"""เทสต์ธีม: เปิดทุกหน้าต่างในธีมสว่างและมืด แล้ววัดว่าไอคอน ตัวหนังสือ และตัวเลื่อน ตัดกับพื้นจริงหรือไม่ (docs/LESSONS.md กฎ 25)."""
from __future__ import annotations

from contextlib import contextmanager

from .selftest_gui import check

TEXT, SHAPE = 4.5, 3.0          # ความชัดขั้นต่ำตามมาตรฐาน WCAG: ตัวหนังสือ 4.5, ไอคอน/ตัวเลื่อน 3 (1 = มองไม่เห็น)


@contextmanager
def themed(b, name):
    """ใช้ธีมนี้ชั่วคราวกับหน้าต่างที่เปิดใหม่."""
    C = b.main.chrome; was = C.THEME
    C.use(name, b.qa)
    try:
        yield
    finally:
        b.close(); C.use(was, b.qa)


def lum(c: int) -> float:
    return sum(k * (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4)
               for k, v in zip((0.2126, 0.7152, 0.0722), ((c >> 16 & 255) / 255, (c >> 8 & 255) / 255, (c & 255) / 255)))


def ratio(a: int, z: int) -> float:
    x, y = lum(a), lum(z)
    return (max(x, y) + 0.05) / (min(x, y) + 0.05)


class Shot:
    """ภาพหน้าต่างที่วาดจริง: อ่านสีในกรอบได้เร็ว (นับสีจากทั้งแถว ไม่ถามทีละจุด)."""

    def __init__(self, top, pm=None):
        from PySide6.QtGui import QImage
        self.top, im = top, (pm or top.grab()).toImage()
        self.k = im.devicePixelRatio(); im = im.convertToFormat(QImage.Format_RGB32)
        self.w, self.h, self.n = im.width(), im.height(), im.bytesPerLine() // 4
        self.px = memoryview(bytes(im.constBits())).cast("I")

    def colors(self, r) -> list:
        """[(สี, จำนวนจุด)] มากไปน้อย ในกรอบ r (พิกัดของหน้าต่าง)."""
        from collections import Counter
        k, n = self.k, Counter()
        x0, x1 = max(0, round(r.left() * k)), min(self.w, round((r.right() + 1) * k))
        y0, y1 = max(0, round(r.top() * k)), min(self.h, round((r.bottom() + 1) * k))
        for y in range(y0, y1, 1 + max(0, y1 - y0) // 60):          # กรอบสูง: ดูไม่เกิน 60-120 แถว (พอสำหรับหาสีพื้นและสีเส้น)
            n.update(self.px[y * self.n + x0: y * self.n + x1])
        return [(c & 0xffffff, m) for c, m in n.most_common()]

    def spot(self, r) -> int:
        x, y = min(self.w - 1, round((r.left() + 4) * self.k)), min(self.h - 1, round((r.top() + 4) * self.k))
        return self.px[y * self.n + x] & 0xffffff

    def text(self, r) -> float | None:
        """ตัวหนังสือ/เส้นที่ชัดที่สุดในกรอบ เทียบกับพื้นของกรอบ."""
        cs = self.colors(r)
        if not cs:
            return None
        few = 1 if sum(m for _c, m in cs) < 400 else 3             # กรอบเล็กมาก (เช่น "/"): เส้นขอบนุ่มแทบไม่มีสีซ้ำกัน
        return max(ratio(c, cs[0][0]) for c, m in cs if m >= few or c == cs[0][0])

    def words(self, r) -> float | None:
        """ความชัดของตัวหนังสือ: เส้นบาง (เช่น "/" ใน Segoe UI) ขอบนุ่มจนไม่มีจุดไหนได้สีเต็ม ถ้าดูจาง ให้วาดเฉพาะตรงนั้นใหม่ 3 เท่าแล้ววัดสีจริง."""
        c = self.text(r)
        if c is None or c >= TEXT:
            return c
        from PySide6.QtCore import QPoint, QRect
        from PySide6.QtGui import QPixmap, QRegion
        pm = QPixmap(r.size() * 3); pm.setDevicePixelRatio(3); pm.fill(self.spot(r)); self.top.render(pm, QPoint(), QRegion(r))
        return max(c, Shot(self.top, pm).text(QRect(QPoint(), r.size())))

    def back(self, r) -> int | None:
        cs = self.colors(r)
        return cs[0][0] if cs else None


def icon_ratio(pm, back: int) -> float | None:
    """ไอคอน (ภาพพื้นใส) วางบนพื้นนี้แล้วเห็นชัดแค่ไหน: สีที่ชัดที่สุดซึ่งกินที่อย่างน้อย 3% ของไอคอน. None = ไม่มีไอคอน."""
    from collections import Counter
    from PySide6.QtGui import QColor, QImage, QPainter
    if pm.isNull():
        return None
    im = QImage(pm.size(), QImage.Format_RGB32); im.fill(QColor(back)); pm.setDevicePixelRatio(1)
    p = QPainter(im); p.drawPixmap(0, 0, pm); p.end()
    n = Counter(c & 0xffffff for c in memoryview(bytes(im.constBits())).cast("I")); n.pop(back, None); m = sum(n.values())
    if not m:
        return 1.0                         # มีไอคอนแต่ไม่เหลืออะไรให้เห็นบนพื้นนี้
    near = Counter()                       # สีใกล้กันนับรวม (ขอบนุ่ม)
    for c, k in n.items():
        near[c & 0xf0f0f0] += k
    return max((ratio(max(((c & 0xf0f0f0) == q, k, c) for c, k in n.items())[2], back) for q, k in near.items() if k >= 0.03 * m), default=1.0)


def looker(b, low: dict, where, count, moment: dict):
    """คืนฟังก์ชัน look(หน้าต่าง): วัดทุกอย่างที่เห็นอยู่ แล้วจดสิ่งที่ชัดไม่พอลง low.
    เจอสิ่งที่จาง = รอให้หน้าจอนิ่งแล้ววัดใหม่: ยังจาง = ผิดจริง, หายไป = ภาพระหว่างจัดหน้า (จดลง moment พร้อมสีและตำแหน่ง ไว้สืบต่อ)."""
    from PySide6.QtCore import QRect, QSize, Qt
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractSpinBox, QCheckBox, QComboBox, QGroupBox, QLabel, QLineEdit, QMenu, QPlainTextEdit,
                                   QRadioButton, QScrollBar, QSlider, QStyle, QStyleOptionButton, QStyleOptionSlider, QStyleOptionToolButton, QTabBar, QTextEdit, QToolButton, QWidget)

    found, now = {}, [None, None]

    def bad(kind, name, c, want):
        count[0] += 1
        if c is not None and c < want:
            shot, r = now; found.setdefault(f"{kind} {name}", (round(c, 1), where[0], " ".join(f"#{q:06x}x{m}" for q, m in shot.colors(r)[:3]) + f" at {r.getRect()} of {shot.w}x{shot.h}"))

    kinds = (QMenu, QScrollBar, QSlider, QAbstractButton, QLabel, QTabBar, QAbstractItemView, QComboBox, QLineEdit, QAbstractSpinBox, QPlainTextEdit, QTextEdit, QGroupBox)
    last, met = {}, set()

    def look(top):
        found.clear(); measure(top, met)
        if found:
            first = dict(found); found.clear(); last.clear(); b.pump(400); measure(top, set())
            for t, v in first.items():
                (low if t in found else moment).setdefault(t, v)

    def measure(top, seen):
        shot = Shot(top); same = (id(top), hash(shot.px.obj))
        if last.get("shot") == same:                # หน้าต่างเหมือนครั้งก่อนทุกจุด
            return
        last["shot"] = same
        for x in [top, *top.findChildren(QWidget)]:
            if not isinstance(x, kinds) or not x.isVisible() or x.window() is not top.window():
                continue
            seenr = x.visibleRegion().boundingRect()
            if seenr.isEmpty() or x.height() < 60 and seenr.height() < 0.8 * x.height():       # เลื่อนพ้นจอไปแล้วเกือบหมด
                continue
            at = x.mapTo(top, seenr.topLeft()) if x is not top else seenr.topLeft()
            r = QRect(at, seenr.size()); o = at - seenr.topLeft()          # o = มุมของ x ในหน้าต่าง
            kind = type(x).__name__; name = (x.text() if isinstance(x, (QLabel, QAbstractButton)) else "")[:40] or x.objectName() or x.toolTip()[:40]
            key = (kind, name, x.isEnabled(), x.isChecked() if isinstance(x, QAbstractButton) else 0, r.width(), r.height(), shot.spot(r))
            if key in seen and not isinstance(x, (QAbstractItemView, QMenu, QTabBar)):
                continue
            seen.add(key); now[:] = shot, r
            if isinstance(x, QMenu):
                for a in x.actions():
                    g = x.actionGeometry(a)
                    if a.isSeparator() or not a.isVisible() or g.isEmpty():
                        continue
                    if a.isEnabled():
                        bad("menu text", a.text(), shot.words(g.adjusted(26, 2, -4, -2)), TEXT)
                    if not a.icon().isNull() and a.isIconVisibleInMenu():
                        c = shot.text(QRect(g.left() + 1, g.center().y() - 8, 17, 17)) if a.isChecked() else \
                            icon_ratio(a.icon().pixmap(QSize(16, 16), 2.0, QIcon.Normal if a.isEnabled() else QIcon.Disabled), shot.back(g))       # เลือกอยู่ = วัดจากภาพจริง (มีพื้นทึบของตัวเอง)
                        bad("menu icon", a.text(), c, SHAPE if a.isEnabled() else 1.7)
            elif isinstance(x, QScrollBar):
                if x.maximum() <= x.minimum():
                    continue
                p = QStyleOptionSlider(); x.initStyleOption(p)
                h, t = (x.style().subControlRect(QStyle.CC_ScrollBar, p, c, x) for c in (QStyle.SC_ScrollBarSlider, QStyle.SC_ScrollBarGroove))
                rest = QRect(t.left(), h.bottom() + 3, t.width(), t.bottom() - h.bottom() - 6) if x.orientation() == Qt.Vertical else QRect(h.right() + 3, t.top(), t.right() - h.right() - 6, t.height())
                if rest.width() < 3 or rest.height() < 3:          # ตัวเลื่อนอยู่ล่างสุด: ดูรางด้านบนแทน
                    rest = QRect(t.left(), t.top() + 3, t.width(), h.top() - t.top() - 6) if x.orientation() == Qt.Vertical else QRect(t.left() + 3, t.top(), h.left() - t.left() - 6, t.height())
                bar = shot.back(h.adjusted(4, 4, -4, -4).translated(o)); track = shot.back(rest.translated(o))
                if bar is not None and track is not None:
                    bad("scroll bar in", x.parentWidget().parentWidget().objectName() or type(x.parentWidget().parentWidget()).__name__, ratio(bar, track), SHAPE)
            elif isinstance(x, QSlider):
                p = QStyleOptionSlider(); x.initStyleOption(p); h = x.style().subControlRect(QStyle.CC_Slider, p, QStyle.SC_SliderHandle, x)
                bad("slider", x.objectName() or kind, ratio(shot.back(h.adjusted(3, 3, -3, -3).translated(o)), shot.spot(r)), SHAPE)
            elif isinstance(x, (QCheckBox, QRadioButton)):
                p = QStyleOptionButton(); x.initStyleOption(p)
                g = x.style().subElementRect(QStyle.SE_CheckBoxIndicator if isinstance(x, QCheckBox) else QStyle.SE_RadioButtonIndicator, p, x)
                if x.isEnabled():
                    bad("box to tick", name, shot.text(g.translated(o)), SHAPE)
                    if x.text():
                        bad("text", name, shot.words(QRect(o.x() + g.right() + 4, r.top(), r.right() - o.x() - g.right() - 4, r.height())), TEXT)
            elif isinstance(x, QAbstractButton):
                ic = x.icon(); tool = isinstance(x, QToolButton); style = x.toolButtonStyle() if tool else Qt.ToolButtonTextBesideIcon
                has = not ic.isNull() and style != Qt.ToolButtonTextOnly; words = bool(x.text()) and (not tool or style != Qt.ToolButtonIconOnly or ic.isNull())
                inner = r.adjusted(3, 3, -3, -3); back = shot.back(inner)
                if has:
                    m = QIcon.Normal if x.isEnabled() else QIcon.Disabled
                    bad("icon", name, icon_ratio(ic.pixmap(x.iconSize(), 2.0, m, QIcon.On if x.isChecked() else QIcon.Off), back), SHAPE if x.isEnabled() else 1.7)
                    if words:
                        inner = inner.adjusted(0, x.iconSize().height() + 2, 0, 0) if style == Qt.ToolButtonTextUnderIcon else inner.adjusted(x.iconSize().width() + 8, 0, 0, 0)
                if words:
                    bad("text on button" if x.isEnabled() else "grey text on button", name, shot.words(inner), TEXT if x.isEnabled() else 1.7)
                if not has and not words and x.isEnabled() and kind != "QAbstractButton":
                    bad("drawn button", name, shot.text(r), SHAPE)
                if tool and x.popupMode() == QToolButton.MenuButtonPopup and x.isEnabled():
                    p = QStyleOptionToolButton(); x.initStyleOption(p); g = x.style().subControlRect(QStyle.CC_ToolButton, p, QStyle.SC_ToolButtonMenu, x).adjusted(3, 3, -2, -3).translated(o)
                    bad("little arrow of", name, shot.words(g), SHAPE)
            elif isinstance(x, QLabel):
                if x.objectName().startswith("qt_msgbox") and not x.text():
                    continue                               # ไอคอนมาตรฐานของ Qt ในกล่องถาม (ข้อความข้างๆ บอกครบอยู่แล้ว)
                if x.text() and x.isEnabled():
                    bad("text", name, shot.words(r), TEXT)
                elif not x.pixmap().isNull() and x.pixmap().width() <= 64 * x.pixmap().devicePixelRatio() and x.pixmap().hasAlphaChannel():
                    bad("icon in", x.parentWidget().objectName() or kind, icon_ratio(x.pixmap(), shot.back(r)), SHAPE)
            elif isinstance(x, QTabBar):
                for i in range(x.count()):
                    if x.isTabVisible(i) and (g := x.tabRect(i) & x.rect()).width() > 20:
                        bad("tab", x.tabText(i), shot.words(g.adjusted(4, 4, -4, -4).translated(o)), TEXT)
            elif isinstance(x, QAbstractItemView):
                m = x.model()
                for i in range(min(m.rowCount(), 60) if m else 0):
                    ix = m.index(i, 0, x.rootIndex()); g = x.visualRect(ix) & x.viewport().rect(); t = str(ix.data() or "")
                    if t and g.width() > 20 and g.height() > 8 and x.objectName() != "thumbs":
                        bad("row", t[:40], shot.words(g.translated(x.viewport().mapTo(top, g.topLeft()) - g.topLeft())), TEXT)
            elif isinstance(x, (QComboBox, QLineEdit)):
                t = x.currentText() if isinstance(x, QComboBox) else x.text() or x.placeholderText()
                if t and x.isEnabled():
                    bad("field", t[:40], shot.words(r.adjusted(5, 4, -26 if isinstance(x, QComboBox) else -5, -4)), TEXT)
                if isinstance(x, QComboBox) and x.isEnabled() and r.width() > 40:
                    bad("little arrow of", x.currentText()[:40], shot.words(QRect(r.right() - 18, r.top() + 5, 14, r.height() - 10)), SHAPE)
            elif isinstance(x, QAbstractSpinBox):
                if x.isEnabled() and x.buttonSymbols() == QAbstractSpinBox.UpDownArrows:
                    stuck = hasattr(x, "minimum") and x.minimum() == x.maximum()      # ปรับไม่ได้ทั้งสองทาง: ลูกศรจางเหมือนปุ่มที่กดไม่ได้
                    bad("little arrow of", x.text(), shot.words(QRect(r.right() - 17, r.top() + 3, 13, r.height() - 6)), 1.7 if stuck else SHAPE)
            elif isinstance(x, (QPlainTextEdit, QTextEdit)):
                if (x.toPlainText() or x.placeholderText()) and x.isEnabled():
                    bad("typing box", x.objectName() or type(x).__name__, shot.words(r.adjusted(4, 4, -20, -4)), TEXT)
            elif isinstance(x, QGroupBox) and x.title():
                bad("group title", x.title(), shot.words(QRect(r.left() + 4, r.top(), r.width() - 8, 18)), TEXT)
    return look


@check("where a page will be put: the line, its arrows and its words are seen in both themes, and the words are not cut in a narrow page panel")
def _(b):
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QFont, QFontMetrics
    from .selftest_gui import pages_doc
    bad = []
    for theme in ("light", "dark"):
        with themed(b, theme):
            w = b.win(pages_doc(3)); th = w.thumbs; w.resizeDocks([w.dock_thumbs], [90], Qt.Horizontal); b.steady(lambda: th.width())
            for kind, at in (("files", 1), ("files", 3), ("move", 2)):
                th.item(0).setSelected(True); th._drop_kind, th._drop_at = kind, None; th.viewport().update(); b.pump(30); off = Shot(th.viewport())
                th._drop_at = at; th.viewport().update(); b.pump(30); on = Shot(th.viewport())
                rows = [y for y in range(on.h) if on.px[y * on.n: y * on.n + on.w] != off.px[y * off.n: y * off.n + off.w]]
                if not rows:
                    bad.append(f"{theme} {kind} {at}: nothing is drawn"); continue
                band = QRect(0, int(rows[0] / on.k), th.viewport().width(), max(1, int((rows[-1] - rows[0]) / on.k))); left = QRect(0, band.top(), 9, band.height())
                if (c := on.text(band)) < TEXT or (d := on.text(left)) < SHAPE:
                    bad.append(f"{theme} {kind} {at}: words {c:.1f}, arrow {d if c >= TEXT else 0:.1f}")
                f = QFont(th.font()); f.setBold(True); fm = QFontMetrics(f)
                if fm.horizontalAdvance(words := th._drop_text(fm, th.viewport().width() - 34)) > th.viewport().width() - 26:
                    bad.append(f"{theme} {kind} {at}: {words!r} is cut")
            th._drop_at = None
    return not bad, "; ".join(bad) or "ok"


def _look_everywhere(b, theme):
    from .selftest_save import tour
    low, moment, n, where = {}, {}, [0], [""]; words = lambda d: "; ".join(f"{t} {c} ({w}) [{at}]" for t, (c, w, at) in list(d.items())[:40])
    with themed(b, theme):
        _done, k = tour(b, looker(b, low, where, n, moment), where=where)
    return not low and n[0] > 300, f"{n[0]} things in {k} windows and menus" + (f"; too faint: {words(low)}" if low else "") + (f"; only until the window settled: {words(moment)}" if moment else "")


@check("dark theme, every command, tool, menu, panel and window: icons, words, boxes to tick, little arrows and scroll bars stand out from what is behind them")
def _(b):
    return _look_everywhere(b, "dark")


@check("light theme, every command, tool, menu, panel and window: icons, words, boxes to tick, little arrows and scroll bars stand out from what is behind them")
def _(b):
    return _look_everywhere(b, "light")
