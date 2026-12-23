"""Build a standalone viewer from the first seed of each recorded experiment."""
import base64,json
from pathlib import Path
import numpy as np

root=Path("out/light36")
def pack(x):
    assert np.isfinite(x).all()
    return base64.b64encode(np.asarray(x,dtype="<f4").tobytes()).decode("ascii")

def load(tag,labels):
    base=root if tag in ("curve","twelve","digit","strata") else root/("shift" if tag=="holdout" else tag)
    if tag in ("verify256","confirm"):
        base=root/("baffle" if tag=="verify256" else "shift")
    split=tag in ("baffle","strata","verify256","confirm")
    rows=[r for part in (("cpu","gpu") if split else ("",)) for r in json.loads((base/(tag+part+".json")).read_text())]
    seed=rows[0]["seed"]
    prefix="mi-1024-" if tag in ("shift","holdout","baffle","verify256","confirm") else "mi-"
    ref=np.mean([np.load(base/f"{prefix}{s}.npy").astype(float) for s in (632,914)],axis=0)
    data={}
    for name in labels:
        data[name]={}
        for device in ("cpu","gpu"):
            if not any(r["method"]==name and r["device"]==device for r in rows):
                continue
            stem=tag+device if split else tag
            x=np.load(base/f"{stem}-{device}-{name}-{seed}.npy")
            row=next(r for r in rows if (r["method"],r["seed"],r["device"])==(name,seed,device))
            err=np.linalg.norm(x-ref)/np.linalg.norm(ref)
            np.testing.assert_allclose(err,row["l2"],rtol=1e-6)
            y=(len(x)+2)//3
            lower=float(np.linalg.norm(x[y:]-ref[y:])/np.linalg.norm(ref[y:]))
            data[name][device]=dict(img=pack(x),err=float(err),lower=lower,ms=float(np.median(row["ms"])),
                                    spp=row["spp"],shadow=row["shadow"],bounce=row["bounce"])
    return dict(n=len(ref),seed=seed,ref=pack(ref),data=data,labels=labels,
                samples=2048 if tag in ("shift","holdout","baffle","verify256","confirm") else 8192)
normal={"baseline":"光束比例 16","rr4":"複合 4","rr8":"複合 8","rr16":"複合 16","cv16":"格子＋被覆補正 16"}
blocked={"none":"補正なし","blind":"無条件補正","guard":"遮蔽確認あり"}
sets={}
if (root/"curve.json").exists():
    sets["標準"]=load("curve",{"baseline":"光束比例 16","cv8":"格子＋被覆補正 8",**normal,"short":"複合 select 16"})
if (root/"shift/shift.json").exists():
    sets["視点移動"]=load("shift",normal)
for tag,label in (("half","半分遮蔽"),("hidden","全遮蔽")):
    if (root/tag/f"{tag}.json").exists():
        sets[label]=load(tag,blocked)
if (root/"twelve.json").exists():
    sets["12 spp"]=load("twelve",{"rr12":"全次元","select12":"光源選択","light12":"光源とUV"})
variants={"cv":"均一 CV","p3Shift":"深度3・短いシフト","shift":"短いシフト＋終端","rr":"従来 RR","p2Joint":"深度2＋影間引き"}
new={}
if (root/"baffle/verify256gpu-pairs.json").exists():
    new["再検証 256²"]=load("verify256",{"base":"均一 CV 8","trial":"深度3・10 spp＋空区間"})
if (root/"shift/confirmgpu-pairs.json").exists():
    new["再検証 128²"]=load("confirm",{"base":"均一 CV 8","trial":"CPU 深度3・10 / GPU 深度2・12"})
if (root/"baffle/bafflegpu-summary.json").exists():
    new["遮蔽板と鏡面 256²"]=load("baffle",{**variants,"lane2":"深度3・2分担","lane4":"深度3・4分担","cv4lane":"均一 CV・4分担"})
if (root/"shift/holdout-summary.json").exists():
    new["視点変更 128²"]=load("holdout",{**variants,"power16":"光束比例 16","p3x12":"深度3・12 spp","p2x12":"深度2＋影・12 spp"})
if (root/"digit-summary.json").exists():
    new["深度別の標本配分 64²"]=load("digit",{**variants,"p2Shift":"深度2・短いシフト","p3Joint":"深度3＋影間引き"})
if (root/"stratagpu-summary.json").exists():
    new["影レイ削減 64²"]=load("strata",{"cv":"均一 CV","p3":"深度3","clear":"空区間判定","s10":"層化 0.10","s20":"層化 0.20","s35":"層化 0.35","s10L":"層化 0.10・4分担","clearL":"空区間判定・4分担"})
sets={**new,**sets}
if not sets:
    raise SystemExit("Run tools/bench_holdout36.py or tools/bench_baffle36.py first.")
page="""<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>36灯の光輸送比較</title>
<style>
*{box-sizing:border-box}body{background:#101620;color:#edf1f7;font:15px/1.6 system-ui;margin:0 auto;padding:4vw;max-width:1450px}
h1{font-size:clamp(23px,3vw,38px);letter-spacing:.03em;margin:.25em 0 .6em}
small,footer{color:#a5b4c8}strong{color:#73e6c8;letter-spacing:.1em;font-size:12px}
header{display:flex;gap:14px;align-items:center;flex-wrap:wrap}
select,input{font:inherit;color:inherit;background:#202d40;padding:.5em;border:1px solid #455776;border-radius:6px;accent-color:#73e6c8}
label{display:grid;gap:5px;font-size:14px}article{display:grid;grid-template-columns:repeat(3,1fr);gap:16px;margin:2em 0}
canvas{width:100%;aspect-ratio:1;image-rendering:pixelated;background:#000;display:block}
section{min-width:0}b{font-size:17px;display:block;margin:8px 0}output{display:block;color:#9cd9ff;font-variant-numeric:tabular-nums}
footer{font-size:13px;border-top:1px solid #364358;padding-top:1.4em}
@media(max-width:800px){article{grid-template-columns:1fr}canvas{max-width:480px}}
</style>
<strong>LIGHT TRANSPORT / 36</strong><h1>間接レイ・影レイと画素誤差</h1>
<header><label>条件<select id="scene"></select></label><label>実装<select id="device"><option value="gpu">RTX 4070 Ti · DXR</option><option value="cpu">i7-13700KF · CPU</option></select></label>
<label>方式 A<select id="a"></select></label><label>方式 B<select id="b"></select></label>
<label>表示<select id="mode"><option>放射輝度</option><option>絶対誤差</option></select></label>
<label>表示倍率 <span id="scale"></span><input type="range" min="-4" max="6" step=".5" value="0" id="exposure"></label></header>
<article id="cards"></article><footer id="note"></footer>
<script>
const sets=PAYLOAD;
const el=id=>document.getElementById(id);
function options(id,obj){el(id).replaceChildren(...Object.entries(obj).map(([v,t])=>new Option(t,v)))}
options('scene',Object.fromEntries(Object.keys(sets).map(x=>[x,x])));
function floats(s){return new Float32Array(Uint8Array.from(atob(s),c=>c.charCodeAt(0)).buffer)}
function reset(){
 const s=sets[el('scene').value], d=el('device').value;
 const labels=Object.fromEntries(Object.entries(s.labels).filter(([k])=>s.data[k][d]));
 options('a',labels);options('b',labels);
 el('a').selectedIndex=s.labels.blind?1:0;el('b').selectedIndex=s.labels.blind?2:1;draw()
}
function draw(){
 const s=sets[el('scene').value],ref=floats(s.ref),d=el('device').value,e=el('mode').selectedIndex;
 const gain=2**Number(el('exposure').value);el('scale').textContent=gain.toFixed(2)+'×';
 el('cards').replaceChildren();
 for(const id of ['ref','a','b']){
  const key=id==='ref'?null:el(id).value, row=key?s.data[key][d]:null;
  const x=row?floats(row.img):ref, card=document.createElement('section');
  const canvas=document.createElement('canvas');canvas.width=canvas.height=s.n;
  const ctx=canvas.getContext('2d'), pix=ctx.createImageData(s.n,s.n);
  for(let i=0;i<x.length/3;i++){
   for(let c=0;c<3;c++){
    const k=i*3+c, value=gain*(e&&row?Math.abs(x[k]-ref[k]):Math.max(0,x[k]));
    pix.data[i*4+c]=255*Math.pow(value/(1+value),1/2.2);
   }
   pix.data[i*4+3]=255
  }
  ctx.putImageData(pix,0,0);card.append(canvas);
  const title=document.createElement('b');title.textContent=key?id.toUpperCase()+' · '+s.labels[key]:'Mitsuba 3 · '+s.samples+' spp';card.append(title);
  const detail=document.createElement('output');
  detail.textContent=row?row.spp+' spp · '+row.ms.toFixed(4)+' ms · 相対 L2 '+(100*row.err).toFixed(2)+'%':'scalar_rgb · 独立2枚の平均';
  card.append(detail);const sub=document.createElement('small');
  sub.textContent=row?'下側 L2 '+(100*row.lower).toFixed(2)+'% · 間接 '+row.bounce.toLocaleString()+' 本 / 影 '+row.shadow.toLocaleString()+' 本':s.n+' × '+s.n+' · 深さ 6';
  card.append(sub);el('cards').append(card)
 }
 el('note').textContent='各試験の先頭 seed '+s.seed+' の実測。時間は CPU 描画5回または GPU dispatch 21回の中央値。起動と事前準備は除外。誤差は線形 RGB で評価。下側は上から1/3を切り上げて除外した領域。表示だけに x/(1+x) とガンマ補正を適用し、負値は黒にした。絶対誤差では A・B のみ参照との差を表示する。'
}
el('scene').onchange=reset;el('device').onchange=reset;for(const id of ['a','b','mode','exposure'])el(id).oninput=draw;
reset()
</script></html>"""
(root/"compare.html").write_text(page.replace("PAYLOAD",json.dumps(sets,ensure_ascii=False)),encoding="utf8")
