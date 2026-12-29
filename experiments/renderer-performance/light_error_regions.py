"""Compare linear HDR PFM errors, including the effect of bright outliers."""
import argparse
import json
from pathlib import Path
import numpy as np


def read_pfm(path):
    with path.open('rb') as f:
        if f.readline().strip() != b'PF':
            raise ValueError('expected RGB PFM')
        width, height = map(int, f.readline().split())
        if float(f.readline()) >= 0:
            raise ValueError('expected little-endian PFM')
        data = np.fromfile(f, dtype='<f4')
    if data.size != width*height*3 or not np.isfinite(data).all():
        raise ValueError('invalid image')
    return data.reshape(height, width, 3)[::-1].astype(np.float64)


parser = argparse.ArgumentParser()
parser.add_argument('reference', type=Path)
parser.add_argument('images', type=Path, nargs='+')
args = parser.parse_args()
reference = read_pfm(args.reference)
for path in args.images:
    image = read_pfm(path)
    if image.shape != reference.shape:
        raise ValueError('image dimensions differ')
    error = image-reference
    magnitude = np.max(np.abs(error), axis=2)
    y, x = np.unravel_index(np.argmax(magnitude), magnitude.shape)
    square = error*error
    print(json.dumps(dict(image=path.name, mse=float(square.mean()),
                          mse_without_max_pixel=float((square.sum()-square[y, x].sum())/(square.size-3)),
                          pixels_over_10=int((magnitude>10).sum()),
                          x=int(x), y=int(y), image_rgb=image[y, x].tolist(),
                          reference_rgb=reference[y, x].tolist())))
