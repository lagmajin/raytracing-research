"""Fixed-exposure optics comparison on the measured LED pilot."""
import argparse
from pathlib import Path
import sys
import subprocess
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"tools"))
from pfm import read_pfm
from preview import display

OPTICS = """
surface-optics SofaBSDF fiber-sheen
surface-optics FloorBSDF layered-wood
surface-optics TableWoodBSDF layered-wood
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", type=Path)
    parser.add_argument("renderer", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    out = args.output
    out.mkdir(parents=True, exist_ok=False)
    edited = args.scene.with_name(out.name + "-optics.rt")
    with edited.open("x") as f:
        f.write(args.scene.read_text()+OPTICS)
    images = []
    for key, scene in (("before", args.scene), ("after", edited)):
        path = out/(key+".pfm")
        subprocess.run([args.renderer, scene, path, "1024", "42", "10", "--compact-mesh",
                        "--env-nee", "--rr-depth", "4", "--no-stats"], check=True)
        rgb = read_pfm(path)
        image = display(rgb, 3.0, "aces")
        Image.fromarray(image).save(out/(key+".png"))
        images.append(image)
    Image.fromarray(np.hstack(images)).save(out/"comparison.png")
    crops = [np.hstack([im[y:y+320,x:x+640] for im in images])
             for x,y in [(1280,490),(680,510),(670,760)]]
    Image.fromarray(np.vstack(crops)).save(out/"details.png")


if __name__ == "__main__":
    main()
