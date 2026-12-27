"""รายชื่อไฟล์ที่เปิดล่าสุด (เก็บในไฟล์ตั้งค่าของเครื่อง เฉพาะที่อยู่ไฟล์ + เวลา)."""
from __future__ import annotations

import os
import time
from pathlib import Path

from .i18n import _load, keep, put

MAX = 15


def _key(p) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def items() -> list[tuple[str, float]]:
    """[(ที่อยู่ไฟล์, เวลาที่เปิด)] ล่าสุดก่อน. ไม่เช็กว่าไฟล์ยังอยู่ไหม (ไดรฟ์เครือข่ายที่หลุดจะทำให้หน้าจอค้าง)."""
    out = []
    rows = _load().get("recent", [])
    for x in rows if isinstance(rows, list) else []:
        if isinstance(x, list) and len(x) == 2 and isinstance(x[0], str) and isinstance(x[1], (int, float)):
            out.append((x[0], float(x[1])))
    keep(*(p for p, _t in out[:MAX]))
    return out[:MAX]


def _save(rows) -> None:
    put(recent=[list(r) for r in rows][:MAX])


def add(path) -> None:
    keep(os.path.abspath(str(path)))
    _save([(os.path.abspath(str(path)), time.time())] + [r for r in items() if _key(r[0]) != _key(path)])       # จำไม่ได้ ไม่ใช่เหตุให้เปิดไฟล์ไม่ได้


def remove(path) -> None:
    _save([r for r in items() if _key(r[0]) != _key(path)])


def clear() -> None:
    _save([])


def ago(t: float) -> str:
    """เวลาแบบอ่านง่าย."""
    now, d = time.localtime(), time.localtime(t)
    hm = time.strftime("%H:%M", d)
    if d[:3] == now[:3]:
        return f"วันนี้ {hm}"
    if d[:3] == time.localtime(time.time() - 86400)[:3]:
        return f"เมื่อวาน {hm}"
    return time.strftime("%d/%m/%Y ", d) + hm


def folder(path: str) -> str:
    return str(Path(path).parent)
