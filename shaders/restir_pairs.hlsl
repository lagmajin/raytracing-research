#include "pathtrace.hlsl"

// DI only. One owner for each disjoint pair, both receivers use the
// unmodified first-pass records. Selection never looks at reservoir weights.
void resolvePair(uint pixel, SpatialRecord a, SpatialRecord b,
                 float3 crossColor, float crossTarget, float reverseTarget) {
    float incoming = b.normalTarget.w > 0 ? b.albedoSum.w*crossTarget/b.normalTarget.w : 0;
    float total = a.albedoSum.w + incoming;
    if(total<=0 || !isfinite(total)) return;
    uint rng=hash(pixel^hash(control.x^0xbb67ae85u));
    bool take=incoming>0 && (a.albedoSum.w<=0 || random(rng)*total<incoming);
    float3 replacement;
    if(take) {
        // b generated this sample with positive support at b.
        float3 p=a.pointValid.xyz, lp=b.samplePoint.xyz;
        float3 so=offsetPoint(p,a.normalTarget.xyz,normalize(lp-p)), sd=lp-so;
        float dist=length(sd);
        if(dist<=2e-5 || intersect(so,sd/dist,1e-6,dist-2e-5,true).found) crossColor=0;
        replacement=crossColor*(total/(float(a.ids.y+b.ids.y)*crossTarget));
    } else {
        if(a.normalTarget.w<=0) return;
        uint count=a.ids.y+(reverseTarget>0 ? b.ids.y : 0);
        replacement=a.direct.xyz*(total*float(a.ids.y)/(float(count)*a.albedoSum.w));
    }
    float4 old=outputImage[pixel];
    outputImage[pixel]=float4(old.xyz-a.direct.xyz+replacement,old.w);
}

bool validPair(SpatialRecord a, SpatialRecord b) {
    return a.pointValid.w>0 && compatible(a,b);
}

void pairPixels(uint p, uint q, SpatialRecord a, SpatialRecord b) {
    if(!validPair(a,b)) return;
    float ab=0,ba=0;
    float3 ca=0,cb=0;
    if(b.normalTarget.w>0) ca=spatialContribution(a,b.ids.x,b.samplePoint.xyz,ab);
    if(a.normalTarget.w>0) cb=spatialContribution(b,a.ids.x,a.samplePoint.xyz,ba);
    resolvePair(p,a,b,ca,ab,ba);
    resolvePair(q,b,a,cb,ba,ab);
}

[numthreads(8,8,1)]
void pairMain(uint3 id:SV_DispatchThreadID) {
    uint2 xy=uint2(2*id.x,id.y);
    if(xy.x+1>=dimensions.x || xy.y>=dimensions.y) return;
    uint p=xy.y*dimensions.x+xy.x;
    pairPixels(p,p+1,spatialRecords[p],spatialRecords[p+1]);
}

[numthreads(8,8,1)]
void matchMain(uint3 id:SV_DispatchThreadID) {
    uint2 xy=2*id.xy;
    if(any(xy+1>=dimensions.xy)) return;
    uint p=xy.y*dimensions.x+xy.x,q=p+dimensions.x;
    SpatialRecord a=spatialRecords[p],b=spatialRecords[p+1],c=spatialRecords[q],d=spatialRecords[q+1];
    uint h=uint(validPair(a,b))+uint(validPair(c,d));
    uint v=uint(validPair(a,c))+uint(validPair(b,d));
    if(v>h) {
        pairPixels(p,q,a,c);
        pairPixels(p+1,q+1,b,d);
    } else {
        pairPixels(p,p+1,a,b);
        pairPixels(q,q+1,c,d);
    }
}
