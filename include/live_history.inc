// Full-resolution history for pinhole translation. No read/write alias across frames.
// Each side holds mean/count, world normal/view depth and one camera origin.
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
L3 liveResolve(uint index,uint width,uint height,uint frame,L3 color,L4 guide,
               L3 origin,L3 front,L3 axisX,L3 axisY,float scale,bool raw) {
    uint area=width*height;
    uint span=2u*area+1u;
    uint dst=(frame&1u)*span, src=span-dst;
    if(index==0u) LIVE_SET(dst+2u*area,L4(origin,0.0));
    L2 dim=L2(float(width),float(height));
    L2 uv=L2(float(index%width)+0.5,float(index/width)+0.5);
    L4 result=L4(color,1.0);
    if(frame!=0u && !raw && guide.w>0.0) {
        L3 delta=origin-LIVE_GET(src+2u*area).xyz;
        bool moving=dot(delta,delta)>0.0;
        float z=guide.w+dot(delta,front);
        L2 q=uv;
        if(moving && z>0.0) {
            L2 shift=L2(dot(delta,axisX),-dot(delta,axisY))*(0.5*dim.x/scale);
            q=0.5*dim+((uv-0.5*dim)*guide.w+shift)/z;
        }
        if(z>0.0 && q.x>=0.0 && q.y>=0.0 && q.x<dim.x && q.y<dim.y) {
            uint prev=src+uint(q.y)*width+uint(q.x);
            L4 oldGuide=LIVE_GET(prev+area);
            if(abs(oldGuide.w-z)<=max(0.0005,z*0.015) && dot(guide.xyz,oldGuide.xyz)>0.90) {
                L4 old=LIVE_GET(prev);
                float n=min(old.w,moving ? 7.0 : 255.0);
                result=L4(old.xyz+(color-old.xyz)/(n+1.0),n+1.0);
            }
        }
    }
    LIVE_SET(dst+index,result);
    LIVE_SET(dst+area+index,guide);
    return result.xyz;
}
#undef L2
#undef L3
#undef L4
#undef LIVE_SET
#undef LIVE_GET
