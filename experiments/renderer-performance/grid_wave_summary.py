from pathlib import Path
import json, statistics, sys

def summarize(rows):
    for scene in ('kitchen','dynamic','moved'):
        group=[r for r in rows if r['scene']==scene]
        if not group: continue
        for family in (('base','radix'),('grid','both','rebuild')):
            hashes={r['sha'] for r in group if r['mode'] in family}
            assert len(hashes)==1,(scene,family,hashes)
        for name in ('base','radix','rebuild','grid','both'):
            a=[r for r in group if r['mode']==name]
            assert len(a)==2 and all(len(r['times'])==8 and r['mib']>0 for r in a)
            def avg(k): return statistics.mean(r[k] for r in a)
            print(f"|{a[0]['api']} {scene}|{name}|{avg('ms'):.4f}|{avg('mse'):.7f}|{avg('mib'):.2f}|")

if __name__=='__main__':
    for file in sys.argv[1:]:
        data=json.loads(Path(file).read_text())
        assert len(data)==30
        summarize(data)
