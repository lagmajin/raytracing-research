// Blender's studio export repeats usemtl, three v/vt pairs and one
// sequentially indexed face. Reject any other layout to the general reader.
static int appendStudioObj(Scene& scene,const std::unordered_map<std::string,int>& names,
                           const fs::path& path) {
    std::error_code ec;
    const auto bytes=fs::file_size(path,ec);
    if(ec || bytes<1024*1024 || bytes>size_t(2)*1024*1024*1024) return 0;
    const size_t first=scene.primitives.size();
    try {
        std::ifstream file(path,std::ios::binary);
        char marker[7];
        if(!file.read(marker,7) || std::string_view(marker,7)!="usemtl ") return 0;
        file.seekg(0);
        std::unique_ptr<char[]> text(new char[size_t(bytes)]);
        if(!file.read(text.get(),std::streamsize(bytes)) || file.peek()!=EOF) return 0;
        std::string_view data(text.get(),size_t(bytes));
        // Cache only the interleaved mesh. Keep material definitions, lights
        // and textures live. Store explicit fields, never a raw Primitive.
        pso::Options options{true,std::getenv("RT_STUDIO_CACHE")};
        pso::Entry cache;
        cache.maxBytes=768u<<20;
        constexpr size_t stride=15*sizeof(double)+sizeof(int32_t);
        if(options.active()) {
            // Stable partitions independent of worker count. Hash the complete
            // source, including same-length edits with preserved timestamps.
            std::vector<std::future<uint64_t>> keys;
            auto part=[data](size_t i) {
                size_t start=data.size()*i/8, stop=data.size()*(i+1)/8;
                return pso::hash(data.data()+start,stop-start);
            };
            for(size_t i=1;i<8;++i) keys.push_back(std::async(std::launch::async,part,i));
            cache.word(part(0));
            for(auto& key:keys) cache.word(key.get());
            std::vector<std::pair<std::string,int>> sorted(names.begin(),names.end());
            std::sort(sorted.begin(),sorted.end());
            for(const auto& pair:sorted) {
                cache.add(pair.first.data(),pair.first.size());
                cache.word(pair.second);
            }
            auto packed=cache.read(options,"studio-mesh-v1");
            if(!packed.empty() && packed.size()%stride==0 && packed.size()/stride<=bytes/40) {
                size_t count=packed.size()/stride;
                text.reset();
                scene.primitives.resize(first+count);
                for(size_t i=0;i<count;++i) {
                    auto& pr=scene.primitives[first+i];
                    auto src=packed.data()+stride*i;
                    double v[15]; int32_t id;
                    std::memcpy(v,src,sizeof(v));
                    std::memcpy(&id,src+sizeof(v),sizeof(id));
                    if(id<0 || size_t(id)>=scene.materials.size())
                        throw std::runtime_error("invalid mesh cache");
                    pr.shape=Shape::Triangle; pr.material=id;
                    pr.p={v[0],v[1],v[2]}; pr.u={v[3],v[4],v[5]}; pr.v={v[6],v[7],v[8]};
                    pr.uv0={v[9],v[10]}; pr.uvU={v[11],v[12]}; pr.uvV={v[13],v[14]};
                }
                for(size_t i=first;i<scene.primitives.size();++i)
                    if(scene.materials[scene.primitives[i].material].kind==Kind::Light) scene.lights.push_back(int(i));
                std::cerr<<"studio_mesh_cache=hit bytes="<<packed.size()<<"\n";
                return int(count);
            }
        }
        std::vector<uint32_t> offsets;
        offsets.reserve(size_t(bytes)/256);
        const char* end=data.data()+bytes;
        for(const char* p=data.data();p<end;) {
            if(end-p<7 || std::memcmp(p,"usemtl ",7)) return 0;
            offsets.push_back(uint32_t(p-data.data()));
            for(int row=0;row<8;++row) {
                auto nl=static_cast<const char*>(std::memchr(p,'\n',end-p));
                if(!nl) return 0;
                p=nl+1;
            }
        }
        // Studio writes strand OBJ files after the main interleaved mesh.
        // Leave bounded headroom so the first strand need not move millions
        // of already decoded primitives. This is capacity, never a count cap.
        if(std::getenv("RT_FAST_LOAD") && offsets.size()>=262144)
            scene.primitives.reserve(first+offsets.size()+std::min<size_t>(65536,offsets.size()/16));
        scene.primitives.resize(first+offsets.size());
        auto parse=[&](size_t start,size_t stop){
            for(size_t i=start;i<stop;++i) {
                const char* p=data.data()+offsets[i];
                auto row=[&](std::string_view tag) {
                    auto nl=static_cast<const char*>(std::memchr(p,'\n',end-p));
                    std::string_view line(p,nl-p);
                    p=nl+1;
                    if(objToken(line)!=tag) throw std::runtime_error("OBJ layout");
                    return line;
                };
                auto material=row("usemtl");
                auto name=objToken(material);
                if(name.find('#')!=std::string_view::npos) throw std::runtime_error("OBJ comment");
                auto id=names.at(std::string(name));
                Vec xyz[3];
                std::array<double,2> uv[3];
                auto number=[](std::string_view& line) {
                    double d;
                    if(!objNumber(objToken(line),d) || !std::isfinite(d))
                        throw std::runtime_error("OBJ number");
                    return d;
                };
                for(int j=0;j<3;++j) {
                    auto v=row("v");
                    xyz[j]={number(v),number(v),number(v)};
                    auto t=row("vt");
                    uv[j]={number(t),number(t)};
                }
                auto face=row("f");
                for(int j=0;j<3;++j) {
                    auto token=objToken(face);
                    auto slash=token.find('/');
                    int a,b;
                    if(slash==std::string_view::npos || !objNumber(token.substr(0,slash),a) ||
                       !objNumber(token.substr(slash+1),b) || a!=b || a!=int(i*3+j+1))
                        throw std::runtime_error("OBJ index");
                }
                if(!objToken(face).empty()) throw std::runtime_error("OBJ polygon");
                auto& pr=scene.primitives[first+i];
                pr.shape=Shape::Triangle;
                pr.p=xyz[0]; pr.u=xyz[1]-pr.p; pr.v=xyz[2]-pr.p;
                pr.material=length(cross(pr.u,pr.v))<=1e-12 ? -1 : id;
                pr.uv0=uv[0];
                for(int k=0;k<2;++k) {
                    pr.uvU[k]=uv[1][k]-uv[0][k];
                    pr.uvV[k]=uv[2][k]-uv[0][k];
                }
            }
        };
        const size_t n=std::max(1u,std::min(12u,std::thread::hardware_concurrency()));
        std::vector<std::future<void>> jobs;
        for(size_t i=1;i<n;++i)
            jobs.push_back(std::async(std::launch::async,parse,offsets.size()*i/n,offsets.size()*(i+1)/n));
        parse(0,offsets.size()/n);
        for(auto& job:jobs) job.get();
        auto& dst=scene.primitives;
        dst.erase(std::remove_if(dst.begin()+first,dst.end(),[](const Primitive& p){return p.material<0;}),dst.end());
        if(options.active() && dst.size()-first<=cache.maxBytes/stride) {
            std::vector<unsigned char> packed((dst.size()-first)*stride);
            for(size_t i=first;i<dst.size();++i) {
                const auto& p=dst[i];
                double v[]={p.p.x,p.p.y,p.p.z,p.u.x,p.u.y,p.u.z,p.v.x,p.v.y,p.v.z,
                            p.uv0[0],p.uv0[1],p.uvU[0],p.uvU[1],p.uvV[0],p.uvV[1]};
                int32_t id=p.material;
                auto target=packed.data()+stride*(i-first);
                std::memcpy(target,v,sizeof(v));
                std::memcpy(target+sizeof(v),&id,sizeof(id));
            }
            cache.write(packed.data(),packed.size());
            std::cerr<<"studio_mesh_cache=miss bytes="<<cache.bytes<<"\n";
        }
    } catch(const std::exception&) {
        scene.primitives.resize(first);
        return 0;
    }
    for(size_t i=first;i<scene.primitives.size();++i)
        if(scene.materials[scene.primitives[i].material].kind==Kind::Light) scene.lights.push_back(int(i));
    return int(scene.primitives.size()-first);
}
