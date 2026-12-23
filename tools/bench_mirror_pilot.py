"""Check screen-space adaptive supersampling and measure against uniform DXR."""
import argparse
from bench_mirror_filter import bench,render,np,N

def check(exe):
    def run(mode,spp,slots=3):
        return render(exe,mode,0,0,17201,slots=slots,spp=spp)[0]
    target=run(0,16)
    preview=run(0,4)
    for m in (19,20,21):
        a=run(m,16)
        flat=a[...,3]==3
        assert flat.any() and (~flat).any()
        assert not flat[:,[0,-1]].any() and not flat[:,:,[0,-1]].any()
        np.testing.assert_array_equal(a[~flat],target[~flat])
        if m==19:
            cross=flat
        elif m==20:
            assert not (flat&~cross).any()
            np.testing.assert_array_equal(a,run(m,16,1))
        else:
            np.testing.assert_array_equal(a[flat,:3],preview[flat,:3])
            for y in (-1,0,1):
                for x in (-1,0,1):
                    other=np.roll(preview,(y,x),axis=(1,2))
                    assert (abs(other[flat,:3]-preview[flat,:3])<1e-5).all()
        print(N,m,flat.mean(),np.max(abs(a[...,:3]-target[...,:3])),flush=True)

if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--exe",default="build/rt_dxr")
    ap.add_argument("--four",action="store_true")
    ap.add_argument("--shear",action="store_true")
    ap.add_argument("--lattice",action="store_true")
    ap.add_argument("--check",action="store_true")
    ap.add_argument("--seeds",type=int,default=12)
    args=ap.parse_args()
    if args.check:
        check(args.exe)
    elif args.four:
        configs=[(m,0,0,16) for m in (0,21,29,31)]
        bench(args.exe,configs,range(101200,101200+args.seeds*32,32),"four")
    elif args.shear:
        configs=[(m,0,0,16) for m in (0,21,23,27,28,29,30)]
        bench(args.exe,configs,range(97800,97800+args.seeds*32,32),"shear")
    elif args.lattice:
        configs=[(m,0,0,16) for m in (0,20,21,22,23,24,25,26,27)]
        bench(args.exe,configs,range(85600,85600+args.seeds*32,32),"lattice")
    else:
        configs=[(0,0,0,s) for s in (4,9,16,25)]
        configs+=[(m,0,0,s) for m in (19,20,21) for s in (16,25)]
        bench(args.exe,configs,range(81200,81200+args.seeds*32,32),"pilot")
