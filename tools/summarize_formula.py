from pathlib import Path
import json,numpy as np,subprocess,re
root=Path("out/formula")
rows=json.loads((root/"results.json").read_text())
cache=Path("build/CMakeCache.txt").read_text().splitlines()
dxc=next(x.split("=",1)[1] for x in cache if x.startswith("DXC_EXECUTABLE:FILEPATH="))
counts={}
for i in (0,1,2,4,8,15):
    f="build/pathtrace.dxil"+("."+str(i) if i else "")
    asm=subprocess.check_output([dxc,"-dumpbin",f],text=True)
    counts[i]={op:len(re.findall(expr,asm)) for op,expr in
               [("div",r" = fdiv "),("mul",r" = fmul "),("sqrt",r"; Sqrt\("),("rsqrt",r"; Rsqrt\("),("dot3",r"; Dot3\(")]}
    print(i,Path(f).stat().st_size,counts[i])
(root/"counts.json").write_text(json.dumps(counts,indent=1)+"\n")
for name in sorted({x["scene"] for x in rows}):
    r=[x for x in rows if x["scene"]==name]
    print(name,"rel %",round(100*np.mean([x["error"] for x in r if x["variant"]==0]),4))
    for v in sorted({x["variant"] for x in r}-{0}):
        g=[x for x in r if x["variant"]==v]
        a,b=(np.asarray([x[k] for x in g]) for k in ("gpu","baseline"))
        print(v,*np.round([np.median(a),np.median(b),np.percentile(a,95),np.percentile(b,95),np.median(a/b)],5),
              "%.2g"%max(x["delta"] for x in g),sum(x["changed"] for x in g))
