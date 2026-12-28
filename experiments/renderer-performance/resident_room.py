"""Run from the repository root after building rt_projected_vk and rt_nri_vk_gbuffer_probe."""
import argparse
import json
from pathlib import Path
from statistics import median
from room_shutter import native

work = Path('out/compactroom')
reference = json.loads(Path('docs/measurements/compact-room.json').read_text())['vk']
orders = {'resident': ('full','compact','strip','strip','compact','full'),
          'prune': ('compact','prune','prune','compact'),
          'paired': ('prune',)}
shaders = {'strip':'roomstrip','prune':'roomprune'}


def run(phase):
    work.mkdir(parents=True, exist_ok=True)
    with (work/(phase+'.jsonl')).open('w') as log:
        for room in ('bathroom','kitchen'):
            for mode in ('quality32','roomhq'):
                for variant in orders[phase]:
                    row,_ = native(room,'vulkan',mode,repeats=12,ray_only=variant!='full',
                                   batches=21 if phase=='paired' else 11,
                                   paired=phase=='paired',variant=shaders.get(variant,'roomhq'))
                    row['variant']=variant
                    print(json.dumps(row),file=log,flush=True)
                    check(row)
                    t = row['batch_ms']
                    print(room,mode,variant,round(t[0],2),round(median(t[2:]),2),flush=True)


def check(row):
    ref = next(x for x in reference if x['room']==row['room'] and x['mode']==row['mode']
               and x['ray_only']==row['ray_only'])
    if row['sha256']!=ref['sha256'] or row['gbuffer_bytes']!=ref['gbuffer_bytes']:
        raise ValueError('native HDR or attachment allocation mismatch')
    expected=21 if 'reference_ms' in row else 11
    if len(row['batch_ms'])!=expected or not all(t>0 for t in row['batch_ms']):
        raise ValueError('missing timestamps')


def report():
    result={}
    for phase,order in orders.items():
        rows=[json.loads(s) for s in (work/(phase+'.jsonl')).read_text().splitlines()]
        for row in rows:
            check(row)
            row.pop('strip',None)
        result[phase]=rows
        for room in ('bathroom','kitchen'):
            for mode in ('quality32','roomhq'):
                runs=[r for r in rows if r['room']==room and r['mode']==mode]
                if tuple(r['variant'] for r in runs)!=order:
                    raise ValueError('incomplete timing sequence')
                if phase=='paired':
                    # First two pairs warm both pipelines. Final output batch is unpaired.
                    a=runs[0]['reference_ms'][2:]
                    b=runs[0]['batch_ms'][2:-1]
                    if len(a)!=18 or min(a)<=0:
                        raise ValueError('invalid reference timings')
                    gains=[100*(1-y/x) for x,y in zip(a,b)]
                    print(room,mode,'paired',round(median(a),3),round(median(b),3),
                          round(median(gains),2),sum(g>0 for g in gains))
                    continue
                for name in dict.fromkeys(order):
                    ts=[r['batch_ms'] for r in runs if r['variant']==name]
                    warm=sorted(t for batch in ts for t in batch[2:])
                    print(room,mode,name,*(round(t,3) for t in
                          (median(b[0] for b in ts),median(warm),warm[16],max(warm))))
    Path('docs/measurements/resident-room.json').write_text(json.dumps(result,indent=2)+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase',choices=[*orders,'report'])
    phase=parser.parse_args().phase
    if phase=='report':
        report()
    else:
        run(phase)
