"""Run with python -m apps.ray_studio.check_present scene.rt ... on Windows."""
from pathlib import Path
import sys
import time
import tkinter as tk
import numpy as np
from PIL import ImageTk
from . import engine
from .presenter import Presenter, gl


def compare(root, api, scene):
    refs = []
    for direct in (False, True):
        canvas = tk.Canvas(root, highlightthickness=0)
        canvas.pack(fill='both', expand=True)
        root.update()
        presenter = Presenter(canvas.winfo_id()) if direct else None
        session = engine.resident.Resident()
        timings = []
        outputs = []
        try:
            session.begin(scene,dict(backend=api,depth=4,direct=direct),api,2)
            assert (session.film is not None) == direct
            assert direct or session.mapping is not None
            for angle in (0,.01,-.01,.02,-.02,0):
                start = time.perf_counter()
                rgb = session.draw([angle,0,0,0,0],1,lambda i,x:None)
                mid = time.perf_counter()
                assert rgb.shape == (1080,1920,3)
                if direct:
                    presenter.show(rgb,0,1920,1080)
                    gl.glFinish()
                else:
                    image = ImageTk.PhotoImage(engine.display(rgb))
                    canvas.delete('all')
                    canvas.create_image(0,0,image=image,anchor='nw')
                root.update_idletasks()
                end = time.perf_counter()
                timings.append([mid-start,end-start])
                outputs.append(rgb)
            assert not session.output.exists()
            print(api,scene.name,direct,'median render / total ms',
                  np.median(timings[1:],axis=0)*1000,flush=True)
            if not direct:
                refs = outputs
                continue
            for ref,gpu in zip(refs,outputs):
                assert np.isfinite(ref).all()
                np.testing.assert_array_equal(ref,gpu.get())
                pixels = presenter.show(gpu,0,1920,1080,verify=True)
                delta = np.abs(pixels.astype(int)-np.asarray(engine.display(ref)))
                print('linear exact, RGB8 mean/max',delta.mean(),delta.max(),flush=True)
                assert delta.max()<=1
        finally:
            session.close()
            if presenter: presenter.close()
            canvas.destroy()


if __name__=='__main__':
    root = tk.Tk()
    root.overrideredirect(True)
    root.geometry('1920x1080+0+0')
    root.attributes('-alpha',.01)
    try:
        for api in ('dxr','vulkan'):
            for path in sys.argv[1:]:
                compare(root,api,Path(path).resolve())
    finally:
        root.destroy()
