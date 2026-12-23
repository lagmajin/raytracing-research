#include "frame_workers.hpp"
#include <stdexcept>

int main() {
    for(int count:{1,2,7}) {
        std::vector<int> calls(count);
        int fail=-1;
        rt::FrameWorkers pool(count,[&](int id) {
            ++calls.at(id);
            if(id==fail) throw std::runtime_error("worker failure");
        });
        for(int frame=0;frame<200;frame++) {
            fail=frame==80 ? 0 : frame==123 ? count-1 : -1;
            bool caught=false;
            try { pool.draw(); }
            catch(const std::runtime_error&) { caught=true; }
            if(caught!=(fail>=0)) return 1;
            for(int n:calls) if(n!=frame+1) return 2;
        }
    }
}
