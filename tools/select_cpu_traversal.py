"""Measure two exact CPU traversal settings and recommend one for a scene.

The selector is opt-in: it never changes renderer defaults or the input scene.
It includes acceleration build time and rejects candidates whose images differ.
"""
import argparse
import hashlib
import json
import math
import platform
from pathlib import Path
import statistics
import subprocess
import tempfile


METHODS = {'default': [], 'single8': ['--single8', '--interval8', '--guard-faces']}


def render(exe, scene, output, spp, seed, depth, workers, repeats, flags, common, separate):
    command = [str(exe), str(scene), str(output), str(spp), str(seed), str(depth),
               '--workers', str(workers), *common, *flags]
    samples=[]; builds=[]; hashes=[]; meta={}
    for index in range(repeats if separate else 1):
        current=output.with_name(output.stem+f'-{index}.pfm') if separate else output
        cmd=command.copy(); cmd[2]=str(current)
        if not separate: cmd+=['--resident',str(repeats)]
        process = subprocess.run(cmd, capture_output=True, text=True)
        if process.returncode: raise ValueError(f"renderer failed: {process.stderr.strip()}")
        meta=json.loads(Path(str(current)+'.json').read_text(encoding='utf-8'))
        builds.append(meta['build_ms'])
        hashes.append(hashlib.sha256(current.read_bytes()).hexdigest())
        samples.extend([meta['render_ms']] if separate else meta['resident_ms'])
    if len(samples) != repeats or any(not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0 for v in samples):
        raise ValueError('renderer returned invalid resident timings')
    if any(not isinstance(build,(int,float)) or not math.isfinite(build) or build<0 for build in builds):
        raise ValueError('renderer returned invalid build time')
    if len(set(hashes))!=1: raise ValueError('repeated same-seed renders produced different images')
    build=statistics.median(builds)
    return {'build_ms': build, 'render_ms': statistics.median(samples),
            'resident_ms': samples, 'sha256': hashes[0],
            'bvh_active_bytes': meta.get('bvh_active_bytes'),
            'build_scratch_bytes': meta.get('build_scratch_bytes')}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scene', type=Path)
    parser.add_argument('--renderer', type=Path, required=True)
    parser.add_argument('--spp', type=int, default=4)
    parser.add_argument('--depth', type=int, default=5)
    parser.add_argument('--workers', type=int, default=1)
    parser.add_argument('--env-nee', action='store_true', help='compare with HDR environment importance sampling')
    parser.add_argument('--env-uniform-share', type=float, help='uniform fraction for --env-nee')
    parser.add_argument('--camera',choices=('legacy','iid','strata','sobol'),default='legacy')
    parser.add_argument('--light-sampling',choices=('uniform','power','spatial'),default='uniform')
    parser.add_argument('--repeats', type=int, default=3)
    parser.add_argument('--seeds', type=int, nargs='+', default=[1709, 1877, 2027])
    parser.add_argument('--frames-per-build', type=int, default=1,
                        help='number of comparable frames amortizing one build')
    parser.add_argument('--minimum-gain', type=float, default=.05,
                        help='required paired median improvement; default 0.05')
    parser.add_argument('--output', type=Path, help='new JSON path; existing files are never overwritten')
    args = parser.parse_args()
    if (args.spp < 1 or not 1 <= args.depth <= 1024 or args.workers < 1 or
            not 1 <= args.repeats <= 100 or not 1 <= len(args.seeds) <= 100 or
            len(set(args.seeds)) != len(args.seeds) or args.frames_per_build < 1 or
            not math.isfinite(args.minimum_gain) or not 0 <= args.minimum_gain < 1):
        parser.error('invalid spp, depth, workers, repeats, seeds, frames or gain')
    if args.output and args.output.exists():
        parser.error('output already exists')
    if args.env_uniform_share is not None and (not args.env_nee or not math.isfinite(args.env_uniform_share) or not 1e-6<=args.env_uniform_share<=1):
        parser.error('--env-uniform-share needs --env-nee and a value in [1e-6,1]')
    exe, scene = args.renderer.resolve(strict=True), args.scene.resolve(strict=True)
    common=(['--env-nee'] if args.env_nee else [])
    if args.env_uniform_share is not None: common+=['--env-uniform-share',str(args.env_uniform_share)]
    if args.camera!='legacy': common+=['--camera-'+args.camera]
    if args.light_sampling!='uniform': common+=['--light-sampling',args.light_sampling]
    rows = []
    with tempfile.TemporaryDirectory(prefix='rt-traversal-') as temp:
        temp = Path(temp)
        for n, seed in enumerate(args.seeds):
            measurements = {}
            order = ['default', 'single8'] if n % 2 == 0 else ['single8', 'default']
            for name in order:
                measurements[name] = render(exe, scene, temp / f'{n}-{name}.pfm',
                                            args.spp, seed, args.depth, args.workers,
                                            args.repeats, METHODS[name], common, args.env_nee)
            equal = measurements['default']['sha256'] == measurements['single8']['sha256']
            base = measurements['default']['build_ms'] + args.frames_per_build * measurements['default']['render_ms']
            fast = measurements['single8']['build_ms'] + args.frames_per_build * measurements['single8']['render_ms']
            gain = (base - fast) / base if base > 0 else 0
            rows.append({'seed': seed, 'order': order, 'images_equal': equal,
                         'default': measurements['default'], 'single8': measurements['single8'],
                         'paired_gain': gain})
    median_gain = statistics.median(row['paired_gain'] for row in rows)
    selected = 'single8' if all(row['images_equal'] for row in rows) and median_gain >= args.minimum_gain else 'default'
    report = {'scene': str(scene), 'scene_sha256': hashlib.sha256(scene.read_bytes()).hexdigest(),
              'renderer': str(exe), 'renderer_sha256': hashlib.sha256(exe.read_bytes()).hexdigest(),
              'platform': platform.platform(), 'spp': args.spp, 'depth': args.depth,
              'workers': args.workers, 'frames_per_build': args.frames_per_build,
              'common_flags': common, 'timing_mode': 'separate_processes' if args.env_nee else 'resident',
              'minimum_gain': args.minimum_gain, 'paired_median_gain': median_gain,
              'selected': selected, 'flags': METHODS[selected], 'measurements': rows,
              'note': 'Pilot costs exclude scene loading, output I/O and this calibration; included assets are not fingerprinted. Results are scene and machine specific.'}
    text = json.dumps(report, indent=2, allow_nan=False) + '\n'
    if args.output:
        with args.output.open('x', encoding='utf-8') as stream:
            stream.write(text)
    print(text, end='')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        raise SystemExit(f'select_cpu_traversal: {exc}')
