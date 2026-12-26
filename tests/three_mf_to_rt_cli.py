"""Import a 3MF package and compare CPU/DXR rendering with hand-authored geometry."""
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

TOOL = Path(__file__).resolve().parents[1] / 'tools/three_mf_to_rt.py'
REL = b'''<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel" Target="/3D/primary.model"/></Relationships>'''
MODEL = '''<model unit="meter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">
<resources>
  <object id="1" type="model"><mesh><vertices>
    <vertex x="-1" y="-1" z="0"/><vertex x="1" y="-1" z="0"/><vertex x="0" y="1" z="0"/>
  </vertices><triangles><triangle v1="0" v2="1" v3="2"/></triangles></mesh></object>
  <object id="2"><components><component objectid="1" transform="0.5 0 0 0 1 0 0 0 1 0.25 0 0"/></components></object>
</resources><build><item objectid="2" transform="1 0 0 0 1 0 0 0 1 0 0.5 0"/></build></model>'''


def run(*args, ok=True):
    result = subprocess.run([str(x) for x in args], capture_output=True, text=True)
    assert (result.returncode == 0) == ok, (result.stdout, result.stderr)
    return result


def package(path, model, rel=REL):
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('_rels/.rels', rel)
        z.writestr('3D/primary.model', model)
        # A conventional filename must not supersede the package relationship.
        z.writestr('3D/3dmodel.model', '<invalid/>')


def main():
    renderer = Path(sys.argv[1]).resolve()
    dxr = '--dxr' in sys.argv[2:]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root/'model.3mf'
        package(source, MODEL)
        run(sys.executable, TOOL, source, root/'imported')
        scene = (root/'imported/scene.rt').read_text()
        assert 'obj mf3_default mesh_1.obj 0.5 0 0 0.25 0 1 0 0.5 0 0 1 0' in scene
        (root/'manual.obj').write_text('v -0.25 -0.5 0\nv 0.75 -0.5 0\nv 0.25 1.5 0\nf 1 2 3\n')
        common = 'size 24 24\ncamera 0 0.5 4 0 0.5 0 0 1 0 36\nenv .6 .6 .6\n'
        (root/'import.rt').write_text(common+'include imported/scene.rt\n')
        (root/'manual.rt').write_text(common+'material m diffuse .8 .8 .8\nobj m manual.obj\n')
        outputs = []
        for name in ('import', 'manual'):
            image = root/(name+'.pfm')
            flags = ['--no-stats', '--compact-mesh'] if dxr else ['--single8']
            run(renderer, root/(name+'.rt'), image, 3, 42, 3, *flags)
            outputs.append(image.read_bytes())
        assert outputs[0] == outputs[1]
        before = (root/'imported/scene.rt').read_bytes()
        run(sys.executable, TOOL, source, root/'imported', ok=False)
        assert (root/'imported/scene.rt').read_bytes() == before
        for name, bad in (
            ('cycle', MODEL.replace('<component objectid="1"', '<component objectid="2"')),
            ('missing', MODEL.replace('<component objectid="1"', '<component objectid="9"')),
            ('invalid-index', MODEL.replace('v3="2"', 'v3="3"')),
            ('material', MODEL.replace('v3="2"', 'v3="2" pid="3"')),
            ('singular', MODEL.replace('0.5 0 0 0 1', '0 0 0 0 1')),
            ('doctype', '<!DOCTYPE model [<!ENTITY a "x">]>'+MODEL),
        ):
            badfile = root/(name+'.3mf')
            package(badfile, bad)
            run(sys.executable, TOOL, badfile, root/name, ok=False)
            assert not (root/name).exists()
        external = root/'external.3mf'
        package(external, MODEL, REL.replace(b'Target="/3D/primary.model"', b'Target="https://example.org/m.model" TargetMode="External"'))
        run(sys.executable, TOOL, external, root/'external', ok=False)


if __name__ == '__main__': main()
