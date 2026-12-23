"""Independent physical domain checks for the transport DAG before HLSL lowering.

Inspired by lagmajin/rendering-research-sub1 experiment 37. The mixture
coefficient here is the *cosine* probability; HLSL uses the VNDF probability.
"""
from pathlib import Path
from math import sin, cos, radians, sqrt, pi, isfinite
import json
from simplify_dag import run

def scalar(nodes,env):
    values=[]
    for node in nodes:
        if isinstance(node,str):
            value=env[node]
        elif type(node) is int:
            value=node
        else:
            a,b=values[node[1]],values[node[-1]]
            if node[0]=="mul": value=a*b
            elif node[0]=="add": value=a+b
            elif node[0]=="div": value=a/b
            elif node[0]=="inv": value=1/a
            else: raise ValueError("non-scalar operation")
        if not isfinite(value):
            raise ValueError("nonfinite weight")
        values.append(value)
    return values[-1]

def verify(data):
    cases=("source","simplified","mis","mixture","correlated","fresnel","wrong_mis_pdf")
    report={k:dict(count=0,maximum=0.,violations=0) for k in cases}
    def check(key,value,expected):
        if not isfinite(value) or not isfinite(expected):
            raise ValueError(key)
        row=report[key]
        row["count"]+=1
        error=abs(value-expected)
        row["maximum"]=max(row["maximum"],error)
        row["violations"]+=int(error>1e-11*(1+abs(expected)))

    for alpha in (.05,.25,.5,.9):
        def lam(mu):
            return (sqrt(1+alpha**2*(1-mu**2)/mu**2)-1)/2
        for view in (5,45,80):
            v=cos(radians(view))
            for angle in range(2,90,4):
                l=cos(radians(angle))
                for azimuth in range(0,360,15):
                    # Project the half-vector for wo and wi above the interface.
                    vl=v*l+sin(radians(view))*sin(radians(angle))*cos(radians(azimuth))
                    nh=(v+l)/sqrt(2+2*vl)
                    d=(alpha/(1+(alpha**2-1)*nh**2))**2/pi
                    gv=1/(1+lam(v))
                    gl=1/(1+lam(l))
                    pure=d*gv/(4*v)
                    pc=l/pi
                    mixed=.25*pure+.75*pc
                    fr=d*gv*gl/(4*v*l)
                    env=dict(D=d,Gv=gv,G=gl,l=l,v=v)
                    val=scalar(data["weight"]["nodes"],env)
                    check("source",scalar(data["weight"]["source"],env),fr*l/pure)
                    check("simplified",val,fr*l/pure)
                    check("mixture",val,fr*l/mixed)
                    check("correlated",val,d*l/(4*v*l*(1+lam(l)+lam(v)))/pure)
                    fresnel=.04+.96*(1-sqrt((1+vl)/2))**5
                    check("fresnel",val,fresnel*fr*l/pure)
                    # The power heuristic divided by the selected PDF.
                    other=.23
                    mis=scalar(data["mis"]["nodes"],dict(p=mixed,q=other))
                    check("mis",mis,(mixed**2/(mixed**2+other**2))/mixed)
                    check("wrong_mis_pdf",mis,pure/(pure**2+other**2))
    for key,row in report.items():
        valid=key in ("source","simplified","mis")
        if valid!=(row["violations"]==0):
            raise ValueError(f"unexpected physical-domain result {key} {row}")
    return report

if __name__=="__main__":
    data=run(json.loads(Path(__file__).with_name("transport_dag.json").read_text()))
    print(json.dumps(verify(data),indent=2))
