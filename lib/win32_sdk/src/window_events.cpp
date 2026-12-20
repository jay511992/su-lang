#include "su_win32_window.h"
#include <algorithm>

namespace su::win32 {
namespace {
// 组件 ID 与时钟 ID 都限制在 16 位以内，空闲检测使用独立的消息源。
constexpr UINT_PTR idle_timer = 0x10001;
struct WindowEvents {
    EventSinkCallback sink;
    bool activated{}, idle_enabled{}, requested{};
    ULONGLONG since{};
};
WindowEvents state;

int notify(const char* event, int value = 0) {
    auto callback = state.sink;
    return callback ? callback(0, event, value, 0) : 0;
}
}

void bind_window_events(EventSinkCallback callback, bool idle) {
    state = {std::move(callback), false, idle, idle, GetTickCount64()};
    if (idle) SetTimer(Win32Application::instance_ptr()->main_window(), idle_timer, 50, nullptr);
    notify("window_create");
}

void note_window_input(const MSG& msg) {
    if (!state.idle_enabled) return;
    if ((msg.message >= WM_KEYFIRST && msg.message <= WM_KEYLAST) ||
        (msg.message >= WM_MOUSEFIRST && msg.message <= WM_MOUSELAST)) {
        state.since = GetTickCount64();
        state.requested = true;
    }
}

bool dispatch_window_event(HWND window, UINT msg, WPARAM wp, LPARAM lp) {
    if (!state.sink) return false;
    switch (msg) {
    case WM_CLOSE:
        return !notify("window_close_request") || !notify("window_close_query");
    case WM_DESTROY:
        if (state.idle_enabled) KillTimer(window, idle_timer);
        notify("window_destroy");
        state = {};
        break;
    case WM_SHOWWINDOW: notify(wp ? "window_show" : "window_hide"); break;
    case WM_SIZE: notify("window_size"); break;
    case WM_MOVE: notify("window_move"); break;
    case WM_ACTIVATE:
        if (LOWORD(wp) == WA_INACTIVE) notify("window_deactivate");
        else {
            if (!state.activated) {
                state.activated = true;
                notify("window_first_activate");
            }
            notify("window_activate");
        }
        break;
    case WM_TIMER:
        if (wp != idle_timer) return false;
        if (state.requested) {
            MSG pending{};
            if (!PeekMessageW(&pending, nullptr, 0, 0, PM_NOREMOVE)) {
                state.requested = false;
                int elapsed = int((std::min)(GetTickCount64() - state.since, 2147483647ULL));
                if (notify("window_idle", elapsed)) state.requested = true;
            }
        }
        return true;
    case WM_APP + 0x535: {
        // 与已有托盘消息约定一致，窗口本身不自动创建托盘图标。
        int action = LOWORD(lp) == WM_LBUTTONUP ? 1 : LOWORD(lp) == WM_LBUTTONDBLCLK ? 2 :
                     LOWORD(lp) == WM_RBUTTONUP ? 3 : 0;
        if (action) notify("window_tray", action);
        return true;
    }
    }
    return false;
}
}
