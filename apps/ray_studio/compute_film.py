"""D3D12 / Vulkan shared-film consumer. No CUDA or OpenGL dependencies."""
import ctypes as c
import os
from pathlib import Path

import numpy as np


class ComputeFilm:
    """One live linear mean per resident session. Only download on explicit capture."""
    def __init__(self,session,api):
        dll = Path(os.environ.get('RAY_STUDIO_SWAPCHAIN_DLL',
                   Path(__file__).resolve().parents[2]/'out/swap-build/Release/rt_studio_swapchain.dll'))
        lib = self.lib = c.CDLL(str(dll.resolve()))
        P,U,Q = c.c_void_p,c.c_uint,c.c_uint64
        lib.open_compute_pair.argtypes = [P,c.c_int,Q,U,U,P,U,U,P]
        lib.open_compute_pair.restype = P
        lib.close_view.argtypes = [P]
        lib.close_view.restype = None
        lib.show_compute_pair.argtypes = [P,U,U,c.c_float,U,U,c.c_int]
        lib.read_compute.argtypes = [P,c.c_int,P,Q]
        lib.view_error.restype = c.c_char_p
        self.api = api
        self.preaveraged = session.studio
        self.view = self.size = None
        info = session.ready
        self.id = info['cuda_luid']
        self.shape = info['cuda_height'],info['cuda_width'],3
        if info['cuda_bytes'] < self.shape[0]*self.shape[1]*32:
            raise ValueError('Rebuild renderer for shared accumulation')
        self.win = c.WinDLL('kernel32',use_last_error=True)
        self.win.DuplicateHandle.argtypes = [P,P,P,c.POINTER(P),U,c.c_int,U]
        self.win.CloseHandle.argtypes = [P]
        self.slot = 0
        self.mean = P()
        self.handle = P()
        if api=='dxr':
            if not self.win.DuplicateHandle(int(session.proc._handle),info['cuda_mean'],-1,
                                            c.byref(self.mean),0,False,2):
                raise c.WinError(c.get_last_error())
        elif not info.get('cuda_pair'):
            raise RuntimeError('Rebuild Vulkan renderer for paired display')
        if not self.win.DuplicateHandle(int(session.proc._handle),info['cuda_handle'],-1,
                                        c.byref(self.handle),0,False,2):
            error = c.WinError(c.get_last_error())
            self.close()
            raise error

    def close(self):
        if self.view:
            self.lib.close_view(self.view)
            self.view = self.size = None
        if self.mean:
            self.win.CloseHandle(self.mean)
            self.mean = None
        if self.handle:
            self.win.CloseHandle(self.handle)
            self.handle = None

    def _read(self,packed):
        if not self.view:
            raise RuntimeError('No active compute frame')
        w,h = self.size[1:]
        data = (np.empty((h,(w+63)&~63,4),np.uint8) if packed else
                np.empty((*self.shape[:2],4),np.float32))
        if not self.lib.read_compute(self.view,packed,data.ctypes.data,data.nbytes):
            raise RuntimeError(self.lib.view_error().decode())
        return data

    def get(self):
        return self._read(False)[:,:,:3].copy()

    def show(self,hwnd,width,height,ev,batch=0,verify=False):
        h,w,_ = self.shape
        if self.size!=(hwnd,width,height):
            if self.view:
                self.lib.close_view(self.view)
            self.size = None
            self.view = self.lib.open_compute_pair(hwnd,self.api=='vulkan',self.id,width,height,self.handle,w,h,self.mean)
            if not self.view:
                raise RuntimeError(self.lib.view_error().decode())
            self.size = hwnd,width,height
        scale = min(width/w,height/h,1)
        vw,vh = max(1,round(w*scale)),max(1,round(h*scale))
        if self.preaveraged:
            batch = 0xffffffff
        if not self.lib.show_compute_pair(self.view,self.slot,batch,2**float(ev),vw,vh,verify):
            raise RuntimeError(self.lib.view_error().decode())
        if verify:
            x,y=(width-vw)//2,(height-vh)//2
            return self._read(True)[y:y+vh,x:x+vw,2::-1].copy()
