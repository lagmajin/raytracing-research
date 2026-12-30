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
#undef NL2
#undef NL3
#undef NL_HASH
