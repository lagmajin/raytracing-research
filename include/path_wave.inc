// One 64-lane linear block owns a contiguous range of path IDs. Queue
// addresses are local ranks, while every random dimension uses the path ID.
// Slots 1..3 carry FP32 ray + throughput, 4..5 hit, 6 index/count,
// 4..5 reused for shadow ray, 7 for weight. Slot zero is the accumulated radiance.
#ifdef WF_DX
#define V float3
#define F float4
#define U uint4
#define bits asuint
#define floats asfloat
#define WF_SHARED groupshared
#define WF_SYNC GroupMemoryBarrierWithGroupSync()
#define WF_ADD(dst,x,old) InterlockedAdd(dst,x,old)
#else
#define V vec3
#define F vec4
#define U uvec4
#define bits floatBitsToUint
#define floats uintBitsToFloat
#define WF_SHARED shared
#define WF_SYNC barrier()
#define WF_ADD(dst,x,old) old=atomicAdd(dst,x)
#endif
WF_SHARED uint wfCounts;

float wfRand(inout uint s) {
    s=s*1664525u+1013904223u;
    uint x=s;
    x=(x^(x>>16u))*0x7feb352du;
    x=(x^(x>>15u))*0x846ca68bu;
    return float((x^(x>>16u))>>8u)*(1.0/16777216.0);
}
V wfCosine(V n,float a,float b) {
    V u=normalize(cross(n,abs(n.z)<0.99 ? V(0,0,1) : V(0,1,0)));
    float phi=6.28318530718*b;
    return sqrt(a)*(cos(phi)*u+sin(phi)*cross(n,u))+sqrt(1.0-a)*n;
}
// Isotropic GGX visible-normal sampling (spherical cap). Return the
// reflection density in solid angle for both sides of the MIS pair.
V wfGloss(V n,V v,float alpha,float a,float b) {
    V t=normalize(cross(n,abs(n.z)<.99 ? V(0,0,1) : V(0,1,0)));
    V stretched=normalize(v*alpha+n*((1.0-alpha)*dot(n,v)));
    float z=1.0-a*(1.0+dot(n,stretched));
    float phi=6.28318530718*b;
    V h=stretched+n*z+(t*cos(phi)+cross(n,t)*sin(phi))*sqrt(max(0.0,1.0-z*z));
    h=h*alpha+n*((1.0-alpha)*dot(n,h));
    return dot(h,h)>1e-20 ? reflect(-v,normalize(h)) : -n;
}
float wfPdf(V n,V v,V l,uint finish,float rough) {
    float nl=sfClamp(dot(n,l));
    if(finish!=3u) return nl/3.14159265;
    if(nl<=0.0) return 0.0;
    float nv=sfClamp(dot(n,v)), a2=rough*rough;
    float h2=sfSquare(nv+nl)/max(1e-16,dot(v+l,v+l));
    float q=1.0-(1.0-a2)*sfClamp(h2);
    return a2/(6.28318530718*q*q*(nv+sqrt(a2+(1.0-a2)*nv*nv)));
}
// GraphicsLab layered_bsdf coatAzimuth, with a bounded heuristic phase
// coefficient instead of the reference random-walk tables. Reciprocal in v,l.
V wfResponse(V c,V n,V t,V v,V l,uint finish,float rough) {
    if(finish==0u) return c;
    float nv=sfClamp(dot(n,v)), nl=sfClamp(dot(n,l));
    if(nv*nl<=0.0) return V(0,0,0);
    if(finish==3u)
        return c*(wfPdf(n,v,l,finish,rough)*6.28318530718/(nl+sqrt(rough*rough+(1.0-rough*rough)*nl*nl)));
    V b=cross(n,t);
    if(finish==2u) {
        float warp=sfSheen(n,t,v,l), weft=sfSheen(n,b,v,l);
        float sheen=0.68*warp+0.32*weft;
        float weave=1.0-0.32*dot(v,t)*dot(l,t)+0.12*dot(v,b)*dot(l,b);
        return 0.94*weave*c+(0.35+0.65*c)*sheen;
    }
    float grain=sfClamp(1.9*c.y+0.5*c.x);
    float alpha=clamp(rough+0.18*(0.45-grain),0.125,0.55);
    float k=0.16*(1.0-alpha);
    float q2=k*k*(1.0-nv*nv)*(1.0-nl*nl);
    float phase=(1.0-q2)/(1.0+q2+2.0*k*(dot(v,l)-nv*nl));
    V base=c*V(.85,.96,1.08)*(.90+.10*grain);
    return base*sfWoodBase(n,v,l)*phase+sfWoodCoat(n,t,v,l,alpha);
}
void wfRun(uint base,uint lane,uint size,uint step,uint sampleNo,uint samples,bool forceSort,bool last) {
    uint i=base+lane;
    uint phase=uint(WF_PHASE);
    uint bounce=step/3u;
    bool live=i<size;
    uint bin=0u;
    if(phase==0u) {
        if(live && bounce==0u) {
            if(sampleNo==0u) wfStore(i,F(0,0,0,0));
            uint seed=wfSeed(i)+sampleNo*0x9e3779b9u;
            float a=wfRand(seed);
            float b=wfRand(seed);
            wfStore(size+i,F(wfEye(),1));
            wfStore(2u*size+i,F(wfCamera(i,a,b),1));
            wfStore(3u*size+i,F(1,1,1,0));
        }
        if(live) live=wfLoad(size+i).w>0.0;
        if(live) {
            F o=wfLoad(size+i), d=wfLoad(2u*size+i);
            F hit,attr;
            live=wfIntersect(o.xyz,d.xyz,hit,attr,bin);
            if(live) {
                wfStore(4u*size+i,hit);
                wfStore(5u*size+i,attr);
            } else {
                wfAcc(i,wfLoad(3u*size+i).xyz*wfSky(i,d.xyz)/float(samples));
                wfStore(size+i,F(0,0,0,0));
            }
        }
    } else {
        uint queued=bits(wfLoad(6u*size+base).y);
        if(queued==0u) return;
        live=lane<queued;
        if(live && queued!=65u) i=bits(wfLoad(6u*size+i).x);
        if(phase==2u) {
            if(live) {
                F o=wfLoad(4u*size+i);
                if(wfVisible(o.xyz,wfLoad(5u*size+i).xyz,o.w))
                    wfAcc(i,wfLoad(7u*size+i).xyz);
            }
            return;
        }
        // All queue consumers finish before any lane replaces the queue.
#ifdef WF_DX
        AllMemoryBarrierWithGroupSync();
#else
        memoryBarrierBuffer(); barrier();
#endif
        if(live) {
            F o=wfLoad(size+i),d=wfLoad(2u*size+i);
            F hit=wfLoad(4u*size+i),attr=wfLoad(5u*size+i);
            V p=o.xyz+hit.w*d.xyz;
            V n=dot(hit.xyz,d.xyz)<0.0 ? hit.xyz : -hit.xyz;
            V beta=wfLoad(3u*size+i).xyz;
            uint seed=wfSeed(i)+sampleNo*0x9e3779b9u+bounce*0x85ebca6bu+0x31415926u;
            uint kind;
            float ior;
            V axis;
            uint finish;
            float rough;
            V tint=wfSurface(attr,n,axis,finish,rough,kind,ior);
            live=false;
            wfStore(size+i,F(0,0,0,0));
            if(kind>=3u) {
                if(kind==4u) wfAcc(i,beta*tint/float(samples));
                else if(dot(hit.xyz,d.xyz)<0.0) {
                    float projected;
                    V le=wfEmitter(attr,-d.xyz,projected);
                    float ratio=wfLoad(3u*size+i).w*float(wfLights())*projected/max(hit.w*hit.w,1e-16);
                    float w=d.w>0.0 ? 1.0 : 1.0-1.0/(1.0+ratio*ratio);
                    wfAcc(i,beta*le*(w/float(samples)));
                }
            } else {
                V nextDir;
                float pdf=0.0;
                V incoming=beta;
                beta*=tint;
                if(kind==0u) {
                    float a=wfRand(seed);
                    float b=wfRand(seed);
                    if(finish==3u) {
                        nextDir=wfGloss(n,-d.xyz,rough,a,b);
                        float nl=sfClamp(dot(n,nextDir));
                        beta*=2.0*nl/(nl+sqrt(rough*rough+(1.0-rough*rough)*nl*nl));
                    } else {
                        nextDir=wfCosine(n,a,b);
                        beta=incoming*wfResponse(tint,n,axis,-d.xyz,nextDir,finish,rough);
                    }
                    pdf=wfPdf(n,-d.xyz,nextDir,finish,rough);
                    if(wfLights()>0u) {
                        uint k=min(uint(wfRand(seed)*float(wfLights())),wfLights()-1u);
                        float u=wfRand(seed);
                        float v=wfRand(seed);
                        V org=p+n*1e-5;
                        V dir;
                        float dist;
                        float projected;
                        V w=wfLight(k,org,u,v,dir,dist,projected);
                        float ratio=wfPdf(n,-d.xyz,dir,finish,rough)*float(wfLights())*projected/max(dist*dist,1e-16);
                        if(!last) w/=1.0+ratio*ratio;
                        w*=max(dot(dir,n),0.0);
                        if(dist>3e-5 && max(w.x,max(w.y,w.z))>0.0) {
                            wfStore(4u*size+i,F(org,dist-2e-5));
                            wfStore(5u*size+i,F(dir,0));
                            V response=wfResponse(tint,n,axis,-d.xyz,dir,finish,rough);
                            wfStore(7u*size+i,F(incoming*response*w*(float(wfLights())/(3.14159265*float(samples))),0));
                            live=true;
                        }
                    }
                } else {
                    nextDir=reflect(d.xyz,n);
                    if(kind==2u) {
                        float eta=dot(hit.xyz,d.xyz)<0.0 ? 1.0/ior : ior;
                        V t=refract(d.xyz,n,eta);
                        float r=(1.0-eta)/(1.0+eta);
                        float fr=r*r+(1.0-r*r)*pow(max(0.0,1.0+dot(n,d.xyz)),5.0);
                        if(dot(t,t)>0.0 && wfRand(seed)>=fr) {
                            nextDir=t;
                            beta*=eta*eta;
                        }
                    }
                }
                if(!last && max(beta.x,max(beta.y,beta.z))>0.0) {
                    wfStore(size+i,F(p+n*(dot(n,nextDir)<0.0 ? -1e-5 : 1e-5),1));
                    wfStore(2u*size+i,F(normalize(nextDir),kind==0u ? 0.0 : 1.0));
                    wfStore(3u*size+i,F(beta,pdf));
                }
            }
        }
    }
    if(lane==0u) wfCounts=0u;
    WF_SYNC;
    uint rank=0u;
    if(live) { WF_ADD(wfCounts,1u<<(8u*bin),rank); }
    WF_SYNC;
    uint prefix=wfCounts*0x01010101u;
    uint count=prefix>>24u;
    uint peak=max(max(wfCounts&255u,(wfCounts>>8u)&255u),max((wfCounts>>16u)&255u,wfCounts>>24u));
    // Bypass sorting for dense, nearly homogeneous blocks. Partial blocks
    // must still compact holes, including the last block of the film.
    bool identity=!forceSort && count==64u && peak>=60u;
    if(identity || count==0u) {
        if(lane==0u) wfStore(6u*size+base,floats(U(0u,identity ? 65u : 0u,0u,0u)));
    } else if(live) {
        uint shift=8u*bin;
        uint slot=((rank>>shift)&255u)+(((prefix<<8u)>>shift)&255u);
        wfStore(6u*size+base+slot,floats(U(i,count,0u,0u)));
    }
}
