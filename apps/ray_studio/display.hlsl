struct Params {
    uint sw, sh, width, height;
    uint vw, vh, pitch, batch;
    float exposure;
    uint stage, slot;
};
#ifdef __spirv__
[[vk::push_constant]]
#endif
ConstantBuffer<Params> pc : register(b0);

RWStructuredBuffer<float4> film : register(u0);
RWStructuredBuffer<uint> pixels : register(u1);

#ifdef __spirv__
#define INPUT(i) film[pc.slot*pc.sw*pc.sh+(i)]
#define MEAN(i) film[2*pc.sw*pc.sh+(i)]
#else
StructuredBuffer<float4> source : register(t0);
#define INPUT(i) source[i]
#define MEAN(i) film[i]
#endif

float3 encode(float3 rgb) {
    float3 x = max(rgb,0)*pc.exposure;
    x = x/(1+x);
    return 255*select(x<=.0031308,12.92*x,1.055*pow(x,1.0/2.4)-.055);
}
float3 at(uint2 p) {
    uint i=p.y*pc.sw+p.x;
    if(pc.batch==0xffffffff) return encode(INPUT(i).rgb);
    return encode(MEAN(i).rgb);
}
uint pack(float3 rgb) {
    uint3 v = uint3(round(rgb));
    return 0xff000000 | v.x<<16 | v.y<<8 | v.z;
}
// Match round-to-nearest-even FP32 division for normal values. A hardware
// reciprocal multiply can differ by one ULP even with precise operations.
// Progressive sessions have at most 64 batches, so the shifted 24-bit
// significand fits in uint. Powers of two need no correction.
float divideBatch(float x,uint n) {
    uint bits=asuint(x), e=(bits>>23)&255;
    if(e<=7 || e==255 || (n&(n-1))==0) return x/float(n);
    uint m=(bits&0x7fffff)|0x800000;
    uint shift=firstbithigh(n);
    if((m<<shift)<(n<<23)) shift++;
    uint scaled=m<<shift;
    uint q=scaled/n, twice=2*(scaled-q*n);
    if(twice>n || (twice==n && (q&1))) ++q;
    return asfloat((bits&0x80000000u)|(((e-shift-1)<<23)+q));
}

[numthreads(16,16,1)]
void main(uint3 id:SV_DispatchThreadID) {
    uint2 p = id.xy;
    uint2 origin = (uint2(pc.width,pc.height)-uint2(pc.vw,pc.vh))/2;
    // Full-size display fuses the running mean with the output transform.
    // Downscaling needs a complete mean before interpolating four texels.
    if(pc.stage!=2 && pc.batch!=0xffffffff && pc.batch>0 && p.x<pc.sw && p.y<pc.sh) {
        uint i=p.y*pc.sw+p.x;
        precise float3 sampleRGB=INPUT(i).rgb;
        if(pc.batch>1) {
            precise float3 prev=MEAN(i).rgb;
            precise float3 diff=sampleRGB-prev;
            sampleRGB=prev+float3(divideBatch(diff.x,pc.batch),divideBatch(diff.y,pc.batch),divideBatch(diff.z,pc.batch));
        }
        MEAN(i)=float4(sampleRGB,1);
        if(pc.stage==0) pixels[(p.y+origin.y)*pc.pitch+p.x+origin.x]=pack(encode(sampleRGB));
    }
    if(pc.stage==1 || p.x>=pc.width || p.y>=pc.height) return;
    uint2 q=p-origin;
    uint dst=p.y*pc.pitch+p.x;
    if(q.x>=pc.vw || q.y>=pc.vh) {
        pixels[dst]=0xff101419;
    } else if(pc.stage==2) {
        float2 uv=(float2(q)+0.5)*float2(pc.sw,pc.sh)/float2(pc.vw,pc.vh)-0.5;
        uint2 a=uint2(uv), b=min(a+1,uint2(pc.sw-1,pc.sh-1));
        float2 t=frac(uv);
        pixels[dst]=pack(lerp(lerp(at(a),at(uint2(b.x,a.y)),t.x),
                              lerp(at(uint2(a.x,b.y)),at(b),t.x),t.y));
    } else if(pc.batch==0 || pc.batch==0xffffffff) {
        pixels[dst]=pack(at(q));
    }
}
