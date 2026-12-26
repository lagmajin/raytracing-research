// Experimental point draw from the same trilinear footprint as SampleLevel.
// The returned value estimates software trilinear interpolation in real
// arithmetic. Hardware filtering may quantize its interpolation weights.
float3 sampleStochasticAlbedo(float2 uv,uint layer,float lod,inout uint rng) {
    uint width,height,layers,levels;
    checkerTexture.GetDimensions(0,width,height,layers,levels);
    lod=clamp(lod,0.0,float(levels-1));
    uint lower=(uint)floor(lod);
    float chooseLevel=random(rng);
    uint level=min(lower+(chooseLevel<lod-float(lower) ? 1u : 0u),levels-1);
    checkerTexture.GetDimensions(level,width,height,layers,levels);
    float2 position=frac(uv)*float2(width,height)-0.5;
    int2 base=(int2)floor(position);
    float2 f=position-float2(base);
    float ux=random(rng),uy=random(rng);
    int2 pixel=base+int2(ux<f.x ? 1 : 0,uy<f.y ? 1 : 0);
    // Modulo for negative UV / the half-texel wrap at the image edge.
    pixel=(pixel%int2(width,height)+int2(width,height))%int2(width,height);
    return checkerTexture.Load(int4(pixel,int(layer),int(level))).rgb;
}
