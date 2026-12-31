"""Windows native viewport comparison, same resident process and poses per pair."""
import ctypes as c
import json
import os
import sys
import tkinter as tk
from pathlib import Path
from time import perf_counter
import numpy as np
import engine


def memory(pids):
    # WDDM dedicated allocations for both producer and viewer. Shared
    # allocations may be attributed twice, so report separately.
    lib=c.WinDLL('pdh')
    q,h=c.c_void_p(),c.c_void_p()
    n,count=c.c_ulong(),c.c_ulong()
    class Item(c.Structure):
        _fields_=[('name',c.c_wchar_p),('status',c.c_ulong),('value',c.c_longlong)]
    if lib.PdhOpenQueryW(None,0,c.byref(q)):
        raise RuntimeError('PDH open')
    try:
        if lib.PdhAddEnglishCounterW(q,r'\GPU Process Memory(*)\Dedicated Usage',0,c.byref(h)):
            raise RuntimeError('PDH counter')
        lib.PdhCollectQueryData(q)
        lib.PdhGetFormattedCounterArrayW(h,0x400,c.byref(n),c.byref(count),None)
        buf=c.create_string_buffer(n.value)
        if lib.PdhGetFormattedCounterArrayW(h,0x400,c.byref(n),c.byref(count),buf):
            raise RuntimeError('PDH sample')
        items=c.cast(buf,c.POINTER(Item))
        return [sum(items[i].value for i in range(count.value)
                    if items[i].status<=1 and items[i].name.startswith(f'pid_{pid}_')) for pid in pids]
    finally:
        lib.PdhCloseQuery(q)


def run(root,frame,api,scene):
    session=engine.resident.Resident()
    try:
        session.begin(scene,dict(backend=api,depth=4,direct=True,compute=True,profile='balanced',ray_only=False,retain_raster=False),api,1)
        display=(frame.winfo_id(),1920,1080,0)
        default=str(int(session.studio))
        for i in range(-2,32):
            pose=[(i%5-2)*.01,0,0,0,0]
            for auto in ((False,) if i<0 else (False,True) if i%2==0 else (True,False)):
                if auto:
                    os.environ.pop('RAY_STUDIO_SERIAL_DISPLAY',None)
                else:
                    os.environ['RAY_STUDIO_SERIAL_DISPLAY']=default
                root.update()
                start=perf_counter()
                film=session.draw(pose,4,lambda *_:None,display)
                wall=(perf_counter()-start)*1000
                if i<0:
                    continue
                sched=session.schedules.get(4)
                row=dict(api=api,scene=scene.stem,i=i,auto=auto,ahead=session.ahead,
                         wall=wall,gpu=session.gpu_ms,raster=session.raster_ms,checks=sched.rechecks if sched else 0)
                if i%8==7:
                    row['memory']=memory((session.proc.pid,os.getpid()))
                # Capture outside draw timing. Both arms perform the same read.
                rgb=film.get()
                assert rgb.shape==(1080,1920,3) and np.isfinite(rgb).all() and np.any(rgb)
                if auto==(i%2==1):
                    ref=rgb
                else:
                    row['peak']=float(abs(ref-rgb).max())
                    assert row['peak']==0, row
                print(json.dumps(row),flush=True)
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
        for scene in sys.argv[1:]:
            for api in os.environ.get('BENCH_APIS','vulkan dxr').split():
                run(root,frame,api,Path(scene).resolve(strict=True))
    finally:
        root.destroy()
