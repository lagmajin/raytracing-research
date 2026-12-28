"""Build the full-HD wipe gallery and tabulate warmed runs."""
import json
from pathlib import Path
from zipfile import ZipFile
import numpy as np
from PIL import Image,ImageDraw

import sys
paired='--paired' in sys.argv
lean='--lean' in sys.argv
folder=Path('out/transport')/('paired' if paired else 'lean' if lean else 'motion')
def read(name):
    data=[json.loads(line) for line in Path('out/'+name+'.log').read_text().splitlines()]
    assert len(data)==(8 if paired else 16)
    return data


def select(data,key):
    rows=[item for item in data if tuple(item[k] for k in ('api','room','mode'))==key]
    assert len(rows)==2
    return rows


def main():
    quality=read('pgi' if paired else 'lgi' if lean else 'mgi')
    perf=read('ptime' if paired else 'ltime' if lean else 'mtime')
    stats=[]
    for api in (('vulkan',) if paired else ('dxr','vulkan')):
        for room in ('kitchen','bathroom'):
            for mode in ('previous','moving'):
                key=api,room,mode
                row=dict(api=api,room=room,mode=mode)
                q=select(quality,key)
                for state in ('static','mid','return'):
                    row[state]={field:np.mean([r[state][field] for r in q]) for field in q[0][state]}
                for state,count in [('static_ms',32),('motion_ms',96),('rotation_ms',32)]:
                    samples=np.array([r[state] for r in select(perf,key)])
                    assert samples.shape[:2]==(2,count) and np.all(np.isfinite(samples))
                    ms=samples.reshape(-1,samples.shape[-1])
                    gpu=ms[:,0]
                    row[state]=dict(median=float(np.median(gpu)),p95=float(np.percentile(gpu,95)),
                                    mean=float(gpu.mean()),gpu_fps=1000/gpu.mean(),
                                    wall_fps=1000/ms[:,1].mean(),within5=float(np.mean(gpu<=5)),
                                    run_medians=np.median(samples[:,:,0],axis=1).tolist())
                stats.append(row)
                print(*key,*(round(row['motion_ms'][k],3) for k in ('median','p95','gpu_fps','wall_fps','within5')),
                      'error',*(round(row[k]['mse'],5) for k in ('static','mid','return')))
    (Path('docs/measurements')/('paired-gi.json' if paired else 'lean-gi.json' if lean else 'moving-gi.json')).write_text(json.dumps(dict(device='RTX 4070 Ti',
        size=[1920,1080],stats=stats,quality=quality,timings=perf),separators=(',',':'))+'\n')
    if paired:
        return
    sheet=Image.new('RGB',(1200,4*370),'#161b20')
    draw=ImageDraw.Draw(sheet)
    for y,(api,room) in enumerate([('dxr','kitchen'),('vulkan','kitchen'),('dxr','bathroom'),('vulkan','bathroom')]):
        for x,mode in enumerate(('previous','moving')):
            with Image.open(folder/f'{api}-{room}-{mode}-mid.png') as im:
                sheet.paste(im.resize((600,338),Image.Resampling.LANCZOS),(600*x,370*y+30))
            draw.text((600*x+12,370*y+8),f'{room.title()}   /   {api.upper()}   /   {("LEAN" if x else "MOTION") if lean else mode.upper()} GI',fill='white')
    sheet.save(folder/'preview.png')
    html="""<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>移動中の間接光比較</title><style>
body{background:#171b22;color:#eef;font:16px system-ui;margin:2vh 3vw}
select,a,button{color:#fff;background:#344051;padding:.4em .8em;border:none;font:inherit;border-radius:4px}
header,footer{display:flex;gap:1em;align-items:center;flex-wrap:wrap;margin:1em 0}
main{position:relative;width:100%;aspect-ratio:16/9}img{position:absolute;width:100%;inset:0}
i{position:absolute;width:2px;background:white;top:0;bottom:0}input{flex:1}p{font-variant-numeric:tabular-nums}
</style><header><strong>Full HD</strong><select id="scene"><option>kitchen</option><option>bathroom</option></select>
<select id="backend"><option>dxr</option><option>vulkan</option></select>
<select id="pose"><option value="mid">移動中</option><option value="return">復帰直後</option><option value="static">静止</option></select>
<button id="zoom">等倍表示</button></header>
<main id="stage"><img id="newer" alt="新方式"><img id="older" alt="旧方式"><i id="line"></i></main>
<footer><a id="oldFile">従来 PNG</a><input id="split" type="range" value="50" aria-label="表示境界"><a id="newFile">移動時再利用 PNG</a></footer>
<p id="caption"></p><script>
const rows="""+json.dumps(stats)+""";
const [scene,backend,pose,older,newer,oldFile,newFile,split,line,stage,zoom,caption]=
'scene backend pose older newer oldFile newFile split line stage zoom caption'.split(' ').map(id=>document.getElementById(id));
function setScene(){
 const key=backend.value+'-'+scene.value+'-',tail='-'+pose.value+'.png';
 older.src=oldFile.href=key+'previous'+tail;
 newer.src=newFile.href=key+'moving'+tail;
 caption.innerText=rows.filter(r=>r.api==backend.value&&r.room==scene.value).map(r=>
 (r.mode=='previous'?'従来':'新方式')+'　MSE '+r[pose.value].mse.toPrecision(4)+'　横移動時 '+r.motion_ms.gpu_fps.toFixed(1)+' GPU fps').join('　　 ');
}
function wipe(){older.style.clipPath='inset(0 '+(100-split.value)+'% 0 0)';line.style.left=split.value+'%'}
scene.onchange=backend.onchange=pose.onchange=setScene;split.oninput=wipe;
zoom.onclick=()=>{stage.style.width=stage.style.width?'':'1920px';zoom.innerText=stage.style.width?'全体表示':'等倍表示'};
setScene();wipe()</script></html>"""
    if lean:
        html=html.replace('移動時再利用','軽量版').replace('新方式','軽量版')
    (folder/'compare.html').write_text(html,encoding='utf8')
    with ZipFile(folder/'motion-fullhd.zip','w') as z:
        z.write(folder/'compare.html','compare.html')
        for r in stats:
            for state in ['static','mid','return']:
                f=folder/f"{r['api']}-{r['room']}-{r['mode']}-{state}.png"
                with Image.open(f) as im:
                    assert im.size==(1920,1080)
                    im.verify()
                z.write(f,f.name)


if __name__=='__main__':
    main()
