"""Guided à-trous reconstruction for linear Vulkan previews. Does not modify Light Mix layers."""
import numpy as np

from pfm import read_pfm


def denoise(source, guides, grid, passes, output):
    image = read_pfm(source, dtype=np.float32)
    h, w = image.shape[:2]
    size = h * w * grid * grid
    raw = np.fromfile(guides, dtype="<f4")
    if raw.size != size * 6:
        raise ValueError("denoise guide size does not match the rendered image")

    def blocks(data):
        return data.reshape(h, grid, w, grid, -1)

    depth = blocks(raw[:size]).mean(axis=(1, 3))[:, :, 0]
    ids = blocks(raw[size:2*size].view("<u4"))[..., 0]
    material = ids[:, 0, :, 0]
    valid = (material != 0xffffffff) & (depth > 0)
    valid &= (ids == material[:, None, :, None]).all(axis=(1, 3))
    normal = blocks(raw[2*size:]).mean(axis=(1, 3))[:, :, :3]
    normal /= np.maximum(np.linalg.norm(normal, axis=-1, keepdims=True), 1.e-8)

    # Skip mixed-coverage and missing samples; never wrap at the screen boundary.
    for level in range(passes):
        step = 1 << level
        weights = np.ones((h, w), dtype=np.float32)
        total = image.copy()
        for dy in (-step, 0, step):
            for dx in (-step, 0, step):
                if (dx == 0 and dy == 0) or abs(dx) >= w or abs(dy) >= h:
                    continue
                a = (slice(max(0, -dy), min(h, h-dy)), slice(max(0, -dx), min(w, w-dx)))
                b = (slice(max(0, dy), min(h, h+dy)), slice(max(0, dx), min(w, w+dx)))
                # Binomial spatial kernel, truncated by material and normal discontinuities.
                same = valid[a] & valid[b] & (material[a] == material[b])
                cosine = np.clip(np.sum(normal[a]*normal[b], axis=-1), 0, 1)
                z = abs(depth[a]-depth[b]) / np.maximum(1.e-6, .025 * step * depth[a])
                gap = np.mean(abs(image[a]-image[b]), axis=-1)
                scale = .03 + .4 * np.mean(image[a]+image[b], axis=-1)
                weight = same * cosine**32 * np.exp(-z - gap / np.maximum(.01, scale))
                weight *= .25 if dx and dy else .5
                total[a] += image[b] * weight[..., None]
                weights[a] += weight
        image = total / weights[..., None]
    if not np.isfinite(image).all():
        raise ValueError("non-finite denoised image")
    with output.open("xb") as stream:
        stream.write(f"PF\n{w} {h}\n-1.0\n".encode())
        stream.write(image[::-1].astype("<f4").tobytes())
