#pragma once
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <memory>
#include <numeric>
#include <vector>

// Lifetime: one fixed scene. begin/finish run outside FrameWorkers::draw.
// A task is a tile or a disjoint range of complete rows within one tile.
class TileSchedule {
    using Clock = std::chrono::steady_clock;
    struct alignas(64) Tile {
        std::atomic<int> next{0};
        std::atomic<long long> ns{0};
        double prediction=0;
    };
    std::unique_ptr<Tile[]> state;
    std::vector<int> order;
    struct Block { double cost; int first; };
    std::vector<Block> blocks;
    const int count, height, lastStart, lastHeight, threads, chunk;
    const bool dynamic, assist, history;
    std::atomic<unsigned> head{0};
    // Private prefix belongs exclusively to the worker. Public tails
    // are immutable ranges except for the monotone shared read cursor.
    struct alignas(64) PublicRange {
        std::atomic<unsigned> first{0};
        unsigned end=0;
    };
    std::unique_ptr<PublicRange[]> queues;
    std::vector<unsigned> weights;
    unsigned totalWeight=0;
    uint64_t fastMask=0;
    unsigned (*currentWeight)(uint64_t)=nullptr;
    struct alignas(64) Worker {
        unsigned index=0, end=0;
        int owner=-1, scan=0;
        unsigned helped=0, victim=0, stolen=0, claims=0, tiles=0, fastClaims=0;
        Clock::time_point start;
    };
    std::vector<Worker> local;
public:
    struct Range { int task, first, limit; };
    unsigned assistedRows=0, queueClaims=0, stolenTiles=0, fastTiles=0;
    void configure(bool split,const std::vector<unsigned>& capacity,
                   uint64_t mask=0,unsigned (*weight)(uint64_t)=nullptr) {
        fastMask=mask;
        currentWeight=mask ? weight : nullptr;
        weights=capacity;
        totalWeight=std::accumulate(weights.begin(),weights.end(),0u);
        if(split) queues=std::make_unique<PublicRange[]>(threads);
    }
    TileSchedule(int n,int h,int columns,int rows,int workers,int batch,bool shrink,bool help,bool predict)
        : state(help||predict ? new Tile[n] : nullptr), order(predict?n:0),
          count(n),height(h),lastStart(n-columns),lastHeight((rows-1)%h+1),threads(workers),chunk(batch),dynamic(shrink),
          assist(help),history(predict),local(workers) {
        std::iota(order.begin(),order.end(),0);
        if(dynamic && history) blocks.reserve((n+7)/8);
    }
    void begin() {
        head.store(0,std::memory_order_relaxed);
        unsigned cumulative=0;
        for(int w=0;w<threads;w++) {
            local[w]={};
            if(!chunk) local[w].index=w;
            if(queues) {
                auto boundary=[&] {
                    return unsigned(uint64_t(count)*cumulative/(weights.empty()?threads:totalWeight));
                };
                auto& a=local[w];
                a.index=boundary();
                cumulative+=weights.empty()?1u:weights[w];
                queues[w].end=boundary();
                a.end=a.index+(queues[w].end-a.index)/4;
                queues[w].first.store(a.end,std::memory_order_relaxed);
            }
        }
        if(state) for(int t=0;t<count;t++) {
            state[t].next.store(height,std::memory_order_relaxed);
            state[t].ns.store(0,std::memory_order_relaxed);
        }
    }
    int limit(int id) const { return id>=lastStart ? lastHeight : height; }
    Range next(int w) {
        auto& a=local[w];
        auto issue=[&](int id,int first,int limit) {
            if(history) a.start=Clock::now();
            return Range{id,first,limit};
        };
        if(assist && a.owner>=0) {
            int row=state[a.owner].next.fetch_add(2,std::memory_order_relaxed);
            if(row<limit(a.owner)) return issue(a.owner,row,std::min(row+2,limit(a.owner)));
            a.owner=-1;
        }
        if(queues && a.index==a.end) {
            // Owner first, then steal blocks. An exhausted queue cannot
            // refill until the next frame, so a single scan suffices.
            while(a.victim<unsigned(threads)) {
                unsigned source=(unsigned(w)+a.victim)%unsigned(threads);
                auto& q=queues[source];
                unsigned first=q.first.load(std::memory_order_relaxed);
                if(first>=q.end) { ++a.victim; continue; }
                unsigned sampled=currentWeight ? currentWeight(fastMask) : 0u;
                unsigned batch=sampled ? 2u*sampled : weights.empty()?4u:2u*weights[w];
                if(q.end-first<batch*2) batch=1;
                first=q.first.fetch_add(batch,std::memory_order_relaxed);
                ++a.claims;
                if(first>=q.end) { ++a.victim; continue; }
                a.index=first;
                a.end=std::min(q.end,first+batch);
                if(sampled==2u) a.fastClaims+=a.end-first;
                if(source!=unsigned(w)) a.stolen+=a.end-first;
                break;
            }
            if(a.index==a.end) a.index=count;
        } else if(!queues && chunk && threads>1 && a.index==a.end) {
            unsigned sampled=currentWeight ? currentWeight(fastMask) : 0u;
            unsigned batch=sampled ? 2u*sampled : weights.empty()?unsigned(chunk):2u*weights[w];
            if(dynamic) {
                // Shrink toward single tiles for the last four waves.
                unsigned seen=head.load(std::memory_order_relaxed);
                unsigned left=seen<unsigned(count) ? unsigned(count)-seen : 0u;
                batch=std::clamp(left/(4u*threads),1u,8u);
            }
            ++a.claims;
            a.index=head.fetch_add(batch,std::memory_order_relaxed);
            a.end=a.index+batch;
            if(sampled==2u && a.index<unsigned(count))
                a.fastClaims+=std::min(a.end,unsigned(count))-a.index;
        }
        if(a.index<unsigned(count)) {
            ++a.tiles;
            int id=history ? order[a.index] : int(a.index);
            a.index+=chunk ? 1u : unsigned(threads);
            // When batching, keep complete tiles private until the tail.
            // There cannot be helpers while the main queue is full.
            if(!assist || (dynamic && a.index+4u*threads<unsigned(count)))
                return issue(id,0,limit(id));
            a.owner=id;
            state[id].next.store(2,std::memory_order_relaxed);
            return issue(id,0,std::min(2,limit(id)));
        }
        // No more unclaimed tiles. Assist a published owner without
        // touching its accumulator or splitting a pixel's sample loop.
        if(assist) while(a.scan<count) {
            int id=(count-1-a.scan+w)%count;
            int row=state[id].next.load(std::memory_order_relaxed);
            if(row>=limit(id)) { ++a.scan; continue; }
            if(state[id].next.compare_exchange_weak(row,row+2,std::memory_order_relaxed)) {
                a.helped+=std::min(2,limit(id)-row);
                return issue(id,row,std::min(row+2,limit(id)));
            }
        }
        return {count,0,0};
    }
    void complete(int w,int id) {
        if(history) state[id].ns.fetch_add(
            std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now()-local[w].start).count(),
            std::memory_order_relaxed);
    }
    void finish() {
        assistedRows=queueClaims=stolenTiles=fastTiles=0;
        for(int w=0;w<threads;++w) {
            const auto& a=local[w];
            assistedRows+=a.helped;
            queueClaims+=a.claims;
            stolenTiles+=a.stolen;
            fastTiles+=a.fastClaims;
            if(!weights.empty() && weights[w]>1) fastTiles+=a.tiles;
        }
        if(!history) return;
        for(int i=0;i<count;i++) {
            auto& t=state[i];
            double measured=double(t.ns.load(std::memory_order_relaxed));
            t.prediction=t.prediction ? .7*t.prediction+.3*measured : measured;
        }
        if(dynamic) {
            // Heavy blocks first, preserving consecutive tiles within a block.
            blocks.clear();
            for(int i=0;i<count;i+=8) {
                double sum=0;
                for(int j=i;j<std::min(i+8,count);++j) sum+=state[j].prediction;
                blocks.push_back({sum,i});
            }
            std::sort(blocks.begin(),blocks.end(),[](Block a,Block b) {
                return a.cost==b.cost ? a.first<b.first : a.cost>b.cost;
            });
            auto dest=order.begin();
            for(auto b:blocks)
                for(int j=b.first;j<std::min(b.first+8,count);++j) *dest++=j;
            return;
        }
        std::sort(order.begin(),order.end(),[&](int a,int b) {
            double x=state[a].prediction,y=state[b].prediction;
            return x==y ? a<b : x>y;
        });
    }
};
