#include "ext_support_1_class_threadpool.h"

#include "ext_support_1_class_internal.h"

#include <thread>
#include <atomic>
#include <functional>
#include <condition_variable>
#include <deque>
#include <mutex>

#pragma comment(lib, "kernel32.lib")
#pragma comment(lib, "user32.lib")
#pragma comment(lib, "gdi32.lib")
#pragma comment(lib, "shell32.lib")
#pragma comment(lib, "ole32.lib")
#pragma comment(lib, "advapi32.lib")
#pragma comment(lib, "psapi.lib")
#pragma comment(lib, "iphlpapi.lib")
#pragma comment(lib, "wininet.lib")
#pragma comment(lib, "winmm.lib")
#pragma comment(lib, "rasapi32.lib")
#pragma comment(lib, "pdh.lib")
#pragma comment(lib, "powrprof.lib")
#pragma comment(lib, "version.lib")
#pragma comment(lib, "comctl32.lib")

namespace {

struct State {
    std::vector<std::thread> workers;
    std::mutex mutex;
    std::condition_variable cv;
    std::deque<std::intptr_t> tasks;
    std::atomic<bool> stop{false};
    std::atomic<bool> running{false};
    std::intptr_t handler = 0;
    std::int32_t timeout = 0;
};

using PoolHandler = void (*)(std::intptr_t);

void StopPool(const std::shared_ptr<State> &state) {
    if (!state) {
        return;
    }
    state->stop = true;
    state->cv.notify_all();
    for (auto &worker : state->workers) {
        if (worker.joinable()) {
            worker.join();
        }
    }
    state->workers.clear();
    state->tasks.clear();
    state->running = false;
}

ext_support_1::ClassInstanceTable<State> &Table() {
    static ext_support_1::ClassInstanceTable<State> table;
    return table;
}

}  // namespace

ExtSupport1ThreadPoolHandle ExtSupport1ThreadPoolCreate() {
    return Table().Create();
}

bool ExtSupport1ThreadPoolRelease(ExtSupport1ThreadPoolHandle self) {
    StopPool(Table().Get(self));
    return Table().Release(self);
}

// @class 类_线程池
// @method 关闭
bool ExtSupport1ThreadPoolM01(ExtSupport1ThreadPoolHandle self, std::int32_t p1, std::int32_t p2, std::int32_t p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    auto state = Table().Get(self);
    if (!state || !state->running) {
        return false;
    }
    StopPool(state);
    return true;
}

// @class 类_线程池
// @method 加入工作
bool ExtSupport1ThreadPoolM02(ExtSupport1ThreadPoolHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    if (!state || !state->running) {
        return false;
    }
    {
        std::lock_guard<std::mutex> guard(state->mutex);
        state->tasks.push_back(static_cast<std::intptr_t>(p1));
    }
    state->cv.notify_one();
    return true;
}

// @class 类_线程池
// @method 启动
bool ExtSupport1ThreadPoolM03(ExtSupport1ThreadPoolHandle self, std::int32_t p1, std::intptr_t p2, std::int32_t p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    auto state = Table().Get(self);
    if (!state || state->running || p1 <= 0 || p2 == 0) {
        return false;
    }
    state->handler = p2;
    state->timeout = p3;
    state->stop = false;
    state->running = true;
    for (std::int32_t index = 0; index < p1; ++index) {
        state->workers.emplace_back([state]() {
            auto handler = reinterpret_cast<PoolHandler>(state->handler);
            for (;;) {
                std::intptr_t task = 0;
                {
                    std::unique_lock<std::mutex> lock(state->mutex);
                    state->cv.wait(lock, [&state]() {
                        return state->stop || !state->tasks.empty();
                    });
                    if (state->stop && state->tasks.empty()) {
                        break;
                    }
                    task = state->tasks.front();
                    state->tasks.pop_front();
                }
                if (handler != 0) {
                    handler(task);
                }
            }
        });
    }
    return true;
}

// @class 类_线程池
// @method 取状态
bool ExtSupport1ThreadPoolM04(ExtSupport1ThreadPoolHandle self) {
    (void)self;
    auto state = Table().Get(self);
    return state ? state->running.load() : false;
}
