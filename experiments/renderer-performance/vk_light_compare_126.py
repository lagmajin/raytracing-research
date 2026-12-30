"""Compare Vulkan Kitchen light proposals after the light-index fix."""
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from pfm import read_pfm

scene = ROOT / 'out/interiors/kitchen/small.rt'
build = ROOT / 'build-hybrid-preview-vulkan'
out = ROOT / 'out'
exe = build / 'Release/rt_nri_vk_gbuffer_probe.exe'
vert = build / 'nri-shaders/nri_gbuffer.vert.spv'
frag = build / 'nri-shaders/nri_gbuffer.frag.spv'
reference = read_pfm(out / 'vk-ref126-fixed.pfm').astype(np.float64)

invariants = '--invariants' in sys.argv
for seed in ((11, 37) if invariants else (11, 23, 37)):
    order = ('policy', 'learned1', 'learned4') if seed != 23 else ('learned4', 'learned1', 'policy')
    if invariants:
        order = ('policy', 'edges') if seed == 11 else ('edges', 'policy')
    hashes = {}
    for index, mode in enumerate(order + order[::-1]):
        shader = out / f'vk126-{mode}-{seed}.spv'
        image = out / f'vk126-{mode}-{seed}.pfm'
        flags = ['-DRT_TRANSPORT_POLICY=1', f'-DRT_AREA_TEST_SEED={seed}']
        if mode == 'edges':
            flags.append('-DRT_AREA_INVARIANTS=1')
        elif mode != 'policy':
            flags += ['-DRT_LEARNED_LIGHT_TREE=1', f'-DRT_SECONDARY_LIGHT_SAMPLES={mode[-1]}']
        subprocess.run(['glslangValidator', '-V', '--target-env', 'vulkan1.2', '-S', 'comp',
                        *flags, str(ROOT / 'shaders/nri_hybrid_direct_shadow.comp'), '-o', str(shader)],
                       check=True, stdout=subprocess.DEVNULL)
        result = subprocess.run([str(exe), str(scene), str(vert), str(frag), '--position-mode', 'ray-plane',
                                 '--allow-ambiguous-edges', '--direct-shadow', str(shader), str(image),
                                 '--no-visibility', '--direct-mode', 'full-ray', '--mis', '--area-samples', '16',
                                 '--indirect-bounces', '2', '--indirect-samples', '16',
                                 '--timing-batches', '17' if invariants else '1'],
                                cwd=ROOT, capture_output=True, text=True, check=True)
        times = re.search(r'gpu_workload mode=full-ray workload_ms=([\d.]+)', result.stdout)
        if not times:
            raise RuntimeError('missing GPU timestamp')
        pixels = read_pfm(image).astype(np.float64)
        if pixels.shape != reference.shape or not np.isfinite(pixels).all():
            raise ValueError('invalid PFM')
        difference = pixels-reference
        batches = [float(x) for x in re.findall(r'resident_batch=\d+ batch_ms=([\d.]+)', result.stdout)]
        if invariants and len(batches) != 16:
            raise RuntimeError(result.stdout[-1500:])
        digest = hashlib.sha256(image.read_bytes()).hexdigest()
        if hashes.setdefault('policy' if invariants else mode, digest) != digest:
            raise ValueError(f'PFM mismatch at seed {seed}, mode {mode}')
        print(json.dumps(dict(index=index, batches=batches, sha256=digest,
                              seed=seed, mode=mode, gpu_ms=float(times.group(1)),
                              mse=float(np.mean(difference*difference)),
                              max_abs=float(np.max(np.abs(difference))),
                              bias=float(np.mean(difference)))), flush=True)
