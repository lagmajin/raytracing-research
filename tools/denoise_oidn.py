"""Denoise a linear RGB PFM using optional same-sample PFM guides and OIDN."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

import numpy as np

from pfm import read_pfm


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input',type=Path)
    parser.add_argument('output',type=Path,help='new RGB PFM output')
    parser.add_argument('--probe',type=Path,required=True,help='built oidn_probe executable')
    parser.add_argument('--oidn-bin',type=Path,required=True,help='directory containing OpenImageDenoise runtime')
    parser.add_argument('--guides',type=Path,help='prefix of .albedo.pfm and .normal.pfm files')
    emission_input=parser.add_mutually_exclusive_group()
    emission_input.add_argument('--emission-pfm',type=Path,help='same-sample first-hit emission RGB PFM')
    emission_input.add_argument('--emission-raw',type=Path,help='same-sample first-hit emission, top-down little-endian float32 RGB')
    parser.add_argument('--threads',type=int,default=1)
    parser.add_argument('--clean-aux',action='store_true',help='assume supplied guides are clean')
    args=parser.parse_args()
    if args.threads<1: parser.error('threads must be positive')
    if args.clean_aux and args.guides is None: parser.error('--clean-aux needs --guides')
    if args.output.exists(): parser.error('output exists')
    image=read_pfm(args.input)
    if (image<0).any() or (image>np.finfo(np.float32).max).any():
        raise ValueError('OIDN HDR input must be nonnegative finite float32')
    h,w,_=image.shape
    emission=None
    if args.emission_pfm is not None:
        emission=read_pfm(args.emission_pfm)
        if emission.shape!=image.shape: raise ValueError('emission dimensions differ from beauty')
    elif args.emission_raw is not None:
        payload=args.emission_raw.read_bytes()
        if len(payload)!=w*h*3*4: raise ValueError('emission raw size differs from beauty')
        values=np.frombuffer(payload,dtype='<f4')
        emission=values.astype(np.float64).reshape(h,w,3)
    residual=image
    clamped=0
    if emission is not None:
        if not np.isfinite(emission).all() or (emission<0).any() or (emission>np.finfo(np.float32).max).any():
            raise ValueError('emission must be nonnegative finite float32')
        residual=image-emission
        # Independently stored float32 beauty and emission can differ by a
        # few ulps. Reject mismatched AOVs; clamp only this rounding margin.
        tolerance=np.maximum(1e-6,2e-6*np.maximum(image,emission))
        if np.any(residual < -tolerance): raise ValueError('emission exceeds beauty beyond rounding tolerance; inputs may not match')
        clamped=int(np.count_nonzero(residual<0))
        residual=np.maximum(residual,0)
    albedo=normal=None
    if args.guides is not None:
        albedo=read_pfm(Path(str(args.guides)+'.albedo.pfm'))
        normal=read_pfm(Path(str(args.guides)+'.normal.pfm'))
        if albedo.shape!=image.shape or normal.shape!=image.shape: raise ValueError('guide dimensions differ from beauty')
        if (albedo<0).any() or (albedo>1).any() or (np.abs(normal)>1.00001).any():
            raise ValueError('guide values must be albedo in [0,1] and normals in [-1,1]')
    executable=args.probe.resolve(strict=True)
    runtime=args.oidn_bin.resolve(strict=True)
    env=os.environ.copy(); env['PATH']=str(runtime)+os.pathsep+env.get('PATH','')
    with tempfile.TemporaryDirectory(prefix='rt-oidn-') as folder:
        folder=Path(folder); src=folder/'input.raw'; dst=folder/'output.raw'
        np.asarray(residual,dtype='<f4').tofile(src)
        command=[str(executable),str(src),str(dst),str(w),str(h),str(args.threads),'1']
        if albedo is not None:
            a=folder/'albedo.raw'; n=folder/'normal.raw'
            np.asarray(albedo,dtype='<f4').tofile(a); np.asarray(normal,dtype='<f4').tofile(n)
            command += [str(a),str(n),'1' if args.clean_aux else '0']
        result=subprocess.run(command,env=env,capture_output=True,text=True)
        if result.returncode: raise ValueError(f'OIDN failed: {result.stderr.strip()}')
        stats=json.loads(result.stdout)
        stats['emission_preserved']=emission is not None
        stats['emission_clamped_components']=clamped
        stats_text=json.dumps(stats,allow_nan=False)
        values=np.fromfile(dst,dtype='<f4')
        if values.size!=w*h*3 or not np.isfinite(values).all(): raise ValueError('OIDN returned invalid image data')
        output=values.reshape(h,w,3).astype(np.float64)
        if emission is not None: output=output+emission
        if not np.isfinite(output).all() or np.any(np.abs(output)>np.finfo(np.float32).max):
            raise ValueError('denoised image exceeds finite float32')
        with args.output.open('xb') as f:
            f.write(f'PF\n{w} {h}\n-1.0\n'.encode('ascii'))
            f.write(np.ascontiguousarray(output[::-1],dtype='<f4').tobytes())
    print(stats_text)


if __name__=='__main__':
    try: main()
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        raise SystemExit(f'denoise_oidn: {exc}')
