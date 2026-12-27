// Bilinear point draw from the base normal map. The encoded expectation is
// the software bilinear value; normalization and BSDF evaluation are nonlinear.
float3 sampleStochasticNormal(float2 uv,inout uint rng) {
    uint width,height;
    normalTexture.GetDimensions(width,height);
    float2 position=frac(uv)*float2(width,height)-0.5;
    int2 base=(int2)floor(position);
    float2 f=position-float2(base);
    float x=random(rng),y=random(rng);
    int2 pixel=base+int2(x<f.x ? 1 : 0,y<f.y ? 1 : 0);
    pixel=(pixel%int2(width,height)+int2(width,height))%int2(width,height);
    return normalTexture.Load(int3(pixel,0)).rgb;
}
float3 sampleStochasticNormalShared(float2 uv,float2 sample) {
    uint width,height;
    normalTexture.GetDimensions(width,height);
    float2 position=frac(uv)*float2(width,height)-0.5;
    int2 base=(int2)floor(position);
    float2 f=position-float2(base);
    int2 pixel=base+int2(sample.x<f.x ? 1 : 0,sample.y<f.y ? 1 : 0);
    pixel=(pixel%int2(width,height)+int2(width,height))%int2(width,height);
    return normalTexture.Load(int3(pixel,0)).rgb;
}
