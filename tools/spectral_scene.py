"""Construct equal-white illumination pairs and diffuse or mixed-material rooms."""
import argparse
import json
from itertools import combinations_with_replacement
from pathlib import Path

import numpy as np

from reference import mitsuba_scene, read_scene
from spectral_data import load_data, measured_leds, WHITE, XYZ_TO_RGB

LIGHT = 9.
PATCHES = {"red": -.62, "grey": 0., "teal": .62}
PATCH_Z = -.985
NAMES = ("red", "teal", "brick", "paint")
SOURCES = {"broad": ([450, 535, 610], [14, 44, 44]),
           "narrow": ([457, 542, 609], [8, 10, 8])}


def components(nm, observer, source):
    centers, widths = SOURCES[source]
    lobes = np.exp(-.5 * ((nm[:, None] - centers) / widths)**2)
    amplitudes = np.linalg.solve(observer.T @ lobes, WHITE)
    if np.any(amplitudes < 0):
        raise ValueError("metamer needs negative power")
    return lobes, amplitudes


MEASURED = {"broad": (9, 11, 21), "narrow": (4, 14, 22)}


def lamp_components(nm, observer, source, data, family):
    if family == "gaussian":
        return components(nm, observer, source)
    if family != "brendel":
        raise ValueError("unknown source family")
    grid, power, ids = measured_leds(data)
    measured = {int(i): v for i, v in zip(ids, power.T)}
    lobes = np.column_stack([np.interp(nm, grid, measured[k]) for k in MEASURED[source]])
    amplitudes = np.linalg.solve(observer.T @ lobes, WHITE)
    if np.any(amplitudes < 0):
        raise ValueError("measured LED mixture needs negative power")
    return lobes, amplitudes


def inputs(data, family="gaussian"):
    nm, cmf, measured = load_data(data)
    if family == "brendel":
        valid = (nm >= 400) & (nm <= 700)
        nm, cmf = nm[valid], cmf[valid]
        measured = {key: v[valid] for key, v in measured.items()}
    observer = cmf.copy()
    observer[[0, -1]] *= .5  # trapezoidal rule, h = 1 nm
    lamps = {}
    for name in SOURCES:
        lobes, amplitudes = lamp_components(nm, observer, name, data, family)
        lamps[name] = lobes @ amplitudes
    rho = np.column_stack((.04 + .75 / (1 + np.exp(-(nm-610)/7)),
                           .14 + .50 * np.exp(-.5*((nm-493)/33)**2),
                           measured["S2"], measured["WC1"]))
    weights = {name: observer * spd[:, None] for name, spd in lamps.items()}
    return nm, cmf, lamps, weights, rho


# The spheres reuse tint curves, not scattering laws, from the diffuse plates.
OBJECTS = {"gloss": (0, "ggx:v", .26), "crystal": (1, "glass", 1.5),
           "reflector": (3, "mirror", None)}


def room(path, size, rgb, objects):
    if np.any((rgb < 0) | (rgb > 1)):
        raise ValueError("RGB calibration would require clipping")
    lines = [f"size {size} {size}", "camera 0 1 4.3  0 1 0  0 1 0  32",
             "material wall diffuse .72 .72 .72", "material grey diffuse .5 .5 .5",
             f"material lamp light {LIGHT} {LIGHT} {LIGHT}"]
    for name, color in zip(NAMES, rgb):
        lines.append(f"material {name} diffuse " + " ".join(f"{v:.13g}" for v in color))
    lines += ["quad wall -1 0 1   2 0 0   0 0 -2",
              "quad wall -1 0 -1  2 0 0   0 2 0",
              "quad brick -1 0 1   0 0 -2  0 2 0",
              "quad paint 1 0 -1  0 0 2   0 2 0",
              "quad wall -1 2 -1  2 0 0   0 0 2",
              "quad lamp -.43 1.98 -.35  .86 0 0  0 0 .86"]
    for name, center in PATCHES.items():
        lines.append(f"quad {name} {center-.28:.4f} .55 {PATCH_Z}  .56 0 0  0 .9 0")
    if objects:
        for x, (name, (index, kind, parameter)) in zip((-.61, 0., .61), OBJECTS.items()):
            color = " ".join(f"{v:.13g}" for v in rgb[index])
            extra = "" if parameter is None else f" {parameter}"
            lines += [f"material {name} {kind} {color}{extra}",
                      f"sphere {name} {x} .275 .24 .275"]
    path.write_text("\n".join(lines) + "\n", encoding="ascii")


def patch_masks(size):
    # Keep the central part clear of silhouettes, including subpixel jitter.
    axis = (2 * (np.arange(size) + .5) / size - 1) * np.tan(np.radians(16)) * (4.3 - PATCH_Z)
    return {name: (np.abs(axis[None, :] - x) < .19) & (np.abs(axis[:, None]) < .30)
            for name, x in PATCHES.items()}


def moment_matrix(weights, rho, order):
    columns = [weights]
    for degree in range(1, order + 1):
        for indices in combinations_with_replacement(range(rho.shape[1]), degree):
            columns.append(weights * np.prod(rho[:, indices], axis=1, keepdims=True))
    return np.column_stack(columns)


def positive_rule(weights, rho, order, *, method="svd"):
    """Keep white and low-order material products with a common positive scale per node."""
    if method not in ("svd", "qr") or order < 1:
        raise ValueError("use svd or qr and a positive order")
    moments = moment_matrix(weights, rho, order)
    if not np.isfinite(moments).all() or np.min(moments) < 0:
        raise ValueError("nonnegative finite moments required")
    dimension = moments.shape[1]
    # Eliminate nodes in groups of dimension+1. The last right singular vector
    # changes no fitted moment. Move until the first coefficient reaches zero.
    scale = np.ones(len(weights))
    active = list(range(len(weights)))
    while len(active) > dimension:
        ids = np.array(active[:dimension+1])
        a = moments[ids].T
        if method == "qr":
            # The last column of the complete Q is orthogonal to all moments
            # even when their columns are dependent. It need not match the SVD.
            direction = np.linalg.qr(a.T, mode="complete")[0][:, -1]
        else:
            direction = np.linalg.svd(a, full_matrices=True)[2][-1]
        if direction.max() < -direction.min():
            direction = -direction
        positive = direction > 0
        ratios = np.divide(scale[ids], direction, out=np.full(len(ids), np.inf), where=positive)
        hit = int(ratios.argmin())
        scale[ids] = np.maximum(0, scale[ids] - ratios[hit]*direction)
        scale[ids[hit]] = 0
        active.pop(hit)
    mismatch = float(np.max(np.abs(moments.T @ scale - moments.sum(axis=0))))
    if not np.isfinite(mismatch) or mismatch > 1e-10:
        raise ValueError(f"moment reduction lost accuracy ({mismatch:g})")
    ids = np.flatnonzero(scale > 0)
    return ids, weights[ids] * scale[ids, None], mismatch


def rules(weights, rho, orders=(1, 2)):
    yield "full", np.arange(len(weights)), weights, {}
    for order in orders:
        ids, fitted, residual = positive_rule(weights, rho, order)
        yield f"fit{order}", ids, fitted, {"max_moment_error": residual}
        # Equally many nearly uniform nodes. White-balance each XYZ channel so
        # source color errors cannot explain the patch error. Report the drift too.
        grid = np.rint(np.linspace(0, len(weights)-1, len(ids))).astype(int)
        intervals = np.gradient(grid.astype(float))
        regular = weights[grid] * intervals[:, None]
        raw_white = regular.sum(axis=0)
        balanced = regular * (weights.sum(axis=0) / raw_white)
        yield f"grid{order}", grid, balanced, {"raw_white": raw_white.tolist()}


def generate(directory, size=64, orders=(1, 2), family="gaussian", objects=False):
    directory = Path(directory)
    directory.mkdir(exist_ok=True, parents=True)
    if size < 16:
        raise ValueError("render at least 16 by 16 pixels for patch statistics")
    manifest = directory / "inputs.json"
    if manifest.exists():
        old = json.loads(manifest.read_text(encoding="utf-8"))
        if (old["size"], old["family"], old.get("objects", False)) != (size, family, objects):
            raise ValueError("use a separate output directory for a different size, source family or geometry")
    nm, _, lamps, weights, rho = inputs(directory / "data", family)
    rgb = (rho.T @ weights["broad"]) @ XYZ_TO_RGB.T
    room(directory / "room.rt", size, rgb, objects)
    names = list(NAMES)
    table_rho = rho
    if objects:
        names.extend(OBJECTS)
        table_rho = np.column_stack([rho, *[rho[:, i] for i, _, _ in OBJECTS.values()]])
    report = {"size": size, "family": family, "objects": objects, "common_white": WHITE.tolist(),
              "sources": {}, "materials": names}
    for name, w in weights.items():
        white = w.sum(axis=0)
        info = {"xyz": white.tolist(), "xy": (white[:2] / white.sum()).tolist(),
                "photopic_Y": float(white[1]),
                "minimum_power": float(lamps[name].min()), "rules": {}}
        if family == "brendel":
            info["measured_rows"] = MEASURED[name]
        else:
            info["lobes_nm"] = SOURCES[name]
        for label, ids, xyz, extra in rules(w, rho, orders):
            table = np.column_stack((nm[ids], xyz, table_rho[ids]))
            np.savetxt(directory / f"{name}-{label}.txt", table, fmt="%.17g",
                       header="nm X Y Z " + " ".join(names), comments="")
            info["rules"][label] = {"samples": len(ids),
                                    "white": xyz.sum(axis=0).tolist(), **extra}
        report["sources"][name] = info
    manifest.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def regular(nm, values):
    return {"type": "regular", "wavelength_min": float(nm[0]), "wavelength_max": float(nm[-1]),
            "values": ",".join(f"{v:.12g}" for v in values)}


def spectral_reference(mi, directory, lamp, depth):
    metadata = json.loads((directory / "inputs.json").read_text(encoding="utf-8"))
    nm, cmf, lamps, _, rho = inputs(directory / "data", metadata["family"])
    spectra = {name: regular(nm, v) for name, v in zip(NAMES, rho.T)}
    if metadata.get("objects"):
        for name, (index, _, _) in OBJECTS.items():
            spectra[name] = regular(nm, rho[:, index])
    spectra.update(grey=.5, wall=.72, lamp=regular(nm, lamps[lamp]*LIGHT))
    # Film SRFs use the same CIE table as the finite sum. Mitsuba linearly
    # interpolates spectra and samples a continuous wavelength within the grid.
    responses = {key: regular(nm, v) for key, v in zip("XYZ", cmf.T)}
    return mitsuba_scene(read_scene(directory / "room.rt"), mi, depth,
                         spectra=spectra, responses=responses)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("out/spectral"))
    parser.add_argument("--size", type=int, default=64)
    parser.add_argument("--family", choices=["gaussian", "brendel"], default="gaussian")
    parser.add_argument("--objects", action="store_true", help="add GGX, glass and mirror spheres")
    args = parser.parse_args()
    print(json.dumps(generate(args.out, args.size, family=args.family, objects=args.objects), indent=2))
