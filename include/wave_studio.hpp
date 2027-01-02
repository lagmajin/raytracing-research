#pragma once
#include "rt.hpp"
#include "pipeline_store.hpp"
#include "studio_slice.hpp"
#include "fiber_frames.hpp"
#include <cmath>
#include <iostream>
#include <algorithm>
#include <cstdlib>
#include <numeric>
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <vector>

namespace wave_studio {
// The Blender exporter reserves mapStudio<decimal ID> for its four-tile
// atlases. Ordinary albedo maps may also have a white tint.
inline bool atlasMaterial(const std::vector<std::string>& names,size_t id,const char* prefix="mapStudio") {
    if(id>=names.size()) return false;
    const auto& name=names[id];
    const size_t n=std::char_traits<char>::length(prefix);
    return name.size()>n && name.compare(0,n,prefix)==0 &&
           name.find_first_not_of("0123456789",n)==std::string::npos;
}

// Studio shading (including Light Mix) also applies to triangle-only
// exports. Only allocate procedural geometry when there is a strand suffix.
template<class Faces, class Materials, class IsStrand, class MaterialId>
bool hasStrandSuffix(const Faces& faces,const Materials& materials,IsStrand strand,MaterialId id) {
    if(faces.empty()) return false;
    if(strand(materials[id(faces.back())])) return true;
    // Most hairless scenes need only the small material table check.
    if(std::any_of(materials.begin(),materials.end(),strand) &&
       std::any_of(faces.begin(),faces.end(),[&](const auto& f){return strand(materials[id(f)]);}))
        throw std::runtime_error("native strands must be a suffix");
    return false;
}

// Unlit materials have no physical IOR. Negative codes identify directional
// emission and carry Blender camera and shadow visibility independently.
inline float portalCode(const std::vector<std::string>& names,size_t id,float fallback) {
    if(atlasMaterial(names,id,"emitNoCast")) return -5.f;
    if(atlasMaterial(names,id,"skyStudio")) return -1.f;
    if(atlasMaterial(names,id,"skyNoView")) return -2.f;
    if(atlasMaterial(names,id,"skyNoCast")) return -3.f;
    if(atlasMaterial(names,id,"skyHidden")) return -4.f;
    return fallback;
}

// Partition only the native strand suffix. Keep each leaf contiguous so a
// TLAS custom index plus the local primitive ID addresses its shading data.
inline unsigned fiberLeaf() {
    static const unsigned leaf=[] {
        const char* raw=std::getenv("RT_FIBER_LEAF");
        if(!raw) return 4096u;
        for(unsigned n=512;n<=32768;n*=2)
            if(std::to_string(n)==raw) return n;
        throw std::runtime_error("Invalid RT_FIBER_LEAF");
    }();
    return leaf;
}
inline bool fiberForest(){return std::getenv("RT_FIBER_FOREST")!=nullptr;}
inline bool compareFibers(){
    const char* mode=std::getenv("RT_STUDIO_LOCAL");
    return mode && std::string(mode)=="compare-hits";
}
inline bool sortFibers(){
    const char* mode=std::getenv("RT_FIBER_FOREST");
    return mode && std::string(mode)!="contiguous";
}
inline bool densityFibers(){
    const char* mode=std::getenv("RT_FIBER_FOREST");
    return mode && std::string(mode)=="density";
}
inline bool fastFiber(){
    const char* m=std::getenv("RT_STUDIO_LOCAL");
    return m && (std::string(m)=="axis" || std::string(m)=="axis-stable");
}
template<class It,class Center>
void splitFibers(It first,It last,Center center) {
    const auto leaf=fiberLeaf();
    if(last-first<=leaf) return;
    double widest=-1;
    int axis=0;
    for(int k=0;k<3;++k) {
        auto ends=std::minmax_element(first,last,[&](const auto& a,const auto& b){return center(a,k)<center(b,k);});
        double extent=center(*ends.second,k)-center(*ends.first,k);
        if(extent>widest) {widest=extent; axis=k;}
    }
    auto mid=first+((last-first+leaf-1)/leaf/2)*leaf;
    std::nth_element(first,mid,last,[&](const auto& a,const auto& b){return center(a,axis)<center(b,axis);});
    splitFibers(first,mid,center);
    splitFibers(mid,last,center);
}
// Twelve-bin SAH over centroid bounds. The proxy chooses the partition
// only; hardware BLASes always consume the original conservative AABBs.
struct FiberBin {
    double lo[3]{},hi[3]{};
    unsigned n=0;
    void merge(const FiberBin& b) {
        if(!b.n) return;
        for(int k=0;k<3;++k) {
            lo[k]=n?std::min(lo[k],b.lo[k]):b.lo[k];
            hi[k]=n?std::max(hi[k],b.hi[k]):b.hi[k];
        }
        n+=b.n;
    }
    double cost() const {
        double x=hi[0]-lo[0],y=hi[1]-lo[1],z=hi[2]-lo[2];
        return n*(x*y+y*z+z*x);
    }
};
template<class It,class Center>
void densitySplit(It first,It last,Center center,std::vector<unsigned>& sizes) {
    unsigned n=unsigned(last-first);
    if(n<=fiberLeaf()) { sizes.push_back(n); return; }
    auto point=[&](const auto& f) {
        FiberBin b;
        for(int k=0;k<3;++k) b.hi[k]=b.lo[k]=center(f,k);
        b.n=1;
        return b;
    };
    FiberBin bounds;
    for(auto it=first;it!=last;++it) bounds.merge(point(*it));
    double best=1e300;
    int axis=-1,cut=0;
    auto bin=[&](double x,int k) {
        return std::clamp(int(12*((x-bounds.lo[k])/(bounds.hi[k]-bounds.lo[k]))),0,11);
    };
    for(int k=0;k<3;++k) {
        if(!(bounds.hi[k]>bounds.lo[k])) continue;
        FiberBin bins[12],suffix[13],left;
        for(auto it=first;it!=last;++it) bins[bin(center(*it,k),k)].merge(point(*it));
        for(int j=11;j>=0;--j) {suffix[j]=suffix[j+1];suffix[j].merge(bins[j]);}
        for(int j=1;j<12;++j) {
            left.merge(bins[j-1]);
            if(std::min(left.n,suffix[j].n)<n/8) continue;
            double score=left.cost()+suffix[j].cost();
            if(score<best) {best=score;axis=k;cut=j;}
        }
    }
    auto mid=first+n/2;
    if(axis>=0) mid=std::partition(first,last,[&](const auto& f){return bin(center(f,axis),axis)<cut;});
    densitySplit(first,mid,center,sizes);
    densitySplit(mid,last,center,sizes);
}
template<class It,class Center>
std::vector<unsigned> strandBatches(It first,It last,Center center) {
    std::vector<unsigned> sizes;
    if(densityFibers()) {
        densitySplit(first,last,center,sizes);
        auto mm=std::minmax_element(sizes.begin(),sizes.end());
        std::cerr<<"fiber_density_range="<<*mm.first<<","<<*mm.second<<"\n";
    } else {
        if(sortFibers()) splitFibers(first,last,center);
        unsigned n=unsigned(last-first);
        auto batch=fiberForest()?fiberLeaf():n;
        while(n) {unsigned m=std::min(batch,n);sizes.push_back(m);n-=m;}
    }
    return sizes;
}
inline float fiberAxis(const float* v,float* out) {
    float len=std::sqrt(v[0]*v[0]+v[1]*v[1]+v[2]*v[2]);
    for(int k=0;k<3;++k) out[k]=len<1e-7f ? 0.f : v[k]/len;
    return len;
}
struct LocalStudy {
    unsigned route=0,rows=8;
    bool tiledRays() const { return route==14 || route==15; }
    unsigned mask=0;
    bool sharedHair() const { return route==25 || route==26 || route==29 || (route>=31 && route<=33); }
    void hairProfile(bool quality,unsigned shadowRows,unsigned& planes,bool externalOwners) {
        if(route<19) return;
        if(!quality || planes!=1) throw std::runtime_error("Fiber profiles require quality glass and indirect history");
        rows=shadowRows;
        // DXR keeps owners in a separate uint UAV. Vulkan appends one uvec4 plane.
        if(route==32 || route==33 || route==36 || route==39 || route==42 || route==44 || route==45 || route==46 || route==48 || route==49 || route==50) planes=6;
        else if(sharedHair()) planes+=externalOwners ? 3u : 4u;
        if(route==19 || route==20) planes+=route==19 ? 2u : 3u;
    }
    bool fused(unsigned bounce) const { return bounce<32 && ((mask>>bounce)&1u); }
    bool inlineShadow(unsigned bounce,bool last) const { return fused(bounce) || route==7 || (route==8 && last); }
    void configure(bool local,bool allowWideMaterial=false) {
        const char* mode=std::getenv("RT_STUDIO_LOCAL");
        if(!mode) return;
        if(!local || std::getenv("RT_STUDIO_GRAPH") || std::getenv("RT_STUDIO_FIBER") ||
           ((std::getenv("RT_STUDIO_LINKS") || std::getenv("RT_STUDIO_BOUNCE")) &&
            !(allowWideMaterial && std::string(mode)=="128")))
            throw std::runtime_error("RT_STUDIO_LOCAL requires plain local native Wavefront");
        std::string name(mode);
        if(name.rfind("mask",0)==0) {
            // A fused bounce has no shadow dispatch. Tune only the remaining ones.
            const auto end=name.find(':',4);
            const auto bits=name.substr(4,end-4);
            if(end!=std::string::npos) {
                auto variant=name.substr(end+1);
                if(variant=="lean") route=6;
                else if(variant=="32") rows=4;
                else if(variant=="128") rows=16;
                else throw std::runtime_error("Invalid separate shadow variant");
            }
            if(bits.empty() || bits.find_first_not_of("0123456789")!=std::string::npos)
                throw std::runtime_error("Expected decimal shadow mask");
            mask=std::stoul(bits);
        } else if(name=="root") route=1;
        else if(name=="bfs") route=0;
        else if(name=="top2") route=9;
        else if(name=="top3") route=10;
        else if(name=="secondary") route=11;
        else if(name=="compact") route=12;
        else if(name=="tile32") route=14;
        else if(name=="tile64") route=15;
        else if(name=="late") route=16;
        else if(name=="raw") route=18;
        else if(name=="projected") route=17;
        else if(name=="range") route=13;
        else if(name=="direction") route=2;
        else if(name=="light") route=3;
        else if(name=="endpoint") route=4;
        else if(name=="branch") route=5;
        else if(name=="lean") route=6;
        else if(name=="inline") route=7;
        else if(name=="tail") route=8;
        else if(name=="transmit") route=19;
        else if(name=="knots") route=20;
        else if(name=="tau16") route=21;
        else if(name=="tau10") route=22;
        else if(name=="tau16-light") route=23;
        else if(name=="tau-safe") route=24;
        else if(name=="shared-dsm") route=25;
        else if(name=="bundle") route=26;
        else if(name=="pixel") route=27;
        else if(name=="stable") route=28;
        else if(name=="bundle-stable") route=29;
        else if(name=="axis") route=30;
        else if(name=="direct-cell") route=31;
        else if(name=="bundle-count") route=32;
        else if(name=="cell-count") route=33;
        else if(name=="axis-stable") route=34;
        else if(name=="optical") route=35;
        else if(name=="compare-hits") route=36;
        else if(name=="obb") route=37;
        else if(name=="obb-stable") route=38;
        else if(name=="obb-count") route=39;
        else if(name=="obb-lite") route=40;
        else if(name=="obb-lite-stable") route=41;
        else if(name=="obb-lite-count") route=42;
        else if(name=="bracket") route=43;
        else if(name=="bracket-count") route=44;
        else if(name=="stable-count") route=45;
        else if(name=="full-count") route=46;
        else if(name=="bracket-wide") route=47;
        else if(name=="wide-count") route=48;
        else if(name=="traffic-stable") route=49;
        else if(name=="traffic") route=50;
        else if(name=="packed-queue") route=51;
        else if(name=="direct-queue") route=52;
        else if(name=="profile-queue") route=53;
        else if(name=="shadow-queue") route=54;
        else if(name=="diffuse-rr") route=55;
        else if(name=="32") rows=4;
        else if(name=="128") rows=16;
        else if(name!="64") throw std::runtime_error("Invalid RT_STUDIO_LOCAL");
        std::cerr<<"studio_local="<<name<<"\n";
    }
};
// Native strand records never consume triangle UVs or interpolated normals.
// Keep length and normalization together on the GPU for grazing intersections.
inline float fiberRadius2(const float* u) {
    return std::fma(u[2],u[2],std::fma(u[1],u[1],u[0]*u[0]));
}

// Optional local adaptive Wavefront experiments. Scratch follows light records.
inline unsigned experiments(unsigned flags) {
    if ((flags&306u)!=16u) return 0;
    unsigned mode=0;
    for(auto key:{"RT_STUDIO_NRC","RT_STUDIO_PT","RT_STUDIO_GUIDE","RT_STUDIO_DEEP","RT_STUDIO_RAYS"})
        mode=2*mode+unsigned(std::getenv(key)!=nullptr);
    if(const char* value=std::getenv("RT_STUDIO_PAIR")) {
        const std::string variant(value);
        bool stats=variant=="fixed-stats" || variant=="mutual-stats";
        if(!stats && variant!="fixed" && variant!="mutual")
            throw std::runtime_error("Unknown RT_STUDIO_PAIR mode");
        if(mode || std::getenv("RT_STUDIO_HITS") || std::getenv("RT_STUDIO_STOP") ||
           std::getenv("RT_STUDIO_WIDE") || std::getenv("RT_STUDIO_SPATIAL"))
            throw std::runtime_error("Pair comparison requires standalone spatial reuse");
        return 2097152u|65536u|(stats ? 8192u : 0u);
    }
    if((mode&1) || std::getenv("RT_STUDIO_GLOSS_COUNTS")) return 8192u;
    unsigned f=mode<<13;
    if(std::getenv("RT_STUDIO_ROULETTE")) f|=262144u;
    if(std::getenv("RT_STUDIO_LIGHT_MAP")) f|=524288u|16384u;
    if(std::getenv("RT_STUDIO_WORLD")) f|=1048576u|131072u;
    if(std::getenv("RT_STUDIO_SPATIAL")) f|=2097152u|65536u;
    if(std::getenv("RT_STUDIO_AUTO")) f|=4194304u|262144u;
    if(std::getenv("RT_STUDIO_LENS")) f|=8388608u;
    if(std::getenv("RT_STUDIO_HITS")) f|=8192u|524288u|16384u|1048576u|131072u|2097152u|65536u;
    return f;
}
// Inverse of the fitted residual ReLU decoder in path_wave.*.
inline uint16_t latent(float r,float g,float b) {
    auto code=[](float x,float h,unsigned k) {
        x=std::clamp(x,0.f,1.f);
        return unsigned(.5f+(x<h ? x*k/h : k+(x-h)*(k-1)/(1-h)));
    };
    return uint16_t(code(r,112.f/255,16)|(code(g,116.f/255,32)<<5)|(code(b,112.f/255,16)<<11));
}
// Dedicated 6:5:5 representation for roughness and tangent-space XY.
// Keep a fine central band, a code for exact zero slope and full-range tails.
inline uint16_t glassLatent(float r,float g,float b) {
    auto slope=[](float v) {
        float x=std::clamp(v,0.f,1.f)-.5f;
        float a=std::abs(x);
        float q=a<=.0625f ? a*208.f : 13.f+(a-.0625f)*(x<0.f?3.f:2.f)/.4375f;
        return unsigned(16.5f+std::copysign(q,x));
    };
    r=std::clamp(r,0.f,1.f);
    unsigned rough=unsigned(.5f+(r<=.25f ? r*188.f : 47.f+(r-.25f)*16.f/.75f));
    return uint16_t(rough|(slope(g)<<6)|(slope(b)<<11));
}
inline bool vectorAtlas() {
    const char* mode=std::getenv("RT_STUDIO_NTC");
    return mode && std::string(mode)=="vector" && std::getenv("RT_STUDIO_GLASS") &&
        std::getenv("RT_STUDIO_NORMAL");
}
template<class Materials>
inline bool glassOnly(const Materials& materials,int layer) {
    if(layer<0 || !vectorAtlas()) return false;
    bool found=false;
    for(const auto& material:materials) if(material.albedoMap==layer) {
        if(material.kind!=decltype(material.kind)::Glass) return false;
        found=true;
    }
    return found;
}
// High quality for normalized Studio maps: preserve the source byte grid.
inline bool qualityAtlas() {
    const char* mode=std::getenv("RT_STUDIO_NTC");
    return mode && std::string(mode)=="quality";
}
inline uint32_t atlasRGB8(float r,float g,float b) {
    auto code=[](float x){return uint32_t(.5f+255.f*std::clamp(x,0.f,1.f));};
    return code(r)|(code(g)<<8)|(code(b)<<16);
}
inline bool compressedAtlas(unsigned f) {
    return (f&2048u) && std::getenv("RT_STUDIO_NTC");
}
inline const char* suffix(unsigned f) {
    if(const char* layout=std::getenv("RT_BIN_LAYOUT")) {
        const bool full=(f&~4096u)==(2048u|512u|16u) && compressedAtlas(f) && qualityAtlas() && std::getenv("RT_STUDIO_GLASS");
        if((f!=2u && !full) || std::getenv("RT_STUDIO_BUDGET") || std::getenv("RT_PATH_STUDY") ||
           std::getenv("RT_STUDIO_ALBEDO") || std::getenv("RT_STUDIO_JUNKSHOP") || std::getenv("RT_GRID_WAVE"))
            throw std::runtime_error("Bin layout requires plain global or native quality glass beauty");
        if(std::string(layout)=="hot") return full ? ".wave.fullhot" : ".wave.hot";
        if(std::string(layout)=="vector") return full ? ".wave.fullvector" : ".wave.vector";
        throw std::runtime_error("Invalid RT_BIN_LAYOUT");
    }
    // Preserve global queue, random sequence and resolve on standard scenes.
    if(f==2u) {
        if(const char* budget=std::getenv("RT_STUDIO_BUDGET")) {
            if(std::string(budget)=="segment") return ".wave.segment";
            if(std::string(budget)=="cost") return ".wave.cost";
            throw std::runtime_error("Unknown global budget");
        }
    }
    if(const char* study=std::getenv("RT_PATH_STUDY")) {
        if((f&~(16u|512u|2048u|4096u)) || compressedAtlas(f) || std::getenv("RT_STUDIO_GLASS"))
            throw std::runtime_error("Path study requires plain local Wavefront, optionally adaptive/native");
        std::string mode(study);
        if(mode=="cost" || mode=="cost-counts" || mode=="segment" || mode=="segment-counts") {
            if(!(f&16u)) throw std::runtime_error("Cost study requires --path-adaptive");
            return mode=="cost" ? ".wave.cost" : mode=="cost-counts" ? ".wave.costcount" :
                   mode=="segment" ? ".wave.segment" : ".wave.segmentcount";
        }
        if(mode=="tiles" || mode=="residual" || mode=="autogi" || mode=="autogi-counts") {
            if(!(f&16u)) throw std::runtime_error("Tile GI requires --path-adaptive");
            return mode=="tiles" ? ".wave.tiles" : mode=="residual" ? ".wave.residual" :
                   mode=="autogi" ? ".wave.autogi" : ".wave.autogicount";
        }
        if(mode=="thin" || mode=="thin-counts") {
            if(!(f&16u)) throw std::runtime_error("Compact reuse requires --path-adaptive");
            return mode=="thin" ? ".wave.thin" : ".wave.thincount";
        }
        if(mode=="reuse" || mode=="counts" || mode=="reuse-counts") {
            if(!(f&16u)) throw std::runtime_error("Reuse tests require --path-adaptive");
            return mode=="reuse" ? ".wave.reuse" : mode=="counts" ? ".wave.counts" : ".wave.reusecount";
        }
        if(mode=="reservoir" || mode=="hybrid") {
            if(!(f&16u)) throw std::runtime_error("GI retirement requires --path-adaptive");
            return mode=="reservoir" ? ".wave.reservoir" : ".wave.hybrid";
        }
        if(mode=="base") return ".wave.study";
        if(mode=="split") return ".wave.delta";
        if(mode=="gi") return ".wave.gi";
        if(mode=="both") return ".wave.combined";
        throw std::runtime_error("RT_PATH_STUDY expects base, split, gi, both, reservoir, hybrid, reuse, thin, cost, segment, tiles, residual, autogi, autogi-counts, counts, thin-counts or reuse-counts");
    }
    if(compressedAtlas(f)) {
        if((f&~8191u)==8192u && qualityAtlas() && std::getenv("RT_STUDIO_GLASS") &&
           std::getenv("RT_STUDIO_RAYS") && !std::getenv("RT_STUDIO_GLOSS_COUNTS"))
            return ".wave.qualityglass";
        if(f&~8191u) throw std::runtime_error("NTC requires standard native Wavefront");
        if(std::getenv("RT_STUDIO_LIGHT_LAYERS")) return ".wave.lightlayers";
        if(qualityAtlas() && std::getenv("RT_STUDIO_GLASS") && std::getenv("RT_STUDIO_ALBEDO"))
            return ".wave.albedoguide";
        if(const char* budget=std::getenv("RT_STUDIO_BUDGET")) {
            if(!qualityAtlas() || !std::getenv("RT_STUDIO_GLASS") || !(f&16u))
                throw std::runtime_error("Budget requires adaptive quality glass");
            if(std::string(budget)=="segment") return ".wave.fullsegment";
            if(std::string(budget)=="cost") return ".wave.fullcost";
            throw std::runtime_error("Unknown Studio budget");
        }
        if(qualityAtlas() && std::getenv("RT_STUDIO_GLASS") && std::getenv("RT_STUDIO_JUNKSHOP"))
            return ".wave.junkshop";
        if(qualityAtlas()) return std::getenv("RT_STUDIO_GLASS") ? ".wave.qualityglass" : ".wave.quality";
        return std::getenv("RT_STUDIO_GLASS") ? ".wave.ntcglass" : ".wave.ntc";
    }
    if((f&2048u) && std::getenv("RT_STUDIO_GLASS")) {
        if(f&~8191u) throw std::runtime_error("glass shadows need the base native studio shader");
        return ".wave.glass";
    }
    if(f&(~8191u & ~(262144u|4194304u|8388608u))) return ".wave.research";
    return (f&262144u)?".wave.roulette":".wave";
}
inline unsigned scratch(unsigned f) {
    if(f&2097152u) return (f&8192u)?18u:17u;
    if(f&1048576u) return 13u;
    if(f&524288u) return 11u;

    return (f&8192u)?1u:(f&65536u)?10u:(f&16384u)?8u:(f&131072u)?7u:(f&98304u)?5u:0u;
}
// Local static-view sequences. The high bits of the sample word are
// represented exactly by the Vulkan float push constant (at most 24 bits).
struct Sequence {
    // Counterbalanced probes use real progressive batches, never pilot images.
    bool tuneShadow=false, aggressive=false;
    double shadowCosts[2][3]{};
    bool fastShadow(unsigned frame) const {
        unsigned j=frame%24;
        return tuneShadow && (j<6 ? j==1 || j==2 || j==5 : aggressive);
    }
    void observeShadow(unsigned frame,double ms) {
        if(!tuneShadow) return;
        unsigned j=frame%24;
        if(j==0) aggressive=false;
        if(j>=6) return;
        shadowCosts[fastShadow(frame)?1:0][j/2]=ms;
        if(j==5) {
            for(auto& row:shadowCosts) {
                for(double t:row) if(!(t>0 && std::isfinite(t))) return;
                std::sort(row,row+3);
            }
            aggressive=shadowCosts[1][1]<.985*shadowCosts[0][1];
        }
    }
    unsigned count=1, tag=0, planes=0;
    bool sparseGI=false, repeatStatic=false;
    uint64_t sparseBytes(uint64_t pixels) const {
        return sparseGI ? ((pixels+63)/64)*17*16 : 0;
    }
    explicit Sequence(unsigned flags) : planes(scratch(flags)) {
        if(const char* study=std::getenv("RT_PATH_STUDY")) {
            std::string mode(study);
            sparseGI=mode=="tiles" || mode=="residual" || mode=="autogi" || mode=="autogi-counts";
            if(mode=="cost-counts" || mode=="segment-counts") planes=1;
            if(sparseGI) planes=unsigned(mode=="autogi-counts");
            if(mode=="reservoir" || mode=="hybrid") planes=7;
            if(mode=="thin" || mode=="thin-counts") planes=mode=="thin" ? 1u : 2u;
            if(mode=="reuse" || mode=="reuse-counts") planes=3;
            if(mode=="counts" || mode=="reuse-counts") ++planes;
            return;
        }
        if(flags==2u && std::getenv("RT_GRID_WAVE") && std::getenv("RT_AUX_REPEAT")) {
            // Replay identical global samples, without encoding Studio history bits.
            count=6;
            repeatStatic=true;
            return;
        }
        if((flags&2354u)!=2064u) return;
        if(const char* value=std::getenv("RT_STUDIO_PAIR")) {
            if((flags&2097152u) && std::string(value).find("mutual")==0) tag|=65536u;
        }
        if((flags&512u) && std::getenv("RT_STUDIO_BVNDF")) tag|=8388608;
        if((flags&512u) && std::getenv("RT_STUDIO_STRATA")) tag|=524288;
        if((flags&512u) && std::getenv("RT_STUDIO_INDIRECT")) {
            if(planes) throw std::runtime_error("Indirect filter needs exclusive studio history");
            planes=1;
            tag|=1048576|262144;
        }
        if((flags&512u) && (std::getenv("RT_STUDIO_AREA") || std::getenv("RT_STUDIO_EARS"))) {
            if((scratch(flags) && (flags&(~8191u))!=8192u) || std::getenv("RT_STUDIO_FRAMES") || (flags&32u) || (tag&524288))
                throw std::runtime_error("Area/EARS require an exclusive single-frame studio run");
            // Single-frame experiments can use bits 8 and 9 of the frame index.
            if(const char* area=std::getenv("RT_STUDIO_AREA")) {
                tag|=2097152;
                if(std::string(area)=="guard") tag|=256;
                planes=3;
            }
            if(const char* ears=std::getenv("RT_STUDIO_EARS")) {
                tag|=4194304;
                if(std::string(ears)=="compact") { tag|=512; ++planes; }
                else planes+=2;
            }
        }
        if(const char* value=std::getenv("RT_STUDIO_SURFACE")) {
            const std::string mode(value);
            if(!(tag&1048576u) || planes!=1 || (flags&32u) || std::getenv("RT_STUDIO_FRAMES"))
                throw std::runtime_error("Surface cache requires exclusive single-frame indirect filtering");
            bool gradient=mode=="gradient" || mode=="gradient-stats";
            bool stats=mode=="stats" || mode=="gradient-stats";
            if(!gradient && !stats && mode!="1") throw std::runtime_error("Invalid RT_STUDIO_SURFACE");
            tag|=65536u|(gradient ? 256u : 0u)|(stats ? 512u : 0u);
            planes=5+unsigned(stats);
        }
        if(const char* value=std::getenv("RT_STUDIO_WINDOW")) {
            const std::string mode(value);
            if(!(tag&1048576u) || planes!=1 || (flags&32u) || std::getenv("RT_STUDIO_FRAMES") ||
               (mode!="1" && mode!="stats"))
                throw std::runtime_error("Weight window requires exclusive single-frame indirect filtering and 1 or stats");
            tag|=65536u|1024u;
            if(mode=="stats") { tag|=512u; ++planes; }
        }
        if(const char* value=std::getenv("RT_STUDIO_SHIFT")) {
            const std::string shift(value);
            if(!(tag&1048576u) || (tag&65536u) || planes!=1 || (flags&32u) ||
               std::getenv("RT_STUDIO_FRAMES") || (shift!="center" && shift!="x" && shift!="y"))
                throw std::runtime_error("Expected isolated single-frame film shift center, x or y");
            tag|=65536u|2048u|(shift=="x" ? 256u : shift=="y" ? 512u : 0u);
        }
        if(std::getenv("RT_STUDIO_STOCHASTIC")) {
            if(!(tag&1048576u) || (tag&(65536u|6291456u)) || planes!=1 ||
               !std::getenv("RT_STUDIO_LUT") || std::getenv("RT_STUDIO_FRAMES"))
                throw std::runtime_error("Stochastic fiber shadows require isolated indirect filter and LUT");
            std::string mode=std::getenv("RT_STUDIO_STOCHASTIC");
            if(mode!="1" && mode!="first") throw std::runtime_error("Expected stochastic mode 1 or first");
            tag|=65536u|3072u|(mode=="first" ? 256u : 0u);
        }
        if(std::getenv("RT_STUDIO_FOCUS")) tag|=262144;
        if((flags&8192u) && !(flags&2097152u)) {
            if(std::getenv("RT_STUDIO_GLOSS_COUNTS")) tag|=32768;
        } else if(std::getenv("RT_STUDIO_WIDE")) {
            if((flags&131072u) && !(flags&65536u))
                throw std::runtime_error("Wide reconnection requires PT with NRC");
            tag|=32768;
        }
        if(const char* guide=std::getenv("RT_STUDIO_GUIDE")) {
            if(std::string(guide)=="relu") {
                if((flags&~8191u)!=32768u)
                    throw std::runtime_error("Directional regression requires standalone guiding");
                tag|=32768u;
            } else if(std::getenv("RT_STUDIO_WIDE") && (flags&~8191u)==32768u)
                throw std::runtime_error("Wide reconnection requires PT with guiding");
        }
        // Bit 15 otherwise controls PT width / ray counters. Exclusive world ablation.
        if(const char* world=std::getenv("RT_STUDIO_WORLD")) {
            if(std::string(world)=="mean") {
                if((flags&~8191u)!=(1048576u|131072u))
                    throw std::runtime_error("Mean baseline needs standalone world cache");
                tag|=32768u;
            }
        }
        if(std::getenv("RT_STUDIO_INDEPENDENT")) tag|=131072;
        if(std::getenv("RT_STUDIO_STOP") && (flags&1572864u)) {
            tag|=65536;
            planes=18;
        }
        if(const char* value=std::getenv("RT_STUDIO_FRAMES")) {
            if(flags&8192u) throw std::runtime_error("Separate diagnostic and frame passes");
            size_t used=0;
            count=unsigned(std::stoi(value,&used));
            if(value[used]) throw std::runtime_error("Invalid RT_STUDIO_FRAMES");
            if(!count || count>64) throw std::runtime_error("RT_STUDIO_FRAMES needs 1..64");
        }
        if(const char* vis=std::getenv("RT_STUDIO_VISIBILITY"); vis && (flags&512u)) {
            const std::string mode(vis);
            unsigned code=mode=="distance"?1:mode=="correct"?2:mode=="both"?3:
                          mode=="early"?5:mode=="neeat"?6:mode=="combined"?7:
                          mode=="tile"?8:mode=="occlusion"?9:mode=="auto"?10:mode=="all"?12:0;
            if(!code || count!=1 || planes!=1 || tag!=(1048576u|262144u) ||
               (flags&~4096u)!=(2048u|512u|16u) || std::getenv("RT_STUDIO_LIGHT_LAYERS"))
                throw std::runtime_error("Visibility study requires native single-frame Studio indirect beauty and a valid mode");
            tuneShadow=code==10 || code==12;
            tag|=65536u|131072u|((code&1u)<<15)|((code&2u)<<18)|((code&4u)<<19)|((code&8u)<<19);
            planes+=(code==2 || code>=5)?1:2;
            if(std::getenv("RT_STUDIO_VIS_COUNTS")) { tag|=8388608u; ++planes; }
        } else if((tag&1245184u)==1245184u)
            throw std::runtime_error("Independent sampling conflicts with exclusive Studio history");
    }
    uint64_t layerBytes(unsigned flags, uint64_t pixels, unsigned sources, bool interactive) const {
        if(!std::getenv("RT_STUDIO_LIGHT_LAYERS")) return 0;
        if((flags&~4096u)!=(2048u|512u|16u) || !compressedAtlas(flags) || !qualityAtlas() ||
           !std::getenv("RT_STUDIO_GLASS") || planes!=1 || count!=1 || tag!=(1048576u|262144u) ||
           interactive || !sources || sources>255 || std::getenv("RT_STUDIO_LOCAL") ||
           pixels*(sources+3)>67108864ull)
            throw std::runtime_error("Light layers require one quality glass Studio frame, indirect history and <=1 GiB of layer storage");
        return pixels*16*(sources+3);
    }
    // The first pass retires the last sample into Welford/history state.
    // Only the second writes the display plane, overwritten at next primary.
    bool finalOnly=std::getenv("RT_STUDIO_FINAL_ONLY")!=nullptr;
    unsigned resolvePasses(unsigned frame) const {
        return finalOnly && frame+1<count ? 1u : 2u;
    }
    unsigned word(unsigned frame) const { return repeatStatic ? 0u : tag|(frame<<8)|(fastShadow(frame)?32768u:0u); }
};
inline void saveLayers(const char* path,const void* pixels,uint64_t length) {
    std::ofstream file(std::string(path)+".layers",std::ios::binary);
    file.write(static_cast<const char*>(pixels),length);
    file.close();
    if(!file) throw std::runtime_error("Could not write Studio light layers");
}
inline void frameTimes(const uint64_t* ticks,unsigned count,double scale,uint64_t mask=~uint64_t(0)) {
    std::cerr<<"studio_frames_ms=";
    for(unsigned i=0;i<count;++i)
        std::cerr<<(i?",":"")<<double((ticks[i+1]-ticks[i])&mask)*scale;
    std::cerr<<"\n";
}
// Destructive ablations only for isolated timing runs, after reading the scene cache.
inline bool diagnostic(const char* name) {
    const char* mode=std::getenv("RT_WFL_DIAGNOSTIC");
    return mode && std::getenv("RT_STUDIO_STAGES") && std::string(mode)==name;
}
inline void profileTree(std::vector<float>& data) {
    if(!diagnostic("root")) return;
    const size_t root=4+16*size_t(data.at(0));
    if(data.at(3)<=0 || root+24>data.size()) throw std::runtime_error("Missing Studio tree");
    // Preserve root scores, truncate descendants. The image is invalid for quality tests.
    data[root+7]=-1.f;
    data[root+19]=-2.f;
    std::cerr<<"diagnostic=root (invalid image)\n";
}
inline void stages(const uint64_t* ticks,unsigned count,double scale,uint64_t mask=~uint64_t(0)) {
    double ms[3]{};
    for(unsigned i=0;i<count;++i) ms[i%3]+=double((ticks[i+1]-ticks[i])&mask)*scale;
    std::cerr<<"studio_stages_ms="<<ms[0]<<","<<ms[1]<<","<<ms[2]<<"\n";
}
constexpr unsigned bytes=1024*16;
// Optional area CDF in the unused tail of the Studio buffer. A negative
// count marks a linear light list, retaining all legacy tree predicates.
template<class Scene>
inline void meshProposal(const Scene& scene,std::vector<float>& data) {
    if(!std::getenv("RT_STUDIO_MESH_NEE") || data.size()<4 || data[3]!=0 ||
       data.size()>=4096) return;
    // Bound reverse density work. Omitted triangles remain reachable
    // through the cosine branch (no change to scene visibility).
    const size_t capacity=std::min<size_t>(8,(4096-data.size())/12);
    if(!capacity) return;
    struct Entry { double area; size_t index; };
    std::vector<Entry> selected;
    size_t eligible=0;
    for(size_t i=0;i<scene.primitives.size();++i) {
        const auto& f=scene.primitives[i];
        if(f.shape!=rt::Shape::Triangle || scene.materials[f.material].kind!=rt::Kind::Unlit) continue;
        double area=.5*rt::length(rt::cross(f.u,f.v));
        if(!(area>1e-12) || !std::isfinite(area)) continue;
        ++eligible;
        if(selected.size()==capacity && area<=selected.front().area) continue;
        auto pos=std::upper_bound(selected.begin(),selected.end(),area,
            [](double x,const Entry& e){return x<e.area;});
        selected.insert(pos,{area,i});
        if(selected.size()>capacity) selected.erase(selected.begin());
    }
    std::vector<float> table;
    double sum=0;
    for(const auto& e:selected) {
        const auto& f=scene.primitives[e.index];
        if(!std::isfinite(float(sum+e.area))) return;
        sum+=e.area;
        for(auto v:{f.p,f.u,f.v}) table.insert(table.end(),{float(v.x),float(v.y),float(v.z),0.f});
        table.back()=float(sum);
    }
    if(table.empty()) return;
    data.resize(4096);
    data[3]=-float(table.size()/12);
    std::copy(table.begin(),table.end(),data.end()-table.size());
    if(std::getenv("RT_STUDIO_TIMING")) std::cerr<<"mesh_nee_triangles="<<-data[3]<<" eligible="<<eligible<<" area="<<sum<<"\n";
}
// Last 256 float4s are unused by small light trees. Heterogeneous
// transmission or insufficient room keeps the analytic shader.
template<class Scene>
inline unsigned fiberTable(const Scene& scene,std::vector<float>& data) {
    if(!std::getenv("RT_STUDIO_LUT") || data.size()>768*4) return 0;
    float t=-1;
    for(const auto& m:scene.materials) if(m.strand) {
        float x=float(m.coeff[0]);
        if(x!=float(m.coeff[1]) || x!=float(m.coeff[2]) || (t>=0 && t!=x)) return 0;
        t=x;
    }
    if(!(t>0 && t<=1)) return 0;
    data.resize(4096);
    for(unsigned i=0;i<256;++i) {
        double mu=double(i)/255;
        double tau=std::pow(std::max(.0001f,t),std::sqrt(1-(1-mu*mu)/(1.55*1.55)));
        double f=.04652+.95348*std::pow(1-mu,5);
        double loop=f*tau;
        auto p=&data[3072+4*i];
        p[0]=float(f); p[1]=float(tau); p[2]=float(loop);
        p[3]=float((1-f)*(1-f)*tau/(1-loop*loop));
    }
    return 4096;
}

// Fence-completion feedback, with bounded changes to avoid oscillation.
// Only one submitted batch is outstanding. The next is recorded while it runs.
// Use elapsed completion time as a pressure signal, not a GPU occupancy counter.
struct Flow {
    unsigned width=4, recorded=0, pending=0;
    rt::pso::Clock::time_point sent{};
    double budget;
    bool firstAuto=false;
    explicit Flow(unsigned spp):budget(500./std::max(1u,spp)) {
        const char* mode=std::getenv("RT_STUDIO_FLOW");
        if(mode && std::string(mode)=="busy") width=1;
    }
    void tune(unsigned spp) {
        const char* mode=std::getenv("RT_STUDIO_FLOW");
        if(!mode || std::string(mode)!="auto") return;
        int load=studioLoad();
        // Leave a full sample group on unknown load.
        firstAuto=true;
        width=load>=80 ? 4u : load>=45 ? 6u : std::max(1u,spp);
        width=std::min(width,std::max(1u,spp));
        std::cerr<<"studio_pressure_percent="<<load<<" initial_spp="<<width<<"\n";
    }
    bool boundary() { return recorded++==width; }
    void submitted() {
        pending=recorded-1;
        recorded=1;
        sent=rt::pso::Clock::now();
    }
    void completed() {
        double ms=rt::pso::elapsed(sent);
        const double per=ms/pending;
        // The first fence also covers setup (including AS work), so it is
        // not a representative per-sample observation.
        if(firstAuto) firstAuto=false;
        else if(per>budget) width=std::max(1u,width/2);
        else if(per<.7*budget) width=std::min(12u,width*2);
        std::cerr<<"studio_flow_ms="<<ms<<" submitted="<<pending<<" next="<<width<<"\n";
        pending=0;
    }
};

inline void bounceTimes(const uint64_t* ticks,unsigned count,unsigned depth,double scale,uint64_t mask=~uint64_t(0)) {
    std::cerr<<"studio_stage_bounce_ms=";
    for(unsigned d=0;d<3*depth;++d) {
        double ms=0;
        for(unsigned k=d;k<count;k+=3*depth) ms+=double((ticks[k+1]-ticks[k])&mask)*scale;
        std::cerr<<(d?",":"")<<ms;
    }
    std::cerr<<"\nstudio_bounces_ms=";
    for(unsigned d=0;d<depth;++d) {
        double total=0;
        for(unsigned k=3*d;k+3<=count;k+=3*depth)
            total+=double((ticks[k+3]-ticks[k])&mask)*scale;
        std::cerr<<(d?",":"")<<total;
    }
    std::cerr<<"\n";
}
// Profile only. Preserve the three-stage sums and expose the five
// individual intervals before coalescing them for existing log readers.
inline void queueTimes(const uint64_t* t,unsigned count,unsigned depth,double scale,uint64_t mask=~uint64_t(0)) {
    std::vector<uint64_t> merged(1,0);
    std::cerr<<"studio_queue_bounce_ms=";
    for(unsigned d=0;d<5*depth;++d) {
        double ms=0;
        for(unsigned k=d;k<count;k+=5*depth) ms+=double((t[k+1]-t[k])&mask)*scale;
        std::cerr<<(d?",":"")<<ms;
    }
    std::cerr<<"\n";
    for(unsigned j=0;j<count;j+=5)
        for(unsigned k:{2u,4u,5u}) merged.push_back(t[j+k]);
    merged[0]=t[0];
    bounceTimes(merged.data(),unsigned(merged.size()-1),depth,scale,mask);
}

struct Batches {
    unsigned count=2, next=2;
    rt::pso::Clock::time_point start=rt::pso::Clock::now();
    void complete() {
        double ms=rt::pso::elapsed(start);
        if(ms>100) count=std::max(1u,count/2);
        else if(ms<40) count=std::min(16u,2*count);
        next+=count;
        std::cerr<<"studio_batch_ms="<<ms<<" next="<<count<<"\n";
        start=rt::pso::Clock::now();
    }
};
// Each internal node stores two contiguous children, three float4s each.
// Positive links address nodes (one-based), negative links address lights.
inline bool breadthFirst() {
    const char* mode=std::getenv("RT_STUDIO_LOCAL");
    if(!mode) return false;
    const std::string name(mode);
    return name=="bfs" || name=="top2" || name=="top3";
}
// Preserve child order, leaf IDs and scores. Only internal addresses change.
inline void reorderTree(std::vector<float>& data,size_t base) {
    constexpr size_t stride=24;
    std::vector<float> nodes(data.begin()+base,data.end());
    std::vector<size_t> order{0};
    for(size_t i=0;i<order.size();++i) {
        auto* node=data.data()+base+i*stride;
        std::copy_n(nodes.data()+stride*order[i],stride,node);
        for(int k : {7,19}) if(node[k]>0) {
            order.push_back(size_t(node[k])-1);
            node[k]=float(order.size());
        }
    }
}
inline void buildTree(std::vector<float>& data, unsigned count) {
    if(count<2 || (data.size()+24*(count-1))*sizeof(float)>bytes ||
       std::getenv("RT_STUDIO_LINEAR")) return;
    // A directional source has no finite spatial bound. The analytic
    // sampler also packs shadow flags above the legacy point type.
    for(unsigned i=0;i<count;++i)
        if(data[4+16*i+3]>1.f) return;
    std::vector<unsigned> ids(count);
    std::iota(ids.begin(),ids.end(),0u);
    const size_t base=data.size();
    auto build=[&](auto&& self,unsigned start,unsigned end,unsigned depth)->int {
        if(end-start==1) return -1-int(ids[start]);
        size_t node=data.size();
        data.resize(node+24);
        unsigned axis=0;
        float widest=-1;
        for(unsigned a=0;a<3;++a) {
            auto pos=[&](unsigned i){return data[4+16*i+a];};
            auto bounds=std::minmax_element(ids.begin()+start,ids.begin()+end,
                [&](unsigned i,unsigned j){return pos(i)<pos(j);});
            float width=pos(*bounds.second)-pos(*bounds.first);
            if(width>widest){widest=width;axis=a;}
        }
        std::stable_sort(ids.begin()+start,ids.begin()+end,[&](unsigned i,unsigned j){
            return data[4+16*i+axis]<data[4+16*j+axis];});
        // Separate distant lights before splitting dense local fixtures.
        // Limit the number of skewed splits by using medians on small ranges.
        unsigned mid=start+(end-start)/2;
        if(depth<3 && end-start>=5) {
            float gap=widest*.4f;
            for(unsigned i=start+1;i<end;++i) {
                float d=data[4+16*ids[i]+axis]-data[4+16*ids[i-1]+axis];
                if(d>gap){gap=d;mid=i;}
            }
        }
        for(unsigned side=0;side<2;++side) {
            unsigned lo=side?mid:start, hi=side?end:mid;
            int link=self(self,lo,hi,depth+1);
            float* b=data.data()+node+side*12;
            b[7]=float(link);
            for(unsigned j=lo;j<hi;++j) {
                const float* l=data.data()+4+16*ids[j];
                float normal[3];
                for(unsigned a=0;a<3;++a){
                    unsigned u=(a+1)%3,v=(a+2)%3;
                    normal[a]=l[4+u]*l[8+v]-l[4+v]*l[8+u];
                    b[a]+=l[a]/float(hi-lo);
                }
                float area=std::hypot(normal[0],normal[1],normal[2]);
                float flux=(.25f*l[12]+.55f*l[13]+.20f*l[14])*(l[3]>0?1.f:area);
                b[3]+=std::max(1e-8f,flux);
                b[8]=std::max(b[8],.25f*area+l[15]*l[15]);
                if(link<0 && area>0)
                    for(unsigned a=0;a<3;++a)b[4+a]=normal[a]/area;
            }
            for(unsigned j=lo;j<hi;++j){
                const float* l=data.data()+4+16*ids[j];
                float r2=0;
                for(unsigned a=0;a<3;++a)r2+=(l[a]-b[a])*(l[a]-b[a]);
                b[8]=std::max(b[8],r2);
                // Conservative sphere for arbitrary receiver-facing disks and
                // skew quads. The sampling score in b[8] is not a bound.
                float span=std::abs(l[15]);
                if(l[3]<=0) {
                    span=.5f*(std::hypot(l[4],l[5],l[6])+std::hypot(l[8],l[9],l[10]));
                }
                float extent=std::sqrt(r2)+span;
                b[9]=std::max(b[9],extent*extent);
            }
        }
        return 1+int((node-base)/24);
    };
    build(build,0,count,0);
    if(breadthFirst()) reorderTree(data,base);
    data[3]=std::getenv("RT_STUDIO_SINGLE") ? 2.f : 1.f;
}
inline std::vector<float> read(std::filesystem::path scene) {
    std::ifstream file(scene.replace_extension(".wfl"));
    rt::pso::Options opt{true,std::getenv("RT_STUDIO_SNAPSHOT")};
    rt::pso::Entry lights;
    if(opt.active() && file && std::filesystem::file_size(scene)<=65536) {
        std::string raw((std::istreambuf_iterator<char>(file)),{});
        file.clear(); file.seekg(0);
        lights.add(raw.data(),raw.size());
        lights.word(std::getenv("RT_STUDIO_SINGLE")!=nullptr);
        lights.word(std::getenv("RT_STUDIO_LINEAR")!=nullptr);
        if(breadthFirst()) lights.word(1);
        lights.maxBytes=bytes;
        auto blob=lights.read(opt,"studio-lights-v2");
        if(blob.size()>=20*sizeof(float) && blob.size()%sizeof(float)==0) {
            std::vector<float> cached(blob.size()/sizeof(float));
            std::memcpy(cached.data(),blob.data(),blob.size());
            return cached;
        }
    }
    unsigned count;
    std::vector<float> data(4);
    if(!(file>>count>>data[1]>>data[2]) || count==0 || count>255 ||
       !(data[1]>=0 && data[2]>0))
        throw std::runtime_error("invalid Wavefront studio light/lens header");
    data[0]=float(count);
    data.resize(4+count*16);
    for(size_t i=4;i<data.size();++i)
        if(!(file>>data[i]) || !std::isfinite(data[i]))
            throw std::runtime_error("invalid Wavefront studio light record");
    buildTree(data,count);
    lights.write(data.data(),data.size()*sizeof(float));
    return data;
}
}
