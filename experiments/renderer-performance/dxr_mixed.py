"""Agility 722 mixed CLAS. Compare against FP32 with a fixed seed."""
import json, os, re, subprocess, sys
from pathlib import Path
import numpy as np
from mis_auto130 import read_pfm

update_test='--combo-update' in sys.argv
combo_test='--combo' in sys.argv or update_test
device_test='--device' in sys.argv
cache_test='--cache' in sys.argv
out=Path('out/dxr-combo-update' if update_test else 'out/dxr-combo' if combo_test else 'out/dxr-device' if device_test else 'out/dxr-quant' if cache_test else 'out/dxr-mixed')
out.mkdir(exist_ok=True,parents=True)
exe=Path('out/build722/Release/rt_dxr_agility.exe')
grid=out/'dynamic.rt'
lines=[l for l in Path('scenes/cornell.rt').read_text().splitlines() if not l.startswith('sphere')]
grid.write_text(('\n'.join(lines)+'\nsphere blue 0 1 0 0.0048828125\n').replace('size 64 64','size 512 512'))
# Keep the original dynamic scene as a fallback check. Add a tiled back wall
# variant to exercise both formats while the procedural sphere instances move.
tiled=out/'tiled.rt'
with tiled.open('w') as f:
    f.write(grid.read_text())
    for k in range(12):
        for panel in range(12):
            for t in range(42):
                x=(panel*8+t%7-48)/64
                y=(k*8+t//7+16)/64
                f.write(f'quad blue {x} {y} -0.875  0.015625 0 0  0 0.015625 0\n')
rows=[]
for label,scene,params in [('tiled',tiled,['--sphere-grid','128','64','--move-spheres','0.00390625']),('dynamic',grid,['--sphere-grid','128','64','--move-spheres','0.00390625']),
                            ('kitchen',Path('out/interiors/kitchen/kitchen.rt'),[])]:
    modes={'clas':['--clustered'],'compressed':['--compressed1'],'mixed':['--mixed-clas'],'fine':['--mixed-clas-fine']}
    if combo_test:
        assert not cache_test and not device_test
        modes={'clas':['--clustered'],'args':['--gpu-cluster-args'],'template':['--cluster-templates']}
        modes.update({k+'-pos':v+['--object-positions'] for k,v in modes.items()})
        modes['auto']=['--clas-combo-auto']
        if label!='kitchen':
            modes['translate']=['--clustered','--translate-partitions']
            modes['translate-pos']=modes['translate']+['--object-positions']
        if update_test:
            if label=='kitchen':
                continue
            modes={'clas':modes['clas'],'ptlas':['--clustered','--ptlas'],
                   'auto-ptlas':['--clas-combo-auto','--ptlas']}
    if device_test:
        assert not cache_test
        modes={'fine':['--mixed-clas-fine'],'gpu':['--mixed-clas-fine','--gpu-quant'],
               'device':['--mixed-clas-fine','--device-clas'],
               'positions':['--mixed-clas-fine','--device-clas','--object-positions']}
    if cache_test:
        import tempfile
        cache=tempfile.mkdtemp(dir=out,prefix=label)
        modes={'fine':['--mixed-clas-fine'],'gpu':['--mixed-clas-fine','--gpu-quant'],
               'hit':['--mixed-clas-fine','--vertex-cache',cache]}
    for block in range(int(sys.argv[1])):
        order=list(modes)[::-1] if block%2 else list(modes)
        if cache_test and block==0:
            modes['cold']=modes['hit']
            order.insert(2,'cold')
        for name in order:
            image=out/f'{label}-{name}.pfm'
            cmd=[exe,scene,image,'2','42','4',*params,*modes[name]]
            proc=subprocess.run(cmd,capture_output=True,env=dict(os.environ,RT_STUDIO_TIMING='1'),timeout=120)
            image.with_suffix('.log').write_bytes(proc.stderr)
            if proc.returncode:
                raise RuntimeError((name,proc.returncode,proc.stderr[-300:]))
            data=json.loads(Path(str(image)+'.json').read_text())
            x=read_pfm(image)
            assert np.isfinite(x).all() and x.max()>0
            if not block and name==('fine' if cache_test or device_test else 'clas'):
                ref=x
            peak=max(map(int,re.findall(rb'studio_budget=\w+ local=(\d+)',proc.stderr)))
            row=dict(scene=label,mode=name,block=block,local_bytes=peak,rmse=float(np.sqrt(np.mean((ref-x)**2))),
                     changed=int(np.any(ref!=x,axis=2).sum()))
            for key in ['gpu_dispatch_ms','gpu_as_build_ms','gpu_update_ms','partition_bytes','update_bytes',
                        'packed_bytes','relocation_bytes','clas_alloc_bytes','cluster_blas_alloc_bytes','face_records']:
                row[key]=data[key]
            for key in ('cluster_count','mixed_clusters','cluster_scratch_alloc_bytes','triangle_upload_ms'):
                row[key]=data[key]
            if combo_test:
                for key in ('clas_combo_auto','object_positions','cluster_templates','gpu_cluster_args'):
                    row[key]=data[key]
                assert bool(data['clas_combo_auto'])==name.startswith('auto')
                if name.startswith('auto'):
                    assert bool(row['object_positions'])==(label!='kitchen')
                    if update_test:
                        assert row['update_bytes']==2048
                    assert not row['changed'], row
            if device_test:
                row['gpu_classify_ms']=data['gpu_classify_ms']
                assert row['changed']==0, row
                assert bool(data['device_clas'])==(name in ('device','positions'))
                if data['device_clas']:
                    assert data['mixed_clusters']==-1 and not data['gpu_classify_ms']
            if cache_test:
                for key in ('vertex_cache_hit','vertex_cache_written','gpu_classify_ms'):
                    row[key]=data[key]
                assert bool(data['vertex_cache_hit'])==(name=='hit')
                assert bool(data['vertex_cache_written'])==(name=='cold')
                if name=='cold':
                    del modes['cold']
                assert row['changed']==0, row
            if name in ('mixed','fine'):
                assert data['mixed_clusters']<data['cluster_count']
                if label=='dynamic':
                    assert not data['mixed_clusters'] and row['changed']==0
                else:
                    assert data['mixed_clusters']>0
            print(label,name,row['gpu_dispatch_ms'],row['rmse'],flush=True)
            rows.append(row)
            (out/'results.json').write_text(json.dumps(rows,indent=2))
