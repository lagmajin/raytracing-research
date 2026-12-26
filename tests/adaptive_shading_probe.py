import importlib.util
from pathlib import Path
spec=importlib.util.spec_from_file_location('adaptive_shading_probe',Path(__file__).resolve().parents[1]/'experiments/game/adaptive_shading_probe.py')
m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
block=m.evaluate('edge',False); adaptive=m.evaluate('edge',True)
assert block[1]>0 and adaptive[1]==0 and adaptive[0]<m.N
assert m.evaluate('wire',True)[1]>0  # invisible to endpoint-only probe
assert m.evaluate('specular',False)[1]>0
