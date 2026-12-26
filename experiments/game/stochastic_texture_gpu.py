"""CUDA microprobe: manual 4-tap blend vs one stochastic load; not texture hardware."""
import json
import time
import cupy as cp

SOURCE=r'''
extern "C" __global__ void probe(const float* data, float* output, unsigned seed, int n, int mode) {
  int i=blockDim.x*blockIdx.x+threadIdx.x;
  if(i>=n) return;
  // Fixed independent footprints; read four contiguous values for each output.
  const float* p=data+4*i;
  if(mode==0) output[i]=p[0]*.1875f+p[1]*.0625f+p[2]*.5625f+p[3]*.1875f;
  else {
    unsigned x=(unsigned)i ^ (seed*0x9e3779b9u);
    x^=x>>16; x*=0x7feb352du; x^=x>>15; x*=0x846ca68bu; x^=x>>16;
    float u=(x>>8)*(1.0f/16777216.0f);
    int j=u<.1875f?0:u<.25f?1:u<.8125f?2:3;
    output[i]=p[j];
  }
}
'''

def main():
    start=time.perf_counter()
    kernel=cp.RawKernel(SOURCE,'probe')
    n=1<<20
    # Identical footprint deliberately enables an exact per-pixel expectation.
    data=cp.tile(cp.asarray([.1,.3,.7,.9],dtype=cp.float32),n)
    out=cp.empty(n,dtype=cp.float32)
    block=256; grid=((n+block-1)//block,)
    def call(seed,mode): kernel(grid,(block,),(data,out,seed,n,mode))
    call(1,0); cp.cuda.Stream.null.synchronize()
    preparation_ms=(time.perf_counter()-start)*1000
    expected=.1*.1875+.3*.0625+.7*.5625+.9*.1875
    rows=[]
    for seed in (17,31,59,83,127):
        for mode in (0,1):
            call(seed,mode); cp.cuda.Stream.null.synchronize()
            begin,end=cp.cuda.Event(),cp.cuda.Event()
            begin.record()
            for _ in range(20): call(seed,mode)
            end.record(); end.synchronize()
            ms=cp.cuda.get_elapsed_time(begin,end)/20
            err=out.astype(cp.float64)-expected
            rows.append({'seed':seed,'mode':'manual4' if mode==0 else 'stochastic1',
                'gpu_ms_per_dispatch':ms,'signed_error':float(err.mean()),'mse':float((err*err).mean())})
    info=cp.cuda.runtime.getDeviceProperties(0)
    print(json.dumps({'adapter':info['name'].decode(),'n':n,'expected':expected,'preparation_ms':preparation_ms,
        'weights':[.1875,.0625,.5625,.1875],'rows':rows},indent=2))

if __name__=='__main__': main()
