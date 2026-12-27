"""Bedroom-specific bedding displacement and a distant procedural daylight landscape."""
import numpy as np


def smooth(t):
    a = np.clip(t, 0, 1)
    return a*a*(3-2*a)


def inflate(points, normals, faces, quilt):
    # Weld only the calculation indices. OBJ records at UV seams stay separate.
    xyz, inverse = np.unique(points, axis=0, return_inverse=True)
    original = points[faces]
    before = np.cross(original[:, 1]-original[:, 0], original[:, 2]-original[:, 0])
    inverse = inverse.ravel()
    normal = np.zeros_like(xyz)
    np.add.at(normal, inverse, normals)
    normal /= np.maximum(np.linalg.norm(normal, axis=1)[:, None], 1e-10)
    x, y, z = xyz.T
    if not quilt:
        y += .036*smooth((y-.435)/.12)
    else:
        # The shell has two skins roughly 2 mm apart. Inflate the upper skin,
        # easing into the vertical drop, and bring the underside toward the bed.
        crown = smooth((.702-np.abs(x-.012))/.13)
        w = crown*smooth((y-.413)/.036)*smooth((z+.411)/.078)
        face = smooth(.5+.54*normal[:, 1])
        wave = np.sin(7*x+3*z)+.52*np.sin(16*z-6*x)
        folds = np.cos(39*x+2*wave+5*z)*np.sin(22*z+wave)
        crease = np.exp(-((z-.50+.05*np.cos(8*x))/.04)**2)
        seam = smooth((.724-z)/.09)*smooth((z+.435)/.07)
        upper = .014+seam*(.027+.007*wave+.005*folds-.014*crease)
        lower = -.82*np.maximum(0, y-.434)
        y += w*(face*upper+(1-face)*lower)
    tri = inverse[faces]
    a, b, c = xyz[tri].transpose(1, 0, 2)
    area = np.cross(b-a, c-a)
    if np.any(np.sum(area*before, axis=1) <= 0):
        raise ValueError("degenerate or reversed bedding triangle")
    updated = np.zeros_like(xyz)
    for corner in tri.T:
        np.add.at(updated, corner, area)
    length = np.linalg.norm(updated, axis=1)
    valid = length > 1e-12
    normal[valid] = updated[valid]/length[valid, None]
    return xyz[inverse], normal[inverse]


def loft(source, target):
    """Inflate Bedroom bedding while preserving UV seams."""
    lines = source.read_text().splitlines()
    positions, normals, faces = [], [], []
    for i, line in enumerate(lines):
        if line.startswith("v "):
            positions.append(i)
        elif line.startswith("vn "):
            normals.append(i)
        elif line.startswith("f "):
            faces.append([int(g.split("/")[0])-1 for g in line.split()[1:]])
            for group in line.split()[1:]:
                if group.split("/")[0] != group.split("/")[-1]:
                    raise ValueError("expected matching Bedroom vertex and normal indices")
    if not positions or len(positions) != len(normals):
        raise ValueError("expected Bedroom sheet normals")
    def read(ids):
        return np.array([lines[i].split()[1:] for i in ids], dtype=float)
    points, n = read(positions), read(normals)
    quilt = source.name == "Mesh041.obj"
    points, n = inflate(points, n, np.asarray(faces), quilt)
    for indices, prefix, data in ((positions, "v", points), (normals, "vn", n)):
        for i, row in zip(indices, data):
            lines[i] = prefix+" "+" ".join(f"{c:.9g}" for c in row)
    target.write_text("\n".join(lines)+"\n")


def landscape(seed, width=2048):
    """Equirectangular linear radiance relative to the window emission scale."""
    import cv2
    rng = np.random.default_rng([seed, 711])
    height = width//2
    angle = ((np.arange(width)+.5)/width-.5)*2*np.pi
    elevation = (.5-(np.arange(height)+.5)/height)*np.pi
    # Plane-parallel Rayleigh and aerosol optical depths. Clamp the horizon path.
    mu = np.maximum(.07, np.sin(elevation))[:, None]
    tau = np.array([5.8e-6, 13.5e-6, 33.1e-6])*8000 + .055
    air = 1-np.exp(-tau/mu)
    sky = (.24+.73*air)*np.array([.57, .79, 1.])
    rgb = np.repeat(sky[:, None, :], width, axis=1).astype(np.float32)

    def noise(rows, cols):
        grid = rng.standard_normal((rows, cols)).astype(np.float32)
        grid[:, -1] = grid[:, 0]
        return cv2.resize(grid, (width, height), interpolation=cv2.INTER_CUBIC)

    clouds = sum(noise(30*k, 16*k)/k**.72 for k in (1, 2, 4, 8, 16))
    rgb += (.95-rgb)*(.49*smooth((clouds+.2)/2.4))[..., None]
    ground = np.array([.34, .30, .24])
    # Back to front. Distant slopes lose contrast through atmospheric haze.
    for layer, (base, amplitude, distance) in enumerate(((.054, .042, 12500),
                                                          (.009, .036, 6300),
                                                          (-.045, .029, 1900),
                                                          (-.104, .037, 330))):
        ridge = sum(np.sin(angle*k+rng.uniform(0, 2*np.pi))*(7/k)**.75
                    for k in (7, 13, 29, 57, 113, 237, 503))
        horizon = base+amplitude*ridge
        if layer >= 2:
            # Vary tree height and width along the nearest two ridgelines.
            for j in range(width//2):
                c = rng.integers(width)
                size = rng.uniform(.004, .014)*(layer-1)
                offsets = np.arange(-4, 5)
                idx = (c+offsets)%width
                horizon[idx] = np.maximum(horizon[idx], base+amplitude*ridge[c]+size-.008*np.abs(offsets))
        depth = horizon[None, :]-elevation[:, None]
        transmission = np.exp(-distance*np.array([.000067, .000088, .000128]))
        texture = noise(80, 173)+.7*noise(270, 520)+.4*noise(600, 950)
        forest = np.clip(.83+.29*texture, .3, 1.8)[..., None]*np.array([.023, .042, .018])
        haze = np.array([.24, .34, .50])
        color = transmission*forest+(1-transmission)*haze
        # Ground far below the view still contributes to diffuse room lighting.
        color += (ground-color)*smooth((-elevation-.17)/.32)[:, None, None]
        rgb += (color-rgb)*smooth(depth*width/(2*np.pi)+.5)[..., None]
    return np.clip(rgb, 0, 1)


def prepare(scene, seed, bedding, fibers, outside, save):
    folder = scene.parent
    result = []
    if outside:
        save(folder/"outside-valley.pfm", landscape(seed))
    windows = set()
    for line in scene.read_text().splitlines():
        t = line.split()
        if bedding and t[:2] == ["obj", "BedsheetsBSDF"]:
            src = folder/t[2]
            if src.name in ("Mesh034.obj", "Mesh041.obj", "Mesh068.obj"):
                t[2] = "loft-"+src.name
                loft(src, folder/t[2])
                line = " ".join(t)
        if fibers and t[:3] == ["material", "BedsheetsBSDF", "diffuse"]:
            line = "material BedsheetsBSDF fabric "+" ".join(t[3:])+" 0.38"
        if outside and t and t[0] == "material" and t[2] == "light":
            windows.add(t[1])
        if t and t[0] == "surface-detail" and (t[1] in windows or (fibers and t[1] == "BedsheetsBSDF")):
            continue
        result.append(line)
    if fibers:
        result.append("surface-detail BedsheetsBSDF fiber")
    for name in sorted(windows):
        result.extend([f"albedo-map {name} outside-valley.pfm", f"surface-detail {name} panorama"])
    scene.write_text("\n".join(result)+"\n")
