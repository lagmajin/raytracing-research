"""Produce a local full-resolution wipe and a portable machine-readable record."""
from pathlib import Path
from PIL import Image
import json
import numpy as np

root=Path('out/transport')
runs=[json.loads(l) for l in Path('out/gifinal.log').read_text().splitlines()]
assert len(runs)==16
summary=[]
for room in ['bathroom','kitchen']:
    for api in ['dxr','vulkan']:
        for state in ['static','motion']:
            for mode in ['base','gi']:
                samples=[r[state] for r in runs if (r['api'],r['room'],r['mode'])==(api,room,mode)]
                assert len(samples)==2
                gpu,wall=np.mean([r['ms'][:2] for r in samples],axis=0)
                row=dict(room=room,api=api,state=state,mode=mode,ms=gpu,gpu_fps=1000/gpu,
                         wall_fps=1000/wall,mse=float(np.mean([s['mse'] for s in samples])),
                         top100=float(np.mean([s['top100'] for s in samples])))
                summary.append(row)
                with Image.open(root/f'{room}-{api}-{mode}-{state}.png') as image:
                    assert image.size==(1920,1080)
                    image.verify()
                print(room,api,state,mode,*[round(row[k],4) for k in ['ms','gpu_fps','wall_fps','mse','top100']])

Path('docs/measurements/live-indirect.json').write_text(json.dumps(dict(device='RTX 4070 Ti',
    width=1920,height=1080,runs=runs,summary=summary),indent=2)+'\n')
(root/'compare.html').write_text("""<!doctype html><html lang="ja"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>間接光の比較</title>
<style>
body{background:#13161a;color:#f1f2f3;font:16px system-ui;margin:2vh 3vw}
header,footer{display:flex;gap:1em;align-items:center;flex-wrap:wrap;margin:1em 0}
select,button,a{color:#eef;background:#292f38;padding:.45em .85em;font:inherit;border:none;border-radius:5px}
input{flex:1;min-width:90px} main{position:relative;width:100%;aspect-ratio:16/9}
img{position:absolute;width:100%;inset:0} i{position:absolute;width:2px;background:#eee;top:0;bottom:0}
p{font-variant-numeric:tabular-nums}small{color:#abc}
</style>
<header><strong>1920 × 1080</strong>
<select id="room"><option value="bathroom">Bathroom</option><option value="kitchen">Kitchen</option></select>
<select id="api"><option value="vulkan">Vulkan</option><option value="dxr">DXR</option></select>
<select id="pose"><option value="static">静止</option><option value="motion">移動直後</option></select>
<button id="zoom">等倍表示</button></header>
<main id="stage"><img id="after" alt="変更版"><img id="before" alt="基準"><i id="line"></i></main>
<footer><a id="left">基準 PNG</a><input id="wipe" type="range" aria-label="比較位置" value="50"><a id="right">変更版 PNG</a></footer>
<p id="stats"></p><small>左右の画像は同じ露出。静止時は33回目、移動直後は58回目の出力。時間は画像保存を除いたGPU中央値の2走行平均。</small>
<script>
const [room,api,pose,before,after,left,right,stats,wipe,line,stage,zoom]=
 'room api pose before after left right stats wipe line stage zoom'.split(' ').map(n=>document.getElementById(n));
const data="""+json.dumps(summary)+""";
function show(){
 const r=room.value,a=api.value,s=pose.value;
 before.src=left.href=r+'-'+a+'-base-'+s+'.png';
 after.src=right.href=r+'-'+a+'-gi-'+s+'.png';
 stats.innerText=data.filter(v=>v.room==r&&v.api==a&&v.state==s).map(v=>
 (v.mode=='base'?'基準':'変更版')+'　'+v.ms.toFixed(2)+' ms　'+v.gpu_fps.toFixed(1)+' GPU fps　MSE '+v.mse.toPrecision(4)).join('　　 ');
}
function split(){before.style.clipPath='inset(0 '+(100-wipe.value)+'% 0 0)';line.style.left=wipe.value+'%'}
room.onchange=api.onchange=pose.onchange=show;wipe.oninput=split;
zoom.onclick=()=>{stage.style.width=stage.style.width?'':'1920px';zoom.innerText=stage.style.width?'全体表示':'等倍表示'};
show();split();
</script></html>""",encoding='utf8')
