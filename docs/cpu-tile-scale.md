# CPU tile and worker scaling follow-up (#12)

## Scope

The existing worker benchmark already covered 1/2/4/8/14/20 workers and the tile benchmark covered row, 16 × 16, and 32 × 32 schedules. This follow-up compares row scheduling with both supported tile sizes at 1/2/4/8/16 workers on Cornell and the 294,912-triangle, 36-light terrain scene. Both render at 256 × 256, 4 spp, depth 5, seed 149, with the same camera-stratified stream and SAH/AVX2/compact8/near-auto BVH settings. Each configuration uses three fresh-process runs in shuffled order.

The host is a 13th Gen Intel Core i5-13600KF, 14 physical cores and 20 logical processors. Worker 16 is above physical-core count but below logical-processor count. CLI tile size 8 is unsupported: `src/main.cpp` accepts only 16 or 32, so it is recorded as unavailable rather than approximated. The renderer core was not changed.

## Results

Every run produced byte-identical PFM output across worker counts and schedules within each scene. The table reports median internal render time and complete process wall time as `render / wall` milliseconds. Wall time includes process startup, scene parsing, build, render, and output writing.

| Scene | Workers | Row | Tile 16 | Tile 32 |
|---|---:|---:|---:|---:|
| Cornell | 1 | 204.55 / 232.6 | 201.11 / 229.6 | 203.48 / 229.7 |
| Cornell | 2 | 108.70 / 121.6 | 109.52 / 122.8 | 107.39 / 122.5 |
| Cornell | 4 | 51.52 / 66.1 | 58.89 / 71.9 | 58.51 / 71.2 |
| Cornell | 8 | 31.83 / 46.8 | 30.96 / 45.1 | 34.68 / 48.7 |
| Cornell | 16 | 23.15 / 37.9 | 21.13 / 35.1 | 23.84 / 37.3 |
| Terrain | 1 | 309.77 / 1649.0 | 314.39 / 1656.2 | 307.95 / 1641.6 |
| Terrain | 2 | 157.99 / 1499.0 | 152.07 / 1498.5 | 155.48 / 1515.6 |
| Terrain | 4 | 84.10 / 1450.0 | 81.55 / 1439.2 | 85.02 / 1445.1 |
| Terrain | 8 | 46.08 / 1393.6 | 47.25 / 1388.4 | 46.98 / 1392.4 |
| Terrain | 16 | 31.51 / 1388.3 | 31.34 / 1370.9 | 33.66 / 1394.2 |

Row scheduling scales from 204.55 to 23.15 ms on Cornell (8.84×) and 309.77 to 31.51 ms on terrain (9.83×) at 16 workers. Tile 16 improves Cornell render time by about 9.5% at 16 workers, but loses at 4 workers and gives only about 0.6% on terrain at 16 workers. Tile 32 does not beat row consistently. Terrain wall time is dominated by parsing the 46.8 MB scene and building its BVH; wall-time differences between schedules are small beside that cost.

There is no tile size that wins across both scenes and all worker counts. Keep row scheduling as the default. Tile 16 can help high-worker Cornell renders in this sample, while terrain gains are negligible and tile 32 is mixed or slower. These are three-run medians on one CPU; the gains do not justify changing the default.

### Cornell scheduling follow-up

A five-run follow-up on Cornell 256², 4 spp and depth 5 used shuffled fresh processes with the same camera-stratified, SAH, AVX2, compact8 and near-auto settings. The PFM bytes matched for every schedule. At 4, 8 and 16 workers, tile16 render medians were 61.13, 39.26 and 27.05 ms versus 65.87, 42.97 and 27.62 ms for row scheduling. Tile32 was slower than row at 4 and 16 workers. This confirms tile16 as a useful scene-specific CLI option in this pilot; the 2.1% difference at 16 workers is small and needs more scenes and hardware before broader conclusions. Row remains the default. Full medians are in [cpu-tile-cornell-followup.json](measurements/cpu-tile-cornell-followup.json).

## Reproduction

Generate the terrain input first if needed, then run:

```powershell
.venv\Scripts\python.exe tools\bench_sah_large_terrain.py
.venv\Scripts\python.exe tools\bench_cpu_tile_scale.py
```

The script uses the existing `build/rt_render.exe` CLI and writes raw per-process rows and summaries to [cpu-tile-scale.json](measurements/cpu-tile-scale.json). It checks PFM bytes directly. Tile 8 is explicitly marked unsupported by the current CLI.
