import importlib.util
from pathlib import Path

spec=importlib.util.spec_from_file_location('hit_update_probe',Path(__file__).resolve().parents[1]/'experiments/game/hit_update_probe.py')
module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)

for seed in (0,1,2,3,4):
    exact=module.simulate('all',seed)
    round_robin=module.simulate('round',seed)
    hit_based=module.simulate('hits',seed)
    assert exact['stale_hits']==0
    assert round_robin['updates']<exact['updates'] and hit_based['updates']<exact['updates']
    assert hit_based['stale_hits']>0  # includes at least one-frame delayed newly visible object
    assert exact['visible_hits']==round_robin['visible_hits']==hit_based['visible_hits']
