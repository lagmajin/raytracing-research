"""Fixed-input CPU replay for the 2025 axis-normalized ray-box method."""
import json
import statistics
import subprocess
import sys
from pathlib import Path

scene = Path(sys.argv[1] if len(sys.argv) > 1 else "scenes/cornell.rt")
output_path = Path("docs/measurements") / f"axis-normalized-box-replay-{scene.stem}.json"
rows = []
for trial in range(30):
    output = subprocess.check_output(["out/bvh_ray_packet_probe.exe", str(scene), "axis-replay"], text=True)
    row = json.loads(output)
    rows.append(row)
    print(trial + 1, "of", 30, row["ratio"], flush=True)

result = {
    "method": "axis_normalized_fixed_box_replay",
    "scene": str(scene),
    "process_pairs": len(rows),
    "rays": rows[0]["rays"],
    "box_tests": rows[0]["pairs"],
    "hits": rows[0]["hits"],
    "divide_ms_median": statistics.median(r["divide_ms"] for r in rows),
    "axis_normalized_ms_median": statistics.median(r["axis_normalized_ms"] for r in rows),
    "packet_divide_ms_median": statistics.median(r["packet_divide_ms"] for r in rows),
    "packet_inverse_ms_median": statistics.median(r["packet_inverse_ms"] for r in rows),
    "ratio_median": statistics.median(r["ratio"] for r in rows),
    "packet_divide_over_scalar_median": statistics.median(r["packet_divide_ms"] / r["divide_ms"] for r in rows),
    "packet_inverse_over_packet_divide_median": statistics.median(r["packet_inverse_ms"] / r["packet_divide_ms"] for r in rows),
    "ratio_range": [min(r["ratio"] for r in rows), max(r["ratio"] for r in rows)],
    "samples": rows,
}
output_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
