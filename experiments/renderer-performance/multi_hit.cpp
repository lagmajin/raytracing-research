#include "multi_hit.hpp"

int main(int argc,char** argv) {
    if(argc!=2) return 2;
    Scene shells;
    for(double radius:{2.,1.,1.}) {
        Primitive p{};
        p.shape=Shape::Sphere;
        p.radius=radius;
        shells.primitives.push_back(p);
    }
    shells.materials.resize(1);
    shells.build();
    Events hits;
    size_t passes=0;
    Ray ray{{0,0,-3},{0,0,1}};
    query<2>(shells,ray,hits,passes);
    if(hits!=Events{{1,0},{2,1},{2,2},{4,1},{4,2},{5,0}}) throw std::runtime_error("tie");
    Scene s;
    s.load(argv[1]);
    s.build();
    auto cam=makeCameraFrame(s);
    std::vector<Ray> rays;
    for(int y=0;y<s.height;++y) for(int x=0;x<s.width;++x)
        rays.push_back(cameraRay(cam,x+.5,y+.5));
    std::vector<Events> ref(rays.size());
    size_t total=0;
    for(size_t i=0;i<rays.size();++i) {
        query<1>(s,rays[i],ref[i],passes);
        total+=ref[i].size();
    }
    std::cout<<"rays "<<rays.size()<<" events "<<total<<"\n";
    auto run=[&](auto fn,int k,int rep) {
        passes=0;
        using Clock=std::chrono::steady_clock;
        auto start=Clock::now();
        for(size_t i=0;i<rays.size();++i) {
            fn(s,rays[i],hits,passes);
            if(hits!=ref[i]) throw std::runtime_error("ordered event mismatch "+std::to_string(i));
        }
        std::cout<<rep<<" "<<k<<" "<<passes<<" "
                 <<std::chrono::duration<double,std::milli>(Clock::now()-start).count()<<std::endl;
    };
    for(int i=0;i<10;++i) {
        if(i%2) { run(query<16>,16,i); run(query<8>,8,i); run(query<4>,4,i); run(query<1>,1,i); }
        else { run(query<1>,1,i); run(query<4>,4,i); run(query<8>,8,i); run(query<16>,16,i); }
    }
}
