#!/usr/bin/env python3
"""Compare fixed, frame-independent and temporally regularized exposure on a synthetic clip."""
import argparse
import json
from pathlib import Path
import time

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
import sys
sys.path.insert(0, str(ROOT / "tools"))
import reference  # noqa: E402
from preview import display  # noqa: E402

DEFAULT_ROOT = ROOT / "results" / "aesthetic" / "composition-mask-pilot-v6"
LUMA = np.array([0.2126, 0.7152, 0.0722])


def target_ev(linear, target=0.18):
    lum = np.maximum(linear, 0.0) @ LUMA
    positive = lum[lum > 0]
    if positive.size == 0:
        return 0.0
    geomean = float(np.exp(np.mean(np.log(positive))))
    return float(np.log2(target / geomean))


def smooth_sequence(targets, cuts, alpha, max_step, reset_on_cut):
    values = []
    current = targets[0]
    for i, goal in enumerate(targets):
        if i == 0:
            current = goal
        elif i in cuts and reset_on_cut:
            current = goal
        else:
            update = alpha * (goal - current)
            current += float(np.clip(update, -max_step, max_step))
        values.append(float(current))
    return values


def decode_srgb(rgb8):
    x = rgb8.astype(np.float64) / 255.0
    return np.where(x <= .04045, x / 12.92, ((x + .055) / 1.055) ** 2.4)


def frame_metrics(encoded, mask):
    rgb8 = np.asarray(encoded, dtype=np.uint8)
    linear = decode_srgb(rgb8)
    lum = linear @ LUMA
    return {"mean_luminance": float(lum.mean()),
            "subject_mean_luminance": float(lum[mask].mean()),
            "background_mean_luminance": float(lum[~mask].mean()),
            "subject_white_clip_fraction": float(np.any(rgb8[mask] >= 254, axis=1).mean()),
            "background_white_clip_fraction": float(np.any(rgb8[~mask] >= 254, axis=1).mean())}


def first_recovered(values, targets, start, stop, tolerance=.1):
    goal = targets[start]
    for i in range(start, stop):
        if abs(values[i] - goal) <= tolerance and all(abs(values[j] - goal) <= tolerance for j in range(i, stop)):
            return i - start
    return None


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--tuning-pfm", default=str(DEFAULT_ROOT / "pfm" / "tuning-base.pfm"))
    p.add_argument("--evaluation-pfm", default=str(DEFAULT_ROOT / "pfm" / "evaluation-base.pfm"))
    p.add_argument("--tuning-mask", default=str(DEFAULT_ROOT / "masks" / "tuning-base-native.png"))
    p.add_argument("--evaluation-mask", default=str(DEFAULT_ROOT / "masks" / "evaluation-base-native.png"))
    p.add_argument("--output", default=str(ROOT / "results" / "aesthetic" / "temporal-exposure-pilot-v2"))
    p.add_argument("--frames", type=int, default=30)
    p.add_argument("--cut-frame", type=int, default=18)
    p.add_argument("--light-step-frame", type=int, default=6)
    p.add_argument("--light-scale", type=float, default=4.0)
    p.add_argument("--temporal-alpha", type=float, default=0.35)
    p.add_argument("--max-ev-step", type=float, default=0.25)
    p.add_argument("--target-luminance", type=float, default=0.18)
    p.add_argument("--fixed-ev", type=float, default=0.0)
    args = p.parse_args()
    if args.frames < 8 or not (1 <= args.light_step_frame < args.cut_frame < args.frames):
        p.error("need at least 8 frames and events ordered light-step < cut < end")
    if args.light_scale <= 0 or not (0 < args.temporal_alpha <= 1) or args.max_ev_step <= 0 or args.target_luminance <= 0:
        p.error("light scale, alpha, EV step and target luminance must be positive")
    inputs = {"tuning": (Path(args.tuning_pfm).resolve(), Path(args.tuning_mask).resolve()),
              "evaluation": (Path(args.evaluation_pfm).resolve(), Path(args.evaluation_mask).resolve())}
    if any(not item.is_file() for pair in inputs.values() for item in pair):
        p.error("fixed PFM and mask inputs are missing; generate composition-mask-pilot-v6 first")
    output = Path(args.output).resolve()
    if output.exists() and any(output.iterdir()):
        p.error(f"output directory is non-empty; preserve it and choose another: {output}")
    output.mkdir(parents=True, exist_ok=True)
    frame_dir = output / "frames"
    frame_dir.mkdir(exist_ok=True)

    bases, masks = {}, {}
    for role, (pfm_path, mask_path) in inputs.items():
        bases[role] = reference.read_pfm(pfm_path).astype(np.float64)
        if not np.isfinite(bases[role]).all():
            p.error(f"{pfm_path}: non-finite input")
        h, w = bases[role].shape[:2]
        mask_im = Image.open(mask_path).convert("L").resize((w, h), Image.Resampling.NEAREST)
        masks[role] = np.asarray(mask_im) >= 128

    # Frames 0..5: studio at base light; 6..17: same static frame under a 4x light step;
    # 18..29: hard cut to outdoor at its base light.
    events = []
    linear_frames, roles, scales = [], [], []
    for i in range(args.frames):
        if i < args.cut_frame:
            role = "tuning"
            scale = args.light_scale if i >= args.light_step_frame else 1.0
        else:
            role, scale = "evaluation", 1.0
        roles.append(role)
        scales.append(scale)
        linear_frames.append(bases[role] * scale)
        if i == args.light_step_frame:
            events.append({"frame": i, "type": "lighting_step", "scene": role, "radiance_scale": scale})
        if i == args.cut_frame:
            events.append({"frame": i, "type": "scene_cut", "from": "tuning", "to": "evaluation"})
    targets = [target_ev(frame, args.target_luminance) for frame in linear_frames]
    cuts = {args.cut_frame}
    exposures = {
        "fixed": [float(args.fixed_ev)] * args.frames,
        "frame_independent": targets,
        "temporal_reset": smooth_sequence(targets, cuts, args.temporal_alpha, args.max_ev_step, True),
        "temporal_no_reset": smooth_sequence(targets, cuts, args.temporal_alpha, args.max_ev_step, False),
    }

    report = {"study": "temporal exposure control pilot", "input_mode": "synthetic frames from fixed rendered PFMs",
              "source_images": {role: str(pair[0]) for role, pair in inputs.items()},
              "source_masks": {role: str(pair[1]) for role, pair in inputs.items()},
              "settings": {"frames": args.frames, "frame_rate_assumption": 24,
                           "light_step_frame": args.light_step_frame, "light_scale": args.light_scale,
                           "scene_cut_frame": args.cut_frame, "target_geometric_mean_luminance": args.target_luminance,
                           "fixed_ev": args.fixed_ev, "temporal_alpha": args.temporal_alpha,
                           "max_ev_step": args.max_ev_step, "tone_map": "reinhard-luminance",
                           "mask_resize": "nearest-neighbor to 128x80 source frame"},
              "events": events, "human_preference": "not measured; temporal metrics are not aesthetic preference",
              "methods": {}, "interpretation": "no camera motion or actual temporal path tracing; light step is uniform linear radiance scaling and cut swaps to the outdoor PFM"}

    strategy_means = {}
    response_detail = {}
    contact_indices = sorted(set([0, 5, args.light_step_frame, args.light_step_frame + 1,
                                  args.cut_frame - 1, args.cut_frame, min(args.cut_frame + 1, args.frames - 1),
                                  args.frames - 1]))
    frame_h, frame_w = bases["tuning"].shape[:2]
    sheet = Image.new("RGB", (frame_w * len(contact_indices), (frame_h + 20) * len(exposures)), (32, 34, 38))
    draw = ImageDraw.Draw(sheet)
    for strategy, evs in exposures.items():
        start = time.perf_counter()
        frame_data = []
        row = list(exposures).index(strategy)
        for i, (linear, role, ev) in enumerate(zip(linear_frames, roles, evs)):
            encoded = display(linear, exposure=2.0 ** ev, tone_map="reinhard-luminance")
            path = frame_dir / f"{strategy}-{i:02d}.png"
            Image.fromarray(encoded).save(path)
            frame_data.append({"frame": i, "role": role, "illumination_scale": scales[i], "target_ev": targets[i],
                               "applied_ev": ev, "ev_error": float(ev - targets[i]),
                               "metrics": frame_metrics(encoded, masks[role]), "image": str(path.relative_to(output))})
            if i in contact_indices:
                col = contact_indices.index(i)
                thumb = Image.fromarray(encoded).resize((frame_w, frame_h), Image.Resampling.NEAREST)
                x, y = col * frame_w, row * (frame_h + 20)
                sheet.paste(thumb, (x, y + 20))
                draw.text((x + 3, y + 3), f"{i}: {role[0]} EV{ev:+.2f}", fill=(235, 235, 235))
        processing = time.perf_counter() - start
        deltas = np.diff(evs)
        strategy_means[strategy] = {"mean_abs_ev_step": float(np.mean(np.abs(deltas))),
                                    "max_abs_ev_step": float(np.max(np.abs(deltas))),
                                    "exposure_total_variation_ev": float(np.sum(np.abs(deltas))),
                                    "processing_wall_seconds_including_pngs": processing,
                                    "frames": frame_data}
        lumas = [frame["metrics"]["mean_luminance"] for frame in frame_data]
        pre_cut_deltas = np.abs(np.diff(lumas[:args.cut_frame]))
        response_detail[strategy] = {
            "light_step_mean_luminance_delta": float(lumas[args.light_step_frame] - lumas[args.light_step_frame - 1]),
            "max_abs_mean_luminance_delta_before_cut": float(pre_cut_deltas.max()) if len(pre_cut_deltas) else 0.0,
            "cut_mean_luminance_delta_content_changes": float(lumas[args.cut_frame] - lumas[args.cut_frame - 1]),
            "post_cut_first_frame_mean_luminance": float(lumas[args.cut_frame]),
            "light_step_subject_white_clip_fraction": float(frame_data[args.light_step_frame]["metrics"]["subject_white_clip_fraction"]),
        }
    sheet.save(output / "contact-sheet.png")
    report["methods"] = strategy_means
    report["output_sequence_response"] = response_detail
    report["response_summary"] = {
        "lighting_step_target_delta_ev": float(targets[args.light_step_frame] - targets[args.light_step_frame - 1]),
        "independent_tracks_in_frames": first_recovered(exposures["frame_independent"], targets,
                                                         args.light_step_frame, args.cut_frame),
        "temporal_reset_tracks_in_frames": first_recovered(exposures["temporal_reset"], targets,
                                                           args.light_step_frame, args.cut_frame),
        "no_reset_cut_start_error_ev": float(exposures["temporal_no_reset"][args.cut_frame] - targets[args.cut_frame]),
        "reset_cut_start_error_ev": float(exposures["temporal_reset"][args.cut_frame] - targets[args.cut_frame]),
        "no_reset_cut_recovery_frames": first_recovered(exposures["temporal_no_reset"], targets,
                                                         args.cut_frame, args.frames),
        "reset_cut_recovery_frames": first_recovered(exposures["temporal_reset"], targets,
                                                      args.cut_frame, args.frames),
    }
    (output / "experiment.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output), "frames": args.frames, "methods": len(exposures),
                      "contact_indices": contact_indices, "response": report["response_summary"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
