"""Run without a GPU. Verify policy and project settings independently of rendering."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import tkinter as tk

import engine
import main
import studio_profiles as policy
import render


def check():
    from display_schedule import DisplaySchedule
    for initial in (True,False):
        scheduler=DisplaySchedule(initial)
        for i in range(8):
            ahead=scheduler.next_mode()
            scheduler.observe(ahead,12 if ahead==initial else 10,8)
        assert scheduler.next_mode()!=initial
        for gpu in (8,8,14,8):
            scheduler.observe(scheduler.next_mode(),11,gpu)
        assert scheduler.rechecks==0
        for _ in range(2):
            scheduler.observe(scheduler.next_mode(),15,14)
        assert scheduler.rechecks==1 and len(scheduler.plan)==8
        for _ in range(8):
            ahead=scheduler.next_mode()
            scheduler.observe(ahead,16 if ahead==initial else 22,14)
        assert scheduler.next_mode()==initial
    import studio_feedback as feedback
    from tune_preparation import choose
    slow=feedback.advance({},10,18,2)
    assert not feedback.advance(slow,10,11,1)
    probe=feedback.advance(slow,10,17,2)
    assert probe['control']
    probe=feedback.advance(probe,10,12,1)
    assert not feedback.advance(probe,10,13,3)['control']
    held=feedback.advance(probe,10,12,1)
    assert held['control']
    for _ in range(4):
        held=feedback.advance(held,10,15,1)
    assert not held
    with TemporaryDirectory() as tmp:
        path=Path(tmp)/'sample.prep.json'
        path.touch()
        record=dict(selected='local',rows=dict(local=[dict(ms=10)],original=[dict(ms=20)]))
        for api,marker in [('dxr',b'gpu_dispatch_ms='),('vulkan',b'workload_ms=')]:
            for ms in (18,25,28):
                run=feedback.start(path,record,api)
                assert not run['state'].get('control')
                feedback.finish(run,marker+str(ms).encode(),2)
            assert feedback.start(path,record,api)['state']['control']
            run['path'].unlink()

    base=dict(ms=10,wall=1,local=100,peak=0)
    fast=dict(ms=8,wall=.7,local=110,peak=0)
    rows=dict(original=[base,base],local=[fast,fast])
    assert choose(rows)=='local' and choose(rows,1)=='original'
    for change in (dict(peak=.001),dict(ms=12),dict(wall=.98),dict(local=131)):
        assert choose(dict(rows,local=[fast,dict(fast,**change)]))=='original'
    with patch.object(render,'executable',return_value='probe'), TemporaryDirectory() as tmp:
        key=Path(tmp)/'test.json'
        opts=SimpleNamespace(scene=Path(tmp)/'unused.rt',backend='vulkan',build=None,
                             profile='balanced',spp=7,depth=3,guides=None,seed=42)
        for api in ('cpu','dxr','vulkan'):
            opts.backend=api
            for inline in (True,False):
                opts.obj_memory='auto'
                _,env=render.command(opts,Path('out.pfm'),False,inline=inline)
                assert env['RT_FAST_LOAD']=='1'
                assert ('RT_OBJ_ARENA' in env)==(api!='vulkan')
                assert ('RT_OBJ_BALANCE' in env)==(api!='vulkan')
                opts.obj_memory='original'
                _,env=render.command(opts,Path('out.pfm'),False,inline=inline)
                assert 'RT_OBJ_ARENA' not in env and 'RT_OBJ_BALANCE' not in env
        del opts.obj_memory
        for api in ('dxr','vulkan'):
            opts.backend=api
            for mode in ('original','local','pool','pack','release','all','lean'):
                opts.gpu_memory=mode
                offline=mode in ('pack','release','all','lean')
                assert policy.needs_offline(dict(gpu_memory=mode),opts.scene)==offline
                cmd,env=render.command(opts,Path('out.pfm'),False)
                assert ('--local-scene' in cmd)==(mode not in ('original','lean'))
                assert ('RT_SCENE_POOL' in env)==(mode in ('pool','all'))
                assert ('RT_AS_PACK' in env)==(mode in ('pack','all','lean'))
                assert ('RT_STAGE_RELEASE' in env)==(mode in ('release','all','lean'))
                if not offline:
                    _,env=render.command(opts,Path('out.pfm'),False,inline=True)
                    assert ('RT_SCENE_POOL' in env)==(mode=='pool')
        opts.scene.write_text('camera test')
        opts.gpu_memory='virtual'
        cmd,env=render.command(opts,Path('out.pfm'),False)
        assert '--packed-vertices' in cmd and '--ray-only' in cmd
        assert env['RT_VT_FILE']==render.command(opts,Path('out.pfm'),False)[1]['RT_VT_FILE']
        opts.scene=opts.scene.with_name('second-export.rt')
        opts.scene.write_text('camera test')
        assert env['RT_VT_FILE']==render.command(opts,Path('out.pfm'),False)[1]['RT_VT_FILE']
        opts.scene.write_text('camera changed')
        assert env['RT_VT_FILE']!=render.command(opts,Path('out.pfm'),False)[1]['RT_VT_FILE']
        assert policy.needs_offline(dict(gpu_memory='virtual'),opts.scene)
        for m in ('hot','metadata','ray-hot'):
            opts.gpu_memory=m
            assert policy.needs_offline(dict(gpu_memory=m),opts.scene)
            cmd,env=render.command(opts,Path('out.pfm'),False)
            assert ('--packed-vertices' in cmd)==(m=='ray-hot')
            assert env.get('RT_HOT_STREAM')==(None if m=='ray-hot' else m)
            assert '--local-scene' in cmd and 'RT_AS_PACK' in env
            for opts.backend,studio,inline in [('dxr',False,False),('vulkan',True,False),('vulkan',False,True)]:
                if studio and m=='ray-hot':
                    cmd,env=render.command(opts,Path('out.pfm'),True)
                    assert '--packed-vertices' in cmd and 'RT_STUDIO_NATIVE' in env
                    continue
                try:
                    render.command(opts,Path('out.pfm'),studio,inline=inline)
                except ValueError:
                    continue
                raise AssertionError('incompatible selective placement')
        opts.gpu_memory='auto'
        opts.profile='production'
        for api in ('dxr','vulkan'):
            opts.backend=api
            for inline in (True,False):
                for studio in (True,False):
                    cmd,env=render.command(opts,Path('out.pfm'),studio,inline=inline)
                    assert ('RT_AS_PACK' in env)==(not inline)
                    expected='32' if api=='dxr' else '128'
                    assert env.get('RT_STUDIO_LOCAL')==(expected if studio and not inline else None)
                    assert ('--packed-vertices' in cmd)==(studio and not inline and api=='vulkan')
                    assert ('RT_SCENE_POOL' in env)==(not inline and ((api=='dxr') != studio))
            opts.fiber_shadow='auto'
            cmd,env=render.command(opts,Path('out.pfm'),True)
            assert env['RT_STUDIO_LOCAL']==('stable' if api=='dxr' else '128')
            for option in ('transmit','knots','light','tau16','tau10','tau16-light','tau-safe','shared-dsm','bundle','pixel','stable','bundle-stable','axis','axis-stable','direct-cell','optical','obb','obb-stable','obb-lite','obb-lite-stable','bracket','bracket-wide'):
                opts.fiber_shadow=option
                cmd,env=render.command(opts,Path('out.pfm'),True)
                assert env['RT_STUDIO_LOCAL']==option
                for studio,inline in ((True,True),(False,False)):
                    try:
                        render.command(opts,Path('out.pfm'),studio,inline=inline)
                    except ValueError:
                        continue
                    raise AssertionError('unsupported hair experiment')
            for layout in ('contiguous','spatial','density','rotate','directions','oriented2','oriented','oriented8','oriented16','oriented32','oriented64','guided','adaptive'):
                opts.fiber_blas=layout
                if layout=='guided':opts.fiber_plan='234'
                _,env=render.command(opts,Path('out.pfm'),True)
                assert env['RT_FIBER_FOREST']==layout
                if layout=='guided':
                    assert env['RT_FIBER_PLAN']=='234'
                    del opts.fiber_plan
            opts.fiber_shadow='auto'
            for q in ('packed','direct','shadow'):
                opts.wave_queue=q
                _,env=render.command(opts,Path('out.pfm'),True)
                assert env['RT_STUDIO_LOCAL']==q+'-queue'
            del opts.wave_queue
            opts.diffuse_rr=True
            _,env=render.command(opts,Path('out.pfm'),True)
            assert env['RT_STUDIO_LOCAL']=='diffuse-rr'
            del opts.diffuse_rr
            if api=='vulkan':
                opts.material_kernel='wrap-link'
                _,env=render.command(opts,Path('out.pfm'),True)
                assert env['RT_STUDIO_WRAP_ONCE']==env['RT_STUDIO_LINKS']=='1'
                del opts.material_kernel
            del opts.fiber_blas
            del opts.fiber_shadow
        opts.profile='balanced'
        del opts.gpu_memory
        import json
        with patch.object(policy,'history_file',return_value=key):
            for backend,mode in [('dxr','local'),('vulkan','compact'),('vulkan','wide'),('vulkan','host-packed')]:
                opts.backend=backend
                path=key.with_suffix('.prep.json')
                for memory in ('hot','ray-hot'):
                    path.write_text(json.dumps(dict(version=1,key=path.name,selected='gpu-'+memory)))
                    cmd,env=render.command(opts,Path('out.pfm'),False)
                    assert ('RT_HOT_STREAM' in env)==(backend=='vulkan' and memory=='hot')
                    assert ('--packed-vertices' in cmd)==(backend=='vulkan' and memory=='ray-hot')
                path.write_text(json.dumps(dict(version=1,key=path.name,selected='gpu-all')))
                cmd,env=render.command(opts,Path('out.pfm'),False)
                assert '--local-scene' in cmd and all(k in env for k in ('RT_SCENE_POOL','RT_AS_PACK','RT_STAGE_RELEASE'))
                opts.gpu_memory='local'
                assert 'RT_AS_PACK' not in render.command(opts,Path('out.pfm'),False)[1]
                del opts.gpu_memory
                path.write_text('invalid')
                assert '--local-scene' not in render.command(opts,Path('out.pfm'),False)[0]
                path.write_text(json.dumps(dict(version=1,key=path.name,selected=mode)))
                cmd,env=render.command(opts,Path('out.pfm'),False)
                assert cmd.count('--local-scene')==int(mode!='host-packed') and env['RT_RETIRE_SCRATCH']=='1'
                assert ('--ray-only' in cmd)==(backend=='vulkan')
                assert ('--packed-vertices' in cmd)==(mode in ('compact','host-packed'))
                assert '--local-scene' not in render.command(opts,Path('out.pfm'),False,inline=True)[0]
                opts.scene_memory='original'
                assert '--local-scene' not in render.command(opts,Path('out.pfm'),False)[0]
                opts.scene_memory='auto'
                opts.profile='production'
                assert '--local-scene' not in render.command(opts,Path('out.pfm'),False)[0]
                opts.profile='balanced'
    for backend in ('dxr','vulkan'):
        for route in policy.ROUTES:
            studio=route in policy.STUDIO or route in policy.PILOTS
            a=SimpleNamespace(profile='custom',route=route,backend=backend,guides=None,spp=4,depth=4)
            env={}
            cmd=[] if studio else ['--path-global']
            policy.configure(a,studio,False,cmd,env)
            if route in policy.BIN_LAYOUTS:
                assert env['RT_BIN_LAYOUT']==policy.BIN_LAYOUTS[route]
                env={}
                policy.configure(a,True,False,[],env)
                assert env['RT_BIN_LAYOUT']==policy.BIN_LAYOUTS[route]
            if route in policy.LAYOUTS:
                assert ('--path-half' in cmd)==('packed' in route)
                assert ('--path-wave-sort' in cmd)==('sorted' in route)
            if route in policy.LOCAL:
                assert env['RT_PATH_STUDY']==route and cmd==['--path-adaptive']
            if route in policy.STUDIO:
                key,value=policy.STUDIO[route]
                assert env['RT_STUDIO_'+key]==value
            if route in ('segment','cost'):
                assert cmd==['--path-global']
                env=dict(RT_STUDIO_GLASS='1',RT_STUDIO_NTC='quality',RT_STUDIO_INDIRECT='1')
                policy.configure(a,True,True,[],env)
                assert env['RT_STUDIO_BUDGET']==route and len(env)==4
            a.capture=True
            assert policy.select(a,studio)=='base'
        a.capture=False
        a.profile='balanced'
        with patch.object(policy,'adapter',return_value='unknown'):
            assert policy.select(a,True)=='base'
        with TemporaryDirectory() as tmp, patch.object(policy,'adapter',return_value='NVIDIA GeForce RTX 4070 Ti, 621.47'):
            a.scene=Path(tmp)/'arbitrary.rt'
            a.scene.write_text('size 1920 1080')
            assert policy.select(a,True)=='base'
            a.scene.write_text('size 400 200')
            assert policy.select(a,True)=='base'
        a.profile='custom'
        a.route='thin'
        try:
            policy.select(a,True)
        except ValueError:
            pass
        else:
            raise AssertionError('unsafe history alias')
        a.backend='cpu'
        assert policy.select(a,False)=='base'
    root=tk.Tk()
    root.withdraw()
    try:
        app=main.Studio(root)
        assert app.settings()['profile']=='production'
        assert app.settings()['gpu_memory']=='auto'
        assert app.settings()['fiber_shadow']=='auto'
        assert app.settings()['gpu_schedule']=='independent'
        assert app.settings()['fiber_blas']=='auto'
        app.values['fiber_blas'].set('spatial')
        assert app.settings()['fiber_blas']=='spatial'
        app.values['fiber_blas'].set('single')
        app.values['profile'].set('custom')
        app.values['route'].set('cost')
        assert policy.needs_offline(app.settings(),Path('scene.obj'))
        app.load(engine.ROOT/'scenes/softbox_blocks.rt')
        assert app.settings()['profile']=='production'
    finally:
        root.destroy()
    print('Profile and GUI checks passed')


if __name__=='__main__':
    check()
