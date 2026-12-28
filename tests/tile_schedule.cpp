// Standalone C++17 stress test. No scene input required.
#include "../include/frame_workers.hpp"
#include "../include/tile_schedule.hpp"
#include "../include/worker_placement.hpp"
#include <iostream>
#include <stdexcept>

int main() {
    unsigned passes=0;
    for(int workers : {1,2,8,16}) {
        WorkerPlacement placement(workers);
#if defined(_WIN64)
        if(!placement.masks.empty()) {
            uint64_t used=0;
            for(auto mask:placement.masks) {
                if(!mask || (mask&(mask-1)) || (mask&used))
                    throw std::runtime_error("invalid or repeated CPU mask");
                used|=mask;
                GROUP_AFFINITY before{},after{};
                if(!GetThreadGroupAffinity(GetCurrentThread(),&before))
                    throw std::runtime_error("cannot get initial affinity");
                {
                    WorkerPin pin(mask);
                    if(!GetThreadGroupAffinity(GetCurrentThread(),&after) || after.Mask!=mask)
                        throw std::runtime_error("pin mismatch");
                }
                if(!GetThreadGroupAffinity(GetCurrentThread(),&after) || after.Mask!=before.Mask)
                    throw std::runtime_error("affinity not restored");
            }
        }
#endif
        for(int policy=0;policy<15;++policy) {
            int chunk=policy==8 ? 0 : policy==9 ? 4 : 1;
            for(int count : {1,7,257}) {
                const int height=16, rows=count*height-7;
                TileSchedule schedule(count,height,1,rows,workers,chunk,
                                      policy<8 && (policy&1),policy<8 && (policy&2),policy<8 && (policy&4));
                if(policy>=13) {
                    schedule.configure(policy==14,{},1,[](uint64_t) {return 2u;});
                } else if(policy>=10) {
                    std::vector<unsigned> weights;
                    if(policy!=11) for(int w=0;w<workers;w++) weights.push_back(w%2 ? 1u : 2u);
                    schedule.configure(policy!=10,weights);
                }
                std::vector<std::atomic<int>> seen(rows);
                rt::FrameWorkers pool(workers,[&](int w) {
                    for(auto job=schedule.next(w);job.task<count;job=schedule.next(w)) {
                        if(job.task<0 || job.first<0 || job.limit>height || job.first>=job.limit)
                            throw std::runtime_error("invalid range");
                        for(int r=job.first;r<std::min(job.limit,schedule.limit(job.task));++r)
                            if(seen[job.task*height+r].fetch_add(1)!=0)
                                throw std::runtime_error("duplicate row");
                        if((job.task+w)%5==0) std::this_thread::yield();
                        schedule.complete(w,job.task);
                    }
                });
                for(int i=0;i<20;i++) {
                    for(auto& cell:seen) cell.store(0);
                    schedule.begin();
                    pool.draw();
                    schedule.finish();
                    if(schedule.fastTiles>unsigned(count) || schedule.stolenTiles>unsigned(count))
                        throw std::runtime_error("invalid schedule counters");
                    for(auto& cell:seen)
                        if(cell.load()!=1) throw std::runtime_error("missing row");
                    ++passes;
                }
            }
        }
    }
    std::cout<<passes<<" scheduler passes OK\n";
}
