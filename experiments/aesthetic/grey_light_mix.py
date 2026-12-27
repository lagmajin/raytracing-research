"""Add two off-camera panels to a copy of grey_room.py's after.rt."""
import argparse
from pathlib import Path
import json
import sys
import subprocess

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from pfm import read_pfm
from preview import display

PANELS = """
material PanelLight light 9 9 9
quad PanelLight 3.2 2.80 -1.25 .85 0 0 0 0 .80
quad PanelLight 3.2 2.80 -3.30 .85 0 0 0 0 .80
"""

warm = [1.8, .78, .29]
cool = [.30, .66, 1.5]
LOOKS = {
    "diffuse": {"diffuse": {"lights": [warm, cool]}},
    "gloss": {name: {"lights": [[.06]*3, [.08]*3], "environment": [.12]*3}
              for name in ("coat", "reflection", "specular")},
    "evening": {
        "diffuse": {"lights": [warm, cool], "environment": [.08,.12,.23]},
        "sss": {"lights": [warm, cool], "environment": [.08,.12,.23]},
        "visible": {"environment": [.005,.012,.035]},
        "refraction": {"environment": [.12,.18,.35]},
        **{name: {"lights": [[2.2,.85,.28], [.2,.55,1.6]], "environment": [.12,.21,.45]}
           for name in ("coat","reflection","specular")},
    },
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--prepare", action="store_true", help="folder contains after.rt")
    args = parser.parse_args()
    folder = args.folder
    if args.prepare:
        with (folder / "mix.rt").open("x") as f:
            f.write((folder / "after.rt").read_text() + PANELS)
        return
    tool = Path(__file__).resolve().parents[2] / "tools/light_mix_compose.py"
    for name, state in LOOKS.items():
        settings = folder / (name + ".json")
        with settings.open("x") as f:
            json.dump(state, f, indent=2)
        path = folder / (name + ".pfm")
        subprocess.run([sys.executable, tool, folder, path, "--lobe-config", settings], check=True)
        Image.fromarray(display(read_pfm(path), 1.5, "aces")).save(path.with_suffix(".png"))


if __name__ == "__main__":
    main()
