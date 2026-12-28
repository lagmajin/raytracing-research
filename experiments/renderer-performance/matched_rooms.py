"""Four centered subpixels, RGB Lambertian room control, full rays, no history."""
import json
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw
from zipfile import ZipFile
from live_indirect import command, root, out, read_pfm, display

dest = out / 'matched'
dest.mkdir(exist_ok=True)


def common_scene(folder, room):
    """Derive both descriptions from the same converted RGB constants."""
    xml = ET.parse(folder / 'scene_v3.xml').getroot()
    lines = []
    colors = {}
    for line in (folder / (room+'.rt')).read_text().splitlines():
        a = line.split()
        if not a or a[0] == 'albedo-map':
            continue
        if a[0] == 'size':
            line = 'size 3840 2160'
        if a[0] == 'material' and a[2] != 'light':
            rgb = ' '.join(a[3:6])
            colors[a[1]] = rgb
            line = f'material {a[1]} diffuse {rgb}'
        lines.append(line)
    for node in xml.findall('bsdf'):
        name = next(n.get('id') for n in node.iter('bsdf') if n.get('id'))
        node.clear()
        node.attrib.update(type='twosided', id=name)
        bsdf = ET.SubElement(node, 'bsdf', type='diffuse')
        ET.SubElement(bsdf, 'rgb', name='reflectance', value=colors[name])
    for shape in xml.findall("shape[@type='obj']"):
        flag = shape.find("boolean[@name='face_normals']")
        if flag is None:
            flag = ET.SubElement(shape, 'boolean', name='face_normals')
        flag.set('value', 'true')
    assert len(xml.findall("shape[@type='obj']")) == sum(s.startswith('obj ') for s in lines)
    assert len(xml.findall("shape[@type='rectangle']")) == sum(s.startswith('quad ') for s in lines)
    return xml, '\n'.join(lines)+'\n'


def mitsuba(folder, xml):
    import mitsuba as mi
    mi.set_variant('cuda_ad_rgb')
    sensor = xml.find('sensor')
    sensor.find('film/rfilter').set('type', 'box')
    import drjit as dr
    with tempfile.NamedTemporaryFile(dir=folder, suffix='.xml', delete=False) as file:
        file.write(ET.tostring(xml))
    try:
        scene = mi.load_file(file.name, resx=1920, resy=1080, max_depth=3, spp=4)
        # Fix only pixel coordinates. Globally disabling sampler jitter also
        # correlates light samples across pixels and produces structured shadows.
        camera = scene.sensors()[0]
        sampler = camera.sampler()
        count = 3840*2160
        sampler.seed(42, count)
        idx = dr.arange(mi.UInt32, count)
        uv = mi.Point2f((mi.Float(idx % 3840)+0.5)/3840,
                        (mi.Float(idx // 3840)+0.5)/2160)
        ray, weight = camera.sample_ray(0., 0., uv, mi.Point2f(0.5))
        value = scene.integrator().sample(scene, sampler, ray)[0]
        pixels = np.asarray(weight * value).T
        return pixels.reshape(1080,2,1920,2,3).mean(axis=(1,3))
    finally:
        Path(file.name).unlink()


def trace(folder, text, api, room):
    # Keep only positions and face indices, so all engines use face normals.
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        flat = Path(tmp)
        for line in text.splitlines():
            if not line.startswith('obj '):
                continue
            source = folder / line.split()[2]
            target = flat / source.name
            if target.exists():
                continue
            with target.open('wb') as dst, source.open('rb') as src:
                for record in src:
                    if record.startswith(b'v '):
                        dst.write(record)
                    elif record.startswith(b'f '):
                        dst.write(re.sub(rb'/[^\s]*', b'', record))
        return render_flat(folder, text.replace(' models/', ' '+flat.name+'/'), api, room)


def render_flat(folder, text, api, room):
    f = dest / f'{room}-{api}.pfm'
    cmd = command(api, Path('build-hybrid-preview-'+api), folder, f, '--local-scene')
    if api == 'dxr':
        cmd[5] = '3'
        cmd.append('--matched-center')
    else:
        cmd[7] = Path('build-hybrid-preview-vulkan/cuts/matched.spv')
        # Request the stochastic MIS branch. matched.spv sets the actual budget to one.
        cmd[cmd.index('--area-samples')+1] = '2'
        cmd[cmd.index('--indirect-bounces')+1] = '1'
        cmd += ['--direct-mode', 'full-ray', '--mis', '--shadow-segment', 'offset-origin']
    with tempfile.NamedTemporaryFile(mode='w', dir=folder, suffix='.rt', delete=False) as file:
        file.write(text)
    cmd[1] = file.name
    try:
        with f.with_suffix('.log').open('w') as log:
            subprocess.run(cmd, stdout=log, stderr=log, check=True)
    finally:
        Path(file.name).unlink()
    return read_pfm(f, dtype=np.float32).reshape(1080,2,1920,2,3).mean(axis=(1,3))


def run(room):
    folder = root / room
    xml, text = common_scene(folder, room)
    ref = mitsuba(folder, xml)
    for mode in ('mitsuba','dxr','vulkan','original'):
        if mode == 'original':
            im = mitsuba(folder, ET.parse(folder / 'scene_v3.xml').getroot())
        elif mode == 'mitsuba':
            im = ref
        else:
            im = trace(folder, text, mode, room)
        assert im.shape == (1080,1920,3) and np.isfinite(im).all()
        Image.fromarray(display(im)).save(dest/f'{room}-{mode}.png')
        print(json.dumps(dict(room=room, mode=mode, mean=float(im.mean()),
                              mse=float(np.mean((im-ref)**2)))), flush=True)


def gallery():
    sheet = Image.new('RGB', (1280, 2*2*390), '#17191e')
    draw = ImageDraw.Draw(sheet)
    with ZipFile(dest/'matched.zip', 'w') as archive:
        for y, room in enumerate(('kitchen', 'bathroom')):
            for j, mode in enumerate(('original', 'mitsuba', 'dxr', 'vulkan')):
                f = dest/f'{room}-{mode}.png'
                archive.write(f, f.name)
                x, top = 640*(j%2), 390*(2*y+j//2)
                label = 'Mitsuba original materials' if not j else mode.upper()+' common diffuse'
                draw.text((x+10,top+7), room.title()+' / '+label, fill='white')
                with Image.open(f) as im:
                    assert im.size == (1920,1080)
                    sheet.paste(im.resize((640,360),Image.Resampling.LANCZOS), (x,top+28))
    sheet.save(dest/'preview.png')


if __name__ == '__main__':
    for room in ('kitchen','bathroom'):
        run(room)
    gallery()
