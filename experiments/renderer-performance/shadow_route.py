"""GPU pilot choosing point vs clipped row integration on the two-triangle grid.
Only horizontal contiguous sample runs are admissible, no random lights.
"""
import cupy as cp
import numpy as np
from shadow_cells import source

code=source+r'''
__device__ int evaluate(int i,int width,int mode){
    int x=i&127,y=((i>>7)&127)+(i>>14);
    if(mode==0){
        int n=0;
        for(int j=0;j<width;++j) n+=classify(x+j,y,0);
        return n;
    }
    int lo=max(x,41), hi=y>=32?min(x+width-1,213-y):-1;
    int u=max(x,177-y), v=y<=205?min(x+width-1,216):-1;
    return max(0,hi-lo+1)+max(0,v-u+1)-max(0,min(hi,v)-max(lo,u)+1);
}
// All four length classes use in-device timing. Alternate order across blocks.
extern "C" __global__ void pilot(int* votes,int* sink){
    int c=blockIdx.x&3, width=1<<(c==3?7:c*2);
    unsigned elapsed[2];
    for(int pass=0;pass<2;pass++){
        int mode=pass^((blockIdx.x>>2)&1),n=0;
        __syncthreads();
        unsigned start=clock();
        for(int k=0;k<64;k++){
            int id=(blockIdx.x*128+threadIdx.x+k*131071)&2097151;
            n+=evaluate(id,width,mode);
        }
        sink[(pass*gridDim.x+blockIdx.x)*128+threadIdx.x]=n;
        __syncthreads();
        elapsed[mode]=clock()-start;
    }
    if(!threadIdx.x && elapsed[1]<elapsed[0]) atomicAdd(votes+c,1);
}
extern "C" __global__ void route(int *votes,int *out,int mode){
    int i=blockIdx.x*128+threadIdx.x,c=(i>>19)&3, width=1<<(c==3?7:c*2);
    int m=mode==2?int(votes[c]>32):mode;
    out[i]=evaluate(i,width,m);
}
'''
mod=cp.RawModule(code=code)
pilot,route=map(mod.get_function,['pilot','route'])
votes=cp.zeros(4,cp.int32)
scratch=cp.empty(256*128*2,cp.int32)
out=cp.empty(128**3,cp.int32)


def run():
    for mode in range(4):
        def dispatch():
            if mode>=2:
                votes.fill(0)
                pilot((256,),(128,),(votes,scratch))
            for _ in range(32 if mode==3 else 1):
                route((128**2,),(128,),(votes,out,np.int32(min(mode,2))))
        dispatch()
        a,b=cp.cuda.Event(),cp.cuda.Event()
        a.record()
        for _ in range(20):
            dispatch()
        b.record()
        b.synchronize()
        if mode==0:
            ref=out.copy()
        print(mode,'ms',cp.cuda.get_elapsed_time(a,b)/20/(32 if mode==3 else 1),
              'row votes',votes.get(),'errors',int(cp.count_nonzero(out!=ref)))
        assert cp.array_equal(out,ref)


if __name__=='__main__':
    run()
