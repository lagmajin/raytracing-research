// Aligned pinhole benchmark only. Historical RGB is appended to the light-index SRV.
float3 oldColor(uint idx) {
    if(control.z & 2048u) {
        uint j=2*((1-groups.z)*dimensions.x*dimensions.y+idx);
        float2 rg=asfloat(uint2(counters[j],counters[j+1]));
        return float3(rg,.5*(rg.x+rg.y));
    }
    uint i=control.w+idx*groups.y;
    float r=asfloat(lights[i]),g=asfloat(lights[i+1]);
    return float3(r,g,groups.y==2 ? .5*(r+g) : asfloat(lights[i+2]));
}
bool insideFace(Quad q,float3 p,float border) {
    float3 a=p-q.p;
    float2 uv=float2(dot(a,q.u)/dot(q.u,q.u),dot(a,q.v)/dot(q.v,q.v));
    return all(uv>border) && all(uv<1-border);
}
bool reuseMirror(uint2 xy,out float3 color,out float risk,out float2 pixelPosition) {
    pixelPosition=0;
    risk=0;
    color=0;
    float2 uv=2*(float2(xy)+.5)/float2(dimensions.xy)-1;
    float3 d=normalize(forward.xyz+right.xyz*uv.x*lens.x-up.xyz*uv.y*lens.x/lens.y);
    Hit h=intersect(eye.xyz,d,1e-5,1e5,false);
    if(!h.found || materials[h.material].kind!=1) return false;
    float3 p=eye.xyz+d*h.t, n=h.n;
    bool sphere=h.quadIndex==0xffffffffu;
    if(abs(dot(n,d))<.25) return false;
    if(!sphere && !insideFace(quads[h.quadIndex],p,.035)) return false;
    float3 r=reflect(d,n);
    Hit b=intersect(p,r,1e-4,1e5,false);
    if(!b.found || b.quadIndex==0xffffffffu || materials[b.material].kind!=3 || dot(b.n,r)>=0) return false;
    float3 q=p+b.t*r;
    bool edge=groups.w!=0;
    if(!insideFace(quads[b.quadIndex],q,edge ? 0 : .055)) return false;
    float3 oldEye=eye.xyz+float3(intensity.x,0,0);
    float3 target=q+float3(q.z>4 ? intensity.y : intensity.z,0,0);
    float3 prev=p;
    if(groups.x==2) prev=p+b.t*d+(target-q);
    if(groups.x>=3) {
        if(sphere) {
            Sphere s=spheres[0];
            if(control.z & 2048u) s.p.x+=intensity.w;
            [unroll] for(int j=0;j<8;j++)
                prev=s.p+s.radius*normalize(normalize(oldEye-prev)+normalize(target-prev));
            float3 normal=normalize(prev-s.p);
            float3 incoming=normalize(prev-oldEye);
            if(dot(normal,incoming)>-.25 ||
               length(reflect(incoming,normal)-normalize(target-prev))>.0002) return false;
        } else {
            float3 virtualEye=oldEye-2*n*dot(oldEye-p,n);
            float3 lineDir=target-virtualEye;
            if(abs(dot(lineDir,n))<1e-6) return false;
            prev=virtualEye+lineDir*(dot(p-virtualEye,n)/dot(lineDir,n));
            if(!insideFace(quads[h.quadIndex],prev,.035)) return false;
        }
    }
    float3 delta=prev-oldEye;
    float z=dot(delta,forward.xyz);
    if(!(z>0)) return false;
    float2 projected=float2(dot(delta,right.xyz),-dot(delta,up.xyz)*lens.y)/(z*lens.x);
    pixelPosition=(projected+1)*.5*float2(dimensions.xy);
    int2 ij=int2(floor(pixelPosition));
    if(any(ij<1) || any(ij>=int2(dimensions.xy)-1)) return false;
    uint k=ij.y*dimensions.x+ij.x;
    color=oldColor(k);
    float3 expected=materials[h.material].color*materials[b.material].color;
    // Geometry-only capture: defer the historical RGB gate to replay.
    if(groups.x==18) {
        color=expected;
        risk=float(k+1);
        return true;
    }
    // Estimate the radiance error of nearest-pixel reprojection using
    // only the two history neighbours towards the fractional target.
    [branch] if(groups.x==10) {
        float2 f=(projected+1)*.5*float2(dimensions.xy)-(float2(ij)+.5);
        float3 dx=oldColor(f.x<0 ? k-1 : k+1)-color;
        float3 dy=oldColor(f.y<0 ? k-dimensions.x : k+dimensions.x)-color;
        float3 e=abs(f.x)*dx+abs(f.y)*dy;
        risk=dot(e,e);
    }
    if(groups.x==11 || groups.x==13) risk=dot(color-expected,color-expected);
    // Stress test only. Let partially covered previous pixels through.
    if(edge) return all(abs(color-expected)<=.6);
    if(any(abs(color-expected)>.02)) return false;
    if(groups.x==4) {
        // Reject partial coverage, including foreground occlusion and face transitions.
        [loop] for(uint j=0;j<4;j++) {
            float2 stepUV=(float2(j&1,j>>1)*2-1)/float2(dimensions.xy);
            float2 corner=uv+stepUV;
            float3 dir=normalize(forward.xyz+right.xyz*corner.x*lens.x-up.xyz*corner.y*lens.x/lens.y);
            Hit a=intersect(eye.xyz,dir,1e-5,1e5,false);
            if(!a.found || a.quadIndex!=h.quadIndex) return false;
            Hit test=intersect(eye.xyz+a.t*dir,reflect(dir,a.n),1e-4,1e5,false);
            if(!test.found || test.quadIndex!=b.quadIndex) return false;
        }
        return true;
    }
    return all(abs(oldColor(k-1)-color)<.02) && all(abs(oldColor(k+1)-color)<.02)
        && all(abs(oldColor(k-dimensions.x)-color)<.02) && all(abs(oldColor(k+dimensions.x)-color)<.02);
}

// Modes 19..31 have no temporal dependency. All four words are
// private to the pilot until an intervening UAV barrier.
// 3x3 offsets dx+3dy enumerate -4..4 and cover every residue mod 8.
// This gives phase coverage for long axis-aligned lines, not arbitrary edges.
float2 pilotOffset(uint2 xy,uint sampleId) {
    if(groups.x<=20) return .5;
    if(groups.x==22) {
        float2 a=((xy.x+xy.y)&1) ? float2(.25,.75) : .25;
        return sampleId ? 1-a : a;
    }
    uint2 cell=(xy+3*xy.yx)&7;
    // Two probes per bin give sixteen distinct phases over eight rows.
    // Shear only y. The determinant is -7, invertible modulo eight.
    if(groups.x==28) cell.y=(3*xy.x+2*xy.y)&7;
    if(groups.x==31) {
        uint2 base=4*(uint2(xy.y,xy.y-xy.x)&7);
        uint2 shift=uint2(sampleId>=2 ? 10u : 0u,0u);
        return float2((base+shift+1+2*(sampleId&1))&31)/32.;
    }
    if(groups.x==29) cell=uint2(xy.y,xy.y-xy.x)&7;
    if(groups.x==30) cell=uint2(xy.y,0u-xy.x)&7;
    if(groups.x>=27) return (float2(cell)+.25+.5*sampleId)*.125;
    float2 offset=.5;
    if(groups.x==25) {
        uint state=hash(control.x^0x4591bd21u);
        offset.x=random(state);
        offset.y=random(state);
        cell=(cell+uint2(state,state>>8))&7;
    }
    return (float2((cell+4*sampleId)&7)+offset)*.125;
}
float3 pilotColor(uint k) {
    uint i=4*k;
    return asfloat(uint3(counters[i],counters[i+1],counters[i+2]));
}
bool samePilot(uint k,float3 c) {
    return all(abs(pilotColor(k)-c)<1e-5);
}
bool flatPilot(uint2 xy,uint k,float3 c) {
    uint w=dimensions.x;
    if(any(xy==0) || any(xy+1>=dimensions.xy)) return false;
    if((groups.x==21 || groups.x==22 || groups.x==24 || groups.x>=27) && asfloat(counters[4*k+3])>1e-5) return false;
    bool flat=samePilot(k-1,c) && samePilot(k+1,c)
           && samePilot(k-w,c) && samePilot(k+w,c);
    if(groups.x!=19)
        flat=flat && samePilot(k-w-1,c) && samePilot(k-w+1,c)
                  && samePilot(k+w-1,c) && samePilot(k+w+1,c);
    // For long axial strips, the same column (or row) sees every phase
    // over eight consecutive pixels since gcd(3,8)=1. Avoid clamped taps.
    if(groups.x==26 && flat) {
        if(any(xy<4) || any(xy+4>=dimensions.xy)) return false;
        [unroll] for(uint j=2;j<=4;j++)
            flat=flat && samePilot(k-j,c) && samePilot(k+j,c)
                      && samePilot(k-j*w,c) && samePilot(k+j*w,c);
    }
    if(groups.x>=27 && flat) {
        if(any(xy<4) || any(xy+4>=dimensions.xy)) return false;
        if(groups.x==29 || groups.x==31) {
            [loop] for(int y=-4;y<=4;y++)
                [loop] for(int x=-4;x<=4;x++)
                    if(!samePilot(k+y*w+x,c)) return false;
            return true;
        }
        // Include adjacent columns and rows so a strip crossing a pixel
        // boundary triggers refinement on both sides.
        [loop] for(int t=2;t<=4;t++)
            [unroll] for(int j=-1;j<=1;j++) {
                if(!samePilot(k+t*w+j,c) || !samePilot(k-t*w+j,c)
                   || !samePilot(k+j*w+t,c) || !samePilot(k+j*w-t,c)) return false;
            }
    }
    return flat;
}

void storeHistory(uint pixel,float3 rgb) {
    if(control.z & 2048u) {
        uint i=2*(groups.z*dimensions.x*dimensions.y+pixel);
        counters[i]=asuint(rgb.r);
        counters[i+1]=asuint(rgb.g);
    }
}
