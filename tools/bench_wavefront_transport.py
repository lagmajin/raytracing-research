import json, random, subprocess
from pathlib import Path
import numpy as np
ROOT=Path('.')
OUT=ROOT/'out/wavefront-transport'; OUT.mkdir(parents=True,exist_ok=True)
RESULT=ROOT/'docs/measurements/wavefront-transport.json'; RUNS=31
SCENES=('cornell','many_lights','specular'); SEEDS=(107,239,419)
RGB_MAX_ABS_LIMIT=1e-5
MASK_MISMATCH_FRACTION_LIMIT=1e-3
rows=[]
for sn in SCENES:
 src=(ROOT/'scenes'/f'{sn}.rt').read_text(); scene=OUT/f'{sn}-512.rt'; scene.write_text(src.replace('size 64 64','size 512 512',1))
 for seed in SEEDS:
  order=['inline','wavefront_transport']; random.Random(seed ^ sum(map(ord,sn))).shuffle(order); vals={}; aovs={}
  for mode in order:
   output=OUT/f'{sn}-{seed}-{mode}.pfm'; cmd=['build/rt_dxr.exe',str(scene),str(output),'1',str(seed),'2','--resident',str(RUNS)]
   cmd += ['--no-stats','--probe','9'] if mode=='inline' else ['--wavefront-transport']
   subprocess.run(cmd,check=True,stdout=subprocess.DEVNULL)
   meta=json.loads(Path(str(output)+'.json').read_text()); times=np.asarray(meta['resident_ms'],dtype=np.float64)[:,0]
   aov=np.frombuffer(Path(str(output)+'.aov.raw').read_bytes(),np.float32).copy().reshape(-1,4)
   if len(times)!=RUNS or not np.isfinite(times).all() or not np.isfinite(aov).all(): raise RuntimeError((sn,seed,mode,'invalid measurement'))
   vals[mode]={'gpu_dispatch_ms':times.tolist(),'gpu_dispatch_median_ms':float(np.median(times)),'queue_count':meta['wavefront_queue_count'],'queue_capacity':meta['wavefront_queue_capacity_rays'],'queue_record_bytes':meta['wavefront_queue_record_bytes'],'queue_bytes':meta['wavefront_queue_bytes'],'stages':meta['wavefront_stages'],'adapter':meta['adapter']}; aovs[mode]=aov
  ref,wf=aovs['inline'],aovs['wavefront_transport']; delta=ref[:,:3]-wf[:,:3]; hitr=ref[:,3]<1e5; hitw=wf[:,3]<1e5; mismatch=int(np.count_nonzero(hitr!=hitw)); common=hitr&hitw; dd=ref[common,3]-wf[common,3]
  ratio=vals['inline']['gpu_dispatch_median_ms']/vals['wavefront_transport']['gpu_dispatch_median_ms']
  if float(np.max(np.abs(delta)))>RGB_MAX_ABS_LIMIT or mismatch/len(ref)>MASK_MISMATCH_FRACTION_LIMIT:
   raise RuntimeError(f'inline/wavefront mismatch: {sn}/{seed}, rgb={np.max(np.abs(delta))}, mask={mismatch}/{len(ref)}')
  rows.append({'scene':sn,'size':512,'seed':seed,'runs_per_mode':RUNS,'rgb_max_abs':float(np.max(np.abs(delta))),'rgb_rms':float(np.sqrt(np.mean(delta*delta))),'secondary_hit_mask_mismatches':mismatch,'secondary_hit_mask_mismatch_fraction':mismatch/len(ref),'common_secondary_distance_max_abs':float(np.max(np.abs(dd))) if dd.size else 0.,'common_secondary_distance_rms':float(np.sqrt(np.mean(dd*dd))) if dd.size else 0.,'inline_over_wavefront':ratio,'modes':vals})
  RESULT.write_text(json.dumps({'device':vals['inline']['adapter'],'measurement':'GPU timestamp around primary generation/intersection and secondary enqueue/intersection/scatter; AS build, PSO, readback and file I/O excluded','path':'center camera ray -> diffuse/mirror surface event -> one secondary ray -> front-facing terminal emitter contribution; no direct lighting, MIS or further bounces','queue_record_bytes':44,'queue_fields':['pixel_id','origin_xyz','direction_xyz','throughput_xyz','rng_state'],'runs_per_mode':RUNS,'rows':rows},indent=2)+'\n')
  print(sn,seed,f"inline={vals['inline']['gpu_dispatch_median_ms']:.6f}ms",f"wavefront={vals['wavefront_transport']['gpu_dispatch_median_ms']:.6f}ms",f"ratio={ratio:.3f}",f"rgbMax={rows[-1]['rgb_max_abs']:.3g}",f"mask={mismatch}",f"queue={vals['wavefront_transport']['queue_count']}",flush=True)
