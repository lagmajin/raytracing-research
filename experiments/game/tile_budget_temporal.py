"""Compare stale and fresh pilot images after a known scene change."""
import argparse
import json
from pathlib import Path
import random
import sys
import tempfile
import time

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parent))
from tile_budget_render import ROOT, allocation, render
from tile_budget_split import metrics


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--exe',type=Path,default=ROOT/'build/rt_render.exe')
    p.add_argument('--previous',type=Path,default=ROOT/'scenes/cornell.rt')
    p.add_argument('--current',type=Path,default=ROOT/'scenes/rough.rt')
    p.add_argument('--trials',type=int,default=32)
    p.add_argument('--reference-spp',type=int,default=256)
    p.add_argument('--mean-spp',type=int,default=8)
    p.add_argument('--tile',type=int,default=8)
    p.add_argument('--depth',type=int,default=4)
    p.add_argument('--output',type=Path)
    a=p.parse_args()
    if a.trials<1 or a.reference_spp<1 or not 1<=a.mean_spp<=251 or a.tile<1: p.error('invalid arguments')
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp)
        refs=[render(a.exe,a.current,d/'ref.pfm',a.reference_spp,s,a.depth)[0] for s in (83533,91283)]
        ref=(refs[0]+refs[1])*.5
        rows=[]
        for t in range(a.trials):
            groups={}; costs={}
            # Selection pilots from previous/current scenes plus two fresh
            # estimation-only pilots, with distinct seeds for every group.
            for group,scene,seed_base in [('stale',a.previous,100000),('fresh',a.current,200000),('estimate',a.current,300000)]:
                pairs=[render(a.exe,scene,d/'pilot.pfm',1,seed_base+t*10+k,a.depth) for k in range(2)]
                groups[group]=np.stack([x[0] for x in pairs])
                costs[group]=sum(x[1] for x in pairs)*1000
            if groups['stale'].shape!=groups['fresh'].shape: raise ValueError('scene dimensions differ')
            b={}; selection_ms={}
            for mode in ('stale','fresh'):
                start=time.perf_counter()
                b[mode]=allocation(groups[mode],a.mean_spp,a.tile)
                assert b[mode].sum()==b[mode].size*a.mean_spp
                b[mode].tofile(d/(mode+'.raw'))
                selection_ms[mode]=(time.perf_counter()-start)*1000
            order=['uniform','stale','fresh']; random.Random(777+t).shuffle(order)
            result={}
            for mode in order:
                result[mode]=render(a.exe,a.current,d/(mode+'.pfm'),a.mean_spp+4 if mode=='uniform' else a.mean_spp,
                    500000+t,a.depth,None if mode=='uniform' else d/(mode+'.raw'))
            images={'uniform':result['uniform'][0]}
            for mode in ('stale','fresh'):
                n=b[mode][:,:,None].astype(float)
                images[mode]=(n*result[mode][0]+groups['estimate'].sum(axis=0))/(n+2)
            rows.append({'trial':t,'order':order,'metrics':{m:metrics(im,ref,a.tile) for m,im in images.items()},
                'process_ms':{m:(result[m][1]*1000 if m=='uniform' else result[m][1]*1000+costs[m]+costs['estimate']+selection_ms[m]) for m in images},
                'budget_range':{m:[int(b[m].min()),int(b[m].max())] for m in b}})
        rng=np.random.default_rng(5970); ix=rng.integers(0,len(rows),(10000,len(rows)))
        un=np.array([r['metrics']['uniform']['mse'] for r in rows])
        summary={}
        for mode in ('uniform','fresh','stale'):
            arr=np.array([r['metrics'][mode]['mse'] for r in rows]); ratios=arr[ix].mean(1)/un[ix].mean(1)
            summary[mode]={'mse':float(arr.mean()),'mse_ratio_to_uniform':float(arr.mean()/un.mean()),
                'paired_ratio_95pct':[float(x) for x in np.quantile(ratios,[.025,.975])],
                'worst_tile_mse':float(np.mean([r['metrics'][mode]['worst_tile_mse'] for r in rows])),
                'total_process_ms_median':float(np.median([r['process_ms'][mode] for r in rows]))}
        fresh=np.array([r['metrics']['fresh']['mse'] for r in rows])
        stale=np.array([r['metrics']['stale']['mse'] for r in rows])
        direct_rng=np.random.default_rng(5971)
        direct_ix=direct_rng.integers(0,len(rows),(10000,len(rows)))
        direct_ratio=stale[direct_ix].mean(1)/fresh[direct_ix].mean(1)
        summary['stale_vs_fresh']={'mse_ratio':float(stale.mean()/fresh.mean()),
            'paired_ratio_95pct':[float(x) for x in np.quantile(direct_ratio,[.025,.975])]}
        out={'previous':str(a.previous),'current':str(a.current),'reference_spp_per_image':a.reference_spp,
             'reference_pair_mse':float(np.mean((refs[0]-refs[1])**2)),
             'average_final_spp':a.mean_spp,'pilot_spp':4,'tile':a.tile,'depth':a.depth,'summary':summary,'trials':rows}
        text=json.dumps(out,indent=2)
        if a.output: a.output.parent.mkdir(parents=True,exist_ok=True); a.output.write_text(text+'\n',encoding='utf-8')
        print(text)


if __name__=='__main__': main()
