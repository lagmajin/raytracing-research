"""Small vectorized OKLab helpers for display-referred color experiments."""
import numpy as np


def linear_srgb_to_oklab(rgb):
    rgb = np.asarray(rgb, dtype=np.float64)
    r, g, b = np.moveaxis(rgb, -1, 0)
    l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s = 0.0883024612 * r + 0.2817188376 * g + 0.6299787005 * b
    l_, m_, s_ = np.cbrt(l), np.cbrt(m), np.cbrt(s)
    L = 0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_
    a = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
    bb = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_
    return np.stack((L, a, bb), axis=-1)


def oklab_to_linear_srgb(lab):
    lab = np.asarray(lab, dtype=np.float64)
    L, a, bb = np.moveaxis(lab, -1, 0)
    l_ = L + 0.3963377774 * a + 0.2158037573 * bb
    m_ = L - 0.1055613458 * a - 0.0638541728 * bb
    s_ = L - 0.0894841775 * a - 1.2914855480 * bb
    l, m, s = l_ ** 3, m_ ** 3, s_ ** 3
    r = 4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s
    g = -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s
    b = -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s
    return np.stack((r, g, b), axis=-1)


def srgb_encode(linear):
    x = np.clip(np.asarray(linear, dtype=np.float64), 0.0, 1.0)
    encoded = np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.power(x, 1 / 2.4) - 0.055)
    return np.uint8(np.clip(encoded * 255.0 + 0.5, 0, 255))


def srgb_decode(code):
    x = np.asarray(code, dtype=np.float64) / 255.0
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def hue_degrees(lab):
    return np.mod(np.degrees(np.arctan2(lab[..., 2], lab[..., 1])), 360.0)


def color_protection_masks(lab, neutral_chroma=0.025, warm_hue=(25.0, 80.0), warm_chroma=0.06):
    chroma = np.hypot(lab[..., 1], lab[..., 2])
    hue = hue_degrees(lab)
    neutral = chroma < neutral_chroma
    warm = (chroma >= warm_chroma) & (hue >= warm_hue[0]) & (hue <= warm_hue[1])
    return neutral, warm, chroma, hue


def rotate_eligible_hues(lab, shift_deg, chroma_scale, eligible):
    result = np.array(lab, dtype=np.float64, copy=True)
    angle = np.radians(shift_deg)
    a, b = lab[..., 1], lab[..., 2]
    c, s = np.cos(angle), np.sin(angle)
    result[..., 1][eligible] = chroma_scale * (c * a[eligible] - s * b[eligible])
    result[..., 2][eligible] = chroma_scale * (s * a[eligible] + c * b[eligible])
    return result
