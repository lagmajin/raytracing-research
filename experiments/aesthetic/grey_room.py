"""The Grey & White Room by Wig42, CC BY 3.0. See docs/aesthetic/grey-room.md."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile

os.environ["OPENCV_IO_ENABLE_OPENEXR"] = "1"
import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"tools"))
from mitsuba_to_rt import point, transform, fmt, vector
from pfm import read_pfm
from preview import display

SHA = "e028f7148c18355b1141e148439f371330b9499d4fab85491eca9b52c59728be"


def save(path, x):
    h, w = x.shape[:2]
    path.write_bytes(f"PF\n{w} {h}\n-1.0\n".encode()+x[::-1].astype("<f4").tobytes())


def leaves(source, dest, mask):
    # This release uses aligned vertex/UV/normal indices. Subdivide in
    # barycentric space before clipping the signed opacity at the contour.
    attrs = {"v": [], "vt": [], "vn": []}
    faces = []
    for line in source.read_text().splitlines():
        fields = line.split()
        if not fields:
            continue
        if fields[0] in attrs:
            attrs[fields[0]].append(list(map(float, fields[1:])))
        elif fields[0] == "f":
            ids = [list(map(int, token.split("/"))) for token in fields[1:]]
            if len(ids) != 3 or any(len(set(row)) != 1 for row in ids):
                raise ValueError("unexpected leaf mesh")
            faces.append([row[0]-1 for row in ids])
    tri = np.column_stack(list(attrs.values()))[faces]
    for _ in range(3):
        a, b, c = tri.transpose(1, 0, 2)
        ab, bc, ca = (a+b)/2, (b+c)/2, (c+a)/2
        tri = np.array([[a,ab,ca],[ab,b,bc],[ca,bc,c],[ab,bc,ca]]).transpose(0,2,1,3).reshape(-1,3,8)
    # OBJ V starts at the bottom, image rows at the top.
    uv = tri[:,:,3:5].copy()
    uv[:,:,1] = 1-uv[:,:,1]
    xy = (uv*np.array(mask.shape[::-1])-.5).astype(np.float32)
    # OpenCV remap has a 32767-row limit.
    alpha = np.concatenate([cv2.remap(mask, block, None, cv2.INTER_LINEAR,
                                      borderMode=cv2.BORDER_WRAP)
                            for block in np.array_split(xy, 2)])-.5
    result = list(tri[(alpha >= 0).all(axis=1)])
    for i in np.flatnonzero((alpha.min(axis=1)<0) & (alpha.max(axis=1)>=0)):
        poly = []
        for j in range(3):
            a, b = alpha[i,j-1], alpha[i,j]
            if (a >= 0) != (b >= 0):
                poly.append(tri[i,j-1]+(tri[i,j]-tri[i,j-1])*(a/(a-b)))
            if b >= 0:
                poly.append(tri[i,j])
        for j in range(2,len(poly)):
            result.append([poly[0],poly[j-1],poly[j]])
    data = np.asarray(result).reshape(-1,8)
    data[:,5:] /= np.linalg.norm(data[:,5:],axis=1,keepdims=True)
    data, ids = np.unique(data, axis=0, return_inverse=True)
    with dest.open("w") as f:
        for tag, part in (("v",data[:,:3]),("vt",data[:,3:5]),("vn",data[:,5:])):
            np.savetxt(f, part, fmt=tag+" "+" ".join(["%.9g"]*part.shape[1]))
        for face in ids.reshape(-1,3)+1:
            f.write("f "+" ".join(f"{j}/{j}/{j}" for j in face)+"\n")


def upholstery(source, dest):
    """Replace collapsed sofa UVs with a metre-scale chart per dominant plane."""
    lines = source.read_text().splitlines()
    vertices = np.array([list(map(float, line.split()[1:])) for line in lines if line.startswith("v ")])
    faces = [[list(map(int, item.split("/"))) for item in line.split()[1:]]
             for line in lines if line.startswith("f ")]
    faces = np.asarray(faces)
    a, b, c = vertices[faces[:, :, 0]-1].transpose(1, 0, 2)
    planes = np.abs(np.cross(b-a, c-a)).argmax(axis=1)
    with dest.open("w") as f:
        np.savetxt(f, vertices, fmt="v %.9g %.9g %.9g")
        for axes in ((2, 1), (0, 2), (0, 1)):
            np.savetxt(f, vertices[:, axes], fmt="vt %.9g %.9g")
        for line in lines:
            if line.startswith("vn "):
                f.write(line+"\n")
        for plane, face in zip(planes, faces):
            f.write("f "+" ".join(f"{v}/{v+plane*len(vertices)}/{n}" for v, _, n in face)+"\n")


def weave_map():
    # Periodic yarns in the same 192-period chart as the normal perturbation.
    rng = np.random.default_rng(42)
    phase = (np.arange(1024)+.5)*192/1024
    wave = np.sin(2*np.pi*phase)
    top = wave[:,None]*wave[None,:]
    warp, weft = rng.uniform(-.12, .12, (2,192))[:,phase.astype(int)]
    dye = .86 + .08*top + .5*((1+top)*warp[None,:]+(1-top)*weft[:,None])
    dye += rng.normal(0, .045, dye.shape)
    return np.repeat(np.clip(dye, .52, 1)[...,None], 3, axis=2)


def prepare(folder, size, materials=True):
    sky = cv2.imread(str(folder/"textures/Sky 19.exr"), -1)
    save(folder/"sky.pfm", sky[:,:,:3][:,:,::-1])
    root = ET.parse(folder / "scene_v3.xml").getroot()
    matrix = transform(root.find("sensor/transform"))
    camera = point(matrix, [0, 0, 0])+point(matrix, [0, 0, 1])+point(matrix, [0, 1, 0], 0)
    lines = [f"size {size} {size*9//16}", "camera " + fmt(camera) + " 90", "envmap sky.pfm 1"]
    for entry in root.findall("bsdf"):
        name = entry.attrib["id"]
        b = entry[0] if entry.get("type") == "twosided" else entry
        kind = b.get("type")
        texture = b.find(".//texture[@name='reflectance']") if kind=="mask" else b.find("texture")
        if texture is not None:
            material = "diffuse 1 1 1"
        elif kind in ("roughplastic","diffuse"):
            material = "diffuse " + fmt(vector(b.find("rgb").get("value")))
        elif kind == "conductor":
            material = "mirror 1 1 1"
        elif kind == "roughconductor":
            rgb = {c.get("name"): np.array(vector(c.get("value"))) for c in b.findall("rgb")}
            n, k = rgb["eta"], rgb["k"]
            f0 = rgb["specular_reflectance"]*((n-1)**2+k*k)/((n+1)**2+k*k)
            material = "ggx " + fmt(f0) + " " + str(max(.125, float(b.find("float[@name='alpha']").get("value"))))
        elif kind in ("dielectric", "roughdielectric"):
            material = "glass 1 1 1 1.5"
        else:
            raise ValueError(kind)
        material, detail = {
            "FloorBSDF": ("varnish 1 1 1 .23", "pine-coat"),
            "TableWoodBSDF": ("varnish .8 .83 .86 .17", "pine-coat"),
            "SofaBSDF": ("fabric .83 .83 .81 .45", "linen"),
            "WallsBSDF": ("fabric .1 .1 .1 .5", "measured-paint"),
            "FireplaceGlassBSDF": ("varnish .01 .01 .01 .125", None),
        }.get(name,(material,None))
        lines.append(f"material {name} {material}")
        if detail:
            lines.append(f"surface-detail {name} {detail}")
        if texture is not None:
            source = folder / texture.find("string[@name='filename']").get("value")
            with Image.open(source) as im:
                im.thumbnail((1024, 1024))
                x = np.asarray(im.convert("RGB"), dtype=np.float32)/255
            linear = np.where(x <= .04045, x/12.92, ((x+.055)/1.055)**2.4)
            save(folder/(name+".pfm"),linear)
            lines.append(f"albedo-map {name} {name}.pfm")
    improved = [line.replace("LeavesBSDF diffuse 1 1 1", "LeavesBSDF varnish .62 .81 .49 .42")
                for line in lines]
    improved.append("uv-transform LeavesBSDF 1 -1 0 1")
    baseline = improved.copy() if materials else lines
    if materials:
        changes = {
            "material FloorBSDF varnish 1 1 1 .23": "material FloorBSDF varnish 1 1 1 .26",
            "material TableWoodBSDF varnish .8 .83 .86 .17": "material TableWoodBSDF varnish .8 .83 .86 .19",
            "surface-detail FloorBSDF pine-coat": "surface-detail FloorBSDF satin-wood",
            "surface-detail TableWoodBSDF pine-coat": "surface-detail TableWoodBSDF satin-wood",
            "material SofaBSDF fabric .83 .83 .81 .45": "material SofaBSDF fabric .94 .91 .85 .5",
            "surface-detail SofaBSDF linen": "surface-detail SofaBSDF felt-walk",
        }
        improved = [changes.get(line, line) for line in improved]
        save(folder/"weave.pfm", weave_map())
        improved.extend(["albedo-map SofaBSDF weave.pfm", "cloth-frame SofaBSDF follow", "cloth-sigma-um SofaBSDF 900 1500",
                         "contact-geometry SofaBSDF", "surface-detail LeavesBSDF thin-leaf"])
    mask = np.asarray(Image.open(folder/"textures/leaf_mask.png").convert("L"), dtype=np.float32)/255
    for shape in root.findall("shape"):
        m = transform(shape.find("transform"))
        filename = shape.find("string").get("value")
        name = shape.find("ref").get("id")
        line = f"obj {name} {filename} " + fmt(sum(m[:3], []))
        lines.append(line)
        if name == "LeavesBSDF":
            dest = folder/("cut-"+Path(filename).name)
            leaves(folder/filename, dest, mask)
            line = line.replace(filename,dest.name)
        if materials:
            baseline.append(line)
        if materials and name == "SofaBSDF":
            dest = folder/("woven-"+Path(filename).name)
            upholstery(folder/filename, dest)
            line = line.replace(filename, dest.name)
        improved.append(line)
    for key, data in (("before",baseline),("after",improved)):
        (folder/(key+".rt")).write_text("\n".join(data)+"\n")

def shoulder(rgb, knee=.95, width=.45):
    """Compress bright linear luminance while preserving RGB ratios."""
    y = rgb @ np.array([.2126, .7152, .0722])
    scale = np.ones_like(y)
    bright = y > knee
    scale[bright] = (knee + width*np.log1p((y[bright]-knee)/width))/y[bright]
    return rgb*scale[..., None]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legacy", action="store_true", help="reproduce the first window and leaf comparison")
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--dxr", required=True, type=Path)
    parser.add_argument("--oidn", required=True, type=Path)
    args = parser.parse_args()
    if hashlib.sha256(args.archive.read_bytes()).hexdigest() != SHA:
        parser.error("expected the pinned Mitsuba living-room.zip")
    out = args.output.resolve()
    out.mkdir(parents=True)
    with zipfile.ZipFile(args.archive) as z:
        for name in z.namelist():
            if name.startswith(("living-room/models/", "living-room/textures/")) or name in (
                    "living-room/scene_v3.xml", "living-room/LICENSE.txt"):
                z.extract(name, out)
    folder = out/"living-room"
    prepare(folder, 1920, not args.legacy)
    images = []
    for key in ("before", "after"):
        raw, clean = out/(key+".pfm"), out/(key+"-clean.pfm")
        subprocess.run([args.dxr.resolve(), folder/(key+".rt"), raw, "1024", "42", "10",
                        "--compact-mesh", "--env-nee", "--rr-depth", "4", "--no-stats"], check=True)
        subprocess.run([args.oidn.resolve(), "--hdr", raw, "-o", clean, "-d", "cpu"], check=True)
        rgb = read_pfm(clean)*1.5
        if key == "after" or not args.legacy:
            rgb = shoulder(rgb)
        image = display(rgb, tone_map="aces")
        Image.fromarray(image).save(out/(key+".png"))
        images.append(image)
    Image.fromarray(np.hstack(images)).save(out/"comparison.png")
    crops = [np.hstack([im[120:660, 760:1240] for im in images]),
             np.hstack([im[435:975, :480] for im in images])]
    if not args.legacy:
        crops = [np.hstack([im[y:y+320,x:x+640] for im in images])
                 for x,y in ((1280,460),(640,580),(0,485))]
    Image.fromarray(np.vstack(crops)).save(out/"details.png")


if __name__ == "__main__":
    main()
