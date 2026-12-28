"""Display RGB RMSE over the full frame and a fixed Bathroom mirror crop."""
from pathlib import Path
import sys
import numpy as np
from PIL import Image,ImageDraw
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"tools"))
from convergence_video import display_image
from pfm import read_pfm

for room in ["bathroom","kitchen"]:
    d=Path("out/interiors")/room
    sheet=Image.new("RGB",(1920,600),"#15191d")
    draw=ImageDraw.Draw(sheet)
    for row,api in enumerate(["dxr","vulkan"]):
        for col,label in enumerate(["ref64","history-moving","flat-moving","virtual-moving","virtual"]):
            p=d/(api+"-"+label+".pfm")
            rgb=read_pfm(p,dtype=np.float32)
            assert rgb.shape==(1080,1920,3) and np.isfinite(rgb).all()
            im=display_image(p,1920,1080)
            im.save(p.with_suffix(".png"),compress_level=2)
            values=np.asarray(im,np.float32)
            if col==0:
                ref=values
                continue
            e=(values-ref)**2
            print(room,api,label,round(float(np.sqrt(e.mean())),3),
                  round(float(np.sqrt(e[50:490,1170:1880].mean())),3) if room=="bathroom" else "")
            x,y=(col-1)*480,row*300
            sheet.paste(im.resize((480,270),Image.Resampling.LANCZOS),(x,y+30))
            draw.text((x+10,y+6),api.upper()+"  "+["History","RELAX / primary","RELAX / virtual mirror","RELAX / paused +32"][col-1],fill="white",font_size=16)
    sheet.save(d/"rotation.png")
