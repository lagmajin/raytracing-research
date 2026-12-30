"""Compare resident CLAS kernels. Supply a pre-fix executable for scratch scaling."""
import argparse
import json
from pathlib import Path
import dxr_resident as bench

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--before', type=Path)
    parser.add_argument('--blocks', type=int, default=3)
    opts = parser.parse_args()
    if opts.blocks < 1:
        parser.error('Expected at least one block')
    bench.root = Path('out/dxr-scratch')
    bench.root.mkdir(exist_ok=True)
    common = ['--sphere-grid','128','64','--move-spheres','0.00390625']
    tr = ['--translate-partitions','--object-positions']
    current = bench.exe
    report = {}
    for label in ['tiled','dynamic','kitchen']:
        scene = Path('out/interiors/kitchen/kitchen.rt' if label=='kitchen' else f'out/dxr-combo/{label}.rt')
        ref = bench.read_pfm(Path(f'out/dxr-combo/{label}-clas.pfm'))
        report[label] = []
        def test(mode, flags, phase):
            row = bench.measure(scene, [] if label=='kitchen' else common, mode, flags, phase, ref)
            if row['changed']:
                raise ValueError((label,mode,row['changed']))
            report[label].append(row)
            (bench.root/'results.json').write_text(json.dumps(report,indent=2)+'\n')
        if label=='tiled':
            for name, binary in [('before',opts.before),('after',current)]:
                if not binary:
                    continue
                bench.exe = binary
                for bench.frames in [2,8,16,32]:
                    test(name,tr,'scale')
            assert max(r['mib'] for r in report[label] if r['mode']=='after') < report[label][-4]['mib']+2
            bench.frames = 16
        if label=='kitchen':
            modes = {'base':[], 'tri':['--clas-triangles'], 'wave':['--wave-stats'],
                     'tri-wave':['--clas-triangles','--wave-stats']}
        else:
            modes = {'base':[], 'pos':['--object-positions'], 'tr-pos':tr,
                     'tr-wave':tr+['--wave-stats']}
        for i in range(opts.blocks):
            for name in (reversed(modes) if i%2 else modes):
                test(name,modes[name],i)

if __name__=='__main__':
    main()
