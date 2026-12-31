#pragma once
#include "rt.hpp"
#include <algorithm>
#include <cmath>
#include <string>
#include <chrono>
#include <future>
#include <thread>
#include <cstring>
#include <cstdio>
#include <cstdlib>
namespace rt {
// The benchmark names every history kernel with a filter suffix. Keep
// allocation coupled to its shader even for a manual replay of a run.
inline bool shadowHistoryEnabled(const char* shader) {
    if(!shader) return false;
    std::string name(shader);
    return std::getenv("RT_SHADOW_FILTER") ||
           (name.size()>=6 && name.compare(name.size()-6,6,"filter")==0);
}
// Fixed topology: root, eight groups, 64 triangle leaves. Only a positive
// opaque segment test may terminate traversal. Every miss uses the native AS.
// Four discrete frames shared by all eight lanes of a node. Only the
// broad phase is transformed. Triangle tests stay in world coordinates.
inline Vec shadowFrame(Vec v,unsigned code) {
    constexpr double k=0.7071067811865475244;
    switch(code) {
        case 1:return {(v.x+v.y)*k,(v.y-v.x)*k,v.z};
        case 2:return {(v.x+v.z)*k,v.y,(v.z-v.x)*k};
        case 3:return {v.x,(v.y+v.z)*k,(v.z-v.y)*k};
        default:return v;
    }
}
struct ShadowCandidates {
    using Clock=std::chrono::steady_clock;
    Clock::time_point first;
    double span=0;
    unsigned capacity=64;
    bool fused;
    explicit ShadowCandidates(bool cpu=false) {
        auto mode=std::getenv(cpu?"RT_CPU_SHADOW8":"RT_SHADOW8");
        fused=mode && (std::string(mode)=="inline" || std::string(mode)=="inline_split");
    }
    struct Face { Vec p,u,v; double area; unsigned id; Vec center() const {return p+(u+v)*(1./3.);} };
    std::vector<Face> faces;
    static bool less(const Face& a,const Face& b){return a.area>b.area;};
    void add(Face a) {
        if(!(a.area>1e-12) || !std::isfinite(a.area)) return;
        if(faces.size()==capacity) {
            if(a.area<=faces.front().area) return;
            std::pop_heap(faces.begin(),faces.end(),less);
            faces.pop_back();
        }
        faces.push_back(a);
        std::push_heap(faces.begin(),faces.end(),less);
    };

    void visit(const Scene& s,unsigned id) {
        if(fused) {
            if(!id) first=Clock::now();
            if(id+1==s.primitives.size()) span=std::chrono::duration<double,std::milli>(Clock::now()-first).count();
        }
        const auto& p=s.primitives[id];
        if(p.shape==Shape::Sphere || s.materials[p.material].kind!=Kind::Diffuse) return;
        double a=length(cross(p.u,p.v));
        add({p.p,p.u,p.v,a,id});
        if(p.shape==Shape::Quad) add({p.p+p.u+p.v,p.u*(-1.),p.v*(-1.),a,id});
    }
};
inline std::vector<uint32_t> shadowEight(const Scene& s,bool cpu=false,ShadowCandidates* collected=nullptr) {
    using Face=ShadowCandidates::Face;
    const auto start=std::chrono::steady_clock::now();
    const char* mode=std::getenv(cpu?"RT_CPU_SHADOW8":"RT_SHADOW8");
    if(!mode) return {};
    const bool packed=mode[0]=='q';
    const bool reinsert=mode[0]=='r'||mode[0]=='b';
    const bool dobb=mode[0]=='d'||mode[0]=='b';
    const unsigned stride=packed?18:48;
    std::vector<uint32_t> words(1+9*stride+64*9);
    if(!s.opacityPixels.empty()) return words;
    ShadowCandidates local(cpu);
    bool integrated=collected && collected->fused;
    const std::string option(mode);
    const bool mini=option=="mini" || option=="adaptive";
    const bool pilot=option=="success" || option=="adaptive";
    const bool automatic=option=="auto_split" || option=="adaptive";
    if(pilot) local.capacity=128;
    unsigned workers=mini ? std::clamp(std::thread::hardware_concurrency(),1u,8u) : 1u;
    if(mini && s.primitives.size()>=4096) {
        std::vector<std::future<ShadowCandidates>> jobs;
        for(unsigned i=0;i<workers;++i) jobs.emplace_back(std::async(std::launch::async,[&,i] {
            ShadowCandidates part(cpu);
            part.capacity=local.capacity;
            auto n=s.primitives.size();
            for(size_t k=n*i/workers;k<n*(i+1)/workers;++k) part.visit(s,unsigned(k));
            return part;
        }));
        for(auto& job:jobs) {
            auto part=job.get();
            for(auto& f:part.faces) local.add(f);
        }
    } else if(!integrated) for(unsigned id=0;id<s.primitives.size();++id) local.visit(s,id);
    auto& faces=integrated?collected->faces:local.faces;
    std::fprintf(stderr,"loop_span_ms=%.6f ",integrated?collected->span:0.);
    std::fprintf(stderr,"integrated=%d ",int(integrated));
    if(faces.size()<64) return words;
    // Pilot segments affect ordering only. Never infer visibility at render time.
    unsigned segments=0,hits=0;
    if(pilot) {
        std::stable_sort(faces.begin(),faces.end(),ShadowCandidates::less);
        std::vector<unsigned> score(faces.size());
        for(unsigned k=0;k<256 && !s.lights.empty();++k) {
            const auto& receiver=s.primitives[(uint64_t(k)*s.primitives.size())/256];
            const auto& emitter=s.primitives[s.lights[k%s.lights.size()]];
            Vec origin=receiver.center(),d=emitter.center()-origin;
            if(!(length(d)>1e-6)) continue;
            ++segments;
            for(size_t i=0;i<faces.size();++i) {
                const auto& f=faces[i];
                Vec h=cross(d,f.v),r=origin-f.p,q=cross(r,f.u);
                double det=dot(f.u,h);
                if(std::abs(det)<1e-15) continue;
                double u=dot(r,h)/det,v=dot(d,q)/det,t=dot(f.v,q)/det;
                if(u>=0 && v>=0 && u+v<=1 && t>1e-5 && t<1.-1e-5) {
                    ++score[i]; ++hits;
                }
            }
        }
        auto pool=faces;
        std::vector<unsigned> rank;
        for(unsigned i=0;i<faces.size();++i) rank.push_back(i);
        std::stable_sort(rank.begin(),rank.end(),[&](unsigned a,unsigned b){return score[a]>score[b];});
        faces.resize(64);
        for(unsigned i=0;i<64;++i) faces[i]=pool[rank[i]];
    }
    std::fprintf(stderr,"pilot_segments=%u pilot_hits=%u workers_aux=%u ",segments,hits,workers);
    auto layoutStart=std::chrono::steady_clock::now();
    // Duplicate only bounds. Keep the original witness for both halves.
    Face original[8];
    unsigned splits=0;
    if(automatic || option=="split" || option=="inline_split") {
        auto waste=[](const Face& f) {
            Vec n=cross(f.u,f.v);
            double box=0;
            for(int j=0;j<3;++j) {
                int k=(j+1)%3;
                auto span=[&](int d){return std::max({0.,f.u[d],f.v[d]})-std::min({0.,f.u[d],f.v[d]});};
                box+=span(j)*span(k)-.5*std::abs(n[j]);
            }
            return box;
        };
        if(!pilot) std::stable_sort(faces.begin(),faces.end(),ShadowCandidates::less);
        unsigned budget=8;
        if(automatic) {
            // Preserve high-success ranks. Exchange tail references only when
            // projected box waste exceeds the displaced triangle area.
            std::vector<double> savings;
            for(unsigned i=0;i<56;++i) savings.push_back(waste(faces[i]));
            std::sort(savings.rbegin(),savings.rend());
            budget=0;
            while(budget<8 && savings[budget]>faces[63-budget].area) ++budget;
        }
        std::stable_sort(faces.begin(),faces.begin()+64-budget,[&](auto& a,auto& b){return waste(a)>waste(b);});
        for(unsigned i=0;i<budget;++i) {
            Face f=faces[i];
            Vec x=f.p,y=f.p+f.u,z=f.p+f.v;
            if(length(z-x)>length(y-x)) std::swap(y,z);
            if(length(z-y)>length(x-y)) std::swap(x,z);
            Vec mid=x+(y-x)*.5;
            original[i]=f;
            // Negative area tags bind sorted halves to original geometry.
            faces[i]={x,mid-x,z-x,-double(i+1),f.id};
            faces[63-i]={y,mid-y,z-y,-double(i+1),f.id};
            ++splits;
        }
    }
    std::fprintf(stderr,"splits=%u ",splits);
    unsigned rebins=0;
    if(option=="morton"||option=="ploc") {
        // Re-encode only equal Morton runs in their own coordinate domain.
        struct Key { unsigned code; Face face; };
        Key keys[64];
        auto order=[&](auto&& self,int begin,int end)->void {
            double lo[3]={INFINITY,INFINITY,INFINITY},hi[3]={-INFINITY,-INFINITY,-INFINITY};
            for(int i=begin;i<end;++i) for(int d=0;d<3;++d) {
                double x=faces[i].center()[d];
                lo[d]=std::min(x,lo[d]); hi[d]=std::max(x,hi[d]);
            }
            for(int i=begin;i<end;++i) {
                unsigned code=0;
                for(int d=0;d<3;++d) if(hi[d]>lo[d]) {
                    double u=(faces[i].center()[d]-lo[d])/(hi[d]-lo[d]);
                    unsigned v=std::isfinite(u)?unsigned(std::clamp(u*1024.,0.,1023.)):0;
                    for(unsigned bit=0;bit<10;++bit) code|=((v>>bit)&1u)<<(3*bit+d);
                }
                keys[i]={code,faces[i]};
            }
            std::stable_sort(keys+begin,keys+end,[](const Key& a,const Key& b){return a.code<b.code;});
            for(int i=begin;i<end;++i) faces[i]=keys[i].face;
            for(int i=begin,j;i<end;i=j) {
                for(j=i+1;j<end && keys[i].code==keys[j].code;++j) {}
                if(j-i>1 && j-i<end-begin) { ++rebins; self(self,i,j); }
            }
        };
        order(order,0,64);
    } else for(int span=64;span>1;span/=2) for(int i=0;i<64;i+=span) {
        int axis=0;
        double widest=-1;
        for(int j=0;j<3;j++) {
            double lo=INFINITY,hi=-INFINITY;
            for(int k=i;k<i+span;k++) {
                double t=faces[k].center()[j];
                lo=std::min(lo,t); hi=std::max(hi,t);
            }
            if(hi-lo>widest) {axis=j;widest=hi-lo;}
        }
        std::stable_sort(faces.begin()+i,faces.begin()+i+span,[axis](auto& a,auto& b){return a.center()[axis]<b.center()[axis];});
    }
    auto area=[&](int begin,int count,unsigned code) {
        double lo[3]={INFINITY,INFINITY,INFINITY}, hi[3]={-INFINITY,-INFINITY,-INFINITY};
        for(int i=begin;i<begin+count;++i) {
            const Face& f=faces[i];
            for(Vec p:{f.p,f.p+f.u,f.p+f.v}) {
                Vec q=shadowFrame(p,code);
                for(int j=0;j<3;++j) {
                    lo[j]=std::min(lo[j],q[j]); hi[j]=std::max(hi[j],q[j]);
                }
            }
        }
        double x=hi[0]-lo[0],y=hi[1]-lo[1],z=hi[2]-lo[2];
        return x*y+y*z+z*x;
    };
    // Equal-size mutual nearest pairs preserve the fixed 8 x 8 shader ABI.
    if(mode[0]=='p') {
        for(int width=1;width<8;width*=2) {
            int count=64/width, out=0;
            bool used[64]={};
            Face next[64];
            while(out<64) {
                int peer[64];
                for(int i=0;i<count;++i) if(!used[i]) {
                    double best=INFINITY;
                    peer[i]=-1;
                    for(int j=std::max(0,i-8);j<std::min(count,i+9);++j) if(i!=j && !used[j]) {
                        // Temporarily place the two runs next to each other.
                        int a=std::min(i,j), b=std::max(i,j);
                        auto exchange=[&] {
                            if(b!=a+1) for(int t=0;t<width;++t)
                                std::swap(faces[(a+1)*width+t],faces[b*width+t]);
                        };
                        exchange();
                        double cost=area(a*width,width*2,0);
                        exchange();
                        if(cost<best) {best=cost;peer[i]=j;}
                    }
                }
                int before=out;
                auto emit=[&](int i) {
                    used[i]=true;
                    for(int t=0;t<width;++t) next[out++]=faces[i*width+t];
                };
                for(int i=0;i<count;++i) if(!used[i] && peer[i]>i && peer[peer[i]]==i) {
                    emit(i); emit(peer[i]);
                }
                // Pair isolated survivors in order when no local match remains.
                if(before==out) for(int i=0;i<count;++i) if(!used[i]) emit(i);
            }
            std::copy_n(next,64,faces.begin());
        }
    }
    std::fprintf(stderr,"shadow8_rebins=%u layout_ms=%.6f ",rebins,
        std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-layoutStart).count());
    // A fixed fanout requires a compensating reinsertion. Swap a pair of
    // leaves only if their parents' combined surface area decreases.
    unsigned moves=0,rotated=0,frames[9]{};
    if(reinsert) for(int i=0;i<64;++i) {
        int best=i;
        double gain=0;
        for(int j=0;j<64;++j) {
            int a=i&~7,b=j&~7;
            if(a==b) continue;
            double before=area(a,8,0)+area(b,8,0);
            std::swap(faces[i],faces[j]);
            double delta=before-(area(a,8,0)+area(b,8,0));
            std::swap(faces[i],faces[j]);
            if(delta>gain) { gain=delta; best=j; }
        }
        if(i!=best) { std::swap(faces[i],faces[best]); ++moves; }
    }
    if(dobb) {
        for(unsigned n=0;n<9;++n) {
            double best=INFINITY;
            for(unsigned code=0;code<4;++code) {
                double cost=0;
                for(int c=0;c<8;++c)
                    cost+=area(n?(n-1)*8+c:c*8,n?1:8,code);
                if(cost<best) { best=cost; frames[n]=code; }
            }
            rotated+=frames[n]!=0;
        }
        words.insert(words.end(),frames,frames+9);
    }
    if(cpu) for(auto& f:faces) words.push_back(f.id);
    auto put=[&](unsigned i,float v){std::memcpy(&words[i],&v,4);};
    for(unsigned i=0;i<64;i++) for(unsigned j=0;j<3;j++) {
        unsigned b=1+stride*9+i*9+j;
        const auto& f=faces[i].area<0 ? original[unsigned(-faces[i].area)-1] : faces[i];
        put(b,float(f.p[j])); put(b+3,float(f.u[j])); put(b+6,float(f.v[j]));
    }
    auto buildMini=[&](unsigned node) {
    for(unsigned j=0;j<3;j++) {
        float low[8],high[8],lo=INFINITY,hi=-INFINITY;
        for(unsigned c=0;c<8;c++) {
            low[c]=INFINITY; high[c]=-INFINITY;
            for(unsigned t=0;t<(node?1u:8u);t++) {
                auto& a=faces[node?(node-1)*8+c:c*8+t];
                for(Vec point:{a.p,a.p+a.u,a.p+a.v}) {
                    double v=shadowFrame(point,frames[node])[j];
                    low[c]=std::min(low[c],float(v)-1e-5f);
                    high[c]=std::max(high[c],float(v)+1e-5f);
                }
            }
            lo=std::min(lo,low[c]); hi=std::max(hi,high[c]);
        }
        unsigned b=1+stride*node;
        float step=std::exp2(std::ceil(std::log2(std::max(hi-lo,1e-6f)/255.f)));
        if(packed) {put(b+j,lo); put(b+j+3,step);}
        for(unsigned c=0;c<8;c++) {
            if(!packed) {put(b+j*8+c,low[c]); put(b+24+j*8+c,high[c]); continue;}
            unsigned a=unsigned(std::clamp(std::floor((low[c]-lo)/step),0.f,255.f));
            unsigned z=unsigned(std::clamp(std::ceil((high[c]-lo)/step),0.f,255.f));
            words[b+6+j*2+c/4]|=a<<(8*(c%4));
            words[b+12+j*2+c/4]|=z<<(8*(c%4));
        }
    }
    };
    if(mini) {
        std::vector<std::future<void>> jobs;
        for(unsigned i=0;i<workers;++i) jobs.emplace_back(std::async(std::launch::async,[&,i] {
            for(unsigned node=1+i;node<=8;node+=workers) buildMini(node);
        }));
        for(auto& job:jobs) job.get();
        buildMini(0);
    } else for(unsigned node=0;node<=8;++node) buildMini(node);
    words[0]=dobb?49:stride;
    std::fprintf(stderr,"shadow8_moves=%u rotated=%u ",moves,rotated);
    std::fprintf(stderr,"shadow8_bytes=%zu build_ms=%.4f\n",words.size()*4,
        std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count());
    return words;
}
}
