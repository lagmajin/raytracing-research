"""DXR homogeneous fallback, grid parity and physical slab distances (issue 66)."""
import argparse
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from pfm import read_pfm


def check(exe, tmp):
    grid = tmp / "ones.raw"
    np.ones(33**3, dtype="<f4").tofile(grid)

    def render(scene, *args, spp=64, depth=2):
        out = tmp / "test.pfm"
        result = subprocess.run([exe, scene, out, str(spp), "341", str(depth), *args],
                                capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(result.stderr + result.stdout)
        meta = json.loads(out.with_suffix(".pfm.json").read_text())
        assert meta["homogeneous_medium"] == (not args)
        assert meta["grid"] == bool(args)
        print(meta["adapter"], meta["gpu_dispatch_ms"], "ms")
        return read_pfm(out)

    fog = ROOT / "scenes/fog.rt"
    a = render(fog, spp=16, depth=4)
    b = render(fog, "--density-grid", grid, "--grid-flat", spp=16, depth=4)
    print("scattering means and RMSE", a.mean(), b.mean(), np.mean((a-b)**2)**.5)
    assert a.mean() > 0 and abs(a.mean()/b.mean()-1) < .01
    scene = tmp / "slab.rt"
    # Require both the texture SRV and the medium SRV to contribute.
    color = np.array([.25, .5, .75], dtype="<f4")
    (tmp/"tint.pfm").write_bytes(b"PF\n1 1\n-1.0\n"+color.tobytes())
    (tmp/"card.mtlx").write_text('<materialx version="1.38"><constant name="white" type="color3">'
                                 '<input name="value" type="color3" value="1, 1, 1"/></constant></materialx>')
    scene.write_text("""size 16 16
camera 0 0 2 0 0 0 0 1 0 0.01
material card materialx card.mtlx white
albedo-map card tint.pfm
quad card -2 -2 0 4 0 0 0 4 0
medium 0.5 0 0 -3 -3 0 3 3 2
""")
    tinted = render(scene, spp=2)
    np.testing.assert_allclose(tinted, np.broadcast_to(color/math.e, tinted.shape), atol=2e-6)
    np.testing.assert_allclose(render(scene, "--density-grid", grid, spp=2), tinted, atol=2e-6)
    n = 1.333
    for angle in (0, 45, 70, 80):
        c = math.cos(math.radians(angle))
        u = math.sqrt(1-(1-c*c)/n**2)
        r = .5*(((c-n*u)/(c+n*u))**2+((n*c-u)/(n*c+u))**2)
        results = []
        for thickness in (.02, .002):
            scene.write_text(f"""size 32 32
camera {-math.sin(math.radians(angle))*.001} 0 {c*.001} 0 0 0 0 1 0 0.01
material interface glass 1 1 1 {n}
material red light 1 0 0
material green light 0 {n*n} 0
quad interface -1 -1 0 2 0 0 0 2 0
quad red -1 1 .002 2 0 0 0 -2 0
quad green -1 -1 {-thickness} 2 0 0 0 2 0
medium {3.44/thickness} 0 0 -1 -1 {-2*thickness} 1 1 0
""")
            image = render(scene)
            results.append(image.mean(axis=(0, 1)))
        reflected, transmitted, _ = results[-1]
        ratio = transmitted/(1-reflected)
        print(angle, results, "conditional T", ratio, math.exp(-3.44/u))
        assert abs(reflected-r) < .012
        np.testing.assert_allclose(results[0], results[1], atol=2e-6)
        np.testing.assert_allclose(ratio, math.exp(-3.44/u), rtol=.001)
        if angle == 45:
            dense = render(scene, "--density-grid", grid)
            np.testing.assert_allclose(image, dense, atol=2e-6)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exe", type=Path)
    with tempfile.TemporaryDirectory() as tmp:
        check(parser.parse_args().exe.resolve(), Path(tmp))
