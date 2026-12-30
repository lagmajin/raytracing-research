"""#99 matrix cross interpolation with a held-out full-grid oracle."""
from pathlib import Path
import numpy as np
import sys


def cross(a,cap):
    # Only sample whole rows and columns. No pivot search on oracle errors.
    seen=np.zeros(a.shape,bool)
    fit=np.zeros_like(a)
    i=0
    for _ in range(cap):
        row=a[i]-fit[i]
        seen[i,:]=True
        j=np.argmax(abs(row))
        if abs(row[j])<1e-10:
            break
        col=a[:,j]-fit[:,j]
        seen[:,j]=True
        fit+=np.outer(col,row)/row[j]
        col[seen.all(axis=1)]=0
        i=np.argmax(abs(col))
    err=fit-a
    untouched=err[~seen]
    return seen.sum(),np.sqrt(np.mean(untouched**2)),abs(err.mean()),abs(err).max()


data=np.fromfile(sys.argv[1],dtype=np.float64).reshape(-1,129,128)
pre=data[:,0]
raw=data[:,1:].reshape(len(pre),-1)
assert np.isin(raw,[0.,1.]).all()
if len(sys.argv)>2:
    assert Path(sys.argv[1]).read_bytes().startswith(Path(sys.argv[2]).read_bytes())
for name,a in [('point',raw),('integrated',pre)]:
    s=np.linalg.svd(a,compute_uv=False)
    print(name,'rank at 1% Frobenius',len(s)-sum(np.cumsum(s[::-1]**2)<=1e-4*(s@s)))
    for k in [2,4,8]:
        print('cap',k,'cells, unseen RMSE, integral error, max',*cross(a,k))
spot=np.zeros((32,32))
spot[17,19]=1
assert cross(spot,8)[-1]==1
print('missed spot',cross(spot,8))
