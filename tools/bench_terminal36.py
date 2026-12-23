from bench_coverage36 import cv,grid,hard,run
main=grid+cv
joint=main+hard
terminal=" --terminal-nee"
early=joint.replace("--rr-depth 2","--rr-depth 1")+terminal
variants={"gridCV":main,"joint":joint,"terminal":joint+terminal,
          "early":early,"first":early.replace("--path-sobol","--path-mode first"),
          "select":early.replace("--path-sobol","--path-mode select"),
          "aggressive":early.replace("0.1","0.3")}
if __name__=="__main__":
    run("terminal",variants,(71,153,281,409))
