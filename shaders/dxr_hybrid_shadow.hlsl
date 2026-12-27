RaytracingAccelerationStructure sceneAS : register(t0);
Texture2D<float4> gPosition : register(t1);
Texture2D<float4> gNormal : register(t2);
Texture2D<uint> gPrimitive : register(t3);
Texture2D<uint> gMaterial : register(t4);

struct TriangleInfo {
    uint4 ids; // source primitive, source material, unused, unused
    float4 normal;
    float4 a;
    float4 b;
    float4 c;
    uint4 neighbors; // triangles across edges opposite a, b, c
};
StructuredBuffer<TriangleInfo> triangles : register(t5);

struct MaterialData {
    float4 color;
    uint kind;
    uint3 pad;
};
StructuredBuffer<MaterialData> materials : register(t6);

struct LightData {
    float4 positionArea;
    float4 normal;
    float4 emission;
    uint4 ids; // primitive, material, unused, unused
};
StructuredBuffer<LightData> lights : register(t7);

struct ShadowRecord {
    uint lightPrimitive;
    uint sourcePrimitive;
    uint visible;
    uint blockerPrimitive;
    float blockerT;
    uint3 pad;
};

RWTexture2D<float4> outputImage : register(u0);
RWStructuredBuffer<ShadowRecord> outputVisibility : register(u1);

cbuffer Parameters : register(b0) {
    float4 eye;
    float4 forward;
    float4 right;
    float4 up;
    float4 projection; // tan(horizontal FOV/2), aspect, width, height
    uint4 meta; // light count, width, height, mode bits: full-primary, offset-origin, no-visibility
};

bool intersectTriangle(TriangleInfo tri,float3 ray,out float t,out float3 barycentrics) {
    float3 a=tri.a.xyz;
    float3 e0=tri.b.xyz-a;
    float3 e1=tri.c.xyz-a;
    float3 n=cross(e0,e1);
    float nLength=length(n);
    if(!(nLength>1.0e-12)) { t=0; barycentrics=0; return false; }
    n/=nLength;
    float denominator=dot(ray,n);
    if(abs(denominator)<1.0e-8) { t=0; barycentrics=0; return false; }
    t=dot(a-eye.xyz,n)/denominator;
    if(!(t>1.0e-6)) { barycentrics=0; return false; }
    float3 offset=eye.xyz+ray*t-a;
    float d00=dot(e0,e0),d01=dot(e0,e1),d11=dot(e1,e1);
    float d20=dot(offset,e0),d21=dot(offset,e1);
    float determinant=d00*d11-d01*d01;
    if(!(abs(determinant)>1.0e-20)) { barycentrics=0; return false; }
    float bary1=(d11*d20-d01*d21)/determinant;
    float bary2=(d00*d21-d01*d20)/determinant;
    barycentrics=float3(1.0-bary1-bary2,bary1,bary2);
    return all(barycentrics>=float3(-2.0e-6,-2.0e-6,-2.0e-6));
}

bool tracePrimary(uint2 pixel,out uint sourcePrimitive,out uint materialId,out float3 position,out float3 normal) {
    sourcePrimitive=0xffffffffu; materialId=0; position=0; normal=0;
    float2 ndc=float2(2.0*(float(pixel.x)+0.5)/projection.z-1.0,
                      1.0-2.0*(float(pixel.y)+0.5)/projection.w);
    float3 primaryRay=normalize(forward.xyz+right.xyz*(ndc.x*projection.x)
                              +up.xyz*(ndc.y*projection.x/projection.y));
    RayDesc primaryDesc; primaryDesc.Origin=eye.xyz; primaryDesc.Direction=primaryRay;
    primaryDesc.TMin=1.0e-6; primaryDesc.TMax=1.0e30;
    RayQuery<RAY_FLAG_NONE> primary;
    primary.TraceRayInline(sceneAS,RAY_FLAG_NONE,0xff,primaryDesc);
    while(primary.Proceed()) {
        if(primary.CandidateType()==CANDIDATE_NON_OPAQUE_TRIANGLE)
            primary.CommitNonOpaqueTriangleHit();
    }
    if(primary.CommittedStatus()!=COMMITTED_TRIANGLE_HIT) return false;
    uint selectedTriangle=primary.CommittedPrimitiveIndex();
    TriangleInfo info=triangles[selectedTriangle];
    float primaryT=primary.CommittedRayT();
    for(uint edge=0;edge<3;edge++) {
        uint neighbor=info.neighbors[edge];
        if(neighbor==0xffffffffu) continue;
        TriangleInfo candidate=triangles[neighbor];
        float candidateT; float3 barycentrics;
        if(!intersectTriangle(candidate,primaryRay,candidateT,barycentrics)) continue;
        float tieTolerance=4.0*1.1920928955078125e-7*max(1.0,max(abs(primaryT),abs(candidateT)));
        if(abs(candidateT-primaryT)<=tieTolerance && candidate.ids.x>info.ids.x) {
            selectedTriangle=neighbor;
            info=candidate;
            primaryT=candidateT;
        }
    }
    sourcePrimitive=info.ids.x;
    materialId=info.ids.y+1u;
    position=eye.xyz+primaryRay*primaryT;
    normal=normalize(info.normal.xyz);
    return true;
}

[numthreads(8,8,1)]
void main(uint3 dispatchId : SV_DispatchThreadID) {
    uint2 pixel=dispatchId.xy;
    if(pixel.x>=meta.y || pixel.y>=meta.z) return;
    uint pixelIndex=pixel.y*meta.y+pixel.x;
    if((meta.w&4u)==0u) {
        for(uint lightIndex=0;lightIndex<meta.x;lightIndex++) {
            ShadowRecord emptyRecord;
            emptyRecord.lightPrimitive=lights[lightIndex].ids.x;
            emptyRecord.sourcePrimitive=0xffffffffu;
            emptyRecord.visible=0u;
            emptyRecord.blockerPrimitive=0xffffffffu;
            emptyRecord.blockerT=0.0;
            emptyRecord.pad=0u;
            outputVisibility[lightIndex*meta.y*meta.z+pixelIndex]=emptyRecord;
        }
    }

    uint sourcePrimitive=0xffffffffu,materialId=0;
    float3 position=0,normal=0;
    if((meta.w&1u)!=0) {
        if(!tracePrimary(pixel,sourcePrimitive,materialId,position,normal)) {
            outputImage[pixel]=float4(0,0,0,1);
            return;
        }
    } else {
        float4 rasterPosition=gPosition.Load(int3(pixel,0));
        if(rasterPosition.w==0.0) {
            outputImage[pixel]=float4(0,0,0,1);
            return;
        }
        uint encodedSourcePrimitive=gPrimitive.Load(int3(pixel,0));
        sourcePrimitive=encodedSourcePrimitive==0 ? 0xffffffffu : encodedSourcePrimitive-1u;
        materialId=gMaterial.Load(int3(pixel,0));
        position=rasterPosition.xyz;
        normal=normalize(gNormal.Load(int3(pixel,0)).xyz);
        if(rasterPosition.w>1.5 && !tracePrimary(pixel,sourcePrimitive,materialId,position,normal)) {
            outputImage[pixel]=float4(0,0,0,1);
            return;
        }
    }
    if(materialId==0) {
        outputImage[pixel]=float4(0,0,0,1);
        return;
    }
    MaterialData material=materials[materialId-1];
    if(material.kind==3) {
        outputImage[pixel]=float4(material.color.rgb,1);
        return;
    }
    if(material.kind==5) {
        outputImage[pixel]=float4(material.color.rgb,1);
        return;
    }

    float3 result=0;
    bool offsetOriginSegment=(meta.w&2u)!=0;
    bool recordVisibility=(meta.w&4u)==0u;
    for(uint lightIndex=0;lightIndex<meta.x;lightIndex++) {
        LightData light=lights[lightIndex];
        float3 delta=light.positionArea.xyz-position;
        float distanceToLight=length(delta);
        if(!(distanceToLight>1.0e-7)) continue;
        float3 wi=delta/distanceToLight;
        float cosineSurface=max(0.0,dot(normal,wi));
        float cosineLight=max(0.0,dot(light.normal.xyz,-wi));
        if(cosineSurface==0.0 || cosineLight==0.0) continue;

        float selfTolerance=1.0e-5;
        float3 shadowOrigin=position+normal*1.0e-7;
        float3 shadowDelta=offsetOriginSegment ? light.positionArea.xyz-shadowOrigin : delta;
        float shadowDistance=length(shadowDelta);
        float3 shadowDirection=offsetOriginSegment ? shadowDelta/shadowDistance : wi;
        float endpointTolerance=max(1.0e-5,shadowDistance*1.0e-6);
        RayDesc shadowDesc; shadowDesc.Origin=shadowOrigin; shadowDesc.Direction=shadowDirection;
        shadowDesc.TMin=1.0e-7; shadowDesc.TMax=shadowDistance-2.0e-7;
        RayQuery<RAY_FLAG_NONE> shadow;
        shadow.TraceRayInline(sceneAS,RAY_FLAG_NONE,0xff,shadowDesc);
        uint blockerPrimitive=0xffffffffu;
        float blockerT=1.0e30;
        while(shadow.Proceed()) {
            if(shadow.CandidateType()!=CANDIDATE_NON_OPAQUE_TRIANGLE) continue;
            uint triangleId=shadow.CandidatePrimitiveIndex();
            TriangleInfo info=triangles[triangleId];
            float t=shadow.CandidateTriangleRayT();
            bool sourceSelf=info.ids.x==sourcePrimitive && t<selfTolerance;
            bool sampledEmitter=info.ids.x==light.ids.x && shadowDistance-t<=endpointTolerance;
            if(!sourceSelf && !sampledEmitter) {
                shadow.CommitNonOpaqueTriangleHit();
                if(t<blockerT) { blockerT=t; blockerPrimitive=info.ids.x; }
            }
        }
        bool visible=shadow.CommittedStatus()!=COMMITTED_TRIANGLE_HIT;
        if(recordVisibility) {
            ShadowRecord record;
            record.lightPrimitive=light.ids.x;
            record.sourcePrimitive=sourcePrimitive;
            record.visible=visible?1u:2u;
            record.blockerPrimitive=visible?0xffffffffu:blockerPrimitive;
            record.blockerT=visible?0.0:blockerT;
            record.pad=0u;
            outputVisibility[lightIndex*meta.y*meta.z+pixelIndex]=record;
        }
        if(visible) result+=material.color.rgb*light.emission.rgb
              *(cosineSurface*cosineLight*light.positionArea.w
                /(3.14159265358979323846*distanceToLight*distanceToLight));
    }
    outputImage[pixel]=float4(result,1.0);
}
