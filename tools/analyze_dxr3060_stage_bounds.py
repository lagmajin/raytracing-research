"""Estimate DXR process-time bounds from the static no-stats experiment."""
import json
from pathlib import Path
import statistics
import sys


def main():
    path = Path(sys.argv[1] if len(sys.argv) > 1 else
                "docs/measurements/dxr3060-static-stats-confirm.json")
    rows = json.loads(path.read_text(encoding="utf-8-sig"))
    result = []
    for scene in sorted({r["scene"] for r in rows}):
        for size in sorted({r["size"] for r in rows if r["scene"] == scene}):
            group = [r for r in rows if r["scene"] == scene and r["size"] == size]
            repeats = len(group[0]["modes"]["dynamic"]["gpu_ms"])
            d = statistics.median(r["modes"]["dynamic"]["gpu_ms"][i]
                                  for r in group for i in range(repeats))
            s = statistics.median(r["modes"]["static"]["gpu_ms"][i]
                                  for r in group for i in range(repeats))
            p = statistics.median(r["modes"]["dynamic"]["process_ms"] for r in group)
            pso = statistics.median(r["modes"]["dynamic"]["pso_ms"] for r in group)
            as_ms = statistics.median(r["modes"]["dynamic"]["as_ms"] for r in group)
            frame_share = repeats * d / p
            result.append(dict(scene=scene, size=size, repeat_count=repeats,
                               dynamic_dispatch_ms=d, static_dispatch_ms=s,
                               dispatch_ratio=s/d, process_ms=p, pso_ms=pso, as_ms=as_ms,
                               repeated_dispatch_process_share=frame_share,
                               process_gain_if_dispatch_halved=frame_share / 2))
            print(f"{scene:12} {size:4}x{size} dispatch {d:7.3f} ms process {p:7.1f} ms "
                  f"dispatch share~{frame_share:5.1%} "
                  f"half-dispatch process ceiling~{frame_share/2:5.1%}")
    out = path.with_name("dxr3060-stage-bounds.json")
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(out)


if __name__ == "__main__":
    main()
