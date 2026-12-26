"""เทสต์ "ของในไฟล์ต้องอยู่ครบ": สารบัญ ลิงก์ ไฟล์แนบ ป้ายเลขหน้า ชั้น XMP สิทธิ์ และตำแหน่งข้อความ
หลังเรียง/ลบ/รวม/คัดลอกหน้า บันทึก เลิกทำ. ลงทะเบียนกับชุดเดียวกับ core/selftest_gui.py. ข้อมูลสมมติเท่านั้น.
"""
from __future__ import annotations

import io
import random
import re
from pathlib import Path

import pymupdf

from . import blackout, clean, keepall, objects, pagetree
from .repair import open_pdf, save_clean
from .selftest_gui import Fakes, check

_XMP = ('<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?><x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description xmlns:pdfaid="http://www.aiim.org/pdfa/ns/id/" pdfaid:part="3" rdf:about=""/></rdf:RDF></x:xmpmeta><?xpacket end="w"?>')
_ALL = {"meta", "files", "comments", "links", "form", "script", "private", "photos", "ocr"}


def full_doc(tag="A", n=5) -> pymupdf.Document:
    """ไฟล์ที่มีของครบทุกชนิด: A1, A2 … คือข้อความแรกของหน้า."""
    d = pymupdf.open()
    for i in range(n):
        p = d.new_page(); p.insert_text((72, 80), f"{tag}{i + 1} text", fontsize=16); p.insert_text((72, 120), "see page 4 / website", fontsize=12)
    og = d.add_ocg("Draft" + tag, on=False); d[2].insert_text((72, 500), "layer text", oc=og)
    for i in range(n):
        p = d[i]; p.insert_link({"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(72, 108, 140, 124), "page": 3, "to": pymupdf.Point(0, 0)})
        p.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(145, 108, 200, 124), "uri": "https://example.com/" + tag})
        a = p.add_highlight_annot(pymupdf.Rect(72, 66, 120, 84)); a.set_info(content=f"note{tag}{i + 1}"); a.update()
    for k in (1, 3):
        f = pymupdf.Widget(); f.field_name, f.field_type, f.field_value, f.rect = f"box{k}{tag}", pymupdf.PDF_WIDGET_TYPE_TEXT, "val" + tag, pymupdf.Rect(72, 300, 200, 320); d[k].add_widget(f)
    d.set_toc([[1, f"{tag} one", 1], [2, f"{tag} part", 3], [1, f"{tag} two", 5]]); d.set_page_labels([{"startpage": 0, "prefix": tag + "-", "style": "D", "firstpagenum": 1}])
    d.embfile_add(f"inv{tag}.xml", b"<x/>" * 9); d.set_metadata({"title": "T" + tag}); d.set_xml_metadata(_XMP); c = d.pdf_catalog()
    for k, v in (("OutputIntents", "[<</Type/OutputIntent/S/GTS_PDFA1/OutputConditionIdentifier(sRGB)>>]"), ("Lang", "(th-TH)"), ("ViewerPreferences", "<</DisplayDocTitle true>>"),
                 ("PageMode", "/UseOutlines"), ("OpenAction", f"[{d.page_xref(1)} 0 R /Fit]")):
        d.xref_set_key(c, k, v)
    return pymupdf.open("pdf", d.tobytes())


def _name(p) -> str:
    return (p.get_text().split() or ["blank"])[0]


def see(d) -> dict:
    """ทุกอย่างในไฟล์ที่ไม่ใช่ตัวหนังสือบนหน้า — หน้าอ้างด้วยชื่อ ไม่ใช่เลข."""
    at = {d.page_xref(i): _name(p) for i, p in enumerate(d)}; nm = lambda i: _name(d[i]) if 0 <= i < len(d) else "-"; c = d.pdf_catalog()
    go = keepall._REF.search(d.xref_get_key(c, "OpenAction")[1] or "")
    return {"pages": list(at.values()), "toc": [(t[1], nm(t[2] - 1)) for t in d.get_toc()], "labels": [p.get_label() for p in d],
            "links": sorted((_name(p), nm(k["page"]) if k["kind"] == pymupdf.LINK_GOTO else k.get("uri") or "") for p in d for k in p.get_links()),
            "notes": sorted((_name(p), a.info["content"]) for p in d for a in p.annots() or []), "fields": sorted((_name(p), f.field_name[:4], f.field_value) for p in d for f in p.widgets() or []),
            "files": sorted(n for n, _s in keepall.attached(d)), "layers": sorted({(v["name"], v["on"]) for v in (d.get_ocgs() or {}).values()}), "xmp": "pdfaid" in (d.get_xml_metadata() or ""),
            "title": (d.metadata or {}).get("title"), "open": at.get(int(go[1]), "-") if go else "-", **{k: d.xref_get_key(c, k)[0] != "null" for k in ("OutputIntents", "Lang", "ViewerPreferences", "PageMode")}}


def _diff(a: dict, b: dict, skip=()) -> dict:
    return {k: (str(a[k])[:120], str(b[k])[:120]) for k in a if k not in skip and a[k] != b[k]}


def _sound(d) -> list[str]:
    """โครงสร้างผิดที่ qpdf พบ (ลำดับชื่อไฟล์แนบ ช่องฟอร์มหลุด คอมเมนต์ซ้ำ …)."""
    import pikepdf
    with pikepdf.open(io.BytesIO(d.tobytes())) as p:
        return [str(x)[-120:] for x in p.check_pdf_syntax()]


def _pos(p) -> list:
    return [(round(c["origin"][0]), round(c["origin"][1]), c["c"]) for b in p.get_text("rawdict")["blocks"] for ln in b.get("lines", []) for s in ln["spans"] for c in s["chars"]]


def _raw(*bodies: str) -> pymupdf.Document:
    """หน้าละ 1 content stream ดิบ (ฟอนต์ /helv)."""
    d = pymupdf.open()
    for body in bodies:
        p = d.new_page(); p.insert_text((500, 820), ".", fontname="helv", fontsize=2); d.update_stream(p.get_contents()[0], body.encode())
    return pymupdf.open("pdf", d.tobytes())


def _saved(b, d) -> pymupdf.Document:
    f = str(b.dir / f"k{random.getrandbits(40)}.pdf"); save_clean(d, f); return pymupdf.open(f)


@check("nothing in the file is lost: moving pages keeps all of it, combining brings the bookmarks, attachments, links and hidden layers of the added file, undo gives it all back")
def _(b):
    fb = str(b.dir / "B.pdf"); full_doc("B").save(fb); fa = str(b.dir / "A.pdf"); full_doc().save(fa); base, other, bad = see(full_doc()), see(full_doc("B")), []
    with Fakes(b) as fk:
        w = b.win(full_doc()); w.reorder_pages([4, 3, 2, 1, 0]); z = _saved(b, w.doc)
        bad += [("reorder", _diff(base, see(z), ("pages",)))] * bool(_diff(base, see(z), ("pages",)) or see(z)["pages"] != base["pages"][::-1] or _sound(z))
        w.undo(); bad += [("undo", _diff(base, see(w.doc)))] * bool(_diff(base, see(w.doc)))
        for at, first in ((None, 5), (1, 1)):
            w = b.win(full_doc()); [p.get_pixmap(dpi=20) for p in w.doc]; w._merge([fb], at)
            for where, d in (("screen", w.doc), ("file", _saved(b, w.doc))):
                s = see(d); want = {**base, "pages": base["pages"][:first] + other["pages"] + base["pages"][first:], "toc": base["toc"] + other["toc"], **{k: sorted(base[k] + other[k]) for k in ("links", "notes", "fields", "files", "layers")}}
                x = _diff(want, s, ("labels",)); bad += [("combine", at, where, x)] * bool(x or _sound(_saved(b, d)))
        w.combine_new([fa, fb]); s = see(w.doc); x = _diff({**base, **{k: base[k] + other[k] for k in ("pages", "toc")}, **{k: sorted(base[k] + other[k]) for k in ("links", "notes", "fields", "files", "layers")}}, s,
                                                            ("labels", "xmp", "title", "open", "OutputIntents", "Lang", "ViewerPreferences", "PageMode"))
        bad += [("combine new", x)] * bool(x)
        w = b.win(full_doc()); w.compress(); x = _diff(base, see(_saved(b, w.doc))); bad += [("reduce size", x)] * bool(x)
        w = b.win(full_doc()); f = fk.out(); [w._write(f) for _ in range(3)]; x = _diff(base, see(pymupdf.open("pdf", Path(f).read_bytes()))); bad += [("third save", x)] * bool(x)
        fk.seen and bad.append(fk.seen)
    return not bad, str(bad or "same")[:900]


@check("combining and copying: see-through colours look the same (the page's own way of mixing colours comes along), the order of the Tab key stays, a shared colour profile is copied once")
def _(b):
    bad = []

    def mixed(space, shared=False):
        d = pymupdf.open()
        for _i in range(3):
            p = d.new_page(width=200, height=200); g, c = d.get_new_xref(), d.get_new_xref()
            d.update_object(g, "<</Type/ExtGState/BM/Multiply/ca .7>>"); d.update_object(c, "<<>>")
            d.update_stream(c, b"0 .8 1 rg 20 20 120 120 re f /G gs 1 .3 0 rg 60 60 120 120 re f 0 1 0 0 k 100 20 60 60 re f")
            for k, v in (("Resources", f"<</ExtGState<</G {g} 0 R>>>>"), ("Contents", f"{c} 0 R"), ("Tabs", "/S")):
                d.xref_set_key(p.xref, k, v)
        if shared:
            i, g = d.get_new_xref(), d.get_new_xref(); d.update_object(i, "<</N 3/Alternate/DeviceRGB>>"); d.update_stream(i, b"profile" * 999); space = f"[/ICCBased {i} 0 R]"
        for p in d:
            if shared:
                d.update_object(g, f"<</Type/Group/S/Transparency/CS{space}>>")
            d.xref_set_key(p.xref, "Group", f"{g} 0 R" if shared else f"<</Type/Group/S/Transparency/CS/{space}>>")
        return pymupdf.open("pdf", d.tobytes())
    for space in ("DeviceRGB", "DeviceCMYK", "DeviceGray"):
        src = mixed(space); want = src[1].get_pixmap().samples; dst = pymupdf.open(); dst.new_page(); pagetree.insert_file(dst, src, 0)
        for how, d, k in (("combine", dst, 1), ("copy", pagetree.copy_pages(src, [2, 1]), 1), ("one page", pagetree.copy_pages(src, [1]), 0)):
            for when, e in (("screen", d), ("file", _saved(b, d))):
                off = max(abs(x - y) for x, y in zip(want, e[k].get_pixmap().samples)); bad += [(space, how, when, off)] * (off > 0 or e.xref_get_key(e[k].xref, "Tabs")[1] != "/S")
    src = mixed("", True)
    for how, d in (("combine", pymupdf.open()), ("copy", None)):
        d = d if d is not None else pagetree.copy_pages(src, [0, 1, 2])
        pagetree.insert_file(d, src) if how == "combine" else None
        n = sum(d.xref_get_key(x, "Alternate")[1] == "/DeviceRGB" for x in range(1, d.xref_length()) if d.xref_is_stream(x)); bad += [("profiles", how, n)] * (n != 1)
    return not bad, str(bad or "same")[:900]


@check("combining and copying: replies, review marks and both halves of 'replace text' come along and still belong together; the open file is not changed")
def _(b):
    bad = []

    def talk():
        d = pymupdf.open(); d.new_page(); d.new_page(); p = d[0]; made = []
        for i, text in enumerate(("question", "reply", "accepted", "old text", "new text")):
            a = p.add_text_annot((50, 50 + 40 * i), text); a.set_info(title="Ann"); a.update(); made.append(a.xref)
        for x, to, more in ((1, 0, "/R"), (2, 1, "/R"), (4, 3, "/Group")):
            d.xref_set_key(made[x], "IRT", f"{made[to]} 0 R"); d.xref_set_key(made[x], "RT", more)
        d.xref_set_key(made[2], "StateModel", "(Review)"); d.xref_set_key(made[2], "State", "(Accepted)"); keepall.own_marks(d)
        return pymupdf.open("pdf", d.tobytes())

    def told(d, page):
        out = []
        for x in keepall.annots(d, d.page_xref(page)):
            get = lambda key, of=x: d.xref_get_key(of, key)[1]
            to = int(get("IRT").split()[0]) if get("IRT") != "null" else 0
            own = lambda key: get(key) == "null" or int(get(key).split()[0]) in ({d.page_xref(page)} if key == "P" else set(keepall.annots(d, d.page_xref(page))))
            out.append((get("Subtype"), get("Contents"), get("Contents", to) if to else "", get("RT"), get("State"), get("Popup") != "null", own("P"), own("Popup"), own("Parent")))
        return out
    src = talk(); want, raw = told(src, 0), [src.xref_object(x) for x in range(1, src.xref_length())]
    if sum(bool(w[2]) for w in want) != 3:
        return False, f"test file is wrong: {want}"
    dst = pymupdf.open(); dst.new_page(); pagetree.insert_file(dst, src)
    for how, d, k in (("combine", dst, 1), ("copy", pagetree.copy_pages(src, [1, 0]), 1)):
        for when, e in (("screen", d), ("file", _saved(b, d))):
            got = told(e, k); bad += [(how, when, [w for w in want if w not in got], len(got))] * (got != want)
    bad += ["the open file was changed"] * (raw != [src.xref_object(x) for x in range(1, src.xref_length())])
    return not bad, str(bad or f"{len(want)} notes")[:900]


@check("a page taken out of a file carries nothing of the other pages (a form field on several pages used to bring them along, hidden); a field on every page stays one field with its own name")
def _(b):
    import pikepdf
    from pikepdf import Array as A, Dictionary as D, Name, String as T
    bad = []

    def form(with_page):
        d = pymupdf.open(); [d.new_page(width=300, height=300) for _i in range(3)]; q = pikepdf.open(io.BytesIO(d.tobytes()))

        def box(i, y, **k):
            o = q.make_indirect(D(Type=Name.Annot, Subtype=Name.Widget, Rect=A([10, y, 100, y + 20]), F=4, **k)); page = q.pages[i].obj
            if with_page:
                o.P = page
            page.Annots = A([*(page.get("/Annots") or []), o]); return o
        for i, pg in enumerate(q.pages):
            pg.obj.Contents = q.make_indirect(pikepdf.Stream(q, b"BT (PAGE%d) Tj ET" % i))
        group, same = q.make_indirect(D(T=T("group"))), q.make_indirect(D(T=T("number"), FT=Name.Tx, V=T("77")))
        group.Kids = A([box(i, 10, FT=Name.Tx, T=T(f"k{i}"), V=T(f"VALUE{i}"), Parent=group) for i in range(3)]); same.Kids = A([box(i, 60, Parent=same) for i in range(3)])
        q.pages[1].obj.Annots[0].A = D(S=Name.GoTo, D=A([q.pages[2].obj, Name.Fit])); q.Root.AcroForm = q.make_indirect(D(Fields=A([group, same]), DA=T("/Helv 0 Tf 0 g")))
        out = io.BytesIO(); q.save(out); return out.getvalue()

    def inside(d):
        with pikepdf.open(io.BytesIO(keepall.packed(d))) as q:      # ทางเดียวกับปุ่มบันทึก
            got = {f"page{i}" for o in q.objects if isinstance(o, pikepdf.Stream) for i in range(3) if b"PAGE%d" % i in o.read_bytes()}
            return got | {str(o.V) for o in q.objects if isinstance(o, D) and "/V" in o and str(o.V) != "77"}, [str(x)[-90:] for x in q.check_pdf_syntax()]
    for with_page in (True, False):
        data = form(with_page); new = lambda: pymupdf.open("pdf", data)
        for order in ([1], [0, 2], [2, 0, 1]):
            one, many = pymupdf.open(), new(); one.new_page(); [pagetree.insert_pages(one, new(), from_page=i, to_page=i) for i in order]; pagetree.select_pages(many, order)
            for how, d, skip in (("copy", pagetree.copy_pages(new(), order), 0), ("insert", one, 1), ("select", many, 0), *([("delete", pagetree.remove_pages(new(), [0, 2], data)[0], 0)] if order == [1] else [])):
                got, wrong = inside(d); names = [(p.number - skip, re.sub(r" \[\d+\]", "", w.field_name) if how == "insert" else w.field_name, w.field_value) for p in d for w in p.widgets()]
                want = [(k, *w) for k, i in enumerate(order) for w in ((f"group.k{i}", f"VALUE{i}"), ("number", "77"))]
                lost = [p.number for p in d for x in keepall.annots(d, p.xref) if with_page and d.xref_get_key(x, "P")[1] != f"{p.xref} 0 R"]
                bad += [(how, order, "boxes point at another page", lost)] * bool(lost)
                bad += [(how, order, with_page, sorted(got), wrong, names)] * (got != {x for i in order for x in (f"page{i}", f"VALUE{i}")} or bool(wrong) or names != want)
    src, old = pymupdf.open("pdf", form(True)), pymupdf.open(); getattr(old, "insert_" + "pdf")(src, from_page=1, to_page=1); old = pymupdf.open("pdf", old.tobytes(garbage=4))      # แบบที่รุ่นก่อน 0.6.87 แยกหน้า
    old.xref_set_key(keepall.annots(old, old.page_xref(0))[0], "P", f"{keepall.hidden_pages(old)[0]} 0 R")      # โปรแกรมอื่นบางตัวแยกหน้าแล้วช่องยังชี้หน้าเดิม
    f = clean.scan(old).count.get("pages"); z = clean.clean(old, {"pages"}); got, wrong = inside(z)
    lost = [p.number for p in z for x in keepall.annots(z, p.xref) if z.xref_get_key(x, "P")[1] != f"{p.xref} 0 R"]
    bad += [("clean", f, sorted(got), wrong, lost)] * (not f or bool(lost) or got != {"page1", "VALUE1"} or bool(wrong) or "pages" in clean.scan(z).count or "pages" in clean.scan(pagetree.copy_pages(src, [1])).count)
    return not bad, str(bad or "only the chosen pages")[:900]


@check("combining and copying: bookmarks keep level, colour, folding and place (turned and cropped pages too), links that go by name still work, attachments with the same name are both kept")
def _(b):
    bad = []

    def rich(rot=0, crop=False):
        d = pymupdf.open(); [d.new_page(width=600, height=800).insert_text((72, 72), f"R{i + 1}") for i in range(4)]
        d.set_toc([[1, "สารบัญ (ก) \\", 1, {"kind": 1, "to": pymupdf.Point(50, 300), "zoom": 0, "color": (1, 0, 0), "bold": True, "collapse": True}],
                   [2, "ย่อย", 2, {"kind": 1, "to": pymupdf.Point(0, 100), "zoom": 1.5, "italic": True}], [3, "ลึก", 3], [2, "b", 3], [1, "web", -1, {"kind": 2, "uri": "https://example.com/x(1)"}], [1, "end", 4]])
        if crop:
            d[0].set_cropbox(pymupdf.Rect(20, 30, 500, 700))
        if rot:
            d[0].set_rotation(rot); d[1].set_rotation(rot)
        d.embfile_add("a.xml", b"one"); return pymupdf.open("pdf", d.tobytes())

    def toc(d, move=0):
        return [(lv, t, p + move if p > 0 else p, {k: tuple(round(c, 1) for c in v) if k in ("to", "color") else v for k, v in x.items() if k in ("kind", "to", "zoom", "color", "bold", "italic", "collapse", "uri")})
                for lv, t, p, x in d.get_toc(simple=False)]
    for rot, crop, at in ((0, 0, -1), (90, 0, 2), (180, 0, 0), (270, 1, -1)):
        a, s = rich(), rich(rot, crop); k = 4 if at < 0 else at
        want = [(lv, t, p if p <= k else p + 4, x) for lv, t, p, x in toc(a)] + toc(s, k); pagetree.insert_file(a, s, at); z = _saved(b, a)
        bad += [("toc", rot, crop, at)] * (toc(a) != want or toc(z) != want); bad += _sound(z); bad += [("names", z.embfile_names())] * (sorted(z.embfile_get(n) for n in z.embfile_names()) != [b"one"] * 2)
    d = pymupdf.open(); [d.new_page().insert_text((72, 72), f"N{i + 1}") for i in range(3)]; c = d.pdf_catalog(); d[0].set_rotation(90)
    d.xref_set_key(c, "Names", f"<</Dests<</Names[(ch2)[{d.page_xref(1)} 0 R/XYZ 30 400 0]]>>>>"); d.xref_set_key(c, "Dests", f"<</old [{d.page_xref(2)} 0 R/XYZ 10 20 0]>>"); xs = []
    for i, a in enumerate(("/Dest(ch2)", "/A<</S/GoTo/D(ch2)>>", "/Dest/old", f"/Dest[{d.page_xref(2)} 0 R/XYZ 7 8 0]", "/A<</S/JavaScript/JS(1)>>")):
        x = d.get_new_xref(); d.update_object(x, f"<</Type/Annot/Subtype/Link/Rect[{70 + i * 40} 710 {100 + i * 40} 740]{a}>>"); xs.append(f"{x} 0 R")
    d.xref_set_key(d.page_xref(0), "Annots", f"[{' '.join(xs)}]"); d = pymupdf.open("pdf", d.tobytes()); m = pymupdf.open(); m.new_page(); pagetree.insert_file(m, d)
    for t, z, i in (("combine", _saved(b, m), 1), ("copy", _saved(b, pagetree.copy_pages(d, [0, 1, 2])), 0)):
        at, names, got = keepall._pages(z), z.resolve_names(), []
        for x in keepall.annots(z, z.page_xref(i)):
            to, pos, _n = keepall.goal(z, x, names, at); got.append((int(float(z.xref_get_key(x, "Rect")[1].strip("[]").split()[0])), to - i, pos))
        bad += [(t, got)] * (sorted(g for g in got if g[1] >= 0) != [(70, 1, "/XYZ 30 400 0"), (110, 1, "/XYZ 30 400 0"), (150, 2, "/XYZ 10 20 0"), (190, 2, "/XYZ 7 8 0")])
    return not bad, str(bad or "same")[:900]


@check("a deleted page or picture leaves nothing hidden in the saved file; other pages keep what they share with it; page labels stay valid")
def _(b):
    bad = []

    def inside(d, word: bytes) -> bool:
        return any(word in d.xref_object(x).encode() or d.xref_is_stream(x) and (word in d.xref_stream(x) or word.hex().encode() in d.xref_stream(x).lower())
                   for x in range(1, d.xref_length()) if d.xref_object(x) != "null")
    for what in ("field", "open", "struct", "link"):
        d = pymupdf.open(); [d.new_page().insert_text((72, 80), f"SECRET{i + 1} body") for i in range(3)]; c, x1 = d.pdf_catalog(), d.page_xref(0)
        if what == "field":
            f = pymupdf.Widget(); f.field_name, f.field_type, f.field_value, f.rect = "f", pymupdf.PDF_WIDGET_TYPE_TEXT, "SECRET1val", pymupdf.Rect(72, 300, 200, 320); d[0].add_widget(f)
        elif what == "open":
            d.xref_set_key(c, "OpenAction", f"[{x1} 0 R /Fit]")
        elif what == "struct":
            d.xref_set_key(c, "StructTreeRoot", f"<</Type/StructTreeRoot/K[<</Type/StructElem/S/P/Pg {x1} 0 R/K 0/ActualText(SECRET1 said)>><</Type/StructElem/S/P/Pg {d.page_xref(1)} 0 R/K 0/ActualText(SECRET2 said)>>]>>")
        else:
            d[1].insert_link({"kind": 1, "from": pymupdf.Rect(9, 9, 50, 50), "page": 0, "to": pymupdf.Point(0, 0)})
        d = pymupdf.open("pdf", d.tobytes()); d, why = pagetree.remove_pages(d, [0], d.tobytes()); z = _saved(b, d)
        bad += [("page", what, why)] * (inside(z, b"SECRET1") or not inside(z, b"SECRET2") or bool(why))
    d = _saved(b, full_doc()); n = [len(p.get_links()) for p in d]; d, _w = pagetree.remove_pages(d, [0], d.tobytes())      # หลังบันทึก ลิงก์ที่เหมือนกันเป็นวัตถุเดียวหลายหน้า
    bad += [("links of the other pages", [len(p.get_links()) for p in d])] * ([len(p.get_links()) for p in d] != n[1:])
    d = full_doc(); pagetree.insert_pages(d, pagetree.copy_pages(d, [1]), start_at=0); d, _w = pagetree.remove_pages(d, [0], d.tobytes()); starts = [k["startpage"] for k in d.get_page_labels()]
    bad += [("labels", starts)] * (len(set(starts)) != len(starts) or d[0].get_label() != "A-1")
    d = full_doc(); pagetree.insert_pages(d, pagetree.copy_pages(d, [1]), start_at=0); pagetree.select_pages(d, [0, 1, 2, 3])
    x = _sound(d); bad += [("fields after leaving pages out", x)] * (bool(x) or len(see(d)["fields"]) != 2)
    d = pymupdf.open(); px = [pymupdf.Pixmap(pymupdf.csRGB, (0, 0, w, 40), False) for w in (61, 83)]; [q.clear_with(60 + 90 * k) for k, q in enumerate(px)]
    for _i in range(2):
        p = d.new_page(); [p.insert_image((100 + 200 * k, 300, 200 + 200 * k, 370), pixmap=q) for k, q in enumerate(px)]
    t, v = d.xref_get_key(d.page_xref(0), "Resources"); r = d.get_new_xref(); d.update_object(r, v if t == "dict" else d.xref_object(int(v.split()[0])))      # สองหน้าใช้ทะเบียนเดียวกัน
    c = d.xref_get_key(d.page_xref(0), "Contents")[1]; [(d.xref_set_key(p.xref, "Resources", f"{r} 0 R"), d.xref_set_key(p.xref, "Contents", c)) for p in d]
    d = pymupdf.open("pdf", d.tobytes()); wide = lambda z: [sorted(im[2] for im in p.get_images()) for p in z]
    objects.delete_object(d[0], min(objects.image_objects(d[0]), key=lambda o: o.rect.x0)); z = _saved(b, d); bad += [("picture", wide(z))] * (wide(z) != [[83], [61, 83]])
    objects.delete_object(d[1], min(objects.image_objects(d[1]), key=lambda o: o.rect.x0)); z = _saved(b, d)
    bad += [("picture still inside", wide(z))] * any(z.xref_get_key(x, "Width")[1] == "61" for x in range(1, z.xref_length()))
    return not bad, str(bad or "clean")[:900]


_MOVES = {"print to pdf": "BT /helv 655.36 Tf .0183 0 0 .0183 72 500 Tm [(ab) -4000 (cd)] TJ 0 -1200 Td [(ef) -9000 (gh)] TJ ET", "minus": "BT /helv -655.36 Tf -.0183 0 0 -.0183 72 500 Tm [(ab) -4000 (cd)] TJ ET",
          "narrow": "BT /helv 12 Tf 80 Tz 72 500 Td [(ab) -4000 (cd)] TJ 40 -20 Td (ef) Tj 14 TL T* [(gh) -900 (ij)] TJ ET", "wide": "150 Tz BT /helv 12 Tf 3 Tc 9 Tw 72 500 TD [(a b) -1000 (cd)] TJ (e f) ' 2 1 (g h) \" ET",
          "in q": "q 1 0 0 -1 0 842 cm BT /helv 12 Tf 70 Tz 1 0 0 -1 72 300 Tm [(ab) -1000 (cd)] TJ ET Q BT /helv 12 Tf 72 300 Td [(ab) -1000 (cd)] TJ ET", "sideways": "BT /helv 12 Tf 60 Tz 0 1 -1 0 72 500 Tm [(ab) -1000 (cd)] TJ 0 -20 Td (ef) Tj ET"}


@check("text never moves: saving, erasing, blacking out and cleaning leave every other letter where it was — narrow/wide letters, 'Print to PDF' text, text inside a form, combined files, files with a password")
def _(b):
    bad = []

    def in_form(body):
        d = _raw(body); p = d[0]; t, v = d.xref_get_key(p.xref, "Resources"); f = d.get_new_xref()
        d.update_object(f, f"<</Type/XObject/Subtype/Form/BBox[0 0 595 842]/Resources {v}>>"); d.update_stream(f, body.encode())
        d.xref_set_key(p.xref, "Resources", f"<</XObject<</Fm {f} 0 R>>>>"); d.update_stream(p.get_contents()[0], b"q /Fm Do Q"); return pymupdf.open("pdf", d.tobytes())
    for k, body in _MOVES.items():
        for mk in (_raw, in_form):
            was = _pos(mk(body)[0]); look = mk(body)[0].get_pixmap(dpi=60).samples
            for how, fn in (("save", lambda d: d), ("erase", lambda d: pagetree.erase_rects(d[0], [pymupdf.Rect(2, 2, 8, 8)])), ("black out", lambda d: blackout.black_out(d[0], pymupdf.Rect(2, 2, 2.5, 2.5))),
                            ("clean", lambda d: clean.clean(d, _ALL))):
                d = mk(body); z = fn(d); z = _saved(b, z if isinstance(z, pymupdf.Document) else d)
                ink = sum(abs(p - q) > 90 for p, q in zip(z[0].get_pixmap(dpi=60).samples, look))
                bad += [(k, mk.__name__, how, ink)] * (_pos(z[0]) != was or ink > 12)
    src = _raw(_MOVES["print to pdf"], _MOVES["narrow"]); was = [_pos(p) for p in src]; f = str(b.dir / "m.pdf"); src.save(f); keep = b.main.ask_password
    lock = str(b.dir / "lock.pdf"); src.save(lock, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="u", owner_pw="own"); b.main.ask_password = lambda _w, d, _n: d.authenticate("u") and "u"
    try:
        with Fakes(b) as fk:
            w = b.win(pymupdf.open("pdf", src.tobytes())); w._merge([f]); o = fk.out(); w._write(o); bad += [("combined",)] * ([_pos(p) for p in pymupdf.open("pdf", Path(o).read_bytes())] != was * 2)
            w = b.main.MainWindow(); w.load(lock); pagetree.erase_rects(w.doc[0], [pymupdf.Rect(2, 2, 8, 8)]); o = fk.out(); w._write(o); d = pymupdf.open("pdf", Path(o).read_bytes()); bad += [("lock lost",)] * (not d.needs_pass)
            d.authenticate("u"); bad += [("locked",)] * ([_pos(p) for p in d] != was); w.dirty = False; w.close()
    finally:
        b.main.ask_password = keep
    return not bad, str(bad or "in place")[:900]


@check("restrictions stay: a file that may not be printed or changed keeps that after saving (with or without a password), and the password window shows what is allowed now")
def _(b):
    from .dialogs import SecurityDialog
    P = pymupdf; may = P.PDF_PERM_ACCESSIBILITY | P.PDF_PERM_COPY; every, bad = 3900, []; keep = b.main.ask_password; b.main.ask_password = lambda _w, d, _n: d.authenticate("u") and "u"
    try:
        for user in ("", "u"):
            f = str(b.dir / f"r{user}.pdf"); d = P.open(); d.new_page().insert_text((72, 72), "hello"); d.save(f, encryption=P.PDF_ENCRYPT_AES_256, user_pw=user, owner_pw="own", permissions=may)
            with Fakes(b) as fk:
                w = b.main.MainWindow(); w.load(f); o = fk.out(); w._write(o); z = P.open("pdf", Path(o).read_bytes());      # เปิดจากที่อยู่ไฟล์ = Windows ล็อก รอบหน้าเขียนทับไม่ได้
                need = bool(z.needs_pass); z.authenticate("u") if need else None
                bad += [("saved", user, need, z.permissions)] * (need != bool(user) or z.permissions & every != may & every)
                g = SecurityDialog(w, w.security); r = g.result_settings(); bad += [("window", user, r and r["permissions"])] * (not r or r["permissions"] & every != may & every or r["user_pw"] != user)
                w.dirty = False; w.close()
        f = str(b.dir / "free.pdf"); d.save(f); w = b.main.MainWindow(); w.load(f); bad += [("open file got a lock",)] * bool(w.security); w.close()
    finally:
        b.main.ask_password = keep
    return not bad, str(bad or "kept")[:900]


@check("cleaning before sending: attachments kept in branches are found and removed, links to files on this PC go even beside a script link, web links stay")
def _(b):
    d = pymupdf.open(); p = d.new_page(); p.insert_text((72, 72), "x"); d.embfile_add("price.xlsx", b"PRICELIST" * 9); c = d.pdf_catalog(); v = d.xref_get_key(c, "Names/EmbeddedFiles/Names")[1]; k = d.get_new_xref()
    d.update_object(k, f"<</Limits[(price.xlsx)(price.xlsx)]/Names{v}>>"); d.xref_set_key(c, "Names/EmbeddedFiles", f"<</Kids[{k} 0 R]>>"); xs = []
    for i, a in enumerate(("<</S/JavaScript/JS(1)>>", "<</S/Launch/F(C:/Users/somebody/q.xlsx)>>", "<</S/URI/URI(https://example.com)>>", "<</S/URI/URI(file:///C:/Users/somebody/b.pdf)>>")):
        x = d.get_new_xref(); d.update_object(x, f"<</Type/Annot/Subtype/Link/Rect[{10 + 20 * i} 10 {25 + 20 * i} 30]/A{a}>>"); xs.append(f"{x} 0 R")
    d.xref_set_key(p.xref, "Annots", f"[{' '.join(xs)}]"); d = pymupdf.open("pdf", d.tobytes()); f = clean.scan(d).count; z = clean.clean(d, _ALL)
    text = b"".join(z.xref_object(x).encode() + (z.xref_stream(x) if z.xref_is_stream(x) else b"") for x in range(1, z.xref_length()))
    ok = f.get("files") == 1 and f.get("links") == 2 and not any(t in text for t in (b"PRICELIST", b"price.xlsx", b"somebody")) and b"example.com" in text
    return ok, f"found {f}"


@check("the same note on two pages: each page has its own, changing one leaves the other (new file, and a file where they were already one)")
def _(b):
    bad = []
    for one in (False, True):
        d = pymupdf.open(); [d.new_page() for _ in range(3)]; x = 0
        for p in d:
            if not (one and x):
                x = d.get_new_xref(); d.update_object(x, "<</Type/Annot/Subtype/Text/Rect[100 100 120 120]/Contents(same)>>")
            d.xref_set_key(p.xref, "Annots", f"[{x} 0 R]")
        f = str(b.dir / f"n{one}.pdf"); d.save(f) if one else save_clean(d, f); own = {x for q in pymupdf.open(f) for x in keepall.annots(q.parent, q.xref)}; e = open_pdf(f).doc; p = e[0]; a = next(p.annots()); a.set_info(content="new"); a.update()
        got = [a.info["content"] for p in e for a in p.annots()]; bad += [(one, got, len(own))] * (got != ["new", "same", "same"] or not one and len(own) != 3)
    return not bad, str(bad or "own")


@check("OCR without tesseract.exe replaces only what is printed on the page: comments, links, bookmarks and attachments stay, on turned and cropped pages too")
def _(b):
    from . import ocr, shrink
    keep, bad = ocr._ocr_page_builtin, []

    def fake(pix, *_a):
        d = pymupdf.open(); p = d.new_page(width=pix.width * 72 / pix.xres, height=pix.height * 72 / pix.yres); p.insert_image(p.rect, pixmap=pix); p.insert_text((9, 20), "READ", render_mode=3); return d.tobytes(), "READ"
    ocr._ocr_page_builtin = fake
    try:
        for rot, crop in ((0, 0), (90, 0), (180, 1), (270, 0)):
            t = pymupdf.open(); p = t.new_page(); p.draw_rect(pymupdf.Rect(300, 600, 500, 700), fill=(1, 0, 0)); p.draw_rect(pymupdf.Rect(60, 60, 200, 90), fill=(0, 0, 1)); px = p.get_pixmap(dpi=100)
            d = pymupdf.open(); [d.new_page().insert_image((0, 0, 595, 842), pixmap=px) for _ in range(2)]; p = d[0]
            if crop:
                p.set_cropbox(pymupdf.Rect(30, 40, 560, 800))
            p.set_rotation(rot); a = p.add_highlight_annot(pymupdf.Rect(70, 80, 200, 105)); a.set_info(content="n1"); a.set_opacity(.5); a.update()
            p.insert_link({"kind": 1, "from": pymupdf.Rect(10, 10, 90, 40), "page": 1, "to": pymupdf.Point(0, 0)}); d.set_toc([[1, "c", 1]]); d.embfile_add("a.txt", b"x"); d = pymupdf.open("pdf", d.tobytes())
            z, _t, _log = ocr.ocr_document(d, "", None, dpi=100); z = pymupdf.open("pdf", z.tobytes(garbage=3)); s, w = see(z), see(d)
            left = {k: (w[k], s[k]) for k in ("files", "title") if w[k] != s[k]} or [len(s[k]) for k in ("toc", "notes", "links")] != [1, 1, 1]
            bad += [(rot, crop, left, shrink.worst(d[0], z[0]))] * bool(left or shrink.worst(d[0], z[0]) > 40 or "READ" not in z[0].get_text())
    finally:
        ocr._ocr_page_builtin = keep
    return not bad, str(bad or "kept")[:900]


@check("page commands in any order (random, 25 rounds): pages, look, bookmarks, links, notes, fields, attachments and layers are right after every step, and qpdf finds no fault")
def _(b):
    from .shrink import shrink
    bad, look = [], lambda d: [bytes(p.get_pixmap(dpi=20).samples) for p in d]
    for seed in range(25):
        r = random.Random(seed); d, tag, log = full_doc(), 0, []
        for _step in range(4):
            n = len(d); op = r.choice(["reorder", "delete", "select", "combine", "paste", "save", "turn", "reduce"][:: 1 if n > 2 else 3]); log.append(op); a, la = see(d), look(d); order = list(range(n)); more = None
            if op == "reorder":
                r.shuffle(order); pagetree.select_pages(d, order)
            elif op in ("delete", "select"):
                gone = r.sample(range(n), r.randint(1, min(2, n - 1))); order = [i for i in order if i not in gone]
                if op == "delete":
                    d, _w = pagetree.remove_pages(d, gone, d.tobytes())
                else:
                    pagetree.select_pages(d, order)
            elif op == "combine":
                tag += 1; more = full_doc("BCDEF"[tag - 1]); at = r.randint(0, n); pagetree.insert_file(d, more, at); order[at:at] = [-1] * 5
            elif op == "paste":
                pick = sorted(r.sample(range(n), 2)); at = r.randint(0, n); pagetree.insert_pages(d, pymupdf.open("pdf", pagetree.copy_pages(d, pick).tobytes(garbage=3)), start_at=at); order[at:at] = pick
            elif op == "save":
                d = _saved(b, d)
            elif op == "turn":
                i = r.randrange(n); d[i].set_rotation((d[i].rotation + 90) % 360); la = None
            else:
                shrink(d, 150, 80)
            s, m = see(d), see(more) if more else None; it = iter(m["pages"] if m else ()); names = [a["pages"][i] if i >= 0 else next(it) for i in order]; live = set(names)
            it = iter(look(more) if more else ()); want = la and [la[i] if i >= 0 else next(it) for i in order]
            wrong = [k for k in ("xmp", "title", "OutputIntents", "Lang", "ViewerPreferences", "PageMode") if s[k] != a[k]]
            wrong += ["pages"] * (s["pages"] != names) + ["look"] * bool(want and look(d) != want) + ["files"] * (s["files"] != sorted(a["files"] + (m["files"] if m else [])))
            wrong += ["layers"] * (not set(a["layers"] + (m["layers"] if m else [])) <= set(s["layers"]) or any(on for _n, on in s["layers"])) + ["notes"] * (not {x for x in a["notes"] if x[0] in live} <= set(s["notes"]))
            wrong += ["fields"] * ({x[0] for x in s["fields"]} != {x[0] for x in a["fields"] + (m["fields"] if m else []) if x[0] in live})
            if op != "select":              # select = ทางสำรอง: หัวข้อของหน้าที่หายถูกตัดออก
                wrong += ["toc"] * (s["toc"] != [(t, p if p in live else "-") for t, p in a["toc"]] + (m["toc"] if m else []))
            fault = _sound(_saved(b, d)); x = _diff(s, see(_saved(b, d))); wrong += [str(fault[:1])] * bool(fault) + [str(x)] * bool(x)
            if wrong:
                bad.append((seed, log, wrong)); break
    return not bad, str(bad[:4] or "25 rounds")[:900]
