"""ลดขนาดไฟล์: ย่อรูปแล้วตรวจว่าทุกหน้ายังหน้าตาเหมือนเดิม + กู้รูปที่รุ่นก่อน v0.6.86 ทำเสีย.

ห้ามใช้ Document.rewrite_images() ของ PyMuPDF (รุ่นก่อนใช้): 2.2 ทำรูปเทา/CMYK อ่านไม่ได้ (2.3 ยังเสียเมื่อเป็น CalGray)
และทั้งสองรุ่นย่อรูปที่ใช้ซ้ำหลายหน้า (โลโก้ ตราประทับ) ซ้ำทุกหน้า: หน้าที่ 6 เหลือ 5 dpi. ที่นี่ย่อรูปละครั้งเดียว
ตามจุดที่รูปนั้นใหญ่ที่สุด เขียนทับเลขวัตถุเดิม และไม่แปลงชนิดสี.
"""
from __future__ import annotations

import re
import zlib
from math import hypot
from operator import sub

import pymupdf

from .keepall import packed

_CHANNELS = {"/DeviceGray": 1, "/CalGray": 1, "/G": 1, "/DeviceRGB": 3, "/CalRGB": 3, "/Lab": 3, "/RGB": 3, "/DeviceCMYK": 4, "/CMYK": 4}
LOOK_DPI, LOOK_SHRINK = 144, 4     # เทียบภาพย่อ: 1 จุด = 8/72 นิ้ว (ความคมที่หายไปไม่นับ สีและรูปทรงที่เปลี่ยนนับ)
GAIN = .95                         # เปลี่ยนรูปเฉพาะเมื่อเล็กลงจริง
LIMIT = 40                         # ต่างได้มากสุดต่อจุด (0-255). วัดจริง: ย่อปกติ 0-18, รูปที่เสีย 70 ขึ้นไป


def _jpeg_channels(raw: bytes) -> int:
    """จำนวนช่องสีที่เขียนไว้ในตัวรูป JPEG เอง (0 = อ่านไม่ออก)."""
    i = 2
    while raw[:2] == b"\xff\xd8" and i + 9 < len(raw):
        if raw[i] != 0xFF or raw[i + 1] == 0xFF:
            i += 1; continue
        m = raw[i + 1]
        if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
            return raw[i + 9]
        i += 2 if 0xD0 <= m <= 0xD9 or m == 1 else 2 + int.from_bytes(raw[i + 2:i + 4], "big")
    return 0


def _told_channels(doc, xref: int) -> int:
    """จำนวนช่องสีตามป้ายในไฟล์ (0 = ไม่มีป้าย หรือเป็นแบบที่ไม่เกี่ยว)."""
    t, v = doc.xref_get_key(xref, "ColorSpace")
    if t == "xref":
        v = doc.xref_object(int(v.split()[0]), compressed=True)
    v = v.strip("[ ")
    m = re.match(r"/ICCBased\s*(\d+) \d+ R", v)
    if m:
        t, n = doc.xref_get_key(int(m[1]), "N")
        return int(n) if t == "int" else 0
    return _CHANNELS.get(re.match(r"/?\w*", v)[0], 0)


def heal(doc) -> int:
    """รุ่นก่อน v0.6.86 เก็บรูปเทา/CMYK เป็น JPEG 3 ช่องสี แต่ปล่อยป้ายไว้ 1 หรือ 4 ช่อง: เนื้อรูปยังดี ป้ายผิด จึงอ่านเพี้ยน.
    แก้ป้ายชนิดสีของรูปที่เสีย (เนื้อ 3 ช่อง ป้าย 1 หรือ 4 ช่อง). คืนจำนวนรูปที่แก้."""
    n = 0
    for x in range(1, doc.xref_length()):
        try:
            if doc.xref_get_key(x, "Filter")[1].strip("[] ") != "/DCTDecode" or doc.xref_get_key(x, "Subtype")[1] != "/Image":
                continue
            if _told_channels(doc, x) in (1, 4) and _jpeg_channels(doc.xref_stream_raw(x)) == 3:
                doc.xref_set_key(x, "ColorSpace", "/DeviceRGB"); doc.xref_set_key(x, "Decode", "null"); n += 1
        except Exception:         # วัตถุที่อ่านไม่ออก: ไม่ใช่รูปที่คำสั่งนี้ทำเสีย
            continue
    return n


def _look(page) -> tuple:
    p = page.get_pixmap(dpi=LOOK_DPI, colorspace=pymupdf.csRGB, alpha=False)
    if min(p.width, p.height) >= 32:
        p.shrink(LOOK_SHRINK)
    return p.width, p.height, p.samples


def worst(a, b) -> int:
    """จุดที่ต่างกันมากที่สุดระหว่างสองหน้า (0-255). ขนาดหน้าไม่เท่ากัน = 255."""
    a, b = _look(a), _look(b)
    if a[:2] != b[:2]:
        return 255
    return 0 if a[2] == b[2] else max(map(abs, map(sub, a[2], b[2])))


def _changed(before, doc) -> list[int]:
    """หน้าที่หน้าตาเปลี่ยนไป. เปิดจากข้อมูลที่จะบันทึก ไม่ใช่ตัวที่เปิดอยู่ (ตัวนั้นอาจวาดจากรูปที่จำไว้)."""
    after = pymupdf.open("pdf", doc.tobytes())
    return [i for i in range(before.page_count) if worst(before[i], after[i]) > LIMIT]


def _sizes(doc) -> dict[int, float]:
    """เลขวัตถุของรูป -> ความละเอียด (dpi) ตรงที่วางใหญ่ที่สุดในทั้งไฟล์."""
    out: dict[int, float] = {}
    for page in doc:
        ims = page.get_images()
        have = {im[2:4]: im[0] for im in ims}                             # (กว้าง, สูง) -> เลขวัตถุ
        clash = len(have) != len({im[0] for im in ims})                   # ขนาดซ้ำกัน: ให้ไลบรารีเทียบเนื้อรูป (ช้า ต้องถอดรูป 2 รอบ)
        for im in page.get_image_info(xrefs=clash) if ims else []:
            a, b, c, d = im["transform"][:4]; w, h = hypot(a, b), hypot(c, d)
            x = im["xref"] if clash else have.get((im["width"], im["height"]))
            if x and w and h:
                dpi = min(im["width"] / w, im["height"] / h) * 72
                out[x] = min(dpi, out.get(x, dpi))
    return out


def _write(doc, xref: int, data: bytes, keys: dict[str, str]) -> None:
    doc.update_stream(xref, data, compress=0)              # ลบ Filter/DecodeParms เดิมด้วย: ใส่ป้ายทีหลังเสมอ
    for k, v in keys.items():
        doc.xref_set_key(xref, k, v)


def _fax(doc, xref: int, old: bytes) -> None:
    """ขาวดำล้วน: บีบแบบแฟกซ์ (G4) ไม่เสียรายละเอียดเลย."""
    w, h = (int(doc.xref_get_key(xref, k)[1]) for k in ("Width", "Height")); line = (w + 7) // 8; bits = doc.xref_stream(xref)
    if doc.xref_get_key(xref, "Filter")[1].strip("[] ") not in ("/FlateDecode", "/LZWDecode", "/RunLengthDecode", "null") or len(bits) < line * h:
        return
    m = pymupdf.mupdf; buf = m.fz_new_buffer_from_copied_data(bits[:line * h])
    new = m.fz_buffer_extract_copy(m.fz_compress_ccitt_fax_g4(m.ll_fz_buffer_storage(buf.m_internal)[1], w, h, line))
    if len(new) < len(old) * GAIN:
        _write(doc, xref, new, {"Filter": "/CCITTFaxDecode", "DecodeParms": f"<</K -1/Columns {w}/Rows {h}>>"})


def _smaller(doc, xref: int, dpi: float, target: int, quality: int) -> None:
    """ย่อรูปเดียว. รูปแบบที่ไม่แน่ใจ หรือไม่เล็กลง = ไม่แตะ."""
    key = lambda k: doc.xref_get_key(xref, k)
    old = doc.xref_stream_raw(xref)
    if key("Filter")[0] == "null":
        old = zlib.compress(old)              # ตอนบันทึกถูกบีบอยู่แล้ว: เทียบกับขนาดนั้น
    if key("BitsPerComponent")[1] == "1" and key("ColorSpace")[1] == "/DeviceGray":
        return _fax(doc, xref, old)
    if key("BitsPerComponent")[1] == "1" or key("SMaskInData")[1] not in ("null", "0"):
        return
    if key("SMask")[0] == "xref" and doc.xref_get_key(int(key("SMask")[1].split()[0]), "Matte")[0] != "null":
        return
    pix, told = pymupdf.Pixmap(doc, xref), _told_channels(doc, xref)
    t, cs = key("ColorSpace"); cs = doc.xref_object(int(cs.split()[0]), compressed=True) if t == "xref" else cs
    label = {}
    if cs.strip("[ ").startswith("/Indexed") and pix.n - pix.alpha == 3:          # จานสี: ได้สี RGB ออกมาแล้ว
        label = {"ColorSpace": "/DeviceRGB"}
    elif t == "null" and pix.n in (1, 3):                                          # JPEG 2000 ไม่ต้องมีป้าย
        label = {"ColorSpace": {1: "/DeviceGray", 3: "/DeviceRGB"}[pix.n]}
    elif told != pix.n or "/Lab" in cs:
        return
    if pix.alpha or not pix.colorspace:         # สีที่ถูกเจาะให้โปร่ง (Mask) / แม่พิมพ์ (ImageMask)
        return
    if dpi > target + 10:
        pix = pymupdf.Pixmap(pix, max(1, round(pix.width * target / dpi)), max(1, round(pix.height * target / dpi)), None)
    new = pix.tobytes("jpeg", jpg_quality=quality)
    if len(new) < len(old) * GAIN and _jpeg_channels(new) == pix.n:
        _write(doc, xref, new, {"Filter": "/DCTDecode", "Width": str(pix.width), "Height": str(pix.height), "BitsPerComponent": "8", "Decode": "null", **label})


def shrink(doc, dpi: int, quality: int) -> tuple[int, int]:
    """ย่อรูปใน doc. คืน (ขนาดไฟล์หลังย่อ, จำนวนหน้าที่คงรูปเดิมไว้เพราะย่อแล้วเพี้ยน).
    หน้าตาเปลี่ยนแม้คืนรูปแล้ว = ValueError ให้ผู้เรียกคืนไฟล์ทั้งไฟล์. เลขวัตถุใน doc เปลี่ยนหลังเรียก."""
    before = pymupdf.open("pdf", doc.tobytes())
    for x, at in _sizes(before).items():
        _smaller(doc, x, at, dpi, quality)
    doc.subset_fonts()
    kept = _changed(before, doc)
    if kept:
        for x in {im[0] for i in kept for im in before[i].get_images(full=True)}:
            doc.update_stream(x, before.xref_stream_raw(x), compress=0)
            doc.update_object(x, before.xref_object(x))        # ทีหลังเสมอ: update_stream ลบป้ายวิธีบีบอัด
        still = _changed(before, doc)
        if still:
            raise ValueError(f"หน้า {still[0] + 1} หน้าตาเปลี่ยนไป")
    return len(packed(doc)), len(kept)
