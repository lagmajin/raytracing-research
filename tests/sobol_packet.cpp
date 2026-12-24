#include "rt.hpp"
#include "camera2d.h"
#include <cstdio>

int main() {
    if(!rt::Scene::hasAvx2()) return 0;
    rt::PathSobolCache cache;
    for(uint32_t key : {0u,42u,0xffffffffu}) {
        for(uint32_t sample=0;sample<256;++sample) {
            for(unsigned dim=0;dim<28;++dim) {
                if(cache.get(sample,dim,key)!=camera2d::pathSobol(sample,dim,key)) {
                    std::fprintf(stderr,"Sobol mismatch at sample %u dimension %u\n",sample,dim);
                    return 1;
                }
            }
        }
        // Block and key changes must invalidate the cache.
        if(cache.get(3,7,key)!=camera2d::pathSobol(3,7,key)) return 2;
    }
}
