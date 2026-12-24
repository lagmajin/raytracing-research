"""Exact two-bin experiment on reuse after adaptive proposal training."""
import json
import math

F = (1., 9.)
Q1 = (.5, .5)


def experiment(n, adaptive=True):
    # One pilot sample selects a proposal for n subsequent independent draws.
    # In the fixed control, the second proposal is chosen without the pilot.
    totals = {name: [0., 0.] for name in ("conditional", "mixture", "discard")}
    mass = 0.
    for pilot in range(2):
        q2 = ((.7, .3) if pilot == 0 else (.1, .9)) if adaptive else (.1, .9)
        mix = tuple((Q1[i]+n*q2[i])/(n+1) for i in range(2))
        for ones in range(n+1):
            counts = (n-ones, ones)
            prob = Q1[pilot]*math.comb(n, ones)*q2[0]**counts[0]*q2[1]**counts[1]
            mass += prob
            tail = sum(counts[i]*F[i]/q2[i] for i in range(2))
            values = dict(
                conditional=(F[pilot]/Q1[pilot]+tail)/(n+1),
                mixture=(F[pilot]/mix[pilot]+sum(counts[i]*F[i]/mix[i] for i in range(2)))/(n+1),
                discard=tail/n)
            for name, value in values.items():
                totals[name][0] += prob*value
                totals[name][1] += prob*value**2
    assert abs(mass-1) < 1e-12
    truth = sum(F)
    uniform_var = (sum(F[i]**2/Q1[i] for i in range(2))-truth**2)/(n+1)
    totals["uniform"] = [truth, truth**2+uniform_var]
    return dict(n=n, adaptive=adaptive, truth=truth, estimators={
        name: dict(mean=m, bias=m-truth, variance=max(0., m2-m*m),
                   mse=max(0., m2-2*truth*m+truth**2))
        for name, (m, m2) in totals.items()})


def independent_training(n):
    # The training draw is not part of the scored samples.
    mean = second = mass = 0.
    for training in range(2):
        q2 = (.7, .3) if training == 0 else (.1, .9)
        mix = tuple((Q1[i]+n*q2[i])/(n+1) for i in range(2))
        for first in range(2):
            for ones in range(n+1):
                counts = (n-ones, ones)
                p = Q1[training]*Q1[first]*math.comb(n, ones)*q2[0]**counts[0]*q2[1]**counts[1]
                value = (F[first]/mix[first]+sum(counts[i]*F[i]/mix[i] for i in range(2)))/(n+1)
                mass += p
                mean += p*value
                second += p*value*value
    assert abs(mass-1) < 1e-12
    return dict(n=n, extra_training_draws=1, mean=mean, bias=mean-sum(F),
                mse=max(0., second-2*sum(F)*mean+sum(F)**2))


if __name__ == "__main__":
    print(json.dumps(dict(reuse=[experiment(n, adaptive) for adaptive in (False, True)
                                 for n in (1, 8, 32)],
                          independent=[independent_training(n) for n in (1, 8, 32)]), indent=2))
