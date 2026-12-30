// CPU screening only. Kitchen OBJ positions are already in world coordinates.
#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <fstream>
#include <iostream>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>
using namespace std;
struct V { double x,y,z; };
V operator-(V a,V b){return {a.x-b.x,a.y-b.y,a.z-b.z};}
V operator+(V a,V b){return {a.x+b.x,a.y+b.y,a.z+b.z};}
V operator*(V a,double s){return {a.x*s,a.y*s,a.z*s};}
double dot(V a,V b){return a.x*b.x+a.y*b.y+a.z*b.z;}
V cross(V a,V b){return {a.y*b.z-a.z*b.y,a.z*b.x-a.x*b.z,a.x*b.y-a.y*b.x};}
struct Tri { V a,e,f; };
struct Mesh { vector<Tri> faces; V lo{1e10,1e10,1e10},hi{-1e10,-1e10,-1e10}; };
double gap(double x,double a,double b){return max(0.,max(a-x,x-b));}
bool outside(const Mesh& m,V p,V d){
    V c=p+d*.5;
    V g{gap(c.x,m.lo.x,m.hi.x),gap(c.y,m.lo.y,m.hi.y),gap(c.z,m.lo.z,m.hi.z)};
    return dot(g,g)>.25*dot(d,d)+1e-9;
}
template<bool early> bool hit(V p,V d,const Tri& t){
    V h=cross(d,t.f),s=p-t.a;
    double det=dot(t.e,h);
    if(abs(det)<1e-14) return false;
    double u=dot(s,h)/det;
    if(early && (u<0 || u>1)) return false;
    V q=cross(s,t.e);
    double v=dot(d,q)/det, z=dot(t.f,q)/det;
    return (u>=0)&(u<=1)&(v>=0)&(u+v<=1)&(z>0)&(z<1);
}
int main(){
    string dir="out/interiors/kitchen/",line;
    ifstream scene(dir+"small.rt");
    vector<Mesh> meshes;
    vector<V> origins;
    while(getline(scene,line) && meshes.size()<32){
        if(line.rfind("obj ",0)) continue;
        string key,mat,path;
        istringstream row(line);
        row>>key>>mat>>path;
        for(double a:{1.,0.,0.,0.,0.,1.,0.,0.,0.,0.,1.,0.}){
            double x;
            if(!(row>>x)||x!=a) throw runtime_error("expected identity");
        }
        ifstream obj(dir+path);
        vector<V> pts;
        Mesh m;
        while(getline(obj,line)){
            if(line.rfind("v ",0)==0){
                V a;
                if(!(istringstream(line.substr(2))>>a.x>>a.y>>a.z)) return 2;
                pts.push_back(a);
                m.lo={min(a.x,m.lo.x),min(a.y,m.lo.y),min(a.z,m.lo.z)};
                m.hi={max(a.x,m.hi.x),max(a.y,m.hi.y),max(a.z,m.hi.z)};
            }else if(line.rfind("f ",0)==0){
                istringstream r(line.substr(2));
                string a,b,c;
                r>>a>>b>>c;
                V p=pts.at(stoi(a)-1);
                m.faces.push_back({p,pts.at(stoi(b)-1)-p,pts.at(stoi(c)-1)-p});
            }
            if(m.faces.size()==512) break;
        }
        if(m.faces.empty()) return 3;
        for(size_t j=0;j<m.faces.size();j+=8) origins.push_back(m.faces[j].a);
        meshes.push_back(std::move(m));
    }
    if(meshes.size()!=32) return 4;
    vector<int> previous(origins.size(),-1),answer;
    vector<Tri> flat;
    for(auto& m:meshes) flat.insert(flat.end(),m.faces.begin(),m.faces.end());
    vector<V> bases,edges,other;
    for(auto t:flat){bases.push_back(t.a);edges.push_back(t.e);other.push_back(t.f);}
    // Alternative finer bounds in original order, 32 triangles per leaf.
    vector<Mesh> leaves;
    for(auto& mesh:meshes){
        for(size_t j=0;j<mesh.faces.size();j+=32){
            Mesh m;
            for(size_t h=j;h<min(j+32,mesh.faces.size());h++){
                auto t=mesh.faces[h];
                m.faces.push_back(t);
                for(V a:{t.a,t.a+t.e,t.a+t.f}){
                    m.lo={min(a.x,m.lo.x),min(a.y,m.lo.y),min(a.z,m.lo.z)};
                    m.hi={max(a.x,m.hi.x),max(a.y,m.hi.y),max(a.z,m.hi.z)};
                }
            }
            leaves.push_back(std::move(m));
        }
    }
    for(int round=0;round<5;round++) for(int mode=0;mode<6;mode++){
        vector<int> result;
        size_t skipped=0,tests=0,cached=0;
        auto start=chrono::steady_clock::now();
        for(size_t i=0;i<origins.size();i++){
            V p=origins[i],d=V{-2.38843,1.6129,-1.58497}-p;
            p=p+d*1e-6;
            d=d*(1.-2e-6);
            int id=-1,k=0;
            if(mode==3 && previous[i]>=0 && hit<true>(p,d,flat[previous[i]])){
                id=previous[i]; cached++;
            }
            for(auto& m:(mode==5 ? leaves : meshes)){
                if(id>=0) break;
                if(mode>=2 && mode!=4 && outside(m,p,d)){skipped+=m.faces.size(); k+=int(m.faces.size()); continue;}
                for(auto& t:m.faces){
                    tests++;
                    if(mode==4 ? hit<true>(p,d,{bases[k],edges[k],other[k]}) : mode ? hit<true>(p,d,t) : hit<false>(p,d,t)){id=k;break;}
                    k++;
                }
            }
            if(mode==2) previous[i]=id;
            result.push_back(id>=0);
        }
        double ms=chrono::duration<double,milli>(chrono::steady_clock::now()-start).count();
        if(answer.empty()) answer=result;
        if(result!=answer) return 5;
        cout<<round<<","<<mode<<","<<origins.size()<<","<<flat.size()<<","<<tests<<","<<skipped<<","<<cached<<","<<ms<<"\n";
    }
}
