"""Check queue tails, material sorting, and path continuation on a real GPU."""
import argparse
import math
from pathlib import Path
import struct
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exe", type=Path)
    parser.add_argument("--shaders", type=Path, help="Vulkan shader directory (omit for DXR)")
    parser.add_argument("--check-model", action="store_true", help="compare GPU inference with NumPy")
    args = parser.parse_args()
    source = Path(__file__).resolve().parents[1] / "scenes/transport_light_mix.rt"
    with tempfile.TemporaryDirectory() as tmp:
        scene = Path(tmp) / "odd.rt"
        scene.write_text(source.read_text().replace("size 96 64", "size 97 65")
                         .replace("material lamp", "surface-optics cloth fiber-sheen\nsurface-optics wood layered-wood\nmaterial lamp"))
        output = scene.with_suffix(".pfm")

        def render(depth, *modes, empty=False, spp="8", pixels=97*65):
            cmd = [args.exe, scene]
            if args.shaders:
                cmd += [args.shaders / "nri_gbuffer.vert.spv", args.shaders / "nri_gbuffer.frag.spv",
                        "--position-mode", "ray-plane", "--direct-shadow",
                        args.shaders / "nri_hybrid_direct_shadow.comp.spv", output,
                        "--no-visibility", "--indirect-bounces", str(depth-1),
                        "--indirect-samples", spp, "--area-samples", "1"]
            else:
                cmd += [output, spp, "42", str(depth), "--no-stats"]
            subprocess.run(cmd + list(modes), check=True, stdout=subprocess.PIPE)
            data = output.read_bytes().split(b"\n", 3)[-1]
            values = struct.unpack("<%df" % (pixels*3), data)
            assert (max(values) == 0 if empty else max(values) > 0) and all(math.isfinite(x) and x >= 0 for x in values)
            return data

        if args.check_model:
            from path_model import verify
            verify(render(4, "--path-wave", spp="4"), render(4, "--path-neural", spp="4"))
        reference = render(4, "--path-wave-sort")
        assert reference == render(4, "--path-wave"), "sorting changed radiance"
        assert reference != render(2, "--path-wave"), "continuations had no effect"
        assert reference == render(4, "--path-global"), "global queue changed radiance"
        optics = render(4, "--path-global", "--path-optics")
        assert optics != reference, "optical model inactive"
        guided = render(4, "--path-global", "--path-guide")
        assert guided != optics, "wood guide inactive"
        assert guided == render(4, "--path-guide", "--path-optics"), "guide queue mismatch"
        full = render(4, "--path-global", "--path-optics", "--path-adaptive")
        assert full != optics, "adaptive resolve inactive"
        packed = render(4, "--path-global", "--path-half", "--path-optics", "--path-adaptive")
        assert packed != full, "compression inactive"
        def check_stream(*options):
            ref = render(4, "--path-global", *options)
            candidate = render(4, "--path-stream", *options)
            a,b = (struct.unpack("<%df" % (97*65*3),data) for data in (ref,candidate))
            assert all(math.isclose(x,y,abs_tol=2e-5,rel_tol=1e-5) for x,y in zip(a,b)), options
        check_stream()
        check_stream("--path-adaptive")
        check_stream("--path-half","--path-optics","--path-split")

        common = ["--path-global", "--path-half", "--path-optics"]
        neural = render(4, *common, "--path-neural")
        split = render(4, *common, "--path-split")
        combined = render(4, *common, "--path-split", "--path-neural")
        assert len({packed, neural, split, combined}) == 4, "filter selection inactive"
        assert combined == render(4, "--path-half", "--path-optics", "--path-neural", "--path-split"), "queue order affected denoise"
        # Exercise retired paths, odd sample counts and the final partial group.
        for cap in ("1", "5"):
            for options in (("--path-split",), ("--path-split", "--path-neural")):
                local = render(4, "--path-optics", *options, spp=cap)
                assert local == render(4, "--path-global", "--path-optics", *options, spp=cap), "retired plane mismatch"
        original = scene.read_text()
        # Aligned full tiles and a single group with a clamped halo.
        for width, height in ((96, 64), (8, 8)):
            scene.write_text(original.replace("size 97 65", f"size {width} {height}"))
            def tiled(*opts):
                return render(4, "--path-half", "--path-optics", "--path-split",
                              *opts, spp="6", pixels=width*height)
            assert tiled("--path-neural") == tiled("--path-neural", "--path-global")
            assert tiled() != tiled("--path-neural")
        for tag in ("surface-optics cloth fiber-sheen", "surface-optics wood layered-wood"):
            scene.write_text(original.replace(tag, ""))
            assert render(4, "--path-wave") != render(4, "--path-optics"), tag
        scene.write_text(original.replace("4.3  0 1 0", "4.3  0 1 9"))
        render(4, "--path-global", "--path-half", "--path-adaptive", empty=True)
        render(4, *common, "--path-neural", "--path-split", empty=True)
        render(4, "--path-stream", "--path-adaptive", empty=True)
        print("neural/split, odd path queues, continuation, optics, compression, adaptive and empty draws OK")


if __name__ == "__main__":
    main()
