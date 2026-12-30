#include <oneapi/tbb/tbbmalloc_proxy.h>
#include <cstdio>
#include <cstdlib>

namespace {
struct AllocatorDiagnostics {
    AllocatorDiagnostics() {
        if (!std::getenv("RT_ALLOCATOR_LOG")) return;
        char** log = nullptr;
        int status = TBB_malloc_replacement_log(&log);
        std::fprintf(stderr, "tbbmalloc_proxy status=%d\n", status);
        if (log) for (; *log; ++log) std::fprintf(stderr, "%s\n", *log);
    }
} diagnostics;
}
