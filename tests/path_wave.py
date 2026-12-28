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
    args = parser.parse_args()
    source = Path(__file__).resolve().parents[1] / "scenes/transport_light_mix.rt"
    with tempfile.TemporaryDirectory() as tmp:
        scene = Path(tmp) / "odd.rt"
        scene.write_text(source.read_text().replace("size 96 64", "size 97 65")
                         .replace("material lamp", "surface-optics cloth fiber-sheen\nsurface-optics wood layered-wood\nmaterial lamp"))
        output = scene.with_suffix(".pfm")

        def render(depth, mode):
            cmd = [args.exe, scene]
            if args.shaders:
                cmd += [args.shaders / "nri_gbuffer.vert.spv", args.shaders / "nri_gbuffer.frag.spv",
                        "--position-mode", "ray-plane", "--direct-shadow",
                        args.shaders / "nri_hybrid_direct_shadow.comp.spv", output,
                        "--no-visibility", "--indirect-bounces", str(depth-1),
                        "--indirect-samples", "4", "--area-samples", "1"]
            else:
                cmd += [output, "4", "42", str(depth), "--no-stats"]
            subprocess.run(cmd + [mode], check=True, stdout=subprocess.PIPE)
            data = output.read_bytes().split(b"\n", 3)[-1]
            values = struct.unpack("<%df" % (97*65*3), data)
            assert max(values) > 0 and all(math.isfinite(x) and x >= 0 for x in values)
            return data

        reference = render(4, "--path-wave-sort")
        assert reference == render(4, "--path-wave"), "sorting changed radiance"
        assert reference != render(2, "--path-wave"), "continuations had no effect"
        print("odd path queues and continuation OK")


if __name__ == "__main__":
    main()
