#include "../src/dxr_geometry.hpp"

#include <iostream>

using namespace rt;

static void require(bool ok,const char* reason) {
    if(!ok) throw std::runtime_error(reason);
}

static void checkIndexing(DxrFaces& faces,bool shortIndices) {
    auto original=faces.positions;
    faces.indexVertices();
    if(original.empty()) {
        require(faces.indexBytes()==0,"empty buffer");
        return;
    }
    require(shortIndices==faces.indices32.empty(),"wrong index width");
    auto count=original.size()/3;
    require(faces.indexBytes()==count*(shortIndices?2:4),"wrong index count");
    for(size_t i=0;i<count;++i) {
        uint32_t index=shortIndices ? faces.indices16[i] : faces.indices32[i];
        require(index<faces.positions.size()/3,"index out of range");
        require(!std::memcmp(original.data()+3*i,faces.positions.data()+3*index,3*sizeof(float)),
                "vertex bit pattern changed");
    }
}

static void verify(const std::vector<Primitive>& primitives) {
    DxrFaces original(primitives,false),compact(primitives,true);
    std::vector<unsigned> owners;
    for(const Primitive& p:primitives) {
        if(p.shape==Shape::Sphere) continue;
        uint32_t old=original.append(p);
        uint32_t now=compact.append(p);
        if(owners.empty()) owners.resize(compact.pairs+compact.singles,UINT32_MAX);
        require(now<owners.size() && owners[now]==UINT32_MAX,"ambiguous face ID");
        owners[now]=old;
    }
    require(original.triangles()==compact.triangles()+compact.singles,"excess or missing slots");
    require(compact.instanceId==(compact.singles ? compact.pairs+2 : 0),"instance ID");
    for(uint32_t i=0;i<compact.triangles();++i) {
        // Emulate the shader's slot conversion then verify all positions
        // against the old data for the corresponding original face.
        uint32_t id=compact.instanceId;
        uint32_t slot=id<2 ? i : i+(i-std::min(i,2*(id-2)));
        require(slot/2<owners.size(),"face out of range");
        require(slot/2<compact.pairs || !(slot&1),"incorrect triangle barycentrics");
        size_t oldTriangle=2*owners[slot/2]+(slot&1);
        require(!std::memcmp(&compact.positions[9*i],&original.positions[9*oldTriangle],9*sizeof(float)),
                "hardware triangle changed");
    }
    checkIndexing(original,true);
    checkIndexing(compact,true);
}

int main() try {
    Primitive quad{Shape::Quad,0,{0,0,0},{1,0,0},{0,1,0}};
    Primitive a{Shape::Triangle,1,{3,4,5},{1,0,0},{0,1,0}};
    Primitive b{Shape::Triangle,2,{4,5,5},{-1,0,0},{0,-1,0}};
    Primitive s{Shape::Sphere,3,{1,2,4},{},{},.25};
    verify({}); verify({s}); verify({a}); verify({quad}); verify({a,b});
    verify({a,quad,b,s,b,quad,a});
    for(bool shared:{true,false}) {
        Primitive far=b; far.p=a.p; // one reused point just pays for six 16-bit indices
        DxrFaces probe({a,b},true);
        probe.append(a);
        probe.append(shared ? b : far);
        auto raw=probe.positions;
        probe.indexVertices(true);
        if(shared) require(probe.indexBytes()==12,"missed an indexed saving");
        else require(!probe.indexBytes() && probe.positions==raw,"unprofitable index stream");
    }
    for(unsigned count:{65535,65536,65537}) {
        DxrFaces faces({},true);
        for(unsigned i=0;i<count;++i) {
            faces.positions.push_back(i<2 ? 0.f : float(i));
            faces.positions.push_back(i==1 ? -0.f : 0.f);
            faces.positions.push_back(1.f);
        }
        for(int i=0;i<3;++i) faces.positions.push_back(faces.positions[i]);
        checkIndexing(faces,count<=65536);
        require(faces.positions.size()==3*count,"lost signed zero or missed duplicate");
    }
    return 0;
} catch(const std::exception& e) {
    std::cerr<<e.what()<<"\n"; return 1;
}
