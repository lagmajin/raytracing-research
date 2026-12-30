"""Build local comparisons and anonymized GPU evidence after --verify."""
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image,ImageDraw
from mis130_render import read_pfm

cold,warm=map(Path,sys.argv[1:3])
rows=[json.loads(line) for line in (warm/'validation.jsonl').read_text().splitlines()]
evidence=[]
for api in ('dxr','vulkan'):
    train=json.loads((cold/f'{api}-selection.json').read_text())
    cached=json.loads((warm/f'{api}-selection.json').read_text())
    assert not train['hit'] and cached['hit'] and train['mode']==cached['mode']
    selected=cached['mode']
    runs=[r for r in rows if r['api']==api]
    assert [r['mode'] for r in runs]==[selected,'base','base',selected]
    sheet=Image.new('RGB',(1440,297))
    draw=ImageDraw.Draw(sheet)
    print(api,selected,train['selection_s'],cached['selection_s'])
    for col,(label,idx) in enumerate([('Baseline',1),('Automatic / '+selected,0),('48-pass reference',None)]):
        if idx is None:
            image=Path('out/grad130-full')/f'{api}-0.pfm'
            suffix='ref'
        else:
            info=runs[idx]
            suffix='base' if idx else 'auto'
            image=warm/f"{api}-check{idx}-{info['mode']}.pfm"
            t=np.array([info['ms'],runs[3-idx]['ms']])
            assert t.shape==(2,48)
            print(label,'median, p95, p99',np.percentile(t,[50,95,99]),
                  'MSE',info['mse'],'startup',info['ready_s'],
                  'block scores',info['score'],runs[3-idx]['score'],
                  'std raw, blocks',t.std(),t.reshape(-1,8).mean(axis=1).std())
        rgb=np.maximum(read_pfm(image),0)
        rgb=rgb/(1+rgb)
        rgb=np.where(rgb<.0031308,12.92*rgb,1.055*rgb**(1/2.4)-.055)
        img=Image.fromarray(np.rint(rgb*255).astype(np.uint8))
        assert img.size==(1920,1080)
        img.save(warm/f'{api}-{suffix}.png')
        draw.text((480*col+8,6),f'{api.upper()}    {label}',fill='white')
        sheet.paste(img.resize((480,270),Image.Resampling.LANCZOS),(480*col,27))
    sheet.save(warm/f'{api}-preview.png')
    evidence.append(dict(cold=train,warm=cached,runs=runs))
(warm/'report.json').write_text(json.dumps(evidence,indent=2)+'\n')
