// Separate diffuse indirect history. Same two ping-pong planes as liveResolve.
// RGB each contain two FP16 values, count is packed numerically. No additional UAV.
#ifdef LIVE_GLSL
#define LS
#define GI_PACK(d,i) uintBitsToFloat(packHalf2x16(vec2(d,i)))
#define GI_READ(x) unpackHalf2x16(floatBitsToUint(x))
#else
#define LS static
#define GI_PACK(d,i) asfloat(f32tof16(d)|(f32tof16(i)<<16))
#define GI_READ(x) float2(f16tof32(asuint(x)&65535u),f16tof32(asuint(x)>>16))
#endif
LS bool liveSplit=false,liveHeld=false;
LS L3 liveDirect=L3(0.0,0.0,0.0);
LS L3 lastDirect=L3(0.0,0.0,0.0),lastIndirect=L3(0.0,0.0,0.0);
LS float directN=0.0,indirectN=0.0;

#ifdef RT_MOTION_GI
#if defined(RT_LEAN_MOTION) && !defined(LIVE_GLSL)
LS L4 giPriorGuide,giPriorValue;
#endif
LS uint giMotionpriorPixel=0u;
LS float giMotionpriorDepth=0.0;
LS bool giMotionpriorValid=false;
#endif
bool beginIndirect(uint index,uint width,uint height,uint frame,L3 direct,L4 guide,
                    L3 origin,L3 front,L3 axisX,L3 axisY,float scale) {
    liveSplit=true;
    liveDirect=direct;
    if(frame==0u || guide.w<=0.0) return false;
    uint area=width*height,src=(1u-(frame&1u))*(2u*area+4u);
    L3 delta=origin-LIVE_GET(src+2u*area).xyz;
    L3 pf=LIVE_GET(src+2u*area+1u).xyz;
    L3 px=LIVE_GET(src+2u*area+2u).xyz;
    L3 py=LIVE_GET(src+2u*area+3u).xyz;
    bool moving=dot(delta,delta)>0.0 || dot(front-pf,front-pf)>0.0 ||
                dot(axisX-px,axisX-px)>0.0;
    L2 dim=L2(float(width),float(height));
    L2 q=L2(float(index%width)+0.5,float(index/width)+0.5);
#ifdef RT_MOTION_GI
    L2 center=q;
#endif
    float z=guide.w;
    if(moving) {
        L2 xy=(q-0.5*dim)*(2.0*scale/dim.x);
        L3 wp=delta+z*(front+axisX*xy.x-axisY*xy.y);
        z=dot(wp,pf);
        if(z<=0.0) return false;
        q=0.5*dim+L2(dot(wp,px),-dot(wp,py))*(0.5*dim.x/(scale*z));
    }
    if(!(q.x>=0.0 && q.y>=0.0 && q.x<dim.x && q.y<dim.y)) return false;
    uint k=src+uint(q.y)*width+uint(q.x);
    L4 g=LIVE_GET(k+area);
    if(abs(g.w-z)>max(0.0005,0.015*z) || dot(g.xyz,guide.xyz)<0.90) return false;
#ifdef RT_CACHE_PLANE
    // Compare actual previous pixel center and reprojected point in the
    // previous pose. Tangential motion on a sloping plane should not count
    // as a depth discontinuity. This rejects, but cannot prove visibility.
    if(moving) {
        float pixelWidth=2.0*scale/dim.x;
        L2 prevCenter=floor(q)+0.5;
        L2 offset=(prevCenter-0.5*dim)*pixelWidth;
        L3 residual=(g.w-z)*(pf+offset.x*px-offset.y*py)
                    +(z*pixelWidth)*((prevCenter.x-q.x)*px-(prevCenter.y-q.y)*py);
        float allowance=.5*z*pixelWidth;
#if !defined(LIVE_GLSL) && !defined(RT_MATCHED_CENTER)
        // The DXR poses use independent film jitter. Both hit positions
        // can move by half a pixel along each camera axis. The previous
        // depth and the current depth are in their own camera frames.
        allowance+=.5*pixelWidth*(g.w*(abs(dot(g.xyz,px))+abs(dot(g.xyz,py)))+
                                guide.w*(abs(dot(g.xyz,axisX))+abs(dot(g.xyz,axisY))));
#endif
        if(abs(dot(residual,g.xyz))>max(.0002,allowance)) return false;
    }
#endif
    L4 v=LIVE_GET(k);
    if(v.w>=0.0) return false; // non-diffuse history
    directN=floor(-v.w/512.0);
    indirectN=-v.w-directN*512.0;
#ifdef RT_MOTION_GI
    // The low nine bits store an eight-bit count and a hold flag.
    // A reprojected point must get a fresh sample after one skipped update.
    bool stale=indirectN>=256.0;
    if(stale) indirectN-=256.0;
#if defined(RT_LEAN_MOTION) && !defined(LIVE_GLSL)
    giPriorGuide=g;
    giPriorValue=v;
#endif
    giMotionpriorPixel=k-src;
    giMotionpriorDepth=z;
    giMotionpriorValid=true;
    bool close=dot(q-center,q-center)<64.0 && dot(g.xyz,guide.xyz)>0.99 &&
               abs(g.w-z)<=max(0.0002,0.003*z);
#endif
    L2 r=GI_READ(v.x),b=GI_READ(v.z),green=GI_READ(v.y);
    lastDirect=L3(r.x,green.x,b.x);
    lastIndirect=L3(r.y,green.y,b.y);
    directN=min(directN,moving?7.0:254.0);
    indirectN=min(indirectN,moving?7.0:254.0);
    // Adjacent pixels in a wave take the same expensive branch. Rebuild
    // after disocclusion before allowing reuse. Only the legacy mode always refreshes GI during motion.
    uint phase=((index%width)/8u+(index/width)/8u+frame)&1u;
#ifdef RT_MOTION_GI
    liveHeld=!stale && close && phase==0u && indirectN>=6.0;
#else
    liveHeld=!moving && phase==0u && indirectN>=6.0 &&
             abs(g.w-z)<=max(0.0002,0.005*z) && dot(g.xyz,guide.xyz)>0.985;
#endif
    return liveHeld;
}

// Limit only unusually bright positive innovations on diffuse GI. Hue is
// preserved. No direct light, emitters, glossy or glass paths are clipped.
L3 resolveIndirect(uint index,uint area,uint width,uint dst,L3 color,L4 guide) {
    L3 d=lastDirect+(liveDirect-lastDirect)/(directN+1.0);
    L3 i=lastIndirect;
    if(!liveHeld) {
        L3 sampleGI=max(color-liveDirect,L3(0.0,0.0,0.0));
        if(indirectN>=3.0) {
            L3 y=L3(0.2126,0.7152,0.0722);
            float limit=1.5+24.0*dot(lastIndirect,y)+4.0*dot(d,y);
            sampleGI*=min(1.0,limit/max(1e-8,dot(sampleGI,y)));
        }
        indirectN+=1.0;
        i+=(sampleGI-i)/indirectN;
    }
    d=clamp(d,0.0,65504.0);
    i=clamp(i,0.0,65504.0);
    float storedCount=indirectN;
#ifdef RT_MOTION_GI
    if(liveHeld) storedCount+=256.0;
#endif
    LIVE_SET(dst+index,L4(GI_PACK(d.x,i.x),GI_PACK(d.y,i.y),GI_PACK(d.z,i.z),
                          -((directN+1.0)*512.0+storedCount)));
    LIVE_SET(dst+area+index,guide);
    // Filter only the displayed estimate. Keeping the raw history prevents
    // cumulative blur. Previous-frame neighbors are read-only at this point.
#ifdef RT_MOTION_GI
    if(giMotionpriorValid && directN>=2.0) {
        // Neighbors must be addressed in the previous pose, including depth.
        index=giMotionpriorPixel;
        guide.w=giMotionpriorDepth;
#else
    if(directN>7.0) {
#endif
        L3 sum=i;
        float mass=1.0;
        uint x=index%width,y=index/width;
        uint src=2u*area+4u-dst;
#if defined(RT_LEAN_MOTION) && !defined(LIVE_GLSL)
        // Share the two records loaded by beginIndirect only for an exact
        // address match. Do not assume the wave follows screen coordinates.
        uint lane=WaveGetLaneIndex();
        uint4 activeMask=WaveActiveBallot(true);
#endif
        for(uint j=0u;j<4u;j++) {
#if defined(RT_LEAN_MOTION) && !defined(LIVE_GLSL)
            uint step=j<2u?1u:8u;
            uint peer=(j&1u)==0u?lane-step:lane+step;
            peer=peer<WaveGetLaneCount()?peer:lane;
            if((activeMask[peer>>5u] & (1u<<(peer&31u)))==0u) peer=lane;
            uint peerIndex=WaveReadLaneAt(index,peer);
            L4 peerGuide=WaveReadLaneAt(giPriorGuide,peer);
            L4 peerValue=WaveReadLaneAt(giPriorValue,peer);
#endif
            if((j==0u && x==0u) || (j==1u && x+1u>=width) ||
               (j==2u && y==0u) || (j==3u && y+1u>=area/width)) continue;
            uint neighbor=src+index;
            if(j==0u) neighbor--; else if(j==1u) neighbor++;
            else if(j==2u) neighbor-=width; else neighbor+=width;
#if defined(RT_LEAN_MOTION) && !defined(LIVE_GLSL)
            L4 other=peerGuide;
            [branch] if(src+peerIndex!=neighbor) other=LIVE_GET(neighbor+area);
#else
            L4 other=LIVE_GET(neighbor+area);
#endif
            if(abs(other.w-guide.w)>max(0.0001,0.004*guide.w) ||
               dot(other.xyz,guide.xyz)<0.99) continue;
#if defined(RT_LEAN_MOTION) && !defined(LIVE_GLSL)
            L4 pair=peerValue;
            [branch] if(src+peerIndex!=neighbor) pair=LIVE_GET(neighbor);
#else
            L4 pair=LIVE_GET(neighbor);
#endif
            if(pair.w>=0.0) continue;
            L2 red=GI_READ(pair.x),green=GI_READ(pair.y),blue=GI_READ(pair.z);
            L3 diff=d-L3(red.x,green.x,blue.x);
            float weight=0.75/(1.0+8.0*dot(diff,diff)/(0.01+dot(d,d)));
            sum+=weight*L3(red.y,green.y,blue.y);
            mass+=weight;
        }
#ifdef RT_MOTION_GI
        // Reduce isolated bright GI only when multiple compatible neighbors
        // agree. Keep modifications out of accumulated samples.
        if(mass>2.25) {
            L3 luma=L3(0.2126,0.7152,0.0722);
            float cap=0.35+5.0*dot(sum-i,luma)/(mass-1.0);
            sum-=i*(1.0-min(1.0,cap/max(1e-8,dot(i,luma))));
        }
#endif
        i=sum/mass;
    }
#ifdef RT_CACHE_AUDIT
    return L3(1.0,giMotionpriorValid ? 1.0 : 0.0,liveHeld ? 1.0 : 0.0);
#else
    return d+i;
#endif
}
#undef GI_READ
#undef GI_PACK
#undef LS
