"""Held-out seeds, including an explicit 4 vs 16 spp comparison."""
from bench_light36 import run,qmc,rr,shadow
from bench_grid36 import grid

cv=" --emitter-cv"
hard=rr+" --shadow-roulette 0.1"
methods={"power":qmc,"grid":grid,"gridRR":grid+hard,
         "powerCV":qmc+cv,"gridCV":grid+cv,"joint":grid+hard+cv,"quarter":grid+hard+cv}
seeds=(521,613,719,823,907,977,1031,1151)
if __name__=="__main__":
    run("coverage",methods,seeds,spp={k:4 if k=="quarter" else 16 for k in methods})
