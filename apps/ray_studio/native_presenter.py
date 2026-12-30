"""Windows native swapchain client for resident CUDA frames."""
import ctypes as c
import os
from pathlib import Path

import cupy as cp
import numpy as np
from cuda.bindings import runtime as rt
from studio_cuda_film import checked

DLL = Path(os.environ.get('RAY_STUDIO_SWAPCHAIN_DLL',
           Path(__file__).resolve().parents[2]/'out/swap-build/Release/rt_studio_swapchain.dll'))

encode = cp.RawKernel(r"""
__device__ float level(float value,float ev) {
    float x=fmaxf(value,0.f)*ev;
    x=x/(1.f+x);
    return 255.f*(x<=.0031308f ? 12.92f*x : 1.055f*powf(x,1.f/2.4f)-.055f);
}
extern "C" __global__ void present(const float* rgb,uchar4* dst,int pitch,int w,int h,
                                    int sw,int sh,int vw,int vh,float ev) {
    int x=blockIdx.x*blockDim.x+threadIdx.x,y=blockIdx.y*blockDim.y+threadIdx.y;
    if(x>=w || y>=h) return;
    int u=x-(w-vw)/2,v=y-(h-vh)/2;
    uchar4 pixel=make_uchar4(25,20,16,255);
    if(u>=0 && v>=0 && u<vw && v<vh) {
        float sx=vw==sw ? u : (u+.5f)*sw/vw-.5f;
        float sy=vh==sh ? v : (v+.5f)*sh/vh-.5f;
        int ix=int(sx),iy=int(sy);
        float fx=sx-ix,fy=sy-iy;
        int a=3*(iy*sw+ix),b=ix+1<sw?3:0,d=iy+1<sh?sw*3:0;
        #pragma unroll
        for(int k=0;k<3;k++) {
            const float* p=rgb+a+k;
            float value=level(p[0],ev);
            if(vw!=sw || vh!=sh) {
                float row=level(p[d],ev);
                value=(value*(1-fx)+level(p[b],ev)*fx)*(1-fy)+(row*(1-fx)+level(p[d+b],ev)*fx)*fy;
            }
            reinterpret_cast<unsigned char*>(&pixel)[2-k]=(unsigned char)__float2int_rn(value);
        }
    }
    dst[y*pitch+x]=pixel;
}
""",'present')


class NativePresenter:
    def __init__(self,hwnd,api):
        self.api,self.hwnd = api,hwnd
        self.view = self.memory = self.ptr = self.size = None
        lib = self.lib = c.CDLL(str(DLL.resolve()))
        P,U64 = c.c_void_p,c.c_uint64
        lib.open_view.argtypes = [P,c.c_int,U64,c.c_uint,c.c_uint,c.POINTER(P),c.POINTER(U64)]
        lib.open_view.restype = P
        lib.close_view.argtypes = [P]
        lib.close_view.restype = None
        lib.present_view.argtypes = [P,c.c_int]
        lib.view_error.restype = c.c_char_p
        self.id = int.from_bytes(cp.cuda.runtime.getDeviceProperties(cp.cuda.Device().id)['luid'],'little')

    def resize(self,w,h):
        if (w,h)==self.size: return
        self.close()
        handle,amount = c.c_void_p(),c.c_uint64()
        self.view = self.lib.open_view(self.hwnd,self.api=='vulkan',self.id,w,h,c.byref(handle),c.byref(amount))
        if not self.view:
            raise RuntimeError(self.lib.view_error().decode())
        try:
            desc = rt.cudaExternalMemoryHandleDesc()
            kind = rt.cudaExternalMemoryHandleType
            desc.type = (kind.cudaExternalMemoryHandleTypeD3D12Resource if self.api=='dxr'
                         else kind.cudaExternalMemoryHandleTypeOpaqueWin32)
            desc.handle.win32.handle = handle.value
            desc.size = amount.value
            desc.flags = rt.cudaExternalMemoryDedicated if self.api=='dxr' else 0
            self.memory = checked(rt.cudaImportExternalMemory(desc))
            buf = rt.cudaExternalMemoryBufferDesc()
            self.pitch = (w+63)&~63
            buf.size = self.pitch*h*4
            self.ptr = checked(rt.cudaExternalMemoryGetMappedBuffer(self.memory,buf))
            self.size = w,h
        except Exception:
            self.close()
            raise

    def show(self,rgb,ev,width,height,*,verify=False):
        self.resize(width,height)
        h,w,_ = rgb.shape
        scale = min(width/w,height/h,1)
        vw,vh = max(1,round(w*scale)),max(1,round(h*scale))
        args = tuple(map(np.int32,(self.pitch,width,height,w,h,vw,vh)))
        encode(((width+15)//16,(height+15)//16),(16,16),
               (cp.ascontiguousarray(rgb,dtype=cp.float32),np.uint64(int(self.ptr)),*args,np.float32(2**float(ev))))
        cp.cuda.get_current_stream().synchronize()
        if not self.lib.present_view(self.view,verify):
            raise RuntimeError(self.lib.view_error().decode())
        if verify:
            # Native validation copies the back buffer back into the shared allocation.
            pixels = np.empty((height,self.pitch,4),np.uint8)
            checked(rt.cudaMemcpy(pixels.ctypes.data,int(self.ptr),pixels.nbytes,
                                  rt.cudaMemcpyKind.cudaMemcpyDeviceToHost))
            x,y=(width-vw)//2,(height-vh)//2
            return pixels[y:y+vh,x:x+vw,2::-1].copy()

    def close(self):
        if self.ptr is not None:
            checked(rt.cudaFree(self.ptr))
            self.ptr = None
        if self.memory is not None:
            checked(rt.cudaDestroyExternalMemory(self.memory))
            self.memory = None
        if self.view:
            self.lib.close_view(self.view)
            self.view = self.size = None
