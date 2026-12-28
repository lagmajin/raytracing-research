# CPU tile scheduling experiments (issue 77)

Fixed camera CPU renderer, independent of DXR/Vulkan work submission.
Default remains one tile (or row) per relaxed atomic claim, with a serial
cursor on one worker. No change to RNG, integration, accumulation order,
material evaluation or BVH. Experimental controls:

* --task-chunk 0 gives static stripes. Values 1..256 claim contiguous
  batches. Do not combine non-default chunks with advanced policies.
* --task-dynamic shrinks claims toward the tail. Use the unclaimed
  count divided by four times worker count, clamped to 1..8. A stale
  relaxed estimate can affect balance but cannot allocate overlapping IDs.
* --task-assist gives the owner the first two rows. It publishes a cursor
  for the remaining rows, claimed in pairs. Idle workers scan once after
  exhausting the main queue. With dynamic batching, only the last four
  waves of tiles are eligible. No helper waits for an unpublished tile.
* --task-history measures per-tile worker time summed over claimed ranges.
  Initial cost is the first observation, then 70% prior and 30% latest.
  The next draw processes expensive tiles first. With dynamic batching
  it prioritizes blocks of eight consecutive tiles to retain locality.
  Predictions are scoped to a fixed scene in one process. No motion,
  edge pilot or temporal raster batch. Timings can include OS preemption.
* All three policies require --tile 16 or 32. --task-compare with
  --resident N alternates control and candidate within each timed pair,
  reversing order each pair. First draw and warmup excluded. The control
  does not train history. JSON records task_control_ms and resident_ms.
  first_draw_ms is the initial candidate draw, not scene setup.
  assisted_rows counts helper rows in the final candidate draw only.

## Ownership

FrameWorkers starts and joins each pass through mutex and condition
variable synchronization. The schedule pointer, tile order and scene
are fixed during a pass. Global fetch-add assigns a unique range of IDs.
The per-tile cursor starts closed. Exactly one owner opens it once per
pass. Successful helper CAS and owner fetch-add linearize disjoint claims.
The cursor never publishes mutable image data, so relaxed operations
suffice. A missed publication only leaves the owner extra work. The
producer resets cursors after the worker rendezvous, never during a draw.
The timing accumulator is independent and read only after synchronization.
Aligned metadata costs 64 bytes/tile for assistance or prediction plus
history order and optional block list. Helpers never split a pixel.

## Reproduction

Windows Release, Core i7-13700KF, 16 workers without affinity, tile 16,
seed 42, max depth 4, --bvh8 --compact8 --avx2. Grey uses the existing
living-room LED optics descriptor, Bedroom the existing Bedroom import.
Keep assets beside each input. The script only changes the size line.
All reported times are wall clock for draw including schedule processing,
excluding load, BVH construction, file I/O and verification.

```
python experiments/renderer-performance/task_schedule.py rt_render.exe led-optics-optics.rt bedroom.rt --output out/paired --paired --spp 1 --trials 4
python experiments/renderer-performance/task_schedule.py rt_render.exe led-optics-optics.rt bedroom.rt --output out/hd --paired --spp 1 --trials 3 --width 1920 --modes dynamic+assist+history
clang++ -O2 -std=c++17 tests/tile_schedule.cpp -o schedule_test.exe
```

Run schedule_test.exe to check missing and duplicate row IDs for 2400
passes with 1/2/8/16 workers, uneven final tiles, injected yields and
ten policies. No formal proof or TSan run. The renderer verifies all
paired RGB components and primary, bounce and shadow counts. The script
also compares PFM SHA-256 and counts between independent modes.

## Results

Raw CSVs in issue77/. The initial 640x360 two-sample run used separate
processes per policy and showed drift. Use paired controls for analysis.
The initial combined experiment used global individual tile sorting and
published every tile. The final combination uses block sorting and tail
assistance. Individual modes are unchanged. Percentages compare medians
of warm draws, positive means less time.

|Scene|Tile|Width|Policy|Control ms|Trial ms|Reduction|
|---|---|---|---|---:|---:|---:|
|Grey|16|640|dynamic|425.20|426.46|-0.29%|
|Grey|16|640|assist|453.99|464.72|-2.36%|
|Grey|16|640|history|456.57|480.11|-5.16%|
|Grey|16|640|initial combined|449.68|455.73|-1.34%|
|Grey|16|640|final combined|362.98|363.44|-0.13%|
|Bedroom|16|640|dynamic|574.97|582.01|-1.22%|
|Bedroom|16|640|assist|553.50|556.49|-0.54%|
|Bedroom|16|640|history|557.85|587.55|-5.32%|
|Bedroom|16|640|initial combined|563.96|564.38|-0.07%|
|Bedroom|16|640|final combined|516.30|528.72|-2.41%|
|Grey|32|640|assist|411.36|415.78|-1.07%|
|Grey|32|640|final combined|395.15|398.04|-0.73%|
|Bedroom|32|640|assist|554.36|535.05|3.48%|
|Bedroom|32|640|final combined|496.17|486.93|1.86%|
|Grey|16|1920|final combined|3229.28|3415.40|-5.76%|
|Bedroom|16|1920|final combined|4218.37|4334.50|-2.75%|

All paired rows use 1 spp. Four pairs at 640x360 and three at 1920x1080.
For the 32 tile trial append --tile 32 --modes assist dynamic+assist+history
to the first command. The separate 2 spp experiment is in initial.csv,
the original paired experiment in paired.csv. block.csv, tiles32.csv
and hd.csv use the final policies. Both full HD files also match independent
default runs byte for byte. RNG and per-pixel order are unchanged, including
the noise at 1 spp. No high-spp, TSan, animation, Mitsuba or GPU claim.

Retain defaults. The only positive paired measurements here are small
and limited to Bedroom with larger tiles. Grouping work can increase the
tail, while ordering by noisy timings can sacrifice spatial locality.
The experiment does not isolate cache misses, OS scheduling, P/E placement
or clocks. No evidence for the issue's 10% adoption threshold.
