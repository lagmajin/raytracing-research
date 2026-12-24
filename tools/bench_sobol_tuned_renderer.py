import hashlib
import json
from pathlib import Path
import random
import statistics
import subprocess

root = Path('out/sobol-tuned-renderer')
root.mkdir(parents=True, exist_ok=True)
order = random.Random(734)
results = []
for scene in ('cornell', 'rough', 'many_lights'):
    for spp in (1, 8, 64):
        for workers in (1, 4):
            rounds, expected = [], None
            for trial in range(5):
                modes = ['old', 'tuned']
                order.shuffle(modes)
                row = {}
                for mode in modes:
                    exe = ('out/sobol-tuned-baseline-build/rt_render.exe' if mode == 'old'
                           else 'build-x64/rt_render.exe')
                    path = root / 'frame.pfm'
                    subprocess.run([exe, f'scenes/{scene}.rt', str(path), str(spp), '6201',
                                    '6', '--workers', str(workers), '--camera-sobol',
                                    '--path-sobol-packet'], check=True, stdout=subprocess.DEVNULL)
                    stats = json.loads(Path(str(path) + '.json').read_text())
                    if not stats['sobol_packet']:
                        raise RuntimeError('AVX2 packet fallback')
                    digest = hashlib.sha256(path.read_bytes()).hexdigest()
                    if expected is None:
                        expected = digest
                    if digest != expected:
                        raise ValueError('Image mismatch')
                    row[mode] = stats['render_ms']
                rounds.append(row)
            results.append(dict(scene=scene, spp=spp, workers=workers, rounds=rounds))
            a, b = (statistics.median(r[k] for r in rounds) for k in ('old', 'tuned'))
            print(scene, spp, workers, round(a, 3), round(b, 3), round(b/a, 3), flush=True)
Path('docs/measurements/sobol-tuned-renderer.json').write_text(
    json.dumps(results, indent=2) + '\n', encoding='utf-8')
