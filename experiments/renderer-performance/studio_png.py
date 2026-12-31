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
from studio_parallel_png import write_png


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


DISPLAY = r"""
extern "C" __global__ void display(const float* rgb, unsigned char* bgr, int pixels, float exposure) {
    int i=blockIdx.x*blockDim.x+threadIdx.x;
    if(i>=pixels) return;
    for(int c=0;c<3;++c) {
        float x=fmaxf(0.f,rgb[3*i+c])*exposure;
        x=x/(1.f+x);
        float y=x<=0.0031308f ? 12.92f*x : 1.055f*powf(x,1.f/2.4f)-0.055f;
        bgr[3*i+2-c]=__float2uint_rn(255.f*__saturatef(y));
    }
}
"""


class Denoiser:
    def __init__(self, dll, stream, src, dst, albedo=None):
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
        images=[(b'color',src),(b'output',dst)]
        if albedo is not None:
            images.append((b'albedo',albedo))
        for name, data in images:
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
    def __init__(self, api, scene, spp, width, height, dll, lut, *, direct=False, parallel=False, albedo=False, ev=0):
        self.shape = (height,width,3)
        self.mapping = self.film = self.release = None
        self.tag = None
        if not direct:
            self.tag = 'Local\\studio-'+uuid.uuid4().hex
            self.mapping = mmap.mmap(-1,16+width*height*16,tagname=self.tag)
            struct.pack_into('4I',self.mapping,0,0x52544731,width,height,4)
            self.rgba = cp.empty((height,width,4),cp.float32)
        self.src = cp.empty(self.shape,cp.float32)
        self.dst = cp.empty_like(self.src)
        self.bgr = cp.empty(self.shape,cp.uint8)
        self.exposure = np.float32(2.**ev)
        self.filmic = lut is not None
        if self.filmic:
            if ev: raise ValueError('Junkshop Filmic preset fixes EV at -1')
            self.cube = cp.asarray(np.loadtxt(lut/'filmic_desat_33.cube',skiprows=3,dtype=np.float32).reshape(33**3,3))
            self.curve = cp.asarray(np.loadtxt(lut/'filmic_to_0-85_1-011.spi1d',skiprows=5,max_rows=4096,dtype=np.float32).reshape(4096))
            self.kernel = cp.RawKernel(FILMIC,'filmic')
        else:
            self.kernel = cp.RawKernel(DISPLAY,'display')
        cp.cuda.get_current_stream().synchronize()
        self.stream = cp.cuda.Stream(non_blocking=True)
        self.guide = cp.empty_like(self.src) if albedo else None
        self.restore_l2 = None
        if self.filmic and os.getenv('RT_CUDA_FILMIC_L2') == '1':
            from filmic_l2 import hint_cube
            self.restore_l2 = hint_cube(self.stream, self.cube)
        self.oidn = Denoiser(dll,self.stream,self.src,self.dst,self.guide)
        self.slots = [(None if direct else pinned(self.rgba.shape,np.float32),pinned(self.shape,np.uint8)) for _ in range(2)]
        self.pending = [None,None]
        self.next = 0
        self.last_denoise = None
        self.render = ThreadPoolExecutor(1)
        self.completion = ThreadPoolExecutor(1)
        self.writer = ThreadPoolExecutor(1)
        self.compress = ThreadPoolExecutor(min(16,os.cpu_count() or 1)) if parallel else None
        self.studio = Studio(api,scene,Path(os.devnull),spp,rgba_map=self.tag,cuda_film=direct,albedo=albedo)
        if direct:
            try:
                from studio_cuda_film import Film
                self.film = Film(self.studio,api,width,height)
                self.rgba = self.film.array
            except Exception:
                self.__exit__(None,None,None)
                raise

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
        # Graphics has completed its fence on view_done. Wait only for the
        # previous CUDA RGBA->RGB copy before graphics can reuse the film.
        if self.release is not None:
            self.release.synchronize()
        in_flight = self.last_denoise is not None and not self.last_denoise.done
        stats = self.studio.render(**controls)
        stats['prior_oidn_pending_at_request'] = in_flight
        if upload is not None:
            upload[:] = np.ndarray(self.rgba.shape,np.float32,buffer=self.mapping,offset=16)
        events = [cp.cuda.Event() for _ in range(5)]
        with self.stream:
            events[0].record()
            if upload is not None:
                self.rgba.set(upload,stream=self.stream)
            # oidnDenoise decodes PFM into top-down rows before inference.
            self.src[:] = self.rgba[:,:,:3]
            if self.guide is not None:
                self.guide[:] = self.rgba[:,:,3:4]
            events[1].record()
            if self.film is not None:
                self.release = events[1]
            self.oidn.ExecuteFilterAsync(self.oidn.filter)
            self.oidn.check()
            events[2].record()
            self.last_denoise = events[2]
            n = self.shape[0]*self.shape[1]
            inputs = ((self.dst,self.cube,self.curve,self.bgr,np.int32(n)) if self.filmic else
                      (self.dst,self.bgr,np.int32(n),self.exposure))
            self.kernel(((n+255)//256,),(256,),inputs)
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
        if self.compress:
            write_png(path,data,self.compress)
        elif not cv2.imwrite(str(path),data,[cv2.IMWRITE_PNG_COMPRESSION,1]):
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
        if self.restore_l2:
            self.restore_l2()
            self.restore_l2 = None
        if self.compress:
            self.compress.shutdown()
        if self.film:
            self.rgba = None
            self.film.close()
        self.studio.close()
        self.oidn.close()
        if self.mapping is not None:
            self.mapping.close()
        for f in self.pending:
            if f: f.result()
