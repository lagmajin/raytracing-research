"""Compare linear Cycles multilayer EXR against Vulkan --fixture-mode lobes."""
import argparse
import json
from pathlib import Path
import sys

import numpy as np
import OpenEXR
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
from pfm import read_pfm

# Left, top, right, bottom in the original camera. These are crops, not IDs.
REGIONS = {'whole': (0, 0, 1920, 1080), 'ceiling': (200, 0, 1300, 180),
           'desks': (60, 670, 1040, 980), 'window': (1560, 0, 1920, 640),
           'desktop': (1130, 905, 1550, 983), 'floor': (1058, 845, 1114, 881),
           'teacher': (1110, 650, 1198, 805)}
Y = np.array([.2126, .7152, .0722])


def preview(rgb):
    x = np.clip(rgb, 0, 1)
    return Image.fromarray(np.rint(255*np.where(x <= .0031308, 12.92*x,
                           1.055*x**(1/2.4)-.055)).astype('uint8'))


def compare(exr_path, pfm_path, output):
    output.mkdir(exist_ok=True, parents=True)
    exr = OpenEXR.File(str(exr_path))
    channels = exr.channels()
    prefix, = [s[:-8] for s in channels if s.endswith('Combined')]

    def cycles(name):
        rgb = channels[prefix+name].pixels[:, :, :3]
        if rgb.shape != (1080, 1920, 3) or not np.isfinite(rgb).all():
            raise ValueError(name)
        return rgb.astype(np.float64)

    def vk(name):
        rgb = read_pfm(pfm_path.with_suffix('.'+name+'.pfm') if name else pfm_path)
        if rgb.shape != (1080, 1920, 3):
            raise ValueError(name)
        return rgb

    stats = {}
    tails = {}

    def report(name, a, b):
        stats[name] = {}
        if name in ('beauty','glossy','glossy_direct','glossy_indirect'):
            energy = np.mean((a-b)**2, axis=2)
            y, x = np.unravel_index(energy.argmax(), energy.shape)
            count = int(np.ceil(energy.size*.001))
            top = np.partition(energy.ravel(), -count)[-count:]
            tails[name] = dict(x=int(x), y=int(y), cycles=a[y,x].tolist(),
                               vulkan=b[y,x].tolist(), top_count=count,
                               fraction=float(top.sum()/max(energy.sum(),1e-30)))
            if name == 'glossy_direct':
                box = (x-100,y-100,x+100,y+100)
                inset = Image.new('RGB',(800,400))
                for idx, rgb in enumerate((a,b)):
                    crop = preview(rgb).crop(box).resize((400,400),Image.Resampling.NEAREST)
                    inset.paste(crop,(400*idx,0))
                inset.save(output/'peak.png')
        for region, (x, y, x1, y1) in REGIONS.items():
            c, v = a[y:y1, x:x1], b[y:y1, x:x1]
            stats[name][region] = [float((c @ Y).mean()), float((v @ Y).mean()),
                                   float(np.mean((v-c)**2)**.5)]
        for label, data in [('cycles', a), ('vk', b)]:
            preview(data).save(output / f'{label}-{name}.png', compress_level=2)

    c0, v0 = cycles('Combined'), vk('')
    report('beauty', c0, v0)
    report('base_color', cycles('DiffCol'), vk('base_color'))
    ce, ve = cycles('Emit')+cycles('Env'), vk('emission')
    report('emission', ce, ve)
    direct, indirect = np.zeros((2, *c0.shape)), np.zeros((2, *c0.shape))
    for tag, family in [('Diff','diffuse'), ('Gloss','glossy'), ('Trans','transmission')]:
        color = cycles(tag+'Col')
        merged = np.zeros_like(direct)
        for short, suffix, accum in [('Dir','direct',direct), ('Ind','indirect',indirect)]:
            name = family+'_'+suffix
            pair = np.stack([cycles(tag+short)*color, vk(name)])
            report(name, *pair)
            merged += pair
            accum += pair
        report(family, *merged)
    report('direct', *direct)
    report('indirect', *indirect)
    residual = {}
    for label, original, emission, d, i in zip(('cycles','vk'), (c0,v0), (ce,ve), direct, indirect):
        combined = emission+d+i
        diff = combined-original
        residual[label] = {'rmse':float(np.mean(diff**2)**.5),'max':float(np.abs(diff).max())}
        if not np.allclose(combined, original, atol=3e-5, rtol=3e-5):
            raise ValueError(residual)
    data = {'regions':REGIONS, 'columns':['cycles_linear_Y','vulkan_linear_Y','rgb_rmse'],
            'recomposition':residual, 'tails':tails, 'passes':stats}
    (output/'metrics.json').write_text(json.dumps(data,indent=2)+'\n',encoding='utf8')
    print(residual)
    for group, names in [('overview',('beauty','diffuse','glossy','transmission','emission')),
                         ('light',('base_color','diffuse_direct','diffuse_indirect','glossy_direct','glossy_indirect'))]:
        page = Image.new('RGB',(1024,48+len(names)*314),'#181b20')
        draw = ImageDraw.Draw(page)
        font = ImageFont.load_default(size=19)
        for col, label in enumerate(('cycles','vk')):
            x = col*512
            draw.text((x+12,12), ('Blender Cycles','Vulkan')[col],font=font)
            for row, name in enumerate(names):
                y = 48+row*314
                draw.text((x+12,y), name.replace('_',' ').title(),fill='#bcd5ee',font=font)
                with Image.open(output/f'{label}-{name}.png') as img:
                    page.paste(img.resize((512,288),Image.Resampling.LANCZOS),(x,y+26))
        page.save(output/(group+'.png'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('exr','pfm','output'):
        parser.add_argument(key,type=Path)
    args = parser.parse_args()
    compare(args.exr,args.pfm,args.output)
