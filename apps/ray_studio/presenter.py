"""Windows CUDA/OpenGL viewport. GL context and PBO belong to the Tk thread."""
import ctypes as c
import struct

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
address = bind(gl,'wglGetProcAddress',P,c.c_char_p)


def extension(name,result,*args):
    ptr = address(name.encode())
    if ptr in (None,1,2,3,P(-1).value):
        raise RuntimeError('Missing OpenGL function '+name)
    return c.WINFUNCTYPE(result,*args)(ptr)


PBO = 0x88EC
RGBA = 0x1908
BYTE = 0x1401
TEXTURE = 0x0DE1
DISPLAY = cp.RawKernel(r"""
extern "C" __global__ void encode(const float* rgb, unsigned char* dst, int count, float exposure) {
    int i = blockIdx.x*blockDim.x+threadIdx.x;
    if(i>=count) return;
    for(int k=0;k<3;k++) {
        float x = fmaxf(rgb[i*3+k],0.f)*exposure;
        x = x/(1.f+x);
        float y = x<=.0031308f ? 12.92f*x : 1.055f*powf(x,1.f/2.4f)-.055f;
        dst[4*i+k] = (unsigned char)__float2int_rn(255.f*y);
    }
    dst[4*i+3]=255;
}
""",'encode')


class Presenter:
    def __init__(self, hwnd):
        self.hwnd = hwnd
        self.dc = dc_for(hwnd)
        self.context = self.resource = None
        self.shape = None
        self.buffer = U()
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
            self.bind = extension('glBindBuffer',None,U,U)
            self.allocate = extension('glBufferData',None,U,c.c_ssize_t,P,U)
            extension('glGenBuffers',None,I,P)(1,c.byref(self.buffer))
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

    def resize(self,w,h):
        if self.shape==(w,h): return
        if self.resource is not None:
            checked(rt.cudaGraphicsUnregisterResource(self.resource))
            self.resource = None
        self.bind(PBO,self.buffer)
        self.allocate(PBO,w*h*4,None,0x88E0)
        self.bind(PBO,0)
        gl.glTexImage2D(TEXTURE,0,0x8058,w,h,0,RGBA,BYTE,None)
        flags = rt.cudaGraphicsRegisterFlags.cudaGraphicsRegisterFlagsWriteDiscard
        self.resource = checked(rt.cudaGraphicsGLRegisterBuffer(self.buffer.value,flags))
        self.shape = (w,h)

    def show(self,rgb,ev,width,height,*,verify=False):
        self.activate()
        h,w,_ = rgb.shape
        self.resize(w,h)
        rgb = cp.ascontiguousarray(rgb,dtype=cp.float32)
        stream = cp.cuda.get_current_stream()
        checked(rt.cudaGraphicsMapResources(1,self.resource,stream.ptr))
        try:
            status,ptr,size = rt.cudaGraphicsResourceGetMappedPointer(self.resource)
            checked((status,))
            if size<w*h*4: raise RuntimeError('Truncated viewport buffer')
            DISPLAY(((w*h+255)//256,),(256,),(rgb,np.uint64(int(ptr)),np.int32(w*h),np.float32(2**float(ev))))
        finally:
            checked(rt.cudaGraphicsUnmapResources(1,self.resource,stream.ptr))
        self.bind(PBO,self.buffer)
        gl.glTexSubImage2D(TEXTURE,0,0,0,w,h,RGBA,BYTE,None)
        self.bind(PBO,0)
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
            if self.resource is not None:
                rt.cudaGraphicsUnregisterResource(self.resource)
                self.resource = None
            current(None,None)
            destroy(self.context)
            self.context = None
        if self.dc:
            release(self.hwnd,self.dc)
            self.dc = None
