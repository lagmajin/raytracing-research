"""Compare on-the-fly and cached proposals, with identical sampling budgets."""
from bench_light36 import run,qmc,rr,shadow
grid=qmc.replace("power","grid")
if __name__=="__main__":
    methods={"power":qmc,"grid":grid,"spatial":qmc.replace("power","spatial"),
             "powerRR":qmc+rr+shadow,"gridRR":grid+rr+shadow,"gridHard":grid+rr+" --shadow-roulette .1"}
    run("grid",methods,(71,153,281,409))
