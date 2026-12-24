"""Realistic lamp geometry with physically based emission, rendered with DXR.

The lamps of led-research 01-06 are built as objects of their real shape and size
and emit their physical radiance (cd/m^2):

- incandescent: coiled tungsten filament modelled as a cylinder D = 2.2 mm,
  L = 16 mm (coiled-coil of a 60 W bulb).  Radiance L_coil = Phi / (pi A_coil)
  with Phi = 806 lm (60 W equivalent).  Spectrum: Planck 2856 K (dim p=0.25:
  2019.5 K) times tungsten spectral emissivity eps(lambda,T) (Larrabee 1959,
  Table II; linear interpolation / extrapolation in T).
- fluorescent: T8 tube, D = 26 mm, emitting length 1.16 m + 2 dark caps (20 mm)
  and a white reflector board; surface radiance 11,000 cd/m^2 (the 4000 K model
  of emission_gpu.py).
- LED: 600 x 600 mm diffuser quad in a dark frame; 2,900 cd/m^2 (the 450 nm
  pump + phosphor model of emission_gpu.py).
- neon: 15 mm glass tube, 1.2 m long, on a dark backing board; 1,000 cd/m^2 of
  the gamut-mapped Ne I line colour (emission_gpu.py / led-research 05).

All emitters are convex Lambertian surfaces, so the emitted flux is
Phi = pi A L (led-research 06).  The lamp not being lit is shown as an unlit
(off, diffuse) fixture.  PNG previews use the luminance Reinhard tone map of
emission_gpu.py; exposure is for display only and is recorded in the report.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import emission_lights as el
import emission_gpu as eg

ROOT = Path(__file__).resolve().parents[1]

# ---------------------------------------------------------------- tungsten
# Larrabee (1959) J. Opt. Soc. Am. 49, 619, Table II: wavelength [nm] and
# spectral emissivity at 2000, 2200, 2400 K (measured 1600-2400 K).
LARRABEE = np.array([
    [360, 0.475, 0.473, 0.471],
    [380, 0.473, 0.471, 0.469],
    [400, 0.469, 0.468, 0.466],
    [420, 0.466, 0.464, 0.463],
    [440, 0.462, 0.461, 0.459],
    [460, 0.459, 0.457, 0.456],
    [480, 0.456, 0.454, 0.452],
    [500, 0.453, 0.451, 0.449],
    [520, 0.450, 0.448, 0.446],
    [540, 0.448, 0.446, 0.443],
    [560, 0.446, 0.443, 0.441],
    [580, 0.443, 0.440, 0.437],
    [600, 0.440, 0.437, 0.434],
    [620, 0.437, 0.433, 0.430],
    [640, 0.434, 0.430, 0.426],
    [660, 0.432, 0.428, 0.424],
    [680, 0.430, 0.426, 0.421],
    [700, 0.428, 0.424, 0.419],
    [720, 0.425, 0.421, 0.417],
    [740, 0.422, 0.419, 0.415],
    [760, 0.420, 0.416, 0.413],
    [780, 0.418, 0.415, 0.412],
    [800, 0.416, 0.413, 0.411],
])


def eps_tungsten(lam_nm, T):
    """eps(lambda, T): linear in lambda (table step 20 nm), linear in T; >2400 K extrapolated."""
    wl = LARRABEE[:, 0]
    lam = np.asarray(lam_nm, dtype=float)
    e2000 = np.interp(lam, wl, LARRABEE[:, 1])
    e2200 = np.interp(lam, wl, LARRABEE[:, 2])
    e2400 = np.interp(lam, wl, LARRABEE[:, 3])
    if T <= 2200.0:
        return e2000 + (e2200 - e2000) * (T - 2000.0) / 200.0
    return e2400 + (e2400 - e2200) * (T - 2400.0) / 200.0


def tungsten_xyz(T):
    return el.xyz_of(el.planck_nm(el.LAM, T) * eps_tungsten(el.LAM, T))


# ---------------------------------------------------------------- lamp constants (led-research 06)
T0 = 2856.0
DIM_P = 0.25
T_DIM = T0 * DIM_P**0.25
PHI_INC = 806.0                  # lm, 60 W equivalent
GLASS_TAU = 0.85                 # bulb glass transmittance (assumed)
WIRE_D, WIRE_L = 0.046e-3, 0.58  # real 60 W 120 V filament wire
FIL_D, FIL_L = 2.2e-3, 16e-3     # coiled-coil cylinder
T8_D, T8_LG, T8_CAP, T8_LV, T8_RATED = 0.026, 1.16, 0.020, 11000.0, 3350.0
LED_S, LED_LV, LED_RATED = 0.6, 2900.0, 3240.0
NEON_D, NEON_L, NEON_LV = 0.015, 1.2, 1000.0

# light-primitive side counts: the renderer samples one light quad per path, so the
# variance grows with the number of light quads.  8 sides for the < 1 px coil and
# 16 for the tubes look the same as 32 (sagitta < 0.2 px) with fewer primitives.
COIL_SIDES, TUBE_SIDES = 8, 16
A_COIL = np.pi * FIL_D * FIL_L
A_T8 = np.pi * T8_D * T8_LG
A_LED = LED_S**2
A_NEON = np.pi * NEON_D * NEON_L


def build_lights():
    base = eg.build_lights()
    Xw = tungsten_xyz(T0)
    Xwd = tungsten_xyz(T_DIM)
    Yw = 683.0 * Xw[1]
    Ywd = 683.0 * Xwd[1]
    L_coil = PHI_INC / (np.pi * A_COIL)
    L_coil_dim = L_coil * Ywd / Yw
    rgb_inc = L_coil * (el.RGB_FROM_XYZ @ (Xw / Xw[1]))
    rgb_dim = L_coil_dim * (el.RGB_FROM_XYZ @ (Xwd / Xwd[1]))
    for rgb in (rgb_inc, rgb_dim):
        assert rgb.min() > 0.0, "tungsten colour must be inside sRGB"
    T8_LV_req = T8_RATED / (np.pi * A_T8)
    LED_LV_req = LED_RATED / (np.pi * A_LED)
    lights = {
        "incandescent": dict(name="白熱灯 2856 K (タングステン フィラメント)",
                             form="コイル円柱 D 2.2 mm × 16 mm",
                             rgb=rgb_inc, xy=el.xy_of(Xw), luminance=L_coil,
                             flux=PHI_INC, rated=PHI_INC),
        "incandescent_dim": dict(name="白熱灯 調光 p=0.25 (2019.5 K, タングステン)",
                                 form="コイル円柱 D 2.2 mm × 16 mm",
                                 rgb=rgb_dim, xy=el.xy_of(Xwd), luminance=L_coil_dim,
                                 flux=PHI_INC * Ywd / Yw, rated=None),
        "fluorescent": dict(name="蛍光灯 T8 36 W (4000 K モデル)",
                            form="円柱側面 D 26 mm × 1.16 m (+ 口金 20 mm × 2)",
                            rgb=base["fluorescent"]["rgb"], xy=base["fluorescent"]["xy"],
                            luminance=T8_LV, flux=np.pi * A_T8 * T8_LV, rated=T8_RATED),
        "led": dict(name="LED パネル 600×600 (450 nm ポンプ)",
                    form="平面 600 × 600 mm",
                    rgb=base["led"]["rgb"], xy=base["led"]["xy"],
                    luminance=LED_LV, flux=np.pi * A_LED * LED_LV, rated=LED_RATED),
        "neon": dict(name="ネオン管 15 mm × 1.2 m (Ne I 輝線, 色域写像後)",
                     form="円柱側面 D 15 mm × 1.2 m",
                     rgb=base["neon"]["rgb"], xy=base["neon"]["xy_mapped"],
                     luminance=NEON_LV, flux=np.pi * A_NEON * NEON_LV, rated=None),
    }
    extra = dict(Yw=Yw, Ywd=Ywd, L_coil=L_coil, L_coil_dim=L_coil_dim,
                 wire_area=np.pi * WIRE_D * WIRE_L,
                 wire_area_need=PHI_INC / (np.pi * Yw * GLASS_TAU),
                 fill=(PHI_INC / (np.pi * Yw * GLASS_TAU)) / A_COIL,
                 T8_LV_req=T8_LV_req, LED_LV_req=LED_LV_req,
                 neon_lm_per_m=NEON_LV * np.pi * np.pi * NEON_D)
    return lights, extra


# ---------------------------------------------------------------- scene geometry
ROOM = (2.4, 2.8, 2.4)  # half width x, height y, half depth z
CAMERA = ((0.30, 1.40, 3.90), (0.00, 1.55, -1.60), (0.0, 1.0, 0.0), 45.0)
WALL_ROI = (-0.35, 1.60, 0.35, 1.90, -2.4)
FIX = dict(
    # hanging incandescent: filament centre, socket, cord
    fil_xy=(-0.45, -0.50), fil_y=2.12, socket_y=(2.18, 2.225),
    # T8 tube axis along x
    t8_y=2.66, t8_z=-1.30, t8_x0=-1.90, t8_x1=-0.70,
    # LED panel centre on the ceiling
    led_x=1.10, led_z=-0.90,
    # neon tube axis along x in front of the back wall
    neon_y=1.35, neon_z=-2.355, neon_x0=-0.60, neon_x1=0.60,
)
CLOSEUPS = {
    "incandescent": ((-0.15, 1.80, -0.02), (-0.45, 2.13, -0.50), (0.0, 1.0, 0.0), 40.0),
    "fluorescent": ((-0.20, 2.15, 0.10), (-1.30, 2.66, -1.30), (0.0, 1.0, 0.0), 42.0),
    "led": ((1.05, 1.75, 0.25), (1.10, 2.79, -0.90), (0.0, 1.0, 0.0), 45.0),
    "neon": ((0.45, 1.40, -0.95), (0.00, 1.35, -2.36), (0.0, 1.0, 0.0), 40.0),
}
EMITTERS = {  # key -> centre of the emitting surface (projected for the pixel check)
    "incandescent": (-0.45, 2.12, -0.50),
    "incandescent_dim": (-0.45, 2.12, -0.50),
    "fluorescent": (-1.30, 2.66, -1.30),
    "led": (1.10, 2.790, -0.90),
    "neon": (0.00, 1.35, -2.355),
}


def prism(p0, p1, radius, sides):
    """Quads (outward normals) for a cylinder side + dark end-cap triangles."""
    p0 = np.asarray(p0, dtype=float)
    p1 = np.asarray(p1, dtype=float)
    axis = p1 - p0
    length = float(np.linalg.norm(axis))
    a = axis / length
    ref = np.array([0.0, 0.0, 1.0]) if abs(a[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    b1 = np.cross(a, ref)
    b1 /= np.linalg.norm(b1)
    b2 = np.cross(a, b1)
    th = np.arange(sides + 1) * (2.0 * np.pi / sides)
    ring = [radius * (np.cos(t) * b1 + np.sin(t) * b2) for t in th]
    quads, tris = [], []
    for k in range(sides):
        q0, q1 = p0 + ring[k], p0 + ring[k + 1]
        u, v = q1 - q0, axis
        if np.dot(np.cross(u, v), ring[k] + ring[k + 1]) < 0.0:
            q0, u = q1, -u
        quads.append((q0, u, v))
        # end caps: a scene "triangle p u v" has vertices p, p+u, p+v, so u and v are
        # position offsets from the cap centre (ring winds CCW around the axis: the
        # p0 cap faces -axis, the p1 cap faces +axis)
        tris.append((p0, ring[k + 1], ring[k]))
        tris.append((p1, ring[k], ring[k + 1]))
    return quads, tris


def box_quads(x0, x1, y0, y1, z0, z1):
    return [
        ((x0, y0, z0), (x1 - x0, 0, 0), (0, 0, z1 - z0)),
        ((x0, y1, z0), (x1 - x0, 0, 0), (0, 0, z1 - z0)),
        ((x0, y0, z0), (x1 - x0, 0, 0), (0, y1 - y0, 0)),
        ((x0, y0, z1), (x1 - x0, 0, 0), (0, y1 - y0, 0)),
        ((x0, y0, z0), (0, y1 - y0, 0), (0, 0, z1 - z0)),
        ((x1, y0, z0), (0, y1 - y0, 0), (0, 0, z1 - z0)),
    ]


def fmtv(*v):
    return " ".join(f"{float(x):.9g}" for x in v)


def write_scene(path, size, active, lights, camera=CAMERA):
    w, h = size
    X, Y, Z = ROOM
    ey, tgt, up, fov = camera
    lamp_mat = "lamp"
    inc_on = active in ("incandescent", "incandescent_dim")
    t8_on = active == "fluorescent"
    led_on = active == "led"
    neon_on = active == "neon"
    lines = [
        f"size {w} {h}",
        "camera " + fmtv(*ey) + "  " + fmtv(*tgt) + "  " + fmtv(*up) + f"  {fov:g}",
        "material wall diffuse 0.70 0.70 0.70",
        "material ceil diffuse 0.75 0.75 0.75",
        "material floor diffuse 0.35 0.35 0.35",
        "material dark diffuse 0.02 0.02 0.02",
        "material cord diffuse 0.04 0.04 0.04",
        "material reflector diffuse 0.80 0.80 0.80",
        "material off diffuse 0.62 0.62 0.62",
        "material table diffuse 0.35 0.35 0.35",
        "material ball diffuse 0.80 0.80 0.80",
        "material cube diffuse 0.50 0.50 0.50",
        "material board diffuse 0.03 0.03 0.03",
        "material " + lamp_mat + " light " + eg.fmt(lights[active]["rgb"]),
        # room: back wall z=-Z, side walls, ceiling y=Y, floor y=0 (front z=+Z is open)
        "quad wall " + fmtv(-X, 0, -Z) + "  " + fmtv(2 * X, 0, 0) + "  " + fmtv(0, Y, 0),
        "quad wall " + fmtv(-X, 0, -Z) + "  " + fmtv(0, 0, 2 * Z) + "  " + fmtv(0, Y, 0),
        "quad wall " + fmtv(X, 0, -Z) + "  " + fmtv(0, 0, 2 * Z) + "  " + fmtv(0, Y, 0),
        "quad ceil " + fmtv(-X, Y, -Z) + "  " + fmtv(2 * X, 0, 0) + "  " + fmtv(0, 0, 2 * Z),
        "quad floor " + fmtv(-X, 0, -Z) + "  " + fmtv(2 * X, 0, 0) + "  " + fmtv(0, 0, 2 * Z),
        # props: table + sphere, cube
        "sphere ball 1.10 0.89 0.25 0.17",
    ]
    for p0, u, v in box_quads(0.65, 1.55, 0.0, 0.72, -0.15, 0.65):
        lines.append("quad table " + fmtv(*p0) + "  " + fmtv(*u) + "  " + fmtv(*v))
    for p0, u, v in box_quads(-1.80, -1.25, 0.0, 0.42, -1.60, -1.10):
        lines.append("quad cube " + fmtv(*p0) + "  " + fmtv(*u) + "  " + fmtv(*v))

    def add_prism(p0, p1, radius, sides, mat, cap_mat="dark"):
        quads, tris = prism(p0, p1, radius, sides)
        for q0, u, v in quads:
            lines.append(f"quad {mat} " + fmtv(*q0) + "  " + fmtv(*u) + "  " + fmtv(*v))
        for q0, u, v in tris:
            lines.append(f"triangle {cap_mat} " + fmtv(*q0) + "  " + fmtv(*u) + "  " + fmtv(*v))

    # 1. hanging incandescent: coil (light or off), socket, cord
    fx, fz = FIX["fil_xy"]
    fy = FIX["fil_y"]
    add_prism((fx, fy - FIL_L / 2, fz), (fx, fy + FIL_L / 2, fz), FIL_D / 2, COIL_SIDES,
              lamp_mat if inc_on else "off", "dark")
    # lead-in wires (0.8 mm) from the coil ends to the E27-size cap; filament is 5 cm
    # below the cap (light centre of an A60 bulb is about 60 mm below the cap base)
    for dx in (-0.0009, 0.0009):
        add_prism((fx + dx, fy + FIL_L / 2 - 0.010, fz), (fx + dx, FIX["socket_y"][0], fz), 0.0004, 8, "dark")
    add_prism((fx, FIX["socket_y"][0], fz), (fx, FIX["socket_y"][1], fz), 0.0135, 24, "dark")
    add_prism((fx, FIX["socket_y"][1], fz), (fx, Y, fz), 0.0045, 16, "cord")

    # 2. T8 fluorescent: emitting glass, dark caps, white reflector board
    ty, tz = FIX["t8_y"], FIX["t8_z"]
    x0, x1 = FIX["t8_x0"] + T8_CAP, FIX["t8_x1"] - T8_CAP
    add_prism((x0, ty, tz), (x1, ty, tz), T8_D / 2, TUBE_SIDES, lamp_mat if t8_on else "off", "dark")
    add_prism((FIX["t8_x0"], ty, tz), (x0, ty, tz), T8_D / 2 + 0.0005, 24, "dark")
    add_prism((x1, ty, tz), (FIX["t8_x1"], ty, tz), T8_D / 2 + 0.0005, 24, "dark")
    lines.append("quad reflector " + fmtv(FIX["t8_x0"] - 0.03, Y - 0.02, tz - 0.13)
                 + "  " + fmtv(x1 - x0 + 0.06, 0, 0) + "  " + fmtv(0, 0, 0.26))

    # 3. LED panel: dark frame (0.64 m) and diffuser (0.60 m), both facing down
    lx, lz = FIX["led_x"], FIX["led_z"]
    s = LED_S / 2
    lines.append("quad dark " + fmtv(lx - s - 0.02, Y - 0.006, lz - s - 0.02)
                 + "  " + fmtv(LED_S + 0.04, 0, 0) + "  " + fmtv(0, 0, LED_S + 0.04))
    lines.append("quad " + (lamp_mat if led_on else "off") + " "
                 + fmtv(lx - s, Y - 0.010, lz - s) + "  " + fmtv(LED_S, 0, 0) + "  " + fmtv(0, 0, LED_S))

    # 4. neon: backing board, glass tube, dark electrode boots
    ny, nz = FIX["neon_y"], FIX["neon_z"]
    lines.append("quad board " + fmtv(-0.70, 1.21, -2.385) + "  " + fmtv(1.40, 0, 0) + "  " + fmtv(0, 0.28, 0))
    add_prism((FIX["neon_x0"], ny, nz), (FIX["neon_x1"], ny, nz), NEON_D / 2, TUBE_SIDES,
              lamp_mat if neon_on else "off", "dark")
    add_prism((FIX["neon_x0"] - 0.03, ny, nz), (FIX["neon_x0"], ny, nz), NEON_D / 2 + 0.002, 24, "dark")
    add_prism((FIX["neon_x1"], ny, nz), (FIX["neon_x1"] + 0.03, ny, nz), NEON_D / 2 + 0.002, 24, "dark")

    Path(path).write_text("\n".join(lines) + "\n")


# ---------------------------------------------------------------- checks helpers
def radius_px(camera, size, point, diameter):
    eye, target = np.asarray(camera[0], float), np.asarray(camera[1], float)
    fov = camera[3]
    dist = float(np.linalg.norm(np.asarray(point, float) - eye))
    px_per_rad = (size[1] / 2.0) / np.tan(np.radians(fov) / 2.0)
    return diameter / dist * px_per_rad


def box_max(img, px, py, r=2):
    h, w = img.shape[:2]
    x0, x1 = max(0, int(px) - r), min(w, int(px) + r + 1)
    y0, y1 = max(0, int(py) - r), min(h, int(py) + r + 1)
    return img[y0:y1, x0:x1].reshape(-1, 3).max(axis=0), (x0, x1, y0, y1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("renderer", type=Path, help="rt_dxr executable")
    parser.add_argument("--cpu", type=Path, default=None, help="optional rt_render for a cross-check")
    parser.add_argument("--out", type=Path, default=ROOT / "out" / "emission_gallery")
    parser.add_argument("--measurements", type=Path, help="also write the result JSON here")
    parser.add_argument("--size", type=int, nargs=2, default=(1920, 1440), metavar=("W", "H"))
    parser.add_argument("--closeup-size", type=int, nargs=2, default=(1024, 1024), metavar=("W", "H"))
    parser.add_argument("--spp", type=int, default=256)
    parser.add_argument("--seed", type=int, default=4242)
    parser.add_argument("--accumulate", type=int, default=8,
                        help="number of seeds (seed, seed+1, ...) averaged per image")
    parser.add_argument("--depth", type=int, default=4)
    args = parser.parse_args()
    seeds = [args.seed + i for i in range(args.accumulate)]

    renderer = args.renderer.resolve()
    out = args.out
    scenes = out / "scenes"
    scenes.mkdir(parents=True, exist_ok=True)
    lights, extra = build_lights()
    report = {}

    print("### 1. ランプの寸法・形と発光モデル (led-research 06 の定数)")
    print()
    print("| ランプ | 発光面 | 面積 A [m²] | 面輝度 L [cd/m²] | Φ = π A L [lm] | 定格 [lm] | 差 | 画面上の幅 [px] |")
    print("|---|---|---|---|---|---|---|---|")
    widths = {}
    for key in ("incandescent", "incandescent_dim", "fluorescent", "led", "neon"):
        d = lights[key]
        dia = {"incandescent": FIL_D, "incandescent_dim": FIL_D, "fluorescent": T8_D,
               "led": LED_S, "neon": NEON_D}[key]
        widths[key] = radius_px(CAMERA, args.size, EMITTERS[key], dia)
        rated = "—" if d["rated"] is None else f"{d['rated']:.0f}"
        diff = "—" if d["rated"] is None else f"{d['flux'] / d['rated'] - 1:+.2%}"
        print("| {} | {} | {} | {:.4g} | {:.1f} | {} | {} | {:.2f} |".format(
            d["name"], d["form"], {"incandescent": A_COIL, "incandescent_dim": A_COIL,
                                   "fluorescent": A_T8, "led": A_LED, "neon": A_NEON}[key],
            d["luminance"], d["flux"], rated, diff, widths[key]))
    print()
    print("| 項目 | 値 |")
    print("|---|---|")
    print(f"| タングステン 2856 K: 放射輝度 Y_w, 黒体比 | {extra['Yw']:.4e} cd/m², {extra['Yw'] / (683.0 * el.xyz_of(el.planck_nm(el.LAM, T0))[1]):.5f} |")
    print(f"| 実物のワイヤ (46 µm × 580 mm) の面積 / 2856 K で必要な面積 | {extra['wire_area'] * 1e6:.2f} / {extra['wire_area_need'] * 1e6:.2f} mm² |")
    print(f"| コイル充填率 A_wire / A_coil (τ = {GLASS_TAU}) | {extra['fill']:.4f} |")
    print(f"| コイル実効放射輝度 L_coil = Φ / (π A_coil) | {extra['L_coil']:.4e} cd/m² |")
    print(f"| 線形 RGB (コイル, 2856 K) | {eg.fmt(lights['incandescent']['rgb'])} |")
    print(f"| 線形 RGB (コイル, 調光 p = 0.25) | {eg.fmt(lights['incandescent_dim']['rgb'])} |")
    print(f"| 蛍光灯 T8: 定格に必要な面輝度 | {extra['T8_LV_req']:.0f} cd/m² ({extra['T8_LV_req'] / T8_LV - 1:+.2%}) |")
    print(f"| LED パネル: 定格に必要な面輝度 | {extra['LED_LV_req']:.1f} cd/m² ({extra['LED_LV_req'] / LED_LV - 1:+.2%}) |")
    print(f"| ネオン管: 単位長さの全光束 | {extra['neon_lm_per_m']:.1f} lm/m |")
    print()
    assert abs(lights["fluorescent"]["flux"] / T8_RATED - 1) < 0.03
    assert abs(lights["led"]["flux"] / LED_RATED - 1) < 0.03
    assert abs(lights["incandescent"]["flux"] - PHI_INC) < 1e-9
    assert 73.0 < extra["neon_lm_per_m"] < 798.0
    assert 0.25 < extra["fill"] < 0.40

    print("### 2. ギャラリーの部屋の DXR レンダリング ({} spp × {} seed = {} spp 相当, 深さ {})".format(
        args.spp, len(seeds), args.spp * len(seeds), args.depth))
    print()
    print("| 画像 | 解像度 | 表示露出 [s] | 中央値輝度 [cd/m²] | GPU dispatch 合計 [ms] | AS 構築 合計 [ms] | 実時間 合計 [ms] |")
    print("|---|---|---|---|---|---|---|")
    renders = {}

    def do_render(name, scene, size, camera, key, exposure_target=0.18):
        imgs, dispatch, as_ms, wall_total = [], 0.0, 0.0, 0.0
        for i, sd in enumerate(seeds):
            pfm_i = out / f"{name}_s{i}.pfm"
            img_i, stats, wall_ms, msg = eg.render(renderer, scene, pfm_i, args.spp, sd, args.depth)
            imgs.append(img_i)
            wall_total += wall_ms
            dispatch += float(stats.get("gpu_dispatch_ms") or 0.0)
            as_ms += float(stats.get("gpu_as_build_ms") or 0.0)
            adapter = stats.get("adapter")
            for p in (pfm_i, Path(str(pfm_i) + ".json")):
                p.unlink(missing_ok=True)
        img = np.mean(imgs, axis=0)
        el.write_pfm(out / f"{name}.pfm", img)
        exp, median = eg.auto_exposure(img, exposure_target)
        png = out / f"{name}.png"
        Image.fromarray(eg.display(img, exp)).save(png)
        row = dict(file=png.name, size=list(size), spp=args.spp, seeds=seeds,
                   spp_total=args.spp * len(seeds), depth=args.depth,
                   exposure=float(exp), median_luminance=median,
                   gpu_dispatch_ms=dispatch, gpu_as_build_ms=as_ms, wall_ms=wall_total,
                   adapter=adapter, mean_luminance=float(eg.luminance(img).mean()),
                   camera=list(camera))
        renders[name] = row
        print("| {} | {}x{} | {:.3e} | {:.3g} | {:.2f} | {:.2f} | {:.0f} |".format(
            name, size[0], size[1], exp, median, dispatch, as_ms, wall_total))
        return img

    gallery_keys = ["incandescent", "incandescent_dim", "fluorescent", "led", "neon"]
    gal_imgs = {}
    for key in gallery_keys:
        scene = scenes / f"gallery_{key}.rt"
        write_scene(scene, args.size, key, lights)
        gal_imgs[key] = do_render(f"gallery_{key}", scene, args.size, CAMERA, key)
    open_imgs = {}
    for key, cam in CLOSEUPS.items():
        scene = scenes / f"closeup_{key}.rt"
        write_scene(scene, args.closeup_size, key, lights, camera=cam)
        open_imgs[key] = do_render(f"closeup_{key}", scene, args.closeup_size, cam, key)
    print()

    print("### 3. 検証 (壁の色度・調光の輝度比・発光面の画素値)")
    print()
    print("| 項目 | 期待 | 描画 | 差 |")
    print("|---|---|---|---|")
    checks = {}
    rois = {}
    for key in gallery_keys:
        d = lights[key]
        mean, std, rect = eg.roi_stats(gal_imgs[key], CAMERA, WALL_ROI)
        rois[key] = mean
        mx, my = el.xy_of(el.XYZ_FROM_RGB @ mean)
        diff = abs(mx - d["xy"][0]) + abs(my - d["xy"][1])
        checks[f"{key}_wall_xy_diff"] = float(diff)
        print("| {} の壁の色度差 \\|dx\\|+\\|dy\\| | ({:.5f}, {:.5f}) | ({:.5f}, {:.5f}) | {:.2e} |".format(
            d["name"], d["xy"][0], d["xy"][1], mx, my, diff))
        assert diff < 2e-3, (key, diff)

    Y_full = float(eg.luminance(rois["incandescent"]))
    Y_dim = float(eg.luminance(rois["incandescent_dim"]))
    Y_ratio_meas = Y_dim / Y_full
    Y_ratio_pred = lights["incandescent_dim"]["luminance"] / lights["incandescent"]["luminance"]
    checks["dim_Y_ratio_pred"] = float(Y_ratio_pred)
    checks["dim_Y_ratio_measured"] = float(Y_ratio_meas)
    print("| 白熱灯 調光の壁の輝度比 | {:.5f} | {:.5f} | {:.3e} |".format(
        Y_ratio_pred, Y_ratio_meas, abs(Y_ratio_meas - Y_ratio_pred)))
    assert abs(Y_ratio_meas - Y_ratio_pred) / Y_ratio_pred < 1e-3

    print()
    print("発光面そのものの画素値 (投影中心の ±2 px の最大値、shot noise なし):")
    print()
    print("| 発光面 | 期待 RGB [cd/m²] | 描画の最大画素 RGB | 差 | 備考 |")
    print("|---|---|---|---|---|")
    emitted = {}
    for key in gallery_keys:
        d = lights[key]
        px, py = el.project(EMITTERS[key], CAMERA, args.size)
        boxmax, box = box_max(gal_imgs[key], px, py, r=2)
        subpixel = key in ("incandescent", "incandescent_dim")
        if subpixel:
            # The coil is < 1 px wide: the brightest pixel holds only the covered fraction
            # of the emitter radiance (area x radiance is conserved).
            cov = float(np.mean(boxmax / d["rgb"]))
            rel = 1.0 - cov
            emitted[key] = dict(max_rgb=list(map(float, boxmax)), rel_diff=float(rel),
                                coverage=cov, box=list(map(int, box)))
            checks[f"{key}_emitter_coverage"] = cov
            note = "コイル幅 {:.2f} px、画素の被覆率 {:.3f} (画素は一部だけ覆う)".format(widths[key], cov)
            print("| {} | {} | {} | {:.2e} | {} |".format(
                d["name"], eg.fmt(d["rgb"]), eg.fmt(boxmax), rel, note))
            assert 0.3 < cov < 1.02, (cov, boxmax, d["rgb"])
        else:
            rel = float(np.max(np.abs(boxmax - d["rgb"]) / np.maximum(d["rgb"], 1e-9)))
            emitted[key] = dict(max_rgb=list(map(float, boxmax)), rel_diff=rel, box=list(map(int, box)))
            checks[f"{key}_emitter_pixel_rel_diff"] = rel
            print("| {} | {} | {} | {:.2e} | {} |".format(
                d["name"], eg.fmt(d["rgb"]), eg.fmt(boxmax), rel, "画素が発光面で完全に覆われる"))
            assert rel < 0.01, (key, rel, boxmax, d["rgb"])
    print()

    if args.cpu is not None and args.cpu.exists():
        print("### 4. CPU (rt_render) との照合: 64x64, {} spp, 同じ seed".format(args.spp))
        print()
        print("| 場面 | 全画面 相対 RMSE | 平均 RGB の最大相対差 |")
        print("|---|---|---|")
        for key in ("incandescent", "neon"):
            scene = scenes / f"gallery_{key}_small.rt"
            write_scene(scene, (64, 64), key, lights)
            cpu_img, _, _, _ = eg.render(args.cpu, scene, out / f"gallery_{key}_small_cpu.pfm",
                                         args.spp, args.seed, args.depth)
            gpu_img, _, _, _ = eg.render(renderer, scene, out / f"gallery_{key}_small_gpu.pfm",
                                         args.spp, args.seed, args.depth)
            rel_rmse = float(np.sqrt(((gpu_img - cpu_img) ** 2).mean()) / np.sqrt((cpu_img ** 2).mean()))
            cpu_mean = cpu_img.mean(axis=(0, 1))
            mean_rel = float(np.max(np.abs(gpu_img.mean(axis=(0, 1)) - cpu_mean)) / cpu_mean.max())
            checks[f"cpu_gpu_{key}_relative_rmse"] = rel_rmse
            checks[f"cpu_gpu_{key}_mean_relative"] = mean_rel
            print("| {} の部屋 | {:.3e} | {:.3e} |".format(key, rel_rmse, mean_rel))
            assert mean_rel < 1e-3, (key, mean_rel)
        print()

    print("assert: すべて通過")

    # ---------------- contact sheet
    tiles = [(f"{k}  ({lights[k]['luminance']:.3g} cd/m2)", gal_imgs[k], renders[f"gallery_{k}"]["exposure"])
             for k in gallery_keys]
    tiles += [(f"closeup: {k}", open_imgs[k], renders[f"closeup_{k}"]["exposure"]) for k in CLOSEUPS]
    tile_w, tile_h = 640, 500
    cols = 3
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (tile_w * cols, (tile_h + 20) * rows), "black")
    draw = ImageDraw.Draw(sheet)
    for i, (label, img, exp) in enumerate(tiles):
        pil = Image.fromarray(eg.display(img, exp))
        pil.thumbnail((tile_w, tile_h - 20), Image.Resampling.LANCZOS)
        cx, cy = (i % cols) * tile_w, (i // cols) * (tile_h + 20)
        draw.text((cx + 4, cy + 3), label, fill="white")
        sheet.paste(pil, (cx + (tile_w - pil.width) // 2, cy + 20))
    sheet.save(out / "_sheet.png")

    report = dict(
        settings=dict(spp=args.spp, seed=args.seed, seeds=seeds, accumulate=args.accumulate, depth=args.depth,
                      gallery_size=list(args.size), closeup_size=list(args.closeup_size),
                      camera=list(CAMERA), wall_roi=list(WALL_ROI), renderer=str(renderer),
                      cpu=str(args.cpu) if args.cpu else None,
                      constants=dict(T0=T0, dim_p=DIM_P, T_dim=T_DIM, phi_inc=PHI_INC,
                                     glass_tau=GLASS_TAU, wire_d=WIRE_D, wire_l=WIRE_L,
                                     fil_d=FIL_D, fil_l=FIL_L, t8_d=T8_D, t8_emit_len=T8_LG,
                                     t8_lv=T8_LV, t8_rated=T8_RATED, led_s=LED_S, led_lv=LED_LV,
                                     led_rated=LED_RATED, neon_d=NEON_D, neon_l=NEON_L,
                                     neon_lv=NEON_LV, larrabee="JOSA 49, 619 (1959) Table II")),
        lamps={k: dict(name=v["name"], form=v["form"], luminance_cd_m2=v["luminance"],
                       flux_lm=v["flux"], rated_lm=v["rated"],
                       rgb_cd_m2=list(map(float, v["rgb"])), xy=list(map(float, v["xy"])),
                       width_px=float(widths[k]))
               for k, v in lights.items()},
        tungsten_extra={k: float(v) for k, v in extra.items()},
        renders=renders, checks=checks, emitter_pixels=emitted)
    (out / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    if args.measurements:
        args.measurements.parent.mkdir(parents=True, exist_ok=True)
        args.measurements.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
