"""Exercise live camera translation, readback and exact restoration of a static scene."""
import argparse
from pathlib import Path
import subprocess
import time
import statistics
import re

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("api", choices=["dxr", "vulkan"])
parser.add_argument("build", type=Path)
parser.add_argument("--root", type=Path, default=Path("out/interiors"))
parser.add_argument("--count", type=int, default=12)
args = parser.parse_args()
for room in ("bathroom","kitchen"):
    d = args.root / room
    f = d / (args.api+"-live.pfm")
    if args.api == "dxr":
        cmd = [args.build/"Release/rt_dxr.exe", d/(room+".rt"), f, "1", "42", "4",
               "--compact-mesh", "--no-stats"]
    else:
        s = args.build/"nri-shaders"
        cmd = [args.build/"Release/rt_nri_vk_gbuffer_probe.exe", d/(room+".rt"),
               s/"nri_gbuffer.vert.spv", s/"nri_gbuffer.frag.spv", "--position-mode", "ray-plane",
               "--direct-shadow", s/"nri_hybrid_direct_shadow.comp.spv", f,
               "--no-visibility", "--allow-ambiguous-edges", "--area-samples", "1"]
    start = time.perf_counter()
    with subprocess.Popen(cmd+["--interactive"], text=True, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE) as proc:
        def ready(command=None):
            if command:
                print(command, file=proc.stdin, flush=True)
            result = None
            for line in proc.stdout:
                if line.startswith("view_error"):
                    raise RuntimeError(line)
                if line.startswith("view_ready"):
                    return result
                if line.startswith("view_done"):
                    result = [float(x) for x in re.findall(r"=([\d.eE+-]+)",line)]
                else:
                    print(line.strip(),flush=True)
            raise RuntimeError("renderer stopped")
        ready()
        print(room,"ready_ms",1000*(time.perf_counter()-start),flush=True)
        ready("view 0 0 0")
        reference = f.read_bytes()
        ready("view 0.05 0 0")
        assert f.read_bytes() != reference, "camera did not move"
        begin = time.perf_counter()
        samples = [ready(f"step {0.04*i/args.count} 0 0") for i in range(args.count)]
        end = time.perf_counter()
        traces = [ready(f"trace {0.04*i/args.count} 0 0") for i in range(args.count)]
        print(room, "GPU-only wall_ms", statistics.mean(t[1] for t in traces),flush=True)
        ready("view 0 0 0")
        assert f.read_bytes() == reference, "pose restoration changed pixels"
        print("quit", file=proc.stdin, flush=True)
        proc.stdout.read()
        if proc.wait() != 0:
            raise RuntimeError("renderer failed")
    cold = d/(args.api+"-cold.pfm")
    start = time.perf_counter()
    subprocess.run(cmd[:2]+[cold if x==f else x for x in cmd[2:]],check=True,stdout=subprocess.PIPE)
    print(room, "cold_ms", 1000*(time.perf_counter()-start), "gpu/readback_ms",
          list(map(statistics.mean,zip(*samples))), "roundtrip_fps", args.count/(end-begin),
          "equal",cold.read_bytes()==reference,flush=True)
    assert cold.read_bytes()==reference
