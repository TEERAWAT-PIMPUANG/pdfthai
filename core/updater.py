"""อัปเดตตัวเองจาก GitHub Releases — โหลดเฉพาะไฟล์ที่เปลี่ยน.

1. ถาม GitHub ว่ารุ่นล่าสุดคืออะไร
2. อ่าน "สารบัญ" ของ zip บนเซิร์ฟเวอร์ (HTTP Range) — ไม่ต้องโหลดทั้งก้อน
3. เทียบ CRC32 กับไฟล์ในเครื่อง -> โหลดเฉพาะไฟล์ที่ต่าง ไปไว้ในโฟลเดอร์ _update
4. ปิดโปรแกรม -> สคริปต์ย้ายไฟล์ทับ -> เปิดโปรแกรมใหม่
ถ้าเซิร์ฟเวอร์/proxy ไม่รองรับ Range จะโหลดทั้ง zip แทน
"""
from __future__ import annotations

import io
import json
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .paths import app_dir

REPO = "TEERAWAT-PIMPUANG/pdfthai"
ASSET = "PDFThai-windows.zip"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
UA = {"User-Agent": "PDFThai-updater"}
UPDATE_DIR = "_update"
SKIP = {"selftest.txt"}


def _ctx():
    return ssl.create_default_context()  # Windows: ใช้ใบรับรองจาก Windows (รองรับ proxy องค์กร)


def parse_version(v: str) -> tuple:
    out = []
    for part in v.lstrip("vV").split("."):
        try:
            out.append(int(part))
        except ValueError:
            out.append(0)
    return tuple(out)


@dataclass
class Release:
    version: str
    notes: str
    url: str
    size: int
    page: str


def latest_release(timeout: float = 10) -> Release | None:
    req = urllib.request.Request(API, headers={**UA, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout, context=_ctx()) as r:
        d = json.load(r)
    for a in d.get("assets", []):
        if a["name"] == ASSET:
            return Release(d["tag_name"].lstrip("v"), d.get("body") or "", a["browser_download_url"],
                           a["size"], d.get("html_url", ""))
    return None


class HttpRangeFile(io.RawIOBase):
    """ไฟล์บนเว็บที่ seek/read ได้ด้วย HTTP Range — ให้ zipfile อ่านได้เหมือนไฟล์ในเครื่อง."""

    def __init__(self, url: str, size: int, on_bytes: Callable[[int], None] | None = None):
        super().__init__()
        self.url, self.size, self.pos, self.on_bytes = url, size, 0, on_bytes
        # ตามลิงก์ redirect ครั้งเดียว (ลิงก์จริงมีอายุ ~1 ชม.)
        req = urllib.request.Request(url, headers={**UA, "Range": "bytes=0-0"})
        with urllib.request.urlopen(req, timeout=30, context=_ctx()) as r:
            if r.status != 206:
                raise OSError("เซิร์ฟเวอร์ไม่รองรับการโหลดบางส่วน")
            self.url = r.geturl()

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, whence=0):
        self.pos = off if whence == 0 else self.pos + off if whence == 1 else self.size + off
        return self.pos

    def readinto(self, b):
        n = min(len(b), self.size - self.pos)
        if n <= 0:
            return 0
        req = urllib.request.Request(self.url, headers={**UA, "Range": f"bytes={self.pos}-{self.pos + n - 1}"})
        with urllib.request.urlopen(req, timeout=60, context=_ctx()) as r:
            data = r.read()
        b[:len(data)] = data
        self.pos += len(data)
        if self.on_bytes:
            self.on_bytes(len(data))
        return len(data)


def _crc(path: Path) -> int:
    c = 0
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            c = zlib.crc32(chunk, c)
    return c


def _rel(name: str) -> str | None:
    """'PDFThai/_internal/x.dll' -> '_internal/x.dll'."""
    parts = name.replace("\\", "/").split("/", 1)
    if len(parts) < 2 or not parts[1] or name.endswith("/"):
        return None
    return parts[1]


def plan_update(zf: zipfile.ZipFile, base: Path) -> list[zipfile.ZipInfo]:
    need = []
    for info in zf.infolist():
        rel = _rel(info.filename)
        if not rel or rel in SKIP:
            continue
        local = base / rel
        if not local.exists() or local.stat().st_size != info.file_size or _crc(local) != info.CRC:
            need.append(info)
    return need


def download_update(rel: Release, progress: Callable[[str, int, int], bool] | None = None,
                    base: Path | None = None) -> tuple[int, int]:
    """โหลดไฟล์ที่เปลี่ยนไปไว้ใน base/_update. คืน (จำนวนไฟล์, จำนวนไบต์ที่โหลด)."""
    base = base or app_dir()
    stage = base / UPDATE_DIR
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    got = [0]

    def tick(n):
        got[0] += n

    def emit(msg, done, total):
        if progress and progress(msg, done, total) is False:
            raise InterruptedError("ยกเลิกโดยผู้ใช้")

    try:
        emit("กำลังอ่านรายการไฟล์บนเซิร์ฟเวอร์…", 0, 0)
        src = io.BufferedReader(HttpRangeFile(rel.url, rel.size, tick), buffer_size=256 * 1024)
        partial = True
    except OSError:
        emit("โหลดทั้งไฟล์ (เครือข่ายไม่รองรับการโหลดบางส่วน)…", 0, rel.size)
        buf = io.BytesIO()
        req = urllib.request.Request(rel.url, headers=UA)
        with urllib.request.urlopen(req, timeout=60, context=_ctx()) as r:
            while chunk := r.read(1 << 20):
                buf.write(chunk); got[0] += len(chunk)
                emit("กำลังโหลดทั้งไฟล์…", got[0], rel.size)
        src, partial = buf, False
    with zipfile.ZipFile(src) as zf:
        emit("กำลังเทียบไฟล์กับเครื่องนี้…", 0, 0)
        need = plan_update(zf, base)
        total = sum(i.compress_size for i in need)
        start = got[0]
        for k, info in enumerate(need):
            emit(f"โหลด {k + 1}/{len(need)}: {_rel(info.filename)}", got[0] - start, total)
            out = stage / _rel(info.filename)
            out.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as fi, open(out, "wb") as fo:  # zipfile ตรวจ CRC ให้เองตอนอ่านจบ
                shutil.copyfileobj(fi, fo, 1 << 20)
        emit("โหลดเสร็จ", total, total)
    (stage / "_version.txt").write_text(rel.version, encoding="ascii")
    return len(need), got[0]


def pending_version(base: Path | None = None) -> str | None:
    f = (base or app_dir()) / UPDATE_DIR / "_version.txt"
    return f.read_text("ascii").strip() if f.exists() else None


def make_script(base: Path, exe: str, restart: bool) -> str:
    """สคริปต์คำสั่งล้วน ไม่มีข้อความไทย (cmd ของ Windows อ่าน UTF-8 ในไฟล์ .cmd ไม่ถูก)."""
    lines = [
        "@echo off",
        f'cd /d "{base}"',
        "ping -n 3 127.0.0.1 >nul",  # รอโปรแกรมปิด
        f'robocopy "{UPDATE_DIR}" . /E /MOV /R:30 /W:1 /XF _version.txt /NFL /NDL /NJH /NJS >nul',
        f'rmdir /s /q "{UPDATE_DIR}" 2>nul',
    ]
    if restart:
        lines.append(f'start "" "{base / exe}" --updated')
    lines.append('(goto) 2>nul & del "%~f0"')
    return "\r\n".join(lines) + "\r\n"


def apply_and_restart(restart: bool = True) -> None:
    """รันสคริปต์ย้ายไฟล์แยกจากโปรแกรม — โปรแกรมต้องปิดตัวเองทันทีหลังเรียก."""
    script = Path(tempfile.gettempdir()) / "pdfthai_update.cmd"
    # mbcs = code page ของ Windows (cp874 รองรับชื่อโฟลเดอร์ภาษาไทย)
    script.write_text(make_script(app_dir(), Path(sys.executable).name, restart),
                      encoding="mbcs" if os.name == "nt" else "ascii")
    flags = 0x00000008 | 0x08000000  # DETACHED_PROCESS | CREATE_NO_WINDOW
    subprocess.Popen(["cmd", "/c", str(script)], creationflags=flags, close_fds=True)


def can_self_update() -> bool:
    return os.name == "nt" and getattr(sys, "frozen", False)
