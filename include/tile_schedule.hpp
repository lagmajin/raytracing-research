#pragma once
#include <algorithm>
#include <atomic>
#include <chrono>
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
    struct alignas(64) Worker {
        unsigned index=0, end=0;
        int owner=-1, scan=0;
        unsigned helped=0;
        Clock::time_point start;
    };
    std::vector<Worker> local;
public:
    struct Range { int task, first, limit; };
    unsigned assistedRows=0;
    TileSchedule(int n,int h,int columns,int rows,int workers,int batch,bool shrink,bool help,bool predict)
        : state(help||predict ? new Tile[n] : nullptr), order(predict?n:0),
          count(n),height(h),lastStart(n-columns),lastHeight((rows-1)%h+1),threads(workers),chunk(batch),dynamic(shrink),
          assist(help),history(predict),local(workers) {
        std::iota(order.begin(),order.end(),0);
        if(dynamic && history) blocks.reserve((n+7)/8);
    }
    void begin() {
        head.store(0,std::memory_order_relaxed);
        for(int w=0;w<threads;w++) {
            local[w]={};
            if(!chunk) local[w].index=w;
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
        if(chunk && threads>1 && a.index==a.end) {
            unsigned batch=chunk;
            if(dynamic) {
                // Shrink toward single tiles for the last four waves.
                unsigned seen=head.load(std::memory_order_relaxed);
                unsigned left=seen<unsigned(count) ? unsigned(count)-seen : 0u;
                batch=std::clamp(left/(4u*threads),1u,8u);
            }
            a.index=head.fetch_add(batch,std::memory_order_relaxed);
            a.end=a.index+batch;
        }
        if(a.index<unsigned(count)) {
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
        assistedRows=0;
        for(auto& a:local) assistedRows+=a.helped;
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
