"""glTF textured GGX approximation with Light Mix, linking and HDRI NEE."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile

try:
    import numpy as np
    from PIL import Image
except ImportError:
    raise SystemExit(77)

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from pfm import read_pfm
from gltf_to_rt_cli import make_data,make_document


def run(command):
    p=subprocess.run([str(x) for x in command],capture_output=True,text=True)
    if p.returncode: raise AssertionError(f'{command}: {p.stdout}\n{p.stderr}')


def main():
    mix=Path(sys.argv[1]).resolve(); dxr='--dxr' in sys.argv[2:]
    with tempfile.TemporaryDirectory() as folder:
        root=Path(folder); data=make_data()
        (root/'mesh.bin').write_bytes(data)
        image=Image.new('RGB',(2,2))
        image.putdata([(255,64,0),(32,255,128),(64,0,255),(255,255,255)])
        image.save(root/'color.png')
        doc=make_document(data)
        doc['materials'][0]['pbrMetallicRoughness'].update(
            metallicFactor=1,roughnessFactor=.5,
            baseColorTexture={'index':0,'extensions':{'KHR_texture_transform':{'scale':[-.5,2], 'offset':[.25,.5]}}})
        doc['textures']=[{'source':0}]; doc['images']=[{'uri':'color.png'}]
        (root/'input.gltf').write_text(json.dumps(doc),encoding='utf-8')
        run([sys.executable,ROOT/'tools/gltf_to_rt.py',root/'input.gltf',root/'imported','--pbr-approx'])
        run([sys.executable,ROOT/'tools/image_to_pfm.py',root/'color.png',root/'manual.pfm'])
        (root/'expected.obj').write_text('v -0.25 -1 0\nv 0.75 -1 0\nv 0.25 1 0\nvn 0 0 1\nvt 0 0\nvt 1 0\nvt 0.5 1\nf 1/1/1 2/2/1 3/3/1\n',encoding='utf-8')
        common='''size 8 8
camera 0 0 4 0 0 0 0 1 0 36
env .6 .4 .2
material lamp light 4 3 2
object key
quad lamp 1.8 .2 2 .4 0 0 0 -.4 0
object receiver
'''
        import_scene=common+'include imported/scene.rt\nlight-link key include receiver\n'
        expected_scene=common+'''material m ggx .25 .5 .75 .25
albedo-map m manual.pfm
uv-transform m -.5 2 .25 .5
obj m expected.obj
light-link key include receiver
'''
        output=[]
        for name,text in (('imported-scene',import_scene),('manual-scene',expected_scene)):
            source=root/(name+'.rt'); source.write_text(text,encoding='utf-8')
            folder=root/name
            run([mix,source,folder,'32','9023','4','--env-nee',*(['--light-mix'] if dxr else [])])
            output.append(folder)
        for filename in ('beauty.pfm','environment.pfm','remainder.pfm','light_0000.pfm'):
            a=read_pfm(output[0]/filename); b=read_pfm(output[1]/filename)
            np.testing.assert_allclose(a,b,rtol=1e-6,atol=1e-7,err_msg=filename)
        assert np.max(read_pfm(output[0]/'environment.pfm'))>0


if __name__=='__main__': main()
