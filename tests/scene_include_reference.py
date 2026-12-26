"""Mitsuba scene input must interpret includes like a flattened .rt file."""
import sys
import tempfile
from pathlib import Path

try:
    import numpy as np
    import mitsuba as mi
except ImportError:
    raise SystemExit(77)

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from reference import read_scene,mitsuba_scene


def main():
    mi.set_variant("scalar_rgb")
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp)
        sub=d/"sub"
        sub.mkdir()
        (sub/"a.rt").write_text("material red diffuse .7 .2 .1\ninclude shape.rt\n")
        (sub/"shape.rt").write_text("sphere red 0 0 0 .5\n")
        camera="size 8 8\ncamera 0 0 3 0 0 0 0 1 0 40\n"
        light="material lamp light 8 8 8\nquad lamp -.5 1.5 -.5 1 0 0 0 0 1\n"
        nested=d/"nested.rt"
        nested.write_text(camera+"include sub/a.rt\n"+light)
        flat=d/"flat.rt"
        flat.write_text(camera+"material red diffuse .7 .2 .1\nsphere red 0 0 0 .5\n"+light)
        a,b=read_scene(nested),read_scene(flat)
        assert a==b
        images=[np.asarray(mi.render(mitsuba_scene(s,mi,3),seed=311,spp=2)) for s in (a,b)]
        assert np.array_equal(*images)
        (sub/"shape.rt").write_text("include a.rt\n")
        try:
            read_scene(nested)
            raise AssertionError("cycle accepted")
        except ValueError as error:
            assert "cycle" in str(error)


if __name__=="__main__":
    main()
