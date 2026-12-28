// Shared HLSL/GLSL. Two opaque, shadow-only shutters. The receiver and
// sampled emitter stay fixed during exposure in the room benchmark.
#ifdef GL_core_profile
#define MC3 vec3
#else
#define MC3 float3
#endif
struct MovingFace { MC3 a,b,c; };
MovingFace mcAt(MovingFace f,MovingFace g,float t) {
    MovingFace h;
    h.a=f.a+t*(g.a-f.a);
    h.b=f.b+t*(g.b-f.b);
    h.c=f.c+t*(g.c-f.c);
    return h;
}
float mcDet(MC3 x,MC3 y,MC3 z) { return dot(x,cross(y,z)); }
// Multilinearity gives Bernstein coefficients b0,3*b1,3*b2,b3.
// Strict positive hull only. The margin is a numerical guard, not interval arithmetic.
bool mcPositive(MC3 x,MC3 y,MC3 z,MC3 u,MC3 v,MC3 w,float s) {
    float e=0.00002*max(length(x),length(u))*max(length(y),length(v))*max(length(z),length(w))+1e-9;
    if(!(s*mcDet(x,y,z)>e && s*mcDet(u,v,w)>e)) return false;
    float b1=mcDet(u,y,z)+mcDet(x,v,z)+mcDet(x,y,w);
    float b2=mcDet(x,v,w)+mcDet(u,y,w)+mcDet(u,v,z);
    return s*b1>3.0*e && s*b2>3.0*e;
}
bool mcCovers(MC3 p,MC3 q,MC3 r,MC3 t,MovingFace f,MovingFace g) {
    MC3 x=f.b-f.a,y=f.c-f.a,u=g.b-g.a,v=g.c-g.a;
    float s=mcDet(x,y,f.a-p)>0.0?1.0:-1.0;
    return mcPositive(x,y,f.a-p,u,v,g.a-r,s) &&
           mcPositive(x,y,q-f.a,u,v,t-g.a,s) &&
           mcPositive(x,p-f.a,q-f.a,u,r-g.a,t-g.a,s) &&
           mcPositive(f.c-f.b,p-f.b,q-f.b,g.c-g.b,r-g.b,t-g.b,s) &&
           mcPositive(-y,p-f.c,q-f.c,-v,r-g.c,t-g.c,s);
}
// Reference intersection, no endpoint or coplanar hits.
bool mcHit(MC3 p,MC3 q,MovingFace h) {
    MC3 x=h.b-h.a,y=h.c-h.a,d=q-p,k=cross(d,y),o=p-h.a;
    float det=dot(x,k),s=det<0.0?-1.0:1.0;
    float a=dot(o,k)*s,b=dot(d,cross(o,x))*s,t=dot(y,cross(o,x))*s;
    return a>=0.0 && b>=0.0 && a+b<=abs(det) && t>0.0 && t<abs(det);
}
// Split the shutter into two intervals. Different triangles may certify
// adjacent pieces. Never infer visibility from failure to prove occlusion.
float mcExposure(MC3 p,MC3 q,MovingFace f,MovingFace g,MovingFace h,MovingFace k) {
    float lit=0.0;
    for(int i=0;i<2;++i) {
#ifdef RT_CAST_CERT
        float a=float(i)*0.5,b=a+0.5;
        if(mcCovers(p,q,p,q,mcAt(f,g,a),mcAt(f,g,b)) ||
           mcCovers(p,q,p,q,mcAt(h,k,a),mcAt(h,k,b))) continue;
#endif
        for(int j=0;j<16;++j) {
            float t=(float(i*16+j)+0.5)/32.0;
            if(!mcHit(p,q,mcAt(f,g,t)) && !mcHit(p,q,mcAt(h,k,t))) lit+=1.0;
        }
    }
    return lit/32.0;
}
#ifdef RT_CAST_PLANE
// Signed edge areas about the fixed piercing point. Each is quadratic
// because both endpoints move linearly in the same plane.
MC3 mcEdges(MovingFace f,MC3 x,MC3 n) {
    return MC3(mcDet(f.a-x,f.b-x,n),mcDet(f.b-x,f.c-x,n),mcDet(f.c-x,f.a-x,n));
}
int mcClass(MovingFace f,MovingFace g,MC3 x,MC3 n) {
    MC3 a=mcEdges(f,x,n),b=mcEdges(g,x,n);
    MC3 m=2.0*mcEdges(mcAt(f,g,0.5),x,n)-0.5*(a+b);
    MC3 lo=min(a,min(b,m)),hi=max(a,max(b,m));
    if(min(lo.x,min(lo.y,lo.z))>0.0005) return 1;
    if(min(hi.x,min(hi.y,hi.z))< -0.0005) return -1;
    return 0;
}
float mcPlanar(MC3 p,MC3 q,MC3 base,MC3 n,MovingFace f,MovingFace g,MovingFace h,MovingFace k) {
    float a=dot(p-base,n),b=dot(q-base,n);
    if(min(a,b)>0.0005 || max(a,b)< -0.0005) return 1.0;
    // Unresolved grazing or endpoint cases retain the reference intersections.
    if(min(abs(a),abs(b))<0.0005) return mcExposure(p,q,f,g,h,k);
    MC3 x=p+(q-p)*(a/(a-b));
    MC3 delta=abs(x-base);
    if(max(delta.x,max(delta.y,delta.z))>1.001) return 1.0;
    int first=mcClass(f,g,x,n),second=mcClass(h,k,x,-n);
    if(first==1 || second==1) return 0.0;
    if(first<0 && second<0) return 1.0;
    float count=0.0;
    for(int i=0;i<32;++i) {
        float t=(float(i)+0.5)/32.0;
        if((first<0 || !mcHit(p,q,mcAt(f,g,t))) &&
           (second<0 || !mcHit(p,q,mcAt(h,k,t)))) count+=1.0;
    }
    return count/32.0;
}
#endif
// Room fixture, located in world space in front of each window.
float movingExposure(MC3 p,MC3 q) {
    bool bath=q.x < -2.8;
    if(!bath && q.z > -3.0) return 1.0;
    MC3 base=bath?MC3(-2.68,1.4,-1.4):MC3(0.06,1.96,-2.88);
    MC3 side=bath?MC3(0.0,0.0,0.68):MC3(0.8,0.0,0.0);
    MC3 up=MC3(0.0,1.0,0.0);
    MovingFace f,g,h,k;
    f.a=base-side-up; f.b=base+0.4*side-up; f.c=base+up;
    g.a=f.a+0.35*side; g.b=f.b+0.25*side; g.c=f.c+0.28*side-0.08*up;
    h.a=base-0.35*side+up; h.b=base+side+up; h.c=base+0.15*side-up;
    k.a=h.a-0.3*side; k.b=h.b-0.22*side; k.c=h.c-0.24*side+0.05*up;
#ifdef RT_CAST_PLANE
    return mcPlanar(p,q,base,normalize(cross(side,up)),f,g,h,k);
#else
    return mcExposure(p,q,f,g,h,k);
#endif
}
#undef MC3
