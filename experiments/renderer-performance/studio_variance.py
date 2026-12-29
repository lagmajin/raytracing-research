"""Compare raw linear DXR studio estimates across seeds with a fixed scene."""
import argparse
import os
from pathlib import Path
import subprocess
import numpy as np
from auto_lod import read_pfm


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("--seeds",nargs="+",type=int,default=[42,305,9001,78])
    args=parser.parse_args()
    if len(set(args.seeds))!=len(args.seeds) or len(args.seeds)<2:
        parser.error("at least two distinct seeds required")
    args.out.mkdir(parents=True,exist_ok=True)
    for index,seed in enumerate(args.seeds):
        for single in ((False,True) if index%2 else (True,False)):
            env=os.environ.copy()
            env.pop("RT_STUDIO_LINEAR",None)
            env.pop("RT_STUDIO_SINGLE",None)
            if single:
                env["RT_STUDIO_SINGLE"]="1"
            target=args.out/f"var-{seed}-{single}.pfm"
            subprocess.run(["build-hybrid-preview-dxr/Release/rt_dxr.exe",args.scene,
                            target,"8",str(seed),"4","--compact-mesh","--no-stats",
                            "--local-scene","--pipeline-setup","--path-wave",
                            "--path-adaptive","--path-studio"],env=env,check=True)
    for single in (True,False):
        estimates=np.stack([read_pfm(args.out/f"var-{s}-{single}.pfm") for s in args.seeds])
        if not np.isfinite(estimates).all():
            raise ValueError("non-finite render")
        print("single",single,"mean linear RGB variance",np.var(estimates,axis=0,ddof=1).mean())


if __name__=="__main__":
    main()
