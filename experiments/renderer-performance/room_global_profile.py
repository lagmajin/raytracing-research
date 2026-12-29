"""Collect RT and warp counters separately from uninstrumented timings."""
import json
import subprocess
import sys
from pathlib import Path
from room_ngfx import frame_metrics


def profile(room, shader):
    result = subprocess.run([sys.executable, str(Path(__file__).with_name("room_ngfx.py")),
                             room, shader, "--ada-set", "1"], text=True, capture_output=True, check=True)
    folder = Path(result.stdout.splitlines()[0])
    counters = frame_metrics(folder)
    if not any("pipe_rtcore" in key for key in counters):
        raise RuntimeError(f"No RT scoreboard counters in {folder}")
    return {k:v for k,v in counters.items() if k.endswith("pct_of_peak_sustained_elapsed")}


if __name__ == "__main__":
    results = {}
    for room in ("kitchen","bathroom"):
        for shader in ("openingsfast","roomglobal"):
            print(room, shader, flush=True)
            results[f"{room}-{shader}"] = profile(room, shader)
    Path("docs/measurements/room-global-profile.json").write_text(
        json.dumps(results,indent=2)+"\n", newline="\n")
