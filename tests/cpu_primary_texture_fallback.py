"""Check center-raster parity for global albedo, opacity fallback, and glTF maps."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))
from image_to_pfm import write_pfm
from pfm import read_pfm
from gltf_to_rt_cli import make_data, make_document


def render_pair(exe, root, name, text, depth=2):
    scene = root / f"{name}.rt"
    scene.write_text(text, encoding="utf-8")
    outputs = {}
    for mode, option in (("reference", "--camera-center"),
                         ("raster", "--camera-center-raster")):
        out = root / f"{name}-{mode}.pfm"
        guide = root / f"{name}-{mode}-guide"
        result = subprocess.run(
            [str(exe), str(scene), str(out), "1", "41", str(depth), option,
             "--denoise-aov", str(guide)], capture_output=True, text=True)
        if result.returncode:
            raise AssertionError(f"{name} {mode}: {result.stdout}\n{result.stderr}")
        outputs[mode] = {
            "beauty": read_pfm(out),
            "albedo": read_pfm(Path(str(guide) + ".albedo.pfm")),
            "normal": read_pfm(Path(str(guide) + ".normal.pfm")),
            "metadata": json.loads(Path(str(out) + ".json").read_text(encoding="utf-8")),
        }
    for channel in ("beauty", "albedo", "normal"):
        np.testing.assert_array_equal(outputs["reference"][channel], outputs["raster"][channel],
                                      err_msg=f"{name} {channel}")
    metadata = outputs["raster"]["metadata"]
    assert metadata["cpu_primary_raster_used"] is True, name
    print(f"{name}: candidate_tests={metadata['cpu_primary_primitive_tests']} "
          f"bvh_fallbacks={metadata['cpu_primary_bvh_fallbacks']}; beauty/albedo/normal exact")
    return outputs


def write_rgb(path, image):
    write_pfm(path, np.asarray(image, dtype=np.float64), "PF", True)


def main():
    exe = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(prefix="cpu-primary-material-") as temp:
        root = Path(temp)

        # A scene-level albedo map is applied by the ordinary hit/shading path.
        albedo = np.empty((4, 4, 3), dtype=np.float64)
        palette = np.asarray(((.9, .1, .1), (.1, .9, .1), (.1, .1, .9), (.9, .9, .1)))
        for y in range(4):
            for x in range(4):
                albedo[y, x] = palette[(x + y) % len(palette)]
        write_rgb(root / "global.pfm", albedo)
        global_scene = """size 32 32
camera 0 0 4 0 0 0 0 1 0 45
material paint diffuse 1 1 1
albedo-map global.pfm
quad paint -1 -1 0 2 0 0 0 2 0
"""
        global_pair = render_pair(exe, root, "global-albedo", global_scene)
        assert len(np.unique(np.round(global_pair["reference"]["albedo"].reshape(-1, 3), 3), axis=0)) > 2

        # MaterialX constants make foreground/backface identity visible in beauty PFM.
        (root / "materials.mtlx").write_text("""<materialx>
<constant name="front"><input name="value" type="color3" value="0.9,0.1,0.1"/></constant>
<constant name="middle"><input name="value" type="color3" value="0.1,0.1,0.9"/></constant>
<constant name="back"><input name="value" type="color3" value="0.1,0.8,0.2"/></constant>
</materialx>
""", encoding="utf-8")

        # The tiny UV scale keeps each surface sample on a known texel center.
        for alpha in (.349, .350, .351):
            opacity = np.ones((4, 8, 3), dtype=np.float64)
            opacity[:, :3, :] = alpha
            write_rgb(root / f"opacity-{alpha:.3f}.pfm", opacity)
            scene = f"""size 32 32
camera 0 0 4 0 0 0 0 1 0 45
material front materialx materials.mtlx front
material back materialx materials.mtlx back
uv-transform front .0001 .0001 .18745 .37495
uv-transform back .0001 .0001 .68745 .37495
opacity-map opacity-{alpha:.3f}.pfm
quad back -1 -1 0 2 0 0 0 2 0
quad front -1 -1 1 2 0 0 0 2 0
"""
            pair = render_pair(exe, root, f"opacity-{alpha:.3f}", scene)
            fallbacks = pair["raster"]["metadata"]["cpu_primary_bvh_fallbacks"]
            center = pair["reference"]["beauty"][16, 16]
            if alpha <= .350:
                assert fallbacks > 100, (alpha, fallbacks)
                np.testing.assert_allclose(center, (.1, .8, .2), atol=1e-6)
            else:
                np.testing.assert_allclose(center, (.9, .1, .1), atol=1e-6)
        # 0.350 is stored as float32 below the double threshold and is transparent.

        opacity = np.ones((4, 16, 3), dtype=np.float64)
        opacity[:, :3, :] = .2
        opacity[:, 4:7, :] = .1
        write_rgb(root / "opacity-layers.pfm", opacity)
        layers = """size 32 32
camera 0 0 4 0 0 0 0 1 0 45
material front materialx materials.mtlx front
material middle materialx materials.mtlx middle
material back materialx materials.mtlx back
uv-transform front .0001 .0001 .0937 .37495
uv-transform middle .0001 .0001 .3437 .37495
uv-transform back .0001 .0001 .5937 .37495
opacity-map opacity-layers.pfm
quad back -1 -1 0 2 0 0 0 2 0
quad middle -1 -1 .5 2 0 0 0 2 0
quad front -1 -1 1 2 0 0 0 2 0
"""
        layered = render_pair(exe, root, "opacity-layers", layers)
        assert layered["raster"]["metadata"]["cpu_primary_bvh_fallbacks"] > 100
        np.testing.assert_allclose(layered["reference"]["beauty"][16, 16], (.1, .8, .2), atol=1e-6)

        # Recreate the glTF converter parity case: smooth normals, UV transform,
        # textured metallic base color, and a separate tangent-space normal map.
        data = bytearray(make_data())
        for i, normal in enumerate(((-.35, 0, .937), (.35, 0, .937), (0, .35, .937))):
            struct.pack_into("<3f", data, i * 32 + 12, *normal)
        (root / "mesh.bin").write_bytes(data)
        doc = make_document(bytes(data))
        material = doc["materials"][0]["pbrMetallicRoughness"]
        material.update(metallicFactor=1, roughnessFactor=.32,
                        baseColorTexture={"index": 0, "extensions": {
                            "KHR_texture_transform": {"scale": [1.5, .75], "offset": [.1, .2]}}})
        texture = Image.new("RGB", (4, 4))
        texture.putdata([((240, 40, 20), (20, 220, 50), (30, 50, 230), (230, 210, 30))[(x + y) % 4]
                         for y in range(4) for x in range(4)])
        texture.save(root / "base-color.png")
        doc["textures"] = [{"source": 0}]
        doc["images"] = [{"uri": "base-color.png"}]
        (root / "input.gltf").write_text(json.dumps(doc), encoding="utf-8")
        converted = root / "imported"
        result = subprocess.run([sys.executable, str(ROOT / "tools" / "gltf_to_rt.py"),
                                 str(root / "input.gltf"), str(converted), "--pbr-approx"],
                                capture_output=True, text=True)
        if result.returncode:
            raise AssertionError(result.stderr)
        y, x = np.mgrid[:4, :4]
        normal = np.stack((.5 + .12 * np.sin((x + y) * 1.2),
                           .5 + .1 * np.cos((2 * y - x) * .9),
                           .92 - .02 * ((x + y) % 3)), axis=2)
        write_rgb(root / "tangent-normal.pfm", normal)
        gltf_scene = """size 64 64
camera 0 0 4 0 0 0 0 1 0 45
include imported/scene.rt
normal-map tangent-normal.pfm
material lamp light 12 12 12
quad lamp 2.5 -1 1 0 2 0 2 0 0
"""
        gltf = render_pair(exe, root, "gltf-material-maps", gltf_scene, depth=3)
        assert len(np.unique(np.round(gltf["reference"]["albedo"].reshape(-1, 3), 3), axis=0)) > 100
        assert gltf["raster"]["metadata"]["cpu_primary_bvh_fallbacks"] == 0
        no_normal = render_pair(exe, root, "gltf-without-normal-map", gltf_scene.replace(
            "normal-map tangent-normal.pfm\n", ""), depth=3)
        normal_change = np.max(np.abs(gltf["reference"]["normal"] - no_normal["reference"]["normal"]))
        assert normal_change > .01, normal_change

    print("CPU center-raster parity passed: global albedo, alpha fallback/layers, and glTF material maps.")


if __name__ == "__main__":
    main()
