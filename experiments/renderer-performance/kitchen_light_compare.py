"""Compare existing DXR light selection on a resident Kitchen render."""
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from statistics import median

exe, scene = sys.argv[1:3]
with tempfile.TemporaryDirectory() as tmp:
    image = Path(tmp) / 'render.pfm'
    for seed in (101, 202, 303):
        for mode in (('uniform', 'tree', 'tree', 'uniform') if seed != 202
                     else ('tree', 'uniform', 'uniform', 'tree')):
            subprocess.run([exe, scene, str(image), '32', str(seed), '6',
                            '--compact-mesh', '--no-stats', '--resident', '17',
                            '--light-sampling', mode], check=True, stdout=subprocess.DEVNULL)
            metadata = json.loads(image.with_suffix('.pfm.json').read_text())
            samples = [sample[0] for sample in metadata['resident_ms'][2:]]
            if len(samples) != 15:
                raise ValueError('unexpected sample count')
            print(json.dumps(dict(seed=seed, mode=mode, dispatch_ms=samples,
                                  median=median(samples),
                                  sha256=hashlib.sha256(image.read_bytes()).hexdigest(),
                                  as_ms=metadata['gpu_as_build_ms'])), flush=True)
