"""Physically based emission lights rendered with the DXR path tracer.

Models (led-research 01-05):
- incandescent: blackbody 2856 K (dim p=0.25 -> 2019.5 K), absolute Planck radiance.
- fluorescent: Hg lines + 3 phosphor bands (02), scaled to 11,000 cd/m^2 surface luminance.
- LED: 450 nm pump + 2 phosphor lobes (03), scaled to 2,900 cd/m^2 (panel).
- neon: Ne I visible lines, optically thin, upper-level Boltzmann kT = 0.2 eV (05),
  scaled to 1,000 cd/m^2, mapped into sRGB without changing luminance.

XYZ = 683 * integral SPD * cmf dlambda [cd/m^2]; linear sRGB = M @ XYZ.
The emitter radiance is the (gamut-mapped) linear RGB in cd/m^2.  PNG previews use a
luminance Reinhard tone map that keeps chromaticity and an sRGB encoding; the exposure
is only for display and is recorded in the report.
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import emission_lights as el

ROOT = Path(__file__).resolve().parents[1]

# Ne I 380-780 nm (NIST ASD 5.12, 2026-12-24), 187 lines with A_ki, E_k, J_k.
# columns: wavelength [nm], A_ki [1/s], E_k [eV], J_k
NE_LINES = np.array([list(map(float, l.split())) for l in """
453.6300 4.290e+05 21.11401 1
453.7677 4.770e+05 21.11319 2
453.7754 8.160e+05 21.11314 2
470.2530 1.620e+05 21.01743 1
470.4395 2.100e+06 21.01638 2
470.8859 3.260e+06 21.01389 1
471.0065 4.090e+06 21.01321 0
488.4917 4.150e+05 21.11323 3
488.5097 1.020e+05 21.11314 2
495.5390 2.690e+05 21.11401 1
495.7034 1.060e+06 21.11319 2
495.7122 3.410e+05 21.11314 2
500.5159 4.370e+05 21.11323 3
500.5347 1.530e+05 21.11314 2
503.1348 1.340e+06 21.01866 3
503.1509 9.800e+04 21.01858 2
503.6002 2.080e+05 21.01638 2
503.7593 2.260e+05 21.01561 3
503.7751 4.440e+06 21.01552 4
507.4046 6.000e+04 21.01866 3
507.4201 1.420e+06 21.01858 2
507.6597 2.860e+05 21.01743 1
507.8769 8.600e+04 21.01638 2
508.0383 3.390e+06 21.01561 3
508.3977 1.250e+05 21.01389 1
511.3672 8.670e+05 20.80551 1
511.6503 2.590e+06 20.80417 2
511.7025 9.600e+04 20.80392 2
512.0506 3.470e+05 21.11401 1
512.2256 1.960e+06 21.11319 2
512.2361 6.300e+05 21.11314 2
514.4938 3.290e+06 21.11323 3
514.5135 7.810e+05 21.11314 2
515.1961 1.710e+06 21.01858 2
515.4427 1.290e+06 21.01743 1
515.6667 1.510e+05 21.01638 2
515.8902 1.120e+06 21.11401 1
516.3485 4.080e+05 21.01321 0
519.1322 8.660e+05 21.11401 1
519.3125 9.150e+05 21.11319 2
519.3224 1.580e+06 21.11314 2
520.3896 2.310e+06 21.01866 3
520.8865 1.430e+06 21.01638 2
521.0567 4.380e+05 21.01561 3
521.4339 4.390e+05 21.01389 1
532.6396 5.490e+05 20.70871 1
533.0672 6.940e+05 21.01858 2
533.0778 5.300e+06 20.70679 2
533.3308 4.700e+05 21.01743 1
533.5710 5.200e+04 21.01638 2
534.1094 7.740e+06 20.70230 1
534.3283 9.760e+06 20.70135 0
535.5164 3.350e+05 21.01866 3
535.5339 1.180e+05 21.01858 2
536.0427 1.890e+05 21.01638 2
536.2233 6.900e+04 21.01561 3
536.6217 8.700e+04 21.01389 1
537.4975 6.440e+05 21.01743 1
538.3246 1.800e+05 21.01389 1
540.0562 9.000e+05 18.96595 0
541.2649 3.010e+05 21.01638 2
541.8558 3.780e+05 21.01389 1
542.0155 4.330e+05 21.01321 0
543.3651 2.830e+05 20.66277 1
544.8509 4.650e+05 20.65655 0
556.2442 1.430e+05 20.80417 2
556.2766 9.880e+05 20.80404 3
556.3053 1.020e+05 20.80392 2
565.2566 7.370e+05 20.80551 1
565.6026 3.660e+05 20.80417 2
565.6659 2.950e+06 20.80392 2
566.2549 5.310e+05 20.57056 1
568.9816 1.410e+06 20.56007 2
571.8880 2.540e+05 20.80417 2
571.9225 9.840e+05 20.80404 3
571.9530 1.960e+05 20.80392 2
574.8298 3.340e+06 20.71140 3
574.8645 2.530e+05 20.71126 2
576.0589 5.060e+05 20.70679 2
576.4053 5.500e+05 20.70550 3
576.4419 1.120e+07 20.70537 4
577.0307 4.040e+05 21.11401 1
580.4090 1.880e+05 20.71140 3
580.4450 3.600e+06 20.71126 2
581.1407 7.370e+05 20.70871 1
581.6622 1.730e+05 20.70679 2
582.0156 8.600e+06 20.70550 3
582.8906 2.870e+05 20.70230 1
585.2488 6.150e+07 18.96595 0
586.8416 8.260e+05 20.80551 1
587.2145 6.690e+05 20.80417 2
587.2827 6.070e+06 20.80392 2
588.1895 1.150e+07 18.72638 1
589.8329 2.010e+05 20.80551 1
590.2094 7.350e+05 20.80417 2
590.2462 8.560e+06 20.80404 3
590.2784 1.250e+06 20.80392 2
590.6429 4.510e+06 20.71126 2
591.3633 3.190e+06 20.70871 1
591.8907 2.970e+06 20.80551 1
591.9029 4.150e+05 20.70679 2
593.4452 1.080e+06 20.70135 0
593.9315 2.000e+05 20.66277 1
594.4834 1.130e+07 18.70407 2
596.1623 2.280e+06 20.80551 1
596.5471 6.410e+06 20.80417 2
596.6179 2.420e+05 20.80392 2
597.4627 6.060e+06 20.71140 3
597.5534 3.510e+06 18.69336 1
598.2375 9.900e+04 20.70871 1
598.7907 3.630e+06 20.70679 2
599.1648 1.180e+06 20.70550 3
600.0928 1.140e+06 20.70230 1
602.9997 5.610e+06 18.72638 1
604.2013 1.560e+05 21.01743 1
604.6135 2.260e+05 20.66277 1
606.4536 1.640e+06 20.65655 0
607.4338 6.030e+07 18.71138 0
609.6163 1.810e+07 18.70407 2
611.8019 6.090e+05 20.66277 1
612.8450 6.700e+05 18.69336 1
614.2508 1.640e+06 20.71126 2
614.3063 2.820e+07 18.63679 2
615.0299 1.330e+06 20.70871 1
615.6138 1.720e+05 20.70679 2
616.3594 1.460e+07 18.72638 1
617.2816 4.270e+05 20.70135 0
617.4883 7.520e+05 20.71140 3
617.5284 3.000e+05 20.71126 2
618.2146 3.720e+06 20.56007 2
618.3157 1.180e+05 20.70871 1
618.9065 5.880e+05 20.70679 2
619.3066 1.800e+05 20.70550 3
620.2974 2.440e+05 20.70230 1
620.5778 1.520e+06 20.70871 1
621.3876 2.850e+06 20.57056 1
621.7281 6.370e+06 18.61271 1
622.5735 6.190e+05 20.70230 1
624.6729 7.970e+05 20.56007 2
625.8788 6.060e+05 20.70679 2
626.6495 2.490e+07 18.69336 1
627.3014 9.940e+05 20.70230 1
627.6033 1.250e+06 20.70135 0
629.3745 6.390e+05 20.66277 1
630.4789 4.160e+06 18.63679 2
631.3686 3.400e+06 20.65655 0
632.8165 3.390e+06 20.66277 1
633.0889 1.460e+06 20.57056 1
633.4428 1.610e+07 18.57584 2
635.1853 3.450e+05 20.66277 1
636.4996 1.600e+05 20.56007 2
638.2991 3.210e+07 18.61271 1
640.1076 1.390e+06 20.66277 1
640.2248 5.149e+07 18.55511 3
640.9747 1.410e+06 20.57056 1
642.1704 2.100e+06 20.65655 0
644.4712 1.160e+06 20.56007 2
650.6528 3.000e+07 18.57584 2
653.2882 1.080e+07 18.61271 1
659.8953 2.320e+07 18.72638 1
660.2901 4.760e+05 20.57056 1
664.0009 6.210e+04 20.56007 2
664.0800 3.800e+03 20.57056 1
665.2092 2.900e+05 18.71138 0
666.6892 3.570e+05 20.57056 1
667.8277 2.330e+07 18.70407 2
671.7043 2.170e+07 18.69336 1
672.1134 5.150e+04 20.57056 1
673.8032 1.250e+06 20.80551 1
675.9582 1.600e+05 20.56007 2
692.9467 1.740e+07 18.63679 2
702.4050 1.890e+06 18.61271 1
703.2413 2.660e+07 18.38162 1
705.1292 2.380e+06 20.13946 1
705.9108 7.460e+06 20.13751 2
706.4762 3.400e+04 20.13611 2
711.2307 6.280e+05 20.70871 1
713.8540 2.200e+05 20.70230 1
717.3938 2.870e+06 18.57584 2
724.5167 1.010e+07 18.38162 1
730.4842 2.550e+05 20.66277 1
743.8898 2.470e+06 18.38162 1
747.2438 2.960e+06 20.04039 1
748.8871 2.310e+07 20.03675 2
753.5774 3.060e+07 20.02645 1
754.4044 3.870e+07 20.02464 0
772.4623 1.580e+05 20.57056 1
""".strip().splitlines()])

KT_NE = 0.2
LX = np.array([0.2126, 0.7152, 0.0722])


def fmt(v):
    return " ".join(f"{float(x):.9g}" for x in v)


def unit(v):
    v = np.asarray(v, dtype=np.float64)
    return v / np.linalg.norm(v)


def gamut_map(rgb):
    """Add D65 white and rescale so the colour sits on the sRGB boundary (keeps Y)."""
    rgb = np.asarray(rgb, dtype=float)
    t = max(0.0, -float(rgb.min()))
    Y = float(rgb @ LX)
    return (rgb + t) / (1.0 + t / Y), t


def neon_xyz_unit():
    wl, a, ek, jk = NE_LINES.T
    w = (2.0 * jk + 1.0) * a * np.exp(-ek / KT_NE) / wl
    x, y, z = el.cmf(wl)
    return np.array([np.sum(w * x), np.sum(w * y), np.sum(w * z)])


def build_lights():
    """Return {key: dict} with physical radiance RGB [cd/m^2]."""
    base = el.build_models()
    lights = {}

    def add(key, name, xyz_unit, absolute=False, luminance=None):
        Lv_unit = 683.0 * xyz_unit[1]
        if absolute:
            scale = 1.0
            XYZ = 683.0 * xyz_unit
        else:
            scale = luminance / Lv_unit
            XYZ = 683.0 * xyz_unit * scale
        rgb_raw = el.RGB_FROM_XYZ @ XYZ
        rgb, t = gamut_map(rgb_raw)
        x, y = el.xy_of(XYZ)
        mx, my = el.xy_of(el.XYZ_FROM_RGB @ rgb)
        lights[key] = dict(name=name, luminance=float(XYZ[1]), xy=(float(x), float(y)),
                           rgb_raw=rgb_raw, rgb=rgb, white_added=float(t),
                           xy_mapped=(float(mx), float(my)), scale=float(scale))

    add("incandescent", "白熱灯 2856 K 黒体 (ε=1)", el.xyz_of(base["incandescent"]["spd"]), absolute=True)
    add("incandescent_dim", "白熱灯 2856 K 調光 p=0.25 (2019.5 K)",
        el.xyz_of(base["incandescent_dim"]["spd"]), absolute=True)
    add("fluorescent", "蛍光灯モデル (4000 K 相当)", el.xyz_of(base["fluorescent"]["spd"]),
        luminance=11000.0)
    add("led", "白色 LED (450 nm ポンプ)", el.xyz_of(base["led"]["spd"]), luminance=2900.0)
    add("neon", "ネオン管 (Ne I 輝線, kT_exc = 0.2 eV)", neon_xyz_unit(), luminance=1000.0)
    return lights


# ---------------------------------------------------------------- scenes
ROOM_CAMERA = ((0.0, 1.0, 4.3), (0.0, 1.0, 0.0), (0.0, 1.0, 0.0), 32.0)
WHITE_RECT = (-0.6, 1.5, 0.6, 1.8)  # on the back wall z = -1
TUBE_Y, TUBE_Z = 1.65, -2.20
TUBE_X0, TUBE_X1 = -1.1, 1.1
TUBE_R = 0.022
TUBE_SIDES = 32
NEON_CAMERA = ((0.85, 1.30, 2.70), (-0.10, 1.10, -1.70), (0.0, 1.0, 0.0), 42.0)
NEON_ROI = (-0.5, 1.05, 0.5, 1.25, -2.5)  # back wall below the tube


def write_room_scene(path, size, lamp_rgb):
    w, h = size
    lines = [
        f"size {w} {h}",
        "camera 0 1 4.3  0 1 0  0 1 0  32",
        "material wall diffuse 0.8 0.8 0.8",
        "material lamp light " + fmt(lamp_rgb),
        "quad wall -1 0 1  2 0 0  0 0 -2",
        "quad wall -1 0 -1  2 0 0  0 2 0",
        "quad wall -1 0 1  0 0 -2  0 2 0",
        "quad wall 1 0 -1  0 0 2  0 2 0",
        "quad wall -1 2 -1  2 0 0  0 0 2",
        "quad lamp -0.3 1.98 -0.3  0.6 0 0  0 0 0.6",
    ]
    Path(path).write_text("\n".join(lines) + "\n")


def tube_quads():
    th = np.arange(TUBE_SIDES) * (2.0 * np.pi / TUBE_SIDES)
    th1 = np.arange(1, TUBE_SIDES + 1) * (2.0 * np.pi / TUBE_SIDES)
    y = TUBE_Y + TUBE_R * np.cos(th)
    z = TUBE_Z + TUBE_R * np.sin(th)
    y1 = TUBE_Y + TUBE_R * np.cos(th1)
    z1 = TUBE_Z + TUBE_R * np.sin(th1)
    quads = []
    for k in range(TUBE_SIDES):
        p0 = (TUBE_X0, y[k], z[k])
        u = (0.0, y1[k] - y[k], z1[k] - z[k])
        v = (TUBE_X1 - TUBE_X0, 0.0, 0.0)
        quads.append((p0, u, v))
    return quads, y, z, y1, z1


def box_quads(x0, x1, y0, y1, z0, z1):
    return [
        ((x0, y0, z0), (x1 - x0, 0, 0), (0, 0, z1 - z0)),
        ((x0, y1, z0), (x1 - x0, 0, 0), (0, 0, z1 - z0)),
        ((x0, y0, z0), (x1 - x0, 0, 0), (0, y1 - y0, 0)),
        ((x0, y0, z1), (x1 - x0, 0, 0), (0, y1 - y0, 0)),
        ((x0, y0, z0), (0, y1 - y0, 0), (0, 0, z1 - z0)),
        ((x1, y0, z0), (0, y1 - y0, 0), (0, 0, z1 - z0)),
    ]


def write_neon_scene(path, size, neon_rgb):
    w, h = size
    lines = [
        f"size {w} {h}",
        "camera 0.85 1.30 2.70  -0.10 1.10 -1.70  0 1 0  42",
        "material wall diffuse 0.6 0.6 0.6",
        "material floor diffuse 0.35 0.35 0.35",
        "material ball diffuse 0.75 0.75 0.75",
        "material box diffuse 0.45 0.45 0.45",
        "material cap diffuse 0.02 0.02 0.02",
        "material neon light " + fmt(neon_rgb),
        "quad wall -2.5 0 -2.5  5 0 0  0 3 0",      # back wall z = -2.5
        "quad wall -2.5 0 -2.5  0 0 5  0 3 0",      # left wall x = -2.5
        "quad wall 2.5 0 -2.5  0 0 5  0 3 0",       # right wall x = 2.5
        "quad wall -2.5 3 -2.5  5 0 0  0 0 5",      # ceiling y = 3
        "quad floor -2.5 0 -2.5  5 0 0  0 0 5",     # floor y = 0
        "sphere ball 0.65 0.33 -1.55 0.33",
    ]
    for p0, u, v in box_quads(-1.75, -1.10, 0.0, 0.80, -1.65, -1.00):
        lines.append("quad box " + fmt(p0) + "  " + fmt(u) + "  " + fmt(v))
    quads, y, z, y1, z1 = tube_quads()
    for p0, u, v in quads:
        lines.append("quad neon " + fmt(p0) + "  " + fmt(u) + "  " + fmt(v))
    cy, cz = TUBE_Y, TUBE_Z
    for x_end in (TUBE_X0, TUBE_X1):
        for k in range(TUBE_SIDES):
            u = (0.0, y[k] - cy, z[k] - cz)
            v = (0.0, y1[k] - cy, z1[k] - cz)
            lines.append("triangle cap " + fmt((x_end, cy, cz)) + "  " + fmt(u) + "  " + fmt(v))
    Path(path).write_text("\n".join(lines) + "\n")


# ---------------------------------------------------------------- rendering / display
def render(exe, scene, pfm, spp, seed, depth, sobol=True, extra=()):
    cmd = [str(exe), str(scene), str(pfm), str(spp), str(seed), str(depth), *extra]
    if sobol:
        cmd += ["--camera-sobol", "--path-sobol"]
    t0 = time.perf_counter()
    result = subprocess.run(cmd, check=True, capture_output=True, text=True)
    wall_ms = (time.perf_counter() - t0) * 1000.0
    stats = json.loads(Path(str(pfm) + ".json").read_text())
    return el.read_pfm(pfm), stats, wall_ms, result.stdout.strip()


def srgb_encode(x):
    x = np.clip(x, 0.0, 1.0)
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.power(x, 1.0 / 2.4) - 0.055)


def luminance(img):
    return img @ LX


def auto_exposure(img, target=0.18):
    L = np.maximum(luminance(img.reshape(-1, 3)).reshape(img.shape[:2]), 1e-12)
    med = float(np.median(L))
    return (target / med if med > 0 else 1.0), med


def display(img, exposure):
    """Luminance Reinhard: scale all channels by e/(1 + Y e), so chromaticity is kept."""
    Y = luminance(img)
    scale = exposure / (1.0 + Y * exposure)
    return np.uint8(np.clip(srgb_encode(img * scale[..., None]) * 255.0 + 0.5, 0, 255))


def roi_stats(img, camera, rect, inset=2.0):
    mean, (ix0, ix1, iy0, iy1) = el.roi_mean(img, camera, rect, inset=inset)
    block = img[iy0:iy1, ix0:ix1].reshape(-1, 3)
    return mean, block.std(axis=0), (ix0, ix1, iy0, iy1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("renderer", type=Path, help="rt_dxr executable")
    parser.add_argument("--cpu", type=Path, default=None, help="optional rt_render for a cross-check")
    parser.add_argument("--out", type=Path, default=ROOT / "out" / "emission_gpu")
    parser.add_argument("--measurements", type=Path, help="also write the result JSON here")
    parser.add_argument("--size", type=int, nargs=2, default=(1024, 1024), metavar=("W", "H"))
    parser.add_argument("--neon-size", type=int, nargs=2, default=(1920, 1080), metavar=("W", "H"))
    parser.add_argument("--spp", type=int, default=256)
    parser.add_argument("--seed", type=int, default=4242)
    parser.add_argument("--depth", type=int, default=4)
    args = parser.parse_args()

    renderer = args.renderer.resolve()
    out = args.out
    scenes = out / "scenes"
    scenes.mkdir(parents=True, exist_ok=True)
    lights = build_lights()
    report = {}

    print("### 1. 物理的な発光モデル (絶対測光値)")
    print()
    print("| モデル | 面輝度 [cd/m²] | 色度 x | 色度 y | 線形 RGB [cd/m²] | 色域写像で加えた白 |")
    print("|---|---|---|---|---|---|")
    for key, d in lights.items():
        r = d["rgb"]
        print("| {} | {:.0f} | {:.4f} | {:.4f} | ({:.4g}, {:.4g}, {:.4g}) | {:.4f} |".format(
            d["name"], d["luminance"], d["xy"][0], d["xy"][1], r[0], r[1], r[2], d["white_added"]))
    print()
    if lights["neon"]["white_added"] > 0:
        print("ネオン: 線形 RGB (Y=1) = ({:.4f}, {:.4f}, {:.4f}) は sRGB の外 (G < 0)。".format(
            *(lights["neon"]["rgb_raw"] / lights["neon"]["luminance"])))
        print("白を加えて輝度を保つ写像で ({:.4f}, {:.4f}, {:.4f}) (Y=1)、色度 ({:.4f}, {:.4f})。".format(
            *(lights["neon"]["rgb"] / lights["neon"]["luminance"]),
            lights["neon"]["xy_mapped"][0], lights["neon"]["xy_mapped"][1]))
        print()

    # ---------------- high-resolution renders
    print("### 2. DXR (GPU) 高解像度レンダリング ({} spp, seed {}, 深さ {})".format(
        args.spp, args.seed, args.depth))
    print()
    print("| 画像 | 解像度 | 表示露出 [s] | 中央値輝度 [cd/m²] | GPU dispatch [ms] | AS 構築 [ms] | 実時間 [ms] |")
    print("|---|---|---|---|---|---|---|")
    renders = {}

    def do_render(name, scene, size, camera, exposure_target=0.18):
        pfm = out / f"{name}.pfm"
        img, stats, wall_ms, msg = render(renderer, scene, pfm, args.spp, args.seed, args.depth)
        exp, median = auto_exposure(img, exposure_target)
        png = out / f"{name}.png"
        Image.fromarray(display(img, exp)).save(png)
        row = dict(file=png.name, size=list(size), spp=args.spp, seed=args.seed,
                   depth=args.depth, exposure=float(exp), median_luminance=median,
                   gpu_dispatch_ms=stats.get("gpu_dispatch_ms"),
                   gpu_as_build_ms=stats.get("gpu_as_build_ms"),
                   wall_ms=wall_ms, adapter=stats.get("adapter"),
                   mean_luminance=float(luminance(img).mean()), camera=list(camera))
        renders[name] = row
        print("| {} | {}x{} | {:.3e} | {:.3g} | {:.2f} | {:.2f} | {:.0f} |".format(
            name, size[0], size[1], exp, median, row["gpu_dispatch_ms"] or 0.0,
            row["gpu_as_build_ms"] or 0.0, wall_ms))
        return img, row

    room_keys = ["incandescent", "incandescent_dim", "fluorescent", "led"]
    room_imgs = {}
    for key in room_keys:
        scene = scenes / f"room_{key}.rt"
        write_room_scene(scene, args.size, lights[key]["rgb"])
        img, row = do_render(f"room_{key}", scene, args.size, ROOM_CAMERA)
        room_imgs[key] = img
    neon_scene = scenes / "neon_room.rt"
    write_neon_scene(neon_scene, args.neon_size, lights["neon"]["rgb"])
    neon_img, _ = do_render("neon_room", neon_scene, args.neon_size, NEON_CAMERA, exposure_target=0.05)
    print()

    # ---------------- checks on the rendered images
    print("### 3. 描画画像の検証 (壁の色度と輝度)")
    print()
    print("| 項目 | 期待 | 描画 | 差 |")
    print("|---|---|---|---|")
    checks = {}
    for key in room_keys:
        d = lights[key]
        mean, std, rect = roi_stats(room_imgs[key], ROOM_CAMERA, (*WHITE_RECT, -1.0))
        mx, my = el.xy_of(el.XYZ_FROM_RGB @ mean)
        diff = abs(mx - d["xy"][0]) + abs(my - d["xy"][1])
        checks[f"room_{key}_xy_diff"] = float(diff)
        print("| {} の壁の色度差 \\|dx\\|+\\|dy\\| | ({:.5f}, {:.5f}) | ({:.5f}, {:.5f}) | {:.2e} |".format(
            d["name"], d["xy"][0], d["xy"][1], mx, my, diff))
        assert diff < 2e-3, (key, diff, std)

    Y_full = float(luminance(roi_stats(room_imgs["incandescent"], ROOM_CAMERA, (*WHITE_RECT, -1.0))[0]))
    Y_dim = float(luminance(roi_stats(room_imgs["incandescent_dim"], ROOM_CAMERA, (*WHITE_RECT, -1.0))[0]))
    Y_ratio_meas = Y_dim / Y_full
    Y_ratio_pred = lights["incandescent_dim"]["luminance"] / lights["incandescent"]["luminance"]
    checks["dim_Y_ratio_pred"] = float(Y_ratio_pred)
    checks["dim_Y_ratio_measured"] = float(Y_ratio_meas)
    print("| 白熱灯 調光の輝度比 (描画) | {:.5f} | {:.5f} | {:.2%} |".format(
        Y_ratio_pred, Y_ratio_meas, abs(Y_ratio_meas - Y_ratio_pred) / Y_ratio_pred))
    assert abs(Y_ratio_meas - Y_ratio_pred) / Y_ratio_pred < 0.02

    dn = lights["neon"]
    mean_n, std_n, rect_n = roi_stats(neon_img, NEON_CAMERA, NEON_ROI)
    mx, my = el.xy_of(el.XYZ_FROM_RGB @ mean_n)
    diff_n = abs(mx - dn["xy_mapped"][0]) + abs(my - dn["xy_mapped"][1])
    exp_ratio = dn["rgb"] / dn["rgb"][0]
    meas_ratio = mean_n / mean_n[0]
    checks["neon_wall_xy_diff"] = float(diff_n)
    checks["neon_wall_rgb_ratio_expected"] = list(map(float, exp_ratio))
    checks["neon_wall_rgb_ratio_measured"] = list(map(float, meas_ratio))
    checks["neon_roi_pixels"] = [int(rect_n[1] - rect_n[0]), int(rect_n[3] - rect_n[2])]
    print("| ネオン管の壁の色度差 \\|dx\\|+\\|dy\\| | ({:.5f}, {:.5f}) | ({:.5f}, {:.5f}) | {:.2e} |".format(
        dn["xy_mapped"][0], dn["xy_mapped"][1], mx, my, diff_n))
    print("| ネオン管の壁の R:G:B 比 (期待) | (1, {:.3f}, {:.3f}) | (1, {:.3f}, {:.3f}) | — |".format(
        exp_ratio[1], exp_ratio[2], meas_ratio[1], meas_ratio[2]))
    print("| ネオン管の壁の ROI | — | {}x{} px | — |".format(
        checks["neon_roi_pixels"][0], checks["neon_roi_pixels"][1]))
    print()
    assert abs(mx - dn["xy_mapped"][0]) + abs(my - dn["xy_mapped"][1]) < 3e-3, (mx, my, std_n)
    assert meas_ratio[1] < 1e-3 and abs(meas_ratio[2] - exp_ratio[2]) < 0.05 * max(exp_ratio[2], 1e-3), meas_ratio

    # optional CPU cross-check on the LED room
    if args.cpu is not None and args.cpu.exists():
        print("### 4. CPU (rt_render) との照合: LED の部屋, 64x64, {} spp, 同じ seed".format(args.spp))
        print()
        scene = scenes / "room_led_small.rt"
        write_room_scene(scene, (64, 64), lights["led"]["rgb"])
        cpu_img, _, _, _ = render(args.cpu, scene, out / "room_led_small_cpu.pfm",
                                  args.spp, args.seed, args.depth)
        gpu_img, _, _, _ = render(renderer, scene, out / "room_led_small_gpu.pfm",
                                  args.spp, args.seed, args.depth)
        rel_rmse = float(np.sqrt(((gpu_img - cpu_img) ** 2).mean()) / np.sqrt((cpu_img ** 2).mean()))
        mean_rel = float(np.max(np.abs(gpu_img.mean(axis=(0, 1)) - cpu_img.mean(axis=(0, 1)))
                                / cpu_img.mean(axis=(0, 1))))
        checks["cpu_gpu_relative_rmse"] = rel_rmse
        checks["cpu_gpu_mean_relative"] = mean_rel
        print("| 項目 | 値 |")
        print("|---|---|")
        print("| 全画面 相対 RMSE | {:.3e} |".format(rel_rmse))
        print("| 平均 RGB の最大相対差 | {:.3e} |".format(mean_rel))
        print()
        assert mean_rel < 1e-3, mean_rel

    print("assert: すべて通過")

    # ---------------- contact sheet
    tiles = []
    for key in room_keys:
        tiles.append((f"{key}  ({lights[key]['luminance']:.3g} cd/m2)", room_imgs[key], renders[f"room_{key}"]["exposure"]))
    tiles.append(("neon_room  ({:.0f} cd/m2, Ne lines)".format(lights["neon"]["luminance"]),
                  neon_img, renders["neon_room"]["exposure"]))
    tile_w, tile_h = 640, 420
    sheet = Image.new("RGB", (tile_w * 2, (tile_h + 20) * 3), "black")
    draw = ImageDraw.Draw(sheet)
    for i, (label, img, exp) in enumerate(tiles):
        pil = Image.fromarray(display(img, exp))
        pil.thumbnail((tile_w, tile_h - 20), Image.Resampling.LANCZOS)
        cx, cy = (i % 2) * tile_w, (i // 2) * (tile_h + 20)
        draw.text((cx + 4, cy + 3), label, fill="white")
        sheet.paste(pil, (cx + (tile_w - pil.width) // 2, cy + 20))
    sheet.save(out / "_sheet.png")

    report = dict(
        settings=dict(spp=args.spp, seed=args.seed, depth=args.depth,
                      room_size=list(args.size), neon_size=list(args.neon_size),
                      kT_ne=KT_NE, renderer=str(renderer), cpu=str(args.cpu) if args.cpu else None),
        light_models={k: dict(name=v["name"], luminance_cd_m2=v["luminance"],
                              xy=list(v["xy"]), xy_mapped=list(v["xy_mapped"]),
                              rgb_cd_m2=list(map(float, v["rgb"])),
                              rgb_raw_cd_m2=list(map(float, v["rgb_raw"])),
                              white_added=v["white_added"], scale=v["scale"])
                      for k, v in lights.items()},
        renders=renders,
        checks=checks,
    )
    (out / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    if args.measurements:
        args.measurements.parent.mkdir(parents=True, exist_ok=True)
        args.measurements.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
