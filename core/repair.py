"""เปิดและซ่อม PDF ที่เสียหรือไม่ตรงมาตรฐาน.

ขั้นที่ 1: MuPDF เปิดไฟล์ (สร้าง xref ใหม่อัตโนมัติถ้าเสีย)
ขั้นที่ 2: ถ้า MuPDF เปิดไม่ได้หรือได้ 0 หน้า -> ให้ qpdf (ผ่าน pikepdf) ซ่อมแล้วลองใหม่
ขั้นที่ 3: ยังมีจุดที่ชี้ไปหาส่วนที่หายไป (ไฟล์ถูกตัดท้าย) -> เขียนโครงสร้างใหม่ทั้งไฟล์ และนับหน้าที่หาย
"""
from __future__ import annotations

import contextlib
import io
import re
from dataclasses import dataclass, field

import pikepdf
import pymupdf

from . import safefile
from .keepall import own_marks, packed
from .pagetree import fix_boxes, fix_fields, fix_tree
from .shrink import heal


@dataclass
class OpenResult:
    doc: pymupdf.Document | None
    repaired: bool = False
    method: str = ""
    pages: int = 0
    lost: int = 0                 # หน้าที่ไฟล์บอกว่ามี แต่ตัวหน้าหายไปกับส่วนที่เสีย (กู้ไม่ได้)
    holes: bool = False           # มีของในหน้า (รูป/ฟอนต์/ข้อความ) ที่หายไปกับส่วนที่เสีย
    unsure: bool = False          # เสียจนผังหน้าหายไปด้วย: ไม่รู้ว่าเดิมมีกี่หน้า (ห้ามบอกว่าครบ)
    converted: bool = False       # เป็นรูปที่ตั้งชื่อ .pdf: แปลงเป็น PDF ให้แล้ว
    why: str = ""                 # เปิดไม่ได้เพราะอะไร (ขึ้นให้ผู้ใช้เห็น)
    log: list[str] = field(default_factory=list)
    stamp: tuple | None = None    # ลายนิ้วมือไฟล์บนดิสก์ก่อนอ่าน + เนื้อไฟล์ที่อ่านได้: ตอนบันทึกดูว่าคนอื่นแก้ไปหรือยัง
    digest: str | None = None
    healed: int = 0               # รูปที่คำสั่งลดขนาดไฟล์รุ่นก่อน v0.6.86 ทำเสีย และกู้กลับมาแล้ว
    signed: bool = False          # มีลายเซ็นดิจิทัลที่ยังใช้ได้

    @property
    def ok(self) -> bool:
        return self.doc is not None and self.pages > 0


def _drain_warnings() -> list[str]:
    text = pymupdf.TOOLS.mupdf_warnings(reset=True) or ""
    return [line for line in text.splitlines() if line.strip()]


_REFS = re.compile(r"(\d+) \d+ R\b")
_SCAN_MAX = 40000                 # ไฟล์ใหญ่มาก: ดูไม่เกินเท่านี้ (ราวครึ่งวินาที) เปิดไฟล์ปกติต้องไม่ช้าลง


def _holes(doc) -> tuple[bool, list[int], bool]:
    """(มีการอ้างถึงเลขที่ไม่มีในไฟล์, เลขวัตถุที่อ่านไม่ออก, ของที่อ่านไม่ออกมีคนใช้): เปิดดูได้ แต่ MuPDF รุ่นนี้ล้มตอนเพิ่ม/แก้/บันทึกหน้า."""
    n, gone, broken, used = doc.xref_length(), False, [], {int(k) for k in _REFS.findall(doc.pdf_trailer() or "")}
    for x in range(1, min(n, _SCAN_MAX)):
        try:
            refs = [int(k) for k in _REFS.findall(doc.xref_object(x, compressed=True))]
            used.update(refs); gone = gone or any(k >= n for k in refs)
        except Exception:
            broken.append(x)
    return gone, broken, not used.isdisjoint(broken)      # เลขที่เว้นไว้เฉยๆ (โปรแกรมลงลายเซ็นทำแบบนี้) = ไฟล์ไม่ได้เสีย


def _writable(doc, broken: list[int]):
    """ไฟล์ที่มีวัตถุอ่านไม่ออก: เขียนใหม่ทั้งไฟล์ไม่ได้ = เก็บขั้นเลิกทำไม่ได้ ทุกคำสั่งล้ม → ทิ้งเฉพาะวัตถุนั้น (อ่านไม่ออกอยู่แล้ว)."""
    for x in broken:
        try:
            doc.update_object(x, "<<>>")
        except Exception:
            pass
    try:
        doc.tobytes()
        return doc
    except Exception:
        return pymupdf.open("pdf", doc.tobytes(garbage=3))


def _is_page(doc, i: int) -> bool:
    try:
        x = doc.page_xref(i)
        return 0 < x < doc.xref_length() and doc.xref_object(x, compressed=True).startswith("<<")
    except Exception:
        return False


def _parts_missing(doc) -> bool:
    """หน้าอ้างถึงเนื้อหา/รูป/ฟอนต์ที่ไม่มีอยู่ในไฟล์ (หายไปกับส่วนที่เสีย): หน้าขึ้นว่างหรือขาดบางส่วนโดยไม่มี error."""
    def refs(v: str) -> list[int]:
        return [int(k) for k in _REFS.findall(v)]

    def gone(x: int) -> bool:
        try:
            return not 0 < x < doc.xref_length() or doc.xref_object(x, compressed=True) in ("null", "")
        except Exception:
            return True
    for i in range(doc.page_count):
        x = doc.page_xref(i)
        for key in ("Contents", "Resources", "Resources/XObject", "Resources/Font"):
            t, v = doc.xref_get_key(x, key)
            ks = refs(v) if key != "Resources" or t == "xref" else []
            if any(gone(k) for k in ks) or (t == "xref" and key.count("/") and any(gone(k) for k in refs(doc.xref_object(ks[0])))):
                return True
    return False


def _told(data: bytes) -> int:
    """จำนวนหน้าเดิมจากหัวไฟล์แบบเว็บ (Linearized) — เชื่อได้เฉพาะเมื่อไฟล์สั้นกว่าที่หัวบอก = ถูกตัดท้าย. ไม่รู้ = 0."""
    m = re.search(rb"/Linearized\b[^>]*>>", data[:2048])
    size, pages = (re.search(rb"/%s\s+(\d+)" % k, m[0]) if m else None for k in (b"L", b"N"))
    return int(pages[1]) if size and pages and int(size[1]) > len(data) else 0


def _page_text(doc, i: int) -> str:
    try:
        return doc[i].get_text("text")
    except Exception:
        return ""


def _qpdf(data: bytes) -> tuple[bytes, int]:
    """เขียนโครงสร้างใหม่ด้วย qpdf. คืน (ไฟล์ใหม่, จำนวนหน้าที่ไฟล์เดิมบอกไว้)."""
    with pikepdf.open(io.BytesIO(data), attempt_recovery=True) as pdf:
        try:
            told = int(pdf.Root.Pages.Count)
        except Exception:
            told = 0
        told = max(told, len(pdf.pages))      # len() ให้ qpdf ทิ้งหน้าที่ตัวหน้าหายไปออกจากผังหน้าด้วย
        buf = io.BytesIO(); pdf.save(buf)
    return buf.getvalue(), told


def _rebuild(doc, data: bytes):
    """เขียนไฟล์ที่มีส่วนหายไปใหม่ทั้งไฟล์ (ทิ้งเฉพาะหน้าที่ไม่มีตัวหน้าแล้ว). ตรวจว่าหน้าที่เหลือและข้อความครบเท่าเดิม ไม่ครบ = None."""
    keep = [i for i in range(doc.page_count) if _is_page(doc, i)]
    want = [_page_text(doc, i) for i in keep]
    for source in (lambda: doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_NONE), lambda: data):
        try:
            new = pymupdf.open("pdf", _qpdf(source())[0])
            if keep and new.page_count == len(keep) and [new[i].get_text("text") for i in range(new.page_count)] == want:
                return new
        except Exception:
            continue
    return None


def _salvage(doc, gone: int | None = None):
    """ผังหน้าพังจนใช้ไม่ได้: สร้างผังใหม่จากตัวหน้าที่ยังอยู่ในไฟล์ (None = ไม่เหลือหน้าที่อ่านได้). gone = จำนวนหน้าที่ผังชี้ไปไม่เจอ.
    ตัวหน้าที่ไม่มีใครชี้ถึงอาจเป็นหน้าที่ถูกลบไปแล้วตั้งใจ: ใช้เฉพาะเมื่อไม่เกินจำนวนที่หาย หรือเมื่อผังไม่เหลือหน้าเลย."""
    count = doc.page_count; keep = [doc.page_xref(i) for i in range(count) if _is_page(doc, i)]; known, loose = set(keep), []
    for x in range(1, doc.xref_length()):
        try:
            if x not in known and doc.xref_get_key(x, "Type")[1] == "/Page":
                loose.append(x)
        except Exception:
            continue
    if keep and gone and len(loose) == gone == count - len(keep):      # หาเจอครบ: กลับไปอยู่ลำดับเดิม
        found = iter(loose); pages = [doc.page_xref(i) if _is_page(doc, i) else next(found) for i in range(count)]
    else:
        pages = keep + loose if not keep or gone is None or len(loose) < gone else keep
    if not pages:
        return None
    M = pymupdf.mupdf; pdf = pymupdf._as_pdf_document(doc); root = doc.get_new_xref()
    for x in pages:                                    # ค่าที่หน้ายืมจากผังเดิม: จดไว้ที่ตัวหน้าก่อนเปลี่ยนผัง
        obj = M.pdf_new_indirect(pdf, x, 0)
        for k in ("Resources", "MediaBox", "CropBox", "Rotate"):
            try:
                v = M.pdf_dict_gets_inheritable(obj, k)
                if v.m_internal and not M.pdf_dict_gets(obj, k).m_internal:
                    M.pdf_dict_puts(obj, k, v)
            except Exception:                          # ผังวนกลับหาตัวเอง
                continue
        doc.xref_set_key(x, "Parent", f"{root} 0 R")
    cat = doc.pdf_catalog()
    if not 0 < cat < doc.xref_length() or doc.xref_get_key(cat, "Type")[1] != "/Catalog":
        cat = doc.get_new_xref(); doc.update_object(cat, "<</Type/Catalog>>"); doc.xref_set_key(-1, "Root", f"{cat} 0 R")
    doc.xref_set_key(cat, "Pages", f"{root} 0 R")
    while pages:
        doc.update_object(root, f"<</Type/Pages/Count {len(pages)}/Kids[{' '.join(f'{x} 0 R' for x in pages)}]/MediaBox[0 0 595 842]>>")
        new = pymupdf.open("pdf", doc.tobytes(garbage=1)); good = [_reads(new, i) for i in range(len(pages))]
        if all(good):
            return new
        pages = [x for x, ok in zip(pages, good) if ok]          # หน้าที่เปิดไม่ได้จริง: ไม่เอาเข้าผัง
    return None


def _reads(doc, i: int) -> bool:
    try:
        doc[i].get_text("text"); return True
    except Exception:
        return False


def _lost_contents(doc) -> int:
    """หน้าที่ชี้ไปหาเนื้อหาที่ไม่มีอยู่ในไฟล์: เอาตัวชี้เสียออก (ไม่งั้นแก้และบันทึกไม่ได้ทั้งไฟล์). คืนจำนวนหน้า."""
    n = 0
    for i in range(doc.page_count):
        if not _is_page(doc, i):
            continue
        x = doc.page_xref(i); t, v = doc.xref_get_key(x, "Contents")
        if t == "xref" and not _is_stream(doc, int(v.split()[0])):
            with contextlib.suppress(Exception):       # ชี้ไปที่รายการของเนื้อหาอีกที
                v = doc.xref_object(int(v.split()[0]), compressed=True); v = v if v.startswith("[") else ""
        ks = [int(k) for k in _REFS.findall(v)] if t in ("xref", "array") else []; good = [k for k in ks if _is_stream(doc, k)]
        if len(good) < len(ks) or not ks and t not in ("null", "array"):
            doc.xref_set_key(x, "Contents", "[" + " ".join(f"{k} 0 R" for k in good) + "]" if good else "null"); n += 1
    return n


_CUT = re.compile("zlib error|read error|ignoring .*error|premature end|corrupt", re.I)
_DONE = re.compile(rb"(?<=[\s)\]>])(?:Tj|TJ|ET|Q|Do|f\*?|S|n)(?=\s)")


def _cut_contents(doc) -> int:
    """เนื้อหาของหน้าที่ข้อมูลเสียกลางทาง: MuPDF แสดงถึงตรงที่เสียแล้วหยุด ของที่แก้หรือเพิ่มต่อท้ายจึงไม่ขึ้นเลย.
    เก็บส่วนที่อ่านได้ถึงคำสั่งสุดท้ายที่ครบ. คืนจำนวนหน้า."""
    n = 0
    for i in range(doc.page_count):
        if not _is_page(doc, i):
            continue
        hit = False
        for x in doc[i].get_contents():
            _drain_warnings()
            try:
                data = doc.xref_stream(x) or b""
            except Exception:
                data = b""
            if not data and not doc.xref_stream_raw(x):
                continue                               # ชิ้นว่างเปล่า (บางโปรแกรมเขียนไว้): ไม่มีอะไรหาย
            why = [w for w in _drain_warnings() if _CUT.search(w)]; ends = [m.end() for m in _DONE.finditer(data + b"\n")]
            if data and (not why or all("premature" in w for w in why) and ends and ends[-1] == len(data.rstrip())):
                continue                               # ไม่มีรหัสปิดท้ายแต่ข้อมูลครบถึงคำสั่งสุดท้าย (บางโปรแกรมเขียนแบบนี้): ไม่เสีย
            hit = True
            for k in [ends[-2 ** j] for j in range(len(ends).bit_length())] + [0]:      # ก่อนถึงจุดที่เสียมักมีขยะปนอยู่ช่วงหนึ่ง: ถอยทีละเท่าตัว
                part = data[:k]; doc.update_stream(x, part + (b"\nET\n" if len(re.findall(rb"\bBT\b", part)) > len(re.findall(rb"\bET\b", part)) else b"\n"))
                _drain_warnings(); doc[i].get_text("text")
                if not any("syntax" in w for w in _drain_warnings()):
                    break
        n += hit
    return n


def _is_stream(doc, x: int) -> bool:
    try:
        return 0 < x < doc.xref_length() and bool(doc.xref_is_stream(x))
    except Exception:
        return False


def _mend(doc, res: OpenResult) -> None:
    """ซ่อมสิ่งที่ทำให้คำสั่งในโปรแกรมพัง (ไฟล์เปิดดูได้ปกติ)."""
    for fix in (own_marks,     # คอมเมนต์ชิ้นเดียวที่ใช้หลายหน้า (ไฟล์จากรุ่นก่อน): แยกให้หน้าละชิ้นก่อนใครแตะ
                fix_fields,    # ช่องฟอร์มไม่อยู่ในรายชื่อของไฟล์: ใส่คืน
                lambda d: setattr(res, "healed", 0 if res.signed else heal(d)),
                fix_tree,      # ผังหน้าผิด (ไฟล์จากโปรแกรมรวม PDF): ไม่งั้นลบ/แทรกหน้าแล้วจำนวนหน้าไม่ตรง
                fix_boxes):    # กรอบครอปอยู่นอกกระดาษ: ไม่งั้นข้อความที่แก้หาย
        try:                   # อันหนึ่งไม่สำเร็จ อันอื่นต้องได้ทำ
            fix(doc)
        except Exception as e:
            res.log.append(f"page tree: {e}")


def unlock(res: OpenResult) -> pymupdf.Document:
    """หลังใส่รหัสผ่านถูก: ทำงานต่อกับสำเนาที่ไม่เข้ารหัส (ตอนบันทึกใส่รหัสเดิมคืน).
    ห้ามใช้ตัวที่ถอดรหัสแล้วต่อ: แค่อ่าน doc.needs_pass อีกครั้ง MuPDF ก็ลองรหัสว่างทับกุญแจเดิม
    ส่วนที่ยังไม่ได้อ่านกลายเป็นขยะ บันทึกแล้วได้หน้าว่างทั้งไฟล์ (v0.6.87: ลบ/วาง/รวมหน้า)."""
    doc = _writable(res.doc, _holes(res.doc)[1])
    res.doc = pymupdf.open("pdf", doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_NONE)); res.pages = res.doc.page_count
    if _lost_contents(res.doc):
        res.holes = res.repaired = True
    _mend(res.doc, res)
    return res.doc


def open_pdf(path: str) -> OpenResult:
    pymupdf.TOOLS.mupdf_display_errors(False)
    _drain_warnings()
    res = OpenResult(doc=None)

    # อ่านเข้าหน่วยความจำ — ไม่ล็อกไฟล์ต้นฉบับ (สำคัญบน Windows)
    res.stamp = safefile.stamp(path)
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as e:
        res.why = f"อ่านไฟล์ไม่ได้: {e}"
        res.log.append(res.why)
        return res
    if not data.strip(b"\0\r\n\t "):
        res.why = "ไฟล์ว่าง ไม่มีข้อมูล — ดาวน์โหลดหรือคัดลอกไม่สำเร็จ"
        res.log.append(res.why)
        return res

    res.digest, res.signed = safefile.digest(data), safefile.is_signed(data)

    # ขั้นที่ 1: MuPDF
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
        if doc.needs_pass:
            res.log.append("ไฟล์มีรหัสผ่าน — ต้องใส่รหัสก่อน")
            res.doc, res.method = doc, "MuPDF"
            return res
        if not doc.is_pdf:            # MuPDF ดูเนื้อไฟล์เอง: รูป/หน้าเว็บที่ตั้งชื่อ .pdf ก็เปิดได้ แต่แก้แบบ PDF ไม่ได้
            if doc.is_reflowable:
                res.why = "ไฟล์นี้เป็นหน้าเว็บ ไม่ใช่ PDF — มักเกิดจากดาวน์โหลดตอนยังไม่ได้เข้าสู่ระบบ ให้ดาวน์โหลดใหม่"
                res.log.append(res.why)
                return res
            doc, res.converted = pymupdf.open("pdf", doc.convert_to_pdf()), True
            data = doc.tobytes()
            res.log.append("ไฟล์นี้เป็นรูปภาพ ไม่ใช่ PDF — แปลงเป็น PDF ให้แล้ว")
        if doc.page_count > 0:
            # บังคับโหลดทุกหน้าเพื่อให้เจอปัญหาตั้งแต่ตอนเปิด
            bad, total = [], doc.page_count          # ผังหน้าพัง: MuPDF เปลี่ยนจำนวนเป็น 0 หลังอ่านหน้าไม่ได้
            for i in range(total):
                try:
                    doc[i].get_text("text")
                except Exception as e:  # หน้าเสียบางหน้า
                    bad.append(f"หน้า {i + 1}: {e}")
            res.method, res.repaired = "MuPDF", bool(doc.is_repaired); said = _drain_warnings()
            if not doc.is_encrypted:
                gone = sum(not _is_page(doc, i) for i in range(total))       # MuPDF แสดงหน้าที่หายเป็นหน้าว่าง ไม่บอกอะไร
                miss, broken, harm = _holes(doc); hurt = _lost_contents(doc) + (_cut_contents(doc) if any(map(_CUT.search, said)) else 0) + any("zlib error" in w or "read error" in w for w in said)
                if gone or miss or broken:
                    new = _rebuild(doc, data)
                    if gone:
                        found = _salvage(doc, gone)
                        if found is not None and (new is None or found.page_count > new.page_count):
                            new = found
                        if new is None:
                            raise ValueError("ไม่เหลือหน้าที่อ่านได้")
                    res.holes = res.repaired = res.repaired or bool(gone or harm)
                    if new is not None:
                        res.lost, doc = max(0, total - new.page_count), new      # หน้าที่หลุดจากผังแต่หาเจอ ไม่นับว่าหาย
                    elif broken:
                        doc = _writable(doc, broken)
                elif res.repaired:
                    res.holes = _parts_missing(doc)
                if _lost_contents(doc) + hurt:
                    res.holes = res.repaired = True
                if res.repaired:
                    res.lost = max(res.lost, _told(data) - doc.page_count)
            res.doc, res.pages = doc, doc.page_count
            _mend(doc, res)
            res.log += said + _drain_warnings() + bad
            if res.repaired:
                res.log.insert(0, "ไฟล์เสีย — MuPDF สร้างโครงสร้างใหม่ให้แล้ว")
            return res
        res.log.append("MuPDF เปิดได้แต่ไม่พบหน้า — ลองซ่อมด้วย qpdf")
    except Exception as e:
        res.log.append(f"MuPDF เปิดไม่ได้: {e}")
    res.log += _drain_warnings()

    # ขั้นที่ 2: qpdf
    try:
        raw, told = _qpdf(data)
        doc = pymupdf.open(stream=raw, filetype="pdf")
        if not doc.page_count or not all(_is_page(doc, i) for i in range(doc.page_count)):
            raise ValueError("ผังหน้าพัง")
        _lost_contents(doc); res.doc, res.method, res.repaired = doc, "qpdf", True
        res.pages = doc.page_count
        res.lost = max(0, told - res.pages, _told(data) - res.pages) if res.pages else 0
        res.holes, res.unsure = True, not res.lost         # MuPDF เปิดไม่ได้เลย = เสียหนัก อาจมีหน้าหรือของในหน้าหายไป
        res.log.append(f"ซ่อมด้วย qpdf สำเร็จ ได้ {res.pages} หน้า")
    except Exception as e:
        res.log.append(f"qpdf ซ่อมไม่ได้: {e}")
        # ขั้นที่ 3: ผังหน้าหายทั้งผัง แต่ตัวหน้ายังอยู่
        try:
            doc = _salvage(pymupdf.open(stream=data, filetype="pdf"))
        except Exception as e2:
            res.log.append(f"หาหน้าในไฟล์ไม่ได้: {e2}"); doc = None
        if doc is not None:
            _lost_contents(doc); res.doc, res.method, res.repaired, res.holes, res.unsure = doc, "salvage", True, True, True; res.pages = doc.page_count
            _mend(doc, res); res.log.append(f"สร้างผังหน้าใหม่จากหน้าที่ยังอยู่ในไฟล์ ได้ {res.pages} หน้า")
        elif b"%PDF" not in data[:4096]:
            res.why = "ไฟล์นี้ไม่ใช่ PDF"
    res.log += _drain_warnings()
    return res


def save_clean(doc: pymupdf.Document, out_path: str, **kw) -> str:
    """บันทึกเป็นไฟล์ใหม่ที่โครงสร้างถูกต้อง (เขียน xref ใหม่ ลบ object ที่ไม่ใช้). คืน digest ของไฟล์ที่เขียน."""
    data = packed(doc, **kw)                     # ห้ามใส่ clean=True: ตัวกรองของ MuPDF ทำข้อความในไฟล์ขยับ
    with pymupdf.open("pdf", data) as new:       # ตรวจผลจริงก่อนแทนไฟล์เดิม
        if not new.needs_pass and new.page_count != doc.page_count:
            raise ValueError(f"ได้ {new.page_count} หน้า แต่ควรได้ {doc.page_count} หน้า")
    return safefile.put(out_path, data)
