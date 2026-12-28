"""Train a small per-pixel kernel mixer, or infer on a linear RGB PFM."""
import argparse
from pathlib import Path
import sys

import cupy as cp
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from pfm import read_pfm

# The feature export and inference kernels use the same neighbourhood and
# basis filters. Only training materializes the per-pixel intermediates.
SOURCE = r"""
extern "C" __global__ void mix(const float* x, float* out, const float* p, int w, int h) {
    int i=blockIdx.x*blockDim.x+threadIdx.x;
    if(i>=w*h) return;
    int u=i%w,v=i/w;
    float rgb[3][3]={}, y[3]={}, sq[3]={}, gx=0,gy=0;
    for(int b=-2;b<=2;b++) for(int a=-2;a<=2;a++) {
        int j=min(h-1,max(0,v+b))*w+min(w-1,max(0,u+a));
        int k=max(abs(a),abs(b));
        float l=0;
        #pragma unroll
        for(int c=0;c<3;c++) {
            float f=log1pf(10.f*fmaxf(0.f,x[j*3+c]));
            rgb[k][c]+=f;
            l+=f*(c==0?.2126f:c==1?.7152f:.0722f);
        }
        y[k]+=l; sq[k]+=l*l;
        gx+=a*l; gy+=b*l;
    }
    float m=(y[0]+y[1])/9.f, n=(y[0]+y[1]+y[2])/25.f;
    float f[8]={y[0],m,n,fabsf(y[0]-m),fabsf(m-n),
        sqrtf(fmaxf(0.f,(sq[0]+sq[1])/9.f-m*m)),
        sqrtf(fmaxf(0.f,(sq[0]+sq[1]+sq[2])/25.f-n*n)),
        sqrtf(gx*gx+gy*gy)/50.f};
    for(int c=0;c<3;c++) {
        rgb[1][c]+=rgb[0][c];
        rgb[2][c]=(rgb[2][c]+rgb[1][c])/25.f;
        rgb[1][c]/=9.f;
    }
#ifdef EXPORT
    for(int k=0;k<8;k++) out[17*i+k]=f[k];
    for(int k=0;k<9;k++) out[17*i+8+k]=rgb[k/3][k%3];
#else
    float z[3]={p[144],p[145],p[146]};
    #pragma unroll
    for(int j=0;j<12;j++) {
        float t=p[96+j];
        #pragma unroll
        for(int k=0;k<8;k++) t+=p[12*k+j]*f[k];
        for(int c=0;c<3;c++) z[c]+=fmaxf(0.f,t)*p[108+3*j+c];
    }
    float peak=fmaxf(z[0],fmaxf(z[1],z[2])), total=0;
    for(int k=0;k<3;k++) {z[k]=expf(z[k]-peak); total+=z[k];}
    for(int c=0;c<3;c++) {
        float a=0;
        for(int k=0;k<3;k++) a+=z[k]*rgb[k][c];
        out[i*3+c]=expm1f(a/total)*.1f;
    }
#endif
}
"""


def kernel(export=False):
    return cp.RawKernel(("#define EXPORT\n" if export else "") + SOURCE, "mix")


def launch(fn, x, out, p):
    h, w, _ = x.shape
    fn(((w*h+255)//256,), (256,), (x, out, p, np.int32(w), np.int32(h)))


def train(x, target, steps, edge_weight):
    if x.shape != target.shape:
        raise ValueError("training pair must have the same dimensions")
    rng = cp.random.RandomState(42)
    data = cp.empty((x.size//3, 17), cp.float32)
    launch(kernel(True), x, data, x)
    ref = cp.log1p(10*cp.maximum(0, target.reshape(-1, 3)))
    # Prioritize local reference structure during training only.
    from cupyx.scipy.ndimage import uniform_filter
    diff = ref-uniform_filter(ref.reshape(x.shape), (3, 3, 1), mode="nearest").reshape(-1, 3)
    priority = 1 + edge_weight*cp.minimum(1, cp.abs(diff).mean(1)/.3)**2
    # ReLU hidden layer, softmax over identity, 3x3 and 5x5 log-RGB means.
    p = [rng.normal(0, .3, (8, 12), dtype=cp.float32), cp.zeros(12, cp.float32),
         rng.normal(0, .3, (12, 3), dtype=cp.float32), cp.zeros(3, cp.float32)]
    moment = [cp.zeros_like(v) for v in p]
    variance = [cp.zeros_like(v) for v in p]
    for step in range(1, steps+1):
        idx = rng.randint(0, len(data), size=8192)
        rows = data[idx]
        f, basis = rows[:, :8], rows[:, 8:].reshape(-1, 3, 3)
        h = cp.maximum(0, f @ p[0]+p[1])
        z = h @ p[2]+p[3]
        weights = cp.exp(z-z.max(1, keepdims=True))
        weights /= weights.sum(1, keepdims=True)
        pred = (weights[:, :, None]*basis).sum(1)
        err = pred-ref[idx]
        # Charbonnier loss limits the effect of isolated reference fireflies.
        grad = priority[idx, None]*err/cp.sqrt(err*err+.0004)/err.size
        dz = weights*((basis-pred[:, None, :])*grad[:, None, :]).sum(2)
        dh = (dz @ p[2].T)*(h > 0)
        for v, m, s, g in zip(p, moment, variance, [f.T @ dh, dh.sum(0), h.T @ dz, dz.sum(0)]):
            m *= .9
            m += .1*g
            s *= .999
            s += .001*g*g
            v -= .01*(m/(1-.9**step))/(cp.sqrt(s/(1-.999**step))+1e-8)
    return cp.concatenate([v.ravel() for v in p])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("model", type=Path, help="147 FP32 weights (.npy)")
    parser.add_argument("output", type=Path)
    parser.add_argument("--train-target", type=Path)
    parser.add_argument("--edge-weight", type=float, default=0.0)
    parser.add_argument("--steps", type=int, default=2000)
    parser.add_argument("--reference", type=Path, help="evaluation only")
    args = parser.parse_args()
    if args.model.suffix != ".npy":
        parser.error("model must end in .npy")
    if args.output.resolve() in {p.resolve() for p in (args.input, args.train_target, args.reference, args.model) if p}:
        parser.error("choose a separate output path")
    x = cp.asarray(read_pfm(args.input, dtype=np.float32))
    if args.train_target:
        if args.steps <= 0:
            parser.error("positive steps required")
        p = train(x, cp.asarray(read_pfm(args.train_target, dtype=np.float32)), args.steps, args.edge_weight)
        np.save(args.model, p.get())
    else:
        p = cp.asarray(np.load(args.model, allow_pickle=False), dtype=cp.float32)
    if p.shape != (147,) or not cp.isfinite(p).all():
        raise ValueError("invalid model")
    fn, out = kernel(), cp.empty_like(x)
    launch(fn, x, out, p)
    timings = []
    for _ in range(21):
        a, b = cp.cuda.Event(), cp.cuda.Event()
        a.record()
        launch(fn, x, out, p)
        b.record()
        b.synchronize()
        timings.append(cp.cuda.get_elapsed_time(a, b))
    print("GPU median ms", np.median(timings))
    if not cp.isfinite(out).all():
        raise ValueError("nonfinite prediction")
    h, w, _ = x.shape
    with args.output.open("wb") as file:
        file.write(f"PF\n{w} {h}\n-1.0\n".encode())
        out.get()[::-1].astype("<f4").tofile(file)
    if args.reference:
        ref = cp.asarray(read_pfm(args.reference, dtype=np.float32))
        if x.shape != ref.shape:
            raise ValueError("reference dimensions differ")
        for name, z in [("raw", x), ("mean3", cp.empty_like(x)), ("mlp", out)]:
            if name == "mean3":
                fixed = cp.zeros_like(p)
                fixed[145] = 100
                launch(fn, x, z, fixed)
            err = cp.abs(cp.log1p(10*cp.maximum(0, z))-cp.log1p(10*cp.maximum(0, ref)))
            print(name, "log MAE", float(err.mean()), "linear MAE", float(cp.abs(z-ref).mean()))


if __name__ == "__main__":
    main()
