"""GPU frame averaging vs host pipeline on the measured LED room, Windows Release."""
import argparse
import json
from pathlib import Path
import re
from statistics import median
import subprocess
import sys
import time

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"tools"))
from pfm import read_pfm
from preview import display


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("api", choices=("dxr", "vk"))
    parser.add_argument("build", type=Path)
    parser.add_argument("scene", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--error", default=0.08, type=float)
    parser.add_argument("--detail", action="store_true", help="compare iterative and texture-preserving HDR modes")
    parser.add_argument("--iterative", action="store_true", help="compare single and repeated feedback")
    parser.add_argument("--bedroom", action="store_true", help="measure the Bedroom sheet and wood patches")
    parser.add_argument("--feedback", action="store_true", help="compare split and residual-guided sampling at equal caps")
    parser.add_argument("--split", action="store_true", help="compare previous fast filter with separated lobes")
    parser.add_argument("--fireflies", action="store_true", help="compare previous queue, resampling, full and reduced-budget filtering")
    parser.add_argument("--queue", action="store_true", help="compare adaptive, guarded and compact dispatch")
    parser.add_argument("--guard-error", type=float, help="override tolerance only for guarded and compact modes")
    parser.add_argument("--reference", type=Path, help="reuse a matching high-sample PFM")
    parser.add_argument("--paired-rr", action="store_true", help="compare detail filtering with and without paired path roulette")
    parser.add_argument("--shadow-cv", action="store_true", help="compare paired roulette against the shadow cache and control variate")
    parser.add_argument("--shared-shadow", action="store_true", help="compare local and shared shadow witness modes")
    parser.add_argument("--band-shadow", action="store_true", help="compare shared and two-candidate band filtering modes")
    parser.add_argument("--screen-reuse", action="store_true", help="compare band mode and static visibility reuse")
    parser.add_argument("--hybrid-cache", action="store_true", help="compare screen reuse and cached indirect transport")
    parser.add_argument("--world-gi", action="store_true", help="compare hybrid cache and variance-guided diffuse reservoirs")
    parser.add_argument("--scene-specialization", action="store_true",
                        help="compare compact GI with scene specialization disabled and enabled")
    parser.add_argument("--compact-gi", action="store_true", help="compare FP32 and compact GI modes")
    parser.add_argument("--previous-camera", type=float, nargs=6, action="append",
                        help="prior eye and target, repeat oldest first for compact GI")
    args = parser.parse_args()
    if args.scene_specialization:
        args.compact_gi = True
    if args.compact_gi:
        args.world_gi = True
    if len(args.previous_camera or []) > 1 and not args.compact_gi:
        parser.error("multiple poses need --compact-gi")
    if args.previous_camera and not args.world_gi:
        parser.error("--previous-camera needs --world-gi")
    if args.world_gi:
        args.hybrid_cache = True
    if args.hybrid_cache:
        args.screen_reuse = True
    if args.screen_reuse:
        args.band_shadow = True
    if args.band_shadow:
        args.shared_shadow = True
    if args.shared_shadow:
        args.shadow_cv = True
    if args.shadow_cv:
        args.paired_rr = True
    if args.paired_rr:
        args.detail = True
    vk = args.api == "vk"
    out = args.out
    out.mkdir(exist_ok=False, parents=True)
    shaders = args.build/"nri-shaders"
    executable = args.build/"Release"/("rt_nri_vk_gbuffer_probe.exe" if vk else "rt_dxr.exe")
    frames = 16 if vk else 32
    pixels = 1920*1080
    modes = ("adaptive", "guarded", "compact") if args.queue else ("host", "fixed", "adaptive")
    if args.fireflies:
        modes = ("compact", "resample", "denoise", "fast")
    if args.split:
        if args.fireflies or args.queue:
            parser.error("--split is a separate comparison")
        modes = ("fast", "split", "short")
    if args.feedback:
        if args.split or args.fireflies or args.queue:
            parser.error("--feedback is a separate comparison")
        modes = ("short", "feedback")
    if args.iterative:
        if args.feedback or args.split or args.fireflies or args.queue:
            parser.error("--iterative is a separate comparison")
        modes = ("feedback", "iterative")
    if args.detail:
        if args.iterative or args.feedback or args.split or args.fireflies or args.queue:
            parser.error("--detail is a separate comparison")
        modes = ("detail", "paired") if args.paired_rr else ("iterative", "detail")
    if args.shadow_cv:
        modes = ("controlled", "shared") if args.shared_shadow else ("paired", "controlled")
    if args.band_shadow:
        modes = ("band", "screen") if args.screen_reuse else ("shared", "band")
    if args.hybrid_cache:
        modes = ("screen", "cached")
    if args.world_gi:
        modes = ("world", "packed") if args.compact_gi else ("cached", "world")
    if args.scene_specialization:
        modes = ("generic", "specialized")
    results = {key: [] for key in modes}
    gpu_times = {key: [] for key in modes}
    evaluated = {}

    def run(key):
        ref = key == "reference"
        mode = key
        target = out/(mode+".pfm")
        if key in ("paired", "controlled", "shared", "band", "screen", "cached", "world", "packed", "generic", "specialized"):
            key = "detail"
        n = ((24 if args.paired_rr else 64) if vk else 256) if ref else frames
        if key in ("fast","split"):
            n = 11 if vk else 20
        if key in ("short","feedback","iterative","detail"):
            n = 9 if vk else 16
        cmd = [executable, args.scene]
        if vk:
            cmd += [shaders/"nri_gbuffer.vert.spv", shaders/"nri_gbuffer.frag.spv",
                    "--position-mode", "ray-plane", "--direct-shadow",
                    shaders/"nri_hybrid_direct_shadow.comp.spv", target, "--no-visibility",
                    "--allow-ambiguous-edges", "--area-samples", "16" if ref else "2",
                    "--resident-frames", str(n)]
        else:
            cmd += [target, "4", "1079" if ref else "42", "10", "--compact-mesh",
                    "--rr-depth", "4", "--no-stats", "--batch-passes", str(n)]
        cmd += ["--pipeline-setup", "--frame-pipeline" if key == "host" else "--gpu-mean"]
        if not vk and key != "host":
            cmd += ["--submit-passes", "4"]
        if key in ("adaptive", "guarded", "compact", "resample", "denoise", "fast", "split", "short", "feedback", "iterative", "detail"):
            tolerance = args.guard_error if key != "adaptive" and args.guard_error is not None else args.error
            cmd += ["--adaptive-error", str(tolerance)]
        if key == "guarded":
            cmd += ["--variance-guard"]
        if key in ("compact", "resample", "denoise", "fast", "split", "short", "feedback", "iterative", "detail"):
            cmd += ["--compact-active"]
        if key == "resample":
            cmd += ["--firefly-resample"]
        if key == "detail":
            cmd += ["--detail-denoise"]
        if key == "iterative":
            cmd += ["--iterative-denoise"]
        if key == "feedback":
            cmd += ["--feedback-denoise"]
        if key in ("split", "short"):
            cmd += ["--split-denoise"]
        if key in ("denoise", "fast"):
            cmd += ["--adaptive-denoise"]
        if args.paired_rr and vk:
            cmd += ["--indirect-bounces", "3", "--indirect-samples", "8" if ref else "2"]
        if mode == "paired":
            cmd.append("--paired-rr")
        elif mode == "controlled":
            cmd.append("--shadow-cv")
        elif mode == "shared":
            cmd.append("--shared-shadow")
        elif mode in ("world", "packed", "generic", "specialized"):
            if mode == "generic":
                cmd.append("--no-scene-specialization")
            cmd.append("--world-gi" if mode=="world" else "--compact-gi")
            poses = args.previous_camera or []
            for pose in (poses[-1:] if mode=="world" else poses):
                cmd += ["--previous-camera", *map(str, pose)]
        elif mode == "cached":
            cmd.append("--hybrid-cache")
        elif mode == "screen":
            cmd.append("--screen-reuse")
        elif mode == "band":
            cmd.append("--band-shadow")
        key = mode
        start = time.perf_counter()
        proc = subprocess.run(cmd, check=True, stdout=subprocess.PIPE, text=True)
        ms = 1000*(time.perf_counter()-start)
        count = pixels*n
        if vk:
            if key != "host":
                count = int(re.search(r"evaluated_pixel_passes=(\d+)", proc.stdout)[1])
            size = int(re.search(r"\breadback_bytes=(\d+)", proc.stdout)[1])
        else:
            meta = json.loads(target.with_suffix(".pfm.json").read_text())
            size = meta["batch_readback_bytes"]
            if key != "host":
                count = meta["evaluated_pixel_passes"]
        if size != pixels*16*(n if key == "host" else 1):
            raise ValueError("unexpected image transfer size")
        if not 0 < count <= pixels*n or (key in ("reference", "host", "fixed") and count != pixels*n):
            raise ValueError("unexpected evaluated pass count")
        gpu = float(re.search(r"workload_ms=([0-9.]+)", proc.stdout)[1]) if vk and key!="host" else (
            None if vk else meta["gpu_dispatch_ms"])
        entry = dict(gpu_ms=gpu, mode=key, ms=ms, passes=count/pixels, bytes=size,
                     command=list(map(str,cmd)), stdout=proc.stdout)
        with (out/"runs.jsonl").open("a") as log:
            print(json.dumps(entry), file=log)
        if not ref:
            results[key].append(ms)
            if gpu is not None:
                gpu_times[key].append(gpu)
            if (args.fireflies or args.split or args.feedback or args.iterative or args.detail) and evaluated.setdefault(key, count) != count:
                raise ValueError(f"non-repeatable sample count for {key}")
        print(key, round(ms, 2), round(count/pixels, 3), flush=True)

    if args.reference:
        import shutil
        shutil.copyfile(args.reference, out/"reference.pfm")
    else:
        run("reference")
    keys = list(results)
    for i in list(range(len(keys))) * (2 if args.feedback or args.iterative or args.detail else 1):
        for key in keys[i:]+keys[:i]:
            run(key)
    print("median ms", {k: round(median(times), 2) for k, times in results.items()})
    rgb = {key: read_pfm(out/(key+".pfm")) for key in [*keys, "reference"]}
    if not all(x.shape == (1080,1920,3) and np.isfinite(x).all() for x in rgb.values()):
        raise ValueError("invalid HDR output")
    if args.scene_specialization:
        print("median GPU ms", {k: round(median(times), 3) for k, times in gpu_times.items()})
        np.testing.assert_array_equal(rgb["generic"], rgb["specialized"])
        compare = (*keys, "reference")
    elif args.fireflies:
        if evaluated["denoise"] != evaluated["resample"]:
            raise ValueError("final denoise changed adaptive stopping")
        if evaluated["fast"] > evaluated["denoise"]:
            raise ValueError("shorter run evaluated more samples")
        compare = (*keys, "reference")
    elif args.feedback or args.iterative or args.detail:
        compare = (*keys, "reference")
    elif args.split:
        assert evaluated["fast"] == evaluated["split"] >= evaluated["short"]
        compare = (*keys, "reference")
    elif args.queue:
        np.testing.assert_array_equal(rgb["guarded"], rgb["compact"])
        compare = ("adaptive","compact","reference")
    else:
        np.testing.assert_allclose(rgb["host"], rgb["fixed"], rtol=2e-5, atol=1e-6)
        compare = ("fixed","adaptive","reference")
    screen = {key: display(value, 3.0, "aces") for key,value in rgb.items()}
    for key in compare:
        delta = screen[key].astype(float)-screen["reference"]
        bright = np.count_nonzero(delta.mean(axis=2)>64)
        if args.detail:
            # Scene-linear luminance drift complements the displayed outlier count.
            luma = np.array([0.2126,0.7152,0.0722])
            y = rgb[key]@luma
            yr = rgb["reference"]@luma
            print(key,"mean Y drift",float(np.mean(y-yr)),"HDR positive tail",
                  float(np.mean(np.maximum(0,y-yr)**2)**0.5))
        print(key, "bright residuals", bright, "linear RMSE", np.mean((rgb[key]-rgb["reference"])**2)**0.5,
              "display MAE", np.abs(delta).mean(), "display RMSE", np.mean(delta**2)**0.5)
        Image.fromarray(screen[key]).save(out/(key+".png"))
    if args.shadow_cv:
        # Fixed mask from the reference, independent of the two estimates.
        # This measures displayed fine residuals, not Monte Carlo variance.
        def high_band(key):
            a = screen[key].astype(np.float32).mean(axis=2)
            return a[1:-1,1:-1] - .25*(a[2:,1:-1]+a[:-2,1:-1]+a[1:-1,2:]+a[1:-1,:-2])
        high_ref = high_band("reference")
        flat = np.abs(high_ref) < 1
        for key in keys:
            diff = high_band(key)-high_ref
            print(key, "high band RMSE", np.sqrt(np.mean(diff**2)),
                  "flat pixels", flat.sum(), "flat RMSE",
                  np.sqrt(np.mean(diff[flat]**2)) if flat.any() else None)
    if args.fireflies:
        compare = ("compact", "fast", "denoise", "reference")
    if args.split or args.feedback or args.iterative or args.detail:
        if args.split:
            compare = ("fast","short","split","reference")
        # Project high-frequency display structure onto a fixed reference.
        # A value of one matches reference contrast along that direction.
        patches = [("sofa",1510,746,240,52),("floor",700,950,210,100)]
        if args.bedroom:
            patches = [("sheet",1040,817,174,78),("floor",1400,1010,280,60),("wardrobe",512,400,100,205)]
        for region,x,y,w,h in patches:
            def detail(key):
                a=screen[key][y:y+h,x:x+w].astype(float).mean(axis=2)
                a=np.clip(a,0,np.percentile(a,99))
                return (a[1:-1,1:-1]-(a[:-2,1:-1]+a[2:,1:-1]+a[1:-1,:-2]+a[1:-1,2:])*.25).ravel()
            ref=detail("reference")
            for key in compare:
                d=detail(key)
                print(region,key,"contrast",d@ref/max(ref@ref,1e-12),"detail RMSE",np.mean((d-ref)**2)**.5)
    origins = [(850,690),(1260,760),(385,300)] if args.bedroom else [(1300,490),(680,735)]
    crops = [np.hstack([screen[key][y:y+320,x:x+512] for key in compare])
             for x,y in origins]
    Image.fromarray(np.vstack(crops)).save(out/"crops.png")
    Image.fromarray(np.hstack([screen[k] for k in compare[:2]])).save(out/"pair.png")


if __name__ == "__main__":
    main()
