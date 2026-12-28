import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"tools"))
from convergence_video import display_image
from PIL import Image, ImageDraw
import numpy as np

for room in ["bathroom","kitchen"]:
    d=Path("out/interiors")/room
    sheet=Image.new("RGB",(1920,600),"#171b20")
    draw=ImageDraw.Draw(sheet)
    for row,a in enumerate(["dxr","vulkan"]):
        data=json.loads((d/(a+"-temporal.json")).read_text())
        print(room,a,sum(s[1]>1000/60 for s in data["samples"]))
        for i,label in enumerate(["ref64","raw1","moving","paused","relax-moving","input-moving","relax-paused"]):
            path=d/(a+"-"+label+".pfm")
            im=display_image(path,1920,1080)
            im.save(path.with_suffix(".png"),compress_level=2)
            if not i:
                ref=np.asarray(im,dtype=np.float32)
                continue
            print(label,round(float(np.mean((np.asarray(im,dtype=np.float32)-ref)**2)**.5),3))
            if i<=4:
                x,y=(i-1)*480,row*300
                sheet.paste(im.resize((480,270),Image.Resampling.LANCZOS),(x,y+30))
                draw.text((x+10,y+6),a.upper()+"   "+["1 spp","Moving / history","Paused +32","RELAX / offline moving"][i-1],fill="white",font_size=16)
    sheet.save(d/"live-comparison.png")
