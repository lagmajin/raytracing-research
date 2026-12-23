"""Depth-stratified transport with fixed-length camera loops."""
from bench_budget36 import plain, joint, summarize, run

terminal = plain+" --terminal-nee"
prefix = terminal+" --prefix-depth "
methods = {"cv":plain, "rr":joint, "terminal":terminal,
           "p1":prefix+"1", "p2":prefix+"2", "p3":prefix+"3",
           "p2shadow":prefix+"2 --shadow-roulette 0.1",
           "p2rr":joint+" --prefix-depth 2",
           "p1shadow":prefix+"1 --shadow-roulette 0.1"}
seeds = (3011,3119,3217,3323,3433,3539)
if __name__=="__main__":
    run("prefix",methods,seeds,spp=8)
    summarize("prefix")
