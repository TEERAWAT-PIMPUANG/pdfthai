"""อ่านค่าที่แท้จริงของสระ/วรรณยุกต์จากรูปอักษร เมื่อตารางในไฟล์จดผิด.

Crystal Reports (ใบแจ้งหนี้ของสายเรือ/โกดังหลายเจ้า) จดค่าของสระบน-ล่าง วรรณยุกต์ และ ำ เป็นพยัญชนะตัวหน้า
('บริษัท จำกัด' คัดลอกได้ 'บรรษษท จจกษด') รูปในไฟล์ถูกทุกตัว ผิดเฉพาะค่าที่จดไว้.

หลักฐาน 3 ชั้น: (1) เส้นรอบรูปเท่ากันเป๊ะกับฟอนต์ที่มีในเครื่อง = แน่นอน
(2) รูปคล้ายเครื่องหมายไหนในฟอนต์ที่แถมมา (3) ใส่แล้วได้คำในพจนานุกรม. ตัวที่ยังไม่ชัดถูกนับไว้บอกผู้ใช้.
"""
from __future__ import annotations

import io
import re
from functools import lru_cache
from itertools import combinations, product

ABOVE, BELOW = "\u0e31\u0e34\u0e35\u0e36\u0e37\u0e47\u0e48\u0e49\u0e4a\u0e4b\u0e4c\u0e4d", "\u0e38\u0e39\u0e3a"
MARKS, AA = ABOVE + BELOW, "\u0e32"
_TAILED = re.compile("[\u0e0d-\u0e10\u0e2c]")
_N = 32
_FULL = (1 << _N * _N) - 1
_COL = sum(1 << _N * i for i in range(_N))
_NOT0, _NOTN = _FULL ^ _COL, _FULL ^ _COL << _N - 1
SHAPE, UNK, BREAK, SURE = 40.0, 14.0, 12.0, 6.0


# ------------------------------------------------------------------ รูปอักษร
def outline(gs, name: str) -> list:
    """เส้นรอบรูปแบบหลายเหลี่ยม."""
    from .textfix import _Flatten
    fl = _Flatten(gs); gs[name].draw(fl.pen)
    return [c for c in fl.polys if len(c) > 2]


def _traced(tt, gs, name: str, memo: dict) -> list:
    """outline() ที่จำรูปเดิมไว้: ไฟล์รวมหลายร้อยใบมี Tahoma ตัวเดียวกันซ้ำทุกใบ."""
    raw = getattr(tt["glyf"].glyphs.get(name), "data", None) if "glyf" in tt else None
    if not raw or raw[0] > 127:                # ไม่ใช่ TrueType / รูปประกอบจากรูปอื่น
        return outline(gs, name)
    k = raw, tt["hmtx"][name]
    if k not in memo:
        memo[k] = outline(gs, name)
    return memo[k]


def box(polys: list) -> tuple:
    xs, ys = [p[0] for c in polys for p in c], [p[1] for c in polys for p in c]
    return min(xs), min(ys), max(xs), max(ys)


def bitmap(polys: list) -> int:
    """ภาพขาวดำ _N×_N (เลขจำนวนเดียว แถวละ _N บิต) ย่อให้พอดีกรอบ คงสัดส่วน."""
    x0, y0, x1, y1 = box(polys); s = (_N - 2) / max(x1 - x0, y1 - y0, 1e-6)
    rows: list[list] = [[] for _ in range(_N)]
    for c in polys:
        for (ax, ay), (bx, by) in zip(c, c[1:] + c[:1]):
            ax, ay, bx, by, way = (*((v - o) * s + 1 for v, o in ((ax, x0), (ay, y0), (bx, x0), (by, y0))), 1)
            if ay > by:
                ax, ay, bx, by, way = bx, by, ax, ay, -1
            for r in range(max(0, int(ay + 0.5)), min(_N, int(by + 0.5))):
                rows[r].append((ax + (r + 0.5 - ay) * (bx - ax) / (by - ay), way))
    out = 0
    for r, cuts in enumerate(rows):
        wind = 0; cuts.sort()
        for (x, way), nxt in zip(cuts, cuts[1:]):
            wind += way
            a, b = int(x + 0.5), int(nxt[0] + 0.5)
            if wind and b > a:
                out |= ((1 << b) - (1 << a)) << _N * r
    return out & _FULL


def _fat(b: int) -> int:
    c = b | b << 1 & _NOT0 | b >> 1 & _NOTN
    return (c | c << _N | c >> _N) & _FULL


def alike(a: tuple, b: tuple) -> float:
    """0-1: เส้นหนาบางต่างกัน 1 จุดไม่นับว่าต่าง. a, b = (ภาพ, ภาพที่ขยายเส้นแล้ว)."""
    n = a[0].bit_count() + b[0].bit_count()
    return ((a[0] & b[1]).bit_count() + (b[0] & a[1]).bit_count()) / n if n else 0.0


def holed(b: int) -> bool:
    """มีพื้นว่างที่เส้นล้อมไว้ (วงกลมของ ํ มีเสมอ ขีดของ ่ ไม่มี)."""
    rim = ((1 << _N) - 1) | ((1 << _N) - 1) << _N * (_N - 1) | _COL | _COL << _N - 1
    free = _FULL & ~b; out = free & rim
    while True:
        more = (out | out << 1 & _NOT0 | out >> 1 & _NOTN | out << _N | out >> _N) & free
        if more == out:
            return (free & ~out).bit_count() >= 3
        out = more


def picture(polys: list) -> tuple:
    b = bitmap(polys)
    return b, _fat(b)


@lru_cache(maxsize=2)
def references(italic: bool) -> dict:
    """{เครื่องหมาย: [รูป]} จากฟอนต์ที่แถมมากับโปรแกรม (รวมรูปที่เลื่อนตำแหน่ง) + า."""
    import logging
    from fontTools.ttLib import TTFont
    logging.getLogger("fontTools").setLevel(logging.ERROR)
    from .paths import app_dir
    from .thaitext import _glyph_unicode_map
    out: dict = {}
    for f in sorted((app_dir() / "fonts").glob("**/*.ttf")):
        if ("Italic" in f.stem) != italic:
            continue
        try:
            data = f.read_bytes(); tt = TTFont(io.BytesIO(data), lazy=True); gs = tt.getGlyphSet()
            for g, u in _glyph_unicode_map(data).items():
                if u in MARKS or u == AA:
                    polys = outline(gs, tt.getGlyphName(g))
                    if polys:
                        out.setdefault(u, {}).setdefault((p := picture(polys))[0], p)
        except Exception:
            continue
    return {u: list(d.values()) for u, d in out.items()}


def looks(pic: tuple, among: str, italic: bool, refs: dict | None = None) -> dict[str, float]:
    """{เครื่องหมาย: ความเหมือน} เฉลี่ยจาก 3 รูปที่ใกล้ที่สุดของแต่ละตัว."""
    refs, out = refs or references(italic), {}
    never = "\u0e48" if holed(pic[0]) else "\u0e4d"
    for u in among:
        if u == never:
            continue
        t = sorted((alike(pic, r) for r in refs.get(u, ())), reverse=True)[:3]
        if t:
            out[u] = sum(t) / len(t)
    return out


_looks = lru_cache(maxsize=4096)(looks)        # รูปเดียวกันในฟอนต์อีกชุด: ไม่ต้องเทียบใหม่ (ห้ามแก้ค่าที่ได้)


# ------------------------------------------------------------------ คำ
_CONS = "\u0e01-\u0e2e"
_WRONG = [re.compile(p) for p in (
    f"(?<![{_CONS}{MARKS}])[{MARKS}]",                                  # ไม่มีพยัญชนะให้เกาะ
    "[\u0e31\u0e34-\u0e3a\u0e47][\u0e31\u0e34-\u0e3a\u0e47]",           # สระบน/ล่างซ้อนกัน
    "[\u0e48-\u0e4b][\u0e48-\u0e4c]", "\u0e47[\u0e48-\u0e4c]",
    "\u0e4d",                                                           # ํ ที่ไม่ได้รวมเป็น ำ
    "(?:\u0e31|(?<!\u0e01)\u0e47)[\u0e48-\u0e4b]?(?![\u0e48-\u0e4b" + _CONS + "])",      # ั ็ ต้องมีตัวสะกด (ยกเว้น ก็)
    "[\u0e36\u0e37][\u0e48-\u0e4b]?(?=[\u0e30\u0e32\u0e33])", "\u0e4c(?=[\u0e30-\u0e3a\u0e47-\u0e4c])",
    "\u0e3a")]


@lru_cache(maxsize=60000)
def cost(run: str) -> float:
    """ยิ่งน้อยยิ่งเป็นภาษาไทยที่ใช้จริง: คำที่ใช้บ่อยถูก ตัวที่ไม่อยู่ในคำไหนแพง ลำดับที่เขียนไม่ได้แพง."""
    from .thaifix import _MAXLEN, _lexicon
    from .thaitext import normalize_thai
    s = normalize_thai(run); words, n = _lexicon()[0], len(s)
    best = [0.0] + [1e9] * n
    for i in range(n):
        b = best[i]; best[i + 1] = min(best[i + 1], b + UNK)
        for j in range(i + 1, min(n, i + _MAXLEN) + 1):
            c = words.get(s[i:j])
            if c is not None and b + c < best[j]:
                best[j] = b + c
    return best[n] + BREAK * sum(len(p.findall(s)) for p in _WRONG)


def solve(runs, shapes: dict[str, dict[str, float]]) -> tuple[dict, set]:
    """runs = ช่วงอักษรไทยที่เครื่องหมายแต่ละรูปแทนด้วยรหัสชั่วคราว, shapes[รหัส] = looks().
    -> ({รหัส: ค่า}, รหัสที่ยังไม่แน่ใจ)."""
    price = {k: {u: SHAPE * (max(v.values()) - s) for u, s in v.items()} for k, v in shapes.items()}
    now, order = {k: min(p, key=p.get) for k, p in price.items()}, {k: n for n, k in enumerate(price)}
    inside: dict = {k: [] for k in price}
    for r in sorted(runs, key=lambda r: (sum(c in price for c in r), len(r))):       # คำที่มีตัวไม่รู้น้อย = หลักฐานชัดกว่า
        for k in {c for c in r if c in inside}:
            if len(inside[k]) < 40:
                inside[k].append(r)

    def total(k: str, u: str) -> float:
        t = str.maketrans({**now, k: u})
        return price[k][u] + sum(cost(r.translate(t)) for r in inside[k])

    def settle() -> dict:
        gap: dict = {}
        for _ in range(6):
            moved = False
            for k in sorted(price, key=lambda k: -len(inside[k])):
                t = sorted((total(k, u), u) for u in price[k])
                gap[k] = t[1][0] - t[0][0] if len(t) > 1 else 99.0
                if t[0][1] != now[k]:
                    now[k], moved = t[0][1], True
            if not moved:
                break
        return gap

    def both(a: str, b: str, put: dict) -> float:
        t = str.maketrans({**now, **put})
        return sum(price[k][now[k] if k not in put else put[k]] for k in (a, b)) + sum(cost(r.translate(t)) for r in {*inside[a], *inside[b]})
    gap = settle()
    near = sorted({(a, b) for r in {r for rs in inside.values() for r in rs} for a, b in combinations([k for k in price if k in r], 2)
                   if r in inside[a] and r in inside[b]}, key=lambda t: (order[t[0]], order[t[1]]))
    for a, b in near:                          # สองตัวต้องเปลี่ยนพร้อมกัน (ั กับ ้ สลับกันในคำเดียว): แก้ทีละตัวไม่มีทางหลุด
        tries = [(now[b], now[a])] if now[a] != now[b] and now[b] in price[a] and now[a] in price[b] else []
        if gap[a] < SURE or gap[b] < SURE:
            tries += product(sorted(price[a], key=price[a].get)[:3], sorted(price[b], key=price[b].get)[:3])
        here = both(a, b, {})
        got = min(((both(a, b, {a: u, b: v}), u, v) for u, v in tries), default=(here,))
        if got[0] < here - 1e-6:
            now[a], now[b] = got[1:]; gap = settle()
    return {k: now[k] for k in price}, {k for k in price if gap.get(k, 0) < SURE}


# ------------------------------------------------------------------ ไฟล์ PDF
def font_name(base: str) -> str:
    """ชื่อฟอนต์จริง: 'ABCDEF+Tahoma' (แบบมาตรฐาน) และ 'Tahoma+5' (Crystal Reports) -> 'Tahoma'."""
    return re.sub(r"^[A-Z]{6}\+|\+\d+$", "", base)


def rename(doc) -> int:
    """Crystal Reports ตั้งชื่อฟอนต์ 'Tahoma+5' (มาตรฐานคือ 'AAAAAF+Tahoma'): MuPDF อ่านได้ชื่อ '5' และหาฟอนต์จริงในเครื่องไม่เจอ
    ตอนแก้ข้อความ. เปลี่ยนเฉพาะชื่อ ฟอนต์ที่ฝังมายังเป็นตัวเดิม. ต้องเรียกก่อนอ่านข้อความ/วาดหน้า."""
    done: set = set()
    for page in doc:
        for xref, ext, _kind, base, *_ in page.get_fonts():
            m = re.fullmatch(r"([A-Za-z][\w-]*)\+(\d+)", base, re.A)
            if not xref or xref in done or not m or ext in ("", "n/a") or re.fullmatch("[A-Z]{6}", m[1]):      # 'ABCDEF+2012' = ชื่อมาตรฐานของฟอนต์ '2012'
                continue
            done.add(xref); n = int(m[2]); tag = "".join(chr(65 + n // 26 ** k % 26) for k in range(5, -1, -1))
            sub = re.search(r"(\d+) 0 R", doc.xref_get_key(xref, "DescendantFonts")[1])
            for x in (xref, *([int(sub[1])] if sub else [])):
                doc.xref_set_key(x, "BaseFont", f"/{tag}+{m[1]}")
                t, v = doc.xref_get_key(x, "FontDescriptor")
                if t == "xref":
                    doc.xref_set_key(int(v.split()[0]), "FontName", f"/{tag}+{m[1]}")
    return len(done)


def _names(doc, xref: int, kind: str, tt) -> dict[int, str]:
    """รหัสในไฟล์ -> ชื่อรูปอักษรในฟอนต์ที่ฝังมา ({} = เข้ารหัสแบบอื่น ไม่แตะ)."""
    order = tt.getGlyphOrder()
    if kind == "Type0":
        if doc.xref_get_key(xref, "Encoding")[1] != "/Identity-H":
            return {}
        t, v = doc.xref_get_key(xref, "DescendantFonts")
        m = re.search(r"(\d+) 0 R", v if t == "array" else doc.xref_object(int(v.split()[0]), compressed=True) if t == "xref" else "")
        t, v = doc.xref_get_key(int(m[1]), "CIDToGIDMap") if m else ("null", "")
        if t == "xref":
            b = doc.xref_stream(int(v.split()[0])) or b""
            return {i // 2: order[g] for i in range(0, len(b) - 1, 2) if 0 < (g := b[i] << 8 | b[i + 1]) < len(order)}
        return dict(enumerate(order))
    if doc.xref_get_key(xref, "Encoding")[0] != "null" or "cmap" not in tt:
        return {}
    out: dict = {}
    for t in sorted(tt["cmap"].tables, key=lambda t: (t.platformID, t.platEncID) != (3, 0)):
        for c, g in t.cmap.items():
            if c < 256 or 0xF000 <= c <= 0xF0FF:
                out.setdefault(c & 0xFF, g)
    return out


@lru_cache(maxsize=16)
def _same_name(name: str) -> dict:
    """{เส้นรอบรูป: ค่า} ของฟอนต์ชื่อเดียวกันที่มีในเครื่องหรือแถมมา: เท่ากันเป๊ะ = ตัวเดียวกันแน่นอน."""
    from fontTools.ttLib import TTFont
    from . import fontdb
    from .textedit import _system_fonts
    from .thaitext import _glyph_unicode_map
    out: dict = {}
    try:
        n, files = fontdb.norm(name), _system_fonts(); path = files.get(n) or files.get(n + "regular")      # รวม Sarabun ที่มากับโปรแกรม
        if path:
            data = open(path, "rb").read(); tt = TTFont(io.BytesIO(data), lazy=True, fontNumber=0); gs = tt.getGlyphSet()
            for g, u in _glyph_unicode_map(data).items():
                if u in MARKS or u in (AA, "\u0e33"):
                    out.setdefault(_key(outline(gs, tt.getGlyphName(g))), u)
    except Exception:
        pass
    out.pop((), None)
    return out


_key = lambda polys: tuple(tuple((round(x), round(y)) for x, y in c) for c in polys)


def _ring(polys: list, high: float) -> bool:
    """วงกลมเล็กสองเส้นศูนย์กลางเดียวกัน = ํ (ไม้โท/การันต์มีเส้นเลยวงออกไป สระอิแบบลายมือใหญ่กว่า)."""
    b = sorted((box([c]) for c in polys), key=lambda r: r[0] - r[2])
    if len(b) != 2:
        return False
    (x0, y0, x1, y1), (u0, v0, u1, v1) = b; w, h = x1 - x0, y1 - y0
    return 0.75 < w / max(h, 1) < 1.4 and h < 0.45 * high and abs(x0 + x1 - u0 - u1) < 0.2 * w and abs(y0 + y1 - v0 - v1) < 0.2 * h


def _suspects(doc, xref: int, kind: str, base: str, old: dict, memo: dict) -> tuple[dict, dict] | None:
    """-> ({รหัส: ค่าที่รู้แน่}, {รหัส: ความเหมือนกับเครื่องหมายแต่ละตัว}) ของรูปที่ตารางจดค่าผิด."""
    from fontTools.ttLib import TTFont
    cons = [c for c, u in old.items() if len(u) == 1 and "\u0e01" <= u <= "\u0e2e"]
    if len({old[c] for c in cons}) == len(cons):
        return None                            # ไฟล์ปกติ: ออกก่อนอ่านฟอนต์
    tt = TTFont(io.BytesIO(doc.extract_font(xref)[3]), lazy=True); gs = tt.getGlyphSet(); names = _names(doc, xref, kind, tt)
    polys = {c: p for c in cons if c in names and names[c] in gs and (p := _traced(tt, gs, names[c], memo))}
    tops = sorted(box(p)[3] for p in polys.values())
    if not tops:
        return None
    high = tops[len(tops) // 2]; italic = bool(re.search("italic|oblique", base, re.I))
    exact = _same_name(font_name(base)); sure, maybe = {}, {}
    level = {c: "up" if box(p)[1] > 0.75 * high else "down" if box(p)[3] < 0.2 * high else "" for c, p in polys.items()}
    real = {old[c] for c in polys if not level[c]}
    for c, p in polys.items():
        if level[c] and old[c] in real:        # พยัญชนะตัวเดียวกันมีรูปจริงอยู่แล้ว = รูปนี้เป็นเครื่องหมายที่เกาะอยู่
            if u := exact.get(_key(p)) or (level[c] == "up" and _ring(p, high) and "\u0e4d"):
                sure[c] = u
            elif level[c] == "up" or not _TAILED.match(old[c]):      # ใต้ ญ ฎ ฏ ฐ ฬ: บางฟอนต์แยกหางเป็นอีกชิ้น ไม่ใช่สระ
                s = _looks(picture(p), ABOVE if level[c] == "up" else BELOW, italic)
                if max(s.values(), default=0) >= 0.6:
                    maybe[c] = s
    if not sure and not maybe:
        return None                            # รูปซ้ำที่ถูกต้องอยู่แล้ว (ญ ฐ แบบมีหาง/ตัดหาง)
    rings = {old[c] for c in {*sure, *maybe} if level[c] == "up"}
    for c, p in polys.items():                 # 'จำ' = จ + ํ + า: ทั้ง ํ และ า ถูกจดว่า จ
        same = sorted(d for d in polys if old[d] == old[c] and not level[d])
        if not level[c] and old[c] in rings and len(same) > 1 and (kind == "Type0" or c != same[0]):      # Crystal ให้รหัสตามลำดับที่พบ: พยัญชนะมาก่อน า เสมอ
            if exact.get(_key(p)) == AA:
                sure[c] = AA
            else:
                maybe[c] = {old[c]: 0.9, AA: min(0.9, 0.1 + _looks(picture(p), AA, italic).get(AA, 0.5))}
    return sure, maybe


def cure(doc) -> tuple[int, str]:
    """แก้ตาราง ToUnicode ที่จดสระ/วรรณยุกต์เป็นพยัญชนะ -> (จำนวนรูปที่แก้, ค่าที่ใส่ไปแต่ยังไม่แน่ใจ)."""
    import pymupdf
    from .thaitext import FLAGS_TEXT, _fix_tounicode, _parse_cmap
    ill, seen, used_on, memo = {}, set(), [], {}
    for page in doc:
        fonts = page.get_fonts(); used_on.append({f[0] for f in fonts})
        for xref, ext, kind, base, *_ in fonts:
            if xref in seen or not xref or ext not in ("ttf", "otf", "cff") or kind not in ("Type0", "TrueType"):
                continue
            seen.add(xref); t, v = doc.xref_get_key(xref, "ToUnicode")
            if t != "xref":
                continue
            cmap = int(v.split()[0]); old = _parse_cmap(doc.xref_stream(cmap) or b"")
            try:
                if got := _suspects(doc, xref, kind, base, old, memo):
                    ill[xref] = (cmap, kind == "Type0", *got)
            except Exception:
                continue
    if not ill:
        return 0, ""
    # ฟอนต์ที่ใช้หน้าเดียวกัน = กลุ่มเดียวกัน คิดแยกทีละกลุ่ม: ไฟล์รวมใบแจ้งหนี้ร้อยใบมีฟอนต์ชุดใหม่ทุกใบ คิดรวมกัน = ช้าแบบทวีคูณ และรหัสชั่วคราวไม่พอ
    group: dict = {}
    for on in used_on:
        if on := on & ill.keys():
            g = set().union(*(group.get(x, {x}) for x in on)); group.update(dict.fromkeys(g, g))
    shapes, home = {}, {}                      # กลุ่ม -> รหัสชั่วคราว -> ความเหมือน / (ฟอนต์, รหัสในไฟล์)
    for x, (_, _, _, maybe) in ill.items():
        g = min(group.get(x, {x})); sh, ho = shapes.setdefault(g, {}), home.setdefault(g, {})
        for c, s in maybe.items():
            if len(ho) < 0x1700:               # E000-F6FF
                k = chr(0xE000 + len(ho)); sh[k], ho[k] = s, (x, c)
    code: dict = {}
    for ho in home.values():
        for k, (x, c) in ho.items():
            code.setdefault(x, {})[c] = k
    values, unsure = {}, set()
    if code:
        tmp = pymupdf.open("pdf", doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_NONE))
        for x, (cmap, two, sure, _) in ill.items():
            _fix_tounicode(tmp, cmap, {**sure, **code.get(x, {})}, two)
        tmp = pymupdf.open("pdf", tmp.tobytes()); runs: dict = {}
        for page, on in zip(tmp, used_on):
            if on := on & ill.keys():
                mine = runs.setdefault(min(group[min(on)]), {})
                for r in re.findall("[\u0e01-\u0e4e\ue000-\uf6ff]+", page.get_text(flags=FLAGS_TEXT)):
                    mine[r] = mine.get(r, 0) + 1
        for g, mine in runs.items():
            used = set("".join(mine)); got, doubt = solve(mine, {k: s for k, s in shapes[g].items() if k in used})      # ไม่ได้ใช้ในหน้าไหน = ไม่มีหลักฐานจากคำ ไม่แตะ
            values.update({home[g][k]: v for k, v in got.items()}); unsure |= {got[k] for k in doubt}
    n = 0
    for x, (cmap, two, sure, _) in ill.items():
        put = {**sure, **{c: values[x, c] for c in code.get(x, {}) if (x, c) in values}}
        n += _fix_tounicode(doc, cmap, put, two) if put else 0
    return n, "".join(sorted(unsure))
