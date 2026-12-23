"""Bounded positive-factor DAG simplifier. No eval or source-language fragments."""
import json,sys
from pathlib import Path

# s: signed scalar, +: strictly positive, n: nonnegative, v: vector
SIGNATURES={"area":{"c":"v","d":"v","norm":"+"},
            "mis":{"p":"+","q":"n"},
            "weight":{"D":"+","Gv":"+","G":"+", "l":"+","v":"+"}}
ARITY={"mul":2,"div":2,"add":2,"dot":2,"inv":1}

def parse(nodes,types):
    if not isinstance(nodes,list) or not 1<=len(nodes)<=64: raise ValueError("node budget")
    out=[]
    sizes=[]
    for n in nodes:
        sizes.append(1)
        if isinstance(n,str) and n in types:
            out.append((n,types[n]))
            continue
        if type(n) is int and n in (1,2,4):
            out.append((n,"+"))
            continue
        if not isinstance(n,list) or not n or n[0] not in ARITY or len(n)!=1+ARITY[n[0]]:
            raise ValueError("operation")
        if any(type(i) is not int or not 0<=i<len(out) for i in n[1:]): raise ValueError("edge")
        sizes[-1]+=sum(sizes[i] for i in n[1:])
        if sizes[-1]>256: raise ValueError('expansion budget')
        op=n[0]
        args=[out[i] for i in n[1:]]
        t=[x[1] for x in args]
        if op=="dot":
            if t!=["v","v"]: raise ValueError("dot")
            kind="s"
        elif op in ("div","inv"):
            if t[-1]!="+": raise ValueError("unproven denominator")
            kind=t[0]
        else:
            if "v" in t: raise ValueError("scalar operand")
            if "s" in t: kind="s"
            elif all(k=="+" for k in t) or (op=="add" and "+" in t): kind="+"
            else: kind="n"
        out.append(((op,*(x[0] for x in args)),kind))
    if out[-1][1]=="v": raise ValueError("scalar result required")
    return out[-1][0]

def simplify(expr,types):
    positive={k for k,v in types.items() if v=="+"}
    num,den,steps=[],[],[]
    budget=256
    def visit(x,flip=False):
        nonlocal budget
        budget-=1
        if budget<0: raise ValueError("expansion budget")
        if isinstance(x,tuple):
            op,*a=x
            if op=="dot" and isinstance(a[0],tuple) and a[0][0]=="div":
                steps.append("dot-linearity")
                visit(("dot",a[0][1],a[1]),flip)
                visit(a[0][2],not flip)
                return
            if op in ("mul","div","inv"):
                if op!="inv": visit(a[0],flip)
                visit(a[-1],flip if op=="mul" else not flip)
                return
        (den if flip else num).append(x)
    visit(expr)
    for x in den.copy():
        if (isinstance(x,int) or x in positive) and x in num:
            num.remove(x); den.remove(x); steps.append("cancel "+str(x))
    def prod(xs):
        if not xs: return 1
        v=xs[0]
        for x in xs[1:]: v=("mul",v,x)
        return v
    return (("div",prod(num),prod(den)) if den else prod(num)),steps

def lower(x):
    nodes=[]
    index={}
    def ref(y):
        if y not in index:
            item=[y[0],*(ref(t) for t in y[1:])] if isinstance(y,tuple) else y
            index[y]=len(nodes)
            nodes.append(item)
        return index[y]
    ref(x)
    return nodes

def run(inputs):
    if set(inputs)!=set(SIGNATURES): raise ValueError("signature")
    result={}
    for name,types in SIGNATURES.items():
        src=parse(inputs[name],types)
        dst,steps=simplify(src,types)
        nodes=lower(dst)
        if parse(nodes,types)!=dst: raise ValueError("round trip")
        result[name]=dict(types=types,source=inputs[name],nodes=nodes,steps=steps)
    return result

if __name__=="__main__":
    data=run(json.loads(Path(sys.argv[1]).read_text()))
    Path(sys.argv[2]).write_text(json.dumps(data,indent=2)+"\n")
