"""Run the CPU filtering probe with independent seeds and summarize results."""
import argparse
import json
from pathlib import Path
import statistics
import subprocess


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--exe',type=Path,default=Path('build/rt_stochastic_texture_probe.exe'))
    p.add_argument('--trials',type=int,default=20000)
    p.add_argument('--seeds',nargs='+',type=int,default=[2801,2803,2809,2819,2833])
    p.add_argument('--output',type=Path,default=Path('out/game/stochastic-texture.json'))
    a=p.parse_args()
    if len(set(a.seeds))!=len(a.seeds): p.error('seeds must be unique')
    runs=[]
    for seed in a.seeds:
        output=subprocess.check_output([str(a.exe),str(a.trials),str(seed)],text=True)
        runs.append(json.loads(output))
    summaries=[]
    for index,case in enumerate(runs[0]['cases']):
        group=[run['cases'][index] for run in runs]
        samples=[]
        for j,item in enumerate(case['samples']):
            samples.append({'spp':item['spp'],
                'median_bias':statistics.median(c['samples'][j]['bias'] for c in group),
                'median_mse':statistics.median(c['samples'][j]['mse'] for c in group),
                'predicted_mse':item['predicted_mse']})
        summaries.append({'name':case['name'],'reference':case['reference'],
            'prefilter':case['prefilter'],'prefilter_bias':case['prefilter_bias'],
            'independent_maps':case['independent_maps'],'samples':samples})
    data={'kind':'CPU synthetic bilinear footprint; not a GPU benchmark',
          'seeds':a.seeds,'trials_per_seed':a.trials,'runs':runs,'summary':summaries}
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')
    for c in summaries:
        print(c['name'],'truth',round(c['reference'],7),'prefilter bias',round(c['prefilter_bias'],7),
              'MSE 1/64',round(c['samples'][0]['median_mse'],8),round(c['samples'][-1]['median_mse'],8))


if __name__=='__main__': main()
