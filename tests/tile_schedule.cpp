// Standalone C++17 stress test. No scene input required.
#include "../include/frame_workers.hpp"
#include "../include/tile_schedule.hpp"
#include <iostream>
#include <stdexcept>

int main() {
    unsigned passes=0;
    for(int workers : {1,2,8,16}) {
        for(int policy=0;policy<10;++policy) {
            int chunk=policy==8 ? 0 : policy==9 ? 4 : 1;
            for(int count : {1,7,257}) {
                const int height=16, rows=count*height-7;
                TileSchedule schedule(count,height,1,rows,workers,chunk,
                                      policy<8 && (policy&1),policy&2,policy&4);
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
                    for(auto& cell:seen)
                        if(cell.load()!=1) throw std::runtime_error("missing row");
                    ++passes;
                }
            }
        }
    }
    std::cout<<passes<<" scheduler passes OK\n";
}
