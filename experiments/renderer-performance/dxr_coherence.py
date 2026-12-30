"""Resident DXR comparison. See dxr_mixed.py --combo for the two motion fixtures."""
import json
import subprocess
from pathlib import Path
import numpy as np
import dxr_resident as bench

def main():
    bench.root=Path('out/dxr-coherence')
    bench.root.mkdir(exist_ok=True)
    rows=[]
    for label in ['dynamic','tiled','kitchen']:
        kitchen=label=='kitchen'
        scene=Path('out/interiors/kitchen/kitchen.rt' if kitchen else f'out/dxr-combo/{label}.rt')
        args=['--wave-stats']
        if kitchen:
            args+=['--clas-triangles']
        else:
            args+=['--sphere-grid','128','64','--move-spheres','0.00390625']
        ref=bench.root/(label+'-ref.pfm')
        subprocess.run([bench.exe,scene,ref,'32','1234','4','--clustered',*args],check=True)
        high=bench.read_pfm(ref)
        base=bench.read_pfm(Path(f'out/dxr-combo/{label}-clas.pfm'))
        modes={'base':[], 'order':['--clas-order'], 'direct':['--clas-atrous'],
               'tile':['--clas-atrous-tile'],'order-tile':['--clas-order','--clas-atrous-tile']}
        if kitchen:
            modes.update({'stf':['--clas-stf'],'stf-order':['--clas-stf','--clas-order'],
                          'stf-tile':['--clas-stf','--clas-atrous-tile']})
        image=bench.root/(label+'.pfm')
        refs={}
        for i in range(3):
            for name in (reversed(modes) if i%2 else modes):
                row=bench.measure(scene,args,name,modes[name],i,base)
                d=json.loads(Path(str(image)+'.json').read_text())
                x=bench.read_pfm(image)
                assert x.shape==high.shape
                if i==0 and name in ('direct','stf'):
                    refs[name]=x
                refname={'tile':'direct','order-tile':'direct','stf-order':'stf'}.get(name)
                if name in ('base','order') and row['changed']:
                    raise ValueError(f'{label}: traversal changed the image')
                if refname:
                    row['equivalent_diff']=int(np.any(refs[refname]!=x,axis=2).sum())
                    if row['equivalent_diff']:
                        raise ValueError(f'{label}: {name} does not match {refname}')
                row.update(scene=label,filter_ms=d['clas_filter_ms'],
                           high_rmse=float(np.sqrt(np.mean((x-high)**2,dtype=np.float64))))
                rows.append(row)
                (bench.root/'results.json').write_text(json.dumps(rows,indent=2)+'\n')

if __name__=='__main__':
    main()
