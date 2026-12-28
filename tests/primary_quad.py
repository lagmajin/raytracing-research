"""CPU coherent packet regression, independent of downloaded assets."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("exe", type=Path)
args = parser.parse_args()
source = (Path(__file__).resolve().parents[1]/"scenes/transport_light_mix.rt").read_text()
with tempfile.TemporaryDirectory() as tmp:
    scene = Path(tmp)/"test.rt"
    frame = scene.with_suffix(".pfm")
    for width in (3, 4, 17, 97):
        scene.write_text(source.replace("size 96 64", f"size {width} 37"))
        reference = None
        for mode in ([], ["--bvh-local"], ["--primary-quad"], ["--bvh-local","--primary-quad"],
                     ["--bvh-lean"], ["--bvh-lean","--quad-auto"],
                     ["--bvh-lean","--bvh-prefetch"], ["--bvh-lean","--bvh-prefetch","--quad-auto"],
                     ["--bvh-hot"], ["--quad-auto"], ["--bvh-hot","--quad-auto"]):
            if "--bvh-hot" in mode or "--quad-auto" in mode:
                mode += ["--resident", "1", "--bvh-compare"]
            subprocess.run([args.exe, scene, frame, "3", "42", "4", "--single8", "--tile", "16",
                            "--workers", "4", *mode], check=True, stdout=subprocess.PIPE)
            data = json.loads(Path(str(frame)+".json").read_text())
            assert data["compact_node_bytes"] in (240, 256)
            assert bool(data["bvh_prefetch"]) == ("--bvh-prefetch" in mode)
            result = (frame.read_bytes(), *(data[k] for k in ("box_tests","primitive_tests",
                                                          "primary_rays","bounce_rays","shadow_rays")))
            if reference is None:
                reference = result
            assert result == reference, (width, mode)
            packet = "--primary-quad" in mode or "--quad-auto" in mode
            assert data["primary_quads"] + data["quad_bypass"] == (37*(width//4) if packet else 0)
            if "--quad-auto" in mode and width == 97:
                assert data["quad_bypass"] > 0
            if "--bvh-lean" in mode:
                lean_bytes = data["leaf_cache_bytes"]
                assert lean_bytes > 0 and lean_bytes % 80 == 0
            if "--bvh-hot" in mode:
                assert data["leaf_cache_bytes"] * 80 == lean_bytes * 136
        for flags in ([], ["--bvh-history"], ["--bvh-history", "--quad-auto"]):
            subprocess.run([args.exe, scene, frame, "3", "42", "4", "--single8", "--tile", "16",
                            "--workers", "4", "--bvh-lean", "--bvh-grid8", *flags],
                           check=True, stdout=subprocess.PIPE)
            data = json.loads(Path(str(frame)+".json").read_text())
            assert data["compact_node_bytes"] == 128
            assert frame.read_bytes() == reference[0]
            assert tuple(data[k] for k in ("primary_rays","bounce_rays","shadow_rays")) == reference[3:]
    print("Full packets, tile tails and subsequent samples OK")
