// Compile with -spirv -T cs_6_0 -E main -DK=1,4,8,16
[[vk::binding(0,0)]] RWStructuredBuffer<uint> data;
struct Params { uint rays, faces, dest; };
[[vk::push_constant]] ConstantBuffer<Params> p;
float3 read3(uint i) { return asfloat(uint3(data[i],data[i+1],data[i+2])); }
bool lessHit(uint2 a,uint2 b) { return a.x<b.x || (a.x==b.x && a.y<b.y); }

[numthreads(64,1,1)]
void main(uint3 tid:SV_DispatchThreadID) {
    uint r=tid.x;
    if(r>=p.rays) return;
    float3 o=read3(r*6),d=read3(r*6+3);
    uint outIdx=p.dest+r, n=0;
    uint2 cursor=0;
    for(uint pass=0;pass<=64;++pass) {
        uint2 hits[K];
        uint count=0;
        bool more=false;
        float farT=3.4e38;
        for(uint i=p.rays*6;i<p.faces;) {
            float3 lo=read3(i),hi=read3(i+3);
            float t0=1e-6,t1=farT;
            [unroll] for(int axis=0;axis<3;++axis) {
                if(d[axis]==0) {
                    if(o[axis]<lo[axis] || o[axis]>hi[axis]) t1=-1;
                } else {
                    float a=(lo[axis]-o[axis])/d[axis],b=(hi[axis]-o[axis])/d[axis];
                    t0=max(t0,min(a,b)); t1=min(t1,max(a,b));
                }
            }
            if(t0>t1) { i=data[i+6]; continue; }
            uint start=data[i+7],end=data[i+8];
            i+=9;
            for(uint j=start;j<end;++j) {
                uint f=p.faces+j*11;
                float3 v=read3(f+6),u=read3(f+3),s=o-read3(f);
                float3 h=cross(d,v),q=cross(s,u);
                float det=dot(u,h);
                if(det==0) continue;
                float x=dot(s,h)/det,y=dot(d,q)/det;
                precise float t=dot(v,q)/det;
                if(x<0 || y<0 || max(x,y)>1 || (data[f+10]!=0 && x+y>1) ||
                   !(t>=1e-6 && t<=farT)) continue;
                uint2 e=uint2(asuint(t),data[f+9]);
                if(!lessHit(cursor,e)) continue;
                if(count==K) {
                    more=true;
                    if(!lessHit(e,hits[K-1])) continue;
                    count--;
                }
                uint pos=count++;
                while(pos>0) {
                    if(!lessHit(e,hits[pos-1])) break;
                    hits[pos]=hits[pos-1]; pos--;
                }
                hits[pos]=e;
#if K==1
                farT=t;
#endif
            }
        }
        if(n+count>64) break;
        for(uint k=0;k<count;++k) {
            cursor=hits[k];
            data[outIdx+(1+2*n)*p.rays]=cursor.x;
            data[outIdx+(2+2*n)*p.rays]=cursor.y;
            n++;
        }
        if(!more && (K>1 || count==0)) { data[outIdx]=n; return; }
    }
    data[outIdx]=0xffffffff;
}
