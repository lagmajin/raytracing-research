import json
import random
import statistics
import subprocess
from pathlib import Path

from bench_sphere4 import scenes

root = Path("out/triangle-packet")
root.mkdir(parents=True, exist_ok=True)
room = scenes()["room"]
room_lines = [line for line in room.splitlines() if not line.startswith("quad white -1 0 1")]
results = []
for side in (16, 32):
    lines = list(room_lines)
    step = 2.0/side
    for i in range(side):
        for j in range(side):
            x, z = -1+i*step, -1+j*step
            lines.append(f"triangle white {x:.17g} 0 {z+step:.17g} {step:.17g} 0 0 0 0 {-step:.17g}")
            lines.append(f"triangle white {x+step:.17g} 0 {z:.17g} {-step:.17g} 0 0 0 0 {step:.17g}")
    scene = root/f"grid-{side}.rt"
    scene.write_text("\n".join(lines)+"\n", encoding="utf-8")
    rounds = []
    for trial in range(30):
        raw = subprocess.check_output(
            ["out/triangle_packet_probe.exe", str(scene), str(trial)], text=True
        )
        rounds.append(json.loads(raw))
    first = rounds[0]
    for row in rounds[1:]:
        for key in ("triangles", "rays", "correct", "recipdet_cases", "recipdet_exact",
                    "recipdet_id_mismatches", "recipdet_max_t_abs", "tail_triangles", "edge_cases",
                    "scalar_face_bytes", "packet_bytes", "checksum"):
            if row[key] != first[key]:
                raise ValueError("Probe workload changed")
    result = dict(side=side, triangles=first["triangles"], rays=first["rays"],
                  correct=first["correct"], tail_triangles=first["tail_triangles"],
                  edge_cases=first["edge_cases"],
                  recipdet_cases=first["recipdet_cases"], recipdet_exact=first["recipdet_exact"],
                  recipdet_id_mismatches=first["recipdet_id_mismatches"],
                  recipdet_max_t_abs=first["recipdet_max_t_abs"],
                  scalar_face_bytes=first["scalar_face_bytes"],
                  packet_bytes=first["packet_bytes"],
                  face_build_ms=statistics.median(r["face_build_ms"] for r in rounds),
                  pack_ms=statistics.median(r["pack_ms"] for r in rounds),
                  checksum=first["checksum"], rounds=rounds)
    results.append(result)
    times = {k: statistics.median(r[k] for row in rounds for r in row["rounds"])
             for k in ("scalar_uncached_ms", "scalar_cached_ms", "packet4_ms", "packet4_recipdet_ms")}
    ratios = [statistics.median(r["packet4_recipdet_ms"] for r in row["rounds"])
              / statistics.median(r["packet4_ms"] for r in row["rounds"]) for row in rounds]
    result["recipdet_over_packet_ratio_median"] = statistics.median(ratios)
    result["recipdet_over_packet_ratio_range"] = [min(ratios), max(ratios)]
    print(side, result["triangles"], result["rays"], times,
          "packet/cached", round(times["packet4_ms"]/times["scalar_cached_ms"],3),
          "recipdet/packet", round(result["recipdet_over_packet_ratio_median"],3),
          "exact", result["recipdet_exact"], "/", result["recipdet_cases"],
          "ID mismatches", result["recipdet_id_mismatches"],
          "max |dt|", result["recipdet_max_t_abs"],
          "face/pack ms", round(result["face_build_ms"],4), round(result["pack_ms"],4))
Path("docs/measurements/triangle-packet.json").write_text(
    json.dumps(results, indent=2)+"\n", encoding="utf-8")

# Exercise aspect-ratio and world-scale extremes separately from the timing grid.
conditions = []
for scale in (1e-3, 1.0, 1e3, 1e6):
    for aspect in (1e-2, 1e-4, 1e-6):
        area = scale * scale * aspect
        if area <= 1e-12:  # Match Scene::load's degenerate-triangle guard.
            continue
        scene = root / f"condition-scale-{scale:g}-aspect-{aspect:g}.rt"
        scene.write_text(
            "size 64 64\ncamera 0 1 4.3 0 1 0 0 1 0 32\n"
            "material white diffuse 0.73 0.73 0.73\n"
            f"triangle white 0 0 0 {scale:.17g} 0 0 "
            f"{scale:.17g} 0 {scale*aspect:.17g}\n",
            encoding="utf-8")
        probe = json.loads(subprocess.check_output(
            ["out/triangle_packet_probe.exe", str(scene), "0"], text=True))
        conditions.append(dict(scale=scale, aspect=aspect,
                               cross_length=area,
                               recipdet_cases=probe["recipdet_cases"],
                               recipdet_exact=probe["recipdet_exact"],
                               recipdet_id_mismatches=probe["recipdet_id_mismatches"],
                               recipdet_max_t_abs=probe["recipdet_max_t_abs"]))
Path("docs/measurements/triangle-packet-conditioning.json").write_text(
    json.dumps(conditions, indent=2)+"\n", encoding="utf-8")
if any(row["recipdet_exact"] != row["recipdet_cases"] or
       row["recipdet_id_mismatches"] != 0 or row["recipdet_max_t_abs"] != 0
       for row in conditions):
    raise RuntimeError("reciprocal determinant differs in conditioned triangle probe")
print("conditioning", len(conditions), "scale/aspect cases, all exact")
