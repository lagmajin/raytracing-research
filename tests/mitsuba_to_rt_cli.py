"""Convert a Mitsuba XML scene and render it through the real .rt backend."""
import subprocess
import sys
import tempfile
import math
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools/mitsuba_to_rt.py"
XML = """<scene version="3.0.0">
<integrator type="path"/>
<sensor type="perspective">
  <float name="fov" value="38"/>
  <transform name="to_world"><lookat origin="0,1,4" target="0,1,0" up="0,1,0"/></transform>
  <sampler type="independent"/>
  <film type="hdrfilm"><integer name="width" value="24"/><integer name="height" value="24"/>
    <rfilter type="box"/></film>
</sensor>
<bsdf type="diffuse" id="red"><rgb name="reflectance" value="0.7,0.2,0.1"/></bsdf>
<shape type="sphere"><point name="center" x="0" y="1" z="0"/><float name="radius" value=".4"/>
  <transform name="to_world"><scale value="2"/><translate x="1"/></transform><ref id="red"/></shape>
<shape type="rectangle"><transform name="to_world"><scale x=".5" y=".5"/><rotate x="1" angle="90"/><translate y="3"/></transform>
  <emitter type="area"><rgb name="radiance" value="10,10,10"/></emitter></shape>
<shape type="obj"><string name="filename" value="mesh.obj"/>
  <transform name="to_world"><matrix value="0 -1 0 1  1 0 0 0  0 0 1 .5  0 0 0 1"/></transform><ref id="red"/></shape>
<emitter type="constant"><rgb name="radiance" value=".02,.02,.02"/></emitter>
</scene>"""


def run(*args, ok=True):
    result = subprocess.run([str(a) for a in args], text=True, capture_output=True)
    assert (result.returncode == 0) == ok, (result.stdout, result.stderr)
    return result


def main():
    renderer = Path(sys.argv[1]).resolve()
    dxr = "--dxr" in sys.argv[2:]
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "mesh.obj").write_text("v -1 0 0\nv 1 0 0\nv 0 2 0\nf 1 2 3\n", encoding="utf-8")
        # Independently apply the XML transform to the original vertices.
        (folder / "mesh-transformed.obj").write_text(
            "v 1 -1 .5\nv 1 1 .5\nv -1 0 .5\nf 1 2 3\n", encoding="utf-8")
        xml = folder / "scene.xml"
        xml.write_text(XML, encoding="utf-8")
        scene = folder / "out" / "scene.rt"
        run(sys.executable, TOOL, xml, scene)
        text = scene.read_text(encoding="utf-8")
        assert "sphere xml_mat_0 1 2 0 0.80000000000000004" in text, text
        assert "obj xml_mat_2 ../mesh.obj 0 -1 0 1 1 0 0 0 0 0 1 0.5" in text, text
        assert "env 0.02 0.02 0.02" in text, text
        try:
            import mitsuba as mi
        except ImportError:
            mi = None
        if mi is not None:
            # Check transform composition against Mitsuba's actual XML parser.
            mi.set_variant("scalar_rgb")
            native = mi.load_file(str(xml))
            sphere = next(s for s in native.shapes() if "Sphere[" in str(s))
            box = sphere.bbox()
            for got, expected in zip(list(box.min) + list(box.max),
                                     [0.2, 1.2, -0.8, 1.8, 2.8, 0.8]):
                assert abs(float(got)-expected) < 1e-5, box
            obj = next(s for s in native.shapes() if "OBJMesh[" in str(s))
            box = obj.bbox()
            for got, expected in zip(list(box.min) + list(box.max),
                                     [-1, -1, .5, 1, 1, .5]):
                assert abs(float(got)-expected) < 1e-5, box
        image = folder / "image.pfm"
        flags = ["--no-stats", "--compact-mesh"] if dxr else ["--single8"]
        run(renderer, scene, image, "2", "42", "3", *flags)
        assert image.read_bytes().startswith(b"PF\n24 24\n")
        focal_xml = XML.replace('<float name="fov" value="38"/>', '<string name="focal_length" value="50mm"/>')
        focal_input = folder / 'focal.xml'
        focal_input.write_text(focal_xml, encoding='utf-8')
        focal_scene = folder / 'out' / 'focal.rt'
        run(sys.executable, TOOL, focal_input, focal_scene)
        focal_angle = float(next(line.split()[-1] for line in focal_scene.read_text().splitlines() if line.startswith('camera ')))
        if mi is not None:
            focal_native = mi.load_file(str(focal_input))
            assert abs(focal_angle-float(mi.traverse(focal_native.sensors()[0])['x_fov'])) < 1e-4
        equivalent = folder / 'equivalent.xml'
        equivalent.write_text(XML.replace('name="fov" value="38"', f'name="fov" value="{focal_angle:.17g}"'), encoding='utf-8')
        equivalent_scene = folder / 'out' / 'equivalent.rt'
        run(sys.executable, TOOL, equivalent, equivalent_scene)
        focal_img, equivalent_img = folder / 'focal.pfm', folder / 'equivalent.pfm'
        run(renderer, focal_scene, focal_img, '2', '42', '3', *flags)
        run(renderer, equivalent_scene, equivalent_img, '2', '42', '3', *flags)
        assert focal_img.read_bytes() == equivalent_img.read_bytes()
        default_input = folder / 'default-fov.xml'
        default_input.write_text(XML.replace('<float name="fov" value="38"/>', ''), encoding='utf-8')
        default_scene, default_img = folder / 'out' / 'default-fov.rt', folder / 'default-fov.pfm'
        run(sys.executable, TOOL, default_input, default_scene)
        assert default_scene.read_bytes() == focal_scene.read_bytes()
        if mi is not None:
            default_native = mi.load_file(str(default_input))
            assert abs(focal_angle-float(mi.traverse(default_native.sensors()[0])['x_fov'])) < 1e-4
        run(renderer, default_scene, default_img, '2', '42', '3', *flags)
        assert default_img.read_bytes() == focal_img.read_bytes()
        depths = folder / 'depths.xml'
        depths.write_text(XML.replace('<integrator type="path"/>', '<integrator type="path"><integer name="max_depth" value="8"/><integer name="rr_depth" value="4"/></integrator>'), encoding='utf-8')
        if mi is not None:
            mi.load_file(str(depths))
        depths_scene, depths_image = folder / 'out' / 'depths.rt', folder / 'depths.pfm'
        run(sys.executable, TOOL, depths, depths_scene)
        assert depths_scene.read_bytes() == scene.read_bytes()
        run(renderer, depths_scene, depths_image, '2', '42', '3', *flags)
        assert depths_image.read_bytes() == image.read_bytes()
        depths.write_text(depths.read_text().replace('name="max_depth" value="8"', 'name="max_depth" value="0"'), encoding='utf-8')
        run(sys.executable, TOOL, depths, depths_scene, '--force', ok=False)
        sampled = folder / 'sampled.xml'
        sampled.write_text(XML.replace('<sampler type="independent"/>', '<sampler type="independent"><integer name="sample_count" value="16"/></sampler>'), encoding='utf-8')
        sampled_scene = folder / 'out' / 'sampled.rt'
        run(sys.executable, TOOL, sampled, sampled_scene)
        assert sampled_scene.read_bytes() == scene.read_bytes()
        sampled_image = folder / 'sampled.pfm'
        run(renderer, sampled_scene, sampled_image, '2', '42', '3', *flags)
        assert sampled_image.read_bytes() == image.read_bytes()
        sampled.write_text(sampled.read_text().replace('value="16"', 'value="0"'), encoding='utf-8')
        run(sys.executable, TOOL, sampled, sampled_scene, '--force', ok=False)
        twosided_xml = XML.replace(
            '<bsdf type="diffuse" id="red"><rgb name="reflectance" value="0.7,0.2,0.1"/></bsdf>',
            '<bsdf type="twosided" id="red"><bsdf type="diffuse"><rgb name="reflectance" value="0.7,0.2,0.1"/></bsdf></bsdf>')
        twosided_input = folder / 'twosided.xml'
        twosided_input.write_text(twosided_xml, encoding='utf-8')
        if mi is not None:
            mi.load_file(str(twosided_input))
        twosided_scene, twosided_image = folder / 'out' / 'twosided.rt', folder / 'twosided.pfm'
        run(sys.executable, TOOL, twosided_input, twosided_scene)
        run(renderer, twosided_scene, twosided_image, '2', '42', '3', *flags)
        assert image.read_bytes() == twosided_image.read_bytes(), 'twosided material changed equal-sided diffuse'
        invalid_two = twosided_xml.replace('</bsdf></bsdf>', '</bsdf><bsdf type="diffuse"/></bsdf>', 1)
        twosided_input.write_text(invalid_two, encoding='utf-8')
        run(sys.executable, TOOL, twosided_input, twosided_scene, '--force', ok=False)
        baked = folder / "out" / "baked.rt"
        baked.write_text(text.replace(
            "obj xml_mat_2 ../mesh.obj 0 -1 0 1 1 0 0 0 0 0 1 0.5",
            "obj xml_mat_2 ../mesh-transformed.obj"), encoding="utf-8")
        baked_image = folder / "baked.pfm"
        run(renderer, baked, baked_image, "2", "42", "3", *flags)
        assert image.read_bytes() == baked_image.read_bytes(), "transformed OBJ render differs from baked geometry"
        untransformed = folder / "out" / "untransformed.rt"
        untransformed.write_text(text.replace(
            "obj xml_mat_2 ../mesh.obj 0 -1 0 1 1 0 0 0 0 0 1 0.5",
            "obj xml_mat_2 ../mesh.obj"), encoding="utf-8")
        untransformed_image = folder / "untransformed.pfm"
        run(renderer, untransformed, untransformed_image, "2", "42", "3", *flags)
        assert image.read_bytes() != untransformed_image.read_bytes(), "OBJ transform had no visible effect"
        # A cube's six faces must agree with independently authored world-space quads.
        cube_xml = XML.replace('<emitter type="constant">',
            '<shape type="cube"><transform name="to_world"><scale x="2" y="1" z=".5"/>'
            '<translate x="1" z=".5"/></transform><ref id="red"/></shape>\n<emitter type="constant">')
        cube_input = folder / "cube.xml"
        cube_input.write_text(cube_xml, encoding="utf-8")
        cube_scene = folder / "out" / "cube.rt"
        run(sys.executable, TOOL, cube_input, cube_scene)
        cube_text = cube_scene.read_text(encoding="utf-8")
        quads = [
            'quad xml_mat_3 -1 -1 1 4 0 0 0 2 0',
            'quad xml_mat_3 3 -1 0 -4 0 0 0 2 0',
            'quad xml_mat_3 3 -1 1 0 0 -1 0 2 0',
            'quad xml_mat_3 -1 -1 0 0 0 1 0 2 0',
            'quad xml_mat_3 -1 1 1 4 0 0 0 0 -1',
            'quad xml_mat_3 -1 -1 0 4 0 0 0 0 1',
        ]
        assert [line for line in cube_text.splitlines() if line.startswith('quad xml_mat_3 ')] == quads
        if mi is not None:
            native_cube = mi.load_file(str(cube_input))
            cube = next(s for s in native_cube.shapes() if 'Cube[' in str(s))
            box = cube.bbox()
            for got, expected in zip(list(box.min)+list(box.max), [-1,-1,0,3,1,1]):
                assert abs(float(got)-expected) < 1e-5, box
        reference = folder / "out" / "cube-reference.rt"
        # Independent reference omits the imported cube and adds these quads explicitly.
        reference.write_text(text.replace('env 0.02 0.02 0.02',
            'material cube_reference diffuse 0.7 0.2 0.1\n' +
            '\n'.join(q.replace('xml_mat_3', 'cube_reference') for q in quads) +
            '\nenv 0.02 0.02 0.02'), encoding="utf-8")
        cube_image, ref_image = folder / 'cube.pfm', folder / 'cube-reference.pfm'
        run(renderer, cube_scene, cube_image, "2", "42", "3", *flags)
        run(renderer, reference, ref_image, "2", "42", "3", *flags)
        assert cube_image.read_bytes() == ref_image.read_bytes(), 'imported cube differs from reference quads'
        # Check all Mitsuba fov-axis meanings for landscape and portrait images.
        for width, height in ((32, 16), (16, 32)):
            for axis in ('x', 'y', 'diagonal', 'smaller', 'larger'):
                camera_xml = XML.replace('name="width" value="24"', f'name="width" value="{width}"').replace(
                    'name="height" value="24"', f'name="height" value="{height}"').replace(
                    '<float name="fov" value="38"/>', f'<float name="fov" value="38"/><string name="fov_axis" value="{axis}"/>')
                fov_input = folder / 'fov.xml'
                fov_input.write_text(camera_xml, encoding='utf-8')
                fov_scene = folder / 'out' / 'fov.rt'
                run(sys.executable, TOOL, fov_input, fov_scene, '--force')
                angle = float(next(line.split()[-1] for line in fov_scene.read_text().splitlines() if line.startswith('camera ')))
                ratio = width / height if axis == 'y' or (axis == 'smaller' and width > height) or (axis == 'larger' and width < height) else width / math.hypot(width, height) if axis == 'diagonal' else 1
                expected = math.degrees(2*math.atan(math.tan(math.radians(38)/2)*ratio))
                assert abs(angle-expected) < 1e-10, (width, height, axis, angle, expected)
                if mi is not None:
                    mi_scene = mi.load_file(str(fov_input))
                    native_angle = float(mi.traverse(mi_scene.sensors()[0])['x_fov'])
                    assert abs(angle-native_angle) < 1e-4, (axis, angle, native_angle)
                if width == 32 and axis == 'y':
                    horizontal_xml = camera_xml.replace('value="38"/><string name="fov_axis" value="y"',
                        f'value="{expected:.17g}"/><string name="fov_axis" value="x"')
                    horizontal_input = folder / 'horizontal.xml'
                    horizontal_input.write_text(horizontal_xml, encoding='utf-8')
                    horizontal_scene = folder / 'out' / 'horizontal.rt'
                    run(sys.executable, TOOL, horizontal_input, horizontal_scene)
                    a, b = folder / 'fov-y.pfm', folder / 'fov-x.pfm'
                    run(renderer, fov_scene, a, '2', '42', '3', *flags)
                    run(renderer, horizontal_scene, b, '2', '42', '3', *flags)
                    assert a.read_bytes() == b.read_bytes(), 'vertical and equivalent horizontal fov differ'
        # A reflected or collapsed cube must not silently produce reversed emitters.
        for value in ('-1', '0'):
            cube_input.write_text(cube_xml.replace('<scale x="2" y="1" z=".5"/>', f'<scale x="{value}" y="1" z=".5"/>'), encoding='utf-8')
            run(sys.executable, TOOL, cube_input, cube_scene, '--force', ok=False)
        # Refuse lossy or dangerous inputs and never replace the previous result.
        before = scene.read_bytes()
        run(sys.executable, TOOL, xml, scene, ok=False)
        for bad in (
            XML.replace('<shape type="sphere">', '<shape type="cube">'),
            XML.replace('name="fov" value="38"', 'name="unsupported" value="38"'),
            XML.replace('<scale value="2"/>', '<scale x="2"/>'),
            XML.replace('<ref id="red"/>', '<ref id="missing"/>', 1),
            XML.replace('<rfilter type="box"/>', ''),
            XML.replace('target="0,1,0"', 'target="0,1,4"'),
            '<!DOCTYPE scene [<!ENTITY x "bad">]>' + XML,
        ):
            xml.write_text(bad, encoding="utf-8")
            run(sys.executable, TOOL, xml, scene, "--force", ok=False)
            assert scene.read_bytes() == before
        xml.write_text(XML, encoding="utf-8")
        run(sys.executable, TOOL, xml, scene, "--force")
        assert scene.read_bytes() == before
        mesh = folder / "mesh.obj"
        mesh_before = mesh.read_bytes()
        run(sys.executable, TOOL, xml, mesh, "--force", ok=False)
        assert mesh.read_bytes() == mesh_before


if __name__ == "__main__":
    main()
