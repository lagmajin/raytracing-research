"""Hardware texture vs manual and stochastic sampling of a rendered CPU image."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import cupy as cp
import numpy as np
from cupy.cuda import texture, runtime
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools'))
from pfm import read_pfm

SRC=r'''
extern "C" __global__ void sample(const float* p,cudaTextureObject_t tex,float* o,int n,int w,int h,int mode,unsigned seed) {
 int i=blockDim.x*blockIdx.x+threadIdx.x; if(i>=n)return;
 float x=((i*17)%((w+2)*256))/256.f-.75f;
 float y=((i*31)%((h+2)*256))/256.f-.75f;
 float fx=x-floorf(x),fy=y-floorf(y); int x0=(int)floorf(x),y0=(int)floorf(y);
 int xa=max(0,min(w-1,x0)),xb=max(0,min(w-1,x0+1)),ya=max(0,min(h-1,y0)),yb=max(0,min(h-1,y0+1));
 if(mode==0) o[i]=(1-fy)*((1-fx)*p[ya*w+xa]+fx*p[ya*w+xb])+fy*((1-fx)*p[yb*w+xa]+fx*p[yb*w+xb]);
 else if(mode==1) o[i]=tex2D<float>(tex,x+.5f,y+.5f);
 else { unsigned z=(unsigned)i^(seed*0x9e3779b9u); z^=z>>16; z*=0x7feb352du; z^=z>>15; z*=0x846ca68bu; z^=z>>16;
 float u=(z>>8)*(1.f/16777216.f); float t=(1-fx)*(1-fy),s=fx*(1-fy),v=(1-fx)*fy;
 int ix=u<t?xa:u<t+s?xb:u<t+s+v?xa:xb,iy=u<t+s?ya:yb; o[i]=p[iy*w+ix]; }
}
'''

def main():
    start=time.perf_counter()
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/'cornell.pfm'
        subprocess.run([ROOT/'build/rt_render.exe',ROOT/'scenes/cornell.rt',path,'64','829','4','--single8'],check=True,capture_output=True)
        image=read_pfm(path).astype(np.float32)[:,:,0].copy()
    h,w=image.shape; n=1<<20
    desc=texture.ChannelFormatDescriptor(32,0,0,0,runtime.cudaChannelFormatKindFloat)
    arr=texture.CUDAarray(desc,w,h); arr.copy_from(image)
    res=texture.ResourceDescriptor(runtime.cudaResourceTypeArray,cuArr=arr)
    td=texture.TextureDescriptor(addressModes=(runtime.cudaAddressModeClamp,runtime.cudaAddressModeClamp),filterMode=runtime.cudaFilterModeLinear,readMode=runtime.cudaReadModeElementType,normalizedCoords=0)
    tex=texture.TextureObject(res,td)
    data=cp.asarray(image); out=cp.empty(n,dtype=cp.float32)
    kernel=cp.RawKernel(SRC,'sample'); grid=((n+255)//256,)
    def call(mode,seed): kernel(grid,(256,),(data,tex,out,n,w,h,mode,seed))
    call(0,17); cp.cuda.Stream.null.synchronize()
    prep=(time.perf_counter()-start)*1000
    i=np.arange(n,dtype=np.int64)
    x=((i*17)%((w+2)*256))/256.-.75; y=((i*31)%((h+2)*256))/256.-.75
    xx=np.floor(x).astype(int); yy=np.floor(y).astype(int); fx=x-xx; fy=y-yy
    xa=np.clip(xx,0,w-1); xb=np.clip(xx+1,0,w-1); ya=np.clip(yy,0,h-1); yb=np.clip(yy+1,0,h-1)
    ref=(1-fy)*((1-fx)*image[ya,xa]+fx*image[ya,xb])+fy*((1-fx)*image[yb,xa]+fx*image[yb,xb])
    expected_mse=float(np.mean((1-fy)*((1-fx)*(image[ya,xa]-ref)**2+fx*(image[ya,xb]-ref)**2)+fy*((1-fx)*(image[yb,xa]-ref)**2+fx*(image[yb,xb]-ref)**2)))
    assert np.any(x<0) and np.any(x>=w-1) and np.any(y<0) and np.any(y>=h-1)
    rows=[]
    for seed in (17,31,59,83,127):
        for mode in range(3):
            call(mode,seed); cp.cuda.Stream.null.synchronize()
            begin,end=cp.cuda.Event(),cp.cuda.Event(); begin.record()
            for _ in range(20): call(mode,seed)
            end.record(); end.synchronize(); ms=cp.cuda.get_elapsed_time(begin,end)/20
            delta=cp.asnumpy(out).astype(np.float64)-ref
            if mode==0: assert np.max(np.abs(delta)) < 2e-6
            if mode==1: assert np.max(np.abs(delta)) < .02
            rows.append({'seed':seed,'mode':['manual4','hardware','stochastic1'][mode],
                         'gpu_ms':ms,'mse':float(np.mean(delta*delta)),
                         'mean_error':float(delta.mean()),'max_abs':float(np.abs(delta).max())})
    info=cp.cuda.runtime.getDeviceProperties(0)
    print(json.dumps({'adapter':info['name'].decode(),'image':'64 spp CPU Cornell red channel',
        'size':[w,h],'samples':n,'prep_ms_including_cpu_render':prep,
        'ideal_stochastic_mse':expected_mse,'rows':rows},indent=2))

if __name__=='__main__': main()
