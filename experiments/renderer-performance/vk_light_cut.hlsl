[[vk::binding(0,0)]] RWStructuredBuffer<uint> b;
[numthreads(64,1,1)]
void main(uint3 tid:SV_DispatchThreadID) {
    uint i=tid.x;
    if(i>=65536) return;
    float4 w=asfloat(uint4(b[0],b[1],b[2],b[3]));
    float u=(i+.5)/65536.;
    float root=.05+.9*(w.x+w.y)/(w.x+w.y+w.z+w.w);
    bool left=u<root;
    u=left?u/root:(u-root)/(1-root);
    float2 pair=left?w.xy:w.zw;
    bool cut=min(pair.x,pair.y)>=.8*max(pair.x,pair.y);
    float p=cut?.5:(.05+.9*pair.x/(pair.x+pair.y));
    bool first=u<p;
    uint light=(left?0:2)+(first?0:1);
    float forward=(left?root:1-root)*(first?p:1-p);
    // Independently recover the path from the sampled index.
    float2 reversePair=light<2?w.xy:w.zw;
    bool reverseCut=min(reversePair.x,reversePair.y)>=.8*max(reversePair.x,reversePair.y);
    float reverseP=reverseCut?.5:(.05+.9*reversePair.x/(reversePair.x+reversePair.y));
    float inverse=(light<2?root:1-root)*((light%2)==0?reverseP:1-reverseP);
    b[4+i*4]=light;
    b[5+i*4]=asuint(forward);
    b[6+i*4]=asuint(inverse);
    b[7+i*4]=cut?1:0;
}
