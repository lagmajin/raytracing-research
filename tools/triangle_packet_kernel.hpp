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
struct Face { int id; rt::FaceData d; };
struct CompactFace { int id; rt::Vec normal; };
struct Hit { int id=-1; double t=INFINITY; rt::Vec n{}; };
Hit packet(const rt::Ray&,const std::vector<Packet>&,const std::vector<Face>&,
           const std::vector<rt::Primitive>&);
Hit packet_recipdet(const rt::Ray&,const std::vector<Packet>&,const std::vector<Face>&,
                    const std::vector<rt::Primitive>&);
Hit packet_compact(const rt::Ray&,const std::vector<Packet>&,const std::vector<CompactFace>&,
                   const std::vector<rt::Primitive>&);
Hit packet_compact_recipdet(const rt::Ray&,const std::vector<Packet>&,const std::vector<CompactFace>&,
                            const std::vector<rt::Primitive>&);
}
