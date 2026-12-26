"""Render the shared .rt scene using Mitsuba 3 and compare linear PFM images."""
import argparse
import json
import math
from pathlib import Path
import time

import numpy as np

if __package__:
    from .pfm import read_pfm
else:
    from pfm import read_pfm


def append_solid_triangle(scene, name, p, b, c):
    points = np.asarray((p, b, c), dtype=np.float64)
    cross = np.cross(points[1] - points[0], points[2] - points[0])
    if not np.all(np.isfinite(points)) or not np.all(np.isfinite(cross)) or not np.any(cross != 0):
        raise ValueError("solid dimensions collapse or overflow at this center")
    scene["shapes"].append(("triangle", name,
                            np.concatenate((points[0], points[1]-points[0], points[2]-points[0])).tolist()))


def scene_lines(path, active=()):
    """Expand nested .rt includes, resolving each path from its source file."""
    path = Path(path).resolve()
    if path in active:
        raise ValueError(f"scene include cycle: {path}")
    if len(active) >= 64:
        raise ValueError("scene include depth exceeds 64 files")
    active = (*active, path)
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        fields = line.split("#", 1)[0].split()
        if fields and fields[0] == "include":
            if len(fields) != 2:
                raise ValueError(f"{path}: include requires one file path")
            yield from scene_lines(path.parent / fields[1], active)
        else:
            yield line


def read_scene(path):
    scene = {"materials": {}, "shapes": []}
    for line in scene_lines(path):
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
        elif op == "box":
            if len(a) != 7:
                raise ValueError("box requires material, center and size")
            name = a[0]
            center, size = np.asarray(list(map(float, a[1:4]))), np.asarray(list(map(float, a[4:7])))
            if not np.all(np.isfinite(center)) or not np.all(np.isfinite(size)) or np.any(size <= 0):
                raise ValueError("box requires finite center and positive finite size")
            h = size * .5
            v = [center + h*np.array(q) for q in [(-1,-1,-1),(1,-1,-1),(1,1,-1),(-1,1,-1),
                                                   (-1,-1,1),(1,-1,1),(1,1,1),(-1,1,1)]]
            for f in ((0,3,2,1),(4,5,6,7),(0,1,5,4),(3,7,6,2),(0,4,7,3),(1,2,6,5)):
                for ids in ((f[0],f[1],f[2]),(f[0],f[2],f[3])):
                    p, b, c = (v[j] for j in ids)
                    append_solid_triangle(scene, name, p, b, c)
        elif op == "cylinder":
            if len(a) != 7:
                raise ValueError("cylinder requires material, center, radius, height and segments")
            name = a[0]
            vals = list(map(float, a[1:7]))
            if not np.all(np.isfinite(vals)):
                raise ValueError("cylinder requires finite center, radius and height, plus segments")
            center = np.asarray(vals[:3]); radius, height = vals[3:5]
            if radius <= 0 or height <= 0 or not vals[5].is_integer() or not 3 <= vals[5] <= 512:
                raise ValueError("invalid cylinder radius, height or segment count")
            segments = int(vals[5]); y0, y1 = center[1]-height/2, center[1]+height/2
            def point(i, y):
                if i == segments:
                    return np.array((center[0]+radius, y, center[2]))
                angle = 2*math.pi*i/segments
                return np.array((center[0]+radius*math.cos(angle), y, center[2]+radius*math.sin(angle)))
            def add(p, b, c):
                append_solid_triangle(scene, name, p, b, c)
            for i in range(segments):
                b0,t0,b1,t1 = point(i,y0),point(i,y1),point(i+1,y0),point(i+1,y1)
                add(b0,t0,b1); add(b1,t0,t1)
                cb,ct = np.array((center[0],y0,center[2])),np.array((center[0],y1,center[2]))
                add(cb,b0,b1); add(ct,t1,t0)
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
                props["emitter"] = mi.load_dict({"type": "area", "radiance": value})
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
