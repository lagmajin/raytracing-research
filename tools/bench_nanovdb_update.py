from pathlib import Path
import json
import statistics
import subprocess

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out" / "nanovdb"
SEEDS = (510, 517, 523, 541, 557, 563, 577)
FRAMES = 8

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    exe = OUT / "nanovdb_update_probe.exe"
    rows = []
    for n in (65, 129, 257):
        for seed in SEEDS:
            row = json.loads(subprocess.check_output(
                [str(exe), str(n), str(seed), str(FRAMES)], text=True))
            if row["max_sample_diff"] > 2e-6:
                raise AssertionError((n, seed, row["max_sample_diff"]))
            row["seed"] = seed
            rows.append(row)
        group = [r for r in rows if r["n"] == n]
        median = lambda key: statistics.median(
            statistics.median(r[key]) for r in group)
        dense = median("dense_update_ms")
        nano = median("nano_rebuild_ms")
        ratios = [statistics.median(r["nano_rebuild_ms"]) /
                  statistics.median(r["dense_update_ms"]) for r in group]
        print(n, "dense bytes", group[0]["dense_bytes"],
              "Nano bytes median", statistics.median(statistics.median(r["nano_bytes"]) for r in group),
              "active voxels median", statistics.median(statistics.median(r["active_voxels"]) for r in group),
              "shared field generation ms/frame", round(median("generate_ms"), 4),
              "dense replacement ms/frame", round(dense, 4),
              "Nano rebuild ms/frame", round(nano, 4),
              "paired rebuild/replacement median/range", round(statistics.median(ratios), 2),
              (round(min(ratios), 2), round(max(ratios), 2)),
              "max sample delta", max(r["max_sample_diff"] for r in group), flush=True)
    (ROOT / "docs" / "measurements" / "volume" / "nano-update.json").write_text(
        json.dumps({"description": "moving two-lobe cloud; shared field generation excluded from replacement/rebuild comparison",
                    "frames": FRAMES, "seeds": SEEDS, "rows": rows}, indent=1) + "\n",
        encoding="utf-8")

if __name__ == "__main__":
    main()
