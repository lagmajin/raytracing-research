"""Local line-delimited JSON bridge for independent resident Studio renders."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from studio_auto import studio_command


def fields(line):
    return {k:float(v) for k,v in (part.split("=",1) for part in line.split()[1:])}


class Studio:
    """One local scene, one synchronous caller, one output PFM overwritten per request."""
    def __init__(self,api,scene,output,spp=12,queue="wave",*,variants=(),log=None,seed=42,denoise="default",radiance="off",rgba_map=None,cuda_film=False,albedo=False):
        self.output=Path(output)
        self.output.parent.mkdir(parents=True,exist_ok=True)
        cmd=studio_command(api,Path(scene),self.output,queue,spp)+["--studio-service"]
        filters = {"default":0, "split":32, "neural":64, "combined":96, "raw":0}
        if denoise not in filters or (denoise!="default" and queue!="wave"):
            raise ValueError(denoise)
        bits = filters[denoise]
        if bits & 32:
            cmd.append("--path-split")
        if bits & 64:
            cmd.append("--path-neural")
        if seed!=42:
            if api!="dxr" or type(seed)!=int or not 0<=seed<2**32:
                raise ValueError("Only DXR supports overriding the studio seed")
            cmd[4]=str(seed)
        env={k:v for k,v in os.environ.items() if not k.startswith("RT_STUDIO_") or
             k in ("RT_STUDIO_JUNKSHOP","RT_STUDIO_CACHE","RT_STUDIO_STREAM","RT_STUDIO_SNAPSHOT","RT_STUDIO_LOCAL","RT_STUDIO_GLASS","RT_STUDIO_NTC","RT_STUDIO_NAS","RT_STUDIO_NORMAL",
                   "RT_STUDIO_AREA","RT_STUDIO_EARS","RT_STUDIO_SURFACE","RT_STUDIO_WINDOW","RT_STUDIO_PAIR","RT_STUDIO_SHIFT","RT_STUDIO_STOCHASTIC",
                   "RT_STUDIO_SM","RT_STUDIO_CLAS","RT_STUDIO_PARTITION","RT_STUDIO_DISPATCH","RT_STUDIO_GRAPH","RT_STUDIO_LANES","RT_STUDIO_UPLOAD","RT_STUDIO_SYNC","RT_STUDIO_WAVE","RT_STUDIO_VALIDATE",
                   "RT_STUDIO_TIMING","RT_STUDIO_STAGES")}
        if albedo:
            if (env.get('RT_STUDIO_NTC')!='quality' or not env.get('RT_STUDIO_GLASS') or
                    env.get('RT_STUDIO_JUNKSHOP') or denoise!='default' or radiance!='off' or queue!='wave'):
                raise ValueError('Albedo guide requires quality glass, indirect and no dial override')
            env['RT_STUDIO_ALBEDO']='1'
        if cuda_film:
            if rgba_map is not None:
                raise ValueError('Select one Studio output transport')
            env['RT_STUDIO_CUDA_FILM']='1'
        if rgba_map is not None:
            env["RT_STUDIO_RGBA_MAP"]=rgba_map
        env.update(RT_STUDIO_NATIVE="1",RT_STUDIO_INDIRECT="1",RT_STUDIO_LUT="1")
        if radiance!="off":
            if radiance not in ("control","pixel","mean","world","moment","relu") or queue!="wave" or denoise!="default" or "RT_STUDIO_PAIR" in env:
                raise ValueError(radiance)
            env.pop("RT_STUDIO_INDIRECT")
            if radiance in ("moment","relu"):
                env["RT_STUDIO_GUIDE"]=radiance
            elif radiance!="control":
                env["RT_STUDIO_NRC" if radiance=="pixel" else "RT_STUDIO_WORLD"]=radiance
        if denoise!="default":
            env.pop("RT_STUDIO_INDIRECT",None)
            if denoise=="raw":
                env["RT_STUDIO_LOCAL"]="raw"
            elif env.get("RT_STUDIO_LOCAL")=="raw":
                raise ValueError("raw output bypasses the selected filter")
        if queue!="wave":
            env.pop("RT_STUDIO_INDIRECT")
        if "RT_STUDIO_PAIR" in env:
            env.pop("RT_STUDIO_INDIRECT",None)  # spatial reservoirs own the history planes
            if env["RT_STUDIO_PAIR"]=="off":
                del env["RT_STUDIO_PAIR"]
        if ("RT_STUDIO_GLASS" in env or "RT_STUDIO_NTC" in env) and env.get("RT_STUDIO_LOCAL")=="64":
            del env["RT_STUDIO_LOCAL"]  # 64 is already the glass shader's default
        for flag in variants:
            if queue!="wave" or flag not in ("FIBER","LINKS","BOUNCE"):
                raise ValueError(flag)
            env["RT_STUDIO_"+flag]="1"
        start=time.perf_counter()
        self.proc=subprocess.Popen(cmd,env=env,stderr=log,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                   text=True,errors="replace")
        try:
            self.ready=self._read()
            if denoise!="default" and self.ready.get("filter_bits")!=bits:
                raise RuntimeError(("filter unavailable",denoise,self.ready))
            self.ready["startup_ms"]=(time.perf_counter()-start)*1000
        except BaseException:
            self.close()
            raise

    def _read(self):
        result={}
        for line in self.proc.stdout:
            if line.startswith(("studio_ready ","view_done ")):
                result=fields(line)
            if line.startswith("view_error "):
                raise ValueError(line.strip())
            if line.strip()=="view_ready":
                return result
        raise RuntimeError(f"renderer stopped, exit {self.proc.wait()}")

    def render(self,*,offset=(0,0,0),yaw=0,pitch=0,light=-1,gain=1,
               material=-1,rgb=(1,1,1)):
        args=(light,gain,material,*rgb,yaw,pitch,*offset)
        if type(light) is not int or type(material) is not int:
            raise ValueError("expected integer light and material indices")
        if len(rgb)!=3 or len(offset)!=3 or any(type(x) not in (float,int) for x in args):
            raise ValueError("expected numeric controls and two triples")
        start=time.perf_counter()
        print("studio",*args,file=self.proc.stdin,flush=True)
        report=self._read()
        report["total_ms"]=(time.perf_counter()-start)*1000
        return report

    def trace(self):
        """Render the initial pose without copying or saving an image. Clears overrides."""
        start=time.perf_counter()
        print("trace 0 0 0",file=self.proc.stdin,flush=True)
        report=self._read()
        report["total_ms"]=(time.perf_counter()-start)*1000
        return report

    def close(self):
        if self.proc.stdin:
            self.proc.stdin.close()
        self.proc.wait()
        self.proc.stdout.close()

    def __enter__(self):
        return self

    def __exit__(self,*exc):
        self.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("api",choices=("dxr","vulkan"))
    parser.add_argument("scene",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--spp",type=int,default=12)
    with Studio(**vars(parser.parse_args())) as studio:
        print(json.dumps(studio.ready),flush=True)
        for line in sys.stdin:
            try:
                report=studio.render(**json.loads(line))
            except (TypeError,ValueError) as exc:
                report={"error":str(exc)}
            print(json.dumps(report),flush=True)
