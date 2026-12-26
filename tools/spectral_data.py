"""Inputs for the diffuse spectral transport experiment. Data stay in the output directory."""
from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen

import numpy as np

# Unmodified public data. See docs/spectral-transport.md for original sources and licenses.
REVISION = "6fff79136ce0c289140720107c0fed80fbcdac72"
BASE = f"https://raw.githubusercontent.com/lagmajin/led-research/{REVISION}/experiments/simulation/"
CIE = ("57-cie-multibounce/CIE_xyz_1931_2deg.csv",
       "fa663e3535a7e0763a745993a1f0a192eb0275ac46ad2d1befd7626841e713c1")
SURFACES = ("58-measured-surfaces/tu_berlin_reflectance.csv",
            "a5feceafc80616e300ccf4c6a07ed22598d0804c07a1230b18f0ec2058777696")
BRENDEL = ("https://haraldbrendel.com/files/led_spd_350_700.csv",
           "f3c64613faf32e44ab6801d197b4e03909f2255e661d67c3554d3cfcf1a58b60")
CIE_LED = ("https://files.cie.co.at/Publications-datasets/CIE_illum_LEDs_1nm.csv",
           "2a065526e1502f138d5b96aa8c9b337320e08667aac028ab5ad428bf1179a4b7")
RGB_TO_XYZ = np.array([[.4124564, .3575761, .1804375],
                       [.2126729, .7151522, .0721750],
                       [.0193339, .1191920, .9503041]])
XYZ_TO_RGB = np.linalg.inv(RGB_TO_XYZ)
WHITE = RGB_TO_XYZ.sum(axis=1)
WHITE /= WHITE[1]


def source(directory, data):
    name, digest = data
    path = Path(directory) / Path(name).name
    if path.exists():
        payload = path.read_bytes()
    else:
        url = name if name.startswith("https://") else BASE + name
        with urlopen(url, timeout=30) as response:
            payload = response.read()
    if sha256(payload).hexdigest() != digest:
        raise ValueError(f"unexpected data digest for {path}")
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
    return path


def load_data(directory):
    cie = np.loadtxt(source(directory, CIE), delimiter=",")
    nm = np.arange(380, 781)
    cie = cie[(cie[:, 0] >= nm[0]) & (cie[:, 0] <= nm[-1])]
    if not np.array_equal(cie[:, 0], nm):
        raise ValueError("CIE observer grid must be 380 to 780 nm inclusive in 1 nm steps")
    path = source(directory, SURFACES)
    header = path.read_text(encoding="utf-8-sig").splitlines()[0].split(";")
    header = [label.split("/")[0].strip() for label in header]
    raw = np.loadtxt(path, delimiter=";", encoding="utf-8-sig", skiprows=1,
                     usecols=(0, header.index("S2"), header.index("WC1"), header.index("WC9")))
    if np.any(np.diff(raw[:, 0]) <= 0) or raw[0, 0] > nm[0] or raw[-1, 0] < nm[-1]:
        raise ValueError("measured reflectance data do not cover the visible range")
    measured = {name: np.interp(nm, raw[:, 0], raw[:, i + 1])
                for i, name in enumerate(("S2", "WC1", "WC9"))}
    if any(not np.all((r >= 0) & (r <= 1)) for r in measured.values()):
        raise ValueError("invalid reflectance")
    return nm, cie[:, 1:], measured


def measured_leds(directory):
    # 1-based row IDs in the original CSV, excluding 2 peaks below 400 nm.
    raw = np.loadtxt(source(directory, BRENDEL), delimiter=",")
    nm = np.arange(350, 701, 2)
    if raw.shape != (29, len(nm)) or not np.all(raw >= 0):
        raise ValueError("unexpected LED measurements")
    valid = nm[raw.argmax(axis=1)] >= 400
    return nm[nm >= 400], raw[valid, :][:, nm >= 400].T, np.flatnonzero(valid)+1
