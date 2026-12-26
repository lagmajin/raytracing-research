#pragma once

#include "rt.hpp"
#include <cstring>
#include <stdexcept>

namespace rt {

// DXR triangle IDs are local to a BLAS. ID 0 keeps the original two-slot
// convention, ID 1 is the existing sphere instance. The compact BLAS puts
// paired quads first, then one hardware triangle per triangle record.
// Iterate the input in its original order so the light list stays stable.
struct DxrFaces {
    uint32_t pairs=0,singles=0,instanceId=0;
    uint32_t nextPair=0,nextSingle=0;
    std::vector<float> positions;
    std::vector<uint16_t> indices16;
    std::vector<uint32_t> indices32;

    DxrFaces(const std::vector<Primitive>& primitives,bool compact) {
        size_t paired=0,single=0;
        for(const auto& p:primitives) {
            if(p.shape==Shape::Sphere) continue;
            if(compact && p.shape==Shape::Triangle) ++single;
            else ++paired;
        }
        if(paired>UINT32_MAX/6 || single>(UINT32_MAX-6*paired)/3)
            throw std::runtime_error("DXR face count exceeds the vertex count limit");
        if(single && paired>0xffffff-2)
            throw std::runtime_error("Too many quads to encode in the compact BLAS instance ID");
        nextSingle=pairs=uint32_t(paired);
        singles=uint32_t(single);
        if(singles) instanceId=pairs+2;
        positions.resize((paired*2+single)*9);
    }

    uint32_t append(const Primitive& p) {
        const bool single=singles && p.shape==Shape::Triangle;
        const uint32_t id=single ? nextSingle++ : nextPair++;
        size_t dst=size_t(single ? id+pairs : id*2)*9;
        auto vertex=[&](Vec v) {
            positions[dst++]=float(v.x);
            positions[dst++]=float(v.y);
            positions[dst++]=float(v.z);
        };
        vertex(p.p); vertex(p.p+p.u); vertex(p.p+p.v);
        if(!single) {
            vertex(p.p+p.v); vertex(p.p+p.u);
            vertex(p.shape==Shape::Triangle ? p.p+p.u : p.p+p.u+p.v);
        }
        return id;
    }

    uint32_t triangles() const { return pairs*2+singles; }
    uint64_t indexBytes() const { return indices16.size()*2+indices32.size()*4; }

    // Only identical FP32 bit patterns share a vertex. UVs, normals and
    // materials remain in the original per-face records. The table stores
    // indices into the already compacted prefix, never into unread input.
    void indexVertices(bool keepSmaller=false) {
        if(positions.empty()) return;
        size_t count=positions.size()/3,capacity=1;
        while(capacity<count+count/2) capacity*=2;
        std::vector<uint32_t> table(capacity,UINT32_MAX);
        uint32_t unique=0;
        indices32.resize(count);
        for(size_t i=0;i<count;i++) {
            const float* point=positions.data()+3*i;
            uint32_t key[3];
            std::memcpy(key,point,sizeof(key));
            uint32_t hash=key[0]*0x8da6b343u ^ key[1]*0xd8163841u ^ key[2]*0xcb1ab31fu;
            hash^=hash>>16;
            hash*=0x7feb352du;
            hash^=hash>>15;
            size_t slot=hash&(capacity-1);
            for(;;) {
                uint32_t& match=table[slot];
                if(match==UINT32_MAX) {
                    match=unique++;
                    if(i!=match) std::memcpy(positions.data()+3*size_t(match),point,sizeof(key));
                    break;
                }
                if(!std::memcmp(positions.data()+3*size_t(match),point,sizeof(key))) break;
                slot=(slot+1)&(capacity-1);
            }
            indices32[i]=table[slot];
        }
        const size_t indexWidth=unique<=65536 ? 2 : 4;
        if(keepSmaller && size_t(unique)*12+count*indexWidth>=count*12) {
            // No saving on disconnected geometry. Each source index is at
            // most its destination, so reverse expansion preserves the prefix.
            for(size_t i=count;i-->0;) {
                if(indices32[i]!=i)
                    std::memcpy(positions.data()+3*i,positions.data()+3*size_t(indices32[i]),12);
            }
            std::vector<uint32_t>().swap(indices32);
            return;
        }
        positions.resize(size_t(unique)*3);
        if(unique<=65536) {
            indices16.assign(indices32.begin(),indices32.end());
            std::vector<uint32_t>().swap(indices32);
        }
    }
};
} // namespace rt
