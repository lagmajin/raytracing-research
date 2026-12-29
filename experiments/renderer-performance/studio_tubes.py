"""Build conservative four-sided proxies from studio_hair ribbon OBJ pairs."""
import argparse
from pathlib import Path
import shutil
import numpy as np


def tubes(source, output, native=False):
    points = []
    faces = []
    for line in source.read_text().splitlines():
        op, *values = line.split()
        if op == "v":
            points.append(list(map(float, values)))
        elif op == "f":
            faces.append([int(x)-1 for x in values])
        else:
            raise ValueError("expected studio ribbon mesh")
    faces = np.asarray(faces).reshape(-1, 2, 3)
    if not np.all(faces == faces[:, :1, :1] + np.array([[0,1,2],[2,1,3]])):
        raise ValueError("ribbon order")
    a,b,c,d = np.asarray(points)[faces[:,0,0,None]+np.arange(4)].transpose(1,0,2)
    direction = .5*(c+d-a-b)
    def norm(x):
        return np.linalg.norm(x,axis=1,keepdims=True)
    # A constant area-equivalent radius per short interval.
    r = np.sqrt((norm(b-a)**2+norm(d-c)**2)/8)
    side = np.cross(b-a,direction)
    invalid = norm(side)[:,0]<1e-15
    side[invalid] = np.cross((d-c)[invalid],direction[invalid])
    keep = (norm(side)[:,0]>1e-15) & (r[:,0]>1e-7)
    t = direction[keep]
    x = side[keep]/norm(side[keep])*r[keep]
    y = np.cross(x,t/norm(t))
    center = .5*(a+b)[keep]
    with output.open("x",encoding="ascii") as f:
        i=1
        if native:
            for row in np.stack([center,center+x,center+t],axis=1):
                for v in row:
                    print("v",*v,file=f)
                print("f",i,i+1,i+2,file=f)
                i+=3
            return
        for w,n in [(x,y),(y,-x),(-x,-y),(-y,x)]:
            start=center+n-w
            for row in np.stack([start,start+2*w,start+t,start+2*w+t],axis=1):
                for v in row:
                    print("v",*v,file=f)
                # Both triangles start at a right angle, u is the diameter.
                print("f",i,i+1,i+2,file=f)
                print("f",i+3,i+2,i+1,file=f)
                i+=4


def convert(src,dst,native=False):
    if src.parent.resolve()!=dst.parent.resolve() or dst.exists() or dst.with_suffix(".wfl").exists():
        raise ValueError("choose a new .rt name beside the export")
    lines=src.read_text().splitlines()
    for i,line in enumerate(lines):
        if line.startswith("obj strand"):
            _,tag,file=line.split()
            target=dst.with_name(dst.stem+"-"+tag+".obj")
            tubes(src.parent/file,target,native)
            lines[i]=f"obj {tag} {target.name}"
    shutil.copyfile(src.with_suffix(".wfl"),dst.with_suffix(".wfl"))
    dst.write_text("\n".join(lines)+"\n")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("src",type=Path)
    parser.add_argument("dst",type=Path)
    parser.add_argument("--native",action="store_true",help="one axis/radius record per procedural AABB")
    args=parser.parse_args()
    convert(args.src,args.dst,args.native)
