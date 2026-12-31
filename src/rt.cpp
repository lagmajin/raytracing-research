#include "../include/transport_aov.h"
#ifdef RT_REPLAY
#include "replay.hpp"
#endif
#include "rt.hpp"
#include "shadow_eight.hpp"
#include "pipeline_store.hpp"
#include <iostream>
#include <cstdlib>
#include <memory>
#include "cloth_walk.hpp"
#include "cloth_cache.hpp"
#include "texture_io.hpp"
#include "bvh_interval.hpp"
#include "projected_quad.hpp"
#include "visibility_tile.hpp"
#include "bvh_compact.hpp"
#include "camera2d.h"
#include "scene_solids.hpp"
#include <fstream>
#include <future>
#include <memory_resource>
#include <atomic>
#include <thread>
#include <charconv>
#include <string_view>
#include <cstring>
#include <filesystem>
#include <memory>
#if defined(_MSC_VER) && defined(_M_X64)
#include <intrin.h>
#endif
#include <numeric>
#include <optional>
#include <sstream>
#include <stdexcept>
#include <unordered_map>
#include <unordered_set>
#include <functional>
#include <cstring>
#include <cctype>
#include <initializer_list>

namespace rt {
namespace fs = std::filesystem;
#include "energy.inc"
#include "smooth.inc"

static double albedo(const Material& m,double v) {
    double y=0;
    double x=m.alpha<.25 ? 2.8*v/(v+.4)-1 : 2*v-1;
    for(int i=m.reduced?(m.alpha<.25?5:3):7;i>=0;--i) y=y*x+m.coeff[i];
    return y;
}

static void prepareEnergy(Material& m,bool adaptive) {
    bool smooth=m.alpha<.25;
    double x=smooth?(m.alpha-.125)*128:(m.alpha-.25)*64;
    const auto* table=smooth?smoothWeights:weights;
    const auto* polynomials=smooth?smoothBasis7:basis;
    int j=std::min(smooth?15:47,int(x));
    for(int k=0;k<4;++k)
        for(int i=0;i<8;++i)
            m.coeff[i]+=polynomials[k][i]*(table[j][k]+(table[j+1][k]-table[j][k])*(x-j));
    if(adaptive) {
        // Fit a quintic for smooth materials or interpolate at T4 roots, then quantize.
        Material c=m;
        c.coeff.fill(0);
        if(smooth) {
            for(int k=0;k<4;++k)
                for(int i=0;i<6;++i)
                    c.coeff[i]+=smoothBasis5[k][i]*(table[j][k]+(table[j+1][k]-table[j][k])*(x-j));
        } else for(int i=0;i<4;++i) {
            double t=std::cos(pi*(i+.5)/4), y=albedo(m,.5*(t+1));
            double b=2*t*t-1,d=4*t*t*t-3*t;
            c.coeff[0]+=y*(.25-.5*b);
            c.coeff[1]+=y*(.5*t-1.5*d);
            c.coeff[2]+=y*b;
            c.coeff[3]+=2*y*d;
        }
        for(double& a:c.coeff) if(a!=0) {
            double step=std::ldexp(1.,std::max(-24,std::ilogb(a)-10));
            a=step*std::nearbyint(a/step);
        }
        // Linear interpolation remainder on [-1,1] with 64 intervals.
        double error=0, curvature=0;
        for(int k=2;k<8;++k)
            curvature+=k*(k-1)*std::abs(m.coeff[k]-c.coeff[k]);
        for(int i=0;i<=64;++i) {
            double xCoord=i/32.-1, diff=0;
            for(int k=7;k>=0;--k)
                diff=diff*xCoord+(m.coeff[k]-c.coeff[k]);
            error=std::max(error,std::abs(diff));
        }
        error+=curvature/(2*64*64);
        if(error<=.0025) { m=c; m.reduced=true; }
    }
    // 2 integral v E(v) dv, use the moments of the selected coordinate.
    double avg=0;
    for(int i=0;i<8;++i) avg+=m.coeff[i]*(smooth?smoothMoments[0][i]:1./(i+1+(i%2)));
    m.invLoss=1/(1-avg);
}

double proposalPdf(double a,double mix,Vec n,Vec d,Vec wi) {
    double l=std::max(0.,dot(n,wi));
    if(mix==0) return l/pi;
    double v=std::max(0.,-dot(n,d));
    Vec h=wi-d;
    double z=std::min(1.,(v+l)*(v+l)/std::max(1e-30,dot(h,h)));
    double q=1-(1-a*a)*z;
    double g=v+std::sqrt(a*a+(1-a*a)*v*v);
    return ((1-mix)*l+mix*a*a/(2*q*q*g))/pi;
}

// Sample the spherical cap in stretched space and unstretch its half vector.
static Vec visibleUV(Vec n,Vec d,double a,double u,double w) {
    Vec v=unit((-d)*a+n*((1-a)*std::max(0.,-dot(n,d))));
    double z=1-u*(1+dot(n,v)), phi=2*pi*w;
    Vec t=unit(cross(std::abs(n.z)<.9 ? Vec{0,0,1} : Vec{0,1,0},n));
    Vec h=v+n*z+(t*std::cos(phi)+cross(n,t)*std::sin(phi))*std::sqrt(std::max(0.,1-z*z));
    h=unit(h*a+n*((1-a)*dot(n,h)));
    return unit(d-h*(2*dot(d,h)));
}

Vec visibleReflection(Vec n,Vec d,double a,Rng& rng) {
    double u=rng.uniform(),w=rng.uniform();
    return visibleUV(n,d,a,u,w);
}
static double lightingMix(const Scene& scene,Vec p,Vec d,Vec n,double a) {
    double v=std::max(0.,-dot(d,n)), sum=0, aligned=0;
    Vec r=d+n*(2*v);
    for(int id:scene.lights) {
        const auto& q=scene.primitives[id];
        Vec to=q.center()-p;
        double d2=std::max(1e-10,dot(to,to));
        Vec l=to/std::sqrt(d2);
        Vec areaVector=cross(q.u,q.v);
        if(q.shape==Shape::Triangle) areaVector=areaVector*0.5;
        double omega=std::max(0.,-dot(areaVector,l))/d2;
        double w=omega*std::max(0.,dot(n,l))*maxcomp(scene.materials[q.material].color);
        sum+=w;
        aligned+=w*std::clamp((dot(r,l)-.75)*4.,0.,1.)/(1+omega);
    }
    double score=.54-a+.15*(1-v)+.16*aligned/std::max(sum,1e-10);
    return std::clamp(2.5*score,0.,.95);
}
static double ggxWeight(const Material& m,Vec n,Vec forward,Vec wi) {
    double v=std::max(0.,-dot(n,forward)), l=std::max(0.,dot(n,wi));
    Vec h=wi-forward;
    double a=m.alpha*m.alpha;
    auto g=[a](double t){return t+std::sqrt(a+(1-a)*t*t);};
    double z=std::min(1.,(v+l)*(v+l)/std::max(1e-30,dot(h,h)));
    double q=1-(1-a)*z;
    double single=a/(q*q*g(v)*g(l));
    if(!m.invLoss) return single;
    return single+m.invLoss*(1-albedo(m,v))*(1-albedo(m,l));
}

// pi times BRDF. Use the same lobe mixture for NEE and continuation.
// Smooth masking at the true horizon. Sampling densities stay unchanged.
static double horizonMask(Vec ng,Vec n,Vec wi) {
    double a=dot(ng,wi), b=dot(ng,n)*dot(n,wi);
    if(a<=0) return 0;
    if(a>=b) return 1;
    double x=a/b;
    return x*(1+x*(1-x));
}
// RGL acrylic felt. Mitsuba eval includes the outgoing cosine.
// The fitted quantity here is pi times BRDF, without that cosine.
static Vec feltResponse(double a,double b,double cosine) {
    a=std::clamp(a,.05,1.); b=std::clamp(b,.05,1.);
    double s=2-a-b, p=(1-a)*(1-b), d=cosine-a*b;
    double h=(a+b)*(a+b)/std::max(1e-6,2*(1+cosine));
    h=std::min(1.,h);
    double h4=h*h*h*h, h16=h4*h4*h4*h4;
    double g=1/(a*b+.012), retro=1/(1.02-cosine);
    Vec value={};
#define FELT_TERM(term,r,gc,b) value= value + Vec{r,gc,b}*(term);
#include "felt_fit.inc"
#undef FELT_TERM
    return {std::max(0.,value.x),std::max(0.,value.y),std::max(0.,value.z)};
}
#include "surface_optics.inc"
static Vec finishTint(const Material& m,Vec n,Vec d,Vec wi,Vec warp,Vec weft,double coverage) {
    if(m.detail==17) {
        // Separable fit to the paint's directional-hemispherical reflectance.
        auto paint=[](double mu) {
            return Vec{1,1,1}+Vec{.56657041,.47098410,.41356393}*(.55*(.669333333-std::max(.2,mu)));
        };
        return m.color*paint(-dot(n,d))*paint(dot(n,wi));
    }
    if(m.finish==Finish::Plain) return m.color*ggxWeight(m,n,d,wi);
    double x=1-std::sqrt(std::clamp(.5*(1-dot(d,wi)),0.,1.));
    double edge=x*x*x*x*x;
    if(m.finish==Finish::OpenPbrMetal)
        return (m.color*(1-edge)+Vec{edge,edge,edge})*ggxWeight(m,n,d,wi);
    if(m.detail==6 || m.detail==9 || (m.detail>=12 && m.detail<=15)) {
        // Cosine-averaged escape probability and repeated internal returns.
        double loss=.72*m.alpha, avg=1-loss/3;
        double v=1-loss*(1-std::clamp(-dot(n,d),0.,1.));
        double l=1-loss*(1-std::clamp(dot(n,wi),0.,1.));
        double weave=1;
        if(m.detail==9 || m.detail>=12) {
            Vec t=dot(warp,warp)>0 ? warp : unit(cross(n,std::abs(n.z)<.95 ? Vec{0,0,1} : Vec{0,1,0})), b=cross(n,t);
            // Under shear the two yarns need not be perpendicular.
            double u=.72*dot(t,d)*dot(t,wi)-.24*dot(b,d)*dot(b,wi);
            Vec c=cross(n,weft);
            double w=.72*dot(weft,d)*dot(weft,wi)-.24*dot(c,d)*dot(c,wi);
            weave+=coverage*u+(1-coverage)*w;
        }
        auto response=[&](double a) {
            // Two slant paths through a thin scattering layer. Internal
            // returns traverse an additional mean free path per encounter.
            double body=a, albedo=a, fuzz=0;
            if(m.detail>=12) {
                double tau=.065*(1-.8*std::clamp(a,0.,1.));
                double path=1/std::max(.2,-dot(n,d))+1/std::max(.2,dot(n,wi));
                body=a*std::exp(-tau*path);
                albedo=std::clamp(a,0.,1.)*std::exp(-tau);
                fuzz=.16*edge;
            }
            double gain=body*albedo*avg/(1-albedo*(1-avg));
            return (1-fuzz)*(weave*body*v*l/avg+gain*(1-v)*(1-l)/(1-avg))+fuzz;
        };
        Vec cloth{response(m.color.x),response(m.color.y),response(m.color.z)};
        if(m.detail>=13)
            cloth=cloth*.55+m.color*feltResponse(-dot(n,d),dot(n,wi),-dot(d,wi))*.45;
        return cloth;
    }
    if(m.finish==Finish::Fabric)
        return m.color*.94+Vec{1,1,1}*(edge*m.alpha+(m.detail==4 ? .065*std::pow(1-std::abs(dot(n,d)),2) : 0));
    double f=.04+.96*edge;
    if(m.detail==8 || m.detail==16) {
        // Schlick transmission at both interfaces, cosine mean F = .04+.96/21.
        auto transmit=[](double mu){ return .96*(1-std::pow(1-std::clamp(mu,0.,1.),5)); };
        double pass=transmit(-dot(n,d))*transmit(dot(n,wi));
        auto base=[&](double a){return a*pass/(1-a*(.04+.96/21));};
        Vec diffuse{base(m.color.x),base(m.color.y),base(m.color.z)};
        Vec spec=m.detail==16 ? Vec{1.21444354,1.03830588,.74725057} : Vec{1,1,1};
        return diffuse+(spec*(1-edge)+Vec{1,1,1}*edge)*(f*ggxWeight(m,n,d,wi));
    }
    return m.color*((1-f)*.96)+Vec{1,1,1}*(f*ggxWeight(m,n,d,wi));
}

bool Medium::segment(const Ray& r,double limit,double& enter,double& exit) const {
    if(!enabled || extinction()==0) return false;
    enter=0; exit=std::min(r.hi,limit);
    for(int i=0;i<3;++i) {
        if(r.d[i]==0) {
            if(r.o[i]<lo[i] || r.o[i]>hi[i]) return false;
        } else {
            double a=(lo[i]-r.o[i])/r.d[i], b=(hi[i]-r.o[i])/r.d[i];
            if(a>b) std::swap(a,b);
            enter=std::max(enter,a); exit=std::min(exit,b);
        }
    }
    return exit>enter;
}
double Medium::transmittance(const Ray& ray,double limit,Stats* stats) const {
    double a,b;
    if(!segment(ray,limit,a,b)) return 1;
    double event;
    return std::exp(-extinction()*(density.empty() ? b-a : integrate(ray,a,b,INFINITY,event,stats)));
}
Vec Primitive::shadingNormalAt(Vec point,Vec geometricNormal) const {
    if(!hasNormals || shape==Shape::Sphere) return geometricNormal;
    Vec w=point-p;
    double uu=dot(u,u), uv=dot(u,v), vv=dot(v,v);
    double det=uu*vv-uv*uv;
    if(std::abs(det)<1e-30) return geometricNormal;
    double wu=dot(w,u),wv=dot(w,v);
    double a=(wu*vv-wv*uv)/det,b=(wv*uu-wu*uv)/det;
    Vec n=unit(normal0+normalU*a+normalV*b);
    return dot(n,geometricNormal)<0 ? -n : n;
}
Vec Primitive::mappedNormalAt(Vec point,Vec shading,Vec sample) const {
    if(shape==Shape::Sphere) return shading;
    double det=uvU[0]*uvV[1]-uvU[1]*uvV[0];
    if(std::abs(det)<1e-20) return shading;
    Vec tangent=(u*uvV[1]-v*uvU[1])/det;
    Vec derivativeB=(v*uvU[0]-u*uvV[0])/det;
    tangent=unit(tangent-shading*dot(tangent,shading));
    double hand=dot(cross(shading,tangent),derivativeB)<0 ? -1 : 1;
    Vec bitangent=cross(shading,tangent)*hand;
    Vec local=sample*2-Vec{1,1,1};
    double localLength=length(local);
    if(localLength<1e-12 || !std::isfinite(localLength)) local={0,0,1};
    else local=local/localLength;
    (void)point;
    return unit(tangent*local.x+bitangent*local.y+shading*local.z);
}
std::array<double,2> Primitive::texcoordAt(Vec point,Vec normal) const {
    if(shape==Shape::Sphere) {
        Vec n=unit(normal);
        double ucoord=std::atan2(n.z,n.x)/(2*pi)+0.5;
        double vcoord=std::asin(std::clamp(n.y,-1.,1.))/pi+0.5;
        return {ucoord,vcoord};
    }
    Vec w=point-p;
    double uu=dot(u,u), uv=dot(u,v), vv=dot(v,v);
    double wu=dot(w,u), wv=dot(w,v), det=uu*vv-uv*uv;
    if(std::abs(det)<1e-30) return uv0;
    double a=(wu*vv-wv*uv)/det, b=(wv*uu-wu*uv)/det;
    return {uv0[0]+a*uvU[0]+b*uvV[0],uv0[1]+a*uvU[1]+b*uvV[1]};
}
double Primitive::area() const {
    return shape==Shape::Sphere ? 4*pi*radius*radius : length(cross(u,v))*(shape==Shape::Triangle ? 0.5 : 1);
}
Vec Primitive::sampleArea(double r1,double r2) const {
    if(shape==Shape::Triangle) {
        double root=std::sqrt(r1);
        return p+u*(root*(1-r2))+v*(root*r2);
    }
    return p+u*r1+v*r2;
}
static Vec readVec(std::istringstream& in) {
    Vec v; if(!(in>>v.x>>v.y>>v.z) || !std::isfinite(v.x) || !std::isfinite(v.y) || !std::isfinite(v.z))
        throw std::runtime_error("invalid vector");
    return v;
}
// Views live until the next line. Refill in blocks rather than dispatching
// through the stream buffer once per character. Only split lines need a copy.
class ObjLines {
    std::ifstream input;
    static constexpr size_t capacity=256*1024;
    // Only [0,gcount()) is inspected, including the last short refill.
    std::unique_ptr<char[]> block{new char[capacity]};
    size_t pos=0, end=0;
    std::string spill;
public:
    explicit ObjLines(const fs::path& path):input(path,std::ios::binary) {
        if(!input) throw std::runtime_error("cannot open obj: "+path.string());
    }
    bool next(std::string_view& line) {
        spill.clear();
        for(;;) {
            if(pos==end) {
                input.read(block.get(),std::streamsize(capacity));
                if(input.bad()) throw std::runtime_error("OBJ read failed");
                pos=0;
                end=size_t(input.gcount());
                if(!end) { line=spill; return !spill.empty(); }
            }
            const char* start=block.get()+pos;
            const char* nl=static_cast<const char*>(std::memchr(start,'\n',end-pos));
            if(nl) {
                size_t len=size_t(nl-start);
                pos+=len+1;
                if(spill.empty()) line={start,len};
                else { spill.append(start,len); line=spill; }
                return true;
            }
            spill.append(start,end-pos);
            pos=end;
        }
    }
};

static std::string_view objToken(std::string_view& line) {
    constexpr std::string_view space=" \t\r\v\f";
    size_t first=line.find_first_not_of(space);
    if(first==line.npos) { line={}; return {}; }
    line.remove_prefix(first);
    auto token=line.substr(0,line.find_first_of(space));
    line.remove_prefix(token.size());
    return token;
}

template<class T> static bool objNumber(std::string_view token,T& value) {
    if(!token.empty() && token.front()=='+') {
        token.remove_prefix(1);
        if(!token.empty() && token.front()=='-') return false;
    }
    if(token.empty()) return false;
    const char* end=token.data()+token.size();
    auto parsed=std::from_chars(token.data(),end,value);
    return parsed.ec==std::errc{} && parsed.ptr==end;
}
static bool objResolveIndex(std::string_view token,size_t count,size_t& out) {
    long long id;
    if(!objNumber(token,id) || id==0) return false;
    long long resolved=id>0 ? id : static_cast<long long>(count)+id+1;
    if(resolved<1 || size_t(resolved)>count) return false;
    out=size_t(resolved)-1;
    return true;
}
struct ObjCorner { size_t vertex=0,texture=0,normal=0; bool hasTexture=false,hasNormal=false; };
static ObjCorner parseObjCorner(std::string_view ref,size_t nv,size_t nt,size_t nn) {
    ObjCorner c;
    auto slash=ref.find('/');
    if(!objResolveIndex(ref.substr(0,slash),nv,c.vertex))
        throw std::runtime_error("invalid face reference: "+std::string(ref));
    if(slash!=ref.npos) {
        auto rest=ref.substr(slash+1);
        auto second=rest.find('/');
        auto uv=rest.substr(0,second);
        c.hasTexture=!uv.empty();
        if(c.hasTexture && !objResolveIndex(uv,nt,c.texture))
            throw std::runtime_error("invalid texture reference: "+std::string(ref));
        if(second!=rest.npos && second+1<rest.size()) {
            if(!objResolveIndex(rest.substr(second+1),nn,c.normal))
                throw std::runtime_error("invalid normal reference: "+std::string(ref));
            c.hasNormal=true;
        }
    }
    return c;
}
template<class V, class UV>
static bool objTriangle(Primitive& pr,int currentMaterial,const ObjCorner& c0,const ObjCorner& ci,
                        const ObjCorner& ci1,const V& verts,
                        const UV& texcoords,const V& normals) {
    Vec a=verts[c0.vertex], b=verts[ci.vertex], c=verts[ci1.vertex];
    Vec u=b-a, v=c-a;
    if(length(cross(u,v))<=1e-12) return false;
    pr.shape=Shape::Triangle;
    pr.material=currentMaterial;
    pr.p=a; pr.u=u; pr.v=v;
    if(c0.hasTexture && ci.hasTexture && ci1.hasTexture) {
        pr.uv0=texcoords[c0.texture];
        auto uv1=texcoords[ci.texture], uv2=texcoords[ci1.texture];
        pr.uvU={uv1[0]-pr.uv0[0],uv1[1]-pr.uv0[1]};
        pr.uvV={uv2[0]-pr.uv0[0],uv2[1]-pr.uv0[1]};
    }
    if(c0.hasNormal && ci.hasNormal && ci1.hasNormal) {
        pr.normal0=normals[c0.normal];
        pr.normalU=normals[ci.normal]-pr.normal0;
        pr.normalV=normals[ci1.normal]-pr.normal0;
        pr.hasNormals=true;
    }
    return true;
}

#include "obj_parallel.inl"
#include "obj_studio.inl"

// One arena per batch worker. Clear vectors between meshes without freeing
// their backing storage. No arena pointer escapes into the published Scene.
struct ObjScratch {
    std::pmr::monotonic_buffer_resource arena;
    std::pmr::vector<Vec> vertices,normals;
    std::pmr::vector<std::array<double,2>> uv;
    std::pmr::vector<ObjCorner> polygon;
    explicit ObjScratch(bool pooled) :
        vertices(pooled ? &arena : std::pmr::new_delete_resource()),
        normals(vertices.get_allocator().resource()),uv(vertices.get_allocator().resource()),
        polygon(vertices.get_allocator().resource()) {}
};

static int appendObjMesh(Scene& scene,int defaultMaterial,const std::unordered_map<std::string,int>& materialNames,
                         const std::string& objPath,const std::string& baseDir,ObjScratch* reuse=nullptr,bool outerParallel=false) {
    fs::path full(objPath);
    if(full.is_relative()) full=fs::path(baseDir)/full;
    if(auto added=appendStudioObj(scene,materialNames,full)) return added;
    if(!outerParallel) { if(auto added=appendParallelObj(scene,defaultMaterial,full)) return added; }
    ObjLines in(full);
    ObjScratch local(!reuse && std::getenv("RT_OBJ_ARENA"));
    auto& scratch=reuse ? *reuse : local;
    auto& verts=scratch.vertices;
    auto& texcoords=scratch.uv;
    auto& normals=scratch.normals;
    verts.clear(); texcoords.clear(); normals.clear();
    std::string_view line;
    int added=0,objLine=0;
    int currentMaterial=defaultMaterial;
    while(in.next(line)) {
        ++objLine;
        line=line.substr(0,line.find('#'));
        auto tag=objToken(line);
        auto number=[&](const char* message) {
            double value;
            if(!objNumber(objToken(line),value) || !std::isfinite(value)) throw std::runtime_error(message);
            return value;
        };
        try {
            if(tag=="v" || tag=="vn") {
                const char* error=tag=="v" ? "invalid vertex" : "invalid vector";
                Vec p{number(error),number(error),number(error)};
                if(tag=="v") verts.push_back(p);
                else {
                    if(length(p)==0) throw std::runtime_error("zero vertex normal");
                    normals.push_back(unit(p));
                }
            } else if(tag=="vt") {
                texcoords.push_back({number("invalid texture coordinate"),number("invalid texture coordinate")});
            } else if(tag=="usemtl") {
                std::string groupName(objToken(line));
                if(!groupName.empty()) {
                    auto found=materialNames.find(groupName);
                    currentMaterial=found!=materialNames.end() ? found->second : defaultMaterial;
                }
            } else if(tag=="f") {
                std::array<ObjCorner,3> inlineIdx{};
                auto& polygonIdx=scratch.polygon;
                polygonIdx.clear();
                size_t idxSize=0;
                for(auto ref=objToken(line); !ref.empty(); ref=objToken(line)) {
                    auto c=parseObjCorner(ref,verts.size(),texcoords.size(),normals.size());
                    if(idxSize<inlineIdx.size()) inlineIdx[idxSize]=c;
                    else {
                        if(idxSize==inlineIdx.size()) polygonIdx.assign(inlineIdx.begin(),inlineIdx.end());
                        polygonIdx.push_back(c);
                    }
                    ++idxSize;
                }
                if(idxSize<3) continue;
                auto corner=[&](size_t i)->const ObjCorner& { return idxSize<=inlineIdx.size() ? inlineIdx[i] : polygonIdx[i]; };
                for(size_t i=1;i+1<idxSize;++i) {
                    const auto& c0=corner(0); const auto& ci=corner(i); const auto& ci1=corner(i+1);
                    Primitive pr;
                    if(!objTriangle(pr,currentMaterial,c0,ci,ci1,verts,texcoords,normals)) continue;
                    size_t lightIndex=scene.primitives.size();
                    scene.primitives.push_back(pr);
                    if(scene.materials[currentMaterial].kind==Kind::Light)
                        scene.lights.push_back(int(lightIndex));
                    ++added;
                }
            }
        } catch(const std::exception& e) {
            throw std::runtime_error(objPath+":"+std::to_string(objLine)+": "+e.what());
        }
    }
    if(added==0) throw std::runtime_error("obj has no usable triangles: "+objPath);
    return added;
}
static std::string xmlAttr(const std::string& tag,const std::string& key) {
    size_t p=tag.find('<');
    if(p==std::string::npos) return {};
    p++;
    while(p<tag.size() && !std::isspace((unsigned char)tag[p]) && tag[p]!='>' && tag[p]!='/') ++p;
    while(p<tag.size()) {
        while(p<tag.size() && (std::isspace((unsigned char)tag[p]) || tag[p]=='/')) ++p;
        size_t first=p;
        while(p<tag.size() && !std::isspace((unsigned char)tag[p]) && tag[p]!='=' && tag[p]!='>' && tag[p]!='/') ++p;
        if(first==p) break;
        std::string name=tag.substr(first,p-first);
        while(p<tag.size() && std::isspace((unsigned char)tag[p])) ++p;
        if(p>=tag.size() || tag[p]!='=') continue;
        ++p; while(p<tag.size() && std::isspace((unsigned char)tag[p])) ++p;
        if(p>=tag.size() || (tag[p]!='\'' && tag[p]!='"')) return {};
        char quote=tag[p++]; size_t end=tag.find(quote,p);
        if(end==std::string::npos) return {};
        std::string value=tag.substr(p,end-p); p=end+1;
        if(name==key) return value;
    }
    return {};
}
static Material readMtlxMaterial(const std::string& file,const std::string& node,const std::string& baseDir) {
    fs::path full=file; if(full.is_relative()) full=fs::path(baseDir)/full;
    std::ifstream in(full); if(!in) throw std::runtime_error("cannot open MaterialX document: "+file);
    std::string doc((std::istreambuf_iterator<char>(in)),{});
    size_t p=0;
    while((p=doc.find('<',p))!=std::string::npos) {
        size_t end=doc.find('>',p); if(end==std::string::npos) break;
        std::string tag=doc.substr(p,end-p+1);
        std::string category=tag.substr(1,tag.find_first_of(" />\t\r\n")-1);
        if(category!="constant" && category!="add" && category!="subtract" && category!="multiply" && category!="divide" && category!="power" && category!="min" && category!="max" && category!="absval" && category!="sqrt" && category!="floor" && category!="ceil" && category!="mix" && category!="clamp" && category!="standard_surface") { p=end+1; continue; }
        if(xmlAttr(tag,"name")!=node) { p=end+1; continue; }
        size_t close=doc.find("</"+category,p);
        if(close==std::string::npos) throw std::runtime_error("unterminated MaterialX node: "+node);
        std::unordered_map<std::string,std::pair<std::string,std::string>> inputs;
        size_t q=end+1;
        while((q=doc.find("<input",q))!=std::string::npos && q<close) {
            size_t ie=doc.find('>',q); if(ie==std::string::npos || ie>close) break;
            std::string input=doc.substr(q,ie-q+1); q=ie+1;
            std::string name=xmlAttr(input,"name");
            if(name.empty() || !xmlAttr(input,"nodename").empty()) throw std::runtime_error("connected MaterialX inputs are not supported");
            inputs[name]={xmlAttr(input,"type"),xmlAttr(input,"value")};
        }
        auto allowInputs=[&](std::initializer_list<const char*> allowed) {
            for(const auto& [name,value]:inputs) {
                bool found=false; for(const char* candidate:allowed) if(name==candidate) { found=true; break; }
                if(!found) throw std::runtime_error("unsupported MaterialX input for "+category+": "+name);
            }
        };
        auto colorInput=[&](const std::string& name) {
            auto it=inputs.find(name);
            if(it==inputs.end() || (it->second.first!="color3" && it->second.first!="vector3"))
                throw std::runtime_error("MaterialX node needs a literal color3/vector3 input: "+name);
            std::string value=it->second.second; std::replace(value.begin(),value.end(),',',' ');
            std::istringstream values(value); Vec c;
            if(!(values>>c.x>>c.y>>c.z) || !std::isfinite(c.x) || !std::isfinite(c.y) || !std::isfinite(c.z))
                throw std::runtime_error("invalid MaterialX constant value");
            return c;
        };
        auto scalarInput=[&](const std::string& name,double fallback) {
            auto it=inputs.find(name); if(it==inputs.end()) return fallback;
            if(it->second.first!="float") throw std::runtime_error("MaterialX input needs a literal float: "+name);
            std::istringstream value(it->second.second); double result;
            if(!(value>>result) || !std::isfinite(result)) throw std::runtime_error("invalid MaterialX float input: "+name);
            return result;
        };
        if(category=="constant") allowInputs({"value"});
        else if(category=="mix") allowInputs({"in1","in2","mix"});
        else if(category=="clamp") allowInputs({"in","low","high"});
        else if(category=="absval" || category=="sqrt" || category=="floor" || category=="ceil") allowInputs({"in"});
        else if(category!="standard_surface") allowInputs({"in1","in2"});
        if(category=="standard_surface") {
            for(const auto& [name,value]:inputs) if(name!="base_color" && name!="specular_roughness" && name!="metalness")
                throw std::runtime_error("unsupported MaterialX standard_surface input: "+name);
            Material m; m.kind=Kind::GGX;
            m.color=inputs.count("base_color") ? colorInput("base_color") : Vec{.8,.8,.8};
            double roughness=scalarInput("specular_roughness",.2);
            double metallic=scalarInput("metalness",0);
            if(roughness<0 || roughness>1 || metallic!=0)
                throw std::runtime_error("MaterialX standard_surface supports roughness [0,1] and dielectric metalness 0 only");
            m.alpha=std::clamp(roughness*roughness,.125,1.0); prepareEnergy(m,false);
            return m;
        }
        if(category=="constant") { Material m; m.kind=Kind::Unlit; m.color=colorInput("value"); return m; }
        bool unary=category=="absval" || category=="sqrt" || category=="floor" || category=="ceil";
        Vec a=colorInput(category=="clamp" || unary ? "in" : "in1"),b{};
        if(category!="clamp" && !unary) b=colorInput("in2");
        Vec result;
        if(category=="add") result=a+b;
        else if(category=="subtract") result=a-b;
        else if(category=="multiply") result=a*b;
        else if(category=="min") result={std::min(a.x,b.x),std::min(a.y,b.y),std::min(a.z,b.z)};
        else if(category=="max") result={std::max(a.x,b.x),std::max(a.y,b.y),std::max(a.z,b.z)};
        else if(category=="absval") result={std::abs(a.x),std::abs(a.y),std::abs(a.z)};
        else if(category=="sqrt") {
            if(a.x<0 || a.y<0 || a.z<0) throw std::runtime_error("MaterialX sqrt input must be nonnegative");
            result={std::sqrt(a.x),std::sqrt(a.y),std::sqrt(a.z)};
        }
        else if(category=="floor") result={std::floor(a.x),std::floor(a.y),std::floor(a.z)};
        else if(category=="ceil") result={std::ceil(a.x),std::ceil(a.y),std::ceil(a.z)};
        else if(category=="power") {
            if(a.x<0 || a.y<0 || a.z<0) throw std::runtime_error("MaterialX power base must be nonnegative");
            result={std::pow(a.x,b.x),std::pow(a.y,b.y),std::pow(a.z,b.z)};
            if(!std::isfinite(result.x) || !std::isfinite(result.y) || !std::isfinite(result.z)) throw std::runtime_error("invalid MaterialX power output");
        }
        else if(category=="mix") {
            double t=scalarInput("mix",.5);
            if(t<0 || t>1) throw std::runtime_error("MaterialX mix factor must be in [0,1]");
            result=a*(1-t)+b*t;
        } else if(category=="clamp") {
            Vec low=colorInput("low"),high=colorInput("high");
            if(low.x>high.x || low.y>high.y || low.z>high.z) throw std::runtime_error("invalid MaterialX clamp bounds");
            result={std::clamp(a.x,low.x,high.x),std::clamp(a.y,low.y,high.y),std::clamp(a.z,low.z,high.z)};
        }
        else {
            if(b.x==0 || b.y==0 || b.z==0) throw std::runtime_error("MaterialX divide by zero");
            result={a.x/b.x,a.y/b.y,a.z/b.z};
        }
        if(!std::isfinite(result.x) || !std::isfinite(result.y) || !std::isfinite(result.z)) throw std::runtime_error("non-finite MaterialX output");
        if(result.x<0 || result.y<0 || result.z<0) throw std::runtime_error("negative MaterialX output is unsupported");
        Material m; m.kind=Kind::Unlit; m.color=result; return m;
    }
    throw std::runtime_error("supported MaterialX node not found: "+node);
}
static Vec affineVector(const std::array<double,12>& a,Vec v) {
    return {a[0]*v.x+a[1]*v.y+a[2]*v.z,a[3]*v.x+a[4]*v.y+a[5]*v.z,a[6]*v.x+a[7]*v.y+a[8]*v.z};
}
static Vec affinePoint(const std::array<double,12>& a,Vec v) { return affineVector(a,v)+Vec{a[9],a[10],a[11]}; }
static void transformObjRange(Scene& scene,size_t first,size_t end,const std::array<double,12>& rowMajor) {
    // Input is a row-major 3x4 affine matrix; the helpers below use a packed
    // 3x3 linear part followed by the translation vector.
    const std::array<double,12> a={rowMajor[0],rowMajor[1],rowMajor[2],
                                  rowMajor[4],rowMajor[5],rowMajor[6],
                                  rowMajor[8],rowMajor[9],rowMajor[10],
                                  rowMajor[3],rowMajor[7],rowMajor[11]};
    double det=a[0]*(a[4]*a[8]-a[5]*a[7])-a[1]*(a[3]*a[8]-a[5]*a[6])+a[2]*(a[3]*a[7]-a[4]*a[6]);
    if(!std::isfinite(det) || std::abs(det)<1e-15) throw std::runtime_error("singular OBJ instance transform");
    const bool identity=a==std::array<double,12>{1,0,0,0,1,0,0,0,1,0,0,0};
    // Inverse transpose, used for authored vertex normals.
    double inv[9]={ (a[4]*a[8]-a[5]*a[7])/det,(a[2]*a[7]-a[1]*a[8])/det,(a[1]*a[5]-a[2]*a[4])/det,
                    (a[5]*a[6]-a[3]*a[8])/det,(a[0]*a[8]-a[2]*a[6])/det,(a[2]*a[3]-a[0]*a[5])/det,
                    (a[3]*a[7]-a[4]*a[6])/det,(a[1]*a[6]-a[0]*a[7])/det,(a[0]*a[4]-a[1]*a[3])/det };
    auto normal=[&](Vec n) { return unit(Vec{inv[0]*n.x+inv[3]*n.y+inv[6]*n.z,inv[1]*n.x+inv[4]*n.y+inv[7]*n.z,inv[2]*n.x+inv[5]*n.y+inv[8]*n.z}); };
    for(size_t i=first;i<end;++i) {
        auto& p=scene.primitives[i];
        if(!identity) {
            p.p=affinePoint(a,p.p); p.u=affineVector(a,p.u); p.v=affineVector(a,p.v);
        }
        if(p.hasNormals) {
            Vec n0=normal(p.normal0),n1=normal(p.normal0+p.normalU),n2=normal(p.normal0+p.normalV);
            p.normal0=n0; p.normalU=n1-n0; p.normalV=n2-n0;
        }
    }
}
TextureImage Scene::readAlbedo(const std::string& path) {
    TextureImage image;
    double scale=1;
    if(!readPfm(path,image.pixels,image.width,image.height,scale))
        throw std::runtime_error("cannot read albedo map: "+path);
    for(const auto& t:image.pixels)
        if(t.x<0 || t.y<0 || t.z<0 || t.x>1 || t.y>1 || t.z>1)
            throw std::runtime_error("albedo map values must be in [0,1]");
    buildMipChain(image.pixels,image.width,image.height,image.mips,image.mipSize);
    return image;
}

void Scene::load(const std::string& path, std::vector<std::string>* deferredMaps) {
    if(deferredMaps) deferredMaps->clear();
    ++buildRevision;
#ifdef RT_WITH_EMBREE
    embree.reset();
#endif
    struct SceneSource {
        fs::path file,identity;
        std::string pathString;
        std::ifstream input;
        int line=0;
        explicit SceneSource(fs::path p):file(std::move(p)),identity(fs::weakly_canonical(file)),pathString(file.string()),input(file) {
            if(!input) throw std::runtime_error("cannot open scene: "+file.string());
        }
    };
    std::vector<std::unique_ptr<SceneSource>> sources;
    sources.push_back(std::make_unique<SceneSource>(fs::path(path)));
    materialNames.clear(); spectral={};
    clothWalkEdges=48; autoClothWalk=false;
    bool localClothBounds=false; clothRearMM.clear(); clothRearCacheHit=false; clothWalkCacheHit=false;
    primitiveObjects.clear(); lightLinkMasks.clear(); shadowLinkMasks.clear(); lightLinkBits.clear();
    linkWordCount=0; lightLinkGroup.clear(); lightLinkWords.clear(); shadowLinkWords.clear();
    photometryData.clear();
    materials.clear(); primitives.clear(); lights.clear(); nodes.clear(); packed.clear(); gridNodes.clear(); compactNodes.clear(); tiledNodes.clear(); quantizedNodes.clear(); order.clear(); medium=Medium{};
    envColor=Vec{}; envPixels.clear(); envWidth=envHeight=0; envScale=1;
    albedoPixels.clear(); albedoWidth=albedoHeight=0; albedoMips.clear(); albedoMipSize.clear(); materialAlbedoMaps.clear();
    normalPixels.clear(); normalWidth=normalHeight=0;
    opacityPixels.clear(); opacityWidth=opacityHeight=0; opacityThreshold=.35;
    std::unordered_map<std::string,int> names;
    std::unordered_map<fs::path,int> materialImages;
    struct LinkRule { std::string light,object; bool include,shadow; };
    std::vector<LinkRule> linkRules;
    std::unordered_map<std::string,std::unordered_set<std::string>> objectSets;
    std::unordered_map<std::string,std::string> objectSetPrefixes;
    std::string currentObject,line; bool camera=false, size=false;
    const bool balanced=std::getenv("RT_OBJ_BALANCE")!=nullptr;
    const bool fastLoad=balanced || std::getenv("RT_FAST_LOAD")!=nullptr;
    const bool arena=std::getenv("RT_OBJ_ARENA")!=nullptr;
    // Batch only consecutive, unnamed, identity-transformed OBJ instances.
    // Resolve indices locally, then publish in file order for stable hit IDs.
    struct MeshJob { std::string path,base,location; int material; uintmax_t bytes; };
    std::vector<MeshJob> meshes;
    auto flushMeshes=[&] {
        if(meshes.empty()) return;
        std::vector<std::unique_ptr<Scene>> parts(meshes.size());
        std::vector<size_t> permutation(meshes.size());
        std::iota(permutation.begin(),permutation.end(),0);
        if(balanced) std::stable_sort(permutation.begin(),permutation.end(),
            [&](size_t a,size_t b){return meshes[a].bytes>meshes[b].bytes;});
        std::atomic<size_t> next{0};
        auto worker=[&] {
            ObjScratch scratch(arena);
            for(size_t slot;(slot=next.fetch_add(1))<meshes.size();) {
                size_t i=permutation[slot];
                const auto& job=meshes[i];
                auto& part=parts[i];
                part=std::make_unique<Scene>();
                part->materials=materials;
                try {
                    appendObjMesh(*part,job.material,names,job.path,job.base,arena ? &scratch : nullptr,balanced);
                    // Identity still renormalizes authored normals.
                    transformObjRange(*part,0,part->primitives.size(),{1,0,0,0,0,1,0,0,0,0,1,0});
                } catch(const std::exception& e) {
                    throw std::runtime_error(job.location+e.what());
                }
            }
        };
        std::vector<std::future<void>> jobs;
        for(size_t i=1;i<std::min<size_t>(6,meshes.size());++i)
            jobs.push_back(std::async(std::launch::async,worker));
        worker();
        for(auto& job:jobs) job.get();
        size_t count=primitives.size();
        for(auto& p:parts) count+=p->primitives.size();
        if(count>primitives.capacity()) primitives.reserve(std::max(count,2*primitives.capacity()));
        for(auto& p:parts) {
            for(auto id:p->lights) lights.push_back(int(primitives.size())+id);
            primitives.insert(primitives.end(),p->primitives.begin(),p->primitives.end());
        }
        meshes.clear();
    };
    while(!sources.empty()) {
        auto& source=*sources.back();
        if(!std::getline(source.input,line)) {
            flushMeshes();
            if(!source.input.eof()) throw std::runtime_error("error reading scene: "+source.file.string());
            sources.pop_back();
            continue;
        }
        int lineNo=++source.line;
        const std::string& currentPath=source.pathString;
        auto comment=line.find('#'); if(comment!=std::string::npos) line.resize(comment);
        if(fastLoad && currentObject.empty() && primitiveObjects.empty()) {
            if(line.compare(0,4,"obj ")==0) {
                std::string_view fields(line);
                objToken(fields);
                auto material=names.find(std::string(objToken(fields)));
                std::string path(objToken(fields));
                if(material!=names.end() && !path.empty() &&
                   fields==" 1 0 0 0 0 1 0 0 0 0 1 0") {
                    auto base=fs::path(currentPath).parent_path();
                    std::error_code ec;
                    const auto bytes=fs::file_size(base/path,ec);
                    if(!ec && bytes<(balanced ? 16u : 4u)*1024*1024) {
                        meshes.push_back({path,base.string(),currentPath+":"+std::to_string(lineNo)+": ",material->second,bytes});
                        if(meshes.size()==(balanced ? 48u : 32u)) flushMeshes();
                        continue;
                    }
                }
            }
            flushMeshes();
            if(line.compare(0,9,"triangle ")==0) {
                std::string_view fields(line);
                objToken(fields);
                auto material=names.find(std::string(objToken(fields)));
                Primitive p;
                auto vector=[&](Vec& v) {
                    return objNumber(objToken(fields),v.x) && objNumber(objToken(fields),v.y) &&
                           objNumber(objToken(fields),v.z) && std::isfinite(v.x) &&
                           std::isfinite(v.y) && std::isfinite(v.z);
                };
                if(material!=names.end() && vector(p.p) && vector(p.u) && vector(p.v) &&
                   objToken(fields).empty() && length(cross(p.u,p.v))>1e-12) {
                    p.material=material->second;
                    p.shape=Shape::Triangle;
                    if(materials[p.material].kind==Kind::Light) lights.push_back(int(primitives.size()));
                    primitives.push_back(p);
                    continue;
                }
                // Use the original parser for diagnostics on unsupported input.
            }
        }
        std::istringstream in(line); std::string op; if(!(in>>op)) continue;
        try {
            if(op=="object") {
                primitiveObjects.resize(primitives.size());
                if(!(in>>currentObject) || currentObject.empty()) throw std::runtime_error("object requires a name");
            } else if(op=="object-set") {
                std::string name,member;
                if(!(in>>name) || name.empty() || name[0]=='@') throw std::runtime_error("object-set requires a name without @ prefix");
                std::unordered_set<std::string> members;
                while(in>>member) if(!members.insert(member).second)
                    throw std::runtime_error("duplicate object-set member: "+member);
                if(members.empty()) throw std::runtime_error("object-set requires at least one object");
                if(!objectSets.emplace(name,std::move(members)).second)
                    throw std::runtime_error("duplicate object-set: "+name);
            } else if(op=="object-set-prefix") {
                std::string name,prefix;
                if(!(in>>name>>prefix) || name.empty() || name[0]=='@' || prefix.empty())
                    throw std::runtime_error("object-set-prefix requires a name without @ and a nonempty prefix");
                if(!objectSets.emplace(name,std::unordered_set<std::string>{}).second)
                    throw std::runtime_error("duplicate object-set: "+name);
                objectSetPrefixes.emplace(std::move(name),std::move(prefix));
            } else if(op=="light-link" || op=="shadow-link") {
                LinkRule rule; std::string mode;
                if(!(in>>rule.light>>mode>>rule.object) || (mode!="include" && mode!="exclude"))
                    throw std::runtime_error("link requires LIGHT include|exclude OBJECT");
                rule.include=mode=="include"; rule.shadow=op=="shadow-link";
                linkRules.push_back(std::move(rule));
            } else if(op=="include") {
                std::string includeFile,extra;
                if(!(in>>includeFile) || (in>>extra)) throw std::runtime_error("include requires one file path");
                if(sources.size()>=64) throw std::runtime_error("scene include depth exceeds 64 files");
                fs::path child=includeFile;
                if(child.is_relative()) child=fs::path(currentPath).parent_path()/child;
                auto next=std::make_unique<SceneSource>(child);
                for(const auto& active:sources)
                    if(active->identity==next->identity) throw std::runtime_error("scene include cycle: "+child.string());
                sources.push_back(std::move(next));
            } else if(op=="size") {
                if(!(in>>width>>height) || width<=0 || height<=0 || width>16384 || height>16384)
                    throw std::runtime_error("invalid size");
                size=true;
            } else if(op=="camera") {
                eye=readVec(in); target=readVec(in); up=readVec(in);
                if(!(in>>fov) || fov<=0 || fov>=179 || length(target-eye)==0 || length(cross(target-eye,up))==0)
                    throw std::runtime_error("invalid camera");
                camera=true;
            } else if(op=="focus") {
                if(!(in>>focusDistance) || focusDistance<0 || !std::isfinite(focusDistance))
                    throw std::runtime_error("invalid focus distance");
            } else if(op=="lens-effects") {
                if(!(in>>pupilShift>>spherical) || !(pupilShift>=0 && pupilShift<=1 && std::abs(spherical)<=1))
                    throw std::runtime_error("invalid pupil shift or spherical aberration");
            } else if(op=="aperture-blades") {
                double blades;
                if(!(in>>blades) || !(blades==0 || (blades>=3 && blades<=32 && std::floor(blades)==blades)))
                    throw std::runtime_error("expected 0 or 3..32 aperture blades");
                apertureBlades=int(blades);
            } else if(op=="aperture") {
                if(!(in>>aperture) || aperture<0 || !std::isfinite(aperture))
                    throw std::runtime_error("invalid aperture");
            } else if(op=="medium") {
                if(medium.enabled || !(in>>medium.absorption>>medium.scattering>>medium.g) ||
                   !std::isfinite(medium.absorption) || !std::isfinite(medium.scattering) ||
                   !std::isfinite(medium.g) || medium.absorption<0 || medium.scattering<0 ||
                   std::abs(medium.g)>=1) throw std::runtime_error("invalid medium");
                medium.lo=readVec(in); medium.hi=readVec(in);
                for(int i=0;i<3;++i) if(medium.lo[i]>=medium.hi[i]) throw std::runtime_error("invalid medium bounds");
                medium.enabled=true;
            } else if(op=="material") {
                std::string name,kind; if(!(in>>name>>kind) || names.count(name)) throw std::runtime_error("invalid material name");
                Material m;
                bool pick=false;
                auto suffix=kind.find(':');
                if(suffix!=std::string::npos) {
                    std::string option=kind.substr(suffix+1);
                    kind.resize(suffix);
                    if(kind.rfind("ggx",0)!=0 || (option!="v" && option!="mix" && option!="pick" && option!="lit"))
                        throw std::runtime_error("invalid GGX proposal");
                    pick=option=="pick";
                    m.visible=option=="lit" ? -1 : option=="v" ? 1 : .75;
                }
                if(kind=="varnish" || kind=="fabric") {
                    m.finish=kind=="varnish" ? Finish::Varnish : Finish::Fabric;
                    m.visible=m.finish==Finish::Varnish ? .25 : 0;
                    kind="ggx";
                }
                if(kind=="openpbr_metal") { m.finish=Finish::OpenPbrMetal; kind="ggx"; }
                if(kind=="hair") { m.strand=true; kind="diffuse"; }
                if(kind=="diffuse") m.kind=Kind::Diffuse;
                else if(kind=="materialx") {
                    std::string file,node;
                    if(!(in>>file>>node)) throw std::runtime_error("materialx requires a document path and node name");
                    std::string extra; if(in>>extra) throw std::runtime_error("unexpected trailing input");
                    m=readMtlxMaterial(file,node,fs::path(currentPath).parent_path().string());
                    names[name]=int(materials.size()); materials.push_back(m);
                    continue;
                }
                else if(kind=="ggx1" || kind=="ggx" || kind=="ggxms" || kind=="ggxauto") m.kind=Kind::GGX;
                else if(kind=="mirror") m.kind=Kind::Mirror;
                else if(kind=="glass") m.kind=Kind::Glass;
                else if(kind=="light") m.kind=Kind::Light;
                else throw std::runtime_error("unknown material kind");
                m.color=readVec(in);
                if(m.strand) {
                    Vec transmission=m.color;
                    std::string tag;
                    if(in>>tag) {
                        if(tag!="transmit") throw std::runtime_error("expected hair transmit RGB");
                        transmission=readVec(in);
                    }
                    for(int j=0;j<3;++j) {
                        double value=j==0?transmission.x:j==1?transmission.y:transmission.z;
                        if(!(value>=0 && value<=1)) throw std::runtime_error("invalid strand transmission");
                        m.coeff[j]=value;
                    }
                }
                if(m.kind==Kind::GGX && kind!="ggx1") {
                    if(!(in>>m.alpha) || !(m.alpha>=.125 && m.alpha<=1))
                        throw std::runtime_error("GGX alpha outside [.125,1]");
                    if(kind!="ggx") prepareEnergy(m,kind=="ggxauto");
                }
                // Frozen heuristic from the four training roughnesses.
                if(pick) m.visible=m.alpha<.19 ? 1 : m.alpha<(m.invLoss>0?.39:.60) ? .75 : 0;
                if(m.color.x<0 || m.color.y<0 || m.color.z<0 ||
                    (m.kind!=Kind::Light && maxcomp(m.color)>1)) throw std::runtime_error("invalid color");
                if(m.kind==Kind::Glass && (!(in>>m.ior) || m.ior<=1 || !std::isfinite(m.ior))) throw std::runtime_error("invalid ior");
                names[name]=int(materials.size()); materials.push_back(m);
            } else if(op=="contact-shadow" || op=="contact-geometry") {
                std::string name;
                if(!(in>>name) || !names.count(name)) throw std::runtime_error("unknown contact material");
                auto& mat=materials[names.at(name)];
                mat.contact=op=="contact-shadow";
                mat.geometricContact=!mat.contact;
            } else if(op=="cloth-albedo") {
                std::string name,mode,extra;
                if(!(in>>name>>mode) || !names.count(name) || (mode!="local" && mode!="paired") || (in>>extra))
                    throw std::runtime_error("cloth-albedo needs a material and local or paired");
                auto& m=materials[names.at(name)];
                if(m.detail!=18) throw std::runtime_error("cloth-albedo requires felt-walk");
                m.clothPairedAlbedo=mode=="paired";
            } else if(op=="cloth-frame") {
                std::string name,mode,extra;
                if(!(in>>name>>mode) || !names.count(name) || (mode!="fixed" && mode!="follow") || (in>>extra))
                    throw std::runtime_error("cloth-frame needs a material and fixed or follow");
                auto& m=materials[names.at(name)];
                if(m.detail!=18) throw std::runtime_error("cloth-frame requires felt-walk");
                m.clothFollowFrame=mode=="follow";
            } else if(op=="cloth-fold-degrees" || op=="cloth-turn-degrees") {
                std::string name,extra;
                int degrees;
                const bool turn=op=="cloth-turn-degrees";
                if(!(in>>name>>degrees) || !names.count(name) || degrees<1 || degrees>(turn ? 179 : 90) || (in>>extra))
                    throw std::runtime_error(op+" needs a material and integer degrees in "+(turn ? "1..179" : "1..90"));
                auto& m=materials[names.at(name)];
                if(m.detail!=18) throw std::runtime_error(op+" requires felt-walk");
                if(turn) m.clothTurnDegrees=uint8_t(degrees);
                else m.clothFoldDegrees=uint8_t(degrees);
            } else if(op=="cloth-axes") {
                std::string name,mode,extra;
                if(!(in>>name>>mode) || !names.count(name) || (mode!="uv" && mode!="orthogonal") || (in>>extra))
                    throw std::runtime_error("cloth-axes needs a material and uv or orthogonal");
                auto& m=materials[names.at(name)];
                if(m.detail!=14 && m.detail!=15 && m.detail!=18)
                    throw std::runtime_error("cloth-axes requires felt-diffusion, felt-shell or felt-walk");
                m.clothUvAxes=mode=="uv";
            } else if(op=="cloth-sigma-um") {
                std::string name,first,second,extra;
                if(!(in>>name>>first) || !names.count(name))
                    throw std::runtime_error("cloth-sigma-um needs a material and width");
                auto& m=materials[names.at(name)];
                if(m.detail!=14 && m.detail!=15 && m.detail!=18)
                    throw std::runtime_error("cloth-sigma-um requires felt-diffusion, felt-shell or felt-walk");
                auto width=[](const std::string& value) {
                    std::istringstream number(value);
                    int sigma;
                    char tail;
                    if(!(number>>sigma) || sigma<1 || sigma>32767 || (number>>tail))
                        throw std::runtime_error("cloth-sigma-um needs integer widths in 1..32767");
                    return uint16_t(sigma);
                };
                m.clothSigmaUm=width(first);
                m.clothCrossSigmaUm=(in>>second) ? width(second) : m.clothSigmaUm;
                if(in>>extra) throw std::runtime_error("cloth-sigma-um accepts at most two widths");
            } else if(op=="cloth-walk-edges") {
                std::string value,extra;
                if(!(in>>value) || (in>>extra))
                    throw std::runtime_error("cloth-walk-edges needs auto or an integer from 1 to 256");
                autoClothWalk=value=="auto";
                if(!autoClothWalk) {
                    int edges;
                    std::istringstream number(value);
                    if(!(number>>edges) || edges<1 || edges>256 || (number>>extra))
                        throw std::runtime_error("cloth-walk-edges needs auto or an integer from 1 to 256");
                    clothWalkEdges=unsigned(edges);
                }
            } else if(op=="cloth-rear-bounds") {
                std::string mode;
                if(!(in>>mode) || (mode!="on" && mode!="off"))
                    throw std::runtime_error("cloth-rear-bounds needs on or off");
                localClothBounds=mode=="on";
            } else if(op=="surface-detail") {
                std::string name,style;
                if(!(in>>name>>style) || !names.count(name)) throw std::runtime_error("invalid surface detail");
                auto& m=materials[names.at(name)];
                m.detail=style=="wood"?1:style=="linen"?2:style=="paint"?3:style=="pile"?4:style=="sky"?5:style=="fiber"?6:style=="panorama"?7:
                         style=="coat"?8:style=="weave"?9:style=="glazing"?10:style=="woven-uv"?11:style=="woven-pile"?12:
                         style=="felt-local"?13:style=="felt-diffusion"?14:style=="felt-shell"?15:
                         style=="pine-coat"?16:style=="measured-paint"?17:style=="felt-walk"?18:
                         style=="thin-leaf"?19:style=="satin-wood"?20:0;
                if(!m.detail || (m.detail==5 || m.detail==7 || m.detail==10)!=(m.kind==Kind::Light) ||
                   ((m.detail==6 || m.detail==9 || (m.detail>=11 && m.detail<=15) || m.detail==17 || m.detail==18) && m.finish!=Finish::Fabric) ||
                   ((m.detail==8 || m.detail==16 || m.detail==19 || m.detail==20) && m.finish!=Finish::Varnish) ||
                   ((m.detail==7 || m.detail==10) && m.albedoMap<0))
                    throw std::runtime_error("incompatible surface detail");
            } else if(op=="surface-optics") {
                std::string name,model;
                if(!(in>>name>>model) || !names.count(name))
                    throw std::runtime_error("surface-optics requires a known material and model");
                auto& m=materials[names.at(name)];
                if(!((model=="fiber-sheen" && m.finish==Finish::Fabric) ||
                     (model=="layered-wood" && m.finish==Finish::Varnish)))
                    throw std::runtime_error("fiber-sheen needs fabric, layered-wood needs varnish");
                m.surfaceOptics=true;
            } else if(op=="photometry") {
                std::string name,file;
                if(!(in>>name>>file) || !names.count(name))
                    throw std::runtime_error("photometry requires a known material and profile path");
                Material& material=materials[names.at(name)];
                if(material.kind!=Kind::Light || material.photometryOffset!=UINT32_MAX)
                    throw std::runtime_error("photometry requires a light material with no previous profile");
                fs::path full=file;
                if(full.is_relative()) full=fs::path(currentPath).parent_path()/full;
                std::ifstream profile(full,std::ios::binary);
                if(!profile) throw std::runtime_error("cannot open photometry profile: "+file);
                const char expected[8]={'R','T','P','H','O','T','1','\0'};
                char magic[8]{}; uint32_t horizontal=0,vertical=0;
                if(!profile.read(magic,sizeof(magic)) || !profile.read(reinterpret_cast<char*>(&horizontal),sizeof(horizontal)) ||
                   !profile.read(reinterpret_cast<char*>(&vertical),sizeof(vertical)) ||
                   std::memcmp(magic,expected,sizeof(expected))!=0 || horizontal!=360 || vertical!=91)
                    throw std::runtime_error("invalid renderer photometry profile header");
                size_t count=size_t(horizontal)*vertical;
                if(count>UINT32_MAX-photometryData.size())
                    throw std::runtime_error("photometry data exceeds 32-bit profile offsets");
                std::vector<float> values(count);
                if(!profile.read(reinterpret_cast<char*>(values.data()),std::streamsize(values.size()*sizeof(float))) ||
                   profile.peek()!=EOF || std::any_of(values.begin(),values.end(),[](float v){return !std::isfinite(v) || v<0;}))
                    throw std::runtime_error("invalid renderer photometry profile values");
                material.photometryOffset=uint32_t(photometryData.size());
                photometryData.insert(photometryData.end(),values.begin(),values.end());
            } else if(op=="uv-transform") {
                std::string name;
                if(!(in>>name) || !names.count(name)) throw std::runtime_error("uv-transform requires a known material");
                auto& m=materials[names.at(name)];
                if(!(in>>m.uvScale[0]>>m.uvScale[1]>>m.uvOffset[0]>>m.uvOffset[1]) ||
                   !std::isfinite(m.uvScale[0]) || !std::isfinite(m.uvScale[1]) ||
                   !std::isfinite(m.uvOffset[0]) || !std::isfinite(m.uvOffset[1]) ||
                   m.uvScale[0]==0 || m.uvScale[1]==0) throw std::runtime_error("invalid uv-transform");
            } else if(op=="box" || op=="cylinder") {
                std::string name;
                if(!(in>>name) || !names.count(name)) throw std::runtime_error("unknown material");
                int mat=names.at(name);
                Vec center=readVec(in);
                std::vector<Primitive> generated;
                if(op=="box") generated=scene_solids::box(mat,center,readVec(in));
                else {
                    double radius=0,height=0; int segments=0;
                    if(!(in>>radius>>height>>segments)) throw std::runtime_error("cylinder requires radius, height and segment count");
                    generated=scene_solids::cylinder(mat,center,radius,height,segments);
                }
                for(auto& p:generated) {
                    if(materials[mat].kind==Kind::Light) lights.push_back(int(primitives.size()));
                    primitives.push_back(std::move(p));
                }
            } else if(op=="sphere" || op=="quad" || op=="triangle") {
                std::string name; if(!(in>>name) || !names.count(name)) throw std::runtime_error("unknown material");
                Primitive p; p.material=names.at(name); p.p=readVec(in);
                if(op=="sphere") {
                    p.shape=Shape::Sphere;
                    if(!(in>>p.radius) || p.radius<=0 || !std::isfinite(p.radius)) throw std::runtime_error("invalid radius");
                    if(materials[p.material].kind==Kind::Light) throw std::runtime_error("sphere emitters are not supported; use quad, triangle or obj");
                } else {
                    p.shape=op=="triangle" ? Shape::Triangle : Shape::Quad; p.u=readVec(in); p.v=readVec(in);
                    if(length(cross(p.u,p.v))<=1e-12) throw std::runtime_error("degenerate quad");
                }
                if(materials[p.material].kind==Kind::Light) lights.push_back(int(primitives.size()));
                primitives.push_back(p);
            } else if(op=="obj") {
                std::string name,objFile;
                if(!(in>>name>>objFile) || !names.count(name))
                    throw std::runtime_error("obj requires a known material and a file path");
                int mat=names.at(name);
                size_t first=primitives.size();
                appendObjMesh(*this,mat,names,objFile,fs::path(currentPath).parent_path().string());
                std::string firstTransform;
                if(in>>firstTransform) {
                    std::array<double,12> transform{}; size_t pos=0;
                    try { transform[0]=std::stod(firstTransform,&pos); } catch(...) { pos=0; }
                    if(pos!=firstTransform.size() || !std::isfinite(transform[0])) throw std::runtime_error("OBJ transform requires 12 finite affine values");
                    for(size_t k=1;k<transform.size();++k) if(!(in>>transform[k]) || !std::isfinite(transform[k])) throw std::runtime_error("OBJ transform requires 12 finite affine values");
                    transformObjRange(*this,first,primitives.size(),transform);
                }
            } else if(op=="albedo-map") {
                std::string first,file; if(!(in>>first)) throw std::runtime_error("albedo-map requires a PFM path");
                int target=-1;
                if(names.count(first)) { target=names.at(first); if(!(in>>file)) throw std::runtime_error("material albedo-map requires a PFM path"); }
                else file=first;
                fs::path full=file; if(full.is_relative()) full=fs::path(currentPath).parent_path()/full;
                // Per-load only. Preserve independent scales and material properties.
                if(target>=0) {
                    auto cached=materialImages.find(full);
                    if(cached!=materialImages.end()) {
                        materials[target].albedoMap=cached->second;
                        std::string extra; if(in>>extra) throw std::runtime_error("unexpected trailing input");
                        continue;
                    }
                }
                if(target<0) {
                    auto image=readAlbedo(full.string());
                    albedoWidth=image.width; albedoHeight=image.height;
                    albedoPixels=std::move(image.pixels); albedoMips=std::move(image.mips);
                    albedoMipSize=std::move(image.mipSize);
                } else {
                    int id=int(materialImages.size());
                    if(deferredMaps) deferredMaps->push_back(full.string());
                    else materialAlbedoMaps.push_back(readAlbedo(full.string()));
                    materials[target].albedoMap=id;
                    materialImages.emplace(full,id);
                }
            } else if(op=="normal-map") {
                std::string file;
                if(!(in>>file)) throw std::runtime_error("normal-map requires a PFM path");
                fs::path full=file;
                if(full.is_relative()) full=fs::path(currentPath).parent_path()/full;
                std::vector<Vec> pixels; int mapWidth=0,mapHeight=0; double fileScale=1;
                if(!readPfm(full.string(),pixels,mapWidth,mapHeight,fileScale))
                    throw std::runtime_error("cannot read normal map: "+file);
                for(Vec& texel:pixels) {
                    if(texel.x<0 || texel.y<0 || texel.z<0 || texel.x>1 || texel.y>1 || texel.z>1)
                        throw std::runtime_error("normal map values must be in [0,1]");
                }
                normalPixels=std::move(pixels); normalWidth=mapWidth; normalHeight=mapHeight;
            } else if(op=="opacity-map") {
                std::string file;
                if(!(in>>file)) throw std::runtime_error("opacity-map requires a PFM path");
                fs::path full=file;
                if(full.is_relative()) full=fs::path(currentPath).parent_path()/full;
                std::vector<Vec> pixels; int mapWidth=0,mapHeight=0; double fileScale=1;
                if(!readPfm(full.string(),pixels,mapWidth,mapHeight,fileScale))
                    throw std::runtime_error("cannot read opacity map: "+file);
                opacityPixels.resize(pixels.size());
                for(size_t i=0;i<pixels.size();++i) {
                    double value=pixels[i].x;
                    if(value<0 || value>1 || !std::isfinite(value)) throw std::runtime_error("opacity map values must be in [0,1]");
                    opacityPixels[i]=float(value);
                }
                opacityWidth=mapWidth; opacityHeight=mapHeight;
            } else if(op=="env") {
                Vec c=readVec(in);
                if(c.x<0 || c.y<0 || c.z<0) throw std::runtime_error("invalid environment color");
                envColor=c; envPixels.clear(); envWidth=envHeight=0; envScale=1;
            } else if(op=="envmap") {
                std::string file;
                if(!(in>>file)) throw std::runtime_error("envmap requires a file path");
                double requested=1;
                std::string scaleToken;
                if(in>>scaleToken) {
                    size_t pos=0;
                    try { requested=std::stod(scaleToken,&pos); } catch(...) { pos=0; }
                    if(pos!=scaleToken.size() || !(requested>0) || !std::isfinite(requested))
                        throw std::runtime_error("invalid envmap scale");
                }
                fs::path full=file;
                if(full.is_relative()) full=fs::path(currentPath).parent_path()/full;
                std::vector<Vec> pixels; int mapWidth=0,mapHeight=0; double fileScale=1;
                if(!readPfm(full.string(),pixels,mapWidth,mapHeight,fileScale))
                    throw std::runtime_error("cannot read envmap: "+file);
                envPixels=std::move(pixels);
                envWidth=mapWidth; envHeight=mapHeight;
                envScale=requested;
                envColor=Vec{};
            } else throw std::runtime_error("unknown command");
            std::string extra; if(in>>extra) throw std::runtime_error("unexpected trailing input");
            // Legacy unnamed scenes need no per-primitive strings. If an
            // object name appears later, backfill earlier primitives first.
            if(!currentObject.empty() || !primitiveObjects.empty()) primitiveObjects.resize(primitives.size(),currentObject);
        } catch(const std::exception& e) {
            throw std::runtime_error(currentPath+":"+std::to_string(lineNo)+": "+e.what());
        }
    }
    materialNames.resize(materials.size());
    for(const auto& entry:names) materialNames.at(entry.second)=entry.first;
    if(!camera || !size || primitives.empty()) throw std::runtime_error("scene needs camera, size and geometry");
    std::unordered_set<std::string> sceneObjects;
    if(!linkRules.empty() || !objectSets.empty())
        sceneObjects.insert(primitiveObjects.begin(),primitiveObjects.end());
    // Resolve nested sets once, before assigning light groups.  Bound both
    // depth and total cached memberships to avoid a pathological input DAG.
    constexpr size_t maxSetDepth=64,maxSetMemberships=4u*1024u*1024u;
    size_t prefixMemberships=0;
    for(const auto& entry:objectSetPrefixes) {
        auto& members=objectSets.at(entry.first);
        for(const auto& object:sceneObjects) if(!object.empty() && object.compare(0,entry.second.size(),entry.second)==0) {
            if(++prefixMemberships>maxSetMemberships) throw std::runtime_error("object-set expansion exceeds membership limit");
            members.insert(object);
        }
        if(members.empty()) throw std::runtime_error("object-set-prefix matches no objects: "+entry.first);
    }
    size_t setMemberships=0;
    std::unordered_map<std::string,unsigned> setState;
    std::unordered_map<std::string,size_t> setHeights;
    std::unordered_map<std::string,std::unordered_set<std::string>> resolvedSets;
    std::function<void(const std::string&,size_t)> resolveSet;
    resolveSet=[&](const std::string& name,size_t depth) {
        if(depth>maxSetDepth) throw std::runtime_error("object-set nesting exceeds 64 levels");
        if(setState[name]==1) throw std::runtime_error("object-set cycle: "+name);
        if(setState[name]==2) {
            if(depth-1+setHeights.at(name)>maxSetDepth) throw std::runtime_error("object-set nesting exceeds 64 levels");
            return;
        }
        setState[name]=1;
        auto& output=resolvedSets[name];
        size_t height=1;
        for(const auto& member:objectSets.at(name)) {
            const bool direct=sceneObjects.count(member)!=0;
            const auto nested=member.empty() || member[0]!='@' ? objectSets.end() : objectSets.find(member.substr(1));
            if(direct && nested!=objectSets.end()) throw std::runtime_error("ambiguous object-set member: "+member);
            if(direct) {
                if(output.insert(member).second && ++setMemberships>maxSetMemberships)
                    throw std::runtime_error("object-set expansion exceeds membership limit");
            } else if(nested!=objectSets.end()) {
                resolveSet(nested->first,depth+1);
                height=std::max(height,size_t(1)+setHeights.at(nested->first));
                for(const auto& item:resolvedSets.at(nested->first))
                    if(output.insert(item).second && ++setMemberships>maxSetMemberships)
                        throw std::runtime_error("object-set expansion exceeds membership limit");
            } else throw std::runtime_error("unknown object or nested object-set in object-set "+name+": "+member);
        }
        setHeights[name]=height;
        setState[name]=2;
    };
    for(const auto& entry:objectSets) resolveSet(entry.first,1);
    objectSets=std::move(resolvedSets);
    if(!linkRules.empty()) {
        if(medium.enabled) throw std::runtime_error("light/shadow linking currently requires surface-only scenes");
        std::unordered_map<std::string,unsigned> lightGroups;
        lightLinkBits.resize(primitives.size());
        // Unreferenced lights always illuminate and cast shadows, so they do
        // not need a bit. This keeps large scenes with a few link rules from
        // exhausting the mask merely because they contain many emitters.
        std::unordered_set<std::string> namedLights;
        for(int id:lights) if(!primitiveObjects.at(size_t(id)).empty())
            namedLights.insert(primitiveObjects.at(size_t(id)));
        // Expand a set on the light side into ordinary rules before building
        // the shared CPU/DXR masks. The direct @-prefixed light syntax remains
        // valid unless a set with the same name would make it ambiguous.
        std::vector<LinkRule> expandedRules;
        for(const auto& rule:linkRules) {
            const bool direct=namedLights.find(rule.light)!=namedLights.end();
            auto set=rule.light.empty() || rule.light[0]!='@' ? objectSets.end() : objectSets.find(rule.light.substr(1));
            if(direct && set!=objectSets.end())
                throw std::runtime_error("ambiguous light object and object-set: "+rule.light);
            if(direct) {
                expandedRules.push_back(rule);
            } else if(set!=objectSets.end()) {
                if(set->second.size()>expandedRules.max_size()-expandedRules.size())
                    throw std::runtime_error("too many expanded light link rules");
                for(const auto& member:set->second) {
                    if(namedLights.find(member)==namedLights.end())
                        throw std::runtime_error("object-set contains non-light object: "+member);
                    auto expanded=rule;
                    expanded.light=member;
                    expandedRules.push_back(std::move(expanded));
                }
            } else {
                throw std::runtime_error("unknown named light object or light object-set: "+rule.light);
            }
        }
        linkRules=std::move(expandedRules);
        for(const auto& rule:linkRules) {
            if(namedLights.find(rule.light)==namedLights.end())
                throw std::runtime_error("unknown named light object: "+rule.light);
            if(lightGroups.find(rule.light)==lightGroups.end()) {
                if(lightGroups.size()>=UINT32_MAX-1u) throw std::runtime_error("too many linked light groups");
                lightGroups.emplace(rule.light,unsigned(lightGroups.size()));
            }
        }
        linkWordCount=(lightGroups.size()+63)/64;
        // Both CPU bitsets together are bounded before multiplication.
        constexpr size_t maxLinkBytes=size_t(1024)*1024*1024;
        if(linkWordCount && primitives.size()>maxLinkBytes/(2*sizeof(uint64_t))/linkWordCount)
            throw std::runtime_error("light linking masks exceed 1 GiB");
        lightLinkGroup.assign(primitives.size(),UINT32_MAX);
        lightLinkWords.assign(primitives.size()*linkWordCount,~uint64_t(0));
        shadowLinkWords.assign(primitives.size()*linkWordCount,~uint64_t(0));
        for(int id:lights) {
            auto group=lightGroups.find(primitiveObjects.at(size_t(id)));
            if(group!=lightGroups.end()) {
                lightLinkGroup[size_t(id)]=group->second;
                if(group->second<64) lightLinkBits[size_t(id)]=uint64_t(1)<<group->second;
            }
        }
        lightLinkMasks.assign(primitives.size(),~uint64_t(0));
        shadowLinkMasks.assign(primitives.size(),~uint64_t(0));
        for(const auto& rule:linkRules) {
            auto light=lightGroups.find(rule.light);
            if(light==lightGroups.end()) throw std::runtime_error("unknown named light object: "+rule.light);
            if(!rule.object.empty() && rule.object[0]=='@' &&
               sceneObjects.find(rule.object)!=sceneObjects.end() && objectSets.find(rule.object.substr(1))!=objectSets.end())
                throw std::runtime_error("ambiguous linked object and object-set: "+rule.object);
            if(sceneObjects.find(rule.object)==sceneObjects.end()) {
                if(rule.object.empty() || rule.object[0]!='@')
                    throw std::runtime_error("unknown linked object: "+rule.object);
                if(objectSets.find(rule.object.substr(1))==objectSets.end())
                    throw std::runtime_error("unknown linked object-set: "+rule.object);
            }
            if(rule.include) {
                auto& words=rule.shadow?shadowLinkWords:lightLinkWords;
                uint64_t bit=uint64_t(1)<<(light->second%64);
                for(size_t i=0;i<primitives.size();++i) words[i*linkWordCount+light->second/64]&=~bit;
            }
        }
        for(bool include:{true,false}) for(const auto& rule:linkRules) if(rule.include==include) {
            unsigned group=lightGroups.at(rule.light);
            uint64_t bit=uint64_t(1)<<(group%64);
            auto& words=rule.shadow?shadowLinkWords:lightLinkWords;
            const auto direct=sceneObjects.find(rule.object)!=sceneObjects.end();
            const auto* members=direct?nullptr:&objectSets.at(rule.object.substr(1));
            for(size_t i=0;i<primitives.size();++i) if(direct ? primitiveObjects[i]==rule.object : members->count(primitiveObjects[i])!=0) {
                auto& word=words[i*linkWordCount+group/64];
                if(include) word|=bit; else word&=~bit;
            }
        }
        for(size_t i=0;i<primitives.size();++i) {
            lightLinkMasks[i]=lightLinkWords[i*linkWordCount];
            shadowLinkMasks[i]=shadowLinkWords[i*linkWordCount];
        }
    }
    for(int id:lights) {
        const auto& p=primitives[id];
        if(materials[p.material].photometryOffset!=UINT32_MAX && p.shape!=Shape::Quad)
            throw std::runtime_error("photometric light profiles require quad emitters");
    }
    classifyCloth(*this);
    if(localClothBounds) loadClothRear(*this);
    else { buildClothEdges(*this); resolveClothWalkLimits(*this); }
}


static double paneFresnel(double mu) {
    return .04+.96*std::pow(1-std::clamp(mu,0.,1.),5);
}
Vec Scene::emissionRadiance(int primitive,Vec outgoing) const {
    const auto& p=primitives.at(size_t(primitive));
    const auto& material=materials.at(size_t(p.material));
    if(material.detail==7 || material.detail==10) {
        double u=.5+std::atan2(outgoing.x,outgoing.z)/(2*pi);
        double v=.5+std::asin(std::clamp(outgoing.y,-1.,1.))/pi;
        double f=material.detail==10 ? paneFresnel(dot(unit(cross(p.u,p.v)),outgoing)) : 0;
        return material.color*sampleAlbedo(material.albedoMap,u,std::clamp(v,.001,.999),0)*((1-f)/(1+f));
    }
    if(material.detail==5) {
        double t=std::clamp(.5-2.4*outgoing.y,0.,1.);
        return material.color*(Vec{1,.91,.78}*(1-t)+Vec{.48,.68,1}*t)*(.36+.64*t);
    }
    if(material.photometryOffset==UINT32_MAX) return material.color;
    if(p.shape!=Shape::Quad) return {};
    Vec normal=unit(cross(p.u,p.v));
    outgoing=unit(outgoing);
    double cosine=dot(normal,outgoing);
    if(!(cosine>0)) return {};
    Vec u=p.u-normal*dot(p.u,normal);
    u=unit(u);
    Vec v=p.v-normal*dot(p.v,normal);
    v=v-u*dot(v,u);
    v=unit(v);
    double gamma=std::acos(std::clamp(cosine,0.0,1.0))*180.0/pi;
    double horizontal=std::atan2(dot(outgoing,v),dot(outgoing,u))*180.0/pi;
    if(horizontal<0) horizontal+=360.0;
    int c0=int(std::floor(horizontal))%360, c1=(c0+1)%360;
    int g0=std::min(89,int(std::floor(gamma))), g1=g0+1;
    double tc=horizontal-std::floor(horizontal), tg=gamma-g0;
    constexpr size_t verticalCount=91;
    size_t offset=material.photometryOffset;
    auto at=[&](int c,int g) { return double(photometryData.at(offset+size_t(c)*verticalCount+size_t(g))); };
    double a=at(c0,g0)*(1-tg)+at(c0,g1)*tg;
    double b=at(c1,g0)*(1-tg)+at(c1,g1)*tg;
    return material.color*((1-tc)*a+tc*b);
}

void Scene::build() {
    const char* scan=std::getenv("RT_SHADOW_SCAN");
    shadowScan=scan && *scan=='2'?2u:scan && *scan=='1'?1u:0u;
    ShadowCandidates candidates(true);
    ++buildRevision;
#ifdef RT_WITH_EMBREE
    embree.reset();
#endif
    segments.prefix.clear();
    leafFaces.clear(); leafKeys.clear(); leanLeaves.clear(); leafMasks.clear(); branchSlabs.clear();
    faceData.clear(); faceIndex.clear();
    if(cacheFaces) {
        faceIndex.resize(primitives.size(),-1);
        for(size_t i=0;i<primitives.size();i++) {
            const auto& p=primitives[i];
            if(p.shape==Shape::Sphere) continue;
            Vec cr=cross(p.u,p.v);
            double len=std::sqrt(dot(cr,cr));
            if(!(len>0)) continue;
            double uu=dot(p.u,p.u), uv=dot(p.u,p.v), vv=dot(p.v,p.v);
            faceIndex[i]=int(faceData.size());
            faceData.push_back({cr,cr/len,uu,uv,vv,uu*vv-uv*uv});
        }
    }
    packetByFirst.clear(); sphereBlocks.clear();
    nodes.clear(); packed.clear(); gridNodes.clear(); compactNodes.clear(); tiledNodes.clear(); quantizedNodes.clear(); order.resize(primitives.size()); if(candidates.fused) {
        for(unsigned i=0;i<order.size();++i) {
            order[i]=i;
            candidates.visit(*this,i);
        }
    } else std::iota(order.begin(),order.end(),0);
    shadowAux=shadowEight(*this,true,&candidates);
    bvhStats={};
    intervalBounds=false;
    leafBits=bvhBuild.leafSize>4 ? 3 : 2;
    prepareLights();
    if(!order.empty()) {
        buildNode(0,int(order.size()));
        if(eight) {
            intervalBounds=IntervalRay8::supported(nodes[0].box);
            if(avx && !hasAvx2()) avx=false;
            if(compact) inlineLeaves=true;
            if(inlineLeaves && order.size()>(1u<<(31-leafBits))) throw std::runtime_error("Inline BVH8 index overflow");
            if(bvhBuild.packCost>=0) packByArea();
            else pack8(0);
            if(inlineLeaves) std::vector<Node>().swap(nodes);
            if(compact) {
                // Streaming packing already wrote compact nodes. The
                // reference builder and stack fallback still use Node8.
                if(!packed.empty()) {
                    compactNodes.resize(packed.size());
                    for(size_t i=0;i<packed.size();i++) {
                        auto& dst=compactNodes[i]; const auto& src=packed[i];
                        dst.count=src.count;
                        for(int j=0;j<src.count;j++) {
                            dst.child[j]=src.child[j];
                            for(int a=0;a<3;a++) {
                                dst.lo[a][j]=detail::outward(src.lo[a][j],true);
                                dst.hi[a][j]=detail::outward(src.hi[a][j],false);
                            }
                        }
                    }
                    std::vector<Node8>().swap(packed);
                }
                if(tileBvh) {
                    makeTiledNodes();
                    std::vector<Small8>().swap(compactNodes);
                }
            }
            if(sphereMode && avx) packSpheres();
        }
    }
}
void Scene::prepareLights() {
    emitterCdf.clear();
    lightTree.clear(); leafPosition.clear(); cutLights.clear();
    lightInfo.clear(); lightGeometry.clear(); lightPowers.clear(); lightCdf.clear(); lightIndices.assign(primitives.size(),-1);
    if(cacheLightGeometry) lightGeometry.reserve(lights.size());
    double totalPower=0;
    for(size_t i=0;i<lights.size();++i) {
        int id=lights[i]; const auto& p=primitives.at(id);
        Vec c=materials.at(p.material).color;
        Vec areaVector=cross(p.u,p.v);
        double area=p.shape==Shape::Sphere ? p.area() : length(areaVector)*(p.shape==Shape::Triangle ? 0.5 : 1.0);
        double power=area*(0.2126*c.x+0.7152*c.y+0.0722*c.z);
        lightInfo.push_back({p.center(),unit(areaVector),power});
        if(cacheLightGeometry) lightGeometry.push_back({areaVector,area});
        lightIndices[id]=int(i); totalPower+=power;
    }
    double cumulative=0;
    for(const auto& light:lightInfo) {
        double p=totalPower>0 && std::isfinite(totalPower) ? light.power/totalPower : 1.0/lights.size();
        lightPowers.push_back(p); cumulative+=p; lightCdf.push_back(cumulative);
    }
    if(!lightCdf.empty()) lightCdf.back()=1;
}
Vec Scene::sampleAlbedo(double u,double v) const { return sampleAlbedo(-1,u,v,0); }
Vec Scene::sampleAlbedo(int map,double u,double v,double lod) const {
    const std::vector<std::vector<Vec>>* mips=&albedoMips;
    const std::vector<std::array<int,2>>* sizes=&albedoMipSize;
    if(map>=0 && size_t(map)<materialAlbedoMaps.size()) { mips=&materialAlbedoMaps[map].mips; sizes=&materialAlbedoMaps[map].mipSize; }
    if(mips->empty()) return {1,1,1};
    auto level=[&](int li) {
        li=std::clamp(li,0,int(mips->size())-1); int width=(*sizes)[li][0],height=(*sizes)[li][1];
        const auto& pixels=(*mips)[li]; double x=(u-std::floor(u))*width-.5,y=(v-std::floor(v))*height-.5;
        int x0=int(std::floor(x)),y0=int(std::floor(y)); double fx=x-x0,fy=y-y0;
        const int x0w=x0<0 ? width-1 : x0;
        const int x1w=x0+1>=width ? 0 : x0+1;
        const int y0w=y0<0 ? height-1 : y0;
        const int y1w=y0+1>=height ? 0 : y0+1;
        Vec a=pixels[size_t(y0w)*width+x0w]*(1-fx)+pixels[size_t(y0w)*width+x1w]*fx;
        Vec b=pixels[size_t(y1w)*width+x0w]*(1-fx)+pixels[size_t(y1w)*width+x1w]*fx;
        return a*(1-fy)+b*fy;
    };
    lod=std::clamp(lod,0.,double(mips->size()-1)); int lo=int(std::floor(lod));
    // At an exact mip level the second bilinear footprint has zero weight.
    // For finite mip values this removes an unused bilinear footprint.
    if(lod==lo) return level(lo);
    return level(lo)*(1-(lod-lo))+level(lo+1)*(lod-lo);
}
Vec Scene::sampleAlbedoStochastic(int map,double u,double v,double lod,double levelSample,double xSample,double ySample) const {
    const std::vector<std::vector<Vec>>* mips=&albedoMips;
    const std::vector<std::array<int,2>>* sizes=&albedoMipSize;
    if(map>=0 && size_t(map)<materialAlbedoMaps.size()) { mips=&materialAlbedoMaps[map].mips; sizes=&materialAlbedoMaps[map].mipSize; }
    if(mips->empty()) return {1,1,1};
    lod=std::clamp(lod,0.,double(mips->size()-1));
    int lo=int(std::floor(lod));
    int li=std::min(lo+int(levelSample<lod-lo),int(mips->size()-1));
    const int width=(*sizes)[li][0],height=(*sizes)[li][1];
    double x=(u-std::floor(u))*width-.5,y=(v-std::floor(v))*height-.5;
    const int x0=int(std::floor(x)),y0=int(std::floor(y));
    int ix=x0+int(xSample<x-x0),iy=y0+int(ySample<y-y0);
    // The bilinear footprint can only reach [-1,width] (and likewise for
    // height), so one conditional wrap preserves repeat addressing without
    // the pair of integer remainder operations. This also covers 1x1 maps.
    if(ix<0) ix+=width; else if(ix>=width) ix-=width;
    if(iy<0) iy+=height; else if(iy>=height) iy-=height;
    return (*mips)[li][size_t(iy)*width+ix];
}
double Scene::albedoLod(int map,const Primitive& primitive,const Material& material,double coneRadius) const {
    int width=albedoWidth,height=albedoHeight;
    if(map>=0 && size_t(map)<materialAlbedoMaps.size()) { width=materialAlbedoMaps[map].width; height=materialAlbedoMaps[map].height; }
    if(width<=0 || height<=0 || coneRadius<=0) return 0;
    double density=0;
    if(primitive.shape==Shape::Sphere) {
        density=std::max(width*std::abs(material.uvScale[0])/(2*pi*primitive.radius),height*std::abs(material.uvScale[1])/(pi*primitive.radius));
    } else {
        double det=primitive.uvU[0]*primitive.uvV[1]-primitive.uvU[1]*primitive.uvV[0];
        if(std::abs(det)>1e-20) {
            Vec du=(primitive.u*primitive.uvV[1]-primitive.v*primitive.uvU[1])/det;
            Vec dv=(primitive.v*primitive.uvU[0]-primitive.u*primitive.uvV[0])/det;
            density=std::max(width*std::abs(material.uvScale[0])/std::max(length(du),1e-20),height*std::abs(material.uvScale[1])/std::max(length(dv),1e-20));
        }
    }
    return std::clamp(std::log2(std::max(1.,2*coneRadius*density)),0.,std::log2(double(std::max(width,height))));
}
Vec Scene::sampleNormal(double u,double v) const {
    if(normalPixels.empty()) return {.5,.5,1};
    u-=std::floor(u); v-=std::floor(v);
    double x=u*normalWidth-.5,y=v*normalHeight-.5;
    int x0=int(std::floor(x)),y0=int(std::floor(y)); double fx=x-x0,fy=y-y0;
    // u and v are in [0,1), so each bilinear footprint crosses at most one
    // repeat seam. Wrap the two indices per axis once, then reuse them for
    // all four texels.
    const int x0w=x0<0 ? normalWidth-1 : x0;
    const int x1w=x0+1>=normalWidth ? 0 : x0+1;
    const int y0w=y0<0 ? normalHeight-1 : y0;
    const int y1w=y0+1>=normalHeight ? 0 : y0+1;
    Vec a=normalPixels[size_t(y0w)*size_t(normalWidth)+size_t(x0w)]*(1-fx)+
          normalPixels[size_t(y0w)*size_t(normalWidth)+size_t(x1w)]*fx;
    Vec b=normalPixels[size_t(y1w)*size_t(normalWidth)+size_t(x0w)]*(1-fx)+
          normalPixels[size_t(y1w)*size_t(normalWidth)+size_t(x1w)]*fx;
    return a*(1-fy)+b*fy;
}
Vec Scene::sampleNormalStochastic(double u,double v,double xSample,double ySample) const {
    if(normalPixels.empty()) return {.5,.5,1};
    const double x=(u-std::floor(u))*normalWidth-.5,y=(v-std::floor(v))*normalHeight-.5;
    const int x0=int(std::floor(x)),y0=int(std::floor(y));
    int ix=x0+int(xSample<x-x0),iy=y0+int(ySample<y-y0);
    if(ix<0) ix+=normalWidth; else if(ix>=normalWidth) ix-=normalWidth;
    if(iy<0) iy+=normalHeight; else if(iy>=normalHeight) iy-=normalHeight;
    return normalPixels[size_t(iy)*size_t(normalWidth)+size_t(ix)];
}
double Scene::sampleOpacity(double u,double v) const {
    if(opacityPixels.empty()) return 1;
    u-=std::floor(u); v-=std::floor(v);
    double x=u*opacityWidth-.5,y=v*opacityHeight-.5;
    int x0=int(std::floor(x)),y0=int(std::floor(y)); double fx=x-x0,fy=y-y0;
    const int x0w=x0<0 ? opacityWidth-1 : x0;
    const int x1w=x0+1>=opacityWidth ? 0 : x0+1;
    const int y0w=y0<0 ? opacityHeight-1 : y0;
    const int y1w=y0+1>=opacityHeight ? 0 : y0+1;
    double a=double(opacityPixels[size_t(y0w)*size_t(opacityWidth)+size_t(x0w)])*(1-fx)+
             double(opacityPixels[size_t(y0w)*size_t(opacityWidth)+size_t(x1w)])*fx;
    double b=double(opacityPixels[size_t(y1w)*size_t(opacityWidth)+size_t(x0w)])*(1-fx)+
             double(opacityPixels[size_t(y1w)*size_t(opacityWidth)+size_t(x1w)])*fx;
    return a*(1-fy)+b*fy;
}
bool Scene::hasEnv() const {
    return !envPixels.empty() || maxcomp(envColor)>0;
}
Vec Scene::envRadiance(Vec direction) const {
    if(envPixels.empty()) return envColor;
    Vec d=unit(direction);
    double u=0.5+std::atan2(d.z,d.x)/(2*pi);
    double v=std::acos(std::clamp(d.y,-1.0,1.0))/pi;
    double x=u*envWidth-.5,y=v*envHeight-.5;
    int ix=int(std::floor(x)),iy=int(std::floor(y));
    double fx=x-ix,fy=y-iy;
    auto at=[&](int px,int py) {
        px=(px%envWidth+envWidth)%envWidth;
        py=std::clamp(py,0,envHeight-1);
        return envPixels[size_t(py)*size_t(envWidth)+size_t(px)];
    };
    return ((at(ix,iy)*(1-fx)+at(ix+1,iy)*fx)*(1-fy)+
            (at(ix,iy+1)*(1-fx)+at(ix+1,iy+1)*fx)*fy)*envScale;
}
Box Scene::decode(const QuantizedNode& node) const {
    double lo[3],hi[3];
    for(int i=0;i<3;++i) {
        double a=quantizationBounds.lo[i], b=quantizationBounds.hi[i], extent=b-a;
        lo[i]=node.lo[i]==0 ? a : std::nextafter(a+extent*(double(node.lo[i])/65535.0),-INFINITY);
        hi[i]=node.hi[i]==65535 ? b : std::nextafter(a+extent*(double(node.hi[i])/65535.0),INFINITY);
    }
    Box box; box.lo={lo[0],lo[1],lo[2]}; box.hi={hi[0],hi[1],hi[2]}; return box;
}
void Scene::quantize() {
    if(nodes.empty()) return;
    quantizationBounds=nodes[0].box;
    quantizedNodes.resize(nodes.size());
    for(size_t j=0;j<nodes.size();++j) {
        const Node& n=nodes[j]; auto& q=quantizedNodes[j];
        q.left=n.left; q.right=n.right; q.begin=n.begin; q.end=n.end;
        for(int i=0;i<3;++i) {
            double a=quantizationBounds.lo[i], extent=quantizationBounds.hi[i]-a;
            double l=extent>0 ? (n.box.lo[i]-a)/extent*65535.0 : 0;
            double h=extent>0 ? (n.box.hi[i]-a)/extent*65535.0 : 65535;
            q.lo[i]=uint16_t(std::clamp(std::floor(l),0.0,65535.0));
            q.hi[i]=uint16_t(std::clamp(std::ceil(h),0.0,65535.0));
        }
        // Check the decoded endpoints against the original bounds in floating point.
        for(int i=0;i<3;++i) {
            while(decode(q).lo[i]>n.box.lo[i] && q.lo[i]>0) --q.lo[i];
            while(decode(q).hi[i]<n.box.hi[i] && q.hi[i]<65535) ++q.hi[i];
            Box b=decode(q);
            if(b.lo[i]>n.box.lo[i] || b.hi[i]<n.box.hi[i]) throw std::runtime_error("Non-conservative BVH encoding");
        }
    }
    std::vector<Node>().swap(nodes);
}
// Compare 15 cuts per axis. The traversal term and parent area are
// constant because all variants use the same four-primitive leaf limit.
bool Scene::hasAvx2() {
#if defined(_MSC_VER) && defined(_M_X64)
    int reg[4];
    __cpuid(reg,0);
    if(reg[0]<7) return false;
    __cpuidex(reg,1,0);
    if((reg[2]&0x18000000)!=0x18000000 || (_xgetbv(0)&6)!=6) return false;
    __cpuidex(reg,7,0);
    return (reg[1]&32)!=0;
#elif defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
    return __builtin_cpu_supports("avx2");
#else
    return false;
#endif
}

void Scene::buildLightTree() {
    lightTree.clear();
    cutLights.clear();
    leafPosition.resize(lights.size());
    if(lights.empty()) return;
    if(lightInfo.size()!=lights.size()) throw std::logic_error("Prepare light data before building tree");
    std::vector<int> perm(lights.size());
    std::iota(perm.begin(),perm.end(),0);
    auto build=[&](auto&& self,int first,int end)->Box {
        int id=int(lightTree.size());
        lightTree.emplace_back();
        LightBranch node{};
        Box centers,bounds;
        for(int i=first;i<end;i++) {
            auto& source=lightInfo[perm[i]];
            centers.add(source.center);
            node.normal=node.normal+source.normal*source.power;
            node.power+=source.power;
        }
        if(node.power>0) node.normal=node.normal/node.power;
        if(end-first==1) {
            node.index=perm[first];
            leafPosition[node.index]=first;
            bounds=primitives[lights[node.index]].bounds();
        } else {
            Vec span=centers.hi-centers.lo;
            int axis=span.y>span.x ? 1:0;
            if(span.z>span[axis]) axis=2;
            int mid=(first+end)/2;
            std::nth_element(perm.begin()+first,perm.begin()+mid,perm.begin()+end,[&](int a,int b){
                double x=lightInfo[a].center[axis],y=lightInfo[b].center[axis];
                return x==y ? a<b : x<y;
            });
            node.split=mid;
            node.left=int(lightTree.size());
            Box leftBounds=self(self,first,mid);
            node.right=int(lightTree.size());
            Box rightBounds=self(self,mid,end);
            // Primitive bounds are evaluated at leaves; child unions give the
            // same exact axis-aligned extent without rescanning descendants.
            bounds.add(leftBounds);
            bounds.add(rightBounds);
        }
        node.center=(bounds.hi+bounds.lo)*.5;
        Vec radius=bounds.hi-node.center;
        node.radius2=dot(radius,radius);
        lightTree[id]=node;
        return bounds;
    };
    build(build,0,int(perm.size()));
    if(cutRadiusRatio>0) cutLights=std::move(perm);
}

// target<0 draws a leaf. Otherwise reconstruct its probability along the same path.
int Scene::walkLightTree(Vec from,int target,double u,double& pdf,Stats* stats) const {
    auto score=[&](const LightBranch& node) {
        Vec delta=from-node.center;
        double d2=std::max(1e-12,dot(delta,delta));
        return node.power*(.05+std::max(0.,dot(node.normal,delta)/std::sqrt(d2)))/(d2+node.radius2);
    };
    pdf=1;
    int id=0;
    if(lightTree[0].power==0) {
        while(true) {
            const auto& node=lightTree[size_t(id)];
            if(node.index>=0) return node.index;
            constexpr double p=.5;
            bool left=target<0 ? u<p : leafPosition[target]<node.split;
            if(target<0) u=left ? u/p : (u-p)/(1-p);
            pdf*=left ? p : 1-p;
            if(stats) stats->lightWeightEvaluations+=2;
            id=left ? node.left : node.right;
        }
    }
    int first=0,end=int(lights.size());
    while(true) {
        const auto& node=lightTree.at(id);
        if(node.index>=0) return node.index;
        // Sample a new representative each time. The inverse walk must stop
        // on precisely the same cut and use the same conditional density.
        if(!cutLights.empty()) {
            Vec delta=from-node.center;
            if(node.radius2<=cutRadiusRatio*cutRadiusRatio*dot(delta,delta)) {
                int count=end-first;
                pdf/=count;
                return target>=0 ? target : cutLights[first+std::min(int(u*count),count-1)];
            }
        }
        double a=score(lightTree[node.left]),b=score(lightTree[node.right]);
        double p=a+b>0 && std::isfinite(a+b) ? .05+.90*a/(a+b) : .5;
        if(stats) stats->lightWeightEvaluations+=2;
        bool left=target<0 ? u<p : leafPosition[target]<node.split;
        if(target<0) u=left ? u/p : (u-p)/(1-p);
        pdf*=left ? p : 1-p;
        if(left) end=node.split; else first=node.split;
        id=left ? node.left : node.right;
    }
}

void ClearSegments::build(const Scene& scene) {
    prefix.clear();
    if(scene.medium.enabled || scene.lights.empty()) return;
    const double plane=scene.primitives[scene.lights.front()].p.y;
    Box world;
    for(const auto& p:scene.primitives) {
        world.add(p.bounds());
        if(scene.materials[p.material].kind==Kind::Light &&
            (p.shape!=Shape::Quad || p.p.y!=plane || p.u.y!=0 || p.v.y!=0)) return;
    }
    if(maxcomp(world.hi)>8 || maxcomp(-world.lo)>8 ||
       world.hi.x-world.lo.x<.1 || world.hi.z-world.lo.z<.1) return;
    // Primitive boxes have a 1e-8 pad. Exclude only outer boundary strips.
    double floor=world.lo.y+4e-6;
    data={world.lo.x+4e-6,world.lo.z+4e-6,world.hi.x-4e-6,world.hi.z-4e-6,
          floor,floor,side/(world.hi.x-world.lo.x),side/(world.hi.z-world.lo.z)};
    constexpr int stride=side+1;
    prefix.assign(stride*stride,0);
    for(const auto& p:scene.primitives) {
        if(scene.materials[p.material].kind==Kind::Light) continue;
        Box b=p.bounds();
        if(b.hi.y<=world.lo.y+1e-7 || b.hi.x<=world.lo.x+1e-7 || b.hi.z<=world.lo.z+1e-7 ||
           b.lo.x>=world.hi.x-1e-7 || b.lo.z>=world.hi.z-1e-7) continue;
        if(b.lo.y>plane+1e-4) continue;
        data[5]=std::max(data[5],b.hi.y+1e-4);
        auto bin=[&](double v,int a){return std::clamp(int((v-data[a])*data[a+6]),0,side-1);};
        for(int z=bin(b.lo.z-1e-4,1);z<=bin(b.hi.z+1e-4,1);z++)
            for(int x=bin(b.lo.x-1e-4,0);x<=bin(b.hi.x+1e-4,0);x++)
                prefix[(z+1)*stride+x+1]=1;
    }
    for(int z=1;z<=side;z++) for(int x=1;x<=side;x++) {
        int i=z*stride+x;
        prefix[i]+=prefix[i-1]+prefix[i-stride]-prefix[i-stride-1];
    }
}
bool ClearSegments::clear(Vec a,Vec b,double distance) const {
    if(prefix.empty() || b.y-a.y<=.25*distance || a.y<=data[4] ||
       std::min(a.x,b.x)<=data[0] || std::min(a.z,b.z)<=data[1] ||
       std::max(a.x,b.x)>=data[2] || std::max(a.z,b.z)>=data[3]) return false;
    if(a.y>data[5]) return true;
    Vec c=a+(b-a)*std::min(1.,(data[5]-a.y)/(b.y-a.y));
    auto bin=[&](double v,int axis){return std::clamp(int((v-data[axis])*data[6+axis]),0,side-1);};
    int l=bin(std::min(a.x,c.x),0),r=bin(std::max(a.x,c.x),0)+1;
    int t=bin(std::min(a.z,c.z),1)*(side+1),u=(bin(std::max(a.z,c.z),1)+1)*(side+1);
    return prefix[u+r]+prefix[t+l]==prefix[t+r]+prefix[u+l];
}

// Each interval is an integer number of 23-bit Sobol bins. Leave one
// bin per emitter even when a proxy is zero or rounding consumes its mass.
static constexpr unsigned emitterBins=1u<<23;
void Scene::buildEmitterGrid(int scaleFactor, bool fit) {
    if(scaleFactor!=1 && scaleFactor!=2 && scaleFactor!=4)
        throw std::runtime_error("grid scale must be 1, 2 or 4");
    emitterScale=scaleFactor;
    const int nx=8*emitterScale, ny=4*emitterScale;
    const size_t count=lights.size();
    if(!count || count>4096 || lightInfo.size()!=count)
        throw std::runtime_error("emitter grid requires 1..4096 prepared lights");
    Box b;
    for(const auto& p:primitives) b.add(p.bounds());
    gridOrigin=b.lo;
    Vec extent=b.hi-b.lo;
    auto scale=[](double x,double k){return k/std::max(x,1e-6);};
    gridScale={scale(extent.x,nx),scale(extent.y,ny),scale(extent.z,nx)};
    const size_t entries=size_t(nx)*ny*nx*6*count;
    if(entries>(1u<<26)) throw std::runtime_error("emitter CDF exceeds 256 MiB");
    emitterCdf.resize(entries);
    std::vector<double> strengths(count);
    for(size_t j=0;j<count;j++) {
        const auto& q=primitives[lights[j]];
        Vec rgb=materials[q.material].color;
        strengths[j]=fit ? q.area()*std::sqrt(dot(rgb,rgb)) : lightInfo[j].power;
    }
    std::vector<double> w(count);
    for(int z=0;z<nx;z++) for(int y=0;y<ny;y++) for(int x=0;x<nx;x++) {
        Vec center=b.lo+Vec{(x+.5)/gridScale.x,(y+.5)/gridScale.y,(z+.5)/gridScale.z};
        for(int side=0;side<6;side++) {
            // Anchor inward normals at the boundary for box-like scenes.
            Vec p=center;
            if(fit) {
                if(side==0 && x==0) p.x=b.lo.x;
                if(side==1 && x==nx-1) p.x=b.hi.x;
                if(side==2 && y==0) p.y=b.lo.y;
                if(side==3 && y==ny-1) p.y=b.hi.y;
                if(side==4 && z==0) p.z=b.lo.z;
                if(side==5 && z==nx-1) p.z=b.hi.z;
            }
            double sum=0;
            for(size_t j=0;j<count;j++) {
                const auto& l=lightInfo[j];
                Vec d=l.center-p;
                double r2=std::max(dot(d,d),1e-12), inv=1/std::sqrt(r2);
                double emit=std::max(0.,-dot(l.normal,d)*inv);
                double receive=std::max(0.,(side%2 ? -1 : 1)*d[side/2]*inv);
                w[j]=strengths[j]*emit*(.1+.9*receive)/r2;
                sum+=w[j];
            }
            size_t offset=(((z*ny+y)*nx+x)*6+side)*count;
            double acc=0;
            for(size_t j=0;j<count;j++) {
                double q=sum>0 && std::isfinite(sum) ? w[j]/sum : lightPowers[j];
                acc+=.94*q+.05*lightPowers[j]+.01/count;
                emitterCdf[offset+j]=uint32_t(j+1+std::llround(std::clamp(acc,0.,1.)*(emitterBins-count)));
            }
            emitterCdf[offset+count-1]=emitterBins;
        }
    }
}
size_t Scene::emitterRow(Vec p,Vec n) const {
    if(emitterCdf.empty()) throw std::runtime_error("missing emitter grid");
    auto v=(p-gridOrigin)*gridScale;
    auto bin=[](double x,int hi){return int(std::clamp(x,0.,double(hi)));};
    int axis=std::abs(n.y)>std::abs(n.x) ? 1 : 0;
    if(std::abs(n.z)>std::abs(n[axis])) axis=2;
    int side=2*axis+(n[axis]<0);
    const int nx=8*emitterScale, ny=4*emitterScale;
    return (((bin(v.z,nx-1)*ny+bin(v.y,ny-1))*nx+bin(v.x,nx-1))*6+side)*lights.size();
}
double Scene::emitterProbability(size_t row,size_t index) const {
    return (emitterCdf[row+index]-(index ? emitterCdf[row+index-1] : 0))/double(emitterBins);
}

void Scene::lightProbabilities(Vec from,LightSampling mode,std::vector<double>& probabilities,Stats* stats,Vec receiver) const {
    size_t count=lights.size();
    if(!count || mode==LightSampling::Uniform) {
        probabilities.assign(count,count ? 1.0/count : 0);
        return;
    }
    probabilities.resize(count);
    if(mode==LightSampling::Grid) {
        size_t row=emitterRow(from,receiver);
        for(size_t i=0;i<count;i++) probabilities[i]=emitterProbability(row,i);
        return;
    }
    if(mode==LightSampling::Tree) {
        for(size_t i=0;i<count;++i) walkLightTree(from,int(i),0,probabilities[i],stats);
        return;
    }
    if(mode==LightSampling::Power) { probabilities=lightPowers; return; }
    double sum=0;
    for(size_t i=0;i<count;++i) {
        const auto& light=lightInfo[i];
        Vec delta=from-light.center; double d2=dot(delta,delta);
        double weight=d2>0 ? light.power*std::max(0.0,dot(light.normal,delta))/(d2*std::sqrt(d2)) : 0;
        probabilities[i]=weight; sum+=weight;
    }
    if(stats) stats->lightWeightEvaluations+=count;
    if(!(sum>0) || !std::isfinite(sum)) {
        std::fill(probabilities.begin(),probabilities.end(),1.0/count); return;
    }
    // The uniform component preserves support when the center estimate is poor.
    constexpr double uniformShare=0.1;
    for(double& p:probabilities) p=uniformShare/count+(1-uniformShare)*(p/sum);
}
int Scene::sampleLight(Vec from,LightSampling mode,double u,double& probability,
                       std::vector<double>& scratch,Stats& stats,Vec receiver) const {
    size_t count=lights.size();
    if(!count) { probability=0; return -1; }
    if(count==1 && mode==LightSampling::Spatial) {
        probability=1;
        return lights.front();
    }
    if(mode==LightSampling::Grid) {
        size_t row=emitterRow(from,receiver);
        auto start=emitterCdf.begin()+row;
        auto bin=uint32_t(std::clamp(u*emitterBins,0.,double(emitterBins-1)));
        size_t i=std::upper_bound(start,start+count,bin)-start;
        probability=emitterProbability(row,i);
        return lights[i];
    }
    if(mode==LightSampling::Tree) return lights[walkLightTree(from,-1,u,probability,&stats)];
    size_t index=0;
    if(mode==LightSampling::Uniform) {
        index=std::min(size_t(u*count),count-1); probability=1.0/count;
    } else if(mode==LightSampling::Power) {
        index=std::min(size_t(std::upper_bound(lightCdf.begin(),lightCdf.end(),u)-lightCdf.begin()),count-1);
        probability=lightPowers[index];
    } else {
        lightProbabilities(from,mode,scratch,&stats);
        double cumulative=0;
        for(index=0;index+1<count;++index) {
            cumulative+=scratch[index]; if(u<cumulative) break;
        }
        probability=scratch[index];
    }
    return lights[index];
}
double Scene::lightPdf(int primitive,Vec from,Vec point,Vec normal,LightSampling mode,Stats* stats,Vec receiver,
                       const std::vector<double>* spatialAtFrom) const {
    if(lights.empty() || materials[primitives[primitive].material].kind!=Kind::Light) return 0;
    Vec d=point-from; double dist2=dot(d,d);
    if(dist2==0) return 0;
    const auto& emitter=primitives[primitive];
    bool reduced=fold && emitter.shape==Shape::Quad;
    double projected=reduced ?
        dot(cross(emitter.u,emitter.v),-d/std::sqrt(dist2)) :
        dot(normal,-d/std::sqrt(dist2));
    double area=reduced ? 1 : emitter.area();
    if(projected<=0) return 0;
    if(mode==LightSampling::Uniform) return dist2/(double(lights.size())*area*projected);
    int index=lightIndices.at(primitive);
    if(index<0) return 0;
    double p;
    if(mode==LightSampling::Grid) p=emitterProbability(emitterRow(from,receiver),size_t(index));
    else if(mode==LightSampling::Tree) walkLightTree(from,index,0,p,stats);
    else if(mode==LightSampling::Power) p=lightPowers[size_t(index)];
    else if(lights.size()==1) p=1;
    else if(spatialAtFrom && spatialAtFrom->size()==lights.size()) p=(*spatialAtFrom)[size_t(index)];
    else {
        thread_local std::vector<double> probabilities;
        lightProbabilities(from,mode,probabilities,stats);
        p=probabilities[size_t(index)];
    }
    return p*dist2/(area*projected);
}
Rng::Rng(uint64_t seed):state(0),inc((seed<<1u)|1u) {
    next(); state+=seed^0x9e3779b97f4a7c15ULL; next();
}
uint32_t Rng::next() {
    uint64_t old=state; state=old*6364136223846793005ULL+inc;
    uint32_t x=uint32_t(((old>>18u)^old)>>27u), rot=uint32_t(old>>59u);
    return (x>>rot)|(x<<((-rot)&31));
}
CameraFrame makeCameraFrame(const Scene& s) {
    Vec f=unit(s.target-s.eye), right=unit(cross(f,s.up)), up=cross(right,f);
    double scale=std::tan(s.fov*pi/360.0);
    double focal=s.focusDistance>0 ? s.focusDistance : length(s.target-s.eye);
    return {s.eye,f,right,up,scale,s.width,s.height,s.aperture,focal,s.apertureBlades,s.pupilShift,s.spherical};
}
Ray cameraRay(const CameraFrame& frame,double x,double y,double lensU,double lensV) {
    double dx=(2*x/frame.width-1)*frame.scale;
    double dy=(1-2*y/frame.height)*frame.scale*frame.height/frame.width;
    Vec d=unit(frame.forward+frame.right*dx+frame.up*dy);
    Vec o=frame.eye;
    if(frame.aperture>0 && lensU>=0 && lensV>=0) {
        double tFocus=frame.focalDistance/dot(d,frame.forward);
        Vec focusPoint=o+d*tFocus;
        double radius=frame.aperture*std::sqrt(lensU);
        double angle=2*pi*lensV;
        double a=radius*std::cos(angle), b=radius*std::sin(angle);
        if(frame.apertureBlades) {
            // Equal-area triangles, with one edge normal pointing along camera right.
            double sector=lensV*frame.apertureBlades, halfAngle=pi/frame.apertureBlades;
            double theta=2*halfAngle*std::floor(sector);
            double x=radius*std::cos(halfAngle);
            double y=radius*std::sin(halfAngle)*(2*(sector-std::floor(sector))-1);
            a=x*std::cos(theta)-y*std::sin(theta);
            b=x*std::sin(theta)+y*std::cos(theta);
        }
        Vec lens=o+frame.right*a+frame.up*b;
        double px=a/frame.aperture, py=b/frame.aperture;
        double sx=px+frame.pupilShift*dx, sy=py+frame.pupilShift*dy;
        if(frame.pupilShift>0 && sx*sx+sy*sy>1) return {lens,d,1,0};
        // Radial slope of primary spherical Z40, normalized at the rim.
        double slope=frame.spherical*(2*(px*px+py*py)-1);
        return {lens,unit(focusPoint-lens+(lens-o)*slope)};
    }
    return {o,d};
}
Ray cameraRay(const Scene& s,double x,double y,double lensU,double lensV) {
    return cameraRay(makeCameraFrame(s),x,y,lensU,lensV);
}
double powerHeuristic(double a,double b) {
    if(a==0) return 0;
    double r=b/a; return 1/(1+r*r);
}
QualityPolicy parseQualityPolicy(const std::string& name) {
    if(name=="reference") return QualityPolicy::Reference;
    if(name=="fast") return QualityPolicy::Fast;
    if(name=="custom") return QualityPolicy::Custom;
    throw std::runtime_error("unknown quality policy: "+name);
}
void applyQualityPolicy(Options& opt, QualityPolicy policy) {
    if(policy==QualityPolicy::Reference) {
        opt.directBound=0;
        opt.directBudget=0;
        opt.shadowRoulette=0;
        opt.rrDepth=0;
        opt.rrGuide=0;
        opt.nee=true;
    }
}
static Vec offset(Vec p,Vec n,Vec d) {
    double scale=1e-5*std::max({1.0,std::abs(p.x),std::abs(p.y),std::abs(p.z)});
    return p+n*(dot(n,d)>=0 ? scale : -scale);
}
static Vec cosineSample(Vec n,double u,double w) {
    double phi=2*pi*w, r=std::sqrt(u);
    Vec tangent=unit(cross(std::abs(n.z)<0.9 ? Vec{0,0,1} : Vec{0,1,0},n));
    Vec bitangent=cross(n,tangent);
    return unit(tangent*(r*std::cos(phi))+bitangent*(r*std::sin(phi))+n*std::sqrt(1-u));
}
static double fresnel(double ci,double ei,double et,double& ct) {
    ct=0;
    double st2=(ei/et)*(ei/et)*std::max(0.0,1-ci*ci);
    if(st2>=1) return 1;
    ct=std::sqrt(1-st2);
    double rs=(ei*ci-et*ct)/(ei*ci+et*ct), rp=(et*ci-ei*ct)/(et*ci+ei*ct);
    return (rs*rs+rp*rp)*0.5;
}
double hgPhase(double cosine,double g) {
    double d=1+g*g-2*g*std::clamp(cosine,-1.0,1.0);
    return (1-g*g)/(4*pi*d*std::sqrt(d));
}
static Vec phaseSample(Vec forward,double g,Rng& rng) {
    double u=rng.uniform(), c;
    if(std::abs(g)<1e-4) c=2*u-1;
    else {
        double v=(1-g*g)/(1-g+2*g*u);
        c=std::clamp((1+g*g-v*v)/(2*g),-1.0,1.0);
    }
    double phi=2*pi*rng.uniform(), sn=std::sqrt(std::max(0.0,1-c*c));
    Vec t=unit(cross(std::abs(forward.z)<0.9 ? Vec{0,0,1} : Vec{0,1,0},forward));
    return unit(forward*c+t*(sn*std::cos(phi))+cross(forward,t)*(sn*std::sin(phi)));
}
double shadowSurvivalProbability(double bound,double tau) {
    if(!(tau>0) || !std::isfinite(tau) || !std::isfinite(bound) || bound<0) return 1;
    if(bound==0) return 0;
    if(bound>=tau) return 1;
    // Round up to a representable Bernoulli probability for the 32-bit RNG.
    constexpr double range=4294967296.0;
    return std::max(1.0,std::ceil((bound/tau)*range))/range;
}
double guideSurvivalProbability(double importance,double target) {
    if(!(target>0) || !std::isfinite(target) || !std::isfinite(importance) || importance<0) return 0.95;
    // A positive floor preserves support even when the proxy misses indirect light.
    double q=std::clamp(importance/target,0.05,0.95);
    constexpr double range=4294967296.0;
    return std::ceil(q*range)/range;
}
static bool shadowSegmentHitsBox(const Ray& r,const Box& b) {
    if(!std::isfinite(b.lo.x) || !std::isfinite(b.lo.y) || !std::isfinite(b.lo.z) ||
       !std::isfinite(b.hi.x) || !std::isfinite(b.hi.y) || !std::isfinite(b.hi.z) ||
       b.lo.x>b.hi.x || b.lo.y>b.hi.y || b.lo.z>b.hi.z) return true;
    if(!std::isfinite(r.lo) || !std::isfinite(r.hi) || r.hi<r.lo) return true;
    for(int i=0;i<3;++i) {
        if(!std::isfinite(r.o[i]) || !std::isfinite(r.d[i])) return true;
        // Enclose the entire segment with outward-rounded endpoints.
        double a=std::fma(r.d[i],r.lo,r.o[i]), bnd=std::fma(r.d[i],r.hi,r.o[i]);
        if(!std::isfinite(a) || !std::isfinite(bnd)) return true;
        bool separate=std::nextafter(std::max(a,bnd),INFINITY)<b.lo[i] ||
                      std::nextafter(std::min(a,bnd),-INFINITY)>b.hi[i];
        if(separate) return false;
    }
    return true;
}

static Box shadowSegmentBounds(const Ray& r) {
    Box b;
    if(!std::isfinite(r.lo) || !std::isfinite(r.hi) || r.hi<r.lo) return b;
    for(int i=0;i<3;++i) {
        if(!std::isfinite(r.o[i]) || !std::isfinite(r.d[i])) return Box{};
        double a=std::fma(r.d[i],r.lo,r.o[i]), bnd=std::fma(r.d[i],r.hi,r.o[i]);
        if(!std::isfinite(a) || !std::isfinite(bnd)) return Box{};
        double lo=std::nextafter(std::min(a,bnd),-INFINITY);
        double hi=std::nextafter(std::max(a,bnd),INFINITY);
        if(i==0) { b.lo.x=lo; b.hi.x=hi; }
        else if(i==1) { b.lo.y=lo; b.hi.y=hi; }
        else { b.lo.z=lo; b.hi.z=hi; }
    }
    return b;
}

static inline int shadowCellIndex(int dim,int axis,double v,double lo,double hi) {
    double t=(v-lo)/(hi-lo);
    if(!(t>0)) t=0;
    if(t>=1) t=std::nextafter(1.0,0.0);
    int idx=int(t*dim);
    if(idx<0) idx=0;
    if(idx>=dim) idx=dim-1;
    if(axis<0) return 0;
    return idx;
}

bool ShadowHistory::lookup(const Ray& r,const Entry& old) const {
    if(frame<2 || old.frame!=frame-1 || r.lo!=old.ray.lo || r.hi!=old.ray.hi ||
       !std::isfinite(r.lo) || !std::isfinite(r.hi) || r.hi<r.lo) return false;
    for(int i=0;i<3;++i)
        if(r.o[i]!=old.ray.o[i] || r.d[i]!=old.ray.d[i]) return false;
    if(old.needsRecast) return false;
    return !shadowSegmentHitsBox(r,changed);
}

void ShadowHistory::buildIndex(const Entry* slots,size_t count,const Box& bounds) {
    indexBounds=bounds;
    const int dim=indexDim;
    const size_t cells=size_t(dim)*dim*dim;
    std::vector<uint32_t> counts(cells,0);
    // First pass: count previous-frame entries.
    size_t total=0;
    for(size_t i=0;i<count;++i) {
        const Entry& e=slots[i];
        if(e.frame!=frame-1) continue;
        Box sb=shadowSegmentBounds(e.ray);
        int x0=shadowCellIndex(dim,0,sb.lo.x,bounds.lo.x,bounds.hi.x);
        int x1=shadowCellIndex(dim,0,sb.hi.x,bounds.lo.x,bounds.hi.x);
        int y0=shadowCellIndex(dim,1,sb.lo.y,bounds.lo.y,bounds.hi.y);
        int y1=shadowCellIndex(dim,1,sb.hi.y,bounds.lo.y,bounds.hi.y);
        int z0=shadowCellIndex(dim,2,sb.lo.z,bounds.lo.z,bounds.hi.z);
        int z1=shadowCellIndex(dim,2,sb.hi.z,bounds.lo.z,bounds.hi.z);
        for(int z=z0;z<=z1;++z)
            for(int y=y0;y<=y1;++y)
                for(int x=x0;x<=x1;++x) {
                    counts[(size_t(z)*dim+y)*dim+x]++;
                    total++;
                }
    }
    cellOffsets.assign(cells+1,0);
    for(size_t c=0;c<cells;++c) { cellOffsets[c+1]=cellOffsets[c]+counts[c]; counts[c]=0; }
    cellItems.assign(total,0);
    // Second pass: fill.
    for(size_t i=0;i<count;++i) {
        const Entry& e=slots[i];
        if(e.frame!=frame-1) continue;
        Box sb=shadowSegmentBounds(e.ray);
        int x0=shadowCellIndex(dim,0,sb.lo.x,bounds.lo.x,bounds.hi.x);
        int x1=shadowCellIndex(dim,0,sb.hi.x,bounds.lo.x,bounds.hi.x);
        int y0=shadowCellIndex(dim,1,sb.lo.y,bounds.lo.y,bounds.hi.y);
        int y1=shadowCellIndex(dim,1,sb.hi.y,bounds.lo.y,bounds.hi.y);
        int z0=shadowCellIndex(dim,2,sb.lo.z,bounds.lo.z,bounds.hi.z);
        int z1=shadowCellIndex(dim,2,sb.hi.z,bounds.lo.z,bounds.hi.z);
        for(int z=z0;z<=z1;++z)
            for(int y=y0;y<=y1;++y)
                for(int x=x0;x<=x1;++x) {
                    size_t c=(size_t(z)*dim+y)*dim+x;
                    cellItems[cellOffsets[c]+counts[c]++]=uint32_t(i);
                }
    }
}

void ShadowHistory::invalidateByIndex(const Box& changedBox,Entry* slots,size_t count) {
    if(cellOffsets.empty()) { invalidateByScan(slots,count); return; }
    const int dim=indexDim;
    const Box& b=indexBounds;
    int x0=shadowCellIndex(dim,0,changedBox.lo.x,b.lo.x,b.hi.x);
    int x1=shadowCellIndex(dim,0,changedBox.hi.x,b.lo.x,b.hi.x);
    int y0=shadowCellIndex(dim,1,changedBox.lo.y,b.lo.y,b.hi.y);
    int y1=shadowCellIndex(dim,1,changedBox.hi.y,b.lo.y,b.hi.y);
    int z0=shadowCellIndex(dim,2,changedBox.lo.z,b.lo.z,b.hi.z);
    int z1=shadowCellIndex(dim,2,changedBox.hi.z,b.lo.z,b.hi.z);
    for(int z=z0;z<=z1;++z)
        for(int y=y0;y<=y1;++y)
            for(int x=x0;x<=x1;++x) {
                size_t c=(size_t(z)*dim+y)*dim+x;
                for(uint32_t p=cellOffsets[c];p<cellOffsets[c+1];++p) {
                    uint32_t idx=cellItems[p];
                    if(idx>=count) continue;
                    Entry& e=slots[idx];
                    if(e.frame!=frame-1 || e.needsRecast) continue;
                    ++scanChecks;
                    if(shadowSegmentHitsBox(e.ray,changedBox)) e.needsRecast=true;
                }
            }
}

void ShadowHistory::invalidateByScan(Entry* slots,size_t count) {
    for(size_t i=0;i<count;++i) {
        Entry& e=slots[i];
        if(e.frame!=frame-1 || e.needsRecast) continue;
        ++scanChecks;
        if(shadowSegmentHitsBox(e.ray,changed)) e.needsRecast=true;
    }
}

static double smoothNormalVariance(const Primitive& p,Vec point,double radius) {
    if(!p.hasNormals || radius<=0) return 0;
    double uu=dot(p.u,p.u),uv=dot(p.u,p.v),vv=dot(p.v,p.v),det=uu*vv-uv*uv;
    if(det<=1e-24) return 0;
    Vec w=point-p.p;
    double a=(dot(w,p.u)*vv-dot(w,p.v)*uv)/det;
    double b=(dot(w,p.v)*uu-dot(w,p.u)*uv)/det;
    Vec raw=p.normal0+p.normalU*a+p.normalV*b;
    double rawLength=length(raw);
    if(rawLength<1e-12 || !std::isfinite(rawLength)) return 0;
    Vec n=raw/rawLength;
    Vec da=(p.normalU-n*dot(n,p.normalU))/rawLength;
    Vec db=(p.normalV-n*dot(n,p.normalV))/rawLength;
    Vec ga=(p.u*vv-p.v*uv)/det,gb=(p.v*uu-p.u*uv)/det;
    double grad2=dot(da,da)*dot(ga,ga)+dot(db,db)*dot(gb,gb)+2*dot(da,db)*dot(ga,gb);
    return std::clamp(.25*radius*radius*std::max(0.,grad2),0.,.25);
}
template<bool environmentEnabled,bool reusePrimaryHit=false>
static Vec traceImpl(const Scene& s,Ray ray,Rng& rng,const Options& opt,Stats& stats,Rng* shadowRng,Vec* emission,Vec* secondXYZ) {
    if(opt.primaryDenoiseGuide) *opt.primaryDenoiseGuide={};
    if(s.hasLinks() && (!opt.nee || s.medium.enabled || opt.history || s.spectral.maxDepth))
        throw std::invalid_argument("light/shadow links require NEE and ordinary surface paths");
#ifdef RT_WITH_EMBREE
    if(s.hasLinks() && opt.pending)
        throw std::invalid_argument("light/shadow links do not support deferred or packet tracing");
#endif
    if constexpr(reusePrimaryHit) if(s.hasLinks() && opt.firstHit)
        throw std::invalid_argument("light/shadow links do not support reused primary hits");
    if((opt.depthSnapshots || opt.depthEnergy) && (s.medium.enabled || opt.terminalNee || opt.prefixDepth))
        throw std::invalid_argument("depth snapshots require surface transport without terminal NEE or prefix sampling");
    if(opt.depthEnergy && !s.spectral.maxDepth)
        throw std::invalid_argument("depth energy bins require a spectral table");
    if(s.spectral.maxDepth && opt.maxDepth>s.spectral.maxDepth)
        throw std::invalid_argument("trace depth exceeds the spectral table");
    const SpectralPair* response=s.spectral.responses.empty() ? nullptr : s.spectral.responses.data();
    if(bool(response)!=bool(secondXYZ))
        throw std::invalid_argument("a spectral pair must have a second XYZ output");
    if(secondXYZ) {
        if(opt.directBudget || opt.directBound || opt.shadowRoulette || opt.rrDepth || emission ||
           opt.depthSnapshots || opt.depthEnergy || opt.probe || opt.contributions || opt.environmentContribution || opt.remainderContribution)
            throw std::invalid_argument("spectral pair requires fixed path sampling and two radiance outputs");
        *secondXYZ={};
    }
    uint32_t spectralState=0;
    int snapshotDepth=0;
    if(emission) *emission={};
#ifdef RT_REPLAY
    if(pass==SkipTrace) return traces.read();
#endif
    if(opt.shadowRoulette>0 && !shadowRng)
        throw std::invalid_argument("shadow roulette requires a separate random stream");
    if(opt.probe) *opt.probe=DirectionProbe{};
    auto record=[&](int id, Vec c) {
        if(auto* bins=opt.contributions) {
            auto& bin=bins->at(s.lightIndices.at(id));
            bin=bin+c;
        }
    };
    Vec result{}, beta{1,1,1}, previous{},previousN{};
    static const unsigned aov=transport::selection();
    // Primary event persists through subsequent scattering. A varnish path
    // carries a per-channel share for its base and its interface.
    unsigned primary=0;
    Vec coatShare{};
    auto accumulate=[&](int endpoint,Vec value,unsigned source) {
        if(opt.transportLayers) {
            if(aov>=transport::lobes) {
                unsigned index=endpoint==1 ? 6 : primary==1 && endpoint>2 ? 2 : primary;
                Vec coat=value*coatShare;
                auto* layers=opt.transportLayers+(aov==transport::mix ? 7*source : 0);
                layers[index]=layers[index]+(value-coat);
                layers[5]=layers[5]+coat;
            } else {
                auto& layer=opt.transportLayers[std::min(endpoint,4)-1];
                layer=layer+value;
            }
        }
        result=result+value;
    };
    auto addEnvironment=[&](int endpoint,Vec value) {
        if(!transport::accepts(aov,endpoint)) return;
        accumulate(endpoint,value,0);
        if(opt.environmentContribution) *opt.environmentContribution=*opt.environmentContribution+value;
    };
    auto addLight=[&](int id,Vec value,int lightDepth) {
        if(!transport::accepts(aov,lightDepth)) return;
        if(response) {
            *secondXYZ=*secondXYZ+value*response->second;
            value=value*response->first;
        }
        if(opt.depthEnergy) {
            auto& bin=opt.depthEnergy[lightDepth];
            bin=bin+value;
        }
        record(id,value);
        accumulate(lightDepth,value,aov==transport::mix ? unsigned(s.lightIndices.at(id)+2) : 0);
    };
    auto layeredTint=[&](int depth,const Material& mat,Vec n,Vec d,Vec wi,Vec warp,Vec weft,double coverage) {
        if(mat.surfaceOptics && mat.finish==Finish::Varnish) {
            double coat=sfWoodCoat(n,warp,-d,wi,mat.alpha);
            Vec total=mat.color*sfWoodBase(n,-d,wi)+Vec{coat,coat,coat};
            if(aov>=transport::lobes && depth==1) {
                auto share=[&](double x){ return x>0 ? coat/x : 0.; };
                coatShare={share(total.x),share(total.y),share(total.z)};
            }
            return total;
        }
        Vec total=finishTint(mat,n,d,wi,warp,weft,coverage);
        if(mat.surfaceOptics && mat.finish==Finish::Fabric) {
            double sheen=sfSheen(n,warp,-d,wi);
            return total*.94+(mat.color*.65+Vec{.35,.35,.35})*sheen;
        }
        if(aov>=transport::lobes && depth==1 && mat.finish==Finish::Varnish) {
            double x=1-std::sqrt(std::clamp(.5*(1-dot(d,wi)),0.,1.));
            double edge=x*x*x*x*x, f=.04+.96*edge;
            Vec white{1,1,1};
            Vec spec=mat.detail==16 ? Vec{1.21444354,1.03830588,.74725057} : white;
            Vec coat=(spec*(1-edge)+white*edge)*(f*ggxWeight(mat,n,d,wi));
            auto share=[](double c,double t){ return t>0 ? std::clamp(c/t,0.,1.) : 0.; };
            coatShare={share(coat.x,total.x),share(coat.y,total.y),share(coat.z,total.z)};
        }
        return total;
    };
    double coneRadius=0,coneSpread=std::tan(s.fov*pi/360)/std::max(1,s.width);
    // Each camera path receives its own budget.
    double remainingBudget=opt.directBudget;
    double previousPdf=0, etaScale=1; bool previousDelta=true,previousProjected=false;
    bool previousEnvironmentNee=false;
    std::optional<Rng> environmentRng;
    if constexpr(environmentEnabled) {
        const uint64_t high=rng.next();
        const uint64_t low=rng.next();
        environmentRng.emplace((high<<32)|low);
    }
    // A path consumes the forward distribution before sampling the next
    // vertex. Retain capacity per worker, but never validity across paths.
    thread_local std::vector<double> lightScratch;
    const std::vector<double>* spatialAtPrevious=nullptr;
    auto sample=[&](int depth,int slot) {
        double independent=rng.uniform();
        if(opt.rrAntithetic && slot==6) {
            const uint32_t key=opt.scramble+(opt.sampleId/2)*0x9e3779b9u+uint32_t(depth)*0x85ebca6bu;
            const double paired=(double(camera2d::cameraHash(key))+.5)/4294967296.;
            return (opt.sampleId&1) ? 1-paired : paired;
        }
        if(!opt.pathSobol || depth>4 || (depth-1)*7+slot>=opt.sobolSlots) return independent;
        auto dim=7*(depth-1)+slot;
        auto bits=opt.digitShift ? camera2d::pathShift(opt.sampleId,dim,opt.scramble)
                  : opt.sobolCache ? opt.sobolCache->get(opt.sampleId,dim,opt.scramble)
                  : camera2d::pathSobol(opt.sampleId,dim,opt.scramble);
        return (bits+.5)/8388608.;
    };
    auto direct=[&](int depth,Vec p,Vec geometricNormal,Vec n,Vec color,Vec forward,bool phase,const Material* rough=nullptr,int receiver=-1,Vec warp={},Vec weft={},double coverage=1,bool geometric=false) {
        if(!opt.nee || s.lights.empty()) return;
        double selectionPdf=0;
        int id=s.sampleLight(p,opt.lightSampling,sample(depth,0),selectionPdf,lightScratch,stats,n);
        if(opt.lightSampling==LightSampling::Spatial && s.lights.size()>1)
            spatialAtPrevious=&lightScratch;
        if(s.hasLinks() && !phase && !s.linkedLight(id,receiver)) return;
        const auto& light=s.primitives[id];
        double areaR1,areaR2;
        if(opt.pathSobol) { areaR1=sample(depth,1); areaR2=sample(depth,2); }
        else { areaR1=rng.uniform(); areaR2=rng.uniform(); }
        // Keep the light and area variates consumed, but avoid constructing a
        // visibility ray when this emitter has exactly zero radiance.
        const Vec lightColor=s.materials[light.material].color;
        if(!opt.eagerShadows && lightColor.x==0 && lightColor.y==0 && lightColor.z==0) {
            ++stats.shadowSkipped;
            return;
        }
        double quadDensity=opt.projectedQuad && !phase && !rough ?
            detail::projectedQuad<true>(light,p,n,areaR1,areaR2,{},opt.projectedQuad==2) : 1.;
        // The shadow segment ends before the emitter, so its alpha cannot be
        // discovered by the intersection test. Apply the same texture and
        // material UV transform to the sampled emitter point explicitly.
        // Rejecting a transparent proposal keeps the full-area PDF unchanged.
        if(!s.opacityPixels.empty() && light.shape!=Shape::Sphere) {
            double a=areaR1,b=areaR2;
            if(light.shape==Shape::Triangle) {
                double root=std::sqrt(areaR1);
                a=root*(1-areaR2); b=root*areaR2;
            }
            const auto& material=s.materials[light.material];
            double u=light.uv0[0]+a*light.uvU[0]+b*light.uvV[0];
            double v=light.uv0[1]+a*light.uvU[1]+b*light.uvV[1];
            if(s.sampleOpacity(u*material.uvScale[0]+material.uvOffset[0],
                               v*material.uvScale[1]+material.uvOffset[1])<s.opacityThreshold)
                return;
        }
        Vec lp=light.sampleArea(areaR1,areaR2);
        Vec delta=lp-p; double d2=dot(delta,delta);
        if(d2==0) return;
        Vec wi=delta/std::sqrt(d2), areaVector;
        Vec emittedRadiance=s.emissionRadiance(id,-wi);
        double cs=phase ? 1 : std::max(0.0,dot(n,wi));
        if(geometric && dot(geometricNormal,wi)<=0) return;
        bool reduced=s.fold && light.shape==Shape::Quad;
        const LightGeometry* cachedGeometry=nullptr;
        double cl;
        if(s.cacheLightGeometry) {
            int lightIndex=s.lightIndices[id];
            cachedGeometry=&s.lightGeometry[lightIndex];
            areaVector=cachedGeometry->areaVector;
            cl=reduced ? dot(areaVector,-wi) : dot(s.lightInfo[lightIndex].normal,-wi);
        } else {
            areaVector=cross(light.u,light.v);
            cl=reduced ? dot(areaVector,-wi) : dot(unit(areaVector),-wi);
        }
        bool contributes=cs>0 && cl>0;
        if(!contributes && !opt.eagerShadows) { ++stats.shadowSkipped; return; }
        double pl=0, w=0, survival=1, combined=0;
        Vec factor{};
        if(contributes) {
            double area=reduced ? 1 : cachedGeometry ? cachedGeometry->area : light.area();
            pl=opt.lightSampling==LightSampling::Uniform ? d2/(double(s.lights.size())*area*cl)
                                                        : selectionPdf*d2/(area*cl);
            pl*=quadDensity;
            double pb=phase ? hgPhase(dot(forward,wi),s.medium.g) :
                rough ? proposalPdf(rough->alpha,rough->visible,n,forward,wi) : cs/pi;
            // No BSDF competitor when the next vertex could only emit.
            if(s.hasLinks() || (opt.terminalNee && !phase && !rough && depth+1==opt.maxDepth)) pb=0;
            if(s.fold) combined=1/(pl+pb*(pb/pl));
            else w=powerHeuristic(pl,pb);
            factor=phase ? Vec{pb,pb,pb} : color*(cs/pi);
            if(rough) factor=layeredTint(depth,*rough,n,forward,wi,warp,weft,coverage)*(cs/pi);
            if(geometric) factor=factor*horizonMask(geometricNormal,n,wi);
            // Nonnegative radiance and transmittance <= 1 give a bound before visibility.
            if(opt.directBound>0 || opt.directBudget>0 || opt.shadowRoulette>0) {
                double bound=maxcomp(beta*factor*emittedRadiance)*(s.fold ? combined : w/pl);
                if(opt.shadowRoulette>0) {
                    survival=shadowSurvivalProbability(bound,opt.shadowRoulette);
                    if(survival<1) {
                        ++stats.rouletteTests;
                        double range=opt.strataShadow ? 8388608. : 4294967296.;
                        if(opt.strataShadow) survival=std::ceil(survival*range)/range;
                        // Preserve the legacy stream when the contribution is exactly zero.
                        auto draw=[&] { return opt.strataShadow
                            ? camera2d::shadowShift(opt.sampleId,depth,opt.scramble) : shadowRng->next(); };
                        if(survival==0 || uint64_t(draw())>=uint64_t(survival*range)) {
                            ++stats.rouletteSkipped; return;
                        }
                    }
                }
                if(opt.directBudget>0 && bound<=remainingBudget) {
                    remainingBudget-=bound;
                    ++stats.budgetSkipped; ++stats.boundedSkipped; stats.omittedBound+=bound; return;
                }
                if(opt.directBound>0 && bound<=opt.directBound) {
                    ++stats.boundedSkipped; stats.omittedBound+=bound; return;
                }
            }
        }
        Vec origin=phase ? p : offset(p,geometricNormal,wi), segment=lp-origin;
        double distance=length(segment);
        if(distance<=2e-5) return;
        Ray shadow{origin,segment/distance,1e-6,distance-2e-5};
        auto cast=[&]() {
#ifdef RT_WITH_EMBREE
            if(stats.stream) stats.stream->shadow.push_back(shadow);
#endif
            Hit sh; ++stats.shadow;
            if(s.hasLinks()) return !s.linkedOccluded(shadow,id,stats,opt.brute);
#ifdef RT_WITH_EMBREE
            return !s.occludedToEmitter(shadow,sh,stats,opt.brute,opt.hitAttributes);
#else
            return !s.intersect(shadow,sh,stats,opt.brute,true,opt.hitAttributes);
#endif
        };
        bool visible;
        if(contributes && !s.segments.prefix.empty() && s.segments.clear(origin,lp,distance)) {
            ++stats.certified;
            visible=true;
            if(s.segments.audit && !cast()) throw std::runtime_error("clear segment occluded");
#ifdef RT_WITH_EMBREE
        } else if(opt.pending && contributes) {
            if(s.medium.enabled || opt.history || opt.probe || opt.contributions || opt.environmentContribution || opt.remainderContribution || stats.stream)
                throw std::runtime_error("deferred visibility requires ordinary surface radiance");
            Vec value=beta*factor*emittedRadiance*(s.fold ? combined : w/pl);
            if(survival!=1) value=value/survival;
            opt.pending->add(s,stats,shadow,value);
            return;
#endif
        } else if(auto* cache=opt.history; cache && depth<=cache->levels) {
            auto& entry=cache->path[depth-1];
            if(cache->lookup(shadow,entry)) {
                ++cache->reused;
                visible=entry.visible;
                if(cache->audit && cast()!=visible) ++cache->wrong;
            } else visible=cast();
            entry={shadow,cache->frame,visible};
        } else if(opt.visibilityTile && contributes && !phase && depth==1 && receiver>=0) {
            visible=opt.visibilityTile->query(origin,lp,distance,cs,id,receiver,stats,cast);
        } else visible=cast();
        if(contributes && visible) {
            // Offset and endpoint shortening belong to the visibility query only.
            double tr=s.medium.enabled ? s.medium.transmittance({p,wi},std::sqrt(d2),&stats) : 1;
            Vec contribution=beta*factor*emittedRadiance*(s.fold ? tr*combined : tr*w/pl);
            if(survival!=1) contribution=contribution/survival;
            addLight(id,contribution,depth+1);
        }
    };
    auto survive=[&](int depth,Vec p) {
        if(maxcomp(beta)<=0) return false;
        if(opt.rrDepth>0 && depth>=opt.rrDepth) {
            double q=std::min(0.95,maxcomp(beta)*etaScale);
            if(opt.rrGuide>0) {
                double proxy=0;
                for(const auto& light:s.lightInfo) {
                    ++stats.guideLightEvaluations;
                    Vec delta=p-light.center; double d2=dot(delta,delta);
                    if(d2>1e-12) {
                        double cosine=std::max(0.0,dot(light.normal,delta)/std::sqrt(d2));
                        proxy+=light.power*cosine/(pi*d2);
                    }
                }
                q=guideSurvivalProbability(maxcomp(beta)*etaScale*proxy,opt.rrGuide);
            }
            ++stats.pathRouletteTests;
            if(q<=0 || sample(depth,6)>=q) { ++stats.pathRouletteKilled; return false; }
            beta=beta/q;
        }
        return true;
    };
    for(int depth=1;depth<=opt.maxDepth;++depth) {
#ifdef RT_WITH_EMBREE
        if(stats.stream) (depth==1 ? stats.stream->primary : stats.stream->indirect).push_back(ray);
#endif
        Hit h; bool hit;
        if constexpr(reusePrimaryHit) {
            if(depth==1 && opt.firstHit) {
                h=*opt.firstHit;
                hit=h.primitive>=0;
            } else hit=s.intersect(ray,h,stats,opt.brute,false,opt.hitAttributes);
        } else hit=s.intersect(ray,h,stats,opt.brute,false,opt.hitAttributes);
        double enter,exit;
        if(s.medium.enabled && s.medium.scattering==0 && s.medium.density.empty()) {
            // For homogeneous absorption, integrate exactly instead of sampling a kill.
            // Re-evaluate the same finite face from the physical vertex. Never
            // extrapolate its plane across an edge or change the visibility hit.
            Ray optical=ray;
            double limit=hit ? h.t : ray.hi;
            if(depth>1) {
                Ray physical{previous,ray.d};
                if(!hit) optical=physical;
                else {
                    const Primitive& face=s.primitives[h.primitive];
                    double t=physical.hi;
                    Vec normal;
                    if(face.shape!=Shape::Sphere && face.intersect(physical,t,normal)) {
                        optical=physical;
                        limit=t;
                    }
                }
            }
            if(s.medium.segment(optical,limit,enter,exit)) {
                ++stats.mediumSegments;
                beta=beta*std::exp(-s.medium.absorption*(exit-enter));
                if(maxcomp(beta)==0) break;
            }
        } else if(s.medium.segment(ray,hit ? h.t : ray.hi,enter,exit)) {
            ++stats.mediumSegments;
            double distance=-std::log1p(-rng.uniform())/s.medium.extinction();
            double event=enter+distance;
            if(!s.medium.density.empty()) s.medium.integrate(ray,enter,exit,distance,event,&stats);
            if(event<exit) {
                if(depth==opt.maxDepth || s.medium.scattering==0) break;
                ++stats.mediumScatters;
                beta=beta*(s.medium.scattering/s.medium.extinction());
                Vec p=ray.o+ray.d*event;
                direct(depth,p,{},{},{},ray.d,true);
                Vec wi=phaseSample(ray.d,s.medium.g,rng);
                previousProjected=false;
                previous=p; previousPdf=hgPhase(dot(ray.d,wi),s.medium.g); previousDelta=false;
                if(!survive(depth,p)) break;
                ray={p,wi}; ++stats.bounce;
                continue;
            }
        }
        if(!hit) {
            if(s.hasEnv()) {
                if constexpr(environmentEnabled) {
                    double weight=1;
                    if(previousEnvironmentNee && !previousDelta)
                        weight=powerHeuristic(previousPdf,opt.environmentDistribution->pdf({ray.d.x,ray.d.y,ray.d.z}));
                    addEnvironment(depth,beta*s.envRadiance(ray.d)*weight);
                } else addEnvironment(depth,beta*s.envRadiance(ray.d));
            }
            break;
        }
        const auto& prim=s.primitives[h.primitive]; auto m=s.materials[prim.material];
        double sharedTextureX=0,sharedTextureY=0;
        bool sharedTextureSample=false;
        coneRadius+=h.t*coneSpread;
        Vec localTex{1,1,1};
        // Preserve the legacy global-map behavior for diffuse/unlit. GGX
        // accepts an explicitly assigned material map, used by glTF metals.
        if(((m.kind==Kind::Diffuse || m.kind==Kind::Unlit) && (m.albedoMap>=0 || !s.albedoPixels.empty())) ||
           (m.kind==Kind::GGX && m.albedoMap>=0)) {
            double lod=s.albedoLod(m.albedoMap,prim,m,coneRadius);
            double u=h.uv[0]*m.uvScale[0]+m.uvOffset[0],v=h.uv[1]*m.uvScale[1]+m.uvOffset[1];
            if(opt.stochasticAlbedo) {
                const double a=rng.uniform();
                if(opt.stochasticNormal && !s.normalPixels.empty() && m.kind!=Kind::Light) {
                    sharedTextureX=rng.uniform(); sharedTextureY=rng.uniform(); sharedTextureSample=true;
                    m.color=m.color*s.sampleAlbedoStochastic(m.albedoMap,u,v,lod,a,sharedTextureX,sharedTextureY);
                } else {
                    const double b=rng.uniform(),c=rng.uniform();
                    m.color=m.color*s.sampleAlbedoStochastic(m.albedoMap,u,v,lod,a,b,c);
                }
            } else {
                localTex=s.sampleAlbedo(m.albedoMap,u,v,lod);
                m.color=m.color*localTex;
            }
        }
        double normalVariance=smoothNormalVariance(prim,h.p,coneRadius);
        if(m.kind!=Kind::Light && !s.normalPixels.empty() && h.primitive>=0) {
            const double u=h.uv[0]*m.uvScale[0]+m.uvOffset[0],v=h.uv[1]*m.uvScale[1]+m.uvOffset[1];
            Vec encoded;
            if(opt.stochasticNormal) {
                const double x=sharedTextureSample ? sharedTextureX : rng.uniform();
                const double y=sharedTextureSample ? sharedTextureY : rng.uniform();
                encoded=s.sampleNormalStochastic(u,v,x,y);
            } else encoded=s.sampleNormal(u,v);
            Vec tangentNormal=encoded*2-Vec{1,1,1};
            normalVariance=std::clamp(normalVariance+std::clamp(1-dot(tangentNormal,tangentNormal),0.,.25),0.,.25);
            h.n=prim.mappedNormalAt(h.p,h.n,encoded);
        }
        if(m.kind==Kind::GGX && normalVariance>0) m.alpha=std::sqrt(std::min(1.,m.alpha*m.alpha+normalVariance));
        Vec warp{},weft{},threadSlope{}; double coverage=1;
        int roomStyle=m.detail;
        if(roomStyle==18) m.detail=15;
        if(roomStyle==19) m.detail=0;
        if(roomStyle==16 || roomStyle==20) m.detail=8;
        if(roomStyle==17) m.detail=3;
        if(m.detail==11 || m.detail>=12) {
            int style=m.detail;
            // Derivative along increasing texture U, projected onto the local shading plane.
            m.detail=6; // isotropic fallback for missing or collapsed UVs
            double det=prim.uvU[0]*prim.uvV[1]-prim.uvU[1]*prim.uvV[0];
            if(prim.shape!=Shape::Sphere && std::abs(det)>1e-12) {
                Vec t=prim.u*prim.uvV[1]-prim.v*prim.uvU[1];
                t=t-h.n*dot(h.n,t);
                if(dot(t,t)>1e-20) {
                    warp=unit(t);
                    m.detail=style==11 ? 9 : style;
                    // Band-limit a plain weave in UV space. The ray cone estimates
                    // how many periods fit in one pixel, even across stretched UVs.
                    Vec du=prim.u*prim.uvV[1]-prim.v*prim.uvU[1];
                    Vec dv=prim.v*prim.uvU[0]-prim.u*prim.uvV[0];
                    weft=dv;
                    double area=length(cross(prim.u,prim.v));
                    if(area>1e-15) {
                        double u=h.uv[0]*m.uvScale[0]+m.uvOffset[0];
                        double v=h.uv[1]*m.uvScale[1]+m.uvOffset[1];
                        double freq=192*coneRadius*std::max(length(dv)*std::abs(m.uvScale[0]),
                                                          length(du)*std::abs(m.uvScale[1]))/area;
                        double gain=freq<1.5 ? .16*std::exp(-6*freq*freq) : 0;
                        // For the two sinusoidal slope components E[|s|^2]=amplitude^2/2.
                        // Retain filtered-out variance in the scattering width.
                        m.alpha=std::sqrt(std::min(1.,m.alpha*m.alpha+.5*(.16*.16-gain*gain)));
                        double x=384*pi*u, y=384*pi*v;
                        coverage=.80+1.25*gain*std::cos(x)*std::cos(y);
                        Vec tx=warp*(det<0 ? -1. : 1.);
                        Vec ty=unit(cross(h.n,tx));
                        if(dot(ty,dv)*det<0) ty=-ty;
                        threadSlope=(tx*(std::cos(x)*std::sin(y))+ty*(std::sin(x)*std::cos(y)))*gain;
                    }
                }
            }
        }
        if(roomStyle==20) {
            // Dark pores scatter the coat more than bright polished grain.
            double grain=std::clamp(1.9*m.color.y+.5*m.color.x,0.,1.);
            m.alpha=std::clamp(m.alpha+.18*(.45-grain),.125,.55);
            m.color=m.color*Vec{.85,.96,1.08}*(.90+.10*grain);
        } else if(m.detail==1 || m.detail==8) {
            double grain=std::clamp(1.6*m.color.x-.25,0.,1.);
            m.alpha=std::clamp(m.alpha+.16*(.55-grain),.14,.55);
            if(m.detail==8) m.alpha=std::max(.125,m.alpha*.72);
            m.color=m.color*Vec{.85,.96,1.08}*(.90+.10*grain);
        } else if(m.detail==2 || m.detail==3 || m.detail==6 || m.detail==9 || m.detail>=12) {
            bool linen=m.detail!=3;
            double u=h.p.x+.73*h.p.y, v=h.p.z+.51*h.p.y;
            double a=linen ? 120*u+2*sin(31*v)+sin(19*u+18*v) : 630*u+3*sin(117*v);
            double b=linen ? 173*v+sin(34*u) : 572*v+2*sin(99*u);
            double relief=sin(a)*sin(b);
            Vec bump=Vec{cos(a)*sin(b),.4*relief,cos(b)*sin(a)};
            h.n=unit(h.n+bump*(linen?.085:.026)+threadSlope);
            double variation=linen ? .97+.03*relief : .988+.012*sin(19*u+sin(22*v))*cos(17*v)+.008*relief;
            m.color=m.color*((m.detail==6 || m.detail==9 || m.detail>=12) ? .985+.015*relief : variation);
        } else if(m.detail==4) {
            double comb=sin(131*h.p.x+4*sin(12*h.p.z));
            h.n=unit(h.n+Vec{.13+.07*comb,0,.025*cos(213*h.p.z)});
            m.color=m.color*(2.1+.32*comb);
        }
        if(depth==1 && opt.primaryDenoiseGuide) {
            auto& guide=*opt.primaryDenoiseGuide;
            guide.normal=dot(ray.d,h.n)<0 ? h.n : -h.n;
            if(m.kind!=Kind::Light && m.kind!=Kind::Unlit) guide.albedo=m.color;
        }
        if(m.kind==Kind::Light) {
            // Shadow links change NEE visibility. Use the NEE-only estimator
            // for non-delta emitter hits so the two techniques do not use
            // inconsistent visibility in MIS; camera and delta hits remain.
            if(s.hasLinks() && !previousDelta) break;
            if(dot(h.n,-ray.d)>0) {
                Vec emittedRadiance=s.emissionRadiance(h.primitive,-ray.d);
                if(emission && depth==1) *emission=emittedRadiance;
                double w=1;
                if(!previousDelta && opt.nee) {
                    double pdf=s.lightPdf(h.primitive,previous,h.p,h.n,opt.lightSampling,&stats,previousN,spatialAtPrevious);
                    if(previousProjected) {
                        double x=0,y=0;
                        pdf*=detail::projectedQuad<false>(s.primitives[h.primitive],previous,previousN,x,y,h.p,opt.projectedQuad==2);
                    }
                    w=powerHeuristic(previousPdf,pdf);
                }
                addLight(h.primitive,beta*emittedRadiance*w,depth);
                if(opt.probe && depth==2) opt.probe->direct=result;
                if(m.detail==10 && depth<opt.maxDepth) {
                    double mu=-dot(h.n,ray.d), f=paneFresnel(mu);
                    Vec wi=ray.d+h.n*(2*mu), origin=h.p;
                    // Front reflection or the internally reflected family, at the first return.
                    if(rng.uniform()<.5*(1-f))
                        origin=origin+(ray.d+h.n*mu)*(.012/std::sqrt(1.25+mu*mu));
                    beta=beta*(2*f/(1+f));
                    ray={offset(origin,h.n,wi),wi};
                    previousDelta=true;
                    ++stats.bounce;
                    continue;
                }
            }
            break;
        }
        if(m.kind==Kind::Unlit) {
            Vec value=beta*m.color;
            if(transport::accepts(aov,depth)) accumulate(depth,value,1);
            if(opt.remainderContribution) *opt.remainderContribution=*opt.remainderContribution+value;
            break;
        }
        if(opt.depthSnapshots) {
            opt.depthSnapshots[depth]=result;
            snapshotDepth=depth;
        }
        if(depth==opt.maxDepth) break;
        if(roomStyle==16 || roomStyle==17) m.detail=roomStyle;
        // A thin leaf mixes coated reflection with diffuse backlighting.
        // Sample one hemisphere. The mixture weight cancels its selection PDF.
        if(roomStyle==19 && rng.uniform()<.28) {
            ray.d=ray.d-h.n*(2*dot(ray.d,h.n));
            m.kind=Kind::Diffuse;
            m.visible=0; // cosine proposal on the transmitted side, as in DXR
            m.color=m.color*Vec{.82,.96,.55};
        }
        Vec localPoint=h.p;
        int entryFace=h.primitive;
        // A collapsed UV chart loses its yarn axes, not its geometric connectivity.
        const bool shell=roomStyle==15 || roomStyle==18;
        if((roomStyle==14 || shell) && prim.shape!=Shape::Sphere) {
            // Backward transport: camera sees the exit, illumination enters
            // at a sampled point. Shell mode also admits adjacent triangles.
            double draw=rng.uniform();
            if(draw<.32) {
                Vec ng=unit(cross(prim.u,prim.v)), t=unit(prim.u);
                double phi=2*pi*rng.uniform();
                double sigma=m.clothSigmaUm;
                if(m.detail==6 && m.clothSigmaUm!=m.clothCrossSigmaUm) {
                    double other=m.clothCrossSigmaUm;
                    sigma=std::sqrt(.5*(sigma*sigma+other*other));
                }
                double radius=(sigma/1000000.)*std::sqrt(-2*std::log(1-draw/.32));
                double aspect=1;
                if(m.detail!=6 && (m.clothUvAxes || m.clothSigmaUm!=m.clothCrossSigmaUm)) {
                    // Use the geometric tangent plane, not the perturbed shading normal.
                    Vec du=prim.u*prim.uvV[1]-prim.v*prim.uvU[1];
                    if(dot(du,du)>1e-20) {
                        t=unit(du);
                        aspect=double(m.clothCrossSigmaUm)/m.clothSigmaUm;
                    }
                }
                Vec across=cross(ng,t);
                if(m.detail!=6 && m.clothUvAxes) {
                    Vec dv=prim.v*prim.uvU[0]-prim.u*prim.uvV[0];
                    if(dot(dv,dv)>1e-20) across=unit(dv);
                }
                Vec point=h.p+(t*std::cos(phi)+across*(std::sin(phi)*aspect))*radius;
                Vec q=point-prim.p;
                double area=dot(cross(prim.u,prim.v),ng);
                double u=dot(cross(q,prim.v),ng), v=dot(cross(prim.u,q),ng);
                if(u>=0 && v>=0 && u<=area && v<=area &&
                   (prim.shape!=Shape::Triangle || u+v<=area)) h.p=point;
                else if(roomStyle==18 && prim.shape==Shape::Triangle) {
                    ClothFrame frame{ng,t};
                    walkCloth(s,h.p,entryFace,point,m.clothFollowFrame ? &frame : nullptr);
                    if(m.clothFollowFrame && entryFace!=h.primitive) {
                        ClothFrame initial{ng,t};
                        h.n=unit(frame.from(initial,h.n));
                        ray.d=unit(frame.from(initial,ray.d));
                        warp=frame.from(initial,warp);
                        weft=frame.from(initial,weft);
                    }
                }
                else if(shell && prim.shape==Shape::Triangle) {
                    Hit next;
                    ++stats.bounce;
                    if(s.intersect({point+ng*.002,ng*(-1),1e-6,.004},next,stats,opt.brute,false,opt.hitAttributes)) {
                        const auto& face=s.primitives[next.primitive];
                        if(face.shape==Shape::Triangle && next.primitive!=h.primitive &&
                           face.material==prim.material && sameClothObject(s,h.primitive,next.primitive) &&
                           dot(unit(cross(face.u,face.v)),ng)>.8) {
                            int shared=0;
                            for(Vec a:{prim.p,prim.p+prim.u,prim.p+prim.v})
                                for(Vec b:{face.p,face.p+face.u,face.p+face.v})
                                    shared+=dot(a-b,a-b)<4e-12;
                            if(shared==2) { h.p=next.p; entryFace=next.primitive; }
                        }
                    }
                }
            } else if(shell && draw<.56 &&
                      (size_t(prim.material)>=s.clothNormalMask.size() || !s.clothNormalMask[prim.material])) {
                // Invert the Beer survival test before tracing. A boundary
                // farther than this free path cannot supply a transmission.
                Vec ng=unit(cross(prim.u,prim.v));
                double limit=std::min(.03,-std::log(std::max(1e-7,(draw-.32)/.24))/200);
                Hit back;
                double minimum=s.clothRearMM.empty() ? 0. : .001*s.clothRearMM[h.primitive];
                if(dot(ng,ray.d)<0 && limit>.00002 && limit>=minimum) {
                    ++stats.bounce;
                    if(s.intersect({h.p,ng*(-1),.00002,limit},back,stats,opt.brute,false,opt.hitAttributes)) {
                        const auto& face=s.primitives[back.primitive];
                        if(face.material==prim.material && face.shape!=Shape::Sphere &&
                           sameClothObject(s,h.primitive,back.primitive) &&
                           dot(unit(cross(face.u,face.v)),ng)<-.8) {
                            h.p=back.p; h.n=back.n; entryFace=back.primitive;
                            ray.d=ray.d-ng*(2*dot(ray.d,ng));
                        }
                    }
                }
            }
        }
        if(m.clothPairedAlbedo && m.albedoMap>=0 && !opt.stochasticAlbedo &&
           dot(h.p-localPoint,h.p-localPoint)>0) {
            const auto& f=s.primitives[entryFace];
            Vec normal=cross(f.u,f.v), q=h.p-f.p;
            double det=dot(normal,normal);
            if(det>1e-30) {
                double a=dot(cross(q,f.v),normal)/det,b=dot(cross(f.u,q),normal)/det;
                auto coord=[&](int k) {
                    return (f.uv0[k]+a*f.uvU[k]+b*f.uvV[k])*m.uvScale[k]+m.uvOffset[k];
                };
                Vec remote=s.sampleAlbedo(m.albedoMap,coord(0),coord(1),s.albedoLod(m.albedoMap,f,m,coneRadius));
                // Replace the local factor by the geometric mean, preserving black channels.
                auto gain=[](double x,double y) { return x>0 ? std::sqrt(std::max(0.,y))/std::sqrt(x) : 0.; };
                m.color=m.color*Vec{gain(localTex.x,remote.x),gain(localTex.y,remote.y),gain(localTex.z,remote.z)};
            }
        }
        if(m.spectralColumn!=UINT32_MAX) {
            const auto& step=s.spectral.steps[spectralState+m.spectralColumn];
            m.color=step.ratio;
            spectralState=step.next;
            if(response) response=&s.spectral.responses[spectralState/s.spectral.columns];
        }
        bool front=dot(ray.d,h.n)<0;
        Vec n=front ? h.n : -h.n;
        bool geometric=m.geometricContact && prim.shape!=Shape::Sphere;
        if(geometric) {
            const auto& face=s.primitives[entryFace];
            Vec ng=unit(cross(face.u,face.v));
            h.n=dot(ng,ray.d)<0 ? ng : -ng;
            if(dot(n,h.n)<=0) n=h.n;
        }
        if(dot(warp,warp)>0) {
            warp=warp-n*dot(n,warp);
            weft=weft-n*dot(n,weft);
            if(dot(warp,warp)>1e-20 && dot(weft,weft)>1e-20) {
                warp=unit(warp);
                weft=unit(weft);
            } else m.detail=6;
        }
        if(m.surfaceOptics) {
            if(dot(warp,warp)<1e-16) warp=prim.u*prim.uvV[1]-prim.v*prim.uvU[1];
            warp=sfAxis(n,warp);
            if(m.finish==Finish::Fabric) {
                Vec bump=sfClothNormal(n,warp,h.uv[0]*m.uvScale[0],h.uv[1]*m.uvScale[1],coneRadius);
                if(dot(bump,ray.d)<0 && dot(bump,h.n)>0) n=bump;
                warp=sfAxis(n,warp);
            }
        }
        if(depth==1 && m.contact) {
            Rng local(rng.state^0x94318e71u);
            double u=local.uniform(), v=local.uniform();
            Vec dir=cosineSample(n,u,v);
            Hit occ;
            ++stats.shadow;
            if(s.intersect({offset(h.p,h.n,dir),dir,1e-6,.04},occ,stats,opt.brute,false,opt.hitAttributes))
                beta=beta*(1-.42*std::pow(1-occ.t/.04,2));
        }
        if(depth==1 && aov>=transport::lobes) {
            if(m.kind==Kind::Mirror || m.kind==Kind::Glass) primary=2;
            else if(m.kind==Kind::GGX && (m.finish==Finish::Plain || m.finish==Finish::OpenPbrMetal)) primary=1;
            else if(dot(h.p-localPoint,h.p-localPoint)>0) primary=4;
        }
        const bool rough=m.kind==Kind::GGX;
        if(rough && m.visible<0) m.visible=lightingMix(s,h.p,ray.d,n,m.alpha);
        const bool cosine=m.kind==Kind::Diffuse || rough;
        if(cosine) direct(depth,h.p,h.n,n,m.color,ray.d,false,rough ? &m : nullptr,h.primitive,warp,weft,coverage,geometric);
        if constexpr(environmentEnabled) {
          previousEnvironmentNee=false;
          if(cosine && opt.nee) {
            auto envSample=opt.environmentDistribution->sample(environmentRng->uniform(),environmentRng->uniform(),environmentRng->uniform());
            Vec wi{envSample.direction.x,envSample.direction.y,envSample.direction.z};
            double cs=std::max(0.0,dot(n,wi));
            if(cs>0 && (!geometric || dot(h.n,wi)>0)) {
                double bsdfPdf=rough ? proposalPdf(m.alpha,m.visible,n,ray.d,wi) : cs/pi;
                if(opt.terminalNee && !rough && depth+1==opt.maxDepth) bsdfPdf=0;
                Ray shadow{offset(h.p,h.n,wi),wi};
                Hit sh; ++stats.shadow;
                if(!s.intersect(shadow,sh,stats,opt.brute,true,opt.hitAttributes)) {
                    Vec factor=m.color*(cs/pi);
                    if(rough) factor=layeredTint(depth,m,n,ray.d,wi,warp,weft,coverage)*(cs/pi);
                    if(geometric) factor=factor*horizonMask(h.n,n,wi);
                    addEnvironment(depth+1,beta*factor*s.envRadiance(wi)*(powerHeuristic(envSample.pdf,bsdfPdf)/envSample.pdf));
                }
            }
              previousEnvironmentNee=true;
          }
        }
        if(opt.terminalNee && m.kind==Kind::Diffuse && depth+1==opt.maxDepth) break;
        // Early contributions use all samples. Estimate only the tail
        // with the first half of the randomized Sobol sequence.
        if(depth==opt.prefixDepth) {
            if(opt.sampleId>=uint32_t(opt.prefixCount)) break;
            beta=beta*2;
        }
        previousProjected=opt.projectedQuad && cosine && !rough;
        Vec wi; previous=h.p; previousN=n; previousDelta=!cosine;
        if(cosine) {
            if(opt.probe && depth==1) {
                Rng copy=rng;
                const int radial=int(4*copy.uniform());
                opt.probe->bin=radial*8+int(8*copy.uniform());
                opt.probe->direct=result;
            }
            bool visible=m.visible==1 || (m.visible>0 && sample(depth,3)<m.visible);
            double u=sample(depth,4),v=sample(depth,5);
            wi=visible ? visibleUV(n,ray.d,m.alpha,u,v) : cosineSample(n,u,v);
            double l=dot(n,wi);
            if(!(l>0) || (geometric && dot(h.n,wi)<=0)) break;
            if(geometric) beta=beta*horizonMask(h.n,n,wi);
            previousPdf=proposalPdf(m.alpha,m.visible,n,ray.d,wi);
            if(rough && m.finish!=Finish::Plain) {
                beta=beta*layeredTint(depth,m,n,ray.d,wi,warp,weft,coverage)*(l/(pi*previousPdf));
            } else {
                beta=beta*m.color;
                if(rough && s.fold && m.visible==1 && m.invLoss==0) {
                    double a2=m.alpha*m.alpha,nl=std::min(l,1.);
                    beta=beta*(2*nl/(nl+std::sqrt(a2+(1-a2)*nl*nl)));
                } else if(rough) beta=beta*(ggxWeight(m,n,ray.d,wi)*l/(pi*previousPdf));
            }
        } else if(m.kind==Kind::Mirror) {
            wi=unit(ray.d-n*(2*dot(ray.d,n))); beta=beta*m.color;
        } else {
            double ei=front ? 1 : m.ior, et=front ? m.ior : 1;
            double ci=std::clamp(-dot(ray.d,n),0.0,1.0), ct, F=fresnel(ci,ei,et,ct);
            if(sample(depth,3)<F) wi=unit(ray.d+n*(2*ci));
            else {
                if(depth==1) primary=3;
                double eta=ei/et;
                if(!s.fold) ct=std::sqrt(std::max(0.0,1-eta*eta*(1-ci*ci)));
                wi=unit(ray.d*eta+n*(eta*ci-ct));
                beta=beta*(eta*eta); etaScale/=eta*eta;
            }
            beta=beta*m.color;
        }
        if(!survive(depth,h.p)) break;
        if(cosine) coneSpread=std::max(coneSpread,.25);
        else {
            double scale=m.kind==Kind::Glass ? std::max(m.ior,1/m.ior) : 1;
            double curvature=prim.shape==Shape::Sphere ? 1/prim.radius : 0;
            coneSpread=scale*(coneSpread+2*curvature*coneRadius/std::max(std::abs(dot(n,ray.d)),.05));
            if(rough) coneSpread=std::max(coneSpread,.5*m.alpha);
        }
        ray={offset(h.p,h.n,wi),wi}; ++stats.bounce;
    }
    if(opt.depthSnapshots)
        for(int d=snapshotDepth+1;d<=opt.maxDepth;++d) opt.depthSnapshots[d]=result;
#ifdef RT_REPLAY
    if(pass==Capture) traces.record(result);
#endif
    return result;
}
Vec trace(const Scene& s,Ray ray,Rng& rng,const Options& opt,Stats& stats,Rng* shadowRng,Vec* emission,Vec* secondXYZ) {
    if(opt.environmentDistribution)
        return traceImpl<true,false>(s,ray,rng,opt,stats,shadowRng,emission,secondXYZ);
    return traceImpl<false,false>(s,ray,rng,opt,stats,shadowRng,emission,secondXYZ);
}
Vec traceWithPrimaryHit(const Scene& s,Ray ray,Rng& rng,const Options& opt,Stats& stats,
                        Rng* shadowRng,Vec* emission,Vec* secondXYZ) {
    if(opt.environmentDistribution)
        return traceImpl<true,true>(s,ray,rng,opt,stats,shadowRng,emission,secondXYZ);
    return traceImpl<false,true>(s,ray,rng,opt,stats,shadowRng,emission,secondXYZ);
}
void writePfm(const std::string& path,int width,int height,const std::vector<Vec>& pixels) {
    std::ofstream f(path,std::ios::binary); if(!f) throw std::runtime_error("cannot write "+path);
    // PFM uses a negative scale for little-endian data.
    uint16_t endian=1; bool little=*reinterpret_cast<unsigned char*>(&endian)==1;
    f<<"PF\n"<<width<<" "<<height<<"\n"<<(little ? "-1.0" : "1.0")<<"\n";
    std::vector<float> row(size_t(width)*3);
    for(int y=height-1;y>=0;--y) {
        for(int x=0;x<width;++x) {
            const Vec& p=pixels[size_t(y)*width+x];
            size_t i=size_t(x)*3;
            row[i]=float(p.x); row[i+1]=float(p.y); row[i+2]=float(p.z);
        }
        f.write(reinterpret_cast<const char*>(row.data()),row.size()*sizeof(float));
    }
    if(!f) throw std::runtime_error("failed writing "+path);
}
}
