"""Full HD calibration, followed by separate validation runs on cached profiles."""
import json
import time
from pathlib import Path

import numpy as np
from PIL import Image

from auto_lod import MODES, confirm, display, evaluate, identity, render, save
from room_ray_lod import draw, out, root, read_pfm

times = out/"auto-times.json"


def bench():
    data = {}
    for api in ("dxr","vulkan"):
        for room in ("kitchen","bathroom"):
            key = f"{api}-{room}"
            rows = data[key] = []
            draw(api,room,"ref",True)
            for i, mode in enumerate(MODES + MODES[::-1]):
                start = time.perf_counter()
                _,ms = draw(api,room,mode,True)
                rows.append(dict(mode=mode,ms=ms,wall=time.perf_counter()-start))
                print(key,i,mode,ms,flush=True)
            times.write_text(json.dumps(data,indent=2))


def validate():
    report = {}
    for key, rows in json.loads(times.read_text()).items():
        api, room = key.split("-")
        scene = root/room/(room+".rt")
        def path(mode):
            return out/f"lod-{key}-{mode}.pfm"
        data = report[key] = evaluate(rows,path)
        data["calibration_seconds_without_reference"] = sum(r["wall"] for r in rows)
        profile = identity(api,scene)
        if not profile:
            raise RuntimeError("Need one identifiable GPU and converted room inputs")
        target = out/f"{key}-auto.pfm"
        result = data["validation"] = {}
        for mode in ("default","auto","combo","combo","auto","default"):
            result.setdefault(mode, [])
            if mode=="auto":
                start = time.perf_counter()
                _,ms = draw(api,room,data["winner"],True,target=target)
                result.setdefault("auto_wall_seconds", []).append(time.perf_counter()-start)
                result[mode].append(ms)
                assert np.array_equal(read_pfm(target),read_pfm(path(data["winner"])))
            else:
                x,ms = draw(api,room,mode,True)
                result[mode].append(ms)
                Image.fromarray(display(x)).save(out/f"{key}-{mode}.png")
        Path("docs/measurements/auto-lod.json").write_text(
            json.dumps(report,indent=2,allow_nan=False)+"\n",newline="\n")
    finalize(report)


def finalize(report):
    for key,data in report.items():
        api,room = key.split("-")
        scene = root/room/(room+".rt")
        result = data["validation"]
        confirm(data,result["default"],result["auto"])
        save(identity(api,scene),data)
        final = data["final_ms"] = {}
        target = out/f"{key}-auto.pfm"
        for mode in ("combo","auto","default"):
            if mode == "auto":
                check = render(api,scene,target)
                assert check["cache_hit"] and check["mode"] == data["winner"]
                final[mode] = check["ms"]
                expected = out/f"lod-{key}-{data['winner']}.pfm"
                assert np.array_equal(read_pfm(target),read_pfm(expected))
            else:
                _,final[mode] = draw(api,room,mode,True)
        sheet = Image.new("RGB",(5760,1080))
        for i, mode in enumerate(("default","combo","auto")):
            with Image.open(out/f"{key}-{mode}.png") as image:
                sheet.paste(image,(1920*i,0))
        sheet.save(out/f"{key}-lod-three.png")
        sheet.thumbnail((960,180))
        sheet.save(out/f"{key}-lod-thumb.png")
        print(key,data["winner"],final,flush=True)
        Path("docs/measurements/auto-lod.json").write_text(
            json.dumps(report,indent=2,allow_nan=False)+"\n",newline="\n")


if __name__=="__main__":
    bench()
    validate()
