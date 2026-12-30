"""Compare actual swapchain pixels against fixed-pose linear GPU references."""
from pathlib import Path
import argparse
import time
import tkinter as tk

import numpy as np
from main import Studio, messagebox
import engine


def measure(app,api,scene,compute,folder):
    app.load(scene.resolve())
    for key,value in dict(backend=api,direct=True,ring=True,native=True,compute=compute,spp=4,progressive=True,
                          width=1920,height=1080,depth=4).items():
        app.values[key].set(value)
    times = []
    for i,angle in enumerate((0,1,-1,2,-2,0)):
        pose = [angle,0,1,0,0]
        app.orbit = pose.copy()
        start = time.perf_counter()
        app.render()
        while app.job:
            app.root.update()
            if time.perf_counter()-start>150:
                raise TimeoutError(scene)
        times.append((time.perf_counter()-start)*1000)
        assert app.orbit==pose and app.timer is None and not app.cancel.is_set()
        if compute:
            assert app.session.compute and not app.session.film
        else:
            assert app.session.film.sync and app.session.serial==4*(i+1)
        assert app.presentation==('compute-'+api if compute else api) and app.values['direct'].get()
        rgb = app.passes['Beauty']
        ref = np.load(folder/f'{api}-{scene.stem}-{i}.npy')
        np.testing.assert_array_equal(ref,rgb.get())
        w,h = app.surface.winfo_width(),app.surface.winfo_height()
        assert w>=1920 and h>=1080 and rgb.shape==(1080,1920,3)
        pixels = (rgb.show(app.surface.winfo_id(),w,h,0,verify=True) if compute else
                  app.presenter.show(rgb,0,w,h,verify=True))
        delta = abs(pixels.astype(int)-np.asarray(engine.display(ref)))
        print(api,scene.stem,compute,i,'peak',delta.max(),'mean',delta.mean(),flush=True)
        assert delta.max()<=1
    print(api,scene.stem,compute,np.round(times,2),'median',np.median(times[1:]),flush=True)
    app.session.close()


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    parser.add_argument('scenes',type=Path,nargs='+')
    parser.add_argument('--cuda-first',action='store_true')
    args = parser.parse_args()
    root = tk.Tk()
    app = Studio(root)
    root.attributes('-alpha',.01)
    root.attributes('-disabled',True)
    root.geometry('2300x1200+0+0')
    root.update()
    messagebox.showerror = lambda title,message: print(title,message,flush=True)
    try:
        for api in ('dxr','vulkan'):
            for path in args.scenes:
                for compute in (not args.cuda_first,args.cuda_first):
                    measure(app,api,path,compute,args.folder)
    finally:
        app.close()
