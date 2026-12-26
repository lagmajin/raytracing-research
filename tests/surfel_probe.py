import importlib.util
from pathlib import Path
import sys
spec=importlib.util.spec_from_file_location('surfel_probe',Path(__file__).resolve().parents[1]/'experiments/game/surfel_probe.py')
module=importlib.util.module_from_spec(spec); sys.modules[spec.name]=module; spec.loader.exec_module(module)
mixed,separated,reference,history,_,_=module.experiment()
assert abs(mixed-.75)<1e-12 and separated==1
assert reference[2]==1 and history[2]==.25 and reference[6]==0 and history[6]>0
opposite=module.Surfel(0.,-1,2,0.)
assert module.interpolate(opposite,[module.Surfel(0.,1,1,1.)]) is None
