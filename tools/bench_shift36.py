"""Check transfer to a finer pixel grid and a shifted camera."""
from bench_light36 import run,scene,root
from bench_curve36 import methods,spp
from summarize_light36 import summarize

folder=root/"shift"
folder.mkdir(parents=True,exist_ok=True)
path=folder/"shift.rt"
path.write_text(scene.read_text().replace("size 64 64","size 128 128").replace(
    "camera 0 1.55 6.7","camera 0.75 1.35 6.55"))
selection={k:methods[k] for k in ("baseline","cv16","rr4","rr8","rr16")}
run("shift",selection,(2011,2113,2237,2321),spp=spp,path=path,folder=folder,ref_spp=1024)
summarize("shift",folder)
