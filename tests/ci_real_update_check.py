"""ทดสอบบน Windows จริง (CI): โปรแกรมตัวที่แจกอยู่ตอนนี้อัปเดตตัวเองเป็นตัวที่กำลังจะปล่อย แล้วตัวนั้นอัปเดตต่อเป็นรุ่นถัดไปได้.

ตัว exe ไม่ถูกแก้อะไรเลย: มันถาม "GitHub" ที่สคริปต์นี้จำลองขึ้น ผ่าน HTTPS_PROXY กับ SSL_CERT_FILE ที่ตั้งให้เฉพาะโปรแกรมลูก
(ห้ามเพิ่มทางเปลี่ยนที่อยู่อัปเดตในโปรแกรม: ใครก็ใช้หลอกให้ติดตั้งของปลอมได้).
ใช้: python tests/ci_real_update_check.py PDFThai-windows.zip 0.6.94 [รุ่นเก่าที่จะเริ่ม ไม่ใส่ = รุ่นล่าสุดที่แจกอยู่]
     python tests/ci_real_update_check.py --github 0.6.92 0.6.94     หลังปล่อย: รุ่นเก่าอัปเดตผ่าน GitHub จริง"""
import http.client, json, os, pathlib, re, shutil, socket, ssl, subprocess, sys, tempfile, threading, time, urllib.request, zipfile

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from core import updater as U

API, SITE, STORE = "api.github.com", "github.com", "release-assets.githubusercontent.com"
bad, runs = [], []


# ---------------------------------------------------------------- GitHub จำลอง
class Hub:
    """ตัวกลาง (proxy) ที่ตอบแทน GitHub: รุ่นล่าสุด, ลิงก์ที่ส่งต่อไปอีกที่, โหลดบางส่วน. busy = หมดโควตาถามรุ่น (ใช้ IP เดียวกันทั้งออฟฟิศ), cut = เน็ตหลุดหลังส่งไปกี่ไบต์."""

    def __init__(self, home: pathlib.Path):
        crt, key = home / "hub.pem", home / "hub.key"
        tool = shutil.which("openssl") or r"C:\Program Files\Git\usr\bin\openssl.exe"
        subprocess.run([tool, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=PDFThai test", "-keyout", str(key), "-out", str(crt),
                        "-addext", "subjectAltName=" + ",".join("DNS:" + h for h in (API, SITE, STORE)), "-addext", "keyUsage=digitalSignature,keyCertSign"],
                       check=True, capture_output=True)
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); self.tls.load_cert_chain(crt, key)
        self.door = socket.create_server(("127.0.0.1", 0)); self.env = {"HTTPS_PROXY": f"http://127.0.0.1:{self.door.getsockname()[1]}", "SSL_CERT_FILE": str(crt)}
        self.version, self.zip, self.cut, self.busy, self.sent, self.asked, self.odd = "0", None, None, False, 0, 0, []
        threading.Thread(target=self._serve, daemon=True).start()

    def offer(self, version: str, zip_: pathlib.Path, cut: int | None = None, busy: bool = False):
        self.version, self.zip, self.cut, self.busy, self.sent, self.asked = version, zip_, cut, busy, 0, 0

    def _serve(self):
        while True:
            c, _a = self.door.accept(); threading.Thread(target=self._one, args=(c,), daemon=True).start()

    @staticmethod
    def _head(c) -> list[str]:
        data = b""
        while b"\r\n\r\n" not in data and (got := c.recv(1)):
            data += got
        return data.decode("latin-1").split("\r\n")

    def _one(self, c):
        try:
            host = self._head(c)[0].split(" ")[1].split(":")[0]
            if host not in (API, SITE, STORE):
                self.odd.append(host); c.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n"); return
            c.sendall(b"HTTP/1.1 200 OK\r\n\r\n"); s = self.tls.wrap_socket(c, server_side=True); head = self._head(s)
            if len(head) > 1:
                self._answer(s, host, head[0].split(" ")[1], {k.lower(): v for k, _x, v in (h.partition(": ") for h in head[1:])})
            s.close()
        except OSError:
            pass
        finally:
            c.close()

    def _answer(self, s, host, path, head):
        size = self.zip.stat().st_size; say = lambda status, more, n: s.sendall(f"HTTP/1.1 {status}\r\n{more}Content-Length: {n}\r\nConnection: close\r\n\r\n".encode())
        if host == API and path == f"/repos/{U.REPO}/releases/latest":
            self.asked += 1
            if self.busy:
                return say("403 rate limit exceeded", "", 0)
            url = f"https://{SITE}/{U.REPO}/releases/download/v{self.version}/{U.ASSET}"
            body = json.dumps({"tag_name": "v" + self.version, "body": "test", "html_url": "x", "assets": [{"name": U.ASSET, "browser_download_url": url, "size": size}]}).encode()
            say("200 OK", "Content-Type: application/json\r\n", len(body)); s.sendall(body)
        elif host == SITE and path == f"/{U.REPO}/releases/latest":
            say("302 Found", f"Location: https://{SITE}/{U.REPO}/releases/tag/v{self.version}\r\n", 0)
        elif host == SITE and "/tag/" in path:
            say("200 OK", "Content-Type: text/html\r\n", 2); s.sendall(b"ok")
        elif host == SITE:
            say("302 Found", f"Location: https://{STORE}/file?sig=1\r\n", 0)
        elif host == STORE:
            m = re.fullmatch(r"bytes=(\d+)-(\d+)", head.get("range", "")); a, z = (int(m[1]), min(int(m[2]), size - 1)) if m else (0, size - 1)
            say("206 Partial Content" if m else "200 OK", f"Content-Range: bytes {a}-{z}/{size}\r\n" if m else "", z - a + 1)
            with open(self.zip, "rb") as f:
                f.seek(a); left = z - a + 1
                while left:
                    if self.cut is not None and self.sent > self.cut:
                        return                                   # บอกว่าจะส่งครบ แล้วสายหลุด
                    data = f.read(min(left, 1 << 16)); s.sendall(data); left -= len(data); self.sent += len(data)
        else:
            self.odd.append(host + path); say("404 Not Found", "", 0)


# ---------------------------------------------------------------- โฟลเดอร์โปรแกรม
def published(to: pathlib.Path, version: str = "") -> tuple[pathlib.Path, str]:
    """ตัวที่ผู้ใช้โหลดได้ตอนนี้ (ลิงก์ใน README)."""
    url = f"https://{SITE}/{U.REPO}/releases/download/v{version}/{U.ASSET}"
    if not version:
        c = http.client.HTTPSConnection(SITE, timeout=30); c.request("HEAD", f"/{U.REPO}/releases/latest/download/{U.ASSET}"); url = c.getresponse().getheader("Location")
    for k in range(4):
        try:
            with urllib.request.urlopen(url, timeout=60) as r, open(to, "wb") as f:
                shutil.copyfileobj(r, f, 1 << 20)
            break
        except OSError as e:
            if k == 3:
                raise
            print("download again:", e); time.sleep(5)
    return to, re.search(r"/download/v([\d.]+)/", url)[1]


def differs(base: pathlib.Path, z: pathlib.Path) -> list[str]:
    """ไฟล์ของรุ่นใน zip ที่ในโฟลเดอร์ไม่มีหรือไม่ตรงทุกไบต์."""
    with zipfile.ZipFile(z) as f:
        return [U._rel(i.filename) for i in U.plan_update(f, base)]


def following(z: pathlib.Path, to: pathlib.Path) -> pathlib.Path:
    """รุ่นถัดไป (สมมติ): ตัวโปรแกรม ไฟล์ใน _internal และ README เปลี่ยน มีไฟล์ใหม่ในโฟลเดอร์ใหม่."""
    with zipfile.ZipFile(z) as f, zipfile.ZipFile(to, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as g:
        inner = next(i.filename for i in f.infolist() if "_internal" in i.filename and i.filename.endswith("words_th.txt"))
        for i in f.infolist():
            if not i.is_dir():
                g.writestr(i.filename.replace("\\", "/"), f.read(i) + (b"\0" * 16 if i.filename.endswith("PDFThai.exe") else b"\nnext\n" if i.filename == inner or i.filename.endswith("README.md") else b""))
        g.writestr("PDFThai/new folder/new file.txt", "next")
    return to


# ---------------------------------------------------------------- ตัวโปรแกรม
class User:
    """คนหนึ่งคนที่เปิดโปรแกรมจากโฟลเดอร์นี้ (ค่าตั้งและคิวเปิดไฟล์ของตัวเอง)."""

    def __init__(self, name: str, home: pathlib.Path, exe: pathlib.Path, hub: Hub | None):
        self.data = home / name; (self.data / "PDFThai").mkdir(parents=True); self.exe = exe
        (self.data / "PDFThai" / "settings.json").write_text(json.dumps({"lang": "en", "theme": "dark"}), encoding="utf-8")
        self.env = {**os.environ, **(hub.env if hub else {}), "APPDATA": str(self.data), "LOCALAPPDATA": str(self.data), "USERNAME": name, "USER": name}

    def start(self, *args) -> subprocess.Popen:
        p = subprocess.Popen([str(self.exe), *map(str, args)], env=self.env, cwd=str(self.data)); runs.append(p)
        return p

    def settings(self) -> dict:
        try:
            return json.loads((self.data / "PDFThai" / "settings.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def opened(self) -> list[str]:
        return [os.path.basename(r[0]) for r in self.settings().get("recent", [])]


def running(exe: pathlib.Path) -> dict[int, str]:
    """{เลขโปรเซส: คำสั่งที่เปิด} ของโปรแกรมในโฟลเดอร์นี้."""
    out = subprocess.run(["powershell", "-NoProfile", "-Command", "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-CimInstance Win32_Process -Filter \"Name='PDFThai.exe'\" | "
                          "ForEach-Object { \"$($_.ProcessId)|$($_.ExecutablePath)|$($_.CommandLine)\" }"], capture_output=True).stdout.decode("utf-8", "replace")
    rows = [r.split("|", 2) for r in out.splitlines() if r.count("|") >= 2]
    return {int(p): c for p, x, c in rows if os.path.normcase(x) == os.path.normcase(str(exe))}


def stop(exe: pathlib.Path):
    for pid in running(exe):
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
    wait_for(lambda: not running(exe), 20)


def wait_for(ok, seconds: float) -> bool:
    until = time.monotonic() + seconds
    while not ok():
        if time.monotonic() > until:
            return False
        time.sleep(0.5)
    return True


def check(what: str, ok, seen: str = ""):
    print(f"[{'PASS' if ok else 'FAIL'}] {what}" + (f" :: {seen}" if seen else ""), flush=True)
    if not ok:
        bad.append(what)


def left_behind(base: pathlib.Path) -> list[str]:
    return [n for n in (U.UPDATE_DIR, U.SCRIPT, "_reopen.json") if (base / n).exists()]


def main(new_zip: pathlib.Path, new: str, start: str = ""):
    home = pathlib.Path(tempfile.mkdtemp()).resolve(); hub = Hub(home); base = home / "โปรแกรม ทดสอบ" / "PDFThai"; exe = base / "PDFThai.exe"
    import pymupdf
    docs = home / "เอกสาร"; docs.mkdir()
    for k in range(1, 6):
        d = pymupdf.open(); d.new_page().insert_text((72, 72), f"file {k}"); d.save(str(docs / f"file {k}.pdf"))
    old_zip, old = published(home / "old.zip", start)
    if not start and os.environ.get("GITHUB_ENV"):                  # ให้ด่านหลังปล่อยรู้ว่าก่อนหน้านี้แจกรุ่นไหน
        with open(os.environ["GITHUB_ENV"], "a", encoding="utf-8") as f:
            f.write(f"OLD_VERSION={old}\n")
    print(f"published now: v{old}, {old_zip.stat().st_size / 2**20:.0f} MB; about to be published: v{new}, {new_zip.stat().st_size / 2**20:.0f} MB", flush=True)
    if U.parse_version(old) >= U.parse_version(new):
        print("this version is out already: only the step to the following version is tested"); old_zip, old = new_zip, None
    with zipfile.ZipFile(old_zip) as f:
        f.extractall(base.parent)
    (base / "my notes.txt").write_text("mine"); me = User("me", home, exe, hub)
    if old:
        # 1) เน็ตหลุดกลางทาง: ต้องได้ใช้รุ่นเดิม และโฟลเดอร์ไม่ถูกแตะ
        hub.offer(new, new_zip, cut=2_000_000); p = me.start(docs / "file 1.pdf"); ok = wait_for(lambda: me.opened()[:1] == ["file 1.pdf"], 90)
        check("this test sees the running program", list(running(exe)) == [p.pid], f"{running(exe)} for {p.pid}")
        check(f"v{old}: the connection drops in the middle of the download: the program opens as before", ok and p.poll() is None and hub.sent > 2_000_000, f"opened {me.opened()}, sent {hub.sent}, asked {hub.asked}")
        check("… and no file of the program was touched", not differs(base, old_zip) and not (base / U.SCRIPT).exists(), str(differs(base, old_zip)[:4])); stop(exe)
        # 2) อัปเดตจริง: ดับเบิลคลิกอีกไฟล์ระหว่างที่กำลังอัปเดต
        hub.offer(new, new_zip); t = time.monotonic(); p = me.start(docs / "file 2.pdf"); wait_for(lambda: hub.sent > 0, 60); q = me.start(docs / "file 3.pdf")
        done = wait_for(lambda: p.poll() is not None and q.poll() is not None and {"file 2.pdf", "file 3.pdf"} <= set(me.opened()[:2]) and any("--updated" in c for c in running(exe).values()), 300)
        check(f"v{old} -> v{new}: updates itself and opens again with both files that were double-clicked", done and p.poll() == q.poll() == 0,
              f"{time.monotonic() - t:.0f}s, {hub.sent / 2**20:.1f} MB, opened {me.opened()}, exit {p.poll()} {q.poll()}, running {list(running(exe).values())}")
        updated(base, new_zip, me, exe, hub, new)
    # 3) รุ่นที่กำลังจะปล่อย ต้องพาไปรุ่นถัดไปได้ (พังตรงนี้ = ทุกเครื่องค้างรุ่นนี้ตลอดไป) แม้ GitHub ตอบว่าถามบ่อยเกินไป
    nxt = following(new_zip, home / "next.zip"); n = ".".join([*new.split(".")[:-1], str(int(new.split(".")[-1]) + 1)]); hub.offer(n, nxt, busy=True); want = differs(base, nxt)
    other = User("someone", home, exe, hub); o = other.start("--no-update-check", docs / "file 5.pdf"); wait_for(lambda: other.opened() == ["file 5.pdf"], 60)
    p = me.start(docs / "file 4.pdf"); ok = wait_for(lambda: p.poll() is not None and me.opened()[:1] == ["file 4.pdf"] and len(running(exe)) >= 2, 200); now = differs(base, nxt)
    check(f"v{new} -> v{n} while someone else has the program open from the same folder: opens the old version whole, nothing is half replaced", ok and o.poll() is None and sorted(now) == sorted(want),
          f"to change {want}, still to change {now}, opened {me.opened()[:2]}, running {len(running(exe))}")
    stop(exe); p = me.start(docs / "file 1.pdf"); done = wait_for(lambda: p.poll() is not None and me.opened()[:1] == ["file 1.pdf"] and any("--updated" in c for c in running(exe).values()), 200)
    check(f"v{new} -> v{n} as soon as nobody else has it open", done, f"opened {me.opened()[:2]}, exit {p.poll()}, running {list(running(exe).values())}")
    check("… every file is the one of the following version, the user's own file is still there", not differs(base, nxt) and (base / "my notes.txt").read_text() == "mine" and not left_behind(base), f"{differs(base, nxt)[:4]} {left_behind(base)}")
    stop(exe); check("the program asked nobody but GitHub", not hub.odd, str(hub.odd[:4]))


def updated(base, z, me, exe, hub, new):
    """หลังอัปเดต: ทุกไฟล์ตรงกับที่จะแจก ของผู้ใช้อยู่ครบ โปรแกรมยังเปิดอยู่ ปิดได้ และเปิดครั้งหน้าไม่โหลดซ้ำ."""
    with zipfile.ZipFile(z) as f:
        names = {U._rel(i.filename) for i in f.infolist()}
    extra = [str(p.relative_to(base)) for p in base.rglob("*") if p.is_file() and p.relative_to(base).as_posix() not in names]
    check("… every file is the one about to be published, the user's own file is still there", not differs(base, z) and (base / "my notes.txt").read_text() == "mine" and not left_behind(base),
          f"differs {differs(base, z)[:4]}, left behind {left_behind(base)}, files of older versions {len(extra) - 1}: {extra[:4]}")
    time.sleep(5); s = me.settings(); check("… it stays open and the settings are kept", len(running(exe)) == 1 and (s.get("lang"), s.get("theme")) == ("en", "dark"), f"{len(running(exe))} running, {s.get('lang')} {s.get('theme')}")
    for pid in running(exe):
        subprocess.run(["taskkill", "/PID", str(pid)], capture_output=True)
    check("… it closes when asked", wait_for(lambda: not running(exe), 30)); stop(exe); hub.offer(new, z); p = me.start(docs_of(base) / "file 1.pdf")
    ok = wait_for(lambda: me.opened()[:1] == ["file 1.pdf"] and p.poll() is None, 60); check("… the next start does not download anything again", ok and p.poll() is None and hub.asked >= 1 and hub.sent == 0, f"asked {hub.asked}, sent {hub.sent}"); stop(exe)


def through_github(old: str, new: str):
    """หลังปล่อย: รุ่นก่อนหน้าอัปเดตตัวเองเป็นรุ่นที่เพิ่งปล่อย ผ่าน GitHub จริง ไม่มีตัวจำลอง."""
    import pymupdf
    home = pathlib.Path(tempfile.mkdtemp()).resolve(); base = home / "โปรแกรม ทดสอบ" / "PDFThai"; exe = base / "PDFThai.exe"; docs = docs_of(base); docs.mkdir()
    for k in (1, 2):
        d = pymupdf.open(); d.new_page().insert_text((72, 72), f"file {k}"); d.save(str(docs / f"file {k}.pdf"))
    old_zip, _v = published(home / "old.zip", old); z, now = published(home / "new.zip"); check(f"the download link gives v{new}", now == new, f"v{now}")
    with zipfile.ZipFile(old_zip) as f:
        f.extractall(base.parent)
    (base / "my notes.txt").write_text("mine"); me = User("me", home, exe, None); change = len(differs(base, z)); t = time.monotonic(); p = me.start(docs / "file 1.pdf")
    done = wait_for(lambda: p.poll() is not None and me.opened()[:1] == ["file 1.pdf"] and any("--updated" in c for c in running(exe).values()), 300)
    check(f"v{old} -> v{new} through the real GitHub: found, downloaded, installed and opened again with the file", done, f"{time.monotonic() - t:.0f}s, {change} files to change, opened {me.opened()}, exit {p.poll()}")
    check("… every file is the one that was published, the user's own file is still there", not differs(base, z) and (base / "my notes.txt").read_text() == "mine" and not left_behind(base), f"{differs(base, z)[:4]} {left_behind(base)}")
    stop(exe); p = me.start(docs / "file 2.pdf"); ok = wait_for(lambda: me.opened()[:1] == ["file 2.pdf"], 90); time.sleep(5)
    check("… the next start opens without updating again", ok and p.poll() is None and not (base / U.UPDATE_DIR).exists()); stop(exe)


def docs_of(base: pathlib.Path) -> pathlib.Path:
    return base.parent.parent / "เอกสาร"


if __name__ == "__main__":
    try:
        if sys.argv[1] == "--github":
            through_github(*sys.argv[2:4])
        else:
            main(pathlib.Path(sys.argv[1]).resolve(), *sys.argv[2:4])
    finally:
        for p in runs:
            if p.poll() is None:
                p.kill()
    print("RESULT: FAIL — " + "; ".join(bad) if bad else "RESULT: PASS — the published program updates itself to this one" + ("" if sys.argv[1] == "--github" else ", and this one to the following one"))
    sys.exit(bool(bad))
