from pathlib import Path
import argparse, json, statistics, subprocess, sys, re
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from reference import read_pfm, read_scene, mitsuba_scene


def main():
    p=argparse.ArgumentParser(description='Compare independent and antithetic path roulette pairs.')
    p.add_argument('--scene',type=Path,default=ROOT/'scenes/rough.rt')
    p.add_argument('--renderer',type=Path,default=ROOT/'build/rt_render.exe')
    p.add_argument('--out',type=Path,default=ROOT/'out/rr-antithetic')
    p.add_argument('--spp',type=int,default=32)
    p.add_argument('--depth',type=int,default=8)
    p.add_argument('--rr-depth',type=int,default=3)
    p.add_argument('--seeds',type=int,nargs='+',default=list(range(3201,3225)))
    p.add_argument('--reference-spp',type=int,default=1024)
    args=p.parse_args()
    if min(args.spp,args.depth,args.rr_depth,args.reference_spp)<1 or len(args.seeds)<4:
        p.error('positive render counts and at least four seeds are required')
    if args.out.exists(): p.error(f'output already exists: {args.out}')
    renderer=args.renderer.resolve(strict=True); source=args.scene.resolve(strict=True)
    args.out.mkdir(parents=True)
    scene_text=re.sub(r'(?m)^size\s+\d+\s+\d+', 'size 64 64', source.read_text(encoding='utf-8-sig'), count=1)
    scene_text=scene_text.replace('ggxauto ','ggx ')
    scene=args.out/'scene.rt'; scene.write_text(scene_text,encoding='utf-8')
    import mitsuba as mi
    mi.set_variant('scalar_rgb')
    model=mitsuba_scene(read_scene(scene),mi,args.depth)
    refs=[]
    for seed in (5101,5102):
        path=args.out/f'reference-{seed}.npy'
        np.save(path,np.asarray(mi.render(model,spp=args.reference_spp,seed=seed)))
        refs.append(np.load(path).astype(np.float64))
    a,b=refs
    rows=[]
    for seed_index,seed in enumerate(args.seeds):
        modes=(('independent',[]),('antithetic',['--rr-antithetic']))
        if seed_index&1: modes=tuple(reversed(modes))
        for mode,extra in modes:
            image=args.out/f'{mode}-{seed}.pfm'
            cmd=[str(renderer),str(scene),str(image),str(args.spp),str(seed),str(args.depth),
                 '--rr-depth',str(args.rr_depth),'--camera-iid','--light-sampling','power',
                 '--sah','--avx2','--compact8','--near-auto','--workers','1',*extra]
            subprocess.run(cmd,check=True,stdout=subprocess.DEVNULL)
            x=read_pfm(image).astype(np.float64)
            meta=json.loads(Path(str(image)+'.json').read_text())
            rows.append({'seed':seed,'mode':mode,'render_ms':meta['render_ms'],
                         'corrected_mse':float(np.mean((x-a)*(x-b)))})
    baseline=np.array([r['corrected_mse'] for r in rows if r['mode']=='independent'])
    paired=np.array([r['corrected_mse'] for r in rows if r['mode']=='antithetic'])
    base_ms=np.array([r['render_ms'] for r in rows if r['mode']=='independent'])
    pair_ms=np.array([r['render_ms'] for r in rows if r['mode']=='antithetic'])
    ratios=paired/baseline
    time_ratios=pair_ms/base_ms
    rng=np.random.default_rng(9831); boots=[]; time_boots=[]
    for _ in range(10000):
        idx=rng.integers(0,len(ratios),len(ratios))
        boots.append(float(np.mean(ratios[idx])))
        time_boots.append(float(np.mean(time_ratios[idx])))
    summary={'scene':str(source),'backend':'CPU','spp':args.spp,'depth':args.depth,'rr_depth':args.rr_depth,
             'reference_spp_each':args.reference_spp,'reference_seeds':[5101,5102],'test_seeds':args.seeds,
             'independent_mean_corrected_mse':float(baseline.mean()),
             'antithetic_mean_corrected_mse':float(paired.mean()),
             'mean_mse_ratio_antithetic_over_independent':float(ratios.mean()),
             'paired_seed_bootstrap_95_mean_ratio':[float(np.quantile(boots,.025)),float(np.quantile(boots,.975))],
             'mean_render_ms_ratio_antithetic_over_independent':float(time_ratios.mean()),
             'paired_seed_bootstrap_95_mean_render_ms_ratio':[float(np.quantile(time_boots,.025)),float(np.quantile(time_boots,.975))],
             'mean_render_ms_independent':float(base_ms.mean()),'mean_render_ms_antithetic':float(pair_ms.mean()),
             'rows':rows,'notes':'Reference-noise-corrected MSE estimate; fixed finite references. CPU only. No DXR RR path exists.'}
    (args.out/'report.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(json.dumps({k:v for k,v in summary.items() if k!='rows'},indent=2))

if __name__=='__main__': main()
