"""Isolated CUDA random bilinear reads. No graphics cache or shader timing implied."""
import json
from pathlib import Path
import sys
import cupy as cp
from studio_denoise import np, read_pfm

kernel = r"""
__device__ float inv(int x,float h,int k) {
    return x*h/k+fmaxf(float(x-k),0.f)*((1-h)/(k-1)-h/k);
}
__device__ float slope(int v) {
    int q=v-16;
    return .5f+q/208.f+max(q-13,0)*(.4375f/2-1.f/208)-max(-q-13,0)*(.4375f/3-1.f/208);
}
extern "C" __global__ void probe(const void* src,const float2* uv,float4* out,int w,int h) {
    int i=blockIdx.x*blockDim.x+threadIdx.x;
    float2 t=uv[i];
    float a=t.x-floorf(t.x),b=t.y-floorf(t.y);
    float4 r=make_float4(0,0,0,0);
    for(int j=0;j<4;j++){
        int id=((int(t.y)+(j>>1))%h)*w+(int(t.x)+(j&1))%w;
        float k=(j&1?a:1-a)*(j&2?b:1-b);
#if MODE==0
        float4 v=((const float4*)src)[id];
        float x=v.x,y=v.y,z=v.z;
#elif MODE==1
        int u=((const unsigned*)src)[id];
        float x=(u&255)/255.f,y=(u>>8&255)/255.f,z=(u>>16&255)/255.f;
#else
        int u=((const unsigned short*)src)[id];
#if MODE==2
        float x=inv(u&31,112.f/255,16),y=inv(u>>5&63,116.f/255,32),z=inv(u>>11,112.f/255,16);
#else
        float x=(u&63)*(.25f/47)+max((u&63)-47,0)*(.75f/16-.25f/47);
        float y=slope(u>>6&31),z=slope(u>>11);
#endif
#endif
        r.x+=k*x; r.y+=k*y; r.z+=k*z;
    }
    out[i]=r;
}
"""


def encode(im):
    yield np.pad(im,((0,0),(0,0),(0,1)))
    u=(im*255+.5).astype("uint32")
    yield u[:,:,0]+(u[:,:,1]<<8)+(u[:,:,2]<<16)
    r,g,b=im.transpose(2,0,1)
    def code(x,h,k,n):
        return (np.where(x<h,x*k/h,k+(x-h)*n/(1-h))+.5).astype("uint16")
    yield code(r,112/255,16,15)|(code(g,116/255,32,31)<<5)|(code(b,112/255,16,15)<<11)
    def xy(x):
        v=x-.5
        a=np.abs(v)
        q=np.where(a<=.0625,a*208,13+(a-.0625)*np.where(v<0,3,2)/.4375)
        return (16.5+np.copysign(q,v)).astype("uint16")
    yield code(r,.25,47,16)|(xy(g)<<6)|(xy(b)<<11)


def normal(x):
    xy=x[:,1:3].astype("d")*2-1
    z=np.sqrt(np.maximum(0,1-(xy*xy).sum(1)))
    return np.column_stack((xy,z))


if __name__=="__main__":
    im=read_pfm(Path(sys.argv[1])).astype("f")
    h,w,_=im.shape
    assert np.all((im>=0)&(im<=1))
    n=1<<20
    uv=cp.asarray((np.random.default_rng(42).random((n,2))*[w,h]).astype("f"))
    out=cp.empty((n,4),"f")
    start,end=cp.cuda.Event(),cp.cuda.Event()
    for i,src in enumerate(encode(im)):
        args=(cp.asarray(np.ascontiguousarray(src)),uv,out,np.int32(w),np.int32(h))
        fn=cp.RawKernel("#define MODE %d\n"%i+kernel,"probe")
        samples=[]
        for j in range(13):
            start.record()
            fn((n//128,),(128,),args)
            end.record()
            end.synchronize()
            if j>=3:
                samples.append(cp.cuda.get_elapsed_time(start,end))
        rgb=out.get()
        if i==0:
            ref=rgb
        angle=np.degrees(2*np.arcsin(np.linalg.norm(normal(rgb)-normal(ref),axis=1)*.5))
        print(json.dumps(dict(mode=["base","quality","1","vector"][i],ms=samples,
                              rough_rmse=float(np.sqrt(np.mean((rgb[:,0]-ref[:,0])**2))),
                              degrees_rms=float(np.sqrt(np.mean(angle**2))),degrees_p99=float(np.quantile(angle,.99)))))
