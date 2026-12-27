"""เขียนไฟล์ของผู้ใช้ให้ปลอดภัย (รวมไดรฟ์เครือข่าย): ครบทั้งไฟล์ หรือไฟล์เดิมไม่เปลี่ยนเลย.

ทุกที่ที่บันทึก/ส่งออกทับไฟล์ได้ ต้องใช้ put() ห้าม doc.save(ที่อยู่ของผู้ใช้) ตรงๆ:
เน็ตหลุดหรือดิสก์เต็มกลางทาง ไฟล์เดิมจะเหลือครึ่งเดียว.
"""
from __future__ import annotations

import errno
import hashlib
import os
import re
import time
import uuid
from pathlib import Path

CHUNK = 4 * 2 ** 20
TRIES = 6                       # โปรแกรมกันไวรัส/ตัวทำดัชนีจับไฟล์ไว้ชั่วครู่: ลองใหม่ ไม่ถึง 1 วินาที
_left: set[Path] = set()        # ไฟล์ชั่วคราวที่ลบไม่ได้เพราะไดรฟ์หลุด: ลบให้ครั้งหน้า


def digest(data) -> str:
    return hashlib.blake2b(data, digest_size=16).hexdigest()


def stamp(path) -> tuple | None:
    """ลายนิ้วมือของไฟล์บนดิสก์ (เวลาแก้, ขนาด). ไม่มีไฟล์/ติดต่อไม่ได้ = None."""
    try:
        s = os.stat(path)
        return s.st_mtime_ns, s.st_size
    except OSError:
        return None


def same(a, b) -> bool:
    """สองที่อยู่นี้คือไฟล์เดียวกันไหม. ไดรฟ์กลางเรียกได้สองชื่อ (Z:\\งาน = \\\\server\\งาน): ชื่อไฟล์ตรงกันจึงถามระบบ
    (ไม่ถามทุกไฟล์: ไดรฟ์ที่หลุดอยู่ทำให้โปรแกรมค้างรอ)."""
    x, y = (os.path.normcase(os.path.abspath(p)) for p in (a, b))
    if x == y:
        return True
    if os.path.basename(x) != os.path.basename(y):
        return False
    try:
        return os.path.samefile(a, b)
    except OSError:                     # ยังไม่มีไฟล์ / ติดต่อไม่ได้
        return False


def _forget(tmp: Path) -> None:
    try:
        tmp.unlink(missing_ok=True); _left.discard(tmp)
    except OSError:
        _left.add(tmp)


def put(path, data) -> str:
    """เขียน data ลง path แล้วคืน digest(data). เขียนไม่สำเร็จ = OSError และไฟล์เดิมยังเหมือนเดิม.
    ชื่อไฟล์ชั่วคราวสุ่มทุกครั้ง: สองคนบันทึกพร้อมกันไม่เขียนลงไฟล์เดียวกัน และไม่ทับไฟล์ .tmp ของผู้ใช้."""
    path = Path(path); tmp = path.with_name(f"~{uuid.uuid4().hex[:8]}.tmp"); view = memoryview(data)
    try:
        with open(tmp, "xb") as f:
            for k in range(0, len(view), CHUNK):
                f.write(view[k:k + CHUNK])
            f.flush()
            try:
                os.fsync(f.fileno())                 # ให้ถึงเครื่องปลายทางจริงก่อนแทนไฟล์เดิม
            except OSError as e:
                if e.errno not in (errno.EINVAL, getattr(errno, "ENOTSUP", errno.EINVAL)):      # ที่เก็บบางแบบไม่มีคำสั่งนี้
                    raise
        if tmp.stat().st_size != len(view):
            raise OSError(errno.EIO, "file is not complete")
        for k in range(TRIES):
            try:
                os.replace(tmp, path); break
            except PermissionError:
                if k == TRIES - 1:
                    raise
                time.sleep(0.15)
    except BaseException:
        _forget(tmp)
        raise
    for old in [t for t in _left if t.parent == path.parent]:
        _forget(old)
    return digest(view)


def changed(path, was: tuple | None, was_digest: str | None) -> str:
    """ไฟล์บนดิสก์เทียบกับตอนที่เราเปิด/บันทึกล่าสุด: '' = เหมือนเดิม, 'changed' = คนอื่นแก้, 'gone' = ถูกย้าย/ลบ.
    เวลาแก้อย่างเดียวเชื่อไม่ได้บนไดรฟ์เครือข่าย (ปัดเศษ/ขยับเอง): เวลาต่างแล้วดูเนื้อไฟล์จริงก่อนบอกว่าถูกแก้."""
    now = stamp(path)
    if now is None:
        return "gone"
    if now == was:
        return ""
    if was_digest:
        try:
            if digest(Path(path).read_bytes()) == was_digest:
                return ""
        except OSError:
            pass
    return "changed"


def why(e: BaseException) -> str:
    """เหตุที่เขียนไม่ได้ เป็นคำที่ผู้ใช้เข้าใจ (ข้อความระบบอยู่ในบันทึกการทำงาน)."""
    win, no = getattr(e, "winerror", None), getattr(e, "errno", None)
    if win in (32, 33):
        return "ไฟล์นี้เปิดอยู่ในโปรแกรมอื่น หรือมีคนอื่นเปิดใช้อยู่"
    if win in (39, 112, 1295) or no in (errno.ENOSPC, getattr(errno, "EDQUOT", -1), errno.EFBIG):
        return "ที่เก็บไฟล์เต็ม หรือใช้เกินโควตา"
    if win == 206 or win in (2, 3) and any(len(os.path.abspath(str(f))) > 259 for f in (getattr(e, "filename", None), getattr(e, "filename2", None)) if f):      # Windows บอกว่า "ไม่พบโฟลเดอร์" ทั้งที่แค่ยาวไป
        return "ที่อยู่กับชื่อไฟล์รวมกันยาวเกินที่ Windows รับได้ (259 ตัวอักษร) — ตั้งชื่อให้สั้นลง หรือบันทึกในโฟลเดอร์ที่ตื้นกว่านี้"
    if win in (3, 53, 54, 55, 59, 64, 65, 67, 121, 1231, 1232, 1236) or no in (errno.ENOENT, errno.EIO, errno.EHOSTUNREACH, errno.ENETUNREACH, errno.ETIMEDOUT, getattr(errno, "ESTALE", -1)):
        return "ติดต่อที่เก็บไฟล์ไม่ได้ — ไดรฟ์เครือข่ายหลุด หรือโฟลเดอร์ถูกย้าย"
    if win in (5, 19) or no in (errno.EACCES, errno.EPERM, errno.EROFS):
        return "ไม่มีสิทธิ์เขียนที่นี่ ไฟล์เป็นแบบอ่านอย่างเดียว หรือเปิดอยู่ในโปรแกรมอื่น"
    return str(e)


_RANGE = re.compile(rb"/ByteRange\s*\[\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*\]")


def is_signed(data) -> bool:
    """มีลายเซ็นดิจิทัลที่ยังไม่ถูกทำลาย (ช่วงไบต์ที่เซ็นยังตรงกับไฟล์นี้). เขียนไฟล์ใหม่ = ช่วงไบต์ขยับ ลายเซ็นใช้ไม่ได้."""
    for m in _RANGE.finditer(data):
        a, b, c, d = map(int, m.groups())
        if a == 0 and b < c and c + d <= len(data) and data[b:b + 1] == b"<" and data[c - 1:c] == b">":
            return True
    return False
