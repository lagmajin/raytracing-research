"""Lower validated scalar DAGs to single-assignment HLSL and compile DXR variants."""
from pathlib import Path
import hashlib,json,subprocess,time,sys
import numpy as np
from simplify_dag import SIGNATURES,parse,run
from verify_vndf import verify
root=Path("out/dag")
root.mkdir(exist_ok=True,parents=True)
src=Path("tools/transport_dag.json")
data=run(json.loads(src.read_text()))
if len(sys.argv)>1:
    # Read data only. The caller runs the exporter and the independent tests.
    external=json.loads(Path(sys.argv[1]).read_text())
    if external!=data: raise ValueError("unverified candidate or incompatible producer")
    data=external
(root/"physical_checks.json").write_text(json.dumps(verify(data),indent=2)+"\n")
(root/"candidates.json").write_text(json.dumps(data,indent=2)+"\n")
# Round-trip through the exchange format. Only these input bindings exist.
bindings={"area":["c","d"],"mis":["p","q"],"weight":["G"]}
def emit(name,nodes):
    types=SIGNATURES[name]
    parse(nodes,types)
    args=", ".join(("float3 " if types[x]=="v" else "float ")+x for x in bindings[name])
    lines=[f"float auto_{name}({args}) {{"]
    names=[]
    for i,n in enumerate(nodes):
        if isinstance(n,str):
            if n not in bindings[name]: raise ValueError("unsupported uneliminated variable")
            names.append(n)
        elif isinstance(n,int): names.append(str(n)+".0")
        else:
            op=n[0]
            a,b=names[n[1]],names[n[-1]]
            if op=="dot": rhs=f"dot({a},{b})"
            elif op=="inv": rhs=f"1.0/{a}"
            else: rhs=a+{"mul":"*","add":"+","div":"/"}[op]+b
            lines.append(f"    float t{i}={rhs};")
            names.append(f"t{i}")
    return "\n".join(lines+[f"    return {names[-1]};","}"])

def evaluate(nodes,env):
    out=[]
    for n in nodes:
        if isinstance(n,str): value=env[n]
        elif isinstance(n,int): value=n
        else:
            a,b=out[n[1]],out[n[-1]]
            value={"dot":lambda:np.dot(a,b),"mul":lambda:a*b,"div":lambda:a/b,
                   "add":lambda:a+b,"inv":lambda:1/a}[n[0]]()
        out.append(value)
    return out[-1]

candidate=json.loads((root/"candidates.json").read_text())
for bad in (["q",["div",0,0]],["p",["dot",0,0]],["p",["mul",0,1]],["p",["call",0]],["p;"]):
    try: parse(bad,SIGNATURES["mis"])
    except ValueError: pass
    else: raise AssertionError(bad)
rng=np.random.default_rng(127)
for _ in range(1024):
    c,d=rng.normal(size=(2,3))
    env=dict(c=c,d=d,norm=np.linalg.norm(c),p=10**rng.uniform(-10,10),q=10**rng.uniform(-10,10),
             D=rng.random(),Gv=rng.random(),G=rng.random(),l=rng.random(),v=rng.random())
    for item in candidate.values():
        np.testing.assert_allclose(evaluate(item["source"],env),evaluate(item["nodes"],env),rtol=1e-11,atol=1e-13)
hlsl="\n".join(emit(k,v["nodes"]) for k,v in candidate.items())
hlsl+="""
float safeMIS(float p,float q,float originalWeight) {
    if(p>=1e-12 && p<=1e12 && q>=0 && q<=1e12) return auto_mis(p,q);
    return originalWeight/p;
}
"""
(root/"auto_transport.hlsli").write_text(hlsl)
cache=Path("build/CMakeCache.txt").read_text().splitlines()
dxc=next(x.split("=",1)[1] for x in cache if x.startswith("DXC_EXECUTABLE:FILEPATH="))
log={}
for i in (0,17,16):
    out=root/"base.dxil" if not i else Path(f"build/pathtrace.dxil.{i}")
    args=["-T","cs_6_5","-E","main","-O3","-I",str(root)]
    if i: args+=["-D","RT_FORMULA=7"]
    if i==16: args+=["-D","RT_DAG=1"]
    start=time.perf_counter()
    subprocess.run([dxc,*args,"-Fo",out,"shaders/pathtrace.hlsl"],check=True)
    ms=1000*(time.perf_counter()-start)
    dump=subprocess.check_output([dxc,"-dumpbin",out],text=True)
    body=dump[dump.index("define void @main"):].split("\n}")[0]
    log[i]=dict(flags=args,ms=ms,bytes=out.stat().st_size,main_digest=hashlib.sha256(body.encode()).hexdigest())
    if i==0: assert out.read_bytes()==Path("build/pathtrace.dxil").read_bytes()
(root/"compile.json").write_text(json.dumps(log,indent=2)+"\n")
print(log)
