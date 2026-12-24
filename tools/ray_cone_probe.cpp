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
static Mips checker() {
    Mips m;
    Level base{256,std::vector<double>(256*256)};
    for(int y=0;y<256;++y) for(int x=0;x<256;++x)
        base.texels[size_t(y)*256+x]=((x/2+y/2)&1)?0.9:0.1;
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
};
static bool surfaceHit(Ray ray,bool mirror,Surface& out) {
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
static double differentialLod(const CameraFrame& camera,double x,double y,const Surface& hit,bool mirror) {
    Surface px,py;
    if(!surfaceHit(cameraRay(camera,x+1,y),mirror,px) ||
       !surfaceHit(cameraRay(camera,x,y+1),mirror,py)) return 8;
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
        if(mode!="floor" && mode!="mirror") throw std::runtime_error("mode must be floor or mirror");
        bool mirror=mode=="mirror";
        if(!(angle>0 && angle<90)) throw std::runtime_error("view angle must be between 0 and 90 degrees");
        double radians=angle*pi/180;
        Scene s; s.width=256; s.height=144;
        s.eye={0, std::sqrt(40.)*std::sin(radians), std::sqrt(40.)*std::cos(radians)};
        s.target={0,0,0}; s.up={0,1,0}; s.fov=65;
        CameraFrame camera=makeCameraFrame(s);
        Mips m=checker();
        size_t size=size_t(s.width)*s.height;
        std::vector<Vec> fixed(size),cone(size),diff(size),reference(size);
        double ef=0,ec=0,ed=0,energy=0;
        uint64_t hits=0;
        auto gray=[](double v) { return Vec{v,v,v}; };
        for(int y=0;y<s.height;++y) for(int x=0;x<s.width;++x) {
            size_t i=size_t(y)*s.width+x;
            Surface hit;
            double f=0,c=0,d=0,ref=0;
            Ray ray=cameraRay(camera,x+.5+phase,y+.5);
            if(surfaceHit(ray,mirror,hit)) {
                ++hits;
                UV uv=surfaceUv(hit);
                f=bilinear(m[0],uv);
                c=trilinear(m,uv,coneLod(hit,mirror,camera.scale/s.width));
                d=trilinear(m,uv,differentialLod(camera,x+.5+phase,y+.5,hit,mirror));
            }
            for(int sy=0;sy<ss;++sy) for(int sx=0;sx<ss;++sx) {
                Surface q;
                if(surfaceHit(cameraRay(camera,x+(sx+.5)/ss+phase,y+(sy+.5)/ss),mirror,q))
                    ref+=bilinear(m[0],surfaceUv(q));
            }
            ref/=double(ss)*ss;
            fixed[i]=gray(f); cone[i]=gray(c); diff[i]=gray(d); reference[i]=gray(ref);
            ef+=(f-ref)*(f-ref); ec+=(c-ref)*(c-ref); ed+=(d-ref)*(d-ref); energy+=ref*ref;
        }
        writePfm(prefix+"-fixed.pfm",s.width,s.height,fixed);
        writePfm(prefix+"-cone.pfm",s.width,s.height,cone);
        writePfm(prefix+"-differential.pfm",s.width,s.height,diff);
        writePfm(prefix+"-reference.pfm",s.width,s.height,reference);
        std::cout<<std::setprecision(9)<<"mode="<<mode<<" view_angle="<<angle<<" phase="<<phase<<" pixels="<<size<<" center_hits="<<hits<<" reference_spp="<<ss*ss
          <<" fixed_relative_rmse="<<std::sqrt(ef/energy)<<" cone_relative_rmse="<<std::sqrt(ec/energy)
          <<" differential_relative_rmse="<<std::sqrt(ed/energy)<<"\n";
    } catch(const std::exception& e) { std::cerr<<e.what()<<"\n"; return 1; }
}
