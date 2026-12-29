"""Glass-aware 16-bit latent vs RGB codecs at the same camera, UV and LOD."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

from studio_denoise import np, read_pfm, Studio


def render(scene, api, file, mode):
    os.environ.pop("RT_STUDIO_NTC", None)
    if mode != "base":
        os.environ["RT_STUDIO_NTC"] = mode
    with tempfile.TemporaryFile() as log:
        with Studio(api, scene, file, log=log) as worker:
            worker.render()
            traces = [worker.trace() for _ in range(5)]
        log.seek(0)
        data = log.read().decode(errors="replace")
    layers = data.count("studio_vector_layer=1")
    stages = [[float(t) for t in line.split(",")] for line in
              re.findall(r"studio_stages_ms=([0-9.,e+-]+)", data)][-5:]
    if api == "dxr":
        stages = [[row[key] for key in ("intersect_ms","material_ms","shadow_ms")] for row in traces]
    size = re.search(r"studio_(?:texel_buffer|atlas)_bytes=(\d+)", data)
    if bool(layers) != (mode == "vector") or len(stages)!=5 or not size:
        raise ValueError((mode,layers,stages,data[-900:]))
    rgb = read_pfm(file)
    assert rgb.shape==(1080,1920,3) and np.isfinite(rgb).all()
    return rgb, dict(api=api,mode=mode,atlas_bytes=int(size[1]),vector_layers=layers,
                     gpu_ms=[t["gpu_ms"] for t in traces],stages_ms=stages,
                     sha256=hashlib.sha256(file.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("scene",type=Path)
    args = parser.parse_args()
    for key in list(os.environ):
        if key.startswith("RT_STUDIO_"):
            del os.environ[key]
    os.environ.update(RT_STUDIO_NORMAL="1", RT_STUDIO_GLASS="1", RT_STUDIO_TIMING="1", RT_STUDIO_STAGES="1")
    with tempfile.TemporaryDirectory() as d:
        for api in ("dxr","vulkan"):
            modes = ["base","1","vector","quality"]
            for i,mode in enumerate(modes+modes[::-1]):
                rgb,row = render(args.scene,api,Path(d)/"test.pfm",mode)
                if not i:
                    ref = rgb
                delta = rgb-ref
                row.update(rmse=float(np.sqrt(np.mean(delta**2))),
                           bottle_rmse=float(np.sqrt(np.mean(delta[475:616,730:922]**2))),
                           changed=int(np.any(delta!=0,axis=2).sum()))
                print(json.dumps(row,allow_nan=False),flush=True)
