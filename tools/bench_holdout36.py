"""Held-out camera, equal-spp and equal-error thresholds."""
from bench_digit36 import methods, run, summarize
from bench_light36 import root, scene, qmc

def validate():
    folder = root/"shift"
    folder.mkdir(exist_ok=True)
    path = folder/"shift.rt"
    path.write_text(scene.read_text().replace("size 64 64","size 128 128").replace(
        "camera 0 1.55 6.7","camera 0.75 1.35 6.55"))
    cases = {k:methods[k] for k in ("cv","rr","shift","p2Shift","p2Joint","p3Shift","p3Joint")}
    cases.update(power16=qmc,p2x12=methods["p2Joint"],p3x12=methods["p3Shift"])
    counts = dict.fromkeys(cases,8)
    counts.update(power16=16,p2x12=12,p3x12=12)
    run("holdout",cases,(5011,5147,5231,5381,5443,5519),spp=counts,path=path,folder=folder,ref_spp=1024)
    summarize("holdout",folder,1024)

if __name__=="__main__":
    validate()
