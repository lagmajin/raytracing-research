// Local adaptive Wavefront only. History belongs to a single pixel and draw.
// There is no extra 1024-word light table in a non-Studio scene.
uint reuseBase(uint size,uint i) {
    return (wfBasePlanes()+3u)*size+((wfFlags()&512u)!=0u ? 1024u : 0u)+i;
}
#ifdef WF_REUSE_COUNTS
uint reuseCounter(uint size,uint i) {
#ifdef WF_TILE_GI
    return reuseBase(size,i);
#elif defined(WF_THIN_GI)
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
    if(min(c.x,min(c.y,c.z))<0.0 || max(c.x,max(c.y,c.z))>1.0) {
#ifdef WF_TILE_GI
        // Do not retry an invalid prefix at a deeper bounce.
        wfStore(i,F(f.xyz,0));
#endif
        return;
    }
    V q=round(sqrt(c)*1023.0);
    f.w=floats(0x00800000u+(uint(q.x)|(uint(q.y)<<10u)|(uint(q.z)<<20u)));
    wfStore(i,f);
}
#endif

#ifdef WF_TILE_GI
// One 64-lane workgroup owns a header and 16 records. Header fields are
// immutable during shading, including when a queue reorders pixel IDs.
WF_SHARED float tileScore[64];
uint tileHeader(uint size,uint i) {
    return reuseBase(size,0u)+17u*(i>>6u)
#ifdef WF_REUSE_COUNTS
        +size
#endif
        ;
}
void classifyGI(uint size,uint i,uint lane,uint samples) {
    float score=0.0;
    if(i<size) {
        F g=resolveGuide(i,size);
        if(g.w>0.0 && dot(g.xyz,g.xyz)>.9)
            score=1.0/(1.0+.25*float(samples)*abs(dot(wfLoad(i).xyz,V(.2126,.7152,.0722))));
    }
    tileScore[lane]=score;
    WF_SYNC;
    uint h=tileHeader(size,i);
    if(lane<16u) wfStore(h+1u+lane,F(0,0,0,0));
    if(lane==0u) {
        uint owners=0u, mask=0u, hits=0u;
        float low=1.0, high=0.0;
        for(uint k=0u;k<16u;k++) {
            float best=0.0;
            uint winner=0u;
            for(uint j=0u;j<4u;j++) {
                float s=tileScore[4u*k+j];
                if(s>0.0) {
                    hits++;
                    low=min(low,s);
                    high=max(high,s);
                }
                if(s>best) { best=s; winner=j; }
            }
            if(best>0.0) { mask|=1u<<k; owners|=winner<<(2u*k); }
        }
        uint depth=0u;
#ifdef WF_AUTO_GI
        // Delay reuse in mixed tiles. A second diffuse hit must match
        // across pilots too, so this deliberately falls back more often.
        bool mixedTile=hits<56u;
#ifndef WF_COVERAGE_ONLY
        mixedTile=mixedTile || high-low>.04;
#endif
        if(mixedTile && wfDepth()>2u) depth=1u;
#endif
        wfStore(h,F(floats(owners),float(hits>=16u ? mask : 0u),float(depth),0));
    }
}
uint tileRecord(uint size,uint i,out uint depth) {
    uint h=tileHeader(size,i), k=(i>>2u)&15u;
    F a=wfLoad(h);
    depth=uint(a.z);
    if((uint(a.y)&(1u<<k))==0u || ((bits(a.x)>>(k*2u))&3u)!=(i&3u)) return 0u;
    return h+1u+k;
}
#endif

void retireReuse(uint size,uint i,uint sampleNo,uint samples) {
#ifdef WF_TILE_GI
    uint depth;
    uint j=tileRecord(size,i,depth);
    if(j==0u) return;
#else
    uint j=reuseBase(size,i);
#endif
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

bool reuseDiffuse(uint size,uint i,uint sampleNo,uint primitive,V p,V n,float depth,out V estimate
#ifdef WF_TILE_GI
    ,uint bounce
#endif
) {
#ifdef WF_TILE_GI
    estimate=V(0,0,0);
    if((sampleNo&3u)==0u) return false;
    uint target;
    uint j=tileRecord(size,i,target);
    if(j==0u || target!=bounce) return false;
    sampleNo--;
#else
    uint j=reuseBase(size,i);
#endif
#ifdef WF_THIN_GI
    estimate=V(0,0,0);
    F r=wfLoad(j);
    if(r.w!=float(sampleNo&3u) || primitive==0xffffffffu) return false;
#ifdef WF_TILE_GI
    const float pilots=2.0;
    if(bounce==0u) {
#else
    const float pilots=3.0;
    {
#endif
        F g=resolveGuide(i,size);
        if(abs(g.w-depth)>.003 || abs(dot(g.xyz,n))<.999) return false;
    }
    if(r.w>0.0 && bits(r.z)!=primitive) return false;
    if(r.w==pilots) {
        V c=reuseRGB(r);
        if(max(c.x,max(c.y,c.z))<=.002) return false;
        estimate=c*(wfUnpack(bits(r.y)).y/(pilots*reuseTarget(c)));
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
