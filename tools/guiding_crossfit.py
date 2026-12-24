"""Exact two-fold cross-fitting of adaptive proposal samples on two bins."""
import json
import math
from guiding_reuse import F, Q1


def evaluate(n):
    # A and B are independent pilots. Each trains the proposal used for its
    # own tail; cross-fitting pairs each tail with the *other* pilot.
    totals = {k: [0., 0.] for k in ("crossfit", "naive", "conditional")}
    mass = 0.
    for a in range(2):
        for b in range(2):
            qa = (.7, .3) if a == 0 else (.1, .9)
            qb = (.7, .3) if b == 0 else (.1, .9)
            ma = [(Q1[i]+n*qa[i])/(n+1) for i in range(2)]
            mb = [(Q1[i]+n*qb[i])/(n+1) for i in range(2)]
            for ka in range(n+1):
                pa = math.comb(n, ka)*qa[0]**(n-ka)*qa[1]**ka
                ca = (n-ka, ka)
                for kb in range(n+1):
                    pb = math.comb(n, kb)*qb[0]**(n-kb)*qb[1]**kb
                    cb = (n-kb, kb)
                    p = Q1[a]*Q1[b]*pa*pb
                    mass += p
                    ta = sum(ca[i]*F[i]/ma[i] for i in range(2))
                    tb = sum(cb[i]*F[i]/mb[i] for i in range(2))
                    values = dict(
                        crossfit=(F[b]/ma[b]+ta+F[a]/mb[a]+tb)/(2*(n+1)),
                        naive=(F[a]/ma[a]+ta+F[b]/mb[b]+tb)/(2*(n+1)),
                        conditional=(F[a]/Q1[a]+F[b]/Q1[b]+
                            sum(ca[i]*F[i]/qa[i]+cb[i]*F[i]/qb[i] for i in range(2)))/(2*(n+1)))
                    for key, v in values.items():
                        totals[key][0] += p*v
                        totals[key][1] += p*v*v
    assert abs(mass-1) < 1e-12
    truth = sum(F)
    return dict(n=n, total_draws=2*(n+1), truth=truth, estimators={
        k: dict(bias=m-truth, variance=max(0., m2-m*m),
                mse=max(0., m2-2*truth*m+truth*truth)) for k, (m, m2) in totals.items()})


if __name__ == "__main__":
    print(json.dumps([evaluate(n) for n in (1, 8, 32)], indent=2))
