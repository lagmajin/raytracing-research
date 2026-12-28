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
    L4 v=LIVE_GET(k);
    if(v.w>=0.0) return false; // non-diffuse history
    directN=floor(-v.w/512.0);
    indirectN=-v.w-directN*512.0;
    L2 r=GI_READ(v.x),b=GI_READ(v.z),green=GI_READ(v.y);
    lastDirect=L3(r.x,green.x,b.x);
    lastIndirect=L3(r.y,green.y,b.y);
    directN=min(directN,moving?7.0:254.0);
    indirectN=min(indirectN,moving?7.0:254.0);
    // Adjacent pixels in a wave take the same expensive branch. Rebuild
    // after disocclusion before allowing reuse. Motion always refreshes GI.
    uint phase=((index%width)/8u+(index/width)/8u+frame)&1u;
    liveHeld=!moving && phase==0u && indirectN>=6.0 &&
             abs(g.w-z)<=max(0.0002,0.005*z) && dot(g.xyz,guide.xyz)>0.985;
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
    LIVE_SET(dst+index,L4(GI_PACK(d.x,i.x),GI_PACK(d.y,i.y),GI_PACK(d.z,i.z),
                          -((directN+1.0)*512.0+indirectN)));
    LIVE_SET(dst+area+index,guide);
    // Filter only the displayed estimate. Keeping the raw history prevents
    // cumulative blur. Previous-frame neighbors are read-only at this point.
    if(directN>7.0) {
        L3 sum=i;
        float mass=1.0;
        uint x=index%width,y=index/width;
        uint src=2u*area+4u-dst;
        for(uint j=0u;j<4u;j++) {
            if((j==0u && x==0u) || (j==1u && x+1u>=width) ||
               (j==2u && y==0u) || (j==3u && y+1u>=area/width)) continue;
            uint neighbor=src+index;
            if(j==0u) neighbor--; else if(j==1u) neighbor++;
            else if(j==2u) neighbor-=width; else neighbor+=width;
            L4 other=LIVE_GET(neighbor+area);
            if(abs(other.w-guide.w)>max(0.0001,0.004*guide.w) ||
               dot(other.xyz,guide.xyz)<0.99) continue;
            L4 pair=LIVE_GET(neighbor);
            if(pair.w>=0.0) continue;
            L2 red=GI_READ(pair.x),green=GI_READ(pair.y),blue=GI_READ(pair.z);
            L3 diff=d-L3(red.x,green.x,blue.x);
            float weight=0.75/(1.0+8.0*dot(diff,diff)/(0.01+dot(d,d)));
            sum+=weight*L3(red.y,green.y,blue.y);
            mass+=weight;
        }
        i=sum/mass;
    }
    return d+i;
}
#undef GI_READ
#undef GI_PACK
#undef LS
