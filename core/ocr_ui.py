"""แผงขวา 'การอ่านข้อความ (OCR)': หน้านี้อ่านเป็นภาษาอะไร เลือกภาษา แล้วอ่านซ้ำ.

อัตโนมัติอยู่แล้ว (ไทย + อังกฤษ และเติมจีนเองเมื่อเจอ) แผงนี้มีไว้ตอนที่ผลไม่ถูก. ภาษาที่เลือกใช้กับหน้านี้หรือไฟล์นี้เท่านั้น:
เลือกเกาหลีไว้กับไฟล์เดียวแล้วไฟล์ไทยทุกไฟล์หลังจากนั้นอ่านเพี้ยน = แย่กว่าเลือกใหม่."""
from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QRadioButton, QVBoxLayout

from . import ocrlang
from .chrome import WrapLabel
from .i18n import tr


@dataclass
class Read:
    """หน้านี้อ่านไปแล้วอย่างไร."""
    langs: list                              # ภาษาที่ใช้อ่าน
    auto: bool = True                        # โปรแกรมเลือกให้
    found: dict = field(default_factory=dict)       # ภาษาที่อ่านแยก -> จำนวนจุดที่เจอ
    check: int = 0                           # จุดที่มีป้าย [ตรวจ]


def note(language: str, lines: list[dict]) -> Read:
    base, more, auto = ocrlang.plan(language)
    found = ocrlang.found(lines)
    used = {*base.split("+"), *(found if auto else more)}
    return Read([k for k in ocrlang.NAMES if k in used], auto, found, sum(len(ln.get("review", ())) for ln in lines))


PLACE = {"tha": (0, 0), "eng": (0, 1), "chi_sim": (1, 0, 1, 2), "chi_tra": (2, 0, 1, 2), "jpn": (3, 0), "kor": (3, 1), "vie": (4, 0, 1, 2)}


def _bold(text: str = "") -> WrapLabel:
    w = WrapLabel(text); w.setStyleSheet("font-weight:bold;")
    return w


def _sub(text: str = "") -> WrapLabel:
    w = WrapLabel(text); w.setObjectName("sub")
    return w


def _card(*ws) -> QFrame:
    c = QFrame(); c.setObjectName("card")
    v = QVBoxLayout(c); v.setContentsMargins(12, 8, 12, 8); v.setSpacing(5)
    for w in ws:
        v.addWidget(w)
    return c


class LangRow(QFrame):
    """แถวเดียวในแผงแก้ข้อความ: อ่านเป็นภาษาอะไร + ปุ่มพาไปแผงภาษา."""

    def __init__(self, info: Read | None, go):
        super().__init__()
        self.setObjectName("card")
        h = QHBoxLayout(self); h.setContentsMargins(12, 10, 12, 10); h.setSpacing(8)
        self.text = _sub(tr("อ่านเป็น {}").format(ocrlang.label(info.langs)) if info else tr("ข้อความนี้มาจาก OCR"))
        self.btn = QPushButton(tr("เปลี่ยน…")); self.btn.setToolTip(tr("เลือกภาษาแล้วอ่านซ้ำ")); self.btn.clicked.connect(lambda: go())
        h.addWidget(self.text, 1); h.addWidget(self.btn)


class OcrPanel(QFrame):
    read = Signal(list, bool)                # ภาษา ([] = อัตโนมัติ), ทั้งไฟล์
    closed = Signal()

    def __init__(self, langs: list[str]):
        super().__init__()
        self._keep = True
        self._have, self._of = langs, None
        self.setObjectName("inspector"); self.setAttribute(Qt.WA_StyledBackground, True)
        v = QVBoxLayout(self); v.setContentsMargins(16, 14, 16, 14); v.setSpacing(9)
        t = QLabel(tr("การอ่านข้อความ (OCR)")); t.setObjectName("inspTitle"); f = t.font(); f.setPointSizeF(f.pointSizeF() * 1.5); t.setFont(f)
        self.title, self.sub, self.status, self.more = t, _sub(), _bold(), _sub()
        for w in (t, self.sub, self.status, self.more):
            v.addWidget(w)
        self.ticks = {}
        for k in ocrlang.NAMES:
            self.ticks[k] = c = QCheckBox(tr(ocrlang.NAMES[k])); c.clicked.connect(lambda _on, k=k: self._picked(k))
        self.auto = QCheckBox(tr("อัตโนมัติ (แนะนำ)")); self.auto.clicked.connect(lambda _on: self._picked(None))
        self.count = _sub()
        g = QGridLayout(); g.setHorizontalSpacing(10); g.setVerticalSpacing(5)      # ภาษาชื่อสั้นอยู่คู่กัน: ปุ่ม 'อ่านซ้ำ' ต้องอยู่ในจอโดยไม่ต้องเลื่อน
        for k, at in PLACE.items():
            g.addWidget(self.ticks[k], *at)
        c = _card(_bold(tr("ภาษาที่อ่าน")), self.auto, self.count); c.layout().insertLayout(2, g)
        v.addWidget(c)
        self.one, self.all = QRadioButton(tr("เฉพาะหน้านี้")), QRadioButton(tr("ทุกหน้าของไฟล์นี้")); self.one.setChecked(True)
        self.again = _bold()
        v.addWidget(_card(self.again, self.one, self.all, _sub(tr("ข้อความที่แก้ไว้แล้วไม่ถูกทับ"))))
        v.addStretch(1)
        self.no, self.ok = QPushButton(tr("ปิด")), QPushButton(); self.ok.setObjectName("okBtn")
        self.no.clicked.connect(self.closed); self.ok.clicked.connect(lambda: self.read.emit([] if self.auto.isChecked() else self.chosen(), self.all.isChecked()))
        h = QHBoxLayout(); h.setSpacing(8); h.addWidget(self.no, 1); h.addWidget(self.ok, 1); v.addLayout(h)

    def chosen(self) -> list[str]:
        return [k for k, c in self.ticks.items() if c.isChecked()]

    def show_page(self, key, page: int, total: int, info: Read | None, own: list | None):
        """key = หน้าไหนของไฟล์ไหน: เปลี่ยนหน้าแล้วจึงตั้งช่องติ๊กใหม่ (หน้าเดิม = คงที่ผู้ใช้กำลังเลือกอยู่)."""
        self.sub.setText(tr(f"หน้า {page} จาก {total}") + (" • " + tr("อ่านเป็น {}").format(ocrlang.label(info.langs)) if info else ""))
        found = {k: n for k, n in info.found.items() if n} if info else {}
        if info is None:
            self.status.setText(tr("[ยังไม่ได้อ่าน] ตั้งแต่เปิดไฟล์นี้"))
            self.more.setText(tr("เลือกภาษา หรือปล่อยเป็นอัตโนมัติ แล้วกดอ่าน"))
        else:
            names = ocrlang.label(found)
            self.status.setText(tr("[เสร็จ] เจอภาษา{} จึงเติมให้อัตโนมัติ").format(names) if found and info.auto
                                else tr("[เสร็จ] อ่านไทย + อังกฤษ ไม่เจอภาษาจีน") if info.auto else tr("[เสร็จ] อ่านตามภาษาที่เลือก"))
            text = [tr("อ่านเป็นภาษา{}: {} แห่ง").format(names, sum(found.values()))] if found else []
            text.append(tr("มีป้าย [ตรวจ]: {} จุด เทียบกับตัวหนังสือบนหน้า").format(info.check) if info.check else tr("ไม่มีจุดที่ต้องตรวจ"))
            self.more.setText(" • ".join(text))
        self.again.setText(tr("อ่านซ้ำ") if info else tr("อ่าน")); self.ok.setText(tr("อ่านซ้ำ") if info else tr("อ่าน"))
        for k, c in self.ticks.items():
            c.setText(tr(ocrlang.NAMES[k]) + (tr(" — เจอในหน้านี้") if k in found else "" if k in self._have else tr(" — ไม่มีไฟล์ภาษา")))
        state = (key, tuple(info.langs) if info else None)
        if state != self._of:
            self._of = state
            want = info.langs if info else own or ["tha", "eng"]
            for k, c in self.ticks.items():
                c.setChecked(k in want and k in self._have)
            self.auto.setChecked(info.auto if info else not own)
        self._count()

    def _picked(self, k: str | None):
        """ผู้ใช้ติ๊กภาษา k เอง = เลิกอัตโนมัติ (None = ช่องอัตโนมัติ: กลับเป็นไทย + อังกฤษ)."""
        if k is None:
            if self.auto.isChecked():
                for x, c in self.ticks.items():
                    c.setChecked(x in ("tha", "eng") and x in self._have)
        else:
            self.auto.setChecked(False)
            if self.ticks[k].isChecked() and k in ("chi_sim", "chi_tra"):       # ตัวย่อกับตัวเต็มอ่านพร้อมกันไม่ได้: เลือกใหม่แทนที่ของเดิม
                self.ticks["chi_tra" if k == "chi_sim" else "chi_sim"].setChecked(False)
        self._count()

    def _count(self):
        ks = self.chosen(); full = len(ks) >= ocrlang.MOST
        for k, c in self.ticks.items():
            swap = k in ("chi_sim", "chi_tra") and any(x in ks for x in ("chi_sim", "chi_tra"))       # เต็ม 3 แล้วยังสลับจีนสองแบบได้
            c.setEnabled(k in self._have and (c.isChecked() or not full or swap))
        text = tr(f"เลือกแล้ว {len(ks)} จาก {ocrlang.MOST}") + (tr(" — เอาออกหนึ่งภาษาก่อนถ้าจะเลือกภาษาอื่น") if full else "")
        self.count.setText(tr("ไทย + อังกฤษ และเติมจีนให้เองเมื่อเจอ") if self.auto.isChecked() else "\n".join(x for x in (text, tr("[ต้องเลือก] อย่างน้อยหนึ่งภาษา") if not ks else tr("[ระวัง] ไม่เลือกอังกฤษ = ตัวอักษรอังกฤษและรหัสอาจอ่านผิด") if "eng" not in ks
                                                 else "" if full else tr("ยิ่งน้อยภาษายิ่งเร็วและผิดน้อย")) if x))
        self.ok.setEnabled(bool(ks))
