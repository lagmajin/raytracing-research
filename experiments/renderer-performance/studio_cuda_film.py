"""Import a Studio-owned Win32 GPU allocation into the current CUDA device."""
import ctypes as ct
import cupy as cp
from cuda.bindings import runtime as rt


def checked(result):
    status,*values=result
    if status!=rt.cudaError_t.cudaSuccess:
        raise RuntimeError(f'CUDA film import: {status!r}')
    return values[0] if values else None


class Film:
    def __init__(self,studio,api,w,h):
        info=studio.ready
        if (info.get('cuda_width'),info.get('cuda_height'))!=(w,h):
            raise ValueError('Missing or incompatible Studio CUDA export')
        win=ct.WinDLL('kernel32',use_last_error=True)
        handle=ct.c_void_p
        win.DuplicateHandle.argtypes=[handle,handle,handle,ct.POINTER(handle),ct.c_uint,ct.c_int,ct.c_uint]
        win.CloseHandle.argtypes=[handle]
        local=handle()
        if not win.DuplicateHandle(int(studio.proc._handle),int(info['cuda_handle']),-1,ct.byref(local),0,False,2):
            raise ct.WinError(ct.get_last_error())
        try:
            desc=rt.cudaExternalMemoryHandleDesc()
            kind=rt.cudaExternalMemoryHandleType
            desc.type=(kind.cudaExternalMemoryHandleTypeD3D12Resource if api=='dxr'
                       else kind.cudaExternalMemoryHandleTypeOpaqueWin32)
            desc.handle.win32.handle=local.value
            desc.size=int(info['cuda_bytes'])
            desc.flags=rt.cudaExternalMemoryDedicated if api=='dxr' else 0
            self.memory=checked(rt.cudaImportExternalMemory(desc))
        finally:
            win.CloseHandle(local)
        try:
            buffer=rt.cudaExternalMemoryBufferDesc()
            self.sync=[]
            self.dxr=api=='dxr'
            if 'cuda_sync0' in info:
                for i in range(1 if self.dxr else 2):
                    value=info['cuda_sync'+str(i)]
                    if not win.DuplicateHandle(int(studio.proc._handle),value,-1,ct.byref(local),0,False,2):
                        raise ct.WinError(ct.get_last_error())
                    try:
                        sem=rt.cudaExternalSemaphoreHandleDesc()
                        kinds=rt.cudaExternalSemaphoreHandleType
                        sem.type=(kinds.cudaExternalSemaphoreHandleTypeD3D12Fence if self.dxr
                                  else kinds.cudaExternalSemaphoreHandleTypeOpaqueWin32)
                        sem.handle.win32.handle=local.value
                        self.sync.append(checked(rt.cudaImportExternalSemaphore(sem)))
                    finally:
                        win.CloseHandle(local)
            buffer.size=w*h*16*(2 if self.sync else 1)
            if buffer.size>info['cuda_bytes']:
                raise ValueError('Truncated film allocation')
            self.ptr=checked(rt.cudaExternalMemoryGetMappedBuffer(self.memory,buffer))
        except Exception:
            for sem in self.sync: rt.cudaDestroyExternalSemaphore(sem)
            checked(rt.cudaDestroyExternalMemory(self.memory))
            raise
        raw=cp.cuda.UnownedMemory(int(self.ptr),buffer.size,self.memory)
        self.slots=cp.ndarray((2 if self.sync else 1,h,w,4),cp.float32,memptr=cp.cuda.MemoryPointer(raw,0))
        self.array=self.slots[0]

    def acquire(self,serial,stream):
        slot=(serial-1)&1
        params=rt.cudaExternalSemaphoreWaitParams()
        if self.dxr:
            params.params.fence.value=serial
        sem=self.sync[0 if self.dxr else slot]
        checked(rt.cudaWaitExternalSemaphoresAsync([sem],[params],1,stream.ptr))
        return self.slots[slot]

    def close(self):
        self.array=self.slots=None
        for sem in self.sync: checked(rt.cudaDestroyExternalSemaphore(sem))
        checked(rt.cudaFree(self.ptr))
        checked(rt.cudaDestroyExternalMemory(self.memory))
