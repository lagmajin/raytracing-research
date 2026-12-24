Texture2D<float> Checker : register(t0);
StructuredBuffer<double4> Camera64 : register(t1);
SamplerState LinearWrap : register(s0);
RWStructuredBuffer<float4> Output : register(u0);
cbuffer Camera : register(b0) {
    float4 Eye, Forward, Right, Up;
    float4 Lens; // width, height, tan(fov/2), horizontal pixel phase
    uint Mode, Mirror;
};

float3 direction(float2 pixel) {
    float2 d=float2(2*pixel.x/Lens.x-1,1-2*pixel.y/Lens.y);
    return normalize(Forward.xyz+Right.xyz*d.x*Lens.z+
                     Up.xyz*d.y*Lens.z*Lens.y/Lens.x);
}
bool surface(float2 pixel,out float2 uv,out float3 ray,out float distance) {
    float3 d=direction(pixel);
    uv=0; ray=d; distance=0;
    if(d.y>=-1e-8) return false;
    float t=-Eye.y/d.y;
    if(t<=0 || t>1e4) return false;
    float3 p=Eye.xyz+t*d;
    distance=t;
    if(Mirror!=0) {
        if(d.z<0 && (-3-Eye.z)/d.z<=t) return false;
        d.y=-d.y;
        if(abs(d.z)<1e-10) return false;
        float t2=(-3-p.z)/d.z;
        if(t2<=0 || t+t2>1e4) return false;
        p+=d*t2; distance=t+t2; ray=d;
        uv=float2(p.x,p.y)*.5;
    } else uv=float2(p.x,p.z)*.5;
    return true;
}
float major(float a,float b,float c) {
    return sqrt(max(0.,.5*(a+c+sqrt((a-c)*(a-c)+4*b*b))));
}
// Diagnostic path. Unnormalized directions suffice for plane intersections.
bool surface64(float2 pixel,out float2 uv) {
    double2 dxy=double2(2.*pixel.x/double(Lens.x)-1.,1.-2.*pixel.y/double(Lens.y));
    double3 d=Camera64[1].xyz+Camera64[2].xyz*dxy.x*Camera64[4].x+
              Camera64[3].xyz*dxy.y*Camera64[4].x*double(Lens.y)/double(Lens.x);
    double3 eye=Camera64[0].xyz;
    uv=0;
    if(d.y>=-1e-8) return false;
    double t=-eye.y/d.y;
    if(t<=0 || t*double(length(float3(d)))>1e4) return false;
    double3 p=eye+t*d;
    if(Mirror!=0) {
        if(d.z<0 && (-3.-eye.z)/d.z<=t) return false;
        d.y=-d.y;
        if(abs(d.z)<1e-10) return false;
        double t2=(-3.-p.z)/d.z;
        if(t2<=0 || t*double(length(float3(d)))+t2*double(length(float3(d)))>1e4) return false;
        p+=t2*d;
        uv=float2(p.x,p.y)*.5;
    } else uv=float2(p.x,p.z)*.5;
    return true;
}
[numthreads(8,8,1)]
void main(uint3 id:SV_DispatchThreadID) {
    if(id.x>=uint(Lens.x) || id.y>=uint(Lens.y)) return;
    float2 pixel=float2(id.xy)+float2(.5+Lens.w,.5);
    if(Mode==4) {
        float2 preciseUv;
        float v=surface64(pixel,preciseUv) ? Checker.SampleLevel(LinearWrap,preciseUv,0) : 0;
        Output[id.y*uint(Lens.x)+id.x]=float4(v,0,0,0);
        return;
    }
    float2 uv; float3 ray; float distance;
    float lod=0, value=0;
    if(surface(pixel,uv,ray,distance)) {
        if(Mode==1) {
            float3 normal=Mirror!=0 ? float3(0,0,1) : float3(0,1,0);
            float3 gu=float3(.5,0,0);
            float3 gv=Mirror!=0 ? float3(0,.5,0) : float3(0,0,.5);
            float nd=dot(normal,ray);
            gu-=normal*(dot(gu,ray)/nd);
            gv-=normal*(dot(gv,ray)/nd);
            float diameter=2*distance*Lens.z/Lens.x;
            lod=log2(max(1e-12,diameter*256*major(dot(gu,gu),dot(gu,gv),dot(gv,gv))));
        } else if(Mode==2) {
            float2 ux,uy; float3 rx,ry; float tx,ty;
            if(!surface(pixel+float2(1,0),ux,rx,tx) ||
               !surface(pixel+float2(0,1),uy,ry,ty)) lod=8;
            else {
                float2 a=(ux-uv)*256,b=(uy-uv)*256;
                lod=log2(max(1e-12,major(a.x*a.x+b.x*b.x,
                    a.x*a.y+b.x*b.y,a.y*a.y+b.y*b.y)));
            }
        }
        if(Mode==3) {
            float2 p=frac(uv)*256-.5, f=frac(p);
            int2 i=int2(floor(p));
            float a=Checker.Load(int3(i&255,0));
            float b=Checker.Load(int3((i+int2(1,0))&255,0));
            float c=Checker.Load(int3((i+int2(0,1))&255,0));
            float d=Checker.Load(int3((i+int2(1,1))&255,0));
            value=lerp(lerp(a,b,f.x),lerp(c,d,f.x),f.y);
        } else value=Checker.SampleLevel(LinearWrap,uv,lod);
        Output[id.y*uint(Lens.x)+id.x]=float4(value,lod,1,0);
    } else Output[id.y*uint(Lens.x)+id.x]=0;
}
