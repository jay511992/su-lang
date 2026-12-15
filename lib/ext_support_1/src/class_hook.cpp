#include "ext_support_1_class_hook.h"

#include "ext_support_1_class_internal.h"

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
    std::mutex mutex;
    std::unordered_map<std::int32_t, HHOOK> hooks;
    std::int32_t next_id = 1;
    std::intptr_t callback = 0;
};

using UserHookProc = LRESULT (*)(int, WPARAM, LPARAM);

std::atomic<std::intptr_t> g_hook_callback{0};

LRESULT CALLBACK ForwardHook(int code, WPARAM wparam, LPARAM lparam) {
    const std::intptr_t callback = g_hook_callback.load();
    if (callback != 0) {
        return reinterpret_cast<UserHookProc>(callback)(code, wparam, lparam);
    }
    return ::CallNextHookEx(nullptr, code, wparam, lparam);
}

std::int32_t InstallHook(const std::shared_ptr<State> &state, int type, std::intptr_t callback) {
    if (!state) {
        return 0;
    }
    HOOKPROC proc = callback != 0 ? reinterpret_cast<HOOKPROC>(callback) : ForwardHook;
    HHOOK hook = ::SetWindowsHookExW(type, proc, ::GetModuleHandleW(nullptr), 0);
    if (hook == nullptr) {
        return 0;
    }
    std::lock_guard<std::mutex> guard(state->mutex);
    const std::int32_t id = state->next_id++;
    state->hooks.emplace(id, hook);
    if (callback != 0) {
        state->callback = callback;
        g_hook_callback = callback;
    }
    return id;
}

ext_support_1::ClassInstanceTable<State> &Table() {
    static ext_support_1::ClassInstanceTable<State> table;
    return table;
}

}  // namespace

ExtSupport1HookHandle ExtSupport1HookCreate() {
    return Table().Create();
}

bool ExtSupport1HookRelease(ExtSupport1HookHandle self) {
    auto state = Table().Get(self);
    if (state) {
        std::lock_guard<std::mutex> guard(state->mutex);
        for (const auto &entry : state->hooks) {
            ::UnhookWindowsHookEx(entry.second);
        }
        state->hooks.clear();
        g_hook_callback = 0;
    }
    return Table().Release(self);
}

// @class 类_钩子
// @method 安装钩子_键盘
std::int32_t ExtSupport1HookM01(ExtSupport1HookHandle self, std::int32_t p1, std::intptr_t p2, bool p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    return InstallHook(Table().Get(self), WH_KEYBOARD_LL, p2);
}

// @class 类_钩子
// @method 安装钩子_鼠标
std::int32_t ExtSupport1HookM02(ExtSupport1HookHandle self, std::int32_t p1, std::intptr_t p2, bool p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    return InstallHook(Table().Get(self), WH_MOUSE_LL, p2);
}

// @class 类_钩子
// @method 卸载
bool ExtSupport1HookM03(ExtSupport1HookHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    auto state = Table().Get(self);
    if (!state) {
        return false;
    }
    std::lock_guard<std::mutex> guard(state->mutex);
    if (p1 == 0) {
        for (const auto &entry : state->hooks) {
            ::UnhookWindowsHookEx(entry.second);
        }
        state->hooks.clear();
        g_hook_callback = 0;
        return true;
    }
    const auto it = state->hooks.find(p1);
    if (it == state->hooks.end()) {
        return false;
    }
    const bool ok = ::UnhookWindowsHookEx(it->second) != FALSE;
    state->hooks.erase(it);
    if (state->hooks.empty()) {
        g_hook_callback = 0;
    }
    return ok;
}
