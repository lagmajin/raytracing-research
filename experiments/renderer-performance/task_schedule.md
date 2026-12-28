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

## Hybrid CPU placement and private/public ranges

Issue 77 follow-up. All new flags require --tile 16 or 32 and the
default chunk, without the earlier dynamic, row-assist or history modes.
Only opt-in CPU scheduling changes. All claims are whole tiles.

* --task-pe enumerates permitted logical processors with the Windows
  processor-core topology API. It selects one logical processor per core
  in descending EfficiencyClass order before filling SMT siblings. The
  caller and pool workers save and restore their individual affinity masks
  around candidate work. A first thread on a highest-class core gets
  weight 2, others 1. This is a heuristic, not a calibrated speed ratio.
  Global and public batch targets are twice the weight.
* --task-pe-auto leaves placement to Windows. At each shared claim it
  samples the executing processor against a mask of highest-class cores,
  requesting four tiles there or two elsewhere. A migration after sampling
  affects only chunk size. Private prefixes use equal initial partitions.
* Homogeneous or unavailable topology, multiple processor groups, unsupported
  platforms and insufficient allowed logical CPUs for pinning fall back to
  unpinned equal weights with a warning. Failure of an actual pin raises
  an error. In particular, no assumption that SMT implies a P core.
* --task-split partitions the raster-order ID range by cumulative weight.
  The first quarter (rounded down) of each range belongs only to its worker.
  The remainder has a separate 64-byte-aligned atomic cursor. After its
  private prefix the owner tries its own public queue, then the others in
  cyclic order. Split alone uses four tiles per refill. Near exhaustion the
  public batch shrinks to one. Private work cannot be stolen, so a stalled
  owner can still delay completion. No dynamic push or reclamation.

All range boundaries are initialized before FrameWorkers releases the
pass. For each queue the relaxed fetch-add returns a unique starting ID.
The claimant clips to the immutable upper bound. A stale load can cause an
extra failed claim but not overlap. Exhaustion is monotone until the next
rendezvous. Concurrent thieves do not rely on a single-thief algorithm.
queue_claims counts fetch-add attempts (including failed claims), not
loads, fences, cache misses or whole-program synchronization. stolen_tiles
counts other workers' public tiles. p_weighted_tiles counts all work of
weight-2 pinned workers or public claims on sampled high-class CPUs in
auto mode, excluding its private prefix. Counters are from the final draw.

### Measurement

Same fixed CPU scenes, Release x64, i7-13700KF, 8 P and 8 E physical
cores, 24 logical CPUs, 16 workers, 16x16 tiles, 1 spp, seed 42, depth 4.
Median draw time in ms for four interleaved pairs per policy, alternating
control-first and candidate-first after warmup. Pinning overhead included.
The baseline is the single-tile global queue under normal OS scheduling.
Every comparison includes its own baseline. No setup or image I/O.
Reproduce with the paired command above using --trials 4 --spp 1 and:

* --modes pe split pe+split (hybrid.csv)
* --modes pe-auto pe-auto+split (automatic.csv)
* --width 1920 --modes pe+split (hybrid-hd.csv)
* --width 1920 --modes pe-auto+split (automatic-hd.csv)

Raw files are in issue77/. The pinned and split series preceded the
addition of automatic placement. The automatic series includes an extra
topology availability column. The 16-worker baseline takes 936 atomic
claims at 640x360 and 8176 at 1920x1080 (one per tile and one terminating
attempt per worker).

|Scene|Width|Flags|Control|Trial|Time saved|Atomic claims|Stolen tiles|
|---|---:|---|---:|---:|---:|---:|---:|
|Grey|640|pe|370.22|394.86|-6.66%|318|0|
|Grey|640|split|374.52|386.15|-3.10%|240|103|
|Grey|640|pe+split|372.10|408.91|-9.89%|286|107|
|Bedroom|640|pe|506.34|536.32|-5.92%|324|0|
|Bedroom|640|split|509.74|505.95|+0.74%|240|157|
|Bedroom|640|pe+split|503.76|575.67|-14.28%|277|171|
|Grey|640|pe-auto|381.13|385.96|-1.27%|287|0|
|Grey|640|pe-auto+split|408.84|411.58|-0.67%|271|95|
|Bedroom|640|pe-auto|515.03|519.11|-0.79%|279|0|
|Bedroom|640|pe-auto+split|515.72|540.32|-4.77%|265|125|
|Grey|1920|pe+split|3381.56|3774.22|-11.61%|2032|1042|
|Bedroom|1920|pe+split|4429.58|5666.56|-27.93%|2034|1091|
|Grey|1920|pe-auto+split|3250.47|3158.43|+2.83%|1867|1133|
|Bedroom|1920|pe-auto+split|4118.54|4256.85|-3.36%|1767|1096|

All full-HD candidate PFMs matched the independent baseline files from
the preceding experiment byte for byte. Every paired draw also checked
RGB and primary/bounce/shadow counts. Standalone scheduler stress now
covers 15 policies, 3600 passes, with affinity restoration checks on
supported hosts. No TSan or cross-platform runtime test.

Do not change the default. Fewer shared read-modify-writes did not
predict a consistent frame time reduction. The comparison cannot
separate migration, pinning, memory locality, clock state and imbalance.
Small median differences are inconclusive with only four pairs.
