// The host reuses the trace root signature for this dispatch only.
cbuffer Batch : register(b0) { uint width, height, firstPass; };
RWStructuredBuffer<float4> beauty : register(u0);
RWStructuredBuffer<double3> sumRGB : register(u1);

[numthreads(8,8,1)]
void main(uint3 id : SV_DispatchThreadID) {
    if(id.x>=width || id.y>=height) return;
    uint pixel=id.y*width+id.x;
    double3 value=double3(beauty[pixel].xyz);
    if(!firstPass) value=sumRGB[pixel]+value;
    sumRGB[pixel]=value;
}
