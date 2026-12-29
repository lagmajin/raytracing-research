// Unit sphere experiment. Compile twice with TRAIN=1 and TRAIN=0.
struct Args { uint config,mode,seed; };
#ifdef __spirv__
[[vk::push_constant]] ConstantBuffer<Args> a;
[[vk::binding(0,0)]] RWStructuredBuffer<float> buf;
#else
ConstantBuffer<Args> a : register(b0);
RWStructuredBuffer<float> buf : register(u0);
#endif
static const float3 Z=float3(0,0,1);
float rnd(inout uint s) {
    s=s*747796405u+2891336453u;
    uint t=((s>>((s>>28)+4))^s)*277803737u;
    return (float(((t>>22)^t)>>9)+.5)/8388608.;
}
float3 around(float3 n,float z,inout uint s) {
    float3 x=normalize(cross(n,abs(n.z)<.99?Z:float3(1,0,0)));
    float angle=6.28318530718*rnd(s);
    return n*z+sqrt(saturate(1-z*z))*(cos(angle)*x+sin(angle)*cross(n,x));
}
float env(float3 d) {
    return .01+exp(12*(dot(d,normalize(float3(.5,0,(a.config&4)?-1:1)))-1));
}
#if TRAIN
groupshared float4 normalSum[64],incidentSum[64];
[numthreads(64,1,1)]
void main(uint3 group:SV_GroupID,uint i:SV_GroupIndex) {
    uint b=group.x,s=0x80000000u+a.seed*512+b*64+i;
    float4 ns=0,ws=0;
    for(uint j=0;j<64;++j) {
        float z=rnd(s);
        float3 n=abs(around(Z,z,s))*float3((b&1)?1:-1,(b&2)?1:-1,(b&4)?1:-1);
        float c=sqrt(rnd(s));
        float3 w=around(n,c,s);
        float L=env(w);
        ns+=float4(n,1)*L;
        ws+=float4(w,0)*L;
    }
    normalSum[i]=ns;
    incidentSum[i]=ws;
    for(uint k=32;k;k>>=1) {
        GroupMemoryBarrierWithGroupSync();
        if(i<k) {
            normalSum[i]+=normalSum[i+k];
            incidentSum[i]+=incidentSum[i+k];
        }
    }
    if(!i) {
        ns=normalSum[0];
        ws=incidentSum[0];
        float r=min(.999,length(ws.xyz)/ns.w);
        buf[b*8]=ns.w;
        buf[b*8+1]=r*(3-r*r)/(1-r*r);
        for(uint h=0;h<3;h++) {
            buf[b*8+2+h]=normalize(ns.xyz)[h];
            buf[b*8+5+h]=normalize(ws.xyz)[h];
        }
    }
}
#else
float3 guide(inout uint s) {
    if(a.mode<2) return Z;
    float total=0;
    for(uint i=0;i<8;i++) total+=buf[8*i];
    float u=rnd(s)*total;
    uint b=0;
    while(b<56 && u>=buf[b]) { u-=buf[b]; b+=8; }
    if(a.mode==2) return float3(buf[b+2],buf[b+3],buf[b+4]);
    float k=buf[b+1],v=rnd(s);
    float z=k<1e-4?2*v-1:1+log(1-v*(1-exp(-2*k)))/k;
    return around(float3(buf[b+5],buf[b+6],buf[b+7]),z,s);
}
[numthreads(64,1,1)]
void main(uint3 tid:SV_DispatchThreadID) {
    uint s=a.seed*262144+tid.x;
    float3 n=guide(s),p=Z,d=-Z;
    float sigma=(a.config&2)?3:.5,g=(a.config&1)?.7:0;
    float mix=a.mode?.75:0,dm=a.mode==4?.1:a.mode==5?0:mix;
    float nu=1.407634309,lr=log((nu+1)/(nu-1)),weight=1;
    for(uint j=0;j<4096;j++) {
        float b=dot(p,d),limit=-b+sqrt(max(0,b*b+1-dot(p,p)));
        float rate=sigma*(1-dot(n,d)/nu);
        float u=rnd(s);
        float t=-log(u)/(rnd(s)<mix?rate:sigma);
        bool escape=t>=limit;
        weight/=1-mix+mix*exp((sigma-rate)*min(t,limit))*(escape?1:rate/sigma);
        if(escape) { buf[64+tid.x]=weight*env(d); return; }
        p+=d*t;
        u=rnd(s);
        float r=(1-g*g)/(1-g+2*g*u);
        float z=g==0?2*u-1:(1+g*g-r*r)/(2*g);
        bool guided=rnd(s)<dm;
        if(guided) z=nu-(nu+1)*exp(-u*lr);
        float3 next=around(guided?n:d,z,s);
        float v=1+g*g-2*g*dot(d,next);
        float hg=(1-g*g)/(2*v*sqrt(v));
        weight*=.8*hg/((1-dm)*hg+dm/(lr*(nu-dot(n,next))));
        d=next;
    }
    buf[64+tid.x]=-1;
}
#endif
