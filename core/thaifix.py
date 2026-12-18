"""ซ่อมคำไทยที่ OCR อ่านวรรณยุกต์/สระบน-ล่างหลุดหรือผิด (เช่น 'ทังสืน' -> 'ทั้งสิ้น', 'เลขที' -> 'เลขที่').

หลักการ: Tesseract มักอ่านพยัญชนะถูก แต่เครื่องหมายเล็กๆ บน-ล่างหาย/สลับ
-> เทียบ "โครง" ของคำ (ตัดเครื่องหมายบน-ล่างออก) กับพจนานุกรม แล้วเลือกการตัดคำทั้งช่วง
ที่ต้องแก้น้อยที่สุด (แก้เฉพาะเครื่องหมาย ไม่แตะพยัญชนะ ตัวเลข หรือภาษาอังกฤษ).
ข้อความที่ถูกอยู่แล้วต้องไม่ถูกแก้ (ทดสอบกับข้อความไทยจริงใน selftest).
"""
from __future__ import annotations

import re
from functools import lru_cache

# เครื่องหมายที่ Tesseract ทำหล่น/สลับบ่อย: ไม้หันอากาศ สระบน สระล่าง วรรณยุกต์ ไม้ไต่คู้ การันต์ นิคหิต
_MARKS = "\u0e31\u0e34\u0e35\u0e36\u0e37\u0e38\u0e39\u0e3a\u0e47\u0e48\u0e49\u0e4a\u0e4b\u0e4c\u0e4d"
_STRIP = str.maketrans({c: None for c in _MARKS} | {"\u0e33": "\u0e32"})   # ำ อ่านเป็น า บ่อย
_RUN = re.compile("[\u0e01-\u0e4e]+")
_MAXLEN = 24
# แบบจำลองความน่าจะเป็น: ต้นทุนคำ = -ln(ความถี่ของคำ) (คำที่ใช้บ่อยถูก), แก้เครื่องหมาย 1 ตัว = EDIT,
# ตัวอักษรนอกพจนานุกรม (ชื่อเฉพาะ) = UNK ต่อตัว — ค่าปรับจากชุดทดสอบ OCR + ข้อความไทยที่ถูกอยู่แล้ว
EDIT, UNK, FLOOR = 3.0, 14.0, 1.0


def skeleton(s: str) -> str:
    return s.translate(_STRIP)


@lru_cache(maxsize=1)
def _lexicon():
    """(ต้นทุนของคำ, โครงคำ -> [คำ] เรียงจากใช้บ่อย)."""
    import math
    from pythainlp.corpus import thai_words
    try:
        from pythainlp.corpus.tnc import word_freqs
        freq = {w: n for w, n in word_freqs() if _RUN.fullmatch(w)}
    except Exception:
        freq = {}
    total = sum(freq.values()) + 1
    cost = {w: -math.log((freq.get(w, 0) + FLOOR) / total) for w in thai_words() if _RUN.fullmatch(w)}
    cost.update((w, -math.log((n + FLOOR) / total)) for w, n in freq.items() if n >= 5)
    idx: dict[str, list] = {}
    for w in sorted(cost, key=cost.get):
        idx.setdefault(skeleton(w), []).append(w)
    return cost, idx


_UP = set("\u0e34\u0e35\u0e36\u0e37")        # ิ ี ึ ื  อ่านสลับกันบ่อย
_TONE = set("\u0e48\u0e49\u0e4a\u0e4b")      # ่ ้ ๊ ๋
_INF = float("inf")


def _clusters(s: str):
    """แยกเป็น [ตัวหลัก, เครื่องหมายที่ตามมา]."""
    out = []
    for ch in s:
        if ch in _MARKS and out:
            out[-1][1] += ch
        else:
            out.append([ch, ""])
    return out


def _mark_cost(a: str, b: str) -> float:
    """ต้นทุนแปลงเครื่องหมายที่ OCR อ่านได้ (a) เป็นของคำจริง (b): เติมที่หล่น = 1, สลับในกลุ่มที่คล้ายกัน = 1,
    ลบเครื่องหมายที่ OCR อ่านได้ = ไม่อนุญาต (OCR แทบไม่เคยเห็นเครื่องหมายที่ไม่มีอยู่จริง)."""
    if a == b:
        return 0.0
    n, m = len(a), len(b)
    d = [[_INF] * (m + 1) for _ in range(n + 1)]
    d[0] = [float(j) for j in range(m + 1)]
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            x, y = a[i - 1], b[j - 1]
            sub = 0.0 if x == y else (1.5 if x in _UP and y in _UP else 1.0 if x in _TONE and y in _TONE else _INF)
            d[i][j] = min(d[i - 1][j - 1] + sub, d[i][j - 1] + 1.0)
    return d[n][m]


def _dist(seg: str, word: str) -> float:
    """ต้นทุนแก้ seg (ผล OCR) ให้เป็น word — โครงเหมือนกันแล้ว ต่างกันแค่เครื่องหมาย และ า/ำ."""
    ca, cb = _clusters(seg), _clusters(word)
    if len(ca) != len(cb):
        return _INF
    t = 0.0
    for (ba, ma), (bb, mb) in zip(ca, cb):
        if ba != bb:
            if not (ba == "\u0e32" and bb == "\u0e33"):    # า ที่จริงคือ ำ
                return _INF
            t += 1.5
        t += _mark_cost(ma, mb)
        if t == _INF:
            return t
    return t


def _fix_run(run: str, cost, idx, max_edit: int, edit: float, unk: float) -> str:
    n = len(run)
    inf = float("inf")
    best = [0.0] + [inf] * n
    back: list = [None] * (n + 1)
    for i in range(n):
        if best[i] == inf:
            continue
        c = best[i] + unk          # ตัวอักษรนอกพจนานุกรม (ชื่อเฉพาะ ทับศัพท์): ปล่อยไว้ตามเดิม
        if c < best[i + 1]:
            best[i + 1], back[i + 1] = c, (i, run[i])
        for j in range(i + 1, min(n, i + _MAXLEN) + 1):
            seg = run[i:j]
            sk = skeleton(seg)
            cs = idx.get(sk)
            if not cs:
                continue
            for w in cs[:60]:
                d = 0 if w == seg else _dist(seg, w)
                if d > max_edit or (d and len(sk) < 2):
                    continue
                c = best[i] + cost[w] + d * edit
                if c < best[j]:
                    best[j], back[j] = c, (i, w)
    out, j = [], n
    while j > 0:
        i, s = back[j]
        out.append(s); j = i
    return "".join(reversed(out))


def fix_thai(text: str, max_edit: int = 2, edit: float = None, unk: float = None) -> str:
    """ซ่อมทุกช่วงอักษรไทยในข้อความ; ส่วนที่ไม่ใช่ไทยไม่ถูกแตะ."""
    if not _RUN.search(text):
        return text
    try:
        cost, idx = _lexicon()
    except Exception:
        return text
    e, u = EDIT if edit is None else edit, UNK if unk is None else unk
    return _RUN.sub(lambda m: _fix_run(m.group(0), cost, idx, max_edit, e, u), text)
