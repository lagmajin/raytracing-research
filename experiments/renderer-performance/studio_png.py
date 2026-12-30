"""Windows Studio output pipeline. CUDA OIDN 2.x and Blender 4.3 Filmic LUTs."""
import ctypes as ct
from concurrent.futures import ThreadPoolExecutor
import mmap
import os
from pathlib import Path
import struct
import time
import uuid

import cupy as cp
import cv2
import numpy as np

from studio_service import Studio


# Blender Filmic, Medium High Contrast, exposure -1. The inverse default
# display curve in the look cancels the final forward display curve.
FILMIC = r"""
extern "C" __global__ void filmic(const float* rgb, const float* cube,
                                  const float* curve, unsigned char* bgr, int pixels) {
    int i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= pixels) return;
    int base = 0, step[3] = {1,33,1089};
    float f[3];
    #pragma unroll
    for (int c=0;c<3;c++) {
        // Junkshop main.blend uses identity curves with custom black/white points.
        float linear = rgb[3*i+c];
        linear = c==0 ? linear/.8400000334f : c==1 ? linear/1.190000057f : (linear+.01f)/1.01f;
        float v = log2f(fmaxf(linear,1.e-20f)) + 11.473931188f;
        float u = __saturatef(v/25.f)*32.f;
        int k = min(31,int(u));
        base += step[c]*k;
        f[c] = u-k;
    }
    // Tetrahedral interpolation, largest fractional coordinate first.
    #pragma unroll
    for(int j=0;j<3;j++) {
        int a=j==1 ? 1 : 0, b=a+1;
        if(f[a]<f[b]) {
            float t=f[a]; f[a]=f[b]; f[b]=t;
            int s=step[a]; step[a]=step[b]; step[b]=s;
        }
    }
    #pragma unroll
    for(int c=0;c<3;c++) {
        int p=base*3+c;
        float y = (1-f[0])*cube[p] + (f[0]-f[1])*cube[p+3*step[0]]
            + (f[1]-f[2])*cube[p+3*(step[0]+step[1])] + f[2]*cube[p+3*1123];
        float x=__saturatef(y/0.66f)*4095.f;
        int k=min(4094,int(x));
        float out=curve[k]+(x-k)*(curve[k+1]-curve[k]);
        bgr[3*i+2-c]=__float2uint_rn(255.f*__saturatef(out));
    }
}
"""


class Denoiser:
    def __init__(self, dll, stream, src, dst):
        self.search = os.add_dll_directory(str(dll.resolve().parent))
        self.lib = ct.CDLL(str(dll.resolve()))
        ptr, num, string, size = ct.c_void_p, ct.c_int, ct.c_char_p, ct.c_size_t
        def bind(name, result, *args):
            fn = getattr(self.lib, 'oidn'+name)
            fn.restype, fn.argtypes = result, args
            setattr(self, name, fn)
        bind('NewCUDADevice', ptr, ct.POINTER(num), ct.POINTER(ptr), num)
        bind('GetDeviceError', num, ptr, ct.POINTER(string))
        bind('CommitDevice', None, ptr)
        bind('NewFilter', ptr, ptr, string)
        bind('SetSharedFilterImage', None, ptr, string, ptr, num, size, size, size, size, size)
        bind('SetFilterBool', None, ptr, string, ct.c_bool)
        for name in ('CommitFilter','ExecuteFilterAsync','ReleaseFilter','ReleaseDevice'):
            bind(name, None, ptr)
        self.device = self.NewCUDADevice(ct.byref(num(cp.cuda.Device().id)), ct.byref(ptr(stream.ptr)), 1)
        self.check()
        if not self.device:
            raise RuntimeError('CUDA OIDN unavailable')
        self.CommitDevice(self.device)
        self.check()
        self.filter = self.NewFilter(self.device,b'RT')
        self.check()
        for name, data in [(b'color',src),(b'output',dst)]:
            self.SetSharedFilterImage(self.filter,name,data.data.ptr,3,data.shape[1],data.shape[0],0,12,data.strides[0])
        self.SetFilterBool(self.filter,b'hdr',True)
        self.CommitFilter(self.filter)
        self.check()

    def check(self):
        msg = ct.c_char_p()
        if self.GetDeviceError(self.device,ct.byref(msg)):
            raise RuntimeError(msg.value)

    def close(self):
        self.ReleaseFilter(self.filter)
        self.ReleaseDevice(self.device)
        self.search.close()


def pinned(shape, dtype):
    return np.ndarray(shape,dtype,buffer=cp.cuda.alloc_pinned_memory(int(np.prod(shape))*np.dtype(dtype).itemsize))


class StudioPNG:
    """Two in-flight frames. submit returns a future completed after PNG close."""
    def __init__(self, api, scene, spp, width, height, dll, lut):
        self.tag = 'Local\\studio-'+uuid.uuid4().hex
        self.mapping = mmap.mmap(-1,16+width*height*16,tagname=self.tag)
        struct.pack_into('4I',self.mapping,0,0x52544731,width,height,4)
        self.shape = (height,width,3)
        self.rgba = cp.empty((height,width,4),cp.float32)
        self.src = cp.empty(self.shape,cp.float32)
        self.dst = cp.empty_like(self.src)
        self.bgr = cp.empty(self.shape,cp.uint8)
        self.cube = cp.asarray(np.loadtxt(lut/'filmic_desat_33.cube',skiprows=3,dtype=np.float32).reshape(33**3,3))
        self.curve = cp.asarray(np.loadtxt(lut/'filmic_to_0-85_1-011.spi1d',skiprows=5,max_rows=4096,dtype=np.float32).reshape(4096))
        self.kernel = cp.RawKernel(FILMIC,'filmic')
        cp.cuda.get_current_stream().synchronize()
        self.stream = cp.cuda.Stream(non_blocking=True)
        self.oidn = Denoiser(dll,self.stream,self.src,self.dst)
        self.slots = [(pinned(self.rgba.shape,np.float32),pinned(self.shape,np.uint8)) for _ in range(2)]
        self.pending = [None,None]
        self.next = 0
        self.render = ThreadPoolExecutor(1)
        self.completion = ThreadPoolExecutor(1)
        self.writer = ThreadPoolExecutor(1)
        self.studio = Studio(api,scene,Path(os.devnull),spp,rgba_map=self.tag)

    def submit(self, path, **controls):
        # Serialize Studio requests, but let the caller and PNG worker proceed.
        launch = self.render.submit(self._launch,Path(path),controls)
        return self.completion.submit(lambda: launch.result().result())

    def _launch(self, path, controls):
        slot = self.next
        self.next ^= 1
        if self.pending[slot]:
            self.pending[slot].result()
        upload,download = self.slots[slot]
        start = time.perf_counter()
        stats = self.studio.render(**controls)
        upload[:] = np.ndarray(self.rgba.shape,np.float32,buffer=self.mapping,offset=16)
        events = [cp.cuda.Event() for _ in range(5)]
        with self.stream:
            events[0].record()
            self.rgba.set(upload,stream=self.stream)
            # oidnDenoise decodes PFM into top-down rows before inference.
            self.src[:] = self.rgba[:,:,:3]
            events[1].record()
            self.oidn.ExecuteFilterAsync(self.oidn.filter)
            self.oidn.check()
            events[2].record()
            n = self.shape[0]*self.shape[1]
            self.kernel(((n+255)//256,),(256,),(self.dst,self.cube,self.curve,self.bgr,np.int32(n)))
            events[3].record()
            self.bgr.get(out=download,stream=self.stream,blocking=False)
            events[4].record()
        self.pending[slot] = self.writer.submit(self._save,path,download,events,start,stats)
        return self.pending[slot]

    def _save(self,path,data,events,start,stats):
        events[-1].synchronize()
        for key,a,b in zip(('upload','oidn','filmic','download'),events,events[1:]):
            stats[key+'_ms'] = cp.cuda.get_elapsed_time(a,b)
        now = time.perf_counter()
        if not cv2.imwrite(str(path),data,[cv2.IMWRITE_PNG_COMPRESSION,1]):
            raise IOError(path)
        stats['png_ms'] = (time.perf_counter()-now)*1000
        stats['end_ms'] = (time.perf_counter()-start)*1000
        return stats

    def __enter__(self):
        return self

    def __exit__(self,*exc):
        self.render.shutdown()
        self.completion.shutdown()
        self.writer.shutdown()
        self.stream.synchronize()
        self.studio.close()
        self.oidn.close()
        self.mapping.close()
        for f in self.pending:
            if f: f.result()
