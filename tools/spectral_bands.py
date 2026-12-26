"""Compare integer wavelength band allocations with cuts in cumulative source power.

The error metric is the sum of relative XYZ variances for a fixed material
product. Costs count wavelength evaluations only; no rendering time is inferred.
"""
import argparse
import json
from pathlib import Path
import subprocess

import numpy as np

from spectral_data import CIE_LED, load_data, measured_leds, source
from spectral_reduction import products
from spectral_scene import inputs


def partition(pdf, counts):
    """Split bin mass at CDF cuts, allowing both adjacent strata to sample a bin."""
    pdf = np.asarray(pdf, dtype=float)
    counts = np.asarray(counts)
    if (pdf.ndim != 1 or np.any(pdf < 0) or not np.isclose(pdf.sum(), 1., atol=1.e-14, rtol=0)
            or counts.ndim != 1 or not len(counts) or not np.issubdtype(counts.dtype, np.integer)
            or np.any(counts <= 0)):
        raise ValueError("expected a probability distribution and positive integer stratum counts")
    edges = np.r_[0., np.cumsum(pdf)]
    edges[-1] = 1.
    cuts = np.r_[0., np.cumsum(counts)/sum(counts)]
    left = np.maximum(cuts[:-1, None], edges[None, :-1])
    right = np.minimum(cuts[1:, None], edges[None, 1:])
    pieces = np.maximum(right-left, 0.)
    if not (np.allclose(pieces.sum(0), pdf, atol=2.e-14, rtol=0) and
            np.allclose(pieces.sum(1), np.diff(cuts), atol=2.e-14, rtol=0)):
        raise ArithmeticError("power not conserved")
    return pieces


def relative_variance(pieces, counts, signal):
    """Conditional means/variances on nonempty supports, already divided by target XYZ."""
    out = np.zeros(len(signal))
    for mass, count in zip(pieces, counts, strict=True):
        ids = np.flatnonzero(mass)
        area = mass.sum()
        if not len(ids) or count <= 0:
            raise ValueError("empty stratum")
        density = mass[ids]/area
        samples = signal[:, ids, :]
        centered = samples - np.einsum("j,ijk->ik", density, samples)[:, None, :]
        v = np.einsum("j,ijk,ijk->i", density, centered, centered)
        out += (area*area/count)*v
    return out


def audit_source(grid, cmf, spd, reflectance, n):
    if n < 2 or n & (n-1):
        raise ValueError('budget must be a power of two >= 2')
    h = np.gradient(grid.astype(float))
    h[[0, -1]] *= .5
    pdf = h*spd
    pdf /= pdf.sum()
    f = reflectance[:, :, None]*cmf[None, :, :]
    means = np.einsum("j,ijk->ik", pdf, f)
    if np.any(means <= 0):
        raise ValueError("relative error undefined for a zero channel")
    normalized = f/means[:, None, :]
    baseline = relative_variance([pdf], [n], normalized)
    short = grid < 500
    p = pdf[short].sum()
    n0 = int(np.clip(np.rint(n*p), 1, n-1))
    counts = [n0, n-n0]
    if p > 0 and np.any(pdf[~short] > 0):
        fixed = relative_variance([pdf*short, pdf*~short], counts, normalized)
    else:
        fixed = baseline
    aligned = relative_variance(partition(pdf, counts), counts, normalized)
    if np.any(aligned > baseline*(1+1.e-10)):
        raise AssertionError("proportional split increased variance")
    need = np.full(len(f), n)
    for k in (2**i for i in range(1, n.bit_length())):
        equal = relative_variance(partition(pdf, [1]*k), [1]*k, normalized)
        need = np.minimum(need, np.where(equal <= baseline, k, n))
    if k != n or np.any(equal > baseline*(1+1.e-10)):
        raise AssertionError("expected power-of-two strata and no regression")
    return {"fixed": fixed/baseline, "aligned": aligned/baseline, "equal": equal/baseline,
            "first_passing": need, "mass": float(p), "short_samples": n0}


def experiments(directory):
    data = directory/"data"
    nm, cmf, measured = load_data(data)
    _, _, _, _, rho = inputs(data)
    # Equal weight per distinct product, not per geometric path.
    samples = np.vstack([np.full(len(nm), .5), measured["WC9"],
                         *[products(rho, d) for d in (1, 2, 5)]])
    table = np.loadtxt(source(data, CIE_LED), delimiter=",")
    if table.shape != (len(nm), 10) or not np.array_equal(nm, table[:, 0]):
        raise ValueError("expected 9 typical CIE LED illuminants")
    real_nm, real_spd, ids = measured_leds(data)
    for name, grid, spectra, names in [
        ("cie", nm, table[:, 1:], ["B1", "B2", "B3", "B4", "B5", "BH1", "RGB1", "V1", "V2"]),
        ("brendel", real_nm, real_spd, ids.tolist())]:
        indices = np.searchsorted(nm, grid)
        yield name, grid, spectra, names, cmf[indices], samples[:, indices]


def audit(directory, n):
    output = {"budget": n}
    for name, grid, spectra, names, observer, samples in experiments(directory):
        output["products"] = len(samples)
        records = [audit_source(grid, observer, s, samples, n) for s in spectra.T]
        summary = {"sources": len(spectra.T), "conditions": len(records)*len(samples)}
        for method in ("fixed", "aligned", "equal", "first_passing"):
            v = np.stack([r[method] for r in records])
            i, j = np.unravel_index(np.argmax(v), v.shape)
            summary[method] = {"min": float(v.min()), "median": float(np.median(v)),
                               "max": float(v.max()), "max_source": names[i], "max_product": int(j),
                               "short_mass": records[i]["mass"], "short_samples": records[i]["short_samples"]}
            if method != "first_passing":
                summary[method]["regressions"] = int(np.count_nonzero(v > 1+1.e-10))
        output[name] = summary
    (directory / f"bands-{n}.json").write_text(json.dumps(output, indent=2), encoding="utf-8")
    return output


def run_cpu(directory, executable, n, trials, repeats):
    folder = directory/f"bands-{n}"
    folder.mkdir(parents=True, exist_ok=True)
    results = {}
    for family, grid, spectra, names, observer, samples in experiments(directory):
        # Include the worst fixed-band regression and worst residual equal-strata
        # variance in the 256-draw audit as well as two moderate conditions.
        selected = [("B3", 0), ("RGB1", 4)] if family == "cie" else [(2, 19), (24, 16), (9, 1)]
        for label, product in selected:
            key = f"{family}-{label}-p{product}"
            h = np.gradient(grid.astype(float))
            h[[0, -1]] *= .5
            mass = h*spectra[:, names.index(label)]
            response = observer*samples[product, :, None]
            path = folder/f"{key}.txt"
            np.savetxt(path, np.column_stack([grid, mass, response]), fmt="%.17g")
            record = json.loads(subprocess.check_output([str(executable.resolve()), str(path),
                                str(n), str(trials), str(repeats), "190177"]))
            (folder/f"{key}.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
            result = {"prepare_ms": record["prepare_ms"], "alias_ms": record["alias_ms"],
                      "guide_ms": record["guide_ms"]}
            for method in ("iid", "alias", "fixed", "aligned", "equal", "sweep", "guided", "guided_iid"):
                runs = [r for r in record["runs"] if r["method"] == method]
                ms = float(np.median([r["ms"] for r in runs]))
                mse = float(np.mean([r["mse"] for r in runs]))
                result[method] = {"ms": ms, "mse": mse,
                                  "bias": np.mean([r["bias"] for r in runs], axis=0).tolist(),
                                  "cost_ratio": ms*mse/(result["iid"]["ms"]*result["iid"]["mse"])
                                  if method != "iid" else 1.}
            if (not result["sweep"]["mse"] == result["equal"]["mse"] == result["guided"]["mse"]
                    or result["iid"]["mse"] != result["guided_iid"]["mse"]):
                raise AssertionError("lookup disagrees with binary search")
            results[key] = result
    (folder/"summary.json").write_text(json.dumps(results, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("out/spectral"))
    parser.add_argument("--budget", type=int, default=256)
    parser.add_argument("--cpu", type=Path, help="optional rt_spectral_bands_probe executable")
    parser.add_argument("--trials", type=int, default=4096)
    parser.add_argument("--repeats", type=int, default=7)
    args = parser.parse_args()
    if args.budget < 2 or args.budget & (args.budget-1):
        parser.error("use a power-of-two budget of at least 2")
    print(json.dumps(audit(args.out, args.budget), indent=2))
    if args.cpu is not None:
        run_cpu(args.out, args.cpu, args.budget, args.trials, args.repeats)
