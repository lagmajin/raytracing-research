# EXR denoise guide contract check

## Scope

`--denoise-aov` writes the albedo and normal accumulated from the same primary samples as the beauty render. These two PFM files are a different contract from `rt_aov`'s center-ray channels. The previous `export_exr.py --aov-prefix` path expects either depth/normal/uv or position/geometric-normal/albedo sets, so it could not consume a denoise-guide pair. `--denoise-prefix` now reads exactly the pair and adds the EXR layers `albedo.R/G/B` and `normal.X/Y/Z`.

## Checks run

- `python tests/export_exr_id_cli.py`: passed. Its fake Bitmap writer captured a 9-channel beauty/albedo/normal image with the expected names and values. It also rejected an incomplete pair, combined AOV prefixes, and NaN input.
- CPU and DXR: rendered `scenes/cornell.rt` at 64x64, 1 spp, seed 371, depth 2 with `--denoise-aov`. Both beauty, albedo, and normal PFMs had shape 64x64x3 and finite values. Albedo range was 0 to 0.73000002; normal range was -1 to 1. DXR adapter reported NVIDIA GeForce RTX 4070 Ti.
- `python tests/export_exr_cli.py`: exited 77 before rendering or EXR writing because Mitsuba is not installed. `requirements.txt` declares Mitsuba 3.9.1 and NumPy 2.5.5, but import checks failed in the available Python 3.14, 3.12, and 3.11 interpreters.

## What remains unverified

The fake writer only checks the array and channel-name arguments sent to Mitsuba. It does not establish that Mitsuba emits those names as intended EXR layers, or verify OpenEXR `dataWindow`, header attributes, file metadata, or a real decode round trip. The EXR encoder path and `tests/export_exr_cli.py` cover these checks when Mitsuba is installed; this environment cannot produce evidence for them. The exporter does not currently copy the renderer's JSON sidecar into EXR header metadata.

Reproduce the renderer-side and packing checks with:

```powershell
build/rt_render.exe scenes/cornell.rt out/exr-check/cpu.pfm 1 371 2 --workers 1 --denoise-aov out/exr-check/cpu-guide
build/rt_dxr.exe scenes/cornell.rt out/exr-check/dxr.pfm 1 371 2 --no-stats --denoise-aov out/exr-check/dxr-guide
python tests/export_exr_id_cli.py
python tests/export_exr_cli.py
```
