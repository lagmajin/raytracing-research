"""Produce a self-contained comparison from committed measurements, without raw images."""
from pathlib import Path
from statistics import mean,median
import json

root=Path(__file__).resolve().parents[1]
measure=root/"docs/measurements"
labels={0:"一律",12:"履歴",19:"中心＋4近傍",20:"中心＋8近傍",21:"層化4点",22:"対角2点",
        23:"格子1点",24:"格子2点",25:"格子を移動",26:"格子＋軸延長",27:"十字45点",
        28:"せん断＋十字",29:"正方形81点",30:"回転＋十字",31:"4点＋正方形"}

def screen(file):
    groups={}
    for row in json.loads((measure/"mirror-filter"/(file+".json")).read_text()):
        cpu="engine" in row
        m=row["neighbors"] if cpu else row["mode"]
        if cpu:
            m={4:19,8:20}.get(m,m)
        name=f"{m} {labels[m]} · {row.get('spp',4)} spp"
        if row.get("passes"):
            kind=row["passes"]
            label={1:"5×5",2:"縦横",3:"局所ラプラス",4:"局所ガウス",5:"共有ラプラス",6:"縦横ラプラス"}[kind]
            name+=" ＋"+label+(" σ" if kind<=2 else " k")+str(row["sigma"])
        key=(row.get("engine","GPU"),name)
        groups.setdefault(key,[]).append(row)
    result=[]
    for (engine,name),g in groups.items():
        def avg(k): return mean(r[k] for r in g)
        cpu=engine!="GPU"
        if cpu:
            t=median(median(r["ms"]) for r in g)
            wall=t
            samples=avg("primary")/(448**2)
        else:
            t=median(r["gpu"] for r in g)
            wall=median(r["wall"] for r in g)
            samples=avg("samples") if "samples" in g[0] else g[0].get("spp",4)
        result.append(dict(engine=engine,name=name,n=len(g),gpu=t,wall=wall,
                samples=samples,mse=avg("mse")*1e4,delta=None if cpu else avg("temporal")*1e4))
    return result

def strips(file):
    groups={}
    for r in json.loads((measure/"mirror-strips"/(file+".json")).read_text()):
        if "a" in r:
            label=f"法線 ({r['a']}, {r['b']})"
        elif "width" in r:
            label=f"幅 1/{round(1/r['width'])}"
        else:
            label="右上がり" if r["sign"]==1 else "右下がり"
        groups.setdefault((label,r["mode"]),[]).append(r)
    return [dict(label=k,name=f"{m} {labels[m]}",flux=mean(r["flux"] for r in g),
        empty=mean(r["empty"] for r in g),mse=1e4*mean(r["mse"] for r in g))
        for (k,m),g in sorted(groups.items())]

if __name__=="__main__":
    sets={}
    for f,label in [("four","斜線4点"),("shear","斜線対策"),("lattice","格子配置"),("pilot","境界判定"),
                    ("confirm","フィルタ"),("local-gpu","192² 局所分散"),("local-axes","192² 縦横比較"),("lattice-cpu-8","CPU 格子"),("pilot-cpu-8","CPU 境界")]:
        if (measure/"mirror-filter"/(f+".json")).exists():
            sets[label]=screen(f)
    lines={}
    for f in ("strips","strips-shear","diagonal","diagonal-four","angles","unseen"):
        if (measure/"mirror-strips"/(f+".json")).exists():
            lines[f]=strips(f)
    data=json.dumps([sets,lines],ensure_ascii=False,allow_nan=False)
    text=Path(__file__).with_suffix(".html").read_text(encoding="utf8")
    out=root/"out/reflection/mirror-report.html"
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(text.replace("/*DATA*/",data),encoding="utf8")
    print(out,len(sets),len(lines))
