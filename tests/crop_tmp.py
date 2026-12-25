import base64,glob,os,tempfile,zlib,pymupdf
for f in sorted(glob.glob(os.path.join(tempfile.gettempdir(),"pdftprint*","*.png"))):
    p=pymupdf.Pixmap(f); n=int(f.split(".")[-2]); print("PNG",f,p.width,p.height,p.n)
    if n in (1,2,6):
        y0,y1={1:(600,1400),2:(600,1100),6:(400,1300)}[n]; c=pymupdf.Pixmap(pymupdf.csGRAY,p) if p.n>1 else p
        s=c.samples; bits=bytearray()
        for y in range(y0,y1):
            r=s[y*c.stride+300:y*c.stride+300+1600].translate(bytes([49]*128+[48]*128)); bits+=int(r,2).to_bytes(200,"big")
        t=base64.b64encode(zlib.compress(bytes(bits),9)).decode(); print("CROP",n,os.path.basename(os.path.dirname(f)),1600,y1-y0,len(t))
        for k in range(0,len(t),3000): print("B64",t[k:k+3000])
