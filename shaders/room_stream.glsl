// Each 8x8 tile reserves a single contiguous range. Keep row-major
// ordering within the tile, including partial tiles at the image border.
layout(constant_id=98) const uint streamEnabled=1u;
shared uint liveMask[2];
shared uint tileStart;
void streamSelect(ivec2 p,ivec2 dim,uint size) {
    uint lane=gl_LocalInvocationIndex, word=lane>>5u, bit=1u<<(lane&31u);
    if(lane<2u) liveMask[lane]=0u;
    barrier();
    bool keep=false;
    if(all(lessThan(p,dim))) {
        vec4 pilot=imageLoad(outputImage,p);
        float n=params.right.w;
        float scale=max(.0004,dot(pilot.rgb,pilot.rgb));
        keep=pilot.w>=0. && (scale>=2. || pilot.w>=.0025*scale*n*(n-1.));
        if(keep) atomicOr(liveMask[word],bit);
        else if(pilot.w>=0.) imageStore(outputImage,p,vec4(pilot.rgb,-1.));
    }
    barrier();
    if(lane==0u) {
        uint count=bitCount(liveMask[0])+bitCount(liveMask[1]);
        if(count!=0u) tileStart=queueReserve(size,count);
    }
    barrier();
    if(keep) {
        uint offset=bitCount(liveMask[word]&(bit-1u));
        if(word!=0u) offset+=bitCount(liveMask[0]);
        queueWrite(size,tileStart+offset,uint(p.y*dim.x+p.x));
    }
}
