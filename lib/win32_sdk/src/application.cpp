/**
 * @file application.cpp
 * Win32Application 实现 — 应用初始化、消息循环、单例管理。
 *
 * 负责：
 * - InitCommonControlsEx + v6 manifest 配置
 * - DPI 感知（Per-Monitor V2，在初始化阶段调用 SetProcessDpiAwarenessContext）
 * - 顶层窗口消息循环
 * - 单例指针管理
 */

#include "su_win32_window.h"

#include <commctrl.h>

namespace su {
namespace win32 {

// ---- 单例指针 --------------------------------------------------------------

Win32Application* Win32Application::s_instance = nullptr;

// ---- 构造/析构 -------------------------------------------------------------

Win32Application::Win32Application() = default;

Win32Application::~Win32Application() {
    if (s_instance == this) {
        s_instance = nullptr;
    }
    // 先销毁所有组件（解除事件、撤销子类化、销毁子控件）
    if (registry_ != nullptr) {
        registry_->destroy_all();
    }
    // resources_ 和 dispatcher_ 由 unique_ptr 自动释放
}

// ---- initialize -----------------------------------------------------------

ErrorCode Win32Application::initialize(HINSTANCE instance) {
    if (initialized_) {
        return ErrorCode::kOk;
    }
    if (s_instance || !instance) return ErrorCode::kInvalidArgument;
    instance_ = instance;

    // 1. 加载 Common Controls
    INITCOMMONCONTROLSEX icc{};
    icc.dwSize = sizeof(icc);
    icc.dwICC = ICC_WIN95_CLASSES | ICC_DATE_CLASSES | ICC_LINK_CLASS;
    if (!InitCommonControlsEx(&icc)) return ErrorCode::kInternalError;

    // 2. DPI 感知 — 优先 Per-Monitor V2，按系统回退
    // SetProcessDpiAwarenessContext 在 Windows 10 1703+ 可用
    using SetProcessDpiAwarenessContextFn = BOOL (WINAPI*)(void*);
    auto set_dpi = reinterpret_cast<SetProcessDpiAwarenessContextFn>(
        GetProcAddress(GetModuleHandleW(L"user32.dll"), "SetProcessDpiAwarenessContext")
    );
    if (set_dpi != nullptr) {
        // DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = (DPI_AWARENESS_CONTEXT)-4
        set_dpi(reinterpret_cast<void*>(static_cast<intptr_t>(-4)));
    }

    // 3. 创建子系统
    registry_   = std::make_unique<ComponentRegistry>();
    dispatcher_ = std::make_unique<EventDispatcher>();
    resources_  = std::make_unique<ResourceManager>();

    // 4. 设置单例
    s_instance = this;
    initialized_ = true;
    return ErrorCode::kOk;
}

// ---- run / quit -----------------------------------------------------------

int Win32Application::run() {
    if (!initialized_) {
        return -1;
    }
    MSG msg{};
    int status;
    while ((status = GetMessageW(&msg, nullptr, 0, 0)) > 0) {
        if (main_hwnd_) note_window_input(msg);
        if (main_hwnd_ && (navigate_tab(msg) || IsDialogMessageW(main_hwnd_, &msg))) continue;
        // 翻译键盘消息（加速键、Tab 导航）
        TranslateMessage(&msg);
        // 分发到 DefWindowProc 或子类化窗口过程
        DispatchMessageW(&msg);
    }
    // GetMessage 返回 0 表示 WM_QUIT
    if (status < 0) return -1;
    exit_code_ = static_cast<int>(msg.wParam);
    return exit_code_;
}

void Win32Application::quit(int exit_code) {
    exit_code_ = exit_code;
    PostQuitMessage(exit_code);
}

// ---- 访问器 ---------------------------------------------------------------

ComponentRegistry& Win32Application::registry() {
    return *registry_;
}

EventDispatcher& Win32Application::events() {
    return *dispatcher_;
}

ResourceManager& Win32Application::resources() {
    return *resources_;
}

}  // namespace win32
}  // namespace su
