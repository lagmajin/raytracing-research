"""Cross-process cloth cache and sparse page regression checks."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from test_felt import SCENE


def check(renderer, folder):
    cache = folder/"cache"
    env = dict(os.environ, RT_CLOTH_CACHE=str(cache))
    src, out = folder/"cloth.rt", folder/"cloth.pfm"
    slab = SCENE.split("material black")[0].format(style="felt-walk")
    # Exercise the last record of one page and first record of the next.
    slab = slab.replace("quad sheet", "material dummy diffuse .1 .1 .1\n" +
                        "".join(f"quad dummy {i+1} 1 -2 .1 0 0 0 .1 0\n" for i in range(255)) +
                        "object sheetA\nquad sheet")
    slab += """object sheetA
quad sheet -.1 .1 -.01 .2 0 0 0 -.2 0
material rear light 40 40 40
quad rear -.01 -.01 -.05 .02 0 0 0 .02 0
cloth-rear-bounds on
"""

    def run(scene, hit):
        src.write_text(scene)
        subprocess.run([renderer, src, out, "64", "42", "2"], env=env, check=True,
                       stdout=subprocess.DEVNULL)
        meta = json.loads(out.with_suffix(".pfm.json").read_text())
        assert meta["cloth_rear_cache_hit"] is hit
        return out.read_bytes(), meta["bounce_rays"]

    cold = run(slab, False)
    assert cold == run(slab, True)
    payload, = cache.glob("*/bounds.bin")
    assert cold[0] == run(slab.replace("bounds on", "bounds off"), False)[0]
    run(slab.replace("camera 0", "camera .001"), True)
    shifted = slab.replace("-.01 .2", "-.001 .2")
    assert run(shifted, False)[0] != cold[0]
    separated = slab.replace("object sheetA", "object sheetB", 1)
    assert run(separated, False)[0] != cold[0]
    assert run(separated, True)[0] == run(separated.replace("bounds on", "bounds off"), False)[0]
    data = bytearray(payload.read_bytes())
    data[-9] ^= 1
    payload.write_bytes(data)
    assert run(slab, False) == cold
    assert payload.read_bytes() == data
    print(renderer, "cloth cache passed")


if __name__ == "__main__":
    for renderer in sys.argv[1:]:
        with tempfile.TemporaryDirectory() as tmp:
            check(renderer, Path(tmp))
