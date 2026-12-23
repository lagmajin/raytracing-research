"""Follow-up on the exposed non-emitter noise. Reuse curve seeds as diagnostics."""
from bench_curve36 import joint,seeds,run
from summarize_light36 import summarize

if __name__=="__main__":
    run("twelve",{"rr12":joint,"light12":joint.replace("--path-sobol","--path-mode light"),
                  "select12":joint.replace("--path-sobol","--path-mode select")},seeds,spp=12)
    summarize("twelve")
