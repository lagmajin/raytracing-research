"""Paired film shifts and screened Poisson reconstruction of Studio samples."""
import argparse
import json
import os
from pathlib import Path
import statistics
import sys
import time

import numpy as np
from scipy.fft import dctn, idctn

from studio_service import Studio
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from pfm import read_pfm


def reconstruct(center, right, down, screen):
    """Minimize screen*||u-primal||² + ||Du-g||² with free boundaries."""
    if screen <= 0:
        raise ValueError("positive screening weight required")
    h, w = center.shape[:2]
    dx = right[:, :-1] - center[:, :-1]
    dy = down[:-1] - center[:-1]
    rhs = center.copy()
    rhs[:, 1:] += right[:, :-1]
    rhs[1:] += down[:-1]
    rhs *= screen / (1 + (np.arange(h)[:, None] > 0).astype(np.float32)
                     + (np.arange(w)[None, :] > 0))[:, :, None]
    rhs[:, :-1] -= dx
    rhs[:, 1:] += dx
    rhs[:-1] -= dy
    rhs[1:] += dy
    def eigen(n):
        return 4 * np.sin(np.arange(n, dtype=np.float32) * (np.pi / (2*n)))**2
    fft = dict(axes=(0, 1), norm="ortho", workers=4)
    freq = dctn(rhs, **fft)
    freq /= (screen + eigen(h)[:, None] + eigen(w)[None, :])[:, :, None]
    return idctn(freq, **fft)


def jacobi(center, right, down, screen, count, repeat):
    """Optional CUDA cross-check. Time device work separately from host transfers."""
    import cupy as cp

    kernel = cp.RawKernel(r"""
    extern "C" __global__ void update(const float *a, const float *b, const float *c,
            const float *prev, float *rhs, float *dst, int w, int h, float screen, int first) {
        int i = blockIdx.x * blockDim.x + threadIdx.x;
        if (i >= w*h*3) return;
        int x = (i/3)%w, y = i/(3*w), row = w*3;
        float sum=0, degree=0;
        if(x) { sum+=prev[i-3]; degree++; }
        if(y) { sum+=prev[i-row]; degree++; }
        if(x+1<w) { sum+=prev[i+3]; degree++; }
        if(y+1<h) { sum+=prev[i+row]; degree++; }
        if(first) {
            float p=a[i], r=0;
            if(x) { p+=b[i-3]; r+=b[i-3]-a[i-3]; }
            if(y) { p+=c[i-row]; r+=c[i-row]-a[i-row]; }
            if(x+1<w) r-=b[i]-a[i];
            if(y+1<h) r-=c[i]-a[i];
            rhs[i]=r+screen*p/(1+(x>0)+(y>0));
        }
        dst[i]=(sum+rhs[i])/(degree+screen);
    }
    """, "update")
    h,w = center.shape[:2]
    a,b,c = (cp.asarray(x) for x in (center, right, down))
    rhs, u, v = (cp.empty_like(a) for _ in range(3))
    start, end = cp.cuda.Event(), cp.cuda.Event()
    times = []
    for _ in range(repeat+1):
        prev = a
        start.record()
        for k in range(count):
            dst = u if k%2 else v
            kernel(((a.size+255)//256,), (256,),
                   (a,b,c,prev,rhs,dst,np.int32(w),np.int32(h),np.float32(screen),np.int32(k==0)))
            prev = dst
        end.record()
        end.synchronize()
        times.append(cp.cuda.get_elapsed_time(start, end))
    return cp.asnumpy(prev), statistics.median(times[1:])


def check():
    for h, w in ((1, 1), (1, 9), (13, 1), (13, 17)):
        a = np.random.default_rng(3).random((h, w, 3), dtype=np.float32)
        x = np.roll(a, -1, axis=1)
        y = np.roll(a, -1, axis=0)
        x[:, -1] = y[-1] = np.nan
        for screen in (.1, 1., 4.):
            np.testing.assert_allclose(reconstruct(a, x, y, screen), a, atol=3e-6)


def measure(api, args):
    for key in list(os.environ):
        if key.startswith("RT_STUDIO_"):
            del os.environ[key]
    os.environ.update(RT_STUDIO_NORMAL="1", RT_STUDIO_GLASS="1")
    images, times, wall = {}, {}, {}
    n = args.shift_spp
    for label, spp, shift in (("ref",48,"center"), ("base",12,"center"), ("center",n,"center"),
                              ("x",n,"x"), ("y",n,"y")):
        os.environ["RT_STUDIO_SHIFT"] = shift
        with Studio(api, args.scene, args.output, spp) as s:
            report = s.render()
            images[label] = read_pfm(args.output, dtype=np.float32)
            wall[label] = report["total_ms"]
            if label != "ref":
                times[label] = statistics.median(s.trace()["gpu_ms"] for _ in range(args.repeat))
    ref = images["ref"]
    edges = np.max(np.abs(np.diff(ref, axis=1)), axis=2)
    mask = edges > np.quantile(edges, .95)
    def metrics(image):
        diff = image.astype(np.float64)-ref
        return dict(rmse=np.sqrt(np.mean(diff**2)),
                    edge_rmse=np.sqrt(np.mean(diff[:, :-1][mask]**2)),
                    negative_fraction=float(np.mean(image < 0)))
    primal = images["center"].copy()
    primal[:, 1:] += images["x"][:, :-1]
    primal[1:] += images["y"][:-1]
    primal[1:, 1:] /= 3
    primal[0, 1:] /= 2
    primal[1:, 0] /= 2
    print(json.dumps(dict(api=api, shift_spp=n, primal=metrics(primal),
                          gpu=times, save_ms=wall, base=metrics(images["base"]),
                          center=metrics(images["center"]))), flush=True)
    if any(np.array_equal(images[k], images["center"]) for k in ("x","y")):
        raise RuntimeError("film shift inactive")
    for screen in (.1, 1., 4.):
        samples = []
        for _ in range(args.repeat):
            start = time.perf_counter()
            img = reconstruct(images["center"], images["x"], images["y"], screen)
            samples.append(1000*(time.perf_counter()-start))
        row = dict(api=api, screen=screen, cpu_ms=statistics.median(samples),
                   clamped=metrics(np.maximum(img, 0)), **metrics(img))
        if args.cuda:
            n = {0.1:96, 1.:24, 4.:10}[screen]
            approx, ms = jacobi(images["center"], images["x"], images["y"], screen, n, args.repeat)
            row.update(cuda_ms=ms, iterations=n, cuda_rmse=metrics(approx)["rmse"],
                       solver_rmse=np.sqrt(np.mean((img.astype(np.float64)-approx)**2)))
        print(json.dumps(row), flush=True)


if __name__ == "__main__":
    check()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--shift-spp", type=int, default=4, choices=(2, 3, 4))
    parser.add_argument("--cuda", action="store_true")
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--api", choices=("dxr","vulkan"))
    args = parser.parse_args()
    for api in ([args.api] if args.api else ["dxr","vulkan"]):
        measure(api, args)
