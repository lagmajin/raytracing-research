"""Generate identical-display-transform Kitchen comparisons and verify repeatability."""
import json
import sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw
sys.path.insert(0,'tools')
from pfm import read_pfm

root=Path(sys.argv[1])
rows=[json.loads(line) for line in (root/'data.jsonl').read_text().splitlines()]

def display(a):
    rgb=np.maximum(a,0)
    rgb=rgb/(1+rgb)
    rgb=np.where(rgb<0.0031308,12.92*rgb,1.055*rgb**(1/2.4)-0.055)
    return Image.fromarray(np.rint(255*rgb).astype(np.uint8))

for api in ('dxr','vulkan'):
    raw={}
    rowset=[r for r in rows if r['api']==api]
    if not rowset:
        continue
    for name in ['base','cache','bound','mis','both']:
        records=[r for r in rowset if r['mode']==name]
        if not records:
            continue
        assert len({r['sha256'] for r in records})==1
        r=records[0]
        a=read_pfm(root/f"{api}-{r['run']}-{name}.pfm")
        raw[name]=a
        diff=abs(a-raw['base'])
        times=np.concatenate([x['ms'] for x in records])
        print(api,name,len(times),np.round(np.percentile(times,[50,95,99]),4),
              [round(float(np.median(x['ms'])),4) for x in records],r['mse'],
              np.any(diff!=0,axis=2).sum(),diff.max())
        display(a).save(root/f'{api}-{name}.png')
    if 'both' in raw:
        ref=read_pfm(Path('out/grad130-full')/f'{api}-0.pfm')
        display(ref).save(root/f'{api}-ref.png')
        sheet=Image.new('RGB',(1440,297))
        draw=ImageDraw.Draw(sheet)
        for j,(name,a) in enumerate([('Baseline',raw['base']),('Bound + fitted MIS',raw['both']),('48-pass reference',ref)]):
            draw.text((480*j+8,6),f'{api.upper()}   {name}',fill='white')
            sheet.paste(display(a).resize((480,270),Image.Resampling.LANCZOS),(j*480,27))
        sheet.save(root/f'{api}-preview.png')
        assert np.array_equal(raw['cache'],raw['bound']), 'distance filter changed visibility'
