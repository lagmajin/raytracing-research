"""Time serial vs overlapped native display without changing the image checks."""
import argparse
import os
from pathlib import Path
import tkinter as tk

import numpy as np
from time import perf_counter

from check_compute import Studio, engine, measure, messagebox


class TimedResident(engine.resident.Resident):
    def draw(self, *args, **kwargs):
        self.wait = 0
        start = perf_counter()
        result = super().draw(*args, **kwargs)
        print(f'worker_ms {(perf_counter()-start)*1000:.3f} request_ms {self.wait*1000:.3f}',
              flush=True)
        return result

    def request(self, *args, **kwargs):
        start = perf_counter()
        super().request(*args, **kwargs)
        if args:
            self.wait += perf_counter()-start


def interleave(app, api, scene, folder):
    # Independent timing pass. Alternate order for each pose on one live
    # process and check its linear film outside the timer.
    app.load(scene.resolve())
    for key, value in dict(backend=api, direct=True, native=True, compute=True, spp=4,
                           progressive=True, width=1920, height=1080, depth=4).items():
        app.values[key].set(value)
    times = {0: [], 1: []}
    pid = None
    for i, angle in enumerate((0, 1, -1, 2, -2, 0)):
        ref = np.load(folder/f'{api}-{scene.stem}-{i}.npy')
        for serial in (0, 1, 1, 0) if i%2 else (1, 0, 0, 1):
            os.environ['RAY_STUDIO_SERIAL_DISPLAY'] = str(serial)
            app.orbit = [angle, 0, 1, 0, 0]
            start = perf_counter()
            app.render()
            while app.job:
                app.root.update()
                if perf_counter()-start>150:
                    raise TimeoutError(scene)
            elapsed = (perf_counter()-start)*1000
            if pid is None:
                pid = app.session.proc.pid
            assert pid == app.session.proc.pid and app.session.compute
            assert app.presentation == 'compute-'+api and not app.cancel.is_set()
            np.testing.assert_array_equal(ref, app.passes['Beauty'].get())
            if i:
                times[serial].append((elapsed, app.session.wait*1000))
    for serial in (1, 0):
        print(api, scene.stem, 'serial' if serial else 'overlap',
              'median wall and request ms', np.median(times[serial], axis=0), flush=True)
    app.session.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('scenes', type=Path, nargs='+')
    parser.add_argument('--serial-first', action='store_true')
    parser.add_argument('--interleave', action='store_true')
    args = parser.parse_args()
    root = tk.Tk()
    app = Studio(root)
    app.session.close()
    app.session = TimedResident()
    root.attributes('-alpha', .01)
    root.attributes('-disabled', True)
    root.geometry('2300x1200+0+0')
    root.update()
    messagebox.showerror = lambda title, message: print(title, message, flush=True)
    try:
        for api in ('dxr', 'vulkan'):
            for path in args.scenes:
                if args.interleave:
                    interleave(app, api, path, args.folder)
                    continue
                for serial in (args.serial_first, not args.serial_first):
                    os.environ['RAY_STUDIO_SERIAL_DISPLAY'] = str(int(serial))
                    print('serial' if serial else 'overlap', flush=True)
                    measure(app, api, path, True, args.folder)
    finally:
        app.close()
