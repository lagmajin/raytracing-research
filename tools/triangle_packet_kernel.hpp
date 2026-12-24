#pragma once
#include "rt.hpp"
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
}
