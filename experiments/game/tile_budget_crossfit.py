"""Compare one-way split, reused pilots, and symmetric cross-fit tile allocation."""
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


def save_budget(path,budget):
    np.ascontiguousarray(budget).tofile(path)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--exe',type=Path,default=ROOT/'build/rt_render.exe')
    p.add_argument('--scene',type=Path,default=ROOT/'scenes/cornell.rt')
    p.add_argument('--trials',type=int,default=16)
    p.add_argument('--reference-spp',type=int,default=256)
    p.add_argument('--final-spp',type=int,default=8,
                   help='total extra spp after pilot; cross-fit splits it equally')
    p.add_argument('--pilot-spp',type=int,default=4)
    p.add_argument('--tile',type=int,default=8)
    p.add_argument('--depth',type=int,default=4)
    p.add_argument('--output',type=Path,default=ROOT/'out/game/tile-budget-crossfit.json')
    a=p.parse_args()
    if a.trials<1 or a.reference_spp<1 or a.final_spp<2 or a.pilot_spp<2 or a.pilot_spp%2 or a.final_spp%2 or a.tile<1:
        p.error('pilot-spp and final-spp must be even and at least 2')
    side_pilot=a.pilot_spp//2
    side_final=a.final_spp//2
    total_spp=a.pilot_spp+a.final_spp
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp)
        refs=[render(a.exe,a.scene,d/'reference.pfm',a.reference_spp,s,a.depth)[0]
              for s in (83533,91283)]
        ref=(refs[0]+refs[1])*.5
        rows=[]
        for trial in range(a.trials):
            pilot_images=[]; pilot_ms=0.
            for k in range(a.pilot_spp):
                image,elapsed=render(a.exe,a.scene,d/'pilot.pfm',1,
                                     100000+trial*100+k,a.depth)
                pilot_images.append(image); pilot_ms+=elapsed*1000
            pilots=np.stack(pilot_images)
            group_a=pilots[:side_pilot]
            group_b=pilots[side_pilot:]

            alloc_ms={}; start=time.perf_counter()
            budget_one=allocation(group_a,a.final_spp,a.tile)
            alloc_ms['split2']=(time.perf_counter()-start)*1000
            start=time.perf_counter()
            budget_reuse=allocation(pilots,a.final_spp,a.tile)
            alloc_ms['reuse4']=(time.perf_counter()-start)*1000
            start=time.perf_counter()
            # A's additional samples are selected by B's independent pilot;
            # B's additional samples are selected by A's independent pilot.
            budget_a=allocation(group_b,side_final,a.tile)
            budget_b=allocation(group_a,side_final,a.tile)
            alloc_ms['crossfit']=(time.perf_counter()-start)*1000
            assert budget_one.sum()==budget_reuse.sum()==budget_one.size*a.final_spp
            assert budget_a.sum()==budget_b.sum()==budget_a.size*side_final
            paths={name:d/f'{name}-{trial}.raw' for name in ('split2','reuse4','crossfit-a','crossfit-b')}
            for name,budget in [('split2',budget_one),('reuse4',budget_reuse),
                                ('crossfit-a',budget_a),('crossfit-b',budget_b)]:
                save_budget(paths[name],budget)

            render_modes=['uniform','split2','reuse4','crossfit']
            random.Random(501+trial).shuffle(render_modes)
            rendered={}; render_ms={}
            for mode in render_modes:
                if mode=='uniform':
                    rendered[mode],elapsed=render(a.exe,a.scene,d/'uniform.pfm',total_spp,
                                                  400000+trial,a.depth)
                    render_ms[mode]=elapsed*1000
                elif mode in ('split2','reuse4'):
                    budget=budget_one if mode=='split2' else budget_reuse
                    image,elapsed=render(a.exe,a.scene,d/f'{mode}.pfm',a.final_spp,
                                         200000+trial,a.depth,paths[mode])
                    n=budget[:,:,None].astype(np.float64)
                    pilot_group=group_b if mode=='split2' else pilots
                    combined=(image*n+pilot_group.sum(axis=0))/(n+len(pilot_group))
                    rendered[mode]=combined; render_ms[mode]=elapsed*1000
                else:
                    side_order=['a','b']; random.Random(7700+trial).shuffle(side_order)
                    side_images={}; render_ms[mode]=0.
                    for side in side_order:
                        budget=budget_a if side=='a' else budget_b
                        group=group_a if side=='a' else group_b
                        image,elapsed=render(a.exe,a.scene,d/f'crossfit-{side}.pfm',side_final,
                                             (300000 if side=='a' else 310000)+trial,a.depth,
                                             paths[f'crossfit-{side}'])
                        n=budget[:,:,None].astype(np.float64)
                        side_images[side]=(image*n+group.sum(axis=0))/(n+len(group))
                        render_ms[mode]+=elapsed*1000
                    rendered[mode]=(side_images['a']+side_images['b'])*.5
            row_results={}
            for mode,image in rendered.items():
                if mode=='uniform':
                    budget_range=[total_spp,total_spp]
                    budget_sum=int(image.shape[0]*image.shape[1]*total_spp)
                    process_ms=render_ms[mode]
                elif mode=='split2':
                    budget_range=[int(budget_one.min()),int(budget_one.max())]
                    budget_sum=int(budget_one.sum()+a.pilot_spp*budget_one.size)
                    process_ms=pilot_ms+alloc_ms[mode]+render_ms[mode]
                elif mode=='reuse4':
                    budget_range=[int(budget_reuse.min()),int(budget_reuse.max())]
                    budget_sum=int(budget_reuse.sum()+a.pilot_spp*budget_reuse.size)
                    process_ms=pilot_ms+alloc_ms[mode]+render_ms[mode]
                else:
                    budget_range=[min(int(budget_a.min()),int(budget_b.min())),
                                  max(int(budget_a.max()),int(budget_b.max()))]
                    budget_sum=int(budget_a.sum()+budget_b.sum()+a.pilot_spp*budget_a.size)
                    process_ms=pilot_ms+alloc_ms[mode]+render_ms[mode]
                row_results[mode]={'metrics':metrics(image,ref,a.tile),
                    'final_budget_range':budget_range,'total_sample_budget':budget_sum,
                    'pilot_process_ms':pilot_ms if mode!='uniform' else 0.,
                    'allocation_process_ms':alloc_ms.get(mode,0.),
                    'final_render_ms':render_ms[mode],
                    'process_ms_including_pilot':process_ms}
            rows.append({'trial':trial,'mode_order':render_modes,'results':row_results})

        modes=('uniform','split2','reuse4','crossfit')
        rng=np.random.default_rng(5902)
        bootstrap=rng.integers(0,len(rows),size=(10000,len(rows)))
        summary={}
        base_mse=np.asarray([r['results']['uniform']['metrics']['mse'] for r in rows])
        base_worst=np.asarray([r['results']['uniform']['metrics']['worst_tile_mse'] for r in rows])
        for mode in modes:
            data=[r['results'][mode] for r in rows]
            mse=np.asarray([x['metrics']['mse'] for x in data])
            worst=np.asarray([x['metrics']['worst_tile_mse'] for x in data])
            signed=np.asarray([x['metrics']['mean_signed_error'] for x in data])
            mse_ratio=mse[bootstrap].mean(1)/base_mse[bootstrap].mean(1)
            worst_ratio=worst[bootstrap].mean(1)/base_worst[bootstrap].mean(1)
            summary[mode]={'mean_mse':float(mse.mean()),
                'mse_ratio_to_uniform':float(mse.mean()/base_mse.mean()),
                'mse_ratio_95pct_seed_bootstrap':[float(x) for x in np.quantile(mse_ratio,[.025,.975])],
                'mean_worst_tile_mse':float(worst.mean()),
                'worst_tile_ratio_to_uniform':float(worst.mean()/base_worst.mean()),
                'worst_tile_ratio_95pct_seed_bootstrap':[float(x) for x in np.quantile(worst_ratio,[.025,.975])],
                'mean_signed_error':float(signed.mean()),
                'signed_error_95pct_seed_bootstrap':[float(x) for x in np.quantile(signed[bootstrap].mean(1),[.025,.975])],
                'mean_process_ms_including_pilot':float(np.mean([x['process_ms_including_pilot'] for x in data])),
                'fixed_total_spp':total_spp,
                'sample_budget_per_image':int(ref.shape[0]*ref.shape[1]*total_spp)}
        report={'scene':str(a.scene),'reference_spp_per_image':a.reference_spp,
            'reference_seeds':[83533,91283],
            'reference_pair_mse':float(np.mean((refs[0]-refs[1])**2)),
            'pilot_spp':a.pilot_spp,'pilot_group_spp_each':side_pilot,
            'final_spp':a.final_spp,'crossfit_final_spp_per_side':side_final,
            'total_spp':total_spp,'tile':a.tile,'depth':a.depth,
            'trial_seeds':{'pilot':'100000+trial*100+k','split2/reuse4 final':'200000+trial',
                           'crossfit A final':'300000+trial','crossfit B final':'310000+trial',
                           'uniform final':'400000+trial'},
            'trials':rows,'summary':summary}
        a.output.parent.mkdir(parents=True,exist_ok=True)
        a.output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
        print(json.dumps(report,indent=2))


if __name__=='__main__': main()
