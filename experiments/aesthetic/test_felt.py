"""A vertical black screen blocks a small source over half a textile."""
from pathlib import Path
import json
import subprocess
import tempfile

import numpy as np
from bedroom_effects import read_pfm

SCENE = """size 64 16
camera 0 0 .2 0 0 0 0 1 0 5
material sheet fabric .7 .7 .7 .38
surface-detail sheet {style}
quad sheet -.1 -.1 0 .2 0 0 0 .2 0
material black diffuse 0 0 0
quad black 0 -.1 0 0 .2 0 0 0 .03
material light light 3000 3000 3000
quad light -.051 .001 .05 .002 0 0 0 -.002 0
"""


def check(renderer, folder, preview=None):
    src, out = folder/"split.rt", folder/"probe.pfm"
    def render(style, flags=(), scene=SCENE):
        src.write_text(scene.format(style=style))
        subprocess.run([renderer, src, out, "512", "42", "2", *flags],
                       check=True, stdout=subprocess.DEVNULL)
        image = read_pfm(out)
        assert np.isfinite(image).all() and image.min() >= 0
        return image

    old = render("woven-pile")
    local = render("felt-local")
    spread = render("felt-diffusion")
    print(renderer, "lit", old[:, :24].mean(), local[:, :24].mean(),
          "shadow", local[:, 33:36].mean(), spread[:, 33:36].mean(), spread[:, -8:].mean())
    assert not np.allclose(old, local)
    assert local[:, 33:36].max() == 0
    assert spread[:, 33:36].mean() > .01*local[:, :24].mean()
    assert spread[:, -8:].mean() < .005*local[:, :24].mean()
    def sigma_scene(um):
        return SCENE+f"cloth-sigma-um sheet {um}\n"
    np.testing.assert_array_equal(spread, render("felt-diffusion", scene=sigma_scene(2000)))
    narrow = render("felt-diffusion", scene=sigma_scene(500))
    broad = render("felt-diffusion", scene=sigma_scene(4000))
    response = [a[:, 35:38].mean() for a in (narrow, spread, broad)]
    print("sigma 500/2000/4000 um", *response, flush=True)
    assert response[0] < response[1] < response[2]
    np.testing.assert_array_equal(spread, render("felt-diffusion", scene=sigma_scene("2000 2000")))
    for bad_sigma in ("0", "32768", "1.2", "2000 0", "1 2 3", "1+2"):
        src.write_text(sigma_scene(bad_sigma).format(style="felt-walk"))
        bad = subprocess.run([renderer, src, out, "1", "42", "2"], capture_output=True, text=True)
        assert bad.returncode and "cloth-sigma-um" in bad.stderr
    # A shared edge coincides with the blocker. Local facets cannot carry
    # lighting across this boundary, even with within-face diffusion.
    split = SCENE.replace("quad sheet -.1 -.1 0 .2 0 0 0 .2 0", "obj sheet split.obj")
    # A 60 degree fold at the blocker. The two wings share a sewn edge.
    (folder/"split.obj").write_text(
        "v 0 -.1 0\nv 0 .1 0\nv -.1 0 0\nv .05 0 .08660254\n"
        "f 1 2 3\nf 2 1 4\n")
    folded = [render("felt-walk", scene=split+suffix) for suffix in
              ("", "cloth-fold-degrees sheet 50\n", "cloth-fold-degrees sheet 65\n")]
    print("fold", *(im[:, 33:36].mean() for im in folded), flush=True)
    np.testing.assert_array_equal(folded[0], folded[1])
    assert folded[2][:, 33:36].mean() > folded[0][:, 33:36].mean()+.001
    # Replace one 60 degree fold by two 30 degree hinges 0.3 mm apart.
    bent = []
    for x,z in ((-.1,0), (0,0), (.0002598076,.00015), (.0502598076,.08675254)):
        bent.extend([f"v {x} -.1 {z}", f"v {x} .1 {z}"])
    for i in (1,3,5):
        bent.extend([f"f {i} {i+2} {i+1}", f"f {i+1} {i+2} {i+3}"])
    (folder/"split.obj").write_text("\n".join(bent)+"\n")
    turns = [render("felt-walk", scene=split+"cloth-fold-degrees sheet 50\n"+suffix)
             for suffix in ("", "cloth-turn-degrees sheet 50\n", "cloth-turn-degrees sheet 65\n")]
    print("two folds", *(im[:, 33:36].mean() for im in turns), flush=True)
    np.testing.assert_array_equal(turns[0], turns[2])
    assert turns[0][:, 33:36].mean() > turns[1][:, 33:36].mean()+.001
    follow = split+"cloth-frame sheet follow\n"
    transported = render("felt-walk", scene=follow)
    print("transported", transported[:, 33:36].mean(), flush=True)
    assert not np.array_equal(transported, turns[0])
    np.testing.assert_array_equal(turns[0], render("felt-walk", scene=split+"cloth-frame sheet fixed\n"))
    np.testing.assert_array_equal(transported, render("felt-walk", scene=follow+"cloth-turn-degrees sheet 65\n"))
    # Constant dye per wing isolates remote albedo lookup across a UV seam.
    (folder/"split.obj").write_text(
        "v 0 -.1 0\nv 0 .1 0\nv -.1 0 0\nv .1 0 0\n"
        "vt .3 0\nvt .3 1\nvt .1 .5\nvt .7 1\nvt .7 0\nvt .9 .5\nf 1/1 2/2 3/3\nf 2/4 1/5 4/6\n")
    texels = np.array(([[1,.25,0]]*4+[[.25,1,1]]*4)*2, dtype="<f4")
    (folder/"dye.pfm").write_bytes(b"PF\n8 2\n-1.0\n"+texels.tobytes())
    dyed = split+"albedo-map sheet dye.pfm\n"
    local_dye = render("felt-walk", scene=dyed)
    dxr = "dxr" in Path(renderer).stem.lower()
    if dxr:
        assert json.loads(out.with_suffix(".pfm.json").read_text())["local_cloth_shader"]
    paired_dye = render("felt-walk", scene=dyed+"cloth-albedo sheet paired\n")
    if dxr:
        assert not json.loads(out.with_suffix(".pfm.json").read_text())["local_cloth_shader"]
        # An unused paired material forces the full shader without changing any hit.
        full = render("felt-walk", scene=dyed+"material spare fabric .7 .7 .7 .38\n"
                      "surface-detail spare felt-walk\nalbedo-map spare dye.pfm\ncloth-albedo spare paired\n")
        assert not json.loads(out.with_suffix(".pfm.json").read_text())["local_cloth_shader"]
        np.testing.assert_array_equal(local_dye, full)
    assert local_dye[:,33:36].mean((0,1)).min() > .001
    ratios = paired_dye[:,33:36].mean((0,1))/local_dye[:,33:36].mean((0,1))
    print("paired dye", ratios, flush=True)
    # Felt tint is nonlinear in albedo. Compare to a uniform geometric
    # mean dye, allowing a small residual for rays leaking at the blocker.
    mean_tex = np.array([[.5,.5,0]]*16, dtype="<f4")
    (folder/"mean.pfm").write_bytes(b"PF\n8 2\n-1.0\n"+mean_tex.tobytes())
    reference = render("felt-walk", scene=dyed.replace("dye.pfm","mean.pfm"))
    np.testing.assert_allclose(paired_dye[:,33:36].mean((0,1)),
                               reference[:,33:36].mean((0,1)), atol=.0001)
    assert ratios[0]>1.8 and ratios[1]<.6 and ratios[2]<.005
    np.testing.assert_array_equal(local_dye, render("felt-walk", scene=dyed+"cloth-albedo sheet local\n"))
    # A collapsed chart still has geometry and two distinct dye samples.
    # RMS(1400,3400) = 2600 um preserves E[distance^2] without a yarn axis.
    def collapsed(uv):
        (folder/"split.obj").write_text(
            "v 0 -.1 0\nv 0 .1 0\nv -.1 0 0\nv .1 0 0\n"+uv+
            "f 1/1 2/2 3/3\nf 2/4 1/5 4/6\n")
    collapsed("vt .25 .5\n"*3+"vt .75 .5\n"*3)
    isotropic = render("felt-walk", scene=dyed+"cloth-sigma-um sheet 2600\n")
    no_axis = dyed+"cloth-sigma-um sheet 1400 3400\ncloth-axes sheet uv\n"
    fallback = render("felt-walk", scene=no_axis)
    np.testing.assert_array_equal(isotropic, fallback)
    assert fallback[:,33:36].mean() > .001
    paired = render("felt-walk", scene=no_axis+"cloth-albedo sheet paired\n")
    print("collapsed UV", fallback[:,33:36].mean(), paired[:,33:36].mean(), flush=True)
    assert paired[:,33:36,2].mean() < .01*fallback[:,33:36,2].mean()
    # Collinear UVs have nonzero derivatives but no invertible chart.
    collapsed("vt 0 0\nvt .5 .5\nvt 1 1\n"*2)
    collinear = render("felt-walk", scene=split+"cloth-sigma-um sheet 2600\n")
    np.testing.assert_array_equal(collinear, render("felt-walk", scene=split+
                                  "cloth-sigma-um sheet 3400 1400\ncloth-axes sheet uv\n"))
    assert collinear[:,33:36].mean() > .001
    assert render("felt-shell", scene=split)[:,33:36].mean() > .001
    # Diffusion stays on a single face, even when its UVs are constant.
    (folder/"split.obj").write_text(
        "v -.1 -.1 0\nv .1 -.1 0\nv 0 .1 0\nvt .5 .5\nf 1/1 2/1 3/1\n")
    assert render("felt-diffusion", scene=split)[:,33:36].mean() > .001
    # Rotate the UV chart but leave the blocker and the triangle positions fixed.
    axis_rows = []
    def oriented(rotate, widths, shear=0, axes="orthogonal"):
        mesh = ["v -.1 -.1 0", "v .1 -.1 0", "v .1 .1 0", "v -.1 .1 0"]
        for u,v in ((0,0),(1,0),(1,1),(0,1)):
            if rotate:
                u,v = v,1-u
            mesh.append(f"vt {u-shear*v} {v}")
        mesh.extend(["f 1/1 2/2 3/3", "f 1/1 3/3 4/4"])
        (folder/"split.obj").write_text("\n".join(mesh)+"\n")
        out_image = render("felt-walk", scene=split+f"cloth-sigma-um sheet {widths}\ncloth-axes sheet {axes}\n")
        axis_rows.append(out_image)
        return out_image[:, 35:38].mean()
    oriented_means = [oriented(turn, widths) for turn in (False, True)
                      for widths in ("4000 500", "500 4000")]
    print("oriented 4/.5 and .5/4, then rotated", *oriented_means, flush=True)
    a,b,c,d = oriented_means
    assert min(a,d) > 5*max(b,c) and abs(a/d-1) < .15
    # U = x-y and V = y makes the physical V axis diagonal.
    straight = oriented(False, "500 4000", axes="uv")
    perpendicular = oriented(False, "500 4000", shear=1)
    diagonal = oriented(False, "500 4000", shear=1, axes="uv")
    print("V axis straight/perpendicular/diagonal", straight, perpendicular, diagonal, flush=True)
    assert diagonal > 5*max(straight, perpendicular) and abs(straight-b) < .001
    (folder/"split.obj").write_text("""v 0 -.1 0
v 0 .1 0
v -.1 0 0
v .1 0 0
vt .5 0
vt .5 1
vt 0 .5
vt 1 .5
f 1/1 2/2 3/3
f 2/2 1/1 4/4
""")
    isolated = render("felt-diffusion", scene=split)
    across = render("felt-shell", scene=split)
    print("seam", isolated[:, 33:36].mean(), across[:, 33:36].mean())
    # Near the blocker the shadow origin offset can admit tiny leaks.
    assert isolated[:, 33:36].mean() < .01*across[:, 33:36].mean()
    assert across[:, 33:36].mean() > .01*local[:, :24].mean()

    # Separate scene objects can touch along identical vertices without
    # being sewn. A single named sheet split into files still transports.
    mesh = (folder/"split.obj").read_text().splitlines()
    for name, face in zip(("left", "right"), mesh[-2:]):
        (folder/(name+".obj")).write_text("\n".join(mesh[:-2]+[face])+"\n")
    panels = split.replace("obj sheet split.obj",
                           "object left\nobj sheet left.obj\nobject right\nobj sheet right.obj")
    joined = render("felt-walk", scene=panels.replace("object right", "object left"))
    distinct = render("felt-walk", scene=panels)
    print("touching", joined[:, 33:36].mean(), distinct[:, 33:36].mean(), flush=True)

    shell_distinct = render("felt-shell", scene=panels)
    assert shell_distinct[:, 33:36].mean() < .01*joined[:, 33:36].mean()

    # The projection must not jump to an almost touching disconnected sheet.
    (folder/"split.obj").write_text("""v -.0001 -.1 0
v -.0001 .1 0
v -.1 0 0
v .1 0 0
v .0001 -.1 0
v .0001 .1 0
vt .5 0
vt .5 1
vt 0 .5
vt 1 .5
f 1/1 2/2 3/3
f 6/2 5/1 4/4
""")
    separated = render("felt-shell", scene=split)
    assert separated[:, 33:36].mean() < .01*across[:, 33:36].mean()

    blocked = render("felt-walk", scene=split)
    assert blocked[:, 33:36].mean() < .01*across[:, 33:36].mean()

    # A one-edge probe cannot reach the illuminated half from the second
    # strip. Reverse the ordering to exercise signed offsets in both directions.
    vertices, faces = [], []
    for i in range(41):
        for y in (0, 1):
            vertices.append(f"v {(i-20)*.0006} {y*.08-.04} 0")
            vertices.append(f"vt {i/40} {y}")
        if i:
            j = 2*i-1
            for ids in ((j, j+2, j+1), (j+1, j+2, j+3)):
                faces.append("f "+" ".join(f"{k}/{k}" for k in ids))
    def strips(order, style):
        (folder/"split.obj").write_text("\n".join(vertices+order)+"\n")
        return render(style, scene=split)
    earlier = strips(faces, "felt-shell")
    walked = strips(faces, "felt-walk")
    reverse = strips(faces[::-1], "felt-walk")
    print("multi-edge", *(image[:, 35:38].mean() for image in (earlier, walked, reverse)))
    assert earlier[:, 35:38].mean() < .1*walked[:, 35:38].mean()
    assert walked[:, 35:38].mean() > .001
    assert abs(reverse[:, 35:38].mean()/walked[:, 35:38].mean()-1) < .05

    # Refine the same planar strip from 0.6 mm to 0.2 mm triangles.
    fine = []
    for i in range(121):
        for y in (0, 1):
            fine.extend([f"v {(i-60)*.0002} {y*.08-.04} 0", f"vt {i/120} {y}"])
    fine_faces = []
    for j in range(1, 241, 2):
        for ids in ((j, j+2, j+1), (j+1, j+2, j+3)):
            fine_faces.append("f "+" ".join(f"{k}/{k}" for k in ids))
    def dense(order):
        (folder/"split.obj").write_text("\n".join(fine+order)+"\n")
        return render("felt-walk", scene=split)
    fine_a, fine_b = dense(fine_faces), dense(fine_faces[::-1])
    print("fine", fine_a[:, 35:38].mean(), fine_b[:, 35:38].mean(), flush=True)
    assert joined[:, 33:36].mean() > .01*local[:, :24].mean()
    assert distinct[:, 33:36].mean() < .01*joined[:, 33:36].mean()
    assert fine_a[:, 35:38].mean() > .001
    assert abs(fine_a[:, 35:38].mean()/walked[:, 35:38].mean()-1) < .15
    assert abs(fine_b[:, 35:38].mean()/fine_a[:, 35:38].mean()-1) < .05

    # 0.08 mm strips bring the default 48-edge cutoff inside one sigma.
    micro = []
    for i in range(301):
        for y in (0, 1):
            micro.extend([f"v {(i-150)*.00008} {y*.08-.04} 0", f"vt {i/300} {y}"])
    for j in range(1, 601, 2):
        for ids in ((j, j+2, j+1), (j+1, j+2, j+3)):
            micro.append("f "+" ".join(f"{k}/{k}" for k in ids))
    (folder/"split.obj").write_text("\n".join(micro)+"\n")
    limited = render("felt-walk", scene=split)
    for limit in (48, 160, 256):
        image = render("felt-walk", scene=split+f"cloth-walk-edges {limit}\n")
        assert json.loads(out.with_suffix(".pfm.json").read_text())["cloth_walk_edges"] == limit
        if limit == 48:
            np.testing.assert_array_equal(image, limited)
        elif limit == 160:
            extended = image
    means = [im[:, 35:38].mean() for im in (limited, extended, image, walked)]
    print("micro 48/160/256/coarse", *means, flush=True)
    assert means[1] > means[0]
    assert abs(means[1]/means[2]-1) < .05
    assert abs(means[2]/means[3]-1) < .15
    automatic = render("felt-walk", scene=split+"cloth-walk-edges auto\n")
    info = json.loads(out.with_suffix(".pfm.json").read_text())
    assert info["cloth_walk_auto"] and info["cloth_walk_edges"] == 160
    np.testing.assert_array_equal(automatic, extended)
    for sigma, expected_limit in ((1000, 80), (4000, 256)):
        settings = split+f"cloth-sigma-um sheet {sigma}\n"
        adaptive = render("felt-walk", scene=settings+"cloth-walk-edges auto\n")
        assert json.loads(out.with_suffix(".pfm.json").read_text())["cloth_walk_edges"] == expected_limit
        np.testing.assert_array_equal(adaptive, render("felt-walk", scene=settings+f"cloth-walk-edges {expected_limit}\n"))
    # Append a single coarse strip to the same connected sheet. The extra
    # area is outside the view but used to dilute the global edge density.
    mixed = micro[:1204] + ["v .1 -.04 0", "vt 1.0033333333333334 0",
                            "v .1 .04 0", "vt 1.0033333333333334 1"] + micro[1204:]
    mixed.extend(["f 601/601 603/603 602/602", "f 602/602 603/603 604/604"])
    (folder/"split.obj").write_text("\n".join(mixed)+"\n")
    mixed_auto = render("felt-walk", scene=split+"cloth-walk-edges auto\n")
    assert json.loads(out.with_suffix(".pfm.json").read_text())["cloth_walk_edges"] == 160
    np.testing.assert_array_equal(mixed_auto, render("felt-walk", scene=split+"cloth-walk-edges 160\n"))
    for invalid in ("0", "257", "1.5", "auto 48"):
        src.write_text(split.format(style="felt-walk")+f"cloth-walk-edges {invalid}\n")
        bad = subprocess.run([renderer, src, out, "1", "42", "2"], capture_output=True, text=True)
        assert bad.returncode and "cloth-walk-edges" in bad.stderr

    if preview is not None:
        from PIL import Image
        # Keep the same exposure for all resolutions and crossing limits.
        rows = [joined, distinct, walked, fine_a, limited, extended, image]
        rgb = np.zeros((18*len(rows)-2, 64, 3), dtype=np.uint8)
        for i, row in enumerate(rows):
            rgb[18*i:18*i+16] = np.rint(255*np.sqrt(np.clip(row/.35, 0, 1)))
        Image.fromarray(rgb).resize((640, 10*len(rgb)), Image.Resampling.NEAREST).save(preview)
        # Magnify the shadow side at fixed exposure to compare the four orientations.
        shadow = np.zeros((18*len(axis_rows)-2, 32, 3), dtype=np.uint8)
        for i, row in enumerate(axis_rows):
            shadow[18*i:18*i+16] = np.rint(255*np.sqrt(np.clip(row[:,32:]/.05, 0, 1)))
        target = preview.with_name(preview.stem+"-axes.png")
        Image.fromarray(shadow).resize((384, 12*len(shadow)), Image.Resampling.NEAREST).save(target)

    coat = SCENE.replace("sheet fabric", "sheet varnish")
    pine = render("pine-coat", scene=coat)
    plain = render("coat", scene=coat)
    assert pine[:, :24, 0].mean() > plain[:, :24, 0].mean()
    assert pine[:, :24, 2].mean() < plain[:, :24, 2].mean()
    wall = render("measured-paint")
    assert wall[:, :24].mean() > 0 and not np.allclose(wall, old)

    # An opposing face behind the opaque sheet and outside the 30 mm
    # free-path limit disables the normal bound without changing any hit.
    one_side = render("felt-shell")
    rays = json.loads(out.with_suffix(".pfm.json").read_text())["bounce_rays"]
    control = render("felt-shell", scene=SCENE+"quad sheet -.1 .1 -.1 .2 0 0 0 -.2 0\n")
    control_rays = json.loads(out.with_suffix(".pfm.json").read_text())["bounce_rays"]
    print("rear probes", control_rays, rays, flush=True)
    assert control_rays > rays
    np.testing.assert_array_equal(one_side, control)

    slab = SCENE.split("material black")[0]+"""contact-geometry sheet
quad sheet -.1 .1 -THICK .2 0 0 0 -.2 0
material rear light 40 40 40
quad rear -.01 -.01 -.05 .02 0 0 0 .02 0
"""
    thin, thick, beyond = [render("felt-shell", scene=slab.replace("THICK", t)).mean()
                           for t in (".001", ".01", ".035")]
    print("rear light", thin, thick, beyond)
    assert thin > 2*thick > 0 and beyond == 0
    for t in (".001", ".01", ".035"):
        src_slab = slab.replace("THICK", t)
        original = render("felt-walk", scene=src_slab)
        before = json.loads(out.with_suffix(".pfm.json").read_text())["bounce_rays"]
        bounded = render("felt-walk", scene=src_slab+"cloth-rear-bounds on\n")
        after = json.loads(out.with_suffix(".pfm.json").read_text())["bounce_rays"]
        print("rear bounds", t, before, after, flush=True)
        np.testing.assert_array_equal(original, bounded)
        assert after <= before
        if t != ".001":
            assert after < before
    named = slab.replace("THICK", ".001").replace("quad sheet", "object front\nquad sheet", 1)
    named = named.replace("quad sheet -.1 .1", "object back\nquad sheet -.1 .1")
    for style in ("felt-shell", "felt-walk"):
        separate = render(style, scene=named)
        connected = render(style, scene=named.replace("object back", "object front"))
        print("named rear", style, separate.mean(), connected.mean(), flush=True)
        assert connected.mean() > .1 and separate.max() == 0
        if "dxr" in Path(renderer).stem.lower():
            mixed = named.replace("object back", "object front").replace(
                "material rear", "object other\nquad sheet 1 .1 -.001 .2 0 0 0 -.2 0\nmaterial rear")
            # The same-object rear face must still transmit with a table.
            packed = render(style, ["--compact-mesh"], mixed+"cloth-rear-bounds on\n")
            np.testing.assert_allclose(packed, connected, atol=1e-6)
    if "dxr" in Path(renderer).stem.lower():
        # Test the non-textured volume binary and guard the density-grid path.
        for coefficients in ("0 .15", ".15 0", ".1 .05"):
            fog = SCENE + f"medium {coefficients} .35 -1 -1 -1 1 1 1\n"
            generic = render("felt-local", scene=fog)
            specialized = render("felt-local", ["--uniform-volume"], fog)
            np.testing.assert_array_equal(generic, specialized)
            assert json.loads(out.with_suffix(".pfm.json").read_text())["uniform_volume_shader"]
        def reject_uniform(extra):
            rejected = subprocess.run([renderer, src, out, "8", "42", "2", "--uniform-volume", *extra],
                                      capture_output=True, text=True)
            assert rejected.returncode and "--uniform-volume requires" in rejected.stderr
        reject_uniform(["--density-grid", folder/"unused.raw"])
        src.write_text(SCENE.format(style="felt-local"))
        reject_uniform([])
        # No emission accessible by BSDF hits on the black screen.
        flags = ["--batch-passes", "2"]
        a = render("felt-local", flags)
        b = render("felt-local", flags+["--half-indirect"])
        assert abs(a.mean()-b.mean()) < .03*a.mean()
        fast = render("felt-local", flags+["--half-indirect", "--coherent-pairs", "--cost-shadow"])
        assert abs(a.mean()-fast.mean()) < .03*a.mean()
        options = flags+["--half-indirect", "--coherent-pairs", "--cost-shadow", "--cost-shadow-tau"]
        np.testing.assert_array_equal(fast, render("felt-local", options+["0.20"]))
        def counters():
            return json.loads(out.with_suffix(".pfm.json").read_text())
        default = counters()
        render("felt-local", options+["0.80"])
        reduced = counters()
        assert reduced["batch_shadow_rays"] < default["batch_shadow_rays"]
        assert reduced["batch_bounce_rays"] == default["batch_bounce_rays"]
        for invalid in (["--cost-shadow-tau", "0.2"], ["--cost-shadow", "--cost-shadow-tau", "nan"]):
            rejected = subprocess.run([renderer, src, out, "8", "42", "2", *flags, *invalid],
                                      capture_output=True, text=True)
            assert rejected.returncode and "--cost-shadow-tau" in rejected.stderr
        tiled = render("felt-local", flags+["--quarter-indirect", "--coherent-pairs",
                                            "--cost-shadow", "--shadow-tiles"])
        assert abs(a.mean()-tiled.mean()) < .03*a.mean()
        adaptive = render("felt-local", flags+["--albedo-budget", "--coherent-pairs"])
        assert abs(a.mean()-adaptive.mean()) < .03*a.mean()
        table = folder/"tiles.raw"
        table.write_bytes(bytes([1, 3, 2, 2]))
        guided = render("felt-local", flags+["--indirect-tiles", table, "--coherent-pairs"])
        assert abs(a.mean()-guided.mean()) < .03*a.mean()
        gpu = render("felt-local", flags+["--gpu-tiles", "--coherent-pairs"])
        assert abs(a.mean()-gpu.mean()) < .03*a.mean()
        tiny = SCENE.replace("size 64 16", "size 13 9")
        table.write_bytes(bytes([2]))
        # A single partial tile cannot exchange slots. It must match a
        # constant file table exactly and must not include the pilot in RGB.
        np.testing.assert_array_equal(
            render("felt-local", flags+["--gpu-tiles"], tiny),
            render("felt-local", flags+["--indirect-tiles", table], tiny))
        # Exercise a partial thread group, odd pass count and pilot together.
        summed = ["--batch-passes", "3", "--gpu-tiles"]
        expected = render("felt-local", summed, tiny)
        metadata = out.with_suffix(".pfm.json")
        baseline = json.loads(metadata.read_text())
        keys = ("shadow_rays", "bounce_rays", "zero_skipped", "bounded_skipped", "max_pixel_omitted_bound")
        assert baseline["batch_totals_valid"]
        for option in ("--wave-stats", "--no-stats"):
            np.testing.assert_array_equal(expected, render("felt-local", summed+[option], tiny))
            meta = json.loads(metadata.read_text())
            assert meta["wave_stats"] == (option == "--wave-stats")
            assert meta["stats_enabled"] == (option != "--no-stats")
            assert meta["batch_totals_valid"] == meta["stats_enabled"]
            for key in keys[:-1]:
                assert meta["batch_"+key] == (baseline["batch_"+key] if meta["stats_enabled"] else 0)
            for key in keys:
                assert meta[key] == (baseline[key] if meta["stats_enabled"] else 0)
        # Independently sum three ordinary dispatches, including partial waves.
        render("felt-local", ["--batch-passes", "3", "--wave-stats"], tiny)
        combined = json.loads(metadata.read_text())
        totals = dict.fromkeys(keys[:-1], 0)
        for seed in range(42,45):
            subprocess.run([renderer, src, out, "512", str(seed), "2"], check=True,
                           stdout=subprocess.DEVNULL)
            single = json.loads(metadata.read_text())
            assert not single["batch_totals_valid"]
            for key in totals:
                totals[key] += single[key]
        for key, value in totals.items():
            assert combined["batch_"+key] == value and combined[key] == single[key]
        conflict = subprocess.run([renderer, src, out, "8", "42", "2", *flags,
                                   "--wave-stats", "--no-stats"], capture_output=True, text=True)
        assert conflict.returncode and "conflicts" in conflict.stderr
        unsupported = subprocess.run([renderer, src, out, "8", "42", "2", "--gpu-sum"],
                                     capture_output=True, text=True)
        assert unsupported.returncode and "--gpu-sum" in unsupported.stderr
        probe = subprocess.run([renderer, src, out, "512", "42", "2", *summed, "--gpu-sum"],
                               capture_output=True, text=True)
        if "requires shader FP64 support" not in probe.stderr:
            assert probe.returncode == 0, probe.stderr
            np.testing.assert_array_equal(expected, read_pfm(out))
            # First pass is separate. Check full, partial and underfilled groups.
            for passes, group in ((3, 4), (5, 2), (6, 3), (8, 4)):
                args = ["--batch-passes", str(passes), "--gpu-tiles", "--gpu-sum", "--wave-stats"]
                reference = render("felt-local", args, tiny)
                before = counters()
                actual = render("felt-local", args+["--submit-passes", str(group)], tiny)
                after = counters()
                np.testing.assert_array_equal(reference, actual)
                assert before["batch_tail_submissions"] == passes-1
                assert after["batch_tail_submissions"] == (passes-2)//group+1
                assert after["batch_tail_ms"] > 0 and after["gpu_dispatch_ms"] > 0
                for key in keys[:-1]:
                    assert before[key] == after[key]
                    assert before["batch_"+key] == after["batch_"+key]
        table.write_bytes(bytes([1, 2, 2, 2]))
        for spp, invalid in (("32", ["--submit-passes", "2"]),
                             ("32", ["--submit-passes", "5", "--gpu-sum"]),
                             ("32", ["--indirect-tiles", table]),
                             ("32", ["--gpu-tiles", "--quarter-indirect"]),
                             ("28", ["--gpu-tiles"]),
                             ("28", ["--albedo-budget"]),
                             ("32", ["--albedo-budget", "--quarter-indirect"]),
                             ("30", ["--quarter-indirect"]),
                             ("32", ["--quarter-indirect", "--half-indirect"]),
                             ("32", ["--shadow-tiles"])):
            result = subprocess.run([renderer, src, out, spp, "42", "2", *flags, *invalid],
                                    capture_output=True, text=True)
            assert result.returncode and invalid[0] in result.stderr, result.stderr
        (folder/"split.obj").write_text("\n".join(vertices+faces)+"\n")
        for option in ("--compact-faces", "--compact-mesh"):
            packed = render("felt-walk", [option, *flags], scene=split)
            assert abs(packed[:, 35:38].mean()/walked[:, 35:38].mean()-1) < .15


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("renderers", nargs="+")
    parser.add_argument("--preview", type=Path)
    args = parser.parse_args()
    if args.preview and len(args.renderers) != 1:
        parser.error("--preview requires one renderer")
    with tempfile.TemporaryDirectory() as tmp:
        for renderer in args.renderers:
            check(renderer, Path(tmp), args.preview)
