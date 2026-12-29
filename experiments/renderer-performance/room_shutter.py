"""Native textured room and moving caster tests. Run from repository root."""
from pathlib import Path
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import numpy as np
from PIL import Image, ImageDraw
from live_indirect import command, root, out, read_pfm, display

dest = out / 'shutter'
dest.mkdir(exist_ok=True)
rooms = ('kitchen', 'bathroom')
modes = ('roomhq','castref','castcert','castplane')


def material_scene(folder, native_hd=False):
    xml = ET.parse(folder/'scene_v3.xml')
    layers = {}
    for node in xml.findall('bsdf'):
        name = next(x.get('id') for x in node.iter('bsdf') if x.get('id'))
        for x in node.iter('bsdf'):
            if x.get('type') in ('plastic','roughplastic'):
                alpha = x.find("float[@name='alpha']")
                layers[name] = max(.125, float(alpha.get('value')) if alpha is not None else .125)
    lines = []
    for line in (folder/(folder.name+'.rt')).read_text().splitlines():
        a = line.split()
        if line.startswith('size '):
            line = 'size 1920 1080' if native_hd else 'size 3840 2160'
        if line.startswith('material ') and a[1] in layers:
            assert a[2]=='diffuse'
            line = ' '.join(a[:2]+['varnish']+a[3:6]+[str(layers[a[1]])])
        lines.append(line)
    return '\n'.join(lines)+'\n'


def native(room, api, mode, repeats=7, *, ray_only=False, batches=1, variant='roomhq', paired=False, capture=None, probe_deep=False, native_hd=False, film_pair=False, stream=False, stats=False, dxr_profile=False, still=False, panels=False, shared_query=False, openings=False, trace=None, fixed_primary=False, fixed_mask=False, fixed_bounce=False, film_step=None, stereo=None, stereo_mask=False, stereo_pair=False, offsets=None, beam=False, beam_audit=False, connections=False, fast_openings=False, room_bound=False, room_opaque=False, room_lean=False, room_compact=False, hit_audit=False, spatial=0, bins=False, overlap=False, wave=False, live=False, global_room=False, wide=False, tiles=None, workers=1024, worker_sweep=False):
    if (workers!=1024 or worker_sweep) and not tiles:
        raise ValueError("workers require a tile shader")
    if tiles is not None and (native_hd or tiles not in ("auto","persist","chunk","direct","warp","cluster","duo") or fast_openings is not True or
                              spatial or wave or bins or room_bound or live or global_room or wide):
        raise ValueError("invalid room tile profile")
    if wide and (global_room or fast_openings is not True or spatial or wave or bins or live):
        raise ValueError("wide room needs single opening samples")
    if global_room and (fast_openings is not True or spatial or wave or bins or room_bound or live):
        raise ValueError("global room needs single opening samples")
    if overlap and not spatial or wave and (spatial or bins or fast_openings is not True) or live and not (wave and paired):
        raise ValueError("invalid room wave or overlap options")
    if (spatial or bins) and fast_openings is not True:
        raise ValueError("spatial profiles require single openings")
    if room_compact and (room_lean or tiles!="warp"):
        raise ValueError("compact BLAS requires normal warp")
    if room_lean and tiles!="warp":
        raise ValueError("lean BLAS requires warp tickets")
    if (room_bound or room_opaque) and fast_openings is not True:
        raise ValueError("AS options require the single opening shader")
    profiles={True:"openingsfast", "side":"sideexit", "before":"openingscount", "after":"sidecount"}
    if fast_openings and fast_openings not in profiles:
        raise ValueError("unknown opening profile")
    if fast_openings and (api!='vulkan' or stereo is not False or not (still and panels and openings and offsets and ray_only) or fixed_primary or beam or connections):
        raise ValueError("fast openings require uncached Vulkan room path")
    if connections and (stereo is not False or not still or fixed_primary or beam or not offsets):
        raise ValueError("connections require uncached lateral room path")
    if beam_audit and (not beam or api!="dxr" or stereo_pair):
        raise ValueError("standalone DXR beam audit only")
    if beam and (stereo is not False or not still or fixed_primary or not offsets):
        raise ValueError("beam requires uncached lateral room path")
    if offsets is not None and (stereo is None or not len(offsets)):
        raise ValueError("offsets require a stereo profile")
    path_arg='='+','.join(map(str,offsets)) if offsets is not None else ''
    if (stereo_mask and (not stereo or api!="vulkan")) or (stereo_pair and (not (stereo or beam or connections) or api!="dxr")):
        raise ValueError("wrong stereo profile")
    if stereo is not None and (not still or film_step or fixed_mask or fixed_bounce or
            (api=='vulkan' and (not openings or stereo!=fixed_primary))):
        raise ValueError("stereo requires dedicated pinhole room profiles")
    folder = root/room
    if film_step is not None:
        if (not openings or fixed_mask or fixed_bounce or shared_query or not ray_only or
                repeats<2 or len(film_step)!=2 or (paired and not fixed_primary)):
            raise ValueError("film step requires an opening profile and a plain hit cache or retrace")
    if fixed_bounce:
        fixed_mask=True
    if fixed_mask:
        fixed_primary=True
    if fixed_primary and (not openings or not ray_only or film_pair or mode!='roomhq'):
        raise ValueError("fixed primary requires ray-only openings")
    if openings and (not panels or shared_query):
        raise ValueError("openings require a dedicated panel profile")
    if shared_query and not panels:
        raise ValueError("shared query requires the panel profile")
    if panels and (api!='vulkan' or not still):
        raise ValueError('panel culling requires Vulkan still mode')
    if still and (mode!='roomhq' or dxr_profile or (api=='vulkan' and variant not in ('roomtrim','roomprofile'))):
        raise ValueError('still requires room beauty and a matching reference')
    if dxr_profile and (api!='dxr' or mode!='roomhq'):
        raise ValueError('DXR room beauty only')
    if stats and (api!='vulkan' or paired):
        raise ValueError('standalone Vulkan statistics only')
    if film_pair and (not native_hd or not ray_only or mode!='roomhq' or repeats!=2):
        raise ValueError('film pair requires native HD full-ray 2 frames')
    if paired and (not ray_only or batches<2 or mode not in ('roomhq','quality32')):
        raise ValueError('paired timings require ray-only room batches')
    if (ray_only or batches!=1 or variant!='roomhq') and api!='vulkan':
        raise ValueError('ray-only is Vulkan specific')
    quality=mode=='quality32'
    key = f'{room}-{api}-{mode}' + ('-2spp' if film_pair else '-1spp' if native_hd else '')
    if quality:
        repeats=1 if api=='dxr' else 8
        mode='roomhq'
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        f = Path(tmp)/'color.pfm'
        cmd = command(api, Path('build-hybrid-preview-'+api), folder, f, '--local-scene')
        if api=='dxr':
            if quality:
                cmd[3]='8'
            cmd[5]='6' if quality else '3'
            if stereo is not None:
                cmd[0]=Path('build-stereo-dxr/Release/rt_dxr.exe')
            cmd += ['--roomstereo-pair' if stereo_pair else '--roomstereo' if stereo else '--roomstereo-ref' if stereo is False else '--roomstill' if still else '--roomprofile' if dxr_profile else '--'+mode,'--resident',str(repeats)]
            if beam:
                cmd[-3]='--roomstereo-audit' if beam_audit else '--roomstereo-beam-pair' if stereo_pair else '--roomstereo-beam'
            if connections=='terminal':
                cmd[-3]='--roomstereo-terminal-pair' if stereo_pair else '--roomstereo-terminal'
            elif connections:
                cmd[-3]='--roomstereo-connections-pair' if stereo_pair else '--roomstereo-connections'
            if path_arg:
                cmd[-3]+=path_arg
            metric = 'gpu_dispatch_ms'
        else:
            dense=variant in ('roomdense','roomlocal','roomauto','roomrapid','roomtrim','roomprofile')
            packed=dense or variant in ('roompacked','roomfast')
            if dense:
                cmd+=['--triangle-positions','vertex-buffer']
            if packed:
                if not ray_only or mode!='roomhq':
                    raise ValueError('packed shader requires full-ray room rendering')
                cmd+=['--packed-vertices']
            if paired:
                ref=variant if still else 'roomtrim' if variant=='roomprofile' else 'roomrapid' if variant=='roomtrim' else 'roomauto' if variant=='roomrapid' else 'roomdense' if dense else 'roompacked' if packed else 'roomprune' if variant=='roomtail' else 'roomhq'
                if shared_query:
                    ref='roompanels'
                if fixed_primary:
                    ref='roomtrim' if room=='bathroom' else 'roomopenings'
                if film_step is not None:
                    ref='filmtrace'
                if stereo or beam or connections or fast_openings:
                    ref='openingsfast' if fast_openings=='side' or room_bound else 'roomopenings'
                if spatial or bins or wave or global_room or wide or tiles:
                    ref='spatialroom' if spatial else 'openingsfast'
                if tiles in ("direct","warp","cluster","duo"):
                    ref="roompersist"
                cmd+=['--timing-reference',Path('build-hybrid-preview-vulkan/cuts')/(ref+'.spv')]
            if stats:
                cmd+=['--no-pipeline-cache','--executable-stats']
            if stream:
                cmd.append('--timing-stream')
            if probe_deep:
                cmd.append('--probe-deep-beauty')
            if batches>1:
                cmd+=['--timing-batches',str(batches)]
            if variant not in ('roomhq','roomstrip','roomprune','roomtail','roompacked','roomfast','roomdense','roomlocal','roomauto','roomrapid','roomtrim','roomprofile'):
                raise ValueError('unknown room shader')
            if panels:
                cmd.append('--fixed-primary' if fixed_primary else '--room-openings' if openings else '--room-panels')
            shader = ('roomstaticbounce' if fixed_bounce else 'roomstaticmask' if fixed_mask else 'roomstatichit' if fixed_primary else
                      'roomopenings' if openings else 'roomquery' if shared_query else
                      'roompanels' if panels else 'roomstill' if still else
                      variant if mode=='roomhq' else mode)
            if film_step is not None:
                shader='filmreuse' if fixed_primary else 'filmtrace'
                cmd+=['--film-step', *map(str,film_step)]
            if stereo is not None:
                cmd.append('--room-stereo'+path_arg)
                if stereo:
                    shader='stereomask' if stereo_mask else 'stereoreuse'
            if beam:
                cmd.append('--room-beam')
                shader='roombeam'
            if connections:
                cmd.append('--room-connections')
                shader='roomconnections'
            if fast_openings:
                shader=profiles[fast_openings]
                if tiles:
                    cmd+=["--room-tiles","--tile-workers",str(workers)]
                    if worker_sweep:
                        cmd.append("--tile-worker-sweep")
                    if tiles in ("direct","warp","cluster","duo"):
                        cmd.append("--"+tiles+"-tickets")
                        shader="roompersist"
                    else:
                        shader={"auto":"roomtiles","persist":"roompersist","chunk":"roomchunk"}[tiles]
                if wide:
                    cmd.append("--room-wide")
                    shader="roomwide"
                if global_room:
                    cmd.append("--room-global")
                    shader="roomglobal"
                if overlap:
                    cmd.append("--room-overlap")
                if wave:
                    shader="roomwave"
                if live:
                    cmd.append("--room-live-tune")
                if spatial:
                    shader="spatialbins" if bins else "spatialroom"
                    cmd+=["--room-spatial",str(spatial)]
                elif bins:
                    shader="directionbins"
                if room_bound:
                    cmd.append('--room-bound')
                if room_compact:
                    cmd.append("--room-compact")
                if room_lean:
                    cmd.append("--room-lean")
                if room_opaque:
                    cmd.append('--room-opaque')
            if hit_audit:
                if tiles!="warp" or paired:
                    raise ValueError("hit audit requires unpaired warp")
                shader="roomhits"
            cmd[7]=Path('build-hybrid-preview-vulkan/cuts')/(shader+'.spv')
            cmd[cmd.index('--area-samples')+1]='2'
            cmd[cmd.index('--indirect-bounces')+1]='4' if quality else '1'
            if quality or film_pair:
                cmd.append('--gpu-mean')
            if film_pair:
                cmd.append('--film-pair')
            cmd += ['--resident-frames',str(repeats),'--pipeline-setup','--direct-mode','full-ray','--mis','--shadow-segment','offset-origin']
            if ray_only:
                cmd.append('--ray-only')
            metric = 'workload_ms'
        text=material_scene(folder,native_hd)
        with tempfile.NamedTemporaryFile(mode='w',dir=folder,suffix='.rt',delete=False) as file:
            file.write(text)
        cmd[1]=file.name
        try:
            if trace is not None:
                return trace(cmd)
            start=time.perf_counter()
            p=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
            wall=time.perf_counter()-start
            (dest/(key+'.log')).write_text(p.stdout, encoding='utf8')
            if p.returncode:
                raise RuntimeError(p.stdout[-800:])
        finally:
            Path(file.name).unlink()
        ms=float(re.search(metric+r'=([0-9.]+)',p.stdout).group(1))
        if api=='dxr':
            samples=json.loads(Path(str(f)+'.json').read_text())['resident_ms']
            assert len(samples)==repeats
            ms=float(np.mean([x[0] for x in samples]))
        else:
            samples=[]
            if not quality and not film_pair:
                ms/=repeats
        im=read_pfm(f,dtype=np.float32)
        assert im.shape==((1080,1920,3) if native_hd else (2160,3840,3))
        digest=hashlib.sha256(im).hexdigest()
        if capture is not None:
            np.save(capture,im)
        if not native_hd:
            im=im.reshape(1080,2,1920,2,3).mean(axis=(1,3))
        Image.fromarray(display(im)).save(dest/(key+'.png'))
        row=dict(room=room,api=api,mode='quality32' if quality else mode,ms=ms,wall_s=wall,mean=float(im.mean()),
                 peak_rgb=float(im.max()),sha256=digest,repeats=repeats,dxr_samples=samples)
        if beam:
            m=re.search(r'beam_tiles=(\d+) beam_total=(\d+) beam_ms=([0-9.eE+-]+)',p.stdout)
            row.update(eligible=int(m[1]),total=int(m[2]),build_ms=float(m[3]))
        if connections:
            fields=['connection_walls','tubes','rejected_pairs','total_pairs','fully_blocked','connection_ms']
            for field in fields:
                value=re.search(field+r'=([0-9.eE+-]+)',p.stdout)[1]
                row[field]=float(value) if field=='connection_ms' else int(value)
        if stereo_pair:
            row['baseline']=json.loads(Path(str(f)+'.json').read_text())['baseline_ms']
        if api=='vulkan':
            if tiles:
                counts=re.search(r"wide_tiles=(\d+) persistent_tiles=(\d+) tickets=(\d+)",p.stdout)
                if not counts:
                    raise RuntimeError("missing GPU tile counters")
                w,t,j=map(int,counts.groups())
                expected=((2*im.shape[1]+31)//32)*((2*im.shape[0]+31)//32)
                if tiles in ("direct","warp","cluster","duo"):
                    height=4 if tiles!="direct" else 8
                    blocks=((2*im.shape[1]+7)//8)*((2*im.shape[0]+height-1)//height)
                    seed=min(8,blocks//workers)*workers if tiles=="cluster" else 0
                    expected_j=2*((blocks+1)//2+workers) if tiles=="duo" else blocks+workers-seed
                    if w or t or j!=expected_j:
                        raise RuntimeError(("direct coverage",w,t,j,blocks,workers))
                elif w+t!=expected or j!=16*t+workers*(4 if tiles=="chunk" else 1) or (tiles=="persist" and w):
                    raise RuntimeError(("tile coverage", w,t,j))
                storage=re.search(r'requested_as_bytes=(\d+)',p.stdout)
                if storage:
                    row.update(requested_as_bytes=int(storage[1]),as_ms=float(re.search(r'gpu_as_build_ms=([0-9.eE+-]+)',p.stdout)[1]))
                row.update(wide_tiles=w,persistent_tiles=t,tickets=j)
            if global_room:
                row["queue_bytes"]=int(re.search(r'global_room_bytes=(\d+)',p.stdout)[1])
            if spatial or bins or fast_openings is True:
                volume=re.search(r'overlap_volume=([-0-9.eE+]+)',p.stdout)
                if volume:
                    row["overlap_volume"]=float(volume[1])
                row["blas"]=int(re.search(r'blas_count=(\d+)',p.stdout)[1])
                row["sort_ms"]=float(re.search(r'spatial_ms=([0-9.eE+-]+)',p.stdout)[1]) if spatial else 0
                row["as_ms"]=float(re.search(r'gpu_as_build_ms=([0-9.eE+-]+)',p.stdout)[1])
            if room_bound or tiles in ("cluster","duo"):
                row['radius']=int(re.search(r'room_radius=(\d+)',p.stdout)[1])
                row['as_ms']=float(re.search(r'gpu_as_build_ms=([0-9.eE+-]+)',p.stdout)[1])
            if (stereo or beam or connections or fast_openings) and paired:
                row['order']=list(map(int,re.findall(r'reference_first=([01])',p.stdout)))
            if batches>1:
                times=[float(t)/(1 if quality or film_pair else repeats) for t in re.findall(r'batch_ms=([0-9.]+)',p.stdout)]
                if len(times)!=batches-1:
                    raise RuntimeError('incomplete GPU batch timings')
                row.update(batch_ms=times+[ms])
                if stream and stereo is not None:
                    views=[float(t) for t in re.findall(r'view_ms=([0-9.]+)',p.stdout)]
                    if len(views)!=(batches-1)*repeats or min(views)<=0:
                        raise RuntimeError("incomplete per-view timestamps")
                    row["view_ms"]=views
                if paired:
                    row['reference_ms']=[float(t)/(1 if quality or film_pair else repeats)
                                         for t in re.findall(r'reference_ms=([0-9.]+)',p.stdout)]
                    if live:
                        row["live"]=re.findall(r"live_mode=(\w+)",p.stdout)
                        if len(row["live"])!=batches-1 or row["live"].count("audit")!=len(row["reference_ms"]):
                            raise RuntimeError("incomplete live telemetry")
                    elif len(row['reference_ms'])!=batches-1:
                        raise RuntimeError('incomplete paired timings')
            if panels:
                info=re.search(r'room_panels=(\d+) panel_build_ms=([0-9.eE+-]+)',p.stdout)
                row.update(panels=int(info[1]),panel_build_ms=float(info[2]))
            if fixed_primary:
                row['primary_cache_bytes']=int(re.search(r'primary_cache_bytes=(\d+)',p.stdout)[1])
            if stats:
                row['stats']=[s for s in p.stdout.splitlines() if s.startswith(('stat ','representations=','executable='))]
            row['triangle_bytes']=int(re.search(r'triangle_metadata_bytes=(\d+)',p.stdout).group(1))
            row['vertex_bytes']=int(re.search(r'source_vertex_bytes=(\d+)',p.stdout).group(1))
            row['ray_only']=ray_only
            row['gbuffer_bytes']=int(re.search(r'gbuffer_device_bytes=(\d+)',p.stdout).group(1))
        return row, im


if __name__=='__main__':
    for room in rooms:
        if '--quality' in sys.argv:
            for api in ('dxr','vulkan'):
                row,_=native(room,api,'quality32',ray_only=api=='vulkan' and '--ray-only' in sys.argv)
                print(json.dumps(row),flush=True)
            continue
        ray_only='--ray-only' in sys.argv
        for api in [a for a in sys.argv[1:] if a!='--ray-only'] or (['vulkan'] if ray_only else ['dxr','vulkan']):
            for mode in modes:
                row, im = native(room,api,mode,ray_only=ray_only)
                if mode=='roomhq':
                    plain=im
                elif mode=='castref':
                    ref=im
                    row['shutter_mse']=float(np.mean((plain-ref)**2,dtype=np.float64))
                else:
                    diff=im-ref
                    row.update(mse=float(np.mean(diff**2,dtype=np.float64)),
                               peak=float(np.max(np.abs(diff))),
                               changed=int(np.count_nonzero(np.any(diff!=0,axis=2))))
                print(json.dumps(row),flush=True)
