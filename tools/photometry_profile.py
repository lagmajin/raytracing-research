#!/usr/bin/env python3
"""Convert Type-C IES or EULUMDAT LDT data to a normalized down-light LUT.

The renderer stores a dimensionless multiplier against a Lambertian area emitter.
Source flux, spectrum, and product variation remain controlled by the scene.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import struct

import numpy as np


MAGIC = b"RTPHOT1\0"
HORIZONTAL_COUNT = 360
VERTICAL_COUNT = 91


@dataclass
class AngularData:
    format: str
    vertical_deg: np.ndarray
    horizontal_deg: np.ndarray
    candela: np.ndarray  # [horizontal, vertical], full 0..360 C planes


def _numeric_tokens(text: str) -> list[float]:
    values = re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[Ee][-+]?\d+)?", text)
    return [float(v) for v in values]


def _interp_rows(vertical: np.ndarray, horizontal: np.ndarray, values: np.ndarray,
                 gamma: np.ndarray, c: np.ndarray) -> np.ndarray:
    """Bilinear sample a full periodic C grid at requested integer degrees."""
    if np.any(np.diff(vertical) <= 0) or np.any(np.diff(horizontal) <= 0):
        raise ValueError("photometric angle arrays must be strictly ascending")
    if vertical[0] < 0 or vertical[-1] < 90:
        raise ValueError("Type-C profile must cover gamma 0 through at least 90 degrees")
    v_sample = np.stack([np.interp(gamma, vertical, row, left=0.0, right=0.0)
                         for row in values], axis=0)
    h0 = horizontal
    h1 = np.r_[horizontal[1:], horizontal[0] + 360.0]
    c_wrap = np.mod(c, 360.0)
    hi = np.searchsorted(h0, c_wrap, side="right") - 1
    hi = np.where(hi < 0, len(h0) - 1, hi)
    hj = (hi + 1) % len(h0)
    left = h0[hi]
    right = np.where(hj == 0, h1[-1], h0[hj])
    query = np.where(c_wrap < left, c_wrap + 360.0, c_wrap)
    t = np.divide(query - left, right - left, out=np.zeros_like(query), where=right > left)
    # A full grid may include both 0 and 360; the last endpoint duplicates the first.
    if len(h0) > 1 and np.isclose(h0[-1] - h0[0], 360.0):
        keep = np.arange(len(h0) - 1)
        return _interp_rows(vertical, h0[keep], values[keep], gamma, c)
    return v_sample[hi] * (1.0 - t[:, None]) + v_sample[hj] * t[:, None]


def _sample_source(vertical: np.ndarray, horizontal: np.ndarray, values: np.ndarray,
                   gamma: np.ndarray, c: np.ndarray) -> np.ndarray:
    """Interpolate nonuniform source angles into a requested full C/gamma grid."""
    if len(horizontal) == 1:
        by_gamma = np.interp(gamma, vertical, values[0])
        return np.broadcast_to(by_gamma, (len(c), len(gamma))).copy()
    if np.isclose(horizontal[0], 0) and np.isclose(horizontal[-1], 360):
        horizontal = horizontal[:-1]
        values = values[:-1]
    hmax = float(horizontal[-1])
    if np.isclose(horizontal[0], 0) and np.isclose(hmax, 90):
        folded = np.mod(c, 180.0)
        folded = np.where(folded > 90.0, 180.0 - folded, folded)
        values_g = np.stack([np.interp(gamma, vertical, row, left=0.0, right=0.0)
                             for row in values], axis=0)
        ids = np.searchsorted(horizontal, folded, side="right") - 1
        ids = np.clip(ids, 0, len(horizontal) - 2)
        t = (folded - horizontal[ids]) / (horizontal[ids + 1] - horizontal[ids])
        return values_g[ids] * (1.0 - t[:, None]) + values_g[ids + 1] * t[:, None]
    if np.isclose(horizontal[0], 0) and np.isclose(hmax, 180):
        folded = np.where(c <= 180.0, c, 360.0 - c)
        values_g = np.stack([np.interp(gamma, vertical, row, left=0.0, right=0.0)
                             for row in values], axis=0)
        ids = np.searchsorted(horizontal, folded, side="right") - 1
        ids = np.clip(ids, 0, len(horizontal) - 2)
        t = (folded - horizontal[ids]) / (horizontal[ids + 1] - horizontal[ids])
        return values_g[ids] * (1.0 - t[:, None]) + values_g[ids + 1] * t[:, None]
    return _interp_rows(vertical, horizontal, values, gamma, c)


def parse_ies(path: Path) -> AngularData:
    lines = path.read_text(encoding="ascii", errors="replace").splitlines()
    tilt_line = next((i for i, line in enumerate(lines) if line.strip().upper().startswith("TILT=")), None)
    if tilt_line is None:
        raise ValueError("IES is missing its TILT= line")
    tilt = lines[tilt_line].split("=", 1)[1].strip().upper()
    if tilt not in ("NONE", "INCLUDE"):
        raise ValueError("external IES TILT files are not supported")
    tokens = _numeric_tokens("\n".join(lines[tilt_line + 1:]))
    if tilt == "INCLUDE":
        if len(tokens) < 2:
            raise ValueError("IES TILT=INCLUDE table is incomplete")
        tilt_count = int(tokens[1])
        start = 2 + 2 * tilt_count
        if tilt_count < 1 or len(tokens) < start + 15:
            raise ValueError("IES TILT=INCLUDE table is malformed")
        tilt_multipliers = np.asarray(tokens[2 + tilt_count:start], dtype=float)
        if not np.allclose(tilt_multipliers, tilt_multipliers[0], rtol=1e-5, atol=1e-7):
            raise ValueError("nonconstant IES lamp tilt multipliers are not supported")
        tokens = tokens[start:]
    if len(tokens) < 13:
        raise ValueError("IES numeric header is incomplete")
    nv, nh, photometric_type = int(tokens[3]), int(tokens[4]), int(tokens[5])
    if photometric_type != 1:
        raise ValueError("only IES Type-C photometry is supported")
    if nv < 2 or nh < 1:
        raise ValueError("IES angle counts are invalid")
    needed = 13 + nv + nh + nv * nh
    if len(tokens) < needed:
        raise ValueError(f"IES data is truncated: need {needed}, found {len(tokens)} values")
    vertical = np.asarray(tokens[13:13 + nv], dtype=float)
    horizontal = np.asarray(tokens[13 + nv:13 + nv + nh], dtype=float)
    raw = np.asarray(tokens[13 + nv + nh:needed], dtype=float).reshape(nh, nv)
    # LM-63 fields 3 and 11 are candela and ballast multipliers. In 1986,
    # 1991, and 1995 editions field 12 is the legacy ballast-lamp factor;
    # later editions use that slot for reserved/generation metadata.
    edition = " ".join(lines[:tilt_line]).upper()
    legacy_factor = (tokens[11] if any(tag in edition for tag in
                                       ("LM-63-1986", "LM-63-1991", "LM-63-1995", "IESNA91"))
                     else 1.0)
    # Input watts (field 13) is metadata and must not scale luminous intensity.
    scale = tokens[2] * tokens[10] * legacy_factor
    if not np.isfinite(scale) or scale < 0:
        raise ValueError("IES candela and ballast multipliers must be finite and nonnegative")
    candela = raw * scale
    if np.any(~np.isfinite(candela)) or np.any(candela < 0):
        raise ValueError("IES candela values must be finite and nonnegative")
    hmax = float(horizontal[-1])
    full_asymmetric = hmax > 180.0 and hmax <= 360.0
    supported_end = (np.isclose(hmax, 90.0) or np.isclose(hmax, 180.0)
                     or full_asymmetric or nh == 1)
    if not np.isclose(horizontal[0], 0.0) or not supported_end:
        raise ValueError("IES Type-C horizontal angles must end at 0..90, 180, or 180..360 degrees")
    c = np.arange(HORIZONTAL_COUNT, dtype=float)
    gamma = np.arange(181, dtype=float)
    expanded = _sample_source(vertical, horizontal, candela, gamma, c)
    return AngularData("IES Type C", gamma, c, expanded)


def parse_ldt(path: Path) -> AngularData:
    lines = path.read_text(encoding="ascii", errors="replace").splitlines()
    if len(lines) < 29:
        raise ValueError("LDT header, angle arrays, and intensity data are incomplete")
    typ, symmetry = int(lines[1].strip()), int(lines[2].strip())
    mc, ng = int(lines[3].strip()), int(lines[5].strip())
    if typ not in (0, 1, 2, 3):
        raise ValueError(f"unsupported LDT luminaire type {typ}")
    if symmetry not in (0, 1, 2, 3, 4):
        raise ValueError(f"unsupported LDT symmetry {symmetry}")
    if (symmetry == 2 and mc % 2) or (symmetry in (3, 4) and mc % 4):
        raise ValueError("LDT symmetry requires Mc divisible by 2 or 4")
    lamp_header = _numeric_tokens(lines[25]) if len(lines) > 25 else []
    if len(lamp_header) == 1 and lamp_header[0].is_integer():
        lamp_sets = int(lamp_header[0])
        if lamp_sets < 0:
            raise ValueError("LDT lamp-set count must be nonnegative")
        # Items 26a–26f contain six lines per standard lamp set. Item 27 is
        # followed by the C and gamma angle arrays (items 28 and 29).
        c_line = 27 + 6 * lamp_sets
    else:
        # Older/compact files may omit optional item 26 entirely.
        c_line = 26
    if len(lines) <= c_line + 2:
        raise ValueError("LDT angle and intensity data are incomplete")
    c_angles = np.asarray(_numeric_tokens(lines[c_line]), dtype=float)
    gamma = np.asarray(_numeric_tokens(lines[c_line + 1]), dtype=float)
    if len(c_angles) != mc or len(gamma) != ng:
        raise ValueError("LDT angle count does not match Mc/Ng")
    if np.any(np.diff(gamma) <= 0) or gamma[0] < 0 or gamma[-1] < 90:
        raise ValueError("LDT gamma angles must ascend and cover 0 through at least 90 degrees")
    measured_planes = {0: mc, 1: 1, 2: mc // 2 + 1, 3: mc // 2 + 1,
                       4: mc // 4 + 1}[symmetry]
    vals = _numeric_tokens("\n".join(lines[c_line + 2:]))
    if len(vals) < measured_planes * ng:
        raise ValueError("LDT intensity grid is truncated")
    grid = np.asarray(vals[:measured_planes * ng], dtype=float).reshape(measured_planes, ng)
    if np.any(~np.isfinite(grid)) or np.any(grid < 0):
        raise ValueError("LDT intensity values must be finite and nonnegative")
    if symmetry == 0:
        measured_c, measured = c_angles, grid
    elif symmetry == 1:
        measured_c, measured = np.array([0.0]), grid[:1]
    elif symmetry == 2:
        measured_c, measured = c_angles[:measured_planes], grid
    elif symmetry == 4:
        measured_c, measured = c_angles[:measured_planes], grid
    else:
        order = list(range(3 * mc // 4, mc)) + list(range(0, mc // 4 + 1))
        measured_c = c_angles[order]
        measured = grid
    order = np.argsort(measured_c)
    measured_c, measured = measured_c[order], measured[order]
    c = np.arange(HORIZONTAL_COUNT, dtype=float)
    if symmetry == 1:
        full = np.broadcast_to(measured[0], (len(c), ng)).copy()
    else:
        if symmetry == 2:
            folded = np.where(c <= 180.0, c, 360.0 - c)
        elif symmetry == 3:
            folded = np.where((c > 90.0) & (c < 270.0), np.mod(180.0 - c, 360.0), c)
        elif symmetry == 4:
            folded = np.mod(c, 180.0)
            folded = np.where(folded > 90.0, 180.0 - folded, folded)
        else:
            folded = c
        values_g = np.stack([np.interp(gamma, gamma, row) for row in measured], axis=0)
        if symmetry == 3:
            # measured C-planes wrap through C360; sort above to make them periodic.
            if measured_c[-1] - measured_c[0] < 180.0:
                measured_c = np.r_[measured_c[-1] - 360.0, measured_c, measured_c[0] + 360.0]
                values_g = np.concatenate([values_g[-1:], values_g, values_g[:1]], axis=0)
            elif measured_c[-1] < 360.0:
                measured_c = np.r_[measured_c, 360.0]
                values_g = np.concatenate([values_g, values_g[:1]], axis=0)
        elif symmetry == 0 and np.isclose(measured_c[0], 0.0) and measured_c[-1] < 360.0:
            # An asymmetric full-turn table usually ends before C360; close its
            # periodic seam with the C0 measurements instead of extrapolating.
            measured_c = np.r_[measured_c, 360.0]
            values_g = np.concatenate([values_g, values_g[:1]], axis=0)
        ids = np.searchsorted(measured_c, folded, side="right") - 1
        ids = np.clip(ids, 0, len(measured_c) - 2)
        t = (folded - measured_c[ids]) / (measured_c[ids + 1] - measured_c[ids])
        full = values_g[ids] * (1.0 - t[:, None]) + values_g[ids + 1] * t[:, None]
    return AngularData("EULUMDAT LDT", gamma, c, full)


def normalized_down_lut(data: AngularData) -> tuple[np.ndarray, dict]:
    c = np.arange(HORIZONTAL_COUNT, dtype=float)
    gamma = np.arange(181, dtype=float)
    intensity = _sample_source(data.vertical_deg, data.horizontal_deg, data.candela,
                               gamma, c)
    dtheta = np.pi / 180.0
    angle_weight = np.sin(np.radians(gamma))
    angle_weight[0] *= 0.5
    angle_weight[-1] *= 0.5
    omega_weight = angle_weight[None, :] * dtheta * dtheta
    total_flux = float(np.sum(intensity * omega_weight))
    down_weight = omega_weight[:, :91].copy()
    down_weight[:, -1] *= 0.5
    down_flux = float(np.sum(intensity[:, :91] * down_weight))
    if not (np.isfinite(total_flux) and np.isfinite(down_flux) and down_flux > 0):
        raise ValueError("photometric distribution has no positive downward flux")
    down_fraction = down_flux / total_flux
    cos_gamma = np.cos(np.radians(np.arange(VERTICAL_COUNT, dtype=float)))
    factor = np.zeros((HORIZONTAL_COUNT, VERTICAL_COUNT), dtype=float)
    valid = cos_gamma > 1e-4
    factor[:, valid] = (np.pi * intensity[:, :VERTICAL_COUNT][:, valid]
                        / (down_flux * cos_gamma[valid][None, :]))
    if np.any(~np.isfinite(factor)) or np.any(factor < 0):
        raise ValueError("normalized photometric LUT is invalid")
    info = {"format": data.format, "total_flux_shape_integral": total_flux,
            "downward_flux_shape_integral": down_flux,
            "downward_fraction": down_fraction,
            "grid": [HORIZONTAL_COUNT, VERTICAL_COUNT],
            "max_multiplier": float(factor.max())}
    return factor.astype("<f4"), info


def write_profile(source: Path, destination: Path) -> dict:
    suffix = source.suffix.lower()
    if suffix == ".ies":
        data = parse_ies(source)
    elif suffix == ".ldt":
        data = parse_ldt(source)
    else:
        raise ValueError("photometry input must use .ies or .ldt")
    factor, info = normalized_down_lut(data)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("wb") as f:
        f.write(struct.pack("<8sII", MAGIC, HORIZONTAL_COUNT, VERTICAL_COUNT))
        f.write(factor.tobytes(order="C"))
    info["source"] = str(source)
    info["output"] = str(destination)
    info["profile_bytes"] = destination.stat().st_size
    return info


def read_profile(path: Path) -> tuple[np.ndarray, dict]:
    raw = path.read_bytes()
    if len(raw) < 16:
        raise ValueError("renderer photometry file is truncated")
    magic, nh, nv = struct.unpack_from("<8sII", raw)
    if magic != MAGIC or nh != HORIZONTAL_COUNT or nv != VERTICAL_COUNT:
        raise ValueError("renderer photometry file has an unsupported header")
    expected = 16 + nh * nv * 4
    if len(raw) != expected:
        raise ValueError("renderer photometry file size does not match its grid")
    return np.frombuffer(raw, dtype="<f4", offset=16).reshape(nh, nv).copy(), {
        "format": "normalized renderer LUT", "grid": [nh, nv], "profile_bytes": len(raw)}


def sample_scale(table: np.ndarray, outgoing: np.ndarray, axis0: np.ndarray,
                 axis90: np.ndarray, normal: np.ndarray) -> float:
    """Mirror the renderer's bilinear lookup for an emitter-to-view direction."""
    outgoing = np.asarray(outgoing, dtype=float)
    outgoing /= np.linalg.norm(outgoing)
    normal = np.asarray(normal, dtype=float)
    normal /= np.linalg.norm(normal)
    cosine = float(np.dot(normal, outgoing))
    if cosine <= 0:
        return 0.0
    axis0 = np.asarray(axis0, dtype=float)
    axis0 -= normal * np.dot(axis0, normal)
    axis0 /= np.linalg.norm(axis0)
    axis90 = np.asarray(axis90, dtype=float)
    axis90 -= normal * np.dot(axis90, normal)
    axis90 -= axis0 * np.dot(axis90, axis0)
    axis90 /= np.linalg.norm(axis90)
    gamma = np.degrees(np.arccos(np.clip(cosine, 0.0, 1.0)))
    c = np.degrees(np.arctan2(np.dot(outgoing, axis90), np.dot(outgoing, axis0))) % 360.0
    c0, c1 = int(np.floor(c)) % 360, (int(np.floor(c)) + 1) % 360
    g0 = min(int(np.floor(gamma)), 89)
    tc, tg = c - np.floor(c), gamma - g0
    a = table[c0, g0] * (1 - tg) + table[c0, g0 + 1] * tg
    b = table[c1, g0] * (1 - tg) + table[c1, g0 + 1] * tg
    return float(a * (1 - tc) + b * tc)


if __name__ == "__main__":
    import argparse
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    print(json.dumps(write_profile(args.source, args.destination), indent=2, ensure_ascii=False))
