"""Queue selection and quality guard, no GPU required."""
import json
import time
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"experiments/renderer-performance"))
import studio_auto as studio
import studio_shadow_auto as shadows
from studio_metrics import timing_report


def check(directory):
    base=dict(sha256="a",gpu_ms=400,depth=[100]*4)
    alt=dict(base,gpu_ms=369,depth=[90,99,80,100])
    alt2=dict(base,gpu_ms=387,depth=[95,95,96,101])
    assert shadows.candidate([base,alt,alt2,base])==5
    assert shadows.accept(base,[alt,alt2])
    for bad in (dict(alt,sha256="b"),dict(alt,gpu_ms=501)):
        assert not shadows.candidate([base,alt,bad,base])
        assert not shadows.accept(base,[alt,bad])
    cache=directory/"shadow.json"
    entry=dict(key="a",mode="mask3",flow=True,time=time.time(),sha256="a"*64)
    cache.write_text(json.dumps(entry))
    assert shadows.cached(cache,"a")==entry and shadows.cached(cache,"b") is None
    for change in (dict(time=time.time()-86401),dict(time=time.time()+120),
                   dict(flow="1"),dict(mode="mask16")):
        cache.write_text(json.dumps(dict(entry,**change)))
        assert shadows.cached(cache,"a") is None
    cache.write_text("{")
    assert shadows.cached(cache,"a") is None
    log=directory/"resident.log"
    log.write_text('studio_variants=1,1,1\nstudio_wait_ms=500 frames=3\nstudio_wait_ms=1000 frames=3\nstudio_frames_ms=450,500,520\n'
                   '{"api":"dxr","spp":12,"selector":"tree","gpu_ms":1470,"sha256":"test"}')
    report=timing_report([log],frames=True)
    assert report["median_fence_total_ms"]==1500 and report["median_gpu_total_ms"]==1470
    assert report["median_ms"]==500 and report["p95_ms"]==520 and report["over_500"]==1
    try:
        timing_report([log])
    except ValueError:
        pass
    else:
        raise AssertionError("batch duration counted as one frame")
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
