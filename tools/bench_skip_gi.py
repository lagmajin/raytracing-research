"""Compare actual secondary and shadow query counts independently of timing."""
from pathlib import Path
import argparse
import json
import numpy as np
from bench_path_study import ROOT, run, read_pfm


def measure(scene, api, folder, prior, rounds, variant, ablate=False):
    resident = scene.with_suffix('.wfl').exists()
    ref = read_pfm(prior/f'{api}-{scene.stem}-base-32-0.pfm')
    assert ref.shape==(1080,1920,3)
    info = dict(api=api, scene=scene.stem, resident=resident)
    compare_cost = variant=='cost' and ablate
    diagnostics = ('counts','segment-counts','cost-counts') if compare_cost else ('counts',variant+'-counts')
    for mode in diagnostics:
        _, counts = run(api, scene, mode, 4, folder, 0, True, False)
        assert (counts>=0).all() and (counts==np.floor(counts)).all()
        info[mode] = counts.sum(axis=(0,1)).astype(int).tolist()
        print(api, scene.stem, mode, info[mode], flush=True)
    assert info['counts'][0]==info[variant+'-counts'][0]==1920*1080*4
    for i in range(rounds):
        modes = ('base','tiles','residual','autogi') if variant=='autogi' and ablate else ('base',variant)
        if compare_cost:
            modes = ('base','segment','cost')
        for mode in modes[::1 if i%2==0 else -1]:
            t, rgb = run(api, scene, mode, 4, folder, i, True, resident)
            if i==0 and mode=='base':
                control = rgb
                np.testing.assert_array_equal(control, read_pfm(prior/f'{api}-{scene.stem}-base-4-0.pfm'))
            row = info.setdefault(mode, dict(ms=[]))
            row['ms'].append(t)
            row['rmse'] = float(np.mean((rgb-ref)**2)**.5)
            row['bias'] = float(np.mean(rgb-ref))
            row['peak_delta'] = float(np.max(abs(rgb-control)))
            row['changed'] = int(np.any(rgb!=control,axis=2).sum())
            print(api,scene.stem,mode,row,flush=True)
    return info


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--variant',choices=['reuse','thin','autogi','segment','cost'],default='reuse')
    p.add_argument('--out',type=Path,default=ROOT/'out/skip-gi')
    p.add_argument('--prior',type=Path,default=ROOT/'out/path-study/retire')
    p.add_argument('--apis',nargs='+',default=['dxr','vulkan'])
    p.add_argument('--rounds',type=int,default=2)
    p.add_argument('--scenes',type=Path,nargs='+',default=[ROOT/'out/interiors/kitchen/kitchen.rt',
                                                          ROOT/'out/interiors/studio/normal.rt'])
    p.add_argument('--ablate',action='store_true',help='Include component variants with autogi or cost')
    args=p.parse_args()
    folder=args.out.resolve()
    if args.variant=='thin': folder=folder/'thin'
    folder.mkdir(parents=True,exist_ok=True)
    for api in args.apis:
        for scene in args.scenes:
            data=measure(scene.resolve(),api,folder,args.prior,args.rounds,args.variant,args.ablate)
            (folder/f'{api}-{scene.stem}.json').write_text(json.dumps(data,indent=2)+'\n')
