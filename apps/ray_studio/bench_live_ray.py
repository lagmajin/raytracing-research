"""Compare Vulkan resident G-buffer and ray-only paths, including camera motion."""
from bench_feedback import engine, memory, perf_counter, tk, np, os, sys, Path, json

def compare(root,frame,scene):
    refs={}
    force='--force-ray' in sys.argv
    for run,ray in enumerate((False,True,True,False)):
        session=engine.resident.Resident()
        try:
            session.begin(scene,dict(backend='vulkan',depth=4,direct=True,compute=True,
                          profile='balanced' if ray else 'production',**(dict(ray_only=ray) if force else {})),run,1)
            for i in range(-2,16):
                root.update()
                start=perf_counter()
                film=session.draw([(i%5-2)*.01,0,0,0,0],4,lambda *_:None,(frame.winfo_id(),1920,1080,0))
                wall=(perf_counter()-start)*1000
                if i<0: continue
                rgb=film.get()
                assert np.isfinite(rgb).all() and np.any(rgb)
                ref=refs.setdefault(i%5,rgb)
                row=dict(scene=scene.stem,run=run,i=i,ray=ray,wall=wall,gpu=session.gpu_ms,
                         raster=session.raster_ms,peak=float(abs(rgb-ref).max()),rmse=float(np.mean((rgb.astype(float)-ref)**2)**.5))
                if i==15: row['memory']=memory((session.proc.pid,os.getpid()))
                print(json.dumps(row),flush=True)
            if run==1 and row['peak']>0 and force: break
        finally:
            session.close()

if __name__=='__main__':
    root=tk.Tk()
    root.overrideredirect(True)
    root.attributes('-alpha',.01)
    root.attributes('-disabled',True)
    root.geometry('1920x1080+0+0')
    frame=tk.Frame(root)
    frame.pack(fill='both',expand=True)
    root.update()
    try:
        for path in sys.argv[1:]:
            if path!='--force-ray':
                compare(root,frame,Path(path).resolve())
    finally:
        root.destroy()
