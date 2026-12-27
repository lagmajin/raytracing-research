"""Bedroom-specific material masks and linear camera response for the refined preset."""
import cv2
import numpy as np


def field(shape, cells, seed, stream):
    rng = np.random.default_rng([seed, stream])
    h, w = shape
    samples = rng.uniform(-1, 1, cells).astype(np.float32)
    return np.clip(cv2.resize(samples, (w, h), interpolation=cv2.INTER_CUBIC), -1, 1)


def floor_atlas(tile, surface, dust, seed):
    # Mesh060 spans [-.3597,1.3597] x [-1.1396,2.1396]. Reproduce the
    # repeated wood, but give the overlay a unique UV domain over the room.
    h, w = tile.shape[:2]
    wood = np.tile(tile.astype(np.float32), (4, 2, 1))
    shift = h + h//2
    wood = np.roll(wood, (shift, w//2), axis=(0, 1))
    shape = wood.shape[:2]
    if surface:
        grain = .7*field(shape, (440, 22), seed, 10)+.3*field(shape, (42, 6), seed, 11)
        wood *= 1 + .12*surface*(grain-grain.mean())[..., None]
    mask = None
    if dust:
        y, x = np.ogrid[:4*h, :2*w]
        u = (x+.5)/w-.5
        v = (y+.5-shift)/h
        # Perpendicular distance to the nearest floor edge in scene metres.
        distance = np.minimum((.8597-abs(u-.5))*5.061238/1.7194,
                              (1.6396-abs(v-.5))*6.834559/3.2792)
        edge = np.exp(-np.maximum(distance, 0)/.18)
        patches = .55+.3*field(shape, (28, 20), seed, 12)+.15*field(shape, (128, 96), seed, 13)
        mask = (.025+.975*edge)*patches
        wood += (.22*dust*mask[..., None])*(np.array([.52, .47, .4], np.float32)-wood)
    return np.clip(wood, 0, 1), mask, (w//2/(2*w), shift/(4*h))


def defocus_disk(rgb, radius):
    # camera-research, pwm.cpp, defocus_disk_blur (integer aperture samples).
    if not 0 <= radius <= 16:
        raise ValueError("disk radius outside [0,16]")
    n = int(radius)
    if not n:
        return rgb
    y, x = np.ogrid[-n:n+1, -n:n+1]
    disk = (x*x+y*y <= radius*radius+1e-9).astype(np.float32)
    return cv2.filter2D(rgb, -1, disk/disk.sum(), borderType=cv2.BORDER_REPLICATE)


def rolloff(rgb):
    peak = rgb.max(axis=-1, keepdims=True)
    excess = np.maximum(peak-2.5, 0)
    return rgb*np.where(excess > 0, (2.5+3*excess/(3+excess))/np.maximum(peak, 2.5), 1)


def lens_warp(rgb, ca=0., k1=0.):
    """camera-research lateral CA and corner-normalized inverse radial distortion."""
    if not -0.02 <= ca <= 0.02 or not -0.2 <= k1 <= 0.2:
        raise ValueError("lens coefficients out of range")
    if not (ca or k1):
        return rgb
    h, w = rgb.shape[:2]
    cx, cy = (w-1)*.5, (h-1)*.5
    x = np.arange(w, dtype=np.float32)[None, :] - cx
    y = np.arange(h, dtype=np.float32)[:, None] - cy
    radial = 1 + k1*(x*x+y*y)/max(cx*cx+cy*cy, .25)
    out = np.empty_like(rgb)
    for c, scale in enumerate((1+ca, 1., 1-ca)):
        # Compose inverse coordinates before filtering to avoid a second interpolation.
        inv = 1/(radial*scale)
        out[..., c] = cv2.remap(rgb[..., c], cx+x*inv, cy+y*inv, cv2.INTER_LINEAR,
                                borderMode=cv2.BORDER_REPLICATE)
    return out


def pupil_mask(x, y, radius, blades):
    if not blades:
        return x*x+y*y <= radius*radius
    angle = np.arctan2(y, x)
    step = 2*np.pi/blades
    return np.hypot(x, y)*np.cos(angle-step*np.round(angle/step)) <= radius*np.cos(step/2)


def diffraction_kernel(blades, radius=96):
    # Fraunhofer intensity of the stop, with a finite sensor-space support.
    y, x = np.ogrid[-256:256, -256:256]
    pupil = pupil_mask(x, y, 102, blades)
    psf = np.abs(np.fft.fftshift(np.fft.fft2(pupil)))**2
    kernel = psf[256-radius:257+radius, 256-radius:257+radius]
    return (kernel/kernel.sum()).astype(np.float32)


def ghosts(rgb, blades):
    # Unfold two reflections with thin mirror powers, sensor distance = 1.
    h, w = rgb.shape[:2]
    result = np.zeros_like(rgb)
    for gap, power1, power2, tint in ((.35, 9.8, 4.6, (.6, 1., .85)),
                                       (.42, 5.6, 4.5, (1., .65, .48))):
        scale = 1+2*gap-(1+gap)*gap*power2
        spread = 1-(1+gap)*power2-power1*scale-scale
        transform = np.array([[scale, 0, (1-scale)*(w-1)/2],
                              [0, scale, (1-scale)*(h-1)/2]])
        image = cv2.warpAffine(rgb, transform, (w, h), flags=cv2.INTER_LINEAR)
        radius = max(1, round(abs(spread)*w*.12))
        y, x = np.ogrid[-radius:radius+1, -radius:radius+1]
        mask = pupil_mask(x, y, radius, blades).astype(np.float32)
        blurred = cv2.filter2D(image, -1, mask/mask.sum(), borderType=cv2.BORDER_CONSTANT)
        result += blurred*np.asarray(tint)*(.04**2/scale**2)
    return np.maximum(result, 0)


def finish(raw, levels, seed, defocus_px=0, ca=0., k1=0., blades=0, spikes=0., ghost=0.):
    rgb = raw.copy()
    if spikes:
        spread = cv2.filter2D(raw, -1, diffraction_kernel(blades), borderType=cv2.BORDER_REPLICATE)
        rgb += spikes*(spread-raw)
    if ghost:
        rgb += ghost*ghosts(raw, blades)
    rgb = lens_warp(rgb, ca, k1)
    if levels["optics"]:
        h, w = rgb.shape[:2]
        y, x = np.ogrid[:h, :w]
        r2 = ((x-(w-1)/2)**2+(y-(h-1)/2)**2)/(.25*(w*w+h*h))
        # Normalized narrow and wide scattering lobes, applied before display.
        small = cv2.GaussianBlur(rgb, (0, 0), max(.5, w*.0018))
        wide = cv2.GaussianBlur(rgb, (0, 0), max(.5, w*.009))
        strength = levels["optics"]
        rgb += strength*(.012*(small-rgb)+.004*(wide-rgb))
    rgb = defocus_disk(rgb, defocus_px)
    if levels["optics"]:
        rgb *= (1+.11*strength*r2[..., None])**-2
    if levels["sensor"]:
        rng = np.random.default_rng([seed, 4])
        # Correlated grain keeps neutral walls from acquiring RGB speckles.
        shared = rng.standard_normal((*rgb.shape[:2], 1))
        grain = np.sqrt(.94)*shared+np.sqrt(.06)*rng.standard_normal(rgb.shape)
        rgb += levels["sensor"]*grain*np.sqrt(np.maximum(rgb, 0)/32768+.00025**2)
        np.maximum(rgb, 0, out=rgb)
    return rgb
