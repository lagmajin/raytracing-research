"""Pool full-HD motion measurements and export a side-by-side preview."""
from pathlib import Path
import sys
import json
import numpy as np
from PIL import Image, ImageDraw

cold,hot,serial=map(Path,sys.argv[1:])
evidence={}
for api in ['dxr','vulkan']:
    first,reuse,control=[json.loads((folder/(api+'.json')).read_text()) for folder in (cold,hot,serial)]
    assert not first['hit'] and reuse['hit'] and not control['hit']
    single='coeff' not in first
    if not single:
        assert first['coeff']==control['coeff']
    print(api,'serial/cold/reuse',control['ready'],first['ready'],reuse['ready'])
    for automatic in (False,True):
        samples=[]
        for d in [first,reuse]:
            assert all(x['max_abs']==0 for x in d['motion']['checks'])
            for trial in d['motion']['trials']:
                if trial['auto']==automatic:
                    samples.append([x[1] for x in trial['trace']])
        a=np.array(samples)
        assert a.shape==(4,256)
        print('auto',automatic,'p50/95/99',np.percentile(a,[50,95,99]),'mean',a.mean(),'medians',np.median(a,axis=1))
    evidence[api]=dict(cold=first,warm=reuse,serial=control,
                       timeline=None if single else json.loads((cold/(api+'-timeline.json')).read_text()))
    sheet=Image.new('RGB',(1440,297))
    draw=ImageDraw.Draw(sheet)
    for i,(key,label) in enumerate([('start','Start'),('base','End / baseline'),('auto','End / auto')]):
        with Image.open(hot/f'{api}-{key}.png') as image:
            assert image.size==(1920,1080)
            draw.text((i*480+8,6),api.upper()+'    '+label,fill='white')
            sheet.paste(image.resize((480,270),Image.Resampling.LANCZOS),(480*i,27))
    sheet.save(hot/f'{api}-preview.png')
(hot/'report.json').write_text(json.dumps(evidence)+'\n')
