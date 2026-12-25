#ifdef RT_REPLAY
#include "replay.hpp"
#endif
#include "rt.hpp"
#include "camera2d.h"
#include <fstream>
#include <filesystem>
#if defined(_MSC_VER) && defined(_M_X64)
#include <intrin.h>
#endif
#if defined(__SSE2__) || defined(_M_X64)
#include <emmintrin.h>
#define RT_SSE2 1
#endif
#include <numeric>
#include <type_traits>
#include <sstream>
#include <stdexcept>
#include <unordered_map>
#include <cstring>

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

void Box::add(Vec p) {
    lo={std::min(lo.x,p.x),std::min(lo.y,p.y),std::min(lo.z,p.z)};
    hi={std::max(hi.x,p.x),std::max(hi.y,p.y),std::max(hi.z,p.z)};
}
void Box::add(const Box& b) { add(b.lo); add(b.hi); }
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
bool Box::hit(const Ray& r,double limit) const {
    double near=r.lo, far=std::min(r.hi,limit);
    for(int i=0;i<3;++i) {
        if(r.d[i]==0) {
            if(r.o[i]<lo[i] || r.o[i]>hi[i]) return false;
            continue;
        }
        double a=(lo[i]-r.o[i])/r.d[i], b=(hi[i]-r.o[i])/r.d[i];
        if(a>b) std::swap(a,b);
        // Enlarge the far endpoint to reduce false negatives at grazing intersections.
        b=std::nextafter(b,INFINITY);
        near=std::max(near,a); far=std::min(far,b);
        if(near>far) return false;
    }
    return near<=far;
}
Box Primitive::bounds() const {
    Box b;
    if(shape==Shape::Sphere) {
        Vec r{radius,radius,radius}; b.add(p-r); b.add(p+r);
    } else {
        b.add(p); b.add(p+u); b.add(p+v);
        if(shape==Shape::Quad) b.add(p+u+v);
    }
    // Zero-thickness quads need a nonzero box in finite precision.
    Vec e{1e-8,1e-8,1e-8}; b.lo=b.lo-e; b.hi=b.hi+e;
    return b;
}
Vec Primitive::center() const {
    return shape==Shape::Sphere ? p : p+(u+v)*(shape==Shape::Triangle ? 1.0/3 : 0.5);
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
bool Primitive::intersect(const Ray& r,double& t,Vec& n) const {
    if(shape==Shape::Sphere) {
        Vec oc=r.o-p;
        double a=dot(r.d,r.d), b=dot(oc,r.d), c=dot(oc,oc)-radius*radius;
        double disc=b*b-a*c;
        if(disc<0 || a==0) return false;
        double q=-b-std::copysign(std::sqrt(disc),b);
        double t0=q==0 ? -b/a : q/a, t1=q==0 ? t0 : c/q;
        if(t0>t1) std::swap(t0,t1);
        double d=t0>=r.lo ? t0 : t1;
        if(d<r.lo || d>std::min(r.hi,t)) return false;
        t=d; n=(r.o+r.d*t-p)/radius; return true;
    }
    return intersectFace(r,t,n,nullptr);
}
bool Primitive::intersectFace(const Ray& r,double& t,Vec& n,const FaceData* data) const {
    Vec cr=data ? data->cr : cross(u,v);
    double denom=dot(cr,r.d);
    if(denom==0) return false;
    double d=dot(p-r.o,cr)/denom;
    if(d<r.lo || d>std::min(r.hi,t)) return false;
    Vec w=r.o+r.d*d-p;
    double uu=data ? data->uu : dot(u,u), uv=data ? data->uv : dot(u,v);
    double vv=data ? data->vv : dot(v,v), wu=dot(w,u), wv=dot(w,v);
    double det=data ? data->det : uu*vv-uv*uv;
    double s=(wu*vv-wv*uv)/det, q=(wv*uu-wu*uv)/det;
    if(s<0 || s>1 || q<0 || q>1) return false;
    if(shape==Shape::Triangle && s+q>1) return false;
    t=d; n=data ? data->normal : cr/std::sqrt(dot(cr,cr)); return true;
}
static Vec readVec(std::istringstream& in) {
    Vec v; if(!(in>>v.x>>v.y>>v.z) || !std::isfinite(v.x) || !std::isfinite(v.y) || !std::isfinite(v.z))
        throw std::runtime_error("invalid vector");
    return v;
}
static bool objResolveIndex(const std::string& token,size_t vertexCount,size_t& out) {
    size_t slash=token.find('/');
    std::string head=slash==std::string::npos ? token : token.substr(0,slash);
    if(head.empty()) return false;
    long long id;
    try {
        size_t pos=0;
        id=std::stoll(head,&pos);
        if(pos!=head.size()) return false;
    } catch(...) { return false; }
    if(id==0) return false;
    long long resolved=id>0 ? id : (long long)vertexCount+id+1;
    if(resolved<1 || (size_t)resolved>vertexCount) return false;
    out=(size_t)resolved-1;
    return true;
}
static int appendObjMesh(Scene& scene,int defaultMaterial,const std::unordered_map<std::string,int>& materialNames,
                         const std::string& objPath,const std::string& baseDir) {
    fs::path full(objPath);
    if(full.is_relative()) full=fs::path(baseDir)/full;
    std::ifstream in(full);
    if(!in) throw std::runtime_error("cannot open obj: "+objPath);
    std::vector<Vec> verts;
    std::string line;
    int added=0,objLine=0;
    int currentMaterial=defaultMaterial;
    while(std::getline(in,line)) {
        ++objLine;
        if(auto h=line.find('#'); h!=std::string::npos) line.resize(h);
        std::istringstream ss(line);
        std::string tag;
        if(!(ss>>tag)) continue;
        try {
            if(tag=="v") {
                Vec p;
                if(!(ss>>p.x>>p.y>>p.z) || !std::isfinite(p.x) || !std::isfinite(p.y) || !std::isfinite(p.z))
                    throw std::runtime_error("invalid vertex");
                verts.push_back(p);
            } else if(tag=="usemtl") {
                std::string groupName;
                if(ss>>groupName) {
                    auto found=materialNames.find(groupName);
                    currentMaterial=found!=materialNames.end() ? found->second : defaultMaterial;
                }
            } else if(tag=="f") {
                std::vector<size_t> idx;
                std::string ref;
                while(ss>>ref) {
                    size_t vi=0;
                    if(!objResolveIndex(ref,verts.size(),vi))
                        throw std::runtime_error("invalid face reference: "+ref);
                    idx.push_back(vi);
                }
                if(idx.size()<3) continue;
                for(size_t i=1;i+1<idx.size();++i) {
                    Vec a=verts[idx[0]], b=verts[idx[i]], c=verts[idx[i+1]];
                    Vec u=b-a, v=c-a;
                    if(length(cross(u,v))<=1e-12) continue;
                    Primitive pr;
                    pr.shape=Shape::Triangle;
                    pr.material=currentMaterial;
                    pr.p=a; pr.u=u; pr.v=v;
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
static bool readPfm(const std::string& path,std::vector<Vec>& pixels,int& width,int& height,double& fileScale) {
    std::ifstream in(path,std::ios::binary);
    if(!in) return false;
    std::string magic;
    if(!(in>>magic) || (magic!="PF" && magic!="Pf")) return false;
    int channels=magic=="PF" ? 3 : 1;
    if(!(in>>width>>height) || width<=0 || height<=0) return false;
    double scale;
    if(!(in>>scale) || !std::isfinite(scale) || scale==0) return false;
    in.get();
    bool fileLittle=scale<0;
    fileScale=std::abs(scale);
    size_t count=size_t(width)*size_t(height)*size_t(channels);
    std::vector<float> data(count);
    in.read(reinterpret_cast<char*>(data.data()),std::streamsize(count*sizeof(float)));
    if(!in) return false;
    if(!fileLittle) {
        for(float& value:data) {
            uint32_t bits;
            std::memcpy(&bits,&value,sizeof(bits));
            bits=((bits&0x000000FFu)<<24)|((bits&0x0000FF00u)<<8)|
                 ((bits&0x00FF0000u)>>8)|((bits&0xFF000000u)>>24);
            std::memcpy(&value,&bits,sizeof(value));
        }
    }
    pixels.assign(size_t(width)*size_t(height),Vec{});
    for(int fileRow=0;fileRow<height;++fileRow) {
        int imageRow=height-1-fileRow;
        for(int x=0;x<width;++x) {
            size_t src=(size_t(fileRow)*size_t(width)+size_t(x))*size_t(channels);
            Vec c=channels==3 ? Vec{data[src],data[src+1],data[src+2]}
                              : Vec{data[src],data[src],data[src]};
            pixels[size_t(imageRow)*size_t(width)+size_t(x)]=c;
        }
    }
    return true;
}
void Scene::load(const std::string& path) {
#ifdef RT_WITH_EMBREE
    embree.reset();
#endif
    std::ifstream f(path); if(!f) throw std::runtime_error("cannot open scene: "+path);
    materials.clear(); primitives.clear(); lights.clear(); nodes.clear(); packed.clear(); compactNodes.clear(); tiledNodes.clear(); quantizedNodes.clear(); order.clear(); medium=Medium{};
    envColor=Vec{}; envPixels.clear(); envWidth=envHeight=0; envScale=1;
    std::unordered_map<std::string,int> names;
    std::string line; int lineNo=0; bool camera=false, size=false;
    while(std::getline(f,line)) {
        ++lineNo; auto comment=line.find('#'); if(comment!=std::string::npos) line.resize(comment);
        std::istringstream in(line); std::string op; if(!(in>>op)) continue;
        try {
            if(op=="size") {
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
                if(kind=="diffuse") m.kind=Kind::Diffuse;
                else if(kind=="ggx1" || kind=="ggx" || kind=="ggxms" || kind=="ggxauto") m.kind=Kind::GGX;
                else if(kind=="mirror") m.kind=Kind::Mirror;
                else if(kind=="glass") m.kind=Kind::Glass;
                else if(kind=="light") m.kind=Kind::Light;
                else throw std::runtime_error("unknown material kind");
                m.color=readVec(in);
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
            } else if(op=="photometry") {
                std::string name,file;
                if(!(in>>name>>file) || !names.count(name))
                    throw std::runtime_error("photometry requires a known material and profile path");
                Material& material=materials[names.at(name)];
                if(material.kind!=Kind::Light || material.photometryOffset!=UINT32_MAX)
                    throw std::runtime_error("photometry requires a light material with no previous profile");
                fs::path full=file;
                if(full.is_relative()) full=fs::path(path).parent_path()/full;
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
                appendObjMesh(*this,mat,names,objFile,fs::path(path).parent_path().string());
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
                if(full.is_relative()) full=fs::path(path).parent_path()/full;
                std::vector<Vec> pixels; int mapWidth=0,mapHeight=0; double fileScale=1;
                if(!readPfm(full.string(),pixels,mapWidth,mapHeight,fileScale))
                    throw std::runtime_error("cannot read envmap: "+file);
                envPixels=std::move(pixels);
                envWidth=mapWidth; envHeight=mapHeight;
                envScale=requested*fileScale;
                envColor=Vec{};
            } else throw std::runtime_error("unknown command");
            std::string extra; if(in>>extra) throw std::runtime_error("unexpected trailing input");
        } catch(const std::exception& e) {
            throw std::runtime_error(path+":"+std::to_string(lineNo)+": "+e.what());
        }
    }
    if(!camera || !size || primitives.empty()) throw std::runtime_error("scene needs camera, size and geometry");
    for(int id:lights) {
        const auto& p=primitives[id];
        if(materials[p.material].photometryOffset!=UINT32_MAX && p.shape!=Shape::Quad)
            throw std::runtime_error("photometric light profiles require quad emitters");
    }
}

Vec Scene::emissionRadiance(int primitive,Vec outgoing) const {
    const auto& p=primitives.at(size_t(primitive));
    const auto& material=materials.at(size_t(p.material));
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

void Scene::packSpheres() {
    packetByFirst.assign(order.size(),-1);
    sphereBlocks.clear();
    if(!avx || !eight) return;
    auto pack=[&](const auto& tree) {
        for(const auto& node:tree) for(int j=0;j<node.count;j++) {
            if(node.child[j]>=0) continue;
            int ref=~node.child[j];
            int first=inlineLeaves ? ref>>2 : nodes[ref].begin;
            int count=inlineLeaves ? 1+(ref&3) : nodes[ref].end-first;
            if(count<minLanes) continue;
            Sphere4 block;
            bool all=true;
            for(int i=0;i<count;i++) {
                const auto& pr=primitives[order[first+i]];
                if(pr.shape!=Shape::Sphere) { all=false; break; }
                block.x[i]=pr.p.x; block.y[i]=pr.p.y; block.z[i]=pr.p.z;
                block.r2[i]=pr.radius*pr.radius;
            }
            if(all) {
                packetByFirst[first]=int(sphereBlocks.size());
                sphereBlocks.push_back(block);
            }
        }
    };
    if(!tiledNodes.empty()) pack(tiledNodes);
    else if(compact) pack(compactNodes);
    else pack(packed);
}
void Scene::makeTiledNodes() {
    tiledNodes.clear();
    tiledNodes.resize(compactNodes.size());
    for(size_t i=0;i<compactNodes.size();i++) {
        auto& dst=tiledNodes[i]; const auto& src=compactNodes[i];
        dst.count=src.count;
        for(int j=0;j<src.count;j++) {
            dst.child[j]=src.child[j];
            for(int a=0;a<3;a++) {
                dst.block[j/4].lo[a][j%4]=src.lo[a][j];
                dst.block[j/4].hi[a][j%4]=src.hi[a][j];
            }
        }
    }
}
void Scene::build() {
#ifdef RT_WITH_EMBREE
    embree.reset();
#endif
    segments.prefix.clear();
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
    nodes.clear(); packed.clear(); compactNodes.clear(); tiledNodes.clear(); quantizedNodes.clear(); order.resize(primitives.size()); std::iota(order.begin(),order.end(),0);
    prepareLights();
    if(!order.empty()) {
        buildNode(0,int(order.size()));
        if(eight) {
            if(avx && !hasAvx2()) avx=false;
            if(compact) inlineLeaves=true;
            if(inlineLeaves && order.size()>(1u<<29)) throw std::runtime_error("Inline BVH8 index overflow");
            pack8(0);
            if(inlineLeaves) std::vector<Node>().swap(nodes);
            if(compact) {
                // Directed rounding in storage; traversal stays FP64.
                compactNodes.resize(packed.size());
                auto outward=[](double x,bool lower) {
                    if(!std::isfinite(x) || std::abs(x)>std::numeric_limits<float>::max())
                        throw std::runtime_error("Bounds outside FP32 range");
                    float y=float(x);
                    if(lower ? y>x : y<x)
                        y=std::nextafter(y,lower ? -std::numeric_limits<float>::infinity()
                                               : std::numeric_limits<float>::infinity());
                    return y;
                };
                for(size_t i=0;i<packed.size();i++) {
                    auto& dst=compactNodes[i]; const auto& src=packed[i];
                    dst.count=src.count;
                    for(int j=0;j<src.count;j++) {
                        dst.child[j]=src.child[j];
                        for(int a=0;a<3;a++) {
                            dst.lo[a][j]=outward(src.lo[a][j],true);
                            dst.hi[a][j]=outward(src.hi[a][j],false);
                        }
                    }
                }
                std::vector<Node8>().swap(packed);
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
    lightTree.clear(); leafPosition.clear();
    lightInfo.clear(); lightGeometry.clear(); lightPowers.clear(); lightCdf.clear(); lightIndices.assign(primitives.size(),-1);
    if(cacheLightGeometry) lightGeometry.reserve(lights.size());
    double totalPower=0;
    for(size_t i=0;i<lights.size();++i) {
        int id=lights[i]; const auto& p=primitives.at(id);
        Vec c=materials.at(p.material).color;
        double power=p.area()*(0.2126*c.x+0.7152*c.y+0.0722*c.z);
        Vec areaVector=cross(p.u,p.v);
        lightInfo.push_back({p.center(),unit(areaVector),power});
        if(cacheLightGeometry) lightGeometry.push_back({areaVector,p.area()});
        lightIndices[id]=int(i); totalPower+=power;
    }
    double cumulative=0;
    for(const auto& light:lightInfo) {
        double p=totalPower>0 && std::isfinite(totalPower) ? light.power/totalPower : 1.0/lights.size();
        lightPowers.push_back(p); cumulative+=p; lightCdf.push_back(cumulative);
    }
    if(!lightCdf.empty()) lightCdf.back()=1;
}
bool Scene::hasEnv() const {
    return !envPixels.empty() || maxcomp(envColor)>0;
}
Vec Scene::envRadiance(Vec direction) const {
    if(envPixels.empty()) return envColor;
    Vec d=unit(direction);
    double u=0.5+std::atan2(d.z,d.x)/(2*pi);
    double v=std::acos(std::clamp(d.y,-1.0,1.0))/pi;
    int ix=int(u*envWidth);
    int iy=int(v*envHeight);
    ix=std::clamp(ix,0,envWidth-1);
    iy=std::clamp(iy,0,envHeight-1);
    return envPixels[size_t(iy)*size_t(envWidth)+size_t(ix)]*envScale;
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
template<int N> static int splitBins(Scene& scene,int begin,int end,const Box& centers) {

    struct Bin {
        Box box;
        int count=0;
        void merge(const Bin& x) { if(x.count) { box.add(x.box); count+=x.count; } }
        double cost() const {
            if(!count) return 0;
            Vec d=box.hi-box.lo;
            return count*(d.x*d.y+d.y*d.z+d.z*d.x);
        }
    };
    auto bin=[&](int id,int axis) {
        double t=(scene.primitives[id].center()[axis]-centers.lo[axis])/
                 (centers.hi[axis]-centers.lo[axis]);
        return int(std::clamp(t*N,0.,double(N-1)));
    };
    double best=INFINITY;
    int axis=-1,cut=0;
    for(int a=0;a<3;a++) {
        double span=centers.hi[a]-centers.lo[a];
        if(!(span>0 && std::isfinite(span))) continue;
        Bin bins[N],prefix[N],right;
        for(int i=begin;i<end;i++) {
            int id=scene.order[i];
            auto& b=bins[bin(id,a)];
            b.box.add(scene.primitives[id].bounds());
            ++b.count;
        }
        prefix[0]=bins[0];
        for(int i=1;i<N;i++) { prefix[i]=prefix[i-1]; prefix[i].merge(bins[i]); }
        for(int i=N-1;i>0;i--) {
            right.merge(bins[i]);
            const auto& left=prefix[i-1];
            double cost=left.cost()+right.cost();
            if(left.count && right.count && cost<best) { best=cost; axis=a; cut=i; }
        }
    }
    if(axis<0) return begin;
    return int(std::partition(scene.order.begin()+begin,scene.order.begin()+end,
               [&](int id){return bin(id,axis)<cut;})-scene.order.begin());
}
static int splitBins(Scene& scene,int begin,int end,const Box& centers) {
    switch(scene.sahBins) {
    case 4: return splitBins<4>(scene,begin,end,centers);
    case 8: return splitBins<8>(scene,begin,end,centers);
    case 16: return splitBins<16>(scene,begin,end,centers);
    case 32: return splitBins<32>(scene,begin,end,centers);
    default: throw std::runtime_error("invalid SAH bin count");
    }
}
int Scene::buildNode(int begin,int end,int depth) {
    Node node; node.begin=begin; node.end=end; Box centers;
    for(int i=begin;i<end;++i) { const auto& p=primitives[order[i]]; node.box.add(p.bounds()); centers.add(p.center()); }
    int index=int(nodes.size()); nodes.push_back(node);
    if(end-begin<=4) return index;
    Vec extent=centers.hi-centers.lo; int axis=0;
    if(extent.y>extent.x) axis=1;
    if(extent.z>extent[axis]) axis=2;
    // After 24 SAH levels median splits bound total depth below 56 for int sizes.
    int mid=sah && depth<24 ? splitBins(*this,begin,end,centers) : begin;
    if(mid<=begin || mid>=end) {
        mid=begin+(end-begin)/2;
        std::nth_element(order.begin()+begin,order.begin()+mid,order.begin()+end,[&](int a,int b) {
            double x=primitives[a].center()[axis], y=primitives[b].center()[axis];
            return x==y ? a<b : x<y;
        });
    }
    int left=buildNode(begin,mid,depth+1), right=buildNode(mid,end,depth+1);
    nodes[index].left=left; nodes[index].right=right; return index;
}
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

int Scene::pack8(int root) {
    int index=int(packed.size());
    packed.emplace_back();
    Node8 result;
    auto gather=[&](auto&& self,int id,int depth)->void {
        const Node& n=nodes[id];
        if(n.left>=0 && depth<3) {
            self(self,n.left,depth+1);
            self(self,n.right,depth+1);
            return;
        }
        int j=result.count++;
        for(int a=0;a<3;a++) {
            result.lo[a][j]=n.box.lo[a];
            result.hi[a][j]=n.box.hi[a];
        }
        if(n.left<0) result.child[j]=inlineLeaves ? ~((n.begin<<2)|(n.end-n.begin-1)) : ~id;
        else result.child[j]=pack8(id);
    };
    gather(gather,root,0);
    packed[index]=result;
    return index;
}

template<class T> static unsigned scalar8(const T& n,const Ray& r,double limit,double* entry) {
    unsigned mask=0;
    for(int j=0;j<n.count;j++) {
        double nearT=r.lo,farT=std::min(limit,r.hi);
        for(int a=0;a<3;a++) {
            double lo=*boundLo(n,a,j),hi=*boundHi(n,a,j);
            if(r.d[a]==0) {
                if(r.o[a]<lo || r.o[a]>hi) { farT=-INFINITY; break; }
            } else {
                double x=(lo-r.o[a])/r.d[a],y=(hi-r.o[a])/r.d[a];
                if(x>y) std::swap(x,y);
                nearT=std::max(nearT,x);
                farT=std::min(farT,std::nextafter(y,INFINITY));
                if(nearT>farT) break;
            }
        }
        entry[j]=nearT;
        if(nearT<=farT) mask|=1u<<j;
    }
    return mask;
}

bool Scene::hasSimd() {
#ifdef RT_SSE2
    return true;
#else
    return false;
#endif
}

// Two boxes per SSE2 vector. At a slab boundary recheck the exact scalar
// nextafter rule. Since nextafter is monotone, a one-ULP gap is sufficient.
static int pairMask(const Box& x,const Box& y,const Ray& ray,double limit) {
#ifdef RT_SSE2
    if(ray.d.x!=0 && ray.d.y!=0 && ray.d.z!=0) {
        __m128d lo=_mm_set1_pd(ray.lo),hi=_mm_set1_pd(std::min(ray.hi,limit));
        for(int i=0;i<3;i++) {
            __m128d o=_mm_set1_pd(ray.o[i]),d=_mm_set1_pd(ray.d[i]);
            __m128d a=_mm_div_pd(_mm_sub_pd(_mm_set_pd(y.lo[i],x.lo[i]),o),d);
            __m128d b=_mm_div_pd(_mm_sub_pd(_mm_set_pd(y.hi[i],x.hi[i]),o),d);
            lo=_mm_max_pd(lo,_mm_min_pd(a,b));
            hi=_mm_min_pd(hi,_mm_max_pd(a,b));
        }
        int mask=_mm_movemask_pd(_mm_cmple_pd(lo,hi));
        // An outward expansion can only rescue a miss at the next double.
        // Widen positive finite far endpoints by one representable step.
        __m128d upper=_mm_castsi128_pd(_mm_add_epi64(_mm_castpd_si128(_mm_max_pd(hi,_mm_setzero_pd())),_mm_set1_epi64x(1)));
        if(ray.lo>0 && !_mm_movemask_pd(_mm_and_pd(_mm_cmpgt_pd(lo,hi),_mm_cmple_pd(lo,upper))))
            return mask;
    }
#endif
    return int(x.hit(ray,limit)) | (int(y.hit(ray,limit))<<1);
}
bool Scene::intersect(const Ray& ray,Hit& h,Stats& stats,bool brute,bool any) const {
#ifdef RT_WITH_EMBREE
    if(!brute && embree) return intersectEmbree(ray,h,stats,any);
#endif
#ifdef RT_REPLAY
    if(pass==SkipQuery) {
        h.t=ray.hi; h.primitive=-1;
        return queries.read(h);
    }
    bool result=traverseRecorded(ray,h,stats,brute,any);
    return pass==Capture ? queries.record(result,h) : result;
}
bool Scene::traverseRecorded(const Ray& ray,Hit& h,Stats& stats,bool brute,bool any) const {
#endif
    h.t=ray.hi; h.primitive=-1;
    auto test=[&](int i) {
        ++stats.primitiveTests; Vec n; double t=h.t;
#ifdef RT_REPLAY
        if(pass==SkipShape) return shapes.read(h);
        if(pass==Capture) {
            bool found=primitives[i].intersect(ray,t,n);
            if(found) { h.t=t; h.n=n; h.p=ray.o+ray.d*t; h.primitive=i; }
            return shapes.record(found,h);
        }
#endif
        int face=(brute || faceIndex.empty()) ? -1 : faceIndex[i];
        if(face>=0 ? primitives[i].intersectFace(ray,t,n,&faceData[face])
                   : primitives[i].intersect(ray,t,n)) {
            h.t=t; h.n=n; h.p=ray.o+ray.d*t; h.primitive=i; return true;
        }
        return false;
    };
    if(brute) {
        for(int i=0;i<int(primitives.size());++i) if(test(i) && any) return true;
    } else if(!quantizedNodes.empty()) {
        std::array<int,64> stack{}; int count=0; stack[count++]=0;
        while(count) {
            const auto& node=quantizedNodes[stack[--count]]; ++stats.boxTests;
            if(!decode(node).hit(ray,h.t)) continue;
            if(node.left<0) {
                for(int i=node.begin;i<node.end;++i) if(test(order[i]) && any) return true;
            } else { stack[count++]=node.right; stack[count++]=node.left; }
        }
    } else if(!packed.empty() || !compactNodes.empty() || !tiledNodes.empty()) {
        auto traverse=[&](const auto& tree) {
            // At most ceil(56/3) levels, each contributes at most seven siblings.
            struct Work { int id; double t; };
            Work todo[160];
            int size=1;
            todo[0]={0,ray.lo};
            const bool vectorize=avx && ray.d.x!=0 && ray.d.y!=0 && ray.d.z!=0;
            Vec inv{};
            bool useInv=false;
            if constexpr(!std::is_same_v<std::decay_t<decltype(tree[0])>,Node8>) {
                if(reciprocal && vectorize && ray.lo>=1e-100 && ray.lo<=1e100) {
                    useInv=true;
                    for(int a=0;a<3;a++)
                        useInv &= std::abs(ray.o[a])<=1e100 && std::abs(ray.d[a])>=1e-100
                            && std::abs(ray.d[a])<=1e100;
                    if(useInv) inv={1/ray.d.x,1/ray.d.y,1/ray.d.z};
                }
            }
            while(size) {
                auto w=todo[--size];
                if((nearFirst || adaptive || nearestOnly) && w.t>h.t) continue;
                if(w.id<0) {
                    int ref=~w.id;
                    int first=inlineLeaves ? ref>>2 : nodes[ref].begin;
                    int stop=inlineLeaves ? first+1+(ref&3) : nodes[ref].end;
#ifdef RT_WITH_EMBREE
                    if(stats.leafVisits) stats.leafVisits->push_back(first);
#endif
                    if(!packetByFirst.empty() && packetByFirst[first]>=0) {
                        int count=stop-first;
                        double distances[4];
                        ++stats.spherePackets;
                        stats.sphereLanes+=count;
                        unsigned fallback=0;
                        unsigned hits=sphereMask(sphereBlocks[packetByFirst[first]],ray,h.t,
                                                 sphereMode==1 || sphereMode==4,sphereGuardThreshold,distances,
                                                 sphereMode==3 || sphereMode==4 ? &fallback : nullptr)&((1u<<count)-1);
                        fallback&=(1u<<count)-1;
                        if(sphereMode>=2) stats.primitiveTests+=count;
                        for(int j=0;j<count && hits;j++,hits>>=1) if(hits&1) {
                            ++stats.sphereCandidates;
                            int id=order[first+j];
                            if(sphereMode==1 || sphereMode==4 || (fallback&(1u<<j))) {
                                if(fallback&(1u<<j)) ++stats.sphereFallbacks;
                                if(test(id) && any) return true;
                            } else if(distances[j]<=h.t) {
                                const auto& pr=primitives[id];
                                h.primitive=id; h.t=distances[j]; h.p=ray.o+ray.d*h.t;
                                h.n=(h.p-pr.p)/pr.radius;
                                if(any) return true;
                            }
                        }
                    } else for(int j=first;j<stop;j++) if(test(order[j]) && any) return true;
                    continue;
                }
                const auto& n=tree[w.id];
                stats.boxTests+=n.count;
                double entry[8];
                unsigned mask;
                if constexpr(!std::is_same_v<std::decay_t<decltype(tree[0])>,Node8>) {
                    if(useInv) mask=mask8Inv(n,ray,inv,h.t,entry);
                    else mask=vectorize ? mask8Avx(n,ray,h.t,entry) : scalar8(n,ray,h.t,entry);
                } else mask=vectorize ? mask8Avx(n,ray,h.t,entry) : scalar8(n,ray,h.t,entry);
                // Any-hit rays need a blocker, not the closest primitive.
                bool sortNear=nearFirst || (adaptive && !any && (mask & (mask-1)));
                int start=size;
                for(int j=n.count-1;j>=0;j--) if(mask&(1u<<j)) {
                    int pos=size++;
                    if(sortNear) while(pos>start && todo[pos-1].t<entry[j]) {
                        todo[pos]=todo[pos-1]; --pos;
                    }
                    todo[pos]={n.child[j],entry[j]};
                }
                if(nearestOnly && !any && size>start+1) {
                    int nearest=start;
                    for(int k=start+1;k<size;k++) if(todo[k].t<todo[nearest].t) nearest=k;
                    std::swap(todo[nearest],todo[size-1]);
                }
            }
            return h.primitive>=0;
        };
        if(tileBvh && !tiledNodes.empty()) return traverse(tiledNodes);
        return compactNodes.empty() ? traverse(packed) : traverse(compactNodes);
    } else if(wide && !nodes.empty()) {
        // Collapse two levels on traversal. No separate packed tree.
        int stack[128],size=0;
        ++stats.boxTests;
        if(nodes[0].box.hit(ray,h.t)) stack[size++]=0;
        while(size) {
            const auto& n=nodes[stack[--size]];
            if(n.left<0) {
                for(int j=n.begin;j<n.end;j++) if(test(order[j]) && any) return true;
                continue;
            }
            int ids[4],num=0;
            for(int id:{n.left,n.right}) {
                const auto& child=nodes[id];
                if(child.left<0) ids[num++]=id;
                else { ids[num++]=child.left; ids[num++]=child.right; }
            }
            stats.boxTests+=num;
            int mask=0,i=0;
            if(simd) for(;i+1<num;i+=2)
                mask|=pairMask(nodes[ids[i]].box,nodes[ids[i+1]].box,ray,h.t)<<i;
            for(;i<num;i++) if(nodes[ids[i]].box.hit(ray,h.t)) mask|=1<<i;
            for(int j=num-1;j>=0;j--) if(mask&(1<<j)) stack[size++]=ids[j];
        }
    } else if(!nodes.empty()) {
        std::array<int,64> stack{}; int count=0; stack[count++]=0;
        while(count) {
            const Node& node=nodes[stack[--count]]; ++stats.boxTests;
            if(!node.box.hit(ray,h.t)) continue;
            if(node.left<0) {
                for(int i=node.begin;i<node.end;++i) if(test(order[i]) && any) return true;
            } else {
                stack[count++]=node.right; stack[count++]=node.left;
            }
        }
    }
    return h.primitive>=0;
}
void Scene::buildLightTree() {
    lightTree.clear();
    leafPosition.resize(lights.size());
    if(lights.empty()) return;
    if(lightInfo.size()!=lights.size()) throw std::logic_error("Prepare light data before building tree");
    std::vector<int> perm(lights.size());
    std::iota(perm.begin(),perm.end(),0);
    auto build=[&](auto&& self,int first,int end)->int {
        int id=int(lightTree.size());
        lightTree.emplace_back();
        LightBranch node{};
        Box centers,bounds;
        for(int i=first;i<end;i++) {
            auto& source=lightInfo[perm[i]];
            centers.add(source.center);
            bounds.add(primitives[lights[perm[i]]].bounds());
            node.normal=node.normal+source.normal*source.power;
            node.power+=source.power;
        }
        node.center=(bounds.hi+bounds.lo)*.5;
        Vec radius=bounds.hi-node.center;
        node.radius2=dot(radius,radius);
        if(node.power>0) node.normal=node.normal/node.power;
        if(end-first==1) {
            node.index=perm[first];
            leafPosition[node.index]=first;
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
            node.left=self(self,first,mid);
            node.right=self(self,mid,end);
        }
        lightTree[id]=node;
        return id;
    };
    build(build,0,int(perm.size()));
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
    while(true) {
        const auto& node=lightTree.at(id);
        if(node.index>=0) return node.index;
        double a=score(lightTree[node.left]),b=score(lightTree[node.right]);
        double p=a+b>0 && std::isfinite(a+b) ? .05+.90*a/(a+b) : .5;
        if(stats) stats->lightWeightEvaluations+=2;
        bool left=target<0 ? u<p : leafPosition[target]<node.split;
        if(target<0) u=left ? u/p : (u-p)/(1-p);
        pdf*=left ? p : 1-p;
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
    probabilities.assign(count,count ? 1.0/count : 0);
    if(!count || mode==LightSampling::Uniform) return;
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
double Scene::lightPdf(int primitive,Vec from,Vec point,Vec normal,LightSampling mode,Stats* stats,Vec receiver) const {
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
    else {
        std::vector<double> probabilities; lightProbabilities(from,mode,probabilities,stats);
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
    return {s.eye,f,right,up,scale,s.width,s.height,s.aperture,focal};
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
        Vec lens=o+frame.right*(radius*std::cos(angle))+frame.up*(radius*std::sin(angle));
        return {lens,unit(focusPoint-lens)};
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

Vec trace(const Scene& s,Ray ray,Rng& rng,const Options& opt,Stats& stats,Rng* shadowRng,Vec* emission) {
    if(opt.depthSnapshots && (s.medium.enabled || opt.terminalNee || opt.prefixDepth))
        throw std::invalid_argument("depth snapshots require surface transport without terminal NEE or prefix sampling");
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
    // Each camera path receives its own budget.
    double remainingBudget=opt.directBudget;
    double previousPdf=0, etaScale=1; bool previousDelta=true;
    std::vector<double> lightScratch;
    auto sample=[&](int depth,int slot) {
        double independent=rng.uniform();
        if(!opt.pathSobol || depth>4 || (depth-1)*7+slot>=opt.sobolSlots) return independent;
        auto dim=7*(depth-1)+slot;
        auto bits=opt.digitShift ? camera2d::pathShift(opt.sampleId,dim,opt.scramble)
                  : opt.sobolCache ? opt.sobolCache->get(opt.sampleId,dim,opt.scramble)
                  : camera2d::pathSobol(opt.sampleId,dim,opt.scramble);
        return (bits+.5)/8388608.;
    };
    auto direct=[&](int depth,Vec p,Vec geometricNormal,Vec n,Vec color,Vec forward,bool phase,const Material* rough=nullptr) {
        if(!opt.nee || s.lights.empty()) return;
        double selectionPdf=0;
        int id=s.sampleLight(p,opt.lightSampling,sample(depth,0),selectionPdf,lightScratch,stats,n);
        const auto& light=s.primitives[id];
        double areaR1,areaR2;
        if(opt.pathSobol) { areaR1=sample(depth,1); areaR2=sample(depth,2); }
        else { areaR1=rng.uniform(); areaR2=rng.uniform(); }
        Vec lp=light.sampleArea(areaR1,areaR2);
        Vec delta=lp-p; double d2=dot(delta,delta);
        if(d2==0) return;
        Vec wi=delta/std::sqrt(d2), areaVector;
        Vec emittedRadiance=s.emissionRadiance(id,-wi);
        double cs=phase ? 1 : std::max(0.0,dot(n,wi));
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
            double pb=phase ? hgPhase(dot(forward,wi),s.medium.g) :
                rough ? proposalPdf(rough->alpha,rough->visible,n,forward,wi) : cs/pi;
            // No BSDF competitor when the next vertex could only emit.
            if(opt.terminalNee && !phase && !rough && depth+1==opt.maxDepth) pb=0;
            if(s.fold) combined=1/(pl+pb*(pb/pl));
            else w=powerHeuristic(pl,pb);
            factor=phase ? Vec{pb,pb,pb} : color*(cs/pi);
            if(rough) factor=factor*ggxWeight(*rough,n,forward,wi);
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
#ifdef RT_WITH_EMBREE
            return !s.occludedToEmitter(shadow,sh,stats,opt.brute);
#else
            return !s.intersect(shadow,sh,stats,opt.brute,true);
#endif
        };
        bool visible;
        if(contributes && !s.segments.prefix.empty() && s.segments.clear(origin,lp,distance)) {
            ++stats.certified;
            visible=true;
            if(s.segments.audit && !cast()) throw std::runtime_error("clear segment occluded");
#ifdef RT_WITH_EMBREE
        } else if(opt.pending && contributes) {
            if(s.medium.enabled || opt.history || opt.probe || opt.contributions || stats.stream)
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
        } else visible=cast();
        if(contributes && visible) {
            double tr=s.medium.transmittance(shadow,distance,&stats);
            Vec contribution=beta*factor*emittedRadiance*(s.fold ? tr*combined : tr*w/pl);
            if(survival!=1) contribution=contribution/survival;
            record(id,contribution);
            result=result+contribution;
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
#ifdef RT_WITH_EMBREE
        if(depth==1 && opt.firstHit) {
            h=*opt.firstHit;
            hit=h.primitive>=0;
        } else
#endif
        hit=s.intersect(ray,h,stats,opt.brute);
        double enter,exit;
        if(s.medium.segment(ray,hit ? h.t : ray.hi,enter,exit)) {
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
                previous=p; previousPdf=hgPhase(dot(ray.d,wi),s.medium.g); previousDelta=false;
                if(!survive(depth,p)) break;
                ray={p,wi}; ++stats.bounce;
                continue;
            }
        }
        if(!hit) {
            if(s.hasEnv()) result=result+beta*s.envRadiance(ray.d);
            break;
        }
        const auto& prim=s.primitives[h.primitive]; auto m=s.materials[prim.material];
        if(m.kind==Kind::Light) {
            if(dot(h.n,-ray.d)>0) {
                Vec emittedRadiance=s.emissionRadiance(h.primitive,-ray.d);
                if(emission && depth==1) *emission=emittedRadiance;
                double w=1;
                if(!previousDelta && opt.nee)
                    w=powerHeuristic(previousPdf,s.lightPdf(h.primitive,previous,h.p,h.n,opt.lightSampling,&stats,previousN));
                record(h.primitive,beta*emittedRadiance*w);
                result=result+beta*emittedRadiance*w;
                if(opt.probe && depth==2) opt.probe->direct=result;
            }
            break;
        }
        if(opt.depthSnapshots) {
            opt.depthSnapshots[depth]=result;
            snapshotDepth=depth;
        }
        if(depth==opt.maxDepth) break;
        bool front=dot(ray.d,h.n)<0;
        Vec n=front ? h.n : -h.n;
        const bool rough=m.kind==Kind::GGX;
        if(rough && m.visible<0) m.visible=lightingMix(s,h.p,ray.d,n,m.alpha);
        const bool cosine=m.kind==Kind::Diffuse || rough;
        if(cosine) direct(depth,h.p,h.n,n,m.color,ray.d,false,rough ? &m : nullptr);
        if(opt.terminalNee && m.kind==Kind::Diffuse && depth+1==opt.maxDepth) break;
        // Early contributions use all samples. Estimate only the tail
        // with the first half of the randomized Sobol sequence.
        if(depth==opt.prefixDepth) {
            if(opt.sampleId>=uint32_t(opt.prefixCount)) break;
            beta=beta*2;
        }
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
            if(!(l>0)) break;
            previousPdf=proposalPdf(m.alpha,m.visible,n,ray.d,wi);
            beta=beta*m.color;
            if(rough && s.fold && m.visible==1 && m.invLoss==0) {
                double a2=m.alpha*m.alpha,nl=std::min(l,1.);
                beta=beta*(2*nl/(nl+std::sqrt(a2+(1-a2)*nl*nl)));
            } else if(rough) beta=beta*(ggxWeight(m,n,ray.d,wi)*l/(pi*previousPdf));
        } else if(m.kind==Kind::Mirror) {
            wi=unit(ray.d-n*(2*dot(ray.d,n))); beta=beta*m.color;
        } else {
            double ei=front ? 1 : m.ior, et=front ? m.ior : 1;
            double ci=std::clamp(-dot(ray.d,n),0.0,1.0), ct, F=fresnel(ci,ei,et,ct);
            if(sample(depth,3)<F) wi=unit(ray.d+n*(2*ci));
            else {
                double eta=ei/et;
                if(!s.fold) ct=std::sqrt(std::max(0.0,1-eta*eta*(1-ci*ci)));
                wi=unit(ray.d*eta+n*(eta*ci-ct));
                beta=beta*(eta*eta); etaScale/=eta*eta;
            }
            beta=beta*m.color;
        }
        if(!survive(depth,h.p)) break;
        ray={offset(h.p,h.n,wi),wi}; ++stats.bounce;
    }
    if(opt.depthSnapshots)
        for(int d=snapshotDepth+1;d<=opt.maxDepth;++d) opt.depthSnapshots[d]=result;
#ifdef RT_REPLAY
    if(pass==Capture) traces.record(result);
#endif
    return result;
}
void writePfm(const std::string& path,int width,int height,const std::vector<Vec>& pixels) {
    std::ofstream f(path,std::ios::binary); if(!f) throw std::runtime_error("cannot write "+path);
    // PFM uses a negative scale for little-endian data.
    uint16_t endian=1; bool little=*reinterpret_cast<unsigned char*>(&endian)==1;
    f<<"PF\n"<<width<<" "<<height<<"\n"<<(little ? "-1.0" : "1.0")<<"\n";
    for(int y=height-1;y>=0;--y) for(int x=0;x<width;++x) {
        Vec p=pixels[size_t(y)*width+x]; float rgb[3]={float(p.x),float(p.y),float(p.z)};
        f.write(reinterpret_cast<const char*>(rgb),sizeof(rgb));
    }
    if(!f) throw std::runtime_error("failed writing "+path);
}
}
