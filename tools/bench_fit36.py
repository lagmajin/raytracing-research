"""Vary emitter resolution and proxy at matched 8 spp."""
from bench_prefix36 import run, summarize, terminal, prefix, joint, seeds

fit = " --grid-fit"
fine = " --grid-scale 2"
methods = {"base":terminal,"fit":terminal+fit,"fine":terminal+fine,
           "fineFit":terminal+fine+fit,"denseFit":terminal+" --grid-scale 4"+fit,
           "rr":joint,"p2":prefix+"2","p2Fit":prefix+"2"+fit,
           "p2Fine":prefix+"2"+fine+fit,"p3Fit":prefix+"3"+fit}
if __name__=="__main__":
    run("fit",methods,seeds,spp=8)
    summarize("fit")
