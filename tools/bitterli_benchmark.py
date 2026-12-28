"""Reproducible CPU/DXR benchmark from Bitterli's CC0 Mitsuba 3 Bedroom."""
import argparse
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import time
import shutil
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

import numpy as np
from PIL import Image
from mitsuba_to_rt import point, transform, fmt, vector
from pfm import read_pfm

URL = "https://benedikt-bitterli.me/resources/mitsuba/bedroom.zip"
SHA = "4822faa52b80ec3bc2b08f5bb7714565614444709f46d7630c203a9f16faad3f"


def prepare(archive, dest, size, closed, room="bedroom", digest=SHA, height=None):
    if hashlib.sha256(archive.read_bytes()).hexdigest() != digest:
        raise ValueError(f"{room} archive differs from pinned release")
    with zipfile.ZipFile(archive) as z:
        for item in z.namelist():
            if item.startswith((f"{room}/models/", f"{room}/textures/")) or item in (
                    f"{room}/LICENSE.txt", f"{room}/scene_v3.xml"):
                z.extract(item, dest)
    folder = dest / room
    root = ET.parse(folder / "scene_v3.xml").getroot()
    matrix = transform(root.find("sensor/transform"))
    camera = point(matrix, [0, 0, 0])+point(matrix, [0, 0, 1])+point(matrix, [0, 1, 0], 0)
    fov = root.find("sensor/float[@name='fov']").get("value") if room != "bedroom" else "65"
    lines = [f"size {size} {height or size*9//16}", "camera " + fmt(camera) + " " + fov]
    for entry in root.findall("bsdf"):
        if room != "bedroom":
            name = next(node.get("id") for node in entry.iter("bsdf") if node.get("id"))
            while entry.find("bsdf") is not None:
                entry = entry.find("bsdf")
        else:
            name = entry.attrib["id"]
        b = entry[0] if entry.get("type") == "twosided" else entry
        kind = b.get("type")
        texture = b.find("texture")
        if texture is not None:
            material = "diffuse 1 1 1"
        elif kind in ("diffuse", "plastic", "roughplastic"):
            material = "diffuse " + fmt(vector(b.find("rgb").get("value")))
        elif kind == "conductor":
            material = "mirror 1 1 1"
        elif kind == "roughconductor":
            rgb = {c.get("name"): np.array(vector(c.get("value"))) for c in b.findall("rgb")}
            n, k = rgb["eta"], rgb["k"]
            f0 = rgb["specular_reflectance"]*((n-1)**2+k*k)/((n+1)**2+k*k)
            material = "ggx " + fmt(f0) + " " + str(max(.125, float(b.find("float[@name='alpha']").get("value"))))
        elif kind in ("dielectric", "roughdielectric", "thindielectric"):
            material = "glass 1 1 1 1.5"
        elif kind == "mask":
            material = "diffuse 0.531049 0.531049 0.531049"
        else:
            raise ValueError(kind)
        lines.append(f"material {name} {material}")
        if texture is not None:
            source = folder / texture.find("string[@name='filename']").get("value")
            with Image.open(source) as im:
                im.thumbnail((1024, 1024))
                x = np.asarray(im.convert("RGB"), dtype=np.float32)/255
            linear = np.where(x <= .04045, x/12.92, ((x+.055)/1.055)**2.4)
            h, w = x.shape[:2]
            (folder / (name+".pfm")).write_bytes(f"PF\n{w} {h}\n-1.0\n".encode()+linear[::-1].astype("<f4").tobytes())
            lines.append(f"albedo-map {name} {name}.pfm")
    for index, shape in enumerate(root.findall("shape")):
        m = transform(shape.find("transform"))
        if shape.get("type") == "obj":
            filename = shape.find("string").get("value")
            name = shape.find("ref").get("id")
            if name == "CurtainsBSDF" and not closed:
                continue
            lines.append(f"obj {name} {filename} " + fmt(sum(m[:3], [])))
        else:
            emission = vector(shape.find("emitter/rgb").get("value"))
            lines.append(f"material lamp{index} light " + fmt(emission))
            lines.append(f"quad lamp{index} " + fmt(point(m, [-1,-1,0])+point(m,[2,0,0],0)+point(m,[0,2,0],0)))
    scene = folder / (room+".rt")
    scene.write_text("\n".join(lines)+"\n")
    return scene


def errors(image, reference):
    if reference.shape != image.shape:
        raise ValueError("reference resolution mismatch")
    h, w = image.shape[:2]
    delta = np.abs((image-reference) @ np.array([.2126, .7152, .0722]))
    return {region: dict(mae=float(a.mean()), p99=float(np.percentile(a, 99)))
            for region, a in (("full", delta), ("center", delta[h//4:3*h//4, w//4:3*w//4]))}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seed", type=int, default=0, help="first seed, incremented for each repeat")
    p.add_argument("--reference", type=Path, help="linear PFM at matching size, depth and scene variant")
    p.add_argument("--compact-faces", action="store_true", help="use one DXR triangle per OBJ triangle")
    p.add_argument("--opaque-curtains", action="store_true", help="keep curtain meshes as opaque diffuse")
    p.add_argument("--archive", type=Path, help="existing official ZIP, otherwise fetch into output")
    p.add_argument("--output", type=Path, required=True, help="new directory")
    for name in ("cpu", "dxr"):
        p.add_argument("--" + name, type=Path, help="path to renderer")
    for key, value in (("size", 320), ("spp", 32), ("depth", 8), ("repeats", 3)):
        p.add_argument("--" + key, type=int, default=value)
    args = p.parse_args()
    if min(args.size, args.spp, args.depth, args.repeats) < 1:
        p.error("all numeric parameters must be positive")
    if args.size % 16:
        p.error("--size is the 16:9 film width and must be divisible by 16")
    dest = args.output.resolve()
    dest.mkdir(parents=True)
    archive = args.archive or dest / "bedroom.zip"
    if not args.archive:
        curl = shutil.which("curl")
        if curl:
            subprocess.run([curl, "--disable", "--fail", "--location", "--proto", "=https",
                            "--max-time", "180", "--max-filesize", "67108864", "--silent",
                            "--show-error", "--output", archive, URL], check=True)
        else:
            with urllib.request.urlopen(URL, timeout=60) as response:
                archive.write_bytes(response.read(64*1024*1024))
    scene = prepare(archive, dest, args.size, args.opaque_curtains)
    report = dict(source=URL, sha256=SHA, author="SlykDrako", license="CC0",
                  width=args.size, height=args.size*9//16, opaque_curtains=args.opaque_curtains, spp=args.spp, depth=args.depth, filter="box", runs={})
    report["compact_faces"] = args.compact_faces
    images = {}
    if not 0 <= args.seed <= 2**32-args.repeats:
        p.error("seed range must fit unsigned 32-bit")
    if args.reference:
        reference = read_pfm(args.reference)
        report["reference_sha256"] = hashlib.sha256(args.reference.read_bytes()).hexdigest()
    for name, exe in (("cpu", args.cpu), ("dxr", args.dxr)):
        if not exe:
            continue
        runs = []
        for seed in range(args.seed, args.seed+args.repeats):
            path = dest / f"{name}-{seed}.pfm"
            extra = ["--compact-faces"] if args.compact_faces and name == "dxr" else []
            start = time.perf_counter()
            subprocess.run([exe.resolve(), scene, path, str(args.spp), str(seed), str(args.depth), *extra], check=True)
            wall = time.perf_counter()-start
            image = read_pfm(path)
            if image.shape != (args.size*9//16, args.size, 3) or image.mean() <= 0:
                raise ValueError("invalid benchmark image")
            if seed == args.seed:
                images[name] = np.zeros_like(image)
            images[name] += image/args.repeats
            stats = json.loads(path.with_suffix(".pfm.json").read_text())
            timings = {k: stats[k] for k in ("scene_load_ms", "geometry_ms", "render_ms", "build_ms", "gpu_dispatch_ms",
                                             "gpu_as_build_ms", "triangle_upload_ms", "vertex_bytes",
                                             "triangle_blas_alloc_bytes", "adapter") if k in stats}
            if args.reference:
                timings["linear_y"] = errors(image, reference)
            runs.append(dict(**timings, seed=seed, wall_seconds=wall, mean_rgb=image.mean(axis=(0, 1)).tolist()))
        report["runs"][name] = dict(samples=runs, median_wall_seconds=statistics.median(
            r["wall_seconds"] for r in runs))
        if args.reference:
            report["runs"][name]["mean_image_linear_y"] = errors(images[name], reference)
    if len(images) == 2:
        report["linear_rgb_rmse_between_means"] = float(np.sqrt(np.mean((images["cpu"]-images["dxr"])**2)))
    (dest / "benchmark.json").write_text(json.dumps(report, indent=2))
    print(dest / "benchmark.json")


if __name__ == "__main__":
    main()
