"""Check Sobol prefix normalization and malformed budget rejection."""
from pathlib import Path
from tempfile import TemporaryDirectory
from reference import read_pfm
import numpy as np
import subprocess

with TemporaryDirectory() as temp:
    root = Path(temp)
    scene = root / "mirror.rt"
    scene.write_text("""size 16 16
camera 0 0 1  0 0 0  0 1 0  48
material mirror1 mirror 0.8 0.8 0.8
material lamp light 2 1 1
quad mirror1 -4 -4 0  8 0 0  0 8 0
quad lamp -0.7 -0.7 2  0 1.4 0  1.4 0 0
""")
    img = root / "test.pfm"
    raw = root / "budget"
    for device in ("rt_render", "rt_dxr"):
        def render(n, *extra, reject=False):
            cmd = ["build/"+device, scene, img, str(n), "945", "4",
                   "--camera-sobol", "--path-sobol", *extra]
            result = subprocess.run(cmd, capture_output=True)
            if reject:
                assert result.returncode and reject in result.stderr, result.stderr
                return
            assert result.returncode == 0, result.stderr
            return read_pfm(img)
        # Every primary ray hits the mirror. Only the tail emits.
        fixed = render(4)
        assert fixed.min() == 0 and fixed.max() > 0
        half = render(8, "--prefix-depth", "1")
        np.testing.assert_allclose(fixed, half, atol=1e-6)
        # Splitting after the emitter must preserve all eight samples.
        full = render(8)
        assert np.any(fixed != full)
        np.testing.assert_allclose(full, render(8, "--prefix-depth", "2"), atol=1e-6)
        flags = ("--guard-cv","--sample-budget",raw)
        for values in ([8]*255,[8]*257,[0,16]+[8]*254,[4]*256):
            raw.write_bytes(bytes(values))
            render(8,*flags,reject=b"budget")
        raw.write_bytes(bytes([4,12]*128))
        adaptive = render(8,*flags,"--prefix-depth","1")
        for x,n in enumerate((2,6)):
            np.testing.assert_allclose(adaptive[:,x::2], render(n)[:,x::2], atol=1e-6)
        render(7,"--prefix-depth","2",reject=b"prefix")
        render(17,"--digit-shift",reject=b"16 spp")
        render(8,"--strata-shadow",reject=b"positive")
        raw.write_bytes(bytes([17,15]*128))
        render(16,*flags,"--digit-shift",reject=b"16 spp")
        if device=="rt_dxr":
            render(8,"--sample-lanes","4","--shadow-roulette","0.1",reject=b"sample lanes")
            split=render(8,"--sample-lanes","4","--prefix-depth","1")
            np.testing.assert_allclose(fixed,split,atol=1e-6)
        print(device,"passed")
