"""ข้อความสำรองที่ฝังคู่กับเนื้อหน้า (ActualText = คำจริงของตัวหนังสือ, Alt = คำบรรยายรูป, E = คำเต็มของตัวย่อ).

Word, Chrome, InDesign ใส่ไว้ให้โปรแกรมอื่นคัดลอก/อ่านออกเสียงได้ถูก (ภาษาไทยใช้บ่อย). apply_redactions() ลบตัวหนังสือแต่ทิ้งคำพวกนี้ไว้:
ปิดทับข้อมูลลับแล้วคำเดิมยังอยู่ในไฟล์ และแก้ข้อความแล้วโปรแกรมอื่นยังเห็นคำเก่า -> ช่วงไหนเนื้อหายไปบางส่วน คำสำรองของช่วงนั้นต้องหายด้วย."""
from __future__ import annotations

import re
from contextlib import contextmanager
from difflib import SequenceMatcher

import pymupdf

from .keepall import _M, _items, _obj, _root, resources

_KEYS = ("ActualText", "Alt", "E")
_HAS = re.compile(rb"/(ActualText|Alt|E)\b")
_DRAW = {"m", "l", "c", "v", "y", "re", "h", "sh"}


def _elem(doc, owner, mcid: int):
    """ส่วนในผังโครงสร้าง (tagged PDF) ที่เป็นเจ้าของเนื้อช่วงนี้."""
    n = _M.pdf_dict_gets(owner, "StructParents"); tree = _M.pdf_dict_getp(_root(doc), "StructTreeRoot/ParentTree")
    if mcid < 0 or not _M.pdf_is_int(n) or not _M.pdf_is_dict(tree):
        return None
    o = _M.pdf_array_get(_M.pdf_lookup_number(tree, _M.pdf_to_int(n)), mcid)
    return o if _M.pdf_is_dict(o) else None


def _up(o):
    """ตัวมันเองและทุกชั้นที่ครอบอยู่."""
    for _ in range(60):
        if not _M.pdf_is_dict(o) or _M.pdf_to_name(_M.pdf_dict_gets(o, "Type")) == "StructTreeRoot":
            return
        yield o
        o = _M.pdf_dict_gets(o, "P")


def _has(o) -> bool:
    return any(_M.pdf_dict_gets(o, k).m_internal for k in _KEYS)


def _needed(page) -> bool:
    doc, res = page.parent, resources(page); obj = _obj(doc, page.xref); raw = page.read_contents()
    if b"BDC" in raw:
        props, n = _M.pdf_dict_gets(res, "Properties"), _M.pdf_dict_gets(obj, "StructParents")
        if _HAS.search(raw) or any(_has(_M.pdf_dict_get_val(props, i)) for i in range(_M.pdf_dict_len(props))):
            return True
        if _M.pdf_is_int(n) and any(_has(q) for o in _items(_M.pdf_lookup_number(_M.pdf_dict_getp(_root(doc), "StructTreeRoot/ParentTree"), _M.pdf_to_int(n))) for q in _up(o)):
            return True
    return any(b"BDC" in (doc.xref_stream(t[0]) or b"") for t in doc.get_page_xobjects(page.number))


def _tally(page) -> list[dict]:
    """ช่วงที่มีป้ายกำกับ (BDC … EMC) ทุกช่วงตามลำดับที่วาด รวมในฟอร์ม พร้อม 'ปริมาณ' เนื้อข้างใน."""
    import pikepdf
    doc, out, pdf = page.parent, [], pikepdf.new()

    def walk(x, raw, res, owner, inside, deep):
        stack = []
        for i, (operands, op) in enumerate(pikepdf.parse_content_stream(pikepdf.Stream(pdf, raw))):
            name = str(op); add = None
            if name == "BMC":
                stack.append(None)
            elif name == "BDC":
                d, prop = operands[1], None
                if isinstance(d, pikepdf.Name):
                    prop = _M.pdf_dict_gets(_M.pdf_dict_gets(res, "Properties"), str(d)[1:])
                    mcid, text = (_M.pdf_to_int(_M.pdf_dict_gets(prop, "MCID")) if _M.pdf_dict_gets(prop, "MCID").m_internal else -1), _has(prop)
                else:
                    mcid, text = int(d.get("/MCID", -1)), any("/" + k in d for k in _KEYS)
                key = str(operands[0]), mcid, _M.pdf_to_num(prop) if prop is not None else tuple(bytes(d["/" + k]) for k in _KEYS if isinstance(d.get("/" + k), pikepdf.String))
                e = {"key": key, "at": (x, i), "prop": prop if text else None, "text": text, "elem": _elem(doc, owner, mcid), "body": []}
                out.append(e); stack.append(e)
            elif name == "EMC":
                stack.pop() if stack else None
            elif name in ("Tj", "TJ", "'", '"'):
                last = operands[-1]; add = ("t", sum(len(bytes(s)) for s in (last if isinstance(last, pikepdf.Array) else [last]) if isinstance(s, pikepdf.String)))
            elif name in _DRAW or name == "INLINE IMAGE":
                add = ("d", 1)
            elif name == "Do":
                o = _M.pdf_dict_gets(_M.pdf_dict_gets(res, "XObject"), str(operands[0])[1:]); n = _M.pdf_to_num(o)
                if _M.pdf_to_name(_M.pdf_dict_gets(o, "Subtype")) == "Form":
                    own = _M.pdf_dict_gets(o, "Resources")
                    if deep < 12 and n:
                        walk(n, doc.xref_stream(n) or b"", own if _M.pdf_is_dict(own) else res, o, inside + [e for e in stack if e], deep + 1)
                else:
                    add = ("i", n)              # รูปที่ถูกลบบางส่วนได้เลขวัตถุใหม่
            if add and add[1]:
                for e in [*inside, *(e for e in stack if e)]:
                    e["body"].append(add)
    walk(0, page.read_contents(), resources(page), _obj(doc, page.xref), [], 0)
    for e in out:
        e["body"] = sum(n for k, n in e["body"] if k == "t"), sum(n for k, n in e["body"] if k == "d"), [n for k, n in e["body"] if k == "i"]
    return out


def _forget(page, spans: list[dict]) -> None:
    import pikepdf
    doc, streams, pdf = page.parent, {}, pikepdf.new()      # pdf ต้องอยู่จนเขียนเสร็จ (คำสั่งข้างในยืมจากมัน)
    for e in spans:
        if e["prop"] is not None:
            for k in _KEYS:
                _M.pdf_dict_dels(e["prop"], k)
        elif e["text"] and e["at"]:
            streams.setdefault(e["at"][0], set()).add(e["at"][1])
        for n, o in enumerate(_up(e["elem"]) if e["elem"] is not None else ()):
            for k in (*_KEYS, "T") if not n else _KEYS:
                _M.pdf_dict_dels(o, k)
    for x, places in streams.items():
        ops = list(pikepdf.parse_content_stream(pikepdf.Stream(pdf, doc.xref_stream(x) if x else page.read_contents())))
        for i in places:
            for k in _KEYS:
                if "/" + k in ops[i][0][1]:
                    del ops[i][0][1]["/" + k]
        data = pikepdf.unparse_content_stream(ops)
        if not x:
            x = doc.get_new_xref(); doc.update_object(x, "<<>>"); doc.update_stream(x, data); page.set_contents(x)
        else:
            doc.update_stream(x, data)


@contextmanager
def in_step(page: pymupdf.Page):
    """ครอบคำสั่งที่ลบเนื้อหน้า: ช่วงที่เนื้อเปลี่ยน คำสำรองหายไปด้วย ช่วงอื่นอยู่ครบ."""
    was = _tally(page) if _needed(page) else None
    yield
    if was is not None:
        now, gone = _tally(page), []
        for kind, i, j, k, n in SequenceMatcher(None, [e["key"] for e in was], [e["key"] for e in now], autojunk=False).get_opcodes():
            if kind == "equal":
                gone += [b for a, b in zip(was[i:j], now[k:n]) if a["body"] != b["body"]]
            else:                           # ช่วงที่หายไปทั้งช่วง: คำสำรองยังค้างในผังโครงสร้าง
                gone += [{**e, "at": None} for e in was[i:j]] + now[k:n]
        _forget(page, gone)
