"""Render the shared .rt scene using Mitsuba 3 and compare linear PFM images."""
import argparse
import json
import math
from pathlib import Path
import time

import numpy as np


def read_scene(path):
    scene = {"materials": {}, "shapes": []}
    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        w = line.split("#", 1)[0].split()
        if not w:
            continue
        op, a = w[0], w[1:]
        if op == "size":
            scene["size"] = list(map(int, a))
        elif op == "camera":
            v = list(map(float, a))
            scene["camera"] = (v[:3], v[3:6], v[6:9], v[9])
        elif op == "material":
            scene["materials"][a[0]] = (a[1], list(map(float, a[2:5])),
                                          float(a[5]) if len(a) > 5 else None)
        elif op == "medium":
            v = list(map(float, a))
            scene["medium"] = (v[0], v[1], v[2], v[3:6], v[6:9])
        elif op in ("sphere", "quad", "triangle"):
            scene["shapes"].append((op, a[0], list(map(float, a[1:]))))
        else:
            raise ValueError(f"Unknown scene command {op}")
    return scene


def mitsuba_scene(scene, mi, max_depth, batch_triangles=False, *, spectra=None, responses=None):
    width, height = scene["size"]
    eye, target, up, fov = scene["camera"]
    rgb = lambda c: {"type": "rgb", "value": c}
    d = {
        "type": "scene",
        "integrator": {"type": "volpath" if "medium" in scene else "path",
                       "max_depth": max_depth, "rr_depth": 100000},
        "sensor": {
            "type": "perspective", "fov": fov, "fov_axis": "x",
            "to_world": mi.ScalarTransform4f.look_at(origin=eye, target=target, up=up),
            "sampler": {"type": "independent", "sample_count": 1},
            "film": {"type": "hdrfilm", "width": width, "height": height,
                     "pixel_format": "rgb", "component_format": "float32",
                     "rfilter": {"type": "box"}},
        },
    }
    if responses is not None:
        d["sensor"]["film"] = {"type": "specfilm", "width": width, "height": height,
                               "rfilter": {"type": "box"}, **responses}
    groups = {}
    if batch_triangles:
        for shape, name, values in scene["shapes"]:
            if shape == "triangle":
                groups.setdefault(name, []).append(values)
    for i, (shape, name, values) in enumerate(scene["shapes"]):
        if batch_triangles and shape == "triangle" and name not in groups:
            continue
        kind, color, ior = scene["materials"][name]
        obj = {"type": "sphere"}
        if shape == "sphere":
            obj.update(center=values[:3], radius=values[3])
        else:
            p, u, v = (np.asarray(values[j:j+3]) for j in (0, 3, 6))
            normal = np.cross(u, v)
            normal /= np.linalg.norm(normal)
            matrix = np.eye(4)
            matrix[:3, 0] = u / 2
            matrix[:3, 1] = v / 2
            matrix[:3, 2] = normal
            matrix[:3, 3] = p + (u + v) / 2
            obj = {"type": "rectangle", "to_world": mi.ScalarTransform4f(matrix)}
        if kind.startswith("ggx"):
            kind=kind.split(":")[0]
        value = spectra[name] if spectra is not None else rgb(color)
        if kind == "diffuse":
            bsdf = {"type": "diffuse", "reflectance": value}
            if shape != "sphere":
                bsdf = {"type": "twosided", "material": bsdf}
        elif kind in ("ggx1", "ggx"):
            bsdf = {"type": "roughconductor", "material": "none", "distribution": "ggx",
                    "alpha": 1. if kind=="ggx1" else ior, "specular_reflectance": value}
            if shape != "sphere":
                bsdf = {"type": "twosided", "material": bsdf}
        elif kind == "mirror":
            # eta=0 gives unit Fresnel reflectance for this ideal mirror model.
            bsdf = {"type": "conductor", "eta": 0.0, "k": 1.0,
                    "specular_reflectance": value}
            if shape != "sphere":
                bsdf = {"type": "twosided", "material": bsdf}
        elif kind == "glass":
            bsdf = {"type": "dielectric", "int_ior": ior, "ext_ior": 1.0,
                    "specular_reflectance": value,
                    "specular_transmittance": value}
        elif kind == "light":
            bsdf = {"type": "diffuse", "reflectance": 0.0}
            obj["emitter"] = {"type": "area", "radiance": value}
        else:
            raise ValueError(kind)
        if shape == "triangle":
            p, u, v = (np.asarray(values[j:j+3]) for j in (0, 3, 6))
            props = mi.Properties()
            props["bsdf"] = mi.load_dict(bsdf)
            if kind == "light":
                raise ValueError("emissive triangles are unsupported")
            vertices = np.asarray(groups.pop(name, [values])).reshape(-1, 3, 3)
            vertices[:, 1:] += vertices[:, :1]
            count = len(vertices)
            mesh = mi.Mesh(f"triangle_{i}", count*3, count, props)
            params = mi.traverse(mesh)
            params["vertex_positions"] = vertices.astype(np.float32).ravel()
            params["faces"] = np.arange(count*3, dtype=np.uint32)
            params.update()
            d[f"shape_{i}"] = mesh
        else:
            obj["bsdf"] = bsdf
            d[f"shape_{i}"] = obj
    if "sphere_grid" in scene:
        n, rows, dx = scene["sphere_grid"]
        prototypes = [i for i,(shape,_,_) in enumerate(scene["shapes"]) if shape=="sphere"]
        assert len(prototypes)==1
        sphere = d.pop(f"shape_{prototypes[0]}")
        spread = scene.get("spread", False)
        group = {"type": "shapegroup"}
        for i in range(n):
            center = list(sphere["center"])
            center[int(spread)] += ((i+.5)/n-.5)*1.75
            group[f"s{i}"] = dict(sphere, center=center)
        d["row"] = group
        for j in range(n):
            offset = ((j+.5)/n-.5)*1.75
            moved = (j*97 % n if spread else j) < rows
            trans = [offset, 0, 0] if spread else [0, offset, 0]
            trans[0] += dx if moved else 0
            d[f"row_{j}"] = {"type": "instance", "shape": {"type":"ref","id":"row"},
                "to_world": mi.ScalarTransform4f.translate(trans)}
    if "medium" in scene:
        absorption, scattering, g, lo, hi = scene["medium"]
        lo, hi = np.asarray(lo), np.asarray(hi)
        matrix = np.eye(4)
        matrix[:3, :3] = np.diag((hi - lo) / 2)
        matrix[:3, 3] = (hi + lo) / 2
        extinction = absorption + scattering
        d["fog"] = {
            "type": "cube", "to_world": mi.ScalarTransform4f(matrix),
            "bsdf": {"type": "null"},
            "interior": {"type": "homogeneous", "sigma_t": extinction,
                         "albedo": scattering / extinction if extinction else 0.0,
                         "phase": {"type": "hg", "g": g}},
        }
        if "density" in scene:
            rho = np.asarray(scene["density"], dtype=np.float32)
            # Gridvolume samples at texel centers. Map the outer nodes to the box faces.
            step = (hi-lo)/(np.array(rho.shape[::-1])-1)
            transform = np.eye(4)
            transform[:3, :3] = np.diag(hi-lo+step)
            transform[:3, 3] = lo-step/2
            fog = d["fog"]["interior"]
            fog.update(type="heterogeneous", sigma_t={
                "type": "gridvolume", "grid": mi.VolumeGrid(rho*extinction),
                "filter_type": "trilinear", "to_world": mi.ScalarTransform4f(transform)})
    # Keep shapes separate so their surface and medium boundaries stay explicit.
    return mi.load_dict(d, optimize=False)


def write_pfm(path, image):
    image = np.asarray(image, dtype="<f4")
    if image.ndim != 3 or image.shape[2] != 3:
        raise ValueError(f"Expected HxWx3, got {image.shape}")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as f:
        f.write(f"PF\n{image.shape[1]} {image.shape[0]}\n-1.0\n".encode("ascii"))
        f.write(image[::-1].tobytes())


def read_pfm(path):
    with Path(path).open("rb") as f:
        if f.readline().strip() != b"PF":
            raise ValueError("Expected RGB PFM")
        w, h = map(int, f.readline().split())
        scale = float(f.readline())
        data = np.fromfile(f, dtype="<f4" if scale < 0 else ">f4")
    return data.reshape(h, w, 3)[::-1].astype(np.float64) * abs(scale)


def metrics(image, ref):
    if image.shape != ref.shape:
        raise ValueError(f"Image shapes differ {image.shape} vs {ref.shape}")
    delta = image - ref
    mse = float(np.mean(delta ** 2))
    denom = float(np.mean(ref ** 2))
    return {"mse": mse, "rmse": math.sqrt(mse),
            "relative_rmse": math.sqrt(mse / denom) if denom else None,
            "mean_rgb_error": np.mean(delta, axis=(0, 1)).tolist()}


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    ref = sub.add_parser("render")
    ref.add_argument("scene")
    ref.add_argument("output")
    ref.add_argument("--spp", type=int, default=128)
    ref.add_argument("--seed", type=int, default=1)
    ref.add_argument("--depth", type=int, default=8)
    ref.add_argument("--variant", default="scalar_rgb")
    cmp = sub.add_parser("compare")
    cmp.add_argument("image")
    cmp.add_argument("reference")
    args = parser.parse_args()
    if args.command == "compare":
        print(json.dumps(metrics(read_pfm(args.image), read_pfm(args.reference)), indent=2))
        return
    import mitsuba as mi
    mi.set_variant(args.variant)
    scene = mitsuba_scene(read_scene(args.scene), mi, args.depth)
    start = time.perf_counter()
    image = np.array(mi.render(scene, spp=args.spp, seed=args.seed))
    elapsed = time.perf_counter() - start
    write_pfm(args.output, image)
    print(json.dumps({"mitsuba": mi.__version__, "variant": args.variant,
                      "spp": args.spp, "seed": args.seed, "depth": args.depth,
                      "render_seconds": elapsed}, indent=2))


if __name__ == "__main__":
    main()
