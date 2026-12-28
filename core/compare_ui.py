"""หน้าต่าง 'เปรียบเทียบไฟล์': ไฟล์เดิม | ไฟล์ใหม่ วางคู่ เลื่อนพร้อมกัน + รายการจุดต่างทางขวา.

ทุกจุดมีหมายเลขและป้ายข้อความ (แก้/เพิ่ม/ลบ/...) — ไม่ใช้สีอย่างเดียว. ทำบนสำเนาเสมอ ไม่แตะไฟล์ที่เปิดอยู่."""
from __future__ import annotations

import hashlib
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pymupdf
from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QFontMetricsF, QImage, QKeySequence, QPainter, QPen, QPixmap, QPolygonF, QShortcut
from PySide6.QtWidgets import (QAbstractScrollArea, QApplication, QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPushButton, QSplitter, QVBoxLayout, QWidget)

from . import chrome
from . import compare as C, onscreen, safefile
from .dialogs import ask_pdf_name, pick_file
from .i18n import keep, tr
from .upright import upright
from .ocr import OcrJob, _group_lines, lines_clear_of_text, read_words, add_ocr_layer, ocr_workers, page_needs_ocr, page_scan_png

GAP, HEAD = 14, 22
STYLE = {   # ชนิด: (ชื่อสีใน chrome.PAPER, ลายเส้น) — ใช้คู่กับป้ายข้อความเสมอ
    "edit": ("changed", Qt.SolidLine), "add": ("changed", Qt.SolidLine), "del": ("gone", Qt.DashLine),
    "move": ("gone", Qt.DashDotLine), "gfx": ("drawn", Qt.DotLine),
    "pageadd": ("changed", Qt.SolidLine), "pagedel": ("gone", Qt.DashLine), "pagemove": ("gone", Qt.DashDotLine)}


class Pane(QAbstractScrollArea):
    """แสดงหน้า PDF ต่อกันลงมา (อ่านอย่างเดียว) + กรอบจุดต่าง."""
    scrolled = Signal(int, int)       # เลื่อนไปเท่าไร (dx, dy)
    zoomed = Signal(float)
    clicked = Signal(object)          # จุดต่างที่คลิก
    dropped = Signal(str)

    def __init__(self, side: int):
        super().__init__()
        self.side, self.doc, self.rows, self.result, self.sel, self.zoom = side, None, [], None, None, 1.0
        self.shown: list = []
        self.numbers: dict = {}
        self.laid, self.laid_for = {}, ()       # ตำแหน่งป้ายต่อหน้า + ค่าที่ใช้ตอนคำนวณ
        self.cache: OrderedDict = OrderedDict()
        self.hot: list = []           # [(QRectF บนจอ, Change)]
        self.quiet = False
        self.setAcceptDrops(True); self.viewport().setAcceptDrops(True)
        self.setFrameShape(QAbstractScrollArea.NoFrame)
        self._xy = (0, 0)
        for sb in (self.verticalScrollBar(), self.horizontalScrollBar()):
            sb.valueChanged.connect(self._moved)
        self.other: Pane | None = None

    # ---- ข้อมูล
    def set_doc(self, doc):
        self.doc, self.result, self.shown, self.sel = doc, None, [], None
        self.cache.clear(); self.laid, self.laid_for = {}, ()
        self.sizes = [doc[i].rect for i in range(doc.page_count)] if doc else []

    def set_rows(self, rows):
        self.rows = rows; self.relayout()

    def _size(self, side_pane, pno):
        return side_pane.sizes[pno] if pno is not None and side_pane.doc else None

    def relayout(self):
        """แต่ละแถว = หน้าที่คู่กัน สูงเท่ากันทั้งสองฝั่ง จึงเลื่อนพร้อมกันได้ตรง."""
        self.tops, y = [], GAP
        for row in self.rows:
            hs = [r.height for r in (self._size(self if self.side == s else self.other, row[s]) for s in (0, 1)) if r]
            self.tops.append(y); y += HEAD + (max(hs) if hs else 200) * self.zoom + GAP
        wide = max((r.width for r in self.sizes), default=400) * self.zoom + 2 * GAP if self.doc else 0
        vp = self.viewport().size()
        self.verticalScrollBar().setRange(0, max(0, int(y - vp.height()))); self.verticalScrollBar().setPageStep(vp.height())
        self.verticalScrollBar().setSingleStep(40)
        self.horizontalScrollBar().setRange(0, max(0, int(wide - vp.width()))); self.horizontalScrollBar().setPageStep(vp.width())
        self.viewport().update()

    def fit_zoom(self) -> float | None:
        w = max((r.width for r in self.sizes), default=0) if self.doc else 0
        return max(0.2, (self.viewport().width() - 2 * GAP) / w) if w else None

    def _x0(self, w):
        return max(GAP, (self.viewport().width() - w) / 2) - self.horizontalScrollBar().value()

    def page_rect(self, k) -> QRectF | None:
        """กรอบหน้าในแถว k บนจอ."""
        pno = self.rows[k][self.side]
        if pno is None or not self.doc:
            return None
        r = self.sizes[pno]
        return QRectF(self._x0(r.width * self.zoom), self.tops[k] + HEAD - self.verticalScrollBar().value(), r.width * self.zoom, r.height * self.zoom)

    def row_of(self, pno) -> int | None:
        return next((k for k, row in enumerate(self.rows) if row[self.side] == pno), None)

    def spot(self, c) -> tuple | None:
        """(หน้า, Rect) ของจุดต่างฝั่งนี้ หรือจุดที่ควรอยู่."""
        own = c.b if self.side else c.a
        if own:
            return own[0]
        at = c.at_b if self.side else c.at_a
        return (at[0], pymupdf.Rect(at[1].x, at[1].y - 10, at[1].x + 1, at[1].y)) if at else None

    def reveal(self, c):
        s = self.spot(c)
        k = self.row_of(s[0]) if s else None
        if k is None:                 # ไม่มีหน้านี้ในไฟล์นี้: เลื่อนไปแถวเดียวกับอีกฝั่ง
            o = self.other.spot(c); k = self.other.row_of(o[0]) if o else None
            if k is None:
                return
            y = self.tops[k]; x = 0
        else:
            whole = c.kind.startswith("page")
            y = self.tops[k] if whole else self.tops[k] + HEAD + s[1].y0 * self.zoom - self.viewport().height() * 0.38
            x = s[1].x0 * self.zoom - self.viewport().width() * 0.4
        self.quiet = True
        self.verticalScrollBar().setValue(int(y)); self.horizontalScrollBar().setValue(int(x))
        self.quiet = False; self._xy = (self.horizontalScrollBar().value(), self.verticalScrollBar().value())
        self.viewport().update()

    # ---- วาด
    def _pix(self, pno) -> QPixmap:
        dpr = max(1.0, self.devicePixelRatioF()); key = (pno, round(self.zoom, 4), dpr)
        if key not in self.cache:
            k = self.zoom * dpr
            p = self.doc[pno].get_pixmap(matrix=pymupdf.Matrix(k, k), alpha=False)
            pm = QPixmap.fromImage(QImage(p.samples, p.width, p.height, p.stride, QImage.Format_RGB888).copy()); pm.setDevicePixelRatio(dpr)
            self.cache[key] = pm
            while len(self.cache) > 8:
                self.cache.popitem(last=False)
        self.cache.move_to_end(key)
        return self.cache[key]

    def paintEvent(self, e):
        p = QPainter(self.viewport()); C2 = chrome.color; vp = self.viewport().rect()
        p.fillRect(vp, C2("stage")); self.hot = []
        if not self.doc:
            p.setPen(C2("ink"))
            p.drawText(vp.adjusted(20, 20, -20, -20), Qt.AlignCenter | Qt.TextWordWrap,
                       tr("ไฟล์ใหม่: เลือกด้านบน หรือลากไฟล์ PDF มาวางที่นี่") if self.side else tr("ไฟล์เดิม: เลือกด้านบน หรือลากไฟล์ PDF มาวางที่นี่"))
            return
        off = self.verticalScrollBar().value()
        for k, row in enumerate(self.rows):
            y = self.tops[k] - off; end = (self.tops[k + 1] if k + 1 < len(self.tops) else 1e9) - off
            if end < 0 or y > vp.height():
                continue
            pno = row[self.side]; p.setPen(C2("ink"))
            tag = next((c for c in self.shown if c.kind.startswith("page") and pno is not None and any(q == pno for q, _ in (c.b if self.side else c.a))), None)
            head = tr("ไม่มีหน้านี้ในไฟล์นี้") if pno is None else tr(f"หน้า {pno + 1}") + (f"   [{tr(tag.label)}]" if tag else "")
            p.drawText(QRectF(8, y, vp.width() - 16, HEAD), Qt.AlignCenter, head)
            r = self.page_rect(k)
            if r is None:
                p.setPen(QPen(C2("sub"), 1, Qt.DashLine)); p.drawRect(QRectF(GAP, y + HEAD, vp.width() - 2 * GAP, max(40, min(end, vp.height()) - y - HEAD - GAP)))
                continue
            p.drawPixmap(r.topLeft(), self._pix(pno))
            p.setPen(QPen(C2("line"), 1)); p.drawRect(r)
            self._marks(p, pno, r)
        p.end()

    def _layout(self, pno, r) -> list:
        """[(จุดต่าง, กรอบ, ปลายลูกศร|None, ข้อความป้าย, กรอบป้าย)] นับจากมุมหน้า. จำไว้จนกว่าจะซูม เลือก หรือกรองใหม่: เลื่อนจอไม่ต้องหาที่ว่างซ้ำ."""
        f = QFont(self.font()); f.setPixelSize(11); f.setBold(True)
        now = (self.shown, self.numbers, self.result, self.sel, self.zoom, f.key(), tr("ไม่มีตรงนี้"))
        if len(self.laid_for) != len(now) or any(a is not b and (k < 4 or a != b) for k, (a, b) in enumerate(zip(self.laid_for, now))):
            self.laid, self.laid_for = {}, now
        if pno in self.laid:
            return self.laid[pno]
        fm = QFontMetricsF(f); z = self.zoom; used, out, todo = [], [], []
        words = (self.result.ink_b if self.side else self.result.ink_a) if self.result else []
        ink = [(q.x0 * z, q.y0 * z, q.x1 * z, q.y1 * z) for q in (words[pno] if pno < len(words) else [])]
        page = (0, 0, r.width(), r.height()); marks = []      # กรอบและลูกศรของทุกจุดในหน้านี้: ป้ายที่ต้องขยับเลี่ยงไม่ไปบัง
        for c in self.shown:
            own, at = (c.b, c.at_b) if self.side else (c.a, c.at_a)
            mine = [q for n, q in own if n == pno]
            tip = None if mine or not at or at[0] != pno else QPointF(at[1].x * z, at[1].y * z)      # ฝั่งนี้ไม่มี: ลูกศรชี้จุดที่ควรอยู่
            if not mine and tip is None:
                continue
            todo.append((c, [QRectF(q.x0 * z, q.y0 * z, q.width * z, q.height * z).adjusted(-2, -2, 2, 2) for q in mine], tip))
            if tip:
                marks.append((tip.x() - 5, tip.y(), tip.x() + 5, tip.y() + 8))
            elif not c.kind.startswith("page"):
                marks += [(q.x0 * z, q.y0 * z, q.x1 * z, q.y1 * z) for q in mine]
        for c, boxes, tip in todo:
            n = self.numbers.get(id(c), 0); whole = bool(boxes) and c.kind.startswith("page")
            if boxes:
                x, y = boxes[0].x(), boxes[0].y() + (18 if whole else 0); text = f"{n} {tr(c.label)}"
                box = (boxes[0].left(), boxes[0].top(), boxes[0].right(), boxes[0].bottom())
            else:
                x, y = tip.x(), tip.y() + 24; text = f"{n} {tr('ไม่มีตรงนี้')}" if c is self.sel else str(n); box = (x - 5, y - 26, x + 5, y - 16)
            b = QRectF(x - 1, max(y - 16, 1), fm.horizontalAdvance(text) + 8, 15)
            if not whole:                         # หาที่ว่างข้างกรอบ: ป้ายต้องไม่บังตัวหนังสือ (ไม่พอ = เหลือแต่หมายเลข)
                for t in (text, str(n)):
                    at = C.tag_spot(box, fm.horizontalAdvance(t) + 8, 15, ink, used, page)
                    if at:
                        text = t; b = QRectF(*at, fm.horizontalAdvance(t) + 8, 15); break
                else:                             # ไม่มีที่ว่าง: เหลือเลข วางเรียงข้างป้ายอื่น ไม่ทับกัน
                    text = str(n); b.setWidth(fm.horizontalAdvance(text) + 8)
                    b.moveTo(*C.tag_beside((b.x(), b.y()), b.width(), 15, ink, marks, used, page))
            used.append((b.left(), b.top(), b.right(), b.bottom())); out.append((c, boxes, tip, text, b))
        self.laid[pno] = out
        return out

    def _marks(self, p, pno, r):
        laid = self._layout(pno, r); o = r.topLeft()
        p.save()                      # สีพื้นของป้ายห้ามค้างไปถึงกรอบของหน้าถัดไป (เคยเทสีทับทั้งหน้า)
        p.setRenderHint(QPainter.Antialiasing); p.translate(o)
        for c, boxes, tip, _text, _b in laid:
            col, dash = STYLE[c.kind]; col = chrome.paper(col); on = c is self.sel
            for b in boxes:
                if on and not c.kind.startswith("page"):
                    p.fillRect(b, chrome.paper("now"))
                p.setPen(QPen(col, 3 if on else 1.6, dash)); p.setBrush(Qt.NoBrush); p.drawRect(b)
                self.hot.append((b.translated(o), c))
            if tip:
                p.setPen(Qt.NoPen); p.setBrush(col); p.drawPolygon(QPolygonF([tip, tip + QPointF(-5, 8), tip + QPointF(5, 8)]))
        f = QFont(self.font()); f.setPixelSize(11); f.setBold(True); p.setFont(f)
        for c, boxes, _tip, text, b in laid:      # ป้ายวาดหลังสุด: เส้นกรอบของจุดอื่นไม่พาดทับเลข
            col = chrome.paper(STYLE[c.kind][0])
            p.setPen(Qt.NoPen if boxes else QPen(col, 1)); p.setBrush(col if boxes else chrome.paper("sheet")); p.drawRoundedRect(b, 3, 3)
            p.setPen(chrome.paper("sheet") if boxes else QPen(col, 1)); p.drawText(b, Qt.AlignCenter, text)
            self.hot.append((b.translated(o), c))
        p.restore()

    # ---- เมาส์
    def _moved(self):
        x, y = self.horizontalScrollBar().value(), self.verticalScrollBar().value()
        dx, dy = x - self._xy[0], y - self._xy[1]; self._xy = (x, y)
        self.viewport().update()
        if not self.quiet and (dx or dy):
            self.scrolled.emit(dx, dy)

    def shift(self, dx, dy):
        self.quiet = True
        self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() + dx); self.verticalScrollBar().setValue(self.verticalScrollBar().value() + dy)
        self.quiet = False

    def scrollContentsBy(self, dx, dy):
        self.viewport().update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.rows:
            self.relayout()

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            self.zoomed.emit(1.15 if e.angleDelta().y() > 0 else 1 / 1.15); e.accept(); return
        super().wheelEvent(e)

    def mousePressEvent(self, e):
        pos = e.position()
        hits = sorted(((b.width() * b.height(), n) for n, (b, _c) in enumerate(self.hot) if b.contains(pos)))
        if hits:
            self.clicked.emit(self.hot[hits[0][1]][1])

    def dragEnterEvent(self, e):
        if any(u.toLocalFile().lower().endswith(".pdf") for u in e.mimeData().urls()):
            e.acceptProposedAction()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, e):
        f = next((u.toLocalFile() for u in e.mimeData().urls() if u.toLocalFile().lower().endswith(".pdf")), None)
        if f:
            keep(f); e.acceptProposedAction(); QTimer.singleShot(0, lambda: self.dropped.emit(f))


class CompareWindow(QMainWindow):
    """sources() -> [(ชื่อ, แท็บ)] ของไฟล์ที่เปิดอยู่; แท็บมี .doc .path .viewer.finish_inline()."""
    closed = Signal(object)

    def __init__(self, sources, tessdata=None, exe=None, icon=None):
        super().__init__()
        self.sources, self.tessdata, self.exe = sources, tessdata, exe
        self.docs, self.names, self.result, self.gen, self.pool, self.job = [None, None], ["", ""], None, None, None, None
        self.busy_now = False
        onscreen.guard(self)
        self.setWindowTitle(tr("เปรียบเทียบไฟล์"))
        if icon is not None:
            self.setWindowIcon(icon)
        body = QWidget(); self.setCentralWidget(body); v = QVBoxLayout(body); v.setContentsMargins(10, 8, 10, 8); v.setSpacing(6)
        top = QHBoxLayout(); v.addLayout(top); self.combos = []
        for s, name in enumerate(("ไฟล์เดิม", "ไฟล์ใหม่")):
            if s:
                self.swap_btn = QPushButton(tr("⇄ สลับ")); self.swap_btn.setToolTip(tr("สลับไฟล์เดิมกับไฟล์ใหม่")); self.swap_btn.clicked.connect(self.swap); top.addWidget(self.swap_btn)
            lab = QLabel(tr(name)); lab.setObjectName("inspTitle"); top.addWidget(lab)
            cb = QComboBox(); cb.setMinimumWidth(120); cb.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon); cb.setMinimumContentsLength(12)
            cb.activated.connect(lambda i, s=s: self._picked(s, i)); top.addWidget(cb, 1); self.combos.append(cb)
        self.go_btn = QPushButton(tr("เปรียบเทียบ")); self.go_btn.setObjectName("okBtn"); self.go_btn.clicked.connect(self.start); top.addWidget(self.go_btn)
        for t, tip, fn in (("−", "ย่อ", lambda: self.set_zoom(self.panes[0].zoom / 1.2)), ("+", "ขยาย", lambda: self.set_zoom(self.panes[0].zoom * 1.2)), (tr("พอดี"), "กว้างพอดี", self.fit)):
            b = QPushButton(tr(t)); b.setToolTip(tr(tip)); b.clicked.connect(lambda _=False, f=fn: f()); top.addWidget(b)
        self.split = QSplitter(Qt.Horizontal); v.addWidget(self.split, 1)
        self.panes = [Pane(0), Pane(1)]
        for s, p in enumerate(self.panes):
            p.other, p.numbers = self.panes[1 - s], {}
            p.scrolled.connect(self.panes[1 - s].shift); p.clicked.connect(self.select); p.zoomed.connect(lambda k: self.set_zoom(self.panes[0].zoom * k))
            p.dropped.connect(lambda f, s=s: self.set_file(s, f)); self.split.addWidget(p)
        side = QWidget(); g = QVBoxLayout(side); g.setContentsMargins(6, 0, 0, 0); g.setSpacing(6)
        self.summary = QLabel(tr("เลือก 2 ไฟล์ แล้วกด 'เปรียบเทียบ'")); self.summary.setObjectName("inspTitle"); self.summary.setWordWrap(True); g.addWidget(self.summary)
        self.note = QLabel(""); self.note.setObjectName("sub"); self.note.setWordWrap(True); self.note.hide(); g.addWidget(self.note)
        self.filters, self.fgrid = {}, QGridLayout(); self.fgrid.setHorizontalSpacing(8); self.fgrid.setVerticalSpacing(2); g.addLayout(self.fgrid)
        for k, name in C.KINDS.items():
            c = QCheckBox(tr(name)); c.setChecked(True); c.hide(); c.toggled.connect(self._fill); self.filters[k] = c
        self.no_ocr = QCheckBox(tr("ซ่อนคำที่ OCR อาจอ่านตก")); self.no_ocr.hide(); self.no_ocr.toggled.connect(self._fill); g.addWidget(self.no_ocr)
        self.list = QListWidget(); self.list.setWordWrap(True); self.list.setTextElideMode(Qt.ElideNone); self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setSpacing(2); self.list.currentRowChanged.connect(self._row); self.list.itemClicked.connect(lambda _i: self._row(self.list.currentRow())); g.addWidget(self.list, 1)
        self.list.viewport().installEventFilter(self)
        nav = QHBoxLayout(); g.addLayout(nav)
        self.prev_btn = QPushButton(tr("◀ ก่อนหน้า")); self.next_btn = QPushButton(tr("ถัดไป ▶"))
        self.prev_btn.setToolTip(tr("จุดก่อนหน้า") + "  (Shift+F8)"); self.next_btn.setToolTip(tr("จุดถัดไป") + "  (F8)")
        self.prev_btn.clicked.connect(lambda: self.step(-1)); self.next_btn.clicked.connect(lambda: self.step(1)); nav.addWidget(self.prev_btn); nav.addWidget(self.next_btn)
        self.copy_btn = QPushButton(tr("คัดลอกรายการ")); self.copy_btn.clicked.connect(self.copy_list); g.addWidget(self.copy_btn)
        self.report_btn = QPushButton(tr("บันทึกรายงาน PDF…")); self.report_btn.clicked.connect(self.save_report); g.addWidget(self.report_btn)
        self.state = QLabel(""); self.state.setWordWrap(True); self.state.setObjectName("sub"); g.addWidget(self.state)
        side.setMinimumWidth(250); self.split.addWidget(side); self.split.setSizes([500, 500, 310]); self.split.setChildrenCollapsible(False)
        for i, x in enumerate((1, 1, 0)):
            self.split.setStretchFactor(i, x)
        self.busy = chrome.BusyOverlay(self)
        for key, fn in (("F8", lambda: self.step(1)), ("Shift+F8", lambda: self.step(-1)), ("Ctrl+=", lambda: self.set_zoom(self.panes[0].zoom * 1.2)),
                        ("Ctrl+-", lambda: self.set_zoom(self.panes[0].zoom / 1.2)), ("Ctrl+0", self.fit), ("Ctrl+W", self.close)):
            QShortcut(QKeySequence(key), self, fn)
        self.timer = QTimer(self); self.timer.timeout.connect(self._tick)
        self.picks: list = [None, None]           # ("tab", แท็บ, ชื่อ) | ("file", ที่อยู่, ชื่อ)
        self.auto_fit = True
        self.refresh_sources(); self._buttons()

    # ---------------------------------------------------------------- เลือกไฟล์
    def refresh_sources(self):
        self.items = [("tab", st, name) for name, st in self.sources()]
        for s, cb in enumerate(self.combos):
            pick = self.picks[s]
            opts = list(self.items)
            if pick and not any(self._same(o, pick) for o in opts):
                opts.append(pick)
            cb.blockSignals(True); cb.clear()
            for o in opts:
                cb.addItem(o[2], o)
            cb.addItem(tr("เลือกไฟล์จากเครื่อง…"), "browse")
            k = next((i for i, o in enumerate(opts) if pick and self._same(o, pick)), -1)
            cb.setPlaceholderText(tr("— เลือกไฟล์ —")); cb.setCurrentIndex(k); cb.setToolTip(pick[2] if pick else "")
            cb.blockSignals(False)
        self._buttons()

    @staticmethod
    def _same(a, b) -> bool:
        return a[0] == b[0] and (a[1] is b[1] if a[0] == "tab" else a[1] == b[1])

    def set_tab(self, s, st, name):
        self.picks[s] = ("tab", st, name); self.refresh_sources()

    def set_file(self, s, path):
        self.picks[s] = ("file", str(path), Path(path).name); self.refresh_sources()
        self._stale()

    def _picked(self, s, i):
        o = self.combos[s].itemData(i)
        if o == "browse":
            f = pick_file(self, "เลือกไฟล์ PDF")
            if f:
                self.set_file(s, f)
            else:
                self.refresh_sources()
        elif o:
            self.picks[s] = tuple(o); self.refresh_sources(); self._stale()

    def swap(self):
        self.picks.reverse(); self.refresh_sources()
        self.start() if self.result is not None else self._stale()

    def _stale(self):
        """เลือกไฟล์ครบแล้ว = เทียบให้เลย."""
        if all(self.picks):
            self.start()

    def _buttons(self):
        have = bool(self.result and self.visible_changes())
        self.go_btn.setEnabled(all(self.picks) and not self.busy_now); self.swap_btn.setEnabled(any(self.picks) and not self.busy_now)
        for cb in self.combos:
            cb.setEnabled(not self.busy_now)
        for b in (self.prev_btn, self.next_btn, self.copy_btn):
            b.setEnabled(have)
        self.report_btn.setEnabled(self.result is not None)

    # ---------------------------------------------------------------- ทำงาน
    def _load(self, s) -> pymupdf.Document | None:
        """สำเนาของไฟล์ที่เลือก (แท็บ = รวมสิ่งที่แก้แต่ยังไม่บันทึก)."""
        kind, src, name = self.picks[s]
        if kind == "tab":
            if src.doc is None:
                raise ValueError(tr("แท็บนี้ถูกปิดไปแล้ว"))
            src.viewer.finish_inline()
            return pymupdf.open("pdf", src.doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_NONE))
        from .repair import open_pdf, unlock
        from .textfix import fix_document
        from .dialogs import ask_password, lost_note
        res = open_pdf(src); doc = res.doc
        if doc is not None and doc.needs_pass:
            if ask_password(self, doc, name) is None:
                return None
            doc = unlock(res)
        if doc is None or not doc.page_count:
            raise ValueError(tr(res.why or "เปิดไฟล์ไม่ได้"))
        if res.lost or res.unsure:
            QMessageBox.warning(self, tr("เปรียบเทียบไฟล์"), tr(f"{name}\n\n" + lost_note(res)))
        doc = pymupdf.open("pdf", doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_NONE))
        try:
            if any(fix_document(doc)):
                doc = pymupdf.open("pdf", doc.tobytes())
        except Exception:
            pass
        return doc

    def start(self):
        if self.busy_now or not all(self.picks):
            return
        self._clear()                 # เริ่มใหม่/เปิดไม่ได้: ผลของไฟล์คู่ก่อนต้องไม่ค้างบนจอ
        if self._same(*self.picks):
            self.summary.setText(tr("[เลือกไฟล์ซ้ำ] ไฟล์เดิมกับไฟล์ใหม่เป็นไฟล์เดียวกัน")); return
        docs = []
        for s in (0, 1):
            try:
                d = self._load(s)
            except Exception as e:
                QMessageBox.warning(self, tr("เปรียบเทียบไฟล์"), tr(f"{self.picks[s][2]}\n{e}")); return
            if d is None:
                return
            docs.append(d)
        self.docs, self.names = docs, [p[2] for p in self.picks]
        n = max(d.page_count for d in docs)
        rows = [tuple(i if i < d.page_count else None for d in docs) for i in range(n)]
        for p, d in zip(self.panes, docs):
            p.set_doc(d)
        for p in self.panes:
            p.set_rows(rows)
        self.fit()
        self.summary.setText(tr("กำลังเปรียบเทียบ…"))
        self.busy_now = True; self._buttons()
        self.busy.start(tr("กำลังเปรียบเทียบ…"), "", cancel=self.cancel)
        self.gen = self._work(docs); self.timer.start(0)

    def _clear(self):
        self.result, self.docs = None, [None, None]
        for p in self.panes:
            p.set_doc(None); p.numbers = {}; p.set_rows([])
        self.list.clear(); self.note.hide(); self.no_ocr.hide(); self.state.setText("")
        for f in self.filters.values():
            f.hide()
        self.summary.setText(tr("เลือก 2 ไฟล์ แล้วกด 'เปรียบเทียบ'")); self._buttons()

    def cancel(self):
        self._stop(); self.summary.setText(tr("[ยกเลิกแล้ว] ยังไม่มีผลเปรียบเทียบ")); self._buttons()

    def _stop(self):
        self.timer.stop(); self.gen = None
        if self.job is not None:
            self.job.stop(); self.job = None
        if self.pool is not None:
            self.pool.shutdown(wait=True, cancel_futures=True); self.pool = None
        self.busy.stop(); self.busy_now = False

    def _tick(self):
        if self.gen is None:
            return
        try:
            f, text = next(self.gen)
        except StopIteration as e:
            self._stop(); self._done(e.value); return
        except Exception as e:
            self._stop(); self._buttons()
            self.summary.setText(tr(tr("[ผิดพลาด] เปรียบเทียบไม่สำเร็จ") + f": {e}")); return
        self.timer.setInterval(40 if text == "" else 0)        # รอ OCR: ไม่กินซีพียู
        if text:
            self.busy.set_progress(100 * f, tr(text))

    def _work(self, docs):
        """OCR หน้าที่เป็นภาพ (วาดในเธรดนี้ อ่านในเธรดย่อย) แล้วเทียบ."""
        need, sets, unread = [], (set(), set()), (set(), set())
        for s, d in enumerate(docs):
            for i in range(d.page_count):
                if page_needs_ocr(d[i]):
                    need.append((s, i))
        share = 0.7 if need else 0.0
        if need and not (self.tessdata and self.exe):
            for s, i in need:
                unread[s].add(i)
            need, share = [], 0.0
        if need:
            workers, threads = ocr_workers(len(need))
            self.job = job = OcrJob(); self.pool = pool = ThreadPoolExecutor(workers)

            def read(png):
                job.begin()
                return _group_lines(read_words(png, self.exe, self.tessdata, threads=threads if workers > 1 else 0), 30.0)
            wait, seen = deque(), {}
            for n, (s, i) in enumerate(need):
                yield share * n / len(need), f"อ่าน OCR ไฟล์{'ใหม่' if s else 'เดิม'} หน้า {i + 1} ({n + 1}/{len(need)})"
                page = docs[s][i]
                if page.rotation:
                    upright(page, check=False); page = docs[s][i]
                png = page_scan_png(page); key = hashlib.md5(png).hexdigest()
                if key not in seen:            # ภาพเดียวกันทั้งสองไฟล์ อ่านครั้งเดียว
                    seen[key] = pool.submit(read, png)
                wait.append((s, i, seen[key]))
                while len([1 for w in wait if not w[2].done()]) > workers:
                    yield share * n / len(need), ""
            while wait:
                s, i, fut = wait.popleft()
                while not fut.done():
                    yield share, ""
                try:
                    lines = fut.result()
                except Exception:
                    lines = []
                page = docs[s][i]; new = lines_clear_of_text(page, lines) if lines else []
                if new:
                    add_ocr_layer(page, new); sets[s].add(i)
                elif lines or page.get_text("text").strip():
                    pass                       # ภาพไม่มีอะไรเพิ่มจากข้อความที่หน้ามีอยู่แล้ว
                elif docs[s][i].get_images() or docs[s][i].get_drawings():
                    unread[s].add(i)
        g = C.compare_steps(*docs, ocr_a=sets[0], ocr_b=sets[1], unread_a=unread[0], unread_b=unread[1])
        while True:
            try:
                f, t = next(g)
            except StopIteration as e:
                return e.value
            yield share + (1 - share) * f, t

    # ---------------------------------------------------------------- ผล
    def _done(self, r: C.Result):
        self.result = r
        nums = {id(c): n for n, c in enumerate(r.changes, 1)}
        cnt = r.counts()
        for p in self.panes:
            p.numbers, p.result = nums, r; p.set_rows(r.pages)
        while self.fgrid.count():
            self.fgrid.takeAt(0)
        for n, k in enumerate(k for k in C.KINDS if cnt[k]):
            self.fgrid.addWidget(self.filters[k], n // 2, n % 2)
        for k, f in self.filters.items():
            f.blockSignals(True); f.setChecked(True); f.setText(f"{tr(C.KINDS[k])} ({cnt[k]})"); f.setVisible(bool(cnt[k])); f.blockSignals(False)
        ocr = sum(bool(C.doubt(r, c)) for c in r.changes)      # เฉพาะ "หาไม่เจอในภาพ": ตัวเลขที่ต่างกันจริงต้องไม่ถูกซ่อน
        self.no_ocr.blockSignals(True); self.no_ocr.setChecked(False); self.no_ocr.setText(tr(f"ซ่อนคำที่ OCR อาจอ่านตก ({ocr})")); self.no_ocr.setVisible(bool(ocr)); self.no_ocr.blockSignals(False)
        ns = C.notes(r); self.note.setText("\n".join(tr(n) for n in ns)); self.note.setVisible(bool(ns))
        if r.changes:
            pass                      # _fill เขียนจำนวน
        elif not r.words and not r.ocr_a and not r.ocr_b and (r.unread_a or r.unread_b):
            self.summary.setText(tr("[เทียบข้อความไม่ได้] ทั้งสองไฟล์ไม่มีข้อความ เทียบได้เฉพาะภาพ และไม่พบจุดต่าง"))
        else:
            self.summary.setText(tr(f"[ไม่พบจุดต่าง] ข้อความตรงกัน {r.words} คำ"))
        self._fill(); self.fit()
        self.list.setFocus() if r.changes else None

    def visible_changes(self) -> list:
        return [c for c in self.result.changes if self.filters[c.kind].isChecked() and not (self.no_ocr.isChecked() and C.doubt(self.result, c))] if self.result else []

    def _line(self, c) -> str:
        body = tr(C.describe(c)) if c.kind in ("gfx", "pagemove") else C.describe(c)
        ctx = f"\n{tr('ต่อจาก')}: …{c.context}" if c.context and c.kind in ("edit", "add", "del") else ""
        d = C.doubt(self.result, c)
        return f"{self.panes[0].numbers[id(c)]}. [{tr(c.label)}]{' [OCR]' if c.ocr else ''} {tr(C.where(c))}\n{body}{ctx}" + (f"\n({tr(d)})" if d else "")

    def _fill(self):
        cs, keep = self.visible_changes(), self.panes[0].sel
        if self.result and self.result.changes:
            n = len(self.result.changes); self.summary.setText(tr(f"ต่างกัน {n} จุด") + (" — " + tr(f"ซ่อนอยู่ {n - len(cs)}") if len(cs) < n else ""))
        for p in self.panes:
            p.shown = cs
        self.list.blockSignals(True); self.list.clear()
        for c in cs:
            it = QListWidgetItem(self._line(c)); it.setData(Qt.UserRole, self.panes[0].numbers[id(c)] - 1); self.list.addItem(it)
        self.list.blockSignals(False); self._heights()
        if cs:
            self.select(keep if any(c is keep for c in cs) else cs[0])
        else:
            for p in self.panes:
                p.sel = None; p.viewport().update()
        self._buttons()

    def _heights(self):
        """ความสูงแต่ละรายการพอดีข้อความ (QListWidget คิดเองแล้วตัดเป็น '…')."""
        w = self.list.viewport().width() - 18; fm = self.list.fontMetrics()
        for i in range(self.list.count()):
            it = self.list.item(i); h = fm.boundingRect(0, 0, max(60, w), 100000, Qt.TextWordWrap, it.text()).height() + 14
            if it.sizeHint().height() != h:
                it.setSizeHint(QSize(60, h))

    def eventFilter(self, obj, e):
        if obj is self.list.viewport() and e.type() == QEvent.Resize:
            QTimer.singleShot(0, self._heights)
        return super().eventFilter(obj, e)

    def select(self, c):
        k = next((i for i, x in enumerate(self.visible_changes()) if x is c), -1)
        if k >= 0:
            self.list.blockSignals(True); self.list.setCurrentRow(k); self.list.blockSignals(False); self._row(k)

    def _row(self, k):
        cs = self.visible_changes()
        if 0 <= k < len(cs):
            for p in self.panes:
                p.sel = cs[k]
            for p in self.panes:
                p.reveal(cs[k])
            self.list.scrollToItem(self.list.item(k))

    def step(self, d):
        n = self.list.count()
        if not n:
            return
        k = self.list.currentRow() + d
        if not 0 <= k < n:          # สุดรายการ: บอก แล้ววนกลับ
            self.state.setText(tr("[ครบแล้ว] วนกลับไปจุดแรก") if d > 0 else tr("[จุดแรกแล้ว] วนไปจุดสุดท้าย")); k %= n
        else:
            self.state.setText("")
        self.list.setCurrentRow(k)

    # ---------------------------------------------------------------- ซูม
    def fit(self):
        self.auto_fit = True
        z = [x for x in (p.fit_zoom() for p in self.panes) if x]
        if z:
            self._zoom(min(z))

    def set_zoom(self, z):
        self.auto_fit = False; self._zoom(max(0.2, min(6.0, z)))

    def _zoom(self, z):
        old, sel = self.panes[0].zoom, self.panes[0].sel
        seen = sel is not None and any(c is sel and p.viewport().rect().intersects(b.toRect()) for p in self.panes for b, c in p.hot)
        mid = [((sb.value() + size / 2) * z / old - size / 2 for sb, size in ((p.horizontalScrollBar(), p.viewport().width()), (p.verticalScrollBar(), p.viewport().height()))) for p in self.panes]
        for p in self.panes:
            p.quiet = True; p.zoom = z
        for p, (x, y) in zip(self.panes, mid):       # กลางจอเดิมยังอยู่กลางจอ
            p.relayout(); p.horizontalScrollBar().setValue(int(x)); p.verticalScrollBar().setValue(int(y)); p.quiet = False
            p._xy = (p.horizontalScrollBar().value(), p.verticalScrollBar().value())
        if seen:                                     # กำลังดูจุดนี้อยู่: ซูมแล้วต้องไม่หลุดจอ
            for p in self.panes:
                p.reveal(sel)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.auto_fit and hasattr(self, "panes"):
            QTimer.singleShot(0, lambda: self.auto_fit and self.fit())

    # ---------------------------------------------------------------- ส่งออก
    def list_text(self) -> str:
        head = f"{tr('ไฟล์เดิม')}: {self.names[0]}\n{tr('ไฟล์ใหม่')}: {self.names[1]}\n{self.summary.text()}\n"
        return head + "".join(tr(n) + "\n" for n in C.notes(self.result)) + "\n" + "\n".join(self._line(c) for c in self.visible_changes())

    def copy_list(self):
        QApplication.clipboard().setText(self.list_text())
        self.state.setText(tr(f"[คัดลอกแล้ว] {self.list.count()} จุด — วางในอีเมลหรือแชทได้เลย"))

    def save_report(self):
        base = Path(self.picks[1][1]).parent if self.picks[1][0] == "file" else getattr(self.picks[1][1], "path", None) and Path(self.picks[1][1].path).parent
        name = f"compare_{Path(self.names[1]).stem}.pdf"
        f = ask_pdf_name(self, tr("บันทึกรายงาน PDF"), str(Path(base) / name) if base else name)
        if not f:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            safefile.put(f, C.report(*self.docs, *self.names, self.result, self.visible_changes(), tr).tobytes(garbage=4, deflate=True))
            self.state.setText(tr(f"[บันทึกแล้ว] {Path(f).name}"))
        except Exception as e:
            self.state.setText(tr("[บันทึกไม่สำเร็จ]") + " " + tr(safefile.why(e)))
        finally:
            QApplication.restoreOverrideCursor()

    def closeEvent(self, e):
        self._stop(); e.accept(); self.closed.emit(self)
        self.deleteLater()               # ปิด = คืนแรมของไฟล์คู่นั้น (ไม่ใช่แค่ซ่อน)
