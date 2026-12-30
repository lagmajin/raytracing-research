"""Progressive GUI comparison. Run on each revision with identical input scenes."""
import argparse
from pathlib import Path
import time
import tkinter as tk

import numpy as np

from main import Studio, messagebox
from presenter import gl
import engine


def compare(app, api, scene, folder, record):
    app.load(scene.resolve())
    for key,value in dict(backend=api,direct=True,spp=4,progressive=True,
                          width=1920,height=1080,depth=4).items():
        app.values[key].set(value)
    times = []
    for index,angle in enumerate((0,1,-1,2,-2,0)):
        expected = [angle,0,1,0,0]
        app.orbit = expected.copy()
        start = time.perf_counter()
        app.render()
        while app.job:
            app.root.update()
            if time.perf_counter()-start>150:
                raise TimeoutError(scene)
        gl.glFinish()
        times.append((time.perf_counter()-start)*1000)
        assert app.orbit==expected and app.timer is None and not app.cancel.is_set()
        assert app.values['spp'].get()=='4' and app.values['progressive'].get()
        rgb = app.passes['Beauty']
        assert app.session.film and rgb.shape==(1080,1920,3) and app.presenter
        target = folder/f'{api}-{scene.stem}-{index}.npy'
        if record:
            with target.open('xb') as file:
                np.save(file,rgb.get())
        else:
            ref = np.load(target)
            assert np.isfinite(ref).all()
            np.testing.assert_array_equal(ref,rgb.get())
            assert app.surface.winfo_width()>=1920 and app.surface.winfo_height()>=1080
            rendered = app.presenter.show(rgb,0,1920,1080,verify=True)
            diff = abs(rendered.astype(int)-np.asarray(engine.display(ref)))
            print('RGB8 max',diff.max())
            assert diff.max()<=1
    print(api,scene,'ms',np.round(times,2),'warm median',np.median(times[1:]),flush=True)
    app.session.close()


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    parser.add_argument('scenes',type=Path,nargs='+')
    parser.add_argument('--record',action='store_true')
    args = parser.parse_args()
    if args.record:
        args.folder.mkdir(parents=True,exist_ok=True)
    root = tk.Tk()
    app = Studio(root)
    root.attributes('-alpha',.01)
    root.attributes('-disabled',True)  # A translucent window still receives wheel input.
    root.geometry('2300x1200+0+0')
    root.update()
    messagebox.showerror = lambda title,message: print(title,message,flush=True)
    try:
        for api in ('dxr','vulkan'):
            for scene in args.scenes:
                compare(app,api,scene,args.folder,args.record)
    finally:
        app.close()
