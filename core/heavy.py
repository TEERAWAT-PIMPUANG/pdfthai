"""หน้าที่เนื้อหาหนัก: ตัวหนังสือเป็นลายเส้นทั้งหน้า (Print to PDF) หรือแบบแปลน — เนื้อหน้าเดียว 5 MB เป็นแสนเส้น.

แก้/ลบข้อความหนึ่งคำต้องอ่านและเขียนเนื้อทั้งหน้าใหม่หลายรอบ = หน้าจอค้างเป็นนาที. ที่นี่มีสามอย่าง:
aside() ยกท่อนแรกที่ไม่มีข้อความเลยออกจากหน้าชั่วคราว ระหว่างที่ทำงานกับข้อความอย่างเดียว, adding() วาดเพิ่มหลายชิ้นโดยอ่านเนื้อเดิม
ครั้งเดียว และ put() บีบอัดเร็ว 10 เท่า."""
from __future__ import annotations

import re
import zlib
from contextlib import contextmanager

import pymupdf

from .keepall import _M, _items, _obj, _pdf, resources

LEAST = 200_000                # เนื้อที่ยกออกต้องใหญ่พอ (ไบต์): หน้าธรรมดาเร็วอยู่แล้ว ไม่ต้องแตะ
_QS = re.compile(rb"(?<!\S)(?:[qQ]|BMC|BDC|EMC)(?!\S)")                       # เปิด/ปิด: สถานะ (q Q), เลเยอร์และป้ายกำกับ (BDC … EMC)
_MARK = re.compile(rb"(?:/[^\s/<>\[\](){}%]+\s*)*(?<!\S)(?:BMC|BDC|EMC)(?!\S)")
_DO = re.compile(rb"/([^\s/<>\[\](){}%]+)\s+Do\b")
_TEXT = re.compile(rb"/[^\s/<>\[\](){}%]*|BT")       # ข้ามชื่อทั้งคำ: MuPDF ตั้งชื่อรูปแบบสุ่ม (/fzImg-FPBTbga-…) ที่มี BT ได้
_ODD = re.compile(rb"[(<]|(?<!\S)BI(?!\S)")       # ข้อความ/รูปฝังในคำสั่ง: ตัว q Q ข้างในไม่ใช่คำสั่ง


def put(doc: pymupdf.Document, xref: int, data: bytes) -> None:
    """แทน doc.update_stream(): บีบอัดระดับ 6 (ใหญ่กว่าเดิม ~5% แต่ใช้ 0.1 แทน 1.6 วินาทีกับเนื้อ 5 MB)."""
    small = zlib.compress(data, 6) if len(data) > 30 else data
    if len(small) >= len(data):
        doc.update_stream(xref, data, compress=False); return
    doc.update_stream(xref, small, compress=False)
    doc.xref_set_key(xref, "Filter", "/FlateDecode")


def new(doc: pymupdf.Document, data: bytes) -> int:
    """เนื้อชิ้นใหม่ในไฟล์ -> เลขวัตถุ."""
    x = doc.get_new_xref(); doc.update_object(x, "<<>>"); put(doc, x, data)
    return x


def _closed(doc, res, data: bytes) -> bool:
    """เนื้อท่อนนี้จบแล้วสถานะ (สี พิกัด กรอบตัด) กลับเป็นเหมือนก่อนเริ่ม = ของที่วาดต่อไม่รู้ว่ามีหรือไม่มีท่อนนี้."""
    tmp = pymupdf.open(); pdf = _pdf(tmp)                # ไฟล์ชั่วคราว: ไม่ทิ้งเศษไว้ในไฟล์ของผู้ใช้
    if b"EMC" in data:                                   # เลเยอร์ที่เปิดปิดครบในท่อนนี้ (_split นับแล้ว): MuPDF นับทุกตัวเป็นสถานะที่ค้าง
        data = _MARK.sub(b" ", data)
    return tuple(_M.pdf_count_q_balance_outparams_fn(pdf, res, _M.pdf_add_stream(pdf, pymupdf.JM_BufferFromBytes(data), _M.PdfObj(), 0))) == (0, 0)


def _refs(doc, page) -> list:
    c = _M.pdf_dict_gets(_obj(doc, page.xref), "Contents")
    return _items(c) if _M.pdf_is_array(c) else [c] if _M.pdf_is_stream(c) else []


def _hang(doc, page, refs: list) -> None:
    arr = _M.pdf_new_array(_pdf(doc), len(refs))
    for r in refs:
        _M.pdf_array_push(arr, r)
    _M.pdf_dict_puts(_obj(doc, page.xref), "Contents", arr)


def _split(page) -> tuple[list, list] | None:
    """(ชิ้นเนื้อท่อนแรกที่ไม่มีข้อความเลย, ชิ้นที่เหลือ). None = หน้าเบา หรือแบ่งไม่ได้ (ข้อความปนอยู่กับเส้นตั้งแต่ต้น)."""
    doc, refs = page.parent, _refs(page.parent, page)
    if not refs or not all(_M.pdf_to_num(r) for r in refs):
        return None
    parts = [doc.xref_stream(_M.pdf_to_num(r)) or b"" for r in refs]
    if sum(map(len, parts)) < LEAST:
        return None
    ends, data = [], b"\n".join(parts); at = -1
    for p in parts:
        at += len(p) + 1; ends.append(at)
    res = resources(page); xo = _M.pdf_dict_gets(res, "XObject")
    stop = next((m.start() for m in _TEXT.finditer(data) if m[0] == b"BT"), len(data))
    stop = next((m.start() for m in _DO.finditer(data, 0, stop) if _M.pdf_to_name(_M.pdf_dict_gets(_M.pdf_dict_gets(xo, m[1].decode("latin-1")), "Subtype")) != "Image"), stop)
    if (m := _ODD.search(data, 0, stop)):
        stop = m.start()
    deep, tags, cut, seam = 0, 0, 0, 0                   # ที่ตัดได้หลังสุด, ที่ตัดได้หลังสุดที่ตรงรอยต่อของชิ้นพอดี
    k = 0
    for m in _QS.finditer(data, 0, stop):
        if m[0] in (b"q", b"Q"):
            deep += 1 if m[0] == b"q" else -1
        else:
            tags += -1 if m[0] == b"EMC" else 1
        if deep < 0 or tags < 0:
            break
        if not deep and not tags:
            cut = m.end()
            while ends[k] < cut:
                k += 1
            if ends[k] <= stop and not data[cut:ends[k]].strip():
                seam = k + 1
    if seam and cut - ends[seam - 1] < LEAST:            # ตัดตรงรอยต่อ: ไม่ต้องเขียนอะไรใหม่
        if ends[seam - 1] < LEAST or not _closed(doc, res, data[:ends[seam - 1]]):
            return None
        return refs[:seam], refs[seam:]
    if cut < LEAST or not _closed(doc, res, data[:cut]):
        return None
    k = next(i for i, e in enumerate(ends) if e >= cut); start = ends[k - 1] + 1 if k else 0
    a, b = (_obj(doc, new(doc, d)) for d in (data[start:cut], data[cut:ends[k]]))
    return refs[:k] + [a], [b] + refs[k + 1:]


_USES = {b"Do": "XObject", b"gs": "ExtGState", b"cs": "ColorSpace", b"CS": "ColorSpace", b"scn": "Pattern", b"SCN": "Pattern", b"sh": "Shading", b"BDC": "Properties", b"DP": "Properties"}
_USE = re.compile(rb"/([^\s/<>\[\](){}%]+)\s+(" + b"|".join(_USES) + rb")(?!\S)")


def _used(page, head: list) -> list:
    """ของในทะเบียนของหน้าที่ท่อนนี้เรียกใช้: [(ชนิด, ชื่อ, ของ)]."""
    doc, res, out = page.parent, resources(page), {}
    for r in head:
        for m in _USE.finditer(doc.xref_stream(_M.pdf_to_num(r)) or b""):
            out[_USES[m[2]], m[1].decode("latin-1")] = 1
    out.update({("ColorSpace", n): 1 for n in ("DefaultGray", "DefaultRGB", "DefaultCMYK")})      # ใช้โดยไม่ต้องเรียกชื่อ
    return [(k, n, o) for k, n in out if (o := _M.pdf_dict_gets(_M.pdf_dict_gets(res, k), n)).m_internal]


def _give_back(page, used: list) -> None:
    """หน้านี้มีแต่ท่อนหลังอยู่: เตรียมทะเบียนให้ท่อนแรกกลับมา. MuPDF ทิ้งของที่ท่อนหลังไม่ได้ใช้ (รูปในท่อนแรกหาย -> ใส่กลับ)
    และตั้งชื่อรูปใหม่เป็น Im1 Im2 … ซึ่งชนกับชื่อที่ท่อนแรกเรียกได้ (รูปสลับกัน -> เปลี่ยนชื่อในท่อนหลัง)."""
    doc, res = page.parent, resources(page)
    at = lambda u: _M.pdf_dict_gets(_M.pdf_dict_gets(res, u[0]), u[1])
    lost = [u for u in used if not at(u).m_internal or _M.pdf_objcmp(at(u), u[2])]
    if not lost:
        return
    new_res, named = _M.pdf_copy_dict(res) if _M.pdf_is_dict(res) else _M.pdf_new_dict(_pdf(doc), 2), {}      # ทะเบียนเดิมอาจใช้ร่วมกับหน้าอื่น
    for kind in {u[0] for u in lost}:
        old = _M.pdf_dict_gets(res, kind); part = _M.pdf_copy_dict(old) if _M.pdf_is_dict(old) else _M.pdf_new_dict(_pdf(doc), 2)
        for u in (u for u in lost if u[0] == kind):
            if at(u).m_internal:
                free = u[1] + "b"
                while _M.pdf_dict_gets(part, free).m_internal:
                    free += "b"
                named[kind, u[1]] = free; _M.pdf_dict_puts(part, free, at(u))
            _M.pdf_dict_puts(part, u[1], u[2])
        _M.pdf_dict_puts(new_res, kind, part)
    if named:
        import pikepdf
        pdf, out = pikepdf.new(), []
        for ins in pikepdf.parse_content_stream(pikepdf.Stream(pdf, page.read_contents())):
            args, op = ins; kind = _USES.get(str(op).encode())
            if kind and args and isinstance(args[-1], pikepdf.Name) and (kind, str(args[-1])[1:]) in named:
                ins = [*args[:-1], pikepdf.Name("/" + named[kind, str(args[-1])[1:]])], op
            out.append(ins)
        page.set_contents(new(doc, pikepdf.unparse_content_stream(out)))
    _M.pdf_dict_puts(_obj(doc, page.xref), "Resources", new_res)


@contextmanager
def aside(page: pymupdf.Page):
    """ใน with หน้านี้เหลือแต่เนื้อตั้งแต่ข้อความตัวแรกเป็นต้นไป แล้วใส่ท่อนที่ยกออกกลับที่เดิม. ใช้เฉพาะงานที่
    แตะแค่ข้อความ: รูปและเส้นในท่อนที่ยกออกมองไม่เห็นระหว่างนี้."""
    cut = _split(page)
    if cut is None:
        yield False
        return
    doc, (head, tail) = page.parent, cut
    used = _used(page, head)
    _hang(doc, page, tail or [_obj(doc, new(doc, b" "))])
    try:
        yield True
    finally:
        _give_back(page, used); _hang(doc, page, head + _refs(doc, page))


@contextmanager
def adding(page: pymupdf.Page):
    """วาดเพิ่มทับหน้าหลายชิ้นติดกัน (ไม่อ่านเนื้อหน้าระหว่างนั้น): MuPDF นับ q/Q ของเนื้อเดิมทั้งหน้าครั้งเดียว ไม่ใช่ทุกชิ้น."""
    doc = page.parent
    if sum(len(doc.xref_stream(x) or b"") for x in page.get_contents()) < LEAST:
        yield
        return
    page.wrap_contents(); held = _refs(doc, page)
    _hang(doc, page, [])
    try:
        yield
    finally:
        _hang(doc, page, held + _refs(doc, page))


def shed(page: pymupdf.Page) -> None:
    """ทิ้งท่อนแรกที่ไม่มีข้อความเลย (สำเนาหน้าที่จะเหลือไว้แต่ข้อความ)."""
    cut = _split(page)
    if cut is not None:
        _hang(page.parent, page, cut[1] or [_obj(page.parent, new(page.parent, b" "))])
