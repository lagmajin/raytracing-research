"""Exercise Light Mix composition and keyframe interpolation on known layers."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest import mock

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from pfm import read_pfm
import light_mix_compose as composer


def pfm(path,value):
    with path.open('wb') as f:
        f.write(b'PF\n1 1\n-1.0\n')
        f.write(np.asarray(value,dtype='<f4').tobytes())


def call(folder,output,*args,ok=True):
    p=subprocess.run([sys.executable,str(ROOT/'tools/light_mix_compose.py'),str(folder),str(output),*args],capture_output=True,text=True)
    if (p.returncode==0)!=ok: raise AssertionError(p.stderr)
    return p


def main():
    with tempfile.TemporaryDirectory() as temp:
        d=Path(temp); layers=d/'layers'; layers.mkdir()
        pfm(layers/'rest.pfm',[.25,.5,.75]); pfm(layers/'a.pfm',[1,2,3]); pfm(layers/'b.pfm',[.5,.25,.125])
        manifest={'format':'rt-light-mix-v1','width':1,'height':1,'remainder':'rest.pfm',
                  'lights':[{'index':0,'object':'lamp','file':'a.pfm','rgb':[2,1,0]},
                            {'index':1,'object':'lamp','file':'b.pfm','rgb':[2,1,0]}]}
        (layers/'manifest.json').write_text(json.dumps(manifest),encoding='utf-8')
        default=d/'default.pfm'; call(layers,default)
        np.testing.assert_allclose(read_pfm(default)[0,0],[3.25,2.75,.75],rtol=1e-6,atol=1e-6)
        call(layers,default,ok=False)  # never overwrite an existing output
        config=d/'mix.json'
        config.write_text(json.dumps({'keyframes':[{'time':0,'objects':{'lamp':[0,0,0]}},
                                                    {'time':2,'objects':{'lamp':[2,4,6]}}]}),encoding='utf-8')
        output=d/'frame.pfm'; call(layers,output,'--config',str(config),'--time','1')
        np.testing.assert_allclose(read_pfm(output)[0,0],[1.75,5,10.125],rtol=1e-6,atol=1e-6)
        prefix=d/'animation'; call(layers,prefix,'--config',str(config),'--frames','3','--fps','1')
        np.testing.assert_allclose(read_pfm(d/'animation_0001.pfm'),read_pfm(output),rtol=0,atol=0)
        # The primitive and object intensities multiply; exposure also affects remainder.
        config.write_text(json.dumps({'objects':{'lamp':[2,1,0]},'light_intensity':[2,.5],
                                      'object_intensity':{'lamp':3},'exposure_ev':-1}),encoding='utf-8')
        edited=d/'edited.pfm'; call(layers,edited,'--config',str(config))
        np.testing.assert_allclose(read_pfm(edited)[0,0],[6.875,6.4375,.375],rtol=1e-6,atol=1e-6)
        streamed=d/'streamed.pfm'; call(layers,streamed,'--config',str(config),'--stream')
        np.testing.assert_array_equal(read_pfm(streamed),read_pfm(edited))
        # Relative tint retains each primitive's independent absolute colour.
        tinted={'lights':[[2,1,3],[1,4,2]], 'light_tint':[[.5,1,1],[1,.5,1]],
                'object_tint':{'lamp':[1,2,.5]}, 'object_intensity':{'lamp':2}}
        config.write_text(json.dumps(tinted),encoding='utf-8')
        tint_out=d/'tint.pfm'; call(layers,tint_out,'--config',str(config))
        np.testing.assert_allclose(read_pfm(tint_out)[0,0],[3.25,10.5,10],rtol=1e-6,atol=1e-6)
        tint_stream=d/'tint_stream.pfm'; call(layers,tint_stream,'--config',str(config),'--stream')
        np.testing.assert_array_equal(read_pfm(tint_out),read_pfm(tint_stream))
        # A sparse tint overrides the corresponding full-array entry, but
        # still multiplies the independent object tint and intensity.
        sparse_tint={'lights':[[2,1,3],[1,4,2]], 'light_tint':[[9,9,9],[1,.5,1]],
                     'light_tint_overrides':{'0':[.5,1,1]},
                     'object_tint':{'lamp':[1,2,.5]}, 'object_intensity':{'lamp':2}}
        config.write_text(json.dumps(sparse_tint),encoding='utf-8')
        sparse_tint_out=d/'sparse-tint.pfm'; call(layers,sparse_tint_out,'--config',str(config))
        np.testing.assert_array_equal(read_pfm(sparse_tint_out),read_pfm(tint_out))
        sparse_tint_stream=d/'sparse-tint-stream.pfm'; call(layers,sparse_tint_stream,'--config',str(config),'--stream')
        np.testing.assert_array_equal(read_pfm(sparse_tint_out),read_pfm(sparse_tint_stream))
        config.write_text(json.dumps({'keyframes':[{'time':0,'light_tint_overrides':{'0':[0,1,1]}},
                                                   {'time':2,'light_tint_overrides':{'0':[2,1,1]}}]}),encoding='utf-8')
        sparse_tint_mid=d/'sparse-tint-mid.pfm'; call(layers,sparse_tint_mid,'--config',str(config),'--time','1')
        np.testing.assert_array_equal(read_pfm(sparse_tint_mid),read_pfm(default))
        config.write_text(json.dumps({'keyframes':[{'time':0,'object_tint':{'lamp':[0,1,1]}},
                                                   {'time':2,'object_tint':{'lamp':[2,1,1]}}]}),encoding='utf-8')
        tint_mid=d/'tint_mid.pfm'; call(layers,tint_mid,'--config',str(config),'--time','1')
        np.testing.assert_array_equal(read_pfm(tint_mid),read_pfm(default))
        # Solo selects indices and object names together; mute wins afterward.
        config.write_text(json.dumps({'solo_objects':['lamp'],'mute_lights':[0]}),encoding='utf-8')
        selected=d/'selected.pfm'; call(layers,selected,'--config',str(config))
        np.testing.assert_allclose(read_pfm(selected)[0,0],[1.25,.75,.75],rtol=0,atol=0)
        selected_stream=d/'selected_stream.pfm'; call(layers,selected_stream,'--config',str(config),'--stream')
        np.testing.assert_array_equal(read_pfm(selected),read_pfm(selected_stream))
        config.write_text(json.dumps({'solo_lights':[0],'mute_objects':['lamp']}),encoding='utf-8')
        all_muted=d/'all_muted.pfm'; call(layers,all_muted,'--config',str(config))
        np.testing.assert_array_equal(read_pfm(all_muted),read_pfm(layers/'rest.pfm'))
        config.write_text(json.dumps({'keyframes':[{'time':0,'solo_lights':[0]},
                                                   {'time':2,'solo_lights':[1]}]}),encoding='utf-8')
        faded=d/'solo_fade.pfm'; call(layers,faded,'--config',str(config),'--time','1')
        np.testing.assert_allclose(read_pfm(faded)[0,0],[1.75,1.625,.75],rtol=0,atol=0)
        # Sparse per-face values win over arrays/group colors; group intensity
        # remains an independent multiplier, for CPU and DXR manifests alike.
        sparse={'lights':[[9,9,9],[9,9,9]],'objects':{'lamp':[2,2,2]},
                'light_overrides':{'0':[4,0,1]},'light_intensity':[2,2],
                'light_intensity_overrides':{'1':.5},'object_intensity':{'lamp':2}}
        config.write_text(json.dumps(sparse),encoding='utf-8')
        sparse_out=d/'sparse.pfm'; call(layers,sparse_out,'--config',str(config))
        np.testing.assert_allclose(read_pfm(sparse_out)[0,0],[17.25,1,13],rtol=0,atol=0)
        sparse_stream=d/'sparse-stream.pfm'; call(layers,sparse_stream,'--config',str(config),'--stream')
        np.testing.assert_array_equal(read_pfm(sparse_out),read_pfm(sparse_stream))
        config.write_text(json.dumps({'keyframes':[{'time':0,'light_overrides':{'0':[0,0,0]}},
                                                   {'time':2,'light_overrides':{'0':[2,4,6]}}]}),encoding='utf-8')
        sparse_mid=d/'sparse-mid.pfm'; call(layers,sparse_mid,'--config',str(config),'--time','1')
        np.testing.assert_allclose(read_pfm(sparse_mid)[0,0],[2.25,4.75,9.75],rtol=0,atol=0)
        config.write_text(json.dumps({'light_intensity':[0,1]}),encoding='utf-8')
        with mock.patch.object(composer,'read_pfm',wraps=read_pfm) as reads:
            with mock.patch.object(sys,'argv',['light_mix_compose.py',str(layers),str(d/'zero.pfm'),
                                              '--config',str(config),'--stream']):
                composer.main()
            assert [Path(c.args[0]).name for c in reads.call_args_list]==['rest.pfm','a.pfm','b.pfm','b.pfm']
        call(layers,d/'zero_cached.pfm','--config',str(config))
        np.testing.assert_array_equal(read_pfm(d/'zero.pfm'),read_pfm(d/'zero_cached.pfm'))
        # Interpolate the controls separately before multiplying, including exposure in stops.
        config.write_text(json.dumps({'keyframes':[
            {'time':0,'objects':{'lamp':[0,0,0]},'object_intensity':{'lamp':0},'exposure_ev':0},
            {'time':2,'objects':{'lamp':[2,4,6]},'object_intensity':{'lamp':2},'exposure_ev':2}]}),encoding='utf-8')
        animated=d/'controls.pfm'; call(layers,animated,'--config',str(config),'--time','1')
        np.testing.assert_allclose(read_pfm(animated)[0,0],[3.5,10,20.25],rtol=1e-6,atol=1e-6)
        streaming_prefix=d/'streaming_animation'
        call(layers,streaming_prefix,'--config',str(config),'--frames','3','--fps','1','--stream')
        np.testing.assert_array_equal(read_pfm(d/'streaming_animation_0001.pfm'),read_pfm(animated))
        for bad in ({'light_intensity':[1]}, {'light_intensity':[1,-1]},
                    {'object_intensity':{'missing':1}}, {'object_intensity':{'lamp':True}},
                    {'exposure_ev':1024}, {'exposure_ev':float('nan')},
                    {'light_tint':[[1,1,1]]}, {'light_tint':[[1,1,1],[-1,1,1]]},
                    {'object_tint':{'missing':[1,1,1]}}, {'object_tint':{'lamp':[1,float('inf'),1]}},
                    {'solo_objects':['missing']}, {'mute_objects':['']}, {'solo_lights':[True]},
                    {'mute_lights':[2]}, {'solo_lights':'0'}, {'light_overrides':[]},
                    {'light_overrides':{'01':[1,1,1]}}, {'light_overrides':{'-1':[1,1,1]}},
                    {'light_overrides':{'2':[1,1,1]}}, {'light_overrides':{'0':[1,1,-1]}},
                    {'light_intensity_overrides':{'1':-1}}, {'light_intensity_overrides':{'0':True}},
                    {'light_tint_overrides':[]}, {'light_tint_overrides':{'01':[1,1,1]}},
                    {'light_tint_overrides':{'2':[1,1,1]}}, {'light_tint_overrides':{'0':[1,-1,1]}},
                    {'light_tint_overrides':{'0':[1,True,1]}}):
            config.write_text(json.dumps(bad),encoding='utf-8')
            call(layers,d/'invalid.pfm','--config',str(config),ok=False)
            assert not (d/'invalid.pfm').exists()
        config.write_text('{"objects":{"missing":[1,1,1]}}',encoding='utf-8')
        call(layers,d/'invalid.pfm','--config',str(config),ok=False)
        assert not (d/'invalid.pfm').exists()


if __name__=='__main__': main()
