// Full-resolution history for pinhole poses. No read/write alias across frames.
// Each side holds mean/count, world normal/view depth and camera pose.
#ifdef LIVE_GLSL
#define L2 vec2
#define L3 vec3
#define L4 vec4
#define LIVE_GET(i) uintBitsToFloat(state[i])
#define LIVE_SET(i,v) state[i]=floatBitsToUint(v)
#else
#define L2 float2
#define L3 float3
#define L4 float4
#define LIVE_GET(i) outputImage[area+(i)]
#define LIVE_SET(i,v) outputImage[area+(i)]=(v)
#endif
#ifdef RT_LIVE_INDIRECT
#include "live_indirect.inc"
#endif
L3 liveResolve(uint index,uint width,uint height,uint frame,L3 color,L4 guide,
               L3 origin,L3 front,L3 axisX,L3 axisY,float scale,bool raw,bool relax) {
    uint area=width*height;
    uint span=2u*area+4u;
    uint dst=(frame&1u)*span, src=span-dst;
    if(relax) {
        // World-space motion is zero for static geometry. NRD uses both view matrices.
        L3 n=guide.w>0.0 ? guide.xyz : L3(0.0,0.0,1.0);
        n/=max(0.00001,abs(n.x)+abs(n.y)+abs(n.z));
        L4 enc=L4(0.5+0.5*(n.y+n.x),0.5+0.5*(n.y-n.x),n.z<0.0?0.0:1.0,0.0);
        LIVE_SET(index,L4(clamp(color,0.0,65504.0),0.0));
        LIVE_SET(area+index,enc);
        LIVE_SET(2u*area+index,L4(0.0,0.0,0.0,0.0));
        LIVE_SET(3u*area+index,L4(guide.w>0.0?guide.w:100000.0,0.0,0.0,0.0));
        return color;
    }
    if(index==0u) {
        LIVE_SET(dst+2u*area,L4(origin,0.0));
        LIVE_SET(dst+2u*area+1u,L4(front,0.0));
        LIVE_SET(dst+2u*area+2u,L4(axisX,0.0));
        LIVE_SET(dst+2u*area+3u,L4(axisY,0.0));
    }
#ifdef RT_LIVE_INDIRECT
    if(liveSplit) return resolveIndirect(index,area,width,dst,color,guide);
#endif
    L2 dim=L2(float(width),float(height));
    L2 uv=L2(float(index%width)+0.5,float(index/width)+0.5);
    L4 result=L4(color,1.0);
    if(frame!=0u && !raw && guide.w>0.0) {
        L3 delta=origin-LIVE_GET(src+2u*area).xyz;
        L3 pf=LIVE_GET(src+2u*area+1u).xyz;
        L3 px=LIVE_GET(src+2u*area+2u).xyz;
        L3 py=LIVE_GET(src+2u*area+3u).xyz;
        bool moving=dot(delta,delta)>0.0 || dot(pf-front,pf-front)>0.0;
        float z=guide.w;
        L2 q=uv;
        if(moving) {
            L2 xy=(uv-0.5*dim)*(2.0*scale/dim.x);
            L3 worldOffset=delta+guide.w*(front+axisX*xy.x-axisY*xy.y);
            z=dot(worldOffset,pf);
            if(z>0.0) q=0.5*dim+L2(dot(worldOffset,px),-dot(worldOffset,py))*(0.5*dim.x/(scale*z));
        }
        if(z>0.0 && q.x>=0.0 && q.y>=0.0 && q.x<dim.x && q.y<dim.y) {
            uint prev=src+uint(q.y)*width+uint(q.x);
            L4 oldGuide=LIVE_GET(prev+area);
            if(abs(oldGuide.w-z)<=max(0.0005,z*0.015) && dot(guide.xyz,oldGuide.xyz)>0.90) {
                L4 old=LIVE_GET(prev);
#ifdef RT_LIVE_INDIRECT
                if(old.w<0.0) old=result;
#endif
                float n=min(old.w,moving ? 7.0 : 255.0);
#ifdef RT_HAAR_HISTORY
                // Haar detail of the previous 2x2 footprint. No reads from
                // this frame's writes. Do not reject bright samples at rest.
                if(moving && width>1u && height>1u) {
                    uint x=uint(q.x),y=uint(q.y);
                    uint a=src+(y&~1u)*width+(x&~1u);
                    uint dx=min(1u,width-1u-(x&~1u));
                    uint dy=min(1u,height-1u-(y&~1u))*width;
                    L3 low=0.25*(LIVE_GET(a).xyz+LIVE_GET(a+dx).xyz+
                                 LIVE_GET(a+dy).xyz+LIVE_GET(a+dx+dy).xyz);
                    L3 luma=L3(0.2126,0.7152,0.0722);
                    float detail=abs(dot(old.xyz-low,luma));
                    float residual=abs(dot(color-old.xyz,luma));
                    float scaleY=0.01+abs(dot(low,luma));
                    if(detail>0.15*scaleY && residual>0.4*scaleY) n=min(n,2.0);
                    if(abs(oldGuide.w-z)>max(0.0005,0.005*z) &&
                       residual>0.5*scaleY) n=0.0;
                }
#endif
                result=L4(old.xyz+(color-old.xyz)/(n+1.0),n+1.0);
            }
        }
    }
    LIVE_SET(dst+index,result);
    LIVE_SET(dst+area+index,guide);
#ifdef RT_CACHE_AUDIT
    return L3(0.0,0.0,0.0);
#else
    return result.xyz;
#endif
}
#undef L2
#undef L3
#undef L4
#undef LIVE_SET
#undef LIVE_GET
