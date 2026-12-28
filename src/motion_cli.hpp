#pragma once
#include "bvh_refit.hpp"
#include <atomic>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <memory>
#include <sstream>
#include <stdexcept>

namespace rt::motion {

struct Span { uint32_t first,count; Vec delta; size_t anchor=0; };
using Frame=std::vector<Span>;

// Byte flags avoid sharing a packed word between workers on neighboring pixels.
struct SampleRecord {
    uint64_t movingMask=0;
    std::unique_ptr<Vec[]> fixed;
    size_t save(const Vec* values,int spp,uint64_t mask) {
        movingMask=mask;
        size_t count=0;
        for(int k=0;k<spp;++k) count+=!(mask&(uint64_t(1)<<k));
        if(!count) return 0;
        fixed=std::make_unique<Vec[]>(count);
        size_t j=0;
        for(int k=0;k<spp;++k)
            if(!(mask&(uint64_t(1)<<k))) fixed[j++]=values[k];
        return count;
    }
};
struct PixelReuse {
    const uint32_t* watch=nullptr;
    std::vector<uint8_t> active;
    std::vector<SampleRecord> samples;
    // Fixed-size admission table. Missing records always retrace all samples.
    std::vector<uint32_t> slots;
    std::atomic<size_t> next{0};
    SampleRecord* lookup(size_t i) {
        if(samples.empty()) return nullptr;
        if(slots.empty()) return &samples[i];
        return slots[i] ? &samples[slots[i]-1] : nullptr;
    }
    size_t admit(size_t i,const Vec* values,int spp,uint64_t mask) {
        if(slots.empty()) return samples[i].save(values,spp,mask);
        if(mask==(~uint64_t(0)>>(64-spp))) return 0;
        const auto slot=next.fetch_add(1,std::memory_order_relaxed);
        if(slot>=samples.size()) return 0;
        slots[i]=uint32_t(slot+1);
        return samples[slot].save(values,spp,mask);
    }
    std::vector<size_t> storedByWorker;
    size_t bytes() const {
        size_t size=slots.capacity()*sizeof(uint32_t)+active.capacity()+samples.capacity()*sizeof(SampleRecord)+storedByWorker.capacity()*sizeof(size_t);
        for(auto n:storedByWorker) size+=n*sizeof(Vec);
        return size;
    }
};

inline MotionPolicy parsePolicy(const std::string& name) {
    if(name=="rebuild") return MotionPolicy::Rebuild;
    if(name=="full") return MotionPolicy::Full;
    if(name=="refit") return MotionPolicy::Sparse;
    if(name=="auto") return MotionPolicy::Adaptive;
    if(name=="sweep" || name=="reuse" || name=="samples" || name=="bounded") return MotionPolicy::Swept;
    throw std::runtime_error("--motion expects a path and rebuild, full, refit, auto, sweep, reuse, samples or bounded");
}

// One frame per nonempty line. Keep the initial origins of the union of the
// requested spans, so a short local animation doesn't require an O(scene) copy.
inline std::vector<Frame> readFrames(const Scene& scene,const std::string& path,std::vector<Vec>& original) {
    std::ifstream input(path);
    if(!input) throw std::runtime_error("cannot read motion file: "+path);
    std::vector<Frame> frames;
    std::string line;
    for(size_t number=1;std::getline(input,line);++number) {
        std::istringstream row(line.substr(0,line.find('#')));
        row>>std::ws;
        if(row.eof()) continue;
        auto invalid=[&]() { throw std::runtime_error("invalid motion at line "+std::to_string(number)); };
        Frame frame;
        if(row.peek()=='h') {
            std::string name,extra;
            if(!(row>>name) || name!="hold" || row>>extra) invalid();
        } else {
            uint32_t end=0;
            while(!row.eof()) {
                int64_t first,count;
                Vec d;
                if(!(row>>first>>count>>d.x>>d.y>>d.z) || first<end || count<1 ||
                   uint64_t(first)>=scene.primitives.size() || uint64_t(count)>scene.primitives.size()-uint64_t(first) ||
                   !std::isfinite(d.x) || !std::isfinite(d.y) || !std::isfinite(d.z)) invalid();
                frame.push_back({uint32_t(first),uint32_t(count),d});
                end=uint32_t(first+count);
                row>>std::ws;
            }
        }
        frames.push_back(std::move(frame));
    }
    if(!input.eof() || frames.empty()) throw std::runtime_error("empty or incomplete motion file");
    std::vector<Span*> spans;
    for(auto& frame:frames) for(auto& span:frame) spans.push_back(&span);
    std::sort(spans.begin(),spans.end(),[](const auto* a,const auto* b) { return a->first<b->first; });
    uint32_t end=0;
    for(auto* s:spans) {
        end=std::max(end,s->first);
        s->anchor=original.size()-(end-s->first);
        for(;end<s->first+s->count;++end) original.push_back(scene.primitives[end].p);
    }
    return frames;
}

inline std::vector<MotionRange> rangesFor(const std::vector<Frame>& frames,const std::vector<Vec>& origins) {
    std::vector<MotionRange> ranges(origins.size());
    for(size_t j=0;j<origins.size();++j) ranges[j].origins.add(origins[j]);
    for(const auto& frame:frames) for(const auto& span:frame)
        for(uint32_t j=0;j<span.count;++j) {
            auto& r=ranges[span.anchor+j];
            r.primitive=span.first+j;
            Vec p=origins[span.anchor+j]+span.delta;
            if(!std::isfinite(p.x) || !std::isfinite(p.y) || !std::isfinite(p.z))
                throw std::runtime_error("non-finite swept position");
            r.origins.add(p);
        }
    ranges.erase(std::remove_if(ranges.begin(),ranges.end(),[](const MotionRange& r) {
        auto d=r.origins.hi-r.origins.lo;
        return d.x==0 && d.y==0 && d.z==0;
    }),ranges.end());
    return ranges;
}

template<class Draw>
void render(Scene& scene,const std::string& prefix,const std::string& path,const std::string& name,
            double buildMs,Draw draw,Stats& stats,const std::vector<Vec>& pixels,PixelReuse& cache,
            int workers,int spp,uint64_t& seed,bool reseed) {
    using Clock=std::chrono::steady_clock;
    auto ms=[](auto a,auto b) { return std::chrono::duration<double,std::milli>(b-a).count(); };
    auto policy=parsePolicy(name);
    auto start=Clock::now();
    std::vector<Vec> origins;
    auto frames=readFrames(scene,path,origins);
    auto parsed=Clock::now();
    auto ranges=policy==MotionPolicy::Swept ? rangesFor(frames,origins) : std::vector<MotionRange>{};
    const size_t envelopeScratch=ranges.size()*sizeof(Box);
    BvhMotion motion(scene,policy,1.25,std::move(ranges));
    if(!reseed && (name=="reuse" || name=="samples" || name=="bounded")) {
        cache.watch=motion.movingPrimitives();
        cache.active.assign(pixels.size(),1);
        if(name=="samples" || name=="bounded") {
            if(name=="bounded") {
                cache.slots.resize(pixels.size());
                cache.samples.resize(std::min<size_t>(UINT32_MAX,1+(pixels.size()-1)/16));
            } else cache.samples.resize(pixels.size());
            cache.storedByWorker.resize(workers);
        }
    }
    auto indexed=Clock::now();
    auto parent=std::filesystem::path(prefix).parent_path();
    if(!parent.empty()) std::filesystem::create_directories(parent);
    std::ostringstream report;
    report<<std::setprecision(10)<<"{\"policy\":\""<<name<<"\",\"initial_build_ms\":"<<buildMs
          <<",\"prepare_ms\":"<<ms(start,parsed)<<",\"index_ms\":"<<ms(parsed,indexed)
          <<",\"envelope_scratch_bytes\":"<<envelopeScratch<<",\"reseed\":"<<(reseed?"true":"false")
          <<",\"original_bytes\":"<<origins.capacity()*sizeof(Vec)<<",\"frames\":[";
    std::vector<Placement> moves;
    size_t active=pixels.size();
    for(size_t i=0;i<frames.size();++i) {
        auto a=Clock::now();
        moves.clear();
        for(const auto& span:frames[i]) {
            for(uint32_t j=0;j<span.count;++j)
                moves.push_back({span.first+j,origins[span.anchor+j]+span.delta});
        }
        auto b=Clock::now();
        auto edit=motion.apply(moves);
        auto c=Clock::now();
        if(i && reseed) ++seed;
        const bool held=i && !edit.changed && !cache.active.empty();
        if(held) stats={};
        else draw();
        const size_t reused=held ? pixels.size() : pixels.size()-active;
        // With a fixed tree, a path that never tests a movable primitive
        // cannot acquire such a test later. Only the first frame records.
        if(cache.watch) {
            active=size_t(std::count(cache.active.begin(),cache.active.end(),uint8_t(1)));
            cache.watch=nullptr;
        }
        auto d=Clock::now();
        std::ostringstream file;
        file<<prefix<<"."<<std::setfill('0')<<std::setw(4)<<i<<".pfm";
        writePfm(file.str(),scene.width,scene.height,pixels);
        auto e=Clock::now();
        report<<(i?",":"")<<"\n{\"frame\":"<<i<<",\"changed\":"<<edit.changed
              <<",\"visited\":"<<edit.visited<<",\"nodes\":"<<scene.compactNodes.size()
              <<",\"leaf_bounds\":"<<edit.leafBounds<<",\"primitive_bounds\":"<<edit.primitiveBounds
              <<",\"rewritten\":"<<edit.rewritten<<",\"packet_updates\":"<<edit.packets
              <<",\"full_pass\":"<<(edit.fullPass?"true":"false")
              <<",\"area_ratio\":"<<edit.areaRatio<<",\"rebuilt\":"<<(edit.rebuilt?"true":"false")
              <<",\"interval_supported\":"<<(scene.intervalBounds?"true":"false")
              <<",\"index_bytes\":"<<motion.indexBytes()<<",\"edits_bytes\":"<<moves.capacity()*sizeof(Placement)
              <<",\"reused_samples\":"<<(uint64_t(pixels.size())*spp-stats.primary)
              <<",\"reused_pixels\":"<<reused<<",\"active_pixels\":"<<active
              <<",\"primary\":"<<stats.primary<<",\"bounce\":"<<stats.bounce<<",\"shadow\":"<<stats.shadow
              <<",\"node_visits\":"<<stats.packedVisits<<",\"primitive_tests\":"<<stats.primitiveTests
              <<",\"expand_ms\":"<<ms(a,b)<<",\"update_ms\":"<<ms(b,c)<<",\"draw_ms\":"<<ms(c,d)
              <<",\"write_ms\":"<<ms(d,e)<<"}";
    }
    std::ofstream output(prefix+".json");
    if(!(output<<report.str()<<"\n],\"cache_bytes\":"<<cache.bytes()
              <<",\"bypassed_pixels\":"<<(cache.next.load()>cache.samples.size()?cache.next.load()-cache.samples.size():0)<<"}\n")) throw std::runtime_error("cannot write motion report");
}
} // namespace rt::motion
