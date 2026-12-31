#ifdef WF_SHADOW8
#define S8(j) WF_AUX(256u+(j))
#define S8V(j) V(floats(S8(j)),floats(S8((j)+1u)),floats(S8((j)+2u)))
#ifdef WF_DOBB
V wfShadowFrame(V v,uint code) {
    const float k=0.70710678118;
    if(code==1u) return V((v.x+v.y)*k,(v.y-v.x)*k,v.z);
    if(code==2u) return V((v.x+v.z)*k,v.y,(v.z-v.x)*k);
    if(code==3u) return V(v.x,(v.y+v.z)*k,(v.z-v.y)*k);
    return v;
}
#endif
bool wfBlocker8(uint size,uint samples,V o,V d,float t) {
#ifdef WF_DOBB
    const uint stride=48u;
    if(S8(0u)!=49u) return false;
#elif defined(WF_S8_FAST)
    const uint stride=48u;
    if(S8(0u)!=stride) return false;
#else
    uint stride=S8(0u);
    if(stride!=18u && stride!=48u) return false;
#endif
    V inv=1.0/(d+V(1e-25,1e-25,1e-25));
    uint pending=0u,node=0u;
#ifndef WF_S8_LIMIT
#define WF_S8_LIMIT 9u
#endif
    for(uint level=0u;level<WF_S8_LIMIT;++level) {
        V boxOrigin=o,boxInv=inv;
#ifdef WF_DOBB
        uint code=S8(1009u+node);
        boxOrigin=wfShadowFrame(o,code);
        boxInv=1.0/(wfShadowFrame(d,code)+V(1e-25,1e-25,1e-25));
#endif
        uint b=1u+node*stride;
        V origin=S8V(b),scale=S8V(b+3u);
        for(uint c=0u;c<8u;++c) {
            V lo,hi;
            for(uint a=0u;a<3u;++a) {
                if(stride==18u) {
                    uint j=b+6u+a*2u+c/4u,shift=8u*(c&3u);
                    lo[a]=origin[a]+scale[a]*float((S8(j)>>shift)&255u);
                    hi[a]=origin[a]+scale[a]*float((S8(j+6u)>>shift)&255u);
                } else {
                    lo[a]=floats(S8(b+a*8u+c));
                    hi[a]=floats(S8(b+24u+a*8u+c));
                }
            }
            V x=(lo-boxOrigin)*boxInv,y=(hi-boxOrigin)*boxInv,mn=min(x,y),mx=max(x,y);
            if(max(0.0,max(mn.x,max(mn.y,mn.z)))>min(t,min(mx.x,min(mx.y,mx.z)))) continue;
            if(node==0u) { pending|=1u<<c; continue; }
            uint j=1u+9u*stride+9u*((node-1u)*8u+c);
            V r=o-S8V(j),u=S8V(j+3u),v=S8V(j+6u);
            V h=cross(d,v),q=cross(r,u);
            float det=dot(u,h);
#ifdef WF_S8_FAST
            // Test signed numerators before division. Uncertain edges fall through.
            float ad=abs(det),sg=sign(det);
            float s=dot(r,h)*sg,w=dot(d,q)*sg,z=dot(v,q)*sg;
            if(min(s,w)>1e-4*ad && s+w<0.9999*ad && z>0.0005*ad && z<(t-0.0005)*ad
               && ad>1e-4*length(u)*length(v)) return true;
#else
            if(abs(det)<1e-4*length(u)*length(v)) continue;
            float s=dot(r,h)/det,w=dot(d,q)/det,z=dot(v,q)/det;
            if(min(s,w)>1e-4 && s+w<0.9999 && z>0.0005 && z<t-0.0005) return true;
#endif
        }
        if(pending==0u) break;
#ifdef WF_DX
        node=uint(firstbitlow(pending))+1u;
#else
        node=uint(findLSB(pending))+1u;
#endif
        pending&=pending-1u;
    }
    return false;
}
#ifdef WF_S8_REGION
// One pilot sample, no read/write overlap between classification and use.
// Reserved words 1280..1855 after the FP32 tree, before the light grid.
uint wfRegionSlot(uint pixel) {
    WF_DIM dim=wfDimensions();
    return 1280u+32u*((pixel/dim.x)*18u/dim.y)+(pixel%dim.x)*32u/dim.x;
}
bool wfSelectedRegion(uint size,uint samples,uint pixel) {
    uint packedCounts=WF_AUX(wfRegionSlot(pixel));
    uint count=packedCounts&65535u;
    return count>=16u && (packedCounts>>16u)*4u>=count;
}
bool wfRegionalBlocker(uint size,uint samples,uint sampleNo,uint pixel,V o,V d,float t) {
    if(sampleNo==0u) {
        uint slot=wfRegionSlot(pixel);
#ifdef WF_SHADOW_AUDIT
        wfAcc(pixel,V(0,1,0));
#endif
        bool hit=wfBlocker8(size,samples,o,d,t);
        uint unused;
        WF_ADD(WF_AUX(slot),hit?65537u:1u,unused);
        return hit;
    }
    if(!wfSelectedRegion(size,samples,pixel)) return false;
#ifdef WF_SHADOW_AUDIT
    wfAcc(pixel,V(0,1,0));
#endif
    return wfBlocker8(size,samples,o,d,t);
}
#endif
#undef S8V
#undef S8
#endif
#ifdef WF_SHADOW_FILTER
#ifdef WF_DX
#define WF_HIST(j) counters[wfHeader(size,3u*samples*wfDepth())+5120u+(j)]
#else
#define WF_HIST(j) state[wfHeader(size,3u*samples*wfDepth())+5120u+((j)>>2u)][(j)&3u]
#endif
float wfShadowHistory(uint size,uint samples,uint sampleNo,uint pixel,V p,uint tag,float raw
#ifdef WF_FLAG_FLOW
    ,float previousX
#endif
) {
    uint frame=sampleNo/2u;
    V offset=p-wfEye();
    WF_DIM dim=wfDimensions();
    int x=int(pixel%dim.x), y=int(pixel/dim.x);
#ifdef WF_PAN
    offset.x-=0.015625*(float(frame)-float(samples/2u-1u));
#ifdef WF_DX
    float tangent=lens.x;
#else
    float tangent=params.eyeScale.w;
#endif
    x+=int(floor(0.5+0.015625*float(dim.x)/(2.0*tangent*max(1e-5,dot(offset,wfForward())))));
#endif
    float z=dot(offset,wfForward());
#ifdef WF_FLAG_FLOW
#ifdef WF_DX
    float focalScale=lens.x;
#else
    float focalScale=params.eyeScale.w;
#endif
    // Static, axis-aligned camera. Moving the flag in X does not change depth.
    float shift=previousX*float(dim.x)/(2.0*focalScale*max(z,1e-5));
    x+=int(floor(shift));
    float fraction=shift-floor(shift);
#endif
    float total=0.0,mass=0.0;
#ifdef WF_SHADOW_MOMENTS
    float second=0.0;
    uint age=1u;
#endif
    if(frame!=0u && tag<256u) {
        for(int k=0;k<5;k++) {
            int a=x+(k==1?-1:k==2?1:0),b=y+(k==3?-1:k==4?1:0);
#ifdef WF_FLAG_FLOW
            if(previousX!=0.0) {
                if(k>=2) break;
                a=x+k;
            }
#endif
            if(a<0 || b<0 || a>=int(dim.x) || b>=int(dim.y)) continue;
            uint addr=((frame+1u)&1u)*size+uint(b)*dim.x+uint(a);
            uint old=WF_HIST(addr);
            if(old==0u || ((old>>16u)&255u)!=tag) continue;
            float delta=abs(wfUnpack(old).x-z)/max(0.001,z*0.01);
            float w=max(0.0,1.0-delta)*(k==0 ? 2.0 : 1.0);
#ifdef WF_FLAG_FLOW
            if(previousX!=0.0) w=max(0.0,1.0-delta)*3.0*(k==0?1.0-fraction:fraction);
#endif
#ifdef WF_SHADOW_MOMENTS
            float v=float((old>>24u)&31u)/31.0;
            if(k==0 && w>0.0) age=min(7u,(old>>29u)+1u);
            total+=w*v;
            second+=w*v*v;
#else
            total+=w*float(old>>24u)/255.0;
#endif
            mass+=w;
        }
    }
    float mean=total/max(mass,1e-6);
#ifdef WF_SHADOW_MOMENTS
    // Estimate local variability from reprojected neighboring visibility.
    float variance=max(0.0,second/max(mass,1e-6)-mean*mean);
    float confidence=1.0-1.0/float(age);
    float blend=min(0.7,min(mass*0.2,confidence+0.2));
    float value=raw+(mean-raw)*blend*(0.4+2.4*min(variance,0.25));
    if((sampleNo&1u)!=0u && tag<256u)
        WF_HIST((frame&1u)*size+pixel)=(wfPack(z,0.0)&65535u)|(tag<<16u)|(uint(value*31.0+0.5)<<24u)|(age<<29u);
#else
    float variance=mean*(1.0-mean);
#ifdef WF_FLAG_SUPPORT
    // More reuse for multiple consistent spatial taps. Limit trust in
    // ambiguous reprojected samples from a different position on the light.
    float blend=previousX==0.0 ? min(0.74,mass*0.24) : min(0.40,mass*0.20);
#ifdef WF_FLAG_BALANCE
    // Restrict stale visibility when the projected footprint moves;
    // retain spatial support on stationary surfaces.
    if(previousX!=0.0) blend*=0.35;
    else blend=min(0.8,mass*0.30);
#endif
    float value=raw+(mean-raw)*blend*(0.55+1.8*variance);
#else
    float value=raw+(mean-raw)*min(0.65,mass*0.18)*(0.35+2.6*variance);
#endif
    if((sampleNo&1u)!=0u && tag<256u)
        WF_HIST((frame&1u)*size+pixel)=(wfPack(z,0.0)&65535u)|(tag<<16u)|(uint(value*255.0+0.5)<<24u);
#endif
    return value;
}
#endif

#ifdef WF_MOVING_SHADE
// Shadow-only opaque sliding flag, horizontal at y=1.55.
bool wfFlagHit(V o,V d,float limit,float frame) {
    if(abs(d.y)<1e-7) return false;
    float t=(1.55-o.y)/d.y;
    V p=o+t*d;
    return t>0.00002 && t<limit && abs(p.x-(frame-5.0)*0.09)<0.19 && abs(p.z)<0.32;
}
#endif
