from pathlib import Path
import json,sys
import numpy as np
from PIL import Image,ImageDraw
from mis_live130 import names,read_pfm
cold,hot,load=map(Path,sys.argv[1:4])
evidence=[]
for api in ('dxr','vulkan'):
    first,repeat,stress=[json.loads((p/f'{api}.json').read_text()) for p in (cold,hot,load)]
    assert not first['hit'] and repeat['hit']
    print(api,first['ready'],repeat['ready'],repeat['prepare'],first['mode'],first['final'],repeat['final'])
    for k in first['validation']:
        a=np.array(first['validation'][k]+repeat['validation'][k])
        print(names[int(k)],np.percentile(a,[50,95,99]),a.mean(),first['quality'][int(k)]['mse'])
    print('load',stress['load_frames'],[(j,r['selected'],round(r['decision_ms'],4)) for j,r in enumerate(stress['history']) if 'selected' in r])
    for j in [0,28]:
        print(j,np.median([r['ms'] for r in stress['history'][j:j+4]]))
    evidence.append(dict(cold=first,warm=repeat,load=stress))
    sheet=Image.new('RGB',(1440,297))
    draw=ImageDraw.Draw(sheet)
    for j,(name,label) in enumerate([('base','Baseline'),('auto','Resident / '+names[repeat['final']]),('ref','48-pass reference')]):
        f=Path('out/grad130-full')/f'{api}-0.pfm' if name=='ref' else hot/f'{api}-{name}.pfm'
        a=np.maximum(read_pfm(f),0)
        x=a/(1+a)
        x=np.where(x<.0031308,12.92*x,1.055*x**(1/2.4)-.055)
        img=Image.fromarray(np.rint(255*x).astype(np.uint8))
        assert img.size==(1920,1080)
        img.save(hot/f'{api}-{name}.png')
        draw.text((480*j+8,6),f'{api.upper()}    {label}',fill='white')
        sheet.paste(img.resize((480,270),Image.Resampling.LANCZOS),(j*480,27))
    sheet.save(hot/f'{api}-preview.png')
(hot/'report.json').write_text(json.dumps(evidence,indent=1)+'\n')
