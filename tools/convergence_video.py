"""Capture measured Mitsuba/DXR convergence points and encode a side-by-side MP4."""
import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from reference import metrics, mitsuba_scene, read_pfm, read_scene, write_pfm


def capture_mitsuba(root, scene_path, out, spp_values, seed, depth, variant):
    import mitsuba as mi

    mi.set_variant(variant)
    scene_data = read_scene(scene_path)
    load_start = time.perf_counter()
    model = mitsuba_scene(scene_data, mi, depth)
    load_ms = (time.perf_counter() - load_start) * 1000
    rows = []
    session_ms = load_ms
    for spp in spp_values:
        start = time.perf_counter()
        image = np.asarray(mi.render(model, spp=spp, seed=seed), dtype=np.float32)
        elapsed_ms = (time.perf_counter() - start) * 1000
        path = out / f"mitsuba-{spp:06d}.pfm"
        write_pfm(path, image)
        session_ms += elapsed_ms
        rows.append({"spp": spp, "wall_ms": elapsed_ms,
                     "cumulative_wall_ms": session_ms, "image": path.name})
        print(f"mitsuba spp={spp} wall_ms={elapsed_ms:.3f}", flush=True)
    return {"renderer": "Mitsuba", "version": mi.__version__, "variant": variant,
            "scene_load_ms": load_ms, "seed": seed, "depth": depth, "captures": rows}


def capture_dxr(root, scene_path, out, spp_values, seed, depth, build):
    exe = (root / build / "rt_dxr.exe").resolve()
    if not exe.is_file():
        raise FileNotFoundError(exe)
    rows = []
    session_ms = 0.0
    for spp in spp_values:
        path = out / f"dxr-{spp:06d}.pfm"
        start = time.perf_counter()
        result = subprocess.run(
            [str(exe), str(scene_path), str(path), str(spp), str(seed), str(depth),
             "--camera-strata"], cwd=root, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, check=True)
        elapsed_ms = (time.perf_counter() - start) * 1000
        stats_path = Path(str(path) + ".json")
        stats = json.loads(stats_path.read_text(encoding="utf-8")) if stats_path.exists() else {}
        session_ms += elapsed_ms
        row = {"spp": spp, "wall_ms": elapsed_ms,
               "cumulative_wall_ms": session_ms, "image": path.name,
               "gpu_dispatch_ms": stats.get("gpu_dispatch_ms"),
               "gpu_as_build_ms": stats.get("gpu_as_build_ms"),
               "stdout": result.stdout.strip()}
        rows.append(row)
        print(f"dxr spp={spp} wall_ms={elapsed_ms:.3f} gpu_dispatch_ms={row['gpu_dispatch_ms']}", flush=True)
    return {"renderer": "DXR", "build": str(build), "seed": seed,
            "depth": depth, "captures": rows}


def display_image(path, width, height):
    if path is None:
        return Image.new("RGB", (width, height), (18, 20, 25))
    image = read_pfm(path).astype(np.float64)
    image = np.maximum(image, 0.0)
    image = image / (1.0 + image)
    image = np.where(image <= 0.0031308, image * 12.92,
                     1.055 * np.power(image, 1.0 / 2.4) - 0.055)
    pixels = np.clip(image * 255.0 + 0.5, 0, 255).astype(np.uint8)
    return Image.fromarray(pixels, "RGB").resize((width, height), Image.Resampling.BICUBIC)


def encode_video(out, records, width, height, fps, ffmpeg):
    events = []
    for record in records:
        name = record["renderer"]
        for row in record["captures"]:
            events.append((row["cumulative_wall_ms"] / 1000.0, name, row))
    duration = max((event[0] for event in events), default=0.0)
    frame_count = max(1, int(np.ceil(duration * fps)) + 1)
    font_path = Path("C:/Windows/Fonts/segoeui.ttf")
    title_font = ImageFont.truetype(str(font_path), max(16, width // 32)) if font_path.exists() else ImageFont.load_default()
    detail_font = ImageFont.truetype(str(font_path), max(14, width // 40)) if font_path.exists() else ImageFont.load_default()
    dest = out / "convergence.mp4"
    process = subprocess.Popen(
        [ffmpeg, "-y", "-f", "rawvideo", "-pixel_format", "rgb24", "-video_size",
         f"{width * 2}x{height + 56}", "-framerate", str(fps), "-i", "-",
         "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
         "-pix_fmt", "yuv420p", str(dest)], stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    latest = {"Mitsuba": None, "DXR": None}
    cursor = 0
    events.sort(key=lambda event: event[0])
    try:
        for frame_index in range(frame_count):
            playback_time = frame_index / fps
            while cursor < len(events) and events[cursor][0] <= playback_time:
                _, name, row = events[cursor]
                latest[name] = row
                cursor += 1
            canvas = Image.new("RGB", (width * 2, height + 56), (9, 11, 14))
            for panel, name in enumerate(("DXR", "Mitsuba")):
                row = latest[name]
                image_path = out / row["image"] if row else None
                image = display_image(image_path, width, height)
                canvas.paste(image, (panel * width, 56))
                draw = ImageDraw.Draw(canvas)
                draw.text((panel * width + 8, 3), name, font=title_font, fill=(238, 241, 246))
                detail = (f"{row['spp']} spp   {row['cumulative_wall_ms'] / 1000:.3f} s   "
                          f"relRMSE {row['relative_rmse']:.3f}") if row else "rendering..."
                draw.text((panel * width + 8, 30), detail, font=detail_font, fill=(196, 205, 218))
            canvas.save if False else None
            process.stdin.write(np.asarray(canvas, dtype=np.uint8).tobytes())
    finally:
        process.stdin.close()
    stderr = process.stderr.read().decode("utf-8", errors="replace")
    code = process.wait()
    if code:
        raise RuntimeError(f"ffmpeg exited {code}: {stderr[-4000:]}")
    return dest, duration, frame_count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", type=Path)
    parser.add_argument("--out", type=Path, default=Path("out/convergence"))
    parser.add_argument("--build", default="build-agility")
    parser.add_argument("--spp", type=int, nargs="+", default=[1, 2, 4, 8, 16, 32])
    parser.add_argument("--seed", type=int, default=24701)
    parser.add_argument("--depth", type=int, default=8)
    parser.add_argument("--variant", default="scalar_rgb")
    parser.add_argument("--reference-spp", type=int, default=1024)
    parser.add_argument("--fps", type=int, default=30)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    scene_path = (root / args.scene).resolve()
    out = (root / args.out).resolve()
    if not scene_path.is_file() or any(spp <= 0 for spp in args.spp) or sorted(set(args.spp)) != args.spp:
        parser.error("scene must exist and --spp values must be positive and strictly increasing")
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        parser.error("ffmpeg was not found on PATH")
    scene_data = read_scene(scene_path)
    width, height = scene_data["size"]
    out.mkdir(parents=True, exist_ok=True)
    common = {"scene": str(scene_path.relative_to(root)), "resolution": [width, height],
              "spp_points": args.spp, "tone_mapping": "linear exposure 1, Reinhard, sRGB",
              "comparison_note": "Separate sequential runs; renderer seed values do not imply paired sample sequences.",
              "time_note": "DXR wall time includes a fresh process and scene/AS setup per spp point; GPU dispatch and AS build are reported separately. Mitsuba Python/Mitsuba import time is excluded; model load is separate, then render wall times accumulate."}
    records = [capture_dxr(root, scene_path, out, args.spp, args.seed, args.depth, args.build),
               capture_mitsuba(root, scene_path, out, args.spp, args.seed, args.depth, args.variant)]
    import mitsuba as mi
    mi.set_variant(args.variant)
    reference_scene = mitsuba_scene(read_scene(scene_path), mi, args.depth)
    reference_seed = args.seed + 1009
    reference_start = time.perf_counter()
    reference_image = np.asarray(mi.render(reference_scene, spp=args.reference_spp,
                                           seed=reference_seed), dtype=np.float32)
    reference_ms = (time.perf_counter() - reference_start) * 1000
    reference_path = out / "mitsuba-reference.pfm"
    write_pfm(reference_path, reference_image)
    for record in records:
        for row in record["captures"]:
            row["relative_rmse"] = metrics(read_pfm(out / row["image"]), reference_image)["relative_rmse"]
    video, duration, frames = encode_video(out, records, width * 4, height * 4,
                                           args.fps, ffmpeg)
    manifest = {**common, "renderers": records,
                "reference": {"renderer": "Mitsuba", "spp": args.reference_spp,
                              "seed": reference_seed, "render_ms": reference_ms,
                              "image": reference_path.name,
                              "note": "Independent high-spp Mitsuba reference; implementation differences remain."},
                "video": video.name,
                "video_duration_seconds": duration, "video_frames": frames, "fps": args.fps}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"manifest": str(out / "manifest.json"), "video": str(video),
                      "duration_seconds": duration, "frames": frames}, indent=2))


if __name__ == "__main__":
    main()
