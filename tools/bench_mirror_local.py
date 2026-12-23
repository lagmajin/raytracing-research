"""Paired local range weights, including a groupshared implementation."""
from bench_mirror_filter import render,bench,np,N
from mirror_local_scale import local
import argparse

def check(exe):
    a,_=render(exe,12,0,0,145000)
    for kind in (3,4,5):
        b,_=render(exe,12,kind,.5,145000)
        np.testing.assert_array_equal(a[...,3],b[...,3])
        for i in (0,7,23):
            ref=local(a[i,...,:3].astype(float),.5,kind!=4)
            print(N,kind,i,abs(b[i,...,:3]-ref).max(),flush=True)
            np.testing.assert_allclose(b[i,...,:3],ref,atol=4e-6,rtol=1e-6)
        if kind==3:
            plain=b
        if kind==5:
            np.testing.assert_allclose(b,plain,atol=1e-6,rtol=1e-6)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--exe",default="build/rt_dxr")
    p.add_argument("--seeds",type=int,default=8)
    args=p.parse_args()
    check(args.exe)
    if args.seeds:
        configs=[(m,f,k) for m in (0,12) for f,k in
                 [(0,0),(1,.65),(2,.65),(3,.5),(4,.5),(5,.5),(5,2.)]]
        bench(args.exe,configs,range(146000,146000+32*args.seeds,32),"local-gpu")
