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
- discharge lamps (led-research 08, 09, 12, 13): arc tubes hung from the ceiling,
  each emitting its physical model colour at L = Phi_rated / (pi A):
    mercury 400 W: clear quartz, Hg visible lines 404.7/435.8/546.1/578.0 nm
      (JOSA 56, 1693 Table I; led-research 08), arc tube D 16 mm x 60 mm, 22,000 lm.
    sodium 250 W (HPS): 589.3 nm band sigma 4.0 nm with self-reversal depth d 0.6
      (led-research 09), arc tube D 10 mm x 40 mm, 28,000 lm.
    metal halide 400 W: Hg lines + In 451.1 / Tl 535.0 / Na 589.0, 589.6 nm,
      In:Tl:Na = 0.17:0.17:0.65, a = 3.85 (led-research 12), arc tube D 12 mm x 50 mm,
      36,000 lm.
    xenon 300 W: 6200 K blackbody + Xe visible lines 462.4/467.1 nm, f_vis = 0
      (led-research 13), arc tube D 8 mm x 30 mm (horizontal), 6,000 lm.

Diffusion (docs/emission-diffusion.md): the mercury and HPS lamps have an opaque
coated/frosted outer bulb, so their light leaves the envelope and not the arc
tube.  The emitter is moved to the envelope with the same flux and
L = Phi / (pi A_env).  Metal halide and xenon are short-arc types with clear
quartz envelopes, so their emitter stays the arc tube.  Each discharge lamp
gets a white diffuse canopy (rho = 0.80), the room uses typical paint albedos,
the path depth is 8, and --fog renders the same rooms with a homogeneous
absorbing-scattering medium (HG phase).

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
import photometry_profile as pp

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

# ---------------------------------------------------------------- discharge lamps (led-research 08, 09, 12, 13)
HG_VIS = [(404.7, 1.00), (435.8, 1.23), (546.1, 1.70), (578.0, 1.05)]  # JOSA 56, 1693 Table I
SOD_SIGMA, SOD_D = 4.0, 0.6


def xyz_lines(lines):
    wl = np.array([l[0] for l in lines], dtype=float)
    w = np.array([l[1] for l in lines], dtype=float)
    x, y, z = el.cmf(wl)
    return np.array([(w * x).sum(), (w * y).sum(), (w * z).sum()])


def xyz_hps(sigma=SOD_SIGMA, d=SOD_D, step=0.05):
    lam = np.arange(360.0, 831.0, step)
    gg = np.exp(-0.5 * ((lam - 589.3) / sigma) ** 2)
    spd = gg * (1.0 - d * np.exp(-0.5 * ((lam - 589.3) / (0.25 * sigma)) ** 2))
    x, y, z = el.cmf(lam)
    return np.array([np.trapezoid(spd * x, lam), np.trapezoid(spd * y, lam),
                     np.trapezoid(spd * z, lam)])


def xyz_mh(f_in=0.17, f_tl=0.17, f_na=0.65, a=3.85):
    add = [(451.1, f_in), (535.0, f_tl), (589.0, f_na * 2.0 / 3.0), (589.6, f_na / 3.0)]
    return xyz_lines(HG_VIS) + a * xyz_lines(add)


# Diffusion of the discharge lamps (docs/emission-diffusion.md):
#   mercury  phosphor-coated outer bulb, an opaque diffuser: the light leaves the
#            envelope, not the 16 mm arc tube.  Same flux, L = Phi / (pi A_env).
#   sodium   frosted (diffusing) outer bulb, treated the same way.
#   metal halide, xenon: short-arc types with clear quartz envelopes, so the
#            emitter stays the arc tube (a clear shell would only add refraction).
# Envelope: closed cylinder D x L [m], area = pi D L + 2 pi (D/2)^2.
DISCHARGE = [
    dict(key="mercury", name="水銀灯 400 W (蛍光体コート外管, Hg 4 線)", xyz=xyz_lines(HG_VIS),
         form="外管 D 120 mm × 180 mm", arc=(0.016, 0.060), flux=22000.0,
         centre=(-1.25, 2.34, -0.15), axis="y", envelope=(0.120, 0.180)),
    dict(key="sodium", name="高圧ナトリウム灯 250 W (拡散外管, σ 4.0 nm, d 0.6)", xyz=xyz_hps(),
         form="外管 D 90 mm × 170 mm", arc=(0.010, 0.040), flux=28000.0,
         centre=(0.10, 2.34, -0.20), axis="y", envelope=(0.090, 0.170)),
    dict(key="metalhalide", name="メタルハライド灯 400 W (透明石英, In-Tl-Na 3 線)", xyz=xyz_mh(),
         form="アーク管 円柱 D 12 mm × 50 mm", arc=(0.012, 0.050), flux=36000.0,
         centre=(1.50, 2.34, -0.25), axis="y", envelope=None),
    dict(key="xenon", name="キセノン灯 300 W (透明石英, 6200 K 連続成分)",
         xyz=el.xyz_of(el.planck_nm(el.LAM, 6200.0)),
         form="アーク管 円柱 D 8 mm × 30 mm (横)", arc=(0.008, 0.030), flux=6000.0,
         centre=(1.80, 2.36, -1.85), axis="x", envelope=None),
]
DISCHARGE_KEYS = [d["key"] for d in DISCHARGE]


def emit_dim(d):
    """(diameter, length) [m] of the emitting surface."""
    return d["envelope"] if d["envelope"] else d["arc"]


def env_area(D, L):
    """Emitting lateral band of the envelope [m^2].  The two ends are the dark cap
    (only quads may emit); a real bulb also emits from them, so the band radiance is
    higher than the true bulb radiance by (pi D L + pi D^2/2) / (pi D L)."""
    return np.pi * D * L


def emit_area(d):
    return env_area(*emit_dim(d)) if d["envelope"] else np.pi * d["arc"][0] * d["arc"][1]


DIA_BY_KEY = {"incandescent": FIL_D, "incandescent_dim": FIL_D, "fluorescent": T8_D,
              "led": LED_S, "neon": NEON_D, **{d["key"]: emit_dim(d)[0] for d in DISCHARGE}}
AREA_BY_KEY = {"incandescent": A_COIL, "incandescent_dim": A_COIL, "fluorescent": A_T8,
               "led": A_LED, "neon": A_NEON, **{d["key"]: emit_area(d) for d in DISCHARGE}}

# White diffuse canopy (luminaire reflector) above each discharge lamp [m from the
# lamp centre], and the room reflectances (white paint 0.80, ceiling 0.85, grey floor).
CANOPY = dict(rim_y=0.12, apex_y=0.26, rim_r=0.20, apex_r=0.03, rho=0.80, sides=24)
ALBEDO = dict(wall=0.80, ceil=0.85, floor=0.55, off=0.70)

# Homogeneous haze for the atmosphere study: sigma_a, sigma_s [1/m], HG g.
# sigma_t = 0.042 /m gives the Koschmieder visibility 3.912 / sigma_t = 93 m;
# single-scattering albedo omega = sigma_s / sigma_t = 0.952; g = 0.4.
FOG = (0.002, 0.040, 0.4)
FOG_BOX = ((-2.4, 0.0, -2.4), (2.4, 2.8, 4.2))


def canopy_capture(d, n_surf=6000, n_dir=48, seed=20261224):
    """Fraction of the lamp flux that hits the canopy (Monte Carlo, fixed seed).

    The canopy is a cone of revolution with the apex above the rim, so a ray that
    starts at radius r0 and height y0 and leaves with cylindrical direction
    (radial a, tangential b, axial c) meets the cone where
    (r0 + a t)^2 + (b t)^2 = (K - s c t)^2, with slope s = dr/dy > 0 and
    K = r_apex + s (y_apex - y0).  Points are uniform in area on the emitting
    surface, directions cosine weighted about the normal, so the mean of the hit
    indicator is the fraction of the outgoing flux.
    """
    rng = np.random.default_rng(seed)
    D, L = emit_dim(d)
    r = 0.5 * D
    phi = rng.uniform(0.0, 2.0 * np.pi, n_surf)
    p = np.stack([r * np.cos(phi), rng.uniform(-0.5 * L, 0.5 * L, n_surf), r * np.sin(phi)], 1)
    nv = np.stack([np.cos(phi), np.zeros(n_surf), np.sin(phi)], 1)
    t1 = np.cross(nv, np.array([0.0, 0.0, 1.0]))
    fixed = np.linalg.norm(t1, axis=1) < 1e-9
    t1[fixed] = np.cross(nv[fixed], np.array([1.0, 0.0, 0.0]))
    t1 /= np.linalg.norm(t1, axis=1, keepdims=True)
    t2 = np.cross(nv, t1)
    u1 = rng.uniform(0.0, 1.0, (len(p), n_dir))
    u2 = rng.uniform(0.0, 1.0, (len(p), n_dir))
    sn, cs = np.sqrt(u1), 2.0 * np.pi * u2
    dirs = (sn * np.cos(cs))[..., None] * t1[:, None] + (sn * np.sin(cs))[..., None] * t2[:, None] \
        + np.sqrt(1.0 - u1)[..., None] * nv[:, None]
    x, y, z = p[:, 0:1], p[:, 1:2], p[:, 2:3]
    h = np.hypot(x, z)
    erx, erz = x / np.maximum(h, 1e-12), z / np.maximum(h, 1e-12)
    a = dirs[..., 0] * erx + dirs[..., 2] * erz
    b = -dirs[..., 0] * erz + dirs[..., 2] * erx
    c = dirs[..., 1]
    s = (CANOPY["rim_r"] - CANOPY["apex_r"]) / (CANOPY["apex_y"] - CANOPY["rim_y"])
    K = CANOPY["apex_r"] + s * (CANOPY["apex_y"] - y)
    A = a * a + b * b - s * s * c * c
    B = 2.0 * h * a + 2.0 * K * s * c
    C = h * h - K * K
    disc = B * B - 4.0 * A * C
    ok = disc > 0.0
    sq = np.sqrt(np.where(ok, disc, 0.0))
    den = np.where(np.abs(A) < 1e-12, 1.0, 2.0 * A)
    r1 = (-B + sq) / den
    r2 = (-B - sq) / den
    t = np.minimum(np.where(r1 > 0.0, r1, np.inf), np.where(r2 > 0.0, r2, np.inf))
    hit_y = y + t * c
    hit = ok & np.isfinite(t) & (hit_y >= CANOPY["rim_y"]) & (hit_y <= CANOPY["apex_y"])
    return float(hit.mean())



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
    for d in DISCHARGE:
        key, xyz_unit, flux = d["key"], d["xyz"], d["flux"]
        rgb_raw_unit = el.RGB_FROM_XYZ @ (xyz_unit / xyz_unit[1])
        rgb_unit, t = eg.gamut_map(rgb_raw_unit)
        area = emit_area(d)
        L = flux / (np.pi * area)
        lights[key] = dict(name=d["name"], form=d["form"], rgb=L * rgb_unit,
                           xy=el.xy_of(el.XYZ_FROM_RGB @ rgb_unit),
                           xy_raw=el.xy_of(xyz_unit), luminance=L,
                           flux=np.pi * area * L, rated=flux, white_added=float(t),
                           D=emit_dim(d)[0], EL=emit_dim(d)[1],
                           arc_area=float(np.pi * d["arc"][0] * d["arc"][1]))
    extra = dict(Yw=Yw, Ywd=Ywd, L_coil=L_coil, L_coil_dim=L_coil_dim,
                 wire_area=np.pi * WIRE_D * WIRE_L,
                 wire_area_need=PHI_INC / (np.pi * Yw * GLASS_TAU),
                 fill=(PHI_INC / (np.pi * Yw * GLASS_TAU)) / A_COIL,
                 T8_LV_req=T8_LV_req, LED_LV_req=LED_LV_req,
                 neon_lm_per_m=NEON_LV * np.pi * np.pi * NEON_D)
    return lights, extra


def sample_led_product(seed):
    """Exploratory correlated LED flux / pump-wavelength bin; not measured stats."""
    rng = np.random.default_rng(seed)
    z = rng.standard_normal(2)
    z_flux = z[0]
    z_pump = 0.55 * z[0] + np.sqrt(1.0 - 0.55**2) * z[1]
    flux_scale = float(np.clip(1.0 + 0.06 * z_flux, 0.80, 1.20))
    pump_shift_nm = float(np.clip(2.5 * z_pump, -5.0, 5.0))

    model = el.build_models()["led"]
    pump = el.g(el.LAM, 450.0 + pump_shift_nm, 11.0)
    phosphor = 0.6 * el.g(el.LAM, 545.0, 40.0) + 0.4 * el.g(el.LAM, 615.0, 55.0)
    xyz = el.xyz_of(pump + model["r"] * phosphor)
    luminance = LED_LV * flux_scale
    rgb_raw = el.RGB_FROM_XYZ @ (xyz / xyz[1] * luminance)
    rgb, white_added = eg.gamut_map(rgb_raw)
    mapped_xy = el.xy_of(el.XYZ_FROM_RGB @ rgb)
    raw_xy = el.xy_of(xyz)
    return {
        "seed": int(seed),
        "flux_scale": flux_scale,
        "luminance_cd_m2": float(luminance),
        "flux_lm": float(np.pi * A_LED * luminance),
        "pump_shift_nm": pump_shift_nm,
        "raw_xy": tuple(map(float, raw_xy)),
        "mapped_xy": tuple(map(float, mapped_xy)),
        "cct_approx_k": float(el.cct_mccamy(*raw_xy)),
        "rgb_cd_m2": np.asarray(rgb, dtype=float),
        "white_added": float(white_added),
        "model": "450 nm Gaussian pump shifted, existing two phosphor bands unchanged",
        "latent_correlation_flux_pump_shift": 0.55,
        "flux_sigma_fraction": 0.06,
        "pump_shift_sigma_nm": 2.5,
        "empirical": False,
    }


def apply_led_product(lights, product):
    if product is None:
        return
    d = lights["led"]
    d.update(rgb=product["rgb_cd_m2"], xy=product["mapped_xy"], xy_raw=product["raw_xy"],
             luminance=product["luminance_cd_m2"], flux=product["flux_lm"],
             product_variant=True)
    d["name"] += " (製品差シナリオ)"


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
    "mercury": ((-0.55, 1.85, 0.60), (-1.25, 2.34, -0.15), (0.0, 1.0, 0.0), 40.0),
    "sodium": ((0.80, 1.85, 0.50), (0.10, 2.34, -0.20), (0.0, 1.0, 0.0), 40.0),
    # the clear-arc lamps have no big bulb, so look at the arc from its own height:
    # from below, the 0.4 m canopy hides the thin tube.
    "metalhalide": ((2.10, 2.29, 0.55), (1.50, 2.34, -0.25), (0.0, 1.0, 0.0), 32.0),
    "xenon": ((1.45, 2.28, -1.05), (1.80, 2.36, -1.85), (0.0, 1.0, 0.0), 36.0),
}
EMITTERS = {  # key -> centre of the emitting surface (projected for the pixel check)
    "incandescent": (-0.45, 2.12, -0.50),
    "incandescent_dim": (-0.45, 2.12, -0.50),
    "fluorescent": (-1.30, 2.66, -1.30),
    "led": (1.10, 2.790, -0.90),
    "neon": (0.00, 1.35, -2.355),
    **{d["key"]: d["centre"] for d in DISCHARGE},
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


def tube_ends(cx, cy, cz, length, axis):
    if axis == "y":
        return (cx, cy - 0.5 * length, cz), (cx, cy + 0.5 * length, cz)
    return (cx - 0.5 * length, cy, cz), (cx + 0.5 * length, cy, cz)


def cone_tris(cx, cz, y_rim, y_apex, rim_r=None, apex_r=None, sides=None):
    """Cone shade: (p, u, v) triangles with the normal facing down into the room."""
    rim_r = CANOPY["rim_r"] if rim_r is None else rim_r
    apex_r = CANOPY["apex_r"] if apex_r is None else apex_r
    sides = CANOPY["sides"] if sides is None else sides
    ang = 2.0 * np.pi * np.arange(sides + 1) / sides
    ring = lambda rad, yy: [np.array([cx + rad * np.cos(t), yy, cz + rad * np.sin(t)]) for t in ang]
    rim, apex = ring(rim_r, y_rim), ring(apex_r, y_apex)
    tris = []
    for k in range(sides):
        for p, q, r in ((rim[k], rim[k + 1], apex[k + 1]), (rim[k], apex[k + 1], apex[k])):
            n = np.cross(q - p, r - p)
            tris.append((p, q, r) if n[1] < 0.0 else (p, r, q))
    centre = np.array([cx, y_apex, cz])
    for k in range(sides):
        n = np.cross(apex[k + 1] - centre, apex[k] - centre)
        tris.append((centre, apex[k + 1], apex[k]) if n[1] < 0.0 else (centre, apex[k], apex[k + 1]))
    return tris


def box_quads(x0, x1, y0, y1, z0, z1):
    return [
        ((x0, y0, z0), (x1 - x0, 0, 0), (0, 0, z1 - z0)),
        ((x0, y1, z0), (x1 - x0, 0, 0), (0, 0, z1 - z0)),
        ((x0, y0, z0), (x1 - x0, 0, 0), (0, y1 - y0, 0)),
        ((x0, y0, z1), (x1 - x0, 0, 0), (0, y1 - y0, 0)),
        ((x0, y0, z0), (0, y1 - y0, 0), (0, 0, z1 - z0)),
        ((x1, y0, z0), (0, y1 - y0, 0), (0, 0, z1 - z0)),
    ]


def oriented_box_quads(center, width, height, depth, yaw_deg):
    """Six opaque quad faces for a box rotated around the room's vertical axis."""
    center = np.asarray(center, dtype=float)
    angle = np.radians(yaw_deg)
    c, s = np.cos(angle), np.sin(angle)
    R = np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]])
    local = box_quads(-width / 2, width / 2, -height / 2, height / 2,
                      -depth / 2, depth / 2)
    return [(center + R @ np.asarray(p), R @ np.asarray(u), R @ np.asarray(v))
            for p, u, v in local]


def fmtv(*v):
    return " ".join(f"{float(x):.9g}" for x in v)


def rgb3(r):
    return f"{r:.2f} {r:.2f} {r:.2f}"


def led_panel_pose(led_mount=None):
    lx, lz = FIX["led_x"], FIX["led_z"]
    tx = tz = 0.0
    if led_mount is not None:
        lx += led_mount["dx"]
        lz += led_mount["dz"]
        tx, tz = np.radians([led_mount["tilt_x_deg"], led_mount["tilt_z_deg"]])
    Rx = np.array([[1, 0, 0], [0, np.cos(tx), -np.sin(tx)], [0, np.sin(tx), np.cos(tx)]])
    Rz = np.array([[np.cos(tz), -np.sin(tz), 0], [np.sin(tz), np.cos(tz), 0], [0, 0, 1]])
    R = Rz @ Rx
    outer_side = LED_S + 0.04
    panel_y_extent = 0.5 * outer_side * (abs(R[1, 0]) + abs(R[1, 2]))
    centre = np.array([lx, ROOM[1] - 0.006 - panel_y_extent, lz])
    return centre, R, outer_side


def write_scene(path, size, active, lights, camera=CAMERA, fog=None, albedo=None,
                led_mount=None, occluder=None, photometry_file=None):
    w, h = size
    X, Y, Z = ROOM
    ey, tgt, up, fov = camera
    lamp_mat = "lamp"
    inc_on = active in ("incandescent", "incandescent_dim")
    t8_on = active == "fluorescent"
    led_on = active == "led"
    neon_on = active == "neon"
    albedo = ALBEDO if albedo is None else albedo
    lines = [
        f"size {w} {h}",
        "camera " + fmtv(*ey) + "  " + fmtv(*tgt) + "  " + fmtv(*up) + f"  {fov:g}",
        "material wall diffuse " + rgb3(albedo["wall"]),
        "material ceil diffuse " + rgb3(albedo["ceil"]),
        "material floor diffuse " + rgb3(albedo["floor"]),
        "material dark diffuse 0.02 0.02 0.02",
        "material cord diffuse 0.04 0.04 0.04",
        "material reflector diffuse 0.80 0.80 0.80",
        "material off diffuse " + rgb3(albedo["off"]),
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
    if active == "led" and photometry_file is not None:
        lines.append(f"photometry {lamp_mat} {photometry_file}")
    for p0, u, v in box_quads(0.65, 1.55, 0.0, 0.72, -0.15, 0.65):
        lines.append("quad table " + fmtv(*p0) + "  " + fmtv(*u) + "  " + fmtv(*v))
    for p0, u, v in box_quads(-1.80, -1.25, 0.0, 0.42, -1.60, -1.10):
        lines.append("quad cube " + fmtv(*p0) + "  " + fmtv(*u) + "  " + fmtv(*v))

    if occluder is not None:
        lines.append("material obstruction diffuse 0.18 0.18 0.18")
        for p0, u, v in oriented_box_quads(
                occluder["center"], occluder["width"], occluder["thickness"],
                occluder["depth"], occluder["yaw_deg"]):
            lines.append("quad obstruction " + fmtv(*p0) + "  " + fmtv(*u) + "  " + fmtv(*v))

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
    # Rotate local panel basis around x then z. Cross(u,v) remains the emitting
    # normal; the frame and diffuser share the same rigid pose.
    panel_c, R, outer_side = led_panel_pose(led_mount)
    def panel_quad(side, y_offset):
        u = R @ np.array([side, 0.0, 0.0])
        v = R @ np.array([0.0, 0.0, side])
        p = panel_c + np.array([0.0, y_offset, 0.0]) - 0.5 * (u + v)
        return "  ".join((fmtv(*p), fmtv(*u), fmtv(*v)))
    lines.append("quad dark " + panel_quad(outer_side, 0.0))
    lines.append("quad " + (lamp_mat if led_on else "off") + " " + panel_quad(LED_S, -0.004))

    # 4. neon: backing board, glass tube, dark electrode boots
    ny, nz = FIX["neon_y"], FIX["neon_z"]
    lines.append("quad board " + fmtv(-0.70, 1.21, -2.385) + "  " + fmtv(1.40, 0, 0) + "  " + fmtv(0, 0.28, 0))
    add_prism((FIX["neon_x0"], ny, nz), (FIX["neon_x1"], ny, nz), NEON_D / 2, TUBE_SIDES,
              lamp_mat if neon_on else "off", "dark")
    add_prism((FIX["neon_x0"] - 0.03, ny, nz), (FIX["neon_x0"], ny, nz), NEON_D / 2 + 0.002, 24, "dark")
    add_prism((FIX["neon_x1"], ny, nz), (FIX["neon_x1"] + 0.03, ny, nz), NEON_D / 2 + 0.002, 24, "dark")

    # 5. discharge lamps: coated envelope (diffuser) or clear arc, canopy, cord
    for d in DISCHARGE:
        mat = lamp_mat if active == d["key"] else "off"
        cx, cy, cz = d["centre"]
        if d["envelope"] is not None:
            # opaque coated/frosted envelope: the lateral band is the light source,
            # the two ends are the dark cap (only quads may emit).
            p0, p1 = tube_ends(cx, cy, cz, d["envelope"][1], d["axis"])
            add_prism(p0, p1, d["envelope"][0] / 2.0, TUBE_SIDES, mat, "dark")
        else:
            p0, p1 = tube_ends(cx, cy, cz, d["arc"][1], d["axis"])
            add_prism(p0, p1, d["arc"][0] / 2.0, TUBE_SIDES, mat, "dark")
        # thin dark stem from the lamp to the canopy apex (the lamp hangs from it)
        top_y = cy + (0.5 * d["envelope"][1] if d["envelope"] else 0.5 * d["arc"][1])
        if d["axis"] == "x":
            top_y = cy
        if top_y < cy + CANOPY["apex_y"] - 1e-6:
            add_prism((cx, top_y, cz), (cx, cy + CANOPY["apex_y"], cz), 0.0015, 8, "dark")
        for p, q, r in cone_tris(cx, cz, cy + CANOPY["rim_y"], cy + CANOPY["apex_y"]):
            lines.append("triangle reflector " + fmtv(*p) + "  " + fmtv(*(q - p))
                         + "  " + fmtv(*(r - p)))
        add_prism((cx, cy + CANOPY["apex_y"], cz), (cx, Y, cz), 0.0045, 16, "cord")

    if fog is not None:
        sa, ss, g = fog
        lines.append("medium " + fmtv(sa, ss, g) + "  " + fmtv(*FOG_BOX[0])
                     + "  " + fmtv(*FOG_BOX[1]))
    Path(path).write_text("\n".join(lines) + "\n")


def sample_installation(seed):
    """Sample correlated room reflectances for an exploratory installation case.

    Sigmas are scenario controls, not a fit to measured rooms. A common paint
    quality latent variable couples the surfaces so one seed does not move every
    albedo independently.
    """
    rng = np.random.default_rng(seed)
    z = rng.standard_normal(4)
    latents = {
        "wall": z[0],
        "ceil": 0.75 * z[0] + np.sqrt(1.0 - 0.75**2) * z[1],
        "floor": 0.45 * z[0] + np.sqrt(1.0 - 0.45**2) * z[2],
        "off": 0.65 * z[0] + np.sqrt(1.0 - 0.65**2) * z[3],
    }
    sigma = {"wall": 0.04, "ceil": 0.035, "floor": 0.06, "off": 0.04}
    values = {key: float(f"{np.clip(ALBEDO[key] + sigma[key] * latents[key], 0.02, 0.98):.2f}")
              for key in ALBEDO}
    mount = rng.standard_normal(4)
    dx = float(np.clip(0.08 * mount[0], -0.20, 0.20))
    dz = float(np.clip(0.08 * mount[1], -0.20, 0.20))
    # A panel shifted off the room centre is aimed back toward it. Extra mounting
    # error is small and independent; the dominant tilt is correlated with offset.
    tilt_x = float(np.clip(12.0 * dz + 0.25 * mount[2], -3.0, 3.0))
    tilt_z = float(np.clip(-12.0 * dx + 0.25 * mount[3], -3.0, 3.0))
    obstacle_z = rng.standard_normal(6)
    width_latent = 0.4 * obstacle_z[0] + np.sqrt(1.0 - 0.4**2) * obstacle_z[1]
    depth_latent = 0.3 * obstacle_z[0] + np.sqrt(1.0 - 0.3**2) * obstacle_z[2]
    occluder = {
        "center": [float(np.clip(0.10 + 0.18 * obstacle_z[0], -0.30, 0.50)),
                   float(np.clip(1.90 + 0.10 * obstacle_z[3], 1.70, 2.10)),
                   float(np.clip(-1.65 + 0.10 * obstacle_z[4], -1.90, -1.40))],
        "width": float(np.clip(0.60 + 0.08 * width_latent, 0.42, 0.78)),
        "thickness": 0.06,
        "depth": float(np.clip(0.42 + 0.07 * depth_latent, 0.27, 0.58)),
        "yaw_deg": float(np.clip(6.0 * obstacle_z[5], -18.0, 18.0)),
        "albedo": 0.18,
    }
    return {"albedo": values,
            "led_mount": {"dx": dx, "dz": dz,
                          "tilt_x_deg": tilt_x, "tilt_z_deg": tilt_z},
            "occluder": occluder}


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
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--measurements", type=Path, help="also write the result JSON here")
    parser.add_argument("--size", type=int, nargs=2, default=(1920, 1440), metavar=("W", "H"))
    parser.add_argument("--closeup-size", type=int, nargs=2, default=(1024, 1024), metavar=("W", "H"))
    # Depth 8 at 1920x1440 keeps width*height*spp*depth under the UINT32 counter limit
    # only with spp <= 128, so the 8x256 runs become 16x128 (same 2048 spp in total).
    parser.add_argument("--spp", type=int, default=128)
    parser.add_argument("--seed", type=int, default=4242)
    parser.add_argument("--accumulate", type=int, default=16,
                        help="number of seeds (seed, seed+1, ...) averaged per image")
    parser.add_argument("--depth", type=int, default=8)
    parser.add_argument("--fog-size", type=int, nargs=2, default=(1280, 960), metavar=("W", "H"))
    parser.add_argument("--fog-accumulate", type=int, default=8,
                        help="seeds averaged in each fog image")
    parser.add_argument("--installation-seed", type=int,
                        help="make reproducible correlated room and fixture-installation variations")
    parser.add_argument("--product-seed", type=int,
                        help="make a reproducible correlated LED output / tint variant")
    parser.add_argument("--photometry", type=Path,
                        help="apply a Type-C .ies or EULUMDAT .ldt angular profile to the LED panel")
    args = parser.parse_args()
    if args.installation_seed is not None and args.installation_seed < 0:
        parser.error("--installation-seed must be nonnegative")
    if args.product_seed is not None and args.product_seed < 0:
        parser.error("--product-seed must be nonnegative")
    seeds = [args.seed + i for i in range(args.accumulate)]

    renderer = args.renderer.resolve()
    out = args.out if args.out is not None else ROOT / "out" / "emission_gallery"
    installation = None
    if args.installation_seed is not None:
        installation = sample_installation(args.installation_seed)
        out = out / "installation_variants" / f"seed_{args.installation_seed}"
    product = sample_led_product(args.product_seed) if args.product_seed is not None else None
    if product is not None:
        out = out / "product_variants" / f"seed_{args.product_seed}"
    scenes = out / "scenes"
    scenes.mkdir(parents=True, exist_ok=True)
    photometry_info = None
    photometry_file = None
    photometry_lut = None
    if args.photometry is not None:
        profile_path = scenes / "led_photometry.rtphot"
        photometry_info = pp.write_profile(args.photometry, profile_path)
        photometry_file = profile_path.name
        photometry_lut, _ = pp.read_profile(profile_path)
    lights, extra = build_lights()
    apply_led_product(lights, product)
    report = {}

    print("### 1. ランプの寸法・形と発光モデル (led-research 06 の定数)")
    if installation is not None:
        albedo = installation["albedo"]
        led_mount = installation["led_mount"]
        print(f"installation seed={args.installation_seed}, correlated room reflectances="
              f"wall={albedo['wall']:.3f}, ceil={albedo['ceil']:.3f}, "
              f"floor={albedo['floor']:.3f}, off={albedo['off']:.3f}")
        print("LED panel mount: "
              f"dx={led_mount['dx']:+.3f} m, dz={led_mount['dz']:+.3f} m, "
              f"tilt_x={led_mount['tilt_x_deg']:+.2f} deg, "
              f"tilt_z={led_mount['tilt_z_deg']:+.2f} deg")
        obstacle = installation["occluder"]
        print("test obstruction: "
              f"center=({obstacle['center'][0]:+.2f}, {obstacle['center'][1]:.2f}, "
              f"{obstacle['center'][2]:+.2f}) m, "
              f"width={obstacle['width']:.2f} m, depth={obstacle['depth']:.2f} m, "
              f"yaw={obstacle['yaw_deg']:+.1f} deg")
        print("(exploratory scenario distribution; not measured product/room statistics)")
    if product is not None:
        print(f"LED product seed={args.product_seed}, flux={product['flux_lm']:.1f} lm "
              f"({product['flux_scale']:.3f}x), pump shift={product['pump_shift_nm']:+.2f} nm, "
              f"xy=({product['raw_xy'][0]:.5f}, {product['raw_xy'][1]:.5f}), "
              f"CCT≈{product['cct_approx_k']:.0f} K")
        print("(exploratory correlated product-bin model; not measured product statistics)")
    if photometry_info is not None:
        print(f"LED angular distribution: {photometry_info['format']}, "
              f"downward share={photometry_info['downward_fraction']:.4f}, "
              f"grid={photometry_info['grid'][0]}x{photometry_info['grid'][1]}")
    print()
    print("| ランプ | 発光面 | 面積 A [m²] | 面輝度 L [cd/m²] | Φ = π A L [lm] | 定格 [lm] | 差 | 画面上の幅 [px] |")
    print("|---|---|---|---|---|---|---|---|")
    widths = {}
    for key in ("incandescent", "incandescent_dim", "fluorescent", "led", "neon") + tuple(DISCHARGE_KEYS):
        d = lights[key]
        dia = DIA_BY_KEY[key]
        widths[key] = radius_px(CAMERA, args.size, EMITTERS[key], dia)
        rated = "—" if d["rated"] is None else f"{d['rated']:.0f}"
        diff = "—" if d["rated"] is None else f"{d['flux'] / d['rated'] - 1:+.2%}"
        print("| {} | {} | {} | {:.4g} | {:.1f} | {} | {} | {:.2f} |".format(
            d["name"], d["form"], AREA_BY_KEY[key],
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
    led_model_flux = np.pi * A_LED * LED_LV
    led_flux_expected = led_model_flux * (1.0 if product is None else product["flux_scale"])
    assert abs(lights["led"]["flux"] / led_flux_expected - 1) < 1e-12
    if product is None:
        assert abs(lights["led"]["flux"] / LED_RATED - 1) < 0.03
    assert abs(lights["incandescent"]["flux"] - PHI_INC) < 1e-9
    assert 73.0 < extra["neon_lm_per_m"] < 798.0
    assert 0.25 < extra["fill"] < 0.40

    print("### 1b. 拡散の物理: 発光面・反射傘・相互反射・深さ (docs/emission-diffusion.md)")
    print()
    print("| ランプ | アーク面積 [m²] | 発光面 | 発光面積 A [m²] | L = Φ/(πA) [cd/m²] | L / L_arc |")
    print("|---|---|---|---|---|---|")
    for d in DISCHARGE:
        A = emit_area(d)
        A_arc = float(np.pi * d["arc"][0] * d["arc"][1])
        L = d["flux"] / (np.pi * A)
        L_arc = d["flux"] / (np.pi * A_arc)
        face = "コート外管 (拡散)" if d["envelope"] else "裸のアーク管"
        print("| {} | {:.4e} | {} | {:.4e} | {:.4e} | {:.4f} |".format(
            d["name"], A_arc, face, A, L, L / L_arc))
        assert abs(np.pi * A * L / d["flux"] - 1.0) < 1e-12

    cap = {}
    print()
    print("| ランプ | 傘が受け止める光束の割合 F | 傘の反射率 ρ | 傘が下向きに戻す光束 ρFΦ [lm] |")
    print("|---|---|---|---|")
    for d in DISCHARGE:
        cap[d["key"]] = canopy_capture(d)
        print("| {} | {:.4f} | {:.2f} | {:.0f} |".format(
            d["name"], cap[d["key"]], CANOPY["rho"], CANOPY["rho"] * cap[d["key"]] * d["flux"]))
        assert 0.0 < cap[d["key"]] < 1.0, (d["key"], cap[d["key"]])

    a_wall = 2.0 * (2.0 * ROOM[2] * ROOM[1]) + 2.0 * ROOM[0] * ROOM[1]
    a_horiz = 2.0 * ROOM[0] * 2.0 * ROOM[2]

    def rho_mean(albedo):
        w = np.array([a_wall, a_horiz, a_horiz])
        r = np.array([albedo["wall"], albedo["ceil"], albedo["floor"]])
        return float(w @ r / w.sum())

    rho_old = rho_mean(dict(wall=0.70, ceil=0.75, floor=0.35))
    rho_new = rho_mean(installation["albedo"] if installation else ALBEDO)
    print()
    print("| 項目 | 値 |")
    print("|---|---|")
    print(f"| 部屋の面積平均反射率 ρ (0.70/0.75/0.35 → 新) | {rho_old:.4f} → {rho_new:.4f} |")
    print(f"| 相互反射の利得 1/(1−ρ) | {1.0 / (1.0 - rho_old):.3f} → {1.0 / (1.0 - rho_new):.3f} |")
    print(f"| 深さ 4 で切る残りの上界 ρ⁴ | {rho_new ** 4:.4f} |")
    print(f"| 深さ {args.depth} で切る残りの上界 ρ^{args.depth} | {rho_new ** args.depth:.4f} |")

    st = FOG[0] + FOG[1]
    fog_dist = abs(CAMERA[0][2] - (-ROOM[2]))
    print()
    print("| 霧 (媒質) | 値 |")
    print("|---|---|")
    print(f"| σa / σs / σt [1/m] | {FOG[0]:.3f} / {FOG[1]:.3f} / {st:.3f} |")
    print(f"| 単一散乱アルベド ω = σs/σt | {FOG[1] / st:.3f} |")
    print(f"| HG 非対称係数 g | {FOG[2]:.2f} |")
    print(f"| Koschmieder 視程 3.912/σt | {3.912 / st:.0f} m |")
    print(f"| カメラから奥壁までの光学的厚さ τ = σt d ({fog_dist:.1f} m) | {st * fog_dist:.4f} |")
    print(f"| その透過率 exp(−τ) | {np.exp(-st * fog_dist):.4f} |")
    assert 0.05 < st * fog_dist < 1.0
    print()

    print("### 2. ギャラリーの部屋の DXR レンダリング ({} spp × {} seed = {} spp 相当, 深さ {})".format(
        args.spp, len(seeds), args.spp * len(seeds), args.depth))
    print()
    print("| 画像 | 解像度 | 表示露出 [s] | 中央値輝度 [cd/m²] | GPU dispatch 合計 [ms] | AS 構築 合計 [ms] | 実時間 合計 [ms] |")
    print("|---|---|---|---|---|---|---|")
    renders = {}

    def do_render(name, scene, size, camera, key, exposure_target=0.18, seed_list=None, extra=(),
                  sobol=True):
        imgs, dispatch, as_ms, wall_total = [], 0.0, 0.0, 0.0
        for i, sd in enumerate(seeds if seed_list is None else seed_list):
            pfm_i = out / f"{name}_s{i}.pfm"
            img_i, stats, wall_ms, msg = eg.render(renderer, scene, pfm_i, args.spp, sd, args.depth,
                                                   sobol=sobol, extra=extra)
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
        used = seeds if seed_list is None else seed_list
        row = dict(file=png.name, size=list(size), spp=args.spp, seeds=used,
                   spp_total=args.spp * len(used), depth=args.depth,
                   exposure=float(exp), median_luminance=median,
                   gpu_dispatch_ms=dispatch, gpu_as_build_ms=as_ms, wall_ms=wall_total,
                   adapter=adapter, mean_luminance=float(eg.luminance(img).mean()),
                   camera=list(camera))
        renders[name] = row
        print("| {} | {}x{} | {:.3e} | {:.3g} | {:.2f} | {:.2f} | {:.0f} |".format(
            name, size[0], size[1], exp, median, dispatch, as_ms, wall_total))
        return img

    gallery_keys = ["incandescent", "incandescent_dim", "fluorescent", "led", "neon"] + DISCHARGE_KEYS
    gal_imgs = {}
    for key in gallery_keys:
        scene = scenes / f"gallery_{key}.rt"
        write_scene(scene, args.size, key, lights,
                    albedo=installation["albedo"] if installation else None,
                    led_mount=installation["led_mount"] if installation else None,
                    occluder=installation["occluder"] if installation else None,
                    photometry_file=photometry_file)
        gal_imgs[key] = do_render(f"gallery_{key}", scene, args.size, CAMERA, key)
    open_imgs = {}
    for key, cam in CLOSEUPS.items():
        scene = scenes / f"closeup_{key}.rt"
        write_scene(scene, args.closeup_size, key, lights, camera=cam,
                    albedo=installation["albedo"] if installation else None,
                    led_mount=installation["led_mount"] if installation else None,
                    occluder=installation["occluder"] if installation else None,
                    photometry_file=photometry_file)
        open_imgs[key] = do_render(f"closeup_{key}", scene, args.closeup_size, cam, key)

    # atmosphere study: the same rooms with the homogeneous haze
    # The DXR volume path reads a 33^3 density grid (x fastest).  A uniform 1.0 grid
    # keeps sigma_t = sigma_a + sigma_s of the analytic medium, so the same scene
    # means the same homogeneous haze.
    fog_seeds = seeds[:args.fog_accumulate]
    fog_grid = scenes / "fog_grid.bin"
    fog_grid.write_bytes(np.ones(33 ** 3, dtype="<f4").tobytes())
    # --path-sobol is surface-only, so the haze images use plain sampling (camera
    # stratification is still on).
    fog_extra = ("--density-grid", str(fog_grid), "--camera-sobol")
    fog_imgs = {}
    for key in ("mercury", "sodium"):
        scene = scenes / f"gallery_{key}_fog.rt"
        write_scene(scene, args.fog_size, key, lights, fog=FOG,
                    albedo=installation["albedo"] if installation else None,
                    led_mount=installation["led_mount"] if installation else None,
                    occluder=installation["occluder"] if installation else None,
                    photometry_file=photometry_file)
        fog_imgs[key] = do_render(f"gallery_{key}_fog", scene, args.fog_size, CAMERA, key,
                                  seed_list=fog_seeds, extra=fog_extra, sobol=False)
    scene = scenes / "closeup_mercury_fog.rt"
    write_scene(scene, args.closeup_size, "mercury", lights, camera=CLOSEUPS["mercury"],
                fog=FOG, albedo=installation["albedo"] if installation else None,
                led_mount=installation["led_mount"] if installation else None,
                occluder=installation["occluder"] if installation else None,
                photometry_file=photometry_file)
    fog_imgs["mercury_closeup"] = do_render("closeup_mercury_fog", scene, args.closeup_size,
                                            CLOSEUPS["mercury"], "mercury", seed_list=fog_seeds,
                                            extra=fog_extra, sobol=False)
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
        emitter_point = EMITTERS[key]
        expected_rgb = d["rgb"]
        angular_scale = 1.0
        if key == "led" and installation:
            emitter_point = led_panel_pose(installation["led_mount"])[0] + np.array([0.0, -0.004, 0.0])
        if key == "led" and photometry_lut is not None:
            panel_c, R, _ = led_panel_pose(installation["led_mount"] if installation else None)
            axis0 = R @ np.array([1.0, 0.0, 0.0])
            axis90 = R @ np.array([0.0, 0.0, 1.0])
            normal = np.cross(axis0, axis90)
            # This pixel check samples the gallery render, so use its camera ray.
            outgoing = np.asarray(CAMERA[0], dtype=float) - panel_c
            angular_scale = pp.sample_scale(photometry_lut, outgoing, axis0, axis90, normal)
            expected_rgb = d["rgb"] * angular_scale
        px, py = el.project(emitter_point, CAMERA, args.size)
        boxmax, box = box_max(gal_imgs[key], px, py, r=2)
        subpixel = key in ("incandescent", "incandescent_dim")
        if subpixel:
            # The coil is < 1 px wide: the brightest pixel holds only the covered fraction
            # of the emitter radiance (area x radiance is conserved).
            cov = float(np.mean(boxmax / expected_rgb))
            rel = 1.0 - cov
            emitted[key] = dict(max_rgb=list(map(float, boxmax)), rel_diff=float(rel),
                                coverage=cov, box=list(map(int, box)))
            checks[f"{key}_emitter_coverage"] = cov
            note = "コイル幅 {:.2f} px、画素の被覆率 {:.3f} (画素は一部だけ覆う)".format(widths[key], cov)
            print("| {} | {} | {} | {:.2e} | {} |".format(
                d["name"], eg.fmt(d["rgb"]), eg.fmt(boxmax), rel, note))
            assert 0.3 < cov < 1.02, (cov, boxmax, d["rgb"])
        else:
            rel = float(np.max(np.abs(boxmax - expected_rgb) / np.maximum(expected_rgb, 1e-9)))
            emitted[key] = dict(max_rgb=list(map(float, boxmax)), expected_rgb=list(map(float, expected_rgb)),
                                angular_scale=float(angular_scale), rel_diff=rel, box=list(map(int, box)))
            checks[f"{key}_emitter_pixel_rel_diff"] = rel
            print("| {} | {} | {} | {:.2e} | {} |".format(
                d["name"], eg.fmt(expected_rgb), eg.fmt(boxmax), rel,
                "画素が発光面で完全に覆われる" if photometry_lut is None or key != "led"
                else f"発光方向倍率 {angular_scale:.4g}, 画素が発光面で完全に覆われる"))
            assert rel < 0.01, (key, rel, boxmax, d["rgb"])
    print()

    print("霧を入れた画像の壁の色度 (散乱光はランプと同じスペクトル):")
    print()
    print("| 画像 | 期待 (x, y) | 描画 (x, y) | 差 |")
    print("|---|---|---|---|")
    for key in ("mercury", "sodium"):
        d = lights[key]
        mean, _, _ = eg.roi_stats(fog_imgs[key], CAMERA, WALL_ROI)
        mx, my = el.xy_of(el.XYZ_FROM_RGB @ mean)
        diff = abs(mx - d["xy"][0]) + abs(my - d["xy"][1])
        checks[f"fog_{key}_wall_xy_diff"] = float(diff)
        print("| gallery_{}_fog | ({:.5f}, {:.5f}) | ({:.5f}, {:.5f}) | {:.2e} |".format(
            key, d["xy"][0], d["xy"][1], mx, my, diff))
        assert diff < 5e-3, (key, diff)
    print()

    if args.cpu is not None and args.cpu.exists():
        print("### 4. CPU (rt_render) との照合: 64x64, {} spp, 同じ seed".format(args.spp))
        print()
        print("| 場面 | 全画面 相対 RMSE | 平均 RGB の最大相対差 |")
        print("|---|---|---|")
        compare_keys = ["incandescent", "neon"]
        if photometry_lut is not None:
            compare_keys.append("led")
        for key in compare_keys:
            scene = scenes / f"gallery_{key}_small.rt"
            write_scene(scene, (64, 64), key, lights,
                        albedo=installation["albedo"] if installation else None,
                        led_mount=installation["led_mount"] if installation else None,
                        occluder=installation["occluder"] if installation else None,
                        photometry_file=photometry_file)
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
    tiles += [(f"fog: {k}", fog_imgs[k], renders[f"gallery_{k}_fog"]["exposure"]) for k in ("mercury", "sodium")]
    tiles.append(("fog: closeup mercury", fog_imgs["mercury_closeup"],
                  renders["closeup_mercury_fog"]["exposure"]))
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
        diffusion=dict(albedo=installation["albedo"] if installation else ALBEDO,
                       canopy=dict(CANOPY), depth=args.depth,
                       emit_area={d["key"]: float(emit_area(d)) for d in DISCHARGE},
                       arc_area={d["key"]: float(np.pi * d["arc"][0] * d["arc"][1]) for d in DISCHARGE},
                       luminance={d["key"]: float(lights[d["key"]]["luminance"]) for d in DISCHARGE},
                       canopy_capture=cap, room_rho_old=rho_old, room_rho_new=rho_new),
        fog=dict(sigma_a=FOG[0], sigma_s=FOG[1], sigma_t=st, g=FOG[2],
                 box=[list(FOG_BOX[0]), list(FOG_BOX[1])],
                 visibility_m=3.912 / st, tau=st * fog_dist, distance_m=fog_dist,
                 seeds=fog_seeds),
        renders=renders, checks=checks, emitter_pixels=emitted,
        installation_variation=(None if installation is None else {
            "seed": args.installation_seed,
            "albedo": installation["albedo"],
            "led_mount": installation["led_mount"],
            "occluder": installation["occluder"],
            "distribution": "correlated Gaussian scenario, clipped to [0.02, 0.98]",
            "sigma": {"wall": 0.04, "ceil": 0.035, "floor": 0.06, "off": 0.04},
            "correlation_with_shared_paint": {"wall": 1.0, "ceil": 0.75,
                                              "floor": 0.45, "off": 0.65},
            "mount_model": {"position_sigma_m": {"x": 0.08, "z": 0.08},
                            "aim_deg_per_m": 12.0,
                            "residual_tilt_sigma_deg": 0.25,
                            "position_clip_m": [-0.20, 0.20],
                            "tilt_clip_deg": [-3.0, 3.0],
                            "aim_target_xz_m": [0.0, 0.0]},
            "occluder_model": {"type": "opaque horizontal service panel",
                               "position_sigma_m": {"x": 0.18, "y": 0.10, "z": 0.10},
                               "width_sigma_m": 0.08, "depth_sigma_m": 0.07,
                               "correlation_with_x_latent": {"width": 0.4, "depth": 0.3},
                               "yaw_sigma_deg": 6.0, "fixed_thickness_m": 0.06,
                               "fixed_diffuse_albedo": 0.18, "empirical": False},
            "empirical": False,
        }),
        product_variation=(None if product is None else {
            key: value for key, value in product.items() if key != "rgb_cd_m2"
        } | {"rgb_cd_m2": list(map(float, product["rgb_cd_m2"]))}),
        photometry=photometry_info)
    (out / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    if args.measurements:
        args.measurements.parent.mkdir(parents=True, exist_ok=True)
        args.measurements.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
