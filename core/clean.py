"""ล้างข้อมูลแฝงก่อนส่งไฟล์ออกนอกบริษัท: หา -> ลบบนสำเนา -> ตรวจซ้ำ. ไฟล์ที่เปิดอยู่ไม่ถูกแก้."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import pymupdf

from .keepall import annots, attached, hidden_pages, lean, no_strays, own_registers, unseen
from .textfix import steady, strokes_kept

META = {"title": "ชื่อเรื่อง", "author": "ผู้สร้าง", "subject": "หัวข้อ", "keywords": "คำค้น", "creator": "สร้างด้วยโปรแกรม",
        "producer": "แปลงด้วยโปรแกรม", "creationDate": "วันที่สร้าง", "modDate": "วันที่แก้ไข"}
# key: (ชื่อ, ลบให้เลยไหม, คำอธิบาย)
ITEMS = {
    "meta": ("ข้อมูลผู้สร้างไฟล์", True, "ชื่อคน/บริษัท โปรแกรมที่ใช้ วันที่สร้างและแก้ไข"),
    "comments": ("คอมเมนต์และชื่อผู้เขียน", True, "กล่องข้อความ/ไฮไลต์/ตรายางยังเห็นเหมือนเดิมแต่แก้ไม่ได้แล้ว ส่วนโน้ตและข้อความที่ซ่อนอยู่ในคอมเมนต์ถูกลบ"),
    "files": ("ไฟล์แนบ", True, "ไฟล์อื่นที่ฝังมากับ PDF"),
    "script": ("สคริปต์และคำสั่งอัตโนมัติ", True, "โค้ดที่ทำงานเองเมื่อเปิดไฟล์"),
    "links": ("ลิงก์ไปไฟล์ในเครื่อง", True, "บอกชื่อโฟลเดอร์/เซิร์ฟเวอร์ของบริษัท (ลิงก์เว็บไซต์ไม่ถูกลบ)"),
    "photos": ("ข้อมูลในรูปถ่าย", True, "วันที่ถ่าย รุ่นกล้อง พิกัด GPS (ภาพไม่เปลี่ยน)"),
    "pages": ("หน้าที่ซ่อนอยู่ในไฟล์", True, "หน้าที่ถูกลบหรือไม่ได้เลือกตอนแยกไฟล์ แต่เนื้อหายังอยู่ในไฟล์"),
    "unseen": ("รูปที่ไม่มีหน้าไหนแสดง", True, "รูปที่ปิดทับ ลบ หรืออยู่ในหน้าที่ลบไปแล้ว ผู้รับยังดึงออกจากไฟล์ได้"),
    "private": ("ข้อมูลที่โปรแกรมอื่นฝังไว้", True, "ข้อมูลภายในของโปรแกรมที่ใช้ทำไฟล์ และภาพย่อเก่า"),
    "ocr": ("ข้อความ OCR ที่มองไม่เห็น", False, "ลบแล้วไฟล์สแกนจะค้นหา/คัดลอกข้อความไม่ได้"),
    "form": ("ช่องฟอร์มที่ยังแก้ได้", False, "ฝังค่าที่กรอกลงหน้า ผู้รับแก้ไม่ได้"),
}


@dataclass
class Found:
    count: dict = field(default_factory=dict)       # key -> จำนวน (เฉพาะที่พบ)
    detail: dict = field(default_factory=dict)      # key -> [ข้อความตัวอย่าง]
    covered: list = field(default_factory=list)     # [(หน้า, ข้อความ)] ข้อความใต้กรอบทึบ ยังคัดลอกได้
    layers: list = field(default_factory=list)      # ชื่อเลเยอร์ที่ปิดไว้
    signed: bool = False


# ---------------------------------------------------------------- JPEG
def strip_jpeg(b: bytes) -> bytes:
    """เอา EXIF/XMP/IPTC/คอมเมนต์ออก โดยไม่บีบภาพใหม่ (เก็บ JFIF, ICC, Adobe ที่มีผลกับสี). รูปแบบแปลก = คืนของเดิม."""
    if b[:2] != b"\xff\xd8":
        return b
    out, i = [b"\xff\xd8"], 2
    while i + 4 <= len(b):
        if b[i] != 0xFF:
            return b
        m = b[i + 1]
        if m == 0xFF:                       # ไบต์เติม
            i += 1; continue
        if m == 0xDA:                       # เริ่มข้อมูลภาพ: ที่เหลือคัดลอกทั้งหมด
            return b"".join(out) + b[i:]
        n = int.from_bytes(b[i + 2:i + 4], "big")
        if n < 2 or i + 2 + n > len(b):
            return b
        if m not in (0xE1, 0xED, 0xFE):
            out.append(b[i:i + 2 + n])
        i += 2 + n
    return b


def _jpegs(doc):
    for x in range(1, doc.xref_length()):
        if doc.xref_get_key(x, "Subtype")[1] == "/Image" and doc.xref_get_key(x, "Filter")[1].strip("[] ") == "/DCTDecode":
            yield x


# ---------------------------------------------------------------- หา
_LOCAL = re.compile(r"^(file:|[a-z]:[\\/]|\\\\)", re.I)


def _local_links(doc, page) -> list[tuple[int, str]]:
    """[(เลขวัตถุ, ที่อยู่)] ลิงก์ที่บอกที่อยู่ไฟล์ในเครื่อง/เครือข่าย."""
    out = []
    for x in annots(doc, page.xref):
        kind = doc.xref_get_key(x, "A/S")[1] if doc.xref_get_key(x, "Subtype")[1] == "/Link" else ""
        if kind in ("/Launch", "/GoToR", "/GoToE"):
            out.append((x, next((v for k in ("A/F/UF", "A/F/F", "A/F", "A/Win/F") for t, v in [doc.xref_get_key(x, k)] if t == "string"), "")))
        elif kind == "/URI" and _LOCAL.match(doc.xref_get_key(x, "A/URI")[1]):
            out.append((x, doc.xref_get_key(x, "A/URI")[1]))
    return out


def _info_xref(doc) -> int:
    t, v = doc.xref_get_key(-1, "Info")
    return int(v.split()[0]) if t == "xref" else 0


def _script_keys(doc):
    """[(xref, ชื่อช่อง)] ที่เก็บคำสั่งทำงานเอง."""
    cat, out = doc.pdf_catalog(), []
    for x in range(1, doc.xref_length()):
        keys = doc.xref_get_keys(x)
        if "AA" in keys and doc.xref_get_key(x, "AA")[0] != "null":
            out.append((x, "AA"))
        for k in ("A", "OpenAction"):
            if k in keys and (k == "A" or x == cat):
                t, v = doc.xref_get_key(x, k)
                body = doc.xref_object(int(v.split()[0])) if t == "xref" else v
                if re.search(r"/(JavaScript|Launch|SubmitForm|ImportData)\b", body) and not (k == "A" and "/Launch" in body):   # Launch ในลิงก์ = หมวด 'ลิงก์'
                    out.append((x, k))
    if doc.xref_get_key(cat, "Names/JavaScript")[0] != "null":
        out.append((cat, "Names/JavaScript"))
    return out


def _private_keys(doc):
    cat = doc.pdf_catalog()
    return [(x, k) for x in range(1, doc.xref_length()) for k in doc.xref_get_keys(x)
            if (k in ("PieceInfo", "Thumb", "LastModified") or k == "Metadata" and x != cat) and doc.xref_get_key(x, k)[0] != "null"]


def _covered(page) -> str:
    """ข้อความที่มีกรอบทึบวาดทับทีหลัง (ดูเหมือนปิดไว้ แต่ยังคัดลอกได้)."""
    boxes = [(d["seqno"], tuple(pymupdf.Rect(d["rect"]))) for d in page.get_drawings()
             if d["type"] in ("f", "fs") and (d.get("fill_opacity") is None or d["fill_opacity"] >= 0.99) and all(it[0] in ("re", "qu") for it in d["items"]) and len({str(it[1]) for it in d["items"]}) == 1]
    if not boxes:
        return ""
    out = []
    for s in page.get_texttrace():
        if s["type"] == 3:
            continue
        x0, y0, x1, y1 = s["bbox"]           # คัดกรอบที่แตะข้อความช่วงนี้ก่อน (ตารางมีได้เป็นพันกรอบ ตัวอักษรเป็นพันตัว)
        near = [b for n, b in boxes if n > s["seqno"] and b[0] < x1 and x0 < b[2] and b[1] < y1 and y0 < b[3]]
        for c in s["chars"] if near else ():
            l, t, r, m = c[3]; area = (r - l) * (m - t)
            if area > 0 and any(max(0.0, min(r, b[2]) - max(l, b[0])) * max(0.0, min(m, b[3]) - max(t, b[1])) > 0.8 * area for b in near):
                out.append(chr(c[0]))
    return "".join(out).strip()


def scan(doc: pymupdf.Document) -> Found:
    f = Found()

    def hit(key, n, *detail):
        if n:
            f.count[key] = f.count.get(key, 0) + n
            f.detail.setdefault(key, []).extend(d for d in detail if d)
    md = doc.metadata or {}
    for k, name in META.items():
        if md.get(k):
            hit("meta", 1, (name, _date(md[k]) if k.endswith("Date") else md[k]))
    ix = _info_xref(doc)
    std = {"Title", "Author", "Subject", "Keywords", "Creator", "Producer", "CreationDate", "ModDate", "Trapped"}
    for k in (doc.xref_get_keys(ix) if ix else []):
        if k not in std:
            hit("meta", 1, (k, doc.xref_get_key(ix, k)[1]))
    if doc.xref_get_key(doc.pdf_catalog(), "Metadata")[0] != "null" and not f.count.get("meta"):
        hit("meta", 1, ("XMP", ""))
    names = [n for n, _spec in attached(doc)]
    hit("files", len(names), *[("", n) for n in names])
    fields = 0
    for page in doc:
        for a in page.annots() or []:
            if a.type[0] == pymupdf.PDF_ANNOT_FILE_ATTACHMENT:
                hit("files", 1, ("", (a.file_info or {}).get("filename", ""))); continue
            i = a.info
            hit("comments", 1, (i.get("title") or "", (i.get("content") or "").replace("\n", " ")[:80]))
        for _x, to in _local_links(doc, page):
            hit("links", 1, ("", to))
        fields += sum(1 for _w in page.widgets() or [])
        if any(s["type"] == 3 and any(c[0] > 32 for c in s["chars"]) for s in page.get_texttrace()):
            hit("ocr", 1, ("", f"หน้า {page.number + 1}"))
        t = _covered(page)
        if t:
            f.covered.append((page.number, t[:80]))
    if hidden_pages(doc):       # นับเฉพาะที่ยังมีอะไรชี้ถึง: ที่เหลือหายเองตอนบันทึก
        hit("pages", len(hidden_pages(pymupdf.open("pdf", doc.tobytes(garbage=1)))))
    hit("unseen", len(unseen(doc)))
    hit("form", fields)
    hit("script", len(_script_keys(doc)))
    hit("private", len(_private_keys(doc)))
    for x in _jpegs(doc):
        raw = doc.xref_stream_raw(x); new = strip_jpeg(raw)
        if len(new) < len(raw):
            hit("photos", 1)
    f.layers = [o["name"] for o in doc.get_ocgs().values() if not o.get("on", True)]
    f.signed = doc.get_sigflags() > 0
    return f


def _date(s: str) -> str:
    m = re.match(r"D?:?(\d{4})(\d\d)?(\d\d)?(\d\d)?(\d\d)?", s)
    if not m:
        return s
    y, mo, d, h, mi = m.groups()
    return "/".join(x for x in (d, mo, y) if x) + (f" {h}:{mi}" if h and mi else "")


# ---------------------------------------------------------------- ลบ
def clean(src: pymupdf.Document, keys: set) -> pymupdf.Document:
    """คืนเอกสารใหม่ที่ลบสิ่งที่เลือกแล้ว (src ไม่เปลี่ยน)."""
    doc = pymupdf.open("pdf", src.tobytes(encryption=pymupdf.PDF_ENCRYPT_NONE))
    if "pages" in keys:
        no_strays(doc, 1)
    if "links" in keys:
        for page in doc:
            gone = [x for x, _to in _local_links(doc, page)]
            if gone:
                doc.xref_set_key(page.xref, "Annots", "[" + " ".join(f"{x} 0 R" for x in annots(doc, page.xref) if x not in gone) + "]")
    if "script" in keys:
        for x, k in _script_keys(doc):
            doc.xref_set_key(x, k, "null")
    if "files" in keys:
        if attached(doc):
            doc.xref_set_key(doc.pdf_catalog(), "Names/EmbeddedFiles", "null")
        for page in doc:
            for a in [a.xref for a in page.annots(types=[pymupdf.PDF_ANNOT_FILE_ATTACHMENT]) or []]:
                page.delete_annot(page.load_annot(a))
        cat = doc.pdf_catalog()
        for k in ("AF", "Collection"):
            if doc.xref_get_key(cat, k)[0] != "null":
                doc.xref_set_key(cat, k, "null")
    if "comments" in keys:
        for page in doc:
            for x in [a.xref for a in page.annots(types=[pymupdf.PDF_ANNOT_TEXT]) or []]:
                page.delete_annot(page.load_annot(x))
        doc.bake(annots=True, widgets=False)
        for page in doc:                                  # กล่อง Popup ที่เหลือเก็บข้อความ/ชื่อผู้เขียนไว้ได้
            _drop_popups(doc, page)
    if "form" in keys:
        doc.bake(annots=False, widgets=True)
    if "ocr" in keys:
        for page in doc:
            steady(page)                                  # scrub() กรองเนื้อหน้า: ข้อความที่เหลือต้องไม่ขยับ
        with strokes_kept(doc, range(doc.page_count)):
            doc.scrub(attached_files=False, clean_pages=True, embedded_files=False, hidden_text=True, javascript=False, metadata=False, redactions=False,
                      remove_links=False, reset_fields=False, reset_responses=False, thumbnails=False, xml_metadata=False)
    if "private" in keys:
        for x, k in _private_keys(doc):
            doc.xref_set_key(x, k, "null")
    if "photos" in keys:
        for x in list(_jpegs(doc)):
            raw = doc.xref_stream_raw(x); new = strip_jpeg(raw)
            if len(new) < len(raw):
                doc.update_stream(x, new, compress=False); doc.xref_set_key(x, "Filter", "/DCTDecode")
    if "meta" in keys:
        doc.set_metadata({}); doc.del_xml_metadata()
        if doc.xref_get_key(-1, "Info")[0] != "null":
            doc.xref_set_key(-1, "Info", "null")
        if doc.xref_get_key(doc.pdf_catalog(), "Metadata")[0] != "null":
            doc.xref_set_key(doc.pdf_catalog(), "Metadata", "null")
    if "unseen" in keys:
        own_registers(doc)
        for i in range(doc.page_count):
            lean(doc, doc.page_xref(i))
    return pymupdf.open("pdf", doc.tobytes(garbage=4, deflate=True))      # เขียนใหม่ทั้งไฟล์: เนื้อหาเวอร์ชันเก่าที่ค้างอยู่หายไปด้วย


def _drop_popups(doc, page) -> None:
    t, v = doc.xref_get_key(page.xref, "Annots")
    if t == "xref":
        v = doc.xref_object(int(v.split()[0]))
    refs = re.findall(r"(\d+) \d+ R", v) if t != "null" else []
    keep = [r for r in refs if doc.xref_get_key(int(r), "Subtype")[1] != "/Popup"]
    if len(keep) < len(refs):
        doc.xref_set_key(page.xref, "Annots", "[" + " ".join(f"{r} 0 R" for r in keep) + "]")
