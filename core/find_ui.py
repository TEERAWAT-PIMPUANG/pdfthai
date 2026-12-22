"""แผงขวา 'ค้นหา': ผลจากทุกไฟล์ที่เปิดอยู่ + แทนที่ในไฟล์ที่ดูอยู่.

ทำงานทีละชิ้นเล็กๆ ในเธรดหลัก (MuPDF ใช้ข้ามเธรดไม่ได้) หน้าจอไม่ค้าง. สถานะทุกอย่างเป็นข้อความในวงเล็บ [ ]."""
from __future__ import annotations

import time

import pymupdf
from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QPushButton, QSizePolicy, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QVBoxLayout, QWidget)

from . import find as F
from .i18n import tr

LIMIT = 300            # แสดง/แทนที่ต่อไฟล์ต่อครั้งไม่เกินนี้


class FileHits:
    """ผลค้นของ 1 ไฟล์."""

    def __init__(self, win, st):
        self.win, self.st = win, st
        self.hits: list[F.Hit] = []
        self.unread: list[int] = []        # หน้าที่เป็นภาพ ยังไม่ได้ OCR
        self.pics: list[int] = []          # หน้าผสมที่มีรูปใหญ่ยังไม่ได้อ่าน (ดูเฉพาะเมื่อไม่พบ)
        self.pages = 0
        self.read = self.done = self.located = self.late = False
        self.rev = None

    @property
    def name(self) -> str:
        return self.st.path.name if self.st.path else tr("ไม่มีชื่อ")

    def status(self) -> str:
        full = [h for h in self.hits if h.kind != F.PART]; part = len(self.hits) - len(full)
        if full:
            return f"[พบ {len(full)} แห่ง + บางส่วน {part}]" if part else f"[พบ {len(full)} แห่ง]"
        if part:
            return f"[พบแค่บางส่วน {part} แห่ง]"
        if not self.done:
            return "[กำลังค้น]"
        if self.unread:
            return "[ค้นไม่ได้ ต้องทำ OCR ก่อน]" if len(self.unread) >= self.pages else "[ไม่พบ แต่บางหน้ายังไม่ได้ OCR]"
        return "[ไม่พบ แต่มีรูปที่ยังไม่ได้อ่าน]" if self.pics else "[ไม่พบ]"


def pages_text(ps: list[int]) -> str:
    out, k = [], 0
    ps = sorted(set(ps))
    while k < len(ps):
        j = k
        while j + 1 < len(ps) and ps[j + 1] == ps[j] + 1:
            j += 1
        out.append(f"{ps[k] + 1}" if j == k else f"{ps[k] + 1}-{ps[j] + 1}"); k = j + 1
    return ", ".join(out)


class Rows(QStyledItemDelegate):
    """Qt ตัดท้ายข้อความ '…' เมื่อบรรทัดไทยสูงกว่าที่เผื่อไว้พอดี: เผื่อความสูงอีกนิด + ช่องที่ไม่ติ๊กมีกรอบชัดในธีมมืด."""

    def sizeHint(self, opt, ix):
        return super().sizeHint(opt, ix) + QSize(0, 6)

    def paint(self, p, opt, ix):
        super().paint(p, opt, ix)
        if ix.data(Qt.CheckStateRole) is not None:
            o = QStyleOptionViewItem(opt); self.initStyleOption(o, ix)
            r = QRectF(opt.widget.style().subElementRect(QStyle.SE_ItemViewItemCheckIndicator, o, opt.widget)).adjusted(0.5, 0.5, -0.5, -0.5)
            p.save(); p.setRenderHint(QPainter.Antialiasing); p.setPen(QPen(o.palette.text().color(), 1.2)); p.drawRoundedRect(r, 2, 2); p.restore()


class FindPanel(QWidget):
    def __init__(self, win, windows):
        """win = หน้าต่างหลัก, windows() = ทุกหน้าต่างที่เปิดอยู่."""
        super().__init__()
        self.win, self.windows = win, windows
        self.query, self.case, self.word = "", False, False
        self.files: list[FileHits] = []
        self.off: dict = {}                 # {key: ติ๊กไหม} ที่ผู้ใช้เปลี่ยนเอง
        self.skipped: dict = {}             # {(หน้า, x, y): เหตุผล} จากการแทนที่ครั้งล่าสุด
        self.replaced = False               # เพิ่งแทนที่ไป: รายการที่เหลือไม่ติ๊กให้เอง (กันกดซ้ำโดยไม่ตั้งใจ)
        self.result = ""                    # สรุปผลการแทนที่ครั้งล่าสุด (ค้างไว้จนกว่าจะค้นคำใหม่)
        self.gen = self.job = None
        self.sig = None
        self.setMinimumWidth(290)            # แผงคุณสมบัติพับอยู่ก็ยังอ่านรายการได้
        v = QVBoxLayout(self); v.setContentsMargins(6, 6, 6, 6); v.setSpacing(5)
        h = QHBoxLayout(); h.setSpacing(4); v.addLayout(h)
        self.edit = QLineEdit(); self.edit.setPlaceholderText(tr("ค้นหาในทุกไฟล์ที่เปิด")); self.edit.setClearButtonEnabled(True)
        self.edit.returnPressed.connect(self._enter)
        self.go = QPushButton(tr("ค้นหา")); self.go.clicked.connect(self._enter)
        h.addWidget(self.edit, 1); h.addWidget(self.go)
        h = QHBoxLayout(); h.setSpacing(8); v.addLayout(h)
        self.ck_case = QCheckBox(tr("ตรงตัวพิมพ์เล็ก-ใหญ่")); self.ck_word = QCheckBox(tr("ทั้งคำ"))
        for c in (self.ck_case, self.ck_word):
            c.toggled.connect(lambda _on: self.query and self._enter()); h.addWidget(c)
        h.addStretch(1)
        self.info = QLabel(""); self.info.setWordWrap(True); self.info.setStyleSheet("font-weight:bold;")
        self.info.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred); v.addWidget(self.info)
        self.list = QListWidget(); self.list.setWordWrap(True); self.list.setTextElideMode(Qt.ElideNone); self.list.setSpacing(1)
        self.list.setResizeMode(QListWidget.Adjust)      # แผงกว้างขึ้น/แคบลง: จัดบรรทัดใหม่ ไม่ตัดท้ายข้อความ
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); self.list.setMinimumHeight(70)
        self.list.setItemDelegate(Rows(self.list))
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.itemClicked.connect(self._clicked); self.list.itemChanged.connect(self._ticked)
        v.addWidget(self.list, 1)
        self.rep = QFrame(); g = QGridLayout(self.rep); g.setContentsMargins(0, 0, 0, 0); g.setSpacing(4); v.addWidget(self.rep)
        self.new = QLineEdit(); self.new.setPlaceholderText(tr("แทนที่ด้วย")); self.new.setClearButtonEnabled(True)
        self.new.textChanged.connect(lambda: self._show())
        self.all_btn = QPushButton(tr("ไม่ติ๊กเลย")); self.all_btn.clicked.connect(self._tick_all)
        self.do_btn = QPushButton(); self.do_btn.setObjectName("okBtn"); self.do_btn.clicked.connect(self.run_replace)
        g.addWidget(self.new, 0, 0, 1, 2); g.addWidget(self.all_btn, 1, 0); g.addWidget(self.do_btn, 1, 1); g.setColumnStretch(1, 1)
        self.rep_btn = QPushButton(tr("แทนที่คำนี้…")); self.rep_btn.clicked.connect(lambda: self.set_replace(True)); v.addWidget(self.rep_btn)
        self.rep.hide()
        self.timer = QTimer(self); self.timer.setInterval(0); self.timer.timeout.connect(self._step)
        self.late = QTimer(self); self.late.setSingleShot(True); self.late.setInterval(350); self.late.timeout.connect(self._again)
        self._show()

    # ------------------------------------------------------------ ค้นหา
    @property
    def replacing(self) -> bool:
        return not self.rep.isHidden()

    @property
    def busy(self) -> bool:
        return self.job is not None

    def _enter(self):
        self.win.search.setText(self.edit.text()); self.win.do_search()

    def set_replace(self, on: bool):
        self.rep.setVisible(on); self.rep_btn.setVisible(not on)
        if on:
            self._queue(); (self.new if self.edit.text().strip() else self.edit).setFocus()
        self._show()

    def file(self, st) -> FileHits | None:
        return next((f for f in self.files if f.st is st), None)

    def _page(self, st, i: int) -> F.Index:
        """ข้อความของหน้า (จำไว้จนกว่าไฟล์จะถูกแก้)."""
        key = (id(st.doc), st.rev)
        if getattr(st, "find_key", None) != key:
            st.find_key, st.find_pages = key, {}
        if i not in st.find_pages:
            st.find_pages[i] = F.read_page(st.doc[i])
        return st.find_pages[i]

    def _search_file(self, f: FileHits):
        """ค้น 1 ไฟล์ทีละหน้า (generator)."""
        st, f.rev, f.pages = f.st, (id(f.st.doc), f.st.rev), f.st.doc.page_count
        hits, unread = [], []
        for i in range(f.pages):
            ix = self._page(st, i)
            hits += F.find(ix, i, self.query, self.case, self.word)
            if ix.unread:
                unread.append(i)
            yield
        f.hits, f.unread, f.pics, f.read = hits, unread, [], True
        if not f.hits and not f.unread:
            from .ocr import image_ocr_targets
            for i in range(f.pages):
                pr = st.doc[i].rect
                if st.doc.get_page_images(i) and any((o.rect & pr).get_area() > 0.08 * pr.get_area() for o in image_ocr_targets(st.doc[i])):
                    f.pics.append(i)
                yield
        f.done = True

    def search(self, q: str, others: bool = True, fresh: bool = True, now: bool = True) -> FileHits | None:
        """ค้นไฟล์ที่ดูอยู่ทันที แล้วค้นไฟล์อื่นต่อทีละนิด. คืนผลของไฟล์ที่ดูอยู่."""
        opts = (q, self.ck_case.isChecked(), self.ck_word.isChecked())
        if fresh and opts != (self.query, self.case, self.word):
            self.off, self.skipped, self.replaced, self.result = {}, {}, False, ""
        self.query, self.case, self.word = opts
        if self.edit.text().strip() != q:
            self.edit.setText(q)
        self.files = [FileHits(w, st) for w in sorted(self.windows(), key=lambda w: w is not self.win) for st in w._states()
                      if st.doc is not None and (others or st is self.win.cur)]
        self.files.sort(key=lambda f: f.st is not self.win.cur)          # ไฟล์ที่ดูอยู่ขึ้นก่อน (ช่องติ๊กแทนที่อยู่ที่นี่)
        self.sig = self._sig()
        mine = self.file(self.win.cur)
        if mine is not None and now:
            end = time.monotonic() + 0.3
            for _ in self._search_file(mine):
                if mine.read and time.monotonic() > end:      # เหลือแค่ดูว่ามีรูปที่ยังไม่ได้อ่านไหม: ทำต่อเบื้องหลัง
                    mine.late = True
                    break
        self._queue(); self._show()
        return mine

    def _sig(self):
        return tuple((id(st), id(st.doc), st.rev) for w in self.windows() for st in w._states() if st.doc is not None)

    def _queue(self):
        """งานที่เหลือ: ค้นไฟล์อื่น แล้วดูว่าแต่ละจุดในไฟล์นี้แทนที่ได้ไหม (เฉพาะตอนเปิดส่วนแทนที่)."""
        def work():
            for f in self.files:
                if not f.done:
                    yield from self._search_file(f)
                    if f.st is self.win.cur:
                        self._remark(f)
                        if f.late:
                            f.late = False; self.win.state_label.setText(f"{f.status()} '{self.query}'")
                    yield True
            f = self.file(self.win.cur)
            if f is not None and self.replacing and not f.located:
                yield from self._locate(f)
                yield True
        self.gen = work(); self.timer.start()

    def _locate(self, f: FileHits, only=None):
        by: dict = {}
        for h in f.hits[:LIMIT]:
            by.setdefault(h.page, []).append(h)
        every: dict = {}
        for h in f.hits:
            every.setdefault(h.page, []).append(h)
        for i in by:
            if only is None or i in only:
                F.locate(f.st.doc[i], every[i], self.query, self.case, self.word)
                yield
        f.located = True

    def _step(self):
        end = time.monotonic() + 0.025
        try:
            while time.monotonic() < end:
                if next(self.gen) is True:
                    self._show()
        except StopIteration:
            self.timer.stop(); self.gen = None; self._show()
        except Exception as e:                # ไฟล์ถูกแก้/ปิดระหว่างค้น: เริ่มใหม่อีกครั้งเมื่อนิ่ง
            self.timer.stop(); self.gen = None
            if self._sig() == self.sig:
                self.info.setText(tr("[ผิดพลาด] ค้นหาไม่สำเร็จ") + f": {e}")
            else:
                self.late.start()

    def sync(self):
        """เรียกทุกครั้งที่หน้าต่างอัปเดต: มีไฟล์เปิด/ปิด/ถูกแก้ -> ค้นคำเดิมใหม่เงียบๆ; สลับแท็บ -> จัดรายการใหม่."""
        if self.busy or not self.query or not self.isVisible():
            return
        if self._sig() != self.sig:
            self.timer.stop(); self.gen = None; self.late.start()
        elif self.gen is None and getattr(self, "shown_for", None) is not self.win.cur:
            self._queue(); self._show()

    def _again(self):
        if self.busy or not self.query or self._sig() == self.sig and self.gen is None and all(f.done for f in self.files):
            return
        old = {id(f.st): f for f in self.files}
        self.search(self.query, fresh=False, now=False)
        for f in self.files:                       # ระหว่างค้นใหม่ยังเห็นรายการเดิม ไม่กะพริบหาย
            if id(f.st) in old:
                f.hits = old[id(f.st)].hits
        self._show()

    def _remark(self, f: FileHits):
        """กรอบบนหน้ายังเป็นของการค้นนี้: ย้ายตามข้อความใหม่ (หน้าไม่เลื่อน)."""
        v = f.st.viewer
        if v.find_hits is not None and v.hits is v.find_hits and v.hits:
            self.win.mark_hits(f, None)

    def showEvent(self, e):
        super().showEvent(e)
        if self.query and len(self.files) < len(self._sig()):      # ค้นไว้ตอนแผงปิดอยู่ = มีแค่ไฟล์ที่ดู: ค้นไฟล์อื่นต่อ
            self.sig = None; QTimer.singleShot(0, self._again)
        self.sync()

    # ------------------------------------------------------------ แสดงผล
    def _place(self, h: F.Hit) -> tuple:
        return h.page, round(h.rects[0].x0), round(h.rects[0].y0)

    def _can(self, f: FileHits, h: F.Hit) -> bool:
        return f.located and h.target is not None

    def _tag(self, f: FileHits, h: F.Hit) -> str:
        """ป้ายหน้ารายการ (ข้อความล้วน)."""
        why = self.skipped.get(self._place(h)) if self.replacing and f.st is self.win.cur else None
        if self.replacing and f.st is self.win.cur and f.located and (why or not h.target):
            return f"[แทนที่ไม่ได้: {why or h.why}] "
        if self.replacing and f.st is self.win.cur and self._same(f, h):
            return "[เป็นคำใหม่อยู่แล้ว] "
        if h.kind == F.PART:
            return "[เป็นส่วนของคำอื่น] "
        return "[เขียนต่างกัน] " if h.kind == F.FORM else ""

    def _same(self, f, h) -> bool:
        new = self.new.text()
        return bool(new.strip()) and F.already(self._page(f.st, h.page), h, new, self.query, self.case)

    def ticked(self, f: FileHits, h: F.Hit) -> bool:
        if not self._can(f, h):
            return False
        if h.key in self.off:
            return self.off[h.key]
        return not self.replaced and h.kind == "" and not self._same(f, h)

    def _show(self):
        self.shown_for = cur = self.win.cur if hasattr(self.win, "tabs") else None
        keep = self.list.verticalScrollBar().value(); row = self.list.currentRow()
        self.list.blockSignals(True); self.list.clear()
        found, n = 0, 0
        for f in self.files:
            now = f.st is cur
            found += any(h.kind != F.PART for h in f.hits)
            head = QListWidgetItem(tr(f.status()) + f" {f.name}" + (f"  ← {tr('ไฟล์ที่ดูอยู่')}" if now else ""))
            ft = head.font(); ft.setBold(True); head.setFont(ft); head.setData(Qt.UserRole, (f, None)); self.list.addItem(head)
            for h in f.hits[:LIMIT]:
                x = QListWidgetItem(tr(f"หน้า {h.page + 1}") + ": " + tr(self._tag(f, h).strip()) + (" " if self._tag(f, h) else "") + f"{h.before}«{h.text}»{h.after}")
                x.setData(Qt.UserRole, (f, h))
                if self.replacing and now:
                    x.setFlags(x.flags() | Qt.ItemIsUserCheckable if self._can(f, h) else x.flags() & ~Qt.ItemIsUserCheckable)
                    if self._can(f, h):
                        on = self.ticked(f, h); n += on; x.setCheckState(Qt.Checked if on else Qt.Unchecked)
                self.list.addItem(x)
            more = [tr(f"แสดง {LIMIT} จาก {len(f.hits)} แห่ง")] if len(f.hits) > LIMIT else []
            ps = f.unread or f.pics
            if f.done and ps:
                more.append(tr(f"หน้า {pages_text(ps)} มีภาพที่ยังไม่ได้อ่าน — กด OCR ภาษาไทย (Ctrl+R) แล้วจะค้นให้ใหม่"))
            for t in more:
                x = QListWidgetItem(t); x.setData(Qt.UserRole, (f, None)); self.list.addItem(x)
        self.list.setCurrentRow(min(row, self.list.count() - 1)); self.list.verticalScrollBar().setValue(keep)
        self.list.blockSignals(False)
        if not self.query:
            self.info.setText(tr("พิมพ์คำหรือตัวเลข แล้วกด Enter"))
        elif not all(f.done for f in self.files):
            self.info.setText(tr(f"[กำลังค้น] {sum(f.done for f in self.files)}/{len(self.files)} ไฟล์"))
        elif self.result:
            self.info.setText(self.result)
        else:
            self.info.setText(tr(f"[เสร็จ] พบใน {found} จาก {len(self.files)} ไฟล์"))
        self._buttons(n)

    def _buttons(self, n: int):
        f = self.file(self.win.cur) if self.files else None
        checking = f is not None and f.hits and not f.located
        self.do_btn.setText(tr("กำลังตรวจ…") if checking else tr(f"แทนที่ {n} แห่ง") if self.new.text() else tr(f"ลบ {n} แห่ง"))
        self.do_btn.setEnabled(bool(n) and not checking and not self.busy)
        self.all_btn.setText(tr("ไม่ติ๊กเลย") if n else tr("ติ๊กทั้งหมด"))
        self.all_btn.setEnabled(bool(f and f.located and any(h.target for h in f.hits)))

    def _ticks(self, f):
        return [h for h in f.hits[:LIMIT] if self.ticked(f, h)] if f else []

    def _ticked(self, it):
        f, h = it.data(Qt.UserRole)
        if h is not None and it.flags() & Qt.ItemIsUserCheckable:
            self.off[h.key] = it.checkState() == Qt.Checked
            self._buttons(len(self._ticks(f)))

    def _tick_all(self):
        f = self.file(self.win.cur)
        on = not self._ticks(f)
        for h in f.hits[:LIMIT]:
            if h.target:
                self.off[h.key] = on
        self._show()

    def _clicked(self, it):
        f, h = it.data(Qt.UserRole)
        if f.st not in f.win._states():
            return self.late.start()
        if h is None and f.hits and f.st is not self.win.cur:
            h = f.hits[0]
        f.win.show_hit(f, h)

    # ------------------------------------------------------------ แทนที่
    def run_replace(self):
        w = self.win; st = w.cur
        if self.busy or st is None:
            return
        w.viewer.finish_inline()
        f = self.file(st)
        if f is None or f.rev != (id(st.doc), st.rev) or not f.located:
            self.late.start()
            return self.info.setText(tr("[ไฟล์เพิ่งเปลี่ยน] กำลังค้นใหม่ — ตรวจรายการแล้วกดอีกครั้ง"))
        if getattr(w, "_auto_ocr_worker", None) is not None or w.busy_active():
            return self.info.setText(tr("[รอก่อน] กำลังอ่าน OCR อยู่ — เสร็จแล้วกดอีกครั้ง"))
        sel, new = self._ticks(f), self.new.text()
        if not sel:
            return
        self.timer.stop(); self.gen = None
        state = {"begun": False, "stop": False}

        def begin():
            state["begun"] = True
            w.busy.cancel_btn.setEnabled(False)          # เริ่มเขียนลงไฟล์แล้ว: ให้จบ (เลิกทำทีหลังได้ด้วย Ctrl+Z)
            w._snapshot(st)

        def work():
            yield from ((0.0) for _ in self._locate(f, {h.page for h in sel}))       # เลขวัตถุเปลี่ยนได้หลังบันทึก: หาใหม่ทุกครั้ง
            return (yield from F.replace_steps(st.doc, sel, self.query, new, begin, self.case, self.word))
        gen = work()
        t = QTimer(self); t.setInterval(0)

        def finish():
            t.stop(); t.deleteLater(); w._busy_stop(); self.job = None

        def step():
            if state["stop"] and not state["begun"]:
                finish(); gen.close(); self._show()
                return self.info.setText(tr("[ยกเลิกแล้ว] ไฟล์ไม่ถูกแก้"))
            try:
                w.busy.set_progress(100 * next(gen))
            except StopIteration as e:
                finish(); self._done(st, f, e.value, new)
            except Exception as e:
                finish()
                if state["begun"]:                       # เขียนไปแล้วบางส่วน: คืนไฟล์ก่อนแทนที่ทั้งหมด
                    st.doc = pymupdf.open("pdf", st.history.pop()["data"]); w._reload(st)
                w.log("[ผิดพลาด]", f"แทนที่ไม่สำเร็จ: {e}")
                self.search(self.query, fresh=False)
                self.info.setText(tr("[แทนที่ไม่สำเร็จ] ไฟล์กลับเป็นเหมือนเดิม") + f": {e}")
        t.timeout.connect(step); self.job = t
        w._busy_start(tr("กำลังแทนที่"), tr(f"{len(sel)} แห่ง ใน {f.name}"), modal=True, cancel=lambda: state.update(stop=True))
        self._buttons(len(sel)); t.start()

    def _done(self, st, f, out: F.Outcome, new: str):
        w = self.win
        self.off, self.replaced = {}, True
        self.skipped = {self._place(h): why for h, why in out.skipped}
        if out.done:
            for h in out.done:
                if h.target[0] == "para":
                    st.viewer.clear_review(h.page, h.target[1].bbox)
            ps = sorted(out.pages)
            what = f"แทนที่ '{self.query}' → '{new}' {len(out.done)} แห่ง หน้า {pages_text(ps)}" if new else f"ลบคำ '{self.query}' {len(out.done)} แห่ง หน้า {pages_text(ps)}"
            w._changed(what, rebuild=False, pages=ps, st=st)
        now = self.search(self.query, fresh=False)
        if now is not None:
            w.mark_hits(now, None)
        parts = [f"[แทนที่แล้ว {len(out.done)} แห่ง]" if out.done else "[ไม่ได้แทนที่]"]
        if out.skipped:
            parts.append(f"[ข้าม {len(out.skipped)} แห่ง] เหตุผลอยู่ในรายการ")
        if out.shrunk < 0.999:
            parts.append(f"[ย่อตัวอักษร] บางแห่งเหลือ {out.shrunk:.0%} ให้พอดีที่")
        if out.font:
            parts.append("[ฟอนต์แทน] เครื่องนี้ไม่มีฟอนต์เดิม ตรวจหน้าตาด้วย")
        if out.done:
            parts.append("Ctrl+Z = เลิกทำทั้งหมด")
        self.result = " • ".join(tr(x) for x in parts)
        self.info.setText(self.result)
        w.state_label.setText(self.result)
        if out.font:
            w.log("[เตือน]", f"ฟอนต์ถูกแทนที่: ใช้ {out.font}")
        for h, why in out.skipped:
            w.log("[เตือน]", f"ข้าม หน้า {h.page + 1} '{h.text}': {why}")
