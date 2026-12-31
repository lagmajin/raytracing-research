"""Optional per-stream CUDA L2 hint for the Filmic cube. Keep the context limit intact."""
from pathlib import Path
import sys


def hint_cube(stream, cube):
    from cuda.bindings import driver as d

    def checked(result):
        status, *values = result
        if status != d.CUresult.CUDA_SUCCESS:
            raise RuntimeError(f'CUDA L2 hint failed: {status}')
        return values[0] if values else None

    device = checked(d.cuCtxGetDevice())
    capacity = checked(d.cuCtxGetLimit(d.CUlimit.CU_LIMIT_PERSISTING_L2_CACHE_SIZE))
    max_window = checked(d.cuDeviceGetAttribute(
        d.CUdevice_attribute.CU_DEVICE_ATTRIBUTE_MAX_ACCESS_POLICY_WINDOW_SIZE, device))
    if cube.nbytes > min(capacity, max_window) or not cube.flags.c_contiguous:
        raise RuntimeError('Filmic cube does not fit in the configured CUDA L2 window')
    handle = d.CUstream(stream.ptr)
    attr = d.CUstreamAttrID.CU_LAUNCH_ATTRIBUTE_ACCESS_POLICY_WINDOW
    old = checked(d.cuStreamGetAttribute(handle, attr))
    value = d.CUstreamAttrValue()
    w = value.accessPolicyWindow
    w.base_ptr = d.CUdeviceptr(cube.data.ptr)
    w.num_bytes = cube.nbytes
    w.hitRatio = 1.0
    w.hitProp = d.CUaccessProperty.CU_ACCESS_PROPERTY_PERSISTING
    w.missProp = d.CUaccessProperty.CU_ACCESS_PROPERTY_STREAMING
    checked(d.cuStreamSetAttribute(handle, attr, value))

    def restore():
        checked(d.cuStreamSetAttribute(handle, attr, old))
    return restore


def bench(lut, films):
    import cupy as cp
    import numpy as np
    from studio_png import FILMIC
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
    from render import read_pfm
    from cuda.bindings import driver as d
    kernel = cp.RawKernel(FILMIC, 'filmic')
    stream = cp.cuda.Stream(non_blocking=True)
    with stream:
        cube = cp.asarray(np.loadtxt(lut/'filmic_desat_33.cube', skiprows=3, dtype=np.float32).reshape(33**3, 3))
        curve = cp.asarray(np.loadtxt(lut/'filmic_to_0-85_1-011.spi1d', skiprows=5, max_rows=4096, dtype=np.float32).reshape(4096))
        for film in films:
            src = cp.ascontiguousarray(cp.asarray(read_pfm(Path(film)), dtype=cp.float32))
            n = src.size // 3
            dst = cp.empty(src.shape, cp.uint8)
            times = [[], []]
            for enabled in [0, 1, 1, 0] * 6:
                stream.synchronize()
                # This process owns the context. Avoid resetting shared context state in Studio.
                if d.cuCtxResetPersistingL2Cache()[0]:
                    raise RuntimeError('L2 reset failed')
                restore = hint_cube(stream, cube) if enabled else None
                try:
                    start, end = cp.cuda.Event(), cp.cuda.Event()
                    for i in range(44):
                        if i == 4:
                            start.record()
                        kernel(((n+255)//256,), (256,), (src, cube, curve, dst, np.int32(n)))
                    end.record()
                    end.synchronize()
                    if not times[0]:
                        ref = dst.copy()
                    if not bool(cp.array_equal(dst, ref)):
                        raise ValueError('Filmic bytes changed')
                    times[enabled].append(cp.cuda.get_elapsed_time(start, end)/40)
                finally:
                    if restore:
                        restore()
            print(film, cube.nbytes, np.median(times, axis=1), 'ms, identical')


if __name__ == '__main__':
    bench(Path(sys.argv[1]), sys.argv[2:])
