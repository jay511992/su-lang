#include "ext_support_1_class_taskbar.h"

#include "ext_support_1_class_internal.h"

#include <shellapi.h>
#include <commctrl.h>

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
    HWND monitor_window = nullptr;
    std::intptr_t monitor_callback = 0;
    std::unordered_map<std::int32_t, std::intptr_t> hotkeys;
    std::int32_t next_hotkey = 1;
};

HWND TrayWindow() {
    return ::FindWindowW(L"Shell_TrayWnd", nullptr);
}

BOOL CALLBACK RestoreWindows(HWND window, LPARAM) {
    if (::IsWindowVisible(window) && ::IsIconic(window)) {
        ::ShowWindow(window, SW_RESTORE);
    }
    return TRUE;
}

BOOL CALLBACK MinimizeWindows(HWND window, LPARAM) {
    if (::IsWindowVisible(window) && ::GetWindow(window, GW_OWNER) == nullptr) {
        LONG style = ::GetWindowLongW(window, GWL_EXSTYLE);
        if ((style & WS_EX_TOOLWINDOW) == 0) {
            ::ShowWindow(window, SW_MINIMIZE);
        }
    }
    return TRUE;
}

bool FlashWindow(HWND window, bool enable) {
    FLASHWINFO info{};
    info.cbSize = sizeof(info);
    info.hwnd = window;
    info.dwFlags = enable ? (FLASHW_ALL | FLASHW_TIMER) : FLASHW_STOP;
    info.uCount = enable ? 5 : 0;
    info.dwTimeout = 0;
    return ::FlashWindowEx(&info) != FALSE;
}

bool SetTaskbarFlag(const wchar_t *name, DWORD value) {
    HKEY key = nullptr;
    if (::RegOpenKeyExW(HKEY_CURRENT_USER,
                        L"Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\Advanced",
                        0, KEY_WRITE, &key) != ERROR_SUCCESS) {
        return false;
    }
    const LONG status = ::RegSetValueExW(key, name, 0, REG_DWORD,
                                         reinterpret_cast<const BYTE *>(&value), sizeof(value));
    ::RegCloseKey(key);
    return status == ERROR_SUCCESS;
}

bool AppBarState(bool autohide) {
    APPBARDATA data{};
    data.cbSize = sizeof(data);
    data.hWnd = TrayWindow();
    data.lParam = autohide ? ABS_AUTOHIDE : ABS_ALWAYSONTOP;
    return ::SHAppBarMessage(ABM_SETSTATE, &data) != FALSE;
}

ext_support_1::ClassInstanceTable<State> &Table() {
    static ext_support_1::ClassInstanceTable<State> table;
    return table;
}

}  // namespace

ExtSupport1TaskbarHandle ExtSupport1TaskbarCreate() {
    return Table().Create();
}

bool ExtSupport1TaskbarRelease(ExtSupport1TaskbarHandle self) {
    return Table().Release(self);
}

// @class 类_任务栏
// @method 并排显示窗口
bool ExtSupport1TaskbarM01(ExtSupport1TaskbarHandle self) {
    (void)self;
    return ::TileWindows(nullptr, MDITILE_HORIZONTAL, nullptr, 0, nullptr) != 0;
}

// @class 类_任务栏
// @method 层叠窗口
bool ExtSupport1TaskbarM02(ExtSupport1TaskbarHandle self) {
    (void)self;
    return ::CascadeWindows(nullptr, 0, nullptr, 0, nullptr) != 0;
}

// @class 类_任务栏
// @method 撤销全部最小化
bool ExtSupport1TaskbarM03(ExtSupport1TaskbarHandle self) {
    (void)self;
    ::EnumWindows(RestoreWindows, 0);
    return true;
}

// @class 类_任务栏
// @method 堆叠显示窗口
bool ExtSupport1TaskbarM04(ExtSupport1TaskbarHandle self) {
    (void)self;
    return ::TileWindows(nullptr, MDITILE_VERTICAL, nullptr, 0, nullptr) != 0;
}

// @class 类_任务栏
// @method 激活图标
bool ExtSupport1TaskbarM05(ExtSupport1TaskbarHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    return FlashWindow(reinterpret_cast<HWND>(static_cast<std::intptr_t>(p1)), true);
}

// @class 类_任务栏
// @method 监视全屏
void ExtSupport1TaskbarM06(ExtSupport1TaskbarHandle self, std::int32_t p1, std::intptr_t p2) {
    (void)self;
    (void)p1;
    (void)p2;
    auto state = Table().Get(self);
    if (state) {
        state->monitor_window = reinterpret_cast<HWND>(static_cast<std::intptr_t>(p1));
        state->monitor_callback = p2;
    }
}

// @class 类_任务栏
// @method 切换窗口
bool ExtSupport1TaskbarM07(ExtSupport1TaskbarHandle self) {
    (void)self;
    ::keybd_event(VK_MENU, 0, 0, 0);
    ::keybd_event(VK_TAB, 0, 0, 0);
    ::keybd_event(VK_TAB, 0, KEYEVENTF_KEYUP, 0);
    ::keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0);
    return true;
}

// @class 类_任务栏
// @method 取高度
std::int32_t ExtSupport1TaskbarM08(ExtSupport1TaskbarHandle self) {
    (void)self;
    HWND tray = TrayWindow();
    if (tray == nullptr) {
        return 0;
    }
    RECT rect{};
    return ::GetWindowRect(tray, &rect) ? static_cast<std::int32_t>(rect.bottom - rect.top) : 0;
}

// @class 类_任务栏
// @method 取矩形
std::int32_t ExtSupport1TaskbarM09(ExtSupport1TaskbarHandle self, std::vector<std::string> &p1) {
    (void)self;
    (void)p1;
    p1.clear();
    HWND tray = TrayWindow();
    if (tray == nullptr) {
        return 0;
    }
    RECT rect{};
    if (!::GetWindowRect(tray, &rect)) {
        return 0;
    }
    p1.push_back(std::to_string(rect.left));
    p1.push_back(std::to_string(rect.top));
    p1.push_back(std::to_string(rect.right));
    p1.push_back(std::to_string(rect.bottom));
    return 4;
}

// @class 类_任务栏
// @method 取句柄
std::int32_t ExtSupport1TaskbarM10(ExtSupport1TaskbarHandle self) {
    (void)self;
    return static_cast<std::int32_t>(reinterpret_cast<std::intptr_t>(TrayWindow()));
}

// @class 类_任务栏
// @method 取位置
std::int32_t ExtSupport1TaskbarM11(ExtSupport1TaskbarHandle self) {
    (void)self;
    APPBARDATA data{};
    data.cbSize = sizeof(data);
    const UINT_PTR result = ::SHAppBarMessage(ABM_GETTASKBARPOS, &data);
    if (result == 0) {
        return 0;
    }
    switch (data.uEdge) {
        case ABE_LEFT: return 0;
        case ABE_TOP: return 1;
        case ABE_RIGHT: return 2;
        case ABE_BOTTOM: return 3;
        default: return 0;
    }
}

// @class 类_任务栏
// @method 取消激活
bool ExtSupport1TaskbarM12(ExtSupport1TaskbarHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    return FlashWindow(reinterpret_cast<HWND>(static_cast<std::intptr_t>(p1)), false);
}

// @class 类_任务栏
// @method 取消热键
bool ExtSupport1TaskbarM13(ExtSupport1TaskbarHandle self) {
    (void)self;
    auto state = Table().Get(self);
    if (!state) {
        return false;
    }
    bool ok = true;
    for (const auto &entry : state->hotkeys) {
        ok = ::UnregisterHotKey(nullptr, entry.first) != FALSE && ok;
    }
    state->hotkeys.clear();
    return ok;
}

// @class 类_任务栏
// @method 全部最小化
bool ExtSupport1TaskbarM14(ExtSupport1TaskbarHandle self) {
    (void)self;
    ::EnumWindows(MinimizeWindows, 0);
    return true;
}

// @class 类_任务栏
// @method 是否隐藏
bool ExtSupport1TaskbarM15(ExtSupport1TaskbarHandle self) {
    (void)self;
    HWND tray = TrayWindow();
    return tray != nullptr && !::IsWindowVisible(tray);
}

// @class 类_任务栏
// @method 属性
bool ExtSupport1TaskbarM16(ExtSupport1TaskbarHandle self) {
    (void)self;
    const auto result = reinterpret_cast<std::intptr_t>(::ShellExecuteW(
        nullptr, L"open", L"rundll32.exe", L"shell32.dll,Options_RunDLL 1", nullptr, SW_SHOWNORMAL));
    return result > 32;
}

// @class 类_任务栏
// @method 锁定
bool ExtSupport1TaskbarM17(ExtSupport1TaskbarHandle self, bool p1) {
    (void)self;
    (void)p1;
    return SetTaskbarFlag(L"TaskbarSizeMove", p1 ? 0 : 1);
}

// @class 类_任务栏
// @method 显示
bool ExtSupport1TaskbarM18(ExtSupport1TaskbarHandle self) {
    (void)self;
    HWND tray = TrayWindow();
    return tray != nullptr && ::ShowWindow(tray, SW_SHOW) != FALSE;
}

// @class 类_任务栏
// @method 显示图标
bool ExtSupport1TaskbarM19(ExtSupport1TaskbarHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    HWND window = reinterpret_cast<HWND>(static_cast<std::intptr_t>(p1));
    if (window == nullptr) {
        return false;
    }
    LONG style = ::GetWindowLongW(window, GWL_EXSTYLE);
    ::SetWindowLongW(window, GWL_EXSTYLE, style & ~WS_EX_TOOLWINDOW);
    ::ShowWindow(window, SW_HIDE);
    return ::ShowWindow(window, SW_SHOW) != FALSE;
}

// @class 类_任务栏
// @method 显示桌面
bool ExtSupport1TaskbarM20(ExtSupport1TaskbarHandle self) {
    (void)self;
    ::keybd_event(VK_LWIN, 0, 0, 0);
    ::keybd_event(static_cast<BYTE>('D'), 0, 0, 0);
    ::keybd_event(static_cast<BYTE>('D'), 0, KEYEVENTF_KEYUP, 0);
    ::keybd_event(VK_LWIN, 0, KEYEVENTF_KEYUP, 0);
    return true;
}

// @class 类_任务栏
// @method 隐藏
bool ExtSupport1TaskbarM21(ExtSupport1TaskbarHandle self) {
    (void)self;
    HWND tray = TrayWindow();
    return tray != nullptr && ::ShowWindow(tray, SW_HIDE) != FALSE;
}

// @class 类_任务栏
// @method 隐藏图标
bool ExtSupport1TaskbarM22(ExtSupport1TaskbarHandle self, std::int32_t p1) {
    (void)self;
    (void)p1;
    HWND window = reinterpret_cast<HWND>(static_cast<std::intptr_t>(p1));
    if (window == nullptr) {
        return false;
    }
    LONG style = ::GetWindowLongW(window, GWL_EXSTYLE);
    ::SetWindowLongW(window, GWL_EXSTYLE, style | WS_EX_TOOLWINDOW);
    ::ShowWindow(window, SW_HIDE);
    return ::ShowWindow(window, SW_SHOW) != FALSE;
}

// @class 类_任务栏
// @method 注册热键
void ExtSupport1TaskbarM23(ExtSupport1TaskbarHandle self, std::int32_t p1, std::int32_t p2, std::intptr_t p3) {
    (void)self;
    (void)p1;
    (void)p2;
    (void)p3;
    auto state = Table().Get(self);
    if (!state) {
        return;
    }
    const std::int32_t id = state->next_hotkey++;
    if (::RegisterHotKey(nullptr, id, static_cast<UINT>(p1), static_cast<UINT>(p2))) {
        state->hotkeys.emplace(id, p3);
    }
}

// @class 类_任务栏
// @method 自动隐藏
bool ExtSupport1TaskbarM24(ExtSupport1TaskbarHandle self, bool p1) {
    (void)self;
    (void)p1;
    return AppBarState(p1);
}
