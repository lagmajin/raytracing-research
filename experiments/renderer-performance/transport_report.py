"""Join timings and independent HDR validation, preserving all measurements."""
import json
from pathlib import Path
import sys
import numpy as np


def records(path):
    return [json.loads(x) for x in Path(path).read_text().splitlines() if x.startswith('{')]


def main(folder):
    def read(name):
        return records(folder/(name+'.log'))
    frames=read('tsweep')
    audits=read('taudit')
    hdr={v['image']:v for v in read('tref')}
    tests=read('thold')
    for d in frames+tests:
        api,room,spp,mode,relit=[d[k] for k in ['api','room','spp','mode','relight']]
        path=f'{api}-{room}-{spp}-{mode}-{int(relit)}.pfm'
        d['legacy_mse']=d['mse']
        d.update(hdr[path])
        d['wall_fps']=1000/d['static_ms'][1]
        d['motion_wall_fps']=1000/d['motion_ms'][1]
        if api=='vulkan':
            d['shade_ms']=d['static_ms'][0]-d['static_ms'][2]
        if mode in ('policy','base') and not relit:
            counter=next(c for c in audits if c.get('spp')==spp and c['api']==api and
                         c['room']==room and c['policy']==(mode=='policy'))
            d.update({k:counter[k] for k in ['shadow','bounce']})
    assert len(frames)==56 and len(audits)==40
    report=dict(device='RTX 4070 Ti',size=[1920,1080],frames=frames,holdout=tests,
                history=[d for d in audits if 'haar' in d],allocation=[d for d in read('tbudget') if 'calibration' in d])
    report['matched_samples']=read('tmatch') if (folder/'tmatch.log').exists() else []
    report['quality_matches']=[]
    for base in frames:
        if base['mode']!='base' or base['relight']:
            continue
        possible=[v for v in frames if v['mode']=='policy' and not v['relight'] and
                  v['room']==base['room'] and v['api']==base['api'] and v['mse']<=base['mse']]
        fastest=min(possible,key=lambda v:v['static_ms'][0],default=None)
        report['quality_matches'].append(dict(room=base['room'],api=base['api'],spp=base['spp'],
            candidate=fastest['spp'] if fastest else None,
            speedup=base['static_ms'][0]/fastest['static_ms'][0] if fastest else None))
    for entry in report['allocation']:
        room=entry['calibration']
        n,m=entry['allocation']
        entry['independent_reference_mse']=[hdr[f'vulkan-{room}-{b}-base-0-area{a}-pilot0.pfm']['mse']
                                            for a,b in [(4,4),(n,m)]]
    file=Path('docs/measurements/transport-sweep.json')
    file.write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
    lines=['# 住宅2シーンの常駐描画実測','',
           '[条件・採否](transport-policy.md) と [全測定値](measurements/transport-sweep.json)。表は基準→変更。時間は ms、FPS は GPU 時間の逆数。MSE は独立参照との線形 RGB 誤差。','',
           '|部屋|API|spp|静止 GPU ms|GPU FPS|移動 GPU ms|MSE|影レイ 百万本|継続レイ 百万本|',
           '|---|---|---:|---:|---:|---:|---:|---:|---:|']
    for d in frames:
        if d['mode']!='base' or d['relight']:
            continue
        p=next(x for x in frames if all(x[k]==d[k] for k in ['room','api','spp','relight']) and x['mode']=='policy')
        row=[d['room'],d['api'],str(d['spp'])]
        for field in ['static_ms','fps','motion_ms','mse','shadow','bounce']:
            def fmt(v):
                if field.endswith('_ms'):
                    return f'{v[0]:.2f}'
                if field in ('shadow','bounce'):
                    return f'{v/1e6:.3f}'
                return f'{v:.5g}'
            row.append(fmt(d[field])+'→'+fmt(p[field]))
        lines.append('|'+'|'.join(row)+'|')
    lines+=['','## 1 spp 再測定','',
            '|部屋|API|方式|静止 GPU ms|移動 GPU ms|静止 往復 FPS|移動 往復 FPS|MSE|',
            '|---|---|---|---:|---:|---:|---:|---:|']
    for room in ['bathroom','kitchen']:
        for api in ['dxr','vulkan']:
            for mode in ['base','policy']:
                values=[d for d in tests if (d['room'],d['api'],d['mode'])==(room,api,mode)]
                assert len(values)==2
                a,b=[np.mean([v[k] for v in values],axis=0) for k in ('static_ms','motion_ms')]
                lines.append(f"|{room}|{api}|{mode}|{a[0]:.3f}|{b[0]:.3f}|{1000/a[1]:.2f}|{1000/b[1]:.2f}|{values[0]['mse']:.5g}|")
    lines+=['','## 静止画のMSEが基準以下になる候補','',
            '各API・各部屋で変更版の4段階から該当する最短時間を選択。倍率は基準時間を候補時間で割った値。単一画像の測定で、移動時の画質保証や汎化性能の評価ではない。','',
            '|部屋|API|基準spp|候補spp|比|','|---|---|---:|---:|---:|']
    for q in report['quality_matches']:
        speed='—' if not q['speedup'] else f"{q['speedup']:.3f}"
        lines.append(f"|{q['room']}|{q['api']}|{q['spp']}|{q['candidate'] or '—'}|{speed}|")
    lines+=['','## Vulkan のGPU累積で標本を増やす試験','',
            '2回のサブフレームの合計。基準→候補→候補→基準の平均。平均化と最終転送を含む。上の単一フレームとは標本列が異なる。','',
            '|部屋|合計spp|GPU ms|MSE|時間削減率|MSEが基準以下|','|---|---:|---:|---:|---:|---|']
    batches=report['matched_samples']
    for k in range(0,len(batches),4):
        a,b,c,d=batches[k:k+4]
        assert a['mode']==d['mode']=='base' and b['mode']==c['mode']=='policy'
        old=(a['gpu_ms']+d['gpu_ms'])/2
        new=(b['gpu_ms']+c['gpu_ms'])/2
        lines.append(f"|{a['room']}|{a['spp']}→{b['spp']}|{old:.2f}→{new:.2f}|{a['mse']:.6g}→{b['mse']:.6g}|{100*(1-new/old):.1f}%|{'はい' if b['mse']<=a['mse'] else 'いいえ'}|")
    lines+=['','## 4 spp の組合せ','',
            '|部屋|API|方式|静止 ms|移動 ms|MSE|デバイス MiB|','|---|---|---|---:|---:|---:|---:|']
    for v in frames:
        if v['spp']==4:
            name=v['mode']+(' 半光量' if v['relight'] else '')
            lines.append(f"|{v['room']}|{v['api']}|{name}|{v['static_ms'][0]:.2f}|{v['motion_ms'][0]:.2f}|{v['mse']:.5g}|{v['device_mib']}|")
    Path('docs/transport-sweep.md').write_text('\n'.join(lines)+'\n',encoding='utf8')


if __name__=='__main__':
    main(Path(sys.argv[1]) if len(sys.argv)>1 else Path('out'))
