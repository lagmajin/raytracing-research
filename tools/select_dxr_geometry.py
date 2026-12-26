"""Recommend DXR geometry flags using paired GPU measurements for one scene."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import statistics
import subprocess
import tempfile


METHODS = {'default': [], 'compact_mesh': ['--compact-mesh']}


def render(exe, scene, output, spp, seed, depth, repeats, flags, common, separate):
    command = [str(exe), str(scene), str(output), str(spp), str(seed), str(depth),
               '--no-stats', *common, *flags]
    samples=[]; builds=[]; hashes=[]; adapters=[]; data={}
    for index in range(repeats if separate else 1):
        current=output.with_name(output.stem+f'-{index}.pfm') if separate else output
        cmd=command.copy(); cmd[2]=str(current)
        if not separate: cmd+=['--resident',str(repeats)]
        process=subprocess.run(cmd,capture_output=True,text=True)
        if process.returncode: raise ValueError(f'renderer failed: {process.stderr.strip()}')
        data=json.loads(Path(str(current)+'.json').read_text(encoding='utf-8'))
        builds.append(data['gpu_as_build_ms']); adapters.append(data['adapter'])
        hashes.append(hashlib.sha256(current.read_bytes()).hexdigest())
        samples.extend([[data['gpu_dispatch_ms']]] if separate else data['resident_ms'])
    if len(samples) != repeats or any(not isinstance(row, list) or len(row)<1 or
            not isinstance(row[0], (int, float)) or not math.isfinite(row[0]) or row[0]<0 for row in samples):
        raise ValueError('renderer returned invalid GPU timings')
    if any(not isinstance(build,(int,float)) or not math.isfinite(build) or build<0 for build in builds):
        raise ValueError('renderer returned invalid acceleration-structure timing')
    if len(set(hashes))!=1 or len(set(adapters))!=1: raise ValueError('repeated GPU renders or adapter differ')
    build=statistics.median(builds)
    return {'gpu_as_build_ms': build, 'gpu_render_ms': statistics.median(row[0] for row in samples),
            'resident_ms': samples, 'adapter': data['adapter'],
            'triangle_blas_alloc_bytes': data['triangle_blas_alloc_bytes'],
            'vertex_bytes': data['vertex_bytes'], 'index_bytes': data['index_bytes'],
            'sha256': hashes[0]}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scene',type=Path)
    parser.add_argument('--renderer',type=Path,required=True)
    parser.add_argument('--spp',type=int,default=4)
    parser.add_argument('--depth',type=int,default=5)
    parser.add_argument('--repeats',type=int,default=3)
    parser.add_argument('--env-nee',action='store_true',help='compare with HDR environment importance sampling')
    parser.add_argument('--env-uniform-share',type=float,help='uniform fraction for --env-nee')
    parser.add_argument('--camera',choices=('legacy','iid','strata','sobol'),default='legacy')
    parser.add_argument('--light-sampling',choices=('uniform','power','spatial'),default='uniform')
    parser.add_argument('--seeds',type=int,nargs='+',default=[1709,1877,2027])
    parser.add_argument('--frames-per-build',type=int,default=1)
    parser.add_argument('--minimum-gain',type=float,default=.05)
    parser.add_argument('--output',type=Path,help='new JSON path; existing files are never overwritten')
    args=parser.parse_args()
    if (args.spp<1 or not 1<=args.depth<=1024 or not 1<=args.repeats<=100 or
        not 1<=len(args.seeds)<=100 or len(set(args.seeds))!=len(args.seeds) or
        args.frames_per_build<1 or not math.isfinite(args.minimum_gain) or not 0<=args.minimum_gain<1):
        parser.error('invalid spp, depth, repeats, seeds, frames or gain')
    if args.output and args.output.exists(): parser.error('output already exists')
    if args.env_nee and args.light_sampling!='uniform': parser.error('--env-nee currently requires uniform light sampling on DXR')
    if args.env_uniform_share is not None and (not args.env_nee or not math.isfinite(args.env_uniform_share) or not 1e-6<=args.env_uniform_share<=1):
        parser.error('--env-uniform-share needs --env-nee and a value in [1e-6,1]')
    exe,scene=args.renderer.resolve(strict=True),args.scene.resolve(strict=True)
    common=(['--env-nee'] if args.env_nee else [])
    if args.env_uniform_share is not None: common+=['--env-uniform-share',str(args.env_uniform_share)]
    if args.camera!='legacy': common+=['--camera-'+args.camera]
    if args.light_sampling!='uniform': common+=['--light-sampling',args.light_sampling]
    rows=[]
    with tempfile.TemporaryDirectory(prefix='rt-dxr-geometry-') as folder:
        folder=Path(folder)
        for n,seed in enumerate(args.seeds):
            order=['default','compact_mesh'] if n%2==0 else ['compact_mesh','default']
            values={}
            for name in order:
                values[name]=render(exe,scene,folder/f'{n}-{name}.pfm',args.spp,seed,args.depth,args.repeats,METHODS[name],common,args.env_nee)
            if values['default']['adapter']!=values['compact_mesh']['adapter']:
                raise ValueError('GPU adapter changed during comparison')
            base=values['default']['gpu_as_build_ms']+args.frames_per_build*values['default']['gpu_render_ms']
            candidate=values['compact_mesh']['gpu_as_build_ms']+args.frames_per_build*values['compact_mesh']['gpu_render_ms']
            rows.append({'seed':seed,'order':order,'default':values['default'],'compact_mesh':values['compact_mesh'],
                         'images_equal':values['default']['sha256']==values['compact_mesh']['sha256'],
                         'paired_gain':(base-candidate)/base if base>0 else 0})
    gain=statistics.median(row['paired_gain'] for row in rows)
    selected='compact_mesh' if all(row['images_equal'] for row in rows) and gain>=args.minimum_gain else 'default'
    report={'scene':str(scene),'scene_sha256':hashlib.sha256(scene.read_bytes()).hexdigest(),
            'renderer':str(exe),'renderer_sha256':hashlib.sha256(exe.read_bytes()).hexdigest(),
            'spp':args.spp,'depth':args.depth,'frames_per_build':args.frames_per_build,
            'common_flags':common,'timing_mode':'separate_processes' if args.env_nee else 'resident',
            'minimum_gain':args.minimum_gain,'paired_median_gain':gain,'selected':selected,
            'flags':METHODS[selected],'measurements':rows,
            'note':'GPU timestamps include AS build and dispatch only; CPU preparation, upload, output and calibration are excluded. Included assets are not fingerprinted.'}
    text=json.dumps(report,indent=2,allow_nan=False)+'\n'
    if args.output:
        with args.output.open('x',encoding='utf-8') as stream: stream.write(text)
    print(text,end='')


if __name__=='__main__':
    try: main()
    except (OSError,ValueError,KeyError,json.JSONDecodeError) as exc:
        raise SystemExit(f'select_dxr_geometry: {exc}')
