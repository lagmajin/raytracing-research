"""Small deterministic tests for display and transport separation."""
import json
from pathlib import Path
import tempfile

import numpy as np
from PIL import Image

from bedroom_photometry import XYZ, analyze, display, edge, read_pfm, save_pfm
from benchmark_bedroom_budgets import compare


from bedroom_emitter_sweep import variant, measure
from indirect_tiles import allocate, single_pilot


def check(folder):
    scene = folder/"test.rt"
    scene.write_text("material a light 2 4 6\nmaterial b light 1 2 3\nobj a mesh.obj\n")
    assert variant(scene, "a", .5).splitlines() == [
        "material a light 1.0 2.0 3.0", "material b light 1 2 3",
        "obj a " + (folder/"mesh.obj").resolve().as_posix()]
    try:
        variant(scene, "missing", 0)
    except ValueError:
        pass
    else:
        raise AssertionError("missing emitter accepted")
    assert np.isclose(measure(np.ones((2, 2, 3)), (0, 0, 2, 2)), 1.)
    image = np.zeros((40, 48, 3))
    assert np.all(allocate(image, image) == 2)
    assert np.all(single_pilot(image) == 2)
    contrast = np.ones_like(image)
    contrast[:8, :16] = 0
    contrast[8:16, :16] = 2
    single = single_pilot(contrast)
    assert single.shape == (3, 3) and single.mean() == 2 and single[0, 0] > 2
    assert np.array_equal(single, single_pilot(contrast*10))
    pilot = image.copy()
    pilot[:16, :16] = 2
    budget = allocate(image, pilot)
    assert budget.shape == (3, 3) and budget.mean() == 2 and budget[0, 0] == 4
    image[:, 24:] = [1., .5, .25]
    assert edge(image[..., 0], (0, 0, 48, 40), "x")["position"] == 23.5
    assert edge(image[..., 0], (0, 0, 48, 40), "y")["position"] is None
    assert compare(image, image)["rgb_rmse"] == 0
    hdr = image * 2
    stats = compare(hdr, image)
    assert stats["bright_fraction"] == .5 and stats["bright_mse_share"] == 1
    assert stats["other_rmse"] == 0 and stats["bright_rmse"] > 0
    blocked = image.copy()
    blocked[:16, :16] += .1
    error = compare(image, blocked)
    assert error["boundary_mae"] > 0 and error["interior_mae"] == 0
    save_pfm(folder/"transport.pfm", image)
    save_pfm(folder/"final.pfm", image*.5)
    Image.fromarray(display(image*.5)).save(folder/"final.png")
    (folder/"settings.json").write_text(json.dumps(
        dict(order=["reinhard"], highlight_rolloff=False)))
    result = analyze(folder, folder/"test", (0, 0, 48, 40), "x")
    xyz = read_pfm(folder/"test"/"transport-xyz.pfm")
    np.testing.assert_allclose(xyz, image@XYZ.T, rtol=1e-6)
    assert result["levels"]["camera"]["mean"] == result["levels"]["transport"]["mean"]*.5
    assert result["png_max_error"] == 0
    Image.fromarray(display(image)).save(folder/"final.png")
    try:
        analyze(folder, folder/"stale", None, "y")
    except ValueError as error:
        assert "reconstruction" in str(error)
    else:
        raise AssertionError("mismatched display image accepted")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp))
