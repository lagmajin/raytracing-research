"""Exercise empty and partial indirect draws on an odd film spanning two dispatch rows."""
import argparse
import json
from pathlib import Path
import re
import struct
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exe", type=Path)
    parser.add_argument("--shaders", type=Path, help="Vulkan SPIR-V directory, omit for DXR")
    parser.add_argument("--filter", choices=["firefly-resample", "adaptive-denoise", "split-denoise", "feedback-denoise", "iterative-denoise", "detail-denoise"])
    parser.add_argument("--paired-rr", action="store_true")
    parser.add_argument("--shadow-cv", action="store_true")
    parser.add_argument("--shared-shadow", action="store_true")
    parser.add_argument("--band-shadow", action="store_true")
    parser.add_argument("--screen-reuse", action="store_true")
    parser.add_argument("--hybrid-cache", action="store_true")
    parser.add_argument("--world-gi", action="store_true")
    parser.add_argument("--material-ser", action="store_true", help="test hardware SER with compact GI")
    parser.add_argument("--compact-gi", action="store_true")
    args = parser.parse_args()
    shaders = args.shaders
    base = (Path(__file__).resolve().parents[1]/"scenes/transport_light_mix.rt").read_text()
    width, height, passes = 107, 83, 12
    with tempfile.TemporaryDirectory() as tmp:
        scene = Path(tmp)/"test.rt"
        for empty in (False, True):
            data = re.sub(r"(?m)^size .*", f"size {width} {height}", base)
            if empty:
                data = re.sub(r"(?m)^camera .*", "camera 0 1 4.3 0 1 9 0 1 0 38", data)
            scene.write_text(data)
            records = []
            for mode in ("--variance-guard", "--compact-active"):
                output = Path(tmp)/(mode[2:]+".pfm")
                cmd = [args.exe, scene]
                if shaders:
                    cmd += [shaders/"nri_gbuffer.vert.spv", shaders/"nri_gbuffer.frag.spv",
                            "--position-mode", "ray-plane", "--direct-shadow",
                            shaders/"nri_hybrid_direct_shadow.comp.spv", output,
                            "--no-visibility", "--resident-frames", str(passes),
                            "--area-samples", "4", "--indirect-bounces", "2", "--indirect-samples", "2"]
                else:
                    cmd += [output, "2", "42", "5", "--batch-passes", str(passes), "--submit-passes", "4"]
                if args.compact_gi:
                    cmd.append("--compact-gi")
                    for eye in ("0.3", "0.2", "0.1"):
                        cmd += ["--previous-camera", eye, "1", "4.3", "0", "1", "0"]
                if args.world_gi:
                    cmd += ["--world-gi", "--previous-camera", "0.15", "1", "4.3", "0", "1", "0"]
                if args.hybrid_cache:
                    cmd.append("--hybrid-cache")
                if args.screen_reuse:
                    cmd.append("--screen-reuse" if mode == "--compact-active" else "--band-shadow")
                if args.band_shadow:
                    cmd.append("--band-shadow")
                    if mode == "--compact-active":
                        cmd += ["--previous-camera", "0.15", "1", "4.3", "0", "1", "0"]
                if args.shared_shadow:
                    cmd.append("--shared-shadow")
                if args.shadow_cv:
                    cmd.append("--shadow-cv")
                if args.paired_rr:
                    cmd.append("--paired-rr")
                if args.filter:
                    cmd.append("--"+args.filter)
                proc = subprocess.run(cmd+["--adaptive-error", "0.12", mode],
                                      check=True, stdout=subprocess.PIPE, text=True)
                if shaders:
                    count = int(re.search(r"evaluated_pixel_passes=(\d+)", proc.stdout)[1])
                else:
                    count = json.loads(output.with_suffix(".pfm.json").read_text())["evaluated_pixel_passes"]
                records.append((count, output.read_bytes()))
            assert records[0] == records[1], "guard and queue differ"
            if (args.world_gi or args.compact_gi) and not empty:
                # Flip the prior view away from the scene. An invalid prior
                # must produce exactly the cold-start image.
                start = cmd.index("--previous-camera")
                cold = cmd[:start] + cmd[start+(21 if args.compact_gi else 7):]
                flipped = cold + ["--previous-camera", "0", "1", "4.3", "0", "1", "9"]
                def render(options):
                    subprocess.run(options+["--adaptive-error", "0.12", mode],
                                   check=True, stdout=subprocess.PIPE, text=True)
                    return output.read_bytes()
                if args.compact_gi:
                    specialized = cold if shaders else cold + ["--no-stats"]
                    baseline = render(specialized + ["--no-scene-specialization"])
                    assert render(specialized) == baseline, "scene specialization differs"
                    wave = specialized + ["--material-wavefront"]
                    assert render(wave) == baseline, "material queue changed radiance"
                    if args.material_ser:
                        import math
                        def pixels(data):
                            return struct.iter_unpack("<f", data.split(b"\n", 3)[3])
                        reordered = render(wave + ["--material-ser"])
                        assert len(reordered) == len(baseline)
                        assert all(math.isclose(a, b, abs_tol=1e-5, rel_tol=1e-5)
                                   for (a,), (b,) in zip(pixels(baseline), pixels(reordered)))
                    if not shaders:
                        meta = json.loads(output.with_suffix(".pfm.json").read_text())
                        assert meta["scene_profile"] == ".surface", meta["scene_profile"]
                        assert baseline == render(cold), "static GI differs"
                    cache = Path(tmp)/"history.rgi"
                    assert render(cold + ["--gi-save", cache]) == render(cold)
                    assert cache.stat().st_size == 128 + 48*width*height
                    # The front panels at z=0 are GGX on the left and glass
                    # in the middle. Check actual reservoir endpoints, not RGB alone.
                    blob = cache.read_bytes()
                    plane = 16*width*height
                    glossy = transmitted = 0
                    for offset in range(128, 128+plane, 16):
                        x, y, z, _ = struct.unpack_from("<3fI", blob, offset)
                        _, _, end_z, vertex = struct.unpack_from("<3fI", blob, offset+plane)
                        if not vertex or abs(z)>1e-4 or not 0.1<y<1.5:
                            continue
                        tag = struct.unpack_from("<e", blob, offset+2*plane+6)[0]
                        glossy += -1.2<x<-0.75 and tag<0 and end_z>0
                        transmitted += -0.24<x<0.21 and tag<0 and end_z<0
                    assert glossy and transmitted, (glossy, transmitted)
                    loaded = cold + ["--gi-load", cache]
                    assert render(loaded) == render(loaded + ["--gi-save", Path(tmp)/"next.rgi"])
                    damaged = bytearray(cache.read_bytes())
                    damaged[-1] ^= 1
                    cache.write_bytes(damaged)
                    bad = subprocess.run(loaded + ["--adaptive-error", "0.12", mode],
                                         capture_output=True, text=True)
                    assert bad.returncode and "Damaged GI cache" in bad.stderr + bad.stdout
                    # Keep geometry and lights fixed while removing closures.
                    plain = data.replace("surface-detail cloth felt-walk", "")
                    plain = re.sub(r"(?m)^material (cloth|wood) .*", r"material \1 diffuse .6 .5 .4", plain)
                    opaque = re.sub(r"(?m)^material (glass|mirror) .*", r"material \1 diffuse .6 .5 .4", plain)
                    for contents, expected in ((plain, ".plain"), (opaque, ".opaque")):
                        scene.write_text(contents)
                        generic = render(specialized + ["--no-scene-specialization"])
                        assert render(specialized) == generic, expected
                        if not shaders:
                            meta = json.loads(output.with_suffix(".pfm.json").read_text())
                            assert meta["scene_profile"] == expected
                    scene.write_text(data)
                assert render(cold) == render(flipped), "history leaked across a camera cut"
            if empty:
                assert count == width*height*8, count
            else:
                assert width*height*5 < count < width*height*passes, count
            print("empty" if empty else "mixed", count, "OK")


if __name__ == "__main__":
    main()
