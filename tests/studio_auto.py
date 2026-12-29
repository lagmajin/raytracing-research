"""Queue selection and quality guard, no GPU required."""
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"experiments/renderer-performance"))
import studio_auto as studio


def check(directory):
    ticks=[0.]
    def delay(value): ticks[0]+=value
    data=iter([99,90,35])
    waited,busy=studio.schedule(3,lambda:next(data),lambda:ticks[0],delay)
    assert busy==35 and 0<waited<3
    assert studio.schedule(.5,lambda:100,lambda:ticks[0],delay)[0]==.5
    readings=iter([12,38,20,14,10])
    _,busy=studio.schedule(6,lambda:next(readings),lambda:ticks[0],delay,limit=35,consecutive=3)
    assert busy==10
    times = {"wave":[100,100], "global":[80,85], "stream":[70,110]}
    assert studio.choose(times) == "global"
    times["global"][1] = 98
    assert studio.choose(times) == "wave"
    times["stream"][1] = 75
    assert studio.choose(times) == "stream"
    calls = []

    def draw(api, scene, target, mode, spp):
        calls.append(mode)
        target.write_text(mode)
        target.with_suffix(".png").write_text(mode)
        return {"wave":100,"global":80,"stream":60}[mode], np.full(
            (2,2,3), 2. if mode=="stream" else 1., dtype=np.float32)

    with patch.object(studio,"out",directory), patch.object(studio,"draw",draw), patch.object(
            studio,"profile",return_value=directory/"profile.json"):
        target = directory/"test.pfm"
        args = ("dxr",directory/"test.rt",target)
        assert studio.render(*args)["winner"] == "global"
        assert target.read_text() == "global" and len(calls)==6
        assert studio.render(*args)["hit"] and calls[6:]==["global"]


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp))
    print("queue crossover, image rejection and cache hit OK")
