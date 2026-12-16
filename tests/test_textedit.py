import sys; sys.path.insert(0,'/home/user/pdfthai')
import pymupdf
from core.textedit import find_line, replace_line
from core.thaitext import FLAGS_TEXT, search_page
F='/home/user/pdfthai/fonts/Sarabun-Regular.ttf'
def mk():
    d=pymupdf.open(); p=d.new_page(); p.insert_font(fontname='sb',fontfile=F)
    p.insert_text((60,80),"QUOTATION No. 2569/001",fontname='helv',fontsize=16)
    p.insert_htmlbox(pymupdf.Rect(60,92,540,115),"ลูกค้า: บริษัท ตัวอย่าง จำกัด ที่อยู่ ผู้ติดต่อ",
        css="@font-face{font-family:x;src:url(Sarabun-Regular.ttf);} *{font-family:x;font-size:14px;}",archive=pymupdf.Archive('/home/user/pdfthai/fonts'))
    p.insert_htmlbox(pymupdf.Rect(60,112,300,135),"ราคาค่าขนส่ง 888 บาท",
        css="@font-face{font-family:x;src:url(Sarabun-Regular.ttf);} *{font-family:x;font-size:14px;}",archive=pymupdf.Archive('/home/user/pdfthai/fonts'))
    p.insert_text((400,128),"Remark",fontname='helv',fontsize=12)
    p.draw_line((60,136),(540,136))
    d.subset_fonts(); return pymupdf.open("pdf",d.tobytes(garbage=4))
cases=[("Thai, ใช้ตัวอักษรเดิม (reuse)",(100,103),"ลูกค้า: บริษัท ตัวอย่าง จำกัด"),
       ("Thai, มีตัวใหม่ (fallback)",(100,103),"ลูกค้า: บริษัท เรือใบ ขนส่ง จำกัด (มหาชน) ทั้งสิ้น"),
       ("ยาวเกิน -> ย่อ",(100,124),"ราคาค่าขนส่งรวมภาษีมูลค่าเพิ่มแล้วทั้งสิ้น 1,234,567 บาท"),
       ("English base14",(100,78),"QUOTATION No. 2569/002 REV.3")]
d=mk(); d[0].get_pixmap(dpi=110,clip=pymupdf.Rect(50,60,560,142)).save('b.png')
for name,pt,new in cases:
    ln=find_line(d[0],pymupdf.Point(pt)); o=ln.origin
    r=replace_line(d,ln,new)
    d=pymupdf.open("pdf",d.tobytes(garbage=4,deflate=True))   # จำลองบันทึก+เปิดใหม่
    got=find_line(d[0],pymupdf.Point(pt))
    print(f"[{name}] ok={r.ok} font={r.font_label} scale={r.scale:.2f} {r.message}")
    print(f"   baseline {o.y:.1f}->{got.origin.y:.1f}  text-match={got.text==new}  {got.text!r}")
txt=d[0].get_text(flags=FLAGS_TEXT); print("Remark intact:", "Remark" in txt, "| line kept:", len(d[0].get_drawings()))
print("search ทั้งสิ้น:", bool(search_page(d[0],"ทั้งสิ้น")), "| search จำกัด:", bool(search_page(d[0],"จำกัด")))
d[0].get_pixmap(dpi=110,clip=pymupdf.Rect(50,60,560,142)).save('a.png')
