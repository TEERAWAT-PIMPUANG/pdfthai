"""สำรองงานที่ยังไม่บันทึก: เก็บสำเนาไฟล์ที่แก้ค้างไว้ในเครื่อง ถ้าโปรแกรมล้ม/ไฟดับ เปิดใหม่แล้วกู้คืนได้.

- 1 ครั้งที่เปิดโปรแกรม = 1 โฟลเดอร์ (มีไฟล์ lock ที่ระบบปฏิบัติการปลดให้เองเมื่อโปรเซสตาย) โฟลเดอร์ที่ไม่มีใครล็อก = งานค้างจากครั้งก่อน
- บันทึก/ปิดไฟล์ตามปกติ = ลบสำเนาทันที. ไฟล์มีรหัสผ่าน = สำเนาเข้ารหัสด้วยรหัสเดิม
- เก็บใน LOCALAPPDATA (ไม่ใช่ APPDATA ที่บางองค์กรซิงก์ขึ้นเซิร์ฟเวอร์). เขียนไฟล์ในเธรดเดียวตามลำดับ ไม่หน่วงหน้าจอ"""
from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path


def root() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "PDFThai" / "recovery"


def _lock(folder: Path):
    """ล็อกโฟลเดอร์. คืน handle (ต้องเก็บไว้) หรือ None ถ้ามีโปรเซสอื่นใช้อยู่."""
    f = open(folder / "lock", "a+b")
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0); msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except OSError:
        f.close()
        return None


def _put(path: Path, data: bytes) -> None:
    """เขียนให้ถึงดิสก์จริงก่อนค่อยแทนไฟล์เดิม (ไฟดับกลางทาง สำเนาก่อนหน้ายังอยู่)."""
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path)


class Store:
    """งานค้างของโปรแกรมที่เปิดอยู่ตอนนี้."""

    def __init__(self):
        self.dir: Path | None = None
        self.lock = None
        self.pool = ThreadPoolExecutor(1, thread_name_prefix="recovery")

    def _write(self, key: str, data: bytes, meta: dict) -> None:
        if self.dir is None or not self.dir.exists():
            self.close_lock()
            d = root() / f"{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
            d.mkdir(parents=True); self.lock = _lock(d); self.dir = d
        _put(self.dir / f"{key}.pdf", data)
        _put(self.dir / f"{key}.json", json.dumps(meta, ensure_ascii=False).encode("utf-8"))

    def save(self, key: str, data: bytes, meta: dict) -> Future:
        return self.pool.submit(self._write, key, data, meta)

    def _drop(self, key: str) -> None:
        if self.dir is None:
            return
        for ext in (".json", ".pdf", ".json.tmp", ".pdf.tmp"):
            (self.dir / (key + ext)).unlink(missing_ok=True)
        if not any(self.dir.glob("*.pdf")):              # ไม่มีงานค้างแล้ว: ไม่ทิ้งโฟลเดอร์ว่างไว้
            self.close_lock(); shutil.rmtree(self.dir, ignore_errors=True); self.dir = None

    def drop(self, key: str) -> Future:
        return self.pool.submit(self._drop, key)

    def close_lock(self) -> None:
        if self.lock is not None:
            self.lock.close(); self.lock = None


STORE = Store()


@dataclass
class Orphan:
    """ไฟล์ค้าง 1 ไฟล์จากครั้งก่อน."""
    pdf: Path
    meta: dict

    @property
    def name(self) -> str:
        return self.meta.get("name") or self.pdf.name

    @property
    def when(self) -> float:
        return float(self.meta.get("time") or self.pdf.stat().st_mtime)

    def target(self) -> Path | None:
        """ที่ที่จะบันทึกหลังกู้คืน: ไฟล์เดิม — แต่ถ้าไฟล์เดิมถูกเปลี่ยนหลังจากนั้น ใช้ชื่อใหม่ ไม่ทับของใหม่กว่า."""
        p = self.meta.get("path")
        if not p:
            return None
        p = Path(p); disk = self.meta.get("disk")
        if stamp(p) in (None, tuple(disk) if disk else None):
            return p
        k, q = 1, p.with_name(f"{p.stem}_recovered.pdf")
        while q.exists():
            k += 1; q = p.with_name(f"{p.stem}_recovered{k}.pdf")
        return q

    def remove(self) -> None:
        self.pdf.unlink(missing_ok=True); self.pdf.with_suffix(".json").unlink(missing_ok=True)
        d = self.pdf.parent
        if not any(d.glob("*.pdf")):
            shutil.rmtree(d, ignore_errors=True)


def stamp(path) -> tuple | None:
    """ลายนิ้วมือของไฟล์บนดิสก์ (เวลาแก้, ขนาด) — ใช้ดูว่าไฟล์เดิมถูกโปรแกรมอื่นเปลี่ยนไหม."""
    try:
        s = os.stat(path)
        return s.st_mtime_ns, s.st_size
    except OSError:
        return None


def orphans() -> list[Orphan]:
    """งานค้างของครั้งก่อนๆ ใหม่สุดก่อน (ข้ามโฟลเดอร์ที่โปรแกรมอีกตัวยังใช้อยู่)."""
    out = []
    try:
        dirs = [d for d in root().iterdir() if d.is_dir() and d != STORE.dir]
    except OSError:
        return []
    for d in dirs:
        try:
            h = _lock(d)
            if h is None:
                continue
            h.close()
            found = []
            for f in d.glob("*.pdf"):
                try:
                    meta = json.loads(f.with_suffix(".json").read_text(encoding="utf-8"))
                except Exception:
                    meta = {}                       # รายละเอียดหาย แต่ตัวไฟล์ยังอยู่: ให้กู้ได้
                if f.stat().st_size:
                    found.append(Orphan(f, meta if isinstance(meta, dict) else {}))
            if found:
                out += found
            else:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            continue
    return sorted(out, key=lambda o: -o.when)
