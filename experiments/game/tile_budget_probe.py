"""Issue 59: independent pilot allocation versus reuse, synthetic known truth."""
import argparse
import json
import numpy as np


def allocate(scores, total, minimum):
    count = len(scores)
    remaining = total-count*minimum
    if remaining < 0: raise ValueError('budget below minimum')
    weights = np.asarray(scores, dtype=float)
    if weights.sum() == 0: weights = np.ones(count)
    exact = weights/weights.sum()*remaining
    whole = np.floor(exact).astype(int)
    left = remaining-int(whole.sum())
    order = np.argsort(-(exact-whole), kind='stable')
    whole[order[:left]] += 1
    return whole+minimum


def run(seed, trials):
    rng=np.random.default_rng(seed)
    sigma=np.array([.1,.4,1.,2.])
    mean=sigma.copy()  # Positive exponential radiance with known means.
    visibility=np.array([1.,1.,.1,.1])
    budget,pilot,minimum=128,4,4
    def draw(mu, std, size):
        return mu+std*(rng.exponential(size=size)-1)
    results={k:[] for k in ('uniform','variance','visible_variance','reuse')}
    allocations={k:np.zeros(4) for k in results}
    for _ in range(trials):
        training=draw(mean,sigma,(pilot,4))
        var=np.var(training,axis=0,ddof=1)
        for name in results:
            scores=np.ones(4) if name=='uniform' else np.sqrt(var)
            if name=='visible_variance': scores=scores*visibility
            if name=='reuse':
                # Pilot samples are counted against the same total budget.
                n=allocate(scores,budget,pilot)
                value=np.array([(training[:,i].sum()+draw(mean[i],sigma[i],n[i]-pilot).sum())/n[i] for i in range(4)])
                cost=budget
            else:
                # Reserve the pilot and draw all estimation samples independently.
                n=allocate(scores,budget-4*pilot,minimum)
                value=np.array([draw(mean[i],sigma[i],n[i]).mean() for i in range(4)])
                cost=budget
            error=value-mean
            results[name].append((error,cost))
            allocations[name]+=n
    out={}
    for name,records in results.items():
        errors=np.stack([row[0] for row in records])
        mse=np.mean(errors**2,axis=0)
        out[name]={'per_tile_mse':mse.tolist(),'mean_mse':float(mse.mean()),
                   'worst_tile_mse':float(mse.max()),'bias':errors.mean(axis=0).tolist(),
                   'visible_mse':float(np.average(mse,weights=visibility)),
                   'mean_estimation_samples':(allocations[name]/trials).tolist(),
                   'samples_per_trial':budget}
    return out


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seed',type=int,default=5931)
    parser.add_argument('--trials',type=int,default=10000)
    args=parser.parse_args()
    if args.trials<1: parser.error('trials must be positive')
    print(json.dumps({'seed':args.seed,'trials':args.trials,'results':run(args.seed,args.trials)},indent=2))
