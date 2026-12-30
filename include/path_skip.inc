// Local adaptive Wavefront only. History belongs to a single pixel and draw.
// There is no extra 1024-word light table in a non-Studio scene.
uint reuseBase(uint size,uint i) {
    return (wfBasePlanes()+3u)*size+((wfFlags()&512u)!=0u ? 1024u : 0u)+i;
}
#ifdef WF_REUSE_COUNTS
uint reuseCounter(uint size,uint i) {
#ifdef WF_THIN_GI
    return reuseBase(size,i)+size;
#elif defined(WF_SKIP_GI)
    return reuseBase(size,i)+3u*size;
#else
    return reuseBase(size,i);
#endif
}
#endif
#ifdef WF_SKIP_GI
// Three float4 planes: surface + primitive, packed reservoir, direct snapshot.
// The selected RGB already includes primary throughput. Restrict reuse to
// nearly coincident diffuse receivers. This is not a visibility guarantee.
V reuseRGB(F r) { return V(wfUnpack(bits(r.x)),wfUnpack(bits(r.y)).x); }
float reuseTarget(V c) { return .01+dot(c,V(.2126,.7152,.0722)); }

#ifdef WF_THIN_GI
// Pack a direct-only prefix into the unused fourth channel of the current
// beauty sample. Positive normal floats survive the RGB accumulator's +0.
// Values outside the supported range never enter the history.
void capturePrefix(uint i,uint samples) {
    F f=wfLoad(i);
    if(f.w!=-1.0) return;
    V c=f.xyz*float(samples);
    if(min(c.x,min(c.y,c.z))<0.0 || max(c.x,max(c.y,c.z))>1.0) return;
    V q=round(sqrt(c)*1023.0);
    f.w=floats(0x00800000u+(uint(q.x)|(uint(q.y)<<10u)|(uint(q.z)<<20u)));
    wfStore(i,f);
}
#endif

void retireReuse(uint size,uint i,uint sampleNo,uint samples) {
    uint j=reuseBase(size,i);
    if((sampleNo&3u)==0u) {
#ifdef WF_THIN_GI
        wfStore(j,F(0,0,0,0));
#else
        wfStore(j+size,F(0,0,0,0));
        wfStore(j+2u*size,F(0,0,0,0));
#endif
        return;
    }
#ifdef WF_THIN_GI
    F f=wfLoad(i);
    if(f.w<=0.0) return;
    uint q=bits(f.w)-0x00800000u;
    V c=V(q&1023u,(q>>10u)&1023u,q>>20u)/1023.0;
    V sampleGI=max(V(0,0,0),f.xyz*float(samples)-c*c);
    uint addr=j;
#else
    F prefix=wfLoad(j+2u*size);
    if(prefix.w!=float(sampleNo)) return;
    // Direct work (including the primary shadow) finished before bounce 1.
    V sampleGI=max(V(0,0,0),(wfLoad(i).xyz-prefix.xyz)*float(samples));
    uint addr=j+size;
#endif
    F r=wfLoad(addr);
    if(r.w<0.0) return;
    V old=reuseRGB(r);
    float mass=wfUnpack(bits(r.y)).y;
    float weight=reuseTarget(sampleGI);
    V diff=abs(old-sampleGI);
    if(max(sampleGI.x,max(sampleGI.y,sampleGI.z))>1.0 ||
       (r.w>0.0 && max(diff.x,max(diff.y,diff.z))>.025+.25*weight)) {
        r.w=-1.0;
        wfStore(addr,r);
        return;
    }
    mass+=weight;
    uint rng=wfSeed(i)^sampleNo*0x85ebca6bu^0x49d5c5adu;
    V selected=wfRand(rng)*mass<weight ? sampleGI : old;
    wfStore(addr,F(floats(wfPack(selected.x,selected.y)),
        floats(wfPack(selected.z,mass)),r.z,r.w+1.0));
}

bool reuseDiffuse(uint size,uint i,uint sampleNo,uint primitive,V p,V n,float depth,out V estimate) {
    uint j=reuseBase(size,i);
#ifdef WF_THIN_GI
    estimate=V(0,0,0);
    F r=wfLoad(j);
    if(r.w!=float(sampleNo&3u) || primitive==0xffffffffu) return false;
    F g=resolveGuide(i,size);
    if(abs(g.w-depth)>.003 || abs(dot(g.xyz,n))<.999 ||
       (r.w>0.0 && bits(r.z)!=primitive)) return false;
    if(r.w==3.0) {
        V c=reuseRGB(r);
        if(max(c.x,max(c.y,c.z))<=.002) return false;
        estimate=c*(wfUnpack(bits(r.y)).y/(3.0*reuseTarget(c)));
        return true;
    }
    if(r.w==0.0) wfStore(j,F(0,0,floats(primitive),0));
    F current=wfLoad(i);
    wfStore(i,F(current.xyz,-1.0));
    return false;
#else
    F r=wfLoad(j+size);
    estimate=V(0,0,0);
    if(r.w<0.0 || primitive==0xffffffffu) return false;
    if(r.w>0.0) {
        F x=wfLoad(j);
        V delta=p-x.xyz;
        if(bits(x.w)!=primitive || dot(delta,delta)>.000025 || dot(n,wfNormal(bits(r.z)))<.999) {
            r.w=-1.0;
            wfStore(j+size,r);
            return false;
        }
        if((sampleNo&3u)==3u && r.w==3.0) {
            V c=reuseRGB(r);
            // Three black pilots are weak evidence for a black integrand.
            if(max(c.x,max(c.y,c.z))>.001) {
                estimate=c*(wfUnpack(bits(r.y)).y/(r.w*reuseTarget(c)));
                return true;
            }
        }
    } else {
        wfStore(j,F(p,floats(primitive)));
        wfStore(j+size,F(0,0,floats(wfOct(n)),0));
    }
    wfStore(j+2u*size,F(0,0,0,-float(sampleNo+1u)));
    return false;
#endif
}
#endif
