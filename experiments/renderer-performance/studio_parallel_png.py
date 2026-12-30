"""Lossless RGB8 PNG. Parallel Sub filtering and byte-aligned DEFLATE blocks."""
import struct
import zlib
import numpy as np


def stripe(bgr, last):
    h,w,_=bgr.shape
    rows=np.empty((h,1+3*w),np.uint8)
    rows[:,0]=1
    pixels=rows[:,1:].reshape(h,w,3)
    rgb=bgr[:,:,::-1]
    pixels[:,0]=rgb[:,0]
    np.subtract(rgb[:,1:],rgb[:,:-1],out=pixels[:,1:])
    encoder=zlib.compressobj(1,zlib.DEFLATED,-15)
    data=encoder.compress(rows)+encoder.flush(zlib.Z_FINISH if last else zlib.Z_SYNC_FLUSH)
    return data, zlib.adler32(rows), rows.nbytes


def write_png(path,bgr,pool):
    h,w,_=bgr.shape
    count=min(16,h)
    jobs=[pool.submit(stripe,part,i==count-1) for i,part in enumerate(np.array_split(bgr,count))]
    # Each encoder starts with an empty dictionary. Only the last block sets
    # BFINAL. Combine Adler sums in scan order, including filter bytes.
    a,b=1,0
    with path.open('wb') as f:
        def chunk(tag,data):
            f.write(struct.pack('>I',len(data)))
            f.write(tag)
            f.write(data)
            f.write(struct.pack('>I',zlib.crc32(data,zlib.crc32(tag))))
        f.write(b'\x89PNG\r\n\x1a\n')
        chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,2,0,0,0))
        chunk(b'IDAT',b'\x78\x01')
        for job in jobs:
            data,adler,n=job.result()
            b=(b+(adler>>16)+n*(a-1))%65521
            a=(a+(adler&65535)-1)%65521
            chunk(b'IDAT',data)
        chunk(b'IDAT',struct.pack('>I',(b<<16)|a))
        chunk(b'IEND',b'')
