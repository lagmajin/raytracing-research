# CPU/DXR render queue

`tools/render_queue.py` runs a JSON list of independent `.rt` renders sequentially. Each job chooses CPU or DXR and keeps the renderer's normal PFM plus JSON metadata output.

```json
{
  "version": 1,
  "jobs": [
    {
      "id": "cornell-cpu-preview",
      "backend": "cpu",
      "scene": "scenes/cornell.rt",
      "output": "out/queue/cornell-cpu.pfm",
      "spp": 4,
      "seed": 5100,
      "depth": 4,
      "options": ["--workers", "1"]
    },
    {
      "id": "cornell-dxr-preview",
      "backend": "dxr",
      "scene": "scenes/cornell.rt",
      "output": "out/queue/cornell-dxr.pfm",
      "spp": 4,
      "seed": 5100,
      "depth": 4,
      "options": ["--no-stats"]
    }
  ]
}
```

Run it from the repository root:

```powershell
python tools/render_queue.py jobs.json
python tools/render_queue.py jobs.json --report out/queue/report.json --stop-on-error
python tools/render_queue.py jobs.json --dry-run
```

Scene and output paths are relative to the manifest. Executable paths use the current working directory when passed explicitly; otherwise the queue uses `build/rt_render.exe` and `build/rt_dxr.exe`. Job IDs and resolved outputs must be unique. It validates all scenes and outputs before starting, refuses to overwrite the PFM or its `.json` metadata, and writes an atomic queue report after each state change. The report stores the command, status, return code, duration, output hashes, and the tail of renderer logs. By default it continues after a failed job and returns a nonzero exit code if any job failed; `--stop-on-error` marks remaining jobs as skipped.

`options` is an argv array passed directly to the renderer without a shell. Do not include `--light-mix`, `--motion`, or `--sequence`, which produce directory or multi-frame output contracts. This queue does not resume a partially completed queue; use a new report and output paths for another run. For restartable independent batches of one scene, use [`tools/progressive.py`](progressive.md).
