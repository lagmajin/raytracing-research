#include "rt.hpp"
#include "triangle_packet_kernel.hpp"
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <random>
#include <vector>
using namespace rt;
using Clock=std::chrono::steady_clock;
using PHit=triangle_packet::Hit;
#ifdef RT_PACKET_NO_DET
using ProbePacket=triangle_packet::PacketNoDet;
#else
using ProbePacket=triangle_packet::Packet;
#endif
struct Leaf { std::vector<triangle_packet::CompactFace> faces; std::vector<ProbePacket> packets; };
static Leaf makeLeaf(const Scene& s,const Node& n) {
 Leaf l; for(int j=n.begin;j<n.end;j++){int id=s.order[j]; if(s.primitives[id].shape==Shape::Triangle){int fi=s.faceIndex[id];l.faces.push_back({id,s.faceData[fi].normal});}}
 l.packets.resize((l.faces.size()+3)/4); for(size_t i=0;i<l.faces.size();i++){auto& b=l.packets[i/4]; unsigned k=unsigned(i%4); const auto& p=s.primitives[l.faces[i].id]; const auto& f=s.faceData[s.faceIndex[l.faces[i].id]];
 b.px[k]=p.p.x;b.py[k]=p.p.y;b.pz[k]=p.p.z;b.ux[k]=p.u.x;b.uy[k]=p.u.y;b.uz[k]=p.u.z;b.vx[k]=p.v.x;b.vy[k]=p.v.y;b.vz[k]=p.v.z;b.nx[k]=f.cr.x;b.ny[k]=f.cr.y;b.nz[k]=f.cr.z;b.uu[k]=f.uu;b.uv[k]=f.uv;b.vv[k]=f.vv;
#ifndef RT_PACKET_NO_DET
 b.det[k]=f.det;
#endif
 }
 return l;
}
static bool query(const Scene& s,const std::vector<Leaf>& leaves,const Ray& r,Hit& h,bool packet,bool recipdet,int minLanes,uint64_t& calls) {
 h.t=r.hi; h.primitive=-1; int stack[128],size=0; stack[size++]=0;
 while(size){int id=stack[--size]; const Node& n=s.nodes[id]; if(!n.box.hit(r,h.t))continue; if(n.left>=0){stack[size++]=n.right;stack[size++]=n.left;continue;}
  const Leaf& l=leaves[id];
  if(packet && int(l.faces.size())>=minLanes && !l.faces.empty() && int(l.faces.size())==n.end-n.begin){++calls;
#ifdef RT_PACKET_NO_DET
  auto x=recipdet?triangle_packet::packet_compact_nodet_recipdet(r,l.packets,l.faces,s.primitives):triangle_packet::packet_compact_nodet(r,l.packets,l.faces,s.primitives);
#else
  auto x=recipdet?triangle_packet::packet_compact_recipdet(r,l.packets,l.faces,s.primitives):triangle_packet::packet_compact(r,l.packets,l.faces,s.primitives);
#endif
  if(x.id>=0 && x.t<=h.t){h.primitive=x.id;h.t=x.t;h.n=x.n;h.p=r.o+r.d*x.t;} }
  else for(int j=n.begin;j<n.end;j++){int prim=s.order[j];double t=h.t;Vec normal{};int fi=s.faceIndex.empty()?-1:s.faceIndex[prim];bool ok=fi>=0?s.primitives[prim].intersectFace(r,t,normal,&s.faceData[fi]):s.primitives[prim].intersect(r,t,normal);if(ok){h.primitive=prim;h.t=t;h.n=normal;h.p=r.o+r.d*t;}}
 }
 return h.primitive>=0;
}
static bool same(const Hit&a,const Hit&b){return a.primitive==b.primitive&&(a.primitive<0||(a.t==b.t&&a.n.x==b.n.x&&a.n.y==b.n.y&&a.n.z==b.n.z));}
int main(int argc,char**argv){if(argc<2)return 2;if(!Scene::hasAvx2())return 0;Scene s;s.load(argv[1]);s.sah=true;s.cacheFaces=true;s.build();auto buildStart=Clock::now();std::vector<Leaf> leaves(s.nodes.size());size_t leafCount=0,triCandidates=0,packetCandidates=0,packetLeaves=0,laneSlots=0,leafBytes=0;size_t histogram[5]{},pureHistogram[5]{};
 for(size_t i=0;i<s.nodes.size();i++)if(s.nodes[i].left<0){++leafCount;leaves[i]=makeLeaf(s,s.nodes[i]);int count=int(leaves[i].faces.size()),total=s.nodes[i].end-s.nodes[i].begin;triCandidates+=count;++histogram[count];leafBytes+=leaves[i].faces.capacity()*sizeof(triangle_packet::CompactFace)+leaves[i].packets.capacity()*sizeof(ProbePacket);if(count&&count==total){++packetLeaves;packetCandidates+=count;laneSlots+=((count+3)/4)*4;++pureHistogram[count];}}
 double buildMs=std::chrono::duration<double,std::milli>(Clock::now()-buildStart).count();
 std::vector<Ray> rays;CameraFrame c=makeCameraFrame(s);for(int y=0;y<s.height;y++)for(int x=0;x<s.width;x++)for(int q=0;q<4;q++){Rng g(uint64_t(y*s.width+x)*1315423911u+q*2654435761u);rays.push_back(cameraRay(c,x+g.uniform(),y+g.uniform()));}for(int i=0;i<8192;i++){Rng g(0x387421u+i);Vec o{-2+4*g.uniform(),.1+2*g.uniform(),-2+4*g.uniform()};Vec d=unit(Vec{g.uniform()*2-1,-g.uniform(),g.uniform()*2-1});rays.push_back({o,d});}
 uint64_t calls=0;for(const Ray&r:rays){Hit a,b;Stats st; s.intersect(r,a,st);query(s,leaves,r,b,false,false,1,calls);if(!same(a,b)){std::fprintf(stderr,"traversal reference mismatch %d %d %.17g %.17g\n",a.primitive,b.primitive,a.t,b.t);return 3;}for(int threshold=1;threshold<=4;threshold++){query(s,leaves,r,b,true,false,threshold,calls);if(!same(a,b)){std::fprintf(stderr,"packet threshold mismatch %d %d %.17g %.17g\n",a.primitive,b.primitive,a.t,b.t);return 4;}query(s,leaves,r,b,true,true,threshold,calls);if(!same(a,b)){std::fprintf(stderr,"recipdet threshold mismatch %d %d %.17g %.17g\n",a.primitive,b.primitive,a.t,b.t);return 5;}}}
 int order[7]={0,1,2,3,4,5,6};if(argc>2&&std::strlen(argv[2])>=7)for(int i=0;i<7;i++)order[i]=argv[2][i]-'0';volatile uint64_t sink=0;double ms[7]{};for(int oi=0;oi<7;oi++){int mode=order[oi];int threshold=mode==4?2:mode==5?3:mode==6?4:1;bool recipdet=mode==3;auto st=Clock::now();for(int rep=0;rep<5;rep++)for(const Ray&r:rays){Hit h;Stats stats;if(mode==0)s.intersect(r,h,stats);else query(s,leaves,r,h,mode>=2,recipdet,threshold,calls);sink+=uint64_t(h.primitive+1);}ms[mode]=std::chrono::duration<double,std::milli>(Clock::now()-st).count();}
 std::printf("{\"rays\":%zu,\"nodes\":%zu,\"leaves\":%zu,\"triangles_per_leaf_histogram\":[%zu,%zu,%zu,%zu,%zu],\"pure_triangle_leaf_histogram\":[%zu,%zu,%zu,%zu,%zu],\"triangle_candidates\":%zu,\"packet_eligible_leaves\":%zu,\"packet_triangle_candidates\":%zu,\"candidate_coverage\":%.9f,\"lane_slots\":%zu,\"lane_utilization\":%.9f,\"leaf_storage_bytes\":%zu,\"leaf_control_bytes\":%zu,\"leaf_build_ms\":%.6f,\"scalar_cache_matches_core\":true,\"packet_matches_core\":true,\"recipdet_matches_core\":true,\"thresholds_match_core\":true,\"core_ms\":%.6f,\"leaf_scalar_ms\":%.6f,\"leaf_packet4_ms\":%.6f,\"leaf_packet4_recipdet_ms\":%.6f,\"leaf_packet4_min2_ms\":%.6f,\"leaf_packet4_min3_ms\":%.6f,\"leaf_packet4_min4_ms\":%.6f,\"sink\":%llu}\n",rays.size(),s.nodes.size(),leafCount,histogram[0],histogram[1],histogram[2],histogram[3],histogram[4],pureHistogram[0],pureHistogram[1],pureHistogram[2],pureHistogram[3],pureHistogram[4],triCandidates,packetLeaves,packetCandidates,triCandidates?double(packetCandidates)/triCandidates:0,laneSlots,laneSlots?double(packetCandidates)/laneSlots:0,leafBytes,leaves.capacity()*sizeof(Leaf),buildMs,ms[0],ms[1],ms[2],ms[3],ms[4],ms[5],ms[6],(unsigned long long)sink);
}
