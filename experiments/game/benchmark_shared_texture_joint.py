"""Enumerate shared bilinear texel-selection probabilities for mismatched maps."""
import argparse
import json
from pathlib import Path
import statistics
import struct
import subprocess
import sys

import numpy as np

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools'))
from pfm import read_pfm

COLORS=[(.06,.18,.82),(.82,.12,.06),(.08,.78,.22),(.9,.7,.06)]
NORMALS=[(.18,.48,.9),(.5,.18,.9),(.82,.48,.9),(.18,.82,.9),(.5,.5,1),
         (.82,.82,.9),(.12,.55,.98),(.55,.12,.98),(.88,.55,.98)]


def write_map(path,values,w,h):
    pixels=[c for value in values for c in value]
    path.write_bytes(f'PF\n{w} {h}\n-1.0\n'.encode('ascii')+
                     struct.pack('<'+str(len(pixels))+'f',*pixels))


def axis_joint(f_color,f_normal):
    """Exact masses for (color high-bit, normal high-bit) under shared U~U[0,1)."""
    return {(0,0):1-max(f_color,f_normal),
            (0,1):max(0.,f_normal-f_color),
            (1,0):max(0.,f_color-f_normal),
            (1,1):min(f_color,f_normal)}


def sample_fraction(uv,size):
    position=(uv%1.)*size-.5
    return position-int(np.floor(position))


def render(exe,scene,out,spp,seed,stochastic):
    cmd=[str(exe),str(scene),str(out),str(spp),str(seed),'2','--camera-iid','--workers','1']
    if stochastic: cmd+=['--stochastic-albedo','--stochastic-normal']
    subprocess.run(cmd,check=True,capture_output=True)
    return read_pfm(out).astype(np.float64)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--exe',type=Path,default=ROOT/'build/rt_render.exe')
    p.add_argument('--out',type=Path,default=ROOT/'out/game/stochastic-joint-cpu')
    p.add_argument('--width',type=int,default=16)
    p.add_argument('--spp',type=int,default=64)
    p.add_argument('--reference-spp',type=int,default=256)
    p.add_argument('--uv',type=float,default=.37)
    p.add_argument('--seeds',type=int,nargs='+',default=[1709,1877,2027,2357,2593])
    a=p.parse_args()
    if a.width<1 or a.spp<1 or a.reference_spp<1 or not 0<=a.uv<1 or not a.seeds or len(set(a.seeds))!=len(a.seeds):
        p.error('invalid arguments')
    a.out.mkdir(parents=True,exist_ok=True)
    write_map(a.out/'colors-2x2.pfm',COLORS,2,2)
    write_map(a.out/'normals-3x3.pfm',NORMALS,3,3)
    common=(f'size {a.width} {a.width}\ncamera 0 0 4 0 0 0 0 1 0 36\n'
            'material base ggx .8 .8 .8 .3\nmaterial lamp light 5 5 5\n'
            'quad base -2 -2 0 4 0 0 0 4 0\n'
            'quad lamp .8 .25 2 .5 0 0 0 -.5 0\nenv .02 .02 .02\n'
            f'uv-transform base .000000001 .000000001 {a.uv} {a.uv}\n')
    x_c=sample_fraction(a.uv,2); x_n=sample_fraction(a.uv,3)
    axis=axis_joint(x_c,x_n)
    shared_joint=[]
    independent_joint=[]
    color_marginal={0:1-x_c,1:x_c}
    normal_marginal={0:1-x_n,1:x_n}
    for cy in (0,1):
        for cx in (0,1):
            for ny in (0,1):
                for nx in (0,1):
                    shared_prob=axis[(cx,nx)]*axis[(cy,ny)]
                    independent_prob=(color_marginal[cx]*normal_marginal[nx]*
                                      color_marginal[cy]*normal_marginal[ny])
                    state={'color_xy':[cx,cy],'normal_xy':[nx,ny]}
                    if shared_prob>0:
                        shared_joint.append({**state,'probability':shared_prob})
                    if independent_prob>0:
                        independent_joint.append({**state,'probability':independent_prob})
    refs_shared=[]; refs_independent=[]
    for group_seed in (7919,7927):
        expected_shared=None; expected_independent=None
        all_states={(tuple(x['color_xy']),tuple(x['normal_xy']))
                    for x in shared_joint+independent_joint}
        shared_weights={(tuple(x['color_xy']),tuple(x['normal_xy'])):x['probability'] for x in shared_joint}
        independent_weights={(tuple(x['color_xy']),tuple(x['normal_xy'])):x['probability'] for x in independent_joint}
        for color_xy,normal_xy in sorted(all_states):
            cx,cy=color_xy; nx,ny=normal_xy
            color=COLORS[cy*2+cx]; normal=NORMALS[ny*3+nx]
            write_map(a.out/'constant-color.pfm',[color],1,1)
            write_map(a.out/'constant-normal.pfm',[normal],1,1)
            scene=a.out/'reference.rt'
            scene.write_text(common+'albedo-map base constant-color.pfm\nnormal-map constant-normal.pfm\n',encoding='ascii')
            image=render(a.exe,scene,a.out/f'ref-{group_seed}-{cx}{cy}-{nx}{ny}.pfm',a.reference_spp,
                         group_seed+cx+2*cy+4*nx+8*ny,False)
            key=(color_xy,normal_xy)
            if key in shared_weights:
                weighted=image*shared_weights[key]
                expected_shared=weighted if expected_shared is None else expected_shared+weighted
            if key in independent_weights:
                weighted=image*independent_weights[key]
                expected_independent=weighted if expected_independent is None else expected_independent+weighted
        refs_shared.append(expected_shared); refs_independent.append(expected_independent)
    target_shared=(refs_shared[0]+refs_shared[1])/2
    target_independent=(refs_independent[0]+refs_independent[1])/2
    rows=[]
    scene=a.out/'stochastic.rt'
    scene.write_text(common+'albedo-map base colors-2x2.pfm\nnormal-map normals-3x3.pfm\n',encoding='ascii')
    for seed in a.seeds:
        image=render(a.exe,scene,a.out/f'shared-{seed}.pfm',a.spp,seed,True)
        diff_shared=image-target_shared; diff_independent=image-target_independent
        rows.append({'seed':seed,'spp':a.spp,
                     'mse_to_shared_finite_reference':float(np.mean(diff_shared*diff_shared)),
                     'mse_to_independent_finite_reference':float(np.mean(diff_independent*diff_independent)),
                     'signed_error_to_shared_finite_reference':float(np.mean(diff_shared))})
    result={'backend':'cpu','width':a.width,'uv':a.uv,'color_dimensions':[2,2],
            'normal_dimensions':[3,3],'color_threshold':x_c,'normal_threshold':x_n,
            'shared_joint_states':shared_joint,
            'independent_joint_states':independent_joint,
            'shared_probability_sum':sum(x['probability'] for x in shared_joint),
            'independent_probability_sum':sum(x['probability'] for x in independent_joint),
            'reference_method':'CPU mean of constant-map renders weighted by exact shared or independent texel-selection probabilities',
            'reference_spp_per_joint_state':a.reference_spp,'reference_group_seeds':[7919,7927],
            'shared_finite_reference_group_mse':float(np.mean((refs_shared[0]-refs_shared[1])**2)),
            'independent_finite_reference_group_mse':float(np.mean((refs_independent[0]-refs_independent[1])**2)),
            'shared_vs_independent_expected_image_mse':float(np.mean((target_shared-target_independent)**2)),
            'shared_vs_independent_expected_image_rms':float(np.sqrt(np.mean((target_shared-target_independent)**2))),
            'rows':rows,
            'shared_mse_median':statistics.median(x['mse_to_shared_finite_reference'] for x in rows),
            'independent_mse_median':statistics.median(x['mse_to_independent_finite_reference'] for x in rows)}
    (a.out/'report.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print('shared/independent states',len(shared_joint),len(independent_joint),
          'probability sums',result['shared_probability_sum'],result['independent_probability_sum'])
    print('shared vs independent expected-image MSE',result['shared_vs_independent_expected_image_mse'])
    print('finite reference group MSE',result['shared_finite_reference_group_mse'],
          result['independent_finite_reference_group_mse'])
    print('shared-mode MSE median to shared/independent refs',result['shared_mse_median'],
          result['independent_mse_median'])


if __name__=='__main__': main()
