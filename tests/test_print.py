import sys, time; sys.path.insert(0,'/home/user/pdfthai')
import pymupdf
from PySide6.QtWidgets import QApplication, QDialog
from PySide6.QtPrintSupport import QPrinter
S='/tmp/claude-0/s/608342238007/scratchpad/pr/'
F='/home/user/pdfthai/fonts/Sarabun-Regular.ttf'
d=pymupdf.open()
for i,(w,h) in enumerate([(595,842),(842,595),(612,792)]):
    p=d.new_page(width=w,height=h); p.insert_font(fontname='th',fontfile=F)
    p.insert_text((50,80),f"หน้า {i+1} ใบเสนอราคา ทั้งสิ้น 15,000 บาท  ({w}x{h})",fontname='th',fontsize=18)
    p.draw_rect(pymupdf.Rect(20,20,w-20,h-20),color=(0,0,1),width=2)
    if i==0:
        a=p.add_highlight_annot(p.search_for("ใบเสนอราคา")); a.update()
d.save(S+'doc.pdf')
import app
qa=QApplication(sys.argv); qa.setStyle("Fusion")
w=app.MainWindow(); w.show(); w.load(S+'doc.pdf'); qa.processEvents()
from core.printdialog import PrintDialog
from core.printjob import paint_pages, parse_range
print("ranges:", parse_range("1-2,3",3), parse_range("2-",3))
for bad in ("0-2","5","a"):
    try: parse_range(bad,3); print("no error?!",bad)
    except ValueError as e: print("err ok:", e)
dlg=PrintDialog(w,w.doc,0,[]); print("printers:", [p.printerName() for p in dlg.printers])
dlg.rb_custom.setChecked(True); dlg.ed_range.setText("1-2"); dlg._refresh(); dlg.preview_index=1; dlg._refresh()
dlg.show(); dlg.resize(900,640); qa.processEvents(); dlg._refresh(); qa.processEvents()
dlg.grab().save(S+'dialog.png')
dlg.rb_all.setChecked(True); dlg._accept()
opts=dlg.opts; print("pages", opts.pages, "printer", dlg.printer.printerName())
# 1) ผ่าน CUPS จริง
n=paint_pages(w.doc, dlg.printer, opts, lambda a,b: True); print("sent to CUPS:", n)
# 2) ไฟล์ PDF เพื่อตรวจผล
pr=QPrinter(QPrinter.HighResolution); pr.setOutputFormat(QPrinter.PdfFormat); pr.setOutputFileName(S+'printed.pdf')
from PySide6.QtGui import QPageSize; pr.setPageSize(QPageSize(QPageSize.A4))
n=paint_pages(w.doc, pr, opts, lambda a,b: True); print("to file:", n)
o=pymupdf.open(S+'printed.pdf'); print("printed pages:", o.page_count, [tuple(round(x) for x in pg.rect[2:]) for pg in o])
for i,pg in enumerate(o): pg.get_pixmap(dpi=40).save(S+f'out{i+1}.png')
w.dirty=False
