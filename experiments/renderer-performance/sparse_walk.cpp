// Issue 90: exact empty skipping for axis-aligned rays through a voxel grid.
// Each occupied block begins a possible entry query. Adjacent blocks can walk.
#include <array>
#include <cmath>
#include <iostream>
#include <stdexcept>
#include <vector>

int main() {
    constexpr int n=128, size=8, side=n/size;
    for(int mode=0; mode<4; ++mode) {
        std::vector<float> density(n*n*n);
        std::array<bool, side*side*side> active{};
        auto block=[=](int x,int y,int z){return (z/size*side+y/size)*side+x/size;};
        for(int z=0;z<n;++z) for(int y=0;y<n;++y) for(int x=0;x<n;++x) {
            int r=(x-64)*(x-64)+(y-64)*(y-64)+(z-64)*(z-64);
            bool occupied=mode==1 ? (r<42*42 && r>28*28) :
                          mode==2 ? ((x/size)%2==0) : mode==3;
            if(occupied) {
                density[(z*n+y)*n+x]=0.001f*(1+(x+y+z)%37);
                active[block(x,y,z)]=true;
            }
        }
        int tested=0, entries=0, visits=0;
        for(int z=0;z<n;++z) for(int y=0;y<n;++y) for(int sign:{-1,1}) {
            double ref=0, tau=0;
            const float* row=density.data()+(z*n+y)*n;
            auto at=[=](int i){return sign==1 ? i : n-1-i;};
            for(int i=0;i<n;++i) ref+=row[at(i)];
            bool walking=false;
            for(int i=0;i<n;i+=size) {
                bool hit=active[block(at(i),y,z)];
                if(hit) {
                    ++visits;
                    entries+=!walking;
                    for(int j=0;j<size;++j) tau+=row[at(i+j)];
                    tested+=size;
                }
                walking=hit;
            }
            if(tau!=ref || std::exp(-ref)!=std::exp(-tau))
                throw std::runtime_error("optical depth mismatch");
        }
        std::cout<<"mode="<<mode<<" dense="<<2*n*n*n<<" tested="<<tested
                 <<" occupied="<<visits<<" runs="<<entries<<'\n';
    }
}
