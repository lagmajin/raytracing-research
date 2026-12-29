// Standalone C++17 test. Leave RT_STUDIO_LINEAR unset.
#include "wave_studio.hpp"
#include <cassert>
#include <iostream>

int main() {
    for(unsigned count=1;count<=255;++count) {
        std::vector<float> data(4+16*count);
        for(unsigned i=0;i<count;++i) {
            float* light=data.data()+4+16*i;
            light[0]=i<3 ? 0.f : float(i*i);
            light[3]=float(i%2);
            light[4]=light[9]=1.f;
            light[12]=1.f;
        }
        auto base=data.size();
        wave_studio::buildTree(data,count);
        assert(data.size()*sizeof(float)<=wave_studio::bytes);
        if(count<2 || count>102) {
            assert(data[3]==0 && data.size()==base);
            continue;
        }
        assert(data[3]==1 && data.size()==base+24*(count-1));
        std::vector<unsigned> visits(count);
        auto walk=[&](auto&& self,int link,int depth)->void {
            assert(depth<=10 && link);
            if(link<0) {
                assert(unsigned(-link)<=count);
                ++visits[-link-1];
                return;
            }
            assert(unsigned(link)<count);
            for(int j=0;j<2;++j) {
                auto b=base+24*(link-1)+12*j;
                assert(data[b+3]>0 && data[b+8]>=0);
                self(self,int(data[b+7]),depth+1);
            }
        };
        walk(walk,1,0);
        for(auto v:visits) assert(v==1);
    }
    std::cout<<"Studio tree coverage and fallback OK\n";
}
