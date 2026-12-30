"""Windows CUDA/OpenGL viewport. GL context and texture belong to the Tk thread."""
import ctypes as c
import struct
import os

import cupy as cp
import numpy as np
from cuda.bindings import runtime as rt
from studio_cuda_film import checked

P, U, I = c.c_void_p, c.c_uint, c.c_int
user, gdi, gl = map(c.WinDLL, ('user32','gdi32','opengl32'))


def bind(lib,name,result,*args):
    fn = getattr(lib,name)
    fn.argtypes, fn.restype = args,result
    return fn


dc_for = bind(user,'GetDC',P,P)
release = bind(user,'ReleaseDC',I,P,P)
choose = bind(gdi,'ChoosePixelFormat',I,P,P)
set_format = bind(gdi,'SetPixelFormat',I,P,I,P)
get_format = bind(gdi,'GetPixelFormat',I,P)
swap = bind(gdi,'SwapBuffers',I,P)
create = bind(gl,'wglCreateContext',P,P)
current = bind(gl,'wglMakeCurrent',I,P,P)
destroy = bind(gl,'wglDeleteContext',I,P)



RGBA = 0x1908
BYTE = 0x1401
TEXTURE = 0x0DE1
DISPLAY = cp.RawKernel(r"""
extern "C" __global__ void encode(const float* rgb, cudaSurfaceObject_t dst, int width, int count, float exposure) {
    int i = blockIdx.x*blockDim.x+threadIdx.x;
    if(i>=count) return;
    uchar4 color;
    #pragma unroll
    for(int k=0;k<3;k++) {
        float x = fmaxf(rgb[i*3+k],0.f)*exposure;
        x = x/(1.f+x);
        float y = x<=.0031308f ? 12.92f*x : 1.055f*powf(x,1.f/2.4f)-.055f;
        reinterpret_cast<unsigned char*>(&color)[k] = (unsigned char)__float2int_rn(255.f*y);
    }
    color.w=255;
    surf2Dwrite(color,dst,(i%width)*4,i/width);
}
""",'encode')


class Presenter:
    def __init__(self, hwnd):
        self.hwnd = hwnd
        self.dc = dc_for(hwnd)
        self.context = self.resource = None
        self.shape = None
        self.texture = U()
        self.pending = []
        try:
            descriptor = c.create_string_buffer(40)
            # PFD_DRAW_TO_WINDOW | PFD_SUPPORT_OPENGL | PFD_DOUBLEBUFFER, RGBA.
            struct.pack_into('<HHIBB',descriptor,0,40,1,0x25,0,32)
            if not get_format(self.dc):
                fmt = choose(self.dc,descriptor)
                if not fmt or not set_format(self.dc,fmt,descriptor):
                    raise RuntimeError('No double-buffered OpenGL pixel format')
            self.context = create(self.dc)
            self.activate()
            # Window compositor and driver may still throttle presentation.
            self.immediate = False
            if os.getenv('RAY_STUDIO_SWAP_INTERVAL','0')=='0':
                lookup = bind(gl,'wglGetProcAddress',P,c.c_char_p)
                ptr = lookup(b'wglSwapIntervalEXT')
                if ptr not in (None,1,2,3,P(-1).value):
                    self.immediate = bool(c.WINFUNCTYPE(I,I)(ptr)(0))
            self.stream = cp.cuda.Stream(non_blocking=True)
            gl.glGenTextures(1,c.byref(self.texture))
            gl.glBindTexture(TEXTURE,self.texture)
            gl.glEnable(TEXTURE)
            gl.glTexParameteri(TEXTURE,0x2801,0x2601)
            gl.glTexParameteri(TEXTURE,0x2800,0x2601)
            gl.glDisable(0x0BD0)  # no dithering
            gl.glClearColor(*map(c.c_float,(16/255,20/255,25/255,1)))
            self.resize(1,1)
        except Exception:
            self.close()
            raise

    def activate(self):
        if not self.context or not current(self.dc,self.context):
            raise RuntimeError('Failed to activate the viewport OpenGL context')

    def retire(self,wait=False):
        # Keep both the input allocation and the surface alive until the last
        # kernel using them has completed. Never stall Tk for a normal frame.
        while self.pending:
            event,surface,_ = self.pending[0]
            if wait:
                event.synchronize()
            elif not event.done:
                break
            self.pending.pop(0)
            checked(rt.cudaDestroySurfaceObject(surface))

    def resize(self,w,h):
        self.retire(wait=self.shape!=(w,h))
        if self.shape==(w,h): return
        if self.resource is not None:
            checked(rt.cudaGraphicsUnregisterResource(self.resource))
            self.resource = None
        self.shape = None
        gl.glTexImage2D(TEXTURE,0,0x8058,w,h,0,RGBA,BYTE,None)
        flags = rt.cudaGraphicsRegisterFlags.cudaGraphicsRegisterFlagsSurfaceLoadStore
        self.resource = checked(rt.cudaGraphicsGLRegisterImage(self.texture.value,TEXTURE,flags))
        self.shape = (w,h)

    def show(self,rgb,ev,width,height,*,verify=False):
        self.activate()
        h,w,_ = rgb.shape
        self.resize(w,h)
        stream = self.stream
        stream.wait_event(cp.cuda.get_current_stream().record())
        with stream:
            rgb = cp.ascontiguousarray(rgb,dtype=cp.float32)
            checked(rt.cudaGraphicsMapResources(1,self.resource,stream.ptr))
            try:
                array = checked(rt.cudaGraphicsSubResourceGetMappedArray(self.resource,0,0))
                desc = rt.cudaResourceDesc()
                desc.resType = rt.cudaResourceType.cudaResourceTypeArray
                desc.res.array.array = array
                surface = checked(rt.cudaCreateSurfaceObject(desc))
                try:
                    DISPLAY(((w*h+255)//256,),(256,),
                            (rgb,np.uint64(int(surface)),np.int32(w),np.int32(w*h),np.float32(2**float(ev))))
                finally:
                    self.pending.append((stream.record(),surface,rgb))
            finally:
                checked(rt.cudaGraphicsUnmapResources(1,self.resource,stream.ptr))
        scale = min(width/w,height/h,1)
        vw,vh = max(1,round(w*scale)),max(1,round(h*scale))
        left,bottom = (width-vw)//2,(height-vh)//2
        gl.glViewport(left,bottom,vw,vh)
        gl.glClear(0x4000)
        gl.glBegin(7)
        for x,y in ((0,0),(1,0),(1,1),(0,1)):
            gl.glTexCoord2i(x,1-y)
            gl.glVertex2i(x*2-1,y*2-1)
        gl.glEnd()
        pixels = None
        if verify:
            pixels = np.empty((vh,vw,4),np.uint8)
            gl.glReadPixels(left,bottom,vw,vh,RGBA,BYTE,P(pixels.ctypes.data))
            pixels = pixels[::-1,:,:3].copy()
        error = gl.glGetError()
        if error or not swap(self.dc):
            raise RuntimeError(f'OpenGL presentation error {error}')
        return pixels

    def close(self):
        if self.context:
            current(self.dc,self.context)
            self.retire(wait=True)
            if self.resource is not None:
                rt.cudaGraphicsUnregisterResource(self.resource)
                self.resource = None
            current(None,None)
            destroy(self.context)
            self.context = None
        if self.dc:
            release(self.hwnd,self.dc)
            self.dc = None
