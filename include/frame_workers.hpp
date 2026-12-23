#pragma once
#include <atomic>
#include <condition_variable>
#include <exception>
#include <functional>
#include <mutex>
#include <thread>
#include <vector>
#include <utility>
#include <stdexcept>

namespace rt {
// One producer (also worker 0), one task per worker per generation.
// Construction, teardown and the initial rendezvous are outside draw().
class FrameWorkers {
    std::function<void(int)> job;
    std::mutex mutex;
    std::condition_variable wake,done;
    std::vector<std::thread> threads;
    std::vector<std::exception_ptr> errors;
    unsigned generation=0;
    int remaining=0;
    bool stop=false;
    void invoke(int id) noexcept {
        errors[id]=nullptr;
        try { job(id); }
        catch(...) { errors[id]=std::current_exception(); }
    }
    void run(int id) {
        std::unique_lock<std::mutex> lock(mutex);
        unsigned seen=0;
        if(--remaining==0) done.notify_one();
        for(;;) {
            wake.wait(lock,[&]{return stop || generation!=seen;});
            if(stop) return;
            seen=generation;
            lock.unlock();
            invoke(id);
            lock.lock();
            if(--remaining==0) done.notify_one();
        }
    }
    void finish() {
        {
            std::lock_guard<std::mutex> lock(mutex);
            stop=true;
        }
        wake.notify_all();
        for(auto& worker:threads) worker.join();
    }
public:
    FrameWorkers(int count,std::function<void(int)> work)
        : job(std::move(work)), errors(count>0?count:0) {
        if(count<1) throw std::invalid_argument("worker count must be positive");
        remaining=count-1;
        try {
            threads.reserve(count-1);
            for(int i=1;i<count;i++) threads.emplace_back(&FrameWorkers::run,this,i);
            std::unique_lock<std::mutex> lock(mutex);
            done.wait(lock,[&]{return remaining==0;});
        } catch(...) { finish(); throw; }
    }
    ~FrameWorkers() { finish(); }
    void draw() {
        if(threads.empty()) { job(0); return; }
        {
            std::lock_guard<std::mutex> lock(mutex);
            remaining=int(threads.size());
            ++generation;
        }
        wake.notify_all();
        invoke(0);
        std::unique_lock<std::mutex> lock(mutex);
        done.wait(lock,[&]{return remaining==0;});
        for(const auto& error:errors) if(error) std::rethrow_exception(error);
    }
};
}
