"""Short digital shifts and depth-stratified path sample counts."""
from bench_fit36 import run, summarize, terminal, prefix, joint, fit
from bench_curve36 import plain

digit = " --digit-shift"
p2 = prefix+"2"+fit
p3 = prefix+"3"+fit
shadow = " --shadow-roulette 0.1"
methods = {"cv":plain,"rr":joint,"p2":p2,"p3":p3,"fit":terminal+fit,
           "shift":terminal+fit+digit, "rrShift":joint+fit+digit,
           "p2Shift":p2+digit,"p3Shift":p3+digit,
           "p2Joint":p2+shadow+digit,"p3Joint":p3+shadow+digit}
seeds=(4013,4093,4201,4327,4441,4561)
if __name__=="__main__":
    run("digit",methods,seeds,spp=8)
    summarize("digit")
