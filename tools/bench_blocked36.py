"""Hold out foreground screens to decouple projected and visible coverage."""
from bench_light36 import scene,root,run
from bench_grid36 import grid
from summarize_light36 import summarize
from bench_coverage36 import hard

def blocked(name,width):
    folder=root/name
    folder.mkdir(exist_ok=True)
    path=folder/"screen.rt"
    path.write_text(scene.read_text().rstrip()+"\nmaterial screen diffuse 0 0 0\n"+
                    f"quad screen -3.6 1.75 3.6  {width} 0 0  0 1.65 0\n")
    base=grid+hard+" --terminal-nee"
    methods={"none":base,"blind":base+" --emitter-cv","guard":base+" --guard-cv"}
    run(name,methods,(521,613,719,823),path=path,folder=folder)
    summarize(name,folder)
if __name__=="__main__":
    blocked("half",3.6)
    blocked("hidden",7.2)
