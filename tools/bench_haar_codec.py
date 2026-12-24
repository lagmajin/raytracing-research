"""Compare sparse Haar coefficient allocation at equal packet sizes."""
import json
from pathlib import Path
import struct
import time
import numpy as np
from bench_haar_denoise import transform, inverse
from bench_oidn import SIZE, SEEDS, prepare, references, quality
from reference import read_pfm

LEVELS = 5
HEADER = struct.Struct("<4sIII")


def coefficients(image):
    low, bands = transform(image, LEVELS)
    groups = [low.reshape(-1, 3)]
    groups += [b.reshape(-1, 3) for level in bands for b in level]
    return np.concatenate(groups), [len(low.reshape(-1, 3))] + [
        sum(b.shape[0]*b.shape[1] for b in level) for level in bands]


def allocate(capacities, budget):
    out = [0]*len(capacities)
    while budget:
        active = [i for i, c in enumerate(capacities) if out[i] < c]
        if not active:
            break
        step = max(1, budget//len(active))
        for i in active:
            take = min(step, capacities[i]-out[i], budget)
            out[i] += take
            budget -= take
    return out


def top(v, k):
    if k == 0:
        return np.empty(0, dtype=int)
    if k == len(v):
        return np.arange(k)
    return np.argpartition(np.sum(v*v, axis=1), -k)[-k:]


def encode(image, fraction, mode):
    coefs, sizes = coefficients(image)
    k = max(sizes[0], int(len(coefs)*fraction))
    ids = [np.arange(sizes[0])]
    if mode == "global":
        ids.append(sizes[0]+top(coefs[sizes[0]:], k-sizes[0]))
    else:
        offset = sizes[0]
        for size, count in zip(sizes[1:], allocate(sizes[1:], k-sizes[0])):
            ids.append(offset+top(coefs[offset:offset+size], count))
            offset += size
    idx = np.sort(np.concatenate(ids)).astype("<u4")
    assert len(idx) == k and len(np.unique(idx)) == k
    return (HEADER.pack(b"HR01", SIZE, LEVELS, k)+idx.tobytes()
            +coefs[idx].astype("<f4").tobytes())


def decode(packet):
    magic, size, levels, count = HEADER.unpack_from(packet)
    assert (magic, size, levels) == (b"HR01", SIZE, LEVELS)
    idx = np.frombuffer(packet, "<u4", count, HEADER.size)
    values = np.frombuffer(packet, "<f4", count*3, HEADER.size+4*count).reshape(-1, 3)
    flat = np.zeros((SIZE*SIZE, 3), dtype=float)
    flat[idx] = values
    n = SIZE >> LEVELS
    low = flat[:n*n].reshape(n, n, 3)
    offset = n*n
    bands = []
    for lev in range(LEVELS):
        n = SIZE >> (lev+1)
        group = []
        for _ in range(3):
            group.append(flat[offset:offset+n*n].reshape(n, n, 3))
            offset += n*n
        bands.append(group)
    assert offset == SIZE*SIZE
    return inverse(low, bands)


def run(name):
    _, folder = prepare(name)
    a, b = references(folder/"scene.rt", folder)
    ref = (a+b)*.5
    grad = np.zeros(ref.shape[:2])
    grad[1:] += np.sum((ref[1:]-ref[:-1])**2, axis=2)
    grad[:, 1:] += np.sum((ref[:, 1:]-ref[:, :-1])**2, axis=2)
    edge = grad >= np.quantile(grad, .9)
    rows = []
    for spp in (16, 64):
        for seed in SEEDS:
            image = read_pfm(folder/f"{spp}-{seed}.pfm")
            for frac in (.1, .25, .5):
                errors = {}
                for mode in ("global", "level"):
                    start = time.perf_counter()
                    packet = encode(image, frac, mode)
                    middle = time.perf_counter()
                    result = decode(packet)
                    end = time.perf_counter()
                    distortion = float(np.mean((result-image)**2))
                    errors[mode] = distortion
                    rows.append(dict(scene=name, spp=spp, seed=seed, fraction=frac, mode=mode,
                        bytes=len(packet), dense_bytes=SIZE*SIZE*12, distortion=distortion,
                        encode_ms=(middle-start)*1000, decode_ms=(end-middle)*1000,
                        quality=quality(result, a, b, edge)))
                # Float32 storage introduces a small rounding error.
                assert errors["global"] <= errors["level"]+1e-10
    out = Path("out/haar-codec")
    out.mkdir(exist_ok=True)
    (out/f"{name}.json").write_text(json.dumps(rows, indent=1)+"\n", encoding="utf-8")
    print(name, "complete", flush=True)


if __name__ == "__main__":
    for name in ("cornell", "many_lights", "rough"):
        run(name)
