"""Produce full-HD room comparison galleries, with native Mitsuba 3 reference."""
import json
import time
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from PIL import Image, ImageDraw
from room_shutter import dest, rooms, modes, root, out, display


def original(room):
    import mitsuba as mi
    import drjit as dr
    mi.set_variant('cuda_ad_rgb')
    scene = mi.load_file(str(root/room/'scene_v3.xml'), resx=1920, resy=1080)
    # Keep the source XML materials, depth and tent filter. Split for VRAM.
    rgb = np.zeros((1080,1920,3), np.float64)
    times = []
    for seed in range(8):
        dr.sync_thread()
        start = time.perf_counter()
        result = mi.render(scene, spp=4, seed=1103+seed)
        dr.eval(result)
        dr.sync_thread()
        times.append(time.perf_counter()-start)
        rgb += np.array(result)
    rgb /= 8
    assert np.isfinite(rgb).all()
    Image.fromarray(display(rgb)).save(dest/f'{room}-original32.png')
    return dict(room=room, mean=float(rgb.mean()), seconds_per_four=times)


def gallery(name, columns, files):
    sheet=Image.new('RGB',(len(columns)*480,2*300),'#151920')
    draw=ImageDraw.Draw(sheet)
    with ZipFile(dest/(name+'.zip'),'w') as z:
        for y,room in enumerate(rooms):
            for x,(label,template) in enumerate(columns):
                p=Path(str(template).format(room=room))
                with Image.open(p) as im:
                    assert im.size==(1920,1080)
                    sheet.paste(im.resize((480,270),Image.Resampling.LANCZOS),(480*x,300*y+28))
                draw.text((480*x+10,300*y+6),room.title()+' / '+label,fill='white')
                z.write(p,p.name)
            for template in files:
                p=Path(str(template).format(room=room))
                z.write(p,p.name)
    sheet.save(dest/(name+'.png'))


def report():
    rows=[json.loads(s) for s in Path('out/resrun.log').read_text().splitlines()]
    assert len(rows)==16
    for room in rooms:
        for api in ('dxr','vulkan'):
            jobs={r['mode']:r for r in rows if r['room']==room and r['api']==api}
            assert set(jobs)==set(modes)
            assert jobs['castref']['shutter_mse']>0
            for mode in ('castcert','castplane'):
                if jobs[mode]['peak']>0.001:
                    raise ValueError(f'{room} {api} {mode} exceeds HDR comparison tolerance')
    refs=[original(room) for room in rooms]
    high=[json.loads(s) for s in Path('out/high32.log').read_text().splitlines()]
    assert len(high)==4
    for r in rows+high:
        if r['mode'] not in ('roomhq','quality32'):
            continue
        room,api=r['room'],r['api']
        def pixels(path):
            with Image.open(path) as im:
                return np.asarray(im,dtype=np.float32)/255.
        target=pixels(dest/f'{room}-original32.png')
        for label,path in [('diffuse',out/'matched'/f'{room}-{api}.png'),
                           ('textured',dest/f"{room}-{api}-{r['mode']}.png")]:
            r[label+'_display_rmse']=float(np.sqrt(np.mean((pixels(path)-target)**2)))
    data=dict(device='RTX 4070 Ti',resolution=[1920,1080],samples=4,depth=3,
              shutter_points=32,results=rows,quality32_depth6=high,mitsuba_original32=refs)
    Path('docs/measurements/room-shutter.json').write_text(json.dumps(data,indent=2)+'\n')
    gallery('materials',[
        ('Mitsuba XML 4 spp',out/'matched'/'{room}-original.png'),
        ('DXR 4 spp',dest/'{room}-dxr-roomhq.png'),
        ('Vulkan 4 spp',dest/'{room}-vulkan-roomhq.png')],
        [dest/'{room}-original32.png']+
        [out/'matched'/('{room}-'+api+'.png') for api in ('dxr','vulkan')])
    gallery('quality',[
        ('Mitsuba XML 32 spp',dest/'{room}-original32.png'),
        ('DXR 32 spp',dest/'{room}-dxr-quality32.png'),
        ('Vulkan 32 spp',dest/'{room}-vulkan-quality32.png')],[])
    gallery('shadows',[(api.upper()+' / '+label,dest/('{room}-'+api+'-'+mode+'.png'))
             for api in ('dxr','vulkan') for label,mode in [('32 tests','castref'),('planar','castplane')]],
             [dest/('{room}-'+api+'-castcert.png') for api in ('dxr','vulkan')])


if __name__=='__main__':
    report()
