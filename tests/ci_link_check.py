"""หลังปล่อยรุ่น (CI): ลิงก์ดาวน์โหลดเดียวใน README ต้องได้ไฟล์ของรุ่นที่เพิ่งปล่อย ตรงกันทุกไบต์.

ลิงก์นี้ไม่เปลี่ยนตามรุ่น: GitHub ส่งต่อไปที่ไฟล์ชื่อเดียวกันของรุ่นล่าสุดเสมอ จึงห้ามเปลี่ยนชื่อไฟล์ zip.
ใช้: python tests/ci_link_check.py <รุ่น เช่น 0.6.91> [ไฟล์ zip ที่เพิ่งสร้าง]"""
import hashlib, pathlib, re, sys, time, urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
root = pathlib.Path(__file__).resolve().parent.parent
version, built = sys.argv[1], pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else None
links = re.findall(r"https://github\.com/\S+?/releases/latest/download/[^\s)]+", (root / "README.md").read_text(encoding="utf-8"))
assert len(set(links)) == 1, f"README must have one download link: {links}"


class Hops(urllib.request.HTTPRedirectHandler):
    """จำทุกที่ที่ลิงก์ส่งต่อไป."""
    seen: list = []

    def redirect_request(self, req, fp, code, msg, headers, new):
        self.seen.append(new)
        return super().redirect_request(req, fp, code, msg, headers, new)


def fetch(url: str) -> tuple[str, int, str]:
    Hops.seen = []; h, n = hashlib.sha256(), 0
    with urllib.request.build_opener(Hops).open(url, timeout=60) as r:
        while part := r.read(1 << 20):
            h.update(part); n += len(part)
    got = next((m[1] for u in Hops.seen if (m := re.search(r"/releases/download/v([^/]+)/", u))), "?")
    return got, n, h.hexdigest()


want = hashlib.sha256(built.read_bytes()).hexdigest() if built else ""
ok, why = False, ""
for turn in range(1 if built is None else 8):         # GitHub อาจใช้เวลาสักครู่ก่อนรุ่นใหม่ขึ้นเป็นรุ่นล่าสุด
    if turn:
        time.sleep(15)
    try:
        got, size, digest = fetch(links[0])
        ok, why = got == version and (not want or digest == want), f"gives v{got}, {size / 2**20:.0f} MB, same file: {digest == want if want else 'not checked'}"
    except OSError as e:
        why = f"{type(e).__name__}: {e}"
    print(f"{links[0]} {why}", flush=True)
    if ok:
        break
print("download link:", "PASS" if ok else f"FAIL (released v{version})")
sys.exit(0 if ok else 1)
