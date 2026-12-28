"""Reproduce led-research 136 as a uniform emitter in the Grey Room."""
import argparse
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from photometry_profile import write_profile


def spectrum(path, cie):
    root = ET.parse(path).getroot()
    if (root.findtext(".//{*}CatalogNumber") != "ACUVIVID-24CV55-4016" or
            root.findtext(".//{*}SpectralQuantity") != "flux"):
        raise ValueError("expected ACUVIVID-24CV55-4016 TM-27 flux data")
    samples = {float(x.attrib["wavelength"]): float(x.text)
               for x in root.findall(".//{*}SpectralData")}
    cmf = np.loadtxt(cie, delimiter=",")
    if cmf.shape != (471, 4) or not np.array_equal(cmf[:, 0], np.arange(360, 831)):
        raise ValueError("expected CIE 1931 2 degree table at 1 nm")
    spd = np.array([samples[w] for w in cmf[:, 0]])
    spd[[0, -1]] *= .5
    xyz = 683 * (spd @ cmf[:, 1:])
    rgb = np.array([[3.2406,-1.5372,-.4986],[-.9689,1.8758,.0415],
                    [.0557,-.2040,1.057]]) @ (xyz/xyz[1])
    if not np.all(np.isfinite(rgb)) or np.any(rgb < 0) or not 325 < xyz[1] < 335:
        raise ValueError("unexpected spectral flux or color")
    return xyz[1], rgb / (rgb @ [.2126,.7152,.0722])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("folder", "ies", "spdx", "cie"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    if "[LUMCAT] ACUVIVID-24CV55-4016" not in args.ies.read_text(encoding="ascii"):
        raise ValueError("wrong IES model")
    flux, color = spectrum(args.spdx, args.cie)
    room = (args.folder/"after.rt").read_text()
    if "envmap sky.pfm 1\n" not in room:
        raise ValueError("expected grey_room.py after.rt")
    room = room.replace("envmap sky.pfm 1\n", "envmap sky.pfm .035\n")
    profile = args.folder/"acuvivid.bin"
    if profile.exists():
        raise FileExistsError(profile)
    info = write_profile(args.ies, profile)
    down = info["downward_flux_shape_integral"]
    if not 325 < down < 335:
        raise ValueError("unexpected downward lumens")
    length, width = 11.75*.0254, .5*.0254
    luminance = down/(np.pi*length*width)
    print("SPD lm", flux, "IES downward lm", down, "Y=1 RGB", color,
          "equivalent Lambertian cd/m2", luminance)
    for name, tint in [("white", np.ones(3)), ("measured", color)]:
        with (args.folder/f"led-{name}.rt").open("x") as f:
            f.write(room+"\nmaterial Strip light "+" ".join(map(str,tint*luminance/100))+"\n")
            if name == "measured":
                f.write("photometry Strip acuvivid.bin\n")
            for z in (-.85, -2.9):
                for i in range(4):
                    f.write(f"quad Strip {2.85+i*.305} 2.82 {z} {length} 0 0 0 0 {width}\n")


if __name__ == "__main__":
    main()
