"""Measure resident MIS scratch and optional full-ray G-buffer elimination."""
import argparse
import hashlib
import json
from pathlib import Path
import statistics
import subprocess

from room_shutter import native, rooms, root

work = Path('out/compactroom')
work.mkdir(parents=True, exist_ok=True)


def cpu(before, after):
    for room in rooms:
        expected = None
        for mode, exe in [('after',after), ('before',before), ('before',before), ('after',after)]:
            image = work / f'{room}-run.pfm'
            subprocess.run([exe,root/room/(room+'.rt'),image,'1','42','4',
                            '--light-sampling','spatial','--avx2','--resident','3','--workers','8'],
                           check=True, stdout=subprocess.DEVNULL)
            digest = hashlib.sha256(image.read_bytes()).hexdigest()
            if expected is None:
                expected = digest
            if digest != expected:
                raise ValueError('CPU PFM mismatch')
            dump_cpu(room,mode,Path(str(image)+'.json'),digest)


def dump_cpu(room,mode,path,digest):
    rec = json.loads(path.read_text())
    print(json.dumps(dict(room=room,mode=mode,sha256=digest,
                          **{key: rec[key] for key in ('resident_ms','light_weight_evaluations',
                               'primary_rays','bounce_rays','shadow_rays')})),flush=True)


def vulkan():
    for room in rooms:
        for mode in ('roomhq','quality32'):
            expected = None
            for compact in (False,True,True,False):
                row,_ = native(room,'vulkan',mode,repeats=12,ray_only=compact)
                if expected is None:
                    expected = row['sha256']
                if row['sha256'] != expected:
                    raise ValueError(f'Vulkan linear HDR mismatch in {room} {mode}')
                print(json.dumps(row),flush=True)


def report():
    rows = {}
    for api in ('cpu','vk'):
        data = [json.loads(s) for s in (work/(api+'.jsonl')).read_text(encoding='utf-8-sig').splitlines()]
        rows[api] = data
        for room in rooms:
            for mode in (('roomhq','quality32') if api=='vk' else ('spatial',)):
                selected = [r for r in data if r['room']==room and (api=='cpu' or r['mode']==mode)]
                if len(selected)!=4 or len({r['sha256'] for r in selected})!=1:
                    raise ValueError('incomplete comparison or differing linear images')
                stats = []
                for compact in (False,True):
                    runs = [r for r in selected if r.get('ray_only',r['mode']=='after')==compact]
                    assert len(runs)==2
                    if api=='cpu':
                        ms = [m for r in runs for m in r['resident_ms']]
                        assert len(ms)==6
                    else:
                        ms = [r['ms'] for r in runs]
                    stats.append(statistics.mean(ms))
                print(room,mode,*[round(m,3) for m in stats],round(100*(1-stats[1]/stats[0]),2))
    Path('docs/measurements/compact-room.json').write_text(json.dumps(rows,indent=2)+'\n')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('task',choices=('cpu','vk','report'))
    parser.add_argument('--before',type=Path,default=work/'before.exe')
    parser.add_argument('--after',type=Path,default=work/'after.exe')
    args=parser.parse_args()
    if args.task=='cpu':
        cpu(args.before,args.after)
    elif args.task=='vk':
        vulkan()
    else:
        report()
