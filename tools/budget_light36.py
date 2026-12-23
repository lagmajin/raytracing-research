"""Replay a time budget over resident measurements and saved independent estimates."""
import json,math,itertools
import numpy as np
from pathlib import Path

def replay(cost,images,ref,budget):
    n=len(cost)
    assert max(cost)<=budget<sum(cost)
    errors=(images-ref).reshape(n,-1)
    gram=(errors@errors.T)/(ref.ravel()@ref.ravel())
    # Average exactly over permutations. After the first k frames form S,
    # stop iff the next remaining frame would exceed the budget.
    total=spent=frames=mse=0.
    for k in range(1,n):
        for subset in itertools.combinations(range(n),k):
            t=sum(cost[i] for i in subset)
            if t>budget: continue
            stops=sum(t+cost[j]>budget for j in range(n) if j not in subset)
            prob=stops/(n-k)/math.comb(n,k)
            if not prob: continue
            total+=prob
            spent+=prob*t
            frames+=prob*k
            mse+=prob*gram[np.ix_(subset,subset)].sum()/(k*k)
    np.testing.assert_allclose(total,1,atol=1e-10,rtol=0)
    return dict(expected_ms=spent,mean_batches=frames,rms_relative=math.sqrt(mse))

if __name__=="__main__":
    # The order-averaged result must agree with explicit enumeration.
    cost=[2,3,4,5]
    img=np.array([[1.],[2.],[3.],[4.]])
    a=replay(cost,img,np.ones(1),7)
    exhaustive=[]
    for order in itertools.permutations(range(4)):
        t=0; samples=[]
        for j in order:
            if t+cost[j]>7: break
            t+=cost[j]; samples.append(img[j])
        exhaustive.append((np.mean(samples)-1)**2)
    np.testing.assert_allclose(a["rms_relative"]**2,np.mean(exhaustive))
    root=Path("out/light36")
    rows=json.loads((root/"coverage.json").read_text())
    ref=np.mean([np.load(root/f"mi-{seed}.npy").astype(float) for seed in (632,914)],0)
    result=[]
    for device,budget in (("cpu",75.),("gpu",.55)):
        for method in sorted(set(r["method"] for r in rows)):
            g=[r for r in rows if r["device"]==device and r["method"]==method]
            x=np.stack([np.load(root/f"coverage-{device}-{method}-{r['seed']}.npy") for r in g])
            costs=[float(np.median(r["ms"])) for r in g]
            d=replay(costs,x,ref,budget)
            print(device,method,*np.round(list(d.values()),6))
            result.append(dict(device=device,method=method,budget_ms=budget,**d))
    (root/"budget.json").write_text(json.dumps(result,indent=1)+"\n")
