"""Integral grid reference. Receivers and lights on z=0,2; opaque cuts at z=1.
x+y in the predicate means twice the midpoint. All operands fit int32 for N=128.
"""
import cupy as cp
import numpy as np

source = r'''
// Two overlapping right triangles. Three half spaces per triangle.
__device__ int classify(int x,int y,int span){
    if (min(min(x-41,y-32),213-x-y-2*span)>=0 ||
        min(min(216-x-span,205-y-span),x+y-177)>=0) return 1;
    if (min(min(x+span-41,y+span-32),213-x-y)<0 &&
        min(min(216-x,205-y),x+y+2*span-177)<0) return 0;
    return -1;
}
// One receiver and light row per thread. Clip both spans before
// subtracting their overlap, including shared lattice endpoints only once.
extern "C" __global__ void rows(int *out) {
    int i=blockIdx.x*blockDim.x+threadIdx.x;
    int x=i&127,y=((i>>7)&127)+(i>>14);
    int lo=max(x,41), hi=y>=32?min(x+127,213-y):-1;
    int u=max(x,177-y), v=y<=205?min(x+127,216):-1;
    int n=max(0,hi-lo+1)+max(0,v-u+1)-max(0,min(hi,v)-max(lo,u)+1);
    int sum=__reduce_add_sync(0xffffffff,n);
    if(threadIdx.x%32==0) atomicAdd(out,sum);
}
extern "C" __global__ void grid(int *out, int r,int l,int approximate) {
    int i=blockIdx.x*blockDim.x+threadIdx.x;
    int u=128/r,v=128/l;
    if(i>=u*u*v*v) return;
    int x=(i%v)*l+((i/(v*v))%u)*r, y=((i/v)%v)*l+(i/(v*v*u))*r;
    int state=classify(x,y,r+l-2), count=0,total=r*r*l*l;
    if(state>=0) count=state*total;
    else {
        // Split unresolved receiver regions first. Resolve the light patch
        // exactly unless its remaining possible mass fits the local budget.
        for(int j=0;j<r*r;j++){
            int a=x+j%r,b=y+j/r, sub=classify(a,b,l-1);
            if(sub>=0) count+=sub*l*l;
            else if(approximate && l*l<=approximate){
                count+=l*l/2;
                atomicAdd(out+2,l*l/2);
            } else {
                for(int k=0;k<l*l;k++) count+=classify(a+k%l,b+k/l,0);
            }
        }
    }
    int sum=__reduce_add_sync(0xffffffff,count);
    int unknown=__popc(__ballot_sync(0xffffffff,state<0));
    if(threadIdx.x%32==0){atomicAdd(out,sum); atomicAdd(out+1,unknown);}
}
'''
# All work sizes below are multiples of a block. The scalar reference uses
# the triangular multiplicity of each sum of two grid coordinates.
def main():
    x,y=np.indices((255,255))
    hits=((x>=41)&(y>=32)&(x+y<=213))|((x<=216)&(y<=205)&(x+y>=177))
    exact=int(((128-abs(x-127))*(128-abs(y-127))*hits).sum())
    kernel=cp.RawKernel(source,'grid',options=('--std=c++17',))
    out=cp.zeros(3,cp.int32)
    rows=cp.RawKernel(source,'rows',options=('--std=c++17',))
    for r,l,limit in [(0,0,0),(1,1,0),(1,8,0),(4,4,0),(8,2,0),(8,8,0),(8,8,64)]:
        def run():
            out.fill(0)
            if not r:
                rows((128**2,),(128,),(out,))
                return
            kernel((128**4//(r*l)**2//128,),(128,),(out,np.int32(r),np.int32(l),np.int32(limit)))
        run()
        a,b=cp.cuda.Event(),cp.cuda.Event()
        a.record()
        for _ in range(20):
            run()
        b.record()
        b.synchronize()
        n,unknown,bound=map(int,out.get())
        assert abs(n-exact)<=bound
        print(r,l,limit,'ms',cp.cuda.get_elapsed_time(a,b)/20,'unknown',unknown,'error',n-exact,'bound',bound)

if __name__=='__main__':
    main()
