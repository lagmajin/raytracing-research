// Same 8->12->3 network as path_model.inc. Pad hidden and output dimensions.
ByteAddressBuffer params : register(t0);
StructuredBuffer<float4> features : register(t1);
RWStructuredBuffer<float4> result : register(u0);
#define V float3
#include "../../include/path_model.inc"
#if COOP
#include <dx/linalg.h>
using namespace dx::linalg;
using First=Matrix<ComponentType::F16,16,8,MatrixUse::A,MatrixScope::Thread>;
using Last=Matrix<ComponentType::F16,4,16,MatrixUse::A,MatrixScope::Thread>;
#endif

[numthreads(64,1,1)]
void main(uint id:SV_DispatchThreadID) {
    float4 x=features[2*id], y=features[2*id+1];
#if COOP
    vector<half,8> f;
    [unroll] for(uint i=0;i<4;++i) { f[i]=half(x[i]); f[i+4]=half(y[i]); }
    First a=First::Load<MatrixLayout::RowMajor>(params,0,16);
    Last b=Last::Load<MatrixLayout::RowMajor>(params,256,32);
    vector<half,16> h=MultiplyAdd<half>(a,f,params.Load<vector<half,16> >(384));
    [unroll] for(uint j=0;j<16;++j) h[j]=max(0.0h,h[j]);
    half4 v=MultiplyAdd<half>(b,h,params.Load<half4>(416));
    float3 z=float3(v.xyz);
    z=exp(z-max(z.x,max(z.y,z.z)));
    result[id]=float4(z/(z.x+z.y+z.z),1);
#else
    float f[8]={x.x,x.y,x.z,x.w,y.x,y.y,y.z,y.w};
    result[id]=float4(wfModel(f),1);
#endif
}
