"""CUDA hold-out test against Studio's baked albedo, roughness and metal response."""
import json
from pathlib import Path
import sys
from time import perf_counter
import cupy as cp
from studio_denoise import np, read_pfm

code=r"""
__device__ float4 fetch(const float4* map,int u,int v) { return map[u+512*v]; }
__device__ float4 interp(float4 a,float4 b,float s) {
    return make_float4(a.x+s*(b.x-a.x),a.y+s*(b.y-a.y),a.z+s*(b.z-a.z),a.w+s*(b.w-a.w));
}
__device__ float4 sample4(const float4* map,float u,float v) {
    float x=u*511,y=v*511;
    int i=min(510,int(x)),j=min(510,int(y));
    return interp(interp(fetch(map,i,j),fetch(map,i+1,j),x-i),
                  interp(fetch(map,i,j+1),fetch(map,i+1,j+1),x-i),y-j);
}
__device__ float tint(float a,float m,float alpha,float f) {
    float b=(a+(1-a)*f)/(1-(a+(1-a)/21)*(.45f*alpha));
    return a+m*(b-a);
}
extern "C" __global__ void probe(const float4* input, const float4* map, const float4* w,float4* out) {
    int i=threadIdx.x+blockIdx.x*blockDim.x;
    float4 x=input[i];
#if NETWORK
    float4 y=w[32];
    #pragma unroll
    for(int j=0;j<16;j++) {
        float4 a=w[j],b=w[j+16];
        float h=fmaxf(0,x.x*a.x+x.y*a.y+x.z*a.z+a.w);
        y.x+=h*b.x; y.y+=h*b.y; y.z+=h*b.z;
    }
    out[i]=make_float4(fmaxf(y.x,0),fmaxf(y.y,0),fmaxf(y.z,0),0);
#else
    float4 c=sample4(map,x.x,x.y),p=sample4(map+512*512,x.x,x.y);
    float alpha=fmaxf(.025f,p.x*p.x),s=1-x.z,f=s*s*s*s*s;
    out[i]=make_float4(tint(c.x,p.y,alpha,f),tint(c.y,p.y,alpha,f),tint(c.z,p.y,alpha,f),0);
#endif
}
"""


def run(folder,index):
    a=read_pfm(folder/f"studio-mapStudio{index}.pfm",dtype=np.float32)
    assert a[512:,:512,2].max()==0
    atlas=cp.asarray(np.pad(a[:,:512],((0,0),(0,0),(0,1))))
    rng=np.random.default_rng(67)
    x=rng.random((32768+262144,4),dtype="f")
    x[:,3]=1
    points=cp.asarray(x)
    out=cp.empty_like(points)
    w=np.zeros((33,4),dtype="f")
    kernels=[cp.RawKernel(f"#define NETWORK {flag}\n"+code,"probe") for flag in (0,1)]
    kernels[0]((len(x)//128,),(128,),(points,atlas,cp.asarray(w),out))
    target=out.get()[:,:3]
    start=perf_counter()
    w[:16]=rng.normal(size=(16,4))
    h=np.maximum(x[:32768]@w[:16].T,0).astype("d")
    h=np.column_stack((h,np.ones(len(h))))
    w[16:,:3]=np.linalg.solve(h.T@h+.01*np.eye(17),h.T@target[:32768])
    fit=(perf_counter()-start)*1000
    args=(points[32768:],atlas,cp.asarray(w),out)
    begin,end=cp.cuda.Event(),cp.cuda.Event()
    times=[[],[]]
    for j in range(24):
        for k in (j%2,1-j%2):
            begin.record()
            kernels[k]((2048,),(128,),args)
            end.record()
            end.synchronize()
            if j>=4:
                times[k].append(cp.cuda.get_elapsed_time(begin,end))
    kernels[1]((2048,),(128,),args)
    residual=out.get()[:262144,:3]-target[32768:]
    return dict(layer=index,baked_ms=times[0],network_ms=times[1],fit_cpu_ms=fit,
                rmse=float(np.sqrt((residual**2).mean())),p99=float(np.quantile(abs(residual),.99)),
                grazing_rmse=float(np.sqrt((residual[x[32768:,2]<.1]**2).mean())))


if __name__=="__main__":
    for layer in (1,23,30):
        print(json.dumps(run(Path(sys.argv[1]),layer),allow_nan=False))
