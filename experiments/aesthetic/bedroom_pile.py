"""Geometry for the untransformed Bitterli Bedroom meshes (metres)."""
import numpy as np


def mesh(path):
    lines = path.read_text().splitlines()
    ids = [i for i, line in enumerate(lines) if line.startswith("v ")]
    v = np.array([lines[i].split()[1:4] for i in ids], float)
    f = np.array([[int(g.split("/")[0])-1 for g in s.split()[1:]]
                  for s in lines if s.startswith("f ")])
    return lines, ids, v, f


def supports(source, target, out):
    lines, ids, v, f = mesh(source)
    floor = v[f][v[f][:, :, 1].max(axis=1) < .0001]
    # Each flat sole has two triangles sharing the diagonal.
    bounds = np.stack([floor.min(1), floor.max(1)], axis=1)[:, :, [0, 2]]
    if not len(bounds) or len(bounds)%2 or not np.allclose(
            bounds[::2], bounds[1::2], atol=2e-6, rtol=0):
        raise ValueError("unexpected Bedroom foot topology")
    boxes = .5*(bounds[::2]+bounds[1::2])
    height = .0016
    for i, (x, y, z) in zip(ids, v):
        if y < .0021:
            lines[i] = f"v {x:.9g} {max(0., y)+height:.9g} {z:.9g}"
    target.write_text("\n".join(lines)+"\n")
    for lo, hi in boxes:
        x, z = lo+.004
        w, d = hi-lo-.008
        if min(w, d) <= 0:
            raise ValueError("undersized foot")
        # Four side walls, capped by the existing floor and metal underside.
        for a, b, u, t in [(x,z,w,0), (x+w,z,0,d), (x+w,z+d,-w,0), (x,z+d,0,-d)]:
            out.append(f"quad FeltPad {a} 0 {b} 0 {height} 0 {u} 0 {t}")


def tufts(source, target, count, rng):
    _, _, v, f = mesh(source)
    tri = v[f]
    cross = np.cross(tri[:, 1]-tri[:, 0], tri[:, 2]-tri[:, 0])
    area = np.linalg.norm(cross, axis=1)
    # Sample by surface area, including vertical hems but not the underside.
    weights = np.where(cross[:, 1] > -.45*area, area, 0.)
    index = rng.choice(len(f), count, p=weights/weights.sum())
    normal = cross[index]/area[index, None]
    root = np.einsum("ij,ijk->ik", rng.dirichlet([1, 1, 1], count), tri[index])
    side = np.cross(normal, rng.standard_normal(root.shape))
    side /= np.maximum(1e-12, np.linalg.norm(side, axis=1, keepdims=True))
    lean = np.cross(side, normal)
    length = rng.uniform(.0006, .0024, (count, 1))
    half = side*rng.uniform(.000055, .00014, (count, 1))
    mid = root+length*(.58*normal+.18*lean)
    tip = root+length*(.83*normal+.65*lean)
    root -= .00003*normal
    vertices = np.stack([root-half, root+half, mid-.63*half, mid+.63*half, tip], axis=1)
    faces = np.arange(count)[:, None, None]*5+np.array([[1,2,3], [3,2,4], [3,4,5]])
    with target.open("w") as file:
        np.savetxt(file, vertices.reshape(-1, 3), fmt="v %.9g %.9g %.9g")
        np.savetxt(file, faces.reshape(-1, 3), fmt="f %d %d %d")


def add_details(scene, seed, pile, pads):
    rng = np.random.default_rng(seed)
    lines, extra = [], []
    if pads:
        extra.append("material FeltPad diffuse .074 .062 .05")
    if pile:
        extra.extend(["material Tuft fabric .76 .79 .84 .5", "surface-detail Tuft pile"])
    for line in scene.read_text().splitlines():
        t = line.split()
        if t[:1] == ["obj"]:
            src = scene.parent/t[2]
            if pads and t[1] == "StainlessSmoothBSDF" and src.stem in {
                    "Mesh028", "Mesh029", "Mesh024", "Mesh045", "Mesh005"}:
                t[2] = "padded-"+src.name
                supports(src, scene.parent/t[2], extra)
                line = " ".join(t)
            if pile and t[1] == "BedsheetsBSDF":
                name = "tufts-"+src.name
                tufts(src, scene.parent/name, 12000 if "041" in name else 2000, rng)
                extra.append(f"obj Tuft {name}")
        lines.append(line)
    scene.write_text("\n".join(lines+extra)+"\n")
