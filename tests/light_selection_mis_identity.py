"""Check the per-emitter MIS identity used by the Vulkan transport path.

This finite sum isolates light-selection probabilities from point densities.
It is a mathematical unit test, not a rendered-image comparison.
"""
from math import isclose


def power(a, b):
    return a*a / (a*a+b*b)


def evaluate(q, light_density, bsdf_density, contributions, light_samples=1, bsdf_samples=1):
    # The renderer forms MIS weights per emitter before roulette-selecting
    # one NEE term, then multiplies the selected term by 1/q.
    light = sum(qi * (ci * power(light_samples * pl, bsdf_samples * pb) / qi)
                for qi, pl, pb, ci in zip(q, light_density, bsdf_density, contributions))
    bsdf = sum(ci * power(bsdf_samples * pb, light_samples * pl)
               for pl, pb, ci in zip(light_density, bsdf_density, contributions))
    return light + bsdf


for q in ((.25, .25, .25, .25), (.85, .07, .04, .04),
          (.0001, .0999, .4, .5)):
    assert isclose(sum(q), 1.) and all(x > 0 for x in q)
    for light_density, bsdf_density in (
        ((.1, .2, 1., 4.), (2., .3, .02, .5)),
        ((1., 1., 1., 1.), (1., 1., 1., 1.)),
    ):
        contribution = (.2, .7, .04, 3.)
        for light_samples in (1, 4, 8):
            for bsdf_samples in (1, 4, 16):
                assert isclose(evaluate(q, light_density, bsdf_density, contribution,
                                        light_samples, bsdf_samples),
                               sum(contribution), rel_tol=1e-12)
