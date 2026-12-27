"""Small CPU probe of random texture-edge checks against a fixed 4x4 grid."""
import argparse

import numpy as np


def fields(size):
    y,x=np.mgrid[:size,:size]
    return {
        'ramp':x/(size-1),
        'step':(x>=size//2).astype(float),
        'checker_1':((x+y)%2).astype(float),
        'checker_2':(((x//2+y//2)%2)).astype(float),
        'checker_8':(((x//8+y//8)%2)).astype(float),
        'single_texel':((x==size//2)&(y==size//2)).astype(float),
    }


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--size',type=int,default=64)
    p.add_argument('--trials',type=int,default=100000)
    p.add_argument('--seed',type=int,default=18058)
    a=p.parse_args()
    if a.size<16 or a.size%16 or a.trials<1:
        p.error('size must be a positive multiple of 16 and at least 16')
    coords=np.arange(0,a.size,a.size//4)
    rng=np.random.default_rng(a.seed)
    for name,image in fields(a.size).items():
        grid=image[np.ix_(coords,coords)]
        grid_edges=np.concatenate((np.abs(np.diff(grid,axis=0)).ravel(),
                                   np.abs(np.diff(grid,axis=1)).ravel()))
        grid_detect=bool(np.median(grid_edges)>=.5)
        all_edges=np.concatenate((np.abs(np.diff(image,axis=0)).ravel(),
                                  np.abs(np.diff(image,axis=1)).ravel()))
        high=all_edges>=.5
        q=float(np.mean(high))
        draws=rng.integers(0,len(high),size=(a.trials,8))
        hits=high[draws].sum(axis=1)
        exact_any=1-(1-q)**8
        exact_two=exact_any-8*q*(1-q)**7
        mc_any=float(np.mean(hits>=1)); mc_two=float(np.mean(hits>=2))
        print(name,'q',f'{q:.6f}','grid16',int(grid_detect),
              'random8_any',f'{exact_any:.6f}',f'{mc_any:.6f}',
              'random8_two',f'{exact_two:.6f}',f'{mc_two:.6f}')


if __name__=='__main__': main()
