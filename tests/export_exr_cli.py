"""Round-trip checks for tools/export_exr.py; exits 77 when Mitsuba/NumPy are absent."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

try:
    import mitsuba as mi
    import numpy as np
except ImportError:
    raise SystemExit(77)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from pfm import read_pfm
import export_exr


def write_pfm(path, values):
    values = np.asarray(values, dtype="<f4")
    h, w, c = values.shape
    assert c == 3
    path.write_bytes(f"PF\n{w} {h}\n-1.0\n".encode("ascii") + values[::-1].tobytes())


def run(*args):
    return subprocess.run([sys.executable, str(ROOT / "tools" / "export_exr.py"),
                           *map(str, args)], capture_output=True, text=True)


def main():
    if len(sys.argv) > 2:
        raise SystemExit("usage: export_exr_cli.py [path/to/rt_aov]")
    rt_aov_exe = Path(sys.argv[1]).resolve() if len(sys.argv) == 2 else None
    mi.set_variant("scalar_rgb")
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        beauty = np.array([
            [[-0.25, 0.5, 2.0], [0.1, 0.2, 0.3]],
            [[3.0, -1.0, 0.0], [0.4, 0.5, 0.6]],
        ], dtype=np.float32)
        prefix = root / "aov"
        write_pfm(root / "beauty.pfm", beauty)
        depth = np.zeros((2, 2, 3), dtype=np.float32)
        depth[0, 0] = 10
        depth[1, 0] = 20
        normal = np.arange(12, dtype=np.float32).reshape(2, 2, 3) / 10
        uv = np.arange(12, dtype=np.float32).reshape(2, 2, 3) / 20
        position = np.arange(12, dtype=np.float32).reshape(2, 2, 3) / 10 + 1
        geometric = np.arange(12, dtype=np.float32).reshape(2, 2, 3) / 20 + 2
        albedo = np.arange(12, dtype=np.float32).reshape(2, 2, 3) / 30 + 3
        aov_images = (("depth", depth), ("normal", normal), ("uv", uv), ("position", position),
                      ("geometric_normal", geometric), ("albedo", albedo))
        for name, data in aov_images:
            write_pfm(Path(str(prefix) + f".{name}.pfm"), data)
        primitive_ids = np.array([1, 0xFEDCBA98, 0xffffffff, 0], dtype="<u4")
        material_ids = np.array([0, 1, 0xffffffff, 1], dtype="<u4")
        Path(str(prefix) + ".primitive.u32le").write_bytes(primitive_ids.tobytes())
        Path(str(prefix) + ".material.u32le").write_bytes(material_ids.tobytes())
        Path(str(prefix) + ".json").write_text(json.dumps({
            "width": 2, "height": 2,
            "id_format": export_exr.ID_FORMAT, "miss_id": 0xffffffff,
            "primitive_count": 0xFEDCBA99, "material_count": 2, "materials": ["a", "b"],
            "files": {
                "material_id": "<prefix>.material.u32le",
                "primitive_id": "<prefix>.primitive.u32le",
                "depth": "<prefix>.depth.pfm",
                "normal": "<prefix>.normal.pfm",
                "uv": "<prefix>.uv.pfm",
                "position": "<prefix>.position.pfm",
                "geometric_normal": "<prefix>.geometric_normal.pfm",
                "albedo": "<prefix>.albedo.pfm",
            },
        }), encoding="utf-8")

        output = root / "combined.exr"
        result = run(root / "beauty.pfm", output, "--aov-prefix", prefix)
        assert result.returncode == 0, result.stderr
        saved = mi.Bitmap(str(output))
        assert np.array(saved).dtype == np.float32
        pixels = np.array(saved)
        layers = dict(saved.split())
        assert set(layers) == {"<root>", "normal", "uv", "position", "geometric_normal", "albedo",
                               "primitive_id", "material_id"}
        root_layer = np.array(layers["<root>"])
        normal_layer = np.array(layers["normal"])
        uv_layer = np.array(layers["uv"])
        position_layer = np.array(layers["position"])
        geometric_layer = np.array(layers["geometric_normal"])
        albedo_layer = np.array(layers["albedo"])
        assert root_layer.shape[2] == 4 and normal_layer.shape[2] == 3 and uv_layer.shape[2] == 2
        assert position_layer.shape[2] == geometric_layer.shape[2] == albedo_layer.shape[2] == 3
        assert np.asarray(layers["primitive_id"]).shape[2] == np.asarray(layers["material_id"]).shape[2] == 2
        np.testing.assert_array_equal(root_layer[..., :3], beauty)
        np.testing.assert_array_equal(root_layer[..., 3], depth[..., 0])
        np.testing.assert_array_equal(normal_layer, normal)
        np.testing.assert_array_equal(uv_layer, uv[..., :2])
        np.testing.assert_array_equal(position_layer, position)
        np.testing.assert_array_equal(geometric_layer, geometric)
        np.testing.assert_array_equal(albedo_layer, albedo)
        for key, expected_ids in (("primitive_id", primitive_ids), ("material_id", material_ids)):
            packed = np.array(layers[key])
            hi = packed[..., 0].astype(np.uint32)
            lo = packed[..., 1].astype(np.uint32)
            np.testing.assert_array_equal((hi << np.uint32(16)) | lo, expected_ids.reshape(2, 2))

        guide_prefix = root / "denoise"
        guide_albedo = np.full((2, 2, 3), 0.35, dtype=np.float32)
        guide_normal = np.zeros((2, 2, 3), dtype=np.float32)
        guide_normal[..., 2] = 1.0
        write_pfm(Path(str(guide_prefix) + ".albedo.pfm"), guide_albedo)
        write_pfm(Path(str(guide_prefix) + ".normal.pfm"), guide_normal)
        guide_exr = root / "denoise-guides.exr"
        guide_result = run(root / "beauty.pfm", guide_exr, "--denoise-prefix", guide_prefix)
        assert guide_result.returncode == 0, guide_result.stderr
        guide_layers = dict(mi.Bitmap(str(guide_exr)).split())
        assert set(guide_layers) == {"<root>", "albedo", "normal"}
        assert np.array(guide_layers["<root>"]).shape == (2, 2, 3)
        np.testing.assert_array_equal(np.array(guide_layers["albedo"]), guide_albedo)
        np.testing.assert_array_equal(np.array(guide_layers["normal"]), guide_normal)
        assert all(np.isfinite(np.array(layer)).all() for layer in guide_layers.values())

        saved_exr = output.read_bytes()
        refused = run(root / "beauty.pfm", output, "--aov-prefix", prefix)
        assert refused.returncode != 0 and "refusing to overwrite existing EXR output" in refused.stderr
        assert output.read_bytes() == saved_exr
        replace = run(root / "beauty.pfm", output, "--aov-prefix", prefix, "--overwrite")
        assert replace.returncode == 0, replace.stderr
        metadata_path = Path(str(prefix) + ".json")
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        bad_metadata = dict(metadata)
        bad_metadata["width"] = 2.0
        metadata_path.write_text(json.dumps(bad_metadata), encoding="utf-8")
        invalid_metadata_output = root / "invalid-metadata.exr"
        invalid_metadata = run(root / "beauty.pfm", invalid_metadata_output, "--aov-prefix", prefix)
        assert invalid_metadata.returncode != 0 and "must be JSON integers" in invalid_metadata.stderr
        assert not invalid_metadata_output.exists()
        metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
        wrong_channel = dict(metadata)
        wrong_channel["files"] = dict(metadata["files"])
        wrong_channel["files"]["normal"] = "<prefix>.depth.pfm"
        metadata_path.write_text(json.dumps(wrong_channel), encoding="utf-8")
        wrong_channel_output = root / "wrong-channel.exr"
        wrong_channel_result = run(root / "beauty.pfm", wrong_channel_output,
                                   "--aov-prefix", prefix)
        assert wrong_channel_result.returncode != 0 and "unexpected filename for normal" in wrong_channel_result.stderr
        assert not wrong_channel_output.exists()
        partial_base = dict(metadata)
        partial_base["files"] = dict(metadata["files"])
        partial_base["files"].pop("uv")
        metadata_path.write_text(json.dumps(partial_base), encoding="utf-8")
        partial_base_output = root / "partial-base.exr"
        partial_base_result = run(root / "beauty.pfm", partial_base_output,
                                  "--aov-prefix", prefix)
        assert partial_base_result.returncode != 0 and "incomplete depth/normal/uv" in partial_base_result.stderr
        assert not partial_base_output.exists()
        metadata_path.write_text(json.dumps(metadata), encoding="utf-8")

        # Historical five-entry metadata and metadata-less depth/normal/UV both remain valid.
        for legacy_name, include_metadata in (("legacy_meta", True), ("legacy_bare", False)):
            legacy_prefix = root / legacy_name
            for name, data in (("depth", depth), ("normal", normal), ("uv", uv)):
                write_pfm(Path(str(legacy_prefix) + f".{name}.pfm"), data)
            if include_metadata:
                # Complete but undeclared extra PFMs may be stale; this metadata
                # explicitly describes the historical five-entry output set.
                for name, data in (("position", position), ("geometric_normal", geometric),
                                   ("albedo", albedo)):
                    write_pfm(Path(str(legacy_prefix) + f".{name}.pfm"), data)
                Path(str(legacy_prefix) + ".json").write_text(json.dumps({
                    "width": 2, "height": 2,
                    "files": {
                        "depth": "<prefix>.depth.pfm",
                        "normal": "<prefix>.normal.pfm",
                        "uv": "<prefix>.uv.pfm",
                    },
                }), encoding="utf-8")
            legacy_exr = root / f"{legacy_name}.exr"
            legacy = run(root / "beauty.pfm", legacy_exr, "--aov-prefix", legacy_prefix)
            assert legacy.returncode == 0, legacy.stderr
            legacy_layers = dict(mi.Bitmap(str(legacy_exr)).split())
            assert set(legacy_layers) == {"<root>", "normal", "uv"}

        stale_partial_prefix = root / "legacy_meta"
        Path(str(stale_partial_prefix) + ".geometric_normal.pfm").unlink()
        Path(str(stale_partial_prefix) + ".albedo.pfm").unlink()
        stale_partial_output = root / "legacy_partial_stale.exr"
        stale_partial = run(root / "beauty.pfm", stale_partial_output,
                            "--aov-prefix", stale_partial_prefix)
        assert stale_partial.returncode == 0, stale_partial.stderr
        stale_partial_layers = dict(mi.Bitmap(str(stale_partial_output)).split())
        assert set(stale_partial_layers) == {"<root>", "normal", "uv"}

        partial_prefix = root / "partial"
        for name, data in (("depth", depth), ("normal", normal), ("uv", uv),
                           ("position", position), ("geometric_normal", geometric)):
            write_pfm(Path(str(partial_prefix) + f".{name}.pfm"), data)
        partial_result = run(root / "beauty.pfm", root / "partial.exr", "--aov-prefix", partial_prefix)
        assert partial_result.returncode != 0 and "must be supplied together" in partial_result.stderr

        mismatch_prefix = root / "mismatch"
        for name, data in aov_images:
            write_pfm(Path(str(mismatch_prefix) + f".{name}.pfm"),
                      np.zeros((1, 2, 3), dtype=np.float32) if name == "albedo" else data)
        mismatch_result = run(root / "beauty.pfm", root / "mismatch.exr", "--aov-prefix", mismatch_prefix)
        assert mismatch_result.returncode != 0 and "albedo AOV dimensions" in mismatch_result.stderr
        assert run(root / "missing.pfm", root / "missing.exr").returncode != 0
        broken = root / "broken.pfm"
        broken.write_bytes(b"PF\n2 2\n-1.0\nshort")
        assert run(broken, root / "broken.exr").returncode != 0

        # A failed encoder must not truncate an existing target or leave a partial EXR.
        atomic_input = root / "atomic-input.pfm"
        write_pfm(atomic_input, beauty)
        atomic_output = root / "atomic-output.exr"
        atomic_output.write_bytes(b"preserve existing EXR")
        saved_target = atomic_output.read_bytes()
        real_mi = export_exr.mi

        class FakeBitmap:
            class PixelFormat:
                MultiChannel = object()

            class FileFormat:
                OpenEXR = object()

            def __init__(self, *_args, **_kwargs):
                pass

            def write(self, path, _format):
                Path(path).write_bytes(b"partial EXR data")
                raise OSError("simulated encoder failure")

        class FakeMi:
            Bitmap = FakeBitmap
            set_variant = staticmethod(lambda _variant: None)

        export_exr.mi = FakeMi
        try:
            try:
                export_exr.export(atomic_input, atomic_output, overwrite=True)
            except OSError as exc:
                assert "simulated encoder failure" in str(exc)
            else:
                raise AssertionError("simulated encoder failure was not propagated")
        finally:
            export_exr.mi = real_mi
        assert atomic_output.read_bytes() == saved_target
        assert not list(root.glob(".atomic-output.*.exr"))
        if rt_aov_exe is not None:
            real_prefix = root / "real" / "solids"
            subprocess.run([str(rt_aov_exe), str(ROOT / "scenes" / "solids.rt"), str(real_prefix)],
                           check=True, capture_output=True, text=True)
            real_metadata = json.loads(Path(str(real_prefix) + ".json").read_text(encoding="utf-8"))
            h, w = real_metadata["height"], real_metadata["width"]
            real_beauty = root / "real-beauty.pfm"
            write_pfm(real_beauty, np.zeros((h, w, 3), dtype=np.float32))
            real_exr = root / "real.exr"
            real_result = run(real_beauty, real_exr, "--aov-prefix", real_prefix)
            assert real_result.returncode == 0, real_result.stderr
            real_layers = dict(mi.Bitmap(str(real_exr)).split())
            expected_layers = {"depth": "<root>", "normal": "normal", "uv": "uv",
                               "position": "position", "geometric_normal": "geometric_normal",
                               "albedo": "albedo"}
            assert set(real_layers) == {"<root>", "normal", "uv", "position", "geometric_normal", "albedo",
                                        "primitive_id", "material_id"}
            for name, layer_name in expected_layers.items():
                actual = np.array(real_layers[layer_name])
                expected = read_pfm(Path(str(real_prefix) + f".{name}.pfm"), dtype=np.float32)
                if name == "depth":
                    actual, expected = actual[..., 3:4], expected[..., :1]
                elif name == "uv":
                    actual, expected = actual[..., :2], expected[..., :2]
                np.testing.assert_array_equal(actual, expected)
    print("export_exr CLI passed: axes, values, legacy inputs, and incomplete/mismatched-set checks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
