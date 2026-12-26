"""ข้อความที่วางทับกันอยู่คนละชั้น: ลบ/ย้ายอันหนึ่งโดยอีกอันไม่หาย.

เครื่องมือลบของ MuPDF ลบ "ทุกตัวอักษรในกรอบ" ไม่ว่าเป็นของใคร -> ลากกล่องไปทับข้อความอื่นแล้วลากออก ข้อความที่ถูกทับหาย และกล่องที่ลากก็หาย.
ข้อความที่โปรแกรมวาง (ย้าย พิมพ์ใหม่ ปรับกรอบ) อยู่ใน Form XObject ของตัวเอง ส่วนที่ทับกันมาในไฟล์อยู่คนละคำสั่งเขียน จึงแยกเนื้อหน้าออกเป็นสองส่วนได้:
ส่วนที่มีข้อความของเรา กับส่วนที่เหลือ แล้วลบเฉพาะในส่วนของเรา."""
from __future__ import annotations

import re
import unicodedata

import pymupdf

from .keepall import _M, resources
from .pagetree import content_only, insert_pages
from .thaitext import FLAGS_TEXT

_PAINT = {"S", "s", "f", "F", "f*", "B", "B*", "b", "b*"}
_SAYS = {"Tj", "TJ", "'", '"'}
_TINTS = {"g", "G", "rg", "RG", "k", "K", "cs", "CS", "sc", "SC", "scn", "SCN", "Tr"}
_MOST = 200                    # ชั้นมากกว่านี้ = ไฟล์ที่วาดทุกคำเป็นชั้นของตัวเอง: ไม่คุ้มแยก


def waist(y0: float, y1: float) -> tuple[float, float]:
    """ช่วงบางๆ กลางตัวอักษร (บน, ล่าง ของกรอบตัวอักษร). MuPDF ลบทุกตัวที่ถูกกินเข้าไปเกิน 1 ใน 10 ของกรอบ: แถบหนาไปโดนบรรทัดบน/ล่างที่ชิดกัน."""
    return y0 + (y1 - y0) * 0.55, y0 + (y1 - y0) * 0.65


def band(ln, r) -> pymupdf.Rect:
    """แถบที่ลบชิ้นข้อความนี้ได้หมดโดยไม่โดนบรรทัดข้างเคียง. ข้อความล่องหนของ OCR = ทั้งกรอบ."""
    a, b = waist(r.y0, r.y1)
    return pymupdf.Rect(r) if ln.ocr else pymupdf.Rect(r.x0, a, r.x1, b)


def strips(lines: list) -> list:
    """กรอบทั้งหมดที่ต้องลบเพื่อเอา lines ออก."""
    return [band(ln, r) for ln in lines for r in ln.span_bboxes + ln.blanks if r.width > 0] + \
           [pymupdf.Rect(x - 0.1, y - ln.size * 0.1, x + 0.15, y) for ln in lines for x, y in ln.marks]


def _own(lines: list) -> dict:
    """ตัวอักษรที่เห็นของ lines: {ตำแหน่ง x ปัดเต็ม: [(x, y, ตัวอักษร), …]}."""
    return _grid([p for ln in lines for p in zip(ln.at, ln.ys if len(ln.ys) == len(ln.at) else [ln.origin.y] * len(ln.at), ln.lead + ln.text) if not p[2].isspace()])


def _grid(chars: list) -> dict:
    out: dict = {}
    for x, y, c in chars:
        out.setdefault(round(x), []).append((x, y, c))
    return out


def _alike(own: dict, x: float, y: float, c: str) -> bool:
    """ตัวอักษรตัวนี้เป็นของ own ไหม. เทียบตัวอักษรด้วย: กล่องที่วางซ้อนกันพอดีเริ่มที่จุดเดียวกัน (ไทย: ฟอนต์ใช้รหัสรูปวรรณยุกต์ต่างกันได้ ดูแค่ตำแหน่ง)."""
    k = round(x)
    return any(abs(p - x) < 0.1 and abs(q - y) < 0.1 and (o == c or not (o.isascii() or c.isascii()) or o in unicodedata.normalize("NFKC", c)) for g in (k - 1, k, k + 1) for p, q, o in own.get(g, ()))


def _sort(page, lines: list, near) -> tuple[list, list]:
    """ตัวอักษรใน near -> (ของ lines, ของคนอื่น) ทีละตัว: (จุดเริ่ม, กรอบ, ขนาด, ตัวอักษร). ช่องว่างไปกับคำหน้ามัน."""
    own, mine, rest = _own(lines), [], []
    for ln in (ln for b in _raw(page) for ln in b.get("lines", ()) if near.intersects(ln["bbox"])):
        to = None
        for s in ln["spans"]:
            for c in s["chars"]:
                (x, y), blank = c["origin"], c["c"].isspace()
                if not blank:
                    to = mine if _alike(own, x, y, c["c"]) else rest
                if to is rest or not blank:
                    to.append(((x, y), c["bbox"], s["size"], c["c"]))
        while rest and to is rest and rest[-1][3].isspace():         # ช่องว่างท้ายบรรทัด: ไม่มีความหมาย
            rest.pop()
    return mine, rest


def others(page, lines: list, box) -> list:
    """แถบแคบกลางตัวอักษรทุกตัวในกรอบที่ไม่ใช่ของ lines (ไว้ลบออกจากสำเนาที่จะยกไปวาง)."""
    mine, rest = _sort(page, lines, box)
    out, marks = [], []                                  # [ซ้าย, บน, ขวา, ล่าง, กว้างตัวแรก, กว้างตัวท้าย]
    for (x, y), (x0, y0, x1, y1), size, _c in rest:
        a, b = waist(y0, y1)
        if x1 - x0 < 0.05:                               # วรรณยุกต์/สระกว้าง 0
            marks.append(pymupdf.Rect(x - 0.1, y - size * 0.1, x + 0.15, y))
        elif out and abs(out[-1][3] - b) < 0.01 and -0.5 * size < x0 - out[-1][2] < size and x1 > out[-1][2] and not any(
                m[0] < x0 and m[2] > out[-1][2] and m[1] < b and m[3] > a for _at, m, *_ in mine):
            out[-1][2], out[-1][5] = x1, x1 - x0
        else:
            out.append([x0, a, x1, b, x1 - x0, x1 - x0])
    for x0, t, x1, b, w0, w1 in out:                     # ตัวของเราจ่อชิดหัว/ท้าย: ร่นเข้าไม่ให้โดน ไม่มีก็ลบเต็มช่วง (วรรณยุกต์อยู่ริมสุดของตัวท้าย)
        near = [m for _at, m, *_ in mine if m[1] < b and m[3] > t and m[0] < x1 + 0.3 and m[2] > x0 - 0.3]
        marks.append(pymupdf.Rect(x0 + w0 * 0.2 if any(m[0] < x0 for m in near) else x0, t, x1 - w1 * 0.2 if any(m[2] > x1 for m in near) else x1 + 0.05, b))
    return marks


def _over(page, lines: list) -> list:
    """ตัวอักษรอื่น (x, y, ตัวอักษร) ที่จะโดนลบไปพร้อม lines (หรือที่ลบแล้ว lines จะโดนไปด้วย)."""
    rects = strips(lines)
    if not rects:
        return []
    size = max(ln.size for ln in lines)
    near = pymupdf.Rect(min(r.x0 for r in rects), min(r.y0 for r in rects), max(r.x1 for r in rects), max(r.y1 for r in rects)) + (-size, -size, size, size)
    mine, rest = _sort(page, lines, near)

    def core(box) -> tuple:                              # MuPDF ลบเมื่อกรอบกินเข้าไปในตัวอักษรเกิน 1 ใน 10
        x0, y0, x1, y1 = box
        return x0 + (x1 - x0) * 0.1, y0 + (y1 - y0) * 0.1, x1 - (x1 - x0) * 0.1, y1 - (y1 - y0) * 0.1
    hit = lambda a, b: a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]
    inks = [core(box) for _at, box, *_ in mine if box[2] - box[0] >= 0.05]
    out = []
    for (x, y), box, _z, c in (r for r in rest if r[1][2] - r[1][0] >= 0.05):
        ink, strip = core(box), (box[0] + (box[2] - box[0]) * 0.2, waist(box[1], box[3])[0], box[2] - (box[2] - box[0]) * 0.2, waist(box[1], box[3])[1])
        if any(hit(ink, r) for r in rects) or any(hit(strip, m) for m in inks):
            out.append((x, y, c))
    return out


def _put(page, data: bytes) -> None:
    doc = page.parent; x = doc.get_new_xref()
    doc.update_object(x, "<<>>"); doc.update_stream(x, data); page.set_contents(x)


def _raw(page) -> list:
    with content_only(page):
        return page.get_text("rawdict", flags=FLAGS_TEXT & ~pymupdf.TEXT_PRESERVE_IMAGES)["blocks"]


def _chars(page) -> list:
    return [(*c["origin"], c["c"]) for b in _raw(page) for ln in b.get("lines", ()) for s in ln["spans"] for c in s["chars"]]


def apart(page, lines: list) -> tuple[bytes, bytes, bool, list] | None:
    """มีข้อความอื่นทับ lines อยู่ และอยู่คนละชั้น -> (เนื้อส่วนที่มี lines, เนื้อส่วนที่เหลือ, lines อยู่ในเนื้อหลักของหน้าไหม, ชื่อชั้นของ lines).
    None = ไม่มีอะไรทับ หรือแยกไม่ได้ (ไฟล์เขียนคำเดิมซ้ำที่เดิมเพื่อให้ดูหนา: เป็นชั้นเดียวกัน ลบพร้อมกันถูกแล้ว)."""
    over = _over(page, lines)
    if not over:
        return None
    import pikepdf
    pdf = pikepdf.new()                # ต้องอยู่จนอ่านเสร็จ
    try:
        ops = [(list(a), str(o)) for a, o in pikepdf.parse_content_stream(pikepdf.Stream(pdf, page.read_contents()))]
    except pikepdf.PdfError:
        return None
    return _by_form(page, lines, over, ops) or _by_text(page, lines, over, ops)


def _pack(ops: list) -> bytes:
    import pikepdf
    return pikepdf.unparse_content_stream([(a, pikepdf.Operator(o)) for a, o in ops])


def _unsaid(a: list, o: str) -> list:
    """คำสั่งเขียนข้อความที่ไม่เขียน แต่ยังเลื่อนบรรทัด/ตั้งระยะเหมือนเดิม."""
    return [(a[:1], "Tw"), (a[1:2], "Tc"), ([], "T*")] if o == '"' else [([], "T*")] if o == "'" else []


def _only(ops: list, keep: set) -> bytes:
    """สถานะ (q Q cm gs …) อยู่ครบ ไม่วาดอะไรนอกจากคำสั่งที่เลือก."""
    new = []
    for i, (a, o) in enumerate(ops):
        if i in keep:
            new.append((a, o))
        elif o in _SAYS:
            new += _unsaid(a, o)
        elif o not in ("Do", "sh", "INLINE IMAGE", "BI", "ID", "EI"):
            new.append(([], "n") if o in _PAINT else (a, o))
    return _pack(new)


def _without(ops: list, gone: set) -> bytes:
    return _pack([q for i, (a, o) in enumerate(ops) for q in ([(a, o)] if i not in gone else _unsaid(a, o))])


def _by_text(page, lines: list, over: list, ops: list) -> tuple[bytes, bytes, bool, list] | None:
    """ทับกันมาตั้งแต่ในไฟล์ (ชื่อที่พิมพ์บนเส้น ____ ของแบบฟอร์ม): แยกตามคำสั่งเขียนข้อความ.
    ระบายสีไม่ซ้ำกันให้แต่ละคำสั่งในสำเนา แล้วอ่านกลับว่าตัวอักษรไหนมาจากคำสั่งไหน. นับตัวอักษรก่อนใช้: ไม่ครบหรือขยับ = ไม่แยก."""
    if any(o == "Tr" and a and int(a[0]) > 3 for a, o in ops) or _M.pdf_dict_gets(_M.pdf_dict_gets(resources(page), "ColorSpace"), "DefaultRGB").m_internal:
        return None
    unit, units, probe = 0, {}, []                       # คำสั่งที่เขียนต่อกันโดยไม่ตั้งตำแหน่งใหม่ = ชุดเดียว (เอาตัวหน้าออก ตัวหลังขยับ)
    fresh = True
    for i, (a, o) in enumerate(ops):
        if o in _SAYS:
            if fresh or o in ("'", '"'):
                unit += 1; units[unit] = set()
            units[unit].add(i); fresh = False
            rgb = [round((unit >> k & 255) / 255, 5) for k in (16, 8, 0)]
            probe += [(rgb, "rg"), (a, o)]
        elif o not in _TINTS:
            fresh = fresh or o in ("Td", "TD", "Tm", "T*", "BT")
            probe.append((a, o) if o != "Do" else ([], "n"))
    if len(units) < 2 or unit >= 1 << 24:
        return None
    tmp = pymupdf.open(); insert_pages(tmp, page.parent, from_page=page.number, to_page=page.number, annots=False, widgets=False)
    before = _chars(tmp[0]); _put(tmp[0], _pack(probe))
    own, size = _own(lines), max(ln.size for ln in lines)
    mine = {u: 0 for u in units}; found = 0; seen: dict = {}
    for b in _raw(tmp[0]):
        for s in (s for ln in b.get("lines", ()) for s in ln["spans"]):
            for c in (c for c in s["chars"] if not c["c"].isspace()):
                seen.setdefault(s["color"], []).append((*c["origin"], c["c"]))
                if s["color"] in mine and _alike(own, *c["origin"], c["c"]):
                    mine[s["color"]] += 1; found += 1
    ours = {u for u, n in mine.items() if n}
    if found < sum(len(g) for g in own.values()) or not ours <= set(units):
        return None
    letters = [p for g in own.values() for p in g]
    twin = lambda q: any(c == q[2] and abs(x - q[0]) < size * 0.12 and abs(y - q[1]) < size * 0.12 for x, y, c in letters)
    hit = _grid(over)
    ours |= {u for u in set(units) - ours if (cs := [c for c in seen.get(u, ()) if _alike(hit, *c)]) and all(map(twin, cs))}      # เขียนคำเดิมซ้ำเหลื่อมนิดเดียวให้ดูหนา/มีเงา = ของเรา
    if not any(_alike(hit, *c) for u in set(units) - ours for c in seen.get(u, ())):
        return None
    keep = {i for u in ours for i in units[u]}
    a, b = _only(ops, keep), _without(ops, keep)
    spot = lambda cs: sorted((round(x, 1), round(y, 1), c) for x, y, c in cs if not c.isspace())
    _put(tmp[0], a); got = _chars(tmp[0]); _put(tmp[0], b); got += _chars(tmp[0])
    old, new = spot(before), spot(got)
    if len(old) != len(new) or any(c != d or abs(x - u) > 0.15 or abs(y - v) > 0.15 for (x, y, c), (u, v, d) in zip(old, new)):
        return None
    return a, b, False, []


def _by_form(page, lines: list, over: list, ops: list) -> tuple[bytes, bytes, bool, list] | None:
    """ข้อความที่โปรแกรมวาง อยู่คนละ Form XObject."""
    xo = _M.pdf_dict_gets(resources(page), "XObject")
    forms = [i for i, (a, o) in enumerate(ops) if o == "Do" and a and _M.pdf_to_name(_M.pdf_dict_gets(_M.pdf_dict_gets(xo, str(a[0])[1:]), "Subtype")) == "Form"]
    if not forms or len(forms) > _MOST:
        return None
    only, without = lambda keep: _only(ops, keep), lambda gone: _without(ops, gone)
    tmp = pymupdf.open(); insert_pages(tmp, page.parent, from_page=page.number, to_page=page.number, annots=False, widgets=False)
    inside = {}
    for i in forms:
        _put(tmp[0], only({i})); inside[i] = _chars(tmp[0])
    table = {i: _grid(cs) for i, cs in inside.items()}
    has = lambda i, x, y, c: _alike(table[i], x, y, c)
    mine = [p for g in _own(lines).values() for p in g]
    size = {i: sum(not c.isspace() for _x, _y, c in cs) for i, cs in inside.items()}
    own = {i for i in forms if (n := sum(has(i, *p) for p in mine)) and (n > 1 or len(mine) < 4 or n == size[i])}      # ตรงตัวเดียวจากหลายตัว = บังเอิญ (อีกกล่องขึ้นต้นด้วยตัวเดียวกันที่จุดเดียวกัน)
    if own and all(any(has(i, *p) for i in own) for p in mine):
        kept = {str(a[0]) for i, (a, o) in enumerate(ops) if o == "Do" and i not in own}
        return only(own), without(own), False, [n[1:] for n in {str(ops[i][0][0]) for i in own} - kept]
    away = {i for i in set(forms) - own if any(has(i, *p) for p in over)}
    return (without(away), only(away), True, []) if away else None


def layer(page, data: bytes) -> pymupdf.Document:
    """สำเนาหน้าที่มีแค่เนื้อ data (ยังไม่ทิ้งฟอนต์/รูปที่ไม่ได้ใช้: ดู slim)."""
    tmp = pymupdf.open(); insert_pages(tmp, page.parent, from_page=page.number, to_page=page.number, annots=False, widgets=False)
    _put(tmp[0], data)
    return tmp


def slim(tmp: pymupdf.Document) -> pymupdf.Document:
    """ทิ้งฟอนต์/รูป/ชั้นที่ไม่ได้ใช้ -> ไม่มีข้อความแฝงติดไปในไฟล์."""
    from .textfix import steady
    steady(tmp[0]); tmp[0].clean_contents()
    return pymupdf.open("pdf", flat(tmp.tobytes(garbage=4)))


_KINDS = {"Tf": "/Font", "Do": "/XObject", "gs": "/ExtGState", "cs": "/ColorSpace", "CS": "/ColorSpace", "scn": "/Pattern", "SCN": "/Pattern", "sh": "/Shading",
          "BDC": "/Properties", "DP": "/Properties"}
_PLAIN = {"Type", "Subtype", "FormType", "BBox", "Matrix", "Resources", "Length", "Filter", "DecodeParms", "Name"}      # ชั้นธรรมดา: ไม่มีความโปร่งใส/เลเยอร์ในตัว คลายออกหรือทิ้งได้


def flat(data: bytes) -> bytes:
    """คลายชั้นที่ซ้อนกันอยู่ในหน้าแรก (สำเนาที่จะวาง) ออกเป็นชั้นเดียว หน้าตาเหมือนเดิม -> bytes ของไฟล์ใหม่.
    วางหนึ่งครั้ง = ลึกขึ้น 2 ชั้น: ลากกล่องเดิมซ้ำๆ ไฟล์บวมขึ้นเรื่อยๆ และลึกเกินที่ PyMuPDF หาฟอนต์เดิมเจอ ตัวอักษรที่พิมพ์ต่อเลยเปลี่ยนฟอนต์."""
    import io
    import pikepdf
    with pikepdf.open(io.BytesIO(data)) as pdf:
        pg, count = pdf.pages[0], 0
        if not any(f.get("/Subtype") == "/Form" for f in pg.resources.get("/XObject", {}).values()):
            return data
        res = pg.obj["/Resources"] = pdf.make_indirect(pikepdf.Dictionary(dict(pg.resources)))
        for _ in range(60):
            forms = res.get("/XObject", {})
            ours = {k: forms[k] for k in forms.keys() if forms[k].get("/Subtype") == "/Form" and {x[1:] for x in forms[k].keys()} <= _PLAIN}
            ops = list(pikepdf.parse_content_stream(pg)) if ours else []
            uses = [str(a[0]) for a, o in ops if str(o) == "Do"]
            ours = {k: f for k, f in ours.items() if uses.count(k) < 4}          # แบบเดียววางซ้ำหลายที่: คลายแล้วไฟล์ใหญ่ขึ้น
            if not ours or count > 400:
                break
            new = []
            for args, op in ops:
                if str(op) != "Do" or str(args[0]) not in ours:
                    new.append((args, op)); continue
                f, count = ours[str(args[0])], count + 1
                body, names, own = pikepdf.parse_content_stream(f), {}, f.get("/Resources") or pikepdf.Dictionary()
                new += [([], pikepdf.Operator("q")), (list(f.get("/Matrix", [1, 0, 0, 1, 0, 0])), pikepdf.Operator("cm"))]
                x0, y0, x1, y1 = f["/BBox"]
                new += [([x0, y0, x1 - x0, y1 - y0], pikepdf.Operator("re")), ([], pikepdf.Operator("W")), ([], pikepdf.Operator("n"))]
                deep = 0
                for a, o in body:
                    o_, a = str(o), list(a)
                    deep += (o_ == "q") - (o_ == "Q")
                    kind = _KINDS.get(o_)
                    at = 0 if o_ in ("Tf", "Do", "gs", "cs", "CS", "sh") else len(a) - 1
                    if kind and a and isinstance(a[at], pikepdf.Name) and str(a[at]) in (own.get(kind) or {}):
                        key = kind, str(a[at])
                        if key not in names:                 # ชื่อซ้ำกันคนละของ: ตั้งชื่อใหม่
                            table = res.get(kind)
                            if table is None or table.is_indirect:
                                table = res[kind] = pikepdf.Dictionary(dict(table or {}))
                            it = own[kind][key[1]]
                            same = next((k for k in table.keys() if it.is_indirect and table[k].is_indirect and table[k].objgen == it.objgen), None)
                            n = same or key[1]
                            while not same and n in table:
                                n = f"{key[1]}x{len(table)}" if n == key[1] else n + "x"
                            table[n] = it; names[key] = pikepdf.Name(n)
                        a[at] = names[key]
                    new.append((a, o))
                new += [([], pikepdf.Operator("Q"))] * (max(deep, 0) + 1)
            for k in ours:
                del res["/XObject"][k]
            pg.obj["/Contents"] = pdf.make_stream(pikepdf.unparse_content_stream(new))
        if not count:
            return data
        out = io.BytesIO(); pdf.save(out, compress_streams=False)          # ไม่บีบใหม่: ฟอนต์ต้องเหมือนตัวในไฟล์ทุก byte ตอนบันทึกจึงเหลือชุดเดียว
    return out.getvalue()


def erase_apart(page, parts: tuple, erase) -> None:
    """ลบด้วย erase(หน้า) เฉพาะในส่วนของเรา (parts = ผลของ apart) แล้ววางอีกส่วนคืนที่เดิม."""
    mine, rest, base, names = parts
    if base:
        top = slim(layer(page, rest))
        _put(page, mine); erase(page)
    else:
        top = layer(page, mine)
        erase(top[0]); _put(page, rest)
        if names:
            forget(page, names)
        if not top[0].get_bboxlog():
            return
        top = slim(top)
    page.show_pdf_page(page.rect, top, 0, overlay=True)


_DRAWS = re.compile(rb"(?:^|[\s\])>])(Tj|TJ|'|\"|S|s|f\*?|F|B\*?|b\*?|sh|BI|Do)(?=[\s/\[(<]|$)")


def _names(d) -> list:
    return [(_M.pdf_to_name(_M.pdf_dict_get_key(d, i)), _M.pdf_dict_get_val(d, i)) for i in range(_M.pdf_dict_len(d))]


def _blank(doc, form, deep: int = 0) -> bool:
    """ชั้นนี้ไม่วาดอะไรเลย (ข้อความข้างในถูกย้าย/ลบไปหมดแล้ว)."""
    if deep > 60 or _M.pdf_to_name(_M.pdf_dict_gets(form, "Subtype")) != "Form" or not {k for k, _v in _names(form)} <= _PLAIN:
        return False
    data = doc.xref_stream(_M.pdf_to_num(form)) or b""
    if len(data) > 4000 or any(m[1] != b"Do" for m in _DRAWS.finditer(data)):
        return False
    inner = _M.pdf_dict_gets(_M.pdf_dict_gets(form, "Resources"), "XObject")
    return all(_blank(doc, _M.pdf_dict_gets(inner, n.decode("latin-1")), deep + 1) for n in re.findall(rb"/(\S+)\s+Do\b", data))


def forget(page, names: list) -> None:
    """เอาชั้นที่หน้านี้ไม่ได้วาดแล้วออกจากรายการของหน้า: ข้อความที่ลบไปต้องไม่ค้างอยู่ในไฟล์."""
    res = _M.pdf_copy_dict(resources(page))          # รายการเดิมอาจใช้ร่วมกับหน้าอื่น
    xo = _M.pdf_copy_dict(_M.pdf_dict_gets(res, "XObject"))
    for n in names:
        _M.pdf_dict_dels(xo, n)
    _M.pdf_dict_puts(res, "XObject", xo)
    _M.pdf_dict_puts(_M.pdf_page_from_fz_page(page.this).obj(), "Resources", res)


def prune(page) -> None:
    """ทิ้งชั้นที่ว่างแล้ว: ไม่งั้นทุกครั้งที่ย้าย/แก้ เหลือชั้นเปล่าทิ้งไว้ ไฟล์บวมขึ้นเรื่อยๆ."""
    doc = page.parent
    gone = [n for n, f in _names(_M.pdf_dict_gets(resources(page), "XObject"))[:_MOST * 2] if _blank(doc, f)]
    if not gone:
        return
    find = re.compile(rb"/(?:" + b"|".join(re.escape(n.encode("latin-1")) for n in gone) + rb")\s+Do\b")
    for x in page.get_contents():
        old = doc.xref_stream(x) or b""
        new = find.sub(b"", old)
        if new != old:
            doc.update_stream(x, new)
    forget(page, gone)
