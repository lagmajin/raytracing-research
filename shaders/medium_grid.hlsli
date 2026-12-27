// Header: box min, box max, extinction, albedo, HG g, mode (-1 homogeneous, 0 flat, 1 hierarchical).
// Followed by 33^3 density nodes and six occupancy levels (x fastest).
StructuredBuffer<float> volume : register(t5);
float gridSample(float3 local, uint base) {
    float3 p=saturate(local);
    float a=lerp(volume[base],volume[base+1],p.x);
    float b=lerp(volume[base+33],volume[base+34],p.x);
    float c=lerp(volume[base+1089],volume[base+1090],p.x);
    float e=lerp(volume[base+1122],volume[base+1123],p.x);
    return lerp(lerp(a,b,p.y),lerp(c,e,p.y),p.z);
}
float gridArea(float3 start,float3 velocity,uint base,float len) {
    float3 span=velocity*len;
    return .5*len*(gridSample(start+span*.2113248654,base)+gridSample(start+span*.7886751346,base));
}
// Unit ray, distance in world units. For shadow queries use a target above all optical depths.
float walkGrid(float3 o,float3 d,float limit,float target,out float collision) {
    collision=limit;
    float3 lo=float3(volume[0],volume[1],volume[2]), hi=float3(volume[3],volume[4],volume[5]);
    float t=0,endT=limit;
    [unroll] for(int j=0;j<3;j++) {
        if(d[j]==0) {
            if(o[j]<lo[j] || o[j]>hi[j]) return 0;
        } else {
            float a=(lo[j]-o[j])/d[j], b=(hi[j]-o[j])/d[j];
            t=max(t,min(a,b)); endT=min(endT,max(a,b));
        }
    }
    if(t>=endT) return 0;
    // The homogeneous buffer ends at the header. No density lookup or DDA.
#ifndef RT_HOMOGENEOUS_ONLY
    if(volume[9]<0)
#endif
    {
        if(target<endT-t) collision=t+target;
        return min(target,endT-t);
    }
#ifndef RT_HOMOGENEOUS_ONLY
    float3 scale=32/(hi-lo), origin=(o-lo)*scale, velocity=d*scale;
    float3 inv=1/velocity;
    float total=0;
    [loop] for(int step=0;step<100 && t<endT;step++) {
        int3 cell=clamp(int3(floor(origin+t*velocity)),0,31);
        [unroll] for(int axis=0;axis<3;axis++) {
            if(velocity[axis]>0 && cell[axis]<31 && (cell[axis]+1-origin[axis])*inv[axis]<=t) cell[axis]++;
            if(velocity[axis]<0 && cell[axis]>0 && (cell[axis]-origin[axis])*inv[axis]<=t) cell[axis]--;
        }
        int block=0;
        if(volume[9]>0) {
            int offset=10+35937;
            [loop] for(int l=0;l<6;l++) {
                int3 c=cell>>l;
                int side=32u>>l;
                if(volume[offset+c.x+side*(c.y+side*c.z)]>0) break;
                block=1u<<l;
                offset+=side*side*side;
            }
        }
        int size=max(1,block);
        float stop=endT;
        [unroll] for(int axis=0;axis<3;axis++) {
            int plane=(cell[axis]/size+int(velocity[axis]>0))*size;
            if(velocity[axis]!=0 && plane>0 && plane<32) stop=min(stop,(plane-origin[axis])*inv[axis]);
        }
        if(stop<=t) { InterlockedAdd(counters[5],1); return total; }
        if(!block) {
            uint base=10+cell.x+33*(cell.y+33*cell.z);
            float3 start=origin+t*velocity-cell;
            float area=gridArea(start,velocity,base,stop-t);
            if(area>0 && total+area>=target) {
                float left=0,right=stop-t;
                [loop] for(int iter=0;iter<18;iter++) {
                    float mid=.5*(left+right);
                    if(total+gridArea(start,velocity,base,mid)<target) left=mid;
                    else right=mid;
                }
                collision=t+.5*(left+right);
                return target;
            }
            total+=area;
        }
        t=stop;
    }
    if(t<endT) InterlockedAdd(counters[5],1);
    return total;
#endif
}
float attenuation(float3 o,float3 d,float limit) {
    float unused;
    return exp(-volume[6]*walkGrid(o,d,limit,3.4e38,unused));
}
float hg(float c) {
    float g=volume[8],v=max(1e-10,1+g*g-2*g*clamp(c,-1,1));
    return (1-g*g)/(4*PI*v*sqrt(v));
}
float3 scatterHG(float3 d,inout uint rng) {
    float u=random(rng),g=volume[8],c=2*u-1;
    if(abs(g)>=.0001) {
        float v=(1-g*g)/(1-g+2*g*u);
        c=clamp((1+g*g-v*v)/(2*g),-1,1);
    }
    float phi=2*PI*random(rng);
    float3 tangent=normalize(cross(abs(d.z)<.9?float3(0,0,1):float3(0,1,0),d));
    return normalize(c*d+sqrt(max(0,1-c*c))*(tangent*cos(phi)+cross(d,tangent)*sin(phi)));
}
float3 volumeDirect(float3 p,float3 d,inout uint rng,inout uint4 counts) {
    if(!control.w) return 0;
    uint qi=lights[min(uint(random(rng)*control.w),control.w-1)];
    Quad q=quads[qi];
    float a=random(rng),b=random(rng);
    float3 delta=sampleEmitter(q,a,b)-p;
    float dist=length(delta);
    if(dist<=2e-5) return 0;
    float3 wi=delta/dist;
    float pdf=lightPdf(qi,p,p+delta,normalize(cross(q.u,q.v)),float3(0,0,0));
    if(pdf<=0) return 0;
    ++counts.x;
    if(intersect(p,wi,1e-6,dist-2e-5,true).found) return 0;
    float phase=hg(dot(d,wi));
    return emitterRadiance(q,-wi)*(phase*powerWeight(pdf,phase)/pdf)*attenuation(p,wi,dist);
}

// Visibility uses the displaced ray. Recover the physical distance only if
// the original ray reaches the same finite face (never extend across edges).
float absorptionSegment(float3 o,float3 d,float3 vertex,Hit h,float limit) {
    if(!h.found) return attenuation(vertex,d,limit);
    if(h.quadIndex!=0xffffffffu) {
        Quad q=quads[h.quadIndex];
        float3 n=cross(q.u,q.v);
        float denom=dot(n,d), area2=dot(n,n);
        if(denom!=0 && area2>0) {
            float t=dot(n,q.p-vertex)/denom;
            float3 r=vertex+t*d-q.p;
            float a=dot(cross(r,q.v),n)/area2;
            float b=dot(cross(q.u,r),n)/area2;
            if(t>1e-6 && a>=0 && b>=0 && a<=1 && b<=1 && (!triangleEmitter(q) || a+b<=1))
                return attenuation(vertex,d,t);
        }
    }
    return attenuation(o,d,limit);
}
