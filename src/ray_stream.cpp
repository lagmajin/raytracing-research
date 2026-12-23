#include "rt.hpp"
#include "camera2d.h"
#include <chrono>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <numeric>
#include <stdexcept>

using namespace rt;
using Clock=std::chrono::steady_clock;
namespace {
// Capture once with the stock CPU integrator. No timing of sampling,
// allocation, or capture. Replaying an individual class changes cache state.
RayStream capture(const Scene& s,unsigned seed,int spp,bool grid,bool shortPaths=false) {
    RayStream rays;
    Options opt;
    opt.pathSobol=true;
    opt.lightSampling=grid?LightSampling::Grid:LightSampling::Power;
    opt.maxDepth=6;
    if(shortPaths) {
        opt.prefixCount=spp/2;
        opt.prefixDepth=3;
        opt.terminalNee=opt.digitShift=true;
    }
    Stats stats;
    stats.stream=&rays;
    for(int y=0;y<s.height;y++) for(int x=0;x<s.width;x++) {
        uint64_t index=size_t(y)*s.width+x;
        auto key=camera2d::cameraHash(uint32_t(index)^camera2d::cameraHash(seed));
        for(int k=0;k<spp;k++) {
            Rng rng(seed ^ ((index+1)*0xd2b74407b1ce6e93ULL)
                         ^ ((uint64_t(k)+1)*0x9e3779b97f4a7c15ULL));
            rng.uniform(); rng.uniform();
            opt.sampleId=k;
            opt.scramble=key;
            double u=((shortPaths?camera2d::cameraShift(k,0,key):camera2d::cameraSobol(k,0,key))+.5)/8388608.;
            double v=((shortPaths?camera2d::cameraShift(k,1,key):camera2d::cameraSobol(k,1,key))+.5)/8388608.;
            ++stats.primary;
            trace(s,cameraRay(s,x+u,y+v),rng,opt,stats);
        }
    }
    if(stats.primary!=rays.primary.size() || stats.bounce!=rays.indirect.size() ||
       stats.shadow!=rays.shadow.size()) throw std::runtime_error("incomplete ray stream");
    return rays;
}

// Group visits to the same leaf even if they arrive in different orders.
// This is an occupancy upper bound for replaying fixed traversal decisions,
// not an observation of Embree internals.
void leafStream(std::ostream& file,const char* key,const std::vector<Ray>& rays,
                bool shadow,const Scene& scene) {
    file<<'"'<<key<<"\":{\"rays\":"<<rays.size();
    uint64_t total=0;
    for(unsigned width:{4u,8u}) {
        std::vector<unsigned> count(scene.order.size());
        std::vector<int> leaves,used;
        uint64_t hist[9]{},spheres[9]{};
        Stats stats;
        stats.leafVisits=&leaves;
        for(size_t first=0;first<rays.size();first+=width) {
            used.clear();
            for(size_t k=first;k<std::min(first+width,rays.size());++k) {
                Hit hit;
                leaves.clear();
                scene.intersect(rays[k],hit,stats,false,shadow);
                for(int id:leaves) if(!count.at(id)++) used.push_back(id);
            }
            for(int id:used) {
                unsigned lanes=count[id];
                if(lanes>width) throw std::runtime_error("duplicate leaf");
                ++hist[lanes];
                if(!scene.packetByFirst.empty() && scene.packetByFirst[id]>=0) ++spheres[lanes];
                count[id]=0;
            }
        }
        uint64_t visits=0,sphereVisits=0;
        for(unsigned i=1;i<=width;i++) {
            visits+=hist[i]*i;
            sphereVisits+=spheres[i]*i;
        }
        if(sphereVisits!=stats.spherePackets || (width==8 && total!=visits))
            throw std::runtime_error("leaf histogram mismatch");
        total=visits;
        auto write=[&](const char* name,const uint64_t* data) {
            file<<",\""<<name<<width<<"\":[";
            for(unsigned i=1;i<=width;i++) file<<(i==1?"":",")<<data[i];
            file<<']';
        };
        write("all",hist);
        write("sphere",spheres);
    }
    file<<",\"visits\":"<<total<<'}';
}

// Compare fixed FP64 paths to the actual refined camera/continuation modes.
// The packed shadow stream ignores pixel boundaries, so test scalar as well.
void auditStream(std::ostream& out,const char* kind,const std::vector<Ray>& rays,
                 const Scene& cpu,const Scene& emb,unsigned width,bool shadow) {
    Stats stats;
    std::vector<Hit> hits(rays.size());
    emb.queryBatch(rays.data(),hits.data(),rays.size(),width,!shadow,shadow,stats);
    size_t differences=0;
    out<<"{\"kind\":\""<<kind<<"\",\"width\":"<<width<<",\"count\":"<<rays.size()<<",\"examples\":[";
    for(size_t i=0;i<rays.size();++i) {
        const Ray& r=rays[i];
        Hit ref;
        bool found=cpu.intersect(r,ref,stats,false,shadow);
        if(shadow ? found==(hits[i].primitive>=0) : ref.primitive==hits[i].primitive) continue;
        if(++differences>8) continue;
        Hit brute;
        cpu.intersect(r,brute,stats,true,false);
        if(differences>1) out<<',';
        out<<"{\"index\":"<<i<<",\"cpu\":"<<ref.primitive<<",\"embree\":"<<hits[i].primitive
           <<",\"brute\":"<<brute.primitive<<",\"ray\":["<<r.o.x<<','<<r.o.y<<','<<r.o.z
           <<','<<r.d.x<<','<<r.d.y<<','<<r.d.z<<','<<r.lo<<',';
        if(std::isfinite(r.hi)) out<<r.hi;
        else out<<"null";
        out<<"]}";
    }
    out<<"],\"differences\":"<<differences<<'}';
}

void packetsStream(std::ostream& file,const char* name,const std::vector<Ray>& rays,bool shadow,
                   const Scene& bvh,const Scene& emb,int rounds) {
    struct Method { const char* label; unsigned width; bool coherent; };
    constexpr Method methods[]={{"bvh8",1,false},{"native",1,false},
        {"4i",4,false},{"4c",4,true},{"8i",8,false},{"8c",8,true}};
    constexpr size_t size=std::size(methods);
    if(rays.empty() || rounds%size) throw std::runtime_error("need rays and balanced rounds");
    std::vector<Hit> correct(rays.size()),out(rays.size());
    auto dispatch=[&](size_t i,Hit* results) {
        const auto& m=methods[i];
        const auto& scene=i?emb:bvh;
        Stats stats;
        scene.queryBatch(rays.data(),results,rays.size(),m.width,m.coherent,shadow,stats);
    };
    dispatch(0,correct.data());
    file<<'"'<<name<<"\":{\"count\":"<<rays.size()<<",\"backends\":[";
    for(size_t i=0;i<size;i++) {
        dispatch(i,out.data());
        size_t miss=0,extra=0,other=0;
        double maxT=0,maxNormal=0;
        for(size_t j=0;j<rays.size();j++) {
            const auto& a=correct[j];
            const auto& b=out[j];
            if(a.primitive!=b.primitive) {
                if(a.primitive<0) ++extra;
                else if(b.primitive<0) ++miss;
                else ++other;
            } else if(!shadow && a.primitive>=0) {
                maxT=std::max(maxT,std::abs(a.t-b.t));
                auto diff=a.n-b.n;
                maxNormal=std::max(maxNormal,std::sqrt(dot(diff,diff)));
            }
        }
        if(i) file<<',';
        unsigned width=methods[i].width;
        file<<"{\"name\":\""<<methods[i].label<<"\",\"miss\":"<<miss<<",\"extra\":"<<extra
            <<",\"other\":"<<other<<",\"max_t\":"<<maxT<<",\"max_normal\":"<<maxNormal
            <<",\"slots\":"<<((rays.size()+width-1)/width*width)<<"}";
    }
    file<<"],\"rounds\":[";
    for(int k=0;k<rounds;k++) {
        if(k) file<<',';
        file<<'[';
        for(size_t j=0;j<size;j++) {
            size_t i=(k+j)%size;
            if((k/size)&1) i=size-1-i;
            auto start=Clock::now();
            dispatch(i,out.data());
            double ms=std::chrono::duration<double,std::milli>(Clock::now()-start).count();
            file<<(j?",":"")<<'['<<i<<','<<ms<<']';
        }
        file<<']';
    }
    file<<"]}";
}

struct Backend {
    std::string name;
    Scene scene;
};
struct Answer {
    int id;
    double t;
    Vec n;
};
Answer query(const Scene& scene,const Ray& ray,Stats& stats,bool shadow,bool brute=false) {
    Hit h;
    bool found=shadow ? scene.occludedToEmitter(ray,h,stats,brute) : scene.intersect(ray,h,stats,brute);
    if(!found) return {-1,0,{}};
    if(shadow) return {0,0,{}};
    return {h.primitive,h.t,h.n};
}
void compare(std::ostream& file,const std::vector<Ray>& stream,bool shadow,
             const Scene& base,const Scene& test) {
    size_t hits=0,miss=0,extra=0,other=0,wrongBase=0,wrongTest=0;
    double maxT=0,maxNormal=0;
    size_t light=0,point=0,near=0,far=0;
    int example=-1;
    double exampleT=0,exampleLimit=0;
    size_t index=0,exampleIndex=0;
    Stats stats;
    for(const auto& r:stream) {
        ++index;
        auto a=query(base,r,stats,shadow);
        auto b=query(test,r,stats,shadow);
        hits+=a.id>=0;
        if(a.id!=b.id) {
            if(b.id<0) ++miss;
            else if(a.id<0) ++extra;
            else ++other;
            // Adjudicate only disagreements against scalar double predicates.
            auto reference=query(base,r,stats,shadow,true);
            wrongBase+=a.id!=reference.id;
            wrongTest+=b.id!=reference.id;
            if(shadow && b.id>=0 && a.id<0) {
                auto first=query(test,r,stats,false);
                if(first.id>=0) {
                    const auto& p=test.primitives[first.id];
                    light+=test.materials[p.material].kind==Kind::Light;
                    point+=p.shape==Shape::Sphere;
                    near+=first.t-r.lo<1e-4;
                    far+=r.hi-first.t<1e-4;
                    if(example<0) {
                        example=first.id;
                        exampleIndex=index-1;
                        exampleT=first.t;
                        exampleLimit=r.hi;
                    }
                }
            }
        } else if(a.id>=0 && !shadow) {
            maxT=std::max(maxT,std::abs(a.t-b.t));
            auto dn=a.n-b.n;
            maxNormal=std::max(maxNormal,std::sqrt(dot(dn,dn)));
        }
    }
    file<<",\"hits\":"<<hits<<",\"miss\":"<<miss<<",\"extra\":"<<extra
        <<",\"other\":"<<other<<",\"wrong_base_id\":"<<wrongBase
        <<",\"wrong_test_id\":"<<wrongTest<<",\"max_t\":"<<maxT
        <<",\"max_normal\":"<<maxNormal
        <<",\"extra_light\":"<<light<<",\"extra_sphere\":"<<point
        <<",\"near_start\":"<<near<<",\"near_end\":"<<far;
    if(example>=0) file<<",\"example\":["<<exampleIndex<<','<<example<<','<<exampleT<<','<<exampleLimit<<']';
}

struct Totals {
    uint64_t hits=0;
    double distance=0;
};
Totals measure(const Scene& s,const std::vector<Ray>& stream,bool shadow) {
    Stats st;
    Totals totals;
    for(const auto& ray:stream) {
        Hit h;
        if(shadow ? s.occludedToEmitter(ray,h,st) : s.intersect(ray,h,st)) {
            ++totals.hits;
            if(!shadow) totals.distance+=h.t;
        }
    }
    return totals;
}

void testStream(std::ostream& file,const char* name,const std::vector<Ray>& rays,bool shadow,
                const std::vector<Backend>& backends,int rounds) {
    if(rays.empty()) throw std::runtime_error("empty ray class");
    file<<'"'<<name<<"\":{\"count\":"<<rays.size()<<",\"backends\":[";
    size_t n=backends.size();
    std::vector<Totals> checks;
    for(size_t i=0;i<n;++i) {
        const auto& b=backends[i];
        file<<(i?",":"")<<"{\"name\":\""<<b.name<<"\"";
        if(i) compare(file,rays,shadow,backends.front().scene,b.scene);
        checks.push_back(measure(b.scene,rays,shadow));
        file<<",\"trace_hits\":"<<checks.back().hits<<'}';
    }
    file<<"],\"rounds\":[";
    // Latin rotation with reversed order on alternating cycles.
    for(int k=0;k<rounds;k++) {
        if(k) file<<',';
        file<<'[';
        for(size_t j=0;j<n;++j) {
            auto i=(k+j)%n;
            if((k/n)&1) i=n-1-i;
            auto start=Clock::now();
            auto totals=measure(backends[i].scene,rays,shadow);
            double ms=std::chrono::duration<double,std::milli>(Clock::now()-start).count();
            if(totals.hits!=checks[i].hits || totals.distance!=checks[i].distance)
                throw std::runtime_error("nonrepeatable intersection result");
            file<<(j?",":"")<<'['<<i<<','<<ms<<']';
        }
        file<<']';
    }
    file<<"]}";
}
}

int main(int argc,char** argv) try {
    if(argc!=7 && argc!=8) throw std::runtime_error("usage: rt_ray_stream scene.rt file.json seed spp rounds grid|power [plane|packets|leaves|audit|audit-robust|audit-pad|audit-hybrid]");
    auto seed=uint32_t(std::stoul(argv[3]));
    int spp=std::stoi(argv[4]),rounds=std::stoi(argv[5]);
    bool grid=std::string(argv[6])=="grid";
    if(spp<1 || spp>256 || rounds<1 || (!grid && std::string(argv[6])!="power"))
        throw std::runtime_error("invalid stream arguments");
    Scene s;
    s.load(argv[1]);
    if(s.medium.enabled || s.lights.empty() || !Scene::hasAvx2())
        throw std::runtime_error("AVX2 and lit surface scene required");
    s.sah=s.eight=s.avx=s.compact=s.adaptive=s.cacheFaces=s.reciprocal=true;
    s.sphereMode=2; s.minLanes=3;
    s.build();
    bool robust=argc==8 && std::string(argv[7])=="audit-robust";
    bool hybrid=argc==8 && std::string(argv[7])=="audit-hybrid";
    bool pad=argc==8 && std::string(argv[7])=="audit-pad";
    bool audit=robust || hybrid || pad || (argc==8 && std::string(argv[7])=="audit");
    if(audit && (!grid || spp%2 || spp>16)) throw std::runtime_error("audit needs grid and even spp <=16");
    if(grid) s.buildEmitterGrid(1,audit);
    auto rays=capture(s,seed,spp,grid,audit);
    if(audit) {
        Scene emb=s;
        emb.buildEmbree(true,robust,EmitterPolicy::Plane,hybrid,pad?1e-6:0.);
        std::ofstream out(argv[2]);
        out.exceptions(std::ios::failbit|std::ios::badbit);
        out<<std::setprecision(17)<<"{\"seed\":"<<seed<<",\"spp\":"<<spp<<",\"hybrid\":"<<hybrid<<",\"pad\":"<<pad<<",\"robust\":"<<robust<<",\"streams\":[";
        auditStream(out,"primary",rays.primary,s,emb,8,false); out<<',';
        auditStream(out,"indirect",rays.indirect,s,emb,1,false); out<<',';
        auditStream(out,"shadow",rays.shadow,s,emb,1,true); out<<',';
        auditStream(out,"shadow",rays.shadow,s,emb,8,true); out<<"]}\n";
        return 0;
    }
    if(argc==8 && std::string(argv[7])=="leaves") {
        std::ofstream report(argv[2]);
        report.exceptions(std::ios::failbit|std::ios::badbit);
        report<<"{\"seed\":"<<seed<<",\"spp\":"<<spp<<',';
        leafStream(report,"primary",rays.primary,false,s); report<<',';
        leafStream(report,"indirect",rays.indirect,false,s); report<<',';
        leafStream(report,"shadow",rays.shadow,true,s); report<<"}\n";
        return 0;
    }
    std::vector<Backend> engines;
    engines.push_back({"bvh8",s});
    bool plane=argc==8 && std::string(argv[7])=="plane";
    bool packets=argc==8 && std::string(argv[7])=="packets";
    if(argc==8 && !plane && !packets) throw std::runtime_error("unknown replay mode");
    if(packets) {
        engines.push_back({"plane",s});
        engines.back().scene.buildEmbree(false,false,EmitterPolicy::Plane);
    } else for(const std::string label:{"native",plane?"split":"robust",plane?"plane":"refine"}) {
        engines.push_back({label,s});
        engines.back().scene.buildEmbree(label=="refine",label=="robust",label=="plane"?EmitterPolicy::Plane:
                                        label=="split"?EmitterPolicy::Split:EmitterPolicy::All);
    }
    std::ofstream file(argv[2]);
    file.exceptions(std::ios::badbit|std::ios::failbit);
    file<<std::setprecision(12)<<"{\"seed\":"<<seed<<",\"spp\":"<<spp
        <<",\"primitives\":"<<s.primitives.size()<<",";
    if(packets) {
        const auto& emb=engines.back().scene;
        file<<"\"native4\":"<<emb.nativePacket(4)<<",\"native8\":"<<emb.nativePacket(8)<<',';
    }
    auto run=[&](const char* key,const std::vector<Ray>& stream,bool shadow) {
        if(packets) packetsStream(file,key,stream,shadow,s,engines.back().scene,rounds);
        else testStream(file,key,stream,shadow,engines,rounds);
    };
    run("primary",rays.primary,false); file<<',';
    run("indirect",rays.indirect,false); file<<',';
    run("shadow",rays.shadow,true); file<<"}\n";
    std::cout<<rays.primary.size()<<' '<<rays.indirect.size()<<' '<<rays.shadow.size()<<'\n';
} catch(const std::exception& e) {
    std::cerr<<e.what()<<'\n';
    return 1;
}
