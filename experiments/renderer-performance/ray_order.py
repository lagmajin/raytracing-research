"""Resident traversal tests, matched to the NILE preset on each backend."""
import json
from pathlib import Path
import sys
import numpy as np
import nile_transport as nt


def measure(api):
    root=nt.root=nt.m.root=Path('out/ray-order')
    root.mkdir(exist_ok=True)
    run={'dxr':nt.dxr,'vk':nt.vulkan}[api]
    rows=[]
    for scene in ('kitchen','dynamic','tiled'):
        base='nilepair' if api=='vk' and scene=='kitchen' else 'nile'
        modes=[base,'raystage','raylocal','raypack','rayboth']
        ref=run(scene,root/f'{api}-{scene}-ref.pfm','base',64,743)[0]
        for phase,seed in enumerate((42,87173)):
            images={}
            for mode in (reversed(modes) if phase else modes):
                image=root/f'{api}-{scene}-{mode}-{seed}.pfm'
                x,t,peak=run(scene,image,mode,2,seed,66 if api=='vk' else 32)
                images[mode]=x
                row=dict(scene=scene,mode=mode,seed=seed,ms=float(np.median(t)),
                         p95=float(np.percentile(t,95)),mib=peak/2**20,**nt.compare(x,ref))
                if api=='dxr':
                    meta=json.loads(Path(str(image)+'.json').read_text())
                    row.update({k:meta[k] for k in ('bounce_rays','shadow_rays')})
                rows.append(row)
                print(scene,mode,seed,row['ms'],row['p95'],row['mse'],flush=True)
            for row in rows[-len(modes):]:
                row['changed']=int(np.any(images[row['mode']]!=images[base],axis=-1).sum())
            (root/f'{api}.json').write_text(json.dumps(rows,indent=2)+'\n')


def report():
    root=Path('out/ray-order')
    results={}
    for api in ('dxr','vk'):
        rows=json.loads((root/f'{api}.json').read_text())
        assert len(rows)==30
        selection={}
        for scene in ('kitchen','dynamic','tiled'):
            base='nilepair' if api=='vk' and scene=='kitchen' else 'nile'
            pairs=[{r['mode']:r for r in rows if r['seed']==seed and r['scene']==scene}
                   for seed in (42,87173)]
            def wins(mode):
                return all(p[mode]['changed']==0 and p[mode]['ms']<p[base]['ms']
                           and p[mode]['p95']<p[base]['p95'] for p in pairs)
            selection[scene]=min([base]+[m for m in pairs[0] if wins(m)],
                                 key=lambda m:sum(p[m]['ms'] for p in pairs))
        results[api]=dict(selection=selection,rows=rows)
    Path('docs/measurements/ray-order.json').write_text(json.dumps(results,indent=2)+'\n')


if __name__=='__main__':
    if sys.argv[1]=='report':
        report()
    else:
        measure(sys.argv[1])
