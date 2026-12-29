"""Synchronous command channel to a single GPU scene. No PFM on timing-only probes."""
from pathlib import Path
import math
import subprocess

from room_ray_lod import command


MODES = ("default", "shader", "texture", "both", "quality", "combo")


class Session:
    def __init__(self, api, scene, directory):
        self.api = api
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

    def probe(self, mode):
        return self.request(mode,2)[0]

    def prefix(self, save=False):
        return self.request("default",9 if save else 6)[0]

    def extend(self):
        return self.request("ref",7)

    def classify(self, mode, compact=False):
        return self.request(mode,12 if compact else 10)

    def sparse(self, compact=False):
        return self.request("ref",13 if compact else 11)

    def metric(self, mode, save=False):
        if save:
            return self.request(mode,8)
        return self.request(mode,3 if mode=="ref" else 4 if mode=="default" else 5)

    def measure(self, mode, save=False):
        return self.request(mode,int(save))[0]

    def request(self, mode, action):
        error = None
        code = (MODES+("ref",)).index(mode)
        print(code,action,file=self.process.stdin,flush=True)
        for line in self.process.stdout:
            if line.startswith("lod_bound ") and action in (11,13):
                lhs,rhs,tiles = map(float,line.split()[1:])
                if not all(math.isfinite(x) and x>=0 for x in (lhs,rhs,tiles)) or tiles>32400:
                    raise ValueError(line)
                error = dict(lhs=lhs,rhs=rhs,tiles=int(tiles))
            if line.startswith("lod_error "):
                mse,mae,tail = map(float,line.split()[1:])
                if not all(math.isfinite(x) and x>=0 for x in (mse,mae,tail)):
                    raise ValueError(line)
                error = dict(mse=mse,mae8=mae,tail8=tail)
            if line.startswith("lod_ms="):
                ms = float(line.split("=")[1])
                if not math.isfinite(ms) or ms<=0:
                    raise ValueError(line)
                if action in (4,5,7,8,10,11,12,13) and error is None:
                    raise RuntimeError("missing GPU reduction")
                if action in (1,8,9,10,12):
                    self.frame.replace(self.path(mode))
                return ms,error
        raise RuntimeError("renderer exited before completing "+mode)
