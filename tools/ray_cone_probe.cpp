#include "rt.hpp"
#include <algorithm>
#include <cmath>
#include <iomanip>
#include <iostream>
#include <stdexcept>
#include <vector>

using namespace rt;
struct UV { double u=0,v=0; };
struct Level { int size; std::vector<double> texels; };
using Mips=std::vector<Level>;
static Mips checker(int cellSize=2) {
    Mips m;
    Level base{256,std::vector<double>(256*256)};
    for(int y=0;y<256;++y) for(int x=0;x<256;++x)
        base.texels[size_t(y)*256+x]=((x/cellSize+y/cellSize)&1)?0.9:0.1;
    m.push_back(std::move(base));
    while(m.back().size>1) {
        const Level& a=m.back();
        int n=a.size/2;
        Level b{n,std::vector<double>(size_t(n)*n)};
        for(int y=0;y<n;++y) for(int x=0;x<n;++x)
            b.texels[size_t(y)*n+x]=(a.texels[size_t(2*y)*a.size+2*x]+
                a.texels[size_t(2*y+1)*a.size+2*x]+a.texels[size_t(2*y)*a.size+2*x+1]+
                a.texels[size_t(2*y+1)*a.size+2*x+1])*0.25;
        m.push_back(std::move(b));
    }
    return m;
}
static double bilinear(const Level& m,UV uv) {
    double x=(uv.u-std::floor(uv.u))*m.size-.5, y=(uv.v-std::floor(uv.v))*m.size-.5;
    int ix=int(std::floor(x)),iy=int(std::floor(y));
    double fx=x-ix,fy=y-iy;
    auto get=[&](int a,int b) {
        a=(a%m.size+m.size)%m.size; b=(b%m.size+m.size)%m.size;
        return m.texels[size_t(b)*m.size+a];
    };
    return (1-fy)*((1-fx)*get(ix,iy)+fx*get(ix+1,iy))+
           fy*((1-fx)*get(ix,iy+1)+fx*get(ix+1,iy+1));
}
static double trilinear(const Mips& m,UV uv,double lod) {
    lod=std::clamp(lod,0.,double(m.size()-1));
    size_t a=size_t(lod),b=std::min(a+1,m.size()-1);
    return bilinear(m[a],uv)*(1-(lod-a))+bilinear(m[b],uv)*(lod-a);
}
static bool floorHit(const Ray& ray,Vec& p,double& t) {
    if(ray.d.y>=-1e-8) return false;
    t=-ray.o.y/ray.d.y;
    if(!(t>0) || t>1e4) return false;
    p=ray.o+ray.d*t;
    return true;
}
struct Surface {
    Vec p,gu,gv;
    Ray ray;
    double distance=0;
    double naiveDistance=0;
    Vec wallDe,wallDf;
};
static double major(double a,double b,double c);
static double vectorMajor(Vec a,Vec b) {
    return major(dot(a,a),dot(a,b),dot(b,b));
}
// Snell refraction with a normal facing the incident ray.
static bool refract(Vec d,Vec n,double eta,Vec& transmitted) {
    double c=-dot(n,d), k=1-eta*eta*(1-c*c);
    if(k<=0) return false;
    transmitted=d*eta+n*(eta*c-std::sqrt(k));
    return true;
}
static Vec refractDerivative(Vec d,Vec n,double eta,Vec dd,Vec dn) {
    double c=-dot(n,d), root=std::sqrt(1-eta*eta*(1-c*c));
    double dc=-dot(dn,d)-dot(n,dd);
    return dd*eta+n*((eta-eta*eta*c/root)*dc)+dn*(eta*c-root);
}
static bool glassHit(Ray ray,Surface& out) {
    // Two interfaces of a unit glass sphere, followed by a wall at z=-8.
    Vec d=ray.d;
    double b=dot(ray.o,d), disc=b*b-dot(ray.o,ray.o)+1;
    if(disc<=0) return false;
    double t=-b-std::sqrt(disc);
    if(t<=0) return false;
    Vec p=ray.o+d*t, n=unit(p), inside;
    constexpr double eta=1./1.5;
    if(!refract(d,n,eta,inside)) return false;
    double t2=-2*dot(p,inside);
    if(t2<=1e-8) return false;
    Vec p2=p+inside*t2, n2=unit(p2), exiting;
    if(!refract(inside,-n2,1/eta,exiting) || exiting.z>=-1e-8) return false;
    double t3=(-8-p2.z)/exiting.z;
    if(t3<=0 || t3>1e4) return false;
    Vec wall=p2+exiting*t3;
    Vec e=unit(cross(d,std::abs(d.z)<.9?Vec{0,0,1}:Vec{0,1,0})), f=cross(d,e);
    auto propagate=[&](Vec dd,Vec& dp2,Vec& dexit) {
        Vec dp=(dd-d*(dot(n,dd)/dot(n,d)))*t;
        Vec di=refractDerivative(d,n,eta,dd,dp);
        Vec q=dp+di*t2;
        dp2=q-inside*(dot(n2,q)/dot(n2,inside));
        dexit=refractDerivative(inside,-n2,1/eta,di,-dp2);
    };
    Vec pe,pf,re,rf;
    propagate(e,pe,re);
    propagate(f,pf,rf);
    double effectiveDistance=vectorMajor(pe,pf)+t3*vectorMajor(re,rf);
    out={wall,{.5,0,0},{0,.5,0},{p2,exiting},effectiveDistance,t+t2+t3};
    // Preserve position/direction correlation until the wall intersection.
    auto wallDerivative=[&](Vec dp,Vec dr) {
        Vec q=dp+dr*t3;
        return q-exiting*(q.z/exiting.z);
    };
    out.wallDe=wallDerivative(pe,re);
    out.wallDf=wallDerivative(pf,rf);
    return true;
}
static bool sphereHit(Ray ray,Surface& out) {
    // Unit sphere at the origin, reflected ray to the textured z=8 plane.
    double b=dot(ray.o,ray.d), c=dot(ray.o,ray.o)-1;
    double disc=b*b-c;
    if(disc<=0) return false;
    double t=-b-std::sqrt(disc);
    if(t<=0) return false;
    Vec p=ray.o+ray.d*t, n=unit(p), d=ray.d;
    double nd=dot(n,d);
    if(std::abs(nd)<1e-8) return false;
    Vec r=d-n*(2*nd);
    if(r.z<=1e-8) return false;
    double t2=(8-p.z)/r.z;
    if(t2<=0 || t2>1e4) return false;
    Vec wall=p+r*t2;

    // First-order bound for the change in reflected direction under a
    // perturbation of the incident unit direction at the fixed camera.
    Vec e=unit(cross(d,std::abs(d.z)<.9?Vec{0,0,1}:Vec{0,1,0}));
    Vec f=cross(d,e);
    auto reflectedDerivative=[&](Vec dd) {
        Vec dp=(dd-d*(dot(n,dd)/nd))*t;
        Vec dn=dp; // unit sphere, dn = dp / radius
        return dd-n*(2*(dot(dd,n)+dot(d,dn)))-dn*(2*nd);
    };
    Vec re=reflectedDerivative(e), rf=reflectedDerivative(f);
    double spread=major(dot(re,re),dot(re,rf),dot(rf,rf));
    // Sum bounds on transverse displacement and angular spread. This
    // discards their correlation and can overestimate the footprint.
    double effectiveDistance=t/std::abs(nd)+t2*spread;
    out={wall,{.5,0,0},{0,.5,0},{p,r},effectiveDistance,t+t2};
    return true;
}
static bool surfaceHit(Ray ray,bool mirror,Surface& out,bool sphere=false,bool glass=false) {
    if(glass) return glassHit(ray,out);
    if(sphere) return sphereHit(ray,out);
    Vec p; double t;
    if(!floorHit(ray,p,t)) return false;
    if(!mirror) {
        out={p,{.5,0,0},{0,0,.5},ray,t};
        return true;
    }
    if(ray.d.z<0 && (-3-ray.o.z)/ray.d.z<=t) return false;
    // Unfold a planar reflection: the virtual camera is below the mirror.
    Vec reflected{ray.d.x,-ray.d.y,ray.d.z};
    if(std::abs(reflected.z)<1e-10) return false;
    double t2=(-3-p.z)/reflected.z;
    if(!(t2>0) || t+t2>1e4) return false;
    Vec wall=p+reflected*t2;
    Ray unfolded{{ray.o.x,-ray.o.y,ray.o.z},reflected};
    out={wall,{.5,0,0},{0,.5,0},unfolded,t+t2};
    return true;
}
static UV surfaceUv(const Surface& h) { return {dot(h.gu,h.p),dot(h.gv,h.p)}; }
// Largest singular value from the two rows of a footprint Jacobian.
static double major(double a,double b,double c) {
    return std::sqrt(std::max(0.,.5*(a+c+std::sqrt((a-c)*(a-c)+4*b*b))));
}
static double coneLod(const Surface& h,bool mirror,double angularRadius) {
    // Project the circular cross section onto the hit plane along the ray.
    Vec normal=mirror?Vec{0,0,1}:Vec{0,1,0};
    double nd=dot(normal,h.ray.d);
    Vec gu=h.gu-normal*(dot(h.gu,h.ray.d)/nd);
    Vec gv=h.gv-normal*(dot(h.gv,h.ray.d)/nd);
    double diameter=2*h.distance*angularRadius;
    double footprint=diameter*256*major(dot(gu,gu),dot(gu,gv),dot(gv,gv));
    return std::log2(std::max(footprint,1e-12));
}
static double correlatedLod(const Surface& h,double angularRadius) {
    double ue=dot(h.gu,h.wallDe), uf=dot(h.gu,h.wallDf);
    double ve=dot(h.gv,h.wallDe), vf=dot(h.gv,h.wallDf);
    double footprint=2*angularRadius*256*major(ue*ue+uf*uf,ue*ve+uf*vf,ve*ve+vf*vf);
    return std::log2(std::max(footprint,1e-12));
}
static double differentialLod(const CameraFrame& camera,double x,double y,const Surface& hit,bool mirror,bool sphere,bool glass) {
    Surface px,py;
    if(!surfaceHit(cameraRay(camera,x+1,y),mirror,px,sphere,glass) ||
       !surfaceHit(cameraRay(camera,x,y+1),mirror,py,sphere,glass)) return 8;
    UV a{dot(hit.gu,px.p-hit.p),dot(hit.gv,px.p-hit.p)};
    UV b{dot(hit.gu,py.p-hit.p),dot(hit.gv,py.p-hit.p)};
    double u=a.u*256,v=a.v*256,s=b.u*256,w=b.v*256;
    return std::log2(std::max(1e-12,major(u*u+s*s,u*v+s*w,v*v+w*w)));
}
int main(int argc,char** argv) {
    try {
        int ss=argc>1?std::stoi(argv[1]):16;
        if(ss<1 || ss>64) throw std::runtime_error("supersampling must be 1..64");
        std::string prefix=argc>2?argv[2]:"out/ray-cone";
        double angle=argc>3?std::stod(argv[3]):std::atan2(2.,6.)*180/pi;
        std::string mode=argc>4?argv[4]:"floor";
        double phase=argc>5?std::stod(argv[5]):0;
        if(!std::isfinite(phase)) throw std::runtime_error("phase must be finite");
        if(mode!="floor" && mode!="mirror" && mode!="sphere" && mode!="glass") throw std::runtime_error("mode must be floor, mirror, sphere or glass");
        bool sphere=mode=="sphere", glass=mode=="glass", curved=sphere||glass, mirror=mode!="floor";
        if(!(angle>0 && angle<90)) throw std::runtime_error("view angle must be between 0 and 90 degrees");
        double radians=angle*pi/180;
        Scene s; s.width=256; s.height=144;
        s.eye={0, std::sqrt(40.)*std::sin(radians), std::sqrt(40.)*std::cos(radians)};
        s.target={0,0,0}; s.up={0,1,0}; s.fov=65;
        CameraFrame camera=makeCameraFrame(s);
        Mips m=checker(curved?32:2);
        size_t size=size_t(s.width)*s.height;
        std::vector<Vec> fixed(size),cone(size),diff(size),reference(size),naive(size),correlated(size);
        double ef=0,ec=0,ed=0,energy=0;
        double inf=0,inc=0,ind=0,inn=0,inEnergy=0,en=0;
        double corrError=0,interiorCorr=0;
        uint64_t interior=0;
        uint64_t hits=0;
        auto gray=[](double v) { return Vec{v,v,v}; };
        for(int y=0;y<s.height;++y) for(int x=0;x<s.width;++x) {
            size_t i=size_t(y)*s.width+x;
            Surface hit;
            double f=0,c=0,d=0,n=0,k=0,ref=0;
            bool centerHit=false;
            int coverage=0;
            Ray ray=cameraRay(camera,x+.5+phase,y+.5);
            if(surfaceHit(ray,mirror,hit,sphere,glass)) {
                centerHit=true;
                ++hits;
                UV uv=surfaceUv(hit);
                f=bilinear(m[0],uv);
                c=trilinear(m,uv,coneLod(hit,mirror,camera.scale/s.width));
                if(curved) {
                    Surface flat=hit;
                    flat.distance=hit.naiveDistance;
                    n=trilinear(m,uv,coneLod(flat,true,camera.scale/s.width));
                }
                if(glass) k=trilinear(m,uv,correlatedLod(hit,camera.scale/s.width));
                d=trilinear(m,uv,differentialLod(camera,x+.5+phase,y+.5,hit,mirror,sphere,glass));
            }
            for(int sy=0;sy<ss;++sy) for(int sx=0;sx<ss;++sx) {
                Surface q;
                if(surfaceHit(cameraRay(camera,x+(sx+.5)/ss+phase,y+(sy+.5)/ss),mirror,q,sphere,glass)) {
                    ++coverage;
                    ref+=bilinear(m[0],surfaceUv(q));
                }
            }
            ref/=double(ss)*ss;
            fixed[i]=gray(f); cone[i]=gray(c); diff[i]=gray(d); reference[i]=gray(ref);
            naive[i]=gray(n);
            correlated[i]=gray(k);
            ef+=(f-ref)*(f-ref); ec+=(c-ref)*(c-ref); ed+=(d-ref)*(d-ref); energy+=ref*ref;
            en+=(n-ref)*(n-ref);
            corrError+=(k-ref)*(k-ref);
            if(centerHit && coverage==ss*ss) {
                ++interior;
                inf+=(f-ref)*(f-ref); inc+=(c-ref)*(c-ref); ind+=(d-ref)*(d-ref);
                inn+=(n-ref)*(n-ref);
                interiorCorr+=(k-ref)*(k-ref);
                inEnergy+=ref*ref;
            }
        }
        writePfm(prefix+"-fixed.pfm",s.width,s.height,fixed);
        writePfm(prefix+"-cone.pfm",s.width,s.height,cone);
        writePfm(prefix+"-differential.pfm",s.width,s.height,diff);
        writePfm(prefix+"-reference.pfm",s.width,s.height,reference);
        if(curved) writePfm(prefix+"-naive.pfm",s.width,s.height,naive);
        if(glass) writePfm(prefix+"-correlated.pfm",s.width,s.height,correlated);
        std::cout<<std::setprecision(9)<<"mode="<<mode<<" view_angle="<<angle<<" phase="<<phase<<" pixels="<<size<<" center_hits="<<hits<<" reference_spp="<<ss*ss
          <<" fixed_relative_rmse="<<std::sqrt(ef/energy)<<" cone_relative_rmse="<<std::sqrt(ec/energy)
          <<" differential_relative_rmse="<<std::sqrt(ed/energy)
          <<" interior_pixels="<<interior<<" interior_fixed="<<std::sqrt(inf/inEnergy)
          <<" interior_cone="<<std::sqrt(inc/inEnergy)
          <<" interior_differential="<<std::sqrt(ind/inEnergy);
        if(curved) std::cout<<" naive_relative_rmse="<<std::sqrt(en/energy)
                            <<" interior_naive="<<std::sqrt(inn/inEnergy);
        if(glass) std::cout<<" correlated_relative_rmse="<<std::sqrt(corrError/energy)
                           <<" interior_correlated="<<std::sqrt(interiorCorr/inEnergy);
        std::cout<<"\n";
    } catch(const std::exception& e) { std::cerr<<e.what()<<"\n"; return 1; }
}
