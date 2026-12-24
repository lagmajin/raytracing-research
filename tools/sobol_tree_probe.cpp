// Compare direct pathSobol with per-key prefix-tree reuse.
#include "camera2d.h"
#include <chrono>
#include <cstdio>
#include <cstdint>
#include <vector>
#include <cstring>

struct Tree {
    uint32_t y[512];
    unsigned char ready[512];
    uint32_t salt;
    explicit Tree(uint32_t s):salt(s) { std::memset(ready,0,sizeof(ready)); y[1]=0; ready[1]=1; }
    uint32_t prefix(unsigned node) {
        if(ready[node]) return y[node];
        unsigned parent=node>>1;
        uint32_t p=prefix(parent);
        y[node]=(p<<1)|((node&1u)^(camera2d::cameraHash(salt^parent)>>31));
        ready[node]=1;
        return y[node];
    }
    uint32_t value(unsigned high) {
        unsigned node=256+high;
        return (prefix(node)<<15)|(camera2d::cameraHash(salt^node)&32767u);
    }
    void full() {
        for(unsigned node=2;node<512;node++) {
            unsigned parent=node>>1;
            y[node]=(y[parent]<<1)|((node&1u)^(camera2d::cameraHash(salt^parent)>>31));
            ready[node]=1;
        }
    }
};

constexpr int pixels=128, dimensions=28;
static void generate(std::vector<uint32_t>& out,int samples,int mode) {
    size_t pos=0;
    for(unsigned p=0;p<pixels;p++) {
        uint32_t key=camera2d::cameraHash(p^camera2d::cameraHash(42));
        for(unsigned d=0;d<dimensions;d++) {
            if(mode==0) {
                for(int s=0;s<samples;s++) out[pos++]=camera2d::pathSobol(s,d,key);
                continue;
            }
            uint32_t salt=camera2d::cameraHash(key^camera2d::cameraHash(d+73u));
            Tree tree(salt);
            if(mode==2) tree.full();
            unsigned high=0;
            for(int s=0;s<samples;s++) {
                out[pos++]=tree.value(high);
                unsigned v=unsigned(s+1), bit=0;
                while((v&1u)==0) { v>>=1; ++bit; }
                if(bit<8) high^=camera2d::directions[d][bit]>>24;
            }
        }
    }
}
int main() {
    using Clock=std::chrono::steady_clock;
    std::printf("[");
    for(int n=8;n<=256;n*=2) {
        std::vector<uint32_t> a(pixels*dimensions*n),b(a.size());
        generate(a,n,0);
        for(int mode=1;mode<=2;mode++) {
            generate(b,n,mode);
            if(a!=b) { std::fprintf(stderr,"mismatch n=%d mode=%d\n",n,mode); return 1; }
        }
        std::printf("%s{\"samples\":%d,\"rounds\":[",n==8?"":",",n);
        for(int r=0;r<7;r++) {
            double ms[3]{};
            for(int j=0;j<3;j++) {
                int mode=(j+r)%3;
                auto t=Clock::now(); generate(b,n,mode);
                ms[mode]=std::chrono::duration<double,std::milli>(Clock::now()-t).count();
            }
            if(a!=b) return 2;
            std::printf("%s[%.6f,%.6f,%.6f]",r?",":"",ms[0],ms[1],ms[2]);
        }
        std::printf("]}");
    }
    std::puts("]");
}
