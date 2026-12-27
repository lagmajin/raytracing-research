"""Integration test for tools/progressive.py; pass build/rt_render.exe first."""
import json
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

try:
    import numpy as np
except ImportError:
    raise SystemExit(77)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from merge_films import merge
from pfm import read_pfm
import progressive


def command(exe, scene, output, batches, *extra):
    return [sys.executable, str(ROOT / "tools" / "progressive.py"), str(scene),
            "--exe", str(exe), "--output-dir", str(output), "--batches", str(batches),
            "--spp", "1", "--seed", "511", "--depth", "2", *extra]


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: progressive_cli.py path/to/rt_render.exe")
    exe = Path(sys.argv[1]).resolve()
    if not exe.is_file():
        raise SystemExit(f"renderer not found: {exe}")
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        collision_dir = root / "preview-collision"
        collision_dir.mkdir()
        collision_preview = collision_dir / "preview.pfm"
        collision_preview.write_bytes(b"user data")
        accumulator = progressive.merge_films.WeightedAccumulator()
        accumulator.add(np.ones((1, 1, 3), dtype=np.float64), 1)
        try:
            progressive.refresh_preview(collision_dir,
                                       {"preview_sha256": None, "completed": []}, accumulator)
            raise AssertionError("untracked preview was overwritten")
        except ValueError:
            pass
        assert collision_preview.read_bytes() == b"user data"

        no_op_dir = root / "no-op-preview"
        no_op_dir.mkdir()
        no_op_manifest = {"preview_sha256": None}
        progressive.refresh_preview(no_op_dir, no_op_manifest, accumulator)
        before_no_op = (no_op_dir / "preview.pfm").read_bytes()
        original_write_pfm = progressive.merge_films.write_pfm
        def unexpected_preview_write(*_args, **_kwargs):
            raise AssertionError("unchanged preview should not be rewritten")
        progressive.merge_films.write_pfm = unexpected_preview_write
        try:
            progressive.refresh_preview(no_op_dir, no_op_manifest, accumulator)
        finally:
            progressive.merge_films.write_pfm = original_write_pfm
        assert (no_op_dir / "preview.pfm").read_bytes() == before_no_op

        broken_link_dir = root / "broken-preview-link"
        broken_link_dir.mkdir()
        broken_link = broken_link_dir / "preview.pfm"
        try:
            broken_link.symlink_to(broken_link_dir / "missing.pfm")
        except (OSError, NotImplementedError):
            pass  # Symlink creation may be unavailable on Windows.
        else:
            try:
                progressive.refresh_preview(broken_link_dir,
                                            {"preview_sha256": None}, accumulator)
                raise AssertionError("dangling preview symlink was replaced")
            except ValueError:
                pass
            assert broken_link.is_symlink()

        hardlink_dir = root / "hardlink-preview"
        hardlink_dir.mkdir()
        external = hardlink_dir / "other-name.pfm"
        progressive.merge_films.write_pfm(external, np.ones((1, 1, 3), dtype=np.float64))
        linked_preview = hardlink_dir / "preview.pfm"
        try:
            os.link(external, linked_preview)
        except OSError:
            pass  # Hard-link creation may be unavailable under a restricted filesystem.
        else:
            old_hash = hashlib.sha256(external.read_bytes()).hexdigest()
            hardlink_acc = progressive.merge_films.WeightedAccumulator()
            hardlink_acc.add(np.full((1, 1, 3), 2.0, dtype=np.float64), 1)
            progressive.refresh_preview(hardlink_dir,
                                       {"preview_sha256": old_hash, "completed": []}, hardlink_acc)
            np.testing.assert_array_equal(read_pfm(external), 1.0)
            np.testing.assert_array_equal(read_pfm(linked_preview), 2.0)
        scene, asset = root / "small.rt", root / "mesh.obj"
        original = ("size 8 8\ncamera 0 0 3 0 0 0 0 1 0 40\n"
                    "material white diffuse 0.8 0.8 0.8\nobj white mesh.obj\n")
        scene.write_text(original, encoding="ascii")
        asset.write_text("v -1 -1 0\nv 1 -1 0\nv 0 1 0\nf 1 2 3\n", encoding="ascii")
        fake_dxr = root / "rt_dxr.exe"
        fake_dxr.write_bytes(b"renderer")
        shader = root / "pathtrace.dxil"
        shader.write_bytes(b"shader-a")
        before_shader_change = progressive.config_for(scene, fake_dxr,
                                                       {"spp": 1, "seed": 1, "depth": 2})
        assert list(before_shader_change["renderer_assets"]) == [str(shader.resolve())]
        shader.write_bytes(b"shader-b")
        after_shader_change = progressive.config_for(scene, fake_dxr,
                                                      {"spp": 1, "seed": 1, "depth": 2})
        assert before_shader_change != after_shader_change
        assert progressive.selected_dxr_shader(scene) == "pathtrace.dxil"
        checker_shader = root / "pathtrace.dxil.checker"
        checker_shader.write_bytes(b"checker")
        envmap = root / "environment.pfm"
        envmap.write_bytes(b"PF\n1 1\n-1\n" + bytes(12))
        textured_scene = root / "textured.rt"
        textured_scene.write_text(original + "envmap environment.pfm\n", encoding="ascii")
        textured_config = progressive.config_for(textured_scene, fake_dxr,
                                                   {"spp": 1, "seed": 1, "depth": 2})
        assert str(checker_shader.resolve()) in textured_config["renderer_assets"]
        alpha_map = root / "alpha.pfm"
        alpha_map.write_bytes(b"Pf\n1 1\n-1\n" + bytes(4))
        alpha_shader = root / "pathtrace_alpha.dxil"
        alpha_shader.write_bytes(b"alpha shader a")
        alpha_scene = root / "alpha.rt"
        alpha_scene.write_text(original + "opacity-map alpha.pfm\n", encoding="ascii")
        alpha_config = progressive.config_for(alpha_scene, fake_dxr,
                                               {"spp": 1, "seed": 1, "depth": 2})
        assert list(alpha_config["renderer_assets"]) == [str(alpha_shader.resolve())]
        alpha_shader.write_bytes(b"alpha shader b")
        changed_alpha = progressive.config_for(alpha_scene, fake_dxr,
                                                {"spp": 1, "seed": 1, "depth": 2})
        assert changed_alpha != alpha_config
        try:
            progressive.verify_manifest(root, {"config": alpha_config, "completed": []}, changed_alpha, 1)
            raise AssertionError("changed alpha shader should reject resume")
        except ValueError as exc:
            assert "changed since the saved run" in str(exc)
        alpha_checker_shader = root / "pathtrace_alpha.dxil.checker"
        alpha_checker_shader.write_bytes(b"combined shader a")
        alpha_combined_scene = root / "alpha-combined.rt"
        alpha_combined_scene.write_text(original + "envmap environment.pfm\nopacity-map alpha.pfm\n", encoding="ascii")
        combined_config = progressive.config_for(alpha_combined_scene, fake_dxr,
                                                  {"spp": 1, "seed": 1, "depth": 2})
        assert list(combined_config["renderer_assets"]) == [str(alpha_checker_shader.resolve())]
        alpha_checker_shader.write_bytes(b"combined shader b")
        assert progressive.config_for(alpha_combined_scene, fake_dxr,
                                      {"spp": 1, "seed": 1, "depth": 2}) != combined_config
        normal_obj = root / "normal.obj"
        normal_obj.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\n"
                              "vn 0 0 1\nf 1//1 2//1 3//1\n", encoding="ascii")
        normal_scene = root / "normal.rt"
        normal_scene.write_text(original.replace("mesh.obj", "normal.obj"), encoding="ascii")
        assert progressive.selected_dxr_shader(normal_scene) == "pathtrace.dxil.checker"
        normal_alpha = root / "normal-alpha.rt"
        normal_alpha.write_text(normal_scene.read_text(encoding="ascii") + "opacity-map alpha.pfm\n", encoding="ascii")
        assert progressive.selected_dxr_shader(normal_alpha) == "pathtrace_alpha.dxil"
        degenerate_obj = root / "degenerate.obj"
        degenerate_obj.write_text("v 0 0 0\nv 1 0 0\nv 2 0 0\n"
                                  "vn 0 0 1\nf 1//1 2//1 3//1\n", encoding="ascii")
        degenerate_scene = root / "degenerate.rt"
        degenerate_scene.write_text(original.replace("mesh.obj", "degenerate.obj"), encoding="ascii")
        assert progressive.selected_dxr_shader(degenerate_scene) == "pathtrace.dxil"
        volume_shader = root / "volume.dxil"
        volume_shader.write_bytes(b"volume")
        volume_scene = root / "volume.rt"
        volume_scene.write_text(original + "medium 0.1 0.2 0 -1 -1 -1 1 1 1\n", encoding="ascii")
        volume_config = progressive.config_for(volume_scene, fake_dxr,
                                                {"spp": 1, "seed": 1, "depth": 2})
        assert str(volume_shader.resolve()) in volume_config["renderer_assets"]

        include_dir = root / "include-case"
        nested_dir = include_dir / "nested"
        nested_dir.mkdir(parents=True)
        include_local_map = include_dir / "local.pfm"
        include_root_map = include_dir / "root-map.pfm"
        include_env = nested_dir / "env.pfm"
        for path in (include_local_map, include_root_map, include_env):
            path.write_bytes(b"PF\n1 1\n-1\n" + bytes(12))
        shared_scene = include_dir / "shared.rt"
        shared_scene.write_text("material included diffuse 0.5 0.5 0.5\n"
                                "albedo-map included local.pfm\n"
                                "include nested/env.rt\n", encoding="ascii")
        nested_scene = nested_dir / "env.rt"
        nested_scene.write_text("envmap env.pfm\n", encoding="ascii")
        include_root = include_dir / "root.rt"
        include_root.write_text("size 8 8\ncamera 0 0 3 0 0 0 0 1 0 40\n"
                                "include shared.rt\nalbedo-map included root-map.pfm\n"
                                "sphere included 0 0 0 1\n", encoding="ascii")
        include_config = progressive.config_for(include_root, fake_dxr,
                                                {"spp": 1, "seed": 1, "depth": 2})
        include_files = include_config["assets"]
        assert str(include_root.resolve()) in include_files
        assert str(shared_scene.resolve()) in include_files
        assert str(nested_scene.resolve()) in include_files
        assert str(include_local_map.resolve()) in include_files
        assert str(include_root_map.resolve()) in include_files
        assert str(include_env.resolve()) in include_files
        assert include_config["renderer_assets"] == {str(checker_shader.resolve()):
                                                       progressive.sha256(checker_shader)}
        include_output = root / "include-resume-output"
        include_output.mkdir()
        include_local_map.write_bytes(b"PF\n1 1\n-1\n" + bytes([255]) + bytes(11))
        changed_include_config = progressive.config_for(
            include_root, fake_dxr, {"spp": 1, "seed": 1, "depth": 2})
        assert changed_include_config != include_config
        try:
            progressive.verify_manifest(include_output,
                                        {"config": include_config, "completed": []},
                                        changed_include_config, 1)
            raise AssertionError("include asset change should reject resume")
        except ValueError as exc:
            assert "changed since the saved run" in str(exc)

        cycle_a, cycle_b = include_dir / "cycle-a.rt", include_dir / "cycle-b.rt"
        cycle_a.write_text("include cycle-b.rt\n", encoding="ascii")
        cycle_b.write_text("include cycle-a.rt\n", encoding="ascii")
        try:
            progressive.referenced_assets(cycle_a)
            raise AssertionError("include cycle should be rejected")
        except ValueError as exc:
            assert "cyclic scene include" in str(exc)

        deep_dir = include_dir / "depth"
        deep_dir.mkdir()
        for index in range(64):
            target = f"include {index + 1:02d}.rt\n" if index < 63 else "# leaf\n"
            (deep_dir / f"{index:02d}.rt").write_text(target, encoding="ascii")
        assert len(progressive.referenced_assets(deep_dir / "00.rt")) == 64
        (deep_dir / "63.rt").write_text("include 64.rt\n", encoding="ascii")
        (deep_dir / "64.rt").write_text("# too deep\n", encoding="ascii")
        try:
            progressive.referenced_assets(deep_dir / "00.rt")
            raise AssertionError("include nesting above the renderer limit should fail")
        except ValueError as exc:
            assert "64 open files" in str(exc)

        output = root / "progress"
        first = subprocess.run(command(exe, scene, output, 1), capture_output=True, text=True)
        assert first.returncode == 0, first.stdout + first.stderr
        assert (output / "part_0000.pfm").is_file() and (output / "preview.pfm").is_file()
        assert np.isfinite(read_pfm(output / "preview.pfm")).all()

        # Relative assets are part of the resume fingerprint.
        asset.write_text("v -1 -1 0\nv 1 -1 0\nv 0 1 0\n", encoding="ascii")
        changed = subprocess.run(command(exe, scene, output, 2, "--resume"),
                                 capture_output=True, text=True)
        assert changed.returncode != 0
        asset.write_text("v -1 -1 0\nv 1 -1 0\nv 0 1 0\nf 1 2 3\n", encoding="ascii")

        continued = subprocess.run(command(exe, scene, output, 2, "--resume"),
                                   capture_output=True, text=True)
        assert continued.returncode == 0, continued.stdout + continued.stderr
        manifest = json.loads((output / ".progressive.json").read_text(encoding="utf-8"))
        assert "camera_sampler" not in manifest["config"]  # Legacy IID manifest shape stays unchanged.
        assert [entry["seed"] for entry in manifest["completed"]] == [511, 512]
        expected = root / "expected.pfm"
        merge([output / "part_0000.pfm", output / "part_0001.pfm"], [1, 1], expected)
        np.testing.assert_allclose(read_pfm(output / "preview.pfm"), read_pfm(expected), rtol=0, atol=0)
        # Simulate a stop after staging the complete preview but before atomic replacement.
        previous_preview = root / "previous-preview.pfm"
        merge([output / "part_0000.pfm"], [1], previous_preview)
        manifest["preview_sha256"] = hashlib.sha256(previous_preview.read_bytes()).hexdigest()
        (output / "preview.pfm").write_bytes(previous_preview.read_bytes())
        staged_preview = output / ".preview-interrupted.tmp.pfm"
        staged_preview.write_bytes(expected.read_bytes())
        (output / ".progressive.json").write_text(json.dumps(manifest), encoding="utf-8")
        repaired = subprocess.run(command(exe, scene, output, 2, "--resume"),
                                  capture_output=True, text=True)
        assert repaired.returncode == 0, repaired.stdout + repaired.stderr
        repaired_manifest = json.loads((output / ".progressive.json").read_text(encoding="utf-8"))
        assert repaired_manifest["preview_sha256"] == hashlib.sha256(
            (output / "preview.pfm").read_bytes()).hexdigest()
        # Also accept a stop after replacement but before the manifest hash commit.
        repaired_manifest["preview_sha256"] = hashlib.sha256(previous_preview.read_bytes()).hexdigest()
        (output / ".progressive.json").write_text(json.dumps(repaired_manifest), encoding="utf-8")
        repaired_again = subprocess.run(command(exe, scene, output, 2, "--resume"),
                                        capture_output=True, text=True)
        assert repaired_again.returncode == 0, repaired_again.stdout + repaired_again.stderr
        assert scene.read_text(encoding="ascii") == original

        settings = subprocess.run(command(exe, scene, output, 2, "--resume", "--depth", "3"),
                                  capture_output=True, text=True)
        assert settings.returncode != 0
        preview_path = output / "preview.pfm"
        saved_preview = preview_path.read_bytes()
        preview_path.write_bytes(saved_preview[:-1] + bytes([saved_preview[-1] ^ 1]))
        changed_preview = subprocess.run(command(exe, scene, output, 2, "--resume"),
                                         capture_output=True, text=True)
        assert changed_preview.returncode != 0
        preview_path.write_bytes(saved_preview)
        part = output / "part_0000.pfm"
        part.write_bytes(part.read_bytes()[:-1] + b"x")
        tampered = subprocess.run(command(exe, scene, output, 2, "--resume"),
                                  capture_output=True, text=True)
        assert tampered.returncode != 0

        occupied = root / "occupied"
        occupied.mkdir()
        (occupied / "user.txt").write_text("keep", encoding="ascii")
        refusal = subprocess.run(command(exe, scene, occupied, 1), capture_output=True, text=True)
        assert refusal.returncode != 0 and (occupied / "user.txt").read_text() == "keep"

        def shared_command(output, batches, sampler, *extra):
            return command(exe, scene, output, batches, "--camera-sampler", sampler, *extra)

        shared_split = root / "shared-split"
        first_shared = subprocess.run(shared_command(shared_split, 1, "shared-jitter"),
                                      capture_output=True, text=True)
        assert first_shared.returncode == 0, first_shared.stdout + first_shared.stderr
        shared_manifest = json.loads((shared_split / ".progressive.json").read_text(encoding="utf-8"))
        assert shared_manifest["config"]["camera_sampler"] == "shared-jitter"
        assert [entry["seed"] for entry in shared_manifest["completed"]] == [511]
        continued_shared = subprocess.run(shared_command(shared_split, 3, "shared-jitter", "--resume"),
                                          capture_output=True, text=True)
        assert continued_shared.returncode == 0, continued_shared.stdout + continued_shared.stderr
        shared_manifest = json.loads((shared_split / ".progressive.json").read_text(encoding="utf-8"))
        assert [entry["seed"] for entry in shared_manifest["completed"]] == [511, 512, 513]

        shared_all = root / "shared-all"
        all_shared = subprocess.run(shared_command(shared_all, 3, "shared-jitter"),
                                    capture_output=True, text=True)
        assert all_shared.returncode == 0, all_shared.stdout + all_shared.stderr
        assert (shared_split / "preview.pfm").read_bytes() == (shared_all / "preview.pfm").read_bytes()

        raster_all = root / "shared-raster-all"
        all_raster = subprocess.run(shared_command(raster_all, 3, "shared-jitter-raster"),
                                    capture_output=True, text=True)
        assert all_raster.returncode == 0, all_raster.stdout + all_raster.stderr
        raster_manifest = json.loads((raster_all / ".progressive.json").read_text(encoding="utf-8"))
        raster_sidecar = json.loads((raster_all / (raster_manifest["completed"][0]["part"]
                                                  + ".json")).read_text(encoding="utf-8"))
        assert raster_sidecar["cpu_primary_raster_used"] is True
        np.testing.assert_array_equal(read_pfm(raster_all / "preview.pfm"),
                                      read_pfm(shared_all / "preview.pfm"))

        sobol_split = root / "sobol-split"
        sobol_first = subprocess.run(shared_command(sobol_split, 1, "shared-sobol"),
                                     capture_output=True, text=True)
        assert sobol_first.returncode == 0, sobol_first.stdout + sobol_first.stderr
        sobol_resume = subprocess.run(shared_command(sobol_split, 8, "shared-sobol", "--resume"),
                                      capture_output=True, text=True)
        assert sobol_resume.returncode == 0, sobol_resume.stdout + sobol_resume.stderr
        sobol_manifest = json.loads((sobol_split / ".progressive.json").read_text(encoding="utf-8"))
        assert [entry["camera_sequence_index"] for entry in sobol_manifest["completed"]] == list(range(8))
        assert [entry["camera_sequence_key"] for entry in sobol_manifest["completed"]] == [511] * 8
        sobol_points = [tuple(json.loads((sobol_split / entry["part"]).with_suffix(".pfm.json")
                                   .read_text(encoding="utf-8"))["camera_jitter"])
                        for entry in sobol_manifest["completed"]]
        assert len(set(sobol_points)) == 8
        sobol_all = root / "sobol-all"
        all_sobol = subprocess.run(shared_command(sobol_all, 8, "shared-sobol"),
                                   capture_output=True, text=True)
        assert all_sobol.returncode == 0, all_sobol.stdout + all_sobol.stderr
        assert (sobol_split / "preview.pfm").read_bytes() == (sobol_all / "preview.pfm").read_bytes()

        sobol_raster = root / "sobol-raster"
        all_sobol_raster = subprocess.run(shared_command(sobol_raster, 8, "shared-sobol-raster"),
                                          capture_output=True, text=True)
        assert all_sobol_raster.returncode == 0, all_sobol_raster.stdout + all_sobol_raster.stderr
        np.testing.assert_array_equal(read_pfm(sobol_raster / "preview.pfm"),
                                      read_pfm(sobol_all / "preview.pfm"))
        changed_sobol_key = subprocess.run(shared_command(sobol_split, 8, "shared-sobol", "--resume",
                                                          "--seed", "512"),
                                           capture_output=True, text=True)
        assert changed_sobol_key.returncode != 0

        batch_split = root / "sobol-batch-split"
        first_batch_chunk = subprocess.run(shared_command(batch_split, 5, "shared-sobol-batch",
                                                           "--chunk-size", "4"),
                                           capture_output=True, text=True)
        assert first_batch_chunk.returncode == 0, first_batch_chunk.stdout + first_batch_chunk.stderr
        batch_resume = subprocess.run(shared_command(batch_split, 11, "shared-sobol-batch",
                                                      "--chunk-size", "4", "--resume"),
                                      capture_output=True, text=True)
        assert batch_resume.returncode == 0, batch_resume.stdout + batch_resume.stderr
        batch_manifest = json.loads((batch_split / ".progressive.json").read_text(encoding="utf-8"))
        batch_entries = batch_manifest["completed"]
        assert [(entry["index"], entry["spp"]) for entry in batch_entries] == [(0, 4), (4, 1), (5, 4), (9, 2)]
        assert [entry["camera_sequence_index"] for entry in batch_entries] == [0, 4, 5, 9]
        assert [entry["camera_sequence_count"] for entry in batch_entries] == [4, 1, 4, 2]
        assert [entry["camera_sequence_key"] for entry in batch_entries] == [511] * 4
        expanded_indices = [index for entry in batch_entries
                            for index in range(entry["camera_sequence_index"],
                                               entry["camera_sequence_index"] + entry["camera_sequence_count"])]
        assert expanded_indices == list(range(11))
        batch_all = root / "sobol-batch-all"
        all_batch = subprocess.run(shared_command(batch_all, 11, "shared-sobol-batch",
                                                   "--chunk-size", "4"),
                                   capture_output=True, text=True)
        assert all_batch.returncode == 0, all_batch.stdout + all_batch.stderr
        batch_difference = np.abs(read_pfm(batch_split / "preview.pfm") -
                                  read_pfm(batch_all / "preview.pfm"))
        assert float(batch_difference.max(initial=0.0)) <= 1e-6
        sobol_all11 = root / "sobol-all-11"
        all_sobol11 = subprocess.run(shared_command(sobol_all11, 11, "shared-sobol"),
                                     capture_output=True, text=True)
        assert all_sobol11.returncode == 0, all_sobol11.stdout + all_sobol11.stderr
        independent_difference = np.abs(read_pfm(batch_split / "preview.pfm") -
                                        read_pfm(sobol_all11 / "preview.pfm"))
        assert float(independent_difference.max(initial=0.0)) <= 1e-6
        print(f"sobol-batch max_abs: regrouped={float(batch_difference.max(initial=0.0)):.9g} "
              f"vs-independent-1spp={float(independent_difference.max(initial=0.0)):.9g}")
        changed_batch_sampler = subprocess.run(shared_command(batch_split, 11, "shared-sobol", "--resume"),
                                               capture_output=True, text=True)
        assert changed_batch_sampler.returncode != 0

        raster_batch_split = root / "sobol-raster-batch-split"
        first_raster_chunk = subprocess.run(shared_command(raster_batch_split, 3, "shared-sobol-raster-batch",
                                                            "--chunk-size", "2"),
                                            capture_output=True, text=True)
        assert first_raster_chunk.returncode == 0, first_raster_chunk.stdout + first_raster_chunk.stderr
        raster_batch_resume = subprocess.run(shared_command(raster_batch_split, 5, "shared-sobol-raster-batch",
                                                             "--chunk-size", "2", "--resume"),
                                             capture_output=True, text=True)
        assert raster_batch_resume.returncode == 0, raster_batch_resume.stdout + raster_batch_resume.stderr
        raster_batch_manifest = json.loads((raster_batch_split / ".progressive.json").read_text(encoding="utf-8"))
        raster_batch_entries = raster_batch_manifest["completed"]
        assert [(entry["index"], entry["spp"]) for entry in raster_batch_entries] == [(0, 2), (2, 1), (3, 2)]
        for entry in raster_batch_entries:
            info = json.loads((raster_batch_split / (entry["part"] + ".json")).read_text(encoding="utf-8"))
            assert info["camera_sampler"] == "shared-sobol-raster-batch"
            assert info["cpu_primary_raster_requested"] is True
            assert info["cpu_primary_raster_used"] is True
        raster_batch_bvh = root / "sobol-batch-bvh-5"
        raster_batch_bvh_result = subprocess.run(shared_command(raster_batch_bvh, 5, "shared-sobol-batch",
                                                                 "--chunk-size", "2"),
                                                 capture_output=True, text=True)
        assert raster_batch_bvh_result.returncode == 0, raster_batch_bvh_result.stdout + raster_batch_bvh_result.stderr
        np.testing.assert_array_equal(read_pfm(raster_batch_split / "preview.pfm"),
                                      read_pfm(raster_batch_bvh / "preview.pfm"))
        raster_batch_independent = root / "sobol-raster-independent-5"
        raster_batch_independent_result = subprocess.run(shared_command(raster_batch_independent, 5,
                                                                         "shared-sobol-raster"),
                                                         capture_output=True, text=True)
        assert raster_batch_independent_result.returncode == 0, (raster_batch_independent_result.stdout +
                                                                 raster_batch_independent_result.stderr)
        np.testing.assert_array_equal(read_pfm(raster_batch_split / "preview.pfm"),
                                      read_pfm(raster_batch_independent / "preview.pfm"))
        changed_raster_chunk = subprocess.run(shared_command(raster_batch_split, 5,
                                                              "shared-sobol-raster-batch",
                                                              "--chunk-size", "3", "--resume"),
                                              capture_output=True, text=True)
        assert changed_raster_chunk.returncode != 0

        fallback_scene = root / "inside-sphere.rt"
        fallback_scene.write_text("size 16 16\n"
                                  "camera 0 0 0 0 0 -1 0 1 0 45\n"
                                  "material s diffuse 0.8 0.7 0.6\n"
                                  "sphere s 0 0 0 1\n", encoding="ascii")
        fallback_split = root / "fallback-split"
        fallback_first = subprocess.run(command(exe, fallback_scene, fallback_split, 1,
                                                "--camera-sampler", "shared-jitter-raster"),
                                        capture_output=True, text=True)
        assert fallback_first.returncode == 0, fallback_first.stdout + fallback_first.stderr
        fallback_meta = json.loads((fallback_split / "part_0000.pfm.json").read_text(encoding="utf-8"))
        assert fallback_meta["cpu_primary_raster_requested"] is True
        assert fallback_meta["cpu_primary_raster_used"] is False
        fallback_resume = subprocess.run(command(exe, fallback_scene, fallback_split, 2,
                                                 "--camera-sampler", "shared-jitter-raster", "--resume"),
                                         capture_output=True, text=True)
        assert fallback_resume.returncode == 0, fallback_resume.stdout + fallback_resume.stderr
        fallback_all = root / "fallback-all"
        fallback_one_shot = subprocess.run(command(exe, fallback_scene, fallback_all, 2,
                                                   "--camera-sampler", "shared-jitter-raster"),
                                           capture_output=True, text=True)
        assert fallback_one_shot.returncode == 0, fallback_one_shot.stdout + fallback_one_shot.stderr
        assert (fallback_split / "preview.pfm").read_bytes() == (fallback_all / "preview.pfm").read_bytes()
        fallback_raster_batch = root / "fallback-raster-batch"
        fallback_batch_result = subprocess.run(command(exe, fallback_scene, fallback_raster_batch, 3,
                                                       "--camera-sampler", "shared-sobol-raster-batch",
                                                       "--chunk-size", "2"),
                                               capture_output=True, text=True)
        assert fallback_batch_result.returncode == 0, fallback_batch_result.stdout + fallback_batch_result.stderr
        fallback_batch_manifest = json.loads((fallback_raster_batch / ".progressive.json").read_text(encoding="utf-8"))
        for entry in fallback_batch_manifest["completed"]:
            info = json.loads((fallback_raster_batch / (entry["part"] + ".json")).read_text(encoding="utf-8"))
            assert info["cpu_primary_raster_requested"] is True
            assert info["cpu_primary_raster_used"] is False
        fallback_bvh_batch = root / "fallback-bvh-batch"
        fallback_bvh_result = subprocess.run(command(exe, fallback_scene, fallback_bvh_batch, 3,
                                                     "--camera-sampler", "shared-sobol-batch",
                                                     "--chunk-size", "2"),
                                             capture_output=True, text=True)
        assert fallback_bvh_result.returncode == 0, fallback_bvh_result.stdout + fallback_bvh_result.stderr
        np.testing.assert_array_equal(read_pfm(fallback_raster_batch / "preview.pfm"),
                                      read_pfm(fallback_bvh_batch / "preview.pfm"))

        changed_sampler = subprocess.run(
            shared_command(shared_split, 3, "shared-jitter-raster", "--resume"),
            capture_output=True, text=True)
        assert changed_sampler.returncode != 0
        too_many_spp = [sys.executable, str(ROOT / "tools" / "progressive.py"), str(scene),
                        "--exe", str(exe), "--output-dir", str(root / "bad-spp"),
                        "--batches", "2", "--spp", "2", "--seed", "511", "--depth", "2",
                        "--camera-sampler", "shared-jitter"]
        rejected_spp = subprocess.run(too_many_spp, capture_output=True, text=True)
        assert rejected_spp.returncode != 0 and "require --spp 1" in rejected_spp.stderr
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
