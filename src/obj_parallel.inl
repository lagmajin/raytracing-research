// Included inside namespace rt after the scalar OBJ corner/triangle helpers.
// Only accelerate large, single-material triangle lists with all attributes
// before faces. Returning zero retries the streaming parser for diagnostics.
static int appendParallelObj(Scene& scene,int material,const fs::path& path) {
    std::error_code ec;
    const auto bytes=fs::file_size(path,ec);
    if(ec || bytes<4*1024*1024 || bytes>192*1024*1024) return 0;
    const size_t workers=std::min(8u,std::thread::hardware_concurrency());
    if(workers<2) return 0;
    const auto first=scene.primitives.size();
    try {
        std::ifstream file(path,std::ios::binary);
        std::string data(size_t(bytes),' ');
        if(!file.read(data.data(),std::streamsize(bytes)) || file.peek()!=EOF) return 0;
        enum Field { Position, Normal, UV, Face };
        struct Block { size_t offset, row, start, count; Field field; };
        std::vector<Block> blocks;
        std::vector<uint8_t> lengths;
        lengths.reserve(size_t(bytes)/32);
        size_t counts[4]{};
        for(size_t offset=0;offset<data.size();) {
            const char* p=data.data()+offset;
            const auto nl=static_cast<const char*>(std::memchr(p,'\n',data.size()-offset));
            const size_t len=nl ? size_t(nl-p)+1 : data.size()-offset;
            // Do not narrow an overflowing delta or interpret partial syntax.
            if(len<4 || len>255 || std::memchr(p,'#',len)) return 0;
            Field field;
            if(p[0]=='f' && p[1]==' ') field=Face;
            else if(p[0]=='v' && p[1]==' ') field=Position;
            else if(p[0]=='v' && p[1]=='n' && p[2]==' ') field=Normal;
            else if(p[0]=='v' && p[1]=='t' && p[2]==' ') field=UV;
            else return 0;
            if(counts[Face] && field!=Face) return 0;
            if(blocks.empty() || blocks.back().field!=field || blocks.back().count==4096) {
                if(blocks.size()>=16384) return 0;
                blocks.push_back({offset,lengths.size(),counts[field],0,field});
            }
            ++blocks.back().count;
            ++counts[field];
            lengths.push_back(uint8_t(len));
            offset+=len;
        }
        if(!counts[Face] || !counts[Position] || counts[Face]>2000000 || lengths.size()>8000000) return 0;
        std::vector<Vec> verts(counts[Position]),normals(counts[Normal]);
        std::vector<std::array<double,2>> uv(counts[UV]);
        auto parse=[&](const Block& block) {
            size_t offset=block.offset;
            for(size_t j=0;j<block.count;++j) {
                size_t len=lengths[block.row+j];
                std::string_view line(data.data()+offset,len);
                offset+=len;
                if(line.back()=='\n') line.remove_suffix(1);
                const size_t index=block.start+j;
                objToken(line);
                auto number=[&]() {
                    double x;
                    if(!objNumber(objToken(line),x) || !std::isfinite(x)) throw std::runtime_error("OBJ value");
                    return x;
                };
                if(block.field==Position) verts[index]={number(),number(),number()};
                else if(block.field==UV) uv[index]={number(),number()};
                else if(block.field==Normal) {
                    Vec n{number(),number(),number()};
                    if(length(n)==0) throw std::runtime_error("OBJ normal");
                    normals[index]=unit(n);
                } else {
                    ObjCorner c[3];
                    for(auto& corner:c) corner=parseObjCorner(objToken(line),verts.size(),uv.size(),normals.size());
                    if(!objToken(line).empty()) throw std::runtime_error("OBJ polygon");
                    auto& pr=scene.primitives[first+index];
                    if(!objTriangle(pr,material,c[0],c[1],c[2],verts,uv,normals)) pr.material=-1;
                }
            }
        };
        // No face reads vertices until every attribute worker has joined.
        // The caller participates and writes a disjoint subset of rows.
        for(bool faces:{false,true}) {
            if(faces) scene.primitives.resize(first+counts[Face]);
            auto run=[&](size_t worker) {
                for(size_t i=worker;i<blocks.size();i+=workers)
                    if((blocks[i].field==Face)==faces) parse(blocks[i]);
            };
            std::vector<std::future<void>> jobs;
            for(size_t i=1;i<workers;++i) jobs.push_back(std::async(std::launch::async,run,i));
            run(0);
            for(auto& job:jobs) job.get();
        }
        // Stable compaction preserves primitive IDs and later linking rules.
        auto& dst=scene.primitives;
        dst.erase(std::remove_if(dst.begin()+first,dst.end(),
                                [](const Primitive& p){return p.material<0;}),dst.end());
    } catch(const std::exception&) {
        // Futures are joined before rollback. Let the scalar path report
        // malformed rows at the original file and line number.
        scene.primitives.resize(first);
        return 0;
    }
    if(scene.materials[material].kind==Kind::Light)
        for(size_t i=first;i<scene.primitives.size();++i) scene.lights.push_back(int(i));
    return int(scene.primitives.size()-first);
}
