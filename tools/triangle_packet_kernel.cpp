#include "triangle_packet_kernel.hpp"
#include <immintrin.h>
#include <algorithm>
#include <type_traits>

namespace triangle_packet {
using namespace rt;
using V=__m256d;
static Vec faceNormal(const Face& f) { return f.d.normal; }
static Vec faceNormal(const CompactFace& f) { return f.normal; }
static V load(const double* p) { return _mm256_load_pd(p); }
static V splat(double x) { return _mm256_set1_pd(x); }
static V determinant(const Packet& p) { return load(p.det); }
static V determinant(const PacketNoDet& p) {
    V uu=load(p.uu), uv=load(p.uv), vv=load(p.vv);
    return _mm256_sub_pd(_mm256_mul_pd(uu,vv),_mm256_mul_pd(uv,uv));
}
static V loadu(const GlobalSoA& s,GlobalSoA::Field field,size_t base) {
    return _mm256_loadu_pd(s.field[field].data()+base);
}
static V dot(V x,V y,V z,double a,double b,double c) {
    return _mm256_add_pd(_mm256_add_pd(_mm256_mul_pd(x,splat(a)),
                                      _mm256_mul_pd(y,splat(b))),
                                      _mm256_mul_pd(z,splat(c)));
}
template<bool ReciprocalDet,class PacketT,class FaceT>
static Hit packetImpl(const Ray& ray,const std::vector<PacketT>& packets,
                      const std::vector<FaceT>& faces,const std::vector<Primitive>& triangles) {
    Hit hit;
    const V zero=splat(0), one=splat(1);
    for(size_t bi=0;bi<packets.size();++bi) {
        const PacketT& p=packets[bi];
        V denom=dot(load(p.nx),load(p.ny),load(p.nz),ray.d.x,ray.d.y,ray.d.z);
        V num=_mm256_add_pd(_mm256_add_pd(_mm256_mul_pd(_mm256_sub_pd(load(p.px),splat(ray.o.x)),load(p.nx)),
                                          _mm256_mul_pd(_mm256_sub_pd(load(p.py),splat(ray.o.y)),load(p.ny))),
                                          _mm256_mul_pd(_mm256_sub_pd(load(p.pz),splat(ray.o.z)),load(p.nz)));
        V d=_mm256_div_pd(num,denom);
        V wx=_mm256_sub_pd(_mm256_add_pd(splat(ray.o.x),_mm256_mul_pd(splat(ray.d.x),d)),load(p.px));
        V wy=_mm256_sub_pd(_mm256_add_pd(splat(ray.o.y),_mm256_mul_pd(splat(ray.d.y),d)),load(p.py));
        V wz=_mm256_sub_pd(_mm256_add_pd(splat(ray.o.z),_mm256_mul_pd(splat(ray.d.z),d)),load(p.pz));
        V wu=dot(wx,wy,wz,0,0,0);
        wu=_mm256_add_pd(_mm256_add_pd(_mm256_mul_pd(wx,load(p.ux)),_mm256_mul_pd(wy,load(p.uy))),_mm256_mul_pd(wz,load(p.uz)));
        V wv=_mm256_add_pd(_mm256_add_pd(_mm256_mul_pd(wx,load(p.vx)),_mm256_mul_pd(wy,load(p.vy))),_mm256_mul_pd(wz,load(p.vz)));
        V sn=_mm256_sub_pd(_mm256_mul_pd(wu,load(p.vv)),_mm256_mul_pd(wv,load(p.uv)));
        V qn=_mm256_sub_pd(_mm256_mul_pd(wv,load(p.uu)),_mm256_mul_pd(wu,load(p.uv)));
        V s,q;
        if constexpr(ReciprocalDet) {
            V invdet=_mm256_div_pd(one,determinant(p));
            s=_mm256_mul_pd(sn,invdet);
            q=_mm256_mul_pd(qn,invdet);
        } else {
            V det=determinant(p);
            s=_mm256_div_pd(sn,det);
            q=_mm256_div_pd(qn,det);
        }
        V sum=_mm256_add_pd(s,q);
        unsigned mask=unsigned(_mm256_movemask_pd(_mm256_and_pd(
            _mm256_and_pd(_mm256_cmp_pd(denom,zero,_CMP_NEQ_OQ),
                _mm256_and_pd(_mm256_cmp_pd(d,splat(ray.lo),_CMP_GE_OQ),
                              _mm256_cmp_pd(d,splat(std::min(ray.hi,hit.t)),_CMP_LE_OQ))),
            _mm256_and_pd(_mm256_and_pd(_mm256_cmp_pd(s,zero,_CMP_GE_OQ),
                                        _mm256_cmp_pd(s,one,_CMP_LE_OQ)),
                _mm256_and_pd(_mm256_and_pd(_mm256_cmp_pd(q,zero,_CMP_GE_OQ),
                                            _mm256_cmp_pd(q,one,_CMP_LE_OQ)),
                              _mm256_cmp_pd(sum,one,_CMP_LE_OQ))))));
        const size_t firstFace=bi*4;
        const size_t available=firstFace<faces.size()?faces.size()-firstFace:0;
        const unsigned validLanes=available>=4?0x0fu:((1u<<unsigned(available))-1u);
        mask&=validLanes;
        alignas(32) double ts[4]; _mm256_store_pd(ts,d);
        for(unsigned lane=0;lane<4;++lane) if(mask&(1u<<lane)) {
            const FaceT& f=faces[bi*4+lane];
            if(ts[lane]<=hit.t) hit={f.id,ts[lane],faceNormal(f)};
        }
    }
    for(size_t i=packets.size()*4;i<faces.size();++i) {
        double t=hit.t; Vec n{};
        const FaceT& f=faces[i];
        if constexpr(std::is_same_v<FaceT,Face>) {
            if(triangles[f.id].intersectFace(ray,t,n,&f.d)) hit={f.id,t,n};
        } else {
            if(triangles[f.id].intersectFace(ray,t,n,nullptr)) hit={f.id,t,n};
        }
    }
    return hit;
}
Hit packet(const Ray& ray,const std::vector<Packet>& packets,
           const std::vector<Face>& faces,const std::vector<Primitive>& triangles) {
    return packetImpl<false>(ray,packets,faces,triangles);
}
Hit packet_recipdet(const Ray& ray,const std::vector<Packet>& packets,
                    const std::vector<Face>& faces,const std::vector<Primitive>& triangles) {
    return packetImpl<true>(ray,packets,faces,triangles);
}
Hit packet_compact(const Ray& ray,const std::vector<Packet>& packets,
                   const std::vector<CompactFace>& faces,const std::vector<Primitive>& triangles) {
    return packetImpl<false>(ray,packets,faces,triangles);
}
Hit packet_compact_recipdet(const Ray& ray,const std::vector<Packet>& packets,
                            const std::vector<CompactFace>& faces,const std::vector<Primitive>& triangles) {
    return packetImpl<true>(ray,packets,faces,triangles);
}
Hit packet_compact_nodet(const Ray& ray,const std::vector<PacketNoDet>& packets,
                         const std::vector<CompactFace>& faces,const std::vector<Primitive>& triangles) {
    return packetImpl<false>(ray,packets,faces,triangles);
}
Hit packet_compact_nodet_recipdet(const Ray& ray,const std::vector<PacketNoDet>& packets,
                                  const std::vector<CompactFace>& faces,const std::vector<Primitive>& triangles) {
    return packetImpl<true>(ray,packets,faces,triangles);
}
template<bool ReciprocalDet>
static Hit globalSoAImpl(const Ray& ray,const GlobalSoA& s,size_t base,size_t validLanes) {
    Hit hit;
    const V zero=splat(0), one=splat(1);
    V px=loadu(s,GlobalSoA::PX,base), py=loadu(s,GlobalSoA::PY,base), pz=loadu(s,GlobalSoA::PZ,base);
    V ux=loadu(s,GlobalSoA::UX,base), uy=loadu(s,GlobalSoA::UY,base), uz=loadu(s,GlobalSoA::UZ,base);
    V vx=loadu(s,GlobalSoA::VX,base), vy=loadu(s,GlobalSoA::VY,base), vz=loadu(s,GlobalSoA::VZ,base);
    V nx=loadu(s,GlobalSoA::NX,base), ny=loadu(s,GlobalSoA::NY,base), nz=loadu(s,GlobalSoA::NZ,base);
    V uu=loadu(s,GlobalSoA::UU,base), uv=loadu(s,GlobalSoA::UV,base), vv=loadu(s,GlobalSoA::VV,base);
    V denom=dot(nx,ny,nz,ray.d.x,ray.d.y,ray.d.z);
    V num=_mm256_add_pd(_mm256_add_pd(_mm256_mul_pd(_mm256_sub_pd(px,splat(ray.o.x)),nx),
                                      _mm256_mul_pd(_mm256_sub_pd(py,splat(ray.o.y)),ny)),
                                      _mm256_mul_pd(_mm256_sub_pd(pz,splat(ray.o.z)),nz));
    V d=_mm256_div_pd(num,denom);
    V wx=_mm256_sub_pd(_mm256_add_pd(splat(ray.o.x),_mm256_mul_pd(splat(ray.d.x),d)),px);
    V wy=_mm256_sub_pd(_mm256_add_pd(splat(ray.o.y),_mm256_mul_pd(splat(ray.d.y),d)),py);
    V wz=_mm256_sub_pd(_mm256_add_pd(splat(ray.o.z),_mm256_mul_pd(splat(ray.d.z),d)),pz);
    V wu=_mm256_add_pd(_mm256_add_pd(_mm256_mul_pd(wx,ux),_mm256_mul_pd(wy,uy)),_mm256_mul_pd(wz,uz));
    V wv=_mm256_add_pd(_mm256_add_pd(_mm256_mul_pd(wx,vx),_mm256_mul_pd(wy,vy)),_mm256_mul_pd(wz,vz));
    V sn=_mm256_sub_pd(_mm256_mul_pd(wu,vv),_mm256_mul_pd(wv,uv));
    V qn=_mm256_sub_pd(_mm256_mul_pd(wv,uu),_mm256_mul_pd(wu,uv));
    V det=loadu(s,GlobalSoA::DET,base), baryS, baryQ;
    if constexpr(ReciprocalDet) {
        V invdet=_mm256_div_pd(one,det);
        baryS=_mm256_mul_pd(sn,invdet); baryQ=_mm256_mul_pd(qn,invdet);
    } else {
        baryS=_mm256_div_pd(sn,det); baryQ=_mm256_div_pd(qn,det);
    }
    V sum=_mm256_add_pd(baryS,baryQ);
    unsigned mask=unsigned(_mm256_movemask_pd(_mm256_and_pd(
        _mm256_and_pd(_mm256_cmp_pd(denom,zero,_CMP_NEQ_OQ),
            _mm256_and_pd(_mm256_cmp_pd(d,splat(ray.lo),_CMP_GE_OQ),
                          _mm256_cmp_pd(d,splat(std::min(ray.hi,hit.t)),_CMP_LE_OQ))),
        _mm256_and_pd(_mm256_and_pd(_mm256_cmp_pd(baryS,zero,_CMP_GE_OQ),
                                    _mm256_cmp_pd(baryS,one,_CMP_LE_OQ)),
            _mm256_and_pd(_mm256_and_pd(_mm256_cmp_pd(baryQ,zero,_CMP_GE_OQ),
                                        _mm256_cmp_pd(baryQ,one,_CMP_LE_OQ)),
                          _mm256_cmp_pd(sum,one,_CMP_LE_OQ))))));
    const unsigned validMask=validLanes>=4?0x0fu:((1u<<unsigned(validLanes))-1u);
    mask&=validMask;
    alignas(32) double ts[4]; _mm256_store_pd(ts,d);
    for(unsigned lane=0;lane<4;++lane) if(mask&(1u<<lane))
        if(ts[lane]<=hit.t) hit={int(base+lane),ts[lane],{}};
    return hit;
}
Hit packet_global_soa(const Ray& ray,const GlobalSoA& s,size_t base,size_t validLanes,bool reciprocalDet) {
    return reciprocalDet?globalSoAImpl<true>(ray,s,base,validLanes):
                         globalSoAImpl<false>(ray,s,base,validLanes);
}
template<size_t Width,bool ReciprocalDet>
static Hit leafAoSoAImpl(const Ray& ray,const std::vector<LeafAoSoABlock<Width>>& blocks,
                         size_t block,size_t offset,size_t validLanes) {
    Hit hit;
    if(block>=blocks.size() || offset%4 || offset+4>Width) return hit;
    const auto& p=blocks[block];
    auto loadField=[&](GlobalSoA::Field field) { return load(p.field[field]+offset); };
    const V zero=splat(0), one=splat(1);
    V px=loadField(GlobalSoA::PX), py=loadField(GlobalSoA::PY), pz=loadField(GlobalSoA::PZ);
    V ux=loadField(GlobalSoA::UX), uy=loadField(GlobalSoA::UY), uz=loadField(GlobalSoA::UZ);
    V vx=loadField(GlobalSoA::VX), vy=loadField(GlobalSoA::VY), vz=loadField(GlobalSoA::VZ);
    V nx=loadField(GlobalSoA::NX), ny=loadField(GlobalSoA::NY), nz=loadField(GlobalSoA::NZ);
    V uu=loadField(GlobalSoA::UU), uv=loadField(GlobalSoA::UV), vv=loadField(GlobalSoA::VV);
    V denom=dot(nx,ny,nz,ray.d.x,ray.d.y,ray.d.z);
    V num=_mm256_add_pd(_mm256_add_pd(_mm256_mul_pd(_mm256_sub_pd(px,splat(ray.o.x)),nx),
                                      _mm256_mul_pd(_mm256_sub_pd(py,splat(ray.o.y)),ny)),
                                      _mm256_mul_pd(_mm256_sub_pd(pz,splat(ray.o.z)),nz));
    V d=_mm256_div_pd(num,denom);
    V wx=_mm256_sub_pd(_mm256_add_pd(splat(ray.o.x),_mm256_mul_pd(splat(ray.d.x),d)),px);
    V wy=_mm256_sub_pd(_mm256_add_pd(splat(ray.o.y),_mm256_mul_pd(splat(ray.d.y),d)),py);
    V wz=_mm256_sub_pd(_mm256_add_pd(splat(ray.o.z),_mm256_mul_pd(splat(ray.d.z),d)),pz);
    V wu=_mm256_add_pd(_mm256_add_pd(_mm256_mul_pd(wx,ux),_mm256_mul_pd(wy,uy)),_mm256_mul_pd(wz,uz));
    V wv=_mm256_add_pd(_mm256_add_pd(_mm256_mul_pd(wx,vx),_mm256_mul_pd(wy,vy)),_mm256_mul_pd(wz,vz));
    V sn=_mm256_sub_pd(_mm256_mul_pd(wu,vv),_mm256_mul_pd(wv,uv));
    V qn=_mm256_sub_pd(_mm256_mul_pd(wv,uu),_mm256_mul_pd(wu,uv));
    V baryS,baryQ,det=loadField(GlobalSoA::DET);
    if constexpr(ReciprocalDet) {
        V invdet=_mm256_div_pd(one,det);
        baryS=_mm256_mul_pd(sn,invdet); baryQ=_mm256_mul_pd(qn,invdet);
    } else {
        baryS=_mm256_div_pd(sn,det); baryQ=_mm256_div_pd(qn,det);
    }
    V sum=_mm256_add_pd(baryS,baryQ);
    unsigned mask=unsigned(_mm256_movemask_pd(_mm256_and_pd(
        _mm256_and_pd(_mm256_cmp_pd(denom,zero,_CMP_NEQ_OQ),
            _mm256_and_pd(_mm256_cmp_pd(d,splat(ray.lo),_CMP_GE_OQ),
                          _mm256_cmp_pd(d,splat(std::min(ray.hi,hit.t)),_CMP_LE_OQ))),
        _mm256_and_pd(_mm256_and_pd(_mm256_cmp_pd(baryS,zero,_CMP_GE_OQ),
                                    _mm256_cmp_pd(baryS,one,_CMP_LE_OQ)),
            _mm256_and_pd(_mm256_and_pd(_mm256_cmp_pd(baryQ,zero,_CMP_GE_OQ),
                                        _mm256_cmp_pd(baryQ,one,_CMP_LE_OQ)),
                          _mm256_cmp_pd(sum,one,_CMP_LE_OQ))))));
    const unsigned validMask=validLanes>=4?0x0fu:((1u<<unsigned(validLanes))-1u);
    mask&=validMask;
    alignas(32) double ts[4]; _mm256_store_pd(ts,d);
    for(unsigned lane=0;lane<4;++lane) if(mask&(1u<<lane))
        if(ts[lane]<=hit.t) hit={int(lane),ts[lane],{}};
    return hit;
}
template<size_t Width>
static Hit leafAoSoA(const Ray& ray,const std::vector<LeafAoSoABlock<Width>>& blocks,
                     size_t block,size_t offset,size_t validLanes,bool reciprocalDet) {
    return reciprocalDet?leafAoSoAImpl<Width,true>(ray,blocks,block,offset,validLanes):
                         leafAoSoAImpl<Width,false>(ray,blocks,block,offset,validLanes);
}
Hit packet_leaf_aosoa4(const Ray& ray,const std::vector<LeafAoSoA4>& blocks,size_t block,
                       size_t offset,size_t validLanes,bool reciprocalDet) {
    return leafAoSoA(ray,blocks,block,offset,validLanes,reciprocalDet);
}
Hit packet_leaf_aosoa8(const Ray& ray,const std::vector<LeafAoSoA8>& blocks,size_t block,
                       size_t offset,size_t validLanes,bool reciprocalDet) {
    return leafAoSoA(ray,blocks,block,offset,validLanes,reciprocalDet);
}
Hit packet_leaf_aosoa16(const Ray& ray,const std::vector<LeafAoSoA16>& blocks,size_t block,
                        size_t offset,size_t validLanes,bool reciprocalDet) {
    return leafAoSoA(ray,blocks,block,offset,validLanes,reciprocalDet);
}
}
