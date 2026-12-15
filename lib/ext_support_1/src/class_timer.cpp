#include "ext_support_1_class_timer.h"

#include "ext_support_1_class_internal.h"

#include <thread>
#include <atomic>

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
    std::atomic<bool> running{false};
    std::atomic<std::int32_t> period{1000};
    std::intptr_t callback = 0;
    std::int32_t parameter = 0;
    std::thread worker;
};

using TimerCallback = void (*)(std::int32_t, bool);



ext_support_1::ClassInstanceTable<State> &Table() {
    static ext_support_1::ClassInstanceTable<State> table;
    return table;
}

}  // namespace

ExtSupport1TimerHandle ExtSupport1TimerCreate() {
    return Table().Create();
}

bool ExtSupport1TimerRelease(ExtSupport1TimerHandle self) {
    auto state = Table().Get(self);
    if (state) {
        state->running = false;
        if (state->worker.joinable()) {
            state->worker.join();
        }
    }
    return Table().Release(self);
}

// @class 类_时钟
// @method 创建
bool ExtSupport1TimerM01(ExtSupport1TimerHandle self, std::intptr_t p1, std::int32_t p2, std::int32_t p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    auto state = Table().Get(self);
    if (!state || state->running) {
        return false;
    }
    state->callback = p1;
    state->period = p2 > 0 ? p2 : 1000;
    state->parameter = p3;
    state->running = true;
    state->worker = std::thread([state]() {
        while (state->running) {
            const std::int32_t period = state->period.load();
            for (std::int32_t elapsed = 0; elapsed < period && state->running; elapsed += 10) {
                ::Sleep(10);
            }
            if (!state->running) {
                break;
            }
            if (state->callback != 0) {
                auto callback = reinterpret_cast<TimerCallback>(state->callback);
                callback(state->parameter, false);
            }
        }
    });
    return true;
}

// @class 类_时钟
// @method 取周期
std::int32_t ExtSupport1TimerM02(ExtSupport1TimerHandle self) {
    (void)self;
    auto state = Table().Get(self);
    return state ? state->period.load() : 0;
}

// @class 类_时钟
// @method 销毁
bool ExtSupport1TimerM03(ExtSupport1TimerHandle self) {
    (void)self;
    auto state = Table().Get(self);
    if (!state || !state->running) {
        return false;
    }
    state->running = false;
    if (state->worker.joinable()) {
        state->worker.join();
    }
    state->callback = 0;
    return true;
}

// @class 类_时钟
// @method 置周期
bool ExtSupport1TimerM04(ExtSupport1TimerHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    if (!state || p1 <= 0) {
        return false;
    }
    state->period = p1;
    return true;
}
