#pragma once
#include "rt.hpp"
#include <array>
#include <cstddef>
#include <vector>
namespace triangle_packet {
struct alignas(32) Packet {
    double px[4],py[4],pz[4];
    double ux[4],uy[4],uz[4];
    double vx[4],vy[4],vz[4];
    double nx[4],ny[4],nz[4];
    double uu[4],uv[4],vv[4],det[4];
};
static_assert(alignof(Packet) == 32 && sizeof(Packet) % 32 == 0,
              "AVX2 packet arrays must remain 32-byte aligned");
static_assert(sizeof(Packet) == 512, "4-wide stored-determinant packet size changed");
struct alignas(32) PacketNoDet {
    double px[4],py[4],pz[4];
    double ux[4],uy[4],uz[4];
    double vx[4],vy[4],vz[4];
    double nx[4],ny[4],nz[4];
    double uu[4],uv[4],vv[4];
};
static_assert(alignof(PacketNoDet) == 32 && sizeof(PacketNoDet) % 32 == 0,
              "AVX2 packet arrays must remain 32-byte aligned");
static_assert(sizeof(PacketNoDet) == 480, "4-wide recomputed-determinant packet size changed");
struct Face { int id; rt::FaceData d; };
struct CompactFace { int id; rt::Vec normal; };
static_assert(sizeof(CompactFace) == 32, "compact leaf metadata size changed");
struct GlobalSoA {
    enum Field { PX,PY,PZ,UX,UY,UZ,VX,VY,VZ,NX,NY,NZ,UU,UV,VV,DET,COUNT };
    std::array<std::vector<double>,COUNT> field;
    size_t bytes() const {
        size_t total=0;
        for(const auto& v:field) total+=v.capacity()*sizeof(double);
        return total;
    }
};
template<size_t Width>
struct alignas(32) LeafAoSoABlock {
    static_assert(Width==4 || Width==8 || Width==16);
    double field[GlobalSoA::COUNT][Width]{};
};
using LeafAoSoA4=LeafAoSoABlock<4>;
using LeafAoSoA8=LeafAoSoABlock<8>;
using LeafAoSoA16=LeafAoSoABlock<16>;
static_assert(sizeof(LeafAoSoA4)==512 && sizeof(LeafAoSoA8)==1024 && sizeof(LeafAoSoA16)==2048,
              "leaf AoSoA block size changed");
struct Hit { int id=-1; double t=INFINITY; rt::Vec n{}; };
Hit packet(const rt::Ray&,const std::vector<Packet>&,const std::vector<Face>&,
           const std::vector<rt::Primitive>&);
Hit packet_recipdet(const rt::Ray&,const std::vector<Packet>&,const std::vector<Face>&,
                    const std::vector<rt::Primitive>&);
Hit packet_compact(const rt::Ray&,const std::vector<Packet>&,const std::vector<CompactFace>&,
                   const std::vector<rt::Primitive>&);
Hit packet_compact_recipdet(const rt::Ray&,const std::vector<Packet>&,const std::vector<CompactFace>&,
                            const std::vector<rt::Primitive>&);
Hit packet_compact_nodet(const rt::Ray&,const std::vector<PacketNoDet>&,const std::vector<CompactFace>&,
                         const std::vector<rt::Primitive>&);
Hit packet_compact_nodet_recipdet(const rt::Ray&,const std::vector<PacketNoDet>&,
                                  const std::vector<CompactFace>&,const std::vector<rt::Primitive>&);
Hit packet_global_soa(const rt::Ray&,const GlobalSoA&,size_t base,size_t validLanes,bool reciprocalDet=false);
Hit packet_leaf_aosoa4(const rt::Ray&,const std::vector<LeafAoSoA4>&,size_t block,size_t offset,
                       size_t validLanes,bool reciprocalDet=false);
Hit packet_leaf_aosoa8(const rt::Ray&,const std::vector<LeafAoSoA8>&,size_t block,size_t offset,
                       size_t validLanes,bool reciprocalDet=false);
Hit packet_leaf_aosoa16(const rt::Ray&,const std::vector<LeafAoSoA16>&,size_t block,size_t offset,
                        size_t validLanes,bool reciprocalDet=false);
}
