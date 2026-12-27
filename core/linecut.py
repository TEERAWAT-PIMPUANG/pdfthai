"""ตัดเส้นที่อยู่ใต้กรอบดำออกจากไฟล์ (ลายเซ็นที่วาดเป็นเส้น บาร์โค้ด รูปวาด).

apply_redactions() ลบเส้นเฉพาะเมื่อ "กรอบของเส้น" อยู่ในกรอบดำทั้งเส้น แต่มันเผื่อขอบเส้นไว้ 10 เท่าของความหนา (ปลายแหลมของมุมหัก)
-> ลายเซ็นที่ลากกรอบคลุมหมดแล้วยังอยู่ในไฟล์ครบทุกเส้น และเส้นที่ยื่นออกนอกกรอบอยู่ทั้งเส้น.
ที่นี่ตัดตามรูปจริง: ส่วนใต้กรอบหาย ส่วนนอกกรอบอยู่ที่เดิม. รูปทึบ (f) ที่ยื่นออกนอกกรอบตัดไม่ได้ ปล่อยไว้ให้ผู้เรียกเตือน."""
from __future__ import annotations

import pymupdf

from .keepall import _M, _obj, resources

_FINE = 0.25                   # ละเอียดของรอยตัด (หน่วยบนหน้า)
_STROKE, _FILL = {"S", "s"}, {"f", "F", "f*"}
_PAINT = _STROKE | _FILL | {"B", "B*", "b", "b*", "n"}


def _mul(a, b):
    return (a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3], a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3],
            a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5])


def _box(pts, m):
    q = [(x * m[0] + y * m[2] + m[4], x * m[1] + y * m[3] + m[5]) for x, y in pts]
    return min(x for x, _ in q), min(y for _, y in q), max(x for x, _ in q), max(y for _, y in q)


def _touch(b, r) -> bool:
    return b[0] < r[2] and b[2] > r[0] and b[1] < r[3] and b[3] > r[1]


def _inside(b, r) -> bool:
    return b[0] >= r[0] and b[2] <= r[2] and b[1] >= r[1] and b[3] <= r[3]


def _halves(p):
    mid = lambda a, b: ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    if len(p) == 2:
        c = mid(*p); return (p[0], c), (c, p[1])
    a, b, c = mid(p[0], p[1]), mid(p[1], p[2]), mid(p[2], p[3]); d, e = mid(a, b), mid(b, c); f = mid(d, e)
    return (p[0], a, d, f), (f, e, c, p[3])


def _outside(p, m, r) -> list:
    """ส่วนของเส้น p ที่อยู่นอกกรอบ r."""
    b = _box(p, m)
    if not _touch(b, r):
        return [p]
    if _inside(b, r) or max(b[2] - b[0], b[3] - b[1]) < _FINE:
        return []
    x, y = _halves(p)
    x, y = _outside(x, m, r), _outside(y, m, r)
    return [p] if len(x) == len(y) == 1 and x[0][0] == p[0] and y[0][-1] == p[-1] and x[0][-1] == y[0][0] else x + y


def _subpaths(ops):
    """คำสั่งสร้างเส้น -> [[ส่วนย่อย], ปิดไหม] หรือ None ถ้าอ่านไม่ออก."""
    out, at, start = [], None, None
    for operands, name in ops:
        v = [float(x) for x in operands]
        if name == "m":
            at = start = (v[0], v[1]); out.append([[], False])
        elif name == "re":
            x, y, w, h = v; c = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
            out.append([[(c[i], c[(i + 1) % 4]) for i in range(4)], True]); at = start = c[0]
        elif at is None:
            return None
        elif name == "h":
            if at != start:
                out[-1][0].append((at, start))
            out[-1][1] = True; at = start
        else:
            if out[-1][1]:                       # ต่อจากรูปที่ปิดแล้ว
                out.append([[], False])
            if name == "l":
                seg = (at, (v[0], v[1]))
            elif name == "c":
                seg = (at, (v[0], v[1]), (v[2], v[3]), (v[4], v[5]))
            elif name == "v":
                seg = (at, at, (v[0], v[1]), (v[2], v[3]))
            else:
                seg = (at, (v[0], v[1]), (v[2], v[3]), (v[2], v[3]))
            out[-1][0].append(seg); at = seg[-1]
    return out


def _straight(seg, m) -> bool:
    b = _box(seg, m)
    return min(b[2] - b[0], b[3] - b[1]) < 0.5


def _drop_lines(subs, how: str, m, r):
    """เส้นตาราง/พื้นช่องหลายชิ้นในคำสั่งวาดเดียว: เอาชิ้นที่อยู่ในกรอบทั้งชิ้นออก ชิ้นอื่น (รวมเส้นที่พาดผ่าน) อยู่ที่เดิม."""
    out, gone = [], False
    for sub, closed in subs:
        stay = [not _inside(_box(s, m), r) for s in sub] if how in _STROKE else [any(not _inside(_box(s, m), r) for s in sub)] * len(sub)
        gone = gone or not all(stay); at = None
        for s, ok in zip(sub, stay):
            if ok:
                out += ([(s[0], "m")] if s[0] != at else []) + [(tuple(v for q in s[1:] for v in q), "l" if len(s) == 2 else "c")]
                at = s[-1]
        if closed and all(stay) and sub:
            out.append(((), "h"))
    return out + [((), how)] if gone else None


def _path(ops, how: str, m, r, lines: bool = False):
    """เส้นหนึ่งชุด (จนถึงคำสั่งวาด) -> คำสั่งใหม่, หรือ None = ไม่ต้องแก้. lines = เอาเส้นตรงที่อยู่ในกรอบออกจากชุดด้วย (ย้ายเนื้อหาทั้งแถบ)."""
    subs = _subpaths(ops)
    segs = [s for sub, _c in subs or () for s in sub]
    if not segs or not any(_touch((b := _box(s, m)), (r[0] - 0.01, r[1] - 0.01, r[2] + 0.01, r[3] + 0.01)) or _inside(b, r) for s in segs):
        return None
    if not any(_outside(s, m, r) for s in segs):
        return []                                # อยู่ใต้กรอบทั้งชุด (วัดจากเส้นจริง ไม่ใช่จุดบังคับโค้ง): เอาออกทั้งชุด
    if lines and how in ("S", "f", "F", "f*") and (how != "S" or all(_straight(s, m) for s in segs)):
        return _drop_lines(subs, how, m, r)
    if how not in _STROKE:
        return None
    if all(_straight(s, m) for s in segs):       # เส้นตาราง/กรอบที่พาดผ่าน ไม่ใช่ข้อมูล
        return None
    out = []
    for sub, closed in subs:
        if how == "s" and sub is subs[-1][0] and not closed:      # s = ปิดเฉพาะเส้นสุดท้าย
            closed = True; sub = [*sub, (sub[-1][-1], sub[0][0])] if sub and sub[-1][-1] != sub[0][0] else sub
        keep = [_outside(s, m, r) for s in sub]
        if all(k == [s] for k, s in zip(keep, sub)):
            keep, whole = sub, True
        else:
            keep, whole = [p for k in keep for p in k], False
        if closed and not whole:                 # เริ่มหลังรอยตัด: มุมที่จุดเริ่มเดิมยังต่อกัน
            gap = next((i for i, p in enumerate(keep) if p[0] != keep[i - 1][-1]), 0); keep = keep[gap:] + keep[:gap]
        at = None
        for p in keep:
            if p[0] != at:
                out.append((p[0], "m"))
            out.append((tuple(v for q in p[1:] for v in q), "l" if len(p) == 2 else "c")); at = p[-1]
        if closed and whole and keep:
            out.append(((), "h"))
    return out + [((), "S")] if out else []


def _stream(doc, raw: bytes, res, ctm, r, deep: int, pdf, lines: bool = False):
    """คืน (เนื้อใหม่, {ชื่อใหม่: เลขวัตถุ}) หรือ None = ไม่มีอะไรต้องตัด."""
    import pikepdf
    out, path, stack, forms, done, clip = [], [], [], {}, False, False
    for operands, op in pikepdf.parse_content_stream(pikepdf.Stream(pdf, raw)):
        name = str(op)
        if name in ("m", "l", "c", "v", "y", "re", "h"):
            path.append((operands, op)); continue
        if name in ("W", "W*"):
            clip = True; path.append((operands, op)); continue
        if name in _PAINT:
            new = None if clip or name == "n" else _path([(o, str(p)) for o, p in path], name, ctm, r, lines)
            if new is None:
                out += path; out.append((operands, op))
            else:
                done = True; out += [([round(v, 4) for v in o], pikepdf.Operator(p)) for o, p in new]
            path, clip = [], False; continue
        if name == "q":
            stack.append(ctm)
        elif name == "Q" and stack:
            ctm = stack.pop()
        elif name == "cm":
            ctm = _mul(tuple(float(x) for x in operands), ctm)
        elif name == "Do":
            o = _M.pdf_dict_gets(_M.pdf_dict_gets(res, "XObject"), str(operands[0])[1:]); n = _M.pdf_to_num(o)
            if n and deep < 12 and _M.pdf_to_name(_M.pdf_dict_gets(o, "Subtype")) == "Form":
                mat = _M.pdf_dict_gets(o, "Matrix"); mine = tuple(_M.pdf_to_real(_M.pdf_array_get(mat, i)) for i in range(6)) if _M.pdf_array_len(mat) == 6 else (1, 0, 0, 1, 0, 0)
                own = _M.pdf_dict_gets(o, "Resources"); own = own if _M.pdf_is_dict(own) else res
                sub = _stream(doc, doc.xref_stream(n) or b"", own, _mul(mine, ctm), r, deep + 1, pdf, lines)
                if sub:                          # ฟอร์มอาจถูกวางหลายที่: แก้ในสำเนาของที่นี่เท่านั้น
                    x = doc.get_new_xref(); doc.update_object(x, doc.xref_object(n)); doc.update_stream(x, sub[0]); _name(doc, _obj(doc, x), own, sub[1])
                    done = True; new = f"PDFThaiCut{x}"; forms[new] = x; operands = [pikepdf.Name("/" + new)]
        out.append((operands, op))
    return (pikepdf.unparse_content_stream(out + path), forms) if done else None


def _name(doc, form, own, forms: dict[str, int]) -> None:
    if forms:
        res = _M.pdf_copy_dict(own); xo = _M.pdf_copy_dict(_M.pdf_dict_gets(res, "XObject"))
        for k, x in forms.items():
            _M.pdf_dict_puts(xo, k, _obj(doc, x))
        _M.pdf_dict_puts(res, "XObject", xo); _M.pdf_dict_puts(form, "Resources", res)


def lies_in(page: pymupdf.Page, band) -> bool:
    """มีเส้นที่อยู่ในแถบนี้ทั้งเส้นไหม (ตามรูปจริง ไม่เผื่อความหนา)."""
    r = tuple(band)
    ends = lambda it: [it[1], (it[1][0], it[1][1]), (it[1][2], it[1][3])][1:] if it[0] == "re" else [q for q in it[1:] if len(q) == 2] if it[0] in "lc" else []
    for d in page.get_cdrawings():
        if "s" in d["type"] and _touch((d["rect"][0] - 0.01, d["rect"][1] - 0.01, d["rect"][2] + 0.01, d["rect"][3] + 0.01), r):
            if any((q := ends(it)) and all(r[0] <= x <= r[2] and r[1] <= y <= r[3] for x, y in q) for it in d["items"]):
                return True
    return False


def cut(page: pymupdf.Page, rect, lines: bool = False) -> bool:
    """ตัดเส้นใต้ rect (พิกัดก่อนหมุน เหมือน black_out) ออกจากเนื้อหน้าและฟอร์มที่หน้านี้ใช้. คืน True ถ้ามีการแก้.
    lines = เส้นตารางที่อยู่ใน rect ทั้งเส้นหายด้วย แม้วาดรวมชุดกับเส้นนอก rect (ใช้ตอนย้ายเนื้อหาทั้งแถบ)."""
    import pikepdf
    doc, pdf = page.parent, pikepdf.new()
    r = pymupdf.Rect(rect) * ~page.transformation_matrix; r.normalize()
    got = _stream(doc, page.read_contents(), resources(page), (1, 0, 0, 1, 0, 0), tuple(r), 0, pdf, lines)
    if not got:
        return False
    data, forms = got; _name(doc, _M.pdf_lookup_page_obj(pymupdf._as_pdf_document(doc), page.number), resources(page), forms)
    x = doc.get_new_xref(); doc.update_object(x, "<<>>"); doc.update_stream(x, data); page.set_contents(x)
    return True

