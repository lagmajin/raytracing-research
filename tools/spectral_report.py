"""Make matched-path difference maps and a quantitative report from a high-spp run."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from reference import read_pfm, read_scene
from spectral_data import RGB_TO_XYZ, XYZ_TO_RGB
from spectral_metrics import difference, compare
from spectral_scene import patch_masks, SOURCES


def mean_image(directory, records, depth, lamp, method):
    images = [read_pfm(directory / r["image"]) for r in records
              if (r["depth"], r["source"], r["rule"]) == (depth, lamp, method)]
    if not images:
        raise ValueError(f"no images for depth {depth}, lamp {lamp}, method {method}")
    pixels = np.mean(images, axis=0)
    return pixels @ RGB_TO_XYZ.T if method == "rgb" else pixels


def display(xyz):
    x = np.clip(xyz @ XYZ_TO_RGB.T, 0., 1.)
    return np.where(x <= .0031308, 12.92*x, 1.055*x**(1/2.4)-.055)*255


def heat(values, limit):
    palette = np.array([[8, 12, 27], [40, 52, 113], [18, 155, 160],
                        [187, 224, 124], [255, 193, 65], [255, 87, 61]])
    steps = np.linspace(0., limit, len(palette))
    return np.stack([np.interp(values, steps, c) for c in palette.T], axis=-1)


def page_label(page):
    p = ImageDraw.Draw(page)

    def font(size, bold=False):
        for name in (("segoeuib.ttf", "DejaVuSans-Bold.ttf") if bold
                     else ("segoeui.ttf", "DejaVuSans.ttf")):
            try:
                return ImageFont.truetype(name, size)
            except OSError:
                pass
        return ImageFont.load_default(size=size)

    def label(x, y, text, size=18, bold=False, anchor="la"):
        p.text((x, y), text, font=font(size, bold), fill=(20, 37, 52), anchor=anchor)

    return label


def frame(width, height, family, limit):
    page = Image.new("RGB", (width, height), (245, 247, 250))
    label = page_label(page)
    title = "Synthetic LED spectra" if family == "gaussian" else "Mixtures of measured LED spectra"
    label(30, 16, title, 27, True)
    label(30, 60, "Same source white and Y  |  CIE 1931 2 degree  |  linear XYZ before display", 17)
    label(width-385, 20, "CIEDE2000", 16, True)
    ramp = np.tile(np.linspace(0., limit, 240), (16, 1))
    page.paste(Image.fromarray(heat(ramp, limit).astype("uint8")), (width-270, 25))
    for i in range(5):
        label(width-270+i*60, 47, f"{i*limit/4:g}", 14, anchor="ma")
    return page, label


def sphere_masks(scene):
    width, height = scene["size"]
    eye, target, up, fov = scene["camera"]
    eye = np.array(eye)
    forward = np.array(target)-eye
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, up)
    right /= np.linalg.norm(right)
    up = np.cross(right, forward)
    scale = np.tan(np.radians(.5*fov))*2/width
    y, x = np.mgrid[:height, :width]
    rays = (forward + ((x+.5-width*.5)*scale)[..., None]*right
            - ((y+.5-height*.5)*scale)[..., None]*up)
    rays /= np.linalg.norm(rays, axis=2, keepdims=True)
    result = {}
    # The validation room has disjoint projected spheres with no occluders.
    # Classify centers and keep the region near the silhouette separately.
    for kind, name, values in scene["shapes"]:
        if kind != "sphere":
            continue
        offset = np.array(values[:3])-eye
        axial = rays @ offset
        radius = np.sqrt(np.maximum(0, offset@offset - axial**2))/values[3]
        result[name] = (radius < .85) & (axial > 0)
        result[name+"_edge"] = (abs(radius-1) < .1) & (axial > 0)
    return result


def object_errors(root):
    masks = sphere_masks(read_scene(root/"room.rt"))
    if not masks or not all(m.any() for m in masks.values()):
        raise ValueError("need the sphere room and enough pixels for the edge masks")
    results = {}
    for directory in sorted(root.glob("pair-*-d6-*-full")):
        manifest = directory / "results.json"
        if not manifest.exists():
            continue
        params = json.loads(manifest.read_text(encoding="utf-8"))["summary"]["parameters"]
        if len(set(params["seeds"])) != len(params["seeds"]):
            raise ValueError("expected unique seeds")
        files = [directory / f"{params['backend']}-{seed}-pair.pfm" for seed in params["seeds"]]
        group = {}
        for i, lamp in enumerate(SOURCES):
            image = np.mean([read_pfm(str(f) + (".second.pfm" if i else "")) for f in files], axis=0)
            reference = read_pfm(root/f"mi-{lamp}-d6.pfm")
            group[lamp] = compare(image, reference, masks)
        results[directory.name] = group
    if not results:
        raise ValueError("no paired render results")
    (root/"object-errors.json").write_text(json.dumps(results, indent=2), encoding="utf-8")


def preview(root, spp=None):
    meta = json.loads((root/"inputs.json").read_text(encoding="utf-8"))
    if not meta.get("objects"):
        raise ValueError("the sphere preview needs --objects")
    a = read_pfm(root/"room.pfm")
    b = read_pfm(root/"room.pfm.second.pfm")
    panels = [display(a), display(b), heat(difference(a, b), 16)]
    h, w = a.shape[:2]
    if a.shape != b.shape or h != w or h != meta["size"] or w < 400:
        raise ValueError("preview requires matching square images at least 400 pixels across")
    page, label = frame(3*w+92, h+195, meta["family"], 16)
    for i, caption in enumerate(("A  |  broad", "B  |  narrow", "A vs B  |  CIEDE2000")):
        x = 30+i*(w+16)
        label(x+w//2, 104, caption, 19, True, "ma")
        page.paste(Image.fromarray(np.rint(panels[i]).astype(np.uint8)), (x, 140))
    samples = f"{spp:,} spp   |   " if spp else ""
    label(30, h+151, samples+"GGX, fixed-IOR glass, mirror   |   display clipped to sRGB   |   "
          "color difference from unclipped XYZ", 17)
    page.save(root/"spheres.png")


def depth_report(root, run):
    directory = root/run
    results = json.loads((directory/"results.json").read_text(encoding="utf-8"))
    args, summary = results["parameters"], results["summary"]
    if len(args["depths"]) < 4:
        raise ValueError("need at least 4 depths to compare the last three prefixes")
    prefixes = args["depths"][-4:-1]
    final = args["depths"][-1]
    files = [directory/r["snapshot"]["filename"] for r in results["runs"]]
    full = np.mean([read_pfm(p) for p in files], axis=0)
    valid = full[..., 1] > summary["threshold"]
    page = Image.new("RGB", (1296, 542), (245, 247, 250))
    label = page_label(page)
    label(28, 16, "Where do longer paths change the image?", 26, True)
    lamp = "A" if args["lamp"] == "broad" else "B"
    samples = args["spp"]*len(files)
    label(28, 60, f"{args['backend'].upper()}   |   light {lamp}   |   {samples:,} spp   |   same paths at every cutoff", 17)
    label(887, 22, "CIEDE2000", 16, True)
    ramp = np.tile(np.linspace(0., 2., 240), (16, 1))
    page.paste(Image.fromarray(heat(ramp, 2).astype("uint8")), (1010, 26))
    for i in range(5):
        label(1010+i*60, 50, f"{.5*i:g}", 14, anchor="ma")
    for i, d in enumerate([final, *prefixes]):
        x = 28 + 314*i
        if i:
            short = np.mean([read_pfm(str(p)+f".d{d}.pfm") for p in files], axis=0)
            delta = difference(short, full)
            panel = heat(delta, 2.)
            panel[~valid] = [122, 127, 136]
            title = f"Depth {d} vs {final}"
            entry = summary["depths"][str(d)]
            caption = f"Y loss   {entry['Y_lost']:.4%}"
            detail = f"Peak color difference   {delta[valid].max():.3f}"
        else:
            panel = display(full)
            title = f"Depth {final}"
            caption = f"Up to {final-1} surface interactions"
            detail = "sRGB display, clipped"
        label(x+148, 98, title, 18, True, "ma")
        img = Image.fromarray(np.rint(panel).astype(np.uint8))
        page.paste(img.resize((296, 296), Image.Resampling.NEAREST), (x, 133))
        label(x, 440, caption, 17, True)
        label(x, 469, detail, 15)
    label(28, 508, f"Y loss uses all pixels. Color differences use unclipped XYZ where depth {final} Y > "
          f"{summary['threshold']:.3g}. The color scale saturates at 2.", 15)
    page.save(directory/"depths.png")


def report(root, run):
    directory = root/run
    records = json.loads((directory/"results.json").read_text(encoding="utf-8"))
    meta = json.loads((root/"inputs.json").read_text(encoding="utf-8"))
    if {r['backend'] for r in records} != {'dxr'} or len({r['spp'] for r in records}) != 1:
        raise ValueError('use a high-spp run with a single DXR sample count')
    masks = patch_masks(meta["size"])
    limit = 8 if meta["family"] == "gaussian" else 16
    samples = meta["sources"]["narrow"]["rules"]["full"]["samples"]
    side, gap, margin = 224, 16, 30
    page, label = frame(2*margin+6*(side+gap)-gap, 774, meta["family"], limit)
    heads = ["A  |  broad", "B  |  narrow", "A vs B", "RGB vs B", "15 uniform vs B", "15 fitted vs B"]
    for col, title in enumerate(heads):
        label(margin+col*(side+gap)+side//2, 102, title, 17, True, "ma")
    result = {}
    for row, d in enumerate([2, 6]):
        mi_a, mi_b = [read_pfm(root/f"mi-{lamp}-d{d}.pfm") for lamp in SOURCES]
        full_a, full_b = [mean_image(directory, records, d, lamp, "full") for lamp in SOURCES]
        other = [mean_image(directory, records, d, "narrow", rule)
                 for rule in ("rgb", "grid1", "fit1")]
        delta = [difference(x, full_b) for x in (full_a, *other)]
        data = {"lamp_change_mitsuba": compare(mi_a, mi_b, masks),
                "lamp_change_dxr": compare(full_a, full_b, masks),
                "full_vs_mitsuba": compare(full_b, mi_b, masks)}
        for name, image in zip(("rgb", "grid1", "fit1"), other):
            data[f"{name}_vs_full"] = compare(image, full_b, masks)
        result[d] = data
        panels = [display(full_a), display(full_b), *[heat(x, limit) for x in delta]]
        y = 164 + 290*row
        label(30, y-32, "Direct lighting" if d == 2 else "Up to five reflections", 18, True)
        for col, pixels in enumerate(panels):
            panel = Image.fromarray(np.rint(pixels).astype(np.uint8))
            page.paste(panel.resize((side, side), Image.Resampling.NEAREST),
                       (margin+col*(side+gap), y))
        de = data["lamp_change_mitsuba"]
        caption = "Mitsuba 3    A vs B     " + "     ".join(
            f"{key}  {de[key]['delta_e']:.3f}" for key in masks)
        label(30, y+side+5, caption, 16)
    label(30, 729, f"DXR   |   {samples} wavelengths for A and B   |   display clipped to sRGB   |   "
          "error maps use unclipped XYZ and a common reference white", 16)
    page.save(directory/"comparison.png")
    (directory/"comparison.json").write_text(json.dumps(result, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("out/spectral"))
    parser.add_argument("--run", default="high")
    kind = parser.add_mutually_exclusive_group()
    kind.add_argument("--preview", action="store_true", help="plot room.pfm and its paired output")
    kind.add_argument("--objects", action="store_true", help="compare the sphere interiors and silhouettes")
    kind.add_argument("--depths", action="store_true", help="plot the depth sweep specified by --run")
    args = parser.parse_args()
    if args.preview:
        preview(args.out)
    elif args.depths:
        depth_report(args.out, args.run)
    elif args.objects:
        object_errors(args.out)
    else:
        report(args.out, args.run)
