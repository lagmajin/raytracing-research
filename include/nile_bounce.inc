// Shared by the standalone Kitchen beauty shaders.
#ifdef GL_core_profile
#define NL2 vec2
#define NL3 vec3
#define NL_HASH scramble
#else
#define NL2 float2
#define NL3 float3
#define NL_HASH hash
#endif
#ifdef RT_NILE_ALL
#ifdef GL_core_profile
const uint nileColumns[60]=uint[60](
#else
static const uint nileColumns[60]={
#endif
#include "nile_columns.inc"
#ifdef GL_core_profile
);
#else
};
#endif
// Each 256-index block has a fresh translation. Recycle dimensions only
// after 15 vertices, with a different translation for every domain.
NL2 nileBounce(uint index,uint domain,uint seed) {
#ifdef RT_NILE_PAIR
    // Every packed first column is 0x80. The first two Bayer points
    // differ by exactly half a period on both axes.
#ifdef GL_core_profile
    if(index<2u)
#endif
    {
#ifdef RT_NILE_FAST
        // At each call site parity is constant. Let the compiler fold
        // the first four vertex salts without a dynamic constant load.
        uint parity=domain&1u;
        uint base=0x592f249bu+parity;
        uint salt=domain<2u ? NL_HASH(base) : domain<4u ? NL_HASH(base+2u) :
                  domain<6u ? NL_HASH(base+4u) : domain<8u ? NL_HASH(base+6u) :
                  NL_HASH(domain+0x592f249bu);
        uint bits=NL_HASH(seed^salt);
#else
        uint bits=NL_HASH(seed^NL_HASH(domain+0x592f249bu));
#endif
        uint flip=index<<22u;
        return (NL2((bits>>9u)^flip,(NL_HASH(bits^0xa0761d65u)>>9u)^flip)+0.5)/8388608.0;
    }
#endif
#if !defined(RT_NILE_PAIR) || defined(GL_core_profile)
    uint offset=2u*(domain%30u);
    uint lo=nileColumns[offset],hi=nileColumns[offset+1u];
    uint z=0u;
    for(uint j=0u;j<8u;j++)
        if((index&(1u<<j))!=0u)
            z^=((j<4u ? lo : hi)>>(8u*(j&3u)))&255u;
    uint x=0u,y=0u;
    for(uint j=0u;j<4u;j++) {
        x=(x<<1u)|((z>>(6u-2u*j))&1u);
        y=(y<<1u)|((z>>(7u-2u*j))&1u);
    }
    x^=y;
    uint shift=NL_HASH(seed^NL_HASH(domain+0x592f249bu)^NL_HASH(index>>8u));
    uint a=((shift>>9u)+(x<<19u))&0x7fffffu;
    uint b=((NL_HASH(shift^0xa0761d65u)>>9u)+(y<<19u))&0x7fffffu;
    return (NL2(a,b)+0.5)/8388608.0;
#endif
}
#endif
#ifdef RT_INDIRECT_TAIL
// Biased diagnostic. Compress only the excess above the scene-linear
// shoulder, scaling all channels equally to preserve hue.
NL3 softTail(NL3 radiance) {
    float y=dot(radiance,NL3(.2126,.7152,.0722));
    if(y<=8.0) return radiance;
    float excess=y-8.0;
    return radiance*((8.0+8.0*excess/(8.0+excess))/y);
}
#endif
#ifdef RT_LIGHT_SHOULDER
// Raise the shoulder continuously with direct illumination, preserving
// the full indirect term for strongly lit receivers.
NL3 lightShoulder(NL3 indirect,NL3 direct) {
    float peak=max(direct.x,max(direct.y,direct.z));
    if(peak>=1.0) return indirect;
    float y=dot(indirect,NL3(.2126,.7152,.0722));
    float start=8.0+8.0*max(peak,0.0);
    if(y<=start) return indirect;
    float d=y-start;
    float w=1.0-peak*peak;
    return indirect*(1.0-w*(d/y)*(d/(start+d)));
}
#endif
#undef NL2
#undef NL3
#undef NL_HASH
