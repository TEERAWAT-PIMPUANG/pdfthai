"""เทสต์ "ไฟล์ที่ทำมาแปลก": ข้อความสำรองใต้กรอบดำ ฟอร์มที่ช่องชื่อซ้ำ/มีรหัส/XFA ไฟล์ที่มีรหัสผ่าน คอมเมนต์ที่ฝังในหน้า.
ข้อมูลในเทสต์แต่งขึ้นทั้งหมด. ลงทะเบียนกับชุดเดียวกับ core/selftest_gui.py."""
from __future__ import annotations

import io
import re
from pathlib import Path

import pikepdf
import pymupdf
from pikepdf import Array as A
from pikepdf import Dictionary as D
from pikepdf import Name, Stream
from pikepdf import String as T

from . import blackout, keepall, pagetools, pagetree
from . import formfield as FF
from .repair import open_pdf
from .selftest_gui import Fakes, check

BOX = pymupdf.Rect(95, 80, 175, 118)      # กรอบที่คลุมคำ SECRET ที่ (100, 200) ในหน้าสูง 300


def _pages(n=1, w=300, h=300, body=b"BT /F1 12 Tf 20 20 Td (KEEP %d) Tj ET\n"):
    """n หน้าเปล่าที่มีฟอนต์ F1 และคำ KEEP 1, KEEP 2 … นอกกรอบ."""
    d = pymupdf.open()
    for _ in range(n):
        d.new_page(width=w, height=h)
    q = pikepdf.open(io.BytesIO(d.tobytes())); f = q.make_indirect(D(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
    for i, p in enumerate(q.pages):
        p.obj.Resources = D(Font=D(F1=f)); p.obj.Contents = q.make_indirect(Stream(q, body % (i + 1)))
    return q


def _out(q, **kw) -> bytes:
    b = io.BytesIO(); q.save(b, **kw); return b.getvalue()


def _raw(d) -> bytes:
    return b"".join(d.xref_object(x).encode() + ((d.xref_stream(x) or b"") if d.xref_is_stream(x) else b"") for x in range(1, d.xref_length()))


def _text(p) -> str:
    return " ".join(p.get_text().split())


@check("black-out and erase: the words are gone from the file, also the spare copy kept for screen readers and search; other words keep theirs")
def _(b):
    bad = []; word, glyph = b"BT /F1 14 Tf 100 200 Td (SECRET) Tj ET", b"BT /F1 14 Tf 100 200 Td (S E C) Tj ET"
    far = b"\n/Span <</ActualText (OTHER)>> BDC BT /F1 12 Tf 20 250 Td (0ther) Tj ET EMC"
    kinds = {"beside": (b"/Span <</ActualText (SECRET)>> BDC " + glyph + b" EMC", {}, {}), "same": (b"/Span <</ActualText (SECRET)>> BDC " + word + b" EMC", {}, {}),
             "listed": (b"/Span /P0 BDC " + glyph + b" EMC", dict(ActualText=T("SECRET")), {}), "tree": (b"/P <</MCID 0>> BDC " + glyph + b" EMC", {}, dict(ActualText=T("SECRET"))),
             "drawing": (b"/Figure <</MCID 0>> BDC 100 190 50 20 re f EMC", {}, dict(Alt=T("SECRET")))}
    for k, (body, props, tree) in kinds.items():
        q = _pages(); p = q.pages[0].obj; p.Contents = q.make_indirect(Stream(q, p.Contents.read_bytes() + body + far))
        if props:
            p.Resources.Properties = D(P0=q.make_indirect(D(**props)))
        if tree:
            r = q.make_indirect(D(Type=Name.StructTreeRoot)); e = q.make_indirect(D(Type=Name.StructElem, S=Name.P, P=r, Pg=p, K=0, **tree)); r.K = e
            r.ParentTree = q.make_indirect(D(Nums=A([0, A([e])]))); p.StructParents = 0; q.Root.StructTreeRoot = r
        for how, fn in (("black", lambda d: blackout.black_out(d[0], BOX)), ("erase", lambda d: pagetree.erase_rects(d[0], [BOX]))):
            d = pymupdf.open("pdf", _out(q)); fn(d); raw = _raw(pymupdf.open("pdf", keepall.packed(d)))
            bad += [(k, how)] * (b"SECRET" in raw or b"OTHER" not in raw or "KEEP" not in _text(d[0]))
    return not bad, str(bad or "gone")


@check("black-out takes the lines under the box out of the file (signature, bar code) and leaves the part outside where it was, also in a form used twice and on turned pages")
def _(b):
    from .linecut import _box, _touch
    bad = []; sign = b"3 w 0.8 0 0 RG 100 195 m 120 230 150 180 260 210 c 270 240 l S 2 w 105 190 m 118 199 125 189 160 200 c S " + b" ".join(b"%d 184 m %d 198 l" % (x, x) for x in range(110, 150, 4)) + b" S 1 w 10 200 m 290 200 l S 40 150 230 90 re S\n"
    under = tuple(pymupdf.Rect(97, 184, 173, 218))
    for how in ("page", "form"):
        for turn in (0, 90, 180, 270):
            q = _pages(); p = q.pages[0].obj; p.Rotate = turn; keep = p.Contents.read_bytes(); body = sign
            if how == "form":
                p.Resources.XObject = D(Fx=q.make_indirect(Stream(q, sign, Type=Name.XObject, Subtype=Name.Form, BBox=A([0, 0, 300, 300])))); body = b"/Fx Do q .4 0 0 .4 10 20 cm /Fx Do Q"
            p.Contents = q.make_indirect(Stream(q, keep + body)); d = pymupdf.open("pdf", _out(q)); was = d[0].get_pixmap(matrix=pymupdf.Matrix(2, 2)); r = blackout.black_out(d[0], BOX); z = pymupdf.open("pdf", keepall.packed(d)); now = z[0].get_pixmap(matrix=pymupdf.Matrix(2, 2))
            hide = (BOX + (-3, -3, 3, 3)) * z[0].rotation_matrix; hide.normalize(); hide = hide * pymupdf.Matrix(2, 2)
            old, new = was.samples, now.samples; moved = sum(1 for i in range(0, len(old), 3) if abs(old[i + 1] - new[i + 1]) > 60 and not hide.contains(pymupdf.Point(i // 3 % was.width, i // 3 // was.width)))
            left = 0
            for g in z[0].get_drawings():
                for it in g["items"]:
                    k = [(v.x, 300 - v.y) for v in it[1:]] if it[0] in "cl" else []; flat = len(k) == 2 and abs(k[0][1] - k[1][1]) < 0.5 and abs(k[0][0] - k[1][0]) > 100
                    left += bool(k) and not flat and _touch(_box(k, (1, 0, 0, 1, 0, 0)), under) and g["type"] != "fs"
            bad += [(how, turn, r, f"moved {moved}", f"left {left}")] * (bool(r) or moved > 4 or left)
    return not bad, str(bad or "cut")[:700]


@check("black-out says what it could not take out: a solid drawing that reaches past the box, a picture used as a fill pattern; table lines and page panels do not count")
def _(b):
    from PySide6.QtWidgets import QMessageBox
    bad = []; pic = pymupdf.Pixmap(pymupdf.csRGB, (0, 0, 40, 40), 0); pic.set_rect(pic.irect, (200, 60, 20)); pic.set_rect((0, 0, 20, 20), (20, 60, 200))
    def go(body, step=300):
        q = _pages(); p = q.pages[0].obj; im = q.make_indirect(Stream(q, pic.samples, Type=Name.XObject, Subtype=Name.Image, Width=40, Height=40, BitsPerComponent=8, ColorSpace=Name.DeviceRGB))
        t = Stream(q, b"q 260 0 0 130 20 140 cm /I0 Do Q", Type=Name.Pattern, PatternType=1, PaintType=1, TilingType=1, BBox=A([0, 0, step, step]), XStep=step, YStep=step); t.Resources = D(XObject=D(I0=im))
        p.Resources.Pattern = D(P1=q.make_indirect(t)); p.Contents = q.make_indirect(Stream(q, p.Contents.read_bytes() + body)); d = pymupdf.open("pdf", _out(q))
        try:
            return blackout.black_out(d[0], BOX), pymupdf.open("pdf", keepall.packed(d))
        except ValueError as e:
            return str(e), d
    ink = b"100 195 m 120 230 150 180 200 210 c 190 200 150 170 120 215 c 110 200 l h f "
    n, _d = go(ink); bad += [("drawing", n)] * (n != {blackout.LEFT: 1})
    n, _d = go(b"q .5 0 0 .5 60 96 cm " + ink + b"Q 10 200 m 290 200 l S 90 100 200 150 re S"); bad += [("inside", n)] * bool(n)
    n, _d = go(b".9 g 20 190 m 20 100 l 280 100 l 280 200 l 280 206 276 210 270 210 c 120 210 l 114 210 110 206 110 200 c h f"); bad += [("panel", n)] * bool(n)
    n, _d = go(b"/Pattern cs /P1 scn 20 140 260 130 re f"); bad += [("pattern", n)] * (not isinstance(n, str) or not n)
    n, d = go(b"/Pattern cs /P1 scn 98 190 70 20 re f"); bad += [("pattern inside", n)] * (n != {} or b"/Subtype /Image" in _raw(d) or b"/Subtype/Image" in _raw(d))
    with Fakes(b) as fk:
        q = _pages(); p = q.pages[0].obj; p.Contents = q.make_indirect(Stream(q, p.Contents.read_bytes() + ink))
        QMessageBox.warning = staticmethod(lambda _w, _t, s, *a, **k: (fk.seen.append(s), QMessageBox.Yes)[1])
        w = b.win(pymupdf.open("pdf", _out(q))); w._on_page_action("redact", 0, BOX); b.pump(30); bad += [("not told", fk.seen)] * (not any(s.startswith("[") and "1" in s for s in fk.seen)); w.cur.dirty = False
    return not bad, str(bad or "told")[:700]


@check("watermark: pages that share fonts with the whole file keep their text, a second mark does not change the first one, other pages stay as they were")
def _(b):
    q = _pages(2); r = q.make_indirect(q.pages[0].obj.Resources)
    for p in q.pages:
        del p.obj["/Resources"]
    q.Root.Pages.Resources = r; d = pymupdf.open("pdf", _out(q)); look = lambda i, r=None: d[i].get_pixmap(clip=r).samples; W = pagetools.Watermark; bad = []; two, words = look(1), look(0, (0, 260, 300, 300))
    pagetools.add_watermark(d, [0], W(text="AAAA", opacity=.2, color=(0, 0, 0), angle=0)); bad += ["text of the page"] * (look(0, (0, 260, 300, 300)) != words); faint = min(look(0, (0, 0, 300, 250)))
    pagetools.add_watermark(d, [0], W(text="B", size=8, opacity=1, color=(0, 0, 0), angle=90)); s = d[0].get_pixmap(clip=(0, 0, 120, 250)).samples
    bad += [f"first mark {min(s)} was {faint}"] * (min(s) < faint - 3); bad += ["other page"] * (look(1) != two)
    return not bad, str(bad or "kept")


def form(xfa=False) -> bytes:
    """ปุ่มเลือก 3 ปุ่ม 2 หน้า, ช่องติ๊กชื่อเดียวกัน 2 หน้า, รายการที่มีรหัส, กล่องรายการ, ช่องข้อความ."""
    q = _pages(2, 400, 500); mk = q.make_indirect
    ap = lambda c: mk(Stream(q, c, Type=Name.XObject, Subtype=Name.Form, BBox=A([0, 0, 20, 20])))

    def wid(pg, rect, **k):
        o = mk(D(Type=Name.Annot, Subtype=Name.Widget, Rect=A(rect), F=4, P=q.pages[pg].obj, **k)); an = q.pages[pg].obj.get("/Annots") or A(); an.append(o); q.pages[pg].obj.Annots = an; return o
    mark = lambda n, s="/Off": dict(AS=Name(s), AP=D(N=D({"/" + n: ap(b"0 g 5 5 10 10 re f"), "/Off": ap(b"")})))
    r = mk(D(FT=Name.Btn, Ff=49152, T=T("term"), V=Name("/CY"))); r.Kids = A([wid(0, [20, 460, 40, 480], Parent=r, **mark("CY", "/CY")), wid(0, [60, 460, 80, 480], Parent=r, **mark("CFS")), wid(1, [20, 460, 40, 480], Parent=r, **mark("DOOR"))])
    c = mk(D(FT=Name.Btn, T=T("copy"), V=Name.Off)); c.Kids = A([wid(0, [60, 420, 80, 440], Parent=c, **mark("Yes")), wid(1, [60, 420, 80, 440], Parent=c, **mark("Yes"))])
    da, opt = T("/Helv 10 Tf 0 g"), lambda *p: A([A([T(a), T(z)]) for a, z in p])
    port = wid(0, [20, 380, 150, 400], FT=Name.Ch, Ff=131072, T=T("port"), V=T("P01"), Opt=opt(("P01", "North port"), ("P02", "South port")), DA=da)
    lst = wid(0, [20, 300, 150, 360], FT=Name.Ch, T=T("list"), V=T("a"), I=A([0]), Opt=opt(("a", "Alpha"), ("b", "ทดสอบ")), DA=da)
    txt = wid(0, [160, 380, 300, 400], FT=Name.Tx, T=T("name"), V=T("old"), DA=da)
    af = D(Fields=A([r, c, port, lst, txt]), DA=T("/Helv 0 Tf 0 g"), DR=D(Font=D(Helv=q.pages[0].obj.Resources.Font.F1)))
    if xfa:
        af.XFA = A([T("datasets"), mk(Stream(q, b"<name>old</name>"))])
        q.Root.Perms = D(UR3=mk(D(Type=Name.Sig, Contents=T("x"))))
    q.Root.AcroForm = mk(af); return _out(q)


def _values(data: bytes) -> dict:
    with pikepdf.open(io.BytesIO(data)) as q:
        out = {str(f.T): (str(f.get("/V", "")), [str(k.get("/AS", "")) for k in f.get("/Kids", [])], [str(k.V) for k in f.get("/Kids", []) if "/V" in k]) for f in q.Root.AcroForm.Fields}
        return {**out, "xfa": "/XFA" in q.Root.AcroForm, "rights": "/Perms" in q.Root, "I": [int(i) for i in next(f for f in q.Root.AcroForm.Fields if str(f.T) == "list").get("/I", [])]}


@check("forms by the book: boxes with one name change together, lists store the code and show the name, the chosen row is marked, no old copy of the answers stays behind")
def _(b):
    bad = []; xr = lambda w, n, i=0: [x for x in w.doc[i].widgets() if x.field_name == n]

    def go(step, fn, xfa=False, **want):
        with Fakes(b) as fk:
            w = b.win(pymupdf.open("pdf", form(xfa)), size=(900, 700)); was = _values(form(xfa)); fn(w); w.viewer.finish_inline(); b.pump(10); o = fk.out(); w._write(o); data = Path(o).read_bytes(); got = _values(data)
            want = {**was, **({"xfa": False, "rights": False} if xfa else {}), **want}; bad.extend((step, k, got[k], want[k]) for k in want if got[k] != want[k])
            z = pymupdf.open("pdf", data); bad.extend((step, "screen and file differ") for i in (0, 1) if w.doc[i].get_pixmap().samples != z[i].get_pixmap().samples); w.cur.dirty = False; return z
    click = lambda x, y, i=0: lambda w: w._fill_field(i, pymupdf.Point(x, 500 - y))
    go("radio", click(70, 470), term=("/CFS", ["/Off", "/CFS", "/Off"], [])); go("radio page 2", click(30, 470, 1), term=("/DOOR", ["/Off", "/Off", "/DOOR"], []))
    go("tick", click(70, 430, 1), copy=("/Yes", ["/Yes", "/Yes"], [])); go("tick and off", lambda w: (click(70, 430, 1)(w), click(70, 430)(w)), copy=("/Off", ["/Off", "/Off"], []))

    def combo(w):
        click(50, 390)(w); b.pump(10); ed = w.viewer.inline; bad.extend([("combo shows", ed.text())] * (ed.text() != "North port")); ed.set_text("South port")
    go("combo", combo, port=("P02", [], []))
    def text(w):
        click(200, 390)(w); b.pump(10); w.viewer.inline.set_text("new")
    go("text in an XFA form", text, True, name=("new", [], []))
    z = go("list", lambda w: (w._snapshot(), FF.choose(w.doc, 0, xr(w, "list")[0].xref, "ทดสอบ")), list=("b", [], []), I=[1]); f = xr(type("w", (), {"doc": z}), "list")[0]
    bad += [("list shows", FF.info(z[0], f).value)] * (FF.info(z[0], f).value != "ทดสอบ"); s = z[0].get_pixmap(clip=(22, 142, 148, 198)).samples; bad += [("chosen row not marked",)] * (not any(140 < s[i] < 165 and s[i + 2] > 205 for i in range(0, len(s), 3)))
    from PySide6.QtWidgets import QMessageBox
    keep = QMessageBox.__dict__.get("question"); QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
    try:
        go("clear", lambda w: (click(70, 430)(w), w.clear_form()), term=("/Off", ["/Off"] * 3, []), copy=("/Off", ["/Off"] * 2, []), port=("", [], []), list=("", [], []), name=("", [], []), I=[])
    finally:
        QMessageBox.question = keep
    return not bad, str(bad or "by the book")[:900]


@check("a file with a password: deleting, pasting, adding, moving pages and undo keep the content of every page, and the password stays on the saved file")
def _(b):
    f, keep, bad = str(b.dir / "pw.pdf"), b.main.ask_password, []; more = str(b.dir / "more.pdf"); Path(more).write_bytes(_out(_pages(1, body=b"BT /F1 12 Tf 20 20 Td (MORE %d) Tj ET\n")))
    Path(f).write_bytes(_out(_pages(4), encryption=pikepdf.Encryption(owner="own", user="u", R=6))); b.main.ask_password = lambda _w, d, _n: d.authenticate("u") and "u"

    def delete(w):
        w._snapshot(); w.cur.doc = b.main.remove_pages(w.doc, [1], w.history[-1]["data"])[0]; w._changed("x")
    acts = {"delete": (delete, [1, 3, 4]), "paste": (lambda w: (w.thumbs.setCurrentRow(1), w.copy_pages(), w.paste_pages(0)), [2, 1, 2, 3, 4]), "add": (lambda w: w._merge([more]), [1, 2, 3, 4, 0]),
            "move": (lambda w: w.reorder_pages([3, 2, 1, 0]), [4, 3, 2, 1]), "delete, undo": (lambda w: (delete(w), w.undo()), [1, 2, 3, 4])}
    try:
        for name, (fn, want) in acts.items():
            with Fakes(b) as fk:
                w = b.main.MainWindow(); w.load(f); b.pump(10); fn(w); b.pump(10); o = fk.out(); w._write(o); z = pymupdf.open("pdf", Path(o).read_bytes()); lock = bool(z.needs_pass); z.authenticate("u")
                got = [_text(p) for p in z]; exp = [f"KEEP {i}" if i else "MORE 1" for i in want]; bad += [(name, lock, got)] * (got != exp or not lock)
                for st in list(w._states()):
                    st.dirty = False
                w.close()
        with Fakes(b) as fk:                       # ไฟล์ที่มีรหัสถูกรวมเข้าไฟล์อื่น
            w = b.win(pymupdf.open(more)); w._merge([f]); o = fk.out(); w._write(o); got = [_text(p) for p in pymupdf.open("pdf", Path(o).read_bytes())]; bad += [("added to another", got)] * (got != ["MORE 1"] + [f"KEEP {i}" for i in range(1, 5)]); w.cur.dirty = False
    finally:
        b.main.ask_password = keep
    return not bad, str(bad or "kept")[:900]


@check("odd files open, change and save: notes written straight into the page's list, object numbers with a generation, a crop box off the paper, usage rights that no longer hold")
def _(b):
    from .textedit import BlockEditor, BlockOptions, paragraphs_on_page
    bad, body = [], b"BT /F1 12 Tf 60 420 Td (Second line here %d) Tj ET\n"
    q = _pages(2, 400, 500, body); note = lambda t: D(Type=Name.Annot, Subtype=Name.Text, Rect=A([300, 400, 320, 420]), Contents=T(t))
    q.pages[0].obj.Annots = A([note("one"), None, D(Type=Name.Annot, Subtype=Name.Link, Rect=A([60, 60, 90, 90]), A=D(S=Name.URI, URI=T("https://example.com")))]); q.pages[1].obj.Annots = A([q.make_indirect(note("two"))]); plain = _out(q, object_stream_mode=pikepdf.ObjectStreamMode.disable)
    gen = re.sub(rb"\b(\d+) 0 R\b", rb"\1 1 R", re.sub(rb"(?m)^(\d+) 0 obj", rb"\1 1 obj", plain)).replace(b" 00000 n", b" 00001 n"); q.pages[0].obj.CropBox = A([1000, 1000, 1200, 1200])
    for name, data in (("inside the list", plain), ("generation 1", gen), ("crop off the paper", _out(q))):
        f = str(b.dir / "odd.pdf"); Path(f).write_bytes(data); d = open_pdf(f).doc; pa = paragraphs_on_page(d[0])[0]; r = BlockEditor(d, pa).commit(pa.text + " ZZ", BlockOptions(push=False))
        try:
            z = pymupdf.open("pdf", keepall.packed(d))
        except Exception as e:
            bad.append((name, "not saved", str(e))); continue
        got = _text(z[0]), [a.info["content"] for p in z for a in p.annots()], [k.get("uri") for k in z[0].get_links()], tuple(z[0].rect)
        bad += [(name, r.message, got)] * (got != ("Second line here 1 ZZ", ["one", "two"], ["https://example.com"], (0, 0, 400, 500)))
    return not bad, str(bad or "fine")[:900]


@check("export as pictures asks before replacing pictures with the same names, and says so when nothing was written")
def _(b):
    from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox
    out = b.dir / "pics"; out.mkdir(exist_ok=True); fakes = [(QFileDialog, "getExistingDirectory", lambda *a, **k: str(out)), (QInputDialog, "getInt", lambda *a, **k: (72, True)), (QMessageBox, "question", lambda *a, **k: (asked.append(a[2]), say[0])[1])]
    asked, say, keep = [], [QMessageBox.No], [(c, n, c.__dict__.get(n, getattr(c, n))) for c, n, _f in fakes]
    for c, n, f in fakes:
        setattr(c, n, staticmethod(f))
    try:
        w = b.win(pymupdf.open("pdf", _out(_pages(2)))); w.export_images(); files = sorted(out.iterdir()); first = not asked and len(files) == 2 and files[0].read_bytes()[:4] == b"\x89PNG"; files[0].write_bytes(b"mine")
        w.export_images(); no = len(asked) == 1 and files[0].read_bytes() == b"mine" and w.state_label.text().startswith("["); say[0] = QMessageBox.Yes; w.export_images(); yes = files[0].read_bytes()[:4] == b"\x89PNG"
    finally:
        for c, n, f in keep:
            setattr(c, n, f)
    return first and no and yes, f"first {first} no {no} yes {yes} {asked[:1]}"
