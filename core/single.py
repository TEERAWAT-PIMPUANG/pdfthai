"""โปรแกรมเปิดตัวเดียว: ไฟล์ที่ดับเบิลคลิกทีหลัง หรือเลือกหลายไฟล์แล้วกด Enter ใน Explorer ต้องมาเป็นแท็บในตัวเดียวกัน.

Windows เรียกโปรแกรม 1 ครั้งต่อ 1 ไฟล์ พร้อมกันทั้งหมด. ต้องรับไฟล์ได้ตั้งแต่วินาทีแรก (ก่อนเช็กอัปเดตและก่อนมีหน้าต่าง)
ไม่งั้นทุกตัวนึกว่าตัวเองมาก่อน: ได้โปรแกรมหลายตัว และทุกตัวโหลดอัปเดตลงโฟลเดอร์เดียวกันพร้อมกัน.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

from PySide6.QtCore import QLockFile
from PySide6.QtNetwork import QLocalServer, QLocalSocket

END, OK = b"\n\0", b"ok"
PATIENCE = 3.0          # ต่อสายมาแล้วแต่ยังส่งไม่ครบ: รอกี่วินาที
WAIT = 20.0             # มีตัวอื่นกำลังเปิดแต่ยังไม่รับไฟล์: รอกี่วินาทีก่อนเปิดเอง (ห้ามเงียบหายไปเฉยๆ)


def pipe_name() -> str:
    import getpass
    return f"PDFThai-{getpass.getuser()}"


def lock_path() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "PDFThai" / "open.lock"


def read(server: QLocalServer) -> list[str]:
    """รายชื่อไฟล์ที่โปรแกรมตัวอื่นส่งมา. ได้ครบ (จบด้วย END) แล้วตอบ OK; ไม่ครบ = ตัดสายโดยไม่ตอบ ฝั่งโน้นจะส่งใหม่."""
    files = []
    while server.hasPendingConnections():
        c = server.nextPendingConnection(); data = b""; until = time.monotonic() + PATIENCE
        while True:                                   # เครื่องหนัก: ต่อสายได้แล้วแต่กว่าจะส่งอาจเป็นวินาที
            late = time.monotonic() > until; c.waitForReadyRead(20); data += bytes(c.readAll())
            if END in data or late or c.state() != QLocalSocket.ConnectedState:
                break
            time.sleep(0.002)
        if END in data:
            c.write(OK); c.waitForBytesWritten(200); until = time.monotonic() + 0.5
            while c.state() == QLocalSocket.ConnectedState and time.monotonic() < until:      # ให้ฝั่งโน้นวางสายก่อน: Windows ทิ้งคำตอบที่ยังไม่ถูกอ่านเมื่อเราวางก่อน
                c.waitForReadyRead(10); time.sleep(0.002)
        c.disconnectFromServer(); c.deleteLater()
        files += [f.strip() for f in data.replace(END, b"").decode("utf-8", "replace").splitlines() if f.strip() and f != "<show>"]
    return files


class Door:
    def __init__(self, name: str | None = None, lock: Path | None = None):
        self.name = name or pipe_name(); self.files: list[str] = []; self.cut = 0; self.server: QLocalServer | None = None
        path = lock or lock_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        self.lock = QLockFile(str(path)); self.lock.setStaleLockTime(0)       # 0 = ไม่หมดอายุตามเวลา; ตัวที่ล้มไปแล้ว Qt รู้เองจากเลขโปรเซส

    def give(self, files: list[str], until: float = 0.0) -> bool:
        """ส่งไฟล์ให้ตัวที่เปิดอยู่ แล้วรอคำตอบว่าได้รับ. False = ไม่มีใครรับ สายขาด หรือเงียบจนเลยเวลา until (ยังไม่ถึงมือ).

        ตัวนั้นอาจกำลังทำงานหนักอยู่หลายวินาที: รอต่อ. ห้ามถือว่าฝากข้อความไว้ในสายแล้ว —
        Windows ส่งข้อความจริงตอนอีกฝั่งอ่านเท่านั้น วางสายก่อน = ไฟล์หาย."""
        until = max(until, time.monotonic() + PATIENCE)
        sock = QLocalSocket(); sock.connectToServer(self.name)
        if not sock.waitForConnected(400):
            return False
        if os.name == "nt":
            try:
                import ctypes
                ctypes.windll.user32.AllowSetForegroundWindow(-1)   # ให้หน้าต่างเดิมขึ้นมาข้างหน้าได้
            except Exception:
                pass
        sock.write(("\n".join(files) or "<show>").encode("utf-8") + END); got = b""
        while OK not in got and time.monotonic() < until and sock.state() == QLocalSocket.ConnectedState:
            if sock.bytesToWrite():
                sock.waitForBytesWritten(10)
            sock.waitForReadyRead(10); got += bytes(sock.readAll()); time.sleep(0.005)       # รอทีละนิด: รอยาวครั้งเดียว = เธรดอื่นของ Python ไม่ได้ทำงาน
        self.cut += OK not in got and sock.state() != QLocalSocket.ConnectedState
        done = OK in got or self.cut >= 3              # ตัดสาย 3 ครั้งโดยไม่ตอบ = รุ่นเก่าที่ไม่รู้จักการตอบ แต่อ่านไฟล์ไปแล้ว
        sock.disconnectFromServer()
        return done

    def enter(self, files: list[str]) -> bool:
        """True = เราเป็นตัวที่เปิด (เริ่มรับไฟล์แล้ว), False = มีตัวอื่นเปิดอยู่ ส่งไฟล์ให้แล้ว."""
        until = time.monotonic() + WAIT
        while True:
            if self.give(files, until):
                return False
            if self.lock.tryLock(0) or self.lock.error() != QLockFile.LockFailedError or time.monotonic() > until:
                break                  # ได้ล็อก / เครื่องนี้เขียนไฟล์ล็อกไม่ได้ / ตัวก่อนหน้าค้าง
            time.sleep(0.1)            # อีกตัวเพิ่งเริ่มเปิด: เดี๋ยวก็รับไฟล์ได้
        self.files = list(files)
        QLocalServer.removeServer(self.name)
        self.server = QLocalServer(); self.server.newConnection.connect(self._early); self.server.listen(self.name)
        return True

    def _early(self):
        """ไฟล์ที่มาก่อนหน้าต่างหลักเปิด (กำลังเช็กอัปเดต): เก็บไว้เปิดพร้อมกัน."""
        self.files += [f for f in read(self.server) if f not in self.files]

    def hand_over(self, fn) -> QLocalServer | None:
        """หน้าต่างหลักเปิดแล้ว: ต่อจากนี้ไฟล์ใหม่ไปที่ fn."""
        s = self.server
        if s is None or not s.isListening():
            return None
        s.newConnection.disconnect(self._early); s.newConnection.connect(fn); self.server = None
        return s

    def leave(self):
        """กำลังปิด: ตัวที่เปิดต่อจากนี้ต้องเป็นตัวใหม่."""
        if self.server is not None:
            self.server.close(); self.server = None
        self.lock.unlock()


DOOR: Door | None = None


def leave():
    if DOOR is not None:
        DOOR.leave()
