"""Build a standalone Japanese comparison from checked-in measurements."""
from pathlib import Path
from html import escape
import json
from statistics import median

source=Path("docs/measurements/embree/workers")
out=Path("out/embree/report.html")
out.parent.mkdir(exist_ok=True,parents=True)
def load(name):
    return json.loads((source/(name+".json")).read_text())

def cells(row,tag="td"):
    return "<tr>"+"".join(f"<{tag}>{x}</{tag}>" for x in row)+"</tr>"

def table(header,rows):
    return '<div class="scroll"><table><thead>'+cells(header,"th")+'</thead><tbody>'+''.join(cells(r) for r in rows)+'</tbody></table></div>'

def cpu(name):
    data=load(name)
    times={(r["workers"],r["engine"],r["seed"]):median(r["ms"]) for r in data}
    seeds=sorted({r["seed"] for r in data})
    workers=sorted({r["workers"] for r in data})
    assert len(seeds)==8 and len(times)==len(data)==len(seeds)*len(workers)*2
    summary=[]
    details=[]
    for n in workers:
        pairs=[(times[n,"bvh8",s],times[n,"pad",s]) for s in seeds]
        ratios=[a/b for a,b in pairs]
        ratio=median(ratios)
        def pct(v):
            return min(100,max(0,50+(v-1)*65))
        marks=''.join(f'<i style="left:{pct(v):.3f}%;top:{i%4*5+2}px" title="seed {s}  {v:.3f}倍"></i>'
            for i,(s,v) in enumerate(zip(seeds,ratios)))
        plot=f'<div class="bar">{marks}<b style="left:{pct(ratio):.3f}%"></b></div>'
        summary.append([n,*(f"{median(v):.3f}" for v in zip(*pairs)),plot,
                       f"{ratio:.3f}×",f"{sum(v>1 for v in ratios)} / 8"])
        details.append([n,*(f"{v:.3f}" for v in ratios)])
    return table(["スレッド","独自 ms","Embree ms","左が独自優位　｜　右がEmbree優位","速度比","Embree勝数"],summary)+(
        "<details><summary>seedごとの速度比</summary>"+table(["スレッド",*seeds],details)+"</details>")

def gpu(holdout=False,ablation=False):
    data=load("ablation" if ablation else "holdout" if holdout else "reinvest")
    rows=[]
    modes=[("base8","基準 8"),("lane8","4レーン 8"),("combined8","併用 8"),
           ("combined12","併用 12"),("combined16","併用 16")]
    if holdout:
        modes=[modes[0],("two10","併用 2レーン 10"),("combined10","併用 4レーン 10"),modes[3]]
    if ablation:
        modes=[("lane10","2レーン 10"),("two10","併用 2レーン 10")]
    for key,label in modes:
        group=sorted((r for r in data if r["method"]==key),key=lambda r:r["seed"])
        assert len(group)==(24 if holdout else 8)
        per_seed=[(median(a),median(b),r["mse"]) for r in group for a,b in [zip(*r["ms"])]]
        if not rows:
            ref=per_seed
        wins=[sum(p[i]<q[i] and p[2]<q[2] for p,q in zip(per_seed,ref)) for i in (0,1)]
        rows.append([label,*(f"{median(v):.3f}" for v in list(zip(*per_seed))[:2]),
                     f'{100*sum(r["l2"] for r in group)/len(group):.3f}%',
                     *(f"{w} / {len(group)}" if rows else "—" for w in wins)])
    return table(["方式・spp","GPU ms","同期込 ms","相対L2","GPU・画質両勝","同期込・画質両勝"],rows)

page="""<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>36灯の描画比較</title><style>
*{box-sizing:border-box}body{margin:auto;padding:4vw 3vw 7vw;max-width:1080px;color:#142c37;background:#f5f7f6;font:15px/1.7 system-ui,sans-serif}
h1{font-size:clamp(24px,4vw,38px);margin:5px 0}h2{margin:35px 0 6px}small{color:#01645f;font-weight:700;letter-spacing:.12em}
p{color:#445968;max-width:85ch}input{accent-color:#00756f}label{cursor:pointer;display:inline-block;margin:0 15px 8px 0;padding:4px}
input:checked+label{font-weight:700;border-bottom:3px solid #008274}article{display:none}
#c0:checked~.s0,#c1:checked~.s1,#c2:checked~.s2{display:block}
.scroll{overflow-x:auto;border:1px solid #dae3e3;border-radius:10px;background:white}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;white-space:nowrap}
th{background:#183947;color:white;font-size:13px}td,th{padding:10px 13px;text-align:right}
td:first-child,th:first-child{text-align:left}td{border-bottom:1px solid #e1ece9}tr:hover{background:#e3f3ed}
.bar{position:relative;min-width:215px;height:24px;background:linear-gradient(90deg,#fef1e6 49.7%,#637284 49.7% 50.3%,#e5f5ef 50.3%)}
i,b{position:absolute;transform:translateX(-50%)}i{background:#0c665f;width:6px;height:6px;border-radius:50%}b{height:24px;width:3px;background:#d34d22}
summary{cursor:pointer;color:#00645f;margin:12px 0}</style>
<small>CPU ／ DXR　　36 AREA LIGHTS</small><h1>36灯の描画時間と画質</h1>
<p>方式間で乱数シードを共通化。起動・シーン構築・予熱を除外し、各シード内の中央値をさらに集計。画質はMitsuba 3の1024 spp画像2枚の平均と比較。</p>
<h2>CPU　独自BVH8とEmbree 4.5</h2>
<p>Core i7-13700KF、8 spp、各13回。Embreeは一次・影8本、球の候補半径を拡張、倍精度で再交差。点は各シードの独自時間÷Embree時間、橙線は比の中央値。中央線は等速。表示範囲は0.23〜1.77倍。</p>"""
scenes=[("224-128","10万枚 ／ 128²"),("224-64","10万枚 ／ 64²"),("0-64","平面 ／ 64²")]
for i,(_,title) in enumerate(scenes):
    page+=f'<input type="radio" id="c{i}" name="scene" {"checked" if i==0 else ""}><label for="c{i}">{escape(title)}</label>'
for i,(name,_) in enumerate(scenes):
    page+=f'<article class="s{i}">{cpu(name)}</article>'
page+="""<h2>GPU　短縮時間を追加標本に回す</h2>
<p>RTX 4070 Ti、10万枚、128²、各31回。併用は4レーンと終端NEE、深い経路の半減、光源グリッド調整、デジタルシフト。両勝は同じシードの基準8 sppより時間とMSEがともに小さかった回数。同期込みには読戻しも含む。</p><h3>初回比較　8 seed</h3>"""+gpu()+"""<h3>追加比較　別の24 seed</h3>
<p>初回測定と別の実行。各表の中で共通の基準と比較する。4レーンの8 sppで画質差が丸め誤差だけの場合も、両勝は厳密な不等号で数える。</p>"""+gpu(True)+"""<h3>2レーン・10 sppに固定した比較</h3>
<p>同じ24 seedで再計測。対照も2レーン・10 spp。追加の経路削減と標本配置変更で時間は短くなる一方、MSEは平均1.51%増える。異なる表の時間は直接比較しない。</p>"""+gpu(True,True)+"</html>"
out.write_text(page,encoding="utf-8")
print(out.resolve())
