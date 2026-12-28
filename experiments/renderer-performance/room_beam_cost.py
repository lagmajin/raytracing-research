"""Post-hoc two-order sensitivity, not an anytime speedup test."""
from pathlib import Path
import json
import math
from statistics import mean


def review(r):
    a,b=r['reference_ms'],r['candidate_ms']
    assert len(a)==len(b)>0 and all(math.isfinite(x) and x>0 for x in a+b)
    delta=[x-y for x,y in zip(a,b)]
    gain=mean(delta)
    # If each realized comparison also had an unseen opposite order, the
    # two-order mean gain is (gain + unseen)/2. No bound on unseen is assumed.
    out=dict(full_mean=mean(a),beam_mean=mean(b),gain_ms=gain,
             opposite_order_tie_ms=-gain,paired_wins=sum(d>0 for d in delta),
             pairs=len(delta),build_only_frames=math.ceil(r['build_ms']/gain) if gain>0 else None,
             six_view_extra_ms=r['build_ms']-6*gain)
    if 'reference_first' in r:
        order=r['reference_first']
        assert len(order)==len(delta)
        out['mean_gain_by_reference_first']=[mean(d for d,o in zip(delta,order) if o==flag)
                                             for flag in [0,1]]
    return out


if __name__=='__main__':
    root=Path('docs/measurements')
    data={}
    for profile in ('dxr','vulkan','vulkan-host'):
        rows=json.loads((root/f'room-beam-{profile}.json').read_text())
        data[profile]={room:review(row) for room,row in rows.items()}
        for room,r in data[profile].items():
            print(profile,room,round(r['full_mean'],4),round(r['beam_mean'],4),
                  r['build_only_frames'],r.get('mean_gain_by_reference_first'))
    (root/'room-beam-cost.json').write_text(json.dumps(data,indent=2)+'\n',newline='\n')
