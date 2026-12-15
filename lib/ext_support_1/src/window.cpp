#include "ext_support_1_window.h"

#include "ext_support_1_internal.h"

#include <cwchar>

namespace {

struct EnumContext {
    std::vector<std::int64_t> *children;
    std::string class_name;
};

BOOL CALLBACK EnumChildProc(HWND window, LPARAM parameter) {
    auto *context = reinterpret_cast<EnumContext *>(parameter);
    if (!context->class_name.empty()) {
        wchar_t buffer[256]{};
        ::GetClassNameW(window, buffer, static_cast<int>(std::size(buffer)));
        if (!ext_support_1::IEquals(ext_support_1::WideToUtf8(buffer), context->class_name)) {
            return TRUE;
        }
    }
    context->children->push_back(
        static_cast<std::int64_t>(reinterpret_cast<std::intptr_t>(window)));
    return TRUE;
}

}  // namespace

std::intptr_t ExtSupport1WindowFind(std::intptr_t parent, std::intptr_t child,
                               const std::string &class_name, const std::string &title) {
    const std::wstring wide_class = class_name.empty() ? std::wstring() : ext_support_1::Utf8ToWide(class_name);
    const std::wstring wide_title = title.empty() ? std::wstring() : ext_support_1::Utf8ToWide(title);
    const wchar_t *class_pointer = wide_class.empty() ? nullptr : wide_class.c_str();
    const wchar_t *title_pointer = wide_title.empty() ? nullptr : wide_title.c_str();
    HWND result = nullptr;
    if (parent == 0 && child == 0) {
        result = ::FindWindowW(class_pointer, title_pointer);
    } else {
        result = ::FindWindowExW(reinterpret_cast<HWND>(parent), reinterpret_cast<HWND>(child),
                                 class_pointer, title_pointer);
    }
    return reinterpret_cast<std::intptr_t>(result);
}

std::string ExtSupport1WindowTitle(std::intptr_t handle) {
    const HWND window = reinterpret_cast<HWND>(handle);
    if (!::IsWindow(window)) {
        return {};
    }
    const int length = ::GetWindowTextLengthW(window);
    if (length <= 0) {
        return {};
    }
    std::wstring buffer(static_cast<std::size_t>(length + 1), L'\0');
    const int copied = ::GetWindowTextW(window, buffer.data(), length + 1);
    if (copied <= 0) {
        return {};
    }
    buffer.resize(static_cast<std::size_t>(copied));
    return ext_support_1::WideToUtf8(buffer);
}

std::string ExtSupport1WindowClassName(std::intptr_t handle) {
    wchar_t buffer[256]{};
    const int length = ::GetClassNameW(reinterpret_cast<HWND>(handle), buffer,
                                       static_cast<int>(std::size(buffer)));
    return length <= 0 ? std::string() : ext_support_1::WideToUtf8(std::wstring(buffer, length));
}

std::intptr_t ExtSupport1WindowParent(std::intptr_t handle) {
    return reinterpret_cast<std::intptr_t>(::GetParent(reinterpret_cast<HWND>(handle)));
}

bool ExtSupport1WindowValid(std::intptr_t handle) {
    return ::IsWindow(reinterpret_cast<HWND>(handle)) != FALSE;
}

std::intptr_t ExtSupport1WindowForeground() {
    return reinterpret_cast<std::intptr_t>(::GetForegroundWindow());
}

bool ExtSupport1WindowClose(std::intptr_t handle) {
    return ::PostMessageW(reinterpret_cast<HWND>(handle), WM_CLOSE, 0, 0) != FALSE;
}

std::intptr_t ExtSupport1WindowActivate(std::intptr_t handle) {
    const HWND previous = ::GetForegroundWindow();
    const BOOL ok = ::SetForegroundWindow(reinterpret_cast<HWND>(handle));
    return ok ? reinterpret_cast<std::intptr_t>(previous) : 0;
}

std::int32_t ExtSupport1WindowProcessId(std::intptr_t handle) {
    DWORD pid = 0;
    ::GetWindowThreadProcessId(reinterpret_cast<HWND>(handle), &pid);
    return static_cast<std::int32_t>(pid);
}

std::int32_t ExtSupport1WindowThreadId(std::intptr_t handle) {
    return static_cast<std::int32_t>(::GetWindowThreadProcessId(reinterpret_cast<HWND>(handle), nullptr));
}

std::string ExtSupport1WindowControlText(std::intptr_t handle) {
    return ExtSupport1WindowTitle(handle);
}

std::int32_t ExtSupport1WindowControlId(std::intptr_t handle) {
    return ::GetDlgCtrlID(reinterpret_cast<HWND>(handle));
}

bool ExtSupport1WindowControlSize(std::intptr_t handle, std::int32_t &width,
                             std::int32_t &height) {
    RECT rectangle{};
    if (!::GetClientRect(reinterpret_cast<HWND>(handle), &rectangle)) {
        return false;
    }
    width = rectangle.right - rectangle.left;
    height = rectangle.bottom - rectangle.top;
    return true;
}

std::int32_t ExtSupport1WindowLong(std::intptr_t handle, std::int32_t type) {
    LONG_PTR value = 0;
    if (type == GWL_STYLE || type == GWL_EXSTYLE || type == GWL_ID) {
        value = ::GetWindowLongPtrW(reinterpret_cast<HWND>(handle), type);
    } else {
        value = ::GetWindowLongPtrW(reinterpret_cast<HWND>(handle), type);
    }
    return static_cast<std::int32_t>(value);
}

std::int32_t ExtSupport1WindowTransparency(std::intptr_t handle) {
    const HWND window = reinterpret_cast<HWND>(handle);
    const LONG_PTR style = ::GetWindowLongPtrW(window, GWL_EXSTYLE);
    if ((style & WS_EX_LAYERED) == 0) {
        return -1;
    }
    BYTE alpha = 0;
    DWORD flags = 0;
    COLORREF color = 0;
    if (!::GetLayeredWindowAttributes(window, &color, &alpha, &flags)) {
        return -1;
    }
    return alpha;
}

std::intptr_t ExtSupport1WindowTop() {
    return reinterpret_cast<std::intptr_t>(::GetTopWindow(nullptr));
}

std::int32_t ExtSupport1WindowEnumChildren(std::intptr_t parent,
                                      std::vector<std::int64_t> &children,
                                      const std::string &class_name) {
    children.clear();
    EnumContext context{&children, class_name};
    ::EnumChildWindows(reinterpret_cast<HWND>(parent), EnumChildProc,
                       reinterpret_cast<LPARAM>(&context));
    return static_cast<std::int32_t>(children.size());
}

bool ExtSupport1WindowSetPlacement(std::intptr_t handle, std::int32_t left, std::int32_t top,
                              std::int32_t width, std::int32_t height) {
    HWND window = reinterpret_cast<HWND>(handle);
    RECT rect{};
    if (!::GetWindowRect(window, &rect)) {
        return false;
    }
    constexpr std::int32_t unchanged = -2147483647;
    if (left == unchanged) {
        left = rect.left;
    }
    if (top == unchanged) {
        top = rect.top;
    }
    if (width == unchanged) {
        width = rect.right - rect.left;
    }
    if (height == unchanged) {
        height = rect.bottom - rect.top;
    }
    return ::MoveWindow(window, left, top, width, height, TRUE) != FALSE;
}

bool ExtSupport1WindowShowHide(std::intptr_t handle, bool show) {
    return ::ShowWindow(reinterpret_cast<HWND>(handle), show ? SW_SHOW : SW_HIDE) != FALSE;
}

bool ExtSupport1WindowMinimize(std::intptr_t handle) {
    return ::ShowWindow(reinterpret_cast<HWND>(handle), SW_MINIMIZE) != FALSE;
}

void ExtSupport1WindowMaximize(std::intptr_t handle, bool /*borderless*/) {
    ::ShowWindow(reinterpret_cast<HWND>(handle), SW_MAXIMIZE);
}

bool ExtSupport1WindowRestore(std::intptr_t handle) {
    return ::ShowWindow(reinterpret_cast<HWND>(handle), SW_RESTORE) != FALSE;
}

bool ExtSupport1WindowSetTitle(std::intptr_t handle, const std::string &title) {
    return ::SetWindowTextW(reinterpret_cast<HWND>(handle),
                            ext_support_1::Utf8ToWide(title).c_str()) != FALSE;
}

bool ExtSupport1WindowSetFocus(std::intptr_t handle) {
    return ::SetFocus(reinterpret_cast<HWND>(handle)) != nullptr;
}

std::intptr_t ExtSupport1WindowSetParent(std::intptr_t handle, std::intptr_t parent) {
    return reinterpret_cast<std::intptr_t>(
        ::SetParent(reinterpret_cast<HWND>(handle), reinterpret_cast<HWND>(parent)));
}

bool ExtSupport1WindowSetTransparency(std::intptr_t handle, std::uint8_t alpha,
                                 std::int32_t color, bool mouse_through) {
    HWND window = reinterpret_cast<HWND>(handle);
    LONG_PTR style = ::GetWindowLongPtrW(window, GWL_EXSTYLE);
    style |= WS_EX_LAYERED;
    if (mouse_through) {
        style |= WS_EX_TRANSPARENT;
    } else {
        style &= ~WS_EX_TRANSPARENT;
    }
    ::SetWindowLongPtrW(window, GWL_EXSTYLE, style);
    if (color >= 0) {
        return ::SetLayeredWindowAttributes(window, static_cast<COLORREF>(color), 0,
                                            LWA_COLORKEY) != FALSE;
    }
    return ::SetLayeredWindowAttributes(window, 0, alpha, LWA_ALPHA) != FALSE;
}

bool ExtSupport1WindowVisible(std::intptr_t handle) {
    return ::IsWindowVisible(reinterpret_cast<HWND>(handle)) != FALSE;
}

bool ExtSupport1WindowMinimized(std::intptr_t handle) {
    return ::IsIconic(reinterpret_cast<HWND>(handle)) != FALSE;
}

bool ExtSupport1WindowSetTopmost(std::intptr_t handle, bool activate) {
    UINT flags = SWP_NOMOVE | SWP_NOSIZE;
    if (!activate) {
        flags |= SWP_NOACTIVATE;
    }
    return ::SetWindowPos(reinterpret_cast<HWND>(handle), HWND_TOPMOST, 0, 0, 0, 0, flags) != FALSE;
}

bool ExtSupport1WindowIsTopmost(std::intptr_t handle) {
    return (::GetWindowLongPtrW(reinterpret_cast<HWND>(handle), GWL_EXSTYLE) &
            WS_EX_TOPMOST) != 0;
}

std::int32_t ExtSupport1WindowStyle(std::intptr_t handle) {
    return static_cast<std::int32_t>(
        ::GetWindowLongPtrW(reinterpret_cast<HWND>(handle), GWL_STYLE));
}

std::int32_t ExtSupport1WindowExStyle(std::intptr_t handle) {
    return static_cast<std::int32_t>(
        ::GetWindowLongPtrW(reinterpret_cast<HWND>(handle), GWL_EXSTYLE));
}

std::int32_t ExtSupport1WindowSetLong(std::intptr_t handle, std::int32_t type, std::int32_t value) {
    ::SetLastError(0);
    const LONG_PTR previous =
        ::SetWindowLongPtrW(reinterpret_cast<HWND>(handle), type, static_cast<LONG_PTR>(value));
    if (previous == 0 && ::GetLastError() != 0) {
        return 0;
    }
    return static_cast<std::int32_t>(previous);
}

std::intptr_t ExtSupport1WindowExists(const std::string &handle_or_title) {
    if (!handle_or_title.empty() &&
        std::all_of(handle_or_title.begin(), handle_or_title.end(),
                    [](unsigned char character) {
                        return character >= '0' && character <= '9';
                    })) {
        try {
            const auto handle = static_cast<std::intptr_t>(std::stoll(handle_or_title));
            return ::IsWindow(reinterpret_cast<HWND>(handle)) ? handle : 0;
        } catch (...) {
            return 0;
        }
    }
    return reinterpret_cast<std::intptr_t>(
        ::FindWindowW(nullptr, ext_support_1::Utf8ToWide(handle_or_title).c_str()));
}
