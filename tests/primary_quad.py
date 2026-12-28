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
        for mode in ([], ["--bvh-local"], ["--primary-quad"], ["--bvh-local","--primary-quad"]):
            subprocess.run([args.exe, scene, frame, "3", "42", "4", "--single8", "--tile", "16",
                            "--workers", "4", *mode], check=True, stdout=subprocess.PIPE)
            data = json.loads(Path(str(frame)+".json").read_text())
            result = (frame.read_bytes(), *(data[k] for k in ("box_tests","primitive_tests",
                                                          "primary_rays","bounce_rays","shadow_rays")))
            if reference is None:
                reference = result
            assert result == reference, (width, mode)
            assert data["primary_quads"] == (37*(width//4) if "--primary-quad" in mode else 0)
    print("Full packets, tile tails and subsequent samples OK")
