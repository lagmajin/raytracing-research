"""Compare pilot sample-splitting with biased reuse under a fixed CPU budget."""
import argparse
import json
from pathlib import Path
import random
import sys
import tempfile
import time

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tile_budget_render import ROOT, allocation, render


def metrics(image, reference, tile):
    sq = (image-reference)**2
    h, w = image.shape[:2]
    tiles = sq.mean(axis=2).reshape(h//tile, tile, w//tile, tile).mean(axis=(1,3))
    return {'mse': float(sq.mean()), 'worst_tile_mse': float(tiles.max()),
            'mean_signed_error': float((image-reference).mean())}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--exe',type=Path,default=ROOT/'build/rt_render.exe')
    p.add_argument('--scene',type=Path,default=ROOT/'scenes/cornell.rt')
    p.add_argument('--trials',type=int,default=16)
    p.add_argument('--reference-spp',type=int,default=256)
    p.add_argument('--mean-spp',type=int,default=8)
    p.add_argument('--tile',type=int,default=8)
    p.add_argument('--depth',type=int,default=4)
    p.add_argument('--output',type=Path)
    a=p.parse_args()
    if a.trials<1 or a.reference_spp<1 or not 1<=a.mean_spp<=251 or a.tile<1: p.error('invalid arguments')
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp)
        refs=[]
        for seed in (83533,91283):
            img,_=render(a.exe,a.scene,d/'reference.pfm',a.reference_spp,seed,a.depth)
            refs.append(img)
        ref=(refs[0]+refs[1])*.5
        ref_difference=float(np.mean((refs[0]-refs[1])**2))
        rows=[]
        for trial in range(a.trials):
            samples=[]; pilot_ms=0.
            for k in range(4):
                img,elapsed=render(a.exe,a.scene,d/'pilot.pfm',1,100000+trial*10+k,a.depth)
                samples.append(img); pilot_ms+=elapsed*1000
            pilots=np.stack(samples)
            budget2=allocation(pilots[:2],a.mean_spp,a.tile)
            budget4=allocation(pilots,a.mean_spp,a.tile)
            assert budget2.sum()==budget4.sum()==budget2.size*a.mean_spp
            np.ascontiguousarray(budget2).tofile(d/'budget2.raw')
            np.ascontiguousarray(budget4).tofile(d/'budget4.raw')
            results={}
            order=['uniform','split2','four']
            random.Random(501+trial).shuffle(order)
            for mode in order:
                if mode=='uniform':
                    results[mode]=render(a.exe,a.scene,d/'uniform.pfm',a.mean_spp+4,300000+trial,a.depth)
                else:
                    results[mode]=render(a.exe,a.scene,d/(mode+'.pfm'),a.mean_spp,200000+trial,a.depth,
                                         d/('budget2.raw' if mode=='split2' else 'budget4.raw'))
            n2=budget2[:,:,None].astype(np.float64)
            n4=budget4[:,:,None].astype(np.float64)
            split=(results['split2'][0]*n2+pilots[2]+pilots[3])/(n2+2)
            reuse=(results['four'][0]*n4+pilots.sum(axis=0))/(n4+4)
            modes={'uniform':results['uniform'][0], 'independent4':results['four'][0],
                   'split2':split, 'reuse4':reuse}
            rows.append({'trial':trial, 'order':order, 'pilot_ms':pilot_ms,
                'render_ms':{m:v[1]*1000 for m,v in results.items()},
                'split2_budget_range':[int(budget2.min()),int(budget2.max())],
                'four_budget_range':[int(budget4.min()),int(budget4.max())],
                'results':{mode:metrics(image,ref,a.tile) for mode,image in modes.items()}})
        summary={mode:{metric:float(np.mean([r['results'][mode][metric] for r in rows]))
                    for metric in ('mse','worst_tile_mse','mean_signed_error')}
                 for mode in modes}
        # Paired bootstrap across trial IDs, conditional on this fixed reference.
        # It does not quantify noise or model error in the reference itself.
        rng=np.random.default_rng(5902)
        bootstrap=rng.integers(0,len(rows),size=(10000,len(rows)))
        uniform=np.asarray([r['results']['uniform']['mse'] for r in rows])
        for mode in modes:
            values=np.asarray([r['results'][mode]['mse'] for r in rows])
            if np.any(uniform[bootstrap].mean(axis=1)<=0):
                summary[mode]['paired_ratio_95pct']=None
            else:
                ratio=values[bootstrap].mean(axis=1)/uniform[bootstrap].mean(axis=1)
                summary[mode]['paired_ratio_95pct']=[float(x) for x in np.quantile(ratio,[.025,.975])]
            worst=np.asarray([r['results'][mode]['worst_tile_mse'] for r in rows])
            base_worst=np.asarray([r['results']['uniform']['worst_tile_mse'] for r in rows])
            if np.any(base_worst[bootstrap].mean(axis=1)<=0):
                summary[mode]['worst_tile_ratio_95pct']=None
            else:
                ratio=worst[bootstrap].mean(axis=1)/base_worst[bootstrap].mean(axis=1)
                summary[mode]['worst_tile_ratio_95pct']=[float(x) for x in np.quantile(ratio,[.025,.975])]
        report={'scene':str(a.scene),'reference_spp_per_image':a.reference_spp,
                'reference_seeds':[83533,91283],'reference_pair_mse':ref_difference,
                'reference_mean_mse_estimate':ref_difference/4,
                'pilot_spp':4,'final_average_spp':a.mean_spp,'total_spp':a.mean_spp+4,
                'tile':a.tile,'depth':a.depth,'trials':rows,'summary':summary}
        text=json.dumps(report,indent=2)
        if a.output:
            a.output.parent.mkdir(parents=True,exist_ok=True)
            a.output.write_text(text+'\n',encoding='utf-8')
        print(text)


if __name__=='__main__': main()
