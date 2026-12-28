"""ภาษาที่ OCR อ่าน: เลือกเองได้ไม่เกิน 3 ภาษา หรือปล่อยอัตโนมัติ (ไทย + อังกฤษ และเติมจีนให้เองเมื่อเจอ).

อักษรจีน/ญี่ปุ่น/เกาหลี ไม่อ่านรวมกับไทยในรอบเดียว: Tesseract เลือกภาษาทีละบรรทัด จีนที่อยู่กลางบรรทัดไทยจึงกลายเป็นไทยหรืออังกฤษมั่วๆ
(วัดกับเอกสารสมมติ 21 หน้า: อ่านรวมรอบเดียวจีนที่ปนไทยถูก 88% แยกอ่านแล้วค่อยรวมผลถูก 98%). วิธีที่ใช้: อ่านไทย + อังกฤษทั้งหน้าก่อน
ถ้ามีจุดที่อ่านไม่ออก ลองอ่านเฉพาะจุดนั้นด้วยภาษาอื่น ถ้าใช่จึงอ่านทั้งหน้าอีกรอบด้วยภาษานั้นภาษาเดียว แล้วแทนเฉพาะจุดที่มั่นใจกว่า — คำไทยที่อ่านชัดแล้วไม่ถูกแตะ.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from pathlib import Path

AUTO = "auto"
MOST = 3                     # มากกว่านี้ช้าลงและอ่านผิดเพิ่ม (6 ภาษา: คำที่เคยถูกเปลี่ยนไป 11 จาก 949 คำ)
NAMES = {"tha": "ไทย", "eng": "อังกฤษ", "chi_sim": "จีน (ตัวย่อ)", "chi_tra": "จีน (ตัวเต็ม)", "jpn": "ญี่ปุ่น", "kor": "เกาหลี", "vie": "เวียดนาม"}
SHORT = {**NAMES, "chi_sim": "จีน"}
_HAN = r"\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
_KANA = r"\u3040-\u30ff\u31f0-\u31ff\uff66-\uff9f"
_HANGUL = r"\uac00-\ud7af\u1100-\u11ff\u3130-\u318f"
WIDE = _HAN + _KANA + _HANGUL                  # ตัวอักษรที่ฟอนต์ไทย/ละตินไม่มี
NO_SPACE = _HAN + _KANA + r"\u3000-\u303f\uff00-\uff65"       # เขียนติดกันไม่เว้นวรรค (เกาหลีเว้น)
_OF = {"chi_sim": re.compile(f"[{_HAN}]"), "chi_tra": re.compile(f"[{_HAN}]"), "jpn": re.compile(f"[{_HAN}{_KANA}]"), "kor": re.compile(f"[{_HANGUL}]")}
_TH = re.compile("[\u0e01-\u0e5b]")
# หน้าตาเหมือนช่องติ๊ก เส้นตาราง ขีด กากบาท: แบบฟอร์มราชการไทยมี □ เต็มหน้า ถูกอ่านเป็น 口 มั่นใจ 88% -> ไม่นับเป็นหลักฐานว่ามีภาษานั้น
_SHAPES = set("口囗日曰目田回由甲申中凸凹皿四一二三亖十丁丨丶丿亅乙人入八个小工上下土士王干千了卜几儿冂凵山川门門乂义ロニハトノヘーーミ三ㅁㅇㅣㅡㅂㄱㄴㄷ")


def have(tessdata) -> list[str]:
    """ภาษาที่มีโมเดลอยู่จริง."""
    return [k for k in NAMES if tessdata and (Path(tessdata) / f"{k}.traineddata").exists()]


def clean(langs, tessdata=None) -> list[str]:
    """รายการที่ใช้ได้จริง: เรียงตามลำดับในหน้าจอ ไม่เกิน 3 ไม่มีจีนสองแบบพร้อมกัน."""
    out = [k for k in NAMES if k in langs and (tessdata is None or k in have(tessdata))]
    if "chi_sim" in out and "chi_tra" in out:
        out.remove("chi_tra")
    return out[:MOST]


def plan(language: str) -> tuple[str, list[str], bool]:
    """-> (ภาษาที่อ่านทั้งหน้ารอบแรก, ภาษาที่อ่านแยกทีละภาษา, อัตโนมัติไหม)."""
    if language == AUTO:
        return "tha+eng", ["chi_sim"], True
    ks = language.split("+")
    base = sorted((k for k in ks if k not in _OF), key=lambda k: k != "vie")      # เวียดนามต้องนำ: ถ้าอังกฤษมาก่อน เครื่องหมายบนตัวอักษรหาย (ถูก 82% -> 96%)
    return ("+".join(base), [k for k in ks if k in _OF], False) if base else (language, [], False)


# ---------------------------------------------------------------- รวมผลสองรอบ
_len = lambda w: max(1, len(w["text"]))
_sure = lambda ws: sum(_len(w) * w["conf"] for w in ws) / sum(map(_len, ws)) if ws else 0.0


def _box(ws: list[dict]) -> tuple:
    return (min(w["x"] for w in ws), min(w["y"] for w in ws), max(w["x"] + w["w"] for w in ws), max(w["y"] + w["h"] for w in ws))


def _on(w: dict, b: tuple) -> float:
    """ส่วนของคำ w (ตามแนวนอน) ที่ทับกรอบ b ในบรรทัดเดียวกัน."""
    x = min(w["x"] + w["w"], b[2]) - max(w["x"], b[0])
    y = min(w["y"] + w["h"], b[3]) - max(w["y"], b[1])
    return x / max(1, w["w"]) if x > 0 and y > 0.3 * min(w["h"], b[3] - b[1]) else 0.0


def _runs(row: list[dict], rx) -> list[list[dict]]:
    """คำของภาษานั้นที่อยู่ติดกันในบรรทัด."""
    out, cur = [], []
    for w in row:
        if not rx.search(w["text"]):
            cur = []
            continue
        if not cur or w["x"] - (cur[-1]["x"] + cur[-1]["w"]) > 1.5 * max(w["h"], cur[-1]["h"]):
            cur = []; out.append(cur)
        cur.append(w)
    return out


def unread(words: list[dict], h: float) -> list[tuple]:
    """กรอบของจุดที่รอบแรกอ่านไม่ออก (หน้าไทย/อังกฤษที่ชัดไม่มีเลย). คำที่ไม่มั่นใจซึ่งห่างกันไม่เกิน 3 ตัวอักษร = จุดเดียวกัน."""
    rows, out = defaultdict(list), []
    for w in words:
        if w["conf"] < 60 and w["h"] >= 0.5 * h and re.search(r"[^\W_]|[#%&£¥]", w["text"]):
            rows[w["line"]].append(w)
    for row in rows.values():
        cur = []
        for w in sorted(row, key=lambda w: w["x"]):
            if cur and w["x"] - (cur[-1]["x"] + cur[-1]["w"]) > 3 * h:
                out.append(_box(cur)); cur = []
            cur.append(w)
        out.append(_box(cur))
    out = [b for b in out if b[2] - b[0] >= 1.2 * h and b[3] - b[1] <= 4 * h]
    return sorted(sorted(out, key=lambda b: b[0] - b[2])[:40], key=lambda b: b[1])


def _real(ws: list[dict], rx) -> int:
    """จำนวนตัวอักษรของภาษานั้นที่ไม่ใช่แค่รูปทรง (□ ─ ┼)."""
    return sum(c not in _SHAPES for w in ws for c in rx.findall(w["text"]))


def _proven(runs: list[list[dict]], rx) -> bool:
    return any(_real(r, rx) >= 2 and _sure(r) >= 75 for r in runs) or sum(_real(r, rx) for r in runs) >= 4


def hint(words: list[dict], lang: str) -> bool:
    """ลองอ่านเฉพาะจุดที่อ่านไม่ออกแล้วน่าจะเป็นภาษา lang ไหม (คุ้มที่จะอ่านทั้งหน้าอีกรอบ — merge ยังตรวจหลักฐานเองอีกชั้น)."""
    return sum(_real([w], _OF[lang]) for w in words if w["conf"] >= 60) >= 2


def merge(words: list[dict], other: list[dict], lang: str, known: bool) -> list[dict]:
    """แทนจุดที่ภาษา lang อ่านได้มั่นใจกว่า. known = ผู้ใช้เลือกภาษานี้เอง (ไม่ต้องพิสูจน์ก่อนว่ามีจริง)."""
    rx, rows = _OF[lang], defaultdict(list)
    for w in sorted(other, key=lambda w: w["x"]):
        rows[w["line"]].append(w)
    n = lambda ws: sum(len(rx.findall(w["text"])) for w in ws)
    real = lambda ws: _real(ws, rx)
    sure, single = [], []
    for key, row in rows.items():
        for r in _runs(row, rx):
            under = [w for w in words if _on(w, _box(r)) > 0.5]
            c, old = _sure(r), _sure(under)
            if any(w.get("lang") for w in under) and old >= c - 3:
                continue                              # ภาษาที่อ่านก่อนหน้าได้จุดนี้ไปแล้ว และมั่นใจกว่า
            if n(r) >= 2 and real(r) and c >= 55 and old < min(92, max(c + 5, 80)):
                sure.append((key, r, c))
            elif c >= 70:
                single.append((key, r, c, old, under))
    if not known and not _proven([r for _, r, _ in sure], rx):
        return words
    lines = {key for key, *_ in sure}
    for key, r, c, old, under in single:              # ตัวเดียว (年 月 日 双): ในบรรทัดที่เจอแล้ว หรือที่เดิมอ่านไม่ออก; ทับคำไทยที่อ่านชัด = ไม่ใช่
        if not any(_TH.search(w["text"]) and w["conf"] >= 80 for w in under) and ((key in lines and c >= 85) or (real(r) and c >= 85 and old < 70)):
            sure.append((key, r, c)); lines.add(key)
    out = list(words)
    for key in lines:
        mine, row = [w for k, r, _ in sure if k == key for w in r], rows[key]
        box = _box(row)
        here = [w for w in out if _on(w, box) > 0.5]
        spot = lambda w, part: any(_on(w, _box([m])) > part or _on(m, _box([w])) > 0.5 for m in mine)
        thai = _runs(sorted((w for w in here if w["conf"] >= 85 and not spot(w, 0.3)), key=lambda w: w["x"]), _TH)
        tall = sorted(w["h"] for w in here + mine)[(len(here) + len(mine)) * 3 // 4]
        if any((b := _box(r))[2] - b[0] >= 1.3 * tall for r in thai):
            gone = [w for w in here if spot(w, 0.3)]  # บรรทัดไทยที่มีจีนแทรก: แทนเฉพาะจุด
            new = mine + [w for w in row if not rx.search(w["text"]) and w["conf"] >= 50 and any(_on(w, _box([g])) > 0.5 for g in gone)]
        else:                                         # บรรทัดของภาษานั้นทั้งบรรทัด: ใช้รอบสองทั้งบรรทัด เว้นตัวเลข/อังกฤษที่รอบแรกอ่านชัด
            gone = here
            for r in _runs(row, rx):                  # รอบแรกอ่านจีนเป็นคำอังกฤษด้วยความมั่นใจพอๆ กัน ('日期:' -> 'HER:'): บรรทัดนี้เป็นจีนแล้ว เชื่อจีน
                old = _sure([w for w in here if _on(w, _box(r)) > 0.5])
                mine += [w for w in r if not any(w is m for m in mine)] if n(r) >= 2 and real(r) and _sure(r) >= max(80, old - 5) else []
            better = lambda w: w["conf"] >= 80 or w["conf"] >= max((o["conf"] for o in row if _on(o, _box([w])) > 0.3), default=101)
            keep = [w for w in here if better(w) and not _TH.search(w["text"]) and not spot(w, 0.1)]
            new = keep + [w for w in row if rx.search(w["text"]) or not any(_on(w, _box([k])) > 0.3 or _on(k, _box([w])) > 0.3 for k in keep)]
        near = Counter(w["line"] for w in gone or here)
        at = near.most_common(1)[0][0] if near else (max((w["line"][0] for w in out), default=0) + 1, *key[1:])
        ids = {id(w) for w in gone}
        out = [w for w in out if id(w) not in ids] + [{**w, "line": at, **({"lang": lang} if rx.search(w["text"]) else {})} for w in new]
    return out


def found(lines: list[dict]) -> dict[str, int]:
    """ภาษาที่อ่านแยก -> จำนวนจุดที่เจอ (จากบรรทัดผลลัพธ์)."""
    return dict(Counter(k for ln in lines for k in ln.get("langs", ())))


def label(langs, sep: str = " + ") -> str:
    from .i18n import tr
    return sep.join(tr(SHORT[k]) for k in NAMES if k in langs)
