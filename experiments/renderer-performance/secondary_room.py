"""Compare roomprune with packed full-ray layouts. Run 'vertices', then 'dense'."""
import argparse
import json
from pathlib import Path
from statistics import median
from room_shutter import native
from resident_room import check, work

def run(dense):
    work.mkdir(parents=True,exist_ok=True)
    rows=[]
    key='secondary-dense' if dense else 'secondary'
    base,optimized=('roomdense','roomlocal') if dense else ('roompacked','roomfast')
    with (work/(key+'.jsonl')).open('w') as log:
        for room in ('bathroom','kitchen'):
            for mode in ('roomhq','quality32'):
                for variant in ('roomprune',base,optimized,'roomprune'):
                    paired=variant==optimized
                    r,_=native(room,'vulkan',mode,repeats=12,ray_only=True,
                               variant=variant,batches=21 if paired else 11,paired=paired)
                    r['variant']=variant
                    print(json.dumps(r),file=log,flush=True)
                    check(r)
                    rows.append(r)
                    print(room,mode,variant,r['vertex_bytes'],round(median(r['batch_ms'][2:]),3),flush=True)
    Path('docs/measurements',key+'.json').write_text(json.dumps(rows,indent=2)+'\n')


def report():
    for name in ('secondary','secondary-dense'):
        rows=json.loads(Path('docs/measurements',name+'.json').read_text())
        if len(rows)!=16:
            raise ValueError('incomplete comparison')
        for i in range(0,len(rows),4):
            old,packed,test,last=rows[i:i+4]
            for row in rows[i:i+4]:
                check(row)
                if row['sha256']!=old['sha256']:
                    raise ValueError('images differ')
            if old['vertex_bytes']!=5*test['vertex_bytes']:
                raise ValueError('unexpected stride')
            if name=='secondary-dense' and old['triangle_bytes']!=2*test['triangle_bytes']:
                raise ValueError('unexpected triangle data')
            a=test['reference_ms'][2:]
            b=test['batch_ms'][2:-1]
            if len(a)!=18 or min(a)<=0:
                raise ValueError('missing reference')
            gain=[100*(1-y/x) for x,y in zip(a,b)]
            print(old['room'],old['mode'],test['variant'],
                  *(round(median(r['batch_ms'][2:]),3) for r in (old,packed,last)),
                  round(median(a),3),round(median(b),3),round(median(gain),2),sum(g>0 for g in gain))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase',choices=['vertices','dense','report'])
    phase=parser.parse_args().phase
    if phase=='report':
        report()
    else:
        run(phase=='dense')
