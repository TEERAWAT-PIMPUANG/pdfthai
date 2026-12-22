"""แก้ข้อความบนหน้าโดยตรง (แบบ Acrobat): กล่องแก้ไขวางทับย่อหน้า + พรีวิวผลจริงทั้งหน้าแบบสด.

- พิมพ์แล้ว ~0.3 วินาที หน้ากระดาษจะแสดงผลจริงที่จะบันทึก (บรรทัดที่ล้นต่อลงมา, ตารางถูกดันลง)
- แถบเหนือกล่อง: ตกลง / ยกเลิก / ลบย่อหน้า / ดันเนื้อหาด้านล่าง / ย่อให้พอดี + สถานะเป็นข้อความ
- Ctrl+Enter หรือคลิกที่อื่นบนหน้า = ตกลง, Esc = ยกเลิก
"""
from __future__ import annotations

import pymupdf
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QFontMetricsF, QImage, QPixmap, QTextBlockFormat, QTextCharFormat,
                           QTextCursor)
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFrame, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy, QTextEdit)

from . import fontstyle
from .textedit import BlockEditor, BlockOptions, BlockResult, Paragraph, block_geometry

_FAMILIES: dict[int, str] = {}
# รูปแบบที่ผู้ใช้ตั้งทีละตัว เก็บไปกับตัวอักษรในกล่องพิมพ์ (พิมพ์แทรก/ลบแล้วยังตามไปถูกที่): 1 = ใช่, 2 = ไม่
_P_BOLD, _P_ITALIC, _P_UNDER = 0x100000 + 11, 0x100000 + 12, 0x100000 + 13


def _label(names: str) -> str:
    """ชื่อฟอนต์หลายตัวต่อกัน: แปลทีละตัว."""
    from .i18n import tr
    return " / ".join(tr(n) for n in names.split(" / "))


def _qt_family(font_bytes: bytes, fallback: str) -> str:
    key = hash(font_bytes)
    if key not in _FAMILIES:
        fid = QFontDatabase.addApplicationFontFromData(font_bytes)
        fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
        _FAMILIES[key] = fams[0] if fams else fallback
    return _FAMILIES[key]


class _Edit(QTextEdit):
    submit = Signal()
    cancel = Signal()
    size_step = Signal(float)
    style_key = Signal(object)
    painter = None             # วาดเส้นใต้ทับข้อความ (ตั้งโดย InlineTextEditor)

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.painter:
            self.painter()

    def keyPressEvent(self, e):
        if e.modifiers() & Qt.ControlModifier and e.key() in (Qt.Key_Greater, Qt.Key_Less, Qt.Key_BracketRight, Qt.Key_BracketLeft):
            self.size_step.emit(1.0 if e.key() in (Qt.Key_Greater, Qt.Key_BracketRight) else -1.0); return   # Ctrl+] / Ctrl+[ = ขยาย/ย่อ
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and e.modifiers() & Qt.ControlModifier:
            self.submit.emit(); return
        if e.key() == Qt.Key_Escape:
            self.cancel.emit(); return
        if e.modifiers() == Qt.ControlModifier and e.key() in (Qt.Key_B, Qt.Key_I, Qt.Key_U):
            self.style_key.emit(e); return
        super().keyPressEvent(e)


class InlineTextEditor(QObject):
    committed = Signal(str, object)   # ข้อความใหม่, BlockOptions
    cancelled = Signal()
    finished = Signal()               # ปิดกล่องแล้ว (ทั้งตกลง/ยกเลิก) — ให้หน้าต่างหลักซ่อนแถบ

    def __init__(self, page_widget, editor: BlockEditor, para: Paragraph, zoom: float):
        super().__init__(page_widget)
        self.pw, self.ed, self.para, self.zoom = page_widget, editor, para, zoom
        self.original = para.text
        in_cell = any(l.cell for l in para.lines)   # ช่องตาราง: ย่อให้พอดีช่อง (ดันลงจะทำให้เส้นตารางขาด)
        self.opts = BlockOptions(push=not in_cell, fit=in_cell)
        self.result: BlockResult | None = None
        self._busy = False
        self.closed = False
        page = editor.doc[para.page_no]
        self.x0, self.right, self.lh = block_geometry(page, para)
        first = para.first
        self.anchor_r = None     # ชิดขวา (เช่น ตัวเลขในตาราง): กล่องแก้ยึดขอบขวา ขยายไปทางซ้ายได้ถึงเส้น/ช่องข้างเคียง
        if para.align == "right" and len(para.lines) == 1:
            lb = max(para.margins[0], first.lim_l + 1.5) if first.lim_l else para.margins[0]
            self.x0, self.right, self.anchor_r = min(lb, first.bbox.x0), first.bbox.x1, first.bbox.x1
        self.size = first.size

        z = zoom
        fb = editor.fonts_for(self.original).primary[0]
        fam = _qt_family(fb, "Times New Roman" if first.font.lower().startswith("times") else "Arial")
        qf = QFont(fam)
        dpi = page_widget.logicalDpiY() or 96
        self.base_pt = max(1.0, self.size * z * 72 / dpi)
        self.uk = 1.0   # ขนาดที่ผู้ใช้เลือก (เท่าของขนาดเดิม)
        qf.setPointSizeF(self.base_pt)   # ขนาดเศษส่วนได้ ให้ตัดบรรทัดตรงกับผลจริง
        qf.setHintingPreference(QFont.PreferNoHinting)
        qf.setBold(first.bold); qf.setItalic(first.italic)

        self.edit = _Edit(page_widget)
        self.edit.setAcceptRichText(False)
        self.edit.setFont(qf)
        self.edit.setFrameShape(QFrame.NoFrame)
        self.edit.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.edit.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.edit.setLineWrapMode(QTextEdit.FixedPixelWidth)
        self.edit.setLineWrapColumnOrWidth(int((self.right - self.x0) * z) + 2)  # = ตัวจัดหน้า (บรรทัดยาวสุดเดิมต้องไม่ถูกตัดก่อน)
        self.edit.setWordWrapMode(self.edit.wordWrapMode().WrapAtWordBoundaryOrAnywhere)
        if self.anchor_r is not None:
            opt = self.edit.document().defaultTextOption(); opt.setAlignment(Qt.AlignRight)
            self.edit.document().setDefaultTextOption(opt)
        self.edit.document().setDocumentMargin(0)
        self.edit.document().setUseDesignMetrics(True)   # ระยะตัวอักษรแบบทศนิยม = กว้างเท่าที่ MuPDF วาด ทุกระดับซูม
        c = QColor.fromRgbF(*first.color)
        # กรอบวาดโดยหน้ากระดาษ (ตำแหน่ง/แบบเดียวกับกรอบตอนชี้) — ขอบของกล่องพิมพ์เองโปร่งใส ตัวอักษรไม่ขยับ
        self.edit.setStyleSheet(f"QTextEdit{{background:white; color:{c.name()}; border:1px solid transparent;}}")
        self.edit.setPlainText(self.original)
        self.indent = 0.0
        if len(para.lines) > 1 and para.breaks[0] == " " and self.anchor_r is None:
            from .textedit import para_indent
            self.indent = para_indent(para)       # บรรทัดแรกย่อหน้าเข้าไป
        self.restyled = False                     # ผู้ใช้เปลี่ยนหนา/เอียง/เส้นใต้แล้ว
        if any(editor.base_under):                # เส้นใต้เดิมในไฟล์
            self._set_prop(_P_UNDER, None, 0, len(self.original), values=editor.base_under)
        self.edit.painter = self._paint_under
        self._restyle()
        self._apply_line_height()
        self.edit.submit.connect(self.commit)
        self.edit.size_step.connect(lambda d: self.size_box.setValue(self.size_box.value() + d))
        self.edit.cancel.connect(self.cancel)
        self.edit.textChanged.connect(self._on_text)
        sb = self.edit.verticalScrollBar()   # กล่องสูงพอดีตัวอักษร: ห้ามเลื่อน (ข้อความต้องอยู่ทับที่เดิม)
        sb.valueChanged.connect(lambda v: v and sb.setValue(0))

        # แถบควบคุม — MainWindow นำไปใส่แถบเครื่องมือ "แก้ข้อความ" (ไม่บังเนื้อหาบนหน้า)
        # แผงด้านขวา "ข้อความ" — MainWindow นำไปใส่แผงแก้ข้อความ (ไม่บังเนื้อหาบนหน้า)
        self.bar = QFrame()
        b_ok = QPushButton("✓ ตกลง"); b_ok.setToolTip("Ctrl+Enter หรือคลิกที่อื่นบนหน้า"); b_ok.clicked.connect(self.commit)
        b_no = QPushButton("✕ ยกเลิก"); b_no.setToolTip("Esc"); b_no.clicked.connect(self.cancel)
        b_del = QPushButton("ลบย่อหน้า"); b_del.clicked.connect(self._delete)
        self.ck_push = QCheckBox("ดันเนื้อหาด้านล่างลง"); self.ck_push.setChecked(self.opts.push)
        self.ck_fit = QCheckBox("ย่อให้พอดีที่เดิม"); self.ck_fit.setChecked(self.opts.fit)
        self.ck_push.toggled.connect(self._on_opts); self.ck_fit.toggled.connect(self._on_opts)
        self.font_box = QComboBox()
        self.font_box.setEditable(True)
        self.font_box.setInsertPolicy(QComboBox.NoInsert)
        self.font_box.setMinimumWidth(170)
        self.font_box.setToolTip("ฟอนต์ที่ใช้: อัตโนมัติ = ฟอนต์เดิมในไฟล์ → ฟอนต์เดียวกันในเครื่อง → ฟอนต์ที่กว้างเท่ากัน → Sarabun")
        self.font_box.addItem("ฟอนต์: อัตโนมัติ (แนะนำ)", None)
        try:
            from .fontdb import font_list
            for name, path in font_list():
                self.font_box.addItem(name, path)
        except Exception:
            pass
        self.font_box.currentIndexChanged.connect(self._on_font)
        from .chrome import StyleRow, build_inspector
        self.style_row = StyleRow()
        self.style_row.changed.connect(self._on_style)
        self.edit.style_key.connect(self.style_row.key)
        self.edit.selectionChanged.connect(self._sync_style)
        self.edit.cursorPositionChanged.connect(self._sync_style)
        self.size_box = QDoubleSpinBox()
        self.size_box.setDecimals(1); self.size_box.setRange(4.0, 96.0); self.size_box.setSingleStep(0.5)
        self.size_box.setPrefix("ขนาด "); self.size_box.setSuffix(" pt")
        self.size_box.setValue(round(self.size, 1))
        self.size_box.setToolTip("ขนาดตัวอักษร (ทั้งย่อหน้า) — Ctrl+] ขยาย, Ctrl+[ ย่อ")
        self.size_box.setMinimumWidth(120)
        self.size_box.valueChanged.connect(self._on_size)
        self.status = QLabel("")
        self.status.setStyleSheet("font-weight:bold;")
        self.status.setMaximumWidth(380)   # ข้อความยาว (เช่นภาษาอังกฤษ) ไม่ดันแถบทั้งแถบไปซ่อน
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)   # จอแคบ: ตัดข้อความแทน (ดูเต็มที่ tooltip)
        self.status.setMinimumWidth(0)
        self.font_label = QLabel(f"ฟอนต์: {_label(editor.fonts_for(self.original).label)}")
        self.font_label.setStyleSheet("color:#333;")
        self.font_label.setMaximumWidth(320)
        self.font_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.font_label.setMinimumWidth(0)
        hint = QLabel("หนา/เอียง/ขีดเส้นใต้: คลุมคำก่อน = เฉพาะคำนั้น, ไม่คลุม = ทั้งย่อหน้า • ลากขอบกรอบ = ย้ายข้อความ (ที่เดิมเป็นพื้นว่าง) • Ctrl+Enter = ตกลง • Esc = ยกเลิก • Ctrl+] / Ctrl+[ = ขยาย/ย่อตัวอักษร")
        scan = any(getattr(ln, "ocr", False) for ln in para.lines)
        build_inspector(self.bar, "ข้อความ", f"{'ข้อความจากภาพสแกน' if scan else 'ย่อหน้า'} หน้า {para.page_no + 1}",
                        self.font_box, self.font_label, self.size_box, self.style_row, self.ck_push, self.ck_fit, self.status, hint,
                        b_del, b_no, b_ok)

        self.timer = QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(300)
        self.timer.timeout.connect(self._preview)
        self._place(len(para.lines))
        self.edit.show(); self.edit.raise_()
        self.edit.setFocus()
        cur = self.edit.textCursor(); cur.movePosition(QTextCursor.End); self.edit.setTextCursor(cur)
        self._sync_style()
        self._set_status("[แก้ไข] พิมพ์ได้เลย — หน้าจะแสดงผลจริงขณะพิมพ์")

    # ---------------------------------------------------------------- หนา / เอียง / ขีดเส้นใต้
    def _marks(self) -> list:
        """(หนา|None, เอียง|None, เส้นใต้) ของทุกตัวอักษรในกล่อง (คู่กับ text())."""
        out, b = [], self.edit.document().begin()
        flag = {1: True, 2: False}
        while b.isValid():
            it = b.begin()
            while not it.atEnd():
                fr = it.fragment(); f = fr.charFormat()
                out += [(flag.get(f.intProperty(_P_BOLD)), flag.get(f.intProperty(_P_ITALIC)), f.intProperty(_P_UNDER))] * fr.length()
                it += 1
            b = b.next()
            if b.isValid():
                out.append(out[-1] if out else (None, None, 0))       # ขึ้นบรรทัดใหม่
        return out

    def _set_prop(self, prop: int, value, a: int, z: int, values=None):
        cur = QTextCursor(self.edit.document())
        i = a
        while i < z:
            j = i + 1
            if values is None:
                j = z
            else:
                while j < z and values[j] == values[i]:
                    j += 1
            f = QTextCharFormat(); f.setProperty(prop, int(value if values is None else values[i]))
            cur.setPosition(i); cur.setPosition(j, QTextCursor.KeepAnchor); cur.mergeCharFormat(f)
            i = j

    def _range(self) -> tuple[int, int]:
        c = self.edit.textCursor()
        return (c.selectionStart(), c.selectionEnd()) if c.hasSelection() else (0, len(self.text()))

    def _effective(self) -> list:
        """(หนา, เอียง, เส้นใต้) ที่เห็นจริงของทุกตัว (รวมรูปแบบเดิมในไฟล์)."""
        text, marks = self.text(), self._marks()
        if len(marks) != len(text):
            return []
        st = self.ed.char_styles(text) if text else []
        return [(bool(k and k[1]) if b is None else b, bool(k and k[2]) if i is None else i, u)
                for k, (b, i, u) in zip(st, marks)]

    def _sync_style(self):
        """แผงขวาแสดงรูปแบบของคำที่คลุม (ไม่คลุม = ทั้งย่อหน้า): ติ๊ก = ทุกตัวในช่วงนั้นเป็นแบบนั้น."""
        if self._busy or self.closed or not hasattr(self, "style_row"):
            return
        a, z = self._range()
        text = self.text()
        eff = [e for n, e in enumerate(self._effective()[a:z], a) if text[n].strip()]
        if eff:
            us = {e[2] for e in eff}
            self.style_row.set(all(e[0] for e in eff), all(e[1] for e in eff), us.pop() if len(us) == 1 else 0)

    def _on_style(self, what: str):
        a, z = self._range()
        if a >= z:
            return
        r = self.style_row
        prop, val = {"bold": (_P_BOLD, 1 if r.bold.isChecked() else 2), "italic": (_P_ITALIC, 1 if r.italic.isChecked() else 2),
                     "under": (_P_UNDER, r.under.currentIndex())}[what]
        self._busy = True
        self._set_prop(prop, val, a, z)
        self._busy = False
        self.restyled = True
        self._restyle()
        self._apply_line_height()
        self._place(self.result.lines if self.result else len(self.para.lines))
        self.edit.setFocus()
        self.timer.start(10)

    def _paint_under(self):
        marks = self._marks()
        if any(m[2] for m in marks):
            from .textbox_ui import paint_underlines
            doc = self.edit.document()

            def color(p):
                c = QTextCursor(doc); c.setPosition(p + 1)
                return c.charFormat().foreground().color()
            paint_underlines(self.edit, lambda p: marks[p][2] if p < len(marks) else 0, self.size * self.uk * self.zoom, color)

    # ---------------------------------------------------------------- layout
    def _char_format(self, key, sf, dpi) -> QTextCharFormat | None:
        """รูปแบบตัวอักษรในกล่องแก้ = ของเดิมในไฟล์ (ฟอนต์ที่ฝัง, หนา/เอียง, ขนาด, สี) -> คลิกแล้วหน้าตาไม่เปลี่ยน."""
        if not key or key not in sf.fonts:
            return None
        info = sf.fonts[key]
        fam = _qt_family(info[0], self.edit.font().family())
        made = fontstyle.is_synth(info[0])        # ฟอนต์ที่สร้างให้หนา/เอียงแล้ว: ห้ามให้ Qt เอน/หนาซ้ำ
        k = info[5] if len(info) > 5 and info[5] else 1.0    # ฟอนต์แทนที่ถูกปรับขนาดให้กว้างเท่าเดิม
        f = QFont(fam); f.setHintingPreference(QFont.PreferNoHinting)
        f.setPointSizeF(max(1.0, key[3] * k * self.uk * self.zoom * 72 / dpi))
        f.setBold(bool(key[1]) and not made); f.setItalic(bool(key[2]) and not made)
        sp = getattr(self, "_spacing", 1.0)
        if abs(sp - 1) > 1e-3:
            f.setLetterSpacing(QFont.PercentageSpacing, sp * 100)
        fmt = QTextCharFormat(); fmt.setFont(f)
        try:
            fmt.setForeground(QColor.fromRgbF(*key[4][:3]))
        except Exception:
            pass
        return fmt

    def _measure_spacing(self, sf, dpi) -> float:
        """ตัวคูณระยะตัวอักษรให้ความกว้างบรรทัดในกล่องแก้ = ความกว้างจริงบนหน้า (ต่างกันได้ ~1% จาก kerning/ตัวสร้าง PDF)
        -> บรรทัดที่เต็มความกว้างไม่ถูกตัดคำลงบรรทัดใหม่ตอนคลิกแก้ ทุกระดับซูม."""
        ks = []
        cache = {}
        for ln in self.para.lines:
            text = ln.lead + ln.text
            if len(ln.text.strip()) < 12 or len(ln.styles) != len(text):
                continue
            w = 0.0
            for ch, key in zip(text, ln.styles):
                if key not in cache:
                    fmt = self._char_format(key, sf, dpi)
                    cache[key] = QFontMetricsF(fmt.font()) if fmt is not None else None
                fm = cache[key]
                if fm is None:
                    w = 0.0; break
                w += fm.horizontalAdvance(ch)
            if w > 0:
                ks.append((ln.bbox.x1 - ln.origin.x) * self.zoom / w)
        if not ks:
            return 1.0
        k = min(ks) * 0.998    # บรรทัดที่ต้องการมากที่สุดต้องพอดี -> ทุกบรรทัดเดิมตัดคำที่เดิม
        return k if 0.9 <= k <= 1.1 else 1.0

    def _restyle(self):
        """ใส่รูปแบบทีละช่วงตัวอักษรตามต้นฉบับ (เช่น ชื่อบริษัทตัวหนากลางประโยค) — ไม่ลงประวัติเลิกทำ."""
        text = self.edit.toPlainText()
        if not text:
            return
        marks = self._marks()
        self.ed.set_marks(text, marks)
        try:
            sf = self.ed.fonts_for(text)
        except Exception:
            return
        if len(marks) != len(text):
            marks = [(None, None, 0)] * len(text)
        dpi = self.pw.logicalDpiY() or 96
        if not hasattr(self, "_spacing"):
            self._spacing = 1.0
            self._spacing = self._measure_spacing(sf, dpi)
        fmts = {k: self._char_format(k, sf, dpi) for k in sf.fonts}
        styles = sf.styles if len(sf.styles) == len(text) else [None] * len(text)
        self._busy = True
        doc = self.edit.document(); undo = doc.isUndoRedoEnabled(); doc.setUndoRedoEnabled(False)
        cur = QTextCursor(doc)
        i = 0
        while i < len(text):
            j = i
            while j < len(text) and styles[j] == styles[i] and marks[j] == marks[i]:
                j += 1
            fmt = fmts.get(styles[i])
            if fmt is not None:
                fmt = QTextCharFormat(fmt)
                for prop, v in ((_P_BOLD, {True: 1, False: 2}.get(marks[i][0], 0)),
                                (_P_ITALIC, {True: 1, False: 2}.get(marks[i][1], 0)), (_P_UNDER, marks[i][2])):
                    fmt.setProperty(prop, v)
                cur.setPosition(i); cur.setPosition(j, QTextCursor.KeepAnchor); cur.setCharFormat(fmt)
            i = j
        if self.indent:
            b = QTextBlockFormat(); b.setTextIndent(self.indent * self.uk * self.zoom)
            c0 = QTextCursor(doc); c0.mergeBlockFormat(b)
        doc.setUndoRedoEnabled(undo)
        self._busy = False
        first = next((f for f in (fmts.get(st) for st in styles[:80]) if f is not None), None)
        fm = QFontMetricsF(first.font() if first else self.edit.font())
        self._ascent = fm.ascent()
        # ขอบล่าง = หางตัวอักษรที่ลึกสุดจริง (ไม่ใช้ descent ของฟอนต์ที่เผื่อไว้มาก) — ไม่บังสระ/วรรณยุกต์ของบรรทัดถัดไป
        deep = "".join(sorted(set(text) & set("gjpqyQ,;()[]{}|/ฺุูฤฦญฐฎฏ"))) or "x"
        self._descent = min(fm.descent(), max(fm.tightBoundingRect(deep).bottom(), fm.descent() * 0.35) + 1.5)

    def _apply_line_height(self):
        self._busy = True
        cur = QTextCursor(self.edit.document()); cur.select(QTextCursor.Document)
        fmt = QTextBlockFormat(); fmt.setLineHeight(self.lh * self.uk * self.zoom, 2)  # 2 = FixedHeight
        cur.mergeBlockFormat(fmt)
        self._busy = False

    def _place(self, n_lines: int):
        z = self.zoom
        first = self.para.first
        # ตัวอักษรในกล่องทับตำแหน่งเดิมพอดี: ขอบกรอบ 1px, เส้นฐานบรรทัดแรก = origin.y
        x = round(self.x0 * z) - 1
        y = round(first.origin.y * z - getattr(self, "_ascent", self.size * z)) - 1
        # กรอบพอดีข้อความ: กว้างเท่าย่อหน้าเดิม/บรรทัดที่ยาวที่สุด (ไม่เกินระยะตัดบรรทัด)
        wrap = (self.right - self.x0) * z
        para_w = (self.para.bbox.x1 - self.x0) * z
        ideal = self.edit.document().idealWidth()
        w = int(min(wrap, max(para_w, ideal))) + 8
        if self.anchor_r is not None:
            w = int(min(wrap, max(self.para.bbox.width * z, ideal))) + 8
            x = int(self.anchor_r * z) + 5 - w
        # สูงพอดีตัวอักษร (บนสุดถึงหางตัวอักษรบรรทัดล่าง) — ขอบกรอบไม่พาดบรรทัดถัดไปจนดูเหมือนขีดฆ่า
        doc = self.edit.document()
        n_doc = 0
        b = doc.begin()
        while b.isValid():
            n_doc += max(1, b.layout().lineCount() if b.layout() else 1); b = b.next()
        n = max(n_lines, n_doc, 1)
        asc = getattr(self, "_ascent", self.size * z); desc = getattr(self, "_descent", self.size * z * 0.25)
        h = int(asc + (n - 1) * self.lh * self.uk * z + desc + 0.999) + 3
        self.edit.setGeometry(x, y, w, h)
        self.edit.verticalScrollBar().setValue(0)
        self.edit.parentWidget().update()   # กรอบรอบกล่อง (วาดโดยหน้ากระดาษ) ตามขนาดใหม่

    def _set_status(self, text: str):
        self.status.setText(text)
        self.status.setToolTip(self.status.text())  # ข้อความเต็มเมื่อถูกตัด

    # ---------------------------------------------------------------- events
    def _on_text(self):
        if self._busy:
            return
        self._apply_line_height()
        self._place(self.result.lines if self.result else len(self.para.lines))
        self.timer.start()

    def _on_opts(self, *_):
        if self.sender() is self.ck_fit and self.ck_fit.isChecked():
            self.ck_push.setChecked(False)
        elif self.sender() is self.ck_push and self.ck_push.isChecked():
            self.ck_fit.setChecked(False)
        self.opts = BlockOptions(push=self.ck_push.isChecked(), fit=self.ck_fit.isChecked(), size_k=self.uk)
        self.timer.start(10)

    def _on_size(self, v):
        self.uk = v / self.size if self.size else 1.0
        if abs(v - round(self.size, 1)) < 0.05:   # กลับมาขนาดเดิม = ขนาดเดิมเป๊ะ
            self.uk = 1.0
        f = self.edit.font(); f.setPointSizeF(self.base_pt * self.uk); self.edit.setFont(f)
        self._restyle()
        self._apply_line_height()
        self.opts = BlockOptions(push=self.opts.push, fit=self.opts.fit, size_k=self.uk)
        self._place(self.result.lines if self.result else len(self.para.lines))
        self.timer.start(10)

    def _on_font(self, i):
        self.ed.set_override(self.font_box.itemData(i))
        path = self.font_box.itemData(i)
        if path:
            fam = _qt_family(open(path, "rb").read(), self.edit.font().family())
            f = self.edit.font(); f.setFamily(fam); self.edit.setFont(f)
        self._restyle()
        self.timer.start(10)

    def text(self) -> str:
        t = self.edit.toPlainText()          # Qt คืนช่องว่าง NBSP เป็นช่องว่างธรรมดา (ฟอนต์ Windows ใช้ NBSP) -> ไม่ได้แก้ = คืนของเดิม
        return self.original if t == self.original.replace("\u00a0", " ") else t

    def _preview(self):
        if self.closed:
            return
        try:
            self.ed.set_marks(self.text(), self._marks())
            dpr = max(1.0, float(self.pw.devicePixelRatioF()))   # สเกลจอ Windows: พรีวิวคมเท่าหน้าปกติ
            pix, res = self.ed.preview(self.text(), self.opts, self.zoom * dpr)
        except Exception as e:  # พรีวิวพลาดไม่ควรทำให้แก้ไม่ได้
            self._set_status(f"[ผิดพลาด] พรีวิวไม่ได้: {e}")
            return
        self.result = res
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
        pm = QPixmap.fromImage(img); pm.setDevicePixelRatio(dpr)
        self.pw.setPixmap(pm)
        self.pw.rendered_zoom = self.zoom  # กันตัวแสดงผลวาดทับพรีวิว
        self._place(res.lines)
        if not res.ok:
            self._set_status(f"[ผิดพลาด] {res.message}")
        elif res.off_page:
            self._set_status(f"[เตือน: ล้นขอบกระดาษ {res.off_page * 25.4 / 72:.0f} มม.] ตัดข้อความหรือติ๊ก 'ย่อให้พอดี'")
        elif res.overlap:
            self._set_status("[เตือน: ทับเนื้อหาด้านล่าง] ติ๊ก 'ดันเนื้อหาด้านล่างลง' หรือ 'ย่อให้พอดี'")
        elif res.pushed:
            self._set_status(f"[ดันลง {res.pushed:.0f} pt] {res.lines} บรรทัด — เนื้อหาด้านล่างเลื่อนตาม")
        elif res.scale < 0.999:
            self._set_status(f"[ย่อ {res.scale:.0%}] {res.lines} บรรทัด")
        else:
            self._set_status(f"[พอดี] {res.lines} บรรทัด")
        warn = "[ฟอนต์แทน] " if res.font_kind in ("fallback", "substitute") else ""
        self.font_label.setText(f"{warn}ฟอนต์: {_label(res.font_label)}")
        if res.scale < 0.999:   # ย่อให้พอดี: บอกขนาดจริงที่ได้
            self.font_label.setText(f"{warn}ฟอนต์: {_label(res.font_label)} • ย่อเหลือ {self.size * self.uk * res.scale:.1f} pt")
        self.font_label.setToolTip(self.font_label.text())

    def _delete(self):
        self.edit.blockSignals(True); self.edit.setPlainText(""); self.edit.blockSignals(False)
        self.commit()

    def commit(self):
        if self.closed:
            return
        text = self.text()
        self.ed.set_marks(text, self._marks())
        self.close()
        same_style = abs(self.uk - 1) < 1e-3 and self.font_box.currentIndex() == 0 and not self.restyled
        if text.strip() == self.original.strip() and same_style:
            self.cancelled.emit()
        else:
            self.committed.emit(text, self.opts)

    def cancel(self):
        if self.closed:
            return
        self.close()
        self.cancelled.emit()

    def close(self):
        self.closed = True
        self.timer.stop()
        self.edit.hide(); self.edit.deleteLater()
        self.finished.emit()
