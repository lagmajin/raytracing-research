"""Render the emission models from led-research in the CPU path tracer.

The light spectra are encoded as linear sRGB light colors and rendered as
area lights.  Checks compare rendered pixels with the spectral predictions:
incandescent dimming, fluorescent metamerism, LED PWM / pump shift and a
polygonal neon tube against the line-light irradiance model.
"""
import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]

# ---------------------------------------------------------------- spectra
h = 6.62607015e-34
c = 2.99792458e8
kB = 1.380649e-23


def g(lam, mu, s_lo, s_hi=None):
    s = s_lo if s_hi is None else np.where(lam < mu, s_lo, s_hi)
    return np.exp(-0.5 * ((lam - mu) / s) ** 2)


def cmf(lam):
    x = (1.056 * g(lam, 599.8, 37.9, 31.0) + 0.362 * g(lam, 442.0, 16.0, 26.7)
         - 0.065 * g(lam, 501.1, 20.4, 26.2))
    y = 0.821 * g(lam, 568.8, 46.9, 40.5) + 0.286 * g(lam, 530.9, 16.3, 31.1)
    z = 1.217 * g(lam, 437.0, 11.8, 36.0) + 0.681 * g(lam, 459.0, 26.0, 13.8)
    return x, y, z


def planck_nm(lam_nm, T):
    lam = lam_nm * 1e-9
    return (2 * h * c**2 / lam**5) / np.expm1(h * c / (lam * kB * T)) * 1e-9


LAM = np.arange(360.0, 831.0, 1.0)


def xyz_of(spd):
    x, y, z = cmf(LAM)
    return np.array([np.trapezoid(spd * x, LAM),
                     np.trapezoid(spd * y, LAM),
                     np.trapezoid(spd * z, LAM)])


def xy_of(XYZ):
    s = XYZ.sum()
    return XYZ[0] / s, XYZ[1] / s


def cct_mccamy(x, y):
    n = (x - 0.3320) / (y - 0.1858)
    return -437.0 * n**3 + 3601.0 * n**2 - 6861.0 * n + 5514.31


# Linear sRGB (D65) matrix.  Same convention as Mitsuba's rgb emitter.
RGB_FROM_XYZ = np.array([[3.2406, -1.5372, -0.4986],
                         [-0.9689, 1.8758, 0.0415],
                         [0.0557, -0.2040, 1.0570]])
XYZ_FROM_RGB = np.linalg.inv(RGB_FROM_XYZ)


def rgb_y1(XYZ):
    """Linear RGB normalized to luminance Y = 1."""
    return RGB_FROM_XYZ @ (XYZ / XYZ[1])


def xy_of_rgb(rgb):
    return xy_of(XYZ_FROM_RGB @ rgb)


def build_models():
    m = {}
    # Incandescent: 2856 K blackbody and dimming p = 0.25 -> T = T0 p^(1/4).
    T0 = 2856.0
    spd_inc = planck_nm(LAM, T0)
    XYZ_inc = xyz_of(spd_inc)
    p = 0.25
    T_dim = T0 * p**0.25
    XYZ_dim = xyz_of(planck_nm(LAM, T_dim))
    m["incandescent"] = dict(name="白熱灯 2856 K", spd=spd_inc, XYZ=XYZ_inc, T=T0)
    m["incandescent_dim"] = dict(name="白熱灯 調光 p=0.25 (2019.5 K)", spd=planck_nm(LAM, T_dim),
                                XYZ=XYZ_dim, T=T_dim, p=p, scale_ref=XYZ_inc[1])

    # Fluorescent: Hg lines (25% of Y) + 3 phosphor bands matched to 4000 K.
    XYZ_ref4000 = xyz_of(planck_nm(LAM, 4000.0))
    P_blue = np.exp(-0.5 * ((LAM - 450.0) / 22.0) ** 2)
    P_green = np.exp(-0.5 * ((LAM - 545.0) / 25.0) ** 2)
    P_red = np.exp(-0.5 * ((LAM - 610.0) / 30.0) ** 2)
    Hg = np.zeros_like(LAM)
    for lam_k, a_k in [(404.7, 0.5), (435.8, 1.0), (546.1, 1.5), (578.0, 1.0)]:
        Hg += a_k * np.exp(-0.5 * ((LAM - lam_k) / 0.8) ** 2)
    XYZ_P = np.array([xyz_of(p) for p in (P_blue, P_green, P_red)]).T
    XYZ_Hg = xyz_of(Hg)
    w_Hg = 0.25 * XYZ_ref4000[1] / XYZ_Hg[1]
    w_P = np.linalg.solve(XYZ_P, XYZ_ref4000 - w_Hg * XYZ_Hg)
    spd_fl = w_P[0] * P_blue + w_P[1] * P_green + w_P[2] * P_red + w_Hg * Hg
    XYZ_fl = xyz_of(spd_fl)
    m["blackbody4000"] = dict(name="黒体 4000 K", spd=planck_nm(LAM, 4000.0), XYZ=XYZ_ref4000, T=4000.0)
    m["fluorescent"] = dict(name="蛍光灯モデル (4000 K 相当)", spd=spd_fl, XYZ=XYZ_fl, w_P=w_P, w_Hg=w_Hg)

    # LED: 450 nm pump + two phosphor lobes, phosphor ratio set to y = 0.3290.
    sigma_pump = 11.0
    phos_ref = 0.6 * g(LAM, 545.0, 40.0) + 0.4 * g(LAM, 615.0, 55.0)

    def pump_spd(center):
        return g(LAM, center, sigma_pump)

    def ref_spd(r, pump_center=450.0):
        return pump_spd(pump_center) + r * phos_ref

    def chroma_y(r):
        return xy_of(xyz_of(ref_spd(r)))[1]

    lo, hi = 0.01, 50.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if chroma_y(mid) < 0.3290:
            lo = mid
        else:
            hi = mid
    r_white = 0.5 * (lo + hi)
    spd_led = ref_spd(r_white)
    XYZ_led = xyz_of(spd_led)
    XYZ_led_shift = xyz_of(ref_spd(r_white, 455.0))
    m["led"] = dict(name="白色 LED (450 nm ポンプ)", spd=spd_led, XYZ=XYZ_led, r=r_white)
    m["led_shift"] = dict(name="白色 LED ポンプ +5 nm (455 nm)", spd=ref_spd(r_white, 455.0),
                          XYZ=XYZ_led_shift, r=r_white)
    return m


# ---------------------------------------------------------------- image io
def read_pfm(path):
    with Path(path).open("rb") as f:
        assert f.readline().strip() == b"PF"
        w, h = map(int, f.readline().split())
        scale = float(f.readline())
        data = np.frombuffer(f.read(), dtype="<f4" if scale < 0 else ">f4")
    img = data.reshape(h, w, 3)[::-1].astype(np.float64) * abs(scale)
    return img


def write_pfm(path, img):
    img = np.asarray(img, dtype="<f4")
    with Path(path).open("wb") as f:
        f.write(f"PF\n{img.shape[1]} {img.shape[0]}\n-1.0\n".encode())
        f.write(img[::-1].tobytes())


def run(cmd):
    return subprocess.run([str(x) for x in cmd], check=True, capture_output=True, text=True)


def render(renderer, scene, pfm, spp, seed, depth, sobol=True, extra=()):
    cmd = [renderer, scene, pfm, spp, seed, depth, *extra]
    if sobol:
        cmd += ["--camera-sobol", "--path-sobol"]
    result = run(cmd)
    stats = json.loads(Path(str(pfm) + ".json").read_text())
    stats["_wall_ms"] = None
    return read_pfm(pfm), stats, result.stdout.strip()


# ---------------------------------------------------------------- scenes
ROOM_CAMERA = ((0.0, 1.0, 4.3), (0.0, 1.0, 0.0), (0.0, 1.0, 0.0), 32.0)
ROOM_SIZE = 64
PATCH_CENTERS = [430.0, 460.0, 490.0, 520.0, 545.0, 580.0, 610.0, 650.0]
PATCH_XY = []
for row, cy in enumerate((0.75, 1.15)):
    for cx in (-0.6, -0.2, 0.2, 0.6):
        PATCH_XY.append((cx - 0.15, cy - 0.15, 0.3, 0.3))
PATCH_Z = -0.97
WHITE_RECT = (-0.6, 1.5, 0.6, 1.8)  # x0, y0, x1, y1 on the back wall z = -1


def fmt(v):
    return " ".join(f"{float(x):.9g}" for x in v)


def write_room_scene(path, lamp_rgb, patch_colors=()):
    lines = [
        f"size {ROOM_SIZE} {ROOM_SIZE}",
        "camera 0 1 4.3  0 1 0  0 1 0  32",
        "material white diffuse 0.8 0.8 0.8",
        "material lamp light " + fmt(lamp_rgb),
        "quad white -1 0 1  2 0 0  0 0 -2",
        "quad white -1 0 -1  2 0 0  0 2 0",
        "quad white -1 0 1  0 0 -2  0 2 0",
        "quad white 1 0 -1  0 0 2  0 2 0",
        "quad white -1 2 -1  2 0 0  0 0 2",
        "quad lamp -0.3 1.98 -0.3  0.6 0 0  0 0 0.6",
    ]
    for k, color in enumerate(patch_colors):
        x0, y0, w, h = PATCH_XY[k]
        lines.append("material patch%d diffuse %s" % (k, fmt(color)))
        lines.append(f"quad patch{k} {x0:.6g} {y0:.6g} {PATCH_Z}  {w:.6g} 0 0  0 {h:.6g} 0")
    Path(path).write_text("\n".join(lines) + "\n")


def unit(v):
    v = np.asarray(v, dtype=np.float64)
    return v / np.linalg.norm(v)


def project(point, camera, size):
    eye, target, up, fov = camera
    f = unit(np.asarray(target) - eye)
    right = unit(np.cross(f, up))
    up2 = np.cross(right, f)
    scale = math.tan(math.radians(fov) / 2.0)
    v = np.asarray(point, dtype=np.float64) - np.asarray(eye)
    z = float(np.dot(v, f))
    dx = float(np.dot(v, right)) / (z * scale)
    dy = float(np.dot(v, up2)) / (z * scale * size[1] / size[0])
    return (dx + 1.0) * size[0] / 2.0, (1.0 - dy) * size[1] / 2.0


def roi_mean(img, camera, rect, inset=1.0):
    x0, y0, x1, y1, z = rect
    h, w = img.shape[:2]
    pts = [project((x, y, z), camera, (w, h))
           for x in (x0, x1) for y in (y0, y1)]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    ix0 = int(math.ceil(min(xs) + inset))
    ix1 = int(math.floor(max(xs) - inset))
    iy0 = int(math.ceil(min(ys) + inset))
    iy1 = int(math.floor(max(ys) - inset))
    assert ix1 > ix0 and iy1 > iy0, (rect, ix0, ix1, iy0, iy1)
    return img[iy0:iy1, ix0:ix1].reshape(-1, 3).mean(axis=0), (ix0, ix1, iy0, iy1)


def lab_of(XYZ, white):
    t = XYZ / white
    eps = (6.0 / 29.0) ** 3
    f = np.where(t > eps, np.cbrt(t), t / (3.0 * (6.0 / 29.0) ** 2) + 4.0 / 29.0)
    return np.array([116.0 * f[1] - 16.0, 500.0 * (f[0] - f[1]), 200.0 * (f[1] - f[2])])


# ---------------------------------------------------------------- neon geometry
_NODES, _WEIGHTS = np.polynomial.legendre.leggauss(16)
_CYL_NODES, _CYL_WEIGHTS = np.polynomial.legendre.leggauss(1024)


def prism_quads(d, Z, R, M):
    th = np.arange(M) * (2.0 * np.pi / M)
    th1 = np.arange(1, M + 1) * (2.0 * np.pi / M)
    p0 = np.stack([d + R * np.cos(th), R * np.sin(th), -Z * np.ones(M)], axis=1)
    p1 = np.stack([d + R * np.cos(th1), R * np.sin(th1), -Z * np.ones(M)], axis=1)
    u = p1 - p0
    v = np.tile([0.0, 0.0, 2.0 * Z], (M, 1))
    return p0, u, v


def E_prism(d, Z, R, M, L=1.0):
    """Irradiance at the origin from an M-sided Lambertian tube (radiance L).

    Each face has its normal in the cross-section plane (n_z = 0), so the
    integral along z is analytic: int dz/(a^2+z^2)^2.  Only the cross-section
    direction needs Gauss-Legendre nodes.
    """
    p0, u, v = prism_quads(d, Z, R, M)
    n = np.cross(u, v)
    n = n / np.linalg.norm(n, axis=1)[:, None]
    s = 0.5 * (_NODES + 1.0)
    ws = 0.5 * _WEIGHTS
    q = p0[:, None, :] + u[:, None, :] * s[None, :, None]  # z ignored
    a2 = q[..., 0] ** 2 + q[..., 1] ** 2
    a = np.sqrt(a2)
    cos_l = np.einsum("fj,fsj->fs", n, -q)  # z term drops: n_z = 0
    cos_r = q[..., 0]  # receiver normal +x, z term drops
    Iz = Z / (a2 * (a2 + Z * Z)) + np.arctan(Z / a) / a**3
    integrand = np.maximum(cos_l, 0.0) * np.maximum(cos_r, 0.0) * Iz
    ulen = np.linalg.norm(u, axis=1)
    total = 0.0
    for f in range(M):
        total += ulen[f] * L * float(np.sum(ws * integrand[f]))
    return total


def _cyl_nodes(d, R):
    phi0 = np.arccos(R / d)
    return phi0 * _CYL_NODES, phi0 * _CYL_WEIGHTS


def E_cyl_inf(d, R, L=1.0):
    phi, w = _cyl_nodes(d, R)
    A = d * d + R * R - 2.0 * d * R * np.cos(phi)
    integrand = (d * np.cos(phi) - R) * (d - R * np.cos(phi)) / A**1.5
    return float(L * R * (np.pi / 2.0) * np.sum(w * integrand))


def E_cyl_fin(d, Z, R, L=1.0):
    phi, w = _cyl_nodes(d, R)
    A = d * d + R * R - 2.0 * d * R * np.cos(phi)
    Iz = Z / (A * (A + Z * Z)) + np.arctan(Z / np.sqrt(A)) / A**1.5
    integrand = (d * np.cos(phi) - R) * (d - R * np.cos(phi)) * Iz
    return float(L * R * np.sum(w * integrand))


TUBE_R = 0.5
TUBE_M = 32
TUBE_CAMERA = ((0.05, 0.0, 0.0), (0.0, 0.0, 0.0), (0.0, 1.0, 0.0), 10.0)
TUBE_SIZE = 64
WALL_ALBEDO = 0.8


def write_tube_scene(path, d, Z, R=TUBE_R, M=TUBE_M):
    lines = [
        f"size {TUBE_SIZE} {TUBE_SIZE}",
        "camera 0.05 0 0  0 0 0  0 1 0  10",
        f"material wall diffuse {WALL_ALBEDO} {WALL_ALBEDO} {WALL_ALBEDO}",
        "material lamp light 1 1 1",
        "quad wall 0 -6 -6  0 12 0  0 0 12",
    ]
    p0, u, v = prism_quads(d, Z, R, M)
    for f in range(M):
        lines.append("quad lamp " + fmt(p0[f]) + "  " + fmt(u[f]) + "  " + fmt(v[f]))
    Path(path).write_text("\n".join(lines) + "\n")


# ---------------------------------------------------------------- main study
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("renderer", type=Path, help="rt_render executable")
    parser.add_argument("--out", type=Path, default=ROOT / "out" / "emission_lights")
    parser.add_argument("--measurements", type=Path, help="also write the result JSON here")
    parser.add_argument("--spp", type=int, default=256)
    parser.add_argument("--seed", type=int, default=4242)
    parser.add_argument("--depth", type=int, default=4)
    parser.add_argument("--skip-mitsuba", action="store_true")
    args = parser.parse_args()
    renderer = args.renderer.resolve()
    out = args.out
    scenes_dir = out / "scenes"
    scenes_dir.mkdir(parents=True, exist_ok=True)
    report = {}

    models = build_models()
    T0 = 2856.0
    XYZ_inc = models["incandescent"]["XYZ"]
    XYZ_dim = models["incandescent_dim"]["XYZ"]
    XYZ_ref = models["blackbody4000"]["XYZ"]
    XYZ_fl = models["fluorescent"]["XYZ"]
    XYZ_led = models["led"]["XYZ"]
    XYZ_led_shift = models["led_shift"]["XYZ"]

    # Model identities from led-research 02/03.
    assert np.max(np.abs(XYZ_fl - XYZ_ref) / XYZ_ref) < 1e-9
    print("### 1. 分光モデルから線形 RGB への符号化")
    print()
    print("| モデル | x | y | 色温度 (McCamy) [K] | 線形 RGB (Y=1) |")
    print("|---|---|---|---|---|")
    light_rgb = {}
    for key in ("incandescent", "incandescent_dim", "blackbody4000", "fluorescent", "led", "led_shift"):
        d = models[key]
        x, y = xy_of(d["XYZ"])
        rgbl = rgb_y1(d["XYZ"]) if key != "incandescent_dim" else RGB_FROM_XYZ @ (XYZ_dim / XYZ_inc[1])
        light_rgb[key] = rgbl
        d["xy"] = (x, y)
        d["rgb"] = rgbl
        print("| {} | {:.5f} | {:.5f} | {:.0f} | ({:.4f}, {:.4f}, {:.4f}) |".format(
            d["name"], x, y, cct_mccamy(x, y), rgbl[0], rgbl[1], rgbl[2]))
    print()

    # ---------------- white room renders: expected vs rendered chromaticity
    LAMP_SCALE = 12.0
    rendered_xy = {}
    rendered_img = {}
    rendered_rois = {}
    print("### 2. 白い部屋で描いた光源色 (64x64, {} spp, seed {})".format(args.spp, args.seed))
    print()
    print("| モデル | 期待 x | 期待 y | 描画 x | 描画 y | |dx|+|dy| | 期待との差 |")
    print("|---|---|---|---|---|---|---|")
    for key in ("incandescent", "incandescent_dim", "fluorescent", "led", "led_shift"):
        d = models[key]
        lamp = LAMP_SCALE * light_rgb[key]
        scene = scenes_dir / f"room_{key}.rt"
        write_room_scene(scene, lamp)
        pfm = out / f"room_{key}.pfm"
        img, stats, msg = render(renderer, scene, pfm, args.spp, args.seed, args.depth)
        white, roi = roi_mean(img, ROOM_CAMERA, (*WHITE_RECT, -1.0))
        mx, my = xy_of(XYZ_FROM_RGB @ white)
        ex, ey = d["xy"]
        diff = abs(mx - ex) + abs(my - ey)
        rendered_xy[key] = (mx, my)
        rendered_img[key] = img
        rendered_rois[key] = roi
        print("| {} | {:.5f} | {:.5f} | {:.5f} | {:.5f} | {:.2e} | {:.2e} |".format(
            d["name"], ex, ey, mx, my, abs(ex - mx) + abs(ey - my), diff))
        assert diff < 5e-3, (key, diff)
    print()

    # ---------------- incandescent dimming
    print("### 3. 白熱灯の調光 (灰色体 p=0.25 → T=T0 p^(1/4), 全放射束 ∝ p)")
    print()
    white1, _ = roi_mean(rendered_img["incandescent"], ROOM_CAMERA, (*WHITE_RECT, -1.0))
    white_dim, _ = roi_mean(rendered_img["incandescent_dim"], ROOM_CAMERA, (*WHITE_RECT, -1.0))
    ratio_rgb = white_dim / white1
    pred_ratio = light_rgb["incandescent_dim"] / light_rgb["incandescent"]
    Y_meas = (XYZ_FROM_RGB @ white_dim)[1] / (XYZ_FROM_RGB @ white1)[1]
    Y_pred = XYZ_dim[1] / XYZ_inc[1]
    dxy_meas = abs(rendered_xy["incandescent_dim"][0] - rendered_xy["incandescent"][0]) + \
               abs(rendered_xy["incandescent_dim"][1] - rendered_xy["incandescent"][1])
    dxy_pred = abs(models["incandescent_dim"]["xy"][0] - models["incandescent"]["xy"][0]) + \
               abs(models["incandescent_dim"]["xy"][1] - models["incandescent"]["xy"][1])
    print("| 項目 | 期待 | 描画 | 相対差 |")
    print("|---|---|---|---|")
    print("| 輝度 Y 比 (p=0.25 / 1.0) | {:.5f} | {:.5f} | {:.2%} |".format(
        Y_pred, Y_meas, abs(Y_meas - Y_pred) / Y_pred))
    print("| 色度差 |dx|+|dy| (調光前後) | {:.4f} | {:.4f} | {:.2%} |".format(
        dxy_pred, dxy_meas, abs(dxy_meas - dxy_pred) / dxy_pred))
    print("| チャンネル比 R | {:.5f} | {:.5f} | {:.2%} |".format(pred_ratio[0], ratio_rgb[0], abs(ratio_rgb[0] - pred_ratio[0]) / pred_ratio[0]))
    print("| チャンネル比 G | {:.5f} | {:.5f} | {:.2%} |".format(pred_ratio[1], ratio_rgb[1], abs(ratio_rgb[1] - pred_ratio[1]) / pred_ratio[1]))
    print("| チャンネル比 B | {:.5f} | {:.5f} | {:.2%} |".format(pred_ratio[2], ratio_rgb[2], abs(ratio_rgb[2] - pred_ratio[2]) / pred_ratio[2]))
    print()
    assert abs(Y_meas - Y_pred) / Y_pred < 0.02
    assert Y_meas < 0.15 * 0.25, "visible luminance drops faster than the total power p"
    assert abs(dxy_meas - dxy_pred) / dxy_pred < 0.05
    # Constant emissivity is a linear scale: same seed, exact image ratio.
    lamp_half = 0.5 * LAMP_SCALE * light_rgb["incandescent"]
    scene = scenes_dir / "room_incandescent_eps05.rt"
    write_room_scene(scene, lamp_half)
    img_half, _, _ = render(renderer, scene, out / "room_incandescent_eps05.pfm",
                            args.spp, args.seed, args.depth)
    ref_half = 0.5 * rendered_img["incandescent"]
    rel_err = float(np.max(np.abs(img_half - ref_half)) / np.max(ref_half))
    print("定数放射率 ε=0.5: 画像の最大相対差 = {:.2e} (同じ seed で厳密に 0.5 倍)".format(rel_err))
    print()
    assert rel_err < 1e-5

    # ---------------- LED PWM and pump shift
    print("### 4. LED の PWM 調光とポンプ波長シフト")
    print()
    lamp_led = LAMP_SCALE * light_rgb["led"]
    scene = scenes_dir / "room_led_pwm04.rt"
    write_room_scene(scene, 0.4 * lamp_led)
    img_pwm, _, _ = render(renderer, scene, out / "room_led_pwm04.pfm", args.spp, args.seed, args.depth)
    pwm_err = float(np.max(np.abs(img_pwm - 0.4 * rendered_img["led"])) / np.max(rendered_img["led"]))
    print("| 項目 | 値 |")
    print("|---|---|")
    print("| PWM デューティ 0.4 の画像最大相対誤差 (同 seed) | {:.2e} |".format(pwm_err))
    dx_meas = abs(rendered_xy["led_shift"][0] - rendered_xy["led"][0]) + \
              abs(rendered_xy["led_shift"][1] - rendered_xy["led"][1])
    dx_pred = abs(models["led_shift"]["xy"][0] - models["led"]["xy"][0]) + \
              abs(models["led_shift"]["xy"][1] - models["led"]["xy"][1])
    print("| ポンプ +5 nm の色度差 |dx|+|dy| (期待) | {:.5f} |".format(dx_pred))
    print("| ポンプ +5 nm の色度差 |dx|+|dy| (描画) | {:.5f} |".format(dx_meas))
    print()
    assert pwm_err < 1e-5
    assert dx_meas > 2e-3 and abs(dx_meas - dx_pred) < 2e-3

    # ---------------- fluorescent metamerism
    print("### 5. 蛍光灯のメタメリズム (4000 K 黒体と同じ XYZ)")
    print()
    rgb_bb = RGB_FROM_XYZ @ XYZ_ref
    rgb_fl = RGB_FROM_XYZ @ XYZ_fl
    assert np.max(np.abs(rgb_bb - rgb_fl) / np.max(rgb_bb)) < 1e-12

    def reflectance(center):
        return 0.04 + 0.80 * np.exp(-0.5 * ((LAM - center) / 25.0) ** 2)

    spec_rows = []
    albedo_bb = []
    albedo_fl = []
    clipped = 0
    neg = 0
    clamp_dE = []
    for center in PATCH_CENTERS:
        Rk = reflectance(center)
        Xbb = xyz_of(models["blackbody4000"]["spd"] * Rk)
        Xfl = xyz_of(models["fluorescent"]["spd"] * Rk)
        lab_bb = lab_of(Xbb, XYZ_ref)
        lab_fl = lab_of(Xfl, XYZ_fl)
        dE_spec = float(np.linalg.norm(lab_fl - lab_bb))
        c_bb = (RGB_FROM_XYZ @ Xbb) / rgb_bb
        c_fl = (RGB_FROM_XYZ @ Xfl) / rgb_fl
        neg += int(np.sum(c_bb < 0) + np.sum(c_fl < 0))
        clipped += int(np.sum(c_bb > 1) + np.sum(c_fl > 1))
        c_bb_cl = np.clip(c_bb, 0.0, 1.0)
        c_fl_cl = np.clip(c_fl, 0.0, 1.0)
        albedo_bb.append(c_bb_cl)
        albedo_fl.append(c_fl_cl)
        # Direct-bounce RGB prediction after gamut clipping.
        wbb = lab_of(XYZ_FROM_RGB @ (rgb_bb * c_bb_cl), XYZ_FROM_RGB @ rgb_bb)
        wfl = lab_of(XYZ_FROM_RGB @ (rgb_fl * c_fl_cl), XYZ_FROM_RGB @ rgb_fl)
        clamp_dE.append(float(np.linalg.norm(wfl - wbb)))
        spec_rows.append((center, dE_spec))
    spec_mean = float(np.mean([r[1] for r in spec_rows]))
    spec_max = float(np.max([r[1] for r in spec_rows]))
    print("分光モデルの直接計算 (led-research 02 と同じ 8 反射率): 平均 ΔE*ab = {:.1f}, 最大 {:.1f}".format(spec_mean, spec_max))
    print("sRGB 符号化でクリップしたチャンネル数: 負 {} / 1 超 {} (全 {} 値)".format(neg, clipped, 16 * 3))
    print()

    lamp_bb = LAMP_SCALE * rgb_y1(XYZ_ref)
    scene_bb = scenes_dir / "room_metamerism_blackbody.rt"
    scene_fl = scenes_dir / "room_metamerism_fluorescent.rt"
    write_room_scene(scene_bb, lamp_bb, albedo_bb)
    write_room_scene(scene_fl, lamp_bb, albedo_fl)
    img_bb, _, _ = render(renderer, scene_bb, out / "room_metamerism_blackbody.pfm",
                          args.spp, args.seed, args.depth)
    img_fl, _, _ = render(renderer, scene_fl, out / "room_metamerism_fluorescent.pfm",
                          args.spp, args.seed, args.depth)
    white_bb, _ = roi_mean(img_bb, ROOM_CAMERA, (*WHITE_RECT, -1.0))
    white_fl, _ = roi_mean(img_fl, ROOM_CAMERA, (*WHITE_RECT, -1.0))
    Xw_bb = XYZ_FROM_RGB @ white_bb
    Xw_fl = XYZ_FROM_RGB @ white_fl
    img_rows = []
    for k, center in enumerate(PATCH_CENTERS):
        x0, y0, w, h = PATCH_XY[k]
        p_bb, rect_bb = roi_mean(img_bb, ROOM_CAMERA, (x0, y0, x0 + w, y0 + h, PATCH_Z))
        p_fl, rect_fl = roi_mean(img_fl, ROOM_CAMERA, (x0, y0, x0 + w, y0 + h, PATCH_Z))
        lab_bb = lab_of(XYZ_FROM_RGB @ p_bb, Xw_bb)
        lab_fl = lab_of(XYZ_FROM_RGB @ p_fl, Xw_fl)
        dE = float(np.linalg.norm(lab_fl - lab_bb))
        img_rows.append((center, spec_rows[k][1], clamp_dE[k], dE, rect_bb))
    print("| 反射率ピーク [nm] | 分光 ΔE*ab | クリップ後 RGB 予測 ΔE | 描画 ΔE*ab |")
    print("|---|---|---|---|")
    for center, dspec, dcl, dimg, rect in img_rows:
        print("| {:.0f} | {:.1f} | {:.1f} | {:.1f} |".format(center, dspec, dcl, dimg))
    img_mean = float(np.mean([r[3] for r in img_rows]))
    img_max = float(np.max([r[3] for r in img_rows]))
    print()
    print("| 項目 | 分光 | 描画 |")
    print("|---|---|---|")
    print("| 平均 ΔE*ab | {:.1f} | {:.1f} |".format(spec_mean, img_mean))
    print("| 最大 ΔE*ab | {:.1f} | {:.1f} |".format(spec_max, img_max))
    print()
    assert spec_mean > 2.0 and spec_max > 5.0
    assert img_mean > 2.0 and img_max > 5.0
    # With identical lamp RGB and identical albedo the RGB renderer has no difference.
    print("同じ光源 RGB と同じアルベドなら描画差は 0 (RGB レンダラーは 3 値だけを見る)。")
    print("物体色のずれは、照明ごとにアルベドを分光から作り直したときに現れる。")
    print()

    # ---------------- Mitsuba comparison (one neutral room, LED)
    mitsuba = None
    led_scene = scenes_dir / "room_led.rt"
    if not args.skip_mitsuba:
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            import mitsuba as mi
            from reference import mitsuba_scene, read_scene, metrics
            mi.set_variant("scalar_rgb")
            mi_scene = mitsuba_scene(read_scene(led_scene), mi, args.depth)
            ref = np.array(mi.render(mi_scene, spp=args.spp, seed=args.seed + 100))
            cpu = rendered_img["led"]
            m = metrics(cpu, ref)
            ref_white, _ = roi_mean(ref, ROOM_CAMERA, (*WHITE_RECT, -1.0))
            rx, ry = xy_of(XYZ_FROM_RGB @ ref_white)
            cx, cy = rendered_xy["led"]
            mitsuba = dict(relative_rmse=m["relative_rmse"], mean_rgb_relative=float(
                np.max(np.abs(cpu.mean(axis=(0, 1)) - ref.mean(axis=(0, 1))) / ref.mean(axis=(0, 1)))),
                xy_diff=abs(cx - rx) + abs(cy - ry))
            print("### 6. Mitsuba 3 (scalar_rgb) との比較: LED の白い部屋, 両方 {} spp".format(args.spp))
            print()
            print("| 項目 | 値 |")
            print("|---|---|")
            print("| 全画面 相対 RMSE | {:.3f} |".format(m["relative_rmse"]))
            print("| 画像平均 RGB の最大相対差 | {:.2%} |".format(mitsuba["mean_rgb_relative"]))
            print("| 白領域の色度差 |dx|+|dy| | {:.2e} |".format(mitsuba["xy_diff"]))
            print()
            assert mitsuba["relative_rmse"] < 0.08
            assert mitsuba["mean_rgb_relative"] < 0.02
            assert mitsuba["xy_diff"] < 3e-3
        except ImportError:
            print("Mitsuba が無いので比較を省略 (--skip-mitsuba で明示的に省略可能)。")
            print()

    # ---------------- neon tube
    print("### 7. ネオン管 (多角柱の面光源) と線光源モデル (R={}, {} 角形)".format(TUBE_R, TUBE_M))
    print()
    tube_rows = []
    for dR in (2.0, 10.0):
        d = dR * TUBE_R
        for Zd in (1.0, 2.0, 5.0, 10.0):
            Z = Zd * d
            scene = scenes_dir / f"tube_dR{dR:g}_Zd{Zd:g}.rt"
            write_tube_scene(scene, d, Z)
            pfm = out / f"tube_dR{dR:g}_Zd{Zd:g}.pfm"
            img, _, _ = render(renderer, scene, pfm, 64, args.seed, 3)
            mean = float(img.mean())
            E_render = mean * math.pi / WALL_ALBEDO
            E_num = E_prism(d, Z, TUBE_R, TUBE_M)
            E_line = math.pi * TUBE_R / d
            E_fin = E_cyl_fin(d, Z, TUBE_R)
            row = dict(d_over_R=dR, Z_over_d=Zd, E_render=E_render, E_prism=E_num,
                       E_cylinder_finite=E_fin, E_line=E_line,
                       render_vs_prism=abs(E_render - E_num) / E_num,
                       prism_vs_line=abs(E_num - E_line) / E_line,
                       prism_vs_cylinder=abs(E_num - E_fin) / E_fin,
                       cylinder_finite_vs_line=abs(E_fin - E_line) / E_line)
            tube_rows.append(row)
            if len(tube_rows) == 1:
                print("| d/R | Z/d | 描画 E | 四分数値 E | 描画-数値 | 円柱(有限) E | 多角柱-円柱 | 線光源 πLR/d との差 |")
                print("|---|---|---|---|---|---|---|---|")
            print("| {:.0f} | {:.0f} | {:.5f} | {:.5f} | {:.2%} | {:.5f} | {:.2%} | {:.2%} |".format(
                dR, Zd, E_render, E_num, row["render_vs_prism"], E_fin,
                row["prism_vs_cylinder"], row["prism_vs_line"]))
    print()
    for row in tube_rows:
        assert row["render_vs_prism"] < 0.01, row
        assert row["prism_vs_cylinder"] < 0.03, row

    def prism_finite_err(Z_over_d, d_over_R):
        d = d_over_R * TUBE_R
        E_line = math.pi * TUBE_R / d
        return abs(E_prism(d, Z_over_d * d, TUBE_R, TUBE_M) - E_line) / E_line

    def cyl_finite_err(Z_over_d, d_over_R):
        d = d_over_R * TUBE_R
        E_line = math.pi * TUBE_R / d
        return abs(E_cyl_fin(d, Z_over_d * d, TUBE_R) - E_line) / E_line

    def threshold(fn, target, d_over_R, lo=0.5, hi=60.0):
        if fn(lo, d_over_R) < target:
            return lo
        for _ in range(60):
            mid = 0.5 * (lo + hi)
            if fn(mid, d_over_R) > target:
                lo = mid
            else:
                hi = mid
        return 0.5 * (lo + hi)

    print("### 8. 有限長の管を線光源とみなす Z/d のしきい値 (誤差 <= 5% / 1%)")
    print()
    print("| d/R | 誤差 | 円柱 (led-research 04) | 多角柱 (この描画の形状) |")
    print("|---|---|---|---|")
    thresholds = {}
    for dR in (2.0, 10.0):
        for target, label in ((0.05, "5%"), (0.01, "1%")):
            zc = threshold(cyl_finite_err, target, dR)
            zp = threshold(prism_finite_err, target, dR)
            thresholds[f"{dR:g}_{label}"] = dict(cylinder=zc, prism=zp)
            print("| {:.0f} | {} | {:.2f} | {:.2f} |".format(dR, label, zc, zp))
            assert abs(zp - zc) / zc < 0.25, (dR, label, zc, zp)
    print()
    print("assert: すべて通過")

    report = dict(
        settings=dict(spp=args.spp, seed=args.seed, depth=args.depth,
                      room_size=ROOM_SIZE, lamp_scale=LAMP_SCALE,
                      tube_R=TUBE_R, tube_sides=TUBE_M, wall_albedo=WALL_ALBEDO),
        models={k: dict(name=v["name"], xy=list(map(float, v["xy"])),
                        rgb_y1=list(map(float, v["rgb"])),
                        cct=float(cct_mccamy(*v["xy"]))) for k, v in models.items()},
        rendered_rooms={k: dict(xy=list(map(float, rendered_xy[k]))) for k in rendered_xy},
        incandescent=dict(Y_ratio_pred=float(Y_pred), Y_ratio_measured=float(Y_meas),
                          dxy_pred=float(dxy_pred), dxy_measured=float(dxy_meas),
                          eps_scale_max_relative_error=rel_err),
        led=dict(pwm_max_relative_error=pwm_err, shift_dxy_pred=float(dx_pred),
                 shift_dxy_measured=float(dx_meas)),
        fluorescent=dict(spec_mean=spec_mean, spec_max=spec_max, image_mean=img_mean,
                         image_max=img_max, clipped_channels=clipped, negative_channels=neg,
                         patches=[dict(center=r[0], spectral_dE=r[1], clipped_rgb_dE=r[2],
                                       rendered_dE=r[3]) for r in img_rows]),
        mitsuba=mitsuba,
        neon=tube_rows,
        neon_thresholds=thresholds,
    )
    (out / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    if args.measurements:
        args.measurements.parent.mkdir(parents=True, exist_ok=True)
        args.measurements.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
