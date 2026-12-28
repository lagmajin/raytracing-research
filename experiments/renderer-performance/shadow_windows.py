"""Stratified visibility on the integer scene of shadow_cells.py.
Closed triangle edges, uniform discrete light. The pilot is independent of
the estimator. Exact corner certificates, roulette, splitting and exact fallback.
"""
import cupy as cp
import numpy as np
from shadow_cells import source

kernel=cp.RawKernel(source+r'''
__device__ unsigned mix32(unsigned a){
    a ^= a>>16; a*=0x7feb352du; a^=a>>15; a*=0x846ca68bu; return a^(a>>16);
}
extern "C" __global__ void windows(float* out,unsigned long long *stats,unsigned seed,int mode){
    int i=blockIdx.x*blockDim.x+threadIdx.x;
    int x=i%128,y=i/128;
    int total=0,work=0,steps=0;
    for(int j=0;j<64;++j){
        int a=x+16*(j%8),b=y+16*(j/8);
        int c=classify(a,b,15);
        if(c>=0){total+=256*c;continue;}
        unsigned id=i*64+j;
        // Conditional 4-draw pilot estimates the residual of a majority proxy.
        int n=4,base=0,weight=64;
        if(mode==0) n=256;
        if(mode>=2){
            int hits=0;
            for(int s=0;s<4;s++){
                int k=mix32(id*4+s+123456789u)&255;
                hits+=classify(a+k%16,b+k/16,0);
            }
            work+=4;
            base=hits>=3;
            if(hits==0 || hits==4){
                // One sample at survival 1/2; a missed thin blocker still has support.
                n=(mix32(id+seed)&1);
                weight=512;
            } else if(mode==3 && hits==2){
                n=256;
            } else {n=8;weight=32;}
        }
        if(n==256){base=0; weight=1;}
        total+=256*base;
        for(int s=0;s<n;s++){
            int k=n==256?s:int(mix32((id*8+s)^(seed+0xcafebabeu))&255);
            total+=weight*(classify(a+k%16,b+k/16,0)-base);
        }
        work+=n;
        steps++;
    }
    out[i]=total/16384.0f;
    atomicAdd(stats,(unsigned long long)work);
    atomicAdd(stats+1,(unsigned long long)steps);
}
''','windows')


def main():
    values=cp.empty((64,128**2),cp.float32)
    stats=cp.zeros(2,cp.uint64)
    def run(mode,i):
        kernel((128,),(128,),(values[i],stats,np.uint32((i*2654435761)&0xffffffff),np.int32(mode)))
    for mode in range(4):
        run(mode,0)
        stats.fill(0)
        a,b=cp.cuda.Event(),cp.cuda.Event()
        a.record()
        for i in range(64):
            run(mode,i)
        b.record()
        b.synchronize()
        ms=cp.cuda.get_elapsed_time(a,b)/64
        if not mode:
            ref=values[0].copy()
        delta=values.astype(cp.float64)-ref
        print(mode,'ms',ms,'tests/cells',stats.get()/64,'bias',float(delta.mean()),
              'MSE',float((delta**2).mean()),'variance*time',float(delta.var(axis=0,ddof=1).mean())*ms)


if __name__=='__main__':
    main()
