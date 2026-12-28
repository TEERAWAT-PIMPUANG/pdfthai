"""ของที่ไม่ได้อยู่บนหน้า (สารบัญ ไฟล์แนบ ชั้น XMP ผังโครงสร้าง) ต้องอยู่ครบเมื่อจัดหน้า รวมไฟล์ แยกหน้า บันทึก
และหน้าที่ลบแล้วต้องไม่เหลือเนื้อหาซ่อนอยู่ในไฟล์.

ไลบรารีดูแลเฉพาะตัวหน้า: insert_pdf() ทิ้งสารบัญ/ไฟล์แนบ/สถานะชั้น, select() ทิ้งเกือบทุกอย่างในสารบบของไฟล์,
delete_pages() เอาหน้าออกจากผัง แต่ถ้ายังมีใครชี้มา (ช่องฟอร์ม จุดเปิดไฟล์ ผังโครงสร้าง) เนื้อหน้ายังถูกบันทึกไปด้วย.
"""
from __future__ import annotations

import contextlib
import re

import pymupdf

_M = pymupdf.mupdf
_REF = re.compile(r"(\d+) \d+ R\b")
_NAME = re.compile(rb"/([^\s/<>\[\](){}%]+)")


def _pdf(doc):
    return pymupdf._as_pdf_document(doc)


def _root(doc):
    return _M.pdf_dict_gets(_M.pdf_trailer(_pdf(doc)), "Root")


def _obj(doc, xref: int):
    return _M.pdf_new_indirect(_pdf(doc), xref, 0)


def _items(arr) -> list:
    return [_M.pdf_array_get(arr, i) for i in range(_M.pdf_array_len(arr))]


def annots(doc, page: int) -> list[int]:
    """เลขวัตถุทุกอันที่วางทับหน้า (page = เลขวัตถุของหน้า) — อ่านจากไฟล์ตรงๆ ไม่ผ่านตัวหน้า."""
    return [n for n in map(_M.pdf_to_num, _items(_M.pdf_dict_gets(_obj(doc, page), "Annots"))) if n]


def _loose_marks(doc, page: int) -> None:
    """คอมเมนต์/ลิงก์ที่เขียนเนื้อไว้ในรายการของหน้าเลย (ไม่มีเลขวัตถุ) หรือช่องว่างในรายการ: ทำให้ทุกอันมีเลข
    ไม่งั้นคำสั่งที่จัดรายการนี้ใหม่ทำของพวกนี้หาย."""
    pdf, obj = _pdf(doc), _obj(doc, page); marks = _items(_M.pdf_dict_gets(obj, "Annots"))
    if all(_M.pdf_to_num(m) and _M.pdf_is_dict(m) for m in marks):
        return
    new = _M.pdf_new_array(pdf, len(marks))
    for m in marks:
        if _M.pdf_is_dict(m):
            _M.pdf_array_push(new, m if _M.pdf_to_num(m) else _M.pdf_add_object(pdf, m))
    _M.pdf_dict_puts(obj, "Annots", new)


# ---------------------------------------------------------------- บันทึก
def own_marks(doc) -> None:
    """คอมเมนต์/ช่องฟอร์มเป็นของหน้าเดียว. ไม่มี /P บอกหน้า + เนื้อเหมือนกันสองหน้า = garbage>=3 ยุบเป็นชิ้นเดียว แก้หน้าหนึ่งอีกหน้าเปลี่ยนตาม.
    ใส่ /P ให้ครบ และแยกชิ้นที่ใช้ร่วมกันอยู่แล้ว (ลิงก์ใช้ร่วมกันได้: แก้ในโปรแกรมไม่ได้)."""
    seen = set()
    for i in range(doc.page_count):
        page = doc.page_xref(i); _loose_marks(doc, page); marks = annots(doc, page); new = list(marks)
        for k, x in enumerate(marks):
            kind = doc.xref_get_key(x, "Subtype")[1]
            if kind in ("null", "/Link"):
                continue
            if x in seen and kind not in ("/Widget", "/Popup"):
                new[k] = doc.get_new_xref(); doc.update_object(new[k], doc.xref_object(x)); doc.xref_set_key(new[k], "P", f"{page} 0 R")
            elif x not in seen and doc.xref_get_key(x, "P")[0] == "null":
                doc.xref_set_key(x, "P", f"{page} 0 R")
            seen.add(x)
        if new != marks:
            doc.xref_set_key(page, "Annots", "[" + " ".join(f"{x} 0 R" for x in new) + "]")


def join_contents(doc, many: int = 8) -> None:
    """หน้าที่เนื้อแตกเป็นหลายชิ้น (แก้หลายครั้ง): ต่อเป็นชิ้นเดียวตามสเปก ไม่แปลความ — ไฟล์เล็กลงและบันทึกเร็ว โดยข้อความไม่ขยับ."""
    for i in range(doc.page_count):
        page = doc.page_xref(i); kind, v = doc.xref_get_key(page, "Contents")
        if kind == "xref" and not doc.xref_is_stream(int(v.split()[0])):
            v = doc.xref_object(int(v.split()[0]), compressed=True)
        parts = [int(n) for n in _REF.findall(v)]
        if len(parts) > many:
            try:
                data = b"\n".join(doc.xref_stream(x) or b"" for x in parts)
            except Exception:
                continue                                              # ชิ้นที่เสีย: ปล่อยไว้ตามเดิม
            from .heavy import new
            x = new(doc, data)
            doc.xref_set_key(page, "Contents", f"{x} 0 R")


def _drop_usage(doc) -> None:
    """สิทธิ์พิเศษของ Adobe Reader (UR3) เป็นลายเซ็นที่ผูกกับไฟล์เดิมทั้งไฟล์: เขียนไฟล์ใหม่แล้วใช้ไม่ได้
    และ Reader จะเตือนพร้อมไม่ให้กรอกฟอร์มต่อ. เอาออก = เป็นฟอร์มธรรมดาที่กรอกได้."""
    perms = _M.pdf_dict_gets(_root(doc), "Perms")
    if _M.pdf_is_dict(perms) and any(_M.pdf_dict_gets(perms, k).m_internal for k in ("UR3", "UR")):
        _M.pdf_dict_dels(perms, "UR3"); _M.pdf_dict_dels(perms, "UR")
        if not _M.pdf_dict_len(perms):
            _M.pdf_dict_dels(_root(doc), "Perms")


def packed(doc, **kw) -> bytes:
    """ทั้งไฟล์สำหรับบันทึก ทิ้งของที่ไม่ใช้แล้ว. เขียนจากสำเนาเสมอ: tobytes(garbage=3/4) จัดเลขวัตถุใหม่ในเอกสารที่เปิดอยู่
    แต่ MuPDF ยังจำเลขเดิมของรูป/ฟอนต์ที่เคยใส่ (ล้างจาก Python ไม่ได้) — วางลายเซ็นเดิมหลังบันทึกจึงไม่สำเร็จ หรือได้รูปเปล่า."""
    for tidy in (own_marks, join_contents, _drop_usage):
        with contextlib.suppress(Exception):           # ไฟล์ที่มีส่วนเสีย: จัดระเบียบไม่ได้ก็ยังต้องบันทึกได้ (ผู้เรียกตรวจจำนวนหน้าจากผลจริง)
            tidy(doc)
    return pymupdf.open("pdf", doc.tobytes()).tobytes(garbage=4, deflate=True, **kw)


def resources(page):
    """ทะเบียนของที่หน้านี้ใช้ (ฟอนต์ รูป ลวดลาย): บางไฟล์เก็บไว้ที่ส่วนกลางให้ทุกหน้ายืม ไม่ได้อยู่ในตัวหน้า."""
    return _M.pdf_dict_gets_inheritable(_M.pdf_lookup_page_obj(_pdf(page.parent), page.number), "Resources")


def add_resource(page, kind: str, name: str, value: str) -> str:
    """เพิ่มของในทะเบียนของหน้านี้หน้าเดียว คืนชื่อที่ได้ (ชื่อถูกใช้แล้ว = เติมเลข). แก้ในสำเนา: ทะเบียนเดิมอาจใช้ร่วมหลายหน้า
    และถ้าหน้ายืมจากส่วนกลาง การสร้างทะเบียนใหม่เปล่าๆ ทำให้ฟอนต์ทั้งหน้าหาย."""
    doc = page.parent; pdf = _pdf(doc); obj = _M.pdf_lookup_page_obj(pdf, page.number); res = resources(page)
    res = _M.pdf_copy_dict(res) if _M.pdf_is_dict(res) else _M.pdf_new_dict(pdf, 2); old = _M.pdf_dict_gets(res, kind)
    part = _M.pdf_copy_dict(old) if _M.pdf_is_dict(old) else _M.pdf_new_dict(pdf, 2); free, n = name, 1
    while _M.pdf_dict_gets(part, free).m_internal:
        n += 1; free = f"{name}{n}"
    x = doc.get_new_xref(); doc.update_object(x, value)
    _M.pdf_dict_puts(part, free, _obj(doc, x)); _M.pdf_dict_puts(res, kind, part); _M.pdf_dict_puts(obj, "Resources", res)
    return free


def drop_patterns(page) -> None:
    """ลวดลายเติมพื้นที่ไม่มีอะไรใช้วาดแล้ว: เอาออกจากทะเบียนของหน้า (รูปข้างในไม่งั้นยังอยู่ในไฟล์หลังปิดทับ)."""
    import pikepdf
    old = _M.pdf_dict_gets(resources(page), "Pattern"); names = {_M.pdf_to_name(_M.pdf_dict_get_key(old, i)) for i in range(_M.pdf_dict_len(old))}
    now, stack, used, pdf = {}, [], set(), pikepdf.new()
    for operands, op in pikepdf.parse_content_stream(pikepdf.Stream(pdf, page.read_contents())) if names else ():
        op = str(op); v = str(operands[-1])[1:] if operands and isinstance(operands[-1], pikepdf.Name) else None
        if op == "q":
            stack.append(dict(now))
        elif op == "Q" and stack:
            now = stack.pop()
        elif op in ("scn", "SCN"):
            now[op] = v
        elif op in ("cs", "CS", "g", "G", "rg", "RG", "k", "K", "sc", "SC"):
            now.pop("scn" if op.islower() else "SCN", None)
        elif op in ("f", "F", "f*", "B", "B*", "b", "b*", "S", "s", "Tj", "TJ", "'", '"', "Do", "INLINE IMAGE"):
            used |= set(now.values())
    if names - used:
        res, new = _M.pdf_copy_dict(resources(page)), _M.pdf_copy_dict(old)
        for n in names - used:
            _M.pdf_dict_dels(new, n)
        _M.pdf_dict_puts(res, "Pattern", new); _M.pdf_dict_puts(_M.pdf_lookup_page_obj(_pdf(page.parent), page.number), "Resources", res)


def _page(doc, i: int):
    return _M.pdf_lookup_page_obj(_pdf(doc), i)


def own_register(page) -> None:
    """ให้หน้านี้มีทะเบียนของตัวเองก่อนใส่รูป/ข้อความเพิ่ม. หลังบันทึก (และในไฟล์จากหลายโปรแกรม) ทุกหน้าใช้ทะเบียนเดียวกัน:
    ใส่ลายเซ็นหน้า 2 = ลายเซ็นไปอยู่ในทะเบียนของทุกหน้า แยกหน้า 3 ออกไป หรือลบหน้า 2 แล้วรูปยังติดในไฟล์."""
    obj = _page(page.parent, page.number); mine, res = _M.pdf_dict_gets(obj, "Resources"), resources(page)
    if not _M.pdf_is_dict(res):
        return
    if _M.pdf_to_num(mine) or not _M.pdf_is_dict(mine):               # เป็นวัตถุแยก หรือยืมจากส่วนกลาง
        res = _M.pdf_copy_dict(res); _M.pdf_dict_puts(obj, "Resources", res)
    xo = _M.pdf_dict_gets(res, "XObject")
    if _M.pdf_to_num(xo):
        _M.pdf_dict_puts(res, "XObject", _M.pdf_copy_dict(xo))


def own_registers(doc) -> None:
    """ทะเบียนที่เก็บไว้ที่ผังหน้าส่วนกลาง (หน้ายืมใช้): ย้ายลงมาไว้ที่หน้า. ค้างไว้ที่ส่วนกลาง = รูปที่ลบ/ปิดทับแล้วยังอยู่ในไฟล์."""
    pdf, nodes = _pdf(doc), {}
    for i in range(doc.page_count):
        obj = _page(doc, i); o = _M.pdf_dict_gets(obj, "Parent"); had = _M.pdf_is_dict(_M.pdf_dict_gets(obj, "Resources"))
        for _deep in range(60):
            if not _M.pdf_is_dict(o):
                break
            res = _M.pdf_dict_gets(o, "Resources")
            if _M.pdf_is_dict(res):
                if not _M.pdf_to_num(res):
                    res = _M.pdf_add_object(pdf, res); _M.pdf_dict_puts(o, "Resources", res)
                if not had:
                    _M.pdf_dict_puts(obj, "Resources", res); had = True
                nodes[_M.pdf_to_num(o)] = o
            o = _M.pdf_dict_gets(o, "Parent")
    for o in nodes.values():
        _M.pdf_dict_dels(o, "Resources")


def sharers(doc, pages) -> list[int]:
    """เลขวัตถุของหน้าอื่นที่ใช้ทะเบียน (หรือรายการรูป) ร่วมกับ pages."""
    own_registers(doc)

    def marks(i):
        res = _M.pdf_dict_gets(_page(doc, i), "Resources"); xo = _M.pdf_dict_gets(res, "XObject")
        return {_M.pdf_to_num(res), _M.pdf_to_num(xo)} - {0} if _M.pdf_dict_len(xo) else set()
    pages = set(pages); used = set().union(*(marks(i) for i in pages)) if pages else set()
    return [doc.page_xref(i) for i in range(doc.page_count) if i not in pages and marks(i) & used] if used else []


def _values(o):
    return [_M.pdf_dict_get_val(o, i) for i in range(_M.pdf_dict_len(o))] if _M.pdf_is_dict(o) else []


def _borrowers(obj, res) -> list:
    """ชิ้นที่ไม่มีทะเบียนของตัวเองจึงใช้ชื่อจากทะเบียนของหน้า: ฟอร์มแบบเก่า (ซ้อนกันได้) ลวดลายเติมพื้น หน้าตาของตราประทับ/คอมเมนต์."""
    todo, seen, out = [], set(), []

    def inside(r):
        todo.extend(o for o in _values(_M.pdf_dict_gets(r, "XObject")) if _M.pdf_to_name(_M.pdf_dict_gets(o, "Subtype")) == "Form"); todo.extend(_values(_M.pdf_dict_gets(r, "Pattern")))
    inside(res)
    for a in _items(_M.pdf_dict_gets(obj, "Annots")):
        for o in _values(_M.pdf_dict_gets(a, "AP")):
            todo += [o] if _M.pdf_is_stream(o) else _values(o)        # /N เป็นภาพเดียว หรือแยกตามสถานะ (ช่องติ๊ก)
    while todo:
        o = todo.pop(); x = _M.pdf_to_num(o)
        if x in seen or not _M.pdf_is_stream(o):
            continue
        seen.add(x); r = _M.pdf_dict_gets(o, "Resources")
        if _M.pdf_is_dict(r):
            inside(r)
        else:
            out.append(o)
    return out


def inside_of(o) -> set[int]:
    """เลขวัตถุของรูป/ฟอร์มนี้และทุกชิ้นที่มันวาดต่อ."""
    todo, seen = [o], set()
    while todo:
        o = todo.pop(); x = _M.pdf_to_num(o)
        if x and x not in seen:
            seen.add(x); todo += _values(_M.pdf_dict_gets(_M.pdf_dict_gets(o, "Resources"), "XObject")) if _M.pdf_to_name(_M.pdf_dict_gets(o, "Subtype")) == "Form" else []
    return seen


def listing(doc, pages: list[int], nums: set[int]) -> list[int]:
    """หน้าและฟอร์มที่ไปถึงได้จาก pages (เลขวัตถุของหน้า) ที่ทะเบียนของมันมีรูปใน nums."""
    todo, seen, out = [_obj(doc, x) for x in pages], set(), []
    while todo:
        o = todo.pop(); x = _M.pdf_to_num(o)
        if x in seen:
            continue
        seen.add(x); kids = _values(_M.pdf_dict_gets(_M.pdf_dict_gets_inheritable(o, "Resources"), "XObject"))
        out += [x] if any(_M.pdf_to_num(k) in nums for k in kids) else []
        todo += [k for k in kids if _M.pdf_to_name(_M.pdf_dict_gets(k, "Subtype")) == "Form"]
    return out


def idle(doc, page: int) -> dict:
    """รูป/ฟอร์มที่อยู่ในทะเบียนของหน้าแต่หน้าไม่ได้วาด: {ชื่อ: วัตถุ} (page = เลขวัตถุของหน้า หรือของฟอร์ม). ไม่แน่ใจ = ไม่นับ."""
    obj = _obj(doc, page); res = _M.pdf_dict_gets_inheritable(obj, "Resources"); xo = _M.pdf_dict_gets(res, "XObject"); n = _M.pdf_dict_len(xo)
    fonts = _M.pdf_dict_gets(res, "Font"); fonts = [_M.pdf_dict_get_val(fonts, i) for i in range(_M.pdf_dict_len(fonts))]
    if not n or any(_M.pdf_to_name(_M.pdf_dict_gets(f, "Subtype")) == "Type3" and not _M.pdf_is_dict(_M.pdf_dict_gets(f, "Resources")) for f in fonts):
        return {}                                                     # ฟอนต์แบบวาดเองที่ยืมทะเบียนของหน้า: ไม่รู้ว่าใช้ชื่อไหน
    names = {_M.pdf_to_name(_M.pdf_dict_get_key(xo, i)): _M.pdf_dict_get_val(xo, i) for i in range(n)}
    text = lambda o: doc.xref_stream(_M.pdf_to_num(o)) or b"" if _M.pdf_to_num(o) and _M.pdf_is_stream(o) else b""
    c = obj if _M.pdf_to_name(_M.pdf_dict_gets(obj, "Subtype")) == "Form" else _M.pdf_dict_gets(obj, "Contents"); words = set()
    try:
        for t in [text(c)] if _M.pdf_is_stream(c) else map(text, _items(c)):
            words |= set(_NAME.findall(t))
        for o in _borrowers(obj, res):
            words |= set(_NAME.findall(text(o)))
    except Exception:
        return {}                                                     # อ่านเนื้อไม่ได้: ไม่เดา
    if any(b"#" in w for w in words):
        words |= {re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m[1], 16)]), w) for w in words}
    return {k: o for k, o in names.items() if k.encode("utf8", "surrogateescape") not in words}


def lean(doc, page: int) -> None:
    """เอารูป/ฟอร์มที่หน้านี้ไม่ได้วาดออกจากทะเบียนของหน้า (แก้ในสำเนาของหน้านี้ หน้าอื่นที่ใช้ร่วมไม่ถูกแตะ)."""
    gone = idle(doc, page)
    if not gone:
        return
    obj = _obj(doc, page); res = _M.pdf_copy_dict(_M.pdf_dict_gets_inheritable(obj, "Resources")); xo = _M.pdf_copy_dict(_M.pdf_dict_gets(res, "XObject"))
    for k in gone:
        _M.pdf_dict_dels(xo, k)
    _M.pdf_dict_puts(res, "XObject", xo); _M.pdf_dict_puts(obj, "Resources", res)


def unseen(doc) -> set[int]:
    """เลขวัตถุของรูป/ฟอร์มที่ยังอยู่ในไฟล์แต่ไม่มีหน้าไหนวาด (ปิดทับ ลบ หรือหน้าที่ใช้ถูกลบไปแล้ว)."""
    out, used = set(), set()
    for i in range(doc.page_count):
        x = doc.page_xref(i); left = idle(doc, x); xo = _M.pdf_dict_gets(_M.pdf_dict_gets_inheritable(_obj(doc, x), "Resources"), "XObject")
        out |= {_M.pdf_to_num(o) for o in left.values()}
        used |= {_M.pdf_to_num(_M.pdf_dict_get_val(xo, k)) for k in range(_M.pdf_dict_len(xo)) if _M.pdf_to_name(_M.pdf_dict_get_key(xo, k)) not in left}
    return out - used - {0}


def drop_images(page, names: set[str]) -> None:
    """รูป/ฟอร์มที่หน้านี้เลิกใช้แล้ว: เอาออกจากทะเบียนของหน้า ไม่งั้นรูปที่ลบยังซ่อนอยู่ในไฟล์ที่บันทึก.
    ทะเบียนอาจใช้ร่วมกับหน้าอื่น จึงแก้ในสำเนาของหน้านี้."""
    pdf = _pdf(page.parent); obj = _M.pdf_lookup_page_obj(pdf, page.number); res = resources(page)
    xo = _M.pdf_dict_gets(res, "XObject")
    kids = [_M.pdf_dict_get_val(xo, i) for i in range(_M.pdf_dict_len(xo))]
    if any(_M.pdf_to_name(_M.pdf_dict_gets(k, "Subtype")) == "Form" and not _M.pdf_is_dict(_M.pdf_dict_gets(k, "Resources")) for k in kids):
        return                                                        # ฟอร์มแบบเก่ายืมทะเบียนของหน้า: ไม่รู้ว่าใช้ชื่อไหน
    res, xo = _M.pdf_copy_dict(res), _M.pdf_copy_dict(xo)
    for n in names:
        _M.pdf_dict_dels(xo, n)
    _M.pdf_dict_puts(res, "XObject", xo); _M.pdf_dict_puts(obj, "Resources", res)


# ---------------------------------------------------------------- เรียงหน้า
def reorder(doc, order: list[int]) -> None:
    """เรียงหน้าใหม่โดยแก้เฉพาะผังหน้า: ของอื่นทั้งไฟล์ไม่ถูกแตะ. order ต้องมีทุกหน้า หน้าละครั้ง."""
    if sorted(order) != list(range(doc.page_count)):
        raise ValueError("order must hold every page once")
    pdf = _pdf(doc); pages = [_M.pdf_lookup_page_obj(pdf, i) for i in order]
    top = _M.pdf_dict_gets(_root(doc), "Pages"); kids = _M.pdf_new_array(pdf, len(pages))
    for p in pages:
        _M.pdf_flatten_inheritable_page_items(p)                      # ขนาด/ทรัพยากรที่รับมาจากโหนดเดิม
    for p in pages:
        _M.pdf_array_push(kids, p); _M.pdf_dict_puts(p, "Parent", top)
    _M.pdf_dict_puts(top, "Kids", kids); _M.pdf_dict_puts(top, "Count", _M.pdf_new_int(len(pages)))
    _M.ll_pdf_drop_page_tree(pdf.m_internal)                          # ผังที่ MuPDF จำไว้
    doc._reset_page_refs()


# ---------------------------------------------------------------- ลบหน้า
def footprint(doc, pages) -> dict[int, list[int]]:
    """ก่อนลบ: เลขวัตถุของหน้า -> เลขของคอมเมนต์/ช่องฟอร์มบนหน้านั้น."""
    return {x: annots(doc, x) for x in map(doc.page_xref, pages)}


def fix_labels(doc) -> None:
    """ป้ายเลขหน้า (i, ii, 1, 2 / A-1): ลบหน้าหมดช่วง ไลบรารีเหลือสองช่วงที่เริ่มหน้าเดียวกัน = ไฟล์ผิดรูปแบบ. ช่วงหลังคือของจริง."""
    old = _M.pdf_dict_getp(_root(doc), "PageLabels/Nums"); it = _items(old); by = {}
    for k, v in zip(it[::2], it[1::2]):
        by[_M.pdf_to_int(k)] = v
    by = {k: v for k, v in by.items() if k < doc.page_count}
    if len(by) * 2 != len(it):
        _put(doc, _M.pdf_dict_gets(_root(doc), "PageLabels"), "Nums", [o for k in sorted(by) for o in (_M.pdf_new_int(k), by[k])])


def wipe(doc, gone: dict[int, list[int]]) -> None:
    """หลังลบ: ล้างเนื้อของหน้าที่ลบ แม้ยังมีใครชี้มา. gone = footprint() ของหน้าที่ลบ."""
    fix_labels(doc)
    live = {doc.page_xref(i) for i in range(doc.page_count)}
    pages = {x for x in gone if x not in live}                        # หน้าเดียวกันอาจถูกใช้สองตำแหน่ง
    used = {n for x in live for n in annots(doc, x)}      # ลิงก์ที่เหมือนกันถูกใช้ร่วมหลายหน้าหลังบันทึก
    marks = {a for x in pages for a in gone[x]} - used
    if not pages:
        return
    _drop_fields(doc, marks)
    tree = _M.pdf_dict_gets(_root(doc), "StructTreeRoot")
    if not _M.pdf_is_indirect(tree):
        _untag(tree, pages)
    for x in range(1, doc.xref_length()):
        try:
            refs = {int(n) for n in re.findall(r"/Pg (\d+) \d+ R", doc.xref_object(x, compressed=True))}
        except Exception:
            continue
        if refs & pages:
            _untag(_obj(doc, x), pages)
    first = _REF.search(doc.xref_get_key(doc.pdf_catalog(), "OpenAction")[1] or "")
    if first and int(first[1]) in pages:
        doc.xref_set_key(doc.pdf_catalog(), "OpenAction", "null")
    for x in marks:
        doc.update_object(x, "<<>>")
    for x in pages:
        doc.update_object(x, "<</Type/Page>>")


def hidden_pages(doc) -> list[int]:
    """หน้าที่มีเนื้อหาแต่ไม่อยู่ในผังหน้า: มองไม่เห็นในโปรแกรมใด แต่กู้อ่านได้."""
    live = {doc.page_xref(i) for i in range(doc.page_count)}
    return [x for x in range(1, doc.xref_length()) if x not in live and doc.xref_get_key(x, "Type")[1] == "/Page" and doc.xref_get_key(x, "Contents")[0] != "null"]


def no_strays(doc, since: int) -> None:
    """หลังคัดลอกหน้าเข้ามา (since = จำนวนวัตถุก่อนคัดลอก): ช่องฟอร์มที่อยู่หลายหน้า หรือปุ่มที่ชี้ไปหน้าอื่น
    ลากหน้าที่**ไม่ได้เลือก**มาทั้งหน้าแบบซ่อนไว้ในไฟล์ — ล้างทิ้ง."""
    live = {doc.page_xref(i) for i in range(doc.page_count)}
    gone = {x: annots(doc, x) for x in range(max(since, 1), doc.xref_length()) if x not in live and doc.xref_get_key(x, "Type")[1] == "/Page"}
    if gone:
        for page in live:
            for x in annots(doc, page):      # ช่องบนหน้าจริงที่ชี้ไปสำเนาที่กำลังจะล้าง
                up = _REF.match(doc.xref_get_key(x, "P")[1] or "")
                if up and int(up[1]) in gone:
                    doc.xref_set_key(x, "P", f"{page} 0 R")
        wipe(doc, gone)


def _drop_fields(doc, marks: set[int]) -> None:
    form = _M.pdf_dict_gets(_root(doc), "AcroForm"); seen = set()

    def left(arr) -> list:
        return [f for f in _items(arr) if not dead(f)]

    def dead(f) -> bool:
        n = _M.pdf_to_num(f)
        if n in marks:
            return True
        kids = _M.pdf_dict_gets(f, "Kids")
        if n in seen or not _M.pdf_array_len(kids):
            return False
        seen.add(n); keep = left(kids)
        if len(keep) != _M.pdf_array_len(kids):
            if not keep:
                doc.update_object(n, "<<>>") if n else None
                return True
            _put(doc, f, "Kids", keep)
        return False
    for key in ("Fields", "CO"):
        arr = _M.pdf_dict_gets(form, key)
        if _M.pdf_array_len(arr):
            keep = left(arr)
            if len(keep) != _M.pdf_array_len(arr):
                _put(doc, form, key, keep)


def _put(doc, d, key: str, items: list) -> None:
    arr = _M.pdf_new_array(_pdf(doc), len(items))
    for o in items:
        _M.pdf_array_push(arr, o)
    _M.pdf_dict_puts(d, key, arr)


def _untag(o, pages: set[int]) -> None:
    """ผังโครงสร้าง (tagged PDF) เก็บคำของหน้าไว้ด้วย (ActualText/Alt): ล้างส่วนที่เป็นของหน้าที่ลบ โหนดลูกของหน้าอื่นอยู่ครบ."""
    if not _M.pdf_is_dict(o):
        return
    mine = _M.pdf_to_num(_M.pdf_dict_gets(o, "Pg")) in pages
    if mine:
        for k in ("Pg", "ActualText", "Alt", "E", "T"):
            _M.pdf_dict_dels(o, k)
    kids = _M.pdf_dict_gets(o, "K"); many = _M.pdf_is_array(kids); keep = []
    for k in _items(kids) if many else [kids]:
        if _M.pdf_is_int(k):
            ok = not mine
        elif _M.pdf_is_dict(k) and _M.pdf_to_name(_M.pdf_dict_gets(k, "Type")) in ("MCR", "OBJR"):
            pg = _M.pdf_to_num(_M.pdf_dict_gets(k, "Pg")); ok = pg not in pages if pg else not mine
        else:
            ok = _M.pdf_is_dict(k)
            if ok and not _M.pdf_is_indirect(k):
                _untag(k, pages)
        if ok:
            keep.append(k)
    if many:
        for i in reversed(range(_M.pdf_array_len(kids))):
            _M.pdf_array_delete(kids, i)
        for k in keep:
            _M.pdf_array_push(kids, k)
    elif not keep:
        _M.pdf_dict_dels(o, "K")


# ---------------------------------------------------------------- ชั้น (layers)
def _ocgs(o, out: dict, seen: set, depth=0) -> None:
    """ชั้นทั้งหมดที่ใช้ในวัตถุ (หน้า รูป ฟอร์ม คอมเมนต์): เลขวัตถุ -> วัตถุ."""
    n = _M.pdf_to_num(o)
    if depth > 12 or n and n in seen:
        return
    seen.add(n)

    def note(c):
        kind = _M.pdf_to_name(_M.pdf_dict_gets(c, "Type"))
        if kind == "OCG" and _M.pdf_to_num(c):
            out[_M.pdf_to_num(c)] = c
        elif kind == "OCMD":
            g = _M.pdf_dict_gets(c, "OCGs")
            for x in _items(g) if _M.pdf_is_array(g) else [g]:
                note(x)
    note(_M.pdf_dict_gets(o, "OC")); res = _M.pdf_dict_gets(o, "Resources")
    for key in ("Properties", "XObject", "Pattern"):
        d = _M.pdf_dict_gets(res, key)
        for i in range(_M.pdf_dict_len(d)):
            v = _M.pdf_dict_get_val(d, i)
            note(v) if key == "Properties" else _ocgs(v, out, seen, depth + 1)
    for a in _items(_M.pdf_dict_gets(o, "Annots")):
        note(_M.pdf_dict_gets(a, "OC")); ap = _M.pdf_dict_getp(a, "AP/N")
        if _M.pdf_is_stream(ap):
            _ocgs(ap, out, seen, depth + 1)


def bring_layers(dst, src, first: int, n: int) -> None:
    """หน้า first..first+n-1 ใน dst เพิ่งมาจาก src: ชั้นที่ src ซ่อนไว้ต้องยังซ่อน (ไม่ขึ้นทะเบียน = แสดงทุกชั้น)."""
    have = src.get_ocgs() if src.is_pdf else {}
    if not have:
        return
    shown = {v["name"] for v in have.values() if v["on"]}; pdf, out = _pdf(dst), {}
    for i in range(first, first + n):
        _ocgs(_M.pdf_lookup_page_obj(pdf, i), out, set())
    root = _root(dst); known = {_M.pdf_to_num(o) for o in _items(_M.pdf_dict_getp(root, "OCProperties/OCGs"))}
    new = {x: o for x, o in out.items() if x not in known}
    if not new:
        return

    def sub(d, key, make):
        v = _M.pdf_dict_gets(d, key)
        if not (_M.pdf_is_dict(v) or _M.pdf_is_array(v)):
            v = make(pdf, 4); _M.pdf_dict_puts(d, key, v)
        return v
    props = sub(root, "OCProperties", _M.pdf_new_dict); d = sub(props, "D", _M.pdf_new_dict)
    for x, o in new.items():
        on = _M.pdf_to_text_string(_M.pdf_dict_gets(o, "Name")) in shown
        for where in (sub(props, "OCGs", _M.pdf_new_array), sub(d, "Order", _M.pdf_new_array), sub(d, "ON" if on else "OFF", _M.pdf_new_array)):
            _M.pdf_array_push(where, _obj(dst, x))
    # MuPDF จำสถานะชั้นไว้ตอนเปิด ไม่อ่านใหม่ = บนจอเห็นชั้นที่ซ่อน. ห้ามใช้ ll_pdf_drop_ocg(): มันคืนหน่วยความจำแต่ไม่ล้างตัวชี้ โปรแกรมล้ม
    pdf.m_internal.ocg = None
    _M.ll_pdf_read_ocg(pdf.m_internal)


# ---------------------------------------------------------------- รวมไฟล์: สารบัญ และไฟล์แนบ
def goal(doc, xref: int, names: dict, at: dict[int, int]) -> tuple[int, str, bool]:
    """ปลายทางในไฟล์เดียวกันของลิงก์/หัวข้อสารบัญ: (หน้า หรือ -1, ตำแหน่ง เช่น '/XYZ 50 500 0', ชี้ด้วยชื่อไหม).
    อ่านค่าดิบในไฟล์ ไม่แปลงพิกัด (หน้าหมุน/ครอปจึงไม่คลาด). names = resolve_names(), at = เลขวัตถุของหน้า -> หน้า."""
    for key in ("Dest", "A/D"):
        kind, v = doc.xref_get_key(xref, key)
        if kind == "null" or key == "A/D" and doc.xref_get_key(xref, "A/S")[1] != "/GoTo":
            continue
        if kind == "xref":
            v = doc.xref_object(int(v.split()[0]), compressed=True); kind = "array" if v.startswith("[") else ""
        if kind == "array":
            m = re.match(r"\[\s*(\d+)( \d+ R)?\s*(/.*)?\]$", v, re.S)
            return ((at.get(int(m[1]), -1) if m[2] else int(m[1])), m[3] or "/Fit", False) if m else (-1, "", False)
        to = names.get(v.lstrip("/") if kind == "name" else v)
        if to and to.get("page", -1) >= 0:
            return to["page"], f"/XYZ {to['to'][0]:g} {to['to'][1]:g} {to.get('zoom') or 0:g}" if to.get("to") else to.get("dest") or "/Fit", True
    return -1, "", False


def _pages(doc) -> dict[int, int]:
    return {doc.page_xref(i): i for i in range(doc.page_count)}


def bring_look(dst, src, where: dict[int, int]) -> None:
    """ค่าของหน้าที่ insert_pdf() ทิ้ง: /Group (วิธีผสมสีของส่วนโปร่งใส: หาย = เงา/ภาพซ้อนสีเพี้ยน), /Tabs (ลำดับช่องฟอร์ม), เวลา/การเปลี่ยนหน้า."""
    if not src.is_pdf:
        return
    pdf, done = _pdf(dst), {}      # โพรไฟล์สีใหญ่และใช้ร่วมกันทุกหน้า คัดลอกครั้งเดียวต่อหนึ่งวัตถุ
    memo = _M.pdf_new_graft_map(pdf)
    for i, k in where.items():
        old, new = _obj(src, src.page_xref(i)), _obj(dst, dst.page_xref(k))
        for key in ("Group", "Tabs", "Dur", "Trans"):
            v = _M.pdf_dict_gets(old, key)
            if v.m_internal and not _M.pdf_dict_gets(new, key).m_internal:
                x = _M.pdf_to_num(v)
                if not x or x not in done:
                    done[x] = _M.pdf_graft_mapped_object(memo, v)
                _M.pdf_dict_puts(new, key, done[x])


def bring_notes(dst, src, where: dict[int, int]) -> None:
    """คอมเมนต์ทุกชิ้นของหน้าที่คัดลอกมา. insert_pdf() ข้ามชิ้นที่ตอบชิ้นอื่น (/IRT: คำตอบ, สถานะรีวิว, ครึ่งหนึ่งของ 'แทนที่ข้อความ'
    จาก Acrobat) โดยไม่บอก และลบ /P กับ /Popup ออกจากไฟล์ต้นทางที่เปิดอยู่."""
    if not src.is_pdf:
        return
    pdf = _pdf(dst); memo = _M.pdf_new_graft_map(pdf)
    for i, k in where.items():
        new, page = {}, dst.page_xref(k)
        for x in annots(src, src.page_xref(i)):
            if src.xref_get_key(x, "Subtype")[1] in ("null", "/Link", "/Widget"):
                continue
            o = _M.pdf_copy_dict(_obj(src, x))
            for key in ("P", "Popup", "IRT", "Parent", "StructParent"):      # ชี้ไปหน้า/ชิ้นอื่น: คัดลอกตาม = ลากทั้งไฟล์มาด้วย ใส่ใหม่ข้างล่าง
                _M.pdf_dict_dels(o, key)
            new[x] = _M.pdf_to_num(_M.pdf_add_object(pdf, _M.pdf_graft_mapped_object(memo, o)))
        for x, n in new.items():
            dst.xref_set_key(n, "P", f"{page} 0 R")
            for key in ("Popup", "IRT", "Parent"):
                to = _M.pdf_to_num(_M.pdf_dict_gets(_obj(src, x), key))
                if to in new:
                    dst.xref_set_key(n, key, f"{new[to]} 0 R")
        if new:
            dst.xref_set_key(page, "Annots", "[" + " ".join(f"{n} 0 R" for n in [*new.values(), *annots(dst, page)]) + "]")


def bring_links(dst, src, where: dict[int, int]) -> None:
    """ลิงก์ทุกอันของหน้าที่คัดลอกมา (insert_pdf() ทิ้งปลายทางแบบชื่อ และแปลงตำแหน่งผิดบนหน้าที่หมุน/ครอป).
    where = หน้าใน src -> หน้าใน dst. ลิงก์ไปหน้าที่ไม่ได้มาด้วยและลิงก์สคริปต์ไม่ตามมา."""
    if not src.is_pdf:
        return
    pdf, names, at = _pdf(dst), None, _pages(src)
    for i, k in where.items():
        add = []
        for x in annots(src, src.page_xref(i)):
            if src.xref_get_key(x, "Subtype")[1] != "/Link":
                continue
            names = src.resolve_names() if names is None else names
            to, pos, _named = goal(src, x, names, at); act = src.xref_get_key(x, "A/S")[1]
            if to not in where and (to >= 0 or act not in ("/URI", "/GoToR", "/GoToE", "/Launch", "/Named")):
                continue
            look = "".join(f"/{key} {v}" for key in ("Rect", "QuadPoints", "Border", "BS", "C", "H", "F") for kind, v in [src.xref_get_key(x, key)] if kind not in ("null", "xref"))
            new = dst.get_new_xref(); add.append(new)
            dst.update_object(new, f"<</Type/Annot/Subtype/Link{look}" + (f"/Dest[{dst.page_xref(where[to])} 0 R{pos}]>>" if to in where else ">>"))
            if to not in where:
                a = _M.pdf_copy_dict(_M.pdf_dict_gets(_obj(src, x), "A")); _M.pdf_dict_dels(a, "Next")
                _M.pdf_dict_puts(_obj(dst, new), "A", _M.pdf_graft_object(pdf, a))
        if add:
            p = dst.page_xref(k)
            dst.xref_set_key(p, "Annots", "[" + " ".join(f"{n} 0 R" for n in add + annots(dst, p)) + "]")


def bring_outline(dst, src, first: int) -> int:
    """ต่อสารบัญของ src ท้ายสารบัญเดิมของ dst (ของเดิมไม่ถูกแตะ). first = หน้าแรกของ src ใน dst."""
    toc = src.get_toc(simple=False)
    if not toc:
        return 0
    names, at = src.resolve_names(), _pages(src); cat = dst.pdf_catalog(); m = _REF.match(dst.xref_get_key(cat, "Outlines")[1] or "")
    top = int(m[1]) if m else dst.get_new_xref()
    if not m:
        dst.update_object(top, "<</Type/Outlines>>"); dst.xref_set_key(cat, "Outlines", f"{top} 0 R")
    ids = [dst.get_new_xref() for _ in toc]; up = [(0, top)]; tree: dict[int, list[int]] = {top: []}; parent = {}
    for x, (lvl, *_r) in zip(ids, toc):
        while up[-1][0] >= lvl:
            up.pop()
        parent[x] = up[-1][1]; tree[parent[x]].append(x); tree[x] = []; up.append((lvl, x))
    shut = {x for x, t in zip(ids, toc) if t[3].get("collapse")}
    seen = lambda x: sum(1 + (0 if k in shut else seen(k)) for k in tree[x])      # หัวข้อย่อยที่กางอยู่
    ref = lambda key, x: f"/{key} {x} 0 R" if x else ""
    end = _M.pdf_to_num(_M.pdf_dict_gets(_obj(dst, top), "Last"))
    for x, (_lvl, title, page, d) in zip(ids, toc):
        to, pos, _named = goal(src, d["xref"], names, at)
        near = tree[parent[x]]; i = near.index(x); kids = tree[x]
        if to >= 0 or 0 < page <= src.page_count:                     # to = -1 แต่ MuPDF รู้หน้า: ปลายทางเขียนแบบแปลก
            go = f"/Dest[{dst.page_xref(first + (to if 0 <= to < src.page_count else page - 1))} 0 R{pos or '/Fit'}]"
        else:
            go = pymupdf.utils.getDestStr(0, d) if d.get("kind") in (pymupdf.LINK_URI, pymupdf.LINK_LAUNCH) else ""
        look = (f"/C[{' '.join(f'{c:g}' for c in d['color'])}]" if d.get("color") else "") + (f"/F {bool(d.get('italic')) + 2 * bool(d.get('bold'))}" if d.get("italic") or d.get("bold") else "")
        n = seen(x)
        dst.update_object(x, f"<</Title{pymupdf.get_pdf_str(title)}{ref('Parent', parent[x])}{ref('Prev', near[i - 1] if i else end if parent[x] == top else 0)}{ref('Next', near[i + 1] if i + 1 < len(near) else 0)}"
                          + (f"{ref('First', kids[0])}{ref('Last', kids[-1])}/Count {-n if x in shut else n}" if kids else "") + f"{go}{look}>>")
    new = tree[top]
    if end:
        dst.xref_set_key(end, "Next", f"{new[0]} 0 R")
    else:
        dst.xref_set_key(top, "First", f"{new[0]} 0 R")
    dst.xref_set_key(top, "Last", f"{new[-1]} 0 R")
    dst.xref_set_key(top, "Count", str(max(_M.pdf_to_int(_M.pdf_dict_gets(_obj(dst, top), "Count")), 0) + seen(top)))
    dst.init_doc()
    return len(toc)


def attached(doc) -> list:
    """[(ชื่อ, วัตถุ filespec)] ทุกไฟล์แนบ รวมแบบที่แบ่งเป็นกิ่ง (/Kids) ซึ่ง embfile_names() มองไม่เห็น."""
    out, seen = [], set()

    def walk(o, depth=0):
        n = _M.pdf_to_num(o)
        if depth > 20 or n and n in seen:
            return
        seen.add(n); it = _items(_M.pdf_dict_gets(o, "Names"))
        out.extend((_M.pdf_to_text_string(k), v) for k, v in zip(it[::2], it[1::2]))
        for k in _items(_M.pdf_dict_gets(o, "Kids")):
            walk(k, depth + 1)
    walk(_M.pdf_dict_getp(_root(doc), "Names/EmbeddedFiles"))
    return out


def _raw(name: str) -> bytes:
    """ไบต์ที่ใช้เรียงลำดับในผังชื่อ (สเปกบังคับให้เรียง ไม่เรียง = บางโปรแกรมหาไฟล์แนบไม่เจอ)."""
    return name.encode() if name.isascii() else b"\xfe\xff" + name.encode("utf-16-be")


def bring_files(dst, src) -> int:
    """ไฟล์แนบของ src มาด้วยทุกไฟล์ พร้อมคำอธิบายและวันที่. ชื่อซ้ำ = เติม (2)."""
    new = attached(src)
    if not new:
        return 0
    pdf, all_ = _pdf(dst), attached(dst); have = {n for n, _ in all_}
    for name, spec in new:
        spec, to, k = _M.pdf_graft_object(pdf, spec), name, 1
        while to in have:
            k += 1; stem, dot, ext = name.rpartition("."); to = f"{stem} ({k}).{ext}" if dot else f"{name} ({k})"
        if to != name:
            for key in ("F", "UF"):
                _M.pdf_dict_puts(spec, key, _M.pdf_new_text_string(to))
        have.add(to); all_.append((to, spec))
    root = _root(dst); names = _M.pdf_dict_gets(root, "Names")
    if not _M.pdf_is_dict(names):
        names = _M.pdf_new_dict(pdf, 2); _M.pdf_dict_puts(root, "Names", names)
    tree = _M.pdf_new_dict(pdf, 1); _M.pdf_dict_puts(names, "EmbeddedFiles", tree)
    _put(dst, tree, "Names", [o for n, spec in sorted(all_, key=lambda t: _raw(t[0])) for o in (_M.pdf_new_text_string(n), spec)])
    return len(new)
