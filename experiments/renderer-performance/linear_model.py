"""Export the existing network and a post-render feature workload for linear_model.exe."""
import argparse
import re
from pathlib import Path
import subprocess
import sys
import time
import numpy as np

sys.path.insert(0, "tools")
from pfm import read_pfm


def weights():
    # Match float constants rather than indices, and require the known model topology.
    text=Path("include/path_model.inc").read_text()
    vals=np.array(re.findall(r"-?\d+\.\d+e[+-]\d+",text),dtype=np.float32)
    hidden=vals[3:].reshape(12,12)
    w1=np.zeros((16,8),dtype="<f2")
    w2=np.zeros((4,16),dtype="<f2")
    b1=np.zeros(16,dtype="<f2")
    b2=np.zeros(4,dtype="<f2")
    w1[:12]=hidden[:,4:]
    b1[:12]=hidden[:,3]
    w2[:3,:12]=hidden[:,:3].T
    b2[:3]=vals[:3]
    return b"".join(x.tobytes() for x in (w1,w2,b1,b2))


def features(image, path):
    rgb=read_pfm(image,dtype=np.float32)
    if rgb.shape!=(1080,1920,3):
        raise ValueError("expected 1080p input")
    lum=np.log1p(10*np.maximum(rgb,0)) @ np.array([.2126,.7152,.0722],dtype=np.float32)
    # Work in row bands. Replicate boundaries, as in the renderer.
    padded=np.pad(lum,2,mode="edge")
    with path.open("wb") as out:
        for start in range(0,1080,60):
            f=np.zeros((60,1920,8),dtype="<f4")
            gx=np.zeros_like(f[:,:,0])
            gy=np.zeros_like(gx)
            for y in range(5):
                for x in range(5):
                    a=padded[start+y:start+y+60,x:x+1920]
                    gx+=(x-2)*a
                    gy+=(y-2)*a
                    if 1<=x<=3 and 1<=y<=3:
                        f[:,:,1]+=a
                        f[:,:,5]+=a*a
                    f[:,:,2]+=a
                    f[:,:,6]+=a*a
            f[:,:,0]=lum[start:start+60]
            f[:,:,1]/=9
            f[:,:,2]/=25
            f[:,:,3]=abs(f[:,:,0]-f[:,:,1])
            f[:,:,4]=abs(f[:,:,1]-f[:,:,2])
            for i,k in ((1,9),(2,25)):
                f[:,:,i+4]=np.sqrt(np.maximum(0,f[:,:,i+4]/k-f[:,:,i]**2))
            f[:,:,7]=np.hypot(gx,gy)/50
            f.tofile(out)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("image",type=Path)
    parser.add_argument("folder",type=Path)
    args=parser.parse_args()
    start=time.perf_counter()
    (args.folder/"network.bin").write_bytes(weights())
    print("weight_pack_ms",(time.perf_counter()-start)*1000,file=sys.stderr)
    features(args.image,args.folder/"features.bin")
    subprocess.run([str((args.folder/"model.exe").resolve())],cwd=args.folder,check=True)
