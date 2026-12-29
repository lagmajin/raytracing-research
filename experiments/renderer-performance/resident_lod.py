"""Synchronous command channel to a single GPU scene. No PFM on timing-only probes."""
from pathlib import Path
import math
import subprocess

from room_ray_lod import command


MODES = ("default", "shader", "texture", "both", "quality", "combo")


class Session:
    def __init__(self, api, scene, directory):
        self.directory = Path(directory)
        self.frame = self.directory/"batch.pfm"
        cmd,_ = command(api,None,"default",True,scene=scene,target=self.frame)
        self.process = subprocess.Popen(cmd+["--lod-session"], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, text=True)

    def __enter__(self):
        return self

    def __exit__(self, typ, value, tb):
        p = self.process
        p.stdin.close()
        p.stdout.read()
        p.stdout.close()
        if p.wait() and typ is None:
            raise subprocess.CalledProcessError(p.returncode,p.args)

    def path(self, mode):
        return self.directory/(mode+".pfm")

    def measure(self, mode, save=False):
        code = (MODES+("ref",)).index(mode)
        print(code,int(save),file=self.process.stdin,flush=True)
        for line in self.process.stdout:
            if line.startswith("lod_ms="):
                ms = float(line.split("=")[1])
                if not math.isfinite(ms) or ms<=0:
                    raise ValueError(line)
                if save:
                    self.frame.replace(self.path(mode))
                return ms
        raise RuntimeError("renderer exited before completing "+mode)
