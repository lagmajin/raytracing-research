"""Run without a GPU. Verify policy and project settings independently of rendering."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import tkinter as tk

import engine
import main
import studio_profiles as policy


def check():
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
            assert policy.select(a,True)==('segment' if backend=='dxr' else 'base')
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
