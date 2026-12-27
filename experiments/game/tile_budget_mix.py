"""Compare uniform/pilot tile-budget mixtures at a fixed CPU sample budget."""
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


def mixed_budget(pilot_budget,mean_spp,mix,tile):
    grid=pilot_budget[::tile,::tile].astype(np.float64)
    target=mean_spp+mix*(grid-mean_spp)
    base=np.maximum(1,np.floor(target).astype(int))
    total=grid.size*mean_spp
    remaining=total-int(base.sum())
    fractions=target-np.floor(target)
    if remaining<0 or remaining>base.size:
        raise ValueError('mixture rounding exceeded the fixed tile budget')
    if remaining:
        order=np.argsort(-fractions.ravel(),kind='stable')
        base.ravel()[order[:remaining]]+=1
    if int(base.sum())!=total or base.max()>255:
        raise ValueError('invalid mixed tile budget')
    return np.repeat(np.repeat(base,tile,axis=0),tile,axis=1).astype(np.uint8)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--exe',type=Path,default=ROOT/'build/rt_render.exe')
    p.add_argument('--scene',type=Path,default=ROOT/'scenes/cornell.rt')
    p.add_argument('--trials',type=int,default=12)
    p.add_argument('--reference-spp',type=int,default=256)
    p.add_argument('--final-spp',type=int,default=8,
                   help='mean spp in the tile-budgeted final render')
    p.add_argument('--pilot-spp',type=int,default=4)
    p.add_argument('--tile',type=int,default=8)
    p.add_argument('--depth',type=int,default=4)
    p.add_argument('--mix-rates',type=float,nargs='+',default=[0,.25,.5,.75,1])
    p.add_argument('--output',type=Path,default=ROOT/'out/game/tile-budget-mix.json')
    a=p.parse_args()
    if (a.trials<1 or a.reference_spp<1 or a.final_spp<1 or a.pilot_spp<1 or
        a.tile<1 or not a.mix_rates or any(not 0<=x<=1 for x in a.mix_rates) or
        len(set(a.mix_rates))!=len(a.mix_rates)):
        p.error('invalid arguments')
    rates=sorted(a.mix_rates)
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp)
        refs=[render(a.exe,a.scene,d/'reference.pfm',a.reference_spp,s,a.depth)[0]
              for s in (83533,91283)]
        ref=(refs[0]+refs[1])*.5
        rows=[]
        total_spp=a.pilot_spp+a.final_spp
        for trial in range(a.trials):
            pilots=[]; pilot_ms=0.
            for k in range(a.pilot_spp):
                image,elapsed=render(a.exe,a.scene,d/'pilot.pfm',1,
                                     100000+trial*100+k,a.depth)
                pilots.append(image); pilot_ms+=elapsed*1000
            pilots=np.stack(pilots)
            estimate=np.sum(pilots,axis=0)
            allocation_start=time.perf_counter()
            adaptive=allocation(pilots,a.final_spp,a.tile)
            allocation_score_ms=(time.perf_counter()-allocation_start)*1000
            mix_budgets={rate:(np.full_like(adaptive,a.final_spp) if rate==0 else
                               mixed_budget(adaptive,a.final_spp,rate,a.tile)) for rate in rates}
            assert all(int(b.sum())==int(b.size*a.final_spp) for b in mix_budgets.values())
            results={}
            order=list(rates); random.Random(8100+trial).shuffle(order)
            # Every mixed mode reuses the same pilot and final seed; only the
            # per-tile number of final samples changes.
            for rate in order:
                start=time.perf_counter()
                budget=mix_budgets[rate]
                budget_path=d/f'budget-{rate}.raw'
                np.ascontiguousarray(budget).tofile(budget_path)
                allocation_ms=(time.perf_counter()-start)*1000+(allocation_score_ms if rate>0 else 0.)
                image,render_ms=render(a.exe,a.scene,d/f'mix-{rate}.pfm',
                                       a.final_spp,300000+trial,a.depth,budget_path)
                n=budget[:,:,None].astype(np.float64)
                combined=(image*n+estimate)/(n+a.pilot_spp)
                results[str(rate)]={'metrics':metrics(combined,ref,a.tile),
                    'budget_range':[int(budget.min()),int(budget.max())],
                    'budget_sum':int(budget.sum()),
                    'pilot_process_ms':pilot_ms,
                    'allocation_process_ms':allocation_ms,
                    'final_render_ms':render_ms*1000,
                    'process_ms_including_pilot':pilot_ms+allocation_ms+render_ms*1000}
            uniform,uniform_s=render(a.exe,a.scene,d/'uniform.pfm',total_spp,
                                     400000+trial,a.depth)
            results['uniform_direct']={'metrics':metrics(uniform,ref,a.tile),
                'budget_range':[total_spp,total_spp],
                'budget_sum':int(uniform.shape[0]*uniform.shape[1]*total_spp),
                'pilot_process_ms':0.,'allocation_process_ms':0.,
                'final_render_ms':uniform_s*1000,
                'process_ms_including_pilot':uniform_s*1000}
            rows.append({'trial':trial,'mix_order':order,'results':results})
        modes=[str(rate) for rate in rates]+['uniform_direct']
        summary={}
        rng=np.random.default_rng(59059)
        bootstrap=rng.integers(0,len(rows),size=(10000,len(rows)))
        uniform_mse=np.asarray([row['results']['uniform_direct']['metrics']['mse'] for row in rows])
        uniform_worst=np.asarray([row['results']['uniform_direct']['metrics']['worst_tile_mse'] for row in rows])
        for mode in modes:
            data=[row['results'][mode] for row in rows]
            mse=np.asarray([x['metrics']['mse'] for x in data])
            worst=np.asarray([x['metrics']['worst_tile_mse'] for x in data])
            mse_ratio=mse[bootstrap].mean(axis=1)/uniform_mse[bootstrap].mean(axis=1)
            worst_ratio=worst[bootstrap].mean(axis=1)/uniform_worst[bootstrap].mean(axis=1)
            summary[mode]={
                'mean_mse':float(mse.mean()),
                'mse_seed_sd':float(mse.std(ddof=1)),
                'mse_mean_95pct_seed_bootstrap':[float(x) for x in np.quantile(mse[bootstrap].mean(axis=1),[.025,.975])],
                'mse_ratio_to_uniform_95pct_seed_bootstrap':[float(x) for x in np.quantile(mse_ratio,[.025,.975])],
                'mean_worst_tile_mse':float(worst.mean()),
                'worst_tile_mean_95pct_seed_bootstrap':[float(x) for x in np.quantile(worst[bootstrap].mean(axis=1),[.025,.975])],
                'worst_tile_ratio_to_uniform_95pct_seed_bootstrap':[float(x) for x in np.quantile(worst_ratio,[.025,.975])],
                'median_process_ms_including_pilot':float(np.median([x['process_ms_including_pilot'] for x in data])),
                'mean_process_ms_including_pilot':float(np.mean([x['process_ms_including_pilot'] for x in data])),
                'budget_range_min':min(x['budget_range'][0] for x in data),
                'budget_range_max':max(x['budget_range'][1] for x in data),
                'fixed_total_spp':total_spp,
                'fixed_total_samples_per_image':int(ref.shape[0]*ref.shape[1]*total_spp)}
        report={'scene':str(a.scene),'reference_spp_per_image':a.reference_spp,
            'reference_seeds':[83533,91283],
            'reference_pair_mse':float(np.mean((refs[0]-refs[1])**2)),
            'total_spp_per_pixel':total_spp,'pilot_spp':a.pilot_spp,
            'allocated_final_mean_spp':a.final_spp,'mix_rates':rates,
            'tile':a.tile,'depth':a.depth,'trials':rows,'summary':summary}
        a.output.parent.mkdir(parents=True,exist_ok=True)
        a.output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
        print(json.dumps(report,indent=2))


if __name__=='__main__': main()
